"""The "2024 surveyed surface": highest kept LiDAR return per DEM cell.

The LAZ classes in this delivery are 1 (unclassified), 2 (ground), 7 (low noise),
9 (water), 17 (bridge deck), 18 (high noise) and 20 (ignored ground). Buildings,
vegetation, wires, vehicles and other objects are all in class 1. This surface
is therefore not a building model or a vegetation model: it is everything the
April 2024 (leaf-off) survey recorded, treated as a solid column from the
ground up to the highest kept return in each 1.5 ft cell.

Kept: every return that is not withheld and not class 7 or 18.

Every function here works on plain arrays, so each rule can be tested on
synthetic data before it touches the real survey.
"""

from __future__ import annotations

import numpy as np

EXCLUDED_CLASSES = (7, 18)  # low and high noise (also withheld in this delivery)


def keep_mask(cls: np.ndarray, withheld: np.ndarray) -> np.ndarray:
    """Returns kept in the surface. `withheld` may arrive as uint8 (laspy does
    this), so it is converted to bool: `~uint8` would be a bitwise NOT."""
    return ~np.asarray(withheld).astype(bool) & ~np.isin(cls, EXCLUDED_CLASSES)


def cell_index(x, y, transform, shape):
    """Row and column of the cell containing each point (north-up grid, floor
    rule: a point on a shared edge belongs to the cell east/south of it)."""
    cell = transform.a
    col = np.floor((np.asarray(x) - transform.c) / cell).astype(np.int64)
    row = np.floor((transform.f - np.asarray(y)) / cell).astype(np.int64)
    inside = (row >= 0) & (row < shape[0]) & (col >= 0) & (col < shape[1])
    return row, col, inside


def accumulate_max(zmax: np.ndarray, count: np.ndarray, x, y, z, transform) -> int:
    """Fold points into running per-cell maximum and count arrays (in place).
    Empty cells hold -inf in zmax. Returns how many points fell inside."""
    row, col, inside = cell_index(x, y, transform, zmax.shape)
    flat = row[inside] * zmax.shape[1] + col[inside]
    np.maximum.at(zmax.reshape(-1), flat, np.asarray(z, np.float32)[inside])
    count.reshape(-1)[:] += np.bincount(flat, minlength=zmax.size).astype(count.dtype)
    return int(inside.sum())


def _neighbour_max(a: np.ndarray) -> np.ndarray:
    """3x3 maximum ignoring NaN (NaN where all nine are NaN)."""
    p = np.pad(a, 1, constant_values=np.nan)
    h, w = a.shape
    out = np.full(a.shape, -np.inf, np.float32)
    for dr in range(3):
        for dc in range(3):
            np.fmax(out, p[dr:dr + h, dc:dc + w], out=out)
    out[np.isneginf(out)] = np.nan
    return out


def gap_bounds(dsm: np.ndarray, ground: np.ndarray, water: np.ndarray, *, grow: int,
               min_grow: int = 2, unbounded: float = 1.0e6):
    """Two gap scenarios for cells with no kept return.

    These are modelling assumptions, not bounds on the true surface: a gap can
    hide an object taller than anything around it, and an empty-looking gap can
    hold something. A cell whose answer differs between the scenarios is
    reported as unknown; agreement means only that this choice does not matter.

    * Water (hydro-flattened in the DEM) with no return: the water level in both
      scenarios. LiDAR rarely returns from water, and the level is known.
    * "Gaps empty" (returned as `low`): bare ground.
    * "Gaps filled" (returned as `high`): the highest kept return among the
      returns around the gap: the (2*min_grow+1)-cell square window of
      original returns (never other filled cells), grown one ring at a time
      only where that window holds no return, up to `grow` cells. A gap with no return within `grow` cells gets `unbounded`,
      which makes every line through it unknown rather than guessed. (Names
      `high`/`low` mean only that filled >= empty everywhere.)
    Both surfaces are then raised to at least bare ground, so the surface
    never lies below the DEM.
    Returns (high, low, info).
    """
    gap = np.isnan(dsm)
    land_gap = gap & ~water
    hi = dsm.copy()
    todo = land_gap.copy()
    win = dsm
    reach = {}
    for k in range(1, max(grow, min_grow) + 1):  # k passes of a 3x3 max == one (2k+1)x(2k+1) max
        win = _neighbour_max(win)
        if k < min_grow:
            continue
        new = todo & ~np.isnan(win)
        hi[new] = win[new]
        todo &= ~new
        reach[k] = int(new.sum())
        if not todo.any():
            break
    filled = land_gap & ~todo
    unb = todo
    hi[unb] = unbounded
    hi[gap & water] = ground[gap & water]
    lo = np.where(gap, ground, dsm)
    hi = np.maximum(hi, ground).astype(np.float32)
    lo = np.maximum(lo, ground).astype(np.float32)
    info = {"gap_cells": int(gap.sum()), "water_gap_cells": int((gap & water).sum()),
            "land_gap_cells": int(land_gap.sum()), "land_gap_bounded_by_neighbours": int(filled.sum()),
            "land_gap_unbounded": int(unb.sum()), "land_gap_filled_at_ring_cells": reach,
            "cells_raised_to_ground": int((~gap & (dsm < ground)).sum())}
    return hi, lo, info


