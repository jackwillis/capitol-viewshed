# Full-area exact solid-column run and the new unknown display (#6, #3; 22–23 December 2026)

## How to view

**Current map:** run `scripts/preview.sh` and open http://127.0.0.1:8000/?model=surveyed-surface. This is GDAL with a 6 ft GeoJSON display, which still hides about 60% of unknown cells, as its limitation says.

**Experimental layers.** These are listed in the same preview, marked "experimental":

| Link | What it shows |
|---|---|
| `?model=surveyed-surface-tiles` | The same GDAL result, drawn as tiles with the new unknown display |
| `?model=solid-column` | The exact solid-column result, with the same display |
| `?model=solid-vs-gdal` | A review layer showing where the two calculations differ |

**Opening a fixed view.** Add `&z=…&lat=…&lon=…`, for example `?model=solid-column&z=17&lat=43.0738&lon=-89.3868`. Generate the tiles first with `src/class_tiles.py --layer gdal|exact|compare` (see README). The public Pages build (the fixture) lists none of the experimental layers, and a test checks this. No real data is published (#8).

## 1. The run

**What was computed.** Every 1.5 ft cell of the area (7,500 × 7,500) was classified for both gap scenarios, "gaps filled" and "gaps empty", keeping all five states.
- For each scenario, a cell is *eye inside* if surface − ground > 5.25 ft. That is the same test the GDAL layer uses, applied at the observer's own cell.
- Otherwise the cell is *visible* or *blocked* by the exact line calculation (`solid_column.exact_line`). That calculation walks every cell the line crosses, treats each cell as an opaque column, and finds the lowest point of the line over each chord exactly.
- Unknown means the two scenarios disagree under this calculation. The scenarios are assumptions about what the survey missed, not bounds on reality.
- "Exact" refers to the line calculation for this grid and the solid-column assumption, not to the real world.

**A shortcut, checked rather than assumed.** In every cell, "gaps empty" is no higher than "gaps filled" (verified on the full grids). So a line that is clear with gaps filled is also clear with gaps empty. Only lines that are blocked, or eye-inside, with gaps filled were read again with gaps empty.

| Measured | Value |
|---|---|
| Wall time | **2,255 s (37.6 min)**, against my estimate of ~15 min. The 12 logical CPUs are 6 cores with 2 threads each, and workers ran at ~60–70% CPU each |
| Workers | 12 processes (fork, inputs shared copy-on-write), 300 tasks of 25 rows |
| Lines computed | 42,031,457 with gaps filled; 20,938,662 with gaps empty |
| Memory | Largest worker RSS 1.11 GB, mostly shared input pages. System memory in use rose 3.2 GB over baseline at peak |
| Outputs | `solid_classes_1.5ft.tif` 2.39 MB (five states); `solid_scenario_classes_1.5ft.tif` 2.88 MB (one band per scenario) |
| Tiles (z12–18) | 8.4 MB exact, 8.3 MB GDAL with the new display, 5.5 MB review layer |
| Version tie | The manifest records the Slice 2 manifest's hash and generation time, the hashes of all four inputs (each checked against the Slice 2 manifest before the run), and output hashes. The tiles and their metadata refuse to build unless those hashes match. The viewer's data-version line shows both manifest hashes |

**Restart, disclosed.** The first attempt was stopped after about 3 minutes. The container mounted the repo with a private SELinux label (`:Z`), which every new container reapplies, so tests started alongside the run cut it off from the repo. It could not have written its output. `scripts/in-container.sh` now uses the shared label (`:z`), and a test run completed alongside the second attempt.

**Code version.** The manifest's `code_commit` is empty for this run: there is no git inside the container, and the code was not yet committed. `review.json` records the SHA-256 of `solid_column_full.py` and `solid_column.py`. Neither file changed between the run starting and those hashes being taken. Later runs record the code hashes in the manifest itself.

## 2. Review (`src/solid_column_review.py` → `data/derived/solid_column/review.json`)

**Invariants: all hold.**
- 0 cells left uncomputed.
- Eye-inside is identical to GDAL's layer cell for cell (13,731,708 cells).
- Unknown occurs exactly where the two scenarios differ.
- 0 cells are visible with gaps filled but blocked with gaps empty.
- 0 cells are out of range, as in GDAL's layer.

**Consistency with earlier, separate runs of the same method.** These agree on 100% of what they check:
- the gaps-filled class against the two complete window passes: 435,475 and 651,606 cells;
- every one of 6,000 sampled exact lines from `solid_column.json`.

**Class counts:**

| | GDAL, all cells | Exact, all cells | GDAL, land | Exact, land |
|---|---|---|---|---|
| Line of sight | 21,788,289 | 21,579,630 | 1,261,008 | 1,217,931 |
| Blocked | 20,144,252 | 20,349,178 | 16,380,578 | 16,421,145 |
| Unknown | 585,751 | 589,484 | 530,849 | 533,359 |
| Eye inside | 13,731,708 | 13,731,708 | 13,648,817 | 13,648,817 |

Most of the line-of-sight cells are open water. Land line of sight falls from 3.96% to 3.83% of land.

**Changes in both directions, land:**

| From GDAL | To exact | Cells | Share of the GDAL class |
|---|---|---|---|
| line of sight | blocked | 104,328 | 8.3% |
| line of sight | unknown | 15,574 | 1.2% |
| blocked | line of sight | 65,382 | 0.40% |
| blocked | unknown | 15,626 | 0.10% |
| unknown | line of sight / blocked | 11,443 / 17,247 | 2.2% / 3.2% |

Over all cells, 1.4% of GDAL's line of sight becomes blocked and 0.59% of its blocked cells become clear. In total, 1.0% of all cells and 0.72% of land cells change.

**Against the sampled estimate.** The full-population rates fall within the sample's 95% intervals in each band:
- gaps filled: 5.3% / 11.1% / 10.2% of GDAL line-of-sight land cells blocked at 15–1,000 / 1,000–3,000 / ≥3,000 ft;
- the samples gave 6.1% / 11.9% / 11.5%.

The earlier "about 12%" (the 250-per-band primary sample) was high by chance. The area-weighted measured figure is 9.6% with gaps filled, which the five-state result splits into 8.3% blocked and 1.2% unknown. The viewer's limitation text now uses these measured figures.

**Windows.**
- Downtown: line of sight 111,647 → 106,001; blocked 323,828 → 329,430; unknown 33,542 → 33,586.
- East isthmus: line of sight 99,898 → 95,470; blocked 551,708 → 556,072.

**Named sightline points.** One changes: **State Street ~2,500 ft goes from line of sight to blocked.** The other 18, including the six axial streets at ~1,000 ft, East Washington at ~2,500 ft and the Olin shoreline desk candidate, are unchanged. Nobody has visited any of these places, and none is described as safe or accessible.

## 3. Unknown display: hatch to z15, fill from z16

**Built as.** Tiles (`src/class_tiles.py`) are built for each zoom straight from the native classes, onto tile-aligned Web Mercator grids. There is no second resampling.
- Stripes are **2 px of every 6 px**, aligned across tiles. Earlier this was 1 of 4. The aim was to stay stripes rather than blur into a tint on 3× screens.
- Leaflet does not swap in retina tiles, so a 3× screen does not switch from hatch to fill one zoom early.
- Unknown is magenta (#c2009f, 85%). Eye-inside keeps its own green, at opacity 0.5.

**Measured on the exact layer** (GDAL's is within 0.3 points):

| Zoom | Unknown not marked | Known ground painted unknown | Known ground inside marked pixels |
|---|---|---|---|
| z12 (hatch) | 2.3% | 19% | 56% |
| z13 | 3.4% | 16% | 44% |
| z14 | 7.2% | 10% | 26% |
| z15 | 12% | 5.3% | 12% |
| z16 (fill) | 0% | 6.9% | 6.9% |
| z17 | 0% | 2.9% | 2.9% |
| z18 | 0% | 1.3% | 1.3% |

**Effect of the wider stripes.** Compared with the 1-of-4 stripes measured before, they mark less and paint more:
- unmarked unknown at z14–z15 is 7–12%, against 3.5–8%;
- known ground painted at z12 is 19%, against 15%.

That is the price of legibility at 3×. A finer stripe on 3× screens would need device-pixel tiles, which this pipeline does not make.

**Contrast.** CIEDE2000, with each colour composited over typical OSM colours after the viewer's basemap filter (`src/contrast_check.py`):
- The old grey unknown was weak: ΔE 6.5 against buildings, and 7.3 against eye-inside on parks.
- The magenta is at least 35 against the basemap and at least 27 against every other class.
- Eye-inside on park green improves from 9.6 to 14.1.
- The weakest pair left is line of sight against a major road, 10.5, unchanged.

**What it looks like.** These are 3× phone screenshots, 390 CSS px wide, in `data/derived/solid_column/shots/`, with `sheet-city.png`, `sheet-neighbourhood.png` and `sheet-street.png` comparing the current layer, GDAL-new, exact and review side by side.
- **Street (z17).** Filled unknown reads as specks and fringes along shadow edges, much as at native scale. The review layer's red and blue fringes are clear.
- **Neighbourhood (z15).** The stripes read as stripes at 3×, not as a tint. But they cover most downtown blocks, because most 12 ft pixels there contain at least one unknown cell.
- **City (z13).** The hatch covers almost all of downtown. It honestly marks pixels containing any unknown, but it reads as "downtown is generally uncertain", which overstates it: 44% of known ground sits inside hatched pixels.
- These are emulated renders. **A physical-device test remains open.**

**A possible next step (not done).** Hatch only pixels where unknown is at least a set share, for example 10%, at z12–z14, and keep fill from z16. That would trade some hidden unknown for a less alarming city view. It would need the same measurements before use.

## 4. Recommendation

**The full run and review support making the exact solid-column result the default surface preview:**
- every invariant holds, and both independent consistency checks agree;
- the changes from GDAL are small in area: 0.72% of land cells;
- they run in both directions and sit on shadow fringes.

Describe it as the exact line calculation for this grid with every cell a solid column, not as field truth. Keep GDAL and the review layer available.

**Make the leaf-off canopy limitation prominent.** About two thirds of the cells where the two calculations differ are blocked by tree-like columns. The solid-column reading makes bare branches as opaque as walls. The layer's first limitation now says so.

**Not changed yet.** The preview's standard "2024 surveyed surface" layer is still the GDAL GeoJSON, and the viewer still opens on terrain-only, the first layer in the registry. Making the exact layer the standard surface layer is a registry change, waiting on your decision.

**Still open:**
- the city-scale hatch (above);
- a physical-device test;
- the vegetation scenario (deferred);
- downstream manifest checks (#4).
