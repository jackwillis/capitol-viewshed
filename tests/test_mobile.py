"""Mobile acceptance checks for the viewer (issue #1), in phone emulation.

Runs the synthetic-fixture site (what Pages publishes) in Chromium through
Playwright, under the project-site prefix /capitol-viewshed/. Skipped when
Playwright or a Chromium build is not available (the CI test image has neither).

    pip install playwright        # the Python package; no browser download needed
    CHROMIUM=/usr/bin/chromium-browser python -m pytest tests/test_mobile.py
    MOBILE_SCREENSHOTS=/some/dir  ...                 # also save screenshots there

Base map tiles are never fetched: every OSM tile request is answered with a
plain tile (or an error, for the failure checks). Emulation is not a physical
phone: the real-device check of #1 stays open.
"""

import functools
import gzip
import http.server
import json
import os
import shutil
import struct
import sys
import threading
import zlib
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
PREFIX = "capitol-viewshed"
CHROMIUM = next((p for p in (os.environ.get("CHROMIUM"), "/usr/bin/chromium-browser", "/usr/bin/chromium")
                 if p and Path(p).exists()), None)
# Named devices: deviceScaleFactor, user agent and touch as Playwright defines them.
PHONES = ("iPhone SE", "iPhone 13", "Galaxy S5")
SHOTS = os.environ.get("MOBILE_SCREENSHOTS")


def _png(rgb=(232, 232, 228)):
    raw = b"".join(b"\0" + bytes(rgb) * 256 for _ in range(256))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))  # noqa: E731
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 256, 256, 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


TILE = _png()


# --- site, server, browser --------------------------------------------------------------------

