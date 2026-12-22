# Data sources and verification log

**Status:** Slice 0 inspection, 22 December 2026. Everything below comes from the original files and was checked by running `src/inspect_sources.py`. The full machine-readable output is in [`inspection/slice0-report.json`](inspection/slice0-report.json). Nothing here is a viewshed result or a field observation.

## Reproduce

```sh
scripts/in-container.sh python -I src/inspect_sources.py \
    --config config/slice0.toml --cache data/raw --report docs/inspection/slice0-report.json
```

The script downloads about 200 MB into `data/raw/` (about 350 MB once unzipped), which is gitignored. That includes the 100 MB vendor metadata zip, four DEM tiles and two LAZ tiles. S3 objects are checked against their MD5 ETags, and SHA-256 hashes go in the report. The container image (`Containerfile`) pins GDAL 3.12.2 and the Python packages. The script needs only the Python packages, so it also runs in a plain virtualenv built from `requirements.txt`. A run on a warm cache takes about 15 s.

## Primary source: Dane County 2024 3DEP LiDAR (WI_5County_B24)

| | |
|---|---|
| Original delivery | `https://web.s3.wisc.edu/wsco-wisconsinview/lidar/Dane/Dane_2024_3DEP_Delivery/`, hosted by WisconsinView/SCO. Objects were last modified 2025-11-18. |
| Producer | NV5 Geospatial for USGS, contract 140G0221D0012 / task order 140G0224F0128. Vendor metadata dated 2025-09-19. |
| Products used | `Raster_DEM_Tiles/` (bare earth, hydro-flattened), `Classified_LAS/` (LAZ), `Tile_Index/`, `other/spatial_metadata/` (swaths, maximum-surface-height rasters), `Metadata/Metadata.zip` (vendor FGDC XML and reports) |
| Horizontal CRS | NAD83(2011) / WISCRS Dane (ftUS), **EPSG:7599**, Lambert Conformal Conic. Confirmed in the tile-index `.prj`, the DEM GeoTIFF WKT and the LAZ WKT EVLR. |
| Vertical datum | NAVD88 using GEOID18, in **US survey feet**. The LAZ WKT is compound (`… + NAVD88 height (ftUS) - Geoid18`). **The DEM GeoTIFFs carry no vertical CRS**, so their datum is known only from the metadata. Values agree with the LAZ ground returns. |
| Units | US survey foot (0.3048006096 m) for x, y and z. |
| DEM tiles | 1500×1500 float32 cells, **1.5 ft (0.457 m)**, uncompressed, nodata −999999, `AREA_OR_POINT=Area`. Each tile is 2250 ft square, and every DEM zip is exactly 9,443,913 bytes. |
| LAZ tiles | LAS 1.4, point format 6, 0.01 ft scale, adjusted-standard GPS time. The Capitol tile holds 7.2 M points, about 15 pts/m². |
| Classes present | 1 unclassified (includes buildings and vegetation), 2 ground, 7 low noise, 9 water, 17 bridge decks, 18 high noise, 20 ignored ground. Classes 7 and 18 are always withheld. No overlap bits are set. **There are no building or vegetation classes**, so a later obstruction surface has to come from class 1 and the first returns. |
| Acquisition | Swaths flew on 2024-04-10, 04-15 and 04-16 UTC; the last swath was the evening of 04-15 local time. Spring, leaf-off. Both Capitol-area swaths (412, 413) were flown on **2024-04-15 between 21:33 and 22:26 UTC**. |
| Stated accuracy | Required NVA is 19.6 cm at 95% confidence, and horizontal accuracy is ±38 cm at 95% confidence. These figures describe bare open terrain, not a derived viewshed. |
| Terms | Vendor FGDC: "No restrictions apply to these data"; acknowledgement of the provider is "appreciated." No license file or constraint appears in the delivery or the UW ISO record. The data are USGS-contracted 3DEP and probably public domain, but this is **not yet confirmed** for redistributing derived rasters. Ask SCO/WisconsinView before publishing exports. |

### Tile naming and coverage

- The tile name is `floor(xmin/1000)` followed by `floor(ymin/1000)` in WISCRS feet; for example, `819481` covers x 819000–821250 and y 481500–483750. This holds for all 6757 full tiles. The other 359 edge tiles are clipped to the county (the vendor index path says `…\Clipped\…`).
- The index has 7116 tiles covering 1253.76 sq mi, which matches the stated "approximately 1253 total square miles."
- **There is a DEM for all 7116 tiles, but LAZ files for only 7075.** The 41 tiles without LAZ are open water in Lakes Mendota, Monona and Kegonsa (for example 823477, which is a constant 844.42 ft in the DEM), plus a few edge tiles. The catalog's LAZ index omits the same 41. Over water, the DEM is a hydro-flattened plane and there are no point returns.

### The inconsistent catalog bounding box: resolved

| Source | Box (W, E, S, N) | Verdict |
|---|---|---|
| UW ISO 19139 XML (`rml-gisdata/metadata/Dane_LIDAR_USGS_2024.xml`), which the catalog metadata page displays | −91.556, −90.770, 46.154, 46.959 | **Wrong.** The centre falls in **Bayfield County** (Census TIGERweb). This looks like a template carried over from another county; the cause is not confirmed. |
| GeoDiscovery Aardvark `locn_geometry` (all three records) | −89.8385, −89.0087, 42.8451, 43.2942 | Matches the Census Dane County extent to within about 4 m. It is the county outline, not the data footprint. |
| Vendor FGDC XML | −89.8422, −88.9888, 42.8402, 43.2951 | Matches the delivered data. |
| Tile-index union (computed) | −89.8397, −88.9909, 42.8410, 43.2951 | The actual data footprint, about 1.4 km past the county line on the east. |

