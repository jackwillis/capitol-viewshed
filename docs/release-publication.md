# Publishing the first Capitol Views atlas

The public workflow reads [the release lock](../config/pages-release.json). A null lock builds the synthetic site. A pull request or non-default-branch run builds the synthetic site regardless of the lock. The Pages upload and deployment jobs run only from the default branch outside pull requests. A real build fetches one named asset from one fixed release tag, verifies its pinned SHA-256 and validates its file inventory before staging the site.

## What stops a bad deploy

**In the workflow:** `build` needs both test jobs and `deploy` needs `build`. If a test fails, the compiled engine's
parity tests included, nothing is built or uploaded and the live site stays as it was. This holds for every push to
main, attended or not. The compiled engine makes no file in the build, but it made measurements in the published
layers, so a break in it should stop a release until someone has looked.

**In the repository settings, not set as of 24 December 2026:** main has no protection, so GitHub itself does not stop a
merge or a direct push with failing tests. Such a merge would change main but not the site. To block the merge too,
add a rule for `main` that requires a pull request and **all three** checks:

- `Tests (pinned GDAL image)`
- `Compiled engine parity (gcc)`
- `Build static site`

Requiring only `Build static site` is not enough. When a test fails that job is *skipped*, and [GitHub reports a skipped
job as "Success"](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-jobs-with-conditions),
even for a required check. A job that is renamed must be renamed in the rule. The rule also ends direct pushes to main,
which preview publication has used so far, unless it lets the owner bypass it.

**Deliberate exceptions:** the phone tests do not run in CI, so they block nothing. There is no switch to deploy past a
failed test, so **a rollback of the release lock waits for both test jobs too**. If a test breaks for an outside reason,
such as a package mirror being down, rerun it; the site keeps serving the last good version.

## Rights and release scope

The original WisconsinView delivery's FGDC metadata for the **Dane County DEM and classified LiDAR** states unrestricted access and use, and requests credit. The distributor check is whether that exact hosted delivery carries any additional terms for redistribution of derived class GeoTIFFs, GeoJSON and PNGs on GitHub Releases and Pages. Keep the lock null until that is resolved and Jack approves the staged atlas. The audit and the handoff to the preview work are recorded on [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-7983487929) and [#12](https://github.com/jackwillis/capitol-viewshed/issues/12#issuecomment-7983526447). [Delivery metadata](https://web.s3.wisc.edu/wsco-wisconsinview/lidar/Dane/Dane_2024_3DEP_Delivery/Metadata/Metadata.zip).

The package contains only rendered class layers and their sidecars, the analysis extent and target, the file inventory and provenance, and the [data notice](atlas-data-notice.txt). Native rasters, scenarios, raw DEM and LiDAR, the vendor surface comparator, OSM desk candidates, buildings, trees and field notes stay local. Standard OSM basemap tiles are requested by the browser with linked credit. Footprints and their rights stay on the separate #11/#12 research track. [OSM tile policy](https://operations.osmfoundation.org/policies/tiles/).

## Build a local candidate

Start from the saved, completed Slice 1, Slice 2 and exact solid-column artifacts. Use the current repository analysis environment for the terrain display export. That export reads the saved class grid, verifies its SHA-256 against Slice 1, then produces fresh GeoJSON, the analysis area and a sidecar with the manifest, raster, display script and display-file hashes. `--web-only` skips writing diagnostics into the analysis directory.

```sh
python3 src/display.py --derived "$saved/derived/slice1" \
  --web "$staging/terrain" --web-only

python3 src/prepare_release.py --derived "$saved/derived" \
  --terrain-export "$staging/terrain" --display-data "$display" \
  --viewer "$reviewed_viewer/web" --profile combined-exact \
  --display-ref "$reviewed_display_revision" --out "$staging/candidate"
```

Set `saved` to the directory containing `derived/`. Set `display` to the matching directory containing the completed tiles and sidecars. Use the reviewed viewer revision and its matching display generator and palettes. The staging paths can be anywhere local and writable. The script rejects an existing candidate directory, validates both native class raster hashes and their manifests, checks that the viewport and observer/target parameters match, and checks display source hashes plus tile counts and sizes at each zoom. The output contains `capitol-atlas.zip`, a detached SHA-256 and a readable copy of the inner manifest. Repeated packaging of identical inputs with the same Python compression environment produces the same archive.

