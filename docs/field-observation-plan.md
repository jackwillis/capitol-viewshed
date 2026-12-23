# Field observations: planning (#5, with #11 and #13) — 23 December 2026

**Status.** This is a plan only. **No field observations exist.** Nothing here describes any place as safe, accessible or checked.

## What one observation records

| Field | Notes |
|---|---|
| id, observer, date and time (local, with time zone) | |
| position: lat/lon, source (GNSS device, map tap), horizontal uncertainty (ft) | Repeatable: a second visit should reach the same spot |
| eye height (ft above ground) and stance | Standing, seated, etc. |
| leaf state | none / budding / partial / full, plus species notes if relevant. Weather and haze too |
| **Capitol parts, each one of visible / partly visible / not visible / cannot tell** | statue; lantern and cupola; dome (upper half); drum and colonnade; pediment or wings; other recognisable feature (named) |
| obstruction for each part not fully visible | building / tree trunk / branches (leaf-off) / foliage / vehicle or temporary / terrain / unknown |
| photos: direction, focal length or zoom, rights | Photos are evidence, published only with rights cleared (#8) |
| model versions compared | The manifest hashes of each model layer at that point, recorded at comparison time, not at observation time |

The per-part classification is the shared interface:
- for #13, the landmark extent: which parts are seen;
- for #11, whether the obstruction is vegetation or a hard obstacle, and in which season.

It also keeps the current single-target model honest. That model predicts the line to the statue tip only, so a "dome visible, statue not" observation is not a contradiction.

## Sampling (decided before going out)

**Strata.** Sites are chosen across:
- each model's predicted class: clear and blocked under the exact solid columns; terrain-only line of sight but surface-blocked;
- distance bands (<1,000, 1,000–3,000, ≥3,000 ft);
- landscape: street corridor, park or shore, built block;
- boundaries: within 10 ft of a class change.

**Corridors.** East and West Washington Avenue are included, sampled at fixed spacing along both sidewalks, *not* only where a view is expected.

**Splitting the sample.** Sites are split into *development* (used to set any vegetation parameters in #11) and *held-out* (used only to evaluate). Nearby sites, within one block, go to the same side.

**Seasons.** Leaf-off (Dec–Mar) and leaf-on (Jun–Sep) visits at the same held-out sites where practical.

**Excluded.** Private property, roadways and places without safe public footing. The Olin shoreline candidate may be near the roadway and is not assumed accessible.

## Comparison and reporting

**Per site.** For each site and part: predicted (per model and version) against observed, with "cannot tell" kept apart from either.

**What to report:**
- false "visible" claims and missed views, by stratum, with counts and intervals;
- no population accuracy from a small or curated sample;
- each mismatch, with its stated cause (vegetation, a model limitation, position uncertainty, unknown).

**Format check first.** A synthetic set of observations exercises the format and the comparison code before any real visit.

**Pilot.** The first pilot's sites, block split, sealed held-out predictions, access review, protocol and scoring rules are in [field-pilot.md](field-pilot.md).
