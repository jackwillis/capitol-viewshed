"""Synthetic tests for the surveyed-surface model: obstacles from a surface,
the person standing on bare ground, and the target's own object.

Every geometric expectation here is worked out by hand from straight lines, so
these tests check the method, not merely that the code runs.
"""

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

import surface as sf
import terrain_los as tl
import viewshed as vs
from conftest import NODATA, X0, Y0, requires_gdal

EYE = 5.25


def write(path, z, cell):
    with rasterio.open(path, "w", driver="GTiff", width=z.shape[1], height=z.shape[0], count=1,
                       dtype="float32", crs="EPSG:7599", transform=from_origin(X0, Y0, cell, cell)) as d:
        d.write(np.asarray(z, np.float32), 1)
    return path


def centre(r, c, cell):
    return X0 + (c + 0.5) * cell, Y0 - (r + 0.5) * cell


def run_surface(tmp_path, ground, hi, lo=None, *, cell, target_rc, target_z, cc=0.0):
    ph = write(tmp_path / "hi.tif", hi, cell)
    pl = write(tmp_path / "lo.tif", hi if lo is None else lo, cell)
    x, y = centre(*target_rc, cell)
    return vs.surface_visibility(np.asarray(ground, np.float32), ph, pl, vs.Target(x, y, target_z),
                                 cc=cc, workdir=tmp_path)


# --- gridding -------------------------------------------------------------------------------

def test_keep_mask_handles_uint8_withheld_and_noise_classes():
    cls = np.array([1, 2, 7, 18, 1, 9, 17, 20])
    wh = np.array([0, 0, 0, 0, 1, 0, 0, 0], np.uint8)  # laspy returns uint8, where ~1 == 254 is truthy
    assert sf.keep_mask(cls, wh).tolist() == [True, True, False, False, False, True, True, True]


def test_highest_kept_return_per_cell_and_edge_rule():
    tr = from_origin(0.0, 3.0, 1.5, 1.5)  # 2x2 cells
    zmax = np.full((2, 2), -np.inf, np.float32)
    count = np.zeros((2, 2), np.uint32)
    x = np.array([0.2, 0.4, 1.5, 2.9, 5.0])   # 1.5 lies on the shared edge: belongs to the east cell
    y = np.array([2.9, 2.0, 2.0, 0.1, 1.0])   # last point is outside the grid
    z = np.array([10.0, 12.5, 7.0, 3.0, 99.0])
    n = sf.accumulate_max(zmax, count, x, y, z, tr)
    assert n == 4
    assert zmax.tolist() == [[12.5, 7.0], [-np.inf, 3.0]]
    assert count.tolist() == [[2, 1], [0, 1]]


# --- surface preparation --------------------------------------------------------------------

def test_gap_bounds_water_neighbours_and_unbounded():
    ground = np.zeros((20, 20), np.float32)
    water = np.zeros((20, 20), bool)
    water[:, 15:] = True
    dsm = np.zeros((20, 20), np.float32)
    dsm[:, 5] = 30.0
    dsm[9, 5] = np.nan                 # one missing cell in a wall
    dsm[2:12, 8:12] = np.nan           # a wide gap on land
    dsm[:, 16:] = np.nan               # no returns from the lake
    hi, lo, info = sf.gap_bounds(dsm, ground, water, grow=1, min_grow=1, unbounded=1e6)
    assert hi[9, 5] == 30.0 and lo[9, 5] == 0.0      # bounded by the wall either side
    assert hi[5, 9] == 1e6 and lo[5, 9] == 0.0       # interior of the wide gap: unbounded
    assert hi[5, 8] == 0.0                           # edge of the wide gap: open ground is within its 3x3 window
    assert hi[2, 10] == 0.0                          # edge away from the wall: bounded by open ground
    assert (hi[:, 16:] == 0).all() and (lo[:, 16:] == 0).all()   # water: the known level
    assert info["water_gap_cells"] == 80 and info["land_gap_unbounded"] > 0


