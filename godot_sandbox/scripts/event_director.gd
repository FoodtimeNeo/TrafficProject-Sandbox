class_name EventDirector
extends Node3D
## Manages all 7 realistic traffic incident categories + Vulkan VFX + Ground Truth projection:
##   1. vehicle_fire        (flickering volumetric fire shader, thick rising black smoke, embers, OmniLight3D)
##   2. collision           (rear_end / side_impact / rollover tumble, sparks, steam, debris, oil decal, secondary congestion)
##   3. congestion          (orange reflective cones + lane bottleneck + slowdown zone + brake-light queue)
##   4. stopped_vehicle     (lane/shoulder breakdown + hazard lights + white radiator steam + reflective triangle)
##   5. wrong_way           (oncoming vehicle traveling counter-flow with bright headlights)
##   6. road_debris         (wooden pallets, cardboard boxes, spare tires blocking lane)
##   7. pedestrian_intrusion(animated walking PBR pedestrian crossing roadway)

var _traffic: TrafficManager
var _cameras_meta: Dictionary = {} # cam_id -> dict
var _camera_nodes: Dictionary = {} # cam_id -> Camera3D
var _events_root: Node3D

var active_events: Dictionary = {} # event_id -> Dictionary
var _event_seq: int = 0
var _pedestrians: Array = [] # [{"node": Node3D, "start": Vector3, "end": Vector3, "t": float, "dir": float, "legs": Array}]
var _flicker_lights: Array = [] # [{"light": OmniLight3D, "base": float, "phase": float}]


func initialize(traffic: TrafficManager, net_data: Dictionary) -> void:
	_traffic = traffic
	for cam in net_data.get("cameras", []):
		_cameras_meta[cam["id"]] = cam
	_events_root = Node3D.new()
	_events_root.name = "ActiveEvents"
	add_child(_events_root)


func register_camera_nodes(cam_nodes: Dictionary) -> void:
	_camera_nodes = cam_nodes


