"""The experimental strip layer (#13): classes, tiles, boundary and the release checks."""

import json

import numpy as np
import pytest

import landmark_snapshot as LS
import release_bundle as release
import strip_layer as SL

ROOT = LS.ROOT


def test_classes_follow_the_atlas_precedence():
    t = np.array([1, 1, 2, 1, 2, 1, 1])
    s = np.array([1, 2, 2, 5, 5, 3, 6])
    got = SL.classes(t, s)
    I = SL.CLASS_INDEX
    assert list(got) == [I["visible"], I["surface_blocks"], I["terrain_blocks"], I["inside"], I["inside"],
                         I["unknown"], I["unknown"]]
    with pytest.raises(SystemExit, match="inconsistent"):
        SL.classes(np.array([2]), np.array([1]))
    with pytest.raises(SystemExit, match="elevation"):
        SL.classes(np.array([7]), np.array([7]))


def _strip(tmp_path, registry):
    # a 30 x 12 block diagonal band just north-east of the analysis area, on the lattice
    br = np.arange(-60, -30)
    BR = np.repeat(br, 12)
    BC = np.concatenate([np.arange(1900 + 2 * k, 1912 + 2 * k) for k in range(30)])
    R, C = BR * 4, BC * 4
    x, y = LS.X0 + (C + 0.5) * LS.CELL, LS.Y0 - (R + 0.5) * LS.CELL
    cls = np.where(np.arange(R.size) % 7 == 0, SL.CLASS_INDEX["visible"], SL.CLASS_INDEX["surface_blocks"]).astype(np.uint8)
    data = tmp_path / "v" / "data"
    data.mkdir(parents=True)
    inv = SL.render(SL.Grid(R, C, cls), SL.palette(registry["classSets"][SL.CLASS_SET]), data)
    src = np.where(SL.in_study(x, y), 1, 2).astype(np.uint8)
    cov = SL.coverage(SL.Grid(R, C, src))
    (data / f"{SL.LAYER}-coverage.geojson").write_text(json.dumps(cov))
    meta = {"layer": SL.LAYER, "research_only": True, "synthetic": True, "observers": {"count": int(R.size)},
            "display": {"per_zoom": inv}}
    (data / f"{SL.LAYER}.meta.json").write_text(json.dumps(meta))
    return tmp_path / "v", cov, inv


def _require(ok, msg):
    if not ok:
        raise ValueError(msg)


def test_strip_tiles_boundary_and_check(tmp_path):
    reg = json.loads((ROOT / "web/layers.json").read_text())
    v, cov, inv = _strip(tmp_path, reg)
    assert set(inv) == {str(z) for z in LS.ZOOMS} and all(e["tiles"] > 0 for e in inv.values())
    assert [f["properties"]["surface"] for f in cov["features"]] == ["mshr-3ft"]     # all outside the area
    assert SL.check(v, reg, _require, synthetic=True)["layer"] == SL.LAYER
    with pytest.raises(ValueError, match="research layer"):
        SL.check(v, reg, _require, synthetic=False)
    bad = json.loads(json.dumps(reg))
    bad["classSets"][SL.CLASS_SET]["visible"]["fill"] = "#00ff00"
    with pytest.raises(ValueError, match="colours"):
        SL.check(v, bad, _require, synthetic=True)
    (v / "data" / "extra.txt").write_text("x")
    with pytest.raises(ValueError, match="Unexpected"):
        SL.check(v, reg, _require, synthetic=True)


def test_strip_profile_needs_its_files_and_legend():
    prof = "combined-exact-landmark-strip"
    assert release.PROFILES[prof] == release.PROFILES["combined-exact-landmark"]
    assert "strip-us151" in release.EXTRA_OVERLAYS[prof] and release.EXTRA_TILES[prof] == ("strip-us151",)
    reg = json.loads((ROOT / "web/layers.json").read_text())
    ov = next(o for o in reg["overlays"] if o["id"] == "strip-us151")
    assert ov["experimental"] is True and ov["default"] is False
    assert {"methods", "limitations", "about"} <= set(ov)
    assert any("3 ft" in m for m in ov["methods"]) and any("1.5 ft" in m for m in ov["methods"])
    assert "safe" in ov["about"] and "not a view" in ov["note"]
    # without its tiles the profile's file set is incomplete
    names = {"DATA-NOTICE.txt", "data/analysis-area.geojson", *release.EXTRA_FILES[prof]}
    with pytest.raises(ValueError, match="Missing tile zooms"):
        release.files_for(prof, names)
