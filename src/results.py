"""Keep what a run produced, small enough to store for good, with a label saying exactly what made it.

    python src/results.py save   --name chance-2 --kind chance --data <tree>/chance_4.npz --code <commit> --note "..."
    python src/results.py base   --name base-central-1 --data <poster_base dir> --note "..."      # streets, water, buildings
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
NONE = 65535
FINE = 100                      # stored in hundredths, so a value never crosses a colour boundary by rounding
#          layer: (array in the npz, factor, unit). Stored as 16-bit whole numbers; NONE is no answer.
KINDS = {"chance": {"chance": ("chance", 100, "percent of the 32 worlds in which at least 5% of the dome shows"),
                    "score": ("score", 1, "view score, 0 to 100, averaged over the worlds"),
                    "share": ("share", 100, "percent of the dome that shows, averaged over the worlds")},
         "shaky": {"kind": ("kind", 1, "0 no in every mix, 1 leaning no, 2 leaning yes, 3 yes in every mix"),
                   **{f"share-{n}": (f"c_{n.replace('-', '_')}", 100, f"percent of the dome that shows, {n.replace('-', ' ')}")
                      for n in ("usual", "thin-trees", "thick-trees", "objects-gone", "objects-solid", "kindest", "harshest")}},
         "wide": {**{n.replace("_", "-"): (n, 100, f"percent of the dome that shows, {n.replace('_', ' ')}")
                     for n in ("objects_solid", "objects_gone", "kindest", "harshest")}, "water": ("water", 1, "1 water, 0 land")},
         "ground": {"share": ("share", 100, "percent of the dome's height the bare ground leaves open"),
                    "ground": ("ground", 1, "height of the bare ground in metres")}}
SOURCES = {"chance": "USGS 3DEP WI_5County_B24 point cloud and 0.5 m ground (April 2024); Overture Maps 2026-12-16.0 (ODbL)",
           "ground": "USGS 3DEP 1/3 arc-second elevation, tiles n44w090 and n43w090"}
SOURCES["shaky"] = SOURCES["wide"] = SOURCES["chance"]


def digest(f):
    return hashlib.sha256(Path(f).read_bytes()).hexdigest()


def whole(v, factor, hole):
    """Values as whole numbers, with NONE where there is no answer. Just below a whole percent stays below it."""
    q = np.floor(np.nan_to_num(v, nan=0).astype(float) * factor + 1e-4)
    if q.min() < 0 or q.max() >= NONE:
        raise SystemExit("values do not fit")
    return np.where(hole | np.isnan(v), NONE, q).astype(np.uint16)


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
    z = dict(np.load(a.data))
    if a.kind == "wide":                                         # a list of spots: lay them on their lattice
        r, c, step = z["j"].max() - z["j"], z["i"] - z["i"].min(), float(z["space"])
        grid = np.full((r.max() + 1, c.max() + 1), np.nan, np.float32)
        spot = {k: grid.copy() for k in z if k not in ("i", "j", "space", "az", "miles")}
        for k in spot:
            spot[k][r, c] = z[k]
        z = dict(spot, step=step, origin=(z["i"].min() * step, (z["j"].max() + 1) * step))
    epsg, left, top, cell = place(z, a.kind)
    first = z["share" if a.kind == "ground" else "kind" if a.kind == "shaky" else "water" if a.kind == "wide" else "chance"]
    hole = np.zeros(first.shape, bool) if a.kind == "ground" else np.isnan(first) if a.kind == "wide" else z["inside"] | z["capitol"]
    out.mkdir(parents=True)
    layers = {}
    for name, (key, factor, unit) in KINDS[a.kind].items():
        v = z[key]
        scale = factor if key in ("kind", "water") else factor * FINE
        v = whole(v[..., 3] if v.ndim == 3 else v, scale, hole)
        f = out / f"{name}.tif"
        with rasterio.open(f, "w", driver="GTiff", height=v.shape[0], width=v.shape[1], count=1, dtype="uint16", nodata=NONE, crs=f"EPSG:{epsg}",
                           transform=from_origin(left, top, cell, cell), compress="deflate", predictor=2, zlevel=9, tiled=True) as d:
            d.write(v, 1)
            d.update_tags(unit=unit, result=a.name)
        layers[f.name] = {"unit": unit, "stored_per_unit": scale // factor, "bytes": f.stat().st_size, "sha256": digest(f)}
    label = {"name": a.name, "kind": a.kind, "made": a.made, "note": a.note, "code": code, "sources": SOURCES[a.kind], "checked_on_the_ground": False,
             "grid": {"epsg": epsg, "left": left, "top": top, "cell": cell, "rows": first.shape[0], "columns": first.shape[1]}, "no_answer": NONE,
             "settings": json.loads(a.settings.read_text()) if a.settings else {}, "full_precision_file_sha256": digest(a.data), "layers": layers}
    (out / "label.json").write_text(json.dumps(label, indent=1) + "\n")
    print(out, sum(v["bytes"] for v in layers.values()), "bytes")


def save_base(a):
    """The base map, packed small. Overture drops old releases, so a map could not be redrawn from the source for long."""
    import base64, gzip, pickle
    out = HOME / a.name
    if out.exists():
        raise SystemExit(f"{out} exists; saved results are never changed, so pick a new name")
    out.mkdir(parents=True)
    layers = {}
    for f in sorted(a.data.glob("*.pkl")):
        rows = [{"class": r.get("class"), "subtype": r.get("subtype"), "name": (r.get("names") or {}).get("primary"),
                 "geometry": base64.b64encode(r["geometry"]).decode()} for r in pickle.load(open(f, "rb"))] if f.stem not in a.skip else None
        if rows is None:
            continue
        g = out / f"{f.stem}.json.gz"
        g.write_bytes(gzip.compress(json.dumps(rows, separators=(",", ":")).encode(), 9, mtime=0))
        layers[g.name] = {"unit": "WKB in longitude and latitude, base64", "rows": len(rows), "bytes": g.stat().st_size, "sha256": digest(g)}
    label = {"name": a.name, "kind": "base", "note": a.note, "sources": "Overture Maps 2026-12-16.0",
             "license": "ODbL 1.0. © OpenStreetMap contributors, Overture Maps Foundation; some buildings from Microsoft, some places from Esri Community Maps",
             "layers": layers}
    (out / "label.json").write_text(json.dumps(label, indent=1) + "\n")
    print(out, sum(v["bytes"] for v in layers.values()), "bytes")


def load_base(folder, name):
    """Rows of one base layer, as src/poster_base.py would have given them."""
    import base64, gzip
    return [{"class": r["class"], "subtype": r["subtype"], "names": {"primary": r["name"]} if r["name"] else None, "geometry": base64.b64decode(r["geometry"])}
            for r in json.loads(gzip.decompress((Path(folder) / f"{name}.json.gz").read_bytes()))]


def load(folder):
    """A saved result in the form the posters draw from."""
    import rasterio
    folder = Path(folder)
    label = json.loads((folder / "label.json").read_text())
    for name, v in label["layers"].items():
        if digest(folder / name) != v["sha256"]:
            raise SystemExit(f"{folder / name} does not match its label")
    z = {"step": label["grid"]["cell"], "origin": np.array([label["grid"]["left"], label["grid"]["top"]])}
    for name, (key, factor, _) in KINDS[label["kind"]].items():
        if key in ("chance", "score", "share", "kind", "ground") or label["kind"] == "wide":
            v = rasterio.open(folder / f"{name}.tif").read(1)
            none, per = label["no_answer"], label["layers"][f"{name}.tif"].get("stored_per_unit", 1)      # the first results used whole percents
            z["hole"] = v == none
            z[key] = np.where(v == none, 0, v) if key in ("kind", "water") else np.where(v == none, np.nan, v / (factor * per))
    return z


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
    ap.add_argument("stage", choices=("save", "base", "check"))
    ap.add_argument("--name"); ap.add_argument("--kind", choices=KINDS); ap.add_argument("--data", type=Path)
    ap.add_argument("--code", help="the commit whose code made it"); ap.add_argument("--made", help="date of the run, YYYY-MM-DD")
    ap.add_argument("--note", default=""); ap.add_argument("--settings", type=Path, help="a json of fitted settings to keep in the label")
    ap.add_argument("--skip", nargs="*", default=(), help="base layers to leave out")
    a = ap.parse_args()
    if a.stage == "save":
        save(a)
    elif a.stage == "base":
        save_base(a)
    else:
        bad = check()
        print("\n".join(bad) or "all saved results match their labels")
        sys.exit(bool(bad))
