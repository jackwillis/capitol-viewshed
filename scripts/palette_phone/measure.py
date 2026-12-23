"""Phone palette review (#12, #3), step 2: python scripts/palette_phone/measure.py WORK OUT
Writes WORK/screen_metrics.json and the page images (WebP) into OUT.

Per-pixel measurements on the browser renders, CVD simulations and the page images."""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

W = Path(sys.argv[1]).resolve()
RAW, OUT = W / "raw", Path(sys.argv[2]).resolve()
OUT.mkdir(exist_ok=True)
V = {v["id"]: v for v in json.loads((Path(__file__).resolve().parent / "views.json").read_text())}
TOP = 42                       # attribution strip excluded from the measurements
CVD = {"protanopia": [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
       "deuteranopia": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
       "tritanopia": [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]]}


def lin(c): return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)
def enc(c): c = np.clip(c, 0, 1); return np.where(c <= .0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - .055)


def sim(img, kind):
    if kind is None:
        return img
    return enc(lin(img) @ np.array(CVD[kind]).T)


def lab(c):
    l = lin(c)
    x = (l @ [.4124, .3576, .1805]) / .95047
    y = l @ [.2126, .7152, .0722]
    z = (l @ [.0193, .1192, .9505]) / 1.08883
    f = lambda t: np.where(t > .008856, np.cbrt(t), 7.787 * t + 16 / 116)  # noqa: E731
    return np.stack([116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))], -1)


def de00(A, B):
    L1, a1, b1 = np.moveaxis(A, -1, 0); L2, a2, b2 = np.moveaxis(B, -1, 0)
    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2); Cb = (C1 + C2) / 2
    G = .5 * (1 - np.sqrt(Cb ** 7 / (Cb ** 7 + 25 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1 = np.degrees(np.arctan2(b1, a1p)) % 360; h2 = np.degrees(np.arctan2(b2, a2p)) % 360
    dL, dC = L2 - L1, C2p - C1p
    d = h2 - h1
    dh = np.where(C1p * C2p == 0, 0, np.where(np.abs(d) <= 180, d, np.where(h2 > h1, d - 360, d + 360)))
    dH = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dh / 2))
    Lb, Cbp = (L1 + L2) / 2, (C1p + C2p) / 2
    hb = np.where(np.abs(h1 - h2) <= 180, (h1 + h2) / 2, np.where(h1 + h2 < 360, (h1 + h2 + 360) / 2, (h1 + h2 - 360) / 2))
    hb = np.where(C1p * C2p == 0, h1 + h2, hb)
    T = (1 - .17 * np.cos(np.radians(hb - 30)) + .24 * np.cos(np.radians(2 * hb)) + .32 * np.cos(np.radians(3 * hb + 6))
         - .2 * np.cos(np.radians(4 * hb - 63)))
    SL = 1 + .015 * (Lb - 50) ** 2 / np.sqrt(20 + (Lb - 50) ** 2); SC = 1 + .045 * Cbp; SH = 1 + .015 * Cbp * T
    RT = -2 * np.sqrt(Cbp ** 7 / (Cbp ** 7 + 25 ** 7)) * np.sin(np.radians(60 * np.exp(-((hb - 275) / 25) ** 2)))
    return np.sqrt((dL / SL) ** 2 + (dC / SC) ** 2 + (dH / SH) ** 2 + RT * (dC / SC) * (dH / SH))


def shot(name):
    return np.asarray(Image.open(RAW / f"{name}.png").convert("RGB"), dtype=np.float64) / 255


def mosaic(name, site, exclude_vectors=True):
    """Palette index per screen pixel of the class layer (-1: no tile)."""
    out = np.full((560, 390), -1, np.int16)
    for t in json.loads((RAW / f"{name}.tiles.json").read_text()):
        a = np.asarray(Image.open(W / f"site{site}/data/tiles/{t['src']}"))
        x, y = round(t["x"]), round(t["y"])
        x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + 256, 390), min(y + 256, 560)
        if x1 > x0 and y1 > y0:
            out[y0:y1, x0:x1] = a[y0 - y:y1 - y, x0 - x:x1 - x]
    out[:TOP] = -1
    vid = name.split("-")[0]
    vec = np.abs(shot(f"{vid}-base") - shot(f"{vid}-base-novector")).max(-1) > 1 / 255
    if exclude_vectors:
        out[vec] = -1                 # boundary line and target marker: drawn in every render, not measured
    return out


KINDS = [None, "protanopia", "deuteranopia", "tritanopia"]
NAMES = {None: "normal"}
metrics = {"unknown_vs_clear": {}, "overlap_darker": {}, "guard": {}}

