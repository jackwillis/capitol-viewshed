"""Hard-obstacle feasibility pilot (#11/#12): ONE canopy window, brackets HA/HB.

A feasibility check for docs/hard-obstacle-scope.md, not the experiment
itself. It reuses the canopy experiment's window rule, inputs, evidence
categories, line engine and worker function unchanged (src/canopy_experiment.py),
and adds the bracketing hard-obstacle geometries of src/hard_obstacles.py:

  S0, T, H, S1, S2          as in the canopy experiment (recomputed; S0 must equal
                            the solid-column reference, the others the canopy run)
  HA_d0 / HA / HA_d2        assured hard obstacles, footprints dilated 0 / 1 / 2 cells
  HA_cap                    HA with mostly multiple-return footprint cells capped
                            at their building's median roof height
  HB / HB_d2                broad hard obstacles, footprints dilated 1 / 2 cells
  HA_g / HB_g               HA / HB with the "gaps filled" surface re-bounded from the
                            scenario's own kept cells (gaps stop borrowing removed crowns)

Run: scripts/in-container.sh python -I src/hard_obstacle_pilot.py [--window west_washington]
     [--workers 6] [--canopy-npz path/to/<window>.npz]
Writes data/derived/hard_obstacles/pilot_<window>.json and .npz (gitignored; not
for publication, #8).
"""

from __future__ import annotations

import argparse
import glob
import json
import multiprocessing as mp
import resource
import sys
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
from rasterio import features
from rasterio.transform import Affine
from rasterio.windows import Window
from shapely.geometry import Point
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parent))
import canopy as C  # noqa: E402
import canopy_experiment as CE  # noqa: E402
import handoff  # noqa: E402
import hard_obstacles as HO  # noqa: E402
import viewshed as vs  # noqa: E402
from canopy_audit import dilate, esri_polygons  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/derived/hard_obstacles"
SCEN = ["S0", "T", "H", "S1", "S2", "HA_d0", "HA", "HA_d2", "HA_cap", "HA_g", "HB", "HB_d2", "HB_g"]
NAMES5 = {1: "visible", 2: "blocked", 3: "unknown", 5: "eye_inside", 0: "no_data"}


