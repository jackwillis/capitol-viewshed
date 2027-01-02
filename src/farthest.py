"""How far away can the Capitol dome be seen? First by the hills alone, then with everything the laser scans found standing in the way.

    python src/farthest.py terrain --work <dir>                     # bare ground, 65 miles out in every direction
    python src/farthest.py search  --work <dir> --part quarter      # the farthest spots that stay clear with trees and buildings

terrain: the sweep of wide_ground.py on the USGS 1 arc-second (about 30 m) elevation model.

search: laser scans of whole counties are far too big to download, so this looks only where it must. It takes the spots the hills leave open,
farthest first. On each sightline it asks for the laser points where the line runs lowest over the ground, tightest place first, in squares of
about 220 m, and gives up on the spot at the first thing in the way. Squares are kept, so neighbours share them. Where the line is more than
45 m above the ground nothing is asked for. Everything the laser hit counts as solid, bare branches and wires included, so "clear" is strict.
The eye stands 5.25 ft above the laser's own ground. Points: the public USGS collection on AWS (Entwine Point Tiles).
"""
import argparse, io, json, math, os, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tree_views as T
import wide_ground as W

AXIS = (-89.38416584844734, 43.0746914330023)
MILE = 1609.344
NORTH, WEST, SIDE, PX = 45, -91, 10800, 1 / 3600                # the elevation array: 3 by 3 degrees
R = np.arange(20, 105000, 25.)
TURN = .02
PARTS = {"tip": 1, "quarter": 5, "half": 10, "all": 20}         # twentieths of the dome's height, from the top of the statue down to the drum
DEM = "https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/1/TIFF/current/{0}/USGS_1_{0}.tif"
EPT = "https://usgs-lidar-public.s3.amazonaws.com/"
SCANS = ("WI_12County_4_B22", "WI_12County_3_B22", "WI_StWide_3_Richland_2021", "WI_StWide_6_Juneau_2021", "WI_8County_Rock_2020",
         "WI_8County_Columbia_2020", "WI_8County_Sauk_2020", "WI_8County_Grant_2020", "WI_Jefferson_2019", "WI_Lafayette_2019", "WI_Adams_2019",
         "WI_FondduLac_2018", "WI_GreenLake_2018", "WI_DaneCo_2017")                                                          # newest first
SQUARE, CELL = 300.0, 2.0                                       # web mercator units: about 220 m and 1.5 m on the ground here
TALL = 45.0                                                     # nothing but a tower stands higher than this
SLACK = 2.0                                                     # the coarse ground may be this much too low for the eye at a good spot
EARTH = 6378137.0


def merc(lon, lat):
    return np.radians(lon) * EARTH, np.log(np.tan(np.pi / 4 + np.radians(lat) / 2)) * EARTH


def ray(az, r):
    from pyproj import Geod
    az, r = np.broadcast_arrays(az, r)
    lon, lat, _ = Geod(ellps="GRS80").fwd(np.full(r.size, AXIS[0]), np.full(r.size, AXIS[1]), az.ravel(), r.ravel())
    return np.reshape(lon, r.shape), np.reshape(lat, r.shape)


def ground(work):
    import rasterio, requests
    f = work / "dem.npy"
    if not f.exists():
        (work / "dem").mkdir(parents=True, exist_ok=True)
        g = np.full((SIDE, SIDE), np.nan, np.float32)
        for i, a in enumerate(("n45", "n44", "n43")):
            for j, b in enumerate(("w091", "w090", "w089")):
                t = work / "dem" / f"{a}{b}.tif"
                if not t.exists():
                    t.write_bytes(requests.get(DEM.format(a + b), timeout=300).content)
                with rasterio.open(t) as d:
                    o = round((d.width - 3600) / 2)
                    v = d.read(1)[o:o + 3600, o:o + 3600]
                g[i * 3600:i * 3600 + 3600, j * 3600:j * 3600 + 3600] = np.where(v > -1000, v, np.nan)
        np.save(f, g)
    return np.load(f, mmap_mode="r")


def heights(g, lon, lat):
    from scipy.ndimage import map_coordinates
    return map_coordinates(g, [(NORTH - lat) / PX - .5, (lon - WEST) / PX - .5], order=1).astype(np.float32)


