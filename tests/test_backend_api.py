"""Unit & API contract tests for TRANS_SANDBOX FastAPI Backend."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.main import app


def test_health_and_network_endpoints() -> None:
    with TestClient(app) as client:
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        body = r_health.json()
        assert body["status"] == "ok"
        assert body["cameras_total"] == 30

        r_net = client.get("/api/network")
        assert r_net.status_code == 200
        assert r_net.json()["camera_count"] == 30

        r_cams = client.get("/api/cameras")
        assert r_cams.status_code == 200
        cams = r_cams.json()
        assert len(cams) == 30
        assert cams[0]["rtsp_url"] == "rtsp://127.0.0.1:8554/cam01"
        assert cams[29]["rtsp_url"] == "rtsp://127.0.0.1:8554/cam30"


def test_scenarios_and_validation() -> None:
    with TestClient(app) as client:
        r_sc = client.get("/api/scenarios")
        assert r_sc.status_code == 200
        ids = {s["id"] for s in r_sc.json()}
        assert {"rush_hour_incidents", "rainy_night_hazards", "fog_bridge_tunnel"}.issubset(ids)

        # Invalid event type must be rejected with 400
        r_bad = client.post("/api/events/trigger", json={"type": "meteor_strike", "camera_id": "cam01"})
        assert r_bad.status_code == 400

        # Invalid weather must be rejected with 400
        r_w = client.post("/api/environment", json={"time_of_day": 12.0, "weather": "snowstorm", "auto_cycle": False})
        assert r_w.status_code == 400

        # Ground truth endpoint available even before Godot attaches
        r_gt = client.get("/api/ground-truth/active")
        assert r_gt.status_code == 200
        assert "events" in r_gt.json()

        # 4-phase traffic signal query & validation
        r_sig = client.get("/api/signals")
        assert r_sig.status_code == 200
        sig_body = r_sig.json()
        assert len(sig_body["configured"]) == 4
        assert all("ns_straight_s" in s and "ns_left_s" in s for s in sig_body["configured"])

        assert client.post("/api/signals/UNKNOWN", json={"mode": "actuated"}).status_code == 404
        assert client.post("/api/signals/I1", json={"mode": "chaos_mode"}).status_code == 400
