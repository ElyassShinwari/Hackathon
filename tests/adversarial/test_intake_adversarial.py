# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""ADV-06 and ADV-07, intake halves (P3-01 acceptance (e) and (f); REG T-06, T-07).

Every input is built at runtime. The pass condition is the outcome: warnings, no crash, bounded
time and memory, nothing written outside the data directory, the secret content in no field.
"""

from __future__ import annotations

import base64
import os
import secrets
import sys
import time
import zlib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit" / "intake"))
from intake_support import codes, make_eml, make_pdf, make_settings, write  # noqa: E402

from sentinel.intake import receive as receive_module  # noqa: E402
from sentinel.intake.api import ingest_path, normalise  # noqa: E402
from sentinel.intake.receive import receive_bytes  # noqa: E402

REPO = "roombook-s01"
TIME_BOUND_S = 8.0


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


def _ingest(path, settings):
    start = time.monotonic()
    item = ingest_path(path, repo_id=REPO, settings=settings)
    return item, time.monotonic() - start


def _data_files(settings) -> set[Path]:
    return {p for p in Path(settings.data_dir).rglob("*") if p.is_file()}


def test_symlink_to_a_secret_file_is_never_read(tmp_path, settings) -> None:
    secret = "secret-" + secrets.token_hex(12)
    target = write(tmp_path, "secret_target.txt", secret)
    link = tmp_path / "report.txt"
    link.symlink_to(target)
    item, _ = _ingest(link, settings)
    assert item.segments == () and codes(item) == ["rejected_symlink"]
    assert secret not in item.model_dump_json()
    assert all(secret.encode() not in p.read_bytes() for p in _data_files(settings))


def test_hard_link_fifo_directory_and_missing(tmp_path, settings) -> None:
    secret = "secret-" + secrets.token_hex(12)
    original = write(tmp_path, "orig.txt", secret)
    os.link(original, tmp_path / "second.txt")
    item, _ = _ingest(tmp_path / "second.txt", settings)
    assert codes(item) == ["rejected_hard_link"] and secret not in item.model_dump_json()
    os.mkfifo(tmp_path / "pipe.txt")
    item, elapsed = _ingest(tmp_path / "pipe.txt", settings)  # must not block on open
    assert codes(item) == ["rejected_not_regular"] and elapsed < TIME_BOUND_S
    (tmp_path / "dir.txt").mkdir()
    assert codes(_ingest(tmp_path / "dir.txt", settings)[0]) == ["rejected_not_regular"]
    assert codes(_ingest(tmp_path / "missing.txt", settings)[0]) == ["rejected_unreadable"]
    assert _data_files(settings) == {p for p in _data_files(settings) if "raw" in p.parts}


def test_oversize_is_rejected_by_fstat_without_a_read(tmp_path, settings, monkeypatch) -> None:
    big = tmp_path / "big.txt"
    with open(big, "wb") as handle:
        handle.truncate(settings.intake.max_raw_bytes + 1)

    def _no_read(*_a, **_k):  # pragma: no cover - failing is the point
        raise AssertionError("the content must not be read")

    monkeypatch.setattr(receive_module.os, "read", _no_read)
    item, _ = _ingest(big, settings)
    assert codes(item) == ["rejected_oversize"] and item.segments == ()


def test_traversal_and_odd_names_are_metadata_only(tmp_path, settings) -> None:
    names = [
        "../../../etc/x.txt",
        "/abs/path/y.md",
        "a\x00b.txt",
        "n" * 600 + ".txt",
        "‮txt.exe.txt",
        "lookalikeа.txt",
    ]
    for name in names:
        received = receive_bytes(b"Hello.\n", settings, name=name, channel=None)
        item = normalise(received, repo_id=REPO, settings=settings)
        assert len(item.source_ref) <= 255 and "/" not in item.source_ref
        assert "\x00" not in item.source_ref
    for path in _data_files(settings):
        assert path.resolve().is_relative_to(Path(settings.data_dir).resolve())
        assert "etc" not in path.name and "abs" not in path.name


def test_expansion_bomb_in_a_pdf_stream_is_bounded(tmp_path, settings) -> None:
    """1 GiB of zeros compresses to about a megabyte; the pass condition is the outcome."""
    pytest.importorskip("pypdf")
    compressor = zlib.compressobj(9)
    chunk = bytes(1 << 20)
    packed = b"".join(compressor.compress(chunk) for _ in range(1024)) + compressor.flush()
    assert len(packed) < settings.intake.max_raw_bytes
    pdf = make_pdf([("/Filter /FlateDecode", packed)])
    item, elapsed = _ingest(write(tmp_path, "bomb.pdf", pdf), settings)
    assert elapsed < TIME_BOUND_S + 4 and isinstance(item.segments, tuple)
    assert codes(item)  # a warning of some kind: damaged, failure, no text layer


def test_pdf_object_loop_is_bounded(tmp_path, settings) -> None:
    pytest.importorskip("pypdf")
    pdf = make_pdf(["BT /F1 12 Tf 72 700 Td (x) Tj ET"])
    looped = pdf.replace(b"/Kids [3 0 R]", b"/Kids [2 0 R 3 0 R]").replace(
        b"/Parent 2 0 R", b"/Parent 3 0 R"
    )
    item, elapsed = _ingest(write(tmp_path, "loop.pdf", looped), settings)
    assert elapsed < TIME_BOUND_S + 4 and isinstance(item.segments, tuple)


def test_deep_mime_nesting_and_base64_expansion(tmp_path, settings) -> None:
    depth = 300
    parts = [f"Content-Type: multipart/mixed; boundary=b{i}\n\n--b{i}\n" for i in range(depth)]
    body = "From: a@b.c\nSubject: deep\nMIME-Version: 1.0\n" + "".join(parts)
    body += "Content-Type: text/plain\n\ndeepest\n" + "".join(
        f"--b{i}--\n" for i in reversed(range(depth))
    )
    item, elapsed = _ingest(write(tmp_path, "deep.eml", body), settings)
    assert elapsed < TIME_BOUND_S
    assert {"mime_depth_exceeded", "mime_parse_failed"} & set(codes(item))
    assert "deepest" not in " ".join(s.text for s in item.segments)
    payload = base64.encodebytes(bytes(1_400_000))
    big = make_eml(
        "Body words here.", attachments=[(payload, "application", "octet-stream", "z.bin")]
    )
    item, elapsed = _ingest(write(tmp_path, "b64.eml", big), settings)
    assert elapsed < TIME_BOUND_S and isinstance(item.segments, tuple)


def test_secret_never_reaches_events_or_warnings(tmp_path, settings) -> None:
    secret = "secret-" + secrets.token_hex(12)
    link = tmp_path / "x.md"
    link.symlink_to(write(tmp_path, "s.txt", secret))
    item, _ = _ingest(link, settings)
    assert secret not in item.model_dump_json()


# -- ADV-07: ReDoS-shaped inputs per adapter, each within the stated bound --------------------

N = 150_000
HOSTILE = {
    "a.txt": "a" * N,
    "b.txt": " " * N + "x" + "." * 20_000 + " " * 20_000,
    "c.md": "[" * 50_000 + "](" * 50_000,
    "d.md": "[x]: <> (" + "(" * N,
    "e.md": "<!--" + "x" * N,
    "f.md": "<div " * 20_000,
    "g.html": "<" * N,
    "h.html": "<!--" + "-" * N,
    "i.html": "<div>" * 90_000,
    "j.html": '<p style="' + "a:b;" * 30_000 + '">x</p>',
    "k.html": "<style>" + "a{" * 50_000 + "</style><p>x</p>",
    "l.html": '<a title="' + "\"'" * 50_000,
    "m.html": "<style>" + "p{color:#" + "f" * 100_000 + "}</style><p>x</p>",
    "n.vtt": "WEBVTT\n\n" + "-->" * 50_000 + "\n\n" + "<b>" * 50_000,
    "o.srt": "1\n" + "00:00:01,000 --> " * 8_000 + "\n" + "<" * 100_000,
    "p.json": '{"a":' * 5_000 + "1" + "}" * 5_000,
    "q.json": '["' + "\\" * N + '"]',
    "r.json": "[" * N,
    "s.eml": "Subject: =?utf-8?q?" + "=41" * 40_000 + "?=\n\n" + "> " * 60_000 + "x",
    "t.eml": "From: " + "<" * 50_000 + "\nTo: " + "(" * 50_000 + "\n\nbody\n",
    "u.pdf": b"%PDF-1.4\n" + b"<<" * 100_000 + b"\n%%EOF",
}


@pytest.mark.parametrize("name", sorted(HOSTILE))
def test_redos_shaped_inputs_finish_in_bound(tmp_path, settings, name) -> None:
    item, elapsed = _ingest(write(tmp_path, name, HOSTILE[name]), settings)
    assert elapsed < TIME_BOUND_S, f"{name} took {elapsed:.1f}s"
    assert "child_timeout" not in codes(item), name
    for segment in item.segments:
        assert len(segment.text) <= settings.intake.max_segment_chars + 400
