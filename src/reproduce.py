"""Two supported ways to reproduce landmark results (#2, #4). See docs/reproduce.md.

display: rebuild a snapshot's map tiles from the saved measurements (the landmark store), with this
    checkout's palette or another one. No sightline is computed and nothing saved is changed.
example: recompute one small fixed sample (the Capitol Square window, 1,156 observers) from the saved
    rasters, and compare every measurement with the digests in config/reproduce_example.json.

Both write only to a new --out directory.

Run (container):
  python -I src/reproduce.py display --snapshot snapshot-13 --out <new dir> [--registry <layers.json>]
  python -I src/reproduce.py example --out <new dir> [--engine shared-chords] [--saved <observers.npz>]
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = ROOT / "config/reproduce_example.json"
WINDOW = "square"


def fresh(out: Path) -> Path:
    if out.exists():
        raise SystemExit(f"{out} exists: choose a new directory")
    return out


# --- display --------------------------------------------------------------------------------------

def tile_indices(data: bytes) -> np.ndarray:
    """The class index of each pixel of a palette tile (which class, whatever its colour)."""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    if im.mode != "P":
        raise ValueError(f"not a palette tile (mode {im.mode})")
    return np.asarray(im)


def compare_tiles(new: Path, saved: Path) -> dict:
    """Bytes, and pixel classes where bytes differ (another palette changes bytes, not classes)."""
    a, b = ({p.relative_to(d).as_posix() for p in d.rglob("*.png")} for d in (new, saved))
    r = {"tiles": len(a), "missing": len(b - a), "unexpected": len(a - b), "identical_bytes": 0,
         "same_classes_other_bytes": 0, "different_classes": 0}
    for n in sorted(a & b):
        x, y = (new / n).read_bytes(), (saved / n).read_bytes()
        k = "identical_bytes" if x == y else \
            "same_classes_other_bytes" if np.array_equal(tile_indices(x), tile_indices(y)) else "different_classes"
        r[k] += 1
    return r


def display(snapshot: str, out: Path, *, registry=ROOT / "web/layers.json", store=None, snaps=None, compare=True,
            log=print) -> dict:
    import landmark_snapshot as N
    store, snaps = store or N.STORE, snaps or N.SNAPS
    fresh(out)
    saved = snaps / snapshot / "data"
    cov_path = saved / "landmark-coverage.json"
    if not cov_path.is_file():
        raise SystemExit(f"no saved {cov_path}: restore the recovery archive (docs/recovery.md)")
    recorded = json.loads((snaps / snapshot / "snapshot.json").read_text())["coverage_sha256"]
    if N.sha256_file(cov_path) != recorded:
        raise SystemExit(f"{cov_path} does not match the hash its snapshot recorded")
    cov = json.loads(cov_path.read_text())
    regions = [{"id": r["id"], "tiles": {t: {"content_sha256": h} for t, h in r["tiles"].items()}} for r in cov["regions"]]
    absent = [r["id"] for r in regions if not (store / "cells" / r["id"]).is_dir()]
    if absent:
        raise SystemExit(f"no saved measurements in {store} for {len(absent)} region(s), first {absent[0]}")
    t0 = time.perf_counter()
    A = N.assemble(regions, store, cov["scoring"]["display_weight"], cov["scoring"]["size_scale_deg2"])
    sets = json.loads(Path(registry).read_text())["classSets"]
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=out) as cache:
        N.render_tiles(A, sets, Path(cache), out, log=log)
    rec = {"snapshot": snapshot, "cell_files_verified": sum(len(r["tiles"]) for r in regions), "sightlines_computed": 0,
           "registry_sha256": N.sha256_file(Path(registry)), "seconds": round(time.perf_counter() - t0, 1)}
    if compare:
        rec["against_saved_tiles"] = compare_tiles(out / "tiles", saved / "tiles")
    (out / "display.json").write_text(json.dumps(rec, indent=1) + "\n")
    return rec


# --- example --------------------------------------------------------------------------------------

def field_digests(d: dict, fields) -> dict:
    """One digest per measured field: dtype, shape and bytes, so equal digests mean equal bits."""
    out = {}
    for f in fields:
        a = np.ascontiguousarray(d[f])
        if a.dtype.kind == "f":
            a = np.where(np.isnan(a), np.nan, a)                      # one NaN pattern
        out[f] = hashlib.sha256(f"{a.dtype} {a.shape} ".encode() + a.tobytes()).hexdigest()
    return out


def differences(d: dict, saved: dict, fields) -> dict:
    """Per field: identical, or how many values differ and by how much."""
    out = {}
    for f in fields:
        x, y = np.asarray(d[f]), np.asarray(saved[f])
        if x.shape != y.shape:
            out[f] = {"shape": [list(x.shape), list(y.shape)]}
        elif not np.array_equal(x, y, equal_nan=x.dtype.kind == "f"):
            same = (x == y) | ((x != x) & (y != y))
            gap = np.abs(x.astype(float) - y.astype(float))[~same]
            out[f] = {"values_differing": int((~same).sum()), "of": int(x.size), "max_abs_difference": float(np.nanmax(gap)) if np.isfinite(gap).any() else None}
        else:
            out[f] = "identical"
    return out


def example(out: Path, *, engine="shared-chords", workers=2, saved: Path | None = None, record=False) -> dict:
    import landmark_preflight
    import landmark_batch as B
    if engine == "compiled-scan":
        import landmark_scan  # noqa: F401  (adds the engine to the runner)
    fresh(out)
    want = None if record else json.loads(EXPECTED.read_text())
    try:
        landmark_preflight.check(ROOT)
    except ValueError as e:
        raise SystemExit(f"The saved rasters are not ready (docs/recovery.md, docs/landmark-reproduction.md):\n{e}")
    win = B.load_windows()[WINDOW]
    P = B.Prepared(win, sample=True)
    # The rasters and the outline. A manifest also holds dates, so an identical rerun changes its hash.
    inputs = {k: v["sha256"] for k, v in P.inputs.items() if isinstance(v, dict) and "sha256" in v and not k.endswith("_manifest")}
    fields = [f for f in B.FIELDS if f != "seconds"]                  # timings are not a result
    out.mkdir(parents=True)
    run = B.run(P, out / "run", engine=engine, workers=workers, batch_size=win["batch_size"])
    d = B.merge(P, out / "run")
    got = field_digests(d, fields)
    rec = {"window": WINDOW, "observers": int(d["idx"].size), "evaluated": int((d["status"] == B.EVALUATED).sum()),
           "engine": engine, "render_s": round(run["render_wall_s"], 1), "inputs_sha256": inputs, "field_sha256": got}
    if record:
        EXPECTED.write_text(json.dumps({k: rec[k] for k in ("window", "observers", "evaluated", "inputs_sha256", "field_sha256")},
                                       indent=1) + "\n")
    else:
        rec["inputs_match"] = inputs == want["inputs_sha256"]
        rec["bit_identical"] = got == want["field_sha256"]
        rec["fields_differing"] = [f for f in fields if got[f] != want["field_sha256"][f]]
    if saved:
        with np.load(saved) as z:
            rec["against_saved_run"] = differences(d, {f: z[f] for f in fields}, fields)
    (out / "example.json").write_text(json.dumps(rec, indent=1) + "\n")
    return rec


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("display", help="rebuild a snapshot's tiles from saved measurements")
    p.add_argument("--snapshot", default="snapshot-13")
    p.add_argument("--registry", type=Path, default=ROOT / "web/layers.json", help="another layers.json to try a palette")
    p.add_argument("--out", type=Path, required=True)
    q = sub.add_parser("example", help="recompute one bounded sample and compare it")
    q.add_argument("--engine", choices=("reference", "shared-chords", "compiled-scan"), default="shared-chords")
    q.add_argument("--workers", type=int, default=2)
    q.add_argument("--saved", type=Path, help="a saved run's observers.npz, for the size of any difference")
    q.add_argument("--record", action="store_true", help="maintainers: write the expected digests instead")
    q.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    if a.cmd == "display":
        r = display(a.snapshot, a.out, registry=a.registry)
        print(json.dumps(r, indent=1))
        c = r["against_saved_tiles"]
        if c["missing"] or c["unexpected"] or c["different_classes"]:
            raise SystemExit("The rebuilt tiles show different classes from the saved snapshot.")
        print("Same classes as the saved snapshot in every tile" + ("; bytes identical." if c["identical_bytes"] == c["tiles"] else
              f"; {c['same_classes_other_bytes']} tiles differ in bytes only (palette or PNG encoder)."))
        return
    r = example(a.out, engine=a.engine, workers=a.workers, saved=a.saved, record=a.record)
    print(json.dumps(r, indent=1))
    if a.record:
        print(f"Recorded {EXPECTED}")
    elif not r["inputs_match"]:
        raise SystemExit("The input rasters are not the ones the digests were recorded from: the comparison means nothing.")
    elif not r["bit_identical"]:
        raise SystemExit("Not bit-identical. Use --saved to see how large the differences are; no tolerance has been set.")
    else:
        print("Bit-identical to the recorded example.")


if __name__ == "__main__":
    main()
