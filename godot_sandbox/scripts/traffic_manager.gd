class_name TrafficManager
extends Node3D
## 7x24 Infinite Micro-Traffic Simulation Engine.
## - Expands road_network.json into directed multi-lane segments & junction adjacency.
## - Runs IDM car-following + MOBIL lane-changing + 4-phase intersection signal lights.
## - Uses pre-allocated VehicleAgent pool (zero GC leaks over infinite runtime).
## - Supports dynamic event obstacles & real-time per-camera traffic flow metrics.

class DirectedSegment:
	var id: String
	var base_road_id: String
	var road_type: String
	var from_node: String
	var to_node: String
	var lanes: int
	var lane_width: float
	var speed_limit_mps: float
	var points: Array[Vector3]
	var cum_dist: Array[float]
	var total_length: float
	var is_tunnel: bool
	var is_one_way_centered: bool

	func sample_pose(dist: float, lane_offset: float) -> Dictionary:
		var d := clampf(dist, 0.0, total_length)
		var idx := 0
		for i in range(cum_dist.size() - 1):
			if d <= cum_dist[i + 1]:
				idx = i
				break
			idx = i
		var seg_d0 := cum_dist[idx]
		var seg_d1 := cum_dist[idx + 1]
		var t := (d - seg_d0) / maxf(0.001, seg_d1 - seg_d0)
		var p0 := points[idx]
		var p1 := points[idx + 1]
		var center_pos := p0.lerp(p1, t)
		var tangent := (p1 - p0).normalized()
		var flat_fwd := Vector3(tangent.x, 0.0, tangent.z).normalized()
		if flat_fwd.length() < 0.01:
			flat_fwd = Vector3.FORWARD
		var right := Vector3(-flat_fwd.z, 0.0, flat_fwd.x)
		var world_pos := center_pos + right * lane_offset
		return {"pos": world_pos, "fwd": tangent, "right": right, "flat_fwd": flat_fwd}


class RoadObstacle:
	var event_id: String
	var segment_id: String
	var dist_m: float
	var blocked_lanes: Array[int] # empty => blocks all lanes
	var world_pos: Vector3
	var radius_m: float
	var speed_cap_mps: float # 0.0 = full stop barrier, >0 = slowdown zone (congestion)


const SignalControllerScript = preload("res://scripts/signal_controller.gd")
const POOL_SIZE := 210

var segments: Dictionary = {} # seg_id -> DirectedSegment
var outgoing_by_node: Dictionary = {} # node_id -> Array[String]
var portal_entry_segments: Array[String] = []
var portal_node_ids: Dictionary = {}
var node_kinds: Dictionary = {} # node_id -> kind ("signal", "merge", "roundabout", "portal", ...)
var node_positions: Dictionary = {} # node_id -> Vector3
var signal_ctrl = SignalControllerScript.new()
var signal_configs: Dictionary = {} # node_id -> Dictionary
var signal_states: Dictionary = {}  # node_id -> full telemetry & aspect dict from SignalController

var vehicles: Array[VehicleAgent] = []
var obstacles: Dictionary = {} # event_id -> Array[RoadObstacle]

var traffic_density: float = 1.0 # 0.3 .. 2.5 controlled by Console
var sim_time: float = 0.0
var total_spawned: int = 0
var total_despawned: int = 0
var intersection_pass_counts: Dictionary = {} # node_id -> int
var deadlock_recoveries: int = 0

var _rng := RandomNumberGenerator.new()
var _road_builder: RoadBuilder
var _spawn_accum: float = 0.0
var _cameras_meta: Array = []
var _cam_flow_stats: Dictionary = {} # cam_id -> Dictionary
var _flow_sample_accum: float = 0.0


func initialize(net_data: Dictionary, road_builder: RoadBuilder) -> void:
	_rng.seed = 42026
	_road_builder = road_builder
	_cameras_meta = net_data.get("cameras", [])

	for n in net_data.get("nodes", []):
		var nid := String(n["id"])
		node_kinds[nid] = String(n["kind"])
		var np: Array = n["position"]
		node_positions[nid] = Vector3(float(np[0]), float(np[1]), float(np[2]))
		if n["kind"] == "portal":
			portal_node_ids[nid] = true

	for s in net_data.get("signals", []):
		var snid := String(s["node_id"])
		signal_configs[snid] = s
		intersection_pass_counts[snid] = 0

	# Build directed segments from roads
	for r in net_data.get("roads", []):
		var raw_pts: Array = r["points"]
		var fwd_pts: Array[Vector3] = []
		for p in raw_pts:
			fwd_pts.append(Vector3(p[0], p[1], p[2]))
		var bidir: bool = bool(r["bidirectional"])
		_register_segment(r["id"] + "_FWD", r, r["from_node"], r["to_node"], fwd_pts, not bidir)
		if bidir:
			var rev_pts := fwd_pts.duplicate()
			rev_pts.reverse()
			_register_segment(r["id"] + "_REV", r, r["to_node"], r["from_node"], rev_pts, false)

	# Auto-detect valid 4-phase topology mask for each signalized intersection (4-way vs 3-way T-junction!)
	var topo_masks: Dictionary = {}
	for snid in signal_configs.keys():
		topo_masks[snid] = _detect_signal_phase_mask(snid)
	signal_ctrl.setup(net_data.get("signals", []), topo_masks)
	signal_states = signal_ctrl.get_telemetry_snapshot()
	if _road_builder:
		for snid in signal_configs.keys():
			_road_builder.update_signal_visuals(snid, signal_ctrl.get_aspects(snid))

	# Identify spawnable portal entry segments
	for seg_id in segments.keys():
		var seg: DirectedSegment = segments[seg_id]
		if portal_node_ids.has(seg.from_node):
			portal_entry_segments.append(seg_id)

	# Pre-allocate vehicle object pool (7x24 zero-GC)
	var veh_root := Node3D.new()
	veh_root.name = "VehiclePool"
	add_child(veh_root)
	for i in range(POOL_SIZE):
		var arch := VehicleFactory.pick_random_archetype(_rng)
		var v := VehicleAgent.new()
		v.name = "Veh_%03d" % i
		v.setup(i, arch, _rng)
		veh_root.add_child(v)
		vehicles.append(v)

	# Warm-populate the road network immediately so frame #1 already has vibrant, dense traffic!
	_warm_populate(135)

	# Initialize camera flow stat buckets
	for cam in _cameras_meta:
		_cam_flow_stats[cam["id"]] = {
			"cam_id": cam["id"],
			"vehicles_in_view": 0,
			"avg_speed_kmh": 0.0,
			"occupancy_pct": 0.0,
			"flow_veh_per_min": 0.0,
		}


