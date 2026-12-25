"""Make, check and restore the private recovery bundle of the project's local-only data (#4).

The bundle is one folder of a few large files, meant to be copied by hand to a second device:

  essential.tar.zst   what cannot be fetched again or takes longest to redo
  working.tar.zst     results and rasters that could be recomputed, at some cost
  project.git.bundle  every branch, including commits that are on no server
  *.files.sha256      a checksum for each file inside each archive
  raw-downloads.files.sha256  checksums of the raw survey files, which are not inside: they show whether a
                      later download is the same data
  SHA256SUMS          checksums of the files above
  bundle.json         what is in each part, and every group left out with its reason

It holds sealed field-pilot predictions and source data with their own terms: keep it private. Files are
copied and hashed as bytes; none is parsed or printed. Nothing is uploaded, moved or deleted. A bundle on
the disk that holds the originals is not a backup.

Plain Python 3.11+, git, tar and zstd; no container:
  python3 -I src/recovery_bundle.py make --code <folder holding the checkouts> --out <new folder>
  python3 -I src/recovery_bundle.py check --bundle <folder>
  python3 -I src/recovery_bundle.py restore --bundle <folder> --out <new folder> [--part essential]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN, BATCH = "capitol-viewshed", "capitol-viewshed-batch"
AGENTS = f"{MAIN}/.claude/worktrees/"
PARTS = ("essential", "working")
RAW = "raw "                                            # groups left out, but with their checksums kept
LM = "data/derived/landmark_extent/"
# First match wins: (part or None, group, pattern on the path below a checkout). None: left out, with the reason.
RULES = [
    ("essential", "landmark runs: merged measurements and records", LM + r"batch/(?!.*/batches/).*"),
    (None, "landmark runs: batch files (the merged files hold the same measurements)", LM + r"batch/.*/batches/.*"),
    ("essential", "landmark store: cells and regions", LM + r"store/(cells|regions)/.*"),
    (None, "landmark store: display cache (redrawn from the store)", LM + r"store/.*"),
    ("essential", "newest snapshot", LM + r"snapshots/{newest}/.*"),
    ("working", "older snapshots", LM + r"snapshots/.*"),
    (None, "release candidates and staged sites (published archives are GitHub release assets)", LM + r"release_candidates/.*"),
    (None, "earlier recovery archives and inventories", LM + r"inventory/.*"),
    (None, "compiled engine (rebuilt from source)", LM + r"engine/.*"),
    ("essential", "dated downloads: OSM, street trees, reference", r"data/(raw/(osm|trees|reference)|raw_corridor/osm)/.*"),
    (None, "raw survey files (public download; checksums kept)", r"data/raw/(laz|dem|mshr|delivery|catalog|listing)/.*"),
    (None, "raw corridor elevation (public download; checksums kept)", r"data/raw_corridor/.*"),
    ("working", "slice 1, slice 2 and solid-column rasters", r"data/derived/(slice1|slice2|solid_column)/.*"),
    ("working", "wide-area and corridor results", r"data/derived/(wide_area|corridor_[^/]*)/.*"),
    ("working", "score-map review page and re-scoring", LM + r"score_review/.*"),
    ("working", "other landmark research", LM + r".*"),
    ("working", "other local working files", r"data/.*"),
]


def sha(p: Path) -> str:
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def hashes(paths) -> list:
    with ThreadPoolExecutor(6) as ex:
        return list(ex.map(sha, paths))


def sh(*a, **k):
    return subprocess.run([str(x) for x in a], check=True, text=True, capture_output=True, **k).stdout


def newest_snapshot(code: Path) -> str:
    names = [p.name for p in (code / BATCH / LM / "snapshots").glob("snapshot-*") if (p / "snapshot.json").is_file()]
    return max(names, key=lambda n: int(n.split("-")[1])) if names else "none"


def classify(rel: str, newest: str):
    """(part, group) of a file, by its path below the code folder."""
    if rel.startswith(AGENTS):
        name = rel[len(AGENTS):].split("/")[0]
        return "essential", f"agent worktree data: {name}"
    below = rel.split("/", 1)[1]
    for part, group, pattern in RULES:
        if re.fullmatch(pattern.replace("{newest}", re.escape(newest)), below, re.S):
            return part, group
    raise ValueError(f"no rule for {rel}")


def local_files(code: Path):
    """Regular files (never through links) in every checkout's data folder."""
    roots = [code / MAIN / "data", code / BATCH / "data", *sorted((code / MAIN / ".claude/worktrees").glob("*/data"))]
    for root in roots:
        for d, dirs, names in os.walk(root):
            dirs.sort()
            for n in sorted(names):
                p = Path(d, n)
                if p.is_file() and not p.is_symlink():
                    yield p.relative_to(code).as_posix()


