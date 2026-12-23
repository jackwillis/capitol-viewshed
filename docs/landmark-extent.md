# The Capitol as an extended landmark: partial visibility (#13) — 23 December 2026

**Status.** A bounded research experiment. **No model layer, map or point query changes**: the statue-tip baseline (`solid_column.exact_line` to x 821170.33, y 482830.98, z 1208.46 ft over the capped surface) is computed exactly as before and only read here. Nothing here is a field observation. Every derived file stays in `data/derived/landmark_extent/` (gitignored, #8). Nothing in this note is a probability of recognition, a measure of beauty or a precinct treatment (#12); the product idea of marking Capitol Square favourably stays a separate, labelled product interpretation and is not implemented as line of sight.

## Reproduce

```sh
scripts/in-container.sh python -I -m pytest -q tests/test_landmark_extent.py   # synthetic fixture, 13 tests
scripts/in-container.sh python -I src/landmark_extent.py                 # audit + 55 viewpoints (~45 s)
scripts/in-container.sh python -I src/landmark_extent.py --sensitivity   # 13 one-at-a-time variants (~50 s)
scripts/in-container.sh python -I src/landmark_extent.py --window        # 1,000 ft Square window (~12.5 min, 1 core)
scripts/in-container.sh python -I src/landmark_extent.py --figures       # rendered views, window map
scripts/in-container.sh python -I src/landmark_extent.py --readout       # per-point part readout JSON (research mode, §10)
```

Settings: `config/landmark_extent.toml`. Inputs are refused unless their SHA-256 matches the Slice 1, Slice 2 and solid-column manifests, and the solid-column manifest names the same Slice 2 run. The run reads only windows of the rasters, so memory stays bounded: peak resident memory 0.71 GB for the viewpoint run (recorded in the output, with the code hashes).

## 1. Geometry audit (read-only)

**Sources and datums.** The LAZ header, the Slice 2 surfaces and the DEM are all NAD83(2011) / WISCRS Dane (EPSG:7599) US survey feet, heights NAVD88 (GEOID18) US survey feet; nothing is converted. The Capitol outline is OSM way 26720999 ("Wisconsin State Capitol", ODbL), projected from WGS84 with pyproj's default as in `buildings_overlay.py`; the WGS84/NAD83(2011) difference is not modelled, and the outline is grown by one cell (1.5 ft) because the earlier audit found it aligned to within about a cell.

**What the point cloud shows** (1.09 M kept returns in an 800 ft box; 2024-04-15, leaf-off, nadir airborne LiDAR):

| Feature | Evidence (heights NAVD88 ft; r = horizontal distance from the dome axis) | Confidence |
|---|---|---|
| **Dome axis** | Circle fits to the outermost return per 5° sector: 1140–1150 ft, R 30.6 ft, rms 0.38 ft; 1110–1120 ft, R 40.9 ft, rms 0.43 ft. Both put the axis at (−1.35, +1.62) ft from the target. | High. **Independent check:** NGS OM1081 "MADISON WIS ST CAPITOL DOME" is **0.30 ft** from this axis, but 2.38 ft from the target. The highest return (the working target) is therefore about 2.1 ft off the axis. Which part of the statue it is has not been established. |
| **Statue** | 27 returns from 1194.4 to 1208.46 ft within 6 ft of the target; spread 6.7 × 6.7 ft; centroid ~1.4 ft from the axis | Low for shape and true top (as in data-sources.md); adequate for "something about 16 ft tall above the lantern roof" |
| **Lantern** | Roof 1192.0–1192.2 ft at r < 7.5 ft; eaves ~1186–1187 ft to r ≈ 7.5–10.5; a ring at 1167–1169 ft at r 9–12 ft | Medium: roof well sampled; its vertical sides only by oblique returns |
| **Dome shell** | 1158.7 ft at r 13.5 falling smoothly to ~1101 ft at r 45, base ring 1078–1086 ft at r 46–53 | High (upward-facing, densely sampled) |
| **Drum and colonnade** | Returns on vertical faces at r 48–62 from ~1022 to 1078 ft; a ledge at 1032–1034 ft; peristyle roof 1016–1022 ft to r ≈ 78 | Medium-low: a solid 2.5-D column cannot show the gaps between columns; the drum's outer radius varies by bearing (54–61 ft at 1050 ft) |
| **Wings and body** | Roofs 1002–1010 ft from r ≈ 80 ft out to ~220 ft; pediment peaks ~1053 ft at r 200–210 | High for roofs; facades only by oblique returns |

The OSM outline covers 98,066 ft² (grown); 98.9% of its cells are raised more than 8 ft above the DEM, against 18% of a 10 ft ring outside it (15% raised and mostly single-return: steps, terraces, posts or vehicles that are not counted as Capitol). 1,663 outline cells (3.8%) have no kept return; they take the gap scenarios like any other cell.

**Parts are height bands, not a bounding box.** A hit on a Capitol cell is named by its height and distance from the axis: statue ≥ 1192.2 ft (r ≤ 7.5); lantern 1158–1192.2 (r ≤ 14); dome upper half 1118–1158 (r ≤ 50); dome lower half 1078–1118 (r ≤ 56); drum and colonnade 1022–1078 (r ≤ 68); anything else in the outline is wings and body. These match the field protocol's parts (#5): statue; lantern and cupola; dome; drum and colonnade; pediment or wings. The bands were fixed from the audit before the comparison was run.

**What the geometry cannot do.** It is 2.5-D: each cell is a solid column from the ground to its highest return. There are no overhangs (lantern eaves, dome cornice), the colonnade is a solid wall, and leaf-off trees are solid, as in the current layer. The statue is restored from its own returns (47 of the 50 cells within 6 ft have one; 3 keep the cap level).

## 2. Metrics, defined before testing

All use the baseline's eye (5.25 ft above the DEM), curvature/refraction (0.85714) and the gaps-filled surface, with gaps-empty and a vegetation bracket as scenarios.

1. **Rendered part visibility (primary).** From the eye, rays on a regular azimuth × elevation grid (step = 0.5 ft at the distance of the dome axis) stop at the first solid column they pass below (exact at chord ends for any distance under tens of km). Two scenes:
   - the **reference**: bare terrain plus the Capitol alone, so the Capitol hides its own far side and lower parts (self-occlusion);
   - the **full scene**: the surveyed surface, statue restored.

   A part's **visible share** is its solid angle seen in the full scene over its solid angle in the reference. Nothing of the Capitol is removed to measure it; a wing that hides the dome stays and hides it, in both scenes. Every ray that sees a part in the full scene sees it in the reference (checked: 0 violations in every view). Reported with the solid angle itself (deg²), because a share of a tiny reference can be 100%.
2. **Pre-registered words** for a share: *not in view* (the building itself hides the whole part); *hidden* (< 1% or fewer than 3 rays); *partly visible* (1–90%); *clear* (≥ 90%).
3. **Dome group**: statue to drum together, solid-angle weighted (so the drum and dome dominate it).
4. **Apparent extent**: angular height and width of what is seen of each part.
5. **Point samples (secondary).** A fixed, named set of 59 points: statue tip (the baseline), statue at 1200 and 1194 ft on the target's vertical (capped surface, as the baseline), and rings 0.75 ft outside the surface: lantern at 1176 ft (8), dome at 1140 and 1100 ft (16 each), drum at 1050 ft (16). Each is tested with the unchanged `exact_line`. A sample counts only if it is clear in the reference; the metric is the share of those still clear. Plus one **facing** sample per height on the observer's own bearing. **A share of points is not a share of projected area**, and §4 shows how far apart they are.

## 3. Synthetic fixture (`tests/test_landmark_extent.py`)

Flat ground, a box landmark and walls, with every expectation worked out by hand:
- **fully clear**: visible share 1.0; angular height equals atan((60−5.25)/d) − atan(−5.25/d);
- **partly hidden** by a wall at three heights: the share equals (sin θtop − sin θcut)/(sin θtop − sin θbottom) within 0.015 (measured within 0.001), and the visible bottom edge is the line over the wall;
- **fully blocked**: share 0, word "hidden", the roof-top point blocked by `exact_line`;
- **self-occlusion**: a low front block that is part of the landmark hides the lower tower *in the reference*, so that part is "not in view", not "blocked"; the tower's visible share is 1.0 and its visible edges are where the hand calculation puts them. A point sample on the hidden face is not clear in the reference and so does not count;
- **the cap removes only the statue**: the lantern roof around it still blocks the line to the statue's foot while the tip line clears it; cells outside the statue's radius are unchanged;
- rendered rays agree with `exact_line` on ≥ 99% of 300 random lines over random blocks.

## 4. Results

### Named viewpoints (55: 19 Slice 2 samples, 36 Capitol Square ring points)

The ring points are at 260, 360 and 480 ft from the axis every 30°, moved outward (≤ 60 ft, recorded) if the eye was inside the surface; 7 of the 480 ft points are inside buildings even after 60 ft and stay "eye inside". **Nobody has visited these places; none is described as safe or accessible.** The baseline tip result recomputed here agrees with the solid-column layer at every one of them.

| Tip line (baseline) | Dome group clear | partly visible | hidden | not in view |
|---|---|---|---|---|
| visible (22) | 16 | **6** | 0 | 0 |
| blocked (26) | 0 | **2** | 19 | 5 |

Examples (gaps filled; share of the dome group; solid angle seen):
- **State Street ~2,500 ft: tip blocked, 36% of the dome group seen** (2.4 of 6.6 deg²). The right half of the dome and drum show past a tree whose edge falls on the axis (rendered view in `rendered_views.png`). The tip line misses a real partial view.
- **Square ring 360 ft at 150°: tip blocked, 23% seen** (49 deg²: statue 20%, dome halves 45%, drum 9%).
- **Square ring 360 ft at 180°: tip visible, 17% seen**: statue clear, lantern 69%, dome 4–5%. The tip line calls this a view; it is mostly a glimpse of the statue and lantern over trees.
- **Olin Park desk point (5,383 ft): tip visible, 69%**: dome clear, drum 42%; 1.0 of 1.5 deg².
- **Square ring 480 ft at 0°: tip visible, 57%**: upper dome 97%, lower dome 58%, drum 21%.
- **Square ring 260 ft on the four wing axes, and the Slice 2 "Capitol Square" point (126 ft): dome group not in view**: the wing in front hides the whole dome, which the tip line reports only as "blocked".

The axial streets at ~1,000 ft see 88–100% of the dome group; the drum is the part most often cut (77–88% on State, King, East and West Washington).

### Capitol Square window (1,000 ft square around the axis, every 6 ft, 16,049 viewpoints with the eye outside the surface)

| Tip line | n | dome group clear (≥ 90%) | partly (1–90%) | hidden (< 1%) |
|---|---|---|---|---|
| visible | 7,617 | 5,228 (69%) | **2,315 (30%)** | 74 (1%) |
| blocked | 7,056 | 143 (2%) | 526 (7.5%) | 6,387 (90.5%) |
| unknown | 119 | 5 | 69 | 45 |

Plus **1,747 cells, all next to the building, where the building itself hides the whole dome group** (1,280 tip-blocked, 466 tip-unknown).

- "Some part of the dome group is at least partly visible" agrees with the tip line at **94.9%** of the viewpoints with a known tip result. The tip is a good test of *whether* something of the dome can be seen here, not of *how much*.
- **Gradation inside the tip's "visible" area**: within 300 ft, 92% of tip-visible points see ≥ 90% of the dome group; from 300 to 710 ft only 54–62% do, and 37–45% see a part. Only the statue (94 points) or statue and lantern (190) is seen from 284 tip-visible points.
- **Tip blocked, dome visible**: 710 tip-blocked points (10%) see part of the dome group, mostly the dome and drum without statue and lantern. Within 300 ft of the axis this is 53% of tip-blocked points; all 8 of the 143 "clear" cases inspected are blocked only by the Capitol's own wing edge, with the dome visible round the wing. The tip line cannot express "the building hides its own top here, but the dome is in sight".
- Map: `window_square.png` (baseline class beside the dome group share). The share falls off gradually across the edges of the tip's view corridors instead of switching.

### Sensitivity (12 viewpoints, gaps filled; largest change in the dome group share)

| Change | Largest change |
|---|---|
| render step 0.25 / 1 / 2 / 4 ft (baseline 0.5) | 0.003 / 0.004 / 0.010 / 0.024. Small parts need fine steps: the statue's share at State St 2,500 ft is 0.17 at 0.5 ft and 0.23 at 0.25 ft |
| outline not grown / grown 3 cells | 0.008 / 0.014 |
| axis at the target instead of the fitted axis | 0.056 (Square 360 ft at 150°: the radius limits move) |
| drum band from 1016 ft / 1030 ft | 0.017 / 0.025 |
| *Scenarios from the main run (all 48 views with the eye outside):* | |
| gaps empty instead of gaps filled | ≤ 0.015; the tip result never changes |
| **leaf-off vegetation-like columns removed** (bracket, not a model) | **up to 1.0**: 7 of the 12 Square ring points at 360 ft go from 0 to ≥ 67%; Bascom Hill 0 → 80%; State St 2,500 ft 36% → 96% |

**Point samples against rendered shares.** Ring density changes the sample share little (8 / 16 / 32 per ring at Square 360 ft at 180°: 5/9, 6/12, 17/33) but it stays far from the rendered 17%; at Square 480 ft at 0°: 11/12, 18/20, 41/47 against 57%; Olin 26/30 against 69%. Equal-angle points over-weight the small, high parts (statue, lantern) that stay in view longest. Standoff 1.5 ft instead of 0.75 ft changes the counts by at most 6 samples.

**Cost.** 0.22 s per viewpoint for both renders at 0.5 ft (~0.5 M rays each); 46 ms at 2 ft (the window: 746 s on one core for 16,049 viewpoints). A whole-area grid is not proposed: at the window's cost, every non-inside cell of the study area would take more than a day on 12 cores, and longer lines cost more.

## 5. Do the extent metrics add meaningful information?

**Yes, but as a description of a chosen place, not as a replacement map.**
- They add a **gradation** the tip lacks: about a third of the tip-visible ground in the window sees only part of the dome group, and a few points see only the statue.
- They capture **the building's own occlusion honestly**: next to the Capitol the tip is hidden by the building itself while the dome is in sight round a wing, and in front of a wing the whole dome is "not in view". The tip line reports both as "blocked".
- They find **missed partial views** where an obstacle edge crosses the axis (State St 2,500 ft).
- Whether *something* of the dome is in sight, the tip already answers 95% of the time in the window and 46 of 48 times at the named points. **Retaining the statue tip as the map's target is supported.**
- The largest effect on the extent result is not a metric choice at all: it is the leaf-off canopy treatment (#11). Removing vegetation-like columns changes the dome share by up to 100 points, far more than any band, step or sample choice. Extent results inherit that limitation fully.

## 6. Recommendation (smallest useful metric)

1. **Keep the tip baseline and every layer unchanged.**
2. **The smallest useful addition is a per-part word for a tapped place** (#3 point query, later): statue / lantern / dome upper / dome lower / drum, each *clear / partly visible / hidden / not in view (the building itself hides it)*, from the rendered reference-relative share, with the dome group's share and solid angle. It costs about 0.2 s per tap with windowed reads. It should carry the same model label and leaf-off caveat as the layer it sits on.
3. **Do not** use a fraction of point samples as an area measure; keep point samples for naming facing parts in field comparisons.
4. **No area layer** of extent until #11 settles canopy and field results (#5) show the per-part words match what people see.

**Field comparison protocol** (uses #5's per-part record unchanged):
- Before going out, compute the per-part words and the rendered view for each site with the model version recorded.
- Strata: tip visible with dome group clear; tip visible with partial (< 90%); tip blocked with part visible; tip blocked with nothing; dome group not in view (next to the wings); and the canopy-bracket disagreements (solid trees hide, bracket shows). Include Capitol Square ring points and the axial streets, split development / held-out as #5 says.
- At each site record each part as visible / partly / not visible / cannot tell, and a level, oriented photo. Compare per part; compare the photo's silhouette against the rendered view (angular position and height of the dome's visible edge) where the photo allows.
- Report agreement per part and stratum with counts and intervals; no population accuracy from a small sample.

## 7. Limitations and what remains unverified

- 2.5-D solid columns: no overhangs; the colonnade is solid; leaf-off trees are solid (the bracket shows the size of that).
- Part bands are horizontal cuts chosen from the point cloud, not architectural boundaries from drawings. Published dimensions have not been checked against them.
- The statue's true top and shape are unresolved; the working target is off the dome axis by ~2.1 ft.
- The OSM outline's datum shift and its exclusion of steps or porticos are unverified beyond the one-cell audit.
- Shares are solid angles of a geometric rendering at 0.5 ft steps, not contrast, haze, lighting or recognition. Nothing has been field-checked.
- The window is one 1,000 ft area around the Square; the named points are a rule-based set, not a sample of the city.

## 8. Next steps

1. Field comparison with the strata above (#5), at least including the Square ring and an axial street.
2. Re-run the extent metrics on #11's canopy variants for the same viewpoints.
3. If the per-part words hold up, prototype them in the point query (#3) behind a research label.
4. Check the part bands against published or surveyed Capitol dimensions, or a rights-cleared 3-D model.

## 9. Literature research questions (for ChatGPT / Gemini)

Please verify any source before relying on it; none is cited here from memory.

1. How do urban visibility studies measure the visibility of an *extended* target (a building or landmark) rather than a point: target sampling on facades, voxels, or rendered silhouettes? What does Bartie et al. (2010, *Computers, Environment and Urban Systems*, doi:10.1016/j.compenvurbsys.2010.06.002) propose, and what has built on it?
2. What "visual magnitude", "visible solid angle" or "visual exposure" measures are used in visual impact assessment, and have any been validated against what observers report?
3. Is there evidence on the visible fraction or angular size at which a familiar landmark (especially a dome or tower) is detected or recognised, as distinct from geometric line of sight?
4. How large are the errors when visibility of building parts is computed from a 2.5-D DSM instead of a 3-D model (overhangs, colonnades, porous structures)? Are there comparisons using LiDAR point clouds or meshes directly?
5. How do studies sample target points on an object so that a fraction of clear points estimates a visible area? What weighting or sample density is needed?
6. What field methods validate partial visibility (photographs, skyline or silhouette matching, per-part ratings), and how are mismatches attributed?
7. How is leaf-off canopy porosity represented in line-of-sight models for distant targets, and how much does it change partial-visibility results?
8. How do viewshed studies handle a target building's self-occlusion (removing the target's own surface without removing parts that really block it)?
9. Are there published, rights-cleared dimensions or 3-D models of the Wisconsin State Capitol (drum, peristyle, dome, lantern, statue heights) that could check the LiDAR-derived part bands?
10. What does research on valued urban views say about partial or framed views of a landmark, kept separate from geometric measures?

## 10. Per-part wording in the point inspector: research prototype (#3 / #13)

**Status.** Research only. The statue-tip map, its classes and the point inspector's model lines are unchanged. The part readout appears **only** with `?research=parts` in the URL. It is never on by default, is not listed in `layers.json`, and no build ships its data: `build_site.py` has no option for it, and `tests/test_mobile.py` checks that the public build has no `data/research/`.

**How it works.**
- `landmark_extent.part_readout()` turns one viewpoint's rendered metrics (§2) into a word per part and for the dome group. The words are the pre-registered ones, unchanged.
- `landmark_extent.py --readout` converts a saved viewpoint run (`landmark_extent.json`) into `data/derived/landmark_extent/capitol-parts.json` without recomputing anything. To look at it locally, copy that file to `_preview/data/research/capitol-parts.json` and open `http://127.0.0.1:8000/?research=parts`. It is derived data: never publish it (#8).
- The viewer draws the research viewpoints as dashed rings. A tap within 15 ft of one (or within the fingertip size at low zoom) adds a "Research prototype: Capitol parts" block under the model classes. Elsewhere it says how many research viewpoints there are and how far the nearest is.
- Tests use a synthetic stepped tower (`tests/parts_fixture.py`): nothing in the way; a foreground wall that hides the drum and cuts the lower dome; and the building's own wing in front, which puts the drum "not in view". `tests/test_landmark_extent.py` checks the words and one share against a hand calculation; `tests/test_mobile.py` checks the wording on three phones.

**Wording in the prototype (option A, cause named in words).** The share is measured against terrain plus the Capitol alone, so anything that lowers it is a foreground obstruction. "Not in view" is always the building itself.

| Word | Prototype text |
|---|---|
| clear | "clear (96% of it in sight)" |
| partly visible | "partly visible: 40% in sight; the rest is hidden by a foreground obstruction" |
| hidden | "hidden by a foreground obstruction (trees, another building or the ground)" |
| not in view | "not in view from here: another part of the Capitol (the building itself) hides it" |
| dome group | "partly visible, 36% of its apparent area in sight (2.4 of 6.6 square degrees)" |

Every block carries the model label, the line "Part bands unverified", the leaf-off and 2.5-D caveats, the map's own tip result, and the statement that it is not a field observation.

**Other wording options for Jack** (not implemented):
- **B, short labels:** "Drum: hidden (foreground)", "Drum: hidden (by the Capitol itself)". More compact on a phone, but "foreground" is jargon.
- **C, one sentence per place:** "From here the statue and lantern are clear; the upper dome is partly hidden by trees or buildings; the Capitol's own wing hides the drum." Most readable, but it needs care to avoid saying "trees" when the obstruction class is unknown (the model does not say what the obstruction is).
- **D, numbers only:** a small table of share and square degrees per part. Precise, but it reads as a measurement of what people see, which it is not.

**What "clear" does not say.** "Clear" means nothing in front hides the part *beyond what the building itself hides*. Where a wing hides the lower half of the drum, the drum's remaining face can still be "clear". The readout does not yet say how much the building hides of each part. That would need a third render (each part alone), which is not built.

### Published dimensions against the part bands (checked 23 December 2026; bands not changed)

Ground references differ between sources. The heights below use the ground floor at **924.1 ft NAVD88**, which is the statue-tip target (1208.46 ft, the highest LiDAR return) minus the Department of Administration's 284.4 ft. NGS's 289.9 ft "total height" implies a base at 918.6 ft, closer to the lower ground around the building. Both figures were already recorded in `docs/data-sources.md`.

| Published figure | Source | In NAVD88 ft (with the reference used) | Band in `config/landmark_extent.toml` | Agreement |
|---|---|---|---|---|
| "284.4 feet high from the ground floor to the top of the statue on the dome" | Wisconsin Department of Administration, [Capitol exterior](https://doa.wi.gov/Pages/CapitolTours/Wisconsin-State-Capitol-Exterior.aspx) | sets the ground floor at 924.1 | target z 1208.46 (unchanged) | by construction |
| Statue "Wisconsin" "is 15 feet, 5 inches tall" | DOA, same page | base 1193.0 (top minus 15.42) | statue ≥ 1192.2 (16.3 ft band) | within 0.8 ft: the band also takes the top 0.8 ft of the lantern roof (1192.0–1192.2 in the LiDAR) |
| "a gold statue 15.4 feet high at its apex. The total height to the top of the statue is 289.9 feet." | NGS datasheet OM1081 (C&GS description, 1935), `data/raw/reference/OM1081.html` | statue base 1193.1 | statue ≥ 1192.2 | as above |
| "a cupola 30.6 feet high on the dome" | NGS OM1081, same | lantern 1162.4–1193.0, if it stands directly under the statue | lantern 1158.0–1192.2 (34.2 ft) | the band starts **~4.4 ft lower**: the dome crown around the lantern's foot (1158.7 ft at r 13.5) is counted as lantern |
| "no portion of any building ... may exceed the elevation of 1,032.8 feet above sea level as established by the U.S. coast and geodetic survey" | [1989 Wisconsin Act 222](https://docs.legis.wisconsin.gov/1989/related/acts/222), creating s. 16.842 | ~1032.8 (NGVD29; the NGVD29–NAVD88 shift at Madison is not computed here; it is likely a fraction of a foot, to be checked with NGS VERTCON) | drum 1022–1078 | the statute is reported (Capital Times, 28 Jan 2014, via Wikipedia) to match "the base of the pillars surrounding the Capitol dome", i.e. the LiDAR ledge at 1032–1034. The drum band starts **~11 ft lower**, so it includes the wall between the peristyle roof and the colonnade's base. The 1030 ft sensitivity variant (§4) is close to the published base and changed the dome-group share by at most 0.025 |
| Wings "eighty-four feet high"; the dome "rises 162 feet above them" | DOA exterior page | wing top 1008.1; 1008.1 + 162 = 1170.1 | wings and body (outside the dome bands); LiDAR wing roofs 1002–1010 | wing height agrees with the LiDAR roofs. The 162 ft ends at 1170 ft, mid-lantern: what "the dome" means there is not stated, so it is not used to check a band |
| "the 187 feet columns surrounding the dome" | Wikipedia lead, no citation | 924.1 + 187 = 1111 | — | **inconsistent** with the statute and the LiDAR (column base ~1033). Probably measured from another reference (the lake level is ~850 ft). Not used |

Search results also point to the Historic Structure Report (UW Digital Collections, *The Wisconsin State Capitol*), with a lantern balcony "at a height of 235 feet" and the lantern's top platform "at elevation 269'" as the statue's base. Those would put the balcony near 1159 ft and the platform near 1193 ft (from 924.1), close to the lantern band's ends. **The page text could not be retrieved** (the viewer needs JavaScript), so these figures are unverified OCR snippets and are not in the table. They are worth reading in the original.

**No band or target was changed.** The two bands that start lower than the published architecture (lantern by ~4 ft, drum by ~11 ft) both lean towards counting more of the building as the named part. The dome halves have no published boundary to compare with.

### Checks before any public use of per-part words

- [ ] Read the Historic Structure Report's dome and lantern volumes (elevations and sections) and record the drum, colonnade base, dome springing, lantern balcony, lantern top and statue base in NAVD88, with the datum conversion written down.
- [ ] Decide whether the lantern band should start at the lantern's base (~1162 ft) and the drum band at the colonnade base (~1033 ft), and rerun the viewpoints and sensitivity *before* any field comparison (#5), so the bands are not tuned to field results.
- [ ] Confirm the self-occlusion convention with field photos: from the 260 ft ring on a wing axis, the dome should be hidden by the wing ("not in view"); from the 360 ft ring at 150°, the dome and drum should show past trees with the statue partly seen.
- [ ] Photograph the colonnade from two or three distances to see whether people read it as solid (the model's 2.5-D assumption) or see through it.
- [ ] Use #5's per-part record (statue; lantern and cupola; dome; drum and colonnade; pediment or wings) at the field sites, and keep the held-out sites out of any wording or band change.
- [ ] Choose a wording option (A–D above) with Jack and test it on a phone.
- [ ] Record the WGS84/NAD83(2011) shift of the OSM outline (still unmodelled).
