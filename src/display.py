"""Display products for the Slice 1 terrain-only layer.

    scripts/in-container.sh python -I src/display.py

Reads data/derived/slice1/ (from src/slice1.py) and writes:
  * web/data/terrain-only.geojson  translucent fill polygons (display only)
  * web/data/analysis-area.geojson analysis boundary
  * data/derived/slice1/vector_report.json  what aggregation/simplification changed
  * data/derived/slice1/map_terrain_only.png, sensitivity.png, profiles.png

The GeoTIFF stays the source of record. Polygons are generated from a display
grid that is coarser than the analysis grid; vector_report.json measures what
that loses, especially narrow features.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
import pyproj
import rasterio
import rasterio.features
import shapely
from shapely.geometry import box, mapping, shape

sys.path.insert(0, str(Path(__file__).resolve().parent))
import handoff  # noqa: E402
import viewshed as vs  # noqa: E402

CLASS_KEYS = {vs.VISIBLE: "visible", vs.BLOCKED: "blocked", vs.UNKNOWN: "unknown", vs.OUT_OF_RANGE: "out_of_range"}
# Tie-break when aggregating: show the rarer, more cautious states first.
PRIORITY = [vs.UNKNOWN, vs.VISIBLE, vs.BLOCKED, vs.OUT_OF_RANGE]


def aggregate_majority(cls: np.ndarray, f: int, priority=PRIORITY) -> np.ndarray:
    """Display cell = most common native class among its f x f cells (ties by `priority`)."""
    h, w = cls.shape[0] // f * f, cls.shape[1] // f * f
    blocks = cls[:h, :w].reshape(h // f, f, w // f, f)
    counts = np.stack([(blocks == k).sum(axis=(1, 3)) for k in priority])  # (k, H, W)
    return np.asarray(priority, np.uint8)[np.argmax(counts, axis=0)]


def erode(mask: np.ndarray, r: int) -> np.ndarray:
    """Square binary erosion by r cells (4-connected shifts, repeated)."""
    out = mask.copy()
    for _ in range(r):
        m = out.copy()
        m[1:, :] &= out[:-1, :]; m[:-1, :] &= out[1:, :]
        m[:, 1:] &= out[:, :-1]; m[:, :-1] &= out[:, 1:]
        m[0, :] = m[-1, :] = m[:, 0] = m[:, -1] = False
        out = m
    return out


def dilate(mask: np.ndarray, r: int) -> np.ndarray:
    return ~erode(~mask, r)


def narrow_feature_stats(native_vis: np.ndarray, cell_ft: float, display_ft: float) -> dict:  # native_vis: any class mask
    """Visible area in features narrower than the display cell (removed by an opening)."""
    r = max(int(round(display_ft / cell_ft / 2)), 1)
    opened = dilate(erode(native_vis, r), r)
    narrow = native_vis & ~opened
    return {"opening_radius_cells": r, "narrow_cells": int(narrow.sum()),
            "narrow_fraction_of_class": float(narrow.sum() / max(native_vis.sum(), 1)),
            "narrow_mask": narrow}


def polygonize(cls: np.ndarray, transform, tolerance: float, to_geo, keys=None,
               labels=None) -> tuple[list[dict], dict]:
    keys = CLASS_KEYS if keys is None else keys
    labels = vs.CLASS_NAMES if labels is None else labels
    feats, stats = [], {}
    for k, name in keys.items():
        mask = cls == k
        if not mask.any():
            stats[name] = {"polygons": 0, "vertices": 0}
            continue
        geoms = [shape(g) for g, v in rasterio.features.shapes(cls, mask=mask, transform=transform, connectivity=4)]
        merged = shapely.union_all(geoms) if len(geoms) > 1 else geoms[0]
        simp = merged.simplify(tolerance, preserve_topology=True) if tolerance else merged
        geo = shapely.transform(simp, lambda c: np.column_stack(to_geo.transform(c[:, 0], c[:, 1])))
        geo = shapely.set_precision(geo, 1e-6)  # ~0.1 m
        n = len(getattr(geo, "geoms", [geo]))
        stats[name] = {"polygons": n, "vertices": int(shapely.get_num_coordinates(geo)),
                       "area_ft2_raster": float(mask.sum() * abs(transform.a * transform.e)),
                       "area_ft2_vector_before_projection": float(simp.area)}
        feats.append({"type": "Feature", "properties": {"class": name, "label": labels[k]},
                      "geometry": mapping(geo)})
    return feats, stats


def raster_agreement(cls: np.ndarray, feats_native_crs: list, transform) -> dict:
    """Re-rasterize simplified polygons onto the display grid and compare."""
    shapes = [(g, k) for g, k in feats_native_crs]
    back = rasterio.features.rasterize(shapes, out_shape=cls.shape, transform=transform, fill=0, dtype="uint8")
    return {"cells_changed_by_simplification": int((back != cls).sum()),
            "fraction": float((back != cls).mean()), "cells_with_no_class": int((back == 0).sum())}


def nearest_to(a: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    """Nearest-neighbour resize of a grid covering the same extent (for display only)."""
    r = (np.arange(shape[0]) * a.shape[0] // shape[0])
    c = (np.arange(shape[1]) * a.shape[1] // shape[1])
    return a[r][:, c]


def hillshade(z: np.ndarray, cell: float, az=315.0, alt=45.0) -> np.ndarray:
    gy, gx = np.gradient(z, cell)
    slope = np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(-gx, gy)
    a, b = np.radians(360 - az + 90), np.radians(alt)
    return np.clip(np.sin(b) * np.cos(slope) + np.cos(b) * np.sin(slope) * np.cos(a - aspect), 0, 1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--derived", type=Path, default=Path("data/derived/slice1"))
    ap.add_argument("--web", type=Path, default=Path("web/data"))
    ap.add_argument("--web-only", action="store_true", help="export web layers without writing diagnostic figures or reports")
    args = ap.parse_args(argv)
    d, webd = args.derived, args.web
    webd.mkdir(parents=True, exist_ok=True)
    manifest_path = d / "manifest.json"
    manifest_bytes = manifest_path.read_bytes()
    man = json.loads(manifest_bytes)
    raster = d / "terrain_only_classes_1.5ft.tif"
    raster_sha = handoff.sha256(raster)
    if not man.get("complete") or raster_sha != man["outputs"][raster.name]["sha256"]:
        raise SystemExit("Terrain class raster does not match the complete Slice 1 manifest")
    cfg = man["config"]
    disp = cfg["display"]
    to_geo = pyproj.Transformer.from_crs(7599, 4326, always_xy=True)
    t0 = time.perf_counter()

    with rasterio.open(raster) as ds:
        cls = ds.read(1); tr = ds.transform; native = abs(tr.a)
    f = int(round(disp["vector_cell_ft"] / native))
    dcls = aggregate_majority(cls, f)
    dtr = tr * tr.scale(f, f)

    report = {"native_cell_ft": native, "display_cell_ft": native * f, "aggregation": "majority of native cells; ties: unknown > visible > blocked > out_of_range",
              "simplify_tolerance_ft": disp["simplify_tolerance_ft"]}
    # What aggregation changes, measured at native resolution.
    up = np.repeat(np.repeat(dcls, f, 0), f, 1)[: cls.shape[0], : cls.shape[1]]
    native_vis = cls == vs.VISIBLE
    report["aggregation_effect"] = {
        "native_cells_changed": int((up != cls).sum()), "fraction": float((up != cls).mean()),
        "visible_area_native_ft2": float(native_vis.sum() * native ** 2),
        "visible_area_display_ft2": float((dcls == vs.VISIBLE).sum() * (native * f) ** 2),
        "native_visible_cells_shown_blocked": int((native_vis & (up == vs.BLOCKED)).sum()),
        "native_blocked_cells_shown_visible": int(((cls == vs.BLOCKED) & (up == vs.VISIBLE)).sum())}
    report["narrow_features"] = {}
    for k, name in ((vs.VISIBLE, "visible"), (vs.BLOCKED, "blocked")):
        nf = narrow_feature_stats(cls == k, native, native * f)
        narrow = nf.pop("narrow_mask")
        nf[f"narrow_cells_still_shown_{name}"] = int((narrow & (up == k)).sum())
        nf["note"] = f"{name} cells in features narrower than about {native * f:g} ft (removed by a morphological opening)"
        report["narrow_features"][name] = nf

    # For comparison only: vectorizing the native analysis grid directly.
    tn = time.perf_counter()
    nfeats, nstats = polygonize(cls, tr, native / 2, to_geo)
    report["native_vectorization_for_comparison"] = {
        "polygons": {k: v["polygons"] for k, v in nstats.items()},
        "vertices": sum(v["vertices"] for v in nstats.values()),
        "geojson_bytes": len(json.dumps({"type": "FeatureCollection", "features": nfeats}, separators=(",", ":"))),
        "seconds": time.perf_counter() - tn}
    del nfeats

    # Polygons in native CRS first (to measure simplification), then projected for the web.
    feats, stats = polygonize(dcls, dtr, disp["simplify_tolerance_ft"], to_geo)
    report["polygons"] = stats
    native_feats = []
    for k in CLASS_KEYS:
        m = dcls == k
        if m.any():
            g = shapely.union_all([shape(gg) for gg, _ in rasterio.features.shapes(dcls, mask=m, transform=dtr)])
            native_feats.append((g.simplify(disp["simplify_tolerance_ft"], preserve_topology=True), k))
    report["simplification_effect"] = raster_agreement(dcls, native_feats, dtr)
    a = cfg["area"]
    area = box(a["xmin"], a["ymin"], a["xmax"], a["ymax"])
    area_geo = shapely.transform(shapely.segmentize(area, 100.0),
                                 lambda c: np.column_stack(to_geo.transform(c[:, 0], c[:, 1])))
    t = cfg["target"]
    tlon, tlat = to_geo.transform(t["x"], t["y"])
    fc = {"type": "FeatureCollection", "name": "terrain-only",
          "properties": {"model": "terrain only", "target": t, "eye_height_ft": cfg["model"]["eye_height_ft"],
                         "generated_utc": man["generated_utc"]},
          "features": feats}
    (webd / "terrain-only.geojson").write_text(json.dumps(fc, separators=(",", ":")))
    (webd / "analysis-area.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"name": "analysis area"}, "geometry": mapping(area_geo)},
            {"type": "Feature", "properties": {"name": "target", "label": t["label"], "z_ft": t["z"]},
             "geometry": {"type": "Point", "coordinates": [tlon, tlat]}}]}, separators=(",", ":")))
    cands = man["results"]["candidates"]
    (webd / "desk-candidates.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"label": c["label"], "status": c["status"],
                                           "terrain_only_result": c["terrain_only_result_at_eye"]},
         "geometry": {"type": "Point", "coordinates": list(to_geo.transform(c["x_ft"], c["y_ft"]))}}
        for c in cands.values()]}, separators=(",", ":")))
    import gzip
    raw = (webd / "terrain-only.geojson").read_bytes()
    report["geojson_bytes"] = len(raw)
    report["geojson_gzip_bytes"] = len(gzip.compress(raw, 9))
    base = man["results"]["baseline"]["summary"]
    frac = {CLASS_KEYS[k]: base[vs.CLASS_NAMES[k]] / base["cells"] for k in CLASS_KEYS}
    (webd / "terrain-only.meta.json").write_text(json.dumps({
        "synthetic": False, "class_area_fraction": frac,
        "source": {"slice1_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
                   "raster": raster.name, "raster_sha256": raster_sha,
                   "display_script_sha256": handoff.sha256(Path(__file__)),
                   "geojson_sha256": handoff.sha256(webd / "terrain-only.geojson"),
                   "analysis_area_sha256": handoff.sha256(webd / "analysis-area.geojson")},
        "text_summary": (f"In this {(a['xmax'] - a['xmin']) / 3280.84:.1f} km square, terrain alone permits a line of sight "
                         f"to the statue tip from {frac['visible']:.0%} of the area ({base['visible_fraction_land']:.0%} of land). "
                         "Because the target stands about 284 ft above a hilltop, terrain blocks the line mainly on the far "
                         "sides of ridges. Buildings would change this a great deal downtown."),
        "generated_utc": man["generated_utc"], "display_cell_ft": report["display_cell_ft"]}, indent=1))
    report["seconds"] = time.perf_counter() - t0

    if args.web_only:
        return

    # ---- static images
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    from matplotlib.patches import Patch

    with rasterio.open(d / "dem_6ft.tif") as ds:
        z6 = ds.read(1); ext = (ds.bounds.left, ds.bounds.right, ds.bounds.bottom, ds.bounds.top)
    hs = hillshade(z6, 6.0)
    water = np.load(d / "_water.npy")[::4, ::4][: z6.shape[0], : z6.shape[1]]
    cmap = ListedColormap([(0, 0, 0, 0), (0.92, 0.60, 0.10, 0.30), (0.18, 0.18, 0.42, 0.60),
                           (0.6, 0.6, 0.6, 0.6), (1, 1, 1, 0)])

    def panel(ax, c, title):
        ax.imshow(hs, cmap="gray", extent=ext, vmin=0, vmax=1)
        ax.imshow(c, cmap=cmap, vmin=0, vmax=4, extent=ext, interpolation="nearest")
        # Lakes drawn over the model so they stay recognisable (the model still covers them).
        ax.imshow(np.where(water, 1.0, np.nan), cmap=ListedColormap([(0.62, 0.77, 0.88, 0.72)]), extent=ext)
        ax.plot(t["x"], t["y"], marker="*", ms=14, mec="k", mfc="gold")
        for c_ in cands.values():
            ax.plot(c_["x_ft"], c_["y_ft"], "o", ms=6, mfc="white", mec="k")
        ax.set_title(title, fontsize=10); ax.set_xticks([]); ax.set_yticks([])

    fig, ax = plt.subplots(figsize=(10, 10))
    panel(ax, dcls, "Terrain-only line of sight to the Capitol statue tip (working target 1208.46 ft NAVD88)\n"
                    "eye 5.25 ft above bare ground; 2024 USGS 3DEP DEM; buildings and trees NOT included")
    ax.plot([a["xmin"] + 500, a["xmin"] + 500 + 3280.8], [a["ymin"] + 400] * 2, "k-", lw=3)
    ax.text(a["xmin"] + 500, a["ymin"] + 600, "1 km", fontsize=9)
    ax.annotate("N", xy=(a["xmax"] - 500, a["ymax"] - 400), xytext=(a["xmax"] - 500, a["ymax"] - 1300),
                arrowprops=dict(arrowstyle="->"), ha="center", fontsize=11)
    for key, c_ in cands.items():
        ax.text(c_["x_ft"] + 120, c_["y_ft"] + 120, c_["label"].split(" (")[0] + "\n(desk candidate, not checked)", fontsize=8,
                bbox=dict(fc="white", ec="none", alpha=0.7))
    ax.legend(handles=[Patch(fc=cmap(1), label="terrain permits line of sight (model)"),
                       Patch(fc=cmap(2), label="terrain blocks the line (model)"),
                       Patch(fc=cmap(3), label="unknown (missing input)"),
                       Patch(fc=(0.62, 0.77, 0.88), label="lake (hydro-flattened; model applies at water level)")],
              loc="lower right", fontsize=8, framealpha=0.9)
    fig.text(0.01, 0.005, "WISCRS Dane (EPSG:7599). Model only: not an observation. Shown on a 6 ft display grid "
                          "(majority of 1.5 ft cells).", fontsize=7)
    fig.tight_layout(); fig.savefig(d / "map_terrain_only.png", dpi=110); plt.close(fig)

    # Sensitivity small multiples
    panels = [("terrain_only_classes_1.5ft.tif", "baseline (statue tip, eye 5.25 ft, 1.5 ft grid)"),
              ("terrain_only_classes_target-46ft.tif", "target 46 ft lower (below cupola)"),
              ("terrain_only_classes_15ft.tif", "15 ft grid (averaged DEM)")]
    fig, axes = plt.subplots(1, 3, figsize=(15, 5.4))
    for ax, (fn, title) in zip(axes, panels):
        with rasterio.open(d / fn) as ds:
            c = ds.read(1)
        if abs(ds.transform.a) < 6.0:
            c = aggregate_majority(c, int(round(6.0 / abs(ds.transform.a))))
        panel(ax, nearest_to(c, hs.shape), title)
    fig.tight_layout(); fig.savefig(d / "sensitivity.png", dpi=90); plt.close(fig)

    # Candidate profiles
    prof = json.loads((d / "candidate_profiles.json").read_text())
    fig, axes = plt.subplots(len(prof), 1, figsize=(10, 3.2 * len(prof)))
    for ax, (k, p) in zip(np.atleast_1d(axes), prof.items()):
        dist = (1 - np.array(p["t"])) * p["distance_ft"]  # distance from the candidate
        ax.fill_between(dist, 820, p["terrain"], color="tan", lw=0)
        ax.plot(dist, p["line"], "C3-", lw=1, label="sight line (eye 5.25 ft to statue tip)")
        ax.set_xlabel("distance from candidate point (ft)"); ax.set_ylabel("ft NAVD88 (curvature-corrected)")
        c_ = cands[k]
        lowc = c_["low_clearance_stretches"]
        pinch = lowc["pinch_points_away_from_observer"]
        ax.axhline(0, alpha=0)  # keep limits
        ax.plot(dist, np.array(p["terrain"]) + lowc["threshold_ft"], ":", color="0.4", lw=1,
                label="2 m above bare ground (people, cars, fences are not in the model)")
        ax.set_title(f"{c_['label']}: {c_['terrain_only_result_at_eye']} — terrain only. "
                     f"Line under 2 m above bare ground: {'only within the first ' + format(lowc['stretches'][0]['to_ft'], '.0f') + ' ft of the point' if not pinch else str(len(pinch)) + ' pinch point(s) away from the point'}", fontsize=8)
        ax.set_ylim(820, 1230); ax.legend(fontsize=8, loc="upper left")
    fig.tight_layout(); fig.savefig(d / "profiles.png", dpi=90); plt.close(fig)

    (d / "vector_report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "polygons"}, indent=1))
    print({k: (v["polygons"], v["vertices"]) for k, v in report["polygons"].items()})


if __name__ == "__main__":
    main()
