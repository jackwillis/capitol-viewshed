"""Add trees, buildings and other objects to the wide map, in narrow strips that fan out from the dome.

    python src/wide_trees.py prep --lidar <dir> --base <wide base> --tree <tree_views out> --out <dir>      # one 1 km square at a time
    python src/wide_trees.py run  --out <dir> --tree <tree_views out> --az 300 335

A wide area at half-metre detail does not fit in memory, and coarser cells lose real views (1 m cells lose about one in six to ten).
Every sightline runs toward the dome, so a strip a few degrees wide holds everything its spots need. Each strip is turned to lie along
the grid and run by the same engine as the central map, and then dropped. Memory stays the same however wide the map gets.

Trees thin the view as in tree_views.py, with the density fitted downtown. Other objects are not given odds here; they are all solid in
one run and all gone in another. The four runs are kind or harsh in the same way as shaky.py.
"""
import argparse, json, math, pickle, re, sys, time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tree_views as T

C, EDGE = T.CELL, 30.0
WIDE, BACK, NEAR, FAR = 5.0, 60.0, 250.0, 8 * 1609.344         # degrees per strip; metres
SPACE = 10.0                                                   # metres between tested spots
KEEP = ("dem", "hard", "solid", "density", "base")
#        name            tree factor, other objects there?
RUNS = {"objects solid": (1, True), "objects gone": (1, False), "kindest": (.5, False), "harshest": (3, True)}
_G = {}


def corner(name):
    m = re.search(r"16T[BC]N(\d{3})(\d{3})", name)
    return int(m[1]) * 1000.0, 4e6 + int(m[2]) * 1000 + 1000       # left, top


def _square(job):
    """One 1 km square with a margin from its neighbours, sorted into ground, solid and tree."""
    laz, lidar, out = job
    import shapely
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    from scipy import ndimage as ndi
    sq = laz.stem.rsplit("_", 1)[1]
    f = out / f"square_{sq}.npz"
    if f.exists():
        return sq
    x0, y1 = corner(sq)
    x0, y1, n = x0 - EDGE, y1 + EDGE, round((1000 + 2 * EDGE) / C)
    near = [t for t in out.glob("tile_*.npz") if max(abs(a - b) for a, b in zip(corner(t.stem), corner(sq))) < 1500]
    g = T.assemble(near, x0, y1, n, n)
    dem = g["dem"]
    if np.isnan(dem).any():
        dem = dem[tuple(ndi.distance_transform_edt(np.isnan(dem), return_distances=False, return_indices=True))]
    area = shapely.box(x0, y1 - n * C, x0 + n * C, y1)
    def burn(k):
        q = [_G[k][i] for i in _G[k + "_at"].query(area)]
        return rasterize([(p, 1) for p in q], (n, n), transform=from_origin(x0, y1, C, C), dtype="uint8").astype(bool) if q else np.zeros((n, n), bool)
    grow = lambda m: ndi.binary_dilation(m, np.ones((3, 3)))
    mask, foot, water = grow(burn("capitol")), grow(burn("buildings")), burn("water")
    q = T.layers(g, dem, foot, mask, water)
    e = round(EDGE / C)
    cut = lambda a, t=np.float32: a[e:-e, e:-e].astype(t)
    np.savez(f, dem=cut(dem), hard=cut(q["hard"]), solid=cut(q["solid"]), density=cut(np.where(q["tree"], q["gauss"], 0)), base=cut(dem + q["clear"]),
             mask=cut(mask, bool), foot=cut(foot, bool), water=cut(water, bool))
    return sq


