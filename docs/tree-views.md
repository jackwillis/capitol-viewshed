# See-through trees and the poster samples — 31 December 2026

**Status.** An experiment and two sample posters. The published atlas is unchanged. Nobody has checked any of this on the ground.

- [Sample 1](posters/sample-1-published-score.pdf): the published score (release `atlas-v2-landmark-16`), which covers 29% of the
  area; elsewhere it shows only the line to the statue tip.
- [Sample 2](posters/sample-2-see-through-trees.pdf): the whole central area, with see-through trees.

## Model

Buildings are solid. Each tree crown thins the view, most at its middle, with a Gaussian falloff, and trees in a row add up.
Details are at the top of `src/tree_views.py`. Orange means at least 1% of the dome shows even with solid trees. Purple means the
view depends on bare branches.

| Share of land spots | |
|---|---:|
| Dome seen even if trees are solid | 5.2% |
| Also seen through branches (at least 5% of the dome's light gets through) | 8.4% |
| Lost behind trees, nothing else in the way | 5.2% |

With thicker trees (`high`) at least 5% gets through at 10.5% of land spots, with thinner (`low`) 15.3%, against 13.3% for `mid`. The two
bracket runs used a coarser grid. They are sensitivity cases, not bounds.

## Checks

- **Against the published score**, solid trees, 40,942 random scored land spots: agree on seen or not at 97.6%, same score band at 96.1%.
  On water (19,058): 99.1% and 97.0%.
- **Is a crown denser in the middle?** 80% of pulses touched something near the centre, 66% near the edge. Most of that is
  thickness: density per metre is nearly flat. So the falloff is gentle (`SIGMA = 1.0`), and a Gaussian in density is a modelling choice.
- `tests/test_tree_views.py`: synthetic scenes with known answers.

## Limits

Density comes from laser pulses going down, but people look sideways. Evergreens are not told apart. "Tree" is a proxy
(multiple-return pulses outside a building footprint). Winter view only; the survey is from April 2024.

## Rebuild

Outside the analysis image: `pip install numpy scipy scikit-image rasterio laspy lazrs pyproj shapely pillow reportlab img2pdf pypdf
pypdfium2 pyarrow requests`, plus gcc and the Liberation fonts. `<site>` is the unzipped release bundle.

```sh
python src/tree_views_fetch.py <lidar>       # ~1 GB
python src/poster_base.py <base>             # <base> must exist
python src/tree_views.py prep --lidar <lidar> --base <base> --out <tree>     # ~1.5 min
python src/tree_views.py run --out <tree>                                    # ~20 min on 4 cores
python src/tree_views_check.py <tree> <site>
python src/poster.py --site <site> --base <base> --out sample-1.pdf
python src/poster.py --site <site> --base <base> --views <tree>/views_mid.npz --out sample-2.pdf
```

Streets, water, parks and buildings: © OpenStreetMap contributors, Overture Maps Foundation; some buildings from Microsoft (ODbL).
