"""How much of the Capitol dome shows when bare trees are see-through, densest at the middle of the crown.

    python src/tree_views.py prep  --lidar <dir> --base <dir> --out <dir>   # cells, trees, fitted density
    python src/tree_views.py run   --out <dir> [--kappa mid|low|high]       # every ~6.6 ft, whole central area

Sources: USGS 3DEP WI_5County_B24 (UTM 16N, 0.5 m DEM and point cloud, flown April 2024, leaf-off);
buildings and lakes from src/poster_base.py.

Trees. A raised cell outside a building footprint with mostly multiple-return pulses is tree-like
(canopy.categories, unchanged). Tree-like cells are split into crowns; each crown's density falls off from its
centre as a Gaussian, exp(-d^2 / 2 (SIGMA R)^2), R the crown's equivalent radius, between crown base and top.
A sightline keeps exp(-sum density x length) of its light, so grazing an edge costs little, the middle a lot, and
several trees in a row add up. One cell at the centre is a solid trunk to half the tree's height.

Density comes from the survey: how often pulses got down through crowns. `low` counts a pulse as through if it
reached the ground at all, `high` only if it touched nothing on the way; `mid` is their geometric mean. This is a
vertical laser measure used for a sideways human view. It is an assumption, not checked against any photograph.
"""
import argparse, ctypes, json, math, pickle, subprocess, sys, tempfile, time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
FT = 1200 / 3937
CELL = 0.5
EYE = 5.25 * FT
CURV = 0.85714 / (2 * 6378137.0)
TARGET_7599 = (821170.33, 482830.98)
AXIS_7599 = (821168.98, 482832.6)
AREA_7599 = (814500.0, 474750.0, 825750.0, 486000.0)
BANDS = [(z0 * FT, z1 * FT, r * FT) for z0, z1, r in     # config/landmark_extent.toml, statue to drum
         [(1192.2, 1300, 7.5), (1158, 1192.2, 14), (1118, 1158, 50), (1078, 1118, 56), (1022, 1078, 68)]]
SIGMA = 1.0          # gentler than 0.5: measured density per metre is nearly flat (see trees.json rings)
STRIDE = 4


def utm():
    from pyproj import Transformer
    return Transformer.from_crs(7599, 6345, always_xy=True).transform


def tile_stats(args):
    """Per-cell return statistics of one 1 km tile."""
    laz, tif, out = args
    import laspy, rasterio
    if out.exists():
        return
    with rasterio.open(tif) as d:
        dem, tr = d.read(1).astype(np.float32), d.transform
        dem[dem < -1000] = np.nan
    h, w = dem.shape
    n = h * w
    top = np.full(n, -np.inf, np.float32)
    base = np.full(n, np.inf, np.float32)
    cnt = {k: np.zeros(n, np.int32) for k in ("raised", "multi", "ground", "pulses", "reach", "clean")}
    with laspy.open(laz) as f:
        for p in f.chunk_iterator(4_000_000):
            cls = np.asarray(p.classification)
            ok = ~np.asarray(p.withheld).astype(bool) & ~np.isin(cls, (7, 18))
            c = np.floor((np.asarray(p.x) - tr.c) / CELL).astype(np.int64)
            r = np.floor((tr.f - np.asarray(p.y)) / CELL).astype(np.int64)
            ok &= (r >= 0) & (c >= 0) & (r < h) & (c < w)
            i, z, cls = (r * w + c)[ok], np.asarray(p.z)[ok].astype(np.float32), cls[ok]
            rn, nr = np.asarray(p.return_number)[ok], np.asarray(p.number_of_returns)[ok]
            hag = z - dem.reshape(-1)[i]
            np.maximum.at(top, i, z)
            low = hag <= 1.0 * FT
            obst = ~low & ~np.isin(cls, (2, 9, 20))
            np.minimum.at(base, i[obst], hag[obst])
            for k, m in (("raised", hag > 3 * FT), ("multi", (hag > 3 * FT) & (nr > 1)), ("ground", low), ("pulses", rn == nr),
                         ("reach", (rn == nr) & low), ("clean", (nr == 1) & low)):
                cnt[k] += np.bincount(i[m], minlength=n).astype(np.int32)
    np.savez(out, dem=dem, top=top.reshape(h, w), base=base.reshape(h, w), origin=(tr.c, tr.f),
             **{k: np.minimum(v, 65535).astype(np.uint16).reshape(h, w) for k, v in cnt.items()})


