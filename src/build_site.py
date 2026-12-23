"""Assemble the static viewer for GitHub Pages (or local review) into one directory.

    python -I src/build_site.py --out _site --fixture          # CI: synthetic data only
    python -I src/build_site.py --out _site --local-data web/data --allow-derived-data
                                                                # local review of real results

Real derived data is refused unless --allow-derived-data is given. The CI
workflow never passes it: the redistribution terms for derived rasters and
polygons are not yet confirmed (docs/data-sources.md, open item 1).
All asset paths are relative, so the site works at a project-site prefix such
as https://<user>.github.io/capitol-viewshed/.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ["index.html", "app.js", "style.css", "layers.json", "vendor"]
def registered_data(reg: dict) -> list[str]:
    """File names under data/ that available layers in the registry need."""
    out = []
    for d in reg["models"] + reg["overlays"]:
        if d.get("status") == "available":
            for key in ("data", "meta"):
                if d.get(key):
                    out.append(d[key].removeprefix("data/"))
    return out


def registered_tiles(reg: dict) -> list[str]:
    """Tile directories under data/ (the part of a 'tiles' template before {z})."""
    return [d["tiles"].split("/{z}")[0].removeprefix("data/") for d in reg["models"]
            if d.get("status") == "available" and d.get("tiles")]


def check_relative(site: Path) -> list[str]:
    """Flag root-relative or off-site asset references that would break under a Pages prefix."""
    bad = []
    for p in [site / "index.html", site / "app.js", site / "style.css"]:
        text = p.read_text()
        for m in re.finditer(r'''(?:src|href)=["']([^"']+)["']|fetch\(["']([^"']+)["']''', text):
            url = m.group(1) or m.group(2)
            if url.startswith("/") and not url.startswith("//"):
                bad.append(f"{p.name}: root-relative {url}")
    reg = json.loads((site / "layers.json").read_text())
    for d in reg["models"] + reg["overlays"]:
        for key in ("data", "meta"):
            if d.get(key) and d.get("status") == "available":
                if d[key].startswith("/"):
                    bad.append(f"layers.json: root-relative {d[key]}")
                elif not (site / d[key]).exists():
                    bad.append(f"layers.json: {d['id']} {key} missing from build: {d[key]}")
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=ROOT / "_site")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--fixture", action="store_true", help="generate synthetic layer data")
    src.add_argument("--local-data", type=Path, help="directory of generated layer data (from src/display.py)")
    ap.add_argument("--allow-derived-data", action="store_true",
                    help="permit real derived geographic data in the build (local review only)")
    args = ap.parse_args(argv)

    out = args.out
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for name in STATIC:
        s = ROOT / "web" / name
        (shutil.copytree if s.is_dir() else shutil.copy2)(s, out / name)
    (out / ".nojekyll").write_text("")  # serve files as-is

    data = out / "data"
    if args.fixture:
        sys.path.insert(0, str(ROOT / "src"))
        import make_fixture
        make_fixture.main(["--out", str(data)])
        # Experimental layers are for local review of real results only: the public
        # (fixture) build lists none of them.
        reg = json.loads((out / "layers.json").read_text())
        reg["models"] = [m for m in reg["models"] if not m.get("experimental")]
        # No point inspector in the public build yet: its chunk files are outside the release
        # inventory (src/release_bundle.py), which belongs to the #8 publication gate.
        reg.pop("query", None)
        (out / "layers.json").write_text(json.dumps(reg, indent=2, ensure_ascii=False) + "\n")
    else:
        reg = json.loads((ROOT / "web" / "layers.json").read_text())
        # Experimental layers not generated locally are left out of this build's registry.
        missing = [m["id"] for m in reg["models"] if m.get("experimental")
                   and not (args.local_data / m["meta"].removeprefix("data/")).exists()]
        if missing:
            print(f"note: experimental layers not generated, left out: {', '.join(missing)}")
            reg["models"] = [m for m in reg["models"] if m["id"] not in missing]
            (out / "layers.json").write_text(json.dumps(reg, indent=2, ensure_ascii=False) + "\n")
        absent = [o["id"] for o in reg["overlays"] if o.get("status") == "available" and o.get("data")
                  and not (args.local_data / o["data"].removeprefix("data/")).exists()]
        if absent:
            print(f"note: overlay data not generated, left out: {', '.join(absent)}")
            reg["overlays"] = [o for o in reg["overlays"] if o["id"] not in absent]
        if missing or absent:
            (out / "layers.json").write_text(json.dumps(reg, indent=2, ensure_ascii=False) + "\n")
        files = registered_data(reg)
        for f in files:
            if f.endswith(".meta.json") and not json.loads((args.local_data / f).read_text()).get("synthetic") \
                    and not args.allow_derived_data:
                raise SystemExit(f"refusing to include real derived data ({f}) without --allow-derived-data "
                                 "(redistribution terms unconfirmed)")
        data.mkdir()
        for f in files:
            shutil.copy2(args.local_data / f, data / f)
        for t in registered_tiles(reg):
            shutil.copytree(args.local_data / t, data / t)
        q = reg.get("query")
        if q:
            qdir = args.local_data / q["dir"].removeprefix("data/")
            if not (qdir / "meta.json").exists():
                print("note: point-query data not generated, left out")
                reg.pop("query")
                (out / "layers.json").write_text(json.dumps(reg, indent=2, ensure_ascii=False) + "\n")
            else:
                shutil.copytree(qdir, data / q["dir"].removeprefix("data/"))

    problems = check_relative(out)
    if problems:
        raise SystemExit("site check failed:\n  " + "\n  ".join(problems))
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    print(f"site built in {out} ({size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
