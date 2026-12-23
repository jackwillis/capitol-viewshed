# Display prototypes, point inspector and bounded-memory tiles (#3, #12, #9) — 23 December 2026

**Status: prototypes awaiting Jack's visual review.** No final cartographic treatment has been chosen and the full tile pyramid has **not** been rebuilt. Nothing here changes an analytical class, the ray calculation or any statistic. Everything real-data stays local (#8).

## How to view

```
scripts/in-container.sh python -I src/display_proto.py      # ~1 min: prototype tiles for 5 viewports
scripts/in-container.sh python -I src/precinct_proto.py     # Capitol Square candidates (needs buildings.geojson)
scripts/in-container.sh python -I src/point_query.py        # inspector data, ~1 min
scripts/in-container.sh python -I src/build_site.py --out _preview --local-data web/data --allow-derived-data
python3 src/proto_preview.py                                 # adds the prototypes to _preview only
python3 -m http.server 8765 --bind 127.0.0.1 --directory _preview
```

Matched views. Prototype tiles exist only at these zooms and centres:

| View | Before (current) | A: coverage | B: generalised | Discovery (B + precinct) |
|---|---|---|---|---|
| City z13 | `?layers=terrain,surface&engine=exact&z=13&lat=43.0735&lon=-89.3842` | `?model=proto-coverage&z=13&…` | `?model=proto-general&z=13&…` | — |
| Neighbourhood z15 | `…&z=15&lat=43.0730&lon=-89.3842` | as left | as left | `?model=proto-general&overlays=precinct-square&…` |
| Street (State St) z17 | `…&z=17&lat=43.0738&lon=-89.3868` | | | |
| Street (E Washington) z17 | `…&z=17&lat=43.0790&lon=-89.3745` | | | — |
| Closest z18 | `…&z=18&lat=43.0747&lon=-89.3842` | | | |

**Inspector.** Tap anywhere, or add `&inspect=lat,lon` to a URL.

**Screenshots.** Comparison sheets for desktop and phone are in `data/derived/display_proto/shots/` (`sheet-desktop-<view>.png`, `sheet-phone-<view>.png`). The two precinct variants are side by side in `sheet-precinct-variants.png`.

## Treatments compared

Every treatment starts from the same per-pixel **class fractions**. These are computed from the native 1.5 ft joint classes by area-weighted averaging, before anything is coloured. Class IDs are never blurred.

| | How unknown is drawn | Edges |
|---|---|---|
| **Before** (current tiles) | Hatched z12–15, light fill z16+ (any pixel touching an unknown cell) | Hard pixel steps; the most common known class |
| **A: coverage** | A quiet grey whose strength is the share of unknown cells; plain grey where unknown is the majority | Each pixel mixes the class colours by area (antialiased by construction) |
| **B: generalised** | Plain grey where unknown is the largest class after averaging; otherwise a faint veil (≤ 0.45) by unknown share | Fractions averaged over 3×3 px, then the largest class drawn, with a 1 px feather |

**B's corridor guard.** Any pixel where at least 25% of cells are "both permit" stays purple, so narrow view corridors survive generalisation.

**What the colours mean.** Mixed colours at class edges in A and B are a drawing effect, not new classes. The share of unknown cells in a pixel is **not a probability of visibility**.

## Measured, by native area within each viewport

Columns:
- **Unknown shown:** unknown area drawn ÷ native unknown area.
- **Unknown recall:** unknown cells in pixels that visibly show unknown (A: at least 10% of the pixel unknown; B: plain grey, or a veil at least 10% of its maximum).
- **Views drawn weakly:** "both permit" cells drawn at under 10% weight.
- **Other classes:** range of shown ÷ native area for the known classes.

"Before" here already uses the decided z14 start for hatching. That is why it shows no unknown at z13.

| View (zoom) | Treatment | Unknown shown | Unknown recall | Views drawn weakly | Other classes |
|---|---|---|---|---|---|
| City (z13) | before | 0 | 0 | 2.5% | 0.92–1.03 |
| | A | 1.03 | 0.37 | 0.3% | 1.00 |
| | B | 0.04 plain + 0.99 veil | 0.20 | 0.2% | 0.79–1.05 |
| Neighbourhood (z15) | before | 8.0 | 0.95 | 1.5% | 0.82–1.00 |
| | A | 1.07 | 0.66 | 0.1% | 1.00 |
| | B | 0.15 + 0.90 veil | 0.49 | 0 | 0.94–1.02 |
| Street, State St (z17) | before | 3.9 | 1.0 | 2.8% | 0.91–0.98 |
| | A | 1.13 | 0.94 | 0.3% | 1.00 |
| | B | 0.41 + 0.73 veil | 0.75 | 0 | 0.99–1.03 |
| Street, E Washington (z17) | before | 3.7 | 1.0 | 2.5% | 0.90–0.99 |
| | A | 1.13 | 0.95 | 0.3% | 0.99–1.00 |
| | B | 0.41 + 0.70 veil | 0.77 | 0 | 0.99–1.03 |
| Closest (z18) | before | 2.1 | 1.0 | 3.5% | 0.94–0.98 |
| | A | 1.15 | 0.98 | 0.5% | 0.99–1.00 |
| | B | 0.63 + 0.53 veil | 1.0 | 0 | 0.99–1.05 |

