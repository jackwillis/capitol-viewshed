# Field pilot (#5): sites, split, access review, protocol and scoring — 23 December 2026

**Status.** This is a prepared plan. **No field observations exist and nobody has visited any site.** The
access review was done at a desk from OpenStreetMap. It is not a safety guarantee: **Jack must confirm on site
that each spot is public and safe, and skip it if it isn't.** No model layer, output or manifest changed. There
was no full-area run and nothing was published (#8). The site list holds model-derived coordinates, so it stays
in `data/derived/field_pilot/` (gitignored). Only code, tests and this note are committed.

The pilot follows the format and rules in [field-observation-plan.md](field-observation-plan.md). It uses the
canopy experiment ([canopy-experiment.md](canopy-experiment.md), #11) and the landmark-extent experiment
([landmark-extent.md](landmark-extent.md), #13) to choose informative sites. It is a feasibility and
failure-finding sample of 24 sites, not a representative accuracy survey and not a calibration set.

## 1. What the pilot is for

Each question below is tied to strata chosen for it (§2):

1. **Q1. Do people see the statue under leaf-off crowns where the crown-interval model (S2) says the line
   clears?** Strata: `crown_open`, `crown_open_fragile`. S0 (opaque columns) says blocked here.
2. **Q2. Do people see the Capitol *through* leaf-off crowns 50–200 ft away?** Stratum: `through_crown`.
   Only treating vegetation as transparent (S1) gives a view here. This is the observation the canopy note
   called the most valuable: it decides between S1-like and S2-like behaviour.
3. **Q3. What does an observer standing under a street tree see?** Stratum: `under_crown`. S0 says "eye
   inside"; S2 gives an answer, usually "blocked".
4. **Q4. Do the unmapped solid-like, mixed and gap cells really block?** Stratum: `hard_unmapped`. Footprints
   alone (H) give a view; S1 doesn't. This feeds the hard-obstacle experiment (#11/#12).
5. **Q5. How often is the model wrong where every scenario agrees?** Strata: `agree_visible`,
   `agree_blocked`. These are the controls: false "visible" claims and missed views.
6. **Q6. Do the per-part words match what is seen near the Capitol?** Square strata (§2). This includes the
   building hiding its own dome, as distinct from a foreground obstruction (#13, #3).

What it can't do:
- Give a population accuracy.
- Calibrate a porosity (S3) value. One or two sites per stratum and side is far too few.
- Say anything about leaf-on conditions.

## 2. Strata

### Canopy strata

East and West Washington Avenue, from the canopy windows. The classes are five-state (gaps filled and empty).

| Stratum | Definition | Question |
|---|---|---|
| `under_crown` | S0 eye inside; the observer cell is supported vegetation-like with crown base > 7 ft | Q3 |
| `crown_open` | S0 blocked; S2 and S2s visible | Q1 |
| `crown_open_fragile` | S0 blocked; S2 visible, S2s blocked: the opening rests on thin evidence | Q1 |
| `through_crown` | S0, S2, S2s blocked; S1 visible | Q2 |
| `hard_unmapped` | S1 blocked; H visible | Q4 |
| `agree_blocked` | blocked in S0, S1, S2, S2s and H: a mapped building blocks | Q5 |
| `agree_visible` | visible in T, H, S0, S1, S2 and S2s | Q5 |

Cells where any scenario is unknown are not drawn.

### Square strata

Capitol Square, from the landmark experiment's 1,000 ft window: the tip class from the solid-column layer, and
the dome-group share from a 2 ft render.

| Stratum | Definition |
|---|---|
| `tip_visible_dome_clear` | tip visible, ≥ 90% of the dome group seen |
| `tip_visible_dome_partial` | tip visible, 1–90% of the dome group seen (e.g. the named "360 ft at 180°" case) |
| `tip_blocked_dome_part` | tip blocked, part of the dome visible (e.g. "360 ft at 150°") |
| `tip_blocked_dome_hidden` | tip blocked, dome hidden |
| `dome_not_in_view` | a wing hides the whole dome group (next to the building) |

### State Street contrast

**State Street ~2,500 ft.** The named centreline point is the tip-blocked case with 36% of the dome seen. The
centreline is a bus and delivery mall, so the pilot uses the nearest sidewalk cell on each side. These two sites
take their stratum from the prediction recomputed at the sidewalk, which is sealed.

## 3. Selection (`src/field_pilot.py`, seed 20261223, all rules fixed before drawing)

1. **Candidates.**
   - **Corridors:** land cells of the canopy windows within 2.5 ft of an OSM walkway.
   - **Square:** the 6 ft window samples within 3 ft of a walkway.
2. **Access review (§5).** Every candidate is reviewed; failures are dropped.
3. **Local consistency.** At least 60% of cells within 6 ft must have the same stratum, because phone GNSS is
   good to roughly 10–15 ft.
   - S2 openings on sidewalks are tiny patches: the median share within 6 ft is 0.14–0.47, and the 90th
     percentile is ≤ 0.55. For `crown_open` and `crown_open_fragile` the threshold is min(0.4, the stratum's
     90th percentile). These sites also get the ±5 ft sweep (§6).
   - After review, West Washington had only 1 `crown_open` candidate, and East Washington 13.
4. **Seeded draw per stratum**, with the rarest strata and the strata confined to a few blocks first.
   - Minimum spacing between sites: 200 ft on corridors, 150 ft on the Square. If the full spacing fails, half
     of it is accepted.
   - At most 4 sites per corridor block and 3 per Square sector.
   - Quotas per corridor: 1 each, plus 2 `agree_visible`.
   - Quotas on the Square: 1 `dome_not_in_view`, 2 `tip_blocked_dome_part`, 2 `tip_visible_dome_partial`,
     1 clear, 1 hidden.
5. **Shortfall.** One quota fell short: West Washington `agree_visible`, 1 of 2. All of its candidates lie at
   1,000–1,500 ft, which the spacing and block limits had already filled.
6. **Result: 24 sites.** East Washington 8, West Washington 7, Capitol Square 7, State Street 2.
7. **Predictions at every site** were recomputed with each experiment's own code:
   - the canopy scenarios T, H, S0, S1, S2 and S2s;
   - the tip line and the per-part words under gaps filled, gaps empty and vegetation-like columns removed;
   - the share of visible cells within 6 ft per scenario, on the corridors only.

   Checks:
   - At all 15 corridor sites the recomputed classes equal the canopy experiment's saved classes.
   - S0 equals the solid-column reference layer at all 24 sites.

## 4. Blocks and the development / held-out split

**Blocks.** All three avenues run radially from the Square. A corridor block is the stretch between two
consecutive named cross streets, using OSM intersections with the avenue clustered within 80 ft and ordered by
distance from the target. Both sides of the street belong to the same block. On the Square, a block is one
quarter of the grounds centred on a wing (N, E, S, W).

**Assignment.** Whole blocks go to one side. The assignment is a seeded search over 4,096 random block
assignments for the best balance of sites per stratum, per corridor and overall; the first best wins. It uses
only the blocks and the model strata, never an observation. It was fixed and recorded before any visit.

| Side | Blocks |
|---|---|
| development | EW-05 Franklin–Blair, EW-07 Blair–Blount, WW-03 Henry–Broom, SQ-E, SQ-S |
| held-out | EW-03 Butler–Hancock, EW-04 Hancock–Franklin, EW-06 (Blair St junction), WW-02 Fairchild–Henry, WW-05 Bassett–Bedford, SQ-N, SQ-W, ST-05 State St Broom/Gilman–Lake |

**Sites by stratum** (development / held-out; all corridors together):

| Canopy strata | dev | held-out | | Landmark strata | dev | held-out |
|---|---|---|---|---|---|---|
| under_crown | 1 | 1 | | tip_visible_dome_clear | 1 | 0 |
| crown_open | 1 | 1 | | tip_visible_dome_partial | 2 | 0 |
| crown_open_fragile | 1 | 1 | | tip_blocked_dome_part | 1 | 1 |
| through_crown | 1 | 1 | | tip_blocked_dome_hidden | 0 | 3 |
| hard_unmapped | 2 | 0 | | dome_not_in_view | 0 | 1 |
| agree_blocked | 1 | 1 | | | | |
| agree_visible | 1 | 2 | | **total** | **12** | **12** |

**Gaps in the split.** `hard_unmapped` has no held-out site, so Q4 is development evidence only. Partial-dome
Square views with the tip visible have no held-out site either. Small strata can't be balanced on both sides
when whole blocks move together.

**Sealing.** The held-out predictions are in `data/derived/field_pilot/predictions_heldout.json`. Two runs
reproduced the file byte for byte.

```
predictions_heldout.json      SHA-256 5abe8c33a9e08652022c5c2bbb027082f2a28061154cebcc67df4fc327196be2
predictions_development.json  SHA-256 cbe3dcbca4ef8e414a81300d69eb392d0639e4c7282ac02adf629a85e936a0d5
```

The file records:
- the code hashes, including `src/field_pilot.py` at the commit that adds this note;
- the solid-column manifest, the canopy and landmark result hashes;
- the landmark inputs and the seed.

Changing the code changes the hash. Re-sealing after any observation is not allowed.

**Rules:**
- **Don't tune the model against held-out observations.** Held-out observations are entered, and the
  observation file's SHA-256 posted on #5, before `predictions_heldout.json` is opened. They are then scored
  once against the frozen model with the scorer written now (§7).
- Development observations may be used to set or choose parameters (#11 S2/S2s/S3, #12 hard-obstacle classes,
  #13 band checks). Any model changed that way is evaluated on held-out sites only after it is frozen and
  hashed.
- Held-out photos are not used to adjust the part bands, positions or rules.
- **The field sheet shows no predictions, strata or split for any site,** development included, so the observer
  isn't anchored. If Jack is the observer, he should not open `sites.csv` or either prediction file before
  the walk. The aggregate table above is the only stratum information in this note.

## 5. Desk access review

Every candidate was reviewed, not only the chosen sites. The review uses an OSM extract (Overpass, base
2026-12-23T18:08Z; the query is in `data/raw/field_pilot/overpass.query.txt`) plus the OSM building extract.

**Exclusions** (any one removes a candidate):
- not within 2.5 ft of a mapped walkway: `footway` or `path`, but not a crossing, traffic island or access
  aisle, and not `access`/`foot` = private or no;
- within 3 ft of a building;
- within 30 ft of mapped construction (`landuse=construction`, `highway=construction`, a footway under
  construction);
- inside a carriageway's estimated half-width + 3 ft. The half-width comes from `width` or `lanes` × 11 ft,
  else a default by road class. State Street's bus and delivery mall counts as a carriageway;
- between the two carriageways of one street (a median);
- within 8 ft of a crosswalk or kerb ramp;
- within 6 ft of a driveway or alley (service way);
- within 3 ft of a cycleway.

**Flags** (the site is kept and the note is shown on the sheet):
- near the kerb (< 8 ft margin);
- near a corner or crosswalk (< 25 ft);
- a driveway within 20 ft;
- construction within 100 ft;
- a bus stop within 40 ft;
- a walkway that isn't a street sidewalk;
- an unlit walkway;
- Capitol grounds.

**Candidates removed by each rule** (a candidate can be removed by more than one):

| Area | Candidates | Kept | Crosswalk | Carriageway | Construction | Driveway | Building | Median | Cycleway | Off walkway |
|---|---|---|---|---|---|---|---|---|---|---|
| West Washington | 4,082 | 3,439 | 303 | 195 | 90 | 165 | 50 | 0 | 2 | 0 |
| East Washington | 5,296 | 3,917 | 766 | 321 | 312 | 177 | 161 | 39 | 0 | 0 |
| Capitol Square | 1,588 | 965 | 54 | 11 | 17 | 36 | 34 | 0 | 0 | 555 |

**The 24 chosen sites.**
- 19 are on mapped sidewalks; 5 are on footways (SQ01, SQ04, SQ06 and SQ07 on the Capitol grounds, and EW06
  at the S Blair St junction).
- 6 are inside the Capitol grounds (SQ01, SQ03–SQ07).
- Every site carries its basis on the sheet, e.g. "on OSM way 384142835 (sidewalk, concrete), 2.3 ft; nearest
  carriageway East Washington Avenue centreline 31 ft, estimated half-width 18 ft".

**Uncertain, to check on site:**
- **Capitol grounds (6 sites).** These are state property. Check for events, closures or security perimeters.
  SQ04 and SQ07 are 160–170 ft from the dome axis, beside the building, with a service drive 9–16 ft away.
- **EW06**, at the large Blair Street / East Washington junction. It is a footway, not a sidewalk; confirm it
  is public and away from turning traffic.
- **ST01** is about 5 ft from the edge of State Street's bus lane by the estimate. Stand at the back of the
  sidewalk. Both State Street sites are near the Gilman Street corner.
- **SQ05.** Construction is mapped 66 ft away.
- **Driveways** within 10–18 ft of WW03, SQ01, SQ04 and SQ07.
- **Data currency.** OSM may be out of date: East Washington has had a lot of construction since the 2024 survey,
  and the review can't see temporary closures.
- **Not consulted:** the city's public-land and parcel layer (its terms are open under #8, and sidewalks are
  public right of way), and imagery or street-level photos.
- **Coordinates.** OSM line positions and the half-width estimates are approximate, so the kerb margins are
  approximate too.

## 6. Protocol

The field sheet (`field-sheet.html`, one self-contained file, plus `map.png`) carries:
- the walking order;
- the location text: nearest intersection, nearest OSM address and side of the street;
- the coordinates with a map link;
- the **true bearing** to the dome, the distance, and the elevation angle of the statue top above level (for
  framing). These are geometry, not predictions;
- the access flags.

**Recording.** Each site has a form, kept in the phone's local storage, with a CSV export. It follows the
per-part format of the observation plan:
- Each of statue, lantern and cupola, dome upper half, dome lower half, drum and colonnade, and pediment or
  wings is recorded as *visible / partly visible / not visible / cannot tell*.
- Each part not fully visible gets a reason: building / tree trunk / branches (leaf-off) / evergreen foliage /
  **the Capitol itself (another part)** / vehicle or other temporary / sign, pole or wire / terrain / unknown.
  The "Capitol itself" reason keeps "hidden by another Capitol part" apart from "hidden by a foreground
  obstruction" (#3, #13).
- Also recorded: time, distance moved from the planned spot, GPS accuracy, access as found (ok / ok with care /
  unsafe / not accessible), photo numbers and notes.
- Once per walk: date, observer, eye height (standing), weather and haze, and leaf state (December: leaf-off;
  note evergreens and retained leaves).

**At each site** (3–5 min):
1. Stand at the back of the sidewalk at the planned point. If it isn't safe or public, use the nearest safe
   public spot on the same sidewalk within 30 ft and record the distance, or skip the site.
2. Face the bearing and judge each part. Count only direct views, not reflections or screens.
3. **Short sweep.** Step 5 ft each way along the sidewalk and record whether the statue appears anywhere: yes /
   no / cannot tell. This is for the sliver-like S2 openings and for GNSS error. It is done at every site, so it
   reveals nothing about the stratum.
4. **Photos:** main camera, landscape, level, at eye height:
   - (a) 1× on the bearing;
   - (b) 2–3× zoom (optical where possible) on the dome, at about the elevation angle shown;
   - (c) the standing spot, to find it again;
   - (d) optionally, straight up under a tree, for context only: not a transmission measurement.

**Nothing seen, or a passing vehicle:**
- **Nothing seen** is a result. Record each part as *not visible*, with its reason, and take the photos anyway.
- **A passing vehicle:** wait up to 60 s for a clear moment.
- **A persistent temporary obstruction** (a parked truck, scaffolding, snow pile or event structure): the parts
  behind it are *cannot tell*, reason "vehicle or other temporary", described in the notes.

**Timing.** Daylight only. Sunset is early in late December.
- **East Washington** looks south-west, so do it in the morning, with the sun to the south-east.
- **West Washington** looks north-east, so do it in the afternoon, with the sun behind you.
- State Street looks east, so the afternoon is better there.
- Note when a low sun is behind the Capitol.

**Walking order** (route straight-line ~2.9 mi, perhaps 3.5 mi on streets):
1. **Walk A (morning, 15 sites, about 1.5 h):**
   - East Washington EW01–EW05 outbound on the NW side, then EW06–EW08 back on the SE side;
   - then the Square SQ01–SQ07, clockwise from the east.
2. **Walk B (afternoon, 9 sites, about 1.25 h):**
   - State Street ST01–ST02;
   - then West Washington WW01–WW03 outbound on the SE side and WW04–WW07 back.

The two walks can be done on different days. Cross only at signals.

## 7. Scoring, decided now (before any data; `field_pilot.score`, tested on synthetic observations)

**Reference label.** The observer's on-site per-part entry is the label. Photos settle transcription errors and
can turn an entry into *cannot tell*. They never flip visible ↔ not visible after the predictions are opened.

**Tip event.** The statue is *visible* or *partly visible*. For each scenario (T, H, S0, S1, S2, S2s):
- the prediction at the site (visible / blocked) is scored against the event: TP / FP (false "visible") / FN
  (missed view) / TN;
- *unknown* and *eye inside* predictions are counted apart, never scored right or wrong;
- *cannot tell* observations are counted apart;
- results are reported overall and by stratum, as counts with 95% Wilson intervals: "k of n", no rates without
  n.

**Per part.** The model word for gaps filled (clear / partly visible / hidden / not in view) is mapped to the
observed word (visible / partly visible / not visible), with hidden and not in view both meaning not visible.
Reported:
- agreement on seen vs not seen, and exact agreement;
- the confusion pairs, with the observed reason;
- separately, whether "not in view" sites were attributed to "the Capitol itself".

**Sweep.** A scenario predicts "seen within 6 ft" if any cell within 6 ft is visible (corridor sites). This is
scored against the sweep answer.

**Moved sites.**
- Within 10 ft of the planned point: scored with the planned prediction.
- 10–30 ft: also re-predicted at the recorded position with the frozen model (same hashes) and reported both
  ways.
- Over 30 ft, or *unsafe* / *not accessible*: excluded and listed with the reason.

**Reporting.**
- Development and held-out are always reported separately. Only held-out results are evaluation.
- Each mismatch gets a stated cause: vegetation, hard obstacle, the model's 2.5-D limits, position, temporary
  object, or unknown.
- The report doesn't claim population accuracy, calibration or leaf-on behaviour.

**Unsealing order:**
1. Enter every held-out observation.
2. Post the SHA-256 of the observation CSV on #5.
3. Verify `predictions_heldout.json` against the hash above.
4. Run the scorer.
5. Publish the counts on #5 whatever they show.

## 8. What would and would not change the model

**Can change the research model** (development observations only, then frozen and re-tested on held-out sites):
- **Q1/Q2.** Statue seen at `through_crown` sites argues for porous crowns (an S3 sweep on the windows, #11).
  Not seen supports opaque-like crowns (S0/S2). Seen at `crown_open` but not at `crown_open_fragile` supports
  the strict-support rule S2s over S2.
- **Q4.** Views at `hard_unmapped` sites mean some unmapped solid-like or mixed cells aren't hard obstacles.
  That would change which classes the #12 hard-obstacle experiment treats as solid. No views supports keeping
  them solid.
- **Q6.** Development Square photos may check the part bands and self-occlusion conventions against what is
  seen, before any public per-part wording (#3).

**Will not change the model:**
- a single mismatch explained by a vehicle, a person, scaffolding or a position error;
- any held-out observation, before or after unsealing, except as a reason to open a new issue for a later
  frozen version;
- leaf-off results, as evidence about leaf-on views;
- the atlas-v1 layers, their manifests or the completed outputs. No field result is applied to them, and
  there is no new full-area run;
- a "probability" of anything: the pilot is too small.

## 9. Files and reproduction

```sh
# one-off OSM extract for the access review (Overpass; ODbL)
curl -sS --data-urlencode "data@data/raw/field_pilot/overpass.query.txt" https://overpass-api.de/api/interpreter \
     -o data/raw/field_pilot/overpass.json
# selection, predictions, sealing, sheet (~1.5 min; data/derived/{canopy,landmark_extent} from the #11/#13 runs)
scripts/in-container.sh python -I src/field_pilot.py --sheet-dir <dir>
scripts/in-container.sh python -I src/field_pilot.py --no-compute     # dry run: selection only
scripts/in-container.sh pytest -q tests/test_field_pilot.py           # 24 synthetic tests
```

Outputs, in `data/derived/field_pilot/` (gitignored, derived, not for publication):
- `sites.csv` and `sites.geojson`: the held-out strata and predictions read "sealed";
- `field_sites.csv` and `.geojson`: blind;
- `predictions_development.json` and `predictions_heldout.json`;
- `manifest.json`: seed, counts, block boundaries, the access-review tallies, the checks and the hashes.

`--sheet-dir` writes `field-sheet.html` and `map.png`. The map is drawn from OSM vector data, © OpenStreetMap
contributors (ODbL).

## 10. Limitations

- **It is small.** 24 sites, mostly one per stratum and side. The strata are model-defined and correlated with
  corridor and distance.
- **Landmark words use the solid-column scene**, where leaf-off trees are solid. That is why the canopy-opening
  sites show the dome "hidden" in the landmark words, while S1/S2 show the tip visible. The two models are
  compared side by side, not merged.
- **Positions are cell-level predictions** checked against phone positions. Consistency and the sweep reduce,
  but do not remove, position effects. The S2 openings are mostly smaller than the GNSS error.
- **The desk review** depends on OSM's completeness and currency, and on estimated road widths. It cannot see
  temporary closures, events or conditions on the day.
