"""Three-ink screenprint separations of the downtown chance map, drawn from saved results.

    python src/screenprint.py --result results/central-chance-2 --base results/base-central-1 --fonts <dir> --out <dir>
    python src/screenprint.py --result results/central-chance-2 --base results/base-central-1 --wordless --out <dir>

Each ink's layer is finished first, with everything blocked or drawn in it, and only then turned into dots.

Writes separations.pdf (one film per ink, full size, 600 dpi, 100% black in CMYK where the ink goes), for the small print tones.pdf (the same
layers before the dots, as tones of that black), proof.png (the inks laid over each other),
layers.png and, with --mat, mockup.png (the sheet in a mat). Fonts: Barlow Condensed (OFL) Bold, SemiBold, Medium, MediumItalic from google/fonts.

Orange: nearly certain view; bigger dots for a better view, solid where the score is 75 or more. Purple: seen in 10 to 95% of the model's
versions, bigger dots for more of them; from 70% a light orange prints under it. Black: everything that holds the picture together.
"""
import argparse, io, math, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Transformer
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from scipy import ndimage as ndi
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parent))
import poster as P
import results

IN, DPI, LPI = 72.0, 600, 30
EDGE = 1.0                                                     # inches of film outside the trimmed 24 x 30 sheet, for marks
FW, FH = P.PW / IN + 2 * EDGE, P.PH / IN + 2 * EDGE
INKS = {"orange": ("#f5821f", 52.5), "purple": ("#5e2a84", 22.5), "black": ("#1d1a1c", None)}
PAPER = "#f7f2e6"
MX, MY, MS, PW, PH = P.MX, P.MY, P.MS, P.PW, P.PH
TOP = MY - .5 * IN
COLS = (MX, MX + 7.6 * IN, MX + 15.2 * IN)
RAMP = (6.6 * IN, 30)                                          # legend bars, points


def tones(p, score):
    """Ink coverage, 0 to 1, for a chance and a score."""
    orange = np.where(p >= .95, .18 + .82 * np.clip(score / 75, 0, 1) ** 1.3, np.where(p >= .7, .22, 0))
    purple = np.where((p >= .1) & (p < .95), .12 + .68 * (p - .1) / .85, 0)
    return orange.astype(np.float32), purple.astype(np.float32)


def map_tones(z, m, blur=1.0):
    """Both colour inks over the map square, m x m values."""
    f = Transformer.from_crs(7599, 6345, always_xy=True)
    step = (P.X1 - P.X0) / m
    xs = P.X0 + (np.arange(m) + .5) * step
    r, c = np.empty((m, m), np.int32), np.empty((m, m), np.int32)
    for i in range(m):
        ux, uy = f.transform(xs, np.full(m, P.Y1 - (i + .5) * step))
        r[i], c[i] = np.floor((z["origin"][1] - uy) / z["step"]), np.floor((ux - z["origin"][0]) / z["step"])
    near = ndi.distance_transform_edt(z["hole"][r, c], return_distances=True, return_indices=True)
    under = near[0] <= 2                                       # run a little under the black, so a small shift leaves no white gap
    at = tuple(near[1])
    for t in tones(np.nan_to_num(z["chance"]), np.nan_to_num(z["score"])):
        v = np.where(under, t[r, c][at], 0)
        g = ndi.gaussian_filter(v, blur)
        yield np.where(v >= .999, 1, g) * (g > .04)


def sheet_tones(z, q=4):
    """Both colour inks over the whole film, one value per q x q dots."""
    n = lambda inches: round(inches * DPI / q)
    out = [np.zeros((n(FH), n(FW)), np.float32) for _ in range(2)]
    m = n(MS / IN)
    y0, x0 = n(EDGE + (PH - MY - MS) / IN), n(EDGE + MX / IN)
    for o, v in zip(out, map_tones(z, m)):
        o[y0:y0 + m, x0:x0 + m] = v
    w, h = n(RAMP[0] / IN), n(RAMP[1] / IN)
    u = (np.arange(w) + .5) / w
    for x, (p, s) in ((COLS[0], (np.ones(w), 100 * u)), (COLS[1], (.1 + .8499 * u, np.zeros(w)))):
        a, b = n(EDGE + (PH - TOP + 24) / IN), n(EDGE + x / IN)
        for o, t in zip(out, tones(p, s)):
            o[a:a + h, b:b + w] = t
    s = n(.34)                                                 # control patches outside the trim: solid, half, and both inks together
    for i, (a, b) in enumerate(((1, 0), (.5, 0), (0, 1), (0, .5), (1, 1), (.5, .5))):
        y, x = n(FH - .62), n(EDGE + 1 + .42 * i)
        out[0][y:y + s, x:x + s], out[1][y:y + s, x:x + s] = a, b
    return out


def finish(tone, gaps, line, q=4):
    """One ink's finished layer at 600 dpi, 0 (no ink) to 255 (solid): the tones, less what is blocked, plus what is drawn solid."""
    v = np.repeat(np.repeat((tone.clip(0, 1) * 255).round().astype(np.uint8), q, 0), q, 1)
    h, w = v.shape
    v[gaps[:h, :w]] = 0
    v[line[:h, :w]] = 255
    return v


