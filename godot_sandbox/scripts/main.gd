extends Node3D
## Main entry point for TRANS_SANDBOX Godot 4.7.2 Vulkan 3D Sandbox.
## Orchestrates RoadBuilder, TrafficManager, EventDirector, WeatherTimeController,
## CameraRigManager (30x CCTV), WSBridge, and interactive overview God-View camera.

var road_builder: RoadBuilder
var traffic_mgr: TrafficManager
var event_dir: EventDirector
var weather_ctrl: WeatherTimeController
var cam_rig: CameraRigManager
var ws_bridge: WSBridge

var overview_cam: Camera3D
var _net_data: Dictionary = {}
var _telemetry_accum: float = 0.0
var _hud_label: Label
var _preview_cam_idx: int = -1 # -1 = overview camera, 0..29 = CCTV view inside window

# CLI automated snapshot verification mode (--snapshot-verify <dir>)
var _snapshot_dir: String = ""
var _audit_all_30: bool = false
var _stress_intersections: bool = false
var _snapshot_stage: int = 0
var _snapshot_timer: float = 0.0


func _ready() -> void:
	_parse_cli_args()
	_net_data = AssetLoader.load_json("road_network.json")
	if _net_data.is_empty():
		push_error("Failed to load res://assets/road_network.json")
		get_tree().quit(1)
		return

	var runtime_cfg := _load_runtime_cfg()

	# 1. World Geometry (Roads, River, Mountain Tunnel, Bridge, Signals, Buildings, Trees)
	road_builder = RoadBuilder.new()
	road_builder.name = "RoadBuilder"
	add_child(road_builder)
	road_builder.build_world(_net_data)

	# 2. Weather & Dynamic Time-of-Day
	weather_ctrl = WeatherTimeController.new()
	weather_ctrl.name = "WeatherTimeController"
	add_child(weather_ctrl)
	weather_ctrl.initialize(road_builder)

	# 3. 7x24 Infinite Micro-Traffic Engine
	traffic_mgr = TrafficManager.new()
	traffic_mgr.name = "TrafficManager"
	add_child(traffic_mgr)
	traffic_mgr.initialize(_net_data, road_builder)

	# 4. 30-Channel CCTV SubViewport Rig & TCP Frame Bus
	cam_rig = CameraRigManager.new()
	cam_rig.name = "CameraRigManager"
	add_child(cam_rig)
	var stream_cfg: Dictionary = runtime_cfg.get("stream", {})
	stream_cfg["frame_bus_tcp"] = runtime_cfg.get("ports", {}).get("frame_bus_tcp", 9100)
	if _snapshot_dir != "":
		cam_rig.streaming_enabled = false
	cam_rig.initialize(_net_data, stream_cfg)

	# 5. 7-Category Traffic Event Director & Ground Truth Projector
	event_dir = EventDirector.new()
	event_dir.name = "EventDirector"
	add_child(event_dir)
	event_dir.initialize(traffic_mgr, _net_data)
	event_dir.register_camera_nodes(cam_rig.camera_map)

	# 6. Interactive God-View Overview Camera & Minimal Window HUD
	_setup_overview_camera()
	_setup_window_hud()

	# 7. WebSocket Bridge to FastAPI Control Backend
	if _snapshot_dir == "":
		ws_bridge = WSBridge.new()
		ws_bridge.name = "WSBridge"
		add_child(ws_bridge)
		ws_bridge.command_received.connect(_on_backend_command)
		var bport := int(runtime_cfg.get("ports", {}).get("backend_http", 8000))
		ws_bridge.connect_backend("ws://127.0.0.1:%d/ws/godot" % bport)

	print("[TRANS_SANDBOX] Initialized 30-Camera 3D Traffic Sandbox successfully.")


func _parse_cli_args() -> void:
	var args := OS.get_cmdline_user_args()
	for i in range(args.size()):
		if args[i] == "--snapshot-verify" and i + 1 < args.size():
			_snapshot_dir = args[i + 1]
			print("[TRANS_SANDBOX] Running automated visual snapshot verification -> ", _snapshot_dir)
		elif args[i] == "--audit-all-30" and i + 1 < args.size():
			_snapshot_dir = args[i + 1]
			_audit_all_30 = true
			print("[TRANS_SANDBOX] Running ALL-30 camera audit capture -> ", _snapshot_dir)
		elif args[i] == "--stress-intersections" and i + 1 < args.size():
			_snapshot_dir = args[i + 1]
			_stress_intersections = true
			print("[TRANS_SANDBOX] Running 180s dense 4-phase intersection stress test -> ", _snapshot_dir)


