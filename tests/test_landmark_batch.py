"""Batch runner, shared-chord renderer and rank review (#13) on synthetic data only."""

import json
import math
from types import SimpleNamespace

import numpy as np
import pytest

import landmark_batch as B
import landmark_extent as le
import landmark_fast as F
import landmark_rank as R
import parts_fixture as pf


def random_scene(seed):
    rng = np.random.default_rng(seed)
    z = np.repeat(np.repeat(rng.uniform(0, 30, (pf.H // 4, pf.W // 4)), 4, 0), 4, 1).astype(np.float32)
    tower, mask = pf.scene("self")
    z = np.where(mask, tower, z).astype(np.float32)
    ground = (rng.uniform(0, 2, z.shape)).astype(np.float32)
    z = np.maximum(z, ground)
    z[pf.ROW0, 10] = ground[pf.ROW0, 10]
    return z, ground, mask


@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.parametrize("cc", [0.0, 0.85714])
def test_render_pair_is_bit_identical_to_two_renders(seed, cc):
    z, ground, mask = random_scene(seed)
    ref = le.reference_surface(z, ground, mask)
    eye_z = float(ground[pf.ROW0, 10]) + pf.EYE
    phis, els, _, _, smax = le.view_grid(mask, ref, ground, pf.TR, pf.OX, pf.OY, eye_z, 0.5, pf.AXIS)
    pair = F.render_pair((ref, z), pf.TR, pf.OX, pf.OY, eye_z, phis, els, smax, cc)
    for top, got in zip((ref, z), pair):
        want = le.render(top, pf.TR, pf.OX, pf.OY, eye_z, phis, els, smax, cc)
        for a, b in zip(got, want):
            assert np.array_equal(a, b, equal_nan=True)


@pytest.mark.parametrize("kind", ["clear", "foreground", "self"])
def test_shared_view_metrics_equal_reference_view(kind):
    z, mask = pf.scene(kind)
    ground = np.zeros_like(z)
    ref = le.reference_surface(z, ground, mask)
    args = (z, ref, ground, mask, pf.TR, pf.OX, pf.OY, pf.EYE, 0.0, pf.AXIS, pf.BANDS, 0.5)
    a, (_, _, lra, lfa) = le.view(*args)
    b, (_, _, lrb, lfb) = F.view_shared(*args)
    assert np.array_equal(lra, lrb) and np.array_equal(lfa, lfb)
    a.pop("seconds"), b.pop("seconds")
    assert a == b
    assert b["subset_violations"] == 0
    if kind == "self":     # the wing hides the drum in the reference: "not in view", not "blocked"
        assert b["parts"][le.NAMES[le.DRUM]]["fraction"] is None


def fake_prepared(engine_scene="foreground"):
    """A Prepared-like object on the stepped tower: a grid of observers in front of it."""
    z, mask = pf.scene(engine_scene)
    ground = np.zeros_like(z)
    z = z.copy()
    z[50:54, 20:24] = 30.0                                  # a block: observers inside it are "eye inside"
    rows, cols = np.arange(40, 80, 4), np.arange(8, 60, 4)
    P = SimpleNamespace(full=z, ref=le.reference_surface(z, ground, mask), dem=ground,
                        layer=np.ones(z.shape, np.uint8), mask=mask, tr=pf.TR, eye=pf.EYE, cc=0.0,
                        axis_xy=pf.AXIS, bands=pf.BANDS, res_ft=2.0, rows=rows, cols=cols,
                        grid_shape=(len(rows), len(cols)), water=None, scenario="gaps filled", sample_every=1,
                        inputs={"synthetic": True}, model={"synthetic": True},
                        window={"key": "fixture", "grid_shape": [len(rows), len(cols)]})
    P.cells = np.arange(len(rows) * len(cols))
    P.observer = lambda k: B.Prepared.observer(P, k)
    return P


def test_resumed_run_equals_uninterrupted_run(tmp_path):
    P = fake_prepared()
    full = B.run(P, tmp_path / "full", batch_size=7, log=lambda *a, **k: None)
    assert full["batches_computed"] == full["batches_total"] == math.ceil(P.cells.size / 7)
    part = B.run(P, tmp_path / "resumed", batch_size=7, stop_after=3, log=lambda *a, **k: None)
    assert part["batches_computed"] == 3 and B.merge(P, tmp_path / "resumed") is None
    rest = B.run(P, tmp_path / "resumed", batch_size=7, log=lambda *a, **k: None)
    assert rest["batches_reused"] == 3 and rest["batches_computed"] == full["batches_total"] - 3
    again = B.run(P, tmp_path / "resumed", batch_size=7, log=lambda *a, **k: None)
    assert again["batches_computed"] == 0
    cmp = B.compare_runs(P, tmp_path / "full", tmp_path / "resumed")
    assert cmp["all_identical"]
    d = B.merge(P, tmp_path / "full")
    assert set(d["status"]) == {B.EVALUATED, B.EYE_INSIDE}
    assert not np.isfinite(d["ref_deg2"][d["status"] == B.EYE_INSIDE]).any()


def test_engines_agree_and_parallel_equals_serial(tmp_path):
    P = fake_prepared("self")
    B.run(P, tmp_path / "ref", batch_size=5, log=lambda *a, **k: None)
    B.run(P, tmp_path / "fast", engine="shared-chords", batch_size=5, workers=3, log=lambda *a, **k: None)
    assert B.compare_runs(P, tmp_path / "ref", tmp_path / "fast")["all_identical"]


def test_run_directory_refuses_another_key_and_bad_batches(tmp_path):
    P = fake_prepared()
    B.run(P, tmp_path / "r", batch_size=50, log=lambda *a, **k: None)
    with pytest.raises(SystemExit):
        B.run(P, tmp_path / "r", batch_size=40, log=lambda *a, **k: None)      # another key
    key = json.loads((tmp_path / "r/run.json").read_text())["run_key"]
    p = B.batch_path(tmp_path / "r", 0)
    assert B.load_batch(p, key, P.cells[:50]) is not None
    assert B.load_batch(p, "other", P.cells[:50]) is None
    assert B.load_batch(p, key, P.cells[1:51]) is None
    p.write_bytes(p.read_bytes()[:100])                                          # a torn write
    assert B.load_batch(p, key, P.cells[:50]) is None
    rerun = B.run(P, tmp_path / "r", batch_size=50, log=lambda *a, **k: None)
    assert rerun["batches_computed"] == 1 and not list((tmp_path / "r/batches").glob("*.tmp*"))


def vp(name, frac=None, deg2=None, ref=1.0, inside=False):
    ext = {} if inside else {s: {"parts": {R.DOME_GROUP: {"fraction": frac, "visible_deg2": deg2,
                                                          "ref_deg2": 0.0 if frac is None else ref}}}
                             for s in ("gaps filled", R.VEG)}
    return {"name": name, "eye_inside": {s: inside for s in ("gaps filled", R.VEG)},
            "tip_baseline": {}, "extent": ext}


def test_score_formula_and_same_cohort_ranks():
    assert R.score(0.5, 5.0, 0.6) == pytest.approx(100 * (0.3 + 0.4 * (1 - math.exp(-1))))
    vps = [vp("big partial", 0.25, 50.0), vp("small whole", 1.0, 1.0), vp("hidden", 0.0, 0.0),
           vp("not in view", None, 0.0), vp("inside", inside=True)]
    rev = R.review(vps, ["gaps filled", R.VEG])
    assert rev["cohort"] == ["big partial", "small whole", "hidden"]
    assert rev["excluded"]["inside"]["gaps filled"] == "eye inside the surface"
    assert rev["excluded"]["not in view"]["gaps filled"].startswith("no reference silhouette")
    rows = {r["name"]: r["scenarios"]["gaps filled"] for r in rev["rows"]}
    assert rows["big partial"]["rank"]["0.25"] == 1 and rows["small whole"]["rank"]["0.85"] == 1
    assert rows["hidden"]["rank"]["0.60"] == 3
    assert R.competition_rank({"a": 1.0, "b": 1.0, "c": 0.5}) == {"a": 1, "b": 1, "c": 3}


def test_window_score_ties_are_handled():
    import landmark_window_scores as WS
    v = np.array([100.0, 100.0, 100.0, 50.0, 0.0, 0.0])
    assert WS.top_set(v, 0.01) == {0, 1, 2}                 # every tie at the cut is in the top set
    assert list(WS.avg_rank(v)) == [4.0, 4.0, 4.0, 2.0, 0.5, 0.5]
    assert WS.spearman(v, v[::-1]) < 0 and WS.spearman(v, v) == pytest.approx(1.0)
    assert WS.jaccard({1, 2}, {2, 3}) == pytest.approx(1 / 3)
