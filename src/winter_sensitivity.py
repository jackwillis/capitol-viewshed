"""Bounded vegetation sensitivity of the Capitol view score (#11, #13). Research only.

A sensitivity scenario, not a winter prediction and not a bound on the truth. The April 2024
survey is already leaf-off; what changes here is how its tree-like cells obstruct. Target, parts,
eye (5.25 ft), curvature, observers, render step and score are those of the saved landmark runs.

Cases (cells are canopy.categories, unchanged; footprints dilated one cell; the Capitol is never changed)
  solid          every raised cell is a column from the ground (the saved runs; recomputed as a check)
  trees_removed  vegetation-like cells outside footprints go to the DEM. Kept: footprints, solid-like,
                 mixed, low and gap cells
  trees_narrow   as trees_removed, but only where pulses also reached the ground ("supported")
  trees_broad    as trees_removed, and mixed (20-50% multiple-return) cells go too
  crown          supported cells whose crown base is above the eye hang as [base, top], open below;
                 inventory trunks stay solid; every other cell is as in `solid` (canopy's S2)
  crown_strict   the same with canopy's stricter evidence for clearance (S2s)

Gap rules (cells with no kept return): `filled` and `empty` are Slice 2's surfaces; `refilled`
re-bounds the filled ones from the case's own remaining cells (hard_obstacles.refill_gaps), so that a
gap no longer keeps the height of a removed tree. They are assumptions, not bounds.

Engines. Column cases use the unchanged compiled-scan engine. `raised-crown` (view_raised, below) adds
hanging crowns to landmark_extent.render's walk. No file that a saved run key hashes is edited.

Run: CAPITOL_IMAGE=capitol-atlas:scan ... python -I src/winter_sensitivity.py --window square --workers 6
Writes data/derived/winter/ (gitignored, not for publication: #8).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
import tomllib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import canopy as C  # noqa: E402
import hard_obstacles as HO  # noqa: E402
import landmark_batch as B  # noqa: E402
import landmark_extent as L  # noqa: E402
import landmark_scan as LS  # noqa: E402,F401  (adds compiled-scan to the runner)

ROOT = B.ROOT
OUT = ROOT / "data/derived/winter"
WINDOWS = ("square", "east_washington", "west_washington", "shoreline_olin")
ENGINE = "raised-crown"
COLUMN_RUNS = [("solid", "filled"), ("solid", "empty"), ("trees_removed", "filled"), ("trees_removed", "refilled"),
               ("trees_removed", "empty"), ("trees_narrow", "refilled"), ("trees_broad", "refilled")]
CROWN_RUNS = [(c, g) for c in ("crown", "crown_strict") for g in ("filled", "empty")]
CODE = ("src/winter_sensitivity.py", "src/canopy.py", "src/hard_obstacles.py", "src/surface.py",
        "src/canopy_experiment.py", "src/canopy_audit.py")


# --- geometry ---------------------------------------------------------------------------------

def removed_cells(case, cat):
    """The cells a case lowers to the DEM."""
    kinds = {"solid": (), "trees_removed": (C.C_VEG_SUP, C.C_VEG_UNSUP), "trees_narrow": (C.C_VEG_SUP,),
             "trees_broad": (C.C_VEG_SUP, C.C_VEG_UNSUP, C.C_MIXED)}[case]
    return np.isin(cat, kinds)


def column_surface(case, gap_rule, filled, empty, dem, cat, mask, water, grow):
    """The case's surface. filled / empty: the saved scenes' surfaces under the two gap rules."""
    gone = removed_cells(case, cat) & ~mask
    base = empty if gap_rule == "empty" else filled
    top = np.where(gone, dem, base).astype(np.float32)
    if gap_rule == "refilled":
        top = np.where(mask, base, HO.refill_gaps(top, (cat == C.C_GAP) & ~mask, dem, water, grow))
    return np.ascontiguousarray(top.astype(np.float32))


def hanging_crowns(cat, base_ft, trunks, mask, eye):
    """Cells that hang as [base, top]. A crown whose base is not above the eye stays a solid column, so
    "eye inside" keeps its meaning (as canopy.eye_inside)."""
    return (cat == C.C_VEG_SUP) & ~trunks & ~mask & (np.nan_to_num(base_ft, nan=0.0) > eye)


# --- the raised-crown view --------------------------------------------------------------------

def render_raised(columns, hang, bottom, top, tr, ox, oy, eye_z, phis, els, smax, cc):
    """First obstacle hit by each ray: a column of `columns` (exactly landmark_extent.render), or a
    hanging crown occupying [bottom, top] where `hang`. Under a hanging crown `columns` is the ground.

    The chord's two ends decide, as in render: the line passes over the crown if it is at or above the top
    at both, and under it if it is at or below the bottom at both (exact: its height is convex in distance);
    otherwise it meets the crown. Unlike a column, a crown does not block every lower ray,
    so rays are tested against each crown chord rather than against a running maximum.
    Returns rows, cols, heights as render does (crown heights are the line's, at entry)."""
    c = L.curvature_c(cc)
    t = np.tan(np.asarray(els, float))
    if np.any(np.diff(t) <= 0):
        raise ValueError("elevations must increase")
    R = np.full((len(phis), len(t)), -1, np.int64)
    Q, Z = np.full_like(R, -1), np.full(R.shape, np.nan)
    for i, phi in enumerate(phis):
        sa, sb, rr, cl = L.ray_chords(columns.shape, tr, ox, oy, phi, smax)
        if sa.size == 0:
            continue
        z = columns[rr, cl].astype(float)
        if not np.all(np.isfinite(z)):
            raise ValueError("render needs a surface without holes")
        s1 = np.maximum(sa, 1e-6)
        ga, gb = (z - c * s1 * s1 - eye_z) / s1, (z - c * sb * sb - eye_z) / sb
        j = np.searchsorted(np.maximum.accumulate(np.maximum(ga, gb)), t, side="right")
        hit = j < sa.size
        jj, tj = j[hit], t[hit]
        R[i, hit], Q[i, hit] = rr[jj], cl[jj]
        Z[i, hit] = np.where(ga[jj] > tj, eye_z + sa[jj] * tj + c * sa[jj] ** 2, z[jj])
        k = np.flatnonzero(hang[rr, cl])
        if k.size == 0:
            continue
        slope = lambda h: ((h - c * s1[k] ** 2 - eye_z) / s1[k], (h - c * sb[k] ** 2 - eye_z) / sb[k])  # noqa: E731
        under = np.minimum(*slope(bottom[rr[k], cl[k]].astype(float)))
        over = np.maximum(*slope(top[rr[k], cl[k]].astype(float)))
        meets = (t > under[:, None]) & (t < over[:, None])                    # crown chords x elevations
        first = np.argmax(meets, axis=0)
        won = meets.any(axis=0) & (k[first] < j)
        kk = k[first[won]]
        R[i, won], Q[i, won] = rr[kk], cl[kk]
        Z[i, won] = eye_z + sa[kk] * t[won] + c * sa[kk] ** 2
    return R, Q, Z


_CROWNS: dict = {}      # hang, bottom, top of the current run (set before the workers fork)


def view_raised(full, ref, ground, mask, tr, ox, oy, eye, cc, axis_xy, bands, res_ft):
    """landmark_extent.view with hanging crowns; the reference, labels and metrics are its own functions."""
    eye_z = float(ground[int((tr.f - oy) // tr.a), int((ox - tr.c) // tr.a)]) + eye
    phis, els, sa, se, smax = L.view_grid(mask, ref, ground, tr, ox, oy, eye_z, res_ft, axis_xy)
    t0 = time.perf_counter()
    lr = L.label_hits(*L.render(ref, tr, ox, oy, eye_z, phis, els, smax, cc), tr, mask, axis_xy, bands)
    hits = render_raised(full, _CROWNS["hang"], _CROWNS["bottom"], _CROWNS["top"], tr, ox, oy, eye_z, phis, els,
                         smax, cc)
    lf = L.label_hits(*hits, tr, mask, axis_xy, bands)
    m = L.extent_metrics(lr, lf, els, sa, se)
    m.update(rays=int(lr.size), step_deg=[math.degrees(sa), math.degrees(se)],
             seconds=time.perf_counter() - t0, eye_z=eye_z)
    return m, (phis, els, lr, lf)


_engine_view = B.engine_view


def engine_view(name):
    return view_raised if name == ENGINE else _engine_view(name)


B.engine_view = engine_view


# --- one window's inputs ----------------------------------------------------------------------

def sha_array(a):
    a = np.ascontiguousarray(a)
    return hashlib.sha256(str((a.dtype, a.shape)).encode() + a.tobytes()).hexdigest()


class Window:
    """The runner's own preparation of a window (observers, surfaces, Capitol), plus cell evidence."""

    def __init__(self, win):
        import rasterio
        from rasterio.windows import Window as RW
        import canopy_experiment as CE

        self.P = P = B.Prepared(win, sample=False)
        self.cells, self.inputs = P.cells, dict(P.inputs)
        ii, jj = np.divmod(P.cells, P.grid_shape[1])
        n = win["sample_every"]
        self.sample_every, self.sample_cells = n, P.cells[(ii % n == 0) & (jj % n == 0)]
        d1, d2 = ROOT / "data/derived/slice1", ROOT / "data/derived/slice2"
        with rasterio.open(d1 / "dem_1.5ft.tif") as d:
            r0, c0 = round((d.transform.f - P.tr.f) / 1.5), round((P.tr.c - d.transform.c) / 1.5)
        rw = RW(c0, r0, P.dem.shape[1], P.dem.shape[0])

        def rd(path, band=1):
            with rasterio.open(path) as d:
                return d.read(band, window=rw)
        raw = rd(d2 / "surface_highest_return_1.5ft.tif")
        counts = d2 / "surface_return_counts_1.5ft.tif"
        raised, multi = rd(counts, 2), rd(counts, 3)
        fp = ROOT / "data/derived/canopy/footprints_dane_1.5ft.tif"
        self.footprint = CE.dilate(rd(fp).astype(bool), 1)
        self.water = np.load(d1 / "_water.npy", mmap_mode="r")[r0:r0 + P.dem.shape[0], c0:c0 + P.dem.shape[1]].copy()
        g = tomllib.loads((ROOT / "config/landmark_extent.toml").read_text())["target"]
        self.filled = P.full
        self.empty, _ = L.with_statue(rd(d2 / "surface_obstruction_low_1.5ft.tif"), raw, P.tr, (g["x"], g["y"]),
                                      P.model["cap_radius_ft"])
        self.ref = {"filled": P.ref, "empty": L.reference_surface(self.empty, P.dem, P.mask)}
        h, w = P.dem.shape
        pts = CE.laz_returns((P.tr.c, P.tr.f - 1.5 * h, P.tr.c + 1.5 * w, P.tr.f), P.dem, P.tr)
        st = C.return_stats(pts["r"], pts["c"], pts["hag"], pts["cls"], P.dem.shape)
        self.returns = int(pts["r"].size)
        del pts
        self.base, sup = C.crown_base(st, 3)
        _, strict = C.crown_base(st, 3, min_ground_nbr=5, min_obst_nbr=5)
        top = raw - P.dem
        self.cat, self.cat_strict = (C.categories(top, raised, multi, np.isnan(raw), self.footprint, s)
                                     for s in (sup, strict))
        self.multi_share = np.where(raised > 0, multi / np.maximum(raised, 1), np.nan)
        self.trunks, _ = CE.inventory(P.tr, P.dem.shape)
        self.grow = tomllib.loads((ROOT / "config/slice2.toml").read_text())["surface"]["gap_grow_cells"]
        self.inputs["footprints_dane_1.5ft"] = {"sha256": B.sha256_file(fp)}
        self.inputs["winter_code"] = {p: B.sha256_file(ROOT / p) for p in CODE}
        LS.release_free_memory()

    def set_case(self, case, gap):
        """Point the runner at one case; everything that differs from the saved runs enters the run key."""
        P = self.P
        P.ref = self.ref["empty" if gap == "empty" else "filled"]
        P.scenario = f"winter sensitivity: {case}, gaps {gap}"
        P.inputs = dict(self.inputs)
        if case.startswith("crown"):
            cat = self.cat_strict if case == "crown_strict" else self.cat
            full = self.empty if gap == "empty" else self.filled
            hang = hanging_crowns(cat, self.base, self.trunks, P.mask, P.eye)
            bottom = np.where(hang, P.dem + np.nan_to_num(self.base), np.inf).astype(np.float32)
            _CROWNS.update(hang=hang, bottom=bottom, top=full)
            P.full = np.ascontiguousarray(np.where(hang, P.dem, full).astype(np.float32))
            P.inputs["crowns"] = {k: sha_array(v) for k, v in _CROWNS.items()}
            P.cells, P.sample_every = self.sample_cells, self.sample_every
        else:
            P.full = column_surface(case, gap, self.filled, self.empty, P.dem, self.cat, P.mask, self.water, self.grow)
            P.cells, P.sample_every = self.cells, 1
        P.inputs["surface"] = sha_array(P.full)
        return P, (ENGINE if case.startswith("crown") else LS.ENGINE)


def run_dir(window, case, gap):
    return OUT / "batch" / window / f"{case}__{gap}"


# --- what stops the hidden rays ---------------------------------------------------------------

BLOCKERS = {**C.CATEGORY_NAMES, 8: "terrain or removed cell"}


def blockers_of(W, P, k):
    """Dome-group solid angle in the reference, seen, and lost by the evidence category of the first cell hit."""
    r, c, ox, oy = P.observer(k)
    eye_z = float(P.dem[r, c]) + P.eye
    phis, els, sa, se, smax = L.view_grid(P.mask, P.ref, P.dem, P.tr, ox, oy, eye_z, P.res_ft, P.axis_xy)
    lr = L.label_hits(*L.render(P.ref, P.tr, ox, oy, eye_z, phis, els, smax, P.cc), P.tr, P.mask, P.axis_xy, P.bands)
    R, Q, Z = L.render(P.full, P.tr, ox, oy, eye_z, phis, els, smax, P.cc)
    lost = np.isin(lr, L.UPPER) & (R >= 0) & ~P.mask[R, Q]
    w = np.broadcast_to(np.cos(els)[None, :], lr.shape)
    ground = P.full[R[lost], Q[lost]] <= P.dem[R[lost], Q[lost]]
    cat = np.where(ground, 8, W.cat[R[lost], Q[lost]])
    s = 1.5 * np.hypot(R[lost] - r, Q[lost] - c)
    sel = np.isin(lr, L.UPPER)
    return (float(w[sel].sum()), np.bincount(cat, w[lost], minlength=9),
            np.histogram(s, [0, 50, 100, 200, 500, 1000, 1e9], weights=w[lost])[0])


_W = None


def _blockers(k):
    return blockers_of(_W, _W.P, k)


def attribute(W, case, gap, workers):
    """Blockers of every sampled observer whose eye is outside the case's surface."""
    import multiprocessing as mp
    global _W
    P, _ = W.set_case(case, gap)
    rc = [P.observer(k)[:2] for k in W.sample_cells]
    ks = [int(k) for k, (r, c) in zip(W.sample_cells, rc) if P.full[r, c] - P.dem[r, c] <= P.eye and not P.mask[r, c]]
    _W = W
    with mp.get_context("fork").Pool(workers) as pool:
        res = pool.map(_blockers, ks, chunksize=8)
    return {"idx": np.array(ks), "ref": np.array([x[0] for x in res]), "by_category": np.array([x[1] for x in res]),
            "by_distance": np.array([x[2] for x in res])}


def main():
    from landmark_bench import MemoryWatch
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--window", required=True, choices=WINDOWS)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-pss-gb", type=float, default=4.0, help="stop above this total memory")
    a = ap.parse_args()
    (OUT / "batch" / a.window).mkdir(parents=True, exist_ok=True)
    log = {"window": a.window, "workers": a.workers, "runs": {}}
    with MemoryWatch(max_pss=a.max_pss_gb * 1e9) as mem:
        mem.phase = "prepare"
        t0 = time.perf_counter()
        W = Window(B.load_windows()[a.window])
        P = W.P
        log["prepare_s"], log["returns_read"] = time.perf_counter() - t0, W.returns
        np.savez_compressed(OUT / f"cells_{a.window}.npz", cat=W.cat, cat_strict=W.cat_strict, trunks=W.trunks,
                            base=W.base.astype(np.float32), multi_share=W.multi_share.astype(np.float32), mask=P.mask,
                            footprint=W.footprint, water=W.water, transform=np.array(P.tr)[:6], rows=P.rows,
                            cols=P.cols, sample_cells=W.sample_cells)
        for case, gap in COLUMN_RUNS + CROWN_RUNS:
            P, engine = W.set_case(case, gap)
            mem.phase = engine
            d = run_dir(a.window, case, gap)
            rec = B.finish(P, d, B.run(P, d, engine=engine, workers=a.workers, log=lambda *x, **k: None))
            log["runs"][f"{case}__{gap}"] = {k: rec.get(k) for k in (
                "run_key", "complete", "observers", "render_wall_s", "batches_reused", "engine", "subset_violations")}
            print(a.window, case, gap, rec["observers"], f"{rec['render_wall_s']:.1f} s", flush=True)
        for case, gap in (("solid", "filled"), ("trees_removed", "refilled")):
            mem.phase = "attribution"
            t0 = time.perf_counter()
            np.savez_compressed(OUT / "batch" / a.window / f"blockers_{case}__{gap}.npz",
                                **attribute(W, case, gap, a.workers))
            log["runs"][f"blockers {case}__{gap}"] = {"render_wall_s": time.perf_counter() - t0}
    log["memory"] = mem.report()
    (OUT / f"log_{a.window}.json").write_text(json.dumps(log, indent=1, default=float))
    pk = {k: round(v["pss"] / 1e9, 2) for k, v in log["memory"]["phases"].items()}
    print(f"prepare {log['prepare_s']:.0f} s; peak total memory (PSS, GB) {pk}; "
          f"pages swapped out on the host {log['memory']['host_pages_swapped_out']}")


if __name__ == "__main__":
    main()
