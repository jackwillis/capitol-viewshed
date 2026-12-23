"""Field pilot (#5): choose a small, stratified set of public viewpoints from the
canopy (#11) and landmark-extent (#13) experiments, split them into development
and held-out sets by block, seal the held-out predictions, and write a blind
field sheet. Nobody visits anything here; this prepares the plan only.

Steps (all reproducible from SEED and the saved experiment outputs):

1. Candidates.
   * East and West Washington Avenue: every land cell of the canopy experiment's
     corridor windows (data/derived/canopy/<window>.npz), with its class under
     T, H, S0, S1, S2 and S2s and its observer-cell evidence category.
   * Capitol Square: the landmark experiment's 1,000 ft window
     (data/derived/landmark_extent/window_square.tif: tip class, dome-group share).
   * State Street ~2,500 ft: the sidewalk cells nearest the named Slice 2 point.
2. Desk access review (`access_review`): a candidate is kept only if it is on a
   mapped OSM walkway (sidewalk, footway or park path) and clear of carriageways,
   crossings, traffic islands, driveways, cycleways, buildings and construction.
   Each kept site carries the basis and any flags. The review is not a guarantee.
3. Strata (`canopy_stratum`, `landmark_stratum`), local consistency (the same
   stratum within 6 ft), and a seeded draw per stratum with minimum spacing.
4. Blocks: corridors are cut at cross streets (OSM), the Square into four
   sectors centred on the wings. Whole blocks go to one side (`split_blocks`).
5. Predictions at every chosen site, recomputed with the experiments' own code:
   canopy scenarios (T, H, S0, S1, S2, S2s, five-state) and the landmark per-part
   words (gaps filled, gaps empty, vegetation-like columns removed).
6. Outputs (data/derived/field_pilot/, gitignored, derived data, not for
   publication, #8):
     sites.csv, sites.geojson        every site; held-out predictions and strata "sealed"
     field_sites.csv/.geojson        blind: no stratum, split or prediction
     predictions_development.json
     predictions_heldout.json        sealed; its SHA-256 is in docs/field-pilot.md
     manifest.json
   and, with --sheet-dir, field-sheet.html and map.png (blind).

Run (heavy part ~2 min, one core):
  flock <lock> scripts/in-container.sh python -I src/field_pilot.py --sheet-dir <dir>
See docs/field-pilot.md.
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import html
import io
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/derived/field_pilot"
OSM_PATH = ROOT / "data/raw/field_pilot/overpass.json"
BUILDINGS_PATH = ROOT / "data/raw/osm/buildings_area.json"
SEED = 20261223
CELL = 1.5
TARGET = (821170.33, 482830.98, 1208.46)            # statue tip working target (unchanged)
AXIS = (TARGET[0] - 1.35, TARGET[1] + 1.62)         # fitted dome axis (config/landmark_extent.toml)
STATE_2500 = (818657.5363213974, 482887.53957220714)  # Slice 2 named sample "State Street ~2500 ft"

# five-state codes (viewshed.py)
VISIBLE, BLOCKED, UNKNOWN, OUT_OF_RANGE, INSIDE = 1, 2, 3, 4, 5
CODE_WORD = {0: "no data", VISIBLE: "visible", BLOCKED: "blocked", UNKNOWN: "unknown", OUT_OF_RANGE: "out of range",
             INSIDE: "eye inside"}
C_VEG_SUP = 3                                        # canopy.C_VEG_SUP
SCEN = ("T", "H", "S0", "S1", "S2", "S2s")

# --- strata -------------------------------------------------------------------------------------

CANOPY_STRATA = {
    "under_crown": "S0 eye inside; standing under a supported tree crown (base above 7 ft)",
    "crown_open_fragile": "S0 blocked, S2 visible, S2s blocked (opening rests on thin evidence)",
    "crown_open": "S0 blocked, S2 and S2s visible (line passes under crowns)",
    "through_crown": "S0, S2 and S2s blocked, S1 visible (only leaf-off crowns block)",
    "hard_unmapped": "S1 blocked, H visible (blocked by solid-like/mixed/gap cells outside footprints)",
    "agree_blocked": "blocked in every scenario except possibly T, including H (a mapped building blocks)",
    "agree_visible": "visible in T, H, S0, S1, S2 and S2s",
}
LANDMARK_STRATA = {
    "tip_blocked_dome_part": "tip blocked, part of the dome group visible",
    "dome_not_in_view": "the Capitol's own wing hides the whole dome group",
    "tip_visible_dome_partial": "tip visible, dome group partly visible (1-90%)",
    "tip_visible_dome_clear": "tip visible, dome group clear (>= 90%)",
    "tip_blocked_dome_hidden": "tip blocked, dome group hidden (< 1%)",
    "tip_visible_dome_hidden": "tip visible, dome group hidden (< 1%)",
}
# quotas per corridor, in drawing order (rarest first)
# (strata confined to a few blocks go before the widespread ones: on West Washington every
# agree_visible candidate is within 1,000-1,500 ft)
CORRIDOR_QUOTA = {"under_crown": 1, "crown_open_fragile": 1, "crown_open": 1, "hard_unmapped": 1,
                  "agree_visible": 2, "through_crown": 1, "agree_blocked": 1}
SQUARE_QUOTA = {"dome_not_in_view": 1, "tip_blocked_dome_part": 2, "tip_visible_dome_partial": 2,
                "tip_visible_dome_clear": 1, "tip_blocked_dome_hidden": 1}
MIN_SPACING_FT = {"corridor": 200.0, "square": 150.0}
BLOCK_CAP = {"corridor": 4, "square": 3}         # most sites a single block may hold
CONSISTENCY_MIN = 0.6           # share of cells within 6 ft in the same stratum
# S2 openings on sidewalks are small patches (median share 0.14-0.47 within 6 ft; 90th percentile <= 0.55):
# a stricter rule would leave these strata empty, so they are drawn at 0.4 and get the +-5 ft sweep.
CONSISTENCY_RELAXED = {"crown_open": 0.4, "crown_open_fragile": 0.4}
NEIGHBOURHOOD_CELLS = 4         # 6 ft: neighbourhood for the sweep prediction


def canopy_stratum(c: dict, obs_cat: int, base_ft: float) -> str | None:
    """Stratum of one cell from its five-state classes per scenario (dict of codes)."""
    s0, s1, s2, s2s, h = (int(c[k]) for k in ("S0", "S1", "S2", "S2s", "H"))
    if s0 == INSIDE:
        return "under_crown" if obs_cat == C_VEG_SUP and base_ft > 7.0 else None
    if UNKNOWN in (s0, s1, s2, s2s, h) or INSIDE in (s1, s2, s2s, h):
        return None
    if s0 == VISIBLE:
        return "agree_visible" if all(int(c[k]) == VISIBLE for k in SCEN) else None
    if s0 != BLOCKED:
        return None
    if s2 == VISIBLE:
        return "crown_open" if s2s == VISIBLE else "crown_open_fragile"
    if s1 == VISIBLE:
        return "through_crown" if s2s == BLOCKED else None
    return "hard_unmapped" if h == VISIBLE else "agree_blocked"


def landmark_stratum(tip: str, dome_word: str) -> str | None:
    """tip: visible / blocked / eye inside / unknown; dome_word: clear / partly visible / hidden / not in view."""
    if tip == "visible":
        return {"clear": "tip_visible_dome_clear", "partly visible": "tip_visible_dome_partial",
                "hidden": "tip_visible_dome_hidden"}.get(dome_word)
    if tip == "blocked":
        return {"clear": "tip_blocked_dome_part", "partly visible": "tip_blocked_dome_part",
                "hidden": "tip_blocked_dome_hidden", "not in view": "dome_not_in_view"}.get(dome_word)
    return None


def dome_word_from_share(frac: float, not_in_view: bool) -> str:
    if not_in_view:
        return "not in view"
    if not np.isfinite(frac) or frac < 0.01:
        return "hidden"
    return "clear" if frac >= 0.9 else "partly visible"


# --- selection ----------------------------------------------------------------------------------

def select(cands: list[dict], quota: dict, rng: np.random.Generator, min_spacing: float,
           block_cap: int = 3) -> list[dict]:
    """Seeded draw per stratum (in quota order). A draw is accepted if its block holds fewer
    than block_cap chosen sites and it is at least min_spacing from every site already chosen
    (else min_spacing/2); otherwise the quota stays unfilled (reported)."""
    chosen: list[dict] = []
    per_block: dict = {}
    for stratum, n in quota.items():
        pool = [c for c in cands if c["stratum"] == stratum]
        order = rng.permutation(len(pool))
        got = 0
        for spacing in (min_spacing, min_spacing / 2):
            for i in order:
                if got >= n:
                    break
                c = pool[i]
                if c in chosen:
                    continue
                if per_block.get(c.get("block"), 0) >= block_cap:
                    continue
                if all(math.hypot(c["x"] - s["x"], c["y"] - s["y"]) >= spacing for s in chosen):
                    chosen.append(c)
                    per_block[c.get("block")] = per_block.get(c.get("block"), 0) + 1
                    got += 1
            if got >= n:
                break
        if got < n:
            print(f"  quota {stratum}: {got} of {n}", flush=True)
    return chosen


def split_blocks(sites: list[dict], seed: int = SEED, trials: int = 4096) -> dict[str, str]:
    """Assign whole blocks to 'development' or 'held-out'. Seeded search over random
    assignments for the best balance of sites per stratum, per corridor and overall
    (first best wins), so the result depends only on the sites' blocks and strata."""
    blocks = sorted({s["block"] for s in sites})
    rng = np.random.default_rng(seed)
    strata = sorted({s["stratum"] for s in sites})
    corridors = sorted({s["corridor"] for s in sites})
    bi = {b: i for i, b in enumerate(blocks)}
    best, best_score = None, None
    for _ in range(trials):
        bits = rng.integers(0, 2, len(blocks))     # 1 = held-out
        side = np.array([bits[bi[s["block"]]] for s in sites])
        def imb(sel):
            k = int(side[sel].sum())
            return abs(int(sel.sum()) - 2 * k)       # |dev - held|
        score = 3 * imb(np.ones(len(sites), bool))
        score += sum(imb(np.array([s["stratum"] == t for s in sites])) for t in strata)
        score += sum(imb(np.array([s["corridor"] == c for s in sites])) for c in corridors)
        if best_score is None or score < best_score:
            best, best_score = bits.copy(), score
    return {b: ("held-out" if best[bi[b]] else "development") for b in blocks}


