import sys
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import gdal_tool  # noqa: E402
import terrain_los  # noqa: E402

X0, Y0 = 800000.0, 490000.0  # inside the WISCRS Dane domain
NODATA = -999999.0

requires_gdal = pytest.mark.skipif(not gdal_tool.available(), reason="GDAL container image not available")


@pytest.fixture
def make_dem(tmp_path):
    """Write a synthetic EPSG:7599 (US ft) DEM; returns (path, Grid, cell_centre_fn)."""
    def _make(z, cell=10.0, name="dem.tif"):
        z = np.asarray(z, dtype=np.float32)
        tr = from_origin(X0, Y0, cell, cell)
        p = tmp_path / name
        with rasterio.open(p, "w", driver="GTiff", width=z.shape[1], height=z.shape[0], count=1,
                           dtype="float32", crs="EPSG:7599", transform=tr, nodata=NODATA) as d:
            d.write(z, 1)
        centre = lambda r, c: (X0 + (c + 0.5) * cell, Y0 - (r + 0.5) * cell)  # noqa: E731
        return p, terrain_los.Grid(z, tr, NODATA), centre
    return _make
