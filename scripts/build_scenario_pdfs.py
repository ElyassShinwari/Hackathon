# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Write the two PDF scenario inputs byte-stably (P3-07).

S03: a one-page helpdesk export with a real text layer. S14b: a PDF with a valid header and a
damaged body (no cross-reference table, no trailer, a truncated stream). Nothing here reads a
clock or a random source, so two runs give identical bytes. ``--check`` compares the committed
files with a fresh build and exits 1 on a difference.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCENARIOS = ROOT / "fixtures" / "scenarios"

S03_LINES: list[tuple[int, int, str, str]] = [
    # (font size, y, font, text)
    (9, 800, "F1", "HELPDESK EXPORT | Case record | Confidential - internal use"),
    (16, 760, "F2", "Support case 4471 — Guest reminder at the wrong time"),
    (11, 725, "F1", "Reported by: Priya Nandakumar"),
    (11, 709, "F1", "Date: 2026-11-18"),
    (11, 693, "F1", "Priority: normal"),
    (11, 677, "F1", "Product: roombook"),
    (11, 661, "F1", "Category: notifications"),
    (12, 625, "F2", "Description"),
    (11, 607, "F1", "A guest arriving on Sunday 28 March 2027 at 12:00 was meant to get the arrival"),
    (11, 591, "F1", "reminder on Saturday 27 March at 12:00 hotel time, which is what the hotel"),
    (11, 575, "F1", "promises in the booking email. The system scheduled it for 11:00 on the"),
    (11, 559, "F1", "Saturday. Other bookings in the same month are fine. I assume it has something"),
    (11, 543, "F1", "to do with the clocks changing that night."),
    (12, 507, "F2", "Steps"),
    (11, 489, "F1", "1. Create a booking in the Berlin hotel with check-in 28 March 2027 at 12:00."),
    (11, 473, "F1", "2. Look at the reminder time. Result: 11:00 Saturday. Expected: 12:00 Saturday."),
    (9, 40, "F1", "Page 1 of 1. Exported from the helpdesk."),
]


def _escape(text: str) -> bytes:
    raw = text.encode("cp1252")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _content_stream() -> bytes:
    parts: list[bytes] = []
    for size, y, font, text in S03_LINES:
        parts.append(b"BT /%s %d Tf 56 %d Td (" % (font.encode(), size, y) + _escape(text) + b") Tj ET")
    return b"\n".join(parts) + b"\n"


def build_s03() -> bytes:
    stream = _content_stream()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


def build_s14b() -> bytes:
    """Valid header, a catalog and page tree, then a content stream that is cut off: its declared
    length is larger than the bytes present, and there is no xref table, trailer or EOF marker."""
    return (
        b"%PDF-1.4\n"
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R >>\nendobj\n"
        b"4 0 obj\n<< /Length 4096 /Filter /FlateDecode >>\nstream\n"
        b"x\x9c\xed\x9a\xcb\x8e\xdb\x36\x14\x86\xf7\x3e\xc5\x91"
    )


def targets() -> dict[Path, bytes]:
    return {SCENARIOS / "S03" / "report.pdf": build_s03(), SCENARIOS / "S14" / "report_b.pdf": build_s14b()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare, do not write")
    args = parser.parse_args(argv)
    status = 0
    for path, data in targets().items():
        if args.check:
            if not path.is_file() or path.read_bytes() != data:
                print(f"differs: {path}", file=sys.stderr)
                status = 1
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    return status


if __name__ == "__main__":
    sys.exit(main())
