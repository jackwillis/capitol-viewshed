"""The packagers' tile colour check: same answer as the slow method, reuse only for identical bytes, and
refusal of altered, corrupt, missing and swapped tiles."""

import io
import shutil

import numpy as np
import pytest
from PIL import Image

import tile_colours as T

PAL = [(0, 0, 0, 0), (241, 238, 246, 200), (215, 181, 216, 200), (223, 101, 176, 128), (206, 18, 86, 255)]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def tile(idx, pal=PAL, **kw):
    im = Image.fromarray(np.asarray(idx, np.uint8), "P")
    im.putpalette([v for c in pal for v in c[:3]])
    buf = io.BytesIO()
    im.save(buf, format="PNG", transparency=bytes(c[3] for c in pal), **kw)
    return buf.getvalue()


def rgba(px):
    buf = io.BytesIO()
    Image.fromarray(px, "RGBA").save(buf, format="PNG")
    return buf.getvalue()


def slow(data):
    px = np.asarray(Image.open(io.BytesIO(data)).convert("RGBA")).reshape(-1, 4)
    return {c if c[3] else (0, 0, 0, 0) for c in (tuple(int(v) for v in q) for q in np.unique(px, axis=0))}


def check(d, allowed=PAL):
    return T.check(d.rglob("*.png"), allowed, require, "Tile colours")


@pytest.fixture
def tiles(tmp_path):
    d = tmp_path / "tiles"
    d.mkdir()
    a, b = np.zeros((256, 256), int), np.arange(256 * 256).reshape(256, 256) % 5
    for name, idx in (("0", a), ("1", b), ("2", b), ("3", a)):
        (d / f"{name}.png").write_bytes(tile(idx))
    return d


def test_same_colours_as_the_slow_method():
    rng = np.random.default_rng(4)
    noise = rng.integers(0, 256, (256, 256, 4), dtype=np.uint8)
    noise[:80, :, 3] = 0                                      # transparent pixels of many colours: one colour
    grey = io.BytesIO()
    Image.fromarray(rng.integers(0, 9, (64, 64), dtype=np.uint8), "L").save(grey, format="PNG")
    for data in (tile(rng.integers(0, 5, (256, 256))), rgba(noise), rgba(noise[:7, :3]), grey.getvalue()):
        assert T.drawn(data) == slow(data)
        assert all(type(v) is int for c in T.drawn(data) for v in c)


def test_identical_tiles_are_decoded_once(tiles, monkeypatch):
    calls, real = [], T.drawn
    monkeypatch.setattr(T, "drawn", lambda b: calls.append(1) or real(b))
    assert check(tiles) == {"tiles": 4, "decoded": 2}
    assert check(tiles)["decoded"] == 2 and len(calls) == 4            # nothing is remembered between calls


@pytest.mark.parametrize("change", [(0, 1), (3, -1)], ids=["one colour step", "one opacity step"])
def test_one_altered_pixel_is_refused(tiles, change):
    check(tiles)                                              # a pass first: it must not vouch for later bytes
    px = np.asarray(Image.open(tiles / "2.png").convert("RGBA")).copy()
    px[255, 255] = PAL[4]
    px[255, 255, change[0]] = PAL[4][change[0]] + change[1]
    (tiles / "2.png").write_bytes(rgba(px))                   # tile 1 still holds the old, good bytes
    with pytest.raises(ValueError, match="Tile colours: 2.png"):
        check(tiles)


def test_another_palette_is_refused(tiles):
    with pytest.raises(ValueError, match="Tile colours"):
        check(tiles, PAL[:-1])


def test_corrupt_and_missing_tiles_raise(tiles):
    good = (tiles / "1.png").read_bytes()
    for bad in (good[:len(good) // 2], b"", b"not a png", good[:60] + bytes([good[60] ^ 255]) + good[61:]):
        (tiles / "1.png").write_bytes(bad)
        with pytest.raises((OSError, ValueError, SyntaxError)):
            check(tiles)
    (tiles / "1.png").write_bytes(good)
    with pytest.raises(FileNotFoundError):
        T.check([tiles / "1.png", tiles / "gone.png"], PAL, require, "Tile colours")


def test_layer_check_refuses_missing_extra_and_recoloured_tiles(tmp_path):
    """The strip layer's release check, end to end, after a good pass on the same directory."""
    import json

    import landmark_snapshot as LS
    import strip_layer as SL
    reg = json.loads((LS.ROOT / "web/layers.json").read_text())
    pal = SL.palette(reg["classSets"][SL.CLASS_SET])
    data = tmp_path / "v/data"
    for z in LS.ZOOMS:
        p = data / f"tiles/{SL.LAYER}/{z}/1/1.png"
        p.parent.mkdir(parents=True)
        p.write_bytes(tile(np.ones((256, 256)), pal))
    (data / f"{SL.LAYER}.meta.json").write_text(json.dumps(
        {"layer": SL.LAYER, "research_only": True, "synthetic": True, "observers": {"count": 3},
         "display": {"per_zoom": {str(z): {"tiles": 1} for z in LS.ZOOMS}}}))
    (data / f"{SL.LAYER}-coverage.geojson").write_text(json.dumps({"features": [{"properties": {"observers": 3}}]}))
    run = lambda: SL.check(tmp_path / "v", reg, require, synthetic=True)           # noqa: E731
    run()
    victim = data / f"tiles/{SL.LAYER}/15/1/1.png"
    good = victim.read_bytes()
    victim.unlink()
    with pytest.raises(ValueError, match="inventory"):
        run()
    victim.write_bytes(tile(np.ones((256, 256)), [(0, 0, 0, 0), (1, 2, 3, 255)] + pal[2:]))
    with pytest.raises(ValueError, match="Strip tile colours"):
        run()
    victim.write_bytes(good)
    shutil.copy(victim, victim.with_name("2.png"))
    with pytest.raises(ValueError, match="inventory"):
        run()
    victim.with_name("2.png").unlink()
    (data / "notes.txt").write_text("x")
    with pytest.raises(ValueError, match="Unexpected strip files"):
        run()
    (data / "notes.txt").unlink()
    run()
