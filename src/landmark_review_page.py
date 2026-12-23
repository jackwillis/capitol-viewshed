"""Local review copy of a staged landmark snapshot, with a plain-language review page (#13).

Copies a verified staged site and adds `review.html` (score explanation, examples linked into the
map, sensitivity, coverage classes, proposed legend wording, the US 151 pilot's points and the
strip benchmark) plus the pilot's and strip's point files. Local only: nothing here enters a
release archive, Git or Pages (#8).

Run: scripts/in-container.sh python -I src/landmark_review_page.py --site <staged site> --out <dir>
"""

from __future__ import annotations

import argparse
import html
import json
import math
import shutil
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / "data/derived/landmark_extent/review"
PILOT = ROOT / "data/derived/corridor_us151/results.json"
PLAN = ROOT / "data/derived/corridor_us151/plan.json"
STRIP = ROOT / "data/derived/corridor_strip"
E = html.escape

EXAMPLES = [  # key in score_examples.json, heading, what it shows
    ("near_square_full", "Near the Capitol, nothing in the way",
     "The whole dome group is visible and it is large, so every weight gives 100."),
    ("near_square_measured", "Near the Capitol, partly hidden",
     "About half hidden, but still very large: the size term is full, so the weight decides the score."),
    ("tip_blocked_dome_visible", "Statue tip blocked, dome visible",
     "The published map's line to the statue tip is blocked here, yet half of the dome group shows."),
    ("tip_visible_dome_blocked", "Statue tip visible, dome hidden",
     "The reverse: the tip line clears, but under 1% of the dome group is visible, so it is classed hidden."),
    ("not_in_view", "Hidden by the Capitol itself",
     "Behind a wing: the Capitol's own body hides the whole dome group even with nothing else around."),
    ("state_street", "State Street, about 2,000 ft", "Less than half visible and modest in size."),
    ("east_washington", "East Washington Avenue, about 2,700 ft",
     "Almost all visible but smaller: here the weight changes the score by 18 points."),
    ("tip_blocked_dome_visible_far", "East Washington, about 2,700 ft, tip blocked",
     "A quarter of the dome group visible with the tip line blocked."),
    ("shoreline_land", "Olin Park shore, about 6,000 ft", "Mostly visible but small (about 1 square degree)."),
    ("shoreline_water", "On the lake surface, about 5,800 ft",
     "A water point, computed like land and tagged; shore buildings and trees can still hide part of the dome."),
    ("blocked", "West Washington, hidden", "Nothing of the dome group is visible: classed hidden, no score shown."),
    ("inside", "Eye inside the surveyed surface",
     "The eye height is inside something the survey recorded (a roof, tree or vehicle): not calculated."),
    ("unknown", "Unknown, East Washington", "The published tip line here depends on how gaps in the survey are "
     "filled, so the cell is drawn unknown. Its measurement is kept in the local store (0% under gaps filled) "
     "but not drawn."),
    ("unknown_square", "Unknown, near the Square", "Unknown in the same way; the stored measurement (29%, 0.2 "
     "square degrees) is not drawn."),
]


def link(lat, lon, model, pin, z=18):
    from urllib.parse import quote
    return f"index.html?model={model}&lat={lat}&lon={lon}&z={z}&pin={quote(pin)}"


def fmt(v, d=1):
    return "–" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:,.{d}f}"


