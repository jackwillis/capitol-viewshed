"""Pack the 3D city model that tree_views.py builds into ordinary GeoTIFFs, without losing anything, and unpack it again.

    python src/pack_model.py pack   --model <tree dir> --out downtown-model-1.zip
    python src/pack_model.py unpack --zip downtown-model-1.zip --model <tree dir>     # scene.npz and objects.npz, ready to use

The zip holds one GeoTIFF per grid (opens in QGIS), the few small tables as .npy, and label.json with a fingerprint of every array.
pack unpacks its own work and compares every value before it says it is done.
"""
import argparse, hashlib, io, json, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

CELL = .5


def mark(v):
    return hashlib.sha256(np.ascontiguousarray(v).tobytes()).hexdigest()


def to_tif(v, origin):
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin
    q = v.astype(np.uint8) if v.dtype == bool else v
    with MemoryFile() as m:
        with m.open(driver="GTiff", height=q.shape[0], width=q.shape[1], count=1, dtype=q.dtype, crs="EPSG:6345", transform=from_origin(*origin, CELL, CELL),
                    compress="zstd", zstd_level=15, predictor=3 if q.dtype.kind == "f" else 2, tiled=True) as d:
            d.write(q, 1)
        return m.read()


def read(z, name, like):
    from rasterio.io import MemoryFile
    if name.endswith(".npy"):
        return np.load(io.BytesIO(z.read(name)))
    with MemoryFile(z.read(name)) as m, m.open() as d:
        return d.read(1).astype(like)


def pack(a):
    jobs, origin, label = [], None, {"what": "3D model of downtown Madison, 0.5 m cells: ground, things the laser hit, tree density, single trees and buildings",
        "sources": "USGS 3DEP WI_5County_B24 (April 2024), public domain; building and water outlines from Overture Maps 2026-12-16.0, ODbL 1.0, "
                   "© OpenStreetMap contributors, Overture Maps Foundation", "crs": "EPSG:6345, metres", "arrays": {}}
    for f in ("scene", "objects"):
        z = np.load(a.model / f"{f}.npz")
        if f == "scene":
            origin, shape = tuple(float(v) for v in z["origin"]), z["dem"].shape
        jobs += [(f, k, z[k]) for k in z.files]
    def one(j):
        f, k, v = j
        if v.shape == shape:
            return f"{f}/{k}.tif", v, to_tif(v, origin)
        b = io.BytesIO(); np.save(b, v)
        return f"{f}/{k}.npy", v, b.getvalue()
    with zipfile.ZipFile(a.out, "w", zipfile.ZIP_DEFLATED) as z, ThreadPoolExecutor(4) as ex:
        for name, v, data in ex.map(one, jobs):
            z.writestr(name, data, zipfile.ZIP_STORED if name.endswith(".tif") else zipfile.ZIP_DEFLATED)
            label["arrays"][name] = {"dtype": str(v.dtype), "shape": list(v.shape), "sha256": mark(v)}
            print(name, f"{v.nbytes / 1e6:.0f} MB, {len(data) / 1e6:.0f} packed", flush=True)
        z.writestr("label.json", json.dumps(label, indent=1))
    del jobs
    for _ in arrays(a.out):
        pass
    print("read back and compared, all the same:", a.out.stat().st_size, "bytes", hashlib.sha256(a.out.read_bytes()).hexdigest())


def arrays(f):
    with zipfile.ZipFile(f) as z:
        for name, v in json.loads(z.read("label.json"))["arrays"].items():
            got = read(z, name, v["dtype"])
            if mark(got) != v["sha256"] or list(got.shape) != v["shape"]:
                raise SystemExit(f"{name} does not match its label")
            yield name, got


def unpack(a):
    a.model.mkdir(parents=True, exist_ok=True)
    out = {"scene": {}, "objects": {}}
    for name, v in arrays(a.zip):
        f, k = name.rsplit(".", 1)[0].split("/")
        out[f][k] = v
    for f, v in out.items():
        if (a.model / f"{f}.npz").exists():
            raise SystemExit(f"{f}.npz is already there")
        np.savez(a.model / f"{f}.npz", **v)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    q = s.add_parser("pack"); q.add_argument("--model", type=Path, required=True); q.add_argument("--out", type=Path, required=True); q.set_defaults(go=pack)
    q = s.add_parser("unpack"); q.add_argument("--zip", type=Path, required=True); q.add_argument("--model", type=Path, required=True); q.set_defaults(go=unpack)
    a = p.parse_args(); a.go(a)
