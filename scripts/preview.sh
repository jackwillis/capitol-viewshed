#!/usr/bin/env bash
# Local preview of the map with the real (unpublished) layers in web/data/.
# Builds into _preview/ (gitignored) and serves it on this computer only.
#
#   scripts/preview.sh            # then open http://127.0.0.1:8000/
#   PORT=8080 scripts/preview.sh
#
# The real derived layers must not be published until the redistribution terms
# are settled (issue #8). The default address is reachable only from this
# computer. To look on a phone on your own Wi-Fi, BIND=0.0.0.0 makes it
# reachable by every device on that network for as long as it runs.
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${PORT:-8000}"
BIND="${BIND:-127.0.0.1}"
for f in web/data/terrain-only.geojson web/data/surveyed-surface.geojson web/data/model-difference.geojson; do
  [[ -f "$f" ]] || { echo "missing $f: run src/display.py and src/display2.py first (see README)" >&2; exit 1; }
done
scripts/in-container.sh python -I src/build_site.py --out _preview --local-data web/data --allow-derived-data
if [[ "$BIND" == "0.0.0.0" ]]; then
  echo "Preview: http://<this computer's LAN address>:${PORT}/ (reachable by every device on this network; Ctrl-C to stop)"
else
  echo "Preview: http://${BIND}:${PORT}/   (Ctrl-C to stop)"
fi
exec python3 -m http.server "$PORT" --bind "$BIND" --directory _preview
