// Capitol Views experimental map: one model layer at a time over an OSM base map.
// Layer definitions come from layers.json; generated data from web/data/ (see README).
"use strict";

// Canvas rendering: the model layers have tens of thousands of polygons, too many for SVG on a phone.
const map = L.map("map", { zoomSnap: 0.5, preferCanvas: true }).setView([43.0705, -89.392], 14);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
}).addTo(map);
// Model fills sit below labels-free OSM raster; keep them in their own pane for ordering.
map.createPane("models").style.zIndex = 410;
map.createPane("overlays").style.zIndex = 420;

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
  document.getElementById("synthetic-banner").hidden = !(meta && meta.synthetic);
}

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
}
function fitToArea(bounds) {
  if (fitted) return;
  fitted = true;
  const p = document.getElementById("panel").getBoundingClientRect();
  const phone = window.matchMedia("(max-width: 640px)").matches;
  map.fitBounds(bounds, { paddingTopLeft: [10, 10], paddingBottomRight: phone ? [10, p.height + 10] : [p.width + 20, 10] });
}

// Overlay legend lines (shown while an overlay with a "legend" entry is on).
const overlayLegend = new Map();
function renderOverlayLegend() {
  const ul = document.getElementById("legend-overlays");
  ul.replaceChildren(...[...overlayLegend.values()].map(([text, cls]) => {
    const li = el("li"); li.append(el("span", { class: `swatch ${cls}`, "aria-hidden": "true" }), el("span", {}, text)); return li;
  }));
}

const overlayBuilders = {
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
  "desk-candidates": (gj) => L.geoJSON(gj, {
    pointToLayer: (f, ll) => L.circleMarker(ll, { pane: "overlays", radius: 6, color: "#222", weight: 2, fillColor: "#fff", fillOpacity: 1 }),
    onEachFeature: (f, l) => l.bindTooltip(`${f.properties.label}<br>${f.properties.status}<br>Terrain-only model: ${f.properties.terrain_only_result}`),
  }),
};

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
  let toggles = null, last = null;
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
    models.append(box, el("h3", {}, "Other views"));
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

  for (const def of registry.models) {
    if (def.atlas && atlas) continue;                 // reached through the toggles
    const input = addControl(def.status === "available" ? models : planned, def, "radio", "model");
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
  for (const def of registry.overlays) {
    const input = addControl(overlays, def, "checkbox");
    if (def.status !== "available") continue;
    let layer = null;
    const set = async (on) => {
      try {
        if (on && !layer) layer = overlayBuilders[def.id](await getJSON(def.data), def);
        if (layer) (on ? layer.addTo(map) : map.removeLayer(layer));
        if (def.legend) { on ? overlayLegend.set(def.id, [def.legend, "outline"]) : overlayLegend.delete(def.id); renderOverlayLegend(); }
      } catch (e) { status(`Could not load ${def.title}: ${e.message}`); input.checked = false; }
    };
    input.addEventListener("change", () => set(input.checked));
    const wantOverlays = params.get("overlays");      // e.g. ?overlays=building-footprints
    if (def.default || (wantOverlays || "").split(",").includes(def.id)) { input.checked = true; set(true); }   // adds to the defaults
  }
  apply(initial);

  const btn = document.getElementById("panel-toggle"), body = document.getElementById("panel-body");
  btn.addEventListener("click", () => {
    const open = body.hidden; body.hidden = !open;
    btn.setAttribute("aria-expanded", String(open)); btn.textContent = open ? "Hide panel" : "Show panel";
  });
}
init();
