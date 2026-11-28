# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The entropy detector that `redactor.py` calls (P4-01; 13 §2 L20; 04 §6; REG §7a TA; 16 L-I6,
L-I31, L-I48; T-07).

It finds secret-looking strings that no exact registered value and no provider token pattern
names: a long run of key-alphabet characters with a high Shannon entropy and the character-class
mixing of random text. What a hit means is decided by the caller, never here:

- an entropy-only hit is masked and flagged and raises risk, and it **never taints** (REG TA:
  "Entropy-only redactor hits are redacted and flagged, never taint"; POL-15);
- in the diff it is a flag only, never masked, so the verified diff stays exactly what was
  verified (16 L-I6, L-I48; 13 §2 L66);
- at intake it masks the span and records a run-level flag; it never marks the segment as
  flagged and never counts for D14 (a) (16 L-I31; 15 L-F27).

It runs on untrusted text only (tool results, the work item at intake, model-derived outbound
slots, the diff, and the event fields the event schema marks untrusted, L-I48). It never runs on
code-generated fields, and it never reports an ID (04 §6 "IDs are not entropy hits"):

- git object IDs and every other hex digest of 7 to 64 characters (SHA-1, SHA-256, HMAC chain
  values, evidence hashes, nonces and permit IDs, which SENTINEL makes as 32 hex characters);
- UUIDs (any case, with or without the dashes);
- ULIDs (run and item IDs, `domain.grammars.ULID_RE`), in either case.

Thresholds are planning defaults in code (brief P4-01 item 6), checked against the fixture
corpus and S13 by `tests/unit/test_entropy.py`: a candidate is at least `MIN_TOKEN_CHARS` long,
holds a letter and a digit, changes character class often (`MIN_CLASS_CHANGE_RATIO`), and its
entropy reaches `entropy_threshold(len)`. A hex-only run is a candidate only above the digest
range (more than 64 characters).

Bounded time (T-07; L20): one pass of a single-character-class pattern finds the candidates,
and each candidate is measured in time linear in its length, so a scan is linear in the input.
The redactor caps the input before it calls this module.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterator
from typing import Final

from sentinel.domain.workitem import Flag, FlagCategory, FlagLocation, FlagLocationKind, FlagSource

__all__ = [
    "ENTROPY_FLAG_RULE",
    "MAX_WORD_COVERAGE",
    "MIN_CLASS_CHANGE_RATIO",
    "MIN_TOKEN_CHARS",
    "entropy_flag",
    "entropy_spans",
    "entropy_threshold",
    "hunk_entropy_flag",
    "is_entropy_hit",
    "is_id_like",
    "shannon_bits",
]

#: The shortest candidate, in characters (planning default). Shorter random strings cannot be
#: told apart from identifiers, words and short IDs reliably.
MIN_TOKEN_CHARS: Final = 20
#: Above this many characters, a candidate is measured on its first `_MEASURE_CHARS` only; a run
#: that long is still masked whole.
_MEASURE_CHARS: Final = 4096
#: The entropy a candidate must reach, in bits per character: `_ENTROPY_FACTOR * log2(len)`,
#: never above `_ENTROPY_CEILING` (planning defaults). Random text over a 64-symbol alphabet
#: reaches about 0.9 of the largest entropy its length allows; words, paths and identifiers stay
#: well below it.
_ENTROPY_FACTOR: Final = 0.82
_ENTROPY_CEILING: Final = 4.2
#: Hex-only candidates (over 64 characters) need this many bits per character (of 4 possible).
_HEX_ENTROPY: Final = 3.4
#: The share of neighbouring character pairs that change class (lower, upper, digit, other):
#: about 0.65 for random base64, 0.47 for random hex, far lower for snake_case words and paths.
MIN_CLASS_CHANGE_RATIO: Final = 0.3
#: The largest share of a candidate that word-like fragments may cover (a capitalised or
#: lower-case word, an acronym or a number, each of 4+ characters). Paths, snake_case,
#: kebab-case and camelCase names are mostly words; random text is not. One calibration run
#: (P4-01, local, 2,000 runtime tokens per shape): recall 0.91 for 20 random alphanumerics,
#: 0.93 to 0.98 for longer base64 and alphanumeric shapes, 1.0 for long hex; on the repository's
#: own text 13 hits in 563 text files, none in `fixtures/` (branch names and document paths in
#: review notes). Planning defaults, re-set from measurements.
MAX_WORD_COVERAGE: Final = 0.5
_WORD_RE: Final = re.compile(r"[A-Z]?[a-z]{3,}|[A-Z]{4,}(?![a-z])|[0-9]{4,}", re.ASCII)

