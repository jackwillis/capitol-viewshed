"""Building footprints as a context overlay (#12): OSM buildings for the analysis
area, written as GeoJSON for the local preview, with an alignment check
against the 2024 surveyed surface.

This is context, not a model: a footprint says nothing about a building's
shadow, accessibility or whether anyone could stand there, and the current
surveyed surface is not a buildings-only model.

Source: OpenStreetMap (ODbL; attribution required). Fetched with the query in
data/raw/osm/buildings_area.query.txt. The OSM timestamp is recorded; OSM
footprints may postdate or predate the April 2024 survey. Publication of any
derived layer waits on #8.

Alignment: footprints rasterised onto the 1.5 ft grid; share of footprint cells
whose surveyed surface is more than 8 ft above the DEM, at shifts of up to
+-4.5 ft, and in a 3 ft ring outside the footprints (should be low if aligned).

Run: scripts/in-container.sh python -I src/buildings_overlay.py
Writes web/data/buildings.geojson and web/data/buildings.meta.json.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pyproj
import rasterio
from rasterio import features
from shapely.geometry import Polygon, mapping, shape
from shapely.ops import transform as stransform, unary_union

ROOT = Path(__file__).resolve().parents[1]


def polygons(elements):
    for e in elements:
        rings = []
        if e["type"] == "way" and "geometry" in e:
            rings = [[(p["lon"], p["lat"]) for p in e["geometry"]]]
            outer = rings
        elif e["type"] == "relation":
            outer = [[(p["lon"], p["lat"]) for p in m["geometry"]] for m in e.get("members", [])
                     if m.get("role") == "outer" and "geometry" in m]
        else:
            continue
        for r in outer:
            if len(r) >= 4:
                g = Polygon(r).buffer(0)
                if not g.is_empty:
                    yield e, g


def main():
    raw = ROOT / "data/raw/osm/buildings_area.json"
    d = json.loads(raw.read_text())
    feats, geoms = [], []
    for e, g in polygons(d["elements"]):
        tags = e.get("tags", {})
        feats.append({"type": "Feature", "properties": {"osm": f"{e['type']}/{e['id']}",
                                                         "building": tags.get("building"),
                                                         "name": tags.get("name")},
                      "geometry": json.loads(json.dumps(mapping(g)), parse_float=lambda v: round(float(v), 6))})
        geoms.append(g)
    web = ROOT / "web/data"
    fc = {"type": "FeatureCollection", "name": "buildings", "features": feats}
    (web / "buildings.geojson").write_text(json.dumps(fc, separators=(",", ":")))

    # Alignment against the surveyed surface, on the native grid.
    s1, s2 = ROOT / "data/derived/slice1", ROOT / "data/derived/slice2"
    with rasterio.open(s1 / "dem_1.5ft.tif") as r:
        dem = r.read(1); tr = r.transform; crs = r.crs
    with rasterio.open(s2 / "surface_highest_return_1.5ft.tif") as r:
        top = r.read(1)
    raised = (top - dem) > 8
    known = np.isfinite(top)
    to = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform
    local = [stransform(to, g) for g in geoms]
    shifts = {}
    for dx in np.arange(-4.5, 4.6, 1.5):
        for dy in np.arange(-4.5, 4.6, 1.5):
            m = features.rasterize(((stransform(lambda x, y, z=None: (x + dx, y + dy), g), 1) for g in local),
                                   out_shape=dem.shape, transform=tr, dtype="uint8").astype(bool)
            shifts[(float(dx), float(dy))] = float(raised[m & known].mean())
    fp = features.rasterize(((g, 1) for g in local), out_shape=dem.shape, transform=tr, dtype="uint8").astype(bool)
    ring = features.rasterize(((g.buffer(3.0), 1) for g in local), out_shape=dem.shape, transform=tr,
                              dtype="uint8").astype(bool) & ~fp
    best = max(shifts, key=shifts.get)
    area_cells = int(fp.sum())
    meta = {"synthetic": False, "source": "OpenStreetMap contributors (ODbL 1.0)",
            "osm_timestamp": d.get("osm3s", {}).get("timestamp_osm_base"),
            "query": "data/raw/osm/buildings_area.query.txt",
            "raw_sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
            "features": len(feats),
            "alignment": {
                "footprint_cells": area_cells,
                "footprint_cells_raised_over_8ft_share": shifts[(0.0, 0.0)],
                "ring_3ft_outside_raised_over_8ft_share": float(raised[ring & known].mean()),
                "best_shift_ft": list(best), "best_shift_raised_share": shifts[best],
                "note": "Raised share inside footprints vs a 3 ft ring outside, and the shift (+-4.5 ft) that "
                        "maximises it. Trees over roofs and roof overhangs blur both."},
            "notes": ["Context only: a footprint is not a visibility model and says nothing about access.",
                      "OSM footprints are not dated per building; some may postdate or predate April 2024.",
                      "Publication of derived layers waits on #8."]}
    (web / "buildings.meta.json").write_text(json.dumps(meta, indent=1, allow_nan=False))
    print(json.dumps({k: meta[k] for k in ("features", "osm_timestamp", "alignment")}, indent=1))


if __name__ == "__main__":
    main()
