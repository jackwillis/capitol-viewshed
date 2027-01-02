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
    layer = np.full((1200, 1200), round(tone * 255), np.uint8)
    assert abs(S.dots(layer, S.INKS[ink][1], whole=whole).mean() - tone) < .015


def test_dots_are_made_from_the_finished_layer():
    tone, gaps, line = np.full((300, 300), .5, np.float32), np.zeros((1200, 1200), bool), np.zeros((1200, 1200), bool)
    gaps[300:900, 300:900] = True
    line[590:610, 400:800] = True
    layer = S.finish(tone, gaps, line)
    ink = S.dots(layer, 52.5, lpi=8, whole=True)
    assert ink[line].all()                                     # line work stays solid
    r = 40                                                     # a dot may lean into the gap by its own radius, no more
    inner = ink[300 + r:900 - r, 300 + r:900 - r].copy()
    inner[590 - 300 - r:610 - 300 - r] = False
    assert not inner.any()


def test_each_ink_keeps_to_its_meaning():
    p, s = np.array([0, .09, .1, .5, .7, .94, .95, 1, 1]), np.array([0, 0, 10, 10, 10, 10, 10, 10, 75])
    orange, purple = S.tones(p, s)
    assert (orange > 0).tolist() == [0, 0, 0, 0, 1, 1, 1, 1, 1] and orange[-1] == 1
    assert (purple > 0).tolist() == [0, 0, 1, 1, 1, 1, 0, 0, 0] and (np.diff(purple[2:6]) > 0).all()
