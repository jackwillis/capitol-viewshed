import math, sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
F = pytest.importorskip("farthest")
pytest.importorskip("pyproj")
TIP = F.W.LEVELS[-1]


class Flat:
    """A made-up laser surface: flat ground at 260 m, and one wall across the line at a chosen distance."""
    def __init__(self, at=None, high=0.0, az=90.0):
        self.at, self.high, self.asked = at, high, []
        self.home = F.merc(*F.ray(np.array([az]), np.array([at or 1.0])))

    def along(self, x, y, low=False):
        self.asked.append(len(x))
        top = np.full(len(x), 260.0, np.float32)
        if self.at and not low:
            k = math.cos(math.radians(F.AXIS[1]))
            top[np.hypot(x - self.home[0][0], y - self.home[1][0]) * k < 15] += self.high
        return top


Z = np.full(len(F.R), 260.0, np.float32)


def test_flat_open_ground_is_clear():
    assert F.check(Flat(), Z, 90.0, 12000.0, TIP)[0]


def test_a_wall_blocks_only_when_it_reaches_the_line():
    d, at = 12000.0, 11500.0
    eye = 260 + F.T.EYE
    line = TIP + (eye - F.T.CURV * d ** 2 - TIP) / d * at + F.T.CURV * at ** 2 - 260
    assert F.check(Flat(at, line - .5), Z, 90.0, d, TIP)[0]
    ok, where, _ = F.check(Flat(at, line + .5), Z, 90.0, d, TIP)
    assert not ok and abs(where - at) < 20


def test_the_curve_of_the_earth_hides_the_tip_on_flat_ground():
    limit = math.sqrt((TIP - 260) / F.T.CURV) + math.sqrt(F.T.EYE / F.T.CURV)
    s = F.seen(Z[None])[0]
    assert abs(F.R[np.nonzero(s)[0][-1]] - limit) < 50
    assert F.check(Flat(), Z, 90.0, limit - 200, TIP)[0]
    assert not F.check(Flat(), Z, 90.0, limit + 200, TIP)[0]


def test_it_gives_up_at_the_first_thing_in_the_way():
    wall = Flat(11900.0, 30)
    assert not F.check(wall, Z, 90.0, 12000.0, TIP)[0]
    open_ = Flat()
    F.check(open_, Z, 90.0, 12000.0, TIP)
    assert len(wall.asked) < len(open_.asked) / 5


def test_an_eye_under_a_tree_does_not_count():
    assert F.eye_height(Flat(12000.0, 10), *(float(v[0]) for v in F.merc(*F.ray(np.array([90.0]), np.array([12000.0]))))) is None


@pytest.mark.parametrize("high", (0, 14, 18, 22, 30))             # all under TALL, the height the search promises to notice
def test_the_slow_walk_agrees_with_the_search(high, monkeypatch):
    monkeypatch.setattr(F, "heights", lambda g, lon, lat: np.full(np.size(lon), 260.0, np.float32))
    d, wall = 12000.0, Flat(9000.0, high)
    lon, lat = (float(v[0]) for v in F.ray(np.array([90.0]), np.array([d])))
    got = F.walk(wall, None, lon, lat)["share"]
    want = np.mean([F.check(wall, Z, 90.0, d, t)[0] for t in F.W.LEVELS])
    assert abs(got - want) <= .051


def test_leaving_out_the_high_stretches_changes_nothing_far_away(monkeypatch):
    """28 miles out the curve lowers the middle of the line by 35 m: a 40 m power line there must still be noticed."""
    monkeypatch.setattr(F, "heights", lambda g, lon, lat: np.full(np.size(lon), 260.0, np.float32))
    d, wall = 45000.0, Flat(22000.0, 40)
    monkeypatch.setattr(F, "eye_height", lambda *a: 343.0)
    lon, lat = (float(v[0]) for v in F.ray(np.array([90.0]), np.array([d])))
    a, b = F.walk(wall, None, lon, lat), F.walk(wall, None, lon, lat, tall=F.TALL)
    assert a == b and 0 < a["share"] < 1 and abs(a["cut_at"] - 23000) < 20
