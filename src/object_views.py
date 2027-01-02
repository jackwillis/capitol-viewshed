"""Chance of seeing the Capitol dome when poles, wires, trucks, bridges and the like are uncertain, not walls.

    python src/object_views.py prep --lidar <dir> --tree <tree_views out>    # trace the pulses, odds per object layer
    python src/object_views.py run  --tree <tree_views out>                  # 32 possible worlds per spot

The earlier maps read every object as solid from its highest laser return to the ground. Here buildings stay solid and
trees keep the see-through crowns of src/tree_views.py. Every other raised object is cut into 1 m layers:
  hit     a pulse with at least one return inside the layer
  pass    a pulse that crossed the layer on its way to something lower (pulses are followed along their real slant,
          recovered from pulses with several returns)
  blocks  where pulses arrived: (hits + q w) / (hits + passes + w), with q, how often pulses hit such layers, and w learned
          from the survey itself (one flight line predicting the other);
          where none did, because something above caught them all: UNSEEN, by type of object.

UNSEEN is judgement, not measurement. Layers of one object share ONE random draw per world, so a truck is there or not as a
whole. A vehicle-like object is also absent in half the worlds. Each world scales tree density by a factor spread evenly
(in log) over the low-high range measured in tree_views prep. "Sees the dome" = at least 5% of the dome's light arrives.
The result is a model chance under these assumptions. It has not been checked against any photograph.
"""
import argparse, ctypes, json, sys, time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tree_views as T

DZ, NL, KW = 1.0, 30, 32
#        type         blocks where no pulse reached, is there on another day
UNSEEN = {"attached": (.95, 1.0),    # touches a building: walls, porches, outline errors
          "large":    (.95, 1.0),    # thick and standing alone: unmapped building, container
          "vehicle":  (.95, 0.5),
          "deck":     (.10, 1.0),    # bridge deck: open below
          "thin":     (.30, 1.0),    # pole, wire, sign, fence
          "other":    (.60, 1.0)}
NAMES = list(UNSEEN)
_G = {}


def slants(p, psid, ch, ang, t, rn, nr, x, y, z):
    """(dx, dy) per metre of height for every point, from multi-return pulses of the same flight line and laser."""
    a, b = np.flatnonzero((nr > 1) & (rn == 1)), np.flatnonzero((nr > 1) & (rn == nr))
    _, i, j = np.intersect1d(t[a], t[b], return_indices=True)
    a, b = a[i], b[j]
    k = (z[a] - z[b] > 4) & (psid[a] == psid[b]) & (ch[a] == ch[b])
    a, b = a[k], b[k]
    d = np.full((len(x), 2), np.nan, np.float32)
    err = []
    for q in np.unique(psid):
        for h in np.unique(ch):
            m, al = (psid[a] == q) & (ch[a] == h), (psid == q) & (ch == h)
            if m.sum() < 100:
                continue
            D = z[a][m] - z[b][m]
            X, A = (np.column_stack([np.ones(len(v)), v, v ** 2]) for v in (ang[a][m], ang[al]))
            for n, v in enumerate((x, y)):
                u = (v[a] - v[b])[m] / D
                g = np.ones(len(u), bool)
                for _ in range(4):
                    c = np.linalg.lstsq(X[g], u[g], rcond=None)[0]
                    r = np.abs(u - X @ c)
                    g = r < 4 * np.median(r) + 1e-4
                d[al, n] = A @ c
                err.append(float(np.median(r)))
    return d, err


def tally(pulse, layer, last, passes):
    """Hits and passes per layer, counting each pulse once per layer and never as both.

    passes comes from march(), which leaves out only the layer the last return is in. So a pulse that returned in a layer and
    went on is in there too, and is taken out here."""
    key = pulse.astype(np.int64) * len(passes) + layer
    hit = np.bincount(np.unique(key) % len(passes), minlength=len(passes))
    on = np.setdiff1d(key[~last], key[last]) % len(passes)
    return hit, np.maximum(passes.astype(int) - np.bincount(on, minlength=len(passes)), 0)