def seen(z, lift=0.0):
    """Twentieths of the dome in view along rays, for an eye lifted this much above its usual height."""
    flat, out = z - T.CURV * R ** 2, np.zeros(z.shape, np.uint8)
    for top in W.LEVELS:
        over = np.maximum.accumulate((flat - top) / R, axis=1)
        out[:, 0] += 1
        out[:, 1:] += (flat[:, 1:] + T.EYE + lift - top) / R[1:] >= over[:, :-1]
    return out


def terrain(a):
    g, az = np.asarray(ground(a.work)), np.arange(0, 360, TURN)
    def part(q):
        z = heights(g, *ray(q[:, None], R[None]))
        return z, seen(z), seen(z, SLACK)
    with ThreadPoolExecutor(4) as ex:
        z, s, k = (np.concatenate(v) for v in zip(*ex.map(part, np.array_split(az, 120))))
    np.savez(a.work / "rays.npz", z=z, seen=s, maybe=k)
    for name, n in PARTS.items():
        i, j = np.nonzero(s >= n)
        b = j.argmax()
        lon, lat = ray(az[i[b]], R[j[b]])
        print(f"{name:8s} farthest {R[j[b]] / MILE:5.1f} miles, bearing {az[i[b]]:6.2f}, {float(lat):.5f}, {float(lon):.5f}, ground {z[i[b], j[b]] / .3048:.0f} ft")


class Scan:
    """One county's point cloud, read a node at a time."""
    def __init__(self, name, get):
        self.name, self.get, self.lock = name, get, threading.Lock()
        e = json.loads(get(f"{name}/ept.json"))
        self.b, self.box = e["bounds"], e["boundsConforming"]
        self.depth = math.ceil(math.log2((self.b[3] - self.b[0]) / e["span"] / 1.4))      # points about 1 m apart
        self.h, self.nodes = json.loads(get(f"{name}/ept-hierarchy/0-0-0-0.json")), {}

    def has(self, k):
        with self.lock:
            if self.h.get(k, 0) == -1:
                self.h.update(json.loads(self.get(f"{self.name}/ept-hierarchy/{k}.json")))
            return self.h.get(k, 0) > 0

    def read(self, k):
        import laspy
        with self.lock:
            if k in self.nodes:
                return self.nodes[k]
        p = laspy.read(io.BytesIO(self.get(f"{self.name}/ept-data/{k}.laz")))
        c = np.asarray(p.classification)
        ok = ~np.isin(c, (7, 18)) & (np.asarray(p.withheld) == 0)
        v = tuple(np.asarray(q)[ok] for q in (p.x, p.y, p.z)) + (c[ok],)
        if int(k.split("-")[0]) < self.depth - 1:               # only the shallow ones are shared by many squares
            with self.lock:
                self.nodes[k] = v
        return v

    def points(self, x0, y0):
        x1, y1 = x0 + SQUARE, y0 + SQUARE
        if x1 < self.box[0] or x0 > self.box[3] or y1 < self.box[1] or y0 > self.box[4]:
            return None
        todo, got = ["0-0-0-0"], []
        while todo:
            k = todo.pop()
            d, i, j, l = map(int, k.split("-"))
            w = (self.b[3] - self.b[0]) / 2 ** d
            u, v = self.b[0] + i * w, self.b[1] + j * w
            if u > x1 or u + w < x0 or v > y1 or v + w < y0 or not self.has(k):
                continue
            x, y, z, c = self.read(k)
            m = (x >= x0) & (x < x1) & (y >= y0) & (y < y1)
            got.append(np.array([x[m], y[m], z[m], c[m]]))
            if d < self.depth:
                todo += [f"{d + 1}-{2 * i + p}-{2 * j + q}-{2 * l + r}" for p in (0, 1) for q in (0, 1) for r in (0, 1)]
        return np.concatenate(got, 1) if got else None


