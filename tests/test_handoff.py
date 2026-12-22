"""Slice 1 -> Slice 2 handoff (issue #4): a tiny synthetic terrain run, then
each way it can be incompatible with, or not the run behind, what Slice 2 is
about to combine it with."""

import json
import tomllib

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

import handoff as H

CFG = """[area]
xmin = 800000.0
ymin = 489970.0
xmax = 800030.0
ymax = 490000.0
[target]
label = "t"
x = 800015.0
y = 489985.0
z = 100.0
[model]
eye_height_ft = 5.25
curvature_refraction = 0.85714
native_cell_ft = 1.5
[sensitivity]
eye_heights_ft = [3.5, 10.0]
"""
TR = from_origin(800000.0, 490000.0, 1.5, 1.5)


def _tif(p, a, tr=TR, dtype="float32"):
    with rasterio.open(p, "w", driver="GTiff", width=a.shape[1], height=a.shape[0], count=1, dtype=dtype,
                       crs="EPSG:7599", transform=tr) as o:
        o.write(a.astype(dtype), 1)
    return p


def make_run(d, *, cfg=CFG, classes_tr=TR, water=None, stale=False, write_manifest=True):
    d.mkdir(parents=True, exist_ok=True)
    if stale:   # left over from an earlier run with other settings
        _tif(d / "terrain_only_classes_target-46ft.tif", np.ones((20, 20)), dtype="uint8")
    dem = np.arange(400, dtype=np.float32).reshape(20, 20)
    cls = np.where(np.arange(400).reshape(20, 20) % 3 == 0, 2, 1)
    produced = [_tif(d / "dem_1.5ft.tif", dem), _tif(d / "terrain_only_classes_1.5ft.tif", cls, classes_tr, "uint8")]
    w = np.zeros((20, 20), bool) if water is None else water
    np.save(d / "_water.npy", w)
    produced.append(d / "_water.npy")
    if write_manifest:
        H.write_manifest(d, {"config": tomllib.loads(cfg), "generated_utc": "fixture",
                             "outputs": H.record_outputs(produced)})
    return d, dem, cls, w


def cfg(**repl):
    s = CFG
    for a, b in repl.values():
        s = s.replace(a, b)
    return tomllib.loads(s)


def test_compatible_handoff_returns_the_recorded_run(tmp_path):
    d, dem, cls, w = make_run(tmp_path / "s1")
    run = H.load_terrain_run(d, tomllib.loads(CFG))
    np.testing.assert_array_equal(run.dem, dem)
    np.testing.assert_array_equal(run.terrain_classes, cls)
    np.testing.assert_array_equal(run.water, w)
    assert run.target == (800015.0, 489985.0, 100.0)
    assert run.eye_height_ft == 5.25 and run.curvature == 0.85714
    assert set(run.artefacts) == {"dem", "terrain_classes", "water_mask"}
    assert run.unlisted == []


@pytest.mark.parametrize("change", [
    {"eye": ("eye_height_ft = 5.25", "eye_height_ft = 10.0")},
    {"z": ("z = 100.0", "z = 90.0")},
    {"cc": ("curvature_refraction = 0.85714", "curvature_refraction = 0.0")},
    {"area": ("xmax = 800030.0", "xmax = 800060.0")},
    {"cell": ("native_cell_ft = 1.5", "native_cell_ft = 3.0")},
])
def test_changed_result_settings_are_refused_with_the_difference_named(tmp_path, change):
    d, *_ = make_run(tmp_path / "s1")
    with pytest.raises(H.HandoffError, match="different settings") as e:
        H.load_terrain_run(d, cfg(**change))
    assert "current config has" in str(e.value)


def test_unrelated_settings_do_not_block_reuse(tmp_path):
    d, *_ = make_run(tmp_path / "s1")
    run = H.load_terrain_run(d, cfg(s=("eye_heights_ft = [3.5, 10.0]", "eye_heights_ft = [2.0]")))
    assert run.eye_height_ft == 5.25   # parameters come from the run, not the config


def test_without_a_current_config_the_run_is_the_source_of_truth(tmp_path):
    d, *_ = make_run(tmp_path / "s1", cfg=CFG.replace("z = 100.0", "z = 90.0"))
    assert H.load_terrain_run(d).target[2] == 90.0


def test_water_mask_modified_missing_or_from_another_run_is_refused(tmp_path):
    d, *_ = make_run(tmp_path / "a")
    np.save(d / "_water.npy", np.ones((20, 20), bool))          # another run's mask
    with pytest.raises(H.HandoffError, match="modified, or from another run"):
        H.load_terrain_run(d)
    (d / "_water.npy").unlink()
    with pytest.raises(H.HandoffError, match="missing"):
        H.load_terrain_run(d)


def test_mismatched_grids_are_refused(tmp_path):
    d, *_ = make_run(tmp_path / "shift", classes_tr=from_origin(800003.0, 490000.0, 1.5, 1.5))
    with pytest.raises(H.HandoffError, match="does not match the DEM grid"):
        H.load_terrain_run(d)
    d, *_ = make_run(tmp_path / "mask", water=np.zeros((20, 21), bool))
    with pytest.raises(H.HandoffError, match="water mask"):
        H.load_terrain_run(d)


def test_incomplete_corrupted_or_legacy_manifests_are_refused(tmp_path):
    d, *_ = make_run(tmp_path / "none", write_manifest=False)
    with pytest.raises(H.HandoffError, match="did not complete"):
        H.load_terrain_run(d)
    d, *_ = make_run(tmp_path / "trunc")
    (d / "manifest.json").write_text((d / "manifest.json").read_text()[:40])
    with pytest.raises(H.HandoffError, match="not valid JSON"):
        H.load_terrain_run(d)
    d, *_ = make_run(tmp_path / "legacy")
    m = json.loads((d / "manifest.json").read_text())
    del m["manifest_format"], m["complete"]
    (d / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(H.HandoffError, match="format-2"):
        H.load_terrain_run(d)
    d, *_ = make_run(tmp_path / "rerun")                         # outputs rewritten after the manifest
    _tif(d / "terrain_only_classes_1.5ft.tif", np.full((20, 20), 2), dtype="uint8")
    with pytest.raises(H.HandoffError, match="does not match the Slice 1 manifest"):
        H.load_terrain_run(d)


def test_stale_file_is_not_recorded_as_this_runs_output(tmp_path):
    d, *_ = make_run(tmp_path / "s1", stale=True)
    m = json.loads((d / "manifest.json").read_text())
    assert "terrain_only_classes_target-46ft.tif" not in m["outputs"]
    assert H.load_terrain_run(d).unlisted == ["terrain_only_classes_target-46ft.tif"]


def test_record_outputs_refuses_a_declared_file_that_was_not_written(tmp_path):
    with pytest.raises(FileNotFoundError):
        H.record_outputs([tmp_path / "never.tif"])
