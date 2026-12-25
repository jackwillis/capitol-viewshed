"""Vegetation sensitivity of the landmark score (#11): geometry, protection rules and accounting. Synthetic only."""

import math

import numpy as np
import pytest

import canopy as C
import landmark_batch as B
import landmark_extent as le
import parts_fixture as pf
import winter_report as WR
import winter_sensitivity as W
from test_landmark_batch import fake_prepared

EYE_Z = pf.EYE


def angles(n_phi=41, n_el=120):
    return np.linspace(-0.09, 0.09, n_phi), np.linspace(-0.01, 0.26, n_el)


def raised(columns, hang, bottom, top, phis, els, cc=0.0, smax=700.0):
    return W.render_raised(columns, hang, bottom, top, pf.TR, pf.OX, pf.OY, EYE_Z, phis, els, smax, cc)


def random_crowns(seed):
    """The stepped tower behind random boxes, some of which hang as crowns over bumpy ground."""
    rng = np.random.default_rng(seed)
    tower, mask = pf.scene("self")
    ground = rng.uniform(0, 1, tower.shape).astype(np.float32)
    solid, hang = np.maximum(tower, ground), np.zeros(tower.shape, bool)
    bottom = np.full(tower.shape, np.inf, np.float32)
    for q in range(40):
        r, c = rng.integers(20, 100), rng.integers(20, 270)
        sel = np.zeros_like(mask)
        sel[r:r + rng.integers(1, 8), c:c + rng.integers(1, 8)] = True
        sel &= ~mask
        h = rng.uniform(8, 45)
        solid[sel] = h
        hang[sel] = q % 4 != 0
        bottom[sel] = rng.uniform(5.3, h) if q % 4 else np.inf
    return ground, solid.astype(np.float32), hang, bottom, mask


@pytest.mark.parametrize("cc", [0.0, 0.85714])
def test_without_hanging_crowns_it_is_the_reference_render(cc):
    _, solid, hang, bottom, _ = random_crowns(1)
    phis, els = angles()
    got = raised(solid, np.zeros_like(hang), bottom, solid, phis, els, cc)
    want = le.render(solid, pf.TR, pf.OX, pf.OY, EYE_Z, phis, els, 700.0, cc)
    for a, b in zip(got, want):
        assert np.array_equal(a, b, equal_nan=True)


def test_crown_blocks_exactly_the_band_worked_out_by_hand():
    """One cell of crown from 20 to 28 ft, its near face 209.25 ft and its far face 210.75 ft away."""
    z, mask = pf.scene("clear")
    top, hang = z.copy(), np.zeros(z.shape, bool)
    top[:, 150], hang[:, 150] = 28.0, True
    bottom = np.where(hang, 20.0, np.inf).astype(np.float32)
    els = np.arctan(np.linspace(0.0, 0.2, 401))
    R, Q, _ = raised(z, hang, bottom, top, np.array([0.0]), els)
    t = np.tan(els)
    expect = (t > (20.0 - EYE_Z) / 210.75) & (t < (28.0 - EYE_Z) / 209.25)
    assert np.array_equal(Q[0] == 150, expect) and expect.sum() > 50
    # Under it and over it, the rays go on to what they would have met without the crown.
    R0, Q0, _ = le.render(z, pf.TR, pf.OX, pf.OY, EYE_Z, np.array([0.0]), els, 700.0, 0.0)
    assert np.array_equal(Q[0][~expect], Q0[0][~expect]) and mask[R[0][~expect & (Q0[0] >= 0)], Q[0][~expect & (Q0[0] >= 0)]].any()


