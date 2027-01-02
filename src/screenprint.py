"""Three-ink screenprint separations of the downtown chance map, drawn from saved results.

    python src/screenprint.py --result results/central-chance-2 --base results/base-central-1 --fonts <dir> --out <dir>

Writes separations.pdf (one film per ink, full size, 600 dpi, solid black where the ink goes), proof.png (the inks laid over each other),
layers.png and mockup.png (the sheet in a mat). Fonts: Barlow Condensed (OFL) Bold, SemiBold, Medium, MediumItalic from google/fonts.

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


def sheet_tones(z, q=4):
    """Both colour inks over the whole film, one value per q x q dots."""
    n = lambda inches: round(inches * DPI / q)
    out = [np.zeros((n(FH), n(FW)), np.float32) for _ in range(2)]
    m = n(MS / IN)
    f = Transformer.from_crs(7599, 6345, always_xy=True)
    step = (P.X1 - P.X0) / m
    xs = P.X0 + (np.arange(m) + .5) * step
    r, c = np.empty((m, m), np.int32), np.empty((m, m), np.int32)
    for i in range(m):
        ux, uy = f.transform(xs, np.full(m, P.Y1 - (i + .5) * step))
        r[i], c[i] = np.floor((z["origin"][1] - uy) / z["step"]), np.floor((ux - z["origin"][0]) / z["step"])
    hole = z["hole"][r, c]
    near = ndi.distance_transform_edt(hole, return_distances=True, return_indices=True)
    under = near[0] <= 2                                       # run a little under the black, so a small shift leaves no white gap
    at = tuple(near[1])
    y0, x0 = n(EDGE + (PH - MY - MS) / IN), n(EDGE + MX / IN)
    for o, t in zip(out, tones(np.nan_to_num(z["chance"]), np.nan_to_num(z["score"]))):
        v = np.where(under, t[r, c][at], 0)
        o[y0:y0 + m, x0:x0 + m] = np.where(v >= .999, 1, ndi.gaussian_filter(v, 1.0)) * (ndi.gaussian_filter(v, 1.0) > .04)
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


def dots(tone, angle, q=4, lpi=LPI):
    """Round halftone dots at 600 dpi: True where ink goes. The dot at a cell's centre covers the wanted share of the cell."""
    g = (np.arange(256) + .5) / 256 * 2 * math.pi
    level = np.quantile(np.cos(g)[:, None] + np.cos(g), 1 - np.linspace(0, 1, 257)).astype(np.float32)
    k, a = 2 * math.pi * lpi / DPI, math.radians(angle)
    H, W = tone.shape[0] * q, tone.shape[1] * q
    out = np.zeros((H, W), bool)
    x = np.arange(W, dtype=np.float32)
    def rows(r0):
        r1 = min(r0 + 600, H)
        t = np.repeat(np.repeat(tone[r0 // q:r1 // q], q, 0), q, 1)
        y = np.arange(r0, r1, dtype=np.float32)[:, None]
        v = np.cos(k * (math.cos(a) * x + math.sin(a) * y)) + np.cos(k * (math.cos(a) * y - math.sin(a) * x))
        out[r0:r1] = (t > 0) & (v >= level[(t * 256).round().astype(np.int16)])
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(rows, range(0, H, 600)))
    return out


def marks(c, name, i):
    """Registration targets, trim marks and the film's label, in film coordinates."""
    W, H, e = FW * IN, FH * IN, EDGE * IN
    c.setStrokeColor(HexColor("#000000")); c.setFillColor(HexColor("#000000")); c.setLineWidth(.6)
    for x, y in ((W / 2, e / 2), (W / 2, H - e / 2), (e / 2, H / 2), (W - e / 2, H / 2)):
        c.circle(x, y, 9); c.circle(x, y, 4.5)
        c.line(x - 17, y, x + 17, y); c.line(x, y - 17, x, y + 17)
    for x, sx in ((e, -1), (W - e, 1)):
        for y, sy in ((e, -1), (H - e, 1)):
            c.line(x + sx * 9, y, x + sx * 42, y); c.line(x, y + sy * 9, x, y + sy * 42)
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


def mockup(plates, out):
    """The untrimmed sheet under a mat. The colours are moved about a hundredth of an inch, as a hand-pulled print would be."""
    im = lay(plates, {"orange": (3, -2), "purple": (-2, 2)})
    d = DPI // 4
    rng = np.random.default_rng(4)
    grain = ndi.gaussian_filter(rng.standard_normal(im.shape[:2]).astype(np.float32), 1.2)
    im *= (1 + .012 * grain / grain.std())[..., None]
    lip, board, wall = int(.16 * d), int(3.2 * d), int(1.6 * d)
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--result", type=Path, required=True); ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--fonts", type=Path, required=True); ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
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
    plates = {}
    for n, t, m in zip(("orange", "purple"), sheet_tones(results.load(a.result)), (mo, mp)):
        v = dots(t, INKS[n][1])
        v[gaps[:v.shape[0], :v.shape[1]]] = False
        plates[n] = v | m[:v.shape[0], :v.shape[1]]
    plates["black"] = line[:v.shape[0], :v.shape[1]]
    import img2pdf
    films = []
    for n, v in plates.items():
        b = io.BytesIO(); Image.fromarray(~v).save(b, "TIFF", compression="group4", dpi=(DPI, DPI)); films.append(b.getvalue())
        print(n, f"covers {100 * v.mean():.0f}% of the film")
    (a.out / "separations.pdf").write_bytes(img2pdf.convert(films))
    full = picture(lay(plates)); full.save(a.out / "proof.png", dpi=(150, 150))
    w, h, g = 1000, round(1000 * FH / FW), 40
    four = Image.new("RGB", (4 * w + 5 * g, h + 2 * g), "#8d8a86")
    for i, im in enumerate([picture(lay({n: v})) for n, v in plates.items()] + [full]):
        four.paste(im.resize((w, h), Image.LANCZOS), (g + i * (w + g), g))
    four.save(a.out / "layers.png")
    mockup(plates, a.out / "mockup.png")


if __name__ == "__main__":
    main()
