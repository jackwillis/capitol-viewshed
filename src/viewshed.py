"""Terrain-only visibility of a fixed Capitol target, computed with gdal_viewshed.

Geometry: a straight line between the target point (absolute elevation) and a
person at each cell (ground + eye height). Visibility is reciprocal for a
straight line over the same curvature-corrected terrain, so we run GDAL's
viewshed once *from* the target and read, for every cell, the minimum height
above ground at which a point there would be seen (GDAL "GROUND" mode).

Behaviour of gdal_viewshed 3.12.2 established by tests/test_viewshed.py:
  * the observer is placed in the cell containing (ox, oy) and -oz is added to
    that cell's DEM value;
  * the curvature/refraction correction uses the Earth radius in metres even
    when the grid is in feet, so -cc must be multiplied by metres-per-unit;
  * input nodata is treated as an elevation (no special handling);
  * with -md the output is cropped to the max-distance window, and in GROUND
    mode out-of-range cells are not distinguishable from visible ones.
This module therefore computes out-of-range and unknown masks itself.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import from_bounds

import gdal_tool
from terrain_los import US_FT_M

# Class codes in the categorical raster.
VISIBLE, BLOCKED, UNKNOWN, OUT_OF_RANGE = 1, 2, 3, 4
CLASS_NAMES = {VISIBLE: "terrain permits line of sight", BLOCKED: "terrain blocks the line",
               UNKNOWN: "unknown (input no data on the line)", OUT_OF_RANGE: "outside analysis range"}
NODATA_FILL = 1.0e6  # replaces input nodata, once high and once low, to bound its influence


@dataclass
class Target:
    x: float
    y: float
    z: float  # absolute elevation, same vertical unit as the DEM


@dataclass
class Result:
    need: np.ndarray          # height above ground needed to see the target, holes filled HIGH (float32)
    need_lo: np.ndarray       # the same with holes filled LOW; identical arrays when there are no holes
    holes: np.ndarray         # bool: input no data
    out_of_range: np.ndarray  # bool
    transform: object
    crs: object
    observer_cell_z: float
    oz: float
    seconds: float


def _cell_value(ds, x, y) -> float:
    r, c = ds.index(x, y)  # floor: the containing cell, as gdal_viewshed uses
    if not (0 <= r < ds.height and 0 <= c < ds.width):
        raise ValueError("target lies outside the DEM; the full sightline must be inside the input")
    return float(ds.read(1, window=((r, r + 1), (c, c + 1)))[0, 0])


def _ground_run(dem: Path, target: Target, cc: float, unit_m: float, workdir: Path, tag: str):
    out = workdir / f"_need_{tag}.tif"
    with rasterio.open(dem) as ds:
        zc = _cell_value(ds, target.x, target.y)
    if ds.nodata is not None and zc == ds.nodata:
        raise ValueError("target cell is no data")
    oz = target.z - zc
    gdal_tool.viewshed(dem, out, target.x, target.y, oz, tz=0.0, cc=cc, unit_m=unit_m,
                       mode="GROUND")
    with rasterio.open(out) as o:
        need = o.read(1).astype(np.float32)
    out.unlink()
    return need, zc, oz


def terrain_visibility(dem: Path, target: Target, *, cc: float, workdir: Path,
                       max_distance: float | None = None, unit_m: float = US_FT_M) -> Result:
    """Minimum visible height above ground for every DEM cell, with unknown and out-of-range masks."""
    t0 = time.perf_counter()
    with rasterio.open(dem) as ds:
        z = ds.read(1)
        nodata, transform, crs, shape = ds.nodata, ds.transform, ds.crs, (ds.height, ds.width)
        profile = ds.profile
    holes = (z == nodata) if nodata is not None else np.zeros(shape, bool)
    if not holes.any():
        need, zc, oz = _ground_run(dem, target, cc, unit_m, workdir, "a")
        need_lo = need
    else:
        # Fill holes high, then low. A cell whose answer depends on the fill is unknown.
        runs = []
        for tag, fill in (("hi", NODATA_FILL), ("lo", -NODATA_FILL)):
            p = workdir / f"_filled_{tag}.tif"
            prof = dict(profile, nodata=None)
            with rasterio.open(p, "w", **prof) as o:
                o.write(np.where(holes, fill, z).astype(profile["dtype"]), 1)
            runs.append(_ground_run(p, target, cc, unit_m, workdir, tag))
            p.unlink()
        (need, zc, oz), (need_lo, _, _) = runs
    if max_distance:
        xc = transform.c + transform.a * (np.arange(shape[1]) + 0.5)
        yc = transform.f + transform.e * (np.arange(shape[0]) + 0.5)
        out_of_range = np.hypot(xc[None, :] - target.x, yc[:, None] - target.y) > max_distance
    else:
        out_of_range = np.zeros(shape, bool)
    return Result(need, need_lo, holes, out_of_range, transform, crs, zc, oz, time.perf_counter() - t0)


def classify(res: Result, eye: float) -> np.ndarray:
    """Visible only if visible even with holes filled high; blocked only if blocked
    even with holes filled low; otherwise the answer depends on missing data."""
    cls = np.full(res.need.shape, UNKNOWN, np.uint8)
    cls[res.need <= eye] = VISIBLE
    cls[res.need_lo > eye] = BLOCKED
    cls[res.holes] = UNKNOWN
    cls[res.out_of_range] = OUT_OF_RANGE
    return cls


def need_for_display(res: Result) -> np.ndarray:
    """Needed height where it does not depend on missing data; NaN elsewhere."""
    ok = ~res.holes & ~res.out_of_range & np.isclose(res.need, res.need_lo, atol=1e-3)
    return np.where(ok, res.need, np.nan).astype(np.float32)


def write_classes(path: Path, cls: np.ndarray, res: Result, tags: dict) -> None:
    prof = dict(driver="GTiff", width=cls.shape[1], height=cls.shape[0], count=1, dtype="uint8",
                crs=res.crs, transform=res.transform, compress="deflate", tiled=True)
    with rasterio.open(path, "w", **prof) as o:
        o.write(cls, 1)
        o.write_colormap(1, {0: (0, 0, 0, 0), VISIBLE: (230, 159, 0, 255), BLOCKED: (86, 86, 120, 255),
                             UNKNOWN: (200, 200, 200, 255), OUT_OF_RANGE: (255, 255, 255, 0)})
        o.update_tags(**{f"CLASS_{k}": v for k, v in CLASS_NAMES.items()}, **tags)
        o.set_band_description(1, "terrain-only visibility class")


def write_need(path: Path, res: Result, tags: dict) -> None:
    need = need_for_display(res)
    prof = dict(driver="GTiff", width=need.shape[1], height=need.shape[0], count=1,
                dtype="float32", crs=res.crs, transform=res.transform, nodata=np.nan,
                compress="deflate", predictor=3, tiled=True)
    with rasterio.open(path, "w", **prof) as o:
        o.write(need, 1)
        o.update_tags(**tags)
        o.set_band_description(1, "minimum height above ground (US ft) at which the target is in terrain line of sight")


def export_region(src: Path, dst: Path, bounds: tuple[float, float, float, float]) -> None:
    """Clip a finished analysis raster. The analysis itself must already include
    the full sightlines; clipping never recomputes anything."""
    with rasterio.open(src) as ds:
        b = ds.bounds
        if not (b.left <= bounds[0] < bounds[2] <= b.right and b.bottom <= bounds[1] < bounds[3] <= b.top):
            raise ValueError("export region extends beyond the analysis raster")
        win = from_bounds(*bounds, transform=ds.transform).round_offsets().round_lengths()
        prof = dict(ds.profile, width=int(win.width), height=int(win.height),
                    transform=ds.window_transform(win))
        data = ds.read(1, window=win)
        cmap = ds.colormap(1) if ds.dtypes[0] == "uint8" else None
        tags = ds.tags()
        with rasterio.open(dst, "w", **prof) as o:
            o.write(data, 1)
            if cmap:
                o.write_colormap(1, cmap)
            o.update_tags(**tags, EXPORT_BOUNDS=",".join(map(repr, bounds)), EXPORTED_FROM=src.name)
