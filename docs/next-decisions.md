# Decision record for the next session (#11, #12, #13)

**Status, 24 December 2026.** Written from the issue comments and the local `score-map-review` branch (`bd88151`, not
pushed). Nothing here is published, and the live default is unchanged.

## What Jack has decided

One primary map showing **only the Capitol view score**, in ColorBrewer PuRd, light to dark
([#12](https://github.com/jackwillis/capitol-viewshed/issues/12), 24 December):

| Score | Colour | Points in snapshot-13 |
|---|---|---:|
| 0 to <25 | `#f1eef6` | 41,497 |
| 25 to <50 | `#d7b5d8` | 126,911 |
| 50 to <75 | `#df65b0` | 29,044 |
| 75 to 100 | `#ce1256` | 17,887 |

The colours are decided. **Assigning them to these bands is a proposal that Jack asked to confirm in review.** Share and
apparent size stay available on tap or in About, not as layers. Hidden, not in view, eye inside, unknown, pending and
outside coverage stay distinct from a low score and from each other, with no hatching. The earlier stacked layers are
kept as research, and earlier releases stay available for rollback.

## What the score is

`100 × (0.60 × share + 0.40 × (1 − e^(−size / 5)))`

- **Share:** the part of the dome group (statue, lantern, dome, drum) not hidden, by solid angle, compared with bare
  ground and the Capitol alone.
- **Size:** the visible solid angle in square degrees.
- **From:** the April 2024 leaf-off survey as solid columns, an eye 5.25 ft above the ground, one point every 6 ft.

**It does not measure** beauty, the chance of recognising the Capitol, or what a person has seen. The weight 0.60 and
the scale 5 are working choices, calibrated against nothing. No point has been visited. A point is hidden, not low, when
under 1% of the dome or fewer than 3 rays get through. 2,512,328 of 3,515,625 points (71%) are pending: not calculated,
not blocked.

## What needs new sightlines

| Change | Saved measurements are enough? |
|---|---|
| Colours, band edges, weight, size scale, map text | **Yes**, in seconds |
| A different mix of the stored Capitol parts; the 1% rule; the water tag | **Yes** |
| The 3-ray rule | Yes, but from the merged runs: the store has no ray counts |
| Trees, season, any obstacle change | **No.** Saved totals do not say which rays met trees |
| Eye height, target or part bands, refraction | **No** |
| New places or closer spacing | **No** |

The choices are not cosmetic: moving the band edges to 20/40/60 changes the band of 39% of measured points, and a share
weight of 0.25 or 0.85 changes about 40% (from `score_reinterpret.py`; the restore test ran it again).

## A small winter-like vegetation experiment (not started)

**This would be a sensitivity test, not a winter prediction.** The present model is already leaf-off, but a bare tree
blocks like a wall. How much light a bare crown lets through is not known from this survey.

Use only the four existing windows (Square, East and West Washington, Olin shore) and the same observers and score:

| Case | Trees | State |
|---|---|---|
| 1 | solid columns | saved |
| 2 | multi-return cells removed everywhere | saved; can also open roof edges |
| 3 | removed, except inside building footprints | **to run**; the present renderer can do it |
| 4 | crowns solid, open underneath, trunks kept | **to run**; needs a new renderer, first checked against the present one on solid columns |

Report per window: points that change band or state, disagreement between cases, unknowns, time and memory. Cases 1 and 3
are not strict bounds. Put new code in new files, so that the hashed engine files stay unchanged. Use the footprints
locally only; their terms are not settled. Suggested limit: four windows, 30 minutes of computing, 7 GB.

**Observations needed to interpret it** ([field pilot](field-pilot.md), #5):

- points where cases 1 and 3 disagree, especially with bare crowns 50–200 ft away, and some where they agree;
- photos at eye height with position, date, eye height, weather, and whether trees are bare, evergreen or holding leaves;
- for each Capitol part: visible, partly or not, and what hides it: building, trunk, branches or evergreen;
- "nothing seen" recorded as a result;
- development blocks only for tuning. Every held-out observation is entered before the sealed predictions are opened.

The trees are bare now and will leaf out in spring, so **the season for these photos is limited**. The computing is not.

## The score-map preview

- **Where:** private and local, at `data/derived/landmark_extent/score_review/r1/index.html` in the
  `capitol-viewshed-batch` checkout. It is not deployed. Its code and notes (`docs/score-map.md`) are on
  `score-map-review`, which existed only on this laptop until the recovery bundle took a copy.
- **Checked:** its classes equal the published score tiles in all 90,898,432 pixels. It rebuilds byte for byte from the
  recovery bundle. **Not checked:** a real phone.
- **To look at in review:** `#f1eef6` is almost white, so the lowest band can be the brightest thing beside dark hidden
  areas; most of Monona Bay is 25 to <50; some state colours are close for colour-blind viewers (taps name the state).

## Out-of-date text on the live map

The live site (preview 16) still says, for all three landmark layers, "Calculated in **five** 1,000 ft windows only".
There are 38, covering 29% of the area, as the group note correctly says. The line is in `web/layers.json` three times.
Pages publishes any change to main, so it was left alone here. Fix it in the next approved release. The packaging check
covers the group note only; extending it to this line would stop the text going stale again.

## Decisions waiting for Jack

1. Confirm or change the band-to-colour assignment, after opening the preview on a phone.
2. Whether near-white is acceptable for the lowest band beside dark hidden areas.
3. What replaces the three live landmark layers when the score map becomes the default.
4. Whether to run winter cases 3 and 4, and when field photos could be taken.
