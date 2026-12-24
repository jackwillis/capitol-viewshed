// Capitol Views experimental map: one model layer at a time over an OSM base map.
// Layer definitions come from layers.json; generated data from web/data/ (see README).
"use strict";

// Canvas rendering: the model layers have tens of thousands of polygons, too many for SVG on a phone.
const map = L.map("map", { zoomSnap: 0.5, preferCanvas: true }).setView([43.0705, -89.392], 14);
// Every credit stays in the attribution. On phones (#1) a short form of the elevation credit is
// shown on one line and the full wording opens with the "Credits" button; the OSM copyright link
// is in both forms (OSMF attribution guidelines: "OpenStreetMap" linked to /copyright, in a corner).
const PHONE = window.matchMedia("(max-width: 700px)");
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a><span class="attr-long"> contributors</span>'
    + ' | <span class="attr-long">Elevation: USGS 3DEP Dane County 2024 (NV5 Geospatial; WisconsinView / UW–Madison SCO)</span>'
    + '<span class="attr-short">USGS 3DEP (NV5; WisconsinView, <span class="nw">UW–Madison SCO</span>)</span>'
    + ' | <span class="attr-long">Model by </span>Capitol Views'
    + '<button type="button" class="attr-more" aria-expanded="false" aria-label="Show full credits">More</button>',
}).on("tileerror", () => { document.getElementById("basemap-status").hidden = false; })
  .on("tileload", () => { document.getElementById("basemap-status").hidden = true; })
  .addTo(map);
// On phones the panel covers the bottom of the map: keep the attribution visible at the top.
// The Leaflet credit moves to the panel's credits there, to keep the attribution to one or two lines.
if (PHONE.matches) map.attributionControl.setPosition("topright").setPrefix(false);
// Expand / collapse the full credit wording (phones). Leaflet stops these taps reaching the map.
map.attributionControl.getContainer().addEventListener("click", (e) => {
  const b = e.target.closest(".attr-more");
  if (!b) return;
  const open = b.getAttribute("aria-expanded") !== "true";
  map.attributionControl.getContainer().classList.toggle("attr-open", open);
  b.setAttribute("aria-expanded", String(open));
  b.setAttribute("aria-label", open ? "Show short credits" : "Show full credits");
  b.textContent = open ? "Less" : "More";
  placeBelowBanner();
});
// Model fills sit below labels-free OSM raster; keep them in their own pane for ordering.
map.createPane("models").style.zIndex = 410;
map.createPane("overlays").style.zIndex = 420;
// Experimental layers computed outside the analysis area (#13) sit above its veil, so computed
// points are never shaded as "not computed"; where they draw nothing (transparent), the veil stays.
map.createPane("beyond").style.zIndex = 425;

const status = (msg) => { document.getElementById("status").textContent = msg; };
const el = (tag, attrs = {}, text) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
};

let registry, activeModel = null;
const loaded = {};

async function getJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

const classesOf = (def) => registry.classSets[def.classes || "terrain"];

function styleFor(def, cls) {
  const c = classesOf(def)[cls] || { fill: "#000", opacity: 0.2 };
  return {
    pane: "models", stroke: cls === "unknown", color: "#555", weight: 1, dashArray: "4 3",
    fillColor: c.fill, fillOpacity: c.opacity,
  };
}

async function loadModel(def) {
  if (loaded[def.id]) return loaded[def.id];
  status(`Loading ${def.title}…`);
  if (def.tiles) {
    // Pre-rendered class tiles (z12-18), drawn in the models pane so the basemap's CSS filter
    // does not touch them. No detectRetina: a 3x screen would otherwise load the next zoom's
    // tiles and switch the unknown treatment (hatch / fill) one zoom early.
    const meta = def.meta ? await getJSON(def.meta).catch(() => null) : null;
    const layer = L.tileLayer(def.tiles, { pane: "models", minNativeZoom: 12, maxNativeZoom: 18, maxZoom: 19,
                                           className: "class-tiles" });
    loaded[def.id] = { layer, meta };
    status("");
    return loaded[def.id];
  }
  const [gj, meta] = await Promise.all([getJSON(def.data), def.meta ? getJSON(def.meta).catch(() => null) : null]);
  const layer = L.geoJSON(gj, {
    pane: "models",
    style: (f) => styleFor(def, f.properties.class),
    onEachFeature: (f, l) => l.bindTooltip(
      `${(classesOf(def)[f.properties.class] || {}).label || f.properties.class} — ${def.title}: model, not checked`, { sticky: true }),
  });
  loaded[def.id] = { layer, meta };
  status("");
  return loaded[def.id];
}

