# Incremental landmark-extent snapshots (#13)

The landmark-extent measurements (`docs/landmark-batch.md`) are published, when approved, as
experimental snapshots: each snapshot adds verified regions to the previous one and reuses
their measurements unchanged. Nothing here is approved for publication; the release path is
verified locally (and with synthetic data in the tests) under the #8 gate.

## Fixed observer lattice

| Unit | Definition | Size |
|---|---|---|
| native cell (R, C) | R = floor((486000 - y) / 1.5), C = floor((x - 814500) / 1.5), EPSG:7599 US ft | 1.5 ft |
| block (BR, BC) | (R // 4, C // 4) | 6 ft |
| grid tile `r{TR}c{TC}` | (BR // 64, BC // 64) | 384 ft |

The IDs are fixed for ever and extend past the study area. A batch window with the 4-cell
stride puts at most one observer in each block, at a fixed offset (its phase); the block takes
that observer's measurement. The four existing windows have phases square (1, 0),
east_washington (3, 0), west_washington (2, 2) and shoreline_olin (1, 1); new windows should
start on a block corner (phase 0, 0), as state_street does. Two regions may not share a block;
the build refuses an overlap.

## Workflow

```sh
scripts/in-container.sh python -I src/landmark_snapshot.py build --snapshot snapshot-2
scripts/in-container.sh python -I src/landmark_snapshot.py package --snapshot snapshot-2 \
    --base-archive <approved atlas zip> --base-sha256 <its pinned digest> --base-tag atlas-v2 \
    --out data/derived/landmark_extent/release_candidates/snapshot-2
scripts/in-container.sh python -I src/release_bundle.py build \
    --archive .../snapshot-2/capitol-atlas.zip --sha256 <printed digest> --out .../site-2
```

1. **Ingest** (`ingest`, run by `build`): one complete batch run becomes a region. It needs a
   recorded comparison with the serial reference in the window's `comparisons.jsonl`. Its
   measurements are written per grid tile to `store/cells/<region>/<tile>.npz`: status,
   water tag, tip class and all eight part groups' reference and visible solid angles. Each file
   has a content hash, recorded in `store/regions/<region>.json` with the run key, the
   observers' SHA-256, the model, scenario, phase, spacing and render step. A region whose
   source is unchanged is reused, not rewritten.
2. **Build**: the snapshot's spec in `config/landmark_snapshots.toml` lists its regions. Every
   cell file is checked against its hash. The blocks are assembled over the analysis area,
   which has 3,515,625 blocks. The build writes display tiles at z12–18, a water-tag
   overlay, the coverage manifest and per-layer metadata to `snapshots/<id>/`. Display tiles
   are cached by the hash of their palette and pixel classes. Snapshots are immutable: a change
   needs a new ID. The renderer is never imported; `snapshot.json` records this.
3. **Package**: the base atlas archive must match its pinned digest. Every base file must match
   the base inventory and is copied byte for byte, including its data notice. A snapshot
   file may not replace a base file. The archive is the deterministic zip of
   `prepare_release.py`, under profile `combined-exact-landmark`.
4. **Verify**: `release_bundle.py build` checks the archive digest, the exact inventory
   (`files_for`: three atlas layers, three landmark layers with full zoom sets, the coverage
   manifest and the water overlay), each file's hash, the legends against `web/layers.json`,
   and the coverage manifest's synthetic flag. Synthetic candidates are refused unless
   `--allow-synthetic` is given locally. `pages` never passes that option.

## Display

Three experimental layers are drawn, so the score is never shown alone:

| Layer | Value | Bins |
|---|---|---|
| `landmark-score` | 100 (w x fraction + (1 - w)(1 - exp(-deg2 / 5))), w = 0.60 | under 25, 25–50, 50–75, 75+ |
| `landmark-dome-fraction` | visible fraction of the dome group (statue to drum) | 1–25%, 25–50%, 50–90%, 90%+ |
| `landmark-apparent-size` | visible dome group, square degrees | under 0.5, 0.5–2, 2–10, 10+ |

All three layers share the other classes:

- **Blocked** (purple) is the pre-registered "hidden": under 1% of the outline visible, or
  fewer than 3 rays.
- **Not in view** (dark plum): the ground or the Capitol's own body hides the whole dome group.
- **Inside** (teal): the eye is inside the surveyed surface or the Capitol outline.
- **Unknown** (stone): the solid-column layer's tip line is unknown there.
- **Pending** (light grey wash) is inside the analysis area but not computed.
- **Outside the analysis area** is the viewer's existing veil.

No class uses stripes (#12). Observers on water are computed and drawn like any other: buildings
on the shore shadow parts of the lake. The `landmark-water` overlay outlines them as a tag.

The coverage manifest (`data/landmark-coverage.json`, public in a release) records:

- the lattice;
- each region's bounds, phase, block counts by status, water blocks, run key, observers'
  SHA-256, verification evidence and per-tile content hashes;
- the model, scenario and scoring (displayed weight 0.60; reviewed weights 0.25, 0.60 and
  0.85; size scale 5 deg2);
- the resolution: 6 ft observers, 2 ft render step at the dome axis, pixel-centre display
  sampling that is exact from z16;
- totals and the change from the previous snapshot.

Raw solid angles stay in the local store.

## Snapshots built (2026-12-23)

| Snapshot | Regions | Blocks covered | Pending | Archive SHA-256 |
|---|---|---|---|---|
| snapshot-1 | square, east_washington, west_washington, shoreline_olin | 111,556 (3.17%) | 3,404,069 | `9f259a47…3030` |
| snapshot-2 | + state_street | 139,445 (3.97%) | 3,376,180 | `f4116446…a8c` |
| snapshot-3 | + state_street_east, north_square, king_street | 216,432 (6.16%) | 3,299,193 | `284c4982…7eef` |
| snapshot-4 | + east_main, south_square, east_wash_inner, mendota_shore | 322,811 (9.18%) | 3,192,814 | `cfbc94d8…b378` |
| snapshot-5 | + west_wash_connector, east_wash_outer | 366,040 (10.41%) | 3,149,585 | `f426c0b1…c580` (with strip-1) |
| snapshot-6 | + northwest_square, west_wash_north, west_wash_south | 430,074 (12.23%) | 3,085,551 | `81f07b0c…8fd3` (with strip-1) |
| snapshot-7 | + east_wash_north, east_wash_south | 466,434 (13.27%) | 3,049,191 | `8ba6948f…fd14` (with strip-1) |
| snapshot-8 | + east_wash_outer_west, east_wash_outer_east | 520,542 (14.81%) | 2,995,083 | `13a2b278…2d91` (with strip-1) |
| snapshot-9 | + west_wash_far, west_wash_far_north, west_wash_far_south | 604,209 (17.19%) | 2,911,416 | `efa40cda…7a24` (with strip-1) |
| snapshot-10 | + west_reach_1, west_reach_2, west_reach_3 | 687,876 (19.57%) | 2,827,749 | `cbe7bf21…8d06` (with strip-1) |
| snapshot-11 | + west_notch, south_lakefront | 736,807 (20.96%) | 2,778,818 | `7bc58d3a…a754` (with strip-1) |
| snapshot-12 | + bay_northeast, bay_ne_corner, bay_north_shore | 815,130 (23.19%) | 2,700,495 | `774a50f2…57ce` (with strip-1) |
| snapshot-13 | + bay_east_link, bay_southeast, bay_south_shore, bay_south_shore_west, bay_southwest, bay_west_shore | 1,003,297 (28.54%) | 2,512,328 | `96306fb0…ce67` (with strip-1, wide-3, dome-2) |

Block status in snapshot-2:

| Status | Blocks |
|---|---|
| measured | 29,800 |
| blocked | 52,347 |
| not in view | 1,269 |
| inside | 55,534 |
| unknown | 495 |
| water (measured) | 14,306 |

Each candidate holds 6,718 files and about 13 MB. Both candidates pass `release_bundle.py
build`. All 2,551 atlas-v2 files are byte-identical in both sites. Repackaging snapshot-1
reproduces its SHA-256.

The incremental proof is recorded in `snapshots/incremental_proof.json`:

- snapshot-2 adds one region, State Street: 27,889 blocks, 1.0 million ft².
- The four earlier regions were reused from the store. Their run keys, observers' SHA-256 and
  every cell-file hash are identical to snapshot-1's.
- The renderer was not imported.
- Of 4,161 display tiles, 4,095 are byte-identical. All 66 that changed overlap the State
  Street window.
- The water overlay is identical.

To add a region:

1. Run it with `landmark_batch.py` on the lattice.
2. Compare a sample with `--windows-reference`.
3. Append it to a new snapshot entry and build.

## The score, in brief

`score = 100 × (0.60 × share + 0.40 × (1 − e^(−size / 5)))`

- **Share** is the dome group's visible solid angle divided by the solid angle of its outline
  against the bare ground and the Capitol alone.
- **Size** is the visible solid angle in square degrees.
- The 0.60 weight applies to the share and 0.40 to the size term. 0.60 is the middle of the
  three reviewed weights; neither it nor the 5 deg² scale is calibrated against observations.
- The score measures visible geometry only, not recognisability or aesthetic quality.
- Every 1.5 ft cell is a solid column to the highest April 2024 (leaf-off) return.

Weight sensitivity in snapshot 2's 29,800 measured points:

- 45% change colour band between w = 0.25 and 0.60, and 28% between 0.60 and 0.85.
- The median point moves 22 points between 0.25 and 0.85.
- Ranks within a window barely change.
- 10% score 100 at every weight.

The viewer draws the share, size and score as a separate "Experimental preview" group, with the
two measurements first and the score last.

## Review copy (local only)

`src/landmark_review_page.py` copies a verified staged site and adds `review.html`. The page holds
the score explanation, examples linked into the map (`&pin=`), sensitivity, coverage classes, the
proposed legend wording, the US 151 pilot's points and the strip benchmark. The copy is for review
on a phone over the local network and is never packaged.

The current candidate is snapshot-2 repackaged with the revised wording,
`release_candidates/snapshot-2-r2/` (SHA-256 `08f07797…e58f`). Its measurements and tiles are
byte-identical to the first snapshot-2 package; only the viewer code and legend wording differ.
A package now also checks that every colour drawn in a layer's tiles is one of its legend's colours.

## Snapshot-3 (published as atlas-v2-landmark-2)

Three windows on the lattice at phase (0, 0), placed so that their blocks touch but do not
overlap the earlier regions (block bounds in `config/landmark_batch.toml`):

| Window | Evaluated | Eye inside | Wall, 12 workers |
|---|---|---|---|
| state_street_east (762 ft wide, closing the gap to the Square) | 7,652 | 13,557 | 46 s |
| north_square | 12,954 | 14,935 | 79 s |
| king_street | 14,726 | 13,163 | 100 s |

- Each window's 1-in-5 sample is bit-identical to `run_windows`.
- Peak resident memory: largest worker 107–140 MB, parent 148–185 MB per window, so at most
  about 1.9 GB for 12 workers (an upper bound: RSS counts shared pages in every process). Swap
  on the host did not grow.
- The build reused the five earlier regions, did not import the renderer and took 18 s.
- The proof is in `snapshots/incremental_proof_snapshot-3.json`: 3,942 of 4,161 tiles are
  byte-identical, all 219 changed tiles overlap the new windows, and the water overlay is
  identical.

Block status in snapshot-3: measured 34,402; blocked 82,541; not in view 1,612; inside 97,189;
unknown 688; water (measured) 14,306.

`package` now also refuses a bundle when the viewer's experimental group note does not state the
snapshot's window count and share ("eight small windows only (about 6% of the analysis area)").
Update that note in `web/layers.json` with each new snapshot.

## Snapshot-4 (published as atlas-v2-landmark-3)

| Window | Evaluated | On water | Eye inside | Wall, 12 workers |
|---|---|---|---|---|
| east_main | 12,147 | 0 | 15,742 | 74 s |
| south_square | 13,147 | 0 | 14,742 | 81 s |
| east_wash_inner (816 ft wide, up to the East Washington window) | 12,788 | — | 9,924 | 81 s |
| mendota_shore | 17,419 | 3,773 | 10,470 | 125 s |

- Each window's 1-in-5 sample is bit-identical to `run_windows`, including 164 lake points.
- Peak resident memory: largest worker 117–144 MB, parent 159–185 MB per window (at most about
  1.9 GB for 12 workers). Swap on the host did not grow.
- The build reused the eight earlier regions and did not import the renderer.
- The proof is in `snapshots/incremental_proof_snapshot-4.json`: 3,906 of 4,161 tiles are
  byte-identical and all 255 changed tiles overlap the new windows. The water overlay changes
  because the Mendota window adds lake points.

Block status in snapshot-4: measured 41,797; blocked 129,717; not in view 2,331; inside 148,067;
unknown 899; water (measured) 18,088.

## Snapshot-5 (published as atlas-v2-landmark-5)

Two connectors, chosen to join the Washington Avenue windows rather than to fill area:

| Window | Size | Evaluated | Eye inside | Wall, 12 workers | Largest worker |
|---|---|---|---|---|---|
| west_wash_connector (Square to the West Washington window) | 810 × 756 ft | 7,415 | 9,595 | 46 s | 123 MB |
| east_wash_outer (East Washington window to the north edge) | 1,000 × 942 ft | 14,522 | 11,697 | 155 s | 350 MB |

- Both 1-in-5 samples are bit-identical to `run_windows`. Swap on the host did not grow.
- A window far from the dome reads a longer raster span (the window joined with the Capitol), so
  its workers hold more memory: run such windows with fewer workers.
- The proof is in `snapshots/incremental_proof_snapshot-5.json`: 4,002 of 4,161 tiles are
  byte-identical, all 159 changed tiles overlap the new windows, and the water overlay is
  identical.

Block status in snapshot-5: measured 46,800; blocked 146,184; not in view 2,569; inside 169,359;
unknown 1,128; water (measured) 18,088.

## Snapshot-6 (published as atlas-v2-landmark-6)

Three windows chosen so that existing windows no longer meet only at a corner: the last corner of the
ring around the Square, and both flanks of West Washington Avenue.

| Window | Size | Evaluated | Eye inside | Wall, 6 workers | Largest process |
|---|---|---|---|---|---|
| northwest_square (Wisconsin Avenue, North Carroll Street) | 762 × 966 ft | 11,086 | 9,361 | 80 s | 186 MB |
| west_wash_north (State Street to the West Washington window) | 1,002 × 756 ft | 9,781 | 11,261 | 81 s | 208 MB |
| west_wash_south (West Washington window to South Square) | 810 × 1,002 ft | 9,274 | 13,271 | 78 s | 208 MB |

- All three 1-in-5 samples are bit-identical to `run_windows`. None of the windows contains lake cells.
- Total PSS over the parent and all workers peaked at 503 MB. Swap on the host did not grow.
- The proof is in `snapshots/incremental_proof_snapshot-6.json`: 3,969 of 4,161 tiles are
  byte-identical, all 192 changed tiles overlap the new windows, and the water overlay is
  identical.
- The three runs' `run.json` record no Git commit: the container wrapper did not pass
  `GIT_COMMIT`. Their run keys carry the code hashes, which identify the code exactly.

Block status in snapshot-6: measured 49,068; blocked 173,913; not in view 2,595; inside 203,252;
unknown 1,246; water (measured) 18,088.

## Snapshot-7 (published as atlas-v2-landmark-7)

The two inner flanks of East Washington Avenue, where `east_wash_inner` and the East Washington
window met only at a corner. The avenue is now covered continuously from the Square to the East
Washington window.

| Window | Size | Evaluated | Eye inside | Wall, 6 workers | Largest process |
|---|---|---|---|---|---|
| east_wash_north (Mendota shore window to the East Washington window) | 816 × 720 ft | 7,763 | 8,557 | 66 s | 204 MB |
| east_wash_south (East Main to the East Washington window) | 1,002 × 720 ft | 10,569 | 9,471 | 89 s | 204 MB |

- Both 1-in-5 samples are bit-identical to `run_windows`.
- Total PSS over the parent and all workers peaked at 500 MB. Swap on the host did not grow.
- The proof is in `snapshots/incremental_proof_snapshot-7.json`: 4,050 of 4,161 tiles are
  byte-identical, and all 111 changed tiles overlap the new windows.
- The water overlay gains one block. It is an eye-inside observer on a lake-mask cell in
  `east_wash_north`; the overlay outlines every covered lake-mask block, evaluated or not.

Block status in snapshot-7: measured 49,652; blocked 191,560; not in view 2,679; inside 221,280;
unknown 1,263; water-tagged 18,089.

## Snapshot-8 (published as atlas-v2-landmark-8)

The two outer flanks of East Washington Avenue, where the East Washington window and
`east_wash_outer` met only at a corner. The avenue is now covered continuously from the Square to
the analysis area's north edge, where the strip overlay continues.

| Window | Size | Evaluated | Eye inside | Wall, 4 workers | Largest process |
|---|---|---|---|---|---|
| east_wash_outer_west (toward Tenney Park, to the north edge) | 1,002 × 942 ft | 12,639 (1 on water) | 13,580 | 193 s | 320 MB |
| east_wash_outer_east | 1,002 × 1,002 ft | 18,821 | 9,068 | 281 s | 320 MB |

- Both 1-in-5 samples are bit-identical to `run_windows`.
- These windows are 3,000–4,500 ft from the dome, so they ran at 4 workers. Total PSS over the parent
  and all workers peaked at 557 MB, and no pages were swapped out.
- The proof is in `snapshots/incremental_proof_snapshot-8.json`: 4,041 of 4,161 tiles are
  byte-identical, and all 120 changed tiles overlap the new windows. The water overlay gains five
  lake-mask blocks in `east_wash_outer_west`.

Block status in snapshot-8: measured 53,815; blocked 218,580; not in view 2,694; inside 243,928;
unknown 1,525; water-tagged 18,094.

## Snapshot-9 (published as atlas-v2-landmark-9)

West Washington Avenue one window beyond the West Washington window, with both flanks, so the
avenue is a continuous band like East Washington.

| Window | Size | Evaluated | Eye inside | Wall, 4 workers | Largest process |
|---|---|---|---|---|---|
| west_wash_far (on the avenue, ~3,300–4,800 ft) | 1,002 × 1,002 ft | 20,051 | 7,838 | 329 s | 403 MB |
| west_wash_far_north (west of the West Washington window) | 1,002 × 1,002 ft | 15,284 | 12,605 | 225 s | 403 MB |
| west_wash_far_south (south of the West Washington window) | 1,002 × 1,002 ft | 14,936 | 12,953 | 228 s | 403 MB |

- All three 1-in-5 samples are bit-identical to `run_windows`. No lake cells.
- Total PSS over the parent and all workers peaked at 617 MB, and no pages were swapped out.
- The proof is in `snapshots/incremental_proof_snapshot-9.json`: 3,966 of 4,161 tiles are
  byte-identical, all 195 changed tiles overlap the new windows, and the water overlay is
  identical.

Block status in snapshot-9: measured 56,340; blocked 266,097; not in view 2,761; inside 277,324;
unknown 1,687; water-tagged 18,094.

## Snapshot-10 (published as atlas-v2-landmark-10)

A band on the West Washington windows' rows (y 480612–481614), west toward the analysis area's
west edge, ending 348 ft from it.

| Window | x | Evaluated | Eye inside | Wall, 4 workers | Largest process |
|---|---|---|---|---|---|
| west_reach_1 (~4,300–5,500 ft) | 816852–817854 | 13,957 (1 on water) | 13,932 | 249 s | 464 MB |
| west_reach_2 (~5,300–6,500 ft) | 815850–816852 | 17,522 | 10,367 | 343 s | 464 MB |
| west_reach_3 (~6,300–7,500 ft) | 814848–815850 | 16,318 | 11,571 | 348 s | 464 MB |

- All three 1-in-5 samples are bit-identical to `run_windows`.
- `west_reach_2` has no measured point: every evaluated observer is blocked (16,275) or has the
  whole dome group hidden by the ground (1,246). `west_reach_3` has 541 measured points again.
- Total PSS over the parent and all workers peaked at 757 MB, and no pages were swapped out.
  Throughput falls with distance: 57, 52 and 47 observers/s.
- The proof is in `snapshots/incremental_proof_snapshot-10.json`: 3,954 of 4,161 tiles are
  byte-identical, and all 207 changed tiles overlap the new windows. The water overlay gains one
  block.

Block status in snapshot-10: measured 57,288; blocked 311,208; not in view 4,418; inside 313,194;
unknown 1,768; water-tagged 18,095.

## Snapshot-11 (published as atlas-v2-landmark-11)

The notch between the west band and `west_wash_north`, and the first window south of the
Square, on the Lake Monona shore.

| Window | Bounds (x, y) | Evaluated | Eye inside | Wall | Workers |
|---|---|---|---|---|---|
| west_notch | 817854–818856, 481614–482370 | 10,698 | 10,344 | 147 s | 4 |
| south_lakefront (lake tagged) | 820668–821670, 480330–481332 | 19,805 (6,221 on water) | 8,084 | 160 s | 6 |

- Both 1-in-5 samples are bit-identical to `run_windows`.
- `west_notch`: measured 7, blocked 10,659, not in view 27.
- `south_lakefront`: measured 2,491, blocked 16,827, not in view 444, unknown 43.
- Why `south_lakefront`: it is the lakefront directly below the Square (Law Park, John Nolen
  Drive and the shore), it touches `south_square`, and both the Monona Bay shore route and the
  route toward Olin start there. On the published atlas tip line it had the most clear land and
  water of the windows that connect to existing coverage. The clearest land on the bay
  (the causeway, the south-west and east shores) does not connect yet.
- Total PSS over the parent and all workers peaked at 487 MB, and no pages were swapped out.
- The proof is in `snapshots/incremental_proof_snapshot-11.json`: 3,984 of 4,161 tiles are
  byte-identical, and all 177 changed tiles overlap the new windows. The water overlay gains
  6,321 blocks.
- The lake outline's legend and note were reworded: an outline marks a lake point and nothing
  more. Of the 24,416 outlined points, 15,590 are measured, 8,341 blocked, 50 not in view,
  401 eye inside (not computed) and 34 unknown.

Block status in snapshot-11: measured 59,786; blocked 338,694; not in view 4,889; inside 331,622;
unknown 1,816; water-tagged 24,416.

## Snapshot-12 (published as atlas-v2-landmark-12)

Three connected windows on the north-east and north shores of Monona Bay, lake cells rendered
and tagged. `bay_northeast` links `south_lakefront` to `bay_ne_corner`; `bay_north_shore` also
touches `west_wash_far_south`.

**Selection.** Five candidate windows next to existing coverage were screened on the published
statue-tip atlas. The atlas was a screening signal only. The test was clear-tip shore land
(within 150 ft of the bay) more than 60 ft from John Nolen Drive:

| Candidate | Clear shore land | Decision |
|---|---|---|
| bay_ne_corner | 843 | selected |
| bay_north_shore | 386 (plus 21 in Brittingham Park) | selected |
| bay_northeast | 44 | selected as the only valid link from south_lakefront |
| south of south_lakefront | 157 | not selected: mostly lake and the causeway, and it overlaps bay_ne_corner |
| west Brittingham | 0 | not selected |

| Window | Bounds (x, y) | Evaluated (on water) | Eye inside | Measured | Wall, 4 workers |
|---|---|---|---|---|---|
| bay_northeast | 819858–820668, 479610–480612 | 14,433 (2,615) | 8,112 | 263 | 204 s |
| bay_ne_corner | 819858–820860, 478608–479610 | 26,908 (20,505) | 981 | 21,847 | 415 s |
| bay_north_shore | 818856–819858, 478608–479610 | 18,739 (3,902) | 9,150 | 1,657 | 332 s |

**What it adds.** 23,767 measured points:
- 19,409 on the water and 2,647 within 60 ft of John Nolen Drive. These are not places to stop.
- 1,711 on other land:
  - `bay_ne_corner`, 1,009 points, 744 of them the shore strip 60–150 ft from the drive. These
    shore points have a median of 59% of the dome's outline visible (none at 90% or more) and
    about 1.9 deg².
  - `bay_north_shore`, 672 points, 203 of them beside North Shore Drive and 23 in Brittingham
    Park. Median share 11–16%, about 0.3–0.5 deg².
  - `bay_northeast`, 30 points.

**Screening against the result.** Of the clear-tip land the atlas showed away from the highway,
891 of 990 points (bay_ne_corner) and 438 of 685 (bay_north_shore) are measured. The atlas
under-counts, too: 90 and 206 measured land points had a blocked tip line there, because only
lower parts of the dome are visible from them.

**Checks.**
- All three 1-in-5 samples are bit-identical to `run_windows`.
- Total PSS over the parent and all workers peaked at 622 MB, and no pages were swapped out.
- The proof is in `snapshots/incremental_proof_snapshot-12.json`: 4,023 of 4,161 tiles are
  byte-identical, all 138 changed tiles overlap the new windows, and the water overlay gains
  28,100 blocks.
- `NUMBER_WORDS` now runs to forty, for the coverage note.

Block status in snapshot-12: measured 83,553; blocked 374,643; not in view 5,131; inside 349,865;
unknown 1,938; water-tagged 52,516.

## Snapshot-13 (published as atlas-v2-landmark-16)

Six connected windows along the south and west shores of Monona Bay, lake cells rendered and
tagged. They are the first regions computed with the `compiled-scan` engine
(`docs/landmark-scan.md`); the 32 earlier regions are reused unchanged.

**Selection.** An unpublished 18 ft probe of the land south of the existing coverage measured 542 of
1,263 evaluated land points (43%) along this shore, with a median of 71% of the dome's outline
visible. Olin Park had 298 of 3,349 (9%), South Park Street 30 of 2,094 (1.4%). `bay_east_link` is
on the bay's *east* shore: it joins `bay_ne_corner` to the south shore over land and shore rather
than through an open-water window.

| Window | Bounds (x, y) | Evaluated (on water) | Eye inside | Measured | Render, 4 workers |
|---|---|---|---|---|---|
| bay_east_link | 819858–820362, 477606–478608 | 13,981 (11,327) | 47 | 13,681 | 16 s |
| bay_southeast | 819858–820362, 476106–477606 | 15,987 (10,675) | 5,013 | 11,113 | 17 s |
| bay_south_shore | 818856–819858, 476106–477606 | 38,019 (33,568) | 3,731 | 35,068 | 42 s |
| bay_south_shore_west | 817854–818856, 476106–477606 | 37,241 (32,534) | 4,509 | 33,520 | 37 s |
| bay_southwest | 816852–817854, 476106–477606 | 33,479 (18,981) | 8,271 | 20,946 | 30 s |
| bay_west_shore | 816852–817854, 477606–478608 | 24,713 (20,999) | 3,176 | 17,458 | 21 s |

**What it adds.** 131,786 measured points, most of them lake:
- 123,500 on the water (median share 0.60). The lake outline marks them; they are not places to stand.
- 734 on land within 60 ft of John Nolen Drive. These are not places to stop.
- 7,552 on other land: median share 0.71, about 0.66 deg² of dome, 84% at 50% or more, none at 90%.
  - Within 40 ft of South Shore Drive: 2,058 points, median 0.63. West Shore Drive: 1,235, median 0.71.
  - In OpenStreetMap's South & West Shore Park outline: 2,421, median 0.70. Bernie's Beach Park: 398, median 0.74.
  - These groups overlap. Names only locate the points.

A measured point is a model result for a 5.25 ft eye over the April 2024 leaf-off survey. It does
not establish public access, safety or an actual visible view. Nothing has been visited.

**Checks.**
- All six 1-in-5 samples are bit-identical to `run_windows`.
- The whole of `bay_east_link` (14,028 points) was also run with the reference engine: every stored
  field is identical (348 s against 16 s, both at 4 workers). The other five windows were checked by
  sample, not in full.
- The batch, with samples, serial references and comparisons, took 16 min 21 s. The six full renders
  took 162 s of it.
- Total PSS over the parent and all workers peaked at 890 MB. No pages were swapped out.
- The proof is in `snapshots/incremental_proof_snapshot-13.json`: 3,810 of 4,161 tiles are
  byte-identical; every changed pixel in the other 351 is in a new block; all earlier blocks have
  the same values; the water overlay gains 128,837 blocks, all in the new windows.
- GitHub's CI has no C compiler, so it skips the compiled engine's tests. They were run locally in
  the image built from `Containerfile.scan`.

Block status in snapshot-13: measured 215,339; blocked 406,093; not in view 5,131; inside 374,612;
unknown 2,122; water-tagged 181,142.