func _register_segment(seg_id: String, r: Dictionary, from_n: String, to_n: String, pts: Array[Vector3], one_way_centered: bool) -> void:
	var seg := DirectedSegment.new()
	seg.id = seg_id
	seg.base_road_id = r["id"]
	seg.road_type = r["type"]
	seg.from_node = from_n
	seg.to_node = to_n
	seg.lanes = int(r["lanes_per_dir"])
	seg.lane_width = float(r["lane_width"])
	seg.speed_limit_mps = float(r["speed_limit_kmh"]) / 3.6
	seg.points = pts
	seg.is_tunnel = (r["type"] == "tunnel")
	seg.is_one_way_centered = one_way_centered

	var cum: Array[float] = [0.0]
	var acc := 0.0
	for i in range(1, pts.size()):
		acc += pts[i].distance_to(pts[i - 1])
		cum.append(acc)
	seg.cum_dist = cum
	seg.total_length = maxf(1.0, acc)
	segments[seg_id] = seg

	if not outgoing_by_node.has(from_n):
		outgoing_by_node[from_n] = []
	outgoing_by_node[from_n].append(seg_id)


func lane_lateral_offset(seg: DirectedSegment, lane_idx: int) -> float:
	# Right-hand traffic (China standard): vehicles drive on the right side of centerline (+right)
	if seg.is_one_way_centered:
		var half := (float(seg.lanes) - 1.0) * 0.5
		return (float(lane_idx) - half) * seg.lane_width
	return (float(lane_idx) + 0.5) * seg.lane_width


func _warm_populate(target_count: int) -> void:
	var seg_keys: Array = segments.keys()
	var spawned := 0
	var attempts := 0
	while spawned < target_count and attempts < target_count * 6:
		attempts += 1
		var sid: String = seg_keys[_rng.randi() % seg_keys.size()]
		var seg: DirectedSegment = segments[sid]
		if seg.total_length < 28.0:
			continue
		var lane := _rng.randi() % seg.lanes
		var d := _rng.randf_range(12.0, seg.total_length - 14.0)
		if not _is_spot_clear(sid, lane, d, 18.0):
			continue
		var v := _acquire_vehicle()
		if v == null:
			break
		var lat := lane_lateral_offset(seg, lane)
		v.reset_for_spawn(sid, lane, lat, d, seg.speed_limit_mps * _rng.randf_range(0.6, 0.92))
		_apply_vehicle_transform(v, seg)
		spawned += 1


func _acquire_vehicle() -> VehicleAgent:
	for v in vehicles:
		if not v.active:
			total_spawned += 1
			return v
	return null


func _is_spot_clear(seg_id: String, lane: int, dist: float, min_gap: float) -> bool:
	var seg: DirectedSegment = segments.get(seg_id, null)
	if seg == null:
		return false
	var test_pos: Vector3 = seg.sample_pose(dist, lane_lateral_offset(seg, lane))["pos"]
	var min_d2 := (min_gap * 0.65) * (min_gap * 0.65)
	for v in vehicles:
		if not v.active:
			continue
		if v.segment_id == seg_id and v.lane_idx == lane and absf(v.dist_along - dist) < min_gap:
			return false
		var dx := v.global_position.x - test_pos.x
		var dz := v.global_position.z - test_pos.z
		if dx * dx + dz * dz < min_d2:
			return false
	return true


func add_obstacle(obs: RoadObstacle) -> void:
	if not obstacles.has(obs.event_id):
		obstacles[obs.event_id] = []
	obstacles[obs.event_id].append(obs)


func remove_obstacles(event_id: String) -> void:
	obstacles.erase(event_id)


func step(delta: float, night_t: float) -> void:
	var dt := minf(delta, 0.05)
	sim_time += dt

	_update_signals(dt)
	_balance_population(dt)
	_step_vehicles(dt, night_t)

	_flow_sample_accum += dt
	if _flow_sample_accum >= 1.0:
		_flow_sample_accum = 0.0
		_compute_camera_flow_stats()


func _detect_signal_phase_mask(nid: String) -> Array[bool]:
	## Inspects incoming/outgoing segments at nid to determine which of the 4 phases
	## [NS_STRAIGHT, NS_LEFT, EW_STRAIGHT, EW_LEFT] actually have valid road movements!
	var mask: Array[bool] = [false, false, false, false]
	var outs: Array = outgoing_by_node.get(nid, [])
	for sid in segments.keys():
		var seg: DirectedSegment = segments[sid]
		if seg.to_node != nid:
			continue
		var in_fwd := (seg.points[seg.points.size() - 1] - seg.points[seg.points.size() - 2])
		in_fwd.y = 0.0
		in_fwd = in_fwd.normalized()
		var is_ns := absf(in_fwd.z) >= absf(in_fwd.x)
		for oid in outs:
			var oseg: DirectedSegment = segments[oid]
			if oseg.base_road_id == seg.base_road_id:
				continue
			var out_fwd := (oseg.points[1] - oseg.points[0])
			out_fwd.y = 0.0
			out_fwd = out_fwd.normalized()
			var dot_f := in_fwd.dot(out_fwd)
			var cross_y := in_fwd.x * out_fwd.z - in_fwd.z * out_fwd.x
			if absf(cross_y) < 0.32 and dot_f > 0.6:
				mask[0 if is_ns else 2] = true # Straight movement exists
			elif cross_y < -0.32:
				mask[1 if is_ns else 3] = true # Left-turn movement exists
			elif cross_y > 0.32:
				mask[0 if is_ns else 2] = true # Right-turn shares Straight phase
	# Guarantee at least one phase is enabled
	if not (mask[0] or mask[1] or mask[2] or mask[3]):
		return [true, false, true, false]
	return mask