class Surface:
    """Laser surface in squares, fetched when first asked for."""
    def __init__(self, work, g, names=SCANS):
        import requests
        self.local, self.bytes, self.asked, self.g = threading.local(), 0, 0, g
        self.dir = work / "squares"; self.dir.mkdir(exist_ok=True)
        self.locks, self.guard, self.kept = {}, threading.Lock(), {}
        def get(path):
            if not hasattr(self.local, "s"):
                self.local.s = requests.Session()
            for n in range(6):
                try:
                    r = self.local.s.get(EPT + path, timeout=60)
                    if r.status_code == 200:
                        self.bytes += len(r.content)
                        return r.content
                except requests.RequestException:
                    pass
                time.sleep(2 ** n)
            raise SystemExit(f"could not fetch {path}")
        with ThreadPoolExecutor(6) as ex:
            self.scans = list(ex.map(lambda n: Scan(n, get), names))

    def square(self, i, j):
        """(top of everything, laser ground), metres, NaN where the laser says nothing; rows run north."""
        with self.guard:
            lock = self.locks.setdefault((i, j), threading.Lock())
        with lock:
            if (i, j) in self.kept:
                return self.kept[i, j]
            f = self.dir / f"{i}_{j}.npz"
            if f.exists():
                q = np.load(f); v = q["top"], q["low"]
            else:
                v = self.build(i, j)
                part = f.with_suffix(f".{os.getpid()}.part")   # several searches may share the folder
                with open(part, "wb") as h:
                    np.savez_compressed(h, top=v[0], low=v[1])
                part.replace(f)
            self.kept[i, j] = v
            return v

    def build(self, i, j):
        self.asked += 1
        n, x0, y0 = round(SQUARE / CELL), i * SQUARE, j * SQUARE
        top, low = np.full((n, n), -np.inf, np.float32), np.full((n, n), np.inf, np.float32)
        lat = math.degrees(2 * math.atan(math.exp((y0 + SQUARE / 2) / EARTH)) - math.pi / 2)
        here = float(heights(self.g, np.array([math.degrees((x0 + SQUARE / 2) / EARTH)]), np.array([lat]))[0])
        for s in self.scans:
            p = s.points(x0, y0)
            if p is None or p.shape[1] < 200:
                continue
            x, y, z, c = p
            z = z * .3048 if np.median(z[c == 2] if (c == 2).any() else z) > 2 * here else z                 # some are in feet
            r, k = ((y - y0) / CELL).astype(int), ((x - x0) / CELL).astype(int)
            a, b = np.full((n, n), -np.inf, np.float32), np.full((n, n), np.inf, np.float32)
            np.maximum.at(a, (r, k), z)
            m = np.isin(c, (2, 8, 9)); np.minimum.at(b, (r[m], k[m]), z[m])
            gap = ~np.isfinite(top) & np.isfinite(a)
            top[gap], low[gap] = a[gap], b[gap]
            if np.isfinite(top).mean() > .5:
                break
        return np.where(np.isfinite(top), top, np.nan), np.where(np.isfinite(low), low, np.nan)

    def along(self, x, y, low=False):
        i, j = np.floor(x / SQUARE).astype(int), np.floor(y / SQUARE).astype(int)
        out = np.full(len(x), np.nan, np.float32)
        for a, b in set(zip(i.tolist(), j.tolist())):
            m = (i == a) & (j == b)
            out[m] = self.square(a, b)[1 if low else 0][((y[m] - b * SQUARE) / CELL).astype(int), ((x[m] - a * SQUARE) / CELL).astype(int)]
        return out


def eye_height(surface, x, y, near=4.0):
    """Laser ground at the spot, or None if there is none or something is overhead."""
    o = np.arange(-near, near + 1, CELL)
    gx, gy = (v.ravel() for v in np.meshgrid(x + o, y + o))
    low, top = surface.along(gx, gy, True), surface.along(np.array([x]), np.array([y]))[0]
    if np.isnan(low).all():
        return None
    low = float(np.nanmedian(low))
    return None if top > low + 1.2 else low + T.EYE


