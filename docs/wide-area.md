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