func _update_signals(dt: float) -> void:
	## Collect live approach queues & intersection box occupancy for every signalized node,
	## advance SignalController (4-phase + actuated + clearance interlock), and update 3D lamps!
	var queues_by_node: Dictionary = {}
	var box_occ_by_node: Dictionary = {}
	for nid in signal_configs.keys():
		queues_by_node[nid] = [0, 0, 0, 0] # [ns_s, ns_l, ew_s, ew_l]
		box_occ_by_node[nid] = 0

	for v in vehicles:
		if not v.active or v.is_crashed or v.is_burning:
			continue
		if v.in_turn_arc:
			if box_occ_by_node.has(v.turn_node_id):
				box_occ_by_node[v.turn_node_id] = int(box_occ_by_node[v.turn_node_id]) + 1
			continue
		var seg: DirectedSegment = segments.get(v.segment_id, null)
		if seg == null or not queues_by_node.has(seg.to_node):
			continue
		var dist_to_stop := seg.total_length - 17.2 - v.length_m * 0.5 - v.dist_along
		if dist_to_stop > -1.0 and dist_to_stop < 46.0:
			var end_dir := (seg.points[seg.points.size() - 1] - seg.points[seg.points.size() - 2])
			var is_ns := absf(end_dir.z) >= absf(end_dir.x)
			var is_left := (v.planned_turn_dir < 0) or (v.planned_next_seg == "" and v.lane_idx == 0 and seg.lanes >= 2)
			var q_idx := (1 if is_left else 0) if is_ns else (3 if is_left else 2)
			queues_by_node[seg.to_node][q_idx] += 1

	signal_ctrl.step(dt, queues_by_node, box_occ_by_node)
	signal_states = signal_ctrl.get_telemetry_snapshot()
	if _road_builder:
		for nid in signal_configs.keys():
			_road_builder.update_signal_visuals(nid, signal_ctrl.get_aspects(nid))


func apply_signal_command(node_id: String, params: Dictionary) -> Dictionary:
	var res: Dictionary = signal_ctrl.apply_command(node_id, params)
	signal_states = signal_ctrl.get_telemetry_snapshot()
	if _road_builder:
		for nid in signal_configs.keys():
			_road_builder.update_signal_visuals(nid, signal_ctrl.get_aspects(nid))
	return res


func _balance_population(dt: float) -> void:
	var active_cnt := 0
	for v in vehicles:
		if v.active:
			active_cnt += 1

	var desired := int(clampf(135.0 * traffic_density, 40.0, float(POOL_SIZE - 15)))
	if active_cnt >= desired:
		return

	_spawn_accum += dt * (4.5 * traffic_density)
	while _spawn_accum >= 1.0 and active_cnt < desired:
		_spawn_accum -= 1.0
		if portal_entry_segments.is_empty():
			break
		var sid: String = portal_entry_segments[_rng.randi() % portal_entry_segments.size()]
		var seg: DirectedSegment = segments[sid]
		var lane := _rng.randi() % seg.lanes
		if _is_spot_clear(sid, lane, 8.0, 16.0):
			var v := _acquire_vehicle()
			if v == null:
				break
			var lat := lane_lateral_offset(seg, lane)
			v.reset_for_spawn(sid, lane, lat, 6.0, seg.speed_limit_mps * 0.78)
			_apply_vehicle_transform(v, seg)
			active_cnt += 1


