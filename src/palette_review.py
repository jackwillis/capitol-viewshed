"""Display-only comparison for #12 / #3: non-hatched unknown treatments and darker-overlap rules,
composited over the real OSM basemap in small matched windows. Nothing here changes a class,
a ray calculation or a statistic; it reads the saved native 1.5 ft class rasters (hash-checked).

Stages (each cached under data/derived/palette_review/, gitignored):
  1. per view, the fraction of each display pixel's area in each joint class (area-weighted
     from the native grid, as src/display_proto.py), plus a band of "sliver" unknown cells
     (unknown cells with at most 2 unknown 8-neighbours: isolated cells and 1-cell lines);
  2. the OSM basemap for the same pixel grid (a few dozen tiles a view, fetched once), with the
     viewer's CSS filter (saturate .55, contrast .95, brightness 1.03) applied;
  3. composites for each treatment, desktop and phone crops, and metrics.json.

Run: scripts/in-container.sh python -I src/palette_review.py [--refetch]
The share of unknown cells in a pixel is a drawing weight, not a probability of visibility.
"""
import io
import json
import resource
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atlas_tiles as AT  # noqa: E402
import contrast_check as CC  # noqa: E402
import display_proto as DP  # noqa: E402
import unknown_zoom as UZ  # noqa: E402

ROOT = AT.ROOT
OUT = ROOT / "data/derived/palette_review"
SHOTS = OUT / "shots"
# Joint codes (atlas_tiles.joint): 1 both permit, 2 terrain permits / surface blocks, 3 unknown,
# 4 out of range, 5 eye inside, 6 terrain blocks (surface too), 7 inconsistent; 8 = sliver unknown.
BANDS = [1, 2, 3, 4, 5, 6, 7, 8]
B = {c: i for i, c in enumerate(BANDS)}
KNOWN = [1, 2, 5, 6, 7]
VIEWS = [("city", 13, 43.0735, -89.3842), ("neighbourhood", 15, 43.0730, -89.3842),
         ("street-state", 17, 43.0738, -89.3868), ("street-east-washington", 17, 43.0790, -89.3745)]
DESK, PHONE = (1400, 900), (390, 640)       # crops in CSS px (Leaflet draws these tiles at 1x)
UA = "capitol-views-palette-review/0.1 (small one-off comparison; cached)"


def rgb(h):
    return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255


BROWN, PURPLE, TEAL, RED = rgb("#b35806"), rgb("#542788"), rgb("#01665e"), rgb("#d7191c")
VEIL = rgb("#7d838c")
A = 0.5                                     # each fully covered occlusion layer
# X3: a fixed, darker "blocked in both models" colour (dark plum-brown), normal blending.
DEEP, DEEP_A = rgb("#3b1c2e"), 0.72


# ---------- stage 1: fractions ----------
def sliver(native):
    u = native == 3
    p = np.pad(u, 1)
    h, w = u.shape
    n = sum(p[i:i + h, j:j + w].astype(np.uint8) for i in range(3) for j in range(3)) - u
    return u & (n <= 2)


def fractions(native, sl, tr, crs, te, res, tmp):
    import pyproj
    import rasterio
    from rasterio.windows import Window, transform as wtransform
    inv = pyproj.Transformer.from_crs("EPSG:3857", crs, always_xy=True)
    xs, ys = inv.transform([te[0], te[2], te[0], te[2]], [te[1], te[1], te[3], te[3]])
    c0 = max(int((min(xs) - tr.c) / tr.a) - 40, 0); c1 = min(int((max(xs) - tr.c) / tr.a) + 40, native.shape[1])
    r0 = max(int((tr.f - max(ys)) / -tr.e) - 40, 0); r1 = min(int((tr.f - min(ys)) / -tr.e) + 40, native.shape[0])
    P = 64
    sub, ssub = np.pad(native[r0:r1, c0:c1], P), np.pad(sl[r0:r1, c0:c1], P)
    wtr = wtransform(Window(c0 - P, r0 - P, c1 - c0 + 2 * P, r1 - r0 + 2 * P), tr)
    src = tmp / "_bands.tif"
    with rasterio.open(src, "w", driver="GTiff", width=sub.shape[1], height=sub.shape[0], count=len(BANDS),
                       dtype="uint8", crs=crs, transform=wtr, compress="deflate", tiled=True) as o:
        for i, c in enumerate(BANDS, 1):
            o.write((ssub if c == 8 else sub == c).astype(np.uint8), i)
    f = DP.warp(src, te, res, "average", tmp / "_avg.tif")
    src.unlink()
    to_nat = pyproj.Transformer.from_crs("EPSG:3857", crs, always_xy=True)
    h = f.shape[1]
    yc = te[3] - (np.arange(h) + 0.5) * res
    xc = np.full(h, (te[0] + te[2]) / 2)
    xa, ya = to_nat.transform(xc - res / 2, yc - res / 2)
    xb, yb = to_nat.transform(xc + res / 2, yc - res / 2)
    xd, yd = to_nat.transform(xc - res / 2, yc + res / 2)
    cells = np.abs((xb - xa) * (yd - ya) - (yb - ya) * (xd - xa)) / abs(tr.a * tr.e)
    return f.astype(np.float32), cells.astype(np.float32)


