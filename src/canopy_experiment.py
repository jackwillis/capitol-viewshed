"""First bounded canopy experiment (#11): hard/soft obstacle ablation and a
simple crown-interval geometry on small windows.

Same target, eye height, curvature/refraction, 1.5 ft grid, gap scenarios
(gaps filled / gaps empty, unknown where they differ) and exact line engine as
the full-area solid-column reference; only the obstacle geometry changes (see
src/canopy.py for the evidence categories and scenarios T, H, S0, S1, S2, S2t,
plus S2w: S2 with the crown base from a 5x5 rather than 3x3 neighbourhood).

Windows, fixed before any result was computed (rules, not hand-picked cells):
  east_washington   OSM East Washington Avenue ways buffered 100 ft, 1,000-2,500 ft from the target
  west_washington   the same for West Washington Avenue
  james_madison_park  the OSM park polygon (lakeshore park; contrasting open/treed)
  downtown_block    a 400 ft square 900 ft from the target at the cardinal bearing (N/E/S/W,
                    between the diagonal avenues) with the largest footprint share: a
                    building-blocked control where removing vegetation should matter little

Per window:
  * original returns (every kept return, not only the highest) from the cached
    LAZ, in the window's line-of-sight region; vertical distributions and
    crown top/base evidence by category;
  * every cell of the window classified under each scenario and gap scenario;
  * for blocked lines, the evidence categories of every blocking cell
    (a footprint overlapping a shadow is not evidence of what caused it);
  * representative traced rays.

The exact solid-column reference (data/derived/solid_column/) is read, never
written; S0 here must reproduce it cell for cell (checked).

Run: scripts/in-container.sh python -I src/canopy_experiment.py [--workers 6] [--windows a,b]
Writes data/derived/canopy/<window>.npz, experiment.json, traces.json, figures.
"""

from __future__ import annotations

import argparse
import glob
import json
import multiprocessing as mp
import os
import resource
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import laspy
import numpy as np
import pyproj
import rasterio
from rasterio import features
from rasterio.transform import Affine
from rasterio.windows import Window
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parent))
import canopy as C  # noqa: E402
import handoff  # noqa: E402
import surface as sf  # noqa: E402
import viewshed as vs  # noqa: E402
from canopy_audit import CONIFERS, NON_TREE, dilate  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCEN = ["S0", "T", "H", "S1", "S2", "S2t", "S2w", "S2s"]
NEAR_FT = 100.0              # 'near-observer' blocker: within this distance of the eye
G: dict = {}


# --- windows ---------------------------------------------------------------------------------

def windows(target):
    osm = json.loads((ROOT / "data/raw/osm/slice2_overpass.json").read_text())
    to = pyproj.Transformer.from_crs(4326, 7599, always_xy=True).transform
    tp = Point(target["x"], target["y"])
    ring = tp.buffer(2500.0, 256).difference(tp.buffer(1000.0, 256))
    out = {}
    for key, name in (("east_washington", "East Washington Avenue"), ("west_washington", "West Washington Avenue")):
        lines = [LineString([to(g["lon"], g["lat"]) for g in e["geometry"]]) for e in osm["elements"]
                 if e["type"] == "way" and e.get("tags", {}).get("name") == name and "highway" in e["tags"]]
        out[key] = {"rule": f"OSM '{name}' ways buffered 100 ft, 1,000-2,500 ft from the target",
                    "geom": unary_union(lines).buffer(100.0).intersection(ring)}
    park = [e for e in osm["elements"] if e.get("tags", {}).get("name") == "James Madison Park"][0]
    out["james_madison_park"] = {"rule": "OSM park polygon",
                                 "geom": Polygon([to(g["lon"], g["lat"]) for g in park["geometry"]]).buffer(0)}
    with rasterio.open(ROOT / "data/derived/canopy/footprints_dane_1.5ft.tif") as d:
        fp = d.read(1); tr = d.transform
    best = None
    for bearing, (ux, uy) in (("N", (0, 1)), ("E", (1, 0)), ("S", (0, -1)), ("W", (-1, 0))):
        cx, cy = target["x"] + 900 * ux, target["y"] + 900 * uy
        c0, r0 = int((cx - 200 - tr.c) / 1.5), int((tr.f - cy - 200) / 1.5)
        share = float(fp[r0:r0 + 267, c0:c0 + 267].mean())
        if best is None or share > best[0]:
            best = (share, bearing, cx, cy)
    out["downtown_block"] = {"rule": "400 ft square 900 ft from the target at the cardinal bearing with the "
                                     f"largest footprint share: {best[1]} ({best[0]:.2f})",
                             "geom": box(best[2] - 200, best[3] - 200, best[2] + 200, best[3] + 200)}
    area = box(tr.c + 15, tr.f - 1.5 * fp.shape[0] + 15, tr.c + 1.5 * fp.shape[1] - 15, tr.f - 15)
    for v in out.values():                       # inside the analysis area (the park reaches past it)
        v["geom"] = v["geom"].intersection(area)
    return out


