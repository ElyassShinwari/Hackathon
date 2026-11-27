# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The HMAC chain and its canonical JSON (14 L82; P2-03 acceptance (o), (p)).

The canonical vectors are fixed byte strings with no key; P2-17 reuses them. HMAC tests use a key
generated at runtime and recompute with stdlib `hmac`.
"""

from __future__ import annotations

import hashlib
import hmac

import pytest
from pydantic import SecretStr

from sentinel.audit.chain import MIN_KEY_BYTES, Chain, ChainKeyError, canonical_event_bytes
from sink_support import new_key

# (input fields, expected canonical bytes). `hash` is always dropped.
CANONICAL_VECTORS = [
    ({}, b"{}"),
    ({"hash": "ignored"}, b"{}"),
    ({"b": 1, "a": 2}, b'{"a":2,"b":1}'),
    ({"z": {"y": 1, "x": [3, 2, 1]}, "a": None}, b'{"a":null,"z":{"x":[3,2,1],"y":1}}'),
    ({"t": True, "f": False, "n": 0}, b'{"f":false,"n":0,"t":true}'),
    ({"s": "café ☃"}, '{"s":"café ☃"}'.encode()),
    ({"s": 'q"\\\n'}, b'{"s":"q\\"\\\\\\n"}'),
    ({"d": "0.42", "seq": 7}, b'{"d":"0.42","seq":7}'),
]


@pytest.mark.parametrize(("fields", "expected"), CANONICAL_VECTORS)
def test_canonical_vectors(fields: dict, expected: bytes) -> None:
    assert canonical_event_bytes(fields) == expected


def test_canonical_refuses_nan_and_infinity() -> None:
    for bad in (float("nan"), float("inf")):
        with pytest.raises(ValueError):
            canonical_event_bytes({"x": bad})


@pytest.mark.parametrize("bad", [None, b"", b"x" * (MIN_KEY_BYTES - 1), "short", 123])
def test_no_key_or_a_short_key_does_not_construct(bad: object) -> None:
    with pytest.raises(ChainKeyError):
        Chain(bad)  # type: ignore[arg-type]


def test_key_forms_agree_and_never_print() -> None:
    key = new_key()
    assert Chain(key).genesis("system") == Chain(key.encode()).genesis("system")
    assert Chain(SecretStr(key)).genesis("system") == Chain(key).genesis("system")
    assert key not in repr(Chain(key))


def test_hash_recomputes_with_stdlib_hmac() -> None:
    key = new_key()
    chain = Chain(key)
    prev = chain.genesis("01HZZZZZZZZZZZZZZZZZZZZZZZ")
    fields = {"seq": 1, "prev_hash": prev, "summary": "x", "hash": "0" * 64}
    expected = hmac.new(
        key.encode(), prev.encode("ascii") + canonical_event_bytes(fields), hashlib.sha256
    ).hexdigest()
    assert chain.hash_fields(fields) == expected
    assert chain.verify_fields({**fields, "hash": expected})
    assert not chain.verify_fields({**fields, "hash": "1" * 64})


def test_same_input_same_hash_one_field_changes_it() -> None:
    chain = Chain(new_key())
    prev = chain.genesis("system")
    a = {"seq": 1, "prev_hash": prev, "summary": "x"}
    assert chain.hash_fields(a) == chain.hash_fields(dict(a))
    assert chain.hash_fields(a) != chain.hash_fields({**a, "summary": "y"})
    assert chain.hash_fields(a) != chain.hash_fields({**a, "seq": 2})


def test_genesis_differs_between_traces_and_keys() -> None:
    chain = Chain(new_key())
    assert chain.genesis("system") != chain.genesis("01HZZZZZZZZZZZZZZZZZZZZZZZ")
    assert chain.genesis("a") == chain.genesis("a")
    assert Chain(new_key()).genesis("system") != chain.genesis("system")


def test_fingerprint_is_short_stable_and_key_specific() -> None:
    key = new_key()
    fp = Chain(key).fingerprint()
    assert len(fp) == 16 and fp == Chain(key).fingerprint()
    assert fp != Chain(new_key()).fingerprint()
    assert key not in fp
