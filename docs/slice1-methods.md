# Slice 1: terrain-only experiment, methods and results

**Status:** 22 December 2026. This is a reproducible experiment, not a product claim. Every result here is **terrain only**: no buildings, no trees, no Capitol building. Nothing has been field-checked. Generated rasters and polygons stay out of git until their redistribution terms are confirmed (see [`data-sources.md`](data-sources.md)).

## Reproduce

```sh
scripts/in-container.sh python -I -m pytest -q tests                     # 16 tests
scripts/in-container.sh python -I src/slice1.py --config config/slice1.toml   # analysis, about 40 s warm
scripts/in-container.sh python -I src/display.py                           # polygons and images, about 10 s
scripts/in-container.sh python -I src/build_site.py --out _site --local-data web/data --allow-derived-data
python3 -m http.server -d _site 8000                                       # local review only
```

The image is GDAL 3.12.2 (`ghcr.io/osgeo/gdal`, pinned by digest) plus the pinned packages in `requirements.txt`. Outputs go to `data/derived/slice1/`. That includes `manifest.json`, which records the inputs with their SHA-256 hashes, the parameters, the software versions, the output hashes, the timings and every result quoted below.

## Method

| Item | Choice |
|---|---|
| Area | 5×5 DEM tiles, x 814500–825750 and y 474750–486000 ft (EPSG:7599). That is 3.43 km square and contains the target, both desk candidates and all the terrain between them. Every sightline from inside the area to the target stays inside it. |
| Surface | 2024 USGS 3DEP bare-earth DEM at its **native 1.5 ft** grid. 25 tiles are mosaicked with no resampling; there are 0 no-data cells and the lakes are hydro-flattened. |
| Units | US survey feet horizontally (WISCRS Dane) and vertically (NAVD88, GEOID18). Nothing is converted. |
| Target | x 821170.33, y 482830.98, **z 1208.46 ft**. This is the highest observed LiDAR return on the statue, used as a working target; it is not a measured tip. |
| Observer | Every cell centre, at **5.25 ft (1.6 m)** above the bare ground of that cell. |
| Curvature and refraction | Coefficient 0.85714, i.e. k = 1/7, GDAL's default convention. It is passed to GDAL **scaled by 0.3048**; see below. |
| Engine | `gdal_viewshed -om GROUND` run **from the target**. For each cell it returns the height above ground at which a point there has terrain line of sight to the target. A straight line over the same curvature-corrected terrain is reciprocal. The class at a given eye height is then simply `need <= eye`. |
| Classes | 1 = terrain permits line of sight, 2 = terrain blocks the line, 3 = unknown (the answer depends on missing input), 4 = outside the analysis range. All four states stay distinct in the raster and on the map. |

### GDAL behaviours established by tests (`tests/test_viewshed.py`)

- **Curvature units.** With a US-foot grid, GDAL 3.12.2 uses the 6,378,137 radius as if it were feet, so the curvature drop is 3.28× too large. Scaling `-cc` by 0.3048 makes GDAL match the independent checker to 0.01 ft out to 200,000 ft. A test pins down the raw behaviour, so a future GDAL fix will show up.
- **No data** is treated as an elevation. The wrapper runs GDAL twice, with holes filled high and then low. A cell is *visible* only if it is visible even with the holes filled high, and *blocked* only if it is blocked even with them filled low; otherwise it is *unknown*. This area has no holes, but the logic is tested.
- **`-md` (max distance)** crops the output grid, and in GROUND mode out-of-range cells look exactly like visible ones. Out-of-range is therefore computed separately.
- **Observer cell.** GDAL places the observer in the cell containing (ox, oy) and adds `-oz` to that cell's DEM value. The wrapper therefore sets `-oz` = 1208.46 − 924.50 = 283.96 ft on the native grid, and recomputes it for each resampled grid.

## Validation

