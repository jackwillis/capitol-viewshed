"""Incremental experimental snapshots of the landmark-extent measurements (#13). No rendering.

A fixed observer lattice with stable IDs, so that any verified region can be added to the next
snapshot without touching the measurements already in it:

* Native cell (R, C): the 1.5 ft WISCRS Dane cell, R = floor((486000 - y) / 1.5),
  C = floor((x - 814500) / 1.5), the grid of the Slice 1/2 study area extended without limit.
* Block (BR, BC) = (R // 4, C // 4): one 6 ft lattice cell. A batch window with a 4-cell
  stride puts at most one observer in each block, at a fixed offset (its phase) within it;
  the block takes that observer's measurement. New windows should start on a block corner
  (phase 0, 0).
* Grid tile `r{TR}c{TC}` = (BR // 64, BC // 64): 64 x 64 blocks, 384 ft. Stable for ever.

`ingest` turns one complete, verified batch run into region cell files (per grid tile,
content-hashed). `build` assembles a snapshot from the regions its spec lists: block classes,
web-mercator display tiles (z12-18) for the score, dome-group fraction and apparent size, a
water-tag overlay, a public coverage manifest and per-layer metadata. Display tiles are
cached by the hash of their pixel classes, so an unchanged tile is reused byte for byte.
`package` puts the snapshot beside an approved, digest-pinned atlas archive into a new
checksum-pinned release candidate (local only; publication needs approval under #8).

Raw measurements (per-part solid angles) stay in the local store; the package holds only
display tiles, metadata, the water overlay and the coverage manifest (counts, no values).

Run: scripts/in-container.sh python -I src/landmark_snapshot.py build --snapshot snapshot-1
Writes data/derived/landmark_extent/{store,snapshots}/ (gitignored, #8).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import sys
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
X0, Y0, CELL = 814500.0, 486000.0, 1.5
BLOCK, TILE_BLOCKS = 4, 64
STUDY = (814500.0, 474750.0, 825750.0, 486000.0)          # the analysis area (xmin, ymin, xmax, ymax)
BATCH = ROOT / "data/derived/landmark_extent/batch"
STORE = ROOT / "data/derived/landmark_extent/store"
SNAPS = ROOT / "data/derived/landmark_extent/snapshots"
DOME = "dome group (statue to drum)"
GROUPS = ["statue", "lantern", "dome, upper half", "dome, lower half", "drum and colonnade", "wings and body",
          DOME, "whole Capitol"]
# Block status (store), decided per observer from the saved measurement only.
PENDING, MEASURED, BLOCKED, NOT_IN_VIEW, INSIDE, UNKNOWN = 0, 1, 2, 3, 4, 5
STATUS_NAMES = {PENDING: "pending", MEASURED: "measured", BLOCKED: "blocked", NOT_IN_VIEW: "not_in_view",
                INSIDE: "inside", UNKNOWN: "unknown"}
LAYERS = {   # layer id -> (class set, value bins, value key)
    "landmark-score": ("landmark_score", (1.0, 25.0, 50.0, 75.0), "score"),
    "landmark-dome-fraction": ("landmark_fraction", (0.01, 0.25, 0.5, 0.9), "fraction"),
    "landmark-apparent-size": ("landmark_size", (0.0, 0.5, 2.0, 10.0), "vis_deg2"),
}
# Palette index per display class (0 = transparent, outside the analysis area).
CLASS_INDEX = {"bin1": 1, "bin2": 2, "bin3": 3, "bin4": 4, "blocked": 5, "not_in_view": 6, "inside": 7,
               "unknown": 8, "pending": 9}
ZOOMS = range(12, 19)
ORIGIN = 20037508.342789244


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def content_hash(arrays: dict) -> str:
    h = hashlib.sha256()
    for k in sorted(arrays):
        a = np.ascontiguousarray(arrays[k])
        h.update(k.encode()); h.update(str(a.dtype).encode()); h.update(str(a.shape).encode()); h.update(a.tobytes())
    return h.hexdigest()


def canonical(o) -> str:
    return json.dumps(o, sort_keys=True, separators=(",", ":"), default=float)


def tile_id(tr, tc):
    return f"r{tr}c{tc}"


def score(frac, vis, w, scale=5.0):
    return 100.0 * (w * frac + (1.0 - w) * (1.0 - np.exp(-vis / scale)))


# --- ingest: one verified batch run -> region cell files ---------------------------------------

def verification(window: str, run: str) -> dict:
    """Recorded evidence that this window's runs match the serial reference (comparisons.jsonl)."""
    f = BATCH / window / "comparisons.jsonl"
    ev = {"sample_vs_run_windows": [], "full_vs_run_windows": [], "full_vs_reference_engine": []}
    if not f.exists():
        return ev
    for line in f.read_text().splitlines():
        c = json.loads(line)
        a, b = c.get("a", ""), c.get("b", "")
        ok_tif = all(c.get(k) is True for k in ("tip_identical", "evaluated_same_cells", "bits_identical",
                                                 "fraction_identical_float32"))
        if b.endswith("reference_sample/window_" + window + ".tif") and ok_tif:
            ev["sample_vs_run_windows"].append(Path(a).name)
        if b.endswith(".tif") and "reference_full" in b and ok_tif and Path(a).name == run:
            ev["full_vs_run_windows"].append(Path(b).name)
        if c.get("all_identical") is True and run in (Path(a).name, Path(b).name):
            ev["full_vs_reference_engine"].append(Path(b).name if Path(a).name == run else Path(a).name)
    return ev