def crop(geom, target):
    s1 = ROOT / "data/derived/slice1"
    with rasterio.open(s1 / "dem_1.5ft.tif") as d:
        TR, (H, W) = d.transform, d.shape
    bx0, by0, bx1, by1 = unary_union([geom, Point(target["x"], target["y"]).buffer(30)]).bounds
    pad = 12 * 1.5
    c0, r0 = int((bx0 - pad - TR.c) // 1.5), int((TR.f - by1 - pad) // 1.5)
    c1, r1 = int((bx1 + pad - TR.c) // 1.5) + 1, int((TR.f - by0 + pad) // 1.5) + 1
    c0, r0, c1, r1 = max(c0, 0), max(r0, 0), min(c1, W), min(r1, H)
    return Window(c0, r0, c1 - c0, r1 - r0), Affine(1.5, 0, TR.c + c0 * 1.5, 0, -1.5, TR.f - r0 * 1.5), r0, c0


def footprint_ids(tr, shape):
    """Building id raster (1-based, per Dane footprint feature) on the crop grid."""
    paths = sorted(glob.glob(str(ROOT / "data/raw/dane_buildings/page_*.json")))
    shapes = [(g, i + 1) for i, (_, g) in enumerate(esri_polygons(paths))]
    return features.rasterize(shapes, out_shape=shape, transform=tr, dtype="int32").astype(np.int64)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", default="west_washington")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--canopy-npz", default=None, help="canopy experiment npz for this window (reproduction check)")
    a = ap.parse_args()
    t_start = time.perf_counter()
    OUT.mkdir(parents=True, exist_ok=True)
    man = json.loads((ROOT / "data/derived/solid_column/manifest.json").read_text())
    for p, v in man["outputs"].items():
        if handoff.sha256(ROOT / "data/derived/solid_column" / p) != v["sha256"]:
            raise SystemExit(f"{p} differs from the reference manifest")
    ref = {"target": man["model"]["target"], "eye": man["model"]["eye_ft"], "cc": man["model"]["curvature_refraction"]}
    t = ref["target"]
    wdef = CE.windows(t)[a.window]
    win, tr, r0, c0 = crop(wdef["geom"], t)
    s1, s2 = ROOT / "data/derived/slice1", ROOT / "data/derived/slice2"
    rd = CE.read_crop
    dem = rd(s1 / "dem_1.5ft.tif", win)
    hi = rd(s2 / "surface_obstruction_high_1.5ft.tif", win)
    lo = rd(s2 / "surface_obstruction_low_1.5ft.tif", win)
    zmax = rd(s2 / "surface_highest_return_1.5ft.tif", win)
    raised = rd(s2 / "surface_return_counts_1.5ft.tif", win, 2)
    multi = rd(s2 / "surface_return_counts_1.5ft.tif", win, 3)
    fp_raw = rd(ROOT / "data/derived/canopy/footprints_dane_1.5ft.tif", win).astype(bool)
    water = np.load(s1 / "_water.npy", mmap_mode="r")[r0:r0 + dem.shape[0], c0:c0 + dem.shape[1]].copy()
    ref_hi = rd(ROOT / "data/derived/solid_column/solid_scenario_classes_1.5ft.tif", win, 1)
    ref_lo = rd(ROOT / "data/derived/solid_column/solid_scenario_classes_1.5ft.tif", win, 2)
    inwin = features.rasterize([(wdef["geom"], 1)], out_shape=dem.shape, transform=tr, dtype="uint8").astype(bool)

    t0 = time.perf_counter()
    bounds = (tr.c, tr.f - 1.5 * dem.shape[0], tr.c + 1.5 * dem.shape[1], tr.f)
    pts = CE.laz_returns(bounds, dem, tr)
    t_laz = time.perf_counter() - t0
    st = C.return_stats(pts["r"], pts["c"], pts["hag"], pts["cls"], dem.shape)
    base3, sup3 = C.crown_base(st, 3)
    gap = np.isnan(zmax)
    top_hag = zmax - dem
    share = np.where(raised > 0, multi / np.maximum(raised, 1), 0.0)
    trunks, _ = CE.inventory(tr, dem.shape)
    ids_raw = footprint_ids(tr, dem.shape)

    sc, refined, cats = {}, {}, {}
    for d in (0, 1, 2):
        fp = dilate(fp_raw, d)
        cat = C.categories(top_hag, raised, multi, gap, fp, sup3)
        cats[d] = cat
        refined[d] = HO.refine(cat, trunks, fp_multi=fp & (share >= C.VEG_MIN_MULTI))
        if d == 1:
            c_sc = C.scenarios(hi, lo, dem, cat, fp, base3, trunks, np.zeros(dem.shape, bool))
            for k in ("S0", "T", "H", "S1", "S2"):
                sc[k] = c_sc[k]
            roof = HO.roof_cap(HO.dilate_ids(ids_raw, 1), top_hag, refined[1])
            h = HO.scenarios(hi, lo, dem, refined[1], trunk_top_ft=base3, roof_ft=roof)
            sc.update(HA=h["HA"], HA_cap=h["HA_cap"], HB=h["HB"])
        else:
            h = HO.scenarios(hi, lo, dem, refined[d], trunk_top_ft=base3)
            sc[f"HA_d{d}"] = h["HA"]
            if d == 2:
                sc["HB_d2"] = h["HB"]

    grow = tomllib.loads((ROOT / "config/slice2.toml").read_text())["surface"]["gap_grow_cells"]
    for k in ("HA", "HB"):
        th, tl_, bot = sc[k]
        sc[f"{k}_g"] = (HO.refill_gaps(th, gap, dem, water, grow), tl_, bot)

    CE.G.clear()
    CE.G.update(sc=sc, tr=tr, dem=dem, cat=refined[1], tx=t["x"], ty=t["y"], tz=t["z"], eye=ref["eye"], cc=ref["cc"])
    cells = [tuple(x) for x in np.argwhere(inwin)]

    def run(tasks):
        chunks = [(s, gi, cl[k:k + 400]) for s, gi, cl in tasks for k in range(0, len(cl), 400)]
        parts = {}
        with mp.get_context("fork").Pool(a.workers) as pool:
            for s, gi, o, m, f in pool.imap(CE.classify, chunks):
                parts.setdefault((s, gi), []).append((o, m))
        return {k: (np.concatenate([p[0] for p in v]), np.concatenate([p[1] for p in v])) for k, v in parts.items()}

    t0 = time.perf_counter()
    res, msk, nlines = {s: {} for s in SCEN}, {s: {} for s in SCEN}, {}
    for (s, gi), (o, m) in run([("S0", 0, cells), ("S0", 1, cells)]).items():
        res[s][gi], msk[s][gi] = o, m
    nlines["S0"] = 2 * len(cells)
    idx_nv = {gi: np.flatnonzero(res["S0"][gi] != vs.VISIBLE) for gi in (0, 1)}
    tasks = [(s, gi, [cells[i] for i in idx_nv[gi]]) for s in SCEN[1:] for gi in (0, 1)]
    for (s, gi), (o, m) in run(tasks).items():
        full = np.full(len(cells), vs.VISIBLE, np.uint8)
        mm = np.zeros(len(cells), np.uint16)
        full[idx_nv[gi]], mm[idx_nv[gi]] = o, m
        res[s][gi], msk[s][gi] = full, mm
        nlines[s] = nlines.get(s, 0) + len(o)
    rng = np.random.default_rng(20261223)
    vis0 = np.flatnonzero(res["S0"][0] == vs.VISIBLE)
    check = rng.choice(vis0, min(300, vis0.size), replace=False)
    viol = {s: int((o != vs.VISIBLE).sum())
            for (s, gi), (o, m) in run([(s, 0, [cells[i] for i in check]) for s in SCEN[1:]]).items()}
    t_lines = time.perf_counter() - t0

    def five(s):
        x, y = res[s][0], res[s][1]
        o = np.where(x == y, x, vs.UNKNOWN).astype(np.uint8)
        o[(x == 0) | (y == 0)] = 0
        return o

    rr, cc = np.array([c[0] for c in cells]), np.array([c[1] for c in cells])
    land = ~water[rr, cc]
    cls = {s: five(s) for s in SCEN}
    nl = int(land.sum())
    summ = {s: {NAMES5[k]: round(100 * float((cls[s][land] == k).sum()) / nl, 2) for k in (1, 2, 3, 5)} for s in SCEN}
    checks = {"S0_gaps_filled_equals_reference": bool(np.array_equal(res["S0"][0], ref_hi[rr, cc])),
              "S0_gaps_empty_equals_reference": bool(np.array_equal(res["S0"][1], ref_lo[rr, cc])),
              "shortcut_sample": int(check.size), "shortcut_violations": viol}
    nest = {}
    # (fewer, more): a line visible with more obstacles must be visible with fewer, per gap scenario.
    # Dilation pairs are not strictly nested (solid-like areas are re-split by area once ring cells
    # become footprint), so small counts there are expected and reported, not errors.
    for a_, b_ in (("HA_cap", "HA"), ("HA", "HB"), ("HB", "S0"), ("H", "HA"), ("HA_d0", "HA"), ("HA", "HA_d2"),
                   ("HB", "HB_d2"), ("S1", "HB"), ("HA_g", "HA"), ("HB_g", "HB"), ("HA_g", "HB_g")):
        nest[f"{b_} visible but {a_} not"] = int(sum(((res[b_][gi] == 1) & (res[a_][gi] != 1) & land).sum()
                                                     for gi in (0, 1)))
    checks["nesting_violations_by_gap_scenario_lines"] = nest
    if a.canopy_npz:
        z = np.load(a.canopy_npz)
        same = (np.array_equal(z["rows"], rr) and np.array_equal(z["cols"], cc))
        checks["canopy_run_same_cells"] = bool(same)
        if same:
            checks["canopy_run_classes_equal"] = {s: bool(np.array_equal(z[f"cls_{s}"], cls[s]))
                                                  for s in ("S0", "T", "H", "S1", "S2")}

    def trans(a_, b_):
        out = {}
        for x in (1, 2, 3, 5):
            for y in (1, 2, 3, 5):
                n = int(((cls[a_] == x) & (cls[b_] == y) & land).sum())
                if n and x != y:
                    out[f"{NAMES5[x]}->{NAMES5[y]}"] = n
        return out

    blk = lambda s: (res[s][0] == vs.BLOCKED) & land  # noqa: E731
    att = HO.ambiguity_attribution(msk["HB"][0][land], blk("HB")[land], blk("HA")[land])
    att_g = HO.ambiguity_attribution(msk["HB_g"][0][land], blk("HB_g")[land], blk("HA_g")[land])
    wc = inwin & ~water
    inv = {HO.NAMES[k]: int(((refined[1] == k) & wc).sum()) for k in sorted(HO.NAMES)}
    roof_ok = (refined[1] == HO.C_FP_MULTI) & wc
    named = []
    sl = json.loads((s2 / "manifest.json").read_text())["results"]["sightlines"]
    for p in sl:
        hit = np.flatnonzero((rr + r0 == p["row"]) & (cc + c0 == p["col"]))
        if hit.size:
            named.append({"point": p["key"], **{s: NAMES5[int(cls[s][hit[0]])] for s in SCEN}})
    vis = {s: summ[s]["visible"] for s in SCEN}
    rep = {
        "label": "FEASIBILITY CHECK ONLY: one window, not the pre-registered experiment",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "window": a.window, "rule": wdef["rule"], "window_cells": len(cells), "land_cells": nl,
        "code_sha256": {f"src/{n}": handoff.sha256(ROOT / "src" / n) for n in
                        ("hard_obstacles.py", "hard_obstacle_pilot.py", "canopy.py", "canopy_experiment.py", "solid_column.py")},
        "reference_manifest_sha256": handoff.sha256(ROOT / "data/derived/solid_column/manifest.json"),
        "parameters": {"solid_min_ft2": HO.SOLID_MIN_FT2, "roof_min_cells": HO.ROOF_MIN_CELLS, "workers": a.workers,
                       "footprint_dilation_cells": {"HA_d0": 0, "HA": 1, "HA_d2": 2, "HA_cap": 1, "HA_g": 1, "HB": 1, "HB_d2": 2, "HB_g": 1},
                       "gap_grow_cells": grow},
        "seconds": {"laz": round(t_laz, 1), "lines": round(t_lines, 1), "total": round(time.perf_counter() - t_start, 1)},
        "lines": nlines, "checks": checks, "land_class_percent": summ,
        "metrics": {"bracket_width_visible_points_HA_minus_HB": round(vis["HA"] - vis["HB"], 2),
                    "dilation_sensitivity_HA_d0_minus_HA_d2_points": round(vis["HA_d0"] - vis["HA_d2"], 2),
                    "dilation_sensitivity_HB_minus_HB_d2_points": round(vis["HB"] - vis["HB_d2"], 2),
                    "roof_cap_gain_points": round(vis["HA_cap"] - vis["HA"], 2),
                    "unmapped_hard_effect_H_minus_HA_points": round(vis["H"] - vis["HA"], 2),
                    "HB_minus_S1_points": round(vis["HB"] - vis["S1"], 2),
                    "bracket_width_gap_refilled_HA_g_minus_HB_g_points": round(vis["HA_g"] - vis["HB_g"], 2),
                    "gap_refill_gain_HA_points": round(vis["HA_g"] - vis["HA"], 2),
                    "gap_refill_gain_HB_points": round(vis["HB_g"] - vis["HB"], 2),
                    "unknown_percent": {s: summ[s]["unknown"] for s in ("S0", "HA", "HA_g", "HB", "HB_g")}},
        "transitions_HB_to_HA_land": trans("HB", "HA"), "transitions_S0_to_HB_land": trans("S0", "HB"),
        "transitions_HB_g_to_HA_g_land": trans("HB_g", "HA_g"), "transitions_HA_to_HA_g_land": trans("HA", "HA_g"),
        "bracket_attribution_gaps_filled_land_lines": att,
        "bracket_attribution_gap_refilled_land_lines": att_g,
        "gap_cells_in_window": int((gap & wc).sum()),
        "refined_class_cells_in_window": inv,
        "fp_multi_cells_with_roof_cap": int((roof_ok & np.isfinite(roof)).sum()),
        "trunk_cells_with_crown_base": int((((refined[1] == HO.C_TRUNK) & wc) & np.isfinite(base3)).sum()),
        "named_points": named,
        "peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024,
        "children_peak_rss_bytes": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * 1024}
    (OUT / f"pilot_{a.window}.json").write_text(json.dumps(rep, indent=1, default=float))
    np.savez_compressed(OUT / f"pilot_{a.window}.npz", rows=rr, cols=cc, land=land, refined=refined[1],
                        **{f"cls_{s}": cls[s] for s in SCEN}, transform=np.array(tr)[:6])
    print(json.dumps({k: rep[k] for k in ("seconds", "checks", "land_class_percent", "metrics")}, indent=1, default=float))


if __name__ == "__main__":
    main()
