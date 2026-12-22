"""Slice 0: inspect the Dane County 2024 3DEP LiDAR delivery around the Capitol.

Downloads a handful of original files (cached under data/raw/, checked against
the server's MD5 ETag), reads their actual headers, and writes a JSON report of
what the files say beside what the catalogs and metadata say.

    python -I src/inspect_sources.py --config config/slice0.toml \
        --cache data/raw --report docs/inspection/slice0-report.json

This is an inspection, not an analysis: it computes no line of sight and makes
no claim about what can be seen from anywhere.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import re
import sys
import tomllib
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import laspy
import numpy as np
import pyproj
import rasterio
import shapefile
import shapely
from shapely.geometry import LineString, Point, Polygon, shape
from shapely.ops import unary_union

WISCRS_DANE = 7599  # NAD83(2011) / WISCRS Dane (ftUS)
NAD83_2011_GEO = 6318
FT = 0.3048006096012192  # US survey foot in metres
TILE = 2250.0
USER_AGENT = "capitol-atlas-data-audit/0.1 (+inspection script)"
GPS_EPOCH = dt.datetime(1980, 1, 6, tzinfo=dt.timezone.utc)
GPS_UTC_LEAP_SECONDS = 18  # valid for timestamps after 2017-01-01

to_ft = pyproj.Transformer.from_crs(4326, WISCRS_DANE, always_xy=True)
to_geo = pyproj.Transformer.from_crs(WISCRS_DANE, NAD83_2011_GEO, always_xy=True)


# ---------------------------------------------------------------- download

def _request(url: str, method: str = "GET") -> urllib.request.Request:
    return urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT})


def fetch(url: str, dest: Path) -> dict:
    """Download url to dest once; verify MD5 against a simple S3 ETag when present."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    etag = None
    try:
        with urllib.request.urlopen(_request(url, "HEAD"), timeout=60) as r:
            etag = (r.headers.get("ETag") or "").strip('"') or None
    except Exception:  # some services refuse HEAD; the body is still checksummed
        pass
    if not dest.exists():
        tmp = dest.with_suffix(dest.suffix + ".part")
        with urllib.request.urlopen(_request(url), timeout=600) as r, open(tmp, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        tmp.rename(dest)
    md5 = hashlib.md5(dest.read_bytes()).hexdigest()
    sha256 = hashlib.sha256(dest.read_bytes()).hexdigest()
    simple_etag = etag if etag and re.fullmatch(r"[0-9a-f]{32}", etag) else None
    if simple_etag and simple_etag != md5:
        raise SystemExit(f"checksum mismatch for {url}: etag {etag} md5 {md5}")
    return {"url": url, "path": str(dest), "bytes": dest.stat().st_size, "md5": md5,
            "sha256": sha256, "etag_verified": bool(simple_etag)}


def fetch_json(url: str, dest: Path) -> tuple[dict, object]:
    rec = fetch(url, dest)
    return rec, json.loads(dest.read_text())


def list_bucket(cfg: dict, sub: str, cache: Path) -> dict[str, dict]:
    """Every object under a delivery folder: name -> {size, etag, modified}."""
    dest = cache / "listing" / (sub.replace("/", "_") + ".json")
    if dest.exists():
        return json.loads(dest.read_text())
    out, marker = {}, ""
    ns = "{http://s3.amazonaws.com/doc/2006-03-01/}"
    while True:
        q = urllib.parse.urlencode({"prefix": f"{cfg['bucket_prefix']}/{sub}/", "marker": marker})
        with urllib.request.urlopen(_request(f"{cfg['bucket_listing']}?{q}"), timeout=120) as r:
            root = ET.fromstring(r.read())
        keys = root.findall(f"{ns}Contents")
        for c in keys:
            key = c.findtext(f"{ns}Key")
            out[key.rsplit("/", 1)[1]] = {"size": int(c.findtext(f"{ns}Size")),
                                          "etag": c.findtext(f"{ns}ETag").strip('"'),
                                          "modified": c.findtext(f"{ns}LastModified")}
        if root.findtext(f"{ns}IsTruncated") != "true":
            break
        marker = keys[-1].findtext(f"{ns}Key")
    out.pop("", None)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out))
    return out