func trigger_event(params: Dictionary) -> Dictionary:
	_event_seq += 1
	var event_id: String = params.get("event_id", "EVT-%04d" % _event_seq)
	var event_type: String = params.get("type", "vehicle_fire")
	var cam_id: String = params.get("camera_id", "cam06")
	var subtype: String = params.get("subtype", "rollover")
	var duration_s: float = float(params.get("duration_s", 0.0)) # 0 = persistent until cleared

	if not _cameras_meta.has(cam_id):
		cam_id = "cam06"
	var cam_meta: Dictionary = _cameras_meta[cam_id]
	var target_pt := _compute_camera_golden_point(cam_meta)
	var seg_hit := _traffic.find_nearest_segment_point(target_pt, cam_meta.get("primary_road", ""))
	var seg_id: String = seg_hit["segment_id"]
	var dist_m: float = float(seg_hit["dist_m"])
	var seg: TrafficManager.DirectedSegment = _traffic.segments[seg_id]

	var container := Node3D.new()
	container.name = event_id
	_events_root.add_child(container)

	var involved_vehicles: Array[VehicleAgent] = []
	var anchor_pos: Vector3 = seg.sample_pose(dist_m, _traffic.lane_lateral_offset(seg, 0))["pos"]
	var desc := ""

	match event_type:
		"vehicle_fire":
			var veh := _pick_or_spawn_vehicle(seg, dist_m, 0)
			veh.locked_by_event = event_id
			veh.is_burning = true
			veh.hazard_on = true
			veh.speed_mps = 0.0
			anchor_pos = veh.global_position
			involved_vehicles.append(veh)
			_attach_fire_vfx(container, anchor_pos)
			_register_obstacle(event_id, seg_id, veh.dist_along, [veh.lane_idx], anchor_pos, 6.5, 0.0)
			desc = "车辆起火（明火+滚滚浓烟+火光）"

		"collision":
			var v1 := _pick_or_spawn_vehicle(seg, dist_m, 0)
			var v2 := _traffic.spawn_event_vehicle(seg_id, mini(1, seg.lanes - 1), maxf(4.0, v1.dist_along - 4.8), 0.0)
			v1.locked_by_event = event_id
			v2.locked_by_event = event_id
			anchor_pos = (v1.global_position + v2.global_position) * 0.5
			involved_vehicles.append(v1)
			involved_vehicles.append(v2)

			var g_y := anchor_pos.y
			if subtype == "rollover":
				v1.trigger_crash_impulse(Vector3(1.8, 3.6, 1.2), Vector3(12.0, 48.0, 145.0), g_y)
				v2.trigger_crash_impulse(Vector3(-1.4, 1.8, -0.8), Vector3(-6.0, -35.0, 14.0), g_y)
				desc = "严重碰撞翻车事故（含碎片+漏油+次生拥堵）"
			elif subtype == "side_impact":
				v1.trigger_crash_impulse(Vector3(2.2, 1.5, 0.6), Vector3(4.0, 75.0, 18.0), g_y)
				v2.trigger_crash_impulse(Vector3(-1.8, 1.2, 1.4), Vector3(-5.0, -45.0, -10.0), g_y)
				desc = "侧面猛烈碰撞事故（多车道阻断）"
			else:
				v1.trigger_crash_impulse(Vector3(0.4, 1.4, 0.8), Vector3(-8.0, 22.0, 8.0), g_y)
				v2.trigger_crash_impulse(Vector3(-0.3, 1.0, -0.4), Vector3(10.0, -14.0, -6.0), g_y)
				desc = "追尾碰撞事故（双闪+白烟+次生拥堵）"

			_attach_collision_vfx(container, anchor_pos)
			# Block ALL lanes in this direction to induce authentic secondary congestion!
			_register_obstacle(event_id, seg_id, v1.dist_along, [], anchor_pos, 8.5, 0.0)

		"congestion":
			# Place construction cones narrowing lanes + slowdown zone + spawn queued cars upstream!
			var cone_dist := clampf(dist_m + 18.0, 10.0, seg.total_length - 5.0)
			var pose := seg.sample_pose(cone_dist, _traffic.lane_lateral_offset(seg, 0))
			anchor_pos = pose["pos"]
			_attach_congestion_cones(container, seg, cone_dist)
			_register_obstacle(event_id, seg_id, cone_dist, [0], anchor_pos, 5.0, 0.0)
			_register_obstacle(event_id, seg_id, maxf(4.0, cone_dist - 32.0), [], anchor_pos, 32.0, 1.8)
			# Inject 5 extra dense vehicles upstream so brake-light queue forms rapidly
			for k in range(5):
				var u_dist := maxf(4.0, cone_dist - 10.0 - k * 9.5)
				_traffic.spawn_event_vehicle(seg_id, k % seg.lanes, u_dist, 2.2)
			desc = "道路拥堵瓶颈（占道施工+低速刹车灯长龙）"

		"stopped_vehicle":
			var veh := _pick_or_spawn_vehicle(seg, dist_m, seg.lanes - 1)
			veh.locked_by_event = event_id
			veh.is_stopped_anomaly = true
			veh.hazard_on = true
			veh.speed_mps = 0.0
			anchor_pos = veh.global_position
			involved_vehicles.append(veh)
			_attach_breakdown_vfx(container, seg, veh)
			_register_obstacle(event_id, seg_id, veh.dist_along, [veh.lane_idx], anchor_pos, 5.0, 0.0)
			desc = "异常停车/车辆抛锚（双闪+水箱白烟+三角警示牌）"

		"wrong_way":
			var start_d := clampf(dist_m + 38.0, 12.0, seg.total_length - 4.0)
			var veh := _traffic.spawn_event_vehicle(seg_id, 0, start_d, 16.0, true)
			veh.locked_by_event = event_id
			anchor_pos = veh.global_position
			involved_vehicles.append(veh)
			desc = "车辆逆行（迎面大灯反向高速切入）"

		"road_debris":
			var pose := seg.sample_pose(dist_m, _traffic.lane_lateral_offset(seg, 0))
			anchor_pos = pose["pos"]
			_attach_road_debris(container, anchor_pos)
			_register_obstacle(event_id, seg_id, dist_m, [0], anchor_pos, 4.5, 0.0)
			desc = "道路抛洒物（木托盘/纸箱/散落轮胎占道）"

		"pedestrian_intrusion":
			var pose := seg.sample_pose(dist_m, 0.0)
			var right_v: Vector3 = pose["right"]
			var p_start: Vector3 = pose["pos"] - right_v * 8.0
			var p_end: Vector3 = pose["pos"] + right_v * 10.0
			anchor_pos = pose["pos"] + right_v * _traffic.lane_lateral_offset(seg, 0)
			_attach_pedestrian(container, event_id, p_start, p_end)
			_register_obstacle(event_id, seg_id, dist_m, [], anchor_pos, 4.0, 0.0)
			desc = "行人违规闯入机动车道（横穿逼停车辆）"

		_:
			desc = "未知事件"

	var rec := {
		"event_id": event_id,
		"type": event_type,
		"subtype": subtype,
		"camera_id": cam_id,
		"segment_id": seg_id,
		"description": desc,
		"world_pos": [snappedf(anchor_pos.x, 0.1), snappedf(anchor_pos.y, 0.1), snappedf(anchor_pos.z, 0.1)],
		"blueprint_xy": [snappedf(anchor_pos.x, 0.1), snappedf(-anchor_pos.z, 0.1)],
		"started_at_sim_s": snappedf(_traffic.sim_time, 0.2),
		"duration_s": duration_s,
		"node": container,
		"vehicles": involved_vehicles,
		"anchor_pos": anchor_pos,
	}
	active_events[event_id] = rec
	return _serialize_event(rec)


