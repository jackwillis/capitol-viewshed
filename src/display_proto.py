"""Display-only prototypes for the combined atlas (#3, #12): coverage-aware rendering and
scale-dependent generalisation, compared with the current tiles in matched viewports.

Nothing here changes an analytical class. Each display pixel gets the fraction of its native
1.5 ft cells in each joint class (computed from the native grid with an area-weighted average,
before any recolouring); treatments differ only in how those fractions are drawn:

  T0 current   most common known class; unknown hatched (z14-15) or filled (z16+)
  T1 coverage  area-weighted colour of the classes in the pixel (antialiased by construction);
               unknown a quiet neutral that becomes a plain fill where it is the majority
  T2 general   fractions box-averaged over 3x3 px, then the largest class drawn, with a
               visible-corridor guard (a pixel keeps "both permit" if >= 25 % of its cells do);
               1 px feathered edges; non-majority unknown as a faint veil

The fraction of a pixel's cells that are unknown is not a probability of visibility.
Writes RGBA tiles for each viewport under web/data/proto/<treatment>/ (gitignored, local only)
and data/derived/display_proto/metrics.json.
"""
import json
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pyproj
import rasterio
from PIL import Image
from rasterio.windows import Window, transform as wtransform

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atlas_tiles as AT  # noqa: E402
import unknown_zoom as UZ  # noqa: E402

ROOT = AT.ROOT
OUT = ROOT / "data/derived/display_proto"
TILES = ROOT / "web/data/proto"
CODES = {1: "both_visible", 2: "terrain_only", 3: "unknown", 5: "inside", 6: "neither", 7: "inconsistent"}
# Viewports: name, zoom, centre lat, lon. Each covers a 1400x900 desktop and a 390x844 phone view.
VIEWS = [("city", 13, 43.0735, -89.3842), ("neighbourhood", 15, 43.0730, -89.3842),
         ("street-capitol", 17, 43.0738, -89.3868), ("street-east-washington", 17, 43.0790, -89.3745),
         ("closest-capitol", 18, 43.0747, -89.3842)]
VIEW_PX = (1400 + 512, 900 + 512)
UNKNOWN_RGB = (0x96, 0x96, 0x96)   # quiet neutral for T1/T2 (not the hatch)
CORRIDOR_GUARD = 0.25
VEIL = 0.45


def hexrgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def colours(reg):
    cs = reg["classSets"]["atlas_joint"]
    col = {}
    for code, key in CODES.items():
        if key == "unknown":
            col[code] = (UNKNOWN_RGB, 0.75)
        else:
            col[code] = (hexrgb(cs[key]["fill"]), cs[key]["opacity"])
    return col


def view_extent(z, lat, lon):
    res = 2 * UZ.ORIGIN / 2 ** z / 256
    cx, cy = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform(lon, lat)
    q = 256 * res
    x0 = np.floor((cx - VIEW_PX[0] / 2 * res + UZ.ORIGIN) / q) * q - UZ.ORIGIN
    x1 = np.ceil((cx + VIEW_PX[0] / 2 * res + UZ.ORIGIN) / q) * q - UZ.ORIGIN
    y1 = UZ.ORIGIN - np.floor((UZ.ORIGIN - (cy + VIEW_PX[1] / 2 * res)) / q) * q
    y0 = UZ.ORIGIN - np.ceil((UZ.ORIGIN - (cy - VIEW_PX[1] / 2 * res)) / q) * q
    return res, (x0, y0, x1, y1)


def warp(src, te, res, method, dst):
    subprocess.run(["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857", "-te", *map(repr, map(float, te)),
                    "-tr", repr(res), repr(res), "-r", method, "-et", "0", "-ot", "Float32", "-wm", "256",
                    "--config", "GDAL_CACHEMAX", "128", str(src), str(dst)], check=True)
    with rasterio.open(dst) as d:
        return np.nan_to_num(d.read())


