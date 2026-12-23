# Canopy experiment 1: hard/soft obstacles and a simple crown geometry (#11), 23 December 2026

**Status.** This is the first bounded experiment from the [vegetation proposal](vegetation-proposal.md), following the "Steering after independent Gemini critique" comment on #11. It covers four small windows only, with no full-area run. The exact solid-column result (`data/derived/solid_column/`) is the reference: it is read, never rewritten, and S0 here reproduces it cell for cell in every window. Nothing is published (#8). Every number below is a modelled scenario, not field truth. No calibrated probability is claimed.

## What was reused

- **Plan and categories.** The scenario ladder (S0/S1/S2), the vegetation-like proxy (top > 6 ft, at least 50% of raised returns from multiple-return pulses) and the fixed validation windows come from [vegetation-proposal.md](vegetation-proposal.md). The obstacle-type thresholds (<20% solid-like, 20–50% mixed) come from `solid_column.obstacle_type`.
- **Geometry.** The exact line geometry is `solid_column.exact_line`, called unchanged. The DEM, the gap-filled and gap-empty surfaces, the return counts and the cached LAZ are the Slice 2 inputs, checked against the reference manifest's hashes before every run.
- **Leads from earlier work.**
  - [slice2-surface-status.md](slice2-surface-status.md): West Washington ~2,500 ft and James Madison Park are blocked by an overhanging canopy extruded to the ground, which makes them obvious test points.
  - [gdal-vs-solid-column.md](gdal-vs-solid-column.md): 68% of GDAL/exact disagreements are at vegetation-like cells, mostly single-cell runs.
  - [slice2-validation-display.md §4](slice2-validation-display.md): the overhang/eye-band rule and the transparent bracket.
- **Data already gathered.**
  - The city street-tree pull of 23 December. It was incomplete: 6,000 of 6,552 records, so it was fetched again.
  - The OSM footprints and their alignment check (`buildings_overlay.py`, [combined-layers.md](combined-layers.md)).
  - The [product plan](product-and-technical-plan.md)'s pointer to a Dane County footprint service. That service turned out to be a third-party ArcGIS Online copy. The authoritative county server is used instead.
- **Constraints.** Rights constraints come from #8 and the release work in PR #14. The field protocol is #5 ([field-observation-plan.md](field-observation-plan.md)).
- The other branches (`slice-0-data-audit`, `release/issue-8`, `palette/stone-plum`) contain no vegetation work beyond what is on main.

## 1. Evidence audit (whole analysis area; `src/canopy_audit.py` → `data/derived/canopy/audit.json`)

### Building footprints

