class_name VehicleAgent
extends Node3D
## Individual pooled vehicle agent with IDM longitudinal kinematics,
## smooth lane-changing, turn/brake/hazard lighting, spinning wheels,
## fire charring, and dramatic crash/rollover settlement kinematics.

var vehicle_id: int = 0
var archetype: String = "sedan"
var length_m: float = 4.6
var width_m: float = 1.86
var max_speed_mps: float = 22.0
var max_accel: float = 2.6
var comfort_decel: float = 4.5

var active: bool = false
var segment_id: String = ""
var lane_idx: int = 0
var target_lane_idx: int = 0
var lane_offset_cur: float = 0.0
var dist_along: float = 0.0
var speed_mps: float = 0.0
var wrong_way: bool = false

# Planned next-segment & smooth quadratic Bezier intersection turning state
var planned_next_seg: String = ""
var planned_next_lane: int = 0
var planned_turn_dir: int = 0 # -1 left, 0 straight, +1 right
var in_turn_arc: bool = false
var turn_node_id: String = ""
var waiting_at_signal: bool = false
var turn_p0: Vector3 = Vector3.ZERO
var turn_p1: Vector3 = Vector3.ZERO
var turn_p2: Vector3 = Vector3.ZERO
var turn_progress: float = 0.0
var turn_length: float = 1.0
var turn_exit_dist: float = 0.0
var cur_fwd_xz: Vector3 = Vector3.FORWARD

# Event / Anomaly State
var locked_by_event: String = "" # event_id if frozen/controlled by an event
var is_stopped_anomaly: bool = false
var is_burning: bool = false
var is_crashed: bool = false
var hazard_on: bool = false
var char_progress: float = 0.0

# Crash tumble animation state (realistic bounce + spin + optional rollover)
var _crash_timer: float = 0.0
var _crash_vel: Vector3 = Vector3.ZERO
var _crash_ang_vel: Vector3 = Vector3.ZERO
var _crash_settled: bool = false
var _ground_y: float = 0.0

# Anti-deadlock tracking
var stuck_timer: float = 0.0

# Visual handles from VehicleFactory
var visual_body: Node3D
var paint_mat: StandardMaterial3D
var base_color: Color
var headlight_mat: StandardMaterial3D
var brakelight_mat: StandardMaterial3D
var left_sig_mat: StandardMaterial3D
var right_sig_mat: StandardMaterial3D
var wheels: Array[Node3D] = []
var headlight_spot: SpotLight3D

var _blink_accum: float = 0.0
var _braking_now: bool = false
var _turn_signal: int = 0 # -1 left, 0 none, +1 right


func setup(vid: int, arch: String, rng: RandomNumberGenerator) -> void:
	vehicle_id = vid
	archetype = arch
	var res := VehicleFactory.build_vehicle_visuals(self, arch, rng)
	visual_body = res["visual"]
	paint_mat = res["paint_mat"]
	base_color = res["base_color"]
	headlight_mat = res["headlight_mat"]
	brakelight_mat = res["brakelight_mat"]
	left_sig_mat = res["left_sig_mat"]
	right_sig_mat = res["right_sig_mat"]
	wheels = res["wheels"]
	headlight_spot = res["headlight_spot"]

	var spec: Dictionary = res["spec"]
	length_m = float(spec["len"])
	width_m = float(spec["wid"])
	max_speed_mps = float(spec["max_speed"]) * rng.randf_range(0.88, 1.12)
	max_accel = float(spec["accel"])
	comfort_decel = float(spec["decel"])
	visible = false


func reset_for_spawn(seg_id: String, lane: int, offset_m: float, init_dist: float, init_speed: float, is_wrong_way: bool = false) -> void:
	active = true
	visible = true
	segment_id = seg_id
	lane_idx = lane
	target_lane_idx = lane
	lane_offset_cur = offset_m
	dist_along = init_dist
	speed_mps = init_speed
	wrong_way = is_wrong_way

	locked_by_event = ""
	is_stopped_anomaly = false
	is_burning = false
	is_crashed = false
	hazard_on = false
	char_progress = 0.0
	_crash_settled = false
	_crash_timer = 0.0
	stuck_timer = 0.0
	_turn_signal = 0
	planned_next_seg = ""
	planned_next_lane = 0
	planned_turn_dir = 0
	in_turn_arc = false
	turn_node_id = ""
	waiting_at_signal = false
	turn_progress = 0.0

	if visual_body:
		visual_body.position = Vector3.ZERO
		visual_body.rotation = Vector3.ZERO
	if paint_mat:
		paint_mat.albedo_color = base_color
		paint_mat.roughness = 0.24


