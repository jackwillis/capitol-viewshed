# The compiled-scan landmark engine and the Yahara Trail memory test (#13) — 24 December 2026

**Status.** Desk research on speed only. No measurement, map, release pin or published coverage changed.
Baseline: `main` at 7699f07, engine `shared-chords`. The new engine, `compiled-scan`, gives the same saved
fields bit for bit, at **11–19 times** the render-and-save throughput with 6 workers.

## Run

```sh
podman build -t capitol-atlas:scan -f Containerfile.scan .      # the analysis image plus gcc
export CAPITOL_IMAGE=capitol-atlas:scan
scripts/in-container.sh python -I src/landmark_scan.py --window square --engine compiled-scan --workers 6
scripts/in-container.sh python -I src/landmark_bench.py timing --window square \
    --engines shared-chords compiled-scan --workers 6 --repeat 5
scripts/in-container.sh python -I -m pytest -q tests/test_landmark_scan.py
```

`landmark_scan.py` takes all of `landmark_batch.py`'s options. The default engine is still `reference`.
Without a compiler (the base image) the engine refuses to run and its tests are skipped. CI has one job of each kind;
the one with gcc fails if these tests would be skipped.

## Where the time went (one worker, fixed samples)

| Phase | Square | East Washington | Shoreline | Yahara Trail (98 observers) |
|---|---:|---:|---:|---:|
| **shared-chords**, ms per observer | 33.6 | 48.4 | 66.4 | 458 |
| Angular-grid setup | 10% | 15% | 12% | 49% |
| Ray/grid chords | 35% | 36% | 36% | 23% |
| Obstruction evaluation | 44% | 42% | 47% | 28% |
| Labels and metrics | 6% | 4% | 3% | 0% |
| Batch writes (about 14 ms each, mostly fsync) | 5% | 3% | 2% | 0% |
| **compiled-scan**, ms per observer | 2.5 | 3.8 | 3.3 | 3.0 |
| Angular-grid setup | 25% | 16% | 19% | 21% |
| Walk, obstruction and labels (one pass) | 39% | 62% | 60% | 53% |
| Metrics | 3% | 2% | 2% | 2% |
| Batch writes | 28% | 17% | 16% | 19% |
| Python per observer | 5% | 3% | 4% | 4% |

Preparation is separate: 0.3–0.4 s for the three windows, 9 s for Yahara Trail. No single phase
dominated: a compiled obstruction scan alone could have gained at most about 1.9 times.

## What changed

- **One pass in C** (`src/landmark_scan.c`) for the walk, the test, the labels and the sums. Each ray keeps
  only its lowest unresolved elevation and stops when none is left.
- **Skipping.** Block maxima (16 and 128 cells) rule out stretches whose highest cell stays at least
  0.001 ft below that line, far above rounding error. Everywhere else the original test runs.
- **Angular grid.** The mask's cells are listed once, not per observer (`np.nonzero` over the read
  window was half of Yahara Trail's time). Only cells that can hold an extreme are evaluated.
- **Exactness.** Same double operations in the same order, no fused multiply-add, no fast-math. Every
  sine, cosine, tangent and arctangent still comes from Python or numpy. Sums follow numpy's
  pairwise order, and the library is refused at load if they differ from the installed numpy's.
- **Saved runs stay valid.** Run keys hash `landmark_batch.py` and `landmark_fast.py`, so neither was edited:
  the new module adds its engine to the runner in memory. A saved shared-chords run still resumes with 0
  batches to compute. A compiled-scan key also covers the C source, flags and compiler version.

## Timings (AMD Ryzen 5 6600H, 6 workers, batches of 16, uninstrumented)

Samples: five repeats per engine, interleaved in the same image, nothing else running.

