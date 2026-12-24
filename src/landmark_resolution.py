"""Bounded 1.5 ft vs 3 ft comparison of the landmark metrics on matched observers (#13). Research only.

The batch runner, engine, model and observers are unchanged; only the surveyed surface outside the
Capitol mask is replaced (the Capitol and the restored statue stay at 1.5 ft):

- "3 ft max": the Slice 2 gaps-filled surface max-pooled to the 3 ft lattice (2 x 2, aligned with the
  study grid). This is how a maximum-surface-height raster represents obstacles: thin ones widen and
  gaps narrower than 3 ft close.
- "3 ft min": min-pooled. The optimistic bound: obstacles narrower than 3 ft vanish. The spread
  between max and min is the sensitivity to sub-3 ft features.
- "vendor 3 ft": the contractor's 3 ft maximum-surface-height raster, processed as the US 151 strip
  processed it (corridor_run.Sources.surface in check mode), on windows whose whole read area has
  vendor tiles.

The baseline is the window's verified fixed sample (same observers, same run key as its batch run).
Each variant is a separate run directory under data/derived/landmark_extent/resolution/ with the
variant named in its scenario, so its run key differs from the baseline's.

Run: scripts/in-container.sh python -I src/landmark_resolution.py --windows square,east_washington \
         --variants "3 ft max,3 ft min" --workers 4
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import landmark_batch as B    # noqa: E402
import landmark_extent as L   # noqa: E402

OUT = ROOT / "data/derived/landmark_extent/resolution"
GX, GY = 814500.0, 486000.0     # study grid origin; the 3 ft lattice is aligned with it
TIP_UNKNOWN = 3


def pooled(P, how):
    """The surface outside the Capitol mask pooled 2 x 2 on the 3 ft lattice; the Capitol unchanged."""
    src = np.where(P.mask, P.dem, P.full).astype(np.float32)        # Capitol heights never leak out
    ro = int(round((GY - P.tr.f) / 1.5)) % 2
    co = int(round((P.tr.c - GX) / 1.5)) % 2
    a = src[ro:, co:]
    h, w = (a.shape[0] // 2) * 2, (a.shape[1] // 2) * 2
    blk = a[:h, :w].reshape(h // 2, 2, w // 2, 2)
    p = blk.max(axis=(1, 3)) if how == "max" else blk.min(axis=(1, 3))
    out = src.copy()
    out[ro:ro + h, co:co + w] = np.repeat(np.repeat(p, 2, 0), 2, 1)
    return np.where(P.mask, P.full, np.fmax(out, P.dem)).astype(np.float32)


def vendor(P, allow_holes=False):
    """The vendor 3 ft surface (strip processing), on P's 1.5 ft grid; the Capitol unchanged.

    With allow_holes, cells in missing vendor tiles take P.full (the 1.5 ft surface) and the hole mask is
    returned too, so callers can flag observers whose sightlines cross a hole."""
    import corridor_pilot as CP
    import corridor_run as CR
    plan = json.loads((CR.OUT / "plan.json").read_text())
    fetch = json.loads((CR.OUT / "fetch.json").read_text())
    S = CR.Sources(plan, fetch)
    S.force_mshr = True
    out = np.full(P.full.shape, np.nan, np.float32)
    H, W = out.shape
    x0, y1 = P.tr.c, P.tr.f
    x1, y0 = x0 + W * 1.5, y1 - H * 1.5
    xs = np.r_[np.arange(x0, x1, CP.TILE / 2), x1 - 0.1]
    ys = np.r_[np.arange(y0, y1, CP.TILE / 2), y1 - 0.1]
    names = {CP.tile_of(x, y)[0] for x in xs for y in ys}
    for n in sorted(names):
        tx, ty = CP.tile_origin(n)
        if tx >= x1 or ty >= y1 or tx + CP.TILE <= x0 or ty + CP.TILE <= y0:
            continue
        t = S.surface(n, "gaps filled")
        if t is None:
            if allow_holes:
                continue
            raise SystemExit(f"vendor tile {n} missing: this window cannot be compared")
        r0 = int(round((y1 - (ty + CP.TILE)) / 1.5)); c0 = int(round((tx - x0) / 1.5))
        rs, cs = max(0, r0), max(0, c0)
        re, ce = min(H, r0 + t.shape[0]), min(W, c0 + t.shape[1])
        out[rs:re, cs:ce] = t[rs - r0:re - r0, cs - c0:ce - c0]
    holes = np.isnan(out) & ~P.mask
    if holes.any() and not allow_holes:
        raise SystemExit("vendor surface has holes in this window")
    out = np.where(holes, P.full, out)
    surf = np.where(P.mask, P.full, np.fmax(out, P.dem)).astype(np.float32)
    return (surf, holes) if allow_holes else surf


def classes(d):
    """The snapshot's per-observer classes (landmark_snapshot.ingest rules)."""
    G = B.GROUPS.index(L.DOME_GROUP)
    ev = d["status"] == 0
    ref, vis, vr = d["ref_deg2"][:, G], d["vis_deg2"][:, G], d["vis_rays"][:, G]
    frac = np.where(ref > 0, vis / np.where(ref > 0, ref, 1), 0)
    c = np.full(len(ev), "inside", object)
    c[ev & ~(ref > 0)] = "not_in_view"
    hidden = ev & (ref > 0) & ((frac < 0.01) | (vr < 3))
    c[hidden] = "blocked"
    c[ev & (ref > 0) & ~hidden] = "measured"
    c[ev & (d["tip"] == TIP_UNKNOWN)] = "unknown"
    return c, frac


