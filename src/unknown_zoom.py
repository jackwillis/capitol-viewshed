"""Showing 'unknown' at coarse zooms: hatch, outline and minimum zoom compared.

Unknown (the gap scenarios disagree) covers 1.0% of cells, mostly in thin
fringes, so any per-pixel rule either hides it or paints known ground as
unknown (docs/slice2-validation-display.md section 3). This compares four
treatments in each zoom's own Web Mercator pixel grid, z12-z17:

  fill       any unknown in the pixel -> the pixel is unknown (pixel_any_unknown)
  min_zoom   below Z_MIN only pixels at least half unknown are unknown; from Z_MIN, fill
  hatch      pixels at least half unknown are filled; other pixels containing unknown
             keep their most common known class under 1-pixel diagonal stripes of the
             unknown colour (every 4th diagonal, aligned across tiles)
  outline    pixels at least half unknown are filled; other pixels containing unknown
             are unknown only on the edge of the region that contains unknown

For each: native unknown cells not marked (a pixel is marked if it shows the
unknown colour or touches, within the same region, a pixel that does); known
cells painted unknown; known cells inside marked pixels (still visible under a
hatch); and speckle (pixels containing unknown with no such neighbour), the
part a phone screen shows as isolated dots. Crops at phone scale are written
for inspection (one tile pixel = one CSS pixel).

Run: scripts/in-container.sh python -I src/unknown_zoom.py
Writes data/derived/slice2/unknown_zoom.json and unknown_zoom_crops_z{14,16}.png.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pyproj
import rasterio
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import viewshed as vs  # noqa: E402
from display_tiles import COLOURS, ORIGIN, WINDOW  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
Z_MIN = 17
TREATMENTS = ("fill", "min_zoom", "hatch", "outline")


def warp_grids(native, tr, crs, z, work, to_merc, snap=1):
    """Per pixel of zoom z: most common known class (0 if none), native unknown
    cells and native known cells (area-weighted sums), and the pixel origin."""
    res = 2 * ORIGIN / 2 ** z / 256
    w, h = native.shape[1] * tr.a, native.shape[0] * -tr.e
    xs, ys = to_merc.transform([tr.c, tr.c + w, tr.c, tr.c + w], [tr.f, tr.f, tr.f - h, tr.f - h])
    q = res * snap                  # snap=256: the grid starts and ends on tile edges
    te = (-ORIGIN + np.floor((min(xs) + ORIGIN) / q) * q, ORIGIN - np.ceil((ORIGIN - min(ys)) / q) * q,
          -ORIGIN + np.ceil((max(xs) + ORIGIN) / q) * q, ORIGIN - np.floor((ORIGIN - max(ys)) / q) * q)
    unk = native == vs.UNKNOWN
    arrays = {"known": (np.where(unk, 0, native).astype(np.uint8), "mode", ["-dstnodata", "0"], 0),
              "u": (unk.astype(np.uint8), "sum", ["-ot", "Float32"], None),
              "n": (((native > 0) & ~unk).astype(np.uint8), "sum", ["-ot", "Float32"], None)}
    out = {}
    for name, (arr, method, extra, nod) in arrays.items():
        src, dst = work / f"_{name}.tif", work / f"_{name}_m.tif"
        with rasterio.open(src, "w", driver="GTiff", width=arr.shape[1], height=arr.shape[0], count=1,
                           dtype="uint8", crs=crs, transform=tr, compress="deflate", tiled=True, nodata=nod) as o:
            o.write(arr, 1)
        subprocess.run(["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857", "-te", *[repr(float(v)) for v in te],
                        "-tr", repr(res), repr(res), "-r", method, "-et", "0", *extra, str(src), str(dst)], check=True)
        with rasterio.open(dst) as d:
            out[name] = d.read(1)
            mtr = d.transform
        src.unlink(); dst.unlink()
    px0 = int(round((mtr.c + ORIGIN) / res))
    py0 = int(round((ORIGIN - mtr.f) / res))
    return out["known"], np.nan_to_num(out["u"]), np.nan_to_num(out["n"]), (px0, py0), mtr


def neighbours(m, diag=True):
    """For each pixel, whether any 8- (or 4-) neighbour is set."""
    p = np.pad(m, 1)
    h, w = m.shape
    out = np.zeros_like(m, bool)
    for i in range(3):
        for j in range(3):
            if (i, j) == (1, 1) or (not diag and i != 1 and j != 1):
                continue
            out |= p[i:i + h, j:j + w]
    return out


def render(known, u, n, origin, z, treatment, period=4, width=1):
    """Displayed class per pixel (0 = transparent) and the unknown-coloured mask."""
    A = u > 0                       # contains native unknown
    F = A & (u >= n)                # at least half unknown
    shown = known.copy()
    if treatment == "fill" or (treatment == "min_zoom" and z >= Z_MIN):
        paint = A
    elif treatment == "min_zoom":
        paint = F
    elif treatment == "hatch":
        yy, xx = np.indices(A.shape)
        stripe = ((xx + origin[0] + yy + origin[1]) % period) < width
        paint = F | (A & stripe)
    elif treatment == "outline":
        edge = A & neighbours(~A, diag=False)     # touches (4-way) a pixel without unknown
        paint = F | edge
    else:
        raise ValueError(treatment)
    shown[paint] = vs.UNKNOWN
    shown[A & (known == 0)] = vs.UNKNOWN          # nothing known to show: unknown in every treatment
    paint = shown == vs.UNKNOWN
    return shown, paint


def metrics(u, n, A, paint):
    marked = paint | (A & neighbours(paint))
    speck = A & ~neighbours(A)
    U, N = u.sum(), n.sum()
    # No unknown at all (e.g. terrain-only): None, not NaN, so the metadata stays valid JSON.
    return {"unknown_not_marked": float(u[~marked].sum() / U) if U > 0 else None,
            "known_painted_unknown": float(n[paint].sum() / N),
            "known_inside_marked_pixels": float(n[marked].sum() / N),
            "pixels_with_unknown": int(A.sum()),
            "speckle_share_of_unknown_pixels": float(speck.sum() / max(A.sum(), 1))}


def crop_image(shown, mtr, to_merc, size=390, scale=2):
    """A phone-width crop centred on the downtown window, at 1 tile px = 1 CSS px."""
    cx, cy = to_merc.transform((WINDOW[0] + WINDOW[2]) / 2, (WINDOW[1] + WINDOW[3]) / 2)
    c0 = int((cx - mtr.c) / mtr.a) - size // 2
    r0 = int((cy - mtr.f) / mtr.e) - size // 2
    sub = np.zeros((size, size), np.uint8)
    rs, cs = max(r0, 0), max(c0, 0)
    part = shown[rs:r0 + size, cs:c0 + size]
    sub[rs - r0:rs - r0 + part.shape[0], cs - c0:cs - c0 + part.shape[1]] = part
    rgb = np.full((size, size, 3), 238, np.uint8)       # light basemap stand-in
    for k, col in COLOURS.items():
        rgb[sub == k] = col
    return Image.fromarray(rgb).resize((size * scale, size * scale), Image.NEAREST)


def main():
    src = ROOT / "data/derived/slice2/surface_classes_1.5ft.tif"
    out_dir = ROOT / "data/derived/slice2"
    with rasterio.open(src) as d:
        native = d.read(1); tr = d.transform; crs = d.crs
    to_merc = pyproj.Transformer.from_crs(crs, "EPSG:3857", always_xy=True)
    report = {"synthetic": False, "description": __doc__.strip().splitlines()[0], "source": str(src.relative_to(ROOT)),
              "z_min": Z_MIN, "native_unknown_cells": int((native == vs.UNKNOWN).sum()), "zooms": {}}
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=ROOT / "data/derived") as tmp:
        work = Path(tmp)
        for z in range(12, 18):
            known, u, n, origin, mtr = warp_grids(native, tr, crs, z, work, to_merc)
            A = u > 0
            zr = {"unknown_cells_warped": float(u.sum()), "known_cells_warped": float(n.sum())}
            crops = []
            for t in TREATMENTS:
                shown, paint = render(known, u, n, origin, z, t)
                zr[t] = metrics(u, n, A, paint)
                if z in (14, 16):
                    crops.append((t, crop_image(shown, mtr, to_merc)))
            report["zooms"][str(z)] = zr
            print(z, {t: {k: round(v, 3) for k, v in zr[t].items()} for t in TREATMENTS}, flush=True)
            if crops:
                w, h = crops[0][1].size
                sheet = Image.new("RGB", (w * len(crops) + 10 * (len(crops) - 1), h + 28), "white")
                dr = ImageDraw.Draw(sheet)
                for i, (t, im) in enumerate(crops):
                    sheet.paste(im, (i * (w + 10), 28))
                    dr.text((i * (w + 10) + 4, 6), f"z{z} {t} (390 CSS px wide, shown 2x)", fill="black")
                sheet.save(out_dir / f"unknown_zoom_crops_z{z}.png")
    report["seconds"] = round(time.perf_counter() - t0, 1)
    (out_dir / "unknown_zoom.json").write_text(json.dumps(report, indent=1))
    print("wrote", out_dir / "unknown_zoom.json", report["seconds"], "s")


if __name__ == "__main__":
    main()