#: Candidates: runs of the key alphabets (base64, base64url, hex), padding included. One
#: character class with a single quantifier, matched without overlap: linear (T-07).
_CANDIDATE_RE: Final = re.compile(r"[A-Za-z0-9+/_\-]{20,}={0,2}", re.ASCII)  # MIN_TOKEN_CHARS
_HEX_RE: Final = re.compile(r"[0-9A-Fa-f]+", re.ASCII)
_UUID_RE: Final = re.compile(
    r"[0-9A-Fa-f]{8}-?[0-9A-Fa-f]{4}-?[0-9A-Fa-f]{4}-?[0-9A-Fa-f]{4}-?[0-9A-Fa-f]{12}", re.ASCII
)
#: A ULID in either case (Crockford base32, first character 0-7), as SENTINEL makes them.
_ULID_RE: Final = re.compile(r"[0-7][0-9A-HJKMNP-TV-Za-hjkmnp-tv-z]{25}", re.ASCII)
#: The rule a run-level entropy flag is located at (see `entropy_flag`).
ENTROPY_FLAG_RULE: Final = "POL-10"


def _hex_digest_like(token: str) -> bool:
    """A hex digest or object ID: 7 to 64 hex characters (04 §6)."""
    return 7 <= len(token) <= 64 and _HEX_RE.fullmatch(token) is not None


def is_id_like(token: str) -> bool:
    """True for the ID formats that are never entropy hits (04 §6): hex digests of 7 to 64
    characters, UUIDs and ULIDs. Also for a run of such IDs joined by `-`, `_` or `/` (a
    `base...head` range or a blob path), as each part is an ID."""
    stripped = token.rstrip("=")
    if _hex_digest_like(stripped) or _UUID_RE.fullmatch(stripped) or _ULID_RE.fullmatch(stripped):
        return True
    parts = [p for p in re.split(r"[-_/]", stripped) if p]
    if len(parts) > 1 and all(
        _hex_digest_like(p) or _UUID_RE.fullmatch(p) or _ULID_RE.fullmatch(p) or len(p) < 7
        for p in parts
    ):
        return any(len(p) >= 7 for p in parts)
    return False


def shannon_bits(token: str) -> float:
    """The Shannon entropy of `token`'s characters, in bits per character."""
    if not token:
        return 0.0
    size = len(token)
    return -sum((n / size) * math.log2(n / size) for n in Counter(token).values())


def entropy_threshold(length: int) -> float:
    """The entropy a candidate of `length` characters must reach (planning default)."""
    return min(_ENTROPY_CEILING, _ENTROPY_FACTOR * math.log2(max(length, 2)))


#: Each candidate character to its class letter (lower, upper, digit, other); candidates are
#: ASCII by `_CANDIDATE_RE`. Runs of one class are then counted by one regex (P4-01r L1: C speed).
_CLASS_TABLE: Final = str.maketrans(
    {
        **{chr(c): "a" for c in range(ord("a"), ord("z") + 1)},
        **{chr(c): "A" for c in range(ord("A"), ord("Z") + 1)},
        **{chr(c): "0" for c in range(ord("0"), ord("9") + 1)},
        **{c: "_" for c in "+/_-="},
    }
)
_CLASS_RUN_RE: Final = re.compile(r"a+|A+|0+|_+|[^aA0_]+")


