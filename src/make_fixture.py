"""Synthetic layer data for exercising the viewer and the Pages pipeline.

The pattern is deliberately artificial (concentric rings and a square block of
"unknown"), so nobody can mistake it for a model of Madison. It goes through
the same polygonize/simplify code as the real layer, and its metadata carries
"synthetic": true, which makes the viewer show a warning banner.

    python -I src/make_fixture.py --out _site/data
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pyproj
import shapely
from affine import Affine
from shapely.geometry import box, mapping

sys.path.insert(0, str(Path(__file__).resolve().parent))
import display  # noqa: E402
import viewshed as vs  # noqa: E402

# Same nominal extent as the Slice 1 area so the map frame matches; values are fake.
AREA = (814500.0, 474750.0, 825750.0, 486000.0)
TARGET = (821170.33, 482830.98)
CELL = 30.0


def synthetic_classes() -> tuple[np.ndarray, Affine]:
    w = int((AREA[2] - AREA[0]) / CELL); h = int((AREA[3] - AREA[1]) / CELL)
    tr = Affine(CELL, 0, AREA[0], 0, -CELL, AREA[3])
    xc = AREA[0] + CELL * (np.arange(w) + 0.5); yc = AREA[3] - CELL * (np.arange(h) + 0.5)
    d = np.hypot(xc[None, :] - TARGET[0], yc[:, None] - TARGET[1])
    cls = np.where((d // 900) % 2 == 0, vs.VISIBLE, vs.BLOCKED).astype(np.uint8)
    cls[(d > 900 * 5)] = vs.OUT_OF_RANGE    # outside a synthetic max distance
    cls[150:180, 150:180] = vs.UNKNOWN        # a block of "missing data", inside the synthetic range
    cls[:, 200:201] = vs.VISIBLE            # a one-cell sliver, to show simplification effects
    return cls, tr


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    out = args.out; out.mkdir(parents=True, exist_ok=True)
    to_geo = pyproj.Transformer.from_crs(7599, 4326, always_xy=True)
    cls, tr = synthetic_classes()
    feats, stats = display.polygonize(cls, tr, tolerance=CELL / 2, to_geo=to_geo)
    for f in feats:
        f["properties"]["synthetic"] = True
    (out / "terrain-only.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "name": "terrain-only (SYNTHETIC FIXTURE)", "features": feats},
        separators=(",", ":")))
    counts = {display.CLASS_KEYS[k]: float((cls == k).mean()) for k in display.CLASS_KEYS}
    (out / "terrain-only.meta.json").write_text(json.dumps({
        "synthetic": True,
        "class_area_fraction": counts,
        "text_summary": "SYNTHETIC TEST PATTERN. These rings are not a model of anything; real results are not published yet.",
        "polygons": stats}, indent=1))
    # Synthetic versions of the other model layers: same rings, with square "buildings".
    import display2
    surf = cls.copy()
    surf[(cls == vs.VISIBLE) & ((np.indices(cls.shape)[0] // 12 + np.indices(cls.shape)[1] // 12) % 5 == 0)] = vs.BLOCKED
    surf[::40, ::40] = vs.INSIDE
    diff = np.where(cls == vs.VISIBLE, np.where(surf == vs.BLOCKED, 3, np.where(surf == vs.INSIDE, 4, 1)),
                    np.where(surf == vs.INSIDE, 6, 2)).astype(np.uint8)
    diff[cls == vs.UNKNOWN] = 7
    diff[cls == vs.OUT_OF_RANGE] = 8
    for lid, c, keys, labels in (("surveyed-surface", surf, display2.SURF_KEYS, vs.SURFACE_CLASS_NAMES),
                                 ("model-difference", diff, display2.DIFF_KEYS,
                                  {k: f"synthetic {v}" for k, v in display2.DIFF_KEYS.items()})):
        fs, st = display.polygonize(c, tr, tolerance=CELL / 2, to_geo=to_geo, keys=keys, labels=labels)
        for f in fs:
            f["properties"]["synthetic"] = True
        (out / f"{lid}.geojson").write_text(json.dumps(
            {"type": "FeatureCollection", "name": f"{lid} (SYNTHETIC FIXTURE)", "features": fs}, separators=(",", ":")))
        (out / f"{lid}.meta.json").write_text(json.dumps({
            "synthetic": True, "class_area_fraction": {keys[k]: float((c == k).mean()) for k in keys},
            "text_summary": "SYNTHETIC TEST PATTERN. Rings and squares, not a model of anything; real results are not published yet.",
            "polygons": st}, indent=1))
    area = shapely.transform(shapely.segmentize(box(*AREA), 100.0),
                             lambda c: np.column_stack(to_geo.transform(c[:, 0], c[:, 1])))
    lon, lat = to_geo.transform(*TARGET)
    (out / "analysis-area.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "analysis area"}, "geometry": mapping(area)},
        {"type": "Feature", "properties": {"name": "target", "label": "Target (synthetic fixture)", "z_ft": 0},
         "geometry": {"type": "Point", "coordinates": [lon, lat]}}]}, separators=(",", ":")))
    (out / "desk-candidates.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": []}))
    # Synthetic "building footprints" for the context overlay: a grid of squares, not real buildings.
    cx, cy = TARGET[:2]
    sq = [box(cx + i * 300 - 40, cy + j * 300 - 40, cx + i * 300 + 40, cy + j * 300 + 40)
          for i in range(-4, 5) for j in range(-4, 5) if (i, j) != (0, 0)]
    bf = [{"type": "Feature", "properties": {"synthetic": True, "building": "synthetic"},
           "geometry": mapping(shapely.transform(g, lambda c: np.column_stack(to_geo.transform(c[:, 0], c[:, 1]))))}
          for g in sq]
    (out / "buildings.geojson").write_text(json.dumps({"type": "FeatureCollection", "name": "buildings (SYNTHETIC FIXTURE)",
                                                       "features": bf}, separators=(",", ":")))
    (out / "buildings.meta.json").write_text(json.dumps({"synthetic": True, "features": len(bf),
                                                         "source": "SYNTHETIC squares, not buildings"}, indent=1))
    print(f"fixture written to {out}: {stats}")


if __name__ == "__main__":
    main()