def test_gap_fill_grows_only_where_the_window_is_empty():
    ground = np.zeros((15, 15), np.float32)
    dsm = np.zeros((15, 15), np.float32)
    dsm[4:11, 4:11] = np.nan       # 7x7 gap
    dsm[2, :] = 60.0               # a tall wall 2 cells beyond the gap's north edge
    dsm[4:11, 3] = 20.0            # a low roof edge right beside its west edge
    hi, lo, info = sf.gap_bounds(dsm, ground, np.zeros_like(dsm, bool), grow=5)
    assert hi[7, 4] == 20.0        # 5x5 window holds the roof edge (and open ground)
    assert hi[4, 7] == 60.0        # 5x5 window reaches the wall two cells beyond the edge
    assert hi[7, 7] == 20.0        # centre: nothing within 3 rings; ring 4 reaches the roof edge only
    assert info["land_gap_unbounded"] == 0 and lo[7, 7] == 0.0


def test_surface_never_below_ground():
    ground = np.full((5, 5), 10.0, np.float32)
    dsm = np.full((5, 5), 9.7, np.float32)  # e.g. a ground return below the interpolated DEM
    hi, lo, info = sf.gap_bounds(dsm, ground, np.zeros((5, 5), bool), grow=1)
    assert (hi == 10).all() and (lo == 10).all() and info["cells_raised_to_ground"] == 25


def test_opening_removes_thin_features_and_keeps_wide_ones():
    ground = np.zeros((30, 30), np.float32)
    s = ground.copy()
    s[5, :] = 30.0             # wire or 1-cell wall
    s[10:12, :] = 20.0         # 2-cell wall: narrower than the 3x3 element
    s[18:22, 18:22] = 40.0     # 4x4 building
    s[25, 25] = 50.0           # isolated return
    o = sf.open_thin(s, ground)
    assert o[5].max() == 0 and o[10:12].max() == 0 and o[25, 25] == 0
    assert (o[18:22, 18:22] == 40).all()
    assert (o <= s).all()


def test_cap_target_object_only_inside_radius():
    tr = from_origin(0.0, 30.0, 1.5, 1.5)
    s = np.full((20, 20), 100.0, np.float32)
    s[9:11, 9:11] = 130.0
    n = sf.cap_target_object([s], tr, (15.0, 15.0), radius=3.0, cap_z=110.0)
    assert n > 0
    assert (s[9:11, 9:11] == 110).all()       # the statue is replaced by a disc at the cap
    yy, xx = np.mgrid[0:20, 0:20]
    inside = np.hypot((xx + 0.5) * 1.5 - 15.0, 30.0 - (yy + 0.5) * 1.5 - 15.0) <= 3.0
    assert (s[inside] == 110).all() and (s[~inside] == 100).all() and inside.sum() == n


def test_gap_beside_target_object_does_not_borrow_its_height():
    """A cell with no kept return next to the statue must be bounded by what
    remains after the statue is removed, not by the statue itself."""
    tr = from_origin(0.0, 60.0, 1.5, 1.5)
    ground = np.zeros((40, 40), np.float32)
    z = np.full((40, 40), 50.0, np.float32)       # roof
    z[18:22, 18:22] = 80.0                         # statue, top at the target
    z[19:21, 23] = np.nan                          # gap just outside the cap radius (noise withheld)
    txy = (0.0 + 20 * 1.5, 60.0 - 20 * 1.5)
    hi, lo, info = sf.prepare(z, ground, np.zeros_like(z, bool), tr, txy, 80.0, grow=2,
                              cap_radius=4.0, cap_ring=3.0)
    assert info["cap"]["cap_z_ft"] == 50.0
    assert hi[19, 23] == 50.0 and lo[19, 23] == 0.0  # bounded by the roof, not the 80 ft statue
    assert hi.max() == 50.0


# --- endpoint geometry with GDAL --------------------------------------------------------------

