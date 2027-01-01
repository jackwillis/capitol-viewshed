"""Keep what a run produced, small enough to store for good, with a label saying exactly what made it.

    python src/results.py save   --name chance-2 --kind chance --data <tree>/chance_4.npz --code <commit> --note "..."
    python src/results.py check  # every stored file still matches its label

Each result is a folder in results/ with one GeoTIFF per layer (opens in QGIS, or any GIS program) and label.json:
the code version and its settings, where the elevation data came from, and a SHA-256 fingerprint of every file. A saved result is never
changed. A better run gets a new name, so old maps, photos and predictions always have the exact numbers they were based on.
"""
import argparse, hashlib, json, subprocess, sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / "results"
NONE = 255
#          layer: (array in the npz, factor, unit). Stored as whole numbers 0-254; 255 is no answer.
KINDS = {"chance": {"chance": ("chance", 100, "percent of the 32 worlds in which at least 5% of the dome shows"),
                    "score": ("score", 1, "view score, 0 to 100, averaged over the worlds"),
                    "share": ("share", 100, "percent of the dome that shows, averaged over the worlds")},
         "shaky": {"kind": ("kind", 1, "0 no in every mix, 1 leaning no, 2 leaning yes, 3 yes in every mix"),
                   **{f"share-{n}": (f"c_{n.replace('-', '_')}", 100, f"percent of the dome that shows, {n.replace('-', ' ')}")
                      for n in ("usual", "thin-trees", "thick-trees", "objects-gone", "objects-solid", "kindest", "harshest")}},
         "ground": {"share": ("share", 100, "percent of the dome's height the bare ground leaves open")}}
SOURCES = {"chance": "USGS 3DEP WI_5County_B24 point cloud and 0.5 m ground (April 2024); Overture Maps 2026-12-16.0 (ODbL)",
           "ground": "USGS 3DEP 1/3 arc-second elevation, tiles n44w090 and n43w090"}
SOURCES["shaky"] = SOURCES["chance"]


def digest(f):
    return hashlib.sha256(Path(f).read_bytes()).hexdigest()


def whole(v, factor, hole):
    """Values as 0-254 with 255 where there is no answer."""
    q = np.round(np.nan_to_num(v, nan=0) * factor)
    if q.min() < 0 or q.max() > 254:
        raise SystemExit("values do not fit")
    return np.where(hole | np.isnan(v), NONE, q).astype(np.uint8)


def place(z, kind):
    """(EPSG code, left, top, cell) of the array."""
    if kind == "ground":
        import wide_ground as G
        return 7599, G.T.AXIS_7599[0] - G.HALF, G.T.AXIS_7599[1] + G.HALF, G.CELL
    step = float(z["step"])
    return 6345, float(z["origin"][0]), float(z["origin"][1]), step


def save(a):
    import rasterio
    from rasterio.transform import from_origin
    out = HOME / a.name
    if out.exists():
        raise SystemExit(f"{out} exists; saved results are never changed, so pick a new name")
    if subprocess.run(["git", "-C", ROOT, "cat-file", "-e", f"{a.code}^{{commit}}"]).returncode:
        raise SystemExit(f"no such commit: {a.code}")
    code = subprocess.check_output(["git", "-C", ROOT, "rev-parse", a.code], text=True).strip()
    z = np.load(a.data)
    epsg, left, top, cell = place(z, a.kind)
    first = z["share" if a.kind == "ground" else "kind" if a.kind == "shaky" else "chance"]
    hole = np.zeros(first.shape, bool) if a.kind == "ground" else z["inside"] | z["capitol"]
    out.mkdir(parents=True)
    layers = {}
    for name, (key, factor, unit) in KINDS[a.kind].items():
        v = z[key]
        v = whole(v[..., 3] if v.ndim == 3 else v, factor, hole)
        f = out / f"{name}.tif"
        with rasterio.open(f, "w", driver="GTiff", height=v.shape[0], width=v.shape[1], count=1, dtype="uint8", nodata=NONE, crs=f"EPSG:{epsg}",
                           transform=from_origin(left, top, cell, cell), compress="deflate", predictor=2, zlevel=9, tiled=True) as d:
            d.write(v, 1)
            d.update_tags(unit=unit, result=a.name)
        layers[f.name] = {"unit": unit, "bytes": f.stat().st_size, "sha256": digest(f)}
    label = {"name": a.name, "kind": a.kind, "made": a.made, "note": a.note, "code": code, "sources": SOURCES[a.kind], "checked_on_the_ground": False,
             "grid": {"epsg": epsg, "left": left, "top": top, "cell": cell, "rows": first.shape[0], "columns": first.shape[1]}, "no_answer": NONE,
             "settings": json.loads(a.settings.read_text()) if a.settings else {}, "full_precision_file_sha256": digest(a.data), "layers": layers}
    (out / "label.json").write_text(json.dumps(label, indent=1) + "\n")
    print(out, sum(v["bytes"] for v in layers.values()), "bytes")


def check(home=None):
    bad = []
    for f in sorted((home or HOME).glob("*/label.json")):
        for name, v in json.loads(f.read_text())["layers"].items():
            g = f.parent / name
            if not g.exists() or digest(g) != v["sha256"]:
                bad.append(str(g))
    return bad


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=("save", "check"))
    ap.add_argument("--name"); ap.add_argument("--kind", choices=KINDS); ap.add_argument("--data", type=Path)
    ap.add_argument("--code", help="the commit whose code made it"); ap.add_argument("--made", help="date of the run, YYYY-MM-DD")
    ap.add_argument("--note", default=""); ap.add_argument("--settings", type=Path, help="a json of fitted settings to keep in the label")
    a = ap.parse_args()
    if a.stage == "save":
        save(a)
    else:
        bad = check()
        print("\n".join(bad) or "all saved results match their labels")
        sys.exit(bool(bad))