func clear_event(event_id: String) -> bool:
	if not active_events.has(event_id):
		return false
	var rec: Dictionary = active_events[event_id]
	var node: Node3D = rec["node"]
	if is_instance_valid(node):
		node.queue_free()
	for v in rec["vehicles"]:
		if is_instance_valid(v):
			v.deactivate()
	_traffic.remove_obstacles(event_id)
	_pedestrians = _pedestrians.filter(func(p): return p["event_id"] != event_id)
	_flicker_lights = _flicker_lights.filter(func(fl): return is_instance_valid(fl["light"]) and fl["event_id"] != event_id)
	active_events.erase(event_id)
	return true


func clear_all_events() -> void:
	for eid in active_events.keys().duplicate():
		clear_event(eid)


func step(delta: float) -> void:
	# 1. Flicker dynamic fire OmniLights
	for fl in _flicker_lights:
		var light: OmniLight3D = fl["light"]
		if not is_instance_valid(light):
			continue
		fl["phase"] += delta * 14.0
		var wave := 0.8 + 0.35 * sin(fl["phase"]) + 0.18 * cos(fl["phase"] * 2.7)
		light.light_energy = float(fl["base"]) * wave

	# 2. Animate intruding pedestrians walking back & forth across roadway
	for p in _pedestrians:
		var pnode: Node3D = p["node"]
		if not is_instance_valid(pnode):
			continue
		p["t"] += delta * 0.22 * float(p["dir"])
		if p["t"] >= 1.0:
			p["t"] = 1.0
			p["dir"] = -1.0
		elif p["t"] <= 0.0:
			p["t"] = 0.0
			p["dir"] = 1.0
		var pos: Vector3 = p["start"].lerp(p["end"], p["t"])
		pnode.global_position = pos
		var target: Vector3 = p["end"] if float(p["dir"]) > 0 else p["start"]
		if pos.distance_squared_to(target) > 0.01:
			pnode.look_at(target, Vector3.UP)
		# Swing legs & arms for convincing walk cycle
		var swing := sin(_traffic.sim_time * 8.5) * 28.0
		p["left_leg"].rotation_degrees.x = swing
		p["right_leg"].rotation_degrees.x = -swing
		p["left_arm"].rotation_degrees.x = -swing * 0.7
		p["right_arm"].rotation_degrees.x = swing * 0.7

	# 3. Auto-expire TTL events & track moving wrong-way vehicles
	for eid in active_events.keys().duplicate():
		var rec: Dictionary = active_events[eid]
		if rec["type"] == "wrong_way" and not rec["vehicles"].is_empty():
			var wv: VehicleAgent = rec["vehicles"][0]
			if is_instance_valid(wv) and wv.active:
				rec["anchor_pos"] = wv.global_position
			else:
				clear_event(eid)
				continue
		var dur: float = float(rec["duration_s"])
		if dur > 0.0 and (_traffic.sim_time - float(rec["started_at_sim_s"])) >= dur:
			clear_event(eid)


func get_active_events_ground_truth() -> Array:
	var out: Array = []
	for eid in active_events.keys():
		out.append(_serialize_event(active_events[eid]))
	return out


