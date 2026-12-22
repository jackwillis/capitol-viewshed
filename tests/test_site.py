"""Static site checks. No GDAL needed: these run in the plain Pages build job."""

import json
import sys
from pathlib import Path

import pytest
import shapely
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import build_site  # noqa: E402

CLASSES = {"visible", "blocked", "unknown", "out_of_range"}


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("site") / "_site"
    build_site.main(["--out", str(out), "--fixture"])
    return out


def test_fixture_site_has_every_registered_asset(site):
    assert build_site.check_relative(site) == []
    for name in ("index.html", "app.js", "style.css", "layers.json", ".nojekyll",
                 "vendor/leaflet-1.9.4/leaflet.js", "vendor/leaflet-1.9.4/leaflet.css"):
        assert (site / name).exists(), name


def test_fixture_is_marked_synthetic_everywhere(site):
    meta = json.loads((site / "data/terrain-only.meta.json").read_text())
    assert meta["synthetic"] is True and "SYNTHETIC" in meta["text_summary"]
    gj = json.loads((site / "data/terrain-only.geojson").read_text())
    assert gj["features"] and all(f["properties"]["synthetic"] for f in gj["features"])


def test_fixture_layer_keeps_all_four_states_with_valid_geometry(site):
    gj = json.loads((site / "data/terrain-only.geojson").read_text())
    seen = {f["properties"]["class"] for f in gj["features"]}
    assert seen == CLASSES
    for f in gj["features"]:
        g = shape(f["geometry"])
        assert g.is_valid and not g.is_empty
        lon, lat = g.representative_point().coords[0]
        assert -90 < lon < -89 and 42.5 < lat < 43.5  # WGS84 lon/lat order, near Madison
    # The one-cell (30 ft) synthetic sliver must survive vectorization.
    vis = shapely.union_all([shape(f["geometry"]) for f in gj["features"] if f["properties"]["class"] == "visible"])
    assert vis.area > 0


def test_real_data_is_refused_without_explicit_permission(tmp_path):
    d = tmp_path / "data"; d.mkdir()
    (d / "terrain-only.meta.json").write_text(json.dumps({"synthetic": False}))
    with pytest.raises(SystemExit, match="refusing"):
        build_site.main(["--out", str(tmp_path / "s"), "--local-data", str(d)])


def test_no_root_relative_paths_in_viewer_sources():
    for name in ("index.html", "app.js", "style.css"):
        text = (ROOT / "web" / name).read_text()
        assert 'src="/' not in text and 'href="/' not in text and 'fetch("/' not in text


def test_layer_registry_lists_planned_models_without_data():
    reg = json.loads((ROOT / "web/layers.json").read_text())
    ids = {m["id"]: m for m in reg["models"]}
    assert ids["terrain-only"]["status"] == "available"
    for planned in ("terrain-buildings", "terrain-buildings-vegetation", "model-difference"):
        assert ids[planned]["status"] == "planned" and "data" not in ids[planned]
    assert set(reg["classes"]) == CLASSES