func _step_vehicles(dt: float, night_t: float) -> void:
	# Group active vehicles by segment for O(N) fast car-following queries
	var by_seg: Dictionary = {}
	for v in vehicles:
		if not v.active:
			continue
		if not by_seg.has(v.segment_id):
			by_seg[v.segment_id] = []
		by_seg[v.segment_id].append(v)

	for v in vehicles:
		if not v.active:
			continue
		var seg: DirectedSegment = segments.get(v.segment_id, null)
		if seg == null:
			v.deactivate()
			continue

		if v.is_crashed or v.is_stopped_anomaly or v.is_burning:
			v.speed_mps = maxf(0.0, v.speed_mps - 10.0 * dt)
			v._braking_now = true
			v.update_visuals(dt, night_t, seg.is_tunnel)
			continue

		# Wrong-way vehicle travels in reverse along segment
		if v.wrong_way:
			v.speed_mps = lerpf(v.speed_mps, 16.5, dt * 2.0)
			v.dist_along -= v.speed_mps * dt
			if v.dist_along <= 2.0:
				v.deactivate()
				total_despawned += 1
				continue
			_apply_vehicle_transform(v, seg)
			v.update_visuals(dt, night_t, seg.is_tunnel)
			continue

		# Handle active smooth quadratic Bezier intersection turning arc!
		if v.in_turn_arc:
			var next_seg: DirectedSegment = segments.get(v.planned_next_seg, null)
			if next_seg == null:
				v.in_turn_arc = false
				v.turn_node_id = ""
				v.deactivate()
				total_despawned += 1
				continue
			v.waiting_at_signal = false
			var turn_v_cap := 7.8 if v.planned_turn_dir != 0 else minf(v.max_speed_mps, next_seg.speed_limit_mps)
			var t_conf := _check_world_conflict(v, seg, true)
			var t_gap: float = t_conf["gap"]
			var t_lead: float = t_conf["lead_speed"]
			var t_dv := v.speed_mps - t_lead
			var t_sstar := 2.2 + maxf(0.0, v.speed_mps * 1.0 + (v.speed_mps * t_dv) / (2.0 * sqrt(v.max_accel * v.comfort_decel)))
			var t_acc := clampf(v.max_accel * (1.0 - pow(v.speed_mps / maxf(1.0, turn_v_cap), 4.0) - (pow(t_sstar / maxf(0.35, t_gap), 2.0) if t_gap < 28.0 else 0.0)), -9.0, v.max_accel)
			v.speed_mps = clampf(v.speed_mps + t_acc * dt, 0.0, turn_v_cap)
			if t_gap < 0.70:
				v.speed_mps = 0.0
			# Turn-arc deadlock failsafe: a vehicle committed inside an intersection must NEVER freeze permanently!
			if v.speed_mps < 0.4:
				v.stuck_timer += dt
				if v.stuck_timer > 8.0:
					v.speed_mps = minf(turn_v_cap, 4.5) # Gently creep forward to clear the intersection box
				if v.stuck_timer > 18.0:
					deadlock_recoveries += 1
					v.in_turn_arc = false
					v.turn_node_id = ""
					v.deactivate()
					total_despawned += 1
					continue
			else:
				v.stuck_timer = maxf(0.0, v.stuck_timer - dt * 2.0)

			v._braking_now = t_acc < -1.0 or v.speed_mps < 0.7
			v._turn_signal = v.planned_turn_dir
			v.turn_progress += v.speed_mps * dt

			if v.turn_progress >= v.turn_length:
				var rem := v.turn_progress - v.turn_length
				v.in_turn_arc = false
				v.turn_node_id = ""
				v.segment_id = v.planned_next_seg
				v.lane_idx = v.planned_next_lane
				v.target_lane_idx = v.planned_next_lane
				v.lane_offset_cur = lane_lateral_offset(next_seg, v.planned_next_lane)
				v.dist_along = minf(v.turn_exit_dist + rem, next_seg.total_length * 0.85)
				v.planned_next_seg = ""
				v.planned_turn_dir = 0
				v._turn_signal = 0
				_apply_vehicle_transform(v, next_seg)
			else:
				var u := clampf(v.turn_progress / maxf(0.5, v.turn_length), 0.0, 1.0)
				var omt := 1.0 - u
				var pos := omt * omt * v.turn_p0 + 2.0 * omt * u * v.turn_p1 + u * u * v.turn_p2
				var tan_v := 2.0 * omt * (v.turn_p1 - v.turn_p0) + 2.0 * u * (v.turn_p2 - v.turn_p1)
				if tan_v.length_squared() < 0.001:
					tan_v = v.cur_fwd_xz
				else:
					tan_v = tan_v.normalized()
				v.cur_fwd_xz = Vector3(tan_v.x, 0.0, tan_v.z).normalized()
				v.global_position = pos + Vector3(0.0, 0.05, 0.0)
				v.look_at(v.global_position + tan_v * 5.0, Vector3.UP)
			v.update_visuals(dt, night_t, next_seg.is_tunnel)
			continue

		# Pre-plan next segment & activate turn signal 50m before any junction!
		var dist_rem := seg.total_length - v.dist_along
		if dist_rem < 52.0 and v.planned_next_seg == "" and not portal_node_ids.has(seg.to_node):
			_plan_next_segment(v, seg)
		if dist_rem < 38.0 and v.planned_turn_dir != 0:
			v._turn_signal = v.planned_turn_dir

		# Normal IDM Car-Following + Obstacle + Traffic Light + Global 3D Conflict Check
		var desired_v := minf(v.max_speed_mps, seg.speed_limit_mps)
		if dist_rem < 26.0 and v.planned_turn_dir != 0:
			desired_v = minf(desired_v, 7.8) # Smooth realistic deceleration before 90-deg turns!
		var min_gap := 999.0
		var lead_speed := desired_v
		var blocked_by_static_obstacle := false

		# 1. Check vehicles ahead in same lane on same segment
		var seg_list: Array = by_seg.get(v.segment_id, [])
		for other in seg_list:
			if other == v or other.in_turn_arc:
				continue
			if other.lane_idx != v.lane_idx and other.target_lane_idx != v.lane_idx:
				continue
			var gap: float = other.dist_along - v.dist_along - (other.length_m + v.length_m) * 0.5
			if gap > -1.2 and gap < min_gap:
				min_gap = maxf(0.25, gap)
				lead_speed = other.speed_mps if not other.wrong_way else 0.0

		# 1b. Global 3D World-XZ Forward-Corridor Anti-Clipping & Priority Yield Check!
		# Prevents vehicles on merging/crossing segments or roundabout from EVER clipping each other!
		var wconf := _check_world_conflict(v, seg, false)
		if float(wconf["gap"]) < min_gap:
			min_gap = float(wconf["gap"])
			lead_speed = float(wconf["lead_speed"])

		# 2. Check event obstacles on this segment (fire, crash, debris, cones, pedestrian)
		for eid in obstacles.keys():
			for obs: RoadObstacle in obstacles[eid]:
				if obs.segment_id != v.segment_id:
					continue
				var affects_lane: bool = obs.blocked_lanes.is_empty() or obs.blocked_lanes.has(v.lane_idx)
				if not affects_lane:
					continue
				var ogap: float = obs.dist_m - v.dist_along - obs.radius_m - v.length_m * 0.5
				if ogap > -2.0 and ogap < 80.0:
					if obs.speed_cap_mps > 0.1:
						desired_v = minf(desired_v, obs.speed_cap_mps)
					elif ogap < min_gap:
						min_gap = maxf(0.4, ogap)
						lead_speed = 0.0
						blocked_by_static_obstacle = true

		# 3. Exact 4-Phase GB 14886 Stop-Line Control at signalized intersections!
		#    - Straight: obeys NS_STRAIGHT / EW_STRAIGHT green
		#    - Left Turn: obeys dedicated protected NS_LEFT / EW_LEFT green (ZERO opposing conflict!)
		#    - Right Turn: proceeds on green, OR cautiously yields & turns on red if clear (中国右转礼让规则)
		#    - Yellow-Box Anti-Gridlock: NEVER enters intersection if exit lane is congested!
		var at_red_light := false
		v.waiting_at_signal = false
		if signal_ctrl.has_node(seg.to_node):
			var dist_to_stop := seg.total_length - 17.2 - v.length_m * 0.5 - v.dist_along
			if dist_to_stop > -0.5 and dist_to_stop < 52.0:
				var end_dir := (seg.points[seg.points.size() - 1] - seg.points[seg.points.size() - 2]).normalized()
				var is_ns := absf(end_dir.z) >= absf(end_dir.x)
				var aspect: String = signal_ctrl.get_movement_aspect(seg.to_node, is_ns, v.planned_turn_dir)
				var should_stop := false
				if aspect == "red":
					if v.planned_turn_dir > 0 and dist_to_stop < 12.0:
						# Chinese GB 14886 Right-Turn-on-Red: slow down and yield if cross/exit traffic is present!
						desired_v = minf(desired_v, 5.2)
						if not _is_right_turn_clear(v, seg):
							should_stop = true
					else:
						should_stop = true
				elif aspect == "yellow":
					# Realistic dilemma-zone rule: stop cleanly if > 3.5m before stop line; commit if already crossing!
					if dist_to_stop > 3.5:
						should_stop = true
				# Yellow-box anti-gridlock: NEVER enter intersection if target outgoing lane is jammed!
				if not should_stop and dist_to_stop < 7.5 and v.planned_next_seg != "":
					if not _is_exit_clear(v.planned_next_seg, v.planned_next_lane):
						should_stop = true
				if should_stop:
					at_red_light = true
					v.waiting_at_signal = (dist_to_stop < 28.0)
					if dist_to_stop < min_gap:
						min_gap = maxf(0.3, dist_to_stop)
						lead_speed = 0.0

		# 4. MOBIL-inspired Lane Change around obstacles or slow vehicles (skip within 45m of signalized intersection!)
		var lc_min_rem := 45.0 if signal_ctrl.has_node(seg.to_node) else 32.0
		if dist_rem > lc_min_rem and seg.lanes > 1 and v.lane_idx == v.target_lane_idx:
			var want_lc := blocked_by_static_obstacle or (min_gap < 22.0 and lead_speed < desired_v * 0.45 and not at_red_light)
			# Natural mid-block route pre-sorting before signalized intersections (balances left-turn vs straight/right queues!)
			if not want_lc and signal_ctrl.has_node(seg.to_node) and dist_rem > 55.0 and dist_rem < 115.0 and _rng.randf() < dt * 0.16:
				want_lc = true
			if want_lc:
				for cand in [v.lane_idx - 1, v.lane_idx + 1]:
					if cand >= 0 and cand < seg.lanes:
						if _can_change_lane(seg, seg_list, v, cand):
							v._turn_signal = -1 if cand < v.lane_idx else 1
							v.target_lane_idx = cand
							v.planned_next_seg = "" # Re-plan turn for new lane
							break

		# Smooth lateral interpolation toward target lane
		var target_lat := lane_lateral_offset(seg, v.target_lane_idx)
		if absf(target_lat - v.lane_offset_cur) > 0.04:
			var lat_step := clampf(target_lat - v.lane_offset_cur, -2.4 * dt, 2.4 * dt)
			v.lane_offset_cur += lat_step
			if absf(target_lat - v.lane_offset_cur) < 0.45:
				v.lane_idx = v.target_lane_idx
		else:
			v.lane_idx = v.target_lane_idx
			if dist_rem >= 36.0:
				v._turn_signal = 0

		# IDM longitudinal acceleration + hard bumper anti-overlap safety clamp!
		var dv := v.speed_mps - lead_speed
		var s0 := 2.6
		var T := 1.25
		var s_star := s0 + maxf(0.0, v.speed_mps * T + (v.speed_mps * dv) / (2.0 * sqrt(v.max_accel * v.comfort_decel)))
		var free_term := pow(v.speed_mps / maxf(1.0, desired_v), 4.0)
		var int_term := pow(s_star / maxf(0.35, min_gap), 2.0) if min_gap < 90.0 else 0.0
		var accel := clampf(v.max_accel * (1.0 - free_term - int_term), -9.0, v.max_accel)

		v.speed_mps = clampf(v.speed_mps + accel * dt, 0.0, desired_v)
		if min_gap < 0.65:
			v.speed_mps = 0.0
		v._braking_now = accel < -1.1 or v.speed_mps < 0.8
		v.dist_along += v.speed_mps * dt

		# Anti-deadlock watchdog (never recycles event-locked vehicles or legal red-light waiters)
		if v.speed_mps < 0.3 and not at_red_light and not blocked_by_static_obstacle:
			v.stuck_timer += dt
			if v.stuck_timer > 36.0:
				deadlock_recoveries += 1
				v.deactivate()
				total_despawned += 1
				continue
		else:
			v.stuck_timer = maxf(0.0, v.stuck_timer - dt * 2.0)

		# Begin smooth quadratic Bezier turn at junction entry (~13.5m before signal/merge/roundabout node!)
		var to_kind: String = node_kinds.get(seg.to_node, "")
		var junc_trim := 13.5 if to_kind in ["signal", "merge", "roundabout"] else 0.0
		if junc_trim > 0.0 and v.dist_along >= seg.total_length - junc_trim and seg.total_length > junc_trim * 2.2:
			if v.planned_next_seg == "":
				_plan_next_segment(v, seg)
			if v.planned_next_seg != "" and _begin_intersection_turn(v, seg, junc_trim):
				v.update_visuals(dt, night_t, seg.is_tunnel)
				continue

		# Direct transition at straight road continuations or Portal despawn
		if v.dist_along >= seg.total_length:
			var overflow := v.dist_along - seg.total_length
			if not _transition_next_segment(v, seg, overflow):
				v.deactivate()
				total_despawned += 1
				continue
			seg = segments[v.segment_id]

		_apply_vehicle_transform(v, seg)
		v.update_visuals(dt, night_t, seg.is_tunnel)


