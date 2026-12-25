"""Compare the vegetation sensitivity cases with the saved solid-column runs (#11, #13). No rendering.

Reads data/derived/winter/ (src/winter_sensitivity.py) and the saved landmark runs; writes
data/derived/winter/report.json (gitignored). States and the score are landmark_snapshot's rules, except
that its tip-line "unknown" is left out: that layer exists for solid columns only. Uncertainty is reported
as disagreement between cases instead.

Field-pilot hygiene: no pilot file is read. Observers in the avenues' held-out blocks and in the two
held-out quarters of the Square are left out of the corridor summary and of the individual examples.

Run: ... python -I src/winter_report.py --saved <the saved runs' batch directory>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import landmark_batch as B  # noqa: E402
import landmark_snapshot as SN  # noqa: E402

OUT = B.ROOT / "data/derived/winter"
DOME = B.GROUPS.index(B.L.DOME_GROUP)
STATES = ("eye inside", "not in view", "hidden", "1 to <25", "25 to <50", "50 to <75", "75 to 100")
INSIDE, NOT_IN_VIEW, HIDDEN, BAND1 = 0, 1, 2, 3
SAVED = {"square": ("full_shared-chords_w6_b16", "full_veg_shared-chords_w12_b16"),
         "east_washington": ("full_shared-chords_w6_b16", "full_veg_shared-chords_w12_b16"),
         "west_washington": ("full_shared-chords_w12_b16", "full_veg_shared-chords_w12_b16"),
         "shoreline_olin": ("full_shared-chords_w12_b16", "full_veg_shared-chords_w12_b16")}
# Distance from the target (ft) of the avenue blocks inside the windows: names and sides in
# docs/field-pilot.md, cross-street distances from the pilot's block list (no site, stratum or prediction).
HELD_OUT = {"east_washington": (2012, 2119), "west_washington": (2411, 3077)}
DEVELOPMENT = {"east_washington": ((1686, 2012), (2119, 2680))}     # West Washington's, 1,095-1,753 ft, is outside
AVENUE = {"east_washington": "East Washington Avenue", "west_washington": "West Washington Avenue"}
CATS = ("not raised", "low", "footprint", "tree-like, clearance supported", "tree-like, unsupported", "solid-like",
        "mixed", "gap", "terrain or removed cell")


# --- states and score -------------------------------------------------------------------------

def share(d, g=DOME):
    ref, vis = d["ref_deg2"][:, g], d["vis_deg2"][:, g]
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where((d["status"] == B.EVALUATED) & (ref > 0), vis / np.where(ref > 0, ref, 1), np.nan)


def score(d):
    """The published score; a hidden dome counts as 0, and NaN means no answer (eye inside or not in view)."""
    f = share(d)
    s = SN.score(f, np.where(np.isfinite(f), d["vis_deg2"][:, DOME], np.nan), 0.60)
    return np.where(np.isfinite(f) & ((f < 0.01) | (d["vis_rays"][:, DOME] < 3)), 0.0, s)


def states(d):
    f = share(d)
    out = np.full(f.size, INSIDE, np.int8)
    out[(d["status"] == B.EVALUATED) & ~np.isfinite(f)] = NOT_IN_VIEW
    seen = np.isfinite(f)
    out[seen] = BAND1 + np.digitize(score(d)[seen], (25.0, 50.0, 75.0))
    out[seen & ((f < 0.01) | (d["vis_rays"][:, DOME] < 3))] = HIDDEN
    return out


def transitions(a, b):
    n = len(STATES)
    m = np.bincount(a.astype(int) * n + b, minlength=n * n).reshape(n, n)
    return {f"{STATES[i]} -> {STATES[j]}": int(m[i, j]) for i in range(n) for j in range(n) if m[i, j]}


def settled(before, variants):
    """Of the observers hidden before: seen in any variant, in every variant, and in the same band in every one."""
    h = before == HIDDEN
    v = np.array([x[h] for x in variants])
    seen = v >= BAND1
    return {"hidden": int(h.sum()), "seen in any": int(seen.any(0).sum()), "seen in all": int(seen.all(0).sum()),
            "seen in all, one band": int((seen.all(0) & (v == v[0]).all(0)).sum())}


def counts(s):
    return {STATES[k]: int((s == k).sum()) for k in range(len(STATES))}


def compare(a, b):
    """b against a, observer by observer. The score change is over observers scored in both."""
    sa, sb, xa, xb = states(a), states(b), score(a), score(b)
    both = np.isfinite(xa) & np.isfinite(xb)
    dx = (xb - xa)[both]
    big = 1e-6
    return {"observers": int(sa.size), "state_or_band_differs": int((sa != sb).sum()), "scored_in_both": int(both.sum()),
            "scored_only_in_second": int((~np.isfinite(xa) & np.isfinite(xb)).sum()),
            "scored_only_in_first": int((np.isfinite(xa) & ~np.isfinite(xb)).sum()),
            "up": int((dx > big).sum()), "down": int((dx < -big).sum()), "up_10_or_more": int((dx >= 10).sum()),
            "down_10_or_more": int((dx <= -10).sum()), "median_change": float(np.median(dx)) if dx.size else None,
            "hidden_to_seen": int(((sa == HIDDEN) & (sb >= BAND1)).sum()),
            "seen_to_hidden": int(((sa >= BAND1) & (sb == HIDDEN)).sum()),
            "inside_to_seen": int(((sa == INSIDE) & (sb >= BAND1)).sum()),
            "inside_to_hidden": int(((sa == INSIDE) & (sb == HIDDEN)).sum())}


def part_shares(a, b):
    """Mean visible share of each part, over observers evaluated in both with the part in view."""
    out = {}
    for g, name in enumerate(B.GROUPS):
        x, y = share(a, g), share(b, g)
        k = np.isfinite(x) & np.isfinite(y)
        out[name] = {"observers": int(k.sum()), "first": float(x[k].mean()), "second": float(y[k].mean())}
    return out


# --- loading ----------------------------------------------------------------------------------

def load(p):
    with np.load(p) as z:
        return {k: z[k] for k in z.files}


def take(d, idx):
    k = np.searchsorted(d["idx"], idx)
    assert np.array_equal(d["idx"][k], idx)
    return {f: (v[k] if f != "groups" else v) for f, v in d.items()}


def observers(cells):
    """Row, column, x, y of every grid observer."""
    a, _, x0, _, e, y0 = cells["transform"]
    R, Q = (m.ravel() for m in np.meshgrid(cells["rows"], cells["cols"], indexing="ij"))
    return R, Q, x0 + a * (Q + 0.5), y0 + e * (R + 0.5)


def target():
    import tomllib
    t = tomllib.loads((B.ROOT / "config/landmark_extent.toml").read_text())["target"]
    return t["x"], t["y"]


def reportable(window, x, y):
    """Observers outside the field pilot's held-out blocks."""
    dx, dy = x - target()[0], y - target()[1]
    if window == "square":                               # quarters centred on a wing: north and west are held out
        return (np.abs(dx) >= np.abs(dy)) & (dx > 0) | (np.abs(dy) > np.abs(dx)) & (dy < 0)
    if window in HELD_OUT:
        lo, hi = HELD_OUT[window]
        d = np.hypot(dx, dy)
        return (d < lo) | (d >= hi)
    return np.ones(x.size, bool)


