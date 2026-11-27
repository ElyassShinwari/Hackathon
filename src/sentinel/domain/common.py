# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Base model, shared value types, IDs, canonical hashing and contract constants.

Everything here is a type, a constant or a small pure helper that every component must
compute identically (IDs, the permit request hash). Behaviour stays with the task that owns
it (13 §4 P2-02 constraints).
"""

from __future__ import annotations

import hashlib
import inspect
import json
import secrets
import time
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Final

from pydantic import AfterValidator, BaseModel, ConfigDict, PlainSerializer

from sentinel.domain.grammars import ULID_RE, matches

# --- Contract constants -----------------------------------------------------------------------

#: Lifetime spend cap in USD, never reset (D19; 14 L194 item 1). `config.py` may lower it with
#: `budget.lifetime_usd`; any higher value fails config load. Enforced by P2-04's reservation.
LIFETIME_CAP_USD: Final = Decimal("120")

#: Event schema version `v` (04 §9).
EVENT_SCHEMA_VERSION: Final = 1

#: POL-24 threshold: the third counted security DENY in one run escalates. A code constant,
#: shown but never configurable (REG §7a D14b; 15 L-E8).
POL24_THRESHOLD: Final = 3

#: The rules whose DENY can count toward POL-24 (REG §7a D14b). Whether a given DENY counts
#: also depends on who supplied the denied value (13 §2 L28); the gate decides that.
POL24_COUNTED_RULES: Final = frozenset(
    {"POL-01", "POL-02", "POL-03", "POL-04", "POL-05", "POL-06", "POL-11", "POL-12"}
)


# --- Base model --------------------------------------------------------------------------------


class ContractModel(BaseModel):
    """Base of every contract model: closed (unknown fields refused) and immutable.

    Immutability is shallow: a dict field (`GateRequest.arguments`, `Event.data`) can still be
    changed in place, so checks and hashes use the typed request models, never such a dict.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, validate_default=True)


# --- Time ---------------------------------------------------------------------------------------


def _to_utc_ms(value: datetime) -> datetime:
    # 04 §9: timestamps are UTC with millisecond precision. Naive times are refused, aware
    # times are converted, and sub-millisecond digits are dropped so that a value survives a
    # JSON round trip unchanged (the chain hashes the serialised form).
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware (UTC)")
    value = value.astimezone(UTC)
    return value.replace(microsecond=(value.microsecond // 1000) * 1000)


def _format_utc_ms(value: datetime) -> str:
    value = value.astimezone(UTC)
    return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"


#: A UTC timestamp with millisecond precision, serialised as `2026-11-27T18:00:00.000Z`.
UtcDatetime = Annotated[
    datetime,
    AfterValidator(_to_utc_ms),
    PlainSerializer(_format_utc_ms, return_type=str, when_used="json"),
]


def utc_now() -> datetime:
    """The current time as a contract timestamp (UTC, milliseconds)."""
    return _to_utc_ms(datetime.now(UTC))


def _non_negative(value: Decimal) -> Decimal:
    if value < 0:
        raise ValueError("amount must not be negative")
    return value


#: A non-negative USD amount. Decimal, never float, so budget sums do not drift.
Usd = Annotated[Decimal, AfterValidator(_non_negative)]


# --- IDs ----------------------------------------------------------------------------------------

_CROCKFORD: Final = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_ulid() -> str:
    """A new ULID: 48-bit millisecond time plus 80 CSPRNG bits (ID-01; REG T-26).

    IDs are generated, never derived from input. Used for work items and runs.
    """
    value = (time.time_ns() // 1_000_000) << 80 | secrets.randbits(80)
    chars = []
    for _ in range(26):
        chars.append(_CROCKFORD[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def is_ulid(value: str) -> bool:
    return matches(ULID_RE, value)


def branch_name(work_item_id: str) -> str:
    """`sentinel/<item ULID>`: the only branch-name form (ID-01; 03 §9; 04 POL-12)."""
    if not is_ulid(work_item_id):
        raise ValueError("branch names derive only from a work-item ULID")
    return f"sentinel/{work_item_id}"


#: File name of the data-directory instance ID, relative to the data directory (14 L183).
#: `doctor` creates it with a CSPRNG; a launch without a readable ID refuses (14 L187).
INSTANCE_ID_FILE: Final = "instance_id"


#: The STOP file, relative to the data directory (04 §7; 13 §2 L6, L29). `stop` writes it, the
#: kill thread watches it, `start_run` and `ingest` refuse while it exists, `rearm` refuses to
#: clear the flag while it exists.
STOP_FILE: Final = "STOP"


def new_instance_id() -> str:
    """128 CSPRNG bits as lowercase hex, the format `INSTANCE_ID_RE` accepts (14 L139, L183)."""
    return secrets.token_hex(16)


# --- Canonical form and the permit request hash -------------------------------------------------


def canonical_json_bytes(value: Any) -> bytes:
    """One canonical JSON encoding: sorted keys, no spaces, UTF-8, no NaN or infinity.

    Pydantic models are dumped in JSON mode first. Used for the permit request hash (14 L157)
    so that the gate, the sandbox, the forge and the tools compute the same value.
    """
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def request_hash(request: BaseModel) -> str:
    """SHA-256 over the canonical typed request: the argument hash a permit is bound to (L157)."""
    return sha256_hex(canonical_json_bytes(request))


# --- Small shared enums -------------------------------------------------------------------------


class Actor(StrEnum):
    """Who an event is attributed to (04 §9)."""

    AGENT = "agent"
    POLICY = "policy"
    SYSTEM = "system"
    OPERATOR = "operator"


class Requester(StrEnum):
    """Who started a gated action: the model or code (03 §3.1; 13 §2 L28)."""

    MODEL = "model"
    CODE = "code"


class Provenance(StrEnum):
    """Live or scripted (05 §1 rule 3; 13 §2 L48). Scripted output is never a reported result."""

    LIVE = "live"
    SCRIPTED = "scripted"


def public_surface(obj: object) -> frozenset[str]:
    """Every public name of an instance: methods, properties, callable and plain attributes,
    class and instance level (GATE-02 walks this on a constructed object, L18). Anything public
    that is not a contract method is a second path and fails the walk."""
    names = {name for name in dir(type(obj)) if not name.startswith("_")}
    names |= {name for name in getattr(obj, "__dict__", {}) if not name.startswith("_")}
    return frozenset(names)


def public_methods(cls: type) -> frozenset[str]:
    """Names of the public callables a class defines or inherits (GATE-02 walks these, L18)."""
    names = set()
    for name, member in inspect.getmembers(cls):
        if name.startswith("_"):
            continue
        if inspect.isfunction(member) or inspect.ismethod(member):
            names.add(name)
    return frozenset(names)