@requires_gdal
def test_box_shadow_matches_straight_line_geometry(tmp_path):
    """Target 100 ft above flat ground; a 40 ft box 450-550 ft east (cell
    centres at 500..590 ft). Behind the box a person at distance D is blocked
    iff the line is below 40 at the box's far edge: D < (100 - eye) * d / 60."""
    cell = 10.0
    ground = np.zeros((61, 401), np.float32)
    s = ground.copy()
    s[25:36, 100:110] = 40.0
    res = run_surface(tmp_path, ground, s, cell=cell, target_rc=(30, 50), target_z=100.0)
    cls = vs.classify_surface(res, EYE)
    row = cls[30]
    d_far = 590.0
    boundary = (100 - EYE) * d_far / 60.0 / cell + 50   # in columns: 143.2
    assert (row[51:100] == vs.VISIBLE).all()            # between target and box
    assert (row[100:110] == vs.INSIDE).all()            # on the roof: eye inside the surface
    assert (row[110:int(boundary) - 1] == vs.BLOCKED).all()
    assert (row[int(boundary) + 2:] == vs.VISIBLE).all()
    assert (cls[5, 51:] == vs.VISIBLE).all()            # beside the box: unaffected
    # Needed eye height 700 ft from the target: 100 - 60 * 700 / d, d between 590 and 595 ft.
    need = vs.surface_need_above_ground(res)[30, 120]
    assert 100 - 60 * 700 / 590 - 0.2 <= need <= 100 - 60 * 700 / 595 + 0.2


@requires_gdal
def test_low_object_is_not_inside_at_eye_height(tmp_path):
    cell = 10.0
    ground = np.zeros((21, 101), np.float32)
    s = ground.copy()
    s[10, 70] = 3.0  # a parked car
    res = run_surface(tmp_path, ground, s, cell=cell, target_rc=(10, 10), target_z=50.0)
    assert vs.classify_surface(res, EYE)[10, 70] == vs.VISIBLE
    assert vs.classify_surface(res, 2.5)[10, 70] == vs.INSIDE


@requires_gdal
def test_surface_never_reveals_what_terrain_hides(make_dem, tmp_path):
    """Adding obstacles can only remove lines of sight (same endpoints)."""
    from test_viewshed import _smooth_noise
    rng = np.random.default_rng(3)
    z = (25.0 * _smooth_noise(rng, (201, 201))).astype(np.float32)
    s = z.copy()
    for _ in range(60):
        r, c = rng.integers(0, 195, 2)
        h, w = rng.integers(2, 6, 2)
        s[r:r + h, c:c + w] += rng.uniform(5, 60)
    s[95:106, 95:106] = z[95:106, 95:106]  # keep the target's surroundings open
    p, _, cen = make_dem(z)
    x, y = cen(100, 100)
    tz = float(z[100, 100]) + 60.0
    terr = vs.classify(vs.terrain_visibility(p, vs.Target(x, y, tz), cc=0.0, workdir=tmp_path), EYE)
    res = run_surface(tmp_path, z, s, cell=10.0, target_rc=(100, 100), target_z=tz)
    surf = vs.classify_surface(res, EYE)
    assert not ((surf == vs.VISIBLE) & (terr != vs.VISIBLE)).any()
    assert ((terr == vs.VISIBLE) & (surf == vs.BLOCKED)).sum() > 1000  # and the boxes matter


@requires_gdal
def test_target_object_cap_removes_self_occlusion_but_keeps_the_building(tmp_path):
    """A statue (top at the target, shoulders 0.2 ft lower within 4 ft) on a
    lantern (top 180 ft, radius 15 ft) on a building (80 ft, radius 100 ft),
    on flat ground at 0, with 2 ft cells.

    Without the cap, the statue's own returns block lines to its tip.
    With the cap (radius 6 ft, at the lantern top), the building still hides the
    tip from people near it: a line from 200 ft to an eye 5.25 ft up at
    distance D clears the building edge (r = 100, h = 80) iff
    D >= 194.75 * 100 / 120 = 162 ft.
    """
    cell, n = 2.0, 601
    rc = (300, 300)
    yy, xx = np.mgrid[0:n, 0:n]
    r = np.hypot(yy - 300, xx - 300) * cell
    ground = np.zeros((n, n), np.float32)
    s = ground.copy()
    s[r <= 100] = 80.0
    s[r <= 15] = 180.0
    s[r <= 4] = 199.8
    s[300, 300] = 200.0
    tz = 200.0
    raw = vs.classify_surface(run_surface(tmp_path, ground, s, cell=cell, target_rc=rc, target_z=tz), EYE)
    far = (r > 200) & (r < 590)
    assert (raw[far] == vs.BLOCKED).mean() > 0.9          # the hazard: self-occlusion

    capped = s.copy()
    sf.cap_target_object([capped], from_origin(X0, Y0, cell, cell), centre(*rc, cell), 6.0, 180.0)
    res = run_surface(tmp_path, ground, capped, cell=cell, target_rc=rc, target_z=tz)
    assert res.observer_cell_z == 180.0 and res.oz == 20.0  # target stays at 200: nothing double-counted
    cls = vs.classify_surface(res, EYE)
    assert (cls[(r > 105) & (r < 150)] == vs.BLOCKED).all()   # the building still hides the tip
    assert (cls[(r > 175) & (r < 590)] == vs.VISIBLE).all()   # and the statue no longer does
    assert (cls[r <= 100] == vs.INSIDE).all()