def unzip(path: Path) -> Path:
    out = path.with_suffix("")
    if not out.exists():
        with zipfile.ZipFile(path) as z:
            z.extractall(out)
    return out


# ---------------------------------------------------------------- helpers

def aardvark_envelope(s: str) -> dict:
    """GeoBlacklight ENVELOPE(W, E, N, S)."""
    w, e, n, s_ = (float(v) for v in re.findall(r"-?\d+\.?\d*", s))
    return {"west": w, "east": e, "north": n, "south": s_}


def bbox_dict(b) -> dict:
    return {"west": b[0], "south": b[1], "east": b[2], "north": b[3]}


def geo_poly(p: Polygon) -> Polygon:
    return shapely.transform(p, lambda c: np.column_stack(to_geo.transform(c[:, 0], c[:, 1])))


def gps_to_utc(adjusted_standard_gps: float) -> str:
    t = GPS_EPOCH + dt.timedelta(seconds=adjusted_standard_gps + 1e9 - GPS_UTC_LEAP_SECONDS)
    return t.isoformat(timespec="seconds")


def tile_name(x: float, y: float) -> str:
    return f"{int(x // TILE * TILE) // 1000:03d}{int(y // TILE * TILE) // 1000:03d}"


def fgdc_fields(path: Path) -> dict:
    root = ET.parse(path).getroot()
    want = ["title", "pubdate", "begdate", "enddate", "supplinf", "rowcount", "colcount",
            "absres", "ordres", "plandu", "longcm", "latprjo", "feast", "fnorth", "horizdn",
            "altdatum", "altunits", "westbc", "eastbc", "northbc", "southbc", "accconst",
            "useconst", "horizpar", "ldrsens", "ldrnps", "ldrdens", "ldranps", "ldradens",
            "lasver", "lasprf", "laswheld", "lasolap"]
    out = {}
    for tag in want:
        vals = [" ".join("".join(e.itertext()).split()) for e in root.iter(tag)]
        if vals:
            out[tag] = vals[0] if len(vals) == 1 else vals
    codes = [e.text for e in root.iter("clascode")]
    items = [" ".join((e.text or "").split()) for e in root.iter("clasitem")]
    if codes:
        out["classes"] = dict(zip(codes, items))
    procs = [" ".join("".join(e.itertext()).split()) for e in root.iter("procdesc")]
    out["mentions_class_10"] = any("Class 10" in p for p in procs)
    return out


# ---------------------------------------------------------------- sections

def inspect_catalog(cfg, cache, report):
    cat = cfg["catalog"]
    recs = []
    for rid in cat["records"]:
        prov, raw = fetch_json(cat["record_url"].format(id=rid), cache / "catalog" / f"{rid}.json")
        recs.append({"id": rid, "title": raw["dct_title_s"], "format": raw.get("dct_format_s"),
                     "modified": raw.get("gbl_mdModified_dt"),
                     "search_envelope": aardvark_envelope(raw["locn_geometry"]),
                     "references": json.loads(raw["dct_references_s"]), "fetched": prov})
    iso_prov = fetch(cat["iso_xml"], cache / "catalog" / "Dane_LIDAR_USGS_2024.xml")
    root = ET.parse(iso_prov["path"]).getroot()
    iso = {e.tag.split("}")[1]: float("".join(e.itertext()))
           for e in root.iter() if e.tag.split("}")[1] in
           ("westBoundLongitude", "eastBoundLongitude", "southBoundLatitude", "northBoundLatitude")}
    codes = [("".join(e.itertext())).strip() for e in root.iter() if e.tag.endswith("}code")]
    _, census = fetch_json(cfg["reference"]["census_dane_extent"], cache / "reference" / "census_dane_extent.json")
    ce = census["extent"]
    # Which county does the ISO record's box actually describe?
    cx = (iso["westBoundLongitude"] + iso["eastBoundLongitude"]) / 2
    cy = (iso["southBoundLatitude"] + iso["northBoundLatitude"]) / 2
    q = urllib.parse.urlencode({"geometry": f"{cx},{cy}", "geometryType": "esriGeometryPoint", "inSR": 4326,
                                "spatialRel": "esriSpatialRelIntersects", "outFields": "NAME,GEOID",
                                "returnGeometry": "false", "f": "json"})
    _, hit = fetch_json(f"{cfg['reference']['census_county_query']}?{q}", cache / "reference" / "iso_bbox_county.json")
    iso_county = [f["attributes"] for f in hit.get("features", [])]
    report["catalog"] = {
        "records": recs,
        "iso_xml": {"fetched": iso_prov, "bbox": iso, "reference_system_codes": codes,
                    "county_at_bbox_centre": iso_county},
        "census_dane_county_extent": {"west": ce["xmin"], "south": ce["ymin"], "east": ce["xmax"], "north": ce["ymax"]},
    }