def local_consistency(grid: np.ndarray, r: np.ndarray, c: np.ndarray, radius_cells: int) -> np.ndarray:
    """Share of cells within radius (cells, disc) that carry the same code as (r, c); -1 = no cell."""
    h, w = grid.shape
    same = np.zeros(len(r)); tot = np.zeros(len(r))
    for dr in range(-radius_cells, radius_cells + 1):
        for dc in range(-radius_cells, radius_cells + 1):
            if dr * dr + dc * dc > radius_cells * radius_cells:
                continue
            rr, cc = r + dr, c + dc
            ok = (rr >= 0) & (rr < h) & (cc >= 0) & (cc < w)
            g = np.full(len(r), -1)
            g[ok] = grid[rr[ok], cc[ok]]
            valid = g != -1
            tot += valid
            same += valid & (g == grid[r, c])
    return same / np.maximum(tot, 1)


# --- OSM and the access review ------------------------------------------------------------------

VEHICULAR = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
             "living_street", "service", "busway", "primary_link", "secondary_link", "tertiary_link"}
DEFAULT_HALF_FT = {"primary": 22, "secondary": 18, "tertiary": 16, "residential": 14, "unclassified": 12,
                   "living_street": 10, "service": 6, "busway": 12, "pedestrian": 10}
WALK_EXCLUDED_FOOTWAY = {"crossing", "traffic_island", "access_aisle"}


def half_width_ft(tags: dict) -> float:
    w = tags.get("width")
    if w:
        try:
            s = w.replace("ft", "").replace("'", "").strip()
            v = float(s)
            return (v if ("ft" in w or "'" in w) else v / 0.3048) / 2 + 2
        except ValueError:
            pass
    hw = tags.get("highway", "")
    try:
        lanes = float(tags["lanes"])
        return lanes * 11.0 / 2 + 2
    except (KeyError, ValueError):
        return DEFAULT_HALF_FT.get(hw.replace("_link", "") if hw not in DEFAULT_HALF_FT else hw, 8) + 2


def is_walkable(tags: dict) -> bool:
    hw = tags.get("highway")
    if tags.get("access") in ("private", "no") or tags.get("foot") in ("no", "private"):
        return False
    if hw in ("footway", "path"):
        return tags.get("footway") not in WALK_EXCLUDED_FOOTWAY
    return False


def is_carriageway(tags: dict) -> bool:
    hw = tags.get("highway")
    if hw in VEHICULAR:
        return True
    # a pedestrian street that carries buses or deliveries (State Street mall) is treated as a carriageway
    return hw == "pedestrian" and (tags.get("access") == "delivery" or tags.get("bus") in ("yes", "designated")
                                   or tags.get("psv") in ("yes", "designated") or "name" in tags)


class OSM:
    """Geometries in EPSG:7599 (US ft) for the access review, intersections and the map."""

    def __init__(self, osm_path=OSM_PATH, buildings_path=BUILDINGS_PATH, elements=None, buildings=None):
        from pyproj import Transformer
        from shapely.geometry import LineString, Point, Polygon
        self.fwd = Transformer.from_crs(4326, 7599, always_xy=True).transform
        self.inv = Transformer.from_crs(7599, 4326, always_xy=True).transform
        if elements is None:
            d = json.loads(Path(osm_path).read_text())
            elements = d["elements"]
            self.timestamp = d.get("osm3s", {}).get("timestamp_osm_base")
        else:
            self.timestamp = "synthetic"
        if buildings is None and buildings_path is not None and Path(buildings_path).exists():
            buildings = json.loads(Path(buildings_path).read_text())["elements"]
        self.walk, self.road, self.crossing, self.island, self.cycle = [], [], [], [], []
        self.service, self.construction, self.parks, self.buildings = [], [], [], []
        self.bus, self.addr, self.cross_nodes = [], [], []
        for e in elements:
            t = e.get("tags", {})
            if e["type"] == "node":
                p = Point(self.fwd(e["lon"], e["lat"]))
                if t.get("highway") == "bus_stop":
                    self.bus.append((p, t, e["id"]))
                if t.get("highway") == "crossing":
                    self.cross_nodes.append((p, t, e["id"]))
                if "addr:housenumber" in t and "addr:street" in t:
                    self.addr.append((p, f"{t['addr:housenumber']} {t['addr:street']}"))
                continue
            if e["type"] != "way" or "geometry" not in e:
                continue
            xy = [self.fwd(g["lon"], g["lat"]) for g in e["geometry"]]
            if len(xy) < 2:
                continue
            line = LineString(xy)
            closed = len(xy) >= 4 and xy[0] == xy[-1]
            hw = t.get("highway")
            if hw == "construction" or t.get("landuse") == "construction" or "construction" in t \
                    or t.get("footway") == "construction":
                self.construction.append((Polygon(xy).buffer(0) if closed and not hw else line, t, e["id"]))
                continue
            if is_walkable(t):
                self.walk.append((line, t, e["id"]))
            elif hw == "footway" and t.get("footway") == "crossing":
                self.crossing.append((line, t, e["id"]))
            elif hw == "footway" and t.get("footway") == "traffic_island":
                self.island.append((line, t, e["id"]))
            elif hw == "cycleway":
                self.cycle.append((line, t, e["id"]))
            if is_carriageway(t):
                (self.service if hw == "service" else self.road).append((line, t, e["id"]))
            if t.get("leisure") == "park" and closed:
                self.parks.append((Polygon(xy).buffer(0), t, e["id"]))
        for e in buildings or []:
            if e.get("type") != "way" or "geometry" not in e:
                continue
            xy = [self.fwd(g["lon"], g["lat"]) for g in e["geometry"]]
            if len(xy) >= 4:
                poly = Polygon(xy).buffer(0)
                self.buildings.append((poly, e.get("tags", {}), e["id"]))
                t = e.get("tags", {})
                if "addr:housenumber" in t and "addr:street" in t:
                    self.addr.append((poly.representative_point(), f"{t['addr:housenumber']} {t['addr:street']}"))
        self._index()

    def _index(self):
        from shapely import STRtree
        self.trees = {}
        for k in ("walk", "road", "crossing", "island", "cycle", "service", "construction", "parks", "buildings",
                  "bus", "cross_nodes"):
            items = getattr(self, k)
            self.trees[k] = STRtree([g for g, _, _ in items]) if items else None

    def nearest(self, kind, p, within=None):
        """(distance, item) of the nearest geometry of a kind, or (inf, None)."""
        tree = self.trees.get(kind)
        if tree is None:
            return math.inf, None
        i = tree.nearest(p)
        g = getattr(self, kind)[i]
        d = g[0].distance(p)
        return (d, g) if within is None or d <= within else (math.inf, None)

    def walk_mask(self, tr, shape, buffer_ft=2.5):
        from rasterio import features
        from shapely.ops import unary_union
        geom = unary_union([g for g, _, _ in self.walk]).buffer(buffer_ft)
        return features.rasterize([(geom, 1)], out_shape=shape, transform=tr, dtype="uint8").astype(bool)