**What the metrics show:**
- **A is the most area-faithful.** Every class is within a few percent of its true area, and unknown is drawn at about its real extent instead of 2–8×. The cost: where unknown is a small share of a pixel, the grey tint is too faint to notice. That is why recall drops to 0.37–0.66 at z13–15.
- **B is the calmest picture.** It never weakens a view, but it exaggerates "both permit" by 2–5% (the corridor guard) and loses "neither" area at city scale (0.79).
- **Before** marks every unknown cell from z14, at 2–8× its area, and draws 1.5–3.5% of the "both permit" cells weakly.

**Where 2.2× at z18 comes from** (`data/derived/atlas_shots/z18_inflation.json`, downtown window):
- z18 pixels are 1.43 ft and the cells are 1.5 ft, but the two grids are offset and slightly rotated, so one cell touches about 2.5 pixels.
- 20% of unknown cells are isolated single cells.
- Marking only majority-unknown pixels gives 0.89× the area but leaves 26% of unknown unmarked.

No rule gives both, so **no display claims native-grid fidelity**. The inspector is the native result.

**Run cost.** All five viewports together: 54 s, peak 1.8 GB. Each viewport took 9–13 s.

## Capitol Square precinct (discovery-view prototype)

**What it is.** A **destination rule**, drawn as an overlay in the favourable purple family with a white dashed edge. It is not a visibility class, and the tiles and statistics are unchanged.

**The two candidates** (`src/precinct_proto.py`, OSM ODbL, local only):
- **grounds** (13.4 acres): the OSM `leisure=park` "Capitol Square" polygon (way 415148381), plus the Capitol's own footprint.
- **square** (20.3 acres): the grounds grown 115 ft to take in the ring streets and outer sidewalks, minus building footprints, so it stops at the building line. The 115 ft is provisional. Bus-shelter footprints leave small holes.

**What the inspector says inside it.** "At the landmark: a destination rule for discovery. The model result above is unchanged, and this says nothing about access or safety." The model classes are shown above that line.

**For Jack to decide:** the boundary, the tint and the wording.

## Point inspector (#3)

**How it works.**
- A tap reads the native 1.5 ft cell from `data/query/`: 225 gzipped 500×500-cell chunks, 9.6 MB in total.
- Each cell carries five fields: terrain class; exact solid-column class with its two gap scenarios (gaps filled, gaps empty); and the GDAL class. The joint class is derived in the browser with the same precedence as the tiles.
- lat/lon is converted to the grid with a fitted cubic; maximum error over the area is below 10⁻⁴ ft.

**What it shows:** each model's class, why an unknown cell is unknown, the size of a fingertip tap at the current zoom, and short hashes of the source data.

**Checked:**
- Five reference cells (visible, unknown, exact-blocked/GDAL-visible, inside, terrain-blocked) were read in Python straight from the native rasters. Headless Chromium returned the same row, column and every field for all five.

**Not in the public fixture build.** Its chunk files are outside the #8 release inventory (`src/release_bundle.py`). Adding them is for the release work to decide.

## Bounded-memory tiles (#9)

**Cause of the 12-minute builds and the swapping.** gdalwarp's `-r sum`, used for the unknown and known counts, peaked at **8.4–9.3 GB on one z14 block** and ignores `GDAL_CACHEMAX` and `-wm`; it needed 840 MB at z18. `-r average` on the same block needs **193 MB and 0.6 s, against 53 s**.

**Changes in `src/atlas_tiles.py`.**
- **Counts from averages.** The counts now come from an area-weighted average over zero-padded sources, multiplied by each pixel's area in native cells.
- **Sources written once.** They are written once per layer instead of once per zoom.
- **Blocks.** Tiles are built in blocks with a one-pixel halo, so memory is bounded at every zoom.
- **Adaptive memory.** Before each zoom, the budget is set to half of the free memory (or the container limit if lower), with `--memory-mb` to override. Block size and GDAL limits are sized from it, using measured costs per pixel.
- **Progress.** A progress bar with ETA and peak memory: in place on a terminal, one line per block in a log.
- **Partial rebuilds.** `--zooms` rebuilds selected zooms and keeps the other zooms' records.

**Results.**
- **Speed.** z14, z15 and z18 of the joint layer: **74 s, against 395 s**.
- **Memory.** Under a 1,200 MB budget, z18 ran with 2048-pixel blocks and a 647 MB Python peak, most of it the loaded 1.5 ft rasters. Output is byte-identical to the 4096-pixel-block run, so blocking adds no seams.
- **Output changes.** Against the old sum-based tiles, 27 of 590k pixels differ at z14, 67 of 1.6M at z15 and 360 of 65M at z18. All are at class ties or vanishing overlaps.
- **The z14 hatch start is in the code but not in the tiles.** It waits for the pyramid rebuild, which follows Jack's choice of treatment.

