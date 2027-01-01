"""Sample poster (24 x 30 in PDF) of the Capitol view score, drawn from a published atlas bundle.

    python src/poster.py --site <unzipped capitol-atlas.zip> --base <dir> --out poster.pdf [--preview p.png]

--site: the approved release bundle (config/pages-release.json); only its z18 display tiles are read.
--base: roads/water/buildings/landuse pickles from src/poster_base.py (Overture Maps, ODbL).
Needs numpy pillow pyproj shapely reportlab img2pdf pypdf pypdfium2 (not in the analysis image).

With --views <views_mid.npz> (src/tree_views.py) it draws the see-through-tree map of the whole
area instead: orange where the dome shows even if trees are solid, purple where that depends on the trees.

With --chance <chance_4.npz> (src/object_views.py) it draws the chance of seeing the dome when other objects are uncertain too:
orange, by score, where at least 95% of the model's versions see it; purple, by chance, elsewhere.

With --shaky <shaky_4.npz> (src/shaky.py) it draws where the answer survives other assumptions, and --spots adds the photo spots.

Otherwise, the score exists only in the calculated windows. Outside them the poster shows a DIFFERENT, simpler
result (clear line to the statue tip) in its own colour, behind a dashed boundary. Nothing is recomputed.
"""
import argparse, csv, io, json, math, pickle, sys
from pathlib import Path

import img2pdf, numpy as np, pypdf
from PIL import Image, ImageDraw
from pyproj import Transformer
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
import shapely
from shapely import wkb
from shapely.geometry import LineString, Point, box
from shapely.ops import linemerge, unary_union

Image.MAX_IMAGE_PIXELS = None
sys.path.insert(0, str(Path(__file__).resolve().parent))
X0, Y0, X1, Y1 = 814500.0, 474750.0, 825750.0, 486000.0   # analysis area, EPSG:7599 US ft
TX, TY = 821170.33, 482830.98                              # statue tip
N, CELL = 7500, 1.5
Z, R = 18, 6378137.0
IN = 72.0
PW, PH, MX, MY, MS = 24 * IN, 30 * IN, 1 * IN, 5.0 * IN, 22 * IN

PAPER, ROAD, WATER, BLDG, CAPITOL, TIP, UNKNOWN, B1, B2, B3, B4, P0, P1, P2, P3, C1, C2, C3 = range(18)
PAL = {PAPER: "#ffffff", ROAD: "#eeebe5", WATER: "#dce8f0", BLDG: "#cfcbc6", CAPITOL: "#333333",
       TIP: "#a8c9a4", UNKNOWN: "#b8a88a", B1: "#fed98e", B2: "#fe9929", B3: "#d95f0e", B4: "#993404",
       P0: "#eceaf4", P1: "#c5c1de", P2: "#9087bf", P3: "#5b3f98",
       C1: "#d9bfdc", C2: "#a672b5", C3: "#5e2a84"}      # pinker than P1-P3: stays apart from the lake for colour-blind readers
SCORE_RGB = {(254, 217, 142): B1, (254, 153, 41): B2, (217, 95, 14): B3, (153, 52, 4): B4}
PENDING_RGB, UNKNOWN_RGB = (242, 242, 242), (184, 168, 138)
# docs/winter-sensitivity.md (#19): % of observers who see the dome, solid trees -> trees removed
TREES = [("Capitol Square", 30, 69), ("East Washington", 15, 28), ("West Washington", 4, 23), ("Olin shore", 56, 71)]
fwd = Transformer.from_crs(4326, 7599, always_xy=True).transform


