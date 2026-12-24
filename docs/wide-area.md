# Wide-area search beyond the analysis area (#13)

A search for places miles from the Capitol where the modelled line from eye height to the statue
tip is clear. It is a desk model, not fieldwork, and every result is labelled as
docs/corridor-pilot.md ("Decision: how to label the first out-of-area preview") requires:
- a separate, named model;
- coarser outside the analysis area, and biased toward "hidden";
- "unknown" under-reported;
- sightlines mixed between the two surfaces;
- missing data never shown as hidden.

No point has been visited. Lake, road and private points are model sample locations, not places
to stand.

## Models

- **Lines.** `corridor_strip.classify` and `corridor_run.Context`, the strip's code, unchanged:
  - terrain from the delivery's 1.5 ft DEM tiles;
  - the surveyed surface in both gap scenarios ("unknown" where they differ);
  - the Capitol's ±120 ft from Slice 2, capped at the statue tip.
- **Surfaces.** Outside the analysis area, the vendor's 3 ft MSHR. Inside it, along the end of
  each line, the 1.5 ft Slice 2 surface.
- **Check.** A 6 ft patch over the strip at 6,000 ft reproduces all 1,387 shared strip-1 answers
  exactly.
- **Water.** Hydro-flattened lake surface per DEM tile (`slice1.lake_mask`, the pilot's
  settings). Water points are computed like land, with the eye 5.25 ft above the water.

## Scales

1. **Broad screen** (`wide_screen.py screen`):
   - one fixed-lattice point every K blocks, outside the analysis area, within a square around
     the dome;
   - lines run in bearing sectors, each with only its tiles loaded (at most 24);
   - drawn over each point's own K × K-block square.
2. **Clusters** (`wide_screen.py find`):
   - connected groups (8-connected on the screen lattice) of clear points on land;
   - ranked by size and described from named OpenStreetMap features (`wide_names.json`, Overpass
     base 2026-12-24T07:22Z);
   - each gets a patch of at most 1,800 ft per side.
3. **Patches** (`wide_screen.py patch`): every 6 ft lattice point, drawn per point on top of the
   screen.

The layer is drawn by `src/wide_layer.py`: overlay `wide-tip`, off by default, with the strip's
classes and colours. It is packaged with profile `combined-exact-landmark-strip-wide`.

## Tiles

The fetch is `wide_screen.py fetch`. It reuses the strip's tile store and records each MD5-checked
download with its SHA-256. A DEM zip is deleted once its GeoTIFF is extracted. The fetch stops
before free disk falls below 8 GB.

## Runs

See the sections below, one per version.

### wide-1 (published in atlas-v2-landmark-13, 24 December 2026)

- **Tiles.** 110 tiles (110 DEM, 110 MSHR), none missing.
- **Screen.** Half-side 10,560 ft, one point every 60 ft: 88,560 points, 67 s at 4 workers.

  | Class | Points |
  |---|---|
  | clear | 47,925 (47,167 on lake water) |
  | surface blocks | 21,066 |
  | terrain blocks | 1,475 |
  | eye inside | 17,953 |
  | unknown | 141 |

- **Clusters.** 126 groups of clear land points. The ten largest got 6 ft patches, 206,756 points
  in all:

  | Group (screen cells) | Distance | Place (OSM) |
  |---|---|---|
  | 115, 107, 62 | 9,300–10,000 ft south | Quann Park |
  | 100 | 11,600 ft south-west | unnamed |
  | 45 | 6,000 ft north-east | McPike Park |
  | 21 | 10,100 ft south | unnamed |
  | 16, 15, 11, 9 | 5,500, 7,200, 9,400, 8,500 ft | the East Washington Avenue axis |
  | 13 | 12,200 ft, across Lake Monona | Esther Beach Park |
  | 12 | 11,200 ft south-west | Edgewood College |

  The groups are listed by size in `data/derived/wide_area/find_screen_r10560_k10.json`.
- **Memory.** Peak total PSS was 1.4 GB with 36 tiles per sector, so sectors are now limited to
  24 tiles.

### wide-2 (published in atlas-v2-landmark-14, 24 December 2026)

wide-1 plus a ring from 2 to 4 miles, and 6 ft patches around the ring's largest clusters.

- **Tiles.** 380 tiles (380 DEM, 380 MSHR) within 21,120 ft of the dome axis, none missing.
- **Ring screen.** Points between the 10,560 ft and 21,120 ft squares, one every 60 ft
  (`--inner-radius-ft 10560`): 371,712 points, 997 s at 4 workers.

  | Class | Points |
  |---|---|
  | clear | 69,401 (66,958 on lake water) |
  | surface blocks | 136,838 |
  | terrain blocks | 52,802 |
  | eye inside | 112,417 |
  | unknown | 254 |