func _can_change_lane(seg: DirectedSegment, seg_list: Array, veh: VehicleAgent, cand_lane: int) -> bool:
	# Check if candidate lane itself is blocked by a static obstacle right ahead
	for eid in obstacles.keys():
		for obs in obstacles[eid]:
			if obs.segment_id == seg.id and obs.speed_cap_mps <= 0.1:
				if obs.blocked_lanes.is_empty() or obs.blocked_lanes.has(cand_lane):
					if absf(obs.dist_m - veh.dist_along) < 35.0:
						return false
	for other in seg_list:
		if other == veh:
			continue
		if other.lane_idx == cand_lane or other.target_lane_idx == cand_lane:
			if absf(other.dist_along - veh.dist_along) < (other.length_m + veh.length_m) * 0.8 + 7.0:
				return false
	return true


func _other_has_strict_priority(v: VehicleAgent, seg: DirectedSegment, in_turn: bool, other: VehicleAgent, oseg: DirectedSegment) -> bool:
	## Mathematically ANTISYMMETRIC total-order priority relation:
	## NEVER can both _other_has_strict_priority(A, B) AND _other_has_strict_priority(B, A) be true!
	## Completely eliminates symmetric mutual deadlock at all intersections, merges, and Roundabout R1!
	# 1. Vehicle already committed inside intersection/turn box ALWAYS clears first
	if in_turn != other.in_turn_arc:
		return other.in_turn_arc
	# 2. Mainline (roundabout / expressway / bridge) ALWAYS beats feeder (ramp / urban)
	var my_rank := 2 if seg.road_type in ["roundabout", "expressway", "bridge", "overpass"] else 1
	var o_rank := 2 if (oseg != null and oseg.road_type in ["roundabout", "expressway", "bridge", "overpass"]) else 1
	if my_rank != o_rank:
		return o_rank > my_rank
	# 3. If both in turn arc, vehicle further along its turn clears first
	if in_turn and other.in_turn_arc and absf(other.turn_progress - v.turn_progress) > 1.5:
		return other.turn_progress > v.turn_progress
	# 4. Strict deterministic tie-breaker (total order)
	return other.vehicle_id < v.vehicle_id


