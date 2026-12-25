# Recovering the project's local data (#4)

**Status, 24 December 2026.** A bundle has been made and a restore from it tested. **It is on the same disk as the
originals, so nothing is backed up yet.** That needs one manual copy, below.

## Copy it to a second place

The bundle is `~/capitol-recovery/capitol-recovery-2026-12-24` (1.1 GB, 10 files). It is **private**: it holds the
sealed field predictions and source data. Use a drive you keep, or a private folder in a cloud account you choose.
Never this repository or a release: both are public.

1. Copy the whole folder. Encrypt the drive if it leaves the house.
2. Eject the drive, unplug it, plug it in again. For a cloud copy, download it to a different folder.
3. In the copied folder run `sha256sum -c SHA256SUMS`. Every line must say `OK`.
4. Write down where it is and the date, on #4 (say "external drive", not the account or path).

**Smaller copy, 210 MB:** leave out the two `working.*` files and `raw-downloads.files.sha256`. Check it with
`sha256sum -c --ignore-missing SHA256SUMS` and restore it with `--part essential`. It holds everything that cannot be
replaced, and the measurements behind the maps.

## Restore

```sh
python3 -I recovery_bundle.py restore --bundle . --out ~/capitol-restored     # in the bundle folder; Python 3.11+, git, tar, zstd
cd ~/capitol-restored/repo
python3 src/landmark_preflight.py
scripts/in-container.sh python -I src/reproduce.py display --out data/check-display
scripts/in-container.sh python -I src/reproduce.py example --out data/check-example
```

The restored `repo` holds both checkouts' data in one place. Every saved branch is under `refs/recovered/`, for example
`git checkout -b score-map-review refs/recovered/heads/score-map-review`. Agent worktree data is in `agent-worktrees/`.

**Tested** from the bundle alone, in a new folder, in containers with no network:

- all 142,552 files matched their checksums, and the sealed file still has the hash in [field-pilot.md](field-pilot.md);
- all 38 regions rebuilt from raw runs, all 4,161 tiles and the score-map review page: identical;
- the recomputed example: bit-identical;
- the essential part alone rebuilds the tiles. It cannot recompute sightlines, and says which rasters are missing.

**Not tested:** another computer, another processor, or a copy that has been on another device.

## What is in it

| Data | Files | Size | In | If lost |
|---|---:|---:|---|---|
| Field pilot, **sealed predictions** | 9 | 6 MB | essential | **cannot be replaced**; re-sealing is not allowed |
| Dated downloads: OSM, street trees, reference | 31 | 26 MB | essential | cannot be fetched identically |
| Canopy experiment (holds dated downloads) | 33 | 40 MB | essential | recompute, but not from identical inputs |
| Landmark runs, merged | 491 | 116 MB | essential | recompute sightlines |
| Landmark store; newest snapshot | 4,684 | 60 MB | essential | rebuild from the runs |
| First extent experiment, hard-obstacle pilot | 23 | 64 MB | essential | recompute |
| Git: every branch | – | 1 MB | git bundle | GitHub has all but one commit, `bd88151` (`score-map-review`) |
| Slice 1, slice 2, solid-column rasters | 65 | 491 MB | working | about 6 min from raw files, plus 38 min for solid columns |
| Wide-area and corridor results | 71,333 | 277 MB | working | recompute after a 12.8 GB download |
| Other research, older snapshots, review pages | 65,883 | 531 MB | working | recompute |

**Left out, and why it is safe to:**

| Data | Size | Reason checked |
|---|---:|---|
| Batch files of the landmark runs | 799 MB | all 123 merged files hold exactly the same values |
| Release candidates and staged sites | 1,057 MB | all 18 published archives are on GitHub with matching SHA-256; five local ones are unpublished drafts |
| Raw county elevation and LiDAR | 14.2 GB | public downloads. `raw-downloads.files.sha256` keeps the checksum of all 2,155 files, so a later download can be checked. **If the county withdraws them, this is a loss**; they fit on any external drive |
| Container images | 1.2 GB | rebuilt from the base digest and `constraints.txt`; a fresh build passed |
| Older archive in `inventory/` | 251 MB | its 5,271 files are the essential part, checksum for checksum |

Not covered at all: Claude session history and notes in `~/.claude`, and anything outside the project folders.

## Terms

| Data | Status |
|---|---|
| 2024 county DEM, LiDAR and surfaces, and results from them | delivery metadata states unrestricted use, credit requested ([data sources](data-sources.md)) |
| OpenStreetMap extracts | ODbL: attribution and share-alike |
| County footprints, city street trees | local use only until terms are settled ([record](dataset-terms-footprints-trees.md)) |
| Sealed predictions | private by protocol until every held-out observation is entered ([field pilot](field-pilot.md)) |

## Make a new bundle

After new runs or before removing any worktree, with nothing else writing:

```sh
python3 -I src/recovery_bundle.py make --code ~/code --out ~/capitol-recovery/capitol-recovery-<date>
```

It lists every group with its size, what was left out, and any uncommitted work. **Do not remove the agent worktrees in
`.claude/worktrees/` until a copy has been checked on another device:** git deletes their ignored data without asking.

## Git LFS: not recommended

| Question | Finding |
|---|---|
| Which files could qualify? | Only stable files that may be redistributed: the release archives (32.5 MB for preview 16; 291 MB for all 18). Rasters derived from the county delivery (491 MB) might, after a rights decision under #8 |
| Storage | GitHub Free and Pro include 10 GiB. Every version of a file counts in full, for as long as it exists; at 32.5 MB a preview that is about 315 previews |
| Download use | 10 GiB a month, charged to the repository owner, **including GitHub Actions and strangers' clones**. One 32.5 MB fetch per run allows about 315 runs a month; the 48 pushes on 23–24 December alone would have used 1.5 GiB. At the limit LFS stops working or costs money |
| Pages | GitHub says LFS cannot be used with Pages sites. The workflow would have to fetch and unpack the file first, which it already does from a release |
| Versioning | Release assets are already pinned by SHA-256 in `config/pages-release.json`. LFS would add a second mechanism and no guarantee |
| Privacy | The repository is public, so its LFS files are too. **Never for sealed predictions, footprints or trees** |
| Recovery | One more copy at the same provider and account. It would not protect the private data, which is the actual risk |

Keep releases for published archives and the private bundle for everything else. Reconsider only if a file must change
together with the code and is over GitHub's 100 MB limit. Sources: [LFS billing](https://docs.github.com/en/billing/concepts/product-billing/git-lfs),
[About LFS](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-git-large-file-storage), read 24 December 2026.
