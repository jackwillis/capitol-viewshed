"""Stale-read guard downstream of Slice 2 (issue #4): consumers read run outputs
by name, so each read must be a file the current run manifest lists, with the
recorded SHA-256. Tiny synthetic runs; nothing heavy is computed."""

import json
import sys

import numpy as np
import pytest

import build_site
import handoff as H
import make_fixture

S2_FILES = ("surface_classes_1.5ft.tif", "difference_terrain_vs_surface_1.5ft.tif",
            "surface_obstruction_high_1.5ft.tif", "sightline_profiles.json")


def make_runs(root):
    """data/derived/{slice1,slice2} with complete manifests over placeholder bytes."""
    s1, s2 = root / "slice1", root / "slice2"
    s1.mkdir(parents=True)
    s2.mkdir()
    for n in ("dem_1.5ft.tif", "terrain_only_classes_1.5ft.tif"):
        (s1 / n).write_bytes(n.encode() * 100)
    np.save(s1 / "_water.npy", np.zeros((4, 4), bool))
    H.write_manifest(s1, {"outputs": H.record_outputs(s1 / n for n in H.REQUIRED.values())})
    arts = {k: {"path": str(s1 / n), "sha256": H.sha256(s1 / n)} for k, n in H.REQUIRED.items()}
    for n in S2_FILES:
        (s2 / n).write_bytes(n.encode() * 1000)
    H.write_manifest(s2, {"outputs": H.record_outputs(s2 / n for n in S2_FILES),
                          "inputs": {"slice1_run": {"artefacts": arts}},
                          "slice1_config": {"target": {"x": 0.0, "y": 0.0, "z": 0.0},
                                            "model": {"eye_height_ft": 5.25, "curvature_refraction": 0.857}}})
    return s1, s2


def test_unchanged_inputs_pass_and_return_the_recorded_hash(tmp_path):
    s1, s2 = make_runs(tmp_path)
    for n in S2_FILES:
        assert H.require_listed(s2 / "manifest.json", n) == H.sha256(s2 / n)
    for k in ("dem", "water_mask"):
        H.require_slice1_artefact(s2 / "manifest.json", s1 / "manifest.json", k)


def test_hash_is_streamed_and_matches_hashlib_for_a_multi_block_file(tmp_path):
    import hashlib
    p = tmp_path / "big.bin"
    p.write_bytes(np.random.default_rng(1).bytes(3 * (1 << 20) + 17))
    assert H.sha256(p) == hashlib.sha256(p.read_bytes()).hexdigest()


def test_stale_file_from_another_run_is_rejected_with_a_recovery_hint(tmp_path):
    _, s2 = make_runs(tmp_path)
    (s2 / "surface_classes_1.5ft.tif").write_bytes(b"left over from an earlier run")
    with pytest.raises(H.HandoffError, match="does not match") as e:
        H.require_listed(s2 / "manifest.json", "surface_classes_1.5ft.tif")
    assert "rerun src/slice2.py" in str(e.value)


