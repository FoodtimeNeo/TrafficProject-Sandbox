class_name SignalController
extends RefCounted
## GB 14886 4-Phase Protected-Left Traffic Signal Controller with:
## 1. Strict 4-phase conflict-free sequence:
##      Phase 0: NS_STRAIGHT (North/South Straight + Right; EW Red; NS/EW Left Red)
##      Phase 1: NS_LEFT     (North/South Protected Left; all Straight Red)
##      Phase 2: EW_STRAIGHT (East/West Straight + Right; NS Red; NS/EW Left Red)
##      Phase 3: EW_LEFT     (East/West Protected Left; all Straight Red)
##    Each phase transitions cleanly: GREEN -> YELLOW (3.0s) -> ALL_RED (2.0s+ clearance interlock)
## 2. Topology-aware phase skipping (e.g. 3-way T-junctions skip empty phases automatically)
## 3. Intersection Clearance Interlock: holds ALL_RED (up to +4.0s) until turning cars clear the yellow box!
## 4. Actuated (queue-aware) timing mode: cuts idle green phases early and extends heavy queues!
## 5. Remote override modes: "auto_4phase", "actuated", "manual", "all_red", "flashing_yellow"

enum Phase {
	NS_STRAIGHT = 0,
	NS_LEFT = 1,
	EW_STRAIGHT = 2,
	EW_LEFT = 3,
}

const PHASE_NAMES := ["NS_STRAIGHT", "NS_LEFT", "EW_STRAIGHT", "EW_LEFT"]


class IntersectionState:
	var node_id: String
	var mode: String = "actuated" # "actuated" | "auto_4phase" | "manual" | "all_red" | "flashing_yellow"
	var phase_durations: Array[float] = [20.0, 12.0, 20.0, 12.0] # base green seconds per phase
	var min_green: Array[float] = [8.0, 6.0, 8.0, 6.0]
	var max_green: Array[float] = [30.0, 18.0, 30.0, 18.0]
	var enabled_phases: Array[bool] = [true, true, true, true]
	var yellow_s: float = 3.0
	var all_red_s: float = 2.0
	var max_clearance_ext_s: float = 4.0

	var current_phase: int = 0
	var sub_state: String = "green" # "green" | "yellow" | "all_red"
	var phase_elapsed: float = 0.0
	var active_green_target: float = 20.0
	var manual_phase: int = 0

	# Current rendered aspect for each movement group ("green" | "yellow" | "red" | "flash_yellow")
	var aspects: Dictionary = {
		"ns_straight": "green",
		"ns_left": "red",
		"ew_straight": "red",
		"ew_left": "red",
		"ped_ns": "green",
		"ped_ew": "red",
	}
	var queue_counts: Array[int] = [0, 0, 0, 0]
	var box_occupancy: int = 0
	var flash_accum: float = 0.0


var intersections: Dictionary = {} # node_id -> IntersectionState


func setup(signals_cfg: Array, topology_has_phase: Dictionary = {}) -> void:
	intersections.clear()
	for s in signals_cfg:
		var nid := String(s["node_id"])
		var st := IntersectionState.new()
		st.node_id = nid
		st.mode = String(s.get("mode", "actuated"))
		var ns_s := float(s.get("ns_straight_s", maxf(12.0, float(s.get("ns_green_s", 20.0)) * 0.65)))
		var ns_l := float(s.get("ns_left_s", maxf(9.0, float(s.get("ns_green_s", 20.0)) * 0.42)))
		var ew_s := float(s.get("ew_straight_s", maxf(12.0, float(s.get("ew_green_s", 20.0)) * 0.65)))
		var ew_l := float(s.get("ew_left_s", maxf(9.0, float(s.get("ew_green_s", 20.0)) * 0.42)))
		st.phase_durations = [ns_s, ns_l, ew_s, ew_l]
		st.min_green = [minf(8.0, ns_s), minf(6.0, ns_l), minf(8.0, ew_s), minf(6.0, ew_l)]
		st.max_green = [ns_s + 10.0, ns_l + 6.0, ew_s + 10.0, ew_l + 6.0]
		st.yellow_s = float(s.get("yellow_s", 3.0))
		st.all_red_s = float(s.get("all_red_s", 2.0))

		if topology_has_phase.has(nid):
			var mask: Array = topology_has_phase[nid]
			if mask.size() == 4:
				for i in range(4):
					st.enabled_phases[i] = bool(mask[i])

		# Initialize staggered phase offset across corridor for green-wave coordination!
		var offset_s := float(s.get("offset_s", 0.0))
		_apply_initial_offset(st, offset_s)
		_refresh_aspects(st)
		intersections[nid] = st


