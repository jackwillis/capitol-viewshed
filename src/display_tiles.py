"""Display experiment for the surveyed-surface layer: aggregation rules that keep
the scenario-dependent 'unknown' state, and raster tiles checked against the
source classification after reprojection.

1. Aggregation (the same grids feed GeoJSON or tiles): for display cells of
   2..64 native cells, compare
     majority      most common class (ties: unknown, visible, blocked, inside, out of range)
     any_unknown   unknown if any native cell in the block is unknown, else the majority of the rest
     unknown_25    unknown if at least 25% of the block is unknown, else the majority of the rest
   and measure, for the whole area, a downtown window and a boundary band:
   native unknown cells not shown as unknown, known cells shown as unknown, and
   how much of every other class is kept.
2. Tiles: XYZ PNG pyramids, z12-18, every state its own opaque colour.
     gdal2tiles_native   gdal2tiles -r near from the native raster (its own warp and overviews)
     direct_majority     zoom z: the majority grid of 2^(18-z) native cells, warped once onto
     direct_any_unknown  that zoom's pixel grid (gdalwarp -r near -et 0), then cut into tiles
   Each pixel is decoded and compared with the source class at the pixel
   centre, transformed with the raster's own CRS. At z18 every pixel centre is
   also mapped back to the native grid to count native cells that no pixel
   samples. Sizes: RGBA PNG as written and a paletted re-encoding.

Real derived data: outputs stay in data/derived/slice2 (gitignored) until #8.

Run: scripts/in-container.sh python -I src/display_tiles.py
Writes data/derived/slice2/display_tiles_report.json.
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pyproj
import rasterio
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import handoff  # noqa: E402
import viewshed as vs  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
S2 = ROOT / "data/derived/slice2"
WINDOW = (819600.0, 482100.0, 821100.0, 483600.0)   # same downtown window as display2.py
PRIORITY = [vs.UNKNOWN, vs.VISIBLE, vs.BLOCKED, vs.INSIDE, vs.OUT_OF_RANGE]
CLASSES = [vs.VISIBLE, vs.BLOCKED, vs.UNKNOWN, vs.OUT_OF_RANGE, vs.INSIDE]
NAMES = {vs.VISIBLE: "visible", vs.BLOCKED: "blocked", vs.UNKNOWN: "unknown",
         vs.OUT_OF_RANGE: "out_of_range", vs.INSIDE: "inside"}
# Opaque, distinct colours so every pixel decodes to exactly one state.
COLOURS = {vs.VISIBLE: (230, 159, 0), vs.BLOCKED: (86, 86, 120), vs.UNKNOWN: (200, 0, 200),
           vs.OUT_OF_RANGE: (30, 30, 30), vs.INSIDE: (120, 160, 120)}
R = 6378137.0
ORIGIN = np.pi * R


# --- aggregation --------------------------------------------------------------------------------

def block_counts(cls, f):
    """Counts of each class (1..5) in f x f blocks; the grid is padded with 0 (no data)."""
    h, w = -(-cls.shape[0] // f) * f, -(-cls.shape[1] // f) * f
    p = np.zeros((h, w), np.uint8)
    p[:cls.shape[0], :cls.shape[1]] = cls
    b = p.reshape(h // f, f, w // f, f)
    return {k: (b == k).sum(axis=(1, 3), dtype=np.int32) for k in CLASSES}


def aggregate(cls, f, rule):
    cnt = block_counts(cls, f)
    known = [k for k in PRIORITY if k != vs.UNKNOWN]
    order = PRIORITY if rule == "majority" else known
    stack = np.stack([cnt[k] for k in order])
    out = np.asarray(order, np.uint8)[np.argmax(stack, axis=0)]
    total = sum(cnt.values())
    out[total == 0] = 0
    if rule == "any_unknown":
        out[cnt[vs.UNKNOWN] > 0] = vs.UNKNOWN
    elif rule == "unknown_25":
        out[cnt[vs.UNKNOWN] >= 0.25 * total] = vs.UNKNOWN
    # A block with only unknown cells stays unknown under every rule.
    out[(total > 0) & (cnt[vs.UNKNOWN] == total)] = vs.UNKNOWN
    return out


def expand(disp, f, shape):
    return np.repeat(np.repeat(disp, f, axis=0), f, axis=1)[:shape[0], :shape[1]]


def boundary_band(cls, r=2):
    """Native cells within r cells of a different class."""
    band = np.zeros(cls.shape, bool)
    for dr in range(-r, r + 1):
        for dc in range(-r, r + 1):
            if dr == dc == 0:
                continue
            s = np.roll(np.roll(cls, dr, 0), dc, 1)
            band |= s != cls
    return band


def agg_metrics(native, shown, mask=None):
    if mask is not None:
        native, shown = native[mask], shown[mask]
    u = native == vs.UNKNOWN
    su = shown == vs.UNKNOWN
    out = {"native_cells": int(native.size), "native_unknown": int(u.sum()),
           "unknown_hidden_fraction": float((u & ~su).sum() / max(u.sum(), 1)),
           "known_shown_unknown_fraction_of_known": float((~u & su).sum() / max((~u).sum(), 1)),
           "added_unknown_per_native_unknown": float((~u & su).sum() / max(u.sum(), 1)),
           "cells_changed_fraction": float((native != shown).mean())}
    for k in CLASSES:
        m = native == k
        out[f"{NAMES[k]}_kept"] = float((m & (shown == k)).sum() / max(m.sum(), 1))
    return out


# --- tiles ---------------------------------------------------------------------------------------

def write_rgba(path, cls, transform, crs):
    rgba = np.zeros((4,) + cls.shape, np.uint8)
    for k, c in COLOURS.items():
        m = cls == k
        for i in range(3):
            rgba[i][m] = c[i]
        rgba[3][m] = 255
    with rasterio.open(path, "w", driver="GTiff", width=cls.shape[1], height=cls.shape[0], count=4,
                       dtype="uint8", crs=crs, transform=transform, compress="deflate", tiled=True) as o:
        o.write(rgba)


def gdal2tiles(src, out, zooms):
    subprocess.run(["gdal2tiles", "--xyz", "-r", "near", "-z", zooms, "--processes=6", "-w", "none", "-q",
                    str(src), str(out)], check=True)


def direct_tiles(grid, gtr, crs, z, work, outdir, to_merc):
    """Warp a class grid once onto zoom z's Web Mercator pixel grid (nearest,
    exact transforms) and cut it into XYZ tiles. Each pixel then shows the class
    of the grid cell containing its centre."""
    res = 2 * ORIGIN / 2 ** z / 256
    src = work / f"_g{z}.tif"
    write_rgba(src, grid, gtr, crs)
    w, h = grid.shape[1] * gtr.a, grid.shape[0] * -gtr.e
    xs, ys = to_merc.transform([gtr.c, gtr.c + w, gtr.c, gtr.c + w], [gtr.f, gtr.f, gtr.f - h, gtr.f - h])
    t = 256 * res
    x0 = -ORIGIN + np.floor((min(xs) + ORIGIN) / t) * t
    x1 = -ORIGIN + np.ceil((max(xs) + ORIGIN) / t) * t
    y1 = ORIGIN - np.floor((ORIGIN - max(ys)) / t) * t
    y0 = ORIGIN - np.ceil((ORIGIN - min(ys)) / t) * t
    warped = work / f"_m{z}.tif"
    subprocess.run(["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857", "-te", *[repr(float(v)) for v in (x0, y0, x1, y1)],
                    "-tr", repr(res), repr(res), "-r", "near", "-et", "0", "-co", "COMPRESS=DEFLATE",
                    str(src), str(warped)], check=True)
    tmp = work / f"_t{z}"
    gdal2tiles(warped, tmp, f"{z}")
    for q in tmp.rglob("*.png"):
        dst = outdir / q.relative_to(tmp)
        dst.parent.mkdir(parents=True, exist_ok=True)
        q.replace(dst)
    shutil.rmtree(tmp)
    src.unlink()
    warped.unlink()


def pixel_rule_tiles(native, tr, crs, z, work, outdir, to_merc):
    """'Any unknown' applied in the output pixel grid itself: the pixel is
    unknown if any native unknown cell falls in its footprint (gdalwarp -r max
    over an unknown mask), otherwise the most common known class (-r mode with
    unknown as no data). Writes the combined raster's tiles."""
    res = 2 * ORIGIN / 2 ** z / 256
    w, h = native.shape[1] * tr.a, native.shape[0] * -tr.e
    xs, ys = to_merc.transform([tr.c, tr.c + w, tr.c, tr.c + w], [tr.f, tr.f, tr.f - h, tr.f - h])
    t = 256 * res
    te = (-ORIGIN + np.floor((min(xs) + ORIGIN) / t) * t, ORIGIN - np.ceil((ORIGIN - min(ys)) / t) * t,
          -ORIGIN + np.ceil((max(xs) + ORIGIN) / t) * t, ORIGIN - np.floor((ORIGIN - max(ys)) / t) * t)
    known = np.where(native == vs.UNKNOWN, 0, native).astype(np.uint8)
    unk = (native == vs.UNKNOWN).astype(np.uint8)
    paths = {}
    for name, arr, method, nod in (("known", known, "mode", "0"), ("unk", unk, "max", None)):
        src = work / f"_{name}.tif"
        with rasterio.open(src, "w", driver="GTiff", width=arr.shape[1], height=arr.shape[0], count=1,
                           dtype="uint8", crs=crs, transform=tr, compress="deflate", tiled=True,
                           nodata=None if nod is None else 0) as o:
            o.write(arr, 1)
        dst = work / f"_{name}_m.tif"
        subprocess.run(["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857", "-te", *[repr(float(v)) for v in te],
                        "-tr", repr(res), repr(res), "-r", method, "-et", "0", str(src), str(dst)], check=True)
        paths[name] = dst
        src.unlink()
    with rasterio.open(paths["known"]) as d:
        k = d.read(1); mtr = d.transform
    with rasterio.open(paths["unk"]) as d:
        u = d.read(1)
    comb = np.where(u > 0, vs.UNKNOWN, k).astype(np.uint8)
    for p_ in paths.values():
        p_.unlink()
    g = work / f"_pix{z}.tif"
    write_rgba(g, comb, mtr, "EPSG:3857")
    tmp = work / f"_t{z}"
    gdal2tiles(g, tmp, f"{z}")
    for q in tmp.rglob("*.png"):
        dst = outdir / q.relative_to(tmp)
        dst.parent.mkdir(parents=True, exist_ok=True)
        q.replace(dst)
    shutil.rmtree(tmp)
    g.unlink()