def assemble(tiles, x0, y1, H, W):
    """Tile statistics laid into one grid; cells no tile covers keep the empty value."""
    g = {}
    for t in tiles:
        z = np.load(t)
        ox, oy = z["origin"]
        for k in z.files:
            if k == "origin":
                continue
            s = z[k]
            G = g.setdefault(k, np.full((H, W), {"top": -np.inf, "base": np.inf, "dem": np.nan}.get(k, 0), s.dtype))
            c0, r0 = round((ox - x0) / CELL), round((y1 - oy) / CELL)
            rs, re, cs, ce = max(r0, 0), min(r0 + s.shape[0], H), max(c0, 0), min(c0 + s.shape[1], W)
            if rs < re and cs < ce:
                G[rs:re, cs:ce] = s[rs - r0:re - r0, cs - c0:ce - c0]
    return g


def layers(g, dem, foot, mask, water):
    """Sort every cell into tree or solid, split the trees into crowns, and give each crown its bell-curve density."""
    import canopy as C, surface as SF
    from scipy import ndimage as ndi
    from skimage.feature import peak_local_max
    from skimage.segmentation import watershed
    H, W = dem.shape
    top = np.where(np.isfinite(g["top"]), g["top"], np.nan).astype(np.float32)
    hag = top - dem
    base = np.where(np.isfinite(g["base"]), g["base"], np.nan)
    b3, sup = C.crown_base({"base": base / FT, "n_ground": g["ground"], "n_obst": g["raised"]}, 3)
    cat = C.categories(hag / FT, g["raised"], g["multi"], np.isnan(top), foot, sup)
    tree = np.isin(cat, (C.C_VEG_SUP, C.C_VEG_UNSUP)) & ~mask
    solid, _, _ = SF.gap_bounds(top, dem, water, grow=40, unbounded=1e4)
    hard, _, _ = SF.gap_bounds(np.where(tree, dem, top), dem, water, grow=40, unbounded=1e4)
    solid = np.maximum(solid, hard)
    tree |= ~mask & np.isnan(top) & (solid - hard > 6 * FT)       # gaps whose height came from a neighbouring tree
    hard = np.where(tree, np.where(np.isnan(top), hard, dem), solid).astype(np.float32)

    chm = np.where(tree, solid - dem, 0)
    sm = ndi.gaussian_filter(chm, 2)
    pk = peak_local_max(sm, min_distance=5, threshold_abs=3.0, labels=ndi.label(tree)[0].astype(np.int32), exclude_border=False)
    mk = np.zeros((H, W), np.int32)
    mk[tuple(pk.T)] = np.arange(1, len(pk) + 1)
    lab = watershed(-sm, mk, mask=tree)
    r, c = np.nonzero(lab)
    L = lab[r, c]
    wt = chm[r, c]
    N = lab.max() + 1
    area = np.bincount(L, minlength=N) * CELL ** 2
    sw = np.maximum(np.bincount(L, wt, N), 1e-9)
    cy, cx = np.bincount(L, wt * r, N) / sw, np.bincount(L, wt * c, N) / sw
    R = np.sqrt(area / math.pi)
    u = np.full((H, W), 1.0, np.float32)            # distance from the crown centre / crown radius
    u[r, c] = np.hypot(r - cy[L], c - cx[L]) * CELL / np.maximum(R[L], CELL)
    print(f"crowns {N - 1}, median radius {np.median(R[1:]) / FT:.0f} ft; tree-like share {tree.mean():.3f}", flush=True)
    clear = np.where(sup, np.nan_to_num(b3) * FT, 0)
    gauss = np.exp(-u ** 2 / (2 * SIGMA ** 2))
    trunk = np.zeros((H, W), bool)
    ok = np.flatnonzero((np.arange(N) > 0) & (R > 1.5))
    tr_, tc_ = np.round(cy[ok]).astype(int), np.round(cx[ok]).astype(int)
    trunk[tr_, tc_] = True
    trunk &= tree
    hard[trunk] = np.maximum(hard, dem + .5 * chm)[trunk]
    return dict(tree=tree, cat=cat, sup=sup, lab=lab, R=R, N=N, chm=chm, clear=clear, gauss=gauss, u=u, hard=hard, solid=solid)