## Mobile layout (#1): legend first, compact attribution

**Prototype, emulation-checked only** (`tests/test_mobile.py`, iPhone SE, iPhone 13, Galaxy S5 and desktop in Chromium).

**What changed.**
- **Legend above the layer list when the panel is docked** (≤ 640 px, the width at which the panel moves to the bottom). The legend element itself moves, not only its CSS order, so a screen reader and the Tab key meet it in the order it is seen. Desktop keeps the layer list first. Before: on an iPhone SE the legend started 358 px into a 239 px panel. Now its heading and first entries are on screen as the panel opens, and the first layer control is under 240 px of panel scrolling away.
- **Compact attribution on phones** (≤ 700 px), top right beside the zoom buttons:
  - always visible: "© OpenStreetMap | USGS 3DEP (NV5; WisconsinView, UW–Madison SCO) | Capitol Views", plus a **More** button (24 px or larger; `aria-expanded`) that opens the full wording;
  - two lines from 360 px wide, three on a 320 px phone (four before);
  - the OpenStreetMap link to `/copyright` is in both forms. The OSMF attribution guidelines (<https://osmfoundation.org/wiki/Licence/Attribution_Guidelines>) ask for "OpenStreetMap" linked to openstreetmap.org/copyright, in a corner of the map, and allow a collapsed form only if the licence can still be found. No credit is collapsed here: only the long wording is;
  - the "Leaflet" prefix is left out of the phone attribution and named in the panel's credits, which carry the full wording at every width (including the Open Database License).
- **Reach.** The panel toggle stays in the lower half of the screen (thumb zone) and at least 32 × 44 px; the map keeps at least 40% of the screen with the panel open and 75% with it hidden. The zoom buttons stay top left, out of easy one-handed reach, as before; pinch zoom works and is not blocked.

**Decisions taken while Jack was away.** The 640 px breakpoint for the legend matches the panel's docking breakpoint (between 641 and 700 px the panel is still at the side, so moving the legend there gains nothing). The lede stays above the legend because it carries "None of it is a field observation."

**Screenshots** (not committed): `MOBILE_SCREENSHOTS=<dir>` with the mobile tests writes `<phone>-start`, `-legend-first`, `-attribution` and `-attribution-open` for each phone; run it on the parent commit for the before views.

### Checks that remain on a physical phone (for Jack)

Use the local preview (`BIND=0.0.0.0 scripts/preview.sh`, on a trusted network only) or the Pages fixture.

- [ ] **iPhone (Safari) and an Android phone (Chrome):** the page opens without sideways scrolling, portrait and landscape.
- [ ] With the panel open, the legend heading and the first two legend entries are visible without scrolling.
- [ ] One-handed: you can reach and tap **Hide panel**, a layer control and a legend line with your thumb, without regrip.
- [ ] Scrolling the panel scrolls only the panel, not the page or the map, and does not trigger a pull-to-refresh.
- [ ] Pan with one finger and pinch-zoom with two over the map; double-tap zoom works; page zoom (pinch on the panel) is not blocked.
- [ ] The attribution is readable at arm's length; **More** opens the full credits and **Less** closes them; the OpenStreetMap link opens the copyright page.
- [ ] Rotating the phone with the panel open keeps the legend and the controls in place (the legend moves below the layers only if the panel moves to the side).
- [ ] Safari's bottom toolbar and the iPhone home indicator do not cover the panel toggle or the last panel line.
- [ ] Tap a point (preview with the inspector): the result opens clear of the attribution and the panel, and its close button is easy to hit.
- [ ] Dark mode and enlarged system text (iOS Larger Text, Android Font size at the largest step): nothing overlaps or is clipped.
- [ ] With the network off after load: the base-map notice appears and the model layer stays.

### Checks that remain with a screen reader

- [ ] **VoiceOver (iPhone):** swipe right from the top. Expected order: banner (synthetic only), "Capitol Views", Hide panel, the lede, Legend and its entries, Model layer and its options, About this model, Overlays, Credits. Each radio and checkbox is read with its name and state.
- [ ] VoiceOver: the **More** button is read as "Show full credits, button, collapsed" and changes to "Show short credits, expanded" after a double-tap; the full text is then read.
- [ ] VoiceOver: changing a layer is announced (radio state) and the legend that follows is read with its new entries. Load errors in the status line are announced (it is a polite live region).
- [ ] VoiceOver: the rotor's Headings list reaches Legend and About this model.
- [ ] **TalkBack (Android):** the same order, names and states with swipe navigation; double-tap toggles Hide / Show panel and its expanded state is read.
- [ ] TalkBack: the map container is announced as "Map of Madison with model layers" and does not trap focus.
- [ ] Both: swatch images are not read (they are `aria-hidden`); each legend line is read as its text alone.
- [ ] Record the device, OS version, browser and screen reader version with each result in #1.