def decode_pyramid(root):
    """{z: {(x, y): class array}} plus byte sizes, RGBA and paletted."""
    lut = {c: k for k, c in COLOURS.items()}
    tiles, size = {}, {}
    for p in root.rglob("*.png"):
        z, x, y = int(p.parts[-3]), int(p.parts[-2]), int(p.stem)
        a = np.asarray(Image.open(p).convert("RGBA"))
        c = np.zeros(a.shape[:2], np.uint8)
        opaque = a[..., 3] == 255
        partial = (a[..., 3] > 0) & ~opaque
        for col, k in lut.items():
            c[opaque & (a[..., 0] == col[0]) & (a[..., 1] == col[1]) & (a[..., 2] == col[2])] = k
        undecoded = int((opaque & (c == 0)).sum()) + int(partial.sum())
        tiles.setdefault(z, {})[(x, y)] = c
        pal = Image.fromarray(c, "P")
        palette = [0, 0, 0] + sum((list(COLOURS[k]) for k in sorted(COLOURS)), [])
        pal.putpalette(palette)
        buf = io.BytesIO()
        pal.save(buf, "PNG", optimize=True, transparency=0)
        s = size.setdefault(z, {"tiles": 0, "rgba_bytes": 0, "paletted_bytes": 0, "undecoded_pixels": 0})
        s["tiles"] += 1
        s["rgba_bytes"] += p.stat().st_size
        s["paletted_bytes"] += buf.tell()
        s["undecoded_pixels"] += undecoded
    return tiles, size


