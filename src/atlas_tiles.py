"""Atlas layers for the combined terrain / surveyed-surface map (#12): joint
classes computed on the native 1.5 ft grid, then drawn as tiles.

Layers (all from saved, manifest-checked rasters on one identical grid):
  atlas-terrain         terrain-only classes (Slice 1, GDAL)
  atlas-surface-exact   2024 surveyed surface, exact solid columns
  atlas-surface-gdal    2024 surveyed surface, GDAL
  atlas-joint-exact     terrain-only x exact surface, joint classes
  atlas-joint-gdal      terrain-only x GDAL surface, joint classes

Joint classes, decided per native cell (never by browser alpha blending):
  outside           either model outside its coverage
  unknown           either model unknown (terrain: missing input; surface: gap scenarios disagree)
  inside            eye inside the surveyed surface (terrain result kept in the source rasters)
  both_visible      both models permit line of sight
  terrain_only      terrain permits, surface blocks
  neither           both block
  inconsistent      terrain blocks but the surface model permits: not physically
                    possible for the same line, so it can only come from differing
                    calculations; kept as its own class, never hidden
Codes 1-7 (unknown = 3, as in the five-state rasters, so the display rules of
unknown_zoom apply unchanged).

Unknown is shown by pattern, not hue: dark and light diagonal stripes. To z15,
pixels that contain unknown but are mostly known keep their known class
between the stripes; pixels at least half unknown, and every pixel with
unknown from z16, get the stripes on a light ground.

Run: scripts/in-container.sh python -I src/atlas_tiles.py [--layers id,id]
Writes web/data/tiles/<id>/ and web/data/<id>.meta.json (local only until #8).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pyproj
import rasterio

sys.path.insert(0, str(Path(__file__).resolve().parent))
import handoff  # noqa: E402
import unknown_zoom as UZ  # noqa: E402
import viewshed as vs  # noqa: E402
from class_tiles import cut, hex_rgba  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ZOOMS = range(12, 19)
HATCH_MAX_ZOOM = 15
PERIOD = 6                     # stripe: px 0-1 dark, px 2 light, of every 6 diagonals
DARK, LIGHT, GROUND = 8, 9, 10
J = {1: "both_visible", 2: "terrain_only", 3: "unknown", 4: "out_of_range", 5: "inside", 6: "neither",
     7: "inconsistent"}
SINGLE = {vs.VISIBLE: "visible", vs.BLOCKED: "blocked", vs.UNKNOWN: "unknown", vs.OUT_OF_RANGE: "out_of_range",
          vs.INSIDE: "inside"}
LAYERS = {"atlas-terrain": ("atlas_terrain", "terrain", None),
          "atlas-surface-exact": ("atlas_surface", "exact", None),
          "atlas-surface-gdal": ("atlas_surface", "gdal", None),
          "atlas-joint-exact": ("atlas_joint", "terrain", "exact"),
          "atlas-joint-gdal": ("atlas_joint", "terrain", "gdal")}


def joint(t, s):
    """Joint class per cell from terrain-only and surface classes (codes in J)."""
    out = np.zeros(t.shape, np.uint8)
    out[(t == vs.VISIBLE) & (s == vs.VISIBLE)] = 1
    out[(t == vs.VISIBLE) & (s == vs.BLOCKED)] = 2
    out[(t == vs.BLOCKED) & (s == vs.BLOCKED)] = 6
    out[(t == vs.BLOCKED) & (s == vs.VISIBLE)] = 7
    out[s == vs.INSIDE] = 5
    out[(t == vs.UNKNOWN) | (s == vs.UNKNOWN)] = 3
    out[(t == vs.OUT_OF_RANGE) | (s == vs.OUT_OF_RANGE)] = 4
    if (out == 0).any():
        raise ValueError(f"{int((out == 0).sum())} cells have a class pair with no joint class")
    return out


def pattern(known, u, n, origin, z):
    """Displayed codes per pixel, and the mask of pixels drawn as unknown."""
    A = u > 0
    F = A & ((u >= n) | (known == 0) | (z > HATCH_MAX_ZOOM))
    # Stripe phase from small broadcast uint8 vectors (full-size int64 index grids need ~2 GB at z18).
    cx = ((np.arange(A.shape[1]) + origin[0]) % PERIOD).astype(np.uint8)
    cy = ((np.arange(A.shape[0]) + origin[1]) % PERIOD).astype(np.uint8)
    s = (cy[:, None] + cx[None, :]) % PERIOD
    shown = known.copy()
    shown[F] = GROUND
    shown[A & (s < 2)] = DARK
    shown[A & (s == 2)] = LIGHT
    paint = F | (A & (s <= 2))
    return shown, paint


def palette(class_set, keys):
    pal = [(0, 0, 0, 0)] * 256
    for code, key in keys.items():
        c = class_set.get(key)
        if c and key not in ("out_of_range", "unknown"):
            pal[code] = hex_rgba(c["fill"], c["opacity"])
    u = class_set["unknown"]
    pal[DARK] = hex_rgba(u["fill"], u["opacity"])
    pal[LIGHT] = hex_rgba(u["stripe"], u["opacity"])
    pal[GROUND] = hex_rgba(u["ground"], u["ground_opacity"])
    return pal


def load(path, manifest, name):
    m = json.loads(manifest.read_text())
    if not m.get("complete") or handoff.sha256(path) != m["outputs"][name]["sha256"]:
        raise SystemExit(f"{path} does not match {manifest}")
    with rasterio.open(path) as d:
        return d.read(1), d.transform, d.crs, {"raster": str(path.relative_to(ROOT)),
                                               "raster_sha256": m["outputs"][name]["sha256"],
                                               "manifest": str(manifest.relative_to(ROOT)),
                                               "manifest_sha256": handoff.sha256(manifest),
                                               "generated_utc": m.get("generated_utc")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--layers", default=",".join(LAYERS))
    ap.add_argument("--web-data", type=Path, default=ROOT / "web/data")
    a = ap.parse_args()
    reg = json.loads((ROOT / "web/layers.json").read_text())
    d1, d2, dx = ROOT / "data/derived/slice1", ROOT / "data/derived/slice2", ROOT / "data/derived/solid_column"
    src = {"terrain": (d1 / "terrain_only_classes_1.5ft.tif", d1 / "manifest.json"),
           "gdal": (d2 / "surface_classes_1.5ft.tif", d2 / "manifest.json"),
           "exact": (dx / "solid_classes_1.5ft.tif", dx / "manifest.json")}
    cache = {}

    def get(k):
        if k not in cache:
            p, m = src[k]
            cache[k] = load(p, m, p.name)
        return cache[k]

    land = ~np.load(d1 / "_water.npy")
    for lid in a.layers.split(","):
        set_name, first, second = LAYERS[lid]
        t_arr, tr, crs, s1 = get(first)
        sources = [s1]
        if second:
            s_arr, tr2, crs2, s2 = get(second)
            if tr2 != tr or crs2 != crs or s_arr.shape != t_arr.shape:
                raise SystemExit("terrain and surface rasters are not on the same grid")
            native, keys = joint(t_arr, s_arr), J
            sources.append(s2)
        else:
            native, keys = t_arr, SINGLE
        pal = palette(reg["classSets"][set_name], keys)
        out = a.web_data / "tiles" / lid
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
        to_merc = pyproj.Transformer.from_crs(crs, "EPSG:3857", always_xy=True)
        per_zoom, t0 = {}, time.perf_counter()
        with tempfile.TemporaryDirectory(dir=ROOT / "data/derived") as tmp:
            for z in ZOOMS:
                known, u, n, origin, _ = UZ.warp_grids(native, tr, crs, z, Path(tmp), to_merc, snap=256)
                grid, paint = pattern(known, u, n, origin, z)
                m = UZ.metrics(u, n, u > 0, paint)
                # Class fidelity, by area: native cells under pixels shown as each class, over that
                # class's native cells (1 = exact; >1 exaggerated; <1 lost to other classes).
                area = u + n
                fid = {}
                for code, key in keys.items():
                    nat = int((native == code).sum())
                    if nat and key not in ("unknown", "out_of_range"):
                        fid[key] = round(float(area[grid == code].sum()) / nat, 3)
                fid["unknown"] = round(float(area[paint].sum()) / max(int((native == vs.UNKNOWN).sum()), 1), 2)
                m["shown_area_over_native_area"] = fid
                tiles, size = cut(grid, origin, z, pal, out)
                per_zoom[str(z)] = {"treatment": "hatch" if z <= HATCH_MAX_ZOOM else "fill", **m,
                                    "tiles": tiles, "bytes": size}
        counts = {keys[k]: int((native == k).sum()) for k in keys}
        land_counts = {keys[k]: int(((native == k) & land).sum()) for k in keys}
        total = int(native.size)
        meta = {"synthetic": False, "layer": lid, "generated_utc": sources[-1]["generated_utc"],
                "class_cells": counts, "class_cells_land": land_counts,
                "class_area_fraction": {k: v / total for k, v in counts.items()},
                "source": {"rasters": sources,
                           "raster": " + ".join(s["raster"] for s in sources),
                           "raster_sha256": sources[-1]["raster_sha256"],
                           "slice2_manifest_sha256": next((s["manifest_sha256"] for s in sources
                                                           if "slice2" in s["manifest"]), None)},
                "display": {"tiles": f"z{min(ZOOMS)}-z{max(ZOOMS)} built per zoom from native classes",
                            "unknown": f"dark/light stripes; over the known class to z{HATCH_MAX_ZOOM} where the "
                                       f"pixel is mostly known, on a light ground otherwise and from z{HATCH_MAX_ZOOM + 1}",
                            "per_zoom": per_zoom, "seconds": round(time.perf_counter() - t0, 1)},
                "text_summary": summary(lid, land_counts, int(land.sum()))}
        (a.web_data / f"{lid}.meta.json").write_text(json.dumps(meta, indent=1, allow_nan=False))  # browsers reject NaN
        print(lid, {k: v for k, v in land_counts.items() if v}, f"{sum(v['bytes'] for v in per_zoom.values()) / 1e6:.1f} MB",
              f"{meta['display']['seconds']} s", flush=True)


def summary(lid, c, land):
    pct = lambda k: f"{100 * c.get(k, 0) / land:.1f}%"  # noqa: E731
    if lid.startswith("atlas-joint"):
        eng = "exact solid columns" if lid.endswith("exact") else "GDAL"
        return (f"Terrain only and the 2024 surveyed surface ({eng}) together, on land: both permit line of sight on "
                f"{pct('both_visible')}; terrain permits but the surface blocks on {pct('terrain_only')}; neither on "
                f"{pct('neither')}; eye inside the surface on {pct('inside')}; unknown on {pct('unknown')}. "
                f"Inconsistent cells (terrain blocks, surface permits): {c.get('inconsistent', 0)}. Models, not observations.")
    return (f"On land: line of sight {pct('visible')}, blocked {pct('blocked')}"
            + (f", eye inside the surface {pct('inside')}" if c.get("inside") else "")
            + (f", unknown {pct('unknown')}" if c.get("unknown") else "") + ". A model, not an observation.")


if __name__ == "__main__":
    main()
