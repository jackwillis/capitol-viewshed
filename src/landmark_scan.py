"""The "compiled-scan" engine of the landmark batch runner (#13): the same answers from compiled code.

`landmark_fast.render_pair` spends about 80% of its time building per-ray numpy arrays: every chord of
every ray, both slopes at each, their running maximum, then a search. This engine walks each
ray once per surface in C (src/landmark_scan.c), remembers only the lowest elevation that has not hit
yet, stops when all have, and skips stretches whose highest cell stays below that line. It evaluates
the exact test, unchanged, wherever a hit is possible, so labels, ray counts and solid angles are
bit-identical to the reference engine (tests/test_landmark_scan.py, docs/landmark-scan.md).

Three more exact savings, all measured in the profile: the mask's cells are listed once, not per
observer (`view_grid` scanned the whole read window); only cells that can hold an extreme of the
angular grid are evaluated; and memory freed by the preparation goes back to the system before the
workers fork (the GDAL image preloads tcmalloc, which otherwise keeps it).

Saved runs stay valid: a run key hashes landmark_batch.py and landmark_fast.py, so neither is
edited. This module adds the engine to the runner in memory. Keys of the other engines are untouched;
a compiled-scan key also covers this file, the C source, the flags and the compiler.

Needs a C compiler (Containerfile.scan); the library is built once into
data/derived/landmark_extent/engine/ (gitignored) under a name that covers source, flags and compiler.

Run: CAPITOL_IMAGE=capitol-atlas:scan scripts/in-container.sh python -I src/landmark_scan.py \
         --window square --sample --engine compiled-scan --workers 6
All of landmark_batch.py's options apply.
"""

from __future__ import annotations

import ctypes as ct
import hashlib
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import landmark_batch as B      # noqa: E402
import landmark_extent as L     # noqa: E402

ENGINE = "compiled-scan"
SOURCE = B.ROOT / "src/landmark_scan.c"
CODE = ("src/landmark_scan.py", "src/landmark_scan.c")
FLAGS = ("-std=c11", "-O3", "-march=x86-64-v3", "-ffp-contract=off", "-fno-fast-math", "-shared", "-fPIC")
LIB_DIR = B.ROOT / "data/derived/landmark_extent/engine"
CANDIDATES = 4096

D, I64, F32, U8 = (np.ctypeslib.ndpointer(t, flags="C_CONTIGUOUS") for t in (np.float64, np.int64, np.float32, np.uint8))


# --- the library ------------------------------------------------------------------------------