- **Clusters.** 355 groups of clear land points. The twelve largest got 6 ft patches, 451,000
  points in all (16–187 s each):

  | Group (screen cells) | Distance | Place (OSM, nearest named feature) |
  |---|---|---|
  | 177, 118, 72 | 21,300–24,000 ft north-east | the airport's west side (Pearson Street, International Lane) |
  | 126 | 12,000 ft west | Lakeshore Nature Preserve |
  | 115, 70 | 26,700–26,800 ft north-west, across Lake Mendota | Bishops Bay Parkway, the North Mendota natural resource area |
  | 93 | 14,000 ft west | University Bay Fields |
  | 93 | 15,600 ft south-west | near Nakoma Country Club |
  | 87 | 20,600 ft south | County Road MM, near Clayton Park |
  | 85 | 11,500 ft south | Lyckberg Park, near Quann Park |
  | 76 | 20,600 ft south-east, across Lake Monona | Lake Farm County Park |
  | 75 | 24,700 ft south-east | the Lower Yahara River Trail, near McDaniel Park |

  The airport and the North Mendota groups are mostly private or restricted land; they are
  model samples. 1,160 patch points near the airport had no elevation data (code 7) and are
  left out.
- **Layer.** Both screens and all 22 patches: 1,116,868 points, 17,020 tiles at z12–18.

## Deep scale: dome extent (`src/wide_dome.py`, overlay `wide-dome`)

The landmark layers' measurement (the share of the dome group's outline that is not hidden), at
chosen 6 ft windows beyond the analysis area.

- **Engine.** `landmark_batch.run`, the shared-chords engine, unchanged. `WidePrepared` gives it
  the same arrays as inside the analysis area, mosaicked from the wide-area tile store:
  - terrain from the 1.5 ft DEM tiles;
  - the surface, "gaps filled": Slice 2 inside the analysis area, the vendor 3 ft MSHR outside;
  - the Capitol and its statue from Slice 2.

  The tip class at each observer comes from the 6 ft patch that contains it, so "unknown"
  follows the same rule as inside the area.
- **Checks.**
  - Inside the analysis area (`check-inside --window east_main`), `WidePrepared` gives the batch
    runner's own arrays: surface, reference, DEM, mask, transform and cells.
  - In every window, a 1-in-5 sample on the shared-chords engine must equal the serial reference
    engine before the full window runs.
  - Where two windows overlap, the shared points must agree exactly (class and share); they are
    then drawn once (`wide_layer.py build-dome`).
- **Choosing windows** (`wide_dome.py choose`): in each patch, the square of at most 100 × 100
  blocks (600 ft) with the most clear land points, not overlapping the analysis area.
- **Classes.** The landmark share bins and states: blocked, not in view, eye inside, unknown.
  The overlay is off by default, with legend minimum zoom 15.

### dome-1 (published in atlas-v2-landmark-14, 24 December 2026)

Twelve windows, 100,180 points (1,120 points shared by quann_east and quann_north, identical in
both). Every window's sample was identical to the reference engine on all six compared fields.

| Window | Distance | Points | Measured | Of which ≥ 50% | Median share (measured) | Blocked | Eye inside |
|---|---|---|---|---|---|---|---|
| lakeshore_preserve (University Bay marsh edge, Lakeshore Nature Preserve) | 12,000 ft | 10,000 | 8,089 (477 on water) | 8,060 | 0.89 | 1,229 | 682 |
| esther_beach (across Lake Monona) | 12,200 ft | 3,600 | 1,407 (334 on water) | 1,386 | 0.66 | 1,160 | 1,033 |
| mcpike | 5,900 ft | 10,000 | 3,503 | 2,107 | 0.60 | 4,545 | 1,927 |
| lyckberg (Lyckberg Park, near Quann Park) | 11,500 ft | 10,000 | 7,861 | 3,999 | 0.51 | 1,812 | 327 |
| southwest_unnamed | 11,800 ft | 10,000 | 6,400 | 2,266 | 0.34 | 3,241 | 359 |
| university_bay_fields | 14,100 ft | 10,000 | 7,334 | 2,662 | 0.31 | 2,386 | 280 |
| quann_north | 9,300 ft | 6,400 | 3,994 | 40 | 0.18 | 2,368 | 38 |
| quann_west | 10,100 ft | 10,000 | 5,481 | 260 | 0.16 | 4,027 | 492 |
| south_unnamed | 10,000 ft | 4,900 | 1,991 | 118 | 0.08 | 2,886 | 23 |
| quann_east | 9,500 ft | 10,000 | 5,606 | 47 | 0.05 | 4,325 | 69 |
| lake_farm (Lake Farm County Park, across Lake Monona) | 20,500 ft | 10,000 | 4,865 | 0 | 0.04 | 4,478 | 657 |
| edgewood (Edgewood College grounds and Lake Wingra) | 11,200 ft | 6,400 | 423 (13 on water) | 0 | 0.02 | 5,201 | 776 |

- mcpike had 13 points not in view and 12 unknown; no other window had any.
- At these distances the dome is small. A high share is a small object.
- A clear tip line does not mean much of the dome is visible: at Quann Park the tip is clear at
  most points, but the median share is under 0.2.
- **Run.** 4 workers; 130–1,043 s per window, the far lake_farm window slowest (a read
  rectangle of 100 million cells). Peak total PSS 4.6 GB (lake_farm); host swap grew by 13 MB (2,792 to 2,805 MB).
