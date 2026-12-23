"""Evidence audit for the canopy experiment (#11): building footprints and
street trees against the 2024 surveyed surface, over the whole analysis area.

Reads only saved rasters (DEM, highest return, return counts) and the
downloaded layers; no LiDAR points (those are read per window by
canopy_experiment.py). Nothing here is a visibility result.

Footprints (Dane County LIO, and OSM as a comparison):
  coverage and agreement between the two, alignment (raised share inside vs
  in rings outside, at shifts), by footprint type (Foundation / Eave /
  Uncoded); footprints with little raised surface (new, demolished, low or
  misdrawn); multi-return cells inside footprints (trees over roofs, or roof
  edges); solid-like raised areas outside every footprint (unmapped hard
  obstacles, which "outside a footprint" must not turn into vegetation).
Street trees (City of Madison):
  record types (planting sites, vacant), dates against the April 2024 survey,
  LiDAR association within a radius, observed top heights by diameter class
  (with ambiguity when another record is near), and how much vegetation-like
  surface the inventory accounts for.

Run: scripts/in-container.sh python -I src/canopy_audit.py
Writes data/derived/canopy/audit.json and data/derived/canopy/footprints_dane_1.5ft.tif.
"""

from __future__ import annotations

import glob
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pyproj
import rasterio
from rasterio import features
from shapely.geometry import Polygon
from shapely.ops import transform as stransform

ROOT = Path(__file__).resolve().parents[1]
SURVEY = datetime(2024, 4, 16, tzinfo=timezone.utc)   # flown 15-16 April 2024
NON_TREE = {"Vacant", "TBD", "NR", "Cancelled", "Stump", "Unknown"}
CONIFERS = {"Picea", "Pinus", "Abies", "Thuja", "Juniperus", "Taxus", "Tsuga", "Pseudotsuga"}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def esri_polygons(paths):
    """ArcGIS JSON polygons (rings; outer clockwise, holes counter-clockwise)."""
    for p in paths:
        for f in json.loads(Path(p).read_text())["features"]:
            rings = f["geometry"]["rings"]
            outer, holes = [], []
            for r in rings:
                a = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(r, r[1:]))
                (outer if a < 0 else holes).append(r)
            polys = [Polygon(o) for o in outer]
            for h in holes:
                hp = Polygon(h)
                for i, po in enumerate(polys):
                    if po.contains(hp.representative_point()):
                        polys[i] = po.difference(hp)
                        break
            for po in polys:
                po = po.buffer(0)
                if not po.is_empty:
                    yield f["attributes"], po


def osm_polygons(raw, crs):
    to = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform
    for e in json.loads(Path(raw).read_text())["elements"]:
        if e["type"] == "way" and "geometry" in e:
            outer = [[(p["lon"], p["lat"]) for p in e["geometry"]]]
        elif e["type"] == "relation":
            outer = [[(p["lon"], p["lat"]) for p in m["geometry"]] for m in e.get("members", [])
                     if m.get("role") == "outer" and "geometry" in m]
        else:
            continue
        for r in outer:
            if len(r) >= 4:
                g = Polygon(r).buffer(0)
                if not g.is_empty:
                    yield e, stransform(to, g)


def dilate(m, k):
    """Square (Chebyshev) dilation by k cells."""
    out = m.copy()
    for _ in range(k):
        p = np.pad(out, 1)
        h, w = out.shape
        acc = np.zeros_like(out)
        for i in range(3):
            for j in range(3):
                acc |= p[i:i + h, j:j + w]
        out = acc
    return out


def components_at_least(m, tr, size):
    """(components, cells) of 4-connected components of m with at least `size` cells."""
    kept = features.sieve(m.astype(np.uint8), size=size, connectivity=4) & m
    n = sum(1 for _, v in features.shapes(kept.astype(np.uint8), mask=kept, transform=tr, connectivity=4) if v == 1)
    return n, int(kept.sum())


