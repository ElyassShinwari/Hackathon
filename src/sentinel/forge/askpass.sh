#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# GIT_ASKPASS helper (T-10). It holds no secret. The token is read from the inherited
# descriptor named by SENTINEL_ASKPASS_FD (an anonymous in-memory file the forge passes to git).
# It answers only the two exact prompts git prints for https://github.com; any other prompt,
# for any other host, gets nothing and a failure exit (P3-04r L5).
case "$1" in
  "Username for 'https://github.com': ") printf '%s\n' "x-access-token" ;;
  "Password for 'https://x-access-token@github.com': ")
    case "$SENTINEL_ASKPASS_FD" in
      ''|*[!0-9]*) exit 1 ;;
    esac
    exec cat "/proc/self/fd/$SENTINEL_ASKPASS_FD"
    ;;
  *) exit 1 ;;
esac