def corridor_geojson(to):
    res = json.loads(PILOT.read_text())
    plan = json.loads(PLAN.read_text())
    kind = {"corridor": "road centre line", "offset": "beside the road (offset)", "bridge deck": "bridge deck",
            "under bridge (DEM ground)": "ground under a bridge"}
    feats, rows = [], []
    for r in res["observers"]:
        lon, lat = to.transform(r["x"], r["y"])
        plon, plat = to.transform(*r["planned_xy"])
        a = r.get("statue tip", {})
        b = r.get("upper dome (1140 ft, facing)", {})
        p = {"id": r["id"], "kind": kind[r["kind"]], "station_ft": round(r["station_ft"]),
             "offset_ft": r["offset_ft"], "moved_ft": r.get("moved_to_open_ground_ft"),
             "tip_terrain": a.get("terrain", r.get("status")), "tip_surface": a.get("surface", r.get("status")),
             "dome_terrain": b.get("terrain", r.get("status")), "dome_surface": b.get("surface", r.get("status")),
             "lat": round(lat, 6), "lon": round(lon, 6), "planned_lat": round(plat, 6), "planned_lon": round(plon, 6)}
        if isinstance(r["deck"], dict):
            p["deck_z_ft"] = r["deck"].get("deck_z_ft")
        feats.append({"type": "Feature", "properties": p, "geometry": {"type": "Point", "coordinates": [lon, lat]}})
        rows.append(p)
    return {"type": "FeatureCollection", "features": feats}, rows, res, plan


def strip_geojson(to):
    feats = []
    names = {1: "visible", 2: "blocked", 3: "unknown", 5: "eye inside"}
    for f in sorted(STRIP.glob("segment_*.npz")):
        with np.load(f) as z:
            x, y, s = z["x"], z["y"], z["surface"]
        lon, lat = to.transform(x, y)
        for k in (1, 2, 5):
            m = s == k
            feats.append({"type": "Feature", "properties": {"segment": f.stem, "surface": names[k], "n": int(m.sum())},
                          "geometry": {"type": "MultiPoint",
                                       "coordinates": [[round(a, 6), round(b, 6)] for a, b in zip(lon[m], lat[m])]}})
    return {"type": "FeatureCollection", "features": feats}


def legend_html(reg):
    out = []
    for lid in ("landmark-dome-fraction", "landmark-apparent-size", "landmark-score"):
        m = next(x for x in reg["models"] if x["id"] == lid)
        cs = reg["classSets"][m["classes"]]
        items = "".join(f'<li><span class="sw" style="background:{c["fill"]};opacity:{max(c["opacity"], .15)}"></span>'
                        f'{E(c["label"])}</li>' for c in cs.values())
        out.append(f'<h3>{E(m["title"])}</h3><p class="muted">{E(m["note"])}</p><p>{E(m["about"])}</p>'
                   f'<ul class="legend">{items}</ul><p class="muted">{E(m.get("legendNote", ""))}</p>')
    g = reg["groups"]["landmark-preview"]
    return (f'<p>Panel heading: <b>{E(g["title"])}</b><br><span class="muted">{E(g["note"])}</span></p>'
            + "".join(out)
            + "<h3>Limitations shown in the About section</h3><ul>"
            + "".join(f"<li>{E(t)}</li>" for t in next(x for x in reg["models"] if x["id"] == "landmark-score")["limitations"])
            + "</ul>")


