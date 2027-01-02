"""Synthetic checks of src/object_views.py: layers with odds, one draw per object, pulse tracing."""
import ctypes
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import object_views as O  # noqa: E402
import test_tree_views as V  # noqa: E402

T = V.T
pytestmark = pytest.mark.skipif(shutil.which("gcc") is None, reason="needs a C compiler")
ALL = np.uint32(0xFFFFFFFF)


def worlds(s, x0, x1, top, layers, y0=0, y1=200):
    """A slab of object cells; layers: 30 world masks."""
    vox = np.full((V.H, V.W), -1, np.int32)
    vox[int((200 - y1) * 2):int((200 - y0) * 2), int(x0 * 2):int(x1 * 2)] = 0
    s.update(vox=vox, occ=np.array([layers], np.uint32), dz=1.0, vtop=np.where(vox >= 0, V.G + top, 0).astype(np.float32), factor=np.ones(32))
    v = V.view(s)
    return v[0], v[4:]


def test_solid_object_matches_a_building_and_absent_object_matches_nothing():
    for top in (8, 14, 29):
        b = V.scene()
        V.block(b, 200, 203, V.G + top)
        want = V.view(b)
        ref, w = worlds(V.scene(), 200, 203, top, [ALL] * 30)
        assert w == pytest.approx(np.full(32, want[3]), abs=.02 * ref)
        _, w = worlds(V.scene(), 200, 203, top, [0] * 30)
        assert w == pytest.approx(np.full(32, ref))


def test_each_world_gets_its_own_answer():
    ref, w = worlds(V.scene(), 60, 63, 29, [np.uint32(0xFFFF)] * 30)
    assert w[:16].max() < .01 * ref and w[16:] == pytest.approx(np.full(16, ref))


def test_view_passes_under_a_deck():
    # 10 m from the eye, the line to the dome is under 3 m up; only the layers at 6-8 m are solid
    ref, w = worlds(V.scene(), 60, 63, 8, [0] * 6 + [ALL] * 2 + [0] * 22)
    assert w == pytest.approx(np.full(32, ref))


def test_standing_inside_an_object_blocks_only_where_it_exists():
    ref, w = worlds(V.scene(), 49, 51.5, 3, [np.uint32(1)] * 30)
    assert w[0] == 0 and w[1:] == pytest.approx(np.full(31, ref))


def test_tree_factor_is_per_world():
    s = V.scene()
    V.block(s, 200, 210, 400, kappa=.05)
    s.update(vox=np.full((V.H, V.W), -1, np.int32), occ=np.zeros((1, 30), np.uint32), dz=1.0, vtop=s["dem"], factor=np.linspace(.5, 2, 32))
    v = V.view(s)
    assert v[4:] / v[0] == pytest.approx(np.exp(-.5 * s["factor"]), abs=.01)


def test_one_draw_per_object_and_the_right_odds():
    oid = np.repeat(np.arange(400), 5)
    p = np.tile([[.25, .75]], (2000, 1))
    b = O.draws(oid, p, np.ones(2000))
    assert all(len(np.unique(b[oid == k], axis=0)) == 1 for k in range(0, 400, 40))
    n = np.array([[bin(v).count("1") / 32 for v in q] for q in b[::5]])
    assert n.mean(0) == pytest.approx([.25, .75], abs=.01) and np.abs(n - [.25, .75]).max() <= 1 / 32
    assert ((b[:, 0] & ~b[:, 1]) == 0).all()             # the likelier layer blocks whenever the other does


def test_slanted_pulse_is_counted_in_the_layers_it_crossed():
    dem, vox = np.zeros((40, 40), np.float32), np.full((40, 40), -1, np.int32)
    vox[20, 20:30] = np.arange(10)
    ps = np.zeros((10, 30), np.uint16)
    P = lambda v: v.ctypes.data_as(ctypes.c_void_p)
    i, d = ctypes.c_int64, ctypes.c_double
    # starts on the ground at x = 10.25 m and moves 0.5 m (one cell) east for each metre up
    a = [np.array([v]) for v in (10.25, 9.75, 0.0)] + [np.array([v], np.float32) for v in (.5, 0)]
    T.lib().march(i(1), *map(P, a), i(40), i(40), d(0), d(20), d(.5), P(dem), P(vox), i(30), d(1), P(ps))
    got = {(int(c), int(l)) for c, l in zip(*np.nonzero(ps))}
    assert {(0, 0), (1, 0), (1, 1), (2, 1), (2, 2)} <= got and all(0 <= c - l <= 1 for c, l in got) and ps.max() == 1


def test_a_pulse_that_stops_in_a_layer_does_not_pass_it():
    dem, vox = np.zeros((40, 40), np.float32), np.zeros((40, 40), np.int32)
    ps = np.zeros((1, 30), np.uint16)
    P = lambda v: v.ctypes.data_as(ctypes.c_void_p)
    i, d = ctypes.c_int64, ctypes.c_double
    a = [np.array([v]) for v in (10.25, 9.75, 1.4)] + [np.zeros(1, np.float32)] * 2
    T.lib().march(i(1), *map(P, a), i(40), i(40), d(0), d(20), d(.5), P(dem), P(vox), i(30), d(1), P(ps))
    assert ps[0].tolist() == [0, 0] + [1] * 28


