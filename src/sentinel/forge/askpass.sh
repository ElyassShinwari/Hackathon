#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# GIT_ASKPASS helper (T-10). It holds no secret. The token is read from the inherited
# descriptor named by SENTINEL_ASKPASS_FD (an anonymous in-memory file the forge passes to git).
# Prompt 1 asks for the user name, prompt 2 for the password; any other prompt fails.
case "$1" in
  Username*) printf '%s\n' "x-access-token" ;;
  Password*)
    case "$SENTINEL_ASKPASS_FD" in
      ''|*[!0-9]*) exit 1 ;;
    esac
    exec cat "/proc/self/fd/$SENTINEL_ASKPASS_FD"
    ;;
  *) exit 1 ;;
esac