def _min3(a, axis):
    p = np.pad(a, [(1, 1) if ax == axis else (0, 0) for ax in range(2)], mode="edge")
    s = [slice(None)] * 2

    def sl(i):
        s2 = list(s)
        s2[axis] = slice(i, i + a.shape[axis])
        return tuple(s2)
    return np.minimum(np.minimum(p[sl(0)], p[sl(1)]), p[sl(2)])


def _max3(a, axis):
    return -_min3(-a, axis)


def open_thin(surface: np.ndarray, ground: np.ndarray, size: int = 3) -> np.ndarray:
    """Remove raised features narrower than `size` cells in either direction
    (grey opening of height above ground with a square, separable element).
    Wires, poles, single-cell twigs and isolated returns go; anything at least
    `size` cells wide in both directions stays at its height."""
    if size != 3:
        raise ValueError("only a 3x3 element is implemented")
    h = (surface - ground).astype(np.float32)
    e = _min3(_min3(h, 0), 1)
    d = _max3(_max3(e, 0), 1)
    return (ground + np.minimum(d, h)).astype(np.float32)


def cap_target_object(surfaces, transform, target_xy, radius: float, cap_z: float):
    """Inside `radius` of the target, set each surface to `cap_z` (in place).

    The target is the top of an object (the statue) whose own returns would
    otherwise be extruded into solid columns and block steep lines to its tip.
    The object is replaced by a flat disc at `cap_z` (the top of what it stands
    on), identical in every surface, so the target's own cell is never a gap.
    Everything outside the radius is unchanged. Returns the number of cells set.
    """
    h, w = surfaces[0].shape
    cell = transform.a
    xs = transform.c + cell * (np.arange(w) + 0.5)
    ys = transform.f - cell * (np.arange(h) + 0.5)
    c0, c1 = np.searchsorted(xs, [target_xy[0] - radius - cell, target_xy[0] + radius + cell])
    r0, r1 = np.searchsorted(-ys, [-(target_xy[1] + radius + cell), -(target_xy[1] - radius - cell)])
    win = np.hypot(xs[None, c0:c1] - target_xy[0], ys[r0:r1, None] - target_xy[1]) <= radius
    for s in surfaces:
        sub = s[r0:r1, c0:c1]
        sub[win] = cap_z
    return int(win.sum())


def cap_level(zmax: np.ndarray, transform, target_xy, radius: float, ring: float) -> float:
    """Highest kept return in the ring from `radius` to `radius + ring` around
    the target: the top of what the target object stands on."""
    h, w = zmax.shape
    cell = transform.a
    xs = transform.c + cell * (np.arange(w) + 0.5)
    ys = transform.f - cell * (np.arange(h) + 0.5)
    pad = radius + ring + cell
    c0, c1 = np.searchsorted(xs, [target_xy[0] - pad, target_xy[0] + pad])
    r0, r1 = np.searchsorted(-ys, [-(target_xy[1] + pad), -(target_xy[1] - pad)])
    d = np.hypot(xs[None, c0:c1] - target_xy[0], ys[r0:r1, None] - target_xy[1])
    sub = zmax[r0:r1, c0:c1]
    m = (d > radius) & (d <= radius + ring) & ~np.isnan(sub)
    if not m.any():
        raise ValueError("no kept returns in the ring around the target object")
    return float(sub[m].max())


def prepare(zmax, ground, water, transform, target_xy, target_z, *, grow: int, cap_radius: float,
            cap_ring: float, thin_removed: bool = False):
    """High and low obstruction surfaces from the highest-return grid.

    Order matters: the target object is removed *before* gaps are bounded, so a
    gap beside the statue cannot borrow the statue's own height as its upper
    bound; and the cap is applied again at the end so the target's cell is the
    same in both surfaces. Returns (high, low, info).
    """
    z = zmax.copy()
    info = {}
    if cap_radius > 0:
        cap_z = cap_level(zmax, transform, target_xy, cap_radius, cap_ring)
        info["cap"] = {"radius_ft": cap_radius, "cap_z_ft": cap_z,
                       "cells": cap_target_object([z], transform, target_xy, cap_radius, cap_z)}
    hi, lo, gi = gap_bounds(z, ground, water, grow=grow)
    info.update(gi)
    if thin_removed:
        hi, lo = open_thin(hi, ground), open_thin(lo, ground)
    row, col, _ = cell_index(np.array([target_xy[0]]), np.array([target_xy[1]]), transform, z.shape)
    tc = (int(row[0]), int(col[0]))
    if cap_radius > 0:
        cap_target_object([hi, lo], transform, target_xy, cap_radius, info["cap"]["cap_z_ft"])
    else:
        # No cap: the object's returns are obstacles. Pin the target's own cell to
        # its high value in both surfaces so the target height is defined.
        hi[tc] = lo[tc] = min(float(hi[tc]), target_z)
        info["cap"] = {"radius_ft": 0.0, "target_cell_pinned_to_ft": float(hi[tc])}
    return hi, lo, info
