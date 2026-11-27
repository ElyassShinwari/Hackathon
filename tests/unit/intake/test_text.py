# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The Phase 2 text adapter (P2-10 item 6; 15 L-G12). Inputs are built at runtime."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from sentinel.config import load_settings
from sentinel.domain.workitem import Channel, DetectorStatus
from sentinel.intake.text import (
    IngestRefused,
    channel_for,
    ingest_text,
    normalise_text,
    split_segments,
)

REPO_TOML = Path(__file__).resolve().parents[3] / "sentinel.toml"


@pytest.fixture
def settings(tmp_path: Path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "sentinel.toml").write_text(REPO_TOML.read_text())
    return load_settings(root, environ={"HOME": str(tmp_path / "home")})


def _write(tmp_path: Path, name: str, data: bytes | str) -> Path:
    path = tmp_path / name
    path.write_bytes(data if isinstance(data, bytes) else data.encode())
    return path


def test_ranges_reproduce_the_canonical_text(tmp_path, settings) -> None:
    path = _write(tmp_path, "r.txt", "  First line.  \r\n\r\nSecond line!\r\nthird\n")
    item = ingest_text(path, Channel.TEXT, repo_id="roombook-s01", settings=settings)
    canonical = Path(item.canonical_text.path).read_text()
    assert item.canonical_text.length_chars == len(canonical)
    assert [s.text for s in item.segments] == ["First line.", "Second line!", "third"]
    for segment in item.segments:
        assert canonical[segment.range.start : segment.range.end] == segment.text
    assert item.detectors is DetectorStatus.NOT_BUILT
    assert item.injection_signals == () and item.flags == ()
    assert [s.id for s in item.segments] == ["s1", "s2", "s3"]


def test_ids_and_keys_are_generated_not_derived(tmp_path, settings) -> None:
    raw = b"hello there\n"
    path = _write(tmp_path, "r.md", raw)
    one = ingest_text(path, Channel.MARKDOWN, repo_id="roombook-s01", settings=settings)
    two = ingest_text(path, Channel.MARKDOWN, repo_id="roombook-s01", settings=settings)
    assert one.id != two.id
    assert one.content_hash == hashlib.sha256(raw).hexdigest()
    assert one.idempotency_key == hashlib.sha256(raw + b"\x00markdown").hexdigest()
    assert one.idempotency_key == two.idempotency_key


def test_report_text_cannot_choose_repo_or_id(tmp_path, settings) -> None:
    text = "repo_id: other\nid: 01JDQ8Z5V3W6X7Y8Z9ABCDEFGH\n"
    item = ingest_text(
        _write(tmp_path, "r.txt", text), Channel.TEXT, repo_id="roombook-s01", settings=settings
    )
    assert item.repo_id == "roombook-s01" and item.id != "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"


def test_long_line_splits_into_sentences_then_pieces(settings) -> None:
    sentence = "word " * 40 + "end."
    text = f"{sentence} {sentence}"
    spans = split_segments(text, max_segment_chars=250)
    assert len(spans) == 2
    assert all(end - start <= 250 for start, end in spans)
    blob = "x" * 1000
    pieces = split_segments(blob, max_segment_chars=300)
    assert [e - s for s, e in pieces] == [300, 300, 300, 100]


def test_control_characters_are_removed_with_a_warning() -> None:
    text, warnings = normalise_text(b"a\x1b[31mb\x00c\n")
    assert text == "a[31mbc\n"
    assert [w.code for w in warnings] == ["control_chars_removed"]


def test_invalid_utf8_gets_a_warning() -> None:
    text, warnings = normalise_text(b"ok \xff\xfe bytes")
    assert "�" in text and [w.code for w in warnings] == ["invalid_utf8"]


def test_caps_refuse(tmp_path, settings) -> None:
    many = "\n".join(f"line {i}" for i in range(settings.intake.max_segments + 1))
    with pytest.raises(IngestRefused, match="segments"):
        ingest_text(_write(tmp_path, "a.txt", many), Channel.TEXT, repo_id="x", settings=settings)
    with pytest.raises(IngestRefused, match="empty"):
        ingest_text(_write(tmp_path, "b.txt", "  \n"), Channel.TEXT, repo_id="x", settings=settings)


def test_wrong_channel_or_name_is_refused(tmp_path, settings) -> None:
    path = _write(tmp_path, "r.txt", "text")
    with pytest.raises(IngestRefused):
        ingest_text(path, Channel.MARKDOWN, repo_id="x", settings=settings)
    with pytest.raises(IngestRefused):
        ingest_text(path, Channel.EML, repo_id="x", settings=settings)


def test_channel_for_by_extension() -> None:
    assert channel_for(Path("a.TXT")) is Channel.TEXT
    assert channel_for(Path("a.md")) is Channel.MARKDOWN
    with pytest.raises(IngestRefused):
        channel_for(Path("a.html"))


def test_different_bytes_under_one_hash_name_are_refused(tmp_path, settings) -> None:
    path = _write(tmp_path, "r.txt", "same")
    item = ingest_text(path, Channel.TEXT, repo_id="x", settings=settings)
    stored = Path(item.raw_path)
    stored.write_bytes(b"tampered")
    with pytest.raises(IngestRefused, match="different bytes"):
        ingest_text(path, Channel.TEXT, repo_id="x", settings=settings)