func _check_world_conflict(v: VehicleAgent, seg: DirectedSegment, in_turn: bool) -> Dictionary:
	## Global 3D World-XZ Forward-Corridor Anti-Clipping & Deadlock-Free Priority Yield Guard!
	var min_gap := 999.0
	var lead_spd := v.max_speed_mps
	var my_pos := Vector2(v.global_position.x, v.global_position.z)
	var my_fwd := Vector2(v.cur_fwd_xz.x, v.cur_fwd_xz.z)
	if my_fwd.length_squared() < 0.01:
		return {"gap": min_gap, "lead_speed": lead_spd}
	my_fwd = my_fwd.normalized()
	var my_right := Vector2(-my_fwd.y, my_fwd.x)
	var my_y := v.global_position.y
	var my_is_feeder := seg.road_type in ["ramp", "urban"]

	for other in vehicles:
		if not other.active or other == v:
			continue
		# Skip vehicles on different vertical levels (overpass 5.2m vs ground 0m!)
		if absf(other.global_position.y - my_y) > 2.2:
			continue
		var rel := Vector2(other.global_position.x - my_pos.x, other.global_position.z - my_pos.y)
		var d2 := rel.length_squared()
		if d2 > 625.0: # > 25m away
			continue
		# Skip same-segment non-turning vehicles (already handled by longitudinal IDM)
		if not in_turn and not other.in_turn_arc and other.segment_id == v.segment_id:
			continue
		# Never brake for a vehicle legally stopped behind a red light on another leg
		if other.waiting_at_signal and not other.in_turn_arc:
			continue

		var fwd_dist := rel.dot(my_fwd)
		var lat_dist := absf(rel.dot(my_right))
		var o_fwd := Vector2(other.cur_fwd_xz.x, other.cur_fwd_xz.z)
		if o_fwd.length_squared() > 0.01:
			o_fwd = o_fwd.normalized()
		var align := my_fwd.dot(o_fwd)
		var safe_lat := (v.width_m + other.width_m) * 0.54 + 0.55
		var safe_len := (v.length_m + other.length_m) * 0.52

		# Ignore parallel/opposing vehicles passing safely in adjacent lanes or opposing protected left turns
		if align < -0.55 and lat_dist > (v.width_m + other.width_m) * 0.50:
			continue

		# 1. Direct forward-corridor conflict
		if fwd_dist > -0.4 and fwd_dist < 22.0 and lat_dist < safe_lat:
			var clear_gap := fwd_dist - safe_len
			if clear_gap < min_gap:
				var oseg: DirectedSegment = segments.get(other.segment_id, null)
				var should_yield := false
				if align > 0.65:
					# Same-direction car-following: vehicle strictly behind always yields to vehicle ahead
					should_yield = fwd_dist > 0.2
				else:
					# Crossing / merging conflict: strictly antisymmetric priority prevents mutual deadlock!
					# Exception: if `other` is physically stationary right across our bumper (< 2.5m), still brake to avoid clipping
					var other_blocked_in_front := (other.speed_mps < 0.4 and clear_gap < 2.2 and fwd_dist > 0.5)
					should_yield = _other_has_strict_priority(v, seg, in_turn, other, oseg) or (other_blocked_in_front and not in_turn)
				if should_yield:
					min_gap = maxf(0.2, clear_gap)
					lead_spd = other.speed_mps * maxf(0.0, align)

		# 2. Unsignalized Roundabout / Expressway Merge Yield (feeder yields to oncoming mainline!)
		elif not in_turn and not signal_ctrl.has_node(seg.to_node) and (seg.total_length - v.dist_along) < 22.0 and my_is_feeder:
			var oseg2: DirectedSegment = segments.get(other.segment_id, null)
			if oseg2 != null and oseg2.road_type in ["roundabout", "expressway"] and fwd_dist > -2.0 and fwd_dist < 16.0 and lat_dist < 11.0:
				var to_me := (-rel).normalized()
				if o_fwd.dot(to_me) > 0.40 and other.speed_mps > 1.8:
					var stop_g := maxf(0.3, (seg.total_length - 14.0 - v.length_m * 0.5) - v.dist_along)
					if stop_g < min_gap:
						min_gap = stop_g
						lead_spd = 0.0

	return {"gap": min_gap, "lead_speed": lead_spd}


func _is_right_turn_clear(v: VehicleAgent, seg: DirectedSegment) -> bool:
	## Chinese GB 14886 Right-Turn-on-Red safety check: verify target outgoing lane AND immediate intersection corner are clear!
	if v.planned_next_seg == "":
		return false
	if not _is_exit_clear(v.planned_next_seg, v.planned_next_lane):
		return false
	var npos: Vector3 = node_positions.get(seg.to_node, v.global_position)
	for other in vehicles:
		if not other.active or other == v:
			continue
		# Yield to any vehicle currently moving through the intersection box or approaching fast on the crossing green!
		if other.in_turn_arc and other.turn_node_id == seg.to_node:
			return false
		if other.segment_id == v.planned_next_seg and other.dist_along < 20.0:
			return false
		var oseg: DirectedSegment = segments.get(other.segment_id, null)
		if oseg != null and oseg.to_node == seg.to_node and oseg.base_road_id != seg.base_road_id:
			var rem := oseg.total_length - other.dist_along
			if rem < 28.0 and other.speed_mps > 3.0 and other.global_position.distance_squared_to(npos) < 900.0:
				return false
	return true


func _is_exit_clear(next_seg_id: String, next_lane: int) -> bool:
	var nseg: DirectedSegment = segments.get(next_seg_id, null)
	if nseg == null:
		return true
	for other in vehicles:
		if not other.active or other.in_turn_arc:
			continue
		if other.segment_id == next_seg_id and other.lane_idx == next_lane:
			if other.dist_along < 26.0 and other.speed_mps < 2.0:
				return false
	return true


