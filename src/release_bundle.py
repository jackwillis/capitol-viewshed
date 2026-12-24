"""Verify an inventoried Pages release and build its static site without GIS."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
import os
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_site

ROOT = Path(__file__).resolve().parents[1]
ASSET = "capitol-atlas.zip"


class _DropAuthOnRedirect(HTTPRedirectHandler):
    """GitHub serves release assets by redirecting to signed storage URLs, which refuse a second
    credential: never forward the token to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urlparse(newurl).netloc != urlparse(req.full_url).netloc:
            new.remove_header("Authorization")
        return new


_opener = build_opener(_DropAuthOnRedirect)


def urlopen(url, *, timeout):
    return _opener.open(url, timeout=timeout)
LOCK = ROOT / "config/pages-release.json"
PROFILES = {
    "baseline": ("terrain-only", "solid-column"),
    "combined-exact": ("atlas-terrain", "atlas-surface-exact", "atlas-joint-exact"),
    # The approved atlas plus an experimental landmark-extent snapshot (src/landmark_snapshot.py, #13).
    "combined-exact-landmark": ("atlas-terrain", "atlas-surface-exact", "atlas-joint-exact",
                                "landmark-dome-fraction", "landmark-apparent-size", "landmark-score"),
    # ... plus the experimental US 151 strip outside the analysis area (src/strip_layer.py, #13).
    "combined-exact-landmark-strip": ("atlas-terrain", "atlas-surface-exact", "atlas-joint-exact",
                                      "landmark-dome-fraction", "landmark-apparent-size", "landmark-score"),
    # ... plus the experimental wide-area statue-tip search beyond the analysis area (src/wide_layer.py, #13).
    "combined-exact-landmark-strip-wide": ("atlas-terrain", "atlas-surface-exact", "atlas-joint-exact",
                                           "landmark-dome-fraction", "landmark-apparent-size", "landmark-score"),
    # ... plus dome-extent windows beyond the analysis area (src/wide_dome.py, wide_layer.build_dome, #13).
    "combined-exact-landmark-strip-wide-dome": ("atlas-terrain", "atlas-surface-exact", "atlas-joint-exact",
                                                "landmark-dome-fraction", "landmark-apparent-size", "landmark-score"),
}
_LANDMARK_FILES = ("data/landmark-coverage.json", "data/landmark-water.geojson")
EXTRA_FILES = {"combined-exact-landmark": _LANDMARK_FILES,
               "combined-exact-landmark-strip": _LANDMARK_FILES + ("data/strip-us151.meta.json",
                                                                   "data/strip-us151-coverage.geojson"),
               "combined-exact-landmark-strip-wide": _LANDMARK_FILES + ("data/strip-us151.meta.json",
                                                                        "data/strip-us151-coverage.geojson",
                                                                        "data/wide-tip.meta.json",
                                                                        "data/wide-tip-coverage.geojson"),
               "combined-exact-landmark-strip-wide-dome": _LANDMARK_FILES + ("data/strip-us151.meta.json",
                                                                             "data/strip-us151-coverage.geojson",
                                                                             "data/wide-tip.meta.json",
                                                                             "data/wide-tip-coverage.geojson",
                                                                             "data/wide-dome.meta.json",
                                                                             "data/wide-dome-coverage.geojson")}
EXTRA_OVERLAYS = {"combined-exact-landmark": ("landmark-water",),
                  "combined-exact-landmark-strip": ("landmark-water", "strip-us151"),
                  "combined-exact-landmark-strip-wide": ("landmark-water", "strip-us151", "wide-tip"),
                  "combined-exact-landmark-strip-wide-dome": ("landmark-water", "strip-us151", "wide-tip", "wide-dome")}
# Overlays drawn from tiles: the same complete-zoom check as model layers, and a packaged legend.
EXTRA_TILES = {"combined-exact-landmark-strip": ("strip-us151",),
               "combined-exact-landmark-strip-wide": ("strip-us151", "wide-tip"),
               "combined-exact-landmark-strip-wide-dome": ("strip-us151", "wide-tip", "wide-dome")}
ATLAS_PROFILES = ("combined-exact", "combined-exact-landmark", "combined-exact-landmark-strip",
                  "combined-exact-landmark-strip-wide", "combined-exact-landmark-strip-wide-dome")
ZOOMS = set(range(12, 19))
MAX_BYTES = 1_000_000_000
HEX = re.compile(r"[a-f0-9]{64}")
SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


def require(check, message):
    if not check:
        raise ValueError(message)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()



