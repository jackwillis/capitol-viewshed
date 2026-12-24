# US 151 / Sun Prairie corridor pilot (#13)

This is a desk model, not fieldwork. The pilot tests narrow lines of sight from points along and
beside US 151, north-east of the Capitol, with the unchanged exact line kernel
(`solid_column.exact_line`). No place has been visited. Road and bridge points are model sample
locations on or over traffic lanes; no point is a recommended, accessible or safe place to stop or
stand. Every conclusion below is about these points, this survey and these assumptions. Complete
data coverage means the inputs were present along every line, not that every real obstruction is
represented correctly: vehicles, signs and trees at the survey moment, leaves, and changes since
April 2024 all differ from any visit. The walk is out of scope.

The planned and used (snapped) position of every point, its kind (road centre line, beside the
road, bridge deck, ground under a bridge) and its answers are in
`data/derived/corridor_us151/results.json` and, for review, in the local review copy
(`src/landmark_review_page.py`: `review-corridor-points.csv` and the map in `review.html`).

```sh
scripts/in-container.sh python -I src/corridor_pilot.py plan    # stations, offsets, bridges, tiles
scripts/in-container.sh python -I src/corridor_pilot.py fetch   # DEM, MSHR, LAZ tiles (MD5 ETag checked)
scripts/in-container.sh python -I src/corridor_pilot.py run     # lines, checks, results.{json,md}
```

Outputs, all gitignored under #8:

- `data/raw_corridor/`: the OSM extract and its query, plus 92 DEM, 92 MSHR and 8 LAZ tiles
  (2.2 GB).
- `data/derived/corridor_us151/`: `plan.json`, `fetch.json`, `results.json` and
  `results.md`.

## Observers

The observers come from the OSM ways with `ref` US 151, Overpass base 2026-12-23T21:54Z. The
pilot keeps 185 ways north-east of the dome and drops the south-west leg.

- **Stations.** One every 1,000 ft of straight-line distance from the dome axis, from 3,000 to
  64,000 ft: 62 stations. Link roads are not used.
- **Offsets.** Five observers per station: on the road and 500 and 1,000 ft to each side,
  perpendicular to the local road direction. A planned point inside the surveyed surface (a
  roof, canopy or vehicle) moves to the nearest 1.5 ft cell within 60 ft whose "gaps filled"
  surface is no more than the eye height above the ground. 95 points moved, at most 42 ft;
  the distance is recorded.
- **Elevated roads.** The DEM is bare earth with bridges removed, but embankments and
  interchange fills are in it, so most raised road is already modelled. For each of the 18 ways
  tagged `bridge=yes`, there are two observers at the way's midpoint:
  - a deck observer, with the eye 5.25 ft above the median LiDAR bridge-deck return (class 17)
    within 6 ft. Every deck had 107 to 199 such returns, with a spread of at most 0.53 ft;
  - a ground observer under the deck.

There are 346 observers in all. Each is tested against two targets:

- the **statue tip**, the map's baseline target, on the capped surface;
- the **upper dome** at 1140 ft, at the point 0.75 ft outside the dome on the observer's own
  bearing. This is the landmark experiment's facing sample, with the statue restored.

## Models and coverage

- **Terrain.** The 1.5 ft bare-earth DEM tiles serve as both top and ground. Every tile that
  every line crosses was planned (sampled every 100 ft, ±40 ft) and fetched; all 92 are in the
  delivery index. Verification:
  - All 692 terrain lines have complete elevation data: no nodata cell and no missing tile on
    any line.
  - Inside the study area, the four DEM tiles are bit-identical to the Slice 1 DEM.
- **Surveyed surface, inside the study area.** The Slice 2 1.5 ft surfaces in their two gap
  scenarios, exactly as the published solid-column layer uses them.