func _plan_next_segment(v: VehicleAgent, cur_seg: DirectedSegment) -> void:
	var cands: Array = outgoing_by_node.get(cur_seg.to_node, [])
	if cands.is_empty():
		return

	var cur_end_fwd := (cur_seg.points[cur_seg.points.size() - 1] - cur_seg.points[cur_seg.points.size() - 2])
	cur_end_fwd.y = 0.0
	cur_end_fwd = cur_end_fwd.normalized()

	var straight_cands: Array[String] = []
	var left_cands: Array[String] = []
	var right_cands: Array[String] = []
	var fallback_cands: Array[String] = []

	for cid in cands:
		var cseg: DirectedSegment = segments[cid]
		if cseg.base_road_id == cur_seg.base_road_id:
			continue # Never immediate U-turn back onto same road
		var cfwd := (cseg.points[1] - cseg.points[0])
		cfwd.y = 0.0
		cfwd = cfwd.normalized()
		var dot_f := cur_end_fwd.dot(cfwd)
		if dot_f < -0.55:
			fallback_cands.append(cid) # Forbid >125 deg hairpin unless no other exit exists
			continue
		# In XZ (X right, Z south): cross_y = cur.x * next.z - cur.z * next.x (>0 = right turn, <0 = left turn!)
		var cross_y := cur_end_fwd.x * cfwd.z - cur_end_fwd.z * cfwd.x
		if absf(cross_y) < 0.32 and dot_f > 0.6:
			straight_cands.append(cid)
		elif cross_y < 0.0:
			left_cands.append(cid)
		else:
			right_cands.append(cid)

	# Strict Chinese GB 5768 Channelized Lanes at Signalized Intersections (matches painted pavement arrows!):
	#   Lane 0 (Inner/Left) -> Dedicated Left-Turn (or Straight at 3-way T-junctions without a left exit!)
	#   Lane 1 (Outer/Right) -> Straight + Right-Turn (NEVER blocks or crosses left-turners!)
	var pool: Array[String] = []
	var is_signal: bool = signal_ctrl.has_node(cur_seg.to_node)
	if is_signal and cur_seg.lanes >= 2:
		if v.lane_idx == 0:
			if not left_cands.is_empty():
				pool.append_array(left_cands) # Pure protected left-turn lane!
			else:
				pool.append_array(straight_cands) # T-junction approach with no left exit
		else:
			# Straight (weighted 2:1) + Right-turn
			pool.append_array(straight_cands)
			pool.append_array(straight_cands)
			pool.append_array(right_cands)
	else:
		# Prefer going straight on expressways (65% straight, 35% branch)
		pool.append_array(straight_cands)
		pool.append_array(straight_cands)
		pool.append_array(left_cands)
		pool.append_array(right_cands)

	if pool.is_empty():
		pool.append_array(straight_cands)
		pool.append_array(left_cands)
		pool.append_array(right_cands)
	if pool.is_empty():
		pool.append_array(fallback_cands)
	if pool.is_empty():
		pool.append(cands[0])

	var chosen_id: String = pool[_rng.randi() % pool.size()]
	var chosen_seg: DirectedSegment = segments[chosen_id]
	var cfwd2 := (chosen_seg.points[1] - chosen_seg.points[0])
	cfwd2.y = 0.0; cfwd2 = cfwd2.normalized()
	var cross2 := cur_end_fwd.x * cfwd2.z - cur_end_fwd.z * cfwd2.x

	v.planned_next_seg = chosen_id
	v.planned_next_lane = mini(v.lane_idx, chosen_seg.lanes - 1)
	if absf(cross2) < 0.30:
		v.planned_turn_dir = 0
	elif cross2 < 0.0:
		v.planned_turn_dir = -1
	else:
		v.planned_turn_dir = 1


func _begin_intersection_turn(v: VehicleAgent, cur_seg: DirectedSegment, trim_m: float) -> bool:
	var next_seg: DirectedSegment = segments.get(v.planned_next_seg, null)
	if next_seg == null or next_seg.total_length < trim_m * 1.4:
		return false

	var entry_pose := cur_seg.sample_pose(v.dist_along, v.lane_offset_cur)
	var exit_d := minf(trim_m, next_seg.total_length * 0.35)
	var exit_lat := lane_lateral_offset(next_seg, v.planned_next_lane)
	var exit_pose := next_seg.sample_pose(exit_d, exit_lat)

	var p0: Vector3 = entry_pose["pos"]
	var p2: Vector3 = exit_pose["pos"]
	var f0: Vector3 = entry_pose["flat_fwd"]
	var f2: Vector3 = exit_pose["flat_fwd"]

	# Compute exact tangent intersection P1 for smooth circular-like quadratic Bezier arc!
	# For opposing protected left turns (China right-hand drive), shorten P1 slightly (0.76x)
	# so opposing left-turning vehicles pass cleanly nose-to-nose on the inside with >4.5m lateral clearance!
	var denom := f0.x * f2.z - f0.z * f2.x
	var p1 := (p0 + p2) * 0.5
	if absf(denom) > 0.15:
		var dx := p2.x - p0.x
		var dz := p2.z - p0.z
		var t_hit := (dx * f2.z - dz * f2.x) / denom
		var k_pull := 0.76 if v.planned_turn_dir < 0 else 0.94
		t_hit = clampf(t_hit * k_pull, 2.0, 24.0)
		p1 = Vector3(p0.x + f0.x * t_hit, (p0.y + p2.y) * 0.5, p0.z + f0.z * t_hit)

	# Approximate arc length by 6-segment chord sum
	var arc_len := 0.0
	var prev := p0
	for k in range(1, 7):
		var u := float(k) / 6.0
		var omt := 1.0 - u
		var pt := omt * omt * p0 + 2.0 * omt * u * p1 + u * u * p2
		arc_len += prev.distance_to(pt)
		prev = pt

	v.in_turn_arc = true
	v.turn_node_id = cur_seg.to_node
	v.turn_p0 = p0
	v.turn_p1 = p1
	v.turn_p2 = p2
	v.turn_length = maxf(2.0, arc_len)
	v.turn_progress = 0.0
	v.turn_exit_dist = exit_d
	if intersection_pass_counts.has(cur_seg.to_node):
		intersection_pass_counts[cur_seg.to_node] = int(intersection_pass_counts[cur_seg.to_node]) + 1
	return true


