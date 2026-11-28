# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The checks the sanitiser calls but does not own (15 L-G31, L-E15).

P3-02 owns the flagged-span check and the free-text check; P3-12's verifier calls the same
ones. Until P3-02 merges both are absent (a no-op), and the secret scan falls back to a
Redactor with no registered values, which still masks provider token shapes (P2-06c).
The sanitiser keeps no copy of any definition: it calls whatever is installed here, and its
unit tests install fakes.

Each check takes the normalised slot text and returns True on a hit. A check that raises is
treated as a hit (fail closed): the slot is omitted.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from sentinel.policy.redactor import Redactor

TextCheck = Callable[[str], bool]


@dataclass(frozen=True, slots=True)
class Checks:
    #: P3-02's flagged-span check: True if the text holds a flagged span (step 8).
    flagged_span: TextCheck | None = None
    #: P3-02's free-text check: True on a hit, run on model-derived slots only (step 8b).
    free_text: TextCheck | None = None
    #: The secret scan: True if a secret or provider token is present (step 7).
    secret_scan: TextCheck | None = None


_default = Checks()
_FALLBACK_REDACTOR = Redactor(())


def secret_scan_from_redactor(redactor: Redactor) -> TextCheck:
    """Adapt the P2-06c redactor: a registered value or provider token counts as a hit."""

    def scan(text: str) -> bool:
        return redactor.scan(text).secret_found

    return scan


def fallback_secret_scan(text: str) -> bool:
    return _FALLBACK_REDACTOR.scan(text).secret_found


def install(checks: Checks) -> Checks:
    """Install the process-wide defaults (P3-14 at wiring; P3-02 for its two checks).
    Returns the previous value, so a test can restore it."""
    global _default
    previous, _default = _default, checks
    return previous


def current() -> Checks:
    return _default


def merged(checks: Checks | None) -> Checks:
    """`checks` (or the installed defaults), with the fallback secret scan filled in."""
    base = _default if checks is None else checks
    if base.secret_scan is None:
        base = replace(base, secret_scan=fallback_secret_scan)
    return base
