"""Download the USGS 2024 point cloud and 0.5 m ground tiles for src/tree_views.py (about 1 GB, slow server).

    python src/tree_views_fetch.py <dir>      # needs requests; finished files are kept, so rerun after an interruption
"""
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

S3 = "https://prd-tnm.s3.amazonaws.com/StagedProducts/"
STAGED = "https://rockyweb.usgs.gov/vdelivery/Datasets/Staged/"      # the point cloud is only here
SQUARES = {f"16TCN{e}{n}" for e in range(303, 308) for n in range(769, 773)}      # 1 km squares over the analysis area


def links():
    for kind in ("LPC", "OPR"):
        for part in (1, 2):
            t = requests.get(f"{S3}Elevation/{kind}/Projects/WI_5County_B24/WI_5County_{part}_B24/0_file_download_links.txt", timeout=60)
            t.raise_for_status()
            for u in t.text.split():
                m = re.search(r"_(16TCN\d{6})\.(laz|tif)$", u)
                if m and m[1] in SQUARES:
                    yield u.replace(STAGED, S3) if kind == "OPR" else u


def get(u, out):
    f = out / u.rsplit("/", 1)[1]
    part = f.with_name(f.name + ".part")
    for n in range(20):
        if f.exists():
            return f
        have = part.stat().st_size if part.exists() else 0
        try:
            with requests.get(u, stream=True, timeout=60, headers={"Range": f"bytes={have}-"} if have else {}) as r:
                if r.status_code in (429, 503):                   # asked to slow down: wait as long as it says, or longer each time
                    wait = r.headers.get("Retry-After", "")
                    time.sleep(max(int(wait) if wait.isdigit() else 0, min(600, 30 * 2 ** n)))
                    continue
                r.raise_for_status()
                with open(part, "ab" if r.status_code == 206 else "wb") as o:
                    for b in r.iter_content(1 << 20):
                        o.write(b)
            part.rename(f)
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
            pass
    raise SystemExit(f"could not download {u}")


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    us = sorted(set(links()))
    if len(us) != 40:
        raise SystemExit(f"expected 40 files, the lists name {len(us)}")
    with ThreadPoolExecutor(2) as ex:
        list(ex.map(lambda u: get(u, out), us))
    print(len(us), "files in", out)