| Check | Result |
|---|---|
| Synthetic tests: flat ground, ridge geometry, raising the target, curvature units, observer snapping, no data, max distance, exporting a region away from the target, the static site | 16 pass |
| Independent checker (`src/terrain_los.py`: bilinear terrain sampled every 0.75 ft along each line) against GDAL on **1,500 random cells** of the real DEM | Classes agree on **1,499 of 1,500 (99.93%)**. The one disagreement is within 2 ft of the eye-height threshold. Needed-height difference: median 0.00 ft, p90 0.002 ft, p99 0.17 ft, max 0.96 ft. |
| Independent checker against GDAL on deliberately steep synthetic terrain | 99.5% class agreement; median difference 1.2 ft, deep in shadow |
| Desk candidates | **Olin Park north shoreline** and **Bascom Hill summit**: terrain permits line of sight at a 5.25 ft eye height. The line runs less than 2 m above bare ground only within the first 3.7 ft (Olin) and 14 ft (Bascom) of the point, and has no pinch point anywhere else. |

These checks show that the computation does what it says. They do **not** show that anyone can see the statue from these places.

## Results

The headline is that **terrain alone permits a line of sight to the statue tip from 98.0% of the area (97.0% of land).** The target stands about 284 ft above a hilltop. Terrain blocks the line mainly in a few places:

- the lake surface and shore under the Lake Mendota bluffs
- the far side of Bascom Hill
- around Lake Wingra and the zoo in the southwest corner
- many small cuts, embankments and ramps

At this scale the terrain-only layer is mostly a map of where terrain *blocks* the line.

### Sensitivity

Each scenario is compared with the baseline cell by cell. These are **scenarios, not calibrated probabilities or uncertainty bounds**: they show which cells are sensitive to an assumption, not how likely any outcome is.

| Scenario | Visible (land) | Cells changed | Direction |
|---|---|---|---|
| Baseline (eye 5.25 ft, statue tip, 1.5 ft grid) | 97.00% | — | — |
| Eye 3.5 ft | 95.90% | 0.69% | visible → blocked |
| Eye 10 ft | 98.42% | 0.91% | blocked → visible |
| Target +3 ft | 97.04% | 0.03% | blocked → visible |
| Target −15.4 ft (statue base) | 96.77% | 0.18% | visible → blocked |
| Target −46 ft (below the cupola) | 96.26% | 0.59% | visible → blocked |
| No curvature or refraction | 97.01% | 0.01% | blocked → visible |
| Uncorrected GDAL curvature (the bug) | 96.98% | 0.02% | visible → blocked |
| 3 ft grid (averaged) | 97.06% | 0.06% | mostly blocked → visible |
| 6 ft grid | 97.17% | 0.14% | mostly blocked → visible |
| 15 ft grid | 97.45% | 0.32% | mostly blocked → visible |

- **Eye height matters most at this scale**, then the target point.
- Coarser grids average away small ridges and embankments, so they consistently make more cells visible.
- Curvature matters little here: the far corner is about 10,500 ft from the target, where the correction is about 2 ft (about 7 ft with the uncorrected GDAL bug). Both would matter at 10 km and beyond.

### Performance

These are warm-cache timings on a 12-core laptop.

- Mosaic: 8 s.
- One full-resolution viewshed: **3.4 s** for 56 M cells.
- The whole pipeline: **40 s**, including 8 viewshed runs and the 1,500-line validation (1 s).
- Display polygons and images: about 10 s.

The method scales roughly with cell count. A county-sized area at 1.5 ft would be about 100× larger and would need tiling and a per-target corridor strategy.

## Vector display layer

The 1.5 ft GeoTIFF is the source of record. The display polygons are derived from it:

1. **Aggregate** to a 6 ft grid by majority vote of the 16 native cells. Ties go to unknown first, then visible, blocked and out-of-range.
2. **Polygonize** with 4-connectivity.
3. **Simplify** with a 3 ft tolerance, preserving topology.
4. **Project** to WGS84 at 1e-6° precision, about 0.1 m.