def stage1():
    need = [v for v in VIEWS if not (OUT / f"frac-{v[0]}.npz").exists()]
    if not need:
        return json.loads((OUT / "sources.json").read_text())
    d1, dx = ROOT / "data/derived/slice1", ROOT / "data/derived/solid_column"
    t, tr, crs, s1 = AT.load(d1 / "terrain_only_classes_1.5ft.tif", d1 / "manifest.json", "terrain_only_classes_1.5ft.tif")
    s, _, _, s2 = AT.load(dx / "solid_classes_1.5ft.tif", dx / "manifest.json", "solid_classes_1.5ft.tif")
    native = AT.joint(t, s); del t, s
    sl = sliver(native)
    with tempfile.TemporaryDirectory(dir=ROOT / "data/derived") as tmp:
        for name, z, lat, lon in need:
            res, te = DP.view_extent(z, lat, lon)
            f, cells = fractions(native, sl, tr, crs, te, res, Path(tmp))
            np.savez_compressed(OUT / f"frac-{name}.npz", f=f.astype(np.float16), cells=cells,
                                te=np.array(te), res=res, z=z)
            print("fractions", name, f.shape, flush=True)
    src = {"sources": [s1, s2]}
    (OUT / "sources.json").write_text(json.dumps(src, indent=1))
    return src


# ---------- stage 2: basemap ----------
def css_filter(img, sat=0.55, con=0.95, bri=1.03):
    s = sat
    m = np.array([[.213 + .787 * s, .715 - .715 * s, .072 - .072 * s], [.213 - .213 * s, .715 + .285 * s, .072 - .072 * s],
                  [.213 - .213 * s, .715 - .715 * s, .072 + .928 * s]], np.float32)
    c = np.clip(img @ m.T, 0, 1)
    c = np.clip((c - .5) * con + .5, 0, 1)
    return np.clip(c * bri, 0, 1)


