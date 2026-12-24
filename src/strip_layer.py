"""Experimental strip layer (#13): the saved US 151 / East Washington Avenue strip as display tiles.

The strip run (`src/corridor_strip.py`) tested the line from every 6 ft lattice point within
100 ft of the US 151 centre lines, 4,000 to 31,000 ft from the dome, to the statue tip. This
module draws that saved result; it computes no lines. Outputs, for one immutable version:

* `data/tiles/strip-us151/{z}/{x}/{y}.png` (z12-18): one colour per computed lattice point, by
  class; transparent where nothing was computed, so the analysis-area veil stays there.
* `data/strip-us151-coverage.geojson`: the boundary of the computed points, split by which
  surveyed surface lies under the observer (1.5 ft Slice 2 inside the original analysis area,
  the vendor's 3 ft MSHR outside it).
* `data/strip-us151.meta.json`: model, sources and their hashes, target, resolution, counts,
  checks, performance, limitations and the version.

Run: scripts/in-container.sh python -I src/strip_layer.py build --version strip-1
Writes data/derived/corridor_strip/layer/<version>/ (gitignored, #8).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import landmark_snapshot as LS  # noqa: E402

ROOT = LS.ROOT
STRIP = ROOT / "data/derived/corridor_strip"
LAYER = "strip-us151"
CLASS_SET = "strip_tip"
# Palette index per class; 0 = transparent (not computed).
CLASS_INDEX = {"visible": 1, "surface_blocks": 2, "terrain_blocks": 3, "inside": 4, "unknown": 5}
# Saved codes (corridor_strip.STATES): 1 visible, 2 blocked, 3 unknown (gap scenarios disagree),
# 5 eye inside, 6 unknown (missing obstruction data on a clear line), 7 no elevation data.
RUN_COMMIT = "aeb4330"      # HEAD when the full strip ran (its code is unchanged since 8ea5246)
CODE = ("src/corridor_strip.py", "src/corridor_run.py", "src/corridor_pilot.py", "src/solid_column.py",
        "src/landmark_extent.py")


def classes(terrain: np.ndarray, surface: np.ndarray) -> np.ndarray:
    """Display class per observer, with the atlas joint layer's precedence (inside, then unknown)."""
    t, s = terrain.astype(int), surface.astype(int)
    if (t == 7).any() or (s == 7).any():
        raise SystemExit("observers without elevation data: no class is defined for them")
    if ((t == 2) & (s == 1)).any():
        raise SystemExit("terrain blocks but the surface (which includes terrain) is clear: inconsistent")
    out = np.zeros(t.shape, np.uint8)
    out[(t == 1) & (s == 1)] = CLASS_INDEX["visible"]
    out[(t == 1) & (s == 2)] = CLASS_INDEX["surface_blocks"]
    out[(t == 2) & (s == 2)] = CLASS_INDEX["terrain_blocks"]
    out[s == 5] = CLASS_INDEX["inside"]
    out[(s == 3) | (s == 6)] = CLASS_INDEX["unknown"]
    if (out == 0).any():
        raise SystemExit(f"{int((out == 0).sum())} observers have no display class")
    return out


def palette(class_set: dict) -> list:
    pal = [(0, 0, 0, 0)] * 256
    for key, idx in CLASS_INDEX.items():
        h = class_set[key]["fill"].lstrip("#")
        pal[idx] = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (int(round(255 * class_set[key]["opacity"])),)
    return pal


def in_study(x, y):
    s = LS.STUDY
    return (x >= s[0]) & (x < s[2]) & (y > s[1]) & (y <= s[3])


