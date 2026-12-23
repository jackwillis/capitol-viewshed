"""Exact speed-up of the landmark-extent view (#13): one ray/grid walk per azimuth for both scenes.

`landmark_extent.view` renders the reference (terrain plus the Capitol alone) and the full
surveyed surface separately, and each `render` call walks every azimuth's ray through the
grid with `ray_chords`. The walk depends only on the grid, the observer, the azimuth and
the ray length, which are the same for both scenes, so the second walk repeats the first
(about half of `ray_chords`, a quarter of the run time in the profile).

`render_pair` walks each ray once and then tests each surface separately, with the same
floating-point operations in the same order as `render`, so its hits are bit-identical:
nothing about either obstruction test is shared except the chord geometry (and the
geometry-only terms c*s^2). `view_shared` is `view` with `render_pair`; the metrics are
computed by the unchanged functions. tests/test_landmark_batch.py checks the equality.
"""

from __future__ import annotations

import math
import time

import numpy as np

import landmark_extent as L


def render_pair(tops, tr, ox, oy, eye_z, phis, els, smax, cc):
    """[render(top, ...) for top in tops], walking each ray through the grid once."""
    c = L.curvature_c(cc)
    t = np.tan(np.asarray(els, float))
    if np.any(np.diff(t) <= 0):
        raise ValueError("elevations must increase")
    shape = tops[0].shape
    if any(top.shape != shape for top in tops):
        raise ValueError("surfaces must share a grid")
    out = []
    for _ in tops:
        R = np.full((len(phis), len(t)), -1, np.int64)
        out.append((R, np.full_like(R, -1), np.full(R.shape, np.nan)))
    for i, phi in enumerate(phis):
        sa, sb, rr, cl = L.ray_chords(shape, tr, ox, oy, phi, smax)
        if sa.size == 0:
            continue
        sa_ = np.maximum(sa, 1e-6)
        qa, qb = c * sa_ * sa_, c * sb * sb             # as render evaluates c * s * s, left to right
        for top, (R, C, Z) in zip(tops, out):
            z = top[rr, cl].astype(float)
            if not np.all(np.isfinite(z)):
                raise ValueError("render needs a surface without holes")
            ga = (z - qa - eye_z) / sa_
            gb = (z - qb - eye_z) / sb
            M = np.maximum.accumulate(np.maximum(ga, gb))
            j = np.searchsorted(M, t, side="right")
            hit = j < sa.size
            jj, tj = j[hit], t[hit]
            wall = ga[jj] > tj
            zr = eye_z + sa[jj] * tj + c * sa[jj] ** 2
            R[i, hit], C[i, hit] = rr[jj], cl[jj]
            Z[i, hit] = np.where(wall, zr, z[jj])
    return out


def view_shared(full, ref, ground, mask, tr, ox, oy, eye, cc, axis_xy, bands, res_ft):
    """landmark_extent.view with one grid walk per ray for both scenes."""
    eye_z = float(ground[int((tr.f - oy) // tr.a), int((ox - tr.c) // tr.a)]) + eye
    phis, els, sa, se, smax = L.view_grid(mask, ref, ground, tr, ox, oy, eye_z, res_ft, axis_xy)
    t0 = time.perf_counter()
    (Rr, Cr, Zr), (Rf, Cf, Zf) = render_pair((ref, full), tr, ox, oy, eye_z, phis, els, smax, cc)
    lr = L.label_hits(Rr, Cr, Zr, tr, mask, axis_xy, bands)
    lf = L.label_hits(Rf, Cf, Zf, tr, mask, axis_xy, bands)
    m = L.extent_metrics(lr, lf, els, sa, se)
    m.update(rays=int(lr.size), step_deg=[math.degrees(sa), math.degrees(se)],
             seconds=time.perf_counter() - t0, eye_z=eye_z)
    return m, (phis, els, lr, lf)

