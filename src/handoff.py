"""The Slice 1 -> Slice 2 handoff: what a terrain run must contain before
another stage may combine its results with new ones (issue #4).

Rules
- Source of truth: the parameters recorded in the Slice 1 manifest, not the
  current config file. If a current config is given, the parameters that
  determine the terrain result must equal the recorded ones, or the load is
  refused with the differences named. Other settings (sensitivity, display,
  validation) do not affect the reused artefacts and are not compared.
- Eye height is one of those parameters: the saved terrain classes were made at
  the recorded height. The needed-height raster could be reclassified at a new
  height, but that is not done here, so a different height is refused rather
  than silently combined.
- Required artefacts (DEM, terrain classes, water mask) must be listed in the
  manifest with their SHA-256, exist, and match.
- They must share one grid: shape, CRS and transform; the classes and mask must
  have the expected dtype and values.
- A run is complete only if its manifest says so; the manifest is written last
  and atomically.
- A manifest lists only the files the run itself wrote, so a stale file left in
  the directory by an earlier run is never recorded as this run's output.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
import rasterio.transform

MANIFEST_FORMAT = 2
REQUIRED = {"dem": "dem_1.5ft.tif", "terrain_classes": "terrain_only_classes_1.5ft.tif",
            "water_mask": "_water.npy"}
# Settings that determine the reused terrain artefacts.
RESULT_PARAMS = (("area",), ("target", "x"), ("target", "y"), ("target", "z"),
                 ("model", "eye_height_ft"), ("model", "curvature_refraction"), ("model", "native_cell_ft"))
TERRAIN_CLASS_VALUES = {1, 2, 3, 4}


class HandoffError(RuntimeError):
    """The recorded run cannot be combined with this one."""


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# Which script writes each run directory's manifest: named in recovery hints.
PRODUCERS = {"slice1": "src/slice1.py", "slice2": "src/slice2.py", "solid_column": "src/solid_column_full.py"}


def _hint(manifest: Path) -> str:
    return f"rerun {PRODUCERS.get(manifest.parent.name, 'the stage that wrote ' + str(manifest))}"


def read_manifest(manifest: Path) -> dict:
    """A run manifest that exists, parses and marks its run complete."""
    manifest = Path(manifest)
    if not manifest.exists():
        raise HandoffError(f"{manifest} is missing: that run did not complete; {_hint(manifest)}")
    try:
        man = json.loads(manifest.read_text())
    except json.JSONDecodeError as e:
        raise HandoffError(f"{manifest} is not valid JSON ({e}); {_hint(manifest)}") from e
    if man.get("complete") is not True:
        raise HandoffError(f"{manifest} does not mark its run complete; {_hint(manifest)}")
    return man


def require_listed(manifest: Path, name: str, path: Path | None = None) -> str:
    """Stale-read guard for consumers of a run's outputs: `name` must be listed in
    the (complete) manifest, exist beside it (or at `path`) and match the recorded
    SHA-256. Returns that hash. Hashing is streamed (1 MiB blocks), and not cached:
    file timestamps are too coarse to prove a file unchanged."""
    manifest = Path(manifest)
    p = Path(path) if path is not None else manifest.parent / name
    rec = read_manifest(manifest).get("outputs", {}).get(name)
    if rec is None:
        raise HandoffError(f"{p} is not listed in {manifest}: it was not written by the current run "
                           f"(stale or foreign); {_hint(manifest)}, or delete the file")
    if not p.exists():
        raise HandoffError(f"{p} is listed in {manifest} but missing; {_hint(manifest)}")
    if sha256(p) != rec["sha256"]:
        raise HandoffError(f"{p} does not match {manifest} (modified, or left from another run); "
                           f"{_hint(manifest)} so the file and its manifest agree")
    return rec["sha256"]


def require_slice1_artefact(slice2_manifest: Path, slice1_manifest: Path, key: str) -> str:
    """A Slice 1 file read next to Slice 2 outputs: it must match the current Slice 1
    manifest (require_listed) and be the very file the Slice 2 run consumed, so a
    Slice 1 rerun after Slice 2 is not silently mixed with the older Slice 2 outputs."""
    name = REQUIRED[key]
    h = require_listed(slice1_manifest, name)
    rec = read_manifest(slice2_manifest).get("inputs", {}).get("slice1_run", {}).get("artefacts", {}).get(key)
    if rec is None or rec["sha256"] != h:
        raise HandoffError(f"{Path(slice1_manifest).parent / name} is not the {key} the Slice 2 run in "
                           f"{slice2_manifest} was made from (Slice 1 was rerun since); rerun src/slice2.py")
    return h


def record_outputs(paths) -> dict:
    """Manifest entries for exactly the files a run wrote (no directory scan)."""
    out = {}
    for p in sorted(set(Path(p) for p in paths), key=lambda p: p.name):
        if not p.exists():
            raise FileNotFoundError(f"declared output {p} was not written")
        out[p.name] = {"bytes": p.stat().st_size, "sha256": sha256(p)}
    return out


def write_manifest(out_dir: Path, manifest: dict) -> Path:
    """Write the manifest last and atomically; it marks the run complete."""
    m = dict(manifest, manifest_format=MANIFEST_FORMAT, complete=True)
    p = Path(out_dir) / "manifest.json"
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(m, indent=2, default=str) + "\n")
    os.replace(tmp, p)
    return p


def unlisted_files(out_dir: Path, manifest: dict, patterns=("*.tif", "*.npy")) -> list[str]:
    """Files in the directory that the manifest does not list (stale, or foreign)."""
    listed = set(manifest.get("outputs", {}))
    return sorted(p.name for pat in patterns for p in Path(out_dir).glob(pat) if p.name not in listed)


def _get(d, path):
    for k in path:
        d = d[k]
    return d


@dataclass
class TerrainRun:
    dem: np.ndarray
    terrain_classes: np.ndarray
    water: np.ndarray
    transform: object
    crs: object
    config: dict                    # as recorded by the run: the source of truth
    manifest_sha256: str
    generated_utc: str
    artefacts: dict                 # name -> {"path", "sha256"}
    unlisted: list

    @property
    def target(self):
        t = self.config["target"]
        return t["x"], t["y"], t["z"]

    @property
    def eye_height_ft(self):
        return self.config["model"]["eye_height_ft"]

    @property
    def curvature(self):
        return self.config["model"]["curvature_refraction"]

    def provenance(self) -> dict:
        return {"slice1_manifest_sha256": self.manifest_sha256, "slice1_generated_utc": self.generated_utc,
                "artefacts": self.artefacts, "parameters_from": "slice1 manifest",
                "unlisted_files_in_slice1_dir": self.unlisted}


def load_terrain_run(slice1_dir: Path, requested_config: dict | None = None) -> TerrainRun:
    d = Path(slice1_dir)
    mp = d / "manifest.json"
    if not mp.exists():
        raise HandoffError(f"{mp} is missing: the Slice 1 run did not complete; rerun src/slice1.py")
    try:
        man = json.loads(mp.read_text())
    except json.JSONDecodeError as e:
        raise HandoffError(f"{mp} is not valid JSON ({e}); rerun src/slice1.py") from e
    if man.get("manifest_format") != MANIFEST_FORMAT or man.get("complete") is not True:
        raise HandoffError(f"{mp} is not a complete format-{MANIFEST_FORMAT} manifest "
                           "(older runs do not record the water mask); rerun src/slice1.py")
    cfg = man["config"]
    if requested_config is not None:
        diffs = []
        for path in RESULT_PARAMS:
            try:
                a, b = _get(cfg, path), _get(requested_config, path)
            except KeyError as e:
                diffs.append(f"{'.'.join(path)}: missing ({e})")
                continue
            if a != b:
                diffs.append(f"{'.'.join(path)}: run has {a!r}, current config has {b!r}")
        if diffs:
            raise HandoffError("the Slice 1 run was made with different settings; rerun src/slice1.py "
                               "(or point --slice1-config at the run's settings): " + "; ".join(diffs))
    arts = {}
    for name, fn in REQUIRED.items():
        rec = man.get("outputs", {}).get(fn)
        p = d / fn
        if rec is None:
            raise HandoffError(f"{fn} is not listed in {mp}")
        if not p.exists():
            raise HandoffError(f"{p} is listed in the manifest but missing")
        h = sha256(p)
        if h != rec["sha256"]:
            raise HandoffError(f"{p} does not match the Slice 1 manifest (modified, or from another run)")
        arts[name] = {"path": str(p), "sha256": h}
    with rasterio.open(d / REQUIRED["dem"]) as s:
        dem, tr, crs = s.read(1), s.transform, s.crs
    with rasterio.open(d / REQUIRED["terrain_classes"]) as s:
        if (s.height, s.width) != dem.shape or s.transform != tr or s.crs != crs:
            raise HandoffError(f"terrain classes grid {s.height}x{s.width} {s.transform} {s.crs} "
                               f"does not match the DEM grid {dem.shape} {tr} {crs}")
        terr = s.read(1)
    if terr.dtype != np.uint8 or not set(np.unique(terr).tolist()) <= TERRAIN_CLASS_VALUES:
        raise HandoffError(f"terrain classes have dtype {terr.dtype} / values outside {sorted(TERRAIN_CLASS_VALUES)}")
    water = np.load(d / REQUIRED["water_mask"], allow_pickle=False)
    if water.dtype != bool or water.shape != dem.shape:
        raise HandoffError(f"water mask {water.dtype} {water.shape} does not match the DEM grid {dem.shape}")
    cell = cfg["model"]["native_cell_ft"]
    if abs(tr.a - cell) > 1e-9 or abs(-tr.e - cell) > 1e-9:
        raise HandoffError(f"DEM cell {tr.a} x {-tr.e} ft is not the recorded native cell {cell} ft")
    a = cfg["area"]
    b = rasterio.transform.array_bounds(dem.shape[0], dem.shape[1], tr)   # (west, south, east, north)
    if not np.allclose(b, [a["xmin"], a["ymin"], a["xmax"], a["ymax"]], atol=1e-6):
        raise HandoffError(f"DEM extent {b} is not the recorded area {a}")
    return TerrainRun(dem, terr, water, tr, crs, cfg, sha256(mp), man.get("generated_utc"), arts,
                      unlisted_files(d, man))
