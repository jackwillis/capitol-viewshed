"""Thin wrappers around GDAL command-line programs found on PATH.

The supported environment is the Containerfile image (GDAL 3.12.2, pinned by
digest); run commands through scripts/in-container.sh. A native GDAL install
also works, but behaviour checked by tests/test_viewshed_synthetic.py may
differ in other GDAL versions.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def available() -> bool:
    return shutil.which("gdal_viewshed") is not None


def run(args: list[str | Path]) -> str:
    r = subprocess.run([str(a) for a in args], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"{' '.join(map(str, args))} failed:\n{r.stdout}\n{r.stderr}")
    return r.stdout


def version() -> str:
    return run(["gdalinfo", "--version"]).strip()


def gdal_cc(cc: float, unit_m: float) -> float:
    """Curvature coefficient to pass to gdal_viewshed for a grid in non-metre units.

    Measured with GDAL 3.12.2 on synthetic EPSG:7599 (US ft) strips: gdal_viewshed
    uses the 6378137 semi-major axis as if it were in the grid's own units, so in
    feet its curvature drop is 1/0.3048 too large. Scaling cc by metres-per-unit
    restores R = 6378137 m; after scaling GDAL matches terrain_los to 0.01 ft at
    200,000 ft.
    """
    return cc * unit_m


def viewshed(dem: Path, out: Path, x: float, y: float, oz: float, *, tz: float = 0.0,
             cc: float = 0.85714, unit_m: float = 0.3048006096012192, mode: str = "NORMAL",
             md: float = 0.0, vv: int = 2, iv: int = 1, ov: int = 3) -> str:
    """`cc` is the physical curvature/refraction coefficient; unit_m is metres per DEM unit.

    Note: with md > 0 GDAL crops the output to the max-distance window, so the
    output grid is not the input grid. The pipeline always uses md = 0.
    """
    args = ["gdal_viewshed", "-q", "-of", "GTiff", "-co", "COMPRESS=DEFLATE", "-co", "TILED=YES",
            "-co", "BIGTIFF=IF_SAFER",
            "-ox", repr(x), "-oy", repr(y), "-oz", repr(oz), "-tz", repr(tz),
            "-cc", repr(gdal_cc(cc, unit_m)), "-om", mode, "-md", repr(md)]
    if mode == "NORMAL":
        args += ["-vv", str(vv), "-iv", str(iv), "-ov", str(ov)]
    return run([*args, dem, out])