def access_review(x: float, y: float, osm: OSM) -> dict:
    """Desk review of one point. Exclusions (any one removes the site) and flags (kept,
    shown to the observer), each with its basis. Thresholds decided before selection."""
    from shapely.geometry import Point
    p = Point(x, y)
    ex, fl, basis = [], [], []
    d, w = osm.nearest("walk", p)
    if w is None or d > 2.5:
        ex.append("not on a mapped walkway (> 2.5 ft from any OSM sidewalk/footway/path)")
    else:
        t = w[1]
        kind = "sidewalk" if t.get("footway") == "sidewalk" else (t.get("footway") or t.get("highway"))
        basis.append(f"on OSM way {w[2]} ({kind}{', ' + t['surface'] if 'surface' in t else ''}), {d:.1f} ft")
        if t.get("footway") != "sidewalk":
            fl.append(f"walkway is a {kind}, not a street sidewalk: confirm it is open to the public")
        if t.get("lit") == "no":
            fl.append("walkway tagged unlit: daylight only")
    for g, t, i in osm.buildings:
        if g.distance(p) < 3.0:
            ex.append(f"inside or within 3 ft of OSM building {i}")
            break
    d, c = osm.nearest("construction", p)
    if d < 30:
        ex.append(f"construction (OSM {c[2]}) within 30 ft")
    elif d < 100:
        fl.append(f"construction mapped {d:.0f} ft away (OSM {c[2]}): check for closures or detours")
    rd, road = osm.nearest("road", p)
    if road is not None:
        hw = half_width_ft(road[1])
        nm = road[1].get("name", road[1].get("highway"))
        margin = rd - hw
        basis.append(f"nearest carriageway {nm} ({road[1].get('highway')}) centreline {rd:.0f} ft, "
                     f"estimated half-width {hw:.0f} ft")
        if margin < 3:
            ex.append(f"within the estimated carriageway of {nm} (+3 ft)")
        elif margin < 8:
            fl.append(f"close to the kerb of {nm} (about {margin:.0f} ft by the estimate): stand at the back of the sidewalk")
    med = between_carriageways(p, osm)
    if med:
        ex.append(f"between two carriageways of {med} (a median or island)")
    dc, cr = osm.nearest("crossing", p)
    dn, _ = osm.nearest("cross_nodes", p)
    if min(dc, dn) < 8:
        ex.append("at a crosswalk or kerb ramp (within 8 ft of an OSM crossing)")
    elif min(dc, dn) < 25:
        fl.append("near a corner/crosswalk: stand back from the kerb ramp, out of pedestrian flow")
    di, _ = osm.nearest("island", p)
    if di < 15:
        ex.append("on or next to a traffic island or median")
    ds, sv = osm.nearest("service", p)
    if ds < 6:
        ex.append("on a driveway or alley crossing (within 6 ft of an OSM service way)")
    elif ds < 20:
        fl.append(f"driveway/alley {ds:.0f} ft away: watch for turning vehicles")
    dcy, _ = osm.nearest("cycle", p)
    if dcy < 3:
        ex.append("on a cycleway")
    elif dcy < 8:
        fl.append("next to a cycleway: keep off it")
    db, bs = osm.nearest("bus", p)
    if db < 40:
        fl.append(f"bus stop {db:.0f} ft away: keep clear of waiting passengers")
    for g, t, i in osm.parks:
        if g.contains(p):
            nm = t.get("name", "unnamed park")
            basis.append(f"inside OSM park {i} ({nm})")
            if nm == "Capitol Square":
                fl.append("Capitol grounds (state property): check events, closures or security perimeters")
            elif t.get("opening_hours"):
                fl.append(f"park hours (OSM): {t['opening_hours']}")
            break
    return {"ok": not ex, "exclusions": ex, "flags": fl, "basis": basis}


def between_carriageways(p, osm: OSM, within_ft: float = 80.0) -> str | None:
    """Name of a street whose carriageways lie on opposite sides of p within `within_ft`
    (a point on a median of a dual carriageway), else None."""
    from shapely.ops import nearest_points
    if osm.trees.get("road") is None:
        return None
    idx = osm.trees["road"].query(p.buffer(within_ft))
    vecs = {}
    for i in idx:
        g, t, _ = osm.road[i]
        nm = t.get("name")
        if not nm or g.distance(p) > within_ft:
            continue
        q = nearest_points(p, g)[1]
        v = (q.x - p.x, q.y - p.y)
        n = math.hypot(*v)
        if n < 1e-6:
            return nm
        vecs.setdefault(base_name(nm), []).append((v[0] / n, v[1] / n))
    for nm, vs_ in vecs.items():
        for i in range(len(vs_)):
            for j in range(i + 1, len(vs_)):
                if vs_[i][0] * vs_[j][0] + vs_[i][1] * vs_[j][1] < -0.8:
                    return nm
    return None


EXCLUSION_KINDS = ("walkway", "building", "construction", "carriageway", "median", "crosswalk", "driveway",
                   "cycleway")


def exclusion_tally(reviews: list[dict]) -> dict:
    """How many candidates each kind of exclusion removed (a candidate can have several)."""
    out = {k: 0 for k in EXCLUSION_KINDS}
    for a in reviews:
        for e in a["exclusions"]:
            for k in EXCLUSION_KINDS:
                if k in e:
                    out[k] += 1
                    break
    return out


def location_text(x: float, y: float, osm: OSM) -> dict:
    """Nearest intersection of two differently named carriageways, and the nearest OSM address."""
    from shapely.geometry import Point
    p = Point(x, y)
    near = [(g.distance(p), g, t) for g, t, _ in osm.road if "name" in t and g.distance(p) < 600]
    best = None
    for i in range(len(near)):
        for j in range(i + 1, len(near)):
            a, b = near[i], near[j]
            if base_name(a[2]["name"]) == base_name(b[2]["name"]):
                continue
            inter = a[1].intersection(b[1])
            if inter.is_empty:
                continue
            q = inter if inter.geom_type == "Point" else inter.centroid if inter.geom_type != "MultiPoint" \
                else min(inter.geoms, key=lambda g: g.distance(p))
            d = q.distance(p)
            if best is None or d < best[0]:
                best = (d, a[2]["name"], b[2]["name"], q)
    out = {"intersection": None, "address": None}
    if best:
        d, n1, n2, q = best
        own = min(near, key=lambda z: z[0])[2]["name"]
        names = sorted({n1, n2}, key=lambda n: n != own)
        out["intersection"] = f"{abbrev(names[0])} at {abbrev(names[1])}, {d:.0f} ft {compass(q.x, q.y, x, y)}"
    if osm.addr:
        dd, txt = min(((g.distance(p), t) for g, t in osm.addr), key=lambda z: z[0])
        if dd < 200:
            out["address"] = f"near {abbrev(txt)} ({dd:.0f} ft, OSM)"
    return out


def base_name(s: str) -> str:
    for pre in ("North ", "South ", "East ", "West "):
        if s.startswith(pre):
            return s[len(pre):]
    return s


def abbrev(s: str) -> str:
    for a, b in ((" Street", " St"), (" Avenue", " Ave"), (" Boulevard", " Blvd"), ("East ", "E "),
                 ("West ", "W "), ("North ", "N "), ("South ", "S "), ("Martin Luther King Junior", "MLK Jr")):
        s = s.replace(a, b)
    return s


