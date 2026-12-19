from __future__ import annotations

import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .config import load_road_network, load_runtime_config
from .ground_truth import GroundTruthLogger
from .scenario_runner import ScenarioRunner
from .stream_gateway import StreamGateway

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("trans_sandbox.api")


# -------------------- Pydantic Schemas --------------------

class TriggerEventRequest(BaseModel):
    type: str = Field(
        ...,
        description="vehicle_fire | collision | congestion | stopped_vehicle | wrong_way | road_debris | pedestrian_intrusion",
    )
    camera_id: str = Field("cam06", description="Target camera ID (cam01..cam30)")
    subtype: str = Field("rollover", description="For collision: rear_end | side_impact | rollover")
    duration_s: float = Field(0.0, ge=0.0, description="Auto-clear TTL in seconds; 0 = persistent until cleared")


class EnvironmentRequest(BaseModel):
    time_of_day: float = Field(10.5, ge=0.0, le=24.0)
    weather: str = Field("clear", description="clear | overcast | rain | fog")
    auto_cycle: bool = Field(False)


class DensityRequest(BaseModel):
    density: float = Field(1.0, ge=0.3, le=2.5)


class StreamConfigRequest(BaseModel):
    osd_enabled: bool | None = None
    target_fps: float | None = Field(default=None, ge=2.0, le=30.0)


class FocusCameraRequest(BaseModel):
    index: int = Field(-1, ge=-1, le=29, description="-1 for God-View overview, 0..29 for CCTV camera")


class SignalControlRequest(BaseModel):
    mode: str | None = Field(default=None, description="actuated | auto_4phase | manual | all_red | flashing_yellow")
    phase: str | int | None = Field(default=None, description="NS_STRAIGHT | NS_LEFT | EW_STRAIGHT | EW_LEFT (or 0..3)")
    ns_straight_s: float | None = Field(default=None, ge=6.0, le=60.0)
    ns_left_s: float | None = Field(default=None, ge=6.0, le=45.0)
    ew_straight_s: float | None = Field(default=None, ge=6.0, le=60.0)
    ew_left_s: float | None = Field(default=None, ge=6.0, le=45.0)


# -------------------- Application State --------------------

class SandboxHub:
    def __init__(self) -> None:
        self.cfg = load_runtime_config()
        self.network = load_road_network()
        self.gateway = StreamGateway(self.cfg, self.network["cameras"])
        self.gt_logger = GroundTruthLogger()
        self.godot_ws: WebSocket | None = None
        self.console_clients: set[WebSocket] = set()
        self.latest_telemetry: dict[str, Any] = {
            "fps": 0,
            "frames_sent": 0,
            "frames_dropped": 0,
            "stream_target_fps": self.cfg.target_fps,
            "osd_enabled": True,
            "environment": {"time_of_day": 10.5, "weather": "clear", "auto_cycle": False},
            "traffic": {"active_vehicles": 0, "avg_network_speed_kmh": 0.0, "camera_flows": {}, "vehicles": []},
            "active_events": [],
        }
        self._pending_acks: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self.scenario_runner = ScenarioRunner(self.send_godot_command)

    async def send_godot_command(self, cmd: dict[str, Any], wait_ack: bool = False) -> dict[str, Any] | None:
        if self.godot_ws is None:
            return None
        req_id = str(uuid.uuid4())[:8]
        cmd_out = {**cmd, "request_id": req_id}
        fut: asyncio.Future[dict[str, Any]] | None = None
        if wait_ack:
            fut = asyncio.get_running_loop().create_future()
            self._pending_acks[req_id] = fut
        await self.godot_ws.send_text(json.dumps(cmd_out, ensure_ascii=False))
        if fut is not None:
            try:
                return await asyncio.wait_for(fut, timeout=4.0)
            except asyncio.TimeoutError:
                self._pending_acks.pop(req_id, None)
                return None
        return None

    async def broadcast_console(self, message: dict[str, Any]) -> None:
        if not self.console_clients:
            return
        text = json.dumps(message, ensure_ascii=False)
        dead: list[WebSocket] = []
        for ws in list(self.console_clients):
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.console_clients.discard(ws)

    def resolve_ack(self, payload: dict[str, Any]) -> None:
        req_id = payload.get("request_id")
        if req_id and req_id in self._pending_acks:
            fut = self._pending_acks.pop(req_id)
            if not fut.done():
                fut.set_result(payload)


hub = SandboxHub()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await hub.gateway.start()
    yield
    await hub.scenario_runner.stop()
    await hub.gateway.stop()