function renderLegend(def, meta) {
  const ul = document.getElementById("legend-items");
  ul.replaceChildren();
  for (const [key, c] of Object.entries(classesOf(def))) {
    const li = el("li");
    const sw = el("span", { class: "swatch", "aria-hidden": "true" });
    sw.style.background = c.fill; sw.style.opacity = Math.max(c.opacity, 0.25) + 0.3;
    if (c.pattern === "dashed outline") sw.classList.add("dashed");
    if (c.pattern === "grey veil") sw.classList.add("veil");
    if (c.pattern === "none") { sw.classList.add("clear"); sw.style.background = "transparent"; sw.style.opacity = 1; }
    if (c.pattern === "stripes") {
      sw.classList.add("stripes"); sw.style.setProperty("--dark", c.fill); sw.style.setProperty("--light", c.stripe);
      sw.style.background = ""; sw.style.opacity = 1;
    }
    if (key === "inconsistent") {
      // Never silently dropped: say so when the selected results contain none.
      const n = meta && meta.class_cells ? meta.class_cells[key] : undefined;
      li.append(sw, el("span", {}, `${c.label}${n === 0 ? " (none in these results)" : ""}`));
      ul.append(li);
      continue;
    }
    if (c.pattern === "hatch then fill") {
      // Two swatches: hatched over a known class (city / neighbourhood zooms), solid (street zooms).
      sw.classList.add("hatch"); sw.style.setProperty("--hatch", c.fill); sw.style.background = ""; sw.style.opacity = 1;
      const solid = el("span", { class: "swatch", "aria-hidden": "true" });
      solid.style.background = c.fill; solid.style.opacity = 1;
      const present = meta && meta.class_area_fraction ? meta.class_area_fraction[key] : undefined;
      if (present === 0) continue;
      li.append(sw, solid, el("span", {}, `${c.label} (hatched up to zoom 15, solid from zoom 16)`));
      ul.append(li);
      continue;
    }
    const present = meta && meta.class_area_fraction ? meta.class_area_fraction[key] : undefined;
    // Out-of-range is drawn as the veil outside the analysis area, so it is never "none".
    // Classes absent from this layer are left out of its legend.
    if (key !== "out_of_range" && present === 0) continue;
    li.append(sw, el("span", {}, c.label));
    ul.append(li);
  }
  const note = document.getElementById("legend-note");
  note.textContent = def.legendNote || ""; note.hidden = !def.legendNote;
  document.getElementById("about-text").textContent = def.about;
  const fill = (id, items) => document.getElementById(id).replaceChildren(...items.map((t) => el("li", {}, t)));
  fill("about-includes", def.includes || []);
  fill("about-excludes", def.excludes || []);
  fill("about-limitations", def.limitations || []);
  document.getElementById("limits").hidden = !(def.limitations || []).length;
  document.getElementById("about-summary").textContent = meta ? meta.text_summary : "";
  const v = meta && meta.source;
  document.getElementById("about-version").textContent = v && v.rasters
    ? "Data version: " + v.rasters.map((r) => `${r.raster} (SHA-256 ${r.raster_sha256.slice(0, 12)}…, manifest ${r.manifest_sha256.slice(0, 12)}…, ${r.generated_utc})`).join("; ")
      + `. Tiles ${meta.display.tiles}; unknown ${meta.display.unknown}.`
    : v && meta.display
    ? `Data version: analysis of ${meta.generated_utc}; drawn from ${v.raster}${v.raster_sha256 ? ` (SHA-256 ${v.raster_sha256.slice(0, 12)}…)` : ""}`
      + `; Slice 2 manifest ${v.slice2_manifest_sha256.slice(0, 12)}…`
      + (v.solid_column_manifest_sha256 ? `; solid-column manifest ${v.solid_column_manifest_sha256.slice(0, 12)}…` : "")
      + `. Tiles ${meta.display.tiles}; unknown ${meta.display.unknown}.`
    : v
    ? `Data version: analysis of ${meta.generated_utc}; drawn from ${v.raster} (SHA-256 ${v.raster_sha256.slice(0, 12)}…), ${meta.display_cell_ft} ft display cells.`
    : (meta && meta.generated_utc ? `Data version: analysis of ${meta.generated_utc}.` : "");
  const banner = document.getElementById("synthetic-banner");
  banner.hidden = !(meta && meta.synthetic);
  placeBelowBanner();
}

// Keep Leaflet's top controls (zoom, attribution) clear of the synthetic-data banner.
function placeBelowBanner() {
  const b = document.getElementById("synthetic-banner");
  document.documentElement.style.setProperty("--banner-h", b.hidden ? "0px" : `${b.offsetHeight}px`);
}
window.addEventListener("resize", placeBelowBanner);

// Small phones (#1): the panel is docked over the bottom of the map and shows ~240 px, so the
// legend goes above the layer list, where it is on screen without scrolling. The element itself
// moves (not only CSS order), so screen readers and keyboard focus follow the visual order.
const DOCKED = window.matchMedia("(max-width: 640px)");
function placeLegend() {
  const legend = document.getElementById("legend");
  const before = DOCKED.matches ? document.getElementById("models") : document.getElementById("about");
  if (legend.nextElementSibling !== before) before.before(legend);
  document.getElementById("panel").classList.toggle("legend-first", DOCKED.matches);
}
placeLegend();
DOCKED.addEventListener("change", placeLegend);

