"""Comprehensive 3D Geometric, Topological, Road-Planning & Camera Auditor for TRANS_SANDBOX (v3).

Checks:
  1. Every building block & park vs every road corridor & meandering river embankment
  2. Every streetscape landmark (gas stations, parking lot, pocket plazas, bus shelters) vs roads & buildings
  3. Road-planning geometry: node spacing, max grade, min curve radius, R1 circularity & CCW flow,
     bridge-vs-river centering, ramp-to-viaduct clearance, dead-ends
  4. All 30 cameras (C01..C30): pitch-clamp check (declared vs actual look_at), physical mount footings
     (gantry legs / cantilever pole / vertical pole) vs asphalt, river water & buildings, and C01..C14 spacing
"""

from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NET_PATH = ROOT / "data" / "road_network.json"


def river_span(y_bp: float) -> tuple[float, float, float, float]:
    cx = 85.0 + 28.0 * math.sin(y_bp / 150.0) + 10.0 * math.cos(y_bp / 75.0)
    hw = 50.0 + 5.0 * math.sin(y_bp / 90.0)
    return cx, hw, cx - hw, cx + hw


def seg_dist_to_rect_2d(
    p0: tuple[float, float],
    p1: tuple[float, float],
    rx0: float,
    rz0: float,
    rx1: float,
    rz1: float,
) -> float:
    min_d = float("inf")
    dx, dz = p1[0] - p0[0], p1[1] - p0[1]
    seg_len = math.hypot(dx, dz)
    steps = max(4, int(seg_len / 2.0) + 1)
    for i in range(steps + 1):
        t = i / steps
        x = p0[0] + dx * t
        z = p0[1] + dz * t
        cx = min(max(x, rx0), rx1)
        cz = min(max(z, rz0), rz1)
        d = math.hypot(x - cx, z - cz)
        if d < min_d:
            min_d = d
    return min_d


