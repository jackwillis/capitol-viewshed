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

The first call builds the image from `Containerfile`. Downloaded source data
goes to `data/` (gitignored); see [`docs/data-sources.md`](docs/data-sources.md).
