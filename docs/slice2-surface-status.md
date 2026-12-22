# Slice 2 (in progress): 2024 surveyed-surface model, status

**Status:** 22 December 2026, work in progress under issue #6. This is a model experiment. **Nothing in it is a field observation**, and no place named here has been visited or checked for this project. The rasters and polygons it produces stay private (`data/`, `web/data/`, both gitignored) until the redistribution question in #8 is settled. The public Pages site shows only the synthetic fixture.

## Reproduce

```sh
scripts/in-container.sh python -I -m pytest -q tests      # 35 tests
scripts/in-container.sh python -I src/slice1.py           # prerequisite: the terrain-only baseline
scripts/in-container.sh python -I src/slice2.py           # surface model, comparison, validation, sightlines (~220 s)
scripts/in-container.sh python -I src/display2.py --tiles # display layers, fidelity measurements, figures
```

`data/derived/slice2/manifest.json` records:

- inputs: the 24 LAZ URLs with their SHA-256 hashes, the vendor raster hashes, and the OSM query, response hash and database timestamp
- the parameters, software versions, coverage, timings, peak memory, output hashes and every number below

`slice2.py` refuses to run if the Slice 1 DEM or classes no longer match the Slice 1 manifest.

## What the surface is

**Label:** *2024 surveyed surface*. In this delivery the LiDAR classes are only 1 (unclassified), 2 (ground), 7 (low noise), 9 (water), 17 (bridge deck), 18 (high noise) and 20 (ignored ground). Buildings, trees, wires, vehicles and everything else are all class 1, so nothing here separates buildings from vegetation.

- **Kept returns:** every return that is not withheld and not class 7 or 18. That is 102.7 M of 102.7 M points; 23,261 are excluded as noise.
- **Surface:** the highest kept return in each 1.5 ft DEM cell, as a solid column down to the ground. It is never below the bare-earth DEM.
- **Data:** flown 15–16 April 2024, leaf-off. Mean density is 3.1 kept returns per land cell (about 14.7 per m²).
- **Check against the vendor's own product:** the vendor's 3 ft maximum-surface-height raster agrees with this surface, taken as a 3 ft maximum, within 0.01 ft in **99.25%** of cells and within 0.5 ft in 99.8%. The few large differences have not been investigated.
- **Raised cells:** 42% of land cells are more than 6 ft above the bare ground. Of those, 46% are mostly returns from multiple-return pulses, an indicator typical of vegetation (*not* a classification).

**What the person and target are.**

- **Person:** stands on the bare-earth DEM, with eyes 5.25 ft up. The person's own cell is never an obstacle.
- **Eye inside the surface:** if the surface in that cell is above eye level (a roof, a canopy, a vehicle), the cell gets a **fifth state, "eye inside the surveyed surface"**. It is never folded into blocked or unknown.
- **Target:** unchanged at 1208.46 ft. The statue's own returns would otherwise become a solid pillar that blocks steep lines to its own tip. So within 6 ft of the target the surface is set to the top of the lantern, 1192.02 ft, the highest kept return 6–9 ft from the target.
- **Target check:** the target's own cell is 1192.02 ft and `-oz` is 16.44 ft, which still adds up to 1208.46 ft. The pipeline asserts this.
- **Building kept:** the dome, lantern and wings are unchanged, so the building still hides its own tip from people close to it. See the Capitol Square sightline below.

## Gap scenarios (assumptions, not bounds)

2.4% of land cells have no kept return; water cells mostly have none. Each gap gets two **scenarios**:

| Scenario | Gap cells become | Role |
|---|---|---|
| **Gaps empty** | bare ground (water: its known level) | Assumes the survey missed nothing that was there |
| **Gaps filled** (baseline) | the highest kept return within 2 cells (5×5 window); where none is that close, the window grows one ring at a time up to 40 cells (60 ft); past that, a wall of unlimited height | Assumes a gap is no taller than its surroundings. Dark or wet roofs and glass give large gaps |

