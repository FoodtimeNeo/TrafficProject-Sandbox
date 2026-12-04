#!/usr/bin/env python3
"""
TRANS_SANDBOX High-Realism Asset Pipeline (v2)
----------------------------------------------
1. Downloads CC0 photorealistic PBR textures & 360 HDRI skyboxes from Poly Haven API.
2. Downloads CC0 photoscanned GLTF 3D props (concrete road barrier, cardboard box, fir tree).
3. Generates 1024x1024 crisp architectural facades (6 distinct styles + night emission + storefront base),
   realistic clustered leaf foliage textures (RGBA alpha-cutout), painted road directional arrows,
   LED highway VMS gantry boards, bus LED route displays, Chinese road signs, and realistic VFX sprites.
"""

from __future__ import annotations

import concurrent.futures
import json
import math
import os
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "godot_sandbox" / "assets"
TEX_DIR = ASSETS_DIR / "textures"
HDRI_DIR = ASSETS_DIR / "hdri"
MODELS_DIR = ASSETS_DIR / "models"

USER_AGENT = "TransSandboxAssetPipeline/2.0 (+https://github.com/local/trans_sandbox)"

POLYHAVEN_TEXTURES = {
    "asphalt": "asphalt_04",
    "concrete": "concrete_wall_008",
    "pavement": "concrete_pavement",
    "grass_rock": "aerial_grass_rock",
    "brick": "brick_wall_001",
}

POLYHAVEN_HDRIS = {
    "sky_day": "kloofendal_48d_partly_cloudy_puresky",
    "sky_dusk": "kloppenheim_06_puresky",
}

POLYHAVEN_MODELS = [
    "concrete_road_barrier",
    "cardboard_box_01",
    "fire_hydrant",
    "metal_trash_can",
    "modular_street_seating",
]

INNERSCENE_VEHICLES = {
    "sedan_ev_white": "electric-performance-sedan-four-doors-generic-white-v2-812a4012",
    "sedan_ev_grey":  "electric-performance-sedan-four-doors-generic-grey-v2-bb3adb5c",
    "sedan_classic":  "white-four-door-sedan-1f271353",
    "taxi":           "generic-city-taxi-with-taxi-roof-sign-394afe2b",
    "police_sedan":   "police-sedan-with-generic-livery-8770d8f3",
    "suv_sage":       "sage-five-door-crossover-suv-1db314ad",
    "suv_charcoal":   "charcoal-five-door-crossover-suv-a1996830",
    "mpv_van":        "passenger-van-with-side-windows-474dd4a2",
    "pickup":         "crew-cab-pickup-with-open-bed-4f02e0cc",
    "box_truck":      "7-5-t-class-box-truck-with-roll-up-door-12baea66",
    "city_bus":       "12-m-low-floor-city-bus-8e3c7229",
    "tanker_truck":   "gully-emptier-vacuum-tanker-generic-a450e4e4",
}

INNERSCENE_TREES = {
    "oak_tree":    "oak-street-tree-detailed-leaves-a273fef9",
    "birch_tree":  "mature-silver-birch-tree-8e297753",
    "scots_pine":  "mature-scots-pine-tree-280307e1",
    "cherry_tree": "young-cherry-street-tree-3-m-with-tree-guard-be2f5d81",
}

INNERSCENE_STREET_PROPS = {
    "bus_shelter":    "bus-shelter-with-advertising-panel-685583b1",
    "bike_rack":      "wave-bike-rack-5-bays-4bd30529",
    "city_bike":      "city-bike-28-in-step-through-with-rack-a1e6997d",
    "street_bench":   "street-bench-41df3c71",
    "planter_box":    "planter-box-48ff0d58",
    "gas_station":    "gas-station-canopy-46f436a9",
}