def dots(layer, angle, lpi=LPI, whole=False):
    """The halftone of a finished layer: True where ink goes. Solid stays solid, blank stays blank, and the rest becomes round dots.
    whole: each dot takes the tone at its own centre, so no edge cuts through a dot; otherwise edges in the layer stay sharp."""
    g = (np.arange(256) + .5) / 256 * 2 * math.pi
    level = np.quantile(np.cos(g)[:, None] + np.cos(g), 1 - np.linspace(0, 1, 256)).astype(np.float32)
    k, a = 2 * math.pi * lpi / DPI, math.radians(angle)
    H, W = layer.shape
    out = np.zeros((H, W), bool)
    x = np.arange(W, dtype=np.float32)
    def rows(r0):
        r1 = min(r0 + 600, H)
        y = np.arange(r0, r1, dtype=np.float32)[:, None]
        own = t = layer[r0:r1]
        if whole:
            u, w = (np.round(k / 2 / math.pi * e) * 2 * math.pi / k for e in (math.cos(a) * x + math.sin(a) * y, math.cos(a) * y - math.sin(a) * x))
            cx, cy = (e.round().astype(np.int32) for e in (math.cos(a) * u - math.sin(a) * w, math.sin(a) * u + math.cos(a) * w))
            t = layer[cy.clip(0, H - 1), cx.clip(0, W - 1)]
            t = np.where(t == 255, own, t)                     # a dot centred on solid line work must not swell past its edge
        v = np.cos(k * (math.cos(a) * x + math.sin(a) * y)) + np.cos(k * (math.cos(a) * y - math.sin(a) * x))
        out[r0:r1] = (own == 255) | (t > 0) & (v >= level[t])
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(rows, range(0, H, 600)))
    return out


def marks(c, name, i, size=None):
    """Registration targets, trim marks and the film's label, in film coordinates. size: a wordless sheet's film, in inches;
    its films are told apart by one, two or three pips."""
    W, H, e = (size or FW) * IN, (size or FH) * IN, (RIM if size else EDGE) * IN
    f = .5 if size else 1                                      # smaller marks on the small film
    c.setStrokeColor(HexColor("#000000")); c.setFillColor(HexColor("#000000")); c.setLineWidth(.6)
    for x, y in ((W / 2, e / 2), (W / 2, H - e / 2), (e / 2, H / 2), (W - e / 2, H / 2)):
        c.circle(x, y, 9 * f); c.circle(x, y, 4.5 * f)
        c.line(x - 17 * f, y, x + 17 * f, y); c.line(x, y - 17 * f, x, y + 17 * f)
    for x, sx in ((e, -1), (W - e, 1)):
        for y, sy in ((e, -1), (H - e, 1)):
            c.line(x + sx * 9 * f, y, x + sx * 42 * f, y); c.line(x, y + sy * 9 * f, x, y + sy * 42 * f)
    if size:
        for n in range(i + 1):
            c.circle(e + 60 + 60 * i + 12 * n, e / 2, 4, stroke=0, fill=1)
        return
    c.setFont("M", 12)
    angle = INKS[name][1]
    c.drawString(e + 290 + i * 205, 30, f"{i + 1}  {name.upper()}" + (f"  {LPI} lines/in, {angle}°" if angle else "  line work"))


def labels(c, base, pt, k):
    """Every name on the map. Goes through P.halo, so the same call can draw the letters or the gap around them."""
    from shapely.geometry import Point
    cx, cy = pt(P.TX, P.TY)
    frame = box(MX + 3, MY + 3, MX + MS - 3, MY + MS - 3)
    taken = [Point(cx, cy).buffer(40), box(cx - 66, cy - 60, cx + 66, cy - 32)]
    def place(x, y, s, font, fs, tries):
        w = pdfmetrics.stringWidth(s, font, fs) / 2 + 4
        for dx, dy in tries:
            b = box(x + dx - w, y + dy - fs * .6, x + dx + w, y + dy + fs * .6)
            if frame.contains(b) and not any(b.intersects(t) for t in taken):
                P.halo(c, x + dx, y + dy, s, font, fs, "#000000"); taken.append(b)
                return True
    lake = {}
    for r in base["water"]:
        if P.nm(r) in ("Lake Mendota", "Lake Monona", "Monona Bay", "Lake Wingra"):
            for p in P.polys(r["g"]):
                if P.nm(r) not in lake or p.area > lake[P.nm(r)].area:
                    lake[P.nm(r)] = p
    nudge = [(0, dy) for dy in (0, 14, -14, 28, -28, 42, -42)]
    for s, p in lake.items():
        q = p.centroid if p.centroid.within(p) else p.representative_point()
        place(*pt(q.x, q.y), s, "I", 38 if p.area > 8e6 else 17, nudge)
    P.street_labels(c, [r for r in base["roads"] if r["class"] in ("motorway", "trunk", "primary", "secondary", "tertiary", "residential", "pedestrian")],
                    pt, apart=2, taken=taken)
    for r in sorted((r for r in base["landuse"] if r["class"] == "park" and P.nm(r) and r["g"].area > 60000), key=lambda r: -r["g"].area)[:26]:
        q = r["g"].centroid if r["g"].centroid.within(r["g"]) else r["g"].representative_point()
        place(*pt(q.x, q.y), P.nm(r), "I", 12.5, nudge)
    for mi, s in ((.25, "¼ mile"), (.5, "½ mile"), (1, "1 mile")):
        for a in range(200, 560, 4):
            if place(cx + mi * 5280 * k * math.cos(math.radians(a)), cy + mi * 5280 * k * math.sin(math.radians(a)), s, "I", 13, ((0, 0),)):
                break


