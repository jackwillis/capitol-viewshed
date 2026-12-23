"""Point-query data for the viewer (#3): the native 1.5 ft analytical classes, independent of
any display tiles or generalisation.

Writes web/data/query/ (gitignored; real-data derivative, local only until #8):
  meta.json          grid, fields, source hashes, and a polynomial lat/lon -> grid (x, y) with
                     its measured maximum error over the area
  r{R}_c{C}.bin.gz   CHUNK x CHUNK cells per field, row-major, one byte per cell, fields in order

Fields: terrain-only class; exact solid-column class and its two gap scenarios (gaps filled,
gaps empty); GDAL surface class. Codes 1 visible, 2 blocked, 3 unknown, 4 out of range, 5 eye
inside the surface (0 = no data).
"""
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pyproj
import rasterio

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atlas_tiles as AT  # noqa: E402
import handoff  # noqa: E402

ROOT = AT.ROOT
CHUNK = 500
DEG = 3


def poly_terms(u, v):
    return np.stack([u ** i * v ** j for i in range(DEG + 1) for j in range(DEG + 1 - i)], -1)


def main():
    d1, d2, dx = ROOT / "data/derived/slice1", ROOT / "data/derived/slice2", ROOT / "data/derived/solid_column"
    out = ROOT / "web/data/query"
    t, tr, crs, s_t = AT.load(d1 / "terrain_only_classes_1.5ft.tif", d1 / "manifest.json", "terrain_only_classes_1.5ft.tif")
    e, tr2, _, s_e = AT.load(dx / "solid_classes_1.5ft.tif", dx / "manifest.json", "solid_classes_1.5ft.tif")
    g, tr3, _, s_g = AT.load(d2 / "surface_classes_1.5ft.tif", d2 / "manifest.json", "surface_classes_1.5ft.tif")
    sc = dx / "solid_scenario_classes_1.5ft.tif"
    m = json.loads((dx / "manifest.json").read_text())
    if handoff.sha256(sc) != m["outputs"][sc.name]["sha256"]:
        raise SystemExit(f"{sc} does not match its manifest")
    with rasterio.open(sc) as d:
        hi, lo = d.read(1), d.read(2)
    if not (tr == tr2 == tr3) or not (t.shape == e.shape == g.shape == hi.shape):
        raise SystemExit("rasters are not on one grid")
    fields = [("terrain", t), ("exact", e), ("exact_gaps_filled", hi), ("exact_gaps_empty", lo), ("gdal", g)]
    sources = {"terrain": s_t, "exact": s_e, "gdal": s_g,
               "exact_scenarios": {"raster": str(sc.relative_to(ROOT)), "raster_sha256": handoff.sha256(sc),
                                   "bands": ["gaps filled", "gaps empty"]}}
    write(out, fields, tr, crs, sources, synthetic=False)


def write(out, fields, tr, crs, sources, synthetic):
    out.mkdir(parents=True, exist_ok=True)
    H, W = fields[0][1].shape
    n = 0
    for r in range(0, H, CHUNK):
        for c in range(0, W, CHUNK):
            buf = b"".join(np.ascontiguousarray(a[r:r + CHUNK, c:c + CHUNK]).astype(np.uint8).tobytes()
                           for _, a in fields)
            (out / f"r{r // CHUNK}_c{c // CHUNK}.bin.gz").write_bytes(gzip.compress(buf, 6, mtime=0))
            n += 1
    # lat/lon -> native x, y: a cubic in offsets from the centre, fitted on a 60x60 grid and
    # checked on an independent 197x197 grid.
    to_ll = pyproj.Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    x0, x1, y1, y0 = tr.c, tr.c + W * tr.a, tr.f, tr.f + H * tr.e
    lon0, lat0 = to_ll.transform((x0 + x1) / 2, (y0 + y1) / 2)

    def sample(k):
        xs, ys = np.meshgrid(np.linspace(x0, x1, k), np.linspace(y0, y1, k))
        lon, lat = to_ll.transform(xs.ravel(), ys.ravel())
        return poly_terms(np.array(lon) - lon0, np.array(lat) - lat0), xs.ravel(), ys.ravel()

    A, xs, ys = sample(60)
    cx = np.linalg.lstsq(A, xs, rcond=None)[0]
    cy = np.linalg.lstsq(A, ys, rcond=None)[0]
    B, xt, yt = sample(197)
    err = float(np.hypot(B @ cx - xt, B @ cy - yt).max())
    meta = {"synthetic": synthetic, "chunk": CHUNK, "rows": H, "cols": W,
            "transform": {"x0": tr.c, "y0": tr.f, "dx": tr.a, "dy": tr.e}, "crs": "EPSG:7599 (US survey ft)",
            "fields": [f for f, _ in fields],
            "codes": {"1": "line of sight", "2": "blocked", "3": "unknown (gap scenarios differ)",
                      "4": "out of range", "5": "eye inside the surface"},
            "projection": {"lon0": lon0, "lat0": lat0, "degree": DEG,
                           "terms": [[i, j] for i in range(DEG + 1) for j in range(DEG + 1 - i)],
                           "cx": cx.tolist(), "cy": cy.tolist(), "max_error_ft": err},
            "sources": sources, "chunks": n}
    (out / "meta.json").write_text(json.dumps(meta, indent=1, allow_nan=False))
    size = sum(p.stat().st_size for p in out.glob("*.gz"))
    print(f"{n} chunks, {size / 1e6:.1f} MB; projection max error {err:.2e} ft")


if __name__ == "__main__":
    main()
