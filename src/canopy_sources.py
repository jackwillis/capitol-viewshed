"""Fetch the two candidate evidence layers for the canopy experiment (#11).

  * Dane County Land Information Office building footprints
    (dcimapapps.danecounty.gov Buildings/MapServer/2; native EPSG:7599, the
    analysis grid's CRS), every feature intersecting the analysis area.
  * City of Madison Urban Forestry street trees (OPEN_DATA/MapServer/0),
    every feature intersecting the analysis area, paged completely (the copy in
    data/raw/trees from 23 Dec stopped at 6,000 of 6,552 records).

Both are untrusted downloads: each goes into its own directory under data/raw/,
is parsed as JSON only, and is recorded with its query, fetch time and SHA-256
in a fetch record next to it. Terms are summarised in docs/canopy-experiment.md;
nothing derived from them is published (#8).

Run: scripts/in-container.sh python -I src/canopy_sources.py
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AREA = (814500.0, 474750.0, 825750.0, 486000.0)   # the analysis area, EPSG:7599 US ft
LAYERS = {
    "dane_buildings": "https://dcimapapps.danecounty.gov/arcgissrv/rest/services/Buildings/MapServer/2",
    "street_trees_full": "https://maps.cityofmadison.com/arcgis/rest/services/Public/OPEN_DATA/MapServer/0",
}
UA = {"User-Agent": "capitol-viewshed research fetch"}


def get_json(url: str) -> tuple[dict, bytes]:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r:
        raw = r.read()
    return json.loads(raw), raw


def query_url(base: str, offset: int, count_only: bool = False) -> str:
    q = {"where": "1=1", "geometry": ",".join(str(v) for v in AREA), "geometryType": "esriGeometryEnvelope",
         "inSR": 7599, "outSR": 7599, "spatialRel": "esriSpatialRelIntersects", "outFields": "*",
         "returnGeometry": "true", "orderByFields": "OBJECTID", "resultOffset": offset,
         "resultRecordCount": 1000, "f": "json"}
    if count_only:
        q = {k: q[k] for k in ("where", "geometry", "geometryType", "inSR", "spatialRel", "f")}
        q["returnCountOnly"] = "true"
    return f"{base}/query?{urllib.parse.urlencode(q)}"


def fetch_layer(name: str, base: str) -> dict:
    out = ROOT / "data/raw" / name
    out.mkdir(parents=True, exist_ok=True)
    meta, meta_raw = get_json(f"{base}?f=json")
    (out / "layer.json").write_bytes(meta_raw)
    want = get_json(query_url(base, 0, count_only=True))[0]["count"]
    feats, pages, offset = [], [], 0
    while True:
        d, raw = get_json(query_url(base, offset))
        if "error" in d:
            raise SystemExit(f"{name}: {d['error']}")
        p = out / f"page_{offset:06d}.json"
        p.write_bytes(raw)
        pages.append({"file": p.name, "sha256": hashlib.sha256(raw).hexdigest(), "features": len(d["features"])})
        feats += d["features"]
        offset += len(d["features"])
        if not d["features"] or (not d.get("exceededTransferLimit") and offset >= want):
            break
        time.sleep(0.5)
    ids = {f["attributes"]["OBJECTID"] for f in feats}
    rec = {"layer": base, "layer_name": meta.get("name"), "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "area_epsg7599": AREA, "count_reported": want, "features": len(feats), "unique_objectids": len(ids),
           "complete": len(ids) == want, "pages": pages,
           "layer_json_sha256": hashlib.sha256(meta_raw).hexdigest()}
    (out / "fetch_record.json").write_text(json.dumps(rec, indent=1))
    return rec


def main():
    for name, base in LAYERS.items():
        r = fetch_layer(name, base)
        print(name, r["features"], "of", r["count_reported"], "complete" if r["complete"] else "INCOMPLETE")


if __name__ == "__main__":
    main()