def files_for(profile, paths):
    """Require exactly the named assets and one complete zoom set per tile layer."""
    require(profile in PROFILES, "Unknown atlas release profile")
    names = set(paths)
    expected = {"DATA-NOTICE.txt", "data/analysis-area.geojson", *EXTRA_FILES.get(profile, ())}
    for lid in PROFILES[profile] + EXTRA_TILES.get(profile, ()):
        if lid not in EXTRA_TILES.get(profile, ()):
            expected.add(f"data/{lid}.meta.json")
        if lid == "terrain-only":
            expected.add("data/terrain-only.geojson")
            continue
        tile = re.compile(rf"data/tiles/{lid}/(12|13|14|15|16|17|18)/(0|[1-9][0-9]*)/(0|[1-9][0-9]*)\.png")
        counts = set()
        for name in names:
            match = tile.fullmatch(name)
            if match:
                z, x, y = map(int, match.groups())
                require(x < 2**z and y < 2**z, f"Invalid tile coordinates: {name}")
                counts.add(z)
                expected.add(name)
        require(counts == ZOOMS, f"Missing tile zooms for {lid}")
    require(names == expected, f"Unexpected or missing atlas files: {sorted(names ^ expected)[:8]}")


def extract(archive, digest, staging, allow_synthetic=False):
    """Authenticate the zip before reading its manifest or extracting files. Synthetic archives
    are accepted only for local verification of the release path (never by `pages`)."""
    require(HEX.fullmatch(digest) and sha256(archive) == digest, "Release archive SHA-256 mismatch")
    with ZipFile(archive) as zf:
        members = zf.infolist()
        names = {m.filename for m in members}
        require(len(names) == len(members) and "manifest.json" in names,
                "Duplicate entries or missing release manifest")
        require(sum(m.file_size for m in members) <= MAX_BYTES, "Bundle exceeds the Pages size limit")
        man = json.loads(zf.read("manifest.json"))
        require(man["schema"] == 1 and (man["synthetic"] is False or (allow_synthetic and man["synthetic"] is True)),
                "Unsupported release manifest")
        files = man["files"]
        require(names == set(files) | {"manifest.json"} and "manifest.json" not in files,
                "Archive and inventory differ")
        files_for(man["profile"], files)
        for m in members:
            if m.filename == "manifest.json":
                continue
            expected = files[m.filename]
            require(m.file_size == expected["bytes"], f"Wrong size: {m.filename}")
            # Only the regular file bytes of the allowlisted names are copied.
            # Archive mode bits, symlinks and directory entries are never restored.
            dest = staging / m.filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(m) as src, dest.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            require(sha256(dest) == expected["sha256"], f"Wrong SHA-256: {m.filename}")
        (staging / "manifest.json").write_bytes(zf.read("manifest.json"))
    return man


def release_registry(web, man):
    """Use the reviewed viewer's palette and selection with only released layers."""
    reg = json.loads((web / "layers.json").read_text())
    model_ids = PROFILES[man["profile"]]
    available = {m["id"]: m for m in reg["models"] if m["status"] == "available"}
    require(set(model_ids) <= available.keys(), "Viewer registry does not support this release profile")
    models = [available[lid] for lid in model_ids]
    bound = [o for o in reg["overlays"] if o["id"] == "analysis-area"]
    require(len(bound) == 1 and bound[0]["data"] == "data/analysis-area.geojson",
            "Viewer registry is missing the analysis-area overlay")
    require(bound[0]["status"] == "available", "Analysis area is unavailable in the viewer")
    for oid in EXTRA_OVERLAYS.get(man["profile"], ()):
        extra = [o for o in reg["overlays"] if o["id"] == oid and o["status"] == "available"]
        require(len(extra) == 1 and extra[0]["data"] in EXTRA_FILES[man["profile"]],
                f"Viewer registry does not support the released overlay: {oid}")
        o = extra[0]
        if oid in EXTRA_TILES.get(man["profile"], ()):
            require(o.get("tiles") == f"data/tiles/{oid}/{{z}}/{{x}}/{{y}}.png"
                    and o.get("meta") in EXTRA_FILES[man["profile"]], f"Incompatible overlay files: {oid}")
            require(reg["classSets"][o["classes"]] == man["legends"][oid],
                    f"Viewer legend differs from the packaged display: {oid}")
        else:
            require("tiles" not in o, f"Overlay tiles are not in the release: {oid}")
        bound += extra
    for layer in models:
        lid = layer["id"]
        require(layer["meta"] == f"data/{lid}.meta.json", f"Incompatible metadata path: {lid}")
        if lid == "terrain-only":
            require(layer.get("data") == "data/terrain-only.geojson", "Incompatible terrain file")
        else:
            path = f"data/tiles/{lid}/{{z}}/{{x}}/{{y}}.png"
            require(layer.get("tiles") == path, f"Incompatible tile template: {lid}")
        require(reg["classSets"][layer["classes"]] == man["legends"][lid],
                f"Viewer legend differs from the packaged display: {lid}")
    reg["models"] = models
    reg["overlays"] = bound
    reg.pop("query", None)          # point-query chunks are not part of the release inventory
    if man["profile"] in ATLAS_PROFILES:
        selection = reg["selection"]
        require((selection["terrain"], selection["surface"]["exact"], selection["both"]["exact"])
                == model_ids[:3], "Atlas selection does not match the exact release layers")
        selection["surface"] = {"exact": model_ids[1]}
        selection["both"] = {"exact": model_ids[2]}
        selection["default"]["engine"] = "exact"
    else:
        reg.pop("selection", None)
    return reg