def mosaic(site, layer):
    """z18 tiles as one RGBA array, with its global pixel origin."""
    fs = [(int(f.parent.name), int(f.stem), f) for f in (site / "data/tiles" / layer / str(Z)).glob("*/*.png")]
    x0, y0 = min(f[0] for f in fs), min(f[1] for f in fs)
    a = np.zeros(((max(f[1] for f in fs) - y0 + 1) * 256, (max(f[0] for f in fs) - x0 + 1) * 256, 4), np.uint8)
    for x, y, f in fs:
        a[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = np.asarray(Image.open(f).convert("RGBA"))
    return a, x0 * 256, y0 * 256


def sampler():
    """Global z18 pixel (col, row) under the centre of every 1.5 ft poster cell."""
    inv = Transformer.from_crs(7599, 3857, always_xy=True)
    xs = X0 + (np.arange(N) + .5) * CELL
    cols, rows = np.empty((N, N), np.int64), np.empty((N, N), np.int64)
    k = 256 * 2 ** Z / (2 * math.pi * R)
    for r in range(N):
        mx, my = inv.transform(xs, np.full(N, Y1 - (r + .5) * CELL))
        cols[r], rows[r] = np.floor((mx + math.pi * R) * k), np.floor((math.pi * R - my) * k)
    return cols, rows


def take(m, cols, rows, empty=(0, 0, 0, 0)):
    """Sample a mosaic. `empty`: value where no tile was written (class_tiles.py skips all-clear tiles)."""
    a, ox, oy = m
    r, c = rows - oy, cols - ox
    ok = (r >= 0) & (c >= 0) & (r < a.shape[0]) & (c < a.shape[1])
    return np.where(ok[..., None], a[r.clip(0, a.shape[0] - 1), c.clip(0, a.shape[1] - 1)], np.array(empty, np.uint8))


def is_rgb(a, rgb):
    return (a[..., 0] == rgb[0]) & (a[..., 1] == rgb[1]) & (a[..., 2] == rgb[2]) & (a[..., 3] > 0)


def use_palette(name):
    """Swap the colours, map and legend together (config/palettes.toml)."""
    import tomllib
    sets = tomllib.loads((Path(__file__).resolve().parents[1] / "config" / "palettes.toml").read_text())
    if name not in sets:
        raise SystemExit(f"no palette {name}; there are: {', '.join(sets)}")
    PAL.update({globals()[k]: v for k, v in sets[name].items() if k != "about"})


def load(base, name):
    area = box(X0, Y0, X1, Y1)
    out = []
    import results
    saved = (base / "label.json").exists()
    for r in results.load_base(base, name) if saved else pickle.load(open(base / f"{name}.pkl", "rb")):
        g = shapely.transform(shapely.force_2d(wkb.loads(r["geometry"])), lambda c: np.column_stack(fwd(c[:, 0], c[:, 1])))
        if g.intersects(area):
            r["g"] = (g if g.is_valid else g.buffer(0)).intersection(area)
            out.append(r)
    return out


def nm(r):
    return (r.get("names") or {}).get("primary")


def polys(g):
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon"]


def lines(g):
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "LineString"]


def raster(site, base, views=None):
    px = lambda cs: [((x - X0) / CELL, (Y1 - y) / CELL) for x, y, *_ in cs]
    im = Image.new("L", (N, N), PAPER)
    d = ImageDraw.Draw(im)

    def fill(g, v):
        for p in polys(g):
            m = Image.new("1", (N, N)) if p.interiors else None
            if m is None:
                d.polygon(px(p.exterior.coords), fill=v)
            else:
                dm = ImageDraw.Draw(m)
                dm.polygon(px(p.exterior.coords), fill=1)
                for h in p.interiors:
                    dm.polygon(px(h.coords), fill=0)
                im.paste(v, mask=m)
    for r in base["water"]:
        if r["class"] not in ("swimming_pool",):
            fill(r["g"], WATER)
    width = {"primary": 40, "secondary": 36, "tertiary": 32, "motorway": 40, "residential": 26, "unclassified": 26, "service": 10}
    for r in base["roads"]:
        if r["class"] in width:
            for l in lines(r["g"]):
                d.line(px(l.coords), fill=ROAD, width=round(width[r["class"]] / CELL), joint="curve")
    for r in base["buildings"]:
        fill(r["g"], CAPITOL if r["g"].contains(Point(TX, TY)) else BLDG)
    out = np.array(im)

    if views is not None:
        return palette((shaky_classes if "kind" in views else chance_classes if "chance" in views else tree_classes)(out, views))
    cols, rows = sampler()
    s = take(mosaic(site, "landmark-score"), cols, rows)
    scored = ~is_rgb(s, PENDING_RGB) & (s[..., 3] > 0)
    unknown = is_rgb(s, UNKNOWN_RGB)
    counts = {}
    for rgb, v in SCORE_RGB.items():
        m = is_rgb(s, rgb)
        out[m] = v
        counts[v] = int(m.sum())
    del s
    t = take(mosaic(site, "atlas-surface-exact"), cols, rows, empty=(255, 255, 255, 0))
    # Every cell is inside the analysis area, so fully transparent always means a clear line. Checked
    # against the published class fraction, because a missing tile must not be mistaken for a result.
    clear = t[..., 3] == 0
    want = json.loads((site / "data/atlas-surface-exact.meta.json").read_text())["class_area_fraction"]["visible"]
    print("clear line to tip: poster", clear.mean().round(4), "published", round(want, 4))
    if abs(clear.mean() - want) > .003:
        raise SystemExit("clear share does not match the published layer")
    out[~scored & clear] = TIP
    out[unknown | (~scored & is_rgb(t, UNKNOWN_RGB))] = UNKNOWN
    print("scored share of area", scored.mean().round(4), "class cells", counts)
    return palette(out)


