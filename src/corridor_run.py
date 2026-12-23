"""US 151 corridor pilot, run stage (#13): see src/corridor_pilot.py for the plan and inputs.

Every line goes through `solid_column.exact_line`, unchanged, over lazy mosaics of 2,250 ft
tiles on the 1.5 ft lattice, so a 60,000 ft line is tested cell by cell like a line in the
study area. Two targets: the statue tip (capped surface: the statue's own returns are not an
obstacle to its tip) and the upper dome at 1140 ft, facing the observer (statue restored).

Answers:
  terrain   top = ground = the bare-earth DEM tiles. Coverage: every tile on the line present
            and verified, no nodata cell on the line; otherwise "no elevation data".
  surface   two gap scenarios. Inside the study area the Slice 2 1.5 ft surfaces; outside it the
            vendor's 3 ft maximum-surface-height raster (each 3 ft cell read as four 1.5 ft cells
            of its maximum), gaps over land filled from the highest return within 20 cells (60 ft)
            or left empty (DEM), gaps over hydro-flattened water at the water level. Visible in
            "gaps filled" -> visible; blocked in "gaps empty" -> blocked; otherwise unknown. A
            missing surface tile over the line makes an otherwise-clear answer unknown.
"""

from __future__ import annotations

import json
import math
import sys
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corridor_pilot as CP  # noqa: E402

ROOT, OUT, RAW = CP.ROOT, CP.OUT, CP.RAW
CELL = 1.5
N = int(CP.TILE / CELL)        # 1500 cells per tile side