func _apply_initial_offset(st: IntersectionState, offset_s: float) -> void:
	# Find first enabled phase and fast-forward by offset_s cleanly
	st.current_phase = _next_enabled_phase(st, 3)
	st.sub_state = "green"
	st.phase_elapsed = 0.0
	st.active_green_target = st.phase_durations[st.current_phase]
	var rem := maxf(0.0, offset_s)
	var guard := 0
	while rem > 0.01 and guard < 40:
		guard += 1
		var step_dur := st.active_green_target if st.sub_state == "green" else (st.yellow_s if st.sub_state == "yellow" else st.all_red_s)
		if rem < step_dur:
			st.phase_elapsed = rem
			rem = 0.0
		else:
			rem -= step_dur
			if st.sub_state == "green":
				st.sub_state = "yellow"
			elif st.sub_state == "yellow":
				st.sub_state = "all_red"
			else:
				st.current_phase = _next_enabled_phase(st, st.current_phase)
				st.sub_state = "green"
				st.active_green_target = st.phase_durations[st.current_phase]
			st.phase_elapsed = 0.0


func _next_enabled_phase(st: IntersectionState, from_phase: int) -> int:
	for k in range(1, 5):
		var cand := (from_phase + k) % 4
		if st.enabled_phases[cand]:
			return cand
	return 0


func step(dt: float, queues_by_node: Dictionary, box_occ_by_node: Dictionary) -> void:
	for nid in intersections.keys():
		var st: IntersectionState = intersections[nid]
		var q_arr: Array = queues_by_node.get(nid, [0, 0, 0, 0])
		for i in range(4):
			st.queue_counts[i] = int(q_arr[i]) if i < q_arr.size() else 0
		st.box_occupancy = int(box_occ_by_node.get(nid, 0))
		st.flash_accum += dt

		if st.mode == "all_red" or st.mode == "flashing_yellow":
			st.phase_elapsed += dt
			_refresh_aspects(st)
			continue

		if st.mode == "manual":
			if st.current_phase != st.manual_phase:
				# Transition safely through yellow -> all_red -> manual_phase (never snap green-to-green!)
				st.phase_elapsed += dt
				if st.sub_state == "green":
					st.sub_state = "yellow"
					st.phase_elapsed = 0.0
				elif st.sub_state == "yellow" and st.phase_elapsed >= st.yellow_s:
					st.sub_state = "all_red"
					st.phase_elapsed = 0.0
				elif st.sub_state == "all_red" and st.phase_elapsed >= st.all_red_s:
					if st.box_occupancy == 0 or st.phase_elapsed >= st.all_red_s + st.max_clearance_ext_s:
						st.current_phase = st.manual_phase
						st.sub_state = "green"
						st.phase_elapsed = 0.0
			else:
				st.sub_state = "green"
				st.phase_elapsed += dt
			_refresh_aspects(st)
			continue

		# Standard "auto_4phase" or queue-aware "actuated" controller
		st.phase_elapsed += dt
		if st.sub_state == "green":
			var target_g := st.phase_durations[st.current_phase]
			if st.mode == "actuated":
				var cur_q := st.queue_counts[st.current_phase]
				var other_q := 0
				for i in range(4):
					if i != st.current_phase and st.enabled_phases[i]:
						other_q += st.queue_counts[i]
				# Dynamic green extension when current queue is heavy; early gap-out when idle & other approaches wait!
				if cur_q == 0 and other_q > 0 and st.phase_elapsed >= st.min_green[st.current_phase]:
					target_g = st.phase_elapsed # Immediate smooth gap-out to yellow
				elif cur_q >= 3 and st.phase_elapsed < st.max_green[st.current_phase]:
					target_g = minf(st.max_green[st.current_phase], st.phase_durations[st.current_phase] + minf(8.0, float(cur_q) * 1.5))
			st.active_green_target = target_g
			if st.phase_elapsed >= target_g:
				st.sub_state = "yellow"
				st.phase_elapsed = 0.0
		elif st.sub_state == "yellow":
			if st.phase_elapsed >= st.yellow_s:
				st.sub_state = "all_red"
				st.phase_elapsed = 0.0
		elif st.sub_state == "all_red":
			# Clearance Interlock: wait until intersection yellow box is empty (or safety cap reached)
			var cleared := (st.box_occupancy == 0) or (st.phase_elapsed >= st.all_red_s + st.max_clearance_ext_s)
			if st.phase_elapsed >= st.all_red_s and cleared:
				st.current_phase = _pick_next_phase(st)
				st.sub_state = "green"
				st.phase_elapsed = 0.0
				st.active_green_target = st.phase_durations[st.current_phase]

		_refresh_aspects(st)


func _pick_next_phase(st: IntersectionState) -> int:
	# Always preserve predictable cyclic order; in actuated mode skip completely empty protected-left phases
	# only if another enabled phase has waiting vehicles!
	var next_p := _next_enabled_phase(st, st.current_phase)
	if st.mode == "actuated":
		var any_waiting := false
		for i in range(4):
			if st.enabled_phases[i] and st.queue_counts[i] > 0:
				any_waiting = true
				break
		if any_waiting:
			for k in range(1, 5):
				var cand := (st.current_phase + k) % 4
				if not st.enabled_phases[cand]:
					continue
				if st.queue_counts[cand] > 0:
					return cand
	return next_p


