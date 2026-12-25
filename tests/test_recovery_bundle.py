"""The private recovery bundle (#4), on a small made-up set of checkouts: what goes in, what is reported as
left out, a full restore, and refusal of damaged, missing and extra files."""

import json
import shutil
import subprocess

import pytest

import recovery_bundle as V

pytestmark = pytest.mark.skipif(not all(map(shutil.which, ("git", "tar", "zstd"))), reason="needs git, tar and zstd")


def put(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


@pytest.fixture
def code(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    put(tmp_path / "gitconfig", "[user]\nname=T\nemail=t@example.invalid\n[safe]\ndirectory=*\n")
    c = tmp_path / "code"
    main, batch = c / V.MAIN, c / V.BATCH
    put(main / ".gitignore", "data/\n.claude/\n")
    g = lambda *a: subprocess.run(["git", "-C", main, *a], check=True, capture_output=True)      # noqa: E731
    g("init", "-q", "-b", "main")
    g("add", "."), g("commit", "-qm", "one")
    g("worktree", "add", "-q", "-b", "only-here", str(batch))
    put(batch / "new.txt", "x")
    subprocess.run(["git", "-C", batch, "add", "."], check=True)
    subprocess.run(["git", "-C", batch, "commit", "-qm", "unpushed"], check=True)
    lm = batch / V.LM
    put(lm / "batch/w/run/observers.npz", "merged")
    put(lm / "batch/w/run/batches/b00000.npz", "part")
    put(lm / "store/cells/a/r0c0.npz", "cell")
    put(lm / "store/display_cache/x.png", "png")
    for n in (2, 10):
        put(lm / f"snapshots/snapshot-{n}/snapshot.json", str(n))
    put(batch / "data/raw_corridor/dem/a b.tif", "raw")
    put(batch / "data/raw_corridor/osm/ways.json", "dated")
    put(main / "data/derived/slice1/dem.tif", "raster")
    put(main / ".claude/worktrees/agent-1/data/derived/field_pilot/predictions_heldout.json", "SEALED TEXT")
    (batch / "data/derived/slice1").symlink_to(main / "data/derived/slice1")
    monkeypatch.setattr(V, "ROOT", batch)
    monkeypatch.setattr(V.shutil, "disk_usage", lambda p: type("U", (), {"free": 10**12}))
    return c


def listed(b, part):
    return {x.split("  ", 1)[1] for x in (b / f"{part}.files.sha256").read_text().splitlines()}


def test_make_and_restore(code, tmp_path, capsys):
    b = tmp_path / "bundle"
    V.make(code, b)
    assert "SEALED TEXT" not in capsys.readouterr().out
    ess, work = listed(b, "essential"), listed(b, "working")
    assert {p.rsplit("/", 1)[1] for p in ess} == {"observers.npz", "r0c0.npz", "snapshot.json", "ways.json", "predictions_heldout.json"}
    assert any("snapshot-10/" in p for p in ess) and any("snapshot-2/" in p for p in work)
    assert [p for p in work if p.endswith("dem.tif")] == [f"{V.MAIN}/data/derived/slice1/dem.tif"]     # once, not through the link
    assert listed(b, "raw-downloads") == {f"{V.BATCH}/data/raw_corridor/dem/a b.tif"}
    doc = json.loads((b / "bundle.json").read_text())
    assert sum(g["files"] for g in doc["groups"].values()) == len(list(V.local_files(code)))           # every file accounted for
    assert {x.split(" ", 1)[1] for x in doc["git"]["commits_on_no_remote"]} == {"unpushed", "one"}
    assert (b.stat().st_mode & 0o077) == 0
    with pytest.raises(SystemExit, match="exists"):
        V.make(code, b)

    moved = tmp_path / "elsewhere/bundle"
    shutil.copytree(b, moved)
    shutil.rmtree(b)
    shutil.rmtree(code)                                               # the originals are gone
    out = tmp_path / "back"
    V.restore(moved, out)
    assert (out / "repo/new.txt").read_text() == "x"
    assert (out / "repo" / V.LM / "batch/w/run/observers.npz").read_text() == "merged"
    assert (out / "repo/data/derived/slice1/dem.tif").read_text() == "raster"
    sealed = out / "agent-worktrees/agent-1/data/derived/field_pilot/predictions_heldout.json"
    assert sealed.read_text() == "SEALED TEXT" and not list(out.glob(".essential"))


def test_damaged_missing_and_extra_files_are_refused(code, tmp_path):
    b = tmp_path / "bundle"
    V.make(code, b)
    V.check(b)
    f = b / "working.tar.zst"
    good = f.read_bytes()
    f.write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
    with pytest.raises(SystemExit, match="damaged"):
        V.restore(b, tmp_path / "x")
    f.unlink()
    with pytest.raises(SystemExit, match="missing"):
        V.check(b)
    f.write_bytes(good)
    put(b / "stray.txt", "x")
    with pytest.raises(SystemExit, match="unexpected"):
        V.check(b)
    (b / "stray.txt").unlink()
    # An archive that disagrees with its own list is refused even if the outer checksums were redone.
    lst = b / "essential.files.sha256"
    lst.write_text("0" * 64 + lst.read_text()[64:])
    names = sorted(p for p in b.iterdir() if p.name != "SHA256SUMS")
    (b / "SHA256SUMS").write_text("".join(f"{V.sha(p)}  {p.name}\n" for p in names))
    with pytest.raises(SystemExit, match="nothing was placed"):
        V.restore(b, tmp_path / "y")
    assert not (tmp_path / "y/repo/data").exists()


def test_a_small_copy_restores_the_essential_part(code, tmp_path):
    b = tmp_path / "bundle"
    V.make(code, b)
    for n in ("working.tar.zst", "working.files.sha256", "raw-downloads.files.sha256"):
        (b / n).unlink()
    with pytest.raises(SystemExit, match="missing"):
        V.restore(b, tmp_path / "x")
    V.restore(b, tmp_path / "y", ("essential",))
    assert (tmp_path / "y/repo" / V.LM / "store/cells/a/r0c0.npz").exists() and not (tmp_path / "y/repo/data/derived/slice1").exists()
    (b / "project.git.bundle").unlink()
    with pytest.raises(SystemExit, match="missing"):
        V.restore(b, tmp_path / "z", ("essential",))


def test_uncommitted_work_is_reported(code, tmp_path, capsys):
    put(code / V.BATCH / "draft.md", "x")
    V.make(code, tmp_path / "b")
    assert "WARNING: uncommitted" in capsys.readouterr().out
