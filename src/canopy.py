"""Hard/soft obstacle separation and a simple crown-interval geometry (#11).

Plain-array functions, so every rule can be tested on synthetic data first.

The 2024 survey does not classify buildings or trees: everything raised is
class 1. This module therefore works with *evidence categories*, never with
labels it cannot support:

  hard (footprint)   inside a building footprint (dilated for alignment);
                     kept as an opaque ground-to-top column in every scenario
                     except terrain only. A footprint does not prove that
                     every return in it is roof (trees overhang roofs), so
                     nothing inside one is ever opened.
  vegetation-like    outside footprints, top more than 6 ft above the DEM and
                     at least half of the raised returns from multiple-return
                     pulses (the proxy used since Slice 2; not a tree label);
     supported       ... and pulses reached ground level in the cell and its
                     neighbourhood, so a crown base can be estimated from the
                     lowest non-ground return nearby;
     unsupported     ... otherwise (dense crowns, sparse sampling): no
                     clearance is claimed;
  solid-like         outside footprints, top > 6 ft, < 20% multi-return
                     (walls, unmapped buildings, signs, vehicles, poles);
  mixed              outside footprints, top > 6 ft, 20-50% multi-return;
  low                raised 6 ft or less;
  gap                no kept return (scenario-filled, as in S0).

Outside a footprint is never taken to mean vegetation: solid-like and mixed
cells stay opaque in every vegetation scenario.

Scenarios (all on the same grid, endpoints, eye height, gap scenarios and
line engine as the exact solid-column reference S0):
  T    terrain only: every column at the DEM.
  H    terrain + footprints: footprint cells as S0, every other cell at the DEM.
       An ablation: it also removes unmapped hard obstacles.
  S0   opaque columns (the reference, unchanged).
  S1   vegetation-like cells removed (transparent); every other cell as S0.
  S2   supported vegetation-like cells occupy [crown base, top] only, opaque;
       a trunk (the whole cell, opaque from the ground) at each inventory tree;
       every other cell as S0.
  S2t  S2 plus a presumed trunk cell at every LiDAR crown apex (unlisted trees).
  (canopy_experiment.py adds S2w, a 5x5 crown-base neighbourhood, and S2s, which
  also requires >= 5 obstacle and >= 5 ground-level returns in the 3x3.)

The line engine reuses solid_column.exact_line unchanged for the chord
geometry; a crossed cell blocks if the line's height range over its chord
meets [bottom, top] or passes below the ground there. With every bottom at
-inf this is S0 exactly (tested).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import solid_column as S  # noqa: E402
import terrain_los as tl  # noqa: E402

GROUND_LEVEL_FT = 1.0      # a return within this of the DEM reached ground level
VEG_MIN_TOP_FT = 6.0       # as the Slice 2 / solid-column obstacle-type proxy
VEG_MIN_MULTI = 0.5
SOLID_MAX_MULTI = 0.2
NON_OBSTACLE_CLASSES = (2, 9, 20)   # ground, water, ignored ground: never a crown base

# evidence categories
C_NONE, C_LOW, C_HARD, C_VEG_SUP, C_VEG_UNSUP, C_SOLID, C_MIXED, C_GAP = range(8)
CATEGORY_NAMES = {C_NONE: "not raised (<= 3 ft)", C_LOW: "low (3-6 ft)", C_HARD: "inside building footprint",
                  C_VEG_SUP: "vegetation-like, clearance supported", C_VEG_UNSUP: "vegetation-like, clearance unsupported",
                  C_SOLID: "solid-like outside footprints", C_MIXED: "mixed outside footprints",
                  C_GAP: "gap (no kept return)"}
TERRAIN_BIT = 1 << 8       # blocker bitmask: bit c for category c, plus terrain


# --- per-cell return statistics --------------------------------------------------------------

def return_stats(rows, cols, hag, cls, shape):
    """Per-cell statistics of the original returns (not only the highest).

    rows, cols: cell of each kept return; hag: its height above the DEM (ft);
    cls: its LAS class. Returns a dict of 2-D arrays:
      n          returns in the cell
      n_ground   returns within GROUND_LEVEL_FT of the DEM (pulses that reached ground level)
      n_obst     non-ground returns above GROUND_LEVEL_FT (possible obstacle material)
      base       lowest non-ground return above GROUND_LEVEL_FT (ft above DEM; NaN if none)
      top        highest return (ft above DEM; NaN if none)
    """
    flat = np.asarray(rows, np.int64) * shape[1] + np.asarray(cols, np.int64)
    size = shape[0] * shape[1]
    hag = np.asarray(hag, np.float64)
    n = np.bincount(flat, minlength=size)
    gl = hag <= GROUND_LEVEL_FT
    n_ground = np.bincount(flat[gl], minlength=size)
    obst = (~gl) & ~np.isin(cls, NON_OBSTACLE_CLASSES)
    n_obst = np.bincount(flat[obst], minlength=size)
    base = np.full(size, np.inf)
    np.minimum.at(base, flat[obst], hag[obst])
    top = np.full(size, -np.inf)
    np.maximum.at(top, flat, hag)
    base[np.isinf(base)] = np.nan
    top[np.isinf(top)] = np.nan
    return {"n": n.reshape(shape), "n_ground": n_ground.reshape(shape), "n_obst": n_obst.reshape(shape),
            "base": base.reshape(shape), "top": top.reshape(shape)}


def _windows(a, size, fill):
    k = size // 2
    p = np.pad(a, k, constant_values=fill)
    h, w = a.shape
    for i in range(size):
        for j in range(size):
            yield p[i:i + h, j:j + w]


def nbr_nanmin(a, size=3):
    out = np.full(a.shape, np.inf)
    for v in _windows(a.astype(np.float64), size, np.nan):
        out = np.fmin(out, v)
    out[np.isinf(out)] = np.nan
    return out


def nbr_sum(a, size=3):
    out = np.zeros(a.shape, np.int64)
    for v in _windows(a.astype(np.int64), size, 0):
        out += v
    return out


def crown_base(stats, size=3, min_ground_cell=1, min_ground_nbr=3, min_obst_nbr=0):
    """Crown-base estimate and whether the clearance beneath it is supported.

    base: the lowest non-ground return in the size x size neighbourhood (a
    conservative estimate: any lower material nearby lowers it). Supported only
    if pulses reached ground level in the cell itself (>= min_ground_cell) and
    in the neighbourhood (>= min_ground_nbr): with no return between ground
    level and the base, those pulses are positive evidence of an opening. A
    missing return alone is never treated as evidence of clearance.
    min_obst_nbr additionally requires that many obstacle returns in the
    neighbourhood, so that the crown itself is sampled more than once or twice
    (a single high return over bare ground may be a branch tip or a wire).
    Returns (base_ft_above_dem, supported).
    """
    base = nbr_nanmin(stats["base"], size)
    g_nbr = nbr_sum(stats["n_ground"], size)
    supported = (stats["n_ground"] >= min_ground_cell) & (g_nbr >= min_ground_nbr) & np.isfinite(base)
    if min_obst_nbr:
        supported &= nbr_sum(stats["n_obst"], size) >= min_obst_nbr
    return base, supported


def apexes(top_hag, veg, size=5, min_ft=15.0):
    """Local maxima of the surface height among vegetation-like cells: presumed
    crown apexes (one presumed trunk each). Ties keep every tied cell."""
    t = np.where(veg, top_hag, -np.inf).astype(np.float64)
    m = np.full(t.shape, -np.inf)
    for v in _windows(t, size, -np.inf):
        m = np.maximum(m, v)
    return veg & (t >= m) & (t > min_ft)


# --- categories and scenarios ----------------------------------------------------------------

def categories(top_hag, raised, raised_multi, gap, footprint, supported):
    """Evidence category per cell (see module docstring). top_hag: highest kept
    return above the DEM (NaN in gaps); raised / raised_multi: counts of returns
    > 3 ft above the DEM, all and from multiple-return pulses."""
    share = np.where(raised > 0, raised_multi / np.maximum(raised, 1), np.nan)
    tall = np.nan_to_num(top_hag, nan=-1.0) > VEG_MIN_TOP_FT
    cat = np.full(top_hag.shape, C_NONE, np.uint8)
    cat[(np.nan_to_num(top_hag, nan=-1.0) > 3.0) & ~tall] = C_LOW
    veg = tall & (np.nan_to_num(share, nan=0.0) >= VEG_MIN_MULTI)
    solid = tall & (np.nan_to_num(share, nan=0.0) < SOLID_MAX_MULTI)
    cat[tall & ~veg & ~solid] = C_MIXED
    cat[solid] = C_SOLID
    cat[veg & supported] = C_VEG_SUP
    cat[veg & ~supported] = C_VEG_UNSUP
    cat[footprint & (np.nan_to_num(top_hag, nan=-1.0) > 3.0)] = C_HARD
    cat[gap] = C_GAP
    return cat


def scenarios(hi, lo, dem, cat, footprint, base_ft, trunks, apex):
    """Obstacle geometry per scenario: {name: (top_gaps_filled, top_gaps_empty, bottom)}.
    bottom is -inf (a column from the ground) except for opened crown cells."""
    ninf = np.full(dem.shape, -np.inf, np.float32)
    veg = (cat == C_VEG_SUP) | (cat == C_VEG_UNSUP)
    out = {"T": (dem, dem, ninf), "S0": (hi, lo, ninf)}
    out["H"] = (np.where(footprint, hi, dem).astype(np.float32), np.where(footprint, lo, dem).astype(np.float32), ninf)
    out["S1"] = (np.where(veg, dem, hi).astype(np.float32), np.where(veg, dem, lo).astype(np.float32), ninf)
    for name, solid_extra in (("S2", trunks), ("S2t", trunks | apex)):
        open_ = (cat == C_VEG_SUP) & ~solid_extra
        bot = np.where(open_, dem + base_ft, -np.inf).astype(np.float32)
        out[name] = (hi, lo, bot)
    return out


# --- line engine -----------------------------------------------------------------------------

def interval_line(top, bot, ground, tr, tx, ty, tz, ox, oy, eye, cc, unit_m=tl.US_FT_M):
    """Exact line test against cells that occupy [bot, top] plus the ground
    below each cell. Chord geometry and the top test come from
    solid_column.exact_line unchanged. Returns a dict (as exact_line's, with
    'hit' replaced and 'fmin'/'fmax' added) or None without ground."""
    res = S.exact_line(top, ground, tr, tx, ty, tz, ox, oy, eye, cc, unit_m)
    if res is None:
        return None
    d = res["d"]
    cell = tr.a
    oc, orow = int((ox - tr.c) // cell), int((tr.f - oy) // cell)
    g = float(ground[orow, oc])
    k = cc / (2.0 * tl.GRS80_A_M / unit_m) * d * d
    a, b = g - k + eye - tz, k
    ta, tb = res["ta"], res["tb"]
    tv = np.clip(-a / (2 * b), ta, tb) if b > 0 else ta
    f = lambda x: tz + a * x + b * x * x  # noqa: E731
    fmin = np.minimum(np.minimum(f(ta), f(tb)), f(tv))
    fmax = np.maximum(f(ta), f(tb))                     # convex: the maximum is at an end
    rows, cols = res["rows"], res["cols"]
    zb = bot[rows, cols].astype(float)
    zg = ground[rows, cols].astype(float)
    hit = (res["hit"] & (fmax - zb > 0)) | (np.isfinite(zg) & (zg - fmin > 0))
    res.update(hit=hit, fmin=fmin, fmax=fmax, ground_hit=np.isfinite(zg) & (zg - fmin > 0))
    res["blocked"] = bool(hit.any())
    return res


def eye_inside(top_o, bot_o, g, eye):
    """Observer's own cell: inside if the eye lies within the cell's occupied
    interval. Under an opened crown (bottom above the eye) it is not inside."""
    return (top_o - g > eye) and not (bot_o > g + eye)


def blocker_mask(res, cat):
    """Bitmask of the evidence categories of every blocking cell on the line
    (bit c for category c; TERRAIN_BIT where the line passes below the ground)."""
    if res is None or not res["hit"].any():
        return 0
    m = 0
    h = res["hit"]
    for c in np.unique(cat[res["rows"][h], res["cols"][h]]):
        m |= 1 << int(c)
    if res["ground_hit"].any():
        m |= TERRAIN_BIT
    return m

