"""A printable walking sheet for the photo spots: map, directions and blanks to fill in. It shows no predictions.

    python src/photo_sheet.py --base <poster_base dir> --spots docs/photo-check/walk.csv --out walking-sheet.pdf
"""
import argparse, csv, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import poster as P
from pyproj import Transformer
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

W, H, M = 612, 792, 40
COMPASS = "north northeast east southeast south southwest west northwest".split()


def where(r):
    s = r["street"] + (f", near {r['near']}" if r["near"] else "")
    return s + (" (in a park)" if r["in_park"] == "True" else "")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--spots", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    for n, f in (("R", "Regular"), ("B", "Bold"), ("I", "Italic")):
        pdfmetrics.registerFont(TTFont(n, f"/usr/share/fonts/truetype/liberation/LiberationSans-{f}.ttf"))
    rows = list(csv.DictReader(open(a.spots)))
    f = Transformer.from_crs(4326, 7599, always_xy=True)
    xy = [f.transform(float(r["lon"]), float(r["lat"])) for r in rows] + [(P.TX, P.TY)]
    x0, x1, y0, y1 = (g(v) for v in zip(*xy) for g in (min, max))
    side = max(x1 - x0, y1 - y0) + 900
    cx, cy, k = (x0 + x1) / 2, (y0 + y1) / 2, (W - 2 * M) / side
    cx, cy = (min(max(v, lo + side / 2), hi - side / 2) for v, lo, hi in ((cx, P.X0, P.X1), (cy, P.Y0, P.Y1)))      # the base map ends there
    top = H - 122
    pt = lambda x, y: (M + (x - cx + side / 2) * k, top - (W - 2 * M) + (y - cy + side / 2) * k)
    c = canvas.Canvas(str(a.out), pagesize=(W, H))
    c.setTitle("Capitol dome photo walk")
    ink = HexColor("#222222")
    c.setFillColor(ink); c.setFont("B", 22); c.drawString(M, H - 58, "Capitol dome photo walk")
    P.para(c, M, H - 80, W - 2 * M, "Numbers are in walking order, starting and ending at the Capitol. Go in daylight while the trees are bare. Tap a "
           "location on the next page to open it in a map.", 11, 14)
    c.saveState()
    q = c.beginPath(); q.rect(M, top - (W - 2 * M), W - 2 * M, W - 2 * M); c.clipPath(q, stroke=0)
    c.setFillColor(HexColor("#dce8f0"))
    def shape(g):
        for p in P.polys(g):
            q = c.beginPath()
            for ring in (p.exterior, *p.interiors):
                v = [pt(*u[:2]) for u in ring.coords]
                q.moveTo(*v[0]); [q.lineTo(*u) for u in v[1:]]; q.close()
            c.drawPath(q, stroke=0, fill=1, fillMode=0)
    for r in P.load(a.base, "water"):
        shape(r["g"])
    c.setFillColor(HexColor("#dddad6"))
    for r in P.load(a.base, "buildings"):
        shape(r["g"])
    roads = P.load(a.base, "roads")
    c.setLineCap(1)
    for w, col, cls in ((.5, "#c9c2b4", ("footway", "path", "cycleway")), (2.4, "#b9b2a4", ("residential", "tertiary", "secondary", "primary", "pedestrian", "unclassified"))):
        c.setLineWidth(w); c.setStrokeColor(HexColor(col))
        for r in roads:
            if r["class"] in cls:
                for l in P.lines(r["g"]):
                    q = c.beginPath(); v = [pt(*u[:2]) for u in l.coords]
                    q.moveTo(*v[0]); [q.lineTo(*u) for u in v[1:]]; c.drawPath(q)
    want, best = {r["street"] for r in rows} | {r["near"] for r in rows}, {}
    for r in roads:
        if P.nm(r) in want and r["class"] not in ("footway", "service"):
            for l in P.lines(r["g"]):
                if l.length > best.get(P.nm(r), (0,))[0]:
                    best[P.nm(r)] = (l.length, l)
    import math
    for n, (_, l) in best.items():
        p, u, v = (l.interpolate(t, normalized=True) for t in (.5, .35, .65))
        ang = math.degrees(math.atan2(v.y - u.y, v.x - u.x))
        P.halo(c, *pt(p.x, p.y), n, "R", 6.5, "#333333", ang - 180 if ang > 90 else ang + 180 if ang < -90 else ang)
    P.halo(c, *pt(P.TX, P.TY), "State Capitol", "B", 9, "#111111")
    P.photo_marks(c, rows, pt, (M, top - (W - 2 * M), W - M, top))
    c.restoreState()
    c.setStrokeColor(ink); c.setLineWidth(.8); c.rect(M, top - (W - 2 * M), W - 2 * M, W - 2 * M)
    P.para(c, M, top - (W - 2 * M) - 16, W - 2 * M, "Stay on sidewalks and public paths; access was taken from a map and not checked. If a spot is unsafe, closed or private, "
           "skip it and write that down. Streets, water and buildings: © OpenStreetMap contributors, Overture Maps Foundation; some buildings from Microsoft (ODbL).", 9, 11.5)
    c.showPage()
    c.setFillColor(ink); c.setFont("B", 16); c.drawString(M, H - 52, "At each spot")
    y = P.para(c, M, H - 72, W - 2 * M, "1. Stand within a few steps of the dot, and save your phone's location.  2. Hold the camera at about 5¼ feet, without zoom, "
               "facing the dome. Take one photo, then one zoomed in.  3. Before looking anything up, circle what you saw. Take the photo even if the dome is hidden.", 11, 14)
    y -= 16
    c.setFont("B", 9)
    for x, s in ((M, "#"), (M + 20, "Where"), (M + 262, "Location"), (M + 352, "Dome is"), (M + 440, "Could you see it?")):
        c.drawString(x, y, s)
    for r in rows:
        y -= 27
        c.setStrokeColor(HexColor("#cccccc")); c.setLineWidth(.5); c.line(M, y + 17, W - M, y + 17)
        c.setFillColor(ink); c.setFont("B", 10); c.drawString(M, y, r["spot"])
        fs = 9
        while pdfmetrics.stringWidth(where(r), "R", fs) > 236:
            fs -= .25
        c.setFont("R", fs); c.drawString(M + 20, y, where(r))
        s = f"{float(r['lat']):.5f}, {float(r['lon']):.5f}"
        c.setFont("R", 8.5); c.setFillColor(HexColor("#1f4e8c")); c.drawString(M + 262, y, s)
        c.linkURL(f"https://www.google.com/maps/search/?api=1&query={r['lat']},{r['lon']}", (M + 258, y - 6, M + 348, y + 12))
        c.setFillColor(ink)
        c.drawString(M + 352, y, f"{COMPASS[round(int(r['compass_to_dome']) / 45) % 8]}, {int(r['metres_to_dome']) / 1609.34:.1f} mi")
        c.drawString(M + 440, y, "yes   partly   barely   no")
    c.save()
    print(a.out)


if __name__ == "__main__":
    main()