func _serialize_event(rec: Dictionary) -> Dictionary:
	var apos: Vector3 = rec["anchor_pos"]
	var vis_cams: Array = []
	var bboxes: Dictionary = {}

	# Exact 3D -> 2D Ground Truth Projection across all 30 cameras!
	for cid in _camera_nodes.keys():
		var cam: Camera3D = _camera_nodes[cid]
		if not is_instance_valid(cam):
			continue
		var dist := cam.global_position.distance_to(apos)
		if dist > 135.0 or cam.is_position_behind(apos):
			continue
		var p_center := cam.unproject_position(apos + Vector3(0, 1.1, 0))
		if p_center.x < -40 or p_center.x > 1320 or p_center.y < -40 or p_center.y > 760:
			continue
		# Project 8 corners of a 5m x 2.6m x 5m event volume
		var min_x := 1280.0
		var min_y := 720.0
		var max_x := 0.0
		var max_y := 0.0
		var half := Vector3(2.4, 1.4, 2.4)
		for sx in [-1.0, 1.0]:
			for sy in [0.0, 2.2]:
				for sz in [-1.0, 1.0]:
					var corner := apos + Vector3(sx * half.x, sy, sz * half.z)
					if cam.is_position_behind(corner):
						continue
					var uv := cam.unproject_position(corner)
					min_x = minf(min_x, uv.x)
					min_y = minf(min_y, uv.y)
					max_x = maxf(max_x, uv.x)
					max_y = maxf(max_y, uv.y)
		if max_x > min_x and max_y > min_y:
			vis_cams.append(cid)
			bboxes[cid] = [
				snappedf(clampf(min_x / 1280.0, 0.0, 1.0), 0.001),
				snappedf(clampf(min_y / 720.0, 0.0, 1.0), 0.001),
				snappedf(clampf(max_x / 1280.0, 0.0, 1.0), 0.001),
				snappedf(clampf(max_y / 720.0, 0.0, 1.0), 0.001),
			]

	return {
		"event_id": rec["event_id"],
		"type": rec["type"],
		"subtype": rec["subtype"],
		"target_camera": rec["camera_id"],
		"segment_id": rec["segment_id"],
		"description": rec["description"],
		"world_pos": [snappedf(apos.x, 0.1), snappedf(apos.y, 0.1), snappedf(apos.z, 0.1)],
		"blueprint_xy": [snappedf(apos.x, 0.1), snappedf(-apos.z, 0.1)],
		"started_at_sim_s": rec["started_at_sim_s"],
		"duration_s": rec["duration_s"],
		"visible_cameras": vis_cams,
		"bboxes_norm": bboxes,
	}


func _compute_camera_golden_point(cam_meta: Dictionary) -> Vector3:
	# Point ~34m directly in front of camera on the road surface (center of camera FOV!)
	var cpos := Vector3(cam_meta["position"][0], 0.0, cam_meta["position"][2])
	var tpos := Vector3(cam_meta["look_at"][0], 0.0, cam_meta["look_at"][2])
	var dir := (tpos - cpos).normalized()
	return cpos + dir * 34.0


func _pick_or_spawn_vehicle(seg: TrafficManager.DirectedSegment, dist_m: float, lane: int) -> VehicleAgent:
	var pose := seg.sample_pose(dist_m, _traffic.lane_lateral_offset(seg, lane))
	var near := _traffic.find_vehicle_near(pose["pos"], 22.0)
	if near != null and near.segment_id == seg.id:
		return near
	return _traffic.spawn_event_vehicle(seg.id, lane, dist_m, 0.0)


func _register_obstacle(event_id: String, seg_id: String, dist_m: float, lanes: Array[int], pos: Vector3, radius: float, speed_cap: float) -> void:
	var obs := TrafficManager.RoadObstacle.new()
	obs.event_id = event_id
	obs.segment_id = seg_id
	obs.dist_m = dist_m
	obs.blocked_lanes = lanes
	obs.world_pos = pos
	obs.radius_m = radius
	obs.speed_cap_mps = speed_cap
	_traffic.add_obstacle(obs)


# -------------------- Realistic Vulkan VFX Builders --------------------