- **Surveyed surface, outside the study area.** The vendor's 3 ft maximum-surface-height raster
  (MSHR), with each 3 ft cell read as four 1.5 ft cells. Gaps get the same two scenarios at
  3 ft:
  - "gaps filled": the highest return within 20 cells (60 ft), with a halo from neighbouring
    tiles;
  - "gaps empty": the DEM.

  Water gaps take the water level; the surface is never below the 3 ft ground maximum. An
  answer that differs between the scenarios is unknown. So is a clear line that crosses a
  missing surface tile; none occurred. All 92 MSHR tiles exist.
- **Eye inside** follows the solid-column rule: the observer's own surface cell is more than the
  eye height above the ground.

Checks, recorded in `results.json` under `summary.checks`:

1. All 11 observers inside the study area agree with the published solid-column layer's class
   at their cell.
2. All 692 surface lines were re-run with the 3 ft MSHR inside the study area too (the Capitol's
   own ±120 ft kept from Slice 2). Every answer is the same as with Slice 2. For these lines, the
   3 ft vendor surface stands in for the 1.5 ft one; both describe the same survey.
3. Mosaic gathering equals a dense grid, and the kernel gives identical answers on both
   (`tests/test_corridor_run.py`).

The run takes 58 s, including the re-run for check 2.

## Results

| Target | Terrain only | Surveyed surface |
|---|---|---|
| statue tip | 241 visible, 105 blocked | 12 visible, 314 blocked, 20 eye inside (18 under bridge decks) |
| upper dome, 1140 ft | 220 visible, 126 blocked | 11 visible, 315 blocked, 20 eye inside |

No surface answer was unknown: the two gap scenarios agreed on every line.

**Where the modelled sightline opens and closes.** These are the centre-line results, at
1,000 ft stations, so each opening is a sample, not an extent.

- **Terrain.** Open at almost every station to 41,000 ft. It closes at 17,000 ft (a dip), at
  42,000–46,000 ft (a rise between the observer and the city), and at 53,000, 61,000 and
  63,000 ft. The offsets close more often, mainly at 22,000–25,000, 31,000–38,000 and
  41,000–49,000 ft.
- **Surveyed surface.** East Washington Avenue's axis is open to both targets at 3,000–7,000 ft
  and at 9,000 ft. Beyond that, single stations open at 13,000, 27,000 and 30,000 ft (tip; dome
  at 30,000 only), and one point 1,000 ft off the road at 37,000 ft. The deck of bridge way
  38196963 at 8,183 ft is open to both targets; the parallel deck 304157706 is blocked. No
  station beyond 37,000 ft is open in the surface model, though the terrain is open at most of
  them. The 3,000–7,000 ft run is the published layer's East Washington axis.
