# Vegetation-aware visibility (#11): bounded proposal and feasibility (23 December 2026)

*Experiment 1 (hard/soft separation, crown intervals on four windows) is reported in [canopy-experiment.md](canopy-experiment.md).*

**Status.** This is a proposal, with feasibility findings from the saved inputs and a first look at the city's tree data. It does not run a new model. The completed exact solid-column result (`data/derived/solid_column/`, `docs/solid-column-full-run.md`) stays the scientific reference, and nothing here changes it.

## Why

**The gap.** The 2024 surveyed surface reads each 1.5 ft cell as an opaque column from the ground to its highest kept return. For leaf-off trees that is too strong: branches are porous, and the canopy does not reach the ground.

**What the earlier work shows.** In the exact-vs-GDAL work, about two thirds of the cells where the two calculations differ are blocked by tree-like columns, meaning mostly multiple-return pulses. That is where a vegetation model could change answers. It is also where a model could be tuned to give a hoped-for answer, so the design below fixes the scenarios and the validation cases *before* looking at results.

## What the data can and cannot say

| Source | What it gives | Limits |
|---|---|---|
| 2024 3DEP LAZ (24 tiles cached, 645 MB, flown 15–16 April 2024, leaf-off) | Every kept return with x, y, z, return number, number of returns, intensity. A vertical profile per cell, not just the highest return | No vegetation or building classes: everything raised is class 1. Multiple-return share is a proxy, not a tree label or a measured opacity. Aerial pulses sample the canopy from above; occlusion hides lower parts, so few returns low in a crown is not evidence of clearance. Leaf-on is not observed at all |
| City of Madison Street Trees (ArcGIS layer 0, queried 23 Dec) | Points with species, diameter at the base (inches; median 10, p90 26 in the area), status, inspection and inventory dates. **6,552** inside the analysis area | Street trees only, not park or private trees. **No height** in the schema. Inventory dates in the area run 2007–2026, mostly 2025 (4,004), so many records postdate the April 2024 survey. Usage terms still to be checked (#8). Corroborating evidence, not complete coverage |
| DEM (1.5 ft, the same grid) | Ground height for height-above-ground | Bare-earth model; hydro-flattened water |

Building footprints, which would let tree-like cells be separated from roofs, need a source whose terms are compatible. OSM is ODbL, and the city publishes footprints. This waits on #8, and no hard obstacle is removed on the strength of a proxy.

## Scenarios, fixed in advance

All of these use the same target, eye height (5.25 ft on bare earth), grid, gap scenarios and exact line engine. Only the obstacle geometry changes.

| | Scenario | Obstacle in a cell | What it answers |
|---|---|---|---|
| S0 | Opaque columns (done; the reference) | ground to highest return, opaque | The current exact result |
| S1 | Vegetation transparent | tree-like cells removed; every other cell as S0 | A *sensitivity*: how much tree-like cells matter at most. It is not a bound and not truth |
| S2 | Crown geometry | tree-like cells occupy only crown base to top, opaque; a trunk at inventory points (diameter) up to crown base | Whether views pass *under* canopies, as along Washington Avenue, if crowns were solid |
| S3 | Partial transmission | as S2, but each crossed crown cell transmits exp(−κ·ρ·L), where ρ is relative return density and L the path length; the line is "visible" if T ≥ τ | A *hypothetical* scenario family for κ and τ over a stated range. Uncalibrated: not a probability. Field photos (#5) are the only route to calibration |
| S4 | Probabilistic environment (see below) | coherent realisations of tree objects (priors from species and diameter, updated by LiDAR) over hard occupancy | Only if S2 and S3 fall short on held-out observations |

**Engine change (small).** `solid_column.exact_line` already finds the chord through every crossed cell. For S2 the column becomes an interval, and the test becomes whether the line's height range over the chord meets that interval. For S3 the path length inside the interval is the chord length scaled by the share of the line's height range that falls inside it. Synthetic tests come first, covering:
- a line clear under a crown;
- a line through a trunk;
- a building behind a tree;
- sparse against dense crowns;
- accumulation along a path, and invariance to how the path is split;
- gap and unknown cells;
- reproducing S0 exactly when every interval starts at the ground.

**Tree-like cell (S1–S3).** A cell counts as tree-like if:
- more than 6 ft above ground;
- at least 50% multiple-return pulses;
- not inside a building footprint, once one is available.

Each tree-like cell is also flagged as either *supported* or *unsupported*. It is supported only if the inventory point or a crown base is evidenced; otherwise it is reported separately, never silently treated.

**Crown base (S2, S3).** This is the lowest height with a run of return density above a threshold, estimated in each cell and also across a 3×3 neighbourhood. It is *well observed* only where the pulse count is high and returns exist below the estimate. Otherwise the crown base is reported as unsupported, and S2 keeps the opaque column there.

**Eye inside.** An eye position under a crown base is no longer "inside the surface" in S2 and S3. That changes the fifth state's meaning, and the change will be reported, not folded into another class.

## The probabilistic environment: a hypothesis to test against the simpler models

Jack's direction (#11 comment, 23 Dec) is a *candidate*, not a commitment: a reusable 3D environment in which each tree is an object with uncertain geometry, and sightlines are queried against draws from it.

**Priors.** Species and trunk diameter give prior distributions for height, crown width and crown base, from the USFS Urban Tree Database (McPherson et al. 2016, PSW-GTR-253, with its raw data and equations) and i-Tree's allometry (GTR-NRS-200, Appendix 13).

**Checks on the priors before use:**
- Species and regional coverage: the closest UTD reference cities are Midwest or north-central.
- Diameter definition and units. The UTD uses DBH at 1.37 m; Madison's field is "diameter at the base of each tree", which is not the same.
- Residual spread. The published equations are point predictions, and the residuals must be turned into distributions.
- Fit or recalibrate on *well-observed local trees*, where crown top and base are clear in the LiDAR. Top returns are not assumed to be unbiased heights: aerial LiDAR tends to miss the apex.

**Evidence.** LiDAR returns are treated as observations of the tree through an explicit measurement process: pulse density, occlusion from above, return-detection limits. Unlisted trees (park, private) have no inventory record, so they get species-free priors and LiDAR-only evidence, flagged as such. Ambiguous matches between inventory points and LiDAR crowns stay ambiguous, as several candidate matches with weights, and are not forced.

**Representation.** Three are compared before choosing:
1. compact tree objects: trunk cylinder plus crown ellipsoid, with distributions over their parameters;
2. vertical bands per cell;
3. sparse voxels only where vegetation is plausible.

Hard occupancy (buildings, walls, ground) stays separate from vegetation occupancy, from attenuation, and from evidential support. Season is a separate attribute. Smoothing stays within a plausible crown and never crosses roads, walls or unobserved gaps.

**Spatial coherence.** A realised tree changes as a whole across its crown, so cells are never drawn independently.

**For scale.** A dense 7,500 × 7,500 × 60 grid is about 3.4 billion voxels before storing any values. Objects or sparse storage are the realistic options.

**Queries.**
- Stop at the first hard barrier.
- Integrate attenuation along the actual path within each realisation.
- Average transmission over coherent realisations, *not* exp(−mean optical depth), because Jensen's gap matters for patchy canopy.
- An occupancy probability is not an extinction coefficient, and how often an outcome appears across scenarios is not a calibrated visibility probability.

**Reuse.** The environment artifact is independent of target and observer (#4). It records its sources, priors, parameters, seeds and grid conventions.

**Ladder of models, all compared on the same held-out observations:**
1. Terrain only.
2. Opaque columns (S0).
3. Vegetation transparent (S1, a sensitivity).
4. A parsimonious crown and trunk model with fixed geometry (S2).
5. Fixed attenuation (S3).
6. The probabilistic environment (S4).

Choose the simplest adequate model, even if that defers S4.

## What is predicted, and how it is judged

**The predicted quantity, defined first.** It is the clearance of the single sightline to the current working target. For S3 and S4 it is modelled transmittance along that line. It is not recognition, not field uncertainty, and not yet the visible fraction of the landmark, which is a later extension.

**Errors that matter to someone using the atlas:**
- *false "visible" claims*: sending someone to a place with no view;
- *missed real views*.

Report both, as class or score agreement and as uncertainty coverage, plus how they change with observer position (±5 ft), eye height and season.

**Calibrated probability.** Calibration is claimed only if the observational event is defined ("the statue tip is visible to an unaided eye at 5.25 ft from this point, on this date") and reliability is checked with a proper scoring rule (Brier or log score) on independent data. Without that, values are labelled *scenario scores*.

**Field validation with #5.**
- *What each viewpoint records:* repeatable georeferenced viewpoints with photos, eye height, date, leaf state, which Capitol parts are visible, and how obstructed.
- *Where to sample:* both predicted-clear and predicted-blocked places, narrow corridors, parks, and building-blocked spots.
- *Washington Avenue:* include East and West Washington, but don't select only successful vistas.
- *Splitting the sample:* development and calibration sites are kept apart from held-out sites, and nearby viewpoints are split together so information doesn't leak between them.
- *Reporting:* sample size and uncertainty. A small photo sample is not population accuracy.

**Gate before any city-wide model.** State:
- what improves on the simpler models;
- what still fails;
- the resources needed;
- whether the evidence supports using it to discover views.

If it doesn't, the model stays experimental, and the report names the most valuable missing observation.

## Validation design, fixed before any results

**Windows.** Each is roughly 600 × 600 ft and gets a complete pass:
- East Washington Avenue, 1,000–2,500 ft;
- West Washington Avenue, 1,000–2,500 ft;
- James Madison Park shoreline, where trees face the lake;
- a building-blocked downtown block, where the answer should not change;
- an open plaza or street with no trees, also expected not to change.

**Rays.**
- The 19 named Slice 2 points.
- Points every 100 ft along both Washington Avenue centrelines, both sidewalks.
- A random land sample stratified by blocker type in S0.

**What gets reported for every window and ray:**
- class transitions from S0;
- the blocking evidence: return profiles and crown-base support;
- the parameter sensitivity (S3's κ and τ);
- cases where the new geometry is *less* plausible than S0, for example a hedge or a dense conifer treated as clear underneath.

## Feasibility (measured or estimated from saved runs)

- **Reading points.** Slice 2 read all 24 LAZ tiles in about 220 s for the whole surface. A window needs one to four tiles, and vertical profiles add a histogram per cell. Expected time is seconds to a minute per window; I'll measure it in stage 1.
- **Line calculation.** The exact engine runs at 0.10–0.23 ms per line. A 600 ft window is about 160,000 cells, so a few seconds on 12 workers per scenario, or a few minutes for an S3 parameter sweep.
- **Full area.** The S0 full run took 37.6 min on 12 workers, and S2 or S3 would cost a similar amount per scenario and parameter. No full-area run is proposed until the window results justify it.
- **Storage.** Vertical profiles at 20 height bands × 56 M cells as uint8 would be about 1.1 GB. Window-only storage is trivial.

## Proposed order (each stage reported before the next)

1. Vertical profiles and crown-base estimates in the five windows, plus inventory association: nearest point, date check, species. The same step checks UTD/i-Tree coverage of Madison's species and the diameter definition, and identifies well-observed trees for fitting.
2. The synthetic test suite for interval columns and transmission.
3. S1 and S2 on the windows and rays.
4. S3 sweep on the same windows. If S2 and S3 fall short on the development observations, prototype S4 on one window, with priors from step 1.
5. A recommendation on whether any scenario merits a full-area run, with the measured cost.

**Seasonal differences.** Leaf-on stays an explicit unobserved scenario.

**Multi-part Capitol visibility.** This stays a later, separate experiment.

**Field photos (#5).** Plan the photo and sightline checks with dated, leaf-off and leaf-on expectations stated in advance.

**Kept distinct throughout:**
- missing observations (gaps, unsupported crown bases);
- geometric obstruction (S0, S2);
- hypothetical transparency (S1, S3);
- calibrated probability, which nothing here provides.