func _attach_fire_vfx(parent: Node3D, pos: Vector3) -> void:
	var smoke_tex := AssetLoader.load_texture("textures/procedural/smoke_puff.png")
	var fire_tex := AssetLoader.load_texture("textures/procedural/fire_flame.png")
	var spark_tex := AssetLoader.load_texture("textures/procedural/spark_glow.png")

	# 1. Volumetric-looking HDR Flickering Flame Core Quads (triggers Vulkan Glow/Bloom!)
	var fire_shader := load("res://shaders/fire_flame.gdshader") as Shader
	if fire_shader and fire_tex:
		for off in [Vector3(0, 1.5, -0.6), Vector3(0.45, 1.35, 0.2), Vector3(-0.4, 1.4, 0.4)]:
			var fm := MeshInstance3D.new()
			var qm := QuadMesh.new()
			qm.size = Vector2(2.4, 3.0)
			fm.mesh = qm
			fm.position = pos + off
			var fmat := ShaderMaterial.new()
			fmat.shader = fire_shader
			fmat.set_shader_parameter("flame_tex", fire_tex)
			fmat.set_shader_parameter("intensity", 4.6)
			fm.material_override = fmat
			parent.add_child(fm)

	# 2. GPU Particle Flame Tongues
	var flame_p := GPUParticles3D.new()
	flame_p.position = pos + Vector3(0, 1.1, 0)
	flame_p.amount = 48
	flame_p.lifetime = 0.85
	var fpm := ParticleProcessMaterial.new()
	fpm.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
	fpm.emission_box_extents = Vector3(0.9, 0.3, 1.6)
	fpm.direction = Vector3(0, 1, 0)
	fpm.spread = 20.0
	fpm.initial_velocity_min = 2.2
	fpm.initial_velocity_max = 4.6
	fpm.gravity = Vector3(0.8, 2.2, 0.3)
	fpm.scale_min = 1.4
	fpm.scale_max = 2.6
	fpm.color = Color(1.0, 0.55, 0.10, 0.92)
	flame_p.process_material = fpm
	var f_draw := QuadMesh.new()
	f_draw.size = Vector2(1.4, 1.8)
	var f_mat := StandardMaterial3D.new()
	f_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	f_mat.blend_mode = BaseMaterial3D.BLEND_MODE_ADD
	f_mat.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
	f_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	f_mat.vertex_color_use_as_albedo = true
	f_mat.albedo_texture = fire_tex
	f_draw.material = f_mat
	flame_p.draw_pass_1 = f_draw
	parent.add_child(flame_p)

	# 3. Thick Billowing Black Smoke Plume (rises 20m+, drifts with wind — hallmark CV feature!)
	var smoke_p := GPUParticles3D.new()
	smoke_p.position = pos + Vector3(0, 2.2, 0)
	smoke_p.amount = 110
	smoke_p.lifetime = 4.8
	var spm := ParticleProcessMaterial.new()
	spm.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_SPHERE
	spm.emission_sphere_radius = 1.2
	spm.direction = Vector3(0.25, 1.0, 0.15)
	spm.spread = 20.0
	spm.initial_velocity_min = 3.2
	spm.initial_velocity_max = 5.4
	spm.gravity = Vector3(1.5, 1.1, 0.4) # Wind drift
	spm.scale_min = 2.8
	spm.scale_max = 6.8
	var grad := Gradient.new()
	grad.set_color(0, Color(0.05, 0.05, 0.06, 0.94))
	grad.add_point(0.55, Color(0.08, 0.08, 0.09, 0.88))
	grad.set_color(1, Color(0.18, 0.18, 0.20, 0.0))
	var gtex := GradientTexture1D.new()
	gtex.gradient = grad
	spm.color_ramp = gtex
	smoke_p.process_material = spm
	var s_draw := QuadMesh.new()
	s_draw.size = Vector2(3.2, 3.2)
	var s_mat := StandardMaterial3D.new()
	s_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	s_mat.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
	s_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	s_mat.vertex_color_use_as_albedo = true
	s_mat.albedo_texture = smoke_tex
	s_draw.material = s_mat
	smoke_p.draw_pass_1 = s_draw
	parent.add_child(smoke_p)

	# 4. Rising Hot Embers / Sparks
	var spark_p := GPUParticles3D.new()
	spark_p.position = pos + Vector3(0, 1.4, 0)
	spark_p.amount = 36
	spark_p.lifetime = 1.6
	var epm := ParticleProcessMaterial.new()
	epm.direction = Vector3(0.2, 1.0, 0.1)
	epm.spread = 35.0
	epm.initial_velocity_min = 4.0
	epm.initial_velocity_max = 8.5
	epm.gravity = Vector3(1.0, -2.5, 0.2)
	spark_p.process_material = epm
	var e_draw := QuadMesh.new()
	e_draw.size = Vector2(0.18, 0.18)
	var e_mat := StandardMaterial3D.new()
	e_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	e_mat.blend_mode = BaseMaterial3D.BLEND_MODE_ADD
	e_mat.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
	e_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	e_mat.albedo_texture = spark_tex
	e_draw.material = e_mat
	spark_p.draw_pass_1 = e_draw
	parent.add_child(spark_p)

	# 5. Dynamic Flickering Fire OmniLight3D illuminating surrounding asphalt & cars!
	var fire_light := OmniLight3D.new()
	fire_light.position = pos + Vector3(0, 2.8, 0)
	fire_light.light_color = Color(1.0, 0.45, 0.10)
	fire_light.light_energy = 12.0
	fire_light.omni_range = 34.0
	fire_light.shadow_enabled = false
	parent.add_child(fire_light)
	_flicker_lights.append({"light": fire_light, "base": 12.0, "phase": 0.0, "event_id": parent.name})


