"""Package a local release candidate from already generated analysis and display files."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_bundle as release

CLASSES = {
    "terrain": ("slice1", "terrain_only_classes_1.5ft.tif"),
    "exact": ("solid_column", "solid_classes_1.5ft.tif"),
}
ATLAS_INPUTS = {
    "atlas-terrain": ("terrain",),
    "atlas-surface-exact": ("exact",),
    "atlas-joint-exact": ("terrain", "exact"),
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def analysis(data):
    runs = {}
    manifest_hash = {}
    for name in ("slice1", "slice2", "solid_column"):
        raw = (data / name / "manifest.json").read_bytes()
        runs[name] = json.loads(raw)
        release.require(runs[name]["complete"] is True, f"Incomplete analysis run: {name}")
        manifest_hash[name] = digest(raw)
    terrain, surface, exact = (runs[n] for n in ("slice1", "slice2", "solid_column"))
    release.require(surface["inputs"]["slice1_run"]["slice1_manifest_sha256"] == manifest_hash["slice1"]
                    and exact["inputs"]["slice2_manifest"]["sha256"] == manifest_hash["slice2"],
                    "Saved terrain, surface and exact runs do not form one provenance chain")
    tc, model = terrain["config"], exact["model"]
    release.require(surface["slice1_config"] == tc and model["target"] == tc["target"]
                    and model["eye_ft"] == tc["model"]["eye_height_ft"]
                    and model["curvature_refraction"] == tc["model"]["curvature_refraction"],
                    "Saved analysis parameters do not match")
    rasters = {}
    for lid, (run, filename) in CLASSES.items():
        path = data / run / filename
        raster_sha = release.sha256(path)
        release.require(raster_sha == runs[run]["outputs"][filename]["sha256"],
                        f"Native class raster hash mismatch: {filename}")
        rasters[lid] = {"file": filename, "sha256": raster_sha, "analysis_manifest_sha256": manifest_hash[run]}
    review = json.loads((data / "solid_column" / "review.json").read_text())
    release.require(review["solid_column_manifest_sha256"] == manifest_hash["solid_column"],
                    "Exact run review belongs to another manifest")
    scripts = exact.get("code_sha256") or review["code_used"]
    code = {name: scripts[name] for name in ("src/solid_column.py", "src/solid_column_full.py")}
    release.require(all(release.HEX.fullmatch(v) for v in code.values()), "Invalid exact-run script hashes")
    return {
        "manifests": {k: {"sha256": v, "generated_utc": runs[k]["generated_utc"]}
                      for k, v in manifest_hash.items()},
        "class_rasters": rasters,
        "grid": {"epsg": 7599, "vertical": "NAVD88 (GEOID18)", "unit": "US survey foot",
                 "cell_ft": tc["model"]["native_cell_ft"], "area": tc["area"]},
        "observer_and_target": model,
        "software": {"terrain": terrain["software"], "surveyed_surface": surface["software"]},
        "exact_code": {"commit": exact.get("code_commit") or None, "recorded_script_sha256": code,
                       "hash_source": "run manifest" if exact.get("code_sha256") else "saved run review"},
    }


def add_tiles(payload, web_data, lid, meta):
    root = web_data / "tiles" / lid
    totals = Counter()
    bytes_by_zoom = Counter()
    for tile in sorted(root.rglob("*.png")):
        contents = tile.read_bytes()
        release.require(contents.startswith(b"\x89PNG\r\n\x1a\n"), f"Invalid PNG: {tile.name}")
        name = tile.relative_to(web_data)
        zoom = name.parts[2]
        totals[zoom] += 1
        bytes_by_zoom[zoom] += len(contents)
        payload[f"data/{name.as_posix()}"] = contents
    planned = meta["display"]["per_zoom"]
    release.require(dict(totals) == {z: p["tiles"] for z, p in planned.items()}
                    and dict(bytes_by_zoom) == {z: p["bytes"] for z, p in planned.items()},
                    f"Tiles do not match the finished display inventory: {lid}")


def pack(data, web_data, terrain_export, web, profile, output, display_ref):
    prov = analysis(data)
    hashes = prov["class_rasters"]
    manifest = prov["manifests"]
    area = (terrain_export / "analysis-area.geojson").read_bytes()
    vector = (terrain_export / "terrain-only.geojson").read_bytes()
    terrain_meta = (terrain_export / "terrain-only.meta.json").read_bytes()
    source = json.loads(terrain_meta)["source"]
    release.require(source["slice1_manifest_sha256"] == manifest["slice1"]["sha256"]
                    and source["raster_sha256"] == hashes["terrain"]["sha256"]
                    and source["geojson_sha256"] == digest(vector)
                    and source["analysis_area_sha256"] == digest(area),
                    "Use a freshly verified terrain display export")
    prov["terrain_vector_export"] = source
    prov["display_ref"] = display_ref
    notice = release.ROOT / "docs/atlas-data-notice.txt"
    payload = {"DATA-NOTICE.txt": notice.read_bytes(), "data/analysis-area.geojson": area}
    if profile == "baseline":
        payload["data/terrain-only.geojson"] = vector
        payload["data/terrain-only.meta.json"] = terrain_meta
    for lid in release.PROFILES[profile]:
        if lid == "terrain-only":
            continue
        path = web_data / f"{lid}.meta.json"
        raw = path.read_bytes()
        meta = json.loads(raw)
        release.require(meta["synthetic"] is False, f"Unexpected fixture: {lid}")
        src = meta["source"]
        if lid == "solid-column":
            release.require(src["solid_column_manifest_sha256"] == manifest["solid_column"]["sha256"]
                            and src["slice2_manifest_sha256"] == manifest["slice2"]["sha256"]
                            and src["raster_sha256"] == hashes["exact"]["sha256"],
                            "Exact tiles do not match their analysis")
        else:
            got = [(v["raster_sha256"], v["manifest_sha256"]) for v in src["rasters"]]
            want = [(hashes[k]["sha256"], hashes[k]["analysis_manifest_sha256"]) for k in ATLAS_INPUTS[lid]]
            release.require(got == want, f"Atlas display inputs do not match the recorded class rasters: {lid}")
        payload[f"data/{path.name}"] = raw
        add_tiles(payload, web_data, lid, meta)
    release.files_for(profile, payload)
    registry = json.loads((web / "layers.json").read_text())
    models = {layer["id"]: layer for layer in registry["models"]}
    legends = {lid: registry["classSets"][models[lid]["classes"]] for lid in release.PROFILES[profile]}
    man = {"schema": 1, "synthetic": False, "profile": profile, "provenance": prov, "legends": legends,
           "files": {p: {"bytes": len(b), "sha256": digest(b)} for p, b in sorted(payload.items())}}
    release.release_registry(web, man)
    payload["manifest.json"] = (json.dumps(man, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode()

    release.require(not output.exists() and not output.is_symlink(), f"Output already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        candidate = Path(tmp) / "candidate"
        candidate.mkdir()
        archive = candidate / release.ASSET
        with ZipFile(archive, "x") as zf:
            for name, data_bytes in sorted(payload.items()):
                zf.writestr(ZipInfo(name), data_bytes, compress_type=ZIP_DEFLATED)
        sha = release.sha256(archive)
        (candidate / f"{archive.name}.sha256").write_text(f"{sha}  {archive.name}\n")
        (candidate / "manifest.json").write_bytes(payload["manifest.json"])
        size = archive.stat().st_size
        candidate.rename(output)
    print(f"Prepared {output / release.ASSET}: {len(payload)} files, {size:,} bytes, SHA-256 {sha}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--derived", type=Path, required=True)
    parser.add_argument("--display-data", type=Path, required=True)
    parser.add_argument("--terrain-export", type=Path, required=True)
    parser.add_argument("--viewer", type=Path, required=True)
    parser.add_argument("--display-ref", required=True, help="display exporter revision or reviewed snapshot")
    parser.add_argument("--profile", choices=release.PROFILES, required=True)
    parser.add_argument("--out", type=Path, required=True, help="fresh local-only directory")
    args = parser.parse_args()
    try:
        pack(args.derived, args.display_data, args.terrain_export, args.viewer,
             args.profile, args.out, args.display_ref)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.exit(1, f"Release candidate refused: {exc}\n")


if __name__ == "__main__":
    main()
