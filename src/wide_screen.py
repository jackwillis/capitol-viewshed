"""Wide-area search beyond the analysis area (#13): tiles, a coarse statue-tip screen, then 6 ft patches.

Research only (#8). A multi-scale search for places, miles from the Capitol, where the modelled line to
the statue tip is clear. It uses the US 151 strip's models unchanged (`corridor_run.Context`,
`corridor_strip.classify`): terrain, and the surveyed surface in both gap scenarios, unknown where they
differ. Outside the analysis area the surface is the vendor's 3 ft maximum-surface-height raster (MSHR);
inside it, along the end of each line, the 1.5 ft Slice 2 surface. Every line is mixed in that way, as
the strip's are (docs/corridor-pilot.md, "1.5 ft vs vendor 3 ft on identical strip points": the 3 ft
surface hides more than the 1.5 ft one and almost never shows more).

Stages:

- `plan --radius-ft R`: every delivery tile in the square of half-side R around the dome axis.
- `fetch`: DEM and MSHR tiles (corridor_pilot.fetch_all; MD5 ETag checked), shared with the strip's
  tile store; a tile already fetched for the strip is reused.
- `screen --spacing-blocks K --radius-ft R`: observers on the fixed 6 ft lattice (block-corner cells,
  phase (0, 0)), every K blocks, outside the analysis area and within the square. Lines are run in
  bearing sectors, each with only the tiles its lines cross loaded (so memory stays bounded).
- `patch --name N --bounds x0 y0 x1 y1`: every 6 ft lattice point in a rectangle (the middle scale).

A line that crosses a missing tile or DEM nodata is "unknown (missing data)" / "no elevation data",
never hidden. Outputs: data/derived/wide_area/ (gitignored).
"""
from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corridor_pilot as CP     # noqa: E402
import corridor_run as CR       # noqa: E402
import corridor_strip as CS     # noqa: E402

ROOT = CP.ROOT
WIDE = ROOT / "data/derived/wide_area"
X0, Y0, CELL, BLOCK, NA = 814500.0, 486000.0, 1.5, 4, 7500


def use_wide():
    """Point the pilot's plan / fetch records at the wide-area ones (tiles stay in the shared store)."""
    CP.OUT = WIDE
    CR.OUT = WIDE


def plan(radius):
    _, _, ax = CP.capitol()
    WIDE.mkdir(parents=True, exist_ok=True)
    names = set()
    x = ax[0] - radius
    while x < ax[0] + radius + CP.TILE:
        y = ax[1] - radius
        while y < ax[1] + radius + CP.TILE:
            n, (tx, ty) = CP.tile_of(min(x, ax[0] + radius), min(y, ax[1] + radius))
            names.add(n)
            y += CP.TILE
        x += CP.TILE
    old = json.loads((WIDE / "plan.json").read_text())["tiles"] if (WIDE / "plan.json").exists() else []
    tiles = sorted(set(old) | names)
    (WIDE / "plan.json").write_text(json.dumps({"radius_ft": radius, "axis": list(ax), "tiles": tiles,
                                                "bridge_tiles": []}, indent=1))
    # Seed the fetch records with the strip's, for tiles already in the shared store.
    fp = WIDE / "fetch.json"
    recs = json.loads(fp.read_text()) if fp.exists() else {}
    strip = json.loads((ROOT / "data/derived/corridor_us151/fetch.json").read_text())
    for k, v in strip.items():
        if k.split("/")[0] in ("dem", "mshr") and k.split("/")[1] in tiles and k not in recs:
            recs[k] = v
    fp.write_text(json.dumps(recs, indent=1))
    print(f"plan: {len(tiles)} tiles within {radius:.0f} ft; {sum(1 for k in recs if k.startswith('dem/'))} DEM already fetched")