def nearest_other(pts):
    """Distance from each point to its nearest other point (brute force in chunks)."""
    out = np.empty(len(pts))
    for i in range(0, len(pts), 500):
        d = np.hypot(pts[i:i + 500, None, 0] - pts[None, :, 0], pts[i:i + 500, None, 1] - pts[None, :, 1])
        d[np.arange(d.shape[0]), np.arange(i, i + d.shape[0])] = np.inf
        out[i:i + 500] = d.min(axis=1)
    return out


def main():
    out = ROOT / "data/derived/canopy"
    out.mkdir(parents=True, exist_ok=True)
    s1, s2 = ROOT / "data/derived/slice1", ROOT / "data/derived/slice2"
    with rasterio.open(s1 / "dem_1.5ft.tif") as d:
        dem = d.read(1); tr = d.transform; crs = d.crs
    with rasterio.open(s2 / "surface_highest_return_1.5ft.tif") as d:
        hag = d.read(1) - dem
    with rasterio.open(s2 / "surface_return_counts_1.5ft.tif") as d:
        raised, multi = d.read(2), d.read(3)
    water = np.load(s1 / "_water.npy")
    land = ~water
    known = np.isfinite(hag)
    share = np.where(raised > 0, multi / np.maximum(raised, 1), np.nan).astype(np.float32)
    del multi
    r8 = known & (hag > 8)
    rep = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "survey": "2024-04-15/16"}

    # --- footprints ------------------------------------------------------------------------------
    dpaths = sorted(glob.glob(str(ROOT / "data/raw/dane_buildings/page_*.json")))
    dane = list(esri_polygons(dpaths))
    osm_raw = ROOT / "data/raw/osm/buildings_area.json"
    osm = list(osm_polygons(osm_raw, crs))
    rast = lambda geoms: features.rasterize(((g, 1) for g in geoms), out_shape=dem.shape, transform=tr,  # noqa: E731
                                            dtype="uint8").astype(bool)
    fd = rast([g for _, g in dane])
    fo = rast([g for _, g in osm])
    by_type = {}
    for t in ("Foundation", "Eave", "Uncoded"):
        m = rast([g for a, g in dane if a.get("FootprintType") == t])
        ring1 = dilate(m, 1) & ~fd
        ring2 = dilate(m, 2) & ~dilate(fd, 1)
        by_type[t] = {"features": sum(a.get("FootprintType") == t for a, _ in dane), "cells": int(m.sum()),
                      "raised_over_8ft_share": float(r8[m & known].mean()),
                      "ring_0_1.5ft_outside_raised_share": float(r8[ring1 & known].mean()),
                      "ring_1.5_3ft_outside_raised_share": float(r8[ring2 & known].mean())}
    shifts = {}
    for dx in (-3.0, -1.5, 0.0, 1.5, 3.0):
        for dy in (-3.0, -1.5, 0.0, 1.5, 3.0):
            m = rast([stransform(lambda x, y, z=None, dx=dx, dy=dy: (x + dx, y + dy), g) for _, g in dane])
            shifts[f"{dx:+.1f},{dy:+.1f}"] = float(r8[m & known].mean())
    best = max(shifts, key=shifts.get)
    # per-footprint raised share: new, demolished, low, or misdrawn
    ids = features.rasterize(((g, i + 1) for i, (_, g) in enumerate(dane)), out_shape=dem.shape, transform=tr,
                             dtype="int32")
    sel = (ids > 0) & known
    n_k = np.bincount(ids[sel], minlength=len(dane) + 1)
    n_6 = np.bincount(ids[sel], weights=(hag[sel] > 6), minlength=len(dane) + 1)
    del ids, sel
    low = []
    for i, (a, g) in enumerate(dane):
        if n_k[i + 1] < 20:
            continue
        s6 = float(n_6[i + 1] / n_k[i + 1])
        if s6 < 0.5:
            low.append({"id": a.get("BUILDINGFOOTPRINTID"), "type": a.get("FootprintType"),
                        "use": a.get("BuildingUse"), "class": a.get("BuildingClass"), "cells": int(n_k[i + 1]),
                        "area_ft2": round(g.area), "raised_over_6ft_share": round(s6, 3),
                        "centroid": [round(g.centroid.x), round(g.centroid.y)]})
    fp_cells = fd & known & (hag > 6)
    tall_veg_like_in_fp = fp_cells & (np.nan_to_num(share) >= 0.5)
    # Solid-like raised surface outside every footprint (dilated 2 cells for alignment and eaves).
    any_fp = dilate(fd | fo, 2)
    solid = known & land & (hag > 8) & (np.nan_to_num(share, nan=1.0) < 0.2) & ~any_fp
    n_big, cells_big = components_at_least(solid, tr, 90)     # >= ~200 ft^2
    rep["footprints"] = {
        "dane": {"source": "Dane County LIO Buildings/MapServer/2 (EPSG:7599)", "features_in_area": sum(len(json.loads(Path(p).read_text())["features"]) for p in dpaths),
                 "polygons": len(dane), "pages_sha256": {Path(p).name: sha(p) for p in dpaths},
                 "cells": int(fd.sum()), "by_type": by_type,
                 "alignment_raised_over_8ft_share_by_shift_ft": shifts, "best_shift": best,
                 "footprints_mostly_not_raised_over_6ft": {"count": len(low), "examples": low[:25],
                                                          "by_type": {t: sum(x["type"] == t for x in low)
                                                                      for t in ("Foundation", "Eave", "Uncoded")}},
                 "cells_over_6ft_inside": int(fp_cells.sum()),
                 "of_which_mostly_multi_return": int(tall_veg_like_in_fp.sum()),
                 "share_mostly_multi_return": float(tall_veg_like_in_fp.sum() / max(fp_cells.sum(), 1))},
        "osm": {"source": "OpenStreetMap (ODbL)", "raw_sha256": sha(osm_raw), "polygons": len(osm),
                "cells": int(fo.sum()), "raised_over_8ft_share": float(r8[fo & known].mean())},
        "agreement": {"both": int((fd & fo).sum()), "dane_only": int((fd & ~fo).sum()), "osm_only": int((fo & ~fd).sum()),
                      "iou": float((fd & fo).sum() / max((fd | fo).sum(), 1)),
                      "dane_only_raised_over_8ft_share": float(r8[fd & ~fo & known].mean()),
                      "osm_only_raised_over_8ft_share": float(r8[fo & ~fd & known].mean())},
        "unmapped_solid_like": {"rule": "land, > 8 ft above DEM, < 20% multi-return, outside both footprint sets "
                                        "dilated 3 ft", "cells": int(solid.sum()),
                                "components_ge_200ft2": n_big, "cells_in_components_ge_200ft2": cells_big},
    }
    with rasterio.open(out / "footprints_dane_1.5ft.tif", "w", driver="GTiff", width=dem.shape[1], height=dem.shape[0],
                       count=1, dtype="uint8", crs=crs, transform=tr, compress="deflate", tiled=True) as d:
        d.write(fd.astype(np.uint8), 1)
        d.update_tags(SOURCE="Dane County LIO building footprints, cell-centre rasterisation, undilated")

    # --- street trees ----------------------------------------------------------------------------
    tpaths = sorted(glob.glob(str(ROOT / "data/raw/street_trees_full/page_*.json")))
    trees = [f for p in tpaths for f in json.loads(Path(p).read_text())["features"]]
    veg = known & (hag > 6) & (np.nan_to_num(share) >= 0.5) & ~dilate(fd, 1)
    yy, xx = np.mgrid[-4:5, -4:5]
    disk = (np.hypot(xx, yy) * 1.5 <= 6.0)              # 6 ft radius
    pts = np.array([[f["geometry"]["x"], f["geometry"]["y"]] for f in trees])
    nn = nearest_other(pts)
    rows = []
    for f, (x, y), dn in zip(trees, pts, nn):
        a = f["attributes"]
        c, r = int((x - tr.c) // 1.5), int((tr.f - y) // 1.5)
        if not (4 <= r < dem.shape[0] - 4 and 4 <= c < dem.shape[1] - 4):
            continue
        h = np.where(disk, hag[r - 4:r + 5, c - 4:c + 5], np.nan)
        v = disk & veg[r - 4:r + 5, c - 4:c + 5]
        genus = (a.get("SPP_BOT") or "").split(" ")[0] or None
        ts = lambda k: datetime.fromtimestamp(a[k] / 1000, timezone.utc) if a.get(k) else None  # noqa: E731
        rows.append({"genus": genus, "diam": a.get("DIAMETER"), "status": a.get("STATUS"),
                     "inv_after_survey": (ts("INV_DATE") or SURVEY) > SURVEY,
                     "in_footprint": bool(fd[r, c]), "max_hag_6ft": float(np.nanmax(h)) if np.isfinite(h).any() else None,
                     "veg_within_6ft": bool(v.any()), "nearest_record_ft": float(dn), "gs": a.get("GSSIZE")})
    real = [t for t in rows if t["genus"] not in NON_TREE and (t["diam"] or 0) > 0 and t["status"] == "Active"]

    def assoc(sel):
        n = len(sel)
        return {"n": n, "veg_like_within_6ft": sum(t["veg_within_6ft"] for t in sel) / n if n else None,
                "raised_over_6ft_within_6ft": sum((t["max_hag_6ft"] or 0) > 6 for t in sel) / n if n else None}

    dclass = [(0, 4), (4, 8), (8, 16), (16, 24), (24, 99)]
    heights = {}
    for lo, hi in dclass:
        sel = [t for t in real if lo < t["diam"] <= hi and t["veg_within_6ft"] and t["nearest_record_ft"] > 20
               and t["genus"] not in CONIFERS]
        hs = np.array([t["max_hag_6ft"] for t in sel])
        heights[f"{lo}-{hi} in"] = {"n_unambiguous": len(sel),
                                    "max_return_within_6ft_ft_p10_p50_p90":
                                    np.percentile(hs, [10, 50, 90]).round(1).tolist() if len(hs) else None}
    # How much vegetation-like land surface is within 20 ft of any inventory tree?
    from shapely.geometry import Point
    near = features.rasterize(((Point(x, y).buffer(20.0), 1) for x, y in pts), out_shape=dem.shape, transform=tr,
                              dtype="uint8").astype(bool)
    rep["street_trees"] = {
        "source": "City of Madison Urban Forestry Street Trees, OPEN_DATA/MapServer/0",
        "fetch_record": json.loads((ROOT / "data/raw/street_trees_full/fetch_record.json").read_text()),
        "records_in_area": len(trees), "records_on_grid_interior": len(rows),
        "not_trees": {g: sum(t["genus"] == g for t in rows) for g in sorted(NON_TREE)},
        "diameter_zero_or_missing": sum(not (t["diam"] or 0) for t in rows),
        "not_active": sum(t["status"] != "Active" for t in rows),
        "trees_used": len(real),
        "inventory_date_after_survey_share": sum(t["inv_after_survey"] for t in real) / len(real),
        "inside_dane_footprint": sum(t["in_footprint"] for t in real),
        "conifers": sum(t["genus"] in CONIFERS for t in real),
        "association_all": assoc(real),
        "association_by_diameter_in": {f"{lo}-{hi}": assoc([t for t in real if lo < t["diam"] <= hi]) for lo, hi in dclass},
        "association_inventory_after_survey": assoc([t for t in real if t["inv_after_survey"]]),
        "association_inventory_before_survey": assoc([t for t in real if not t["inv_after_survey"]]),
        "another_record_within_20ft_share": sum(t["nearest_record_ft"] <= 20 for t in real) / len(real),
        "top_height_by_diameter_unambiguous_deciduous": heights,
        "veg_like_land_cells": int((veg & land).sum()),
        "veg_like_land_cells_within_20ft_of_a_record": int((veg & land & near).sum()),
    }
    (out / "audit.json").write_text(json.dumps(rep, indent=1, default=float))
    print(json.dumps({k: (v if k != "footprints" else {kk: vv for kk, vv in v.items() if kk != "dane"})
                      for k, v in rep.items() if k != "street_trees"}, indent=1, default=float)[:3000])
    st = dict(rep["street_trees"]); st.pop("fetch_record")
    print(json.dumps(st, indent=1, default=float))
    print(json.dumps({k: v for k, v in rep["footprints"]["dane"].items() if k not in ("pages_sha256",)}, indent=1,
                     default=float)[:6000])


if __name__ == "__main__":
    main()
