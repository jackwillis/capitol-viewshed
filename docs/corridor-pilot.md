# US 151 / Sun Prairie corridor pilot (#13)

This is a desk model, not fieldwork. The pilot tests narrow lines of sight from points along and
beside US 151, north-east of the Capitol, with the unchanged exact line kernel
(`solid_column.exact_line`). No place has been visited, and none is described as safe or
accessible. The walk is out of scope.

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
   own ±120 ft kept from Slice 2). Every answer is the same as with Slice 2. The 3 ft surface
   is a valid stand-in for this purpose.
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
  neighbours"). The open answers are real gaps in the clutter along a road aligned with the
  Capitol. They are fragile at the scale of a few feet and a moment in time, not broad
  viewsheds.

## What this implies for the next computation

1. **Compute dense strips, not more stations.** The surface answer flips between adjacent
   1,000 ft stations, and most blocks are local. The useful next step is a strip on the
   6 ft lattice along East Washington Avenue's axis, from the study-area edge (about 4,000 ft)
   to 31,000 ft and about 200 ft wide. That is roughly 150,000 observers. With the 3 ft MSHR,
   validated above, as the outside surface, each needs two tip lines (one per gap scenario)
   at about 10–15 ms each: minutes with 12 workers. That locates the open stretches instead of
   sampling them.
2. **Run landmark-extent windows only where a strip shows open runs.** Candidates are
   13,000 ft, 27,000 ft, 30,000 ft and the deck at 8,183 ft. These are far from the Capitol, so
   the apparent size is small (the size term will not saturate). They need the Slice 2
   surfaces extended beyond the study area, or a render path over the 3 ft MSHR, before
   `landmark_batch.py` can run there.
3. **Do not compute beyond about 40,000 ft yet**, toward Sun Prairie proper. The terrain is open
   at many stations, but no sampled surface line is. A strip there is likely to be mostly
   blocked, unless one targets local high points or the decks. Every deck from 16,987 to
   67,780 ft is blocked in the surface model.
4. The offsets add little: two open points among 248, one beside the open axis at 3,000 ft and
   one at 37,000 ft. Corridors aligned with the Capitol are where the open lines are.

The 4–7 hour full downtown run has not been started.
