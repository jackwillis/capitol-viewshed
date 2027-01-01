"""Where does the answer hold up when the assumptions change, and where does it not?

    python src/shaky.py run  --tree <tree_views out>     # needs object_views.py prep; about 20 min on 4 cores

Each spot is judged again with one assumption changed at a time, and with all of them changed at once:
  trees     block sideways half as much, or three times as much (the survey only looked down)
  objects   poles, wires, trucks, bridges: all gone, or all solid
  enough    1% or 20% of the dome counts as seeing it, not 5%
"Seen" means seen in at least half of the 32 possible worlds of src/object_views.py.

Every change can only help or only hurt, so the two all-at-once runs bracket every mix in between:
  solid yes   seen even in the harshest mix
  solid no    not seen even in the kindest mix
  shaky       anything else; leaning yes or no by the usual assumptions
The ranges are stress tests chosen by judgement, not measured limits. Solid means solid within these ranges, not certain.
"""
import argparse, sys, time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import object_views as O
import tree_views as T

ENOUGH = (.01, .05, .20)
#        name            tree factor, objects (None: as surveyed)
RUNS = {"usual":         (1, None),
        "thin trees":    (.5, None),
        "thick trees":   (3, None),
        "objects gone":  (1, 0),
        "objects solid": (1, 0xFFFFFFFF),
        "kindest":       (.5, 0),
        "harshest":      (3, 0xFFFFFFFF)}
NO, LEAN_NO, LEAN_YES, YES = range(4)


def chances(v):
    """Share of worlds in which enough of the dome shows, for each meaning of enough; last, the mean share of the dome."""
    sh = np.where(v[:, :1] > 0, v[:, 4:] / np.maximum(v[:, :1], 1e-9), 0)
    return np.column_stack([(sh >= e).mean(1) for e in ENOUGH] + [sh.mean(1)])


def classify(c):
    """c: {run: (..., 4) from chances()}. Returns the class and, per assumption, whether changing it alone flips the answer."""
    lo, mid, hi = range(3)
    usual = c["usual"][..., mid] >= .5
    k = np.where(usual, LEAN_YES, LEAN_NO).astype(np.uint8)
    k[c["harshest"][..., hi] >= .5] = YES
    k[c["kindest"][..., lo] < .5] = NO
    seen = lambda run, e=mid: c[run][..., e] >= .5
    flips = {"trees": seen("thin trees") != seen("thick trees"), "objects": seen("objects gone") != seen("objects solid"),
             "enough": seen("usual", lo) != seen("usual", hi)}
    return k, flips


def scenario(s, run, factor, occ):
    m, o = RUNS[run]
    s["factor"] = np.ascontiguousarray(factor * m)
    s["occ"] = occ if o is None else np.full_like(occ, o)


def _job(ij):
    return chances(T._chunk(ij)).astype(np.float32)


def run(a):
    s = O.load(a.tree)
    factor, occ = s["factor"].copy(), s["occ"]
    H, W = s["dem"].shape
    rr, cc = np.meshgrid(np.arange(a.stride // 2, H, a.stride), np.arange(a.stride // 2, W, a.stride), indexing="ij")
    inside = (s["hard"] - s["dem"])[rr, cc] > T.EYE
    ok = ~inside & (s["mask"][rr, cc] == 0)
    ij = np.column_stack([rr[ok], cc[ok]])
    parts = np.array_split(np.random.default_rng(1).permutation(len(ij)), max(4, len(ij) // 2000))
    c, t = {}, time.time()
    for name in RUNS:
        scenario(s, name, factor, occ)
        flat = np.zeros((len(ij), 4), np.float32)
        with get_context("fork").Pool(4) as pool:
            for p, v in zip(parts, pool.imap(_job, (ij[q] for q in parts))):
                flat[p] = v
        c[name] = np.zeros((*rr.shape, 4), np.float32)
        c[name][ok] = flat
        print(name, round(time.time() - t), "s", flush=True)
    k, flips = classify(c)
    water, cap = s["water"][rr, cc], s["mask"][rr, cc] > 0
    np.savez_compressed(a.tree / f"shaky_{a.stride}.npz", kind=k, inside=inside, water=water, capitol=cap, origin=s["origin"], step=T.CELL * a.stride,
                        **{"flip_" + n: v for n, v in flips.items()}, **{"c_" + n.replace(" ", "_"): v for n, v in c.items()})
    for name, m in (("land", ok & ~water), ("water", ok & water)):
        sh = m & np.isin(k, (LEAN_NO, LEAN_YES))
        pc = lambda x: round(float(100 * x[m].mean()), 1)
        print(name, int(m.sum()), {"solid yes": pc(k == YES), "leaning yes": pc(k == LEAN_YES), "leaning no": pc(k == LEAN_NO), "solid no": pc(k == NO)},
              "of the shaky ones, flipped by one change alone:", {n: round(float(100 * v[sh].mean()), 1) for n, v in flips.items()})
        order = all((c["harshest"][..., e] <= c[r][..., e] + 1e-6).all() and (c[r][..., e] <= c["kindest"][..., e] + 1e-6).all() for r in RUNS for e in range(3))
    print("harshest <= every run <= kindest everywhere:", order)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=("run",))
    ap.add_argument("--tree", type=Path, required=True)
    ap.add_argument("--stride", type=int, default=T.STRIDE)
    run(ap.parse_args())
