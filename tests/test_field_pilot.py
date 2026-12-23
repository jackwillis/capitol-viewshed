"""Field pilot (#5): selection, block split, access review, blinding, sealing and scoring,
on synthetic inputs only (no field observations exist)."""

import math

import numpy as np
import pytest

import field_pilot as F

V, B, U, I = F.VISIBLE, F.BLOCKED, F.UNKNOWN, F.INSIDE


def cls(**kw):
    c = {k: V for k in F.SCEN}
    c.update(kw)
    return c


# --- strata ----------------------------------------------------------------------------------

@pytest.mark.parametrize("c, cat, base, want", [
    (cls(), 0, np.nan, "agree_visible"),
    (cls(S0=B, S2=V, S2s=V), 0, np.nan, "crown_open"),
    (cls(S0=B, S2=V, S2s=B), 0, np.nan, "crown_open_fragile"),
    (cls(S0=B, S2=B, S2s=B, S1=V), 0, np.nan, "through_crown"),
    (cls(S0=B, S2=B, S2s=B, S1=B, H=V), 0, np.nan, "hard_unmapped"),
    (cls(S0=B, S2=B, S2s=B, S1=B, H=B), 0, np.nan, "agree_blocked"),
    (cls(S0=I, S2=B, S2s=B), F.C_VEG_SUP, 20.0, "under_crown"),
    (cls(S0=I, S2=B, S2s=B), F.C_VEG_SUP, 5.0, None),       # crown base too low: not "under" a crown
    (cls(S0=I), 2, 20.0, None),                               # inside a building footprint
    (cls(S0=B, S2=U), 0, np.nan, None),                       # unknown kept out
    (cls(S0=V, H=B), 0, np.nan, None),                        # disagreement among visibles: not "agree"
])
def test_canopy_stratum(c, cat, base, want):
    assert F.canopy_stratum(c, cat, base) == want


def test_landmark_stratum_and_words():
    assert F.landmark_stratum("visible", "clear") == "tip_visible_dome_clear"
    assert F.landmark_stratum("visible", "partly visible") == "tip_visible_dome_partial"
    assert F.landmark_stratum("blocked", "partly visible") == "tip_blocked_dome_part"
    assert F.landmark_stratum("blocked", "not in view") == "dome_not_in_view"
    assert F.landmark_stratum("blocked", "hidden") == "tip_blocked_dome_hidden"
    assert F.landmark_stratum("eye inside", "hidden") is None
    assert F.dome_word_from_share(0.95, False) == "clear"
    assert F.dome_word_from_share(0.5, False) == "partly visible"
    assert F.dome_word_from_share(0.005, False) == "hidden"
    assert F.dome_word_from_share(float("nan"), True) == "not in view"


def test_local_consistency():
    g = np.full((9, 9), -1)
    g[:, :5] = 1
    g[:, 5:] = 2
    r, c = np.array([4, 4]), np.array([0, 4])
    s = F.local_consistency(g, r, c, 1)
    assert s[0] == 1.0 and s[1] == pytest.approx(4 / 5)


# --- selection and split -----------------------------------------------------------------------

def grid_cands(n=200, seed=1):
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        out.append({"x": float(rng.uniform(0, 3000)), "y": float(rng.uniform(0, 300)),
                    "stratum": ["a", "b", "c"][i % 3], "block": f"K{int(i % 10)}"})
    return out


def test_select_reproducible_spacing_and_block_cap():
    cands = grid_cands()
    q = {"a": 2, "b": 2, "c": 3}
    s1 = F.select(cands, q, np.random.default_rng([F.SEED, 0]), 200.0, block_cap=2)
    s2 = F.select(cands, q, np.random.default_rng([F.SEED, 0]), 200.0, block_cap=2)
    assert [(c["x"], c["y"]) for c in s1] == [(c["x"], c["y"]) for c in s2]
    assert [c["stratum"] for c in s1].count("c") == 3
    for i, a in enumerate(s1):
        for b in s1[i + 1:]:
            assert math.hypot(a["x"] - b["x"], a["y"] - b["y"]) >= 100.0
    blocks = [c["block"] for c in s1]
    assert max(blocks.count(b) for b in blocks) <= 2