func _attach_collision_vfx(parent: Node3D, pos: Vector3) -> void:
	# 1. Oil spill / skid decal quad on asphalt
	var oil_tex := AssetLoader.load_texture("textures/procedural/oil_spill_decal.png")
	if oil_tex:
		var q := MeshInstance3D.new()
		var pm := PlaneMesh.new()
		pm.size = Vector2(6.5, 5.2)
		q.mesh = pm
		q.position = pos + Vector3(0, 0.09, 0)
		var omat := StandardMaterial3D.new()
		omat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		omat.albedo_texture = oil_tex
		omat.roughness = 0.15
		q.material_override = omat
		parent.add_child(q)

	# 2. Scattered car bumper / metal / glass debris pieces
	var rng := RandomNumberGenerator.new()
	rng.seed = int(absf(pos.x * 13 + pos.z * 29))
	var metal_mat := StandardMaterial3D.new()
	metal_mat.albedo_color = Color(0.24, 0.25, 0.28)
	metal_mat.metallic = 0.7
	metal_mat.roughness = 0.4
	for _i in range(10):
		var piece := MeshInstance3D.new()
		var bm := BoxMesh.new()
		bm.size = Vector3(rng.randf_range(0.25, 1.1), rng.randf_range(0.08, 0.22), rng.randf_range(0.2, 0.65))
		piece.mesh = bm
		piece.position = pos + Vector3(rng.randf_range(-3.6, 3.6), 0.14, rng.randf_range(-4.0, 4.0))
		piece.rotation_degrees = Vector3(0, rng.randf_range(0, 360), rng.randf_range(-12, 12))
		piece.material_override = metal_mat
		parent.add_child(piece)

	# 3. White radiator steam rising from damaged engine hood
	_spawn_white_steam(parent, pos + Vector3(0, 1.1, 0), 34)


func _attach_breakdown_vfx(parent: Node3D, seg: TrafficManager.DirectedSegment, veh: VehicleAgent) -> void:
	# White engine steam + Red reflective warning triangle 22m behind vehicle
	_spawn_white_steam(parent, veh.global_position + Vector3(0, 1.0, 0), 22)

	var tri_dist := maxf(2.0, veh.dist_along - 22.0)
	var pose := seg.sample_pose(tri_dist, veh.lane_offset_cur)
	var tri_mat := StandardMaterial3D.new()
	tri_mat.albedo_color = Color(0.96, 0.12, 0.08)
	tri_mat.emission_enabled = true
	tri_mat.emission = Color(1.0, 0.15, 0.08)
	tri_mat.emission_energy_multiplier = 2.6

	var tri := MeshInstance3D.new()
	var pm := PrismMesh.new()
	pm.size = Vector3(0.85, 0.75, 0.12)
	tri.mesh = pm
	tri.position = pose["pos"] + Vector3(0, 0.42, 0)
	tri.look_at_from_position(tri.position, tri.position + pose["flat_fwd"], Vector3.UP)
	tri.material_override = tri_mat
	parent.add_child(tri)