| Window | shared-chords wall, median (range) | compiled-scan | Observers/s | Gain | Gain at 1 worker |
|---|---:|---:|---:|---:|---:|
| Square sample (669) | 4.14 s (4.08–4.16) | 0.362 s (0.359–0.370) | 162 → 1,847 | 11.4× | 13.3× |
| East Washington sample (762) | 6.67 s (6.58–6.71) | 0.577 s (0.574–0.578) | 114 → 1,320 | 11.6× | 12.6× |
| Shoreline sample (928) | 11.57 s (11.52–11.61) | 0.614 s (0.614–0.616) | 80 → 1,511 | 18.8× | 19.6× |
| Square full (16,049), one run each | 96.1 s | 8.0 s | 167 → 1,995 | 11.9× | |
| East Washington full (18,064), one run each | 158.4 s | 13.1 s | 114 → 1,383 | 12.1× | |

The full shoreline window (22,646) takes 14.0 s; its baseline was not rerun. Worker idle time was 2–3% on
the samples before and 5–9% after (pool start-up in a sub-second run), and 1% or less on full windows.

## Parity: no differences

| Check | Result |
|---|---|
| Samples, gaps filled, against `run_windows` (3 windows) | identical |
| Samples, gaps empty and vegetation removed, against the reference engine (3 windows each) | identical |
| Full windows, gaps filled and vegetation removed, against the saved shared-chords runs (3 windows each) | identical, 27,889 cells each |
| Yahara Trail, 400 cells, against both older engines | identical |
| Interrupted full East Washington run (SIGINT), resumed | 759 of 1,744 batches reused; identical |
| A three-window snapshot, built and packaged from each engine's runs, in a scratch directory | same measurement hashes; 6,713 of 6,717 files identical, the other 4 record run keys and times |

The wide-area windows exist in the gaps-filled scenario only. The synthetic tests cover slits one cell wide,
exact ties, self-occlusion, eyes inside a surface, holes, observers on grid lines, rays along grid
lines and off the grid, and hit heights to the last bit. Ten of eleven deliberate faults put into the C
code made them fail. The eleventh only changes which of two equal formulas gives a height at an exact tie.

## Yahara Trail: where the memory went

Same bounds and patch as the window preview 15 stopped; run alone. Read area: 140 million cells.

| Proportional set size (PSS) | |
|---|---:|
| Arrays the renderer needs | 2.1 GB |
| After preparing one sample | 3.5 GB |
| After preparing the sample, then the full window (`wide_dome.run`'s order) | 6.2 GB |
| The same, after returning freed memory (what workers now share) | 2.2 GB |
| Private memory per worker: shared-chords / compiled-scan | about 35 MB / under 10 MB |

- **The cause was the parent's preparation, not the workers.** The input footprint is 2.1 GB. The
  GDAL image preloads the tcmalloc allocator, which keeps freed memory resident, and preparation runs twice.
  The 6.2 GB matches the 5.9 GB seen in each process of the stopped run: those pages were shared, not
  5.9 GB per worker.
- **Competing jobs made it swap.** No run here swapped a page, with 12 GB free. The stopped run shared
  the machine with the ring screen (at least 1.4 GB in its parent process) and other programs. This
  is an inference: the two jobs were not rerun together.
- **Runtime.** At 4 workers a batch of 16 took about 10 s with shared-chords and 0.05 s with compiled-scan.
  The full 10,000-cell window, which was not saved, rendered in 7.2 s after 9 s of preparation, against
  an estimated 26 minutes from the 400-cell sample.
- **Still open.** Preparation itself peaks at 6.2 GB when the full window is prepared while the sample is held.
  `wide_dome.run` should drop the sample and call `landmark_scan.release_free_memory()` in between.

Peak PSS over all processes, 6 workers, shared-chords → compiled-scan: Square 0.41 → 0.21 GB, East Washington
0.50 → 0.27 GB, shoreline 0.51 → 0.29 GB.

## Next bottlenecks, as measured

1. **The compiled pass** (39–62%), still one ray and one surface at a time.
2. **Batch writes** (16–28%). Batches of 64 raised sample throughput to about 2,390, 1,430 and 1,720
   observers/s; batches of 128 were slower on samples, because the last batches leave workers idle.
   The batch size is part of the run key, so the default was left at 16.
3. **Angular-grid setup** (16–25%), a pass over 43,585 mask cells per observer.
4. For far windows, **preparation** now takes longer than rendering.
