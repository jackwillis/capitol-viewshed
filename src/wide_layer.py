"""Experimental wide-area layer (#13): the multi-scale statue-tip search beyond the analysis area, as tiles.

Draws saved results of `src/wide_screen.py`; computes no lines. The broad screen samples one lattice point
every K blocks, and each such point is drawn over its own K x K-block cell (centred on it), so the map
shows a sample, not a dense result. The 6 ft patches draw every point, and replace the screen's
cells where they overlap. Uses the strip's class set and colours (`strip_tip`).

Outputs, for one immutable version, in data/derived/wide_area/layer/<version>/data/:

* `tiles/wide-tip/{z}/{x}/{y}.png` (z12-18), transparent where nothing was computed;
* `wide-tip-coverage.geojson`: the edge of what was computed, one feature per scale (screen, patches);
* `wide-tip.meta.json`: model, sources, counts per scale and distance, checks, run, limitations, version.

Run: scripts/in-container.sh python -I src/wide_layer.py build --version wide-1
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import landmark_snapshot as LS  # noqa: E402
import strip_layer as SL        # noqa: E402

ROOT = LS.ROOT
WIDE = ROOT / "data/derived/wide_area"
LAYER = "wide-tip"
CLASS_SET = SL.CLASS_SET
CODE = ("src/wide_screen.py", "src/corridor_strip.py", "src/corridor_run.py", "src/corridor_pilot.py",
        "src/solid_column.py", "src/landmark_extent.py")


def classes(terrain, surface):
    """strip_layer.classes, except that a point without elevation data on its line is left out (not
    computed) rather than refused; the count is recorded."""
    bad = (terrain == 7) | (surface == 7)
    return SL.classes(terrain[~bad], surface[~bad]), ~bad


class Grid(SL.Grid):
    def __init__(self, shape_origin, a):
        self.br0, self.bc0 = shape_origin
        self.a = a


def paint(npzs):
    """A dense block grid: screen points as K x K cells (centred), then patches at 6 ft on top."""
    items = []
    for p, k in npzs:
        d = np.load(p)
        cls, ok = classes(d["terrain"], d["surface"])
        items.append((k, d["R"][ok] // 4, d["C"][ok] // 4, cls, int((~ok).sum()), d))
    lo_r = min(int(br.min()) - k for k, br, *_ in items); hi_r = max(int(br.max()) + k for k, br, *_ in items)
    lo_c = min(int(bc.min()) - k for k, _, bc, *_ in items); hi_c = max(int(bc.max()) + k for k, _, bc, *_ in items)
    a = np.zeros((hi_r - lo_r + 1, hi_c - lo_c + 1), np.uint8)
    scale = np.zeros_like(a)
    for k, br, bc, cls, _, _ in sorted(items, key=lambda t: -t[0]):     # coarse first, fine on top
        h = k // 2
        for dr in range(k):
            for dc in range(k):
                rr, cc = br - h + dr - lo_r, bc - h + dc - lo_c
                a[rr, cc] = cls
                scale[rr, cc] = 1 if k > 1 else 2
    # The analysis area is drawn by the atlas: leave it transparent here.
    BR, BC = np.mgrid[lo_r:hi_r + 1, lo_c:hi_c + 1]
    inside = (BR >= 0) & (BR < 1875) & (BC >= 0) & (BC < 1875)
    a[inside] = 0
    scale[inside] = 0
    return Grid((lo_r, lo_c), a), Grid((lo_r, lo_c), scale), items


def render(grid, pal, out):
    SL.LAYER, old = LAYER, SL.LAYER
    try:
        return SL.render(grid, pal, out)
    finally:
        SL.LAYER = old


def coverage(scale, tolerance_ft=6.0):
    import shapely
    from affine import Affine
    from pyproj import Transformer
    from rasterio.features import shapes
    from shapely.geometry import mapping, shape
    side = LS.BLOCK * LS.CELL
    x0, _, _, y1 = scale.bounds_xy()
    tr = Affine(side, 0, x0, 0, -side, y1)
    to = Transformer.from_crs("EPSG:7599", "EPSG:4326", always_xy=True)
    label = {1: ("screen", "broad screen: one sampled point drawn over its cell"),
             2: ("patch-6ft", "6 ft patch: every lattice point computed")}
    feats = []
    for v, (key, text) in label.items():
        m = (scale.a == v).astype(np.uint8)
        if not m.any():
            continue
        geoms = [shape(g) for g, _ in shapes(m, mask=m.astype(bool), transform=tr)]
        g = shapely.union_all(geoms).simplify(tolerance_ft, preserve_topology=True)
        g = shapely.transform(g, lambda c: np.column_stack(to.transform(c[:, 0], c[:, 1])))
        g = shapely.set_precision(g, 1e-7)
        feats.append({"type": "Feature", "properties": {"scale": key, "label": text, "cells": int(m.sum())},
                      "geometry": mapping(g)})
    return {"type": "FeatureCollection", "name": "Wide-area search: computed area (boundary simplified by 6 ft)",
            "features": feats}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def build(version, screens, patches, registry_path=ROOT / "web/layers.json", commit=None):
    out = WIDE / "layer" / version
    if out.exists():
        raise SystemExit(f"{out} exists: versions are immutable, choose a new one")
    npzs = []
    recs = {}
    for name in screens + patches:
        r = json.loads((WIDE / f"{name}.json").read_text())
        k = int(r["spacing_ft"] // 6)
        npzs.append((WIDE / f"{name}.npz", k))
        recs[name] = r
    grid, scale, items = paint(npzs)
    reg = json.loads(Path(registry_path).read_text())
    pal = SL.palette(reg["classSets"][CLASS_SET])
    tmp = out.with_name(out.name + ".partial")
    data = tmp / "data"
    data.mkdir(parents=True)
    inv = render(grid, pal, data)
    cov = coverage(scale)
    (data / f"{LAYER}-coverage.geojson").write_text(json.dumps(cov, separators=(",", ":")) + "\n")
    names = {v: k for k, v in SL.CLASS_INDEX.items()}
    per = {}
    for (p, k), (_, _, _, cls, dropped, d) in zip(npzs, items):
        ok = ~((d["terrain"] == 7) | (d["surface"] == 7))
        dist = d["dist"][ok]
        bands = {}
        for lo in range(0, int(dist.max()) + 2000, 2000):
            s = (dist >= lo) & (dist < lo + 2000)
            if s.any():
                bands[f"{lo}-{lo + 2000}"] = {names[i]: int((cls[s] == i).sum()) for i in SL.CLASS_INDEX.values()}
        per[Path(p).stem] = {"spacing_ft": 6 * k, "points": int(ok.sum()), "left_out_no_elevation_data": dropped,
                             "counts": {names[i]: int((cls == i).sum()) for i in SL.CLASS_INDEX.values()},
                             "by_distance_ft": bands, "record": recs[Path(p).stem], "npz_sha256": sha(p)}
    import corridor_pilot as CP
    cfg, tgt, ax = CP.capitol()
    plan = json.loads((WIDE / "plan.json").read_text())
    fetch = json.loads((WIDE / "fetch.json").read_text())
    meta = {
        "schema": 1, "synthetic": False, "research_only": True, "layer": LAYER, "version": version,
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "title": "Wide-area search: line to the statue tip, beyond the analysis area (experimental)",
        "statement": ("A model of the line from eye height to the statue tip through the April 2024 leaf-off survey, "
                      "with every surveyed return treated as a solid column. Outside the analysis area the surface is "
                      "the vendor's coarser 3 ft raster, which in a matched test hid the tip at 14% of points where the "
                      "1.5 ft model showed it and almost never showed it where the 1.5 ft model did not. Not a claim "
                      "about what anyone can see; no point is a recommended, accessible or safe place to stand."),
        "target": {"name": "statue tip", "x": tgt[0], "y": tgt[1], "z_ft_navd88": tgt[2], "crs": "EPSG:7599"},
        "scales": per,
        "observers": {"count": int(sum(v["points"] for v in per.values())),
                      "lattice": "fixed 6 ft lattice (block corners), the landmark layers' lattice",
                      "display": "screen points drawn over their own sample cell, centred; 6 ft patches drawn per point on top"},
        "surfaces": {
            "terrain": "1.5 ft bare-earth DEM tiles of the 2024 delivery",
            "outside_original_analysis_area": "vendor 3 ft maximum-surface-height raster (MSHR); gaps filled and gaps empty",
            "inside_original_analysis_area": "Slice 2 1.5 ft surface, along the end of every line",
            "capitol": "Slice 2 within 120 ft of the dome axis, capped at the statue tip",
            "tiles": {"planned": len(plan["tiles"]), "radius_ft": plan["radius_ft"],
                      "dem_ok": sum(1 for k, v in fetch.items() if k.startswith("dem/") and v.get("status") == "ok"),
                      "mshr_ok": sum(1 for k, v in fetch.items() if k.startswith("mshr/") and v.get("status") == "ok"),
                      "not_available": sorted(k for k, v in fetch.items() if v.get("status") != "ok")},
        },
        "classes": {"rule": SL.__dict__["classes"].__doc__, "set": CLASS_SET},
        "display": {"zooms": "12-18", "per_zoom": inv,
                    "sampling": "each map pixel shows the cell under its centre; uncomputed pixels are transparent"},
        "checks": {"sectors": "lines run in bearing sectors, each with every tile its lines cross loaded",
                   "gaps_empty_never_above_gaps_filled": "checked per loaded tile",
                   "missing_data": "a line crossing a missing tile or DEM nodata is left out, never shown as hidden"},
        "run": {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": commit,
                "code_sha256": {f: sha(ROOT / f) for f in CODE}},
        "inputs": {"plan_sha256": sha(WIDE / "plan.json"), "fetch_sha256": sha(WIDE / "fetch.json"),
                   **{f"{k}_npz_sha256": v["npz_sha256"] for k, v in per.items()}},
        "limitations": [
            "A sample: the broad screen computes one point per cell and draws it over the whole cell.",
            "The 3 ft vendor surface hides more than the 1.5 ft one; 'unknown' is under-reported on it.",
            "Leaf-off solid columns: bare branches block like walls.",
            "One target point, the statue tip; the dome below it is not modelled here.",
            "The survey moment (15-16 April 2024).",
            "No point has been visited or checked.",
        ],
    }
    (data / f"{LAYER}.meta.json").write_text(json.dumps(meta, indent=1, default=float) + "\n")
    tmp.rename(out)
    return out, meta


def check(version_dir, registry, require, synthetic=False):
    """Refuse a wide layer whose files, metadata or tile colours do not match the viewer."""
    from PIL import Image
    data = Path(version_dir) / "data"
    meta = json.loads((data / f"{LAYER}.meta.json").read_text())
    require(meta.get("layer") == LAYER and meta.get("research_only") is True and meta.get("synthetic") is synthetic,
            "Wide-area metadata does not describe an experimental research layer")
    ov = [o for o in registry["overlays"] if o["id"] == LAYER]
    require(len(ov) == 1 and ov[0]["status"] == "available" and ov[0]["classes"] == CLASS_SET
            and ov[0]["experimental"] is True and ov[0]["default"] is False, "Viewer registry has no wide-area overlay")
    require(ov[0]["tiles"] == f"data/tiles/{LAYER}/{{z}}/{{x}}/{{y}}.png" and ov[0]["meta"] == f"data/{LAYER}.meta.json"
            and ov[0]["data"] == f"data/{LAYER}-coverage.geojson", "Wide-area overlay paths differ from the layer's files")
    names = {p.relative_to(data).as_posix() for p in data.rglob("*") if p.is_file()}
    tiles = {n for n in names if n.startswith(f"tiles/{LAYER}/")}
    require(names - tiles == {f"{LAYER}.meta.json", f"{LAYER}-coverage.geojson"}, "Unexpected wide-area files")
    got = {}
    for n in tiles:
        got[n.split("/")[2]] = got.get(n.split("/")[2], 0) + 1
    require(got == {z: v["tiles"] for z, v in meta["display"]["per_zoom"].items()} and set(got) == {str(z) for z in LS.ZOOMS},
            "Wide-area tiles do not match their inventory")
    allowed = set(SL.palette(registry["classSets"][CLASS_SET])[:len(SL.CLASS_INDEX) + 1])
    seen = set()
    for n in sorted(tiles):
        b = (data / n).read_bytes()
        h = hashlib.sha256(b).digest()
        if h in seen:
            continue
        seen.add(h)
        px = np.asarray(Image.open(io.BytesIO(b)).convert("RGBA")).reshape(-1, 4)
        cols = {c if c[3] else (0, 0, 0, 0) for c in (tuple(int(v) for v in q) for q in np.unique(px, axis=0))}
        require(cols <= allowed, f"Wide-area tile colours not in the viewer's legend: {n}")
    return meta


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("stage", choices=["build", "build-dome"])
    ap.add_argument("--keys", default="")
    ap.add_argument("--version", required=True)
    ap.add_argument("--screens", default="")
    ap.add_argument("--patches", default="")
    ap.add_argument("--commit")
    a = ap.parse_args()
    if a.stage == "build-dome":
        out, meta = build_dome(a.version, [k for k in a.keys.split(",") if k], commit=a.commit)
        print(f"built {out}: {meta['observers']['count']} points; tiles {sum(v['tiles'] for v in meta['display']['per_zoom'].values())}")
        return
    out, meta = build(a.version, [s for s in a.screens.split(",") if s], [p for p in a.patches.split(",") if p],
                      commit=a.commit)
    print(f"built {out}: {meta['observers']['count']} points; tiles {sum(v['tiles'] for v in meta['display']['per_zoom'].values())}")


# --- The deep scale: dome extent windows beyond the analysis area (src/wide_dome.py) -------------

DOME_LAYER = "wide-dome"
DOME_CLASS_SET = "landmark_fraction"
DOME_DIR = WIDE / "dome"


def dome_classes(m):
    """landmark_snapshot's display classes for the share of the dome group visible (its bins and order)."""
    import landmark_batch as B
    import landmark_extent as L
    G = B.GROUPS.index(L.DOME_GROUP)
    ev = m["status"] == 0
    ref, vis, vr = m["ref_deg2"][:, G], m["vis_deg2"][:, G], m["vis_rays"][:, G]
    frac = np.where(ref > 0, vis / np.where(ref > 0, ref, 1), 0)
    hidden = ev & (ref > 0) & ((frac < 0.01) | (vr < 3))
    meas = ev & (ref > 0) & ~hidden
    bins = LS.LAYERS["landmark-dome-fraction"][1]
    out = np.zeros(ev.shape, np.uint8)
    out[meas] = (1 + np.digitize(frac[meas], bins[1:])).astype(np.uint8)
    out[hidden] = LS.CLASS_INDEX["blocked"]
    out[ev & ~(ref > 0)] = LS.CLASS_INDEX["not_in_view"]
    out[m["status"] == 1] = LS.CLASS_INDEX["inside"]
    out[ev & (m["tip"] == 3)] = LS.CLASS_INDEX["unknown"]
    if (out == 0).any():
        raise SystemExit("dome observers without a display class")
    return out, frac, vis


