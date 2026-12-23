# Palette review: unknown without hatching, darker overlaps (#12, #3) — 23 December 2026

**Decision (Jack, 23 Dec 2026).** Jack accepted the recommended direction:
- **unknown:** stone tint (`#b8a88a`);
- **overlap:** fixed deep plum (`#3b1c2e`) where both models block;
- the draft legend wording below.

**Follow-up decisions (Jack, 23 Dec 2026):**
- **Sliver strength:** U6, full strength where a quarter or more of a pixel is unknown.
- **City zoom:** graded unknown starts at z14.

**Guard (added in implementation).** With clear areas uncoloured, a mostly-unknown pixel left undrawn would read as line of sight. So at z12–13, pixels at least half unknown still get the stone tint at full strength.
- In the city window this marks 7% of unknown cells, at 0.11× their area.
- Without the guard, about 15 mostly-unknown pixels in that window would look clear.
- It is an easy one-line change in `src/atlas_tiles.py` (`CITY_SHARE`) if Jack prefers nothing at all below z14.

**Implementation: branch `palette/stone-plum`, not main.**
- **Tile builder** (`src/atlas_tiles.py`): stone in 8 strength steps, in the tile palette, over the most common known class.
- **Registry** (`web/layers.json`): stone unknown, plus the deep plum and new label for "terrain blocks (surface too)".
- **Why a branch.** The Pages release build requires main's viewer legend to equal the legend packaged in the released bundle (`release_registry`, tested in `tests/test_release_bundle.py`), so an unreleased palette cannot sit on main. Merge it with the next release lock through #8. The public atlas-v1 preview still shows the hatch and the exclusive palette.

No class, ray calculation or statistic has changed.

**Correction.**
- The first version of this record and of the review page said the atlas-v1 hatch is not drawn at z12–13. That was wrong: atlas-v1 hatches from z12, so at city zoom it marks 46× the true unknown area.
- U0 and the record now reflect this.

This page records **every alternative tried**, including those dropped before the review page, with its measurements.

```
scripts/in-container.sh python -I src/palette_review.py       # ~1 min once the fractions and OSM tiles are cached (first run 2 min 18 s)
scripts/in-container.sh python -I src/palette_review_page.py  # data/derived/palette_review/site/ (phone review page)
```

