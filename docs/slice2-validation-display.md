# Slice 2 follow-up: validation, display fidelity, handoff (22 December 2026)

**Scope.** This is a focused validation and display slice built on the saved Slice 2 outputs (issue #6, with inputs to #3 and #4). The model, the "2024 surveyed surface" scenario, is unchanged. **Nothing here is a field observation.** No place named here has been visited, and none is known to be safe or accessible. The real derived rasters, tiles and reports stay in `data/derived/` (gitignored) until #8 is settled. The public Pages site still shows only the synthetic fixture.

```sh
scripts/in-container.sh python -I src/audit_vendor_mshr.py   # vendor raster audit (~25 s)
scripts/in-container.sh python -I src/thin_obstacles.py      # synthetic thin-obstacle experiment (~25 s)
scripts/in-container.sh python -I src/validate_land.py       # stratified land check from saved outputs (~4 s)
scripts/in-container.sh python -I src/display_tiles.py       # aggregation rules and tile fidelity (~8 min)
scripts/in-container.sh python -I -m pytest -q tests         # 51 tests
```

## 1. Differences from the vendor's maximum-height raster: explained

**What was reported.** Slice 2 reported that our surface, taken as a 3 ft maximum, matched the vendor's 3 ft maximum-surface-height raster within 0.01 ft in 99.25% of cells. The largest difference was 224 ft, and 962 cells disagreed on whether they had data at all.

**What explains it: the cell-edge rule.** It is the only explanation needed.

- The LAZ coordinates are integers in hundredths of a foot. One point in about 150 lies exactly on a 1.5 ft grid line.
- Our gridding uses a floor rule, so a point on a shared edge goes to the cell east or south of it.
- The vendor puts a point on a **horizontal** edge in the cell **north** of it. A point on a vertical edge goes east under both rules.

In all 24 sampled discrepancies, the point that set the cell's maximum lay exactly on the cell's top or bottom edge (dy = ±1.5 ft).

`src/audit_vendor_mshr.py` regrids every kept point at 3 ft under all four edge rules, using exact integer arithmetic:

| Rule (x, y) | Cells within 0.006 ft | Cells off by > 1 ft | No-data mismatches |
|---|---|---|---|
| floor, floor (ours) | 99.25% | 10,158 | 962 |
| **floor, ceil (vendor)** | **100%** (max 6×10⁻⁵ ft, float32 rounding) | **0** | **0** |
| ceil, floor | 98.5% | 20,115 | 1,923 |
| ceil, ceil | 99.26% | 10,064 | 968 |

**Other checks, all consistent:**

- **Noise:** in the delivery, noise classes 7 and 18 are exactly the withheld points. So the vendor's "exclude withheld" rule and ours keep the same points.
- **Edge points:** the vendor report says the raster uses points beyond each tile edge. Our area-wide gridding does the same, and discrepancies are not concentrated at tile edges (47 of 10,158, 0.5%, the same as the tile-edge share of cells).
- **CRS:** the vendor raster's GeoTIFF does carry the WISCRS Dane CRS. The old docstring saying it didn't was wrong and has been corrected.
- **Units:** US survey feet.
- **Alignment:** both rasters are on the same grid.
- **Our own surface:** regridding in integers with our floor rule reproduces the saved 1.5 ft surface exactly. Float coordinates introduced no error.

**What the rule changes at 1.5 ft.** Switching to the vendor rule would change:

- 306,217 cells by more than 0.006 ft
- 56,510 cells (0.17%) by more than 1 ft
- the data/gap pattern of 20,492 cells

Neither rule is physically better: a point on an edge is equally in both cells. Adopting the vendor's rule would make our surface reproducible cell for cell against an independent product.

**Decision (steering, 22 Dec):** keep our rule, which sends a point on a horizontal edge to the south cell, for now. Both conventions and the sensitivity above are recorded here. Revisit if matching the vendor offers a concrete benefit.

**Nothing remains unexplained** in this comparison. It is a check of our gridding only; it says nothing about the accuracy of the LiDAR itself.

## 2. GDAL against an exact solid-column answer

**The method.** Slice 2 describes the surface as "each cell a solid column", but GDAL's viewshed doesn't treat it that way. `src/thin_obstacles.py` builds synthetic flat ground with the target 60 ft up and one 30 ft obstacle per scenario, 150 ft away on a 1.5 ft grid:

- poles of 1 cell and 3×3 cells
- walls 1 or 2 cells thick, at 0°, 26.6°, 45° and 90° to the grid
- bearings of 0°, 22.5° and 45° from the target

An **exact** solid-column answer clips each sight line against each obstacle square analytically (Liang–Barsky) and compares the line's height at the clipped ends with the column top. It depends neither on GDAL nor on the sampler's step. Hand cases are checked in `test_exact_solid_column_clipping_hand_cases`.

**Results** (30 scenarios, 65,853 shadow cells in the exact answer):

| Method | Misses (shown visible, truly blocked) | Shows blocked where truly open | Character of the misses |
|---|---|---|---|
| GDAL 3.12.2 (as used) | **17.2%** of shadow cells (7–94% by scenario) | 293 cells | Lines cross a full cell (median chord 1.0 cell). They pass a median 2 ft below the top, up to 24 ft |
| GDAL on a 3×3-max-filtered surface | still misses (e.g. 256 behind a perpendicular wall) | many more | No conservative bracket |
| Checker, nearest, step 1/8 cell | 0.68% of sampled shadow cells | 0 | Corner clips (median chord 0.03 cell) |
| Checker, nearest, step 1/2 cell | 2.9% | 0 | Corner clips and short chords |
| Checker, bilinear, step 1/8 cell | 21% | 0 | Like GDAL: an interpolated surface |

**Where GDAL misses.**

- **Shadow sides.** Behind a wall square to the line of sight, the far end of the shadow agrees within one cell. The sides do not: the exact shadow spreads as lines from the target fan out past the wall's ends, and GDAL's shadow spreads less. At 120 ft behind the wall the exact shadow is 75 rows wide and GDAL's is 55.
- **Small obstacles at oblique bearings.** A single-cell pole at 22.5° loses 94% of its shadow.
- **Probable cause.** This fits GDAL interpolating each cell's horizon from neighbouring cells. Thin and small obstacles, and shadow edges, are eroded, and the erosion grows with distance behind the obstacle.

**On real data, the earlier 99.1% agreement was scoped too broadly.** The uniform sample was 57% open water, and only 32 sampled cells were land with line of sight. `src/validate_land.py` draws a stratified land sample from the saved outputs (250 per stratum, eye-inside and unknown cells excluded) and checks it with the solid-column sampler at a 1/8-cell step:

| GDAL says | Distance | Solid columns disagree | 95% interval | Bilinear disagrees |
|---|---|---|---|---|
| line of sight | 15–1,000 ft | 15 / 250 (6.0%) | 3.7–9.7% | 4 |
| line of sight | 1,000–3,000 ft | 33 / 250 (13.2%) | 9.6–18.0% | 14 |
| line of sight | ≥ 3,000 ft | 30 / 250 (12.0%) | 8.5–16.6% | 15 |
| blocked | all three bands | 0 / 750 | each band 0–1.5% | 2 |

**What the disagreements look like.**

- Where GDAL shows line of sight but solid columns block, the extra eye height needed has a median of 2.1 ft (quartiles 0.7 and 5.2 ft, maximum 33 ft). Only 19% are within 0.5 ft of the threshold.
- Where both say blocked, the solid-column needed height exceeds GDAL's in 73% of cells (median +0.66 ft). The bilinear reading is balanced (median −0.01 ft).

**What this means.**

- **A representation choice.** GDAL's answer is close to an *interpolated* surface. The solid-column reading is close to the documented model. They differ by about a cell at edges, and by most of the shadow for one- or two-cell features.
- *Update:* [gdal-vs-solid-column.md](gdal-vs-solid-column.md) re-reads this sample exactly and counts two windows completely. GDAL also blocks 0.6–1.4% of cells that solid columns clear, so the difference runs both ways.
- **The size of the effect.** On this sample design, roughly 6–13% of GDAL's land line-of-sight cells become blocked under solid columns. The 4.0% land line-of-sight figure is therefore **optimistic relative to the solid-column model**. Neither reading is field truth: real buildings have sharp edges, and leaf-off trees are porous.
- **The scope of the numbers.** These rates belong to this stratified sample of land cells in this study area. They are not field accuracy, and they are not a uniform rate for all terrain.
- **Guarded by a test.** `test_gdal_erodes_thin_obstacle_shadows_and_sampler_does_not` pins this GDAL behaviour, so an engine update that changes it will be noticed.
- **Possible next steps, not done:**
  - an exact solid-column engine as the reference for line-of-sight claims (the checker, vectorised, or a different viewshed algorithm), compared on the stratified sample
  - or reporting both readings as representation scenarios

## 3. Making unknown visible in the display

**State definitions.** Unknown means the two gap scenarios disagree. Only 1.0% of cells are unknown, and 89% of them lie within 3 ft of another class: they are slivers. All five states stay distinct throughout:

- line of sight
- blocked
- eye inside the surveyed surface
- unknown
- out of range (this model has none)

### Aggregation rules (`display_tiles.py`; also apply to GeoJSON polygons)

- **majority:** the display cell takes its most common native class (as before). Ties go to unknown first.
- **any_unknown:** the cell is unknown if any native cell in it is unknown, otherwise the most common known class.
- **unknown_25:** the cell is unknown if at least 25% of it is unknown, otherwise the most common known class.

"Hidden" is the share of native unknown cells not shown as unknown. "Known → unknown" is the share of known cells shown as unknown. Each is given for the whole area, the downtown window, and the boundary band (cells within 3 ft of a class change).

| Display cell (≈ zoom) | Rule | Hidden: all / window / band | Known → unknown: all / window / band | Line of sight kept: all / band | Inside kept |
|---|---|---|---|---|---|
| 3 ft (z17) | majority | 36% / 31% / 40% | 0.2% / 0.8% / 1.0% | 99.9% / 94.2% | 93.7% |
| 3 ft | any_unknown | **0%** | 1.4% / 4.1% / 5.8% | 99.8% / 89.9% | 90.9% |
| 6 ft (z16) | majority | 59% / 54% / 66% | 0.2% / 0.6% / 0.7% | 99.7% / 86.0% | 92.7% |
| 6 ft | any_unknown | **0%** | 5.2% / 14% / 20% | 99.2% / 69.1% | 80.7% |
| 6 ft | unknown_25 | 40% / 34% / 44% | 0.6% / 2.2% / 2.6% | 99.6% / 81.8% | 91.7% |
| 12 ft (z15) | majority | 75% / 72% / 84% | 0.1% / 0.6% / 0.4% | 99.3% / 74.0% | 89.3% |
| 12 ft | any_unknown | **0%** | 14% / 34% / 39% | 98.2% / 48.3% | 57.5% |
| 24 ft (z14) | majority | 86% | 0.1% | 98.7% | 83.9% |
| 24 ft | any_unknown | **0%** | 30% / 61% / 65% | 96.3% | 26.1% |
| 48 ft (z13) | any_unknown | 0% | 48% / 87% / 88% | 93.4% | 5.4% |

**What the table shows.**

- **No rule both keeps unknown and keeps the others accurate at coarse scales.** Unknown cells are scattered slivers.
- **any_unknown** never hides unknown. By about 12 ft, though, it shows a seventh of the known area (a third downtown) as unknown, and it swamps the eye-inside state.
- **majority** hides most unknown cells from 6 ft up. The current local viewer's 6 ft display hides 59%.
- **unknown_25** is a weak compromise: it still hides 40% at 6 ft.

### Raster tiles against the source, after reprojection

**Setup.** Four XYZ PNG pyramids, z12–18, with each state in its own opaque colour. Every pixel was decoded and compared with the source class at the pixel centre, transformed with the raster's own CRS. That definition differs from the EPSG:7599 registry definition by 0.0 ft here.

**Correction to the earlier report.** The 6.1 MB tile figure and the phrase "exact native cells at z18" were wrong on two counts:

- That pyramid coloured only line of sight and blocked, leaving eye-inside, unknown and out-of-range transparent.
- Plain `gdal2tiles` is not exact at z18.

**What "exact at z18" means here.** Every z18 pixel shows the class of the native 1.5 ft cell that contains the pixel centre, and every native cell contains at least one z18 pixel centre. Pixels are about 0.44 m on the ground; cells are 0.457 m.

| Pyramid | How | z18 pixels matching source at centre | Native cells with no z18 pixel | Unknown hidden: z18 / z17 / z16 / z15 / z14 | Size: RGBA / paletted | Build |
|---|---|---|---|---|---|---|
| gdal2tiles_native | `gdal2tiles -r near` from the native raster | **95.73%** | 0.0015% | **45%** / 41% / 56% / 70% / 80% | 7.2 / 4.6 MB, 1,387 tiles | 6 s |
| direct_majority | each zoom: majority grid warped once (`gdalwarp -r near -et 0`), then cut | **100%** | 0 | 0% / 44% / 63% / 78% / 88% | 6.9 / 4.3 MB, 1,457 tiles | 28 s |
| direct_any_unknown | same, any_unknown grid | 100% (vs its grid) | 0 | 0% / 17% / 13% / 9% / 5% | 7.5 / 4.8 MB | 27 s |
| pixel_any_unknown | z18 direct; z12–17 per output pixel: unknown if any native unknown in its footprint (`-r max` on an unknown mask), else the most common known class (`-r mode`) | 100% at z18 | 0 | **0% at every zoom** | 7.7 / 4.8 MB | 48 s |

**Why plain `gdal2tiles` loses cells.** It warps to an intermediate Web Mercator raster at its own resolution, then resamples to the tile grid, so each pixel is sampled twice. Off by up to a cell, it swaps neighbouring classes: blocked ↔ inside alone accounts for 1.9 M pixels. Over thin slivers it hides 45% of unknown cells even at z18.

**The fix for exact z18.** Warping once onto the z18 pixel grid with exact transforms (`-et 0`) gives 100%. GDAL's default error threshold (0.125 pixel) gives 99.92%. `gdal2tiles` then copies the pre-warped raster unchanged (checked: 100%).

**Why grid rules don't fully survive tiling.** A display block isn't aligned with output pixels, so a grid-level rule only partly survives reprojection: direct_any_unknown still hides 17% at z17. Applying the rule in the pixel grid (pixel_any_unknown) hides none.

**What pixel_any_unknown costs.** It shows known cells as unknown:

| Zoom | z17 | z16 | z15 | z14 | z13 | z12 |
|---|---|---|---|---|---|---|
| Known shown as unknown | 2.9% | 6.9% | 16% | 31% | 48% | 58% |

**Measured, not decided (input to #3):**

- **Format:** a five-state categorical raster pyramid is about 4.3–4.8 MB paletted for this area, smaller than the 6 ft GeoJSON (14 MB, 1.9 MB gzip). That GeoJSON is lossy, and it hides 59% of unknown.
- **What gives exact z18:** the direct warp, not plain `gdal2tiles`.
- **Coarse zooms:** no single-class rule is faithful. Options to measure next:
  - show the model layer only from z16 or z17, where any-unknown costs 3–7% of known area
  - encode unknown separately, as an outline or hatch whose strength reflects the unknown share, over the majority of known classes
- **Tap results:** whatever is chosen, the result of tapping a point should not be read from a display tile at coarse zooms. A version-matched source is cheap: the native five-state class raster for the whole area is **2.3 MB** (DEFLATE GeoTIFF), and a manifest SHA-256 identifies it.
  - Remaining design work under #3: serve it (for example as a COG read by range requests, or pre-cut native-resolution class tiles).
  - Show the layer version with each result.
  - Decide what a tap reports for a mixed area.
  - A z18 tile from the direct warp is exact at its pixel centres, but it isn't a substitute for the native cell at the tapped point.

## 4. Keeping the surface model honest: canopy-aware approaches (proposal only)

**Why it matters.** The solid-column 2024 surveyed surface stays the experimental default. It does not separate buildings from leaf-off vegetation, and it cannot represent standing under an overhanging canopy.

- **Overhangs:** several sightline points are "blocked" by a branch 1–2 ft away, extruded to the ground.
- **Leaf-off crowns:** 46% of raised land cells are mostly multiple-return.
- **The new finding:** GDAL already loses part of thin obstacles' shadows, so GDAL's solid-column result is partly porous, by accident and unevenly.

**Candidate approaches.** None is adopted.

| Approach | Idea | Evidence needed to test it |
|---|---|---|
| Overhang / eye-band rule | A cell with ground returns and clearance under its raised returns (no returns between ground and about 8 ft) is not "eye inside", and lines pass beneath the crown near the observer | The per-cell return-height distribution (needs a second gridding pass for a low-return band). Building footprints to check that roofs are never cleared |
| Vegetation-transparent scenario | Treat mostly multiple-return raised cells as transparent, as a bracket against solid. Cheap: the counts already exist (`surface_return_counts_1.5ft.tif`) | Building footprints (OSM or City of Madison; licensing under #8) to measure how many building cells the indicator wrongly clears. Field or photo observations at contrasting points (#5) |
| Voxel / porosity model | Per voxel along the line, gap fraction from pulses entering vs returns (Beer–Lambert). Line transmittance as a score | The swath trajectory and scan angles (the delivery has swath files), a validated attenuation model, and observations before any score could be read as a probability. The literature (to be searched with ChatGPT/Gemini) |
| Leaf-on scenario | Dilate or fill crowns to represent summer foliage | A leaf-on survey or imagery. Seasonal observations |

**Smallest next experiment, if wanted.** The vegetation-transparent bracket: one extra scenario, about 30 s of compute. Its land line-of-sight fraction would be reported beside the solid default as a scenario, not a bound and not a probability. It is not run here.

## 5. Runtime and checkpoints (#4, #9)

**Rebuilding the viewer.** It still needs no LiDAR processing. `display2.py`, `display_tiles.py`, `validate_land.py` and `build_site.py` read only saved outputs.

**Measured this slice (warm cache, 12-core laptop):**

| Step | Time |
|---|---|
| Vendor audit | 25 s |
| Thin-obstacle experiment | 23 s |
| Land validation | 4 s |
| Display/tile experiment | about 8 min in total (aggregation 24 s; each pyramid 6–48 s to build and 2–2.5 min to decode and check every pixel) |

**What Slice 2 saves, and what resuming would need:**

| Stage | Saved? | To resume safely |
|---|---|---|
| LAZ, vendor tiles | Cached in `data/raw`, SHA-256 in the manifest, ETag-checked on fetch | Already reused |
| Gridded surface (21 s) | `surface_highest_return_1.5ft.tif`, `surface_return_counts_1.5ft.tif` | Key: LAZ hashes, grid, keep rule, edge rule, raised_ft. Reuse if the key matches |
| Prepared surfaces (gaps filled / empty) | `surface_obstruction_high/low_1.5ft.tif` | Key: gridded surface, DEM and mask hashes, gap/cap parameters |
| GDAL needed heights (11 s for two runs) | **Not saved** (only the merged `surface_min_eye_height`, NaN where unknown) | Save both rasters if eye-height reclassification should skip GDAL. Key: the prepared surfaces, target, curvature, GDAL image digest |
| Sensitivity scenarios (144 s, the largest share) | Classes only for no-cap and thin-removed | One record per scenario keyed by its parameters |

**Recommendation.** At about 6 minutes for the whole chain, no checkpoint framework is justified for this area. If anything is added, a keyed reuse of the gridded surface and per-scenario records is the useful part. GPU work is not justified by these measurements.

## 6. The Slice 1 → Slice 2 handoff (#4)

**What was checked.** The code was checked against the [pre-spike comment](https://github.com/jackwillis/capitol-viewshed/issues/4#issuecomment-7971283569). `data/probe/handoff_current.py` (not committed) copies the old loading code verbatim and runs it on a tiny synthetic Slice 1 run:

| Case | Old behaviour |
|---|---|
| Current config: eye 10 ft, target z changed, curvature 0, or area changed | **Accepted.** Slice 2 used the new values with classes made under the old ones |
| Water mask from another run, or of a different shape | **Accepted** |
| Water mask missing | Rejected (bare FileNotFoundError) |
| Terrain classes on a shifted grid (both hashed in one manifest) | **Accepted** |
| Stale TIFF left in the output directory by an earlier run | **Listed as this run's output** |
| Truncated manifest | Rejected (JSON error) |
| Classes rewritten after the manifest | Rejected (hash check) |

**The saved real runs: what the evidence supports.**

- **Config:** the Slice 1 config recorded in the Slice 1 manifest, and the one recorded in the Slice 2 manifest, are both equal to the current `config/slice1.toml`. So Slice 2 used the same target, eye height, curvature and area as the Slice 1 classes.
- **Listed TIFFs:** every TIFF either manifest listed is one the current code writes. No unrelated file was recorded.
- **Water mask:** before the rerun, the mask was not hashed, so its identity could not be proven. The supporting evidence:
  - it was written in the same minute as the Slice 1 outputs, after the classes and before the manifest
  - its cell count (24,428,748) equals the count that run recorded

  Equal counts do not by themselves prove two masks are identical.
- **After the rerun:** the Slice 1 rerun regenerated the mask from the same (byte-identical) DEM. The mask is a deterministic function of the DEM, but the old file was overwritten, so the old mask can no longer be compared directly. The Slice 2 rerun with the new, now-hashed mask reproduced every Slice 2 raster byte for byte. That is strong evidence the old mask matched the new one in every cell that affects the outputs, but it is not proof that the two files were identical.
- **Conclusion:** the reported Slice 2 results are reproduced with a verified handoff. Whether the earlier unhashed mask file was bit-identical stays unproven.

**Change made** (`src/handoff.py`, used by `slice1.py` and `slice2.py`):

- **Source of truth.** Parameters come from the **recorded Slice 1 run**. If the current Slice 1 config is passed, Slice 2 refuses to run when any setting that determines the reused artefacts differs, and names the differing keys. Those settings are the area, target x/y/z, eye height, curvature and native cell.
- **Eye height in particular.** A different eye height is refused rather than reclassified. The needed-height raster could be reused for a new height, but that is not implemented, and saved classes are never treated as made at a new height.
- **Unrelated settings** (sensitivity, display, validation) are not compared.
- **Required artefacts:** DEM, terrain classes and water mask must be listed with SHA-256, present and matching. The water mask is now recorded.
- **Grid checks:**
  - shape, CRS and transform match between the DEM and the classes
  - mask shape and dtype match the DEM
  - class dtype is uint8 and values are in {1, 2, 3, 4}
  - the DEM's cell size and extent equal the recorded native cell and area
- **Completion.** Manifests carry `manifest_format: 2` and `complete: true` and are written last and atomically. Older manifests are refused with "rerun src/slice1.py", which takes about 45 s.
- **Outputs.** Both slices list only the files they wrote, as an explicit list. Unlisted files in the directory are reported as notes, never recorded.
- **Provenance.** Slice 2 records the Slice 1 manifest hash, artefact hashes and `parameters_from: slice1 manifest`.

**Tests** (`tests/test_handoff.py`, 13): a compatible handoff; each changed setting; unrelated settings; the run as source of truth; a modified or missing mask; mismatched grids; incomplete, truncated, legacy and rewritten-output manifests; a stale file; a declared but unwritten output.

**Before and after on real data:**

- **Slice 1:** rerun; all 10 TIFFs are byte-identical to the previous run. The newly listed files are the water mask and the two JSON outputs.
- **Slice 2:** rerun through the new loader (235 s). All 9 TIFFs are byte-identical, and every result in the manifest is identical apart from two timing fields. The newly listed files are `validation_samples.json` and `sightline_profiles.json`.

The first attempt at that rerun crashed: removing the old loader also removed a variable the raster tags still used. It left new rasters beside the old manifest, which is the incomplete state the hash check refuses. Fixed, then rerun.

**Still uncertain or not done:**

- ~~Consumers downstream of Slice 2 read files by name without checking the current Slice 2 manifest.~~ Done 23 December 2026: see "Downstream reads" below.
- No reclassification path for a changed eye height (a deliberate refusal).
- The checker stays independent: `handoff.py` touches only loading and provenance, not the line-of-sight code.

### Downstream reads (23 December 2026)

`handoff.require_listed(manifest, name)` is the stale-read guard at each read downstream of a run. The file must be listed in the complete manifest, exist, and match its recorded SHA-256 (hashed streamed, in 1 MiB blocks). Otherwise the read is refused, naming the file and the script to rerun. `handoff.require_slice1_artefact` also checks that a Slice 1 file read next to Slice 2 outputs (DEM, water mask) is the one that Slice 2 run consumed. A Slice 1 rerun after Slice 2 is then refused, not mixed in.

- `display2.py`: the three Slice 2 rasters and `sightline_profiles.json`; the Slice 1 water mask.
- `display_tiles.py`: the surface classes (its report now records the hash).
- `validate_land.py`: both Slice 2 rasters; the Slice 1 DEM and water mask. It no longer reads whole files into memory to hash them.
- `atlas_tiles.py` (and `point_query.py`, which uses its loader): already compared hashes; now through `require_listed`, and the water mask is checked too. `class_tiles.py` already compared hashes and is unchanged.
- `build_site.py --local-data`: each real model layer's metadata must name the rasters it was drawn from, and those hashes must equal what the current manifests in `--derived` (default `data/derived`) record. Where a layer records only manifest hashes (`solid-vs-gdal`), the manifest itself is compared. A recorded `geojson_sha256` is checked against the data file. Rasters are not rehashed here; the layer builders above did that when they read them.

On the real data (read-only check), every layer passes except `terrain-only`. Its `web/data` metadata predates `display.py` recording a source, so a `--local-data` build now refuses it until `src/display.py` is rerun.

Tests: `tests/test_stale_reads.py`. Unchanged inputs pass; a stale, unlisted or missing file, an incomplete manifest, and a Slice 1 rerun after Slice 2 are refused; `display2`, `validate_land` and `display_tiles` refuse a stale file before reading it; `build_site` accepts a current layer and refuses one drawn from an older run or with no recorded source.

## Open after this slice

- **#6:**
  - decide whether to adopt the vendor edge rule (needs a Slice 2 rerun)
  - decide how line-of-sight claims treat the GDAL vs solid-column difference. Characterised, costed and with a recommendation in [gdal-vs-solid-column.md](gdal-vs-solid-column.md)
  - the canopy experiment
  - field observations (#5)
- **#3:**
  - the display choice for coarse zooms. Compared in [unknown-at-zoom.md](unknown-at-zoom.md): hatch to z15, fill from z16 recommended
  - the tap-result source and how it is served
  - vector tiles not yet measured
- **#4:** downstream manifest checks done (above). No general checkpoint system or GPU work: the 6-minute measurement does not justify it.
- **#8:** publication of any real layer.
