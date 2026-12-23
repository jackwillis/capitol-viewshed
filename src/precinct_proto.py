"""Capitol Square precinct candidates for the discovery-view prototype (#12). Product rule, not a
visibility result. Local only: OSM-derived (ODbL), publication gated by #8.

P1 'grounds': the OSM leisure=park polygon named "Capitol Square" (way 415148381), with the
              Capitol's own footprint (way 26720999) filled in where the park polygon leaves it out.
P2 'square':  P1 grown by 115 ft to take in the ring streets and their outer sidewalks, minus OSM
              building footprints (so it stops at the building line). 115 ft is a provisional width
              for review, not a surveyed one.
"""
import hashlib
import json
from pathlib import Path

import pyproj
from shapely.geometry import Polygon, mapping, shape
from shapely.ops import transform, unary_union

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/osm/capitol_square.json"
WAY = 415148381
GROW_FT = 115

raw = json.loads(RAW.read_text())
el = next(e for e in raw["elements"] if e["type"] == "way" and e["id"] == WAY)
to_ft = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:7599", always_xy=True).transform
to_ll = pyproj.Transformer.from_crs("EPSG:7599", "EPSG:4326", always_xy=True).transform
p1 = transform(to_ft, Polygon([(g["lon"], g["lat"]) for g in el["geometry"]]))
cap = next(e for e in raw["elements"] if e["type"] == "way" and e["id"] == 26720999)   # Capitol footprint
p1 = p1.union(transform(to_ft, Polygon([(g["lon"], g["lat"]) for g in cap["geometry"]]))).buffer(0)
bld = json.loads((ROOT / "web/data/buildings.geojson").read_text())
CAPITOL = "Wisconsin State Capitol"            # the landmark itself stays inside its precinct
near = [transform(to_ft, shape(f["geometry"])) for f in bld["features"]
        if (f["properties"].get("name") or "") != CAPITOL]
near = [g for g in near if g.distance(p1) < GROW_FT + 50]
p2 = p1.buffer(GROW_FT, join_style=2).difference(unary_union(near)).buffer(0)
p2 = max(getattr(p2, "geoms", [p2]), key=lambda g: g.area) if p2.geom_type != "Polygon" else p2
feats = []
for vid, g, why in (("grounds", p1, "OSM Capitol Square park polygon (the grounds inside the ring streets)"),
                    ("square", p2, f"Grounds plus the ring streets to the building line (grown {GROW_FT} ft, "
                                   "minus OSM building footprints; provisional)")):
    feats.append({"type": "Feature", "properties": {"variant": vid, "rationale": why,
                                                    "area_acres": round(g.area / 43560, 2)},
                  "geometry": mapping(transform(to_ll, g))})
out = ROOT / "web/data/precinct.geojson"
out.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")))
meta = {"synthetic": False, "source": "OpenStreetMap contributors (ODbL 1.0)", "osm_way": WAY,
        "osm_timestamp": raw["osm3s"]["timestamp_osm_base"], "raw_sha256": hashlib.sha256(RAW.read_bytes()).hexdigest(),
        "query": "data/raw/osm/capitol_square.query.txt",
        "variants": {f["properties"]["variant"]: f["properties"] for f in feats},
        "rule": "Product/destination rule for a discovery view: 'at the landmark'. Not a claim that any Capitol "
                "part is visible from every point, that the space is accessible, or that it is safe."}
(ROOT / "web/data/precinct.meta.json").write_text(json.dumps(meta, indent=1))
print(json.dumps(meta["variants"], indent=1))
