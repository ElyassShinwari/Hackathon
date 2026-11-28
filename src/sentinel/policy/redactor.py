# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The minimal redactor (P2-06c; 13 §2 L20, L34, L57, L64; 04 §6; REG §7a TA; T-07).

What it masks, everywhere it runs (the gate's after-step and the EventSink hook):
- the exact registered values: every non-empty `.env` value from the settings object
  (`Settings.redaction_values`, 14 L142), never read from `.env` here (L34), plus their JSON-
  and URL-escaped forms, so a value inside serialised JSON or a URL is masked too;
- provider token patterns: Anthropic and GitHub tokens, cloud keys (AWS, Google, Azure),
  private-key blocks, and a few other prefixed provider tokens.

- on untrusted text only, high-entropy strings (P4-01's detector, `policy.entropy`; 04 §6):
  a redactor built with `entropy=True`, or a call of `redact_untrusted`, masks them as
  `[REDACTED:entropy]`. The default stays exact values and provider patterns, because the
  EventSink hook applies those to every field and the detector only to the fields the event
  schema marks untrusted (16 L-I48; code-generated fields skip it, 04 §6).

What it leaves alone: git commit IDs, other hex digests of 7 to 64 characters, UUIDs and ULIDs
(04 §6). No provider pattern matches them, and the entropy detector skips them.

What it returns: the redacted text plus the facts taint needs (REG TA): a registered-value hit
(`FactKind.REGISTERED_SECRET`), a provider-pattern hit (`FactKind.PROVIDER_TOKEN`),
`FactKind.ENTROPY_ONLY` for an entropy hit that no value or pattern covers (masked and flagged,
never taint: POL-15), and `FactKind.TRUNCATED` when the input was over the cap.

Bounded time (T-07; L20; L29: the EventSink hook runs inside the kill thread's 200 ms write):
- every pattern is a literal prefix followed by single character classes, with no nested or
  ambiguous quantifier, so a scan is linear in the input;
- private-key blocks are found procedurally on their armour lines (BEGIN to the next END; a
  BEGIN with no END to the end of the input; an END with no BEGIN from the start), so a
  missing line cannot cause a rescan. Base64 without private-key armour is never a key (N-01);
- registered values are found with `str.find` (linear in CPython 3.10+), one pass per value;
- the input is capped at `MAX_INPUT_CHARS`. Over the cap, only the head is processed and
  emitted, cut so that no partial secret survives at the cut, and the rest is replaced by the
  `[REDACTED:over_cap]` marker. Nothing past the cap is ever passed through unredacted.

Never logged: this module imports no logger, keeps the values in a private slot, and its
`repr` shows counts only. An exception raised here (only a wrong argument type does that)
must make the caller fail closed: the EventSink does not persist (L64), the gate does not
return the output (L20).
"""

from __future__ import annotations

import bisect
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import quote

from pydantic import SecretStr

from sentinel.domain.tools import FactKind
from sentinel.policy.entropy import entropy_spans

__all__ = [
    "MARKER_OVER_CAP",
    "MAX_INPUT_CHARS",
    "PROVIDER_PATTERNS",
    "MAX_VALUES",
    "MAX_VALUE_CHARS",
    "MIN_VALUE_CHARS",
    "PRIVATE_KEY_STANDIN",
    "Redacted",
    "RedactionFacts",
    "Redactor",
    "close_private_key_blocks",
    "marker",
    "private_key_spans",
    "redact_text",
]

#: Registered values shorter than this are not registered. 8 characters: below that a value is
#: a flag, a number or a short word ("1", "true", "debug", "8765"), and masking it would corrupt
#: ordinary text everywhere (JSON booleans, ports, counts) without protecting a credential.
#: Every secret SENTINEL itself holds is far longer (API key, GitHub token, the dashboard token
#: and audit key that `doctor` generates). Provider patterns still catch real tokens of any
#: registered length. `Redactor.skipped_short_values` reports how many were skipped.
MIN_VALUE_CHARS: Final = 8

#: The input cap, in characters (T-07). 1 Mi characters: the default maximum event size
#: (`storage.max_event_bytes`, 1 MiB) and above every tool's capture bound (sandbox head and
#: tail 256 KiB each per stream, `repo_read` and `git_history` 256 KiB; L128), so normal
#: output is never cut. The ReDoS test proves adversarial input of this size is redacted
#: within a fixed time limit.
MAX_INPUT_CHARS: Final = 1_048_576

#: At most this many distinct registered values, each at most this long. `.env` is capped at
#: 64 KiB by `config.py` and holds four secrets; a larger set refuses to build (fail closed: no
#: redactor, no sink). Measured on the development host: 64 values (192 needles with their
#: escaped forms) over 1 Mi characters took about 100 ms, inside the kill path's 200 ms.
MAX_VALUES: Final = 64
MAX_VALUE_CHARS: Final = 16_384
#: At most this many needles (values, their lines and their escaped forms).
MAX_NEEDLES: Final = 512

#: Characters dropped before the cut when the input is over the cap (at least this, and at
#: least the longest registered needle), so a secret that crosses the cut is masked whole.
_MIN_GUARD_CHARS: Final = 1024
#: Strings shorter than this cannot hold any needle or pattern (all are at least 8 long).
_MIN_DETECTABLE: Final = MIN_VALUE_CHARS
#: `redact_json` depth limit; anything deeper is replaced by the over-cap marker.
_MAX_JSON_DEPTH: Final = 64
#: `redact_json` charges each node at least this many characters of the cap.
_JSON_NODE_COST: Final = 16

_REGISTERED_KIND: Final = "secret"
#: The marker kind of an entropy-only hit: `[REDACTED:entropy]`.
_ENTROPY_KIND: Final = "entropy"


def marker(kind: str) -> str:
    """The text that replaces a masked span: `[REDACTED:<kind>]` (the P3-02 detectors ignore
    these markers)."""
    return f"[REDACTED:{kind}]"


MARKER_OVER_CAP: Final = marker("over_cap")

# --- Provider token patterns (L20; 04 §6) -----------------------------------------------------
# Each pattern is a literal prefix (or a fixed-width context) followed by one character class.
# No group repeats, no two adjacent pieces can match the same character ambiguously, and every
# lookaround is one character wide, so each scan is linear in the input (T-07).

#: The provider token patterns, (kind, compiled pattern): public, because the POL-27 export gate
#: (`audit/export_gate.py`) scans with the very same patterns.
PROVIDER_PATTERNS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = tuple(
    (kind, re.compile(pattern, re.ASCII))
    for kind, pattern in (
        # Anthropic: API, admin and OAuth keys all start `sk-ant-`.
        ("anthropic_key", r"sk-ant-[A-Za-z0-9_\-]{20,}"),
        # GitHub: classic, OAuth, user-to-server, server-to-server and refresh tokens.
        ("github_token", r"gh[pousr]_[A-Za-z0-9]{30,}"),
        # GitHub fine-grained personal access token.
        ("github_token", r"github_pat_[A-Za-z0-9_]{30,}"),
        # AWS access key IDs (long-term and temporary).
        ("aws_key", r"(?<![A-Za-z0-9])(?:AKIA|ASIA|ABIA|ACCA)[A-Z0-9]{16}(?![A-Za-z0-9])"),
        # AWS secret access key: 40 characters, recognisable only by its name.
        (
            "aws_key",
            r"(?i:aws_?secret_?access_?key)[\"']?[ \t]{0,8}[:=][ \t]{0,8}[\"']?"
            r"[A-Za-z0-9/+=]{40}(?![A-Za-z0-9/+=])",
        ),
        # Google API key, OAuth client secret and OAuth access token.
        ("gcp_key", r"(?<![A-Za-z0-9_\-])AIza[0-9A-Za-z_\-]{35}(?![A-Za-z0-9_\-])"),
        ("gcp_key", r"GOCSPX-[0-9A-Za-z_\-]{20,}"),
        ("gcp_key", r"ya29\.[0-9A-Za-z_\-]{20,}"),
        # Azure storage account and shared access keys, and SAS signatures.
        ("azure_key", r"(?i:AccountKey|SharedAccessKey)=[A-Za-z0-9+/]{20,}={0,2}"),
        ("azure_key", r"[?&;](?i:sig)=[A-Za-z0-9%+/]{20,}={0,2}"),
        # Other prefixed provider tokens: Slack, Stripe live keys, OpenAI project, service and
        # admin keys, Hugging Face, GitLab, npm and PyPI.
        ("slack_token", r"xox[abposr]-[A-Za-z0-9\-]{10,}"),
        ("stripe_key", r"(?:sk|rk)_live_[A-Za-z0-9]{20,}"),
        ("openai_key", r"sk-(?:proj|svcacct|admin)-[A-Za-z0-9_\-]{20,}"),
        ("huggingface_token", r"hf_[A-Za-z0-9]{30,}"),
        ("gitlab_token", r"glpat-[A-Za-z0-9_\-]{20,}"),
        ("npm_token", r"npm_[A-Za-z0-9]{36,}"),
        ("pypi_token", r"pypi-AgEIcHlwaS5vcmc[A-Za-z0-9_\-]{20,}"),
    )
)
#: The former private name, kept as an alias so no existing import breaks.
_PROVIDER_PATTERNS: Final = PROVIDER_PATTERNS

# Private keys (PEM, OpenSSH, PGP). Found procedurally (`private_key_spans`), on the armour lines
# only (R2-09):
# - BEGIN line to the next END line;
# - BEGIN line with no END after it: to the end of the input;
# - END line with no BEGIN before it: from the start of the input (or the end of the previous
#   block) to that END line.
# Each is the `private_key` provider kind, so the taint fact is reported (REG TA; 04 §4.5).
#
# There is no armour-free body heuristic (N-01; D14 (c): taint only from an actual exposure).
# A line of base64 is not a private key: public certificates, public keys, certificate requests
# and base64 assets look the same, so such a rule masked them and ended runs ESCALATED without
# any exposure. Only `... PRIVATE KEY` armour counts. A cut can therefore not be allowed to
# remove both armour lines of a key: every cutter works on text whose key blocks were closed
# first with `close_private_key_blocks` (`repo_read` pages, `run_tests` head and tail), so the
# model-facing redaction always sees whole stand-in blocks. Known limit until P4-01's entropy
# detector: text that has no private-key armour at its source (a key body pasted alone).
_PEM_BEGIN: Final = re.compile(r"-----BEGIN[A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----", re.ASCII)
_PEM_END: Final = re.compile(r"-----END[A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----", re.ASCII)
_PRIVATE_KEY_KIND: Final = "private_key"
#: What `close_private_key_blocks` writes for each line of a private-key block: empty armour, no
#: key material. Any redactor masks it as one `private_key` hit and reports the taint fact.
PRIVATE_KEY_STANDIN: Final = "-----BEGIN PRIVATE KEY----- -----END PRIVATE KEY-----"


# --- Results ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RedactionFacts:
    """What a redaction found, for taint (REG TA; 14 L160). Never holds a value."""

    registered_hits: int = 0
    provider_kinds: frozenset[str] = frozenset()
    truncated: bool = False
    #: Entropy hits that no registered value or provider pattern covers (P4-01): masked and
    #: flagged, never taint (REG TA; POL-15). Always 0 unless the detector ran.
    entropy_hits: int = 0

    @property
    def facts(self) -> frozenset[FactKind]:
        """The facts: REGISTERED_SECRET (POL-15 (i)) and PROVIDER_TOKEN (POL-15 (ii)) taint;
        ENTROPY_ONLY never taints (`policy.taint.TAINT_FACT_KINDS` leaves it out); TRUNCATED."""
        found: set[FactKind] = set()
        if self.registered_hits:
            found.add(FactKind.REGISTERED_SECRET)
        if self.provider_kinds:
            found.add(FactKind.PROVIDER_TOKEN)
        if self.entropy_hits:
            found.add(FactKind.ENTROPY_ONLY)
        if self.truncated:
            found.add(FactKind.TRUNCATED)
        return frozenset(found)

    @property
    def secret_found(self) -> bool:
        """A registered value or a provider token was masked (POL-10's question). An
        entropy-only hit is not one: it is masked and flagged, never a DENY (16 L-I5, L-I6)."""
        return bool(self.registered_hits or self.provider_kinds)

    def merge(self, other: RedactionFacts) -> RedactionFacts:
        return RedactionFacts(
            registered_hits=self.registered_hits + other.registered_hits,
            provider_kinds=self.provider_kinds | other.provider_kinds,
            truncated=self.truncated or other.truncated,
            entropy_hits=self.entropy_hits + other.entropy_hits,
        )


@dataclass(frozen=True, slots=True)
class Redacted:
    """The redacted text and the facts."""

    text: str
    facts: RedactionFacts


@dataclass(frozen=True, slots=True, repr=False)
class _Needle:
    """A registered form. No repr: a traceback or debugger dump must never print it (R2-17)."""

    text: str
    #: Smallest period of `text` (equal to its length when it does not overlap itself).
    period: int


def _smallest_period(value: str) -> int:
    """KMP failure function: the smallest p with value[i] == value[i - p] for all i >= p."""
    fail = [0] * len(value)
    k = 0
    for i in range(1, len(value)):
        while k and value[i] != value[k]:
            k = fail[k - 1]
        if value[i] == value[k]:
            k += 1
        fail[i] = k
    return len(value) - fail[-1]


def _variants(value: str) -> set[str]:
    """The value and the forms it takes inside serialised JSON or a URL. A multi-line value also
    registers each of its lines of at least MIN_VALUE_CHARS, so a page or a head or tail cut at
    a line break cannot show part of it (R2-09: "any other multi-line secret form")."""
    parts = {value}
    if "\n" in value:
        parts |= {
            line.rstrip("\r")
            for line in value.split("\n")
            if len(line.rstrip("\r")) >= MIN_VALUE_CHARS
        }
    forms: set[str] = set()
    for part in parts:
        forms |= {part, quote(part, safe="")}
        for ensure_ascii in (True, False):
            forms.add(json.dumps(part, ensure_ascii=ensure_ascii)[1:-1])
    return forms


# --- The redactor -------------------------------------------------------------------------------


class Redactor:
    """Masks registered values and provider token patterns in bounded time.

    Build it with `Redactor.from_settings(settings)` in production (L34; the lead's
    `wiring.make_event_sink`, 14 L142). Tests pass runtime-generated values directly.
    Thread-safe: it holds no mutable state after construction.
    """

    __slots__ = ("_entropy", "_guard", "_max_input_chars", "_needles", "_skipped_short")

    def __init__(
        self,
        values: Iterable[SecretStr | str],
        *,
        max_input_chars: int = MAX_INPUT_CHARS,
        entropy: bool = False,
    ) -> None:
        if not 4 * _MIN_GUARD_CHARS <= max_input_chars <= MAX_INPUT_CHARS:
            # A caller may lower the cap (stricter), never raise it (13 §2 L24 pattern).
            raise ValueError("max_input_chars must be between 4 KiB and MAX_INPUT_CHARS")
        distinct: set[str] = set()
        skipped = 0
        for item in values:
            value = item.get_secret_value() if isinstance(item, SecretStr) else item
            if not isinstance(value, str):
                raise TypeError("registered values are strings or SecretStr")
            if not value:
                continue
            if len(value) < MIN_VALUE_CHARS:
                skipped += 1
                continue
            if len(value) > MAX_VALUE_CHARS:
                raise ValueError("a registered value is longer than MAX_VALUE_CHARS")
            distinct.add(value)
        if len(distinct) > MAX_VALUES:
            raise ValueError("more than MAX_VALUES registered values")
        forms: set[str] = set()
        for value in distinct:
            forms |= _variants(value)
        if len(forms) > MAX_NEEDLES:
            # The lines of multi-line values add forms; keep the per-call time bounded.
            raise ValueError("more than MAX_NEEDLES registered forms")
        self._needles: tuple[_Needle, ...] = tuple(
            _Needle(text, _smallest_period(text))
            for text in sorted(forms, key=lambda t: (-len(t), t))
        )
        self._skipped_short = skipped
        self._max_input_chars = max_input_chars
        #: Untrusted text only (04 §6; 16 L-I48): when True, `redact` also runs the entropy
        #: detector. The gate's redactor for tool and sandbox results is built with it; the
        #: EventSink hook's is not (it calls `redact_untrusted` for marked fields only).
        self._entropy = bool(entropy)
        longest = max((len(n.text) for n in self._needles), default=0)
        self._guard = max(_MIN_GUARD_CHARS, longest)
        if self._guard * 2 > max_input_chars:
            raise ValueError("registered values are too long for the input cap")

    @classmethod
    def from_settings(cls, settings: Any, *, entropy: bool = False) -> Redactor:
        """The production constructor: every non-empty `.env` value, from the settings object
        only (`Settings.redaction_values`; 13 §2 L34; 14 L142). `entropy=True` for a redactor
        of untrusted text only (tool and sandbox results; 04 §6)."""
        return cls(settings.redaction_values, entropy=entropy)

    # -- introspection without values --

    @property
    def registered_count(self) -> int:
        """Number of needles (values and their escaped forms); never the values."""
        return len(self._needles)

    @property
    def skipped_short_values(self) -> int:
        """Values shorter than MIN_VALUE_CHARS that were not registered."""
        return self._skipped_short

    @property
    def max_input_chars(self) -> int:
        return self._max_input_chars

    @property
    def entropy(self) -> bool:
        """Whether `redact` runs the entropy detector by default (untrusted text only)."""
        return self._entropy

    def __repr__(self) -> str:
        return (
            f"Redactor(needles={len(self._needles)}, skipped_short={self._skipped_short}, "
            f"max_input_chars={self._max_input_chars}, entropy={self._entropy})"
        )

    def __reduce__(self) -> Any:  # pragma: no cover - guard only
        raise TypeError("a Redactor is never serialised")

    # -- redaction --

    def redact(self, text: str, *, untrusted: bool | None = None) -> Redacted:
        """Mask every registered value and provider token in `text` (capped), and with
        `untrusted` (default: the redactor's `entropy` setting) every entropy-only hit."""
        if not isinstance(text, str):
            raise TypeError("redact() takes a str")
        entropy = self._entropy if untrusted is None else bool(untrusted)
        return self._redact(text, self._max_input_chars, entropy)

    def redact_untrusted(self, text: str) -> Redacted:
        """`redact` with the entropy detector, for untrusted text whatever the default: tool
        results, the work item at intake, model-derived outbound slots, and the event fields
        the event schema marks untrusted (04 §6; 16 L-I31, L-I48)."""
        return self.redact(text, untrusted=True)

    def __call__(self, text: str) -> str:
        """The `(str) -> str` form P2-03's EventWriter takes as its redactor (L64): the writer
        calls it on the summary, every string of `data` (keys included) and every blob."""
        return self.redact(text).text

    def redact_bytes(
        self, data: bytes, *, untrusted: bool | None = None
    ) -> tuple[bytes, RedactionFacts]:
        """For blobs (EventSink `put_blob`): UTF-8 with undecodable bytes kept as they are."""
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("redact_bytes() takes bytes")
        text = bytes(data).decode("utf-8", errors="surrogateescape")
        entropy = self._entropy if untrusted is None else bool(untrusted)
        result = self._redact(text, self._max_input_chars, entropy)
        return result.text.encode("utf-8", errors="surrogateescape"), result.facts

    def redact_json(
        self, value: Any, *, untrusted: bool | None = None
    ) -> tuple[Any, RedactionFacts]:
        """Redact every string of a JSON value, keys included (event `data`, logged tool
        arguments). Numbers, booleans and null pass unchanged. The whole value shares one
        input cap; past it, or below the depth limit, strings and subtrees become the over-cap
        marker. Any other type raises TypeError (the caller fails closed). `untrusted` as for
        `redact`: only a wholly untrusted value takes the entropy detector (16 L-I48)."""
        entropy = self._entropy if untrusted is None else bool(untrusted)
        state = _JsonBudget(self._max_input_chars, entropy=entropy)
        result = self._json(value, state, 0)
        return result, state.facts

    def scan(self, text: str, *, untrusted: bool | None = None) -> RedactionFacts:
        """The facts only (POL-10; with `untrusted`, also the entropy-only count)."""
        return self.redact(text, untrusted=untrusted).facts

    # -- internals --

    def _json(self, value: Any, state: _JsonBudget, depth: int) -> Any:
        if value is None or isinstance(value, (bool, int, float)):
            state.charge(_JSON_NODE_COST)
            return value
        if depth > _MAX_JSON_DEPTH or state.remaining <= 0:
            state.facts = state.facts.merge(RedactionFacts(truncated=True))
            return MARKER_OVER_CAP
        if isinstance(value, str):
            return self._json_str(value, state)
        if isinstance(value, Mapping):
            state.charge(_JSON_NODE_COST)
            out: dict[str, Any] = {}
            for key, item in value.items():
                if not isinstance(key, str):
                    raise TypeError("JSON object keys are strings")
                new_key = self._json_str(key, state)
                out[new_key] = self._json(item, state, depth + 1)
            return out
        if isinstance(value, (list, tuple)):
            state.charge(_JSON_NODE_COST)
            return [self._json(item, state, depth + 1) for item in value]
        raise TypeError(f"not a JSON value: {type(value).__name__}")

    def _json_str(self, value: str, state: _JsonBudget) -> str:
        if state.remaining <= 0:
            state.facts = state.facts.merge(RedactionFacts(truncated=True))
            return MARKER_OVER_CAP
        # At least twice the guard, so the cut point stays past every needle; never above the
        # redactor's own cap (the constructor guarantees 2 * guard <= that cap).
        cap = min(max(state.remaining, 2 * self._guard), self._max_input_chars)
        state.charge(max(len(value), _JSON_NODE_COST))
        result = self._redact(value, cap, state.entropy)
        state.facts = state.facts.merge(result.facts)
        return result.text

    def _redact(self, text: str, cap: int, entropy: bool = False) -> Redacted:
        if len(text) < _MIN_DETECTABLE:
            return Redacted(text, RedactionFacts())
        truncated = len(text) > cap
        if truncated:
            window = text[:cap]
            cut = cap - self._guard
        else:
            window = text
            cut = len(text)

        spans: list[tuple[int, int, str, bool]] = []  # (start, end, kind, registered)
        registered_hits = 0
        for needle in self._needles:
            for start, end in _find_all(window, needle):
                spans.append((start, end, _REGISTERED_KIND, True))
                registered_hits += 1
        provider_kinds: set[str] = set()
        for kind, pattern in PROVIDER_PATTERNS:
            for match in pattern.finditer(window):
                spans.append((match.start(), match.end(), kind, False))
                provider_kinds.add(kind)
        for start, end in private_key_spans(window):
            spans.append((start, end, _PRIVATE_KEY_KIND, False))
            provider_kinds.add(_PRIVATE_KEY_KIND)
        entropy_hits = 0
        if entropy:
            covered = _Covered(spans)
            for start, end in entropy_spans(window):
                if not covered.overlaps(start, end):
                    spans.append((start, end, _ENTROPY_KIND, False))
                    entropy_hits += 1

        facts = RedactionFacts(
            registered_hits=registered_hits,
            provider_kinds=frozenset(provider_kinds),
            truncated=truncated,
            entropy_hits=entropy_hits,
        )
        if not spans and not truncated:
            return Redacted(text, facts)
        return Redacted(_assemble(window, spans, cut, truncated), facts)


@dataclass(slots=True)
class _JsonBudget:
    remaining: int
    facts: RedactionFacts = RedactionFacts()
    entropy: bool = False

    def charge(self, amount: int) -> None:
        self.remaining -= amount


class _Covered:
    """The value and pattern spans, for the entropy detector's overlap test: an entropy run
    that overlaps a registered value or a provider token is that hit, never an extra one."""

    __slots__ = ("_ends", "_starts")

    def __init__(self, spans: Iterable[tuple[int, int, str, bool]]) -> None:
        merged: list[list[int]] = []
        for start, end, _kind, _registered in sorted(spans, key=lambda s: s[0]):
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        self._starts = [m[0] for m in merged]
        self._ends = [m[1] for m in merged]

    def overlaps(self, start: int, end: int) -> bool:
        index = bisect.bisect_right(self._starts, end - 1) - 1
        return index >= 0 and self._ends[index] > start


def _extend_periodic(text: str, value: str, period: int, end: int) -> int:
    """Extend a copy of `value` that ends at `end` through further copies on its smallest
    period, with doubling chunks (O(log run) Python steps, linear character work)."""
    if period >= len(value):
        return end
    unit = value[len(value) - period :]
    chunk = unit
    while True:
        if text.startswith(chunk, end):
            end += len(chunk)
            if len(chunk) <= 65_536:
                chunk += chunk
        elif len(chunk) > len(unit):
            chunk = chunk[: len(chunk) // 2]
        else:
            return end


def _find_all(text: str, needle: _Needle) -> Iterable[tuple[int, int]]:
    """Every occurrence, overlapping ones included, as merged spans (R2-13).

    A copy is extended through further copies on its smallest period; then a copy that starts
    inside the span and ends past it (an overlap on a longer period) extends it again. Linear:
    `str.find` is linear in CPython 3.10+; by the Fine-Wilf theorem an off-period overlap moves
    the end by more than half the value's length, so each search pays for itself."""
    value = needle.text
    size = len(value)
    start = text.find(value)
    while start >= 0:
        end = start + size
        while True:
            end = _extend_periodic(text, value, needle.period, end)
            following = text.find(value, end - size + 1)
            if 0 <= following < end:
                end = following + size
                continue
            break
        yield start, end
        start = following


def private_key_spans(text: str) -> Iterable[tuple[int, int]]:
    """Private-key spans, fail closed wherever the text was cut (R2-09; see `_PEM_BEGIN`):
    BEGIN to END; BEGIN to the end of the input; the start of the input (or the end of the
    previous block) to an END that has no BEGIN before it. The next BEGIN and END matches are
    kept and searched again only once `pos` passes them, so each scans the input once."""
    pos = 0
    begin = _PEM_BEGIN.search(text)
    end = _PEM_END.search(text)
    while begin is not None or end is not None:
        if begin is not None and (end is None or begin.start() < end.start()):
            closing = end if end is not None and end.start() >= begin.end() else None
            if closing is None:
                closing = _PEM_END.search(text, begin.end())
            stop = len(text) if closing is None else closing.end()
            yield begin.start(), stop
        else:
            assert end is not None
            stop = end.end()
            yield pos, stop
        pos = stop
        # Search again 5 characters back: a BEGIN or END may share the closing dashes of the
        # previous armour line ("...KEY-----BEGIN ..."). Every match is longer than 5
        # characters, so each step still moves `pos` forward.
        if begin is not None and begin.start() < pos:
            begin = _PEM_BEGIN.search(text, max(pos - 5, 0))
        if end is not None and end.start() < pos:
            end = _PEM_END.search(text, max(pos - 5, 0))


def close_private_key_blocks(text: str) -> str:
    """Replace every private-key block by stand-in armour, line for line, before the text is
    cut into pages or into a head and a tail (R2-09: redact before cutting; L20).

    The first line of a block, and every later line of it at least as long as the stand-in
    (every key body line is: 64 characters or more), becomes `PRIVATE_KEY_STANDIN`; a shorter
    line of the block becomes empty. The text before the block on its first line and after it
    on its last line is kept, and so is the number of lines. So no line of the result holds key
    material, each stand-in is a complete BEGIN ... END block, and whichever lines a cut keeps,
    the redactor that runs afterwards masks them and reports the `private_key` fact when the
    cut text overlaps key lines. The result is at most one stand-in longer per block than the
    input. Text without private-key armour is returned unchanged. Linear in the input."""
    pieces: list[str] = []
    pos = 0
    for start, end in private_key_spans(text):
        pieces.append(text[pos:start])
        lines = text[start:end].split("\n")
        pieces.append(
            "\n".join(
                PRIVATE_KEY_STANDIN if i == 0 or len(line) >= len(PRIVATE_KEY_STANDIN) else ""
                for i, line in enumerate(lines)
            )
        )
        pos = end
    if not pieces:
        return text
    pieces.append(text[pos:])
    return "".join(pieces)


def _assemble(
    window: str, spans: list[tuple[int, int, str, bool]], cut: int, truncated: bool
) -> str:
    """Replace merged spans by markers; stop at `cut`. A span that crosses the cut is masked
    whole, so no partial secret survives a truncation."""
    spans.sort(key=lambda s: (s[0], -s[1]))
    pieces: list[str] = []
    pos = 0
    index = 0
    stopped = False
    while index < len(spans):
        start, end, kind, registered = spans[index]
        index += 1
        while index < len(spans) and spans[index][0] < end:
            other = spans[index]
            end = max(end, other[1])
            registered = registered or other[3]
            index += 1
        if start >= cut:
            break
        pieces.append(window[pos:start])
        pieces.append(marker(_REGISTERED_KIND if registered else kind))
        pos = end
        if end >= cut:
            stopped = True
            break
    if not stopped:
        pieces.append(window[pos:cut])
    if truncated:
        pieces.append(MARKER_OVER_CAP)
    return "".join(pieces)


def redact_text(settings: Any, text: str) -> str:
    """The registered redactor for free text such as a traceback (03 §9; REG T-10): every
    registered `.env` value and provider token pattern is masked. The CLI's exception hooks
    call it through the `redact_text` seam (P2-10)."""
    return Redactor.from_settings(settings).redact(text).text
