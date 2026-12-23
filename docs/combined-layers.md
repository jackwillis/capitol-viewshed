# Combined layers and building footprints (#12) — 23 December 2026

**How to view (local only; real-data derivatives are not published until #8).**

```
scripts/in-container.sh python -I src/atlas_tiles.py          # ~12 min a layer on this machine
scripts/in-container.sh python -I src/buildings_overlay.py    # ~20 s
scripts/in-container.sh python -I src/build_site.py --out _preview --local-data web/data --allow-derived-data
python3 -m http.server 8765 --bind 127.0.0.1 --directory _preview
```

Open `http://127.0.0.1:8765/`. URL states:
- `?layers=terrain,surface&engine=exact`, `?layers=terrain` and `?layers=surface&engine=gdal`
- `?model=solid-vs-gdal`
- `&overlays=building-footprints`
- `&z=17&lat=43.0738&lon=-89.3868`

**Release bundles.** The engine menu lists only engines with both a surface and a joint layer in the registry, and it is hidden when only one remains. An unavailable `?engine=` falls back. This makes the viewer compatible with the `combined-exact` release profile in [release-publication.md](release-publication.md); checked by removing the GDAL layers from a built registry. The `baseline` profile needs the `solid-column` registry entry, which this viewer no longer lists; that profile is tied to the `a1c3f81` viewer.

The public fixture build lists no experimental layer. It draws synthetic squares for the footprints.

## What the panel does

- **Toggles.** Two checkboxes, *Terrain only* and *2024 surveyed surface*, plus a choice of surface calculation (exact solid columns or GDAL).
  - With one on, that model is shown.
  - With both on, a precomputed **joint layer** is shown.
- **Other views** (radios) are mutually exclusive with the toggles: the review layer, the difference layer, and the older vector layers.
- **Failure.** If a selection fails to load, the map, legend and controls return to the last good state. If nothing has loaded yet, they are cleared, rather than left naming a layer that is not on the map.
- **Testing hook.** The panel records `{controls, active layer, ok}` in `#models[data-state]` after every change.

**Checked in headless Chromium.** Eight URL states all match the layer actually shown; a missing joint-layer metadata file leads to the cleared state with an explanatory status line. Three bugs found this way were fixed:
- a syntax error;
- a data-version line that failed on the new manifest format;
- the old ordering, which added the layer to the map before the legend could fail.

## Joint classes: computed, not blended

The joint layer is classified cell by cell from the two 1.5 ft rasters, after their manifests and hashes are verified. It is never made by overlaying two semi-transparent layers.

Precedence: out of range > unknown > eye inside > the pair. Any unmapped combination stops the build.

| Class | Colour | Land share (exact / GDAL) |
|---|---|---|
| Both models permit line of sight | purple `#5e3c99` | 3.8% / 4.0% |
| Terrain permits; surveyed surface blocks | amber `#fdb863` | 50.2% / 50.1% |
| Neither permits | grey `#4d4d4d` | 1.4% / 1.4% |
| Eye inside the surveyed surface | teal `#01665e` | 42.9% / 42.9% |
| Unknown in either model | black/white stripes, light ground from z16 | 1.7% / 1.7% |
| Terrain blocks, surface permits (inconsistent) | red `#d7191c` | 0 / 0 (listed in the legend so a future error would show) |

**Palette choice.** The palette is ColorBrewer PuOr plus BrBG teal, so each hue answers one question: purple means a view in both models, amber means a view only if nothing stood on the ground.

**Contrast.** Measured after the viewer's basemap filter, using CIEDE2000 with Machado 2009 simulation:
- weakest class against the basemap: ΔE 8.3 (amber against a major road, tritanopia);
- weakest pair of classes: ΔE 9.5 (neither and inside, protanopia).

**Fidelity.** This is the area drawn in each class divided by its native 1.5 ft area, at z12 / z15 / z16 / z18, for the exact joint layer:

| Class | z12 | z15 | z16 | z18 |
|---|---|---|---|---|
| both | 0.95 | 1.00 | 0.99 | 1.00 |
| terrain only | 0.60 | 0.93 | 0.93 | 0.99 |
| inside | 0.52 | 0.82 | 0.84 | 0.97 |
| neither | 0.56 | 0.90 | 0.92 | 0.99 |
| unknown | 27.7 | 8.0 | 7.5 | 2.2 |

**At city scale (z12–13) unknown is drawn over 23–28 times its real area**, because any pixel containing a single unknown cell is striped. A threshold on unknown fraction trades this against hiding unknown. In the table below, "unknown not marked" is the share of unknown cells left undrawn, and "known cells under stripes" is the share of known cells inside striped pixels. Full results are in `data/derived/atlas_shots/threshold_hatch.json`.

| Zoom | Stripe pixels with unknown ≥ | Unknown not marked | Known cells under stripes | Striped area ÷ unknown area |
|---|---|---|---|---|
| z12 | any | 0.5% | 29% | 27.7 |
| z12 | 5% | 49% | 2.0% | 2.1 |
| z12 | 10% | 73% | 0.5% | 0.6 |
| z15 | any | 5.2% | 7.8% | 8.0 |
| z15 | 5% | 23% | 1.8% | 2.2 |

No threshold is both honest about where unknown exists and proportionate in area. **This is a decision for Jack**:
- keep "any unknown is striped" (current; overstates);
- use a 5% threshold, with the legend saying "mostly unknown places striped; zoom in for all";
- or start the stripes at z14.

## Building footprints (context overlay)

- **What it is.** OpenStreetMap building outlines, drawn as a thin dark outline only from zoom 14. They have no fill, so the visibility colour under them stays readable. Default off, with a legend line when on.
  - Source: 4,504 features (ways and relations) from the OSM state of 2026-12-23T06:44Z, licensed ODbL.
  - The raw file's hash and the query are kept in `web/data/buildings.meta.json`.
- **What it is not.** It is not a visibility model and says nothing about access. A future terrain-and-buildings model would get its own selector entry, not this overlay.
- **Alignment with the survey.**
  - 94.4% of footprint cells are raised more than 8 ft above the DEM, compared with 53.9% in a 3 ft ring just outside.
  - The best shift within ±4.5 ft is (+1.5, −1.5) ft, which raises the share only to 94.9%.
  - Read: aligned to within about one cell. Trees over roofs and overhangs blur both figures.
- **Dates.** OSM features are not dated per building, so some may postdate or predate the April 2024 survey.
- **Other sources.** The City of Madison's public map services list no building-footprint layer. Dane County and Microsoft footprints are alternatives for #8 to weigh.

## Evidence

- Screenshots: `data/derived/atlas_shots/`
  - phone (390×844 at 3×) and desktop (1400×900);
  - terrain, surface, combined, and combined with buildings;
  - city (z13), neighbourhood (z15) and street (z17);
  - comparison sheets: `sheet-*.png`.
- Metadata for each layer: `web/data/atlas-*.meta.json`, with per-zoom metrics and source hashes.

## Open

- A test on a physical phone.
- Tap or point queries on the joint layer (#3).
- Tracestrack contrast (needs a key, #7).
- The city-scale unknown decision above.
- Build time: ~12 minutes a layer, dominated by swap on a 14 GB machine.
