# Vegetation sensitivity of the Capitol view score (#11, #13), 24 December 2026

**Status.** Research on four small windows. It is not a winter prediction, no field observation exists, and nothing
is published. The saved reference runs, the release lock and the map are unchanged.

**Recommendation: defer a winter view.** How trees are treated changes the answer more than anything else in the
model, and this survey cannot say which treatment is right. A simple geometric fix (raising the crowns) recovers
only a fifth to a third of the difference. The next step is a short field visit while the trees are bare, not more
computing.

## 1. The question

The April 2024 survey is already leaf-off, but the score treats every tree as a solid column from ground to
crown top. Does a simpler treatment of bare trees materially change the score, and what evidence would be
needed before showing a seasonal view?

## 2. What could be reused

| Existing work | Used here |
|---|---|
| Saved landmark runs (solid columns) | Baseline, recomputed as a check. Saved totals cannot say which rays met trees, so each new case needs new sightlines |
| Saved "vegetation removed" runs | Comparison only: they also remove building edges, because footprints were not protected |
| Compiled landmark engine | Unchanged, for every case made of solid columns |
| Canopy experiment (#11): cell categories, crown bases, trunks | Unchanged. It tested one line to the statue tip, not the score |
| `hard_obstacles.refill_gaps` | Unchanged, for the gap rule below |
| Dane County footprints, street-tree inventory, original LiDAR returns | Local copies, read only. Footprint terms are unsettled (#8) |

The four windows are the first four landmark windows, because only those have the score: Capitol Square, East and
West Washington Avenue (about 1,800–3,200 ft out) and the Olin shore of Lake Monona. The canopy experiment's own four
windows differ (they include James Madison Park and a downtown block).

## 3. Cases and assumptions

Held fixed: target, Capitol parts, eye 5.25 ft above the ground, one observer every 6 ft, curvature, render step
and score formula.

| Case | Trees |
|---|---|
| **Solid** | columns, as published |
| **Removed** | tree-like cells go to bare ground |
| Removed, narrow / broad | only tree-like cells where pulses also reached the ground / mixed cells removed too |
| **Raised crowns** | tree-like cells hang from crown base to crown top, opaque, open underneath; inventory trunks stay solid |
| Raised crowns, strict | the same, with stricter evidence for the opening |

- **Tree-like** means outside a footprint (widened by one 1.5 ft cell), over 6 ft tall, and at least half of the
  raised returns from multiple-return pulses. This is a proxy, not a tree label.
- **Kept in every case:** footprints, solid-like, mixed (except in *broad*), low and gap cells, and the Capitol.
- **Gap cells** had no return, and the published rule gives them the height of a neighbour, often a tree. So
  *removed* was run under three rules: *filled* (published), *refilled* (from the cells that remain; the headline
  below) and *empty*.
- **Inventory dates** are not planting dates and were not used as such.
- **"Seen"** means the score's own rule: at least 1% of the dome group and 3 rays. The published map's "unknown"
  state comes from a tip line that exists for solid columns only, so uncertainty is shown as disagreement instead.

None of the cases is a bound. Real bare trees have branches, unlisted trees have trunks, and some evergreens keep
their leaves; the survey does not tell evergreens apart.

## 4. Results: trees removed

Share of observers, solid → removed (refilled gaps):

| Area | Observers | Dome seen | Hidden | Eye inside something | Score 75 to 100 |
|---|---:|---:|---:|---:|---:|
| Square | 27,889 | 30% → 69% | 23% → 2% | 42% → 24% | 23% → 65% |
| East Washington window | 27,889 | 15% → 28% | 49% → 43% | 35% → 29% | 8% → 13% |
| · along the avenue* | 8,483 | 36% → 55% | 39% → 25% | 25% → 20% | 24% → 40% |
| West Washington window | 27,889 | 4% → 23% | 49% → 46% | 46% → 31% | 0.1% → 11% |
| · along the avenue* | 3,627 | 8% → 72% | 46% → 14% | 46% → 14% | 0% → 47% |
| Olin shore, land | 13,583 | 20% → 46% | 44% → 40% | 36% → 14% | 0% → 0% |
| Olin shore, lake | 14,306 | 90% → 96% | 8% → 3% | 2% → 2% | 0% → 0% |

*Within 100 ft of the centreline, leaving out the field pilot's held-out blocks. The other rows are whole-window
totals.*

**Changes in each direction**

| | Square | East Wash. | West Wash. | Olin shore |
|---|---:|---:|---:|---:|
| State or score band changes | 12,940 (46%) | 6,009 (22%) | 8,231 (30%) | 7,647 (27%) |
| Hidden → seen | 6,131 | 2,992 | 3,409 | 3,139 |
| Eye inside → seen | 4,801 | 609 | 1,799 | 1,198 |
| Eye inside → hidden | 230 | 1,235 | 2,491 | 1,855 |
| Seen → hidden, or a lower score | 0 | 0 | 0 | 0 |
| Up 10 points or more, scored in both | 8,428 of 14,792 | 3,621 of 18,064 | 3,590 of 14,982 | 4,200 of 22,637 |
| Still hidden | 405 | 10,762 | 10,394 | 3,936 |

The zero row is true by construction: removing obstacles can only open rays. It is a check, not a finding.

**Mean visible share by part**, for observers scored in both cases:

| Part | Square | East Wash. | West Wash. | Olin shore |
|---|---|---|---|---|
| Statue | 0.53 → 0.94 | 0.23 → 0.38 | 0.07 → 0.28 | 0.68 → 0.80 |
| Lantern | 0.51 → 0.94 | 0.20 → 0.35 | 0.05 → 0.25 | 0.67 → 0.79 |
| Dome, upper half | 0.48 → 0.93 | 0.17 → 0.29 | 0.03 → 0.21 | 0.65 → 0.78 |
| Dome, lower half | 0.45 → 0.92 | 0.15 → 0.23 | 0.02 → 0.19 | 0.58 → 0.72 |
| Drum and colonnade | 0.41 → 0.90 | 0.13 → 0.21 | 0.01 → 0.17 | 0.27 → 0.34 |

**What hides the dome in the solid model.** The first cell a lost ray meets is tree-like for 90% of the lost view on
the Square, 51% on East Washington, 57% on West Washington and 63% at Olin. On the Square, 97% of the loss is to
something within 100 ft of the eye.

**Protecting buildings matters, modestly.** With the same gap rule, the older unprotected runs score 71, 278, 103 and
430 observers at least 10 points higher (Square, East, West, Olin). They show the dome at 28, 135, 118 and 284
places where the protected case hides it.

## 5. Results: raised crowns

Sample of every 5th row and column (1,156 observers a window), published gap rule in every column:

| Observers who see the dome | Solid | Raised, strict | Raised | Removed | Raised recovers |
|---|---:|---:|---:|---:|---:|
| Square | 340 | 465 | 479 | 776 | 32% |
| East Washington | 179 | 200 | 216 | 309 | 28% |
| West Washington | 50 | 80 | 88 | 249 | 19% |
| Olin shore | 650 | 693 | 706 | 825 | 32% |

- "Raised recovers" is the share of the solid-to-removed gain. The strict version recovers 15–29%.
- **Under a tree, the usual new answer is "hidden".** Eye inside → hidden outnumbers eye inside → seen by 97 to 57 on
  the Square, 40 to 6 on East Washington, 134 to 3 on West Washington and 91 to 16 at Olin.
- So most of the difference lies in looking **through** crowns, not under them. This agrees with the canopy
  experiment's statue-tip result, now for the whole dome and the score.

## 6. How uncertain the removed case is

| Observers whose state or band differs | Square | East Wash. | West Wash. | Olin shore |
|---|---:|---:|---:|---:|
| Between the three gap rules | 7.5% | 7.1% | 15.4% | 5.9% |
| Between narrow, main and broad tree rules | 13.8% | 7.7% | 18.4% | 10.6% |
| Hidden in solid; seen in at least one variant | 6,232 | 3,467 | 3,586 | 3,613 |
| … seen in all five variants | 5,794 | 2,264 | 1,806 | 2,249 |
| … and in the same score band in all five | 3,964 | 1,501 | 417 | 1,559 |

**West Washington is the least settled.** Among sampled avenue observers, the share scoring 75 to 100 is 42% with the
main rule, 9% with the narrow rule and 53% with the broad one. The narrow rule differs only in keeping the tree-like
cells where too few pulses reached the ground, about 1% of the cells read. Under the published gap rule the share is 7%.

Multiple-return cells inside footprints (trees over roofs, or complex roof edges) stay solid: 6,725, 88,114, 117,916
and 55,573 cells. Some of those are foliage, so some views stay hidden that perhaps should not.

## 7. Examples, including poor ones

Drawn at random within each kind of outcome, outside held-out blocks. Scores are solid / raised / removed.
Positions are in the local report only.

| Where | Scores | Note |
|---|---|---|
| East Washington, ~2,200 ft | 0 / 35 / 89 | each treatment gives a different answer |
| East Washington, ~2,500 ft | 0 / 0 / 2 | barely opens: mixed and solid-like cells hide the rest |
| East Washington, ~2,500 ft | 0 / 0 / 0 | **stays hidden**, all by mixed cells; possibly a tree the proxy missed |
| East Washington, ~2,900 ft | inside / inside / 0 | freed from a tree column, then hidden by a solid-like object |
| East Washington, ~1,900 ft | 0 / 5 / 5 | **worse than the older unprotected run**, which gave 74 by removing building edges |
| West Washington, ~1,900 ft | 0 / 0 / 92 | the view exists only through crowns |
| West Washington, ~2,200 ft | 0 / 0 / 0 | **stays hidden** by a mapped building |
| Olin, on the lake, ~5,600 ft | 0 / 0 / 34 | the view exists only through crowns |
| Olin, on the lake, ~5,600 ft | 0 / 0 / 0 | **stays hidden** by a low object 3–6 ft tall |
| Olin, land, ~6,100 ft | 0 / 0 / 0 | **worse than the older unprotected run** (43): a footprint hides it |
| Olin, on the lake, ~5,800 ft | 40 / 40 / 40 | no change |

## 8. Verification

- **Baseline:** the recomputed solid case equals the saved runs in every saved field except timing, for all 111,556
  observers.
- **Order:** no observer sees more with more obstacles, in any of eight nested pairs in each window.
- **Independent geometry:** on the two avenues, all 3.2 million overlapping cells get the same category as in the
  canopy experiment. Its exact statue-tip line, a separate line calculation, matches the new renders: where the tip is
  visible the render sees the statue at 99–100% of observers, and where it is blocked the render misses the statue at
  94–100%. Small differences are expected: the statue is wider than one line, and rendered rays are about 2 ft apart.
- **Synthetic tests:** 16, including a crown band worked out by hand, a separate point-by-point ray march, crowns
  behind the Capitol, trunks, rising ground, protected buildings and gaps. Nine deliberate faults each failed a test.
- **Whole suite:** 229 passed, 1 skipped. The new tests also pass in the image without a compiler, as in CI.
- **Not verified:** anything against the real world.

## 9. Cost

16 minutes of computing for all four windows (4 workers), of which raised crowns on the sample took 5.6 minutes.
Peak **total** memory over all processes was 0.98 GB while preparing and 0.67 GB while rendering. No swapping. The
output is 86 MB (672 MB before the batch files, which duplicate it, were deleted).

Raised crowns were a small addition (about 45 lines), so they were built. They run in Python: one case over all four
full windows would take about 35 minutes by scaling the sample. A larger area would need the
crown test in the compiled engine first. That is not worth doing before field evidence.

## 10. Field comparison (proposal)

**The question for the field:** where only the *removed* case shows the dome, does a person see it through bare
crowns?

**Where.** Only the pilot's development blocks: East Washington Franklin–Blair and Blair–Blount, West Washington
Henry–Broom, and the east and south quarters of the Square ([field-pilot.md](field-pilot.md)). The sealed predictions
were not opened, used or changed here, and no pilot site's prediction was read. West Washington Henry–Broom lies outside
these windows, so its predictions would be computed at the chosen points only.

**Which points.** Sampled observers there, by answer (solid / raised / removed):

| Pattern | East Wash. | Square | Proposed points |
|---|---:|---:|---:|
| hidden / hidden / seen: only through crowns | 17 | 96 | 8 |
| hidden / seen / seen: under the crown | 14 | 34 | 4 |
| hidden in all three | 54 | 10 | 4 |
| seen in all three | 73 | 158 | 4 |

1. Draw the 20 points by seed, spread over the three places, using the pilot's access and spacing rules. **None of
   these candidates has been checked for access or safety.** Each needs the desk review, then a decision on the spot.
2. Freeze and hash the predictions first. The observer's sheet shows no predictions.
3. Use the pilot's form: each Capitol part visible, partly visible or not, and what hides it (building, trunk, bare
   branches, evergreen). Add a photo at eye height, the position error and the leaf state. "Nothing seen" is a result.
4. Decide by the eight through-crown points, with the rule fixed now:
   - dome seen through branches at **6 or more**: worth testing partly transparent crowns;
   - at **2 or fewer**: keep solid trees, and drop the winter view;
   - **3 to 5**: unresolved; say so and collect more.

Eight points give a direction, not an accuracy: 6 of 8 has a 95% interval of about 41–93%. A model chosen this way
must then be frozen and tested on the held-out sites.

**Before any public seasonal view** there should be: field evidence on seeing through bare crowns, a held-out test
of the chosen model, a way to mark evergreens, a visible "uncertain" state where the variants disagree, and
settled footprint terms (#8).

## 11. Still uncertain

- How much of a view a bare crown lets through. This decides most of the difference and is unmeasured.
- Which tree-like cells are really trees, and which mixed cells are.
- What fills the gap cells.
- Tree growth, removal and building since April 2024.
- Four windows are not a sample of Madison, so none of these shares describes the city.

## 12. Smallest next decision

**Can someone make one bare-tree visit to about 20 development points before spring leaf-out?** If yes, draw and
freeze the points. If not, defer the winter view until next winter and keep the current map wording: "leaf-off
survey, trees treated as solid".

## Reproduce

```sh
export CAPITOL_IMAGE=capitol-atlas:scan      # Containerfile.scan
scripts/in-container.sh python -I src/winter_sensitivity.py --window square --workers 4      # and the other three
scripts/in-container.sh python -I src/winter_report.py --saved data/derived/landmark_extent/batch
```

Needs the Slice 1, Slice 2, solid-column and canopy outputs, the LAZ files, the footprints and the street-tree
inventory under `data/`, and the saved runs. Linked data must also be mounted in the container. Output goes to
`data/derived/winter/` (gitignored, not for publication).
