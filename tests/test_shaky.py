"""Checks of src/shaky.py and the picking rules in src/photo_spots.py on made-up numbers."""
import math
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import photo_spots as S  # noqa: E402
import shaky as K  # noqa: E402
import test_object_views as V  # noqa: E402


def runs(**kw):
    """One spot; each run's chance of (1%, 5%, 20%) of the dome."""
    base = {n: (1, 1, 1) for n in K.RUNS}
    base.update({k.replace("_", " "): v for k, v in kw.items()})
    return {n: np.array([[*v, 0]], float) for n, v in base.items()}


def test_classes():
    kind = lambda **kw: K.classify(runs(**kw))[0][0]
    assert kind() == K.YES
    assert kind(**{n.replace(" ", "_"): (0, 0, 0) for n in K.RUNS}) == K.NO
    assert kind(harshest=(1, 1, 0)) == K.LEAN_YES                      # only the strictest meaning of enough fails
    assert kind(harshest=(0, 0, 0), usual=(1, 0, 0)) == K.LEAN_NO


def test_flips_name_the_assumption():
    f = K.classify(runs(thick_trees=(0, 0, 0), harshest=(0, 0, 0)))[1]
    assert f["trees"][0] and not f["objects"][0] and not f["enough"][0]


@pytest.mark.skipif(shutil.which("gcc") is None, reason="needs a C compiler")
def test_harsher_assumptions_never_open_a_view():
    s = V.V.scene()
    V.V.block(s, 100, 130, V.V.G + 25, kappa=.05)
    V.worlds(s, 200, 202, 12, [0x0000FFFF] * 30)                       # an object there in half the worlds
    occ, f, c = s["occ"], s["factor"], {}
    for n in K.RUNS:
        K.scenario(s, n, f, occ)
        V.T._S.clear(); V.T._S.update(s)
        c[n] = K.chances(V.T._chunk(np.array([[200, x] for x in range(20, 700, 40)])))
    for v in c.values():
        assert (c["harshest"] <= v + 1e-9).all() and (v <= c["kindest"] + 1e-9).all()
    assert (c["harshest"] < c["kindest"]).any()


def test_pairs_are_close_but_apart_from_everything_else():
    xy = np.array([[0, 0], [40, 0], [500, 0], [505, 0], [1000, 0], [1050, 0], [1100, 0], [1160, 0]], float)
    yes = np.array([1, 0, 1, 0, 1, 0, 1, 0], bool)
    got = S.pick_pairs(xy, yes, ~yes, np.array([.5, .5, .9, .9, .8, .8, .7, .7]), [], 5, xy[:, 0] * 0)
    assert got == [(4, 5), (0, 1)]                                      # 2-3 too close together; 6-7 crowds 4-5


def test_loop_visits_everything_once_without_crossing():
    xy = np.array([[0, 10], [10, 0], [10, 10], [5, 12]], float)
    o, n = S.loop(xy, (0, 0))
    assert sorted(o) == [0, 1, 2, 3] and n == pytest.approx(10 + 10 + math.hypot(5, 2) * 2 + 10)
