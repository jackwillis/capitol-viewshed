"""Synthetic scenes with known answers for src/tree_views.c (see-through trees)."""
import math
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import tree_views as T  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("gcc") is None, reason="needs a C compiler")
H, W = 400, 1000            # 200 x 500 m
AX, AY = 450.0, 100.0
G = 300.0                   # flat ground


def scene():
    y, x = np.mgrid[0:H, 0:W]
    d = np.hypot((x + .5) * .5 - AX, 200 - (y + .5) * .5 - AY)
    dem = np.full((H, W), G, np.float32)
    mask = d < 18
    solid = np.where(mask, 328, dem).astype(np.float32)      # a plain cylinder, top inside the drum band (r <= 68 ft)
    return dict(dem=dem, hard=solid.copy(), solid=solid, kappa=np.zeros_like(dem), base=dem.copy(),
                mask=mask.astype(np.uint8), origin=np.array([0.0, 200.0]), axis=(AX, AY), res=0.5, lib=T.lib())


def view(s, x=50.0, y=100.0):
    T._S.clear()
    T._S.update(s)
    return T._chunk(np.array([[int((200 - y) / .5), int(x / .5)]]))[0]


def block(s, x0, x1, top, y0=0, y1=200, kappa=None, base=None):
    sl = np.s_[int((200 - y1) * 2):int((200 - y0) * 2), int(x0 * 2):int(x1 * 2)]
    s["solid"][sl] = top
    if kappa is None:
        s["hard"][sl] = top
    else:
        s["kappa"][sl], s["base"][sl] = kappa, base or G


def test_open_view_is_whole_and_has_the_right_size():
    ref, solid, through, removed = view(scene())
    assert ref == solid == through == removed
    # cylinder radius 18 m, drum bottom to top, 400 m away
    z0 = 1022 * T.FT
    want = 2 * math.asin(18 / 400) * (math.atan((328 - G - T.EYE) / 382) - math.atan((z0 - G - T.EYE) / 382)) * (180 / math.pi) ** 2
    assert ref == pytest.approx(want, rel=.04)


def test_building_hides_every_case():
    s = scene()
    block(s, 200, 205, 400)
    assert list(view(s)[1:]) == [0, 0, 0]          # the walk stops early, so `ref` is not filled here


def test_standing_in_a_crown_costs_the_way_out_of_your_own_cell():
    s = scene()
    block(s, 50, 50.5, G + 10, 100, 100.5, kappa=4.0)       # one cell; the eye is at its middle, .25 m from the edge
    ref, _, through, _ = view(s, 50, 100.5)
    assert through / ref == pytest.approx(math.exp(-4 * .25), rel=.01)
    s["base"][:] = G + 3                                    # the crown starts above the eye
    ref, _, through, _ = view(s, 50, 100.5)
    assert through == pytest.approx(ref)


def test_uniform_tree_belt_thins_the_view_by_its_depth():
    s = scene()
    block(s, 200, 210, 400, kappa=.07)
    ref, solid, through, removed = view(s)
    assert solid == 0 and removed == ref
    assert through / ref == pytest.approx(math.exp(-.7), abs=.01)


def test_two_belts_multiply_and_a_belt_behind_does_not_count():
    s = scene()
    block(s, 200, 210, 400, kappa=.05)
    block(s, 300, 310, 400, kappa=.05)
    block(s, 480, 490, 400, kappa=5.0)
    ref, _, through, _ = view(s)
    assert through / ref == pytest.approx(math.exp(-1.0), abs=.015)


def test_view_under_a_high_crown_is_clear():
    s = scene()
    block(s, 60, 70, 400, kappa=9.0, base=390)
    ref, solid, through, _ = view(s)
    assert solid == 0 and through == pytest.approx(ref)


def test_half_the_width_blocked():
    s = scene()
    block(s, 200, 210, 400, y0=100, y1=200, kappa=100.0)
    ref, solid, through, _ = view(s)
    assert solid / ref == pytest.approx(.5, abs=.04) and through / ref == pytest.approx(.5, abs=.04)


def test_partly_blocked_by_a_building_still_counts_the_whole_dome():
    whole = view(scene())[0]
    s = scene()
    block(s, 200, 210, 400, y0=100, y1=200)
    ref, solid, through, removed = view(s)
    assert ref == pytest.approx(whole)
    assert removed / ref == pytest.approx(.5, abs=.04)


def test_order_of_the_cases_holds_in_a_random_scene():
    rng = np.random.default_rng(3)
    s = scene()
    for _ in range(60):
        x, y = rng.uniform(60, 400), rng.uniform(0, 180)
        block(s, x, x + 6, G + rng.uniform(3, 40), y, y + 12, *((rng.uniform(.01, .5), G + 2) if rng.random() < .6 else ()))
    for y in range(20, 180, 20):
        ref, solid, through, removed = view(s, 30, y)
        assert solid - 1e-9 <= through <= removed + 1e-9 <= ref + 2e-9
