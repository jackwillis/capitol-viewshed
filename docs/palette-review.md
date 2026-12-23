# Palette review: unknown without hatching, darker overlaps (#12, #3) — 23 December 2026

**Status: awaiting Jack's review.** This is a display-only comparison. It changes no class, ray calculation, statistic, tile or release. The public atlas-v1 preview is unchanged.

```
scripts/in-container.sh python -I src/palette_review.py       # ~1 min after the first run (fractions + OSM tiles cached)
scripts/in-container.sh python -I src/palette_review_page.py  # data/derived/palette_review/site/ (phone review page)
```

The review page is a private claude.ai artifact (`Capitol Views palette review`). It holds the same images as `data/derived/palette_review/site/`. Metrics are in `data/derived/palette_review/metrics.json`.

## Method

- **Views.** Four matched windows: city z13, neighbourhood z15, State St z17 and E Washington z17. Phone crops are 390×640 and desktop crops 1400×900, in CSS px at 1×.
- **Basemap.** Real OSM tiles, with the viewer's CSS filter applied.
- **Classes.** The atlas-v1 native joint classes, hash-checked and area-averaged to each pixel. Each pixel shows its most common known class, as in production.

## Unknown (no hatch)

| | Treatment | Problem |
|---|---|---|
| U0 | Current hatch | Reference |
| U2 | White wash | Invisible on white roads (ΔE 0 against clear); reads as clear |
| U3 | Neutral grey | Close to the outside veil (ΔE 3.2); fades on teal |
| **U5** | **Stone `#b8a88a`, up to 70%, full strength at ≥50% unknown** | Weakest ΔE 7.0 (5.9 under tritanopia), against the outside veil on a major road |
| U6 | Stone, full strength at ≥25% | As U5, stronger on slivers |

A darker outside veil was tried and rejected: under deuteranopia it collides with eye-inside teal (ΔE 0.6).

**Tradeoff, street z17.** Unknown recall / sliver recall / marked area ÷ true unknown area:
- any unknown pixel: 1.0 / 1.0 / 3.7–4.4×;
- U6: 0.97 / 0.95 / 2.8–3.2×;
- U5: 0.90–0.92 / 0.83 / 2.2–2.5×;
- pure coverage: 0.71–0.77 / 0.49–0.50 / 1.4–1.5×.

**Tradeoff, city z13.** No rule is both visible and proportionate:
- any unknown pixel: 45.6× the true area;
- U5: 1.3×, but recall only 0.31.

## Overlap ("blocked in both models")

The surveyed surface includes terrain. So the overlap means *terrain blocks; the surface model blocks too*. It does not mean two causes, and it does not mean buildings or trees.

| Rule | Description | Darker than each layer alone by ≥3 L* (real basemap pixels, all four vision types) |
|---|---|---|
| X0 | Current: exclusive brown | 0% (never darker) |
| X1 | Stacked 50% alpha | 96.7–99.3% |
| X2 | Multiply | 99.8–100%. The minimum margin is only 0.3 L*; it needs CSS blending and dims the whole map |
| **X3** | **Fixed deep plum `#3b1c2e` at 72%** | 99.95–100%. Darker than both layers on every pixel sampled; median margin 19–21 L* |

**Future independent causes.** Synthetic masks only, combined by multiply at 50% each: every added cause darkens by at least 11 L*.