func _load_runtime_cfg() -> Dictionary:
	var abs_cfg := ProjectSettings.globalize_path("res://../config/runtime_paths.json")
	if FileAccess.file_exists(abs_cfg):
		var parsed = JSON.parse_string(FileAccess.get_file_as_string(abs_cfg))
		if typeof(parsed) == TYPE_DICTIONARY:
			return parsed
	return {}


func _setup_overview_camera() -> void:
	overview_cam = Camera3D.new()
	overview_cam.name = "OverviewCamera"
	overview_cam.fov = 52.0
	overview_cam.near = 1.0
	overview_cam.far = 1600.0
	add_child(overview_cam)
	overview_cam.global_position = Vector3(-110.0, 295.0, 320.0)
	overview_cam.look_at(Vector3(10.0, 0.0, -30.0), Vector3.UP)
	overview_cam.current = true


func _setup_window_hud() -> void:
	var cl := CanvasLayer.new()
	add_child(cl)
	_hud_label = Label.new()
	_hud_label.position = Vector2(16, 12)
	_hud_label.add_theme_color_override("font_color", Color(0.92, 0.97, 1.0))
	_hud_label.add_theme_font_size_override("font_size", 15)
	cl.add_child(_hud_label)


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		if event.keycode == KEY_TAB:
			_preview_cam_idx = (_preview_cam_idx + 1) % 30
			_focus_window_camera(_preview_cam_idx)
		elif event.keycode == KEY_0:
			_preview_cam_idx = -1
			overview_cam.current = true
		elif event.keycode == KEY_F1:
			event_dir.trigger_event({"type": "vehicle_fire", "camera_id": "cam06"})
		elif event.keycode == KEY_F2:
			event_dir.trigger_event({"type": "collision", "subtype": "rollover", "camera_id": "cam26"})
		elif event.keycode == KEY_F3:
			weather_ctrl.set_environment_params(21.5, "rain", false)
		elif event.keycode == KEY_F4:
			weather_ctrl.set_environment_params(10.5, "clear", false)


func _focus_window_camera(idx: int) -> void:
	if idx < 0 or idx >= cam_rig.cameras.size():
		overview_cam.current = true
		return
	var src: Camera3D = cam_rig.cameras[idx]
	overview_cam.global_transform = src.global_transform
	overview_cam.fov = src.fov
	overview_cam.current = true


func _process(delta: float) -> void:
	# Automated multi-scene visual QA harness (--snapshot-verify)
	if _snapshot_dir != "":
		_run_snapshot_verify(delta)
		return

	weather_ctrl.step(delta)
	traffic_mgr.step(delta, weather_ctrl.current_night_factor)
	event_dir.step(delta)
	cam_rig.step(delta)

	if ws_bridge:
		ws_bridge.step(delta)
		_telemetry_accum += delta
		if _telemetry_accum >= 0.5:
			_telemetry_accum = 0.0
			_push_telemetry()

	# Simple free-camera keyboard movement in overview mode
	if _preview_cam_idx == -1:
		var spd := 120.0 * delta
		var move := Vector3.ZERO
		if Input.is_key_pressed(KEY_W): move -= overview_cam.global_basis.z
		if Input.is_key_pressed(KEY_S): move += overview_cam.global_basis.z
		if Input.is_key_pressed(KEY_A): move -= overview_cam.global_basis.x
		if Input.is_key_pressed(KEY_D): move += overview_cam.global_basis.x
		if Input.is_key_pressed(KEY_Q): move.y -= 1.0
		if Input.is_key_pressed(KEY_E): move.y += 1.0
		if move.length() > 0.01:
			overview_cam.global_position += move.normalized() * spd

	_hud_label.text = "TRANS_SANDBOX | FPS: %d | Vehicles: %d | Events: %d | Frames Sent: %d | Weather: %s (%.1fh) | [Tab:Cycle CCTV / 0:Overview / F1:Fire / F2:Crash / F3:RainNight]" % [
		Engine.get_frames_per_second(),
		traffic_mgr.get_telemetry_snapshot()["active_vehicles"],
		event_dir.active_events.size(),
		cam_rig.frames_sent_total,
		weather_ctrl.weather_mode,
		weather_ctrl.time_of_day
	]


func _push_telemetry() -> void:
	var payload := {
		"kind": "telemetry",
		"fps": Engine.get_frames_per_second(),
		"frames_sent": cam_rig.frames_sent_total,
		"frames_dropped": cam_rig.frames_dropped_total,
		"stream_target_fps": cam_rig.target_fps,
		"osd_enabled": cam_rig.osd_enabled,
		"environment": weather_ctrl.get_state(),
		"traffic": traffic_mgr.get_telemetry_snapshot(),
		"active_events": event_dir.get_active_events_ground_truth(),
	}
	ws_bridge.send_json(payload)