// Show one model layer (or none). Returns true once the layer and its legend are on the map.
// A later request supersedes an earlier one still loading, so the map, legend and controls
// always describe the most recent selection.
let request = 0;
async function showModel(def) {
  const mine = ++request;
  if (!def) {
    if (activeModel && loaded[activeModel]) map.removeLayer(loaded[activeModel].layer);
    activeModel = null;
    renderEmptyLegend();
    return true;
  }
  try {
    const m = await loadModel(def);
    if (def.meta && !m.meta) throw new Error(`${def.meta} did not load`);
    if (mine !== request) return false;
    renderLegend(def, m.meta);          // first: if it throws, the map is left unchanged
    if (activeModel && loaded[activeModel]) map.removeLayer(loaded[activeModel].layer);
    m.layer.addTo(map); activeModel = def.id;
    return true;
  } catch (e) {
    if (mine === request) status(`Could not load ${def.title}: ${e.message}. Generate it with src/display2.py or src/atlas_tiles.py (see README).`);
    delete loaded[def.id];
    return false;
  }
}

function renderEmptyLegend() {
  document.getElementById("legend-items").replaceChildren(el("li", {}, "No model layer selected."));
  const note = document.getElementById("legend-note"); note.hidden = true;
  for (const id of ["about-text", "about-summary", "about-version"]) document.getElementById(id).textContent = "";
  for (const id of ["about-includes", "about-excludes", "about-limitations"]) document.getElementById(id).replaceChildren();
  document.getElementById("limits").hidden = true;
}

// Outside-the-analysis veil: world polygon with the analysis area as a hole.
function veil(areaFeature) {
  const ring = areaFeature.geometry.coordinates[0].map(([x, y]) => [y, x]);
  // A frame a few degrees around the area, not the whole world: a world-sized ring projects
  // to huge coordinates and renders as seams instead of a fill.
  const lats = ring.map((p) => p[0]), lons = ring.map((p) => p[1]);
  const [s0, n0, w0, e0] = [Math.min(...lats) - 3, Math.max(...lats) + 3, Math.min(...lons) - 4, Math.max(...lons) + 4];
  const world = [[s0, w0], [n0, w0], [n0, e0], [s0, e0]];
  const c = registry.classSets.terrain.out_of_range;
  return L.polygon([world, ring], { pane: "overlays", stroke: false, fillColor: c.fill, fillOpacity: c.opacity,
                                     interactive: false });
}

// Fit the analysis area into the part of the map the panel does not cover.
// ?z=16&lat=43.074&lon=-89.384 opens that view (for review links and screenshots).
const q = new URLSearchParams(location.search);
let fitted = false;
if (q.has("z") && q.has("lat") && q.has("lon")) {
  map.setView([+q.get("lat"), +q.get("lon")], +q.get("z")); fitted = true;
  // &pin=label marks the linked point (review links); it is not a model result.
  if (q.has("pin")) {
    map.whenReady(() => L.circleMarker([+q.get("lat"), +q.get("lon")], { pane: "overlays", radius: 9, color: "#000",
      weight: 2.5, fill: false, dashArray: "2 3" }).bindTooltip(q.get("pin"), { permanent: true, direction: "top" }).addTo(map));
  }
}
function fitToArea(bounds) {
  if (fitted) return;
  fitted = true;
  const p = document.getElementById("panel").getBoundingClientRect();
  const phone = DOCKED.matches;
  map.fitBounds(bounds, { paddingTopLeft: [10, 10], paddingBottomRight: phone ? [10, p.height + 10] : [p.width + 20, 10] });
}

// Overlay legend lines (shown while an overlay with a "legend" entry is on).
const overlayLegend = new Map();
function renderOverlayLegend() {
  const ul = document.getElementById("legend-overlays");
  ul.replaceChildren(...[...overlayLegend.values()].flat().map(([text, cls, fill, opacity]) => {
    if (cls === "heading") return el("li", { class: "legend-heading" }, text);
    const sw = el("span", { class: `swatch ${cls}`, "aria-hidden": "true" });
    if (fill) { sw.style.background = fill; sw.style.opacity = Math.min(1, opacity + 0.05); }
    const li = el("li"); li.append(sw, el("span", {}, text)); return li;
  }));
}
// Legend lines of an overlay: its own classes (if it draws tiles), then its outline entry.
function overlayLegendItems(def) {
  const items = def.classes ? [[`${def.title} (experimental overlay):`, "heading"],
    ...Object.values(registry.classSets[def.classes]).map((c) => [c.label, "", c.fill, c.opacity])] : [];
  if (def.legend) items.push([def.legend, def.swatch || "outline"]);
  return items;
}

