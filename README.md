# capitol-viewshed

Working repository for **Capitol Views**, a map of Madison for exploring where
the Wisconsin State Capitol may be visible, and why. The [live atlas](https://jackwillis.github.io/capitol-viewshed/)
compares terrain-only visibility with visibility modeled from the 2024 LiDAR surveyed surface. See
[`docs/product-and-technical-plan.md`](docs/product-and-technical-plan.md).

## Running

Start here: [three supported ways to rebuild things](docs/reproduce.md) (tests and a synthetic site, map tiles from
saved measurements, one recomputed sample), [recovering local data](docs/recovery.md), and the
[open decisions](docs/next-decisions.md). For the landmark experiment, see the
[fresh-checkout guide and input preflight](docs/landmark-reproduction.md).

Analysis runs in one container image (GDAL 3.12.2 plus pinned Python
packages), with podman or docker; [the exceptions](docs/reproduce.md#container-or-host) are deliberate:

```sh
scripts/in-container.sh python -I src/inspect_sources.py   # Slice 0 source inspection
scripts/in-container.sh pytest -q                          # synthetic tests
```

Mobile acceptance checks (#1) drive the fixture site in phone emulation and need Playwright
for Python and a Chromium build on the host (not in the image, so they are skipped there):

```sh
pip install playwright pytest numpy rasterio shapely pyproj   # in a venv; no browser download
CHROMIUM=/usr/bin/chromium-browser MOBILE_SCREENSHOTS=/tmp/mobile python -m pytest tests/test_mobile.py
```

Slice 1 (terrain-only experiment, layered map viewer):

```sh
scripts/in-container.sh python -I src/slice1.py        # analysis -> data/derived/slice1/
scripts/in-container.sh python -I src/display.py       # display polygons -> web/data/
scripts/in-container.sh python -I src/build_site.py --out _site --fixture   # build the synthetic fixture
```

See [`docs/slice1-methods.md`](docs/slice1-methods.md). The public site uses the
approved release pinned in [`config/pages-release.json`](config/pages-release.json).
Pull request builds use synthetic data.

Slice 2 (2024 surveyed-surface experiment; needs a complete Slice 1 run, checked by `src/handoff.py`):

```sh
scripts/in-container.sh python -I src/slice2.py          # surface model -> data/derived/slice2/
scripts/in-container.sh python -I src/display2.py --tiles
scripts/in-container.sh python -I src/validate_land.py   # stratified land check from saved outputs
scripts/in-container.sh python -I src/solid_column.py    # GDAL vs exact solid columns: samples + two complete windows (~3 min)
scripts/in-container.sh python -I src/display_tiles.py   # unknown-preserving display, tile fidelity
scripts/in-container.sh python -I src/unknown_zoom.py    # hatch / outline / minimum zoom for unknown (~9 min)
scripts/in-container.sh python -I src/solid_column_full.py   # exact solid columns, full area, both gap scenarios (~38 min, 12 workers)
scripts/in-container.sh python -I src/solid_column_review.py # invariants, consistency, changes vs GDAL
scripts/in-container.sh python -I src/class_tiles.py --layer gdal     # tiles: hatch to z15, fill from z16 (also: exact, compare)
python3 src/contrast_check.py surface_tiles                           # palette contrast over the basemap
scripts/in-container.sh python -I src/landmark_extent.py              # research (#13): which Capitol parts are seen (~45 s)
scripts/in-container.sh python -I src/landmark_batch.py --window square --engine shared-chords --workers 6   # resumable batched windows (#13, ~2 min)
scripts/in-container.sh python -I src/landmark_snapshot.py build --snapshot snapshot-2   # incremental experimental snapshot (#13, docs/landmark-snapshots.md)
scripts/in-container.sh python -I src/corridor_pilot.py run     # US 151 corridor pilot (#13, docs/corridor-pilot.md)
scripts/in-container.sh python -I src/corridor_strip.py --segment 12700:13300 --segment 26700:27300   # strip benchmark (#13, local)
scripts/in-container.sh python -I src/landmark_review_page.py --site <staged site> --sha <digest> --out <dir>   # local review copy (#13)
```

Canopy experiment 1 (#11; small windows only, see [`docs/canopy-experiment.md`](docs/canopy-experiment.md)):

```sh
scripts/in-container.sh python -I src/canopy_sources.py      # Dane County footprints, complete street-tree layer
scripts/in-container.sh python -I src/canopy_audit.py        # footprint / tree evidence audit (~20 s)
scripts/in-container.sh python -I src/canopy_experiment.py   # T/H/S0/S1/S2 ablation on four windows (~4 min)
scripts/in-container.sh python -I src/canopy_report.py       # summaries and figures
```

Hard-obstacle scope (#11/#12; one feasibility window, see [`docs/hard-obstacle-scope.md`](docs/hard-obstacle-scope.md)).
Dataset terms for the footprints and street trees (#8): [`docs/dataset-terms-footprints-trees.md`](docs/dataset-terms-footprints-trees.md).

```sh
scripts/in-container.sh python -I src/hard_obstacle_pilot.py --window west_washington   # HA/HB brackets (~2 min)
```

Field pilot (#5; plan only, nobody has visited; see [`docs/field-pilot.md`](docs/field-pilot.md)):

```sh
scripts/in-container.sh python -I src/field_pilot.py --sheet-dir <dir>   # sites, block split, sealed predictions, blind sheet (~1.5 min)
```

See [`docs/slice2-surface-status.md`](docs/slice2-surface-status.md) and
[`docs/slice2-validation-display.md`](docs/slice2-validation-display.md). The landmark-extent experiment (#13) is in
[`docs/landmark-extent.md`](docs/landmark-extent.md); it changes no layer.

### Local map preview

```sh
scripts/preview.sh          # builds _preview/ and serves http://127.0.0.1:8000/
```

Open `http://127.0.0.1:8000/` in a browser. Append `?model=surveyed-surface` or
`?model=model-difference` to open a given layer. For a phone layout, use the browser's
responsive/device mode. `BIND=0.0.0.0 scripts/preview.sh` serves it to every device on
your network while it runs. Use a trusted network because the local preview can
include research layers outside the approved public bundle. Never publish `_preview/`.

The Pages workflow uses the synthetic fixture while the release lock is null.
See [release preparation](docs/release-publication.md) for the checksum-verified
bundle, local preview, rights and approval records, and deployment steps.

The first call builds the image from `Containerfile`. Downloaded source data
goes to `data/` (gitignored); see [`docs/data-sources.md`](docs/data-sources.md).
