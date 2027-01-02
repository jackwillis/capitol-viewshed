"""Every colour set stays readable, also with the two common kinds of red-green colour blindness."""
import itertools
import tomllib
from pathlib import Path

import numpy as np
import pytest

SETS = tomllib.loads((Path(__file__).resolve().parents[1] / "config" / "palettes.toml").read_text())
BASE = {"PAPER": "#ffffff", "WATER": "#dce8f0", "BLDG": "#cfcbc6"}
EYES = {"usual": np.eye(3),                                   # Machado et al. 2009, complete loss
        "protan": [[.152286, 1.052583, -.204868], [.114503, .786281, .099216], [-.003882, -.048116, 1.051998]],
        "deutan": [[.367322, .860646, -.227968], [.280085, .672501, .047413], [-.011820, .042940, .968881]]}


def lab(colour, eye):
    c = np.array([int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)])
    c = np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)
    x = np.array([[.4124, .3576, .1805], [.2126, .7152, .0722], [.0193, .1192, .9505]]) @ np.clip(np.array(EYES[eye]) @ c, 0, 1) / [.9505, 1, 1.089]
    f = np.where(x > .008856, np.cbrt(x), 7.787 * x + 16 / 116)
    return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])


@pytest.mark.parametrize("name", SETS)
@pytest.mark.parametrize("eye", EYES)
def test_colours_stay_apart(name, eye):
    s = {**BASE, **{k: v for k, v in SETS[name].items() if k != "about"}}
    views = [k for k in s if k[0] in "BC" and k[1:].isdigit()]
    gap = {(a, b): np.linalg.norm(lab(s[a], eye) - lab(s[b], eye)) for a, b in itertools.combinations(views + list(BASE), 2)
           if a in views}
    worst = min(gap, key=gap.get)
    assert gap[worst] >= 10, (worst, round(gap[worst], 1))
