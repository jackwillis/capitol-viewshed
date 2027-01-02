"""How much of the Capitol dome do the hills alone leave open, eight miles out in every direction?

    python src/wide_ground.py run --out <dir>/ground.npz                                   # about a minute
    python src/wide_ground.py poster --ground <dir>/ground.npz --base <wide base> --out greater-madison.pdf

Bare ground only: no trees, no buildings. Those can only take views away, so this is where a view is still possible, not where
there is one. Ground is the USGS 1/3 arc-second (about 10 m) elevation model. An eye is 5.25 ft above it.

Instead of looking from every spot toward the dome, the scan starts at the dome and sweeps outward once along each of 18,000
directions. Walking out, it keeps the steepest slope met so far. A spot sees a point on the dome exactly when its own slope to that
point is at least as steep as anything passed on the way, so each spot costs one step. Curvature and refraction are included.
"""
import argparse, sys, time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tree_views as T

FT = T.FT
TIP, DRUM = 1208.46 * FT, 1022 * FT                  # top of the statue, foot of the drum
LEVELS = DRUM + (np.arange(20) + .5) / 20 * (TIP - DRUM)
MILE = 1609.344
TURN, STEP = .02, 10.0                               # degrees between directions, metres between steps
HALF, CELL = 43500.0, 20.0                           # the map: 8.24 miles each way from the dome, in 20 ft cells (EPSG:7599)
DEM = "/vsicurl/https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/13/TIFF/current/{0}/USGS_13_{0}.tif"
BOX = (-89.62, 42.90, -89.15, 43.25)                 # lon, lat


def ground():
    """The elevation model over BOX as one array; returns it with a sampler for lon, lat."""
    import rasterio
    from rasterio.windows import Window
    from scipy.ndimage import map_coordinates
    w, s, e, n = BOX
    px = 1 / 10800
    g = np.full((round((n - s) / px), round((e - w) / px)), np.nan, np.float32)
    for tile in ("n44w090", "n43w090"):
        with rasterio.open(DEM.format(tile)) as d:
            r0, c0 = round((d.transform.f - n) / px), round((w - d.transform.c) / px)        # BOX corner in the tile's cells
            a, b = max(r0, 0), min(r0 + g.shape[0], d.height)
            v = d.read(1, window=Window(c0, a, g.shape[1], b - a))
            part = g[a - r0:b - r0]
            g[a - r0:b - r0] = np.where(np.isnan(part) & (v > -1000), v, part)
            west, north = d.transform.c + c0 * px, d.transform.f - r0 * px
    if np.isnan(g).any():
        raise SystemExit("the elevation model has gaps here")
    return lambda lon, lat: map_coordinates(g, [(north - lat) / px - .5, (lon - west) / px - .5], order=1)


def sweep(z, r):
    """z: ground along directions (rows) at distances r, curvature not yet taken off. Share of the dome's height in view from each."""
    flat = z - T.CURV * r ** 2
    seen = np.zeros(z.shape, np.uint8)
    for top in LEVELS:
        over = np.maximum.accumulate((flat - top) / r, axis=1)
        seen[:, 0] += 1
        seen[:, 1:] += ((flat[:, 1:] + T.EYE - top) / r[1:] >= over[:, :-1]).astype(np.uint8)
    return seen / np.float32(len(LEVELS))


def direct(h, d, x, y, ax, ay, step=5.0):
    """The same answer the slow way, from one spot looking in: for checking. h(x, y) is the ground, d the distance."""
    t = np.arange(step, d - 20, step)
    gx, gy = x + (ax - x) * t / d, y + (ay - y) * t / d
    eye = h(np.array([x]), np.array([y]))[0] + T.EYE
    steep = ((h(gx, gy) - T.CURV * t ** 2 - eye) / t).max()
    return float(((LEVELS - T.CURV * d ** 2 - eye) / d >= steep).mean())