func _attach_congestion_cones(parent: Node3D, seg: TrafficManager.DirectedSegment, dist_m: float) -> void:
	var cone_mat := StandardMaterial3D.new()
	cone_mat.albedo_color = Color(1.0, 0.36, 0.04)
	cone_mat.emission_enabled = true
	cone_mat.emission = Color(1.0, 0.32, 0.04)
	cone_mat.emission_energy_multiplier = 0.8
	var white_band := StandardMaterial3D.new()
	white_band.albedo_color = Color(0.95, 0.96, 0.98)
	white_band.emission_enabled = true
	white_band.emission = Color(1.0, 1.0, 1.0)
	white_band.emission_energy_multiplier = 1.2

	for k in range(6):
		var cd := clampf(dist_m - float(k) * 3.5, 2.0, seg.total_length - 2.0)
		var lat := _traffic.lane_lateral_offset(seg, 0) + lerpf(-1.2, 1.4, float(k) / 5.0)
		var pose := seg.sample_pose(cd, lat)
		var cone := MeshInstance3D.new()
		var cm := CylinderMesh.new()
		cm.top_radius = 0.07
		cm.bottom_radius = 0.26
		cm.height = 0.85
		cone.mesh = cm
		cone.position = pose["pos"] + Vector3(0, 0.44, 0)
		cone.material_override = cone_mat
		parent.add_child(cone)

		var stripe := MeshInstance3D.new()
		var sm := CylinderMesh.new()
		sm.top_radius = 0.13
		sm.bottom_radius = 0.17
		sm.height = 0.18
		stripe.mesh = sm
		stripe.position = pose["pos"] + Vector3(0, 0.56, 0)
		stripe.material_override = white_band
		parent.add_child(stripe)

	# Real Photoscanned Concrete Road Barriers blocking the lane behind the taper cones!
	var b_pose := seg.sample_pose(clampf(dist_m + 1.5, 2.0, seg.total_length - 2.0), _traffic.lane_lateral_offset(seg, 0))
	var fwd: Vector3 = b_pose["flat_fwd"]
	var yaw := atan2(fwd.x, fwd.z)
	for side_off: float in [-0.9, 0.9]:
		var right := Vector3(-fwd.z, 0.0, fwd.x)
		var b_xf := Transform3D(Basis(Vector3.UP, yaw), b_pose["pos"] + right * side_off + Vector3(0, 0.04, 0))
		AssetLoader.spawn_gltf_node(parent, "models/concrete_road_barrier/concrete_road_barrier_1k.gltf", b_xf, 180.0, GeometryInstance3D.SHADOW_CASTING_SETTING_ON, "CongestionBarrier")


func _attach_road_debris(parent: Node3D, pos: Vector3) -> void:
	var wood_mat := StandardMaterial3D.new()
	wood_mat.albedo_color = Color(0.62, 0.46, 0.26)
	wood_mat.roughness = 0.90
	var tire_mat := StandardMaterial3D.new()
	tire_mat.albedo_color = Color(0.10, 0.10, 0.11)
	tire_mat.roughness = 0.95

	# Wooden pallet + Real Photoscanned Scattered Cardboard Shipping Boxes + Fallen Truck Tire!
	var pallet := MeshInstance3D.new()
	var pbm := BoxMesh.new(); pbm.size = Vector3(1.5, 0.20, 1.2)
	pallet.mesh = pbm; pallet.position = pos + Vector3(0.0, 0.13, 0.0); pallet.rotation_degrees.y = 18.0
	pallet.material_override = wood_mat; parent.add_child(pallet)

	var boxes := [
		[Vector3(1.05, 0.04, -0.65), -24.0, 2.1],
		[Vector3(-0.95, 0.04, 0.85),  42.0, 1.8],
		[Vector3(0.38, 0.04,  1.25), -12.0, 1.6],
		[Vector3(-0.20, 0.24, 0.10),  68.0, 1.9],
	]
	for bx in boxes:
		var b_xf := Transform3D(Basis(Vector3.UP, deg_to_rad(float(bx[1]))).scaled(Vector3.ONE * float(bx[2])), pos + (bx[0] as Vector3))
		AssetLoader.spawn_gltf_node(parent, "models/cardboard_box_01/cardboard_box_01_1k.gltf", b_xf, 160.0, GeometryInstance3D.SHADOW_CASTING_SETTING_ON, "DebrisBox")

	var tire := MeshInstance3D.new()
	var tcm := CylinderMesh.new()
	tcm.top_radius = 0.52
	tcm.bottom_radius = 0.52
	tcm.height = 0.32
	tire.mesh = tcm
	tire.position = pos + Vector3(-1.3, 0.19, -0.9)
	tire.material_override = tire_mat
	parent.add_child(tire)