| Profile | Contents | Viewer prerequisite |
| --- | --- | --- |
| `baseline` | `terrain-only.geojson`, `solid-column` PNG tiles at z12–18, both sidecars and the boundary | A registry and renderer with the exact solid-column tile layer. The local preview at `a1c3f81` can render this profile. |
| `combined-exact` | `atlas-terrain`, `atlas-surface-exact`, `atlas-joint-exact` tile sets at z12–18, their sidecars and the boundary | The approved #12 toggle viewer and exact-only engine selection. The joint display must name the same terrain and exact native class rasters as the individual layers. |

Use `baseline` to check the packaging path independently of the in-progress combined preview. Use the combined profile for the initial publication if Jack approves that preview. The combined class display comes from the native analytical class pair. The packer does no overlay blending or visibility computation. The build keeps the approved legend, drops models and overlays absent from the profile, and narrows the combined selector to the exact engine. The viewer should use the available keys under `selection.surface` and `selection.both` for its engine options and URL fallback. Unknown, outside coverage, eye-inside and inconsistent model pairs retain their own legend entries.

The historical exact run did not record a Git commit. Its saved review records the running driver SHA-256 `fb0161af62694de6e53c821e29f8a8420b3fd2bfdd1a2cdaa1171d505fa16fcf` and line-kernel SHA-256 `f71253c2e03c947a3a9cce973e22bae77690d4f5ae85329495d0d27cdb46dd43`. The bundle preserves the null commit and those hashes. The committed driver later changed; identify the historical run by its manifest and review evidence. Record the display revision separately. [Full-run provenance](solid-column-full-run.md).

Preview from the same archive and the separately recorded candidate digest:

```sh
python3 src/release_bundle.py build \
  --archive "$staging/candidate/capitol-atlas.zip" --sha256 "$candidate_sha256" \
  --web "$reviewed_viewer/web" --out "$staging/site"
```

The build verifies the archive before inspecting its inventory, rejects extra or missing members, validates each file hash, and checks the selected layers against the viewer palettes. Check the saved site under the project prefix and review terrain, exact surface and (for the combined profile) the joint layer. Include a mobile check, the model version and credit panel, and unknown hatching. An approved release requires the correct viewer revision on the default branch. The baseline renderer and combined viewer changes are owned by the atlas workstream.

## Publication and rollback

After rights clearance **and** Jack's approval of the specific staged archive and viewer, publish only `capitol-atlas.zip` under a new GitHub release tag. The asset itself becomes public at this step, ahead of any Pages deployment. Include the data notice and provenance reference in the release notes. Then review and merge a default-branch change to `config/pages-release.json` containing the exact candidate archive digest from the local review, the tag, and links to both decisions. The workflow does not independently interpret the approval links. The reviewed config change is the authorization record.

```json
{
  "release": {
    "tag": "atlas-v1",
    "sha256": "<64-character candidate SHA-256>",
    "rights": "https://…/recorded-source-terms",
    "approval": "https://…/approval-of-this-artifact"
  }
}
```

A missing asset, bad digest, incomplete inventory or mismatched viewer fails the build ahead of Pages upload. Revert the lock to null to redeploy the fixture, or restore the previously approved lock to roll back one atlas version. Changing Pages does not take a published release asset offline. Use a new tag for revised bytes. The download/build path needs no analysis cache, raw files or long-running GIS. [GitHub Pages workflow documentation](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages).

## Published: atlas-v1 (23 December 2026)

- **Live preview:** https://jackwillis.github.io/capitol-viewshed/ (public, although the repository is private).
- **Release:** `atlas-v1`, asset `capitol-atlas.zip`.
  - 2,552 files; 9,781,890 bytes; SHA-256 `d3f0a8f8f658f10f0ca7fe70ef65cb4b612bf9a047e7e00be164de592b0750c2`.
  - Profile `combined-exact`: `atlas-terrain`, `atlas-surface-exact` and `atlas-joint-exact` at z12–18, with sidecars, the analysis boundary, the data notice and the manifest.
- **Records:** the authorization and inventory are on [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-7986319160). The rights basis is the delivery metadata. The lock is `config/pages-release.json`, set in `27a96bd`.
- **Private repository:**
  - The workflow downloads the asset through the releases API with the read-only `GITHUB_TOKEN`. The token is never forwarded to the storage redirect.
  - The asset itself is visible only to collaborators. The Pages copy is public.
  - Pages was enabled with source "GitHub Actions".
