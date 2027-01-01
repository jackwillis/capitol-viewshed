"""Pick twenty photo spots that can tell the model's assumptions apart, and write down what it predicts there first.

    python src/photo_spots.py --tree <tree_views out> --base <poster_base dir> --stride 4 --out docs/photo-check

Spots come from src/shaky.py, on mapped sidewalks and paths beside a named street or inside a mapped park:
  trees    4 pairs  the two spots of a pair are close together; the model says yes at one and no at the other, and only
  objects  3 pairs  changing the trees (or the other objects) alone would change its mind
  enough   2        a partial view: the answer depends on how much of the dome counts as seeing it
  control  4        two solid yes, two solid no
Six spots are set aside to test a changed model, never to tune it: a tree pair, an object pair, one control, one partial view.
Writes spots.csv (with predictions) and walk.csv (without, so the photographer and the scorer need not know them).
"""
import argparse, csv, math, sys
from multiprocessing import get_context
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shaky as K

STREET = ("residential", "tertiary", "secondary", "primary", "unclassified", "pedestrian")
WALK = ("footway", "pedestrian", "cycleway", "path")
NEAR, FAR = 250, 1600          # metres from the dome: a walk, not an expedition
PAIR = (25, 90)                # metres between the two spots of a pair: more than a phone's error
APART = 150                    # metres between groups


def candidates(base):
    """Points every 2 m along sidewalks and paths, off the roadway. UTM x, y, nearest named street, in a park?"""
    import shapely
    from pyproj import Transformer
    import poster as P
    f = Transformer.from_crs(7599, 6345, always_xy=True)
    utm = lambda g: shapely.transform(g, lambda c: np.column_stack(f.transform(c[:, 0], c[:, 1])))
    roads = [(r, utm(r["g"])) for r in P.load(base, "roads")]
    streets = [(P.nm(r), g) for r, g in roads if r["class"] in STREET and P.nm(r)]
    names, tree = [n for n, _ in streets], shapely.STRtree([g for _, g in streets])
    traffic = shapely.STRtree([g for r, g in roads if r["class"] in STREET + ("service", "motorway") and r["class"] != "pedestrian"])
    parks = shapely.unary_union([utm(r["g"]) for r in P.load(base, "landuse") if r["class"] == "park"])
    shapely.prepare(parks)
    out = []
    for r, g in roads:
        if r["class"] not in WALK:
            continue
        for l in P.lines(g):
            p = shapely.line_interpolate_point(l, np.arange(1, l.length, 2))
            if not len(p):
                continue
            (_, i), d = tree.query_nearest(p, return_distance=True, all_matches=False)
            _, t = traffic.query_nearest(p, return_distance=True, all_matches=False)
            park = shapely.contains(parks, p)
            ok = (t > 5) & ((d < 20) | park)
            out += [(q.x, q.y, names[k], bool(z)) for q, k, z in zip(p[ok], i[ok], park[ok])]
    return out, streets


def around(m, r, c, n=1):
    """Share of the (2n+1)^2 patch round each spot where m is true. A phone is only good to a few metres."""
    from scipy import ndimage as ndi
    return ndi.uniform_filter(m.astype(np.float32), 2 * n + 1)[r, c]


