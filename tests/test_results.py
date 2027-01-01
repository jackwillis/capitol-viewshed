"""The saved results in results/ match their labels, and the packing keeps the answers."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import results as R  # noqa: E402


def test_saved_results_match_their_labels():
    assert list(R.HOME.glob("*/label.json")) and R.check() == []


def test_a_changed_or_missing_file_is_noticed(tmp_path):
    d = tmp_path / "x"
    d.mkdir()
    (d / "a.tif").write_bytes(b"one")
    (d / "label.json").write_text(json.dumps({"layers": {"a.tif": {"sha256": R.digest(d / "a.tif")}, "b.tif": {"sha256": ""}}}))
    assert R.check(tmp_path) == [str(d / "b.tif")]
    (d / "a.tif").write_bytes(b"two")
    assert len(R.check(tmp_path)) == 2


def test_packing_rounds_to_a_percent_and_marks_no_answer():
    v = R.whole(np.array([0, .314, 1, np.nan, .5]), 100, np.array([0, 0, 0, 0, 1], bool))
    assert v.tolist() == [0, 31, 100, 255, 255]
    with pytest.raises(SystemExit):
        R.whole(np.array([3.0]), 100, np.array([False]))
