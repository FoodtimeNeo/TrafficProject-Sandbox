"""Inspect all downloaded GLB/GLTF 3D models and emit model_manifest.json.

Computes exact world-space bounding boxes (accounting for glTF node TRS/matrix hierarchy),
determines vehicle forward axes from headlight/taillight or bumper mesh centroids,
and catalogs material names for runtime paint/emission overrides in Godot.
"""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path
from typing import Any

MODELS_DIR = Path(__file__).resolve().parent.parent / "godot_sandbox" / "assets" / "models"


def mat4_identity() -> list[float]:
    return [
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]


def mat4_mul(a: list[float], b: list[float]) -> list[float]:
    """Multiply two column-major 4x4 matrices (glTF convention)."""
    out = [0.0] * 16
    for col in range(4):
        for row in range(4):
            s = 0.0
            for k in range(4):
                s += a[k * 4 + row] * b[col * 4 + k]
            out[col * 4 + row] = s
    return out


def mat4_from_trs(t: list[float], r: list[float], s: list[float]) -> list[float]:
    x, y, z, w = r
    x2, y2, z2 = x + x, y + y, z + z
    xx, xy, xz = x * x2, x * y2, x * z2
    yy, yz, zz = y * y2, y * z2, z * z2
    wx, wy, wz = w * x2, w * y2, w * z2
    sx, sy, sz = s
    return [
        (1.0 - (yy + zz)) * sx, (xy + wz) * sx, (xz - wy) * sx, 0.0,
        (xy - wz) * sy, (1.0 - (xx + zz)) * sy, (yz + wx) * sy, 0.0,
        (xz + wy) * sz, (yz - wx) * sz, (1.0 - (xx + yy)) * sz, 0.0,
        t[0], t[1], t[2], 1.0,
    ]


def mat4_transform_pt(m: list[float], p: tuple[float, float, float]) -> tuple[float, float, float]:
    px, py, pz = p
    return (
        m[0] * px + m[4] * py + m[8] * pz + m[12],
        m[1] * px + m[5] * py + m[9] * pz + m[13],
        m[2] * px + m[6] * py + m[10] * pz + m[14],
    )


def load_gltf_json(path: Path) -> dict[str, Any]:
    if path.suffix.lower() == ".glb":
        with path.open("rb") as f:
            magic, _version, _length = struct.unpack("<III", f.read(12))
            if magic != 0x46546C67:
                raise ValueError(f"Not a GLB file: {path}")
            chunk_len, chunk_type = struct.unpack("<II", f.read(8))
            if chunk_type != 0x4E4F534A:
                raise ValueError(f"First chunk not JSON: {path}")
            return json.loads(f.read(chunk_len).decode("utf-8"))
    return json.loads(path.read_text(encoding="utf-8"))


def node_local_matrix(node: dict[str, Any]) -> list[float]:
    if "matrix" in node:
        return [float(v) for v in node["matrix"]]
    t = [float(v) for v in node.get("translation", [0.0, 0.0, 0.0])]
    r = [float(v) for v in node.get("rotation", [0.0, 0.0, 0.0, 1.0])]
    s = [float(v) for v in node.get("scale", [1.0, 1.0, 1.0])]
    return mat4_from_trs(t, r, s)


