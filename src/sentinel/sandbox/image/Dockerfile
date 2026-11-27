# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
#
# The SENTINEL sandbox image (03 §8 Container and Dependencies; 04 §4.6 Image; TH-18;
# 14 §2 L95, L118, L127, L155, L156, L188).
#
# Built only by `build_image(settings)` (src/sentinel/sandbox/builder.py), which `sentinel
# doctor` calls. The build is the one networked step; a run never builds, pulls or installs.
# - Base: python:3.12-slim, pinned by its multi-platform index digest (linux/amd64 and
#   linux/arm64 among its platforms). Time-zone data is already in it (L95).
# - pytest and ruff come only from the committed, hash-pinned export requirements.txt
#   (`uv export --frozen --only-group sandbox`, the lead's file), installed with hash checking,
#   wheels only, pip isolated from any environment or configuration. A mismatch fails the build.
# - The fixed values equal src/sentinel/sandbox/layout.py (a unit test checks that they agree):
#   user and group 10001, HOME /home/sandbox, mount point /work, and the fixed pytest
#   configuration /etc/sentinel/pytest.ini.
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

COPY requirements.txt /etc/sentinel/requirements.txt
RUN python -m pip --isolated install \
        --no-cache-dir \
        --disable-pip-version-check \
        --no-input \
        --progress-bar off \
        --root-user-action ignore \
        --require-hashes \
        --only-binary :all: \
        --requirement /etc/sentinel/requirements.txt

COPY pytest.ini /etc/sentinel/pytest.ini

RUN groupadd --system --gid 10001 sandbox \
 && useradd --system --uid 10001 --gid 10001 --home-dir /home/sandbox --no-create-home \
        --shell /usr/sbin/nologin sandbox \
 && mkdir -p /home/sandbox /work \
 && chown 10001:10001 /home/sandbox \
 && chmod 0755 /etc/sentinel /work /home/sandbox \
 && chmod 0644 /etc/sentinel/pytest.ini /etc/sentinel/requirements.txt

ENV PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
WORKDIR /work
