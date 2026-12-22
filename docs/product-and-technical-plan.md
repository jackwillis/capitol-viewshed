# Capitol Views: a local atlas of Madison

**Working title.** Product concept, research notes, and implementation plan  
**Status:** Exploratory draft for Jack, 22 December 2026. Revised the same day after product steering: the first product is a **map with switchable model layers**, not a curated guide of featured places. Recommendations and proposed acceptance criteria are not yet decisions. Slice 0 (data audit) is done; see [`data-sources.md`](data-sources.md). Slice 1 (terrain-only experiment) is in progress; see [`slice1-methods.md`](slice1-methods.md).

## 1. The idea

A local atlas that helps people discover lovely, surprising views of the Wisconsin State Capitol—and understand the geography that makes those views possible.

Imagine opening an ordinary, readable map of Madison (streets, lakes, parks) with a few translucent layers you can switch on. The first layer shades where a straight line from a standing person to the top of the Capitol clears the bare-earth terrain. Turn it on and the landscape explains itself: the lakes open long corridors, the isthmus ridges close others, and some hillsides a mile or more away turn out to face the dome. Later layers add buildings, then trees, and let you compare models or see what people actually observed in the field.

The map is the interface. There is no "find a view" list of featured places to start with. Interesting places are things the map helps people **notice** and someone may later **check**, not things the atlas asserts.

The underlying calculation answers a narrow question: **"Does a modeled straight line between a person here and a specific Capitol point clear a selected surface?"** Each layer must say which surface it uses and what it leaves out, in plain words, so nobody needs GIS training to read it honestly.

### Why this belongs in Madison