func _attach_pedestrian(parent: Node3D, event_id: String, p_start: Vector3, p_end: Vector3) -> void:
	var ped := Node3D.new()
	ped.position = p_start
	parent.add_child(ped)

	var jacket_mat := StandardMaterial3D.new()
	jacket_mat.albedo_color = Color(0.88, 0.24, 0.16) # High-visibility red/orange jacket
	jacket_mat.roughness = 0.75
	var pants_mat := StandardMaterial3D.new()
	pants_mat.albedo_color = Color(0.14, 0.18, 0.28)
	pants_mat.roughness = 0.85
	var skin_mat := StandardMaterial3D.new()
	skin_mat.albedo_color = Color(0.85, 0.68, 0.56)
	skin_mat.roughness = 0.7

	# Torso & Head
	var torso := MeshInstance3D.new()
	var tbm := BoxMesh.new()
	tbm.size = Vector3(0.46, 0.68, 0.26)
	torso.mesh = tbm
	torso.position = Vector3(0, 1.18, 0)
	torso.material_override = jacket_mat
	ped.add_child(torso)

	var head := MeshInstance3D.new()
	var hsm := SphereMesh.new()
	hsm.radius = 0.14
	hsm.height = 0.28
	head.mesh = hsm
	head.position = Vector3(0, 1.66, 0)
	head.material_override = skin_mat
	ped.add_child(head)

	# Articulated Legs & Arms
	var limbs := {}
	for spec in [
		["left_leg",  Vector3(-0.12, 0.82, 0), Vector3(0.16, 0.78, 0.18), Vector3(0, -0.39, 0), pants_mat],
		["right_leg", Vector3( 0.12, 0.82, 0), Vector3(0.16, 0.78, 0.18), Vector3(0, -0.39, 0), pants_mat],
		["left_arm",  Vector3(-0.30, 1.44, 0), Vector3(0.13, 0.62, 0.14), Vector3(0, -0.30, 0), jacket_mat],
		["right_arm", Vector3( 0.30, 1.44, 0), Vector3(0.13, 0.62, 0.14), Vector3(0, -0.30, 0), jacket_mat],
	]:
		var pivot := Node3D.new()
		pivot.position = spec[1]
		ped.add_child(pivot)
		var mi := MeshInstance3D.new()
		var bm := BoxMesh.new()
		bm.size = spec[2]
		mi.mesh = bm
		mi.position = spec[3]
		mi.material_override = spec[4]
		pivot.add_child(mi)
		limbs[spec[0]] = pivot

	_pedestrians.append({
		"event_id": event_id,
		"node": ped,
		"start": p_start,
		"end": p_end,
		"t": 0.45,
		"dir": 1.0,
		"left_leg": limbs["left_leg"],
		"right_leg": limbs["right_leg"],
		"left_arm": limbs["left_arm"],
		"right_arm": limbs["right_arm"],
	})


func _spawn_white_steam(parent: Node3D, pos: Vector3, amount: int) -> void:
	var smoke_tex := AssetLoader.load_texture("textures/procedural/smoke_puff.png")
	var p := GPUParticles3D.new()
	p.position = pos
	p.amount = amount
	p.lifetime = 2.6
	var pm := ParticleProcessMaterial.new()
	pm.direction = Vector3(0.15, 1.0, 0.0)
	pm.spread = 22.0
	pm.initial_velocity_min = 1.6
	pm.initial_velocity_max = 3.0
	pm.gravity = Vector3(0.6, 0.4, 0.2)
	pm.scale_min = 1.0
	pm.scale_max = 2.6
	var grad := Gradient.new()
	grad.set_color(0, Color(0.92, 0.94, 0.96, 0.62))
	grad.set_color(1, Color(0.95, 0.96, 0.98, 0.0))
	var gt := GradientTexture1D.new()
	gt.gradient = grad
	pm.color_ramp = gt
	p.process_material = pm
	var q := QuadMesh.new()
	q.size = Vector2(1.4, 1.4)
	var m := StandardMaterial3D.new()
	m.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	m.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
	m.vertex_color_use_as_albedo = true
	m.albedo_texture = smoke_tex
	q.material = m
	p.draw_pass_1 = q
	parent.add_child(p)
