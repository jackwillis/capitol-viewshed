"""Build the phone-friendly review page for src/palette_review.py's comparison (local files only).

Writes data/derived/palette_review/site/ (index.html + WebP crops), gitignored. The page carries
real-data derivatives of the atlas-v1 release inputs: share it only as the owner decides (#8).
Run: scripts/in-container.sh python -I src/palette_review_page.py
"""
import html
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PR = ROOT / "data/derived/palette_review"
SITE = PR / "site"
VIEWS = {"city": "City · z13", "neighbourhood": "Neighbourhood · z15", "street-state": "State St · z17",
         "street-east-washington": "E Washington · z17"}
U = ["U0", "U5", "U6", "U3", "U2"]
X = ["X0", "X1", "X2", "X3"]
DESK = U + X + ["basemap"]
STEPS = ["X0-terrain", "X0-surface", "X0", "X3-terrain", "X3-surface", "X3", "X2-surface", "X2"]


def webp(src, dst, q):
    if not dst.exists():
        Image.open(src).convert("RGB").save(dst, "WEBP", quality=q, method=6)


def main():
    SITE.mkdir(parents=True, exist_ok=True)
    (SITE / "img").mkdir(exist_ok=True)
    shots = PR / "shots"
    for v in VIEWS:
        for t in U + X + ["basemap"]:
            webp(shots / f"phone-{v}-{t}.png", SITE / "img" / f"p-{v}-{t}.webp", 90)
        for t in DESK:
            webp(shots / f"desk-{v}-{t}.png", SITE / "img" / f"d-{v}-{t}.webp", 82)
    for v in ("neighbourhood", "street-state"):
        for t in STEPS:
            webp(shots / f"phone-{v}-{t}.png", SITE / "img" / f"p-{v}-{t}.webp", 90)
    webp(shots / "synthetic-multiply.png", SITE / "img" / "synthetic.webp", 95)
    m = json.loads((PR / "metrics.json").read_text())
    data = {"views": {v: {"unknown": m["views"][v]["unknown"], "geometry": m["views"][v]["geometry"],
                          "darker": m["views"][v]["darker"]} for v in VIEWS},
            "swatch": {k: m["swatches"][k] for k in ("U5+X3", "U3+X0", "U2+X0", "U5+X2")},
            "synthetic": m["synthetic"]["weakest_superset_darkening_dL"],
            "sources": [{"raster": s["raster"], "sha": s["raster_sha256"][:12]} for s in m["sources"]]}
    page = (ROOT / "src/palette_review_page.html").read_text()
    page = page.replace("/*DATA*/null", json.dumps(data, separators=(",", ":")).replace("</", "<\\/"))
    (SITE / "index.html").write_text(page)
    size = sum(p.stat().st_size for p in SITE.rglob("*") if p.is_file())
    print(f"{SITE} {size / 2**20:.1f} MiB, {len(list((SITE / 'img').iterdir()))} images")


if __name__ == "__main__":
    main()