def pixel_centres(z, x, y):
    res = 2 * ORIGIN / 2 ** z / 256
    j, i = np.meshgrid(np.arange(256), np.arange(256))
    mx = -ORIGIN + (x * 256 + j + 0.5) * res
    my = ORIGIN - (y * 256 + i + 0.5) * res
    return mx, my


def lookup(grid, transform, X, Y):
    c = np.floor((X - transform.c) / transform.a).astype(np.int64)
    r = np.floor((Y - transform.f) / transform.e).astype(np.int64)
    ok = (r >= 0) & (r < grid.shape[0]) & (c >= 0) & (c < grid.shape[1])
    out = np.zeros(X.shape, np.uint8)
    out[ok] = grid[r[ok], c[ok]]
    return out, r, c, ok


def pixel_check(tiles, z, ref, ref_tr, to_src):
    agree = disagree = n = 0
    conf = {}
    for (x, y), c in tiles[z].items():
        mx, my = pixel_centres(z, x, y)
        X, Y = to_src.transform(mx, my)
        want, *_ = lookup(ref, ref_tr, np.asarray(X), np.asarray(Y))
        m = c > 0
        n += int(m.sum())
        agree += int((m & (c == want)).sum())
        bad = m & (c != want)
        disagree += int(bad.sum())
        for a, b in zip(want[bad], c[bad]):
            key = f"{NAMES.get(int(a), 'none')}->{NAMES[int(b)]}"
            conf[key] = conf.get(key, 0) + 1
        shown_none = (~m) & (want > 0)
        if shown_none.any():
            conf["source_class->transparent"] = conf.get("source_class->transparent", 0) + int(shown_none.sum())
    return {"pixels": n, "agree_fraction": agree / max(n, 1), "disagree": disagree,
            "confusions_top": dict(sorted(conf.items(), key=lambda kv: -kv[1])[:8])}