def predict(s, factor, occ, ij):
    """Every run at the exact spots."""
    out = {}
    for n in K.RUNS:
        K.scenario(s, n, factor, occ)
        with get_context("fork").Pool(4) as pool:
            out[n] = np.concatenate(pool.map(K._job, np.array_split(ij, max(1, len(ij) // 500))))
    return out


def pick_pairs(xy, yes, no, worth, used, count, D):
    """Greedy: the most telling pair first, each well away from everything picked before."""
    from scipy.spatial import cKDTree
    a, b = np.flatnonzero(yes), np.flatnonzero(no)
    if not len(a) or not len(b):
        return []
    near = cKDTree(xy[a]).query_ball_tree(cKDTree(xy[b]), PAIR[1])
    pairs = [(min(worth[i], worth[b[j]]), i, b[j]) for k, i in enumerate(a) for j in near[k]
             if math.dist(xy[i], xy[b[j]]) >= PAIR[0] and abs(D[i] - D[b[j]]) < 60]
    out = []
    for w, i, j in sorted(pairs, reverse=True):
        if all(math.dist(xy[q], u) >= APART for q in (i, j) for u in used):
            out.append((i, j)); used += [xy[i], xy[j]]
            if len(out) == count:
                break
    return out


def pick_ones(xy, m, worth, used, count):
    out = []
    for i in sorted(np.flatnonzero(m), key=lambda i: -worth[i]):
        if all(math.dist(xy[i], u) >= APART for u in used):
            out.append(i); used.append(xy[i])
            if len(out) == count:
                break
    return out


def loop(xy, start):
    """A short walking order that starts and ends near the Capitol (nearest neighbour, then 2-opt)."""
    left, o = list(range(len(xy))), []
    at = start
    while left:
        k = min(left, key=lambda i: math.dist(at, xy[i])); left.remove(k); o.append(k); at = xy[k]
    length = lambda o: sum(math.dist(p, q) for p, q in zip([start] + [xy[i] for i in o], [xy[i] for i in o] + [start]))
    better = True
    while better:
        better = False
        for i in range(len(o)):
            for j in range(i + 2, len(o) + 1):
                n = o[:i] + o[i:j][::-1] + o[j:]
                if length(n) < length(o) - 1e-6:
                    o, better = n, True
    return o, length(o)


def corner(streets, x, y, own):
    """Nearest street with another name that meets this one."""
    import shapely
    plain = lambda n: n.split(" ", 1)[1] if n.split()[0] in ("North", "South", "East", "West") else n   # North Bedford = South Bedford
    p = shapely.Point(x, y)
    mine = shapely.unary_union([g for n, g in streets if n == own])
    d = {}
    for n, g in streets:
        if plain(n) != plain(own) and g.distance(p) < 300 and g.distance(mine) < 15:
            d[n] = min(d.get(n, 1e9), shapely.shortest_line(g, mine).centroid.distance(p))
    return min(d, key=d.get) if d else ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tree", type=Path, required=True)
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--stride", type=int, default=4)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    from pyproj import Transformer
    import object_views as O
    import tree_views as T
    z = np.load(a.tree / f"shaky_{a.stride}.npz")
    k, (ox, oy), step = z["kind"], z["origin"], float(z["step"])
    cand, streets = candidates(a.base)
    xy = np.array([q[:2] for q in cand])
    r, cc = ((oy - xy[:, 1]) / step).astype(int), ((xy[:, 0] - ox) / step).astype(int)
    ax = np.array(T.utm()(*T.AXIS_7599))
    D = np.hypot(*(xy - ax).T)
    bad = z["inside"] | z["capitol"] | z["water"]
    ok = (D > NEAR) & (D < FAR) & (around(bad, r, cc, 2) < .01)
    print(len(cand), "sidewalk and path points,", int(ok.sum()), "usable")
    cand, xy, r, cc, D = [q for q, o in zip(cand, ok) if o], xy[ok], r[ok], cc[ok], D[ok]
    s = O.load(a.tree)
    x0, y1 = s["origin"]
    pred = predict(s, s["factor"].copy(), s["occ"], np.column_stack([((y1 - xy[:, 1]) / T.CELL).astype(int), ((xy[:, 0] - x0) / T.CELL).astype(int)]))
    kind, flip = K.classify(pred)
    yes = pred["usual"][:, 1] >= .5
    sh = {n: v[:, 3] for n, v in pred.items()}
    side = around(k >= K.LEAN_YES, r, cc)                 # do the spots round about agree?
    calm = np.where(yes, side, 1 - side) > .6
    print("usable spots whose answer one change flips:", {n: int((v & calm).sum()) for n, v in flip.items()})
    used, groups = [], []
    for who, other, x, y, count in (("objects", "trees", "objects gone", "objects solid", 3), ("trees", "objects", "thin trees", "thick trees", 4)):
        m = calm & flip[who] & ~flip[other]
        for i, j in pick_pairs(xy, m & yes, m & ~yes, sh[x] - sh[y], used, count, D):
            groups.append((who, [i, j]))
    for i in pick_ones(xy, calm & flip["enough"] & ~flip["trees"] & ~flip["objects"], -abs(sh["usual"] - .06), used, 2):
        groups.append(("enough", [i]))
    rng = np.random.default_rng(20270101)                  # a solid no has a solid yes within about 50 m, so it is a fair question
    for name, m in (("control yes", (kind == K.YES) & (around(k == K.YES, r, cc, 2) > .99)),
                    ("control no", (kind == K.NO) & (around(k == K.NO, r, cc, 2) > .99) & (around(k == K.YES, r, cc, 25) > .02))):
        for i in pick_ones(xy, m & (D > 400), rng.random(len(xy)), used, 2):
            groups.append((name, [i]))
    held = {next(g for g in rng.permutation(len(groups)) if groups[g][0].startswith(w)) for w in ("trees", "objects", "enough", "control")}
    flat = [(g, who, i) for g, (who, q) in enumerate(groups) for i in q]
    order, length = loop([xy[i] for *_, i in flat], ax)
    to = Transformer.from_crs(6345, 4326, always_xy=True)
    rows = []
    for n, o in enumerate(order, 1):
        g, who, i = flat[o]
        x, y = xy[i]
        lon, lat = to.transform(x, y)
        st = cand[i][2]
        rows.append({"spot": n, "lat": round(lat, 6), "lon": round(lon, 6), "street": st, "near": corner(streets, x, y, st), "in_park": cand[i][3],
                     "metres_to_dome": round(D[i]), "compass_to_dome": round(math.degrees(math.atan2(*(ax - xy[i]))) % 360),
                     "group": g + 1, "why": who, "held_back": g in held, "class": ("solid no", "leaning no", "leaning yes", "solid yes")[kind[i]],
                     "chance": round(float(pred["usual"][i, 1]), 2), **{"share " + n: round(float(v[i, 3]), 3) for n, v in pred.items()}})
    a.out.mkdir(parents=True, exist_ok=True)
    for name, cols in (("spots.csv", list(rows[0])), ("walk.csv", list(rows[0])[:8])):
        with open(a.out / name, "w", newline="") as fh:
            w = csv.DictWriter(fh, cols, extrasaction="ignore", lineterminator="\n")
            w.writeheader(); w.writerows(rows)
    print(len(rows), "spots,", len(groups), "groups, straight-line loop %.1f km" % (length / 1000))
    print((a.out / "spots.csv").read_text())


if __name__ == "__main__":
    main()