def test_a_slanted_pulse_cannot_slip_past_a_layer_between_steps():
    dem, vox = np.zeros((40, 40), np.float32), np.full((40, 40), -1, np.int32)
    vox[20, 21] = 0                                       # crossed only from 0.11 to 0.19 m up, at x = 10.5 to 11.0
    ps = np.zeros((1, 30), np.uint16)
    P = lambda v: v.ctypes.data_as(ctypes.c_void_p)
    i, d = ctypes.c_int64, ctypes.c_double
    a = [np.array([v]) for v in (10.5 - .11 * 6.25, 9.75, 0.0)] + [np.array([v], np.float32) for v in (6.25, 0)]
    T.lib().march(i(1), *map(P, a), i(40), i(40), d(0), d(20), d(.5), P(dem), P(vox), i(30), d(1), P(ps))
    assert ps[0].tolist() == [1] + [0] * 29


def survey(monkeypatch, pulses, blind=()):
    """Run trace() on made-up straight-down pulses [(x, y, [return heights])] over one raised column."""
    import contextlib, types
    rows = [(x, y, z, n, k + 1, len(zs)) for n, (x, y, zs) in enumerate(pulses) for k, z in enumerate(zs)]
    x, y, z, n, rn, nr = (np.array(v) for v in zip(*rows))
    o = np.zeros(len(x), int)
    p = types.SimpleNamespace(x=x, y=y, z=z, gps_time=n, scan_angle=o, return_number=rn, number_of_returns=nr, point_source_id=o,
                              scanner_channel=o, classification=o, withheld=o)
    slant = np.zeros((len(x), 2), np.float32)
    slant[np.isin(n, blind)] = np.nan
    fake = types.SimpleNamespace(open=lambda f: contextlib.nullcontext(types.SimpleNamespace(read=lambda: p)))
    monkeypatch.setitem(sys.modules, "laspy", fake)
    monkeypatch.setattr(O, "slants", lambda *a: (slant, []))
    vox = np.full((40, 40), -1, np.int32)
    vox[20, 20] = 0
    O._G.clear()
    O._G.update(dem=np.zeros((40, 40), np.float32), vox=vox, n=1, origin=(0.0, 20.0))
    (nz, hit, ps), _ = O.trace("made up")[0]
    return {int(l): (int(h), int(q)) for l, h, q in zip(nz, hit, ps)}


def test_a_pulse_counts_once_per_layer_however_many_returns(monkeypatch):
    got = survey(monkeypatch, [(10.25, 9.75, [2.8, 2.5, 2.2]), (10.25, 9.75, [0.0])])
    assert got[2] == (1, 1) and got[1] == (0, 1) and got[3] == (0, 2)
    got = survey(monkeypatch, [(10.25, 9.75, [2.8, 2.5, 0.0])])           # went on to the ground
    assert got[2] == (1, 0) and got[1] == (0, 1)


def test_a_pulse_with_no_known_slant_counts_as_neither(monkeypatch):
    got = survey(monkeypatch, [(10.25, 9.75, [2.5]), (10.25, 9.75, [0.0])], blind=[0])
    assert got[2] == (0, 1)


def test_odds_follow_the_evidence_and_fall_back_on_the_type_only_when_unseen():
    k = O.NAMES.index
    typ, g, q = np.array([k("deck"), k("large"), k("thin")]), np.zeros((3, 1), np.uint8), np.full(24, .2)
    Z, T20 = np.zeros((3, 1)), np.full((3, 1), 20.0)
    assert O.odds(Z, Z, typ, g, q, 1)[:, 0] == pytest.approx([.10, .95, .30])
    assert O.odds(Z, T20, typ, g, q, 1).max() < .02 and O.odds(T20, Z, typ, g, q, 1).min() > .95


def test_learning_recovers_a_known_hit_share():
    rng = np.random.default_rng(4)
    p = rng.beta(.5, 1.5, (4000, 1))                     # layers differ; a quarter of pulses hit on average
    hit = rng.binomial(3, p[None], (2, 4000, 1)).astype(float)
    q, w = O.learn(hit, 3 - hit, np.zeros((4000, 1), np.uint8), np.ones((4000, 1), bool))
    assert q[0] == pytest.approx(.25, abs=.02) and w == 2        # Beta(.5, 1.5): mean .25, weight 2


def test_jumping_over_blocks_gives_identical_answers():
    rng = np.random.default_rng(11)
    for trial in range(6):
        s = V.scene()
        s["dem"] += (6 * np.sin(np.arange(V.W) / 37 + trial) * (s["mask"] == 0)).astype(np.float32)
        s["hard"], s["solid"] = np.maximum(s["hard"], s["dem"]), np.maximum(s["solid"], s["dem"])
        s["base"] = s["dem"].copy()
        for _ in range(25):
            x, y = rng.uniform(60, 400), rng.uniform(0, 180)
            tree = rng.random() < .6
            V.block(s, x, x + 6, V.G + rng.uniform(3, 30), y, y + 12, *((rng.uniform(.01, .5), V.G + 2) if tree else ()))
        vox = np.full((V.H, V.W), -1, np.int32)
        at = np.unique(rng.integers(0, V.H * V.W, 3000))
        at = at[s["mask"].reshape(-1)[at] == 0]
        vox.reshape(-1)[at] = np.arange(len(at))
        vtop = np.where(vox >= 0, s["dem"] + rng.uniform(1, 25, vox.shape), 0).astype(np.float32)
        s.update(vox=vox, occ=rng.integers(0, 2 ** 32, (len(at), 30), dtype=np.uint32), dz=1.0, vtop=vtop, factor=np.linspace(.5, 2, 32))
        ij = np.column_stack([rng.integers(0, V.H, 300), rng.integers(0, V.W, 300)])
        ij = ij[s["mask"][ij[:, 0], ij[:, 1]] == 0]
        T._S.clear()
        T._S.update(s)
        plain = T._chunk(ij)
        for levels in ((3,), (5, 2), (7, 5, 3)):
            T.add_blocks(T._S, levels)
            np.testing.assert_array_equal(T._chunk(ij), plain)
        assert (plain[:, 4:] > 0).any()