class Mosaic:
    """A virtual 1.5 ft grid over the tile lattice. `get(name)` gives one tile's array (or None
    when the tile is missing); `mosaic[rows, cols]` gathers values (NaN in missing tiles)."""

    def __init__(self, get, x0, y1, shape, cache=24):
        from affine import Affine
        self.tr = Affine(CELL, 0, x0, 0, -CELL, y1)
        self.shape = shape
        self._get, self._cache, self._n = get, OrderedDict(), cache
        self.missing_hits = set()

    def tile(self, ti, tj):
        k = (ti, tj)
        if k in self._cache:
            self._cache.move_to_end(k)
            return self._cache[k]
        x0, y0 = self.tr.c + tj * CP.TILE, self.tr.f - (ti + 1) * CP.TILE
        v = self._get(CP.tile_of(x0 + 1, y0 + 1)[0])
        self._cache[k] = v
        if len(self._cache) > self._n:
            self._cache.popitem(last=False)
        return v

    def __getitem__(self, idx):
        r, c = idx
        if np.isscalar(r):
            t = self.tile(int(r) // N, int(c) // N)
            return np.float32(np.nan) if t is None else t[int(r) % N, int(c) % N]
        r, c = np.asarray(r), np.asarray(c)
        out = np.full(r.shape, np.nan, np.float32)
        ti, tj = r // N, c // N
        key = ti * 100000 + tj
        for k in np.unique(key):
            m = key == k
            t = self.tile(int(k // 100000), int(k % 100000))
            if t is None:
                self.missing_hits.add((int(k // 100000), int(k % 100000)))
                continue
            out[m] = t[r[m] % N, c[m] % N]
        return out


def lattice_bounds(names):
    xs, ys = zip(*(CP.tile_origin(n) for n in names))
    return min(xs), min(ys), max(xs) + CP.TILE, max(ys) + CP.TILE


class Sources:
    def __init__(self, plan, fetch):
        import rasterio
        self.rasterio = rasterio
        self.plan, self.fetch = plan, fetch
        self.names = set(plan["tiles"])
        self.x0, self.y0, self.x1, self.y1 = lattice_bounds(plan["tiles"])
        self.shape = (int(round((self.y1 - self.y0) / CELL)), int(round((self.x1 - self.x0) / CELL)))
        s2 = ROOT / "data/derived/slice2"
        self.s2 = {"gaps filled": s2 / "surface_obstruction_high_1.5ft.tif",
                   "gaps empty": s2 / "surface_obstruction_low_1.5ft.tif",
                   "raw": s2 / "surface_highest_return_1.5ft.tif"}
        self._dem, self._mshr = {}, {}

    def ok(self, kind, name):
        r = self.fetch.get(f"{kind}/{name}")
        return r is not None and r.get("status") == "ok"

    def in_study(self, name):
        x, y = CP.tile_origin(name)
        s = CP.STUDY
        return s[0] <= x and x + CP.TILE <= s[2] and s[1] <= y and y + CP.TILE <= s[3]

    def dem(self, name):
        if name not in self._dem:
            if not self.ok("dem", name):
                self._dem[name] = None
            else:
                with self.rasterio.open(ROOT / self.fetch[f"dem/{name}"]["tif"]) as d:
                    a = d.read(1)
                    assert d.res == (CELL, CELL) and (d.bounds.left, d.bounds.bottom) == CP.tile_origin(name)
                    a = np.where(a == d.nodata, np.nan, a).astype(np.float32)
                self._dem[name] = a
        return self._dem[name]

    def _mshr_raw(self, name):
        if name not in self._mshr:
            if name not in self.names and not self.ok("mshr", name):
                self._mshr[name] = None
            elif not self.ok("mshr", name):
                self._mshr[name] = None
            else:
                with self.rasterio.open(ROOT / self.fetch[f"mshr/{name}"]["path"]) as d:
                    a = d.read(1)
                    assert d.res == (3.0, 3.0) and (d.bounds.left, d.bounds.bottom) == CP.tile_origin(name)
                    self._mshr[name] = np.where(a == d.nodata, np.nan, a).astype(np.float32)
        return self._mshr[name]

    def slice2(self, key, name):
        from rasterio.windows import Window
        x, y = CP.tile_origin(name)
        c0, r0 = int((x - CP.STUDY[0]) / CELL), int((CP.STUDY[3] - (y + CP.TILE)) / CELL)
        with self.rasterio.open(self.s2[key]) as d:
            return d.read(1, window=Window(c0, r0, N, N)).astype(np.float32)

    force_mshr = False     # check mode: the vendor raster inside the study area too

    def surface(self, name, scenario):
        """1.5 ft surface tile for one gap scenario."""
        if self.in_study(name) and not self.force_mshr:
            return self.slice2(scenario, name)
        dem = self.dem(name)
        m = self._mshr_raw(name)
        if m is None or dem is None:
            return None
        S = CP.SETTINGS
        g = S["gap_grow_cells_3ft"]
        # A halo of g cells from the neighbouring tiles, so a gap at a tile edge sees its neighbours.
        n3 = m.shape[0]
        big = np.full((n3 + 2 * g, n3 + 2 * g), np.nan, np.float32)
        x, y = CP.tile_origin(name)
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                nb = CP.tile_of(x + dj * CP.TILE + 1, y - di * CP.TILE + 1)[0]
                a = m if (di, dj) == (0, 0) else self._mshr_raw(nb)
                if a is None:
                    continue
                rs = slice(max(0, g + di * n3), min(n3 + 2 * g, g + (di + 1) * n3))
                cs = slice(max(0, g + dj * n3), min(n3 + 2 * g, g + (dj + 1) * n3))
                big[rs, cs] = a[rs.start - (g + di * n3):rs.stop - (g + di * n3),
                                cs.start - (g + dj * n3):cs.stop - (g + dj * n3)]
        dem3 = np.nanmax(dem.reshape(n3, 2, n3, 2), axis=(1, 3)) if np.isfinite(dem).any() else dem[::2, ::2]
        import slice1
        water3 = slice1.lake_mask(dem3, S["lake_min_cells"] // 4)[0]
        if scenario == "gaps empty":
            s3 = np.where(np.isnan(m), dem3, m)
        else:
            import surface
            ground = np.pad(dem3, g, mode="edge")
            water = np.pad(water3, g, mode="constant")
            hi, _, _ = surface.gap_bounds(big, ground, water, grow=g, min_grow=S["gap_min_grow_cells_3ft"])
            s3 = hi[g:-g, g:-g]
        s3 = np.where(water3 & np.isnan(m), dem3, s3)              # water with no return: the water level
        s3 = np.fmax(s3, dem3)                                      # never below the 3 ft ground maximum
        return np.repeat(np.repeat(s3, 2, axis=0), 2, axis=1).astype(np.float32)


_DECKS = {}


def deck_eye(src, o, eye):
    """Eye on a bridge deck: median class-17 return within the radius, if enough returns."""
    import laspy
    name = CP.tile_of(o["x"], o["y"])[0]
    r = src.fetch.get(f"laz/{name}")
    if not r or r.get("status") != "ok":
        return None, {"reason": "no LAZ tile"}
    if name not in _DECKS:
        with laspy.open(ROOT / r["path"]) as f:
            pts = f.read()
        k = np.asarray(pts.classification) == 17
        _DECKS[name] = (np.asarray(pts.x)[k], np.asarray(pts.y)[k], np.asarray(pts.z)[k])
    x, y, z = _DECKS[name]
    R = CP.SETTINGS["deck_radius_ft"]
    m = np.hypot(x - o["x"], y - o["y"]) <= R
    near = np.hypot(x - o["x"], y - o["y"]) <= 60
    info = {"class17_within_radius": int(m.sum()), "class17_within_60ft": int(near.sum())}
    if m.sum() < CP.SETTINGS["deck_min_returns"]:
        return None, {**info, "reason": "too few bridge-deck returns at the way midpoint"}
    zd = float(np.median(z[m]))
    return zd, {**info, "deck_z_ft": zd, "deck_z_spread_ft": float(np.ptp(z[m]))}


def open_cell(rc, dem, hi, eye, rmax_cells=40):
    """The nearest cell (within rmax, 60 ft) whose 'gaps filled' surface is no more than the eye height
    above the ground, i.e. not inside a building, tree or vehicle in either scenario (gaps empty <= gaps
    filled). Returns (cell, distance ft), or (rc, None) when there is none."""
    r0, c0 = rc
    rr, cc = np.mgrid[-rmax_cells:rmax_cells + 1, -rmax_cells:rmax_cells + 1]
    d = np.hypot(rr, cc)
    order = np.argsort(d, axis=None, kind="stable")
    R, C, D = (r0 + rr.ravel()[order]), (c0 + cc.ravel()[order]), d.ravel()[order]
    keep = D <= rmax_cells
    R, C, D = R[keep], C[keep], D[keep]
    g, h = dem[R, C], hi[R, C]
    ok = np.isfinite(g) & np.isfinite(h) & (h - g <= eye)
    if not ok.any():
        return rc, None
    i = int(np.argmax(ok))
    return (int(R[i]), int(C[i])), float(D[i] * CELL)


class Ground:
    """The DEM mosaic, except at one observer cell (a bridge deck)."""

    def __init__(self, mosaic, rc, z):
        self.m, self.rc, self.z = mosaic, rc, z

    def __getitem__(self, idx):
        return np.float32(self.z) if tuple(map(int, idx)) == self.rc else self.m[idx]


class Context:
    """Inputs, model constants and the lazy terrain and surface mosaics shared by the pilot and the strip."""

    def __init__(self, force_mshr=False):
        import landmark_extent as L
        self.plan = plan = json.loads((OUT / "plan.json").read_text())
        self.fetch = fetch = json.loads((OUT / "fetch.json").read_text())
        self.src = src = Sources(plan, fetch)
        src.force_mshr = force_mshr
        self.cfg, self.tgt, self.ax = cfg, tgt, ax = CP.capitol()
        self.I = I = L.Inputs()
        self.X = X = L.context(cfg, I)
        self.eye, self.cc, cap_r = X["eye"], X["cc"], X["cap_r"]
        arr, wt = I.window(ax[0] - 120, ax[1] - 120, ax[0] + 120, ax[1] + 120)
        self.wt = wt
        self.full_hi, _ = L.with_statue(arr["hi"], arr["raw"], wt, X["txy"], cap_r)
        self.full_lo, _ = L.with_statue(arr["lo"], arr["raw"], wt, X["txy"], cap_r)

        def restore(name, a, full):
            """Put the Capitol window into the part of tile `name` that it overlaps."""
            x0, y0 = CP.tile_origin(name)
            r0, c0 = int(round((y0 + CP.TILE - wt.f) / CELL)), int(round((wt.c - x0) / CELL))
            h, w = full.shape
            ra, rb, ca, cb = max(0, r0), min(N, r0 + h), max(0, c0), min(N, c0 + w)
            if ra >= rb or ca >= cb:
                return a
            a = a.copy()
            a[ra:rb, ca:cb] = full[ra - r0:rb - r0, ca - c0:cb - c0]
            return a

        self.getters = getters = {}
        self.dem_m = Mosaic(src.dem, src.x0, src.y1, src.shape, cache=40)
        # The Capitol window (+-120 ft) always comes from Slice 2: capped for the tip line (the statue's own
        # returns are not an obstacle to its tip), statue restored for the dome line. In the normal run this
        # only changes the dome line's statue cells; in the check run it keeps the target treatment equal.
        wins = {("gaps filled", "capped"): arr["hi"], ("gaps filled", "full"): self.full_hi,
                ("gaps empty", "capped"): arr["lo"], ("gaps empty", "full"): self.full_lo}
        for scen in ("gaps filled", "gaps empty"):
            cache = {}

            def get(name, scen=scen, cache=cache):
                if name not in cache:
                    cache[name] = src.surface(name, scen)
                return cache[name]
            for var in ("capped", "full"):
                def get_v(name, get=get, win=wins[(scen, var)]):
                    a = get(name)
                    return restore(name, a, win) if a is not None else a
                getters[(scen, var)] = Mosaic(get_v, src.x0, src.y1, src.shape, cache=10 ** 6)


def run(force_mshr=False, write=True):
    import landmark_extent as L
    import solid_column as S
    t_start = time.perf_counter()
    ctx = Context(force_mshr)
    plan, src, tgt, ax, I = ctx.plan, ctx.src, ctx.tgt, ctx.ax, ctx.I
    eye, cc, wt, full_hi = ctx.eye, ctx.cc, ctx.wt, ctx.full_hi
    getters, dem_m = ctx.getters, ctx.dem_m

    dome_cfg = CP.SETTINGS
    results = []
    obs = sorted(plan["observers"], key=lambda o: o["station_ft"])
    for k, o in enumerate(obs):
        ox, oy = o["x"], o["y"]
        phi = math.atan2(oy - ax[1], ox - ax[0])
        p = L.standoff_point(full_hi, wt, ax, phi, dome_cfg["dome_upper_z_ft"], dome_cfg["dome_upper_rmax_ft"],
                             dome_cfg["standoff_ft"])
        targets = {"statue tip": ({"x": tgt[0], "y": tgt[1], "z": tgt[2]}, "capped"),
                   "upper dome (1140 ft, facing)": (p, "full")}
        rc = (int((src.y1 - oy) // CELL), int((ox - src.x0) // CELL))
        moved = None
        if not o["deck"] and o["kind"] != "under bridge (DEM ground)":
            rc, moved = open_cell(rc, dem_m, getters[("gaps filled", "capped")], eye)
            if moved is not None and moved > 0:
                ox, oy = src.x0 + (rc[1] + 0.5) * CELL, src.y1 - (rc[0] + 0.5) * CELL
                phi = math.atan2(oy - ax[1], ox - ax[0])
                p = L.standoff_point(full_hi, wt, ax, phi, dome_cfg["dome_upper_z_ft"],
                                     dome_cfg["dome_upper_rmax_ft"], dome_cfg["standoff_ft"])
                targets["upper dome (1140 ft, facing)"] = (p, "full")
        ground = dem_m
        rec = {k_: o[k_] for k_ in ("id", "kind", "station_ft", "offset_ft", "x", "y", "deck")}
        rec["planned_xy"] = [o["x"], o["y"]]
        rec["x"], rec["y"], rec["moved_to_open_ground_ft"] = ox, oy, moved
        g0 = float(dem_m[rc])
        rec["ground_z_ft"] = g0 if np.isfinite(g0) else None
        if o["deck"]:
            zd, info = deck_eye(src, o, eye)
            rec["deck"] = info
            if zd is None:
                rec["status"] = "deck unsupported"
                results.append(rec)
                continue
            ground = Ground(dem_m, rc, zd)
            rec["eye_above_dem_ft"] = zd + eye - g0
        rec["distance_ft"] = math.hypot(ox - tgt[0], oy - tgt[1])
        for tn, (pt, var) in targets.items():
            out = {}
            dem_m.missing_hits.clear()
            t = S.exact_line(dem_m, ground, dem_m.tr, pt["x"], pt["y"], pt["z"], ox, oy, eye, cc)
            if t is None:
                out["terrain"] = "no elevation data at the observer"
            else:
                cells = dem_m[t["rows"], t["cols"]]
                nod = int((~np.isfinite(cells)).sum())
                out["terrain_coverage"] = {"cells": int(cells.size), "nodata_cells": nod,
                                           "missing_tiles": len(dem_m.missing_hits)}
                out["terrain"] = ("no elevation data" if nod or dem_m.missing_hits else
                                  "blocked" if t["blocked"] else "visible")
                out["terrain_need_ft"] = t["need_ft"]
                if t["blocked"]:
                    j = int(np.argmax(np.where(t["hit"], t["depth"], -np.inf)))
                    tm = 0.5 * (t["ta"][j] + t["tb"][j])
                    out["terrain_deepest_blocker_from_capitol_ft"] = tm * t["d"]
                    out["terrain_deepest_blocker_depth_ft"] = float(t["depth"][j])
            surf = {}
            for scen in ("gaps filled", "gaps empty"):
                m = getters[(scen, var)]
                m.missing_hits.clear()
                s = S.exact_line(m, ground, dem_m.tr, pt["x"], pt["y"], pt["z"], ox, oy, eye, cc)
                if s is None:
                    surf[scen] = None
                    continue
                z = m[s["rows"], s["cols"]]
                surf[scen] = {"blocked": s["blocked"], "need_ft": s["need_ft"],
                              "nan_cells": int((~np.isfinite(z)).sum()),
                              "unbounded_cells": int((z >= 1e5).sum())}
                if s["blocked"]:
                    j = int(np.argmax(np.where(s["hit"], s["depth"], -np.inf)))
                    tm = 0.5 * (s["ta"][j] + s["tb"][j])
                    surf[scen]["deepest_blocker_from_capitol_ft"] = tm * s["d"]
                    surf[scen]["deepest_blocker_depth_ft"] = float(s["depth"][j])
                    surf[scen]["first_blocker_from_observer_ft"] = float(
                        (1 - s["tb"][s["hit"]].max()) * s["d"])
            # Per scenario as src/solid_column_full.py: eye inside if the observer's own surface cell rises
            # more than the eye height above the ground (not for a deck observer, whose ground is the deck);
            # else visible or blocked. Unknown where the scenarios differ, or where a clear line crossed
            # cells with no surface data.
            state = {}
            for scen in ("gaps filled", "gaps empty"):
                v = surf[scen]
                own = float(getters[(scen, var)][rc])
                surf[scen] = v and {**v, "own_cell_above_ground_ft": own - g0}
                if v is None:
                    state[scen] = None
                elif not o["deck"] and own - g0 > eye:
                    state[scen] = "eye inside the surveyed surface"
                else:
                    state[scen] = "blocked" if v["blocked"] else "visible"
            if None in state.values():
                out["surface"] = "no elevation data at the observer"
            elif state["gaps filled"] != state["gaps empty"]:
                out["surface"] = "unknown (gap scenarios disagree)"
            elif state["gaps filled"] == "visible" and surf["gaps filled"]["nan_cells"]:
                out["surface"] = "unknown (missing obstruction data on the line)"
            else:
                out["surface"] = state["gaps filled"]
            out["surface_scenarios"] = surf
            rec[tn] = out
        rec["dome_target"] = None if p is None else {"x": p["x"], "y": p["y"], "z": p["z"], "r_ft": p["r"]}
        results.append(rec)
        if k % 25 == 0:
            print(f"  {k + 1}/{len(obs)} {o['id']} {rec.get('statue tip', {}).get('terrain')}"
                  f" / {rec.get('statue tip', {}).get('surface')} ({time.perf_counter() - t_start:.0f} s)", flush=True)
    if not write:
        return results
    summary = summarize(plan, results)
    summary["checks"] = checks(results, src, I)
    rec = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "settings": CP.SETTINGS, "model": {"eye_ft": eye, "curvature_refraction": cc, "target": list(tgt),
                                              "axis_xy": list(ax)},
           "plan_sha256": CP.sha256_file(OUT / "plan.json"), "fetch_sha256": CP.sha256_file(OUT / "fetch.json"),
           "slice2_inside_study_area": {k: CP.sha256_file(v) for k, v in src.s2.items()},
           "seconds": time.perf_counter() - t_start, "summary": summary, "observers": results}
    (OUT / "results.json").write_text(json.dumps(rec, indent=1, default=float))
    (OUT / "results.md").write_text(report(rec))
    print(json.dumps(summary["counts"], indent=1))


def answers(results):
    return {(r["id"], tn, m): r[tn][m] for r in results for tn in ("statue tip", "upper dome (1140 ft, facing)")
            if tn in r for m in ("terrain", "surface")}


def checks(results, src, I):
    """(1) DEM tiles equal the Slice 1 DEM inside the study area; (2) observers in the study area agree
    with the published solid-column layer's tip class; (3) the 3 ft vendor surface, used inside the
    study area too, gives the same answers as Slice 2 for every observer."""
    import rasterio
    from rasterio.windows import Window
    out = {}
    eq = {}
    for name in sorted(src.names):
        if src.in_study(name):
            x, y = CP.tile_origin(name)
            c0, r0 = int((x - CP.STUDY[0]) / CELL), int((CP.STUDY[3] - (y + CP.TILE)) / CELL)
            with rasterio.open(I.paths["dem"]) as d:
                s1 = d.read(1, window=Window(c0, r0, N, N))
            a = src.dem(name)
            eq[name] = bool(np.array_equal(np.nan_to_num(a, nan=-1), np.nan_to_num(s1, nan=-1)))
    out["dem_tiles_equal_slice1_dem"] = eq
    rows = []
    with rasterio.open(I.paths["layer"]) as d:
        lay, ltr = d.read(1), d.transform
    names = {1: "visible", 2: "blocked", 3: "unknown (gap scenarios disagree)", 5: "eye inside the surveyed surface"}
    for r in results:
        if r["deck"] is not False or "statue tip" not in r:
            continue
        if CP.STUDY[0] <= r["x"] < CP.STUDY[2] and CP.STUDY[1] < r["y"] <= CP.STUDY[3]:
            v = int(lay[int((ltr.f - r["y"]) // ltr.a), int((r["x"] - ltr.c) // ltr.a)])
            rows.append({"id": r["id"], "layer": names.get(v, f"class {v}"), "pilot": r["statue tip"]["surface"]})
    out["study_area_observers_vs_solid_column_layer"] = {
        "n": len(rows), "agree": sum(a["layer"] == a["pilot"] for a in rows),
        "disagree": [a for a in rows if a["layer"] != a["pilot"]]}
    forced = answers(run(force_mshr=True, write=False))
    normal = answers(results)
    diff = [{"id": k[0], "target": k[1], "model": k[2], "slice2": normal[k], "vendor_3ft": forced[k]}
            for k in normal if k[2] == "surface" and normal[k] != forced[k]]
    out["vendor_3ft_surface_vs_slice2"] = {"compared": sum(k[2] == "surface" for k in normal), "differ": diff}
    return out


def summarize(plan, results):
    from collections import Counter
    counts = {}
    for tn in ("statue tip", "upper dome (1140 ft, facing)"):
        for model in ("terrain", "surface"):
            counts[f"{tn} / {model}"] = dict(Counter(r[tn][model] for r in results if tn in r))
    counts["deck observers"] = dict(Counter(r.get("status", "computed") for r in results if r["deck"] is not False
                                            and r["kind"] == "bridge deck"))
    trans = {}
    for tn in ("statue tip", "upper dome (1140 ft, facing)"):
        for model in ("terrain", "surface"):
            for off in CP.SETTINGS["offsets_ft"]:
                line = [r for r in results if r["kind"] in ("corridor", "offset") and r["offset_ft"] == off and tn in r]
                line.sort(key=lambda r: r["station_ft"])
                ch = []
                for a, b in zip(line, line[1:]):
                    if a[tn][model] != b[tn][model]:
                        ch.append([a["station_ft"], a[tn][model], b["station_ft"], b[tn][model]])
                trans[f"{tn} / {model} / offset {off:+.0f}"] = ch
    bins = [0, 50, 150, 500, 2000, 1e9]
    labels = ["under 50 ft", "50-150 ft", "150-500 ft", "500-2,000 ft", "2,000 ft or more"]
    near = {}
    for tn in ("statue tip", "upper dome (1140 ft, facing)"):
        c = Counter()
        for r in results:
            if tn in r and r[tn]["surface"] == "blocked":
                v = r[tn]["surface_scenarios"]["gaps empty"]["first_blocker_from_observer_ft"]
                c[labels[int(np.digitize(v, bins)) - 1]] += 1
        near[tn] = {k: c.get(k, 0) for k in labels}
    return {"counts": counts, "transitions": trans, "surface_first_blocker_from_observer": near,
            "stations": [plan["stations"][0]["station_ft"], plan["stations"][-1]["station_ft"]],
            "n_observers": len(results)}


def report(rec):
    R = rec["observers"]
    L = ["# US 151 corridor pilot: terrain and surveyed-surface lines to the Capitol", "",
         "Model results only; no place has been visited. Generated by `src/corridor_pilot.py run`.", ""]
    L.append("## Counts")
    for k, v in rec["summary"]["counts"].items():
        L.append(f"- {k}: " + ", ".join(f"{a} {b}" for a, b in sorted(v.items())))
    L += ["", "## Corridor centre line (offset 0)", "",
          "| station ft | id | tip terrain | tip surface | dome terrain | dome surface | tip terrain need ft |",
          "|---|---|---|---|---|---|---|"]
    for r in sorted([r for r in R if r["kind"] == "corridor"], key=lambda r: r["station_ft"]):
        a, b = r["statue tip"], r["upper dome (1140 ft, facing)"]
        L.append(f"| {r['station_ft']:.0f} | {r['id']} | {a['terrain']} | {a['surface']} | {b['terrain']} | "
                 f"{b['surface']} | {a.get('terrain_need_ft', float('nan')):.1f} |")
    L += ["", "## Observers with any visible answer", "",
          "| id | kind | station | offset | tip terrain | tip surface | dome terrain | dome surface |", "|---|---|---|---|---|---|---|---|"]
    for r in R:
        if "statue tip" not in r:
            continue
        a, b = r["statue tip"], r["upper dome (1140 ft, facing)"]
        if "visible" in (a["terrain"], a["surface"], b["terrain"], b["surface"]):
            L.append(f"| {r['id']} | {r['kind']} | {r['station_ft']:.0f} | {r['offset_ft']:+.0f} | {a['terrain']} | "
                     f"{a['surface']} | {b['terrain']} | {b['surface']} |")
    L += ["", "## Nearest surface blocker, seen from the observer (gaps empty, blocked lines)", ""]
    for tn, v in rec["summary"]["surface_first_blocker_from_observer"].items():
        L.append(f"- {tn}: " + ", ".join(f"{k} {n}" for k, n in v.items()))
    L += ["", "## Open points and their neighbours (statue tip, surface; first blocker from the observer)", ""]
    by = {(r["station_ft"], r["offset_ft"]): r for r in R if r["kind"] in ("corridor", "offset")}
    step = CP.SETTINGS["station_step_ft"]
    for (st, off), r in sorted(by.items()):
        if r["statue tip"]["surface"] != "visible":
            continue
        cells = []
        for dst, doff in ((-step, 0), (step, 0), (0, -500), (0, 500)):
            q = by.get((st + dst, off + doff))
            if q is None:
                continue
            a = q["statue tip"]
            fb = a["surface_scenarios"]["gaps empty"].get("first_blocker_from_observer_ft")
            cells.append(f"{q['id']} {a['surface']}" + (f" at {fb:.0f} ft" if a["surface"] == "blocked" else ""))
        L.append(f"- {r['id']}: " + "; ".join(cells))
    L += ["", "## Bridge observers", ""]
    for r in R:
        if r["kind"].startswith("bridge") or r["kind"].startswith("under"):
            a = r.get("statue tip", {})
            L.append(f"- {r['id']} ({r['station_ft']:.0f} ft): {r.get('status', '')} "
                     f"{json.dumps(r['deck']) if isinstance(r['deck'], dict) else ''} tip terrain {a.get('terrain')}, "
                     f"surface {a.get('surface')}")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    run()
