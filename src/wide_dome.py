"""Dome extent beyond the analysis area (#13): the landmark batch engine on the wide-area tile mosaic.

Research only (#8). The deep scale of the wide-area search (docs/wide-area.md). `WidePrepared` gives the
landmark batch runner (`landmark_batch.run`, engine and model unchanged) the same arrays it reads inside
the analysis area, but mosaicked from the wide-area tile store:

- terrain: the delivery's 1.5 ft DEM tiles (bit-identical to Slice 1 inside the analysis area);
- surveyed surface, "gaps filled": Slice 2 inside the analysis area, the vendor's 3 ft MSHR outside it
  (`corridor_run.Sources.surface`, the strip's processing);
- the Capitol and its restored statue: Slice 2 (`landmark_extent.with_statue` on Slice 2's highest-return
  surface), and the reference surface (bare DEM plus the Capitol) as the batch runner builds it;
- the tip class at each observer: from the 6 ft wide-area patch that contains it (strip codes: 1 clear,
  2 blocked, 3 unknown, 5 eye inside), so "unknown" follows the same rule as inside the area.

Check: for a window inside the analysis area, `WidePrepared` must give the batch runner's own arrays
(`check-inside`). Every deep window: its 1-in-5 sample with the shared-chords engine equals the serial
reference engine, then the full window.

Run: scripts/in-container.sh python -I src/wide_dome.py check-inside --window east_main
     scripts/in-container.sh python -I src/wide_dome.py run --key quann_1 --bounds x0 y0 x1 y1 --patch r1_01
Outputs: data/derived/wide_area/dome/<key>/ (gitignored).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import tomllib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corridor_pilot as CP     # noqa: E402
import corridor_run as CR       # noqa: E402
import landmark_batch as B      # noqa: E402
import landmark_extent as L     # noqa: E402
import wide_screen as WS        # noqa: E402

ROOT = CP.ROOT
DOME = WS.WIDE / "dome"
CELL, X0, Y0 = 1.5, 814500.0, 486000.0


def mosaic(src, x0, y1, H, W, get, fill=np.nan, dtype=np.float32):
    """A (H, W) array on the 1.5 ft grid whose top-left corner is (x0, y1), gathered from tiles."""
    out = np.full((H, W), fill, dtype)
    x1, y0 = x0 + W * CELL, y1 - H * CELL
    names = set()
    for x in np.r_[np.arange(x0, x1, CP.TILE / 2), x1 - 0.1]:
        for y in np.r_[np.arange(y0, y1, CP.TILE / 2), y1 - 0.1]:
            names.add(CP.tile_of(x, y)[0])
    missing = []
    for n in sorted(names):
        tx, ty = CP.tile_origin(n)
        if tx >= x1 or ty >= y1 or tx + CP.TILE <= x0 or ty + CP.TILE <= y0:
            continue
        t = get(n)
        if t is None:
            missing.append(n)
            continue
        r0, c0 = int(round((y1 - (ty + CP.TILE)) / CELL)), int(round((tx - x0) / CELL))
        rs, cs, re, ce = max(0, r0), max(0, c0), min(H, r0 + t.shape[0]), min(W, c0 + t.shape[1])
        out[rs:re, cs:ce] = t[rs - r0:re - r0, cs - c0:ce - c0]
    return out, missing


class WidePrepared(B.Prepared):
    """landmark_batch.Prepared over the wide-area tile mosaic ("gaps filled" only)."""

    def __init__(self, win: dict, *, sample: bool, tip=None, sample_every=None):
        t0 = time.perf_counter()
        from affine import Affine
        self.cfg = tomllib.loads((ROOT / "config/landmark_extent.toml").read_text())
        I = L.Inputs()
        X = L.context(self.cfg, I)
        g = X["g"]
        _, poly, _ = L.capitol_mask((1, 1), I.tr, ROOT / g["osm"], g["osm_way"], 0)
        pb = poly.bounds
        x0, y0, x1, y1 = win["bounds"]
        # The batch runner's read rectangle (window joined with the Capitol's bounds, plus 30 ft), as
        # Inputs.window snaps it to the 1.5 ft study grid.
        rx0, ry0, rx1, ry1 = min(x0, pb[0]) - 30, min(y0, pb[1]) - 30, max(x1, pb[2]) + 30, max(y1, pb[3]) + 30
        c0, c1 = int((rx0 - X0) // CELL), int((rx1 - X0) // CELL) + 1
        r0, r1 = int((Y0 - ry1) // CELL), int((Y0 - ry0) // CELL) + 1
        tr = Affine(CELL, 0, X0 + c0 * CELL, 0, -CELL, Y0 - r0 * CELL)
        H, W = r1 - r0, c1 - c0
        WS.use_wide()
        src = CR.Sources(json.loads((WS.WIDE / "plan.json").read_text()), json.loads((WS.WIDE / "fetch.json").read_text()))
        dem, m1 = mosaic(src, tr.c, tr.f, H, W, src.dem)
        hi, m2 = mosaic(src, tr.c, tr.f, H, W, lambda n: src.surface(n, "gaps filled"))
        raw, _ = mosaic(src, tr.c, tr.f, H, W, lambda n: src.slice2("raw", n) if src.in_study(n) else None)
        if m1 or m2:
            raise SystemExit(f"tiles missing for this window: DEM {m1}, surface {m2}")
        if np.isnan(dem).any() or np.isnan(hi).any():
            raise SystemExit("elevation or surface nodata in this window's read area")
        src._dem.clear(); src._mshr.clear()
        mask, _, _ = L.capitol_mask(dem.shape, tr, ROOT / g["osm"], g["osm_way"], g["mask_grow_cells"])
        self.scenario = win["scenario"]
        if self.scenario != "gaps filled":
            raise SystemExit("WidePrepared builds the 'gaps filled' scenario only")
        full, _ = L.with_statue(hi, raw, tr, X["txy"], X["cap_r"])
        del raw
        self.full, self.dem, self.mask, self.tr = full, dem, mask, tr
        self.ref = L.reference_surface(full, dem, mask)
        del hi
        self.layer = np.zeros(dem.shape, np.uint8)
        self.eye, self.cc, self.axis_xy, self.bands = X["eye"], X["cc"], X["axis_xy"], X["bands"]
        self.res_ft = win["res_ft"]
        st = win["stride_cells"]
        wc0, wr0 = int((x0 - tr.c) // tr.a), int((tr.f - y1) // tr.a)
        wc1, wr1 = int((x1 - tr.c) // tr.a), int((tr.f - y0) // tr.a)
        self.rows, self.cols = np.arange(wr0, wr1, st), np.arange(wc0, wc1, st)
        self.grid_shape = (len(self.rows), len(self.cols))
        ii, jj = np.meshgrid(np.arange(len(self.rows)), np.arange(len(self.cols)), indexing="ij")
        keep = np.ones(self.grid_shape, bool)
        self.sample_every = (sample_every or win["sample_every"]) if sample else 1
        if sample:
            keep = (ii % self.sample_every == 0) & (jj % self.sample_every == 0)
        self.cells = np.flatnonzero(keep.ravel())
        if tip is not None:
            self._set_tip(tip)
        # Water: hydro-flattened lake surface per DEM tile (wide_screen.water_flags), a tag only.
        self.water = None
        if win.get("tag_water"):
            RR, CC = np.meshgrid(self.rows, self.cols, indexing="ij")
            xs, ys = tr.c + (CC.ravel() + 0.5) * CELL, tr.f - (RR.ravel() + 0.5) * CELL
            wf = WS.water_flags(xs, ys)
            self.water = np.zeros(dem.shape, bool)
            self.water[RR.ravel()[wf], CC.ravel()[wf]] = True
        plan_sha = CP.sha256_file(WS.WIDE / "plan.json")
        fetch = json.loads((WS.WIDE / "fetch.json").read_text())
        names = sorted({CP.tile_of(x, y)[0] for x in np.r_[np.arange(tr.c, tr.c + W * CELL, CP.TILE / 2), tr.c + W * CELL - 0.1]
                        for y in np.r_[np.arange(tr.f - H * CELL, tr.f, CP.TILE / 2), tr.f - 0.1]})
        self.inputs = {"wide_plan": {"path": "data/derived/wide_area/plan.json", "sha256": plan_sha},
                       "tiles": {n: {"dem": fetch.get(f"dem/{n}", {}).get("sha256"), "mshr": fetch.get(f"mshr/{n}", {}).get("sha256")}
                                 for n in names},
                       "slice2_raw_and_surfaces_inside_area": dict(I.inputs),
                       "osm_outline": {"path": g["osm"], "sha256": CP.sha256_file(ROOT / g["osm"])},
                       "tip_source": getattr(self, "tip_source", None)}
        self.model = {"eye_ft": self.eye, "curvature_refraction": self.cc, "axis_xy": list(self.axis_xy),
                      "bands": [[L.NAMES[c], *v] for c, *v in self.bands], "cap_radius_ft": X["cap_r"],
                      "mask_grow_cells": g["mask_grow_cells"], "osm_way": g["osm_way"],
                      "target": self.cfg["target"], "surface": "wide-area mosaic: Slice 2 inside the analysis area, vendor 3 ft MSHR outside"}
        self.window = {k: win[k] for k in ("key", "name", "bounds", "stride_cells", "res_ft")}
        self.window["tag_water"] = bool(win.get("tag_water"))
        self.window["grid_shape"] = list(self.grid_shape)
        self.window["grid_origin_cell"] = [int(wr0), int(wc0)]
        self.window["read_window_shape"] = list(self.dem.shape)
        self.window["read_window_transform"] = list(tr)[:6]
        self.prep_seconds = time.perf_counter() - t0

    def _set_tip(self, patch_npz):
        """Tip class at the observers from the wide-area 6 ft patch (strip codes, mapped to the atlas's)."""
        d = np.load(patch_npz)
        self.tip_source = {"path": str(Path(patch_npz).relative_to(ROOT)), "sha256": CP.sha256_file(patch_npz)}
        lut = {(int(r), int(c)): int(s) for r, c, s in zip(d["R"], d["C"], d["surface"])}
        gr0 = int(round((Y0 - self.tr.f) / CELL)); gc0 = int(round((self.tr.c - X0) / CELL))
        miss = 0
        for k in self.cells:
            i, j = divmod(int(k), self.grid_shape[1])
            r, c = int(self.rows[i]), int(self.cols[j])
            s = lut.get((r + gr0, c + gc0))
            if s is None:
                miss += 1
                continue
            self.layer[r, c] = {1: 1, 2: 2, 3: 3, 5: 5, 6: 3}.get(s, 0)
        if miss:
            raise SystemExit(f"{miss} observers are not in the tip patch {patch_npz}")


def check_inside(window):
    """WidePrepared must give the batch runner's arrays for a window inside the analysis area."""
    win = B.load_windows()[window]
    a = B.Prepared(win, sample=True)
    b = WidePrepared(win, sample=True)
    out = {"window": window}
    for k in ("full", "ref", "dem", "mask"):
        A, Bb = getattr(a, k), getattr(b, k)
        out[k] = bool(A.shape == Bb.shape and np.array_equal(A, Bb, equal_nan=True))
    out["transform"] = list(a.tr)[:6] == list(b.tr)[:6]
    out["cells"] = bool(np.array_equal(a.cells, b.cells) and np.array_equal(a.rows, b.rows) and np.array_equal(a.cols, b.cols))
    print(json.dumps(out))
    return out


def compare(a, b):
    """The landmark_batch --compare fields for two merged runs of the same cells."""
    out = {"cells": int(a["status"].size), "status_identical": bool(np.array_equal(a["status"], b["status"])),
           "tip_identical": bool(np.array_equal(a["tip"], b["tip"]))}
    ev = a["status"] == 0
    for k in ("ref_deg2", "vis_deg2"):
        out[f"{k}_identical"] = bool(np.array_equal(a[k][ev], b[k][ev], equal_nan=True))
    for k in ("ref_rays", "vis_rays"):
        out[f"{k}_identical"] = bool(np.array_equal(a[k][ev], b[k][ev]))
    out["identical"] = all(v for k, v in out.items() if k.endswith("identical"))
    return out


def run(key, bounds, patch, workers=4, name=None, tag_water=True):
    d = B.load_windows()["east_washington"]
    win = {k: d[k] for k in ("stride_cells", "res_ft", "sample_every", "scenario")}
    win.update(key=key, name=name or key, bounds=list(bounds), tag_water=tag_water)
    out = DOME / key
    out.mkdir(parents=True, exist_ok=True)
    rec = {"key": key, "bounds": list(bounds), "patch": patch}
    t0 = time.perf_counter()
    pnpz = WS.WIDE / f"patch_{patch}.npz"
    P = WidePrepared(win, sample=True, tip=pnpz)
    rec["prep_s"] = P.prep_seconds
    rec["read_window_cells"] = int(P.dem.size)
    t1 = time.perf_counter()
    B.run(P, out / "sample_shared-chords", engine="shared-chords", workers=workers, log=lambda *x, **k: None)
    rec["sample_s"] = time.perf_counter() - t1
    t1 = time.perf_counter()
    B.run(P, out / "sample_reference", engine="reference", workers=1, log=lambda *x, **k: None)
    rec["reference_s"] = time.perf_counter() - t1
    cmp_ = compare(B.merge(P, out / "sample_shared-chords"), B.merge(P, out / "sample_reference"))
    rec["sample_vs_reference"] = cmp_
    if not cmp_["identical"]:
        (out / "record.json").write_text(json.dumps(rec, indent=1))
        raise SystemExit(f"{key}: sample differs from the reference engine: {cmp_}")
    del P
    P = WidePrepared(win, sample=False, tip=pnpz)
    t1 = time.perf_counter()
    B.run(P, out / "full_shared-chords", engine="shared-chords", workers=workers, log=lambda *x, **k: None)
    rec["full_s"] = time.perf_counter() - t1
    m = B.merge(P, out / "full_shared-chords")
    obs_r, obs_c = np.meshgrid(P.rows, P.cols, indexing="ij")
    gr0 = int(round((Y0 - P.tr.f) / CELL)); gc0 = int(round((P.tr.c - X0) / CELL))
    R = obs_r.ravel()[P.cells] + gr0
    C = obs_c.ravel()[P.cells] + gc0
    np.savez_compressed(out / "result.npz", R=R, C=C, **m)
    G = B.GROUPS.index(L.DOME_GROUP)
    ev = m["status"] == 0
    ref, vis, vr = m["ref_deg2"][:, G], m["vis_deg2"][:, G], m["vis_rays"][:, G]
    frac = np.where(ref > 0, vis / np.where(ref > 0, ref, 1), 0)
    meas = ev & (ref > 0) & (frac >= 0.01) & (vr >= 3) & (m["tip"] != 3)
    rec.update(observers=int(m["status"].size), evaluated=int(ev.sum()), eye_inside=int((m["status"] == 1).sum()),
               on_water=int(m["water"].sum()), measured=int(meas.sum()),
               measured_on_land=int((meas & ~m["water"]).sum()),
               fraction_median_measured=float(np.median(frac[meas])) if meas.any() else None,
               vis_deg2_median_measured=float(np.median(vis[meas])) if meas.any() else None,
               total_s=time.perf_counter() - t0, workers=workers)
    (out / "record.json").write_text(json.dumps(rec, indent=1, default=float))
    print(json.dumps(rec, default=float))
    return rec


def choose(patch, side_blocks=100):
    """The lattice-aligned square of side_blocks blocks inside a 6 ft patch with the most clear land points."""
    d = np.load(WS.WIDE / f"patch_{patch}.npz")
    water = WS.water_flags(d["x"], d["y"])
    BR, BC = d["R"] // 4, d["C"] // 4
    r0, c0 = int(BR.min()), int(BC.min())
    G = np.zeros((int(BR.max()) - r0 + 1, int(BC.max()) - c0 + 1), np.int32)
    ok = (d["surface"] == 1) & ~water
    np.add.at(G, (BR[ok] - r0, BC[ok] - c0), 1)
    s = side_blocks
    if G.shape[0] < s or G.shape[1] < s:
        s = min(G.shape)
    K = np.pad(G.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    box = K[s:, s:] - K[:-s, s:] - K[s:, :-s] + K[:-s, :-s]
    pr = r0 + np.arange(box.shape[0])[:, None]
    pc = c0 + np.arange(box.shape[1])[None, :]
    box = np.where((pr < 1875) & (pr + s > 0) & (pc < 1875) & (pc + s > 0), -1, box)   # never in the analysis area
    i, j = np.unravel_index(np.argmax(box), box.shape)
    br, bc = r0 + i, c0 + j
    bounds = [X0 + 6 * bc, Y0 - 6 * (br + s), X0 + 6 * (bc + s), Y0 - 6 * br]
    rec = {"patch": patch, "side_blocks": int(s), "bounds": bounds, "clear_land_points": int(box[i, j]),
           "points": int(s * s), "water_points": int(water[(BR >= br) & (BR < br + s) & (BC >= bc) & (BC < bc + s)].sum())}
    print(json.dumps(rec))
    return rec


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("stage", choices=["check-inside", "run", "choose"])
    ap.add_argument("--side-blocks", type=int, default=100)
    ap.add_argument("--window")
    ap.add_argument("--key")
    ap.add_argument("--name")
    ap.add_argument("--bounds", type=float, nargs=4)
    ap.add_argument("--patch")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    if a.stage == "check-inside":
        check_inside(a.window)
    elif a.stage == "choose":
        choose(a.patch, a.side_blocks)
    else:
        run(a.key, a.bounds, a.patch, a.workers, a.name)


if __name__ == "__main__":
    main()
