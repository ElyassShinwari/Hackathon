# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The HMAC hash chain of every trace (04 §9; 13 §2 L34; 14 L82, L185).

The rule, in one place, so that P2-17's `trace verify` recomputes exactly what the writer wrote:

- **Canonical JSON.** The event is dumped in JSON mode (enums as their values, timestamps as
  `YYYY-MM-DDTHH:MM:SS.mmmZ`, decimals as strings) and every field except `hash` is kept. The
  mapping is encoded with sorted keys at every level, separators `,` and `:` with no spaces,
  UTF-8 with non-ASCII characters written as themselves (no `\\u` escapes), and NaN and infinity
  refused. Integers are decimal; booleans and null are `true`, `false`, `null`. That is
  `sentinel.domain.common.canonical_json_bytes`; this module only drops `hash`.
- **Hash.** `hash = HMAC-SHA-256(key, ascii(prev_hash) || canonical JSON)`, lowercase hex. The
  `prev_hash` is also inside the canonical JSON. It is always 64 hex characters, so the
  concatenation is unambiguous.
- **Genesis.** The first `prev_hash` of a trace is
  `HMAC-SHA-256(key, "sentinel/trace-genesis/v1" || 0x00 || trace_id)`, where the trace ID is the
  run ID, or `system` for the system trace, so no two traces share a chain.
- **Key fingerprint.** `HMAC-SHA-256(key, "sentinel/key-fingerprint/v1")`, first 16 hex characters
  (14 L185). It is public and reveals nothing about the key.
- **Anchor seal** (14 L184; P2-12b C-01). The SQLite anchor row of a trace carries an
  HMAC-SHA-256 under the audit key over the `ANCHOR_LABEL` constant, a zero byte and the
  canonical JSON of the trace ID, `seq`, `hash`, `final` and `rebuilt`. A head, a `final` flag
  or a `rebuilt` flag written without the key then no longer verifies. The event chain itself
  is unchanged.

There is no unchained mode: without a key of at least 32 bytes a `Chain` does not construct.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from typing import Any, Final

from pydantic import SecretStr

from sentinel.domain.common import canonical_json_bytes

MIN_KEY_BYTES: Final = 32
SYSTEM_TRACE_ID: Final = "system"
GENESIS_LABEL: Final = b"sentinel/trace-genesis/v1\x00"
FINGERPRINT_LABEL: Final = b"sentinel/key-fingerprint/v1"
FINGERPRINT_HEX_CHARS: Final = 16
ANCHOR_LABEL: Final = b"sentinel/anchor/v1\x00"


class ChainKeyError(ValueError):
    """No audit key, or one shorter than 32 bytes: the writer does not start (04 §9)."""


def canonical_event_bytes(fields: Mapping[str, Any]) -> bytes:
    """The canonical JSON of every event field except `hash` (see the module docstring)."""
    return canonical_json_bytes({k: v for k, v in fields.items() if k != "hash"})


class Chain:
    """Fills and checks `prev_hash` and `hash`. Holds the key; never prints or exposes it."""

    __slots__ = ("_key",)

    def __init__(self, key: SecretStr | bytes | str | None) -> None:
        if isinstance(key, SecretStr):
            key = key.get_secret_value()
        if isinstance(key, str):
            key = key.encode("utf-8")
        if not isinstance(key, bytes) or len(key) < MIN_KEY_BYTES:
            raise ChainKeyError(
                f"the audit key is missing or shorter than {MIN_KEY_BYTES} bytes; "
                "the event writer does not start without it"
            )
        self._key = key

    def __repr__(self) -> str:
        return "Chain(key=<hidden>)"

    def _mac(self, message: bytes) -> str:
        return hmac.new(self._key, message, hashlib.sha256).hexdigest()

    def genesis(self, trace_id: str) -> str:
        """The first `prev_hash` of the trace `trace_id` (a run ID, or `system`)."""
        return self._mac(GENESIS_LABEL + trace_id.encode("utf-8"))

    def fingerprint(self) -> str:
        """Truncated HMAC of a fixed label; goes into `run.created` (14 L185)."""
        return self._mac(FINGERPRINT_LABEL)[:FINGERPRINT_HEX_CHARS]

    def hash_fields(self, fields: Mapping[str, Any]) -> str:
        """The `hash` of an event given as a JSON-mode dict that holds `prev_hash`."""
        prev_hash = fields["prev_hash"]
        if not isinstance(prev_hash, str):
            raise TypeError("prev_hash must be a string")
        return self._mac(prev_hash.encode("ascii") + canonical_event_bytes(fields))

    def anchor_mac(
        self, trace_id: str, seq: int, head_hash: str | None, final: bool, rebuilt: bool
    ) -> str:
        """The keyed seal of a trace's SQLite anchor row (14 L184; see the module docstring)."""
        body = canonical_json_bytes(
            {
                "trace_id": trace_id,
                "seq": int(seq),
                "hash": head_hash,
                "final": bool(final),
                "rebuilt": bool(rebuilt),
            }
        )
        return self._mac(ANCHOR_LABEL + body)

    def anchor_ok(
        self,
        trace_id: str,
        seq: int,
        head_hash: str | None,
        final: bool,
        rebuilt: bool,
        mac: object,
    ) -> bool:
        """Whether an anchor row's seal recomputes under this key (constant-time compare)."""
        return isinstance(mac, str) and hmac.compare_digest(
            mac, self.anchor_mac(trace_id, seq, head_hash, final, rebuilt)
        )

    def verify_fields(self, fields: Mapping[str, Any]) -> bool:
        """Whether the event's stored `hash` recomputes under this key."""
        stored = fields.get("hash")
        return isinstance(stored, str) and hmac.compare_digest(stored, self.hash_fields(fields))