def corridor(window, x, y):
    """Within 100 ft of the avenue's OSM centrelines (the canopy experiment's rule)."""
    import pyproj
    import shapely
    osm = json.loads((B.ROOT / "data/raw/osm/slice2_overpass.json").read_text())
    to = pyproj.Transformer.from_crs(4326, 7599, always_xy=True).transform
    lines = [shapely.LineString([to(g["lon"], g["lat"]) for g in e["geometry"]]) for e in osm["elements"]
             if e["type"] == "way" and e.get("tags", {}).get("name") == AVENUE[window] and "highway" in e["tags"]]
    return shapely.dwithin(shapely.points(x, y), shapely.unary_union(lines), 100.0)


# --- checks against independent results --------------------------------------------------------

def canopy_checks(window, cells, runs, S):
    """The canopy experiment's saved cells and exact tip lines, where its window overlaps this one."""
    p = B.ROOT / f"data/derived/canopy/{window}.npz"
    if not p.exists():
        return None
    k = load(p)
    a, _, xo, _, _, yo = k["transform"]
    _, _, x0, _, _, y0 = cells["transform"]
    dr, dc = int(round((yo - y0) / a)), int(round((x0 - xo) / a))      # canopy (r, c) = (r + dr, c + dc)
    h, w = cells["cat"].shape
    r0, r1 = max(0, -dr), min(h, k["cat"].shape[0] - dr)
    c0, c1 = max(0, -dc), min(w, k["cat"].shape[1] - dc)
    r0, r1, c0, c1 = r0 + 3, r1 - 3, c0 + 3, c1 - 3                     # 3x3 neighbourhoods differ at a crop's edge
    mine, theirs = cells["cat"][r0:r1, c0:c1], k["cat"][r0 + dr:r1 + dr, c0 + dc:c1 + dc]
    out = {"cells_compared": int(mine.size), "categories_that_differ": int((mine != theirs).sum())}
    grid = {name: np.zeros(k["cat"].shape, np.uint8) for name in ("g0_S0", "g0_S1", "g0_S2", "g0_S2s", "g1_S1")}
    for name, m in grid.items():
        m[k["rows"], k["cols"]] = k[name]
    R, Q, *_ = observers(cells)
    for run, name in (("solid__filled", "g0_S0"), ("trees_removed__filled", "g0_S1"), ("trees_removed__empty", "g1_S1"),
                      ("crown__filled", "g0_S2"), ("crown_strict__filled", "g0_S2s")):
        d = runs[run]
        r, c = R[d["idx"]] + dr, Q[d["idx"]] + dc
        ok = (r >= 0) & (c >= 0) & (r < k["cat"].shape[0]) & (c < k["cat"].shape[1])
        cl = np.zeros(r.size, np.uint8)
        cl[ok] = grid[name][r[ok], c[ok]]
        ev = d["status"] == B.EVALUATED
        seen = d["vis_rays"][:, 0] > 0                                  # any ray reaching the statue band
        out[f"tip line, {run}"] = {
            "observers": int((cl > 0).sum()), "eye_inside_agrees": int(((cl == 5) == ~ev)[cl > 0].sum()),
            "tip_visible": int((ev & (cl == 1)).sum()), "of_which_statue_seen": int((ev & (cl == 1) & seen).sum()),
            "tip_blocked": int((ev & (cl == 2)).sum()), "of_which_statue_not_seen": int((ev & (cl == 2) & ~seen).sum())}
    return out