func _on_backend_command(cmd: Dictionary) -> void:
	var action: String = cmd.get("action", "")
	match action:
		"trigger_event":
			var res := event_dir.trigger_event(cmd.get("params", {}))
			ws_bridge.send_json({"kind": "event_ack", "request_id": cmd.get("request_id", ""), "event": res})
		"clear_event":
			var ok := event_dir.clear_event(cmd.get("event_id", ""))
			ws_bridge.send_json({"kind": "clear_ack", "request_id": cmd.get("request_id", ""), "ok": ok})
		"clear_all_events":
			event_dir.clear_all_events()
			ws_bridge.send_json({"kind": "clear_all_ack", "request_id": cmd.get("request_id", ""), "ok": true})
		"set_environment":
			var p: Dictionary = cmd.get("params", {})
			weather_ctrl.set_environment_params(
				float(p.get("time_of_day", weather_ctrl.time_of_day)),
				String(p.get("weather", weather_ctrl.weather_mode)),
				bool(p.get("auto_cycle", weather_ctrl.auto_cycle))
			)
		"set_traffic_density":
			traffic_mgr.traffic_density = clampf(float(cmd.get("density", 1.0)), 0.3, 2.5)
		"set_osd":
			cam_rig.set_osd_visible(bool(cmd.get("enabled", true)))
		"set_stream_fps":
			cam_rig.set_target_fps(float(cmd.get("fps", 10.0)))
		"focus_camera":
			var idx := int(cmd.get("index", -1))
			_preview_cam_idx = idx
			_focus_window_camera(idx)
		"set_signal":
			var nid := String(cmd.get("node_id", "all"))
			var res := traffic_mgr.apply_signal_command(nid, cmd.get("params", {}))
			ws_bridge.send_json({"kind": "signal_ack", "request_id": cmd.get("request_id", ""), "result": res})


