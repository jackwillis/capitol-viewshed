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


OPTIONAL = ("working.tar.zst", "working.files.sha256", "raw-downloads.files.sha256")
ESSENTIAL = ("README.txt", "SHA256SUMS", "bundle.json", "essential.files.sha256", "essential.tar.zst",
             "project.git.bundle", "recovery_bundle.py")


def refused(*args, match):
    with pytest.raises(SystemExit, match=match):
        V.check(*args)


def test_a_small_copy_is_checked_and_restored(code, tmp_path, capsys):
    b = tmp_path / "bundle"
    V.make(code, b)
    assert {p.name for p in b.iterdir()} == {*OPTIONAL, *ESSENTIAL}
    V.check(b, ("essential",))                                        # a full copy passes the smaller check too
    for n in OPTIONAL:
        (b / n).unlink()
    refused(b, match="missing")                                       # and a small one never passes the full check
    with pytest.raises(SystemExit, match="missing"):
        V.restore(b, tmp_path / "x")
    capsys.readouterr()
    V.check(b, ("essential",))
    assert capsys.readouterr().out.startswith("OK")
    V.restore(b, tmp_path / "y", ("essential",))
    assert (tmp_path / "y/repo" / V.LM / "store/cells/a/r0c0.npz").exists() and not (tmp_path / "y/repo/data/derived/slice1").exists()


@pytest.mark.parametrize("name", ESSENTIAL)
def test_each_essential_file_is_required(code, tmp_path, name):
    b = tmp_path / "bundle"
    V.make(code, b)
    for n in OPTIONAL:
        (b / n).unlink()
    good = (b / name).read_bytes()
    (b / name).unlink()
    refused(b, ("essential",), match=f"missing.*{name}")
    refused(b, match="missing")
    with pytest.raises(SystemExit, match="missing"):
        V.restore(b, tmp_path / "x", ("essential",))
    assert not (tmp_path / "x").exists()
    (b / name).write_bytes(good[:-5])                                 # back, but cut short
    with pytest.raises(SystemExit):
        V.check(b, ("essential",))
    if name != "SHA256SUMS":                                          # removed together with its line
        (b / name).write_bytes(good)
        sums = (b / "SHA256SUMS").read_text().splitlines(keepends=True)
        (b / "SHA256SUMS").write_text("".join(x for x in sums if not x.endswith(f"  {name}\n")))
        refused(b, ("essential",), match=f"does not list.*{name}")


@pytest.mark.parametrize("name", OPTIONAL)
def test_the_full_check_requires_every_file(code, tmp_path, name):
    b = tmp_path / "bundle"
    V.make(code, b)
    good = (b / name).read_bytes()
    (b / name).unlink()
    refused(b, match=f"missing.*{name}")
    (b / name).write_bytes(good + b"x")
    refused(b, match="damaged")
    refused(b, ("essential",), match="damaged")                       # optional, but if present it must match


def test_the_command_fails_for_scripts_too(code, tmp_path):
    import sys
    b = tmp_path / "bundle"
    V.make(code, b)
    run = lambda *a: subprocess.run([sys.executable, "-I", b / "recovery_bundle.py", "check", "--bundle", b, *a],      # noqa: E731
                                    capture_output=True, text=True)
    assert run().returncode == 0 and run("--part", "essential").returncode == 0
    (b / "essential.tar.zst").unlink()
    assert run().returncode != 0 and run("--part", "essential").returncode != 0


def test_what_the_bundle_does_not_keep_is_named(code, tmp_path, capsys):
    g = lambda w, *a: subprocess.run(["git", "-C", code / w, *a], check=True, capture_output=True, text=True).stdout.strip()   # noqa: E731
    put(code / V.MAIN / ".gitignore", "data/\n.claude/\nweb/data/\n")
    put(code / V.MAIN / "web/app.js", "x")
    g(V.MAIN, "add", ".")
    g(V.MAIN, "commit", "-qm", "ignore")
    put(code / V.MAIN / "web/data/x.json", "x")
    g(V.MAIN, "checkout", "-q", "--detach")                           # one commit held only by a detached checkout
    g(V.MAIN, "commit", "-q", "--allow-empty", "-m", "detached")
    detached = g(V.MAIN, "rev-parse", "HEAD")
    g(V.BATCH, "commit", "-q", "--allow-empty", "-m", "dropped")      # and one that its branch has left behind
    dropped = g(V.BATCH, "rev-parse", "HEAD")
    g(V.BATCH, "reset", "-q", "--hard", "HEAD~1")
    put(code / V.BATCH / V.LM / "release_candidates/draft/capitol-atlas.zip", "zip")
    b = tmp_path / "b"
    V.make(code, b)
    text, doc = capsys.readouterr().out, json.loads((b / "bundle.json").read_text())
    assert {x.split()[0] for x in doc["git"]["commits_on_no_ref_not_in_bundle"]} == {dropped}
    assert "1 commit(s) on no branch" in text and "web/data/" in text and "1 release archives" in text
    assert list(doc["release_archives_left_out"].values()) == [V.sha(code / V.BATCH / V.LM / "release_candidates/draft/capitol-atlas.zip")]
    V.restore(b, tmp_path / "back")
    back = lambda *a: subprocess.run(["git", "-C", tmp_path / "back/repo", *a], capture_output=True, text=True)      # noqa: E731
    assert back("cat-file", "-e", dropped).returncode != 0            # the warning is true: a restore lacks it
    assert "refs/recovered/checkouts/HEAD" in back("for-each-ref", "--contains", detached).stdout     # kept, by name


def test_data_in_another_checkout_is_reported(code, tmp_path, capsys):
    other = code / "capitol-viewshed-other"
    subprocess.run(["git", "-C", code / V.MAIN, "worktree", "add", "-q", "-b", "other", str(other)], check=True)
    (other / "data").mkdir()
    (other / "data/linked").symlink_to(code / V.MAIN / "data/derived/slice1")
    V.make(code, tmp_path / "a")
    assert "data file(s) not in the bundle" not in capsys.readouterr().out      # links to packed data are fine
    put(other / "data/derived/new.npz", "x")
    V.make(code, tmp_path / "b")
    assert f"WARNING: 1 data file(s) not in the bundle, {other}/data" in capsys.readouterr().out


def test_uncommitted_work_is_reported(code, tmp_path, capsys):
    put(code / V.BATCH / "draft.md", "x")
    V.make(code, tmp_path / "b")
    assert "WARNING: uncommitted" in capsys.readouterr().out