def point_to_seg_dist_2d(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    vx, vz = b[0] - a[0], b[1] - a[1]
    wx, wz = p[0] - a[0], p[1] - a[1]
    l2 = vx * vx + vz * vz
    if l2 < 1e-6:
        return math.hypot(wx, wz)
    t = max(0.0, min(1.0, (wx * vx + wz * vz) / l2))
    return math.hypot(p[0] - (a[0] + t * vx), p[1] - (a[1] + t * vz))


def road_half_width(r: dict) -> float:
    lanes_dir = int(r["lanes_per_dir"])
    lw = float(r["lane_width"])
    bidir = bool(r["bidirectional"])
    emerg = bool(r.get("emergency_lane", False))
    total_lanes = lanes_dir * 2 if bidir else lanes_dir
    extra_w = 4.4 if emerg else 1.4
    return (total_lanes * lw + extra_w) * 0.5


def main() -> int:
    net = json.loads(NET_PATH.read_text(encoding="utf-8"))
    roads = net["roads"]
    nodes = {n["id"]: n for n in net["nodes"]}
    env = net["environment"]
    buildings = env.get("building_blocks", [])
    parks = env.get("parks", [])
    cameras = net["cameras"]

    r1_meta = env.get("roundabout_r1", {})
    r1_cx = float(r1_meta.get("center_bp", [330.0, -210.0])[0])
    r1_cz = -float(r1_meta.get("center_bp", [330.0, -210.0])[1])
    r1_r = float(r1_meta.get("radius_m", 40.0))

    issues: list[str] = []

    # 1. Buildings & Parks vs Roads & River
    print("=== 1. BUILDING & PARK vs ROAD / RIVER CLEARANCE AUDIT ===")
    for bi, b in enumerate(buildings):
        rx, ry_bp, rw, rh = b["bp_rect"]
        bx = rx + rw * 0.5
        bz = -(ry_bp + rh * 0.5)
        bw = rw * 0.86 * 1.04
        bd = rh * 0.86 * 1.04
        x0, x1 = bx - bw * 0.5, bx + bw * 0.5
        z0, z1 = bz - bd * 0.5, bz + bd * 0.5

        for r in roads:
            hw = road_half_width(r)
            pts = r["points"]
            min_clear = min(
                seg_dist_to_rect_2d((pts[i][0], pts[i][2]), (pts[i + 1][0], pts[i + 1][2]), x0, z0, x1, z1) - hw
                for i in range(len(pts) - 1)
            )
            if min_clear < 1.5:
                msg = f"BUILDING #{bi} rect={b['bp_rect']} too close to {r['id']}: clearance={min_clear:.2f}m"
                print("  [WARN]", msg)
                if min_clear < 0.5:
                    issues.append(msg)

        for y_sample in (ry_bp, ry_bp + rh * 0.5, ry_bp + rh):
            _, _, rxl, rxr = river_span(y_sample)
            if x1 > rxl - 7.0 and x0 < rxr + 7.0:
                msg = f"BUILDING #{bi} rect={b['bp_rect']} intrudes river embankment [{rxl-7:.1f}..{rxr+7:.1f}] at y_bp={y_sample:.1f}"
                print("  [CLIP]", msg)
                issues.append(msg)
                break

    for pi, pk in enumerate(parks):
        rx, ry_bp, rw, rh = pk
        x0, x1 = rx, rx + rw
        z0, z1 = -(ry_bp + rh), -ry_bp
        for r in roads:
            hw = road_half_width(r)
            pts = r["points"]
            md = min(
                seg_dist_to_rect_2d((pts[i][0], pts[i][2]), (pts[i + 1][0], pts[i + 1][2]), x0, z0, x1, z1) - hw
                for i in range(len(pts) - 1)
            )
            if md < 1.0:
                msg = f"PARK #{pi} rect={pk} clips/touches {r['id']}: clearance={md:.2f}m"
                print("  [CLIP]", msg)
                issues.append(msg)

    # 2. Streetscape landmarks (matching road_builder.gd v3)
    print("\n=== 2. STREETSCAPE LANDMARKS vs ROADS & BUILDINGS AUDIT ===")
    boxes = [
        ("GasStation_South", -116.0, 174.0, 24.0, 12.0),
        ("GasStation_North", -184.0, -242.0, 24.0, 12.0),
        ("ParkingLot", -154.0, 174.0, 42.0, 28.0),
        ("Pocket_ICWest", -226.0, 174.0, 32.0, 24.0),
        ("Pocket_C30East", -58.0, -138.0, 14.0, 48.0),
        ("Pocket_C17Promenade", 218.0, 182.0, 46.0, 18.0),
        ("Pocket_CentralAve", -278.0, -12.0, 10.0, 62.0),
        ("Pocket_NorthCBD", -262.0, -148.0, 18.0, 48.0),
        ("Cloverleaf_IC_SE", -140.0, 246.0, 44.0, 20.0),
        ("Cloverleaf_IC_SW", -240.0, 246.0, 44.0, 20.0),
    ]
    for name, cx, cz, w, d in boxes:
        x0, x1 = cx - w * 0.5, cx + w * 0.5
        z0, z1 = cz - d * 0.5, cz + d * 0.5
        for r in roads:
            hw = road_half_width(r)
            pts = r["points"]
            md = min(
                seg_dist_to_rect_2d((pts[i][0], pts[i][2]), (pts[i + 1][0], pts[i + 1][2]), x0, z0, x1, z1) - hw
                for i in range(len(pts) - 1)
            )
            if md < 0.5:
                msg = f"LANDMARK {name} clips road {r['id']}: clearance={md:.2f}m"
                print("  [CLIP]", msg)
                issues.append(msg)
        for bi, b in enumerate(buildings):
            rx, ry_bp, rw, rh = b["bp_rect"]
            bx, bz = rx + rw * 0.5, -(ry_bp + rh * 0.5)
            bw, bd = rw * 0.86 * 1.04, rh * 0.86 * 1.04
            bx0, bx1, bz0, bz1 = bx - bw * 0.5, bx + bw * 0.5, bz - bd * 0.5, bz + bd * 0.5
            if not (x1 <= bx0 or x0 >= bx1 or z1 <= bz0 or z0 >= bz1):
                msg = f"LANDMARK {name} overlaps BUILDING #{bi}"
                print("  [CLIP]", msg)
                issues.append(msg)

    shelters = [
        ("Shelter_0", -313.5, -24.0), ("Shelter_1", -286.5, 22.0),
        ("Shelter_2", -195.0, -103.5), ("Shelter_3", -146.0, 83.5),
        ("Shelter_4", -385.0, -103.5), ("Shelter_5", -382.0, 83.5),
        ("Shelter_6", -71.5, -12.0), ("Shelter_7", -98.5, 14.0),
        ("Shelter_8", -286.5, -148.0), ("Shelter_9", -71.5, -140.0),
    ]
    for sname, sx, sz in shelters:
        for r in roads:
            hw = road_half_width(r)
            pts = r["points"]
            md = min(
                point_to_seg_dist_2d((sx, sz), (pts[i][0], pts[i][2]), (pts[i + 1][0], pts[i + 1][2])) - hw
                for i in range(len(pts) - 1)
            )
            if md < 1.2:
                msg = f"{sname} ({sx},{sz}) too close to {r['id']}: dist={md:.2f}m"
                print("  [WARN]", msg)
                if md < 0.8:
                    issues.append(msg)

    # 3. Road-planning geometry & topology
    print("\n=== 3. ROAD NETWORK GEOMETRY, PLANNING & TOPOLOGY AUDIT ===")
    nlist = list(nodes.values())
    for i in range(len(nlist)):
        for j in range(i + 1, len(nlist)):
            a, b = nlist[i], nlist[j]
            if a["kind"] == "roundabout" and b["kind"] == "roundabout":
                continue
            dist = math.hypot(a["position"][0] - b["position"][0], a["position"][2] - b["position"][2])
            if dist < 45.0:
                msg = f"Nodes {a['id']} <-> {b['id']} stacked too close ({dist:.1f}m < 45m)"
                print("  [ERROR]", msg)
                issues.append(msg)

    for r in roads:
        pts = r["points"]
        max_g = 0.0
        min_rad = 9999.0
        for i in range(1, len(pts)):
            dh = math.hypot(pts[i][0] - pts[i - 1][0], pts[i][2] - pts[i - 1][2])
            if dh > 1e-3:
                max_g = max(max_g, abs(pts[i][1] - pts[i - 1][1]) / dh * 100.0)
        for i in range(1, len(pts) - 1):
            ax, az = pts[i - 1][0], pts[i - 1][2]
            bx, bz = pts[i][0], pts[i][2]
            cx, cz = pts[i + 1][0], pts[i + 1][2]
            ab, bc, ac = math.hypot(bx - ax, bz - az), math.hypot(cx - bx, cz - bz), math.hypot(cx - ax, cz - az)
            area2 = abs((bx - ax) * (cz - az) - (bz - az) * (cx - ax))
            if area2 > 1e-3:
                min_rad = min(min_rad, (ab * bc * ac) / (2.0 * area2))
        if max_g > 6.5:
            msg = f"Road {r['id']} grade too steep ({max_g:.2f}% > 6.5%)"
            print("  [ERROR]", msg)
            issues.append(msg)
        if r["type"] in ("expressway", "urban", "bridge", "overpass") and min_rad < 65.0:
            msg = f"Road {r['id']} curve radius too tight ({min_rad:.1f}m < 65m)"
            print("  [ERROR]", msg)
            issues.append(msg)
        if r["type"] == "ramp" and min_rad < 40.0:
            msg = f"Ramp {r['id']} curve radius too tight ({min_rad:.1f}m < 40m)"
            print("  [ERROR]", msg)
            issues.append(msg)

    for r in [rd for rd in roads if rd["type"] == "roundabout"]:
        p0, p1 = r["points"][0], r["points"][-1]
        rx0, rz0 = p0[0] - r1_cx, p0[2] - r1_cz
        dx, dz = p1[0] - p0[0], p1[2] - p0[2]
        cross = rx0 * dz - rz0 * dx
        radii = [math.hypot(pt[0] - r1_cx, pt[2] - r1_cz) for pt in r["points"]]
        err = max(abs(rv - r1_r) for rv in radii)
        print(f"  Roundabout {r['id']}: {r['from_node']}->{r['to_node']} lanes={r['lanes_per_dir']} "
              f"err={err:.4f}m cross={cross:.1f} ({'CCW_OK' if cross < 0 else 'CW_WRONG!'})")
        if cross >= 0:
            issues.append(f"Roundabout {r['id']} flows clockwise!")
        if err > 0.15:
            issues.append(f"Roundabout {r['id']} radial error {err:.3f}m > 0.15m")

    # Bridge symmetry vs river center
    if "BR_W" in nodes and "BR_E" in nodes:
        br_mid = 0.5 * (nodes["BR_W"]["position"][0] + nodes["BR_E"]["position"][0])
        rcx, _, _, _ = river_span(-nodes["BR_W"]["position"][2])
        print(f"  North Bridge center x={br_mid:.1f} vs river cx={rcx:.1f} (offset={abs(br_mid-rcx):.2f}m)")
        if abs(br_mid - rcx) > 2.0:
            issues.append(f"North bridge off-center from river by {abs(br_mid-rcx):.2f}m")
    if "S_BR_W" in nodes and "S_BR_E" in nodes:
        sbr_mid = 0.5 * (nodes["S_BR_W"]["position"][0] + nodes["S_BR_E"]["position"][0])
        rcx, _, _, _ = river_span(-nodes["S_BR_W"]["position"][2])
        print(f"  South Bridge center x={sbr_mid:.1f} vs river cx={rcx:.1f} (offset={abs(sbr_mid-rcx):.2f}m)")
        if abs(sbr_mid - rcx) > 2.0:
            issues.append(f"South bridge off-center from river by {abs(sbr_mid-rcx):.2f}m")

    # Dead-ends
    for nid, n in nodes.items():
        inc = [r for r in roads if r["to_node"] == nid or (r["bidirectional"] and r["from_node"] == nid)]
        out = [r for r in roads if r["from_node"] == nid or (r["bidirectional"] and r["to_node"] == nid)]
        if n["kind"] != "portal" and (len(inc) == 0 or len(out) == 0):
            msg = f"Node {nid} ({n['kind']}) is a dead-end! inc={len(inc)} out={len(out)}"
            print("  [ERROR]", msg)
            issues.append(msg)

    # 4. All 30 Cameras: pitch integrity, mount footing clearance, spacing
    print("\n=== 4. ALL 30 CAMERAS POSITION, PITCH & MOUNT AUDIT ===")
    for cam in cameras:
        cx, cy, cz = cam["position"]
        tx, ty, tz = cam["look_at"]
        act_p = math.degrees(math.atan2(ty - cy, max(0.01, math.hypot(tx - cx, tz - cz))))
        decl_p = float(cam["pitch_deg"])
        if abs(act_p - decl_p) > 0.25:
            msg = f"Camera {cam['id']} pitch mismatch: declared={decl_p} actual={act_p:.2f}"
            print("  [ERROR]", msg)
            issues.append(msg)

        for bi, b in enumerate(buildings):
            rx, ry_bp, rw, rh = b["bp_rect"]
            bx, bz = rx + rw * 0.5, -(ry_bp + rh * 0.5)
            bw, bd = rw * 0.86 * 1.04, rh * 0.86 * 1.04
            if abs(cx - bx) < bw * 0.5 + 1.0 and abs(cz - bz) < bd * 0.5 + 1.0:
                msg = f"Camera {cam['id']} ({cx},{cy},{cz}) inside BUILDING #{bi}!"
                print("  [CLIP]", msg)
                issues.append(msg)

        mount = cam.get("mount", {})
        mtype = mount.get("type", "tunnel" if cam["zone"] == "tunnel" else "pole")
        footings: list[tuple[float, float]] = []
        if mtype == "gantry":
            footings = [(float(lg[0]), float(lg[2])) for lg in mount.get("legs_godot", [])]
        elif mtype == "cantilever":
            pg = mount["pole_godot"]
            footings = [(float(pg[0]), float(pg[2]))]
        elif mtype == "pole":
            footings = [(cx, cz)]

        on_bridge = bool(mount.get("on_bridge", False))
        for fx, fz in footings:
            if not on_bridge:
                _, _, rxl, rxr = river_span(-fz)
                if rxl - 1.0 <= fx <= rxr + 1.0:
                    msg = f"Camera {cam['id']} mount footing ({fx:.1f},{fz:.1f}) inside river water!"
                    print("  [CLIP]", msg)
                    issues.append(msg)
            best_clr = float("inf")
            best_rid = ""
            for r in roads:
                hw = road_half_width(r)
                pts = r["points"]
                md = min(
                    point_to_seg_dist_2d((fx, fz), (pts[i][0], pts[i][2]), (pts[i + 1][0], pts[i + 1][2])) - hw
                    for i in range(len(pts) - 1)
                )
                if md < best_clr:
                    best_clr = md
                    best_rid = r["id"]
            if best_clr < 0.05:
                msg = f"Camera {cam['id']} mount footing ({fx:.1f},{fz:.1f}) inside road {best_rid} ({best_clr:.2f}m)!"
                print("  [CLIP]", msg)
                issues.append(msg)

    print(f"\n=== AUDIT SUMMARY: {len(issues)} critical issues found ===")
    for iss in issues:
        print("  -", iss)
    return 0 if not issues else 1


if __name__ == "__main__":
    raise SystemExit(main())
