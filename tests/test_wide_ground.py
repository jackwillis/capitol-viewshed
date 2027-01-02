"""The outward sweep of src/wide_ground.py against scenes with known answers and against looking in from each spot."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import wide_ground as G  # noqa: E402

R = np.arange(20, 13000, 10.0)


def test_flat_ground_sees_everything_near_and_far():
    assert (G.sweep(np.full((1, len(R)), 260.0), R) == 1).all()


def test_a_ridge_hides_what_lies_just_behind_it_and_the_top_comes_back_farther_out():
    z = np.full((1, len(R)), 260.0)
    z[0, 300] = 330.0                                        # 3,020 m out, higher than the drum's foot, lower than the tip
    s = G.sweep(z, R)[0]
    assert (s[:300] == 1).all() and s[300] == 1 and s[301] == 0
    # far past it the top comes back: the line from the eye over the ridge meets the dome at `cut`
    far, near = R[-1], R[300]
    eye, ridge = 260 + G.T.EYE - G.T.CURV * far ** 2, 330 - G.T.CURV * near ** 2
    cut = ridge + (ridge - eye) * near / (far - near)
    assert 0 < s[-1] < 1 and s[-1] == pytest.approx((G.TIP - cut) / (G.TIP - G.DRUM), abs=.051)
    z[0, 300] = 268.0
    s = G.sweep(z, R)[0]
    assert s[310] < 1 and s[-1] == 1


def test_sweeping_out_matches_looking_in():
    rng = np.random.default_rng(8)
    for _ in range(20):
        k = rng.uniform(.0005, .004, 5)
        a, p = rng.uniform(2, 14, 5), rng.uniform(0, 6, 5)
        h = lambda x, y: 270 + sum(ai * np.sin(ki * x + pi) for ai, ki, pi in zip(a, k, p))
        s = G.sweep(h(R, 0)[None], R)[0]
        for i in rng.integers(50, len(R), 12):
            assert s[i] == pytest.approx(G.direct(h, R[i], R[i], 0.0, 0.0, 0.0), abs=.051)       # one level of twenty
