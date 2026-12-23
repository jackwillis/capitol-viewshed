"""Verify the saved landmark inputs without loading the geospatial stack."""
import argparse
import hashlib
import json
from pathlib import Path
import tomllib

ROOT = Path(__file__).resolve().parents[1]
STAGES = {
    "slice1": ("slice1.py", {"dem": "dem_1.5ft.tif"}),
    "slice2": ("slice2.py", {
        "hi": "surface_obstruction_high_1.5ft.tif",
        "lo": "surface_obstruction_low_1.5ft.tif",
        "raw": "surface_highest_return_1.5ft.tif",
        "counts": "surface_return_counts_1.5ft.tif",
    }),
    "solid_column": ("solid_column_full.py", {"layer": "solid_classes_1.5ft.tif"}),
}


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check(root, outline=None):
    errors, manifests, paths, inputs = [], {}, {}, {}
    derived = root / "data/derived"
    for stage, (script, files) in STAGES.items():
        directory = derived / stage
        manifest_file = directory / "manifest.json"
        fix = f"rerun scripts/in-container.sh python -I src/{script}"
        for key, name in files.items():
            paths[key] = directory / name
            if not paths[key].is_file():
                errors.append(f"Missing {paths[key].relative_to(root)}; {fix}")
        try:
            manifest = json.loads(manifest_file.read_text())
            if stage == "slice2" and not manifest.get("complete"):
                errors.append(f"Incomplete {manifest_file.relative_to(root)}; {fix}")
            listed = {Path(p).name: item["sha256"] for p, item in manifest["outputs"].items()}
        except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
            errors.append(f"Cannot read {manifest_file.relative_to(root)} ({exc}); {fix}")
            continue
        manifests[stage] = manifest
        if stage != "slice1":
            inputs[f"{stage}_manifest"] = {"sha256": sha256(manifest_file)}
        for key, name in files.items():
            if paths[key].is_file():
                actual = sha256(paths[key])
                if actual != listed.get(name):
                    errors.append(f"Stale or unlisted {paths[key].relative_to(root)}; {fix}")
                inputs[key] = {"path": str(paths[key].relative_to(root)), "sha256": actual}
    if "solid_column" in manifests and "slice2_manifest" in inputs:
        try:
            recorded = manifests["solid_column"]["inputs"]["slice2_manifest"]["sha256"]
        except (KeyError, TypeError):
            recorded = None
        if recorded != inputs["slice2_manifest"]["sha256"]:
            errors.append("Solid-column data uses a different Slice 2 manifest; rerun "
                          "scripts/in-container.sh python -I src/solid_column_full.py")
    if outline is not None and not (root / outline).is_file():
        errors.append(f"Missing Capitol outline {outline}; restore the OSM input described in docs/landmark-reproduction.md")
    if errors:
        raise ValueError("\n".join(errors))
    return manifests["slice2"], paths, inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config/landmark_extent.toml")
    args = parser.parse_args()
    try:
        config = tomllib.loads(args.config.read_text())
        check(ROOT, config["geometry"]["osm"])
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"Landmark inputs are not ready:\n{exc}\n")
    print("Landmark inputs match their manifests. See docs/landmark-extent.md for model assumptions.")


if __name__ == "__main__":
    main()
