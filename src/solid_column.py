"""GDAL's surface viewshed against an exact solid-column reading, on the real grids.

Every cell of the 'gaps filled' 2024 surveyed surface is read as a solid
square column. For one sight line, the exact test walks every cell whose square
the line's plan crosses (all grid-line crossings, not samples) and asks whether
the line passes below that column's top anywhere over its chord. The sight
line plus the curvature drop is a convex quadratic in the line parameter, so
its minimum over each chord is exact. The observer's own cell and the target's
own cell are not obstacles. This is a *different modelled answer* from GDAL's,
not field truth: real trees are porous in leaf-off, and a highest-return
column is an extrusion of whatever was highest in the cell.

Two samples, both kept with their own denominators:
  primary   the stratified land sample of validate_land.py (GDAL class x
            distance band, 250 each), re-read exactly;
  extra     a larger draw of GDAL 'line of sight' land cells only, by distance
            band, to characterise disagreements by angle, obstacle size and
            obstacle type with more cases. Its own seed; its own counts.

Run: scripts/in-container.sh python -I src/solid_column.py
Writes data/derived/slice2/solid_column.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import rasterio

sys.path.insert(0, str(Path(__file__).resolve().parent))
import terrain_los as tl  # noqa: E402
import viewshed as vs  # noqa: E402
from validate_land import BANDS, wilson  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def exact_line(top, ground, tr, tx, ty, tz, ox, oy, eye, cc, unit_m=tl.US_FT_M):
    """Exact solid-column line test over a grid. Returns a dict, or None if the
    observer has no ground value.

    top: column tops (2-D); ground: the bare-earth DEM the observer stands on.
    tr: affine (north-up). The line runs from the target (t=0) to the eye
    (t=1); a column blocks if top > line(t) + drop(t*d) somewhere on its chord.
    """
    cell = tr.a
    west, north = tr.c, tr.f
    h, w = top.shape
    dx, dy = ox - tx, oy - ty
    d = math.hypot(dx, dy)
    oc, orow = int((ox - west) // cell), int((north - oy) // cell)
    tc, trow = int((tx - west) // cell), int((north - ty) // cell)
    g = float(ground[orow, oc])
    if not np.isfinite(g):
        return None
    k = cc / (2.0 * tl.GRS80_A_M / unit_m) * d * d           # drop(t*d) = k t^2
    zo = g - k + eye                                          # eye, on the curvature-lowered ground
    a, b = zo - tz, k                                         # f(t) = tz + a t + b t^2
    ts = [np.array([0.0, 1.0])]
    for p0, dp in ((tx - west, dx), (north - ty, -dy)):        # x lines, then y lines (row space)
        if dp != 0:
            lo, hi = sorted((p0, p0 + dp))
            ks = np.arange(math.floor(lo / cell) + 1, math.ceil(hi / cell)) * cell
            ts.append((ks - p0) / dp)
    t = np.unique(np.concatenate(ts))
    t = t[(t >= 0) & (t <= 1)]
    ta, tb = t[:-1], t[1:]
    keep = tb > ta
    ta, tb = ta[keep], tb[keep]
    tm = 0.5 * (ta + tb)
    cols = np.floor((tx + tm * dx - west) / cell).astype(int)
    rows = np.floor((north - (ty + tm * dy)) / cell).astype(int)
    keep = ~(((cols == oc) & (rows == orow)) | ((cols == tc) & (rows == trow)))
    ta, tb, cols, rows = ta[keep], tb[keep], cols[keep], rows[keep]
    tv = np.clip(-a / (2 * b), ta, tb) if b > 0 else ta       # vertex of the convex quadratic
    f = lambda x: tz + a * x + b * x * x                      # noqa: E731
    fmin = np.minimum(np.minimum(f(ta), f(tb)), f(tv))
    z = top[rows, cols].astype(float)
    depth = z - fmin                                          # > 0: the line passes below the top
    hit = np.isfinite(z) & (depth > 0)
    # Eye height above ground that clears every column: at each chord end, from
    # tz + t*(zo - tz) + b t^2 >= z. (Ends suffice to within the drop's change over one cell.)
    req = lambda x: (z - b * x * x - tz) / x + tz - (g - k)  # noqa: E731
    need = float(np.nanmax(np.maximum(req(ta), req(tb)))) if len(z) else -np.inf
    return {"blocked": bool(hit.any()), "d": d, "ta": ta, "tb": tb, "rows": rows, "cols": cols,
            "depth": depth, "hit": hit, "need_ft": need}


def blockers(res, ndsm, multi, gap):
    """Group blocking chords into runs of consecutive crossed cells; describe
    the run with the deepest penetration."""
    hit, d = res["hit"], res["d"]
    idx = np.flatnonzero(hit)
    if idx.size == 0:
        return None
    runs = np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)
    best = max(runs, key=lambda r: res["depth"][r].max())
    i = best[np.argmax(res["depth"][best])]
    chord = (res["tb"] - res["ta"]) * d / 1.5                # in cells
    rr, cc = res["rows"][best], res["cols"][best]
    sh = multi[rr, cc]
    return {"runs": len(runs),
            "run_cells": int(best.size),
            "run_length_ft": float(((res["tb"][best] - res["ta"][best]) * d).sum()),
            "max_depth_ft": float(res["depth"][i]),
            "deepest_chord_cells": float(chord[i]),
            "observer_to_blocker_ft": float((1 - res["tb"][best].max()) * d),
            "blocker_above_ground_ft": float(np.nanmax(ndsm[rr, cc])),
            "blocker_multi_return_share": float(np.nanmean(sh)) if np.isfinite(sh).any() else None,
            "deepest_is_gap_cell": bool(gap[res["rows"][i], res["cols"][i]]),
            "row": int(res["rows"][i]), "col": int(res["cols"][i])}


def obstacle_type(share, above, gap):
    if gap:
        return "gap-filled cell (no kept return; scenario value)"
    if share is None or not np.isfinite(above):
        return "no raised returns"
    if above < 6:
        return "low (< 6 ft above ground)"
    if share >= 0.5:
        return "vegetation-like (mostly multi-return)"
    if share < 0.2:
        return "solid-like (mostly single-return)"
    return "mixed"


def obliqueness(tx, ty, x, y):
    """Bearing of the line folded onto 0-45 degrees from the nearest grid axis."""
    ang = math.degrees(math.atan2(y - ty, x - tx)) % 90
    return min(ang, 90 - ang)


def rate_table(rows, key, bins):
    out = []
    for lo, hi in bins:
        sel = [r for r in rows if lo <= r[key] < hi]
        k = sum(r["exact"] == "blocked" for r in sel)
        out.append({key: [lo, hi], "n": len(sel), "exact_blocked": k,
                    "rate": k / len(sel) if sel else None, "wilson95": wilson(k, len(sel))})
    return out


def share_table(cases, key, cats):
    n = len(cases)
    return [{"value": c, "n": sum(x[key] == c for x in cases),
             "share": sum(x[key] == c for x in cases) / n if n else None} for c in cats]


WINDOWS = {"downtown (display window)": (819600.0, 482100.0, 821100.0, 483600.0),
           "east isthmus, ~3,400 ft": (823500.0, 483500.0, 825000.0, 485000.0)}
AGREE_VIS, GDAL_ONLY_VIS, EXACT_ONLY_VIS, AGREE_BLK, NOT_COMPARED = 1, 2, 3, 4, 0


def window_pass(name, bounds, surf, dem, cls, water, tr, target, eye, cc, out_dir):
    """Every GDAL line-of-sight or blocked cell in a window, read exactly. Measured
    cost and a complete (not sampled) count of disagreements in that window."""
    x0, y0, x1, y1 = bounds
    c0, r0 = int(round((x0 - tr.c) / tr.a)), int(round((tr.f - y1) / tr.a))
    c1, r1 = int(round((x1 - tr.c) / tr.a)), int(round((tr.f - y0) / tr.a))
    sub = cls[r0:r1, c0:c1]
    comp = np.zeros(sub.shape, np.uint8)
    t0 = time.perf_counter()
    lines = 0
    for r, c in zip(*np.nonzero((sub == vs.VISIBLE) | (sub == vs.BLOCKED))):
        R, C = r + r0, c + c0
        res = exact_line(surf, dem, tr, target.x, target.y, target.z,
                         tr.c + tr.a * (C + 0.5), tr.f - tr.a * (R + 0.5), eye, cc)
        lines += 1
        g = sub[r, c] == vs.VISIBLE
        comp[r, c] = ((AGREE_BLK, EXACT_ONLY_VIS) if not g else (GDAL_ONLY_VIS, AGREE_VIS))[0 if res["blocked"] else 1]
    sec = time.perf_counter() - t0
    w = water[r0:r1, c0:c1]
    # Where do disagreements sit? Next to (8-neighbour) a cell both readings call blocked, or
    # eye-inside: the fringe of a shadow or of an obstacle; otherwise an isolated hole.
    p = np.pad((comp == AGREE_BLK) | (sub == vs.INSIDE), 1)
    h, wd = comp.shape
    near = np.zeros_like(comp, bool)
    for i in range(3):
        for j in range(3):
            near |= p[i:i + h, j:j + wd]
    dis = comp == GDAL_ONLY_VIS
    p = np.pad(comp == AGREE_VIS, 1)
    near_vis = np.zeros_like(comp, bool)
    for i in range(3):
        for j in range(3):
            near_vis |= p[i:i + h, j:j + wd]
    n_vis = int((comp == AGREE_VIS).sum() + dis.sum())
    from rasterio.transform import Affine
    wt = Affine(tr.a, 0, tr.c + c0 * tr.a, 0, tr.e, tr.f + r0 * tr.e)
    tag = "downtown" if name.startswith("downtown") else "east_isthmus"
    with rasterio.open(out_dir / f"solid_column_window_{tag}.tif", "w", driver="GTiff", width=wd, height=h,
                       count=1, dtype="uint8", crs="EPSG:7599", transform=wt, compress="deflate") as d:
        d.write(comp, 1)
        d.update_tags(CODES="0 not compared (unknown, eye inside, out of range); 1 both line of sight; "
                            "2 GDAL line of sight, solid columns block; 3 GDAL blocked, solid columns clear; "
                            "4 both blocked")
    return {"bounds_ft": list(bounds), "cells": int(comp.size), "lines": lines, "seconds": round(sec, 1),
            "seconds_per_line": sec / max(lines, 1),
            "gdal_line_of_sight": n_vis, "solid_column_blocks_of_those": int(dis.sum()),
            "rate": dis.sum() / max(n_vis, 1),
            "gdal_blocked": int(((comp == AGREE_BLK) | (comp == EXACT_ONLY_VIS)).sum()),
            "solid_column_clears_of_those": int((comp == EXACT_ONLY_VIS).sum()),
            "disagreements_on_water": int((dis & w).sum()),
            "disagreements_beside_blocked_or_inside_share": float((dis & near).sum() / max(dis.sum(), 1)),
            "solid_clears_beside_line_of_sight_share": float(
                ((comp == EXACT_ONLY_VIS) & near_vis).sum() / max((comp == EXACT_ONLY_VIS).sum(), 1)),
            "raster": f"data/derived/slice2/solid_column_window_{tag}.tif"}


def figure(out_dir, windows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    from matplotlib.patches import Patch
    colours = ["#ffffff", "#f2c94c", "#d7263d", "#1f6fd1", "#9a9a9a"]
    labels = ["not compared (unknown, eye inside)", "both: line of sight", "GDAL line of sight; solid columns block",
              "GDAL blocked; solid columns clear", "both: blocked"]
    fig, axs = plt.subplots(1, len(windows), figsize=(6.5 * len(windows), 7.2))
    for ax, (name, w) in zip(np.atleast_1d(axs), windows.items()):
        with rasterio.open(ROOT / w["raster"]) as d:
            a = d.read(1); b = d.bounds
        ax.imshow(a, cmap=ListedColormap(colours), vmin=0, vmax=4, interpolation="nearest",
                  extent=(b.left, b.right, b.bottom, b.top))
        ax.set_title(f"{name}\nsolid columns block {w['solid_column_blocks_of_those']:,} of "
                     f"{w['gdal_line_of_sight']:,} GDAL line-of-sight cells ({100 * w['rate']:.1f}%)", fontsize=9)
        ax.set_xticks([]); ax.set_yticks([])
    fig.legend(handles=[Patch(color=c, label=l) for c, l in zip(colours[1:], labels[1:])],
               loc="lower center", ncol=2, fontsize=9, frameon=False)
    fig.suptitle("2024 surveyed surface (gaps filled), eye 5.25 ft: GDAL viewshed vs exact solid-column reading "
                 "(modelled answers, not observations)", fontsize=10)
    fig.tight_layout(rect=(0, 0.07, 1, 0.95))
    fig.savefig(out_dir / "solid_column_windows.png", dpi=130)
    plt.close(fig)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--extra-per-band", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=20261223)
    ap.add_argument("--no-windows", action="store_true", help="skip the complete window passes")
    a = ap.parse_args()
    s1, s2 = ROOT / "data/derived/slice1", ROOT / "data/derived/slice2"
    man = json.loads((s2 / "manifest.json").read_text())
    land = json.loads((s2 / "validation_land.json").read_text())
    c1 = man["slice1_config"]
    t = c1["target"]
    target = vs.Target(t["x"], t["y"], t["z"])
    eye, cc = c1["model"]["eye_height_ft"], c1["model"]["curvature_refraction"]
    paths = {"dem": s1 / "dem_1.5ft.tif", "surface_gaps_filled": s2 / "surface_obstruction_high_1.5ft.tif",
             "classes": s2 / "surface_classes_1.5ft.tif", "return_counts": s2 / "surface_return_counts_1.5ft.tif"}
    if land["inputs"]["surface_gaps_filled"]["sha256"] != sha(paths["surface_gaps_filled"]):
        raise SystemExit("validation_land.json was made from a different surface; rerun validate_land.py")
    with rasterio.open(paths["dem"]) as d:
        dem = d.read(1); tr = d.transform
    with rasterio.open(paths["surface_gaps_filled"]) as d:
        surf = d.read(1)
    with rasterio.open(paths["classes"]) as d:
        cls = d.read(1)
    with rasterio.open(paths["return_counts"]) as d:
        count, raised, raised_multi = d.read(1), d.read(2), d.read(3)
    with np.errstate(invalid="ignore", divide="ignore"):
        multi = np.where(raised > 0, raised_multi / np.maximum(raised, 1), np.nan).astype(np.float32)
    gap = count == 0                      # no kept return: the column's value comes from the gap fill
    del count, raised, raised_multi
    ndsm = surf - dem
    water = np.load(s1 / "_water.npy")
    xc = tr.c + tr.a * (np.arange(dem.shape[1]) + 0.5)
    yc = tr.f + tr.e * (np.arange(dem.shape[0]) + 0.5)

    def check(r, c, gdal, sample):
        x, y = float(xc[c]), float(yc[r])
        t0 = time.perf_counter()
        res = exact_line(surf, dem, tr, target.x, target.y, target.z, x, y, eye, cc)
        sec = time.perf_counter() - t0
        rec = {"sample": sample, "row": int(r), "col": int(c), "x": x, "y": y, "gdal": gdal,
               "distance_ft": res["d"], "oblique_deg": obliqueness(target.x, target.y, x, y),
               "exact": "blocked" if res["blocked"] else "visible", "exact_need_ft": res["need_ft"],
               "cells_crossed": int(res["rows"].size), "seconds": sec}
        b = blockers(res, ndsm, multi, gap)
        if b:
            rec["blocker"] = b
            rec["blocker_type"] = obstacle_type(b["blocker_multi_return_share"], b["blocker_above_ground_ft"],
                                                b["deepest_is_gap_cell"])
        return rec

    t0 = time.perf_counter()
    primary = []
    for s in land["samples"]:
        rec = check(s["row"], s["col"], s["gdal"], "primary")
        rec["sampler_nearest"] = s["nearest"]
        primary.append(rec)
    print(f"primary: {len(primary)} lines in {time.perf_counter() - t0:.1f} s", flush=True)

    # Population of each GDAL-line-of-sight land stratum, for weighting.
    dist = np.hypot(xc[None, :] - target.x, yc[:, None] - target.y)
    vis_land = (cls == vs.VISIBLE) & ~water
    pop = {f"{lo}-{hi}": int((vis_land & (dist >= lo) & (dist < hi)).sum()) for lo, hi in BANDS}
    pop_all = {f"{lo}-{hi}": int(((cls == vs.VISIBLE) & (dist >= lo) & (dist < hi)).sum()) for lo, hi in BANDS}
    known = (cls == vs.VISIBLE) | (cls == vs.BLOCKED)
    pop_known = {f"{lo}-{hi}": int((known & (dist >= lo) & (dist < hi)).sum()) for lo, hi in BANDS}
    del known
    vis_all = int((cls == vs.VISIBLE).sum())
    del dist

    rng = np.random.default_rng(a.seed)
    extra, have = [], {(s["row"], s["col"]) for s in land["samples"]}
    for lo, hi in BANDS:
        got, tries = [], 0
        while len(got) < a.extra_per_band and tries < 400:
            tries += 1
            r = rng.integers(0, dem.shape[0], 200_000)
            c = rng.integers(0, dem.shape[1], 200_000)
            dd = np.hypot(xc[c] - target.x, yc[r] - target.y)
            m = vis_land[r, c] & (dd >= lo) & (dd < hi)
            got += [(int(i), int(j)) for i, j in zip(r[m], c[m]) if (i, j) not in have]
        for r, c in got[:a.extra_per_band]:
            extra.append(check(r, c, "line of sight", "extra"))
        print(f"extra {lo}-{hi}: {min(len(got), a.extra_per_band)} lines", flush=True)
    seconds = time.perf_counter() - t0
    windows = {}
    if not a.no_windows:
        for name, b in WINDOWS.items():
            windows[name] = window_pass(name, b, surf, dem, cls, water, tr, target, eye, cc, s2)
            print(name, {k: v for k, v in windows[name].items() if k != "bounds_ft"}, flush=True)

    # ---- primary: same strata and denominators as validate_land.py
    strata = []
    for g in ("line of sight", "blocked"):
        for lo, hi in BANDS:
            sel = [p for p in primary if p["gdal"] == g and lo <= p["distance_ft"] < hi]
            want = "visible" if g == "line of sight" else "blocked"
            k = sum(p["exact"] != want for p in sel)
            ks = sum(p["sampler_nearest"] != want for p in sel)
            strata.append({"gdal": g, "distance_ft": [lo, hi], "n": len(sel), "exact_disagree": k,
                           "rate": k / len(sel) if sel else None, "wilson95": wilson(k, len(sel)),
                           "sampler_1_8_cell_disagree": ks})
    vis_rows = [p for p in primary if p["gdal"] == "line of sight"]
    weighted = sum(pop[f"{lo}-{hi}"] * next(s["rate"] for s in strata
                                            if s["gdal"] == "line of sight" and s["distance_ft"] == [lo, hi])
                   for lo, hi in BANDS) / sum(pop.values())
    sampler_vs_exact = {
        "both_blocked": sum(p["exact"] == "blocked" and p["sampler_nearest"] == "blocked" for p in primary),
        "exact_only": sum(p["exact"] == "blocked" and p["sampler_nearest"] != "blocked" for p in primary),
        "sampler_only": sum(p["exact"] != "blocked" and p["sampler_nearest"] == "blocked" for p in primary)}

    # ---- characterisation over all GDAL line-of-sight lines (primary + extra)
    los = vis_rows + extra
    cases = [p for p in los if p["exact"] == "blocked"]
    types = ["gap-filled cell (no kept return; scenario value)", "solid-like (mostly single-return)", "mixed", "vegetation-like (mostly multi-return)",
             "low (< 6 ft above ground)", "no raised returns"]

    def q(v, ps=(0.1, 0.5, 0.9)):
        v = sorted(v)
        return {f"p{int(p * 100)}": v[int(p * (len(v) - 1))] for p in ps} if v else None

    char = {
        "lines": len(los), "exact_blocked": len(cases),
        "note": ("Lines are GDAL 'line of sight' land cells; the primary and extra samples together are "
                 "equal-sized per distance band, so pooled rates are per sample, not per area."),
        "by_distance": rate_table(los, "distance_ft", BANDS),
        "by_obliqueness_deg": rate_table(los, "oblique_deg", ((0, 5), (5, 15), (15, 30), (30, 45.001))),
        "blocker_type_share": share_table(cases, "blocker_type", types),
        "blocker_run_cells": q([c["blocker"]["run_cells"] for c in cases]),
        "blocker_run_length_ft": q([c["blocker"]["run_length_ft"] for c in cases]),
        "deepest_chord_cells": q([c["blocker"]["deepest_chord_cells"] for c in cases]),
        "max_depth_ft": q([c["blocker"]["max_depth_ft"] for c in cases]),
        "observer_to_blocker_ft": q([c["blocker"]["observer_to_blocker_ft"] for c in cases]),
        "blocker_above_ground_ft": q([c["blocker"]["blocker_above_ground_ft"] for c in cases]),
        "needed_eye_ft": q([c["exact_need_ft"] for c in cases]),
        "single_cell_runs_share": (sum(c["blocker"]["run_cells"] == 1 for c in cases) / len(cases)) if cases else None,
        "corner_clip_share": (sum(c["blocker"]["deepest_chord_cells"] < 0.25 for c in cases) / len(cases))
        if cases else None,
        "within_15ft_of_observer_share": (sum(c["blocker"]["observer_to_blocker_ft"] < 15 for c in cases)
                                          / len(cases)) if cases else None,
    }
    band = lambda p: next(f"{lo}-{hi}" for lo, hi in BANDS if lo <= p["distance_ft"] < hi)  # noqa: E731
    per_line = {k: float(np.mean([p["seconds"] for p in los if band(p) == k])) for k in pop}
    mean_cells = {k: float(np.mean([p["cells_crossed"] for p in los if band(p) == k])) for k in pop}
    cost = {"mean_seconds_per_line_by_band": per_line,
            "mean_cells_crossed_by_band": mean_cells,
            "gdal_line_of_sight_land_cells_by_band": pop,
            "gdal_line_of_sight_cells_by_band_land_and_water": pop_all,
            "gdal_line_of_sight_cells_all": vis_all,
            "estimated_single_core_hours_land_line_of_sight": sum(pop[k] * per_line[k] for k in pop) / 3600,
            "estimated_single_core_hours_all_line_of_sight": sum(pop_all[k] * per_line[k] for k in pop) / 3600,
            "gdal_line_of_sight_or_blocked_cells_by_band": pop_known,
            "estimated_single_core_hours_all_line_of_sight_or_blocked":
                sum(pop_known[k] * per_line[k] for k in pop) / 3600,
            "note": ("Per-line times are from the sampled lines (cost depends on length, not class). "
                     "GDAL-blocked cells must be rechecked too: none of the 750 sampled became clear, but "
                     "the complete window passes find 0.6-1.4% that do. Python per-line loop on one core; "
                     "lines are independent, so it parallelises across processes.")}
    out = {"description": __doc__.strip().splitlines()[0], "synthetic": False,
           "inputs": {k: {"path": str(v.relative_to(ROOT)), "sha256": sha(v)} for k, v in paths.items()},
           "slice2_manifest_generated_utc": man.get("generated_utc"),
           "model": {"eye_ft": eye, "curvature_refraction": cc, "surface": "gaps filled",
                     "column": "each cell a solid square column at its surface value; own cells excluded"},
           "primary": {"design": land["sample_design"], "strata": strata,
                       "population_weighted_land_line_of_sight_blocked": weighted,
                       "sampler_vs_exact": sampler_vs_exact},
           "extra": {"seed": a.seed, "per_band": a.extra_per_band, "lines": len(extra)},
           "characterisation": char, "cost": cost, "windows": windows, "seconds": round(seconds, 1),
           "lines": [{k: v for k, v in p.items() if k != "seconds"} for p in primary + extra]}
    (s2 / "solid_column.json").write_text(json.dumps(out, indent=1, default=float))
    if windows:
        figure(s2, windows)
    print(json.dumps({k: out[k] for k in ("primary", "cost")}, indent=1, default=float))
    print(json.dumps({k: v for k, v in char.items() if k != "note"}, indent=1, default=float))


if __name__ == "__main__":
    main()