func deactivate() -> void:
	active = false
	visible = false
	locked_by_event = ""
	is_burning = false
	is_crashed = false
	is_stopped_anomaly = false
	hazard_on = false
	wrong_way = false
	in_turn_arc = false
	turn_node_id = ""
	waiting_at_signal = false
	if headlight_spot:
		headlight_spot.visible = false


func trigger_crash_impulse(impulse_vel: Vector3, ang_vel_deg: Vector3, ground_y: float) -> void:
	is_crashed = true
	hazard_on = true
	speed_mps = 0.0
	_crash_settled = false
	_crash_timer = 0.0
	_crash_vel = impulse_vel
	_crash_ang_vel = ang_vel_deg
	_ground_y = ground_y


func update_visuals(delta: float, night_t: float, in_tunnel: bool) -> void:
	if not active:
		return

	# 1. Crash tumble kinematics
	if is_crashed and not _crash_settled:
		_crash_timer += delta
		_crash_vel.y -= 18.0 * delta
		global_position += _crash_vel * delta
		if global_position.y < _ground_y:
			global_position.y = _ground_y
			_crash_vel.y = absf(_crash_vel.y) * 0.25
			_crash_vel.x *= 0.65
			_crash_vel.z *= 0.65
			_crash_ang_vel *= 0.58
		visual_body.rotation_degrees += _crash_ang_vel * delta
		# Clamp extreme pitch/roll to realistic overturned or tilted rest poses
		visual_body.rotation_degrees.z = clampf(visual_body.rotation_degrees.z, -175.0, 175.0)
		visual_body.rotation_degrees.x = clampf(visual_body.rotation_degrees.x, -38.0, 38.0)
		if _crash_timer > 1.85 or (_crash_vel.length() < 0.35 and _crash_ang_vel.length() < 4.0 and _crash_timer > 0.6):
			_crash_settled = true
			if absf(visual_body.rotation_degrees.z) > 65.0:
				visual_body.position.y = 0.72 # Keep rolled chassis sitting neatly on asphalt

	# 2. Progressive body charring during vehicle fire
	if is_burning and paint_mat:
		char_progress = minf(1.0, char_progress + delta * 0.08)
		paint_mat.albedo_color = base_color.lerp(Color(0.06, 0.05, 0.05), char_progress)
		paint_mat.roughness = lerpf(0.24, 0.96, char_progress)

	# 3. Wheel rotation
	if speed_mps > 0.05 and not is_crashed:
		var spin := speed_mps * delta * 2.4
		for w in wheels:
			w.rotate_x(-spin)

	# 4. Dynamic Lights (Headlights, Brake Lights, Turn Signals / Hazards)
	var lights_needed := night_t > 0.25 or in_tunnel or wrong_way
	if headlight_mat:
		headlight_mat.emission_energy_multiplier = 5.5 if lights_needed else 0.45
	if headlight_spot:
		var show_spot := (night_t > 0.35 or in_tunnel) and (vehicle_id % 3 == 0 or wrong_way)
		headlight_spot.visible = show_spot
		if show_spot:
			headlight_spot.light_energy = 5.0 if night_t > 0.5 else 3.2

	if brakelight_mat:
		var brake_bright := _braking_now or speed_mps < 1.2 or is_stopped_anomaly
		brakelight_mat.emission_energy_multiplier = 6.2 if brake_bright else (1.4 if lights_needed else 0.25)

	_blink_accum += delta
	var blink_phase := fmod(_blink_accum, 0.72) < 0.36
	var l_on := (hazard_on or _turn_signal < 0) and blink_phase
	var r_on := (hazard_on or _turn_signal > 0) and blink_phase
	if left_sig_mat:
		left_sig_mat.emission_energy_multiplier = 6.0 if l_on else 0.0
	if right_sig_mat:
		right_sig_mat.emission_energy_multiplier = 6.0 if r_on else 0.0