The catalog GeoJSON tile indexes are simplified copies of the vendor index: the median area mismatch is 0.4%, with a worst case of 174% on clipped west-edge tiles. Use the vendor shapefile for geometry. The plan also cites `cc2f4675…` as the "LiDAR metadata"; that record is actually the **breaklines** item, and it shares the same ISO XML.

### Metadata versus file discrepancies

| Claim in metadata | Actual file | Effect |
|---|---|---|
| DEM "0.5 meter cell size"; FGDC rows and columns 4500; absres 0.5 Foot US | Cells are **1.5 ft (0.457 m)**, 1500×1500 | Record the real 1.5 ft value. The product is roughly the 0.5 m the specification calls for, but neither metadata figure is literally true. |
| FGDC `longcm` −89 | The CRS central meridian is **−89.4222…** (EPSG:7599) | FGDC is wrong. Always take the CRS from the file WKT. |
| Processing text says ignored ground is "Class 10" | The files and the FGDC class list use **class 20** | Filter on 20. |
| begdate–enddate 2024-04-10 to 04-15 | One swath is dated 2024-04-16 UTC | The vendor dates are local time. This makes no practical difference. |
| "No void areas" | No nodata appears in any sampled DEM tile, but water is hydro-flattened | Treat lake surfaces as synthetic. They are fine for terrain lines but are not measured surfaces. |

## Capitol target

| | |
|---|---|
| **Proposed target (statue tip)** | WISCRS Dane x = 821170.3, y = 482831.0 ft. That is 43.0746870 N, 89.3841608 W in NAD83(2011). |
| **Elevation** | **1208.46 ft NAVD88 (GEOID18) = 368.34 m.** This is the highest LiDAR return over the dome. |
| How it was obtained | From the highest returns in LAZ tile 819481 within 60 ft of NGS station OM1081. The two independent flightlines give maxima of 1208.46 and 1208.42 ft. The vendor maximum-surface-height raster peaks at the same 1208.46 ft in that cell. |
| Horizontal check | **NGS OM1081 "MADISON WIS ST CAPITOL DOME"** is a third-order intersection station (NAD 83(1991), first observed 1935, recovered in 2012). The LiDAR top cluster sits **2.4 ft (0.73 m)** from it. This is within the combined LiDAR and third-order tolerances, and the difference between NAD83(1991) and NAD83(2011) is a few centimetres. NGS publishes **no elevation** for the station. |
| Height consistency | NGS describes a 15.4 ft statue and a total height of 289.9 ft, which implies a base at 918.6 ft. The Capitol's figure of 284.4 ft from the ground floor implies a ground floor at 924.1 ft. Ground returns within 400 ft range from 903.2 to 925.7 ft. Both published heights are therefore consistent with the target, but neither one served as an input. |

**Status of the elevation.** 1208.46 ft NAVD88 is the **highest observed return** and is used as a **working target elevation**. The evidence does not establish how far the true tip lies above it. The statue is roughly 1–2 m across and is sampled at about 15 pts/m², so the very top may have been missed; how much has not been measured. Seven of the 19 returns within 2 ft of the top were classed as high noise and withheld. A surface built only from non-withheld points still reaches 1208.46 ft at this spot, but around it the statue is thinned. Later work treats other target heights as **sensitivity experiments, not uncertainty bounds**. This assumes the statue has not been altered since April 2024. The point is the statue tip only: it says nothing about how much of the dome is visible.

## Candidate viewpoints: desk-chosen, not field-checked

| Candidate | Point (NAD83(2011)) | Ground (DEM) | Distance to target | How chosen |
|---|---|---|---|---|
| Olin Park, north shoreline | 43.059947, −89.385317 | 846.43 ft (lake at 844.42) | 1640 m | The DEM land cell (at least lake level + 1 ft) inside OSM way 390547257 (v14) nearest the target. **On the Slice 1 map it sits where the John Nolen Drive causeway meets the park, possibly at the roadway: move it to a safe public spot before any visit.** Public access and the actual standing spot are unchecked. |
| Bascom Hill summit | 43.075332, −89.403803 | 956.32 ft | 1601 m | OSM node 349451685 (v8, `natural=peak`, GNIS 1842317), taken as-is. A hillside on the State Street axis. It is not a surveyed standing point. |

Both sightlines lie entirely within the index and have DEM and LAZ coverage. Olin's line crosses tiles 819477, 819479 and 819481; Bascom's crosses 814481, 816481 and 819481. All of it was flown on 2024-04-15 or 16. These checks establish that data exist along the lines. **They say nothing about visibility.**

## Supporting references

- NGS datasheet OM1081: <https://www.ngs.noaa.gov/cgi-bin/ds_mark.prl?PidBox=OM1081>. US Government work.
- Census TIGERweb county extents (Dane 55025, Bayfield 55007). Public domain.
- OpenStreetMap API, for the park polygon and summit node. © OpenStreetMap contributors, ODbL 1.0. Attribution is required wherever OSM-derived points are published.
- Not yet inspected: Madison 2022 city delivery (`lidar/Dane/Madison_2022_City_Delivery/`, which includes `Raster_DSM_Tiles/`), the 2024 WVP countywide mosaics (60 GB in WISCRS ft and 52 GB in WTM m; too large to need), the breaklines and the building footprints.

## Open items

1. Confirm redistribution terms for derived rasters with SCO/WisconsinView.
2. Decide whether Slice 1 works in native WISCRS ft or reprojects to metres. Native is simpler and avoids resampling; whichever is chosen, convert units explicitly once.
3. Field-check the candidate points: their access, the exact standing spot and what can be seen. Until then they stay "desk candidate."
4. Optional: ask WisconsinView to correct the ISO bounding box.
