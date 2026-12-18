#!/usr/bin/env python3
"""
Render a publication-grade, mathematically exact 2D architectural road-network & 30-camera
blueprint directly from data/road_network.json (2x supersampled -> 2800x2000 PNG).

Output: docs/assets/road_network_blueprint.png
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
NET_FILE = ROOT / "data" / "road_network.json"
OUT_FILE = ROOT / "docs" / "assets" / "road_network_blueprint.png"

FONT_BOLD_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
]
FONT_REG_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
]


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    cands = FONT_BOLD_CANDIDATES if bold else FONT_REG_CANDIDATES
    for fp in cands:
        if Path(fp).exists():
            return ImageFont.truetype(fp, size=size)
    return ImageFont.load_default()


def river_span(y_bp: float) -> tuple[float, float, float, float]:
    cx = 85.0 + 28.0 * math.sin(y_bp / 150.0) + 10.0 * math.cos(y_bp / 75.0)
    hw = 50.0 + 5.0 * math.sin(y_bp / 90.0)
    return cx, hw, cx - hw, cx + hw


def road_half_width(r: dict) -> float:
    tl = int(r["lanes_per_dir"]) * (2 if r["bidirectional"] else 1)
    return (tl * float(r["lane_width"]) + (4.4 if r.get("emergency_lane") else 1.4)) * 0.5


def draw_dashed_polyline(draw: ImageDraw.ImageDraw, pts: list[tuple[float, float]], color, width: int, dash: float, gap: float) -> None:
    if len(pts) < 2:
        return
    period = dash + gap
    acc = 0.0
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        seg = math.hypot(x1 - x0, y1 - y0)
        if seg < 1e-4:
            continue
        dx, dy = (x1 - x0) / seg, (y1 - y0) / seg
        pos = 0.0
        while pos < seg:
            phase = (acc + pos) % period
            if phase < dash:
                step = min(seg - pos, dash - phase)
                draw.line(
                    [(x0 + dx * pos, y0 + dy * pos), (x0 + dx * (pos + step), y0 + dy * (pos + step))],
                    fill=color,
                    width=width,
                )
                pos += step
            else:
                pos += min(seg - pos, period - phase)
        acc += seg


def ribbon_polygon(pts_px: list[tuple[float, float]], half_w_px: float) -> list[tuple[float, float]]:
    left: list[tuple[float, float]] = []
    right: list[tuple[float, float]] = []
    n = len(pts_px)
    for i in range(n):
        tx = ty = 0.0
        if i > 0:
            dx, dy = pts_px[i][0] - pts_px[i - 1][0], pts_px[i][1] - pts_px[i - 1][1]
            l = math.hypot(dx, dy) or 1.0
            tx += dx / l; ty += dy / l
        if i < n - 1:
            dx, dy = pts_px[i + 1][0] - pts_px[i][0], pts_px[i + 1][1] - pts_px[i][1]
            l = math.hypot(dx, dy) or 1.0
            tx += dx / l; ty += dy / l
        l = math.hypot(tx, ty) or 1.0
        nx, ny = -ty / l, tx / l
        left.append((pts_px[i][0] + nx * half_w_px, pts_px[i][1] + ny * half_w_px))
        right.append((pts_px[i][0] - nx * half_w_px, pts_px[i][1] - ny * half_w_px))
    return left + list(reversed(right))


def draw_rounded_tag(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    text: str,
    font: ImageFont.FreeTypeFont,
    bg,
    border,
    fg,
    pad_x: int = 12,
    pad_y: int = 6,
    radius: int = 8,
    line_width: int = 2,
    anchor: str = "mm",
) -> tuple[float, float, float, float]:
    lines = text.split("\n")
    widths = []
    heights = []
    for ln in lines:
        bb = draw.textbbox((0, 0), ln, font=font)
        widths.append(bb[2] - bb[0])
        heights.append(bb[3] - bb[1])
    gap = int(font.size * 0.28)
    tw = max(widths)
    th = sum(heights) + gap * (len(lines) - 1)
    bw = tw + pad_x * 2
    bh = th + pad_y * 2
    if anchor == "mm":
        x0, y0 = cx - bw / 2, cy - bh / 2
    elif anchor == "lm":
        x0, y0 = cx, cy - bh / 2
    elif anchor == "rm":
        x0, y0 = cx - bw, cy - bh / 2
    elif anchor == "mt":
        x0, y0 = cx - bw / 2, cy
    elif anchor == "mb":
        x0, y0 = cx - bw / 2, cy - bh
    else:
        x0, y0 = cx - bw / 2, cy - bh / 2
    x1, y1 = x0 + bw, y0 + bh
    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=bg, outline=border, width=line_width)
    yc = y0 + pad_y
    for ln, lh in zip(lines, heights):
        bb = draw.textbbox((0, 0), ln, font=font)
        lw = bb[2] - bb[0]
        draw.text((x0 + (bw - lw) / 2 - bb[0], yc - bb[1]), ln, font=font, fill=fg)
        yc += lh + gap
    return (x0, y0, x1, y1)


def render(out_path: Path = OUT_FILE) -> None:
    net = json.loads(NET_FILE.read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in net["nodes"]}
    roads = net["roads"]
    cameras = net["cameras"]
    env = net["environment"]

    # 2x supersampled canvas for crisp anti-aliased vector lines
    S = 2
    W, H = 2800 * S, 1920 * S
    # Map frame inside canvas (world x in [-495, 495], y_bp in [-360, 355])
    mx0, my0, mx1, my1 = 280 * S, 240 * S, 2520 * S, 1680 * S
    wx0, wx1 = -500.0, 500.0
    wy0, wy1 = -360.0, 355.0
    scale_x = (mx1 - mx0) / (wx1 - wx0)
    scale_y = (my1 - my0) / (wy1 - wy0)
    sc = min(scale_x, scale_y)
    # Center the map viewport inside [mx0..mx1, my0..my1]
    vw = (wx1 - wx0) * sc
    vh = (wy1 - wy0) * sc
    ox = mx0 + (mx1 - mx0 - vw) / 2.0
    oy = my0 + (my1 - my0 - vh) / 2.0
    mx0, my0, mx1, my1 = ox, oy, ox + vw, oy + vh

    def to_px(x_bp: float, y_bp: float) -> tuple[float, float]:
        return (mx0 + (x_bp - wx0) * sc, my1 - (y_bp - wy0) * sc)

    def g_to_px(pos: list[float]) -> tuple[float, float]:
        return to_px(float(pos[0]), -float(pos[2]))

    img = Image.new("RGBA", (W, H), (8, 13, 24, 255))
    draw = ImageDraw.Draw(img, "RGBA")

    # Map panel background
    draw.rectangle([mx0, my0, mx1, my1], fill=(12, 20, 36, 255), outline=(48, 72, 110, 255), width=3 * S)

    # Coordinate grid (every 50m minor, 100m major)
    for gx in range(-450, 451, 50):
        px, _ = to_px(gx, 0)
        major = (gx % 100 == 0)
        draw.line([(px, my0), (px, my1)], fill=(26, 40, 66, 255) if major else (17, 27, 46, 255), width=(2 if major else 1) * S)
    for gy in range(-350, 351, 50):
        _, py = to_px(0, gy)
        major = (gy % 100 == 0)
        draw.line([(mx0, py), (mx1, py)], fill=(26, 40, 66, 255) if major else (17, 27, 46, 255), width=(2 if major else 1) * S)

    # Clip map layers to viewport using an overlay
    m_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    md = ImageDraw.Draw(m_layer, "RGBA")

    # 1. Meandering River + Embankments
    r_left, r_right, b_left, b_right = [], [], [], []
    for i in range(141):
        yb = wy0 + (wy1 - wy0) * (i / 140.0)
        _, _, xl, xr = river_span(yb)
        r_left.append(to_px(xl, yb))
        r_right.append(to_px(xr, yb))
        b_left.append(to_px(xl - 7.0, yb))
        b_right.append(to_px(xr + 7.0, yb))
    md.polygon(b_left + list(reversed(b_right)), fill=(28, 48, 72, 160))
    md.polygon(r_left + list(reversed(r_right)), fill=(16, 68, 114, 235), outline=(56, 148, 214, 180), width=2 * S)
    # Subtle river flow centerlines
    r_mid = [to_px(river_span(wy0 + (wy1 - wy0) * (i / 80.0))[0], wy0 + (wy1 - wy0) * (i / 80.0)) for i in range(81)]
    draw_dashed_polyline(md, r_mid, (90, 180, 240, 75), 2 * S, 18 * S, 24 * S)

    # 2. East Mountain topographic contours
    mcx_bp, mcy_bp = 338.0, 26.0
    mrx, mry = 96.0, 116.0
    for k, alpha in [(1.0, 85), (0.80, 105), (0.60, 125), (0.40, 145), (0.22, 170)]:
        p0 = to_px(mcx_bp - mrx * k, mcy_bp + mry * k)
        p1 = to_px(mcx_bp + mrx * k, mcy_bp - mry * k)
        md.ellipse([p0[0], p0[1], p1[0], p1[1]], fill=(24, 58, 42, alpha), outline=(66, 142, 98, 120), width=2 * S)

    # 3. Parks
    for pk in env.get("parks", []):
        rx, ry, rw, rh = pk
        p0 = to_px(rx, ry + rh)
        p1 = to_px(rx + rw, ry)
        md.rounded_rectangle([p0[0], p0[1], p1[0], p1[1]], radius=6 * S, fill=(22, 68, 48, 195), outline=(58, 148, 96, 170), width=2 * S)
        # Subtle cross paths
        md.line([(p0[0], (p0[1] + p1[1]) / 2), (p1[0], (p0[1] + p1[1]) / 2)], fill=(90, 126, 104, 90), width=3 * S)
        md.line([((p0[0] + p1[0]) / 2, p0[1]), ((p0[0] + p1[0]) / 2, p1[1])], fill=(90, 126, 104, 90), width=3 * S)

    # 4. Building blocks (inside map bounds)
    for b in env.get("building_blocks", []):
        rx, ry, rw, rh = b["bp_rect"]
        bx, by = rx + rw * 0.5, ry + rh * 0.5
        bw, bh = rw * 0.86, rh * 0.86
        p0 = to_px(bx - bw / 2, by + bh / 2)
        p1 = to_px(bx + bw / 2, by - bh / 2)
        floors = int(b["floors"])
        shade = min(72, 34 + floors)
        md.rectangle([p0[0], p0[1], p1[0], p1[1]], fill=(shade - 8, shade + 2, shade + 24, 210), outline=(92, 122, 168, 175), width=2 * S)

    # 5. Gas stations & Parking lot subtle footprints
    for gx, gz, gw, gd, lbl in [(-116, 174, 24, 12, "加油站"), (-184, -242, 24, 12, "服务区"), (-154, 174, 42, 28, "停车场")]:
        p0 = to_px(gx - gw / 2, -gz + gd / 2)
        p1 = to_px(gx + gw / 2, -gz - gd / 2)
        md.rectangle([p0[0], p0[1], p1[0], p1[1]], fill=(44, 52, 68, 185), outline=(128, 146, 176, 170), width=2 * S)

    # 6. Roads — draw ground roads first, then tunnel dashed, then bridges & overpasses on top!
    r1_info = env.get("roundabout_r1", {"center_bp": [330.0, -210.0], "radius_m": 40.0})
    r1_cx, r1_cy = float(r1_info["center_bp"][0]), float(r1_info["center_bp"][1])
    # Roundabout R1 asphalt apron
    ap0 = to_px(r1_cx - 47.0, r1_cy + 47.0)
    ap1 = to_px(r1_cx + 47.0, r1_cy - 47.0)
    md.ellipse([ap0[0], ap0[1], ap1[0], ap1[1]], fill=(42, 52, 68, 255), outline=(96, 118, 148, 220), width=2 * S)

    def draw_road(r: dict) -> None:
        pts_px = [g_to_px(p) for p in r["points"]]
        hw = road_half_width(r) * sc
        rtype = r["type"]
        if rtype == "tunnel":
            poly = ribbon_polygon(pts_px, hw + 2.0 * S)
            md.polygon(poly, fill=(58, 42, 22, 200))
            draw_dashed_polyline(md, pts_px, (245, 168, 42, 220), int(hw * 0.22), 18 * S, 12 * S)
            # Outer dashed tunnel bore walls
            left_pts = ribbon_polygon(pts_px, hw)[: len(pts_px)]
            right_pts = list(reversed(ribbon_polygon(pts_px, hw)[len(pts_px) :]))
            draw_dashed_polyline(md, left_pts, (251, 146, 60, 235), 3 * S, 14 * S, 10 * S)
            draw_dashed_polyline(md, right_pts, (251, 146, 60, 235), 3 * S, 14 * S, 10 * S)
            return

        # Drop shadow for elevated overpass/bridge
        if rtype in ("bridge", "overpass"):
            sh_pts = [(x + 5 * S, y + 6 * S) for (x, y) in pts_px]
            md.polygon(ribbon_polygon(sh_pts, hw + 2.5 * S), fill=(0, 0, 0, 130))

        # Casing / shoulder outline
        if rtype == "expressway":
            border_c = (110, 152, 198, 255)
            fill_c = (40, 52, 70, 255)
        elif rtype == "bridge":
            border_c = (92, 212, 245, 255)
            fill_c = (48, 66, 92, 255)
        elif rtype == "overpass":
            border_c = (94, 234, 182, 255)
            fill_c = (46, 68, 78, 255)
        elif rtype == "ramp":
            border_c = (134, 198, 174, 245)
            fill_c = (42, 56, 68, 255)
        elif rtype == "roundabout":
            border_c = (110, 196, 172, 255)
            fill_c = (44, 58, 76, 255)
        else:  # urban
            border_c = (128, 142, 172, 245)
            fill_c = (48, 56, 72, 255)

        md.polygon(ribbon_polygon(pts_px, hw + 1.8 * S), fill=border_c)
        md.polygon(ribbon_polygon(pts_px, hw), fill=fill_c)

        # Lane markings
        lanes = int(r["lanes_per_dir"])
        lw_px = float(r["lane_width"]) * sc
        if r["bidirectional"]:
            # Center double yellow line
            lp = ribbon_polygon(pts_px, 0.45 * S)
            md.line(lp[: len(pts_px)], fill=(238, 186, 48, 235), width=max(1, int(1.0 * S)))
            md.line(list(reversed(lp[len(pts_px) :])), fill=(238, 186, 48, 235), width=max(1, int(1.0 * S)))
            for li in range(1, lanes):
                rp = ribbon_polygon(pts_px, li * lw_px)
                draw_dashed_polyline(md, rp[: len(pts_px)], (215, 226, 242, 130), max(1, int(1.1 * S)), 10 * S, 10 * S)
                draw_dashed_polyline(md, list(reversed(rp[len(pts_px) :])), (215, 226, 242, 130), max(1, int(1.1 * S)), 10 * S, 10 * S)
        else:
            for li in range(1, lanes):
                off = (li - lanes / 2.0) * lw_px
                rp = ribbon_polygon(pts_px, abs(off))
                seg_pts = rp[: len(pts_px)] if off >= 0 else list(reversed(rp[len(pts_px) :]))
                draw_dashed_polyline(md, seg_pts, (215, 226, 242, 150), max(1, int(1.1 * S)), 10 * S, 10 * S)

    ground_types = ("urban", "ramp", "roundabout", "expressway")
    for r in roads:
        if r["type"] in ground_types:
            draw_road(r)

    # Junction clean pads (ground level)
    for nid, n in nodes.items():
        if n["kind"] == "signal":
            p0 = to_px(n["position"][0] - 11.5, -n["position"][2] + 11.5)
            p1 = to_px(n["position"][0] + 11.5, -n["position"][2] - 11.5)
            md.rounded_rectangle([p0[0], p0[1], p1[0], p1[1]], radius=4 * S, fill=(52, 62, 80, 255), outline=(146, 162, 194, 210), width=2 * S)
        elif n["kind"] == "merge":
            cx, cy = n["position"][0], -n["position"][2]
            if nid in ("N_CONN", "S_CONN", "IC_S_GND"):
                hw_x = 12.0 if nid == "N_CONN" else (11.0 if nid == "S_CONN" else 10.0)
                hw_y = 13.5 if nid == "N_CONN" else (12.0 if nid == "S_CONN" else 8.0)
                p0 = to_px(cx - hw_x, cy + hw_y)
                p1 = to_px(cx + hw_x, cy - hw_y)
                md.rounded_rectangle([p0[0], p0[1], p1[0], p1[1]], radius=4 * S, fill=(44, 56, 74, 255))
            else:
                rad = 12.5 if nid in ("N_W", "N_E") else 10.0
                p0 = to_px(cx - rad, cy + rad)
                p1 = to_px(cx + rad, cy - rad)
                md.ellipse([p0[0], p0[1], p1[0], p1[1]], fill=(44, 56, 74, 255))

    # Roundabout R1 central green island + fountain (on top of ring)
    ic0 = to_px(r1_cx - 33.9, r1_cy + 33.9)
    ic1 = to_px(r1_cx + 33.9, r1_cy - 33.9)
    md.ellipse([ic0[0], ic0[1], ic1[0], ic1[1]], fill=(28, 78, 52, 255), outline=(234, 186, 52, 235), width=3 * S)
    f0 = to_px(r1_cx - 8.5, r1_cy + 8.5)
    f1 = to_px(r1_cx + 8.5, r1_cy - 8.5)
    md.ellipse([f0[0], f0[1], f1[0], f1[1]], fill=(24, 118, 178, 255), outline=(146, 214, 250, 230), width=2 * S)
    # CCW flow arrows on R1 ring
    for ang_deg in (45, 135, 225, 315):
        a = math.radians(ang_deg)
        ax = r1_cx + 40.0 * math.cos(a)
        ay = r1_cy + 40.0 * math.sin(a)
        tx, ty = -math.sin(a), math.cos(a)  # CCW tangent in bp (x right, y up)
        p_tail = to_px(ax - tx * 5.0, ay - ty * 5.0)
        p_tip = to_px(ax + tx * 5.0, ay + ty * 5.0)
        md.line([p_tail, p_tip], fill=(110, 240, 198, 240), width=3 * S)
        # Arrowhead
        lx, ly = -ty, tx
        p_l = to_px(ax + tx * 1.2 + lx * 3.0, ay + ty * 1.2 + ly * 3.0)
        p_r = to_px(ax + tx * 1.2 - lx * 3.0, ay + ty * 1.2 - ly * 3.0)
        md.polygon([p_tip, p_l, p_r], fill=(110, 240, 198, 240))

    # Tunnels, then bridges & overpasses on top (shows IC_C crossing OVER R_P4_UNDER!)
    for r in roads:
        if r["type"] == "tunnel":
            draw_road(r)
    for r in roads:
        if r["type"] in ("bridge", "overpass"):
            draw_road(r)

    # Tunnel portal bars
    for zp_bp in (120.0, -68.0):
        p0 = to_px(319.5, zp_bp + 2.2)
        p1 = to_px(340.5, zp_bp - 2.2)
        md.rectangle([p0[0], p0[1], p1[0], p1[1]], fill=(245, 158, 11, 255), outline=(255, 236, 179, 255), width=2 * S)

    # North bridge twin cable-stayed towers
    for tx in env.get("north_bridge_towers_x", [50.0, 156.0]):
        p_top = to_px(float(tx), 230.0)
        p_bot = to_px(float(tx), 200.0)
        md.line([p_top, p_bot], fill=(186, 238, 255, 255), width=5 * S)
        for p in (p_top, p_bot):
            md.ellipse([p[0] - 6 * S, p[1] - 6 * S, p[0] + 6 * S, p[1] + 6 * S], fill=(224, 248, 255, 255), outline=(14, 165, 233, 255), width=2 * S)

    # Pedestrian Skybridge on R_T2_N at (-85, 162)
    sb0 = to_px(-96.0, 164.5)
    sb1 = to_px(-74.0, 159.5)
    md.rectangle([sb0[0], sb0[1], sb1[0], sb1[1]], fill=(125, 211, 252, 235), outline=(224, 242, 254, 255), width=2 * S)

    # 7. Exact 30 Camera FOV Cones (drawn on separate alpha-composited layer so roads shine through!)
    cone_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cd = ImageDraw.Draw(cone_layer, "RGBA")
    zone_colors = {
        "north": (34, 211, 238),
        "tunnel": (251, 146, 60),
        "south": (52, 211, 153),
        "urban": (192, 132, 252),
    }
    for cam in cameras:
        cx, cy = float(cam["blueprint_xy"][0]), float(cam["blueprint_xy"][1])
        yaw = math.radians(float(cam["yaw_bp_deg"]))
        vfov = math.radians(float(cam["hfov_deg"]) * 0.62)
        true_hfov = 2.0 * math.atan(math.tan(vfov / 2.0) * (16.0 / 9.0))
        rng = min(float(cam.get("range_m", 100.0)), 68.0)
        col = zone_colors.get(cam["zone"], (56, 189, 248))
        pts_cone = [to_px(cx, cy)]
        steps = 18
        for k in range(steps + 1):
            a = yaw - true_hfov / 2.0 + true_hfov * (k / steps)
            pts_cone.append(to_px(cx + rng * math.cos(a), cy + rng * math.sin(a)))
        single = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(single, "RGBA")
        sd.polygon(pts_cone, fill=(*col, 42), outline=(*col, 155), width=2 * S)
        lx, ly = float(cam["look_at"][0]), -float(cam["look_at"][2])
        sd.line([to_px(cx, cy), to_px(lx, ly)], fill=(*col, 175), width=2 * S)
        cone_layer = Image.alpha_composite(cone_layer, single)
    m_layer = Image.alpha_composite(m_layer, cone_layer)

    # Composite clipped map viewport preserving per-pixel alpha!
    clipped = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    box = (int(mx0), int(my0), int(mx1), int(my1))
    clipped.paste(m_layer.crop(box), box)
    img = Image.alpha_composite(img, clipped)
    draw = ImageDraw.Draw(img, "RGBA")

    # Re-stroke viewport border
    draw.rectangle([mx0, my0, mx1, my1], outline=(72, 108, 158, 255), width=3 * S)

    # 8. Signal indicators, Portals, Node IDs, Camera markers & labels
    f_title = load_font(44 * S, bold=True)
    f_sub = load_font(22 * S, bold=False)
    f_axis = load_font(19 * S, bold=False)
    f_axis_lbl = load_font(22 * S, bold=True)
    f_tag = load_font(17 * S, bold=True)
    f_cam = load_font(16 * S, bold=True)
    f_node = load_font(15 * S, bold=True)
    f_legend = load_font(19 * S, bold=False)
    f_note = load_font(17 * S, bold=False)

    # Signal rings
    for nid in ("I1", "I2", "T1", "T2"):
        px, py = g_to_px(nodes[nid]["position"])
        r_sig = 9 * S
        draw.ellipse([px - r_sig, py - r_sig, px + r_sig, py + r_sig], fill=(245, 158, 11, 255), outline=(255, 250, 230, 255), width=3 * S)

    # Key node small tags (carefully offset to avoid overlaps)
    node_offsets = {
        "N_W": (0, -24, "mb"),
        "N_CONN": (24, -22, "lm"),
        "BR_W": (0, -22, "mb"),
        "BR_E": (0, -22, "mb"),
        "N_E": (0, 26, "mb"),
        "TUN_N": (22, 0, "lm"),
        "TUN_S": (22, 0, "lm"),
        "R1_N": (20, 16, "lm"),
        "R1_W": (-18, 18, "rm"),
        "R1_S": (0, -18, "mb"),
        "R1_E": (18, 18, "lm"),
        "S_TOLL": (0, 22, "mt"),
        "S_BR_E": (0, 22, "mt"),
        "S_BR_W": (0, 22, "mt"),
        "S_CONN": (22, -20, "lm"),
        "IC_C": (0, -22, "mb"),
        "IC_W": (-18, 0, "rm"),
        "IC_S_GND": (18, 18, "lm"),
        "M_S": (0, 18, "mt"),
        "I1": (-16, -16, "rm"),
        "I2": (-16, 16, "rm"),
        "T1": (18, 0, "lm"),
        "T2": (18, 0, "lm"),
    }
    for nid, (ox_m, oy_m, anc) in node_offsets.items():
        if nid not in nodes:
            continue
        nx, ny = nodes[nid]["position"][0], -nodes[nid]["position"][2]
        px, py = to_px(nx, ny)
        tx, ty = to_px(nx + ox_m, ny + oy_m)
        if nodes[nid]["kind"] in ("merge", "overpass"):
            draw.ellipse([px - 5 * S, py - 5 * S, px + 5 * S, py + 5 * S], fill=(226, 232, 240, 240), outline=(15, 23, 42, 255), width=2 * S)
        elif nodes[nid]["kind"] == "waypoint":
            draw.rectangle([px - 4 * S, py - 4 * S, px + 4 * S, py + 4 * S], fill=(148, 163, 184, 240), outline=(15, 23, 42, 255), width=2 * S)
        draw.text((tx, ty), nid, font=f_node, fill=(203, 213, 225, 235), anchor=anc)

    # 7 Portals
    portal_offsets = {
        "P1": (0, 28, "mb"),
        "P2": (0, 22, "mb"),
        "P3": (0, 28, "mb"),
        "P4": (0, -22, "mt"),
        "P5": (0, -26, "mt"),
        "P6": (0, 26, "mb"),
        "P7": (0, 26, "mb"),
    }
    for pid, (ox_m, oy_m, anc) in portal_offsets.items():
        n = nodes[pid]
        nx, ny = n["position"][0], -n["position"][2]
        px, py = to_px(nx, ny)
        rp = 11 * S
        draw.ellipse([px - rp, py - rp, px + rp, py + rp], fill=(244, 63, 94, 255), outline=(255, 241, 242, 255), width=3 * S)
        lx, ly = to_px(nx + ox_m, ny + oy_m)
        draw_rounded_tag(draw, lx, ly, f"{pid} {n['name']}", f_tag, (66, 16, 32, 235), (244, 63, 94, 255), (255, 228, 230, 255), pad_x=10 * S, pad_y=4 * S, radius=6 * S, anchor=anc)

    # 30 Camera pins & compact non-overlapping callout badges
    cam_label_offsets_m = {
        "C01": (0, -28), "C02": (0, 28), "C03": (0, -28), "C04": (0, 28),
        "C05": (0, 28),  "C06": (0, 30), "C07": (0, 30),  "C08": (0, 28),
        "C09": (0, 38),  "C10": (-28, 8),"C11": (-28, 0), "C12": (-28, 0),
        "C13": (-28, 0), "C14": (-28, 0),"C15": (24, 14), "C16": (-26, -14),
        "C17": (0, -28), "C18": (0, -28),"C19": (0, -28), "C20": (0, -28),
        "C21": (0, 28),  "C22": (-28, -10),
        "C23": (-26, 8), "C24": (0, -24),"C25": (28, 0),  "C26": (-22, 18),
        "C27": (24, -18),"C28": (0, 24), "C29": (26, -16),"C30": (26, -16),
    }
    for cam in cameras:
        cx, cy = float(cam["blueprint_xy"][0]), float(cam["blueprint_xy"][1])
        px, py = to_px(cx, cy)
        col = zone_colors.get(cam["zone"], (56, 189, 248))
        rc = 7.5 * S
        draw.ellipse([px - rc, py - rc, px + rc, py + rc], fill=(10, 18, 32, 255), outline=(*col, 255), width=3 * S)
        draw.ellipse([px - 3 * S, py - 3 * S, px + 3 * S, py + 3 * S], fill=(*col, 255))
        dx_m, dy_m = cam_label_offsets_m.get(cam["code"], (0, 24))
        bx, by = to_px(cx + dx_m, cy + dy_m)
        draw.line([(px, py), (bx, by)], fill=(*col, 170), width=1 * S)
        draw_rounded_tag(draw, bx, by, cam["code"], f_cam, (10, 18, 34, 238), (*col, 245), (236, 248, 255, 255), pad_x=7 * S, pad_y=3 * S, radius=5 * S, line_width=2 * S)

    # 9. Key architectural callout annotations
    callouts = [
        ((-192, 290), "北快速直通主线 (y=215)\n双向6车道+应急 · 80 km/h · 消除30.6m剪刀口", (34, 211, 238)),
        ((103, 286),  "跨河双塔斜拉桥 (166m · 对称居中)\n桥心 x=103.0 ≈ 河心 x=103.1 · 桥塔 x=50/156", (92, 212, 245)),
        ((388, 176),  "R=78m 切向分流弯道\n50 km/h + 17m 隧道直道引道", (34, 211, 238)),
        ((426, 26),   "东山体双洞隧道\n188m · x=330 · 60 km/h\n南口102m直道接环岛", (251, 146, 60)),
        ((398, -288), "东南环岛 R1 (正圆 R=40m)\n圆心(330,-210) · 3车道逆时针", (52, 211, 153)),
        ((48, -286),  "南跨河大桥 (128m · 精确居中)\n桥心 x=48.0 = 河心 x=48.0 · 70 km/h", (52, 211, 153)),
        ((-190, -162),"西南2层互通立交 IC (上跨 y=5.6m)\n净空4.68m · P4沿x=-190直穿下层至M_S", (94, 234, 182)),
        ((95, 10),    "南北景观河道", (96, 182, 240)),
        ((-22, 162),  "人行天桥", (125, 211, 252)),
        ((-200, 148), "中央北公园", (74, 186, 118)),
        ((-188, 10),  "西城正交干道网 (I1/I2/T1/T2)\n215m×160m 标准街区 · 50 km/h", (192, 132, 252)),
    ]
    for (ax, ay), txt, col in callouts:
        px, py = to_px(ax, ay)
        draw_rounded_tag(draw, px, py, txt, f_note, (9, 16, 30, 224), (*col, 210), (226, 240, 255, 255), pad_x=10 * S, pad_y=5 * S, radius=7 * S, line_width=2 * S)

    # 10. Axis ticks & labels
    for gx in range(-400, 401, 100):
        px, _ = to_px(gx, 0)
        draw.line([(px, my1), (px, my1 + 10 * S)], fill=(120, 148, 190, 255), width=2 * S)
        draw.text((px, my1 + 16 * S), str(gx), font=f_axis, fill=(148, 172, 208, 255), anchor="mt")
    for gy in range(-300, 301, 100):
        _, py = to_px(0, gy)
        draw.line([(mx0 - 10 * S, py), (mx0, py)], fill=(120, 148, 190, 255), width=2 * S)
        draw.text((mx0 - 16 * S, py), str(gy), font=f_axis, fill=(148, 172, 208, 255), anchor="rm")
    draw.text(((mx0 + mx1) / 2, my1 + 52 * S), "东西向世界坐标 X (单位: 米 m)", font=f_axis_lbl, fill=(186, 206, 236, 255), anchor="mt")

    # Rotated Y axis label
    y_lbl_img = Image.new("RGBA", (620 * S, 60 * S), (0, 0, 0, 0))
    ImageDraw.Draw(y_lbl_img).text((310 * S, 30 * S), "南北向世界坐标 Y / -Z (单位: 米 m)", font=f_axis_lbl, fill=(186, 206, 236, 255), anchor="mm")
    y_lbl_rot = y_lbl_img.rotate(90, expand=True)
    img.paste(y_lbl_rot, (int(mx0 - 135 * S), int((my0 + my1) / 2 - y_lbl_rot.height / 2)), y_lbl_rot)

    # 11. Scale bar (0 / 100 / 200m) inside bottom-left of map
    sb_x, sb_y = to_px(-470, -328)
    for k, seg_col in enumerate([(226, 238, 255, 255), (56, 189, 248, 255)]):
        draw.rectangle([sb_x + k * 100 * sc, sb_y, sb_x + (k + 1) * 100 * sc, sb_y + 10 * S], fill=seg_col, outline=(226, 238, 255, 255), width=2 * S)
    for m_val in (0, 100, 200):
        tx = sb_x + m_val * sc
        draw.line([(tx, sb_y - 6 * S), (tx, sb_y + 14 * S)], fill=(226, 238, 255, 255), width=2 * S)
        draw.text((tx, sb_y - 12 * S), f"{m_val}m", font=f_cam, fill=(226, 238, 255, 255), anchor="mb")

    # 12. North arrow inside top-right of map
    na_x, na_y = to_px(460, 295)
    draw.polygon([(na_x, na_y - 44 * S), (na_x - 14 * S, na_y + 12 * S), (na_x, na_y), (na_x + 14 * S, na_y + 12 * S)], fill=(56, 189, 248, 255), outline=(224, 242, 254, 255), width=2 * S)
    draw.text((na_x, na_y - 54 * S), "N (北)", font=f_axis_lbl, fill=(224, 242, 254, 255), anchor="mb")

    # 13. Title & Subtitle
    draw.text((W / 2, 76 * S), "TRANS_SANDBOX 交通仿真沙盘 · 优化后道路平面规划与 30 路监控布设总图 (v3)", font=f_title, fill=(241, 245, 249, 255), anchor="mm")
    draw.text(
        (W / 2, 134 * S),
        "900m × 640m  |  30 节点 · 36 条道路 · 最大纵坡 5.94% · 环岛圆度误差 < 1mm · 跨河桥居中误差 ≤ 0.1m  |  30 路无俯仰截断 CV 优化点位",
        font=f_sub,
        fill=(148, 178, 214, 255),
        anchor="mm",
    )

    # 14. Legend box at bottom
    lx0, ly0, lx1, ly1 = 420 * S, 1768 * S, 2380 * S, 1880 * S
    draw.rounded_rectangle([lx0, ly0, lx1, ly1], radius=12 * S, fill=(13, 22, 40, 245), outline=(48, 72, 110, 255), width=2 * S)
    leg_items = [
        ((34, 211, 238), "北快速路 & 跨河大桥 (C01~C09 · 9路)"),
        ((251, 146, 60), "东山双洞隧道 & 引道 (C10~C14 · 5路)"),
        ((52, 211, 153), "东南环岛 & 南主线立交 (C15~C22 · 8路)"),
        ((192, 132, 252),"西城干道 & 中央枢纽 (C23~C30 · 8路)"),
        ((244, 63, 94),  "边界出入口 Portal (P1~P7)"),
        ((245, 158, 11), "4相位信号灯交叉口 (I1/I2/T1/T2)"),
    ]
    cols = 3
    cw = (lx1 - lx0 - 80 * S) / cols
    for idx, (col, text) in enumerate(leg_items):
        r_i, c_i = divmod(idx, cols)
        ix = lx0 + 50 * S + c_i * cw
        iy = ly0 + (34 + r_i * 44) * S
        draw.rounded_rectangle([ix, iy - 10 * S, ix + 34 * S, iy + 10 * S], radius=4 * S, fill=(*col, 195), outline=(*col, 255), width=2 * S)
        draw.text((ix + 48 * S, iy), text, font=f_legend, fill=(214, 228, 246, 255), anchor="lm")

    # Downsample 2x -> 2800x1920 with LANCZOS for crisp anti-aliasing
    final = img.convert("RGB").resize((W // S, H // S), Image.Resampling.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    final.save(out_path, format="PNG", optimize=True)
    print(f"Rendered blueprint {out_path} ({final.size[0]}x{final.size[1]})")


if __name__ == "__main__":
    render()
