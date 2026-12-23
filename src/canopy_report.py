"""Summaries and figures for the canopy experiment (#11), from saved outputs only.

Reads data/derived/canopy/{experiment.json, traces.json, <window>.npz} and the
Slice 2 manifest (named sightline points). Writes
data/derived/canopy/report.json and PNG figures (local only; not published).

Run: scripts/in-container.sh python -I src/canopy_report.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import ListedColormap  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import canopy as C  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/derived/canopy"
SCEN = ["T", "H", "S0", "S1", "S2", "S2s", "S2t", "S2w"]
NAMES = {1: "visible", 2: "blocked", 3: "unknown", 5: "eye_inside"}


def load(name):
    z = np.load(OUT / f"{name}.npz")
    return {k: z[k] for k in z.files}


def band_table(z, target, tr):
    x = tr[2] + 1.5 * (z["cols"] + 0.5)
    y = tr[5] - 1.5 * (z["rows"] + 0.5)
    d = np.hypot(x - target["x"], y - target["y"])
    out = {}
    for lo, hi in ((500, 1000), (1000, 1500), (1500, 2000), (2000, 2500), (2500, 4000)):
        m = z["land"] & (d >= lo) & (d < hi)
        if m.sum() < 100:
            continue
        out[f"{lo}-{hi} ft"] = {"cells": int(m.sum()),
                                **{s: round(float((z[f"cls_{s}"][m] == 1).mean()), 4) for s in SCEN}}
    return out


def first_blocker(z):
    """Nearest-blocker distance (gaps filled) for S0 lines blocked only by vegetation-like
    cells, under S0 and, where still blocked, under S2."""
    m0 = z["mask_S0"].astype(np.int64)
    vbits = (1 << C.C_VEG_SUP) | (1 << C.C_VEG_UNSUP)
    only_veg = z["land"] & (z["g0_S0"] == 2) & ((m0 & ~vbits) == 0)
    still = only_veg & (z["g0_S2"] == 2)
    q = lambda a: np.percentile(a, [10, 50, 90]).round(1).tolist() if a.size else None  # noqa: E731
    return {"S0_only_vegetation_blocked": int(only_veg.sum()),
            "S0_nearest_blocker_ft_p10_p50_p90": q(z["first_S0"][only_veg]),
            "S2_still_blocked": int(still.sum()),
            "S2_nearest_blocker_ft_p10_p50_p90": q(z["first_S2"][still]),
            "S2_still_blocked_nearest_within_100ft": int((z["first_S2"][still] <= 100).sum())}


def named_points(windows, z_by, target):
    man = json.loads((ROOT / "data/derived/slice2/manifest.json").read_text())
    out = []
    for p in man["results"]["sightlines"]:
        for n, z in z_by.items():
            tr = z["transform"]
            c0, r0 = int(round((tr[2] - 814500.0) / 1.5)), int(round((486000.0 - tr[5]) / 1.5))
            hit = np.flatnonzero((z["rows"] + r0 == p["row"]) & (z["cols"] + c0 == p["col"]))
            if hit.size:
                i = hit[0]
                out.append({"point": p["key"], "window": n,
                            **{s: NAMES.get(int(z[f"cls_{s}"][i]), "?") for s in SCEN}})
    return out


def window_figure(name, z, path):
    shape = z["inwin"].shape
    cols = {s: np.zeros(shape, np.uint8) for s in ("S0", "S1", "S2", "S2s", "H")}
    for s in cols:
        cols[s][z["rows"], z["cols"]] = z[f"cls_{s}"]
    ys, xs = np.nonzero(z["inwin"])
    sl = (slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1))
    cmap = ListedColormap(["#ffffff", "#2b83ba", "#d7191c", "#c2009f", "#888888", "#1a9641"])
    fig, ax = plt.subplots(1, 6, figsize=(24, 5.5))
    for a, (s, arr) in zip(ax, [("S0", cols["S0"]), ("H footprints only", cols["H"]), ("S1 vegetation transparent", cols["S1"]),
                                ("S2 crown interval", cols["S2"]), ("S2s strict support", cols["S2s"])]):
        a.imshow(arr[sl], cmap=cmap, vmin=0, vmax=5, interpolation="nearest")
        a.set_title(s, fontsize=10)
        a.set_axis_off()
    catc = ListedColormap(["#ffffff", "#bbbbbb", "#444444", "#1a9641", "#a6d96a", "#fdae61", "#d7191c", "#c2009f"])
    ax[5].imshow(z["cat"][sl], cmap=catc, vmin=0, vmax=7, interpolation="nearest")
    ax[5].set_title("evidence category", fontsize=10)
    ax[5].set_axis_off()
    fig.suptitle(f"{name}: blue visible, red blocked, magenta unknown, green eye inside | categories: dark footprint, "
                 "green vegetation-like (supported), light green (unsupported), orange solid-like, red mixed, "
                 "magenta gap", fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def trace_figure(traces, path):
    sel = []
    for g in ("S0 blocked -> S2 visible", "S0 eye inside -> S2 visible (observer under a crown)",
              "S0 blocked, S1 visible, S2 still blocked", "blocked in every vegetation scenario"):
        for w in ("east_washington", "west_washington"):
            t = [e for e in traces if e["group"] == g and e["window"] == w]
            if t:
                sel.append(t[0])
    fig, ax = plt.subplots(len(sel), 1, figsize=(11, 2.6 * len(sel)))
    for a, e in zip(np.atleast_1d(ax), sel):
        b0 = e["S0"]["blocking_cells"]
        b2 = {(c["from_eye_ft"]) for c in e["S2"]["blocking_cells"]}
        xmax = max([c["from_eye_ft"] for c in b0] + [60]) * 1.1
        xs = np.linspace(0, xmax, 50)
        # line height above local ground is recorded only at blocking cells; draw those points
        for c in b0:
            x = c["from_eye_ft"]
            a.plot([x, x], [0, c["top_ft"] or 0], color="#bbbbbb", lw=2)
            if c["crown_base_3x3_ft"] is not None and c["category"].startswith("vegetation-like, clearance supported"):
                a.plot([x, x], [c["crown_base_3x3_ft"], c["top_ft"]], color="#1a9641", lw=2)
            hs = [h for h in c["return_heights_ft"]]
            a.scatter([x] * len(hs), hs, s=5, color="k", zorder=3)
            a.scatter([x], [c["line_above_ground_ft"]], s=14, color="#d7191c" if x in b2 else "#2b83ba", zorder=4)
        a.set_xlim(0, xmax)
        a.set_ylabel("ft above DEM")
        a.set_title(f"{e['window']} | {e['group']} | {e['S0']['distance_ft']:.0f} ft from target | classes "
                    + " ".join(f"{s}={NAMES.get(e['classes'][s], '?')[:3]}" for s in ("S0", "S1", "S2", "S2s")),
                    fontsize=8)
        del xs
    np.atleast_1d(ax)[-1].set_xlabel("distance from the eye (ft), S0 blocking cells only: grey S0 column, green S2 crown "
                                     "interval, black returns, dot = sight line (red: still blocks in S2)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def main():
    R = json.loads((OUT / "experiment.json").read_text())
    traces = json.loads((OUT / "traces.json").read_text())
    target = R["parameters"]["target"]
    z_by = {n: load(n) for n in R["windows"]}
    rep = {"distance_bands_visible_share": {}, "vegetation_blocked_lines": {}, "named_points": None,
           "share_of_only_vegetation_blocked_opened": {}}
    for n, z in z_by.items():
        rep["distance_bands_visible_share"][n] = band_table(z, target, z["transform"])
        rep["vegetation_blocked_lines"][n] = first_blocker(z)
        w = R["windows"][n]
        only = w["S0_blockers_gaps_filled_land"]["only vegetation-like"]
        rep["share_of_only_vegetation_blocked_opened"][n] = {
            s: round(w["transitions_from_S0_land"][s].get("blocked->visible", 0) / only, 3) if only else None
            for s in ("S1", "S2", "S2s", "S2t", "S2w")}
        window_figure(n, z, OUT / f"fig_{n}.png")
    rep["named_points"] = named_points(R["windows"], z_by, target)
    trace_figure(traces, OUT / "fig_traces.png")
    (OUT / "report.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
