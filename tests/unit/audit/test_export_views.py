# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The export gate's normalised and hex views (RT-REC-20, RT-REC-21) and the masking rule
(RT-REC-22), at the function level. The value is generated at runtime; nothing here is a
credential (CLAUDE.md rule 2)."""

from __future__ import annotations

import random

import pytest

from sentinel.audit import export_gate as gate


def value() -> str:
    rng = random.Random(4010)
    return "V" + "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789")
                         for _ in range(30))


def spellings(v: str) -> dict[str, str]:
    raw = v.encode()
    zw = "​"
    return {
        "percent-twice": "".join(f"%25{b:02X}" for b in raw),
        "u-escapes-then-percent": "".join(f"\\u0025{b:02x}" for b in raw),
        "html-hex-entities": "".join(f"&#x{b:x};" for b in raw),
        "html-entity-of-an-escape": "".join(f"&#92;u{b:04x}" for b in raw),
        "zero-width-inside-percent": "".join(f"%{b:02x}{zw}" for b in raw),
        "combining-marks": "".join(c + "́" for c in v),
        "math-bold-letters": "".join(
            chr(0x1D400 + ord(c) - 65) if "A" <= c <= "Z" else c for c in v
        ),
        "octal-escapes": "".join(f"\\{b:03o}" for b in raw),
        "braced-u": "".join(f"\\u{{{b:x}}}" for b in raw),
    }


@pytest.mark.parametrize("form", sorted(spellings("x" * 31)))
def test_the_normalised_view_holds_the_plain_value(form: str) -> None:
    v = value()
    text = f"note {spellings(v)[form]} end"
    assert v not in text
    assert v in gate._normalised(text), form


@pytest.mark.parametrize(
    "form",
    ["{:02x}:", "{:02X} ", "0x{:02x},", "0X{:02X}, ", "\\x{:02x}", "%{:02x}", "{:02x}-"],
)
def test_the_hex_view_joins_hex_with_any_separator(form: str) -> None:
    v = value()
    text = "dump: " + "".join(form.format(b) for b in v.encode()) + " done"
    needles = gate._hex_needles([v])
    assert gate._hex_hits(text, needles) == ["value:hex"]


def test_a_long_hex_value_is_found_in_the_hex_view_in_any_case() -> None:
    key = "".join(random.Random(7).choice("0123456789abcdef") for _ in range(64))
    spaced = " ".join(key[i : i + 2].upper() for i in range(0, 64, 2))
    assert "value:registered" in gate._hex_hits(f"k: {spaced}", gate._hex_needles([key]))


def test_plain_text_is_its_own_normalised_view() -> None:
    text = "# report\n\nall checks passed; 100% of 12 tests, nothing to do\n"
    assert gate._normalised(text) is text


def test_control_characters_of_a_decoded_view_become_line_breaks() -> None:
    assert gate._normalised("a\\tb\\u001bc") == "a\nb\nc"


def test_a_registered_value_is_never_masked() -> None:
    v = value()
    folded = tuple(n.lower() for _rule, n in gate._needles([v]))
    proofs = gate._Proofs(True, None, frozenset(), registered=folded)
    assert not proofs.may_mask(f"aa{v}bb")
    assert not proofs.may_mask(v.encode().hex())
    assert proofs.may_mask("0" * 64)
