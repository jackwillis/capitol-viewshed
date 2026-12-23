"""Synthetic stepped "Capitol" for the per-part research readout (#3 / #13). Test data only.

Flat ground; a stepped tower whose tiers carry the five part names (drum, dome lower and
upper halves, lantern, statue) by height band, as config/landmark_extent.toml does for the
real building, but with made-up sizes. Three scenes, each seen from the same observer:

- "clear": nothing else in the scene;
- "foreground": a wall across the view, not part of the landmark, high enough to hide the
  drum and part of the lower dome (a foreground obstruction);
- "self": a low wing of the landmark itself in front, which hides the drum and the lower
  dome in the reference (the building hides its own parts: "not in view").
"""

import math

import numpy as np
from rasterio.transform import from_origin

import landmark_extent as le

CELL, EYE = 1.5, 5.25
X0, Y0 = 800000.0, 490000.0
H, W = 120, 400
TR = from_origin(X0, Y0, CELL, CELL)
ROW0 = 60
OX, OY = X0 + 10 * CELL + CELL / 2, Y0 - ROW0 * CELL - CELL / 2
AXIS = (X0 + 300 * CELL, OY)                     # 435 ft from the observer
# (part, half-width ft, top ft) from the bottom tier up; bands are [zmin, zmax, rmax].
TIERS = ((le.DRUM, 21.0, 40.0), (le.DOME_LOWER, 15.0, 60.0), (le.DOME_UPPER, 10.5, 80.0),
         (le.LANTERN, 4.5, 90.0), (le.STATUE, 1.5, 100.0))
BANDS = [(le.STATUE, 90.0, 1e9, 3.0), (le.LANTERN, 80.0, 90.0, 7.0), (le.DOME_UPPER, 60.0, 80.0, 15.5),
         (le.DOME_LOWER, 40.0, 60.0, 22.0), (le.DRUM, -1e9, 40.0, 31.0)]


def scene(kind):
    yy, xx = np.mgrid[0:H, 0:W]
    cx, cy = X0 + (xx + 0.5) * CELL - AXIS[0], Y0 - (yy + 0.5) * CELL - AXIS[1]
    z = np.zeros((H, W), np.float32)
    for _, hw, top in TIERS:
        z[(np.abs(cx) <= hw) & (np.abs(cy) <= hw)] = top
    mask = z > 0
    if kind == "self":                            # a wing of the landmark, in front of the tower
        wing = (cx >= -60) & (cx <= -30) & (np.abs(cy) <= 45)
        z[wing] = 52.0
        mask |= wing
    elif kind == "foreground":                    # a wall that is not the landmark
        z[:, 150] = 28.0
    return z, mask


def readout(kind, res_ft=0.5):
    z, mask = scene(kind)
    ground = np.zeros_like(z)
    ref = le.reference_surface(z, ground, mask)
    met, _ = le.view(z, ref, ground, mask, TR, OX, OY, EYE, 0.0, AXIS, BANDS, res_ft)
    assert met["subset_violations"] == 0
    return le.part_readout(met, tip="blocked" if kind == "foreground" else "visible")


def words(r):
    return {p["part"]: p["word"] for p in r["parts"]}


def line_height_at_axis(wall_col=150, wall_h=28.0):
    """Hand check: height of the line over the foreground wall where it reaches the tower's front."""
    dw = X0 + wall_col * CELL - OX
    df = AXIS[0] - TIERS[0][1] - OX
    return EYE + (wall_h - EYE) * df / dw, df


def document(points_latlon):
    """The research JSON for the viewer fixture: one scene per (label, lat, lon)."""
    pts = []
    for (label, kind), (lat, lon) in points_latlon:
        pts.append({"label": f"Synthetic: {label}", "lat": lat, "lon": lon, **readout(kind)})
    return le.readout_document(pts, model="SYNTHETIC stepped tower on flat ground (test fixture); leaf-off, 2.5-D",
                               synthetic=True, source={"fixture": "tests/parts_fixture.py"},
                               match_ft=15.0)