def check(surface, z, az, d, top, start=150.0, skip=8.0, eye=None):
    """Follow one sightline. z: coarse ground along the ray at R. Returns (clear, metres from the dome of what blocks it, tightest gap in metres)."""
    lon, lat = ray(az, np.array([d]))
    x, y = merc(lon, lat)
    eye = eye or eye_height(surface, float(x[0]), float(y[0]))
    if eye is None:
        return False, d, 0.0
    slope = (eye - T.CURV * d ** 2 - top) / d
    line = lambda r: top + slope * r + T.CURV * r ** 2
    k = np.nonzero((R > start) & (R < d) & (line(R) - z < TALL))[0]
    if not len(k):
        return True, None, TALL
    gap, tight = line(R[k]) - z[k], TALL
    block = (R[k] // 200).astype(int)
    for b in sorted(set(block), key=lambda b: gap[block == b].min()):
        r = np.arange(max(b * 200, start), min((b + 1) * 200, d - skip), 1.2)
        if not len(r):
            continue
        ends = ray(az, np.array([r[0], r[-1] + 1e-6]))
        mx, my = merc(*ends)
        t = (r - r[0]) / (r[-1] - r[0] + 1e-6)
        s = surface.along(mx[0] + t * (mx[1] - mx[0]), my[0] + t * (my[1] - my[0]))
        room = line(r) - s
        if np.nanmin(room, initial=TALL) < 0:
            return False, float(r[np.nanargmin(room)]), float(np.nanmin(room))
        tight = min(tight, float(np.nanmin(room, initial=TALL)))
    return True, None, tight


def search(a):
    t0 = time.time()
    f = np.load(a.work / "rays.npz")
    z, n = f["z"], PARTS[a.part]
    top = W.LEVELS[len(W.LEVELS) - n]
    i, j = np.nonzero(f["maybe"] >= n)
    o = np.argsort(-j, kind="stable"); i, j = i[o], j[o]
    far = R[j] / MILE
    i, j = i[(far <= a.start) & (far >= a.stop)], j[(far <= a.start) & (far >= a.stop)]
    surface = Surface(a.work, ground(a.work))
    places, tried, why = [], 0, []
    def one(q):
        return check(surface, z[q[0]], q[0] * TURN, R[q[1]], top)
    with ThreadPoolExecutor(a.threads) as ex:
        for s in range(0, len(i), 256):
            spots = list(zip(i[s:s + 256].tolist(), j[s:s + 256].tolist()))
            for (p, q), (ok, at, gap) in zip(spots, ex.map(one, spots)):
                tried += 1
                if not ok:
                    why.append((R[q] - at) / MILE)
                    continue
                lon, lat = map(float, ray(p * TURN, R[q]))
                x, y = merc(lon, lat)
                near = [v for v in places if math.hypot(v["x"] - x, v["y"] - y) * math.cos(math.radians(lat)) < 800]
                if near:
                    near[0]["spots"] += 1
                else:
                    places.append(dict(miles=round(float(R[q]) / MILE, 2), bearing=round(p * TURN, 2), lat=round(lat, 6), lon=round(lon, 6), gap_ft=round(gap / .3048, 1), spots=1, x=float(x), y=float(y)))
                    print(f"{time.time() - t0:5.0f} s  {places[-1]}", flush=True)
            if len(places) >= a.places or time.time() - t0 > a.seconds:
                break
            if s % 2560 == 0:
                print(f"{time.time() - t0:5.0f} s  down to {R[spots[-1][1]] / MILE:.1f} miles, {tried} tried, {surface.asked} squares, {surface.bytes / 1e6:.0f} MB", flush=True)
    last = R[spots[-1][1]] / MILE
    done = dict(part=a.part, tried=tried, of=len(i), down_to_miles=round(float(last), 2), squares=surface.asked, megabytes=round(surface.bytes / 1e6),
                blocked_within_half_mile_of_the_eye=round(float(np.mean(np.array(why) < .5)), 3) if why else None, places=places)
    (a.work / f"farthest_{a.part}.json").write_text(json.dumps(done, indent=1))
    print({k: v for k, v in done.items() if k != "places"}, round(time.time() - t0), "s")


def walk(surface, g, lon, lat, tall=None, step=1.2, skip=8.0, start=150.0, lift=0.0):
    """The plain way, from the eye to the dome: every step, nothing skipped unless tall is given. Returns how much of the dome's height shows, and where
    along the way the view is cut off lowest (metres from the eye).
    lift: the eye stands on something this high, a tower say."""
    from pyproj import Geod
    az, _, d = Geod(ellps="GRS80").inv(AXIS[0], AXIS[1], lon, lat)
    x, y = merc(lon, lat)
    eye = float(heights(g, np.array([lon]), np.array([lat]))[0]) + T.EYE + lift if lift else eye_height(surface, float(x), float(y))
    if eye is None:
        return None
    r = np.arange(skip, d - start, step)                         # measured from the eye
    knots = np.arange(0, d + 100, 100.)
    kx, ky = merc(*ray(az, d - knots))
    low = heights(g, *ray(az, d - r))
    drop = lambda q: q ** 2 * T.CURV
    use = np.ones(len(r), bool) if tall is None else eye + (W.DRUM - drop(d) - eye) * r / d + drop(r) - low < tall
    h = np.full(len(r), -np.inf, np.float32)
    h[use] = surface.along(np.interp(r[use], knots, kx), np.interp(r[use], knots, ky))
    h = np.where(np.isnan(h), low, h)
    slope = (h - drop(r) - eye) / r
    k = int(slope.argmax())
    shows = eye + slope[k] * d + drop(d)                         # lowest height on the dome the line over the worst place reaches
    return dict(share=float(np.mean(W.LEVELS >= shows)), lowest_ft=float(shows / .3048), cut_at=float(r[k]), miles=d / MILE, bearing=az % 360, eye_ft=eye / .3048)


PUBLIC = ("trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street", "pedestrian", "path", "footway", "cycleway", "bridleway")


def roads(a):
    """The farthest spots on public roads and trails: a point every 4 m along each, farthest first. Map of roads: src/poster_base.py style pickle."""
    import pickle
    from pyproj import Geod
    from shapely import wkb
    t0, g, n = time.time(), ground(a.work), PARTS[a.part]
    f, lon, lat, who = np.load(a.work / "rays.npz"), [], [], []
    maybe, z = f["maybe"], f["z"]
    rows = [r for r in pickle.load(open(a.roads, "rb")) if r["class"] in PUBLIC]
    for k, r in enumerate(rows):
        c = np.array(wkb.loads(r["geometry"]).coords)[:, :2]
        m = np.r_[0, np.cumsum(np.hypot(np.diff(c[:, 0]) * 81100, np.diff(c[:, 1]) * 111100))]
        t = np.arange(0, m[-1] + .1, 4)
        lon.append(np.interp(t, m, c[:, 0])); lat.append(np.interp(t, m, c[:, 1])); who.append(np.full(len(t), k))
    lon, lat, who = map(np.concatenate, (lon, lat, who))
    az, _, d = Geod(ellps="GRS80").inv(np.full(len(lon), AXIS[0]), np.full(len(lon), AXIS[1]), lon, lat)
    i, j = np.round(az % 360 / TURN).astype(int) % len(maybe), np.round((d - R[0]) / 25).astype(int).clip(1, len(R) - 2)
    ok = np.max([maybe[i, j + q] for q in (-1, 0, 1)], 0) >= n
    k = np.nonzero(ok & (d / MILE >= a.stop))[0]; k = k[np.argsort(-d[k])]
    print(len(rows), "roads and trails,", len(k), "points the hills leave open", round(time.time() - t0), "s", flush=True)
    surface, places = Surface(a.work, g), []
    def one(p):                                                  # the quick check first, the full walk only for what passes
        if check(surface, z[i[p]], az[p], d[p], W.LEVELS[len(W.LEVELS) - n])[0]:
            return walk(surface, g, lon[p], lat[p], tall=TALL)
    with ThreadPoolExecutor(a.threads) as ex:
        for s in range(0, len(k), 256):
            if time.time() - t0 > a.seconds or len(places) >= a.places:
                break
            q = k[s:s + 256]
            for p, r in zip(q, ex.map(one, q)):
                if r and r["share"] >= n / 20 - 1e-6:
                    v = dict(lat=round(float(lat[p]), 6), lon=round(float(lon[p]), 6), road=(rows[who[p]].get("names") or {}).get("primary"), kind=rows[who[p]]["class"],
                             points=1, **{k: round(float(w), 2) for k, w in r.items()})
                    near = [w for w in places if math.hypot((w["lat"] - v["lat"]) * 111100, (w["lon"] - v["lon"]) * 81100) < 400]
                    if near:
                        near[0]["points"] += 1
                        if v["share"] > near[0]["best"]["share"]:
                            near[0]["best"] = {k: v[k] for k in ("lat", "lon", "share", "miles")}
                    else:
                        places.append(dict(v, best={k: v[k] for k in ("lat", "lon", "share", "miles")})); print(f"{time.time() - t0:5.0f} s ", json.dumps(v), flush=True)
            if s % 1280 == 0:
                print(f"{time.time() - t0:5.0f} s  down to {d[q[-1]] / MILE:.1f} miles, {surface.asked} squares", flush=True)
    (a.work / f"roads_{a.part}.json").write_text(json.dumps(dict(part=a.part, down_to_miles=round(float(d[q[-1]]) / MILE, 2), places=places), indent=1))


def refine(a):
    """Look again around each place found, every 3 m, and keep the best spots with how much of the dome they see."""
    g = ground(a.work)
    surface = Surface(a.work, g)
    todo = {}
    for f in a.work.glob("farthest_*.json"):
        for v in json.loads(f.read_text())["places"]:
            if not any(math.hypot(v["x"] - w[0], v["y"] - w[1]) < 400 for w in todo):
                todo[v["x"], v["y"]] = v
    o = np.arange(-a.around, a.around + .1, 3) / math.cos(math.radians(43.3))
    out = []
    with ThreadPoolExecutor(8) as ex:
        for v in sorted(todo.values(), key=lambda v: -v["miles"]):
            gx, gy = (q.ravel() for q in np.meshgrid(v["x"] + o, v["y"] + o))
            lon = np.degrees(gx / EARTH); lat = np.degrees(2 * np.arctan(np.exp(gy / EARTH)) - np.pi / 2)
            got = [(r, float(q), float(p)) for r, p, q in zip(ex.map(lambda p: walk(surface, g, *p, tall=TALL), zip(lon, lat)), lon, lat) if r and r["share"] > 0]
            if not got:
                print("nothing left at", v["lat"], v["lon"]); continue
            row = dict(near=[v["lat"], v["lon"]], looked=len(lon), clear={n: sum(r["share"] >= k / 20 - 1e-6 for r, _, _ in got) for n, k in PARTS.items()})
            for n, key in (("farthest", lambda t: t[0]["miles"]), ("best", lambda t: (t[0]["share"], -t[0]["lowest_ft"]))):
                r, q, p = max(got, key=key)
                row[n] = dict(lat=round(q, 6), lon=round(p, 6), **{k: round(float(w), 2) for k, w in r.items()})
            out.append(row); print(json.dumps(row), flush=True)
    (a.work / "places.json").write_text(json.dumps(out, indent=1))


def save(a):
    """Put the answers in results/<name>: a grid of what the hills allow, every place found, points for any map program, and a label."""
    import subprocess
    import rasterio
    from pyproj import Geod, Transformer
    from rasterio.transform import from_origin
    import results
    out = results.HOME / a.name
    if out.exists():
        raise SystemExit(f"{out} exists; saved results are never changed, so pick a new name")
    f = np.load(a.work / "rays.npz")
    s, half, cell = f["seen"], 60000, 50.
    x0, y0 = (round(v / cell) * cell for v in Transformer.from_crs(4326, 6345, always_xy=True).transform(*AXIS))
    o = np.arange(-half, half, cell) + cell / 2
    lon, lat = Transformer.from_crs(6345, 4326, always_xy=True).transform(*np.meshgrid(x0 + o, y0 - o))
    az, _, d = Geod(ellps="GRS80").inv(np.full(lon.shape, AXIS[0]), np.full(lon.shape, AXIS[1]), lon, lat)
    grid = s[np.round(az % 360 / TURN).astype(int) % len(s), np.round((d - R[0]) / 25).astype(int).clip(0, len(R) - 1)]
    hills = {}
    for name, n in PARTS.items():
        i, j = np.nonzero(s >= n); k = j.argmax(); p = ray(i[k] * TURN, R[j[k]])
        hills[name] = dict(miles=round(float(R[j[k]]) / MILE, 2), lat=round(float(p[1]), 5), lon=round(float(p[0]), 5))
    read = lambda n: json.loads((a.work / n).read_text())
    done = {"hills_only_farthest": hills, "close_up": read("places.json"), "public_roads_and_trails": read("roads_quarter.json"),
            "searches": [read(f"farthest_{n}.json") for n in ("tip", "quarter", "half")]}
    out.mkdir(parents=True)
    with rasterio.open(out / "hills.tif", "w", driver="GTiff", height=grid.shape[0], width=grid.shape[1], count=1, dtype="uint8", crs="EPSG:6345",
                       transform=from_origin(x0 - half, y0 + half, cell, cell), compress="deflate", zlevel=9, tiled=True) as t:
        t.write(grid, 1); t.update_tags(unit="twentieths of the dome's height the bare ground leaves open", result=a.name)
    (out / "places.json").write_text(json.dumps(done, indent=1) + "\n")
    spot = lambda v, what: {"type": "Feature", "geometry": {"type": "Point", "coordinates": [v["lon"], v["lat"]]},
                            "properties": {"what": what, "miles": v["miles"], "share": v.get("share")}}
    rows = [spot(v, f"hills only: farthest for {n}") for n, v in hills.items()] + [spot(v["best"], "clear of trees and buildings") for v in done["close_up"]] \
        + [spot(v["best"], "clear, on a public road or trail") for v in done["public_roads_and_trails"]["places"]]
    (out / "places.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": rows}, indent=1) + "\n")
    unit = {"hills.tif": "twentieths of the dome's height the bare ground leaves open", "places.json": "everything found", "places.geojson": "points, longitude and latitude"}
    label = {"name": a.name, "kind": "farthest", "made": a.made, "note": a.note, "checked_on_the_ground": False,
             "code": subprocess.check_output(["git", "-C", results.ROOT, "rev-parse", "HEAD"], text=True).strip(),
             "sources": "USGS 3DEP 1 arc-second elevation; USGS 3DEP point clouds on AWS: " + ", ".join(SCANS) + "; roads and trails from Overture Maps 2026-12-16.0",
             "license": "roads and trails: ODbL 1.0, © OpenStreetMap contributors, Overture Maps Foundation",
             "layers": {n: {"unit": u, "bytes": (out / n).stat().st_size, "sha256": results.digest(out / n)} for n, u in unit.items()}}
    (out / "label.json").write_text(json.dumps(label, indent=1, ensure_ascii=False) + "\n")
    print(out, sum(v["bytes"] for v in label["layers"].values()), "bytes", hills)


