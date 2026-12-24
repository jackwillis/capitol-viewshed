"""Synthetic end-to-end check of the incremental landmark snapshot path (#13): ingest on the fixed
lattice, build, add a region, package beside a digest-pinned atlas, verify, refuse tampering."""

import hashlib
import json
import sys
from zipfile import ZipFile

import numpy as np
import pytest

import landmark_snapshot as LS
import release_bundle as release

ROOT = LS.ROOT
MODEL = {"eye_ft": 5.25, "curvature_refraction": 0.85714, "target": {"x": 1, "y": 2, "z": 3},
         "axis_xy": [1, 2], "bands": []}


def fake_run(root, window, x0, y0, n=20, seed=0):
    """A complete batch run whose first observer sits on a block corner (phase 0, 0)."""
    rng = np.random.default_rng(seed)
    rd = root / window / "run"
    rd.mkdir(parents=True)
    xo, yo = x0 - 30, y0 + 30                       # read window origin, on the 1.5 ft grid
    spec = {"code_sha256": {}, "inputs": {}, "model": MODEL, "scenario": "gaps filled", "engine": "shared-chords",
            "window": {"key": window, "name": window, "bounds": [x0, y0 - 6 * n, x0 + 6 * n, y0], "stride_cells": 4,
                       "res_ft": 2.0, "grid_shape": [n, n], "grid_origin_cell": [20, 20],
                       "read_window_transform": [1.5, 0, xo, 0, -1.5, yo]}}
    (rd / "run.json").write_text(json.dumps({"run_key": hashlib.sha256(window.encode()).hexdigest(), "spec": spec,
                                             "created_utc": "2026-01-01T00:00:00+00:00"}))
    k = n * n
    ref = rng.uniform(0.1, 5, (k, len(LS.GROUPS)))
    vis = ref * rng.uniform(0, 1, (k, 1))
    np.savez(rd / "observers.npz", idx=np.arange(k), status=(rng.uniform(size=k) < 0.2).astype(np.uint8),
             water=rng.uniform(size=k) < 0.3, tip=rng.integers(1, 4, k).astype(np.uint8), ref_deg2=ref, vis_deg2=vis,
             vis_rays=np.full((k, len(LS.GROUPS)), 10), groups=np.array(LS.GROUPS))
    return rd