def page(site, ex, cov, rows, pilot, plan, bench, reg, to):
    E_ = ex["examples"]
    sens = ex["sensitivity"]
    trs = []
    for key, title, what in EXAMPLES:
        if not E_.get(key):
            continue
        e = E_[key][0]
        sc = e.get("score") or {}
        status = {"measured": "measured", "blocked": "hidden", "not_in_view": "hidden by the Capitol",
                  "inside": "eye inside", "unknown": "unknown"}[e["status"]]
        drawn = e["status"] == "measured"
        links = " · ".join(f'<a href="{link(e["lat"], e["lon"], m, title)}">{n}</a>' for m, n in
                           (("landmark-dome-fraction", "share"), ("landmark-apparent-size", "size"),
                            ("landmark-score", "score")))
        trs.append(
            f"<tr><td><b>{E(title)}</b><br><span class='muted'>{E(what)}</span><br>{links}</td>"
            f"<td>{e['distance_ft']:,} ft<br>bearing {e['bearing_deg']}°</td>"
            f"<td>{E(status)}{' (water)' if e['water'] else ''}<br>tip: {E(e['tip'])}</td>"
            f"<td>{fmt(None if e['fraction'] is None else 100 * e['fraction'], 0)}%</td>"
            f"<td>{fmt(e['dome_vis_deg2'], 2)}<br><span class='muted'>of {fmt(e['dome_ref_deg2'], 2)}</span></td>"
            f"<td>{' / '.join(fmt(sc.get(k)) for k in ('0.25', '0.6', '0.85')) if drawn else '<span class=muted>not drawn</span>'}</td></tr>")
    # pending and outside examples
    from pyproj import Transformer
    t2 = Transformer.from_crs("EPSG:7599", "EPSG:4326", always_xy=True)
    plon, plat = t2.transform(820200.0, 482800.0)
    olon, olat = t2.transform(827500.0, 487500.0)
    trs.append(f"<tr><td><b>Pending</b><br><span class='muted'>Between the Square and State Street windows: inside the "
               f"analysis area, not calculated. Drawn as a pale wash, never as hidden.</span><br>"
               f"<a href='{link(round(plat, 6), round(plon, 6), 'landmark-score', 'pending', 16)}'>map</a></td>"
               "<td>~1,000 ft</td><td>pending</td><td>–</td><td>–</td><td>–</td></tr>")
    trs.append(f"<tr><td><b>Outside the analysis area</b><br><span class='muted'>North-east of the study area's "
               f"corner: no input data in this snapshot; the map's grey veil.</span><br>"
               f"<a href='{link(round(olat, 6), round(olon, 6), 'landmark-score', 'outside', 15)}'>map</a></td>"
               "<td>~8,000 ft</td><td>outside</td><td>–</td><td>–</td><td>–</td></tr>")
    tot = cov["totals"]
    bw = sens["by_window"]
    sens_rows = "".join(
        f"<tr><td>{E(k.replace('_', ' '))}</td><td>{v['measured']:,}</td><td>{v['median_dist_ft']:,.0f}</td>"
        f"<td>{100 * v['frac_p50']:.0f}%</td><td>{v['deg2_p50']:.2f}</td><td>{v['score_p50_0.60']:.0f}</td>"
        f"<td>{100 * v['bin_changes_0.25_vs_0.85'] / v['measured']:.0f}%</td></tr>" for k, v in bw.items())
    # pilot tables by kind
    kinds = ["road centre line", "beside the road (offset)", "bridge deck", "ground under a bridge"]
    pk = []
    for k in kinds:
        rr = [r for r in rows if r["kind"] == k]
        from collections import Counter
        c = Counter(r["tip_surface"] for r in rr)
        t = Counter(r["tip_terrain"] for r in rr)
        body = "".join(
            f"<tr><td>{E(r['id'])}</td><td>{r['station_ft']:,}</td><td>{r['offset_ft']:+.0f}</td>"
            f"<td><a href='https://www.openstreetmap.org/?mlat={r['planned_lat']}&mlon={r['planned_lon']}#map=18/{r['planned_lat']}/{r['planned_lon']}'>{r['planned_lat']}, {r['planned_lon']}</a></td>"
            f"<td>{r['lat']}, {r['lon']}</td><td>{fmt(r['moved_ft'], 0) if r['moved_ft'] else ('0' if r['moved_ft'] == 0 else '–')}</td>"
            f"<td>{E(r['tip_terrain'])}</td><td>{E(r['tip_surface'])}</td><td>{E(r['dome_surface'])}</td></tr>"
            for r in rr)
        pk.append(f"<details><summary><b>{E(k)}</b>: {len(rr)} points. Tip, terrain: "
                  + ", ".join(f"{n} {E(a)}" for a, n in sorted(t.items()))
                  + "; tip, surveyed surface: " + ", ".join(f"{n} {E(a)}" for a, n in sorted(c.items()))
                  + "</summary><div class='scroll'><table><tr><th>id</th><th>station ft</th><th>offset ft</th>"
                    "<th>planned (lat, lon)</th><th>used (lat, lon)</th><th>moved ft</th><th>tip terrain</th>"
                    "<th>tip surface</th><th>dome surface</th></tr>" + body + "</table></div></details>")
    open_pts = [r for r in rows if r["tip_surface"] == "visible"]
    bseg = bench["segments"]
    est = bench["full_strip_estimate"]
    mem = bench["memory"]
    seg_rows = "".join(
        f"<tr><td>{s['segment_ft'][0]:,.0f}–{s['segment_ft'][1]:,.0f}</td><td>{s['observers']:,}</td>"
        f"<td>{s['tiles_preloaded']['tiles']} ({s['tile_load_seconds']:.1f} s)</td>"
        f"<td>{s['serial_sample']['ms_per_observer']:.1f}</td><td>{s['parallel']['seconds']:.1f}</td>"
        f"<td>{s['surface'].get('visible', 0):,} / {s['surface'].get('blocked', 0):,} / "
        f"{s['surface'].get('eye inside the surveyed surface', 0):,}</td>"
        f"<td>{max(s['surface_open_runs_ft'] or [0]):.0f}</td><td>{s['pilot_agree']}/{s['pilot_observers_in_segment']}</td></tr>"
        for s in bseg)
    css = """
body{font:16px/1.45 system-ui,sans-serif;margin:0;color:#222;background:#fafafa}
main{max-width:820px;margin:0 auto;padding:12px 14px 60px}
h1{font-size:1.35rem;margin:.3em 0} h2{font-size:1.12rem;margin:1.6em 0 .4em;border-top:1px solid #ddd;padding-top:.8em}
h3{font-size:1rem;margin:1em 0 .3em}
.banner{background:#fff4d6;border:1px solid #e0c27a;padding:8px 10px;border-radius:6px}
.muted{color:#666;font-size:.88em} code,.f{font-family:ui-monospace,monospace;font-size:.92em;background:#eee;padding:1px 4px;border-radius:3px}
table{border-collapse:collapse;font-size:.85rem;width:100%} td,th{border-bottom:1px solid #e3e3e3;padding:5px 4px;vertical-align:top;text-align:left}
.scroll{overflow-x:auto} .legend{list-style:none;padding:0} .legend li{display:flex;gap:8px;align-items:center;margin:3px 0}
.sw{display:inline-block;width:24px;height:15px;border:1px solid #0005;border-radius:3px;flex:none}
#cmap{height:360px;border:1px solid #ccc;border-radius:6px} .btn{display:inline-block;background:#234;color:#fff;padding:8px 12px;border-radius:6px;text-decoration:none;margin:4px 6px 4px 0}
details{margin:6px 0} summary{cursor:pointer}
"""
    reg_s = json.dumps
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Review: experimental landmark preview (local)</title>
<link rel="stylesheet" href="vendor/leaflet-1.9.4/leaflet.css"><style>{css}</style></head><body><main>
<h1>Review copy: experimental landmark preview</h1>
<p class="banner"><b>Local review only: not published.</b> This is the staged snapshot 2 (candidate
<span class="f">{E(site['sha'][:8])}…{E(site['sha'][-4:])}</span>) served from the laptop. The atlas is unchanged
and stays the default view. Nothing on this page is a field observation, and no point is a recommended or
safe place to stand or stop.</p>
<p><a class="btn" href="index.html">Open the staged map (atlas)</a><a class="btn" href="index.html?model=landmark-dome-fraction&lat=43.0745&lon=-89.3895&z=15">Share visible</a><a class="btn" href="index.html?model=landmark-apparent-size&lat=43.0745&lon=-89.3895&z=15">Apparent size</a><a class="btn" href="index.html?model=landmark-score&lat=43.0745&lon=-89.3895&z=15">Score</a></p>
<p class="muted">On the map, the experimental layers are in their own dashed box below the atlas toggles. Tick
"Points on the lake surface (tag)" under overlays to see the water tag.</p>

