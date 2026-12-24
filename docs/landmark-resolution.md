# Landmark extent: checks before leaving the analysis area (#13) — 23 December 2026

Three checks to run before any window outside the original analysis area:
- the apparent western ridge;
- what a coarser 3 ft surface does to the whole-dome measurements;
- how a run is tied to its code.

None of them changes a published layer. The harness is `src/landmark_resolution.py`, and its
results are in `data/derived/landmark_extent/resolution/results.json` (local, not published).

## 1. The apparent western ridge

In snapshot-10 the band west of the West Washington windows has measured points in
`west_reach_1` and `west_reach_3`, and none in `west_reach_2` between them. That looked like a
ridge. To test it, I followed the line to the statue tip, the upper dome and the drum from every
fifth observer in each window. For each line I recorded two things:
- whether the bare DEM alone (terrain) blocks it;
- whether the 2024 surface blocks it, and where.

| Window | Sample observers | Line blocked by terrain (tip / upper dome / drum) | Line blocked by the surface (tip / upper dome / drum) |
|---|---|---|---|
| west_reach_1 | 576 | 3% / 3% / 5% | 97% / 99% / 100% |
| west_reach_2 | 742 | 7% / 9% / 15% | 100% / 100% / 100% |
| west_reach_3 | 643 | 1% / 2% / 3% | 100% / 100% / 100% |

**Terrain evidence.**
- Where the ground blocks a line, it does so close to the observer, 8–260 ft away, on ground at
  853–900 ft.
- `west_reach_2`'s 1,246 "not in view" points sit on the window's lowest ground, 848–855 ft
  against a window median of 859 ft. They are local low spots, not the far side of a ridge.
- Ground along the paths rises to 922–924 ft without blocking.

**Surface evidence.**
- The first surface obstruction on the tip line is a median 248–330 ft from the observer and
  73–80 ft above the ground. About half are within 300 ft.
- 51–68% of these obstructions are vegetation-like columns, meaning tree canopy in the leaf-off
  survey, treated as solid.

**Named hills.**
- The OpenStreetMap peaks nearest the lines are Bascom Hill (about 815922, 483064) and
  Observatory Hill (about 814690, 483362).
- Every sampled line passes at least 1,224 ft from Bascom Hill and at least 1,750 ft from
  Observatory Hill. Neither is on the path, so no named hill is assigned.

**Finding.** There is no ridge in this model. The gap at `west_reach_2` comes from surface
obstruction, mostly trees and buildings a few hundred feet away, plus a few local low spots.

The measured points in the other two windows sit in narrow open paths:
- `west_reach_3`: a diagonal strip at x 814,920–815,520, y 480,720–481,080, where only 3–28% of
  the first 2,000 ft has surface more than 10 ft above the ground. What makes the path open was
  not identified.
- `west_reach_1`: a cluster at x 817,440–817,800, y 481,080–481,440.

## 2. 1.5 ft vs 3 ft surface (bounded comparison)

**Why.** Outside the analysis area only the vendor's 3 ft maximum-surface-height raster (MSHR)
exists. Before using it, the question is how much a 3 ft surface changes the whole-dome
measurements against the 1.5 ft model.

**Design.**
- **Windows.** Seven verified windows, 700 to 7,500 ft from the dome.
- **Observers.** Each window's fixed 1-in-5 sample. The baseline is the verified sample run,
  reused unchanged. The observers and the 1.5 ft render lattice are the same in every variant.
  Only the surface outside the Capitol mask changes. The Capitol model, the DEM, the eye height
  and the render step are unchanged.
- **Variants:**
  - **3 ft max:** the 1.5 ft surface pooled 2×2 on the 3 ft lattice aligned to (814500, 486000),
    keeping each block's highest value. This is what a maximum-surface product keeps; it fills
    thin gaps.
  - **3 ft min:** the same pooling keeping the lowest value. It removes thin obstacles: poles,
    narrow trunks, fences, railings.
  - **Vendor 3 ft:** the delivered MSHR, gaps filled as in the corridor pilot. Only four windows
    have every vendor tile; the 92 fetched tiles follow US 151.
- **Matching.**
  - A variant can move the eye inside or outside the surface. Its points are compared only where
    both runs evaluate the observer ("matched").
  - Transitions into and out of eye-inside are reported separately.
  - "Change" is the variant minus the baseline, for the share of the dome group (statue to drum)
    visible.