const overlayBuilders = {
  // Discovery-view prototype (#12): a destination rule, drawn in the favourable family with a
  // dashed edge so it reads as a place, not as a computed visibility class.
  precinct: (gj, def) => L.geoJSON(gj, {
    pane: "overlays",
    filter: (f) => !def.variant || f.properties.variant === def.variant,
    style: () => ({ color: "#ffffff", weight: 2, dashArray: "6 4", fillColor: def.fill || "#5e3c99", fillOpacity: def.fillOpacity ?? 0.55 }),
    onEachFeature: (f, l) => l.bindTooltip(`At the landmark: Capitol Square (${f.properties.variant}). ${def.note || ""}`, { sticky: true }),
  }),
  "building-footprints": (gj, def) => {
    const layer = L.geoJSON(gj, { pane: "overlays", interactive: false,
                                  style: () => ({ ...def.style, fillOpacity: 0 }) });
    // Outlines below the overlay's minimum zoom would be clutter; hide them there.
    const g = L.layerGroup();
    const sync = () => (map.getZoom() >= (def.minZoom || 0) ? g.addLayer(layer) : g.removeLayer(layer));
    g.on("add", () => { map.on("zoomend", sync); sync(); });
    g.on("remove", () => map.off("zoomend", sync));
    return g;
  },
  "analysis-area": (gj) => {
    const g = L.layerGroup();
    for (const f of gj.features) {
      if (f.geometry.type === "Polygon") {
        veil(f).addTo(g);
        fitToArea(L.geoJSON(f).getBounds());
        L.geoJSON(f, { pane: "overlays", style: { color: "#333", weight: 1.5, dashArray: "6 4", fill: false } }).addTo(g);
      } else {
        L.circleMarker([f.geometry.coordinates[1], f.geometry.coordinates[0]], {
          pane: "overlays", radius: 6, color: "#222", weight: 2, fillColor: "#ffd23f", fillOpacity: 1,
        }).bindTooltip(`${f.properties.label}: ${f.properties.z_ft} ft NAVD88`).addTo(g);
      }
    }
    return g;
  },
  // An experimental layer outside the analysis area (#13): class tiles and the boundary of what was
  // computed, both in the pane above the veil. Solid edge: 3 ft vendor surface under the observer;
  // dashed: the 1.5 ft surface inside the analysis area.
  "strip-tiles": (gj, def) => {
    const g = L.layerGroup();
    L.tileLayer(def.tiles, { pane: "beyond", minNativeZoom: 12, maxNativeZoom: 18, maxZoom: 19,
                             className: "class-tiles" }).addTo(g);
    L.geoJSON(gj, { pane: "beyond", style: (f) => ({ color: "#1a1a1a", weight: 1.2, fill: false,
                                                      dashArray: f.properties.surface === "slice2-1.5ft" ? "5 4" : null }),
                    onEachFeature: (f, l) => l.bindTooltip(`${def.title}: computed points. ${f.properties.label}. A model, not a view or a place to stop.`, { sticky: true }) }).addTo(g);
    return g;
  },
  // Experimental tags (#13): outlines only, so the model classes underneath stay readable.
  "tag-outline": (gj, def) => L.geoJSON(gj, { pane: "overlays", interactive: false, style: () => ({ ...def.style }) }),
  "desk-candidates": (gj) => L.geoJSON(gj, {
    pointToLayer: (f, ll) => L.circleMarker(ll, { pane: "overlays", radius: 6, color: "#222", weight: 2, fillColor: "#fff", fillOpacity: 1 }),
    onEachFeature: (f, l) => l.bindTooltip(`${f.properties.label}<br>${f.properties.status}<br>Terrain-only model: ${f.properties.terrain_only_result}`),
  }),
};

// "About" for an experimental overlay: what it models, its methods and limitations, and its
// version (read from its metadata when it is switched on).
function overlayAbout(def) {
  const d = el("details", { class: "overlay-about", id: `about-${def.id}` });
  d.append(el("summary", {}, "About this experimental layer"), el("p", {}, def.about));
  for (const [title, list] of [["Methods", def.methods], ["Limitations", def.limitations]]) {
    if (!list) continue;
    const ul = el("ul");
    for (const t of list) ul.append(el("li", {}, t));
    d.append(el("h4", {}, title), ul);
  }
  d.append(el("p", { class: "small version" }, ""));
  return d;
}
async function fillOverlayVersion(def, about) {
  const m = await getJSON(def.meta).catch(() => null);
  const p = about.querySelector(".version");
  if (!m) { p.textContent = "Version information did not load."; return; }
  const c = m.classes && m.classes.counts ? m.classes.counts : {};
  p.textContent = `Version ${m.version}, built ${m.generated_utc.slice(0, 10)} (UTC) from the strip run of ${m.run.generated_utc.slice(0, 10)} (UTC): ` +
    `${m.observers.count.toLocaleString()} points (clear ${(c.visible || 0).toLocaleString()}, eye inside ${(c.inside || 0).toLocaleString()}, unknown ${(c.unknown || 0).toLocaleString()}).`;
}

function addControl(container, def, type, name) {
  const row = el("div", { class: `layer ${def.status}` });
  const id = `layer-${def.id}`;
  const input = el("input", { type, id, name });
  const label = el("label", { for: id }, def.title);
  if (def.status !== "available") {
    input.disabled = true;
    label.append(el("span", { class: "note" }, `Not yet available. ${def.note || ""}`));
  } else if (def.note) {
    if (def.experimental) label.append(" ", el("span", { class: "badge" }, "experimental"));
    label.append(el("span", { class: "note" }, def.note));
  }
  row.append(input, label);
  container.append(row);
  return input;
}

// Point inspector (#3): the native 1.5 ft classes at a tapped point, read from data/query/ (the
// analysis grid), never from the drawn tiles, so it is independent of any display generalisation.
const query = { meta: null, chunks: new Map(), precinct: null };
const CLASS_TEXT = { 1: "line of sight", 2: "blocked", 3: "unknown (the two gap scenarios disagree)",
                     4: "outside the analysis area (not computed)", 5: "eye level inside the surveyed surface (not computed)", 0: "no data" };