- **What closes the surface lines.** The nearest blocking column, seen from the observer
  (statue tip, "gaps empty"):

  | Distance from observer | Lines |
  |---|---|
  | under 50 ft | 153 |
  | 50–150 ft | 54 |
  | 150–500 ft | 61 |
  | 500–2,000 ft | 31 |
  | 2,000 ft or more | 15 |

  Most blocked lines are closed by something near the observer: a vehicle, sign, pole, tree or
  building in the April 2024 survey. Every open point has blocked neighbours 1,000 ft along or
  500 ft across, most of them blocked within 350 ft (`results.md`, "Open points and their
  neighbours"). In the model, the open answers are narrow gaps between recorded objects along a
  road aligned with the Capitol. They depend on a few feet of position and on what stood there on
  the survey days, and they are not broad viewsheds.

## What this implies for the next computation

1. **Compute dense strips, not more stations.** The surface answer flips between adjacent
   1,000 ft stations, and most blocks are local. The useful next step is a strip on the
   6 ft lattice along East Washington Avenue's axis, from the study-area edge (about 4,000 ft)
   to 31,000 ft and 200 ft wide (196,640 lattice points). The benchmark below estimates about 4
   minutes with 12 workers.
2. **Run landmark-extent windows only where a strip shows open runs.** Candidates for
   computation (not places to visit) are near 13,000 ft, 27,000 ft, 30,000 ft and the deck at
   8,183 ft. These are far from the Capitol, so
   the apparent size is small (the size term will not saturate). They need the Slice 2
   surfaces extended beyond the study area, or a render path over the 3 ft MSHR, before
   `landmark_batch.py` can run there.
3. **Do not compute beyond about 40,000 ft yet**, toward Sun Prairie proper. The terrain is open
   at many stations, but no sampled surface line is. A strip there is likely to be mostly
   blocked, unless one targets local high points or the decks. Every deck from 16,987 to
   67,780 ft is blocked in the surface model.
4. The offsets add little: two open points among 248, one beside the open axis at 3,000 ft and
   one at 37,000 ft. Corridors aligned with the Capitol are where the open lines are.

## Strip benchmark (2026-12-23)

`src/corridor_strip.py` runs two representative 600 ft segments of the strip. Points are on the
fixed 6 ft lattice (block corners), within 100 ft of the US 151 centre lines, link roads excluded.
Each gets the statue-tip line in terrain and in the surveyed surface with the pilot's code.
Gaps empty is run only where gaps filled is blocked or eye-inside; the shortcut relies on gaps
empty never exceeding gaps filled, which is checked tile by tile. Local only:
`data/derived/corridor_strip/`.

| Segment (ft from the dome) | Points | Tiles | ms per point, 1 process | Wall, 12 workers | Open / blocked / eye inside | Longest open group (8-connected) |
|---|---|---|---|---|---|---|
| 12,700–13,300 | 4,435 | 10 | 3.0 | 3.2 s | 386 / 2,824 / 1,225 | 587 ft (172 points) |
| 26,700–27,300 | 4,611 | 19 | 8.0 | 10.3 s | 88 / 4,150 / 373 | 498 ft (88 points) |

The run checks itself:

- all 10 pilot points in the segments give the pilot's answers through the strip code;
- a 150-point serial sample equals the parallel result;
- the cell selection is unchanged when the geometry index is swapped.

**Memory.** Total peak proportional set size of all 13 processes (parent and 12 workers, shared
tile pages counted once) is 0.97 GiB. The container's cgroup peak, which also counts file cache,
is 1.0 GiB.

**Cost of the full strip** (4,000–31,000 ft):

- 196,640 points;
- about 44 CPU-minutes, with line time fitted as proportional to distance from the two segments;
- about 4 minutes of wall time at 12 workers, measured at 93% parallel efficiency;
- about 1 minute more for setup and tile loading;
- 23 tiles, about 0.6 GiB held in memory, so a peak near 1.5 GiB.

Adding the upper-dome target roughly doubles the line time.

**What the segments show.** Open points form narrow bands along the line toward the dome
(see "Open groups" below for how they are measured). This replaces an earlier reading of
"scattered cells and runs of 6–30 ft", which came from the flawed run statistic described there.

**Review of a full run.**

1. The same exact checks: pilot points, a serial sample, and agreement with the published
   solid-column layer inside the study area.
2. Counts per 1,000 ft, open-run lengths, distance to the nearest blocker and dependence on the
   gap scenario.
3. A local map overlay, to compare open runs with April 2024 imagery for vehicles and trees.

Nothing goes into a snapshot until it has been decided what the strip adds.

## Full strip run (2026-12-23)

The full 4,000–31,000 ft strip was run once at 12 workers. Results are local:
`data/derived/corridor_strip/segment_4000_31000.npz`, with `benchmark.json`.

- 196,640 points, 6 ft apart on the fixed lattice, within 100 ft of either carriageway's centre
  line; 23 line tiles (two planned tile names near the strip's corners have no delivery tile and
  no line needed them).
- **Time.** The process ran for 338 s (`seconds_total`), started at 18:21:34 local time; the
  container's own start adds a few seconds. Of the 338 s:

  | Step | Seconds |
  |---|---|
  | Lines, 12 workers (the "230 s" in the progress log) | 229 |
  | Choosing the strip's lattice points, done twice: for the run and again for the full-strip estimate | about 76 (38 each, re-measured) |
  | Listing the tiles the lines cross, also twice | about 22 (11 each, re-measured) |
  | Loading and checking the 23 tiles | 14 |
  | Serial sample (300 points), pilot points (135), counts and saving | a few |

  So 229 s is the computation and 338 s is end to end. About 49 s of the 338 repeat work for
  the estimate and would not recur in a run without it.
- **Memory:** 3.0 GiB total peak proportional set size (13 processes), and a 3.2 GiB cgroup
  peak. That is **twice the 1.5 GiB estimate**. The host already had 5.4 GB in swap from other
  programs; swap rose by about 0.3 GB during the run, and available memory stayed above 2.4 GB.
  Subsequent strips use fewer workers (the default is now 6) or shorter segments.
- **Checks:** all 135 pilot points in the strip give the pilot's answers; a 300-point serial
  sample equals the parallel result. Checked afterwards, from the saved output: all 3,928 strip
  points inside the analysis area have the published solid-column layer's class at their cell
  (2,241 blocked, 894 eye inside, 759 visible, 34 unknown;
  `data/derived/corridor_strip/agreement_inside.json`).

| Statue tip, surveyed surface | Points |
|---|---|
| Visible | 14,590 (7.4%) |
| Blocked | 139,118 |
| Unknown (gap scenarios disagree) | 291 |
| Eye inside the surveyed surface | 42,641 |

In terrain alone, 193,502 points (98.4%) see the tip.

"Distance" below is the straight-line distance from the dome axis to the observer's nearest
centre-line point, not distance driven. Visible points by 1,000 ft of that distance: about
750–1,400 per 1,000 ft from 4,000 to 13,000 ft; almost none from 14,000 to 16,000 ft and from
20,000 to 27,000 ft; 880–1,600 again from 28,000 to 31,000 ft.

### Open groups (corrected)

The first summary said "the longest open run is 102 ft, most under 60 ft". That figure is
wrong as a description of the map and is withdrawn. The run statistic took every open point's
distance (above), rounded it to 6 ft, and joined values less than 12 ft apart, across the whole
200 ft-wide band and both carriageways. Those distances come from centre-line points 25 ft
apart, so neighbouring open points usually differed by more than 12 ft and the "runs" broke
up. The 102 ft one (9,186–9,282 ft) was a place where several centre-line points gave closely
spaced values. It said nothing about connectivity.

Groups are now measured on the lattice itself (`corridor_strip.open_components`): open points
whose 6 ft cells share an edge (4-connected) or also a corner (8-connected). Length and width are
the group's extent along and across its own long axis.

| | 4-connected | 8-connected |
|---|---|---|
| Groups | 1,457 (1,364 single points) | 84 (8 single points) |
| Groups longer than 100 ft | 36 | 35 |
| Longest | 1,785 ft × 95 ft, 2,461 points, 4,100–5,880 ft from the dome | 4,936 ft × 106 ft, 2,983 points, 8,240–13,170 ft |

Each of the twelve longest groups (4- and 8-connected) runs at a bearing of 44–47°, along the road and the line to the dome. The
difference between the two columns is the shape: much of the open area is a band one lattice
cell wide on the diagonal (points 8.5 ft apart corner to corner), which 4-connectivity breaks
into single points. A group is a stretch where neighbouring lattice points all have a clear
modelled line; it is not a lane, a path or a place to stop, and the band can be narrower than a
traffic lane. Details: `data/derived/corridor_strip/review.json`.

Eye-inside points (22%) are points whose own surface cell is more than 5.25 ft above the
ground: canopy, bridges, structures or vehicles in the 2024 survey. Their cause was not
classified. Under the solid-column assumption such a point has no view at all, which need not
be true of a driver under bare branches.

Open groups are model results for one survey moment. They are not places to stop and are not
recommended viewpoints. The strip is drawn on the map as an experimental overlay (below).

The 4–7 hour full downtown run has not been started.

## Strip layer on the map (experimental)

`src/strip_layer.py` draws the saved strip, computing no lines. Version `strip-1`:

- Tiles at z12–18, `data/tiles/strip-us151/`: one colour per computed lattice point (clear;
  surveyed surface blocks; terrain blocks; eye inside; unknown), transparent elsewhere. 272 tiles,
  about 0.5 MB.
- `data/strip-us151-coverage.geojson`: the edge of the computed points, simplified by 3 ft, one
  feature per surface under the observer: 3,928 points on the 1.5 ft Slice 2 surface inside the
  analysis area, 192,712 on the 3 ft vendor MSHR outside it.
- `data/strip-us151.meta.json`: target, eye height, lattice, selection rule, both surfaces and
  the line rule, the hashes of the saved output, plan and fetch records and every line tile,
  the run's commit and code hashes, the checks, the run's time and memory, the open groups, the
  limitations and the version.

The viewer draws it in a pane above the analysis-area veil, so computed points are never shaded
as "not computed" and uncomputed ground beside the strip keeps the veil. Its legend lists its own
classes under a heading, and "About this experimental layer" holds the methods, limitations and
version. It is off by default and never changes the atlas default.


## 1.5 ft vs vendor 3 ft on identical strip points (2026-12-23)

Outside the analysis area the only surveyed surface is the vendor's 3 ft MSHR. This pilot asks
what that surface does to the answers when everything else is held fixed. It runs the strip
points that lie inside the analysis area, where both surfaces exist. The script is
`src/corridor_resolution.py`; results are local, in `data/derived/corridor_resolution/`.

**Observers.**
- All 3,928 `strip-1` points inside the analysis area. They lie 4,000–4,700 ft from the dome,
  within 100 ft of US 151; the strip leaves the area at its north edge.
- They are the same cells as phase (0, 0) landmark observers, so both computations below use
  identical observers.

**Statue-tip line.**
- `corridor_strip.classify`, unchanged.
- Run on Slice 2 (`Context()`) and on the vendor raster (`Context(force_mshr=True)`; the
  Capitol's ±120 ft stays from Slice 2 in both).
- Both gap scenarios, "unknown" where they differ.
- Checks: the Slice 2 answers equal the saved strip-1 answers at all 3,928 points; the terrain
  answers are identical on both.

**Dome extent.**
- `landmark_batch` (engine shared-chords, 4 workers) on the same cells.
- Surface outside the Capitol mask: the Slice 2 "gaps filled" surface, or the vendor "gaps
  filled" surface (`landmark_resolution.vendor`).
- Each run took about 190–200 CPU-seconds (0.066 s per evaluated observer on both) and under a
  minute of wall time.
- The two dome runs' `run.json` record commit `fba4ad1`, made before this script was committed.
  Their run keys hash the five measurement files, which are unchanged since then.

### Disagreements, both directions

Statue-tip line (3,928 points):

| Slice 2 → vendor | Points |
|---|---|
| blocked → blocked | 2,041 |
| eye inside → eye inside | 894 |
| visible → visible | 654 |
| unknown → unknown | 7 |
| **blocked → eye inside** | 200 |
| **visible → blocked** | 96 |
| **unknown → eye inside / blocked** | 14 / 11 |
| **visible → eye inside** | 9 |
| **unknown → visible** | 2 |

- 91.5% agree.
- The vendor surface hides the tip at 105 of the 761 points where Slice 2 shows it (14%).
- The reverse, vendor visible where Slice 2 is not, happens twice, both from Slice 2 "unknown".
- Where both block, the vendor's nearest blocker is closer to the observer: median 59 ft against
  74 ft, nearer at 57% of points.

Dome extent (2,801 points evaluated on both surfaces):

| Slice 2 → vendor | Points |
|---|---|
| blocked → blocked | 1,914 |
| inside → inside | 914 |
| measured → measured | 708 |
| **blocked → inside** | 198 |
| **measured → blocked** | 169 |
| **measured → inside** | 11 |
| **unknown → blocked / measured / inside** | 6 / 4 / 1 |
| **inside → blocked** | 3 |

- No blocked point became measured.
- 180 of 877 measured points (21%) are lost.
- Where Slice 2 measured, the vendor share of the dome group visible is 13.6 percentage points
  lower on average.
- Visible solid angle, mean over matched points:
  - dome group −21%;
  - statue −13%;
  - upper dome −16%;
  - drum −26%;
  - wings and body −40%.
- Points with more visible on the vendor surface: 0.1–3% per part.

### Missing coverage along the full sightline

Checked on every statue-tip line, for each surface. For the dome extent, the lines from the
observer to the dome axis and ±30 and 60 ft across it were checked.

- **Tiles and DEM.**
  - No line crosses a missing tile or a DEM nodata cell on either surface.
  - Two vendor tiles in the dome runs' read window are missing (`819483`, `823481`), but no
    observer's dome lines cross them. Their cells took the 1.5 ft surface, and the check would
    have flagged any observer that depended on them.
- **No-return cells.** These are cells where the survey recorded no return; the gap scenarios
  fill them.
  - Slice 2 has them on every line: median 26 ft of line, longest run 38 ft. 3,917 lines have
    some within 500 ft of the observer.
  - The vendor raster has them on 39% of lines: median 0 ft, longest run 13 ft. A 3 ft
    maximum cell has a value if any return fell in it.
  - So the vendor's "unknown" class (gap scenarios disagree) is rarer: 7 points against 34.
    That is a coarser grid, not more certain data.
- **The existing strip outside the area.** Its 192,712 points already pass this check: no line
  was "missing obstruction data" or "no elevation data". Their lines are mixed:
  - Within roughly the last 4,000–4,700 ft before the dome (the analysis area), they use
    Slice 2.
  - Nearer the observer, they use the vendor raster.
  - Most lines are closed within 150 ft of the observer, so the vendor portion decides most
    answers.

### Decision: how to label the first out-of-area preview

1. **A separate, named model.** Call it "3 ft vendor surface, outside the analysis area". Do not
   stitch it into the 1.5 ft landmark layers as if it were the same model, and do not count it
   in the analysis area's coverage percentage. Draw the analysis-area edge as a visible seam.
2. **State the direction of the bias in the legend.** In the matched test, the coarser surface
   almost never showed more of the dome than the 1.5 ft model (2 of 3,928 tip lines; no dome
   point). It hid the dome at about one in five points the 1.5 ft model measured, and showed
   about 14 points less of the dome where both measured. Visible points are likely to be visible
   in the finer model too. Hidden and eye-inside points are uncertain: 20% of the vendor's
   eye-inside tip points (223 of 1,117) and 5% of its blocked ones (107 of 2,148) were not so in Slice 2.
3. **Say that "unknown" is under-reported** on the coarser surface.
4. **Say that sightlines are mixed:** vendor near the observer, 1.5 ft inside the analysis area.
5. **Flag missing data per point.** A point whose line crosses a missing tile or DEM nodata is
   shown as unknown (missing data), never as hidden. Every new out-of-area window must have all
   the tiles its lines cross in the fetch plan before it is run.

**Limits.**
- One segment, 4,000–4,700 ft from the dome, on a downtown arterial. Suburban and open ground
  toward Sun Prairie may respond differently to a coarser surface.
- The 1.5 ft model is the reference, not ground truth.
- No fieldwork; no out-of-area run was started.