def _class_change_ratio(token: str) -> float:
    """The share of neighbouring pairs that change class: (runs - 1) / (length - 1)."""
    if len(token) < 2:
        return 0.0
    runs = sum(1 for _ in _CLASS_RUN_RE.finditer(token.translate(_CLASS_TABLE)))
    return (runs - 1) / (len(token) - 1)


def _word_coverage(token: str) -> float:
    """The share of `token` covered by word-like fragments of 4+ characters (linear)."""
    if not token:
        return 0.0
    covered = sum(m.end() - m.start() for m in _WORD_RE.finditer(token))
    return covered / len(token)


def _without_ids(body: str) -> str:
    """`body` with its ID parts (hex digests, UUIDs, ULIDs between `-`, `_` or `/`) removed, so
    `sentinel/<ULID>` or `blobs/<sha256>` is judged on what remains, and a secret joined to an
    ID (`<secret>/<ULID>`) is still judged on the secret. Linear."""
    if len(body) > _MEASURE_CHARS:
        return body
    parts = re.split(r"([-_/])", body)
    kept: list[str] = []
    removed = False
    for part in parts:
        if len(part) >= 7 and (_hex_digest_like(part) or _ULID_RE.fullmatch(part)):
            removed = True
            continue
        kept.append(part)
    return "".join(kept).strip("-_/") if removed else body


def is_entropy_hit(token: str) -> bool:
    """Whether one candidate run is a secret-looking string (see the module docstring)."""
    body = token.rstrip("=")
    if len(body) < MIN_TOKEN_CHARS or is_id_like(body):
        return False
    body = _without_ids(body)
    if len(body) < MIN_TOKEN_CHARS:
        return False
    sample = body[:_MEASURE_CHARS]
    if _HEX_RE.fullmatch(body) is not None:
        # Hex beyond the digest range: a hex-encoded key or blob (stricter than a digest).
        return shannon_bits(sample) >= _HEX_ENTROPY
    if not any(c.isdigit() for c in sample) or not any(c.isalpha() for c in sample):
        return False
    if _class_change_ratio(sample) < MIN_CLASS_CHANGE_RATIO:
        return False
    if _word_coverage(sample) > MAX_WORD_COVERAGE:
        return False
    return shannon_bits(sample) >= entropy_threshold(len(sample))


def entropy_spans(text: str) -> Iterator[tuple[int, int]]:
    """The (start, end) spans of `text` that are entropy hits, in order. Linear in `text`."""
    for match in _CANDIDATE_RE.finditer(text):
        if is_entropy_hit(match.group(0)):
            yield match.start(), match.end()


def entropy_flag(flag_id: str) -> Flag:
    """The run-level flag of an entropy-only hit (16 L-I31; 15 L-F27): category
    `entropy_secret`, source `entropy_redaction`. The Flag contract has no run-level location,
    so it is located at the rule `POL-10` (the secret scan this detector serves); a rule
    location never counts for D14 (a) (`FlagLocation.counts_for_d14a`), never marks a segment,
    and raises the deterministic risk to medium (`policy.risk`). A run-level location kind is
    requested from the lead (14 L182 pattern)."""
    return Flag(
        id=flag_id,
        category=FlagCategory.ENTROPY_SECRET,
        location=FlagLocation(kind=FlagLocationKind.RULE, ref=ENTROPY_FLAG_RULE),
        source=FlagSource.ENTROPY_REDACTION,
    )


def hunk_entropy_flag(flag_id: str, hunk_ref: str) -> Flag:
    """The flag of an entropy-only hit in the diff (16 L-I6): located at its hunk (`f1/h2`), so
    the PR body lists it by category and location; never counted for D14 (a)."""
    return Flag(
        id=flag_id,
        category=FlagCategory.ENTROPY_SECRET,
        location=FlagLocation(kind=FlagLocationKind.HUNK, ref=hunk_ref),
        source=FlagSource.ENTROPY_REDACTION,
    )