function jointText(t, s) {
  if (t === 4 || s === 4) return "outside the analysis area";
  if (t === 3 || s === 3) return "unknown in either model";
  if (s === 5) return "eye inside the surveyed surface";
  if (t === 1 && s === 1) return "both models permit line of sight";
  if (t === 1 && s === 2) return "terrain permits; surveyed surface blocks";
  if (t === 2 && s === 2) return "neither model permits line of sight";
  if (t === 2 && s === 1) return "inconsistent (terrain blocks, surface permits)";
  return "no joint class";
}
function toGrid(m, lat, lon) {
  const p = m.projection, u = lon - p.lon0, v = lat - p.lat0;
  let x = 0, y = 0;
  p.terms.forEach(([i, j], k) => { const t = u ** i * v ** j; x += p.cx[k] * t; y += p.cy[k] * t; });
  return [x, y];
}
async function readChunk(m, R, C) {
  const key = `${R}_${C}`;
  if (!query.chunks.has(key)) {
    query.chunks.set(key, (async () => {
      const r = await fetch(`${registry.query.dir}/r${R}_c${C}.bin.gz`);
      if (!r.ok) throw new Error(`chunk ${key}: ${r.status}`);
      return new Uint8Array(await new Response(r.body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer());
    })());
  }
  try { return await query.chunks.get(key); } catch (e) { query.chunks.delete(key); throw e; }
}
function inPolygon(lat, lon, gj) {
  const hits = [];
  for (const f of gj.features) {
    const polys = f.geometry.type === "Polygon" ? [f.geometry.coordinates] : f.geometry.coordinates;
    for (const poly of polys) {
      let inside = false;
      for (const ring of poly) {
        for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
          const [xi, yi] = ring[i], [xj, yj] = ring[j];
          if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
        }
      }
      if (inside) { hits.push(f.properties); break; }
    }
  }
  return hits;
}
// Auto-pan padding that keeps a popup clear of the top controls (attribution, zoom, banner) and,
// on phones, of the panel docked over the bottom of the map: otherwise they can cover its close button.
function clearOfControls() {
  const m = map.getContainer().getBoundingClientRect();
  const below = (sel) => Math.max(0, ...[...document.querySelectorAll(sel)].map((e) => e.getBoundingClientRect().bottom - m.top));
  const p = document.getElementById("panel").getBoundingClientRect();
  const docked = p.top > m.top + m.height / 2;
  const top = below(".leaflet-top .leaflet-control") + 10, bottom = docked ? m.bottom - p.top + 10 : 10;
  // A long result scrolls inside the popup instead of running under the controls or the panel.
  return { autoPanPaddingTopLeft: L.point(10, top), autoPanPaddingBottomRight: L.point(10, bottom),
           maxHeight: Math.max(160, m.height - top - bottom - 40) };
}
// Research prototype (#3 / #13): per-part words for the Capitol at precomputed viewpoints. Only with
// ?research=parts; never on by default and never listed in layers.json. The data file is not in any
// build: a local preview copies it in by hand (docs/landmark-extent.md). The statue-tip map is unchanged.
const RESEARCH = new URLSearchParams(location.search).get("research") === "parts";
const RESEARCH_DATA = "data/research/capitol-parts.json";
const research = { doc: null, error: null };
const PART_LABEL = { statue: "Statue", lantern: "Lantern", dome_upper: "Dome, upper half", dome_lower: "Dome, lower half",
                     drum: "Drum and colonnade" };
