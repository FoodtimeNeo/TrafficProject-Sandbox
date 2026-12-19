from __future__ import annotations

import asyncio
import logging
import struct
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any

from .config import RuntimeConfig

logger = logging.getLogger("trans_sandbox.stream_gateway")

MAGIC_TSB1 = 0x54534231
HEADER_STRUCT = struct.Struct("<IHQI") # magic(4) + cam_idx(2) + ts_ms(8) + payload_len(4) = 18 bytes


@dataclass
class CameraStreamWorker:
    cam_index: int
    cam_id: str
    rtsp_url: str
    webrtc_url: str
    cfg: RuntimeConfig
    proc: subprocess.Popen[bytes] | None = None
    latest_jpeg: bytes = b""
    frames_received: int = 0
    frames_pushed: int = 0
    last_frame_ts: float = 0.0
    _fps_window_start: float = field(default_factory=time.monotonic)
    _fps_window_frames: int = 0
    current_fps: float = 0.0
    restarts: int = 0
    target_fps: int = 0
    _fps_dirty: bool = False
    _queue: asyncio.Queue[bytes] = field(default_factory=lambda: asyncio.Queue(maxsize=4))
    _pump_task: asyncio.Task[None] | None = None
    _running: bool = False

    def __post_init__(self) -> None:
        if self.target_fps <= 0:
            self.target_fps = max(2, min(30, int(self.cfg.target_fps)))

    def set_target_fps(self, fps: float) -> None:
        new_fps = max(2, min(30, int(round(fps))))
        if new_fps != self.target_fps:
            self.target_fps = new_fps
            self._fps_dirty = True

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        self._running = True
        self._pump_task = loop.create_task(self._pump_loop())

    async def stop(self) -> None:
        self._running = False
        if self._pump_task:
            self._pump_task.cancel()
            try:
                await self._pump_task
            except asyncio.CancelledError:
                pass
        self._terminate_ffmpeg()

    def enqueue_frame(self, jpeg_bytes: bytes) -> None:
        self.latest_jpeg = jpeg_bytes
        self.frames_received += 1
        now = time.monotonic()
        self.last_frame_ts = now
        self._fps_window_frames += 1
        elapsed = now - self._fps_window_start
        if elapsed >= 2.0:
            self.current_fps = round(self._fps_window_frames / elapsed, 1)
            self._fps_window_start = now
            self._fps_window_frames = 0

        if self._queue.full():
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            self._queue.put_nowait(jpeg_bytes)
        except asyncio.QueueFull:
            pass

    def _spawn_ffmpeg(self) -> subprocess.Popen[bytes]:
        use_nvenc = self.cam_id in self.cfg.nvenc_focus_cameras
        codec = "h264_nvenc" if use_nvenc else self.cfg.video_codec
        fps_int = max(2, min(30, int(self.target_fps)))
        fps_str = str(fps_int)
        min_keyint = min(5, fps_int)
        cmd = [
            self.cfg.ffmpeg_exe,
            "-hide_banner",
            "-loglevel", "error",
            "-probesize", "32",
            "-analyzeduration", "0",
            "-fflags", "nobuffer",
            "-flags", "low_delay",
            "-f", "image2pipe",
            "-vcodec", "mjpeg",
            "-framerate", fps_str,
            "-i", "pipe:0",
            "-an",
            "-c:v", codec,
        ]
        if use_nvenc:
            cmd += ["-preset", "p1", "-tune", "ull"]
        else:
            cmd += [
                "-preset", self.cfg.preset,
                "-tune", "zerolatency",
                "-threads", "1",
                "-x264-params", f"repeat-headers=1:keyint={fps_int}:min-keyint={min_keyint}:scenecut=0",
            ]

        cmd += [
            "-pix_fmt", "yuv420p",
            "-r", fps_str,
            "-g", fps_str,
            "-b:v", f"{self.cfg.bitrate_kbps}k",
            "-maxrate", f"{int(self.cfg.bitrate_kbps * 1.4)}k",
            "-bufsize", f"{self.cfg.bitrate_kbps * 2}k",
            "-f", "rtsp",
            "-rtsp_transport", "tcp",
            self.rtsp_url,
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            bufsize=0,
            creationflags=creationflags,
        )

    def _terminate_ffmpeg(self) -> None:
        if self.proc is not None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2.0)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None

    async def _pump_loop(self) -> None:
        """Constant-frame-rate RTSP pacer: drains latest Godot JPEG frame and feeds FFmpeg
        at a rock-solid target_fps cadence so MediaMTX registers immediately and RTSP/WebRTC
        clients lock onto H.264 keyframes in <1 second with zero timeout or jitter."""
        loop = asyncio.get_running_loop()
        next_tick = time.monotonic()

        while self._running:
            frame_interval = 1.0 / max(1.0, float(self.target_fps))
            # Wait until first real frame arrives from Godot
            if not self.latest_jpeg:
                try:
                    await asyncio.wait_for(self._queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                next_tick = time.monotonic()

            # Drain queue to always publish the freshest rendered frame
            while not self._queue.empty():
                try:
                    self._queue.get_nowait()
                except asyncio.QueueEmpty:
                    break

            frame = self.latest_jpeg
            if self._fps_dirty:
                self._fps_dirty = False
                if self.proc is not None:
                    self._terminate_ffmpeg()
                next_tick = time.monotonic()

            if self.proc is None or self.proc.poll() is not None:
                if self.proc is not None:
                    self.restarts += 1
                    self._terminate_ffmpeg()
                try:
                    self.proc = self._spawn_ffmpeg()
                except Exception as exc:
                    logger.warning("[%s] FFmpeg spawn failed: %s", self.cam_id, exc)
                    await asyncio.sleep(2.0)
                    continue

            try:
                assert self.proc.stdin is not None
                await loop.run_in_executor(None, self._write_frame_sync, self.proc.stdin, frame)
                self.frames_pushed += 1
            except Exception:
                self._terminate_ffmpeg()
                await asyncio.sleep(1.0)
                continue

            next_tick += frame_interval
            sleep_s = next_tick - time.monotonic()
            if sleep_s > 0.0:
                await asyncio.sleep(sleep_s)
            else:
                next_tick = time.monotonic()

    @staticmethod
    def _write_frame_sync(pipe: Any, data: bytes) -> None:
        pipe.write(data)
        pipe.flush()

    def status_dict(self) -> dict[str, Any]:
        alive = self.proc is not None and self.proc.poll() is None
        fresh = (time.monotonic() - self.last_frame_ts) < 5.0 if self.last_frame_ts > 0 else False
        return {
            "cam_id": self.cam_id,
            "rtsp_url": self.rtsp_url,
            "webrtc_url": self.webrtc_url,
            "ffmpeg_alive": alive,
            "receiving_frames": fresh,
            "fps": self.current_fps if fresh else 0.0,
            "frames_received": self.frames_received,
            "frames_pushed": self.frames_pushed,
            "restarts": self.restarts,
        }


class StreamGateway:
    """TCP Frame Bus Server (port 9100) receiving 30-camera JPEG streams from Godot
    and publishing 30 standard RTSP streams to MediaMTX."""

    def __init__(self, cfg: RuntimeConfig, cameras_meta: list[dict[str, Any]]) -> None:
        self.cfg = cfg
        self.workers: dict[int, CameraStreamWorker] = {}
        self.workers_by_id: dict[str, CameraStreamWorker] = {}
        for cam in cameras_meta:
            idx = int(cam["index"])
            cid = str(cam["id"])
            w = CameraStreamWorker(
                cam_index=idx,
                cam_id=cid,
                rtsp_url=f"rtsp://127.0.0.1:{cfg.rtsp_port}/{cid}",
                webrtc_url=f"http://127.0.0.1:{cfg.webrtc_port}/{cid}/whep",
                cfg=cfg,
            )
            self.workers[idx] = w
            self.workers_by_id[cid] = w

        self._server: asyncio.AbstractServer | None = None
        self.godot_tcp_connected: bool = False

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        for w in self.workers.values():
            w.start(loop)
        self._server = await asyncio.start_server(
            self._handle_godot_client,
            "127.0.0.1",
            self.cfg.frame_bus_tcp_port,
            limit=8 * 1024 * 1024,
        )
        logger.info("StreamGateway TCP Frame Bus listening on 127.0.0.1:%d (%d channels)",
                    self.cfg.frame_bus_tcp_port, len(self.workers))

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()
        await asyncio.gather(*(w.stop() for w in self.workers.values()), return_exceptions=True)

    async def _handle_godot_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.godot_tcp_connected = True
        logger.info("Godot 3D Sandbox connected to TCP Frame Bus.")
        try:
            while True:
                hdr = await reader.readexactly(HEADER_STRUCT.size)
                magic, cam_idx, _ts_ms, payload_len = HEADER_STRUCT.unpack(hdr)
                if magic != MAGIC_TSB1 or payload_len == 0 or payload_len > 6 * 1024 * 1024:
                    logger.warning("Frame bus desync (magic=0x%x, len=%d); closing stream.", magic, payload_len)
                    break
                payload = await reader.readexactly(payload_len)
                worker = self.workers.get(cam_idx)
                if worker is not None:
                    worker.enqueue_frame(payload)
        except (asyncio.IncompleteReadError, ConnectionResetError):
            pass
        finally:
            self.godot_tcp_connected = False
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            logger.info("Godot 3D Sandbox disconnected from TCP Frame Bus.")

    def get_snapshot(self, cam_id: str) -> bytes | None:
        w = self.workers_by_id.get(cam_id)
        if w and w.latest_jpeg:
            return w.latest_jpeg
        return None

    def set_target_fps(self, fps: float) -> None:
        clamped = max(2, min(30, int(round(fps))))
        logger.info("StreamGateway switching all %d channels to %d FPS", len(self.workers), clamped)
        for w in self.workers.values():
            w.set_target_fps(clamped)

    def get_all_statuses(self) -> dict[str, dict[str, Any]]:
        return {cid: w.status_dict() for cid, w in self.workers_by_id.items()}
