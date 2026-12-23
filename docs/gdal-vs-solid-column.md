# GDAL vs an exact solid-column reading of the 2024 surveyed surface (#6, 22 December 2026)

Two modelled answers on the same surface. In both, the surface is the 2024 surveyed surface with gaps filled, and the eye is at 5.25 ft.
- **GDAL** (`gdal_viewshed`, the current map layer) interpolates a horizon between neighbouring cells.
- **The exact solid-column reading** treats every cell as an opaque square column at its surface value. It asks whether the straight line between the statue tip and the eye passes below any column top. It walks every cell the line crosses: all grid-line crossings, with no sampling. The line plus curvature is a convex quadratic, so the lowest point over each cell's chord is exact.

Neither is field truth. Buildings are close to solid columns. Leaf-off trees are not: they are porous, and a highest-return column extrudes the canopy down to the ground. No field observations exist (#5). The differences below are between two readings of one model, not a field uncertainty.

Code: `src/solid_column.py`, with output in `data/derived/slice2/solid_column.json`, the window rasters and `solid_column_windows.png`. Test: `test_grid_exact_line_matches_analytic_clipping`. On 300 random lines through random columns, it gives the same verdict as the per-square Liang–Barsky clipping in `thin_obstacles.py`. With curvature on, it never leaves clear a line that a 1/64-cell sampler blocks.

## 1. The primary sample, re-read exactly

This is the same 1,500 land cells as `validate_land.py`: GDAL class × distance band, 250 each, seed 20261222.

| GDAL says | Distance (ft) | n | Exact reading disagrees | 95% (Wilson) | 1/8-cell sampler disagreed |
|---|---|---|---|---|---|
| line of sight | 15–1,000 | 250 | 15 (6.0%) | 3.7–9.7% | 15 |
| line of sight | 1,000–3,000 | 250 | 34 (13.6%) | 9.9–18.4% | 33 |
| line of sight | ≥3,000 | 250 | 32 (12.8%) | 9.2–17.5% | 30 |
| blocked | each band | 250 | 0 | 0–1.5% | 0 |

- **Agreement with the sampler.** The exact reading blocks every line the sampler blocked, plus 3 more: corner clips the 1/8-cell step stepped over. The sampler never blocks a line the exact reading clears. So the earlier 6–13% stands, and it was very slightly low.
- **Weighted to the land area.** Weighted by the number of GDAL line-of-sight land cells in each band (234,487 / 325,709 / 700,812), the rate is **11.7%** of GDAL's land line-of-sight cells. The pooled sample below gives 10.6%.

## 2. Complete counts in two windows: GDAL is wrong in both directions

Every GDAL line-of-sight or blocked cell in two 1,500 ft squares was read exactly. These are complete counts, not samples:

| Window | GDAL line of sight | … solid columns block | GDAL blocked | … solid columns clear | Time |
|---|---|---|---|---|---|
| Downtown (the display window, ~800 ft from the target) | 111,647 | 7,970 (7.1%) | 323,828 | 1,801 (0.56%) | 43 s, 435k lines |
| East isthmus (~3,400 ft) | 99,898 | 13,379 (13.4%) | 551,708 | 7,571 (1.37%) | 108 s, 652k lines |

- **GDAL also blocks lines that clear.** This corrects the earlier reading of "0 of 750": that sample only bounds the rate below about 1.5%. A dense 1/16-cell sampler agrees with the exact reading on 150 of 150 of these cases checked in each window, so they are real GDAL over-blocks, not artefacts of the exact method. The needed eye height for them has a median of 2–3 ft, so they are not knife-edge cases.
- **Net effect.** GDAL is still optimistic overall: in both windows, many more cells go from line of sight to blocked than the reverse. But it is not a one-sided bias. A correction has to recheck GDAL-blocked cells too.
- **Shape.** The disagreements are streaks a few cells wide on the edges of shadows and of line-of-sight corridors. They are not scattered noise (see the figure):
  - 61% (downtown) and 29% (east) of the GDAL-line-of-sight / solid-blocked cells touch a cell both readings call blocked.
  - The blue over-blocks lie along lines that thread narrow gaps between columns.

![GDAL vs exact solid column in two windows](../data/derived/slice2/solid_column_windows.png)
(The figure is gitignored real data; regenerate it with `scripts/in-container.sh python -I src/solid_column.py`.)

## 3. What the disagreements are made of

The characterisation sample is the 750 GDAL line-of-sight lines of the primary sample plus 4,500 more: 1,500 per distance band, seed 20261223, land only. That gives 5,250 lines, of which 517 are blocked under solid columns. Pooled rates are per sample: equal numbers per band, not per area.

**By distance from the target.**

| Band | Rate | 95% |
|---|---|---|
| 15–1,000 ft | 6.1% (106/1,750) | 5.0–7.3% |
| 1,000–3,000 ft | 11.9% (209/1,750) | 10.5–13.6% |
| ≥3,000 ft | 11.5% (202/1,750) | 10.1–13.1% |

**By angle to the grid.** The angle is the line's bearing folded to 0–45° from the nearest grid axis. Distance and bearing are correlated here, because the streets run at about 45° to the state-plane grid, so the table is split by band:

| Angle | 15–1,000 ft | 1,000–3,000 ft | ≥3,000 ft |
|---|---|---|---|
| 0–5° | 14/399 (3.5%) | 29/347 (8.4%) | 11/263 (4.2%) |
| 5–15° | 19/143 (13.3%) | 38/237 (16.0%) | 41/540 (7.6%) |
| 15–30° | 22/203 (10.8%) | 34/212 (16.0%) | 51/378 (13.5%) |
| 30–45° | 51/1,005 (5.1%) | 108/954 (11.3%) | 99/569 (17.4%) |

In every band, lines within 5° of a grid axis disagree least. This matches the synthetic finding that GDAL erodes oblique obstacles most. Beyond 5° there is no consistent order.

**Obstacle size.** These are shares of the 517 disagreements, measured on the run of crossed cells that blocks the line most deeply:

| Measure | p10 | Median | p90 |
|---|---|---|---|
| Run length along the line | 0.3 ft | 1.5 ft (1 cell) | 3.1 ft |
| Chord through the deepest cell | 0.14 cells | 0.89 cells | 1.12 cells |
| How far the line passes below the column top | 0.27 ft | 2.3 ft | 10.6 ft |
| Height of the blocking column above ground | 9.0 ft | 26.9 ft | 74 ft |
| Distance from the observer to the blocker | 11 ft | 101 ft | 486 ft |
| Eye height that would clear (vs 5.25) | 5.5 ft | 7.7 ft | 16.9 ft |

- **Single cells.** 72% of the blocking runs are a single cell. The disagreement is overwhelmingly about one-cell-wide obstacles: one column of a canopy, a pole, a branch tip.
- **Corner clips.** 16% clip a corner, with a chord under ¼ cell. These are the cases closest to a convention rather than a geometry.
- **Next to the observer.** 13% are within 15 ft of the observer, usually a canopy edge extruded down beside them.

**Obstacle type.** These are shares of the 517 disagreements. Only shares are given, because the type belongs to the blocker, which exists only for blocked lines. The proxy is the deepest blocking cell's kept returns more than 6 ft above the DEM, and how many of them come from multi-return pulses:

| Blocker | Share |
|---|---|
| Vegetation-like (≥50% multi-return) | 68% (352) |
| Gap-filled cell (no kept return; the value comes from the gap-fill scenario) | 21% (111) |
| Solid-like (<20% multi-return) | 4% (22) |
| Mixed | 4% (19) |
| Under 6 ft above ground | 3% (13) |

The proportions are similar in each distance band. Two things follow:
- The disagreement is mostly about trees, where neither reading is realistic: leaf-off trees are porous.
- A fifth of it sits on cells whose height is a gap-fill scenario value. Under "gaps empty" those columns would not exist. In the map's own terms, many of those cells would belong with **unknown** rather than with either answer.

## 4. Cost and feasibility of an exact full-area reading

Timings are for a plain-Python per-line loop on one core:
- Mean time per line: 0.10 ms at 15–1,000 ft, 0.14 ms at 1,000–3,000 ft and 0.23 ms beyond 3,000 ft.
- The two complete window passes ran at 0.10 and 0.17 ms per line, consistent with the per-band means.

| Scope | Cells | Estimated single-core time |
|---|---|---|
| GDAL line-of-sight land cells only | 1.26 M | ~4 min |
| All GDAL line-of-sight cells (land and water) | 21.8 M | ~1.3 h |
| All GDAL line-of-sight **or** blocked cells (needed, given §2) | 41.9 M | ~2.5 h |

- **Parallel run.** Lines are independent, so on this 12-core machine the last row is roughly 15 minutes. These are estimates from the measured per-line times.
- **Both gap scenarios.** The map's unknown state needs the exact reading on both surfaces. A cell blocked with gaps filled must also be read with gaps empty, which adds well under a second pass.
- **No GPU or compiled code needed.** Neither changes the feasibility. Memory is that of the existing rasters.

A full-area exact reading is feasible as a batch step. It has not been run, and nothing here is a promise of the result.

## 5. Recommendation for the next product

**Show one result, with its limitation stated. Make that result the exact solid-column reading, after a full-area run and review. Keep GDAL as a documented comparison, not a map layer.**

- **The exact reading answers a defined question:** does the line pass through any surveyed cell, read as an opaque column? GDAL's answer has no such definition. Its errors go both ways (§2), so it can't be described as "the solid-column answer plus a known bias". Today's disclosure, "optimistic by 6–13%", is accurate in net but hides the over-blocks.
- **It is affordable** (§4) and fits the existing pipeline. It is a new classification of the same saved surfaces, with the same five states. Unknown would then mean that the two gap scenarios disagree under the exact reading. That also absorbs the 21% of disagreements that sit on gap-filled cells.
- **A disagreement layer would not read well, and it means the wrong thing.**
  - The disagreements are streaks a few cells wide (§2). Like the unknown state (doc [slice2-validation-display.md](slice2-validation-display.md) §3), they vanish at most zooms or get exaggerated by any rule that keeps them.
  - A third "the readings disagree" state also invites reading it as field uncertainty, which it is not.
- **A side-by-side comparison layer** is useful for review, but less useful to someone deciding where to stand. It doubles what has to be explained.
- **The limitation then moves to trees.** 68% of the cells that switch are blocked by vegetation-like columns. The exact reading treats leaf-off trees as solid, so in tree-heavy places it is pessimistic for porous canopy, where GDAL was accidentally lenient. The limitation text should say exactly that. The deferred vegetation scenario (§4 of the validation doc) is the place to examine it, and it should stay a scenario.

If steering prefers to keep GDAL as the shown result, the limitation should change from "optimistic by 6–13%" to: "compared with reading each cell as a solid column, about 12% of land cells shown with line of sight are blocked, and about 1% of cells shown blocked are clear; the differences are thin fringes along shadow edges, mostly at trees".

## Not done here

- No full-area exact run, and no change to the map's classes or files.
- No porosity or vegetation model.
- The over-block cases (§2) were confirmed by a dense sampler but not characterised by obstacle type. That would be the first thing to add in a full run.