# --- per-window inputs -----------------------------------------------------------------------

def read_crop(path, win, band=1):
    with rasterio.open(path) as d:
        return d.read(band, window=win)


def laz_returns(bounds, dem_crop, tr_crop):
    """Every kept return in bounds: crop row/col, height above the DEM, class,
    return number and number of returns."""
    x0, y0, x1, y1 = bounds
    out = {k: [] for k in ("r", "c", "hag", "cls", "rn", "nr")}
    for p in sorted(glob.glob(str(ROOT / "data/raw/laz/*.laz"))):
        with laspy.open(p) as f:
            h = f.header
            if h.maxs[0] < x0 or h.mins[0] > x1 or h.maxs[1] < y0 or h.mins[1] > y1:
                continue
            for pts in f.chunk_iterator(3_000_000):
                x, y = np.asarray(pts.x), np.asarray(pts.y)
                m = (x >= x0) & (x < x1) & (y > y0) & (y <= y1)
                if not m.any():
                    continue
                cls = np.asarray(pts.classification)[m]
                keep = sf.keep_mask(cls, np.asarray(pts.withheld)[m])
                r, c, inside = sf.cell_index(x[m][keep], y[m][keep], tr_crop, dem_crop.shape)
                z = np.asarray(pts.z)[m][keep][inside]
                r, c = r[inside], c[inside]
                out["r"].append(r); out["c"].append(c)
                out["hag"].append((z - dem_crop[r, c]).astype(np.float32))
                out["cls"].append(cls[keep][inside])
                out["rn"].append(np.asarray(pts.return_number)[m][keep][inside].astype(np.uint8))
                out["nr"].append(np.asarray(pts.number_of_returns)[m][keep][inside].astype(np.uint8))
    return {k: np.concatenate(v) for k, v in out.items()}


