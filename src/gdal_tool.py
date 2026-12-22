"""Run GDAL command-line tools from a digest-pinned OSGeo container.

No system GDAL is installed here, and the GDAL bundled in rasterio wheels does
not expose the viewshed program. The container image is pinned by digest so
results can be reproduced exactly.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

IMAGE = os.environ.get(
    "CAPITOL_GDAL_IMAGE",
    "ghcr.io/osgeo/gdal@sha256:885caba325a405ab08793feba1510170ef19d9758c41849f8554ac97e7221dd3",
)  # tag ubuntu-small-3.12.2, GDAL 3.12.2 "Chicoutimi"
RUNTIME = os.environ.get("CAPITOL_CONTAINER", shutil.which("podman") or shutil.which("docker") or "")


def available() -> bool:
    if not RUNTIME:
        return False
    r = subprocess.run([RUNTIME, "image", "exists", IMAGE] if RUNTIME.endswith("podman")
                       else [RUNTIME, "image", "inspect", IMAGE], capture_output=True)
    return r.returncode == 0


def run(args: list[str | Path], workdir: Path) -> str:
    """Run a GDAL program with `workdir` mounted at /work. Path arguments must lie inside it."""
    workdir = workdir.resolve()
    mapped = []
    for a in args:
        if isinstance(a, Path):
            rel = a.resolve().relative_to(workdir)
            mapped.append(f"/work/{rel}")
        else:
            mapped.append(str(a))
    # Rootless podman maps the host user to container root unless keep-id is given.
    user = (["--userns=keep-id"] if RUNTIME.endswith("podman")
            else ["--user", f"{os.getuid()}:{os.getgid()}"])
    cmd = [RUNTIME, "run", "--rm", "--network=none", *user,
           "-v", f"{workdir}:/work:Z", "-w", "/work", IMAGE, *mapped]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"{' '.join(mapped)} failed:\n{r.stdout}\n{r.stderr}")
    return r.stdout


def version() -> str:
    return subprocess.run([RUNTIME, "run", "--rm", "--network=none", IMAGE, "gdalinfo", "--version"],
                          capture_output=True, text=True).stdout.strip()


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
             md: float = 0.0, vv: int = 2, iv: int = 1, ov: int = 3, workdir: Path) -> str:
    """`cc` is the physical curvature/refraction coefficient; unit_m is metres per DEM unit."""
    args = ["gdal_viewshed", "-q", "-of", "GTiff", "-co", "COMPRESS=DEFLATE", "-co", "TILED=YES",
            "-co", "BIGTIFF=IF_SAFER",
            "-ox", repr(x), "-oy", repr(y), "-oz", repr(oz), "-tz", repr(tz),
            "-cc", repr(gdal_cc(cc, unit_m)),
            "-om", mode, "-md", repr(md)]
    if mode == "NORMAL":
        args += ["-vv", str(vv), "-iv", str(iv), "-ov", str(ov)]
    return run([*args, dem, out], workdir)