def build_dome(version, keys, registry_path=ROOT / "web/layers.json", commit=None):
    out = WIDE / "layer" / version
    if out.exists():
        raise SystemExit(f"{out} exists: versions are immutable, choose a new one")
    Rs, Cs, Vs, Fs, per = [], [], [], [], {}
    names = {v: k for k, v in LS.CLASS_INDEX.items()}
    for k in keys:
        d = DOME_DIR / k
        m = dict(np.load(d / "result.npz"))
        rec = json.loads((d / "record.json").read_text())
        if not rec["sample_vs_reference"]["identical"]:
            raise SystemExit(f"{k}: sample not identical to the reference engine")
        cls, frac, vis = dome_classes(m)
        Rs.append(m["R"]); Cs.append(m["C"]); Vs.append(cls); Fs.append(np.asarray(frac, float))
        meas = cls <= 4
        per[k] = {"bounds": rec["bounds"], "observers": int(cls.size),
                  "counts": {names[i]: int((cls == i).sum()) for i in sorted(set(LS.CLASS_INDEX.values()) - {LS.CLASS_INDEX["pending"]})},
                  "measured_on_water": int((meas & m["water"]).sum()),
                  "fraction_median_measured": float(np.median(frac[meas])) if meas.any() else None,
                  "visible_deg2_median_measured": float(np.median(vis[meas])) if meas.any() else None,
                  "sample_vs_reference": rec["sample_vs_reference"], "tip_patch": rec["patch"],
                  "full_s": rec["full_s"], "workers": rec["workers"], "result_sha256": sha(d / "result.npz")}
    # Overlapping windows: the shared points were computed twice, with different read rectangles; they must
    # agree exactly (class and share), and are then drawn once.
    seen, overlaps = {}, {}
    keep = []
    for k, R_, C_, V_, F_ in zip(keys, Rs, Cs, Vs, Fs):
        sel = np.ones(R_.size, bool)
        for i, rc in enumerate(zip(R_.tolist(), C_.tolist())):
            if rc in seen:
                k0, v0, f0 = seen[rc]
                if v0 != V_[i] or not (f0 == F_[i] or (np.isnan(f0) and np.isnan(F_[i]))):
                    raise SystemExit(f"deep windows {k0} and {k} disagree at block {rc}")
                overlaps[f"{k0}/{k}"] = overlaps.get(f"{k0}/{k}", 0) + 1
                sel[i] = False
            else:
                seen[rc] = (k, V_[i], F_[i])
        keep.append(sel)
    R = np.concatenate([a[s_] for a, s_ in zip(Rs, keep)])
    C = np.concatenate([a[s_] for a, s_ in zip(Cs, keep)])
    V = np.concatenate([a[s_] for a, s_ in zip(Vs, keep)])
    if ((R >= 0) & (R < 7500) & (C >= 0) & (C < 7500)).any():
        raise SystemExit("a deep window lies in the analysis area")
    grid = SL.Grid(R, C, V)
    reg = json.loads(Path(registry_path).read_text())
    pal = LS.palette(reg["classSets"][DOME_CLASS_SET])
    tmp = out.with_name(out.name + ".partial")
    data = tmp / "data"
    data.mkdir(parents=True)
    SL.LAYER, old = DOME_LAYER, SL.LAYER
    try:
        inv = SL.render(grid, pal, data)
    finally:
        SL.LAYER = old
    scale = SL.Grid(R, C, np.full(R.shape, 2, np.uint8))
    cov = coverage(scale)
    cov["name"] = "Dome extent beyond the analysis area: computed windows (boundary simplified by 6 ft)"
    for f in cov["features"]:
        f["properties"].update(scale="dome-6ft", label="dome extent, every 6 ft lattice point computed")
    (data / f"{DOME_LAYER}-coverage.geojson").write_text(json.dumps(cov, separators=(",", ":")) + "\n")
    import corridor_pilot as CP
    _, tgt, ax = CP.capitol()
    meta = {
        "schema": 1, "synthetic": False, "research_only": True, "layer": DOME_LAYER, "version": version,
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "title": "Dome extent beyond the analysis area: share of the dome visible (experimental)",
        "statement": ("The landmark layers' measurement (how much of the dome group's outline is not hidden) at "
                      "chosen windows miles from the Capitol, on the vendor's coarser 3 ft surface outside the "
                      "analysis area. In a matched test that surface lost 21% of the points the 1.5 ft model "
                      "measured and showed 14 points less of the dome where both measured; it never showed the dome "
                      "where the 1.5 ft model hid it. Not a claim about what anyone can see."),
        "windows": per, "observers": {"count": int(R.size), "lattice": "fixed 6 ft lattice (block corners)"},
        "overlaps_identical": overlaps,
        "model": "landmark_batch engine shared-chords, unchanged; surface: wide-area mosaic (src/wide_dome.py)",
        "classes": {"set": DOME_CLASS_SET, "bins": list(LS.LAYERS["landmark-dome-fraction"][1]),
                    "rule": "as the landmark layers: eye inside; unknown where the tip line is unknown; not in view; blocked; share bins"},
        "display": {"zooms": "12-18", "per_zoom": inv},
        "checks": {"inside_area_equivalence": "WidePrepared gives the batch runner's arrays inside the analysis area (east_main)",
                   "sample_vs_reference": "each window's 1-in-5 sample identical to the serial reference engine"},
        "run": {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": commit,
                "code_sha256": {f: sha(ROOT / f) for f in CODE + ("src/wide_dome.py", "src/landmark_batch.py", "src/landmark_fast.py")}},
        "inputs": {"plan_sha256": sha(WIDE / "plan.json"), "fetch_sha256": sha(WIDE / "fetch.json"),
                   **{f"{k}_result_sha256": v["result_sha256"] for k, v in per.items()}},
        "limitations": [
            "The 3 ft vendor surface hides more than the 1.5 ft one; read hidden points as uncertain.",
            "Leaf-off solid columns: bare branches block like walls.",
            "Far from the Capitol the dome is small: a high share can still be a tiny object.",
            "The survey moment (15-16 April 2024).",
            "No point has been visited or checked.",
        ],
    }
    (data / f"{DOME_LAYER}.meta.json").write_text(json.dumps(meta, indent=1, default=float) + "\n")
    tmp.rename(out)
    return out, meta