def inspect_gltf(path: Path) -> dict[str, Any]:
    gltf = load_gltf_json(path)
    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])
    accessors = gltf.get("accessors", [])
    materials = gltf.get("materials", [])
    scenes = gltf.get("scenes", [])
    scene_idx = gltf.get("scene", 0)
    root_nodes = scenes[scene_idx].get("nodes", []) if scenes else list(range(len(nodes)))

    gmin = [float("inf")] * 3
    gmax = [float("-inf")] * 3
    tri_count = 0
    mat_bounds: dict[str, list[list[float]]] = {}
    node_bounds: list[tuple[str, tuple[float, float, float]]] = []

    def expand_bbox(bmin: list[float], bmax: list[float], pt: tuple[float, float, float]) -> None:
        for i in range(3):
            if pt[i] < bmin[i]:
                bmin[i] = pt[i]
            if pt[i] > bmax[i]:
                bmax[i] = pt[i]

    def walk(node_idx: int, parent_m: list[float]) -> None:
        nonlocal tri_count
        node = nodes[node_idx]
        world_m = mat4_mul(parent_m, node_local_matrix(node))
        nname = node.get("name", f"node_{node_idx}")

        if "mesh" in node:
            mesh = meshes[node["mesh"]]
            nmin = [float("inf")] * 3
            nmax = [float("-inf")] * 3
            for prim in mesh.get("primitives", []):
                if "indices" in prim:
                    tri_count += accessors[prim["indices"]].get("count", 0) // 3
                pos_idx = prim.get("attributes", {}).get("POSITION")
                if pos_idx is None:
                    continue
                acc = accessors[pos_idx]
                amin = acc.get("min")
                amax = acc.get("max")
                if not amin or not amax:
                    continue
                mat_name = "default"
                if "material" in prim and prim["material"] < len(materials):
                    mat_name = materials[prim["material"]].get("name", f"mat_{prim['material']}")
                if mat_name not in mat_bounds:
                    mat_bounds[mat_name] = [[float("inf")] * 3, [float("-inf")] * 3]
                mbmin, mbmax = mat_bounds[mat_name]

                for cx in (amin[0], amax[0]):
                    for cy in (amin[1], amax[1]):
                        for cz in (amin[2], amax[2]):
                            wp = mat4_transform_pt(world_m, (cx, cy, cz))
                            expand_bbox(gmin, gmax, wp)
                            expand_bbox(nmin, nmax, wp)
                            expand_bbox(mbmin, mbmax, wp)
            if nmin[0] < float("inf"):
                center = (
                    0.5 * (nmin[0] + nmax[0]),
                    0.5 * (nmin[1] + nmax[1]),
                    0.5 * (nmin[2] + nmax[2]),
                )
                node_bounds.append((nname, center))

        for child_idx in node.get("children", []):
            walk(child_idx, world_m)

    for ridx in root_nodes:
        walk(ridx, mat4_identity())

    size = [round(gmax[i] - gmin[i], 4) for i in range(3)]
    center = [round(0.5 * (gmin[i] + gmax[i]), 4) for i in range(3)]

    mat_centers: dict[str, list[float]] = {}
    for mname, (mbmin, mbmax) in mat_bounds.items():
        if mbmin[0] < float("inf"):
            mat_centers[mname] = [round(0.5 * (mbmin[i] + mbmax[i]), 3) for i in range(3)]

    return {
        "file": str(path.relative_to(MODELS_DIR)).replace("\\", "/"),
        "size_mb": round(path.stat().st_size / (1024 * 1024), 2),
        "triangles": tri_count,
        "min": [round(v, 4) for v in gmin],
        "max": [round(v, 4) for v in gmax],
        "size": size,
        "center": center,
        "materials": [m.get("name", "") for m in materials],
        "mat_centers": mat_centers,
        "node_count": len(nodes),
    }


def detect_vehicle_yaw(info: dict[str, Any]) -> tuple[float, str]:
    """Return yaw_deg (around +Y in Godot) to rotate model forward to -Z, plus diagnostic note.

    Godot rotation_y(+90 deg):
      +X -> -Z
      -X -> +Z
      +Z -> +X
      -Z -> -X
    So:
      if front is +X: yaw = +90
      if front is -X: yaw = -90
      if front is +Z: yaw = 180
      if front is -Z: yaw = 0
    """
    sx, _sy, sz = info["size"]
    long_axis = 0 if sx >= sz else 2  # 0=X, 2=Z
    cx = info["center"][long_axis]

    head_vals: list[float] = []
    tail_vals: list[float] = []
    for mname, mc in info["mat_centers"].items():
        low = mname.lower()
        if any(k in low for k in ("head", "front", "grille", "radiator", "windscreen", "windshield", "hood", "bonnet", "clearlens", "clear optical lens")):
            head_vals.append(mc[long_axis])
        if any(k in low for k in ("tail", "rear", "brake", "exhaust", "boot", "trunk", "redlens")):
            tail_vals.append(mc[long_axis])

    sign = 1.0
    reason = "default_positive"
    if head_vals and tail_vals:
        h_avg = sum(head_vals) / len(head_vals)
        t_avg = sum(tail_vals) / len(tail_vals)
        sign = 1.0 if h_avg > t_avg else -1.0
        reason = f"head({h_avg:.2f}) vs tail({t_avg:.2f})"
    elif head_vals:
        h_avg = sum(head_vals) / len(head_vals)
        sign = 1.0 if h_avg > cx else -1.0
        reason = f"head({h_avg:.2f}) vs center({cx:.2f})"
    elif tail_vals:
        t_avg = sum(tail_vals) / len(tail_vals)
        sign = -1.0 if t_avg > cx else 1.0
        reason = f"tail({t_avg:.2f}) vs center({cx:.2f})"

    if long_axis == 0:
        yaw = 90.0 if sign > 0 else -90.0
    else:
        yaw = 180.0 if sign > 0 else 0.0
    return yaw, f"axis={'X' if long_axis == 0 else 'Z'} sign={'+' if sign > 0 else '-'} ({reason})"


# Explicit verified forward-axis overrides for single-atlas CC0 Mint vehicles
# (Godot forward is -Z; yaw=180 rotates +Z front -> -Z, yaw=0 keeps -Z front)
VEHICLE_YAW_OVERRIDES: dict[str, tuple[float, str]] = {
    "box_truck": (0.0, "verified_silhouette: cab at -Z"),
    "city_bus": (180.0, "verified_mint_front: +Z"),
    "electric_bus": (180.0, "verified_mint_front: +Z"),
    "delivery_van": (180.0, "verified_silhouette: hood at +Z"),
    "mpv_van": (180.0, "verified_silhouette: hood at +Z"),
    "pickup": (180.0, "verified_silhouette: hood at +Z"),
    "pickup_blue": (180.0, "verified_silhouette: hood at +Z"),
    "police_sedan": (180.0, "verified_silhouette: hood at +Z"),
    "sedan_blue": (180.0, "verified_silhouette: hood at +Z"),
    "sedan_champagne": (180.0, "verified_silhouette: hood at +Z"),
    "sedan_classic": (180.0, "verified_silhouette: hood at +Z"),
    "sedan_ev_grey": (180.0, "verified_silhouette: hood at +Z"),
    "sedan_ev_white": (180.0, "verified_silhouette: hood at +Z"),
    "sedan_red": (180.0, "verified_silhouette: hood at +Z"),
    "suv_black": (180.0, "verified_silhouette: hood at +Z"),
    "suv_charcoal": (180.0, "verified_silhouette: hood at +Z"),
    "suv_red": (180.0, "verified_silhouette: hood at +Z"),
    "suv_sage": (180.0, "verified_silhouette: hood at +Z"),
    "tanker_truck": (180.0, "verified_silhouette: cab at +Z"),
    "taxi": (180.0, "verified_silhouette: hood at +Z"),
}