def inspect_vendor_metadata(cfg, cache, report):
    d = cfg["delivery"]
    prov = fetch(f"{d['base']}/{d['vendor_metadata_zip']}", cache / "delivery" / "Metadata.zip")
    out = unzip(Path(prov["path"]))
    files = sorted(p.name for p in out.rglob("*") if p.is_file())
    report["vendor_metadata"] = {
        "fetched": prov, "files": files,
        "dem": fgdc_fields(next(out.rglob("*DaneCounty_DEM.xml"))),
        "point_cloud": fgdc_fields(next(out.rglob("*DaneCounty_ClassifiedPointCloud.xml"))),
    }


def inspect_tile_index(cfg, cache, report):
    d, cat = cfg["delivery"], cfg["catalog"]
    prov = fetch(f"{d['base']}/{d['tile_index_zip']}", cache / "delivery" / "tile_index.zip")
    shp = next(unzip(Path(prov["path"])).glob("*.shp"))
    prj = shp.with_suffix(".prj").read_text()
    r = shapefile.Reader(str(shp))
    names = [rec[0] for rec in r.iterRecords()]
    polys = {n: Polygon(s.points) for n, s in zip(names, r.shapes())}
    full = {n for n, p in polys.items() if abs(p.area - TILE * TILE) < 1}
    naming_ok = all(tile_name(polys[n].bounds[0] + 0.01, polys[n].bounds[1] + 0.01) == n for n in full)
    union = unary_union(list(polys.values()))
    union_geo = geo_poly(union)

    dem_objs = list_bucket(d, "Raster_DEM_Tiles/Raster_DEM_Tiles", cache)
    laz_objs = list_bucket(d, "Classified_LAS/Classified_LAS", cache)
    dem_have = {k[:-4] for k in dem_objs if k.endswith(".zip")}
    laz_have = {k[:-4] for k in laz_objs if k.endswith(".laz")}

    _, dem_idx = fetch_json(cat["dem_index"], cache / "catalog" / "dem_index.geojson")
    _, laz_idx = fetch_json(cat["laz_index"], cache / "catalog" / "laz_index.geojson")
    cat_geom = {f["properties"]["Name"]: shape(f["geometry"]) for f in dem_idx["features"]}
    rel = sorted(((geo_poly(polys[n]).symmetric_difference(g).area / geo_poly(polys[n]).area, n)
                  for n, g in cat_geom.items()), reverse=True)

    swz = fetch(f"{d['base']}/{d['swath_zip']}", cache / "delivery" / "swaths.zip")
    sw = shapefile.Reader(str(next(unzip(Path(swz["path"])).glob("*.shp"))))
    # Swath outlines are multi-ring and not always valid; repair rather than trust them.
    swaths = [dict(rec.as_dict(), geometry=shapely.make_valid(shape(s.__geo_interface__)))
              for rec, s in zip(sw.iterRecords(), sw.shapes())]
    report["tile_index"] = {
        "fetched": prov, "prj_name": pyproj.CRS.from_wkt(prj).name,
        "prj_epsg": pyproj.CRS.from_wkt(prj).to_epsg(min_confidence=20),
        "tiles": len(names), "full_2250ft_tiles": len(full), "clipped_edge_tiles": len(names) - len(full),
        "naming_rule_holds_for_full_tiles": naming_ok,
        "union_area_sq_mi": union.area * FT * FT / 2589988.110336,
        "union_bbox_nad83_2011": bbox_dict(union_geo.bounds),
        "bucket": {"dem_zips": len(dem_have), "laz_files": len(laz_have),
                   "index_tiles_without_dem": sorted(set(names) - dem_have),
                   "index_tiles_without_laz": sorted(set(names) - laz_have),
                   "dem_zip_sizes": sorted({v["size"] for k, v in dem_objs.items() if k.endswith(".zip")})},
        "catalog_geojson": {"dem_features": len(dem_idx["features"]), "laz_features": len(laz_idx["features"]),
                            "laz_names_missing": sorted(set(names) - {f["properties"]["Name"] for f in laz_idx["features"]}),
                            "geometry_rel_symdiff_median": rel[len(rel) // 2][0],
                            "geometry_rel_symdiff_over_1pct": sum(v > 0.01 for v, _ in rel),
                            "worst": [{"tile": n, "rel_symdiff": v} for v, n in rel[:5]]},
        "swath_dates_utc": dict(collections.Counter(str(s["BegUTCDate"]) for s in swaths)),
    }
    return polys, swaths, dem_have, laz_have


def inspect_dem(cfg, cache, name):
    d = cfg["delivery"]
    prov = fetch(f"{d['base']}/{d['dem_tile'].format(name=name)}", cache / "dem" / f"{name}.zip")
    tif = next(unzip(Path(prov["path"])).rglob("*.tif"))
    with rasterio.open(tif) as ds:
        a = ds.read(1)
        valid = a != ds.nodata
        crs = pyproj.CRS.from_wkt(ds.crs.to_wkt())
        vals, counts = np.unique(np.round(a[valid], 3), return_counts=True)
        mode_i = int(np.argmax(counts))
        info = {"fetched": prov, "file": tif.name, "driver": ds.driver, "dtype": ds.dtypes[0],
                "width": ds.width, "height": ds.height, "cell_size": list(ds.res),
                "bounds": list(ds.bounds), "nodata": ds.nodata, "nodata_cells": int((~valid).sum()),
                "units_tag": ds.units[0], "compression": ds.compression.value if ds.compression else None,
                "area_or_point": ds.tags().get("AREA_OR_POINT"),
                "crs_name": crs.name, "crs_epsg": crs.to_epsg(min_confidence=20),
                "crs_has_vertical": crs.is_compound or crs.is_vertical,
                "min": float(a[valid].min()), "max": float(a[valid].max()), "mean": float(a[valid].mean()),
                "most_common_value": float(vals[mode_i]), "most_common_fraction": float(counts[mode_i] / valid.sum())}
    return info, tif


def dem_sample(tif: Path, x: float, y: float) -> float | None:
    with rasterio.open(tif) as ds:
        v = next(ds.sample([(x, y)]))[0]
        return None if v == ds.nodata else float(v)


def inspect_laz(cfg, cache, name):
    d = cfg["delivery"]
    prov = fetch(f"{d['base']}/{d['laz_tile'].format(name=name)}", cache / "laz" / f"{name}.laz")
    las = laspy.read(prov["path"])
    h = las.header
    wkt = next((v.string for v in list(h.vlrs) + list(h.evlrs or []) if hasattr(v, "string")), None)
    crs = pyproj.CRS.from_wkt(wkt) if wkt else None
    cls = np.asarray(las.classification)
    wh = np.asarray(las.withheld)
    ov = np.asarray(las.overlap)
    t = np.asarray(las.gps_time)
    psid = np.asarray(las.point_source_id)
    classes = {}
    for k in np.unique(cls):
        m = cls == k
        classes[int(k)] = {"points": int(m.sum()), "withheld": int(wh[m].sum()), "overlap": int(ov[m].sum())}
    info = {"fetched": prov, "las_version": str(h.version), "point_format": h.point_format.id,
            "points": int(h.point_count), "scales": h.scales.tolist(), "offsets": h.offsets.tolist(),
            "mins": h.mins.tolist(), "maxs": h.maxs.tolist(),
            "generating_software": h.generating_software, "file_creation_date": str(h.creation_date),
            "adjusted_standard_gps_time": bool(h.global_encoding.gps_time_type),
            "wkt_crs_name": crs.name if crs else None,
            "wkt_horizontal_epsg": (crs.sub_crs_list[0] if crs and crs.is_compound else crs).to_epsg(min_confidence=20) if crs else None,
            "wkt_vertical": crs.sub_crs_list[1].name if crs and crs.is_compound else None,
            "classes": classes,
            "point_source_ids": sorted(np.unique(psid).tolist()),
            "gps_time_utc": [gps_to_utc(t.min()), gps_to_utc(t.max())],
            "density_per_m2": float(h.point_count / ((h.maxs[0] - h.mins[0]) * (h.maxs[1] - h.mins[1]) * FT * FT))}
    return info, las


def inspect_mshr(cfg, cache, name):
    d = cfg["delivery"]
    prov = fetch(f"{d['base']}/{d['mshr_tile'].format(name=name)}", cache / "mshr" / f"{name}.tif")
    with rasterio.open(prov["path"]) as ds:
        a = ds.read(1)
        valid = a != ds.nodata
        r, c = np.unravel_index(np.argmax(np.where(valid, a, -np.inf)), a.shape)
        x, y = ds.xy(r, c)
        return {"fetched": prov, "cell_size": list(ds.res), "width": ds.width, "height": ds.height,
                "nodata": ds.nodata, "nodata_cells": int((~valid).sum()), "max": float(a[valid].max()),
                "max_cell_center": [x, y]}


def dms(d, m, sec, hemi):
    v = float(d) + float(m) / 60 + float(sec) / 3600
    return -v if hemi in "SW" else v


def ngs_datasheet(cfg, cache):
    """Fetch the NGS datasheet and check the config copy of its position."""
    prov = fetch(cfg["reference"]["ngs_datasheet"], cache / "reference" / f"{cfg['target']['ngs_pid']}.html")
    text = re.sub(r"<[^>]+>", "", Path(prov["path"]).read_text(errors="replace"))
    m = re.search(r"NAD 83\((\d+)\) POSITION- (\d+) (\d+) ([\d.]+)\((N)\) (\d+) (\d+) ([\d.]+)\((W)\)", text)
    lat, lon = dms(*m.group(2, 3, 4, 5)), dms(*m.group(6, 7, 8, 9))
    tg = cfg["target"]
    if abs(lat - tg["ngs_lat"]) > 1e-9 or abs(lon - tg["ngs_lon"]) > 1e-9:
        raise SystemExit(f"NGS datasheet position {lat},{lon} differs from config")
    height = re.search(r"TOTAL HEIGHT TO THE TOP OF THE STATUE\s*'?\s*IS ([\d.]+) FEET", text.replace(f"{tg['ngs_pid']}'", ""))
    return {"fetched": prov, "datum": f"NAD 83({m.group(1)})", "lat": lat, "lon": lon,
            "orthometric_height_published": "ORTHO HEIGHT" in text,
            "stated_total_height_ft": float(height.group(1)) if height else None}


def capitol_target(cfg, las, dem_tif, report, ngs):
    tg = cfg["target"]
    nx, ny = to_ft.transform(tg["ngs_lon"], tg["ngs_lat"])
    x, y, z = np.asarray(las.x), np.asarray(las.y), np.asarray(las.z)
    cls, wh, psid = np.asarray(las.classification), np.asarray(las.withheld), np.asarray(las.point_source_id)
    near = np.hypot(x - nx, y - ny) < tg["search_radius_ft"]
    zmax = z[near].max()
    top = near & (z > zmax - 2.0)  # returns within 2 ft of the highest
    cx, cy = float(x[top].mean()), float(y[top].mean())
    per_line = {int(p): float(z[near & (psid == p)].max()) for p in np.unique(psid[near & (z > zmax - 5)])}
    usable = near & (cls != 7) & (cls != 18) & (wh == 0)
    band = lambda lo, hi: near & (z >= lo) & (z < hi)
    lon, lat = to_geo.transform(cx, cy)
    ground = las.classification == 2
    gmask = np.asarray(ground) & (np.hypot(x - cx, y - cy) < 400)
    report["capitol_target"] = {
        "definition": "statue tip: highest first returns over the dome near NGS OM1081",
        "ngs_datasheet": ngs,
        "ngs_OM1081_wiscrs_ft": [nx, ny],
        "lidar_top_cluster_wiscrs_ft": [cx, cy],
        "lidar_top_cluster_nad83_2011": [lon, lat],
        "horizontal_offset_from_ngs_ft": float(np.hypot(cx - nx, cy - ny)),
        "highest_return_ft_navd88": float(zmax),
        "highest_return_m_navd88": float(zmax * FT),
        "highest_return_excluding_noise_and_withheld_ft": float(z[usable].max()),
        "returns_within_2ft_of_top": int(top.sum()),
        "top_returns_classified_high_noise": int((top & (cls == 18)).sum()),
        "highest_return_per_flightline_ft": per_line,
        "returns_by_height_band": {f"{lo}-{hi}": {"n": int(band(lo, hi).sum()),
                                                  "class18": int((band(lo, hi) & (cls == 18)).sum())}
                                   for lo, hi in [(1200, 1210), (1190, 1200), (1180, 1190), (1170, 1180)]},
        "dem_at_target_ft": dem_sample(dem_tif, cx, cy),
        "ground_returns_within_400ft_range_ft": [float(z[gmask].min()), float(z[gmask].max())],
        "implied_base_from_ngs_289_9ft": float(zmax - tg["ngs_total_height_ft"]),
        "implied_ground_floor_from_284_4ft": float(zmax - tg["capitol_ground_floor_to_statue_ft"]),
    }
    return cx, cy, float(zmax)


def osm_element(cfg, cache, ref):
    kind, oid = ref.split("/")
    url = f"{cfg['reference']['osm_api']}/{kind}/{oid}{'/full' if kind == 'way' else ''}.json"
    prov, data = fetch_json(url, cache / "osm" / f"{kind}_{oid}.json")
    return prov, data


def candidate_olin(cfg, cache, c, target_xy, dem_tif):
    prov, data = osm_element(cfg, cache, c["osm"])
    nodes = {e["id"]: (e["lon"], e["lat"]) for e in data["elements"] if e["type"] == "node"}
    way = next(e for e in data["elements"] if e["type"] == "way")
    ring = [to_ft.transform(*nodes[n]) for n in way["nodes"]]
    park = Polygon(ring)
    with rasterio.open(dem_tif) as ds:
        a = ds.read(1)
        valid = a != ds.nodata
        vals, counts = np.unique(np.round(a[valid], 3), return_counts=True)
        lake = float(vals[np.argmax(counts)])
        rows, cols = np.nonzero(valid & (a >= lake + 1.0))
        xs, ys = rasterio.transform.xy(ds.transform, rows, cols)
        xs, ys = np.asarray(xs), np.asarray(ys)
        inside = shapely.contains_xy(park, xs, ys)
        xs, ys, zs = xs[inside], ys[inside], a[rows[inside], cols[inside]]
    i = int(np.argmin(np.hypot(xs - target_xy[0], ys - target_xy[1])))
    return {"osm_version": way["version"], "osm_timestamp": way["timestamp"], "osm_fetched": prov,
            "lake_level_ft": lake, "x_ft": float(xs[i]), "y_ft": float(ys[i]), "dem_ft": float(zs[i]),
            "park_cells_on_land_in_tile": int(inside.sum())}


def candidate_node(cfg, cache, c, dem_tif):
    prov, data = osm_element(cfg, cache, c["osm"])
    e = data["elements"][0]
    x, y = to_ft.transform(e["lon"], e["lat"])
    return {"osm_version": e["version"], "osm_timestamp": e["timestamp"], "osm_tags": e.get("tags"),
            "osm_fetched": prov, "x_ft": x, "y_ft": y, "dem_ft": dem_sample(dem_tif, x, y)}


def sightline_coverage(polys, dem_have, laz_have, swaths, a, b):
    line = LineString([a, b])
    tiles = sorted(n for n, p in polys.items() if p.intersects(line))
    return {"length_ft": line.length, "length_m": line.length * FT, "tiles": tiles,
            "all_in_index": line.within(unary_union([polys[t] for t in tiles])),
            "tiles_without_dem": [t for t in tiles if t not in dem_have],
            "tiles_without_laz": [t for t in tiles if t not in laz_have],
            "swaths_crossing": sorted({(s["PS_ID"], str(s["BegUTCDate"])) for s in swaths
                                       if s["geometry"].intersects(line)})}


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", type=Path, default=Path("config/slice0.toml"))
    ap.add_argument("--cache", type=Path, default=Path("data/raw"))
    ap.add_argument("--report", type=Path, default=Path("docs/inspection/slice0-report.json"))
    args = ap.parse_args(argv)
    cfg = tomllib.loads(args.config.read_text())
    cache = args.cache
    report = {"generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
              "config": str(args.config),
              "software": {"python": sys.version.split()[0], "rasterio": rasterio.__version__,
                           "gdal": rasterio.__gdal_version__, "pyproj": pyproj.__version__,
                           "proj": pyproj.proj_version_str, "laspy": laspy.__version__,
                           "numpy": np.__version__, "shapely": shapely.__version__}}

    inspect_catalog(cfg, cache, report)
    inspect_vendor_metadata(cfg, cache, report)
    polys, swaths, dem_have, laz_have = inspect_tile_index(cfg, cache, report)

    dems = {}
    report["dem_tiles"] = {}
    for n in cfg["tiles"]["dem"]:
        report["dem_tiles"][n], dems[n] = inspect_dem(cfg, cache, n)
    report["laz_tiles"] = {}
    las_by = {}
    for n in cfg["tiles"]["laz"]:
        report["laz_tiles"][n], las_by[n] = inspect_laz(cfg, cache, n)
    report["mshr_tiles"] = {n: inspect_mshr(cfg, cache, n) for n in cfg["tiles"]["mshr"]}

    cap_tile = tile_name(*to_ft.transform(cfg["target"]["ngs_lon"], cfg["target"]["ngs_lat"]))
    cx, cy, cz = capitol_target(cfg, las_by[cap_tile], dems[cap_tile], report, ngs_datasheet(cfg, cache))
    report["capitol_target"]["tile"] = cap_tile
    report["capitol_target"]["swaths_covering"] = sorted(
        {(s["PS_ID"], str(s["BegUTCDate"]), s["BegUTCTime"]) for s in swaths if s["geometry"].contains(Point(cx, cy))})
    del las_by  # free memory

    report["candidates"] = {}
    for key, c in cfg["candidates"].items():
        tif = dems[c["dem_tile"]]
        info = (candidate_olin(cfg, cache, c, (cx, cy), tif) if c["osm"].startswith("way/")
                else candidate_node(cfg, cache, c, tif))
        lon, lat = to_geo.transform(info["x_ft"], info["y_ft"])
        info.update(label=c["label"], rule=c["rule"], status="desk candidate; not field-checked",
                    lon_nad83_2011=lon, lat_nad83_2011=lat,
                    tile=tile_name(info["x_ft"], info["y_ft"]),
                    sightline_to_target=sightline_coverage(polys, dem_have, laz_have, swaths,
                                                           (info["x_ft"], info["y_ft"]), (cx, cy)))
        report["candidates"][key] = info

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, default=str) + "\n")
    t = report["capitol_target"]
    print(f"report: {args.report}")
    print(f"statue top: {t['highest_return_ft_navd88']:.2f} ft NAVD88 ({t['highest_return_m_navd88']:.2f} m), "
          f"{t['horizontal_offset_from_ngs_ft']:.2f} ft from NGS {cfg['target']['ngs_pid']}")
    for k, c in report["candidates"].items():
        s = c["sightline_to_target"]
        print(f"{k}: ({c['lat_nad83_2011']:.6f}, {c['lon_nad83_2011']:.6f}) DEM {c['dem_ft']:.2f} ft; "
              f"{s['length_m']:.0f} m to target over tiles {s['tiles']}; without LAZ: {s['tiles_without_laz']}")


if __name__ == "__main__":
    main()
