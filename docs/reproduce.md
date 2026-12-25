# Three supported ways to rebuild things (#2, #4)

Checked on 24 December 2026 on one computer (AMD Ryzen 5 6600H, Fedora 45, rootless podman).

| Path | Needs | Time | What it proves |
|---|---|---|---|
| **A.** Tests and a synthetic site | a clean checkout and a network | about 80 s, plus the image build | the code works; nothing about real data |
| **B.** Map tiles from saved measurements | the [essential recovery part](recovery.md) | 40 s | the display follows from the saved measurements; no sightline is computed |
| **C.** One recomputed sample | the essential and working parts | 20 s | the renderer still gives the saved numbers |

## A. Clean checkout

```sh
scripts/in-container.sh python -I -m pytest -q -rs tests                      # builds the image the first time
scripts/in-container.sh python -I src/build_site.py --out _site --fixture
python3 -m http.server 8000 --bind 127.0.0.1 --directory _site               # http://127.0.0.1:8000/
```

`-rs` lists what was skipped. In the base image that is the compiled engine (43 tests, no compiler), the recovery
bundle (16, no git or zstd) and the phone-emulation module (no browser). To run those as well:

```sh
podman build -t capitol-atlas:scan -f Containerfile.scan .
CAPITOL_IMAGE=capitol-atlas:scan scripts/in-container.sh python -I -m pytest -q -rs tests/test_landmark_scan.py
python3 -m venv /tmp/v && /tmp/v/bin/pip install pytest playwright numpy rasterio shapely pyproj pillow
/tmp/v/bin/python -m pytest -q tests/test_recovery_bundle.py
CHROMIUM=/usr/bin/chromium-browser /tmp/v/bin/python -m pytest -q tests/test_mobile.py
```

## B. Display from saved measurements

```sh
scripts/in-container.sh python -I src/reproduce.py display --snapshot snapshot-13 --out <new dir>
```

It checks the hash of each of the 479 cell files, draws the score, share and size tiles, and compares them with the
saved snapshot. To try a palette, edit a copy of `web/layers.json` and pass it with `--registry`: the tiles' bytes
then differ and the report confirms that no pixel changed class. It never writes to the saved snapshot. The weight,
size scale and band edges can also change without sightlines; [next-decisions.md](next-decisions.md) lists what cannot.

## C. One bounded recomputation

```sh
python3 src/landmark_preflight.py                                             # are the saved rasters the recorded ones?
scripts/in-container.sh python -I src/reproduce.py example --out <new dir>
```

This recomputes the fixed Capitol Square sample (1,156 observers, 669 evaluated) from the saved rasters and compares
every measured field with the digests in `config/reproduce_example.json`. `--engine` takes `reference`,
`shared-chords` (default) or, in the scan image, `compiled-scan`. If the result differs, `--saved
data/derived/landmark_extent/batch/square/sample_reference_w1_b16/observers.npz` shows by how much.

A full window uses the [batch runner](landmark-batch.md). Its run keys hash `landmark_batch.py`, `landmark_fast.py`,
`landmark_extent.py`, `solid_column.py` and `terrain_los.py`: **editing any of them, even a comment, stops saved runs
from resuming.** Put new engines in new files, as `landmark_scan.py` does. `reproduce.py` is not hashed.

## What "reproduced" means here

**Bit-identical, tested on this computer:**

- The example, with all three engines, in three image builds: the original, a fresh build from this branch, and the
  scan image, whose libm is a different build.
- All 38 snapshot-13 regions from their raw runs, and all 4,161 snapshot tiles.
- The preview 16 archive, repackaged from its saved parts: SHA-256 `96306fb0…ce67`, the published one.
- The slice 1 and slice 2 rasters that later steps read, recomputed from the saved raw survey files without a
  network (6 minutes, 24 files). Manifests differ, because they hold dates and timings.
- Two complete solid-column windows (`validate_land.py`, then `solid_column.py`, 4 minutes).

**Not established:**

- **Other processors, operating systems or numpy builds.** Sines and arctangents may differ in the last bit there, and
  a ray at an exact edge could then change class. No tolerance has been agreed, so a mismatch is reported as a
  mismatch. The CI job checks that the engines agree with *each other* on GitHub's processors, on synthetic scenes only.
- **The full solid-column run** (38 min, 12 workers) was not repeated.
- **Downloads.** Providers may change their files. The recovery bundle keeps checksums of the ones used.
- **Ubuntu packages** are not pinned beyond the base image digest. Python packages are, in `constraints.txt`.

## Container or host

Run **everything that computes or draws** in the container: slices, engines, snapshots, packaging, `reproduce.py`.

These run on the host on purpose:

| Host step | Why |
|---|---|
| `recovery_bundle.py`, `landmark_preflight.py` | plain Python, so that recovery needs no image |
| `tests/test_mobile.py`, `scripts/palette_phone/` | need a real browser |
| `python3 -m http.server`, git, gh | no analysis |
| `prepare_release.py`, `release_bundle.py` | plain Python; either place works, but compressed bytes can depend on the zlib build, so **make a release candidate in the container** |

In a worktree whose `data/` links to another checkout, `in-container.sh` now mounts the link targets too, read-only. A
run there can read the shared rasters but cannot overwrite them.

## Packaging time

Packaging preview 16 (46,490 files, 35,106 distinct tiles) took 45 minutes, 98% of it sorting pixels to list each
tile's colours. `src/tile_colours.py` packs each pixel into one integer first: **37 to 40 seconds**, the same archive byte
for byte. Every tile is still read, hashed and decoded once per run; no result is kept between runs, so an altered
tile cannot pass on an earlier check. One run of the old code and three of the new, on 24 December 2026; the old run
shared the computer with other work.

What remains, none of it urgent: drawing a snapshot's 4,161 tiles (35 s); verifying and
staging a release (about 7 s); and one test that draws every tile several times, about 50 of the suite's 65 seconds.