def black(base, out, gaps):
    """The line plate, and the same-sized page of gaps to leave in the colours behind the names."""
    c = canvas.Canvas(str(out), pagesize=(FW * IN, FH * IN))
    marks(c, "black", 2)
    c.translate(EDGE * IN, EDGE * IN)
    ink, white = HexColor("#000000"), HexColor("#ffffff")
    k = MS / (P.X1 - P.X0)
    pt = lambda x, y: (MX + (x - P.X0) * k, MY + (y - P.Y0) * k)
    def shape(g, **how):
        q = c.beginPath()
        for p in P.polys(g):
            for ring in (p.exterior, *p.interiors):
                v = [pt(*u[:2]) for u in ring.coords]
                q.moveTo(*v[0]); [q.lineTo(*u) for u in v[1:]]; q.close()
        c.drawPath(q, **how)
    c.saveState()
    q = c.beginPath(); q.rect(MX, MY, MS, MS); c.clipPath(q, stroke=0)
    c.setStrokeColor(ink); c.setFillColor(ink)
    import shapely
    sea = shapely.unary_union([r["g"] for r in base["water"] if r["class"] in ("lake", "lagoon", "river", "bay", "pond")])
    area = box(P.X0, P.Y0, P.X1, P.Y1)
    sea = sea.buffer(.5).union(area.buffer(600).difference(area.buffer(-.5)))     # lakes go on past the frame: no shore there
    shape(sea, stroke=1, fill=0)
    for d, w in ((22, .75), (50, .65), (86, .55), (132, .5)):  # shore lines, as on old lake charts
        c.setLineWidth(w); shape(sea.buffer(-d).simplify(2), stroke=1, fill=0)
    c.setLineWidth(.8); c.setDash(1.5, 5)
    cx, cy = pt(P.TX, P.TY)
    for mi in (.25, .5, 1):
        c.circle(cx, cy, mi * 5280 * k)
    c.setDash()
    c._code.append("0 w")
    for r in base["buildings"]:
        shape(r["g"], stroke=0, fill=1)
    calls, draw = [], P.halo
    def both(c, *a):
        calls.append(a); draw(c, *a)
    P.halo = both
    labels(c, base, pt, k)
    w = pdfmetrics.stringWidth("State Capitol", "B", 19)
    both(c, cx, cy - 46, "State Capitol", "B", 19, "#000000")
    P.halo = draw
    c.restoreState()
    c.setStrokeColor(ink); c.setFillColor(ink); c.setLineWidth(2.4); c.rect(MX, MY, MS, MS)
    title = "Where can you see the Capitol dome?"
    c.setFont("B", 60 * MS / pdfmetrics.stringWidth(title, "B", 60) * .93); c.drawString(MX - 3, PH - 1.72 * IN, title)
    c.setFont("R", 24); c.drawString(MX, PH - 2.55 * IN, "Central Madison, Wisconsin. A computer model from an April 2024 laser survey, not checked on the ground.")
    def head(x, s):
        c.setFont("B", 23); c.setFillColor(ink); c.drawString(x, TOP - 8, s)
    def bar(x, ticks):
        c.setLineWidth(1); c.rect(x, TOP - 24 - RAMP[1], RAMP[0], RAMP[1]); c.setFont("R", 15)
        for u, s in ticks:
            c.line(x + u * RAMP[0], TOP - 24 - RAMP[1], x + u * RAMP[0], TOP - 30 - RAMP[1])
            (c.drawString if u == 0 else c.drawRightString if u == 1 else c.drawCentredString)(x + u * RAMP[0], TOP - 44 - RAMP[1], s)
    head(COLS[0], "Orange: nearly certain"); bar(COLS[0], ((0, "a sliver, or small"), (.75, "most of it, and large"),))
    y = P.para(c, COLS[0], TOP - 100, 6.6 * IN, "Seen in at least 95% of the model’s versions of the city. Bigger dots mean a better view: 60% how much of the dome "
               "shows, 40% how large it looks. Those weights are a choice, not a measurement.", 15.5, 19, "#000000")
    head(COLS[1], "Purple: maybe"); bar(COLS[1], ((0, "10%"), ((.5 - .1) / .85, "50%"), ((.7 - .1) / .85, "70%"), (1, "95%")))
    P.para(c, COLS[1], TOP - 100, 6.6 * IN, "Seen in some versions: bare trees, poles and wires might or might not be in the way. From 70% up, a little orange prints "
           "underneath. Bare paper: under 10%. Solid black: buildings.", 15.5, 19, "#000000")
    head(COLS[2], "Before you trust it")
    y = P.para(c, COLS[2], TOP - 34, 6.7 * IN, "These are the model’s odds, not real-world odds. Seen can mean only a glimpse: 5% of the dome. This is a winter view; "
               "expect less in summer. Buildings and trees may have changed. Lakes are tested as if you stood on the water. Color is not a promise of a "
               "view, or of a safe or public place to stand.", 15.5, 19, "#000000")
    ft = 1320 * k; sy = y - 6
    c.setLineWidth(2); c.line(COLS[2], sy, COLS[2] + 2 * ft, sy); c.setFont("R", 14)
    for i, s in enumerate(("0", "¼ mile", "½ mile")):
        c.line(COLS[2] + i * ft, sy - 5, COLS[2] + i * ft, sy + 5)
        (c.drawCentredString if i else c.drawString)(COLS[2] + i * ft, sy - 20, s)
    c.setFont("R", 12)
    c.drawString(MX, .74 * IN, "Elevation: U.S. Geological Survey 3D Elevation Program, Dane County 2024. Analysis: Capitol Views, chance-of-a-view experiment. Screenprint prototype.")
    c.drawString(MX, .52 * IN, "Streets, water, parks and buildings: © OpenStreetMap contributors, Overture Maps Foundation; some buildings from Microsoft "
                 "(openstreetmap.org/copyright). Available under the Open Database License.")
    c.save()
    g = canvas.Canvas(str(gaps), pagesize=(FW * IN, FH * IN))
    g.translate(EDGE * IN, EDGE * IN); g.setStrokeColor(ink); g.setFillColor(ink); g.setLineJoin(1)
    for x, y, s, font, fs, _, *ang in calls:
        g.saveState(); g.translate(x, y); g.rotate(ang[0] if ang else 0); g.setFont(font, fs); g.setLineWidth(fs * .28)
        g.drawString(-pdfmetrics.stringWidth(s, font, fs) / 2, -fs * .35, s, mode=2); g.restoreState()
    g.save()