def add_query_grid(site: Path):
    """A synthetic point-query grid over the fixture's analysis area, so the tap inspector can be
    exercised. The public build leaves the inspector out until #8; this is a test-only copy.
    Quadrants (north-west, north-east, south-west, south-east): line of sight, blocked, unknown,
    outside the analysis area."""
    area = json.loads((site / "data/analysis-area.geojson").read_text())
    ring = next(f for f in area["features"] if f["geometry"]["type"] == "Polygon")["geometry"]["coordinates"][0]
    lons, lats = [p[0] for p in ring], [p[1] for p in ring]
    w, e, s, n = min(lons), max(lons), min(lats), max(lats)
    N, CH, CELL = 40, 20, 1.5
    lon0, lat0 = (w + e) / 2, (s + n) / 2
    kx, ky = N * CELL / (e - w), N * CELL / (n - s)
    meta = {"synthetic": True, "chunk": CH, "rows": N, "cols": N,
            "transform": {"x0": 0.0, "y0": 0.0, "dx": CELL, "dy": -CELL},
            "fields": ["terrain", "exact", "exact_gaps_filled", "exact_gaps_empty", "gdal"],
            "projection": {"lon0": lon0, "lat0": lat0, "terms": [[0, 0], [1, 0], [0, 1]],
                           "cx": [kx * (lon0 - w), kx, 0.0], "cy": [ky * (lat0 - n), 0.0, ky]},
            "sources": {"terrain": {"raster": "synthetic", "raster_sha256": "0" * 64}}}
    q = site / "data/query"
    q.mkdir()
    (q / "meta.json").write_text(json.dumps(meta))

    def cls(r, c):
        return {(0, 0): 1, (0, 1): 2, (1, 0): 3, (1, 1): 4}[(r >= N // 2, c >= N // 2)]
    for R in range(N // CH):
        for C in range(N // CH):
            cells = [cls(R * CH + i, C * CH + j) for i in range(CH) for j in range(CH)]
            planes = {"terrain": cells, "exact": cells, "gdal": cells,
                      "exact_gaps_filled": [2 if v == 3 else v for v in cells],
                      "exact_gaps_empty": [1 if v == 3 else v for v in cells]}
            (q / f"r{R}_c{C}.bin.gz").write_bytes(gzip.compress(b"".join(bytes(planes[f]) for f in meta["fields"])))
    reg = json.loads((site / "layers.json").read_text())
    reg["query"] = {"dir": "data/query", "note": "test only"}
    (site / "layers.json").write_text(json.dumps(reg))
    return {"nw": (n - (n - s) / 4, w + (e - w) / 4), "ne": (n - (n - s) / 4, e - (e - w) / 4),
            "sw": (s + (n - s) / 4, w + (e - w) / 4), "se": (s + (n - s) / 4, e - (e - w) / 4),
            "outside": (n + (n - s), w - (e - w)), "centre": (lat0, lon0)}


RESEARCH_SCENES = {"nw": ("nothing in the way", "clear"), "ne": ("a wall in front", "foreground"),
                   "sw": ("the building's own wing in front", "self")}


def add_research_readout(site: Path, points):
    """The per-part research readout (#13) from the synthetic stepped tower of tests/parts_fixture.py,
    placed at three of the grid's quadrants. Test-only: no build ships data/research/."""
    import parts_fixture
    doc = parts_fixture.document([(v, points[k]) for k, v in RESEARCH_SCENES.items()])
    (site / "data/research").mkdir(parents=True)
    (site / "data/research/capitol-parts.json").write_text(json.dumps(doc, allow_nan=False))


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    if CHROMIUM is None:
        pytest.skip("no Chromium executable (set CHROMIUM)")
    root = tmp_path_factory.mktemp("pages")
    built = os.environ.get("CAPITOL_SITE")
    site = root / PREFIX
    if built:
        shutil.copytree(built, site)
    else:
        import build_site
        build_site.main(["--out", str(site), "--fixture"])
    shutil.copytree(site, root / "inspect")
    points = add_query_grid(root / "inspect")
    add_research_readout(root / "inspect", points)

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(root)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield {"url": f"http://127.0.0.1:{srv.server_port}/", "points": points, "site": site}
    srv.shutdown()


@pytest.fixture(scope="module")
def pw():
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROMIUM)
        yield p, browser
        browser.close()


def open_page(pw, server, device, path=f"{PREFIX}/", tiles="ok", block=()):
    p, browser = pw
    opts = dict(p.devices[device]) if device != "desktop" else {"viewport": {"width": 1280, "height": 800}}
    opts.pop("default_browser_type", None)
    ctx = browser.new_context(**opts)
    if tiles == "ok":
        ctx.route("https://tile.openstreetmap.org/**", lambda r: r.fulfill(status=200, body=TILE,
                                                                             content_type="image/png"))
    else:
        ctx.route("https://tile.openstreetmap.org/**", lambda r: r.abort())
    for pattern in block:
        ctx.route(f"**/{pattern}", lambda r: r.fulfill(status=404, body="not found"))
    page = ctx.new_page()
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(server["url"] + path)
    page.wait_for_function("document.getElementById('models').dataset.state || "
                           "document.getElementById('status').textContent")
    page.wait_for_timeout(300)        # let fitBounds and the panel settle
    page.errors = errors
    return page


def shot(page, name):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(SHOTS) / f"{name}.png"))


def box(page, selector):
    return page.eval_on_selector(selector, "e => { const b = e.getBoundingClientRect(); "
                                           "return {x: b.left, y: b.top, w: b.width, h: b.height}; }")


def visible_map_fraction(page):
    """Share of the viewport height not covered by the banner or the panel."""
    return page.evaluate("""() => {
      const v = (s) => { const e = document.querySelector(s); return e && !e.hidden ? e.getBoundingClientRect() : null; };
      const b = v('#synthetic-banner'), p = v('#panel');
      const top = b ? b.bottom : 0;
      const bottom = p && p.top > innerHeight / 2 ? p.top : innerHeight;   // phones: panel docked at the bottom
      const right = p && p.top <= innerHeight / 2 ? p.left : innerWidth;   // desktop: panel at the right
      return ((bottom - top) * right) / (innerWidth * innerHeight);
    }""")


ALL = PHONES + ("desktop",)


# --- layout -----------------------------------------------------------------------------------

@pytest.mark.parametrize("device", ALL)
def test_no_horizontal_scrolling(pw, server, device):
    page = open_page(pw, server, device)
    m = page.evaluate("({w: innerWidth, doc: document.documentElement.scrollWidth, body: document.body.scrollWidth,"
                      " panel: document.getElementById('panel').scrollWidth - document.getElementById('panel').clientWidth})")
    assert m["doc"] <= m["w"] and m["body"] <= m["w"], m
    assert m["panel"] <= 0, m                     # the panel itself does not scroll sideways
    assert page.errors == []
    shot(page, f"{device.replace(' ', '_')}-start")


@pytest.mark.parametrize("device", ALL)
def test_controls_are_not_covered_by_the_banner(pw, server, device):
    page = open_page(pw, server, device)
    banner = box(page, "#synthetic-banner")
    assert banner["h"] > 0                        # fixture data: the banner is shown
    for sel in (".leaflet-control-zoom-in", ".leaflet-control-attribution"):
        assert box(page, sel)["y"] >= banner["y"] + banner["h"] - 0.5, sel


@pytest.mark.parametrize("device", PHONES)
def test_panel_leaves_map_area_and_can_be_hidden(pw, server, device):
    page = open_page(pw, server, device)
    open_frac = visible_map_fraction(page)
    assert open_frac >= 0.40, open_frac
    page.get_by_role("button", name="Hide panel").tap()
    assert page.get_by_role("button", name="Show panel").get_attribute("aria-expanded") == "false"
    assert visible_map_fraction(page) >= 0.75
    shot(page, f"{device.replace(' ', '_')}-panel-hidden")
    page.get_by_role("button", name="Show panel").tap()
    assert page.locator("#panel-body").is_visible()


def test_desktop_panel_leaves_most_of_the_map(pw, server):
    page = open_page(pw, server, "desktop")
    assert visible_map_fraction(page) >= 0.6
    shot(page, "desktop-start")


# --- map interaction --------------------------------------------------------------------------

def touch_gesture(cdp, starts, ends, steps=12):
    """Move one or two touch points from starts to ends (CSS px), as a finger would."""
    pts = lambda f: [{"x": a[0] + (b[0] - a[0]) * f, "y": a[1] + (b[1] - a[1]) * f, "id": i}  # noqa: E731
                     for i, (a, b) in enumerate(zip(starts, ends))]
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": pts(0)})
    for k in range(1, steps + 1):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": pts(k / steps)})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


@pytest.mark.parametrize("device", ("iPhone 13", "Galaxy S5"))
def test_map_pans_and_pinch_zooms_by_touch(pw, server, device):
    page = open_page(pw, server, device)
    cdp = page.context.new_cdp_session(page)
    state = lambda: page.evaluate("({z: map.getZoom(), c: map.getCenter()})")  # noqa: E731
    before = state()
    cx, cy = box(page, "#map")["w"] / 2, box(page, "#panel")["y"] / 2 + 40
    touch_gesture(cdp, [(cx, cy)], [(cx - 120, cy + 60)])
    page.wait_for_timeout(500)
    panned = state()
    assert panned["c"] != before["c"]
    touch_gesture(cdp, [(cx - 20, cy), (cx + 20, cy)], [(cx - 110, cy), (cx + 110, cy)])
    page.wait_for_timeout(800)
    assert state()["z"] > panned["z"]
    # The page itself must not block pinch-zoom for people who need to enlarge text.
    assert "user-scalable=no" not in page.locator("meta[name=viewport]").get_attribute("content")


@pytest.mark.parametrize("device", ("iPhone SE",))
def test_zoom_buttons_work_by_tap(pw, server, device):
    page = open_page(pw, server, device)
    z = page.evaluate("map.getZoom()")
    page.locator(".leaflet-control-zoom-in").tap()
    page.wait_for_timeout(400)
    assert page.evaluate("map.getZoom()") > z


# --- layers control ---------------------------------------------------------------------------

def _targets(page):
    """Each interactive control and its tappable area (an input together with its label)."""
    return page.evaluate("""() => {
      const r = (e) => e.getBoundingClientRect();
      const out = [];
      for (const i of document.querySelectorAll('#panel input:not([disabled]), #panel select')) {
        if (!i.offsetParent) continue;
        const l = document.querySelector(`label[for="${i.id}"]`);
        const a = r(i), b = l ? r(l) : a;
        out.push({id: i.id, w: Math.max(a.right, b.right) - Math.min(a.left, b.left),
                  h: Math.max(a.bottom, b.bottom) - Math.min(a.top, b.top)});
      }
      for (const e of document.querySelectorAll('#panel button, #panel summary, .leaflet-control-zoom a, .leaflet-popup-close-button')) {
        if (!e.offsetParent) continue;
        out.push({id: e.id || e.className || e.tagName, w: r(e).width, h: r(e).height});
      }
      return out;
    }""")


@pytest.mark.parametrize("device", PHONES)
def test_touch_targets_meet_wcag_target_size(pw, server, device):
    page = open_page(pw, server, device)
    small = [t for t in _targets(page) if t["w"] < 24 or t["h"] < 24]
    assert small == []
    zoom = [t for t in _targets(page) if "zoom" in t["id"]]
    assert zoom and all(t["w"] >= 44 and t["h"] >= 44 for t in zoom), zoom


def test_layers_control_shows_only_layers_that_exist(pw, server):
    page = open_page(pw, server, "Galaxy S5")
    reg = json.loads((server["site"] / "layers.json").read_text())
    ids = page.evaluate("[...document.querySelectorAll('#models input, #overlays input')].map(i => i.id)")
    shown = [{"id": i[6:], "disabled": page.locator(f"#{i}").is_disabled()} for i in ids
             if page.locator(f"#{i}").is_visible()]
    available = {d["id"] for d in reg["models"] + reg["overlays"] if d["status"] == "available"}
    assert {s["id"] for s in shown} == available and not any(s["disabled"] for s in shown)
    for d in reg["models"] + reg["overlays"]:      # each one that is shown has its data in the build
        if d["id"] in available:
            for key in ("data", "meta"):
                if d.get(key):
                    assert (server["site"] / d[key]).exists(), d[key]
    planned = {d["id"] for d in reg["models"] + reg["overlays"] if d["status"] != "available"}
    assert planned and all(not page.locator(f"#layer-{i}").is_visible() for i in planned)


@pytest.mark.parametrize("device", ("Galaxy S5",))
def test_switching_layers_by_tap_updates_map_and_legend(pw, server, device):
    page = open_page(pw, server, device)
    page.get_by_role("radio", name="2024 surveyed surface GDAL").tap()
    page.wait_for_function("JSON.parse(document.getElementById('models').dataset.state).active === 'surveyed-surface'")
    assert "eye level" in page.locator("#legend-items").inner_text().lower()
    page.get_by_role("radio", name="Terrain only", exact=True).tap()
    page.wait_for_function("JSON.parse(document.getElementById('models').dataset.state).active === 'terrain-only'")
    assert page.errors == []


def test_controls_have_accessible_names_and_keyboard_focus(pw, server):
    page = open_page(pw, server, "desktop")
    unnamed = page.evaluate("[...document.querySelectorAll('#panel input, #panel select')]"
                            ".filter(i => !(i.labels && i.labels.length) && !i.getAttribute('aria-label')).map(i => i.id)")
    assert unnamed == []
    seen = set()
    for _ in range(25):
        page.keyboard.press("Tab")
        seen.add(page.evaluate("document.activeElement.id || document.activeElement.className"))
    assert {"panel-toggle", "layer-terrain-only"} <= seen
    page.focus("#layer-terrain-only")
    page.keyboard.press("ArrowDown")              # radios: arrow keys move the selection
    page.wait_for_function("JSON.parse(document.getElementById('models').dataset.state).active === 'surveyed-surface'")


# --- legend and explanation -------------------------------------------------------------------

CONTRAST = """(sel) => {
  const lum = (c) => { const [r, g, b] = c.match(/[\\d.]+/g).slice(0, 3).map(v => { v /= 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const bg = (e) => { for (; e; e = e.parentElement) { const c = getComputedStyle(e).backgroundColor;
    if (!/rgba\\(.*, 0\\)$/.test(c) && c !== 'transparent') return c; } return 'rgb(255,255,255)'; };
  const out = [];
  for (const e of document.querySelectorAll(sel)) {
    if (!e.offsetParent || ![...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
    const s = getComputedStyle(e), a = lum(s.color), b = lum(bg(e));
    out.push({text: e.textContent.trim().slice(0, 40), px: parseFloat(s.fontSize),
              ratio: (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)});
  }
  return out;
}"""


@pytest.mark.parametrize("device", PHONES)
def test_legend_and_explanation_are_readable(pw, server, device):
    page = open_page(pw, server, device)
    items = page.evaluate(CONTRAST, "#legend *, #about *, #synthetic-banner, #status, .lede")
    assert items, "legend and explanation have text"
    assert [i for i in items if i["px"] < 12] == []
    assert [i for i in items if i["ratio"] < 4.5] == []
    legend = page.locator("#legend-items li")
    assert legend.count() >= 3                    # the fixture's terrain classes
    # The legend is reachable inside the panel (scrolling the panel, not the page).
    page.locator("#legend").scroll_into_view_if_needed()
    assert page.locator("#legend-items").is_visible()
    assert page.evaluate("document.scrollingElement.scrollTop") == 0
    shot(page, f"{device.replace(' ', '_')}-legend")
    page.locator("#about").scroll_into_view_if_needed()
    assert "model" in page.locator("#about-text").inner_text().lower()
    assert page.locator("#about-limitations li").count() >= 1 or page.locator("#about-excludes li").count() >= 1


@pytest.mark.parametrize("device", PHONES)
def test_legend_is_on_screen_without_scrolling_on_a_phone(pw, server, device):
    """Small phones (#1): the legend is above the layer list, so its heading and first entries are
    inside the docked panel as it opens, and it comes before the layers in reading order too."""
    page = open_page(pw, server, device)
    panel = box(page, "#panel")
    first = box(page, "#legend-items li")
    assert box(page, "#legend-title")["y"] >= panel["y"]
    assert first["y"] + first["h"] <= panel["y"] + panel["h"], (first, panel)
    order = page.evaluate("[...document.querySelectorAll('#panel-body > *')].map(e => e.id || e.className)")
    assert order.index("legend") < order.index("models") < order.index("about"), order
    # Reaching the layer list is a short scroll of the panel, not of the page.
    need = page.evaluate("""() => { const p = document.getElementById('panel'), pb = p.getBoundingClientRect();
      const r = document.querySelector('#models input:not([disabled])').closest('.layer').getBoundingClientRect();
      return r.bottom - pb.top + p.scrollTop - p.clientHeight; }""")
    assert need <= 240, need                      # px of panel scroll until the first layer control is whole
    page.locator("#models input").first.scroll_into_view_if_needed()
    assert page.evaluate("document.scrollingElement.scrollTop") == 0
    shot(page, f"{device.replace(' ', '_')}-legend-first")


def test_desktop_keeps_the_legend_below_the_layer_list(pw, server):
    page = open_page(pw, server, "desktop")
    order = page.evaluate("[...document.querySelectorAll('#panel-body > *')].map(e => e.id || e.className)")
    assert order.index("models") < order.index("legend") < order.index("about"), order


@pytest.mark.parametrize("device", PHONES)
def test_panel_toggle_and_layers_are_within_thumb_reach(pw, server, device):
    """Controls used often sit in the lower part of the screen (the docked panel); the panel
    toggle is a full-size target there. Thumb reach is a rule of thumb, not a measurement."""
    page = open_page(pw, server, device)
    vh = page.evaluate("innerHeight")
    t = box(page, "#panel-toggle")
    assert t["y"] >= vh * 0.45 and t["h"] >= 32 and t["w"] >= 44, t
    page.get_by_role("radio", name="2024 surveyed surface GDAL").tap()     # after a panel scroll
    page.wait_for_function("JSON.parse(document.getElementById('models').dataset.state).active === 'surveyed-surface'")
    assert "eye level" in page.locator("#legend-items").inner_text().lower()


# --- attribution ------------------------------------------------------------------------------

CREDITS = ("OpenStreetMap", "USGS 3DEP", "NV5", "WisconsinView", "UW–Madison SCO", "Capitol Views")


def attribution(page):
    return page.evaluate("""() => { const a = document.querySelector('.leaflet-control-attribution');
      const b = a.getBoundingClientRect(), lh = parseFloat(getComputedStyle(a).lineHeight);
      // Lines of text: the distinct line positions of the visible text runs (the button excluded).
      const tops = new Set(), w = document.createTreeWalker(a, NodeFilter.SHOW_TEXT);
      for (let n; (n = w.nextNode());) {
        if (n.parentElement.closest('.attr-more')) continue;
        const r = document.createRange(); r.selectNodeContents(n);
        for (const q of r.getClientRects()) if (q.width > 0) tops.add(Math.round((q.top - b.top) / lh));
      }
      return {text: a.innerText, h: b.height, w: b.width, x: b.left, lines: tops.size, px: parseFloat(getComputedStyle(a).fontSize)}; }""")


@pytest.mark.parametrize("device", PHONES)
def test_attribution_is_compact_and_names_every_credit(pw, server, device):
    page = open_page(pw, server, device)
    a = attribution(page)
    for c in CREDITS:
        assert c in a["text"], (c, a["text"])
    vw = page.evaluate("innerWidth")
    # Two lines from 360 px wide; three on a 320 px phone (four before, with the Leaflet credit).
    assert a["lines"] <= (2 if vw >= 360 else 3) and a["px"] >= 11, a
    assert a["x"] >= box(page, ".leaflet-control-zoom")["x"] + box(page, ".leaflet-control-zoom")["w"], a  # beside zoom
    assert a["x"] + a["w"] <= vw
    # The OSM copyright link stays visible and is the text "OpenStreetMap" (OSMF guidelines).
    osm = page.locator(".leaflet-control-attribution a[href='https://www.openstreetmap.org/copyright']")
    assert osm.is_visible() and osm.inner_text() == "OpenStreetMap"
    btn = page.get_by_role("button", name="Show full credits")
    b = btn.bounding_box()
    assert b["width"] >= 24 and b["height"] >= 24, b
    shot(page, f"{device.replace(' ', '_')}-attribution")


@pytest.mark.parametrize("device", ("iPhone SE", "Galaxy S5"))
def test_attribution_expands_to_the_full_credit_and_back(pw, server, device):
    page = open_page(pw, server, device)
    z = page.evaluate("map.getZoom()")
    short = attribution(page)
    page.get_by_role("button", name="Show full credits").tap()
    full = attribution(page)
    assert "Elevation: USGS 3DEP Dane County 2024 (NV5 Geospatial; WisconsinView / UW–Madison SCO)" in full["text"]
    assert "Model by Capitol Views" in full["text"] and full["h"] > short["h"]
    assert page.get_by_role("button", name="Show short credits").get_attribute("aria-expanded") == "true"
    assert page.locator(".leaflet-control-attribution a[href='https://www.openstreetmap.org/copyright']").is_visible()
    shot(page, f"{device.replace(' ', '_')}-attribution-open")
    # Controls still clear of the banner, and the tap did not reach the map.
    banner = box(page, "#synthetic-banner")
    assert box(page, ".leaflet-control-attribution")["y"] >= banner["y"] + banner["h"] - 0.5
    assert page.evaluate("map.getZoom()") == z and page.locator(".leaflet-popup").count() == 0
    page.get_by_role("button", name="Show short credits").tap()
    assert attribution(page)["h"] == pytest.approx(short["h"], abs=1)
    assert page.errors == []


def test_desktop_attribution_is_the_full_credit_without_a_button(pw, server):
    page = open_page(pw, server, "desktop")
    a = attribution(page)
    assert "Elevation: USGS 3DEP Dane County 2024 (NV5 Geospatial; WisconsinView / UW–Madison SCO)" in a["text"]
    assert "Leaflet" in a["text"] and not page.locator(".attr-more").is_visible()


def test_panel_credits_carry_the_full_wording(pw, server):
    page = open_page(pw, server, "iPhone SE")
    text = page.locator("#credits").inner_text()
    for c in ("OpenStreetMap contributors", "Open Database License", "3D Elevation Program (3DEP)", "NV5 Geospatial",
              "WisconsinView", "UW–Madison", "Capitol Views", "Leaflet"):
        assert c in text, c


# --- tap to inspect ---------------------------------------------------------------------------

def tap_at(page, lat, lon):
    pt = page.evaluate(f"(() => {{ const p = map.latLngToContainerPoint([{lat}, {lon}]); return [p.x, p.y]; }})()")
    m = box(page, "#map")
    page.wait_for_timeout(400)                    # two taps in quick succession would be a double tap
    page.touchscreen.tap(m["x"] + pt[0], m["y"] + pt[1])
    page.wait_for_timeout(400)                    # popup auto-pan
    page.wait_for_selector(".leaflet-popup-content .inspect, .leaflet-popup-content:has-text('Outside')")
    return page.locator(".leaflet-popup-content").inner_text()


def test_public_build_has_no_tap_inspector_yet(pw, server):
    reg = json.loads((server["site"] / "layers.json").read_text())
    assert "query" not in reg                     # left out of the public build until #8
    assert "research" not in json.dumps(reg)      # nor the research readout, under any key
    assert not (server["site"] / "data/research").exists()


@pytest.mark.parametrize("device", ("iPhone 13", "Galaxy S5"))
def test_tap_shows_a_dismissible_result_for_each_state(pw, server, device):
    pts = server["points"]
    page = open_page(pw, server, device, path="inspect/?z=19&lat={}&lon={}".format(*pts["centre"]))
    page.get_by_role("button", name="Hide panel").tap()
    expected = {"nw": "line of sight", "ne": "blocked", "sw": "unknown", "se": "outside the analysis area"}
    for k, want in expected.items():
        page.evaluate("([la, lo]) => map.setView([la, lo], 19, {animate: false})", list(pts[k]))
        text = tap_at(page, *pts[k])
        assert f"Terrain only: {want}" in text, (k, text)
        assert "model" in text.lower() and "not an observation" in text.lower()
        pop, close = box(page, ".leaflet-popup"), box(page, ".leaflet-popup-close-button")
        vw = page.evaluate("innerWidth")
        assert pop["x"] >= 0 and pop["x"] + pop["w"] <= vw, pop          # the whole result is on screen
        assert close["w"] >= 24 and close["h"] >= 24 and close["y"] >= box(page, ".leaflet-control-attribution")["y"] \
            + box(page, ".leaflet-control-attribution")["h"], close   # and its close button is not under a control
        if k == "sw":                             # unknown names both gap scenarios' answers
            assert "gaps filled → blocked" in text and "gaps empty → line of sight" in text, text
        if k == "nw":
            shot(page, f"{device.replace(' ', '_')}-inspect")
        page.locator(".leaflet-popup-close-button").tap()
        page.wait_for_selector(".leaflet-popup", state="detached")
    page.evaluate("([la, lo]) => map.setView([la, lo], 16, {animate: false})", list(pts["outside"]))
    text = tap_at(page, *pts["outside"])
    assert "Outside the analysis area" in text
    page.locator(".leaflet-popup-close-button").tap()
    page.wait_for_selector(".leaflet-popup", state="detached")
    assert page.errors == []


# --- failures ---------------------------------------------------------------------------------

def test_base_map_failure_is_reported_and_layers_still_draw(pw, server):
    page = open_page(pw, server, "Galaxy S5", tiles="fail")
    page.wait_for_selector("#basemap-status:not([hidden])")
    assert page.locator("#basemap-status").is_visible()
    assert json.loads(page.locator("#models").get_attribute("data-state"))["active"] == "terrain-only"
    shot(page, "Galaxy_S5-basemap-failed")


def test_model_data_failure_is_visible_on_a_phone_and_controls_stay_honest(pw, server):
    page = open_page(pw, server, "iPhone SE", block=("terrain-only.geojson",))
    st = page.locator("#status")
    assert "Could not load Terrain only" in st.inner_text()
    b, panel = box(page, "#status"), box(page, "#panel")
    assert panel["y"] <= b["y"] and b["y"] + b["h"] <= panel["y"] + panel["h"]   # inside the visible panel
    state = json.loads(page.locator("#models").get_attribute("data-state"))
    assert state["active"] is None and state["radio"] is None   # nothing claims to be shown
    shot(page, "iPhone_SE-layer-failed")


def test_registry_failure_is_reported(pw, server):
    page = open_page(pw, server, "Galaxy S5", block=("layers.json",))
    assert "Could not load layers.json" in page.locator("#status").inner_text()
    assert page.locator("#status").is_visible()


def test_overlay_failure_unchecks_the_overlay(pw, server):
    page = open_page(pw, server, "Galaxy S5", block=("buildings.geojson",))
    cb = page.locator("#layer-building-footprints")
    cb.tap()
    page.wait_for_function("document.getElementById('status').textContent.includes('Could not load')")
    assert not cb.is_checked()


def test_inspector_failure_is_reported_in_the_panel(pw, server):
    pts = server["points"]
    page = open_page(pw, server, "Galaxy S5", path="inspect/?z=19&lat={}&lon={}".format(*pts["nw"]),
                     block=("r0_c0.bin.gz",))
    page.get_by_role("button", name="Hide panel").tap()
    m = box(page, "#map")
    page.touchscreen.tap(m["w"] / 2, m["y"] + m["h"] / 2)
    page.wait_for_selector(".leaflet-popup-content:has-text('Could not read the analysis grid')")


# --- research prototype: per-part readout (#3 / #13) ---------------------------------------------

@pytest.mark.parametrize("path", ("inspect/", f"{PREFIX}/"))
def test_research_readout_is_off_by_default(pw, server, path):
    p, browser = pw
    page = open_page(pw, server, "Galaxy S5", path=path)
    urls = []
    page.on("request", lambda r: urls.append(r.url))
    page.reload()
    page.wait_for_function("document.getElementById('models').dataset.state")
    page.wait_for_timeout(300)
    assert not [u for u in urls if "research" in u]
    assert page.locator("#research-note").count() == 0
    if path == "inspect/":
        pts = server["points"]
        page.get_by_role("button", name="Hide panel").tap()
        page.evaluate("([la, lo]) => map.setView([la, lo], 19, {animate: false})", list(pts["nw"]))
        assert "Capitol parts" not in tap_at(page, *pts["nw"])


@pytest.mark.parametrize("device", ("iPhone SE", "iPhone 13", "Galaxy S5"))
def test_research_readout_names_the_cause_of_hiding(pw, server, device):
    pts = server["points"]
    page = open_page(pw, server, device, path="inspect/?research=parts&z=19&lat={}&lon={}".format(*pts["nw"]))
    assert "Not part of the public map" in page.locator("#research-note").inner_text()
    page.get_by_role("button", name="Hide panel").tap()
    expect = {
        "nw": ["Statue: clear", "Drum and colonnade: clear", "Dome group, statue to drum: clear, 100%"],
        "ne": ["Drum and colonnade: hidden by a foreground obstruction",
               "Dome, lower half: partly visible", "the rest is hidden by a foreground obstruction",
               "Statue: clear", "Map result (line to the statue tip): blocked"],
        "sw": ["Drum and colonnade: not in view from here: another part of the Capitol (the building itself) hides it",
               "Dome, upper half: clear"],
    }
    for k, wants in expect.items():
        page.evaluate("([la, lo]) => map.setView([la, lo], 19, {animate: false})", list(pts[k]))
        page.wait_for_timeout(200)
        page.evaluate("([la, lo]) => map.fire('click', {latlng: L.latLng(la, lo)})", list(pts[k]))
        page.wait_for_selector(".leaflet-popup-content .research")
        text = page.locator(".leaflet-popup-content").inner_text()
        for w in wants:
            assert w in text, (k, w, text)
        for must in ("Research prototype", "Part bands unverified", "Leaf-off", "2.5-D", "SYNTHETIC",
                     "Terrain only:"):          # the model classes are still shown above it
            assert must in text, (k, must)
        parts = text.split("Dome group")[0]
        if k == "ne":                             # a wall in front: no part is blamed on the building
            assert "not in view" not in parts
        if k == "sw":                             # the building's own wing: nothing blamed on the foreground
            assert "foreground" not in parts
        pop, close = box(page, ".leaflet-popup"), box(page, ".leaflet-popup-close-button")
        assert pop["x"] >= 0 and pop["x"] + pop["w"] <= page.evaluate("innerWidth")
        assert close["y"] >= 0 and close["w"] >= 24
        shot(page, f"{device.replace(' ', '_')}-research-{k}")
        page.locator(".leaflet-popup-close-button").tap()
        page.wait_for_selector(".leaflet-popup", state="detached")
    assert page.errors == []


def test_research_readout_says_where_it_has_no_data(pw, server):
    pts = server["points"]
    page = open_page(pw, server, "Galaxy S5", path="inspect/?research=parts&z=19&lat={}&lon={}".format(*pts["se"]))
    page.get_by_role("button", name="Hide panel").tap()
    page.evaluate("([la, lo]) => map.fire('click', {latlng: L.latLng(la, lo)})", list(pts["se"]))
    page.wait_for_selector(".leaflet-popup-content .research")
    assert "parts are computed only at 3 research viewpoints" in page.locator(".leaflet-popup-content").inner_text()


def test_research_flag_on_the_public_build_fails_quietly(pw, server):
    page = open_page(pw, server, "Galaxy S5", path=f"{PREFIX}/?research=parts")
    assert page.locator("#research-note").is_visible()
    page.get_by_role("button", name="Hide panel").tap()
    c = page.evaluate("[map.getCenter().lat, map.getCenter().lng]")
    page.evaluate("([la, lo]) => map.fire('click', {latlng: L.latLng(la, lo)})", c)
    page.wait_for_selector(".leaflet-popup-content .research")
    assert "No research readout is loaded" in page.locator(".leaflet-popup-content").inner_text()
    assert page.errors == []