# 1. Stone over places that would otherwise be uncoloured: rendered pixel vs the basemap-only render.
for vid, v in V.items():
    idx = mosaic(f"{vid}-terrain+surface-B", "B")
    st = idx >= 16
    known, lev = (idx - 16) // 8, (idx - 16) % 8 + 1
    m = st & (known <= 1) & (lev >= 2)
    if v["z"] < 14:
        allst = mosaic(f"{vid}-terrain+surface-B", "B", False)
        metrics["guard"][vid] = {"zoom": v["z"], "stone_pixels": int((allst >= 16).sum()), "of_land_pixels": int((allst > 0).sum())}
    if m.sum() < 5:
        continue
    img, base = shot(f"{vid}-terrain+surface-B"), shot(f"{vid}-base")
    r = {}
    for k in KINDS:
        d = de00(lab(sim(img, k))[m], lab(sim(base, k))[m])
        r[NAMES.get(k, k)] = {"n": int(m.sum()), "min": round(float(d.min()), 1), "p5": round(float(np.percentile(d, 5)), 1),
                              "median": round(float(np.median(d)), 1),
                              "share_under_3": round(float((d < 3).mean()), 3), "share_under_5": round(float((d < 5).mean()), 3)}
    full = st & (known <= 1) & (lev == 8)
    if full.sum() >= 5:
        d = de00(lab(img)[full], lab(base)[full])
        r["full_strength_normal"] = {"n": int(full.sum()), "min": round(float(d.min()), 1),
                                     "median": round(float(np.median(d)), 1)}
    metrics["unknown_vs_clear"][vid] = r

# 2. Overlap ("terrain blocks, surface too") vs each layer alone, same pixel, same render.
for vid in ("n2", "s3"):
    for site in "AB":
        idx = mosaic(f"{vid}-terrain+surface-{site}", site)
        m = idx == 6
        J, T, S = (shot(f"{vid}-{l}-{site}") for l in ("terrain+surface", "terrain", "surface"))
        r = {"n": int(m.sum())}
        for k in KINDS:
            lj, lt, ls = (lab(sim(x, k))[m][:, 0] for x in (J, T, S))
            margin = np.minimum(lt, ls) - lj          # positive: the overlap is darker than both alone
            r[NAMES.get(k, k)] = {"share_darker_by_3": round(float((margin >= 3).mean()), 4),
                                  "min": round(float(margin.min()), 1), "median": round(float(np.median(margin)), 1)}
        metrics["overlap_darker"][f"{vid}-{site}"] = r

(W / "screen_metrics.json").write_text(json.dumps(metrics, indent=1))
print(json.dumps(metrics, indent=1))


# 3. Page images.
def save(arr_or_img, name, q=80):
    im = arr_or_img if isinstance(arr_or_img, Image.Image) else Image.fromarray((np.clip(arr_or_img, 0, 1) * 255).round().astype(np.uint8))
    im.save(OUT / f"{name}.webp", "WEBP", quality=q, method=6)


for vid, v in V.items():
    for l in v["layers"]:
        t = l.replace(",", "+")
        for site in ("A",) if t == "terrain" else "AB" if t == "terrain+surface" else ("B",):
            save(Image.open(RAW / f"{vid}-{t}-{site}.png").convert("RGB"), f"{vid}-{t}-{site}")
for vid in ("c1", "n2", "s3"):
    img = shot(f"{vid}-terrain+surface-B")[100:460]
    for k in KINDS[1:]:
        save(sim(img, k), f"{vid}-cvd-{k}")
    save(sim(shot(f"{vid}-terrain+surface-A")[100:460], "deuteranopia"),
         f"{vid}-cvd-deuteranopia-A")

# The z12-13 guard: ring every stone pixel, and a 3x enlargement of the analysis area.
for vid in ("c1", "c2"):
    idx = mosaic(f"{vid}-terrain+surface-B", "B", False)
    ys, xs = np.nonzero(idx >= 16)
    for site in "AB":
        im = Image.open(RAW / f"{vid}-terrain+surface-{site}.png").convert("RGB")
        land = np.nonzero(mosaic(f"{vid}-terrain+surface-{site}", site, False) > 0)
        x0, x1, y0, y1 = land[1].min() - 4, land[1].max() + 5, land[0].min() - 4, land[0].max() + 5
        f = 3 if vid == "c2" else 2
        crop = im.crop((x0, y0, x1, y1)).resize(((x1 - x0) * f, (y1 - y0) * f), Image.NEAREST)
        if site == "B":
            d = ImageDraw.Draw(crop)
            for x, y in zip(xs, ys):
                cx, cy = (x - x0 + .5) * f, (y - y0 + .5) * f
                d.ellipse((cx - 7, cy - 7, cx + 7, cy + 7), outline=(220, 0, 0), width=2)
        save(crop, f"{vid}-zoomin-{site}", q=85)
    metrics["guard"][vid]["ringed"] = int(len(xs))

for site in "AB":                   # the phone legend panel (2x screenshot), cropped below the map
    im = Image.open(RAW / f"legend-z15-{site}.png").convert("RGB")
    save(im.crop((0, 975, im.width, im.height)), f"legend-z15-{site}", q=70)
(W / "screen_metrics.json").write_text(json.dumps(metrics, indent=1))