def film(pdf):
    """A one-page line drawing as 600 dpi True where ink goes."""
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["pdftoppm", "-r", str(DPI), "-mono", str(pdf), f"{d}/p"], check=True)
        return np.array(Image.open(next(Path(d).glob("p*")))) == 0


def shrink(a, n):
    """Share of ink in n x n dots."""
    h, w = a.shape[0] // n * n, a.shape[1] // n * n
    return a[:h, :w].reshape(h // n, n, w // n, n).mean((1, 3), dtype=np.float32)


def lay(plates, shift=None, paper=PAPER, n=2, m=2):
    """Transparent inks over paper: multiplied where dots overlap, then averaged down to DPI / n / m."""
    rgb = lambda s: np.array([int(s[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255
    im = None
    for name, a in plates.items():
        v = shrink(a, n)
        if shift and name in shift:
            v = np.roll(v, shift[name], (0, 1))
        layer = 1 - v[..., None] * (1 - rgb(INKS[name][0]))
        im = layer if im is None else im * layer
    im = im * rgb(paper)
    h, w = im.shape[0] // m * m, im.shape[1] // m * m
    return im[:h, :w].reshape(h // m, m, w // m, m, 3).mean((1, 3))


def picture(a):
    return Image.fromarray((a.clip(0, 1) * 255 + .5).astype(np.uint8))


def mockup(plates, out, board=3.2, shift=((3, -2), (-2, 2))):
    """The untrimmed sheet under a mat. The colours are moved about a hundredth of an inch, as a hand-pulled print would be."""
    im = lay(plates, dict(zip(("orange", "purple"), shift)))
    d = DPI // 4
    rng = np.random.default_rng(4)
    grain = ndi.gaussian_filter(rng.standard_normal(im.shape[:2]).astype(np.float32), 1.2)
    im *= (1 + .012 * grain / grain.std())[..., None]
    lip, board, wall = int(.16 * d), int(board * d), int(board / 2 * d)
    cut = int(.12 * d)
    im = im[cut:-cut, cut:-cut]
    h, w = im.shape[:2]
    y, x = np.arange(h)[:, None], np.arange(w)[None]
    im *= (1 - .30 * np.exp(-y / 16) + 0 * x)[..., None] * (1 - .22 * np.exp(-x / 16) + 0 * y)[..., None]     # the mat's shadow
    o = lip + board + wall
    full = np.ones((h + 2 * o, w + 2 * o, 3), np.float32) * np.array([.80, .79, .775], np.float32)
    H, W = full.shape[:2]
    shade = np.zeros((H, W), np.float32); shade[wall + 26:H - wall + 26, wall + 14:W - wall + 14] = 1
    full *= (1 - .42 * ndi.gaussian_filter(shade, 22))[..., None]
    tooth = ndi.gaussian_filter(rng.standard_normal((H - 2 * wall, W - 2 * wall)).astype(np.float32), 1.5)
    full[wall:H - wall, wall:W - wall] = np.array([.955, .948, .93]) * (1 + .006 * tooth / tooth.std())[..., None]
    a = wall + board
    Y, X = np.mgrid[0:h + 2 * lip, 0:w + 2 * lip]
    side = np.argmin(np.stack([Y, X, h + 2 * lip - 1 - Y, w + 2 * lip - 1 - X]), 0)
    full[a:a + h + 2 * lip, a:a + w + 2 * lip] = np.array([.80, .86, .99, .97], np.float32)[side][..., None]   # the bevel
    full[o:o + h, o:o + w] = im
    picture(full).resize((W // 2, H // 2), Image.LANCZOS).save(out)


# The wordless print: a 12 inch square sheet, a few big dots to the inch, and buildings merged into blocks.
SMALL, IMAGE, CHUNK = 12.0, 10.0, 8
RIM = .375                                                     # film outside the sheet: 12.75 inches in all, which a 13 inch wide printer can fill


#        lines, centre of the name as a share of the map from its lower left corner, type size
LAKES = ((("Lake Mendota",), (.215, .905), 27), (("Lake Monona",), (.79, .33), 27), (("Lake", "Wingra"), (.074, .084), 17))


def lake_names(c, gap=False):
    """The three lakes, slightly letterspaced, over a stroke that blocks every ink. gap: draw the blocked shape alone, solid."""
    o, k = (RIM + (SMALL - IMAGE) / 2) * IN, IMAGE * IN
    c.setLineJoin(1); c.setFillColor(HexColor("#000000"))
    for words, (u, v), fs in LAKES:
        space, lead = fs * .07, fs * 1.08
        for stroke in (True,) if gap else (True, False):       # all the strokes of a name before its letters
            for i, word in enumerate(words):
                w = pdfmetrics.stringWidth(word, "L", fs) + space * (len(word) - 1)
                c.setFont("L", fs); c.setLineWidth(fs * .46); c.setStrokeColor(HexColor("#000000" if gap else "#ffffff"))
                c.drawString(o + u * k - w / 2, o + v * k + ((len(words) - 1) / 2 - i) * lead - fs * .33, word,
                             mode=(2 if gap else 1) if stroke else 0, charSpace=space)


# The city's name over Lake Monona: centre as a share of the map, width in points, tilt in degrees.
CITY = ("Madison", (.79, .33), 128, 0)
#         ducks on Lake Wingra: middle of the waterline as a share of the map, length in points, facing right?
DUCKS = (((.070, .059), 48, True), ((.028, .018), 24, True), ((.130, .020), 32, False))


def city(c, gap=False):
    """The city's name, in black over a stroke that blocks every ink."""
    word, (u, v), width, tilt = CITY
    o, k = (RIM + (SMALL - IMAGE) / 2) * IN, IMAGE * IN
    fs = 100 * width / pdfmetrics.stringWidth(word, "C", 100)
    space = fs * .07                                           # slightly letterspaced
    width += space * (len(word) - 1)
    c.saveState(); c.translate(o + u * k, o + v * k); c.rotate(tilt); c.setFont("C", fs); c.setLineJoin(1); c.setLineWidth(fs * .46)
    c.setFillColor(HexColor("#000000")); c.setStrokeColor(HexColor("#000000" if gap else "#ffffff"))
    c.drawString(-width / 2, -fs * .3, word, mode=2 if gap else 1, charSpace=space)
    if not gap:
        c.drawString(-width / 2, -fs * .3, word, charSpace=space)
    c.restoreState()


def ducks(c, part):
    """Mallards in three inks. part: black, orange (bills), purple (the wing patch) or gap (what the map's own dots keep clear of)."""
    o, k = (RIM + (SMALL - IMAGE) / 2) * IN, IMAGE * IN
    black, white = HexColor("#000000"), HexColor("#ffffff")
    def path(start, *curves):
        q = c.beginPath(); q.moveTo(*start)
        for v in curves:
            q.curveTo(*v) if len(v) == 6 else q.lineTo(*v)
        return q
    for (u, v), size, right in DUCKS:
        c.saveState(); c.translate(o + u * k, o + v * k); c.scale((1 if right else -1) * size / 110, size / 110); c.translate(-55, 0)
        c.setLineJoin(1); c.setLineCap(1); c.setFillColor(black); c.setStrokeColor(black)
        body = path((0, 37), (10, 27, 20, 27, 31, 30), (44, 34, 55, 33, 62, 32), (67, 38, 66, 44, 65, 50), (61, 66, 72, 76, 83, 73), (92, 71, 96, 63, 94, 57),
                    (93, 51, 87, 48, 84, 44), (86, 36, 95, 30, 93, 17), (91, 5, 80, 0, 68, 0), (26, 0), (10, 0, 6, 18, 0, 37))
        bill = path((93, 62), (99, 60, 107, 58, 112, 55), (112, 49, 101, 49, 92, 52), (93, 62))
        patch = path((27, 17), (33, 13, 40, 11, 48, 11), (50, 15, 49, 18, 47, 20), (40, 19, 33, 20, 27, 17))
        water = ((-4, -9, 40, -9), (52, -9, 104, -9), (18, -18, 78, -18))
        if part == "gap":
            c.setLineWidth(22); c.drawPath(body, stroke=1, fill=1); c.drawPath(bill, stroke=1, fill=1)
            for w in water:
                c.line(*w)
        elif part == "orange":
            c.drawPath(bill, stroke=0, fill=1)
        elif part == "purple":
            c.setLineWidth(1.5); c.drawPath(patch, stroke=1, fill=1)
        else:
            c.setLineWidth(22); c.setStrokeColor(white); c.setFillColor(white); c.drawPath(body, stroke=1, fill=1)
            c.setFillColor(black); c.drawPath(body, stroke=0, fill=1)
            c.setLineWidth(4.5); c.setLineCap(0); c.line(60, 45, 88, 43)                     # the white neck ring
            c.setLineCap(1); c.setLineWidth(3.4)
            c.drawPath(path((20, 20), (30, 6, 52, 4, 66, 20)), stroke=1, fill=0)             # the folded wing
            c.setFillColor(white); c.drawPath(patch, stroke=0, fill=1); c.circle(83, 62, 3.2, stroke=0, fill=1)
            c.setStrokeColor(black); c.setLineWidth(3.6)
            for w in water:
                c.line(*w)
        c.restoreState()


# The sailboat on Lake Monona: middle of the waterline as a share of the map, height in points, lean in degrees.
BOAT = ((.80, .27), 68, -7)


def sailboat(c, part, height=None):
    """A small sloop in the same manner as the ducks: black hull and mainsail, purple jib. part: as for ducks."""
    (u, v), size, lean = BOAT
    o, k, size = (RIM + (SMALL - IMAGE) / 2) * IN, IMAGE * IN, height or size
    black, white = HexColor("#000000"), HexColor("#ffffff")
    def path(start, *curves):
        q = c.beginPath(); q.moveTo(*start)
        for w in curves:
            q.curveTo(*w) if len(w) == 6 else q.lineTo(*w)
        q.close()
        return q
    c.saveState(); c.translate(o + u * k, o + v * k); c.scale(size / 120, size / 120)
    c.setLineJoin(1); c.setLineCap(1); c.setFillColor(black); c.setStrokeColor(black)
    water = ((-58, -9, -8, -9), (4, -9, 60, -9), (-34, -18, 32, -18))
    hull = path((-46, 17), (-20, 13, 20, 13, 50, 19), (44, 8, 36, 0, 26, 0), (-30, 0), (-38, 0, -44, 8, -46, 17))
    main = path((-3, 24), (-3, 112), (-12, 78, -26, 46, -44, 25), (-30, 22, -16, 22, -3, 24))
    jib = path((4, 25), (4, 100), (12, 72, 26, 46, 44, 27), (30, 23, 16, 23, 4, 25))
    flag = path((0, 120), (10, 121, 14, 116, 24, 117), (16, 113, 10, 111, 0, 111))
    parts = (hull, main, jib, flag)
    def leaning(f):
        c.saveState(); c.rotate(lean); f(); c.restoreState()
    if part in ("gap", "black"):
        ink = black if part == "gap" else white
        c.setStrokeColor(ink); c.setFillColor(ink); c.setLineWidth(20)
        leaning(lambda: [c.drawPath(q, stroke=1, fill=1) for q in parts])
        for w in water:
            c.line(*w)
    if part == "black":
        c.setStrokeColor(black); c.setFillColor(black); c.setLineWidth(3.2)
        leaning(lambda: [c.drawPath(hull, stroke=0, fill=1), c.drawPath(main, stroke=0, fill=1), c.drawPath(flag, stroke=0, fill=1), c.line(0, 14, 0, 120)])
        c.setLineWidth(3.6)
        for w in water:
            c.line(*w)
    elif part == "purple":
        leaning(lambda: c.drawPath(jib, stroke=0, fill=1))
    c.restoreState()


def blocks(base, out, names=False, title=False, birds=False, boat=None):
    """The black plate: blocks of buildings, one shore line, the frame, and the lakes' names if wanted."""
    import shapely
    size = SMALL + 2 * RIM
    c = canvas.Canvas(str(out), pagesize=(size * IN, size * IN))
    marks(c, "black", 2, size)
    o, k = (RIM + (SMALL - IMAGE) / 2) * IN, IMAGE * IN / (P.X1 - P.X0)
    def shape(g, **how):
        q = c.beginPath()
        for p in P.polys(g):
            for ring in (p.exterior, *p.interiors):
                v = [(o + (x - P.X0) * k, o + (y - P.Y0) * k) for x, y in ring.coords]
                q.moveTo(*v[0]); [q.lineTo(*u) for u in v[1:]]; q.close()
        c.drawPath(q, **how)
    c.saveState()
    q = c.beginPath(); q.rect(o, o, IMAGE * IN, IMAGE * IN); c.clipPath(q, stroke=0)
    area = box(P.X0, P.Y0, P.X1, P.Y1)
    sea = shapely.unary_union([r["g"] for r in base["water"] if r["class"] in ("lake", "lagoon", "river", "bay") and r["g"].area > 2e5])
    sea = sea.buffer(8).buffer(-8).union(area.buffer(600).difference(area.buffer(-.5)))
    c.setLineWidth(2.8); c.setLineJoin(1); shape(sea.simplify(12), stroke=1, fill=0)
    tip = shapely.Point(P.TX, P.TY)
    dome = [r["g"] for r in base["buildings"] if r["g"].contains(tip)]
    rest = shapely.unary_union([r["g"] for r in base["buildings"] if not r["g"].contains(tip)])
    rest = rest.buffer(24, join_style=2).buffer(-40, join_style=2).buffer(18, join_style=2)
    c.setLineWidth(0)
    shape(shapely.MultiPolygon([p for p in P.polys(rest) if p.area > 7000]).simplify(9), stroke=0, fill=1)
    for g in dome:
        shape(g.buffer(6, join_style=2), stroke=0, fill=1)
    if names:
        lake_names(c)
    if title:
        city(c)
    if birds:
        ducks(c, "black")
    if boat:
        sailboat(c, "black", boat)
    c.restoreState()
    c.setLineWidth(3); c.rect(o, o, IMAGE * IN, IMAGE * IN)
    c.save()


def behind_capitol(base, shape):
    """Solid orange under the Capitol and the untested gap around it. A design choice, not a result."""
    import shapely
    tip = shapely.Point(P.TX, P.TY)
    g = shapely.unary_union([r["g"] for r in base["buildings"] if r["g"].contains(tip)]).convex_hull.buffer(100)
    o, k = (RIM + (SMALL - IMAGE) / 2) * DPI, IMAGE * DPI / (P.X1 - P.X0)
    from PIL import ImageDraw
    m = Image.new("1", shape[::-1])
    ImageDraw.Draw(m).polygon([(o + (x - P.X0) * k, o + (P.Y1 - y) * k) for x, y in g.exterior.coords], fill=1)
    return np.array(m)


def small(a, base, z, q=4):
    size = SMALL + 2 * RIM
    n = lambda inches: round(inches * DPI / q)
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        if a.lakes:
            pdfmetrics.registerFont(TTFont("L", a.lakes))
        if a.city:
            pdfmetrics.registerFont(TTFont("C", a.city))
        blocks(base, d / "black.pdf", bool(a.lakes), bool(a.city), a.ducks, a.boat)
        c = canvas.Canvas(str(d / "gaps.pdf"), pagesize=(size * IN, size * IN))
        if a.lakes:
            lake_names(c, gap=True)
        if a.city:
            city(c, gap=True)
        if a.ducks:
            ducks(c, "gap")
        if a.boat:
            sailboat(c, "gap", a.boat)
        c.showPage(); c.save()
        for i, name in enumerate(("orange", "purple")):
            c = canvas.Canvas(str(d / f"{name}.pdf"), pagesize=(size * IN, size * IN)); marks(c, name, i, size)
            if a.ducks:
                ducks(c, name)
            if a.boat:
                sailboat(c, name, a.boat)
            c.save()
        mo, mp, line, gaps = (film(d / f"{name}.pdf") for name in ("orange", "purple", "black", "gaps"))
    at, m = n(RIM + (SMALL - IMAGE) / 2), n(IMAGE)
    layers = {}
    for name, v, k in zip(("orange", "purple"), map_tones(z, m, DPI / q / a.lpi * .22), (mo, mp)):
        if name == "orange":                                   # keep the avenues whole: big dots would break them up
            v = ndi.grey_dilation(v, round(DPI / q / a.lpi * .45))
        t = np.zeros((n(size), n(size)), np.float32); t[at:at + m, at:at + m] = np.where(v < .1, 0, v)     # no stray pinpricks
        if name == "orange":
            t[behind_capitol(base, (n(size) * q,) * 2)[q // 2::q, q // 2::q]] = 1
        layers[name] = finish(t, gaps, k)
    layers["black"] = finish(np.zeros((n(size), n(size)), np.float32), gaps, line)
    return layers


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--result", type=Path, required=True); ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--fonts", type=Path); ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--wordless", action="store_true", help="the 12 inch square with no words and big dots")
    ap.add_argument("--lpi", type=float, default=CHUNK, help="rows of dots per inch, wordless only")
    ap.add_argument("--lakes", type=Path, help="wordless only: a font file to name the three lakes in")
    ap.add_argument("--city", type=Path, help="wordless only: a font file to write Madison in, small, over Lake Monona")
    ap.add_argument("--ducks", action="store_true", help="wordless only: ducks on Lake Wingra")
    ap.add_argument("--boat", type=float, nargs="?", const=BOAT[1], help="wordless only: a sailboat on Lake Monona; optionally its height in points")
    ap.add_argument("--mat", action="store_true", help="also draw mockup.png, the sheet in a mat")
    a = ap.parse_args()
    if not a.wordless and not a.fonts:
        ap.error("--fonts is needed for the lettering")
    a.out.mkdir(parents=True, exist_ok=True)
    if a.wordless:
        layers = small(a, {n: P.load(a.base, n) for n in ("water", "buildings")}, results.load(a.result))
    else:
        layers = large(a)
    save(layers, a)


def large(a):
    for n, f in (("B", "Bold"), ("R", "Medium"), ("I", "MediumItalic"), ("M", "SemiBold")):
        pdfmetrics.registerFont(TTFont(n, a.fonts / f"BarlowCondensed-{f}.ttf"))
    base = {n: P.load(a.base, n) for n in ("water", "roads", "buildings", "landuse")}
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        black(base, d / "black.pdf", d / "gaps.pdf")
        for i, n in enumerate(("orange", "purple")):
            c = canvas.Canvas(str(d / f"{n}.pdf"), pagesize=(FW * IN, FH * IN)); marks(c, n, i); c.save()
        with ThreadPoolExecutor(4) as ex:
            line, gaps, mo, mp = ex.map(film, [d / f"{n}.pdf" for n in ("black", "gaps", "orange", "purple")])
    layers = {n: finish(t, gaps, m) for n, t, m in zip(("orange", "purple"), sheet_tones(results.load(a.result)), (mo, mp))}
    layers["black"] = finish(np.zeros([v // 4 for v in layers["orange"].shape], np.float32), gaps, line)
    return layers


def films(pages, out, dpi=DPI):
    """Each page an image that prints in black ink alone: CMYK 0, 0, 0, 100. True/False pages are films; 0-255 pages are tones of that black."""
    import img2pdf
    import pikepdf
    data = []
    for v in pages:
        b = io.BytesIO()
        Image.fromarray(~v if v.dtype == bool else 255 - v).save(b, "TIFF", dpi=(dpi, dpi), **({"compression": "group4"} if v.dtype == bool else {}))
        data.append(b.getvalue())
    with pikepdf.open(io.BytesIO(img2pdf.convert(data))) as pdf:
        for page, v in zip(pdf.pages, pages):
            (key, im), = page.Resources.XObject.items()
            if v.dtype == bool:                                # a stencil: paint pure black through it, leave the rest of the page bare
                im.ImageMask = True
                del im["/ColorSpace"]
                page.contents_add(b"0 0 0 1 k", prepend=True)
            else:
                k = np.zeros((*v.shape, 4), np.uint8); k[..., 3] = v
                im.write(k.tobytes()); im.ColorSpace = pikepdf.Name.DeviceCMYK; im.BitsPerComponent = 8
                for extra in ("/Decode", "/DecodeParms"):
                    if extra in im:
                        del im[extra]
        pdf.save(out, compress_streams=True)


def save(layers, a):
    plates = {n: dots(v, INKS[n][1], a.lpi if a.wordless else LPI, a.wordless) if INKS[n][1] else v == 255 for n, v in layers.items()}
    if a.wordless:                                             # dots stop at the frame; the cut is under its black line
        o = round((RIM + (SMALL - IMAGE) / 2) * DPI)
        for n in ("orange", "purple"):
            inside = np.zeros_like(plates[n]); inside[o:-o, o:-o] = True
            plates[n] &= inside | (layers[n] == 255)
    for n, v in plates.items():
        print(n, f"covers {100 * v.mean():.0f}% of the film")
    films(list(plates.values()), a.out / "separations.pdf")
    if a.wordless:                                             # the layers before any dots, at half the resolution
        films([(shrink(v, 2) + .5).astype(np.uint8) for v in layers.values()], a.out / "tones.pdf", DPI // 2)
    full = picture(lay(plates)); full.save(a.out / "proof.png", dpi=(150, 150))
    if a.wordless:                                             # the finished sheet, trimmed
        o = round(RIM * DPI / 4)
        full.crop((o, o, o + round(SMALL * DPI / 4), o + round(SMALL * DPI / 4))).save(a.out / "print.png", dpi=(150, 150))
    w, h, g = 1000, round(1000 * full.height / full.width), 40
    four = Image.new("RGB", (4 * w + 5 * g, h + 2 * g), "#8d8a86")
    for i, im in enumerate([picture(lay({n: v})) for n, v in plates.items()] + [full]):
        four.paste(im.resize((w, h), Image.LANCZOS), (g + i * (w + g), g))
    four.save(a.out / "layers.png")
    if a.mat:
        mockup(plates, a.out / "mockup.png", *((2.2,) if a.wordless else ()))


if __name__ == "__main__":
    main()
