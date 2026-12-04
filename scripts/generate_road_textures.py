"""Generate high-resolution GB 5768 Chinese road markings, weathered asphalt PBR maps,
and civil-engineering road hardware textures for TRANS_SANDBOX.

Outputs:
  - godot_sandbox/assets/textures/pbr/asphalt_road_{albedo,normal,roughness}.jpg (1024x1024 seamless)
  - godot_sandbox/assets/textures/procedural/road_*.png & sign_speed_*.png & sign_street_cn.png
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
PROC_DIR = ROOT / "godot_sandbox" / "assets" / "textures" / "procedural"
PBR_DIR = ROOT / "godot_sandbox" / "assets" / "textures" / "pbr"


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _seamless_noise(size: int, scale: int, seed: int) -> np.ndarray:
    """Periodic bilinear value noise in [0, 1] that tiles seamlessly."""
    rng = np.random.default_rng(seed)
    grid = rng.random((scale, scale), dtype=np.float32)
    coords = np.linspace(0, scale, size, endpoint=False, dtype=np.float32)
    ix = np.floor(coords).astype(np.int32)
    fx = coords - ix
    # Smoothstep
    fx = fx * fx * (3.0 - 2.0 * fx)
    ix1 = (ix + 1) % scale
    x0 = grid[ix[:, None], ix[None, :]]
    x1 = grid[ix[:, None], ix1[None, :]]
    x2 = grid[ix1[:, None], ix[None, :]]
    x3 = grid[ix1[:, None], ix1[None, :]]
    top = x0 * (1.0 - fx[None, :]) + x1 * fx[None, :]
    bot = x2 * (1.0 - fx[None, :]) + x3 * fx[None, :]
    return top * (1.0 - fx[:, None]) + bot * fx[:, None]


def generate_weathered_asphalt_pbr() -> None:
    """1024x1024 tileable road asphalt with aggregate micro-grain, subtle twin tire tracks,
    tar seam cracks, and matching Sobel normal & roughness maps."""
    n = 1024
    rng = np.random.default_rng(4207)

    # Multi-octave seamless aggregate + surface mottling
    macro = _seamless_noise(n, 8, 101)
    mid = _seamless_noise(n, 32, 102)
    fine = _seamless_noise(n, 128, 103)
    grit = rng.normal(0.5, 0.16, (n, n)).astype(np.float32)
    grit = np.clip(grit, 0.0, 1.0)

    # Twin longitudinal tire-wear tracks (U = across lane, V = along road)
    u = np.linspace(0.0, 1.0, n, endpoint=False, dtype=np.float32)[None, :]
    # 2 realistic wheel paths per tile width
    wheel_wear = (
        np.exp(-((u - 0.28) / 0.10) ** 2)
        + np.exp(-((u - 0.72) / 0.10) ** 2)
    )
    wheel_wear = np.clip(wheel_wear, 0.0, 1.0)

    # Base dark basalt asphalt heightfield
    height = 0.22 * macro + 0.24 * mid + 0.26 * fine + 0.28 * grit

    # Subtle weathered tar crack repair lines (periodic along Y)
    crack_mask = np.zeros((n, n), dtype=np.float32)
    ys = np.arange(n, dtype=np.float32)
    for cx_base, amp, freq, phase in [(0.16, 22.0, 3.0, 0.4), (0.52, 16.0, 5.0, 1.9), (0.84, 19.0, 4.0, 2.7)]:
        xs = (cx_base * n + amp * np.sin(2.0 * math.pi * freq * ys / n + phase)).astype(np.int32) % n
        for dy in range(-1, 2):
            crack_mask[ys.astype(np.int32), (xs + dy) % n] = 1.0

    # Albedo: weathered mid-dark grey basalt + slight darker polished tire wear + fine bright mineral flecks
    base_luma = 0.25 + 0.13 * height - 0.055 * wheel_wear - 0.12 * crack_mask
    # Tiny bright quartz aggregate sparkles
    sparkles = (rng.random((n, n)) > 0.965).astype(np.float32) * 0.11
    luma = np.clip(base_luma + sparkles, 0.06, 0.58)

    r = np.clip(luma * 0.98 + 0.008 * macro, 0.0, 1.0)
    g = np.clip(luma * 1.00 + 0.004 * mid, 0.0, 1.0)
    b = np.clip(luma * 1.04, 0.0, 1.0)
    albedo = np.stack([r, g, b], axis=-1)
    Image.fromarray((albedo * 255).astype(np.uint8), mode="RGB").save(
        PBR_DIR / "asphalt_road_albedo.jpg", quality=93
    )

    # Roughness: tire tracks & tar cracks slightly smoother (polished by rubber), shoulders rougher
    rough = np.clip(0.84 - 0.16 * wheel_wear - 0.30 * crack_mask + 0.14 * (grit - 0.5), 0.30, 0.96)
    Image.fromarray((rough * 255).astype(np.uint8), mode="L").save(
        PBR_DIR / "asphalt_road_roughness.jpg", quality=92
    )

    # Normal map from micro-aggregate heightfield + slight groove depression along cracks
    h_n = height - 0.22 * crack_mask
    gx = (np.roll(h_n, -1, axis=1) - np.roll(h_n, 1, axis=1)) * 3.2
    gy = (np.roll(h_n, -1, axis=0) - np.roll(h_n, 1, axis=0)) * 3.2
    gz = np.ones_like(gx)
    inv_len = 1.0 / np.sqrt(gx * gx + gy * gy + gz * gz)
    nx = (-gx * inv_len) * 0.5 + 0.5
    ny = (-gy * inv_len) * 0.5 + 0.5
    nz = (gz * inv_len) * 0.5 + 0.5
    normal = np.stack([nx, ny, nz], axis=-1)
    Image.fromarray((normal * 255).astype(np.uint8), mode="RGB").save(
        PBR_DIR / "asphalt_road_normal.jpg", quality=92
    )


def _add_paint_wear(img: Image.Image, seed: int, strength: float = 0.14) -> Image.Image:
    """Subtle realistic asphalt micro-abrasion on painted road markings."""
    arr = np.array(img, dtype=np.float32)
    rng = np.random.default_rng(seed)
    noise = rng.random(arr.shape[:2], dtype=np.float32)
    wear = (noise < strength).astype(np.float32)
    arr[:, :, 3] *= 1.0 - 0.38 * wear
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGBA")


def generate_road_markings() -> None:
    # 1. Pedestrian Crossing Advance Warning Diamond (GB 5768 白色菱形预告标线)
    img = Image.new("RGBA", (256, 512), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    outer = [(128, 18), (228, 256), (128, 494), (28, 256)]
    inner = [(128, 72), (188, 256), (128, 440), (68, 256)]
    d.polygon(outer, fill=(244, 246, 248, 238))
    d.polygon(inner, fill=(0, 0, 0, 0))
    _add_paint_wear(img, 301).save(PROC_DIR / "road_diamond.png")

    # 2. White Painted Bicycle Icon + Arrow for Green Bike Lanes
    img = Image.new("RGBA", (256, 512), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    col = (244, 248, 246, 235)
    # Forward chevron arrow at top
    d.polygon([(128, 36), (184, 118), (146, 118), (146, 178), (110, 178), (110, 118), (72, 118)], fill=col)
    # Bicycle rear & front wheels
    d.ellipse((78, 356, 178, 456), outline=col, width=14)
    d.ellipse((78, 212, 178, 312), outline=col, width=14)
    # Frame, handlebars & rider silhouette (top-down/road icon style)
    d.line([(128, 262), (128, 406)], fill=col, width=14)
    d.line([(84, 268), (172, 268)], fill=col, width=12)
    d.ellipse((106, 306, 150, 350), fill=col)
    _add_paint_wear(img, 302, 0.08).save(PROC_DIR / "road_bike_icon.png")

    # 3. Pavement Speed Limit Numerals ("80" & "60", elongated Chinese road style)
    for num, color, fname in [
        ("80", (245, 247, 250, 238), "road_speed_80.png"),
        ("60", (245, 247, 250, 238), "road_speed_60.png"),
    ]:
        tmp = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        td = ImageDraw.Draw(tmp)
        fnt = _load_font(168, bold=True)
        bbox = td.textbbox((0, 0), num, font=fnt)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        td.text(((256 - tw) // 2 - bbox[0], (256 - th) // 2 - bbox[1]), num, font=fnt, fill=color)
        # Elongate 2x vertically for realistic perspective road lettering!
        stretched = tmp.resize((256, 512), Image.Resampling.LANCZOS)
        _add_paint_wear(stretched, 305 + int(num)).save(PROC_DIR / fname)

    # 4. Yellow Cross-Hatched No-Stopping Intersection Grid (黄色网格禁停线)
    img = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ycol = (246, 192, 28, 235)
    d.rectangle((10, 10, 502, 502), outline=ycol, width=16)
    for k in range(-512, 1024, 64):
        d.line([(k, 14), (k + 498, 498)], fill=ycol, width=10)
        d.line([(k, 498), (k + 498, 14)], fill=ycol, width=10)
    # Clean outside border
    mask = Image.new("L", (512, 512), 0)
    ImageDraw.Draw(mask).rectangle((10, 10, 502, 502), fill=255)
    out = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    _add_paint_wear(out, 309, 0.16).save(PROC_DIR / "road_box_grid.png")


def generate_road_hardware_textures() -> None:
    # 5. Cast-Iron Circular Utility Manhole Cover (窨井盖)
    img = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # Outer concrete/asphalt collar shadow
    d.ellipse((14, 14, 498, 498), fill=(34, 36, 40, 225))
    # Outer cast-iron frame ring
    d.ellipse((30, 30, 482, 482), fill=(76, 79, 84, 255), outline=(44, 46, 50, 255), width=8)
    # Inner textured lid
    d.ellipse((62, 62, 450, 450), fill=(92, 95, 100, 255), outline=(52, 54, 58, 255), width=6)
    # Concentric cast ridges + radial grip ribs
    for r in (105, 148, 178):
        d.ellipse((256 - r, 256 - r, 256 + r, 256 + r), outline=(66, 68, 74, 255), width=5)
    for a_deg in range(0, 360, 20):
        a = math.radians(a_deg)
        d.line(
            [(256 + int(70 * math.cos(a)), 256 + int(70 * math.sin(a))),
             (256 + int(186 * math.cos(a)), 256 + int(186 * math.sin(a)))],
            fill=(62, 64, 70, 255),
            width=4,
        )
    # Center badge + lift slots
    d.ellipse((202, 202, 310, 310), fill=(84, 86, 92, 255), outline=(56, 58, 62, 255), width=5)
    d.rectangle((86, 248, 114, 264), fill=(26, 28, 30, 255))
    d.rectangle((398, 248, 426, 264), fill=(26, 28, 30, 255))
    fnt = _load_font(44, bold=True)
    d.text((212, 232), "市政", font=fnt, fill=(52, 54, 60, 255))
    img.save(PROC_DIR / "road_manhole.png")

    # 6. Curbside Cast-Iron Storm Drainage Grate (雨水箅子)
    img = Image.new("RGBA", (512, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # Concrete frame
    d.rectangle((8, 8, 504, 248), fill=(116, 118, 120, 245), outline=(58, 60, 62, 255), width=6)
    # Dark interior drain pit
    d.rectangle((32, 32, 480, 224), fill=(20, 22, 25, 255))
    # Heavy cast-iron grate bars
    for x in range(44, 476, 30):
        d.rectangle((x, 32, x + 14, 224), fill=(86, 89, 94, 255))
    d.rectangle((32, 116, 480, 140), fill=(78, 80, 86, 255))
    d.rectangle((32, 32, 480, 224), outline=(74, 77, 82, 255), width=10)
    img.save(PROC_DIR / "road_drain_grate.png")

    # 7. Yellow Tactile Blind Paving Strip (黄色盲道条形砖)
    img = Image.new("RGB", (256, 256), (222, 178, 36))
    d = ImageDraw.Draw(img)
    # Tile mortar seams
    d.line([(0, 0), (255, 0)], fill=(154, 122, 24), width=5)
    d.line([(0, 128), (255, 128)], fill=(154, 122, 24), width=4)
    d.line([(0, 0), (0, 255)], fill=(154, 122, 24), width=5)
    # 5 longitudinal tactile raised guide ribs with top highlight & bottom shadow
    for rx in range(22, 248, 48):
        d.rectangle((rx, 10, rx + 22, 118), fill=(246, 206, 58), outline=(172, 134, 22), width=3)
        d.rectangle((rx, 138, rx + 22, 246), fill=(246, 206, 58), outline=(172, 134, 22), width=3)
    img.save(PROC_DIR / "road_tactile_yellow.png")

    # 8. Segmented Granite Curbstone Texture (花岗岩路缘石)
    img = Image.new("RGB", (512, 256), (174, 176, 178))
    d = ImageDraw.Draw(img)
    rng = np.random.default_rng(707)
    arr = np.array(img, dtype=np.float32)
    arr += rng.normal(0.0, 9.0, arr.shape).astype(np.float32)
    # Subtle vertical darkening near bottom gutter
    grad = np.linspace(1.06, 0.78, 256, dtype=np.float32)[:, None, None]
    arr = np.clip(arr * grad, 0, 255)
    img = Image.fromarray(arr.astype(np.uint8), mode="RGB")
    d = ImageDraw.Draw(img)
    # Vertical granite block joints + top bevel highlight
    for x in (0, 128, 256, 384):
        d.rectangle((x, 0, x + 5, 255), fill=(96, 98, 102))
    d.rectangle((0, 0, 511, 14), fill=(208, 210, 214))
    img.save(PROC_DIR / "road_curb_granite.png")

    # 9. Safety Yellow-Black Curbstone Blocks (路口/环岛警示黄黑路缘石)
    img = Image.new("RGB", (512, 256), (236, 184, 24))
    d = ImageDraw.Draw(img)
    d.rectangle((256, 0, 512, 256), fill=(36, 38, 42))
    for x in (0, 254):
        d.rectangle((x, 0, x + 4, 256), fill=(22, 24, 26))
    img.save(PROC_DIR / "road_curb_hazard.png")

    # 10. Bridge Steel Comb-Plate Expansion Joint (桥梁伸缩缝)
    img = Image.new("RGB", (512, 128), (132, 136, 142))
    d = ImageDraw.Draw(img)
    # Concrete transition borders
    d.rectangle((0, 0, 512, 22), fill=(156, 158, 160))
    d.rectangle((0, 106, 512, 128), fill=(156, 158, 160))
    # Twin steel plates + dark neoprene expansion gap
    d.rectangle((0, 24, 512, 52), fill=(98, 104, 112))
    d.rectangle((0, 52, 512, 76), fill=(26, 28, 32))
    d.rectangle((0, 76, 512, 104), fill=(98, 104, 112))
    for x in range(6, 512, 20):
        d.rectangle((x, 48, x + 8, 66), fill=(122, 128, 136))
        d.rectangle((x + 10, 62, x + 18, 80), fill=(122, 128, 136))
    img.save(PROC_DIR / "road_expansion_joint.png")

    # 11. Roadside Circular Speed Limit Signs ("80" & "60")
    for speed, fname in [("80", "sign_speed_80.png"), ("60", "sign_speed_60.png")]:
        img = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((12, 12, 500, 500), fill=(216, 28, 28, 255))
        d.ellipse((68, 68, 444, 444), fill=(248, 250, 252, 255))
        fnt = _load_font(225, bold=True)
        bbox = d.textbbox((0, 0), speed, font=fnt)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        d.text(((512 - tw) // 2 - bbox[0], (512 - th) // 2 - bbox[1] - 8), speed, font=fnt, fill=(24, 26, 30, 255))
        img.save(PROC_DIR / fname)

    # 12. Authentic Chinese Urban Blue-White Street Name Plate
    img = Image.new("RGB", (512, 256), (242, 245, 248))
    d = ImageDraw.Draw(img)
    d.rectangle((10, 10, 502, 246), fill=(18, 78, 172), outline=(245, 248, 252), width=10)
    d.rectangle((18, 168, 494, 238), fill=(244, 247, 250))
    f_cn = _load_font(86, bold=True)
    f_en = _load_font(40, bold=True)
    d.text((84, 42), "中央科技大道", font=f_cn, fill=(250, 252, 255))
    d.text((68, 182), "W  ZHONGYANG AVE  E", font=f_en, fill=(18, 72, 160))
    img.save(PROC_DIR / "sign_street_cn.png")


def main() -> None:
    PROC_DIR.mkdir(parents=True, exist_ok=True)
    PBR_DIR.mkdir(parents=True, exist_ok=True)
    generate_weathered_asphalt_pbr()
    generate_road_markings()
    generate_road_hardware_textures()
    print("Generated all high-res GB 5768 road markings, hardware & weathered asphalt PBR textures!")


if __name__ == "__main__":
    main()
