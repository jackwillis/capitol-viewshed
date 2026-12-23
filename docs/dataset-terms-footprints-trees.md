# Terms for the Dane County footprints and the city street trees (#8), 23 December 2026

**Status.** This is a record of what the sources say, for the #8 rights track. It is not legal advice and not a rights determination. Both datasets are used only locally, in the canopy experiment (#11) and the hard-obstacle scope (#12, [hard-obstacle-scope.md](hard-obstacle-scope.md)). Nothing derived from either is in the atlas-v1 bundle, and nothing here changes the release lock. Everything below was read on **23 December 2026** (about 18:00–18:30 UTC). Pages can change, so the questions at the end should be settled in writing with the publishers before any public use.

What the canopy experiment fetched ([canopy-experiment.md](canopy-experiment.md), `src/canopy_sources.py`):

| | Dane County footprints | City street trees |
|---|---|---|
| Endpoint | `https://dcimapapps.danecounty.gov/arcgissrv/rest/services/Buildings/MapServer/2` ("Building Footprint") | `https://maps.cityofmadison.com/arcgis/rest/services/Public/OPEN_DATA/MapServer/0` ("Street Trees") |
| Fetched | 23 Dec 2026 16:45 UTC; 4,637 features in the analysis area (complete) | 23 Dec 2026 16:45 UTC; 6,545 of 6,547 records |
| `SOURCE` of the features | City of Madison 4,029; Dane County 589 (in the area) | — |

## 1. Dane County building footprints

### What the server itself says

The service and layer JSON carry **no terms at all**:

- `Buildings/MapServer?f=json`: `"copyrightText": ""`, `"description": ""`, `"serviceDescription": ""`.
- `Buildings/MapServer/2?f=json`: `"copyrightText": ""`, `"description": ""`. The layer has no date field and no edit-tracking information.
- `Buildings/MapServer/2/metadata?f=xml` has only a title ("Building Footprint") and an Esri creation date of 2023-10-02. That is the metadata record's date, not the data vintage.
- The server's services directory is disabled ("The administrator has disabled the Services Directory"), and its token service is on `mapportal.danecounty.gov`.

So the experiment's earlier summary of the "terms" did not come from the server. It came from the county's catalogue records, quoted below.

### The county's catalogue record for the same product