class Grid:
    """Dense block grid over the strip's bounding box (0 = not computed)."""

    def __init__(self, R, C, values):
        BR, BC = R // LS.BLOCK, C // LS.BLOCK
        self.br0, self.bc0 = int(BR.min()), int(BC.min())
        self.a = np.zeros((int(BR.max()) - self.br0 + 1, int(BC.max()) - self.bc0 + 1), np.uint8)
        self.a[BR - self.br0, BC - self.bc0] = values

    def at(self, x, y):
        BR = (np.floor((LS.Y0 - y) / LS.CELL).astype(np.int64) // LS.BLOCK) - self.br0
        BC = (np.floor((x - LS.X0) / LS.CELL).astype(np.int64) // LS.BLOCK) - self.bc0
        ok = (BR >= 0) & (BR < self.a.shape[0]) & (BC >= 0) & (BC < self.a.shape[1])
        out = np.zeros(x.shape, np.uint8)
        out[ok] = self.a[BR[ok], BC[ok]]
        return out

    def bounds_xy(self):
        x0 = LS.X0 + self.bc0 * LS.BLOCK * LS.CELL
        y1 = LS.Y0 - self.br0 * LS.BLOCK * LS.CELL
        return x0, y1 - self.a.shape[0] * LS.BLOCK * LS.CELL, x0 + self.a.shape[1] * LS.BLOCK * LS.CELL, y1


def render(grid: Grid, pal: list, out: Path) -> dict:
    """Tiles at z12-18 wherever a computed point falls on a pixel centre (point sampling, as the
    landmark layers are drawn)."""
    from pyproj import Transformer
    to3857 = Transformer.from_crs("EPSG:7599", "EPSG:3857", always_xy=True)
    to7599 = Transformer.from_crs("EPSG:3857", "EPSG:7599", always_xy=True)
    xa, ya, xb, yb = grid.bounds_xy()
    gx, gy = np.meshgrid(np.linspace(xa, xb, 40), np.linspace(ya, yb, 40))
    mx, my = to3857.transform(gx.ravel(), gy.ravel())
    inv, seen = {}, {}
    for z in LS.ZOOMS:
        n = 2 ** z
        fx = lambda m: (m + LS.ORIGIN) / (2 * LS.ORIGIN) * n            # noqa: E731
        fy = lambda m: (LS.ORIGIN - m) / (2 * LS.ORIGIN) * n            # noqa: E731
        res = 2 * LS.ORIGIN / n / 256
        e = inv.setdefault(str(z), {"tiles": 0, "bytes": 0})
        for tx in range(int(fx(min(mx))), int(fx(max(mx))) + 1):
            for ty in range(int(fy(max(my))), int(fy(min(my))) + 1):
                px = -LS.ORIGIN + (tx * 256 + np.arange(256) + 0.5) * res
                py = LS.ORIGIN - (ty * 256 + np.arange(256) + 0.5) * res
                MX, MY = np.meshgrid(px, py)
                x, y = to7599.transform(MX.ravel(), MY.ravel())
                img = grid.at(np.asarray(x), np.asarray(y)).reshape(256, 256)
                if not img.any():
                    continue
                key = img.tobytes()
                data = seen.get(key) or LS.png(img, pal)
                seen[key] = data
                p = out / "tiles" / LAYER / str(z) / str(tx) / f"{ty}.png"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
                e["tiles"] += 1
                e["bytes"] += len(data)
    return inv


def coverage(grid_source: Grid, tolerance_ft=3.0) -> dict:
    """Boundary of the computed points (WGS84), one feature per observer surface source."""
    import shapely
    from affine import Affine
    from pyproj import Transformer
    from rasterio.features import shapes
    from shapely.geometry import mapping, shape
    side = LS.BLOCK * LS.CELL
    x0, _, _, y1 = grid_source.bounds_xy()
    tr = Affine(side, 0, x0, 0, -side, y1)
    to = Transformer.from_crs("EPSG:7599", "EPSG:4326", always_xy=True)
    label = {1: ("slice2-1.5ft", "1.5 ft Slice 2 surveyed surface under the observer (original analysis area)"),
             2: ("mshr-3ft", "3 ft vendor maximum-surface-height raster (MSHR) under the observer (outside the original analysis area)")}
    feats = []
    for v, (key, text) in label.items():
        m = (grid_source.a == v).astype(np.uint8)
        if not m.any():
            continue
        geoms = [shape(g) for g, _ in shapes(m, mask=m.astype(bool), transform=tr)]
        g = shapely.union_all(geoms).simplify(tolerance_ft, preserve_topology=True)
        g = shapely.transform(g, lambda c: np.column_stack(to.transform(c[:, 0], c[:, 1])))
        g = shapely.set_precision(g, 1e-7)
        feats.append({"type": "Feature", "properties": {"surface": key, "label": text, "observers": int(m.sum())},
                      "geometry": mapping(g)})
    return {"type": "FeatureCollection", "name": "US 151 strip: computed points (boundary simplified by 3 ft)",
            "features": feats}


def sha256_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def code_hashes(commit: str) -> dict:
    out = {}
    for f in CODE:
        try:
            b = subprocess.run(["git", "show", f"{commit}:{f}"], cwd=ROOT, capture_output=True, check=True).stdout
            out[f] = hashlib.sha256(b).hexdigest()
        except (OSError, subprocess.CalledProcessError):
            out[f] = None
    return out


def build(version: str, *, npz=STRIP / "segment_4000_31000.npz", bench=STRIP / "benchmark.json",
          review=STRIP / "review.json", registry_path=ROOT / "web/layers.json", out_root=STRIP / "layer",
          line_tile_names=None, code=None, context=None):
    out = out_root / version
    if out.exists():
        raise SystemExit(f"{out} exists: versions are immutable, choose a new one")
    d = np.load(npz)
    B = json.loads(Path(bench).read_text())
    seg = B["segments"][0]
    rv = json.loads(Path(review).read_text()) if review and Path(review).exists() else None
    R, C, x, y = d["R"], d["C"], d["x"], d["y"]
    if not ((R % LS.BLOCK == 0).all() and (C % LS.BLOCK == 0).all()):
        raise SystemExit("strip observers are not on the fixed 6 ft lattice")
    if R.size != seg["observers"]:
        raise SystemExit("the saved strip and its benchmark record differ")
    cls = classes(d["terrain"], d["surface"])
    src = np.where(in_study(x, y), 1, 2).astype(np.uint8)
    reg = json.loads(Path(registry_path).read_text())
    pal = palette(reg["classSets"][CLASS_SET])
    tmp = out.with_name(out.name + ".partial")
    data = tmp / "data"
    data.mkdir(parents=True)
    inv = render(Grid(R, C, cls), pal, data)
    cov = coverage(Grid(R, C, src))
    (data / f"{LAYER}-coverage.geojson").write_text(json.dumps(cov, separators=(",", ":")) + "\n")
    names = {v: k for k, v in CLASS_INDEX.items()}
    counts = {names[i]: int((cls == i).sum()) for i in CLASS_INDEX.values()}
    by_src = {k: {names[i]: int(((cls == i) & (src == s)).sum()) for i in CLASS_INDEX.values()}
              for s, k in ((1, "observer on the 1.5 ft Slice 2 surface"), (2, "observer on the 3 ft MSHR"))}
    ctx = context or {}
    fetch = json.loads((ROOT / "data/derived/corridor_us151/fetch.json").read_text())
    tiles = {n: {"dem_sha256": fetch.get(f"dem/{n}", {}).get("sha256"), "mshr_sha256": fetch.get(f"mshr/{n}", {}).get("sha256")}
             for n in (line_tile_names or [])}
    plan = json.loads((ROOT / "data/derived/corridor_us151/plan.json").read_text())
    s2 = json.loads((ROOT / "data/derived/slice2/manifest.json").read_text()) if (ROOT / "data/derived/slice2/manifest.json").exists() else {}
    meta = {
        "schema": 1, "synthetic": False, "research_only": True, "layer": LAYER, "version": version,
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "title": "US 151 / East Washington Avenue strip: line to the statue tip (experimental)",
        "statement": ("A model of the line from eye height to the statue tip through the April 2024 leaf-off survey, "
                      "with every surveyed return treated as a solid column. It is not a claim about what anyone "
                      "can see, and no point is a recommended, accessible or safe place to stop: most points are "
                      "on or beside traffic lanes."),
        "target": {"name": "statue tip", "x": ctx.get("tgt", [None] * 3)[0], "y": ctx.get("tgt", [None] * 3)[1],
                   "z_ft_navd88": ctx.get("tgt", [None] * 3)[2], "crs": "EPSG:7599"},
        "observers": {"count": int(R.size), "lattice": "fixed 6 ft lattice (block corners), the landmark layers' lattice",
                      "spacing_ft": 6.0, "eye_height_ft": ctx.get("eye"), "curvature_refraction": ctx.get("cc"),
                      "selection": ("every lattice point within 100 ft of a US 151 centre line (OSM ways with ref US 151, "
                                    "link roads excluded) whose nearest centre-line point is 4,000 to 31,000 ft from the "
                                    "dome axis; both carriageways, shoulders and roadside"),
                      "osm_base": plan.get("osm", {}).get("timestamp_osm_base"),
                      "distance_ft_range": seg["distance_ft_range"]},
        "surfaces": {
            "terrain": "1.5 ft bare-earth DEM tiles of the 2024 delivery (bit-identical to Slice 1 inside the analysis area)",
            "inside_original_analysis_area": ("Slice 2 1.5 ft surveyed surface, two gap scenarios, as the published "
                                              "solid-column layer uses it"),
            "outside_original_analysis_area": ("vendor 3 ft maximum-surface-height raster (MSHR), each cell read as "
                                               "four 1.5 ft cells; gaps filled (highest return within 60 ft) and "
                                               "gaps empty (the DEM)"),
            "capitol": "Slice 2 within 120 ft of the dome axis, capped at the statue tip",
            "lines": ("each line uses the 3 ft MSHR from the observer to the original analysis-area boundary and "
                      "the 1.5 ft Slice 2 surface from there to the target; observers inside the area use Slice 2 "
                      "throughout"),
            "slice2_manifest_sha256": hashlib.sha256((ROOT / "data/derived/slice2/manifest.json").read_bytes()).hexdigest()
                                      if (ROOT / "data/derived/slice2/manifest.json").exists() else None,
            "slice2_rasters": {k: (s2.get("outputs") or {}).get(f) for k, f in
                               (("gaps filled", "surface_obstruction_high_1.5ft.tif"),
                                ("gaps empty", "surface_obstruction_low_1.5ft.tif"))},
            "line_tiles": tiles,
        },
        "classes": {"rule": ("eye inside (own surface cell more than the eye height above the ground) first; then "
                             "unknown when the two gap scenarios disagree or a clear line crosses missing survey data; "
                             "then terrain blocks, surveyed surface blocks, or clear"),
                    "counts": counts, "by_observer_surface": by_src},
        "display": {"zooms": "12-18", "per_zoom": inv,
                    "sampling": "each map pixel shows the computed point under its centre; uncomputed pixels are transparent",
                    "coverage_boundary": "simplified by 3 ft; the tiles show the exact computed points"},
        "open_groups": rv and {k: {kk: vv for kk, vv in rv[k].items() if kk != "longest"} | {"longest": rv[k]["longest"][:5]}
                               for k in ("4-connected", "8-connected")},
        "checks": {"pilot_points_in_strip": seg["pilot_observers_in_segment"], "pilot_agree": seg["pilot_agree"],
                   "serial_sample": seg["serial_sample"]["observers"],
                   "parallel_equals_serial_sample": seg["parallel_equals_serial_sample"],
                   "gaps_empty_never_above_gaps_filled": "checked per line tile before the run",
                   "inside_analysis_area_vs_published_solid_column": (
                       json.loads((STRIP / "agreement_inside.json").read_text())
                       if (STRIP / "agreement_inside.json").exists() else None)},
        "run": {"generated_utc": B["generated_utc"], "workers": B["workers"],
                "lines_wall_s": seg["parallel"]["seconds"], "process_total_s": B["seconds_total"],
                "peak_total_pss_bytes": B["memory"]["peak_total_pss_bytes"],
                "cgroup_peak_bytes": B["memory"]["cgroup_memory_peak_bytes"],
                "commit": RUN_COMMIT, "code_sha256": code or code_hashes(RUN_COMMIT)},
        "inputs": {"strip_npz_sha256": sha256_file(npz), "benchmark_sha256": sha256_file(bench),
                   "review_sha256": sha256_file(review) if review and Path(review).exists() else None,
                   "plan_sha256": sha256_file(ROOT / "data/derived/corridor_us151/plan.json"),
                   "fetch_sha256": sha256_file(ROOT / "data/derived/corridor_us151/fetch.json")},
        "limitations": [
            "Leaf-off solid columns: every surveyed return, including bare branches, blocks like a wall.",
            "One target point, the statue tip; the dome below it is not modelled here.",
            "The survey moment (15-16 April 2024): vehicles, signs and trees then, not now.",
            "Outside the original analysis area the surface under the observer is the vendor's 3 ft raster, "
            "coarser than the 1.5 ft surface inside it.",
            "Eye inside means the survey recorded something above eye height at the point (canopy, bridge, "
            "structure or vehicle); no line was computed there.",
            "No point has been visited or checked.",
        ],
    }
    (data / f"{LAYER}.meta.json").write_text(json.dumps(meta, indent=1, default=float) + "\n")
    tmp.rename(out)
    return out, meta


def check(version_dir: Path, registry: dict, require, synthetic=False) -> dict:
    """Refuse a strip layer whose files, metadata or tile colours do not match the viewer."""
    import io
    from PIL import Image
    data = Path(version_dir) / "data"
    meta = json.loads((data / f"{LAYER}.meta.json").read_text())
    require(meta.get("layer") == LAYER and meta.get("research_only") is True and meta.get("synthetic") is synthetic,
            "Strip metadata does not describe an experimental research layer")
    ov = [o for o in registry["overlays"] if o["id"] == LAYER]
    require(len(ov) == 1 and ov[0]["status"] == "available" and ov[0]["classes"] == CLASS_SET,
            "Viewer registry has no strip overlay")
    require(ov[0]["tiles"] == f"data/tiles/{LAYER}/{{z}}/{{x}}/{{y}}.png" and ov[0]["meta"] == f"data/{LAYER}.meta.json"
            and ov[0]["data"] == f"data/{LAYER}-coverage.geojson", "Strip overlay paths differ from the layer's files")
    names = {p.relative_to(data).as_posix() for p in data.rglob("*") if p.is_file()}
    tiles = {n for n in names if n.startswith(f"tiles/{LAYER}/")}
    require(names - tiles == {f"{LAYER}.meta.json", f"{LAYER}-coverage.geojson"}, "Unexpected strip files")
    per_zoom = {z: v["tiles"] for z, v in meta["display"]["per_zoom"].items()}
    got = {}
    for n in tiles:
        got[n.split("/")[2]] = got.get(n.split("/")[2], 0) + 1
    require(got == per_zoom and set(got) == {str(z) for z in LS.ZOOMS}, "Strip tiles do not match its inventory")
    allowed = set(palette(registry["classSets"][CLASS_SET])[:len(CLASS_INDEX) + 1])
    seen = set()
    for n in sorted(tiles):
        b = (data / n).read_bytes()
        h = hashlib.sha256(b).digest()
        if h in seen:
            continue
        seen.add(h)
        px = np.asarray(Image.open(io.BytesIO(b)).convert("RGBA")).reshape(-1, 4)
        cols = {c if c[3] else (0, 0, 0, 0) for c in (tuple(int(v) for v in q) for q in np.unique(px, axis=0))}
        require(cols <= allowed, f"Strip tile colours not in the viewer's legend: {n}")
    cov = json.loads((data / f"{LAYER}-coverage.geojson").read_text())
    require(sum(f["properties"]["observers"] for f in cov["features"]) == meta["observers"]["count"],
            "Strip boundary and metadata count different points")
    return meta


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--version", required=True)
    b.add_argument("--code-sha256", type=Path, default=None,
                   help="JSON of the run commit's code hashes (git is not available inside the container)")
    a = ap.parse_args()
    import corridor_run as CR
    import corridor_strip as CS
    ctx = CR.Context()
    d = np.load(STRIP / "segment_4000_31000.npz")
    names = CS.line_tiles(ctx, d["x"], d["y"])
    code = json.loads(a.code_sha256.read_text()) if a.code_sha256 else None
    if code is not None and set(code) != set(CODE):
        raise SystemExit("--code-sha256 must name exactly the strip's code files")
    out, meta = build(a.version, line_tile_names=names, code=code,
                      context={"tgt": [float(v) for v in ctx.tgt], "eye": float(ctx.eye), "cc": float(ctx.cc)})
    print(f"{out}: {meta['observers']['count']} observers; classes {meta['classes']['counts']}; "
          f"tiles {sum(v['tiles'] for v in meta['display']['per_zoom'].values())}")


if __name__ == "__main__":
    main()