def basemap(name, z, te, res, shape, refetch=False):
    cache = OUT / f"base-{name}.png"
    if cache.exists() and not refetch:
        return np.asarray(Image.open(cache).convert("RGB"), np.float32) / 255
    px0, py0 = int(round((te[0] + UZ.ORIGIN) / res)), int(round((UZ.ORIGIN - te[3]) / res))
    h, w = shape
    mosaic = Image.new("RGB", (w, h))
    tdir = OUT / "osm" / str(z); tdir.mkdir(parents=True, exist_ok=True)
    for ty in range(py0 // 256, (py0 + h - 1) // 256 + 1):
        for tx in range(px0 // 256, (px0 + w - 1) // 256 + 1):
            p = tdir / f"{tx}_{ty}.png"
            if not p.exists():
                req = urllib.request.Request(f"https://tile.openstreetmap.org/{z}/{tx}/{ty}.png", headers={"User-Agent": UA})
                p.write_bytes(urllib.request.urlopen(req, timeout=30).read())
                time.sleep(0.2)
            mosaic.paste(Image.open(io.BytesIO(p.read_bytes())).convert("RGB"), (tx * 256 - px0, ty * 256 - py0))
    mosaic.save(cache)
    return np.asarray(mosaic, np.float32) / 255


# ---------- stage 3: drawing ----------
def over(base, col, a):
    a = np.asarray(a, np.float32)[..., None] if np.ndim(a) else np.float32(a)
    return base * (1 - a) + np.asarray(col, np.float32) * a


def mult(base, col, a):
    a = np.asarray(a, np.float32)[..., None] if np.ndim(a) else np.float32(a)
    return base * (1 - a + a * np.asarray(col, np.float32))


def box3(a):
    p = np.pad(a, 1, mode="edge")
    h, w = a.shape
    return sum(p[i:i + h, j:j + w] for i in range(3) for j in range(3)) / 9


def known_class(f):
    """Most common known class per pixel (the production rule), 0 where no known cell."""
    fk = np.stack([f[B[c]] for c in KNOWN])
    k = np.array(KNOWN)[np.argmax(fk, 0)]
    return np.where(fk.sum(0) > 1e-3, k, 0)


def occlusion(base, k, rule, layers=("terrain", "surface")):
    """Known classes on the basemap. layers: which model toggles are on."""
    img = base.copy()
    t_on, s_on = "terrain" in layers, "surface" in layers
    blend = mult if rule == "X2" else over
    if t_on and not s_on:                        # terrain alone: terrain blocks = joint 6 (and 7)
        m = (k == 6) | (k == 7)
        img[m] = blend(base[m], BROWN, A)
        return img
    if s_on and not t_on:                        # surface alone: surface blocks = joint 2 and 6
        m = (k == 2) | (k == 6)
        img[m] = blend(base[m], PURPLE, A)
        img[k == 5] = blend(base[k == 5], TEAL, A)
        return img
    m2, m6 = k == 2, k == 6
    img[m2] = blend(base[m2], PURPLE, A)
    img[k == 5] = blend(base[k == 5], TEAL, A)
    if rule == "X0":
        img[m6] = over(base[m6], BROWN, A)
    elif rule == "X1":
        img[m6] = over(over(base[m6], BROWN, A), PURPLE, A)
    elif rule == "X2":
        img[m6] = mult(mult(base[m6], BROWN, A), PURPLE, A)
    elif rule == "X3":
        img[m6] = over(base[m6], DEEP, DEEP_A)
    img[k == 7] = over(base[k == 7], RED, 0.9)
    return img


def veil(img, f):
    out_w = np.clip(1 - sum(f[B[c]] for c in (1, 2, 3, 5, 6, 7)), 0, 1)   # out of range + outside raster
    return over(img, VEIL, 0.45 * out_w), out_w


UNKNOWN = {   # id: (title, short description)
    "U0": ("Current hatch", "Stripes on any pixel touching an unknown cell (z12-15), light fill from z16."),
    "U2": ("White wash", "White wash, full (65%) where half or more of the pixel is unknown, fainter below."),
    "U3": ("Grey", "Neutral grey (#969696, up to 75%), full where half or more is unknown, fainter below."),
    "U5": ("Stone", "Quiet stone tint (#b8a88a, up to 70%), full where half or more is unknown, fainter below."),
    "U6": ("Stone, stronger slivers", "As Stone, but full strength where a quarter or more of the pixel is unknown."),
}
V1_PERIOD, V1_HATCH_MAX = 6, 15   # atlas-v1 stripes (src/atlas_tiles.py before 23 Dec 2026 change)
WASH, GREY, STONE = np.ones(3, np.float32), rgb("#969696"), rgb("#b8a88a")
# Geometry only (how strongly a pixel is marked from its unknown share), for the tradeoff table.
GEOMETRY = {"any": None, "share>=10%": 0.10, "share>=25%": 0.25, "share>=50%": 0.5, "coverage": 1.0, "feathered": "f", "majority only (z12-13 rule)": "m"}


def strength(share, rule):
    if rule is None:
        return (share > 1e-4).astype(np.float32)
    if rule == "f":
        return np.clip(box3(share) / 0.35, 0, 1)
    if rule == "m":
        return (share >= 0.5).astype(np.float32)
    return np.clip(share / rule, 0, 1)


def unknown_layer(img, f, z, origin, uid):
    """Returns (image, strength in [0,1] of the unknown mark per pixel)."""
    cov = np.clip(sum(f[B[c]] for c in (1, 2, 3, 5, 6, 7)), 1e-6, None)
    fu = f[B[3]]
    share = fu / cov
    if uid == "U0":
        a = fu > 1e-4                 # atlas-v1 hatch (frozen here): stripes z12-15, light fill from z16
        h, w = fu.shape
        s = (np.arange(h)[:, None] + origin[1] + np.arange(w)[None, :] + origin[0]) % V1_PERIOD
        full = a & ((share >= 0.5) | (z > V1_HATCH_MAX))
        img = over(img, rgb("#bdbdbd"), 0.55 * full)
        if z <= V1_HATCH_MAX:
            img = over(img, rgb("#252525"), 0.9 * (a & (s < 2)))
            img = over(img, np.ones(3), 0.9 * (a & (s == 2)))
        return img, a.astype(np.float32)
    if uid == "U2":
        st = np.clip(share / 0.5, 0, 1)
        return over(img, WASH, 0.65 * st), st
    if uid == "U3":
        st = np.clip(share / 0.5, 0, 1)
        return over(img, GREY, 0.75 * st), st
    if uid in ("U5", "U6"):
        st = np.clip(share / (0.5 if uid == "U5" else 0.25), 0, 1)
        return over(img, STONE, 0.7 * st), st
    raise KeyError(uid)


VISIBLE_MARK = 0.25     # a mark at >= 25 % of its full strength is counted as "showing unknown"


def unknown_metrics(f, cells, st, k):
    nat_u = float((f[B[3]] * cells[:, None]).sum())
    nat_s = float((f[B[8]] * cells[:, None]).sum())
    vis = st >= VISIBLE_MARK
    area = cells[:, None] * np.ones_like(st)
    known_cells = sum(f[B[c]] for c in KNOWN) * cells[:, None]
    return {
        "unknown_recall": round(float((f[B[3]] * cells[:, None])[vis].sum()) / max(nat_u, 1), 3),
        "sliver_recall": round(float((f[B[8]] * cells[:, None])[vis].sum()) / max(nat_s, 1), 3),
        "marked_area_over_unknown": round(float(area[vis].sum()) / max(nat_u, 1), 2),
        "weighted_area_over_unknown": round(float((st * area).sum()) / max(nat_u, 1), 2),
        "known_cells_under_marks": round(float(known_cells[vis].sum()) / max(float(known_cells.sum()), 1), 4),
    }


def lstar(c):
    c = np.clip(c, 0, 1)
    lin = np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)
    y = lin @ np.array([.2126, .7152, .0722], np.float32)
    return np.where(y > .008856, 116 * np.cbrt(y) - 16, 903.3 * y)


def simulate(c, kind):
    if kind is None:
        return c
    lin = np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)
    s = np.clip(lin @ np.array(CC.CVD[kind], np.float32).T, 0, 1)
    return np.where(s <= .0031308, 12.92 * s, 1.055 * s ** (1 / 2.4) - .055)