def git_state(code: Path) -> dict:
    """What git holds, what no server has, and what is not committed anywhere."""
    repo, trees = code / MAIN, {}
    for line in sh("git", "-C", repo, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            w = line[9:]
            dirty = [x[3:] for x in sh("git", "-C", w, "status", "--porcelain").splitlines() if x[3:] != ".claude/"]
            trees[w] = {"head": sh("git", "-C", w, "rev-parse", "HEAD").strip(), "uncommitted": dirty}
    local = sh("git", "-C", repo, "log", "--branches", "--not", "--remotes", "--format=%H %s").splitlines()
    return {"checkouts": trees, "commits_on_no_remote": local, "stashes": sh("git", "-C", repo, "stash", "list").splitlines()}


def make(code: Path, out: Path):
    if out.exists():
        raise SystemExit(f"{out} exists: choose a new folder")
    newest = newest_snapshot(code)
    groups, parts, raw = {}, {p: [] for p in PARTS}, []
    for rel in local_files(code):
        part, group = classify(rel, newest)
        size = (code / rel).stat().st_size
        g = groups.setdefault(group, {"part": part, "files": 0, "bytes": 0})
        g["files"] += 1
        g["bytes"] += size
        if part:
            parts[part].append(rel)
        elif group.startswith(RAW):
            raw.append(rel)
    need = sum(g["bytes"] for g in groups.values() if g["part"])
    free = shutil.disk_usage(out.parent).free
    if free < need + 2_000_000_000:
        raise SystemExit(f"{need / 1e9:.1f} GB to pack, {free / 1e9:.1f} GB free at {out.parent}: too little room to be safe")
    out.mkdir(mode=0o700)
    for part, rels in parts.items():
        before = hashes([code / r for r in rels])
        (out / f"{part}.files.sha256").write_text("".join(f"{h}  {r}\n" for h, r in zip(before, rels)))
        names = "\0".join(rels)
        subprocess.run(["tar", "-C", str(code), "--null", "--no-recursion", "--verbatim-files-from", "-T", "-", "--owner=0", "--group=0",
                        "-I", "zstd -T4", "-cf", str(out / f"{part}.tar.zst")], input=names.encode(), check=True)
        if hashes([code / r for r in rels]) != before:
            raise SystemExit(f"files changed while {part} was packed: run again when nothing is writing")
    (out / "raw-downloads.files.sha256").write_text("".join(f"{h}  {r}\n" for h, r in zip(hashes([code / r for r in raw]), raw)))
    state = git_state(code)
    sh("git", "-C", code / MAIN, "bundle", "create", out.resolve() / "project.git.bundle", "--all")
    doc = {"schema": 1, "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "newest_snapshot": newest,
           "restore_commit": sh("git", "-C", ROOT, "rev-parse", "HEAD").strip(),
           "groups": groups, "git": state, "private": "contains sealed field-pilot predictions and source data"}
    (out / "bundle.json").write_text(json.dumps(doc, indent=1) + "\n")
    shutil.copy2(Path(__file__), out / "recovery_bundle.py")
    (out / "README.txt").write_text(README)
    listed = sorted(p for p in out.iterdir())
    (out / "SHA256SUMS").write_text("".join(f"{h}  {p.name}\n" for h, p in zip(hashes(listed), listed)))
    for name, g in groups.items():
        print(f"{g['part'] or 'LEFT OUT':>9}  {g['files']:>7} files  {g['bytes'] / 1e6:>9.1f} MB  {name}")
    for w, t in state["checkouts"].items():
        if t["uncommitted"]:
            print(f"WARNING: uncommitted and not in the bundle, {w}: {t['uncommitted'][:5]}")
    print(f"Made {out} ({sum(p.stat().st_size for p in out.iterdir()) / 1e6:.0f} MB). It protects nothing until it is on another device.")


def check(bundle: Path, parts=PARTS):
    """Every file of the bundle folder is present and unchanged. With fewer parts, a smaller copy will do."""
    want = dict(reversed(x.split("  ", 1)) for x in (bundle / "SHA256SUMS").read_text().splitlines())
    if set(parts) != set(PARTS):
        needed = {"project.git.bundle", "bundle.json", *(f"{p}{e}" for p in parts for e in (".tar.zst", ".files.sha256"))}
        absent = needed - {p.name for p in bundle.iterdir()}
        if absent:
            raise SystemExit(f"missing: {sorted(absent)}")
        want = {n: h for n, h in want.items() if n in needed or (bundle / n).exists()}
    have = {p.name for p in bundle.iterdir()} - {"SHA256SUMS"}
    if have != set(want):
        raise SystemExit(f"missing: {sorted(set(want) - have)}; unexpected: {sorted(have - set(want))}")
    wrong = [n for n in sorted(want) if sha(bundle / n) != want[n]]
    if wrong:
        raise SystemExit(f"damaged or changed: {wrong}")
    print(f"{len(want)} files match SHA256SUMS.")


def place(rel: str) -> str:
    """Where a file goes: one checkout holds both checkouts' data; agent data stays apart."""
    if rel.startswith(AGENTS):
        return "agent-worktrees/" + rel[len(AGENTS):]
    return "repo/" + rel.split("/", 1)[1]


def restore(bundle: Path, out: Path, parts=PARTS, ref=None):
    check(bundle, parts)
    if out.exists():
        raise SystemExit(f"{out} exists: choose a new folder")
    out.mkdir(parents=True, mode=0o700)
    repo, git = out / "repo", bundle.resolve() / "project.git.bundle"
    sh("git", "init", "-q", repo)
    # Every saved ref, under its own name, so nothing depends on which branch was checked out.
    sh("git", "-C", repo, "fetch", "-q", git, "+refs/*:refs/recovered/*")
    commit = ref or json.loads((bundle / "bundle.json").read_text())["restore_commit"]
    sh("git", "-C", repo, "checkout", "-q", "-b", "recovered", commit)
    for part in parts:
        stage = out / f".{part}"
        stage.mkdir()
        listing = [x.split("  ", 1) for x in (bundle / f"{part}.files.sha256").read_text().splitlines()]
        subprocess.run(["tar", "-C", str(stage), "-I", "zstd", "-xf", str(bundle.resolve() / f"{part}.tar.zst")], check=True)
        got = {p.relative_to(stage).as_posix() for p in stage.rglob("*") if not p.is_dir()}
        if got != {r for _, r in listing}:
            raise SystemExit(f"{part}: the archive's files differ from its list; nothing was placed")
        bad = [r for h, (w, r) in zip(hashes([stage / r for _, r in listing]), listing) if h != w]
        if bad:
            raise SystemExit(f"{part}: {len(bad)} file(s) damaged, first {bad[0]}; nothing was placed")
        for want, rel in listing:
            dest = out / place(rel)
            if dest.exists():
                if sha(dest) != want:
                    raise SystemExit(f"two different saved files belong at {dest}; the second is {stage / rel}")
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.rename(stage / rel, dest)
        shutil.rmtree(stage)
        print(f"{part}: {len(listing)} files checked and placed.")
    print(f"Restored to {out}. Next: docs/recovery.md in {repo}.")


README = """Capitol Views: private recovery bundle
======================================

PRIVATE. It holds sealed field-pilot predictions (do not open predictions_heldout.json before every
held-out observation is entered) and source data. Do not publish it or put it in the public repository.

Check a copy, in this folder (Linux; on a Mac use "shasum -a 256 -c SHA256SUMS"):

    sha256sum -c SHA256SUMS

Every line must say OK. Check the copy after unplugging and reconnecting the drive, so that the files
are read from it and not from memory.

Restore into a new folder (needs Python 3.11+, git, tar and zstd):

    python3 -I recovery_bundle.py restore --bundle . --out ~/capitol-restored

That checks everything again, recreates the git repository with every branch, and puts the data back.
Then follow docs/recovery.md in ~/capitol-restored/repo.

bundle.json lists what is inside, and what was left out and why.
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("--code", type=Path, default=ROOT.parent)
    m.add_argument("--out", type=Path, required=True)
    c = sub.add_parser("check")
    c.add_argument("--bundle", type=Path, required=True)
    r = sub.add_parser("restore")
    r.add_argument("--bundle", type=Path, required=True)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--part", choices=PARTS, action="append", help="only this part (default: both)")
    r.add_argument("--ref", help="commit or branch to check out (default: the one that made the bundle)")
    a = ap.parse_args()
    try:
        if a.cmd == "make":
            make(a.code.resolve(), a.out)
        elif a.cmd == "check":
            check(a.bundle)
        else:
            restore(a.bundle, a.out, tuple(a.part or PARTS), a.ref)
    except subprocess.CalledProcessError as e:
        raise SystemExit(f"{e.cmd[0]} failed: {e.stderr or e}")


if __name__ == "__main__":
    main()