<h2>1. The score in plain language</h2>
<p>For every 6 ft point in the calculated windows, the model asks: <b>looking from 5.25 ft above the ground,
how much of the Capitol's dome group can you see?</b> The dome group is the statue, lantern, dome and drum
(the columned base of the dome). It measures two things, and the score combines them:</p>
<ul>
<li><b>Share visible</b> (0–100%). First the model draws the dome group's outline as it would look with only
the bare ground and the Capitol itself present (the Capitol's own wings can hide it). Then it measures how
much of that outline the 2024 surveyed surface (buildings, trees, vehicles, everything the survey recorded)
leaves uncovered. The answer is the visible solid angle divided by the outline's solid angle.</li>
<li><b>Apparent size</b> (square degrees): the visible part's solid angle, i.e. how much of your field of
view it fills. The full Moon is about 0.2 square degrees. From 450 ft the whole group is about 160 square
degrees; from 6,000 ft about 1.2.</li>
</ul>
<p><b>Exact formula.</b> <span class="f">score = 100 × (w × share + (1 − w) × (1 − e<sup>−size / 5</sup>))</span>, with share
as a fraction 0–1, size in square degrees, and <b>w = 0.60</b>.</p>
<ul>
<li><b>Scale:</b> 0 to 100. Both terms run from 0 to 1, so the score is 100 only when the whole group is
visible <i>and</i> it is large.</li>
<li><b>What 0.60 applies to:</b> the share visible. The remaining 0.40 applies to the size term
<span class="f">1 − e<sup>−size/5</sup></span>, which is 0.18 at 1 square degree, 0.63 at 5, 0.86 at 10 and 0.98
at 20. Near the Capitol the size term is nearly always full.</li>
<li><b>Why 0.60:</b> it is the middle of the three weights (0.25, 0.60, 0.85) the review asked for, chosen to
lean slightly toward "how much is unobstructed" over "how big". It is a working choice. <b>It has not been
calibrated against any observation, photograph or preference</b>, and neither has the 5 square degree scale.</li>
<li><b>Inputs:</b> per-part solid angles from the landmark renderer (2 ft step at the dome), the 2024 USGS 3DEP
LiDAR surface (Slice 2, "gaps filled"), the bare-earth DEM, the Capitol outline from OpenStreetMap, the
statue-tip target 1208.46 ft, and Earth curvature and refraction (0.857). Raw per-part values for all eight part
groups are kept locally for every point; the score can be recomputed with another weight without re-rendering.</li>
</ul>

<h2>2. What it does and does not measure</h2>
<ul>
<li><b>It measures visible geometry only:</b> how much of a fixed 3-D outline is not covered by the surveyed
surface, and how large that uncovered part is.</li>
<li><b>It does not claim recognisability.</b> Contrast with the sky or background, lighting, haze, distance
blur, and which part shows (a sliver of drum versus the statue) are not modelled.</li>
<li><b>It does not claim aesthetic quality.</b> A high score is not a "good view", and nothing about the
foreground, framing or setting is assessed.</li>
<li><b>Leaf-off solid columns.</b> Every 1.5 ft cell is treated as a solid column from the ground up to the
highest point the April 2024 aircraft survey recorded. The trees were bare at the time, but each tree is still a
solid block from its highest twig to the ground. In summer, leaves can hide more; in winter you may see through
branches that the model treats as solid. Vehicles present during the survey are included, and a bridge, canopy
or tree crown blocks everything beneath it. Where the survey has no return, the gap is filled from the highest
neighbouring return ("gaps filled"). Removing vegetation-like columns entirely (a bracket, not a vegetation
model) changes many places from hidden to visible: in the West Washington window only 10% of the top tenth
stays the same.</li>
</ul>

<h2>3. Examples</h2>
<p class="muted">Distances are from the dome's axis. Scores are shown at w = 0.25 / 0.60 / 0.85; only "measured"
points are drawn with a score. Links open the staged map at the point (dashed ring).</p>
<div class="scroll"><table><tr><th>Point</th><th>Where</th><th>Class</th><th>Share</th><th>Size, sq deg</th><th>Score</th></tr>
{''.join(trs)}</table></div>

<h2>4. Sensitivity to the weight</h2>
<ul>
<li><b>Order within a window barely changes</b>: rank correlation between w = 0.25 and 0.85 is 0.92–0.995 for
visible points.</li>
<li><b>Absolute scores and colours do change.</b> Of {sens['measured']:,} measured points,
{sens['bin_changes_0.60_vs_0.25']:,} ({100 * sens['bin_changes_0.60_vs_0.25'] / sens['measured']:.0f}%) change colour band between
0.25 and 0.60, and {sens['bin_changes_0.60_vs_0.85']:,} ({100 * sens['bin_changes_0.60_vs_0.85'] / sens['measured']:.0f}%) between 0.60 and 0.85.
The median point moves {sens['median_abs_change_0.25_to_0.85']:.0f} points between 0.25 and 0.85 (largest {sens['max_abs_change_0.25_to_0.85']:.0f}).</li>
<li>The direction depends on distance. Near the Capitol, where the size term is full, a higher weight
<i>lowers</i> partly hidden points. Far away, where the size term is small, a higher weight <i>raises</i> them.</li>
<li>{100 * sens['share_score_100_at_0.60']:.0f}% of measured points score 100 at every weight, all close to the Capitol:
the score cannot rank them.</li>
</ul>
<div class="scroll"><table><tr><th>Window</th><th>Measured</th><th>Median distance, ft</th><th>Median share</th><th>Median size</th><th>Median score (0.60)</th><th>Change band 0.25→0.85</th></tr>{sens_rows}</table></div>
<p>The vegetation bracket matters more than the weight (rank_review.md, window_scores.md).</p>

<h2>5. Pending, hidden, unknown and outside</h2>
<p>Snapshot 2 has calculated {tot['blocks_covered']:,} of {cov['analysis_area']['blocks']:,} 6 ft points
({100 * tot['blocks_covered'] / cov['analysis_area']['blocks']:.1f}%) of the analysis area. The classes are:</p>
<ul>
<li><b>Pending</b> (pale wash): inside the analysis area, not calculated yet. Not a result.
{tot['blocks_pending']:,} points.</li>
<li><b>Hidden</b> (purple): calculated, and under 1% of the dome group's outline (or fewer than 3 sample rays)
is visible. {tot['by_status']['blocked']:,} points.</li>
<li><b>Hidden by the Capitol</b> (dark plum): even with nothing else present, the Capitol's own wings and body
hide the whole dome group. {tot['by_status']['not_in_view']:,} points.</li>
<li><b>Eye inside</b> (teal): eye height is inside a surveyed object or the Capitol outline; not calculated.
{tot['by_status']['inside']:,} points.</li>
<li><b>Unknown</b> (stone): the published map's line to the statue tip differs between the two survey-gap
assumptions, so the answer depends on what the survey missed. {tot['by_status']['unknown']:,} points. The
measurement is kept locally but not drawn.</li>
<li><b>Outside the analysis area</b> (grey veil): beyond the 2024 data this map uses.</li>
</ul>
<p>Water points ({tot['water_blocks_measured']:,}) are calculated like land, at the lake's level, and tagged by an
outline overlay.</p>

<h2>6. Proposed legend and wording for a public preview</h2>
{legend_html(reg)}

<h2>7. US 151 corridor pilot: the points actually tested</h2>
<p>This is a model test at {len(rows)} points, scoped to those points, the April 2024 survey and the stated
assumptions. Complete elevation and surface data along every line shows that the inputs were present, <b>not</b>
that every real obstruction is represented correctly. Vehicles, signs and trees at the survey moment, leaves,
and changes since 2024 all differ from any visit. Road and bridge points are model sample locations on or
over traffic lanes: <b>they are not recommended, accessible or safe places to stop or stand.</b></p>
<ul>
<li><b>Planned locations.</b> Stations every 1,000 ft of distance from the dome along the OpenStreetMap US 151
centre lines, 3,000–64,000 ft ({len(plan['stations'])} stations). Each station has points on the road and 500
and 1,000 ft to either side. Each of the {len(plan['bridges'])} ways tagged as bridges has a deck point and a
point on the ground beneath it.</li>
<li><b>Snapped locations.</b> A point that fell inside a roof, tree or vehicle in the survey was moved to the
nearest cell within 60 ft that is not (the table gives both positions). Deck points stand 5.25 ft above the
median LiDAR bridge-deck return within 6 ft.</li>
<li><b>Open in the surveyed surface (statue tip):</b> {len(open_pts)} points:
{', '.join(E(r['id']) + ' (' + E(r['kind']) + ')' for r in open_pts)}. Every one has hidden neighbours, mostly
hidden by something within 350 ft.</li>
</ul>
<div id="cmap"></div>
<p class="muted">Circles: pilot points (colour: tip line in the surveyed surface; green open, purple hidden,
teal eye inside). Grey lines join planned and used positions where a point moved. Small dots: the strip benchmark
segments (section 8). OpenStreetMap basemap.</p>
{''.join(pk)}

<h2>8. East Washington strip: benchmark only</h2>
<p>Two representative 600 ft segments of a 6 ft lattice strip within 100 ft of the US 151 centre lines.
Each point gets the statue-tip line in terrain and in both survey-gap scenarios, using the pilot's code.
Twelve workers, local, existing data only.</p>
<div class="scroll"><table><tr><th>Segment, ft from dome</th><th>Points</th><th>Tiles (load)</th><th>ms / point, 1 process</th><th>Wall s, 12 workers</th><th>Open / hidden / inside</th><th>Longest open run, ft</th><th>Pilot points agree</th></tr>{seg_rows}</table></div>
<ul>
<li><b>Total peak memory</b>, all processes including workers: {mem['peak_total_pss_bytes'] / 2**30:.2f} GiB
(proportional set size, shared tile pages counted once); container peak including file cache
{mem['cgroup_memory_peak_bytes'] / 2**30:.2f} GiB.</li>
<li><b>Expected cost of the full strip</b>, 4,000–31,000 ft: {est['observers']:,} points;
about {est['cpu_seconds_lines'] / 60:.0f} CPU-minutes for the lines, which is
about {est['wall_seconds_at_workers'] / 60:.0f} minutes of wall time with 12 workers plus about a minute of setup
and tile loading. It needs {est['tiles_needed']} tiles (about {est['tile_memory_bytes_estimate'] / 2**30:.1f} GiB
held in memory), so peak memory is about 1.5 GiB. Adding the upper-dome target roughly doubles the line time.</li>
<li><b>What the segments already show:</b> open points are scattered single cells or runs of 6–30 ft along the
road, between local obstructions (most within 150 ft). The full strip would map these fragments rather than
find broad open stretches.</li>
</ul>
<h3>How the full strip would be reviewed</h3>
<ol>
<li>Exact checks: pilot points inside the strip, re-run through the strip code, must give the pilot's answers
(10 of 10 here). A one-process sample must equal the parallel result. Points inside the study area must
equal the published solid-column layer.</li>
<li>Summaries: open, hidden, inside and unknown counts per 1,000 ft; open-run lengths along the corridor; the
distance to the nearest blocker; how much depends on the gap scenario.</li>
<li>A local map overlay (like section 7) for checking open runs against aerial imagery for vehicles or trees
present in April 2024.</li>
<li>Local only. Nothing is added to a snapshot until you decide what it adds; points on lanes would not be
presented as places to stop.</li>
</ol>
<p class="muted">Generated from local files: {E(', '.join(site['sources']))}.</p>
</main>
<script src="vendor/leaflet-1.9.4/leaflet.js"></script>
<script>
const map = L.map("cmap", {{ preferCanvas: true }}).setView([43.11, -89.33], 11);
L.tileLayer("https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png", {{ maxZoom: 19,
  attribution: "© OpenStreetMap contributors" }}).addTo(map);
const col = (s) => s === "visible" ? "#1a9850" : s && s.startsWith("eye inside") ? "#01665e" : "#542788";
Promise.all([fetch("review-corridor-points.geojson").then((r) => r.json()),
             fetch("review-strip-segments.geojson").then((r) => r.json())]).then(([pts, strip]) => {{
  L.geoJSON(strip, {{ pointToLayer: (f, ll) => L.circleMarker(ll, {{ radius: 1.5, stroke: false,
    fillColor: col(f.properties.surface === "eye inside" ? "eye inside" : f.properties.surface), fillOpacity: .8 }}) }}).addTo(map);
  for (const f of pts.features) {{
    const p = f.properties;
    if (p.moved_ft) L.polyline([[p.planned_lat, p.planned_lon], [p.lat, p.lon]], {{ color: "#777", weight: 2 }}).addTo(map);
  }}
  L.geoJSON(pts, {{ pointToLayer: (f, ll) => L.circleMarker(ll, {{ radius: f.properties.kind === "road centre line" ? 6 : 4,
      color: "#222", weight: f.properties.kind.startsWith("bridge") ? 2.5 : 1, dashArray: f.properties.kind.startsWith("beside") ? "2 2" : null,
      fillColor: col(f.properties.tip_surface), fillOpacity: .9 }}),
    onEachFeature: (f, l) => {{ const p = f.properties; l.bindPopup(`<b>${{p.id}}</b> (${{p.kind}})<br>station ${{p.station_ft}} ft, offset ${{p.offset_ft}} ft`
      + (p.moved_ft ? `<br>moved ${{p.moved_ft.toFixed(0)}} ft to open ground` : "")
      + `<br>tip: terrain ${{p.tip_terrain}}, surface ${{p.tip_surface}}<br>upper dome: surface ${{p.dome_surface}}`
      + `<br><i>Model test point, not a recommended or safe place to stop.</i>`); }} }}).addTo(map);
}});
</script></body></html>
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--site", type=Path, required=True)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    from pyproj import Transformer
    to = Transformer.from_crs("EPSG:7599", "EPSG:4326", always_xy=True)
    if a.out.exists():
        shutil.rmtree(a.out)
    shutil.copytree(a.site, a.out)
    ex = json.loads((REVIEW / "score_examples.json").read_text())
    cov = json.loads((a.site / "data/landmark-coverage.json").read_text())
    reg = json.loads((a.site / "layers.json").read_text())
    gj, rows, pilot, plan = corridor_geojson(to)
    (a.out / "review-corridor-points.geojson").write_text(json.dumps(gj))
    (a.out / "review-strip-segments.geojson").write_text(json.dumps(strip_geojson(to)))
    bench = json.loads((STRIP / "benchmark.json").read_text())
    site = {"sha": a.sha, "sources": ["score_examples.json", "landmark-coverage.json", "corridor_us151/results.json",
                                      "corridor_strip/benchmark.json"]}
    (a.out / "review.html").write_text(page(site, ex, cov, rows, pilot, plan, bench, reg, to))
    import csv
    with open(a.out / "review-corridor-points.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) + ["deck_z_ft"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"review copy at {a.out}")


if __name__ == "__main__":
    main()
