"""Synthetic geometry for the canopy experiment (#11): interval columns, the
evidence categories and the scenario surfaces."""

import numpy as np
import pytest
from rasterio.transform import from_origin

import canopy as C
import solid_column as S

X0, Y0, CELL = 800000.0, 490000.0, 1.5
EYE = 5.25


def grid(n=81, ground=0.0):
    tr = from_origin(X0, Y0, CELL, CELL)
    g = np.full((n, n), ground, np.float32)
    return tr, g


def centre(r, c):
    return X0 + (c + 0.5) * CELL, Y0 - (r + 0.5) * CELL


def line(top, bot, g, tr, target_rc, tz, obs_rc, eye=EYE, cc=0.0):
    tx, ty = centre(*target_rc)
    ox, oy = centre(*obs_rc)
    return C.interval_line(top, bot, g, tr, tx, ty, tz, ox, oy, eye, cc)


def test_no_bottom_reproduces_the_solid_column_reference():
    """With every bottom at -inf the interval engine is S0, line for line."""
    rng = np.random.default_rng(5)
    tr, g = grid()
    g += rng.uniform(0, 3, g.shape).astype(np.float32)
    top = g.copy()
    idx = rng.integers(0, 81, (120, 2))
    top[idx[:, 0], idx[:, 1]] += rng.uniform(2, 50, 120).astype(np.float32)
    bot = np.full(g.shape, -np.inf, np.float32)
    tx, ty = centre(40, 40)
    top[40, 40] = g[40, 40]
    for x, y in rng.uniform(0, 81 * CELL, (300, 2)) + [X0, Y0 - 81 * CELL]:
        for cc in (0.0, 0.85714 * 3e4):
            a = S.exact_line(top, g, tr, tx, ty, 70.0, x, y, EYE, cc)
            b = C.interval_line(top, bot, g, tr, tx, ty, 70.0, x, y, EYE, cc)
            assert a["blocked"] == b["blocked"]
            assert np.array_equal(a["hit"], b["hit"])


def test_clear_under_crown_blocked_by_trunk_and_by_building_behind():
    tr, g = grid()
    top = g.copy()
    bot = np.full(g.shape, -np.inf, np.float32)
    # Target at row 40, col 0, 60 ft up; observer at row 40, col 70 (105 ft away).
    # Line height at the crown (col 64, ~9 ft from the eye): 5.25 + 54.75 * 9/105 ~ 9.9 ft.
    top[40, 64] = 35.0
    assert line(top, bot, g, tr, (40, 0), 60.0, (40, 70))["blocked"]            # S0: solid column
    bot[40, 64] = 15.0
    r = line(top, bot, g, tr, (40, 0), 60.0, (40, 70))
    assert not r["blocked"]                                                       # clear under the crown
    bot[40, 64] = 9.0
    assert line(top, bot, g, tr, (40, 0), 60.0, (40, 70))["blocked"]            # crown base below the line
    bot[40, 64] = -np.inf                                                         # trunk cell: solid again
    assert line(top, bot, g, tr, (40, 0), 60.0, (40, 70))["blocked"]
    bot[40, 64] = 15.0
    top[40, 30] = 40.0                                                            # a wall behind the tree
    assert line(top, bot, g, tr, (40, 0), 60.0, (40, 70))["blocked"]


def test_line_through_the_crown_itself_and_above_it():
    tr, g = grid()
    top = g.copy()
    bot = np.full(g.shape, -np.inf, np.float32)
    # Crown 40 cells (60 ft) from the eye: the line is ~ 5.25 + 54.75*60/105 = 36.5 ft high there.
    top[40, 30], bot[40, 30] = 45.0, 20.0
    assert line(top, bot, g, tr, (40, 0), 60.0, (40, 70))["blocked"]            # passes through it
    top[40, 30] = 30.0
    assert not line(top, bot, g, tr, (40, 0), 60.0, (40, 70))["blocked"]        # passes over it


def test_ground_under_an_opened_cell_still_blocks():
    tr, g = grid()
    top = g.copy()
    bot = np.full(g.shape, -np.inf, np.float32)
    g[40, 64] = 12.0                     # a hump under the crown, above the line (~9.9 ft)
    top[40, 64], bot[40, 64] = 35.0, 20.0
    r = line(top, bot, g, tr, (40, 0), 60.0, (40, 70))
    assert r["blocked"] and r["ground_hit"].any()


