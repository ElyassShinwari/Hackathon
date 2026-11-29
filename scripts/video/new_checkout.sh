#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
#
# Make a fresh recording checkout: a normal clone of a local SENTINEL repository's `main`, with
# its own data directory and its own event-page port, then `uv sync` and `sentinel doctor`.
#
#   scripts/video/new_checkout.sh <source repository> <new directory> <port above 18000>
#
# The model key reaches SENTINEL only through SENTINEL_ENV_FILE, which the caller exports.
# This script never reads that file. One checkout per take: a stop is persistent in a data
# directory, and a report is a duplicate the second time.
set -euo pipefail

if [ "$#" -ne 3 ]; then
    echo "usage: $0 <source repository> <new directory> <port above 18000>" >&2
    exit 2
fi
source_repo=$1
target=$2
port=$3

if [ -e "$target" ]; then
    echo "$target exists: a recording checkout is never reused" >&2
    exit 2
fi
case "$port" in
    ''|*[!0-9]*) echo "the port must be a number" >&2; exit 2 ;;
esac
if [ "$port" -le 18000 ] || [ "$port" -gt 65535 ]; then
    echo "the port must be above 18000" >&2
    exit 2
fi
if [ -z "${SENTINEL_ENV_FILE:-}" ]; then
    echo "export SENTINEL_ENV_FILE first (the path of the secrets file; it is not read here)" >&2
    exit 2
fi

git clone --quiet --branch main "$source_repo" "$target"
cd "$target"
# The event page's port: the one `port = ...` line under [monitor] in sentinel.toml.
sed -i "/^\[monitor\]/,/^\[/ s/^port = .*/port = $port/" sentinel.toml
grep -n "^port = $port$" sentinel.toml >/dev/null
unset VIRTUAL_ENV
uv sync --quiet
uv run sentinel doctor
