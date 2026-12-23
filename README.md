# capitol-viewshed

Working repository for **Capitol Views**, a map of Madison for exploring where
the Wisconsin State Capitol may be visible, and why. See
[`docs/product-and-technical-plan.md`](docs/product-and-technical-plan.md).

## Running

Everything runs in one container image (GDAL 3.12.2 plus pinned Python
packages), with podman or docker:

```sh
scripts/in-container.sh python -I src/inspect_sources.py   # Slice 0 source inspection
scripts/in-container.sh pytest -q                          # synthetic tests
```

Slice 1 (terrain-only experiment, layered map viewer):

```sh
scripts/in-container.sh python -I src/slice1.py        # analysis -> data/derived/slice1/
scripts/in-container.sh python -I src/display.py       # display polygons -> web/data/
scripts/in-container.sh python -I src/build_site.py --out _site --fixture   # what Pages publishes
```

See [`docs/slice1-methods.md`](docs/slice1-methods.md). GitHub Pages publishes only a synthetic
fixture until the redistribution terms for derived data are confirmed.

Slice 2 (2024 surveyed-surface experiment; needs a complete Slice 1 run, checked by `src/handoff.py`):

```sh
scripts/in-container.sh python -I src/slice2.py          # surface model -> data/derived/slice2/
scripts/in-container.sh python -I src/display2.py --tiles
scripts/in-container.sh python -I src/validate_land.py   # stratified land check from saved outputs
scripts/in-container.sh python -I src/solid_column.py    # GDAL vs exact solid columns: samples + two complete windows (~3 min)
scripts/in-container.sh python -I src/display_tiles.py   # unknown-preserving display, tile fidelity
scripts/in-container.sh python -I src/unknown_zoom.py    # hatch / outline / minimum zoom for unknown (~9 min)
```

See [`docs/slice2-surface-status.md`](docs/slice2-surface-status.md) and
[`docs/slice2-validation-display.md`](docs/slice2-validation-display.md).

### Local map preview (real layers, unpublished)

```sh
scripts/preview.sh          # builds _preview/ and serves http://127.0.0.1:8000/
```

Open `http://127.0.0.1:8000/` in a browser. Append `?model=surveyed-surface` or
`?model=model-difference` to open a given layer. For a phone layout, use the browser's
responsive/device mode. `BIND=0.0.0.0 scripts/preview.sh` serves it to every device on
your network while it runs: only do that on a network you trust, because the layers
are not yet cleared for redistribution (#8). Never publish `_preview/`.

Publishing real layers (only once #8 settles the terms): the CI build stays
`--fixture` until then. The shortest path is to attach the generated `web/data/`
layers to a GitHub Release. The Pages workflow would then download them, check
their SHA-256 against a committed list, and build with `--local-data … --allow-derived-data`.
That keeps 28 MB of derived data out of git and ties the site to a specific
analysis version.

The first call builds the image from `Containerfile`. Downloaded source data
goes to `data/` (gitignored); see [`docs/data-sources.md`](docs/data-sources.md).
