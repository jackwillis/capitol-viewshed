"""Exercise the public build boundary with tiny, invented payloads."""

from copy import deepcopy
from io import BytesIO
import hashlib
import json
from zipfile import ZipFile

import pytest

import release_bundle as release


def encode(value):
    return json.dumps(value).encode()


def viewer(tmp_path, profile):
    web = tmp_path / "web"
    for name in release.build_site.STATIC:
        p = web / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if name == "vendor":
            p.mkdir()
        elif name != "layers.json":
            p.write_text("")
    reg = {"models": [], "overlays": [{"id": "analysis-area", "status": "available",
                                     "data": "data/analysis-area.geojson"}],
           "classSets": {"model": {"unknown": {"fill": "#335577"}}}}
    for lid in release.PROFILES[profile]:
        layer = {"id": lid, "status": "available", "classes": "model", "meta": f"data/{lid}.meta.json"}
        if lid == "terrain-only":
            layer["data"] = "data/terrain-only.geojson"
        else:
            layer["tiles"] = "data/tiles/" + lid + "/{z}/{x}/{y}.png"
        reg["models"].append(layer)
    for oid in release.EXTRA_OVERLAYS.get(profile, ()):
        o = {"id": oid, "status": "available", "data": release.EXTRA_FILES[profile][1]}
        if oid in release.EXTRA_TILES.get(profile, ()):
            o.update(data=f"data/{oid}-coverage.geojson", meta=f"data/{oid}.meta.json", classes="model",
                     tiles="data/tiles/" + oid + "/{z}/{x}/{y}.png")
        reg["overlays"].append(o)
    if profile in release.ATLAS_PROFILES:
        terrain, surface, joint = release.PROFILES[profile][:3]
        reg["selection"] = {"terrain": terrain, "surface": {"exact": surface, "gdal": "other"},
                            "both": {"exact": joint, "gdal": "other-joint"},
                            "default": {"terrain": True, "surface": True, "engine": "gdal"}}
    (web / "layers.json").write_bytes(encode(reg))
    return web, reg


def payload(profile):
    assets = {"DATA-NOTICE.txt": b"test notice", "data/analysis-area.geojson": b"{}"}
    for name in release.EXTRA_FILES.get(profile, ()):
        assets[name] = encode({"synthetic": False, "research_only": True})
    for oid in release.EXTRA_TILES.get(profile, ()):
        for z in release.ZOOMS:
            assets[f"data/tiles/{oid}/{z}/1/1.png"] = b"test tile"
    for lid in release.PROFILES[profile]:
        assets[f"data/{lid}.meta.json"] = encode({"synthetic": False})
        if lid == "terrain-only":
            assets["data/terrain-only.geojson"] = b"{}"
        else:
            for z in release.ZOOMS:
                assets[f"data/tiles/{lid}/{z}/1/1.png"] = b"test tile"
    return assets


