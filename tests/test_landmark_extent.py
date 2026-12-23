"""Synthetic fixture for the landmark-extent experiment (#13).

Flat ground, a box landmark, walls. Every expected value is worked out by hand
from straight lines on flat ground (no curvature), independently of the code:
a ray at elevation angle t from an eye at height e meets a vertical face at
horizontal distance d at height e + d tan t, and a solid-angle share over a
face seen square-on is a difference of sines of the bounding angles.
"""

import math

import numpy as np
import pytest
from rasterio.transform import from_origin

import landmark_extent as le
import solid_column as S
from conftest import X0, Y0

CELL = 1.5
EYE = 5.25
H, W = 120, 400                                       # 180 ft x 600 ft
TR = from_origin(X0, Y0, CELL, CELL)
ROW0 = 60                                             # the observer's row (centre of the grid)
OX, OY = X0 + 10 * CELL + CELL / 2, Y0 - ROW0 * CELL - CELL / 2   # observer cell centre, col 10


def x_edge(col):
    return X0 + col * CELL


def grid():
    return np.zeros((H, W), np.float32)


def box(z, r0, r1, c0, c1, h):
    z[r0:r1, c0:c1] = h
    m = np.zeros(z.shape, bool)
    m[r0:r1, c0:c1] = True
    return m


ALL = [(le.DRUM, -1e9, 1e9, 1e9)]                    # one band: any Capitol hit is "drum"


def run_view(full, mask, bands=ALL, res=0.25):
    ground = grid()
    ref = le.reference_surface(full, ground, mask)
    axis = (x_edge(200) + 15.0, OY)
    return le.view(full, ref, ground, mask, TR, OX, OY, EYE, 0.0, axis, bands, res)


def face_share(df, top, cut=None):
    """Share of a square-on face (ground to `top`, at distance df) above the line over a wall."""
    t_top, t_bot = math.atan((top - EYE) / df), math.atan(-EYE / df)
    t_cut = t_bot if cut is None else max(t_bot, math.atan((cut[1] - EYE) / cut[0]))
    return max(0.0, (math.sin(t_top) - math.sin(t_cut)) / (math.sin(t_top) - math.sin(t_bot)))


def landmark():
    z = grid()
    m = box(z, ROW0 - 10, ROW0 + 11, 200, 220, 60.0)  # front face at col 200, 31.5 ft wide, 60 ft high
    return z, m


def test_fully_clear():
    z, m = landmark()
    met, _ = run_view(z, m)
    p = met["parts"]["drum and colonnade"]
    assert met["subset_violations"] == 0
    assert p["fraction"] == pytest.approx(1.0)
    df = x_edge(200) - OX
    want = math.degrees(math.atan((60 - EYE) / df) - math.atan(-EYE / df))
    assert p["ref_extent"]["height_deg"] == pytest.approx(want, abs=2 * met["step_deg"][1])
    assert le.visibility_word(p["fraction"], p["visible_rays"]) == "clear"


@pytest.mark.parametrize("hw", [12.0, 20.0, 28.0])
def test_partly_hidden_by_a_wall(hw):
    z, m = landmark()
    z[:, 100] = hw                                    # a wall across the whole view, not part of the landmark
    met, _ = run_view(z, m)
    p = met["parts"]["drum and colonnade"]
    df, dw = x_edge(200) - OX, x_edge(100) - OX
    want = face_share(df, 60.0, (dw, hw))
    assert 0.05 < want < 0.95
    assert p["fraction"] == pytest.approx(want, abs=0.015)
    assert met["subset_violations"] == 0
    assert le.visibility_word(p["fraction"], p["visible_rays"]) == "partly visible"
    # the visible part's bottom edge is the line over the wall
    assert p["visible_extent"]["bottom_el_deg"] == pytest.approx(
        math.degrees(math.atan((hw - EYE) / dw)), abs=2 * met["step_deg"][1])