app = FastAPI(
    title="TRANS_SANDBOX Control & Ground-Truth API",
    version="1.0.0",
    description="Control plane, 30-channel RTSP/WebRTC stream gateway, and real-time Ground Truth API for Traffic Event Detection testing.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# -------------------- REST Endpoints --------------------

@app.get("/api/health")
async def health() -> dict[str, Any]:
    statuses = hub.gateway.get_all_statuses()
    live_streams = sum(1 for s in statuses.values() if s["ffmpeg_alive"])
    return {
        "status": "ok",
        "godot_control_connected": hub.godot_ws is not None,
        "godot_frame_bus_connected": hub.gateway.godot_tcp_connected,
        "cameras_total": hub.cfg.camera_count,
        "ffmpeg_streams_alive": live_streams,
        "scenario": hub.scenario_runner.status(),
    }


@app.get("/api/network")
async def get_network() -> dict[str, Any]:
    return hub.network


@app.get("/api/cameras")
async def list_cameras() -> list[dict[str, Any]]:
    stream_stats = hub.gateway.get_all_statuses()
    flow_stats = hub.latest_telemetry.get("traffic", {}).get("camera_flows", {})
    out: list[dict[str, Any]] = []
    for cam in hub.network["cameras"]:
        cid = cam["id"]
        out.append({
            **cam,
            "stream": stream_stats.get(cid, {}),
            "flow": flow_stats.get(cid, {}),
        })
    return out


@app.get("/api/cameras/{cam_id}/snapshot.jpg")
async def get_camera_snapshot(cam_id: str) -> Response:
    jpg = hub.gateway.get_snapshot(cam_id)
    if not jpg:
        raise HTTPException(status_code=404, detail=f"No frame cached yet for {cam_id}")
    return Response(content=jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/state")
async def get_state() -> dict[str, Any]:
    return {
        "godot_connected": hub.godot_ws is not None,
        "frame_bus_connected": hub.gateway.godot_tcp_connected,
        "telemetry": hub.latest_telemetry,
        "streams": hub.gateway.get_all_statuses(),
        "scenario": hub.scenario_runner.status(),
    }


@app.post("/api/events/trigger")
async def trigger_event(req: TriggerEventRequest) -> dict[str, Any]:
    valid_types = {
        "vehicle_fire", "collision", "congestion", "stopped_vehicle",
        "wrong_way", "road_debris", "pedestrian_intrusion",
    }
    if req.type not in valid_types:
        raise HTTPException(status_code=400, detail=f"Invalid event type '{req.type}'")
    if hub.godot_ws is None:
        raise HTTPException(status_code=503, detail="Godot 3D Sandbox is not connected")

    ack = await hub.send_godot_command(
        {"action": "trigger_event", "params": req.model_dump()},
        wait_ack=True,
    )
    event_data = ack.get("event", req.model_dump()) if ack else req.model_dump()
    hub.gt_logger.record_action("trigger", event_data)
    return {"status": "triggered", "event": event_data}


@app.delete("/api/events/{event_id}")
async def clear_event(event_id: str) -> dict[str, Any]:
    if hub.godot_ws is None:
        raise HTTPException(status_code=503, detail="Godot 3D Sandbox is not connected")
    ack = await hub.send_godot_command({"action": "clear_event", "event_id": event_id}, wait_ack=True)
    ok = bool(ack.get("ok", False)) if ack else False
    hub.gt_logger.record_action("clear", {"event_id": event_id, "ok": ok})
    return {"status": "cleared" if ok else "not_found", "event_id": event_id}


@app.delete("/api/events")
async def clear_all_events() -> dict[str, Any]:
    if hub.godot_ws is None:
        raise HTTPException(status_code=503, detail="Godot 3D Sandbox is not connected")
    await hub.send_godot_command({"action": "clear_all_events"}, wait_ack=True)
    hub.gt_logger.record_action("clear_all", {})
    return {"status": "cleared_all"}


@app.get("/api/ground-truth/active")
async def get_active_ground_truth() -> dict[str, Any]:
    return {
        "count": len(hub.gt_logger.active_snapshot),
        "events": hub.gt_logger.active_snapshot,
    }


@app.get("/api/ground-truth/history")
async def get_ground_truth_history(limit: int = 100) -> dict[str, Any]:
    return {
        "log_file": str(hub.gt_logger.log_path),
        "entries": hub.gt_logger.history[-max(1, min(limit, 500)):],
    }


@app.post("/api/environment")
async def set_environment(req: EnvironmentRequest) -> dict[str, Any]:
    if req.weather not in {"clear", "overcast", "rain", "fog"}:
        raise HTTPException(status_code=400, detail="weather must be clear|overcast|rain|fog")
    if hub.godot_ws is None:
        raise HTTPException(status_code=503, detail="Godot 3D Sandbox is not connected")
    await hub.send_godot_command({"action": "set_environment", "params": req.model_dump()})
    hub.gt_logger.record_action("environment", req.model_dump())
    return {"status": "updated", "environment": req.model_dump()}


@app.post("/api/traffic/density")
async def set_traffic_density(req: DensityRequest) -> dict[str, Any]:
    if hub.godot_ws is None:
        raise HTTPException(status_code=503, detail="Godot 3D Sandbox is not connected")
    await hub.send_godot_command({"action": "set_traffic_density", "density": req.density})
    return {"status": "updated", "density": req.density}


@app.get("/api/signals")
async def get_signals() -> dict[str, Any]:
    traffic = hub.latest_telemetry.get("traffic", {})
    return {
        "configured": hub.network.get("signals", []),
        "live": traffic.get("signals", {}),
        "intersection_pass_counts": traffic.get("intersection_pass_counts", {}),
        "deadlock_recoveries": traffic.get("deadlock_recoveries", 0),
    }


@app.post("/api/signals/{node_id}")
async def control_signal(node_id: str, req: SignalControlRequest) -> dict[str, Any]:
    valid_nodes = {s["node_id"] for s in hub.network.get("signals", [])} | {"all"}
    if node_id not in valid_nodes:
        raise HTTPException(status_code=404, detail=f"Unknown signal node '{node_id}'; valid: {sorted(valid_nodes)}")
    if req.mode is not None and req.mode not in {"actuated", "auto_4phase", "manual", "all_red", "flashing_yellow"}:
        raise HTTPException(status_code=400, detail="Invalid mode; must be actuated|auto_4phase|manual|all_red|flashing_yellow")
    if hub.godot_ws is None:
        raise HTTPException(status_code=503, detail="Godot 3D Sandbox is not connected")
    params = req.model_dump(exclude_none=True)
    ack = await hub.send_godot_command(
        {"action": "set_signal", "node_id": node_id, "params": params},
        wait_ack=True,
    )
    hub.gt_logger.record_action("signal_control", {"node_id": node_id, **params})
    return {"status": "updated", "node_id": node_id, "result": ack.get("result", {}) if ack else {}}


@app.post("/api/stream/config")
async def update_stream_config(req: StreamConfigRequest) -> dict[str, Any]:
    if hub.godot_ws is None:
        raise HTTPException(status_code=503, detail="Godot 3D Sandbox is not connected")
    if req.osd_enabled is not None:
        await hub.send_godot_command({"action": "set_osd", "enabled": req.osd_enabled})
    if req.target_fps is not None:
        hub.gateway.set_target_fps(req.target_fps)
        hub.latest_telemetry["stream_target_fps"] = req.target_fps
        await hub.send_godot_command({"action": "set_stream_fps", "fps": req.target_fps})
    return {"status": "updated", "config": req.model_dump(exclude_none=True)}


@app.post("/api/window/focus")
async def focus_window_camera(req: FocusCameraRequest) -> dict[str, Any]:
    if hub.godot_ws is None:
        raise HTTPException(status_code=503, detail="Godot 3D Sandbox is not connected")
    await hub.send_godot_command({"action": "focus_camera", "index": req.index})
    return {"status": "focused", "index": req.index}


@app.get("/api/scenarios")
async def list_scenarios() -> list[dict[str, Any]]:
    return hub.scenario_runner.list_scenarios()


@app.post("/api/scenarios/{scenario_id}/start")
async def start_scenario(scenario_id: str) -> dict[str, Any]:
    if hub.godot_ws is None:
        raise HTTPException(status_code=503, detail="Godot 3D Sandbox is not connected")
    try:
        return await hub.scenario_runner.start(scenario_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/scenarios/stop")
async def stop_scenario() -> dict[str, Any]:
    await hub.scenario_runner.stop()
    return {"status": "stopped"}


# -------------------- WebSocket Endpoints --------------------

@app.websocket("/ws/godot")
async def ws_godot_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    hub.godot_ws = ws
    logger.info("Godot Control WebSocket connected.")
    try:
        while True:
            raw = await ws.receive_text()
            msg = json.loads(raw)
            kind = msg.get("kind", "")
            if kind == "telemetry":
                hub.latest_telemetry = msg
                hub.gt_logger.update_active(msg.get("active_events", []))
                await hub.broadcast_console({
                    "kind": "state",
                    "godot_connected": True,
                    "frame_bus_connected": hub.gateway.godot_tcp_connected,
                    "telemetry": msg,
                    "streams": hub.gateway.get_all_statuses(),
                    "scenario": hub.scenario_runner.status(),
                })
            elif kind in {"event_ack", "clear_ack", "clear_all_ack", "signal_ack"}:
                hub.resolve_ack(msg)
    except WebSocketDisconnect:
        pass
    finally:
        if hub.godot_ws is ws:
            hub.godot_ws = None
        logger.info("Godot Control WebSocket disconnected.")


@app.websocket("/ws/console")
async def ws_console_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    hub.console_clients.add(ws)
    try:
        await ws.send_text(json.dumps({
            "kind": "state",
            "godot_connected": hub.godot_ws is not None,
            "frame_bus_connected": hub.gateway.godot_tcp_connected,
            "telemetry": hub.latest_telemetry,
            "streams": hub.gateway.get_all_statuses(),
            "scenario": hub.scenario_runner.status(),
        }, ensure_ascii=False))
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.console_clients.discard(ws)