def ingest(window: str, run: str, *, require_verified=True, batch_root=BATCH, store=STORE, tip_unknown=3) -> dict:
    """Region cell files for one complete run. Reuses an existing region if its source is unchanged."""
    rd = batch_root / window / run
    runj = json.loads((rd / "run.json").read_text())
    spec, key = runj["spec"], runj["run_key"]
    obs_sha = sha256_file(rd / "observers.npz")
    rid = f"{window}--{run}"
    rfile = store / "regions" / f"{rid}.json"
    if rfile.exists():
        old = json.loads(rfile.read_text())
        if old["source"]["observers_sha256"] == obs_sha and old["source"]["run_key"] == key:
            old["reused"] = True
            return old
    ev = verification(window, run) if batch_root == BATCH else {"synthetic": True}
    if require_verified and not (ev.get("sample_vs_run_windows") or ev.get("full_vs_run_windows")):
        raise SystemExit(f"{rid}: no recorded comparison with the serial reference; not a verified region")
    with np.load(rd / "observers.npz") as z:
        d = {k: z[k] for k in z.files}
    if list(d["groups"]) != GROUPS:
        raise SystemExit(f"{rid}: unexpected part groups")
    w = spec["window"]
    a, _, xo, _, e, yo = w["read_window_transform"]
    if a != CELL or e != -CELL:
        raise SystemExit("read window is not on the 1.5 ft grid")
    roff, coff = int(round((Y0 - yo) / CELL)), int(round((xo - X0) / CELL))
    r0, c0 = w["grid_origin_cell"]
    st = w["stride_cells"]
    if st != BLOCK:
        raise SystemExit(f"{rid}: stride {st} cells; the lattice needs {BLOCK}")
    ncols = w["grid_shape"][1]
    i, j = np.divmod(d["idx"], ncols)
    R, C = roff + r0 + st * i, coff + c0 + st * j
    BR, BC = R // BLOCK, C // BLOCK
    phase = sorted({(int(p), int(q)) for p, q in zip(R % BLOCK, C % BLOCK)})
    assert len(phase) == 1
    g = GROUPS.index(DOME)
    ref, vis, vrays = d["ref_deg2"][:, g], d["vis_deg2"][:, g], d["vis_rays"][:, g]
    ev_ = d["status"] == 0
    with np.errstate(invalid="ignore", divide="ignore"):
        frac = np.where(ev_ & (ref > 0), vis / np.where(ref > 0, ref, 1), np.nan)
    status = np.full(d["idx"].size, INSIDE, np.uint8)                      # eye inside or in the mask
    status[ev_ & ~(ref > 0)] = NOT_IN_VIEW
    hidden = ev_ & (ref > 0) & ((frac < 0.01) | (vrays < 3))               # the pre-registered "hidden"
    status[hidden] = BLOCKED
    status[ev_ & (ref > 0) & ~hidden] = MEASURED
    status[ev_ & (d["tip"] == tip_unknown)] = UNKNOWN                      # tip line unknown (gap scenarios)
    tiles = {}
    TR, TC = BR // TILE_BLOCKS, BC // TILE_BLOCKS
    out_dir = store / "cells" / rid
    out_dir.mkdir(parents=True, exist_ok=True)
    for tr, tc in sorted(set(zip(TR.tolist(), TC.tolist()))):
        sel = (TR == tr) & (TC == tc)
        br, bc = BR[sel] - tr * TILE_BLOCKS, BC[sel] - tc * TILE_BLOCKS
        arr = {"covered": np.zeros((TILE_BLOCKS, TILE_BLOCKS), bool),
               "status": np.zeros((TILE_BLOCKS, TILE_BLOCKS), np.uint8),
               "water": np.zeros((TILE_BLOCKS, TILE_BLOCKS), bool),
               "tip": np.zeros((TILE_BLOCKS, TILE_BLOCKS), np.uint8),
               "ref_deg2": np.full((len(GROUPS), TILE_BLOCKS, TILE_BLOCKS), np.nan, np.float64),
               "vis_deg2": np.full((len(GROUPS), TILE_BLOCKS, TILE_BLOCKS), np.nan, np.float64)}
        if np.unique(br * TILE_BLOCKS + bc).size != br.size:
            raise SystemExit(f"{rid}: two observers in one block")
        arr["covered"][br, bc] = True
        arr["status"][br, bc] = status[sel]
        arr["water"][br, bc] = d["water"][sel]
        arr["tip"][br, bc] = d["tip"][sel]
        arr["ref_deg2"][:, br, bc] = d["ref_deg2"][sel].T
        arr["vis_deg2"][:, br, bc] = d["vis_deg2"][sel].T
        h = content_hash(arr)
        p = out_dir / f"{tile_id(tr, tc)}.npz"
        np.savez_compressed(p, **arr)
        tiles[tile_id(tr, tc)] = {"content_sha256": h, "blocks": int(sel.sum()),
                                  "by_status": {STATUS_NAMES[s]: int((status[sel] == s).sum()) for s in STATUS_NAMES
                                                if s != PENDING},
                                  "water_blocks": int(d["water"][sel].sum())}
    region = {"id": rid, "window": w, "scenario": spec["scenario"], "engine": spec["engine"], "model": spec["model"],
              "inputs": spec["inputs"], "code_sha256": spec["code_sha256"],
              "source": {"run_dir": str(rd.relative_to(ROOT)) if rd.is_relative_to(ROOT) else str(rd),
                         "run_key": key, "observers_sha256": obs_sha, "git_commit": runj.get("git_commit"),
                         "created_utc": runj.get("created_utc")},
              "verification": ev, "observer_phase_in_block": list(phase[0]), "observer_spacing_ft": st * CELL,
              "render_step_ft": w["res_ft"],
              "blocks": int(d["idx"].size),
              "by_status": {STATUS_NAMES[s]: int((status == s).sum()) for s in STATUS_NAMES if s != PENDING},
              "water_blocks_measured": int((d["water"] & ev_).sum()), "tiles": tiles,
              "block_bounds": [int(BR.min()), int(BC.min()), int(BR.max()), int(BC.max())],
              "ingested_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "reused": False}
    rfile.parent.mkdir(parents=True, exist_ok=True)
    rfile.write_text(json.dumps(region, indent=1, default=float))
    return region


# --- build a snapshot ---------------------------------------------------------------------------

def study_blocks():
    """Block index ranges of the analysis area: rows BR0..BR1-1, cols BC0..BC1-1."""
    return (0, int((Y0 - STUDY[1]) / CELL) // BLOCK, 0, int((STUDY[2] - X0) / CELL) // BLOCK)


def assemble(regions: list, store=STORE, weight=0.60, scale=5.0):
    """Dense block arrays over the analysis area: status, water, fraction, visible deg2, score."""
    br0, br1, bc0, bc1 = study_blocks()
    H, W = br1 - br0, bc1 - bc0
    A = {"status": np.zeros((H, W), np.uint8), "water": np.zeros((H, W), bool), "covered": np.zeros((H, W), bool),
         "fraction": np.full((H, W), np.nan, np.float32), "vis_deg2": np.full((H, W), np.nan, np.float32),
         "owner": np.full((H, W), -1, np.int16)}
    g = GROUPS.index(DOME)
    for k, reg in enumerate(regions):
        for tid, t in reg["tiles"].items():
            with np.load(store / "cells" / reg["id"] / f"{tid}.npz") as z:
                arr = {n: z[n] for n in z.files}
            if content_hash(arr) != t["content_sha256"]:
                raise SystemExit(f"{reg['id']}/{tid}: cell file does not match its recorded hash")
            tr, tc = map(int, tid[1:].split("c"))
            rr, cc = np.nonzero(arr["covered"])
            R, C = tr * TILE_BLOCKS + rr - br0, tc * TILE_BLOCKS + cc - bc0
            ok = (R >= 0) & (R < H) & (C >= 0) & (C < W)
            if not ok.all():
                raise SystemExit(f"{reg['id']}: blocks outside the analysis area")
            if A["covered"][R, C].any():
                raise SystemExit(f"{reg['id']}/{tid}: overlaps a block already in the snapshot")
            A["covered"][R, C] = True
            A["owner"][R, C] = k
            A["status"][R, C] = arr["status"][rr, cc]
            A["water"][R, C] = arr["water"][rr, cc]
            ref, vis = arr["ref_deg2"][g, rr, cc], arr["vis_deg2"][g, rr, cc]
            with np.errstate(invalid="ignore", divide="ignore"):
                A["fraction"][R, C] = np.where(ref > 0, vis / np.where(ref > 0, ref, 1), np.nan)
            A["vis_deg2"][R, C] = vis
    A["score"] = np.where(A["status"] == MEASURED, score(A["fraction"], A["vis_deg2"], weight, scale), np.nan)
    return A


def display_classes(A: dict, layer: str) -> np.ndarray:
    """Palette index per block for one layer."""
    _, bins, key = LAYERS[layer]
    s = A["status"]
    out = np.full(s.shape, CLASS_INDEX["pending"], np.uint8)
    v = A[key]
    m = s == MEASURED
    b = np.digitize(np.where(m, v, -1), bins[1:])           # 0..3
    out[m] = (1 + b[m]).astype(np.uint8)
    out[s == BLOCKED] = CLASS_INDEX["blocked"]
    out[s == NOT_IN_VIEW] = CLASS_INDEX["not_in_view"]
    out[s == INSIDE] = CLASS_INDEX["inside"]
    out[s == UNKNOWN] = CLASS_INDEX["unknown"]
    return out


def palette(class_set: dict) -> list:
    pal = [(0, 0, 0, 0)] * 256
    for key, idx in CLASS_INDEX.items():
        c = class_set[key]
        h = c["fill"].lstrip("#")
        pal[idx] = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (int(round(255 * c["opacity"])),)
    return pal


def png(index_img: np.ndarray, pal: list) -> bytes:
    from PIL import Image
    im = Image.fromarray(index_img, "P")
    im.putpalette([v for c in pal for v in c[:3]])
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True, transparency=bytes(c[3] for c in pal))
    return buf.getvalue()


def tile_range(z):
    from pyproj import Transformer
    t = Transformer.from_crs("EPSG:7599", "EPSG:3857", always_xy=True)
    xs, ys = [], []
    for x in np.linspace(STUDY[0], STUDY[2], 9):
        for y in np.linspace(STUDY[1], STUDY[3], 9):
            mx, my = t.transform(x, y)
            xs.append(mx); ys.append(my)
    n = 2 ** z
    fx = lambda m: (m + ORIGIN) / (2 * ORIGIN) * n            # noqa: E731
    fy = lambda m: (ORIGIN - m) / (2 * ORIGIN) * n            # noqa: E731
    return range(int(fx(min(xs))), int(fx(max(xs))) + 1), range(int(fy(max(ys))), int(fy(min(ys))) + 1)


def render_tiles(A: dict, class_sets: dict, cache: Path, out: Path, log=print) -> dict:
    """Display tiles for every layer; returns per-layer per-zoom inventory and reuse counts."""
    from pyproj import Transformer
    t = Transformer.from_crs("EPSG:3857", "EPSG:7599", always_xy=True)
    br0, br1, bc0, bc1 = study_blocks()
    cls = {lid: display_classes(A, lid) for lid in LAYERS}
    pals = {lid: palette(class_sets[LAYERS[lid][0]]) for lid in LAYERS}
    inv = {lid: {} for lid in LAYERS}
    stats = {"written": 0, "reused_from_cache": 0}
    cache.mkdir(parents=True, exist_ok=True)
    for z in ZOOMS:
        xr, yr = tile_range(z)
        res = 2 * ORIGIN / 2 ** z / 256
        for tx in xr:
            for ty in yr:
                px = -ORIGIN + (tx * 256 + np.arange(256) + 0.5) * res
                py = ORIGIN - (ty * 256 + np.arange(256) + 0.5) * res
                MX, MY = np.meshgrid(px, py)
                x, y = t.transform(MX.ravel(), MY.ravel())
                x, y = np.asarray(x), np.asarray(y)
                inside = (x >= STUDY[0]) & (x < STUDY[2]) & (y > STUDY[1]) & (y <= STUDY[3])
                if not inside.any():
                    continue
                BR = (np.floor((Y0 - y) / CELL).astype(np.int64) // BLOCK) - br0
                BC = (np.floor((x - X0) / CELL).astype(np.int64) // BLOCK) - bc0
                BR, BC = np.clip(BR, 0, br1 - br0 - 1), np.clip(BC, 0, bc1 - bc0 - 1)
                for lid in LAYERS:
                    img = np.where(inside, cls[lid][BR, BC], 0).astype(np.uint8).reshape(256, 256)
                    key = sha256_bytes(canonical(pals[lid]).encode() + img.tobytes())
                    cp = cache / f"{key}.png"
                    if cp.exists():
                        data = cp.read_bytes()
                        stats["reused_from_cache"] += 1
                    else:
                        data = png(img, pals[lid])
                        cp.write_bytes(data)
                        stats["written"] += 1
                    p = out / "tiles" / lid / str(z) / str(tx) / f"{ty}.png"
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(data)
                    e = inv[lid].setdefault(str(z), {"tiles": 0, "bytes": 0})
                    e["tiles"] += 1
                    e["bytes"] += len(data)
        log(f"  z{z}: {sum(inv[l][str(z)]['tiles'] for l in LAYERS)} tiles", flush=True)
    return {"per_layer": inv, **stats}


def water_overlay(A: dict) -> dict:
    """Polygons of water-tagged measured blocks (observers at water level), WGS84."""
    from affine import Affine
    from pyproj import Transformer
    from rasterio.features import shapes
    import shapely
    from shapely.geometry import mapping, shape
    br0, _, bc0, _ = study_blocks()
    tr = Affine(CELL * BLOCK, 0, X0 + bc0 * CELL * BLOCK, 0, -CELL * BLOCK, Y0 - br0 * CELL * BLOCK)
    m = (A["water"] & A["covered"]).astype(np.uint8)
    to = Transformer.from_crs("EPSG:7599", "EPSG:4326", always_xy=True)
    feats = []
    for geom, v in shapes(m, mask=m.astype(bool), transform=tr):
        g = shapely.transform(shape(geom), lambda c: np.column_stack(to.transform(c[:, 0], c[:, 1])))
        feats.append({"type": "Feature", "properties": {"tag": "water"}, "geometry": mapping(g)})
    return {"type": "FeatureCollection", "name": "landmark observers at water level (tag)", "features": feats}


def load_specs(path=ROOT / "config/landmark_snapshots.toml"):
    return tomllib.loads(Path(path).read_text())


def build(snapshot: str, *, specs=None, store=STORE, snaps=SNAPS, registry_path=ROOT / "web/layers.json",
          batch_root=BATCH, require_verified=True, synthetic=False, log=print) -> dict:
    t0 = time.perf_counter()
    specs = specs or load_specs()
    sp = next(s for s in specs["snapshots"] if s["id"] == snapshot)
    sc = specs["scoring"]
    out = snaps / snapshot
    if out.exists():
        raise SystemExit(f"{out} exists; snapshots are immutable (use a new id)")
    regions = [ingest(r["window"], r["run"], require_verified=require_verified, batch_root=batch_root, store=store)
               for r in sp["regions"]]
    if len({json.dumps(r["model"], sort_keys=True) for r in regions}) != 1 or \
            len({r["scenario"] for r in regions}) != 1:
        raise SystemExit("regions differ in model or scenario; a snapshot holds one model and scenario")
    A = assemble(regions, store, sc["display_weight"], sc["size_scale_deg2"])
    reg = json.loads(Path(registry_path).read_text())
    class_sets = reg["classSets"]
    tmp = out.with_name(out.name + ".partial")
    if tmp.exists():
        import shutil
        shutil.rmtree(tmp)
    (tmp / "data").mkdir(parents=True)
    tiles = render_tiles(A, class_sets, store / "display_cache", tmp / "data", log=log)
    water = water_overlay(A)
    (tmp / "data/landmark-water.geojson").write_text(json.dumps(water, separators=(",", ":")))
    n_area = A["status"].size
    st = A["status"]
    cov_by = {STATUS_NAMES[s]: int(((st == s) & A["covered"]).sum()) for s in STATUS_NAMES if s != PENDING}
    prev = sp.get("previous")
    prev_cov = json.loads((snaps / prev / "data/landmark-coverage.json").read_text()) if prev else None
    model = regions[0]["model"]
    coverage = {
        "kind": "landmark-extent-coverage", "research_only": True, "synthetic": synthetic, "snapshot": snapshot,
        "previous_snapshot": prev,
        "lattice": {"crs": "EPSG:7599 (NAD83(2011) / WISCRS Dane, US survey feet)", "native_cell_ft": CELL,
                    "native_origin_xy": [X0, Y0], "block_cells": BLOCK, "block_ft": CELL * BLOCK,
                    "grid_tile_blocks": TILE_BLOCKS, "grid_tile_ft": CELL * BLOCK * TILE_BLOCKS,
                    "ids": "block (BR, BC) = (R // 4, C // 4); grid tile r{BR//64}c{BC//64}"},
        "analysis_area": {"bounds": list(STUDY), "blocks": int(n_area)},
        "model": {"eye_ft": model["eye_ft"], "curvature_refraction": model["curvature_refraction"],
                  "target": model["target"], "axis_xy": model["axis_xy"], "bands": model["bands"],
                  "surface": "2024 surveyed surface (USGS 3DEP Dane County, leaf-off), exact solid columns, statue restored",
                  "scenario": regions[0]["scenario"]},
        "scoring": {"formula": "100 * (w * dome-group fraction + (1 - w) * (1 - exp(-visible deg2 / s)))",
                    "display_weight": sc["display_weight"], "weights_reviewed": sc["weights_reviewed"],
                    "size_scale_deg2": sc["size_scale_deg2"], "experimental": True},
        "resolution": {"observer_spacing_ft": CELL * BLOCK, "render_step_ft_at_dome_axis": regions[0]["render_step_ft"],
                       "display": "each display pixel takes the block under its centre: exact at z16-18 "
                                  "(pixels under 6 ft), a sample at z12-15"},
        "regions": [{"id": r["id"], "name": r["window"]["name"], "bounds": r["window"]["bounds"],
                     "observer_phase_in_block": r["observer_phase_in_block"], "blocks": r["blocks"],
                     "by_status": r["by_status"], "water_blocks_measured": r["water_blocks_measured"],
                     "run_key": r["source"]["run_key"], "observers_sha256": r["source"]["observers_sha256"],
                     "verification": r["verification"], "reused_from_store": r["reused"],
                     "tiles": {k: v["content_sha256"] for k, v in r["tiles"].items()}} for r in regions],
        "totals": {"blocks_covered": int(A["covered"].sum()), "blocks_pending": int((~A["covered"]).sum()),
                   "by_status": cov_by, "water_blocks_measured": int((A["water"] & A["covered"]).sum()),
                   "grid_tiles_touched": len({t for r in regions for t in r["tiles"]})},
        "classes": {"pending": "inside the analysis area, not yet computed",
                    "out_of_range": "outside the analysis area (no input data in this snapshot)",
                    "blocked": "dome group hidden (< 1% of its silhouette, or fewer than 3 rays)",
                    "not_in_view": "the building itself hides the whole dome group",
                    "inside": "eye inside the surveyed surface (or in the Capitol outline)",
                    "unknown": "the solid-column layer's gap scenarios disagree about the line to the statue tip here"},
    }
    if prev_cov:
        old = {r["id"]: r for r in prev_cov["regions"]}
        coverage["added_since_previous"] = {
            "regions": [r["id"] for r in coverage["regions"] if r["id"] not in old],
            "blocks": coverage["totals"]["blocks_covered"] - prev_cov["totals"]["blocks_covered"],
            "regions_with_identical_measurements": [r["id"] for r in coverage["regions"] if r["id"] in old
                                                    and old[r["id"]]["observers_sha256"] == r["observers_sha256"]
                                                    and old[r["id"]]["tiles"] == r["tiles"]]}
    (tmp / "data/landmark-coverage.json").write_text(json.dumps(coverage, indent=1, ensure_ascii=False) + "\n")
    cov_sha = sha256_file(tmp / "data/landmark-coverage.json")
    for lid, (cs, bins, key) in LAYERS.items():
        ci = display_classes(A, lid)
        frac = {k: float((ci == i).mean()) for k, i in CLASS_INDEX.items()}
        frac["out_of_range"] = 0.0
        meta = {"synthetic": synthetic, "snapshot": snapshot, "generated_utc": datetime.now(timezone.utc).isoformat(
                    timespec="seconds"),
                "class_area_fraction": frac,
                "class_cells": {k: int((ci == i).sum()) for k, i in CLASS_INDEX.items()},
                "bins": list(bins), "value": key, "scoring": coverage["scoring"],
                "text_summary": (f"Experimental snapshot {snapshot}: {coverage['totals']['blocks_covered']:,} of "
                                 f"{n_area:,} 6 ft blocks of the analysis area computed in {len(regions)} windows; "
                                 "the rest is pending. Geometric index weight (uncalibrated) "
                                 f"{sc['display_weight']:.2f}. Research only, not a field result."),
                "source": {"rasters": [{"raster": f"{r['window']['key']} observers ({r['id']})",
                                        "raster_sha256": r["source"]["observers_sha256"],
                                        "manifest_sha256": r["source"]["run_key"],
                                        "generated_utc": r["source"]["created_utc"]} for r in regions],
                           "coverage_sha256": cov_sha},
                "display": {"tiles": "z12-18, pixel-centre block sample (exact from z16)",
                            "unknown": "stone, where the solid-column layer's tip line is unknown",
                            "per_zoom": tiles["per_layer"][lid]}}
        (tmp / f"data/{lid}.meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    rec = {"snapshot": snapshot, "spec": sp, "regions": [r["id"] for r in regions],
           "regions_reused_from_store": [r["id"] for r in regions if r["reused"]],
           "display_tiles": {"written": tiles["written"], "reused_from_cache": tiles["reused_from_cache"]},
           "renderer_imported": "landmark_extent" in sys.modules or "landmark_fast" in sys.modules,
           "palettes": {lid: palette(class_sets[LAYERS[lid][0]])[:len(CLASS_INDEX) + 1] for lid in LAYERS},
           "seconds": time.perf_counter() - t0, "coverage_sha256": cov_sha}
    (tmp / "snapshot.json").write_text(json.dumps(rec, indent=1))
    tmp.rename(out)
    log(f"{snapshot}: {coverage['totals']['blocks_covered']:,} blocks covered, "
        f"{coverage['totals']['blocks_pending']:,} pending; tiles written {tiles['written']}, reused "
        f"{tiles['reused_from_cache']}; regions reused {len(rec['regions_reused_from_store'])}; "
        f"{rec['seconds']:.0f} s", flush=True)
    return rec


# --- package ------------------------------------------------------------------------------------

NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight",
                9: "nine", 10: "ten", 11: "eleven", 12: "twelve", 13: "thirteen", 14: "fourteen",
                15: "fifteen", 16: "sixteen", 17: "seventeen", 18: "eighteen", 19: "nineteen", 20: "twenty",
                **{20 + i: "twenty-" + w for i, w in enumerate(("one", "two", "three", "four", "five", "six", "seven", "eight", "nine"), 1)},
                30: "thirty",
                **{30 + i: "thirty-" + w for i, w in enumerate(("one", "two", "three", "four", "five", "six", "seven", "eight", "nine"), 1)},
                40: "forty"}


def coverage_phrase(cov) -> str:
    """The wording the viewer's experimental group note must carry for this snapshot."""
    t = cov["totals"]
    n = len(cov["regions"])
    pct = round(100 * t["blocks_covered"] / (t["blocks_covered"] + t["blocks_pending"]))
    return f"{NUMBER_WORDS.get(n, str(n))} small windows only (about {pct}% of the analysis area)"


def check_coverage_note(registry, cov, require):
    """Refuse a bundle whose group note states another snapshot's coverage."""
    want = coverage_phrase(cov)
    note = registry["groups"]["landmark-preview"]["note"]
    require(want in note, f"web/layers.json landmark-preview note must say: {want}")


def check_tile_colours(sd, registry, require):
    """Every colour drawn in a layer's tiles is one of its legend's colours (decoded RGBA, each distinct
    tile once), so a legend can never describe tiles drawn with another palette."""
    from PIL import Image
    for lid, (cs, _, _) in LAYERS.items():
        allowed = {tuple(c) for c in palette(registry["classSets"][cs])[:len(CLASS_INDEX) + 1]}
        seen = set()
        for p in (sd / "tiles" / lid).rglob("*.png"):
            b = p.read_bytes()
            h = sha256_bytes(b)
            if h in seen:
                continue
            seen.add(h)
            px = np.asarray(Image.open(io.BytesIO(b)).convert("RGBA")).reshape(-1, 4)
            got = {tuple(int(v) for v in c) for c in np.unique(px, axis=0)}
            got = {c if c[3] else (0, 0, 0, 0) for c in got}
            require(got <= allowed, f"Tile colours not in the viewer's legend: {lid} {p.name} {sorted(got - allowed)[:3]}")


def package(snapshot: str, base_archive: Path, base_sha256: str, out: Path, *, snaps=SNAPS,
            web=ROOT / "web", base_tag=None, allow_synthetic=False, strip=None, wide=None, wide_dome=None):
    """A release candidate: the digest-pinned base atlas, unchanged (its data notice included), plus
    this snapshot's files, in the deterministic zip layout of src/prepare_release.py."""
    import release_bundle as release
    release_require_wide = wide is None or strip is not None
    profile = ("combined-exact-landmark-strip-wide-dome" if wide_dome else
               "combined-exact-landmark-strip-wide" if wide else
               "combined-exact-landmark-strip" if strip else "combined-exact-landmark")
    release.require(release.sha256(base_archive) == base_sha256, "Base atlas archive does not match its pinned digest")
    payload = {}
    with ZipFile(base_archive) as zf:
        base_man = json.loads(zf.read("manifest.json"))
        release.require(base_man["profile"] == "combined-exact", "Base atlas must be the combined-exact profile")
        release.require(base_man["synthetic"] is False or allow_synthetic, "Synthetic base atlas")
        for name, f in base_man["files"].items():
            b = zf.read(name)
            release.require(sha256_bytes(b) == f["sha256"], f"Base file differs from its inventory: {name}")
            payload[name] = b
    base_names = set(payload)
    sd = snaps / snapshot / "data"
    snap = json.loads((snaps / snapshot / "snapshot.json").read_text())
    cov = json.loads((sd / "landmark-coverage.json").read_text())
    registry = json.loads((web / "layers.json").read_text())
    check_tile_colours(sd, registry, release.require)
    if not cov["synthetic"]:
        check_coverage_note(registry, cov, release.require)
    release.require(cov["synthetic"] == base_man["synthetic"], "Snapshot and base atlas differ in synthetic flag")
    for p in sorted(sd.rglob("*")):
        if p.is_file():
            name = f"data/{p.relative_to(sd).as_posix()}"
            release.require(name not in base_names, f"Snapshot file would replace a base atlas file: {name}")
            payload[name] = p.read_bytes()
    strip_meta = None
    if strip:
        # The experimental strip layer outside the analysis area (src/strip_layer.py): its own tiles,
        # boundary and metadata, checked against the viewer's legend like the landmark layers.
        import strip_layer
        strip_meta = strip_layer.check(Path(strip), registry, release.require, synthetic=bool(base_man["synthetic"]))
        for p in sorted((Path(strip) / "data").rglob("*")):
            if p.is_file():
                name = f"data/{p.relative_to(Path(strip) / 'data').as_posix()}"
                release.require(name not in payload, f"Strip file would replace another file: {name}")
                payload[name] = p.read_bytes()
    wide_meta = None
    if wide:
        # The experimental wide-area statue-tip search beyond the analysis area (src/wide_layer.py).
        import wide_layer
        release.require(release_require_wide, "The wide-area layer is packaged with the strip layer")
        wide_meta = wide_layer.check(Path(wide), registry, release.require, synthetic=bool(base_man["synthetic"]))
        for p in sorted((Path(wide) / "data").rglob("*")):
            if p.is_file():
                name = f"data/{p.relative_to(Path(wide) / 'data').as_posix()}"
                release.require(name not in payload, f"Wide-area file would replace another file: {name}")
                payload[name] = p.read_bytes()
    dome_meta = None
    if wide_dome:
        import wide_layer
        release.require(wide is not None, "The wide dome layer is packaged with the wide-area layer")
        dome_meta = wide_layer.check_dome(Path(wide_dome), registry, release.require, synthetic=bool(base_man["synthetic"]))
        for p in sorted((Path(wide_dome) / "data").rglob("*")):
            if p.is_file():
                name = f"data/{p.relative_to(Path(wide_dome) / 'data').as_posix()}"
                release.require(name not in payload, f"Wide dome file would replace another file: {name}")
                payload[name] = p.read_bytes()
    for lid in LAYERS:
        meta = json.loads(payload[f"data/{lid}.meta.json"])
        n = {z: 0 for z in meta["display"]["per_zoom"]}
        for name in payload:
            if name.startswith(f"data/tiles/{lid}/"):
                n[name.split("/")[3]] += 1
        release.require(n == {z: v["tiles"] for z, v in meta["display"]["per_zoom"].items()},
                        f"Tiles do not match the snapshot inventory: {lid}")
    release.files_for(profile, payload)
    models = {m["id"]: m for m in registry["models"]}
    legends = {lid: registry["classSets"][models[lid]["classes"]] for lid in release.PROFILES[profile]}
    overlays = {o["id"]: o for o in registry["overlays"]}
    for oid in release.EXTRA_TILES.get(profile, ()):
        legends[oid] = registry["classSets"][overlays[oid]["classes"]]
    prov = {"base_atlas": {"tag": base_tag, "sha256": base_sha256, "provenance": base_man["provenance"]},
            "landmark_snapshot": {"id": snapshot, "coverage_sha256": snap["coverage_sha256"],
                                  "regions": [{k: r[k] for k in ("id", "run_key", "observers_sha256", "verification")}
                                              for r in cov["regions"]],
                                  "model": cov["model"], "scoring": cov["scoring"], "resolution": cov["resolution"]}}
    if strip_meta:
        prov["strip_layer"] = {"layer": strip_meta["layer"], "version": strip_meta["version"],
                               "meta_sha256": sha256_bytes(payload[f"data/{strip_meta['layer']}.meta.json"]),
                               "inputs": strip_meta["inputs"], "run": {k: strip_meta["run"][k] for k in ("generated_utc", "commit", "code_sha256")}}
    if wide_meta:
        prov["wide_layer"] = {"layer": wide_meta["layer"], "version": wide_meta["version"],
                              "meta_sha256": sha256_bytes(payload[f"data/{wide_meta['layer']}.meta.json"]),
                              "inputs": wide_meta["inputs"], "run": wide_meta["run"]}
    if dome_meta:
        prov["wide_dome_layer"] = {"layer": dome_meta["layer"], "version": dome_meta["version"],
                                   "meta_sha256": sha256_bytes(payload[f"data/{dome_meta['layer']}.meta.json"]),
                                   "inputs": dome_meta["inputs"], "run": dome_meta["run"]}
    man = {"schema": 1, "synthetic": bool(base_man["synthetic"]), "profile": profile, "provenance": prov,
           "legends": legends,
           "files": {p: {"bytes": len(b), "sha256": sha256_bytes(b)} for p, b in sorted(payload.items())}}
    release.release_registry(web, man)
    payload["manifest.json"] = (json.dumps(man, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode()
    release.require(not out.exists(), f"Output already exists: {out}")
    tmp = out.with_name(out.name + ".partial")
    tmp.mkdir(parents=True)
    archive = tmp / release.ASSET
    with ZipFile(archive, "x") as zf:
        for name, b in sorted(payload.items()):
            zf.writestr(ZipInfo(name), b, compress_type=ZIP_DEFLATED)
    sha = release.sha256(archive)
    (tmp / f"{release.ASSET}.sha256").write_text(f"{sha}  {release.ASSET}\n")
    (tmp / "manifest.json").write_bytes(payload["manifest.json"])
    tmp.rename(out)
    print(f"Prepared {out / release.ASSET}: {len(payload)} files, {(out / release.ASSET).stat().st_size:,} bytes, "
          f"SHA-256 {sha}")
    return sha


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--snapshot", required=True)
    p = sub.add_parser("package")
    p.add_argument("--snapshot", required=True)
    p.add_argument("--base-archive", type=Path, required=True)
    p.add_argument("--base-sha256", required=True)
    p.add_argument("--base-tag", default=None)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--strip", type=Path, default=None, help="a built strip layer version (src/strip_layer.py)")
    p.add_argument("--wide", type=Path, default=None, help="a built wide-area layer version (src/wide_layer.py)")
    p.add_argument("--wide-dome", type=Path, default=None, help="a built wide dome layer version (wide_layer.build_dome)")
    a = ap.parse_args()
    if a.cmd == "build":
        build(a.snapshot)
    else:
        package(a.snapshot, a.base_archive, a.base_sha256, a.out, base_tag=a.base_tag, strip=a.strip, wide=a.wide, wide_dome=a.wide_dome)


if __name__ == "__main__":
    main()