func _run_snapshot_verify(delta: float) -> void:
	# Multi-stage automated visual inspection:
	# Stage 0 (0.0s..1.8s): warm traffic + trigger showcase events (Fire on Bridge C06, Rollover Crash on I1 C26, Tunnel Fire C12, Congestion C17)
	# Stage 1 (1.8s..2.6s): capture Daytime shots of overview + showcase cameras
	# Stage 2 (2.6s..3.6s): switch to Rainy Night (21:30 rain) and capture Rainy Night shots (wet reflections + firelight!)
	if _stress_intersections:
		if _snapshot_stage == 0:
			_snapshot_stage = 1
			traffic_mgr.traffic_density = 1.45
			# Fast-forward 180 simulated seconds of dense traffic (3600 fixed 50ms steps) to prove ZERO gridlock/interlock!
			for step_i in range(3600):
				traffic_mgr.step(0.05, 0.0)
			var snap := traffic_mgr.get_telemetry_snapshot()
			print("[STRESS_TEST] 180s dense traffic complete! active=%d avg_speed=%.1f km/h spawned=%d despawned=%d deadlocks=%d passes=%s" % [
				int(snap["active_vehicles"]),
				float(snap["avg_network_speed_kmh"]),
				int(snap["total_spawned"]),
				int(snap["total_despawned"]),
				int(snap["deadlock_recoveries"]),
				JSON.stringify(snap["intersection_pass_counts"]),
			])
			print("[STRESS_TEST] Final signal states: ", JSON.stringify(snap["signals"]))
			# Force I1 to NS_LEFT & I2 to EW_STRAIGHT to visually verify BOTH straight & protected-left 3D dual signal heads!
			traffic_mgr.apply_signal_command("I1", {"mode": "manual", "phase": "NS_LEFT"})
			traffic_mgr.apply_signal_command("I2", {"mode": "manual", "phase": "EW_STRAIGHT"})
			for _k in range(120):
				traffic_mgr.step(0.05, 0.0)
			cam_rig.render_all_once_for_snapshot()
		elif _snapshot_stage == 1:
			_snapshot_stage = 2
		elif _snapshot_stage == 2:
			_snapshot_stage = 3
			DirAccess.make_dir_recursive_absolute(_snapshot_dir)
			for idx in [22, 23, 25, 26, 28, 29]: # C23(I2), C24(I2), C26(I1), C27(I1), C29(T1), C30(T2)
				cam_rig.save_camera_snapshot(idx, "%s/stress_cam%02d.png" % [_snapshot_dir, idx + 1])
			var f := FileAccess.open(_snapshot_dir + "/stress_report.json", FileAccess.WRITE)
			f.store_string(JSON.stringify(traffic_mgr.get_telemetry_snapshot(), "  "))
			f.close()
			print("[STRESS_TEST] Saved intersection stress screenshots & report to ", _snapshot_dir)
			get_tree().quit(0)
		return

	weather_ctrl.step(delta)
	traffic_mgr.step(delta, weather_ctrl.current_night_factor)
	event_dir.step(delta)
	_snapshot_timer += delta

	if _audit_all_30:
		if _snapshot_stage == 0 and _snapshot_timer > 3.5:
			_snapshot_stage = 1
			cam_rig.render_all_once_for_snapshot()
		elif _snapshot_stage == 1 and _snapshot_timer > 3.8:
			_snapshot_stage = 2
			DirAccess.make_dir_recursive_absolute(_snapshot_dir)
			for idx in range(cam_rig.viewports.size()):
				cam_rig.save_camera_snapshot(idx, "%s/cam%02d.png" % [_snapshot_dir, idx + 1])
			print("[TRANS_SANDBOX] Saved ALL 30 camera audit images to ", _snapshot_dir)
			get_tree().quit(0)
		return

	if _snapshot_stage == 0 and _snapshot_timer > 0.35:
		_snapshot_stage = 1
		event_dir.trigger_event({"type": "vehicle_fire", "camera_id": "cam06"})
		event_dir.trigger_event({"type": "collision", "subtype": "rollover", "camera_id": "cam26"})
		event_dir.trigger_event({"type": "vehicle_fire", "camera_id": "cam12"})
		event_dir.trigger_event({"type": "congestion", "camera_id": "cam17"})
		event_dir.trigger_event({"type": "pedestrian_intrusion", "camera_id": "cam23"})
		event_dir.trigger_event({"type": "road_debris", "camera_id": "cam01"})

	elif _snapshot_stage == 1 and _snapshot_timer > 2.2:
		_snapshot_stage = 2
		cam_rig.render_all_once_for_snapshot()

	elif _snapshot_stage == 2 and _snapshot_timer > 2.45:
		_snapshot_stage = 3
		DirAccess.make_dir_recursive_absolute(_snapshot_dir)
		get_viewport().get_texture().get_image().save_png(_snapshot_dir + "/00_overview_day.png")
		for idx in [0, 5, 11, 14, 16, 20, 22, 25, 29]: # C01, C06, C12, C15, C17, C21, C23, C26, C30(Skybridge)
			cam_rig.save_camera_snapshot(idx, "%s/day_cam%02d.png" % [_snapshot_dir, idx + 1])
		# Move overview camera for street-level close-up of real 3D vehicles, bus shelter, bike rack & trees!
		overview_cam.global_position = Vector3(-281.0, 9.5, -52.0)
		overview_cam.look_at(Vector3(-303.0, 1.5, -18.0), Vector3.UP)
		overview_cam.fov = 48.0

	elif _snapshot_stage == 3 and _snapshot_timer > 2.65:
		_snapshot_stage = 4
		get_viewport().get_texture().get_image().save_png(_snapshot_dir + "/01_closeup_street_vehicles.png")
		# Close-up of Gas Station + Parking Lot + IC Viaduct!
		overview_cam.global_position = Vector3(-148.0, 16.0, 142.0)
		overview_cam.look_at(Vector3(-142.0, 2.0, 186.0), Vector3.UP)
		overview_cam.fov = 52.0

	elif _snapshot_stage == 4 and _snapshot_timer > 2.85:
		_snapshot_stage = 5
		get_viewport().get_texture().get_image().save_png(_snapshot_dir + "/02_closeup_gas_parking.png")
		# Switch to Rainy Night to test headlights, streetlights, wet mirror roads & fire glow!
		weather_ctrl.set_environment_params(21.5, "rain", false)

	elif _snapshot_stage == 5 and _snapshot_timer > 3.5:
		_snapshot_stage = 6
		cam_rig.render_all_once_for_snapshot()

	elif _snapshot_stage == 6 and _snapshot_timer > 3.75:
		_snapshot_stage = 7
		for idx in [5, 11, 25]: # C06 Bridge Fire RainNight, C12 Tunnel Fire, C26 I1 Crash RainNight
			cam_rig.save_camera_snapshot(idx, "%s/rainnight_cam%02d.png" % [_snapshot_dir, idx + 1])
		# Dump active Ground Truth JSON for automated verification
		var gt := event_dir.get_active_events_ground_truth()
		var f := FileAccess.open(_snapshot_dir + "/ground_truth_sample.json", FileAccess.WRITE)
		f.store_string(JSON.stringify(gt, "  "))
		f.close()
		print("[TRANS_SANDBOX] Snapshot verification complete! Saved to ", _snapshot_dir)
		get_tree().quit(0)