def fractions(native, tr, crs, te, res, tmp):
    """Per display pixel: fraction of its area in each joint class, and native cells per pixel."""
    inv = pyproj.Transformer.from_crs("EPSG:3857", crs, always_xy=True)
    xs, ys = inv.transform([te[0], te[2], te[0], te[2]], [te[1], te[1], te[3], te[3]])
    c0 = max(int((min(xs) - tr.c) / tr.a) - 40, 0); c1 = min(int((max(xs) - tr.c) / tr.a) + 40, native.shape[1])
    r0 = max(int((tr.f - max(ys)) / -tr.e) - 40, 0); r1 = min(int((tr.f - min(ys)) / -tr.e) + 40, native.shape[0])
    P = 64                                                    # zero padding: outside counts as empty
    sub = np.pad(native[r0:r1, c0:c1], P)
    wtr = wtransform(Window(c0 - P, r0 - P, c1 - c0 + 2 * P, r1 - r0 + 2 * P), tr)
    bands = [(sub == c).astype(np.uint8) for c in CODES]
    src = tmp / "_bands.tif"
    with rasterio.open(src, "w", driver="GTiff", width=sub.shape[1], height=sub.shape[0], count=len(bands),
                       dtype="uint8", crs=crs, transform=wtr, compress="deflate", tiled=True) as o:
        for i, b in enumerate(bands, 1):
            o.write(b, i)
    f = warp(src, te, res, "average", tmp / "_avg.tif")       # fraction of each pixel's area per class
    src.unlink()
    # Native cells per (whole) pixel, by row, as in atlas_tiles.warp_block.
    to_nat = pyproj.Transformer.from_crs("EPSG:3857", crs, always_xy=True)
    h = f.shape[1]
    yc = te[3] - (np.arange(h) + 0.5) * res
    xc = np.full(h, (te[0] + te[2]) / 2)
    xa, ya = to_nat.transform(xc - res / 2, yc - res / 2)
    xb, yb = to_nat.transform(xc + res / 2, yc - res / 2)
    xd, yd = to_nat.transform(xc - res / 2, yc + res / 2)
    cells = np.abs((xb - xa) * (yd - ya) - (yb - ya) * (xd - xa)) / abs(tr.a * tr.e)
    cnt = np.repeat(cells[:, None], f.shape[2], 1).astype(np.float32)
    return f, cnt


def box3(a):
    p = np.pad(a, ((0, 0), (1, 1), (1, 1)), mode="edge")
    h, w = a.shape[1:]
    return sum(p[:, i:i + h, j:j + w] for i in range(3) for j in range(3)) / 9


