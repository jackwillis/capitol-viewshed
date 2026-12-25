#!/bin/sh
# Run a command inside the analysis image with the repository mounted at /work.
#   scripts/in-container.sh python -I src/inspect_sources.py
#   scripts/in-container.sh pytest -q
#   CAPITOL_IMAGE=capitol-atlas:scan scripts/in-container.sh ...   # with the C compiler (Containerfile.scan)
# Uses podman if present, else docker. Override with CONTAINER=docker.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
runtime=${CONTAINER:-$(command -v podman || command -v docker || true)}
[ -n "$runtime" ] || { echo "in-container.sh: install podman or docker (or set CONTAINER)" >&2; exit 1; }
image=${CAPITOL_IMAGE:-capitol-atlas:dev}
if ! "$runtime" image inspect "$image" >/dev/null 2>&1; then
  case "$image" in
    capitol-atlas:dev) "$runtime" build -t "$image" -f "$here/Containerfile" "$here" ;;
    *) echo "in-container.sh: no image $image. For the compiled engine:" >&2
       echo "  $runtime build -t capitol-atlas:scan -f Containerfile.scan ." >&2; exit 1 ;;
  esac
fi
case "$runtime" in
  *podman) set -- --userns=keep-id "$image" "$@" ;;   # rootless podman: keep host uid for written files
  *)       set -- --user "$(id -u):$(id -g)" "$image" "$@" ;;
esac
# A worktree's data/ often links to another checkout's data. Those links dangle inside the container
# unless their targets are mounted too: do that at the same path, read-only, so that a run in one
# worktree cannot change another checkout's saved files.
if [ -d "$here/data" ]; then
  links=$(find "$here/data" -maxdepth 3 -type l)
  oldifs=$IFS; IFS='
'
  for link in $links; do
    target=$(readlink -f "$link") || continue
    case "$target" in "$here"/*) continue ;; esac
    if [ -e "$target" ]; then set -- -v "$target:$target:ro,z" "$@"
    else echo "in-container.sh: dangling link $link" >&2; fi
  done
  IFS=$oldifs
fi
# ":z" (shared label), not ":Z": a private label is reapplied by every new container, which
# cuts off any container already running on the repo (e.g. tests during a long run).
# Network stays on: the inspection and pipeline download source tiles into data/raw.
exec "$runtime" run --rm -v "$here:/work:z" -w /work -e HOME=/tmp "$@"