def main() -> None:
    # Clean up older duplicate test file if present
    dup = MODELS_DIR / "vehicles" / "sedan_ev.glb"
    if dup.exists() and (MODELS_DIR / "vehicles" / "sedan_ev_white.glb").exists():
        dup.unlink()
        print("Removed duplicate sedan_ev.glb")

    manifest: dict[str, Any] = {"vehicles": {}, "trees": {}, "street_props": {}}

    print("=== VEHICLES ===")
    for glb in sorted((MODELS_DIR / "vehicles").glob("*.glb")):
        info = inspect_gltf(glb)
        if glb.stem in VEHICLE_YAW_OVERRIDES:
            yaw, note = VEHICLE_YAW_OVERRIDES[glb.stem]
        else:
            yaw, note = detect_vehicle_yaw(info)
        info["yaw_deg"] = yaw
        info["yaw_note"] = note
        manifest["vehicles"][glb.stem] = info
        print(
            f"  {glb.stem:18s} | {info['size_mb']:4.2f}MB | {info['triangles']:7d} tris | "
            f"size=({info['size'][0]:.2f}, {info['size'][1]:.2f}, {info['size'][2]:.2f}) | "
            f"minY={info['min'][1]:.3f} | yaw={yaw:+6.1f} | {note}"
        )
        print(f"    mats: {info['materials'][:10]}{' ...' if len(info['materials']) > 10 else ''}")

    print("\n=== TREES ===")
    for glb in sorted((MODELS_DIR / "trees").glob("*.glb")):
        info = inspect_gltf(glb)
        manifest["trees"][glb.stem] = info
        print(
            f"  {glb.stem:18s} | {info['size_mb']:4.2f}MB | {info['triangles']:7d} tris | "
            f"size=({info['size'][0]:.2f}, {info['size'][1]:.2f}, {info['size'][2]:.2f}) | "
            f"minY={info['min'][1]:.3f} | mats={info['materials']}"
        )
    for sub in sorted((MODELS_DIR / "trees").iterdir()):
        if not sub.is_dir():
            continue
        gltfs = list(sub.glob("*.gltf")) + list(sub.glob("*.glb"))
        if not gltfs:
            continue
        info = inspect_gltf(gltfs[0])
        manifest["trees"][sub.name] = info
        print(
            f"  {sub.name:18s} | {info['size_mb']:4.2f}MB | {info['triangles']:7d} tris | "
            f"size=({info['size'][0]:.2f}, {info['size'][1]:.2f}, {info['size'][2]:.2f}) | "
            f"minY={info['min'][1]:.3f} | mats={info['materials']}"
        )

    print("\n=== STREET PROPS (Innerscene GLB) ===")
    for glb in sorted((MODELS_DIR / "street_props").glob("*.glb")):
        try:
            info = inspect_gltf(glb)
        except Exception as exc:
            print(f"  {glb.stem:22s} | INVALID GLB ({exc}) -> removing")
            glb.unlink(missing_ok=True)
            continue
        manifest["street_props"][glb.stem] = info
        print(
            f"  {glb.stem:22s} | {info['size_mb']:4.2f}MB | {info['triangles']:7d} tris | "
            f"size=({info['size'][0]:.2f}, {info['size'][1]:.2f}, {info['size'][2]:.2f}) | "
            f"minY={info['min'][1]:.3f}"
        )

    print("\n=== STREET PROPS (Poly Haven GLTF) ===")
    for sub in sorted(MODELS_DIR.iterdir()):
        if not sub.is_dir() or sub.name in ("vehicles", "trees", "street_props"):
            continue
        gltfs = list(sub.glob("*.gltf")) + list(sub.glob("*.glb"))
        if not gltfs:
            continue
        info = inspect_gltf(gltfs[0])
        manifest["street_props"][sub.name] = info
        print(
            f"  {sub.name:22s} | {info['size_mb']:4.2f}MB | {info['triangles']:7d} tris | "
            f"size=({info['size'][0]:.2f}, {info['size'][1]:.2f}, {info['size'][2]:.2f}) | "
            f"minY={info['min'][1]:.3f}"
        )

    out_path = MODELS_DIR / "model_manifest.json"
    out_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\nSaved manifest to {out_path}")


if __name__ == "__main__":
    main()
