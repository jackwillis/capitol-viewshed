"""The Capitol as an extended landmark: which of its parts a line of sight reaches (#13).

A bounded research experiment, not a model layer. The statue-tip baseline
(solid_column.exact_line to the working target over the capped surface) is not
changed; everything here is computed beside it.

Geometry. The landmark is the Capitol as it appears in the 2024 surveyed surface:
inside a mask (the OSM building outline, grown by one cell) the highest kept
return per 1.5 ft cell, read as a solid column, with the statue restored. Its
parts are named by height bands measured from the point cloud (see `audit`):
statue, lantern, dome (upper and lower half), drum and colonnade, and the
wings and body. This is 2.5-D: no overhangs, the colonnade is solid, and
nadir LiDAR samples vertical walls sparsely. See docs/landmark-extent.md.

Two measurements, defined before testing:

1. Rendered extent ("silhouette"). From the eye, rays on a regular grid of
   azimuth and elevation are cast over a surface; each ray stops at the first
   column it passes below. A ray "sees" a part if it stops on a Capitol cell in
   that part's band. The *reference* is the same rendering over bare terrain
   plus the Capitol alone, so the Capitol hides its own far side and lower parts
   (self-occlusion) exactly as in the full scene. The visible fraction of a part
   is its solid angle in the full scene over its solid angle in the reference.
   Every ray that sees a part in the full scene also sees it in the reference,
   because the full surface is never below the reference outside the mask and
   equal inside it (checked per view).
2. Point samples. A fixed, named set of 3-D points just outside the Capitol's
   surface (statue tip and foot; rings around the lantern, dome and drum), each
   tested with the same exact line calculation as the baseline. A sample counts
   only if it is clear in the reference (it faces the observer and nothing of
   the Capitol hides it); the metric is the share of those that stay clear.

Nothing here is a probability of recognition, aesthetic quality or a field
result. A share of point samples is not a share of projected area.

Run: scripts/in-container.sh python -I src/landmark_extent.py [--window]
Writes data/derived/landmark_extent/ (gitignored).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import solid_column as S  # noqa: E402
import terrain_los as tl  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SKY, OTHER = 0, 1
STATUE, LANTERN, DOME_UPPER, DOME_LOWER, DRUM, BODY = 10, 11, 12, 13, 14, 15
NAMES = {SKY: "nothing (sky or past the scene)", OTHER: "not the Capitol", STATUE: "statue",
         LANTERN: "lantern", DOME_UPPER: "dome, upper half", DOME_LOWER: "dome, lower half",
         DRUM: "drum and colonnade", BODY: "wings and body"}
PARTS = (STATUE, LANTERN, DOME_UPPER, DOME_LOWER, DRUM, BODY)
UPPER = (STATUE, LANTERN, DOME_UPPER, DOME_LOWER, DRUM)   # the dome group seen above the roofs


def curvature_c(cc: float, unit_m: float = tl.US_FT_M) -> float:
    """Apparent drop is c * s**2 at horizontal distance s (same convention as exact_line)."""
    return cc / (2.0 * tl.GRS80_A_M / unit_m)


# --- ray casting ------------------------------------------------------------------------------

def ray_chords(shape, tr, ox, oy, phi, smax):
    """Cells crossed by the horizontal ray from (ox, oy) along math angle phi
    (radians, east = 0, counter-clockwise), from the observer's cell edge out to
    smax or the grid edge. Returns (sa, sb, rows, cols): the chord of each cell
    in distance along the ray. The observer's own cell is left out (it is never
    an obstacle, as in the baseline)."""
    cell, west, north = tr.a, tr.c, tr.f
    h, w = shape
    dx, dy = math.cos(phi), math.sin(phi)
    parts = [np.array([0.0, smax])]
    for p0, d, sign in ((ox - west, dx, 1.0), (north - oy, dy, -1.0)):
        dd = sign * d
        if abs(dd) > 1e-12:
            end = p0 + dd * smax
            lo, hi = sorted((p0, end))
            ks = np.arange(math.floor(lo / cell) + 1, math.ceil(hi / cell)) * cell
            parts.append((ks - p0) / dd)
    s = np.unique(np.concatenate(parts))
    s = s[(s >= 0) & (s <= smax)]
    sa, sb = s[:-1], s[1:]
    k = sb - sa > 1e-9
    sa, sb = sa[k], sb[k]
    sm = 0.5 * (sa + sb)
    cols = np.floor((ox + sm * dx - west) / cell).astype(np.int64)
    rows = np.floor((north - (oy + sm * dy)) / cell).astype(np.int64)
    out = (rows < 0) | (rows >= h) | (cols < 0) | (cols >= w)
    if out.any():
        n = int(np.argmax(out))
        sa, sb, rows, cols = sa[:n], sb[:n], rows[:n], cols[:n]
    orow, ocol = int((north - oy) // cell), int((ox - west) // cell)
    k = ~((rows == orow) & (cols == ocol))
    return sa[k], sb[k], rows[k], cols[k]


def render(top, tr, ox, oy, eye_z, phis, els, smax, cc):
    """First column hit by each ray of an azimuth x elevation grid.

    A ray at elevation angle el passes below a column of height z at distance s
    when z - c s^2 - eye_z > s tan(el). Over one cell's chord, the left side
    minus the right is extremal at the chord's ends for any s below
    sqrt(|z - eye_z| / c) (tens of km here), so the two ends decide it exactly.
    Returns rows, cols (-1 where nothing is hit) and the hit height, each (n_az, n_el).
    """
    c = curvature_c(cc)
    t = np.tan(np.asarray(els, float))
    if np.any(np.diff(t) <= 0):
        raise ValueError("elevations must increase")
    R = np.full((len(phis), len(t)), -1, np.int64)
    C = np.full_like(R, -1)
    Z = np.full(R.shape, np.nan)
    for i, phi in enumerate(phis):
        sa, sb, rr, cl = ray_chords(top.shape, tr, ox, oy, phi, smax)
        if sa.size == 0:
            continue
        z = top[rr, cl].astype(float)
        if not np.all(np.isfinite(z)):
            raise ValueError("render needs a surface without holes")
        sa_ = np.maximum(sa, 1e-6)
        ga = (z - c * sa_ * sa_ - eye_z) / sa_
        gb = (z - c * sb * sb - eye_z) / sb
        M = np.maximum.accumulate(np.maximum(ga, gb))
        j = np.searchsorted(M, t, side="right")          # first chord with max(ga, gb) > tan(el)
        hit = j < sa.size
        jj, tj = j[hit], t[hit]
        wall = ga[jj] > tj                                # below the column top already at entry
        zr = eye_z + sa[jj] * tj + c * sa[jj] ** 2
        R[i, hit], C[i, hit] = rr[jj], cl[jj]
        Z[i, hit] = np.where(wall, zr, z[jj])
    return R, C, Z


def label_hits(R, C, Z, tr, mask, axis_xy, bands):
    """Name the part each ray stops on. bands: (code, zmin, zmax, rmax_from_axis),
    tried in order inside the mask; a Capitol hit matching none is BODY."""
    lab = np.full(R.shape, SKY, np.int16)
    hit = R >= 0
    if not hit.any():
        return lab
    r, c, z = R[hit], C[hit], Z[hit]
    cap = mask[r, c]
    x = tr.c + tr.a * (c + 0.5)
    y = tr.f + tr.e * (r + 0.5)
    d = np.hypot(x - axis_xy[0], y - axis_xy[1])
    out = np.where(cap, BODY, OTHER).astype(np.int16)
    done = ~cap
    for code, zmin, zmax, rmax in bands:
        m = ~done & (z >= zmin) & (z < zmax) & (d <= rmax)
        out[m] = code
        done |= m
    lab[hit] = out
    return lab


def view_grid(mask, top, ground, tr, ox, oy, eye_z, res_ft, axis_xy, max_rays=1600, margin_cells=2):
    """Azimuths and elevations covering the Capitol mask as seen from the eye,
    spaced res_ft at the distance of the dome axis (an angular step, so near
    parts are sampled more finely than res_ft)."""
    rr, cc_ = np.nonzero(mask)
    x = tr.c + tr.a * (cc_ + 0.5)
    y = tr.f + tr.e * (rr + 0.5)
    s = np.hypot(x - ox, y - oy)
    D = math.hypot(axis_xy[0] - ox, axis_xy[1] - oy)
    a0 = math.atan2(axis_xy[1] - oy, axis_xy[0] - ox)
    a = (np.arctan2(y - oy, x - ox) - a0 + math.pi) % (2 * math.pi) - math.pi
    half = 0.75 * math.sqrt(2) * tr.a
    pad_a = np.arcsin(np.clip(half / np.maximum(s, half), 0, 1))
    step = res_ft / max(D, 1.0)
    lo_a, hi_a = float((a - pad_a).min()) - margin_cells * step, float((a + pad_a).max()) + margin_cells * step
    sn = np.maximum(s - half, 0.5)
    el_lo = float(np.arctan((ground[rr, cc_] - eye_z) / np.maximum(s + half, 0.5)).min())
    el_hi = float(np.arctan((top[rr, cc_] - eye_z) / sn).max())
    el_lo -= margin_cells * step
    el_hi = min(el_hi + margin_cells * step, math.radians(89.0))
    step_a = max(step, (hi_a - lo_a) / max_rays)
    step_e = max(step, (el_hi - el_lo) / max_rays)
    phis = a0 + np.arange(lo_a + step_a / 2, hi_a, step_a)
    els = np.arange(el_lo + step_e / 2, el_hi, step_e)
    smax = float(s.max() + 2 * tr.a)
    return phis, els, step_a, step_e, smax


def extent_metrics(ref, full, els, step_a, step_e):
    """Solid angle (deg^2) per part in the reference and the full scene, the
    visible fraction, and apparent angular extents (degrees)."""
    w = np.cos(np.asarray(els))[None, :] * step_a * step_e * (180 / math.pi) ** 2
    w = np.broadcast_to(w, ref.shape)
    eld = np.degrees(np.asarray(els))
    out = {"subset_violations": int(((full >= STATUE) & (full != ref)).sum()), "parts": {}}

    def span(sel):
        cols = np.nonzero(sel.any(axis=1))[0]
        rows = np.nonzero(sel.any(axis=0))[0]
        if rows.size == 0:
            return None
        return {"height_deg": float(eld[rows.max()] - eld[rows.min()] + math.degrees(step_e)),
                "width_deg": float((cols.max() - cols.min() + 1) * math.degrees(step_a)),
                "top_el_deg": float(eld[rows.max()]), "bottom_el_deg": float(eld[rows.min()])}

    groups = {NAMES[p]: (p,) for p in PARTS}
    groups["dome group (statue to drum)"] = UPPER
    groups["whole Capitol"] = PARTS
    for name, codes in groups.items():
        r = np.isin(ref, codes)
        v = np.isin(full, codes)
        a_r, a_v = float(w[r].sum()), float(w[v].sum())
        out["parts"][name] = {"ref_deg2": a_r, "visible_deg2": a_v,
                              "fraction": (a_v / a_r) if a_r > 0 else None,
                              "ref_rays": int(r.sum()), "visible_rays": int(v.sum()),
                              "ref_extent": span(r), "visible_extent": span(v)}
    return out


def visibility_word(frac, rays, min_rays=3):
    """Pre-registered wording of a visible fraction (docs/landmark-extent.md)."""
    if frac is None:
        return "not in view"
    if rays < min_rays or frac < 0.01:
        return "hidden"
    if frac >= 0.9:
        return "clear"
    return "partly visible"


# --- per-part readout for a tapped place (research prototype, #3 / #13) ------------------------

READOUT_PARTS = ((STATUE, "statue"), (LANTERN, "lantern"), (DOME_UPPER, "dome_upper"),
                 (DOME_LOWER, "dome_lower"), (DRUM, "drum"))
DOME_GROUP = "dome group (statue to drum)"
READOUT_CAVEATS = (
    "Research prototype (#13): not part of the public map. The map's result is still the line to the statue tip.",
    "Leaf-off lidar (April 2024): trees are treated as solid, so a view through bare branches counts as hidden.",
    "2.5-D surface: each 1.5 ft cell is a solid column, so there are no overhangs and the colonnade is solid.",
    "Part boundaries are horizontal height bands read from the lidar. They have not been checked against "
    "published dimensions or field photos.",
    "Shares are of apparent (solid-angle) area in a geometric rendering, not of what a person recognises. "
    "Nothing here is a field observation.",
)


def _readout_entry(q):
    return {"word": visibility_word(q["fraction"], q["visible_rays"]),
            "share": None if q["fraction"] is None else round(float(q["fraction"]), 4),
            "seen_deg2": round(float(q["visible_deg2"]), 6), "in_view_deg2": round(float(q["ref_deg2"]), 6)}


def part_readout(metrics, tip=None):
    """The words of one viewpoint, per part and for the dome group, from `view` metrics.

    The share is relative to the reference (terrain plus the Capitol alone), so what is lost
    in the share is lost to foreground obstructions only; "not in view" means the building
    itself hides the whole part. `tip` is the unchanged baseline result, if known."""
    parts = [{"part": key, "name": NAMES[code], **_readout_entry(metrics["parts"][NAMES[code]])}
             for code, key in READOUT_PARTS]
    out = {"parts": parts, "dome_group": _readout_entry(metrics["parts"][DOME_GROUP])}
    if tip is not None:
        out["tip"] = tip
    return out


def readout_document(points, *, model, synthetic, source=None, match_ft=15.0):
    """The small per-point JSON the viewer's research mode reads (never listed in layers.json)."""
    return {"kind": "capitol-parts-research", "research_only": True, "synthetic": bool(synthetic),
            "model": model, "bands_verified": False, "match_ft": match_ft, "caveats": list(READOUT_CAVEATS),
            "source": source or {}, "points": points}


