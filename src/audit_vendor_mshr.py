"""Vendor maximum-surface-height audit: Regrid all kept LAZ points at 3 ft under four cell-edge rules (in exact
integer hundredths of a foot) and compare each with the vendor maximum-surface
raster. Run: scripts/in-container.sh python -I src/audit_vendor_mshr.py (about 25 s).
Also regrid at 1.5 ft under the best rule and count the cells that
differ from the saved Slice 2 surface."""
import json, time
from pathlib import Path
import numpy as np, rasterio, laspy

ROOT = Path(__file__).resolve().parents[1]
X0, Y0 = 81450000, 48600000          # study-area west / north edges, 0.01 ft units
W = H = 1125000                      # 11250 ft
t0 = time.perf_counter()

def grid(cell, rules):
    n = W // cell
    zs = {r: np.full(n * n, -np.inf, np.float64) for r in rules}
    for p in sorted((ROOT / "data/raw/laz").glob("*.laz")):
        las = laspy.read(p)
        h = las.header
        assert tuple(h.scales) == (0.01, 0.01, 0.01) and tuple(h.offsets) == (0, 0, 0)
        keep = ~np.asarray(las.withheld).astype(bool)
        cls = np.asarray(las.classification)
        keep &= (cls != 7) & (cls != 18)
        X = np.asarray(las.X, np.int64)[keep]; Y = np.asarray(las.Y, np.int64)[keep]
        Z = np.asarray(las.Z, np.int64)[keep] / 100.0
        dx, dy = X - X0, Y0 - Y
        for (xr, yr) in rules:
            # floor: a point on a line goes to the higher index (east / south)
            # ceil:  a point on a line goes to the lower index (west / north)
            c = dx // cell if xr == "floor" else -((-dx) // cell) - 1
            r = dy // cell if yr == "floor" else -((-dy) // cell) - 1
            ok = (c >= 0) & (c < n) & (r >= 0) & (r < n)
            np.maximum.at(zs[(xr, yr)], (r[ok] * n + c[ok]), Z[ok])
    return {k: v.reshape(n, n) for k, v in zs.items()}

rules = [("floor", "floor"), ("floor", "ceil"), ("ceil", "floor"), ("ceil", "ceil")]
g3 = grid(300, rules)
print(f"gridded 3 ft x4 in {time.perf_counter()-t0:.0f} s")
report = {"rules": {}}
for key, z in g3.items():
    tot = n = within = within5 = big = nd_mis = 0
    diffs = []
    for p in sorted((ROOT / "data/raw/mshr").glob("*.tif")):
        with rasterio.open(p) as d:
            a = d.read(1).astype(np.float64); b = d.bounds; vnd = d.nodata
        c0 = int(round((b.left - 814500) / 3)); r0 = int(round((486000 - b.top) / 3))
        sub = z[r0:r0 + a.shape[0], c0:c0 + a.shape[1]]
        if sub.shape != a.shape:
            continue
        vn = a == vnd; on = np.isneginf(sub)
        nd_mis += int((vn != on).sum())
        v = ~vn & ~on
        dd = sub[v] - a[v]
        diffs.append(dd)
    d = np.concatenate(diffs); ad = np.abs(d)
    report["rules"][f"x_{key[0]}_y_{key[1]}"] = {
        "cells_compared": int(d.size), "within_0.006ft": float((ad <= 0.006).mean()),
        "over_1ft": int((ad > 1).sum()), "max_abs": float(ad.max()), "nodata_pattern_mismatch": nd_mis}
    print(key, report["rules"][f"x_{key[0]}_y_{key[1]}"])
best = min(report["rules"], key=lambda k: report["rules"][k]["over_1ft"])
report["best_rule"] = best
print("best:", best)

# Residuals under the best rule: where are they?
bx, by = best.split("_")[1], best.split("_")[3]
z = g3[(bx, by)]
res = []
for p in sorted((ROOT / "data/raw/mshr").glob("*.tif")):
    with rasterio.open(p) as d:
        a = d.read(1).astype(np.float64); b = d.bounds; vnd = d.nodata
    c0 = int(round((b.left - 814500) / 3)); r0 = int(round((486000 - b.top) / 3))
    sub = z[r0:r0 + a.shape[0], c0:c0 + a.shape[1]]
    if sub.shape != a.shape:
        continue
    vn = a == vnd; on = np.isneginf(sub)
    for r, c in zip(*np.nonzero((vn != on) | (~vn & ~on & (np.abs(np.where(vn | on, 0, sub - a)) > 0.006)))):
        res.append({"tile": p.stem, "x": b.left + 3 * c + 1.5, "y": b.top - 3 * r - 1.5,
                    "ours": None if on[r, c] else float(sub[r, c]), "vendor": None if vn[r, c] else float(a[r, c]),
                    "edge": int(min(r, c, a.shape[0] - 1 - r, a.shape[1] - 1 - c))})
report["residual_cells"] = len(res)
report["residual_on_tile_edge"] = sum(q["edge"] == 0 for q in res)
report["residual_examples"] = res[:40]
print("residual cells:", len(res), "on tile edge:", report["residual_on_tile_edge"])
for q in res[:15]:
    print("  ", q)
del g3

# 1.5 ft: saved surface (floor/floor on float coordinates) vs best rule in integers
g15 = grid(150, [(bx, by), ("floor", "floor")])
with rasterio.open(ROOT / "data/derived/slice2/surface_highest_return_1.5ft.tif") as d:
    saved = d.read(1).astype(np.float64)
    if d.nodata is not None:
        saved[saved == d.nodata] = np.nan
saved[np.isnan(saved)] = -np.inf
for key, z in g15.items():
    both = np.isfinite(z) & np.isfinite(saved)
    dz = np.abs(z - saved)
    report[f"cells_1.5ft_{key[0]}_{key[1]}_vs_saved"] = {
        "differ_over_0.006ft": int((both & (dz > 0.006)).sum()),
        "differ_over_1ft": int((both & (dz > 1)).sum()),
        "data_pattern_differs": int((np.isfinite(z) != np.isfinite(saved)).sum()),
        "fraction_differ_over_1ft": float((both & (dz > 1)).sum() / both.sum())}
    print(key, report[f"cells_1.5ft_{key[0]}_{key[1]}_vs_saved"])
report["seconds"] = round(time.perf_counter() - t0, 1)
json.dump(report, open(ROOT / "data/derived/slice2/vendor_mshr_edge_rule.json", "w"), indent=1)