def prep(a):
    import canopy as C
    import shapely
    from pyproj import Transformer
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    from scipy import ndimage as ndi

    a.out.mkdir(parents=True, exist_ok=True)
    jobs = []
    for laz in sorted(a.lidar.glob("*.laz")):
        sq = laz.stem.rsplit("_", 1)[1]
        jobs.append((laz, next(a.lidar.glob(f"USGS_OPR_*_{sq}.tif")), a.out / f"tile_{sq}.npz"))
    with get_context("spawn").Pool(4) as pool:
        pool.map(tile_stats, jobs, chunksize=1)

    f = utm()
    xs, ys = zip(*(f(x, y) for x in AREA_7599[::2] for y in AREA_7599[1::2]))
    x0, y1 = math.floor(min(xs)) - 10.0, math.ceil(max(ys)) + 10.0
    W, H = int((max(xs) + 10 - x0) / CELL), int((y1 - min(ys) + 10) / CELL)
    g = assemble([t for *_, t in jobs], x0, y1, H, W)
    dem = g["dem"]
    print("grid", H, W, "cells without ground", int(np.isnan(dem).sum()), flush=True)
    if np.isnan(dem).any():
        dem = dem[tuple(ndi.distance_transform_edt(np.isnan(dem), return_distances=False, return_indices=True))]
    tr = from_origin(x0, y1, CELL, CELL)
    ll = Transformer.from_crs(4326, 6345, always_xy=True).transform
    geo = lambda n, keep=lambda r: True: [shapely.transform(shapely.force_2d(shapely.from_wkb(r["geometry"])), lambda c: np.column_stack(ll(c[:, 0], c[:, 1])))
                                         for r in pickle.load(open(a.base / f"{n}.pkl", "rb")) if keep(r)]
    burn = lambda gs: rasterize([(q, 1) for q in gs], (H, W), transform=tr, dtype="uint8").astype(bool)
    bl = [q for q in geo("buildings") if q.geom_type.endswith("Polygon")]
    tx, ty = f(*TARGET_7599)
    cap = [q for q in bl if q.contains(shapely.Point(tx, ty))]
    grow = lambda m: ndi.binary_dilation(m, np.ones((3, 3)))
    mask, foot = grow(burn(cap)), grow(burn(bl))
    water = burn([q for q in geo("water", lambda r: r["class"] in ("lake", "lagoon", "river", "pond", "bay")) if q.geom_type.endswith("Polygon")])

    q = layers(g, dem, foot, mask, water)
    tree, cat, sup, lab, R, N, chm, clear, gauss, u, hard, solid = (q[k] for k in "tree cat sup lab R N chm clear gauss u hard solid".split())

    # density from the survey, in rings about the crown centre
    big = tree & (cat == C.C_VEG_SUP) | tree & (cat == C.C_VEG_UNSUP)
    big &= (lab > 0) & (R[lab] > 1.5) & (R[lab] < 8) & (chm > 5)
    rings, fit = [], {}
    for lo, hi in [(0, .25), (.25, .5), (.5, .75), (.75, 1), (1, 1.25), (1.25, 1.6)]:
        m = big & (u >= lo) & (u < hi)
        p = g["pulses"][m].sum()
        rings.append({"from": lo, "to": hi, "cells": int(m.sum()), "pulses": int(p), "reached_ground": float(g["reach"][m].sum() / p),
                      "touched_nothing": float(g["clean"][m].sum() / p), "thickness_m": float((chm - clear)[m].mean())})
    path = gauss * np.maximum(chm - clear, 0)
    for name, k in (("low", "reach"), ("high", "clean")):
        want, P = g[k][big].sum() / g["pulses"][big].sum(), g["pulses"][big].astype(float)
        lo, hi = 1e-4, 20.0
        for _ in range(50):
            mid = math.sqrt(lo * hi)
            lo, hi = (mid, hi) if (np.exp(-mid * path[big]) * P).sum() / P.sum() > want else (lo, mid)
        fit[name] = mid
    fit["mid"] = math.sqrt(fit["low"] * fit["high"])
    np.savez(a.out / "scene.npz", dem=dem.astype(np.float32), hard=hard, solid=solid.astype(np.float32), density=np.where(tree, gauss, 0).astype(np.float32),
             base=(dem + clear).astype(np.float32), mask=mask, water=water, tree=tree, foot=foot, origin=(x0, y1))
    info = {"rings": rings, "kappa_per_m": fit, "crowns": int(N - 1), "sigma": SIGMA, "tree_share": float(tree.mean())}
    (a.out / "trees.json").write_text(json.dumps(info, indent=1))
    print(json.dumps(info, indent=1))


_S = {}


def lib():
    so = Path(tempfile.gettempdir()) / f"tree_views_{int(Path(__file__).with_suffix('.c').stat().st_mtime)}.so"
    if not so.exists():
        subprocess.run(["gcc", "-O3", "-march=native", "-ffast-math", "-fno-finite-math-only", "-shared", "-fPIC", "-o", so, Path(__file__).with_suffix(".c"), "-lm"], check=True)
    return ctypes.CDLL(str(so))


BLOCKS = (7, 5, 3)          # squares of 64, 16 and 4 m, in powers of two cells


