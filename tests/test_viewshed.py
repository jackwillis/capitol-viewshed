"""Synthetic checks of gdal_viewshed's behaviour and of our wrapper's semantics.

All grids are EPSG:7599 (US survey feet, horizontal and vertical).
The target ("viewpoint") is the Capitol stand-in; each cell is a person.
"""

import numpy as np
import pytest
import rasterio

import gdal_tool
import terrain_los as tl
import viewshed as vs
from conftest import requires_gdal

pytestmark = requires_gdal
CC = 0.85714


def run(path, target, tmp_path, **kw):
    return vs.terrain_visibility(path, target, workdir=tmp_path, **kw)


def test_flat_terrain_everything_visible(make_dem, tmp_path):
    p, g, centre = make_dem(np.zeros((201, 201)))
    x, y = centre(100, 100)
    res = run(p, vs.Target(x, y, 100.0), tmp_path, cc=0.0)
    cls = vs.classify(res, eye=5.25)
    assert (cls == vs.VISIBLE).all()
    assert res.observer_cell_z == 0.0 and res.oz == 100.0


def test_ridge_blocks_only_behind_it_and_matches_geometry(make_dem, tmp_path):
    z = np.zeros((201, 301)); z[:, 200] = 50.0           # wall 50 ft high, 1000 ft east of target
    p, g, centre = make_dem(z)
    x, y = centre(100, 100)
    res = run(p, vs.Target(x, y, 20.0), tmp_path, cc=0.0)  # target 20 ft above flat ground
    cls = vs.classify(res, eye=5.25)
    assert (cls[:, :200] == vs.VISIBLE).all()            # in front of and on the wall
    # Behind the wall, needed height follows the line through target and wall top.
    for col in (250, 300):
        d = (col - 100) * 10.0
        expect = 20.0 + (50.0 - 20.0) * d / 1000.0
        assert res.need[100, col] == pytest.approx(expect, abs=0.01)
        assert cls[100, col] == vs.BLOCKED
        # Independent checker agrees away from the wall.
        s = tl.sight_line(g, (x, y), 20.0, centre(100, col), 0.0)
        assert s.min_visible_height == pytest.approx(expect, abs=0.01)


def test_raising_target_reveals_cells_behind_ridge(make_dem, tmp_path):
    z = np.zeros((101, 301)); z[:, 200] = 50.0
    p, _, centre = make_dem(z)
    x, y = centre(50, 100)
    low = run(p, vs.Target(x, y, 20.0), tmp_path, cc=0.0)
    high = run(p, vs.Target(x, y, 60.0), tmp_path, cc=0.0)
    assert (high.need <= low.need + 1e-6).all()          # never harder to see a higher target
    # Line through (0, 60) and wall top (1000, 50) descends 1 ft per 100 ft: ground hit at 6000 ft,
    # so the far edge (2000 ft) needs 40 ft... still blocked, but less so.
    assert high.need[50, 300] == pytest.approx(60.0 - 10.0 * 2.0, abs=0.01)
    assert vs.classify(low, 5.25)[50, 300] == vs.BLOCKED
    p2, _, _ = make_dem(np.where(z > 0, 25.0, 0.0), name="low_wall.tif")
    seen = run(p2, vs.Target(x, y, 60.0), tmp_path, cc=0.0)  # line to (2000, 0) passes 30 ft over a 25 ft wall
    assert vs.classify(seen, 0.0)[50, 300] == vs.VISIBLE


def test_curvature_uses_feet_after_scaling(make_dem, tmp_path):
    p, g, centre = make_dem(np.zeros((3, 20001)))
    x, y = centre(1, 0)
    out = tmp_path / "need.tif"
    gdal_tool.viewshed(p, out, x, y, 1.0, cc=CC, mode="GROUND")
    with rasterio.open(out) as d:
        need = d.read(1)
    for col in (1000, 5000, 20000):
        s = tl.sight_line(g, (x, y), 1.0, centre(1, col), 0.0, cc=CC)
        assert need[1, col] == pytest.approx(s.min_visible_height, abs=0.01)
    assert need[1, 20000] == pytest.approx(763.0, abs=1.0)  # hand check: cc*(D - sqrt(2R/cc))^2 / 2R


def test_gdal_unscaled_curvature_is_metric_radius(make_dem, tmp_path):
    """Documents the GDAL 3.12.2 behaviour our wrapper corrects. If GDAL starts
    converting units itself this test fails, and gdal_tool.gdal_cc must change."""
    p, g, centre = make_dem(np.zeros((3, 20001)))
    x, y = centre(1, 0)
    out = tmp_path / "need_raw.tif"
    gdal_tool.viewshed(p, out, x, y, 1.0, cc=CC, unit_m=1.0, mode="GROUND")
    with rasterio.open(out) as d:
        raw = d.read(1)[1, 20000]
    s_m = tl.sight_line(g, (x, y), 1.0, centre(1, 20000), 0.0, cc=CC / tl.US_FT_M)
    assert raw == pytest.approx(s_m.min_visible_height, abs=0.05)  # ~2585 ft, not ~763


def test_observer_is_containing_cell_and_target_is_absolute(make_dem, tmp_path):
    z = np.tile(np.arange(101, dtype=np.float32), (101, 1))  # rises 1 ft per cell eastward
    p, _, centre = make_dem(z)
    cx, cy = centre(50, 50)
    for dx in (-4.9, 0.0, 4.9):
        res = run(p, vs.Target(cx + dx, cy, 200.0), tmp_path, cc=0.0)
        assert res.observer_cell_z == 50.0 and res.oz == pytest.approx(150.0)


