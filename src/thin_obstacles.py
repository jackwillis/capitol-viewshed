"""Thin-obstacle experiment: GDAL's viewshed and the independent line sampler
against an exact solid-column answer.

Synthetic flat ground, the target above it, and one obstacle per scenario: a
pole, or a rasterised wall one or two cells thick at a chosen angle to the grid
and bearing from the target. Every obstacle cell is a solid square column. The
exact answer clips each sight line against each square analytically
(Liang-Barsky) and compares the line's height at the clipped ends with the
column top, so it depends on neither GDAL nor the sampler's step.

Run: scripts/in-container.sh python -I src/thin_obstacles.py
Writes data/derived/thin_obstacles/thin_obstacles.json (synthetic only).
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

sys.path.insert(0, str(Path(__file__).resolve().parent))
import terrain_los as tl  # noqa: E402
import viewshed as vs  # noqa: E402

EYE = 5.25
X0, Y0 = 800000.0, 490000.0


def exact_blocked(tx, ty, tz, ox, oy, oz, squares, heights, cell):
    """Exact solid-column test for many observers against many squares.

    tx, ty, tz: target. ox, oy (arrays): observer positions; oz: eye heights
    (absolute). squares: (k, 2) lower-left corners; heights: (k,) column tops.
    A line is blocked if, over the part of it whose plan crosses a square, its
    height drops below that column's top (strictly). Returns (blocked, chord,
    depth): chord is the longest plan chord through a blocking square, in cells,
    and depth how far below the top the line passes there.
    A square containing the observer is the observer's own cell and is ignored.
    """
    ox, oy, oz = map(np.asarray, (ox, oy, oz))
    dx, dy = ox - tx, oy - ty
    blocked = np.zeros(ox.shape, bool)
    chord = np.zeros(ox.shape)
    depth = np.zeros(ox.shape)
    for (sx, sy), h in zip(squares, heights):
        x0, x1, y0, y1 = sx, sx + cell, sy, sy + cell
        t0 = np.zeros(ox.shape)
        t1 = np.ones(ox.shape)
        ok = np.ones(ox.shape, bool)
        for p, q in ((-dx, tx - x0), (dx, x1 - tx), (-dy, ty - y0), (dy, y1 - ty)):
            with np.errstate(divide="ignore", invalid="ignore"):
                r = q / p
            par = p == 0
            ok &= ~(par & (q < 0))
            t0 = np.where(~par & (p < 0), np.maximum(t0, r), t0)
            t1 = np.where(~par & (p > 0), np.minimum(t1, r), t1)
        ok &= t0 <= t1
        own = (ox >= x0) & (ox < x1) & (oy >= y0) & (oy < y1)   # observer's own cell is not an obstacle
        ok &= ~own
        zmin = np.minimum(tz + t0 * (oz - tz), tz + t1 * (oz - tz))
        hit = ok & (zmin < h)
        L = (t1 - t0) * np.hypot(dx, dy) / cell
        better = hit & (L > chord)
        chord = np.where(better, L, chord)
        depth = np.where(better, h - zmin, depth)
        blocked |= hit
    return blocked, chord, depth


def dilate3(a):
    """3x3 maximum filter (edges use the cells that exist)."""
    p = np.pad(a, 1, mode="edge")
    h, w = a.shape
    return np.max([p[i:i + h, j:j + w] for i in range(3) for j in range(3)], axis=0)


def raster_wall(n, centre_rc, length, angle_deg, thickness):
    """Bresenham-style (8-connected) wall cells centred on centre_rc."""
    r0, c0 = centre_rc
    a = np.deg2rad(angle_deg)
    ux, uy = np.cos(a), -np.sin(a)          # columns east, rows south
    cells = set()
    if abs(ux) >= abs(uy):                   # x-major: one cell per column
        for i in range(-length // 2, length // 2 + 1):
            c = c0 + i
            r = int(round(r0 + i * uy / ux))
            for k in range(thickness):
                cells.add((r + k, c))
    else:
        for i in range(-length // 2, length // 2 + 1):
            r = r0 + i
            c = int(round(c0 + i * ux / uy))
            for k in range(thickness):
                cells.add((r, c + k))
    return sorted((r, c) for r, c in cells if 0 <= r < n and 0 <= c < n)


def scenario(name, cells, h, n, cell, tc, tz, workdir, rng, n_check=800):
    ground = np.zeros((n, n), np.float32)
    s = ground.copy()
    for r, c in cells:
        s[r, c] = h
    tr = from_origin(X0, Y0, cell, cell)
    ph = workdir / "s.tif"

    with rasterio.open(ph, "w", driver="GTiff", width=n, height=n, count=1, dtype="float32",
                       crs="EPSG:7599", transform=tr) as d:
        d.write(s, 1)
    tx, ty = X0 + (tc + 0.5) * cell, Y0 - (tc + 0.5) * cell
    res = vs.surface_visibility(ground, ph, ph, vs.Target(tx, ty, tz), cc=0.0, workdir=workdir)
    cls = vs.classify_surface(res, EYE)
    rr, cc = np.mgrid[0:n, 0:n]
    ox, oy = X0 + (cc + 0.5) * cell, Y0 - (rr + 0.5) * cell
    sq = np.array([(X0 + c * cell, Y0 - (r + 1) * cell) for r, c in cells])
    blk, chord, depth = exact_blocked(tx, ty, tz, ox.ravel(), oy.ravel(), np.full(n * n, EYE), sq,
                                      np.full(len(cells), h), cell)
    blk, chord, depth = blk.reshape(n, n), chord.reshape(n, n), depth.reshape(n, n)
    # Evaluate only where the observer is on open ground, away from the target cell.
    elig = (cls != vs.INSIDE) & (np.hypot(rr - tc, cc - tc) > 2)
    gv = cls == vs.VISIBLE
    out = {"name": name, "obstacle_cells": len(cells), "height_ft": h,
           "truth_blocked_cells": int((blk & elig).sum()),
           "gdal": {"false_visible": int((blk & gv & elig).sum()),
                    "false_blocked": int((~blk & ~gv & elig).sum())}}
    # Conservative bracket: GDAL on the surface max-filtered over 3x3 cells.
    sd = dilate3(s)
    pd = workdir / "sd.tif"
    with rasterio.open(pd, "w", driver="GTiff", width=n, height=n, count=1, dtype="float32",
                       crs="EPSG:7599", transform=tr) as d:
        d.write(sd, 1)
    cd = vs.classify_surface(vs.surface_visibility(ground, pd, pd, vs.Target(tx, ty, tz), cc=0.0,
                                                   workdir=workdir), EYE)
    beside = elig & (cd == vs.INSIDE)        # observer next to an obstacle: inside the dilated surface
    e2 = elig & ~beside
    dv = cd == vs.VISIBLE
    out["gdal_on_3x3_max"] = {"false_visible": int((blk & dv & e2).sum()),
                              "false_blocked": int((~blk & ~dv & e2).sum()),
                              "observer_cells_beside_obstacle_excluded": int(beside.sum())}
    fv = blk & gv & elig
    if fv.any():
        out["gdal"]["false_visible_chord_cells"] = {
            "median": float(np.median(chord[fv])), "p90": float(np.percentile(chord[fv], 90)),
            "max": float(chord[fv].max())}
        out["gdal"]["false_visible_depth_ft"] = {
            "median": float(np.median(depth[fv])), "max": float(depth[fv].max())}
        out["gdal"]["false_visible_share_of_truth_blocked"] = float(fv.sum() / max((blk & elig).sum(), 1))
    # The checker on a sample: half from the truth-blocked region, half elsewhere near the shadow.
    sg, gg = tl.Grid(s, tr), tl.Grid(ground, tr)
    idx_b = np.flatnonzero((blk & elig).ravel())
    idx_o = np.flatnonzero((~blk & elig).ravel())
    pick = np.concatenate([rng.choice(idx_b, min(n_check // 2, idx_b.size), replace=False),
                           rng.choice(idx_o, min(n_check // 2, idx_o.size), replace=False)])
    for mname, method, step in (("nearest_step_1/8", "nearest", cell / 8),
                                ("nearest_step_1/2", "nearest", cell / 2),
                                ("bilinear_step_1/8", "bilinear", cell / 8)):
        fvis = fblk = nb = 0
        fv_chord = []
        for i in pick:
            r, c = divmod(int(i), n)
            sl = tl.sight_line(sg, (tx, ty), tz, (ox[r, c], oy[r, c]), EYE, step=step, ground=gg, method=method)
            vis = sl.status == "visible"
            if blk[r, c]:
                nb += 1
                if vis:
                    fvis += 1
                    fv_chord.append(chord[r, c])
            elif not vis:
                fblk += 1
        out[mname] = {"sampled": int(pick.size), "sampled_truth_blocked": nb,
                      "false_visible": fvis, "false_blocked": fblk,
                      "false_visible_rate_among_truth_blocked": fvis / max(nb, 1),
                      "false_visible_chord_cells_median": float(np.median(fv_chord)) if fv_chord else None}
    return out


def main():
    rng = np.random.default_rng(20261222)
    cell, n, tc = 1.5, 401, 200
    tz = 60.0
    dist = 100                                # cells from target to obstacle centre (150 ft)
    h = 30.0
    scen = []
    with tempfile.TemporaryDirectory() as td:
        wd = Path(td)
        t0 = time.perf_counter()
        for bearing in (0.0, 22.5, 45.0):
            b = np.deg2rad(bearing)
            rc = (int(round(tc - dist * np.sin(b))), int(round(tc + dist * np.cos(b))))
            scen.append(scenario(f"pole 1 cell, bearing {bearing}", [rc], h, n, cell, tc, tz, wd, rng))
            scen.append(scenario(f"pole 3x3 cells, bearing {bearing}",
                                 [(rc[0] + i, rc[1] + j) for i in (-1, 0, 1) for j in (-1, 0, 1)],
                                 h, n, cell, tc, tz, wd, rng))
            for wall_angle in (0.0, 26.57, 45.0, 90.0):
                for th in (1, 2):
                    cells = raster_wall(n, rc, 40, wall_angle, th)
                    scen.append(scenario(f"wall {th} cell, wall angle {wall_angle}, bearing {bearing}",
                                         cells, h, n, cell, tc, tz, wd, rng))
                    print(f"  {scen[-1]['name']}: truth blocked {scen[-1]['truth_blocked_cells']}, "
                          f"GDAL false visible {scen[-1]['gdal']['false_visible']}, "
                          f"false blocked {scen[-1]['gdal']['false_blocked']}; "
                          f"checker 1/8 fv {scen[-1]['nearest_step_1/8']['false_visible']}, "
                          f"1/2 fv {scen[-1]['nearest_step_1/2']['false_visible']}; "
                          f"3x3-max GDAL fv {scen[-1]['gdal_on_3x3_max']['false_visible']} fb {scen[-1]['gdal_on_3x3_max']['false_blocked']}", flush=True)
        secs = time.perf_counter() - t0
    out = {"synthetic": True, "description": __doc__.strip().splitlines()[0],
           "setup": {"cell_ft": cell, "grid": n, "target_height_ft": tz, "obstacle_height_ft": h,
                     "obstacle_distance_ft": dist * cell, "eye_ft": EYE, "wall_length_cells": 41},
           "scenarios": scen, "seconds": round(secs, 1)}
    p = Path(__file__).resolve().parents[1] / "data/derived/thin_obstacles"
    p.mkdir(parents=True, exist_ok=True)
    (p / "thin_obstacles.json").write_text(json.dumps(out, indent=1))
    print(f"wrote {p / 'thin_obstacles.json'} in {secs:.0f} s")


if __name__ == "__main__":
    main()