| Measure | Result |
|---|---|
| Native cells whose class changes | 49,178 (0.087%): 19,602 visible shown as blocked, 29,576 blocked shown as visible |
| Narrow features (< ~6 ft wide) | 0.75% of blocked cells lie in features narrower than about 6 ft. **About 61% of those are shown as visible** after aggregation. Narrow visible features are negligible (0.006% of visible cells). |
| Simplification (3 ft) | Changes no display cell when the polygons are rasterized back |
| Size | **365 KB GeoJSON, 54 KB gzipped**: 349 polygons, about 16,000 vertices |
| Vectorizing the native grid instead | 619 polygons, 69,000 vertices, 1.6 MB, 1.8 s |

So the display loses most *slivers of shadow* narrower than about 6 ft, such as the lee of a low wall or kerb-scale embankment. At this scale that is defensible, and the raster keeps them, but the legend's "about" text must not imply street-level precision.

**Is GeoJSON reasonable?** Yes, at this size. GitHub Pages serves it gzipped (54 KB), and Leaflet's SVG renderer handles about 16,000 vertices comfortably. GeoJSON stops being reasonable at roughly 10× this area, or with several model layers, or at native resolution across Madison. At that point the options are:

- **PMTiles** vector tiles: a single static file, read with HTTP range requests on Pages, with zoom-dependent simplification. Pages supports range requests.
- **FlatGeobuf**: streams by bounding box, so no tiling step, but no zoom-dependent simplification either.

Recommendation: stay with GeoJSON for the small study area. When the area grows, move to PMTiles generated by the analysis job, with the display rendered by MapLibre or by Leaflet with a PMTiles plugin.

## GitHub Pages (handoff)

- **Viewer:** `web/` holds a static page with relative paths only, so it works at `https://<user>.github.io/capitol-viewshed/`. Leaflet 1.9.4 is vendored (BSD-2; SRI hashes match the published ones). OSM standard tiles are used for review; a public deployment needs a tile provider whose terms fit the traffic.
- **Build:** `src/build_site.py` assembles `_site/`. It refuses real derived data unless given `--allow-derived-data`, and it checks that every registered layer file exists and that no path is root-relative.
- **Fixture:** `src/make_fixture.py` writes a deliberately artificial rings pattern with all four classes and a one-cell sliver, through the same polygonize code. It is flagged `synthetic: true`, and the viewer shows a red "Synthetic test data" banner.
- **Workflow:** `.github/workflows/pages.yml` runs three jobs:
  1. **test:** pytest in the pinned GDAL image.
  2. **build:** fixture site, an assertion that the artifact is synthetic and holds no rasters, then the Pages artifact upload.
  3. **deploy:** only on pushes to the default branch.

  Actions are pinned by commit SHA: checkout v7.0.1, configure-pages v6.0.0, upload-pages-artifact v5.0.1, deploy-pages v5.0.1. Pull requests run test and build but don't deploy. **Run status:** the first run on `main` (run 51174939754, 22 Dec 2026) passed test and build, then failed at `configure-pages` because Pages was not yet enabled. After Pages was enabled with the GitHub Actions source, the re-run passed all three jobs. The synthetic fixture is live at <https://jackwillis.github.io/capitol-viewshed/>. Its assets load under the project subdirectory, and the synthetic banner shows (checked with headless Chromium). It has not been checked on a physical phone.
- **Required settings:** Settings → Pages → Source: **GitHub Actions**. Restrict the `github-pages` environment, which is created on the first deploy, to the default branch. Nothing else is needed. The repository is public, so its workflow artifacts can be downloaded by others, which is another reason CI never processes real data.
- **Analysis separate from the site:** `slice1.py` is not run in CI; site builds take about a minute and download no source data. When publishing becomes permitted, add a manually triggered `analysis.yml` that caches `data/raw` by config hash, runs the analysis and publishes `web/data/` as a versioned release asset. The site build would then download that pinned asset instead of the fixture.

## Limitations