def fetch(max_new_gb=7.0, keep_free_gb=8.0):
    """corridor_pilot.fetch_all for the wide plan, except that a DEM zip is deleted once its GeoTIFF is
    extracted (its SHA-256 and URL stay recorded) and the fetch stops before the disk runs low."""
    import shutil
    import zipfile
    import inspect_sources as insp
    use_wide()
    p = json.loads((WIDE / "plan.json").read_text())
    fp = WIDE / "fetch.json"
    recs = json.loads(fp.read_text()) if fp.exists() else {}
    got = 0
    for kind in ("dem", "mshr"):
        for i, name in enumerate(p["tiles"]):
            key = f"{kind}/{name}"
            r = recs.get(key, {})
            if r.get("status") == "ok" and ((ROOT / r["tif"]).exists() if kind == "dem" else (ROOT / r["path"]).exists()):
                continue
            if r.get("status", "").startswith("missing"):
                continue
            free = shutil.disk_usage(ROOT).free / 1e9
            if free < keep_free_gb or got / 1e9 > max_new_gb:
                fp.write_text(json.dumps(recs, indent=1))
                raise SystemExit(f"stopped: {free:.1f} GB free, {got / 1e9:.1f} GB fetched")
            dest = CP.RAW / kind / Path(CP.PATHS[kind].format(name=name)).name
            dest.parent.mkdir(parents=True, exist_ok=True)
            url = f"{CP.BASE}/{CP.PATHS[kind].format(name=name)}"
            try:
                r = insp.fetch(url, dest)
                r["sha256"] = CP.sha256_file(dest)
                r["status"] = "ok"
                got += dest.stat().st_size
                if kind == "dem":
                    with zipfile.ZipFile(dest) as z:
                        tif = [n for n in z.namelist() if n.lower().endswith(".tif")]
                        z.extract(tif[0], CP.RAW / "dem" / name)
                        r["tif"] = str((CP.RAW / "dem" / name / tif[0]).relative_to(ROOT))
                    dest.unlink()
                    r["zip_deleted_after_extraction"] = True
                r["path"] = str(dest.relative_to(ROOT))
            except Exception as exc:                     # noqa: BLE001  (a missing object is recorded)
                r = {"url": url, "status": f"missing: {exc}", "path": None}
            recs[key] = r
            if i % 20 == 0:
                print(f"  {kind} {i + 1}/{len(p['tiles'])}", flush=True)
                fp.write_text(json.dumps(recs, indent=1))
    fp.write_text(json.dumps(recs, indent=1))
    bad = {k: v["status"] for k, v in recs.items() if v["status"] != "ok"}
    print(f"fetched {sum(v['status'] == 'ok' for v in recs.values())} objects; not available: {bad}")


def lattice_points(radius, k, ax, bounds=None):
    """Block-corner cells every k blocks: outside the analysis area within the square, or in `bounds`."""
    if bounds is None:
        x0, y0, x1, y1 = ax[0] - radius, ax[1] - radius, ax[0] + radius, ax[1] + radius
    else:
        x0, y0, x1, y1 = bounds
    bc = np.arange(math.ceil((x0 - X0) / 6 / k) * k, math.floor((x1 - X0) / 6) + 1, k)
    br = np.arange(math.ceil((Y0 - y1) / 6 / k) * k, math.floor((Y0 - y0) / 6) + 1, k)
    BR, BC = np.meshgrid(br, bc, indexing="ij")
    R, C = BR.ravel() * BLOCK, BC.ravel() * BLOCK
    keep = ~((R >= 0) & (R < NA) & (C >= 0) & (C < NA))
    R, C = R[keep], C[keep]
    x, y = X0 + (C + 0.5) * CELL, Y0 - (R + 0.5) * CELL
    return R, C, x, y