def test_missing_data_is_unknown_not_visible_or_blocked(make_dem, tmp_path):
    z = np.zeros((201, 301))
    z[:, 150] = 40.0                         # a real ridge west of the hole
    z[80:120, 200:205] = -999999.0
    p, g, centre = make_dem(z)
    x, y = centre(100, 100)
    res = run(p, vs.Target(x, y, 30.0), tmp_path, cc=0.0)
    cls = vs.classify(res, eye=5.25)
    assert (cls[80:120, 200:205] == vs.UNKNOWN).all()
    # Behind the ridge everything is blocked by real terrain, hole or not.
    assert (cls[:, 151:] != vs.VISIBLE).all()
    assert cls[100, 250] == vs.BLOCKED       # blocked by the ridge even if the hole were a pit
    # Raise the eye so that cells beyond the hole are seen over the ridge: now the hole matters.
    cls_tall = vs.classify(res, eye=100.0)
    assert cls_tall[100, 250] == vs.UNKNOWN
    assert cls_tall[20, 250] == vs.VISIBLE   # a line that does not cross the hole
    # GDAL alone would have called the hole cells an elevation of -999999.
    s = tl.sight_line(g, (x, y), 30.0, centre(100, 250), 100.0)
    assert s.status == "nodata"


def test_out_of_range_is_its_own_class(make_dem, tmp_path):
    p, _, centre = make_dem(np.zeros((201, 201)))
    x, y = centre(100, 100)
    res = run(p, vs.Target(x, y, 50.0), tmp_path, cc=0.0, max_distance=500.0)
    cls = vs.classify(res, eye=5.25)
    assert cls[100, 100] == vs.VISIBLE and cls[100, 149] == vs.VISIBLE
    assert cls[100, 151] == vs.OUT_OF_RANGE and cls[0, 0] == vs.OUT_OF_RANGE
    assert set(np.unique(cls)) == {vs.VISIBLE, vs.OUT_OF_RANGE}


def test_export_region_away_from_target_keeps_full_sightlines(make_dem, tmp_path):
    z = np.zeros((201, 401)); z[:, 150] = 60.0
    p, _, centre = make_dem(z)
    x, y = centre(100, 50)
    res = run(p, vs.Target(x, y, 30.0), tmp_path, cc=0.0)
    full = tmp_path / "full.tif"
    vs.write_classes(full, vs.classify(res, 5.25), res, {})
    # Region 2000-3500 ft east of the target, beyond the ridge, not containing the target.
    left, top = centre(0, 250)
    bounds = (left - 5.0, centre(200, 0)[1] - 5.0, centre(0, 400)[0] + 5.0, top + 5.0)
    out = tmp_path / "region.tif"
    vs.export_region(full, out, bounds)
    with rasterio.open(out) as r, rasterio.open(full) as f:
        part = r.read(1)
        assert (part == f.read(1)[:, 250:]).all()
        assert (part == vs.BLOCKED).all()       # the ridge outside the region still blocks
        assert r.crs == f.crs
    # Recomputing on a DEM clipped to the region is refused: the target is outside it.
    clipped, _, _ = make_dem(z[:, 250:], name="clipped.tif")
    with rasterio.open(clipped, "r+") as d:
        d.transform = rasterio.transform.from_origin(left - 5.0, top + 5.0, 10.0, 10.0)
    with pytest.raises(ValueError, match="outside the DEM"):
        run(clipped, vs.Target(x, y, 30.0), tmp_path, cc=0.0)
    with pytest.raises(ValueError, match="beyond"):
        vs.export_region(full, tmp_path / "bad.tif", (bounds[0], bounds[1], bounds[2] + 100, bounds[3]))


def _smooth_noise(rng, shape, passes=80):
    z = rng.normal(0, 1, shape)
    for _ in range(passes):
        z = (z + np.roll(z, 1, 0) + np.roll(z, -1, 0) + np.roll(z, 1, 1) + np.roll(z, -1, 1)) / 5
    return z / z.std()


def agreement(make_dem, tmp_path, seed=7, n=400):
    rng = np.random.default_rng(seed)
    z = 30.0 * _smooth_noise(rng, (301, 301))
    p, g, centre = make_dem(z)
    x, y = centre(150, 150)
    tz = float(z[150, 150]) + 40.0
    res = run(p, vs.Target(x, y, tz), tmp_path, cc=CC)
    rows, cols = rng.integers(0, 301, n), rng.integers(0, 301, n)
    keep = np.hypot(rows - 150, cols - 150) > 3
    gd, mine = [], []
    for r, c in zip(rows[keep], cols[keep]):
        s = tl.sight_line(g, (x, y), tz, centre(r, c), 0.0, cc=CC)
        gd.append(max(float(res.need[r, c]), 0.0)); mine.append(max(s.min_visible_height, 0.0))
    return np.array(gd), np.array(mine)


def test_checker_and_gdal_agree_on_rough_terrain(make_dem, tmp_path):
    """Two different methods (GDAL's grid algorithm vs bilinear profile sampling)
    on smooth random terrain. Bounds recorded from the first run, as a regression
    guard; see docs/validation.md for the measured distribution."""
    gd, mine = agreement(make_dem, tmp_path)
    diff = gd - mine
    same_class = np.mean((gd <= 5.25) == (mine <= 5.25))
    print(f"n={diff.size} median|d|={np.median(abs(diff)):.3f} p95|d|={np.percentile(abs(diff), 95):.3f} "
          f"max|d|={abs(diff).max():.3f} class agreement={same_class:.3f}")
    # First run (seed 7, 397 cells): median |d| 1.19 ft, p95 9.5 ft, class agreement 0.995.
    # Large differences sit deep in shadow (median need ~108 ft) on steep synthetic terrain.
    assert np.median(abs(diff)) < 2.0
    assert same_class > 0.98
