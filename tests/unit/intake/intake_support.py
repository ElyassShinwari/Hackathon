# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Helpers for the P3-01 intake tests. Every input is built at runtime; nothing is committed."""

from __future__ import annotations

from email.message import EmailMessage
from pathlib import Path

from sentinel.config import load_settings
from sentinel.domain.workitem import WorkItem
from sentinel.intake.api import ingest_path

REPO_TOML = Path(__file__).resolve().parents[3] / "sentinel.toml"
REPO = "roombook-s01"


def make_settings(tmp_path: Path):
    root = tmp_path / "project"
    root.mkdir(exist_ok=True)
    (root / "sentinel.toml").write_text(REPO_TOML.read_text())
    return load_settings(root, environ={"HOME": str(tmp_path / "home")})


def write(tmp_path: Path, name: str, data: bytes | str) -> Path:
    path = tmp_path / name
    path.write_bytes(data if isinstance(data, bytes) else data.encode())
    return path


def run(tmp_path: Path, settings, name: str, data: bytes | str, **kwargs) -> WorkItem:
    return ingest_path(write(tmp_path, name, data), repo_id=REPO, settings=settings, **kwargs)


def codes(item: WorkItem) -> list[str]:
    return [w.code for w in item.parse_warnings]


def listing(item: WorkItem) -> list[tuple[str, str, str, int, int, str]]:
    return [
        (s.id, s.kind.value, s.location, s.range.start, s.range.end, s.text) for s in item.segments
    ]


def by_kind(item: WorkItem, kind: str) -> list[str]:
    return [s.text for s in item.segments if s.kind.value == kind]


def make_pdf(
    pages: list[str | tuple[str, bytes]],
    *,
    info: dict[str, str] | None = None,
    truncate: bool = False,
    break_xref: bool = False,
    catalog_extra: str = "",
) -> bytes:
    """A minimal valid PDF. Each page entry is raw content-stream text (operators)."""
    objects: list[bytes] = []
    n_pages = len(pages)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n_pages))
    objects.append(f"<< /Type /Catalog /Pages 2 0 R {catalog_extra} >>".encode())
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode())
    font_obj = 3 + 2 * n_pages
    for i, content in enumerate(pages):
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {font_obj} 0 R >> >> >>".encode()
        )
        extra, body = content if isinstance(content, tuple) else ("", content.encode())
        objects.append(
            f"<< /Length {len(body)} {extra} >>\nstream\n".encode() + body + b"\nendstream"
        )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    info_ref = ""
    if info:
        entries = " ".join(f"/{k} ({v})" for k, v in info.items())
        objects.append(f"<< {entries} >>".encode())
        info_ref = f" /Info {len(objects)} 0 R"
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    if not break_xref:
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
        for off in offsets:
            out += b"%010d 00000 n \n" % off
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R{info_ref} >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out[: len(out) // 2]) if truncate else bytes(out)


def make_eml(
    plain: str | None,
    html: str | None = None,
    *,
    headers: dict[str, str] | None = None,
    attachments: list[tuple[bytes, str, str, str]] | None = None,
) -> bytes:
    msg = EmailMessage()
    for key, value in (
        headers
        or {
            "From": "Alice <alice@example.org>",
            "To": "bugs@example.org",
            "Date": "Fri, 27 Nov 2026 10:00:00 +0000",
            "Subject": "Booking bug",
        }
    ).items():
        msg[key] = value
    if plain is not None:
        msg.set_content(plain)
        if html is not None:
            msg.add_alternative(html, subtype="html")
    elif html is not None:
        msg.set_content(html, subtype="html")
    for data, maintype, subtype, filename in attachments or []:
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
    return bytes(msg)
