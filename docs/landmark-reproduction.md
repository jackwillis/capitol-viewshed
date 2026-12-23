# Reproduce the landmark measurements

Use the pinned analysis container from the repository root. A fresh checkout
contains the model and source configurations. Keep downloaded inputs and
derived rasters under `data/`. For an identical rerun, reuse the archived
inputs and compare their hashes with the original run record. A download
from a live provider may have changed.

```sh
scripts/in-container.sh python -I src/slice1.py
scripts/in-container.sh python -I src/slice2.py
scripts/in-container.sh python -I src/solid_column_full.py
```

The slice scripts use the configured input tiles and caches. See [data
sources](data-sources.md) for the vendor delivery and [the full solid-column
run](solid-column-full-run.md) for the gap scenarios and reference timings.

Restore the archived OSM outline to `data/raw/osm/capitol_square.json` when
reproducing an existing run. For a fresh experiment, obtain the current
geometry of way 26720999, for example with the Overpass query
`[out:json];way(26720999);out geom;`. Save the response at that path and
record its date and checksum. The current outline may differ from the one
used in the original experiment.

```sh
python3 src/landmark_preflight.py
scripts/in-container.sh python -I src/landmark_extent.py --window
```

Preflight uses only Python 3.11 or later. It reports missing rasters or
manifests, verifies the raster checksums, and checks that the solid-column run
used the current Slice 2 manifest. The renderer repeats the raster checks
before it opens the verified inputs. The preflight also checks that the
configured outline is present.

For a batch benchmark, first compare its Capitol Square measurements and tip
classes with the serial window result using the same sample stride and
render resolution. Use separate run directories for different worker counts.
Measure both input preparation and rendering wall time. Measure East
Washington separately because longer sightlines can change the work per
observer. A successful fixture test alone does not establish real-data parity. The [batch runner](landmark-batch.md) does these comparisons and records the results.

The local analytical point inspector can explain the source classes when the
query grid is present. Generate it with
`scripts/in-container.sh python -I src/point_query.py` and rebuild the local
preview with `scripts/preview.sh`. The native query grid sits outside the
current approved public release inventory. Publishing it requires an updated
release decision under #8.

## Scoring sensitivity from existing viewpoints

This review uses the rounded, documented landmark measurements from
[the extent experiment](landmark-extent.md). The illustrative score combines
visible dome-group fraction and apparent size. The size term is
`1 - exp(-visible_square_degrees / 5)`, and the score is 100 times the weighted
average. These are desk results from the solid-column scenario.

| Viewpoint | Dome group visible | Visible square degrees | 25% fraction | 60% fraction | 85% fraction |
| --- | ---: | ---: | ---: | ---: | ---: |
| State Street, about 2,500 ft | 36% | 2.4 | 38 | 37 | 37 |
| Capitol Square, 360 ft at 150° | 23% | 49 | 81 | 54 | 35 |
| Olin Park desk point | 67% from rounded areas | 1.0 | 30 | 47 | 59 |

The close partial view leads when apparent size carries more weight. Olin
leads when completeness carries more weight. State Street ranks above Olin at
25% fraction weight and below it at 60%. The Olin fraction uses the published
rounded areas, 1.0 of 1.5 square degrees. The narrative reports 69% using the
unrounded result.

The vegetation-removal bracket raises State Street from about 36% to 96%.
Using the same rounded reference area of 6.6 square degrees gives approximate
scores of 78, 86, and 92 at the three weights. That moves State Street ahead
of the other two baseline scores at the last two weights. This is a
one-viewpoint sensitivity check. A scenario-wide ranking requires the
corresponding measurements for the other viewpoints. Show the fraction and
apparent size alongside the score when comparing views.