def nested(lo, hi):
    """Observers where a case with more obstacles sees more of some part (should be none)."""
    ev = (lo["status"] == 0) & (hi["status"] == 0)
    return int((lo["vis_deg2"][ev] > hi["vis_deg2"][ev] + 1e-9).any(axis=1).sum())


# --- examples ---------------------------------------------------------------------------------

def examples(window, a, b, unprotected, crown, S, blockers, where, per=2, seed=20261224):
    """Seeded random picks per kind of outcome, among sampled observers in reportable places. Not the best cases."""
    rng = np.random.default_rng(seed)
    x, y, ok = where
    a, b, u = (take(d, S) for d in (a, b, unprotected))
    sa, sb, xa, xb, xu, xc = states(a), states(b), score(a), score(b), score(u), score(crown)
    keep = ok[S]
    kinds = {"hidden, then seen": (sa == HIDDEN) & (sb >= BAND1), "seen, and at least 10 higher": (sa >= BAND1) & (xb - xa >= 10),
             "hidden in both": (sa == HIDDEN) & (sb == HIDDEN), "eye inside a tree column, then hidden": (sa == INSIDE) & (sb == HIDDEN),
             "eye inside a tree column, then seen": (sa == INSIDE) & (sb >= BAND1),
             "seen and unchanged (within 1)": (sa >= BAND1) & (np.abs(xb - xa) < 1),
             "lower than in the old unprotected bracket by 10 or more": np.nan_to_num(xu - xb) >= 10}
    out = []
    d = np.hypot(x - target()[0], y - target()[1])
    for kind, m in kinds.items():
        c = np.flatnonzero(m & keep)
        for q in rng.permutation(c)[:per]:
            w = np.flatnonzero(blockers["idx"] == S[q])
            by = blockers["by_category"][w[0]] / max(blockers["ref"][w[0]], 1e-12) if w.size else np.zeros(9)
            out.append({"kind": kind, "candidates": int(c.size), "distance_ft": int(round(d[S[q]], -2)),
                        "water": bool(a["water"][q]), "solid": STATES[sa[q]], "trees_removed": STATES[sb[q]],
                        "crown": STATES[states(crown)[q]], "scores": [None if np.isnan(v[q]) else round(float(v[q]), 1)
                                                                      for v in (xa, xc, xb, xu)],
                        "still_hidden_by": {CATS[i]: round(float(by[i]), 2) for i in np.argsort(-by)[:3] if by[i] > 0.02},
                        "x": float(x[S[q]]), "y": float(y[S[q]])})
    return out