- **Presentation:**
  - Line of sight is uncoloured.
  - Terrain occlusion is brown (`#b35806`), added surveyed-surface occlusion purple (`#542788`) and eye-inside teal (`#01665e`), all at 50%.
  - Unknown is hatched at every zoom, and outside the area is veiled.
- **Not in the bundle:** OSM footprints, the precinct, point-query chunks and display prototypes.
- **Smoke test (live):**
  - The page, registry, manifest, notice, metadata and boundary return 200.
  - Four sampled tiles match their manifest SHA-256.
  - Footprint and query paths return 404.
  - The three layer states load without errors.
  - Map attribution and panel credits are present.

## Published: atlas-v2 (23 December 2026)

- **Release:** `atlas-v2`, asset `capitol-atlas.zip`. It has 2,552 files and 11,202,998 bytes, SHA-256 `ba8f75ac49c4c869e223a430f7514358591375374d677db5d22e1bbbbd97b13e`. The profile is `combined-exact`.
- **What changed:** only the display.
  - The analysis is the same as atlas-v1: identical class-raster and manifest hashes.
  - Unknown is a flat stone tint (`#b8a88a`) with no hatching. From z14 it is graded by share, and at z12–13 only pixels at least half unknown are tinted.
  - "Blocked in both models" is deep plum (`#3b1c2e` at 72%), darker than either layer alone.
  - The legend swatch for outside the analysis area is plain, like the map's veil.
  - The viewer is current main, with the #1 mobile fixes. See [palette-review.md](palette-review.md).
- **Records:** the approval and inventory are on [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8004929353). The rights basis is unchanged (the delivery metadata). The bundle contains no new data sources.
- **Rollback:** restore the atlas-v1 lock (`d3f0a8f8…`). Its asset is still in place.

## Published: atlas-v2-landmark-1 (23 December 2026)

- **Release:** `atlas-v2-landmark-1`, asset `capitol-atlas.zip`.
  - 6,718 files; 13,006,695 bytes; SHA-256 `92b025c274ba3a2cfe73ad73bce1f1d704324f561711b34199cb75f4f586e871`.
  - Profile `combined-exact-landmark`.
- **Contents:** atlas-v2, byte-identical and still the default view, plus the experimental landmark snapshot-2:
  - share visible;
  - apparent size;
  - the uncalibrated geometric index;
  - the coverage manifest and the water tag.

  See [landmark-snapshots.md](landmark-snapshots.md).
- **Records:** standing authorization for incremental experimental previews and this inventory are on [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8014333820). The rights basis is unchanged.
- **Rollback:** restore the atlas-v2 lock (`ba8f75ac…`).

## Published: atlas-v2-landmark-2 (23 December 2026)

- **Release:** `atlas-v2-landmark-2`, asset `capitol-atlas.zip`.
  - 6,718 files; 13,149,446 bytes; SHA-256 `284c49826872239385cef2c07abd2e2006f0bc436ab07cae7478da0b57227eef`.
  - Profile `combined-exact-landmark`.
- **Contents:** atlas-v2, byte-identical and still the default view, plus landmark snapshot-3:
  eight windows, 216,432 points (6.2%). See [landmark-snapshots.md](landmark-snapshots.md).
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8014911580), under the standing authorization for incremental previews. The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-1 lock (`92b025c2…e871`).

## Published: atlas-v2-landmark-3 (23 December 2026)

- **Release:** `atlas-v2-landmark-3`, asset `capitol-atlas.zip`.
  - 6,718 files; 13,361,294 bytes; SHA-256 `cfbc94d8531c59280de7a09517c7cd80f832d710d463c8770607fd01fd5eb378`.
  - Profile `combined-exact-landmark`.
- **Contents:** atlas-v2, byte-identical and still the default view, plus landmark snapshot-4:
  twelve windows, 322,811 points (9.2%). See [landmark-snapshots.md](landmark-snapshots.md).
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8015381633), under the standing authorization for incremental previews. The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-2 lock (`284c4982…7eef`).

## Published: atlas-v2-landmark-4 (23 December 2026)