- **Commit not recorded.** The layer's metadata records the SHA-256 of every code file and input
  but `run.commit` is null: the code was uncommitted when the layer was built.

### wide-3 (published in atlas-v2-landmark-15, 24 December 2026)

wide-2 plus a ring from 4 to 6 miles, and 6 ft patches around that ring's largest clusters.

- **Tiles.** 870 tiles (870 DEM, 870 MSHR) within 31,680 ft of the dome axis, none missing. The
  plan and fetch records for wide-2 and dome-1 are kept as `plan_r21120.json` and
  `fetch_r21120.json`.
- **Ring screen.** Between the 21,120 ft and 31,680 ft squares, one point every 60 ft: 619,520
  points, 3,528 s at 4 workers.

  | Class | Points |
  |---|---|
  | clear | 22,717 (11,158 on lake water) |
  | surface blocks | 184,926 |
  | terrain blocks | 232,076 |
  | eye inside | 179,302 |
  | unknown | 499 |

  Most of this ring is hidden by terrain: 3.7% of points are clear, against 18.7% in the 2 to 4
  mile ring.
- **Clusters.** 582 groups of clear land points. Names come from a larger OpenStreetMap extract
  (Overpass base 2026-12-24T11:08Z; the earlier extract is kept as `wide_names_r21120.json`).
  The twelve largest got 6 ft patches, 727,900 points in all (28–283 s each, with
  `--max-tiles 48`):

  | Group (screen cells) | Distance | Place (OSM, nearest named feature) |
  |---|---|---|
  | 5,690 | 29,900 ft north-east | farmland near Messerschmidt Road (patch 97% clear) |
  | 580, 404, 198 | 40,400–41,100 ft north-west | the hills along Fisher Road, Pheasant Branch Road and County Highway K |
  | 411, 280, 119 | 37,900–38,800 ft north-west | the same hills, unnamed |
  | 204, 121 | 34,800–36,800 ft west-north-west | Middleton Ridge Park and Frederick's Hill |
  | 158, 128 | 22,600–23,100 ft south | Lacy Road, near Syene Road Park and Clayton Park |
  | 132 | 23,500 ft south | Nevin Springs Fishery and Wildlife Area |

  The patches had no points without elevation data.
- **`--max-tiles`.** Far lines cross many tiles. With 24 tiles per sector, a 41,000 ft patch
  reloaded tiles for every few hundred points. The sector size changes only memory and time: a
  2,500-point test patch run with 48 tiles per sector gave the same five answer fields at every
  point as the run with 24.
- **Curvature and refraction.** The same as the atlas (coefficient 0.857, refraction k = 1/7).
  At 30,000–41,000 ft they drop the target by about 18–35 ft relative to the eye.
  - A refraction coefficient between 0.10 and 0.20 instead of 1/7 moves that by at most about
    2 ft.
  - Stronger refraction, as over cold lakes, moves it more.
  - Answers within a few feet of clearing are uncertain this far out.
- **Layer.** All three screens and all 34 patches: 2,464,288 points, 39,301 tiles at z12–18.

### dome-2 (published in atlas-v2-landmark-15, 24 December 2026)

dome-1 plus six windows: the neighbours of the best dome-1 windows, and the strongest 2 to 4 mile
cluster to the south. 18 windows, 148,380 points (the 1,120 points shared by quann_east and
quann_north identical). Every sample was identical to the reference engine.

| Window | Distance | Points | Measured | Of which ≥ 50% | Median share (measured) | Blocked | Eye inside |
|---|---|---|---|---|---|---|---|
| lakeshore_south (University Bay marsh, south of lakeshore_preserve) | 11,900 ft | 8,200 | 2,769 | 2,706 | 0.94 | 4,268 | 1,160 |
| clayton (County Road MM, near Clayton Park) | 20,700 ft | 10,000 | 5,917 | 4,880 | 0.67 | 3,621 | 459 |
| mcpike_east | 6,300 ft | 6,000 | 170 | 85 | 0.49 | 2,281 | 3,549 |
| clayton_north | 20,100 ft | 7,600 | 1,990 | 304 | 0.42 | 4,151 | 1,440 |
| mcpike_north | 6,200 ft | 6,400 | 182 | 51 | 0.32 | 1,593 | 4,625 |
| university_bay_east | 13,500 ft | 10,000 | 2,668 | 493 | 0.20 | 7,110 | 222 |

- **A window that was stopped.** yahara_trail (24,700 ft south-east, on the Lower Yahara
  River Trail) was stopped during its full run. Its workers held about 6 GB and host swap grew
  by about 740 MB while it ran beside the ring screen. Its partial output was deleted and it is
  not in the layer.
- **Memory.** A window's read rectangle runs from the window to the Capitol, so memory grows
  with distance: 20 million cells at 20,000 ft due south, 100 million at lake_farm. Windows
  beyond about 20,000 ft should run alone, with fewer workers.
- **Commit not recorded.** As for dome-1, `run.commit` is null.
