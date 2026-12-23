"""US 151 / Sun Prairie corridor pilot (#13): terrain and surveyed-surface lines to the Capitol.

Desk research. A narrow, rule-based set of observers along and beside US 151 north-east of
the Capitol, each tested with the unchanged exact line kernel (`solid_column.exact_line`)
against two targets: the statue tip (the map's baseline target) and the upper dome (the
point 0.75 ft outside the dome at 1140 ft on the observer's own bearing, as the landmark
experiment's facing sample). No place has been visited, and none is described as safe or
accessible.

Stages:
  plan   stations from the OSM US 151 ways, offsets, bridge-deck observers; tiles every line crosses
  fetch  DEM and vendor maximum-surface-height (MSHR) tiles for every line, LAZ for bridge tiles;
         each verified against its S3 MD5 ETag, SHA-256 recorded
  run    elevation coverage per line, terrain lines for every observer, surface lines where
         available for terrain-open observers and their blocked neighbours

Surfaces. Terrain: the 1.5 ft bare-earth DEM tiles (lakes hydro-flattened, bridges removed).
Surveyed surface: inside the verified study area, the Slice 2 1.5 ft surfaces (gaps filled /
gaps empty) exactly as the baseline layer uses them; outside it, the vendor's 3 ft maximum-
surface-height raster, which matches the Slice 2 gridding taken as a 3 ft maximum in 100% of
cells with the vendor's edge rule (docs/slice2-validation-display.md), given the same two gap
scenarios (surface.gap_bounds, scaled to 3 ft cells). A 3 ft maximum blocks at least as much as
the 1.5 ft surface would. An answer that differs between the gap scenarios is unknown; a line
over land with no MSHR tile is unknown (missing obstruction data).

Bridges. The DEM has no bridge decks. Where OSM tags a US 151 way bridge=yes, an extra observer
stands on the deck: eye 5.25 ft above the median LiDAR bridge-deck return (class 17) within 6 ft,
if there are at least 5 such returns; otherwise the deck observer is recorded as unsupported.

Run: scripts/in-container.sh python -I src/corridor_pilot.py plan|fetch|run
Writes data/derived/corridor_us151/ and data/raw_corridor/ (gitignored, #8).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
import zipfile
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw_corridor"
OUT = ROOT / "data/derived/corridor_us151"
BASE = "https://web.s3.wisc.edu/wsco-wisconsinview/lidar/Dane/Dane_2024_3DEP_Delivery"
PATHS = {"dem": "Raster_DEM_Tiles/Raster_DEM_Tiles/{name}.zip",
         "mshr": "other/spatial_metadata/contractor_provided/maximum_surface_height_raster/{name}.tif",
         "laz": "Classified_LAS/Classified_LAS/{name}.laz"}
TILE = 2250.0                       # ft; tile lattice through the study area's corner
X_LAT, Y_LAT = 814500.0, 481500.0   # a lattice corner (tile 814481 is x 814500-816750, y 481500-483750)
STUDY = (814500.0, 474750.0, 825750.0, 486000.0)   # the verified Slice 1/2 study area
EXCLUDE_NAMES = {"John Nolen Drive", "South Blair Street", "Proudfit Street", "North Shore Drive",
                 "West Washington Avenue"}  # US 151's south-west leg, not the corridor to Sun Prairie
SETTINGS = {"station_step_ft": 1000.0, "first_station_ft": 2000.0, "last_station_ft": 64000.0,
            "offsets_ft": [-1000.0, -500.0, 0.0, 500.0, 1000.0], "deck_radius_ft": 6.0, "deck_min_returns": 5,
            "dome_upper_z_ft": 1140.0, "dome_upper_rmax_ft": 50.0, "standoff_ft": 0.75,
            "mshr_cell_ft": 3.0, "gap_grow_cells_3ft": 20, "gap_min_grow_cells_3ft": 1, "lake_min_cells": 20000}


def tile_of(x, y):
    tx = X_LAT + TILE * math.floor((x - X_LAT) / TILE)
    ty = Y_LAT + TILE * math.floor((y - Y_LAT) / TILE)
    return f"{int(tx // 1000)}{int(ty // 1000)}", (tx, ty)


def tile_origin(name):
    """The lattice corner (xmin, ymin) of a tile name: the one lattice value whose floor(/1000) is
    the name's part (the lattice step, 2250 ft, exceeds 1000 ft, so it is unique)."""
    def corner(n, lat):
        k = math.ceil((n * 1000 - lat) / TILE)
        v = lat + TILE * k
        if int(v // 1000) != n:
            raise ValueError(f"no lattice tile named {name}")
        return v
    return corner(int(name[:3]), X_LAT), corner(int(name[3:]), Y_LAT)


def sha256_file(p: Path) -> str:
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


# --- plan ------------------------------------------------------------------------------------

def capitol():
    import tomllib
    cfg = tomllib.loads((ROOT / "config/landmark_extent.toml").read_text())
    t = cfg["target"]
    ax = (t["x"] + cfg["geometry"]["axis_offset_ft"][0], t["y"] + cfg["geometry"]["axis_offset_ft"][1])
    return cfg, (t["x"], t["y"], t["z"]), ax


def plan():
    from pyproj import Transformer
    osm = RAW / "osm/us151.json"
    d = json.loads(osm.read_text())
    tf = Transformer.from_crs("EPSG:4326", "EPSG:7599", always_xy=True)
    cfg, tgt, ax = capitol()
    ways = []
    for e in d["elements"]:
        if e["type"] != "way" or e["tags"].get("name") in EXCLUDE_NAMES:
            continue
        xy = np.array([tf.transform(p["lon"], p["lat"]) for p in e["geometry"]])
        if not ((xy[:, 0] > ax[0] + 300) & (xy[:, 1] > ax[1] + 300)).all():
            continue                                   # keep the north-east corridor only
        ways.append({"id": e["id"], "tags": e["tags"], "xy": xy})
    # Densify every kept way to 25 ft and index by distance from the dome axis.
    pts = []
    for w in ways:
        for a, b in zip(w["xy"][:-1], w["xy"][1:]):
            n = max(1, int(math.hypot(*(b - a)) // 25))
            for k in range(n):
                p = a + (b - a) * k / n
                pts.append((p[0], p[1], w["id"], w["tags"].get("bridge") == "yes",
                            w["tags"].get("highway", "").endswith("_link")))
    P = np.array([(p[0], p[1]) for p in pts])
    dist = np.hypot(P[:, 0] - ax[0], P[:, 1] - ax[1])
    S = SETTINGS
    stations = []
    for D in np.arange(S["first_station_ft"], S["last_station_ft"] + 1, S["station_step_ft"]):
        cand = np.flatnonzero((np.abs(dist - D) < 40) & ~np.array([p[4] for p in pts]))
        if cand.size == 0:
            continue
        i = cand[np.argmin(np.abs(dist[cand] - D))]
        # local direction from the corridor points 300 ft nearer and farther
        near = np.flatnonzero(np.abs(dist - (D - 300)) < 40)
        far = np.flatnonzero(np.abs(dist - (D + 300)) < 40)
        if near.size and far.size:
            a = P[near[np.argmin(np.hypot(*(P[near] - P[i]).T))]]
            b = P[far[np.argmin(np.hypot(*(P[far] - P[i]).T))]]
            v = (b - a) / max(np.hypot(*(b - a)), 1e-9)
        else:
            v = (P[i] - np.array(ax)) / dist[i]
        stations.append({"station_ft": float(D), "x": float(P[i, 0]), "y": float(P[i, 1]), "way": int(pts[i][2]),
                         "on_bridge_way": bool(pts[i][3]), "dir": [float(v[0]), float(v[1])]})
    obs = []
    for s in stations:
        nx, ny = -s["dir"][1], s["dir"][0]                 # left of the direction away from the Capitol
        for off in S["offsets_ft"]:
            obs.append({"id": f"S{s['station_ft'] / 1000:04.1f}k{'+' if off >= 0 else '-'}{abs(off):04.0f}",
                        "kind": "corridor" if off == 0 else "offset", "station_ft": s["station_ft"],
                        "offset_ft": off, "x": s["x"] + nx * off, "y": s["y"] + ny * off, "deck": False})
    bridges = []
    for w in ways:
        if w["tags"].get("bridge") != "yes":
            continue
        L = np.cumsum(np.r_[0, np.hypot(*np.diff(w["xy"], axis=0).T)])
        m = np.interp(L[-1] / 2, L, w["xy"][:, 0]), np.interp(L[-1] / 2, L, w["xy"][:, 1])
        bid = f"B{w['id']}"
        bridges.append({"way": w["id"], "length_ft": float(L[-1]), "x": float(m[0]), "y": float(m[1]),
                        "highway": w["tags"].get("highway"), "layer": w["tags"].get("layer")})
        st = float(math.hypot(m[0] - ax[0], m[1] - ax[1]))
        for deck in (False, True):
            obs.append({"id": f"{bid}{'-deck' if deck else '-ground'}", "kind": "bridge deck" if deck else
                        "under bridge (DEM ground)", "station_ft": st, "offset_ft": 0.0, "x": float(m[0]),
                        "y": float(m[1]), "deck": deck, "way": w["id"]})
    # Tiles crossed by every line (sampled every 100 ft, plus a one-tile margin across the line).
    tiles, bridge_tiles = set(), set()
    for o in obs:
        d_ = math.hypot(o["x"] - tgt[0], o["y"] - tgt[1])
        for t in np.linspace(0, 1, int(d_ // 100) + 2):
            x, y = tgt[0] + t * (o["x"] - tgt[0]), tgt[1] + t * (o["y"] - tgt[1])
            for ddx in (-40, 0, 40):
                for ddy in (-40, 0, 40):
                    tiles.add(tile_of(x + ddx, y + ddy)[0])
        if o["deck"]:
            bridge_tiles.add(tile_of(o["x"], o["y"])[0])
    index = {f["properties"]["Name"] for f in json.loads(
        (ROOT / "data/raw/catalog/dem_index.geojson").read_text())["features"]}
    laz_index = {f["properties"]["Name"] for f in json.loads(
        (ROOT / "data/raw/catalog/laz_index.geojson").read_text())["features"]}
    OUT.mkdir(parents=True, exist_ok=True)
    rec = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "settings": SETTINGS,
           "osm": {"path": str(osm.relative_to(ROOT)), "sha256": sha256_file(osm),
                   "timestamp_osm_base": d.get("osm3s", {}).get("timestamp_osm_base"),
                   "query": (RAW / "osm/us151.query.txt").read_text().strip(), "ways_kept": len(ways)},
           "target": list(tgt), "axis": list(ax), "stations": stations, "bridges": bridges, "observers": obs,
           "tiles": sorted(tiles), "tiles_not_in_dem_index": sorted(tiles - index),
           "tiles_not_in_laz_index": sorted(tiles - laz_index), "bridge_tiles": sorted(bridge_tiles)}
    (OUT / "plan.json").write_text(json.dumps(rec, indent=1))
    print(f"{len(stations)} stations ({stations[0]['station_ft']:.0f}-{stations[-1]['station_ft']:.0f} ft), "
          f"{len(bridges)} bridge ways, {len(obs)} observers; {len(tiles)} tiles "
          f"({len(tiles - index)} not in the DEM index, {len(tiles - laz_index)} not in the LAZ index); "
          f"{len(bridge_tiles)} bridge tiles")


# --- fetch -----------------------------------------------------------------------------------

def fetch_all(kinds):
    import inspect_sources as insp
    p = json.loads((OUT / "plan.json").read_text())
    want = {"dem": p["tiles"], "mshr": p["tiles"], "laz": p["bridge_tiles"]}
    recs = json.loads((OUT / "fetch.json").read_text()) if (OUT / "fetch.json").exists() else {}
    for kind in kinds:
        for i, name in enumerate(want[kind]):
            key = f"{kind}/{name}"
            dest = RAW / kind / Path(PATHS[kind].format(name=name)).name
            if key in recs and recs[key].get("status") == "ok" and dest.exists():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            url = f"{BASE}/{PATHS[kind].format(name=name)}"
            try:
                r = insp.fetch(url, dest)
                r["sha256"] = sha256_file(dest)
                r["status"] = "ok"
                if kind == "dem":
                    with zipfile.ZipFile(dest) as z:
                        tif = [n for n in z.namelist() if n.lower().endswith(".tif")]
                        z.extract(tif[0], RAW / "dem" / name)
                        r["tif"] = str((RAW / "dem" / name / tif[0]).relative_to(ROOT))
            except Exception as exc:                     # noqa: BLE001  (a missing object is recorded)
                r = {"url": url, "status": f"missing: {exc}"}
            r["path"] = str(dest.relative_to(ROOT)) if dest.exists() else None
            recs[key] = r
            if i % 20 == 0:
                print(f"  {kind} {i + 1}/{len(want[kind])}", flush=True)
                (OUT / "fetch.json").write_text(json.dumps(recs, indent=1))
    (OUT / "fetch.json").write_text(json.dumps(recs, indent=1))
    bad = {k: v["status"] for k, v in recs.items() if v["status"] != "ok"}
    print(f"fetched {sum(v['status'] == 'ok' for v in recs.values())} objects; not available: {bad}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("stage", choices=["plan", "fetch", "run"])
    ap.add_argument("--kinds", default="dem,mshr,laz")
    a = ap.parse_args()
    if a.stage == "plan":
        plan()
    elif a.stage == "fetch":
        fetch_all(a.kinds.split(","))
    else:
        import corridor_run
        corridor_run.run()


if __name__ == "__main__":
    main()