func _refresh_aspects(st: IntersectionState) -> void:
	if st.mode == "all_red":
		st.aspects = {
			"ns_straight": "red", "ns_left": "red",
			"ew_straight": "red", "ew_left": "red",
			"ped_ns": "red", "ped_ew": "red",
		}
		return
	if st.mode == "flashing_yellow":
		var fy := "yellow" if fmod(st.flash_accum, 1.0) < 0.5 else "off"
		st.aspects = {
			"ns_straight": fy, "ns_left": fy,
			"ew_straight": fy, "ew_left": fy,
			"ped_ns": "red", "ped_ew": "red",
		}
		return

	var a := {
		"ns_straight": "red",
		"ns_left": "red",
		"ew_straight": "red",
		"ew_left": "red",
		"ped_ns": "red",
		"ped_ew": "red",
	}
	if st.sub_state == "green" or st.sub_state == "yellow":
		var col := st.sub_state
		match st.current_phase:
			Phase.NS_STRAIGHT:
				a["ns_straight"] = col
				# Pedestrians crossing parallel to NS straight walk on green (blink on yellow)
				a["ped_ns"] = "green" if col == "green" else "red"
			Phase.NS_LEFT:
				a["ns_left"] = col
			Phase.EW_STRAIGHT:
				a["ew_straight"] = col
				a["ped_ew"] = "green" if col == "green" else "red"
			Phase.EW_LEFT:
				a["ew_left"] = col
	st.aspects = a


func get_movement_aspect(node_id: String, is_ns: bool, turn_dir: int) -> String:
	## Returns exact signal aspect ("green" | "yellow" | "red" | "off") for a vehicle movement:
	## turn_dir: -1 = left, 0 = straight, 1 = right
	var st: IntersectionState = intersections.get(node_id, null)
	if st == null:
		return "green"
	if st.mode == "flashing_yellow":
		return "green" # Proceed with caution & yield rules
	if turn_dir < 0:
		return String(st.aspects["ns_left" if is_ns else "ew_left"])
	# Straight & Right share the main full-ball signal; right-turn-on-red is handled cautiously in TrafficManager!
	return String(st.aspects["ns_straight" if is_ns else "ew_straight"])


func get_aspects(node_id: String) -> Dictionary:
	var st: IntersectionState = intersections.get(node_id, null)
	return st.aspects if st != null else {}


func has_node(node_id: String) -> bool:
	return intersections.has(node_id)


func apply_command(node_id: String, params: Dictionary) -> Dictionary:
	var targets: Array[String] = []
	if node_id == "all" or node_id == "":
		for k in intersections.keys():
			targets.append(String(k))
	elif intersections.has(node_id):
		targets.append(node_id)
	else:
		return {"ok": false, "error": "Unknown signal node: " + node_id}

	for nid in targets:
		var st: IntersectionState = intersections[nid]
		if params.has("mode"):
			var m := String(params["mode"])
			if m in ["actuated", "auto_4phase", "manual", "all_red", "flashing_yellow"]:
				st.mode = m
		if params.has("phase"):
			var p_val = params["phase"]
			var p_idx := -1
			if typeof(p_val) == TYPE_INT or typeof(p_val) == TYPE_FLOAT:
				p_idx = clampi(int(p_val), 0, 3)
			else:
				p_idx = PHASE_NAMES.find(String(p_val).to_upper())
			if p_idx >= 0 and st.enabled_phases[p_idx]:
				st.manual_phase = p_idx
				if not params.has("mode"):
					st.mode = "manual"
		if params.has("ns_straight_s"):
			st.phase_durations[0] = clampf(float(params["ns_straight_s"]), 6.0, 60.0)
		if params.has("ns_left_s"):
			st.phase_durations[1] = clampf(float(params["ns_left_s"]), 6.0, 45.0)
		if params.has("ew_straight_s"):
			st.phase_durations[2] = clampf(float(params["ew_straight_s"]), 6.0, 60.0)
		if params.has("ew_left_s"):
			st.phase_durations[3] = clampf(float(params["ew_left_s"]), 6.0, 45.0)
		_refresh_aspects(st)

	return {"ok": true, "signals": get_telemetry_snapshot()}


func get_telemetry_snapshot() -> Dictionary:
	var out := {}
	for nid in intersections.keys():
		var st: IntersectionState = intersections[nid]
		var remaining := 0.0
		if st.sub_state == "green":
			remaining = maxf(0.0, st.active_green_target - st.phase_elapsed)
		elif st.sub_state == "yellow":
			remaining = maxf(0.0, st.yellow_s - st.phase_elapsed)
		else:
			remaining = maxf(0.0, st.all_red_s - st.phase_elapsed)
		out[nid] = {
			"mode": st.mode,
			"phase": PHASE_NAMES[st.current_phase],
			"phase_index": st.current_phase,
			"sub_state": st.sub_state,
			"remaining_s": snappedf(remaining, 0.1),
			"box_occupancy": st.box_occupancy,
			"queues": {
				"ns_straight": st.queue_counts[0],
				"ns_left": st.queue_counts[1],
				"ew_straight": st.queue_counts[2],
				"ew_left": st.queue_counts[3],
			},
			"aspects": st.aspects.duplicate(),
			"enabled_phases": st.enabled_phases.duplicate(),
		}
	return out
