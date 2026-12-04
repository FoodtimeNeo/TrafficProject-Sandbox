from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CONFIG_FILE = PROJECT_ROOT / "config" / "runtime_paths.json"
NETWORK_FILE = PROJECT_ROOT / "data" / "road_network.json"
SCENARIOS_DIR = PROJECT_ROOT / "data" / "scenarios"
LOGS_DIR = PROJECT_ROOT / "logs"


@dataclass(frozen=True)
class RuntimeConfig:
    godot_exe: str
    godot_console_exe: str
    mediamtx_exe: str
    ffmpeg_exe: str
    ffprobe_exe: str
    rtsp_port: int
    webrtc_port: int
    hls_port: int
    mediamtx_api_port: int
    backend_http_port: int
    frame_bus_tcp_port: int
    console_http_port: int
    camera_count: int
    width: int
    height: int
    target_fps: int
    video_codec: str
    preset: str
    bitrate_kbps: int
    nvenc_focus_cameras: list[str]


def load_runtime_config() -> RuntimeConfig:
    raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    ports = raw["ports"]
    stream = raw["stream"]
    return RuntimeConfig(
        godot_exe=raw["godot_exe"],
        godot_console_exe=raw["godot_console_exe"],
        mediamtx_exe=raw["mediamtx_exe"],
        ffmpeg_exe=raw["ffmpeg_exe"],
        ffprobe_exe=raw["ffprobe_exe"],
        rtsp_port=int(ports["mediamtx_rtsp"]),
        webrtc_port=int(ports["mediamtx_webrtc"]),
        hls_port=int(ports["mediamtx_hls"]),
        mediamtx_api_port=int(ports["mediamtx_api"]),
        backend_http_port=int(ports["backend_http"]),
        frame_bus_tcp_port=int(ports["frame_bus_tcp"]),
        console_http_port=int(ports["console_http"]),
        camera_count=int(stream["camera_count"]),
        width=int(stream["width"]),
        height=int(stream["height"]),
        target_fps=int(stream["target_fps"]),
        video_codec=str(stream["video_codec"]),
        preset=str(stream["preset"]),
        bitrate_kbps=int(stream["bitrate_kbps"]),
        nvenc_focus_cameras=list(stream.get("nvenc_focus_cameras", [])),
    )


def load_road_network() -> dict[str, Any]:
    return json.loads(NETWORK_FILE.read_text(encoding="utf-8"))