- **No buildings or trees.** Downtown, most places shown as "line of sight" are blocked in reality by buildings, and many other places by trees. This is the dominant error.
- **The Capitol is absent from its own model.** The target is a point floating above bare ground. The building can't block lines to its own statue here, which is roughly right for the tip, but it would matter for lower dome targets.
- **A point target.** An unobstructed straight line to the statue tip is geometry, not a statement that anyone can see, resolve or recognise the statue or the Capitol. Those are different visual tasks, and they depend on contrast, lighting, haze and the observer. For scale: the 15.4 ft (4.7 m) statue subtends about 10 arcminutes at 1.6 km and about 1.6 arcminutes at 10 km. A single acuity figure such as 1 arcminute does not settle whether it would be detected or recognised at any distance.
- **Water.** Lakes are flat synthetic surfaces, and the model applies at water level (boats, ice, shore).
- **Observer position.** Cells are 1.5 ft, but a phone's GPS fix is good to about 5 m. The point precision of the raster is much finer than any field check can confirm.
- **Desk candidates.** The Olin Park point was chosen by a rule ("land cell nearest the Capitol"). It sits where the John Nolen Drive causeway meets the park, so it may be at or near the roadway. It must be moved to a safe public spot before anyone visits.

## Questions the map raises

1. In this area terrain barely matters: 98% of the area is visible. Should the next layer be **terrain + buildings** in the same area, or **terrain only over a much larger area**, where the hills (Blackhawk, Midvale, Maple Bluff, the far shores) actually decide visibility?
2. The Mendota bluffs cast a terrain shadow on the near-shore lake. Is that confirmed on the water?
3. Should the default target be the statue tip, or a lower point on the dome that people would recognise?
4. Should eye height be fixed at 5.25 ft, or shown as "the height needed to see it"? The min-visible-height raster already supports that.

## What "accurate and precise" will take

The computation is now precise and verified. Accuracy, meaning agreement with what a person actually sees, needs these in order of impact:

1. **Obstruction surfaces.**
   - Build a DSM from the 2024 LAZ: first returns, classes 1, 2, 9 and 17, with noise and withheld points excluded.
   - Keep the observer on the DEM (ground plus eye) and the line over the DSM. This is the endpoint problem in the plan; GDAL's DEM mode is a candidate and must be tested.
   - The data are **leaf-off** (April 2024), so trees are porous in the data and seasonal in reality. Vegetation needs its own rule (opaque, porous, or by season) and a separate layer.
   - Power lines are in class 1 and would wrongly block lines; they need filtering.
   - Compare against the Madison 2022 city DSM.
2. **Field validation with geometry, not just yes/no.** At a set of points, take a level, oriented photo or panorama and compare the real skyline with the skyline computed from the DSM at that point. This tests the surfaces at sub-degree precision and catches registration and height errors. Then record visible or not, by part of the building, in a stratified sample (see the plan's field protocol). Report a confusion matrix and make no accuracy claim before then.
3. **Targets beyond the tip.** Several points on the dome (lantern, drum, the top of the dome) give "how much is visible" rather than "is the tip visible".
4. **Atmosphere and visual tasks, for long sightlines.** Refraction over water varies widely, so treat k as a range of scenarios. Keep detection, resolution and recognition as separate questions: report angular size as context, and leave "seen or recognised" to field observations.

**Research questions** for a literature search (ChatGPT or Gemini). The named works are leads to verify, not citations I have checked:

- Viewshed error propagation from DEM error: Fisher's probable viewsheds and the related Monte Carlo methods (early 1990s, *IJGIS*).
- How much LiDAR DSMs improve viewshed accuracy against field truth in cities and forests, for example studies on wind-turbine visibility (Klouček et al., *Applied Geography*, around 2015).
- Vegetation transparency and leaf-on versus leaf-off LiDAR in visibility analysis, including voxel or porosity models (for example Murgoitio et al. on tree-trunk obstruction from aerial LiDAR, around 2013).
- Validating computed visibility or skylines against photographs (horizon or skyline matching).
- Typical values and variability of the terrestrial refraction coefficient near lakes and at low sight angles.
- Thresholds for detecting and recognising a distant landmark, in angular size and contrast, as used in visual-impact assessment.