const pct = (v) => (v >= 0.995 ? "100%" : v < 0.01 && v > 0 ? "under 1%" : `${Math.round(v * 100)}%`);
function partWords(q) {
  // The share is of what the building itself leaves in view from here: only foreground obstructions
  // (trees, other buildings, terrain) take it below 100%. "Not in view" is the building hiding itself.
  switch (q.word) {
    case "clear": return `clear (${pct(q.share)} of it in sight)`;
    case "partly visible": return `partly visible: ${pct(q.share)} in sight; the rest is hidden by a foreground obstruction`;
    case "hidden": return "hidden by a foreground obstruction (trees, another building or the ground)";
    case "not in view": return "not in view from here: another part of the Capitol (the building itself) hides it";
    default: return q.word;
  }
}
function feetBetween(a, b) {
  const k = 364000, dy = (a.lat - b.lat) * k, dx = (a.lon - b.lon) * k * Math.cos((a.lat * Math.PI) / 180);
  return Math.hypot(dx, dy);
}
async function loadResearch() {
  if (research.doc || research.error) return;
  try {
    const d = await getJSON(RESEARCH_DATA);
    if (d.kind !== "capitol-parts-research" || d.research_only !== true) throw new Error("not a research readout file");
    research.doc = d;
  } catch (e) { research.error = e.message; }
}
async function researchHtml(lat, lon, tapFt) {
  await loadResearch();
  const head = '<div class="research"><p class="small"><b>Research prototype: Capitol parts</b> (not part of the public map).</p>';
  if (!research.doc) return `${head}<p class="small">No research readout is loaded (${research.error}).</p></div>`;
  const d = research.doc, here = { lat, lon };
  let best = null, dist = Infinity;
  for (const p of d.points) { const f = feetBetween(here, p); if (f < dist) { dist = f; best = p; } }
  const within = Math.max(d.match_ft || 15, tapFt || 0);
  if (!best || dist > within)
    return `${head}<p class="small">No readout here: parts are computed only at ${d.points.length} research viewpoints (shown as dashed rings). The nearest is ${Math.round(dist)} ft away.</p></div>`;
  if (best.eye_inside) return `${head}<p class="small">${best.label}: the eye is inside the surveyed surface; not computed.</p></div>`;
  const li = (label, text) => `<li><b>${label}:</b> ${text}</li>`;
  const g = best.dome_group;
  let html = `${head}<p class="small">${best.label}${dist > 1 ? ` (${Math.round(dist)} ft from your tap)` : ""}. Model: ${d.model}.${d.synthetic ? " <b>SYNTHETIC fixture data.</b>" : ""}</p>`;
  if (best.tip) html += `<p class="small">Map result (line to the statue tip): <b>${best.tip}</b>.</p>`;
  html += "<ul>" + best.parts.map((q) => li(PART_LABEL[q.part] || q.name, partWords(q))).join("")
    + li("Dome group, statue to drum", g.word === "not in view" ? partWords(g)
      : `${g.word}, ${pct(g.share)} of its apparent area in sight (${g.seen_deg2.toFixed(g.seen_deg2 < 1 ? 2 : 1)} of ${g.in_view_deg2.toFixed(g.in_view_deg2 < 1 ? 2 : 1)} square degrees)`)
    + "</ul>";
  html += `<p class="small">${d.bands_verified ? "" : "<b>Part bands unverified.</b> "}${d.caveats.join(" ")}</p></div>`;
  return html;
}
function drawResearchPoints() {
  if (!research.doc) return;
  for (const p of research.doc.points)
    L.circleMarker([p.lat, p.lon], { pane: "overlays", radius: 7, color: "#4b2a7b", weight: 2, dashArray: "3 3",
                                     fill: false, interactive: false }).addTo(map);
}

async function inspect(e) {
  if (!registry.query) {                       // research mode on a build without the analysis grid
    if (!RESEARCH) return;
    const pop = L.popup({ maxWidth: Math.min(320, map.getSize().x - 80), ...clearOfControls() })
      .setLatLng(e.latlng).setContent("Reading the research readout…").openOn(map);
    pop.setContent(`<div class="inspect">${await researchHtml(e.latlng.lat, e.latlng.lng, 0)}</div>`);
    return;
  }
  const { lat, lng } = e.latlng;
  // Width: content, its margins and the auto-pan padding must fit a 320 px phone.
  const pop = L.popup({ maxWidth: Math.min(320, map.getSize().x - 80), ...clearOfControls() })
    .setLatLng(e.latlng).setContent("Reading the analysis grid…").openOn(map);
  try {
    const m = query.meta || (query.meta = await getJSON(`${registry.query.dir}/meta.json`));
    const [x, y] = toGrid(m, lat, lng);
    const col = Math.floor((x - m.transform.x0) / m.transform.dx), row = Math.floor((y - m.transform.y0) / m.transform.dy);
    if (row < 0 || col < 0 || row >= m.rows || col >= m.cols) { pop.setContent("Outside the analysis area: not computed."); return; }
    const R = Math.floor(row / m.chunk), C = Math.floor(col / m.chunk);
    const h = Math.min(m.chunk, m.rows - R * m.chunk), w = Math.min(m.chunk, m.cols - C * m.chunk);
    const buf = await readChunk(m, R, C);
    const at = (k) => buf[k * h * w + (row - R * m.chunk) * w + (col - C * m.chunk)];
    const v = Object.fromEntries(m.fields.map((f, k) => [f, at(k)]));
    const tapFt = (10 * 156543.03392 * Math.cos((lat * Math.PI) / 180)) / 2 ** map.getZoom() / 0.3048006;
    const li = (label, text) => `<li><b>${label}:</b> ${text}</li>`;
    const exact = v.exact === 3
      ? `${CLASS_TEXT[3]}: gaps filled → ${CLASS_TEXT[v.exact_gaps_filled]}; gaps empty → ${CLASS_TEXT[v.exact_gaps_empty]}`
      : CLASS_TEXT[v.exact];
    const surfaceNote = v.exact === 3
      ? "The surveyed surface changes result depending on how gaps in the LiDAR surface are treated."
      : v.exact === 5
        ? "The modeled eye is inside the surveyed surface, so this model cannot assess a view here."
        : v.terrain === 1 && v.exact === 2
          ? "Terrain leaves the line to the statue tip open. The surveyed surface blocks it."
          : "";
    let html = `<div class="inspect">${surfaceNote ? `<p>${surfaceNote}</p>` : ""}<p class="small">Model classes of the 1.5 ft cell here (row ${row}, column ${col}), from the analysis grid, not from the drawn map.${m.synthetic ? " <b>SYNTHETIC fixture data.</b>" : ""}</p><ul>`
      + li("Terrain only", CLASS_TEXT[v.terrain])
      + li("2024 surveyed surface, exact solid columns", exact)
      + li("2024 surveyed surface, GDAL (comparison)", CLASS_TEXT[v.gdal])
      + li("Both together (exact)", jointText(v.terrain, v.exact)) + "</ul>";
    const pdef = registry.overlays.find((o) => o.kind === "precinct" && o.status === "available");
    if (pdef) {
      query.precinct = query.precinct || await getJSON(pdef.data).catch(() => null);
      const hits = query.precinct ? inPolygon(lat, lng, query.precinct) : [];
      if (hits.length) html += `<p class="small"><b>At the landmark</b> (Capitol Square, ${hits.map((p) => p.variant).join(" and ")}): a destination rule for discovery. The model result above is unchanged, and this says nothing about access or safety.</p>`;
    }
    if (RESEARCH) html += await researchHtml(lat, lng, tapFt);
    html += `<p class="small">Your tap covers roughly ±${tapFt < 3 ? tapFt.toFixed(1) : Math.round(tapFt)} ft (a fingertip) at this zoom${tapFt > 5 && map.getZoom() < 18 ? "; zoom in to place it precisely" : ""}. Models, not an observation. Data: ${Object.entries(m.sources).filter(([, s]) => s.raster_sha256).map(([k, s]) => `${k} ${s.raster_sha256.slice(0, 10)}…`).join(", ")}.</p></div>`;
    pop.setContent(html);
  } catch (err) {
    pop.setContent(`Could not read the analysis grid here: ${err.message}`);
  }
}