**Unknown** means the two scenarios give different answers. It is *not* a bound in either direction: a gap could hide something taller than its surroundings, or be empty. 9,340 land cells (in the Lake Wingra corner) have no return within 60 ft and stay unlimited walls.

- **Effect of the scenario choice:** with the original rule (fill only from within 3 ft, an unlimited wall beyond), 167,087 gap cells became unlimited walls. That made **30.9%** of all cells unknown, mostly lake behind downtown roof gaps. The baseline gives **1.0%**.
- **Bug found and fixed:** filling gaps *before* removing the statue let gaps beside it borrow the statue's height. The statue is now removed first. A synthetic test covers this.

## Results (baseline: eye 5.25 ft, gaps-filled scenario)

| State | Whole area | Land |
|---|---|---|
| Surface permits line of sight | 38.7% | **4.0%** |
| Surface blocks the line | 35.8% | about 50% |
| Eye inside the surveyed surface | 24.4% | **42.9%** |
| Unknown (gap scenarios disagree) | 1.0% | 1.7% |

For comparison, terrain only gives 97.0% of land visible.

**Difference from terrain-only, land cells:**

| Change | Share of land |
|---|---|
| Terrain allows; surface blocks | 50.1% |
| Terrain allows; eye inside surface | 41.4% |
| Line of sight in both | 4.0% |
| Blocked in both | 1.4% |
| Terrain blocks; eye inside surface | 1.5% |
| **Terrain blocks; surface allows** | **0 cells** (expected; checked) |

### Sensitivity (scenarios; changes are against the baseline)

| Scenario | Land visible | Cells changed | Note |
|---|---|---|---|
| Eye 3.5 ft | 3.5% | 1.3% | |
| Eye 10 ft | 5.2% | 2.6% | |
| No statue cap | 3.4% | 1.5% | 611k cells visible → blocked: the statue blocking its own tip |
| Cap radius 4.5 ft or 9 ft | 4.0% | 1 cell | The cap rule is stable |
| Features narrower than 3 cells (4.5 ft) removed | 5.7% | 3.7% | Wires, poles, single-cell branches |
| Gaps filled from 3 ft only (unlimited beyond) | 2.2% | 29.8% (mostly → unknown) | See above |

All eye heights are classified from **one** needed-height raster, with no GDAL rerun. That is the reuse #4 and #9 ask about.

### Validation

1,112 of 1,500 random cells were neither "inside" nor unknown, and each was checked with the independent line sampler over the gaps-filled surface.

| Checker reading | Class agreement | Needed height where both blocked |
|---|---|---|
| Each cell a solid column | **99.1%** | median 1.2 ft, p90 6.2 ft, p99 33 ft |
| Bilinear | 98.9% | median 1.0 ft, p90 5.3 ft |

- **Exclusions:** 9 lines through unlimited-wall gaps are left out of the needed-height figures.
- **Direction of disagreement:** of the 10 solid-column disagreements, **8 are GDAL "visible" where the checker finds a blocker**, needing 5–80 ft of extra eye height. GDAL's interpolating sweep appears to step past thin obstacles. The effect is small (about 0.7% of cells checked), but it leans optimistic.
- **Tests:** 35 tests pass, 13 of them on the surface model with hand-derived geometry:
  - box shadow length
  - eye inside the surface, and a 3 ft car not counting at 5.25 ft
  - the surface never revealing what terrain hides
  - the statue cap with the building kept
  - gaps: unknown behind a gap in a wall, and gap scenarios
  - thin-feature opening
  - gridding edge rules and the uint8 `withheld` trap in laspy
  - GDAL against the checker on blocky terrain

### Representative sightlines

Samples are chosen by rule from OSM: street centrelines about 1,000 and 2,500 ft from the target, one point per named park, and the two Slice 0 desk candidates. **Street samples are centreline points to test the model, not places to stand.** Where a park's representative point was inside an object, it was moved to the nearest cell in the same park where eye level is clear; the distance moved is recorded.