def darker_metrics(base):
    """For every basemap pixel of a view: is 'blocked in both' darker than each layer alone?"""
    px = base.reshape(-1, 3)[::7]                 # a regular sample of real basemap pixels
    out = {}
    for rule in ("X0", "X1", "X2", "X3"):
        blend = mult if rule == "X2" else over
        t_solo, s_solo = blend(px, BROWN, A), blend(px, PURPLE, A)
        both = {"X0": over(px, BROWN, A), "X1": over(over(px, BROWN, A), PURPLE, A),
                "X2": mult(mult(px, BROWN, A), PURPLE, A), "X3": over(px, DEEP, DEEP_A)}[rule]
        r = {}
        for kind in (None, *CC.CVD):
            lt, ls, lb = (lstar(simulate(c, kind)) for c in (t_solo, s_solo, both))
            d = np.minimum(lt, ls) - lb
            r[kind or "normal"] = {"share_darker_by_3": round(float((d >= 3).mean()), 4),
                                   "share_darker": round(float((d > 0).mean()), 4),
                                   "min_dL": round(float(d.min()), 1), "median_dL": round(float(np.median(d)), 1)}
        out[rule] = r
    return out


def swatch_metrics():
    """dE00 between states on flat OSM colours (after the CSS filter), normal + CVD; and L* order."""
    bases = {n: css_filter(rgb(h)[None])[0] for n, h in CC.BASE.items()}
    def states(b, uid, rule):
        blend = mult if rule == "X2" else over
        s = {"clear": b, "outside": over(b, VEIL, .45), "inside": blend(b, TEAL, A),
             "surface blocks": blend(b, PURPLE, A)}
        s["terrain blocks (both)"] = {"X0": over(b, BROWN, A), "X1": over(over(b, BROWN, A), PURPLE, A),
                                      "X2": mult(mult(b, BROWN, A), PURPLE, A), "X3": over(b, DEEP, DEEP_A)}[rule]
        s["unknown"] = {"U0": over(over(b, rgb("#bdbdbd"), .55), rgb("#252525"), .9 * 2 / 6),   # mean of stripes
                        "U2": over(b, WASH, .65), "U3": over(b, GREY, .75),
                        "U5": over(b, STONE, .7), "U6": over(b, STONE, .7)}[uid]
        return s
    out = {}
    for uid in UNKNOWN:
        for rule in ("X0", "X2", "X3"):
            res = {}
            for kind in (None, *CC.CVD):
                worst = {}
                for bn, b in bases.items():
                    s = {k: CC.lab(list(simulate(v, kind))) for k, v in states(b, uid, rule).items()}
                    ks = list(s)
                    for i, a in enumerate(ks):
                        for c in ks[i + 1:]:
                            d = CC.de00(s[a], s[c])
                            key = f"{a} / {c}"
                            if key not in worst or d < worst[key][0]:
                                worst[key] = (round(d, 1), bn)
                res[kind or "normal"] = dict(sorted(worst.items(), key=lambda kv: kv[1][0])[:4])
                res[(kind or "normal") + ":unknown"] = {k: v for k, v in worst.items() if "unknown" in k}
            out[f"{uid}+{rule}"] = res
    return out


