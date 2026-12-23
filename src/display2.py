"""Display products and display-fidelity evaluation for the Slice 2 layers.

    scripts/in-container.sh python -I src/display2.py [--tiles]

Reads data/derived/slice2/ (from src/slice2.py) and writes:
  * web/data/surveyed-surface.geojson (+ .meta.json)  display polygons, 5 states
  * web/data/model-difference.geojson (+ .meta.json)  where the two models differ
  * data/derived/slice2/display_report.json  what each display option loses or costs
  * data/derived/slice2/*.png  overview maps, close-ups (native vs display) and profiles

The GeoTIFFs stay the source of record. Nothing here is published: web/data/ is
gitignored and the Pages build uses a synthetic fixture.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pyproj
import rasterio
import rasterio.features

sys.path.insert(0, str(Path(__file__).resolve().parent))
import display  # noqa: E402
import handoff  # noqa: E402
import viewshed as vs  # noqa: E402

SURF_KEYS = {vs.VISIBLE: "visible", vs.BLOCKED: "blocked", vs.INSIDE: "inside", vs.UNKNOWN: "unknown",
             vs.OUT_OF_RANGE: "out_of_range"}
SURF_PRIORITY = [vs.UNKNOWN, vs.VISIBLE, vs.BLOCKED, vs.INSIDE, vs.OUT_OF_RANGE]
DIFF_KEYS = {1: "both_visible", 2: "both_blocked", 3: "surface_blocks", 4: "surface_inside",
             5: "surface_allows", 6: "blocked_inside", 7: "unknown", 8: "out_of_range"}
# Ties: unknown first, then the change classes, then agreement.
DIFF_PRIORITY = [7, 5, 3, 4, 6, 1, 2, 8]
# A 1500 ft square downtown, west of the Capitol (WISCRS ft), for measuring finer display grids.
WINDOW = (819600.0, 482100.0, 821100.0, 483600.0)


def fidelity(cls, keys, priority, native, display_ft):
    """What a majority-aggregated display grid does to each class, measured at
    native resolution: how much of each class it keeps, and how much of each
    class lies in features narrower than the display cell."""
    f = int(round(display_ft / native))
    dcls = display.aggregate_majority(cls, f, priority)
    up = np.repeat(np.repeat(dcls, f, 0), f, 1)
    h, w = up.shape
    c = cls[:h, :w]
    out = {"display_cell_ft": native * f, "native_cells_changed_fraction": float((up != c).mean()), "classes": {}}
    for k, name in keys.items():
        m = c == k
        if not m.any():
            continue
        e = {"native_cells": int(m.sum()), "shown_as_itself": float((up[m] == k).mean())}
        if f > 1:
            nf = display.narrow_feature_stats(m, native, native * f)
            narrow = nf.pop("narrow_mask")
            e["in_features_narrower_than_display_cell"] = nf["narrow_fraction_of_class"]
            e["narrow_cells_shown_as_itself"] = float((up[narrow] == k).mean()) if narrow.any() else None
            e["native_shown_as"] = {keys[j]: float((up[m] == j).mean()) for j in keys if j != k and (up[m] == j).any()}
        out["classes"][name] = e
    return out, dcls


def vector_size(cls, tr, tol, to_geo, keys, labels):
    t0 = time.perf_counter()
    feats, stats = display.polygonize(cls, tr, tol, to_geo, keys=keys, labels=labels)
    raw = json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")).encode()
    return feats, {"polygons": sum(v["polygons"] for v in stats.values()),
                   "vertices": sum(v["vertices"] for v in stats.values()),
                   "geojson_bytes": len(raw), "geojson_gzip_bytes": len(gzip.compress(raw, 6)),
                   "seconds": time.perf_counter() - t0}


def raster_tiles(src: Path, work: Path, zooms: str) -> dict:
    """Measure an XYZ PNG tile pyramid of the class raster (nearest neighbour)."""
    out = work / "_tiles"
    if out.exists():
        shutil.rmtree(out)
    t0 = time.perf_counter()
    subprocess.run(["gdal2tiles", "--xyz", "-r", "near", "-z", zooms, "--processes=6", "-w", "none", "-q",
                    str(src), str(out)], check=True)
    files = [p for p in out.rglob("*.png")]
    per_zoom = {}
    for p in files:
        z = p.relative_to(out).parts[0]
        n, b = per_zoom.get(z, (0, 0))
        per_zoom[z] = (n + 1, b + p.stat().st_size)
    res = {"zooms": zooms, "tiles": len(files), "bytes": sum(p.stat().st_size for p in files),
           "per_zoom": {z: {"tiles": n, "bytes": b} for z, (n, b) in sorted(per_zoom.items(), key=lambda kv: int(kv[0]))},
           "seconds": time.perf_counter() - t0, "note": "RGBA PNG as written by gdal2tiles; a paletted PNG would be smaller"}
    shutil.rmtree(out)
    return res


INPUTS = ("surface_classes_1.5ft.tif", "difference_terrain_vs_surface_1.5ft.tif",
          "surface_obstruction_high_1.5ft.tif", "sightline_profiles.json")


def rgba_classes(src: Path, dst: Path, colours: dict):
    with rasterio.open(src) as d:
        c = d.read(1)
        prof = dict(d.profile, count=4, dtype="uint8", nodata=None)
    rgba = np.zeros((4,) + c.shape, np.uint8)
    for k, col in colours.items():
        m = c == k
        for i in range(4):
            rgba[i][m] = col[i]
    with rasterio.open(dst, "w", **prof) as o:
        o.write(rgba)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--derived", type=Path, default=Path("data/derived/slice2"))
    ap.add_argument("--slice1", type=Path, default=Path("data/derived/slice1"))
    ap.add_argument("--web", type=Path, default=Path("web/data"))
    ap.add_argument("--display-cell-ft", type=float, default=6.0)
    ap.add_argument("--simplify-ft", type=float, default=3.0)
    ap.add_argument("--tiles", action="store_true", help="also measure a raster tile pyramid (slow)")
    ap.add_argument("--figures-only", action="store_true", help="redraw figures; keep existing layers and report")
    args = ap.parse_args(argv)
    d, webd = args.derived, args.web
    webd.mkdir(parents=True, exist_ok=True)
    # Stale-read guard (#4): every file read below must be the current Slice 2 run's own output.
    man = handoff.read_manifest(d / "manifest.json")
    for fn in INPUTS:
        handoff.require_listed(d / "manifest.json", fn)
    handoff.require_slice1_artefact(d / "manifest.json", args.slice1 / "manifest.json", "water_mask")
    to_geo = pyproj.Transformer.from_crs(7599, 4326, always_xy=True)
    t0 = time.perf_counter()
    report = {"display_cell_ft": args.display_cell_ft, "simplify_tolerance_ft": args.simplify_ft, "layers": {}}

    diff_labels = {int(k): v for k, v in man["difference_codes"].items()}
    layers = {
        "surveyed-surface": ("surface_classes_1.5ft.tif", SURF_KEYS, SURF_PRIORITY, vs.SURFACE_CLASS_NAMES),
        "model-difference": ("difference_terrain_vs_surface_1.5ft.tif", DIFF_KEYS, DIFF_PRIORITY, diff_labels),
    }
    shown = {}
    if args.figures_only:
        for lid, (fn, keys, prio, labels) in layers.items():
            with rasterio.open(d / fn) as ds:
                f = int(round(args.display_cell_ft / abs(ds.transform.a)))
                shown[lid] = (display.aggregate_majority(ds.read(1), f, prio), f, None)
        figures(d, args.slice1, man, shown)
        return
    for lid, (fn, keys, prio, labels) in layers.items():
        with rasterio.open(d / fn) as ds:
            cls, tr = ds.read(1), ds.transform
        native = abs(tr.a)
        rep = {"source": fn}
        # Full area: only the display grid. Vectorizing the native grid of this layer over the
        # whole area did not finish in 11 minutes, so finer grids are measured on one window.
        fid, dcls = fidelity(cls, keys, prio, native, args.display_cell_ft)
        f = int(round(args.display_cell_ft / native))
        feats, size = vector_size(dcls, tr * tr.scale(f, f), args.simplify_ft, to_geo, keys, labels)
        rep[f"display_{args.display_cell_ft:g}ft_full_area"] = {**fid, **size}
        shown[lid] = (dcls, f, feats)
        win = rasterio.windows.from_bounds(*WINDOW, tr).round_offsets().round_lengths()
        wc = cls[int(win.row_off):int(win.row_off + win.height), int(win.col_off):int(win.col_off + win.width)]
        wtr = rasterio.windows.transform(win, tr)
        rep["window"] = {"bounds_ft": WINDOW, "area_fraction_of_study_area": wc.size / cls.size}
        for cell in (native, 3.0, args.display_cell_ft):
            g = int(round(cell / native))
            wd = display.aggregate_majority(wc, g, prio) if g > 1 else wc
            _, wsize = vector_size(wd, wtr * wtr.scale(g, g), args.simplify_ft if cell >= 6 else cell / 2,
                                   to_geo, keys, labels)
            wfid, _ = fidelity(wc, keys, prio, native, cell) if g > 1 else ({}, None)
            rep["window"][f"{cell:g}ft"] = {**wsize, **wfid}
        if args.tiles:
            colours = {k: (0, 0, 0, 0) for k in keys}
            colours.update({k: (255, 140, 0, 110) for k in keys if keys[k] in ("visible", "both_visible")})
            colours.update({k: (40, 40, 110, 140) for k in keys if keys[k] in ("blocked", "both_blocked", "surface_blocks")})
            rgba = d / f"_rgba_{lid}.tif"
            rgba_classes(d / fn, rgba, colours)
            rep["raster_tiles_z12_18"] = raster_tiles(rgba, d, "12-18")
            rgba.unlink()
        report["layers"][lid] = rep
        print(lid, json.dumps({k: (v.get("geojson_gzip_bytes"), v.get("native_cells_changed_fraction"))
                               for k, v in rep.items() if isinstance(v, dict)}), flush=True)

    # ---- web layers (local review only)
    t = man["slice1_config"]["target"]
    s = man["results"]["baseline"]["summary"]
    for lid, (dcls, f, feats) in shown.items():
        fc = {"type": "FeatureCollection", "name": lid,
              "properties": {"model": lid, "target": t, "generated_utc": man["generated_utc"]}, "features": feats}
        (webd / f"{lid}.geojson").write_text(json.dumps(fc, separators=(",", ":")))
    man_sha = hashlib.sha256((d / "manifest.json").read_bytes()).hexdigest()

    def source(name):
        """Version match: the analysis raster this layer was drawn from, as the Slice 2 manifest records it."""
        return {"slice2_manifest_sha256": man_sha, "raster": name, "raster_sha256": man["outputs"][name]["sha256"]}

    cells = s["cells"]
    sfrac = {SURF_KEYS[k]: s[vs.SURFACE_CLASS_NAMES[k]] / cells for k in SURF_KEYS}
    (webd / "surveyed-surface.meta.json").write_text(json.dumps({
        "synthetic": False, "class_area_fraction": sfrac, "generated_utc": man["generated_utc"],
        "display_cell_ft": args.display_cell_ft, "source": source("surface_classes_1.5ft.tif"),
        "text_summary": (f"Over the 2024 surveyed surface, a straight line from eye level on the ground to the statue tip "
                         f"clears every recorded object from {s['visible_fraction_land']:.0%} of land in this area "
                         f"(terrain alone: 97%). For {s['inside_fraction_land']:.0%} of land, eye level is inside the "
                         "surface (under a roof, a tree canopy or another object), so no ground-level line is computed. "
                         "Leaf-off trees are treated as solid, which overstates blocking where branches are sparse.")}, indent=1))
    dd = man["results"]["baseline"]["difference"]
    dfrac = {DIFF_KEYS[k]: dd[diff_labels[k]] / cells for k in DIFF_KEYS}
    (webd / "model-difference.meta.json").write_text(json.dumps({
        "synthetic": False, "class_area_fraction": dfrac, "generated_utc": man["generated_utc"],
        "display_cell_ft": args.display_cell_ft, "source": source("difference_terrain_vs_surface_1.5ft.tif"),
        "text_summary": (f"Where adding the surveyed surface changes the terrain-only answer. It blocks the line for "
                         f"{dfrac['surface_blocks']:.0%} of the area, and puts eye level inside the surface for "
                         f"{dfrac['surface_inside']:.0%}. Neither model has been checked against field observations.")},
        indent=1))
    report["seconds"] = time.perf_counter() - t0
    (d / "display_report.json").write_text(json.dumps(report, indent=2) + "\n")
    figures(d, args.slice1, man, shown)
    print(f"display done in {time.perf_counter() - t0:.0f} s")


# --- figures ----------------------------------------------------------------------------------

SURF_RGBA = {vs.VISIBLE: (0.92, 0.60, 0.10, 0.35), vs.BLOCKED: (0.18, 0.18, 0.42, 0.62),
             vs.UNKNOWN: (0.55, 0.55, 0.55, 0.8), vs.OUT_OF_RANGE: (1, 1, 1, 0), vs.INSIDE: (0.35, 0.55, 0.35, 0.55)}
DIFF_RGBA = {1: (0.92, 0.60, 0.10, 0.18), 2: (0.18, 0.18, 0.42, 0.35), 3: (0.80, 0.10, 0.35, 0.65),
             4: (0.35, 0.55, 0.35, 0.55), 5: (0.0, 0.8, 0.9, 1.0), 6: (0.25, 0.35, 0.25, 0.55),
             7: (0.55, 0.55, 0.55, 0.8), 8: (1, 1, 1, 0)}


def _rgba(cls, colours):
    out = np.zeros(cls.shape + (4,), np.float32)
    for k, c in colours.items():
        out[cls == k] = c
    return out


def figures(d, s1, man, shown):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    t = man["slice1_config"]["target"]
    a = man["slice1_config"]["area"]
    with rasterio.open(d / "surface_obstruction_high_1.5ft.tif") as ds:
        full = ds.read(1)
        h4, w4 = ds.height // 4, ds.width // 4
        surf = full[:h4 * 4, :w4 * 4].reshape(h4, 4, w4, 4).max(axis=(1, 3))
        del full
    surf = np.where(surf > 5000, np.nan, surf)
    hs = display.hillshade(np.nan_to_num(surf, nan=850.0), 6.0)
    ext = (a["xmin"], a["xmax"], a["ymin"], a["ymax"])
    water = np.load(s1 / "_water.npy")[::4, ::4][: hs.shape[0], : hs.shape[1]]
    lines = man["results"]["sightlines"]

    def base(ax, title):
        ax.imshow(hs, cmap="gray", extent=ext, vmin=0, vmax=1)
        ax.imshow(np.where(water, 1.0, np.nan), cmap=matplotlib.colors.ListedColormap([(0.62, 0.77, 0.88, 0.6)]), extent=ext)
        ax.plot(t["x"], t["y"], marker="*", ms=14, mec="k", mfc="gold")
        ax.set_title(title, fontsize=10); ax.set_xticks([]); ax.set_yticks([])

    for lid, colours, legend, fn in (
            ("surveyed-surface", SURF_RGBA,
             [(vs.VISIBLE, "surveyed surface permits line of sight"), (vs.BLOCKED, "surveyed surface blocks the line"),
              (vs.INSIDE, "eye level inside the surface (roof, canopy, vehicle)"), (vs.UNKNOWN, "unknown (no LiDAR return)")],
             "map_surveyed_surface.png"),
            ("model-difference", DIFF_RGBA,
             [(3, "terrain allows; surface blocks"), (4, "terrain allows; eye inside surface"),
              (1, "line of sight in both"), (2, "blocked in both"), (6, "terrain blocks; eye inside surface"),
              (5, "terrain blocks; surface allows (should not occur)"), (7, "unknown in either")],
             "map_model_difference.png")):
        dcls = shown[lid][0]
        fig, ax = plt.subplots(figsize=(10, 10))
        base(ax, {"surveyed-surface": "2024 surveyed surface (leaf-off; all objects opaque): line of sight to the statue tip\n"
                                      "eye 5.25 ft above bare ground; model only, nothing field-checked",
                  "model-difference": "Where the surveyed surface changes the terrain-only answer\nmodel comparison only; nothing field-checked"}[lid])
        ax.imshow(_rgba(display.nearest_to(dcls, hs.shape), colours), extent=ext, interpolation="nearest")
        for p in lines:
            ax.plot(p["x"], p["y"], "o", ms=4, mfc="white", mec="k")
        ax.legend(handles=[Patch(fc=colours[k][:3] + (max(colours[k][3], 0.5),), label=lbl) for k, lbl in legend],
                  loc="lower right", fontsize=8, framealpha=0.9)
        ax.plot([a["xmin"] + 500, a["xmin"] + 500 + 3280.8], [a["ymin"] + 400] * 2, "k-", lw=3)
        ax.text(a["xmin"] + 500, a["ymin"] + 600, "1 km", fontsize=9)
        fig.text(0.01, 0.005, "WISCRS Dane (EPSG:7599). Shown on a 6 ft display grid (majority of 1.5 ft cells). "
                              "White dots: representative sightline samples (not places to stand).", fontsize=7)
        fig.tight_layout(); fig.savefig(d / fn, dpi=110); plt.close(fig)

    # Close-ups: native 1.5 ft classes vs the 6 ft display, with the surface hillshade.
    picks = [p for p in lines if p["key"].startswith("State Street ~1000")][:1] + \
            [p for p in lines if p["key"] in ("Orton Park", "Law Park", "Library Mall")]
    half = 300.0
    with rasterio.open(d / "surface_classes_1.5ft.tif") as cs, rasterio.open(d / "surface_obstruction_high_1.5ft.tif") as ss:
        fig, axes = plt.subplots(len(picks), 3, figsize=(15, 5 * len(picks)))
        for row, p in zip(np.atleast_2d(axes), picks):
            win = rasterio.windows.from_bounds(p["x"] - half, p["y"] - half, p["x"] + half, p["y"] + half,
                                               cs.transform).round_offsets().round_lengths()
            c = cs.read(1, window=win)
            z = ss.read(1, window=win)
            hz = display.hillshade(np.where(z > 5000, np.nan, z), 1.5)
            r0, c0 = int(win.row_off), int(win.col_off)
            dc, f, _ = shown["surveyed-surface"]
            up = np.repeat(np.repeat(dc, f, 0), f, 1)[r0:r0 + c.shape[0], c0:c0 + c.shape[1]]
            e = (p["x"] - half, p["x"] + half, p["y"] - half, p["y"] + half)
            for ax, img, title in ((row[0], c, f"{p['key']}: native 1.5 ft classes"),
                                   (row[1], up, f"6 ft display grid (what the map shows)"),
                                   (row[2], None, "cells the display changes (red)")):
                ax.imshow(hz, cmap="gray", extent=e, vmin=0, vmax=1)
                if img is not None:
                    ax.imshow(_rgba(img, SURF_RGBA), extent=e, interpolation="nearest")
                else:
                    ax.imshow(np.where(up != c, 1.0, np.nan), cmap=matplotlib.colors.ListedColormap([(0.85, 0.1, 0.1, 0.8)]),
                              extent=e, interpolation="nearest")
                ax.plot(p["x"], p["y"], "o", ms=6, mfc="white", mec="k")
                ax.set_title(title, fontsize=9); ax.set_xticks([]); ax.set_yticks([])
            row[2].set_xlabel(f"{(up != c).mean():.1%} of cells changed; 600 ft square", fontsize=8)
        fig.tight_layout(); fig.savefig(d / "closeups_native_vs_display.png", dpi=80); plt.close(fig)

    # Sightline profiles.
    prof = json.loads((d / "sightline_profiles.json").read_text())
    n = len(lines)
    fig, axes = plt.subplots((n + 1) // 2, 2, figsize=(16, 2.6 * ((n + 1) // 2)))
    for ax, p in zip(axes.ravel(), lines):
        pr = prof[p["key"]]
        x = pr["distance_ft"] - np.array(pr["dist_from_target"])  # distance from the observer
        ax.fill_between(x, 820, pr["surface"], color="0.55", lw=0, label="surveyed surface (nearest cell)")
        ax.fill_between(x, 820, pr["ground"], color="tan", lw=0, label="bare ground")
        ax.plot(x, pr["line"], "C3-", lw=0.8, label="line: eye 5.25 ft to statue tip")
        lo = min(np.nanmin(pr["ground"]), np.nanmin(pr["line"])) - 10
        ax.set_ylim(lo, 1215); ax.set_xlim(0, pr["distance_ft"])
        flag = "; ".join(f.split(":")[0] for f in p["flags"])
        ax.set_title(f"{p['key']} [{p['group']}]: surface {p['surveyed_surface']} | terrain {p['terrain_only']}"
                     + (f"\n{flag}" if flag else ""), fontsize=7)
        ax.tick_params(labelsize=6)
    axes.ravel()[0].legend(fontsize=6, loc="upper left")
    for ax in axes.ravel()[n:]:
        ax.axis("off")
    fig.text(0.01, 0.002, "x: distance from the sample point (ft). y: ft NAVD88, curvature-corrected. Street samples are "
                          "centrelines, not standing places. Model only.", fontsize=7)
    fig.tight_layout(); fig.savefig(d / "sightline_profiles.png", dpi=80); plt.close(fig)


if __name__ == "__main__":
    main()