def check_dome(version_dir, registry, require, synthetic=False):
    from PIL import Image
    data = Path(version_dir) / "data"
    meta = json.loads((data / f"{DOME_LAYER}.meta.json").read_text())
    require(meta.get("layer") == DOME_LAYER and meta.get("research_only") is True and meta.get("synthetic") is synthetic,
            "Wide dome metadata does not describe an experimental research layer")
    ov = [o for o in registry["overlays"] if o["id"] == DOME_LAYER]
    require(len(ov) == 1 and ov[0]["status"] == "available" and ov[0]["classes"] == DOME_CLASS_SET
            and ov[0]["experimental"] is True and ov[0]["default"] is False, "Viewer registry has no wide dome overlay")
    require(ov[0]["tiles"] == f"data/tiles/{DOME_LAYER}/{{z}}/{{x}}/{{y}}.png" and ov[0]["meta"] == f"data/{DOME_LAYER}.meta.json"
            and ov[0]["data"] == f"data/{DOME_LAYER}-coverage.geojson", "Wide dome overlay paths differ from the layer's files")
    names = {p.relative_to(data).as_posix() for p in data.rglob("*") if p.is_file()}
    tiles = {n for n in names if n.startswith(f"tiles/{DOME_LAYER}/")}
    require(names - tiles == {f"{DOME_LAYER}.meta.json", f"{DOME_LAYER}-coverage.geojson"}, "Unexpected wide dome files")
    got = {}
    for n in tiles:
        got[n.split("/")[2]] = got.get(n.split("/")[2], 0) + 1
    require(got == {z: v["tiles"] for z, v in meta["display"]["per_zoom"].items()} and set(got) == {str(z) for z in LS.ZOOMS},
            "Wide dome tiles do not match their inventory")
    allowed = set(LS.palette(registry["classSets"][DOME_CLASS_SET])[:len(LS.CLASS_INDEX) + 1])
    seen = set()
    for n in sorted(tiles):
        b = (data / n).read_bytes()
        h = hashlib.sha256(b).digest()
        if h in seen:
            continue
        seen.add(h)
        px = np.asarray(Image.open(io.BytesIO(b)).convert("RGBA")).reshape(-1, 4)
        cols = {c if c[3] else (0, 0, 0, 0) for c in (tuple(int(v) for v in q) for q in np.unique(px, axis=0))}
        require(cols <= allowed, f"Wide dome tile colours not in the viewer's legend: {n}")
    return meta


if __name__ == "__main__":
    main()