def http_get_json(url: str) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def download_file(url: str, dest: Path) -> bool:
    if dest.exists() and dest.stat().st_size > 512:
        return True
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = resp.read()
        dest.write_bytes(data)
        print(f"  [ok]   {dest.relative_to(ROOT)} ({len(data) // 1024} KB)")
        return True
    except Exception as exc:
        print(f"  [warn] failed to download {url}: {exc}")
        return False


def fetch_polyhaven_textures() -> None:
    print("[1/4] Fetching Poly Haven CC0 PBR textures...")
    for local_name, ph_id in POLYHAVEN_TEXTURES.items():
        try:
            meta = http_get_json(f"https://api.polyhaven.com/files/{ph_id}")
        except Exception as exc:
            print(f"  [warn] API fetch failed for {ph_id}: {exc}")
            continue
        for map_key, out_suffix in [("Diffuse", "albedo"), ("nor_gl", "normal"), ("Rough", "roughness")]:
            map_node = meta.get(map_key, {})
            chosen = map_node.get("1k") or map_node.get("2k")
            if not chosen:
                continue
            fmt = chosen.get("jpg") or chosen.get("png")
            if not fmt or "url" not in fmt:
                continue
            ext = ".jpg" if "jpg" in chosen else ".png"
            dest = TEX_DIR / "pbr" / f"{local_name}_{out_suffix}{ext}"
            download_file(fmt["url"], dest)


def fetch_polyhaven_hdris() -> None:
    print("[2/4] Fetching Poly Haven CC0 360 HDRI skies...")
    for local_name, ph_id in POLYHAVEN_HDRIS.items():
        try:
            meta = http_get_json(f"https://api.polyhaven.com/files/{ph_id}")
        except Exception as exc:
            print(f"  [warn] HDRI API failed for {ph_id}: {exc}")
            continue
        hdri_node = meta.get("hdri", {})
        chosen = hdri_node.get("1k") or hdri_node.get("2k")
        if not chosen:
            continue
        fmt = chosen.get("hdr") or chosen.get("exr")
        if not fmt or "url" not in fmt:
            continue
        ext = ".hdr" if "hdr" in chosen else ".exr"
        dest = HDRI_DIR / f"{local_name}{ext}"
        download_file(fmt["url"], dest)


def fetch_polyhaven_models() -> None:
    print("[3/4] Fetching Poly Haven CC0 photoscanned GLTF 3D props...")
    for ph_id in POLYHAVEN_MODELS:
        try:
            meta = http_get_json(f"https://api.polyhaven.com/files/{ph_id}")
            gltf_1k = meta.get("gltf", {}).get("1k", {}).get("gltf", {})
            if not gltf_1k or "url" not in gltf_1k:
                continue
            model_dir = MODELS_DIR / ph_id
            model_dir.mkdir(parents=True, exist_ok=True)
            download_file(gltf_1k["url"], model_dir / f"{ph_id}_1k.gltf")
            for rel_inc, inc_info in gltf_1k.get("include", {}).items():
                if "url" in inc_info:
                    download_file(inc_info["url"], model_dir / rel_inc)
        except Exception as exc:
            print(f"  [warn] Model fetch failed for {ph_id}: {exc}")


