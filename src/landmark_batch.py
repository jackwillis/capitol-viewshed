"""Resumable observer-batch runner for the landmark-extent windows (#13). Research only.

It calls the unchanged renderer (`landmark_extent.view`) on run_windows' observer grid and
saves, per observer, each part's reference and visible solid angle and ray counts, so any
later score or weight change needs no visibility recomputation.

* Preparation (verified inputs, Capitol mask, surfaces, observer grid) is done once, in the
  parent, exactly as `landmark_extent.run_windows` does it, and timed separately.
* The grid is cut into fixed batches of grid cells. Each batch is written atomically
  (temporary file, fsync, rename) by the worker that computed it, with the run key.
* A run directory has one run key: the SHA-256 of the code, input hashes, model settings,
  window, sample, scenario and engine. A rerun into the same directory skips batches already
  saved under that key and refuses a directory written under another key.
* `--engine serial` is the reference: one process, a plain loop over the same cells.

Run: scripts/in-container.sh python -I src/landmark_batch.py --window square --sample --workers 6
Writes data/derived/landmark_extent/batch/<window>/<run>/ (gitignored, #8).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import resource
import signal
import sys
import time
import tomllib
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import landmark_extent as L  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GROUPS = [L.NAMES[p] for p in L.PARTS] + [L.DOME_GROUP, "whole Capitol"]
EVALUATED, EYE_INSIDE, IN_MASK = 0, 1, 2
STATUS = {EVALUATED: "evaluated", EYE_INSIDE: "eye inside the surface", IN_MASK: "in the Capitol mask"}
CODE = ("src/landmark_extent.py", "src/solid_column.py", "src/terrain_los.py", "src/landmark_batch.py",
        "src/landmark_fast.py")
FIELDS = ("idx", "status", "water", "tip", "eye_z", "ref_deg2", "vis_deg2", "ref_rays", "vis_rays",
          "subset_violations", "rays", "step_deg", "seconds")


def sha256_file(p: Path) -> str:
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=float)


# --- engines ----------------------------------------------------------------------------------
# An engine is view(full, ref, dem, mask, tr, ox, oy, eye, cc, axis_xy, bands, res_ft) -> metrics.
# "reference" is the unchanged renderer; "shared-chords" walks each ray once for both scenes.
def engine_view(name):
    if name == "reference":
        return L.view
    if name == "shared-chords":
        from landmark_fast import view_shared
        return view_shared
    raise SystemExit(f"unknown engine {name}")


# --- preparation ------------------------------------------------------------------------------

def load_windows(path=ROOT / "config/landmark_batch.toml"):
    cfg = tomllib.loads(Path(path).read_text())
    d = cfg["defaults"]
    return {w["key"]: {**d, **w} for w in cfg["windows"]}


class Prepared:
    """Everything a worker needs, built once in the parent (shared with forked workers)."""

    def __init__(self, win: dict, *, sample: bool, scenario: str | None = None, sample_every=None):
        t0 = time.perf_counter()
        self.cfg = tomllib.loads((ROOT / "config/landmark_extent.toml").read_text())
        if win["key"] == "square":
            ref = self.cfg["windows"][0]
            if (ref["bounds"], ref["stride_cells"], ref["res_ft"]) != (win["bounds"], win["stride_cells"],
                                                                         win["res_ft"]):
                raise SystemExit("square window differs from config/landmark_extent.toml")
        I = L.Inputs()
        X = L.context(self.cfg, I)
        g = X["g"]
        _, poly, _ = L.capitol_mask((1, 1), I.tr, ROOT / g["osm"], g["osm_way"], 0)
        pb = poly.bounds
        x0, y0, x1, y1 = win["bounds"]
        # As run_windows: read the window joined with the Capitol's bounds, plus 30 ft.
        arr, tr = I.window(min(x0, pb[0]) - 30, min(y0, pb[1]) - 30, max(x1, pb[2]) + 30, max(y1, pb[3]) + 30)
        mask, _, _ = L.capitol_mask(arr["dem"].shape, tr, ROOT / g["osm"], g["osm_way"], g["mask_grow_cells"])
        self.scenario = scenario or win["scenario"]
        surf, _ = L.build_surfaces(arr, tr, mask, X["txy"], X["cap_r"], self.scenario.endswith("removed"))
        s = surf[self.scenario]
        self.full, self.ref, self.dem, self.layer, self.mask, self.tr = s["full"], s["ref"], arr["dem"], \
            arr["layer"], mask, tr
        del surf, arr
        self.eye, self.cc, self.axis_xy, self.bands = X["eye"], X["cc"], X["axis_xy"], X["bands"]
        self.res_ft = win["res_ft"]
        st = win["stride_cells"]
        c0, r0 = int((x0 - tr.c) // tr.a), int((tr.f - y1) // tr.a)
        c1, r1 = int((x1 - tr.c) // tr.a), int((tr.f - y0) // tr.a)
        self.rows, self.cols = np.arange(r0, r1, st), np.arange(c0, c1, st)
        self.grid_shape = (len(self.rows), len(self.cols))
        ii, jj = np.meshgrid(np.arange(len(self.rows)), np.arange(len(self.cols)), indexing="ij")
        keep = np.ones(self.grid_shape, bool)
        self.sample_every = (sample_every or win["sample_every"]) if sample else 1
        if sample:
            keep = (ii % self.sample_every == 0) & (jj % self.sample_every == 0)
        self.cells = np.flatnonzero(keep.ravel())             # flat grid indices, row-major
        inputs = dict(I.inputs)
        inputs["osm_outline"] = {"path": g["osm"], "sha256": sha256_file(ROOT / g["osm"])}
        self.water = None
        if win.get("tag_water"):
            wp = ROOT / "data/derived/slice1/_water.npy"
            inputs["water_mask"] = {"path": str(wp.relative_to(ROOT)), "sha256": sha256_file(wp)}
            W = np.load(wp, mmap_mode="r")
            gr0, gc0 = int(round((tr.f - I.tr.f) / I.tr.e)), int(round((tr.c - I.tr.c) / I.tr.a))
            self.water = np.asarray(W[gr0:gr0 + self.dem.shape[0], gc0:gc0 + self.dem.shape[1]])
        self.model = {"eye_ft": self.eye, "curvature_refraction": self.cc, "axis_xy": list(self.axis_xy),
                      "bands": [[L.NAMES[c], *v] for c, *v in self.bands], "cap_radius_ft": X["cap_r"],
                      "mask_grow_cells": g["mask_grow_cells"], "osm_way": g["osm_way"],
                      "target": self.cfg["target"]}
        self.window = {k: win[k] for k in ("key", "name", "bounds", "stride_cells", "res_ft")}
        self.window["tag_water"] = bool(win.get("tag_water"))
        self.window["grid_shape"] = list(self.grid_shape)
        self.window["grid_origin_cell"] = [int(r0), int(c0)]
        self.window["read_window_shape"] = list(self.dem.shape)
        self.window["read_window_transform"] = list(tr)[:6]
        self.inputs = inputs
        self.prep_seconds = time.perf_counter() - t0

    def observer(self, k):
        i, j = divmod(int(k), self.grid_shape[1])
        r, c = int(self.rows[i]), int(self.cols[j])
        return r, c, self.tr.c + self.tr.a * (c + 0.5), self.tr.f + self.tr.e * (r + 0.5)


def run_key(P: Prepared, engine: str, batch_size: int) -> tuple[str, dict]:
    spec = {"code_sha256": {p: sha256_file(ROOT / p) for p in CODE}, "inputs": P.inputs, "model": P.model,
            "window": P.window, "scenario": P.scenario, "sample_every": P.sample_every,
            "cells": int(P.cells.size), "engine": engine, "batch_size": batch_size,
            "groups": GROUPS}
    return hashlib.sha256(canonical(spec).encode()).hexdigest(), spec


# --- computation ------------------------------------------------------------------------------

_P: Prepared | None = None      # set in the parent before forking


def compute_batch(P: Prepared, cells: np.ndarray, engine: str) -> dict:
    view = engine_view(engine)
    n, G = len(cells), len(GROUPS)
    out = {"idx": np.asarray(cells, np.int64), "status": np.zeros(n, np.uint8), "water": np.zeros(n, bool), "tip": np.zeros(n, np.uint8),
           "eye_z": np.full(n, np.nan), "ref_deg2": np.full((n, G), np.nan), "vis_deg2": np.full((n, G), np.nan),
           "ref_rays": np.zeros((n, G), np.int64), "vis_rays": np.zeros((n, G), np.int64),
           "subset_violations": np.zeros(n, np.int64), "rays": np.zeros(n, np.int64),
           "step_deg": np.full((n, 2), np.nan), "seconds": np.zeros(n)}
    for q, k in enumerate(cells):
        r, c, ox, oy = P.observer(k)
        out["tip"][q] = P.layer[r, c]
        out["water"][q] = P.water is not None and bool(P.water[r, c])   # a tag only: water is rendered
        if P.full[r, c] - P.dem[r, c] > P.eye:
            out["status"][q] = EYE_INSIDE
            continue
        if P.mask[r, c]:
            out["status"][q] = IN_MASK
            continue
        t0 = time.perf_counter()
        m, _ = view(P.full, P.ref, P.dem, P.mask, P.tr, ox, oy, P.eye, P.cc, P.axis_xy, P.bands, P.res_ft)
        out["seconds"][q] = time.perf_counter() - t0
        out["eye_z"][q] = m["eye_z"]
        for g, name in enumerate(GROUPS):
            e = m["parts"][name]
            out["ref_deg2"][q, g], out["vis_deg2"][q, g] = e["ref_deg2"], e["visible_deg2"]
            out["ref_rays"][q, g], out["vis_rays"][q, g] = e["ref_rays"], e["visible_rays"]
        out["subset_violations"][q] = m["subset_violations"]
        out["rays"][q] = m["rays"]
        out["step_deg"][q] = m["step_deg"]
    return out


def batch_path(run_dir: Path, b: int) -> Path:
    return run_dir / "batches" / f"b{b:05d}.npz"


def save_atomic(path: Path, key: str, data: dict):
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    with open(tmp, "wb") as f:
        np.savez(f, run_key=np.array(key), **data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def load_batch(path: Path, key: str, cells: np.ndarray):
    """A saved batch if it is complete and was written under this run key, else None."""
    try:
        with np.load(path) as z:
            if str(z["run_key"]) != key or not np.array_equal(z["idx"], cells):
                return None
            return {f: z[f] for f in FIELDS}
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):   # missing, torn or foreign
        return None


def _worker(args):
    b, cells, engine, run_dir, key, delay = args
    t0 = time.perf_counter()
    data = compute_batch(_P, cells, engine)
    if delay:
        time.sleep(delay)
    save_atomic(batch_path(Path(run_dir), b), key, data)
    return b, time.perf_counter() - t0, int((data["status"] == EVALUATED).sum())


def run(P: Prepared, run_dir: Path, *, engine="reference", workers=1, batch_size=16, stop_after=None,
        delay=0.0, log=print) -> dict:
    """Compute every batch not already saved under this run's key; return the run record."""
    global _P
    key, spec = run_key(P, engine, batch_size)
    (run_dir / "batches").mkdir(parents=True, exist_ok=True)
    keyfile = run_dir / "run.json"
    if keyfile.exists():
        old = json.loads(keyfile.read_text())
        if old["run_key"] != key:
            raise SystemExit(f"{run_dir} holds a run with another key ({old['run_key'][:12]}); use a new directory")
    else:
        keyfile.write_text(json.dumps({"run_key": key, "spec": spec,
                                       "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                       "git_commit": os.environ.get("GIT_COMMIT")}, indent=1, default=float))
    for t in (run_dir / "batches").glob("*.tmp*"):
        t.unlink()                                                    # leftovers of an interrupted write
    chunks = [P.cells[i:i + batch_size] for i in range(0, P.cells.size, batch_size)]
    pending = [b for b, cells in enumerate(chunks) if load_batch(batch_path(run_dir, b), key, cells) is None]
    reused = len(chunks) - len(pending)
    if stop_after is not None:
        pending = pending[:stop_after]
    log(f"{P.window['key']}: {len(chunks)} batches ({P.cells.size} cells), {reused} already saved, "
        f"{len(pending)} to compute, {workers} worker(s), engine {engine}")
    _P = P
    t0 = time.perf_counter()
    done = []
    tasks = [(b, chunks[b], engine, str(run_dir), key, delay) for b in pending]
    if workers == 1:
        for t in tasks:
            done.append(_worker(t))
    else:
        import multiprocessing as mp
        ctx = mp.get_context("fork")
        with ctx.Pool(workers, initializer=signal.signal, initargs=(signal.SIGINT, signal.SIG_IGN)) as pool:
            for i, res in enumerate(pool.imap_unordered(_worker, tasks)):
                done.append(res)
                if (i + 1) % max(1, len(tasks) // 10) == 0:
                    log(f"  {i + 1}/{len(tasks)} batches, {time.perf_counter() - t0:.0f} s", flush=True)
    wall = time.perf_counter() - t0
    return {"run_key": key, "batches_total": len(chunks), "batches_reused": reused,
            "batches_computed": len(done), "render_wall_s": wall, "workers": workers, "engine": engine,
            "batch_size": batch_size, "evaluated_this_call": sum(d[2] for d in done),
            "batch_seconds": sorted(d[1] for d in done)}


def merge(P: Prepared, run_dir: Path) -> dict | None:
    """All batches of a run, in grid order, or None if any is missing."""
    key = json.loads((run_dir / "run.json").read_text())["run_key"]
    bs = json.loads((run_dir / "run.json").read_text())["spec"]["batch_size"]
    parts = []
    for b, i in enumerate(range(0, P.cells.size, bs)):
        d = load_batch(batch_path(run_dir, b), key, P.cells[i:i + bs])
        if d is None:
            return None
        parts.append(d)
    return {f: np.concatenate([p[f] for p in parts]) for f in FIELDS}


def fraction(d: dict, group=L.DOME_GROUP) -> np.ndarray:
    g = GROUPS.index(group)
    ref, vis = d["ref_deg2"][:, g], d["vis_deg2"][:, g]
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(ref > 0, vis / ref, np.nan)


def window_arrays(P: Prepared, d: dict):
    """frac, bits and tip on the grid, as run_windows writes them (NaN where not evaluated)."""
    frac = np.full(P.grid_shape, np.nan, np.float32)
    bits = np.zeros(P.grid_shape, np.uint8)
    tip = np.zeros(P.grid_shape, np.uint8)
    ev = d["status"] == EVALUATED
    f = fraction(d)
    flat_f, flat_b, flat_t = frac.reshape(-1), bits.reshape(-1), tip.reshape(-1)
    flat_t[d["idx"]] = d["tip"]
    flat_f[d["idx"][ev]] = f[ev]
    for k, p in enumerate(L.UPPER):
        g = GROUPS.index(L.NAMES[p])
        ref, vis, vr = d["ref_deg2"][:, g], d["vis_deg2"][:, g], d["vis_rays"][:, g]
        with np.errstate(invalid="ignore", divide="ignore"):
            fr = np.where(ref > 0, vis / ref, np.nan)
        seen = np.array([L.visibility_word(None if not np.isfinite(x) else float(x), int(n))
                         in ("clear", "partly visible") for x, n in zip(fr, vr)], bool)
        flat_b[d["idx"][ev & seen]] |= np.uint8(1 << k)
    return frac, bits, tip


def finish(P: Prepared, run_dir: Path, rec: dict) -> dict:
    d = merge(P, run_dir)
    if d is None:
        rec["complete"] = False
        return rec
    np.savez_compressed(run_dir / "observers.npz", groups=np.array(GROUPS), **d)
    frac, bits, tip = window_arrays(P, d)
    n = int((d["status"] == EVALUATED).sum())
    sel = np.zeros(P.grid_shape, bool)
    sel.reshape(-1)[P.cells] = True
    summ = L.window_summary(np.where(sel, frac, np.nan), bits, tip, n, float(d["seconds"].sum()))
    st = {STATUS[s]: int((d["status"] == s).sum()) for s in STATUS}
    if P.water is not None:
        st["of which evaluated on water"] = int((d["water"] & (d["status"] == EVALUATED)).sum())
    rec.update(complete=True, observers=st, cells=int(P.cells.size), summary=summ,
               render_cpu_s_sum=float(d["seconds"].sum()), subset_violations=int(d["subset_violations"].sum()),
               rays_total=int(d["rays"].sum()))
    if rec["render_wall_s"] > 0 and rec["batches_reused"] == 0:
        rec["observers_per_s"] = n / rec["render_wall_s"]
    return rec


def windows_reference(win: dict, sample: bool, out_dir: Path) -> dict:
    """The unchanged serial path: landmark_extent.run_windows on this window alone. With
    `sample`, stride_cells * sample_every gives exactly the sample's observers. Note that
    run_windows has no water tag; it renders water cells like any other, as the batch runner does."""
    import copy
    cfg = tomllib.loads((ROOT / "config/landmark_extent.toml").read_text())
    I = L.Inputs()
    X = L.context(cfg, I)
    _, poly, _ = L.capitol_mask((1, 1), I.tr, ROOT / X["g"]["osm"], X["g"]["osm_way"], 0)
    w = {"name": f"{win['key']} reference", "bounds": win["bounds"], "res_ft": win["res_ft"],
         "stride_cells": win["stride_cells"] * (win["sample_every"] if sample else 1)}
    c = copy.deepcopy(cfg)
    c["windows"] = [w]
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    res = L.run_windows(c, I, poly, X["g"], X["txy"], X["cap_r"], X["axis_xy"], X["bands"], X["eye"], X["cc"],
                        out_dir)
    rec = {"window": w, "inputs": I.inputs, "code_sha256": {p: sha256_file(ROOT / p) for p in CODE[:3]},
           "git_commit": os.environ.get("GIT_COMMIT"), "total_s": time.perf_counter() - t0,
           "result": res[w["name"]], "tif": str((out_dir / f"window_{win['key']}.tif").relative_to(ROOT))}
    (out_dir / "reference.json").write_text(json.dumps(rec, indent=1, default=float))
    return rec


def compare_runs(P: Prepared, a: Path, b: Path) -> dict:
    """Exact comparison of two runs' observer records (timings excluded)."""
    da, db = merge(P, a), merge(P, b)
    if da is None or db is None:
        return {"complete": False}
    out = {"complete": True, "observers": int(da["idx"].size)}
    for f in FIELDS:
        if f == "seconds":
            continue
        x, y = da[f], db[f]
        same = np.array_equal(x, y, equal_nan=x.dtype.kind == "f")
        out[f] = "identical" if same else {"max_abs_diff": float(np.nanmax(np.abs(x.astype(float) - y)))}
    out["all_identical"] = all(v == "identical" for k, v in out.items() if k in FIELDS)
    return out


def compare_reference(P: Prepared, run_dir: Path, tif: Path) -> dict:
    """A run against run_windows' GeoTIFF (dome fraction, part bitmask, tip class)."""
    import rasterio
    d = merge(P, run_dir)
    frac, bits, tip = window_arrays(P, d)
    with rasterio.open(tif) as t:
        rf, rb, rt = t.read(1), t.read(2).astype(np.uint8), t.read(3).astype(np.uint8)
    step = int(round(t.transform.a / P.tr.a)) // P.window["stride_cells"]
    frac, bits, tip = frac[::step, ::step], bits[::step, ::step], tip[::step, ::step]
    if frac.shape != rf.shape:
        return {"shape_mismatch": [list(frac.shape), list(rf.shape)]}
    cmp = np.ones(rf.shape, bool)
    both = np.isfinite(frac) & np.isfinite(rf)
    f32 = frac.astype(np.float32)
    return {"cells": int(rf.size), "evaluated_water_cells": int(d["water"][d["status"] == EVALUATED].sum()),
            "tip_identical": bool(np.array_equal(tip[cmp], rt[cmp])),
            "evaluated_same_cells": bool(np.array_equal(np.isfinite(frac) & cmp, np.isfinite(rf) & cmp)),
            "bits_identical": bool(np.array_equal(bits[cmp], rb[cmp])),
            "fraction_identical_float32": bool(np.array_equal(f32[both], rf[both])),
            "fraction_max_abs_diff": float(np.abs(f32[both] - rf[both]).max()) if both.any() else 0.0}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--window", required=True)
    ap.add_argument("--sample", action="store_true", help="the fixed sample (every sample_every-th row and column)")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--engine", default="reference")
    ap.add_argument("--serial", action="store_true", help="reference: one process, no pool (same batch files)")
    ap.add_argument("--batch-size", type=int, default=None)
    ap.add_argument("--run", default=None, help="run directory name (default from the settings)")
    ap.add_argument("--stop-after", type=int, default=None, help="compute at most N batches, then stop (trial)")
    ap.add_argument("--delay", type=float, default=0.0, help="seconds to sleep before each save (interrupt trials)")
    ap.add_argument("--scenario", default=None)
    ap.add_argument("--windows-reference", action="store_true",
                    help="run landmark_extent.run_windows on this window (or its sample) as the serial reference")
    ap.add_argument("--compare", nargs=2, metavar=("RUN_A", "RUN_B"),
                    help="compare two run directories (names under this window), or a run and a reference .tif")
    a = ap.parse_args()
    win = load_windows()[a.window]
    base = ROOT / "data/derived/landmark_extent/batch" / a.window
    if a.windows_reference:
        rec = windows_reference(win, a.sample, base / ("reference_sample" if a.sample else "reference_full"))
        print(json.dumps(rec["result"], indent=1))
        return
    bs = a.batch_size or win["batch_size"]
    P = Prepared(win, sample=a.sample, scenario=a.scenario)
    if a.compare:
        x, y = (Path(p) if Path(p).is_absolute() else base / p for p in a.compare)
        res = compare_reference(P, x, y) if y.suffix == ".tif" else compare_runs(P, x, y)
        res.update(a=str(x.relative_to(ROOT)), b=str(y.relative_to(ROOT)))
        print(json.dumps(res, indent=1))
        with open(base / "comparisons.jsonl", "a") as f:
            f.write(canonical({**res, "utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}) + "\n")
        return
    name = a.run or f"{'sample' if a.sample else 'full'}_{a.engine}_w{1 if a.serial else a.workers}_b{bs}"
    run_dir = base / name
    print(f"prepared {a.window} in {P.prep_seconds:.1f} s: grid {P.grid_shape}, {P.cells.size} cells; -> {run_dir}",
          flush=True)
    rec = run(P, run_dir, engine=a.engine, workers=1 if a.serial else a.workers, batch_size=bs,
              stop_after=a.stop_after, delay=a.delay)
    rec["prep_s"] = P.prep_seconds
    rec = finish(P, run_dir, rec)
    rec["max_rss_bytes"] = {"parent": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024,
                            "largest_child": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * 1024}
    rec["finished_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rec["cpu_count"] = os.cpu_count()
    calls = run_dir / "calls.jsonl"
    with open(calls, "a") as f:
        f.write(canonical(rec) + "\n")
    if rec["complete"]:
        print(f"complete: {rec['observers']}; render wall {rec['render_wall_s']:.1f} s"
              + (f", {rec['observers_per_s']:.2f} observers/s" if "observers_per_s" in rec else "")
              + f"; subset violations {rec['subset_violations']}", flush=True)
    else:
        print(f"incomplete: {rec['batches_computed']} batches computed this call; rerun to resume", flush=True)


if __name__ == "__main__":
    main()
