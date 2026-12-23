#!/bin/sh
# Run a command inside the analysis image with the repository mounted at /work.
#   scripts/in-container.sh python -I src/inspect_sources.py
#   scripts/in-container.sh pytest -q
# Uses podman if present, else docker. Override with CONTAINER=docker.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
runtime=${CONTAINER:-$(command -v podman || command -v docker)}
image=${CAPITOL_IMAGE:-capitol-atlas:dev}
if ! "$runtime" image inspect "$image" >/dev/null 2>&1; then
  "$runtime" build -t "$image" -f "$here/Containerfile" "$here"
fi
case "$runtime" in
  *podman) user="--userns=keep-id" ;;   # rootless podman: keep host uid for written files
  *)       user="--user $(id -u):$(id -g)" ;;
esac
# ":z" (shared label), not ":Z": a private label is reapplied by every new container, which
# cuts off any container already running on the repo (e.g. tests during a long run).
# Network stays on: the inspection and pipeline download source tiles into data/raw.
exec "$runtime" run --rm $user -v "$here:/work:z" -w /work -e HOME=/tmp "$image" "$@"
