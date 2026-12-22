"""Slice 2 experiment: the "2024 surveyed surface" model compared with terrain only.

    scripts/in-container.sh python -I src/slice2.py

Needs the Slice 1 outputs (data/derived/slice1/). Writes analysis rasters, a
model comparison, validation, representative sightlines and a manifest to
data/derived/slice2/ (gitignored; derived data are not published yet).

The surface is the highest kept LiDAR return per 1.5 ft DEM cell, from the
April 2024 leaf-off survey. It includes buildings, trees, wires, vehicles and
anything else the survey recorded, all treated as solid. The person stands on
the bare-earth DEM with eyes at the Slice 1 eye height. Nothing here is a field
observation.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import resource
import sys
import time
import tomllib
from pathlib import Path

import laspy
import numpy as np
import pyproj
import rasterio
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.ops import transform as shp_transform, unary_union

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gdal_tool  # noqa: E402
import handoff  # noqa: E402
import inspect_sources as insp  # noqa: E402
import slice1  # noqa: E402
import surface as sf  # noqa: E402
import terrain_los as tl  # noqa: E402
import viewshed as vs  # noqa: E402

DIFF = {1: "line of sight in both models", 2: "blocked in both models",
        3: "terrain allows; surveyed surface blocks", 4: "terrain allows; eye inside surveyed surface",
        5: "terrain blocks; surveyed surface allows", 6: "terrain blocks; eye inside surveyed surface",
        7: "unknown in either model", 8: "outside analysis range"}


def rss_mb() -> dict:
    s, c = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    return {"python_peak_mb": s.ru_maxrss / 1024, "largest_child_peak_mb": c.ru_maxrss / 1024}


PRODUCED: list[Path] = []   # every file this run writes; the manifest lists only these


def write_raster(path: Path, arr, transform, crs, tags: dict, desc: str, nodata=None, cmap=None):
    arr = np.asarray(arr)
    prof = dict(driver="GTiff", width=arr.shape[-1], height=arr.shape[-2], count=1 if arr.ndim == 2 else arr.shape[0],
                dtype=arr.dtype.name, crs=crs, transform=transform, compress="deflate", tiled=True,
                nodata=nodata, bigtiff="IF_SAFER")
    if arr.dtype.kind == "f":
        prof["predictor"] = 3
    with rasterio.open(path, "w", **prof) as o:
        o.write(arr if arr.ndim == 3 else arr[None])
        if cmap:
            o.write_colormap(1, cmap)
        o.update_tags(**tags)
        o.set_band_description(1, desc)
    if not Path(path).name.startswith("_"):
        PRODUCED.append(Path(path))


# --- inputs -----------------------------------------------------------------------------------

def fetch_point_tiles(src_cfg, names, cache):
    d = src_cfg["delivery"]
    listing = json.loads((cache / "listing" / "Classified_LAS_Classified_LAS.json").read_text())
    laz, mshr, missing = [], [], []
    for n in names:
        if f"{n}.laz" not in listing:
            missing.append(n)
            continue
        laz.append(insp.fetch(f"{d['base']}/{d['laz_tile'].format(name=n)}", cache / "laz" / f"{n}.laz"))
        mshr.append(insp.fetch(f"{d['base']}/{d['mshr_tile'].format(name=n)}", cache / "mshr" / f"{n}.tif"))
    return laz, mshr, missing


def grid_points(laz_records, dem, transform, raised_ft):
    """Highest kept return per cell, plus counts for coverage and the
    multiple-return indicator. One pass, chunked, so memory stays bounded."""
    shape = dem.shape
    zmax = np.full(shape, -np.inf, np.float32)
    count = np.zeros(shape, np.uint16)
    raised = np.zeros(shape, np.uint16)
    raised_multi = np.zeros(shape, np.uint16)
    per_class, tiles = {}, []
    for rec in laz_records:
        t0 = time.perf_counter()
        n_in = n_tot = 0
        with laspy.open(rec["path"], laz_backend=laspy.LazBackend.LazrsParallel) as f:
            hdr = f.header
            for pts in f.chunk_iterator(4_000_000):
                cls = np.asarray(pts.classification)
                wh = np.asarray(pts.withheld).astype(bool)
                keep = sf.keep_mask(cls, wh)
                for k in np.unique(cls):
                    m = cls == k
                    e = per_class.setdefault(int(k), {"points": 0, "kept": 0, "withheld": 0})
                    e["points"] += int(m.sum()); e["kept"] += int((m & keep).sum()); e["withheld"] += int((m & wh).sum())
                x, y, z = np.asarray(pts.x)[keep], np.asarray(pts.y)[keep], np.asarray(pts.z)[keep]
                nr = np.asarray(pts.number_of_returns)[keep]
                n_tot += len(cls)
                n_in += sf.accumulate_max(zmax, count, x, y, z, transform)
                r, c, inside = sf.cell_index(x, y, transform, shape)
                r, c, z, nr = r[inside], c[inside], z[inside], nr[inside]
                up = (z - dem[r, c]) > raised_ft
                flat = r[up] * shape[1] + c[up]
                raised.reshape(-1)[:] += np.bincount(flat, minlength=dem.size).astype(np.uint16)
                fm = flat[nr[up] > 1]
                raised_multi.reshape(-1)[:] += np.bincount(fm, minlength=dem.size).astype(np.uint16)
        tiles.append({"tile": Path(rec["path"]).stem, "url": rec["url"], "sha256": rec["sha256"],
                      "etag_verified": rec["etag_verified"], "points": int(hdr.point_count),
                      "kept_inside_area": n_in, "seconds": round(time.perf_counter() - t0, 1)})
        print(f"  {tiles[-1]['tile']}: {hdr.point_count:,} points, {tiles[-1]['seconds']} s", flush=True)
    zmax[np.isneginf(zmax)] = np.nan
    return zmax, count, raised, raised_multi, per_class, tiles


def mshr_check(mshr_records, zmax, transform):
    """Compare our 1.5 ft surface, as a 3 ft maximum, with the vendor's 3 ft
    maximum-surface-height raster (same WISCRS Dane grid; its GeoTIFF carries the
    CRS). The vendor assigns a point on a horizontal cell edge to the cell north
    of it; our gridding assigns it south. src/audit_vendor_mshr.py shows that this
    edge rule alone explains every difference reported here."""
    diffs, nodata_mismatch, cells = [], 0, 0
    x0, y0 = transform.c, transform.f
    for rec in mshr_records:
        with rasterio.open(rec["path"]) as d:
            a = d.read(1).astype(np.float64)
            b = d.bounds
            nd = d.nodata
        c0, r0 = int(round((b.left - x0) / 1.5)), int(round((y0 - b.top) / 1.5))
        sub = zmax[r0:r0 + a.shape[0] * 2, c0:c0 + a.shape[1] * 2]
        if sub.shape != (a.shape[0] * 2, a.shape[1] * 2):
            continue
        ours = np.nanmax(sub.reshape(a.shape[0], 2, a.shape[1], 2), axis=(1, 3)) \
            if not np.isnan(sub).all() else np.full(a.shape, np.nan)
        v = (a != nd) & ~np.isnan(ours)
        nodata_mismatch += int(((a == nd) != np.isnan(ours)).sum())
        cells += a.size
        diffs.append((ours[v] - a[v]).astype(np.float32))
    d = np.concatenate(diffs)
    ad = np.abs(d)
    return {"tiles": len(diffs), "cells_compared": int(d.size), "cells_total": cells,
            "nodata_pattern_mismatch_cells": nodata_mismatch,
            "fraction_identical_within_0.01ft": float((ad <= 0.011).mean()),
            "fraction_within_0.5ft": float((ad <= 0.5).mean()),
            "ours_higher_by_over_1ft": float((d > 1).mean()), "ours_lower_by_over_1ft": float((d < -1).mean()),
            "abs_diff_ft": {"median": float(np.median(ad)), "p99": float(np.percentile(ad, 99)), "max": float(ad.max())}}


def build_surfaces(zmax, dem, water, transform, target, cfg, cap_radius, thin_removed):
    return sf.prepare(zmax, dem, water, transform, (target.x, target.y), target.z,
                      grow=cfg["surface"]["gap_grow_cells"], cap_radius=cap_radius,
                      cap_ring=cfg["target_object"]["cap_ring_ft"], thin_removed=thin_removed)


def run_model(tag, hi, lo, dem, transform, crs, target, cc, out):
    ph, pl = out / f"_surf_hi_{tag}.tif", out / f"_surf_lo_{tag}.tif"
    for p, a in ((ph, hi), (pl, lo)):
        write_raster(p, a, transform, crs, {}, "obstruction surface (US ft NAVD88)")
    res = vs.surface_visibility(dem, ph, pl, target, cc=cc, workdir=out)
    return res, (ph, pl)


def summarize5(cls, water):
    land = ~water
    out = {"cells": int(cls.size)}
    for k, name in vs.SURFACE_CLASS_NAMES.items():
        out[name] = int((cls == k).sum())
    out["visible_fraction_all"] = float((cls == vs.VISIBLE).mean())
    out["visible_fraction_land"] = float((cls[land] == vs.VISIBLE).mean())
    out["inside_fraction_land"] = float((cls[land] == vs.INSIDE).mean())
    out["unknown_fraction_all"] = float((cls == vs.UNKNOWN).mean())
    return out


def difference(terr, surf):
    d = np.zeros(terr.shape, np.uint8)
    tv, tb = terr == vs.VISIBLE, terr == vs.BLOCKED
    d[tv & (surf == vs.VISIBLE)] = 1
    d[tb & (surf == vs.BLOCKED)] = 2
    d[tv & (surf == vs.BLOCKED)] = 3
    d[tv & (surf == vs.INSIDE)] = 4
    d[tb & (surf == vs.VISIBLE)] = 5
    d[tb & (surf == vs.INSIDE)] = 6
    d[(terr == vs.UNKNOWN) | (surf == vs.UNKNOWN)] = 7
    d[(terr == vs.OUT_OF_RANGE) | (surf == vs.OUT_OF_RANGE)] = 8
    if (d == 0).any():
        raise AssertionError("unclassified difference cells")
    return d


def compare5(base, other, water):
    ch = base != other
    out = {"changed_cells": int(ch.sum()), "changed_fraction": float(ch.mean()),
           "changed_fraction_land": float(ch[~water].mean())}
    for a in vs.SURFACE_CLASS_NAMES:
        for b in vs.SURFACE_CLASS_NAMES:
            n = int(((base == a) & (other == b)).sum())
            if a != b and n:
                out[f"{a}->{b}"] = n
    return out


# --- validation -------------------------------------------------------------------------------

def validate(res, cls, dem, transform, target, eye, cc, cfg, water):
    v = cfg["validation"]
    rng = np.random.default_rng(v["seed"])
    sg = tl.Grid(res.surf_hi, transform)
    gg = tl.Grid(dem, transform)
    need = res.surf_hi + res.need_hi - dem  # "gaps filled" scenario: the surface the checker reads
    rows, cols = rng.integers(0, dem.shape[0], v["random_cells"]), rng.integers(0, dem.shape[1], v["random_cells"])
    samples, counts = [], {}
    t0 = time.perf_counter()
    for r_, c_ in zip(rows, cols):
        x, y = rasterio.transform.xy(transform, int(r_), int(c_))
        k = int(cls[r_, c_])
        counts[vs.SURFACE_CLASS_NAMES[k]] = counts.get(vs.SURFACE_CLASS_NAMES[k], 0) + 1
        if k not in (vs.VISIBLE, vs.BLOCKED) or np.hypot(x - target.x, y - target.y) < 15:
            continue
        rec = {"row": int(r_), "col": int(c_), "x": x, "y": y, "water": bool(water[r_, c_]),
               "gdal": "visible" if k == vs.VISIBLE else "blocked", "gdal_need_ft": float(need[r_, c_])}
        for m in ("nearest", "bilinear"):
            sl = tl.sight_line(sg, (target.x, target.y), target.z, (x, y), eye, cc=cc,
                               step=1.5 * v["step_cells"], ground=gg, method=m)
            rec[m] = sl.status
            rec[f"{m}_need_ft"] = sl.min_visible_height
        rec["distance_ft"] = sl.distance
        samples.append(rec)
    out = {"n_drawn": int(len(rows)), "classes_drawn": counts, "n_checked": len(samples),
           "seconds": time.perf_counter() - t0}
    for m in ("nearest", "bilinear"):
        agree = np.array([s["gdal"] == s[m] for s in samples])
        nb = np.array([abs(s[f"{m}_need_ft"] - eye) < 2.0 for s in samples])
        out[m] = {"class_agreement": float(agree.mean()), "disagreements": int((~agree).sum()),
                  "disagreements_within_2ft_of_threshold": int((~agree & nb).sum()),
                  "gdal_visible_checker_blocked": int(sum(s["gdal"] == "visible" and s[m] == "blocked" for s in samples)),
                  "gdal_blocked_checker_visible": int(sum(s["gdal"] == "blocked" and s[m] == "visible" for s in samples))}
        bb = [s for s in samples if s["gdal"] == "blocked" and s[m] == "blocked"]
        dd = np.abs([s["gdal_need_ft"] - s[f"{m}_need_ft"] for s in bb])
        out[m]["need_abs_diff_ft_where_both_blocked"] = {
            "n": len(bb), "n_with_value": int(np.isfinite(dd).sum()), "median": float(np.nanmedian(dd)),
            "p90": float(np.nanpercentile(dd, 90)), "max": float(np.nanmax(dd)),
            "note": "needed eye height over the 'gaps filled' surface (the one the checker reads); "
                    "GDAL reports 0 where the surface point itself is in view, so only blocked cells are compared"}
    out["worst_nearest"] = [s for s in samples if s["gdal"] != s["nearest"]][:10]
    return out, samples


# --- representative sightlines ------------------------------------------------------------------

def overpass(cfg, cache):
    sl = cfg["sightlines"]
    s, w, n, e = sl["bbox"]
    names = "|".join(sl["streets"])
    parks = "|".join(p[0] for p in sl["parks"])  # a regex "." also matches "."; no escaping needed
    q = (f'[out:json][timeout:90];(way["highway"]["name"~"^({names})$"]({s},{w},{n},{e});'
         f'way["leisure"="park"]["name"~"^({parks})$"]({s},{w},{n},{e});'
         f'relation["leisure"="park"]["name"~"^({parks})$"]({s},{w},{n},{e}););out geom;')
    dest = cache / "osm" / "slice2_overpass.json"
    meta = cache / "osm" / "slice2_overpass.query.txt"
    if dest.exists() and meta.exists() and meta.read_text() == q:
        return json.loads(dest.read_text()), {"path": str(dest), "sha256": slice1.sha256(dest), "query": q, "cached": True}
    import urllib.parse
    import urllib.request
    last = None
    for attempt in range(3):
        for url in sl["overpass"]:
            try:
                req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(),
                                             headers={"User-Agent": "capitol-viewshed-research/0.1"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    body = r.read()
                parsed = json.loads(body)
                if "elements" not in parsed:
                    raise ValueError("no elements in response")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(body)
                meta.write_text(q)
                return parsed, {"path": str(dest), "sha256": slice1.sha256(dest), "query": q, "endpoint": url,
                                "osm_base": parsed.get("osm3s", {}).get("timestamp_osm_base"),
                                "fetched_utc": dt.datetime.now(dt.timezone.utc).isoformat()}
            except Exception as ex:  # noqa: BLE001
                last = f"{url}: {ex}"
                print(f"  overpass attempt failed: {last}", flush=True)
        time.sleep(10 * (attempt + 1))
    raise SystemExit(f"Overpass failed: {last}")


def sample_points(osm, cfg, target, s0):
    to = pyproj.Transformer.from_crs(4326, 7599, always_xy=True).transform
    sl = cfg["sightlines"]
    pts = []
    by_street = {}
    for el in osm["elements"]:
        tags = el.get("tags", {})
        if el["type"] == "way" and "highway" in tags:
            by_street.setdefault(tags["name"], []).extend((g["lon"], g["lat"]) for g in el["geometry"])
    for name in sl["streets"]:
        if name not in by_street:
            continue
        xy = np.array([to(lon, lat) for lon, lat in by_street[name]])
        d = np.hypot(xy[:, 0] - target.x, xy[:, 1] - target.y)
        for want in sl["street_distances_ft"]:
            i = int(np.argmin(abs(d - want)))
            if abs(d[i] - want) <= sl["street_tolerance_ft"]:
                pts.append({"key": f"{name} ~{want:.0f} ft", "group": "street corridor (centreline)",
                            "x": float(xy[i, 0]), "y": float(xy[i, 1]), "source": f"OSM node on '{name}'"})
    groups = dict((p[0], p[1]) for p in sl["parks"])
    polys = {}
    for el in osm["elements"]:
        name = el.get("tags", {}).get("name")
        if name not in groups:
            continue
        rings = []
        if el["type"] == "way":
            rings = [el["geometry"]]
        else:
            rings = [m["geometry"] for m in el.get("members", []) if m.get("role") == "outer" and "geometry" in m]
        geoms = [Polygon([to(g["lon"], g["lat"]) for g in r]) for r in rings if len(r) >= 4]
        if geoms:
            polys.setdefault(name, []).extend(g.buffer(0) for g in geoms)
    for name, gs in polys.items():
        p = unary_union(gs).representative_point()
        pts.append({"key": name, "group": groups[name], "x": p.x, "y": p.y,
                    "source": "OSM park polygon, representative point", "_poly": unary_union(gs)})
    for key, c in s0.items():
        pts.append({"key": c["label"], "group": "desk candidate (Slice 0)", "x": c["x_ft"], "y": c["y_ft"],
                    "source": "docs/data-sources.md"})
    return pts


def obstruction_runs(sl, surf_line, ground_line, indicator, distance):
    """Contiguous stretches where the (nearest-cell) surface rises above the line."""
    above = surf_line > sl.line
    dist = (1 - sl.t) * distance
    runs, i, n = [], 0, len(above)
    while i < n:
        if above[i]:
            j = i
            while j + 1 < n and above[j + 1]:
                j += 1
            seg = slice(i, j + 1)
            ind = indicator[seg]
            runs.append({"from_observer_ft": float(dist[j]), "to_observer_ft": float(dist[i]),
                         "length_ft": float(dist[i] - dist[j]),
                         "max_above_line_ft": float((surf_line[seg] - sl.line[seg]).max()),
                         "max_above_ground_ft": float((surf_line[seg] - ground_line[seg]).max()),
                         "multi_return_share": float(np.nanmean(ind)) if np.isfinite(ind).any() else None})
            i = j + 1
        else:
            i += 1
    return sorted(runs, key=lambda r: r["from_observer_ft"])


def sightlines(points, res, terr_cls, surf_cls, dem, multi_share, transform, target, eye, cc, out):
    sg, gg = tl.Grid(res.surf_hi, transform), tl.Grid(dem, transform)
    ig = tl.Grid(multi_share, transform)
    results, profiles = [], {}
    for p in points:
        p = dict(p)
        poly = p.pop("_poly", None)
        r_, c_ = slice1.cell_of(transform, p["x"], p["y"])
        if not (0 <= r_ < dem.shape[0] and 0 <= c_ < dem.shape[1]):
            continue
        if poly is not None and res.surf_hi[r_, c_] - dem[r_, c_] > eye:
            # The polygon's representative point is inside an object (a roof, the dome, a canopy).
            # Move to the nearest cell in the same polygon where eye level is clear, and say so.
            k = 200  # search radius, cells (300 ft)
            r0, c0 = max(r_ - k, 0), max(c_ - k, 0)
            sub = (res.surf_hi[r0:r_ + k + 1, c0:c_ + k + 1] - dem[r0:r_ + k + 1, c0:c_ + k + 1]) <= eye
            ri, ci = np.nonzero(sub)
            order = np.argsort(np.hypot(ri + r0 - r_, ci + c0 - c_))
            moved = None
            for i in order[:20000]:
                x, y = rasterio.transform.xy(transform, int(ri[i] + r0), int(ci[i] + c0))
                if poly.contains(Point(x, y)):
                    moved = (x, y)
                    break
            if moved:
                p["moved_from_representative_point_ft"] = float(np.hypot(moved[0] - p["x"], moved[1] - p["y"]))
                p["source"] += "; moved to the nearest cell in the polygon where eye level is not inside the surface"
                p["x"], p["y"] = moved
                r_, c_ = slice1.cell_of(transform, p["x"], p["y"])
        sl = tl.sight_line(sg, (target.x, target.y), target.z, (p["x"], p["y"]), eye, cc=cc,
                           step=0.375, ground=gg, method="nearest")
        xs = target.x + sl.t * (p["x"] - target.x)
        ys = target.y + sl.t * (p["y"] - target.y)
        drop = tl.curvature_drop(sl.t * sl.distance, cc)
        surf_line = sl.terrain
        ground_line = gg.sample(xs, ys, "nearest") - drop
        ind = ig.sample(xs, ys, "nearest")
        runs = obstruction_runs(sl, surf_line, ground_line, ind, sl.distance)
        local = res.surf_hi[max(r_ - 20, 0):r_ + 21, max(c_ - 20, 0):c_ + 21] - dem[max(r_ - 20, 0):r_ + 21, max(c_ - 20, 0):c_ + 21]
        flags = []
        if runs:
            first = runs[0]
            if first["from_observer_ft"] < 30 and first["max_above_ground_ft"] < 10:
                flags.append("first obstruction is low (<10 ft) and within 30 ft: possibly a vehicle, fence, hedge or sign")
            if any(r["length_ft"] <= 3.0 for r in runs) and all(r["length_ft"] <= 3.0 for r in runs):
                flags.append("every obstruction is at most 2 cells long on the line: possibly a wire, pole, branch or edge")
            if any((r["multi_return_share"] or 0) >= 0.5 for r in runs):
                flags.append("an obstruction is mostly multiple-return points: vegetation-like, porous and seasonal")
            if all((r["multi_return_share"] or 0) < 0.2 for r in runs):
                flags.append("obstructions are mostly single-return points: solid-like (for example roofs)")
        rec = {**p, "distance_ft": sl.distance, "row": r_, "col": c_,
               "terrain_only": vs.CLASS_NAMES.get(int(terr_cls[r_, c_])),
               "surveyed_surface": vs.SURFACE_CLASS_NAMES.get(int(surf_cls[r_, c_])),
               "checker_nearest": sl.status, "checker_need_above_ground_ft": sl.min_visible_height,
               "surface_minus_ground_at_point_ft": float(res.surf_hi[r_, c_] - dem[r_, c_]),
               "share_of_cells_within_30ft_raised_over_6ft": float((local > 6).mean()),
               "obstructions": runs[:12], "obstruction_count": len(runs), "flags": flags}
        results.append(rec)
        k = 4 if sl.distance > 3000 else 1
        profiles[p["key"]] = {"dist_from_target": (sl.t * sl.distance)[::k].tolist(),
                              "surface": surf_line[::k].tolist(), "ground": ground_line[::k].tolist(),
                              "line": sl.line[::k].tolist(), "distance_ft": sl.distance}
    json.dump(profiles, open(out / "sightline_profiles.json", "w"))
    PRODUCED.append(out / "sightline_profiles.json")
    return results


# --- main -------------------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", type=Path, default=Path("config/slice2.toml"))
    ap.add_argument("--slice1-config", type=Path, default=Path("config/slice1.toml"))
    ap.add_argument("--source-config", type=Path, default=Path("config/slice0.toml"))
    ap.add_argument("--cache", type=Path, default=Path("data/raw"))
    ap.add_argument("--slice1", type=Path, default=Path("data/derived/slice1"))
    ap.add_argument("--out", type=Path, default=Path("data/derived/slice2"))
    args = ap.parse_args(argv)
    cfg = tomllib.loads(args.config.read_text())
    c1 = tomllib.loads(args.slice1_config.read_text())
    src_cfg = tomllib.loads(args.source_config.read_text())
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    timings, t0 = {}, time.perf_counter()

    # Same grid, target and endpoints as Slice 1.
    # The recorded Slice 1 run is the source of truth; the current Slice 1 config must agree with it
    # on every setting that determines the reused DEM, terrain classes and water mask (src/handoff.py).
    try:
        run = handoff.load_terrain_run(args.slice1, c1)
    except handoff.HandoffError as e:
        raise SystemExit(f"Slice 1 handoff refused: {e}")
    if run.unlisted:
        print(f"note: files in {args.slice1} not written by the recorded Slice 1 run (ignored): {run.unlisted}")
    dem, transform, crs, terr, water = run.dem, run.transform, run.crs, run.terrain_classes, run.water
    c1 = run.config
    t = c1["target"]
    target = vs.Target(*run.target)
    eye, cc = run.eye_height_ft, run.curvature
    timings["load_slice1_s"] = time.perf_counter() - t0

    t1 = time.perf_counter()
    names = slice1.tiles_for(c1["area"])
    laz, mshr, missing = fetch_point_tiles(src_cfg, names, args.cache)
    timings["fetch_s"] = time.perf_counter() - t1
    print(f"{len(laz)} LAZ tiles ({sum(Path(r['path']).stat().st_size for r in laz) / 1e6:.0f} MB); no LAZ: {missing}")

    t1 = time.perf_counter()
    zmax, count, raised, raised_multi, per_class, tiles = grid_points(laz, dem, transform, cfg["surface"]["raised_ft"])
    timings["grid_points_s"] = time.perf_counter() - t1
    with np.errstate(invalid="ignore", divide="ignore"):
        multi_share = np.where(raised > 0, raised_multi / np.maximum(raised, 1), np.nan).astype(np.float32)
    gap = np.isnan(zmax)
    ndsm = np.where(gap, np.nan, zmax - dem)
    coverage = {
        "cells": int(dem.size), "cells_with_kept_return": int((~gap).sum()),
        "gap_cells_land": int((gap & ~water).sum()), "gap_cells_water": int((gap & water).sum()),
        "gap_fraction_land": float((gap & ~water).sum() / (~water).sum()),
        "kept_returns_per_land_cell_mean": float(count[~water].mean()),
        "kept_returns_per_m2_land": float(count[~water].mean() / (1.5 * tl.US_FT_M) ** 2),
        "land_cells_raised_over_6ft": float((ndsm[~water] > 6).mean()),
        "land_cells_raised_over_6ft_mostly_multi_return": float(
            ((ndsm > 6) & (multi_share >= 0.5) & ~water).sum() / max(((ndsm > 6) & ~water).sum(), 1)),
        "surface_below_dem_by_over_0.5ft_cells": int((ndsm < -0.5).sum()),
        "per_class": per_class, "tiles_without_laz": missing}
    write_raster(out / "surface_highest_return_1.5ft.tif", zmax, transform, crs,
                 {"SURFACE": "highest kept return per cell; NaN = no kept return",
                  "KEPT": "not withheld; not class 7 or 18", "SOURCE": "USGS 3DEP Dane County 2024 LAZ (leaf-off)",
                  "VERTICAL": "NAVD88 (GEOID18) US survey feet"}, "highest kept return (US ft)", nodata=np.nan)
    write_raster(out / "surface_return_counts_1.5ft.tif", np.stack([count, raised, raised_multi]), transform, crs,
                 {"BANDS": "1 kept returns; 2 kept returns > raised_ft above DEM; 3 of those from multi-return pulses",
                  "RAISED_FT": str(cfg["surface"]["raised_ft"])}, "kept returns")
    del count, raised, raised_multi, ndsm
    print(f"gridded in {timings['grid_points_s']:.0f} s; land gap fraction {coverage['gap_fraction_land']:.3%}", flush=True)

    t1 = time.perf_counter()
    vendor = mshr_check(mshr, zmax, transform)
    timings["vendor_check_s"] = time.perf_counter() - t1

    tags = {"MODEL": f"{cfg['surface']['label']}: highest kept LiDAR return per cell (leaf-off April 2024), "
                     "all objects opaque; person on bare-earth DEM",
            "TARGET": f"{t['label']}: x={t['x']} y={t['y']} z={t['z']} ft NAVD88 (GEOID18)",
            "EYE_HEIGHT_FT": str(eye), "CURVATURE_REFRACTION": str(cc),
            "UNITS": "US survey feet (EPSG:7599 horizontal; NAVD88 GEOID18 vertical)"}
    cmap5 = {0: (0, 0, 0, 0), vs.VISIBLE: (230, 159, 0, 255), vs.BLOCKED: (86, 86, 120, 255),
             vs.UNKNOWN: (200, 200, 200, 255), vs.OUT_OF_RANGE: (255, 255, 255, 0), vs.INSIDE: (120, 160, 120, 255)}
    class_tags = {f"CLASS_{k}": v for k, v in vs.SURFACE_CLASS_NAMES.items()}

    # ---- baseline surface model
    t1 = time.perf_counter()
    cap_r = cfg["target_object"]["radius_ft"]
    hi, lo, prep = build_surfaces(zmax, dem, water, transform, target, cfg, cap_r, False)
    res, files = run_model("base", hi, lo, dem, transform, crs, target, cc, out)
    if abs(res.observer_cell_z + res.oz - target.z) > 1e-3:
        raise AssertionError("target height changed")
    cls = vs.classify_surface(res, eye)
    timings["baseline_model_s"] = time.perf_counter() - t1
    files[0].rename(out / "surface_obstruction_high_1.5ft.tif")
    files[1].rename(out / "surface_obstruction_low_1.5ft.tif")
    PRODUCED.extend([out / "surface_obstruction_high_1.5ft.tif", out / "surface_obstruction_low_1.5ft.tif"])
    write_raster(out / "surface_classes_1.5ft.tif", cls, transform, crs, {**tags, **class_tags},
                 "surveyed-surface visibility class", cmap=cmap5)
    write_raster(out / "surface_min_eye_height_1.5ft.tif", vs.surface_need_above_ground(res), transform, crs, tags,
                 "eye height above bare ground (US ft) at which the line clears the surface", nodata=np.nan)
    diff = difference(terr, cls)
    write_raster(out / "difference_terrain_vs_surface_1.5ft.tif", diff, transform, crs,
                 {**tags, **{f"CLASS_{k}": v for k, v in DIFF.items()}}, "model difference")
    report = {"surface_preparation": prep, "observer_cell_z_ft": res.observer_cell_z, "oz_ft": res.oz,
              "gdal_seconds": res.seconds, "summary": summarize5(cls, water),
              "difference": {DIFF[k]: int((diff == k).sum()) for k in DIFF},
              "difference_land": {DIFF[k]: int(((diff == k) & ~water).sum()) for k in DIFF}}
    if report["difference"][DIFF[5]]:
        print(f"WARNING: {report['difference'][DIFF[5]]} cells are blocked by terrain but visible over the surface")
    print(f"surface model: {report['summary']['visible_fraction_land']:.1%} of land visible; "
          f"{report['summary']['inside_fraction_land']:.1%} inside surface; {res.seconds:.0f} s", flush=True)

    # ---- validation
    t1 = time.perf_counter()
    val, samples = validate(res, cls, dem, transform, target, eye, cc, cfg, water)
    json.dump(samples, open(out / "validation_samples.json", "w"), indent=1)
    PRODUCED.append(out / "validation_samples.json")
    timings["validation_s"] = time.perf_counter() - t1

    # ---- representative sightlines
    t1 = time.perf_counter()
    osm, osm_prov = overpass(cfg, args.cache)
    s0 = json.loads(Path("docs/inspection/slice0-report.json").read_text())["candidates"]
    pts = sample_points(osm, cfg, target, s0)
    lines = sightlines(pts, res, terr, cls, dem, multi_share, transform, target, eye, cc, out)
    timings["sightlines_s"] = time.perf_counter() - t1

    # ---- sensitivity (scenarios). Eye height needs no rerun.
    sens = {"eye_height": {}, "cap_radius": {}, "thin_features_removed": None}
    for h in cfg["sensitivity"]["eye_heights_ft"]:
        c = vs.classify_surface(res, h)
        sens["eye_height"][str(h)] = {"summary": summarize5(c, water), "vs_baseline": compare5(cls, c, water)}
    del res
    t1 = time.perf_counter()
    for r in cfg["sensitivity"]["cap_radius_ft"]:
        h2, l2, p2 = build_surfaces(zmax, dem, water, transform, target, cfg, r, False)
        rr, ff = run_model(f"cap{r:g}", h2, l2, dem, transform, crs, target, cc, out)
        c = vs.classify_surface(rr, eye)
        sens["cap_radius"][f"{r:g}ft"] = {"cap": p2["cap"], "oz_ft": rr.oz, "summary": summarize5(c, water),
                                          "vs_baseline": compare5(cls, c, water)}
        if r == 0:
            write_raster(out / "surface_classes_nocap_1.5ft.tif", c, transform, crs,
                         {**tags, **class_tags, "SCENARIO": "no cap: statue returns are obstacles"}, "class", cmap=cmap5)
        for f in ff:
            f.unlink()
        del h2, l2, rr, c
    for g in cfg["sensitivity"].get("gap_grow_cells", []):
        h2, l2, p2 = sf.prepare(zmax, dem, water, transform, (target.x, target.y), target.z, grow=g,
                                cap_radius=cap_r, cap_ring=cfg["target_object"]["cap_ring_ft"])
        rr, ff = run_model(f"gap{g}", h2, l2, dem, transform, crs, target, cc, out)
        c = vs.classify_surface(rr, eye)
        sens.setdefault("gap_fill_reach", {})[f"{g}cells"] = {
            "land_gap_unbounded": p2["land_gap_unbounded"], "summary": summarize5(c, water),
            "vs_baseline": compare5(cls, c, water)}
        for f in ff:
            f.unlink()
        del h2, l2, rr, c
    if cfg["sensitivity"]["open_thin"]:
        h2, l2, p2 = build_surfaces(zmax, dem, water, transform, target, cfg, cap_r, True)
        rr, ff = run_model("open", h2, l2, dem, transform, crs, target, cc, out)
        c = vs.classify_surface(rr, eye)
        sens["thin_features_removed"] = {"summary": summarize5(c, water), "vs_baseline": compare5(cls, c, water),
                                         "surface_cells_lowered": int((h2 < hi - 0.01).sum())}
        write_raster(out / "surface_classes_thin_removed_1.5ft.tif", c, transform, crs,
                     {**tags, **class_tags, "SCENARIO": "features narrower than 3 cells removed"}, "class", cmap=cmap5)
        for f in ff:
            f.unlink()
        del h2, l2, rr, c
    timings["sensitivity_s"] = time.perf_counter() - t1
    timings["total_s"] = time.perf_counter() - t0

    outputs = handoff.record_outputs(PRODUCED)
    manifest = {
        "product": f"{cfg['surface']['label']} line of sight to the Capitol working target, compared with terrain only (Slice 2 experiment)",
        "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "config": cfg, "slice1_config": c1,
        "definitions": {
            "visible": "straight line from eye (bare ground + eye height) to the target clears the curvature-corrected surface",
            "blocked": "the surface rises above that line somewhere between",
            "inside": "the surface at the person's own cell is above eye level (roof, canopy, vehicle, other object): no ground-level line is computed",
            "unknown": "the answer differs between two gap scenarios for cells with no kept LiDAR return: 'gaps empty' (bare ground) and 'gaps filled' (highest kept return within 2 cells; unbounded beyond). These are assumptions, not bounds",
            "out_of_range": "outside the analysis area",
            "surface": "everything the April 2024 leaf-off survey recorded (buildings, trees, wires, vehicles), each cell a solid column to its highest kept return",
            "not_included": "leaf-on foliage, porosity of trees, changes since April 2024, temporary objects at other times, overhangs (filled solid), weather, visual detection or recognition"},
        "class_codes": {str(k): v for k, v in vs.SURFACE_CLASS_NAMES.items()},
        "difference_codes": {str(k): v for k, v in DIFF.items()},
        "software": {"gdal": gdal_tool.version(), "python": sys.version.split()[0], "rasterio": rasterio.__version__,
                     "numpy": np.__version__, "laspy": laspy.__version__},
        "inputs": {"slice1_run": run.provenance(),
                   "laz_tiles": tiles, "vendor_mshr_tiles": [{"url": r["url"], "sha256": r["sha256"]} for r in mshr],
                   "osm": osm_prov},
        "coverage": coverage, "vendor_mshr_comparison": vendor,
        "outputs": outputs, "timings": timings, "memory": rss_mb(),
        "results": {"baseline": report, "validation": val, "sensitivity": sens, "sightlines": lines},
    }
    handoff.write_manifest(out, manifest)
    stale = handoff.unlisted_files(out, manifest)
    if stale:
        print(f"note: files in {out} not written by this run (not in the manifest): {stale}")
    print(f"validation agreement nearest {val['nearest']['class_agreement']:.3f}, bilinear {val['bilinear']['class_agreement']:.3f}; "
          f"total {timings['total_s']:.0f} s; memory {rss_mb()}")


if __name__ == "__main__":
    main()