def draw(a):
    """A map from a saved result alone."""
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import rasterio
    from matplotlib.colors import ListedColormap
    from pyproj import Transformer
    with rasterio.open(a.result / "hills.tif") as d:
        v, b = d.read(1), d.bounds
    done, f = json.loads((a.result / "places.json").read_text()), Transformer.from_crs(4326, 6345, always_xy=True)
    x0, y0 = f.transform(*AXIS)
    mi = lambda v: ((f.transform(v["lon"], v["lat"])[0] - x0) / MILE, (f.transform(v["lon"], v["lat"])[1] - y0) / MILE)
    fig, ax = plt.subplots(figsize=(10, 10.6), facecolor="#f7f2e6"); ax.set_facecolor("#f7f2e6")
    ax.imshow(np.digitize(v, [1, 5]), cmap=ListedColormap(["#f7f2e6", "#f9c58d", "#ee7d1b"]), interpolation="nearest",
              extent=[(b.left - x0) / MILE, (b.right - x0) / MILE, (b.bottom - y0) / MILE, (b.top - y0) / MILE])
    t = np.linspace(0, 2 * np.pi, 400)
    for r in (10, 20, 30):
        ax.plot(r * np.sin(t), r * np.cos(t), color="#1c1a18", lw=.8, ls=(0, (2, 3)))
        ax.text(0, r + .3, f"{r} miles", zorder=5, ha="center", va="bottom", fontsize=11, color="#1c1a18", bbox=dict(fc="#f7f2e6", ec="none", pad=1))
    ax.plot(0, 0, "P", ms=13, color="#1c1a18", mec="#f7f2e6"); ax.text(1, -.4, "Capitol", fontsize=12, va="top", weight="bold", bbox=dict(fc="#f7f2e6", ec="none", pad=1, alpha=.8))
    for v, mark, colour, words, at in a.spots(done):
        x, y = mi(v)
        ax.plot(x, y, mark, ms=13, color=colour, mec="#1c1a18", mew=1.3)
        ax.annotate(words, (x, y), xytext=at, fontsize=11.5, ha="center", va="center", linespacing=1.3, color="#1c1a18",
                    arrowprops=dict(arrowstyle="-", color="#1c1a18", lw=1, shrinkB=8), bbox=dict(fc="#f7f2e6", ec="#1c1a18", lw=.8, pad=4))
    ax.set(xlim=(-37, 37), ylim=(-37, 37), xticks=[], yticks=[])
    ax.set_title("How far away can you see the dome?", fontsize=22, loc="left", pad=12, weight="bold", color="#1c1a18")
    fig.text(.5, .035, "Orange: the hills alone leave at least a quarter of the dome's height open. Pale: only the very top. Past 20 miles, nearly all of it is blocked.\n"
             "Purple: clear of every tree and building the laser scans found (2017 to 2022). Worked out by computer, not yet checked in person.",
             ha="center", fontsize=10.5, color="#1c1a18", linespacing=1.5)
    fig.subplots_adjust(left=.03, right=.97, top=.94, bottom=.09)
    fig.savefig(a.out, dpi=170, facecolor=fig.get_facecolor())


