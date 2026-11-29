# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Probe of the entropy detector (`sentinel.policy.entropy`): how often does it leave a random
string of a given shape without any hit, with a partial hit, or with a full hit?

Written for the claims audit of SAFETY.md (P6-02, 2026-11-29). Offline, seeded, counts only:
every string is generated at run time and none is printed. The detector is heuristic; this
script measures its misses and changes nothing.

    uv run python scripts/probe_entropy.py [N] [SEED]      (defaults: 20000, 7)
"""

from __future__ import annotations

import random
import string
import sys

from sentinel.policy import entropy as E

N = int(sys.argv[1]) if len(sys.argv) > 1 else 20_000
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 7
LOW, UP, DIG = string.ascii_lowercase, string.ascii_uppercase, string.digits
SHAPES = [
    ("44 chars A-Za-z0-9+/", LOW + UP + DIG + "+/", 44),
    ("43 chars A-Za-z0-9_- (token_urlsafe(32))", LOW + UP + DIG + "_-", 43),
    ("40 chars A-Za-z0-9", LOW + UP + DIG, 40),
    ("32 chars A-Za-z0-9", LOW + UP + DIG, 32),
    ("20 chars A-Za-z0-9", LOW + UP + DIG, 20),
    ("19 chars A-Za-z0-9", LOW + UP + DIG, 19),
    ("32 chars a-z0-9", LOW + DIG, 32),
    ("64 chars a-z0-9", LOW + DIG, 64),
    ("32 chars A-Z0-9", UP + DIG, 32),
    ("32 chars A-Z2-7 (base32)", UP + "234567", 32),
    ("65 hex chars (above 64)", "0123456789abcdef", 65),
    ("66 hex chars (above 64)", "0123456789abcdef", 66),
    ("40 hex chars (id-shaped)", "0123456789abcdef", 40),
]

print(f"MIN_TOKEN_CHARS={E.MIN_TOKEN_CHARS} MAX_WORD_COVERAGE={E.MAX_WORD_COVERAGE} "
      f"MIN_CLASS_CHANGE_RATIO={E.MIN_CLASS_CHANGE_RATIO} seed={SEED} n={N}")
rng = random.Random(SEED)
for label, alphabet, length in SHAPES:
    none = partial = full = 0
    for _ in range(N):
        token = "".join(rng.choice(alphabet) for _ in range(length))
        text = f"the value is {token} today.\n"
        start = text.index(token)
        end = start + length
        spans = list(E.entropy_spans(text))
        covered = sum(max(0, min(e, end) - max(s, start)) for s, e in spans)
        if covered == 0:
            none += 1
        elif covered >= length:
            full += 1
        else:
            partial += 1
    print(f"{label}: no hit {none} ({100 * none / N:.2f} %), partial {partial} "
          f"({100 * partial / N:.2f} %), full {full} ({100 * full / N:.2f} %)")
