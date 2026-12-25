"""The two supported reproductions (#2, #4): tiles from saved measurements, and the comparison rules."""

import json

import numpy as np
import pytest

import landmark_snapshot as LS
import reproduce as R
from test_landmark_snapshot import fake_run


@pytest.fixture
def saved(tmp_path, monkeypatch):
    """A synthetic one-region snapshot, drawn at three zooms only."""
    monkeypatch.setattr(LS, "ZOOMS", range(12, 15))
    batch, store, snaps = tmp_path / "batch", tmp_path / "store", tmp_path / "snaps"
    fake_run(batch, "a", LS.X0 + 6 * 1000 + 30, LS.Y0 - 6 * 1000 - 30)
    specs = {"scoring": {"display_weight": 0.6, "weights_reviewed": [0.6], "size_scale_deg2": 5.0},
             "snapshots": [{"id": "s1", "regions": [{"window": "a", "run": "run"}]}]}
    LS.build("s1", specs=specs, store=store, snaps=snaps, batch_root=batch, require_verified=False, synthetic=True,
             log=lambda *a, **k: None)
    return {"store": store, "snaps": snaps, "log": lambda *a, **k: None}


def test_display_from_saved_measurements(saved, tmp_path):
    r = R.display("s1", tmp_path / "out", **saved)["against_saved_tiles"]
    assert r["tiles"] > 0 and r["identical_bytes"] == r["tiles"] and not r["missing"] and not r["unexpected"]
    with pytest.raises(SystemExit, match="exists"):
        R.display("s1", tmp_path / "out", **saved)
    # Another palette changes the score tiles' bytes and no class.
    reg = json.loads((LS.ROOT / "web/layers.json").read_text())
    reg["classSets"]["landmark_score"]["bin1"]["fill"] = "#f1eef6"
    (tmp_path / "layers.json").write_text(json.dumps(reg))
    r = R.display("s1", tmp_path / "purd", registry=tmp_path / "layers.json", **saved)["against_saved_tiles"]
    assert r["different_classes"] == 0 and r["same_classes_other_bytes"] == r["tiles"] // 3
    # A changed saved tile is reported, not absorbed.
    p = next((saved["snaps"] / "s1/data/tiles/landmark-score/14").rglob("*.png"))
    p.write_bytes(LS.png(np.full((256, 256), 4, np.uint8), LS.palette(reg["classSets"]["landmark_score"])))
    assert R.display("s1", tmp_path / "o3", **saved)["against_saved_tiles"]["different_classes"] == 1


def test_display_refuses_changed_or_missing_measurements(saved, tmp_path):
    cell = next((saved["store"] / "cells").rglob("*.npz"))
    good = cell.read_bytes()
    with np.load(cell) as z:
        arr = {k: z[k].copy() for k in z.files}
    arr["water"][0, 0] ^= True
    np.savez_compressed(cell, **arr)
    with pytest.raises(SystemExit, match="recorded hash"):
        R.display("s1", tmp_path / "a", **saved)
    cell.write_bytes(good)
    cov = saved["snaps"] / "s1/data/landmark-coverage.json"
    text = cov.read_text()
    cov.write_text(text.replace('"display_weight"', '"display_weight" '))
    with pytest.raises(SystemExit, match="does not match"):
        R.display("s1", tmp_path / "b", **saved)
    cov.write_text(text)
    with pytest.raises(SystemExit, match="no saved measurements"):
        R.display("s1", tmp_path / "c", **{**saved, "store": tmp_path / "none"})
    with pytest.raises(SystemExit, match="recovery"):
        R.display("s2", tmp_path / "d", **saved)


def test_digests_and_differences():
    a = {"x": np.array([1.0, np.nan, 3.0]), "n": np.arange(3)}
    b = {"x": np.array([1.0, np.nan, np.nextafter(3.0, 4)]), "n": np.arange(3)}
    da, db = R.field_digests(a, ("x", "n")), R.field_digests(b, ("x", "n"))
    assert da["n"] == db["n"] and da["x"] != db["x"]                       # one last bit is a difference
    assert R.field_digests({"n": np.arange(3, dtype=np.int32)}, ("n",))["n"] != da["n"]
    d = R.differences(b, a, ("x", "n"))
    assert d["n"] == "identical" and d["x"]["values_differing"] == 1 and 0 < d["x"]["max_abs_difference"] < 1e-15
    assert R.differences(a, a, ("x",))["x"] == "identical"
    assert "shape" in R.differences({"n": np.arange(4)}, a, ("n",))["n"]


def test_recorded_example_covers_every_measured_field():
    import landmark_batch as B
    want = json.loads(R.EXPECTED.read_text())
    assert set(want["field_sha256"]) == set(B.FIELDS) - {"seconds"}
    assert want["window"] == R.WINDOW and not any("manifest" in k for k in want["inputs_sha256"])
