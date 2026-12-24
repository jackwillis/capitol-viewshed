"""Phase profile, timings and memory of the landmark batch engines (#13). Research only.

Measures; it changes no result. Every run goes through the batch runner's own `run` (same batches,
same atomic writes) into a fresh directory under data/derived/landmark_extent/bench/ (gitignored),
which is removed afterwards unless --keep is given. Run one benchmark at a time.

  profile   one worker, phases timed by wrapping the functions: angular-grid setup, ray/grid chords,
            obstruction evaluation, labels and metrics, batch writes. The compiled engine reports
            its own phases (it does the walk and the obstruction test in one pass).
  timing    uninstrumented, repeated, engines interleaved; worker idle = workers x wall - batch time.
  memory    a sampling thread sums PSS and swap over the runner's processes.

Windows are the batch windows' fixed samples, or `yahara_trail` (WIDE below), read through
wide_dome's tile mosaic.

Run: scripts/in-container.sh python -I src/landmark_bench.py timing --window square --workers 6 --repeat 3
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import landmark_batch as B      # noqa: E402
import landmark_extent as L     # noqa: E402
import landmark_fast as F       # noqa: E402

BENCH = B.ROOT / "data/derived/landmark_extent/bench"
# The window whose full run preview 15 stopped, on the wide-area mosaic, with its original bounds.
# sample_every makes the bounded sample: 5 gives wide_dome's own 400-cell sample, 10 gives 100 cells.
WIDE = {"yahara_trail": {"patch": "r2_10", "sample_every": 10,
                         "bounds": [840498.0, 467580.0, 841098.0, 468180.0]}}


def runner(engine):
    """The module whose run/run_key/merge serve this engine."""
    if engine in ("reference", "shared-chords"):
        return B
    import landmark_scan
    return landmark_scan


# --- memory -----------------------------------------------------------------------------------

def _children(pid):
    out = []
    try:
        for t in os.listdir(f"/proc/{pid}/task"):
            for c in Path(f"/proc/{pid}/task/{t}/children").read_text().split():
                out += [int(c)] + _children(int(c))
    except OSError:
        pass
    return out


def _rollup(pid):
    d = {}
    try:
        for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines()[1:]:
            k, v = line.split(":")
            d[k] = int(v.split()[0]) * 1024
    except (OSError, ValueError):
        pass
    return d


def _vm():
    v = dict(line.split() for line in Path("/proc/vmstat").read_text().splitlines())
    m = {line.split(":")[0]: int(line.split()[1]) * 1024 for line in Path("/proc/meminfo").read_text().splitlines()}
    return {"pswpin": int(v["pswpin"]), "pswpout": int(v["pswpout"]), "swap_used": m["SwapTotal"] - m["SwapFree"],
            "mem_available": m["MemAvailable"]}


class MemoryWatch:
    """Peak PSS / private / swap over this process and its descendants, per named phase."""

    def __init__(self, every=0.1, max_pss=None):
        self.every, self.max_pss, self.phase, self.peaks = every, max_pss, "start", {}
        self._stop = threading.Event()
        self.v0 = _vm()

    def sample(self):
        pids = [os.getpid()] + _children(os.getpid())
        rows = [_rollup(p) for p in pids]
        s = {"pss": sum(r.get("Pss", 0) for r in rows), "swap_pss": sum(r.get("SwapPss", 0) for r in rows),
             "private_max_child": max([r.get("Private_Dirty", 0) + r.get("Private_Clean", 0) for r in rows[1:]] or [0]),
             "private_children": sum(r.get("Private_Dirty", 0) + r.get("Private_Clean", 0) for r in rows[1:]),
             "rss_sum": sum(r.get("Rss", 0) for r in rows), "processes": len(rows)}
        p = self.peaks.setdefault(self.phase, defaultdict(int))
        for k, v in s.items():
            p[k] = max(p[k], v)
        m = _vm()
        p["host_swap_used"] = max(p["host_swap_used"], m["swap_used"])
        p["host_available_min"] = min(p["host_available_min"] or m["mem_available"], m["mem_available"])
        if self.max_pss and s["pss"] > self.max_pss:
            print(f"stopping: PSS {s['pss'] / 1e9:.2f} GB over the limit", flush=True)
            for c in pids[1:]:
                os.kill(c, 9)
            os._exit(3)

    def _loop(self):
        while not self._stop.wait(self.every):
            self.sample()

    def __enter__(self):
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()
        return self

    def __exit__(self, *a):
        self._stop.set()
        self._t.join()

    def report(self):
        v = _vm()
        return {"phases": {k: dict(p) for k, p in self.peaks.items()},
                "host_pages_swapped_out": v["pswpout"] - self.v0["pswpout"],
                "host_pages_swapped_in": v["pswpin"] - self.v0["pswpin"], "host_before": self.v0}


# --- windows ----------------------------------------------------------------------------------

def prepare(window, engine, scenario=None, sample_every=None):
    """The window's fixed sample, prepared as the engine's own runner prepares it."""
    if window in WIDE:
        import wide_dome as WD
        w = WIDE[window]
        d = B.load_windows()["east_washington"]
        win = {k: d[k] for k in ("stride_cells", "res_ft", "sample_every", "scenario")}
        win.update(key=window, name=window, bounds=w["bounds"], tag_water=True)
        return WD.WidePrepared(win, sample=True, tip=WD.WS.WIDE / f"patch_{w['patch']}.npz",
                               sample_every=sample_every or w["sample_every"])
    return B.Prepared(B.load_windows()[window], sample=True, scenario=scenario, sample_every=sample_every)


# --- measurements -----------------------------------------------------------------------------

def profile(P, engine, stop_after=None):
    """One worker, phases by wrapped functions (seconds, exclusive of nested phases)."""
    T, stack = defaultdict(float), []
    saved = []

    def wrap(mod, name, phase):
        f = getattr(mod, name)
        saved.append((mod, name, f))

        def g(*a, **k):
            stack.append(0.0)
            t0 = time.perf_counter()
            try:
                return f(*a, **k)
            finally:
                dt = time.perf_counter() - t0
                T[phase] += dt - stack.pop()
                if stack:
                    stack[-1] += dt
        setattr(mod, name, g)

    wrap(L, "view_grid", "angular-grid setup")
    wrap(L, "ray_chords", "ray/grid chords")
    wrap(F, "render_pair", "obstruction evaluation")
    wrap(L, "label_hits", "labels and metrics")
    wrap(L, "extent_metrics", "labels and metrics")
    R = runner(engine)
    wrap(B, "save_atomic", "batch writes")
    if R is not B:
        R.profile_reset()
    try:
        rec, out = one(P, engine, 1, stop_after)
    finally:
        for mod, name, f in reversed(saved):
            setattr(mod, name, f)
        shutil.rmtree(out, ignore_errors=True)
    if R is not B:
        for k, v in R.profile_seconds().items():
            T[k] += v
    T["other (runner, per-observer Python)"] = rec["render_wall_s"] - sum(T.values())
    n = rec["evaluated_this_call"]
    return {"engine": engine, "wall_s": rec["render_wall_s"], "evaluated": n,
            "ms_per_observer": 1e3 * rec["render_wall_s"] / n,
            "phases_s": dict(T), "phases_share": {k: v / rec["render_wall_s"] for k, v in T.items()}}


_seq = 0


def one(P, engine, workers, stop_after=None, batch_size=16):
    global _seq
    _seq += 1
    out = BENCH / f"tmp_{P.window['key']}_{engine}_w{workers}_{os.getpid()}_{_seq}"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    rec = runner(engine).run(P, out, engine=engine, workers=workers, batch_size=batch_size, stop_after=stop_after,
                             log=lambda *a, **k: None)
    return rec, out


def timing(P, engines, workers, repeat, stop_after=None, batch_size=16):
    rows = []
    for i in range(repeat):
        for e in (engines if i % 2 == 0 else engines[::-1]):
            rec, out = one(P, e, workers, stop_after, batch_size)
            shutil.rmtree(out, ignore_errors=True)
            busy = sum(rec["batch_seconds"])
            rows.append({"engine": e, "workers": workers, "batch_size": batch_size, "wall_s": rec["render_wall_s"],
                         "evaluated": rec["evaluated_this_call"],
                         "observers_per_s": rec["evaluated_this_call"] / rec["render_wall_s"],
                         "worker_idle_share": 1 - busy / (workers * rec["render_wall_s"]),
                         "batch_s_median": float(np.median(rec["batch_seconds"])),
                         "batch_s_max": rec["batch_seconds"][-1]})
            print(json.dumps(rows[-1]), flush=True)
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("stage", choices=["profile", "timing", "memory"])
    ap.add_argument("--window", required=True)
    ap.add_argument("--engines", nargs="+", default=["shared-chords"])
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--scenario", default=None)
    ap.add_argument("--sample-every", type=int, default=None)
    ap.add_argument("--stop-after", type=int, default=None, help="only the first N batches")
    ap.add_argument("--max-pss-gb", type=float, default=7.0, help="memory: kill the run above this")
    ap.add_argument("--label", default="")
    a = ap.parse_args()
    out = {"stage": a.stage, "window": a.window, "label": a.label, "load_before": os.getloadavg()[0],
           "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "git_commit": os.environ.get("GIT_COMMIT")}
    if a.stage == "memory":
        with MemoryWatch(max_pss=a.max_pss_gb * 1e9) as W:
            for e in a.engines[:1]:
                W.phase = "preparation"
                P = prepare(a.window, e, a.scenario, a.sample_every)
                W.phase = "prepared, idle"
                W.sample()
                out.update(prep_s=P.prep_seconds, read_window_cells=int(P.dem.size), cells=int(P.cells.size))
                W.phase = f"render {e} w{a.workers}"
                out["rows"] = timing(P, [e], a.workers, 1, a.stop_after, a.batch_size)
        out["memory"] = W.report()
    else:
        P = prepare(a.window, a.engines[0], a.scenario, a.sample_every)
        out.update(prep_s=P.prep_seconds, read_window_cells=int(P.dem.size), cells=int(P.cells.size))
        if a.stage == "profile":
            out["profiles"] = [profile(P, e, a.stop_after) for e in a.engines]
        else:
            out["rows"] = timing(P, a.engines, a.workers, a.repeat, a.stop_after, a.batch_size)
    BENCH.mkdir(parents=True, exist_ok=True)
    with open(BENCH / "bench.jsonl", "a") as f:
        f.write(json.dumps(out, default=float) + "\n")
    print(json.dumps(out, indent=1, default=float))


if __name__ == "__main__":
    main()