- **Release:** `atlas-v2-landmark-4`, asset `capitol-atlas.zip`.
  - 6,992 files; 13,684,232 bytes; SHA-256 `1382d24585a95c4500ee1fd2c5541f3d1cea70851a39abd27988d9f9e260da7f`.
  - Profile `combined-exact-landmark-strip`: the landmark profile plus one tile overlay, checked like a
    model layer (complete zooms, packaged legend equal to the viewer's, research-only metadata).
- **Contents:** preview 3 byte-identical, plus the experimental US 151 strip overlay `strip-1`
  ([corridor-pilot.md](corridor-pilot.md#strip-layer-on-the-map-experimental)).
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8016194264). The rights basis is unchanged; the strip is derived from OSM centre lines (ODbL), attributed in the viewer.
- **Rollback:** restore the atlas-v2-landmark-3 lock (`cfbc94d8…b378`).

## Published: atlas-v2-landmark-5 (23 December 2026)

- **Release:** `atlas-v2-landmark-5`, asset `capitol-atlas.zip`.
  - 6,992 files; 13,784,099 bytes; SHA-256 `f426c0b110db5ba2912482842bd3ba116b99735dd6eb5901a0e527ecd403c580`.
  - Profile `combined-exact-landmark-strip`.
- **Contents:** atlas-v2 and the strip overlay `strip-1` byte-identical; landmark snapshot-5,
  fourteen windows, 366,040 points (10.4%), with the East and West Washington connectors.
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8016593561). The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-4 lock (`1382d245…da7f`).

## Published: atlas-v2-landmark-6 (23 December 2026)

- **Release:** `atlas-v2-landmark-6`, asset `capitol-atlas.zip`.
  - 6,992 files; 13,915,197 bytes; SHA-256 `81f07b0cad85b3e827a58d78cceed824b745d8781694c59fe23c5e42a7c58fd3`.
  - Profile `combined-exact-landmark-strip`.
- **Contents:** atlas-v2 and the strip overlay `strip-1` byte-identical; landmark snapshot-6,
  seventeen windows, 430,074 points (12.2%), with the Square's northwest corner and both flanks of
  West Washington Avenue.
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8018733053). The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-5 lock (`f426c0b1…c580`).

## Published: atlas-v2-landmark-7 (23 December 2026)

- **Release:** `atlas-v2-landmark-7`, asset `capitol-atlas.zip`.
  - 6,992 files; 13,985,984 bytes; SHA-256 `8ba6948f796479f72ec953b8301449918d39e770651b4b9f56c564f6f7c0fd14`.
  - Profile `combined-exact-landmark-strip`.
- **Contents:** atlas-v2 and the strip overlay `strip-1` byte-identical; landmark snapshot-7,
  nineteen windows, 466,434 points (13.3%), with both inner flanks of East Washington Avenue.
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8018949381). The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-6 lock (`81f07b0c…8fd3`).

## Published: atlas-v2-landmark-8 (23 December 2026)

- **Release:** `atlas-v2-landmark-8`, asset `capitol-atlas.zip`.
  - 6,992 files; 14,094,293 bytes; SHA-256 `13a2b278406b5aabe97ae9fdd8b9e17a123f7624e618969abea479a93e632d91`.
  - Profile `combined-exact-landmark-strip`.
- **Contents:** atlas-v2 and the strip overlay `strip-1` byte-identical; landmark snapshot-8,
  twenty-one windows, 520,542 points (14.8%), with both outer flanks of East Washington Avenue.
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8019305784). The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-7 lock (`8ba6948f…fd14`).

## Published: atlas-v2-landmark-9 (23 December 2026)

- **Release:** `atlas-v2-landmark-9`, asset `capitol-atlas.zip`.
  - 6,992 files; 14,258,573 bytes; SHA-256 `efa40cda3ab9b7c8a349a5a75411123b8a742b4a052db1399c18750c62167a24`.
  - Profile `combined-exact-landmark-strip`.
- **Contents:** atlas-v2 and the strip overlay `strip-1` byte-identical; landmark snapshot-9,
  twenty-four windows, 604,209 points (17.2%), with West Washington Avenue one window further.
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8019925242). The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-8 lock (`13a2b278…2d91`).

## Published: atlas-v2-landmark-10 (23 December 2026)

- **Release:** `atlas-v2-landmark-10`, asset `capitol-atlas.zip`.
  - 6,992 files; 14,388,019 bytes; SHA-256 `cbe7bf21788ac62358a777cd474bb7f46efb04b10b43e344e2b084e4dcb58d06`.
  - Profile `combined-exact-landmark-strip`.
- **Contents:** atlas-v2 and the strip overlay `strip-1` byte-identical; landmark snapshot-10,
  twenty-seven windows, 687,876 points (19.6%), with a band west to the analysis area's west edge.
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8020406731). The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-9 lock (`efa40cda…7a24`).

## Published: atlas-v2-landmark-11 (23 December 2026)

