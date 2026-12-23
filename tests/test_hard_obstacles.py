"""Synthetic tests for the hard-obstacle brackets (#11/#12)."""

import numpy as np
from rasterio.transform import from_origin

import canopy as C
import hard_obstacles as HO

X0, Y0, CELL = 800000.0, 490000.0, 1.5


def test_label8_uses_eight_connectivity_and_counts_sizes():
    m = np.zeros((6, 6), bool)
    m[0, 0] = m[1, 1] = m[2, 2] = True          # diagonal chain: one component
    m[5, 5] = True                              # isolated
    m[4, 0:3] = True                            # row of three
    lab, sizes = HO.label8(m)
    assert lab[0, 0] == lab[1, 1] == lab[2, 2] > 0
    assert len({lab[0, 0], lab[5, 5], lab[4, 0]}) == 3
    assert sorted(sizes[1:].tolist()) == [1, 3, 3]
    assert (lab[~m] == 0).all()
    assert sizes[lab[4, 1]] == 3


def test_refine_splits_solid_by_area_and_places_trunks_and_multi_return_roofs():
    cat = np.full((20, 20), C.C_NONE, np.uint8)
    cat[0:10, 0:10] = C.C_SOLID                 # 100 cells = 225 ft2: large
    cat[15, 15] = C.C_SOLID                     # one cell: small
    cat[12, 0:5] = C.C_VEG_SUP
    cat[18, 0:4] = C.C_HARD
    trunks = np.zeros(cat.shape, bool)
    trunks[12, 2] = trunks[5, 5] = trunks[18, 1] = trunks[15, 15] = True
    fpm = np.zeros(cat.shape, bool)
    fpm[18, 3] = True
    r = HO.refine(cat, trunks, fp_multi=fpm)
    assert r[0, 0] == C.C_SOLID and r[15, 15] == HO.C_SOLID_SMALL
    assert r[12, 2] == HO.C_TRUNK and r[12, 1] == C.C_VEG_SUP
    assert r[5, 5] == C.C_SOLID                 # a trunk record never weakens a large solid area
    assert r[18, 1] == C.C_HARD                 # ... nor a footprint
    assert r[18, 3] == HO.C_FP_MULTI
    assert r[15, 15] == HO.C_SOLID_SMALL        # a record over a non-vegetation cell keeps that cell's class
    # 88 cells (198 ft2) is just under the threshold
    cat2 = np.full((20, 20), C.C_NONE, np.uint8)
    cat2[0:8, 0:11] = C.C_SOLID
    assert (HO.refine(cat2, np.zeros(cat2.shape, bool))[0:8, 0:11] == HO.C_SOLID_SMALL).all()


def _random_world(seed=3, n=60):
    rng = np.random.default_rng(seed)
    dem = rng.uniform(0, 2, (n, n)).astype(np.float32)
    hi = dem + rng.choice([0, 0, 4, 10, 30], (n, n)).astype(np.float32)
    lo = np.where(rng.random((n, n)) < 0.05, dem, hi).astype(np.float32)
    refined = rng.choice([0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11], (n, n)).astype(np.uint8)
    base = np.where(rng.random((n, n)) < 0.7, rng.uniform(3, 20, (n, n)), np.nan)
    roof = np.where(rng.random((n, n)) < 0.7, rng.uniform(5, 25, (n, n)), np.nan)
    return dem, hi, lo, refined, base, roof


def test_brackets_nest_cell_by_cell():
    dem, hi, lo, refined, base, roof = _random_world()
    sc = HO.scenarios(hi, lo, dem, refined, trunk_top_ft=base, roof_ft=roof)
    for gi, s0 in ((0, hi), (1, lo)):
        assert (sc["HA_cap"][gi] <= sc["HA"][gi] + 1e-6).all()
        assert (sc["HA"][gi] <= sc["HB"][gi] + 1e-6).all()
        assert (sc["HB"][gi] <= s0 + 1e-6).all()
        assert (sc["HA_cap"][gi] >= dem - 1e-6).all()
    for s in sc.values():
        assert np.isneginf(s[2]).all()
    # what each bracket keeps
    amb = np.isin(refined, HO.AMBIGUOUS)
    assert np.array_equal(sc["HA"][0][amb], dem[amb])
    veg = refined == C.C_VEG_SUP
    assert np.array_equal(sc["HB"][0][veg], dem[veg])
    keep = np.isin(refined, (C.C_HARD, C.C_SOLID, C.C_GAP, HO.C_FP_MULTI))
    assert np.array_equal(sc["HA"][0][keep], hi[keep]) and np.array_equal(sc["HB"][1][keep], lo[keep])


def test_trunk_and_roof_caps():
    dem = np.zeros((3, 3), np.float32)
    hi = np.full((3, 3), 40.0, np.float32)
    refined = np.array([[HO.C_TRUNK, HO.C_TRUNK, HO.C_FP_MULTI],
                        [HO.C_FP_MULTI, C.C_HARD, C.C_MIXED],
                        [C.C_VEG_SUP, C.C_SOLID, C.C_GAP]], np.uint8)
    base = np.array([[12.0, np.nan, 5.0]] * 3)
    roof = np.array([[np.nan, np.nan, 18.0], [np.nan, 18.0, 18.0], [np.nan] * 3])
    sc = HO.scenarios(hi, hi, dem, refined, trunk_top_ft=base, roof_ft=roof)
    hb, ha, cap = sc["HB"][0], sc["HA"][0], sc["HA_cap"][0]
    assert hb[0, 0] == 12.0                     # trunk to its crown base
    assert hb[0, 1] == 40.0                     # no base estimate: S0 column kept
    assert ha[0, 0] == 0.0                      # HA drops trunks
    assert cap[0, 2] == 18.0 and ha[0, 2] == 40.0
    assert cap[1, 0] == 40.0                    # no roof estimate: unchanged
    assert hb[1, 2] == 40.0 and ha[1, 2] == 0.0 # mixed is ambiguous
    assert hb[2, 0] == 0.0 and ha[2, 0] == 0.0  # supported vegetation is soft