| | Dane County LIO (`dcimapapps.danecounty.gov` Buildings/MapServer/2) | OSM (23 Dec extract) |
|---|---|---|
| Features in the area | 4,637 (4,639 polygons), complete (paged; count matches) | 4,504 |
| CRS | native EPSG:7599, the analysis grid's own | WGS84, reprojected |
| Attributes | source (City of Madison 4,029, Dane County 589), FootprintType (Foundation 1,739 / Eave 1,302 / Uncoded 1,595), use, primary/accessory. **No height, no date, no per-feature edit date** | building tag; no date per feature |
| Raised share inside (> 8 ft above DEM) | 94.8%; best shift within ±3 ft is (0, 0) | 94.4% |
| Terms | Disclaimer: "intended for cartographic use, general spatial analysis … not intended for site specific analysis"; "fitness for use" rests with the user. No explicit licence for redistributing derivatives (#8) | ODbL, attribution and share-alike |

**Agreement.** The two sources agree on 7.06 M cells (IoU 0.81). Dane-only cells are 69% raised and OSM-only cells 65%, so each has outlines the other lacks or draws differently.

**Footprint types.** Foundation and Eave outlines align almost identically: 95% and 93% raised inside. The 0–1.5 ft ring just outside is still 61–63% raised, and the 1.5–3 ft ring 42%. Roof overhangs, adjoining buildings and trees beside walls all contribute. So the type field does not resolve overhangs at this resolution. The experiment dilates every footprint by one cell (1.5 ft).

**Inside does not mean roof.** 11% of raised cells inside Dane footprints (796,029 of 7.31 M) are mostly multiple-return, which means trees over roofs or complex roof edges. These cells are never opened: inside a footprint everything stays hard.

**Date or classification problems.** 46 footprints (≥ 20 cells) are less than half raised above 6 ft. These could be buildings demolished before the April 2024 survey, buildings built after it, low structures, or misdrawn outlines.

**Outside does not mean vegetation.** Outside both footprint sets (dilated 3 ft), 154,872 land cells are > 8 ft and < 20% multi-return. That includes 194 connected solid-like areas of at least 200 ft² (55,162 cells): unmapped hard obstacles such as structures, walls and signs. They stay opaque in every vegetation scenario.

### City of Madison street trees (`OPEN_DATA/MapServer/0`)

**Records and terms.** The complete pull returned 6,545 records, against 6,547 reported by the count query (fetched 23 Dec 16:45 UTC). The schema has species, *diameter at the base* (not DBH), status, inventory and inspection dates, and growth space. It has **no height**. Terms: the City Data Policy disclaims warranty and reserves IP rights but grants no explicit licence (#8).

**Not trees.** 183 records are planting sites, not trees: Vacant, TBD, NR, Cancelled or Unknown. 175 have zero or missing diameter, and 8 are not active. That leaves **6,348 trees**, of which only 33 are conifers.

**Dates.** 63% have an inventory date after the April 2024 survey. An inventory date is not a planting date, so these records can't be compared one-to-one with the survey.

**Association with the LiDAR** (a vegetation-like cell within 6 ft of the record):

| Base diameter | 0–4 in | 4–8 in | 8–16 in | 16–24 in | > 24 in | all |
|---|---|---|---|---|---|---|
| Associated | 72% | 95% | 99% | 99% | 100% | 91% |

Unassociated small trees are consistent with planting after April 2024, or with crowns too small to register, but the data can't distinguish these. Inventory before or after the survey makes little difference: 92% against 90%. 10% of trees have another record within 20 ft, so a crown can't be assigned to one tree there.

**Observed top heights.** These are the highest return within 6 ft, for unambiguous deciduous records with no other record within 20 ft (p10 / p50 / p90):

| Base diameter | Top height |
|---|---|
| 4–8 in | 14 / 21 / 33 ft |
| 8–16 in | 24 / 34 / 46 ft |
| 16–24 in | 36 / 46 / 58 ft |
| > 24 in | 46 / 57 / 67 ft |

These are leaf-off highest returns, not unbiased tree heights.

**Coverage.** Only 23% of vegetation-like land cells (1.22 M of 5.18 M) lie within 20 ft of any inventory record. Park and private trees are absent, so the inventory can corroborate the LiDAR, not replace it.

## 2. Method of the ablation (`src/canopy.py`, `src/canopy_experiment.py`)

**Held fixed.** Everything matches the full-area exact run: target (statue tip working target), 5.25 ft eye on the bare-earth DEM, curvature/refraction 0.857, the 1.5 ft grid, the gaps filled / gaps empty scenarios (unknown where they disagree), and the exact chord-by-chord line engine. Only the obstacle geometry changes.

**Evidence categories per cell.** Every kept return is read from the cached LAZ, not only the highest.

| Category | Rule |
|---|---|
| footprint | inside a Dane footprint dilated 1 cell. Hard, never opened |
| vegetation-like | outside footprints, top > 6 ft, ≥ 50% of raised returns from multiple-return pulses |
| supported clearance | a vegetation-like cell with at least 1 return within 1 ft of the DEM in the cell and at least 3 in its 3×3 neighbourhood. Those pulses reached ground level, which is positive evidence of an opening. Otherwise *unsupported*: no clearance claimed |
| crown base | the lowest non-ground return above 1 ft in the 3×3. This is conservative: lower material next door lowers it |
| solid-like, mixed, low, gap | as in S0. Never opened |

**Scenarios.** In every scenario except T, gap cells keep the S0 gap rules.

| | Obstacles |
|---|---|
| T | terrain only (DEM), on the exact engine |
| H | footprints as S0, everything else at the DEM. An ablation: it also removes unmapped hard obstacles and gaps |
| S0 | opaque columns (the reference) |
| S1 | vegetation-like cells transparent; everything else as S0 |
| S2 | supported vegetation-like cells occupy [crown base, top], opaque; a trunk (the whole cell, solid) at each active inventory tree |
| S2t | S2 plus a presumed trunk cell at every LiDAR crown apex: a 5×5 local maximum above 15 ft, for unlisted trees |
| S2w | S2 with the crown base and support taken over 5×5 (at least 5 ground-level returns) |
| S2s | S2 with *strict* support: at least 5 ground-level **and** at least 5 obstacle returns in the 3×3, so a lone high return over bare ground stays solid |

**Engine.** A crossed cell blocks if the line's height range over its chord meets [bottom, top], or if the line passes below the DEM there. **Eye inside** is true when the eye lies within the observer cell's occupied interval. Under an opened crown it is not inside: that is a change of state meaning, reported as transitions.

**Shortcut.** Every scenario only removes or shrinks S0 obstacles, so only S0-non-visible lines were recomputed. This was checked directly on 300 S0-visible lines per window and scenario: 0 violations.

**Windows.** The rules were fixed before any result:
- **East and West Washington.** OSM centrelines buffered 100 ft, at 1,000–2,500 ft from the target.
- **James Madison Park.** The OSM polygon, clipped to the area.
- **Downtown block.** A 400 ft square 900 ft from the target, at the cardinal bearing with the largest footprint share (W, 52%), as a building-blocked control.

**Synthetic tests.** `tests/test_canopy.py` has 14 tests:
- clear under a crown; blocked by its trunk; blocked by a building behind;
- a line through and over a crown;
- a ground hump under an opened cell;
- an independent dense sampler: never blocks when the exact test is clear, and agrees on more than 97% of lines;
- bottoms at −inf reproduce `exact_line` hit for hit;
- nesting S1 ⊆ S2 ⊆ S0, and only supported vegetation is opened;
- support needs ground returns; strict support needs a sampled crown;
- eye-inside semantics;
- invariance to cell size for a uniform crown slab.

**Not yet covered by tests.** Sparse against dense crowns and path-length accumulation (transmission) belong to a later S3. Transmission was not run.

## 3. Results (`data/derived/canopy/experiment.json`, `report.json`)

**Checks.**
- In all four windows, S0 equals the reference for both gap scenarios and the five-state class.
- Exact-engine terrain T agrees with the Slice 1 terrain classes on 99.8–100% of cells. The engine difference is largest at James Madison Park: 421 cells that Slice 1 calls visible are blocked exactly, out of 187,670.

**Cost.** The four windows took 4 min 15 s on 6 workers, under the compute lock. That covers 570,061 cells and about 8.0 M lines; reading the LAZ took 0.5–2 s per window (19.6 M returns). Peak RSS was 1.4 GB.

**Land classes** (visible / blocked / unknown / eye inside, % of window land):

| | East Washington (172,635) | West Washington (137,682) | James Madison Park (187,670) | Downtown block (71,022) |
|---|---|---|---|---|
| T terrain | 99.9 / 0.1 / 0 / 0 | 100 / 0 / 0 / 0 | 97.4 / 2.6 / 0 / 0 | 100 / 0 / 0 / 0 |
| H footprints only | 54.2 / 24.5 / 0.8 / 20.4 | 70.2 / 13.1 / 1.1 / 15.6 | 61.1 / 36.7 / 1.0 / 1.3 | 22.8 / 23.5 / 1.3 / 52.3 |
| **S0 reference** | **28.1** / 42.1 / 1.0 / 28.7 | **15.4** / 42.4 / 2.2 / 40.0 | **3.6** / 73.7 / 0.3 / 22.4 | **6.6** / 33.0 / 2.0 / 58.5 |
| S1 vegetation transparent | 47.0 / 28.6 / 2.4 / 22.0 | 45.8 / 20.8 / 15.9 / 17.5 | 37.0 / 49.6 / 11.6 / 1.8 | 13.1 / 30.3 / 3.6 / 53.1 |
| S2 crown interval | 32.7 / 42.7 / 1.4 / 23.3 | 20.9 / 54.9 / 3.8 / 20.5 | 4.8 / 90.6 / 0.6 / 4.0 | 7.7 / 35.8 / 2.3 / 54.2 |
| S2s strict support | 31.0 / 44.3 / 1.2 / 23.4 | 18.7 / 57.4 / 3.1 / 20.8 | 4.6 / 90.7 / 0.5 / 4.2 | 7.3 / 36.0 / 2.2 / 54.4 |
| S2t apex trunks | 30.7 / 44.5 / 1.3 / 23.5 | 18.8 / 57.2 / 3.0 / 21.0 | 4.4 / 90.7 / 0.5 / 4.4 | 7.5 / 35.9 / 2.3 / 54.4 |
| S2w 5×5 base | 31.6 / 42.9 / 1.3 / 24.2 | 19.5 / 55.2 / 3.4 / 21.8 | 4.5 / 89.8 / 0.5 / 5.3 | 7.4 / 35.3 / 2.1 / 55.1 |

**Blocker evidence for S0-blocked lines** (gaps filled; every blocking cell on each line traced):

| | E Wash | W Wash | JMP | Downtown |
|---|---|---|---|---|
| S0-blocked lines | 73,682 | 59,318 | 138,450 | 23,756 |
| Blocked only by vegetation-like cells | 36% | 44% | 40% | 13% |
| No vegetation-like blocker | 30% | 5% | 0.2% | 44% |
| Only footprints (+terrain) | 12% | 0.1% | 0.1% | 16% |
| Nearest blocker within 100 ft of the eye | 78% | 92% | 63% | 95% |
| Of the vegetation-only lines, opened by S2 / S2s / S2t | 24% / 15% / 14% | 21% / 13% / 13% | 3% / 2% / 2% | 18% / 12% / 15% |

"Blocked only by vegetation-like cells" is also exactly the share S1 opens.

### What this says

1. **Most of the solid-column surface's extra blocking along both Washington corridors is due to tree-like cells.** Removing them (S1) raises visible land from 28% to 47% on East Washington and from 15% to 46% on West Washington.
   - S1 is a sensitivity, not a bound.
   - West Washington's S1 unknown also jumps to 16%. Gap cells keep their gap-filled heights, which were borrowed from the now-transparent trees, so this is a gap-rule interaction, not new information.
2. **A crown-base geometry recovers only a fifth to a quarter of that, and much less with stricter evidence.**
   - Visible land rises 28.1 → 32.7% on East Washington and 15.4 → 20.9% on West Washington. With strict support (S2s) the gains are 31.0% and 18.7%.
   - The sight line rises only about 0.15–0.35 ft per ft. With crown bases at a median of 17–29 ft (below), it passes *under* a crown only within roughly the first 30–100 ft. Beyond that it goes *through* crowns.
   - For lines blocked only by vegetation, the nearest S2 blocker is a median 70–74 ft from the eye on the Washington corridors, against 28–38 ft in S0.
   - Whether those views exist therefore depends on how porous leaf-off crowns are (S3), not on clearance. That is not identifiable from these data without field observations.
3. **The S2 gain is fragile.**
   - Strict support reclassifies only 1–5% of supported cells, yet removes 22–39% of S2's openings. Presumed apex trunks do about the same.
   - So many S2 openings pass under cells sampled by one or two high returns over bare ground: crown tips, possibly wires. These are exactly the cells where evidence of an empty column is weakest.
4. **Under the canopy, S2 mostly changes "eye inside" into an answer, and that answer is usually "blocked".**
   - S0 "eye inside" → S2 blocked: 7,804 cells on East Washington, 24,332 on West Washington, 33,851 at James Madison Park. → visible: 1,491, 2,070 and 569.
   - At James Madison Park, S2 blocked land rises from 74% to 91%. The park's interior, read as inside the canopy under S0, becomes "under the canopy, view blocked by other crowns".
   - This is a semantic change, not a gain in visibility.
5. **Hard obstacles are not only footprints.**
   - H (footprints only) gives much more visibility than S1: 54% against 47% on East Washington, and 70% against 46% on West Washington.
   - The difference is unmapped solid-like and mixed cells, gaps and unsupported cells.
   - The West Washington ~2,500 ft named point is blocked in every vegetation scenario, by mixed (20–50% multi-return) and gap cells, but visible in H.
6. **Controls.**
   - The downtown block changes little: S2 +1.1 points. 44% of its blocked lines have no vegetation blocker.
   - The tree-covered park is where S2 is *least* useful: it opens 3% of its vegetation-only lines.
   - Both points fixed in advance are unchanged:
     - East Washington ~1,000 ft: visible in every scenario.
     - James Madison Park's point: blocked in all of S0–S2.

**Vertical evidence.**

| | E Wash | W Wash | JMP | Downtown |
|---|---|---|---|---|
| Crown base, supported cells (p10 / p50 / p90, ft) | 3.2 / 19.1 / 32.7 | 8.2 / 29.2 / 44.2 | 7.8 / 17.4 / 31.2 | 2.7 / 17.6 / 27.1 |
| Share of supported bases above the eye (5.25 ft) | 83% | 93% | 93% | 82% |
| Crown tops, supported (p50) | 30 ft | 45 ft | 35 ft | 27 ft |
| Unsupported, as a share of vegetation-like cells | 3.3% | 6% | 4% | 2% |

- **Sampling is thin.** The windows have 1–5 returns per cell (p50 2–4). Supported cells have a median of 18–30 ground-level and 18–25 obstacle returns in their 3×3.
- **Returns in supported vegetation-like cells** (downtown block): 50% are at ground level and under 1% are at 1–6 ft. Most of the rest are at 12–45 ft.

**Representative rays** (`traces.json`, `fig_traces.png`). Sixty traced rays, 3 per group and window, randomly chosen within each group:
- **Openings by S2.** These mostly pass 10–20 ft above ground under cells whose only non-ground returns are at 25–42 ft, with 2–5 ground returns.
- **Under-crown observers.** Points on the sidewalk under street trees, crown bases 21–49 ft.
- **Still blocked in S2.** Low branches or shrubs (base 1.8–2.9 ft) next to the eye, or crowns met 50–120 ft out.
- **Blocked in every scenario.** Footprints 100–275 ft out, mixed or solid-like cells, unsupported crowns.
- **Unknown in S2.** Every sampled S0-blocked → S2-unknown ray is held only by gap cells (no kept return) inside or beside a canopy.

**Cases where S2 is less plausible than S0.**
- Thin high returns treated as crown bottoms. Real lower branches may be unsampled.
- One-cell trunks: 1.5 ft wide, against base diameters of a few inches to 2 ft.
- Unlisted trees have no trunk at all in S2. S2t's apex trunks are too many (219–959 per window).
- A slanted pulse's ground return is evidence for a column displaced by up to about 0.35 × height. At ±20° scan angle and 20 ft that is about 7 ft, so the per-cell "column" is not strictly vertical.

## 4. Limitations

- Leaf-off April 2024 structure only. S2 is not an upper bound on summer visibility, and nothing here is evidence about leaf-on.
- The vegetation-like proxy is not a label. Wires, sign gantries and roof edges can be multi-return. Large leaf-off trees can be "mixed" and so stay opaque.
- Aerial pulse geometry does not measure horizontal transmission. A missing return is never read as transparency, but a few ground returns are weak evidence that a 20 ft column is empty.
- Footprints are undated, without heights, under a disclaimer-only licence. The street-tree inventory is street trees only, its dates are not planting dates, and its diameter is at the base.
- "Visible" is clearance of one line to the statue-tip working target. It is not recognition, not landmark extent (#13), and not an accuracy figure. No field observations exist yet (#5).
- Four windows chosen by rule are not a population sample. Distances and corridors are correlated.

## 5. Recommendation and next steps

- **No full-area run.** S2 changes the Washington corridors by +3 to +6 points of land, and less under stricter evidence. Its gains hinge on thinly sampled cells. The large remaining effect (S1 − S2) is through-crown porosity, which these data cannot calibrate.
- **Hard-obstacle model next (#12, "terrain + buildings").** It should be built from footprints *and* solid-like, mixed and unsupported cells, not footprints alone. It is defensible as "terrain + hard obstacles", and H shows how much an unmapped-structure omission would overstate.
- **Field checks first, before S3 or S4.** Run the #5 protocol at a stratified handful of East/West Washington and park points from this run's own categories: S0-blocked/S2-visible, S2s-blocked, and under-crown. Split by block into development and held-out sets. The most valuable missing observation is whether people actually see the Capitol through leaf-off crowns 50–200 ft away. That decides between S1-like and S2-like behaviour.
- **Possible S3.** A small S3 sweep on these windows (κ, τ as declared scenario scores) only after some development observations exist. Keep `canopy.py`'s interval engine; it extends to per-cell path length.
- **Small data improvements.**
  - Request the swath/scan-angle data (the delivery has swath files) to correct slanted-pulse support.
  - Ask the city whether planting dates exist.
  - Raise the Dane County and city licence questions under #8.

## 6. Literature questions for ChatGPT/Gemini

Please give sources with DOIs. I have not cited papers from memory.

1. How is the horizontal (near-ground, oblique) optical transmission of leaf-off deciduous urban tree crowns measured or modelled? Are there published horizontal gap-fraction values by species group or crown density for winter crowns?
2. Can airborne discrete-return LiDAR at about 10–20 pulses/m², leaf-off, estimate crown base height of individual urban trees? What are its biases (missed low branches, apex underestimation) and the typical errors against field measurements?
3. How should a voxel or column be judged "empty" from aerial pulses? What is the probability that a branch of a given diameter in a 1.9 m² column goes undetected by about 20 pulses that reached the ground? (Detection thresholds; footprint size, with AMAPVox/Pimont-style estimators for PAD and their uncertainty.)
4. Are there validated methods that use leaf-off airborne LiDAR to predict *leaf-on* visibility or occlusion, or seasonal differences in street-level sightlines?
5. What does the urban visibility/viewshed literature (e.g. Bartie et al. and successors) report on the effect of modelling vegetation as solid, transparent, or porous on viewshed accuracy against photos or field checks? What validation designs were used?
6. Which allometric relations from the USFS Urban Tree Database / i-Tree link *base* or *root-collar* diameter (not DBH) to height, crown base and crown width for the common Madison street genera: Gleditsia, Acer, Ulmus, Fraxinus, Tilia, Malus, Celtis, Syringa, Pyrus, Gymnocladus, Ginkgo? What are the residual spreads and the nearest reference cities?
7. Which features separate wires, sign gantries and roof edges from tree crowns in unclassified discrete-return LiDAR (return number patterns, linearity, intensity)? What accuracy is achieved in dense downtown settings?
8. Is there published guidance on converting a uniform-scan airborne point cloud into directional (horizontal) occlusion probabilities, including scan-angle effects?
9. How large is sightline error from treating trunks as absent or as a grid cell? Are there studies of trunk occlusion for pedestrian views along tree-lined streets?
10. Which proper scoring rules and reliability analyses are used for binary visibility predictions validated with geotagged photos? What minimum sample sizes and spatial blocking are recommended?

## Reproduce

```sh
scripts/in-container.sh python -I src/canopy_sources.py      # fetch footprints and street trees (data/raw/, untrusted)
scripts/in-container.sh python -I src/canopy_audit.py        # ~20 s, whole area, saved rasters only
scripts/in-container.sh python -I src/canopy_experiment.py   # ~4 min, four windows, 6 workers
scripts/in-container.sh python -I src/canopy_report.py       # summaries and figures
```

Outputs go to `data/derived/canopy/`, which is gitignored and not for publication:
- `audit.json`, `experiment.json`, `report.json`, `traces.json`;
- per-window `.npz` files;
- `fig_<window>.png` and `fig_traces.png`.