@pytest.mark.parametrize("seed", range(6))
def test_against_an_independent_point_sampler(seed):
    """March each ray in 0.02 ft steps and stop at the first point inside an obstacle."""
    ground, solid, hang, bottom, _ = random_crowns(seed)
    columns = np.where(hang, ground, solid).astype(np.float32)
    rng = np.random.default_rng(100 + seed)
    phis, els = rng.uniform(-0.12, 0.12, 12), np.sort(rng.uniform(-0.01, 0.25, 25))
    R, Q, _ = raised(columns, hang, bottom, solid, phis, els)
    s = np.arange(0.01, 560.0, 0.02)
    agree = total = 0
    for i, p in enumerate(phis):
        c = np.floor((pf.OX + s * math.cos(p) - pf.X0) / pf.CELL).astype(int)
        r = np.floor((pf.Y0 - pf.OY - s * math.sin(p)) / pf.CELL).astype(int)
        ok = (c >= 0) & (c < pf.W) & (r >= 0) & (r < pf.H) & ~((r == pf.ROW0) & (c == 10))
        r, c, d = r[ok], c[ok], s[ok]
        for j, e in enumerate(els):
            h = EYE_Z + d * math.tan(e)
            inside = (h < columns[r, c]) | (hang[r, c] & (h > bottom[r, c]) & (h < solid[r, c]))
            n = int(np.argmax(inside)) if inside.any() else None
            total += 1
            if n is None:
                agree += R[i, j] < 0                                  # it may miss a corner cut, never invent one
                continue
            assert R[i, j] >= 0
            assert math.hypot(Q[i, j] - 10, R[i, j] - pf.ROW0) <= math.hypot(c[n] - 10, r[n] - pf.ROW0) + 1e-9
            agree += (R[i, j], Q[i, j]) == (r[n], c[n])
    assert agree / total > 0.98


def test_visibility_nests_ray_by_ray():
    """Solid crowns hide at least what hanging ones hide, and those at least what no crowns hide."""
    phis, els = angles()
    total = np.zeros(3, int)
    for seed in range(8):
        ground, solid, hang, bottom, mask = random_crowns(seed)
        columns = np.where(hang, ground, solid).astype(np.float32)
        cap = lambda h: (h[0] >= 0) & mask[h[0], h[1]]                                          # noqa: E731
        a = cap(le.render(solid, pf.TR, pf.OX, pf.OY, EYE_Z, phis, els, 700.0, 0.0))
        b = cap(raised(columns, hang, bottom, solid, phis, els))
        d = cap(le.render(columns, pf.TR, pf.OX, pf.OY, EYE_Z, phis, els, 700.0, 0.0))
        assert not (a & ~b).any() and not (b & ~d).any()
        total += a.sum(), b.sum(), d.sum()
    assert total[0] < total[1] < total[2]


def test_trunks_ground_and_crowns_behind_the_landmark():
    z, mask = pf.scene("clear")
    phis, els = np.array([0.0]), np.arctan(np.linspace(0.0, 0.2, 200))
    top, hang = z.copy(), np.zeros(z.shape, bool)
    top[:, 150], hang[:, 150] = 28.0, True
    bottom = np.where(hang, 20.0, np.inf).astype(np.float32)
    low = np.tan(els) < (20.0 - EYE_Z) / 210.75
    assert not (raised(z, hang, bottom, top, phis, els)[1][0][low] == 150).any()
    trunk = top.copy()                                                        # not hanging: a column
    assert (raised(trunk, np.zeros_like(hang), bottom, top, phis, els)[1][0][low] == 150).all()
    hump = z.copy()
    hump[:, 150] = 12.0                                                       # ground rising under the crown
    under = np.tan(els) < (12.0 - EYE_Z) / 210.75
    assert (raised(hump, hang, bottom, top, phis, els)[1][0][under] == 150).all()
    behind, bot2 = np.zeros(z.shape, bool), np.full(z.shape, np.inf, np.float32)
    behind[:, 340], bot2[:, 340] = True, 1.0
    high = np.where(behind, 300.0, z).astype(np.float32)
    want = le.render(z, pf.TR, pf.OX, pf.OY, EYE_Z, phis, els, 700.0, 0.0)
    got = raised(z, behind, bot2, high, phis, els)
    seen = want[0] >= 0
    assert seen.any() and np.array_equal(got[1][seen], want[1][seen])


def test_only_the_named_cells_are_removed_and_gaps_stop_borrowing_from_them():
    cat = np.full((60, 60), C.C_NONE, np.uint8)
    filled = np.zeros((60, 60), np.float32)
    dem, water, mask = np.zeros_like(filled), np.zeros((60, 60), bool), np.zeros((60, 60), bool)
    kinds = {C.C_VEG_SUP: 5, C.C_VEG_UNSUP: 15, C.C_MIXED: 25, C.C_SOLID: 35, C.C_HARD: 45, C.C_LOW: 55}
    for k, r in kinds.items():
        cat[r, 5:55], filled[r, 5:55] = k, 30.0
        cat[r + 1, 10], filled[r + 1, 10] = C.C_GAP, 30.0                     # a gap that borrowed its height
    cat[5, 20], mask[5, 20] = C.C_VEG_SUP, True                               # the landmark is never changed
    empty = np.where(cat == C.C_GAP, dem, filled)
    for case, gone in (("trees_removed", {C.C_VEG_SUP, C.C_VEG_UNSUP}), ("trees_narrow", {C.C_VEG_SUP}),
                       ("trees_broad", {C.C_VEG_SUP, C.C_VEG_UNSUP, C.C_MIXED}), ("solid", set())):
        for gap in ("filled", "refilled", "empty"):
            z = W.column_surface(case, gap, filled, empty, dem, cat, mask, water, 40)
            assert z.dtype == np.float32 and z[5, 20] == 30.0
            for k, r in kinds.items():
                assert (z[r, 30:55] == (0.0 if k in gone else 30.0)).all()
                want = {"empty": 0.0, "filled": 30.0, "refilled": 0.0 if k in gone else 30.0}[gap]
                assert z[r + 1, 10] == want, (case, gap, k)


