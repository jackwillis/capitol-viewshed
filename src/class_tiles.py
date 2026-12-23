"""Raster tiles of a five-state class raster for the local preview, with
unknown kept visible at every zoom: hatched at z12-z15, filled from z16.

Each zoom is built in its own Web Mercator pixel grid, aligned to tile edges,
straight from the native 1.5 ft classes (gdalwarp -et 0; no second resampling):
  - most common known class per pixel (-r mode, unknown as no data);
  - native unknown and known cells per pixel (-r sum).
z12-z15: pixels at least half unknown are unknown; other pixels containing
unknown keep their known class under diagonal stripes of the unknown colour
(STRIPE_WIDTH of every STRIPE_PERIOD diagonals, in tile pixels = CSS pixels,
aligned across tiles). z16-z18: any unknown in the pixel makes it unknown.
Eye-inside keeps its own colour at every zoom; nothing is folded.

The review layer (solid-vs-gdal) codes each native cell by how the exact
solid-column class compares with GDAL's, and at every zoom shows the
highest-priority change present in the pixel (-r max), so coarse zooms
overstate where changes are.

Run (after display2.py and, for the exact layers, solid_column_full.py):
  scripts/in-container.sh python -I src/class_tiles.py --layer gdal|exact|compare
Writes web/data/tiles/<id>/{z}/{x}/{y}.png and web/data/<id>.meta.json (gitignored;
real derived data stays local until #8).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pyproj
import rasterio
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import handoff  # noqa: E402
import unknown_zoom as UZ  # noqa: E402
import viewshed as vs  # noqa: E402
from display_tiles import ORIGIN  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HATCH_MAX_ZOOM = 15
STRIPE_PERIOD, STRIPE_WIDTH = 6, 2
ZOOMS = range(12, 19)
KEYS = {vs.VISIBLE: "visible", vs.BLOCKED: "blocked", vs.UNKNOWN: "unknown", vs.OUT_OF_RANGE: "out_of_range",
        vs.INSIDE: "inside"}
CMP = {1: "agree", 2: "unknown_changes", 3: "solid_clears", 4: "solid_blocks"}


def hex_rgba(fill, opacity):
    h = fill.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (int(round(255 * opacity)),)


def palette_of(class_set, keys):
    pal = [(0, 0, 0, 0)] * 256
    for code, key in keys.items():
        c = class_set.get(key)
        if c and key != "out_of_range":          # out of range is drawn by the viewer's veil
            pal[code] = hex_rgba(c["fill"], c["opacity"])
    return pal


def cut(grid, origin, z, pal, outdir):
    """Write non-empty 256 px tiles as paletted PNG with per-index alpha."""
    px0, py0 = origin
    assert px0 % 256 == 0 and py0 % 256 == 0, "grid not aligned to tiles"
    flat_rgb = [v for c in pal for v in c[:3]]
    alpha = bytes(c[3] for c in pal)
    visible = np.array([c[3] > 0 for c in pal])
    n = size = 0
    for i in range(0, grid.shape[0], 256):
        for j in range(0, grid.shape[1], 256):
            t = grid[i:i + 256, j:j + 256]
            if not visible[t].any():
                continue
            if t.shape != (256, 256):
                t = np.pad(t, ((0, 256 - t.shape[0]), (0, 256 - t.shape[1])))
            im = Image.fromarray(t.astype(np.uint8), "P")
            im.putpalette(flat_rgb)
            p = outdir / str(z) / str((px0 + j) // 256) / f"{(py0 + i) // 256}.png"
            p.parent.mkdir(parents=True, exist_ok=True)
            im.save(p, optimize=True, transparency=alpha)
            n += 1; size += p.stat().st_size
    return n, size


def warp_max(arr, tr, crs, z, work, to_merc):
    """Priority-coded raster to zoom z's tile-aligned grid with -r max."""
    res = 2 * ORIGIN / 2 ** z / 256
    w, h = arr.shape[1] * tr.a, arr.shape[0] * -tr.e
    xs, ys = to_merc.transform([tr.c, tr.c + w, tr.c, tr.c + w], [tr.f, tr.f, tr.f - h, tr.f - h])
    q = 256 * res
    te = (-ORIGIN + np.floor((min(xs) + ORIGIN) / q) * q, ORIGIN - np.ceil((ORIGIN - min(ys)) / q) * q,
          -ORIGIN + np.ceil((max(xs) + ORIGIN) / q) * q, ORIGIN - np.floor((ORIGIN - max(ys)) / q) * q)
    src, dst = work / "_c.tif", work / "_c_m.tif"
    with rasterio.open(src, "w", driver="GTiff", width=arr.shape[1], height=arr.shape[0], count=1, dtype="uint8",
                       crs=crs, transform=tr, compress="deflate", tiled=True, nodata=0) as o:
        o.write(arr, 1)
    subprocess.run(["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857", "-te", *[repr(float(v)) for v in te],
                    "-tr", repr(res), repr(res), "-r", "max", "-et", "0", str(src), str(dst)], check=True)
    with rasterio.open(dst) as d:
        g = d.read(1); mtr = d.transform
    src.unlink(); dst.unlink()
    return g, (int(round((mtr.c + ORIGIN) / res)), int(round((ORIGIN - mtr.f) / res)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--layer", choices=["gdal", "exact", "compare"], required=True)
    ap.add_argument("--web-data", type=Path, default=ROOT / "web/data")
    a = ap.parse_args()
    reg = json.loads((ROOT / "web/layers.json").read_text())
    s2 = ROOT / "data/derived/slice2"
    sc = ROOT / "data/derived/solid_column"
    man2 = json.loads((s2 / "manifest.json").read_text())
    gdal_path = s2 / "surface_classes_1.5ft.tif"
    if handoff.sha256(gdal_path) != man2["outputs"][gdal_path.name]["sha256"]:
        raise SystemExit("GDAL classes differ from the Slice 2 manifest")
    source = {"slice2_manifest_sha256": handoff.sha256(s2 / "manifest.json"), "slice2_generated_utc": man2["generated_utc"]}
    if a.layer in ("exact", "compare"):
        mans = json.loads((sc / "manifest.json").read_text())
        if not mans.get("complete") or mans["inputs"]["slice2_manifest"]["sha256"] != source["slice2_manifest_sha256"]:
            raise SystemExit("solid-column run is incomplete or was made from a different Slice 2 run")
        ex_path = sc / "solid_classes_1.5ft.tif"
        if handoff.sha256(ex_path) != mans["outputs"][ex_path.name]["sha256"]:
            raise SystemExit("solid-column classes differ from their manifest")
        source.update(solid_column_manifest_sha256=handoff.sha256(sc / "manifest.json"),
                      solid_column_generated_utc=mans["generated_utc"])
    lid, set_name, path = {"gdal": ("surveyed-surface-tiles", "surface_tiles", gdal_path),
                           "exact": ("solid-column", "surface_tiles", sc / "solid_classes_1.5ft.tif"),
                           "compare": ("solid-vs-gdal", "solid_vs_gdal", None)}[a.layer]
    with rasterio.open(gdal_path) as d:
        gcls = d.read(1); tr = d.transform; crs = d.crs
    if a.layer == "gdal":
        native = gcls
    else:
        with rasterio.open(sc / "solid_classes_1.5ft.tif") as d:
            native = d.read(1)
    if a.layer == "compare":
        e, g = native, gcls
        code = np.ones(e.shape, np.uint8)
        code[(e != g) & ((e == vs.UNKNOWN) | (g == vs.UNKNOWN))] = 2
        code[(g == vs.BLOCKED) & (e == vs.VISIBLE)] = 3
        code[(g == vs.VISIBLE) & (e == vs.BLOCKED)] = 4
        other = (e != g) & (code == 1)
        if other.any():
            raise SystemExit(f"{int(other.sum())} cells change in an unexpected way (e.g. eye-inside differs)")
        native = code
        keys = CMP
    else:
        keys = KEYS
    pal = palette_of(reg["classSets"][set_name], keys)
    out = a.web_data / "tiles" / lid
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    to_merc = pyproj.Transformer.from_crs(crs, "EPSG:3857", always_xy=True)
    per_zoom, t0 = {}, time.perf_counter()
    with tempfile.TemporaryDirectory(dir=ROOT / "data/derived") as tmp:
        work = Path(tmp)
        for z in ZOOMS:
            if a.layer == "compare":
                grid, origin = warp_max(native, tr, crs, z, work, to_merc)
                rec = {}
            else:
                known, u, n, origin, _ = UZ.warp_grids(native, tr, crs, z, work, to_merc, snap=256)
                treat = "hatch" if z <= HATCH_MAX_ZOOM else "fill"
                grid, paint = UZ.render(known, u, n, origin, z, treat, STRIPE_PERIOD, STRIPE_WIDTH)
                rec = {"treatment": treat, **UZ.metrics(u, n, u > 0, paint)}
            tiles, size = cut(grid, origin, z, pal, out)
            per_zoom[str(z)] = {**rec, "tiles": tiles, "bytes": size}
            print(z, per_zoom[str(z)], flush=True)
    counts = {keys[k]: int((native == k).sum()) for k in keys}
    total = int((native > 0).sum())
    meta = {"synthetic": False, "generated_utc": source.get("solid_column_generated_utc", man2["generated_utc"]),
            "class_area_fraction": {k: v / total for k, v in counts.items()},
            "source": {**source, "raster": str(path.relative_to(ROOT)) if path else "both class rasters",
                       "raster_sha256": handoff.sha256(path) if path else None},
            "display": {"tiles": f"z{min(ZOOMS)}-z{max(ZOOMS)}, built per zoom from the native 1.5 ft classes",
                        "unknown": (f"hatched (stripes {STRIPE_WIDTH} of every {STRIPE_PERIOD} px) to z{HATCH_MAX_ZOOM}, "
                                    f"filled from z{HATCH_MAX_ZOOM + 1}; exact only at z18")
                        if a.layer != "compare" else "any change in a pixel is shown; coarse zooms overstate",
                        "per_zoom": per_zoom, "seconds": round(time.perf_counter() - t0, 1)}}
    if a.layer == "compare":
        land = ~np.load(ROOT / "data/derived/slice1/_water.npy")
        meta["text_summary"] = (
            f"Where the exact solid-column calculation changes GDAL's answer. Of GDAL's line-of-sight cells, "
            f"{((gcls == vs.VISIBLE) & (native == 4)).sum() / max((gcls == vs.VISIBLE).sum(), 1):.1%} become blocked "
            f"({((gcls == vs.VISIBLE) & (native == 4) & land).sum() / max(((gcls == vs.VISIBLE) & land).sum(), 1):.1%} "
            f"on land); of its blocked cells, {((gcls == vs.BLOCKED) & (native == 3)).sum() / max((gcls == vs.BLOCKED).sum(), 1):.1%} "
            "become clear. Both are models of the same survey; neither is a field observation.")
    else:
        f = meta["class_area_fraction"]
        meta["text_summary"] = (
            ("Exact solid-column calculation: each 1.5 ft cell of the 2024 surveyed surface is an opaque column; "
             if a.layer == "exact" else "GDAL viewshed over the 2024 surveyed surface; ")
            + f"line of sight {f['visible']:.1%} of cells, blocked {f['blocked']:.1%}, unknown {f['unknown']:.1%}, "
              f"eye inside the surface {f['inside']:.1%}. Leaf-off trees count as solid.")
    (a.web_data / f"{lid}.meta.json").write_text(json.dumps(meta, indent=1))
    print("wrote", out, sum(v["bytes"] for v in per_zoom.values()) / 1e6, "MB")


if __name__ == "__main__":
    main()