def synthetic_sheet():
    """Hypothetical independent causes (synthetic: no such separate models exist yet), combined by
    multiply at 50 % each, over flat OSM colours. Checks that every superset is darker (L*)."""
    causes = {"1": BROWN, "2": PURPLE, "3": rgb("#1b7837")}
    combos = ["", "1", "2", "3", "12", "13", "23", "123"]
    bases = {n: css_filter(rgb(h)[None])[0] for n, h in CC.BASE.items() if n != "pedestrian"}
    cw, ch, lw = 64, 40, 92
    im = Image.new("RGB", (lw + cw * len(combos), 22 + ch * len(bases)), "white")
    d = ImageDraw.Draw(im)
    for j, cb in enumerate(combos):
        d.text((lw + j * cw + 4, 5), "+".join(cb) or "clear", fill=(30, 30, 30))
    worst = {}
    for i, (bn, b) in enumerate(bases.items()):
        d.text((4, 22 + i * ch + 14), bn, fill=(30, 30, 30))
        cols = {}
        for j, cb in enumerate(combos):
            c = b.copy()
            for x in cb:
                c = mult(c, causes[x], A)
            cols[cb] = c
            d.rectangle([lw + j * cw, 22 + i * ch, lw + (j + 1) * cw - 3, 22 + (i + 1) * ch - 3],
                        fill=tuple(int(v * 255 + .5) for v in c))
        for kind in (None, *CC.CVD):
            for sub in combos:
                for sup in combos:
                    if sub != sup and set(sub) <= set(sup):
                        dl = float(lstar(simulate(cols[sub], kind)) - lstar(simulate(cols[sup], kind)))
                        key = kind or "normal"
                        if key not in worst or dl < worst[key][0]:
                            worst[key] = (round(dl, 1), f"{sub or 'clear'} -> {sup}", bn)
    im.save(SHOTS / "synthetic-multiply.png")
    return {"rule": "multiply, 50 % per cause", "causes": {"1": "#b35806", "2": "#542788", "3": "#1b7837"},
            "weakest_superset_darkening_dL": worst}


def crop(img, size, centre):
    h, w = img.shape[:2]
    cx, cy = centre
    x0, y0 = int(cx - size[0] / 2), int(cy - size[1] / 2)
    return img[max(y0, 0):y0 + size[1], max(x0, 0):x0 + size[0]]