def test_a_crown_hangs_only_with_evidence_and_above_the_eye():
    cat = np.array([[C.C_VEG_SUP] * 4 + [C.C_VEG_UNSUP, C.C_MIXED, C.C_HARD, C.C_GAP]])
    base = np.array([[12.0, 5.25, np.nan, 12.0, 12.0, 12.0, 12.0, 12.0]])
    trunks = np.array([[False, False, False, True, False, False, False, False]])
    got = W.hanging_crowns(cat, base, trunks, np.zeros((1, 8), bool), 5.25)
    assert got.tolist() == [[True] + [False] * 7]


def test_the_runner_uses_the_crown_engine(tmp_path):
    """Through landmark_batch.run: crown scores lie between solid and removed, and the crowns are in the key."""
    P = fake_prepared("clear")
    solid = P.full.copy()
    solid[30:90, 80:84] = 60.0
    hang = np.zeros(solid.shape, bool)
    hang[30:90, 80:84] = True
    out = {}
    for name in ("solid", "crown", "removed"):
        P.full = np.where(hang, P.dem, solid).astype(np.float32) if name != "solid" else solid
        W._CROWNS.update(hang=hang & (name == "crown"), bottom=np.where(hang, 25.0, np.inf).astype(np.float32), top=solid)
        P.inputs = {"crowns": W.sha_array(W._CROWNS["hang"]), "surface": W.sha_array(P.full)}
        rec = B.run(P, tmp_path / name, engine=W.ENGINE, batch_size=20, log=lambda *a, **k: None)
        out[name] = B.merge(P, tmp_path / name)["vis_deg2"][:, WR.DOME], rec["run_key"]
    a, b, c = (np.nansum(out[k][0]) for k in ("solid", "crown", "removed"))
    assert a < b < c and len({k for _, k in out.values()}) == 3


def record(status, share, vis=2.0, rays=50):
    n = len(status)
    G = len(B.GROUPS)
    ref = np.full((n, G), vis)
    share = np.asarray(share, float)
    return {"idx": np.arange(n), "status": np.asarray(status, np.uint8), "ref_deg2": ref,
            "vis_deg2": ref * share[:, None], "vis_rays": np.where(share[:, None] > 0, rays, 0) * np.ones((n, G), int)}


def test_states_scores_and_transitions():
    d = record([0, 0, 0, 1, 0], [0.0, 0.5, 0.005, 0.0, 1.0])
    d["ref_deg2"][0] = d["vis_deg2"][0] = 0.0                                 # the building hides its own dome
    s = WR.states(d)
    assert [WR.STATES[k] for k in s] == ["not in view", "25 to <50", "hidden", "eye inside", "50 to <75"]
    assert WR.score(d)[1] == pytest.approx(100 * (0.6 * 0.5 + 0.4 * (1 - math.exp(-1.0 / 5))))
    t = WR.transitions(s, WR.states(record([0] * 5, [1.0, 0.0, 1.0, 0.0, 1.0])))
    assert t["25 to <50 -> hidden"] == 1 and t["eye inside -> hidden"] == 1 and t["hidden -> 50 to <75"] == 1
    assert sum(t.values()) == 5


def test_settled_counts_only_answers_every_variant_shares():
    before = np.array([WR.HIDDEN, WR.HIDDEN, WR.HIDDEN, WR.HIDDEN, WR.BAND1])
    a, b = np.array([3, 3, 3, 2, 3]), np.array([3, 5, 2, 2, 3])
    assert WR.settled(before, [a, b]) == {"hidden": 4, "seen in any": 3, "seen in all": 2, "seen in all, one band": 1}
