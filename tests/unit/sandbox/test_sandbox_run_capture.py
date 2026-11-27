# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Bounded output capture (P2-05a acceptance (o); 03 §8; REG T-19; 05 §4 row 11; 14 L128):
multi-megabyte and non-UTF-8 output stay within the bound, keep head and tail, carry the
truncation mark and the total size, are cut only at line breaks, and never crash."""

from __future__ import annotations

import os
import random

from sandbox_fakes import FakeProcess

from sentinel.sandbox.capture import StreamCapture
from sentinel.sandbox.supervise import supervise

HEAD = 4096
TAIL = 4096


def _feed(data: bytes, chunk: int = 1000) -> StreamCapture:
    capture = StreamCapture(HEAD, TAIL)
    for start in range(0, len(data), chunk):
        capture.feed(data[start : start + chunk])
    return capture


def test_small_output_is_kept_whole() -> None:
    result = _feed(b"one\ntwo\nno newline at the end").result()
    assert result.head == "one\ntwo\nno newline at the end"
    assert result.tail == "" and not result.truncated and not result.non_utf8
    assert result.total_bytes == len(b"one\ntwo\nno newline at the end")


def test_output_just_over_the_head_is_kept_whole_when_nothing_is_dropped() -> None:
    data = b"".join(f"line {i}\n".encode() for i in range(700))
    assert HEAD < len(data) < HEAD + TAIL
    result = _feed(data).result()
    assert (result.head + result.tail).encode() == data
    assert not result.truncated


def test_multi_megabyte_output_keeps_head_and_tail_cut_at_line_breaks() -> None:
    lines = [
        f"line {i:07d} {'x' * random.Random(i).randint(0, 120)}\n".encode() for i in range(60_000)
    ]
    data = b"".join(lines)
    assert len(data) > 3 * 1024 * 1024
    capture = _feed(data, chunk=65536)
    result = capture.result()
    assert result.truncated and result.total_bytes == len(data)
    head, tail = result.head.encode(), result.tail.encode()
    assert len(head) <= HEAD and len(tail) <= TAIL
    assert data.startswith(head) and data.endswith(tail)
    assert head.endswith(b"\n")  # cut at a line break, no fragment
    assert tail.startswith(b"line ")  # starts right after a line break
    assert head.count(b"\n") > 10 and tail.count(b"\n") > 10


def test_a_partial_line_at_a_cut_is_dropped() -> None:
    data = b"a" * (HEAD + 10) + b"\n" + b"b" * (2 * TAIL) + b"\nlast line"
    result = _feed(data).result()
    assert result.truncated
    assert result.head == ""  # the first line never ends inside the head bound
    assert result.tail == "last line"  # the long middle line is dropped, the end is kept
    assert result.total_bytes == len(data)


def test_non_utf8_output_is_kept_safely_and_marked() -> None:
    rng = random.Random(7)
    noise = bytes(rng.randrange(256) for _ in range(300_000))
    result = _feed(b"start\n" + noise + b"\nend\n").result()
    assert result.non_utf8 and result.truncated
    assert result.head.startswith("start\n")
    assert result.tail.endswith("end\n")
    assert len(result.head.encode("utf-8", errors="surrogatepass")) <= 3 * HEAD


def test_line_break_cut_never_splits_a_utf8_character() -> None:
    data = ("é" * 3000 + "\n").encode() * 10
    result = _feed(data).result()
    assert not result.non_utf8
    assert set(result.head) <= {"é", "\n"} and set(result.tail) <= {"é", "\n"}


def test_supervision_reads_both_streams_incrementally_within_the_bound() -> None:
    big = b"".join(f"out {i}\n".encode() for i in range(400_000))  # about 4.6 MB
    process = FakeProcess(stdout=big, stderr=b"err \xff\xfe\n" * 1000, exit_code=1)
    outcome = supervise(
        process,
        timeout_s=30,
        head_bytes=HEAD,
        tail_bytes=TAIL,
        should_stop=lambda: False,
        wait_for_stop=lambda t: os.sched_yield(),
        kill=lambda: None,
        exit_grace_s=5,
    )
    assert outcome.exit_code == 1 and not outcome.killed
    assert outcome.stdout.total_bytes == len(big) and outcome.stdout.truncated
    assert outcome.stdout.tail.endswith("out 399999\n")
    assert outcome.stderr.non_utf8


def test_a_command_ending_while_a_stop_is_requested_is_cancelled() -> None:
    process = FakeProcess(stdout=b"done\n", exit_code=137)
    process.wait(timeout=5)  # it has already ended, as after an outside kill by label
    outcome = supervise(
        process,
        timeout_s=30,
        head_bytes=HEAD,
        tail_bytes=TAIL,
        should_stop=lambda: True,
        wait_for_stop=lambda t: None,
        kill=lambda: None,
        exit_grace_s=5,
    )
    assert outcome.cancelled and not outcome.killed and outcome.exit_code == 137