def trace(laz):
    import laspy
    g = _G
    with laspy.open(laz) as f:
        p = f.read()
    cls = np.asarray(p.classification)
    ok = ~np.asarray(p.withheld).astype(bool) & ~np.isin(cls, (7, 18))
    x, y, z, t, ang = (np.asarray(v, float)[ok] for v in (p.x, p.y, p.z, p.gps_time, p.scan_angle))
    rn, nr, psid, ch, cls = (np.asarray(v)[ok].astype(int) for v in (p.return_number, p.number_of_returns, p.point_source_id, p.scanner_channel, cls))
    d, err = slants(p, psid, ch, ang * .006, t, rn, nr, x, y, z)
    (x0, y1), (H, W) = g["origin"], g["vox"].shape
    P = lambda v: v.ctypes.data_as(ctypes.c_void_p)
    i, dd = ctypes.c_int64, ctypes.c_double
    out = []
    c, r = np.floor((x - x0) / T.CELL).astype(int), np.floor((y1 - y) / T.CELL).astype(int)
    inn = (c >= 0) & (r >= 0) & (c < W) & (r < H)
    deck = np.unique((r * W + c)[inn & (cls == 17)])
    aim = np.isfinite(d[:, 0])                           # a pulse whose slant is unknown counts as neither hit nor pass
    pulse = np.unique(t, return_inverse=True)[1] * 64 + ch
    for half in (0, 1):                                  # by flight line, so one half can test the other
        ps = np.zeros((g["n"], NL), np.uint16)
        m = (rn == nr) & (psid % 2 == half) & aim
        q = [np.ascontiguousarray(v[m]) for v in (x, y, z, d[:, 0], d[:, 1])]
        T.lib().march(i(int(m.sum())), *map(P, q), i(H), i(W), dd(x0), dd(y1), dd(T.CELL), P(g["dem"]), P(g["vox"]), i(NL), dd(DZ), P(ps))
        k = np.flatnonzero(inn & (psid % 2 == half) & aim)
        v = g["vox"][r[k], c[k]]
        hag = z[k] - g["dem"][r[k], c[k]]
        l = np.floor(hag / DZ).astype(int)
        w = (v >= 0) & (hag > .3) & (l < NL)
        hit, ps = tally(pulse[k][w], v[w].astype(np.int64) * NL + l[w], (rn == nr)[k][w], ps.reshape(-1))
        nz = np.flatnonzero(hit + ps)
        out.append((nz, hit[nz].astype(np.uint16), ps[nz].astype(np.uint16)))
    return out, deck, err