def run_points(x, y, workers, max_tiles=24, log=print):
    """Statue-tip answers for points, in bearing sectors with bounded tile sets."""
    use_wide()
    _, _, ax = CP.capitol()
    bearing = np.degrees(np.arctan2(x - ax[0], y - ax[1])) % 360
    order = np.argsort(bearing, kind="stable")
    out = np.zeros((x.size, 6))
    out[:] = np.nan
    i, nsec, t0 = 0, 0, time.perf_counter()
    while i < order.size:
        # Grow a sector until its lines need more than max_tiles tiles.
        ctx = CR.Context(False)
        step = max(64, order.size // 400)
        j = min(order.size, i + step)
        names = set(CS.line_tiles(ctx, x[order[i:j]], y[order[i:j]]))
        while j < order.size:
            j2 = min(order.size, j + step)
            n2 = names | set(CS.line_tiles(ctx, x[order[j:j2]], y[order[j:j2]]))
            if len(n2) > max_tiles:
                break
            names, j = n2, j2
        CS.preload(ctx, sorted(names))
        CS.CTX = ctx
        sel = order[i:j]
        pts = list(zip(x[sel], y[sel]))
        chunks = [pts[a:a + 64] for a in range(0, len(pts), 64)]
        with mp.get_context("fork").Pool(workers) as pool:
            res = [r for part in pool.map(CS._work, chunks) for r in part]
        out[sel] = np.array(res, float)
        nsec += 1
        log(f"  sector {nsec}: points {i}-{j} of {order.size}, {len(names)} tiles, {time.perf_counter() - t0:.0f} s", flush=True)
        CS.CTX = None
        del ctx
        i = j
    return out


def water_flags(x, y):
    """Hydro-flattened water at each point (slice1.lake_mask on its 1.5 ft DEM tile; large flat areas)."""
    import slice1
    use_wide()
    src = CR.Sources(json.loads((WIDE / "plan.json").read_text()), json.loads((WIDE / "fetch.json").read_text()))
    out = np.zeros(x.size, bool)
    names = np.array([CP.tile_of(a, b)[0] for a, b in zip(x, y)])
    for n in np.unique(names):
        dem = src.dem(n)
        sel = np.flatnonzero(names == n)
        if dem is None:
            continue
        m = slice1.lake_mask(np.where(np.isfinite(dem), dem, -9999.0), CP.SETTINGS["lake_min_cells"])[0]
        m &= np.isfinite(dem)
        tx, ty = CP.tile_origin(n)
        r = np.clip(((ty + CP.TILE - y[sel]) // CELL).astype(int), 0, m.shape[0] - 1)
        c = np.clip(((x[sel] - tx) // CELL).astype(int), 0, m.shape[1] - 1)
        out[sel] = m[r, c]
        src._dem.pop(n, None)
    return out


def find(name, k, top=12, max_side_ft=1800.0):
    """Clusters of clear land points in a screen, ranked by size; each with a 6 ft patch plan."""
    d = np.load(WIDE / f"{name}.npz")
    x, y, s, dist = d["x"], d["y"], d["surface"], d["dist"]
    water = water_flags(x, y)
    clear = s == 1
    groups = CS.open_components(d["R"] // 4 // k, d["C"] // 4 // k, x, y, clear & ~water, connectivity=8)
    out = []
    for g in groups:
        m = g["members"]
        X, Y = x[m], y[m]
        pad = 1.5 * 6 * k
        x0, x1, y0, y1 = X.min() - pad, X.max() + pad, Y.min() - pad, Y.max() + pad
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        hw, hh = min((x1 - x0) / 2, max_side_ft / 2), min((y1 - y0) / 2, max_side_ft / 2)
        out.append({"cells": g["cells"], "centre_xy": g["centre_xy"], "dist_ft": float(dist[m].mean()),
                    "dist_range_ft": [float(dist[m].min()), float(dist[m].max())],
                    "length_ft": g["length_ft"] + 6 * (k - 1), "bearing_deg": g["bearing_deg"],
                    "patch_bounds": [float(cx - hw), float(cy - hh), float(cx + hw), float(cy + hh)]})
    out.sort(key=lambda g: -g["cells"])
    feats = place_names()
    for g in out[:top]:
        g["place"] = describe(feats, *g["centre_xy"])
    rec = {"screen": name, "spacing_ft": 6 * k, "points": int(x.size), "water_points": int(water.sum()),
           "clear_on_water": int((clear & water).sum()), "clear_on_land": int((clear & ~water).sum()),
           "land_groups": len(out), "largest": out[:top]}
    np.save(WIDE / f"{name}_water.npy", water)
    (WIDE / f"find_{name}.json").write_text(json.dumps(rec, indent=1))
    print(json.dumps({k_: v for k_, v in rec.items() if k_ != "largest"}))
    for g in out[:top]:
        print(f"  {g['cells']:5d} cells, {g['dist_ft']:7.0f} ft, centre {g['centre_xy'][0]:.0f} {g['centre_xy'][1]:.0f}, "
              f"length {g['length_ft']:.0f} ft, bearing {g['bearing_deg']:.0f}; {g.get('place')}")
    return rec


def place_names():
    """Named OSM features (wide_names.json, Overpass) projected to EPSG:7599, for describing clusters."""
    import shapely
    from pyproj import Transformer
    d = json.loads((CP.RAW / "osm/wide_names.json").read_text())
    tf = Transformer.from_crs("EPSG:4326", "EPSG:7599", always_xy=True)
    feats = []
    for e in d["elements"]:
        tags = e.get("tags", {})
        name = tags.get("name")
        if not name:
            continue
        kind = ("park" if tags.get("leisure") or tags.get("landuse") else "road" if tags.get("highway") else
                "water" if tags.get("natural") == "water" else "peak" if tags.get("natural") == "peak" else
                "institution" if tags.get("amenity") else "other")
        if e["type"] == "node":
            g = shapely.Point(*tf.transform(e["lon"], e["lat"]))
        elif e["type"] == "way" and e.get("geometry"):
            xy = [tf.transform(q["lon"], q["lat"]) for q in e["geometry"]]
            closed = len(xy) > 3 and xy[0] == xy[-1] and kind != "road"
            g = shapely.Polygon(xy) if closed else shapely.LineString(xy) if len(xy) > 1 else None
        elif e["type"] == "relation":
            parts = [shapely.LineString([tf.transform(q["lon"], q["lat"]) for q in m["geometry"]])
                     for m in e.get("members", []) if m.get("geometry") and len(m["geometry"]) > 1]
            g = shapely.MultiLineString(parts) if parts else None
            if g is not None and kind in ("park", "water"):
                polys = shapely.get_parts(shapely.polygonize(shapely.get_parts(g)))
                g = shapely.union_all(polys) if len(polys) else g
        else:
            g = None
        if g is not None and g.is_valid:
            feats.append((kind, name, g))
    return feats


def describe(feats, x, y, near_ft=250.0):
    import shapely
    p = shapely.Point(x, y)
    inside = sorted({n for k, n, g in feats if k in ("park", "water", "institution") and g.geom_type.endswith("Polygon") and g.contains(p)})
    roads = sorted(((g.distance(p), n) for k, n, g in feats if k == "road" and g.distance(p) < near_ft))
    seen, near = set(), []
    for dd, n in roads:
        if n not in seen:
            seen.add(n)
            near.append(f"{n} ({dd:.0f} ft)")
    parks = sorted(((g.distance(p), n) for k, n, g in feats if k == "park" and n not in inside and g.distance(p) < near_ft))
    return {"inside": inside, "roads_near": near[:3], "parks_near": [f"{n} ({dd:.0f} ft)" for dd, n in parks[:2]]}


def save(name, R, C, x, y, out, extra):
    _, _, ax = CP.capitol()
    dist = np.hypot(x - ax[0], y - ax[1])
    np.savez_compressed(WIDE / f"{name}.npz", R=R, C=C, x=x, y=y, dist=dist,
                        terrain=out[:, 0].astype(np.uint8), surface=out[:, 1].astype(np.uint8),
                        terrain_need=out[:, 2], surface_need=out[:, 3], first_blocker=out[:, 4], seconds=out[:, 5])
    u, c = np.unique(out[:, 1].astype(int), return_counts=True)
    rec = {"name": name, "points": int(x.size), "surface_states": {int(a): int(b) for a, b in zip(u, c)},
           "terrain_visible": int((out[:, 0] == 1).sum()), **extra}
    (WIDE / f"{name}.json").write_text(json.dumps(rec, indent=1))
    print(json.dumps(rec))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("stage", choices=["plan", "fetch", "screen", "patch", "find"])
    ap.add_argument("--radius-ft", type=float, default=10560.0)
    ap.add_argument("--spacing-blocks", type=int, default=10)
    ap.add_argument("--inner-radius-ft", type=float, default=0.0, help="skip points within this square (already screened)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-tiles", type=int, default=24,
                    help="tiles loaded per bearing sector (memory; the answers do not depend on it)")
    ap.add_argument("--name")
    ap.add_argument("--bounds", type=float, nargs=4)
    a = ap.parse_args()
    if a.stage == "plan":
        plan(a.radius_ft)
    elif a.stage == "fetch":
        fetch()
    elif a.stage == "find":
        find(a.name, a.spacing_blocks)
    else:
        _, _, ax = CP.capitol()
        t0 = time.perf_counter()
        if a.stage == "screen":
            R, C, x, y = lattice_points(a.radius_ft, a.spacing_blocks, ax)
            if a.inner_radius_ft:
                keep = (np.abs(x - ax[0]) > a.inner_radius_ft) | (np.abs(y - ax[1]) > a.inner_radius_ft)
                R, C, x, y = R[keep], C[keep], x[keep], y[keep]
            name = a.name or f"screen_r{int(a.radius_ft)}_k{a.spacing_blocks}" + (f"_ring{int(a.inner_radius_ft)}" if a.inner_radius_ft else "")
            extra = {"radius_ft": a.radius_ft, "inner_radius_ft": a.inner_radius_ft, "spacing_ft": 6 * a.spacing_blocks}
        else:
            R, C, x, y = lattice_points(None, 1, ax, bounds=a.bounds)
            name = f"patch_{a.name}"
            extra = {"bounds": a.bounds, "spacing_ft": 6}
        out = run_points(x, y, a.workers, max_tiles=a.max_tiles)
        extra.update(seconds_total=time.perf_counter() - t0, workers=a.workers, max_tiles=a.max_tiles)
        save(name, R, C, x, y, out, extra)


if __name__ == "__main__":
    main()
