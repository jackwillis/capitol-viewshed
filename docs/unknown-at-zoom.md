# Showing "unknown" at coarse zooms: hatch, outline, minimum zoom (#3, #6, 22 December 2026)

**What unknown means.** Unknown means the two gap scenarios give different answers. It covers 1.0% of the cells of the 2024 surveyed-surface layer (585,751 cells), and 89% of it lies within 3 ft of another class.

**Why it is hard to show.** At any zoom coarser than the native 1.5 ft, a pixel rule either hides unknown or paints known ground as unknown ([slice2-validation-display.md](slice2-validation-display.md) §3).

**Method.** Four treatments are compared in each zoom's own Web Mercator pixel grid, z12–z17, built with gdalwarp `-et 0` from the native classes (`src/unknown_zoom.py`, which writes `data/derived/slice2/unknown_zoom.json` and the crops). z18 is the native grid, where any rule shows every unknown cell.

| Treatment | Rule |
|---|---|
| fill | any unknown in the pixel → unknown (the `pixel_any_unknown` pipeline) |
| min_zoom | below z17, only pixels ≥ half unknown are unknown; from z17, fill |
| hatch | pixels ≥ half unknown are filled. Other pixels containing unknown keep their most common known class, under 1-pixel diagonal stripes of the unknown colour (every 4th diagonal, aligned across tiles) |
| outline | pixels ≥ half unknown are filled. Other pixels containing unknown are unknown only on the edge of the region |

**Measures:**
- *Unknown not marked:* native unknown cells in pixels that neither show the unknown colour nor touch a pixel in the same region that does.
- *Known painted unknown:* known native cells under pixels drawn in the unknown colour.
- *Under marking:* known cells inside marked pixels. Under a hatch these still show their own class.

## Results (whole area)

Unknown not marked, and known painted unknown:

| Zoom | fill | min_zoom | hatch | outline |
|---|---|---|---|---|
| z12 | 0% · 58% | 95% · 0% | 0.6% · 15% | 71% · 9% |
| z13 | 0% · 48% | 90% · 0% | 1.0% · 12% | 35% · 17% |
| z14 | 0% · 31% | 80% · 0.1% | 3.5% · 7.7% | 8.2% · 20% |
| z15 | 0% · 16% | 67% · 0.1% | 8.0% · 4.0% | 1.5% · 13% |
| z16 | 0% · 6.9% | 50% · 0.1% | 11% · 1.8% | 0.4% · 6.4% |
| z17 | 0% · 3.0% | 0% · 3.0% | 10% · 0.8% | 0% · 2.8% |

How each treatment behaves:
- **Hatch.** Across all zooms, 0.6–11% of unknown goes unmarked and 1–15% of known ground is painted unknown, while the known class stays visible between the stripes. Its misses grow with zoom, because small regions of unknown can fall between stripes.
- **Minimum zoom.** It hides 50–95% of unknown below z17: a clean map that is silent about unknown.
- **Outline.** It fails at z12–z13, where it hides 71% and 35%, and paints more known ground than the hatch at z13–z15.
- **Fill.** Never hides unknown, but floods coarse zooms: at z12–z14 it paints 31–58% of known ground unknown.

## Legibility on a phone

**What I checked.** I looked at crops (`unknown_zoom_crops_z14.png`, `_z16.png`) rendered at one tile pixel = one CSS pixel, 390 CSS px wide (a phone), downtown. This is my own reading of the images, not a device or user test.

- **Hatch** reads at z14 as a purple texture over the grey and green classes. Streets in line of sight stay clearly orange. At z16 it is faint: the stripes are 1 CSS px, so on a 3× screen they become a tint rather than lines.
- **Fill** at z14 turns most of downtown magenta, so the known pattern of blocked streets and inside buildings is lost. At z16 it shows as specks and fringes, which read correctly as "thin edges of uncertain".
- **Outline** looks like fill with noise at every zoom shown.
- **Minimum zoom** looks cleanest and shows nothing of unknown below z17.

## Recommendation

**Use a hatch at z12–z15 and fill from z16.** Below z16 the legend shows the hatch swatch with the text: *"Hatched: this area contains places where the answer depends on how gaps in the survey are filled; zoom in to see them."* From z16 it shows the solid unknown swatch.

The combined rule:

| | Unknown unmarked | Known painted unknown |
|---|---|---|
| z12–z15 | ≤ 8% | ≤ 15% |
| z16 | 0% | 6.9% |
| z17 | 0% | 3.0% |

Why not the others:
- Minimum zoom on its own hides too much of the state steering asked to keep visible.
- Outline is worse than hatch where it matters.

**Scale dependence in the legend (#3).** Unknown is drawn exactly only at z18, the native 1.5 ft cell. Coarser zooms mark where it is but not its exact extent, and the stripes or fill cover some ground that is known.

**What it needs before the map can use it:**
- a raster-tile build per zoom, from the `pixel_rule_tiles` path with the hatch added;
- a hatch swatch in the legend;
- a check on a real phone screen.

The eye-inside state keeps its own colour in every treatment. Nothing is folded.

Not done: vector or GeoJSON versions (the current preview's 6 ft GeoJSON still hides about 60% of unknown), any tap result, and a device test.
