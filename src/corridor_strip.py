"""Dense 6 ft strip along the US 151 / East Washington Avenue corridor: benchmark segments (#13).

Research only, local only (#8). Observers are cells of the fixed lattice
(`landmark_snapshot`: block corner cells, phase (0, 0)) within `half_width` ft of the OSM US 151
centre lines (link roads excluded), whose nearest road point lies between D0 and D1 ft from the
dome axis. Each observer gets the statue-tip line with the pilot's models (`corridor_run.Context`,
unchanged): terrain, and the surveyed surface in both gap scenarios, classified as
`solid_column_full` does (eye inside / visible / blocked per scenario; unknown where they differ).
Shortcut, checked per tile: gaps empty <= gaps filled, so a line clear (and not eye-inside) under
gaps filled is clear under gaps empty and is not re-run.

Checks: every pilot observer inside a segment, run through this code, gives the pilot's answers;
a sample re-run in one process equals the parallel result.

Memory: total proportional set size (PSS) of every process in the container, sampled every
0.2 s (workers' shared tile pages counted once), and the container cgroup's memory.peak (which
also counts page cache).

Run: scripts/in-container.sh python -I src/corridor_strip.py --segment 12700:13300 --segment 26700:27300
Writes data/derived/corridor_strip/ (gitignored).
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corridor_pilot as CP  # noqa: E402
import corridor_run as CR    # noqa: E402

ROOT = CP.ROOT
OUT = ROOT / "data/derived/corridor_strip"
X0, Y0, CELL, BLOCK = 814500.0, 486000.0, 1.5, 4
CTX = None


def road_points(ax, step=25.0):
    """Densified US 151 centre lines north-east of the dome (as the pilot's plan), links excluded."""
    from pyproj import Transformer
    d = json.loads((CP.RAW / "osm/us151.json").read_text())
    tf = Transformer.from_crs("EPSG:4326", "EPSG:7599", always_xy=True)
    pts = []
    for e in d["elements"]:
        if e["type"] != "way" or e["tags"].get("name") in CP.EXCLUDE_NAMES:
            continue
        if e["tags"].get("highway", "").endswith("_link"):
            continue
        xy = np.array([tf.transform(p["lon"], p["lat"]) for p in e["geometry"]])
        if not ((xy[:, 0] > ax[0] + 300) & (xy[:, 1] > ax[1] + 300)).all():
            continue
        for a, b in zip(xy[:-1], xy[1:]):
            n = max(1, int(math.hypot(*(b - a)) // step))
            for k in range(n + 1):
                pts.append(a + (b - a) * k / n)
    P = np.unique(np.round(np.array(pts), 3), axis=0)
    return P, np.hypot(P[:, 0] - ax[0], P[:, 1] - ax[1])


def strip_cells(P, dist, d0, d1, half_width):
    """Lattice observer cells (block corners) of one segment: native (R, C) and centre (x, y)."""
    sel = (dist >= d0 - half_width) & (dist <= d1 + half_width)
    Q, Qd = P[sel], dist[sel]
    xmin, ymin = Q.min(0) - half_width
    xmax, ymax = Q.max(0) + half_width
    C = np.arange(math.ceil((xmin - X0) / CELL / BLOCK), math.floor((xmax - X0) / CELL / BLOCK) + 1) * BLOCK
    R = np.arange(math.ceil((Y0 - ymax) / CELL / BLOCK), math.floor((Y0 - ymin) / CELL / BLOCK) + 1) * BLOCK
    RR, CC = np.meshgrid(R, C, indexing="ij")
    RR, CC = RR.ravel(), CC.ravel()
    x, y = X0 + (CC + 0.5) * CELL, Y0 - (RR + 0.5) * CELL
    import shapely
    tree = shapely.STRtree(shapely.points(Q))
    (ci, j), dd = tree.query_nearest(shapely.points(x, y), return_distance=True, all_matches=False)
    assert np.array_equal(ci, np.arange(x.size))
    near_d = Qd[j]
    keep = (dd <= half_width) & (near_d >= d0) & (near_d < d1)
    return RR[keep], CC[keep], x[keep], y[keep], near_d[keep]


STATES = {"visible": 1, "blocked": 2, "unknown (gap scenarios disagree)": 3, "eye inside the surveyed surface": 5,
          "unknown (missing obstruction data on the line)": 6, "no elevation data": 7}


def classify(ctx, ox, oy):
    """Statue-tip answers at one observer: terrain and surveyed surface, with margins."""
    import solid_column as S
    tgt, eye, cc = ctx.tgt, ctx.eye, ctx.cc
    dem = ctx.dem_m
    rc = (int((ctx.src.y1 - oy) // CELL), int((ox - ctx.src.x0) // CELL))
    g0 = float(dem[rc])
    out = {}
    t = S.exact_line(dem, dem, dem.tr, tgt[0], tgt[1], tgt[2], ox, oy, eye, cc)
    if t is None:
        return {"terrain": "no elevation data", "surface": "no elevation data"}
    nod = int((~np.isfinite(dem[t["rows"], t["cols"]])).sum())
    out["terrain"] = "no elevation data" if nod else ("blocked" if t["blocked"] else "visible")
    out["terrain_need_ft"] = t["need_ft"]
    state, info = {}, {}
    for scen in ("gaps filled", "gaps empty"):
        m = ctx.getters[(scen, "capped")]
        own = float(m[rc])
        if own - g0 > eye:
            state[scen] = "eye inside the surveyed surface"
            info[scen] = {"inside": True}
        else:
            s = S.exact_line(m, dem, dem.tr, tgt[0], tgt[1], tgt[2], ox, oy, eye, cc)
            z = m[s["rows"], s["cols"]]
            state[scen] = "blocked" if s["blocked"] else "visible"
            info[scen] = {"need_ft": s["need_ft"], "nan_cells": int((~np.isfinite(z)).sum())}
            if s["blocked"]:
                info[scen]["first_blocker_from_observer_ft"] = float((1 - s["tb"][s["hit"]].max()) * s["d"])
        if scen == "gaps filled" and state[scen] == "visible":
            state["gaps empty"] = "visible"            # gaps empty <= gaps filled (checked per tile)
            info["gaps empty"] = {"shortcut": True}
            break
    if state["gaps filled"] != state["gaps empty"]:
        out["surface"] = "unknown (gap scenarios disagree)"
    elif state["gaps filled"] == "visible" and info["gaps filled"]["nan_cells"]:
        out["surface"] = "unknown (missing obstruction data on the line)"
    else:
        out["surface"] = state["gaps filled"]
    out["scenarios"] = info
    return out


def _work(chunk):
    res = []
    for ox, oy in chunk:
        t0 = time.perf_counter()
        r = classify(CTX, ox, oy)
        fb = r.get("scenarios", {}).get("gaps empty", {}).get("first_blocker_from_observer_ft", np.nan)
        res.append((STATES[r["terrain"]], STATES[r["surface"]], r.get("terrain_need_ft", np.nan),
                    r.get("scenarios", {}).get("gaps filled", {}).get("need_ft", np.nan), fb,
                    time.perf_counter() - t0))
    return res


class MemSampler(threading.Thread):
    """Peak total PSS over all processes visible in the container (this run's processes only)."""

    def __init__(self, every=0.2):
        super().__init__(daemon=True)
        self.every, self.peak, self.peak_procs, self.stop = every, 0, 0, False

    def run(self):
        while not self.stop:
            tot, n = 0, 0
            for p in os.listdir("/proc"):
                if not p.isdigit():
                    continue
                try:
                    for line in open(f"/proc/{p}/smaps_rollup"):
                        if line.startswith("Pss:"):
                            tot += int(line.split()[1]) * 1024
                            n += 1
                            break
                except OSError:
                    pass
            if tot > self.peak:
                self.peak, self.peak_procs = tot, n
            time.sleep(self.every)


def cgroup_peak():
    try:
        return int(Path("/sys/fs/cgroup/memory.peak").read_text())
    except OSError:
        return None


def line_tiles(ctx, xs, ys, margin=40):
    names = set()
    tx, ty = ctx.tgt[0], ctx.tgt[1]
    for ox, oy in zip(xs[::25], ys[::25]):
        d = math.hypot(ox - tx, oy - ty)
        for t in np.linspace(0, 1, int(d // 100) + 2):
            x, y = tx + t * (ox - tx), ty + t * (oy - ty)
            for ddx in (-margin, 0, margin):
                for ddy in (-margin, 0, margin):
                    names.add(CP.tile_of(x + ddx, y + ddy)[0])
    for ox, oy in ((xs.min(), ys.min()), (xs.max(), ys.max()), (xs.min(), ys.max()), (xs.max(), ys.min())):
        names.add(CP.tile_of(ox, oy)[0])
    return sorted(names)


def preload(ctx, names):
    """Load every tile the segment's lines need before forking, so workers share them; check lo <= hi."""
    bad = []
    for n in names:
        x, y = CP.tile_origin(n)
        ti, tj = int(round((ctx.src.y1 - (y + CP.TILE)) / CP.TILE)), int(round((x - ctx.src.x0) / CP.TILE))
        ctx.dem_m.tile(ti, tj)
        hi = ctx.getters[("gaps filled", "capped")].tile(ti, tj)
        lo = ctx.getters[("gaps empty", "capped")].tile(ti, tj)
        if hi is not None and lo is not None and np.any(lo > hi):
            bad.append(n)
    if bad:
        raise SystemExit(f"gaps empty > gaps filled in tiles {bad}: the shortcut does not hold")
    return {"tiles": len(names), "missing": [n for n in names if ctx.src.dem(n) is None]}


def open_components(BR, BC, x, y, ok, connectivity=4):
    """Connected groups of open observers on the 6 ft lattice (block row BR, column BC).

    Two observers are joined when their blocks share an edge (connectivity 4) or also a corner
    (8). Each group's length and width are its extent along and across its own principal axis,
    plus one cell; its bearing is that axis's direction (degrees clockwise from grid north, 0-180).
    """
    import shapely
    vi = np.flatnonzero(ok)
    if vi.size == 0:
        return []
    idx = {(int(r), int(c)): k for k, (r, c) in enumerate(zip(BR[vi], BC[vi]))}
    parent = np.arange(vi.size)

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    steps = ((0, 1), (1, 0)) if connectivity == 4 else ((0, 1), (1, 0), (1, 1), (1, -1))
    for (r, c), k in idx.items():
        for dr, dc in steps:
            j = idx.get((r + dr, c + dc))
            if j is not None:
                a, b = find(k), find(j)
                if a != b:
                    parent[a] = b
    lab = np.array([find(k) for k in range(vi.size)])
    out = []
    for l in np.unique(lab):
        m = vi[lab == l]
        X, Y = x[m], y[m]
        if m.size > 2:
            w, v = np.linalg.eigh(np.cov(np.vstack([X, Y])))
            ax = v[:, 1]
        else:
            ax = np.array([X[-1] - X[0], Y[-1] - Y[0]]) if m.size == 2 else np.array([0.0, 1.0])
            ax = ax / (np.hypot(*ax) or 1.0)
        u = (X - X.mean()) * ax[0] + (Y - Y.mean()) * ax[1]
        n = -(X - X.mean()) * ax[1] + (Y - Y.mean()) * ax[0]
        out.append({"cells": int(m.size), "length_ft": float(np.ptp(u) + 6.0), "width_ft": float(np.ptp(n) + 6.0),
                    "bearing_deg": float((np.degrees(np.arctan2(ax[0], ax[1])) + 360) % 180),
                    "centre_xy": [float(X.mean()), float(Y.mean())], "members": m})
    out.sort(key=lambda g: (-g["length_ft"], -g["cells"]))
    return out


def component_summary(groups, top=10):
    sizes = [g["cells"] for g in groups]
    lengths = [g["length_ft"] for g in groups]
    bins = {"single cell": 0, "2-4 cells": 0, "5-19 cells": 0, "20-99 cells": 0, "100+ cells": 0}
    for n in sizes:
        bins["single cell" if n == 1 else "2-4 cells" if n <= 4 else "5-19 cells" if n <= 19
             else "20-99 cells" if n <= 99 else "100+ cells"] += 1
    return {"groups": len(groups), "by_size": bins,
            "length_ft_over_100": int(sum(v > 100 for v in lengths)),
            "longest": [{k: v for k, v in g.items() if k != "members"} for g in groups[:top]]}


def main():
    global CTX
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--segment", action="append", required=True, help="D0:D1 ft from the dome axis")
    ap.add_argument("--half-width", type=float, default=100.0)
    ap.add_argument("--workers", type=int, default=6)   # the full strip at 12 peaked at 3.0 GiB
    ap.add_argument("--serial-sample", type=int, default=150)
    ap.add_argument("--full", default="4000:31000", help="the full strip, for the cell count and estimate")
    a = ap.parse_args()
    run_t0 = time.perf_counter()
    mem = MemSampler()
    mem.start()
    t0 = time.perf_counter()
    CTX = CR.Context()
    CTX.dem_m._n = 10 ** 6          # keep every preloaded DEM tile (workers share them after fork)
    P, dist = road_points(CTX.ax)
    setup_s = time.perf_counter() - t0
    pilot = json.loads((CP.OUT / "results.json").read_text())["observers"]
    rec = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "half_width_ft": a.half_width,
           "workers": a.workers, "lattice": "fixed 6 ft lattice, block-corner cells (phase 0, 0)",
           "target": "statue tip", "setup_seconds": setup_s, "segments": []}
    OUT.mkdir(parents=True, exist_ok=True)
    for seg in a.segment:
        d0, d1 = map(float, seg.split(":"))
        R, C, xs, ys, along = strip_cells(P, dist, d0, d1, a.half_width)
        t1 = time.perf_counter()
        pre = preload(CTX, line_tiles(CTX, xs, ys))
        load_s = time.perf_counter() - t1
        # Serial throughput on a sample (one process).
        k = np.linspace(0, xs.size - 1, min(a.serial_sample, xs.size)).astype(int)
        t1 = time.perf_counter()
        serial = _work(list(zip(xs[k], ys[k])))
        serial_s = time.perf_counter() - t1
        # Parallel, fork: workers share the preloaded tiles.
        chunks = [list(zip(xs[i:i + 64], ys[i:i + 64])) for i in range(0, xs.size, 64)]
        t1 = time.perf_counter()
        with mp.get_context("fork").Pool(a.workers) as pool:
            res = [r for part in pool.map(_work, chunks, chunksize=1) for r in part]
        par_s = time.perf_counter() - t1
        A = np.array(res)
        same = np.array_equal(np.array(serial)[:, :5], A[k, :5], equal_nan=True)
        # Pilot observers in this segment, through this code.
        agree, n_p = [], 0
        for o in pilot:
            if o["kind"] in ("corridor", "offset") and d0 <= o["station_ft"] < d1 and "statue tip" in o:
                r = classify(CTX, o["x"], o["y"])
                n_p += 1
                agree.append(r["terrain"] == o["statue tip"]["terrain"] and r["surface"] == o["statue tip"]["surface"])
        names = {v: k_ for k_, v in STATES.items()}
        surf = A[:, 1].astype(int)
        cnt = {names[v]: int((surf == v).sum()) for v in np.unique(surf)}
        tcnt = {names[v]: int((A[:, 0] == v).sum()) for v in np.unique(A[:, 0].astype(int))}
        fb = A[surf == 2, 4]
        seg_rec = {"segment_ft": [d0, d1], "observers": int(xs.size), "area_ft2": float(xs.size * 36),
                   "distance_ft_range": [float(np.hypot(xs - CTX.tgt[0], ys - CTX.tgt[1]).min()),
                                         float(np.hypot(xs - CTX.tgt[0], ys - CTX.tgt[1]).max())],
                   "tiles_preloaded": pre, "tile_load_seconds": load_s,
                   "serial_sample": {"observers": int(k.size), "seconds": serial_s,
                                     "ms_per_observer": 1000 * serial_s / k.size},
                   "parallel": {"workers": a.workers, "seconds": par_s, "ms_per_observer_wall": 1000 * par_s / xs.size,
                                "cpu_seconds_in_lines": float(A[:, 5].sum())},
                   "parallel_equals_serial_sample": bool(same),
                   "pilot_observers_in_segment": n_p, "pilot_agree": int(sum(agree)),
                   "surface": cnt, "terrain": tcnt,
                   "surface_open_groups": {
                       f"{k}-connected": component_summary(open_components(R // BLOCK, C // BLOCK, xs, ys, surf == 1, k))
                       for k in (4, 8)},
                   "surface_blocked_first_blocker_ft": {
                       "under 50": int((fb < 50).sum()), "50-150": int(((fb >= 50) & (fb < 150)).sum()),
                       "150-500": int(((fb >= 150) & (fb < 500)).sum()), "500+": int((fb >= 500).sum())}}
        rec["segments"].append(seg_rec)
        np.savez_compressed(OUT / f"segment_{int(d0)}_{int(d1)}.npz", R=R, C=C, x=xs, y=ys, along=along,
                            terrain=A[:, 0].astype(np.uint8), surface=surf.astype(np.uint8), terrain_need=A[:, 2],
                            surface_need=A[:, 3], first_blocker=A[:, 4], seconds=A[:, 5])
        print(json.dumps(seg_rec), flush=True)
    mem.stop = True
    mem.join()
    rec["memory"] = {"peak_total_pss_bytes": mem.peak, "processes_at_peak": mem.peak_procs,
                     "cgroup_memory_peak_bytes": cgroup_peak()}
    # Estimate for the full strip: cells, and line time proportional to distance (fit on the segments).
    d0, d1 = map(float, a.full.split(":"))
    R, C, xs, ys, along = strip_cells(P, dist, d0, d1, a.half_width)
    dd = np.hypot(xs - CTX.tgt[0], ys - CTX.tgt[1])
    pts = [(np.mean(s["distance_ft_range"]), s["parallel"]["cpu_seconds_in_lines"] / s["observers"])
           for s in rec["segments"]]
    if len(pts) >= 2:
        (xa, ya), (xb, yb) = pts[0], pts[-1]
        b = (yb - ya) / (xb - xa)
        a0 = ya - b * xa
    else:
        a0, b = 0.0, pts[0][1] / pts[0][0]
    cpu = float(np.sum(a0 + b * dd))
    eff = np.mean([s["parallel"]["cpu_seconds_in_lines"] / (s["parallel"]["seconds"] * a.workers)
                   for s in rec["segments"]])
    tiles_full = line_tiles(CTX, xs, ys)
    rec["full_strip_estimate"] = {"segment_ft": [d0, d1], "observers": int(xs.size), "area_ft2": float(xs.size * 36),
                                  "cpu_seconds_lines": cpu, "per_observer_cpu_model": {"a_s": a0, "b_s_per_ft": b},
                                  "parallel_efficiency_measured": float(eff),
                                  "wall_seconds_at_workers": cpu / (a.workers * eff),
                                  "tiles_needed": len(tiles_full),
                                  "tile_memory_bytes_estimate": len(tiles_full) * 3 * CR.N * CR.N * 4}
    rec["seconds_total"] = time.perf_counter() - run_t0
    (OUT / "benchmark.json").write_text(json.dumps(rec, indent=1, default=float))
    print(json.dumps({k: rec[k] for k in ("memory", "full_strip_estimate", "seconds_total")}, indent=1, default=float))


if __name__ == "__main__":
    main()