func _transition_next_segment(v: VehicleAgent, cur_seg: DirectedSegment, overflow: float) -> bool:
	if portal_node_ids.has(cur_seg.to_node):
		return false # Cleanly exited the map via a boundary Portal

	if v.planned_next_seg == "":
		_plan_next_segment(v, cur_seg)
	if v.planned_next_seg == "":
		return false

	var next_id := v.planned_next_seg
	var next_seg: DirectedSegment = segments[next_id]
	var next_lane := mini(v.planned_next_lane, next_seg.lanes - 1)
	v.segment_id = next_id
	v.lane_idx = next_lane
	v.target_lane_idx = next_lane
	v.lane_offset_cur = lane_lateral_offset(next_seg, next_lane)
	v.dist_along = minf(overflow, next_seg.total_length * 0.2)
	v.planned_next_seg = ""
	v.planned_turn_dir = 0
	return true


func _apply_vehicle_transform(v: VehicleAgent, seg: DirectedSegment) -> void:
	var pose := seg.sample_pose(v.dist_along, v.lane_offset_cur)
	var pos: Vector3 = pose["pos"]
	var fwd: Vector3 = pose["fwd"]
	if v.wrong_way:
		fwd = -fwd
	v.cur_fwd_xz = Vector3(fwd.x, 0.0, fwd.z).normalized()
	v.global_position = pos + Vector3(0.0, 0.05, 0.0)
	var look_target := v.global_position + fwd * 5.0
	if v.global_position.distance_squared_to(look_target) > 0.001:
		v.look_at(look_target, Vector3.UP)


func find_vehicle_near(world_pos: Vector3, max_radius: float = 55.0) -> VehicleAgent:
	var best: VehicleAgent = null
	var best_d2 := max_radius * max_radius
	for v in vehicles:
		if not v.active or v.locked_by_event != "" or v.is_crashed or v.is_burning:
			continue
		var d2 := v.global_position.distance_squared_to(world_pos)
		if d2 < best_d2:
			best_d2 = d2
			best = v
	return best


func find_nearest_segment_point(world_pos: Vector3, preferred_road_id: String = "") -> Dictionary:
	var best := {"segment_id": "", "dist_m": 0.0, "pos": world_pos, "dist_sq": 1e12}
	for sid in segments.keys():
		var seg: DirectedSegment = segments[sid]
		if preferred_road_id != "" and seg.base_road_id != preferred_road_id:
			continue
		for i in range(seg.points.size()):
			var d2 := seg.points[i].distance_squared_to(world_pos)
			if d2 < best["dist_sq"]:
				best = {
					"segment_id": sid,
					"dist_m": seg.cum_dist[i],
					"pos": seg.points[i],
					"dist_sq": d2,
				}
	# Fallback to global search if preferred road not found
	if best["segment_id"] == "" and preferred_road_id != "":
		return find_nearest_segment_point(world_pos, "")
	return best


func spawn_event_vehicle(seg_id: String, lane: int, dist_m: float, init_speed: float, wrong_way_flag: bool = false) -> VehicleAgent:
	var seg: DirectedSegment = segments.get(seg_id, null)
	if seg == null:
		return null
	var v := _acquire_vehicle()
	if v == null:
		# Reclaim a distant non-event vehicle
		for cand in vehicles:
			if cand.active and cand.locked_by_event == "":
				v = cand
				break
	if v == null:
		return null
	var clane := clampi(lane, 0, seg.lanes - 1)
	var lat := lane_lateral_offset(seg, clane)
	v.reset_for_spawn(seg_id, clane, lat, clampf(dist_m, 4.0, seg.total_length - 4.0), init_speed, wrong_way_flag)
	_apply_vehicle_transform(v, seg)
	return v


func _compute_camera_flow_stats() -> void:
	# Compute real-time per-camera traffic flow metrics inside each camera's monitoring cone
	for cam in _cameras_meta:
		var cid: String = cam["id"]
		var cpos := Vector3(cam["position"][0], cam["position"][1], cam["position"][2])
		var target := Vector3(cam["look_at"][0], cam["look_at"][1], cam["look_at"][2])
		var cam_fwd := Vector3(target.x - cpos.x, 0.0, target.z - cpos.z).normalized()
		var max_r := float(cam.get("range_m", 105.0))
		var cos_half := cos(deg_to_rad(float(cam.get("hfov_deg", 62.0)) * 0.55))

		var cnt := 0
		var speed_sum := 0.0
		for v in vehicles:
			if not v.active:
				continue
			var rel := Vector3(v.global_position.x - cpos.x, 0.0, v.global_position.z - cpos.z)
			var dist := rel.length()
			if dist < 6.0 or dist > max_r:
				continue
			if rel.normalized().dot(cam_fwd) >= cos_half:
				cnt += 1
				speed_sum += v.speed_mps * 3.6

		var avg_kmh := (speed_sum / float(cnt)) if cnt > 0 else 0.0
		var occ := clampf(float(cnt) / 14.0 * 100.0, 0.0, 100.0)
		var flow_vpm := (float(cnt) * (avg_kmh / 3.6) / max_r) * 60.0
		_cam_flow_stats[cid] = {
			"cam_id": cid,
			"vehicles_in_view": cnt,
			"avg_speed_kmh": snappedf(avg_kmh, 0.1),
			"occupancy_pct": snappedf(occ, 0.1),
			"flow_veh_per_min": snappedf(flow_vpm, 0.1),
		}


func get_telemetry_snapshot() -> Dictionary:
	var active_cnt := 0
	var avg_v := 0.0
	var sample_vehicles: Array = []
	for v in vehicles:
		if v.active:
			active_cnt += 1
			avg_v += v.speed_mps * 3.6
			sample_vehicles.append({
				"id": v.vehicle_id,
				"type": v.archetype,
				"x": snappedf(v.global_position.x, 0.1),
				"y_bp": snappedf(-v.global_position.z, 0.1),
				"speed_kmh": snappedf(v.speed_mps * 3.6, 0.1),
				"anomaly": v.locked_by_event != "",
			})
	return {
		"sim_time_s": snappedf(sim_time, 0.1),
		"active_vehicles": active_cnt,
		"avg_network_speed_kmh": snappedf(avg_v / maxf(1, active_cnt), 0.1),
		"traffic_density": traffic_density,
		"total_spawned": total_spawned,
		"total_despawned": total_despawned,
		"deadlock_recoveries": deadlock_recoveries,
		"intersection_pass_counts": intersection_pass_counts,
		"signals": signal_states,
		"camera_flows": _cam_flow_stats,
		"vehicles": sample_vehicles,
	}
