#!/usr/bin/env python3
"""
End-to-End 30-Channel RTSP & Event Ground-Truth Verification Script.
Concurrently probes all 30 RTSP streams (cam01..cam30) via ffprobe + OpenCV
to confirm H.264 codec, 1280x720 resolution, and readable video frames.
"""

from __future__ import annotations

import concurrent.futures
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import cv2
import httpx

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "config" / "runtime_paths.json").read_text(encoding="utf-8"))
FFPROBE = CFG["ffprobe_exe"]
RTSP_PORT = CFG["ports"]["mediamtx_rtsp"]
API_BASE = f"http://127.0.0.1:{CFG['ports']['backend_http']}"


def probe_single_stream(cam_num: int) -> dict[str, Any]:
    cam_id = f"cam{cam_num:02d}"
    url = f"rtsp://127.0.0.1:{RTSP_PORT}/{cam_id}"
    res: dict[str, Any] = {"cam_id": cam_id, "url": url, "ok": False}

    # 1. ffprobe stream metadata check (fast analyzeduration for live RTSP)
    cmd = [
        FFPROBE,
        "-v", "error",
        "-rtsp_transport", "tcp",
        "-probesize", "500000",
        "-analyzeduration", "1500000",
        "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,width,height,r_frame_rate",
        "-of", "json",
        url,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=18)
        if proc.returncode != 0:
            res["error"] = f"ffprobe rc={proc.returncode}: {proc.stderr.strip()[:120]}"
            return res
        info = json.loads(proc.stdout)
        streams = info.get("streams", [])
        if not streams:
            res["error"] = "no video stream"
            return res
        s0 = streams[0]
        res["codec"] = s0.get("codec_name")
        res["width"] = int(s0.get("width", 0))
        res["height"] = int(s0.get("height", 0))
    except Exception as exc:
        res["error"] = f"ffprobe exception: {exc}"
        return res

    # 2. OpenCV real frame decode check (simulates downstream CV/YOLO ingestion!)
    cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
    ok_frame = False
    if cap.isOpened():
        ret, frame = cap.read()
        if ret and frame is not None and frame.shape[0] == 720 and frame.shape[1] == 1280:
            ok_frame = True
            res["mean_luma"] = round(float(frame.mean()), 1)
    cap.release()

    res["ok"] = ok_frame and res.get("codec") == "h264"
    if not ok_frame:
        res["error"] = "OpenCV failed to decode 1280x720 frame"
    return res


def main() -> int:
    print(f"Checking backend health at {API_BASE}/api/health ...")
    health = httpx.get(f"{API_BASE}/api/health", timeout=5).json()
    print("Health:", json.dumps(health, ensure_ascii=False))

    print("\nProbing all 30 RTSP streams concurrently (ffprobe + OpenCV decode)...")
    t0 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(probe_single_stream, range(1, 31)))
    elapsed = time.monotonic() - t0

    passed = [r for r in results if r["ok"]]
    failed = [r for r in results if not r["ok"]]
    print(f"\nRTSP Verification Result: {len(passed)}/30 PASSED in {elapsed:.1f}s")
    for r in failed:
        print(f"  [FAIL] {r['cam_id']}: {r.get('error')}")
    if passed:
        sample = passed[0]
        print(f"  [SAMPLE] {sample['cam_id']} -> codec={sample['codec']} {sample['width']}x{sample['height']} luma={sample.get('mean_luma')}")

    return 0 if len(passed) == 30 else 1


if __name__ == "__main__":
    raise SystemExit(main())
