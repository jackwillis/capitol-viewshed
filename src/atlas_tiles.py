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

Unknown is a quiet stone tint over the pixel's most common known class (Jack's
23 Dec 2026 choice; docs/palette-review.md, "U6"). From z14 its strength grows
with the share of the pixel's cells that are unknown, full from a quarter. At
z12-13 only pixels at least half unknown are tinted (full strength): small gaps
wait for z14, but a mostly-unknown pixel is never left uncoloured, where it
would read as line of sight. The share is a drawing weight, not a probability.

Run: scripts/in-container.sh python -I src/atlas_tiles.py [--layers id,id]
Writes web/data/tiles/<id>/ and web/data/<id>.meta.json (local only until #8).
"""

from __future__ import annotations

import argparse
import resource
import subprocess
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
STONE_MIN_ZOOM = 14           # graded stone from here; below, only majority-unknown pixels (see docstring)
FULL_SHARE = 0.25              # z14+: full strength where >= this share of the pixel is unknown
CITY_SHARE = 0.5               # z12-13: tinted only where >= this share is unknown
LEVELS = 8                     # strength steps in the tile palette
STONE0 = 16                    # palette index of (known 0, level 1); 16 + known * LEVELS + level - 1
VISIBLE_MARK = 0.25            # a mark at >= 25 % strength counts as showing unknown (metrics)
BLOCK = 2048                   # px per block side (8 tiles): bounds memory at every zoom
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


def strength(u, n, z):
    """Stone strength in [0, 1] per pixel from its unknown (u) and other (n) native cell counts."""
    share = u / np.maximum(u + n, 1e-9)
    if z < STONE_MIN_ZOOM:
        return (share >= CITY_SHARE).astype(np.float32)
    return np.clip(share / FULL_SHARE, 0, 1).astype(np.float32)


def pattern(known, u, n, origin, z):
    """Palette index per pixel, and the mask of pixels visibly drawn as unknown. (origin: unused,
    kept for callers; the stone tint has no pattern phase.)"""
    lev = np.rint(strength(u, n, z) * LEVELS).astype(np.uint8)
    shown = known.copy()
    m = lev > 0
    shown[m] = STONE0 + known[m] * LEVELS + lev[m] - 1
    return shown, lev >= VISIBLE_MARK * LEVELS


PAD = 128                      # zero-valued cells around the sources: averages then include empty space


def memory_budget_mb(fixed=None):
    """Memory this run may use: a share of what is free now (or the container limit if lower)."""
    if fixed:
        return fixed
    avail = None
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemAvailable:"):
                avail = int(line.split()[1]) / 1024
    except OSError:
        pass
    for limit in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            v = open(limit).read().strip()
            if v != "max":
                avail = min(avail or 1e12, int(v) / 2 ** 20)
        except (OSError, ValueError):
            pass
    return max(256, 0.5 * (avail or 2048))


def plan(budget_mb):
    """Block side and GDAL limits for a budget, from what is resident now plus measured costs per
    block pixel (23 Dec, z18, 4096 px block): Python ~42 B, gdalwarp -r average ~75 B (-wm 256)."""
    try:
        rss_mb = int(open("/proc/self/statm").read().split()[1]) * resource.getpagesize() / 2 ** 20
    except OSError:
        rss_mb = 700
    gdal_mb = int(min(256, max(32, budget_mb / 8)))
    per_px = 48 + 80
    side = int((max(budget_mb - rss_mb, 64) * 2 ** 20 / per_px) ** 0.5) // 256 * 256
    return {"block_px": int(min(max(side, 256), 4096)), "gdal_cache_mb": gdal_mb, "warp_mb": gdal_mb,
            "budget_mb": round(budget_mb), "resident_mb": round(rss_mb)}


def write_sources(native, tr, crs, work):
    """The per-cell inputs to every zoom's warp, written once per layer and padded with zeros."""
    unk = native == vs.UNKNOWN
    ptr = tr * rasterio.Affine.translation(-PAD, -PAD)
    pad = lambda a: np.pad(a, PAD)  # noqa: E731
    paths = {"known": work / "_known.tif", "un": work / "_un.tif"}
    kw = dict(driver="GTiff", width=native.shape[1] + 2 * PAD, height=native.shape[0] + 2 * PAD, dtype="uint8",
              crs=crs, transform=ptr, compress="deflate", tiled=True)
    with rasterio.open(paths["known"], "w", count=1, nodata=0, **kw) as o:
        o.write(pad(np.where(unk, 0, native).astype(np.uint8)), 1)
    with rasterio.open(paths["un"], "w", count=2, **kw) as o:      # no nodata: padding counts as empty
        o.write(pad(unk.astype(np.uint8)), 1)
        o.write(pad(((native > 0) & ~unk).astype(np.uint8)), 2)
    paths["crs"], paths["cell_area"] = crs, abs(tr.a * tr.e)
    return paths


def warp_block(paths, te, res, work, limits=None):
    """known (mode) and u, n (native cells per pixel) on one block of zoom z's pixel grid.

    u and n come from an area-weighted average over the zero-padded sources, times each
    pixel's area in native cells: the same counts as -r sum, which needs ~40x the memory."""
    limits = limits or {"gdal_cache_mb": 128, "warp_mb": 128}
    common = ["-q", "-overwrite", "-t_srs", "EPSG:3857", "-te", *[repr(float(v)) for v in te],
              "-tr", repr(res), repr(res), "-et", "0", "-wm", str(limits["warp_mb"]),
              "--config", "GDAL_CACHEMAX", str(limits["gdal_cache_mb"])]
    out = {}
    for name, extra in (("known", ["-r", "mode", "-dstnodata", "0"]), ("un", ["-r", "average", "-ot", "Float32"])):
        dst = work / f"_{name}_m.tif"
        subprocess.run(["gdalwarp", *common, *extra, str(paths[name]), str(dst)], check=True)
        with rasterio.open(dst) as d:
            out[name] = d.read()
        dst.unlink()
    # Native cells per pixel, row by row (Mercator pixel area in the native CRS varies with latitude).
    to_nat = pyproj.Transformer.from_crs("EPSG:3857", paths["crs"], always_xy=True)
    h = out["un"].shape[1]
    yc = te[3] - (np.arange(h) + 0.5) * res
    xc = np.full(h, (te[0] + te[2]) / 2)
    xa, ya = to_nat.transform(xc - res / 2, yc - res / 2)
    xb, yb = to_nat.transform(xc + res / 2, yc - res / 2)
    xd, yd = to_nat.transform(xc - res / 2, yc + res / 2)
    cells = np.abs((xb - xa) * (yd - ya) - (yb - ya) * (xd - xa)) / paths["cell_area"]
    un = np.nan_to_num(out["un"]) * cells[None, :, None].astype(np.float32)
    return out["known"][0], un[0], un[1]


def zoom_grid(shape, tr, to_merc, z):
    """Zoom z's tile-aligned pixel grid over the raster: res, top-left, size and pixel origin."""
    res = 2 * UZ.ORIGIN / 2 ** z / 256
    w, h = shape[1] * tr.a, shape[0] * -tr.e
    xs, ys = to_merc.transform([tr.c, tr.c + w, tr.c, tr.c + w], [tr.f, tr.f, tr.f - h, tr.f - h])
    q = res * 256
    x0 = -UZ.ORIGIN + np.floor((min(xs) + UZ.ORIGIN) / q) * q
    y1 = UZ.ORIGIN - np.floor((UZ.ORIGIN - max(ys)) / q) * q
    W = int(round((-UZ.ORIGIN + np.ceil((max(xs) + UZ.ORIGIN) / q) * q - x0) / res))
    H = int(round((y1 - (UZ.ORIGIN - np.ceil((UZ.ORIGIN - min(ys)) / q) * q)) / res))
    px0, py0 = int(round((x0 + UZ.ORIGIN) / res)), int(round((UZ.ORIGIN - y1) / res))
    return res, x0, y1, W, H, px0, py0


class Progress:
    """One bar over the whole run, weighted by pixels: in place on a terminal, a line per step in a log."""

    def __init__(self, total_px, label):
        self.total, self.done, self.t0, self.label = max(total_px, 1), 0, time.perf_counter(), label
        self.tty = sys.stdout.isatty()

    def step(self, px, note):
        self.done += px
        f = self.done / self.total
        el = time.perf_counter() - self.t0
        eta = el / f - el if f > 0 else 0
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
        bar = "#" * int(30 * f) + "-" * (30 - int(30 * f))
        line = (f"{self.label} [{bar}] {100 * f:5.1f}%  {note}  elapsed {el / 60:4.1f} min  "
                f"eta {eta / 60:4.1f} min  python peak {rss:.0f} MB")
        print(("\r" + line) if self.tty else line, end="" if self.tty else "\n", flush=True)

    def close(self):
        if self.tty:
            print(flush=True)


def build_zoom(paths, shape, tr, to_merc, z, keys, pal, outdir, work, block=BLOCK, limits=None, progress=None):
    """Tiles and display metrics for one zoom, a block at a time (1 px halo for neighbour tests)."""
    res, x0, y1, W, H, px0, py0 = zoom_grid(shape, tr, to_merc, z)
    nblocks = -(-W // block) * -(-H // block)
    k = 0
    acc = {k: 0.0 for k in ("U", "N", "u_unmarked", "n_paint", "n_marked", "A", "speck", "paint_area")}
    shown_area = {code: 0.0 for code in keys}
    tiles = size = 0
    for by in range(0, H, block):
        for bx in range(0, W, block):
            bw, bh = min(block, W - bx), min(block, H - by)
            te = (x0 + (bx - 1) * res, y1 - (by + bh + 1) * res, x0 + (bx + bw + 1) * res, y1 - (by - 1) * res)
            known, u, n = warp_block(paths, te, res, work, limits)
            grid, paint = pattern(known, u, n, (px0 + bx - 1, py0 + by - 1), z)
            A = u > 0
            marked = paint | (A & UZ.neighbours(paint))
            speck = A & ~UZ.neighbours(A)
            I = (slice(1, 1 + bh), slice(1, 1 + bw))
            u, n, A, paint, marked, speck, grid, kn = u[I], n[I], A[I], paint[I], marked[I], speck[I], grid[I], known[I]
            area = u + n
            acc["U"] += float(u.sum()); acc["N"] += float(n.sum())
            acc["u_unmarked"] += float(u[~marked].sum()); acc["n_paint"] += float(n[paint].sum())
            acc["n_marked"] += float(n[marked].sum()); acc["A"] += int(A.sum()); acc["speck"] += int(speck.sum())
            acc["paint_area"] += float(area[paint].sum())
            for code in keys:
                shown_area[code] += float(area[(kn == code) & ~paint].sum())
            t, b = cut(grid, (px0 + bx, py0 + by), z, pal, outdir)
            tiles += t; size += b
            k += 1
            if progress:
                progress.step(bw * bh, f"z{z} block {k}/{nblocks} ({block} px), {tiles} tiles")
    m = {"unknown_not_marked": acc["u_unmarked"] / acc["U"] if acc["U"] > 0 else None,
         "known_painted_unknown": acc["n_paint"] / acc["N"],
         "known_inside_marked_pixels": acc["n_marked"] / acc["N"],
         "pixels_with_unknown": int(acc["A"]),
         "speckle_share_of_unknown_pixels": acc["speck"] / max(acc["A"], 1)}
    return m, shown_area, acc["paint_area"], tiles, size, (W, H)


def palette(class_set, keys):
    pal = [(0, 0, 0, 0)] * 256
    for code, key in keys.items():
        c = class_set.get(key)
        if c and key not in ("out_of_range", "unknown"):
            pal[code] = hex_rgba(c["fill"], c["opacity"])
    u = class_set["unknown"]
    st = hex_rgba(u["fill"], u["opacity"])
    for k in range(8):                                  # stone over each known class (0: none)
        kr, kg, kb, ka = pal[k] if k in keys else (0, 0, 0, 0)
        for lev in range(1, LEVELS + 1):
            sa = st[3] / 255 * lev / LEVELS
            ka_ = ka / 255
            oa = sa + ka_ * (1 - sa)
            rgb = [round((c * sa + d * ka_ * (1 - sa)) / oa) for c, d in zip(st[:3], (kr, kg, kb))]
            pal[STONE0 + k * LEVELS + lev - 1] = (*rgb, round(oa * 255))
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
    ap.add_argument("--zooms", default="", help="comma-separated zooms to rebuild (default: all)")
    ap.add_argument("--block", type=int, default=0, help="fixed block side in px, multiple of 256 (default: adaptive)")
    ap.add_argument("--memory-mb", type=float, default=0, help="memory budget (default: half of what is free)")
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
        zooms = [int(z) for z in a.zooms.split(",")] if a.zooms else list(ZOOMS)
        meta_path = a.web_data / f"{lid}.meta.json"
        per_zoom = {}
        if a.zooms and meta_path.exists():          # partial rebuild: keep the other zooms' records
            per_zoom = json.loads(meta_path.read_text())["display"]["per_zoom"]
        for z in zooms:
            shutil.rmtree(out / str(z), ignore_errors=True)
        if not a.zooms and out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True, exist_ok=True)
        to_merc = pyproj.Transformer.from_crs(crs, "EPSG:3857", always_xy=True)
        native_cells = {code: int((native == code).sum()) for code in keys}
        t0 = time.perf_counter()
        total_px = sum(g[3] * g[4] for g in (zoom_grid(native.shape, tr, to_merc, z) for z in zooms))
        prog = Progress(total_px, lid)
        plans = {}
        with tempfile.TemporaryDirectory(dir=ROOT / "data/derived") as tmp:
            paths = write_sources(native, tr, crs, Path(tmp))
            for z in zooms:
                tz = time.perf_counter()
                # Adaptive: block size and GDAL limits from the memory free at the start of each zoom.
                limits = plan(memory_budget_mb(a.memory_mb))
                if a.block:
                    limits["block_px"] = a.block
                plans[str(z)] = limits
                if not prog.tty:
                    print(f"{lid} z{z}: budget {limits['budget_mb']} MB -> block {limits['block_px']} px, "
                          f"gdal cache/warp {limits['gdal_cache_mb']} MB", flush=True)
                m, shown_area, paint_area, tiles, size, wh = build_zoom(
                    paths, native.shape, tr, to_merc, z, keys, pal, out, Path(tmp),
                    block=limits["block_px"], limits=limits, progress=prog)
                # Class fidelity, by area: native cells under pixels shown as each class, over that
                # class's native cells (1 = exact; >1 exaggerated; <1 lost to other classes).
                fid = {keys[c]: round(shown_area[c] / native_cells[c], 3) for c in keys
                       if native_cells[c] and keys[c] not in ("unknown", "out_of_range")}
                fid["unknown"] = round(paint_area / max(native_cells.get(vs.UNKNOWN, 0), 1), 2)
                m["shown_area_over_native_area"] = fid
                treat = "stone, majority unknown only" if z < STONE_MIN_ZOOM else "stone, graded by share"
                per_zoom[str(z)] = {"treatment": treat, **m, "tiles": tiles, "bytes": size,
                                    "pixels": list(wh), "seconds": round(time.perf_counter() - tz, 1)}
                if not prog.tty:
                    print(f"{lid} z{z} done: {treat}, {tiles} tiles, {per_zoom[str(z)]['seconds']} s", flush=True)
        prog.close()
        peak = {"self_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
                "largest_gdalwarp_mb": round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024),
                "plans": plans}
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
                "display": {"tiles": f"z{min(ZOOMS)}-z{max(ZOOMS)} built per zoom from native classes, "
                                     "in blocks sized from free memory (see peak_memory.plans)",
                            "unknown": f"stone tint over the most common known class; below z{STONE_MIN_ZOOM} only "
                                       f"pixels at least {CITY_SHARE:.0%} unknown, at full strength; from "
                                       f"z{STONE_MIN_ZOOM} strength = unknown share / {FULL_SHARE} (capped at 1), in "
                                       f"{LEVELS} steps; a pixel counts as marked at >= {VISIBLE_MARK:.0%} strength; "
                                       f"the share is a drawing weight, not a probability",
                            "per_zoom": dict(sorted(per_zoom.items(), key=lambda kv: int(kv[0]))),
                            "seconds_this_run": round(time.perf_counter() - t0, 1), "peak_memory": peak},
                "text_summary": summary(lid, land_counts, int(land.sum()))}
        (a.web_data / f"{lid}.meta.json").write_text(json.dumps(meta, indent=1, allow_nan=False))  # browsers reject NaN
        print(lid, {k: v for k, v in land_counts.items() if v}, f"{sum(v['bytes'] for v in per_zoom.values()) / 1e6:.1f} MB",
              f"{meta['display']['seconds_this_run']} s", peak, flush=True)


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