def build(archive, digest, out, web=ROOT / "web", allow_synthetic=False):
    require(not out.exists() and not out.is_symlink(), f"Output must be a fresh directory: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        staged = Path(tmp) / "site"
        staged.mkdir()
        man = extract(archive, digest, staged, allow_synthetic)
        reg = release_registry(web, man)
        for layer in reg["models"]:
            meta = json.loads((staged / layer["meta"]).read_text())
            require(meta.get("synthetic") is man["synthetic"],
                    f"Expected {'synthetic' if man['synthetic'] else 'real'} layer: {layer['id']}")
        for o in reg["overlays"]:
            if o.get("meta"):
                meta = json.loads((staged / o["meta"]).read_text())
                require(meta.get("synthetic") is man["synthetic"] and meta.get("research_only") is True,
                        f"Overlay metadata does not match the release: {o['id']}")
        if "data/landmark-coverage.json" in man["files"]:
            cov = json.loads((staged / "data/landmark-coverage.json").read_text())
            require(cov.get("synthetic") is man["synthetic"] and cov.get("research_only") is True,
                    "Landmark coverage manifest does not match the release")
        for name in build_site.STATIC:
            if name == "layers.json":
                continue
            src = web / name
            (shutil.copytree if src.is_dir() else shutil.copy2)(src, staged / name)
        (staged / "layers.json").write_text(json.dumps(reg, indent=2, ensure_ascii=False) + "\n")
        (staged / ".nojekyll").touch()
        require(not build_site.check_relative(staged), "Site has missing or root-relative layer assets")
        staged.rename(out)
    print(f"Built verified {man['profile']} atlas from {archive.name} at {out}")


def lock_release(path):
    release = json.loads(path.read_text())["release"]
    if release is None:
        return None
    require(set(release) == {"tag", "sha256", "rights", "approval"}, "Incomplete Pages release lock")
    require(SLUG.fullmatch(release["tag"]) and HEX.fullmatch(release["sha256"]),
            "Invalid release tag or archive SHA-256")
    for key in ("rights", "approval"):
        require(release[key].startswith("https://"), f"Record the {key} evidence before enabling Pages")
    return release


def pages(lock, real_allowed, repository, out):
    release = lock_release(lock) if real_allowed else None
    if release is None:
        build_site.main(["--out", str(out), "--fixture"])
        # Check every synthetic metadata sidecar and the exact fixture data
        # inventory before the workflow can upload anything to Pages.
        reg = json.loads((out / "layers.json").read_text())
        expected = set(build_site.registered_data(reg))
        actual = {str(p.relative_to(out / "data")) for p in (out / "data").rglob("*") if p.is_file()}
        require(actual == expected, "Unexpected files in the synthetic fixture")
        for name in expected:
            if name.endswith(".meta.json"):
                require(json.loads((out / "data" / name).read_text())["synthetic"] is True,
                        f"Non-synthetic layer in fixture: {name}")
        return
    require(REPO.fullmatch(repository), "Invalid GitHub repository name")
    url = f"https://github.com/{repository}/releases/download/{release['tag']}/{ASSET}"
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        # A private repository's release assets need an authenticated API download. The tag and
        # asset name are the lock's; the archive digest below is checked exactly as before.
        auth = {"Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28"}
        api = f"https://api.github.com/repos/{repository}/releases/tags/{release['tag']}"
        with urlopen(Request(api, headers={**auth, "Accept": "application/vnd.github+json"}), timeout=60) as r:
            assets = [a for a in json.load(r)["assets"] if a["name"] == ASSET]
        require(len(assets) == 1, f"Release {release['tag']} has no single {ASSET}")
        url = Request(assets[0]["url"], headers={**auth, "Accept": "application/octet-stream"})
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / ASSET
        with urlopen(url, timeout=60) as response, archive.open("wb") as out_file:
            copied = 0
            while chunk := response.read(1 << 20):
                copied += len(chunk)
                require(copied <= MAX_BYTES, "Release download exceeds the Pages size limit")
                out_file.write(chunk)
        build(archive, release["sha256"], out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    local = commands.add_parser("build", help="build from a local candidate and separately supplied digest")
    local.add_argument("--archive", type=Path, required=True)
    local.add_argument("--sha256", required=True)
    local.add_argument("--web", type=Path, default=ROOT / "web")
    local.add_argument("--allow-synthetic", action="store_true",
                       help="verify a synthetic candidate (local tests of the release path; Pages never does)")
    ci = commands.add_parser("pages", help="build from the default-branch lock or the synthetic fixture")
    ci.add_argument("--lock", type=Path, default=LOCK)
    ci.add_argument("--repository", required=True)
    ci.add_argument("--real-allowed", action="store_true")
    for command in (local, ci):
        command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "build":
            build(args.archive, args.sha256, args.out, args.web, args.allow_synthetic)
        else:
            pages(args.lock, args.real_allowed, args.repository, args.out)
    except (OSError, KeyError, TypeError, ValueError, BadZipFile) as exc:
        parser.exit(1, f"Release build refused: {exc}\n")


if __name__ == "__main__":
    main()