| Window (distance) | Variant | Matched | Eye inside, base → variant | Mean change (share) | 90th pct of size of change | Lower / higher | Where base measured: n, mean change | Measured → blocked | Blocked → measured |
|---|---|---|---|---|---|---|---|---|---|
| square (0–700 ft) | vendor 3 ft | 589 | 485 → 562 | −0.026 | 0.119 | 32% / 8% | 327, −0.049 | 16 | 1 |
| east_washington | 3 ft max | 702 | 394 → 454 | −0.021 | 0.049 | 24% / 0% | 175, −0.085 | 20 | 0 |
| east_washington | 3 ft min | 762 | 394 → 344 | +0.036 | 0.097 | 0% / 30% | 179, +0.111 | 0 | 42 |
| east_main | vendor 3 ft | 454 | 647 → 701 | −0.005 | 0.016 | 13% / 2% | 63, −0.044 | 7 | 0 |
| east_main | 3 ft max | 446 | 647 → 710 | −0.007 | 0.020 | 15% / 0% | 62, −0.049 | 7 | 0 |
| state_street_east | vendor 3 ft | 300 | 554 → 582 | −0.004 | 0.018 | 14% / 5% | 52, −0.026 | 5 | 1 |
| state_street_east | 3 ft max | 294 | 554 → 590 | −0.008 | 0.020 | 18% / 0% | 52, −0.047 | 5 | 0 |
| west_wash_connector | vendor 3 ft | 278 | 399 → 424 | −0.024 | 0.055 | 26% / 3% | 72, −0.096 | 7 | 0 |
| west_wash_connector | 3 ft max | 274 | 399 → 428 | −0.032 | 0.064 | 29% / 0% | 72, −0.115 | 8 | 0 |
| shoreline_olin | 3 ft max | 900 | 228 → 256 | −0.021 | 0.027 | 72% / 0% | 649, −0.029 | 16 | 0 |
| shoreline_olin | 3 ft min | 928 | 228 → 172 | +0.047 | 0.103 | 0% / 73% | 650, +0.050 | 0 | 28 |
| west_wash_far | 3 ft max | 772 | 340 → 384 | −0.004 | 0.000 | 9% / 0% | 61, −0.052 | 15 | 0 |
| west_wash_far | 3 ft min | 816 | 340 → 278 | +0.012 | 0.013 | 0% / 15% | 62, +0.073 | 0 | 35 |
| west_reach_3 (~7,000 ft) | 3 ft max | 637 | 451 → 519 | −0.001 | 0.000 | 3% / 0% | 23, −0.020 | 6 | 0 |
| west_reach_3 | 3 ft min | 705 | 451 → 410 | +0.004 | 0.000 | 0% / 9% | 24, +0.018 | 0 | 32 |

**Per part.** Mean change in visible solid angle, relative to the baseline mean, with the share
of matched observers changed by more than 10%:

| Window | Variant | Statue | Lantern | Upper dome | Lower dome | Drum and colonnade | Wings and body |
|---|---|---|---|---|---|---|---|
| square | vendor 3 ft | −5% (4%) | −6% (6%) | −5% (12%) | −6% (16%) | −6% (18%) | −28% (58%) |
| east_washington | 3 ft max | −10% (5%) | −12% (6%) | −13% (9%) | −11% (8%) | −15% (9%) | −26% (13%) |
| east_washington | 3 ft min | +32% (10%) | +30% (11%) | +31% (14%) | +23% (12%) | +23% (10%) | +60% (20%) |
| west_wash_connector | vendor 3 ft | −6% (4%) | −7% (6%) | −12% (12%) | −11% (11%) | −13% (11%) | −30% (23%) |
| shoreline_olin | 3 ft max | −2% (3%) | −3% (4%) | −3% (6%) | −4% (8%) | −6% (14%) | −9% (9%) |
| shoreline_olin | 3 ft min | +4% (3%) | +5% (5%) | +7% (9%) | +12% (23%) | +12% (27%) | +29% (56%) |
| west_wash_far | 3 ft max | −15% (2%) | −19% (3%) | −27% (5%) | −35% (5%) | −39% (4%) | −50% (2%) |
| west_wash_far | 3 ft min | +76% (6%) | +92% (8%) | +98% (6%) | +104% (5%) | +99% (4%) | +113% (3%) |

The other rows are in `results.json`. At `west_reach_3`, relative changes are not meaningful
because the baseline visible area is close to zero.

### What this shows

- **A 3 ft surface hides more.** The vendor raster and 3 ft max behave alike:
  - same direction, similar size (east_main −0.005 vs −0.007; west_wash_connector −0.024 vs −0.032);
  - in every matched window, 13–32% of points lose dome and 0–8% gain;
  - where the dome was measured, the visible share drops by about 3–10 percentage points;
  - 1–3% of measured points become "blocked";
  - eye-inside rises by 5–16%, because a 3 ft max cell contains anything tall in its 2×2.
  - Both 3 ft surfaces are therefore biased toward "hidden".