def test_fully_blocked():
    z, m = landmark()
    z[:, 100] = 40.0                                  # line over it reaches 40+ ft... at the face: > 60 ft
    met, _ = run_view(z, m)
    p = met["parts"]["drum and colonnade"]
    assert face_share(x_edge(200) - OX, 60.0, (x_edge(100) - OX, 40.0)) == 0.0
    assert p["visible_deg2"] == 0.0 and p["ref_deg2"] > 0
    assert le.visibility_word(p["fraction"], p["visible_rays"]) == "hidden"
    top = (x_edge(210), OY, 60.0 + 3.0)               # a point just above the roof, centre of the box
    assert le.line_clear(z, grid(), TR, dict(zip("xyz", top)), OX, OY, EYE, 0.0) is False


def test_self_occlusion_is_not_obstruction():
    """A low front block (part of the landmark) hides the lower tower in the
    reference itself, so that part is 'not in view', not 'blocked'; the
    tower top stays clear. Nothing of the landmark is removed to get there."""
    z = grid()
    tower = box(z, ROW0 - 10, ROW0 + 11, 220, 240, 100.0)        # axis 15 ft behind col 220's edge
    block = box(z, ROW0 - 15, ROW0 + 16, 180, 200, 40.0)        # 30 ft wide, 40 ft high, in front
    mask = tower | block
    axis = (x_edge(220) + 15.0, OY)
    bands = [(le.DOME_UPPER, 40.0, 1e9, 16.0), (le.DRUM, -1e9, 40.0, 16.0)]
    ground = grid()
    ref = le.reference_surface(z, ground, mask)
    met, _ = le.view(z, ref, ground, mask, TR, OX, OY, EYE, 0.0, axis, bands, 0.25)
    up, low = met["parts"]["dome, upper half"], met["parts"]["drum and colonnade"]
    # Line from the eye over the block's near top edge meets the tower face above 40 ft:
    db, dt = x_edge(180) - OX, x_edge(220) - OX
    assert EYE + dt * (40 - EYE) / db > 40
    assert low["ref_rays"] == 0 and low["fraction"] is None
    assert le.visibility_word(low["fraction"], low["visible_rays"]) == "not in view"
    assert up["fraction"] == pytest.approx(1.0)
    # visible part of the tower starts at the line over the block
    assert up["ref_extent"]["bottom_el_deg"] == pytest.approx(
        math.degrees(math.atan((40 - EYE) / db)), abs=2 * met["step_deg"][1])
    assert up["ref_extent"]["top_el_deg"] == pytest.approx(
        math.degrees(math.atan((100 - EYE) / dt)), abs=2 * met["step_deg"][1])
    # A point sample on the tower's hidden lower face: not clear in the reference, so it does not count.
    p = le.standoff_point(z, TR, axis, math.pi, 30.0, 16.0, 0.75)
    assert p is not None and p["x"] < x_edge(220) and p["x"] > x_edge(220) - CELL
    assert le.line_clear(ref, ground, TR, p, OX, OY, EYE, 0.0) is False
    # and a sample high on the same face is clear
    q = le.standoff_point(z, TR, axis, math.pi, 90.0, 16.0, 0.75)
    assert le.line_clear(ref, ground, TR, q, OX, OY, EYE, 0.0) is True