def readout_from_record(record, to_lonlat, scenario="gaps filled"):
    """Per-point readouts from a saved viewpoint run (landmark_extent.json); no recomputation.
    Viewpoints with the eye inside the surface are listed without parts."""
    pts = []
    for v in record["viewpoints"]:
        lon, lat = to_lonlat(v["x"], v["y"])
        p = {"label": v["name"], "lat": round(float(lat), 7), "lon": round(float(lon), 7)}
        m = v.get("extent", {}).get(scenario)
        if m is None:
            p["eye_inside"] = True
        else:
            p.update(part_readout(m, tip=v["tip_baseline"][scenario]))
        pts.append(p)
    model = (f"2024 surveyed surface, exact solid columns, {scenario}; eye {record.get('eye_ft', 5.25)} ft; "
             "leaf-off, 2.5-D")
    src = {"generated_utc": record.get("generated_utc"), "code_sha256": record.get("code_sha256"),
           "bands_used": record.get("bands_used")}
    return readout_document(pts, model=model, synthetic=bool(record.get("synthetic")), source=src)


# --- point samples ----------------------------------------------------------------------------

def standoff_point(top, tr, axis_xy, phi, z, rmax, standoff, step=0.25):
    """The point at height z on bearing phi from the axis, `standoff` outside the
    outermost cell (within rmax) whose column reaches z. None if none does.
    The point's own cell is then below z, so leaving it out of the line test
    (as exact_line does) removes nothing of the building."""
    def cell_top(r):
        x, y = axis_xy[0] + r * math.cos(phi), axis_xy[1] + r * math.sin(phi)
        return top[int((tr.f - y) // tr.a), int((x - tr.c) // tr.a)], x, y
    rs = np.arange(0.0, rmax + 1e-9, step)
    reach = [cell_top(r)[0] >= z for r in rs]
    if not any(reach):
        return None
    r = rs[max(i for i, v in enumerate(reach) if v)] + standoff
    while True:
        zt, x, y = cell_top(r)
        if zt < z:
            return {"x": x, "y": y, "z": z, "r": r}
        r += step


def sample_set(top_full, top_capped, tr, axis_xy, target, cfg):
    """The fixed point sample set: list of dicts with name, part, surface key."""
    out = [{"name": "statue tip (baseline target)", "part": STATUE, "surface": "capped",
            "x": target[0], "y": target[1], "z": target[2], "bearing_deg": None}]
    for z in cfg["statue_axis_z"]:
        out.append({"name": f"statue at {z:g} ft", "part": STATUE, "surface": "capped",
                    "x": target[0], "y": target[1], "z": z, "bearing_deg": None})
    for ring in cfg["rings"]:
        for k in range(ring["n"]):
            brg = 360.0 * k / ring["n"]
            phi = math.radians(90.0 - brg)
            p = standoff_point(top_full, tr, axis_xy, phi, ring["z"], ring["rmax"], cfg["standoff_ft"])
            if p is None:
                continue
            out.append({"name": f"{ring['name']} {brg:05.1f}", "part": ring["part"], "surface": "full",
                        "x": p["x"], "y": p["y"], "z": p["z"], "bearing_deg": brg, "r_ft": p["r"]})
    return out


def facing_samples(top_full, tr, axis_xy, target, cfg, ox, oy):
    """One sample per ring height on the observer's own bearing from the axis."""
    phi = math.atan2(oy - axis_xy[1], ox - axis_xy[0])
    brg = (90.0 - math.degrees(phi)) % 360
    out = [{"name": "statue tip (baseline target)", "part": STATUE, "surface": "capped",
            "x": target[0], "y": target[1], "z": target[2], "bearing_deg": None}]
    for ring in cfg["rings"]:
        p = standoff_point(top_full, tr, axis_xy, phi, ring["z"], ring["rmax"], cfg["standoff_ft"])
        if p is not None:
            out.append({"name": f"{ring['name']}, facing", "part": ring["part"], "surface": "full",
                        "x": p["x"], "y": p["y"], "z": p["z"], "bearing_deg": brg, "r_ft": p["r"]})
    return out


def line_clear(top, ground, tr, p, ox, oy, eye, cc):
    res = S.exact_line(top, ground, tr, p["x"], p["y"], p["z"], ox, oy, eye, cc)
    return None if res is None else not res["blocked"]


# --- surfaces ---------------------------------------------------------------------------------

def with_statue(capped, raw, tr, target_xy, radius):
    """The capped surface with the statue's own returns put back inside `radius`
    (cells without a return keep the cap level)."""
    out = capped.copy()
    h, w = out.shape
    cell = tr.a
    c0, c1 = int((target_xy[0] - radius - tr.c) // cell) - 1, int((target_xy[0] + radius - tr.c) // cell) + 2
    r0, r1 = int((tr.f - target_xy[1] - radius) // cell) - 1, int((tr.f - target_xy[1] + radius) // cell) + 2
    xs = tr.c + cell * (np.arange(c0, c1) + 0.5)
    ys = tr.f - cell * (np.arange(r0, r1) + 0.5)
    win = np.hypot(xs[None, :] - target_xy[0], ys[:, None] - target_xy[1]) <= radius
    sub, rs = out[r0:r1, c0:c1], raw[r0:r1, c0:c1]
    m = win & np.isfinite(rs)
    sub[m] = np.maximum(sub[m], rs[m])
    return out, {"cells_in_radius": int(win.sum()), "cells_restored": int(m.sum()),
                 "cells_without_return": int((win & ~np.isfinite(rs)).sum())}


def reference_surface(full, ground, mask):
    """Bare terrain plus the Capitol alone: the Capitol's own cells from `full`."""
    return np.where(mask, full, ground).astype(full.dtype)


def view(full, ref, ground, mask, tr, ox, oy, eye, cc, axis_xy, bands, res_ft):
    eye_z = float(ground[int((tr.f - oy) // tr.a), int((ox - tr.c) // tr.a)]) + eye
    phis, els, sa, se, smax = view_grid(mask, ref, ground, tr, ox, oy, eye_z, res_ft, axis_xy)
    t0 = time.perf_counter()
    Rr, Cr, Zr = render(ref, tr, ox, oy, eye_z, phis, els, smax, cc)
    Rf, Cf, Zf = render(full, tr, ox, oy, eye_z, phis, els, smax, cc)
    lr = label_hits(Rr, Cr, Zr, tr, mask, axis_xy, bands)
    lf = label_hits(Rf, Cf, Zf, tr, mask, axis_xy, bands)
    m = extent_metrics(lr, lf, els, sa, se)
    m.update(rays=int(lr.size), step_deg=[math.degrees(sa), math.degrees(se)],
             seconds=time.perf_counter() - t0, eye_z=eye_z)
    return m, (phis, els, lr, lf)


# --- the real-data experiment -----------------------------------------------------------------

class Inputs:
    """The verified Slice 1 / Slice 2 / solid-column inputs, read by window so
    that memory stays bounded (a full 7,500 x 7,500 float grid is 225 MB)."""

    def __init__(self):
        import rasterio
        import handoff
        s1, s2 = ROOT / "data/derived/slice1", ROOT / "data/derived/slice2"
        self.man = json.loads((s2 / "manifest.json").read_text())
        if not self.man.get("complete"):
            raise SystemExit("Slice 2 manifest is not complete")
        listed = {Path(p).name: v for p, v in self.man["outputs"].items()}
        s1man = json.loads((s1 / "manifest.json").read_text())
        listed1 = {Path(p).name: v for p, v in s1man["outputs"].items()}
        scm = json.loads((ROOT / "data/derived/solid_column/manifest.json").read_text())
        listed_sc = {Path(p).name: v for p, v in scm["outputs"].items()}
        self.paths = {"dem": s1 / "dem_1.5ft.tif", "hi": s2 / "surface_obstruction_high_1.5ft.tif",
                      "lo": s2 / "surface_obstruction_low_1.5ft.tif",
                      "raw": s2 / "surface_highest_return_1.5ft.tif",
                      "counts": s2 / "surface_return_counts_1.5ft.tif",
                      "layer": ROOT / "data/derived/solid_column/solid_classes_1.5ft.tif"}
        self.inputs = {}
        for k, p in self.paths.items():
            h = handoff.sha256(p)
            want = {s1: listed1, s2: listed}.get(p.parent, listed_sc).get(p.name, {}).get("sha256")
            if want != h:
                raise SystemExit(f"{p.name} is not the file its manifest lists")
            self.inputs[k] = {"path": str(p.relative_to(ROOT)), "sha256": h}
        if scm["inputs"]["slice2_manifest"]["sha256"] != handoff.sha256(s2 / "manifest.json"):
            raise SystemExit("the solid-column layer was made from a different Slice 2 run")
        self.inputs["slice2_manifest"] = {"sha256": handoff.sha256(s2 / "manifest.json")}
        self.inputs["solid_column_manifest"] = {"sha256": handoff.sha256(ROOT / "data/derived/solid_column/manifest.json")}
        with rasterio.open(self.paths["dem"]) as d:
            self.tr, self.crs, self.shape = d.transform, d.crs, d.shape

    def window(self, x0, y0, x1, y1):
        import rasterio
        from rasterio.windows import Window
        tr = self.tr
        c0 = max(0, int((x0 - tr.c) // tr.a)); c1 = min(self.shape[1], int((x1 - tr.c) // tr.a) + 1)
        r0 = max(0, int((tr.f - y1) // tr.a)); r1 = min(self.shape[0], int((tr.f - y0) // tr.a) + 1)
        win = Window(c0, r0, c1 - c0, r1 - r0)
        out = {}
        for k in ("dem", "hi", "lo", "raw", "layer"):
            with rasterio.open(self.paths[k]) as d:
                out[k] = d.read(1, window=win)
        with rasterio.open(self.paths["counts"]) as d:
            raised, multi = d.read(2, window=win), d.read(3, window=win)
        out["veg"] = (raised > 0) & (multi.astype(np.int32) * 2 >= raised)  # mostly multi-return raised returns
        from rasterio.transform import Affine
        wt = Affine(tr.a, 0, tr.c + c0 * tr.a, 0, tr.e, tr.f + r0 * tr.e)
        return out, wt


def build_surfaces(arr, tr, mask, target_xy, cap_r, vegetation_removed):
    surf, info = {}, {}
    for k, key in (("gaps filled", "hi"), ("gaps empty", "lo")):
        full, info[k] = with_statue(arr[key], arr["raw"], tr, target_xy, cap_r)
        surf[k] = {"capped": arr[key], "full": full, "ref": reference_surface(full, arr["dem"], mask),
                   "ref_capped": reference_surface(arr[key], arr["dem"], mask)}
    if vegetation_removed:
        veg = arr["veg"] & ~mask
        surf["gaps filled, vegetation-like columns removed"] = {
            "capped": np.where(veg, arr["dem"], arr["hi"]).astype(np.float32),
            "full": np.where(veg, arr["dem"], surf["gaps filled"]["full"]).astype(np.float32),
            "ref": surf["gaps filled"]["ref"], "ref_capped": surf["gaps filled"]["ref_capped"]}
        info["vegetation_like_cells_removed_in_window"] = int(veg.sum())
    return surf, info


def capitol_mask(shape, tr, osm_path, way_id, grow_cells):
    from pyproj import Transformer
    from rasterio.features import rasterize
    from shapely.geometry import Polygon
    d = json.loads(Path(osm_path).read_text())
    way = next(e for e in d["elements"] if e["type"] == "way" and e["id"] == way_id)
    f = Transformer.from_crs("EPSG:4326", "EPSG:7599", always_xy=True)
    poly = Polygon([f.transform(p["lon"], p["lat"]) for p in way["geometry"]])
    m = rasterize([(poly, 1)], out_shape=shape, transform=tr, dtype="uint8").astype(bool)
    for _ in range(grow_cells):
        g = m.copy()
        g[1:] |= m[:-1]; g[:-1] |= m[1:]; g[:, 1:] |= m[:, :-1]; g[:, :-1] |= m[:, 1:]
        m = g
    return m, poly, way.get("tags", {})


def audit(cfg, arr, tr, mask, poly, osm_tags, axis_xy):
    """Read-only geometry audit from the point cloud and the gridded surfaces."""
    from pyproj import Transformer
    pts_path = ROOT / "data/derived/landmark_extent/capitol_points.npy"
    tx, ty, tz = cfg["target"]["x"], cfg["target"]["y"], cfg["target"]["z"]
    A = {"target": {"x": tx, "y": ty, "z": tz}}
    if not pts_path.exists():
        import laspy
        P = []
        for f in cfg["audit"]["laz"]:
            las = laspy.read(ROOT / f)
            x, y = np.asarray(las.x), np.asarray(las.y)
            m = (np.abs(x - tx) < 400) & (np.abs(y - ty) < 400)
            P.append(np.c_[x[m], y[m], np.asarray(las.z)[m], np.asarray(las.classification)[m],
                           np.asarray(las.withheld).astype(bool)[m],
                           np.asarray(las.return_number)[m], np.asarray(las.number_of_returns)[m]])
            A.setdefault("laz_crs", str(las.header.parse_crs().name))
        np.save(pts_path, np.vstack(P))
    P = np.load(pts_path)
    keep = (P[:, 4] == 0) & ~np.isin(P[:, 3], [7, 18])
    x, y, z = P[keep, 0], P[keep, 1], P[keep, 2]
    A["points_within_400ft_box"] = {"all": int(len(P)), "kept": int(keep.sum())}
    # Dome axis: circle fits to the outermost return per 5-degree sector in height bands.
    fits = []
    for lo, hi, rmax in cfg["audit"]["axis_bands"]:
        r = np.hypot(x - tx, y - ty)
        s = (z > lo) & (z < hi) & (r < rmax)
        sec = (np.degrees(np.arctan2(y - ty, x - tx)) % 360) // 5
        X, Y = [], []
        for q in np.unique(sec[s]):
            t = s & (sec == q)
            i = np.argmax(r[t]); X.append(x[t][i] - tx); Y.append(y[t][i] - ty)
        X, Y = np.array(X), np.array(Y)
        M = np.c_[2 * X, 2 * Y, np.ones_like(X)]
        cx, cy, k = np.linalg.lstsq(M, X ** 2 + Y ** 2, rcond=None)[0]
        R = math.sqrt(k + cx ** 2 + cy ** 2)
        fits.append({"z_band": [lo, hi], "offset_from_target_ft": [float(cx), float(cy)], "radius_ft": float(R),
                     "rms_ft": float((np.hypot(X - cx, Y - cy) - R).std()), "sectors": int(len(X))})
    A["axis_fits"] = fits
    A["axis_used"] = {"x": axis_xy[0], "y": axis_xy[1],
                      "offset_from_target_ft": float(math.hypot(axis_xy[0] - tx, axis_xy[1] - ty))}
    om = cfg["audit"]["ngs_om1081_nad83_1991"]
    f = Transformer.from_crs("EPSG:4269", "EPSG:7599", always_xy=True)
    ox_, oy_ = f.transform(om["lon"], om["lat"])
    A["ngs_om1081"] = {"x": ox_, "y": oy_, "to_target_ft": math.hypot(ox_ - tx, oy_ - ty),
                       "to_axis_ft": math.hypot(ox_ - axis_xy[0], oy_ - axis_xy[1]),
                       "note": "NAD 83(1991) treated as NAD83(2011): a few cm; third-order station, no elevation"}
    ra = np.hypot(x - axis_xy[0], y - axis_xy[1])
    prof = []
    for r0 in np.arange(0, 90, 1.5):
        s = (ra >= r0) & (ra < r0 + 1.5)
        if s.any():
            prof.append({"r_ft": [float(r0), float(r0 + 1.5)], "n": int(s.sum()), "max_z": float(z[s].max()),
                         "p90_z": float(np.percentile(z[s], 90))})
    A["radial_profile_from_axis"] = prof
    st = (np.hypot(x - tx, y - ty) < 6) & (z > cfg["bands"]["statue"][0] + 1.0)
    A["statue_returns"] = {"n": int(st.sum()), "z_max": float(z[st].max()), "z_min": float(z[st].min()),
                           "xy_spread_ft": [float(np.ptp(x[st])), float(np.ptp(y[st]))],
                           "centroid_offset_from_axis_ft": [float(x[st].mean() - axis_xy[0]),
                                                            float(y[st].mean() - axis_xy[1])]}
    # The mask against the surface: raised cells inside, and raised cells just outside.
    nd = arr["hi"] - arr["dem"]
    near = np.zeros_like(mask)
    g = mask.copy()
    for _ in range(int(10 / tr.a)):
        h2 = g.copy(); h2[1:] |= g[:-1]; h2[:-1] |= g[1:]; h2[:, 1:] |= g[:, :-1]; h2[:, :-1] |= g[:, 1:]; g = h2
    near = g & ~mask
    A["mask"] = {"osm_tags": osm_tags, "cells": int(mask.sum()), "area_ft2": float(mask.sum() * tr.a ** 2),
                 "osm_polygon_area_ft2": float(poly.area),
                 "share_raised_over_8ft": float((nd[mask] > 8).mean()),
                 "ring_10ft_outside_share_raised_over_8ft": float((nd[near] > 8).mean()),
                 "ring_10ft_outside_raised_and_mostly_single_return":
                     float(((nd > 8) & ~arr["veg"])[near].mean()),
                 "gap_cells_in_mask": int((~np.isfinite(arr["raw"]) & mask).sum()),
                 "max_z_in_mask": float(arr["hi"][mask].max())}
    return A


def pick_viewpoints(cfg, arr, tr, axis_xy, eye):
    man = json.loads((ROOT / "data/derived/slice2/manifest.json").read_text())
    sl = man["results"]["sightlines"]
    vps = [{"name": s["key"], "group": "slice 2 named sample (" + s["group"] + ")", "x": s["x"], "y": s["y"]}
           for s in sl]
    hi, dem = arr["hi"], arr["dem"]
    for d in cfg["square"]["distances_ft"]:
        for brg in np.arange(0, 360, cfg["square"]["bearing_step_deg"]):
            phi = math.radians(90 - brg)
            moved = None
            for extra in np.arange(0, cfg["square"]["max_move_ft"] + 1e-9, tr.a):
                x = axis_xy[0] + (d + extra) * math.cos(phi)
                y = axis_xy[1] + (d + extra) * math.sin(phi)
                r, c = int((tr.f - y) // tr.a), int((x - tr.c) // tr.a)
                if hi[r, c] - dem[r, c] <= eye:
                    moved = float(extra)
                    break
            vps.append({"name": f"Square ring {d:g} ft, bearing {brg:03.0f}", "group": f"Capitol Square ring {d:g} ft",
                        "x": x, "y": y, "moved_out_ft": moved, "nominal_ft": d, "bearing_deg": float(brg)})
    return vps


def run_viewpoint(vp, cfg, arr, surf, tr, mask, axis_xy, bands, samples, eye, cc):
    ox, oy = vp["x"], vp["y"]
    dem = arr["dem"]
    r, c = int((tr.f - oy) // tr.a), int((ox - tr.c) // tr.a)
    out = dict(vp)
    out["distance_to_axis_ft"] = math.hypot(ox - axis_xy[0], oy - axis_xy[1])
    out["solid_column_layer_class"] = int(arr["layer"][r, c])
    inside = {k: bool(surf[k]["full"][r, c] - dem[r, c] > eye) for k in surf}
    out["eye_inside"] = inside
    tgt = cfg["target"]
    base = {}
    for k in surf:
        res = S.exact_line(surf[k]["capped"], dem, tr, tgt["x"], tgt["y"], tgt["z"], ox, oy, eye, cc)
        base[k] = "eye inside" if inside[k] else ("blocked" if res["blocked"] else "visible")
    out["tip_baseline"] = base
    if inside["gaps filled"]:
        return out
    out["extent"] = {}
    for k in surf:
        if inside[k]:
            continue
        m, _ = view(surf[k]["full"], surf[k]["ref"], dem, mask, tr, ox, oy, eye, cc, axis_xy, bands,
                    cfg["render"]["res_ft"])
        out["extent"][k] = m
    face = facing_samples(surf["gaps filled"]["full"], tr, axis_xy, (tgt["x"], tgt["y"], tgt["z"]), cfg["samples"],
                          ox, oy)
    for setname, ss in (("fixed", samples), ("facing", face)):
        rows = []
        for p in ss:
            row = {"name": p["name"], "part": NAMES[p["part"]]}
            for k in surf:
                if inside[k]:
                    continue
                key = "capped" if p["surface"] == "capped" else "full"
                refkey = "ref_capped" if p["surface"] == "capped" else "ref"
                row[k] = {"ref": line_clear(surf[k][refkey], dem, tr, p, ox, oy, eye, cc),
                          "full": line_clear(surf[k][key], dem, tr, p, ox, oy, eye, cc)}
            rows.append(row)
        out[f"samples_{setname}"] = rows
    return out


def summarize_samples(rows, scen="gaps filled"):
    per = {}
    for r in rows:
        d = per.setdefault(r["part"], {"n": 0, "ref_clear": 0, "clear": 0})
        d["n"] += 1
        d["ref_clear"] += bool(r[scen]["ref"])
        d["clear"] += bool(r[scen]["full"])
    tot = {k: sum(v[k] for v in per.values()) for k in ("n", "ref_clear", "clear")}
    return per, tot


def context(cfg, I):
    c1 = I.man["slice1_config"]
    t = c1["target"]
    if (t["x"], t["y"], t["z"]) != (cfg["target"]["x"], cfg["target"]["y"], cfg["target"]["z"]):
        raise SystemExit("config target differs from the recorded Slice 1 target")
    b = cfg["bands"]
    return {"eye": c1["model"]["eye_height_ft"], "cc": c1["model"]["curvature_refraction"], "t": t,
            "txy": (t["x"], t["y"]), "g": cfg["geometry"],
            "axis_xy": (t["x"] + cfg["geometry"]["axis_offset_ft"][0], t["y"] + cfg["geometry"]["axis_offset_ft"][1]),
            "cap_r": I.man["config"]["target_object"]["radius_ft"],
            "bands": [(STATUE, *b["statue"]), (LANTERN, *b["lantern"]), (DOME_UPPER, *b["dome_upper"]),
                      (DOME_LOWER, *b["dome_lower"]), (DRUM, *b["drum"])]}


def experiment(cfg, I, *, scenarios=None, limit=None, names=None, verbose=True, with_audit=True):
    """Audit, fixed samples, viewpoints and every viewpoint's measurements under cfg."""
    X = context(cfg, I)
    eye, cc, t, txy, g, axis_xy, cap_r, bands = (X[k] for k in ("eye", "cc", "t", "txy", "g", "axis_xy", "cap_r",
                                                                 "bands"))
    veg_on = cfg["scenarios"]["vegetation_removed"] and (scenarios is None or len(scenarios) > 1)
    arr, wt = I.window(axis_xy[0] - 700, axis_xy[1] - 700, axis_xy[0] + 700, axis_xy[1] + 700)
    mask, poly, tags = capitol_mask(arr["dem"].shape, wt, ROOT / g["osm"], g["osm_way"], g["mask_grow_cells"])
    pb = poly.bounds
    A = audit(cfg, arr, wt, mask, poly, tags, axis_xy) if with_audit else None
    surf, info = build_surfaces(arr, wt, mask, txy, cap_r, veg_on)
    if A is not None:
        A["statue_restored"] = {k: v for k, v in info.items() if k in ("gaps filled", "gaps empty")}
    samples = sample_set(surf["gaps filled"]["full"], surf["gaps filled"]["capped"], wt, axis_xy,
                         (t["x"], t["y"], t["z"]), cfg["samples"])
    vps = pick_viewpoints(cfg, {"hi": surf["gaps filled"]["full"], "dem": arr["dem"]}, wt, axis_xy, eye)
    del arr, surf
    if names is not None:
        vps = [v for v in vps if v["name"] in names]
    if limit:
        vps = vps[:limit]
    record = {"description": "Landmark extent experiment (#13): research only, not a model layer",
              "synthetic": False, "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "code_sha256": {f"src/{n}": __import__("handoff").sha256(ROOT / "src" / n)
                              for n in ("landmark_extent.py", "solid_column.py")},
              "inputs": I.inputs, "config": cfg, "eye_ft": eye, "curvature_refraction": cc,
              "bands_used": [[NAMES[c], *v] for c, *v in bands], "audit": A,
              "samples": [{**s, "part": NAMES[s["part"]]} for s in samples], "timing_s": {}}
    results = []
    t0 = time.perf_counter()
    for i, vp in enumerate(vps):
        pad = 30.0
        arr, wt = I.window(min(vp["x"], pb[0]) - pad, min(vp["y"], pb[1]) - pad,
                           max(vp["x"], pb[2]) + pad, max(vp["y"], pb[3]) + pad)
        mask, _, _ = capitol_mask(arr["dem"].shape, wt, ROOT / g["osm"], g["osm_way"], g["mask_grow_cells"])
        surf, info = build_surfaces(arr, wt, mask, txy, cap_r, veg_on)
        if scenarios is not None:
            surf = {k: v for k, v in surf.items() if k in scenarios}
        t1 = time.perf_counter()
        res = run_viewpoint(vp, cfg, arr, surf, wt, mask, axis_xy, bands, samples, eye, cc)
        res["seconds"] = time.perf_counter() - t1
        results.append(res)
        del arr, surf
        ext = res.get("extent", {}).get("gaps filled")
        if verbose:
            print(f"{i + 1}/{len(vps)} {vp['name']}: tip {res['tip_baseline']['gaps filled']}"
                  + ("" if ext is None else f", dome group {ext['parts']['dome group (statue to drum)']['fraction']}")
                  + f" ({res['seconds']:.1f} s)", flush=True)
    record["viewpoints"] = results
    record["timing_s"]["viewpoints"] = time.perf_counter() - t0
    return record, poly


def sensitivity(cfg, I, names):
    """Re-run chosen viewpoints (gaps filled only) with one setting changed at a time."""
    import copy

    def var(label, f):
        c = copy.deepcopy(cfg)
        f(c)
        return label, c

    variants = [var("baseline settings", lambda c: None),
                var("render step 0.25 ft", lambda c: c["render"].update(res_ft=0.25)),
                var("render step 1 ft", lambda c: c["render"].update(res_ft=1.0)),
                var("render step 2 ft", lambda c: c["render"].update(res_ft=2.0)),
                var("render step 4 ft", lambda c: c["render"].update(res_ft=4.0)),
                var("mask not grown", lambda c: c["geometry"].update(mask_grow_cells=0)),
                var("mask grown 3 cells", lambda c: c["geometry"].update(mask_grow_cells=3)),
                var("axis at the target", lambda c: c["geometry"].update(axis_offset_ft=[0.0, 0.0])),
                var("drum from 1016 ft", lambda c: c["bands"].update(drum=[1016.0, 1078.0, 80.0])),
                var("drum from 1030 ft", lambda c: c["bands"].update(drum=[1030.0, 1078.0, 68.0])),
                var("sample standoff 1.5 ft", lambda c: c["samples"].update(standoff_ft=1.5)),
                var("sample rings of 8", lambda c: [r.update(n=8) for r in c["samples"]["rings"]]),
                var("sample rings of 32", lambda c: [r.update(n=32) for r in c["samples"]["rings"]])]
    out = {}
    for label, c in variants:
        t0 = time.perf_counter()
        rec, _ = experiment(c, I, scenarios=("gaps filled",), names=names, verbose=False, with_audit=False)
        rows = {}
        for v in rec["viewpoints"]:
            e = v.get("extent", {}).get("gaps filled")
            fx = v.get("samples_fixed", [])
            per = {}
            for r in fx:
                d = per.setdefault(r["part"], [0, 0])
                d[0] += bool(r["gaps filled"]["full"]); d[1] += bool(r["gaps filled"]["ref"])
            rows[v["name"]] = None if e is None else {
                "parts": {k: q["fraction"] for k, q in e["parts"].items()},
                "visible_deg2": {k: q["visible_deg2"] for k, q in e["parts"].items()},
                "seconds": e["seconds"], "rays": e["rays"],
                "fixed_samples": per, "fixed_total": [sum(a for a, _ in per.values()), sum(b for _, b in per.values())]}
        out[label] = {"rows": rows, "seconds": time.perf_counter() - t0}
        print(f"sensitivity: {label} ({out[label]['seconds']:.0f} s)", flush=True)
    return out


def figures(cfg, I, names, out_png):
    """Rendered views (gaps filled) for a few viewpoints: each part in its colour where
    seen, the same colour pale where the reference sees it and the full scene does not."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    X = context(cfg, I)
    g = X["g"]
    _, poly, _ = capitol_mask((1, 1), I.tr, ROOT / g["osm"], g["osm_way"], 0)
    arr0, wt0 = I.window(X["axis_xy"][0] - 700, X["axis_xy"][1] - 700, X["axis_xy"][0] + 700, X["axis_xy"][1] + 700)
    m0, _, _ = capitol_mask(arr0["dem"].shape, wt0, ROOT / g["osm"], g["osm_way"], g["mask_grow_cells"])
    s0, _ = build_surfaces(arr0, wt0, m0, X["txy"], X["cap_r"], False)
    vps = [v for v in pick_viewpoints(cfg, {"hi": s0["gaps filled"]["full"], "dem": arr0["dem"]}, wt0,
                                      X["axis_xy"], X["eye"]) if v["name"] in names]
    del arr0, s0
    col = {SKY: (1, 1, 1), OTHER: (0.55, 0.55, 0.55), STATUE: (0.85, 0.65, 0.0), LANTERN: (0.85, 0.3, 0.1),
           DOME_UPPER: (0.2, 0.45, 0.8), DOME_LOWER: (0.35, 0.65, 0.9), DRUM: (0.45, 0.3, 0.65), BODY: (0.4, 0.6, 0.35)}
    n = len(vps)
    fig, axs = plt.subplots((n + 1) // 2, 2, figsize=(12, 3.6 * ((n + 1) // 2)))
    pb = poly.bounds
    for ax, vp in zip(axs.flat, vps):
        arr, wt = I.window(min(vp["x"], pb[0]) - 30, min(vp["y"], pb[1]) - 30, max(vp["x"], pb[2]) + 30,
                           max(vp["y"], pb[3]) + 30)
        mask, _, _ = capitol_mask(arr["dem"].shape, wt, ROOT / g["osm"], g["osm_way"], g["mask_grow_cells"])
        surf, _ = build_surfaces(arr, wt, mask, X["txy"], X["cap_r"], False)
        sf = surf["gaps filled"]
        m, (phis, els, lr, lf) = view(sf["full"], sf["ref"], arr["dem"], mask, wt, vp["x"], vp["y"], X["eye"],
                                      X["cc"], X["axis_xy"], X["bands"], cfg["render"]["res_ft"])
        img = np.ones(lr.shape + (3,))
        for code, c in col.items():
            img[lf == code] = c
            hid = (lr == code) & (lf != code)
            if code >= STATUE:
                img[hid] = 0.35 * np.array(c) + 0.65
        img = np.transpose(img, (1, 0, 2))[::-1, ::-1]        # rows: elevation up; columns: left to right
        az = np.degrees(phis - phis.mean())
        ax.imshow(img, extent=[-az[-1], -az[0], np.degrees(els[0]), np.degrees(els[-1])], aspect="equal",
                  interpolation="nearest")
        res = run_viewpoint(vp, cfg, arr, {"gaps filled": sf}, wt, mask, X["axis_xy"], X["bands"], [], X["eye"],
                            X["cc"])
        q = m["parts"]["dome group (statue to drum)"]
        fr = "not in view" if q["fraction"] is None else f"{q['fraction']:.0%}"
        ax.set_title(f"{vp['name']} ({math.hypot(vp['x'] - X['axis_xy'][0], vp['y'] - X['axis_xy'][1]):.0f} ft)\n"
                     f"tip line: {res['tip_baseline']['gaps filled']}; dome group seen: {fr}", fontsize=9)
        ax.set_xlabel("degrees left/right of the view centre", fontsize=8)
        ax.set_ylabel("elevation angle (deg)", fontsize=8)
        ax.tick_params(labelsize=7)
        del arr, surf
    for ax in list(axs.flat)[n:]:
        ax.axis("off")
    from matplotlib.patches import Patch
    fig.legend(handles=[Patch(color=col[c], label=NAMES[c]) for c in (STATUE, LANTERN, DOME_UPPER, DOME_LOWER, DRUM,
                                                                        BODY, OTHER)]
               + [Patch(color=0.35 * np.array(col[DOME_UPPER]) + 0.65, label="pale: Capitol part hidden by "
                                                                               "something else")],
               loc="lower center", ncol=4, fontsize=8)
    fig.suptitle("Research render (#13), 2024 surveyed surface as solid columns, leaf-off trees solid. "
                 "Not field truth; not for publication (#8)", fontsize=9)
    fig.tight_layout(rect=(0, 0.05, 1, 0.97))
    fig.savefig(out_png, dpi=110)


def window_figure(tif, out_png):
    """Map of the window: the baseline class at each sampled cell beside the dome
    group's visible fraction (gaps filled). Not-in-view and eye-inside kept apart."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    import rasterio
    with rasterio.open(tif) as d:
        frac, bits, tip = d.read(1), d.read(2), d.read(3)
        b = d.bounds
    ext = [b.left, b.right, b.bottom, b.top]
    fig, axs = plt.subplots(1, 2, figsize=(13, 6.2))
    tipc = np.full(tip.shape, np.nan)
    for k, v in ((1, 0), (2, 1), (3, 2), (5, 3)):
        tipc[tip == k] = v
    axs[0].imshow(tipc, extent=ext, cmap=ListedColormap(["#5e3c99", "#bdbdbd", "#c2009f", "#01665e"]),
                  vmin=-0.5, vmax=3.5, interpolation="nearest")
    axs[0].set_title("Baseline: line to the statue tip (solid-column layer)\npurple clear, grey blocked, "
                     "magenta unknown, teal eye inside", fontsize=9)
    show = np.where(np.isfinite(frac), frac, np.nan)
    im = axs[1].imshow(show, extent=ext, cmap="viridis", vmin=0, vmax=1, interpolation="nearest")
    notinview = (tip != 5) & ~np.isfinite(frac) & (bits == 0)
    axs[1].imshow(np.where(notinview, 1.0, np.nan), extent=ext, cmap=ListedColormap(["#fdb863"]),
                  interpolation="nearest")
    axs[1].set_title("Share of the dome group (statue to drum) seen, of what the building itself shows\n"
                     "white: eye inside the surface (incl. the Capitol); orange: the building itself hides the whole dome group", fontsize=9)
    fig.colorbar(im, ax=axs[1], fraction=0.04)
    for ax in axs:
        ax.set_xlabel("x (ft, EPSG:7599)", fontsize=8); ax.tick_params(labelsize=7)
    fig.suptitle("Research output (#13): leaf-off trees as solid columns; not field truth; not for publication (#8)",
                 fontsize=9)
    fig.tight_layout()
    fig.savefig(out_png, dpi=110)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config/landmark_extent.toml")
    ap.add_argument("--window", action="store_true", help="run the small windows instead of the viewpoints")
    ap.add_argument("--sensitivity", action="store_true", help="one-at-a-time setting changes on a subset")
    ap.add_argument("--limit", type=int, default=None, help="first N viewpoints only (trial)")
    ap.add_argument("--figures", action="store_true", help="draw rendered views of the sensitivity subset")
    ap.add_argument("--readout", action="store_true",
                    help="per-point part readout JSON from a saved viewpoint run (local research preview only)")
    a = ap.parse_args()
    if a.readout:
        from pyproj import Transformer
        out_dir = ROOT / "data/derived/landmark_extent"
        tf = Transformer.from_crs("EPSG:7599", "EPSG:4326", always_xy=True)
        doc = readout_from_record(json.loads((out_dir / "landmark_extent.json").read_text()), tf.transform)
        (out_dir / "capitol-parts.json").write_text(json.dumps(doc, indent=1))
        print(f"wrote {out_dir / 'capitol-parts.json'} ({len(doc['points'])} points; derived data: never publish, #8)")
        return
    t_all = time.perf_counter()
    cfg = tomllib.loads((ROOT / a.config).read_text())
    out_dir = ROOT / "data/derived/landmark_extent"
    out_dir.mkdir(parents=True, exist_ok=True)
    I = Inputs()
    if a.figures:
        figures(cfg, I, cfg["sensitivity"]["viewpoints"], out_dir / "rendered_views.png")
        print(f"wrote {out_dir / 'rendered_views.png'}")
        for w in cfg["windows"]:
            tag = w["name"].split()[0].lower()
            if (out_dir / f"window_{tag}.tif").exists():
                window_figure(out_dir / f"window_{tag}.tif", out_dir / f"window_{tag}.png")
        return
    if a.window:
        X = context(cfg, I)
        _, poly, _ = capitol_mask((1, 1), I.tr, ROOT / X["g"]["osm"], X["g"]["osm_way"], 0)
        record = {"inputs": I.inputs, "config": cfg,
                  "windows": run_windows(cfg, I, poly, X["g"], X["txy"], X["cap_r"], X["axis_xy"], X["bands"],
                                         X["eye"], X["cc"], out_dir)}
        name = "landmark_extent_windows.json"
    elif a.sensitivity:
        record = {"inputs": I.inputs, "config": cfg, "subset": cfg["sensitivity"]["viewpoints"],
                  "variants": sensitivity(cfg, I, set(cfg["sensitivity"]["viewpoints"]))}
        name = "landmark_extent_sensitivity.json"
    else:
        record, _ = experiment(cfg, I, limit=a.limit)
        name = "landmark_extent.json"
    record.setdefault("timing_s", {})["total"] = time.perf_counter() - t_all
    import resource
    record["max_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    (out_dir / name).write_text(json.dumps(record, indent=1, default=float))
    print(f"wrote {out_dir / name} in {record['timing_s']['total']:.0f} s")


def run_windows(cfg, I, poly, g, txy, cap_r, axis_xy, bands, eye, cc, out_dir):
    """Every `stride` cells in a small window: the baseline layer's class at that
    cell, and each part's visible fraction (gaps filled, solid columns)."""
    import rasterio
    from rasterio.transform import Affine
    out = {}
    pb = poly.bounds
    for w in cfg["windows"]:
        x0, y0, x1, y1 = w["bounds"]
        arr, tr = I.window(min(x0, pb[0]) - 30, min(y0, pb[1]) - 30, max(x1, pb[2]) + 30, max(y1, pb[3]) + 30)
        mask, _, _ = capitol_mask(arr["dem"].shape, tr, ROOT / g["osm"], g["osm_way"], g["mask_grow_cells"])
        surf, _ = build_surfaces(arr, tr, mask, txy, cap_r, False)
        full, ref, dem, layer = surf["gaps filled"]["full"], surf["gaps filled"]["ref"], arr["dem"], arr["layer"]
        st = w["stride_cells"]
        c0, r0 = int((x0 - tr.c) // tr.a), int((tr.f - y1) // tr.a)
        c1, r1 = int((x1 - tr.c) // tr.a), int((tr.f - y0) // tr.a)
        rows, cols = np.arange(r0, r1, st), np.arange(c0, c1, st)
        frac = np.full((len(rows), len(cols)), np.nan, np.float32)
        bits = np.zeros(frac.shape, np.uint8)
        tip = np.zeros(frac.shape, np.uint8)
        t0 = time.perf_counter()
        n = 0
        for i, r in enumerate(rows):
            for j, c in enumerate(cols):
                tip[i, j] = layer[r, c]
                if full[r, c] - dem[r, c] > eye or mask[r, c]:
                    continue
                ox, oy = tr.c + tr.a * (c + 0.5), tr.f + tr.e * (r + 0.5)
                m, _ = view(full, ref, dem, mask, tr, ox, oy, eye, cc, axis_xy, bands, w["res_ft"])
                q = m["parts"]["dome group (statue to drum)"]
                frac[i, j] = np.nan if q["fraction"] is None else q["fraction"]
                v = 0
                for k, p in enumerate(UPPER):
                    q = m["parts"][NAMES[p]]
                    v |= (visibility_word(q["fraction"], q["visible_rays"]) in ("clear", "partly visible")) << k
                bits[i, j] = v
                n += 1
            if i % 20 == 0:
                print(f"  window row {i + 1}/{len(rows)}, {n} views, {time.perf_counter() - t0:.0f} s", flush=True)
        sec = time.perf_counter() - t0
        wt = Affine(tr.a * st, 0, tr.c + c0 * tr.a, 0, tr.e * st, tr.f + r0 * tr.e)
        tag = w["name"].split()[0].lower()
        with rasterio.open(out_dir / f"window_{tag}.tif", "w", driver="GTiff", width=len(cols), height=len(rows),
                           count=3, dtype="float32", crs=I.crs, transform=wt, compress="deflate") as d:
            d.write(np.stack([frac, bits.astype(np.float32), tip.astype(np.float32)]))
            d.update_tags(BANDS="1 dome-group visible fraction (gaps filled); 2 bitmask of parts at least partly "
                                "visible (1 statue, 2 lantern, 4 dome upper, 8 dome lower, 16 drum); 3 baseline "
                                "solid-column layer class at the cell (1 visible, 2 blocked, 3 unknown, 5 eye inside)",
                          NOTE="research only (#13); not a model layer; not for publication (#8)")
        out[w["name"]] = window_summary(frac, bits, tip, n, sec)
        print(f"window {w['name']}: {n} viewpoints in {sec:.0f} s", flush=True)
        del arr, surf
    return out


def window_summary(frac, bits, tip, n, sec):
    ok = np.isfinite(frac)
    tipv, tipb = ok & (tip == 1), ok & (tip == 2)
    def bins(sel):
        f = frac[sel]
        return {"n": int(sel.sum()), "hidden(<1%)": int((f < 0.01).sum()),
                "partly(1-90%)": int(((f >= 0.01) & (f < 0.9)).sum()), "clear(>=90%)": int((f >= 0.9).sum())}
    statue_only = ok & (bits == 1)
    return {"viewpoints": n, "seconds": sec,
            "tip_visible": bins(tipv), "tip_blocked": bins(tipb), "tip_unknown": bins(ok & (tip == 3)),
            "tip_blocked_but_some_part_at_least_partly_visible": int((tipb & (bits > 0)).sum()),
            "tip_visible_but_only_statue_visible": int((tipv & statue_only).sum()),
            "tip_blocked_but_dome_upper_visible": int((tipb & ((bits & 4) > 0)).sum())}


if __name__ == "__main__":
    main()