async function init() {
  try { registry = await getJSON("layers.json"); } catch (e) { status(`Could not load layers.json: ${e.message}`); return; }
  const models = document.getElementById("models");
  const params = new URLSearchParams(location.search);
  const wanted = params.get("model");   // e.g. ?model=surveyed-surface
  const byId = Object.fromEntries(registry.models.filter((d) => d.status === "available").map((d) => [d.id, d]));
  const sel = registry.selection;
  const atlas = sel && byId[sel.terrain]
    && Object.keys(sel.surface).some((k) => byId[sel.surface[k]] && sel.both[k] && byId[sel.both[k]]);
  const radios = {};
  let first = null;
  const planned = document.getElementById("planned-models");

  // Atlas toggles: terrain and surveyed surface can be on together; their combination is a
  // layer computed cell by cell (layers.json "selection"), not a blend of two drawn layers.
  let toggles = null, last = null, otherViews = null, ungrouped = 0;
  if (atlas) {
    const box = el("div", { id: "atlas" });
    const row = (id, text) => {
      const r = el("div", { class: "layer" });
      const i = el("input", { type: "checkbox", id });
      r.append(i, el("label", { for: id }, text));
      box.append(r);
      return i;
    };
    const t = row("atlas-terrain-on", "Terrain only");
    const s_ = row("atlas-surface-on", "2024 surveyed surface");
    const er = el("div", { class: "layer engine" });
    const eng = el("select", { id: "atlas-engine", "aria-label": "Surface calculation" });
    // Offer only engines that have both a surface and a joint layer in this registry (a release
    // bundle may carry the exact engine alone); a single engine needs no menu.
    const names = { exact: "exact solid columns", gdal: "GDAL approximation" };
    const engines = Object.keys(sel.surface).filter((k) => sel.both[k] && byId[sel.surface[k]] && byId[sel.both[k]]);
    for (const k of engines) eng.append(el("option", { value: k }, names[k] || k));
    if (engines.length < 2) er.hidden = true;
    er.append(el("label", { for: "atlas-engine" }, "Surface calculation: "), eng);
    box.append(er, el("span", { class: "note" }, "Both on: one layer combining the two models cell by cell."));
    otherViews = el("h3", {}, "Other views");
    models.append(box, otherViews);
    toggles = { t, s: s_, eng };
    const d = sel.default || {};
    const lp = params.get("layers");
    t.checked = lp !== null ? lp.split(",").includes("terrain") : !!d.terrain;
    s_.checked = lp !== null ? lp.split(",").includes("surface") : !!d.surface;
    const want = [params.get("engine"), d.engine, engines[0]].find((k) => engines.includes(k));
    eng.value = want;
  }
  const atlasId = () => {
    const { t, s: s_, eng } = toggles;
    if (t.checked && s_.checked) return sel.both[eng.value];
    if (t.checked) return sel.terrain;
    if (s_.checked) return sel.surface[eng.value];
    return null;
  };
  const snapshot = () => ({ t: toggles && toggles.t.checked, s: toggles && toggles.s.checked,
                            eng: toggles && toggles.eng.value,
                            radio: Object.keys(radios).find((k) => radios[k].checked) || null });
  const restore = (st) => {
    if (!st) return;
    if (toggles) { toggles.t.checked = st.t; toggles.s.checked = st.s; toggles.eng.value = st.eng; }
    for (const [k, r] of Object.entries(radios)) r.checked = k === st.radio;
  };
  const apply = async (def) => {
    const before = last;
    const ok = await showModel(def);
    // A failed load leaves map, legend and controls on the last good state; if nothing has
    // loaded yet, everything is cleared rather than left claiming a layer that is not shown.
    if (ok) last = snapshot();
    else if (before) restore(before);
    else { restore({ t: false, s: false, eng: toggles ? toggles.eng.value : null, radio: null }); await showModel(null); }
    // For tests and review: the controls' state and the layer on the map, after every change.
    document.getElementById("models").dataset.state = JSON.stringify({ ...snapshot(), active: activeModel, ok });
  };

  // Grouped layers (layers.json "groups", e.g. the experimental landmark preview) get their own
  // heading and note, after the other views, so they are never mistaken for the atlas.
  const groupBoxes = new Map();
  const groupBox = (gid) => {
    if (!groupBoxes.has(gid)) {
      const g = (registry.groups || {})[gid] || { title: gid };
      const box = el("div", { class: "group", id: `group-${gid}` });
      box.append(el("h3", {}, g.title));
      if (g.note) box.append(el("p", { class: "note group-note" }, g.note));
      groupBoxes.set(gid, box);
    }
    return groupBoxes.get(gid);
  };
  for (const def of registry.models) {
    if (def.atlas && atlas) continue;                 // reached through the toggles
    const box = def.status !== "available" ? planned : def.group ? groupBox(def.group) : models;
    if (box === models) ungrouped += 1;
    const input = addControl(box, def, "radio", "model");
    if (def.status === "available") {
      input.addEventListener("change", () => {
        if (!input.checked) return;
        if (toggles) { toggles.t.checked = false; toggles.s.checked = false; }
        apply(def);
      });
      radios[def.id] = input;
      if (!first || def.id === wanted) first = def;
    }
  }
  if (otherViews && !ungrouped) otherViews.remove();       // no ungrouped views in this build
  for (const box of groupBoxes.values()) models.append(box);
  models.append(planned);
  if (toggles) {
    const onToggle = () => { for (const r of Object.values(radios)) r.checked = false; const id = atlasId(); apply(id ? byId[id] : null); };
    toggles.t.addEventListener("change", onToggle);
    toggles.s.addEventListener("change", onToggle);
    toggles.eng.addEventListener("change", onToggle);
  }
  let initial = null;
  if (wanted && byId[wanted] && !(byId[wanted].atlas && atlas)) {
    initial = byId[wanted];
    if (toggles) { toggles.t.checked = false; toggles.s.checked = false; }
    radios[wanted].checked = true;
  } else if (toggles) {
    const id = atlasId(); initial = id ? byId[id] : null;
  } else if (first) {
    initial = first; radios[first.id].checked = true;
  }
  const overlays = document.getElementById("overlays");
  // Only overlays that exist are shown; planned ones wait in a closed disclosure, as for models.
  const plannedOverlays = el("details", { id: "planned-overlays" });
  plannedOverlays.append(el("summary", {}, "Planned overlays"));
  for (const def of registry.overlays) {
    const input = addControl(def.status === "available" ? overlays : plannedOverlays, def, "checkbox");
    if (def.status !== "available") continue;
    const about = def.about ? overlayAbout(def) : null;
    if (about) overlays.append(about);
    let layer = null;
    const set = async (on) => {
      try {
        if (on && !layer) layer = overlayBuilders[def.kind || def.id](await getJSON(def.data), def);
        if (layer) (on ? layer.addTo(map) : map.removeLayer(layer));
        const items = overlayLegendItems(def);
        if (items.length) { on ? overlayLegend.set(def.id, items) : overlayLegend.delete(def.id); renderOverlayLegend(); }
        if (on && about && def.meta) fillOverlayVersion(def, about);
      } catch (e) { status(`Could not load ${def.title}: ${e.message}`); input.checked = false; }
    };
    input.addEventListener("change", () => set(input.checked));
    const wantOverlays = params.get("overlays");      // e.g. ?overlays=building-footprints
    if (def.default || (wantOverlays || "").split(",").includes(def.id)) { input.checked = true; set(true); }   // adds to the defaults
  }
  if (plannedOverlays.children.length > 1) overlays.append(plannedOverlays);
  apply(initial);

  const btn = document.getElementById("panel-toggle"), body = document.getElementById("panel-body");
  btn.addEventListener("click", () => {
    const open = body.hidden; body.hidden = !open;
    btn.setAttribute("aria-expanded", String(open)); btn.textContent = open ? "Hide panel" : "Show panel";
  });
}
init().then(async () => {
  if (!registry) return;
  if (RESEARCH) {
    const note = el("p", { id: "research-note", class: "small", role: "note" },
                    "Research mode: tap a dashed ring for a per-part readout of the Capitol (#13). Not part of the public map.");
    document.getElementById("status").before(note);
    await loadResearch();
    drawResearchPoints();
  }
  if (!registry.query && !RESEARCH) return;
  map.on("click", inspect);
  const ip = new URLSearchParams(location.search).get("inspect");   // ?inspect=lat,lon (links, review)
  if (ip) { const [la, lo] = ip.split(",").map(Number); if (isFinite(la) && isFinite(lo)) inspect({ latlng: L.latLng(la, lo) }); }
});