def test_select_reports_unfilled_quota():
    cands = [{"x": 0.0, "y": 0.0, "stratum": "a", "block": "K"}, {"x": 10.0, "y": 0.0, "stratum": "a", "block": "K"}]
    s = F.select(cands, {"a": 2}, np.random.default_rng(0), 200.0)
    assert len(s) == 1                     # the second is within 100 ft: not taken


def sites_for_split():
    out = []
    for k in range(12):
        out.append({"id": f"S{k}", "block": f"B{k // 2}", "stratum": ["p", "q", "r"][k % 3],
                    "corridor": ["c1", "c2"][k // 6]})
    return out


def test_split_whole_blocks_deterministic_and_order_free():
    s = sites_for_split()
    a = F.split_blocks(s)
    b = F.split_blocks(list(reversed(s)))
    assert a == b == F.split_blocks(s)
    assert set(a.values()) == {"development", "held-out"}
    side = [a[x["block"]] for x in s]
    assert abs(side.count("development") - side.count("held-out")) <= 2
    # every site of a block is on the block's side (by construction: one value per block)
    assert len(a) == len({x["block"] for x in s})


def test_split_changes_with_seed_only_through_the_search():
    s = sites_for_split()
    for seed in (1, 2, 3):
        a = F.split_blocks(s, seed=seed)
        side = [a[x["block"]] for x in s]
        assert abs(side.count("development") - side.count("held-out")) <= 2


# --- blocks ------------------------------------------------------------------------------------

def test_blocks():
    bounds = [(400.0, "A Street"), (760.0, "B Street"), (1090.0, "C Street")]
    assert F.corridor_block(300, bounds, "EW")[0] == "EW-00"
    assert F.corridor_block(800, bounds, "EW") == ("EW-02", "B St to C St")
    assert F.corridor_block(2000, bounds, "EW")[1] == "C St to (end)"
    ax, ay = F.AXIS
    assert F.square_block(ax, ay + 300)[0] == "SQ-N"
    assert F.square_block(ax + 300, ay + 100)[0] == "SQ-E"
    assert F.square_block(ax - 10, ay - 300)[0] == "SQ-S"
    assert F.square_block(ax - 300, ay + 250)[0] == "SQ-W"


# --- access review -------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def synth_osm():
    """A primary road along y = Y0 (half-width 3 lanes -> 18.5 ft), a sidewalk 30 ft north,
    a crossing at x = X0 + 200, a driveway at x = X0 + 400, a building north of the sidewalk
    at x 600-700, and a construction area at x 900-1000."""
    from pyproj import Transformer
    inv = Transformer.from_crs(7599, 4326, always_xy=True).transform
    X0, Y0 = 821000.0, 484000.0

    def way(i, pts, tags):
        geo = [dict(zip(("lon", "lat"), inv(x, y))) for x, y in pts]
        return {"type": "way", "id": i, "tags": tags, "geometry": geo}
    els = [
        way(1, [(X0, Y0), (X0 + 1200, Y0)], {"highway": "primary", "lanes": "3", "name": "Test Avenue"}),
        way(2, [(X0, Y0 + 30), (X0 + 1200, Y0 + 30)], {"highway": "footway", "footway": "sidewalk"}),
        way(3, [(X0 + 200, Y0 - 30), (X0 + 200, Y0 + 30)], {"highway": "footway", "footway": "crossing"}),
        way(4, [(X0 + 400, Y0), (X0 + 400, Y0 + 80)], {"highway": "service"}),
        way(6, [(X0 + 900, Y0 + 35), (X0 + 1000, Y0 + 35), (X0 + 1000, Y0 + 90), (X0 + 900, Y0 + 90), (X0 + 900, Y0 + 35)],
            {"landuse": "construction"}),
        way(7, [(X0 + 1100, Y0 - 200), (X0 + 1100, Y0 + 200)], {"highway": "residential", "name": "Cross Street"}),
        # a dual carriageway with a median path between its two halves, south of the main road
        way(8, [(X0, Y0 - 300), (X0 + 600, Y0 - 300)], {"highway": "primary", "lanes": "2", "name": "Twin Avenue"}),
        way(9, [(X0, Y0 - 360), (X0 + 600, Y0 - 360)], {"highway": "primary", "lanes": "2", "name": "Twin Avenue"}),
        way(10, [(X0, Y0 - 330), (X0 + 600, Y0 - 330)], {"highway": "footway"}),
    ]
    bld = [way(5, [(X0 + 600, Y0 + 31), (X0 + 700, Y0 + 31), (X0 + 700, Y0 + 80), (X0 + 600, Y0 + 80),
                   (X0 + 600, Y0 + 31)], {"building": "yes", "addr:housenumber": "12", "addr:street": "Test Avenue"})]
    return F.OSM(elements=els, buildings=bld), X0, Y0


def test_access_review(synth_osm):
    osm, X0, Y0 = synth_osm
    ok = F.access_review(X0 + 100, Y0 + 30, osm)
    assert ok["ok"], ok
    assert any("sidewalk" in b for b in ok["basis"])
    assert not F.access_review(X0 + 100, Y0 + 10, osm)["ok"]          # in the carriageway / off the walkway
    assert not F.access_review(X0 + 100, Y0 + 40, osm)["ok"]          # 10 ft off the walkway
    r = F.access_review(X0 + 202, Y0 + 30, osm)
    assert not r["ok"] and any("crosswalk" in e for e in r["exclusions"])
    r = F.access_review(X0 + 403, Y0 + 30, osm)
    assert not r["ok"] and any("driveway" in e for e in r["exclusions"])
    r = F.access_review(X0 + 415, Y0 + 30, osm)
    assert r["ok"] and any("driveway" in f for f in r["flags"])       # flagged, kept
    r = F.access_review(X0 + 650, Y0 + 30, osm)
    assert not r["ok"] and any("building" in e for e in r["exclusions"])
    r = F.access_review(X0 + 950, Y0 + 30, osm)
    assert not r["ok"] and any("construction" in e for e in r["exclusions"])
    r = F.access_review(X0 + 1050, Y0 + 30, osm)
    assert any("construction" in f for f in r["flags"])
    r = F.access_review(X0 + 300, Y0 - 330, osm)                      # median path of the dual carriageway
    assert not r["ok"] and any("median" in e for e in r["exclusions"])


def test_location_text(synth_osm):
    osm, X0, Y0 = synth_osm
    t = F.location_text(X0 + 1050, Y0 + 30, osm)
    assert t["intersection"].startswith("Test Ave at Cross St")
    t = F.location_text(X0 + 650, Y0 + 25, osm)
    assert "12 Test Ave" in t["address"]


# --- blinding and sealing ------------------------------------------------------------------------

def fake_site(i, split):
    return {"id": f"EW{i:02d}", "order": i, "corridor_name": "East Washington Ave", "lat": 43.07, "lon": -89.38,
            "location": {"intersection": "E Washington Ave at N Blair St, 50 ft NE", "address": None},
            "side": "NW side", "true_bearing_deg": 225.0, "distance_ft": 1500, "elev_angle_tip_deg": 3.1,
            "access_flags": [], "access_basis": ["on OSM way 1 (sidewalk), 0.5 ft"], "split": split,
            "stratum": "crown_open_fragile", "canopy": {"S0": "blocked", "S2": "visible"},
            "landmark": {"gaps filled": {"statue": "clear"}}}


def test_sheet_is_blind():
    sites = [F.blind(fake_site(i, "held-out" if i % 2 else "development")) for i in range(1, 5)]
    for s in sites:
        assert set(s) == set(F.BLIND_KEYS)
    page = F.field_sheet_html(sites, b"png", {"east_washington": b"png"}, "2026-12-23")
    for word in ("crown_open", "S2s", "held-out", "development", "stratum", "agree_", "sealed"):
        assert word not in page
    with pytest.raises(AssertionError):
        F.field_sheet_html([fake_site(1, "held-out")], b"png", {"east_washington": b"png"}, "x")


def test_seal_hash_is_canonical():
    a = {"sites": {"A": {"x": 1.0, "y": 2.0}}, "model": {"seed": 1}}
    b = {"model": {"seed": 1}, "sites": {"A": {"y": 2.0, "x": 1.0}}}
    assert F.sha256_bytes(F.canonical(a)) == F.sha256_bytes(F.canonical(b))
    assert F.sha256_bytes(F.canonical(a)) != F.sha256_bytes(F.canonical({**a, "x": 1}))


# --- scoring (synthetic observations exercise the format before any visit) -----------------------

def pred(tip_s0, tip_s2, words, nb=None, stratum="s"):
    can = {k: "visible" for k in F.SCEN}
    can["S0"], can["S2"] = tip_s0, tip_s2
    return {"stratum": stratum, "canopy": can, "landmark": {"gaps filled": words},
            "neighbourhood_visible_share_6ft": nb}


def test_score_synthetic():
    words = {"statue": "clear", "lantern": "partly visible", "dome, upper half": "hidden",
             "dome, lower half": "not in view", "drum and colonnade": "hidden", "wings and body": "clear"}
    preds = {"A": pred("blocked", "visible", words, nb={k: 0.2 for k in F.SCEN}),
             "B": pred("visible", "visible", words), "C": pred("blocked", "blocked", words),
             "D": pred("visible", "visible", words), "E": pred("eye inside", "blocked", words)}
    obs = [
        {"id": "A", "statue": "visible", "lantern": "partly visible", "dome_upper": "not visible",
         "dome_lower": "not visible", "drum": "visible", "wings": "cannot tell", "statue_sweep": "yes"},
        {"id": "B", "statue": "not visible", "lantern": "not visible"},
        {"id": "C", "statue": "cannot tell"},
        {"id": "D", "statue": "visible", "moved_ft": "45"},                 # moved too far: excluded
        {"id": "E", "statue": "not visible", "access_as_observed": "ok"},
        {"id": "Z", "statue": "visible"},                                    # not a planned site
    ]
    r = F.score(obs, preds)
    assert r["sites"] == 4 and r["excluded"][0]["id"] == "D"
    s0, s2 = r["tip"]["S0"], r["tip"]["S2"]
    assert (s0["fn"], s0["fp"], s0["tn"], s0["tp"]) == (1, 1, 0, 0)      # A missed view, B false visible
    assert s0["obs_cannot_tell"] == 1 and s0["model_unknown_or_inside"] == 1
    assert (s2["tp"], s2["fp"], s2["tn"]) == (1, 1, 1)                   # A hit, B false, E blocked & not seen
    assert s2["n"] == 3 and s2["agree"] == 2 and s2["agree_interval95"][0] < 2 / 3 < s2["agree_interval95"][1]
    p = r["parts"]
    assert p["statue"]["n"] == 3 and p["statue"]["agree_seen"] == 1       # A agrees; B, E (clear) disagree
    assert p["drum"]["pairs"] == {"hidden -> visible": 1}
    assert p["dome_lower"]["agree_exact"] == 1                            # not in view -> not visible
    assert p["wings"]["obs_cannot_tell"] >= 1
    assert r["sweep"]["S0"]["tp"] == 1


def test_wilson():
    lo, hi = F.wilson(5, 10)
    assert lo < 0.5 < hi and F.wilson(0, 0) is None
