# See-through trees, uncertain objects and the poster samples — 1 January 2027

**Status.** Two experiments and three sample posters. The published atlas is unchanged. Nobody has checked any of this on the ground.

- [Sample 1](posters/sample-1-published-score.pdf): the published score (release `atlas-v2-landmark-16`), which covers 29% of the
  area; elsewhere it shows only the line to the statue tip.
- [Sample 2](posters/sample-2-see-through-trees.pdf): the whole central area, with see-through trees.
- [Sample 3](posters/sample-3-chance-of-a-view.pdf): the chance of a view, when poles, wires, trucks and bridges are uncertain too.

## Model

Buildings are solid. Each tree crown thins the view, most at its middle, with a Gaussian falloff, and trees in a row add up.
Details are at the top of `src/tree_views.py`. Orange means at least 1% of the dome shows even with solid trees. Purple means the
view depends on bare branches.

| Share of land spots | |
|---|---:|
| Dome seen even if trees are solid | 5.2% |
| Also seen through branches (at least 5% of the dome's light gets through) | 8.4% |
| Lost behind trees, nothing else in the way | 5.2% |

With thicker trees (`high`) at least 5% gets through at 10.5% of land spots, with thinner (`low`) 15.3%, against 13.3% for `mid`. They are
sensitivity cases, not bounds.

## Checks

- **Against the published score**, solid trees, 40,942 random scored land spots: agree on seen or not at 97.6%, same score band at 96.1%.
  On water (19,058): 99.1% and 97.0%.
- **Is a crown denser in the middle?** 80% of pulses touched something near the centre, 66% near the edge. Most of that is
  thickness: density per metre is nearly flat. So the falloff is gentle (`SIGMA = 1.0`), and a Gaussian in density is a modelling choice.
- `tests/test_tree_views.py`: synthetic scenes with known answers.

## Sample 3: objects as layers with odds

Samples 1 and 2 read everything that is not a tree as solid from its highest return to the ground. `src/object_views.py` keeps
buildings solid and cuts every other object into 1 m layers. It follows each laser pulse along its slant and counts hits and passes per
layer. Only where no pulse arrived does it use a judged value for the type of object. Each spot is tested in 32 possible worlds, with one draw
per object, vehicles absent in half of them, and tree density spread over the low-high range above.
Using hits from above as the odds of blocking a sideways view is an assumption.

| Land spots | |
|---|---:|
| Dome seen in sample 2 (on the same spots) | 12.9% |
| At least a 50% chance in sample 3 | 15.8% |
| At least 95% / at least 10% | 10.9% / 19.3% |

**Check.** Where two flight lines overlap, one line's odds were compared with the other line's pulses, in the half of the area not used for
learning:

| Odds said | 6% | 14% | 30% | 50% | 68% | 84% | 91% |
|---|---:|---:|---:|---:|---:|---:|---:|
| Other line hit | 4% | 16% | 28% | 41% | 60% | 75% | 77% |

This tests the layers that pulses reached. It does not test the judged values, or whether a person sees the dome. The chances are the model's,
under its assumptions.

From about 50% up, the odds run high: the other line hit less often than they said.

**What moves the result.** One assumption changed at a time, on the same 16,000 random land spots, before the four bug fixes below:

| Assumption | Land spots with at least a 50% chance |
|---|---:|
| As drawn | 16.1% |
| "Seen" means 1% / 10% / 20% of the dome, not 5% | 19.6% / 13.7% / 11.2% |
| Trees block sideways half / twice / three times as much | 18.0% / 13.7% / 12.5% |
| Other objects all solid / all gone | 13.2% / 17.8% |
| Thin objects where no pulse reached: always open / always blocking | 16.5% / 15.2% |
| Any other type where no pulse reached, either way | 16.0% to 16.3% |

These are stress tests, not measured ranges. Not tested: crown bottoms and trunks, filled survey gaps, and people on bridges or decks.

**Fixed after review** (pull request 20): several returns from one pulse in one layer counted as several hits; pulses of unknown slant counted
as hits but never as passes; the pulse tracer could step over a layer; and a viewer's own crown cell did not dim the view. Together they moved
0.06% of land spots across the 50% line. Each has a test that failed before its fix.

## Where the answer holds up

[This map](posters/where-the-answer-holds.pdf) (`src/shaky.py`) judges every spot again with trees blocking sideways half or three times as
much, other objects all gone or all solid, and 1% or 20% of the dome counting as enough. Two runs with everything kind, or everything harsh,
bracket every mix in between.

| | Land | Water |
|---|---:|---:|
| Yes in every mix | 7.6% | 74.4% |
| Leaning yes | 8.2% | 9.4% |
| Leaning no | 7.8% | 3.9% |
| No in every mix | 76.5% | 12.3% |

Of the shaky land spots, one change alone flips the answer: how much counts as enough at 54%, trees at 34%, other objects at 29%. Holding up
here does not mean certain: every mix shares the same survey, buildings and ground.

## Photo check

`src/photo_spots.py` picked twenty spots on mapped sidewalks, paths and parks: four pairs decided by trees, three pairs decided by other objects,
two partial views and four controls. The two spots of a pair are 25 to 90 m apart, and the model says yes at one and no at the other.

- [`photo-check/spots.csv`](photo-check/spots.csv) holds the predictions, written before any photo was taken. Do not open it before the walk.
- [`photo-check/walk.csv`](photo-check/walk.csv) and the [walking sheet](photo-check/walking-sheet.pdf) leave the predictions out.
- Six spots (`held_back`) test a changed model. They must not be used to tune it.

**Rule set in advance.** Change the tree or object setting only if the new value also predicts the six held-back spots better. Twenty photos can show
that a setting is wrong. They cannot prove that the percentages are right for the whole city. Access was read from a map, not checked.

## Greater Madison, bare ground only

[This map](posters/greater-madison-bare-ground.pdf) (`src/wide_ground.py`) goes eight miles out in every direction. It has no trees and no
buildings, which can only take views away, so it shows where a view is still possible, not where there is one. The ground is the USGS 1/3
arc-second model, about 10 m. The scan starts at the dome and sweeps outward, which takes about 12 seconds.

| Miles from the dome | 0-1 | 1-2 | 2-4 | 4-6 | 6-8 |
|---|---:|---:|---:|---:|---:|
| Top of the statue open | 99% | 98% | 82% | 61% | 38% |
| All of the dome open | 95% | 93% | 69% | 41% | 20% |

Shares are of land and water together. **Check:** looking in from 1,500 random spots gave the same yes or no at 98.7%, and the same share of the
dome to within a tenth of its height at 98.5%. That tests the method, not the elevation model, and nobody has checked it on the ground.

## Speed: jumping over empty blocks

A coarse map keeps the highest thing in each 4, 16 and 64 m square. Where a whole square stays below the skyline so far, and below the
dome, the sightline jumps across it in one step. The full sample 3 run went from 1,312 to 189 seconds on 4 cores (6.9 times faster), and every
saved value is identical. On 12,000 random spots, several other sets of square sizes gave 6 to 8 times.

## Limits

Density comes from laser pulses going down, but people look sideways. Evergreens are not told apart. "Tree" is a proxy
(multiple-return pulses outside a building footprint). Winter view only; the survey is from April 2024.

## Farther out: the northwest slice

[Map](posters/northwest-slice.png) and `results/northwest-trees-1`: compass directions 300 to 335 degrees, out to eight miles, a spot every 10 m.
`src/wide_trees.py` works in strips that fan out from the dome, at the same half-metre detail. Trees use the density fitted downtown; other
objects are all solid or all gone. Share of land where at least 5% of the dome shows:

| Miles | Hills alone (statue tip) | Objects solid | Objects gone | Harshest (20% of the dome) | Kindest (1%) |
|---|---|---|---|---|---|
| 4 to 6 | 50.5% | 4.0% | 6.7% | 2.0% | 16.4% |
| 6 to 8 | 40.9% | 14.0% | 16.0% | 6.3% | 23.9% |

Checks: in six directions downtown, strips and the original scene gave the same yes or no on 97.5 to 99.6% of spots. A separate walk through the
unturned squares, for 400 random land spots beyond four miles, agreed on 342 of 343 clearly blocked and all 4 clearly open; the other 53 were partly
blocked. At most 0.24% of land in any distance band was seen where the bare-ground map says no.

Limits: one slice says nothing about other directions. Crops and haze are left out. Nobody has checked any of it on the ground.

Cost, on 4 cores: 57 squares (4.1 GB) took 80 s to sort and 227 s to test, with about 4 GB of memory. The download took hours, because the
server limits its speed.

## Farthest views

[Map](posters/farthest.png), `results/farthest-1`, `src/farthest.py`. Not yet checked in person.

**Hills alone.** A sweep 65 miles out on the 30 m elevation model. The farthest ground with any line to the top of the statue is 36.0 miles southeast, east
of Janesville (42.7126, -88.8740). A quarter of the dome's height: 34.5 miles. Half: 30.2. All of it: 28.6, in the Baraboo Hills. The first three were
repeated on the 10 m model and agree within 0.1 mile. Ordinary refraction is assumed; on an unusual day light bends more or less.

**With trees and buildings.** Spots are tried farthest first, and laser points are fetched only where the line runs within 45 m of the ground, tightest place
first, stopping at the first thing in the way. About four in five blocked spots are blocked within half a mile of the eye.

| Place | Miles | Share of the dome's height | Note |
|---|---|---|---|
| Farm field near Durward's Glen, 43.45422, -89.60463 | 28.5 | 45% | open lane about 90 m long; private land |
| Tower Road, Baraboo Hills, 43.42976, -89.64372 | 27.8 | 55% | at the edge of a building on today's map; access not known |
| Blue Mound State Park, 43.02778, -89.84676 | 23.6 | 40% | clearing beside the park road; farthest public place found |

Searched: down to 22.0 miles for a quarter of the dome, 20.3 for half, and 20.2 along public roads and trails. At the first two places the whole line was also
walked with nothing skipped: same answer (40% and 50% at the exact points tried). One spot on the Blue Mound road reached 65%, but moving it a few inches put a
tree in the way, so it is not counted.

Limits: a 25 m grid misses small gaps. Wires count as solid: a power line across the Durward's Glen view cuts some spots from 45% to 30%. The scans are from 2017
to 2022, so trees have grown since. Nobody can pick out a statue by eye at 30 miles; on a clear day, expect binoculars.

## Saved results

[`results/`](../results) keeps the numbers behind each map, one folder per run: GeoTIFF layers, which open in QGIS, and a `label.json` with the
code version, the fitted settings, the data sources and a fingerprint of every file. Values are kept to a hundredth of a percent (the first runs, to a whole percent). A saved result is
never changed; a better run gets a new name. `python src/results.py check` confirms that nothing has changed, and the tests run it too.
The raw laser data and the half-metre scene are not kept: they are too big, and the scripts below rebuild them.

**Redraw without recomputing.** The streets, water and buildings are kept too, so a poster can be redrawn from `results/` alone, in any palette in
[`config/palettes.toml`](../config/palettes.toml). Tests keep each palette readable with red-green colour blindness.

```sh
python src/poster.py --base results/base-central-1 --result results/central-chance-2 --palette night --out night.pdf
```

`src/wide_ground.py poster` takes `--result results/madison-ground-2 --base results/base-madison-1` in the same way.

`src/screenprint.py` turns the same saved result into a three-ink screenprint: [films](posters/screenprint/separations.pdf) (24 by 30 inch sheet on
26 by 32 inch film, 600 dpi, 30 lines per inch), [the layers](posters/screenprint/layers.jpg) and [a mat mockup](posters/screenprint/mockup.jpg).
A prototype: no test print has been made. It needs the Barlow Condensed fonts from google/fonts (Open Font License).

`--wordless` makes a smaller, bolder one: a 10 inch map on a 12 inch square sheet, 8 dots to the inch, buildings merged into blocks, no title or
legend. Two versions are kept, each with proof, layers, tones and films in [`posters/screenprint/`](posters/screenprint):

- `lakes-*`: `--lakes <font file>` names the three lakes (Source Serif 4 Semibold Italic, Open Font License).
- `sailboat-*`: `--ducks --boat`, three-ink ducks on Lake Wingra and a sailboat on Lake Monona, no words.

`--city <font file>` writes a small Madison over Lake Monona, and `--mat` draws the sheet in a mat.
Each ink's layer is finished first, lettering gaps and drawings included (`tones.pdf`), and the dots are made from that (`separations.pdf`). Both are
CMYK with black ink only: the films are 0, 0, 0, 100. Page 1 is orange, 2 purple, 3 black.
The small films are 12.75 inches square, marks included, to fit a 13 inch wide printer. Print them at actual size. `*-print.png` is the trimmed sheet.

It is a picture, not a map to navigate by: orange is spread slightly so the avenues hold together, and filled in
behind the Capitol, where nothing was tested. The films are told apart by one, two or three pips.
The map data still needs its credit (© OpenStreetMap contributors, Overture Maps Foundation), on the back or beside the print.

Finer detail cannot be had from saved results. Blending between tested spots was tried: it drew false "maybe" outlines along every sharp edge, because
halfway between yes and no looks like maybe. Real detail takes testing more spots (a smaller `--stride`), which needs the half-metre scene. Packed
without loss, that scene is 247 MB for the central map (`src/pack_model.py` packs and unpacks it; it is too big for this repository).

## Rebuild

Outside the analysis image: `pip install numpy scipy scikit-image rasterio laspy lazrs pyproj shapely pillow reportlab img2pdf pypdf
pypdfium2 pyarrow requests`, plus gcc and the Liberation fonts. `<site>` is the unzipped release bundle.

```sh
python src/tree_views_fetch.py <lidar>       # ~1 GB
python src/poster_base.py <base>             # <base> must exist
python src/tree_views.py prep --lidar <lidar> --base <base> --out <tree>     # ~1.5 min
python src/tree_views.py run --out <tree>                                    # ~2.5 min on 4 cores
python src/tree_views_check.py <tree> <site>
python src/object_views.py prep --lidar <lidar> --tree <tree>               # ~1.5 min
python src/object_views.py run --tree <tree>                                 # ~3 min on 4 cores
python src/poster.py --site <site> --base <base> --out sample-1.pdf
python src/poster.py --site <site> --base <base> --views <tree>/views_mid.npz --out sample-2.pdf
python src/poster.py --site <site> --base <base> --chance <tree>/chance_4.npz --out sample-3.pdf
python src/shaky.py run --tree <tree>                                        # ~22 min on 4 cores
python src/photo_spots.py --tree <tree> --base <base> --out docs/photo-check
python src/photo_sheet.py --base <base> --spots docs/photo-check/walk.csv --out walking-sheet.pdf
python src/poster.py --site <site> --base <base> --shaky <tree>/shaky_4.npz --spots docs/photo-check/walk.csv --out holds.pdf
python src/poster_base.py <wide base> wide                                   # <wide base> must exist
python src/wide_ground.py run --out ground.npz                               # ~1 min
python src/wide_ground.py poster --ground ground.npz --base <wide base> --out greater-madison.pdf
```

Streets, water, parks and buildings: © OpenStreetMap contributors, Overture Maps Foundation; some buildings from Microsoft (ODbL).
