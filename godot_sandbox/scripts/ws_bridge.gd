class_name WSBridge
extends Node
## Auto-reconnecting WebSocket bridge between Godot 4 Sandbox and FastAPI Backend.
## Receives control RPCs (events, weather, time, traffic density, OSD, FPS)
## and pushes live telemetry + Ground Truth snapshots.

signal command_received(cmd: Dictionary)

var url: String = "ws://127.0.0.1:8000/ws/godot"
var _ws := WebSocketPeer.new()
var _reconnect_accum: float = 0.0
var _is_open: bool = false


func connect_backend(ws_url: String) -> void:
	url = ws_url
	_ws = WebSocketPeer.new()
	_ws.inbound_buffer_size = 1024 * 1024
	_ws.outbound_buffer_size = 1024 * 1024
	_ws.connect_to_url(url)


func step(delta: float) -> void:
	_ws.poll()
	var state := _ws.get_ready_state()
	if state == WebSocketPeer.STATE_OPEN:
		if not _is_open:
			_is_open = true
			print("[WSBridge] Connected to backend: ", url)
		while _ws.get_available_packet_count() > 0:
			var raw := _ws.get_packet().get_string_from_utf8()
			var parsed = JSON.parse_string(raw)
			if typeof(parsed) == TYPE_DICTIONARY:
				command_received.emit(parsed)
	elif state == WebSocketPeer.STATE_CLOSED:
		if _is_open:
			_is_open = false
			print("[WSBridge] Disconnected; will retry...")
		_reconnect_accum += delta
		if _reconnect_accum >= 2.0:
			_reconnect_accum = 0.0
			connect_backend(url)


func send_json(payload: Dictionary) -> void:
	if _ws.get_ready_state() == WebSocketPeer.STATE_OPEN:
		_ws.send_text(JSON.stringify(payload))