def prep(a):
    import shapely
    from pyproj import Transformer
    a.out.mkdir(parents=True, exist_ok=True)
    laz = sorted(a.lidar.glob("*.laz"))
    jobs = [(f, next(a.lidar.glob(f"USGS_OPR_*_{f.stem.rsplit('_', 1)[1]}.tif")), a.out / f"tile_{f.stem.rsplit('_', 1)[1]}.npz") for f in laz]
    t = time.time()
    with get_context("spawn").Pool(4) as pool:
        pool.map(T.tile_stats, jobs, chunksize=1)
    print("statistics", round(time.time() - t), "s", flush=True)
    ll = Transformer.from_crs(4326, 6345, always_xy=True).transform
    def geo(n, keep=lambda r: True):
        g = [shapely.transform(shapely.force_2d(shapely.from_wkb(r["geometry"])), lambda c: np.column_stack(ll(c[:, 0], c[:, 1])))
             for r in pickle.load(open(a.base / f"{n}.pkl", "rb")) if keep(r)]
        return [q for q in g if q.geom_type.endswith("Polygon")]
    _G["buildings"] = geo("buildings")
    _G["water"] = geo("water", lambda r: r["class"] in ("lake", "lagoon", "river", "pond", "bay"))
    tip = shapely.Point(*T.utm()(*T.TARGET_7599))
    _G["capitol"] = [q for q in _G["buildings"] if q.contains(tip)]
    for k in ("buildings", "water", "capitol"):
        _G[k + "_at"] = shapely.STRtree(_G[k])
    with get_context("fork").Pool(4) as pool:
        for n, sq in enumerate(pool.imap_unordered(_square, [(f, a.lidar, a.out) for f in laz]), 1):
            print(n, "/", len(laz), sq, round(time.time() - t), "s", flush=True)


def frame(az):
    """Along-strip and across-strip directions (UTM) for a strip centred on compass direction az."""
    q = math.radians(az)
    return np.array([math.sin(q), math.cos(q)]), np.array([-math.cos(q), math.sin(q)])


