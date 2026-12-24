# Landmark extent in observer batches: validation, speed-up and four windows (#13) — 23 December 2026

**Status.** Desk research. No model layer, map, point query or public file changes. Every derived file
stays in `data/derived/landmark_extent/` (gitignored, #8), and nothing here goes to GitHub Pages. The
renderer, its model settings and its metrics are unchanged from [the extent experiment](landmark-extent.md).
Nothing here is a field observation, and the score below is illustrative. It is not a measure of view
quality or recognition.

## What was reused

`python3 src/landmark_preflight.py` passed: the Slice 1, Slice 2 and solid-column inputs match their
manifests. The saved viewpoint, sensitivity and Square window outputs of the extent experiment (commit
a2e5dfd, `landmark_extent.py` sha256 add0a2fe…) list the same input hashes, and their configuration
equals the current `config/landmark_extent.toml`. Since then, `landmark_extent.py` has changed only in the
per-part readout and in moving its input checks into the preflight, so those outputs were reused as they
are. Their render code is the same. The batch run of the full Square window reproduces the saved
`window_square.tif` exactly (below).

## Reproduce

```sh
python3 src/landmark_preflight.py
python3 src/landmark_rank.py                     # named-viewpoint score review from landmark_extent.json
scripts/in-container.sh python -I -m pytest -q tests/test_landmark_batch.py tests/test_landmark_extent.py
# one window: fixed sample (pilot), serial reference, then the full window in batches
scripts/in-container.sh python -I src/landmark_batch.py --window east_washington --sample --engine shared-chords --workers 6
scripts/in-container.sh python -I src/landmark_batch.py --window east_washington --sample --windows-reference
scripts/in-container.sh python -I src/landmark_batch.py --window east_washington --sample \
    --compare sample_shared-chords_w6_b16 reference_sample/window_east_washington.tif
scripts/in-container.sh python -I src/landmark_batch.py --window east_washington --engine shared-chords --workers 6
scripts/in-container.sh python -I src/landmark_window_scores.py east_washington=full_shared-chords_w6_b16
```

Add `--scenario "gaps filled, vegetation-like columns removed" --run <name>` for the bracket. Rerunning a
command resumes it. Saved batches are reused only if they were written under the same run key: the
SHA-256 of the code, the input hashes, the model settings, the window, the sample, the scenario, the
engine and the batch size. A directory written under another key is refused.

## The runner (`src/landmark_batch.py`)

- **Observers.** These are `run_windows`' observers: every `stride_cells`-th 1.5 ft cell from the
  window's top-left cell. An observer is skipped if its eye is inside the surface or it lies in the
  Capitol mask. The fixed sample takes every 5th row and column of that grid, which is the same set as
  `run_windows` at a stride of 20 cells. That makes the original serial code a direct reference.
- **Preparation**, done once in the parent and timed separately: verified inputs, a window read joined
  with the Capitol's bounds plus 30 ft (as `run_windows` reads it), the mask, the surfaces and the grid.
  Forked workers share it.
- **Batches.** The grid is cut into fixed batches of 16 cells, giving 73 jobs for a sample and 1,744 for
  a full window, well above the 6 or 12 workers. The worker that computes a batch writes it atomically
  (temporary file, fsync, rename). On a rerun, missing, torn and foreign files are recomputed.
- **Saved per observer:** status, a water tag, tip class, eye height, subset violations, ray count,
  angular steps, and for each of the six parts, the dome group and the whole Capitol, the reference and
  visible solid angle (deg²) and the ray counts. A new score or weight needs no visibility recomputation.
- **Water.** In the shoreline window, lake cells from the Slice 1 hydro-flattened mask are rendered like
  any other cell and tagged `water`. The model applies at water level, and buildings and terrain shadow
  parts of the lake, so skipping them would hide that pattern.

## Windows

All windows use the extent experiment's model unchanged: eye 5.25 ft, curvature/refraction 0.85714, the
fitted axis, bands and mask, and the gaps-filled solid-column surface with the statue restored. Bounds
are EPSG:7599 US survey feet, [xmin, ymin, xmax, ymax]. Each window is 1,000 ft square with an observer
stride of 4 cells (6 ft), a 167 × 167 grid of 27,889 cells, rendered at a 2.0 ft step at the dome axis.

| Window | Bounds | Distance to the axis | Evaluated (full) | Eye inside | Sample evaluated |
|---|---|---|---:|---:|---:|
| Square (= `landmark_extent.toml`) | 820669, 482334, 821669, 483334 | 0–710 ft | 16,049 | 11,816 (+24 in mask) | 669 |
| East Washington, centred on the ~2,500 ft point | 822487, 484053, 823487, 485053 | ~1,800–3,200 ft | 18,064 | 9,825 | 762 |
| West Washington, centred on the ~2,500 ft point | 818859, 480611, 819859, 481611 | ~1,800–3,200 ft | 14,985 | 12,904 | 627 |
| Monona shoreline (Olin Park point, John Nolen Drive) | 820364, 476508, 821364, 477508 | ~5,300–6,400 ft | 22,646 (14,019 on water) | 5,243 | 928 (585 on water) |

Bracket runs of the same windows evaluate more observers, because removing vegetation-like columns frees
eyes that were inside them: 21,433 / 20,275 / 20,381 / 26,169.

## Correctness

Every comparison below was exact. The `run_windows` comparisons cover the tip class, the set of
evaluated cells, the part bitmask and the float32 dome-group fraction. The run-to-run comparisons cover
every saved field except timings, per-part solid angles included.

| Comparison | Square | East Wash | West Wash | Shoreline |
|---|---|---|---|---|
| Sample, every engine and worker count (1, 6, 12) vs `run_windows` | identical | identical | identical (pilot) | identical (pilot) |
| Sample: shared-chords vs reference engine, all fields | identical | identical | — | — |
| Full: shared-chords w6 vs reference engine w6, all fields | identical | identical | — | — |
| Full: shared-chords w6 vs `run_windows` (this session) | identical | identical | — | — |
| Full: vs the saved 23 Dec window_square.tif | identical | — | — | — |
| Bracket sample: shared-chords vs reference engine | identical | identical | identical | identical |
| Subset violations (every run) | 0 | 0 | 0 | 0 |

Self-occlusion ("not in view", where the building hides a whole part) comes through unchanged, because
the labels and metrics are the unchanged functions applied to bit-identical hits. In the Square window,
1,257 evaluated observers have no reference silhouette for the dome group.

**Interrupt and resume.** A 6-worker Square sample run was stopped with SIGINT after 65 of 73 batches,
leaving no temporary files. The rerun reused the 65 and computed 8. Its records are identical to the
uninterrupted run and to the serial reference. The synthetic tests repeat this check and add torn files,
foreign keys and a refused directory.

## Benchmark (AMD Ryzen 5 6600H, 6 cores / 12 threads, 14 GB, podman)

Times are render wall times inside the run. Preparation took 0.3–0.6 s for every window; container
start-up, about 1 s, comes on top. Workers' resident memory was 100–220 MB, mostly pages shared with the
parent.

| Run | Square | East Washington |
|---|---:|---:|
| Sample, serial `run_windows` | 31 s | 50 s |
| Sample, reference engine, 1 worker | 31.6 s (21.2 obs/s) | 52.3 s (14.6 obs/s) |
| Sample, reference engine, 6 workers | 6.0 s (112) | 9.9 s (77) |
| Sample, shared-chords, 1 worker | 22.9 s (29.2) | 38.1 s (20.0) |
| Sample, shared-chords, 6 workers | 4.4 s (152) | 7.1 s (107) |
| Sample, shared-chords, 12 workers | 3.7 s (182) | 6.1 s (124) |
| **Full, serial `run_windows`** | **757 s** | **1,206 s** |
| Full, reference engine, 6 workers | 141.4 s (114) | 233.8 s (77) |
| **Full, shared-chords, 6 workers** | **104.4 s (154)** | **170.0 s (106)** |

- Batching alone, at 6 workers: 5.2–5.4×. The summed per-observer time rises by about 15% under load
  (clock and memory bandwidth), which is why it falls short of 6×.
- The exact optimization alone: 1.37–1.38×.
- Together, full windows: **7.25× (Square) and 7.1× (East Washington) at 6 workers**. Twelve workers add
  another 16–20% on the samples.
- East Washington costs about 1.45× the Square per observer. Its sightlines are longer, so each ray
  crosses more cells. The shoreline window (about 5,500 ft) runs at 80 observers/s at 12 workers, against
  roughly 125 at 2,500 ft.
- Expansion: West Washington full took 115.7 s and the shoreline 283.5 s, at 12 workers. The pilot
  estimates were 123 s and 287 s, within 7%.

## Profile and the exact optimization (`src/landmark_fast.py`)

cProfile over 352 Square and 381 East Washington sample observers:

| Function | Square | East Washington |
|---|---:|---:|
| `render` (both scenes, total) | 88.7% | 87.0% |
| of which `ray_chords` (the ray/grid walk) | 53.0% | 53.7% |
| `view_grid` (mostly `np.nonzero(mask)` per observer) | 6.5% | 9.8% |
| `label_hits` + `extent_metrics` | 4.7% | 3.1% |

`view` renders the reference (terrain plus the Capitol alone) and the full surface separately. Each
render walks every azimuth's ray through the grid, and the walk depends only on the grid, the observer,
the azimuth and the ray length, so the second walk repeats the first. `render_pair` walks each ray once
and then tests each surface separately. The two obstruction tests share only the chord geometry and the
geometry-only c·s² terms, and the floating-point operations run in the same order as in `render`, so
the hits are bit-identical (tested with and without curvature, on random scenes and on the
self-occlusion fixture). It was kept because it preserves every result and saves about 27% of the time.

What remains, if more speed is needed later:
- the per-azimuth Python and numpy overhead in `ray_chords` (`np.unique` over three sorted sets of
  crossings);
- `view_grid` calls `np.nonzero` on the whole read-window mask for every observer, and that cost grows
  with the read window. Caching the mask's cell coordinates once would be exact.

Neither was tried, keeping to one change at a time.

## Score sensitivity

`score = 100 × (w × visible fraction + (1 − w) × (1 − exp(−visible deg² / 5)))`, for the dome group.
Reports: `data/derived/landmark_extent/review/rank_review.md` (named viewpoints) and `window_scores.md`.

**Named viewpoints** (saved `landmark_extent.json`; 55 points). 43 have a measurement in all three
scenarios and are ranked as one cohort. Twelve are kept with a status but not ranked: 7 have the eye
inside the surface, and 5 have no reference silhouette (the Capitol Square sample point and the four
260 ft wing-axis ring points, where the wing hides the whole dome group).
- **Weights move few points.** The largest moves under gaps filled: East Washington ~2,500 ft goes from
  rank 21 to 14 between w = 0.25 and 0.85 (97% visible, 6.8 deg²). Olin goes from 24 to 21 (69%,
  1.0 deg²), Square 360 ft at 150° from 20 to 23 (23%, 49 deg²) and Square 360 ft at 270° from 14 to 11.
  State Street ~2,500 ft is above Olin at w = 0.25 and below it at 0.60 and 0.85, as
  [the reproduction note](landmark-reproduction.md) found from rounded figures.
- **The vegetation bracket moves many points.** Five Square ring points (260 ft at 120° and 210°, and
  360 ft at 30°, 60° and 330°) go from 0 to 100 and from rank 25 to rank 1. Square 360 ft at 300° moves
  from 17 to 1. Bascom Hill goes from 0 to 37 / 57 / 71, and State Street ~2,500 ft from 38 / 37 / 37 to
  78 / 86 / 92. Most other drops are passive: Olin falls 12–13 places, and East Washington ~2,500 ft
  10–12, with their own scores almost unchanged, because others overtake them.
- Gaps empty instead of gaps filled moves no rank by more than 7 places (Square 260 ft at 150°), and
  most by 0–3.

**Windows** (full gaps-filled runs; the bracket on the same cohort):

| Window | Scored | ≥ 1% visible | p50 / p90 at w = 0.60 | Spearman w 0.25 vs 0.85, visible only | Top-1% overlap, w 0.25 vs 0.85 | Bracket: Spearman, visible in either / top-10% overlap (w 0.60) |
|---|---:|---:|---|---:|---:|---|
| Square | 14,792 | 8,286 | 52 / 100 | 0.983 | 97% | 0.51 / 48% |
| East Washington | 18,064 | 4,310 | 0 / 83 | 0.922 | 62% | 0.68 / 40% |
| West Washington | 14,982 | 1,179 | 0 / 0 | 0.992 | 63% | 0.06 / 10% |
| Shoreline | 22,637 (14,011 on water) | 15,562 | 37 / 61 | 0.995 | 42% | 0.76 / 66% |

Overlap is the Jaccard index of the top sets, ties included. Spearman uses average ranks for ties.
- Within a window, the weight hardly reorders observers, but it changes which observers make the top
  1% (42–63% overlap outside the Square).
- The size term saturates close to the Capitol, where about 20 deg² already scores near 100. The pooled
  top 1% of all four windows is entirely Square: about 2,300 observers tied at 100 at every weight. A
  ranking across distances would need either a different size scale or a ranking within distance bands.
- The vegetation bracket, a sensitivity check and not a vegetation model, is again the largest effect.
  In West Washington the bracket's top 10% shares only 10% with the baseline's. In the Square half the
  cohort gains at least 10 points. The shoreline, where little stands between the shore and the lake,
  changes least.

## Not done, and what a whole-area run would cost

- **No 56-million-cell run.** At the 6 ft stride the study area has about 3.5 M observer cells. Taking
  60% as evaluated, at 80–150 observers/s with 12 workers, that is roughly 4–7 hours. Every native cell
  would take about 16 times longer: several days. Both are estimates from these windows, not
  measurements.
- Not run: the gaps-empty scenario on the windows, other render steps, and any field comparison. The
  extent experiment's caveats apply unchanged: 2.5-D columns, leaf-off trees treated as solid, and part
  bands not verified.

Follow-ups: the windows are packaged as incremental experimental snapshots in
`docs/landmark-snapshots.md`, and the US 151 corridor pilot is in `docs/corridor-pilot.md`.
Checks before leaving the analysis area (the western band, 1.5 ft vs 3 ft surfaces, run keys) are in
`docs/landmark-resolution.md`.
The later compiled engine, 11–19 times faster with identical results, is in `docs/landmark-scan.md`.