def spots(done):
    hills, near = done["hills_only_farthest"], sorted(done["close_up"], key=lambda v: -v["best"]["miles"])
    a, d, b = near[0]["best"], near[2]["best"], near[-1]["best"]
    say = lambda v, name: f"{name}\n{v['miles']:.1f} miles, about {5 * round(v['share'] * 20)}% of the dome's height"
    return [(hills["tip"], "o", "#f7f2e6", f"Hills only, {hills['tip']['miles']:.0f} miles\njust the statue's tip", (14, -33)),
            (a, "D", "#5d2a7e", say(a, "Farm field near Durward's Glen"), (21, 27.5)), (d, "D", "#5d2a7e", say(d, "Tower Road, Baraboo Hills"), (-22.3, 32.5)),
            (b, "D", "#5d2a7e", say(b, "Blue Mound State Park"), (-22.3, -11))]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    q = s.add_parser("terrain"); q.add_argument("--work", type=Path, required=True); q.set_defaults(go=terrain)
    q = s.add_parser("search"); q.add_argument("--work", type=Path, required=True); q.set_defaults(go=search)
    q.add_argument("--part", choices=PARTS, default="quarter"); q.add_argument("--places", type=int, default=12)
    q.add_argument("--start", type=float, default=99); q.add_argument("--stop", type=float, default=5)
    q.add_argument("--threads", type=int, default=16); q.add_argument("--seconds", type=float, default=1500)
    q = s.add_parser("roads"); q.add_argument("--work", type=Path, required=True); q.add_argument("--roads", type=Path, required=True); q.set_defaults(go=roads)
    q.add_argument("--part", choices=PARTS, default="quarter"); q.add_argument("--stop", type=float, default=8); q.add_argument("--places", type=int, default=15)
    q.add_argument("--threads", type=int, default=12); q.add_argument("--seconds", type=float, default=900)
    q = s.add_parser("refine"); q.add_argument("--work", type=Path, required=True); q.add_argument("--around", type=float, default=90); q.set_defaults(go=refine)
    q = s.add_parser("save"); q.add_argument("--work", type=Path, required=True); q.add_argument("--name", required=True); q.set_defaults(go=save)
    q.add_argument("--made", required=True, help="YYYY-MM-DD"); q.add_argument("--note", default="")
    q = s.add_parser("map"); q.add_argument("--result", type=Path, required=True); q.add_argument("--out", type=Path, required=True); q.set_defaults(go=draw, spots=spots)
    a = p.parse_args()
    a.go(a)


if __name__ == "__main__":
    main()