The Capitol gives the city a memorable point of orientation. Madison's lakes, ridges, and street layout create a succession of framed and unexpected views. The city's [Downtown Plan](https://www.cityofmadison.com/dpced/planning/documents/downtown_plan.pdf) describes views and vistas and the changing experience of approaching the Capitol along John Nolen Drive. Madison Parks describes [Olin Park](https://www.cityofmadison.com/parks/find-a-park/olin) as a place with views of downtown. These are starting points for inquiry, not exact verified viewing coordinates.

This project began with the idea of a **topographical Capitol terrain-shadow map**. A future connection to transit and walks could be wonderful, but is not necessary for the first atlas.

## 2. The product promise

> Explore how Madison's hills, lakes and streets shape where the Capitol could be seen, one clearly labelled model at a time.

The atlas should feel like a well-made reference map: calm, legible, and honest about what each layer means. The technical model serves exploration. A person who has never heard the word viewshed should still be able to switch a layer on, read the legend and understand what it does and does not show.

### People and situations

- **The curious local:** "Where else might I see the dome from? Why can I see it from here but not from there?"
- **The map lover:** "How do the lakes and ridges shape the sightlines?"
- **The field checker:** "Which places are worth going to look, and what should I record?"
- **The researcher or maker:** "What exactly did the model assume, and can I get the raster?"

### Experience principles

1. **The map is the interface.** Pan, zoom and toggle layers. Anything else (lists, place notes) is secondary and comes later, if at all.
2. **Layers are models, and each one says so.** Every layer names its surface (terrain only, plus buildings, plus vegetation), its target point, eye height and data date. Switching layers is how people compare assumptions.
3. **Keep the base map readable.** Translucent fills, restrained colour, no heavy hillshade by default. Street names and water must stay legible under every layer.
4. **Four states, never merged.** *Line of sight under this model*, *blocked under this model*, *unknown* (missing input) and *outside the analysis area* are always distinct, in the data and in the legend.
5. **Predictions are not observations.** A coloured area is a model result. Field observations, when they exist, are their own layer with dates and are never inferred from a model.
6. **Respect places and people.** Do not suggest that a coloured area is publicly accessible or safe to stand in. Never encourage stopping in roads, rail corridors or private land.
7. **Let it be small.** No accounts, no live GIS backend, no 3D scene. A static site over a standard base map is enough.

### What success looks like

A person opens the map on a phone or laptop, switches on the terrain-only layer, and can say in their own words what the colours mean and what they leave out. A curious reader spots an unexpected corridor and notes it as a place worth checking. A maker can download the analytical raster and manifest and reproduce it.

## 3. Proposed first experience: map and layers

### The map

A Madison-centred OpenStreetMap-style base map with the analysis area outlined and the Capitol target marked. One layer panel, one legend, one short "about this layer" note. No splash screen and no featured places.

### Layer panel

Layers are listed as a fixed set of models, so new results slot in without redesign. Only layers whose data and method exist are switchable; the rest are shown as "not yet available" so people can see where the project is going.

| Layer | Status | Notes |
|---|---|---|
| **Terrain only** | Slice 1 | Bare-earth 2024 DEM, statue-tip working target, 5.25 ft eye height. On by default. |
| Terrain + buildings | planned (Slice 4) | Needs a validated building surface; the 2022 city DSM and 2024 LAZ class 1 are candidates. |
| Terrain + buildings + vegetation | planned (Slice 4) | Leaf-off 2024 LiDAR; trees are not opaque, so this needs its own semantics. |
| Difference between models | planned | e.g. "visible over terrain, blocked once buildings are added". Only after two models exist on the same grid. |
| Field observations | planned (Slice 3) | Dated point records from the field protocol (section 8). Never generated from a model. |
| Desk candidates | optional overlay | Points chosen on a map for future checks, labelled "not checked". Off by default. |

Comparison is by toggling, and later by an explicit difference layer, never by stacking several translucent models into an unreadable blend.

### Each model layer shows

- **Fills:** translucent vector polygons derived from the analytical raster, for *line of sight* and *blocked*, with *unknown* and *outside the analysis area* styled distinctly (hatch or grey) rather than left blank. Blank must never mean "visible" or "blocked".
- **Legend** that does not rely on colour alone (pattern or outline differences, plus text).
- **About this model:** two or three sentences, e.g. "Shaded areas are where a straight line from a person's eyes (5.25 ft above the ground) to the top of the Capitol statue clears the bare ground surface. Buildings and trees are not included, so most of downtown that looks open here is blocked in reality. This is a model, not an observation."
- Provenance: data source and date, target definition, eye height, version.

### Vector display and the analytical raster

The GeoTIFF is the source of record and is what exports use. Vector polygons exist only for display: they are generated from the raster, possibly at a coarser display grid, and simplified. Any aggregation or simplification must be measured and documented, especially its effect on narrow corridors and slivers (see `slice1-methods.md`). If a feature is too narrow to survive display simplification, the documentation says so rather than the display silently hiding it.

### Accessibility

Keyboard-operable layer controls, labelled form elements, visible focus, sufficient contrast of the legend and text, zoomable text, and a text alternative that summarises each layer (area covered, what it includes). Respect reduced motion. Do not imply access or accessibility from the map.

### Publication and export

1. **Maker's export:** the analytical GeoTIFF clipped to a region, plus the manifest (class codes, no-data semantics, target, eye height, curvature setting, inputs and software). Clipping never recomputes; the full sightline is always inside the analysis.
2. **Print:** a composed map image of a chosen extent with title, legend, scale, source and date, later.

Host derived data only after redistribution terms are confirmed.

## 4. What the research found

### Available data

| Candidate | What is established | Use and next check |
|---|---|---|
| [Dane County 2024 DEM](https://geodiscovery.uwm.edu/catalog/5ea20e81-c7c8-4b79-b1bd-e15aea692a10) | Public LiDAR-derived, tiled, bare-earth GeoTIFF. | Candidate base for the terrain-only model. Download a small actual tile and its original metadata; verify coverage, cell size, elevation unit and vertical datum. |
| [Dane County 2024 LiDAR metadata](https://geodiscovery.uwm.edu/catalog/cc2f4675-a2d0-4ba5-a0ef-70d96497d4d0/metadata) | Describes nominal pulse spacing 0.35 m, a 0.5 m bare-earth DEM, WISCRS Dane in US survey feet, and NAVD88/Geoid 18. These figures are project metadata, not proof of the accuracy of a derived viewshed. | **Caution:** the catalog's displayed bounding box appears inconsistent with Dane County. Verify original vendor XML, tile index, actual raster headers, coverage and the specific product before treating any summary as authoritative. Do not assume an April catalog date proves every flight's exact conditions. |
| [Dane County 2024 classified LiDAR](https://geodiscovery.uwm.edu/catalog/2b312441-7bf8-4ead-9494-261dfe944c9b) | Public classified LAZ; classifications can distinguish ground, vegetation and other features. | Candidate for an obstruction surface. Inspect actual class distribution, dates, returns, coverage, and classification quality. A vegetation surface isn't a perfect visual obstruction model. |
| [Fly Dane project history](https://lio.danecounty.gov/services/flydane/projects) | County reports a 2022 Madison LiDAR terrain acquisition and 2024 imagery acquisition. | Compare sources by extent, date, quality and product. Do not conflate 2024 imagery with the separate 2024 3DEP LiDAR project. |
| [Madison 2022 bare-earth DEM](https://geo.nyu.edu/catalog/d7cd592c-bc97-4e16-ac0f-22913e408056) | Catalog describes a public 2022 city LiDAR-derived DEM. | Candidate cross-check; confirm current data links and exact metadata. |
| [Building footprints service](https://services1.arcgis.com/Ezk9fcjSUkeadg6u/ArcGIS/rest/services/3DMadison_3D_WFL1/FeatureServer/0) | Dane County polygon footprints; the inspected layer has no Z geometry and its displayed fields do not establish building heights. | Useful for masking and spatial context. Inspect provenance, coverage, date, licensing, and other available sources; don't treat the name “3D” as proof that this layer contains heights. |
| [Wisconsin elevation and LiDAR portal](https://www.sco.wisc.edu/data/elevationlidar/) | State Cartographer's Office provides a discovery route; source products vary in format and reference system. | Use to find original data and metadata. Confirm redistribution terms for each input and derived product. |
| [OpenStreetMap](https://www.openstreetmap.org/copyright) | Candidate contextual street and walking data with attribution and license obligations. | Record extraction date, source and terms; completeness and public accessibility vary. |

A third-party [Madison 2022 DSM example](https://gist.github.com/vgXhc/6157d11efcf34a491e4e87fb7436cd62) references DSM tiles. This is a lead, not verified evidence that the complete surface is fit for our use. Inspect the primary catalog, delivery metadata and actual tiles first.

### Capitol target

The [state Capitol's own description](https://capitol100th.wisconsin.gov/) says the building is 284.4 feet from the ground floor to the top of the statue. That dimension is **not** an established absolute elevation or an offset from our raster cell. A real run needs a defensible horizontal location, target elevation in the same vertical datum as the DEM, and a record of how both were obtained. For the first experiment propose the statue tip, explicitly labeled; later consider several locations on the dome. A point target cannot establish how much of the dome is visible or recognizable.

### Tools worth evaluating

- [GDAL viewshed](https://gdal.org/en/stable/programs/gdal_viewshed.html): established raster viewshed and minimum-visible-height modes. It requires projected coordinates for meaningful results and warns that input no-data receives no special handling. Validate behavior on controlled fixtures and the selected data before relying on it.
- [GRASS r.viewshed](https://grass.osgeo.org/grass-stable/manuals/r.viewshed.html): an alternative for comparison or larger analyses, with configurable curvature and memory behavior.
- [PDAL raster writer](https://pdal.io/en/stable/stages/writers.gdal.html): candidate for producing a gridded surface from selected LiDAR returns; aggregation and interpolation choices matter.
- [Leaflet](https://leafletjs.com/examples/quick-start/) provides a straightforward web map with tile layers and markers; [MapLibre GL JS](https://maplibre.org/projects/gl-js/) is a candidate if custom vector styling is important. Start with whichever best supports the chosen design and budget; avoid assuming either is required.

## 5. The model: honest precision

### What each result means

| Result | Meaning | It does not establish |
|---|---|---|
| Terrain permits line of sight | A line from a specified observer location/height to the specified Capitol target clears a modeled bare-earth surface under stated settings. | That trees, buildings, weather, or intervening objects leave an actual view; that a place is accessible; or that the Capitol looks prominent. |
| Terrain blocks the chosen line | The selected target is blocked by modeled terrain under those settings. | That all portions of the building are invisible, or that the result is insensitive to input errors. |
| Surface-model line of sight | The modeled line clears or intersects an obstruction surface from a particular survey. | That trees are opaque, the surface is current, or the actual view is recognizable. |
| Field-checked view | A person reported seeing specified parts from a recorded point at a stated time. | That it will look the same in every season or that an entire surrounding area is accessible. |

Unknown and out-of-coverage must remain distinct from both visible and blocked. Model sensitivity is a comparison of scenarios, **not a probability** unless a probabilistic model is developed and validated.

### Highest-priority sources of error

1. **The question and target:** statue tip vs recognizable dome vs a large building silhouette; correct position and absolute elevation.
2. **Ground and obstruction inputs:** bare earth, roofs, vegetation, survey age, classified-point errors, water and bridges. Tree canopy varies seasonally and is not solid.
3. **Observer position:** eye height, sidewalk vs roadway, GPS accuracy, edge of a rooftop, and correct ground elevation.
4. **Resolution and alignment:** gridding, resampling, raster origin, coordinate projection, horizontal registration, vertical datum, feet vs meters, and no-data handling. Fine pixels do not imply equally accurate results.
5. **Algorithm and geography:** full terrain between a remote target and the Capitol must be present. Near-field self-occlusion, curvature/refraction, sampling, and grid artifacts should be checked. Weather, visibility and human visual acuity are not captured by a geometric ray.
6. **People and access:** location may be on private property, inaccessible, or unsafe even when the geometry is correct.

### One important surface-model problem

Most simple tools place an endpoint a fixed height above their input raster. On a DSM, that can put a supposed pedestrian above a rooftop or tree. The product needs ground elevation for a person's eye and a separate obstruction surface for the path. A promising experiment is GDAL's minimum-visible-height output, comparing an absolute visible threshold with ground elevation plus eye height, but **its correctness for this workflow is unverified**. Confirm exact output semantics, target location, obstructions at endpoints and behavior in controlled scenes before adoption. A direct line-of-sight method is an alternative for selected points. Mask interiors, rooftops and unknown ground appropriately.

Reversing the ray to calculate outward from the Capitol can be computationally useful because geometric visibility is reciprocal, but only if both absolute endpoint elevations, source-cell treatment, terrain and curvature assumptions are handled consistently. The Capitol's own DSM cell may already contain part of the building: adding its total height again can double-count it. Test first.

### Design for uncertainty

Start with explicit layers and labels, not an invented confidence score. Compare 1 m and coarser terrain grids, plausible target elevations, and eye heights in a sample area; identify cells that change under those scenarios as assumption-sensitive. Report input accuracy if supported by the original product metadata, but do not translate bare-earth vertical accuracy into a viewshed accuracy without validation. Use a clear unknown state where a full sightline or appropriate metadata is missing.

## 6. Architecture and data flow

**Recommended first shape:** an offline Python analysis pipeline + precomputed data + a small static web atlas. Keep display data separate from analysis artifacts so map styling does not alter the scientific result. Host the application and export outputs only where data licenses permit.

1. **Inventory:** select source tiles and save source URLs, acquisition dates, licenses, checksums, original CRS and units, processing-tool versions, and no-data values in a machine-readable manifest.
2. **Prepare:** read metadata and headers; verify actual extent; transform horizontal and vertical references deliberately; mosaic to a single aligned metric projected grid. Store the original source values as well as transformed outputs. Do not mix WISCRS US survey feet with meters implicitly.
3. **Calculate:** require an explicitly recorded target coordinate and elevation, observer height, distance, curvature/refraction choice, grid spacing and method. Ensure the analysis extent contains each complete line from the Capitol to the output region. Validate no-data corridor handling rather than assuming a mask after calculation repairs unknown inputs.
4. **Validate:** run controlled synthetic cases, then compare selected predictions against separately recorded observations. Save results with failures and unresolved cases.
5. **Publish:** derive translucent vector display polygons (or tiles) from each analytical raster, one layer per model; retain all four class distinctions and an accessible legend. Field observations come from a small reviewed data file and form their own layer.
6. **Export:** package a clipped analysis GeoTIFF, manifest, and documented legend. Provide a visual map as a separate rendering product.

**Working organization**, adjustable once the repository exists:

```text
README.md                         product promise and quick start
docs/product-and-technical-plan.md living product and design draft
docs/data-sources.md              source details and verification log
docs/validation.md                fixtures, field protocol, results
observations/                     small reviewed place and survey records
src/                              Python preparation and analysis
web/                              static map viewer, layer definitions, styles
config/                           named regions and analysis parameters
tests/                            meaningful synthetic and contract tests
```

Keep large raw files out of Git by default; document how to retrieve them and verify checksums. The repository includes a GNU GPL version 3 license file; verify the terms of each third-party dataset separately.

### Suggested command interface, illustrative

```text
capitol-atlas inspect-data --config config/madison.yml
capitol-atlas prepare --config config/madison.yml
capitol-atlas viewshed --config config/madison.yml
capitol-atlas export --region olin-area --format geotiff
capitol-atlas build-web --config config/madison.yml
```

These are a proposed interface, not existing commands. Every successful run should report the inputs and parameters it used; stale outputs should not silently survive changed inputs or settings. Cache by content and configuration, or make invalidation explicit.

### Hosting and rights

A static site minimizes operating cost; map tiles, search, and external routing can still introduce external services. Choose an OSM-based provider or self-hosted tiles based on attribution, permitted use, availability, rate limits and cost. The [OSMF standard tile policy](https://operations.osmfoundation.org/policies/tiles/) prohibits bulk prefetch and offline archive creation from tile.openstreetmap.org. An offline export or printable map needs self-hosted/permitted tiles or a locally rendered basemap with suitable licenses. Check terms for imagery, photos, data derivatives and fonts individually. Avoid collecting visitor location or user accounts in the first version; if a location button is later added, make it opt-in and document any provider requests.

## 7. Milestones and acceptance

### Slice 0 — Establish that the ingredients are real

**Deliver:** a short reproducible source inventory and a small study-area package; no citywide promise.

- Retrieve original 2024 Dane tile index and metadata and inspect at least one DEM and one LiDAR tile containing the Capitol and one candidate viewpoint. Verify coverage using real geometry, not the inconsistent catalog bounding box.
- Record CRS, vertical datum, units, no-data, pixel size, capture metadata and classification, plus licensing and source URLs. Confirm the Capitol target location and a defensible elevation or explicitly leave it unresolved.
- Select two or three candidate public places, including Olin Park and a street or hillside, with exact points to be checked. Do not claim that any particular point is verified yet.
- **Done when:** source records and actual inspected headers agree or discrepancies are documented; unknowns and blockers are visible; a second person can reproduce the checks.

### Slice 1 — A trustworthy terrain experiment

**Deliver:** one terrain-only raster, a simple map preview, a manifest and a brief methods note.

- Run a small test region including the Capitol and the complete sightlines; define the target as the statue tip if its elevation can be established. No inferred default height is silently substituted.
- Distinguish visible, blocked, no-data and outside-range; verify the output has the expected footprint, CRS and units.
- Test synthetic flat terrain, an intervening ridge, height changes, missing input and an export region separated from the Capitol. Independently inspect a handful of line profiles.
- **Done when:** tests and spot checks match the stated definition; an exported GeoTIFF can be opened in a GIS; the preview clearly calls the layer terrain-only. Stop and document a blocker if the height/datum cannot be established.

### Slice 2 — A small map with switchable layers

**Deliver:** a static, mobile-friendly web map over an OpenStreetMap-based base map, with the layer panel structure from section 3, the terrain-only layer as translucent vector fills, legend and "about this model" text, and the analytical raster plus manifest available alongside.

- Only layers backed by existing data and methods are switchable; planned layers are visibly marked as not yet available.
- Visible, blocked, unknown and outside-analysis states are all distinguishable in the layer and the legend.
- Record the display simplification and its measured effect on narrow features.
- Choose a base-map tile provider whose terms fit the expected use before any public deployment; the OSMF standard tile server is for light interactive use only.
- Check keyboard navigation, screen reader labels, contrast, mobile layout and behaviour when tiles fail to load.
- **Done when:** someone unfamiliar with the project can switch the layer on, explain what it shows and omits, and find a place they would like to check. No place is presented as verified.

### Slice 3 — Export and field comparison

**Deliver:** reproducible region export, a **field observations layer** built from dated field records, one printable map preset, and validation notes.

- Export data and manifest for a named region with correct clipping and no-data distinctions. Verify in an independent GIS and compare with the parent raster.
- Make a print layout including title, legend, scale, credits, settings and data vintage. Use map resources whose terms permit the output.
- Field-check a balanced set of predicted visible/blocked locations across landscape types, distances and boundaries. Record every visit and mismatch; avoid selecting only known pretty views.
- **Done when:** a new person can recreate the export and the validation report distinguishes false positives, false negatives and uncertain observations. No numerical accuracy promise until sample size and sampling support one.

### Slice 4 — Buildings, vegetation and comparison

**Deliver:** an explicitly experimental built-surface layer and documented comparison, contingent on satisfactory data and method.

- Inspect 2024 LAZ classes and any 2022 DSM tiles; derive a sample surface and compare to imagery and field checks.
- Test the ground-versus-surface endpoint issue, Capitol self-occlusion, narrow gaps, roof edges and leaf conditions.
- Compare a limited area against the terrain layer and field records; state failure cases before expanding.
- **Done when:** users can distinguish the data and method, and the comparison provides useful evidence. If the source or method is not reliable enough, publish findings and defer the layer.

### Later ideas, not first-release requirements

Multiple dome targets and a rough visible-fraction model; seasonal observations; favorite view sequences along walks; public submissions with moderation and consent; transit access using the separate transit project; local-first map downloads under appropriate tile terms; an atlas of other Madison landmarks. Keep each idea subordinate to field evidence and a clear user benefit.

## 8. Field protocol

Use a structured record per visit: location and estimated horizontal uncertainty; safe public access and conditions; date/time, weather and leaf state; observer height if known; which parts of the Capitol are identifiable; photo direction and rights; and notes on obstructions. Suggested classification: clear, partial, no Capitol visible, or indeterminate. If a negative is recorded, state what area was inspected and whether the precise point matches the model.

Sample across visible and blocked predictions, near and far, open water and urban corridors, tree-covered and open locations, and inside/outside likely view edges. Prefer repeat visits in different seasons where practical. Distinguish a deliberate validation sample from a curated set of photogenic viewpoints; a collection of successful views cannot estimate model error.

No need to put private home locations, personal information, or unsafe stopping points in public data. Review photos for rights and privacy before publication. Record actual public access instead of guessing it from map geometry.

## 9. Decisions for Jack

Decided on 22 December 2026 (product steering): the first product is a map with switchable translucent model layers; terrain-only is the first layer; the analytical raster is kept as the source of record, with vector polygons for display.

Still open:

1. **Name:** the repository is `jackwillis/capitol-viewshed`. Is "Capitol Views" the public title?
2. **Geography:** start with the Slice 1 study area, then expand according to data, performance and field checks? Exact extent remains open.
3. **Base map provider** for any public deployment (OSMF tiles are fine for local review only).
4. **Second model layer:** buildings from the 2022 city DSM or from 2024 LAZ class 1? Decide after a small comparison (Slice 4).
5. **Target points:** the statue tip is the working target; add dome targets once their elevations are established.
6. **Hosting derived data:** after the redistribution terms are confirmed with SCO/WisconsinView.

## 10. A first assignment for Claude

Once the repository exists and this draft is placed in it, invite Claude to **investigate and prototype Slice 0**, not build the entire product in one leap.

> Read the repository instructions and `docs/product-and-technical-plan.md`. Treat the local atlas experience, field evidence, and honest uncertainty as product requirements. Audit the candidate 2024 Dane County DEM and classified LiDAR using original delivery metadata, tile index, and actual sample headers. Verify coverage around the Capitol and at least one public candidate location. Reconcile the catalog's inconsistent bounding box, and record CRS, vertical datum, units, grid resolution, no-data, source dates, classification, license and access. Identify a defensible Capitol target coordinate and elevation, or clearly state what is missing. Create a concise `docs/data-sources.md` and a reproducible inspection script or notebook; don't fabricate field observations or a calibrated view model. Propose the smallest Slice 1 implementation with controlled synthetic tests and real-world checks. Report exact sources, commands, output, discrepancies, unresolved risks and recommended next decision. Avoid downloading an entire county if a few tiles answer the questions. Do not publish a website or claim street-level accuracy.

The scope of a subsequent coding session can be authorized separately. Jack may prefer Claude to explore more broadly; this brief is a starting point for review, not a constraint he has already accepted.

## Sources and provenance

Sources linked throughout were researched on 22 December 2026. Catalog metadata can contain errors; no source tile, actual target elevation, real viewshed, field observation, or licensing determination was independently verified for this draft. In particular, the 2024 metadata's apparent geographic bounds conflict with its Dane County label and must be checked against original vendor files and actual data.