def objects(other, h, foot, deck):
    """Split the cells into objects and name each one. Returns cell arrays (object id, type)."""
    from scipy import ndimage as ndi
    lab, n = ndi.label(other, np.ones((3, 3)))
    r, c = np.nonzero(other)
    L = lab[r, c]
    area = np.bincount(L, minlength=n + 1) * T.CELL ** 2
    hc = h[r, c]
    hi = ndi.maximum(hc, L, np.arange(n + 1))
    thick = 2 * ndi.maximum(ndi.distance_transform_cdt(other, "chessboard")[r, c], L, np.arange(n + 1)) * T.CELL - T.CELL
    touch = np.bincount(L, ndi.binary_dilation(foot, np.ones((3, 3)))[r, c], n + 1) > 0
    dk = np.bincount(L, deck[r, c], n + 1) * T.CELL ** 2 > .3 * area
    t = np.full(n + 1, NAMES.index("other"), np.uint8)
    t[thick <= 1.5] = NAMES.index("thin")
    t[(thick >= 3) & (hi > 2.5)] = NAMES.index("large")
    t[(area >= 3) & (area <= 60) & (hi >= 1.0) & (hi <= 4.5) & (thick >= 1.5) & (thick <= 4)] = NAMES.index("vehicle")
    t[touch & (hi > 2)] = NAMES.index("attached")
    t[dk] = NAMES.index("deck")
    big = (area > 60)[L]                                  # long merged strips: one draw per 6 m block
    _, oid = np.unique(np.column_stack([L, np.where(big, r // 12, -1), np.where(big, c // 12, -1)]), axis=0, return_inverse=True)
    return r, c, oid.reshape(-1), t[L]


def groups(typ, inner, h):
    """Layer group: type x inside/edge cell x top layer/below it."""
    l = np.arange(NL)[None] * DZ
    return (typ[:, None] * 4 + inner[:, None] * 2 + (h[:, None] <= l + DZ)).astype(np.uint8)


def learn(hit, pas, grp, use):
    """q per group and one weight w, from how well each flight line's counts predict the other's."""
    n = hit + pas
    o = use & (n[0] > 0) & (n[1] > 0)
    w_ = use & (n.sum(0) > 0)
    share = hit.sum(0)[w_] / n.sum(0)[w_]
    G = len(NAMES) * 4
    q = np.clip((np.bincount(grp[w_], share, G) + 1) / (np.bincount(grp[w_], minlength=G) + 2), .01, .99)
    best = (np.inf, 1)
    for w in (.25, .5, 1, 2, 4, 8):
        e = 0
        for a, b in ((0, 1), (1, 0)):
            p = np.clip((hit[a][o] + q[grp[o]] * w) / (n[a][o] + w), .01, .99)
            f = hit[b][o] / n[b][o]
            e -= (f * np.log(p) + (1 - f) * np.log(1 - p)).mean()
        best = min(best, (e, w))
    return q, best[1]


def odds(hit, pas, typ, grp, q, w):
    """Chance that each layer blocks (see the module text)."""
    unseen = np.array([UNSEEN[n][0] for n in NAMES])[typ][:, None]
    return np.where(hit + pas > 0, (hit + q[grp] * w) / (hit + pas + w), unseen)


def draws(oid, p, there):
    """One bit per world: the object's layer blocks. All layers of an object use the same evenly spread draw."""
    rng = np.random.default_rng(20270101)
    n = oid.max() + 1
    mul, add, jit = rng.integers(0, KW // 2, n) * 2 + 1, rng.integers(0, KW, n), rng.random(n)
    bits = np.zeros(p.shape, np.uint32)
    for k in range(KW):
        u = (((k * mul + add) % KW) + jit) / KW
        bits |= (p * there[:, None] > u[oid][:, None]).astype(np.uint32) << np.uint32(k)
    return bits


def prep(a):
    z = np.load(a.tree / "scene.npz")
    dem, hard, tree, foot, mask = (z[k] for k in ("dem", "hard", "tree", "foot", "mask"))
    h = hard - dem
    other = (h > .3) & (h < NL * DZ) & ~foot & ~tree & ~mask
    vox = np.full(h.shape, -1, np.int32)
    r, c = np.nonzero(other)
    vox[r, c] = np.arange(len(r))
    _G.update(dem=dem, vox=vox, n=len(r), origin=z["origin"])
    T.lib()
    hit, pas = (np.zeros((2, len(r) * NL), np.uint32) for _ in range(2))
    deck = np.zeros(h.shape, bool)
    err = []
    with get_context("fork").Pool(3) as pool:
        for o, d, e in pool.imap_unordered(trace, sorted(a.lidar.glob("*.laz"))):
            for k, (nz, hh, pp) in enumerate(o):
                hit[k, nz] += hh
                pas[k, nz] += pp
            deck.reshape(-1)[d] = True
            err += e
    hit, pas = hit.reshape(2, -1, NL), pas.reshape(2, -1, NL)
    r2, c2, oid, typ = objects(other, h, foot, deck)
    assert (r2 == r).all() and (c2 == c).all()
    if a.dump:
        np.savez(a.tree / "pulses.npz", hit=hit.astype(np.uint16), pas=pas.astype(np.uint16), typ=typ, oid=oid, r=r, c=c, h=h[r, c])
    below = (np.arange(NL) * DZ)[None] < h[r, c][:, None]
    from scipy import ndimage as ndi
    grp = groups(typ, ndi.binary_erosion(other, np.ones((3, 3)))[r, c], h[r, c])
    hit, pas = hit.astype(float), pas.astype(float)
    west = (c < np.median(c))[:, None] & below
    cal = []                                              # learn in the west, predict one line from the other in the east
    q, w = learn(hit, pas, grp, west)
    m0 = below & ~west & (hit[1] + pas[1] > 0) & (hit[0] + pas[0] > 0)
    p0 = odds(hit[0], pas[0], typ, grp, q, w)
    for lo in (0, .1, .2, .4, .6, .8, .9):
        m = m0 & (p0 >= lo) & (p0 < {0: .1, .1: .2, .2: .4, .4: .6, .6: .8, .8: .9, .9: 2}[lo])
        if m.any():
            cal.append({"from": lo, "layers": int(m.sum()), "said": round(float(p0[m].mean()), 3),
                        "other_line_hit_share": round(float((hit[1][m] / (hit[1] + pas[1])[m]).mean()), 3)})
    q, w = learn(hit, pas, grp, below)
    H, Ps = hit.sum(0), pas.sum(0)
    p = np.where(below, odds(H, Ps, typ, grp, q, w), 0)
    there = np.array([UNSEEN[n][1] for n in NAMES])[typ]
    kin = {n: {"cells": int((typ == i).sum()), "objects": int(len(np.unique(oid[typ == i]))), "mean_odds": round(float(p[typ == i][below[typ == i]].mean()), 3),
               "layers_no_pulse": round(float(((H + Ps) == 0)[typ == i][below[typ == i]].mean()), 3)} for i, n in enumerate(NAMES) if (typ == i).any()}
    vtop = np.zeros(h.shape, np.float32)
    vtop[r, c] = hard[r, c]
    np.savez(a.tree / "objects.npz", vox=vox, occ=draws(oid, p, there), vtop=vtop, typ=typ, oid=oid)
    info = {"slant_error_per_m_median": float(np.median(err)), "slant_error_per_m_worst": float(max(err)), "weight": w, "learned_hit_share": dict(zip([f"{n} {a} {b}" for n in NAMES for a in ("edge", "inside") for b in ("below", "top")], q.round(3).tolist())),
            "types": kin, "cross_check": cal}
    (a.tree / "objects.json").write_text(json.dumps(info, indent=1))
    print(json.dumps(info, indent=1))


def load(tree, res=.9):
    s = T.load_scene(tree, "mid", res)
    o = np.load(tree / "objects.npz")
    k = json.loads((tree / "trees.json").read_text())["kappa_per_m"]
    q = o["vox"] >= 0
    for n in ("hard", "solid"):
        s[n] = np.where(q, s["dem"], s[n]).astype(np.float32)
    q = np.exp(np.linspace(np.log(k["low"]), np.log(k["high"]), 2 * KW + 1)[1::2]) / k["mid"]
    s.update(vox=o["vox"], occ=np.ascontiguousarray(o["occ"]), vtop=o["vtop"], dz=DZ, factor=np.ascontiguousarray(q))
    return T.add_blocks(s)


def run(a):
    s = load(a.tree)
    H, W = s["dem"].shape
    rr, cc = np.meshgrid(np.arange(a.stride // 2, H, a.stride), np.arange(a.stride // 2, W, a.stride), indexing="ij")
    inside = (s["hard"] - s["dem"])[rr, cc] > T.EYE
    ok = ~inside & (s["mask"][rr, cc] == 0)
    ij = np.column_stack([rr[ok], cc[ok]])
    parts = np.array_split(np.random.default_rng(1).permutation(len(ij)), max(4, len(ij) // 2000))
    t, flat = time.time(), np.zeros((len(ij), 4), np.float32)
    with get_context("fork").Pool(4) as pool:
        for n, v in enumerate(pool.imap(T._chunk, (ij[q] for q in parts))):
            ref, w = v[:, 0], v[:, 4:]
            sh = np.where(ref[:, None] > 0, w / np.maximum(ref, 1e-9)[:, None], 0)
            score = 100 * (.6 * sh + .4 * (1 - np.exp(-w / 5)))
            flat[parts[n]] = np.column_stack([ref, (sh >= .05).mean(1), score.mean(1), sh.mean(1)])
            if n % 200 == 0:
                print(n, "/", len(parts), round(time.time() - t), "s", flush=True)
    v = np.full((*rr.shape, 4), np.nan, np.float32)
    v[ok] = flat
    np.savez_compressed(a.tree / f"chance_{a.stride}.npz", chance=v[..., 1], score=v[..., 2], share=v[..., 3], inside=inside, water=s["water"][rr, cc],
                        capitol=s["mask"][rr, cc] > 0, origin=s["origin"], step=T.CELL * a.stride)
    m = ~s["water"][rr, cc] & ok
    q = np.nan_to_num(v[..., 1])[m]
    print("land spots", int(m.sum()), "mean chance %.3f" % q.mean(), {f">={x}": round(float((q >= x).mean()), 3) for x in (.05, .1, .3, .5, .6, .9)}, round(time.time() - t), "s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=("prep", "run"))
    ap.add_argument("--lidar", type=Path)
    ap.add_argument("--tree", type=Path, required=True)
    ap.add_argument("--stride", type=int, default=T.STRIDE)
    ap.add_argument("--dump", action="store_true", help="also save the raw hit and pass counts")
    a = ap.parse_args()
    {"prep": prep, "run": run}[a.stage](a)
