"""Slice 1: terrain-only visibility of the Capitol working target over a small area.

    scripts/in-container.sh python -I src/slice1.py --config config/slice1.toml

Writes analysis rasters, sensitivity and validation results, and a manifest to
data/derived/slice1/ (gitignored). Everything here is terrain-only: no buildings,
trees or other structures, and no claim that any place has a real view.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import time
import tomllib
from pathlib import Path

import numpy as np
import rasterio
from rasterio.merge import merge
from rasterio.warp import Resampling, reproject

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gdal_tool  # noqa: E402
import handoff  # noqa: E402
import inspect_sources as insp  # noqa: E402
import terrain_los as tl  # noqa: E402
import viewshed as vs  # noqa: E402

TILE = 2250.0


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def tiles_for(area: dict) -> list[str]:
    xs = np.arange(area["xmin"], area["xmax"], TILE)
    ys = np.arange(area["ymin"], area["ymax"], TILE)
    return [insp.tile_name(x + 1, y + 1) for y in ys for x in xs]


def build_mosaic(cfg_src: dict, area: dict, cache: Path, out: Path) -> dict:
    names = tiles_for(area)
    records, paths = [], []
    for n in names:
        info, tif = insp.inspect_dem(cfg_src, cache, n)
        if info["crs_epsg"] != 7599 or info["cell_size"] != [1.5, 1.5] or info["nodata_cells"]:
            raise SystemExit(f"tile {n} does not match expectations: {info}")
        records.append({"tile": n, "url": info["fetched"]["url"], "zip_sha256": info["fetched"]["sha256"],
                        "zip_md5_etag_verified": info["fetched"]["etag_verified"],
                        "min_ft": info["min"], "max_ft": info["max"]})
        paths.append(tif)
    srcs = [rasterio.open(p) for p in paths]
    arr, tr = merge(srcs, bounds=(area["xmin"], area["ymin"], area["xmax"], area["ymax"]), res=1.5,
                    nodata=-999999.0)
    prof = dict(srcs[0].profile, width=arr.shape[2], height=arr.shape[1], transform=tr,
                compress="deflate", predictor=3, tiled=True, bigtiff="IF_SAFER")
    for s in srcs:
        s.close()
    out.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(out, "w", **prof) as o:
        o.write(arr)
        o.update_tags(VERTICAL_DATUM="NAVD88 (GEOID18)", VERTICAL_UNIT="US survey foot",
                      SOURCE="USGS 3DEP Dane County 2024 (WI_5County_B24), NV5 Geospatial")
    z = arr[0]
    return {"tiles": records, "path": str(out), "shape": list(z.shape), "transform": list(tr)[:6],
            "nodata_cells": int((z == -999999.0).sum()), "min_ft": float(z.min()), "max_ft": float(z.max())}


def lake_mask(z: np.ndarray, min_cells: int = 50_000) -> tuple[np.ndarray, list[float]]:
    """Hydro-flattened water: elevation values repeated over large areas."""
    vals, counts = np.unique(np.round(z, 3), return_counts=True)
    levels = vals[counts >= min_cells]
    return np.isin(np.round(z, 3), levels), [float(v) for v in levels]


def resample(src: Path, dst: Path, cell: float) -> None:
    with rasterio.open(src) as s:
        f = cell / s.res[0]
        w, h = int(round(s.width / f)), int(round(s.height / f))
        tr = s.transform * s.transform.scale(f, f)
        out = np.empty((h, w), np.float32)
        reproject(rasterio.band(s, 1), out, src_transform=s.transform, src_crs=s.crs, dst_transform=tr,
                  dst_crs=s.crs, resampling=Resampling.average, src_nodata=s.nodata, dst_nodata=s.nodata)
        prof = dict(s.profile, width=w, height=h, transform=tr)
    with rasterio.open(dst, "w", **prof) as o:
        o.write(out, 1)


def cell_of(transform, x, y):
    r, c = rasterio.transform.rowcol(transform, x, y)
    return int(r), int(c)


LOW_CLEARANCE_FT = 2.0 / 0.3048006096012192  # 2 m: roughly people, cars, fences and hedges, none of which are in a bare-earth DEM


def low_stretches(sl, threshold: float) -> dict:
    """Where the sight line passes less than `threshold` above (curvature-corrected) bare ground,
    as distance ranges from the observer. The first stretch, next to the observer, is
    unavoidable whenever the eye height is below the threshold."""
    dist = (1 - sl.t) * sl.distance           # distance from the observer
    low = (sl.line - sl.terrain) < threshold
    o = np.argsort(dist); dist, low, clr = dist[o], low[o], (sl.line - sl.terrain)[o]
    runs, start = [], None
    for i, flag in enumerate(low):
        if flag and start is None:
            start = i
        if (not flag or i == len(low) - 1) and start is not None:
            end = i if flag else i - 1
            runs.append({"from_ft": float(dist[start]), "to_ft": float(dist[end]),
                         "min_clearance_ft": float(clr[start:end + 1].min())})
            start = None
    # A stretch that starts at the first sample is the observer's own surroundings; others are pinch points.
    beyond = [r for r in runs if r["from_ft"] > dist[0] + 1e-6]
    return {"threshold_ft": threshold, "stretches": runs, "pinch_points_away_from_observer": beyond}


def summarize(cls: np.ndarray, water: np.ndarray) -> dict:
    land = ~water
    out = {"cells": int(cls.size)}
    for k, name in vs.CLASS_NAMES.items():
        out[name] = int((cls == k).sum())
    out["visible_fraction_all"] = float((cls == vs.VISIBLE).mean())
    out["visible_fraction_land"] = float((cls[land] == vs.VISIBLE).mean())
    return out


def compare(base: np.ndarray, other: np.ndarray, water: np.ndarray) -> dict:
    changed = base != other
    land = ~water
    return {"changed_cells": int(changed.sum()), "changed_fraction": float(changed.mean()),
            "changed_fraction_land": float(changed[land].mean()),
            "visible_to_blocked": int(((base == vs.VISIBLE) & (other == vs.BLOCKED)).sum()),
            "blocked_to_visible": int(((base == vs.BLOCKED) & (other == vs.VISIBLE)).sum())}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", type=Path, default=Path("config/slice1.toml"))
    ap.add_argument("--source-config", type=Path, default=Path("config/slice0.toml"))
    ap.add_argument("--cache", type=Path, default=Path("data/raw"))
    ap.add_argument("--out", type=Path, default=Path("data/derived/slice1"))
    args = ap.parse_args(argv)
    cfg = tomllib.loads(args.config.read_text())
    src_cfg = tomllib.loads(args.source_config.read_text())
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    timings = {}
    t0 = time.perf_counter()

    mosaic_path = out / "dem_1.5ft.tif"
    mosaic = build_mosaic(src_cfg, cfg["area"], args.cache, mosaic_path)
    produced = [mosaic_path]          # every file this run writes; the manifest lists only these
    timings["fetch_and_mosaic_s"] = time.perf_counter() - t0
    if mosaic["nodata_cells"]:
        print(f"note: {mosaic['nodata_cells']} no-data cells; they will be classed unknown")
    with rasterio.open(mosaic_path) as d:
        z = d.read(1)
        transform = d.transform
    water, lake_levels = lake_mask(z)

    m, t = cfg["model"], cfg["target"]
    target = vs.Target(t["x"], t["y"], t["z"])
    eye, cc = m["eye_height_ft"], m["curvature_refraction"]
    tags = {"MODEL": "terrain only (bare-earth DEM); no buildings or vegetation",
            "TARGET": f"{t['label']}: x={t['x']} y={t['y']} z={t['z']} ft NAVD88 (GEOID18)",
            "EYE_HEIGHT_FT": str(eye), "CURVATURE_REFRACTION": str(cc),
            "UNITS": "US survey feet (EPSG:7599 horizontal; NAVD88 GEOID18 vertical)"}

    # ---- baseline
    base = vs.terrain_visibility(mosaic_path, target, cc=cc, workdir=out)
    timings["baseline_viewshed_s"] = base.seconds
    base_cls = vs.classify(base, eye)
    vs.write_classes(out / "terrain_only_classes_1.5ft.tif", base_cls, base, tags)
    vs.write_need(out / "terrain_only_min_visible_height_1.5ft.tif", base, tags)
    np.save(out / "_water.npy", water)
    produced += [out / "terrain_only_classes_1.5ft.tif", out / "terrain_only_min_visible_height_1.5ft.tif",
                 out / "_water.npy"]

    report = {"baseline": {"observer_cell_z_ft": base.observer_cell_z, "oz_ft": base.oz,
                           "summary": summarize(base_cls, water)},
              "lake_levels_ft": lake_levels, "water_cells": int(water.sum())}

    # ---- sensitivity: eye height (no rerun needed)
    s = cfg["sensitivity"]
    report["eye_height"] = {}
    for h in s["eye_heights_ft"]:
        c = vs.classify(base, h)
        report["eye_height"][str(h)] = {"summary": summarize(c, water), "vs_baseline": compare(base_cls, c, water)}

    # ---- sensitivity: target elevation
    report["target_elevation"] = {}
    for off in s["target_offsets_ft"]:
        r = vs.terrain_visibility(mosaic_path, vs.Target(target.x, target.y, target.z + off), cc=cc, workdir=out)
        c = vs.classify(r, eye)
        report["target_elevation"][f"{off:+g}"] = {"target_z_ft": target.z + off, "seconds": r.seconds,
                                                   "summary": summarize(c, water),
                                                   "vs_baseline": compare(base_cls, c, water)}
        if off == min(s["target_offsets_ft"]):
            vs.write_classes(out / f"terrain_only_classes_target{off:+g}ft.tif", c, r,
                             dict(tags, TARGET=f"sensitivity: working target {off:+g} ft"))
            produced.append(out / f"terrain_only_classes_target{off:+g}ft.tif")

    # ---- sensitivity: curvature/refraction, and the uncorrected-GDAL error it guards against
    report["curvature"] = {}
    for name, coeff in [("none", 0.0)] + [(f"cc={v}", v) for v in s["curvature"] if v != 0.0] + \
                       [("gdal_default_unscaled", cc / tl.US_FT_M)]:
        r = vs.terrain_visibility(mosaic_path, target, cc=coeff, workdir=out)
        c = vs.classify(r, eye)
        report["curvature"][name] = {"physical_cc": coeff, "seconds": r.seconds,
                                     "summary": summarize(c, water), "vs_baseline": compare(base_cls, c, water)}

    # ---- sensitivity: resolution
    report["resolution"] = {}
    for cell in s["cells_ft"]:
        p = out / f"dem_{cell:g}ft.tif"
        resample(mosaic_path, p, cell)
        produced.append(p)
        r = vs.terrain_visibility(p, target, cc=cc, workdir=out)
        c = vs.classify(r, eye)
        f = int(round(cell / m["native_cell_ft"]))
        up = np.repeat(np.repeat(c, f, 0), f, 1)[: base_cls.shape[0], : base_cls.shape[1]]
        report["resolution"][f"{cell:g}ft"] = {"seconds": r.seconds, "observer_cell_z_ft": r.observer_cell_z,
                                               "summary": summarize(c, water[::f, ::f]),
                                               "vs_baseline_at_native": compare(base_cls, up, water)}
        vs.write_classes(out / f"terrain_only_classes_{cell:g}ft.tif", c, r, dict(tags, CELL_FT=str(cell)))
        produced.append(out / f"terrain_only_classes_{cell:g}ft.tif")

    # ---- validation: independent checker on random cells and the desk candidates
    t1 = time.perf_counter()
    grid = tl.Grid(z, transform, -999999.0)
    rng = np.random.default_rng(cfg["validation"]["seed"])
    n = cfg["validation"]["random_cells"]
    rows, cols = rng.integers(0, z.shape[0], n), rng.integers(0, z.shape[1], n)
    samples = []
    for r_, c_ in zip(rows, cols):
        x, y = rasterio.transform.xy(transform, int(r_), int(c_))
        if np.hypot(x - target.x, y - target.y) < 10 * m["native_cell_ft"]:
            continue
        sl = tl.sight_line(grid, (target.x, target.y), target.z, (x, y), 0.0, cc=cc)
        samples.append({"row": int(r_), "col": int(c_), "x": x, "y": y, "water": bool(water[r_, c_]),
                        "gdal_need": max(float(base.need[r_, c_]), 0.0),
                        "checker_need": max(sl.min_visible_height, 0.0), "checker_status_at_eye":
                        "visible" if sl.min_visible_height <= eye else "blocked", "distance_ft": sl.distance})
    gd = np.array([q["gdal_need"] for q in samples]); ck = np.array([q["checker_need"] for q in samples])
    d = gd - ck
    agree = (gd <= eye) == (ck <= eye)
    near = np.abs(ck - eye) < 2.0
    report["validation"] = {
        "n": len(samples), "seconds": time.perf_counter() - t1,
        "class_agreement_at_eye": float(agree.mean()),
        "disagreements": int((~agree).sum()),
        "disagreements_within_2ft_of_threshold": int((~agree & near).sum()),
        "need_abs_diff_ft": {"median": float(np.median(abs(d))), "p90": float(np.percentile(abs(d), 90)),
                             "p99": float(np.percentile(abs(d), 99)), "max": float(abs(d).max())},
        "need_abs_diff_ft_where_either_below_20ft": float(np.median(abs(d[(gd < 20) | (ck < 20)]))) if ((gd < 20) | (ck < 20)).any() else None,
        "worst": sorted(samples, key=lambda q: -abs(q["gdal_need"] - q["checker_need"]))[:8],
    }
    json.dump(samples, open(out / "validation_samples.json", "w"), indent=1)
    produced.append(out / "validation_samples.json")

    # Candidates: GDAL value at the containing cell, plus the full checker profile.
    import inspect_sources  # noqa: F401  (for clarity: coordinates come from the Slice 0 report)
    s0 = json.loads(Path("docs/inspection/slice0-report.json").read_text())["candidates"]
    report["candidates"] = {}
    profiles = {}
    for key, c in s0.items():
        x, y = c["x_ft"], c["y_ft"]
        r_, c_ = cell_of(transform, x, y)
        sl = tl.sight_line(grid, (target.x, target.y), target.z, (x, y), eye, cc=cc)
        report["candidates"][key] = {
            "label": c["label"], "status": "desk candidate; not field-checked", "x_ft": x, "y_ft": y,
            "gdal_need_ft": float(base.need[r_, c_]), "checker_need_ft": sl.min_visible_height,
            "checker_min_clearance_at_eye_ft": sl.min_clearance, "tightest_point": sl.tightest_xy,
            "low_clearance_stretches": low_stretches(sl, LOW_CLEARANCE_FT),
            "distance_ft": sl.distance, "terrain_only_result_at_eye":
                "terrain permits line of sight" if sl.min_visible_height <= eye else "terrain blocks the line",
            "by_scenario_gdal_need_ft": {}}
        profiles[key] = {"t": sl.t.tolist()[::4], "terrain": sl.terrain.tolist()[::4], "line": sl.line.tolist()[::4],
                         "distance_ft": sl.distance}
    json.dump(profiles, open(out / "candidate_profiles.json", "w"))
    produced.append(out / "candidate_profiles.json")

    timings["total_s"] = time.perf_counter() - t0
    outputs = handoff.record_outputs(produced)
    manifest = {
        "product": "terrain-only line of sight to the Capitol working target (Slice 1 experiment)",
        "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "config": tomllib.loads(args.config.read_text()),
        "definitions": {
            "visible": "straight line from eye (ground + eye height) to the target clears the curvature-corrected bare-earth DEM",
            "blocked": "the bare-earth DEM rises above that line somewhere between",
            "unknown": "the answer depends on input no-data cells",
            "out_of_range": "outside the analysis area",
            "not_included": "buildings, bridges' undersides, trees, the Capitol building itself, weather, visual acuity"},
        "class_codes": {str(k): v for k, v in vs.CLASS_NAMES.items()},
        "software": {"gdal": gdal_tool.version(), "python": sys.version.split()[0],
                     "rasterio": rasterio.__version__, "numpy": np.__version__},
        "input": mosaic, "outputs": outputs, "timings": timings, "results": report,
    }
    handoff.write_manifest(out, manifest)
    stale = handoff.unlisted_files(out, manifest)
    if stale:
        print(f"note: files in {out} not written by this run (not in the manifest): {stale}")
    b = report["baseline"]["summary"]
    print(f"baseline: {b['visible_fraction_all']:.1%} of cells visible ({b['visible_fraction_land']:.1%} of land); "
          f"validation agreement {report['validation']['class_agreement_at_eye']:.3f}; total {timings['total_s']:.0f}s")
    for k, c in report["candidates"].items():
        print(f"{k}: gdal need {c['gdal_need_ft']:.2f} ft, checker {c['checker_need_ft']:.2f} ft -> {c['terrain_only_result_at_eye']}")


if __name__ == "__main__":
    main()