- **Release:** `atlas-v2-landmark-11`, asset `capitol-atlas.zip`.
  - 6,992 files; 14,471,715 bytes; SHA-256 `7bc58d3a10891bef563601d0ef113f15dab9eb29a91a24bfc071a878c568a754`.
  - Profile `combined-exact-landmark-strip`.
- **Contents:** atlas-v2 and the strip overlay `strip-1` byte-identical; landmark snapshot-11,
  twenty-nine windows, 736,807 points (21.0%), adding the West Washington notch and the Lake
  Monona shore south of the Square; reworded lake-outline legend.
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8021583707). The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-10 lock (`cbe7bf21…8d06`).

## Published: atlas-v2-landmark-12 (23 December 2026)

- **Release:** `atlas-v2-landmark-12`, asset `capitol-atlas.zip`.
  - 6,992 files; 14,608,446 bytes; SHA-256 `774a50f296180afcebdf3319f1ceb2c7baeb7cb4c0520892054e794078f757ce`.
  - Profile `combined-exact-landmark-strip`.
- **Contents:** atlas-v2 and the strip overlay `strip-1` byte-identical; landmark snapshot-12,
  thirty-two windows, 815,130 points (23.2%), adding three windows on the north-east and north
  shores of Monona Bay.
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8022559949). The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-11 lock (`7bc58d3a…a754`).

## Published: atlas-v2-landmark-13 (24 December 2026)

- **Release:** `atlas-v2-landmark-13`, asset `capitol-atlas.zip`.
  - 10,570 files; 16,093,773 bytes; SHA-256 `3eb129a3e043f0e0ea36db34fcb558028f6b846c220596507afc9d82d6a61aa6`.
  - Profile `combined-exact-landmark-strip-wide`.
- **Contents:** atlas-v2, landmark snapshot-12 and the strip `strip-1` byte-identical; new
  experimental overlay `wide-tip` version `wide-1` (docs/wide-area.md), off by default.
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8025119820). The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-12 lock (`774a50f2…57ce`).


## Published: atlas-v2-landmark-14 (24 December 2026)

- **Release:** `atlas-v2-landmark-14`, asset `capitol-atlas.zip`.
  - 24,174 files; 22,163,902 bytes; SHA-256 `2cfe6b37243f419ff1c9c090ee11ec9d546c86d0a7cf80d1714548f296f4993d`.
  - Profile `combined-exact-landmark-strip-wide-dome`.
- **Contents:**
  - atlas-v2, landmark snapshot-12 and the strip `strip-1` byte-identical;
  - `wide-tip` version `wide-2`, to about 4 miles;
  - new experimental overlay `wide-dome` version `dome-1` (docs/wide-area.md), off by default.
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8028373941). The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-13 lock (`3eb129a3…1aa6`).

## Published: atlas-v2-landmark-15 (24 December 2026)

- **Release:** `atlas-v2-landmark-15`, asset `capitol-atlas.zip`.
  - 46,490 files; 32,276,501 bytes; SHA-256 `11e92ac5d6f1c2a12c37d9369770e2a2e0dc13466fffe8c1a1e3900bb0c449c9`.
  - Profile `combined-exact-landmark-strip-wide-dome`.
- **Contents:**
  - atlas-v2, landmark snapshot-12 and the strip `strip-1` byte-identical;
  - `wide-tip` version `wide-3`, to about 6 miles;
  - `wide-dome` version `dome-2`, 18 windows (docs/wide-area.md).
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8033167315). The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-14 lock (`2cfe6b37…993d`).

## Published: atlas-v2-landmark-16 (24 December 2026)

- **Release:** `atlas-v2-landmark-16`, asset `capitol-atlas.zip`.
  - 46,490 files; 32,518,125 bytes; SHA-256 `96306fb0f92d7983a1f7fecbcce7cae04b7847ee4595919fc76109626282ce67`.
  - Profile `combined-exact-landmark-strip-wide-dome`.
- **Contents:**
  - atlas-v2, the strip `strip-1`, `wide-tip` version `wide-3` and `wide-dome` version `dome-2` byte-identical;
  - landmark snapshot-13, thirty-eight windows, 1,003,297 points (28.5%), adding six windows along
    the south and west shores of Monona Bay, computed with the `compiled-scan` engine.
- **Records:** [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-8044435614). The rights basis is unchanged.
- **Rollback:** restore the atlas-v2-landmark-15 lock (`11e92ac5…49c9`).