- **Review page.** A private claude.ai artifact, "Capitol Views palette review"; the same files are in `data/derived/palette_review/site/`.
- **Raw numbers.** `data/derived/palette_review/metrics.json`.
- **Peak memory.** About 1.2 GB for the whole run, with no swap growth (#9).

## Method

- **Views.** Four matched windows:

  | View | Zoom | Centre |
  |---|---|---|
  | City | z13 | 43.0735, −89.3842 |
  | Neighbourhood | z15 | 43.0730, −89.3842 |
  | State St | z17 | 43.0738, −89.3868 |
  | E Washington | z17 | 43.0790, −89.3745 |

- **Crops.** Phone 390×640 and desktop 1400×900, in CSS px at 1×, as Leaflet draws these tiles. Metrics use the desktop window.
- **Basemap.** Real OSM tiles, cached in `data/derived/palette_review/osm/`, with the viewer's CSS filter (saturate 0.55, contrast 0.95, brightness 1.03) applied in numpy.
- **Classes.**
  - The atlas-v1 native 1.5 ft joint classes, hash-checked against both manifests.
  - Area-averaged to each display pixel as class fractions.
  - The known class drawn is the most common known class, as in production.
  - Occlusion layers are 50% each; modelled line of sight is uncoloured.
- **Unknown metrics.**
  - A pixel *shows unknown* when its mark is at ≥25% of full strength.
  - **Recall:** share of unknown cells in such pixels.
  - **Slivers:** unknown cells with ≤2 unknown 8-neighbours, i.e. isolated cells and one-cell lines.
  - **Area ×:** marked area ÷ true unknown area.
  - **Known hidden:** share of known cells in marked pixels.
  - A pixel's unknown share is a drawing weight, **not a probability of visibility**.
- **Darkness test.** CIE L* lightness at every 7th real basemap pixel of each view, for the overlap and for each layer alone at the same pixel, under normal vision and simulated protanopia, deuteranopia and tritanopia (Machado 2009).
- **Colour difference.** CIEDE2000 between map states on flat OSM colours (`src/contrast_check.py`), with the same simulations. Under 5 is hard to tell apart at a glance; under 10 is weak for small marks.

## 1. Unknown treatments

### Colours

| Id | Treatment | Outcome | Weakest ΔE00 (normal / worst simulated) |
|---|---|---|---|
| U0 | atlas-v1 hatch: dark/white stripes z12–15 on any pixel touching unknown, light grey fill z16+ | Rejected by Jack | 7.6 / 0.4 (inside vs unknown, protanopia), averaging the stripes, which understates a high-contrast pattern |
| U1 | White wash 60% on any pixel touching unknown | Dropped after the first render: reads as clear, and overstates area as much as the hatch | Same colour problem as U2 |
| U2 | White wash, up to 65%, full at ≥50% unknown | Rejected | **0.0**: invisible on white roads, the same as clear |
| U3 | Neutral grey `#969696`, up to 75%, full at ≥50% | Rejected | **3.2**: confused with the outside veil; 1.1 against teal under protanopia; fades on teal |
| U4 | White wash feathered over 3×3 px | Dropped after the first render: halos along building edges, worst geometry (below), and the white-wash colour problem | As U2 |
| U5 | Stone `#b8a88a`, up to 70%, full at ≥50% unknown | Same colour; weaker on slivers than U6 | **7.0 / 5.9** (outside veil on a major road, tritanopia) |
| **U6** | **Stone, full at ≥25% unknown, from z14** | **Accepted** | 7.0 / 5.9 (same colour) |

**Colour search behind U5.** 15 hues × 5 alphas were scored by the weakest ΔE00 against clear, outside, inside, purple, brown and deep plum, on every OSM colour and under every simulation (scratch script, not kept). Best results:

| Colour | Alpha | Weakest ΔE00 | Where |
|---|---|---|---|
| `#c2b280` (sand) | 0.7 | 6.7 | against brown, deuteranopia |
| `#bfae8f` | 0.7 | 6.5 | |
| `#b8a88a` (stone, chosen) | 0.6 | 6.4 | |
| `#b8a88a` (stone, chosen) | 0.7 | 5.9 | |

Stone was preferred to sand because sand sits closer to the brown terrain colour.

**Rejected: a darker outside veil.** `#4f5866` at 55% separates grey unknown from outside (5.7 normal) and raises stone to 8.8. But it collides with eye-inside teal under deuteranopia (**ΔE 0.6**). The veil stays `#7d838c` at 45%.

### How strongly to mark unknown

Each row is one rule for marking from a pixel's unknown share. Cells: recall / sliver recall / area × / known hidden.

| Rule | City z13 | Neighbourhood z15 | State St z17 | E Washington z17 |
|---|---|---|---|---|
| any unknown (U0 hatch, U1) | 1.00 / 1.00 / 45.6 / 47% | 1.00 / 1.00 / 15.4 / 16% | 1.00 / 1.00 / 3.67 / 7.9% | 1.00 / 1.00 / 4.37 / 5.3% |
| full at ≥10% | 0.75 / 0.48 / 9.64 / 9.4% | 0.89 / 0.73 / 7.19 / 7.1% | 1.00 / 0.99 / 3.22 / 6.6% | 0.99 / 0.99 / 3.79 / 4.4% |
| full at ≥25% (U6) | 0.51 / 0.19 / 3.62 / 3.3% | 0.75 / 0.43 / 3.68 / 3.3% | 0.98 / 0.95 / 2.78 / 5.3% | 0.97 / 0.95 / 3.23 / 3.6% |
| full at ≥50% (U2, U3, U5) | 0.31 / 0.06 / 1.29 / 1.0% | 0.60 / 0.19 / 2.03 / 1.6% | 0.92 / 0.83 / 2.22 / 3.8% | 0.90 / 0.83 / 2.51 / 2.5% |
| pure coverage | 0.16 / 0.01 / 0.37 / 0.2% | 0.40 / 0.04 / 0.88 / 0.5% | 0.77 / 0.50 / 1.40 / 1.9% | 0.71 / 0.49 / 1.46 / 1.2% |
| feathered 3×3 (U4) | 0.24 / 0.06 / 1.38 / 1.2% | 0.53 / 0.17 / 2.63 / 2.4% | 0.81 / 0.50 / 2.77 / 5.8% | 0.74 / 0.46 / 3.06 / 3.7% |
| majority only (accepted z12–13 rule) | **0.07 / 0.00 / 0.11 / 0.03%** | 0.19 / 0.01 / 0.26 / 0.08% | 0.52 / 0.07 / 0.66 / 0.4% | 0.41 / 0.06 / 0.55 / 0.2% |

**What the table shows:**
- **City zoom.** No rule is both visible and proportionate. Marking every pixel that touches unknown (what atlas-v1's hatch does) covers 46× the true area. U5 is proportionate (1.3×) but shows only 31% of unknown cells. The accepted rule shows only mostly-unknown pixels: 7% of unknown cells at 0.11×.
- **Street zoom.** U6 shows about 95% of sliver cells at 2.8–3.2×; U5 shows 83% at 2.2–2.5×.

## 2. Overlap rules ("blocked in both models")

The surveyed surface includes terrain, so every cell the terrain blocks, the surface blocks too (joint class 6). With both layers on:
- an overlap means *terrain blocks, and the surface model blocks too*;
- it is not two independent causes;
- it is not buildings or trees.

Purple (surface blocks a line the terrain allows), teal, unknown and outside are the same under every rule.

Cells: share of pixels darker than both layers alone by ≥3 L* / minimum margin / median margin, in L*.

| Id | Rule | City z13 | Neighbourhood z15 | State St z17 | E Washington z17 | Outcome |
|---|---|---|---|---|---|---|
| X0 | Exclusive: brown 50% replaces purple (current) | 0% / −12.7 / −7 to −10 | 0% / −12.9 / −7 to −10 | 0% / −13.1 / −7 to −11 | 0% / −13.1 / −7 to −10 | Rejected: adding terrain makes these places lighter |
| X1 | Stacked alpha: brown 50% then purple 50% | 98.4–99.3% / −8.2 / 10–13 | 98.5–99.1% / −11.3 / 9–12 | 96.7–98.0% / −12.3 / 10–12 | 97.4–98.6% / −12.3 / 10–12 | Rejected: lighter over dark map features |
| X2 | Multiply (CSS `mix-blend-mode`), 50% per layer | 100% / 3.2 / 15–17 | 99.97% / 0.7 / 15–17 | 99.8% / 0.3 / 14–17 | 99.9% / 0.3 / 15–17 | Rejected for now: thin worst case, needs browser blending, dims the whole map. Kept as the rule for future independent causes |
| **X3** | **Fixed deep plum `#3b1c2e` at 72%, normal blending** | 100% / 5.3 / 20–21 | 100% / 2.8 / 19–20 | 99.95–100% / 2.0 / 19–20 | 99.98–100% / 2.0 / 20–21 | **Accepted.** Darker than both layers alone on every pixel sampled |

**Future independent causes (synthetic).** Made-up masks only; no separate buildings or vegetation model exists yet (#11).
- Three causes (`#b35806`, `#542788`, `#1b7837`), combined by multiply at 50% each, over flat OSM colours.
- Every superset is darker than each of its subsets by at least 11.0 L*, under all four vision types.
- A fixed colour like X3 would need one designed colour per combination, tested the same way.

## 3. Legend wording (accepted draft, both layers on)

- No colour: Line of sight in both models
- Purple 50%: Surveyed surface blocks a line the terrain allows
- Deep plum 72%: Terrain blocks the line (the surface model, which includes terrain, blocks it too)
- Teal 50%: Eye level inside the surveyed surface: not computed
- Stone, up to 70%: Unknown in either model: stronger where more of the place is unknown; zoom in for small gaps
- Grey veil 45%: Outside the analysis area (not computed)

Each layer alone keeps its current colours: terrain blocks in brown, surface blocks in purple. Missing tiles and failed loads are reported in the status line, as now.

## Phone review of the stone/plum palette (23 Dec 2026)

**Purpose.** Matched phone screenshots of atlas-v1 and stone/plum, before anyone proposes atlas-v2. This is review material only: no release and no Pages deploy, and atlas-v1 stays live. The page went to Jack privately; **no images are committed**.

**Branch `palette-review-phone`.**
- The stone/plum tile builder and registry are re-applied on current main (a revert of 83c49a5).
- The legend note under the three exact/GDAL surface and joint layers is reworded. The branch still said "Unknown is striped at every zoom"; it now describes the stone tint, the z12–13 majority rule and the area overstatement (about 2× at z18, 3–5× at z14–17).

**Sites (local only, in a scratch directory).**
- **A, atlas-v1:** `src/release_bundle.py build` from the verified live `capitol-atlas.zip` (SHA-256 `d3f0a8f8…`), with main's viewer.
- **B, stone/plum:** `src/prepare_release.py --profile combined-exact`, using the stone/plum tiles rebuilt locally on 23 Dec and this branch's `web/`, then `release_bundle.py build`. This is a local candidate archive, never uploaded.
- Joint class counts are identical in A and B (checked from the sidecars).

**Renders.** `scripts/palette_phone/render.py WORK`, then `measure.py WORK OUT`; the views are listed in `scripts/palette_phone/views.json`.
- **Browser.** Headless Chromium at 390×560 CSS px, 1× scale, with both models on; the panel and zoom buttons are hidden for the map shots. The legend is captured at 390×844, 2×.
- **Views.** Nine:
  - city: z13 whole area, z12, z14 downtown;
  - neighbourhood (z15): Capitol Square, Bascom Hill, East Washington;
  - street (z17): East Washington at Blount, West Washington at Broom, Langdon / Mendota shore.
- **Single layers.** At Bascom Hill and Langdon, terrain-only and surface-only renders as well, for the darkness test.
- **OSM tiles.** Served to the browser from a local cache, seeded from this review's earlier cache. Only 14 were fetched, sequentially, with a generic identifying User-Agent.

**Screen-pixel measurements** (`screen_metrics.json`, scratch only).
- **Method.** For each screen pixel, the palette index of the class tile under it is read from the tile PNGs at the positions Leaflet drew them. The attribution strip is excluded, and so is any pixel where the boundary line or the Capitol marker is drawn (found by diffing basemap renders with and without vector panes).
- **Unknown vs clear.** CIEDE2000 between a stone pixel whose known class is uncoloured and the same pixel in a basemap-only render, under normal vision and Machado (2009) protanopia, deuteranopia and tritanopia.
  - Full-strength stone: median ΔE 13.0–15.7; under 5 at ≤0.5% of pixels, on tan major-road casing (lowest 2.6).
  - Every marked pixel (≥25% strength): median 5.8 at z14, 7.8–10.1 at z15, 12.3–13.3 at z17. Under ΔE 3: 11% at z14, 4–6% at z15, 0–2% at z17.
- **Overlap darkness.** L* of each deep-plum pixel against the same pixel with only the terrain layer and with only the surface layer.
  - Stone/plum: 100% darker than both by ≥3 L*, across 34,343 px and all four vision types; worst +6.4, median +19 to +22.
  - atlas-v1, same pixels: 0%; worst −12.2, median −7 to −10. Its brown is lighter than the surface-only purple.
- **z12–13 guard.** 68 stone pixels of 60,762 land pixels in the z13 window, and 7 of 15,252 at z12. Over the whole area, 90–95% of unknown cells are unmarked at z12–13 (atlas-v1: 0.5–0.6% unmarked, at 23–28× the area).

**Found while reviewing, not changed.** The legend swatch for "outside the analysis area" is still striped (`.swatch.veil` in `web/style.css`), although the map draws a plain grey veil. This is the same in atlas-v1.

**Not done.** A physical phone in daylight and a screen reader.

## Next

1. Rebuild the release layers locally (`atlas-terrain`, `atlas-surface-exact`, `atlas-joint-exact`) and check them in the local preview.
2. Prepare a new release through the #8 process. Publishing needs Jack's go-ahead; atlas-v1 stays live until then.
