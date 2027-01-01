"""The strips that carry trees and buildings outward: no spot is missed or tested twice, and the turned scene lands in the right place."""
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("pyproj")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import wide_trees as X  # noqa: E402

AXIS = np.array(X.T.utm()(*X.T.AXIS_7599))


def test_neighbouring_strips_share_no_spot_and_leave_no_gap():
    seen = [p for az in np.arange(2.5, 360, 5) for p in zip(*X.spots(az, 5, 1500)[:2])]
    i, j = np.meshgrid(np.arange(-160, 160) + int(AXIS[0] // 10), np.arange(-160, 160) + int(AXIS[1] // 10))
    d = np.hypot((i + .5) * 10 - AXIS[0], (j + .5) * 10 - AXIS[1])
    assert len(seen) == len(set(seen)) == ((d > X.NEAR) & (d < 1500)).sum()


@pytest.mark.parametrize("az", (47.5, 302.5))
def test_a_spot_finds_its_own_ground_in_the_turned_scene(tmp_path, az):
    height = lambda x, y: (x - AXIS[0]) * .01 + (y - AXIS[1]) * .02 + 300
    s = X.strip(tmp_path, az, 5, 900, height)
    i, j, ij, _ = X.spots(az, 5, 900)
    assert np.abs(s["dem"][tuple(ij.T)] - height((i + .5) * 10, (j + .5) * 10)).max() < .02