def test_cap_removes_only_the_statue():
    """The baseline cap takes the statue out for its own tip; the lantern around
    it stays and still blocks steep lines to the statue's foot, and the
    restored statue is seen as 'statue' by the rendering."""
    z = grid()
    tc, trow = 300, ROW0
    tx, ty = x_edge(tc) + CELL / 2, OY
    yy, xx = np.mgrid[0:H, 0:W]
    d = np.hypot(X0 + (xx + 0.5) * CELL - tx, Y0 - (yy + 0.5) * CELL - ty)
    z[d <= 9.0] = 80.0                                 # lantern roof, radius 9 ft
    raw = z.copy()
    raw[d <= 1.6] = 95.0                               # the statue, 15 ft above the roof
    capped = z.copy()                                  # cap level = roof, as surface.cap_level would give
    full, info = le.with_statue(capped, raw, TR, (tx, ty), 6.0)
    assert info["cells_restored"] == int((d <= 6.0).sum()) and full.max() == 95.0
    assert np.array_equal(full[d > 6.0], z[d > 6.0])  # nothing outside the statue's radius changes
    ground = grid()
    # observer 60 ft from the axis: the line to the tip (95 ft) clears the roof edge? roof edge at 9 ft out:
    ox, oy = tx - 60.0, ty
    oxc = X0 + (math.floor((ox - X0) / CELL) + 0.5) * CELL
    dd = tx - oxc
    line_at_edge = EYE + (95 - EYE) * (dd - 9.0) / dd
    assert line_at_edge > 80                          # hand check: tip clear
    foot = 81.0
    assert EYE + (foot - EYE) * (dd - 9.0) / dd < 80  # hand check: foot hidden by the roof edge
    tip = S.exact_line(capped, ground, TR, tx, ty, 95.0, oxc, oy, EYE, 0.0)
    ft = S.exact_line(capped, ground, TR, tx, ty, foot, oxc, oy, EYE, 0.0)
    assert not tip["blocked"] and ft["blocked"]
    # rendering with the statue restored labels statue rays
    mask = d <= 12.0
    ref = le.reference_surface(full, ground, mask)
    bands = [(le.STATUE, 80.5, 1e9, 3.0), (le.LANTERN, -1e9, 80.5, 12.0)]
    met, _ = le.view(full, ref, ground, mask, TR, oxc, oy, EYE, 0.0, (tx, ty), bands, 0.1)
    assert met["parts"]["statue"]["fraction"] == pytest.approx(1.0)
    assert met["parts"]["statue"]["ref_rays"] > 0


