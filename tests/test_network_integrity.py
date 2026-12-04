"""Strict geometric & topological integrity tests for data/road_network.json."""

from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NET_FILE = ROOT / "data" / "road_network.json"


def load_net() -> dict:
    return json.loads(NET_FILE.read_text(encoding="utf-8"))


def test_camera_count_and_unique_ids() -> None:
    net = load_net()
    cams = net["cameras"]
    assert len(cams) == 30
    ids = [c["id"] for c in cams]
    assert ids == [f"cam{i:02d}" for i in range(1, 31)]
    assert len({c["rtsp_url"] for c in cams}) == 30
    assert len({c["webrtc_url"] for c in cams}) == 30


def test_dense_corridor_camera_spacing() -> None:
    net = load_net()
    cams = {c["id"]: c for c in net["cameras"]}
    for i in range(1, 14):
        c1 = cams[f"cam{i:02d}"]["blueprint_xy"]
        c2 = cams[f"cam{i+1:02d}"]["blueprint_xy"]
        dist = math.hypot(c2[0] - c1[0], c2[1] - c1[1])
        assert 40.0 <= dist <= 115.0, f"Spacing between cam{i:02d} and cam{i+1:02d}: {dist:.1f}m"


def test_zero_3d_endpoint_gaps_and_no_underground_clipping() -> None:
    """Enforces 100% 3D XYZ endpoint alignment, no underground clipping, and smooth slopes."""
    net = load_net()
    nodes = {n["id"]: n for n in net["nodes"]}
    for r in net["roads"]:
        fn, tn = nodes[r["from_node"]], nodes[r["to_node"]]
        p0, p1 = r["points"][0], r["points"][-1]
        assert math.dist(p0, fn["position"]) <= 0.15, f"{r['id']} start mismatch"
        assert math.dist(p1, tn["position"]) <= 0.15, f"{r['id']} end mismatch"
        for pt in r["points"]:
            assert pt[1] >= 0.0, f"{r['id']} dips underground: y={pt[1]}"
        for i in range(len(r["points"]) - 1):
            a, b = r["points"][i], r["points"][i + 1]
            horiz = math.hypot(b[0] - a[0], b[2] - a[2])
            if horiz > 0.2:
                grade = abs(b[1] - a[1]) / horiz
                assert grade <= 0.10, f"{r['id']} seg {i} too steep ({grade*100:.1f}%)"


def test_no_abrupt_width_steps_on_continuous_corridors() -> None:
    net = load_net()
    nodes = {n["id"]: n for n in net["nodes"]}
    by_node: dict[str, set[int]] = {}
    for r in net["roads"]:
        by_node.setdefault(r["from_node"], set()).add(int(r["lanes_per_dir"]))
        by_node.setdefault(r["to_node"], set()).add(int(r["lanes_per_dir"]))
    for nid, lane_set in by_node.items():
        if nodes[nid]["kind"] in ("waypoint", "overpass"):
            assert len(lane_set) == 1, f"Width-step discontinuity at {nid}: {lane_set}"


def test_graph_connectivity_and_portals() -> None:
    net = load_net()
    node_ids = {n["id"] for n in net["nodes"]}
    portals = [n["id"] for n in net["nodes"] if n["kind"] == "portal"]
    assert len(portals) == 7

    adj: dict[str, set[str]] = {nid: set() for nid in node_ids}
    for r in net["roads"]:
        assert r["from_node"] in node_ids
        assert r["to_node"] in node_ids
        assert len(r["points"]) >= 2
        adj[r["from_node"]].add(r["to_node"])
        if r["bidirectional"]:
            adj[r["to_node"]].add(r["from_node"])

    visited: set[str] = set()
    queue = ["P1"]
    while queue:
        cur = queue.pop(0)
        if cur in visited:
            continue
        visited.add(cur)
        queue.extend(adj[cur] - visited)
    assert visited == node_ids, f"Unreachable nodes: {node_ids - visited}"


def test_signal_intersections_valid() -> None:
    net = load_net()
    signal_nodes = {n["id"] for n in net["nodes"] if n["kind"] == "signal"}
    configured = {s["node_id"] for s in net["signals"]}
    assert signal_nodes == configured == {"I1", "I2", "T1", "T2"}