def test_roof_cap_uses_the_buildings_own_cells_and_needs_enough_of_them():
    fp_id = np.zeros((4, 10), np.int64)
    fp_id[0:2, 0:5] = 1                         # building 1: 10 cells
    fp_id[3, 0:3] = 2                           # building 2: 3 cells
    top = np.full(fp_id.shape, 20.0)
    top[0, 0] = 45.0                            # a tree over the roof
    refined = np.where(fp_id > 0, C.C_HARD, C.C_NONE).astype(np.uint8)
    refined[0, 0] = HO.C_FP_MULTI
    cap = HO.roof_cap(fp_id, top, refined)
    assert cap[0, 0] == 20.0 and cap[1, 4] == 20.0
    assert np.isnan(cap[3, 0])                  # 3 < ROOF_MIN_CELLS
    assert np.isnan(cap[2, 5])                  # outside every footprint


def test_dilate_ids_grows_into_unlabelled_ring_only():
    ids = np.zeros((5, 7), np.int64)
    ids[2, 1] = 3
    ids[2, 5] = 7
    d = HO.dilate_ids(ids, 1)
    assert d[2, 1] == 3 and d[2, 5] == 7
    assert d[1, 0] == 3 and d[3, 6] == 7
    assert d[2, 3] == 0                         # two cells from each: not reached
    assert HO.dilate_ids(ids, 2)[2, 3] == 7     # where rings meet, the larger id wins


def test_line_visibility_nests_and_attribution_counts_bracket_lines():
    tr = from_origin(X0, Y0, CELL, CELL)
    dem, hi, lo, refined, base, roof = _random_world(seed=11, n=50)
    hi = np.where(np.random.default_rng(1).random(hi.shape) < 0.85, dem, hi).astype(np.float32)
    sc = HO.scenarios(hi, hi, dem, refined, trunk_top_ft=base, roof_ft=roof)
    sc["S0"] = (hi, hi, np.full(hi.shape, -np.inf, np.float32))
    tx, ty = X0 + 25.5 * CELL, Y0 - 25.5 * CELL
    rng = np.random.default_rng(2)
    blocked = {k: [] for k in sc}
    masks = []
    for ox, oy in rng.uniform(0, 50 * CELL, (250, 2)) + [X0, Y0 - 50 * CELL]:
        for k, (top, _, bot) in sc.items():
            r = C.interval_line(top, bot, dem, tr, tx, ty, 40.0, ox, oy, 5.25, 0.0)
            blocked[k].append(r["blocked"])
            if k == "HB":
                masks.append(C.blocker_mask(r, refined))
    b = {k: np.array(v) for k, v in blocked.items()}
    assert not (b["HA_cap"] & ~b["HA"]).any()
    assert not (b["HA"] & ~b["HB"]).any()
    assert not (b["HB"] & ~b["S0"]).any()
    att = HO.ambiguity_attribution(np.array(masks, np.uint16), b["HB"], b["HA"])
    assert att["lines"] == int((b["HB"] & ~b["HA"]).sum()) > 0
    # every bracket line is blocked by at least one ambiguous class
    assert max(att["involves"].values()) > 0
    for k in att["sole_ambiguous"]:
        assert att["sole_ambiguous"][k] <= att["involves"][k] <= att["lines"]


def test_attribution_on_hand_made_masks():
    m = np.array([1 << C.C_MIXED, (1 << C.C_MIXED) | (1 << HO.C_TRUNK), 1 << C.C_HARD, 1 << HO.C_SOLID_SMALL],
                 np.uint16)
    hb = np.array([True, True, True, True])
    ha = np.array([False, False, True, False])
    a = HO.ambiguity_attribution(m, hb, ha)
    assert a["lines"] == 3
    assert a["involves"][HO.NAMES[C.C_MIXED]] == 2 and a["sole_ambiguous"][HO.NAMES[C.C_MIXED]] == 1
    assert a["sole_ambiguous"][HO.NAMES[HO.C_TRUNK]] == 0
    assert a["sole_ambiguous"][HO.NAMES[HO.C_SOLID_SMALL]] == 1


def test_refill_gaps_borrows_only_from_cells_the_scenario_keeps():
    dem = np.zeros((9, 9), np.float32)
    water = np.zeros(dem.shape, bool)
    gap = np.zeros(dem.shape, bool)
    gap[4, 4] = gap[1, 1] = True
    top = dem.copy()
    top[4, 5] = 0.0                              # a crown cell the scenario removed (now at the DEM)
    top[1, 2] = 30.0                             # a building cell the scenario keeps
    orig = top.copy()
    orig[4, 4] = 40.0                            # the S0 fill borrowed the removed crown's 40 ft
    orig[1, 1] = 30.0
    out = HO.refill_gaps(orig, gap, dem, water, grow=40)
    assert out[4, 4] == 0.0                      # no kept obstacle nearby: bare ground
    assert out[1, 1] == 30.0                     # still bounded by the kept building
    assert np.array_equal(out[~gap], orig[~gap])
    assert (out <= orig).all()