def test_render_agrees_with_exact_line():
    """On rough random blocks, a ray rendered towards a point stops short of it
    exactly when the exact line test says the point is blocked."""
    rng = np.random.default_rng(13)
    z = np.repeat(np.repeat(rng.uniform(0, 30, (H // 4, W // 4)), 4, 0), 4, 1).astype(np.float32)
    z[ROW0, 10] = 0.0
    ground = np.zeros_like(z)
    eye_z = EYE
    agree = n = 0
    for _ in range(300):
        r, c = rng.integers(5, H - 5), rng.integers(40, W - 5)
        px, py = X0 + (c + 0.5) * CELL, Y0 - (r + 0.5) * CELL
        pz = float(z[r, c]) + rng.uniform(0.5, 40.0)
        dist = math.hypot(px - OX, py - OY)
        phi = math.atan2(py - OY, px - OX)
        el = math.atan((pz - eye_z) / dist)
        R, C, _ = le.render(z, TR, OX, OY, eye_z, [phi], [el], dist - 1e-6, 0.0)
        hit = R[0, 0] >= 0 and not (R[0, 0] == r and C[0, 0] == c)
        ex = S.exact_line(z, ground, TR, px, py, pz, OX, OY, EYE, 0.0)
        agree += hit == ex["blocked"]
        n += 1
    assert agree / n >= 0.99


def test_standoff_point_is_outside_the_surface():
    z = grid()
    cx, cy = x_edge(200), OY
    yy, xx = np.mgrid[0:H, 0:W]
    d = np.hypot(X0 + (xx + 0.5) * CELL - cx, Y0 - (yy + 0.5) * CELL - cy)
    z[d <= 20.0] = 50.0
    for brg in (0, 37, 90, 135, 200, 300):
        phi = math.radians(90 - brg)
        p = le.standoff_point(z, TR, (cx, cy), phi, 25.0, 30.0, 0.75)
        assert 20.0 <= p["r"] <= 20.0 + 2 * CELL + 0.75 + 0.25
        rr, cc = int((Y0 - p["y"]) // CELL), int((p["x"] - X0) // CELL)
        assert z[rr, cc] < 25.0
    assert le.standoff_point(z, TR, (cx, cy), 0.0, 55.0, 30.0, 0.75) is None


def test_words_are_preregistered():
    assert le.visibility_word(None, 0) == "not in view"
    assert le.visibility_word(0.005, 100) == "hidden"
    assert le.visibility_word(0.5, 2) == "hidden"
    assert le.visibility_word(0.5, 100) == "partly visible"
    assert le.visibility_word(0.95, 100) == "clear"


# --- per-part readout (research prototype, #3 / #13) ------------------------------------------

def test_readout_words_name_the_cause_of_hiding():
    """Foreground obstruction lowers a part's share; the building's own wing makes it 'not in view'."""
    import parts_fixture as F
    clear, fg, own = F.readout("clear"), F.readout("foreground"), F.readout("self")
    assert set(F.words(clear).values()) == {"clear"} and clear["dome_group"]["share"] == pytest.approx(1.0)
    # Hand check: the line over the 28 ft wall reaches the drum's front at ~50 ft (> its 40 ft top),
    # and the lower dome's face (40.6 to 60 ft in view at 420 ft) is cut at ~50.9 ft.
    h, _ = F.line_height_at_axis()
    assert h > 40.0
    w = F.words(fg)
    assert w["drum"] == "hidden" and w["dome_lower"] == "partly visible"
    assert w["statue"] == w["lantern"] == w["dome_upper"] == "clear"
    low = next(p for p in fg["parts"] if p["part"] == "dome_lower")
    assert low["share"] == pytest.approx((60 - 50.91) / (60 - 40.57), abs=0.03)
    assert fg["dome_group"]["word"] == "partly visible" and fg["tip"] == "blocked"
    w = F.words(own)
    assert w["drum"] == "not in view"
    drum = next(p for p in own["parts"] if p["part"] == "drum")
    assert drum["share"] is None and drum["in_view_deg2"] == 0.0
    # the share is of what the building leaves in view, so the rest is still "clear"
    assert w["dome_upper"] == "clear" and own["dome_group"]["in_view_deg2"] < clear["dome_group"]["in_view_deg2"]


def test_readout_document_is_research_only_and_unverified():
    import json
    import parts_fixture as F
    doc = F.document([(("clear", "clear"), (43.0, -89.4))])
    assert doc["research_only"] is True and doc["bands_verified"] is False and doc["synthetic"] is True
    assert any("not been checked" in c for c in doc["caveats"]) and any("Leaf-off" in c for c in doc["caveats"])
    assert [p["part"] for p in doc["points"][0]["parts"]] == ["statue", "lantern", "dome_upper", "dome_lower", "drum"]
    json.loads(json.dumps(doc, allow_nan=False))       # valid JSON for a browser


def test_readout_from_a_saved_record_needs_no_recomputation():
    import parts_fixture as F
    z, mask = F.scene("foreground")
    ground = np.zeros_like(z)
    met, _ = le.view(z, le.reference_surface(z, ground, mask), ground, mask, F.TR, F.OX, F.OY, F.EYE, 0.0,
                     F.AXIS, F.BANDS, 0.5)
    rec = {"synthetic": True, "eye_ft": 5.25, "viewpoints": [
        {"name": "a", "x": F.OX, "y": F.OY, "tip_baseline": {"gaps filled": "blocked"}, "extent": {"gaps filled": met}},
        {"name": "inside", "x": F.OX, "y": F.OY, "tip_baseline": {"gaps filled": "eye inside"}}]}
    doc = le.readout_from_record(rec, lambda x, y: (-89.4, 43.07))
    a, b = doc["points"]
    assert a["tip"] == "blocked" and {p["part"]: p["word"] for p in a["parts"]}["drum"] == "hidden"
    assert b == {"label": "inside", "lat": 43.07, "lon": -89.4, "eye_inside": True}
    assert "gaps filled" in doc["model"] and "leaf-off" in doc["model"]
