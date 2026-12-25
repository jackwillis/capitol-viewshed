# Reproducible environment for the Capitol Views analysis.
# Works with docker or podman:  scripts/in-container.sh <command ...>
#
# Base: official OSGeo GDAL image, tag ubuntu-small-3.12.2, pinned by digest.
# It provides the GDAL command-line programs (gdal_viewshed) used by the pipeline.
FROM ghcr.io/osgeo/gdal@sha256:885caba325a405ab08793feba1510170ef19d9758c41849f8554ac97e7221dd3

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3-venv python3-pip \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt constraints.txt /tmp/
RUN python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt -c /tmp/constraints.txt
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    MPLCONFIGDIR=/tmp/matplotlib

WORKDIR /work