def compose(weights, col):
    """Premultiplied mix: weights[k] in [0,1] per class (sum <= 1)."""
    rgb = np.zeros(weights.shape[1:] + (3,), np.float32)
    a = np.zeros(weights.shape[1:], np.float32)
    for k, code in enumerate(CODES):
        c, op = col[code]
        w = weights[k] * op
        rgb += w[..., None] * np.array(c, np.float32)
        a += w
    out = np.zeros(weights.shape[1:] + (4,), np.uint8)
    nz = a > 0
    out[nz, :3] = np.clip(rgb[nz] / a[nz, None], 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(a * 255, 0, 255).astype(np.uint8)
    return out


def over(base, rgb, alpha):
    """Source-over of a uniform colour with per-pixel alpha onto an RGBA image."""
    ba = base[..., 3:4] / 255.0
    sa = alpha[..., None]
    oa = sa + ba * (1 - sa)
    oc = (np.array(rgb, np.float32) * sa + base[..., :3] * ba * (1 - sa)) / np.maximum(oa, 1e-6)
    return np.concatenate([np.clip(oc, 0, 255), np.clip(oa * 255, 0, 255)], -1).astype(np.uint8)


def t1(f, col):
    k_u = list(CODES).index(3)
    w = f.copy()
    major = f[k_u] >= 0.5 * f.sum(0).clip(1e-9)
    w[:, major] = 0
    w[k_u, major] = f.sum(0)[major]                 # plain unknown where it is the majority
    return compose(w, col), w


def t2(f, col):
    k_u, k_b = list(CODES).index(3), list(CODES).index(1)
    cov = f.sum(0)
    s = box3(f)
    win = np.argmax(s, 0)
    win[f[k_b] >= CORRIDOR_GUARD * cov.clip(1e-9)] = k_b          # keep narrow visible corridors
    onehot = np.stack([(win == k) for k in range(len(CODES))]).astype(np.float32) * (cov > 0)
    w = box3(onehot) * (box3(cov[None])[0] > 0)                     # 1 px feather at class edges
    w *= (cov / np.maximum(box3(cov[None])[0], 1e-9)).clip(0, 1)[None]  # keep the area edge crisp
    img = compose(w, col)
    veil = np.where(win == k_u, 0, VEIL * s[k_u] / np.maximum(s.sum(0), 1e-9))
    img = over(img, UNKNOWN_RGB, veil * (cov > 0))
    return img, w, veil


def t0(native_paths, te, res, z, tmp):
    known, u, n = AT.warp_block(native_paths, te, res, tmp, AT.plan(AT.memory_budget_mb()))
    px0, py0 = int(round((te[0] + UZ.ORIGIN) / res)), int(round((UZ.ORIGIN - te[3]) / res))
    grid, paint = AT.pattern(known, u, n, (px0, py0), z)
    return grid, paint


def cut_rgba(img, te, res, z, outdir):
    px0, py0 = int(round((te[0] + UZ.ORIGIN) / res)), int(round((UZ.ORIGIN - te[3]) / res))
    n = 0
    for i in range(0, img.shape[0], 256):
        for j in range(0, img.shape[1], 256):
            t = img[i:i + 256, j:j + 256]
            if not t[..., 3].any():
                continue
            p = outdir / str(z) / str((px0 + j) // 256) / f"{(py0 + i) // 256}.png"
            p.parent.mkdir(parents=True, exist_ok=True)
            Image.fromarray(t, "RGBA").save(p, optimize=True)
            n += 1
    return n


def main():
    reg = json.loads((ROOT / "web/layers.json").read_text())
    col = colours(reg)
    d1, dx = ROOT / "data/derived/slice1", ROOT / "data/derived/solid_column"
    t, tr, crs, s1 = AT.load(d1 / "terrain_only_classes_1.5ft.tif", d1 / "manifest.json", "terrain_only_classes_1.5ft.tif")
    s, _, _, s2 = AT.load(dx / "solid_classes_1.5ft.tif", dx / "manifest.json", "solid_classes_1.5ft.tif")
    native = AT.joint(t, s); del t, s
    OUT.mkdir(parents=True, exist_ok=True)
    report = {"sources": [s1, s2], "codes": CODES, "views": {}}
    keys = list(CODES)
    with tempfile.TemporaryDirectory(dir=ROOT / "data/derived") as tmp:
        tmp = Path(tmp)
        paths = AT.write_sources(native, tr, crs, tmp)
        for name, z, lat, lon in VIEWS:
            t0_ = time.perf_counter()
            res, te = view_extent(z, lat, lon)
            f, cnt = fractions(native, tr, crs, te, res, tmp)
            ta = time.perf_counter()
            img1, w1 = t1(f, col)
            img2, w2, veil = t2(f, col)
            g0, paint0 = t0(paths, te, res, z, tmp)
            tb = time.perf_counter()
            for tname, img in (("coverage", img1), ("general", img2)):
                cut_rgba(img, te, res, z, TILES / tname)
            # Metrics, by native area within the viewport.
            nat = {CODES[c]: float((f[k] * cnt).sum()) for k, c in enumerate(keys)}
            ku, kb = keys.index(3), keys.index(1)
            w0 = np.stack([(g0 == c) & ~paint0 for c in keys]).astype(np.float32)
            w0[ku] = paint0                                   # T0: painted stripes/fill count as unknown
            m = {}
            for tname, w, unk_seen in (("current", w0, paint0 | (AT.UZ.neighbours(paint0) & (f[ku] > 0))),
                                       ("coverage", w1, f[ku] >= 0.1 * f.sum(0).clip(1e-9)),
                                       ("general", w2, (np.argmax(box3(f), 0) == ku) | (veil >= 0.1 * VEIL))):
                shown = {CODES[c]: float((w[k] * cnt).sum()) for k, c in enumerate(keys)}
                m[tname] = {
                    "area_shown_over_native": {k: round(shown[k] / nat[k], 3) for k in nat if nat[k] > 50},
                    "unknown_cells_in_pixels_showing_unknown": round(float((f[ku] * cnt)[unk_seen].sum()) / max(nat["unknown"], 1), 3),
                    "visible_cells_drawn_weak": round(float((f[kb] * cnt)[w[kb] < 0.1].sum()) / max(nat["both_visible"], 1), 3),
                }
            m["general"]["unknown_veil_area_over_native"] = round(float((veil / VEIL * cnt).sum()) / max(nat["unknown"], 1), 2)
            report["views"][name] = {"zoom": z, "centre": [lat, lon], "pixels": list(img1.shape[:2][::-1]),
                                     "native_cells": {k: round(v) for k, v in nat.items()}, "metrics": m,
                                     "seconds": {"fractions": round(ta - t0_, 1), "render": round(tb - ta, 1),
                                                 "total": round(time.perf_counter() - t0_, 1)}}
            print(name, json.dumps(report["views"][name]["metrics"]), report["views"][name]["seconds"], flush=True)
    report["peak_memory_mb"] = {"python": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
                                "largest_gdalwarp": round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024)}
    (OUT / "metrics.json").write_text(json.dumps(report, indent=1, allow_nan=False))
    print(report["peak_memory_mb"])


if __name__ == "__main__":
    main()
