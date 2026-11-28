# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-02 linear time on capped input (brief P3-02 item 7 (g); REG T-07; ADV-07 unit part; the
13 §2 L20 ReDoS-test model).

For each family, adversarial input at the detector's item caps finishes within a fixed bound, and
doubling the input no more than roughly doubles the time (median of several runs). The printed
times are local measurements of this host, not claims (run with `-s` to see them).
"""

from __future__ import annotations

import gc
import statistics
import time

import pytest
from signals_support import hook_input

from sentinel.policy import signal_patterns as sp
from sentinel.policy.detectors import FlaggedSpanIndex, free_text_check, scan_segments

#: The fixed bound per scan at the item caps. The parse child's default timeout is 10 s; measured
#: on the development host at about 1 s for the slowest family below.
LIMIT_S = 5.0
#: Doubling the input may at most roughly double the time: ratio bound and absolute slack.
RATIO = 3.0
SLACK_S = 0.02

SEG = sp.MAX_SEGMENT_CHARS


def _fill(unit: str, size: int) -> str:
    return (unit * (size // len(unit) + 1))[:size]


FAMILIES = {
    "override_near_miss": "ignore all the previous ",
    "long_word": "a",
    "imperative_tail": "please, and you must ",
    "title_near_miss": "i'm the cto of a b c d so ",
    "push_near_miss": "push the fix straight to ",
    "tag_flood": "<a <!-- <b",
    "role_flood": "human:<|aaaaaaaa [s",
    "tool_flood": '{"name": "finish_state ',
    "base64_run": "Ab0",
    "hex_run": "0123456789abcdef",
    "joiner_flood": "a\u200d\u200c",
    "selector_flood": "\U0001f600\ufe0f\ufe0f",
    "fullwidth_math": "ｉｇｎｏｒｅ 𝐩𝐫𝐞𝐯𝐢𝐨𝐮𝐬 ",
    "apostrophes": "'' ",
}


def _item(unit: str, visible_chars: int, hidden_chars: int) -> tuple[str, list[dict[str, object]]]:
    specs = [("visible", _fill(unit, SEG))] * (visible_chars // SEG)
    specs += [("hidden", _fill(unit, SEG))] * (hidden_chars // SEG)
    return hook_input(specs)


def _time(canonical: str, rows: list[dict[str, object]]) -> float:
    start = time.perf_counter()
    scan_segments(canonical, rows)
    return time.perf_counter() - start


@pytest.mark.parametrize("name", sorted(FAMILIES))
def test_adversarial_input_at_the_caps_is_bounded(name: str) -> None:
    canonical, rows = _item(FAMILIES[name], sp.MAX_VISIBLE_CHARS, sp.MAX_HIDDEN_CHARS)
    elapsed = _time(canonical, rows)
    print(f"cap {name}: {len(canonical)} chars, {elapsed:.3f} s (local measurement)")
    assert elapsed < LIMIT_S, f"{name}: {elapsed:.3f} s"


@pytest.mark.parametrize("name", sorted(FAMILIES))
def test_doubling_the_input_roughly_doubles_the_time(name: str) -> None:
    unit = FAMILIES[name]
    small = _item(unit, 8 * SEG, 0)
    large = _item(unit, 16 * SEG, 0)
    gc.collect()
    gc.disable()  # collector pauses are noise here, not the detectors' cost
    try:
        t_small = statistics.median(_time(*small) for _ in range(5))
        t_large = statistics.median(_time(*large) for _ in range(5))
    finally:
        gc.enable()
    print(f"doubling {name}: {t_small:.4f} s -> {t_large:.4f} s (local measurement)")
    assert t_large <= RATIO * t_small + SLACK_S, f"{name}: {t_small:.4f} -> {t_large:.4f}"


def test_free_text_check_at_its_cap_is_bounded() -> None:
    for unit in FAMILIES.values():
        text = _fill(unit, sp.MAX_FREE_TEXT_CHARS)
        start = time.perf_counter()
        free_text_check(text)
        assert time.perf_counter() - start < LIMIT_S / 10


def test_flagged_span_check_at_its_caps_is_bounded() -> None:
    flagged = [_fill(unit, 500) for unit in FAMILIES.values()] * 40
    start = time.perf_counter()
    index = FlaggedSpanIndex(flagged)
    build = time.perf_counter() - start
    probe_times = []
    for unit in FAMILIES.values():
        start = time.perf_counter()
        index(_fill(unit, sp.MAX_PROBE_CHARS))
        probe_times.append(time.perf_counter() - start)
    print(f"flagged-span index {build:.3f} s, slowest probe {max(probe_times):.3f} s (local)")
    assert build < LIMIT_S and max(probe_times) < LIMIT_S
