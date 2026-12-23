# Hard-obstacle experiment: scope (#11, #12), 23 December 2026

**Status.** This is the scope for a small experiment, plus **one feasibility window**. There is no full-area run, no transmission or porosity calibration, and nothing is published (#8).

- **The model.** Terrain plus *hard* obstacles: building footprints, plus the solid-like, mixed and unsupported cells that the [canopy experiment](canopy-experiment.md) showed footprints miss.
- **Ambiguity is never resolved silently.** Every case the data cannot settle has its own class. It is carried as a pair of bracketing scenarios, plus an explicit gap rule.
- **The reference is untouched.** The exact solid-column result is read only. The completed canopy outputs and manifests are not modified.
- **The predicted quantity is unchanged.** It is clearance of the single sightline from a 5.25 ft eye to the statue-tip working target, on the same grid and exact engine. It is not recognition, not landmark extent (#13), and not an accuracy figure.

## 1. Feasibility check: West Washington only

*This is a feasibility check, not a result of the experiment. It is one window, and it was run before the decision rules in §6 were written, so West Washington cannot count as confirmatory evidence for them (§5).*

The run was `src/hard_obstacle_pilot.py --window west_washington`:
- under the compute lock;
- 6 workers, 100 s, of which 96 s were lines;
- 275,364 S0 lines plus 231,672 per added scenario;
- peak RSS 0.70 GB.

**Checks, all passed:**
- S0 equals the solid-column reference for both gap scenarios.
- S0, T, H, S1 and S2 equal the canopy run cell for cell.
- The shortcut had 0 violations on 300 S0-visible lines × 12 scenarios.
- Each strictly nested pair had 0 nesting violations (§3). The dilation variants are only approximately nested: 962 and 350 lines are discussed in §4.

Land classes in % (visible / blocked / unknown / eye inside), with 137,682 land cells:

| Scenario | Visible | Blocked | Unknown | Eye inside |
|---|---|---|---|---|
| T terrain | 99.9 | 0.1 | 0 | 0 |
| H footprints only (canopy) | 70.2 | 13.1 | 1.1 | 15.6 |
| **HA_g** assured hard, gaps re-bounded | **67.8** | 13.6 | 2.6 | 16.0 |
| HA assured hard, S0 gap fill | 49.9 | 13.5 | 20.6 | 16.0 |
| S1 vegetation transparent (canopy) | 45.8 | 20.8 | 15.9 | 17.5 |
| **HB_g** broad hard, gaps re-bounded | **34.4** | 44.2 | 2.5 | 18.9 |
| HB broad hard, S0 gap fill | 30.1 | 44.1 | 7.0 | 18.9 |
| S2 crown interval (canopy) | 20.9 | 54.9 | 3.8 | 20.5 |
| S0 opaque columns (reference) | 15.4 | 42.4 | 2.2 | 40.0 |

**What the one window says:**

1. **The bracket is wide.** Visible land is 34–68% depending on how the ambiguous classes are treated: 33 points with gaps re-bounded, 20 points with the S0 gap fill. The data alone don't determine a terrain-plus-hard-obstacles answer on West Washington.
2. **One class dominates the bracket.** Of the 43,691 lines blocked in HB_g but not in HA_g (gaps filled), 40,250 involve a vegetation-like cell without clearance support. For 30,178 of them (69%), it is the *only* ambiguous blocker.
   - Those cells are only 1,949 of the window's 137,682: dense crowns, or places sampled too thinly to show ground beneath.
   - The other ambiguous classes are each the sole ambiguous blocker for 2% or less of the bracket lines: small solid-like areas (867), trunk cells (854), mixed cells (600) and low cells (119).
3. **The gap rule is a first-order assumption.** The S0 "gaps filled" rule takes a gap's height from its tallest neighbouring return. Next to removed crowns, the gap then carries the crown's height. That makes 20.6% of HA unknown; re-bounding gaps from kept cells only brings it to 2.6%. On HA, 24,588 cells go from unknown to visible.
   - This is the same interaction behind S1's 15.9% unknown in the canopy run.
4. **The footprints-only ablation overstates less than the canopy summary implied, once gaps stop borrowing tree heights.**
   - H is 2.4 points above HA_g. That gap is the large unmapped solid-like areas plus kept gaps.
   - The much larger H − S1 difference (24 points) comes from unsupported crowns, gap borrowing, mixed cells and trunks.
   - **The canopy doc's finding 5 still holds**: hard obstacles aren't only footprints. Now it is apportioned: on this window, the unmapped *assured* hard obstacles are small, and the ambiguous unsupported crowns are large.
5. **Alignment and roofs matter little here.**
   - Footprint dilation of 0 against 2 cells moves HA by 1.2 points and HB by 0.2.
   - Capping mostly multiple-return footprint cells at their building's median roof height gains 0.1 points.
6. **The named point.** West Washington ~2,500 ft is visible in HA_g and blocked in HB_g. Its answer depends on the ambiguous classes; in HA, the S0 gap fill makes it unknown.

Outputs (gitignored, not for publication):
- `data/derived/hard_obstacles/pilot_west_washington.json`
- `data/derived/hard_obstacles/pilot_west_washington.npz`

## 2. Obstacle classes and evidence rules

The base categories are `canopy.categories`, unchanged: a footprint dilated 1 cell, vegetation-like ≥ 50% multiple-return, solid-like < 20%, and mixed in between. The thresholds are the canopy experiment's. Refinement is in `src/hard_obstacles.refine`.

| Class | Evidence rule | Why it is or isn't ambiguous | HA (assured) | HB (broad) |
|---|---|---|---|---|
| Footprint | inside a Dane footprint (dilated), top > 3 ft | A drawn outline *and* raised returns. A footprint over unraised ground stays at the DEM, so a demolished or misdrawn outline doesn't block | S0 column | S0 column |
| Footprint, mostly multi-return | as above, ≥ 50% of raised returns multi-return | Tree over roof, or a complex roof edge. The roof exists; the height above it may be foliage | S0 column; HA_cap caps it at the building's median roof | S0 column |
| Large solid-like | outside footprints, top > 6 ft, < 20% multi-return, connected area ≥ 200 ft² | Unmapped structures: walls, newer buildings, large signs | S0 column | S0 column |
| Small solid-like | as above, area < 200 ft² | Vehicles (transient), poles, signs, wall stubs, or roof edges just outside an outline | DEM | S0 column |
| Mixed | outside footprints, top > 6 ft, 20–50% multi-return | Large leaf-off trees, structures with vegetation, wires | DEM | S0 column |
| Vegetation-like, unsupported | vegetation-like with too few ground-level returns to evidence an opening | No evidence for or against a hard object beneath | DEM | S0 column |
| Low | 3–6 ft above the DEM | Hedges, cars, fences, low walls | DEM | S0 column |
| Inventory trunk | an active street-tree record in a vegetation-like cell | The trunk is real and hard. The crown above it is not hard | DEM | ground to the crown-base estimate (S0 if none) |
| Vegetation-like, supported | vegetation-like, pulses reached ground in the cell and neighbourhood | Soft. Removed in both: this model makes no foliage claim | DEM | DEM |
| Gap | no kept return | Unknown content | S0 gap rules; **_g variant**: re-bounded from kept cells | as HA |
| Not raised | ≤ 3 ft | Ground clutter | S0 (≈ DEM) | S0 (≈ DEM) |

**Not used:**
- **Inventory dates.** They are not planting dates, so they cannot say whether a tree stood in April 2024. Trunks are neither switched off for "after the survey" nor added for records over cells with no vegetation return. Such a trunk can't be added above the S0 column without breaking nesting, and the survey saw nothing there.
- **Unlisted trees.** Park and private trees get no trunks. The canopy experiment's apex trunks (S2t) were far too many to be credible.

**Nesting** (tested in `tests/test_hard_obstacles.py`, and checked on every line of the window):

HA_cap ⊆ HA ⊆ HB ⊆ S0 and S1 ⊆ HB in obstacles, and the _g variants ⊆ their parents. So visibility nests the other way, and each scenario can be computed only on S0-non-visible lines.

## 3. How ambiguity is carried

- **Two brackets × two gap rules.** These are HA, HB, HA_g and HB_g. A cell's answer is reported as:
  - visible in all four;
  - blocked in all four;
  - *depends on the ambiguous classes*: HA visible, HB blocked;
  - *depends on the gap rule*;
  - unknown under S0's two gap scenarios;
  - eye inside.

  These are not merged. If a hard-obstacle layer is ever proposed for #12, "depends on ambiguous classes" is a class of its own, not a colour blend. HA and HB are assumptions, not bounds on reality, in the same sense as the gap scenarios.
- **Per-class attribution.** For every line in the bracket, the blocker bitmask records which ambiguous classes block it, and whether a class is the sole ambiguous blocker. This shows which ambiguity matters and where data or field effort would narrow it.
- **The unsupported class gets split before the experiment** (pre-registered, not yet coded):
  - *dense-unsupported*: ≥ 5 obstacle returns in the 3×3 and no ground-level return in the cell, i.e. a dense crown;
  - *sparse-unsupported*: fewer returns, i.e. sampling-limited.

  This is reported through attribution only, with no new bracket.

## 4. Alignment and completeness

- **Footprint alignment.** The audit gave a best shift of (0, 0) within ±3 ft, and 61–63% of the 0–1.5 ft ring outside is raised. The experiment runs dilations of 0, 1 and 2 cells (HA_d0/HA/HA_d2, HB/HB_d2) as a buffer sensitivity.
  - These are only approximately nested. When ring cells become footprint, the remaining solid-like areas are re-split by area. That produced 962 and 350 non-nested lines on West Washington, out of 275,364 per scenario.
  - A per-building shift study is only triggered by rule R3.
- **Footprint completeness and dates.** The Dane layer has no capture date per feature (#8 doc). The evidence rules carry the consequences:
  - an outline with no raised returns doesn't block;
  - a structure in the LiDAR without an outline is large solid-like (assured) or small solid-like (ambiguous).

  The audit's 46 mostly-unraised footprints and 194 unmapped solid-like areas ≥ 200 ft² are reported per window. An optional completeness sensitivity, run only if cheap, uses Dane ∪ OSM footprints (HA_u).
- **Overhangs.** Foundation and eave outlines behaved alike in the audit. The 1-cell dilation plus the multi-return class carry overhangs. The type field is not used.
- **Trees.** Street trees only. Base diameter and DBH disagree between the layer and the portal item ([dataset-terms-footprints-trees.md](dataset-terms-footprints-trees.md)). Diameter is not used: a trunk is one cell.
- **Crop edges.** The gap re-fill runs on the window crop, padded 12 cells, against Slice 2's 40-cell growth. Gaps near the crop edge with no return within 2 cells may be bounded differently than on the full grid. The experiment reports how many window gap cells are within 40 cells of the crop edge.

## 5. Windows and comparisons

- **Windows.** The four canopy windows, by the same rules, for comparability: East Washington, West Washington, James Madison Park and the downtown block.
  - **Confirmatory:** East Washington, James Madison Park and the downtown block.
  - **West Washington is reported, but flagged as seen** (§1), and it doesn't count towards the decision rules.
- **Comparisons**, on the same cells, engine, gap scenarios, target and eye:
  - T, H, S0, S1, S2 and S2s. These are recomputed and must equal the canopy npz;
  - HA_d0/HA/HA_d2/HA_cap/HA_g, HB/HB_d2/HB_g, plus HA_u if run.
- **Reported:**
  - transition tables between pairs: S0 → HB_g, HB_g → HA_g, HA → HA_g, H → HA_g;
  - the named points;
  - 3 traced rays per bracket group;
  - the refined class inventory.
- **No field observations are used or tuned against.** Bracket-disagreement cells (HA_g visible, HB_g blocked) on East and West Washington are offered to the #5 field pilot as a stratum. That pilot does the block split, the access review and the held-out handling; held-out observations are never read back into these rules.

## 6. Pre-registered metrics and decision rules

These are written before East Washington, James Madison Park and the downtown block are run. The thresholds are judgement calls, set after seeing West Washington, which is why that window is excluded.

| | Metric (per confirmatory window, % of land) | Rule |
|---|---|---|
| R1 | Bracket width W = visible(HA_g) − visible(HB_g) | **W ≤ 5** in all three: the hard model is data-determined there. Propose to Jack a local #12 candidate layer with a bracket class, and more windows. **5 < W ≤ 15**: report as a bracket only. **W > 15** in any window: no single "terrain + hard obstacles" answer. The next step is field evidence (#5) at bracket cells plus the unsupported split, not more modelling |
| R2 | Share of bracket lines whose sole ambiguous blocker is class c | ≥ 50% for one class: that class is the data target. For unsupported vegetation, request the swath/scan-angle data and run the dense/sparse split. For small solid-like, check for vehicles against a second epoch, if one exists. For mixed, look at wire and gantry features |
| R3 | \|visible(HA_d0) − visible(HA_d2)\| | ≤ 2 points: a 1-cell dilation is adequate. > 2: a per-footprint registration study before any layer |
| R4 | visible(HA_cap) − visible(HA) | ≤ 1 point: keep multi-return footprint cells hard. > 1: carry HA_cap as a further bracket |
| R5 | \|visible(HA_g) − visible(HA)\| and the unknown share | > 5 points: the gap rule must be a stated, displayed assumption in any hard layer. Neither rule is presented as correct |
| R6 | visible(H) − visible(HA_g) | ≥ 2 points in any window: footprints-only is rejected as a hard-obstacle model. < 2 everywhere: footprints-only is an adequate *assured* approximation. The bracket still applies |

**Also reported, with no rule attached:**
- the eye-inside share and its transitions (a semantic state, not a gain);
- the named-point classes;
- cost.

**What would change the plan:**
- R1 ≤ 5 everywhere would make a hard-obstacle layer worth preparing for Jack's review.
- R1 > 15 again would move effort to the field pilot and the unsupported-crown evidence.
- R3 failing would put footprint registration ahead of both.

## 7. Cost

**From the canopy timings, measured under the lock:**
- The four windows × 8 scenarios took 4 min 15 s on 6 workers, at 1.4 GB peak (James Madison Park is the largest, with 111 s of lines).
- The pilot's 13 scenarios cost 1.75× the canopy run on West Washington (96 s against 55 s of lines).

**The experiment:**
- 14–15 scenarios on four windows: **about 8–10 min on 6 workers, ≤ 1.6 GB peak**, plus a few seconds of LAZ reading per window.
- Traces and the report add about a minute.

**Not proposed: a full-area hard-obstacle run.** The S0 full run took 37.6 min on 12 workers per scenario, so each bracket and gap rule would cost about that. Under R1, a full run is only worth considering after W ≤ 5 and Jack's decision.

## 8. Risks

- **Threshold choice after one look.** The pilot informed the thresholds. This is mitigated by excluding West Washington from the decision and by stating the rules here first. The risk remains for the choice of classes.
- **Brackets read as bounds.** HA and HB are assumption sets. Reality can lie outside them: a hard object inside a "supported" crown cell, or a vehicle that has since moved.
- **The supported/unsupported rule decides the class that dominates the bracket.** It uses near-vertical pulses only. Slanted pulses displace the evidence by up to about 0.35 × height (canopy §3).
- **Vehicles.** April 2024 vehicles are in the LiDAR as small solid-like cells: hard but transient. The bracket carries them, but a layer would need to say so.
- **Gap re-fill and crop edges** (§4). The re-fill is a new rule, applied in a small window only.
- **Windows are not a population sample.** They are four rule-chosen windows, with correlated distances and corridors.
- **Rights.** Footprints and trees are local-only until #8 has written answers ([dataset-terms-footprints-trees.md](dataset-terms-footprints-trees.md)). No derived image leaves private review.

## Reproduce

```sh
scripts/in-container.sh pytest -q tests/test_hard_obstacles.py
scripts/in-container.sh python -I src/hard_obstacle_pilot.py --window west_washington \
    --canopy-npz data/derived/canopy/west_washington.npz          # ~2 min, 6 workers
```

The driver needs the canopy inputs: `data/derived/canopy/footprints_dane_1.5ft.tif`, `data/raw/dane_buildings/`, `data/raw/street_trees_full/` and `data/raw/osm/`, plus Slice 1, Slice 2 and the solid-column outputs. In this session they were read-only links to the canopy worktree and the main checkout, mounted read-only into the container.
