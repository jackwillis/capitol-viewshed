"""Full-area exact solid-column classification of the 2024 surveyed surface.

The same five states and the same scenario logic as the GDAL layer
(viewshed.classify_surface), with GDAL's horizon interpolation replaced by the
exact line calculation of solid_column.exact_line. 'Exact' means exact for the
specified grid and the solid-column assumption, not field truth: leaf-off
trees are porous, and a highest-return column extrudes canopy to the ground.

Per gap scenario s ('gaps filled' = obstruction_high, 'gaps empty' =
obstruction_low), for every cell:
  eye inside   if surface_s - ground > eye   (the observer's own cell, as GDAL's)
  visible      if no other crossed column rises above the line
  blocked      otherwise
and the cell is unknown where the two scenarios differ. The scenarios are
assumptions about what the survey missed, not bounds.

Shortcut, checked rather than assumed: if gaps-empty <= gaps-filled in every
cell, a line clear over 'gaps filled' is clear over 'gaps empty', so only lines
blocked (or eye-inside) under 'gaps filled' are read again.

Run: scripts/in-container.sh python -I src/solid_column_full.py [--workers N]
Writes data/derived/solid_column/ (classes, per-scenario classes, manifest.json).
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import resource
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio

sys.path.insert(0, str(Path(__file__).resolve().parent))
import handoff  # noqa: E402
import solid_column as S  # noqa: E402
import viewshed as vs  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
G = {}  # filled before the workers fork; shared copy-on-write


def line_class(surf, r, c):
    g = G
    x = g["tr"].c + g["tr"].a * (c + 0.5)
    y = g["tr"].f + g["tr"].e * (r + 0.5)
    if abs(x - g["tx"]) < 1e-9 and abs(y - g["ty"]) < 1e-9:
        return vs.VISIBLE
    res = S.exact_line(surf, g["dem"], g["tr"], g["tx"], g["ty"], g["tz"], x, y, g["eye"], g["cc"])
    if res is None:
        return 0
    return vs.BLOCKED if res["blocked"] else vs.VISIBLE


def work(rows):
    g = G
    r0, r1 = rows
    hi_s, lo_s, dem = g["hi"][r0:r1], g["lo"][r0:r1], g["dem"][r0:r1]
    cls_hi = np.where(hi_s - dem > g["eye"], vs.INSIDE, 0).astype(np.uint8)
    cls_lo = np.where(lo_s - dem > g["eye"], vs.INSIDE, 0).astype(np.uint8)
    n_hi = n_lo = 0
    for i in range(r1 - r0):
        r = r0 + i
        for c in np.flatnonzero(cls_hi[i] == 0):
            cls_hi[i, c] = line_class(g["hi"], r, c); n_hi += 1
        for c in np.flatnonzero(cls_lo[i] == 0):
            if cls_hi[i, c] == vs.VISIBLE and g["lo_le_hi"]:
                cls_lo[i, c] = vs.VISIBLE
            else:
                cls_lo[i, c] = line_class(g["lo"], r, c); n_lo += 1
    return r0, r1, cls_hi, cls_lo, n_hi, n_lo, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def mem_sampler(stop, out):
    """System-wide memory in use (MemTotal - MemAvailable), sampled every 2 s."""
    def used():
        m = dict(l.split(":") for l in Path("/proc/meminfo").read_text().splitlines())
        kb = lambda k: int(m[k].split()[0])  # noqa: E731
        return (kb("MemTotal") - kb("MemAvailable")) * 1024
    base = used()
    out["baseline_bytes"] = base
    out["peak_bytes"] = base
    while not stop.wait(2):
        out["peak_bytes"] = max(out["peak_bytes"], used())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    ap.add_argument("--rows-per-task", type=int, default=25)
    ap.add_argument("--rows", type=str, default=None, help="r0:r1 for a trial on part of the area")
    a = ap.parse_args()
    s1, s2 = ROOT / "data/derived/slice1", ROOT / "data/derived/slice2"
    out = ROOT / "data/derived/solid_column"
    out.mkdir(parents=True, exist_ok=True)
    man_path = s2 / "manifest.json"
    man = json.loads(man_path.read_text())
    if not man.get("complete"):
        raise SystemExit("Slice 2 manifest is not complete")
    listed = {Path(p).name: v for p, v in man["outputs"].items()} if isinstance(man["outputs"], dict) else {}
    paths = {"dem": s1 / "dem_1.5ft.tif", "surface_gaps_filled": s2 / "surface_obstruction_high_1.5ft.tif",
             "surface_gaps_empty": s2 / "surface_obstruction_low_1.5ft.tif",
             "gdal_classes": s2 / "surface_classes_1.5ft.tif"}
    inputs = {}
    for k, p in paths.items():
        h = handoff.sha256(p)
        want = listed.get(p.name, {}).get("sha256") if p.parent == s2 else None
        if p.parent == s2 and want != h:
            raise SystemExit(f"{p.name} is not the file the Slice 2 manifest lists")
        inputs[k] = {"path": str(p.relative_to(ROOT)), "sha256": h}
    c1 = man["slice1_config"]
    t = c1["target"]
    with rasterio.open(paths["dem"]) as d:
        dem = d.read(1); tr = d.transform; crs = d.crs
    with rasterio.open(paths["surface_gaps_filled"]) as d:
        hi = d.read(1)
    with rasterio.open(paths["surface_gaps_empty"]) as d:
        lo = d.read(1)
    lo_le_hi = bool(np.all(lo <= hi))
    G.update(dem=dem, hi=hi, lo=lo, tr=tr, tx=t["x"], ty=t["y"], tz=t["z"], lo_le_hi=lo_le_hi,
             eye=c1["model"]["eye_height_ft"], cc=c1["model"]["curvature_refraction"])
    r_lo, r_hi = (0, dem.shape[0]) if a.rows is None else map(int, a.rows.split(":"))
    tasks = [(r, min(r + a.rows_per_task, r_hi)) for r in range(r_lo, r_hi, a.rows_per_task)]
    cls_hi = np.zeros(dem.shape, np.uint8)
    cls_lo = np.zeros(dem.shape, np.uint8)
    mem, stop = {}, threading.Event()
    th = threading.Thread(target=mem_sampler, args=(stop, mem), daemon=True)
    th.start()
    t0 = time.perf_counter()
    n_hi = n_lo = 0
    worker_rss = 0
    with mp.get_context("fork").Pool(a.workers) as pool:
        for k, (r0, r1, ch, cl, nh, nl, rss) in enumerate(pool.imap_unordered(work, tasks)):
            cls_hi[r0:r1], cls_lo[r0:r1] = ch, cl
            n_hi += nh; n_lo += nl; worker_rss = max(worker_rss, rss)
            if k % 20 == 0 or k == len(tasks) - 1:
                el = time.perf_counter() - t0
                print(f"  {k + 1}/{len(tasks)} tasks, {el:.0f} s, eta {el / (k + 1) * (len(tasks) - k - 1):.0f} s",
                      flush=True)
    wall = time.perf_counter() - t0
    stop.set(); th.join()
    cls = np.where(cls_hi == cls_lo, cls_hi, vs.UNKNOWN).astype(np.uint8)
    cls[(cls_hi == 0) | (cls_lo == 0)] = 0
    if a.rows is not None:
        cls[:r_lo] = cls[r_hi:] = 0
    tags = {"MODEL": "2024 surveyed surface, each cell an opaque square column; exact line calculation for this "
                     "grid (not field truth); leaf-off trees treated as solid",
            "CLASSES": "1 visible, 2 blocked, 3 unknown (gap scenarios differ), 4 out of range, 5 eye inside surface",
            "EYE_HEIGHT_FT": str(G["eye"]), "CURVATURE_REFRACTION": str(G["cc"]),
            "TARGET": f"x={t['x']} y={t['y']} z={t['z']}", "SLICE2_MANIFEST_SHA256": handoff.sha256(man_path)}
    produced = []

    def write(name, arr, extra=None):
        p = out / name
        with rasterio.open(p, "w", driver="GTiff", width=arr.shape[-1], height=arr.shape[-2],
                           count=1 if arr.ndim == 2 else arr.shape[0], dtype="uint8", crs=crs, transform=tr,
                           compress="deflate", tiled=True, nodata=0) as d:
            d.write(arr, 1) if arr.ndim == 2 else d.write(arr)
            d.update_tags(**tags, **(extra or {}))
        produced.append(p)

    suffix = "" if a.rows is None else "_trial"
    write(f"solid_classes_1.5ft{suffix}.tif", cls)
    write(f"solid_scenario_classes_1.5ft{suffix}.tif", np.stack([cls_hi, cls_lo]),
          {"BANDS": "1 gaps filled, 2 gaps empty (each: 1 visible, 2 blocked, 5 eye inside)"})
    try:
        git = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    except OSError:
        git = None          # no git in the container: the code hashes below identify the code
    code = {f"src/{n}": handoff.sha256(ROOT / "src" / n) for n in ("solid_column_full.py", "solid_column.py")}
    manifest = {"description": __doc__.strip().splitlines()[0], "synthetic": False,
                "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "code_commit": git or None, "code_sha256": code, "rows": [r_lo, r_hi],
                "inputs": {"slice2_manifest": {"path": str(man_path.relative_to(ROOT)),
                                               "sha256": handoff.sha256(man_path),
                                               "generated_utc": man.get("generated_utc")}, **inputs},
                "model": {"eye_ft": G["eye"], "curvature_refraction": G["cc"], "target": t,
                          "scenarios": {"gaps filled": inputs["surface_gaps_filled"]["path"],
                                        "gaps empty": inputs["surface_gaps_empty"]["path"]},
                          "gaps_empty_le_gaps_filled_everywhere": lo_le_hi},
                "run": {"workers": a.workers, "wall_seconds": round(wall, 1), "lines_gaps_filled": n_hi,
                        "lines_gaps_empty": n_lo, "worker_max_rss_bytes": worker_rss * 1024,
                        "parent_max_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024,
                        "system_memory_in_use_baseline_bytes": mem.get("baseline_bytes"),
                        "system_memory_in_use_peak_bytes": mem.get("peak_bytes"),
                        "cpu": os.cpu_count()},
                "counts": {int(k): int((cls == k).sum()) for k in range(6)},
                "outputs": handoff.record_outputs(produced)}
    handoff.write_manifest(out, manifest) if a.rows is None else \
        (out / "manifest_trial.json").write_text(json.dumps(manifest, indent=1))
    print(json.dumps({k: manifest[k] for k in ("run", "counts")}, indent=1))


if __name__ == "__main__":
    main()