def save(img, path, label=None):
    im = Image.fromarray((np.clip(img, 0, 1) * 255 + .5).astype(np.uint8), "RGB")
    d = ImageDraw.Draw(im)
    d.rectangle([im.width - 236, im.height - 15, im.width, im.height], fill=(255, 255, 255))
    d.text((im.width - 232, im.height - 14), "© OpenStreetMap contributors · USGS 3DEP", fill=(60, 60, 60))
    if label:
        d.rectangle([0, 0, 8 + 6 * len(label), 15], fill=(255, 255, 255))
        d.text((4, 1), label, fill=(20, 20, 20))
    im.save(path, optimize=True)


def view_centre(z, lat, lon, te, res):
    import pyproj
    x, y = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform(lon, lat)
    return (x - te[0]) / res, (te[3] - y) / res


def main():
    refetch = "--refetch" in sys.argv
    OUT.mkdir(parents=True, exist_ok=True); SHOTS.mkdir(exist_ok=True)
    src = stage1()
    report = {"sources": src["sources"], "visible_mark_threshold": VISIBLE_MARK, "unknown_treatments": UNKNOWN,
              "views": {}, "swatches": swatch_metrics(),
              "synthetic": synthetic_sheet()}
    for name, z, lat, lon in VIEWS:
        d = np.load(OUT / f"frac-{name}.npz")
        f, cells, te, res = d["f"].astype(np.float32), d["cells"], d["te"], float(d["res"])
        base = css_filter(basemap(name, z, te, res, f.shape[1:], refetch))
        k = known_class(f)
        origin = (int(round((te[0] + UZ.ORIGIN) / res)), int(round((UZ.ORIGIN - te[3]) / res)))
        c = view_centre(z, lat, lon, te, res)
        v = {"zoom": z, "centre": [lat, lon], "unknown": {}, "darker": darker_metrics(crop(base, DESK, c))}
        def emit(img, tag, label):
            img, _ = veil(img, f)
            save(crop(img, DESK, c), SHOTS / f"desk-{name}-{tag}.png", label)
            save(crop(img, PHONE, c), SHOTS / f"phone-{name}-{tag}.png", label)
        # Unknown treatments, on the current (exclusive) occlusion palette.
        occ0 = occlusion(base, k, "X0")
        for uid, (title, _) in UNKNOWN.items():
            img, st = unknown_layer(occ0, f, z, origin, uid)
            emit(img, uid, f"{uid} {title}")
            ys, xs = int(c[1] - DESK[1] / 2), int(c[0] - DESK[0] / 2)
            sl = (slice(max(ys, 0), ys + DESK[1]), slice(max(xs, 0), xs + DESK[0]))
            v["unknown"][uid] = unknown_metrics(f[(slice(None), *sl)], cells[sl[0]], st[sl], k[sl])
        cov = np.clip(sum(f[B[c]] for c in (1, 2, 3, 5, 6, 7)), 1e-6, None)
        v["geometry"] = {g: unknown_metrics(f[(slice(None), *sl)], cells[sl[0]], strength(f[B[3]] / cov, r)[sl], k[sl])
                         for g, r in GEOMETRY.items()}
        # Overlap rules, with the U5 stone unknown, plus the toggle progression.
        for rule in ("X0", "X1", "X2", "X3"):
            img, _ = unknown_layer(occlusion(base, k, rule), f, z, origin, "U5")
            emit(img, rule, {"X0": "X0 current (exclusive)", "X1": "X1 stacked alpha", "X2": "X2 multiply",
                             "X3": "X3 fixed deep colour"}[rule])
            for lay in ("terrain", "surface"):
                if name == "neighbourhood" or name == "street-state":
                    img, _ = unknown_layer(occlusion(base, k, rule, (lay,)), f, z, origin, "U5")
                    emit(img, f"{rule}-{lay}", f"{rule} {lay} only")
        emit(base, "basemap", "basemap only")
        report["views"][name] = v
        print(name, json.dumps(v["unknown"]), flush=True)
    report["peak_memory_mb"] = {"python": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
                                "largest_child": round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024)}
    (OUT / "metrics.json").write_text(json.dumps(report, indent=1))
    print(report["peak_memory_mb"])


if __name__ == "__main__":
    main()
