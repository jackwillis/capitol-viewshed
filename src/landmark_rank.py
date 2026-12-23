"""Exploratory view-score sensitivity over saved landmark measurements (#13). Desk research only.

    score = 100 * (w * visible_fraction + (1 - w) * (1 - exp(-visible_deg2 / 5)))

visible_fraction and visible_deg2 are the dome group's (statue to drum) share of the reference
silhouette and its visible solid angle, from a saved run. Nothing is recomputed. The score is
illustrative: it is not a probability of recognition or a measure of view quality.

Every scenario ranks the same cohort: the viewpoints with a dome-group measurement in all the
scenarios compared. The others (eye inside the surface, no reference silhouette because the
building hides the whole dome group, or no measurement) stay in the table with their status.
The vegetation-removal scenario is a sensitivity bracket, not a vegetation model.

Run: python3 src/landmark_rank.py [--record data/derived/landmark_extent/landmark_extent.json]
Writes data/derived/landmark_extent/review/ (gitignored). Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOME_GROUP = "dome group (statue to drum)"
WEIGHTS = (0.25, 0.60, 0.85)
SIZE_SCALE_DEG2 = 5.0
BASE = "gaps filled"
VEG = "gaps filled, vegetation-like columns removed"
SHORT = {"gaps filled": "filled", "gaps empty": "empty", VEG: "veg-removed bracket"}


def score(fraction: float, visible_deg2: float, w: float) -> float:
    return 100.0 * (w * fraction + (1.0 - w) * (1.0 - math.exp(-visible_deg2 / SIZE_SCALE_DEG2)))


def competition_rank(values: dict) -> dict:
    """1 + the number of strictly better values (ties share the best rank)."""
    return {k: 1 + sum(1 for o in values.values() if o > v + 1e-9) for k, v in values.items()}


def measurement(vp: dict, scenario: str) -> dict:
    """Status and dome-group numbers of one viewpoint in one scenario."""
    ext = vp.get("extent", {}).get(scenario)
    if ext is None:
        inside = vp.get("eye_inside", {}).get(scenario)
        return {"status": "eye inside the surface" if inside else "no measurement"}
    q = ext["parts"][DOME_GROUP]
    if q["fraction"] is None:
        return {"status": "no reference silhouette (the building hides the whole dome group)",
                "ref_deg2": q["ref_deg2"]}
    return {"status": "measured", "fraction": q["fraction"], "visible_deg2": q["visible_deg2"],
            "ref_deg2": q["ref_deg2"], "subset_violations": ext.get("subset_violations")}


def review(viewpoints: list, scenarios: list, weights=WEIGHTS) -> dict:
    rows = []
    for vp in viewpoints:
        rows.append({"name": vp["name"], "group": vp.get("group"),
                     "distance_ft": vp.get("distance_to_axis_ft"),
                     "tip": vp.get("tip_baseline", {}),
                     "scenarios": {s: measurement(vp, s) for s in scenarios}})
    cohort = [r["name"] for r in rows if all(m["status"] == "measured" for m in r["scenarios"].values())]
    by = {r["name"]: r for r in rows}
    for s in scenarios:
        for w in weights:
            vals = {n: score(by[n]["scenarios"][s]["fraction"], by[n]["scenarios"][s]["visible_deg2"], w)
                    for n in cohort}
            ranks = competition_rank(vals)
            for n in cohort:
                m = by[n]["scenarios"][s]
                m.setdefault("score", {})[f"{w:.2f}"] = vals[n]
                m.setdefault("rank", {})[f"{w:.2f}"] = ranks[n]
    moves = []
    for n in cohort:
        r = by[n]
        base_ranks = [r["scenarios"][BASE]["rank"][f"{w:.2f}"] for w in weights]
        mv = {"name": n, "weight_rank_range": max(base_ranks) - min(base_ranks), "ranks_baseline": base_ranks}
        if VEG in scenarios:
            veg = [r["scenarios"][VEG]["rank"][f"{w:.2f}"] for w in weights]
            mv["ranks_veg_bracket"] = veg
            mv["veg_bracket_rank_change"] = [b - v for b, v in zip(base_ranks, veg)]   # + = moves up
            mv["veg_bracket_max_abs_change"] = max(abs(d) for d in mv["veg_bracket_rank_change"])
            mv["veg_bracket_score_change"] = [r["scenarios"][VEG]["score"][f"{w:.2f}"]
                                              - r["scenarios"][BASE]["score"][f"{w:.2f}"] for w in weights]
        if "gaps empty" in scenarios:
            emp = [r["scenarios"]["gaps empty"]["rank"][f"{w:.2f}"] for w in weights]
            mv["gaps_empty_max_abs_change"] = max(abs(b - e) for b, e in zip(base_ranks, emp))
        moves.append(mv)
    return {"weights": list(weights), "scenarios": scenarios, "cohort": cohort, "cohort_size": len(cohort),
            "excluded": {r["name"]: {s: m["status"] for s, m in r["scenarios"].items()}
                         for r in rows if r["name"] not in cohort},
            "rows": rows, "moves": moves}


def markdown(rev: dict, source: dict) -> str:
    ws = [f"{w:.2f}" for w in rev["weights"]]
    L = ["# Exploratory view-score sensitivity (desk research, #13)", "",
         f"Source: `{source['path']}` (sha256 {source['sha256'][:16]}…, generated {source.get('generated_utc')}, "
         f"landmark_extent.py {str(source.get('code', ''))[:12]}…).",
         "score = 100 × (w × visible fraction + (1 − w) × (1 − exp(−visible deg² / 5))), dome group (statue to drum).",
         f"Ranks are among the same {rev['cohort_size']} viewpoints in every scenario (1 = highest score; ties share "
         "a rank). The vegetation-removal scenario is a sensitivity bracket, not a vegetation model. "
         "Not a field result; not a measure of beauty.", ""]
    for s in rev["scenarios"]:
        L += [f"## {s}", "", "| Viewpoint | tip line | dome group visible | visible deg² | "
              + " | ".join(f"score / rank w={w}" for w in ws) + " |",
              "|---|---|---:|---:|" + "---:|" * len(ws)]
        rows = sorted(rev["rows"], key=lambda r: (r["scenarios"][s].get("rank", {}).get(ws[1], 10**6), r["name"]))
        for r in rows:
            m = r["scenarios"][s]
            if m["status"] == "measured":
                cells = [f"{m['fraction']:.0%}", f"{m['visible_deg2']:.2f}"] + [
                    f"{m['score'][w]:.0f} / {m['rank'][w]}" for w in ws]
            else:
                cells = [m["status"], ""] + ["" for _ in ws]
            L.append(f"| {r['name']} | {r['tip'].get(s)} | " + " | ".join(cells) + " |")
        L.append("")
    L += ["## Largest rank movements", "", "| Viewpoint | baseline ranks (w " + ", ".join(ws)
          + ") | range over weights | veg-bracket ranks | veg-bracket rank change (+ up) | "
          "own score change in the bracket | gaps-empty max rank change |",
          "|---|---|---:|---|---|---|---:|"]
    for mv in sorted(rev["moves"], key=lambda m: -(m["weight_rank_range"] + m.get("veg_bracket_max_abs_change", 0))):
        L.append(f"| {mv['name']} | {mv['ranks_baseline']} | {mv['weight_rank_range']} | {mv.get('ranks_veg_bracket')} | "
                 f"{mv.get('veg_bracket_rank_change')} | "
                 + ("" if "veg_bracket_score_change" not in mv else
                    "[" + ", ".join(f"{d:+.0f}" for d in mv["veg_bracket_score_change"]) + "]")
                 + f" | {mv.get('gaps_empty_max_abs_change')} |")
    L += ["", "A rank change with an own score change near 0 is passive: other viewpoints moved past this one. "
          "Scores within about 1 point of 100 differ only in the last digits, so their order is not meaningful."]
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record", type=Path, default=ROOT / "data/derived/landmark_extent/landmark_extent.json")
    ap.add_argument("--out", type=Path, default=ROOT / "data/derived/landmark_extent/review")
    a = ap.parse_args()
    raw = a.record.read_bytes()
    rec = json.loads(raw)
    scen = [s for s in ("gaps filled", "gaps empty", VEG)
            if any(s in v.get("extent", {}) or s in v.get("eye_inside", {}) for v in rec["viewpoints"])]
    rev = review(rec["viewpoints"], scen)
    try:
        path = str(a.record.resolve().relative_to(ROOT))
    except ValueError:
        path = str(a.record)
    source = {"path": path, "sha256": hashlib.sha256(raw).hexdigest(),
              "generated_utc": rec.get("generated_utc"),
              "code": (rec.get("code_sha256") or {}).get("src/landmark_extent.py"), "inputs": rec.get("inputs")}
    rev["source"] = source
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "rank_review.json").write_text(json.dumps(rev, indent=1))
    (a.out / "rank_review.md").write_text(markdown(rev, source))
    print(f"wrote {a.out / 'rank_review.md'} and rank_review.json: cohort {rev['cohort_size']}, "
          f"{len(rev['excluded'])} kept with status")


if __name__ == "__main__":
    main()
