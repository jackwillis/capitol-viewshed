"""US 151 strip inside the analysis area: 1.5 ft Slice 2 vs the vendor 3 ft MSHR on identical observers (#13).

Research only, local only (#8). The pilot for labelling a first preview outside the analysis area, where
only the vendor's 3 ft maximum-surface-height raster exists. Inside the area both surfaces exist, so the
same observers can be run on each with the same code and settings:

- Observers: the `strip-1` lattice points inside the analysis area (block-corner cells of the 6 ft lattice
  within 100 ft of the US 151 centre lines, 4,000 ft and more from the dome). They are also the phase (0, 0)
  observers of the landmark batch runner, so both computations use the same cells.
- Statue-tip line: `corridor_strip.classify`, unchanged, with `corridor_run.Context()` (Slice 2) and
  `Context(force_mshr=True)` (the vendor raster everywhere but the Capitol's +-120 ft). Both gap scenarios;
  unknown where they differ. The Slice 2 answers must equal the saved strip-1 answers.
- Dome extent: `landmark_batch` (engine shared-chords) on a window around the points, restricted to the same
  cells, with the Slice 2 "gaps filled" surface and with the vendor surface ("gaps filled", strip processing)
  outside the Capitol mask (`landmark_resolution.vendor`).
- Missing coverage along each sightline: for each surface, the cells on the statue-tip line with no return
  (Slice 2 highest-return NaN; vendor MSHR NaN), cells in missing tiles and DEM nodata; for the dome
  extent, whether lines from the observer to the dome axis and +-30 / 60 ft across it cross a cell where
  the vendor tile is missing (such cells take the 1.5 ft surface, so the observer is flagged).

Run: scripts/in-container.sh python -I src/corridor_resolution.py --workers 4
Writes data/derived/corridor_resolution/ (gitignored).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corridor_pilot as CP          # noqa: E402
import corridor_run as CR            # noqa: E402
import corridor_strip as CS          # noqa: E402
import landmark_batch as B           # noqa: E402
import landmark_extent as L          # noqa: E402
import landmark_resolution as LR     # noqa: E402
import solid_column as S             # noqa: E402

ROOT = CP.ROOT
OUT = ROOT / "data/derived/corridor_resolution"
X0, Y0, CELL, NA = 814500.0, 486000.0, 1.5, 7500
CODES = {1: "visible", 2: "blocked", 3: "unknown", 5: "eye inside", 6: "unknown (missing data)", 7: "no elevation"}


def points():
    d = np.load(ROOT / "data/derived/corridor_strip/segment_4000_31000.npz")
    ins = (d["R"] >= 0) & (d["R"] < NA) & (d["C"] >= 0) & (d["C"] < NA)
    return {k: d[k][ins] for k in d.files}, int(ins.size)


def gap_mosaics(ctx, vendor):
    """1.5 ft mosaics: 1 where the surface has no return, 0 where it has one, NaN in a missing tile."""
    src = ctx.src

    def get(name):
        if vendor:
            m = src._mshr_raw(name)
            if m is None:
                return None
            a = np.repeat(np.repeat(np.isnan(m), 2, 0), 2, 1)
        else:
            if not src.in_study(name):
                return None
            a = np.isnan(src.slice2("raw", name))
        return a.astype(np.float32)
    return CR.Mosaic(get, src.x0, src.y1, src.shape, cache=64)


def line_coverage(ctx, gaps, ox, oy):
    """No-return and missing-tile cells on the statue-tip line, with their distances from the observer."""
    dem = ctx.dem_m
    tgt = ctx.tgt
    s = S.exact_line(ctx.getters[("gaps filled", "capped")], dem, dem.tr, tgt[0], tgt[1], tgt[2], ox, oy,
                     ctx.eye, ctx.cc)
    g = gaps[s["rows"], s["cols"]]
    z = dem[s["rows"], s["cols"]]
    dist = (1 - 0.5 * (s["ta"] + s["tb"])) * s["d"]
    chord = (s["tb"] - s["ta"]) * s["d"]
    nog = g == 1
    runs, best, cur = 0, 0.0, 0.0
    for v, c in zip(nog, chord):
        cur = cur + c if v else 0.0
        best = max(best, cur)
    return {"cells": int(len(g)), "no_return_ft": float(chord[nog].sum()), "no_return_longest_ft": float(best),
            "no_return_first_500ft_ft": float(chord[nog & (dist < 500)].sum()),
            "missing_tile_cells": int(np.isnan(g).sum()), "dem_nodata_cells": int((~np.isfinite(z)).sum())}


def tip_lines(pts, force_mshr):
    ctx = CR.Context(force_mshr)
    gaps = gap_mosaics(ctx, force_mshr)
    res, cov = [], []
    for ox, oy in zip(pts["x"], pts["y"]):
        r = CS.classify(ctx, ox, oy)
        fb = r.get("scenarios", {}).get("gaps empty", {}).get("first_blocker_from_observer_ft", np.nan)
        fbf = r.get("scenarios", {}).get("gaps filled", {}).get("first_blocker_from_observer_ft", np.nan)
        res.append((CS.STATES[r["terrain"]], CS.STATES[r["surface"]], fbf, fb))
        cov.append(line_coverage(ctx, gaps, ox, oy))
    a = np.array(res, float)
    return {"terrain": a[:, 0].astype(np.uint8), "surface": a[:, 1].astype(np.uint8),
            "first_blocker_filled": a[:, 2], "first_blocker_empty": a[:, 3]}, cov


def dome_window(pts):
    br, bc = pts["R"] // 4, pts["C"] // 4
    b0r, b1r, b0c, b1c = int(br.min()), int(br.max()), int(bc.min()), int(bc.max())
    d = B.load_windows()["east_washington"]
    win = {k: d[k] for k in ("stride_cells", "res_ft", "sample_every", "scenario")}
    win.update(key="us151_inside_pilot", tag_water=False,
               name="US 151 strip points inside the analysis area (strip-1 cells only)",
               bounds=[X0 + 6 * b0c, Y0 - 6 * (b1r + 1), X0 + 6 * (b1c + 1), Y0 - 6 * b0r])
    assert win["stride_cells"] == 4
    return win


def strip_cells(P, pts):
    r = np.round((P.tr.f - pts["y"]) / CELL - 0.5).astype(int)
    c = np.round((pts["x"] - P.tr.c) / CELL - 0.5).astype(int)
    i, j = (r - P.rows[0]), (c - P.cols[0])
    assert (i % 4 == 0).all() and (j % 4 == 0).all(), "strip cells are not on the window's lattice"
    k = (i // 4) * P.grid_shape[1] + (j // 4)
    order = np.argsort(k)
    return k[order], order


def corridor_holes(P, holes, pts, order, offsets=(-60, -30, 0, 30, 60)):
    """For each observer (in `order`), whether lines to the dome axis and +-offsets across it cross a hole."""
    ax = np.array(P.axis_xy, float)
    flag = np.zeros(len(order), bool)
    for q, n in enumerate(order):
        o = np.array([pts["x"][n], pts["y"][n]])
        v = ax - o
        L_ = np.hypot(*v)
        perp = np.array([-v[1], v[0]]) / L_
        t = np.linspace(0, 1, int(L_ / 1.5) + 2)
        for off in offsets:
            e = ax + off * perp
            xy = o[None, :] + t[:, None] * (e - o)[None, :]
            rr = np.floor((P.tr.f - xy[:, 1]) / CELL).astype(int)
            cc = np.floor((xy[:, 0] - P.tr.c) / CELL).astype(int)
            ok = (rr >= 0) & (rr < holes.shape[0]) & (cc >= 0) & (cc < holes.shape[1])
            if (~ok).any() or holes[rr[ok], cc[ok]].any():
                flag[q] = True
                break
    return flag


def xtab(a, b, names=CODES):
    t = {}
    key = lambda u: u if isinstance(u, str) else names.get(int(u), int(u))   # noqa: E731
    for u, v in zip(a, b):
        k = f"{key(u)} -> {key(v)}"
        t[k] = t.get(k, 0) + 1
    return dict(sorted(t.items(), key=lambda kv: -kv[1]))


def raw_classes(d):
    """Dome classes without the tip-unknown override (applied per surface from its own tip line)."""
    G = B.GROUPS.index(L.DOME_GROUP)
    ev = d["status"] == 0
    ref, vis, vr = d["ref_deg2"][:, G], d["vis_deg2"][:, G], d["vis_rays"][:, G]
    frac = np.where(ref > 0, vis / np.where(ref > 0, ref, 1), 0)
    c = np.full(len(ev), "inside", object)
    c[ev & ~(ref > 0)] = "not_in_view"
    hidden = ev & (ref > 0) & ((frac < 0.01) | (vr < 3))
    c[hidden] = "blocked"
    c[ev & (ref > 0) & ~hidden] = "measured"
    return c, frac


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    pts, n_strip = points()
    rec = {"observers": int(pts["x"].size), "strip_points_total": n_strip,
           "along_ft": [float(pts["along"].min()), float(pts["along"].max())]}

    # Statue-tip lines on both surfaces
    t1 = time.perf_counter()
    tip15, cov15 = tip_lines(pts, False)
    tipV, covV = tip_lines(pts, True)
    rec["tip_seconds"] = time.perf_counter() - t1
    rec["tip_check_slice2_equals_strip1"] = bool(np.array_equal(tip15["surface"], pts["surface"]))
    rec["tip_check_terrain_equal"] = bool(np.array_equal(tip15["terrain"], tipV["terrain"]))
    rec["tip_xtab_slice2_to_vendor"] = xtab(tip15["surface"], tipV["surface"])

    def covsum(cov, sel=None):
        sel = np.ones(len(cov), bool) if sel is None else sel
        c = [x for x, s in zip(cov, sel) if s]
        if not c:
            return {"lines": 0}
        nr = np.array([x["no_return_ft"] for x in c]); lg = np.array([x["no_return_longest_ft"] for x in c])
        n5 = np.array([x["no_return_first_500ft_ft"] for x in c])
        return {"lines": len(c), "lines_with_no_return_cells": int((nr > 0).sum()),
                "no_return_ft_median": float(np.median(nr)), "no_return_ft_p90": float(np.percentile(nr, 90)),
                "no_return_longest_ft_max": float(lg.max()), "lines_with_no_return_in_first_500ft": int((n5 > 0).sum()),
                "lines_crossing_missing_tiles": int(sum(x["missing_tile_cells"] > 0 for x in c)),
                "lines_with_dem_nodata": int(sum(x["dem_nodata_cells"] > 0 for x in c))}
    dis = tip15["surface"] != tipV["surface"]
    rec["tip_line_coverage"] = {"slice2": covsum(cov15), "vendor": covsum(covV),
                                "slice2_where_answers_differ": covsum(cov15, dis),
                                "vendor_where_answers_differ": covsum(covV, dis)}
    both_blocked = (tip15["surface"] == 2) & (tipV["surface"] == 2)
    fb15, fbV = tip15["first_blocker_empty"][both_blocked], tipV["first_blocker_empty"][both_blocked]
    rec["tip_first_blocker_where_both_blocked"] = {
        "n": int(both_blocked.sum()), "slice2_median_ft": float(np.nanmedian(fb15)) if fb15.size else None,
        "vendor_median_ft": float(np.nanmedian(fbV)) if fbV.size else None,
        "vendor_nearer_share": float(np.nanmean(fbV < fb15 - 1)) if fb15.size else None}

    # Dome extent on both surfaces, same cells
    win = dome_window(pts)
    rec["dome_window_bounds"] = win["bounds"]
    P = B.Prepared(win, sample=False)
    cells, order = strip_cells(P, pts)
    P.cells = cells
    scen0 = P.scenario
    t2 = time.perf_counter()
    B.run(P, OUT / "dome_slice2", engine="shared-chords", workers=a.workers, log=lambda *x, **k: None)
    d15 = B.merge(P, OUT / "dome_slice2")
    rec["dome_seconds_slice2"] = time.perf_counter() - t2
    full0 = P.full
    P.full, holes = LR.vendor(P, allow_holes=True)
    P.scenario = f"{scen0}; surface vendor 3 ft (corridor resolution pilot)"
    rec["vendor_hole_cells_in_read_window"] = int(holes.sum())
    flag = corridor_holes(P, holes, pts, order)
    t3 = time.perf_counter()
    B.run(P, OUT / "dome_vendor", engine="shared-chords", workers=a.workers, log=lambda *x, **k: None)
    dV = B.merge(P, OUT / "dome_vendor")
    rec["dome_seconds_vendor"] = time.perf_counter() - t3
    rec["cells_changed_outside_mask"] = float(np.mean(P.full[~P.mask] != full0[~P.mask]))
    rec["observers_whose_dome_lines_cross_a_missing_vendor_tile"] = int(flag.sum())

    c15, f15 = raw_classes(d15)
    cV, fV = raw_classes(dV)
    tip15o, tipVo = tip15["surface"][order], tipV["surface"][order]
    c15 = np.where((c15 != "inside") & (tip15o == 3), "unknown", c15)
    cV = np.where((cV != "inside") & (tipVo == 3), "unknown", cV)
    use = ~flag
    rec["dome_xtab_slice2_to_vendor"] = xtab(c15[use], cV[use], {})
    both = use & (d15["status"] == 0) & (dV["status"] == 0)
    df = fV[both] - f15[both]
    meas = both & (c15 == "measured")
    G = {n: i for i, n in enumerate(B.GROUPS)}
    parts = {}
    for nme in B.GROUPS:
        va, vb = d15["vis_deg2"][both, G[nme]], dV["vis_deg2"][both, G[nme]]
        dv = vb - va
        parts[nme] = {"mean_visible_deg2_slice2": float(np.nanmean(va)), "mean_visible_deg2_vendor": float(np.nanmean(vb)),
                      "share_less_visible": float(np.mean(dv < -1e-9)), "share_more_visible": float(np.mean(dv > 1e-9))}
    rec["dome_matched"] = int(both.sum())
    rec["dome_fraction_change"] = {"mean": float(df.mean()), "mean_abs": float(np.abs(df).mean()),
                                   "p90_abs": float(np.percentile(np.abs(df), 90)),
                                   "share_lower": float((df < -1e-9).mean()), "share_higher": float((df > 1e-9).mean()),
                                   "where_slice2_measured": {"n": int(meas.sum()),
                                                             "mean": float((fV[meas] - f15[meas]).mean()) if meas.any() else None}}
    rec["dome_parts"] = parts
    al = pts["along"][order]
    bands = {}
    for lo in range(4000, int(al.max()) + 500, 500):
        s = use & (al >= lo) & (al < lo + 500)
        if s.any():
            bands[f"{lo}-{lo + 500}"] = {"observers": int(s.sum()),
                                         "measured_slice2": int((c15[s] == "measured").sum()), "measured_vendor": int((cV[s] == "measured").sum()),
                                         "tip_visible_slice2": int((tip15o[s] == 1).sum()), "tip_visible_vendor": int((tipVo[s] == 1).sum()),
                                         "eye_inside_slice2": int((c15[s] == "inside").sum()), "eye_inside_vendor": int((cV[s] == "inside").sum())}
    rec["by_distance"] = bands
    rec["seconds_total"] = time.perf_counter() - t0
    np.savez_compressed(OUT / "pilot.npz", order=order, x=pts["x"][order], y=pts["y"][order], along=al,
                        tip_slice2=tip15o, tip_vendor=tipVo, dome_slice2=c15.astype("U12"), dome_vendor=cV.astype("U12"),
                        frac_slice2=f15, frac_vendor=fV, vendor_hole_flag=flag)
    (OUT / "results.json").write_text(json.dumps(rec, indent=1))
    print(json.dumps(rec, indent=1))


if __name__ == "__main__":
    main()