def archive(tmp_path, profile, assets, registry, extra=(), mutate=None):
    man = {"schema": 1, "synthetic": False, "profile": profile,
           "legends": {m["id"]: registry["classSets"][m["classes"]]
                       for m in registry["models"] + registry["overlays"] if m.get("classes")},
           "files": {p: {"bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()} for p, b in assets.items()}}
    zipped = tmp_path / release.ASSET
    actual = dict(assets)
    if mutate:
        mutate(actual)
    with ZipFile(zipped, "w") as zf:
        zf.writestr("manifest.json", encode(man))
        for p, b in [*actual.items(), *extra]:
            zf.writestr(p, b)
    return zipped


@pytest.mark.parametrize("profile", release.PROFILES)
def test_build_preserves_profile_and_only_inventoried_data(tmp_path, profile):
    web, registry = viewer(tmp_path, profile)
    assets = payload(profile)
    zipped = archive(tmp_path, profile, assets, registry)
    # Scratch overlays and analysis artifacts never get copied by the build.
    (web / "data").mkdir()
    (web / "data/private.laz").write_bytes(b"unapproved")
    site = tmp_path / "site"
    release.build(zipped, release.sha256(zipped), site, web)
    assert {f.relative_to(site).as_posix() for f in (site / "data").rglob("*") if f.is_file()} == {
        f for f in assets if f.startswith("data/")
    }
    out_reg = json.loads((site / "layers.json").read_text())
    assert [m["id"] for m in out_reg["models"]] == list(release.PROFILES[profile])
    assert [o["id"] for o in out_reg["overlays"]] == ["analysis-area", *release.EXTRA_OVERLAYS.get(profile, ())]
    if profile in release.ATLAS_PROFILES:
        assert set(out_reg["selection"]["surface"]) == set(out_reg["selection"]["both"]) == {"exact"}
        assert out_reg["selection"]["default"]["engine"] == "exact"


@pytest.mark.parametrize(("failure", "reason"), [
    ("digest", "archive SHA-256"),
    ("payload", "Wrong SHA-256"),
    ("extra", "inventory differ"),
    ("unsafe", "Unexpected or missing"),
    ("zoom", "Missing tile zooms"),
    ("palette", "legend differs"),
])
def test_release_fails_closed(tmp_path, failure, reason):
    web, registry = viewer(tmp_path, "baseline")
    assets = payload("baseline")
    extra = ()
    mutate = None
    if failure == "payload":
        mutate = lambda a: a.update({"data/terrain-only.geojson": b"xx"})
    if failure == "extra":
        extra = (("data/private.laz", b"unapproved"),)
    if failure == "unsafe":
        assets["../outside.png"] = b"unapproved"
    if failure == "zoom":
        del assets["data/tiles/solid-column/18/1/1.png"]
    zipped = archive(tmp_path, "baseline", assets, registry, extra=extra, mutate=mutate)
    if failure == "palette":
        changed = deepcopy(registry)
        changed["classSets"]["model"]["unknown"]["fill"] = "#fff"
        (web / "layers.json").write_bytes(encode(changed))
    sha = "0" * 64 if failure == "digest" else release.sha256(zipped)
    out = tmp_path / "site"
    with pytest.raises(ValueError, match=reason):
        release.build(zipped, sha, out, web)
    assert not out.exists() and not (tmp_path / "outside.png").exists()


def test_ci_disabled_or_untrusted_always_builds_fixture(tmp_path, monkeypatch):
    def forbid_download(*args, **kwargs):
        pytest.fail("Fixture build attempted a network download")

    monkeypatch.setattr(release, "urlopen", forbid_download)
    for real_allowed, lock in [(True, {"release": None}), (False, {"release": {"tag": "atlas-v1"}})]:
        config = tmp_path / "lock.json"
        config.write_bytes(encode(lock))
        out = tmp_path / str(real_allowed)
        release.pages(config, real_allowed, "example/project", out)
        metas = list((out / "data").glob("*.meta.json"))
        assert metas and all(json.loads(p.read_text())["synthetic"] is True for p in metas)


def test_ci_fetches_exact_tag_and_verifies_archive(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    web, reg = viewer(tmp_path, "baseline")
    zipped = archive(tmp_path, "baseline", payload("baseline"), reg)
    seen = []

    def download(url, *, timeout):
        seen.append(url)
        return BytesIO(zipped.read_bytes())

    build = release.build
    monkeypatch.setattr(release, "urlopen", download)
    monkeypatch.setattr(release, "build", lambda archive, digest, out: build(archive, digest, out, web))
    lock = tmp_path / "lock.json"
    release_config = {"tag": "atlas-v1", "sha256": release.sha256(zipped),
                      "rights": "https://example.org/rights", "approval": "https://example.org/approval"}
    lock.write_bytes(encode({"release": release_config}))
    out = tmp_path / "public"
    release.pages(lock, True, "example/project", out)
    assert seen == ["https://github.com/example/project/releases/download/atlas-v1/capitol-atlas.zip"]
    assert (out / "manifest.json").is_file()
    for key in ("rights", "approval"):
        invalid = dict(release_config, **{key: ""})
        lock.write_bytes(encode({"release": invalid}))
        with pytest.raises(ValueError, match=key):
            release.pages(lock, True, "example/project", tmp_path / key)
    assert len(seen) == 1


def test_ci_private_release_uses_authenticated_asset_download(tmp_path, monkeypatch):
    web, reg = viewer(tmp_path, "baseline")
    zipped = archive(tmp_path, "baseline", payload("baseline"), reg)
    seen = []

    def fetch(req, *, timeout):
        seen.append((req.full_url, req.get_header("Authorization"), req.get_header("Accept")))
        if req.full_url.endswith("/releases/tags/atlas-v1"):
            return BytesIO(json.dumps({"assets": [
                {"name": "other.zip", "url": "https://api.github.com/repos/example/project/releases/assets/1"},
                {"name": release.ASSET, "url": "https://api.github.com/repos/example/project/releases/assets/2"},
            ]}).encode())
        return BytesIO(zipped.read_bytes())

    build = release.build
    monkeypatch.setenv("GITHUB_TOKEN", "t0ken")
    monkeypatch.setattr(release, "urlopen", fetch)
    monkeypatch.setattr(release, "build", lambda archive, digest, out: build(archive, digest, out, web))
    lock = tmp_path / "lock.json"
    lock.write_bytes(encode({"release": {"tag": "atlas-v1", "sha256": release.sha256(zipped),
                                         "rights": "https://example.org/rights",
                                         "approval": "https://example.org/approval"}}))
    release.pages(lock, True, "example/project", tmp_path / "public")
    assert seen == [("https://api.github.com/repos/example/project/releases/tags/atlas-v1", "Bearer t0ken",
                     "application/vnd.github+json"),
                    ("https://api.github.com/repos/example/project/releases/assets/2", "Bearer t0ken",
                     "application/octet-stream")]
    assert (tmp_path / "public" / "manifest.json").is_file()


def test_synthetic_release_only_with_explicit_local_flag(tmp_path):
    profile = "combined-exact-landmark"
    web, registry = viewer(tmp_path, profile)
    assets = {k: (encode({"synthetic": True, "research_only": True}) if k.endswith(".json") else v)
              for k, v in payload(profile).items()}
    zipped = archive(tmp_path, profile, assets, registry)
    man = json.loads(ZipFile(zipped).read("manifest.json"))
    man["synthetic"] = True
    with ZipFile(zipped, "w") as zf:
        zf.writestr("manifest.json", encode(man))
        for p, b in assets.items():
            zf.writestr(p, b)
    with pytest.raises(ValueError, match="Unsupported release manifest"):
        release.build(zipped, release.sha256(zipped), tmp_path / "refused", web)
    release.build(zipped, release.sha256(zipped), tmp_path / "site", web, allow_synthetic=True)
    assert (tmp_path / "site/data/landmark-coverage.json").exists()


def test_landmark_profile_requires_coverage_manifest(tmp_path):
    profile = "combined-exact-landmark"
    web, registry = viewer(tmp_path, profile)
    assets = payload(profile)
    del assets["data/landmark-coverage.json"]
    zipped = archive(tmp_path, profile, assets, registry)
    with pytest.raises(ValueError, match="Unexpected or missing"):
        release.build(zipped, release.sha256(zipped), tmp_path / "site", web)