def compiler():
    cc = shutil.which(os.environ.get("CC", "gcc")) or shutil.which("cc")
    if cc is None:
        return None, None
    return cc, subprocess.run([cc, "--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]


_LIB = None
_BUILD: dict = {}


def library():
    """Build (once) and load the C core; refuse it if its sums differ from this numpy's."""
    global _LIB
    if _LIB is not None:
        return _LIB
    cc, version = compiler()
    if cc is None:
        raise SystemExit("compiled-scan needs a C compiler: use the image of Containerfile.scan")
    key = hashlib.sha256("\n".join([SOURCE.read_text(), *FLAGS, version]).encode()).hexdigest()
    path = LIB_DIR / f"landmark_scan-{key[:16]}.so"
    if not path.exists():
        LIB_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".tmp{os.getpid()}")
        subprocess.run([cc, *FLAGS, "-Wall", "-o", str(tmp), str(SOURCE), "-lm"], check=True)
        os.replace(tmp, path)
    lib = ct.CDLL(str(path))
    i, d, p = ct.c_int64, ct.c_double, ct.c_void_p
    lib.scene_new.restype = p
    lib.scene_new.argtypes = [p, p, p, i, i, d, d, d, i, i, i, i, D, i, D]
    lib.scene_free.restype, lib.scene_free.argtypes = None, [p]
    lib.pairwise_sum.restype, lib.pairwise_sum.argtypes = d, [D, i]
    lib.view.restype = ct.c_int
    lib.view.argtypes = [p, i, i, d, d, d, i, D, D, i, D, D, d, d, D, D, I64, I64, I64, D, p]
    lib.grid_candidates.restype = i
    lib.grid_candidates.argtypes = [i, D, D, F32, F32, d, d, d, d, d, d, D, I64, i]
    rng = np.random.default_rng(13)
    for n in [*range(0, 40), 127, 128, 129, 136, 255, 1000, 4097, 100003]:
        a = rng.uniform(1e-7, 1e-3, n)
        if lib.pairwise_sum(a, n) != float(a.sum()):
            raise SystemExit("the compiled sums differ from this numpy's: compiled-scan would not be exact")
    _BUILD.update(compiler=version, flags=list(FLAGS))
    _LIB = lib
    return lib


# --- one window's scene -----------------------------------------------------------------------

class Scene:
    """What every observer of a window shares: the mask's cells and the height pyramids."""

    ptr = None

    def __init__(self, full, ref, ground, mask, tr, axis_xy, bands):
        for a, t in ((full, np.float32), (ref, np.float32), (ground, np.float32), (mask, np.bool_)):
            if a.dtype != t or not a.flags.c_contiguous or a.shape != full.shape:
                raise ValueError("compiled-scan needs contiguous float32 surfaces and a boolean mask on one grid")
        if tr.e != -tr.a:
            raise ValueError("compiled-scan needs square, north-up cells")
        self.key = self.key_of(full, ref, ground, mask, tr, axis_xy, bands)
        self.keep = (full, ref, ground, mask)                       # borrowed by the C side
        self.lib = library()
        rr, cc = np.nonzero(mask)                                   # view_grid's cells, in its order
        self.x = tr.c + tr.a * (cc + 0.5)
        self.y = tr.f + tr.e * (rr + 0.5)
        self.ground, self.top = ground[rr, cc], ref[rr, cc]
        r0, c0 = int(rr.min()), int(cc.min())
        box = (int(rr.max()) - r0 + 1, int(cc.max()) - c0 + 1)
        # label_hits' distance of a cell's centre from the axis
        bx = tr.c + tr.a * (np.arange(c0, c0 + box[1]) + 0.5)
        by = tr.f + tr.e * (np.arange(r0, r0 + box[0]) + 0.5)
        X, Y = np.meshgrid(bx, by)
        self.axis_d = np.ascontiguousarray(np.hypot(X - axis_xy[0], Y - axis_xy[1]))
        self.bands = np.array([[float(v) for v in b] for b in bands], np.float64).reshape(-1, 4)
        self.tmp, self.idx = np.empty(5 * self.x.size), np.empty(CANDIDATES, np.int64)
        self.ptr = self.lib.scene_new(ref.ctypes.data, full.ctypes.data, mask.ctypes.data, *full.shape,
                                      tr.a, tr.c, tr.f, r0, c0, *box, self.axis_d, len(self.bands), self.bands)
        if not self.ptr:
            raise MemoryError("scene_new")

    @staticmethod
    def key_of(full, ref, ground, mask, tr, axis_xy, bands):
        return (*(a.ctypes.data for a in (full, ref, ground, mask)), full.shape, tuple(tr)[:6], tuple(axis_xy),
                tuple(tuple(b) for b in bands))

    def close(self):
        if self.ptr:
            self.lib.scene_free(self.ptr)
            self.ptr = None

    def __del__(self):
        self.close()

    def view_grid(self, tr, ox, oy, eye_z, res_ft, axis_xy, max_rays=1600, margin_cells=2):
        """landmark_extent.view_grid: the same expressions on the cells that can hold an extreme."""
        a0 = math.atan2(axis_xy[1] - oy, axis_xy[0] - ox)
        half = 0.75 * math.sqrt(2) * tr.a
        n = self.lib.grid_candidates(self.x.size, self.x, self.y, self.ground, self.top, ox, oy, eye_z,
                                     math.cos(a0), math.sin(a0), half, self.tmp, self.idx, CANDIDATES)
        k = slice(None) if n < 0 else self.idx[:n]
        x, y, ground, top = self.x[k], self.y[k], self.ground[k], self.top[k]
        s = np.hypot(x - ox, y - oy)
        DD = math.hypot(axis_xy[0] - ox, axis_xy[1] - oy)
        a = (np.arctan2(y - oy, x - ox) - a0 + math.pi) % (2 * math.pi) - math.pi
        pad_a = np.arcsin(np.clip(half / np.maximum(s, half), 0, 1))
        step = res_ft / max(DD, 1.0)
        lo_a, hi_a = float((a - pad_a).min()) - margin_cells * step, float((a + pad_a).max()) + margin_cells * step
        sn = np.maximum(s - half, 0.5)
        el_lo = float(np.arctan((ground - eye_z) / np.maximum(s + half, 0.5)).min())
        el_hi = float(np.arctan((top - eye_z) / sn).max())
        el_lo -= margin_cells * step
        el_hi = min(el_hi + margin_cells * step, math.radians(89.0))
        step_a = max(step, (hi_a - lo_a) / max_rays)
        step_e = max(step, (el_hi - el_lo) / max_rays)
        phis = a0 + np.arange(lo_a + step_a / 2, hi_a, step_a)
        els = np.arange(el_lo + step_e / 2, el_hi, step_e)
        return phis, els, step_a, step_e, float(s.max() + 2 * tr.a)

    def scan(self, row, col, ox, oy, eye_z, phis, els, step_a, step_e, smax, cc, labels=False):
        """render, label_hits and extent_metrics' sums for both surfaces, for any set of rays.
        (row, col) is the observer's own cell, which is never an obstacle."""
        t = np.tan(np.asarray(els, float))
        if np.any(np.diff(t) <= 0):
            raise ValueError("elevations must increase")
        w = np.cos(np.asarray(els)) * step_a * step_e * (180 / math.pi) ** 2      # as extent_metrics
        ph = np.asarray(phis, float).tolist()
        dx, dy = np.array([math.cos(p) for p in ph]), np.array([math.sin(p) for p in ph])
        G = len(B.GROUPS)
        rd, vd, rn, vn = np.empty(G), np.empty(G), np.empty(G, np.int64), np.empty(G, np.int64)
        viol, sec = np.zeros(1, np.int64), np.empty(2)
        lab = np.empty((2, len(ph), t.size), np.uint8) if labels else None
        rc = self.lib.view(self.ptr, row, col, ox, oy, eye_z, len(ph), dx, dy, t.size, t, w, smax,
                           L.curvature_c(cc), rd, vd, rn, vn, viol, sec, None if lab is None else lab.ctypes.data)
        if rc == 1:
            raise ValueError("render needs a surface without holes")
        if rc:
            raise MemoryError("compiled-scan")
        return (rd, vd, rn, vn, int(viol[0]), sec), lab


_SCENE: Scene | None = None
_T = {"angular-grid setup": 0.0, "compiled walk + obstruction + labels": 0.0, "metrics (sums)": 0.0}


def profile_reset():
    for k in _T:
        _T[k] = 0.0


def profile_seconds():
    return dict(_T)


def scene_for(full, ref, ground, mask, tr, axis_xy, bands) -> Scene:
    """The cached scene of these arrays (workers inherit the one built before the fork)."""
    global _SCENE
    if _SCENE is None or _SCENE.key != Scene.key_of(full, ref, ground, mask, tr, axis_xy, bands):
        _SCENE = None
        _SCENE = Scene(full, ref, ground, mask, tr, axis_xy, bands)
    return _SCENE


def view_scan(full, ref, ground, mask, tr, ox, oy, eye, cc, axis_xy, bands, res_ft, labels=False):
    """landmark_extent.view for the batch runner: the saved metrics, without the extents (`span`)."""
    S = scene_for(full, ref, ground, mask, tr, axis_xy, bands)
    t0 = time.perf_counter()
    row, col = int((tr.f - oy) // tr.a), int((ox - tr.c) // tr.a)
    eye_z = float(ground[row, col]) + eye
    phis, els, sa, se, smax = S.view_grid(tr, ox, oy, eye_z, res_ft, axis_xy)
    t1 = time.perf_counter()
    (rd, vd, rn, vn, viol, sec), lab = S.scan(row, col, ox, oy, eye_z, phis, els, sa, se, smax, cc, labels)
    parts = {name: {"ref_deg2": float(rd[g]), "visible_deg2": float(vd[g]),
                    "fraction": float(vd[g]) / float(rd[g]) if rd[g] > 0 else None,
                    "ref_rays": int(rn[g]), "visible_rays": int(vn[g])} for g, name in enumerate(B.GROUPS)}
    _T["angular-grid setup"] += t1 - t0
    _T["compiled walk + obstruction + labels"] += float(sec[0])
    _T["metrics (sums)"] += float(sec[1])
    m = {"subset_violations": viol, "parts": parts, "rays": len(phis) * len(els),
         "step_deg": [math.degrees(sa), math.degrees(se)], "seconds": time.perf_counter() - t1, "eye_z": eye_z}
    return m, (phis, els, *(lab if labels else (None, None)))


# --- the runner, with this engine added -------------------------------------------------------

def release_free_memory():
    """Give pages the allocator holds but no longer uses back to the system (tcmalloc, else glibc)."""
    lib = ct.CDLL(None)
    if hasattr(lib, "MallocExtension_ReleaseFreeMemory"):
        lib.MallocExtension_ReleaseFreeMemory()
    elif hasattr(lib, "malloc_trim"):
        lib.malloc_trim(0)


_engine_view, _run_key, _run = B.engine_view, B.run_key, B.run


def engine_view(name):
    return view_scan if name == ENGINE else _engine_view(name)


def run_key(P, engine, batch_size):
    key, spec = _run_key(P, engine, batch_size)
    if engine != ENGINE:
        return key, spec
    library()
    spec["code_sha256"].update({p: B.sha256_file(B.ROOT / p) for p in CODE})
    spec["build"] = dict(_BUILD)
    return hashlib.sha256(B.canonical(spec).encode()).hexdigest(), spec


def run(P, run_dir, *, engine="reference", **kw):            # landmark_batch.run's default
    if engine == ENGINE:
        scene_for(P.full, P.ref, P.dem, P.mask, P.tr, P.axis_xy, P.bands)     # once, before the fork
    release_free_memory()
    return _run(P, run_dir, engine=engine, **kw)


def register():
    """Add the engine to landmark_batch, in this process and the workers it forks."""
    B.engine_view, B.run_key, B.run = engine_view, run_key, run


register()

if __name__ == "__main__":
    B.main()
