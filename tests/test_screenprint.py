"""The halftone prints the tone it is given, and each ink means what the legend says."""
import sys
from pathlib import Path

import numpy as np
import pytest

for m in ("scipy", "reportlab", "pyproj"):
    pytest.importorskip(m)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import screenprint as S  # noqa: E402


@pytest.mark.parametrize("tone", (0, .12, .5, .8, 1))
@pytest.mark.parametrize("ink", ("orange", "purple"))
@pytest.mark.parametrize("whole", (False, True))
def test_dots_cover_the_wanted_share(tone, ink, whole):
    assert abs(S.dots(np.full((300, 300), tone, np.float32), S.INKS[ink][1], whole=whole).mean() - tone) < .015


def test_each_ink_keeps_to_its_meaning():
    p, s = np.array([0, .09, .1, .5, .7, .94, .95, 1, 1]), np.array([0, 0, 10, 10, 10, 10, 10, 10, 75])
    orange, purple = S.tones(p, s)
    assert (orange > 0).tolist() == [0, 0, 0, 0, 1, 1, 1, 1, 1] and orange[-1] == 1
    assert (purple > 0).tolist() == [0, 0, 1, 1, 1, 1, 0, 0, 0] and (np.diff(purple[2:6]) > 0).all()