def inventory(tr_crop, shape):
    trunks = np.zeros(shape, bool)
    recs = []
    for p in sorted(glob.glob(str(ROOT / "data/raw/street_trees_full/page_*.json"))):
        for f in json.loads(Path(p).read_text())["features"]:
            a = f["attributes"]
            genus = (a.get("SPP_BOT") or "").split(" ")[0]
            if genus in NON_TREE or not (a.get("DIAMETER") or 0) > 0 or a.get("STATUS") != "Active":
                continue
            c, r = int((f["geometry"]["x"] - tr_crop.c) // 1.5), int((tr_crop.f - f["geometry"]["y"]) // 1.5)
            if 0 <= r < shape[0] and 0 <= c < shape[1]:
                trunks[r, c] = True
                recs.append((r, c, genus, a["DIAMETER"]))
    return trunks, recs


# --- line classification (workers) ---------------------------------------------------------------

def classify(task):
    scen, gi, cells = task
    g = G
    top, bot = g["sc"][scen][gi], g["sc"][scen][2]
    tr = g["tr"]
    out = np.zeros(len(cells), np.uint8)
    mask = np.zeros(len(cells), np.uint16)
    first = np.full(len(cells), np.nan, np.float32)
    for i, (r, c) in enumerate(cells):
        x, y = tr.c + 1.5 * (c + 0.5), tr.f - 1.5 * (r + 0.5)
        if abs(x - g["tx"]) < 1e-9 and abs(y - g["ty"]) < 1e-9:
            out[i] = vs.VISIBLE
            continue
        gr = float(g["dem"][r, c])
        if not np.isfinite(gr):
            continue
        if C.eye_inside(float(top[r, c]), float(bot[r, c]), gr, g["eye"]):
            out[i] = vs.INSIDE
            continue
        res = C.interval_line(top, bot, g["dem"], tr, g["tx"], g["ty"], g["tz"], x, y, g["eye"], g["cc"])
        if res["blocked"]:
            out[i] = vs.BLOCKED
            mask[i] = C.blocker_mask(res, g["cat"])
            first[i] = (1 - res["tb"][res["hit"]].max()) * res["d"]      # eye to the nearest blocking chord
        else:
            out[i] = vs.VISIBLE
    return scen, gi, out, mask, first


def run_window(name, wdef, pool_n, ref):
    t_start = time.perf_counter()
    s1, s2 = ROOT / "data/derived/slice1", ROOT / "data/derived/slice2"
    with rasterio.open(s1 / "dem_1.5ft.tif") as d:
        TR = d.transform
    t = ref["target"]
    geom = wdef["geom"]
    bx0, by0, bx1, by1 = unary_union([geom, Point(t["x"], t["y"]).buffer(30)]).bounds
    pad = 12 * 1.5
    c0, r0 = int((bx0 - pad - TR.c) // 1.5), int((TR.f - by1 - pad) // 1.5)
    c1, r1 = int((bx1 + pad - TR.c) // 1.5) + 1, int((TR.f - by0 + pad) // 1.5) + 1
    with rasterio.open(s1 / "dem_1.5ft.tif") as d:
        H, W = d.shape
    c0, r0, c1, r1 = max(c0, 0), max(r0, 0), min(c1, W), min(r1, H)
    win = Window(c0, r0, c1 - c0, r1 - r0)
    tr = Affine(1.5, 0, TR.c + c0 * 1.5, 0, -1.5, TR.f - r0 * 1.5)
    dem = read_crop(s1 / "dem_1.5ft.tif", win)
    hi = read_crop(s2 / "surface_obstruction_high_1.5ft.tif", win)
    lo = read_crop(s2 / "surface_obstruction_low_1.5ft.tif", win)
    zmax = read_crop(s2 / "surface_highest_return_1.5ft.tif", win)
    raised = read_crop(s2 / "surface_return_counts_1.5ft.tif", win, 2)
    multi = read_crop(s2 / "surface_return_counts_1.5ft.tif", win, 3)
    fp_raw = read_crop(ROOT / "data/derived/canopy/footprints_dane_1.5ft.tif", win).astype(bool)
    water = np.load(s1 / "_water.npy", mmap_mode="r")[r0:r1, c0:c1].copy()
    ref_hi = read_crop(ROOT / "data/derived/solid_column/solid_scenario_classes_1.5ft.tif", win, 1)
    ref_lo = read_crop(ROOT / "data/derived/solid_column/solid_scenario_classes_1.5ft.tif", win, 2)
    ref5 = read_crop(ROOT / "data/derived/solid_column/solid_classes_1.5ft.tif", win)
    terr = read_crop(s1 / "terrain_only_classes_1.5ft.tif", win)
    inwin = features.rasterize([(geom, 1)], out_shape=dem.shape, transform=tr, dtype="uint8").astype(bool)
    footprint = dilate(fp_raw, 1)          # one cell (1.5 ft) for alignment and eaves (see audit)

    t0 = time.perf_counter()
    bounds = (tr.c, tr.f - 1.5 * dem.shape[0], tr.c + 1.5 * dem.shape[1], tr.f)
    pts = laz_returns(bounds, dem, tr)
    t_laz = time.perf_counter() - t0
    st = C.return_stats(pts["r"], pts["c"], pts["hag"], pts["cls"], dem.shape)
    base3, sup3 = C.crown_base(st, 3)
    base5, sup5 = C.crown_base(st, 5, min_ground_nbr=5)
    _, sups = C.crown_base(st, 3, min_ground_nbr=5, min_obst_nbr=5)
    gap = np.isnan(zmax)
    top_hag = zmax - dem
    cat = C.categories(top_hag, raised, multi, gap, footprint, sup3)
    cat5 = C.categories(top_hag, raised, multi, gap, footprint, sup5)
    cats = C.categories(top_hag, raised, multi, gap, footprint, sups)
    trunks, recs = inventory(tr, dem.shape)
    veg = (cat == C.C_VEG_SUP) | (cat == C.C_VEG_UNSUP)
    apex = C.apexes(top_hag, veg)
    sc = C.scenarios(hi, lo, dem, cat, footprint, base3, trunks, apex)
    sc5 = C.scenarios(hi, lo, dem, cat5, footprint, base5, trunks, apex)
    sc["S2w"] = sc5["S2"]
    sc["S2s"] = C.scenarios(hi, lo, dem, cats, footprint, base3, trunks, apex)["S2"]

    G.clear()
    G.update(sc=sc, tr=tr, dem=dem, cat=cat, tx=t["x"], ty=t["y"], tz=t["z"], eye=ref["eye"], cc=ref["cc"])
    cells = [tuple(x) for x in np.argwhere(inwin)]
    res = {s: {0: None, 1: None} for s in SCEN}
    msk = {s: {} for s in SCEN}
    fst = {s: {} for s in SCEN}

    def run(tasks):
        chunks = []
        for scen, gi, cl in tasks:
            for k in range(0, len(cl), 400):
                chunks.append((scen, gi, cl[k:k + 400]))
        parts = {}
        with mp.get_context("fork").Pool(pool_n) as pool:
            for scen, gi, o, m, f in pool.imap(classify, chunks):
                parts.setdefault((scen, gi), []).append((o, m, f))
        for (scen, gi), ps in parts.items():
            yield scen, gi, np.concatenate([p[0] for p in ps]), np.concatenate([p[1] for p in ps]), \
                np.concatenate([p[2] for p in ps])

    t0 = time.perf_counter()
    lines = {}
    # S0 in full, both gap scenarios.
    for scen, gi, o, m, f in run([("S0", 0, cells), ("S0", 1, cells)]):
        res[scen][gi], msk[scen][gi], fst[scen][gi] = o, m, f
    lines["S0"] = 2 * len(cells)
    # Other scenarios only remove or shrink obstacles, so an S0-visible line stays visible:
    # compute only lines that are not visible in S0 (verified below on a sample).
    rng = np.random.default_rng(20261223)
    idx_nv = {gi: np.flatnonzero(res["S0"][gi] != vs.VISIBLE) for gi in (0, 1)}
    vis0 = np.flatnonzero(res["S0"][0] == vs.VISIBLE)
    check = rng.choice(vis0, min(300, vis0.size), replace=False) if vis0.size else np.array([], int)
    tasks = [(s, gi, [cells[i] for i in idx_nv[gi]]) for s in SCEN[1:] for gi in (0, 1)]
    shortcut_viol = {}
    for scen, gi, o, m, f in run(tasks):
        full = np.full(len(cells), vs.VISIBLE, np.uint8)
        mm = np.zeros(len(cells), np.uint16)
        ff = np.full(len(cells), np.nan, np.float32)
        full[idx_nv[gi]], mm[idx_nv[gi]], ff[idx_nv[gi]] = o, m, f
        res[scen][gi], msk[scen][gi], fst[scen][gi] = full, mm, ff
        lines[scen] = lines.get(scen, 0) + len(o)
    # shortcut check: S0-visible sample, computed directly
    for scen, gi, o, m, f in run([(s, 0, [cells[i] for i in check]) for s in SCEN[1:]]):
        shortcut_viol[scen] = int((o != vs.VISIBLE).sum())
    t_lines = time.perf_counter() - t0
    print(f"  lines {lines} in {t_lines:.0f} s", flush=True)

    def five(s):
        a, b = res[s][0], res[s][1]
        o = np.where(a == b, a, vs.UNKNOWN).astype(np.uint8)
        o[(a == 0) | (b == 0)] = 0
        return o

    rr, cc = np.array([c[0] for c in cells]), np.array([c[1] for c in cells])
    land = ~water[rr, cc]
    classes = {s: five(s) for s in SCEN}
    out = ROOT / "data/derived/canopy"
    np.savez_compressed(out / f"{name}.npz", rows=rr, cols=cc, land=land,
                        **{f"cls_{s}": classes[s] for s in SCEN},
                        **{f"g{gi}_{s}": res[s][gi] for s in SCEN for gi in (0, 1)},
                        mask_S0=msk["S0"][0], mask_S2=msk["S2"][0], first_S0=fst["S0"][0], first_S2=fst["S2"][0],
                        cat=cat, base3=base3.astype(np.float32), top_hag=top_hag, n=st["n"].astype(np.uint16),
                        n_ground=st["n_ground"].astype(np.uint16), trunks=trunks, apex=apex, inwin=inwin,
                        transform=np.array(tr)[:6])
    # --- checks against the reference ------------------------------------------------------------
    checks = {"S0_gaps_filled_equals_reference": bool(np.array_equal(res["S0"][0], ref_hi[rr, cc])),
              "S0_gaps_empty_equals_reference": bool(np.array_equal(res["S0"][1], ref_lo[rr, cc])),
              "S0_five_state_equals_reference": bool(np.array_equal(classes["S0"], ref5[rr, cc])),
              "shortcut_sample_size": int(check.size), "shortcut_violations": shortcut_viol}
    # engine difference: exact-engine terrain (T) against the Slice 1 terrain-only classes (GDAL-based)
    tt = classes["T"]
    checks["terrain_exact_vs_slice1"] = {
        "cells": int(land.sum()), "agree": int((tt[land] == terr[rr, cc][land]).sum()),
        "slice1_visible_exact_blocked": int(((terr[rr, cc] == 1) & (tt == 2) & land).sum()),
        "slice1_blocked_exact_visible": int(((terr[rr, cc] == 2) & (tt == 1) & land).sum())}

    # --- summaries ---------------------------------------------------------------------------------
    names = {1: "visible", 2: "blocked", 3: "unknown", 5: "eye_inside", 0: "no_data"}
    summ = {s: {names[k]: int((classes[s][land] == k).sum()) for k in names} for s in SCEN}
    trans = {}
    for s in SCEN[1:]:
        m = {}
        for a in (1, 2, 3, 5):
            for b in (1, 2, 3, 5):
                n = int(((classes["S0"] == a) & (classes[s] == b) & land).sum())
                if n and a != b:
                    m[f"{names[a]}->{names[b]}"] = n
        trans[s] = m
    # Blockers of S0-blocked lines (gaps filled): which categories block, and are they all vegetation?
    blk = (res["S0"][0] == vs.BLOCKED) & land
    mk = msk["S0"][0][blk].astype(np.int64)
    vbits = (1 << C.C_VEG_SUP) | (1 << C.C_VEG_UNSUP)
    blockers = {"lines": int(blk.sum())}
    for k, nm in C.CATEGORY_NAMES.items():
        blockers[f"involves: {nm}"] = int(((mk >> k) & 1).sum())
    blockers["involves: terrain"] = int(((mk & C.TERRAIN_BIT) > 0).sum())
    blockers["only vegetation-like"] = int(((mk & ~vbits) == 0).sum())
    blockers["only supported vegetation-like"] = int(((mk & ~(1 << C.C_VEG_SUP)) == 0).sum())
    blockers["no vegetation-like"] = int(((mk & vbits) == 0).sum())
    blockers["only footprints (+terrain)"] = int(((mk & ~((1 << C.C_HARD) | C.TERRAIN_BIT)) == 0).sum())
    blockers["nearest blocker within 100 ft of the eye"] = int((fst["S0"][0][blk] <= NEAR_FT).sum())
    # evidence inventory over the window's own cells
    wc = inwin & ~water
    vv = (cat == C.C_VEG_SUP) | (cat == C.C_VEG_UNSUP)
    ev = {"cells": int(wc.sum()), "category_cells": {C.CATEGORY_NAMES[k]: int(((cat == k) & wc).sum()) for k in C.CATEGORY_NAMES},
          "category_cells_5x5_base": {C.CATEGORY_NAMES[k]: int(((cat5 == k) & wc).sum()) for k in (C.C_VEG_SUP, C.C_VEG_UNSUP)},
          "category_cells_strict": {C.CATEGORY_NAMES[k]: int(((cats == k) & wc).sum()) for k in (C.C_VEG_SUP, C.C_VEG_UNSUP)},
          "obstacle_returns_3x3_in_supported_p10_p50_p90":
              np.percentile(C.nbr_sum(st["n_obst"])[(cat == C.C_VEG_SUP) & wc], [10, 50, 90]).tolist()
              if ((cat == C.C_VEG_SUP) & wc).any() else None,
          "ground_level_returns_3x3_in_supported_p10_p50_p90":
              np.percentile(C.nbr_sum(st["n_ground"])[(cat == C.C_VEG_SUP) & wc], [10, 50, 90]).tolist()
              if ((cat == C.C_VEG_SUP) & wc).any() else None,
          "returns_per_cell_p10_p50_p90": np.percentile(st["n"][wc], [10, 50, 90]).tolist(),
          "ground_level_returns_per_cell_in_veg_p10_p50_p90":
              np.percentile(st["n_ground"][wc & vv], [10, 50, 90]).tolist() if (wc & vv).any() else None,
          "inventory_trees_in_region": len(recs),
          "inventory_trees_in_window": int((trunks & inwin).sum()),
          "presumed_apex_cells_in_window": int((apex & inwin).sum())}
    sup = (cat == C.C_VEG_SUP) & wc
    if sup.any():
        b = base3[sup]
        ev["crown_base_ft_supported_p10_p50_p90"] = np.percentile(b, [10, 50, 90]).round(1).tolist()
        ev["crown_base_supported_share_above"] = {f"{h} ft": float((b > h).mean()) for h in (5.25, 8, 12, 20)}
        ev["crown_top_ft_supported_p10_p50_p90"] = np.percentile(top_hag[sup], [10, 50, 90]).round(1).tolist()
    uns = (cat == C.C_VEG_UNSUP) & wc
    if uns.any():
        ev["crown_top_ft_unsupported_p10_p50_p90"] = np.percentile(top_hag[uns], [10, 50, 90]).round(1).tolist()
        ev["unsupported_lowest_return_ft_p10_p50_p90"] = np.nanpercentile(
            np.where(np.isfinite(base3[uns]), base3[uns], np.nan), [10, 50, 90]).round(1).tolist() \
            if np.isfinite(base3[uns]).any() else None
    # Vertical distribution of every kept return, by the category of its cell (window cells only).
    pin = wc[pts["r"], pts["c"]]
    pc = cat[pts["r"], pts["c"]][pin]
    ph = pts["hag"][pin]
    pm = (pts["nr"][pin] > 1)
    edges = [-1e9, 1, 3, 6, 12, 20, 30, 45, 60, 90, 1e9]
    lab = ["<=1", "1-3", "3-6", "6-12", "12-20", "20-30", "30-45", "45-60", "60-90", ">90"]
    vert = {}
    for k in (C.C_HARD, C.C_VEG_SUP, C.C_VEG_UNSUP, C.C_SOLID, C.C_MIXED):
        sel = pc == k
        if sel.sum() == 0:
            continue
        hcount = np.histogram(ph[sel], edges)[0]
        vert[C.CATEGORY_NAMES[k]] = {"returns": int(sel.sum()),
                                     "share_by_height_ft": dict(zip(lab, (hcount / sel.sum()).round(4).tolist())),
                                     "multi_return_pulse_share": float(pm[sel].mean())}
    ev["vertical_distribution"] = vert

    traces = trace_examples(name, cells, classes, res, msk, fst, cat, base3, top_hag, st, pts, sc, tr, t, ref, land)
    return {"rule": wdef["rule"], "region_cells": int(dem.size), "window_cells": len(cells), "land_cells": int(land.sum()),
            "region_bounds": bounds, "returns_read": int(pts["r"].size), "seconds": {
                "laz": round(t_laz, 1), "lines": round(t_lines, 1), "total": round(time.perf_counter() - t_start, 1)},
            "lines": lines, "checks": checks, "classes_land": summ, "transitions_from_S0_land": trans,
            "S0_blockers_gaps_filled_land": blockers, "evidence": ev}, traces


# --- traced rays -----------------------------------------------------------------------------

def trace(cell, scen, sc, cat, base3, top_hag, st, pts_by_cell, tr, t, ref, dem):
    r, c = cell
    top, bot = sc[scen][0], sc[scen][2]
    x, y = tr.c + 1.5 * (c + 0.5), tr.f - 1.5 * (r + 0.5)
    res = C.interval_line(top, bot, dem, tr, t["x"], t["y"], t["z"], x, y, ref["eye"], ref["cc"])
    d = res["d"]
    out = []
    for i in np.flatnonzero(res["hit"]):
        R, Cc = int(res["rows"][i]), int(res["cols"][i])
        dist = (1 - 0.5 * (res["ta"][i] + res["tb"][i])) * d
        hl = 0.5 * (res["fmin"][i] + res["fmax"][i]) - float(dem[R, Cc])
        h = pts_by_cell.get((R, Cc), np.array([]))
        out.append({"from_eye_ft": round(float(dist), 1), "line_above_ground_ft": round(float(hl), 1),
                    "category": C.CATEGORY_NAMES[int(cat[R, Cc])],
                    "top_ft": round(float(top_hag[R, Cc]), 1) if np.isfinite(top_hag[R, Cc]) else None,
                    "crown_base_3x3_ft": round(float(base3[R, Cc]), 1) if np.isfinite(base3[R, Cc]) else None,
                    "returns": int(st["n"][R, Cc]), "ground_level_returns": int(st["n_ground"][R, Cc]),
                    "return_heights_ft": sorted(round(float(v), 1) for v in h)[:40]})
    return {"blocked": res["blocked"], "distance_ft": round(d, 1), "blocking_cells": out}


def trace_examples(name, cells, classes, res, msk, fst, cat, base3, top_hag, st, pts, sc, tr, t, ref, land):
    rng = np.random.default_rng(7)
    s0, s1, s2 = classes["S0"], classes["S1"], classes["S2"]
    groups = {
        "S0 blocked -> S2 visible": (s0 == 2) & (s2 == 1),
        "S0 eye inside -> S2 visible (observer under a crown)": (s0 == 5) & (s2 == 1),
        "S0 blocked, S1 visible, S2 still blocked": (s0 == 2) & (s1 == 1) & (s2 == 2),
        "blocked in every vegetation scenario": (s0 == 2) & (s1 == 2),
        "S0 blocked -> S2 unknown": (s0 == 2) & (s2 == 3),
    }
    want = {k: 3 for k in groups}
    picks = []
    for k, m in groups.items():
        idx = np.flatnonzero(m & land)
        for i in rng.choice(idx, min(want[k], idx.size), replace=False) if idx.size else []:
            picks.append((k, int(i)))
    need = set()
    for _, i in picks:
        for scen in ("S0", "S2"):
            r = C.interval_line(sc[scen][0], sc[scen][2], G["dem"], tr, t["x"], t["y"], t["z"],
                                tr.c + 1.5 * (cells[i][1] + 0.5), tr.f - 1.5 * (cells[i][0] + 0.5), ref["eye"], ref["cc"])
            for j in np.flatnonzero(r["hit"]):
                need.add((int(r["rows"][j]), int(r["cols"][j])))
    flat = pts["r"].astype(np.int64) * 100000 + pts["c"]
    want_flat = np.array([a * 100000 + b for a, b in need], np.int64)
    sel = np.isin(flat, want_flat)
    pbc = {}
    for a, b, h in zip(pts["r"][sel], pts["c"][sel], pts["hag"][sel]):
        pbc.setdefault((int(a), int(b)), []).append(h)
    pbc = {k: np.array(v) for k, v in pbc.items()}
    to_ll = pyproj.Transformer.from_crs(7599, 4326, always_xy=True).transform
    out = []
    for k, i in picks:
        r, c = cells[i]
        x, y = tr.c + 1.5 * (c + 0.5), tr.f - 1.5 * (r + 0.5)
        lon, lat = to_ll(x, y)
        e = {"window": name, "group": k, "x": round(x, 2), "y": round(y, 2), "lat": round(lat, 6), "lon": round(lon, 6),
             "classes": {s: int(classes[s][i]) for s in SCEN},
             "observer_cell": {"category": C.CATEGORY_NAMES[int(cat[r, c])],
                               "top_ft": None if not np.isfinite(top_hag[r, c]) else round(float(top_hag[r, c]), 1),
                               "crown_base_3x3_ft": None if not np.isfinite(base3[r, c]) else round(float(base3[r, c]), 1)}}
        for scen in ("S0", "S2"):
            e[scen] = trace((r, c), scen, sc, cat, base3, top_hag, st, pbc, tr, t, ref, G["dem"])
        out.append(e)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--windows", default=None)
    a = ap.parse_args()
    out = ROOT / "data/derived/canopy"
    man = json.loads((ROOT / "data/derived/solid_column/manifest.json").read_text())
    s2man = ROOT / "data/derived/slice2/manifest.json"
    if man["inputs"]["slice2_manifest"]["sha256"] != handoff.sha256(s2man):
        raise SystemExit("the solid-column reference was not made from the current Slice 2 manifest")
    for k in ("surface_gaps_filled", "surface_gaps_empty", "dem"):
        if handoff.sha256(ROOT / man["inputs"][k]["path"]) != man["inputs"][k]["sha256"]:
            raise SystemExit(f"{k} differs from the input the reference used")
    for p, v in man["outputs"].items():
        if handoff.sha256(ROOT / "data/derived/solid_column" / p) != v["sha256"]:
            raise SystemExit(f"{p} differs from the reference manifest")
    ref = {"target": man["model"]["target"], "eye": man["model"]["eye_ft"], "cc": man["model"]["curvature_refraction"]}
    wins = windows(ref["target"])
    names = a.windows.split(",") if a.windows else list(wins)
    report = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "code_sha256": {f"src/{n}": handoff.sha256(ROOT / "src" / n)
                              for n in ("canopy.py", "canopy_experiment.py", "canopy_audit.py", "solid_column.py")},
              "reference_manifest_sha256": handoff.sha256(ROOT / "data/derived/solid_column/manifest.json"),
              "parameters": {"ground_level_ft": C.GROUND_LEVEL_FT, "veg_min_top_ft": C.VEG_MIN_TOP_FT,
                             "veg_min_multi_share": C.VEG_MIN_MULTI, "solid_max_multi_share": C.SOLID_MAX_MULTI,
                             "crown_base": "3x3 min of lowest non-ground return > 1 ft; supported if >= 1 ground-level "
                                           "return in the cell and >= 3 in the 3x3 (S2w: 5x5, >= 5; S2s: 3x3 with "
                                           ">= 5 ground-level and >= 5 obstacle returns)",
                             "footprint_dilation_cells": 1, "apex": "5x5 local maximum of vegetation-like top > 15 ft",
                             "eye_ft": ref["eye"], "curvature_refraction": ref["cc"], "target": ref["target"],
                             "workers": a.workers},
              "windows": {}}
    traces = []
    for n in names:
        print(f"{n} ...", flush=True)
        r, tcs = run_window(n, wins[n], a.workers, ref)
        report["windows"][n] = r
        traces += tcs
        print(json.dumps({k: r[k] for k in ("window_cells", "seconds", "checks")}, default=float), flush=True)
        print(json.dumps(r["classes_land"]), flush=True)
    report["peak_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    report["children_peak_rss_bytes"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * 1024
    tag = "" if a.windows is None else "_" + "_".join(names)
    (out / f"experiment{tag}.json").write_text(json.dumps(report, indent=1, default=float))
    (out / f"traces{tag}.json").write_text(json.dumps(traces, indent=1, default=float))


if __name__ == "__main__":
    main()
