"""Review of the full-area exact solid-column run against GDAL's, from saved outputs.

Checks, all from files listed in their manifests:
  coverage     every cell classified (no code 0), counts per class, land and all;
  invariants   eye-inside identical to GDAL's (same per-scenario test at the
               observer's own cell); unknown exactly where the two scenarios
               differ; no cell visible with gaps filled but blocked with gaps empty;
  consistency  the 'gaps filled' class agrees with the earlier, independent
               complete window passes and with every sampled line in
               solid_column.json (same exact method, separate runs);
  changes      GDAL -> exact transition counts (all and land), both directions;
  windows      class counts in the two review windows, GDAL and exact;
  sightlines   the Slice 2 named points: GDAL class and exact class.

Run: scripts/in-container.sh python -I src/solid_column_review.py
Writes data/derived/solid_column/review.json.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import rasterio

sys.path.insert(0, str(Path(__file__).resolve().parent))
import handoff  # noqa: E402
import viewshed as vs  # noqa: E402
from solid_column import WINDOWS  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NAMES = {0: "not computed", vs.VISIBLE: "visible", vs.BLOCKED: "blocked", vs.UNKNOWN: "unknown",
         vs.OUT_OF_RANGE: "out of range", vs.INSIDE: "eye inside"}


def read(p, band=1):
    with rasterio.open(p) as d:
        return d.read(band), d.transform


def main():
    s2, sc = ROOT / "data/derived/slice2", ROOT / "data/derived/solid_column"
    man = json.loads((sc / "manifest.json").read_text())
    for name, rec in man["outputs"].items():
        if handoff.sha256(sc / name) != rec["sha256"]:
            raise SystemExit(f"{name} differs from the solid-column manifest")
    if handoff.sha256(s2 / "manifest.json") != man["inputs"]["slice2_manifest"]["sha256"]:
        raise SystemExit("the Slice 2 manifest changed since the solid-column run")
    ex, tr = read(sc / "solid_classes_1.5ft.tif")
    hi, _ = read(sc / "solid_scenario_classes_1.5ft.tif", 1)
    lo, _ = read(sc / "solid_scenario_classes_1.5ft.tif", 2)
    gd, _ = read(s2 / "surface_classes_1.5ft.tif")
    land = ~np.load(ROOT / "data/derived/slice1/_water.npy")
    rep = {"solid_column_manifest_sha256": handoff.sha256(sc / "manifest.json"),
           "run": man["run"], "model": man["model"]}

    def counts(a, m=None):
        v = a if m is None else a[m]
        return {NAMES[k]: int((v == k).sum()) for k in NAMES if (v == k).any() or k != 0}

    rep["counts"] = {"exact_all": counts(ex), "gdal_all": counts(gd), "exact_land": counts(ex, land),
                     "gdal_land": counts(gd, land), "cells": int(ex.size), "land_cells": int(land.sum())}
    inv = {
        "cells_not_computed": int((ex == 0).sum()),
        "eye_inside_differs_from_gdal": int(((ex == vs.INSIDE) != (gd == vs.INSIDE)).sum()),
        "unknown_not_where_scenarios_differ": int(((ex == vs.UNKNOWN) != (hi != lo)).sum()),
        "visible_gaps_filled_but_blocked_gaps_empty": int(((hi == vs.VISIBLE) & (lo == vs.BLOCKED)).sum()),
        "out_of_range_cells": int((ex == vs.OUT_OF_RANGE).sum()),
    }
    rep["invariants"] = inv
    # Consistency with the earlier complete window passes (gaps filled; GDAL-known cells only).
    win = {}
    for name, b in WINDOWS.items():
        tag = "downtown" if name.startswith("downtown") else "east_isthmus"
        comp, wt = read(s2 / f"solid_column_window_{tag}.tif")
        c0, r0 = int(round((wt.c - tr.c) / tr.a)), int(round((tr.f - wt.f) / tr.a))
        sub = (slice(r0, r0 + comp.shape[0]), slice(c0, c0 + comp.shape[1]))
        h = hi[sub]
        m = comp > 0
        exact_vis_then = np.isin(comp, (1, 3))
        agree = ((h == vs.VISIBLE) == exact_vis_then) & m & (h != vs.INSIDE)
        win[name] = {"cells_compared": int((m & (h != vs.INSIDE)).sum()),
                     "gaps_filled_class_agrees_with_window_pass": int(agree.sum()),
                     "gdal": counts(gd[sub]), "exact": counts(ex[sub])}
    rep["windows"] = win
    sc_json = json.loads((s2 / "solid_column.json").read_text())
    same = [(hi[l["row"], l["col"]] == vs.BLOCKED) == (l["exact"] == "blocked") for l in sc_json["lines"]
            if hi[l["row"], l["col"]] != vs.INSIDE]
    rep["sampled_lines"] = {"lines": len(same), "gaps_filled_class_agrees": int(sum(same))}
    # Transitions.
    trans = {}
    for lab, m in (("all", np.ones(ex.shape, bool)), ("land", land)):
        t = {}
        for g in NAMES:
            for e in NAMES:
                n = int(((gd == g) & (ex == e) & m).sum())
                if n:
                    t[f"{NAMES[g]} -> {NAMES[e]}"] = n
        gv, gb = int(((gd == vs.VISIBLE) & m).sum()), int(((gd == vs.BLOCKED) & m).sum())
        trans[lab] = {"matrix": t,
                      "gdal_visible_to_blocked_share": t.get("visible -> blocked", 0) / max(gv, 1),
                      "gdal_blocked_to_visible_share": t.get("blocked -> visible", 0) / max(gb, 1),
                      "gdal_visible_to_unknown_share": t.get("visible -> unknown", 0) / max(gv, 1),
                      "cells_changed_share": float(((gd != ex) & m).sum() / m.sum())}
    rep["transitions"] = trans
    man2 = json.loads((s2 / "manifest.json").read_text())
    rep["sightlines"] = [{"key": p["key"], "group": p["group"], "distance_ft": round(p["distance_ft"]),
                          "gdal": NAMES[int(gd[p["row"], p["col"]])], "exact": NAMES[int(ex[p["row"], p["col"]])]}
                         for p in man2["results"]["sightlines"]]
    (sc / "review.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps({k: rep[k] for k in ("counts", "invariants", "sampled_lines", "transitions")}, indent=1))
    print(json.dumps(rep["windows"], indent=1))
    for s in rep["sightlines"]:
        flag = "" if s["gdal"] == s["exact"] else "   <- changed"
        print(f"  {s['key'][:45]:45s} {s['distance_ft']:>6} ft  {s['gdal']:>10} -> {s['exact']}{flag}")


if __name__ == "__main__":
    main()