def summarize(base, var):
    ca, fa = classes(base)
    cb, fb = classes(var)
    both = (base["status"] == 0) & (var["status"] == 0)
    G = {n: i for i, n in enumerate(B.GROUPS)}
    trans = {}
    for a, b in zip(ca, cb):
        trans[f"{a}->{b}"] = trans.get(f"{a}->{b}", 0) + 1
    parts = {}
    for n in B.GROUPS:
        va, vb = base["vis_deg2"][both, G[n]], var["vis_deg2"][both, G[n]]
        dv = vb - va
        rel = np.abs(dv) / np.maximum(va, 1e-9)
        parts[n] = {"mean_visible_deg2_base": float(np.nanmean(va)), "mean_change_deg2": float(np.nanmean(dv)),
                    "share_less_visible": float(np.mean(dv < -1e-9)), "share_more_visible": float(np.mean(dv > 1e-9)),
                    "share_changed_over_10pct": float(np.mean((rel > 0.10) & (va > 0) | ((va == 0) & (vb > 0))))}
    df = fb[both] - fa[both]
    meas = both & (ca == "measured")
    return {"observers": int(len(ca)), "evaluated_base": int((base["status"] == 0).sum()), "evaluated_variant": int((var["status"] == 0).sum()),
            "eye_inside_base": int((base["status"] == 1).sum()), "eye_inside_variant": int((var["status"] == 1).sum()),
            "matched": int(both.sum()), "class_transitions": dict(sorted(trans.items())),
            "dome_fraction_change": {"mean": float(df.mean()), "mean_abs": float(np.abs(df).mean()),
                                     "p90_abs": float(np.percentile(np.abs(df), 90)), "share_lower": float((df < -1e-9).mean()),
                                     "share_higher": float((df > 1e-9).mean())},
            "dome_fraction_change_where_base_measured": {"n": int(meas.sum()),
                                                         "mean": float((fb[meas] - fa[meas]).mean()) if meas.any() else None,
                                                         "mean_abs": float(np.abs(fb[meas] - fa[meas]).mean()) if meas.any() else None},
            "parts": parts,
            "render_seconds_per_observer": {"base": float(base["seconds"][base["status"] == 0].mean()),
                                            "variant": float(var["seconds"][var["status"] == 0].mean())}}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--windows", required=True)
    ap.add_argument("--variants", default="3 ft max,3 ft min")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    wins = B.load_windows()
    results = json.loads((OUT / "results.json").read_text()) if (OUT / "results.json").exists() else {}
    for w in a.windows.split(","):
        win = wins[w]
        P = B.Prepared(win, sample=True)
        base_dir = sorted((ROOT / "data/derived/landmark_extent/batch" / w).glob("sample_shared-chords_w*_b16"))[0]
        t0 = time.perf_counter()
        B.run(P, base_dir, engine="shared-chords", workers=a.workers, log=lambda *x, **k: None)   # reuses the verified sample
        base = B.merge(P, base_dir)
        full0, scen0 = P.full, P.scenario
        for v in a.variants.split(","):
            P.full = pooled(P, "max") if v == "3 ft max" else pooled(P, "min") if v == "3 ft min" else vendor(P)
            P.scenario = f"{scen0}; surface {v} (resolution comparison)"
            changed = float(np.mean(P.full[~P.mask] != full0[~P.mask]))
            rd = OUT / w / v.replace(" ", "_")
            t1 = time.perf_counter()
            B.run(P, rd, engine="shared-chords", workers=a.workers, log=lambda *x, **k: None)
            var = B.merge(P, rd)
            s = summarize(base, var)
            s.update(window=w, variant=v, base_run=base_dir.name, cells_changed_outside_mask=changed,
                     wall_s=time.perf_counter() - t1, run_key=json.loads((rd / "run.json").read_text())["run_key"])
            results[f"{w}|{v}"] = s
            print(json.dumps({k: s[k] for k in ("window", "variant", "matched", "eye_inside_base", "eye_inside_variant",
                                                "dome_fraction_change", "wall_s")}))
            P.full, P.scenario = full0, scen0
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "results.json").write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