[Buildings Dane County, WI 2025](https://geodata.wisc.edu/catalog/F307B959-F91C-4E21-9B4E-52274506929A/metadata) is the UW–Madison GeoData@Wisconsin archive copy. Its originator is Dane County; its credit line is "Dane County Land Information Office, City of Madison, Ayres Associates"; it was published 2025-03-21; its update frequency is "unknown". It has no explicit licence. Its wording:

- Purpose and resource constraint: "This information is intended for cartographic use, general spatial analysis and as a spatial index to land related information. It is not intended for site specific analysis."
- Also in the purpose: "This data is intended for reference and mapping purposes, and may be used for basic applications such as viewing, querying, and map output production, or to provide a basemap to support graphical overlays and analysis with other spatial data."
- Use limitation: "The burden for determining 'fitness for use' rests entirely upon the requester. Dane County and its co-producers will not be liable in any way for accuracy of the data or for uses other than intended."
- Legal constraints: these add a university no-warranty statement, the county's liability language, and "It is not the intent of the parties to impose liability beyond that imposed by state statutes."

It is **not confirmed** that the MapServer serves this 2025 edition. It may be a later edit.

### The county's portal-wide licence text

The county's ArcGIS organisation ("Dane County, Wisconsin", org id `Tu5JcmtrRRLVaRlf`) attaches a licence text to its DCiMap application and four other viewers. DCiMap is the viewer built on the `dcimapapps` services. The text appears in the item's `licenseInfo` ([item 212ff31e…](https://www.arcgis.com/sharing/rest/content/items/212ff31e90714ad78c04da705b599447?f=json)) and in the open-data catalogue feed ([DCAT feed](https://gis-countyofdane.opendata.arcgis.com/api/feed/dcat-us/1.1.json), `license`). It reads, in part:

> The spatial data, and the information therein is provided "as is" without warranty of any kind, either expressed, implied, or statutory. The burden for determining 'fitness for use' rests entirely upon the requester. … Dane County does not accept liability as a result of changes to the data, nor is there responsibility assumed to maintain the data in any manner or form. **The User agrees not to misrepresent Dane County data sets, nor to imply that changes made by the User were approved by Dane County. Any data derived from the data must acknowledge the Dane County Land Information Office in the metadata.**

Two other pieces of evidence:

- Older county metadata ([Roads Dane County YE2016](https://geodata.wisc.edu/catalog/274CB44C-3B01-4100-BB52-D369332B5F9A/metadata)) says: "Refer to the License Agreement for Dane County Digital Geographic Data Sets." It also points to `https://lio.countyofdane.com/` for complete documentation. I could not find that agreement's text. The current LIO site ([lio.danecounty.gov](https://lio.danecounty.gov)) links the [open data portal](https://gis-countyofdane.opendata.arcgis.com/) and DCiMap, and shows no licence or disclaimer of its own.
- The [AccessDane disclaimer](https://accessdane.danecounty.gov/Home/Disclaimer) applies to the AccessDane site. It says "This information is to be used for reference purposes only", and it refers to a separate "Disclaimer for Internet Services". It is not specific to footprints.

### Reading, by use (not legal advice)

| Use | What the text supports | Open |
|---|---|---|
| Local analysis (what we do now) | "general spatial analysis" is an intended use. "Not intended for site specific analysis" is a fitness-for-use statement, not a stated prohibition. It is still relevant, because the atlas makes per-cell claims at 1.5 ft and the point inspector answers for single places | Whether the county reads a 1.5 ft visibility layer as "site specific analysis" |
| Publishing derived rasters or tiles (e.g. a terrain + hard obstacles layer) | The portal text expects derived data ("must acknowledge the Dane County Land Information Office in the metadata") and forbids implying county approval of changes. Neither the server nor the 2025 record grants a licence to redistribute | Whether the portal text governs the `Buildings` MapServer; whether a public tile layer is acceptable "derived data"; the exact acknowledgment wording |
| Redistributing the vectors themselves | Nothing grants it. UW redistributes archive copies, but that is the county's arrangement with UW, not a licence to third parties | Whether the vectors may be redistributed at all, and on what terms. **Not needed**: the plan is never to ship them |
| Attribution | Derived data: "acknowledge the Dane County Land Information Office in the metadata" (portal text). Catalogue credit: "Dane County Land Information Office, City of Madison, Ayres Associates" | Whether on-map credit is wanted in addition to metadata |
| City of Madison as source | 87% of the features in the analysis area have `SOURCE` = "City of Madison". The city's data policy reserves its IP rights (§2 below) | Whether city-sourced footprints carry city terms as well as county terms |

## 2. City of Madison street trees

### What the server says

- `OPEN_DATA/MapServer?f=json`: `"copyrightText": "City of Madison, Wisconsin"`. The service description is a stale "MWU fire hydrants." for the whole multi-layer service.
- `OPEN_DATA/MapServer/0?f=json`: `"copyrightText": ""`. Description: "Species-describes the species of each tree / Diameter-describes the diameter at the base of each tree from inspection date".

### The open-data portal item

The portal item is "Urban Forestry Street Trees" ([portal search API](https://data-cityofmadison.opendata.arcgis.com/api/search/v1/collections/dataset/items?q=street%20trees); [item b700541a…](https://www.arcgis.com/sharing/rest/content/items/b700541a20e446839b18d62426c266a3?f=json)). Its owner is `CityOfMadison`; it was created 2017-02-06 and modified 2025-12-03. It records:

- licence (`licenseInfo`): a link to the **City of Madison Data Policy** and nothing else;
- credit (`accessInformation`): "City of Madison Parks Department";
- "The locations of right of way trees maintained by the City of Madison Urban Forestry Department. … NOTE: Data last updated 11/19/2025";
- field list: "Inventory Date – Last inventory date", "Tree Diameter – Diameter breast height (DBH)".

**The two diameter definitions disagree.** The layer says diameter "at the base", but the portal item says "Diameter breast height (DBH)". The canopy experiment followed the layer. This matters for allometry (#11 literature question 6) and is a question for the city. "Last inventory date" also confirms that the date field is not a planting date.

The companion item "Urban Forestry Current ROW Planting Sites" (layer 26) links the same Data Policy. Its credit is "City of Madison Streets & Urban Forestry Division".

### The Data Policy ([cityofmadison.com/policy/data](https://www.cityofmadison.com/policy/data))

- "Public data sets made available on the web portal are provided for informational purposes."
- "The City does not warranty the completeness, accuracy, content or fitness for any particular purpose or use of any public data set made available on the web portal, nor are any such warranties to be implied or inferred with respect to the public data sets furnished therein."
- "The City reserves the right to discontinue availability of content on this website at any time and for any reason."
- "The City reserves the right to claim or seek to protect any patent, copyright, trademark, or other intellectual property rights …"
- "These Terms of Use do not grant anyone any title or right to any patent, copyright, trademark or other intellectual property …"

The policy says nothing about licences, attribution, redistribution or commercial use.

**The open-data ordinance.** It is MGO 3.72, "Public Accessibility to Municipal Data Sets", enacted 2012. The [Sunlight Foundation copy of the 2012 legislation](https://opendatapolicyhub.sunlightfoundation.com/collection/madison-wi-2012-08-15/) says public data sets are made available "without any registration requirement, license requirement or restrictions on their use", with exceptions. It also lets the department require a third party to "explicitly identify the source and version of the public data set" and give "a description of any modifications made to such public data set". **I have not checked this against the current codified ordinance.** It is the 2012 text from a third-party collection, and it should be confirmed on the city's current code.

### Other city pages

- The [Tree Inventory page](https://www.cityofmadison.com/streets/urban-forestry/tree-inventory) has no terms. It gives coverage limits:
  - the 2023–24 Davey Tree inventory did not include stormwater greenways;
  - "we could not afford to inventory every single tree in every Madison park";
  - University of Wisconsin property and other municipalities are not on the map;
  - "The information will be kept current, but it is not live."
  - Its organisational contact is the Urban Forestry general address on that page.
- The UW archive copy ([Street Trees City of Madison, WI 2024](https://geodata.wisc.edu/catalog/CBA0EB3E-E53A-407B-817E-C454548A25CD/metadata)) quotes the same Data Policy. It lists the originator as the City's MPO. That is surprising for a Forestry layer, and probably a cataloguing detail.

### Reading, by use (not legal advice)

| Use | What the text supports | Open |
|---|---|---|
| Local analysis | "provided for informational purposes"; no use restriction stated. The 2012 ordinance text says no licence requirement or use restrictions | Nothing material for local research |
| Publishing derived rasters or tiles (e.g. trunk cells in a hard-obstacle layer; tree-derived figures) | Not addressed by the policy. The ordinance text points to source-and-version identification plus a description of modifications | Whether the city is content with derived public layers, and the attribution it wants |
| Redistributing the points | Not addressed. The policy reserves IP and grants no title | Whether redistribution is allowed. **Not needed** |
| Attribution | Not required by the policy. Credits used by the city: "City of Madison Parks Department" (street trees) and "City of Madison Streets & Urban Forestry Division" (planting sites) | Preferred credit line |

## 3. How this fits #8

- [release-publication.md](release-publication.md) keeps footprints and trees outside every bundle ("Footprints and their rights stay on the separate #11/#12 research track"). atlas-v1 contains neither, and this doc changes nothing there.
- If a terrain + hard obstacles layer or a tree-informed layer is ever proposed for a release, it would need:
  1. a written answer from each publisher, recorded as a rights comment on #8, like the 3DEP metadata record. The lock's `rights` link would point to it;
  2. the agreed credit, in the viewer's credits panel, the data notice and the layer sidecar metadata. The county text asks specifically for acknowledgment "in the metadata";
  3. a statement on the layer, carried in the data notice, that changes and derivations are ours and not approved by Dane County or the City;
  4. Jack's approval of the specific archive, as for atlas-v1.
- Until then: local analysis only, no vectors in Git or bundles, and no derived real-data images outside private review.

## 4. Questions to send

**To the Dane County Land Information Office:**
1. Which terms govern the `Buildings/MapServer/2` layer on `dcimapapps.danecounty.gov`: the open-data portal licence text, the "License Agreement for Dane County Digital Geographic Data Sets", or something else? Where is the current text?
2. May we publish a derived raster or tile layer (a 1.5 ft modelled visibility map that uses the footprints as obstacles, with no footprint geometry in it) on a public website and a GitHub release?
3. Is the acknowledgment "Dane County Land Information Office" in the layer metadata and the on-map credits sufficient? Do you prefer specific wording?
4. Most features in central Madison have `SOURCE` = "City of Madison". Do city terms also apply to those features?
5. Which edition and date does the MapServer serve (e.g. the 2025 edition, or later edits)? Is there a per-feature capture or edit date anywhere?
6. Does "not intended for site specific analysis" preclude a public map that answers for individual 1.5 ft cells, if it is clearly labelled as a model?

**To City of Madison GIS / Urban Forestry:**
1. Under the Data Policy and MGO 3.72, may we publish derived layers that use the street-tree points, such as trunk cells in a modelled obstacle map, with no point data included?
2. What credit line do you prefer? Do you want source, version and modification notes in the metadata?
3. Is `DIAMETER` measured at the base (the layer description) or at breast height (the portal item)?
4. Is `INV_DATE` the last inventory date only? Do planting dates exist for trees planted since 2023?
5. Do you hold, or can you share, the date the record set was last reconciled with removals and plantings?

## 5. Draft email (to adapt)

> Subject: Terms for using [the building footprint layer / the street tree layer] in a non-commercial research map
>
> Hello,
>
> I'm working on a small non-commercial research project that models where the State Capitol can be seen from public places in central Madison. It uses the 2024 USGS 3DEP LiDAR. To separate buildings from trees we are testing [Dane County's Building Footprint layer (dcimapapps.danecounty.gov, Buildings/MapServer/2) / the City's Urban Forestry Street Trees layer (OPEN_DATA/MapServer/0)] as one input.
>
> We would only ever publish derived results: a map of modelled visibility at 1.5 ft resolution, as image tiles. We would not publish the [footprint polygons / tree points] themselves. Before doing so we'd like to confirm:
>
> 1. which terms apply to this layer, and whether publishing a derived map like this is acceptable;
> 2. how you would like the data credited (on the map and in the metadata);
> 3. [county] which edition the service holds, and whether the "not intended for site specific analysis" note rules out a clearly labelled model map at this resolution / [city] whether the diameter field is measured at the base or at breast height, and whether planting dates exist.
>
> We will state that the results are our own model, not reviewed or endorsed by [Dane County / the City]. Thank you for any guidance, and please let me know if someone else is the right contact.
>
> Best regards,
> [name]

## Retrieved metadata (local, not committed)

The JSON and XML read for this note are kept in the session scratchpad, not in the repository. The canopy run's own copies of the layer JSON are in `data/raw/dane_buildings/layer.json` and `data/raw/street_trees_full/layer.json` (gitignored). Their `copyrightText` and `description` match what is quoted above.
