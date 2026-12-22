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
               unbounded: float = 1.0e6):
    """High and low surfaces for cells with no kept return.

    * Water (hydro-flattened in the DEM) with no return: the water level, high
      and low. LiDAR rarely returns from water, and the level is known.
    * Land gap, low: bare ground (nothing there).
    * Land gap, high: the highest kept return in the (2*grow+1)-cell square
      window around it, taken from the original returns (never from other
      filled cells). A cell with no return in that window is not bounded by
      its neighbours and gets `unbounded`, which makes every line through it
      unknown rather than guessed.
    Both surfaces are then raised to at least bare ground, so the surface
    never lies below the DEM.
    Returns (high, low, info).
    """
    gap = np.isnan(dsm)
    land_gap = gap & ~water
    win = dsm
    for _ in range(grow):  # k passes of a 3x3 max == one (2k+1)x(2k+1) max
        win = _neighbour_max(win)
    hi = dsm.copy()
    filled = land_gap & ~np.isnan(win)
    hi[filled] = win[filled]
    unb = land_gap & np.isnan(win)
    hi[unb] = unbounded
    hi[gap & water] = ground[gap & water]
    lo = np.where(gap, ground, dsm)
    hi = np.maximum(hi, ground).astype(np.float32)
    lo = np.maximum(lo, ground).astype(np.float32)
    info = {"gap_cells": int(gap.sum()), "water_gap_cells": int((gap & water).sum()),
            "land_gap_cells": int(land_gap.sum()), "land_gap_bounded_by_neighbours": int(filled.sum()),
            "land_gap_unbounded": int(unb.sum()),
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
    """Inside `radius` of the target, lower each surface to `cap_z` (in place).

    The target is the top of an object (the statue) whose own returns would
    otherwise be extruded into a solid column and block steep lines to its tip.
    Everything outside the radius, and everything below `cap_z`, is unchanged.
    Returns the number of cells inside the radius.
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
        sub[win] = np.minimum(sub[win], cap_z)
    return int(win.sum())