def compass(x0, y0, x1, y1) -> str:
    b = (math.degrees(math.atan2(x1 - x0, y1 - y0)) + 360) % 360
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((b + 22.5) // 45) % 8]


def true_bearing(lat1, lon1, lat2, lon2) -> float:
    from pyproj import Geod
    az, _, _ = Geod(ellps="GRS80").inv(lon1, lat1, lon2, lat2)
    return az % 360


# --- blocks -------------------------------------------------------------------------------------

CORRIDOR_STREET = {"east_washington": "East Washington Avenue", "west_washington": "West Washington Avenue",
                   "state": "State Street"}
CORRIDOR_CODE = {"square": "SQ", "west_washington": "WW", "state": "ST", "east_washington": "EW"}


def corridor_boundaries(osm: OSM, street: str, cluster_ft: float = 80.0) -> list[tuple[float, str]]:
    """Radial distances from the target at which named cross streets meet the avenue
    (the three avenues run radially from the Square), clustered; with the street name."""
    from shapely.ops import unary_union
    av = unary_union([g for g, t, _ in osm.road if t.get("name") == street])
    hits = []
    for g, t, _ in osm.road:
        nm = t.get("name")
        if not nm or nm == street or t.get("highway") == "service":
            continue
        nm = base_name(nm)
        inter = g.intersection(av)
        if inter.is_empty:
            continue
        pts = [inter] if inter.geom_type == "Point" else [q for q in getattr(inter, "geoms", [inter.centroid])]
        for q in pts:
            q = q if q.geom_type == "Point" else q.centroid
            hits.append((math.hypot(q.x - TARGET[0], q.y - TARGET[1]), nm))
    hits.sort()
    out = []
    for d, nm in hits:
        if out and d - out[-1][0] < cluster_ft:
            if nm not in out[-1][1]:
                out[-1] = (out[-1][0], out[-1][1] + " / " + nm)
            continue
        out.append((d, nm))
    return out


def corridor_block(d_ft: float, bounds: list[tuple[float, str]], code: str) -> tuple[str, str]:
    import bisect
    ds = [b[0] for b in bounds]
    k = bisect.bisect_right(ds, d_ft)
    lo = bounds[k - 1][1] if k > 0 else "Capitol Square"
    hi = bounds[k][1] if k < len(bounds) else "(end)"
    return f"{code}-{k:02d}", f"{abbrev(lo)} to {abbrev(hi)}"


def square_block(x: float, y: float) -> tuple[str, str]:
    """Sectors centred on the wings (N, E, S, W): whole quarters of the grounds."""
    b = (math.degrees(math.atan2(x - AXIS[0], y - AXIS[1])) + 360) % 360
    s = ["N", "E", "S", "W"][int(((b + 45) % 360) // 90)]
    return f"SQ-{s}", f"Capitol Square, {s} wing quarter"


# --- sealing ------------------------------------------------------------------------------------

def canonical(obj) -> bytes:
    return (json.dumps(obj, sort_keys=True, indent=1, ensure_ascii=True, default=float) + "\n").encode()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


BLIND_KEYS = ("id", "order", "corridor_name", "lat", "lon", "location", "side", "true_bearing_deg",
              "distance_ft", "elev_angle_tip_deg", "access_flags", "access_basis")


def blind(site: dict) -> dict:
    """What the observer may see: geometry and access only. No stratum, split or prediction."""
    return {k: site[k] for k in BLIND_KEYS}


# --- scoring (decided before any observation; docs/field-pilot.md §6) -------------------------

OBS_PARTS = ("statue", "lantern", "dome_upper", "dome_lower", "drum", "wings")
OBS_WORDS = ("visible", "partly visible", "not visible", "cannot tell")
MODEL_PART = {"statue": "statue", "lantern": "lantern", "dome_upper": "dome, upper half",
              "dome_lower": "dome, lower half", "drum": "drum and colonnade", "wings": "wings and body"}
MODEL_TO_OBS = {"clear": "visible", "partly visible": "partly visible", "hidden": "not visible",
                "not in view": "not visible"}


def wilson(k: int, n: int, z: float = 1.96):
    if n == 0:
        return None
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [round(max(0.0, c - h), 3), round(min(1.0, c + h), 3)]


def score(observations: list[dict], predictions: dict, max_move_ft: float = 30.0) -> dict:
    """Compare observations (one dict per site, keys as the field sheet's CSV) with
    predictions ({site id: prediction record}). Tip event: statue at least partly
    visible. 'cannot tell', unknown and eye inside are counted apart, never scored."""
    out = {"sites": 0, "excluded": [], "tip": {}, "parts": {}, "by_stratum": {}, "sweep": {}}
    for o in observations:
        sid = o["id"]
        p = predictions.get(sid)
        if p is None:
            continue
        moved = float(o.get("moved_ft") or 0)
        if o.get("access_as_observed") in ("unsafe", "not accessible") or moved > max_move_ft:
            out["excluded"].append({"id": sid, "reason": o.get("access_as_observed") if moved <= max_move_ft
                                    else f"moved {moved:.0f} ft"})
            continue
        out["sites"] += 1
        st = p.get("stratum", "?")
        obs_tip = o.get("statue")
        for scen in SCEN:
            m = p["canopy"].get(scen)
            d = out["tip"].setdefault(scen, {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "model_unknown_or_inside": 0,
                                             "obs_cannot_tell": 0})
            if obs_tip == "cannot tell" or obs_tip not in OBS_WORDS:
                d["obs_cannot_tell"] += 1
                continue
            if m not in ("visible", "blocked"):
                d["model_unknown_or_inside"] += 1
                continue
            seen = obs_tip in ("visible", "partly visible")
            key = ("tp" if seen else "fp") if m == "visible" else ("fn" if seen else "tn")
            d[key] += 1
            bs = out["by_stratum"].setdefault(st, {}).setdefault(scen, {"tp": 0, "fp": 0, "fn": 0, "tn": 0})
            bs[key] += 1
        sw = o.get("statue_sweep")
        nb = p.get("neighbourhood_visible_share_6ft")
        if sw in ("yes", "no") and nb:
            for scen in SCEN:
                d = out["sweep"].setdefault(scen, {"tp": 0, "fp": 0, "fn": 0, "tn": 0})
                pv = nb[scen] > 0
                d[("tp" if sw == "yes" else "fp") if pv else ("fn" if sw == "yes" else "tn")] += 1
        ext = (p.get("landmark") or {}).get("gaps filled") or {}
        for part in OBS_PARTS:
            ob = o.get(part)
            mw = ext.get(MODEL_PART[part])
            d = out["parts"].setdefault(part, {"n": 0, "agree_seen": 0, "agree_exact": 0, "obs_cannot_tell": 0,
                                               "model_none": 0, "pairs": {}})
            if ob not in OBS_WORDS or ob == "cannot tell":
                d["obs_cannot_tell"] += 1
                continue
            if mw not in MODEL_TO_OBS:
                d["model_none"] += 1
                continue
            d["n"] += 1
            mo = MODEL_TO_OBS[mw]
            d["agree_exact"] += mo == ob
            d["agree_seen"] += (mo != "not visible") == (ob != "not visible")
            pk = f"{mw} -> {ob}"
            d["pairs"][pk] = d["pairs"].get(pk, 0) + 1
    for scen, d in out["tip"].items():
        n = d["tp"] + d["fp"] + d["fn"] + d["tn"]
        d["n"] = n
        d["agree"] = d["tp"] + d["tn"]
        d["agree_interval95"] = wilson(d["tp"] + d["tn"], n)
    for d in out["parts"].values():
        d["agree_seen_interval95"] = wilson(d["agree_seen"], d["n"])
    return out


# --- model computations at chosen sites (heavy; under the compute lock) -----------------------

def canopy_points(points: list[tuple[float, float]]) -> list[dict]:
    """Canopy scenarios at single points, with canopy_experiment's own inputs and engine."""
    import rasterio
    from rasterio.transform import Affine
    from rasterio.windows import Window
    import canopy as C
    import canopy_experiment as CE
    man = json.loads((ROOT / "data/derived/solid_column/manifest.json").read_text())
    t, eye, cc = man["model"]["target"], man["model"]["eye_ft"], man["model"]["curvature_refraction"]
    s1, s2 = ROOT / "data/derived/slice1", ROOT / "data/derived/slice2"
    with rasterio.open(s1 / "dem_1.5ft.tif") as d:
        TR, (H, W) = d.transform, d.shape
    out = []
    for (x, y) in points:
        bx0, by0 = min(x, t["x"] - 30), min(y, t["y"] - 30)
        bx1, by1 = max(x, t["x"] + 30), max(y, t["y"] + 30)
        pad = 12 * CELL
        c0, r0 = max(int((bx0 - pad - TR.c) // CELL), 0), max(int((TR.f - by1 - pad) // CELL), 0)
        c1, r1 = min(int((bx1 + pad - TR.c) // CELL) + 1, W), min(int((TR.f - by0 + pad) // CELL) + 1, H)
        win = Window(c0, r0, c1 - c0, r1 - r0)
        tr = Affine(CELL, 0, TR.c + c0 * CELL, 0, -CELL, TR.f - r0 * CELL)
        rc = CE.read_crop
        dem = rc(s1 / "dem_1.5ft.tif", win)
        hi, lo = rc(s2 / "surface_obstruction_high_1.5ft.tif", win), rc(s2 / "surface_obstruction_low_1.5ft.tif", win)
        zmax = rc(s2 / "surface_highest_return_1.5ft.tif", win)
        raised, multi = rc(s2 / "surface_return_counts_1.5ft.tif", win, 2), rc(s2 / "surface_return_counts_1.5ft.tif", win, 3)
        fp = CE.dilate(rc(ROOT / "data/derived/canopy/footprints_dane_1.5ft.tif", win).astype(bool), 1)
        ref5 = rc(ROOT / "data/derived/solid_column/solid_classes_1.5ft.tif", win)
        bounds = (tr.c, tr.f - CELL * dem.shape[0], tr.c + CELL * dem.shape[1], tr.f)
        pts = CE.laz_returns(bounds, dem, tr)
        st = C.return_stats(pts["r"], pts["c"], pts["hag"], pts["cls"], dem.shape)
        base3, sup3 = C.crown_base(st, 3)
        _, sups = C.crown_base(st, 3, min_ground_nbr=5, min_obst_nbr=5)
        gap = np.isnan(zmax)
        top_hag = zmax - dem
        cat = C.categories(top_hag, raised, multi, gap, fp, sup3)
        cats = C.categories(top_hag, raised, multi, gap, fp, sups)
        trunks, _ = CE.inventory(tr, dem.shape)
        veg = (cat == C.C_VEG_SUP) | (cat == C.C_VEG_UNSUP)
        apex = C.apexes(top_hag, veg)
        sc = C.scenarios(hi, lo, dem, cat, fp, base3, trunks, apex)
        sc["S2s"] = C.scenarios(hi, lo, dem, cats, fp, base3, trunks, apex)["S2"]
        CE.G.clear()
        CE.G.update(sc=sc, tr=tr, dem=dem, cat=cat, tx=t["x"], ty=t["y"], tz=t["z"], eye=eye, cc=cc)
        r, c = int((tr.f - y) // CELL), int((x - tr.c) // CELL)
        res = {}
        for scen in SCEN:
            g = [int(CE.classify((scen, gi, [(r, c)]))[2][0]) for gi in (0, 1)]
            res[scen] = 0 if 0 in g else (g[0] if g[0] == g[1] else UNKNOWN)
        out.append({"codes": res, "cat": C.CATEGORY_NAMES[int(cat[r, c])], "cat_code": int(cat[r, c]),
                    "crown_base_ft": None if not np.isfinite(base3[r, c]) else round(float(base3[r, c]), 1),
                    "top_above_ground_ft": None if not np.isfinite(top_hag[r, c]) else round(float(top_hag[r, c]), 1),
                    "reference_layer_class": int(ref5[r, c]), "cell_centre": [tr.c + CELL * (c + 0.5),
                                                                            tr.f - CELL * (r + 0.5)]})
        print(f"  canopy at ({x:.1f}, {y:.1f}): " + ", ".join(f"{k} {CODE_WORD[v]}" for k, v in res.items()),
              flush=True)
    return out


def landmark_points(points: list[tuple[float, float]]) -> tuple[list[dict], dict]:
    """Per-part words at single points, with landmark_extent's own inputs, surfaces and render."""
    import tomllib
    import landmark_extent as LE
    cfg = tomllib.loads((ROOT / "config/landmark_extent.toml").read_text())
    I = LE.Inputs()
    X = LE.context(cfg, I)
    eye, cc, t, txy, g, axis_xy, cap_r, bands = (X[k] for k in ("eye", "cc", "t", "txy", "g", "axis_xy", "cap_r",
                                                                 "bands"))
    arr, wt = I.window(axis_xy[0] - 700, axis_xy[1] - 700, axis_xy[0] + 700, axis_xy[1] + 700)
    mask, poly, _ = LE.capitol_mask(arr["dem"].shape, wt, ROOT / g["osm"], g["osm_way"], g["mask_grow_cells"])
    surf, _ = LE.build_surfaces(arr, wt, mask, txy, cap_r, True)
    samples = LE.sample_set(surf["gaps filled"]["full"], surf["gaps filled"]["capped"], wt, axis_xy,
                            (t["x"], t["y"], t["z"]), cfg["samples"])
    del arr, surf
    pb = poly.bounds
    out = []
    for (x, y) in points:
        arr, wt = I.window(min(x, pb[0]) - 30, min(y, pb[1]) - 30, max(x, pb[2]) + 30, max(y, pb[3]) + 30)
        mask, _, _ = LE.capitol_mask(arr["dem"].shape, wt, ROOT / g["osm"], g["osm_way"], g["mask_grow_cells"])
        surf, _ = LE.build_surfaces(arr, wt, mask, txy, cap_r, True)
        res = LE.run_viewpoint({"name": "field pilot site", "x": x, "y": y}, cfg, arr, surf, wt, mask, axis_xy,
                               bands, samples, eye, cc)
        rec = {"tip": res["tip_baseline"], "eye_inside": res["eye_inside"], "words": {}, "shares": {}}
        for scen, m in res.get("extent", {}).items():
            rec["words"][scen] = {n: LE.visibility_word(q["fraction"], q["visible_rays"]) for n, q in m["parts"].items()}
            rec["shares"][scen] = {n: (None if q["fraction"] is None else round(q["fraction"], 3))
                                   for n, q in m["parts"].items()}
        dg = rec["shares"].get("gaps filled", {}).get("dome group (statue to drum)")
        print(f"  landmark at ({x:.1f}, {y:.1f}): tip {rec['tip']['gaps filled']}, dome group {dg}", flush=True)
        out.append(rec)
        del arr, surf
    return out, {"inputs": I.inputs, "config_sha256": sha256_bytes((ROOT / "config/landmark_extent.toml").read_bytes())}


# --- candidates ---------------------------------------------------------------------------------

def corridor_candidates(name: str, osm: OSM) -> list[dict]:
    from rasterio.transform import Affine
    d = np.load(ROOT / f"data/derived/canopy/{name}.npz", allow_pickle=True)
    tr = Affine(*d["transform"][:6])
    rows, cols, land = d["rows"], d["cols"], d["land"]
    cat, base3 = d["cat"], d["base3"]
    cls = {s: d[f"cls_{s}"] for s in SCEN}
    codes = list(CANOPY_STRATA)
    strata = np.full(len(rows), -1)
    for i in range(len(rows)):
        if not land[i]:
            continue
        s = canopy_stratum({k: cls[k][i] for k in SCEN}, int(cat[rows[i], cols[i]]), float(base3[rows[i], cols[i]]))
        if s is not None:
            strata[i] = codes.index(s)
    grid = np.full(cat.shape, -1)
    grid[rows, cols] = np.where(land, strata, -1)
    grid_any = np.full(cat.shape, -1)            # every window cell, so a stratum edge counts against consistency
    grid_any[rows, cols] = np.where(strata >= 0, strata, len(codes))
    walk = osm.walk_mask(tr, cat.shape)
    sel = np.flatnonzero((strata >= 0) & walk[rows, cols])
    cons = local_consistency(grid_any, rows[sel], cols[sel], 4)
    cons15 = local_consistency(grid_any, rows[sel], cols[sel], 10)
    thr = {}
    for code, name_ in enumerate(codes):
        v = cons[strata[sel] == code]
        thr[name_] = CONSISTENCY_MIN if name_ not in CONSISTENCY_RELAXED else \
            min(CONSISTENCY_RELAXED[name_], float(np.percentile(v, 90)) if v.size else 1.0)
    out = []
    for k, i in enumerate(sel):
        if cons[k] < thr[codes[strata[i]]]:
            continue
        x, y = tr.c + CELL * (cols[i] + 0.5), tr.f - CELL * (rows[i] + 0.5)
        out.append({"corridor": name, "x": x, "y": y, "stratum": codes[strata[i]],
                    "consistency_threshold": round(thr[codes[strata[i]]], 2),
                    "consistency_6ft": round(float(cons[k]), 2), "consistency_15ft": round(float(cons15[k]), 2),
                    "npz_codes": {s: int(cls[s][i]) for s in SCEN}})
    return out


def neighbourhood_visible(name: str, x: float, y: float, radius_cells: int = NEIGHBOURHOOD_CELLS) -> dict:
    """Per scenario, the share of window cells within the radius that are visible (for the sweep)."""
    from rasterio.transform import Affine
    d = np.load(ROOT / f"data/derived/canopy/{name}.npz", allow_pickle=True)
    tr = Affine(*d["transform"][:6])
    r0, c0 = int((tr.f - y) // CELL), int((x - tr.c) // CELL)
    near = (d["rows"] - r0) ** 2 + (d["cols"] - c0) ** 2 <= radius_cells ** 2
    return {s: round(float((d[f"cls_{s}"][near] == VISIBLE).mean()), 2) for s in SCEN} | {"cells": int(near.sum())}


def square_candidates(osm: OSM) -> list[dict]:
    import rasterio
    import landmark_extent as LE
    import tomllib
    p = ROOT / "data/derived/landmark_extent/window_square.tif"
    with rasterio.open(p) as d:
        frac, bits, tip = d.read(1), d.read(2), d.read(3)
        wt = d.transform
    cfg = tomllib.loads((ROOT / "config/landmark_extent.toml").read_text())
    I = LE.Inputs()
    X = LE.context(cfg, I)
    x0, y0 = wt.c, wt.f + wt.e * frac.shape[0]
    arr, tr = I.window(x0 - 10, y0 - 10, wt.c + wt.a * frac.shape[1] + 10, wt.f + 10)
    mask, _, _ = LE.capitol_mask(arr["dem"].shape, tr, ROOT / X["g"]["osm"], X["g"]["osm_way"],
                                 X["g"]["mask_grow_cells"])
    full, _ = LE.with_statue(arr["hi"], arr["raw"], tr, X["txy"], X["cap_r"])
    codes = list(LANDMARK_STRATA)
    grid = np.full(frac.shape, -1)
    info = {}
    for i in range(frac.shape[0]):
        for j in range(frac.shape[1]):
            x, y = wt.c + wt.a * j + CELL / 2, wt.f + wt.e * i - CELL / 2     # cell centre of the sampled cell
            r, c = int((tr.f - y) // CELL), int((x - tr.c) // CELL)
            inside = full[r, c] - arr["dem"][r, c] > X["eye"] or mask[r, c]
            if inside:
                continue
            t = {1: "visible", 2: "blocked"}.get(int(tip[i, j]))
            if t is None:
                continue
            word = dome_word_from_share(float(frac[i, j]), not np.isfinite(frac[i, j]))
            s = landmark_stratum(t, word)
            if s is not None:
                grid[i, j] = codes.index(s)
                info[(i, j)] = (x, y, float(frac[i, j]))
    walk = osm.walk_mask(wt, frac.shape, buffer_ft=3.0)
    out = []
    ii, jj = np.nonzero((grid >= 0) & walk)
    cons = local_consistency(grid, ii, jj, 1)
    for k, (i, j) in enumerate(zip(ii, jj)):
        if cons[k] < CONSISTENCY_MIN:
            continue
        x, y, f = info[(i, j)]
        out.append({"corridor": "square", "x": x, "y": y, "stratum": codes[grid[i, j]],
                    "consistency_6ft": round(float(cons[k]), 2), "window_dome_share_2ft": None if not np.isfinite(f)
                    else round(f, 3)})
    return out


def state_candidates(osm: OSM) -> list[dict]:
    """The sidewalk cell nearest the named State Street ~2,500 ft point on each side of the street."""
    from shapely.geometry import Point
    x0, y0 = STATE_2500
    best = {}
    for k in range(-80, 81):
        for m in range(-80, 81):
            x, y = x0 + CELL * k, y0 + CELL * m
            dd = math.hypot(x - x0, y - y0)
            if dd > 120:
                continue
            if osm.nearest("walk", Point(x, y))[0] > 2.5:
                continue
            side = "N" if y > y0 else "S"
            if side not in best or dd < best[side][0]:
                if access_review(x, y, osm)["ok"]:
                    best[side] = (dd, x, y)
    return [{"corridor": "state", "x": x, "y": y, "stratum": "state_2500", "consistency_6ft": None,
             "offset_from_named_point_ft": round(dd, 1)} for side, (dd, x, y) in sorted(best.items())]


# --- pipeline -----------------------------------------------------------------------------------

def side_of(x, y, ux, uy) -> str:
    """Left/right of the outward direction from the target (for walking order)."""
    cross = ux * (y - TARGET[1]) - uy * (x - TARGET[0])
    return "L" if cross > 0 else "R"


def run(sheet_dir: Path | None, compute: bool = True):
    OUT.mkdir(parents=True, exist_ok=True)
    osm = OSM()
    print(f"OSM {osm.timestamp}: {len(osm.walk)} walkways, {len(osm.road)} carriageways", flush=True)
    chosen = []
    review_log = {}
    bounds = {k: corridor_boundaries(osm, v) for k, v in CORRIDOR_STREET.items()}

    def put_block(s):
        if s["corridor"] == "square":
            s["block"], s["block_name"] = square_block(s["x"], s["y"])
        else:
            s["block"], s["block_name"] = corridor_block(math.hypot(s["x"] - TARGET[0], s["y"] - TARGET[1]),
                                                         bounds[s["corridor"]], CORRIDOR_CODE[s["corridor"]])
    for k, name in enumerate(("west_washington", "east_washington")):
        cands = corridor_candidates(name, osm)
        for c in cands:
            put_block(c)
        kept, reviews = [], []
        for c in cands:
            a = access_review(c["x"], c["y"], osm)
            reviews.append(a)
            if a["ok"]:
                c["access"] = a
                kept.append(c)
        review_log[name] = {"candidates_on_walkways_consistent": len(cands), "passed_access_review": len(kept),
                            "exclusions": exclusion_tally(reviews),
                            "by_stratum": {s: sum(c["stratum"] == s for c in kept) for s in CANOPY_STRATA}}
        print(f"{name}: {len(cands)} candidates, {len(kept)} pass the access review", flush=True)
        chosen += select(kept, CORRIDOR_QUOTA, np.random.default_rng([SEED, k]), MIN_SPACING_FT["corridor"],
                         BLOCK_CAP["corridor"])
    sq = square_candidates(osm)
    for c in sq:
        put_block(c)
    kept, reviews = [], []
    for c in sq:
        a = access_review(c["x"], c["y"], osm)
        reviews.append(a)
        if a["ok"]:
            c["access"] = a
            kept.append(c)
    review_log["square"] = {"candidates_on_walkways_consistent": len(sq), "passed_access_review": len(kept),
                            "exclusions": exclusion_tally(reviews),
                            "by_stratum": {s: sum(c["stratum"] == s for c in kept) for s in LANDMARK_STRATA}}
    print(f"square: {len(sq)} candidates, {len(kept)} pass the access review", flush=True)
    chosen += select(kept, SQUARE_QUOTA, np.random.default_rng([SEED, 2]), MIN_SPACING_FT["square"],
                     BLOCK_CAP["square"])
    for c in state_candidates(osm):
        c["access"] = access_review(c["x"], c["y"], osm)
        put_block(c)
        chosen.append(c)
    for s in chosen:
        s["distance_ft"] = round(math.hypot(s["x"] - AXIS[0], s["y"] - AXIS[1]))

    # walking order: Square clockwise from the west, West Washington, State Street, East Washington;
    # on a corridor, out along one side and back along the other
    route = ["east_washington", "square", "state", "west_washington"]
    ordered = []
    for cor in route:
        ss = [s for s in chosen if s["corridor"] == cor]
        if cor == "square":
            ss.sort(key=lambda s: ((math.degrees(math.atan2(s["x"] - AXIS[0], s["y"] - AXIS[1])) - 45) % 360))
            for s in ss:
                s["side"] = ""
        else:
            ux, uy = np.mean([s["x"] - TARGET[0] for s in ss]), np.mean([s["y"] - TARGET[1] for s in ss])
            n = math.hypot(ux, uy); ux, uy = ux / n, uy / n
            for s in ss:
                s["side"] = side_of(s["x"], s["y"], ux, uy)
            a = sorted([s for s in ss if s["side"] == "L"], key=lambda s: s["distance_ft"])
            b = sorted([s for s in ss if s["side"] == "R"], key=lambda s: -s["distance_ft"])
            ss = a + b
        ordered += ss
    for i, s in enumerate(ordered, 1):
        s["order"] = i
    for cor in route:
        for j, s in enumerate([s for s in ordered if s["corridor"] == cor], 1):
            s["id"] = f"{CORRIDOR_CODE[cor]}{j:02d}"

    # geometry the observer needs (not predictions)
    tlon, tlat = osm.inv(*AXIS)
    for s in ordered:
        lon, lat = osm.inv(s["x"], s["y"])
        s["lat"], s["lon"] = round(lat, 7), round(lon, 7)
        s["true_bearing_deg"] = round(true_bearing(lat, lon, tlat, tlon), 1)
        s["location"] = location_text(s["x"], s["y"], osm)
        s["corridor_name"] = {"square": "Capitol Square", "state": "State Street",
                              "east_washington": "East Washington Ave",
                              "west_washington": "West Washington Ave"}[s["corridor"]]
        s["access_flags"] = s["access"]["flags"]
        s["access_basis"] = s["access"]["basis"]
        if s["side"]:
            bearing_out = (s["true_bearing_deg"] + 180) % 360
            s["side"] = compass_side(bearing_out, s["side"])

    # predictions at every chosen site
    if compute:
        pts = [(s["x"], s["y"]) for s in ordered]
        cp = canopy_points(pts)
        lp, lmeta = landmark_points(pts)
    else:
        cp, lp, lmeta = [None] * len(ordered), [None] * len(ordered), {}
    checks = []
    for s, c, lm in zip(ordered, cp, lp):
        s["canopy"] = {k: CODE_WORD[v] for k, v in c["codes"].items()} if c else {}
        s["canopy_cell"] = {k: c[k] for k in ("cat", "crown_base_ft", "top_above_ground_ft")} if c else {}
        if c:
            s["canopy"]["reference_layer"] = CODE_WORD.get(c["reference_layer_class"], "?")
        if c and "npz_codes" in s:
            same = all(c["codes"][k] == s["npz_codes"][k] for k in SCEN)
            checks.append({"id": s["id"], "recomputed_equals_experiment": same})
        if c and c["codes"]["S0"] != c["reference_layer_class"]:
            checks.append({"id": s["id"], "S0_differs_from_reference_layer": True})
        s["neighbourhood_visible_share"] = (neighbourhood_visible(s["corridor"], s["x"], s["y"])
                                            if s["corridor"] in ("east_washington", "west_washington") else None)
        s["landmark"] = lm["words"] if lm else {}
        s["landmark_shares"] = lm["shares"] if lm else {}
        s["tip"] = lm["tip"] if lm else {}
        if s["stratum"] == "state_2500" and lm:
            dw = lm["words"].get("gaps filled", {}).get("dome group (statue to drum)", "not computed")
            s["stratum"] = landmark_stratum(lm["tip"]["gaps filled"], dw) or "state_2500"
        s["elev_angle_tip_deg"] = None
    # elevation angle of the statue tip above the horizontal (geometry only, from the DEM)
    if compute:
        import rasterio
        with rasterio.open(ROOT / "data/derived/slice1/dem_1.5ft.tif") as d:
            for s in ordered:
                z = float(next(d.sample([(s["x"], s["y"])]))[0])
                dist = math.hypot(s["x"] - TARGET[0], s["y"] - TARGET[1])
                s["elev_angle_tip_deg"] = round(math.degrees(math.atan2(TARGET[2] - (z + 5.25), dist)), 1)

    split = split_blocks(ordered)
    for s in ordered:
        s["split"] = split[s["block"]]

    model = {"seed": SEED, "solid_column_manifest_sha256": sha256_bytes(
                 (ROOT / "data/derived/solid_column/manifest.json").read_bytes()),
             "canopy_experiment_sha256": sha256_bytes((ROOT / "data/derived/canopy/experiment.json").read_bytes()),
             "landmark_extent_sha256": sha256_bytes(
                 (ROOT / "data/derived/landmark_extent/landmark_extent.json").read_bytes()),
             "code_sha256": {f"src/{n}": sha256_bytes((ROOT / "src" / n).read_bytes()) for n in
                             ("field_pilot.py", "canopy.py", "canopy_experiment.py", "landmark_extent.py",
                              "solid_column.py")},
             "landmark_inputs": lmeta.get("inputs"), "landmark_config_sha256": lmeta.get("config_sha256"),
             "target": TARGET, "eye_ft": 5.25}

    def pred(s):
        return {"id": s["id"], "stratum": s["stratum"], "block": s["block"], "x": round(s["x"], 2),
                "y": round(s["y"], 2), "canopy": s["canopy"], "canopy_cell": s["canopy_cell"],
                "tip": s["tip"], "landmark": s["landmark"], "landmark_shares": s["landmark_shares"],
                "neighbourhood_visible_share_6ft": s["neighbourhood_visible_share"]}
    sealed = {"description": "Field pilot (#5) HELD-OUT predictions. Sealed: do not open until every held-out "
                             "observation is entered and its file hash is posted (docs/field-pilot.md).",
              "model": model, "sites": {s["id"]: pred(s) for s in ordered if s["split"] == "held-out"}}
    dev = {"description": "Field pilot (#5) development predictions (not on the field sheet).",
           "model": model, "sites": {s["id"]: pred(s) for s in ordered if s["split"] == "development"}}
    hb, db = canonical(sealed), canonical(dev)
    (OUT / "predictions_heldout.json").write_bytes(hb)
    (OUT / "predictions_development.json").write_bytes(db)

    cols = ["id", "order", "split", "stratum", "corridor", "block", "block_name", "lat", "lon", "x", "y",
            "distance_ft", "true_bearing_deg", "intersection", "address", "side"] + \
           [f"pred_{k}" for k in SCEN] + ["pred_reference_layer", "pred_tip_gaps_filled", "pred_dome_group",
                                          "pred_parts", "access_flags", "access_basis"]
    rows = []
    for s in ordered:
        sealed_row = s["split"] == "held-out"
        lw = s["landmark"].get("gaps filled", {})
        r = {"id": s["id"], "order": s["order"], "split": s["split"],
             "stratum": "sealed" if sealed_row else s["stratum"], "corridor": s["corridor"], "block": s["block"],
             "block_name": s["block_name"], "lat": s["lat"], "lon": s["lon"], "x": round(s["x"], 2),
             "y": round(s["y"], 2), "distance_ft": s["distance_ft"], "true_bearing_deg": s["true_bearing_deg"],
             "intersection": s["location"]["intersection"], "address": s["location"]["address"], "side": s["side"],
             "access_flags": "; ".join(s["access_flags"]), "access_basis": "; ".join(s["access_basis"])}
        for k in SCEN:
            r[f"pred_{k}"] = "sealed" if sealed_row else s["canopy"].get(k, "")
        r["pred_reference_layer"] = "sealed" if sealed_row else s["canopy"].get("reference_layer", "")
        r["pred_tip_gaps_filled"] = "sealed" if sealed_row else s["tip"].get("gaps filled", "")
        r["pred_dome_group"] = "sealed" if sealed_row else lw.get("dome group (statue to drum)", "eye inside")
        r["pred_parts"] = "sealed" if sealed_row else "; ".join(
            f"{p}: {lw[MODEL_PART[p]]}" for p in OBS_PARTS if MODEL_PART[p] in lw)
        rows.append(r)
    write_table(OUT / "sites.csv", OUT / "sites.geojson", rows, cols)
    brows = [{**{k: v for k, v in blind(s).items() if k not in ("location", "access_flags", "access_basis")},
              "intersection": s["location"]["intersection"], "address": s["location"]["address"],
              "access_flags": "; ".join(s["access_flags"])} for s in ordered]
    bcols = list(brows[0])
    write_table(OUT / "field_sites.csv", OUT / "field_sites.geojson", brows, bcols)

    counts = {}
    for s in ordered:
        counts.setdefault(s["corridor"], {}).setdefault(s["stratum"], {"development": 0, "held-out": 0})
        counts[s["corridor"]][s["stratum"]][s["split"]] += 1
    manifest = {"seed": SEED, "osm_timestamp": osm.timestamp,
                "osm_sha256": sha256_bytes(OSM_PATH.read_bytes()), "model": model,
                "predictions_heldout_sha256": sha256_bytes(hb), "predictions_development_sha256": sha256_bytes(db),
                "n_sites": len(ordered), "counts": counts, "blocks": split,
                "block_boundaries": {k: [[round(d), n] for d, n in v] for k, v in bounds.items()},
                "access_review": review_log, "checks": checks,
                "quotas": {"corridor": CORRIDOR_QUOTA, "square": SQUARE_QUOTA}}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1, default=float))
    print(json.dumps({k: manifest[k] for k in ("n_sites", "counts", "predictions_heldout_sha256", "checks")},
                     indent=1), flush=True)
    if sheet_dir is not None:
        sheet_dir.mkdir(parents=True, exist_ok=True)
        png = draw_map(ordered, osm, sheet_dir / "map.png")
        details = {cor: draw_map([s for s in ordered if s["corridor"] == cor], osm, None, pad=180, width_in=7,
                                 dpi=110)
                   for cor in route}
        (sheet_dir / "field-sheet.html").write_text(field_sheet_html([blind(s) for s in ordered], png, details,
                                                                     osm.timestamp))
    return ordered, manifest


def compass_side(outbound_bearing: float, lr: str) -> str:
    """'L'/'R' of the outbound direction as a compass side of the street (NW side, SE side ...)."""
    b = (outbound_bearing + (-90 if lr == "L" else 90)) % 360
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((b + 22.5) // 45) % 8] + " side"


def write_table(csv_path: Path, geojson_path: Path, rows: list[dict], cols: list[str]):
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in cols})
    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
              "properties": {k: r.get(k) for k in cols if k not in ("lat", "lon")}} for r in rows]
    geojson_path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, indent=1))


# --- map and field sheet ------------------------------------------------------------------------

def draw_map(sites, osm, path, pad=350.0, width_in=10.0, dpi=130):
    """Sites over OSM vector data (buildings, carriageways, walkways, parks). Returns PNG bytes."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from shapely.geometry import box
    xs = [s["x"] for s in sites] + ([AXIS[0]] if path is not None else [])
    ys = [s["y"] for s in sites] + ([AXIS[1]] if path is not None else [])
    x0, x1, y0, y1 = min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad
    w, h = x1 - x0, y1 - y0
    if w / h > 1.4:
        cy = (y0 + y1) / 2; h = w / 1.4; y0, y1 = cy - h / 2, cy + h / 2
    elif h / w > 1.4:
        cx = (x0 + x1) / 2; w = h / 1.4; x0, x1 = cx - w / 2, cx + w / 2
    view = box(x0, y0, x1, y1)
    fig, ax = plt.subplots(figsize=(width_in, width_in * (y1 - y0) / (x1 - x0)), dpi=dpi)
    ax.set_facecolor("#f4f1ea")
    for g, t, _ in osm.parks:
        if g.intersects(view) and g.geom_type == "Polygon":
            ax.fill(*g.exterior.xy, color="#d5e8c8", lw=0)
    for g, t, _ in osm.buildings:
        if g.intersects(view) and g.geom_type == "Polygon":
            ax.fill(*g.exterior.xy, color="#d8d3cb", ec="#bdb6ab", lw=0.3)
    for g, t, _ in osm.road + osm.service:
        if g.intersects(view):
            lw = {"primary": 4.5, "secondary": 4, "tertiary": 3.5, "residential": 3}.get(t.get("highway"), 1.5)
            ax.plot(*g.xy, color="#ffffff", lw=lw, solid_capstyle="round", zorder=2)
    for g, t, _ in osm.walk:
        if g.intersects(view):
            ax.plot(*g.xy, color="#b07a5a", lw=0.5, zorder=3)
    for g, t, _ in osm.construction:
        if g.intersects(view):
            if g.geom_type == "Polygon":
                ax.fill(*g.exterior.xy, color="#f2c14e", alpha=0.35, lw=0, zorder=2)
            else:
                ax.plot(*g.xy, color="#e0a100", lw=1.5, zorder=3)
    from shapely.geometry import Point
    for g in [g for g, t, _ in osm.buildings if g.distance(Point(AXIS)) < 1]:
        if g.geom_type == "Polygon":
            ax.fill(*g.exterior.xy, color="#5b5b5b", zorder=4)
    ax.plot(*AXIS, marker="*", color="#222", ms=12, zorder=5)
    srt = sorted(sites, key=lambda s: s["order"])
    if len(srt) > 1:
        ax.plot([s["x"] for s in srt], [s["y"] for s in srt], color="#3b4cc0", lw=1, ls="--", zorder=5)
    for s in srt:
        ax.plot(s["x"], s["y"], "o", ms=13, mfc="#3b4cc0", mec="white", mew=1.5, zorder=6)
        ax.annotate(s["id"], (s["x"], s["y"]), xytext=(9, 6), textcoords="offset points", fontsize=9,
                    weight="bold", color="#1d2a80", zorder=7,
                    bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.8))
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal")
    ax.set_xticks([]); ax.set_yticks([])
    # scale bar 500 ft
    sb = 500 if (x1 - x0) > 1500 else 200
    ax.plot([x0 + 0.04 * (x1 - x0), x0 + 0.04 * (x1 - x0) + sb], [y0 + 0.04 * (y1 - y0)] * 2, color="k", lw=3)
    ax.text(x0 + 0.04 * (x1 - x0), y0 + 0.055 * (y1 - y0), f"{sb} ft", fontsize=8)
    ax.text(x1 - 0.01 * (x1 - x0), y0 + 0.01 * (y1 - y0), "Map data © OpenStreetMap contributors (ODbL). "
            "★ Capitol dome. North is up (grid north).", fontsize=7, ha="right", va="bottom", color="#444")
    fig.tight_layout(pad=0.2)
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    b = buf.getvalue()
    if path is not None:
        Path(path).write_bytes(b)
    return b


def field_sheet_html(sites: list[dict], overview_png: bytes, details: dict, osm_ts: str) -> str:
    """Blind, self-contained sheet: geometry, access and the recording form only."""
    for s in sites:
        assert set(s) == set(BLIND_KEYS), "field sheet must receive blind records only"
    e = html.escape
    def img(b):
        return f'<img alt="map" src="data:image/png;base64,{base64.b64encode(b).decode()}">'
    parts_opts = "".join(f"<option>{w}</option>" for w in ("", *OBS_WORDS))
    obstr = ("", "building", "tree trunk", "branches (leaf-off)", "foliage (evergreen)", "the Capitol itself (another part)",
             "vehicle or other temporary", "sign, pole or wire", "terrain", "unknown")
    obs_opts = "".join(f"<option>{w}</option>" for w in obstr)
    part_names = {"statue": "Statue", "lantern": "Lantern and cupola", "dome_upper": "Dome, upper half",
                  "dome_lower": "Dome, lower half", "drum": "Drum and colonnade", "wings": "Pediment or wings"}
    cards = []
    prev_cor = None
    for s in sorted(sites, key=lambda s: s["order"]):
        if s["corridor_name"] != prev_cor:
            cor = s["corridor_name"]
            key = {"Capitol Square": "square", "State Street": "state", "East Washington Ave": "east_washington",
                   "West Washington Ave": "west_washington"}[cor]
            cards.append(f'<h2 id="{key}">{e(cor)}</h2><div class="map">{img(details[key])}</div>')
            prev_cor = cor
        loc = s["location"]
        flags = "".join(f"<li>{e(f)}</li>" for f in s["access_flags"]) or "<li>none from the desk review</li>"
        rows = "".join(
            f'<tr><th>{part_names[p]}</th><td><select name="{s["id"]}.{p}">{parts_opts}</select></td>'
            f'<td><select name="{s["id"]}.{p}_obstruction">{obs_opts}</select></td></tr>' for p in OBS_PARTS)
        osm_link = f"https://www.openstreetmap.org/?mlat={s['lat']}&amp;mlon={s['lon']}#map=19/{s['lat']}/{s['lon']}"
        cards.append(f"""
<section class="site" id="{s['id']}">
 <h3>{s['order']}. {s['id']} <small>{e(s['corridor_name'])}{', ' + e(s['side']) if s['side'] else ''}</small></h3>
 <p class="loc">{e(loc['intersection'] or '')}<br>{e(loc['address'] or '')}</p>
 <p><b>{s['lat']:.6f}, {s['lon']:.6f}</b> · <a href="{osm_link}">map</a><br>
 Face <b>{s['true_bearing_deg']:.0f}° true</b> ({compass_word(s['true_bearing_deg'])}) · dome {s['distance_ft']:,} ft away ·
 statue top about {s['elev_angle_tip_deg']}° above level</p>
 <details><summary>Access notes (desk review: confirm on site)</summary><ul>{flags}</ul>
 <p class="basis">{e('; '.join(s['access_basis']))}</p></details>
 <table class="rec"><tr><th>Part</th><th>Seen</th><th>If not fully: why</th></tr>{rows}</table>
 <div class="kv">
  <label>Statue seen anywhere within 5 ft along the sidewalk <select name="{s['id']}.statue_sweep"><option></option>
   <option>yes</option><option>no</option><option>cannot tell</option></select></label>
  <label>Time <input name="{s['id']}.time" type="time"></label>
  <label>Moved from the spot (ft) <input name="{s['id']}.moved_ft" inputmode="decimal" size="4"></label>
  <label>GPS accuracy (ft) <input name="{s['id']}.gnss_accuracy_ft" inputmode="decimal" size="4"></label>
  <label>Access as found <select name="{s['id']}.access_as_observed"><option></option><option>ok</option>
   <option>ok with care</option><option>unsafe</option><option>not accessible</option></select></label>
  <label>Photos (numbers) <input name="{s['id']}.photos" size="10"></label>
  <label>Notes <input name="{s['id']}.notes" size="28"></label>
 </div>
</section>""")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Capitol Views field pilot: field sheet</title>
<style>
body{{font:15px/1.4 system-ui,-apple-system,Segoe UI,sans-serif;margin:0 auto;max-width:760px;padding:10px;color:#1c1c1c;background:#fff}}
h1{{font-size:1.3em;margin:.3em 0}} h2{{font-size:1.15em;border-bottom:2px solid #3b4cc0;margin-top:1.6em}}
h3{{font-size:1.05em;margin:.2em 0}} h3 small{{font-weight:normal;color:#555}}
.warn{{background:#fff4d6;border-left:4px solid #e0a100;padding:6px 10px}}
.map img,.over img{{width:100%;height:auto;border:1px solid #ccc}}
.site{{border:1px solid #ccc;border-radius:6px;padding:8px 10px;margin:10px 0;page-break-inside:avoid}}
.loc{{color:#333;margin:.2em 0}} .basis{{font-size:.8em;color:#666}}
table.rec{{border-collapse:collapse;width:100%;margin:.4em 0;table-layout:fixed}} table.rec th:first-child{{width:30%}} table.rec select{{width:100%}} table.rec th,table.rec td{{border-top:1px solid #e3e3e3;padding:3px 2px;text-align:left;font-size:.92em}}
select,input{{font-size:15px;max-width:100%}}
.kv label{{display:inline-block;margin:3px 8px 3px 0;font-size:.9em}}
ol li,ul li{{margin:.15em 0}}
button{{font-size:16px;padding:8px 14px;margin:6px 6px 6px 0}}
textarea{{width:100%;height:8em;font:12px monospace}}
@media print{{select,input{{border:none;border-bottom:1px solid #999}} button,textarea,.noprint{{display:none}} details{{display:block}} details>summary{{list-style:none}}}}
</style></head><body>
<h1>Capitol Views field pilot (#5): field sheet</h1>
<p class="warn"><b>Safety first.</b> Every spot here comes from a desk review of OpenStreetMap
({e(osm_ts or '')}) and has not been visited. Nothing on this sheet says a place is safe. Never stand in a
roadway, median, crosswalk, driveway or bike lane, on private property or inside a construction zone. If the spot
isn't safe or public when you get there, use the nearest safe public spot on the same sidewalk within 30 ft
and record how far you moved, or skip the site and mark it "unsafe" or "not accessible". Cross only at signals.</p>
<p>{len(sites)} sites. This sheet shows no model predictions and no site categories, so what you record is what
you see. The order below is the suggested walking order: East Washington (morning: sun behind you), the
Square, State Street, West Washington (afternoon).</p>
<details open><summary><b>How to record a site</b> (about 3–5 minutes)</summary>
<ol>
<li>Stand on the spot: back of the sidewalk, out of other people's way. Note the phone's GPS accuracy if it
shows it, and how far you are from the planned point.</li>
<li>Face the bearing shown (true north; a phone compass set to true north, or the map). Eye height: standing,
normal posture. Don't step out from behind obstacles: the spot is the test.</li>
<li>For <b>each part</b> choose <i>visible</i> (all of it), <i>partly visible</i>, <i>not visible</i>, or
<i>cannot tell</i> (glare, haze, too far to resolve, or unsure). Count only a direct view: not a reflection
in glass, a picture or a screen.</li>
<li>For each part not fully visible, choose the main reason: building; tree trunk; branches (leaf-off);
evergreen foliage; <b>the Capitol itself</b> (a wing or lower part hides a higher one: say so, it differs from a
foreground obstruction); vehicle or other temporary object; sign, pole or wire; terrain; unknown.</li>
<li><b>Passing vehicle</b> (bus, truck): wait up to 60 s for a clear moment and record what you see then. If a parked
vehicle, scaffolding, snow pile or event structure stays in the way, record the parts behind it as <i>cannot
tell</i>, reason "vehicle or other temporary", and describe it in notes.</li>
<li><b>Nothing seen</b> is a result, not a failure: record every part as <i>not visible</i> with its reason
and take the photos anyway.</li>
<li><b>Short sweep</b>: step 5 ft each way along the sidewalk (not toward the street) and note whether the statue
appears from any of those positions. Then go back to the spot for the photos.</li>
<li>Photos (main camera, landscape, held level at eye height): (a) 1× wide, centred on the bearing;
(b) zoomed 2–3× (optical if the phone has it) centred on where the dome would be, about the statue-top angle
shown above level; (c) one photo of where you stand (the ground and a landmark) so the spot can be
found again. Optional (d): straight up if you are under a tree, for context only. Note the photo numbers.</li>
<li>Also record once per walk: date, observer, weather and haze, leaf state (December: leaf-off; note any
evergreens or retained leaves), and sun position if it is low behind the Capitol.</li>
</ol></details>
<div class="over"><h2>All sites</h2>{img(overview_png)}</div>
{''.join(cards)}
<h2 class="noprint">Save your entries</h2>
<p class="noprint">Entries stay on this phone (local storage, if the browser allows it). Copy the CSV and
paste it into a note or email to yourself after the walk. Don't open any prediction file until every
entry is saved and the entries' hash is posted (see docs/field-pilot.md).</p>
<button class="noprint" onclick="exportCsv()">Show CSV</button>
<button class="noprint" onclick="if(confirm('Clear every entry?')){{localStorage.removeItem(K);location.reload()}}">Clear</button>
<textarea class="noprint" id="csv" readonly></textarea>
<p style="font-size:.8em;color:#666">Map data © OpenStreetMap contributors, ODbL. Site positions are derived
from the research model and are not for publication (#8).</p>
<script>
const K="capitol-field-pilot-v1";
let st={{}};try{{st=JSON.parse(localStorage.getItem(K)||"{{}}")}}catch(e){{}}
document.querySelectorAll("select,input").forEach(el=>{{if(st[el.name]!==undefined)el.value=st[el.name];
 el.addEventListener("change",()=>{{st[el.name]=el.value;try{{localStorage.setItem(K,JSON.stringify(st))}}catch(e){{}}}});}});
function exportCsv(){{
 const f=["statue","lantern","dome_upper","dome_lower","drum","wings"];
 const cols=["id","time","moved_ft","gnss_accuracy_ft","access_as_observed","statue_sweep"].concat(f).concat(f.map(x=>x+"_obstruction")).concat(["photos","notes"]);
 const ids=[...document.querySelectorAll("section.site")].map(s=>s.id);
 const q=v=>'"'+String(v||"").replace(/"/g,'""')+'"';
 const lines=[cols.join(",")].concat(ids.map(id=>cols.map(c=>c==="id"?id:q((document.querySelector(`[name="${{id}}.${{c}}"]`)||{{}}).value)).join(",")));
 document.getElementById("csv").value=lines.join("\\n");}}
</script>
</body></html>
"""


def compass_word(b: float) -> str:
    return ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"][
        int((b + 11.25) // 22.5) % 16]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheet-dir", type=Path, default=None, help="write field-sheet.html and map.png here")
    ap.add_argument("--no-compute", action="store_true", help="selection only (dry run, no predictions)")
    a = ap.parse_args()
    run(a.sheet_dir, compute=not a.no_compute)


if __name__ == "__main__":
    main()