def add_blocks(s, levels=BLOCKS):
    """Coarse maps of the highest thing in each square, so sightlines can jump over empty stretches."""
    top = np.maximum(s["solid"], s["hard"])
    if "vtop" in s:
        top = np.maximum(top, s["vtop"])
    top, gnd = (np.where(s["mask"] > 0, 1e9, v).astype(np.float32) for v in (top, s["dem"]))
    H, W = top.shape
    out, sh = [], 0
    for b in sorted(levels):
        n = 1 << (b - sh)
        h, w = -(-top.shape[0] // n), -(-top.shape[1] // n)
        pad = lambda a: np.pad(a, ((0, h * n - a.shape[0]), (0, w * n - a.shape[1])), constant_values=-1e9)
        top, gnd = (np.ascontiguousarray(pad(a).reshape(h, n, w, n).max((1, 3))) for a in (top, gnd))
        out.append((b, w, top, gnd))
        sh = b
    s["blocks"] = out[::-1]
    return s


def use_blocks(s):
    """Hand the coarse maps to the C code (none: walk every cell)."""
    b = s.get("blocks") or []
    n = len(b)
    I, F = ctypes.c_int64 * max(n, 1), ctypes.POINTER(ctypes.c_float) * max(n, 1)
    f = lambda a: a.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
    s["lib"].set_blocks(ctypes.c_int64(n), I(*(x[0] for x in b)), I(*(x[1] for x in b)), F(*(f(x[2]) for x in b)), F(*(f(x[3]) for x in b)))


def _chunk(ij):
    s = _S
    use_blocks(s)
    P = lambda v: v.ctypes.data_as(ctypes.c_void_p)
    r, c = ij[:, 0], ij[:, 1]
    x0, y1 = s["origin"]
    ox, oy = x0 + (c + .5) * CELL + 1e-4, y1 - (r + .5) * CELL - 1e-4
    ez = s["dem"][r, c].astype(float) + EYE
    out = np.zeros((len(r), 4))
    wd = np.zeros((len(r), 32)) if "vox" in s else None
    d, i = ctypes.c_double, ctypes.c_int64
    b = np.array(BANDS)
    s["lib"].views(i(len(r)), P(ox), P(oy), P(ez), i(s["dem"].shape[0]), i(s["dem"].shape[1]), d(x0), d(y1), d(CELL), P(s["dem"]), P(s["hard"]),
                   P(s["solid"]), P(s["kappa"]), P(s["base"]), P(s["mask"]), d(s["axis"][0]), d(s["axis"][1]), i(len(b)), P(b), d(s["res"]), d(CURV), P(out),
                   *((P(s["vox"]), P(s["occ"]), i(s["occ"].shape[1]), d(s["dz"]), P(s["vtop"]), P(s["factor"]), P(wd)) if "vox" in s else
                     (None, None, i(0), d(1), None, None, None)))
    return out if wd is None else np.hstack([out, wd])


def load_scene(out, kappa, res):
    z = np.load(out / "scene.npz")
    _S.update({k: z[k] for k in z.files})
    k = json.loads((out / "trees.json").read_text())["kappa_per_m"][kappa]
    _S.update(kappa=(_S["density"] * k).astype(np.float32), mask=_S["mask"].astype(np.uint8), axis=utm()(*AXIS_7599), res=res, lib=lib())
    _S.pop("blocks", None)
    return add_blocks(_S)


def run(a):
    s = load_scene(a.out, a.kappa, a.res)
    H, W = s["dem"].shape
    rr, cc = np.meshgrid(np.arange(a.stride // 2, H, a.stride), np.arange(a.stride // 2, W, a.stride), indexing="ij")
    inside = (s["hard"] - s["dem"])[rr, cc] > EYE
    ok = ~inside & (s["mask"][rr, cc] == 0)
    ij = np.column_stack([rr[ok], cc[ok]])
    t = time.time()
    order = np.random.default_rng(1).permutation(len(ij))      # even work per chunk
    parts = np.array_split(order, max(4, len(ij) // 2000))
    with get_context("fork").Pool(4) as pool:
        res = []
        for n, o in enumerate(pool.imap(_chunk, (ij[p] for p in parts))):
            res.append(o)
            if n % 200 == 0:
                print(n, "/", len(parts), round(time.time() - t), "s", flush=True)
    flat = np.empty((len(ij), 4), np.float32)
    flat[np.concatenate(parts)] = np.concatenate(res)
    v = np.full((*rr.shape, 4), np.nan, np.float32)
    v[ok] = flat
    solid_inside = (s["solid"] - s["dem"])[rr, cc] > EYE
    np.savez_compressed(a.out / f"views_{a.kappa}.npz", views=v, inside=inside, solid_inside=solid_inside, water=s["water"][rr, cc],
                        capitol=s["mask"][rr, cc] > 0, origin=s["origin"], step=CELL * a.stride, first=a.stride // 2)
    print("done", len(ij), "observers", round(time.time() - t), "s")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=("prep", "run"))
    ap.add_argument("--lidar", type=Path)
    ap.add_argument("--base", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--kappa", choices=("low", "mid", "high"), default="mid")
    ap.add_argument("--res", type=float, default=0.9, help="ray spacing at the dome, metres")
    ap.add_argument("--stride", type=int, default=STRIDE)
    a = ap.parse_args()
    {"prep": prep, "run": run}[a.stage](a)


if __name__ == "__main__":
    main()
