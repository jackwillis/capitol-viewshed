"""Terrain + hard obstacles with the ambiguous cases kept explicit (#11/#12).

Plain-array functions, testable on synthetic grids. The evidence categories
come from canopy.categories unchanged; this module refines them so that every
case the data cannot settle has its own class, and builds two *bracketing*
obstacle geometries instead of resolving the ambiguity silently:

  HA  assured hard obstacles (the most open plausible hard-obstacle world):
      footprints (dilated for alignment) + large solid-like areas outside
      footprints + gaps under the S0 gap rules + not-raised clutter as in S0.
      Every ambiguous class is set to the DEM.
  HB  broad hard obstacles (the most closed): HA plus every ambiguous class
      (small solid-like, mixed, vegetation-like without clearance support,
      low 3-6 ft, inventory trunk cells) at its S0 height. Only vegetation-like
      cells with supported clearance are set to the DEM.

Both only remove S0 obstacles, so S0-visible lines stay visible (nesting
HA >= HB >= S0 in visibility; tested). HA_cap is HA with footprint cells that
are mostly multiple-return (trees over roofs, complex roof edges) capped at
their own building's median roof height from its other footprint cells, where
there are enough of them; otherwise they keep their S0 height.
HA_g / HB_g refill the "gaps filled" scenario from the scenario's own hard
cells (refill_gaps), so gap cells stop carrying the heights of removed trees;
the "gaps empty" scenario is unchanged. Both gap rules stay explicit variants.
In HB an inventory trunk cell is a column from the ground to the crown-base
estimate (the hard part of a tree), not to the crown top.

Classes (codes avoid bit 8, which canopy.TERRAIN_BIT uses in blocker masks):
  0-7  as canopy (none, low, footprint, vegetation supported/unsupported,
       solid-like, mixed, gap); C_SOLID (5) here means a *large* solid-like area
  9    solid-like, small connected area (< SOLID_MIN_FT2): vehicles, signs,
       poles, wall stubs; transient or hard, not decidable here
  10   inventory trunk cell: an active street-tree record over a vegetation-like
       cell (supported or not)
  11   footprint cell whose raised returns are mostly multiple-return

Inventory dates are not used to switch trunks on or off: an inventory date is
not a planting date, so it cannot say whether a tree stood in April 2024.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import canopy as C  # noqa: E402
import surface as sf  # noqa: E402

CELL_FT2 = 1.5 * 1.5
SOLID_MIN_FT2 = 200.0            # as the canopy audit's "unmapped solid-like area" threshold
ROOF_MIN_CELLS = 5               # solid-like cells needed in a building to estimate its roof height
C_SOLID_SMALL, C_TRUNK, C_FP_MULTI = 9, 10, 11

NAMES = {**C.CATEGORY_NAMES, C.C_SOLID: "solid-like outside footprints, large area",
         C_SOLID_SMALL: "solid-like outside footprints, small area", C_TRUNK: "inventory trunk cell",
         C_FP_MULTI: "inside footprint, mostly multiple-return"}
ASSURED = (C.C_HARD, C_FP_MULTI, C.C_SOLID, C.C_GAP, C.C_NONE)
AMBIGUOUS = (C_SOLID_SMALL, C.C_MIXED, C.C_VEG_UNSUP, C.C_LOW, C_TRUNK)
SOFT = (C.C_VEG_SUP,)


def label8(mask):
    """Connected components (8-connectivity) of a boolean array: (labels, sizes).
    labels is 0 outside the mask, 1..n inside; sizes[k] is the cell count of
    component k (sizes[0] = 0). Union-find over the true cells only."""
    mask = np.asarray(mask, bool)
    h, w = mask.shape
    idx = np.full(mask.shape, -1, np.int64)
    rr, cc = np.nonzero(mask)
    idx[rr, cc] = np.arange(rr.size)
    parent = np.arange(rr.size)

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for dr, dc in ((0, 1), (1, -1), (1, 0), (1, 1)):
        r2, c2 = rr + dr, cc + dc
        ok = (r2 >= 0) & (r2 < h) & (c2 >= 0) & (c2 < w)
        a = np.flatnonzero(ok)
        b = idx[r2[ok], c2[ok]]
        keep = b >= 0
        for i, j in zip(a[keep], b[keep]):
            ri, rj = find(i), find(j)
            if ri != rj:
                parent[max(ri, rj)] = min(ri, rj)
    roots = np.array([find(i) for i in range(rr.size)], np.int64)
    uniq, inv = np.unique(roots, return_inverse=True)
    labels = np.zeros(mask.shape, np.int64)
    labels[rr, cc] = inv + 1
    sizes = np.concatenate([[0], np.bincount(inv, minlength=uniq.size)])
    return labels, sizes


def refine(cat, trunks, min_solid_ft2=SOLID_MIN_FT2, fp_multi=None):
    """Refined class per cell from canopy categories.
    cat: canopy.categories output; trunks: bool, an active inventory tree in the
    cell; fp_multi: bool, footprint cell with >= 50% multiple-return raised
    returns (None: no such cells)."""
    out = cat.astype(np.uint8).copy()
    lab, sizes = label8(cat == C.C_SOLID)
    small = (cat == C.C_SOLID) & (sizes[lab] * CELL_FT2 < min_solid_ft2)
    out[small] = C_SOLID_SMALL
    if fp_multi is not None:
        out[(cat == C.C_HARD) & fp_multi] = C_FP_MULTI
    # Only a tree the survey saw: a record over a vegetation-like cell. Elsewhere
    # the cell keeps its own class (a trunk cannot be added above the S0 column
    # without breaking the nesting with S0 and S1).
    t = trunks & np.isin(out, (C.C_VEG_SUP, C.C_VEG_UNSUP))
    out[t] = C_TRUNK
    return out


def roof_cap(fp_id, top_hag, refined, min_cells=ROOF_MIN_CELLS):
    """Per-cell roof height (ft above DEM): the median top of the building's own
    footprint cells that are not mostly multiple-return (class C_HARD). NaN where
    the building has fewer than min_cells such cells or the cell has no
    building id (fp_id 0)."""
    out = np.full(top_hag.shape, np.nan, np.float64)
    ev = (fp_id > 0) & (refined == C.C_HARD) & np.isfinite(top_hag)
    ids = fp_id[ev]
    if ids.size == 0:
        return out
    vals = top_hag[ev]
    order = np.argsort(ids, kind="stable")
    ids, vals = ids[order], vals[order]
    uniq, start, count = np.unique(ids, return_index=True, return_counts=True)
    med = {}
    for u, s, n in zip(uniq, start, count):
        if n >= min_cells:
            med[int(u)] = float(np.median(vals[s:s + n]))
    if not med:
        return out
    keys = np.array(list(med), np.int64)
    lut = np.full(int(fp_id.max()) + 1, np.nan)
    lut[keys] = list(med.values())
    m = fp_id > 0
    out[m] = lut[fp_id[m]]
    return out


def dilate_ids(fp_id, k):
    """Grow building ids into the k-cell ring around them (largest id wins where
    rings meet), so dilated footprint cells keep a building id."""
    out = fp_id.copy()
    for _ in range(k):
        p = np.pad(out, 1)
        h, w = out.shape
        acc = out.copy()
        for i in range(3):
            for j in range(3):
                acc = np.maximum(acc, p[i:i + h, j:j + w])
        out = np.where(out > 0, out, acc)
    return out


def geometry(hi, lo, dem, refined, removed, caps=None):
    """(top_gaps_filled, top_gaps_empty, bottom) with the `removed` classes set
    to the DEM and every other cell at its S0 height. caps: {class: cap_ft}
    lowers the cells of that class to min(S0 top, DEM + cap) where the cap
    (ft above DEM) is finite; NaN leaves the S0 height."""
    rm = np.isin(refined, removed)
    th = np.where(rm, dem, hi).astype(np.float32)
    tl = np.where(rm, dem, lo).astype(np.float32)
    for cls, cap_ft in (caps or {}).items():
        c = (refined == cls) & np.isfinite(cap_ft)
        capped = (dem + np.nan_to_num(cap_ft)).astype(np.float32)
        th = np.where(c, np.minimum(th, capped), th)
        tl = np.where(c, np.minimum(tl, capped), tl)
    return th, tl, np.full(dem.shape, -np.inf, np.float32)


def scenarios(hi, lo, dem, refined, trunk_top_ft=None, roof_ft=None):
    """HA, HB and (if roof_ft is given) HA_cap. trunk_top_ft: the hard part of
    an inventory tree reaches its crown-base estimate (ft above DEM), not the
    crown top; NaN (no estimate) keeps the S0 column."""
    tcap = {} if trunk_top_ft is None else {C_TRUNK: trunk_top_ft}
    out = {"HA": geometry(hi, lo, dem, refined, AMBIGUOUS + SOFT),
           "HB": geometry(hi, lo, dem, refined, SOFT, tcap)}
    if roof_ft is not None:
        out["HA_cap"] = geometry(hi, lo, dem, refined, AMBIGUOUS + SOFT, {C_FP_MULTI: roof_ft})
    return out


def refill_gaps(top_filled, gap, dem, water, grow):
    """Gaps-filled surface for a hard-obstacle world: each gap is re-bounded by
    surface.gap_bounds (the Slice 2 rule, unchanged) from the scenario's own
    non-gap cells, so a gap beside a removed crown no longer borrows the crown's
    height. Never above the original fill (min), so the result nests inside the
    scenario it came from. Non-gap cells are returned unchanged."""
    dsm = np.where(gap, np.nan, top_filled).astype(np.float64)
    hi, _, _ = sf.gap_bounds(dsm, dem, water, grow=grow)
    return np.where(gap, np.minimum(hi, top_filled), top_filled).astype(np.float32)


def ambiguity_attribution(mask_hb, blocked_hb, blocked_ha):
    """For lines blocked under HB but not under HA (the bracket), which ambiguous
    classes block them. mask_hb: canopy-style blocker bitmask under HB.
    Returns {"lines": n, "involves": {class: n}, "sole_ambiguous": {class: n}}."""
    sel = blocked_hb & ~blocked_ha
    m = mask_hb[sel].astype(np.int64)
    amb_bits = 0
    for c in AMBIGUOUS:
        amb_bits |= 1 << c
    out = {"lines": int(sel.sum()), "involves": {}, "sole_ambiguous": {}}
    for c in AMBIGUOUS:
        b = 1 << c
        out["involves"][NAMES[c]] = int(((m & b) > 0).sum())
        out["sole_ambiguous"][NAMES[c]] = int(((m & amb_bits) == b).sum())
    return out