def run(a):
    from pyproj import Transformer
    t0 = time.time()
    at = ground()
    print("elevation", round(time.time() - t0), "s")
    ll = Transformer.from_crs(6345, 4326, always_xy=True)
    h = lambda x, y: at(*ll.transform(x, y))
    ax, ay = T.utm()(*T.AXIS_7599)
    r = np.arange(20, HALF * FT * 1.45, STEP)
    az = np.radians(np.arange(0, 360, TURN))
    t1 = time.time()
    polar = np.concatenate([sweep(h(ax + np.outer(np.sin(q), r), ay + np.outer(np.cos(q), r)), r) for q in np.array_split(az, 60)])
    print("sweep", round(time.time() - t1), "s")
    f = Transformer.from_crs(7599, 6345, always_xy=True)
    n = round(2 * HALF / CELL)
    o = np.arange(n) * CELL - HALF + CELL / 2
    share, dist, high = (np.zeros((n, n), np.float32) for _ in range(3))
    for rows in np.array_split(np.arange(n), 60):
        gx, gy = np.meshgrid(T.AXIS_7599[0] + o, T.AXIS_7599[1] - o[rows])
        x, y = f.transform(gx, gy)
        d = np.hypot(x - ax, y - ay)
        k = np.round(np.degrees(np.arctan2(x - ax, y - ay)) / TURN).astype(int) % len(az)
        share[rows] = polar[k, np.round((d - r[0]) / STEP).astype(int).clip(0, len(r) - 1)]
        dist[rows], high[rows] = d / MILE, h(x, y)
    np.savez_compressed(a.out, share=share, miles=dist, ground=high)
    print("from  to miles   tip  half   all  of the dome's height, % of the area")
    for lo, hi in ((0, 1), (1, 2), (2, 4), (4, 6), (6, 8)):
        m = (dist >= lo) & (dist < hi)
        print(f"{lo:4d} {hi:4d}       ", *(f"{100 * (share[m] >= q).mean():5.1f}" for q in (.01, .5, .99)))
    m = dist < 8
    print("within 8 miles:", *(f"{100 * (share[m] >= q).mean():5.1f}" for q in (.01, .5, .99)))
    rng, diff = np.random.default_rng(5), []
    while len(diff) < 1500:
        dx, dy = rng.uniform(-HALF, HALF, 2)
        x, y = f.transform(T.AXIS_7599[0] + dx, T.AXIS_7599[1] + dy)
        d = float(np.hypot(x - ax, y - ay))
        if 300 < d < 8 * MILE:
            diff.append((share[int((HALF - dy) / CELL), int((dx + HALF) / CELL)], direct(h, d, x, y, ax, ay)))
    p, q = np.array(diff).T
    print(f"looking in from 1,500 random spots agrees: any of the dome {100 * ((p > 0) == (q > 0)).mean():.1f}%, within a tenth of its height {100 * (abs(p - q) <= .101).mean():.1f}%")