- **Axial streets at about 1,000 ft are visible:** State, King, MLK Jr Blvd, Wisconsin Ave, and East and West Washington Ave. So is East Washington at 2,500 ft. This is consistent with the protected view corridors, but it is not a field check.
- **State Street at 2,500 ft:** GDAL says visible; the solid-column checker finds two short obstructions 128 ft out, which are 100% multiple-return (branches). This is uncertain both in the engine and in the data.
- **West Washington at 2,500 ft, James Madison Park, Brittingham Park:** blocked, first by an object 1–2 ft from the point, with multiple-return share 0.93–0.97. This is canopy overhanging the point and **extruded to the ground**. **Obviously misleading**: a column model cannot represent standing under, or next to, a bare tree.
- **Capitol Square:** the OSM representative point fell inside the dome and was moved 123 ft. The moved point is blocked by the Capitol's own building (single-return share 0.16, 67 ft high), as expected next to the building.
- **Law Park:** moved 58 ft (it was under a 63 ft structure, probably Monona Terrace). Blocked by a mostly single-return structure.
- **Period Garden, B.B. Clarke Beach, Alumni Park, Bascom Hill summit:** blocked, with obstructions 18–311 ft away that are 99–100% multiple-return, i.e. leaf-off trees treated as solid. This is the false-negative risk the literature check flagged: in reality many of these lines may pass between bare branches.
- **Library Mall:** blocked 159 ft out by a 139 ft, mostly single-return structure (a building).
- **Olin Park desk point:** visible. It is still a desk candidate, possibly at the roadway, and not known to be safe or accessible.

### Runtime, memory, sizes

All measured on a 12-core laptop with a warm download cache.

| Measure | Value |
|---|---|
| Whole run | 218–226 s: grid 102.7 M points 21 s; baseline GDAL (2 runs) 11 s, about 29 s with outputs; validation 2 s; 7 sensitivity models 144 s |
| Peak memory (Python process) | 4.5 GB |
| LAZ download | 676 MB, 24 tiles; the 25th tile is open lake with no LAZ |
| Rasters written | 277 MB |

The surface viewshed costs the same as terrain-only, 3–4 s per GDAL run. The cost is in preparation and I/O, not the viewshed.

## Display fidelity (for #3)

On a 1,500 ft downtown window the surveyed-surface layer is far more fragmented than terrain-only:

| Display grid | Polygons | GeoJSON | gzip |
|---|---|---|---|
| 1.5 ft (native) | 19,258 | 6.05 MB | 0.73 MB |
| 3 ft | 4,256 | 1.62 MB | 0.21 MB |
| 6 ft | 1,314 | 0.51 MB | 0.07 MB |

- **Scaled to the study area's land (about 30× this window):** roughly 180 MB raw (22 MB gzip) natively, and about 15 MB raw (2 MB gzip) even at 6 ft.
- **Native vectorisation of the whole area did not finish in 11 minutes.** That run was stopped.
- **Recommendation:** GeoJSON is not a sustainable display format for this layer. The next viewer iteration should use categorical raster tiles (exact cells at close zoom) or vector tiles with zoom-dependent generalisation, measured under #3.

*[Full-area 6 ft and raster-tile measurements: see `display_report.json`; summary to be added when the display run completes.]*

## Open

- The column surface misrepresents under-canopy and overhang geometry, and it treats leaf-off branches as solid. Next candidates:
  - a canopy-aware rule: points above the eye-level band only, or a voxel/porosity model
  - leaf-on or seasonal scenarios
- The large differences from the vendor raster are not yet investigated.
- GDAL's optimism past thin obstacles needs a targeted synthetic test.
- None of this is field-checked (#5).
- Publication waits on #8. Basemap work (#7) and larger areas (#9) come after this slice.