def test_dense_sampler_agrees_with_exact_intervals():
    """Independent check: sample each line at 1/32 cell; a sampled point inside
    [bot, top] or below the ground blocks. The sampler can miss corner clips but
    must never block a line the exact test leaves clear."""
    rng = np.random.default_rng(9)
    tr, g = grid()
    top, bot = g.copy(), np.full(g.shape, -np.inf, np.float32)
    idx = rng.integers(0, 81, (150, 2))
    top[idx[:, 0], idx[:, 1]] = rng.uniform(10, 50, 150).astype(np.float32)
    half = idx[:75]
    bot[half[:, 0], half[:, 1]] = rng.uniform(3, 9, 75).astype(np.float32)
    top[40, 40], bot[40, 40] = 0.0, -np.inf
    tx, ty = centre(40, 40)
    agree = n = 0
    for x, y in rng.uniform(0, 81 * CELL, (300, 2)) + [X0, Y0 - 81 * CELL]:
        e = C.interval_line(top, bot, g, tr, tx, ty, 60.0, x, y, EYE, 0.0)
        oc, orow = int((x - X0) // CELL), int((Y0 - y) // CELL)
        t = np.linspace(0, 1, int(np.hypot(x - tx, y - ty) / CELL * 32) + 2)
        px, py = tx + t * (x - tx), ty + t * (y - ty)
        z = 60.0 + t * (g[orow, oc] + EYE - 60.0)
        cc_, rr = np.floor((px - X0) / CELL).astype(int), np.floor((Y0 - py) / CELL).astype(int)
        own = ((cc_ == oc) & (rr == orow)) | ((cc_ == 40) & (rr == 40))
        blk = ~own & (((z < top[rr, cc_]) & (z > bot[rr, cc_])) | (z < g[rr, cc_]))
        s = bool(blk.any())
        if s:
            assert e["blocked"]
        agree += s == e["blocked"]
        n += 1
    assert agree / n > 0.97


def test_eye_inside_semantics_under_a_crown():
    assert C.eye_inside(30.0, -np.inf, 0.0, EYE)             # solid column above the eye
    assert not C.eye_inside(30.0, 12.0, 0.0, EYE)            # standing under the crown base
    assert C.eye_inside(30.0, 4.0, 0.0, EYE)                 # crown reaches below eye level
    assert not C.eye_inside(5.0, -np.inf, 0.0, EYE)          # low object


def test_return_stats_and_crown_base_need_ground_evidence():
    shape = (5, 5)
    # cell (2,2): ground return, branch returns at 14 and 30 ft; cell (2,3): returns at 9 ft and 25 ft,
    # no ground return; cell (1,1): a ground-classed return 1.5 ft up (DEM error) is not a crown base.
    rows = np.array([2, 2, 2, 2, 3 - 1, 2, 1, 1, 1])
    cols = np.array([2, 2, 2, 3, 3, 1, 1, 1, 2])
    hag = np.array([0.2, 14.0, 30.0, 9.0, 25.0, 0.0, 1.5, 0.1, 0.3])
    cls = np.array([2, 1, 1, 1, 1, 2, 2, 2, 2])
    st = C.return_stats(rows, cols, hag, cls, shape)
    assert st["n"][2, 2] == 3 and st["n_ground"][2, 2] == 1
    assert st["base"][2, 2] == 14.0 and st["top"][2, 2] == 30.0
    assert st["base"][2, 3] == 9.0 and st["n_ground"][2, 3] == 0
    assert np.isnan(st["base"][1, 1])
    base, sup = C.crown_base(st, size=3, min_ground_cell=1, min_ground_nbr=3)
    assert base[2, 2] == 9.0                      # neighbourhood minimum: the lower branch next door counts
    assert sup[2, 2]                              # ground returns in the cell (1) and around it (4)
    assert not sup[2, 3]                          # no pulse reached the ground in this cell
    st2 = dict(st, n_ground=np.zeros(shape, np.int64))
    assert not C.crown_base(st2)[1].any()         # missing returns are never clearance


def _cats():
    top = np.array([[20.0, 20.0, 20.0, 2.0, np.nan, 5.0]])
    raised = np.array([[10, 10, 10, 0, 0, 2]])
    multi = np.array([[9, 1, 3, 0, 0, 0]])
    gap = np.isnan(top)
    fp = np.array([[False, False, False, False, False, False]])
    sup = np.array([[True, True, True, True, False, True]])
    return top, raised, multi, gap, fp, sup


def test_categories_never_call_footprints_or_solid_cells_vegetation():
    top, raised, multi, gap, fp, sup = _cats()
    cat = C.categories(top, raised, multi, gap, fp, sup)
    assert cat.tolist() == [[C.C_VEG_SUP, C.C_SOLID, C.C_MIXED, C.C_NONE, C.C_GAP, C.C_LOW]]
    fp[0, 0] = True                                # a tree-like cell inside a footprint stays hard
    assert C.categories(top, raised, multi, gap, fp, sup)[0, 0] == C.C_HARD
    sup[0, 0], fp[0, 0] = False, False
    assert C.categories(top, raised, multi, gap, fp, sup)[0, 0] == C.C_VEG_UNSUP


def test_scenarios_nest_and_leave_hard_gap_and_unsupported_cells_alone():
    rng = np.random.default_rng(2)
    n = 40
    dem = rng.uniform(0, 2, (n, n)).astype(np.float32)
    hi = dem + rng.uniform(0, 40, (n, n)).astype(np.float32)
    lo = np.minimum(hi, dem + rng.uniform(0, 40, (n, n)).astype(np.float32))
    cat = rng.integers(0, 8, (n, n)).astype(np.uint8)
    fp = cat == C.C_HARD
    base = rng.uniform(4, 20, (n, n))
    trunks = rng.random((n, n)) < 0.05
    apex = rng.random((n, n)) < 0.05
    sc = C.scenarios(hi, lo, dem, cat, fp, base, trunks, apex)
    veg = (cat == C.C_VEG_SUP) | (cat == C.C_VEG_UNSUP)
    keep = ~veg
    for k in ("S1", "S2", "S2t"):
        assert np.array_equal(sc[k][0][keep], hi[keep]) and np.array_equal(sc[k][1][keep], lo[keep])
    for k in ("S2", "S2t"):
        opened = np.isfinite(sc[k][2])
        assert not (opened & (cat != C.C_VEG_SUP)).any()      # only supported vegetation is opened
        assert not (opened & trunks).any()
        assert np.all(sc[k][2][opened] >= dem[opened])          # bottoms never below the ground
    assert not (np.isfinite(sc["S2t"][2]) & apex).any()
    # H keeps every footprint cell as S0 and nothing else.
    assert np.array_equal(sc["H"][0][fp], hi[fp]) and np.array_equal(sc["H"][0][~fp], dem[~fp])
    # Nesting of occupied volume: S1 <= S2 <= S0 cell by cell (S2's interval lies in S0's column).
    assert np.all(sc["S1"][0] <= sc["S2"][0]) and np.all(sc["S2"][0] <= hi)


def test_apexes_pick_local_maxima_of_vegetation_only():
    t = np.zeros((7, 7))
    t[3, 3], t[3, 4], t[0, 0] = 40.0, 35.0, 50.0
    veg = t > 0
    veg[0, 0] = False
    a = C.apexes(t, veg, size=5, min_ft=15.0)
    assert a[3, 3] and not a[3, 4] and not a[0, 0]


@pytest.mark.parametrize("split", [1, 2, 3])
def test_answer_does_not_depend_on_cell_size_of_a_uniform_crown(split):
    """A crown slab of the same physical extent, gridded at 1.5 / split ft, gives the same answer."""
    cell = CELL / split
    n = 81 * split
    tr = from_origin(X0, Y0, cell, cell)
    g = np.zeros((n, n), np.float32)
    top, bot = g.copy(), np.full(g.shape, -np.inf, np.float32)
    r0 = 40 * split
    top[r0:r0 + split, 60 * split:62 * split] = 35.0
    bot[r0:r0 + split, 60 * split:62 * split] = 15.0
    tx, ty = X0 + 0.75, Y0 - 40.75 * CELL
    ox, oy = X0 + 70.75 * CELL, ty
    for b, want in ((15.0, False), (12.0, True)):
        bot[r0:r0 + split, 60 * split:62 * split] = b
        assert C.interval_line(top, bot, g, tr, tx, ty, 60.0, ox, oy, EYE, 0.0)["blocked"] is want


def test_strict_support_needs_a_sampled_crown():
    """A single high return over bare ground (a branch tip or a wire) is supported
    clearance under the basic rule but not under the strict one."""
    shape = (3, 3)
    rows = np.array([1, 1] + [r for r in range(3) for _ in range(2)])
    cols = np.array([1, 1] + [1, 1, 0, 0, 2, 2])
    hag = np.array([30.0, 0.0, 0.0, 0.1, 0.0, 0.2, 0.1, 0.0])
    cls = np.array([1, 2, 2, 2, 2, 2, 2, 2])
    st = C.return_stats(rows, cols, hag, cls, shape)
    assert st["n_obst"][1, 1] == 1
    assert C.crown_base(st)[1][1, 1]
    assert not C.crown_base(st, min_ground_nbr=5, min_obst_nbr=5)[1][1, 1]