def poster(a):
    import io
    import img2pdf
    import poster as P
    import pypdf
    from PIL import Image
    from reportlab.lib.colors import HexColor
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    from shapely.geometry import Point, box
    IN, MX, MY, MS, PW, PH = P.IN, P.MX, P.MY, P.MS, P.PW, P.PH
    for n, f in (("R", "Regular"), ("B", "Bold"), ("I", "Italic")):
        pdfmetrics.registerFont(TTFont(n, f"/usr/share/fonts/truetype/liberation/LiberationSans-{f}.ttf"))
    tx, ty = T.AXIS_7599
    P.X0, P.X1, P.Y0, P.Y1 = tx - HALF, tx + HALF, ty - HALF, ty + HALF
    base = {n: P.load(a.base, n) for n in ("roads", "water", "places")}
    import results
    z = results.load(a.result) if a.result else np.load(a.ground)
    share, g = z["share"], z["ground"]
    if a.palette:
        P.use_palette(a.palette)
    col = {"all": P.PAL[P.B3], "half": P.PAL[P.B2], "top": P.PAL[P.B1], "none": P.PAL[P.PAPER]}
    rgb = lambda s: [int(s[i:i + 2], 16) for i in (1, 3, 5)]
    im = np.array([rgb(c) for c in (col["none"], col["top"], col["half"], col["all"])], np.float32)[np.digitize(share, (.01, .5, .99))]
    from PIL import ImageDraw
    px = lambda cs: [((x - P.X0) / CELL, (P.Y1 - y) / CELL) for x, y, *_ in cs]
    lake = Image.new("L", share.shape[::-1])
    for r in base["water"]:
        if r["class"] in ("lake", "lagoon", "river", "reservoir", "water", "bay", "pond"):
            for p in P.polys(r["g"]):
                d = ImageDraw.Draw(lake)
                d.polygon(px(p.exterior.coords), fill=1)
                for hole in p.interiors:
                    d.polygon(px(hole.coords), fill=0)
    lake = np.array(lake) > 0
    im[lake & (share < .01)] = rgb(P.PAL[P.WATER])
    gy, gx = np.gradient(g, CELL * FT)                            # gentle hill shading, light from the northwest
    lit = (1 + 5 * (gx - gy) / np.sqrt(2)) / np.sqrt(1 + 25 * (gx ** 2 + gy ** 2))
    im *= np.where(lake, 1, np.clip(.97 + .28 * (lit - 1), .72, 1))[..., None]
    jpg = io.BytesIO()
    Image.fromarray(im.clip(0, 255).astype(np.uint8)).save(jpg, "JPEG", quality=90, subsampling=0)

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(PW, PH))
    k = MS / (2 * HALF)
    pt = lambda x, y: (MX + (x - P.X0) * k, MY + (y - P.Y0) * k)
    ink = HexColor("#222222")
    c.saveState()
    q = c.beginPath(); q.rect(MX, MY, MS, MS); c.clipPath(q, stroke=0)
    def trace(cs):
        q = c.beginPath(); v = [pt(*u[:2]) for u in cs]
        q.moveTo(*v[0]); [q.lineTo(*u) for u in v[1:]]; c.drawPath(q)
    c.setStrokeColor(HexColor("#4f7f99")); c.setLineWidth(.8)
    for r in base["water"]:
        if r["class"] in ("lake", "lagoon", "river", "reservoir") or (r["class"] == "water" and r["g"].area > 1e6):
            for p in P.polys(r["g"]):
                trace(p.exterior.coords)
    c.setLineCap(1); c.setLineJoin(1)
    look = {"motorway": (2.6, 1.3), "trunk": (2.6, 1.3), "primary": (2, .9), "secondary": (1.3, .5), "tertiary": (.8, .3)}
    for i, shade in ((0, "#6b655c"), (1, "#ffffff")):
        for cls in ("tertiary", "secondary", "primary", "trunk", "motorway"):
            c.setLineWidth(look[cls][i]); c.setStrokeColor(HexColor(shade))
            for r in base["roads"]:
                if r["class"] == cls:
                    for l in P.lines(r["g"]):
                        trace(l.coords)
    cx, cy = pt(tx, ty)
    c.setDash(1.5, 5); c.setLineWidth(1.1); c.setStrokeColor(HexColor("#333333"))
    for mi in (2, 4, 6, 8):
        c.circle(cx, cy, mi * 5280 * k)
    c.setDash()
    taken = [Point(cx, cy).buffer(44)]
    frame = box(MX + 4, MY + 4, MX + MS - 4, MY + MS - 4)
    def put(x, y, s, font, fs, colour, tries=((0, 0),)):
        w = pdfmetrics.stringWidth(s, font, fs) / 2 + 4
        for dx, dy in tries:
            b = box(x + dx - w, y + dy - fs * .65, x + dx + w, y + dy + fs * .65)
            if frame.contains(b) and not any(b.intersects(t) for t in taken):
                P.halo(c, x + dx, y + dy, s, font, fs, colour); taken.append(b)
                return True
        return False
    near = [(0, 0)] + [(dx, dy) for dy in (0, 16, -16, 32, -32) for dx in (0, 30, -30, 60, -60)]
    for mi in (2, 4, 6, 8):
        for ang in range(200, 560, 4):
            if put(cx + mi * 5280 * k * np.cos(np.radians(ang)), cy + mi * 5280 * k * np.sin(np.radians(ang)), f"{mi} miles", "I", 13, "#333333"):
                break
    size = {"city": 22, "town": 18, "village": 15}
    towns = [r for r in base["places"] if r["subtype"] == "locality" and r["class"] in size and not P.nm(r).startswith("Town of") and P.nm(r) != "Madison"]
    for r in sorted(towns, key=lambda r: -size[r["class"]]):
        if not put(*pt(r["g"].x, r["g"].y), P.nm(r), "B", size[r["class"]], "#222222", near):
            print("label not placed:", P.nm(r))
    seas = {}
    for r in base["water"]:
        if P.nm(r) in ("Lake Mendota", "Lake Monona", "Lake Waubesa", "Lake Wingra", "Lake Kegonsa", "Monona Bay", "Upper Mud Lake"):
            for p in P.polys(r["g"]):
                if p.area > seas.get(P.nm(r), p).area or P.nm(r) not in seas:
                    seas[P.nm(r)] = p
    for n, p in seas.items():
        v = p.representative_point()
        if not put(*pt(v.x, v.y), n, "I", 20 if p.area > 5e7 else 12, "#234e66", near):
            print("label not placed:", n)
    roads = [r for r in base["roads"] if r["class"] in ("motorway", "trunk", "primary", "secondary")]
    P.street_labels(c, roads, pt, apart=8, taken=taken)
    P.halo(c, cx, cy + 12, "State Capitol", "B", 14, "#111111")
    c.setFillColor(HexColor("#111111")); c.setStrokeColor(HexColor("#ffffff")); c.setLineWidth(1.2); c.circle(cx, cy, 4.5, fill=1)
    c.restoreState()
    c.setStrokeColor(ink); c.setLineWidth(1.2); c.rect(MX, MY, MS, MS)
    c.setFillColor(ink); c.setFont("B", 60); c.drawString(MX, PH - 1.55 * IN, "Where hills leave the dome in view")
    c.setFont("R", 21); c.drawString(MX, PH - 2.08 * IN, "Greater Madison, Wisconsin. Bare ground only: no trees and no buildings, so many of these views will be blocked.")
    a1, b1, e1, top = MX, MX + 7.6 * IN, MX + 15.2 * IN, MY - .5 * IN
    def head(x, s):
        c.setFont("B", 17); c.setFillColor(ink); c.drawString(x, top, s)
    def key(x, y, colour, s):
        c.setFillColor(HexColor(colour)); c.setStrokeColor(HexColor("#777777")); c.setLineWidth(.6); c.rect(x, y - 5, 34, 19, fill=1)
        c.setFillColor(ink); c.setFont("R", 13.5); c.drawString(x + 44, y, s)
    head(a1, "The hills leave open")
    key(a1, top - 32, col["all"], "All of the dome, statue to drum")
    key(a1, top - 59, col["half"], "The top half or more")
    key(a1, top - 86, col["top"], "Less than half: the top only")
    key(a1, top - 113, col["none"], "None of it")
    key(a1 + 2.3 * IN, top - 113, P.PAL[P.WATER], "None, on water")
    side = (np.arange(len(share)) + .5) * CELL - HALF
    m = np.hypot(side, side[:, None]) / 5280
    pc = lambda lo, hi: round(100 * float((share[(m >= lo) & (m < hi)] >= .01).mean()))
    head(b1, "How it fades with distance")
    for i, (lo, hi) in enumerate(((0, 2), (2, 4), (4, 6), (6, 8))):
        y, w, v = top - 32 - 25 * i, 3.9 * IN, pc(lo, hi)
        c.setFillColor(ink); c.setFont("R", 13.5); c.drawString(b1, y, f"{lo} to {hi} miles")
        c.setFillColor(HexColor("#eeeeee")); c.rect(b1 + 100, y - 4, w, 15, stroke=0, fill=1)
        c.setFillColor(HexColor(col["all"])); c.rect(b1 + 100, y - 4, w * v / 100, 15, stroke=0, fill=1)
        c.setFillColor(ink); c.drawString(b1 + 108 + w, y, f"{v}%")
    P.para(c, b1, top - 136, 6.7 * IN, "Share of land and water where the hills leave at least the top of the statue open. Six miles away, the whole dome "
           "looks about two-thirds as tall as a full moon.", 12, 15)
    head(e1, "What this does not show")
    y = P.para(c, e1, top - 24, 6.8 * IN, "Trees and buildings are left out, and they will block many of these views. Haze is left out too. So this is where to look "
               "for a view, not where there is one. Nobody has checked it on the ground.", 12, 15)
    y = P.para(c, e1, y - 6, 6.8 * IN, "An eye is 5¼ feet above the ground. The ground is measured about every 33 feet, so small rises can be missed. Lakes are "
               "tested as if you stood on the surface. Much of the land is private. Look from public roads and parks.", 12, 15)
    c.setStrokeColor(ink); c.setLineWidth(2); sy = y - 12
    c.line(e1, sy, e1 + 2 * 5280 * k, sy)
    c.setFillColor(ink); c.setFont("R", 11.5)
    for i, s in enumerate(("0", "1 mile", "2 miles")):
        x = e1 + i * 5280 * k
        c.line(x, sy - 5, x, sy + 5); c.drawCentredString(x, sy - 19, s)
    c.setFont("R", 10); c.setFillColor(HexColor("#555555"))
    c.drawString(MX, .72 * IN, "Elevation: U.S. Geological Survey 3D Elevation Program, 1/3 arc-second. Analysis: Capitol Views, bare-ground experiment.")
    c.drawString(MX, .52 * IN, "Roads, water and places: © OpenStreetMap contributors, Esri Community Maps, TomTom, Overture Maps Foundation "
                 "(openstreetmap.org/copyright). Available under the Open Database License.")
    c.save()
    img = img2pdf.convert(jpg.getvalue(), layout_fun=lambda w, h, dpi: (MS, MS, MS, MS))
    page = pypdf.PageObject.create_blank_page(width=PW, height=PH)
    page.merge_transformed_page(pypdf.PdfReader(io.BytesIO(img)).pages[0], pypdf.Transformation().translate(MX, MY))
    page.merge_page(pypdf.PdfReader(io.BytesIO(buf.getvalue())).pages[0])
    w = pypdf.PdfWriter(); w.add_page(page); w.add_metadata({"/Title": "Where hills leave the Capitol dome in view"})
    w.write(a.out)
    print(a.out, a.out.stat().st_size)
    if a.preview:
        import pypdfium2
        pypdfium2.PdfDocument(a.out)[0].render(scale=100 / 72).to_pil().save(a.preview)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=("run", "poster"))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--ground", type=Path)
    ap.add_argument("--result", type=Path, help="a folder in results/, instead of --ground")
    ap.add_argument("--base", type=Path)
    ap.add_argument("--preview", type=Path)
    ap.add_argument("--palette", help="a name in config/palettes.toml")
    a = ap.parse_args()
    {"run": run, "poster": poster}[a.stage](a)