def strip(out, az, width, far, floor):
    """The scene along one direction: columns run outward from the dome, rows across. floor(x, y): ground where no square is stored."""
    axis = np.array(T.utm()(*T.AXIS_7599))
    u, v = frame(az)
    half = far * math.tan(math.radians(width / 2)) + 40
    W, H = round((far + BACK + 20) / C), round(2 * half / C)
    files = {corner(f.stem): f for f in out.glob("square_*.npz")}
    s = {k: np.zeros((H, W), np.float32) for k in KEEP}
    s.update({k: np.zeros((H, W), bool) for k in ("mask", "foot", "water")})
    at = np.arange(W) * C + C / 2 - BACK
    up = half - np.arange(H) * C - C / 2
    got = np.zeros((H, W), bool)
    for (left, top), f in files.items():
        p = np.array([[left + i - axis[0], top - j - axis[1]] for i in (0, 1000) for j in (0, 1000)])
        a, b = p @ u, p @ v
        c0, c1 = np.searchsorted(at, [a.min(), a.max()])
        r0, r1 = np.searchsorted(-up, [-b.max(), -b.min()])
        if c0 >= c1 or r0 >= r1:
            continue
        x = axis[0] + at[c0:c1] * u[0] + up[r0:r1, None] * v[0]
        y = axis[1] + at[c0:c1] * u[1] + up[r0:r1, None] * v[1]
        c, r = np.floor((x - left) / C).astype(np.int32), np.floor((top - y) / C).astype(np.int32)
        m = (c >= 0) & (r >= 0) & (c < 1000 / C) & (r < 1000 / C)
        if not m.any():
            continue
        z = np.load(f)
        for k in s:
            s[k][r0:r1, c0:c1][m] = z[k][r[m], c[m]]
        got[r0:r1, c0:c1] |= m
    for rows in np.array_split(np.arange(H), max(1, H // 200)):
        m = ~got[rows]
        if m.any():
            x, y = axis[0] + at * u[0] + up[rows, None] * v[0], axis[1] + at * u[1] + up[rows, None] * v[1]
            z = floor(x[m], y[m]).astype(np.float32)
            for k in ("dem", "hard", "solid", "base"):
                q = s[k][rows]; q[m] = z; s[k][rows] = q
            q = s["water"][rows]; q[m] = True; s["water"][rows] = q
    s["origin"] = np.array([-BACK, half])
    return s


def ready(s, kappa, run, res=.9):
    """The scene as the engine wants it, for one of RUNS."""
    factor, objects = RUNS[run]
    q = {k: s[k] for k in ("dem", "hard", "solid", "base")}
    if not objects:
        m = (s["hard"] > s["dem"] + .3) & ~s["foot"] & ~s["mask"] & (s["density"] == 0)
        q["hard"], q["solid"] = (np.where(m, s["dem"], s[k]).astype(np.float32) for k in ("hard", "solid"))
    return dict(q, kappa=(s["density"] * kappa * factor).astype(np.float32), mask=s["mask"].astype(np.uint8), origin=s["origin"], axis=(0.0, 0.0),
                res=res, lib=T.lib())


def spots(az, width, far, near=NEAR):
    """Tested spots of a strip on a fixed UTM lattice: lattice column and row, and the strip's row and column."""
    axis = np.array(T.utm()(*T.AXIS_7599))
    u, v = frame(az)
    lo, hi = np.floor((axis - far) / SPACE), np.ceil((axis + far) / SPACE)
    i, j = np.meshgrid(np.arange(lo[0], hi[0]), np.arange(lo[1], hi[1]))
    p = np.stack([(i + .5) * SPACE, (j + .5) * SPACE], -1) - axis
    d = np.hypot(p[..., 0], p[..., 1])
    off = (np.degrees(np.arctan2(p[..., 0], p[..., 1])) - az + 180) % 360 - 180
    m = (d > near) & (d < far) & (off >= -width / 2) & (off < width / 2)
    half = far * math.tan(math.radians(width / 2)) + 40
    a, b = p[m] @ u, p[m] @ v
    return i[m].astype(int), j[m].astype(int), np.column_stack([((half - b) / C).astype(int), ((a + BACK) / C).astype(int)]), d[m]


def look(s, kappa, ij, pool=4):
    """Share of the dome that shows from each spot, in every run."""
    out = {}
    for run in RUNS:
        T._S.clear()
        T._S.update(ready(s, kappa, run))
        T.add_blocks(T._S)
        with get_context("fork").Pool(pool) as p:
            w = np.concatenate(p.map(T._chunk, np.array_split(ij, max(1, len(ij) // 500))))
        out[run] = np.where(w[:, 0] > 0, w[:, 2] / np.maximum(w[:, 0], 1e-9), 0).astype(np.float32)
    return out


def run(a):
    import wide_ground as G
    from pyproj import Transformer
    at, ll = G.ground(), Transformer.from_crs(6345, 4326, always_xy=True)
    floor = lambda x, y: at(*ll.transform(x, y))
    kappa = json.loads((a.tree / "trees.json").read_text())["kappa_per_m"]["mid"]
    keep, t = [], time.time()
    for az in np.arange(a.az[0] + WIDE / 2, a.az[1], WIDE):
        s = strip(a.out, az, WIDE, a.far, floor)
        i, j, ij, d = spots(az, WIDE, a.far)
        r, c = ij.T
        ok = (s["hard"] - s["dem"])[r, c] <= T.EYE
        t1 = time.time()
        v = look(s, kappa, ij[ok])
        keep.append({"i": i[ok], "j": j[ok], "miles": d[ok] / 1609.344, "water": s["water"][r, c][ok], **{k.replace(" ", "_"): q for k, q in v.items()}})
        print(f"{az:.1f} degrees: {ok.sum()} spots, {t1 - t:.0f} s in, views {time.time() - t1:.0f} s", flush=True)
    k = {n: np.concatenate([q[n] for q in keep]) for n in keep[0]}
    np.savez_compressed(a.out / "wide.npz", space=SPACE, az=a.az, **k)
    land = ~k["water"]
    print(len(land), "spots,", int(land.sum()), "on land,", round(time.time() - t), "s")
    print("land, miles   objects solid  objects gone  kindest (1%)  harshest (20%)")
    for lo, hi in ((0, 2), (2, 4), (4, 6), (6, 8)):
        m = land & (k["miles"] >= lo) & (k["miles"] < hi)
        if m.any():
            print(f"{lo}-{hi} ({m.sum()})", *(f"{100 * (k[n][m] >= e).mean():12.1f}" for n, e in (("objects_solid", .05), ("objects_gone", .05), ("kindest", .01), ("harshest", .2))))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=("prep", "run"))
    ap.add_argument("--lidar", type=Path)
    ap.add_argument("--base", type=Path)
    ap.add_argument("--tree", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--az", type=float, nargs=2, default=(0, 360))
    ap.add_argument("--far", type=float, default=FAR)
    a = ap.parse_args()
    {"prep": prep, "run": run}[a.stage](a)