- **When 3 ft is worse.**
  - It is consistently worse where a view passes through a narrow gap: between trees, between
    buildings, along a street.
  - Near the dome (square, connector, east_washington) the mean changes are largest. The drum
    and the Capitol's wings and body lose the most (−13% to −30%), because nearby low obstacles
    sit in front of them.
  - Far from the dome (west_wash_far, west_reach_3) the averages hardly move, because almost
    everything is blocked either way. The few measured points, though, depend on a few gaps. Their
    visible area falls 15–50%, and about 1 in 50 of all matched observers changes class.
  - The vendor raster sometimes shows *more* than the 1.5 ft model (2–8% of points; 1 blocked →
    measured in two windows). This is a processing difference, not a gain in accuracy.
- **Sensitivity to thin obstacles** is the spread between 3 ft max and 3 ft min. It is large
  everywhere:
  - in east_washington, the measured-point share ranges from −0.085 to +0.111;
  - removing thin obstacles turns 28–42 blocked sample points into measured points per window;
  - this is the same width of uncertainty the 1.5 ft model itself has for poles, trunks and
    railings, and the 3 ft max surface sits at the pessimistic end.
- **Cost.**
  - All variants render on the same 1.5 ft lattice, so render cost is the same by construction.
    Each variant took 3–10 s of wall time on 4 workers.
  - The per-observer seconds in `results.json` differ only because the baseline ran with more
    workers at the same time. Far from the dome they agree (0.063 vs 0.066 s, 0.084 vs 0.085 s).
  - A native 3 ft render would cross about half as many cells per ray. Its cost was not measured;
    "about half" is an estimate.
  - Storage and memory for the surface fall by 4×.

**Implication for outside the analysis area.**
- A layer built on the vendor 3 ft raster has to be its own model, labelled as coarser and
  pessimistic. It should not be stitched into the 1.5 ft layer as if it were the same model.
- A strip that overlaps the analysis area should be computed both ways, so the seam can be shown.
- No out-of-area run was started.

**Limits.**
- 1-in-5 samples only.
- Pooling stands in for a real 3 ft product. The vendor test covers only four windows near
  US 151.
- The 1.5 ft model is the reference here, not ground truth. Neither surface is checked in the field.

## 3. Run keys and the code

Every batch run writes `run.json` with its run key: the SHA-256 of a canonical JSON spec
(`run_key` in `src/landmark_batch.py`). The spec contains:
- `code_sha256`: the SHA-256 of each of the five files the measurement runs:
  - `src/landmark_extent.py`
  - `src/solid_column.py`
  - `src/terrain_los.py`
  - `src/landmark_batch.py`
  - `src/landmark_fast.py`
- `inputs`: path and SHA-256 of the DEM, the Slice 2 manifest, the hi / lo / raw / counts
  surfaces, the solid-column manifest, the tip-line layer and the OSM Capitol outline (plus the
  water mask when water is tagged);
- `model` settings;
- `window`: key, name, bounds, stride, resolution, water tag, grid shape and origin cell;
- `scenario`;
- `sample_every`, `cells`, `engine`, `batch_size` and `groups`.

A saved batch is reused only under the same key. Because the key hashes the code files' bytes,
it identifies the code exactly, whatever commit it came from.

The Git commit is stored beside the key in `run.json` (from `GIT_COMMIT`), not inside it. The
three snapshot-6 runs (`northwest_square`, `west_wash_north`, `west_wash_south`,
`full_shared-chords_w6_b16`) **did not record a Git commit**: the container wrapper did not pass
it. Their keys:

| Run | Run key | Created (UTC) |
|---|---|---|
| northwest_square | `26c8388d…9661` | 2026-12-24T03:02:15 |
| west_wash_north | `bba511b7…29ab` | 2026-12-24T03:04:18 |
| west_wash_south | `22b992c4…13ab` | 2026-12-24T03:06:08 |

All three carry the same code hashes: `landmark_extent` b53b2589…, `solid_column` f71253c2…,
`terrain_los` 513f27c9…, `landmark_batch` 79e717ea…, `landmark_fast` ce3818cf….

Hashing the five files at each commit on `main` gives the same values at 16 consecutive
commits:
- from `4ba629c`, which introduced the batch runner;
- through the snapshot-11 publication `0cfb0ea`.

So any of those commits reproduces the runs. The key cannot say which one was checked out; only a
recorded commit could. Later runs record it.
