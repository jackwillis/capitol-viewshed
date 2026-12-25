"""The compiled-scan engine (#13) against the reference renderer, bit for bit, on synthetic scenes."""

import json
import math
import os

import numpy as np
import pytest

import landmark_batch as B
import landmark_extent as le
import parts_fixture as pf
from affine import Affine
from test_landmark_batch import fake_prepared, random_scene

_unpatched = (B.engine_view, B.run_key, B.run)
import landmark_scan as C  # noqa: E402

# The compiled CI job sets REQUIRE_COMPILED_SCAN=1: there a missing compiler must fail, not skip.
if os.environ.get("REQUIRE_COMPILED_SCAN") == "1" and C.compiler()[0] is None:
    raise RuntimeError("REQUIRE_COMPILED_SCAN=1, but there is no C compiler")
pytestmark = pytest.mark.skipif(C.compiler()[0] is None, reason="no C compiler (Containerfile.scan)")
STEP = 1e-3                                         # any solid-angle step: only equality matters


def assert_same(z, ref, ground, mask, tr, axis, bands, ox, oy, eye_z, phis, els, smax, cc):
    """Labels, ray counts and solid angles of arbitrary rays equal render + label_hits + extent_metrics."""
    S = C.Scene(z, ref, ground, mask, tr, axis, bands)
    row, col = int((tr.f - oy) // tr.a), int((ox - tr.c) // tr.a)
    (rd, vd, rn, vn, viol, _), lab = S.scan(row, col, ox, oy, eye_z, phis, els, STEP, STEP, smax, cc, labels=True)
    want = [le.label_hits(*le.render(top, tr, ox, oy, eye_z, phis, els, smax, cc), tr, mask, axis, bands)
            for top in (ref, z)]
    assert np.array_equal(lab[0], want[0]) and np.array_equal(lab[1], want[1])
    m = le.extent_metrics(*want, els, STEP, STEP)
    for g, name in enumerate(B.GROUPS):
        e = m["parts"][name]
        assert (rd[g], vd[g], rn[g], vn[g]) == (e["ref_deg2"], e["visible_deg2"], e["ref_rays"], e["visible_rays"])
    assert viol == m["subset_violations"]
    return want


def city(seed, n=420, cell=1.5):
    """Terrain, scattered blocks and thin walls, and a stepped tower; large enough for both pyramid levels."""
    rng = np.random.default_rng(seed)
    r, c = np.mgrid[:n, :n]
    ground = (6 * np.sin(r / 60 + seed) + 5 * np.cos(c / 45) + rng.uniform(0, 0.3, (n, n))).astype(np.float32)
    z = ground.copy()
    for _ in range(int(rng.integers(5, 60))):
        r0, c0 = rng.integers(0, n - 30, 2)
        h, w = rng.integers(1, 30, 2)
        z[r0:r0 + h, c0:c0 + w] += np.float32(rng.uniform(0, 45))
    mask = np.zeros((n, n), bool)
    mask[190:231, 300:341] = True
    d = np.hypot(r - 210, c - 320)
    tower = ground + np.select([d < 3, d < 8, d < 15, mask], [150, 110, 70, 35], 0)
    z = np.where(mask, tower, z).astype(np.float32)
    tr = Affine(cell, 0, 814500.0, 0, -cell, 486000.0)
    axis = (tr.c + cell * 320.5, tr.f - cell * 210.5)
    bands = ((10, 130.0, 400.0, 5.0), (12, 95.0, 130.0, 14.0), (14, 60.0, 95.0, 24.0))
    return z, le.reference_surface(z, ground, mask), ground, mask, tr, axis, bands


@pytest.mark.parametrize("seed", range(8))
@pytest.mark.parametrize("cc", [0.0, 0.85714, 5000.0])
def test_random_rays_all_round(seed, cc):
    """Any direction, including along grid lines and diagonals, to and past the grid's edge."""
    z, ref, ground, mask, tr, axis, bands = city(seed)
    rng = np.random.default_rng(100 + seed)
    phis = np.r_[np.arange(8) * math.pi / 4, rng.uniform(-math.pi, math.pi, 40), 1e-13, math.pi / 2 + 1e-12,
                 rng.uniform(-1e-7, 1e-7, 6)]
    els = np.sort(rng.uniform(-0.6, 0.9, 60))
    n = z.shape[0]
    for r, c in ((210, 40), (0, 0), (n - 1, n - 1), tuple(rng.integers(5, n - 5, 2))):
        for fr, fc in ((0.5, 0.5), (0.0, 0.0), tuple(rng.uniform(0, 1, 2))):       # centre, corner, anywhere
            ox, oy = tr.c + tr.a * (c + fc), tr.f - tr.a * (r + fr)
            r_, c_ = int((tr.f - oy) // tr.a), int((ox - tr.c) // tr.a)
            assert_same(z, ref, ground, mask, tr, axis, bands, ox, oy, float(ground[r_, c_]) + 5.25, phis, els,
                        float(rng.choice([3.0, 200.0, 700.0])), cc)


@pytest.mark.parametrize("seed", range(6))
def test_views_equal_the_reference_view(seed):
    """Whole views (grid, labels, metrics) from far, near, beside and between obstacles."""
    z, ref, ground, mask, tr, axis, bands = city(seed)
    rng = np.random.default_rng(seed)
    spots = [(210, 30), (205, 296), (188, 320), (232, 341), (10, 400), *map(tuple, rng.integers(0, 420, (12, 2)))]
    for r, c in spots:
        if mask[r, c]:
            continue
        args = (z, ref, ground, mask, tr, tr.c + tr.a * (c + 0.5), tr.f - tr.a * (r + 0.5), 5.25, 0.85714, axis,
                bands, 3.0)
        a, (pa, ea, ra, fa) = le.view(*args)
        b, (pb, eb, rb, fb) = C.view_scan(*args, labels=True)
        for x, y in ((pa, pb), (ea, eb), (ra, rb), (fa, fb)):
            assert np.array_equal(x, y)
        for k in ("rays", "step_deg", "eye_z", "subset_violations"):
            assert a[k] == b[k]
        for name in B.GROUPS:
            assert all(a["parts"][name][k] == b["parts"][name][k] for k in b["parts"][name])


def test_narrow_openings():
    """A wall with slits one cell wide: some rays pass, most stop, exactly as in the reference."""
    z, ref, ground, mask, tr, axis, bands = city(3)
    z = ref.copy()
    z[:, 150] += 60
    z[204:216:4, 150] = ref[204:216:4, 150]
    ox, oy = tr.c + tr.a * 100.5, tr.f - tr.a * 210.5
    phis = np.linspace(-0.12, 0.12, 301)
    lr, lf = assert_same(z, ref, ground, mask, tr, axis, bands, ox, oy, float(ground[210, 100]) + 5.25, phis,
                         np.linspace(-0.05, 0.6, 200), 500.0, 0.85714)
    through = (lf >= le.STATUE).any(axis=1)
    assert through.any() and (~through & (lr >= le.STATUE).any(axis=1)).any()


def elevation_with_tan(x):
    """An elevation whose computed tangent is exactly x."""
    e = math.atan(x)
    near = [e]
    for d in (-math.inf, math.inf):
        q = e
        for _ in range(6):
            q = math.nextafter(q, d)
            near.append(q)
    return next(q for q in near if np.tan(np.array([q]))[0] == x)


@pytest.mark.parametrize("top, slope", [(8.0, 0.5), (0.0, -0.4)])
def test_exact_ties_do_not_block(top, slope):
    """A line that exactly touches a column passes; it must be strictly below the top to stop."""
    n = 40
    ground = np.full((n, n), -200, np.float32)
    ref, mask = ground.copy(), np.zeros((n, n), bool)
    mask[20, 30], ref[20, 30] = True, 300.0
    z = ref.copy()
    z[20, 18] = top                                    # 8 to 10 ft away, eye at 4 ft: the near end gives
    tr = Affine(1.0, 0, 0.0, 0, -1.0, float(n))        # (8 - 4)/8 = 1/2, the far end (0 - 4)/10 = -0.4
    z[20, 19] = top if slope < 0 else ground[20, 19]
    ox, oy, eye = 10.0, n - 20.5, 4.0
    e = elevation_with_tan(slope)
    els = np.array([e - 1e-12, e, e + 1e-12])
    assert np.tan(els)[1] == slope
    for k in (0, 1):                                   # the tied line second, then as the first unresolved one
        _, lf = assert_same(z, ref, ground, mask, tr, (30.5, oy), (), ox, oy, eye, np.array([0.0]), els[k:], 35.0,
                            0.0)
        assert list(lf[0]) == [le.OTHER, le.BODY, le.BODY][k:]


def test_wall_heights_are_exact_to_the_last_bit():
    """A band that starts exactly at a ray's hit height: one rounding step lower would change the label."""
    z, ref, ground, mask, tr, axis, _ = city(5)
    ox, oy, cc = tr.c + tr.a * 60.3, tr.f - tr.a * 150.7, 5000.0
    eye_z = float(ground[150, 60]) + 5.25
    a = math.atan2(axis[1] - oy, axis[0] - ox)
    phis, els = np.linspace(a - 0.05, a + 0.05, 9), np.linspace(0.0, 0.4, 60)
    R, Cc, Z = le.render(ref, tr, ox, oy, eye_z, phis, els, 600.0, cc)
    hit = (R >= 0) & mask[R, Cc] & (Z != ref[R, Cc])                      # on a wall, not on a top
    assert hit.sum() > 100
    for zr in Z[hit][:150]:
        assert_same(z, ref, ground, mask, tr, axis, ((10, float(zr), 1e9, 1e9),), ox, oy, eye_z, phis, els, 600.0, cc)


@pytest.mark.parametrize("hole", [np.nan, np.inf])
def test_a_hole_on_a_ray_is_refused_and_elsewhere_ignored(hole):
    z, ref, ground, mask, tr, axis, bands = city(1)
    ox, oy, eye_z = tr.c + tr.a * 100.5, tr.f - tr.a * 210.5, float(ground[210, 100]) + 5.25
    els = np.linspace(-0.5, 0.5, 30)
    rays = (ox, oy, eye_z, np.array([0.0, 0.02]), els)
    z[210, 100] = hole                                                       # the observer's own cell
    z[100, 100] = hole                                                       # off every ray
    assert_same(z, ref, ground, mask, tr, axis, bands, *rays, 450.0, 0.85714)
    z[210, 104] = np.float32(500)                                            # every elevation hits here
    z[210, 380] = hole                                                       # a hole behind it still counts
    for f in (lambda: le.render(z, tr, *rays[:3], *rays[3:], 450.0, 0.0),
              lambda: C.Scene(z, ref, ground, mask, tr, axis, bands).scan(210, 100, *rays, STEP, STEP, 450.0, 0.0)):
        with pytest.raises(ValueError, match="without holes"):
            f()


@pytest.mark.parametrize("kind", ["clear", "foreground", "self"])
def test_fixture_scenes_and_self_occlusion(kind):
    z, mask = pf.scene(kind)
    z = z.astype(np.float32)
    ground = np.zeros_like(z)
    args = (z, le.reference_surface(z, ground, mask), ground, mask, pf.TR, pf.OX, pf.OY, pf.EYE, 0.0, pf.AXIS,
            pf.BANDS, 0.5)
    a, (_, _, lra, lfa) = le.view(*args)
    b, (_, _, lrb, lfb) = C.view_scan(*args, labels=True)
    assert np.array_equal(lra, lrb) and np.array_equal(lfa, lfb)
    if kind == "self":
        assert b["parts"][le.NAMES[le.DRUM]]["fraction"] is None


def test_random_fixture_scenes():
    for seed in (1, 2, 3):
        z, ground, mask = random_scene(seed)
        ref = le.reference_surface(z, ground, mask)
        eye_z = float(ground[pf.ROW0, 10]) + pf.EYE
        phis, els, _, _, smax = le.view_grid(mask, ref, ground, pf.TR, pf.OX, pf.OY, eye_z, 0.5, pf.AXIS)
        for cc in (0.0, 0.85714):
            assert_same(z, ref, ground, mask, pf.TR, pf.AXIS, pf.BANDS, pf.OX, pf.OY, eye_z, phis, els, smax, cc)


def prepared(kind="foreground"):
    P = fake_prepared(kind)
    for k in ("full", "ref", "dem"):
        setattr(P, k, getattr(P, k).astype(np.float32))
    return P


def quiet(*a, **k):
    pass


def test_batches_equal_the_reference_engine_and_resume(tmp_path):
    P = prepared()
    B.run(P, tmp_path / "ref", engine="reference", batch_size=7, log=quiet)
    B.run(P, tmp_path / "scan", engine=C.ENGINE, batch_size=7, workers=3, log=quiet)
    B.run(P, tmp_path / "part", engine=C.ENGINE, batch_size=7, stop_after=3, log=quiet)
    assert B.merge(P, tmp_path / "part") is None
    rest = B.run(P, tmp_path / "part", engine=C.ENGINE, batch_size=7, workers=2, log=quiet)
    assert rest["batches_reused"] == 3
    assert B.compare_runs(P, tmp_path / "ref", tmp_path / "scan")["all_identical"]
    assert B.compare_runs(P, tmp_path / "scan", tmp_path / "part")["all_identical"]
    assert set(B.merge(P, tmp_path / "scan")["status"]) == {B.EVALUATED, B.EYE_INSIDE}


def test_the_default_engine_is_unchanged(tmp_path):
    assert B.run(prepared(), tmp_path / "r", log=quiet)["engine"] == "reference"


def test_run_keys(tmp_path):
    """Existing engines keep their keys, so saved runs stay resumable; the new key covers the C core."""
    P = prepared()
    for e in ("reference", "shared-chords"):
        assert C.run_key(P, e, 16) == _unpatched[1](P, e, 16)
    key, spec = C.run_key(P, C.ENGINE, 16)
    assert set(C.CODE) < set(spec["code_sha256"]) and spec["build"]["compiler"]
    assert key != _unpatched[1](P, C.ENGINE, 16)[0]
    B.run(P, tmp_path / "r", engine="shared-chords", batch_size=50, log=quiet)
    assert json.loads((tmp_path / "r/run.json").read_text())["run_key"] == _unpatched[1](P, "shared-chords", 50)[0]
    with pytest.raises(SystemExit):
        B.run(P, tmp_path / "r", engine=C.ENGINE, batch_size=50, log=quiet)
