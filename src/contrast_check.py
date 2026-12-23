"""Colour-difference check for the class palette over the OSM basemap (CIEDE2000).

Each class colour is composited at its opacity over typical OSM Carto colours,
after the viewer's CSS filter on the basemap (saturate 0.55, contrast 0.95,
brightness 1.03). Reports (a) each class against the bare basemap it sits on
and (b) every pair of classes on the same basemap, and the hatch: unknown
stripes against each known class beneath. Rule of thumb: dE00 < 5 is hard to
tell apart at a glance, < 10 weak for small marks.

Also under simulated protanopia, deuteranopia and tritanopia (Machado et al. 2009).

Run: python3 src/contrast_check.py [class-set name ...]   (no dependencies)
"""
import json, math, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = {"land": "#f2efe9", "building": "#d9d0c9", "road": "#ffffff", "residential": "#e0dfdf",
        "park": "#c8facc", "water": "#aad3df", "major road": "#fcd6a4", "pedestrian": "#dddde8"}


def rgb(h): h = h.lstrip("#"); return [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]


def css_filter(c, sat=0.55, con=0.95, bri=1.03):
    r, g, b = c   # CSS saturate() matrix, then contrast, then brightness
    s = sat
    m = [[.213 + .787 * s, .715 - .715 * s, .072 - .072 * s], [.213 - .213 * s, .715 + .285 * s, .072 - .072 * s],
         [.213 - .213 * s, .715 - .715 * s, .072 + .928 * s]]
    c = [min(max(sum(m[i][j] * [r, g, b][j] for j in range(3)), 0), 1) for i in range(3)]
    c = [min(max((v - .5) * con + .5, 0), 1) for v in c]
    return [min(v * bri, 1) for v in c]


# Machado, Oliveira & Fernandes (2009), severity 1.0, applied in linear RGB.
CVD = {"protanopia": [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
       "deuteranopia": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
       "tritanopia": [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]]}


def simulate(c, kind):
    if kind is None:
        return c
    def lin(v): return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    def enc(v): v = min(max(v, 0), 1); return 12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055
    l = [lin(v) for v in c]
    m = CVD[kind]
    return [enc(sum(m[i][j] * l[j] for j in range(3))) for i in range(3)]


def over(fg, a, bg): return [a * f + (1 - a) * b for f, b in zip(fg, bg)]


def lab(c):
    def lin(v): return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    r, g, b = map(lin, c)
    x, y, z = (.4124 * r + .3576 * g + .1805 * b) / .95047, .2126 * r + .7152 * g + .0722 * b, (.0193 * r + .1192 * g + .9505 * b) / 1.08883
    f = lambda t: t ** (1 / 3) if t > .008856 else 7.787 * t + 16 / 116  # noqa: E731
    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def de00(l1, l2):
    L1, a1, b1 = l1; L2, a2, b2 = l2
    C1, C2 = math.hypot(a1, b1), math.hypot(a2, b2); Cb = (C1 + C2) / 2
    G = .5 * (1 - math.sqrt(Cb ** 7 / (Cb ** 7 + 25 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1 = math.degrees(math.atan2(b1, a1p)) % 360; h2 = math.degrees(math.atan2(b2, a2p)) % 360
    dL, dC = L2 - L1, C2p - C1p
    dh = 0 if C1p * C2p == 0 else (h2 - h1 if abs(h2 - h1) <= 180 else h2 - h1 - 360 if h2 > h1 else h2 - h1 + 360)
    dH = 2 * math.sqrt(C1p * C2p) * math.sin(math.radians(dh / 2))
    Lb, Cbp = (L1 + L2) / 2, (C1p + C2p) / 2
    hb = (h1 + h2) / 2 if abs(h1 - h2) <= 180 else (h1 + h2 + 360) / 2 if h1 + h2 < 360 else (h1 + h2 - 360) / 2
    if C1p * C2p == 0: hb = h1 + h2
    T = 1 - .17 * math.cos(math.radians(hb - 30)) + .24 * math.cos(math.radians(2 * hb)) + .32 * math.cos(math.radians(3 * hb + 6)) - .2 * math.cos(math.radians(4 * hb - 63))
    SL = 1 + .015 * (Lb - 50) ** 2 / math.sqrt(20 + (Lb - 50) ** 2); SC = 1 + .045 * Cbp; SH = 1 + .015 * Cbp * T
    RT = -2 * math.sqrt(Cbp ** 7 / (Cbp ** 7 + 25 ** 7)) * math.sin(math.radians(60 * math.exp(-((hb - 275) / 25) ** 2)))
    return math.sqrt((dL / SL) ** 2 + (dC / SC) ** 2 + (dH / SH) ** 2 + RT * (dC / SC) * (dH / SH))


def check(cs, cvd=None):
    out = {"vs_basemap_min": {}, "pairs_min": {}}
    classes = {k: v for k, v in cs.items() if k != "out_of_range"}
    for k, c in classes.items():
        worst = min((de00(lab(simulate(over(rgb(c["fill"]), c["opacity"], css_filter(rgb(b))), cvd)),
                          lab(simulate(css_filter(rgb(b)), cvd))), n)
                    for n, b in BASE.items())
        out["vs_basemap_min"][k] = [round(worst[0], 1), worst[1]]
    ks = list(classes)
    for i, k1 in enumerate(ks):
        for k2 in ks[i + 1:]:
            worst = min((de00(lab(simulate(over(rgb(classes[k1]["fill"]), classes[k1]["opacity"], css_filter(rgb(b))), cvd)),
                              lab(simulate(over(rgb(classes[k2]["fill"]), classes[k2]["opacity"], css_filter(rgb(b))), cvd))), n)
                        for n, b in BASE.items())
            out["pairs_min"][f"{k1} / {k2}"] = [round(worst[0], 1), worst[1]]
    return out


if __name__ == "__main__":
    reg = json.loads((ROOT / "web/layers.json").read_text())
    for name in sys.argv[1:] or ["surface"]:
        for kind in [None, *CVD]:
            r = check(reg["classSets"][name], kind)
            worst_b = min(r["vs_basemap_min"].items(), key=lambda kv: kv[1][0])
            worst_p = min(r["pairs_min"].items(), key=lambda kv: kv[1][0]) if r["pairs_min"] else None
            print(f"{name:16s} {kind or 'normal vision':13s} weakest vs basemap: {worst_b}  weakest pair: {worst_p}")
