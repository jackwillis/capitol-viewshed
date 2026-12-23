"""Exploratory scores over completed batch windows, from saved solid angles only (#13).

Same score as landmark_rank.py (dome group; weights 0.25 / 0.60 / 0.85). Nothing is rendered:
it reads each run's observers.npz. Observers whose eye is inside the surface, in the Capitol
mask, or with no reference silhouette are counted, not scored. Water-tagged observers are
reported separately. Desk research only; not a field result or a measure of view quality.

Run: scripts/in-container.sh python -I src/landmark_window_scores.py square=full_shared-chords_w6_b16 ...
Writes data/derived/landmark_extent/review/window_scores.{json,md} (gitignored).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import landmark_batch as B  # noqa: E402
import landmark_rank as LR  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BATCH = ROOT / "data/derived/landmark_extent/batch"


def avg_rank(a):
    """Ranks with ties given their average rank."""
    u, inv, cnt = np.unique(np.round(a, 9), return_inverse=True, return_counts=True)
    start = np.concatenate([[0], np.cumsum(cnt)[:-1]])
    return (start + (cnt - 1) / 2.0)[inv]


def spearman(a, b):
    return float(np.corrcoef(avg_rank(a), avg_rank(b))[0, 1]) if len(a) > 2 else float("nan")


def top_set(v, share):
    """Indices scoring at least the score at the top `share`, ties included."""
    n = max(1, int(round(share * len(v))))
    cut = np.sort(v)[::-1][n - 1] - 1e-9
    return set(np.flatnonzero(v >= cut).tolist())


def jaccard(a, b):
    return len(a & b) / len(a | b) if a | b else float("nan")


def load(window, run):
    d = dict(np.load(BATCH / window / run / "observers.npz"))
    spec = json.loads((BATCH / window / run / "run.json").read_text())["spec"]
    return d, spec


def scores(d):
    g = B.GROUPS.index(LR.DOME_GROUP)
    ev = d["status"] == B.EVALUATED
    ref, vis = d["ref_deg2"][:, g], d["vis_deg2"][:, g]
    ok = ev & (ref > 0)
    f = np.where(ok, vis / np.where(ok, ref, 1), np.nan)
    S = {f"{w:.2f}": np.where(ok, 100 * (w * f + (1 - w) * (1 - np.exp(-vis / LR.SIZE_SCALE_DEG2))), np.nan)
         for w in LR.WEIGHTS}
    return ev, ok, f, vis, S


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs", nargs="+", help="window=run_directory[,bracket_run_directory]")
    a = ap.parse_args()
    out, pooled = {"weights": list(LR.WEIGHTS), "windows": {}}, []
    for item in a.runs:
        window, runs = item.split("=")
        run, _, bracket = runs.partition(",")
        d, spec = load(window, run)
        ev, ok, f, vis, S = scores(d)
        water = d["water"].astype(bool)
        W = {"run": f"{window}/{run}", "run_key": json.loads((BATCH / window / run / "run.json").read_text())["run_key"],
             "window": spec["window"], "scenario": spec["scenario"], "grid_cells": int(d["idx"].size),
             "observers": {"evaluated": int(ev.sum()), "eye inside": int((d["status"] == B.EYE_INSIDE).sum()),
                           "in Capitol mask": int((d["status"] == B.IN_MASK).sum()),
                           "no reference silhouette": int((ev & ~ok).sum()), "scored": int(ok.sum()),
                           "scored on water": int((ok & water).sum()),
                           "dome group at least 1% visible": int((ok & (f >= 0.01)).sum())},
             "by_weight": {}}
        for w, s in S.items():
            v = s[ok]
            W["by_weight"][w] = {"p50": float(np.percentile(v, 50)), "p90": float(np.percentile(v, 90)),
                                 "max": float(v.max()), "share_ge_50": float((v >= 50).mean())}
            for k in np.flatnonzero(ok):
                pooled.append((w, window, int(d["idx"][k]), float(s[k])))
        lo, hi = S["0.25"][ok], S["0.85"][ok]
        t_lo, t_hi = top_set(lo, 0.01), top_set(hi, 0.01)
        vis_ = (lo > 0) | (hi > 0)
        W["weight_sensitivity"] = {"spearman_w025_vs_w085": spearman(lo, hi),
                                   "spearman_w025_vs_w085_visible_only": spearman(lo[vis_], hi[vis_]),
                                   "visible_n": int(vis_.sum()),
                                   "top1pct_jaccard_w025_vs_w085": jaccard(t_lo, t_hi),
                                   "top1pct_set_sizes_with_ties": [len(t_lo), len(t_hi)]}
        if bracket:
            d2, spec2 = load(window, bracket)
            if not np.array_equal(d2["idx"], d["idx"]):
                raise SystemExit("bracket run has another observer grid")
            _, ok2, _, _, S2 = scores(d2)
            both = ok & ok2                         # the same cohort in both scenarios
            W["bracket"] = {"run": f"{window}/{bracket}", "scenario": spec2["scenario"], "cohort": int(both.sum()),
                            "scored_only_in_bracket": int((ok2 & ~ok).sum()), "by_weight": {}}
            for w in S:
                x, y = S[w][both], S2[w][both]
                top_x, top_y = top_set(x, 0.1), top_set(y, 0.1)
                W["bracket"]["by_weight"][w] = {
                    "spearman_baseline_vs_bracket": spearman(x, y),
                    "spearman_visible_in_either": spearman(x[(x > 0) | (y > 0)], y[(x > 0) | (y > 0)]), "top10pct_set_sizes_with_ties": [len(top_x), len(top_y)],
                    "top10pct_jaccard": jaccard(top_x, top_y), "median_score_change": float(np.median(y - x)),
                    "share_score_up_10_or_more": float(((y - x) >= 10).mean())}
        out["windows"][window] = W
    # Pooled top 1% at each weight: which windows supply the best-scoring observers.
    out["pooled_top1pct"] = {}
    for w in (f"{x:.2f}" for x in LR.WEIGHTS):
        rows = [p for p in pooled if p[0] == w]
        v = np.array([p[3] for p in rows])
        top = top_set(v, 0.01)
        share = {}
        for i in top:
            share[rows[i][1]] = share.get(rows[i][1], 0) + 1
        out["pooled_top1pct"][w] = {"n_with_ties": len(top), "nominal_n": max(1, int(round(0.01 * len(rows)))),
                                    "by_window": share, "threshold_score": float(min(v[list(top)]))}
    rv = ROOT / "data/derived/landmark_extent/review"
    rv.mkdir(parents=True, exist_ok=True)
    (rv / "window_scores.json").write_text(json.dumps(out, indent=1))
    L = ["# Window scores from saved solid angles (exploratory, desk research)", "",
         "Dome-group score, same formula and weights as rank_review.md. Scored = evaluated with a reference "
         "silhouette. Not a field result.", "",
         "| Window | run | evaluated | scored (on water) | ≥1% visible | " +
         " | ".join(f"p50 / p90 / max w={w}" for w in out["pooled_top1pct"]) + " | Spearman w.25 vs w.85 (all / visible only) | top-1% Jaccard (ties incl.) |",
         "|---|---|---:|---:|---:|" + "---|" * 3 + "---|---:|"]
    for k, W in out["windows"].items():
        o = W["observers"]
        L.append(f"| {k} | {W['run'].split('/')[1]} | {o['evaluated']} | {o['scored']} ({o['scored on water']}) | "
                 f"{o['dome group at least 1% visible']} | " + " | ".join(
                     f"{b['p50']:.0f} / {b['p90']:.0f} / {b['max']:.0f}" for b in W["by_weight"].values())
                 + f" | {W['weight_sensitivity']['spearman_w025_vs_w085']:.3f} / "
                   f"{W['weight_sensitivity']['spearman_w025_vs_w085_visible_only']:.3f} | "
                   f"{W['weight_sensitivity']['top1pct_jaccard_w025_vs_w085']:.0%} "
                   f"(sets {W['weight_sensitivity']['top1pct_set_sizes_with_ties']}) |")
    L += ["", "Pooled top 1% of scored observers across these windows:", ""]
    for w, p in out["pooled_top1pct"].items():
        L.append(f"- w={w}: {p['n_with_ties']} observers with ties (nominal {p['nominal_n']}), threshold score "
                 f"{p['threshold_score']:.1f}: {p['by_window']}")
    br = [(k, W["bracket"]) for k, W in out["windows"].items() if "bracket" in W]
    if br:
        L += ["", "Vegetation-removal bracket (sensitivity check, not a vegetation model), same cohort in both:", "",
              "| Window | cohort | " + " | ".join(f"w={w}: Spearman all / visible-in-either / top-10% Jaccard / median Δ / Δ≥10"
                                                   for w in out["pooled_top1pct"]) + " |",
              "|---|---:|" + "---|" * len(out["pooled_top1pct"])]
        for k, b in br:
            L.append(f"| {k} | {b['cohort']} | " + " | ".join(
                f"{v['spearman_baseline_vs_bracket']:.2f} / {v['spearman_visible_in_either']:.2f} / {v['top10pct_jaccard']:.0%} / {v['median_score_change']:+.0f} / "
                f"{v['share_score_up_10_or_more']:.0%}" for v in b["by_weight"].values()) + " |")
    (rv / "window_scores.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