def native_seen_at_z18(tiles, native, tr, to_src):
    hits = np.zeros(native.size, np.uint32)
    for (x, y), c in tiles[18].items():
        mx, my = pixel_centres(18, x, y)
        X, Y = to_src.transform(mx, my)
        _, r, cc, ok = lookup(native, tr, np.asarray(X), np.asarray(Y))
        ok &= c > 0
        hits += np.bincount(r[ok] * native.shape[1] + cc[ok], minlength=native.size).astype(np.uint32)
    hits = hits.reshape(native.shape)
    out = {"native_cells_with_no_pixel_centre": float((hits == 0).mean()),
           "native_cells_with_two_or_more": float((hits >= 2).mean())}
    for k in CLASSES:
        m = native == k
        out[f"{NAMES[k]}_cells_unsampled"] = float(((hits == 0) & m).sum() / max(m.sum(), 1))
    return out


def unknown_as_seen(tiles, z, native, tr, to_merc, rng, n_known=2_000_000):
    """For native unknown cells, and a sample of known cells, the class of the
    pixel that contains the cell centre at zoom z."""
    rr, cc = np.nonzero(native == vs.UNKNOWN)
    kr = rng.integers(0, native.shape[0], n_known)
    kc = rng.integers(0, native.shape[1], n_known)
    keep = native[kr, kc] != vs.UNKNOWN
    kr, kc = kr[keep], kc[keep]
    out = {}
    for name, (r, c) in (("unknown", (rr, cc)), ("known", (kr, kc))):
        X = tr.c + (c + 0.5) * tr.a
        Y = tr.f + (r + 0.5) * tr.e
        mx, my = to_merc.transform(X, Y)
        res = 2 * ORIGIN / 2 ** z / 256
        px = np.floor((np.asarray(mx) + ORIGIN) / res).astype(np.int64)
        py = np.floor((ORIGIN - np.asarray(my)) / res).astype(np.int64)
        tx, ty, j, i = px // 256, py // 256, px % 256, py % 256
        shown = np.zeros(px.size, np.uint8)
        key = tx * 1_000_000 + ty
        order = np.argsort(key, kind="stable")
        uk, start = np.unique(key[order], return_index=True)
        end = np.append(start[1:], order.size)
        for k_, s_, e_ in zip(uk, start, end):
            t = tiles[z].get((int(k_ // 1_000_000), int(k_ % 1_000_000)))
            if t is None:
                continue
            m = order[s_:e_]
            shown[m] = t[i[m], j[m]]
        if name == "unknown":
            out["unknown_hidden_fraction"] = float((shown != vs.UNKNOWN).mean())
        else:
            out["known_shown_unknown_fraction_of_known"] = float((shown == vs.UNKNOWN).mean())
            nat = native[r, c]
            for k in CLASSES:
                if k == vs.UNKNOWN:
                    continue
                m = nat == k
                out[f"{NAMES[k]}_kept"] = float((shown[m] == k).mean()) if m.any() else None
    return out


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--pipelines", default="gdal2tiles_native,direct_majority,direct_any_unknown,pixel_any_unknown")
    ap.add_argument("--skip-aggregation", action="store_true")
    args = ap.parse_args()
    want = set(args.pipelines.split(","))
    t_all = time.perf_counter()
    src_sha = handoff.require_listed(S2 / "manifest.json", "surface_classes_1.5ft.tif")   # stale-read guard (#4)
    with rasterio.open(S2 / "surface_classes_1.5ft.tif") as d:
        native = d.read(1)
        tr, crs = d.transform, d.crs
    rng = np.random.default_rng(20261222)
    report = {"synthetic": False, "description": __doc__.strip().splitlines()[0],
              "source": "data/derived/slice2/surface_classes_1.5ft.tif", "source_sha256": src_sha,
              "zoom_to_display_cell": {z: 1.5 * 2 ** (18 - z) for z in range(12, 19)}}

    old = S2 / "display_tiles_report.json"
    if old.exists():
        prev = json.loads(old.read_text())
        report.update({k: v for k, v in prev.items() if k not in report})
    # 1. aggregation
    t0 = time.perf_counter()
    if not args.skip_aggregation:
        aggregation_study(native, tr, report)
        report["aggregation_seconds"] = round(time.perf_counter() - t0, 1)

    # 2. tiles
    tile_study(native, tr, crs, rng, report, want)
    report["native_class_raster_bytes"] = (S2 / "surface_classes_1.5ft.tif").stat().st_size
    report["seconds_last_run"] = round(time.perf_counter() - t_all, 1)
    (S2 / "display_tiles_report.json").write_text(json.dumps(report, indent=1))
    print(f"wrote {S2 / 'display_tiles_report.json'} in {report['seconds_last_run']} s")


def aggregation_study(native, tr, report):
    band = boundary_band(native)
    win = rasterio.windows.from_bounds(*WINDOW, tr).round_offsets().round_lengths()
    wmask = np.zeros(native.shape, bool)
    wmask[int(win.row_off):int(win.row_off + win.height), int(win.col_off):int(win.col_off + win.width)] = True
    report["boundary_band"] = {"definition": "native cells within 2 cells (3 ft) of a different class",
                               "fraction_of_cells": float(band.mean()),
                               "unknown_cells_in_band": float(band[native == vs.UNKNOWN].mean())}
    agg = {}
    for f in (2, 4, 8, 16, 32, 64):
        for rule in ("majority", "any_unknown", "unknown_25"):
            shown = expand(aggregate(native, f, rule), f, native.shape)
            agg[f"{rule}@{1.5 * f:g}ft"] = {"all": agg_metrics(native, shown),
                                            "window": agg_metrics(native, shown, wmask),
                                            "boundary_band": agg_metrics(native, shown, band)}
        print(f"  aggregation {1.5 * f:g} ft: " + ", ".join(
            f"{rule} hides {agg[f'{rule}@{1.5 * f:g}ft']['all']['unknown_hidden_fraction']:.0%} / adds "
            f"{agg[f'{rule}@{1.5 * f:g}ft']['all']['added_unknown_per_native_unknown']:.2f}x"
            for rule in ("majority", "any_unknown", "unknown_25")), flush=True)
    report["aggregation"] = agg


def tile_study(native, tr, crs, rng, report, want):
    work = S2 / "_tile_experiment"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir()
    to_src = pyproj.Transformer.from_crs("EPSG:3857", crs, always_xy=True)
    to_merc = pyproj.Transformer.from_crs(crs, "EPSG:3857", always_xy=True)
    reg = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:7599", always_xy=True)
    # How far apart are the GeoTIFF's CRS and the EPSG registry definition here?
    cx, cy = to_merc.transform(np.array([tr.c, tr.c + 7500 * 1.5]), np.array([tr.f, tr.f - 7500 * 1.5]))
    a1 = np.array(to_src.transform(cx, cy)); a2 = np.array(reg.transform(cx, cy))
    report["crs_definition_difference_ft"] = float(np.abs(a1 - a2).max())
    pyramids, grids = {}, {}
    if "gdal2tiles_native" in want:
        t0 = time.perf_counter()
        src = work / "native_rgba.tif"
        write_rgba(src, native, tr, crs)
        gdal2tiles(src, work / "gdal2tiles_native", "12-18")
        pyramids["gdal2tiles_native"] = {"build_seconds": round(time.perf_counter() - t0, 1),
                                         "how": "gdal2tiles -r near -z 12-18 from the native raster"}
    if "pixel_any_unknown" in want:
        t0 = time.perf_counter()
        for z in range(12, 18):
            pixel_rule_tiles(native, tr, crs, z, work, work / "pixel_any_unknown", to_merc)
        direct_tiles(native, tr, crs, 18, work, work / "pixel_any_unknown", to_merc)
        pyramids["pixel_any_unknown"] = {
            "build_seconds": round(time.perf_counter() - t0, 1),
            "how": "z18: native warped once (nearest, -et 0). z12-17: per output pixel, unknown if any native "
                   "unknown cell is in its footprint (gdalwarp -r max on an unknown mask), else the most common "
                   "known class (-r mode, unknown as no data)"}
    for rule in ("majority", "any_unknown"):
        if f"direct_{rule}" not in want:
            continue
        t0 = time.perf_counter()
        for z in range(12, 19):
            f = 2 ** (18 - z)
            g = native if f == 1 else aggregate(native, f, rule)
            grids[(rule, z)] = (g, tr * tr.scale(f, f))
            direct_tiles(g, grids[(rule, z)][1], crs, z, work, work / f"direct_{rule}", to_merc)
        pyramids[f"direct_{rule}"] = {"build_seconds": round(time.perf_counter() - t0, 1),
                                      "how": f"zoom z: the {rule} grid of 2^(18-z) native cells, warped once "
                                             "onto that zoom's pixel grid (gdalwarp -r near -et 0), then cut by gdal2tiles"}
    for name in pyramids:
        t0 = time.perf_counter()
        tiles, size = decode_pyramid(work / name)
        rec = pyramids[name]
        rec["per_zoom"] = {}
        for z in range(12, 19):
            if name.startswith("direct_"):
                ref, ref_tr = grids[(name[7:], z)]
            else:
                ref, ref_tr = native, tr
            zr = {**size[z], "pixel_vs_reference_at_centre": pixel_check(tiles, z, ref, ref_tr, to_src),
                  "as_seen": unknown_as_seen(tiles, z, native, tr, to_merc, rng)}
            if name.startswith("pixel_") and z < 18:
                zr["pixel_vs_reference_at_centre"]["note"] = (
                    "reference here is the native class at the pixel centre; the rule is a footprint "
                    "rule, so disagreement is expected and is not a sampling error")
            if name.startswith("direct_") and z < 18:
                zr["pixel_vs_native_at_centre"] = pixel_check(tiles, z, native, tr, to_src)
            rec["per_zoom"][z] = zr
            print(f"  {name} z{z}: {zr['tiles']} tiles, {zr['rgba_bytes']/1e6:.2f} MB RGBA, "
                  f"{zr['paletted_bytes']/1e6:.2f} MB paletted; pixel agrees with its reference "
                  f"{zr['pixel_vs_reference_at_centre']['agree_fraction']:.4%}; unknown hidden "
                  f"{zr['as_seen']['unknown_hidden_fraction']:.0%}, known shown unknown "
                  f"{zr['as_seen']['known_shown_unknown_fraction_of_known']:.2%}", flush=True)
        rec["z18_native_sampling"] = native_seen_at_z18(tiles, native, tr, to_src)
        rec["totals"] = {"tiles": sum(v["tiles"] for v in rec["per_zoom"].values()),
                         "rgba_bytes": sum(v["rgba_bytes"] for v in rec["per_zoom"].values()),
                         "paletted_bytes": sum(v["paletted_bytes"] for v in rec["per_zoom"].values())}
        rec["check_seconds"] = round(time.perf_counter() - t0, 1)
        print(f"  {name}: z18 sampling {rec['z18_native_sampling']}; totals {rec['totals']}", flush=True)
    report.setdefault("tiles", {}).update(pyramids)
    shutil.rmtree(work)


if __name__ == "__main__":
    main()
