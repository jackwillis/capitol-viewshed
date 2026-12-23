"""Stratified land validation of the Slice 2 surface model, from saved outputs.

The Slice 2 random validation drew cells uniformly, so most checked cells were
open water and only a few dozen were land cells with line of sight. This
script samples land cells by GDAL class (line of sight / blocked) and distance
band, and checks each with the independent line sampler over the same
'gaps filled' surface, reading each cell as a solid column (nearest) and
bilinearly. The result is agreement *for this sample design*, not field
accuracy; see docs/slice2-surface-status.md.

Run: scripts/in-container.sh python -I src/validate_land.py
Writes data/derived/slice2/validation_land.json.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import rasterio

sys.path.insert(0, str(Path(__file__).resolve().parent))
import handoff  # noqa: E402
import terrain_los as tl  # noqa: E402
import viewshed as vs  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BANDS = ((15, 1000), (1000, 3000), (3000, 20000))


def wilson(k, n, z=1.96):
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 4), round(c + h, 4)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-stratum", type=int, default=250)
    ap.add_argument("--step-cells", type=float, default=0.125)
    ap.add_argument("--seed", type=int, default=20261222)
    a = ap.parse_args()
    s1, s2 = ROOT / "data/derived/slice1", ROOT / "data/derived/slice2"
    m2, m1 = s2 / "manifest.json", s1 / "manifest.json"
    man = handoff.read_manifest(m2)
    c1 = man["slice1_config"]          # the settings the saved Slice 2 outputs were made with
    t = c1["target"]
    target = vs.Target(t["x"], t["y"], t["z"])
    eye, cc = c1["model"]["eye_height_ft"], c1["model"]["curvature_refraction"]
    paths = {"dem": s1 / "dem_1.5ft.tif", "surface_gaps_filled": s2 / "surface_obstruction_high_1.5ft.tif",
             "classes": s2 / "surface_classes_1.5ft.tif"}
    # Stale-read guard (#4): Slice 2 files must be listed in its manifest; the Slice 1 files
    # must also be the ones that Slice 2 run consumed.
    hashes = {"dem": handoff.require_slice1_artefact(m2, m1, "dem"),
              "surface_gaps_filled": handoff.require_listed(m2, paths["surface_gaps_filled"].name),
              "classes": handoff.require_listed(m2, paths["classes"].name)}
    handoff.require_slice1_artefact(m2, m1, "water_mask")
    with rasterio.open(paths["dem"]) as d:
        dem = d.read(1); tr = d.transform
    with rasterio.open(paths["surface_gaps_filled"]) as d:
        surf = d.read(1)
    with rasterio.open(paths["classes"]) as d:
        cls = d.read(1)
    water = np.load(s1 / "_water.npy")
    xc = tr.c + tr.a * (np.arange(dem.shape[1]) + 0.5)
    yc = tr.f + tr.e * (np.arange(dem.shape[0]) + 0.5)
    rng = np.random.default_rng(a.seed)
    sg, gg = tl.Grid(surf, tr), tl.Grid(dem, tr)
    strata, samples = [], []
    t0 = time.perf_counter()
    for k, kname in ((vs.VISIBLE, "line of sight"), (vs.BLOCKED, "blocked")):
        for lo, hi in BANDS:
            # Draw by rejection: random cells until enough of this stratum are found.
            got, tries = [], 0
            while len(got) < a.per_stratum and tries < 200:
                tries += 1
                r = rng.integers(0, dem.shape[0], 200_000)
                c = rng.integers(0, dem.shape[1], 200_000)
                dist = np.hypot(xc[c] - target.x, yc[r] - target.y)
                m = (cls[r, c] == k) & ~water[r, c] & (dist >= lo) & (dist < hi)
                got += list(zip(r[m], c[m]))
            got = got[:a.per_stratum]
            rec = {"gdal": kname, "distance_ft": [lo, hi], "n": len(got)}
            res = {"nearest": [], "bilinear": []}
            for r, c in got:
                s = {"row": int(r), "col": int(c), "x": float(xc[c]), "y": float(yc[r]), "gdal": kname}
                for m in res:
                    sl = tl.sight_line(sg, (target.x, target.y), target.z, (s["x"], s["y"]), eye, cc=cc,
                                       step=1.5 * a.step_cells, ground=gg, method=m)
                    s[m] = sl.status
                    s[f"{m}_need_ft"] = sl.min_visible_height
                    res[m].append(sl.status)
                s["distance_ft"] = sl.distance
                samples.append(s)
            want = "visible" if k == vs.VISIBLE else "blocked"
            for m, v in res.items():
                dis = sum(x != want for x in v)
                rec[m] = {"disagree": dis, "rate": dis / max(len(v), 1), "wilson95": wilson(dis, len(v))}
            strata.append(rec)
            print(f"  {kname:13s} {lo:>5}-{hi:<5} ft: n {len(got)}, solid-column disagrees "
                  f"{rec['nearest']['disagree']} {rec['nearest']['wilson95']}, bilinear {rec['bilinear']['disagree']}",
                  flush=True)
    # Needed eye height where GDAL says line of sight but the solid-column reading is blocked.
    fv = [s for s in samples if s["gdal"] == "line of sight" and s["nearest"] == "blocked"]
    need = sorted(s["nearest_need_ft"] for s in fv if np.isfinite(s["nearest_need_ft"]))
    out = {"description": __doc__.strip().splitlines()[0], "synthetic": False,
           "sample_design": {"per_stratum": a.per_stratum, "strata": "GDAL class x distance band, land only, "
                             "unknown and eye-inside cells excluded", "seed": a.seed,
                             "step_ft": 1.5 * a.step_cells, "eye_ft": eye, "surface": "gaps filled"},
           "inputs": {k: {"path": str(v.relative_to(ROOT)), "sha256": hashes[k]} for k, v in paths.items()},
           "slice2_manifest_generated_utc": man.get("generated_utc"),
           "strata": strata,
           "gdal_visible_solid_blocked_needed_eye_ft": {
               "n": len(need), "median": need[len(need) // 2] if need else None,
               "p90": need[int(0.9 * (len(need) - 1))] if need else None},
           "seconds": round(time.perf_counter() - t0, 1),
           "samples": samples}
    (s2 / "validation_land.json").write_text(json.dumps(out, indent=1, default=float))
    print(f"wrote {s2 / 'validation_land.json'} in {out['seconds']} s")


if __name__ == "__main__":
    main()