def synthetic_atlas(path):
    files = {"DATA-NOTICE.txt": b"synthetic", "data/analysis-area.geojson": b"{}"}
    for lid in release.PROFILES["combined-exact"]:
        files[f"data/{lid}.meta.json"] = json.dumps({"synthetic": True}).encode()
        for z in release.ZOOMS:
            files[f"data/tiles/{lid}/{z}/0/0.png"] = b"tile"
    man = {"schema": 1, "synthetic": True, "profile": "combined-exact", "provenance": {}, "legends": {},
           "files": {p: {"bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()} for p, b in files.items()}}
    with ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(man))
        for p, b in files.items():
            zf.writestr(p, b)
    return release.sha256(path)


def test_incremental_snapshots_reuse_regions_and_verify(tmp_path, monkeypatch):
    for name in ("landmark_extent", "landmark_fast"):      # other tests may have imported the renderer
        monkeypatch.delitem(sys.modules, name, raising=False)
    batch, store, snaps = tmp_path / "batch", tmp_path / "store", tmp_path / "snaps"
    x0, y0 = LS.X0 + 6 * 1000 + 30, LS.Y0 - 6 * 1000 - 30          # first observer at a block corner
    fake_run(batch, "a", x0, y0)
    fake_run(batch, "b", x0 + 6 * 100, y0, seed=1)
    specs = {"scoring": {"display_weight": 0.6, "weights_reviewed": [0.25, 0.6, 0.85], "size_scale_deg2": 5.0},
             "snapshots": [{"id": "s1", "regions": [{"window": "a", "run": "run"}]},
                           {"id": "s2", "previous": "s1", "regions": [{"window": "a", "run": "run"},
                                                                      {"window": "b", "run": "run"}]}]}
    kw = dict(specs=specs, store=store, snaps=snaps, batch_root=batch, require_verified=False, synthetic=True,
              log=lambda *a, **k: None)
    LS.build("s1", **kw)
    rec = LS.build("s2", **kw)
    assert rec["regions_reused_from_store"] == ["a--run"] and rec["renderer_imported"] is False
    c1 = json.loads((snaps / "s1/data/landmark-coverage.json").read_text())
    c2 = json.loads((snaps / "s2/data/landmark-coverage.json").read_text())
    assert c2["added_since_previous"] == {"regions": ["b--run"], "blocks": 400,
                                          "regions_with_identical_measurements": ["a--run"]}
    assert c1["regions"][0]["observer_phase_in_block"] == [0, 0]
    assert c2["totals"]["blocks_covered"] + c2["totals"]["blocks_pending"] == c2["analysis_area"]["blocks"]
    with pytest.raises(SystemExit, match="immutable"):
        LS.build("s1", **kw)
    # Tampering with a stored cell file is caught before any snapshot is assembled.
    region = json.loads((store / "regions/a--run.json").read_text())
    cell = store / "cells/a--run" / f"{next(iter(region['tiles']))}.npz"
    with np.load(cell) as z:
        arr = {k: z[k].copy() for k in z.files}
    arr["status"][0, 0] ^= 1
    good = cell.read_bytes()
    np.savez_compressed(cell, **arr)
    with pytest.raises(SystemExit, match="recorded hash"):
        LS.assemble([region], store)
    cell.write_bytes(good)

    base = tmp_path / "base.zip"
    digest = synthetic_atlas(base)
    with pytest.raises(ValueError, match="pinned digest"):
        LS.package("s2", base, "0" * 64, tmp_path / "x", snaps=snaps, allow_synthetic=True)
    # A legend whose colours differ from the drawn tiles is refused.
    import shutil
    web2 = tmp_path / "web2"
    shutil.copytree(ROOT / "web", web2)
    reg = json.loads((web2 / "layers.json").read_text())
    reg["classSets"]["landmark_score"]["pending"]["fill"] = "#ffffff"
    (web2 / "layers.json").write_text(json.dumps(reg))
    with pytest.raises(ValueError, match="Tile colours"):
        LS.package("s2", base, digest, tmp_path / "y", snaps=snaps, web=web2, allow_synthetic=True)
    cand = tmp_path / "cand"
    sha = LS.package("s2", base, digest, cand, snaps=snaps, allow_synthetic=True)
    archive = cand / release.ASSET
    # Pages (and a plain local build) never accept a synthetic candidate.
    with pytest.raises(ValueError, match="Unsupported release manifest"):
        release.build(archive, sha, tmp_path / "site0")
    release.build(archive, sha, tmp_path / "site", allow_synthetic=True)
    reg = json.loads((tmp_path / "site/layers.json").read_text())
    assert [m["id"] for m in reg["models"]] == list(release.PROFILES["combined-exact-landmark"])
    assert [o["id"] for o in reg["overlays"]] == ["analysis-area", "landmark-water"]
    assert (tmp_path / "site/DATA-NOTICE.txt").read_bytes() == b"synthetic"
    with pytest.raises(ValueError, match="SHA-256"):
        release.build(archive, "f" * 64, tmp_path / "site2", allow_synthetic=True)


def test_pending_differs_from_modelled_classes():
    A = {"status": np.array([[LS.PENDING, LS.MEASURED, LS.BLOCKED, LS.NOT_IN_VIEW, LS.INSIDE, LS.UNKNOWN]]),
         "score": np.array([[np.nan, 80, np.nan, np.nan, np.nan, np.nan]]), "fraction": np.zeros((1, 6)) + 0.95,
         "vis_deg2": np.zeros((1, 6)) + 1.0}
    c = LS.display_classes(A, "landmark-score")
    ci = LS.CLASS_INDEX
    assert c.tolist() == [[ci["pending"], ci["bin4"], ci["blocked"], ci["not_in_view"], ci["inside"], ci["unknown"]]]
    reg = json.loads((ROOT / "web/layers.json").read_text())
    for lid, (cs, _, _) in LS.LAYERS.items():
        classes = reg["classSets"][cs]
        assert set(ci) | {"out_of_range"} == set(classes)
        assert len({(classes[k]["fill"], classes[k]["opacity"]) for k in classes}) == len(classes)
        assert all(classes[k]["pattern"] != "stripes" for k in classes)


def test_coverage_note_must_match_the_snapshot():
    def require(ok, msg):
        if not ok:
            raise SystemExit(msg)
    cov = {"regions": [{}] * 8, "totals": {"blocks_covered": 216432, "blocks_pending": 3299193}}
    assert LS.coverage_phrase(cov) == "eight small windows only (about 6% of the analysis area)"
    reg = {"groups": {"landmark-preview": {"note": "Calculated in eight small windows only (about 6% of the analysis area); the rest is pending."}}}
    LS.check_coverage_note(reg, cov, require)
    reg["groups"]["landmark-preview"]["note"] = "Calculated in five small windows only (about 4% of the analysis area)."
    with pytest.raises(SystemExit, match="must say"):
        LS.check_coverage_note(reg, cov, require)