def tree_classes(out, z):
    """Paint the see-through-tree result (src/tree_views.py) over the base."""
    ref, solid, thr, gone = np.moveaxis(z["views"], -1, 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        share = np.where(ref > 0, thr / ref, 0)
        score = 100 * (.6 * share + .4 * (1 - np.exp(-thr / 5)))
        sure = (ref > 0) & (solid / ref >= .01) & ~z["solid_inside"]
        seen, opens = (ref > 0) & (share >= .05), (ref > 0) & (gone / ref >= .01)
    k = np.full(ref.shape, 255, np.uint8)
    k[opens & ~sure] = P0
    b = np.digitize(np.nan_to_num(score), (25, 50, 75))
    k[seen & ~sure] = np.array([P1, P2, P3, P3], np.uint8)[b][seen & ~sure]
    k[sure] = np.array([B1, B2, B3, B4], np.uint8)[b][sure]
    land = ~z["water"] & ~z["inside"] & ~z["capitol"]
    for name, m in (("land", land), ("water", z["water"])):
        print(name, "spots", int(m.sum()), "sure %.1f%%, through trees %.1f%%, behind trees %.1f%%" % tuple(
            100 * np.isin(k[m], v).mean() for v in ((B1, B2, B3, B4), (P1, P2, P3), (P0,))))
    return paint(out, k, z)


def chance_classes(out, z):
    """Paint the chance of a view (src/object_views.py) over the base."""
    p, sc = np.nan_to_num(z["chance"]), np.nan_to_num(z["score"])
    k = np.full(p.shape, 255, np.uint8)
    for lo, v in ((.1, C1), (.4, C2), (.7, C3)):
        k[p >= lo] = v
    sure = p >= .95
    k[sure] = np.array([B1, B2, B3, B4], np.uint8)[np.digitize(sc, (25, 50, 75))][sure]
    if "water" not in z:
        return paint(out, k, z)
    land = ~z["water"] & ~z["inside"] & ~z["capitol"]
    for name, m in (("land", land), ("water", z["water"])):
        print(name, int(m.sum()), {n: round(float(100 * np.isin(k[m], v).mean()), 1) for n, v in
                                   (("nearly certain", (B1, B2, B3, B4)), ("70-95", (C3,)), ("40-70", (C2,)), ("10-40", (C1,)))})
    return paint(out, k, z)


def shaky_classes(out, z):
    """Paint where the answer survives other assumptions (src/shaky.py) over the base."""
    return paint(out, np.array([255, C1, C3, B3], np.uint8)[z["kind"]], z)


def paint(out, k, z):
    f = Transformer.from_crs(7599, 6345, always_xy=True)
    xs = X0 + (np.arange(N) + .5) * CELL
    (ox, oy), step = z["origin"], float(z["step"])
    for r in range(N):
        ux, uy = f.transform(xs, np.full(N, Y1 - (r + .5) * CELL))
        q = k[np.floor((oy - uy) / step).astype(int), np.floor((ux - ox) / step).astype(int)]
        m = (q != 255) & (out[r] != CAPITOL)
        out[r, m] = q[m]
    return out


def palette(out):
    img = Image.fromarray(out, "P")
    img.putpalette(sum((list(bytes.fromhex(PAL[i][1:])) for i in range(18)), []))
    return img


def street_labels(c, roads, pt, apart=1, taken=None):
    """apart: how much farther apart repeated names go, for maps of a wider area."""
    rank = {"motorway": 0, "trunk": 0, "primary": 0, "secondary": 1, "tertiary": 2, "residential": 3, "pedestrian": 2, "unclassified": 3}
    size = {0: 11, 1: 10, 2: 9, 3: 7.5}
    by = {}
    for r in roads:
        if nm(r) and r["class"] in rank:
            e = by.setdefault(nm(r), [9, []])
            e[0] = min(e[0], rank[r["class"]])
            e[1] += lines(r["g"])
    taken = [Point(*pt(TX, TY)).buffer(38)] if taken is None else taken
    n = 0
    for name, (rk, ls) in sorted(by.items(), key=lambda kv: (kv[1][0], -sum(l.length for l in kv[1][1]))):
        fs = size[rk]
        w = pdfmetrics.stringWidth(name, "R", fs)
        need = (w + 6) / MS * (X1 - X0)
        g = unary_union(ls)
        g = linemerge(g) if g.geom_type == "MultiLineString" else g
        for l in sorted(lines(g), key=lambda l: -l.length):
            if l.length < need:
                break
            put, last = max(1, int(l.length // (3200 * apart))), None
            for i in range(41):
                f = (i / 40 + .5) % 1 if put == 1 else i / 40
                s0 = f * (l.length - need)
                if last is not None and s0 - last < 2600 * apart:
                    continue
                a, b = l.interpolate(s0), l.interpolate(s0 + need)
                if a.distance(b) < .985 * need:
                    continue
                if a.x > b.x:
                    a, b = b, a
                (ax, ay), (bx, by_) = pt(a.x, a.y), pt(b.x, b.y)
                bb = LineString([(ax, ay), (bx, by_)]).buffer(fs * .6, cap_style=2)
                if any(bb.intersects(q) for q in taken) or not box(MX + 4, MY + 4, MX + MS - 4, MY + MS - 4).contains(bb):
                    continue
                taken.append(bb)
                halo(c, (ax + bx) / 2, (ay + by_) / 2, name, "R", fs, "#222222", math.degrees(math.atan2(by_ - ay, bx - ax)))
                n, last = n + 1, s0
                if put == 1:
                    break
    print("street labels", n)
    return taken


def halo(c, x, y, s, font, fs, col, ang=0.0):
    c.saveState()
    c.translate(x, y)
    c.rotate(ang)
    w = pdfmetrics.stringWidth(s, font, fs)
    c.setLineJoin(1)
    c.setLineWidth(fs * .28)
    c.setStrokeColor(HexColor("#ffffff"))
    c.setFillColor(HexColor(col))
    c.setFont(font, fs)
    for mode in (1, 0):   # white outline first, then the letters
        c.saveState()
        c.drawString(-w / 2, -fs * .35, s, mode=mode)
        c.restoreState()
    c.restoreState()


def para(c, x, y, w, text, fs=12.5, lead=16.5, col="#333333"):
    c.setFillColor(HexColor(col))
    line = ""
    for word in text.split() + [None]:
        if word is None or pdfmetrics.stringWidth(f"{line} {word}", "R", fs) > w:
            c.setFont("R", fs)
            c.drawString(x, y, line.strip())
            y, line = y - lead, ""
        line += f" {word}"
    return y


def overlay(base, coverage, trees=None, mode="trees", spots=()):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(PW, PH))
    c.setTitle("Where can you see the Capitol dome? (sample)")
    k = MS / (X1 - X0)
    pt = lambda x, y: (MX + (x - X0) * k, MY + (y - Y0) * k)
    ink = HexColor("#222222")

    c.saveState()
    clip = c.beginPath(); clip.rect(MX, MY, MS, MS); c.clipPath(clip, stroke=0)
    c.setLineWidth(.7); c.setStrokeColor(HexColor("#6f93a8"))
    for r in base["water"]:
        if r["class"] in ("lake", "lagoon", "river"):
            for p in polys(r["g"]):
                q = c.beginPath(); cs = [pt(*xy[:2]) for xy in p.exterior.coords]
                q.moveTo(*cs[0]); [q.lineTo(*v) for v in cs[1:]]; c.drawPath(q)
    c.setStrokeColor(ink); c.setLineWidth(1.3); c.setDash(6, 4)
    for p in polys(coverage) if trees is None else ():
        for ring in [p.exterior, *p.interiors]:
            q = c.beginPath(); cs = [pt(*v) for v in ring.coords]
            q.moveTo(*cs[0]); [q.lineTo(*v) for v in cs[1:]]; c.drawPath(q)
    c.setDash(1.5, 5); c.setLineWidth(.9); c.setStrokeColor(HexColor("#555555"))
    cx, cy = pt(TX, TY)
    for mi in (.25, .5, 1):
        c.circle(cx, cy, mi * 5280 * k)
    c.setDash()
    taken = street_labels(c, base["roads"], pt)
    for mi, s in ((.25, "¼ mile"), (.5, "½ mile"), (1, "1 mile")):
        for a in range(200, 560, 4):
            x, y = cx + mi * 5280 * k * math.cos(math.radians(a)), cy + mi * 5280 * k * math.sin(math.radians(a))
            b = box(x - 24, y - 7, x + 24, y + 7)
            if box(MX, MY, MX + MS, MY + MS).contains(b) and not any(b.intersects(q) for q in taken):
                halo(c, x, y, s, "I", 11, "#444444"); taken.append(b); break

    def place(g, s, font, fs, col):
        p = g.representative_point() if not g.centroid.within(g) else g.centroid
        x, y = pt(p.x, p.y)
        w = pdfmetrics.stringWidth(s, font, fs) / 2 + 3
        for dy in (0, 14, -14, 28, -28, 42, -42):
            b = box(x - w, y + dy - fs * .6, x + w, y + dy + fs * .6)
            if box(MX, MY, MX + MS, MY + MS).contains(b) and not any(b.intersects(q) for q in taken):
                halo(c, x, y + dy, s, font, fs, col); taken.append(b); return
        print("label not placed:", s)
    w = {}
    for r in base["water"]:
        if nm(r) in ("Lake Mendota", "Lake Monona", "Monona Bay", "Lake Wingra"):
            w.setdefault(nm(r), []).append(r["g"])
    for name, gs in w.items():
        g = max((p for q in gs for p in polys(q)), key=lambda p: p.area, default=None)
        if g is not None:
            place(g, name, "I", 24 if name.startswith("Lake") else 16, "#33617c")
    parks = sorted((r for r in base["landuse"] if r["class"] == "park" and nm(r) and r["g"].area > 60000), key=lambda r: -r["g"].area)
    for r in parks[:26]:
        place(r["g"], nm(r), "I", 10.5, "#2f5d33")
    halo(c, cx, cy - 40, "State Capitol", "B", 13, "#111111")
    photo_marks(c, spots, pt, (MX, MY, MX + MS, MY + MS))
    c.restoreState()
    c.setStrokeColor(ink); c.setLineWidth(1.2); c.rect(MX, MY, MS, MS)

    c.setFillColor(ink); c.setFont("B", 60); c.drawString(MX, PH - 1.55 * IN, "Where can you see the Capitol dome?")
    c.setFont("R", 21); c.drawString(MX, PH - 2.08 * IN, "Central Madison, Wisconsin. A computer model from an April 2024 laser survey, not checked on the ground.")
    c.setFont("B", 21); c.setFillColor(HexColor("#993404")); c.drawRightString(MX + MS, PH - 1.35 * IN, "SAMPLE" if trees is None else "SAMPLE 3: CHANCE IN THE MODEL" if mode == "chance" else "WHERE THE ANSWER HOLDS UP" if mode == "shaky" else "SAMPLE 2: SEE-THROUGH TREES")

    top, y = MY - .5 * IN, MY - .5 * IN
    def head(x, s):
        c.setFont("B", 17); c.setFillColor(ink); c.drawString(x, top, s)
    def key(x, y, col, s, sub=None):
        c.setFillColor(HexColor(col)); c.setStrokeColor(HexColor("#777777")); c.setLineWidth(.6)
        c.rect(x, y - 5, 34, 19, fill=1)
        c.setFillColor(ink); c.setFont("R", 13.5); c.drawString(x + 44, y, s)
        if sub:
            c.setFont("R", 11); c.setFillColor(HexColor("#555555")); c.drawString(x + 44, y - 14, sub)
    a, b, e = MX, MX + 7.6 * IN, MX + 15.2 * IN
    if trees is not None:
        y = {"chance": chance_legend, "shaky": shaky_legend, "trees": tree_legend}[mode](c, a, b, e, top, head, key)
    else:
        head(a, "Inside the dashed line: view score")
        for i, (v, s) in enumerate([(B4, "75 to 100: most of the dome, and it looks large"), (B3, "50 to 75"), (B2, "25 to 50"),
                                    (B1, "Under 25: a sliver, or small"), (PAPER, "No view of the dome in the model")]):
            key(a, top - 32 - 27 * i, PAL[v], s)
        y = para(c, a, top - 32 - 27 * 5 - 2, 6.9 * IN,
             "The score is 60% how much of the dome is unhidden and 40% how large it looks, from an eye 5¼ feet above "
             "the ground. Those weights are a choice, not a measurement.")
        head(b, "Outside the dashed line: not scored yet")
        key(b, top - 32, PAL[TIP], "Clear line to the tip of the statue", "A simpler yes-or-no test. It says nothing about how much dome you see.")
        key(b, top - 74, PAL[PAPER], "No clear line to the statue tip")
        head_y = top - 112
        c.setFont("B", 17); c.setFillColor(ink); c.drawString(b, head_y, "Everywhere")
        key(b, head_y - 30, PAL[UNKNOWN], "Unknown: gaps in the survey could change the answer")
        key(b, head_y - 57, PAL[BLDG], "Building")
        key(b + 2.3 * IN, head_y - 57, PAL[WATER], "Water")
        para(c, b, head_y - 88, 6.9 * IN, "Blank ground also includes spots under a tree or roof, where no answer was calculated. "
             "Lakes are tested as if you stood on the surface.")
        head(e, "Trees are the biggest caution")
        y = para(c, e, top - 24, 6.8 * IN,
                 "The map treats every tree as a solid wall, top twig to ground, though the survey was flown before leaf-out. "
                 "Below: the share of spots that see the dome in four test areas, with solid trees and with trees removed. "
                 "Neither end is a firm limit, and nobody has checked on the ground.", 12, 15)
        bx, bw = e + 118, 6.8 * IN - 150
        for i, (s, lo, hi) in enumerate(TREES):
            yy = y - 12 - 19 * i
            c.setFillColor(ink); c.setFont("R", 12); c.drawString(e, yy - 4, s)
            c.setStrokeColor(HexColor("#dddddd")); c.setLineWidth(1); c.line(bx, yy, bx + bw, yy)
            c.setStrokeColor(HexColor("#fe9929")); c.setLineWidth(7); c.line(bx + bw * lo / 100, yy, bx + bw * hi / 100, yy)
            c.setFillColor(ink); c.setFont("R", 11)
            c.drawRightString(bx + bw * lo / 100 - 4, yy - 4, f"{lo}%"); c.drawString(bx + bw * hi / 100 + 4, yy - 4, f"{hi}%")
        y = para(c, e, y - 12 - 19 * len(TREES) - 6, 6.8 * IN, "Buildings and trees may have changed since April 2024. A colored spot is "
                 "not a promise of a view, or of a safe or public place to stand.", 12, 15)
    ft = 1320 * k
    sx, sy = e, y - 12
    c.setStrokeColor(ink); c.setLineWidth(2); c.line(sx, sy, sx + 2 * ft, sy)
    for i in range(3):
        c.line(sx + i * ft, sy - 5, sx + i * ft, sy + 5)
    c.setFillColor(ink); c.setFont("R", 11.5)
    for i, s in enumerate(("0", "¼ mile", "½ mile")):
        c.drawCentredString(sx + i * ft, sy - 19, s)
    c.setFont("R", 10); c.setFillColor(HexColor("#555555"))
    c.drawString(MX, .72 * IN, "Elevation: U.S. Geological Survey 3D Elevation Program, Dane County 2024" + (
                 ", via WisconsinView and the Wisconsin State Cartographer's Office" if trees is None else "") + ". Analysis: Capitol Views, " + ("atlas-v2-landmark-16." if trees is None else "chance-of-a-view experiment." if mode in ("chance", "shaky") else "see-through-tree experiment."))
    c.drawString(MX, .52 * IN, "Streets, water, parks and buildings: © OpenStreetMap contributors, Overture Maps Foundation; some buildings from Microsoft "
                 "(openstreetmap.org/copyright). Available under the Open Database License.")
    c.save()
    return buf.getvalue()


def tree_legend(c, a, b, e, top, head, key):
    head(a, "Some clear view, even if every tree were solid")
    for i, (v, t) in enumerate([(B4, "Score 75 to 100: most of the dome, and it looks large"), (B3, "50 to 75"), (B2, "25 to 50"),
                                (B1, "Under 25: a sliver, or small")]):
        key(a, top - 32 - 27 * i, PAL[v], t)
    para(c, a, top - 32 - 27 * 4 - 4, 6.9 * IN,
         "The score is 60% how much of the dome shows and 40% how large it looks, from an eye 5¼ feet above the ground. "
         "Parts seen through branches count for less. Those weights are a choice, not a measurement.", 12, 15.5)
    head(b, "Depends on bare trees")
    key(b, top - 32, PAL[P3], "Score 50 or more, looking through branches")
    key(b, top - 59, PAL[P2], "25 to 50")
    key(b, top - 86, PAL[P1], "Under 25")
    key(b, top - 113, PAL[P0], "Lost behind trees, but nothing else is in the way")
    key(b, top - 146, PAL[PAPER], "Hidden by buildings or hills")
    key(b, top - 173, PAL[BLDG], "Building")
    key(b + 2.3 * IN, top - 173, PAL[WATER], "Water")
    para(c, b, top - 202, 6.9 * IN, "Lakes are tested as if you stood on the surface.", 12, 15)
    head(e, "How trees are handled")
    y = para(c, e, top - 24, 6.8 * IN,
             "Each tree is densest at the middle of its crown and thins toward the edge, following a bell curve. Looking past an edge "
             "costs little. Looking through the middle, or through several trees in a row, costs a lot. How dense a tree is comes from "
             "how many laser pulses got down through the bare crowns in April 2024.", 12, 15)
    return para(c, e, y - 6, 6.8 * IN,
                "This is a winter view. In summer, many of the purple places would probably close. The density is an estimate from pulses that came from above, while people look sideways. Evergreens are not "
                "told apart, and nobody has checked it on the ground. Buildings and trees may have changed since. A colored "
                "spot is not a promise of a view, or of a safe or public place to stand.", 12, 15)


def shaky_legend(c, a, b, e, top, head, key):
    head(a, "The answer holds")
    key(a, top - 32, PAL[B3], "Yes, in every mix of assumptions tried")
    key(a, top - 59, PAL[PAPER], "No, in every mix of assumptions tried")
    key(a, top - 92, PAL[BLDG], "Building")
    key(a + 2.3 * IN, top - 92, PAL[WATER], "Water")
    para(c, a, top - 122, 6.9 * IN, "Holding up here does not mean certain. Every mix shares the same survey, buildings and ground. "
         "Lakes are tested as if you stood on the surface.", 12, 15)
    head(b, "The answer depends on what we assume")
    key(b, top - 32, PAL[C3], "Leaning yes")
    key(b, top - 59, PAL[C1], "Leaning no")
    c.setFillColor(HexColor("#ffffff")); c.setStrokeColor(HexColor("#111111")); c.setLineWidth(1.4); c.circle(b + 17, top - 88, 9, fill=1)
    c.setFillColor(HexColor("#111111")); c.setFont("B", 11); c.drawCentredString(b + 17, top - 92, "1")
    c.setFont("R", 13.5); c.drawString(b + 44, top - 92, "Photo spot, in walking order; the small dot marks the place")
    para(c, b, top - 122, 6.9 * IN, "Photos will help most in the purple places. The predictions for each spot were written down first.", 12, 15)
    head(e, "What was changed")
    y = para(c, e, top - 24, 6.8 * IN,
             "Trees block sideways half as much, or three times as much. Poles, wires, trucks and bridges are all gone, or all solid. "
             "Seeing 1% of the dome is enough, or it takes 20%. The usual settings are in between, and \"yes\" means seen in at least half of "
             "the model's 32 versions of the city.", 12, 15)
    return para(c, e, y - 6, 6.8 * IN,
                "These ranges are judgement, not measured limits. Nobody has checked any of this on the ground. This is a winter view. "
                "Buildings and trees may have changed since April 2024. A marked spot is not a promise of a view, or of a safe or public "
                "place to stand.", 12, 15)


def photo_marks(c, spots, pt, frame):
    """A dot at each spot, and its number in a ring nearby, clear of the other dots and rings."""
    f = Transformer.from_crs(4326, 7599, always_xy=True)
    dots = [pt(*f.transform(float(r["lon"]), float(r["lat"]))) for r in spots]
    rings = []
    for (x, y), r in zip(dots, spots):
        tries = [(x + d * math.cos(t), y + d * math.sin(t)) for d in (17, 24, 32, 42) for t in np.arange(16) * math.pi / 8]
        tries = [p for p in tries if frame[0] + 11 < p[0] < frame[2] - 11 and frame[1] + 11 < p[1] < frame[3] - 11]
        gap = lambda p: min([math.dist(p, q) - 22 for q in rings] + [math.dist(p, q) - 14 for q in dots])
        p = next((p for p in tries if gap(p) > 0), max(tries, key=gap))
        rings.append(p)
    c.setStrokeColor(HexColor("#111111"))
    for (x, y), (u, v) in zip(dots, rings):
        c.setLineWidth(1.2); c.line(x, y, u, v)
    for (x, y), (u, v), r in zip(dots, rings, spots):
        c.setFillColor(HexColor("#111111")); c.setStrokeColor(HexColor("#ffffff")); c.setLineWidth(1); c.circle(x, y, 3.2, fill=1)
        c.setFillColor(HexColor("#ffffff")); c.setStrokeColor(HexColor("#111111")); c.setLineWidth(1.4); c.circle(u, v, 9, fill=1)
        c.setFillColor(HexColor("#111111")); c.setFont("B", 11); c.drawCentredString(u, v - 4, str(r["spot"]))


def chance_legend(c, a, b, e, top, head, key):
    head(a, "Seen in at least 95% of the model's versions")
    for i, (v, t) in enumerate([(B4, "Score 75 to 100: most of the dome, and it looks large"), (B3, "50 to 75"), (B2, "25 to 50"),
                                (B1, "Under 25: a sliver, or small")]):
        key(a, top - 32 - 27 * i, PAL[v], t)
    para(c, a, top - 32 - 27 * 4 - 4, 6.9 * IN,
         "The score is 60% how much of the dome shows and 40% how large it looks, from an eye 5¼ feet above the ground. "
         "Parts seen through branches count for less. Those weights are a choice, not a measurement.", 12, 15.5)
    head(b, "Seen in some of the model's versions")
    key(b, top - 32, PAL[C3], "70 to 95%")
    key(b, top - 59, PAL[C2], "40 to 70%")
    key(b, top - 86, PAL[C1], "10 to 40%")
    key(b, top - 119, PAL[PAPER], "Under 10%")
    key(b, top - 146, PAL[BLDG], "Building")
    key(b + 2.3 * IN, top - 146, PAL[WATER], "Water")
    para(c, b, top - 176, 6.9 * IN, "Seen means at least 5% of the dome gets through. That may be only a glimpse, or too little to notice. Lakes are tested as if you stood on the surface.", 12, 15)
    head(e, "Where the chances come from")
    y = para(c, e, top - 24, 6.8 * IN,
             "Each spot was tested in 32 possible versions of the city. Buildings stay solid. Bare trees are densest in the middle, and a "
             "little thicker or thinner each time. For poles, wires, trucks and bridges, the odds come from how often laser pulses hit them "
             "in April 2024. Those pulses came from above, but people look sideways, so this is an assumption. Where no pulse reached, the "
             "map uses a guess for that kind of object.", 12, 15)
    return para(c, e, y - 6, 6.8 * IN,
                "These percentages are the model's, not real-world odds. Nobody has checked them on the ground, and other reasonable "
                "assumptions would change the colored area. This is a winter view; expect fewer views in summer. Buildings and trees may "
                "have changed. A colored spot is not a promise of a view, or of a safe or public place to stand.", 12, 15)


def regions(cov):
    """Outline of the calculated windows (slivers between abutting windows closed)."""
    return unary_union([box(*r["bounds"]) for r in cov["regions"]]).buffer(6, join_style=2).buffer(-6, join_style=2)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--site", type=Path, help="the unzipped release; only sample 1 needs it")
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--preview", type=Path)
    ap.add_argument("--views", type=Path)
    ap.add_argument("--chance", type=Path)
    ap.add_argument("--result", type=Path, help="a folder in results/: redraw a saved result")
    ap.add_argument("--palette", help="a name in config/palettes.toml")
    ap.add_argument("--shaky", type=Path, help="shaky_4.npz from src/shaky.py")
    ap.add_argument("--spots", type=Path, help="walk.csv from src/photo_spots.py, drawn on top")
    a = ap.parse_args()
    layer = a.shaky or a.chance or a.views or a.result
    if not layer and not a.site:
        ap.error("give a result to draw, or --site for sample 1")
    views = None
    if a.result:
        import results
        views = results.load(a.result)
        a.shaky, a.chance = ("kind" in views) and a.result, ("chance" in views) and a.result
    elif layer:
        views = dict(np.load(layer))
        if a.chance:
            views["hole"] = views["inside"] | views["capitol"]
    if a.palette:
        use_palette(a.palette)
    spots = list(csv.DictReader(open(a.spots))) if a.spots else ()
    for n, f in (("R", "Regular"), ("B", "Bold"), ("I", "Italic")):
        pdfmetrics.registerFont(TTFont(n, f"/usr/share/fonts/truetype/liberation/LiberationSans-{f}.ttf"))
    base = {n: load(a.base, n) for n in ("roads", "water", "buildings", "landuse")}
    coverage = None if layer else regions(json.loads((a.site / "data/landmark-coverage.json").read_text()))
    png = io.BytesIO()
    raster(a.site, base, views).save(png, "PNG", optimize=True)
    img = img2pdf.convert(png.getvalue(), layout_fun=lambda w, h, dpi: (MS, MS, MS, MS))
    page = pypdf.PageObject.create_blank_page(width=PW, height=PH)
    page.merge_transformed_page(pypdf.PdfReader(io.BytesIO(img)).pages[0], pypdf.Transformation().translate(MX, MY))
    page.merge_page(pypdf.PdfReader(io.BytesIO(overlay(base, coverage, layer, "shaky" if a.shaky else "chance" if a.chance else "trees", spots))).pages[0])
    w = pypdf.PdfWriter(); w.add_page(page); w.add_metadata({"/Title": "Where can you see the Capitol dome? (sample)"})
    w.write(a.out)
    print(a.out, a.out.stat().st_size)
    if a.preview:
        import pypdfium2
        pypdfium2.PdfDocument(a.out)[0].render(scale=100 / 72).to_pil().save(a.preview)


if __name__ == "__main__":
    main()