@requires_gdal
def test_gap_in_wall_is_unknown_behind_it_only(tmp_path):
    cell = 10.0
    ground = np.zeros((61, 201), np.float32)
    water = np.zeros_like(ground, bool)
    water[:, 150:] = True
    dsm = ground.copy()
    dsm[:, 100] = 60.0
    dsm[29:32, 100] = np.nan       # three missing cells in the wall
    dsm[:, 160:170] = np.nan       # the lake returned nothing
    hi, lo, _ = sf.gap_bounds(dsm, ground, water, grow=2)
    res = run_surface(tmp_path, ground, hi, lo, cell=cell, target_rc=(30, 20), target_z=40.0)
    cls = vs.classify_surface(res, EYE)
    assert (cls[30, 101:140] == vs.UNKNOWN).all()   # behind the gap: depends on what is missing
    assert (cls[5, 101:] == vs.BLOCKED).all()       # behind solid wall
    assert (cls[:, 21:100] == vs.VISIBLE).all()     # in front of the wall


@requires_gdal
def test_checker_and_gdal_on_blocky_surface(tmp_path):
    """GDAL against the independent checker, on bare ground plus boxes, with the
    person on the ground. Two readings of the same surface: nearest-cell (each
    cell a solid column) and bilinear. Bounds recorded from the first run."""
    from test_viewshed import _smooth_noise
    rng = np.random.default_rng(11)
    cell = 10.0
    z = (20.0 * _smooth_noise(rng, (241, 241))).astype(np.float32)
    s = z.copy()
    for _ in range(120):
        r0, c0 = rng.integers(0, 235, 2)
        h, w = rng.integers(2, 7, 2)
        s[r0:r0 + h, c0:c0 + w] += rng.uniform(10, 50)
    s[115:126, 115:126] = z[115:126, 115:126]
    tz = float(z[120, 120]) + 80.0
    res = run_surface(tmp_path, z, s, cell=cell, target_rc=(120, 120), target_z=tz)
    cls = vs.classify_surface(res, EYE)
    tr = from_origin(X0, Y0, cell, cell)
    sg, gg = tl.Grid(s, tr), tl.Grid(z, tr)
    tx, ty = centre(120, 120, cell)
    agree = {"nearest": [], "bilinear": []}
    rows, cols = rng.integers(0, 241, 600), rng.integers(0, 241, 600)
    for r0, c0 in zip(rows, cols):
        if cls[r0, c0] not in (vs.VISIBLE, vs.BLOCKED) or np.hypot(r0 - 120, c0 - 120) < 4:
            continue
        for m in agree:
            sl = tl.sight_line(sg, (tx, ty), tz, centre(r0, c0, cell), EYE, step=cell / 8,
                               ground=gg, method=m)
            agree[m].append((sl.status == "visible") == (cls[r0, c0] == vs.VISIBLE))
    rate = {m: float(np.mean(v)) for m, v in agree.items()}
    print("class agreement", rate, "n", len(agree["nearest"]))
    assert len(agree["nearest"]) > 300
    assert rate["nearest"] > 0.9 and rate["bilinear"] > 0.9