def _get_cn_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in [
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
    ]:
        if os.path.exists(candidate):
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def _generate_highres_facades(proc_dir: Path) -> None:
    """Generate 6 realistic 1024x1024 architectural facades with spandrels, mullions, blinds & night lighting."""
    styles = [
        # (name, spandrel_rgb, mullion_rgb, glass_base, lit_prob, cols, rows, style_type)
        (0, (38, 48, 62),   (22, 28, 36),   (42, 74, 108), 0.45, 10, 12, "curtain_blue"),
        (1, (168, 160, 148),(78, 74, 68),   (36, 48, 60),  0.34, 8,  10, "residential_warm"),
        (2, (58, 68, 80),   (32, 38, 46),   (48, 82, 98),  0.52, 12, 10, "tech_ribbon"),
        (3, (132, 138, 144),(45, 50, 58),   (56, 78, 96),  0.40, 10, 12, "silver_office"),
        (4, (148, 118, 96), (62, 50, 44),   (38, 46, 56),  0.36, 8,  10, "terracotta_apt"),
        (5, (32, 38, 46),   (18, 22, 28),   (28, 56, 74),  0.48, 14, 14, "dark_tower"),
    ]
    W = 1024
    for idx, spandrel, mullion, glass_base, lit_prob, cols, rows, stype in styles:
        albedo = Image.new("RGB", (W, W), spandrel)
        emiss = Image.new("RGB", (W, W), (0, 0, 0))
        da = ImageDraw.Draw(albedo)
        de = ImageDraw.Draw(emiss)
        rng = np.random.default_rng(500 + idx * 31)

        cw = W // cols
        ch = W // rows

        # Horizontal structural floor slabs + subtle weathering gradient
        for r_i in range(rows):
            y_slab = r_i * ch
            slab_h = max(10, int(ch * (0.28 if "ribbon" in stype else 0.22)))
            s_shade = tuple(int(np.clip(c + int(rng.integers(-6, 7)), 0, 255)) for c in spandrel)
            da.rectangle([0, y_slab, W, y_slab + slab_h], fill=s_shade)
            # Subtle shadow line under floor slab
            da.line([(0, y_slab + slab_h), (W, y_slab + slab_h)], fill=mullion, width=3)

            for c_i in range(cols):
                x0 = c_i * cw + (3 if "curtain" in stype or "dark" in stype else 8)
                x1 = (c_i + 1) * cw - (3 if "curtain" in stype or "dark" in stype else 8)
                y0 = y_slab + slab_h + 2
                y1 = (r_i + 1) * ch - 4

                # Glass sky-reflection tint variation + interior blind shading
                sky_var = int(rng.integers(-14, 18))
                gcol = tuple(int(np.clip(v + sky_var, 0, 255)) for v in glass_base)
                da.rectangle([x0, y0, x1, y1], fill=gcol, outline=mullion, width=3)

                # Interior Venetian blinds (top portion lighter/darker)
                if rng.random() < 0.55:
                    blind_h = int((y1 - y0) * rng.uniform(0.2, 0.55))
                    bcol = tuple(int(np.clip(v + 26, 0, 255)) for v in gcol)
                    da.rectangle([x0 + 3, y0 + 3, x1 - 3, y0 + blind_h], fill=bcol)

                # Vertical sub-mullion inside wide windows
                if (x1 - x0) > 64:
                    xm = (x0 + x1) // 2
                    da.line([(xm, y0), (xm, y1)], fill=mullion, width=2)

                # Residential balcony rail line
                if "residential" in stype or "terracotta" in stype:
                    by = y1 - int((y1 - y0) * 0.28)
                    da.rectangle([x0 - 2, by, x1 + 2, y1 + 2], fill=spandrel, outline=mullion, width=2)

                # Realistic varied night office/apartment lighting
                if rng.random() < lit_prob:
                    palette = [
                        (255, 224, 162), # Warm tungsten office
                        (242, 246, 255), # Cool daylight LED office
                        (255, 200, 128), # Cozy apartment amber
                        (180, 198, 215), # Dim monitor glow
                    ]
                    ecol = palette[int(rng.integers(0, len(palette)))]
                    # Dimmer ceiling strip + room interior
                    de.rectangle([x0 + 4, y0 + 4, x1 - 4, y1 - 4], fill=tuple(int(c * 0.72) for c in ecol))
                    de.rectangle([x0 + 6, y0 + 6, x1 - 6, y0 + max(10, (y1 - y0) // 3)], fill=ecol)

        albedo.save(proc_dir / f"facade_{idx}_albedo.png")
        emiss.save(proc_dir / f"facade_{idx}_emission.png")


def _generate_foliage_and_road_assets(proc_dir: Path) -> None:
    """Generate natural clustered leaf card textures, painted road arrows, VMS signs & bus displays."""
    # 1. Realistic Organic Leaf Cluster Card (512x512 RGBA alpha-cutout)
    S = 512
    leaf_img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    dl = ImageDraw.Draw(leaf_img)
    rng = np.random.default_rng(777)
    # Draw subtle dark woody twigs inside canopy
    for _t in range(18):
        ang = rng.uniform(0, math.tau)
        r_end = rng.uniform(90, 210)
        dl.line([(256, 256), (256 + math.cos(ang) * r_end, 256 + math.sin(ang) * r_end)],
                fill=(64, 48, 34, 220), width=int(rng.integers(3, 7)))
    # Scatter 260 overlapping natural oval leaves in varied deep-to-sunlit olive/emerald greens
    for _i in range(260):
        ang = rng.uniform(0, math.tau)
        rad = math.sqrt(rng.uniform(0.0, 1.0)) * 215.0
        cx = 256 + math.cos(ang) * rad
        cy = 256 + math.sin(ang) * rad
        rx = rng.uniform(16, 36)
        ry = rng.uniform(10, 22)
        rot = rng.uniform(0, math.tau)
        # Depth shading: darker inner leaves, brighter sunlit outer/upper leaves
        sun_bias = (256 - cy) / 256.0 * 18.0 + (rad / 215.0) * 14.0
        g = int(np.clip(rng.uniform(76, 128) + sun_bias, 45, 168))
        r = int(np.clip(g * rng.uniform(0.50, 0.72), 28, 130))
        b = int(np.clip(g * rng.uniform(0.32, 0.48), 20, 95))
        pts = []
        for k in range(8):
            a = k * math.tau / 8.0
            px = math.cos(a) * rx
            py = math.sin(a) * ry
            qx = cx + px * math.cos(rot) - py * math.sin(rot)
            qy = cy + px * math.sin(rot) + py * math.cos(rot)
            pts.append((qx, qy))
        dl.polygon(pts, fill=(r, g, b, 255), outline=(max(0, r - 18), max(0, g - 22), max(0, b - 12), 255))
    leaf_img.save(proc_dir / "foliage_cluster.png")

    # 1b. Conifer Pine Needle Bough Cluster (512x512 RGBA) & Ornamental Gold/Sakura Accent Foliage
    pine_img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    dp_i = ImageDraw.Draw(pine_img)
    rng_p = np.random.default_rng(888)
    for _i in range(320):
        ang = rng_p.uniform(0, math.tau)
        rad = math.sqrt(rng_p.uniform(0.0, 1.0)) * 215.0
        cx = 256 + math.cos(ang) * rad
        cy = 256 + math.sin(ang) * rad
        l_len = rng_p.uniform(22, 48)
        g = int(np.clip(rng_p.uniform(54, 96) + (256 - cy) * 0.06, 32, 128))
        r = int(g * rng_p.uniform(0.38, 0.56))
        b = int(g * rng_p.uniform(0.35, 0.52))
        dp_i.line(
            [(cx, cy), (cx + math.cos(ang) * l_len, cy + math.sin(ang) * l_len)],
            fill=(r, g, b, 255),
            width=int(rng_p.integers(5, 11)),
        )
    pine_img.save(proc_dir / "pine_cluster.png")

    gold_img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    dg_i = ImageDraw.Draw(gold_img)
    rng_g = np.random.default_rng(999)
    for _i in range(250):
        ang = rng_g.uniform(0, math.tau)
        rad = math.sqrt(rng_g.uniform(0.0, 1.0)) * 212.0
        cx = 256 + math.cos(ang) * rad
        cy = 256 + math.sin(ang) * rad
        rx = rng_g.uniform(15, 32)
        ry = rng_g.uniform(10, 20)
        r = int(rng_g.uniform(168, 224))
        g = int(rng_g.uniform(118, 174))
        b = int(rng_g.uniform(32, 68))
        dg_i.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=(r, g, b, 255))
    gold_img.save(proc_dir / "foliage_gold.png")

    # 2. Road Painted Directional Arrows (Straight, Straight+Left, Straight+Right) 256x512 RGBA
    for name, mode in [("arrow_straight.png", "S"), ("arrow_left.png", "SL"), ("arrow_right.png", "SR")]:
        arr = Image.new("RGBA", (256, 512), (0, 0, 0, 0))
        da = ImageDraw.Draw(arr)
        col = (238, 240, 242, 235)
        # Main vertical shaft
        da.rectangle([108, 130, 148, 470], fill=col)
        # Main top arrowhead
        da.polygon([(128, 30), (62, 150), (194, 150)], fill=col)
        if mode == "SL":
            da.rectangle([48, 255, 128, 292], fill=col)
            da.polygon([(12, 273), (70, 222), (70, 324)], fill=col)
        elif mode == "SR":
            da.rectangle([128, 255, 208, 292], fill=col)
            da.polygon([(244, 273), (186, 222), (186, 324)], fill=col)
        arr.save(proc_dir / name)

    # 3. Glowing LED Variable Message Sign (VMS) Gantry Board (1024x256)
    vms = Image.new("RGB", (1024, 256), (10, 14, 18))
    dv = ImageDraw.Draw(vms)
    dv.rectangle([8, 8, 1016, 248], outline=(48, 56, 68), width=8)
    dv.text((512, 86), "前方跨河大桥 · 严禁超速与违停", fill=(255, 186, 28), font=_get_cn_font(54), anchor="mm")
    dv.text((512, 178), "全线 30 路 AI 监控已开启   限速 80 km/h", fill=(62, 245, 132), font=_get_cn_font(40), anchor="mm")
    vms.save(proc_dir / "vms_highway.png")

    # 4. Tunnel Emergency Green Escape Sign (256x128)
    esc = Image.new("RGB", (256, 128), (12, 138, 62))
    de = ImageDraw.Draw(esc)
    de.rectangle([6, 6, 250, 122], outline=(240, 255, 245), width=4)
    de.text((128, 64), "安全出口 →", fill=(255, 255, 255), font=_get_cn_font(38), anchor="mm")
    esc.save(proc_dir / "tunnel_exit_sign.png")

    # 5. Bus Front LED Destination Display (512x96)
    bus_led = Image.new("RGB", (512, 96), (12, 12, 14))
    db = ImageDraw.Draw(bus_led)
    db.text((256, 48), "802路  科技园 ⇄ 商业中心", fill=(255, 176, 32), font=_get_cn_font(38), anchor="mm")
    bus_led.save(proc_dir / "bus_led.png")

    # 6. Ground-floor Urban Retail Storefront Texture (1024x256)
    shop = Image.new("RGB", (1024, 256), (48, 52, 58))
    ds = ImageDraw.Draw(shop)
    shop_names = [
        ("星悦咖啡 COFFEE", (34, 88, 62), (240, 245, 238)),
        ("便利蜂 24H MART", (218, 124, 18), (255, 255, 255)),
        ("中国银行 BANK", (162, 22, 32), (255, 248, 240)),
        ("智行汽车展厅 AUTO", (24, 54, 108), (228, 240, 255)),
    ]
    for i, (sname, scol, tcol) in enumerate(shop_names):
        x0 = i * 256
        # Awning / signboard
        ds.rectangle([x0 + 8, 14, x0 + 248, 86], fill=scol, outline=(24, 26, 30), width=3)
        ds.text((x0 + 128, 50), sname, fill=tcol, font=_get_cn_font(26), anchor="mm")
        # Warm glass shopfront window
        ds.rectangle([x0 + 14, 96, x0 + 242, 244], fill=(168, 152, 124), outline=(32, 36, 42), width=4)
        ds.line([(x0 + 128, 96), (x0 + 128, 244)], fill=(38, 42, 48), width=4)
    shop.save(proc_dir / "storefront_albedo.png")


def generate_procedural_textures() -> None:
    print("[4/4] Generating high-detail procedural textures (1024px facades, foliage, arrows, VFX)...")
    proc_dir = TEX_DIR / "procedural"
    proc_dir.mkdir(parents=True, exist_ok=True)

    # 1. Soft radial smoke puff texture
    sz = 256
    yy, xx = np.mgrid[0:sz, 0:sz]
    nx = (xx - sz / 2.0) / (sz / 2.0)
    ny = (yy - sz / 2.0) / (sz / 2.0)
    r = np.sqrt(nx * nx + ny * ny)
    rng = np.random.default_rng(42)
    noise = np.zeros((sz, sz), dtype=np.float32)
    for freq, amp in [(4, 0.45), (8, 0.30), (16, 0.15), (32, 0.10)]:
        grid = rng.uniform(0.0, 1.0, (freq, freq)).astype(np.float32)
        im_n = Image.fromarray((grid * 255).astype(np.uint8)).resize((sz, sz), Image.Resampling.BICUBIC)
        noise += (np.asarray(im_n, dtype=np.float32) / 255.0) * amp
    radial = np.clip(1.0 - r * 1.05, 0.0, 1.0) ** 1.5
    alpha = np.clip(radial * (0.60 + 0.72 * noise), 0.0, 1.0)
    smoke_rgba = np.zeros((sz, sz, 4), dtype=np.uint8)
    shade = np.clip(185 + 70 * noise, 0, 255).astype(np.uint8)
    smoke_rgba[..., 0] = shade
    smoke_rgba[..., 1] = shade
    smoke_rgba[..., 2] = shade
    smoke_rgba[..., 3] = (alpha * 255).astype(np.uint8)
    Image.fromarray(smoke_rgba, "RGBA").save(proc_dir / "smoke_puff.png")

    # 2. Fire flame wisp sprite
    ny_f = (ny + 0.15) * 0.9
    rf = np.sqrt((nx * 1.25) ** 2 + ny_f ** 2)
    flame_mask = np.clip(1.0 - rf * 1.1, 0.0, 1.0) ** 1.4
    flame_a = np.clip(flame_mask * (0.65 + 0.7 * noise), 0.0, 1.0)
    fire_rgba = np.zeros((sz, sz, 4), dtype=np.uint8)
    fire_rgba[..., 0] = 255
    fire_rgba[..., 1] = np.clip(130 + 125 * (flame_a ** 0.7), 0, 255).astype(np.uint8)
    fire_rgba[..., 2] = np.clip(255 * (flame_a ** 2.4), 0, 255).astype(np.uint8)
    fire_rgba[..., 3] = (flame_a * 255).astype(np.uint8)
    Image.fromarray(fire_rgba, "RGBA").save(proc_dir / "fire_flame.png")

    # 3. Spark glow sprite
    s2 = 64
    yy2, xx2 = np.mgrid[0:s2, 0:s2]
    r2 = np.sqrt(((xx2 - 32) / 30.0) ** 2 + ((yy2 - 32) / 30.0) ** 2)
    ga = np.clip(1.0 - r2, 0.0, 1.0) ** 2.2
    spark = np.zeros((s2, s2, 4), dtype=np.uint8)
    spark[..., 0] = 255
    spark[..., 1] = np.clip(180 + 75 * ga, 0, 255).astype(np.uint8)
    spark[..., 2] = np.clip(120 * (ga ** 2), 0, 255).astype(np.uint8)
    spark[..., 3] = (ga * 255).astype(np.uint8)
    Image.fromarray(spark, "RGBA").save(proc_dir / "spark_glow.png")

    # 4. High-res Architectural Facades (6 styles)
    _generate_highres_facades(proc_dir)

    # 5. Foliage, Road Arrows, VMS, Tunnel Escape Sign, Bus LED, Storefronts
    _generate_foliage_and_road_assets(proc_dir)

    # 6. Chinese Highway Overhead Gantry Signs
    signs = [
        ("sign_bridge.png", (10, 108, 58), "跨河双塔大桥  150m", "东山隧道 / 环岛方向  ↑ ↑ ↑"),
        ("sign_tunnel.png", (10, 108, 58), "前方山体双洞隧道  80m", "请开启近光灯 · 严禁变道"),
        ("sign_ic.png", (10, 108, 58), "西南互通立交  出口", "科技园 ↗   |   南高速 ↑"),
        ("sign_urban.png", (16, 74, 162), "商业区中轴大道  信号路口", "限速 50 km/h · 礼让行人"),
    ]
    font_big = _get_cn_font(44)
    font_small = _get_cn_font(28)
    for fname, bg, line1, line2 in signs:
        img = Image.new("RGB", (768, 256), bg)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([10, 10, 758, 246], radius=14, outline=(245, 248, 252), width=6)
        d.text((384, 88), line1, fill=(255, 255, 255), font=font_big, anchor="mm")
        d.text((384, 178), line2, fill=(235, 245, 255), font=font_small, anchor="mm")
        img.save(proc_dir / fname)

    # 7. Oil spill & tire skid decal
    decal = np.zeros((256, 256, 4), dtype=np.uint8)
    yy3, xx3 = np.mgrid[0:256, 0:256]
    r_oil = np.sqrt(((xx3 - 128) / 85.0) ** 2 + ((yy3 - 128) / 65.0) ** 2)
    oil_a = np.clip(1.0 - r_oil * (0.85 + 0.35 * noise), 0.0, 1.0) ** 1.5
    decal[..., 0] = 16
    decal[..., 1] = 15
    decal[..., 2] = 18
    decal[..., 3] = np.clip(oil_a * 225, 0, 255).astype(np.uint8)
    Image.fromarray(decal, "RGBA").filter(ImageFilter.GaussianBlur(2)).save(proc_dir / "oil_spill_decal.png")

    # 8. Blue & Green EV License Plates
    for pname, bg, txt in [("plate_blue.png", (18, 68, 172), "京A·8F692"), ("plate_green.png", (42, 168, 86), "京AD·39106")]:
        plate = Image.new("RGB", (256, 80), bg)
        dp = ImageDraw.Draw(plate)
        dp.rounded_rectangle([4, 4, 252, 76], radius=6, outline=(245, 248, 255), width=3)
        dp.text((128, 42), txt, fill=(255, 255, 255) if "blue" in pname else (18, 22, 24), font=_get_cn_font(34), anchor="mm")
        plate.save(proc_dir / pname)

    print("High-realism v2 asset pipeline complete.")


def fetch_innerscene_glbs() -> None:
    print("[3b/4] Fetching Innerscene CC0 vehicles, 3D trees & streetscape GLBs (8 threads)...", flush=True)
    jobs: list[tuple[str, Path]] = []
    for sub, mapping in [
        ("vehicles", INNERSCENE_VEHICLES),
        ("trees", INNERSCENE_TREES),
        ("street_props", INNERSCENE_STREET_PROPS),
    ]:
        out_dir = MODELS_DIR / sub
        out_dir.mkdir(parents=True, exist_ok=True)
        for name, part_id in mapping.items():
            jobs.append((f"https://www.innerscene.com/api/library/{part_id}/download", out_dir / f"{name}.glb"))

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(download_file, url, dest) for url, dest in jobs]
        for f in concurrent.futures.as_completed(futs):
            f.result()


def main() -> int:
    TEX_DIR.mkdir(parents=True, exist_ok=True)
    HDRI_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    fetch_polyhaven_textures()
    fetch_polyhaven_hdris()
    fetch_polyhaven_models()
    fetch_innerscene_glbs()
    generate_procedural_textures()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
