"""Add the display prototypes (src/display_proto.py) and precinct candidates (src/precinct_proto.py)
to an already built LOCAL preview (_preview). Never for the public build: real-data derivatives."""
import copy
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
site = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "_preview")
reg = json.loads((site / "layers.json").read_text())
src = ROOT / "web/data"
shutil.copytree(src / "proto", site / "data/proto", dirs_exist_ok=True)
for f in ("precinct.geojson", "precinct.meta.json"):
    shutil.copy(src / f, site / "data" / f)
metrics = json.loads((ROOT / "data/derived/display_proto/metrics.json").read_text())
base = next(m for m in reg["models"] if m["id"] == "atlas-joint-exact")
cs = copy.deepcopy(reg["classSets"]["atlas_joint"])
cs["unknown"] = {"label": "Unknown in either model (shade grows with the share of unknown cells; plain where most are)",
                 "fill": "#969696", "opacity": 0.75}
reg["classSets"]["proto_joint"] = cs
for tid, title, note in (
        ("coverage", "Prototype A: coverage-weighted colour",
         "Each pixel mixes the colours of the classes in it, by area (smooth edges, no hatch). Unknown is a "
         "quiet grey whose strength is the share of unknown cells; plain grey where most are unknown. "
         "Mixed colours at edges are a drawing effect, not new classes. Prototype zooms only: 13, 15, 17, 18."),
        ("general", "Prototype B: generalised regions",
         "Class fractions averaged over 3x3 pixels, then the largest class drawn, with soft 1 px edges; any "
         "pixel where a quarter of cells permit a view keeps the purple. Non-majority unknown is a faint veil. "
         "Prototype zooms only: 13, 15, 17, 18.")):
    m = copy.deepcopy(base)
    m.update({"id": f"proto-{tid}", "title": title, "experimental": True, "classes": "proto_joint",
              "tiles": f"data/proto/{tid}/{{z}}/{{x}}/{{y}}.png", "legendNote": note})
    m.pop("atlas", None)
    reg["models"].insert(0, m)
for vid, label in (("grounds", "grounds"), ("square", "grounds + ring streets")):
    reg["overlays"].append({"id": f"precinct-{vid}", "kind": "precinct", "variant": vid, "status": "available",
                            "default": False, "title": f"Capitol Square: at the landmark ({label}) — prototype",
                            "data": "data/precinct.geojson", "swatch": "precinct",
                            "legend": f"At the landmark: Capitol Square, {label} (destination rule, not a visibility result)",
                            "note": "A destination rule for discovery: not a claim that the statue is visible "
                                    "everywhere inside, nor that it is accessible or safe. Tap the map for the model result."})
(site / "layers.json").write_text(json.dumps(reg, indent=2, ensure_ascii=False))
print("prototype layers added to", site)