def development(window, x, y):
    """Avenue observers in the pilot's development blocks, or the Square's two development quarters."""
    if window == "square":
        return reportable(window, x, y)
    d = np.hypot(x - target()[0], y - target()[1])
    m = np.zeros(x.size, bool)
    for lo, hi in DEVELOPMENT.get(window, ()):
        m |= (d >= lo) & (d < hi)
    return m & corridor(window, x, y) if m.any() else m


def patterns(solid, crown, removed):
    """How many observers each combination of answers has: what a visit there could tell apart."""
    word = np.array(["eye inside", "not in view", "hidden", "seen"])
    k = [word[np.minimum(states(d), BAND1)] for d in (solid, crown, removed)]
    u, n = np.unique([" / ".join(t) for t in zip(*k)], return_counts=True)
    return {str(a): int(b) for a, b in sorted(zip(u, n), key=lambda t: -t[1])}


def lost_to(b):
    tot = b["ref"].sum()
    return {"observers": int(b["idx"].size), "share_lost": float(b["by_category"].sum() / tot),
            "by_first_blocker": {CATS[i]: float(v / tot) for i, v in enumerate(b["by_category"].sum(0)) if v},
            "by_distance_ft": dict(zip(("0-50", "50-100", "100-200", "200-500", "500-1000", "1000+"),
                                       (b["by_distance"].sum(0) / tot).tolist()))}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--saved", type=Path, required=True)
    a = ap.parse_args()
    rep, pooled = {}, {}
    for w, (saved, bracket) in SAVED.items():
        cells = load(OUT / f"cells_{w}.npz")
        runs = {p.name: load(p / "observers.npz") for p in sorted((OUT / "batch" / w).iterdir()) if p.is_dir()}
        old, veg = (load(a.saved / w / r / "observers.npz") for r in (saved, bracket))
        S = cells["sample_cells"]
        base, core = runs["solid__filled"], runs["trees_removed__refilled"]
        assert all(not d["subset_violations"].any() for d in runs.values())
        on = {k: take(d, S) if d["idx"].size > S.size else d for k, d in runs.items()}
        _, _, x, y = observers(cells)
        ok = reportable(w, x, y)
        fields = [f for f in B.FIELDS if f != "seconds"]
        same = {f: bool(np.array_equal(old[f], base[f], equal_nan=old[f].dtype.kind == "f")) for f in fields}
        col = {k: states(d) for k, d in runs.items() if d["idx"].size > S.size}
        gaps = [col[f"trees_removed__{g}"] for g in ("filled", "refilled", "empty")]
        kinds = [col[f"{c}__refilled"] for c in ("trees_narrow", "trees_removed", "trees_broad")]
        differ = lambda s: int(np.any([s[0] != q for q in s[1:]], axis=0).sum())                # noqa: E731
        R = {"states": {k: counts(s) for k, s in col.items()} | {"unprotected (saved)": counts(states(veg))},
             "states_sample": {k: counts(states(d)) for k, d in on.items()},
             "transitions": transitions(col["solid__filled"], col["trees_removed__refilled"]),
             "removed_vs_solid": compare(base, core), "removed_vs_unprotected": compare(veg, core),
             "protection_alone (filled gaps in both)": compare(veg, runs["trees_removed__filled"]),
             "hidden_then_seen": settled(col["solid__filled"], [*gaps, *kinds]),
             "crown_vs_solid": {c: {g: compare(on[f"solid__{g}"], on[f"{c}__{g}"]) for g in ("filled", "empty")}
                                for c in ("crown", "crown_strict")},
             "removed_vs_crown": compare(on["crown__filled"], on["trees_removed__filled"]),
             "removed_vs_solid_sample_filled": compare(on["solid__filled"], on["trees_removed__filled"]),
             "part_shares": part_shares(base, core),
             "part_shares_sample_crown": part_shares(on["solid__filled"], on["crown__filled"]),
             "uncertain": {"observers": int(col["solid__filled"].size),
                           "solid: filled and empty gaps differ": differ([col["solid__filled"], col["solid__empty"]]),
                           "removed: any of three gap rules differ": differ(gaps),
                           "removed: refilled and empty differ": differ(gaps[1:]),
                           "removed: narrow, core or broad differ": differ(kinds)},
             "blockers": {k: lost_to(load(OUT / "batch" / w / f"blockers_{k}.npz"))
                          for k in ("solid__filled", "trees_removed__refilled")},
             "cells": {CATS[i]: int((cells["cat"][~cells["mask"]] == i).sum()) for i in range(8)},
             "tree_like_inside_footprints": int(((cells["cat"] == 2) & (cells["multi_share"] >= 0.5) & ~cells["mask"]).sum()),
             "checks": {"solid equals the saved run": same,
                        "more obstacles never show more": {
                            "solid < removed (filled)": nested(runs["solid__filled"], runs["trees_removed__filled"]),
                            "solid < removed (empty)": nested(runs["solid__empty"], runs["trees_removed__empty"]),
                            "filled < refilled": nested(runs["trees_removed__filled"], core),
                            "narrow < removed": nested(runs["trees_narrow__refilled"], core),
                            "removed < broad": nested(core, runs["trees_broad__refilled"]),
                            "solid < strict crown": nested(on["solid__filled"], on["crown_strict__filled"]),
                            "strict crown < crown": nested(on["crown_strict__filled"], on["crown__filled"]),
                            "crown < removed": nested(on["crown__filled"], on["trees_removed__filled"])},
                        "canopy": canopy_checks(w, cells, runs, S)},
             "examples": examples(w, base, core, veg, on["crown__filled"], S,
                                  load(OUT / "batch" / w / "blockers_trees_removed__refilled.npz"), (x, y, ok))}
        dev = S[development(w, x, y)[S]]
        R["development sample: solid / crown / removed (gaps filled)"] = patterns(
            *(take(on[f"{c}__filled"], dev) for c in ("solid", "crown", "trees_removed")))
        groups = {}
        if w in AVENUE:
            groups["avenue, held-out blocks left out"] = corridor(w, x, y) & ok
        if base["water"].any():
            groups |= {"land": ~base["water"], "lake": base["water"].astype(bool)}
        R["groups"] = {}
        for name, sel in groups.items():
            i, s = np.flatnonzero(sel), S[sel[S]]
            R["groups"][name] = {
                "removed_vs_solid": compare(take(base, i), take(core, i)),
                "states": {k: counts(states(take(runs[k], i))) for k in ("solid__filled", "trees_removed__filled",
                                                                         "trees_removed__refilled", "trees_removed__empty")},
                "states_sample": {k: counts(states(take(on[k], s))) for k in on}}
        rep[w] = R
    (OUT / "report.json").write_text(json.dumps(rep, indent=1, default=float))
    for w, R in rep.items():
        print(f"\n## {w}")
        for k in ("states", "states_sample", "transitions", "removed_vs_solid", "removed_vs_unprotected",
                  "protection_alone (filled gaps in both)", "hidden_then_seen", "crown_vs_solid",
                  "removed_vs_crown", "removed_vs_solid_sample_filled", "part_shares", "part_shares_sample_crown",
                  "uncertain", "blockers", "cells", "tree_like_inside_footprints", "groups", "checks",
                  "development sample: solid / crown / removed (gaps filled)"):
            print(f"{k}: {json.dumps(R[k], default=lambda v: round(float(v), 3))}")
        for e in R["examples"]:
            print({k: v for k, v in e.items() if k not in ("x", "y")})


if __name__ == "__main__":
    main()
