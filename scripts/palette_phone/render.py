"""Phone palette review (#12, #3), step 1 of 2. Local review only: nothing here is published.

Usage (host Python with Playwright, Pillow, numpy; CHROMIUM as in the README):
  python scripts/palette_phone/render.py WORK
WORK holds siteA/ (atlas-v1 built with src/release_bundle.py from the live bundle) and siteB/
(the same profile from a local stone/plum candidate made with src/prepare_release.py; see
docs/palette-review.md). Writes WORK/raw/ and WORK/osm/ (cache). Then run measure.py.

Render matched phone views of atlas-v1 (siteA) and stone/plum (siteB) in headless Chromium.
OSM tiles are served from a local cache; missing tiles are fetched once, sequentially, with a
generic identifying User-Agent (OSM tile usage policy)."""
import functools, http.server, json, os, sys, threading, time, urllib.request
from pathlib import Path
from playwright import sync_api

W = Path(sys.argv[1]).resolve()
HERE = Path(__file__).resolve().parent
CACHE = W / "osm"
SEED = Path(os.environ.get("OSM_SEED", HERE.parents[1] / "data/derived/palette_review/osm"))   # read only
RAW = W / "raw"
UA = "CapitolViewsPaletteReview/1.0 (private low-volume review render; cached)"
fetched = []

VIEWS = json.loads((HERE / "views.json").read_text())


def tile(z, x, y):
    p = CACHE / str(z) / str(x) / f"{y}.png"
    if p.exists():
        return p.read_bytes()
    s = SEED / str(z) / f"{x}_{y}.png"
    p.parent.mkdir(parents=True, exist_ok=True)
    if s.exists():
        p.write_bytes(s.read_bytes())
        return p.read_bytes()
    req = urllib.request.Request(f"https://tile.openstreetmap.org/{z}/{x}/{y}.png", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        b = r.read()
    p.write_bytes(b)
    fetched.append((z, x, y))
    time.sleep(0.3)
    return b


lock = threading.Lock()


def osm_route(route):
    z, x, y = route.request.url.rstrip(".png").split("/")[-3:]
    y = y.removesuffix(".png")
    with lock:
        try:
            b = tile(int(z), int(x), int(y))
        except Exception as e:  # noqa: BLE001
            print("osm fail", z, x, y, e)
            return route.abort()
    route.fulfill(status=200, body=b, content_type="image/png")


def serve(d):
    class Q(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=str(d)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


HIDE = "#panel{display:none !important} .leaflet-control-zoom{display:none !important}"


def settle(page):
    page.wait_for_function("document.getElementById('models').dataset.state")
    page.wait_for_load_state("networkidle")
    page.wait_for_function("""() => [...document.querySelectorAll('.leaflet-tile')]
        .every(t => t.complete && (t.classList.contains('leaflet-tile-loaded') || t.src.includes('/data/tiles/')))""")
    page.wait_for_timeout(400)


def main():
    RAW.mkdir(exist_ok=True)
    srvs = {k: serve(W / f"site{k}") for k in "AB"}
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("CHROMIUM", "/usr/bin/chromium-browser"))
        ctx = b.new_context(viewport={"width": 390, "height": 560}, device_scale_factor=1, is_mobile=True,
                            has_touch=True)
        ctx.route("https://tile.openstreetmap.org/**", osm_route)
        page = ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        for v in VIEWS:
            for k in "AB":
                for layers in v.get("layers", ["terrain,surface"]):
                    url = (f"http://127.0.0.1:{srvs[k].server_port}/?layers={layers}&engine=exact"
                           f"&z={v['z']}&lat={v['lat']}&lon={v['lon']}")
                    page.goto(url)
                    page.add_style_tag(content=HIDE)
                    settle(page)
                    st = page.eval_on_selector("#models", "e => e.dataset.state")
                    tag = layers.replace(",", "+")
                    page.screenshot(path=str(RAW / f"{v['id']}-{tag}-{k}.png"))
                    pl = page.eval_on_selector_all(".class-tiles img", "ts => ts.filter(t => t.classList.contains('leaflet-tile-loaded')).map(t => { const b = t.getBoundingClientRect(); return {src: t.src.split('/data/tiles/')[1], x: b.left, y: b.top, w: b.width}; })")
                    (RAW / f"{v['id']}-{tag}-{k}.tiles.json").write_text(json.dumps(pl))
                    print(v["id"], tag, k, st[:120], len(pl))
            # basemap only (class tiles refused), same extent
            page.route("**/data/tiles/**", lambda r: r.fulfill(status=404, body="x"))
            page.goto(f"http://127.0.0.1:{srvs['A'].server_port}/?layers=terrain,surface&engine=exact"
                      f"&z={v['z']}&lat={v['lat']}&lon={v['lon']}")
            page.add_style_tag(content=HIDE)
            settle(page)
            page.screenshot(path=str(RAW / f"{v['id']}-base.png"))
            page.add_style_tag(content=".leaflet-map-pane > .leaflet-pane:not(.leaflet-tile-pane) {display:none !important}")
            page.wait_for_timeout(200)
            page.screenshot(path=str(RAW / f"{v['id']}-base-novector.png"))
            page.unroute("**/data/tiles/**")
        # legend panels, as the phone viewer shows them, at the neighbourhood view
        ctx2 = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True,
                             has_touch=True)
        ctx2.route("https://tile.openstreetmap.org/**", osm_route)
        pg = ctx2.new_page()
        for k in "AB":
            for z in (13, 15):
                pg.goto(f"http://127.0.0.1:{srvs[k].server_port}/?layers=terrain,surface&engine=exact"
                        f"&z={z}&lat=43.0747&lon=-89.3842")
                settle(pg)
                pg.eval_on_selector("#legend", "e => e.scrollIntoView()")
                pg.wait_for_timeout(200)
                pg.screenshot(path=str(RAW / f"legend-z{z}-{k}.png"))
                (RAW / f"legend-z{z}-{k}.txt").write_text(pg.inner_text("#legend"))
        b.close()
    print("page errors:", errs)
    print("OSM tiles fetched from the network:", len(fetched))


if __name__ == "__main__":
    main()
