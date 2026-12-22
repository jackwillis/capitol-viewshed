"""Exact-as-practical line of sight over a gridded terrain, independent of GDAL.

Used to check gdal_viewshed, not to make the map. Terrain is evaluated by
bilinear interpolation between cell centres along the straight segment between
two absolute 3D points. Earth curvature and refraction follow the same
convention as gdal_viewshed: a terrain height at horizontal distance d from the
*viewpoint* is lowered by cc * d**2 / (2 * R), with R the GRS80 semi-major axis
expressed in the grid's horizontal units.

Elevations and distances must share one unit (here US survey feet).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from affine import Affine

GRS80_A_M = 6378137.0
US_FT_M = 0.3048006096012192


@dataclass(frozen=True)
class Grid:
    z: np.ndarray            # 2-D elevations, row 0 at the top
    transform: Affine        # rasterio-style affine (cell corners)
    nodata: float | None = None
    unit_m: float = US_FT_M  # metres per horizontal/vertical unit

    def sample(self, x: np.ndarray, y: np.ndarray, method: str = "bilinear") -> np.ndarray:
        """Sample at map coordinates. NaN for nodata; +inf outside the grid.

        bilinear: interpolate between cell centres (a smooth surface).
        nearest:  the value of the containing cell (each cell a solid column),
                  the natural reading of a highest-return-per-cell surface.
        """
        inv = ~self.transform
        col, row = inv * (np.asarray(x, float), np.asarray(y, float))
        if method == "nearest":
            h, w = self.z.shape
            ci, ri = np.floor(col).astype(int), np.floor(row).astype(int)
            out = np.full(np.shape(ci), np.inf)
            ok = (ci >= 0) & (ci < w) & (ri >= 0) & (ri < h)
            v = self.z[ri[ok], ci[ok]].astype(float)
            if self.nodata is not None:
                v[self.z[ri[ok], ci[ok]] == self.nodata] = np.nan
            out[ok] = v
            return out
        if method != "bilinear":
            raise ValueError(method)
        c, r = col - 0.5, row - 0.5  # cell-centre index space
        h, w = self.z.shape
        out = np.full(np.shape(c), np.inf)
        inside = (c >= 0) & (c <= w - 1) & (r >= 0) & (r <= h - 1)
        c0 = np.clip(np.floor(c[inside]).astype(int), 0, max(w - 2, 0))
        r0 = np.clip(np.floor(r[inside]).astype(int), 0, max(h - 2, 0))
        c1, r1 = np.minimum(c0 + 1, w - 1), np.minimum(r0 + 1, h - 1)
        fc, fr = c[inside] - c0, r[inside] - r0

        def at(rr, cc):  # gather only the cells needed; never copy the whole grid
            v = self.z[rr, cc].astype(float)
            if self.nodata is not None:
                v[self.z[rr, cc] == self.nodata] = np.nan
            return v

        v = (at(r0, c0) * (1 - fc) * (1 - fr) + at(r0, c1) * fc * (1 - fr)
             + at(r1, c0) * (1 - fc) * fr + at(r1, c1) * fc * fr)
        out[inside] = v
        return out

    @property
    def cell(self) -> float:
        return abs(self.transform.a)


def curvature_drop(d, cc: float, unit_m: float = US_FT_M):
    """Apparent lowering of terrain at distance d (grid units) from the viewpoint."""
    radius = GRS80_A_M / unit_m
    return cc * np.asarray(d, float) ** 2 / (2.0 * radius)


@dataclass
class SightLine:
    status: str               # visible | blocked | nodata | outside
    min_clearance: float      # line minus corrected terrain at the tightest sample (units)
    tightest_xy: tuple[float, float] | None
    min_visible_height: float  # observer height above ground needed to clear (may be <0)
    distance: float
    t: np.ndarray             # sample fractions from viewpoint (0) to observer (1)
    terrain: np.ndarray       # corrected terrain at samples
    line: np.ndarray          # sight line at samples


def sight_line(grid: Grid, viewpoint_xy, viewpoint_z: float, observer_xy,
               observer_height: float, cc: float = 0.0, step: float | None = None,
               skip_cells: float = 0.5, ground: Grid | None = None,
               method: str = "bilinear") -> SightLine:
    """Line of sight between an absolute viewpoint (the Capitol target) and a
    person standing at observer_xy, observer_height above the ground.

    `grid` is the obstruction surface sampled along the line. The person stands
    on `ground` (default: the same grid), so a surface model can keep the
    observer on bare earth while testing the line against buildings and trees.
    Samples closer than `skip_cells` cells to either end are ignored, so the
    observer's own cell and the viewpoint's own cell cannot block the line.
    `min_visible_height` is always relative to the ground the person stands on.
    """
    (ax, ay), (bx, by) = viewpoint_xy, observer_xy
    dist = float(np.hypot(bx - ax, by - ay))
    step = step or grid.cell / 2
    ground_b = float((grid if ground is None else ground).sample(np.array([bx]), np.array([by]), method)[0])
    if not np.isfinite(ground_b):
        st = "outside" if np.isinf(ground_b) else "nodata"
        return SightLine(st, np.nan, None, np.nan, dist, np.array([]), np.array([]), np.array([]))
    n = max(int(np.ceil(dist / step)), 2)
    t = np.linspace(0, 1, n + 1)[1:-1]
    margin = skip_cells * grid.cell / dist if dist > 0 else 1
    t = t[(t > margin) & (t < 1 - margin)]
    xs, ys = ax + t * (bx - ax), ay + t * (by - ay)
    raw = grid.sample(xs, ys, method)
    zb = ground_b - curvature_drop(dist, cc, grid.unit_m)
    terrain = raw - curvature_drop(t * dist, cc, grid.unit_m)
    line = viewpoint_z + t * (zb + observer_height - viewpoint_z)
    if t.size == 0:
        return SightLine("visible", np.inf, None, -np.inf, dist, t, terrain, line)
    if np.isinf(raw).any():
        status = "outside"
    elif np.isnan(raw).any():
        status = "nodata"
    else:
        status = None
    # Height above ground at the observer needed for the line to clear every sample.
    need = (terrain - viewpoint_z) / t + viewpoint_z - zb
    clearance = line - terrain
    i = int(np.nanargmin(clearance)) if np.isfinite(clearance).any() else 0
    if status is None:
        status = "visible" if clearance.min() >= 0 else "blocked"
    return SightLine(status, float(np.nanmin(clearance)) if status in ("visible", "blocked") else np.nan,
                     (float(xs[i]), float(ys[i])), float(np.nanmax(need)) if status in ("visible", "blocked") else np.nan,
                     dist, t, terrain, line)