def test_unlisted_missing_or_incomplete_is_rejected(tmp_path):
    _, s2 = make_runs(tmp_path)
    (s2 / "surface_classes_nocap_1.5ft.tif").write_bytes(b"stale")
    with pytest.raises(H.HandoffError, match="not listed"):
        H.require_listed(s2 / "manifest.json", "surface_classes_nocap_1.5ft.tif")
    (s2 / "sightline_profiles.json").unlink()
    with pytest.raises(H.HandoffError, match="missing"):
        H.require_listed(s2 / "manifest.json", "sightline_profiles.json")
    m = json.loads((s2 / "manifest.json").read_text())
    m["complete"] = False
    (s2 / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(H.HandoffError, match="complete"):
        H.require_listed(s2 / "manifest.json", "surface_classes_1.5ft.tif")


def test_slice1_rerun_after_slice2_is_not_mixed_with_the_older_slice2_outputs(tmp_path):
    s1, s2 = make_runs(tmp_path)
    np.save(s1 / "_water.npy", np.ones((4, 4), bool))           # Slice 1 rerun: new mask, new manifest
    H.write_manifest(s1, {"outputs": H.record_outputs(s1 / n for n in H.REQUIRED.values())})
    H.require_listed(s1 / "manifest.json", "_water.npy")        # current for Slice 1 ...
    with pytest.raises(H.HandoffError, match="Slice 1 was rerun since"):   # ... but not what Slice 2 used
        H.require_slice1_artefact(s2 / "manifest.json", s1 / "manifest.json", "water_mask")


# --- each consumer refuses before reading ----------------------------------------------------

def test_display2_refuses_a_stale_slice2_file(tmp_path):
    display2 = pytest.importorskip("display2")
    s1, s2 = make_runs(tmp_path)
    (s2 / "sightline_profiles.json").write_text("{}")
    with pytest.raises(H.HandoffError, match="sightline_profiles.json does not match"):
        display2.main(["--derived", str(s2), "--slice1", str(s1), "--web", str(tmp_path / "web")])


def test_validate_land_refuses_a_stale_slice2_file(tmp_path, monkeypatch):
    import validate_land
    s1, s2 = make_runs(tmp_path / "data/derived")
    (s2 / "surface_obstruction_high_1.5ft.tif").write_bytes(b"stale")
    monkeypatch.setattr(validate_land, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["validate_land.py"])
    with pytest.raises(H.HandoffError, match="surface_obstruction_high_1.5ft.tif does not match"):
        validate_land.main()


def test_display_tiles_refuses_a_stale_slice2_file(tmp_path, monkeypatch):
    display_tiles = pytest.importorskip("display_tiles")
    _, s2 = make_runs(tmp_path)
    (s2 / "surface_classes_1.5ft.tif").write_bytes(b"stale")
    monkeypatch.setattr(display_tiles, "S2", s2)
    monkeypatch.setattr(sys, "argv", ["display_tiles.py"])
    with pytest.raises(H.HandoffError, match="does not match"):
        display_tiles.main()


# --- build_site --local-data: layer metadata against the current manifests --------------------

def local_layers(tmp_path):
    """Fixture layer data with one layer relabelled as real, drawn from the run in make_runs."""
    _, s2 = make_runs(tmp_path / "derived")
    data = tmp_path / "web_data"
    make_fixture.main(["--out", str(data)])
    p = data / "surveyed-surface.meta.json"
    meta = json.loads(p.read_text())
    meta["synthetic"] = False
    meta["source"] = {"slice2_manifest_sha256": H.sha256(s2 / "manifest.json"), "raster": "surface_classes_1.5ft.tif",
                      "raster_sha256": H.sha256(s2 / "surface_classes_1.5ft.tif")}
    p.write_text(json.dumps(meta))
    return data, s2


def _build(tmp_path, data):
    build_site.main(["--out", str(tmp_path / "_site"), "--local-data", str(data), "--allow-derived-data",
                     "--derived", str(tmp_path / "derived")])


def test_build_site_accepts_layers_drawn_from_the_current_run(tmp_path):
    data, _ = local_layers(tmp_path)
    _build(tmp_path, data)
    assert (tmp_path / "_site/data/surveyed-surface.meta.json").exists()


def test_build_site_refuses_a_layer_drawn_from_an_older_run(tmp_path):
    data, s2 = local_layers(tmp_path)
    (s2 / "surface_classes_1.5ft.tif").write_bytes(b"a newer Slice 2 run")
    H.write_manifest(s2, {"outputs": H.record_outputs(s2 / n for n in S2_FILES)})
    with pytest.raises(SystemExit, match="surveyed-surface: drawn from slice2/surface_classes_1.5ft.tif") as e:
        _build(tmp_path, data)
    assert "src/display2.py" in str(e.value)


def test_build_site_refuses_real_layer_metadata_without_a_source(tmp_path):
    data, _ = local_layers(tmp_path)
    p = data / "model-difference.meta.json"
    p.write_text(json.dumps(dict(json.loads(p.read_text()), synthetic=False)))
    with pytest.raises(SystemExit, match="model-difference: metadata records no source raster"):
        _build(tmp_path, data)


@pytest.mark.parametrize("meta, expect", [
    ({"source": {"rasters": [{"raster": "data/derived/slice1/t.tif", "raster_sha256": "a"},
                             {"raster": "data/derived/solid_column/s.tif", "raster_sha256": "b"}]}},
     [("slice1", "t.tif", "a"), ("solid_column", "s.tif", "b")]),
    ({"source": {"raster": "data/derived/solid_column/s.tif", "raster_sha256": "c"}}, [("solid_column", "s.tif", "c")]),
    ({"source": {"slice1_manifest_sha256": "m", "raster": "t.tif", "raster_sha256": "d"}}, [("slice1", "t.tif", "d")]),
    ({"source": {"slice2_manifest_sha256": "x", "solid_column_manifest_sha256": "y", "raster": "both",
                 "raster_sha256": None}}, [("slice2", "manifest.json", "x"), ("solid_column", "manifest.json", "y")]),
    ({"source": "OpenStreetMap contributors"}, []),
])
def test_every_metadata_form_names_its_sources(meta, expect):
    assert build_site.layer_sources(meta) == expect
