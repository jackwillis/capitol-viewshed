# Publishing the first Capitol Views atlas

The public workflow reads [the release lock](../config/pages-release.json). A null lock builds the synthetic site. A pull request or non-default-branch run builds the synthetic site regardless of the lock. The Pages upload and deployment jobs run only from the default branch outside pull requests. A real build fetches one named asset from one fixed release tag, verifies its pinned SHA-256 and validates its file inventory before staging the site.

## Rights and release scope

The original WisconsinView delivery's FGDC metadata for the **Dane County DEM and classified LiDAR** states unrestricted access and use, and requests credit. The distributor check is whether that exact hosted delivery carries any additional terms for redistribution of derived class GeoTIFFs, GeoJSON and PNGs on GitHub Releases and Pages. Keep the lock null until that is resolved and Jack approves the staged atlas. Use the [draft rights inquiry](rights-inquiry.md). The audit and the handoff to the preview work are recorded on [#8](https://github.com/jackwillis/capitol-viewshed/issues/8#issuecomment-7983487929) and [#12](https://github.com/jackwillis/capitol-viewshed/issues/12#issuecomment-7983526447). [Delivery metadata](https://web.s3.wisc.edu/wsco-wisconsinview/lidar/Dane/Dane_2024_3DEP_Delivery/Metadata/Metadata.zip).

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
