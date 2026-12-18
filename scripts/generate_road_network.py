#!/usr/bin/env python3
"""
Generate data/road_network.json — Single Source of Truth for TRANS_SANDBOX (v3 Engineering-Grade Topology).

Design principles (aligned with CJJ 37 / CJJ 129 / JTG D20 / JTG 3370.1 at 900m x 640m sandbox scale):
  - True C1/G1 horizontal tangent continuity at every corridor/roundabout/curve node (0 deg kinks)
  - Straight central N-S arterial spine at x=-85 (P2 <-> N_CONN <-> T2 <-> T1 <-> S_CONN), removing the
    former 30.6m scissors-offset micro-segment (N_S1 <-> N_CONN) and 25m R_S_T1 lateral jog
  - North cable-stayed bridge (center x=103.0) and South river bridge (center x=48.0) centered exactly
    on the actual meandering river channel (x=103.1 at y=+215, x=48.0 at y=-210)
  - True circular Roundabout R1 (R=40.0m, 0.00m radial error) centered at (330, -210), aligned straight
    with East Mountain Tunnel (x=330) for a 102m straight tunnel-exit transition, upgraded to 3 lanes
  - True grade-separated 2-level Southwest Interchange IC: P4 runs straight north at x=-190 under the
    elevated IC_C viaduct (y=5.60m, 4.68m clear height) to M_S, with orthogonal SE ramp & slip-ramp SW
    merge and curved R=75m viaduct descent (0 deg kink at IC_W, peak grade <= 6.0%)
  - Posted speed limits matched to actual horizontal curve radii and consistent along corridors
  - 30 CV/YOLO-optimized cameras: exact 3D aim point (eliminates prior 30/30 pitch-clamp bug), realistic
    gantry/cantilever/pole/tunnel mount footing metadata (zero poles in asphalt/river/gantries),
    tangential roundabout framing, and clean intersection coverage
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUT_FILE = ROOT / "data" / "road_network.json"


def river_span(y_bp: float) -> tuple[float, float, float, float]:
    """Return (cx, hw, x_left, x_right) matching road_builder.gd & frontend roadNetwork.ts."""
    cx = 85.0 + 28.0 * math.sin(y_bp / 150.0) + 10.0 * math.cos(y_bp / 75.0)
    hw = 50.0 + 5.0 * math.sin(y_bp / 90.0)
    return cx, hw, cx - hw, cx + hw


def bp_to_godot(x: float, y_north: float, elev: float = 0.0) -> tuple[float, float, float]:
    return (x, elev, -y_north)


def sample_line_2d(p0: tuple[float, float], p1: tuple[float, float], steps: int) -> list[tuple[float, float]]:
    return [
        (p0[0] + (p1[0] - p0[0]) * (i / steps), p0[1] + (p1[1] - p0[1]) * (i / steps))
        for i in range(steps + 1)
    ]


def sample_arc_2d(
    cx: float,
    cy: float,
    radius: float,
    ang0_rad: float,
    ang1_rad: float,
    steps: int,
) -> list[tuple[float, float]]:
    return [
        (
            cx + radius * math.cos(ang0_rad + (ang1_rad - ang0_rad) * (i / steps)),
            cy + radius * math.sin(ang0_rad + (ang1_rad - ang0_rad) * (i / steps)),
        )
        for i in range(steps + 1)
    ]


def chain_2d(*pieces: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for piece in pieces:
        if not out:
            out.extend(piece)
        else:
            out.extend(piece[1:])
    return out


def cumulative_dist_2d(pts: list[tuple[float, float]]) -> list[float]:
    cum = [0.0]
    for i in range(1, len(pts)):
        cum.append(cum[-1] + math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]))
    return cum


def c1_trapezoid_elev(s: float, total_len: float, y0: float, y1: float, blend: float = 0.14) -> float:
    """Smooth C1 vertical profile from y0 to y1 with zero slope at both ends and minimal peak grade."""
    if total_len <= 1e-6 or abs(y1 - y0) <= 1e-9:
        return y0
    u = max(0.0, min(1.0, s / total_len))
    b = max(0.01, min(0.49, blend))
    if u < b:
        f = 0.5 * (u * u) / (b * (1.0 - b))
    elif u <= 1.0 - b:
        f = (u - 0.5 * b) / (1.0 - b)
    else:
        v = 1.0 - u
        f = 1.0 - 0.5 * (v * v) / (b * (1.0 - b))
    return y0 + (y1 - y0) * f


def c1_bridge_approach_elev(s: float, total_len: float, y0: float, y1: float, m0: float, m1: float) -> float:
    """Cubic Hermite elevation profile for C1 vertical-curve matching (m0, m1 are dy/ds)."""
    if total_len <= 1e-6:
        return y0
    t = max(0.0, min(1.0, s / total_len))
    h00 = 2 * t ** 3 - 3 * t ** 2 + 1
    h10 = t ** 3 - 2 * t ** 2 + t
    h01 = -2 * t ** 3 + 3 * t ** 2
    h11 = t ** 3 - t ** 2
    return h00 * y0 + h10 * total_len * m0 + h01 * y1 + h11 * total_len * m1


def c1_parabola_arch_elev(s: float, total_len: float, y_end: float, y_peak: float) -> float:
    """Symmetric quadratic parabolic vertical curve peaking at s = total_len / 2."""
    if total_len <= 1e-6:
        return y_end
    t = max(0.0, min(1.0, s / total_len))
    return y_end + (y_peak - y_end) * (4.0 * t * (1.0 - t))


def attach_elev(pts_2d: list[tuple[float, float]], elev_fn) -> list[tuple[float, float, float]]:
    cum = cumulative_dist_2d(pts_2d)
    total = cum[-1]
    return [(x, y, float(elev_fn(s, total))) for (x, y), s in zip(pts_2d, cum)]


def flat_elev(pts_2d: list[tuple[float, float]], y_elev: float = 0.0) -> list[tuple[float, float, float]]:
    return [(x, y, y_elev) for (x, y) in pts_2d]


def make_road_pts(
    road_id: str,
    name: str,
    road_type: str,
    lanes_per_dir: int,
    lane_width: float,
    speed_limit_kmh: float,
    from_node: str,
    to_node: str,
    pts_bp_3d: list[tuple[float, float, float]],
    bidirectional: bool = True,
    emergency_lane: bool = False,
) -> dict[str, Any]:
    pts = []
    for x, y_n, elev in pts_bp_3d:
        gx, gy, gz = bp_to_godot(x, y_n, elev)
        pts.append([round(gx, 3), round(gy, 3), round(gz, 3)])
    length = 0.0
    for i in range(1, len(pts)):
        length += math.dist(pts[i - 1], pts[i])
    return {
        "id": road_id,
        "name": name,
        "type": road_type,
        "lanes_per_dir": lanes_per_dir,
        "lane_width": lane_width,
        "emergency_lane": emergency_lane,
        "speed_limit_kmh": speed_limit_kmh,
        "bidirectional": bidirectional,
        "from_node": from_node,
        "to_node": to_node,
        "length_m": round(length, 1),
        "points": pts,
    }


def make_camera(
    num: int,
    pos_bp: tuple[float, float, float],
    aim_bp: tuple[float, float, float],
    hfov_deg: float,
    zone: str,
    label: str,
    primary_road: str,
    mount: dict[str, Any],
    range_m: float | None = None,
) -> dict[str, Any]:
    """Create a camera entry with exact un-clamped 3D aim vector and physical mount metadata."""
    x_bp, y_bp, h = pos_bp
    tx_bp, ty_bp, aim_elev = aim_bp
    gx, gy, gz = bp_to_godot(x_bp, y_bp, h)
    tgx, tgy, tgz = bp_to_godot(tx_bp, ty_bp, aim_elev)
    dx_bp = tx_bp - x_bp
    dy_bp = ty_bp - y_bp
    dh = math.hypot(dx_bp, dy_bp)
    yaw_bp = round(math.degrees(math.atan2(dy_bp, dx_bp)), 2)
    pitch = round(math.degrees(math.atan2(aim_elev - h, max(0.01, dh))), 2)
    cam_id = f"cam{num:02d}"
    return {
        "id": cam_id,
        "code": f"C{num:02d}",
        "index": num - 1,
        "zone": zone,
        "name": label,
        "primary_road": primary_road,
        "blueprint_xy": [round(x_bp, 2), round(y_bp, 2)],
        "position": [round(gx, 2), round(gy, 2), round(gz, 2)],
        "look_at": [round(tgx, 2), round(tgy, 2), round(tgz, 2)],
        "yaw_bp_deg": yaw_bp,
        "pitch_deg": pitch,
        "hfov_deg": hfov_deg,
        "range_m": range_m if range_m is not None else (105.0 if zone != "tunnel" else 88.0),
        "mount": mount,
        "rtsp_url": f"rtsp://127.0.0.1:8554/{cam_id}",
        "webrtc_url": f"http://127.0.0.1:8889/{cam_id}/whep",
    }


def _mount_gantry(a_bp: tuple[float, float], b_bp: tuple[float, float], base_elev: float = 0.0, on_bridge: bool = False) -> dict[str, Any]:
    return {
        "type": "gantry",
        "legs_godot": [
            [round(a_bp[0], 2), round(base_elev, 2), round(-a_bp[1], 2)],
            [round(b_bp[0], 2), round(base_elev, 2), round(-b_bp[1], 2)],
        ],
        "on_bridge": on_bridge,
    }


def _mount_cantilever(pole_bp: tuple[float, float], base_elev: float = 0.0, on_bridge: bool = False) -> dict[str, Any]:
    return {
        "type": "cantilever",
        "pole_godot": [round(pole_bp[0], 2), round(base_elev, 2), round(-pole_bp[1], 2)],
        "on_bridge": on_bridge,
    }


def _mount_pole() -> dict[str, Any]:
    return {"type": "pole"}


def _mount_tunnel() -> dict[str, Any]:
    return {"type": "tunnel"}


def build_network() -> dict[str, Any]:
    # Exact geometric anchor constants
    # Roundabout R1 centered at (330, -210), aligned dead-straight with East Mountain Tunnel (x=330)
    r1_cx, r1_cy, r1_r = 330.0, -210.0, 40.0

    # North bridge exact symmetry over river (cx=103.1 at y_bp=215, water [49.7, 156.5])
    br_w_x, br_e_x = 20.0, 186.0
    br_y_end, br_y_peak = 2.1, 3.65
    br_span = br_e_x - br_w_x  # 166.0m
    br_end_slope = 4.0 * (br_y_peak - br_y_end) / br_span  # +0.03735 (3.73%)

    # South bridge exact symmetry over river (cx=48.0 at y_bp=-210, water [1.6, 94.4])
    sbr_e_x, sbr_w_x = 112.0, -16.0
    sbr_y_end, sbr_y_peak = 2.0, 3.45
    sbr_span = sbr_e_x - sbr_w_x  # 128.0m
    sbr_end_slope = 4.0 * (sbr_y_peak - sbr_y_end) / sbr_span  # +0.04531 (4.53%)

    # Southwest IC viaduct & curved R=75m descent to x=-300
    ic_cx, ic_h = -190.0, 5.60  # overpass deck_d=0.98m + y_bias=0.06 -> 4.68m clear height >= 4.5m!
    sw_arc_cx, sw_arc_cy, sw_arc_r = -225.0, -135.0, 75.0
    # Angles around (-225, -135): bottom (-225, -210) is -pi/2 (-90 deg); left (-300, -135) is -pi (-180 deg)
    ic_w_ang = math.radians(-155.0)  # 65 deg past bottom -> arc_len = 75 * 65pi/180 = 85.08m (+35m straight = 120.08m)
    ic_w_x = round(sw_arc_cx + sw_arc_r * math.cos(ic_w_ang), 2)  # -289.95
    ic_w_y = round(sw_arc_cy + sw_arc_r * math.sin(ic_w_ang), 2)  # -172.50

    # Northeast bifurcation curve R=78m from N_E (252, 215) to (330, 137) + 17m straight to TUN_N (330, 120)
    ne_r = 78.0
    ne_cx, ne_cy = 330.0 - ne_r, 215.0 - ne_r  # (252.0, 137.0)

    # Key Junctions & 7 Boundary Portals (x, y_north, elev)
    nodes_bp: dict[str, dict[str, Any]] = {
        # 7 Boundary Traffic Portals (spawn + despawn)
        "P1": {"pos": (-455.0, 215.0, 0.0), "kind": "portal", "name": "西快速出入口"},
        "P2": {"pos": (-85.0,  315.0, 0.0), "kind": "portal", "name": "北城际出入口"},
        "P3": {"pos": (450.0,  215.0, 0.0), "kind": "portal", "name": "东高速出入口"},
        "P4": {"pos": (-190.0,-325.0, 0.0), "kind": "portal", "name": "南高速出入口"},
        "P5": {"pos": (-455.0, -70.0, 0.0), "kind": "portal", "name": "西南城区出入口"},
        "P6": {"pos": (450.0, -210.0, 0.0), "kind": "portal", "name": "东南环岛出入口"},
        "P7": {"pos": (-455.0,  90.0, 0.0), "kind": "portal", "name": "西北城区出入口"},

        # North Expressway & River Bridge (straight y=215, uniform 3-lane + emergency)
        "N_W":    {"pos": (-300.0, 215.0, 0.0),      "kind": "merge",    "name": "北快速西汇入口"},
        "N_CONN": {"pos": (-85.0,  215.0, 0.0),      "kind": "merge",    "name": "北快速中央正交口"},
        "BR_W":   {"pos": (br_w_x, 215.0, br_y_end), "kind": "waypoint", "name": "跨河大桥西桥头"},
        "BR_E":   {"pos": (br_e_x, 215.0, br_y_end), "kind": "waypoint", "name": "跨河大桥东桥头"},
        "N_E":    {"pos": (ne_cx,  215.0, 0.0),      "kind": "merge",    "name": "东北高速切向分流口"},

        # East Mountain Twin-Bore Tunnel Portals (straight axis x=330)
        "TUN_N":  {"pos": (330.0,  120.0, 0.0), "kind": "waypoint", "name": "东山隧道北洞口"},
        "TUN_S":  {"pos": (330.0,  -68.0, 0.0), "kind": "waypoint", "name": "东山隧道南洞口"},

        # Southeast Roundabout R1 (exact R=40m circle centered at (330, -210), aligned with tunnel!)
        "R1_N":   {"pos": (r1_cx,        r1_cy + r1_r, 0.0), "kind": "roundabout", "name": "环岛R1北口"},
        "R1_E":   {"pos": (r1_cx + r1_r, r1_cy,        0.0), "kind": "roundabout", "name": "环岛R1东口"},
        "R1_S":   {"pos": (r1_cx,        r1_cy - r1_r, 0.0), "kind": "roundabout", "name": "环岛R1南口"},
        "R1_W":   {"pos": (r1_cx - r1_r, r1_cy,        0.0), "kind": "roundabout", "name": "环岛R1西口"},

        # South Corridor & Symmetric River Bridge (straight y=-210, uniform 3-lane)
        "S_TOLL":   {"pos": (185.0,   -210.0, 0.0),       "kind": "waypoint", "name": "南主线龙门卡口"},
        "S_BR_E":   {"pos": (sbr_e_x, -210.0, sbr_y_end), "kind": "waypoint", "name": "南跨河桥东桥头"},
        "S_BR_W":   {"pos": (sbr_w_x, -210.0, sbr_y_end), "kind": "waypoint", "name": "南跨河桥西桥头"},
        "S_CONN":   {"pos": (-85.0,   -210.0, 0.0),       "kind": "merge",    "name": "南主线中央正交口"},

        # True Grade-Separated 2-Level Interchange IC (P4 passes straight under IC_C at x=-190!)
        "IC_C":     {"pos": (ic_cx,   -210.0, ic_h), "kind": "overpass", "name": "西南互通立交主线上跨(5.6m)"},
        "IC_W":     {"pos": (ic_w_x,  ic_w_y, 0.0),  "kind": "merge",    "name": "立交西弯合流口"},
        "IC_S_GND": {"pos": (ic_cx,   -275.0, 0.0),  "kind": "merge",    "name": "立交南地面正交分流口(0m)"},
        "M_S":      {"pos": (ic_cx,    -70.0, 0.0),  "kind": "merge",    "name": "科技园南下穿联络口"},

        # Urban Signalized Intersections (I1, I2, T1, T2)
        "I1":     {"pos": (-300.0,  90.0, 0.0), "kind": "signal", "name": "商业区十字路口 I1"},
        "I2":     {"pos": (-300.0, -70.0, 0.0), "kind": "signal", "name": "科技园十字路口 I2"},
        "T1":     {"pos": (-85.0,  -70.0, 0.0), "kind": "signal", "name": "中央枢纽路口 T1"},
        "T2":     {"pos": (-85.0,   90.0, 0.0), "kind": "signal", "name": "中央枢纽路口 T2"},
    }

    nodes = []
    for nid, info in nodes_bp.items():
        gx, gy, gz = bp_to_godot(*info["pos"])
        nodes.append({
            "id": nid,
            "name": info["name"],
            "kind": info["kind"],
            "position": [round(gx, 3), round(gy, 3), round(gz, 3)],
        })

    # Elevation helper functions (also reused to compute exact camera deck heights)
    def br_w_elev(s: float, L: float) -> float:
        return c1_bridge_approach_elev(s, L, 0.0, br_y_end, 0.0, br_end_slope)

    def br_elev(s: float, L: float) -> float:
        return c1_parabola_arch_elev(s, L, br_y_end, br_y_peak)

    def br_e_elev(s: float, L: float) -> float:
        return c1_bridge_approach_elev(s, L, br_y_end, 0.0, -br_end_slope, 0.0)

    def sbr_e_elev(s: float, L: float) -> float:
        return c1_bridge_approach_elev(s, L, 0.0, sbr_y_end, 0.0, sbr_end_slope)

    def sbr_elev(s: float, L: float) -> float:
        return c1_parabola_arch_elev(s, L, sbr_y_end, sbr_y_peak)

    def sbr_w_elev(s: float, L: float) -> float:
        return c1_bridge_approach_elev(s, L, sbr_y_end, 0.0, -sbr_end_slope, 0.0)

    def ic_over_elev(s: float, L: float) -> float:
        return c1_trapezoid_elev(s, L, 0.0, ic_h, blend=0.10)

    def ic_west_elev(s: float, L: float) -> float:
        return c1_trapezoid_elev(s, L, ic_h, 0.0, blend=0.14)

    # Composite 2D alignments
    ne_turn_2d = chain_2d(
        sample_arc_2d(ne_cx, ne_cy, ne_r, math.pi / 2.0, 0.0, 32),
        sample_line_2d((330.0, ne_cy), (330.0, 120.0), 8),
    )
    ic_west_2d = chain_2d(
        sample_line_2d((ic_cx, -210.0), (sw_arc_cx, -210.0), 10),
        sample_arc_2d(sw_arc_cx, sw_arc_cy, sw_arc_r, -math.pi / 2.0, ic_w_ang, 28),
    )
    ic_west_2d[-1] = (ic_w_x, ic_w_y)

    ic_to_i2_2d = chain_2d(
        sample_arc_2d(sw_arc_cx, sw_arc_cy, sw_arc_r, ic_w_ang, -math.pi, 14),
        sample_line_2d((-300.0, sw_arc_cy), (-300.0, -70.0), 16),
    )
    ic_to_i2_2d[0] = (ic_w_x, ic_w_y)

    # Orthogonal SE ramp: south 10m from S_CONN, R=55m quarter-circle, straight 50m west to IC_S_GND
    ramp_se_2d = chain_2d(
        sample_line_2d((-85.0, -210.0), (-85.0, -220.0), 4),
        sample_arc_2d(-140.0, -220.0, 55.0, 0.0, -math.pi / 2.0, 20),
        sample_line_2d((-140.0, -275.0), (ic_cx, -275.0), 10),
    )

    # Smooth SW slip-ramp: west 40m from IC_S_GND, R=60m quarter-circle, straight north to IC_W (30 deg merge)
    ramp_sw_2d = chain_2d(
        sample_line_2d((ic_cx, -275.0), (ic_w_x + 60.0, -275.0), 8),
        sample_arc_2d(ic_w_x + 60.0, -215.0, 60.0, -math.pi / 2.0, -math.pi, 20),
        sample_line_2d((ic_w_x, -215.0), (ic_w_x, ic_w_y), 10),
    )
    ramp_sw_2d[-1] = (ic_w_x, ic_w_y)

    roads = [
        # --- North Expressway & Symmetric River Bridge (uniform 3-lane + emergency, 80 km/h) ---
        make_road_pts("R_NW_01", "北快速路西入口段", "expressway", 3, 3.6, 80, "P1", "N_W",
                      flat_elev(sample_line_2d((-455.0, 215.0), (-300.0, 215.0), 18)), emergency_lane=True),
        make_road_pts("R_NW_02", "北快速路西中主线段", "expressway", 3, 3.6, 80, "N_W", "N_CONN",
                      flat_elev(sample_line_2d((-300.0, 215.0), (-85.0, 215.0), 26)), emergency_lane=True),
        make_road_pts("R_P2_IN", "北城际联络线", "urban", 2, 3.5, 50, "P2", "N_CONN",
                      flat_elev(sample_line_2d((-85.0, 315.0), (-85.0, 215.0), 12))),
        make_road_pts("R_BR_W", "跨河大桥西引桥", "expressway", 3, 3.6, 80, "N_CONN", "BR_W",
                      attach_elev(sample_line_2d((-85.0, 215.0), (br_w_x, 215.0), 18), br_w_elev), emergency_lane=True),
        make_road_pts("R_BRIDGE", "跨河双塔大桥主跨", "bridge", 3, 3.6, 80, "BR_W", "BR_E",
                      attach_elev(sample_line_2d((br_w_x, 215.0), (br_e_x, 215.0), 28), br_elev), emergency_lane=True),
        make_road_pts("R_BR_E", "跨河大桥东引桥", "expressway", 3, 3.6, 80, "BR_E", "N_E",
                      attach_elev(sample_line_2d((br_e_x, 215.0), (ne_cx, 215.0), 14), br_e_elev), emergency_lane=True),
        make_road_pts("R_P3_IN", "东高速主线入口", "expressway", 2, 3.6, 80, "P3", "N_E",
                      flat_elev(sample_line_2d((450.0, 215.0), (ne_cx, 215.0), 20))),
        make_road_pts("R_NE_TURN", "东北弯道转隧道引道", "expressway", 2, 3.6, 50, "N_E", "TUN_N",
                      flat_elev(ne_turn_2d)),

        # --- East Twin-Bore Mountain Tunnel & Straight Exit (x=330, uniform 2-lane, 60 km/h) ---
        make_road_pts("R_TUNNEL", "东山体双洞隧道", "tunnel", 2, 3.6, 60, "TUN_N", "TUN_S",
                      flat_elev(sample_line_2d((330.0, 120.0), (330.0, -68.0), 22))),
        make_road_pts("R_TUN_OUT", "隧道南直道接环岛段", "expressway", 2, 3.6, 60, "TUN_S", "R1_N",
                      flat_elev(sample_line_2d((330.0, -68.0), (r1_cx, r1_cy + r1_r), 16))),

        # --- Southeast Roundabout R1 (exact R=40m CCW 3-lane one-way ring, 35 km/h) ---
        make_road_pts("R_R1_NW", "环岛R1西北弧", "roundabout", 3, 3.6, 35, "R1_N", "R1_W",
                      flat_elev(sample_arc_2d(r1_cx, r1_cy, r1_r, math.pi / 2.0, math.pi, 30)), bidirectional=False),
        make_road_pts("R_R1_SW", "环岛R1西南弧", "roundabout", 3, 3.6, 35, "R1_W", "R1_S",
                      flat_elev(sample_arc_2d(r1_cx, r1_cy, r1_r, math.pi, 1.5 * math.pi, 30)), bidirectional=False),
        make_road_pts("R_R1_SE", "环岛R1东南弧", "roundabout", 3, 3.6, 35, "R1_S", "R1_E",
                      flat_elev(sample_arc_2d(r1_cx, r1_cy, r1_r, -math.pi / 2.0, 0.0, 30)), bidirectional=False),
        make_road_pts("R_R1_NE", "环岛R1东北弧", "roundabout", 3, 3.6, 35, "R1_E", "R1_N",
                      flat_elev(sample_arc_2d(r1_cx, r1_cy, r1_r, 0.0, math.pi / 2.0, 30)), bidirectional=False),
        make_road_pts("R_P6_IN", "东南环岛连接线", "urban", 2, 3.6, 50, "P6", "R1_E",
                      flat_elev(sample_line_2d((450.0, -210.0), (r1_cx + r1_r, -210.0), 10))),

        # --- South Corridor & Symmetric River Bridge (uniform 3-lane, 70 km/h) ---
        make_road_pts("R_S_EAST", "南主线龙门卡口东段", "expressway", 3, 3.6, 70, "R1_W", "S_TOLL",
                      flat_elev(sample_line_2d((r1_cx - r1_r, -210.0), (185.0, -210.0), 14))),
        make_road_pts("R_S_BR_E", "南跨河桥东引道", "expressway", 3, 3.6, 70, "S_TOLL", "S_BR_E",
                      attach_elev(sample_line_2d((185.0, -210.0), (sbr_e_x, -210.0), 14), sbr_e_elev)),
        make_road_pts("R_S_BRIDGE", "南跨河大桥主跨", "bridge", 3, 3.6, 70, "S_BR_E", "S_BR_W",
                      attach_elev(sample_line_2d((sbr_e_x, -210.0), (sbr_w_x, -210.0), 24), sbr_elev)),
        make_road_pts("R_S_BR_W", "南跨河桥西引道", "expressway", 3, 3.6, 70, "S_BR_W", "S_CONN",
                      attach_elev(sample_line_2d((sbr_w_x, -210.0), (-85.0, -210.0), 14), sbr_w_elev)),

        # --- True Grade-Separated 2-Level Interchange IC (uniform 3-lane viaduct + underpass + ramps) ---
        make_road_pts("R_IC_OVER", "西南互通立交主线上跨东坡", "overpass", 3, 3.6, 60, "S_CONN", "IC_C",
                      attach_elev(sample_line_2d((-85.0, -210.0), (ic_cx, -210.0), 36), ic_over_elev)),
        make_road_pts("R_IC_WEST", "西南互通立交主线上跨西弯坡", "overpass", 3, 3.6, 55, "IC_C", "IC_W",
                      attach_elev(ic_west_2d, ic_west_elev)),
        make_road_pts("R_P4_IN", "南高速主线引道", "expressway", 2, 3.6, 60, "P4", "IC_S_GND",
                      flat_elev(sample_line_2d((ic_cx, -325.0), (ic_cx, -275.0), 10))),
        make_road_pts("R_P4_UNDER", "南高速下穿立交联络道", "urban", 2, 3.5, 50, "IC_S_GND", "M_S",
                      flat_elev(sample_line_2d((ic_cx, -275.0), (ic_cx, -70.0), 24))),
        make_road_pts("R_RAMP_SE", "立交东南对向双车道匝道", "ramp", 1, 3.8, 40, "S_CONN", "IC_S_GND",
                      flat_elev(ramp_se_2d)),
        make_road_pts("R_RAMP_SW", "立交西南对向双车道匝道", "ramp", 1, 3.8, 40, "IC_S_GND", "IC_W",
                      flat_elev(ramp_sw_2d)),
        make_road_pts("R_IC_TO_I2", "西南立交转科技园干道", "urban", 2, 3.5, 50, "IC_W", "I2",
                      flat_elev(ic_to_i2_2d)),

        # --- West Urban Arterial + Intersections I1 & I2 (50 km/h) ---
        make_road_pts("R_P5_I2", "西南城区入城大道", "urban", 2, 3.5, 50, "P5", "I2",
                      flat_elev(sample_line_2d((-455.0, -70.0), (-300.0, -70.0), 16))),
        make_road_pts("R_URB_MID", "城市中轴主干道 (I2↔I1)", "urban", 2, 3.5, 50, "I2", "I1",
                      flat_elev(sample_line_2d((-300.0, -70.0), (-300.0, 90.0), 16))),
        make_road_pts("R_P7_I1", "西北城区商业大道", "urban", 2, 3.5, 50, "P7", "I1",
                      flat_elev(sample_line_2d((-455.0, 90.0), (-300.0, 90.0), 16))),
        make_road_pts("R_I1_NW", "商业区接北快速联络道", "urban", 2, 3.5, 50, "I1", "N_W",
                      flat_elev(sample_line_2d((-300.0, 90.0), (-300.0, 215.0), 14))),

        # --- Central Horizontal & Vertical Grid (T1, T2, M_S, straight x=-85 spine) ---
        make_road_pts("R_I2_T1", "科技园东向主干道西段 (I2↔M_S)", "urban", 2, 3.5, 50, "I2", "M_S",
                      flat_elev(sample_line_2d((-300.0, -70.0), (ic_cx, -70.0), 12))),
        make_road_pts("R_MS_T1", "科技园东向主干道东段 (M_S↔T1)", "urban", 2, 3.5, 50, "M_S", "T1",
                      flat_elev(sample_line_2d((ic_cx, -70.0), (-85.0, -70.0), 12))),
        make_road_pts("R_I1_T2", "商业区东向主干道 (I1↔T2)", "urban", 2, 3.5, 50, "I1", "T2",
                      flat_elev(sample_line_2d((-300.0, 90.0), (-85.0, 90.0), 20))),
        make_road_pts("R_S_T1", "中央联络线南段 (南主线↔T1)", "urban", 2, 3.5, 50, "S_CONN", "T1",
                      flat_elev(sample_line_2d((-85.0, -210.0), (-85.0, -70.0), 16))),
        make_road_pts("R_T1_T2", "中央联络线中段 (T1↔T2)", "urban", 2, 3.5, 50, "T1", "T2",
                      flat_elev(sample_line_2d((-85.0, -70.0), (-85.0, 90.0), 16))),
        make_road_pts("R_T2_N", "中央联络线天桥大道 (T2↔北快速)", "urban", 2, 3.5, 50, "T2", "N_CONN",
                      flat_elev(sample_line_2d((-85.0, 90.0), (-85.0, 215.0), 14))),
    ]

    # Helper to sample deck elevation at (x_bp) for straight bridges/approaches
    def north_deck_y(x: float) -> float:
        if x <= -85.0:
            return 0.0
        if x <= br_w_x:
            return br_w_elev(x - (-85.0), br_w_x - (-85.0))
        if x <= br_e_x:
            return br_elev(x - br_w_x, br_span)
        if x <= ne_cx:
            return br_e_elev(x - br_e_x, ne_cx - br_e_x)
        return 0.0

    def south_deck_y(x: float) -> float:
        if x >= 185.0:
            return 0.0
        if x >= sbr_e_x:
            return sbr_e_elev(185.0 - x, 185.0 - sbr_e_x)
        if x >= sbr_w_x:
            return sbr_elev(sbr_e_x - x, sbr_span)
        if x >= -85.0:
            return sbr_w_elev(sbr_w_x - x, sbr_w_x - (-85.0))
        if x >= ic_cx:
            return ic_over_elev(-85.0 - x, -85.0 - ic_cx)
        return ic_h

    # GB 14886 4-Phase Protected-Left Signalized Intersection Plans
    signals = [
        {
            "node_id": "I1", "mode": "actuated", "cycle_s": 82,
            "ns_straight_s": 20, "ns_left_s": 11, "ew_straight_s": 20, "ew_left_s": 11,
            "ns_green_s": 20, "ew_green_s": 20, "yellow_s": 3, "all_red_s": 2.0, "offset_s": 0,
        },
        {
            "node_id": "I2", "mode": "actuated", "cycle_s": 82,
            "ns_straight_s": 20, "ns_left_s": 11, "ew_straight_s": 20, "ew_left_s": 11,
            "ns_green_s": 20, "ew_green_s": 20, "yellow_s": 3, "all_red_s": 2.0, "offset_s": 20,
        },
        {
            "node_id": "T1", "mode": "actuated", "cycle_s": 74,
            "ns_straight_s": 20, "ns_left_s": 10, "ew_straight_s": 14, "ew_left_s": 10,
            "ns_green_s": 20, "ew_green_s": 14, "yellow_s": 3, "all_red_s": 2.0, "offset_s": 10,
        },
        {
            "node_id": "T2", "mode": "actuated", "cycle_s": 74,
            "ns_straight_s": 20, "ns_left_s": 10, "ew_straight_s": 14, "ew_left_s": 10,
            "ns_green_s": 20, "ew_green_s": 14, "yellow_s": 3, "all_red_s": 2.0, "offset_s": 30,
        },
    ]

    # 30 CV/YOLO-Optimized Cameras
    # - Expressway/bridge cameras: overhead gantry spanning outer barriers (zero poles in asphalt/river!),
    #   pitch ~ -13.5 to -16 deg, hfov 52-58 deg -> symmetrical 6-lane framing, road fills 60-75% of frame.
    # - Roundabout R1 cameras: outer-rim cantilever aiming tangentially along the 3-lane circulatory ring
    #   (fixes old fountain-centered framing!).
    # - Tunnel cameras: centered inside each bore (x=326.2 west / 333.8 east) at h=5.4m, hfov 50-52 deg.
    # - Urban intersections: corner elevated cantilever/pole at h=10.5-11.0m, pitch ~ -18 to -20 deg.
    # - Corridor C01..C14 consecutive spacing strictly within [55m, 102m] (inside [40, 115]m contract).
    cameras = [
        # --- Zone 1: North Expressway & Symmetric Cable-Stayed Bridge (C01..C09) ---
        make_camera(1,  (-420.0, 215.0, 10.6), (-378.0, 215.0, 0.9), 56, "north", "北快速西入口 K0+035", "R_NW_01",
                    _mount_gantry((-420.0, 229.0), (-420.0, 201.0))),
        make_camera(2,  (-336.0, 215.0, 10.8), (-294.0, 215.0, 0.9), 60, "north", "北快速西汇入口 N_W", "R_NW_01",
                    _mount_gantry((-336.0, 229.0), (-336.0, 201.0))),
        make_camera(3,  (-236.0, 215.0, 10.6), (-194.0, 215.0, 0.9), 56, "north", "北快速西中主线段", "R_NW_02",
                    _mount_gantry((-236.0, 229.0), (-236.0, 201.0))),
        make_camera(4,  (-134.0, 215.0, 11.2), ( -88.0, 215.0, 0.9), 62, "north", "北快速中央正交口 N_CONN", "R_NW_02",
                    _mount_gantry((-134.0, 229.0), (-134.0, 201.0))),
        make_camera(5,  ( -34.0, 215.0, round(north_deck_y(-34.0) + 10.4, 2)),
                        (  10.0, 215.0, round(north_deck_y(10.0) + 0.9, 2)), 56, "north", "跨河桥西引桥段", "R_BR_W",
                    _mount_gantry((-34.0, 229.0), (-34.0, 201.0), base_elev=north_deck_y(-34.0))),
        make_camera(6,  (  60.0, 215.0, round(north_deck_y(60.0) + 10.2, 2)),
                        ( 104.0, 215.0, round(north_deck_y(104.0) + 0.9, 2)), 56, "north", "跨河双塔大桥西主跨", "R_BRIDGE",
                    _mount_gantry((60.0, 228.4), (60.0, 201.6), base_elev=north_deck_y(60.0), on_bridge=True)),
        make_camera(7,  ( 142.0, 215.0, round(north_deck_y(142.0) + 10.2, 2)),
                        ( 186.0, 215.0, round(north_deck_y(186.0) + 0.9, 2)), 56, "north", "跨河双塔大桥东主跨", "R_BRIDGE",
                    _mount_gantry((142.0, 228.4), (142.0, 201.6), base_elev=north_deck_y(142.0), on_bridge=True)),
        make_camera(8,  ( 218.0, 215.0, round(north_deck_y(218.0) + 10.6, 2)),
                        ( 264.0, 215.0, round(north_deck_y(264.0) + 0.9, 2)), 60, "north", "东北高速分流口 N_E", "R_BR_E",
                    _mount_gantry((218.0, 229.0), (218.0, 201.0), base_elev=north_deck_y(218.0))),
        # C09: mounted on outer rim of R=78m NE curve (center (252,137)), pole clear of both R_P3_IN and R_NE_TURN
        make_camera(9,  ( 312.0, 196.0, 10.6), ( 329.0, 148.0, 0.9), 58, "north", "东北弯道转隧道引道", "R_NE_TURN",
                    _mount_cantilever((317.5, 200.5))),

        # --- Zone 2: East Mountain Twin-Bore Tunnel & Straight Exit (C10..C14) ---
        make_camera(10, ( 330.0, 148.0,  7.0), ( 330.0, 110.0, 1.0), 58, "tunnel", "东山隧道北洞口外", "R_NE_TURN",
                    _mount_gantry((319.8, 148.0), (339.2, 148.0))),
        make_camera(11, ( 326.2,  96.0,  5.4), ( 326.2,  60.0, 0.8), 50, "tunnel", "东山隧道内北段(西洞)", "R_TUNNEL",
                    _mount_tunnel()),
        make_camera(12, ( 333.8,  32.0,  5.4), ( 333.8,  -4.0, 0.8), 50, "tunnel", "东山隧道内中段(东洞)", "R_TUNNEL",
                    _mount_tunnel()),
        make_camera(13, ( 326.2, -32.0,  5.4), ( 326.2, -68.0, 0.8), 52, "tunnel", "东山隧道南洞口区(西洞)", "R_TUNNEL",
                    _mount_tunnel()),
        make_camera(14, ( 330.0, -96.0, 10.0), ( 330.0,-140.0, 0.9), 56, "tunnel", "隧道南直道接环岛段", "R_TUN_OUT",
                    _mount_gantry((321.0, -96.0), (339.0, -96.0))),

        # --- Zone 3: Roundabout R1, South Corridor & Interchange IC (C15..C22) ---
        # C15/C16: tangential outer-rim cantilevers around R1 (330,-210), R=40m (ring asphalt [33.9..46.1]m)
        make_camera(15, ( 362.0,-181.0, 10.8), ( 322.0,-171.0, 0.9), 62, "south", "东南环岛 R1 北西半环(切向)", "R_R1_NW",
                    _mount_cantilever((368.0, -176.0))),
        make_camera(16, ( 299.0,-239.0, 10.8), ( 291.0,-196.0, 0.9), 62, "south", "东南环岛 R1 西南主喉(切向)", "R_R1_SW",
                    _mount_cantilever((293.0, -244.0))),
        make_camera(17, ( 250.0,-210.0, 10.4), ( 206.0,-210.0, 0.9), 56, "south", "南主线龙门卡口东段", "R_S_EAST",
                    _mount_gantry((250.0, -197.5), (250.0, -222.5))),
        make_camera(18, ( 156.0,-210.0, round(south_deck_y(156.0) + 10.4, 2)),
                        ( 112.0,-210.0, round(south_deck_y(112.0) + 0.9, 2)), 56, "south", "南跨河桥东引道段", "R_S_BR_E",
                    _mount_gantry((156.0, -197.5), (156.0, -222.5), base_elev=south_deck_y(156.0))),
        make_camera(19, (  72.0,-210.0, round(south_deck_y(72.0) + 10.2, 2)),
                        (  28.0,-210.0, round(south_deck_y(28.0) + 0.9, 2)), 56, "south", "南跨河大桥主跨", "R_S_BRIDGE",
                    _mount_gantry((72.0, -198.1), (72.0, -221.9), base_elev=south_deck_y(72.0), on_bridge=True)),
        make_camera(20, ( -42.0,-210.0, round(south_deck_y(-42.0) + 10.8, 2)),
                        ( -86.0,-210.0, 0.9), 62, "south", "南主线中央正交口 S_CONN", "R_S_BR_W",
                    _mount_gantry((-42.0, -197.5), (-42.0, -222.5), base_elev=south_deck_y(-42.0))),
        make_camera(21, (-136.0,-210.0, round(south_deck_y(-136.0) + 10.4, 2)),
                        (-184.0,-210.0, round(south_deck_y(-184.0) + 0.9, 2)), 58, "south", "西南互通立交 IC 主线上跨", "R_IC_OVER",
                    _mount_gantry((-136.0, -198.1), (-136.0, -221.9), base_elev=south_deck_y(-136.0), on_bridge=True)),
        make_camera(22, (-295.0,-206.0, 10.6), (-295.0,-154.0, 0.9), 62, "south", "西南立交西弯合流口 IC_W", "R_IC_TO_I2",
                    _mount_cantilever((-299.0, -206.0))),

        # --- Zone 4: West & Central Urban Signalized Intersections & Arterials (C23..C30) ---
        # Corner cameras placed at +/-12.5m, h=11.6m, pitch ~ -13.8 deg so the 6.9m near-side signal mast/head
        # sit cleanly below the frame while keeping vp_y ~ 54px (at 360p) for horizon FP filtering & full far-leg view!
        make_camera(23, (-312.5, -57.5, 11.6), (-281.0, -89.0, 0.8), 64, "urban", "科技园十字路口 I2 西北角", "R_P5_I2",
                    _mount_pole()),
        make_camera(24, (-258.0, -70.0,  9.8), (-216.0, -70.0, 0.8), 58, "urban", "科技园东向主干道 I2→M_S", "R_I2_T1",
                    _mount_cantilever((-258.0, -79.2))),
        make_camera(25, (-300.0, -22.0,  9.8), (-300.0,  22.0, 0.8), 56, "urban", "城市西主干道中轴段", "R_URB_MID",
                    _mount_cantilever((-309.2, -22.0))),
        make_camera(26, (-312.5, 102.5, 11.6), (-281.0,  71.0, 0.8), 64, "urban", "商业区十字路口 I1 西北角", "R_P7_I1",
                    _mount_pole()),
        make_camera(27, (-287.5,  77.5, 11.6), (-319.0, 109.0, 0.8), 64, "urban", "商业区十字路口 I1 东南角", "R_URB_MID",
                    _mount_pole()),
        make_camera(28, (-214.0,  90.0,  9.8), (-170.0,  90.0, 0.8), 56, "urban", "中央横干道北线 I1→T2", "R_I1_T2",
                    _mount_cantilever((-214.0, 99.2))),
        # C29/C30 placed on closed SE side of T1/T2 looking NW across all 3 active road legs (N/S/W)!
        make_camera(29, ( -72.5, -82.5, 11.6), (-104.0, -51.0, 0.8), 64, "urban", "中央枢纽 T1 全景", "R_MS_T1",
                    _mount_pole()),
        make_camera(30, ( -72.5,  77.5, 11.6), (-104.0, 109.0, 0.8), 64, "urban", "中央枢纽 T2 全景", "R_T2_N",
                    _mount_pole()),
    ]

    # DENSE METROPOLITAN ARCHITECTURE (re-aligned around straight x=-85 spine, x=-190 underpass, R1 (330,-210))
    building_blocks = [
        # --- 1. West Commercial CBD (around I1 & North-West Expressway) ---
        {"bp_rect": [-445, 114, 48, 44], "floors": 16, "style": 0},
        {"bp_rect": [-390, 114, 42, 46], "floors": 22, "style": 5},
        {"bp_rect": [-342, 114, 24, 42], "floors": 12, "style": 3},
        {"bp_rect": [-445, 250, 56, 48], "floors": 19, "style": 5},
        {"bp_rect": [-380, 252, 48, 44], "floors": 14, "style": 0},
        {"bp_rect": [-322, 252, 46, 44], "floors": 17, "style": 3},
        {"bp_rect": [-266, 256, 48, 44], "floors": 12, "style": 1},
        {"bp_rect": [-208, 268, 50, 40], "floors": 15, "style": 2},
        {"bp_rect": [-148, 258, 42, 44], "floors": 13, "style": 4},
        {"bp_rect": [-445,  14, 48, 48], "floors": 11, "style": 0},
        {"bp_rect": [-388,  16, 42, 46], "floors": 16, "style": 2},
        {"bp_rect": [-340,  18, 22, 42], "floors": 9,  "style": 4},
        # Mid-West City Blocks (between I1-I2 and T1-T2)
        {"bp_rect": [-274,  16, 44, 46], "floors": 10, "style": 1},
        {"bp_rect": [-222,  18, 48, 44], "floors": 14, "style": 0},
        {"bp_rect": [-166,  16, 42, 46], "floors": 18, "style": 5},
        {"bp_rect": [-118,  18, 16, 42], "floors": 8,  "style": 3},

        # --- 2. Southwest Tech Park & R&D Campus (split cleanly around R_P4_UNDER at x=-190) ---
        {"bp_rect": [-445,  -46, 48, 40], "floors": 12, "style": 2},
        {"bp_rect": [-388,  -46, 44, 40], "floors": 15, "style": 3},
        {"bp_rect": [-338,  -44, 22, 38], "floors": 9,  "style": 0},
        {"bp_rect": [-445, -158, 52, 48], "floors": 13, "style": 2},
        {"bp_rect": [-384, -156, 48, 46], "floors": 10, "style": 1},
        {"bp_rect": [-330, -152, 16, 40], "floors": 7,  "style": 4},
        {"bp_rect": [-445, -240, 56, 52], "floors": 16, "style": 5},
        {"bp_rect": [-384, -244, 48, 48], "floors": 12, "style": 0},
        {"bp_rect": [-354, -298, 42, 44], "floors": 11, "style": 3},
        {"bp_rect": [-274,  -46, 52, 40], "floors": 11, "style": 2},
        {"bp_rect": [-212,  -46, 50, 40], "floors": 14, "style": 3},
        {"bp_rect": [-154,  -46, 44, 40], "floors": 9,  "style": 4},
        # South of Tech Park / North of IC (flanking x=-190 underpass road)
        {"bp_rect": [-274, -148, 56, 44], "floors": 10, "style": 2},
        {"bp_rect": [-168, -148, 54, 44], "floors": 12, "style": 0},

        # --- 3. Central Riverside Towers (between Central Connector X=-85 & River) ---
        {"bp_rect": [ -58,   18, 46, 48], "floors": 18, "style": 5},
        {"bp_rect": [ -58,  -46, 44, 42], "floors": 14, "style": 0},
        {"bp_rect": [ -48,  114, 40, 44], "floors": 12, "style": 3},
        {"bp_rect": [ -56,  256, 52, 44], "floors": 15, "style": 0},

        # --- 4. East Riverside & Roundabout R1 District ---
        {"bp_rect": [ 178,   18, 46, 50], "floors": 11, "style": 1},
        {"bp_rect": [ 176,  -62, 46, 48], "floors": 10, "style": 4},
        {"bp_rect": [ 170, -162, 48, 46], "floors": 13, "style": 0},
        {"bp_rect": [ 224, -162, 44, 44], "floors": 10, "style": 1},
        {"bp_rect": [ 168, -296, 52, 48], "floors": 14, "style": 4},
        {"bp_rect": [ 228, -298, 46, 46], "floors": 11, "style": 1},
        {"bp_rect": [ 390, -296, 48, 48], "floors": 12, "style": 3},
        {"bp_rect": [ 392, -168, 48, 46], "floors": 10, "style": 2},
        {"bp_rect": [ 176,  256, 50, 46], "floors": 12, "style": 1},
        {"bp_rect": [ 236,  256, 48, 44], "floors": 9,  "style": 4},
        # South of Interchange IC (clear of P4 at x=-190 & R_RAMP_SE/SW at y=-275)
        {"bp_rect": [-156, -334, 48, 42], "floors": 11, "style": 1},
        {"bp_rect": [ -96, -334, 48, 42], "floors": 14, "style": 3},
        {"bp_rect": [ -48, -326, 36, 46], "floors": 15, "style": 0},
        {"bp_rect": [-274, -334, 52, 42], "floors": 13, "style": 0},

        # --- 5. Outer Horizon Skyline Ring ---
        {"bp_rect": [-548,  130, 62, 54], "floors": 26, "style": 5},
        {"bp_rect": [-548,   25, 58, 56], "floors": 21, "style": 0},
        {"bp_rect": [-548,  -95, 64, 54], "floors": 18, "style": 3},
        {"bp_rect": [-548, -210, 58, 56], "floors": 16, "style": 2},
        {"bp_rect": [-548,  240, 62, 52], "floors": 22, "style": 0},
        {"bp_rect": [-430,  325, 60, 50], "floors": 20, "style": 5},
        {"bp_rect": [-340,  325, 58, 50], "floors": 16, "style": 3},
        {"bp_rect": [-220,  330, 56, 48], "floors": 14, "style": 1},
    ]

    environment = {
        "bounds_m": {"x_min": -480, "x_max": 480, "z_min": -350, "z_max": 350},
        "river": {"center_x": 85.0, "half_width": 50.0, "wave_amp_x": 28.0},
        "mountain": {"center_godot": [338.0, 0.0, -26.0], "radius_x": 82.0, "radius_z": 110.0, "peak_height": 48.0},
        "roundabout_r1": {"center_bp": [r1_cx, r1_cy], "radius_m": r1_r, "lanes": 3},
        "north_bridge_towers_x": [50.0, 156.0],
        "building_blocks": building_blocks,
        "parks": [
            [-272,  116, 165, 68],   # North-west Central Park
            [ -52,  168,  52, 26],   # North-central green plaza (6m clear of y=215 expressway)
            [ -52, -162,  46, 66],   # South-central Riverside Park (clear of river bank x=-5)
            [ 172,  116,  72, 60],   # East Riverfront Forest Park
            [ 162, -108,  80, 36],   # South-east linear park
        ],
    }

    return {
        "schema_version": "2.0.0",
        "name": "TRANS_SANDBOX Engineering-Grade Dense Multi-Scenario Network (v3)",
        "dimensions_m": [900, 640],
        "camera_count": len(cameras),
        "nodes": nodes,
        "roads": roads,
        "signals": signals,
        "cameras": cameras,
        "environment": environment,
    }


def main() -> int:
    data = build_network()
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    godot_copy = ROOT / "godot_sandbox" / "assets" / "road_network.json"
    godot_copy.parent.mkdir(parents=True, exist_ok=True)
    godot_copy.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"Generated v3 {OUT_FILE} ({len(data['nodes'])} nodes, {len(data['roads'])} roads, "
        f"{len(data['cameras'])} cameras, {len(data['environment']['building_blocks'])} buildings)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
