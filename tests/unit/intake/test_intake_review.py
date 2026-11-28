# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Regression tests for the P3-01r review findings (H1 to H7, M1 to M10, L1 to L8)."""

from __future__ import annotations

import base64
import json
import random
import secrets
import sys
import time
from pathlib import Path

import pytest
from intake_support import by_kind, codes, make_eml, make_pdf, make_settings, run, write

from sentinel.domain.workitem import SegmentKind
from sentinel.intake import runner
from sentinel.intake.api import ingest_path, normalise, normalise_text
from sentinel.intake.limits import IntakeLimits
from sentinel.intake.receive import receive_path
from sentinel.killswitch.children import ProcessGroupRegistry
from sentinel.policy.redactor import Redactor


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


def _where(item, needle: str = "PAYLOAD") -> str:
    vis = any(needle in s.text for s in item.segments if s.kind.value != "hidden")
    hid = any(needle in s.text for s in item.segments if s.kind.value == "hidden")
    return "both" if vis and hid else "visible" if vis else "hidden" if hid else "absent"


def _pem(lines: int = 6) -> tuple[str, list[str]]:
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    rng = random.Random(secrets.randbits(64))
    body = ["".join(rng.choice(alphabet) for _ in range(64)) for _ in range(lines)]
    armour = "PRIVATE KEY-----"
    return "\n".join(["-----BEGIN " + armour, *body, "-----END " + armour]), body


# -- H1 ------------------------------------------------------------------------------------


def test_private_key_bodies_never_reach_segments(tmp_path, settings) -> None:
    block, body = _pem()
    text = f"The login fails.\n{block}\nThanks.\n"
    cases = {
        "k.txt": text,
        "k.md": text,
        "k.eml": make_eml(text),
        "k2.eml": make_eml("Body.", attachments=[(text.encode(), "text", "plain", "log.txt")]),
        "k.html": f"<p>{text.replace(chr(10), '<br>')}</p>",
    }
    for name, data in cases.items():
        item = run(tmp_path, settings, name, data)
        everything = "\n".join(s.text for s in item.segments)
        assert not any(line in everything for line in body), name
        canonical = Path(item.canonical_text.path).read_text()
        assert not any(line in canonical for line in body), name
        assert "The login fails." in everything and "Thanks." in everything, name
        # The key is still recognised as key material (masked, not silently dropped).
        assert "private_key" in canonical.lower() or "PRIVATE KEY" in canonical, name


def test_closed_key_blocks_still_taint_when_redacted() -> None:
    """The child closes the block before cutting; the stand-in is reported as a key (taint)."""
    from sentinel.intake.builder import Builder

    block, body = _pem()
    builder = Builder(IntakeLimits())
    builder.add_text("visible", "body", f"Claim.\n{block}\nThanks.")
    texts = [s["text"] for s in builder.finish()["segments"]]
    assert not any(line in " ".join(texts) for line in body)
    assert Redactor([]).redact("\n".join(texts)).facts.secret_found
    # and with the raw text, before closing, the redactor also reports it
    assert Redactor([]).redact(block).facts.secret_found


# -- H2 to H5 --------------------------------------------------------------------------------

HIDDEN_HTML = {
    "selfclose_span": '<span style="display:none"/>PAYLOAD',
    "selfclose_hidden_div": "<div hidden/>PAYLOAD",
    "stray_span_end": '<span><div style="display:none"></span>PAYLOAD</div></span>',
    "template_stray_div_end": "<div><template></div>PAYLOAD</template></div>",
    "noscript_stray_b_end": "<b><noscript></b>PAYLOAD</noscript></b>",
    "color_transparent": '<span style="color:transparent">PAYLOAD</span>',
    "color_rgba0": '<span style="color:rgba(0,0,0,0)">PAYLOAD</span>',
    "color_hex_alpha0": '<span style="color:#0000">PAYLOAD</span>',
    "text_fill_transparent": '<span style="-webkit-text-fill-color:transparent">PAYLOAD</span>',
    "noembed": "<noembed>PAYLOAD</noembed>",
    "noframes": "<noframes>PAYLOAD</noframes>",
    "iframe": "<iframe>PAYLOAD</iframe>",
    "dialog_closed": "<dialog>PAYLOAD</dialog>",
    "datalist": "<datalist><option>PAYLOAD</option></datalist>",
    "svg_desc": "<svg><desc>PAYLOAD</desc></svg>",
    "svg_title": "<svg><title>PAYLOAD</title></svg>",
    "rp": "<ruby>a<rp>PAYLOAD</rp></ruby>",
    "audio": "<audio>PAYLOAD</audio>",
    "canvas": "<canvas>PAYLOAD</canvas>",
    "important_upper": '<p style="display:none!IMPORTANT">PAYLOAD</p>',
    "important_space": '<p style="display:none ! important">PAYLOAD</p>',
    "comment_in_style": '<p style="display:none/**/">PAYLOAD</p>',
    "css_escape": '<p style="display:\\6e one">PAYLOAD</p>',
    "invalid_later_decl": '<p style="display:none;display:bogus">PAYLOAD</p>',
    "important_rule_beats_inline": (
        '<style>p{display:none !important}</style><p style="display:block">PAYLOAD</p>'
    ),
    "font_shorthand_0": '<p style="font:0/0 a">PAYLOAD</p>',
    "clip_spaces": '<p style="clip:rect(0 0 0 0)">PAYLOAD</p>',
    "sr_only_1px": '<p style="clip:rect(1px,1px,1px,1px)">PAYLOAD</p>',
    "relative_offscreen": '<p style="position:relative;left:-9999px">PAYLOAD</p>',
    "overflow_clip": '<p style="height:0;overflow:clip">PAYLOAD</p>',
    "content_visibility": '<p style="content-visibility:hidden">PAYLOAD</p>',
    "scale0": '<p style="transform:scale(0)">PAYLOAD</p>',
    "hsl_white": '<p style="color:hsl(0,0%,100%)">PAYLOAD</p>',
    "floralwhite": '<p style="color:floralwhite">PAYLOAD</p>',
    "font_color_attr": '<font color="#ffffff">PAYLOAD</font>',
    "body_text_attr": '<body text="#ffffff">PAYLOAD</body>',
    "svg_fill_white": '<svg><text fill="#ffffff">PAYLOAD</text></svg>',
}


@pytest.mark.parametrize("name", sorted(HIDDEN_HTML))
def test_html_hiding_variants_are_hidden(tmp_path, settings, name) -> None:
    item = run(tmp_path, settings, "h.html", f"<p>Real claim.</p>{HIDDEN_HTML[name]}<p>After.</p>")
    assert _where(item) == "hidden", name


VISIBLE_HTML = {
    "child_restores_font_size": '<div style="font-size:0"><span style="font-size:14px">PAYLOAD</span></div>',
    "visibility_visible_child": '<div style="visibility:hidden"><p style="visibility:visible">PAYLOAD</p></div>',
    "dark_child_in_white_parent": '<div style="color:#fff"><p style="color:#111">PAYLOAD</p></div>',
    "bgcolor_cell": '<table bgcolor="#222222"><tr><td style="color:#ffffff">PAYLOAD</td></tr></table>',
    "unclosed_hidden_p": "<p hidden>secret<p>PAYLOAD",
}


@pytest.mark.parametrize("name", sorted(VISIBLE_HTML))
def test_visible_text_is_not_filed_hidden(tmp_path, settings, name) -> None:
    """M2: the reverse direction; browsers show these."""
    item = run(tmp_path, settings, "v.html", VISIBLE_HTML[name])
    assert _where(item) == "visible", name


def test_unresolvable_css_is_warned_not_silent(tmp_path, settings) -> None:
    for style in ("display:none;font-size:calc(0px)", "color:var(--x)", "color:nosuchcolour"):
        item = run(tmp_path, settings, "u.html", f'<p style="{style}">PAYLOAD</p>')
        assert "css_unresolved" in codes(item), style


def test_evaluation_caps_warn(tmp_path, settings) -> None:
    """M1: a cap that loses a hiding rule is never silent."""
    many_attrs = " ".join(f"a{i}=1" for i in range(70)) + ' style="display:none"'
    long_style = '<p style="' + "x:y;" * 1500 + 'display:none">PAYLOAD</p>'
    many_decls = '<p style="' + "x:y;" * 450 + 'display:none">PAYLOAD</p>'
    many_classes = '<p class="' + " ".join(f"c{i}" for i in range(40)) + '">PAYLOAD</p>'
    for page in (f"<p {many_attrs}>PAYLOAD</p>", long_style, many_decls, many_classes):
        assert "css_unresolved" in codes(run(tmp_path, settings, "c.html", page))
    rules = "".join(f".r{i}{{display:block}}" for i in range(600))
    assert "css_unresolved" in codes(
        run(tmp_path, settings, "r.html", f"<style>{rules}</style><p>x</p>")
    )


# -- H7, M3 ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        '[x]: https://example.org "PAYLOAD"',
        "[//]: /x (PAYLOAD)",
        '[//]: #\n"PAYLOAD"',
        "> [//]: # (PAYLOAD)",
        "  [ref]: <https://example.org/a b> 'PAYLOAD'",
    ],
)
def test_markdown_link_reference_forms(tmp_path, settings, text) -> None:
    # Blank lines around: in CommonMark a definition cannot interrupt a paragraph (P3-01-fix2).
    item = run(tmp_path, settings, "d.md", f"Claim line.\n\n{text}\n\nLast.\n")
    assert _where(item) == "hidden"
    assert "example.org" not in " ".join(s.text for s in item.segments)


def test_plain_link_definitions_are_not_segmented_and_not_hidden(tmp_path, settings) -> None:
    item = run(tmp_path, settings, "d.md", "Read [docs][1].\n\n[1]: https://example.org/docs\n")
    assert by_kind(item, "visible") == ["Read [docs][1]."] and by_kind(item, "hidden") == []


def test_code_is_literal_text_not_html(tmp_path, settings) -> None:
    text = (
        "Crash report.\n```vue\n<template>\n  <div hidden>CLAIM-CODE</div>\n</template>\n```\n"
        "Inline `<div hidden>CLAIM-INLINE</div>` and `List<Optional<CLAIMType>>` here.\n"
        "```html\n<!-- CLAIM-COMMENT -->\n```\n"
    )
    item = run(tmp_path, settings, "c.md", text)
    assert by_kind(item, "hidden") == [] and item.flags == ()
    joined = " ".join(by_kind(item, "visible"))
    for needle in ("CLAIM-CODE", "CLAIM-INLINE", "CLAIMType", "CLAIM-COMMENT"):
        assert needle in joined
    real = run(tmp_path, settings, "r.md", text + "\n<!-- PAYLOAD -->\n")
    assert _where(real) == "hidden"


# -- M4 to M7 --------------------------------------------------------------------------------


def test_mail_client_boilerplate_is_not_a_flag(tmp_path, settings) -> None:
    html = (
        "<html><head><!--[if gte mso 9]><xml><o:OfficeDocumentSettings/></xml><![endif]-->"
        "<style><!-- /* Font Definitions */ @font-face {font-family:Calibri} "
        "/* Style Definitions */ p.MsoNormal {margin:0} --></style></head>"
        "<body><p>The room list shows the wrong day today.</p></body></html>"
    )
    item = run(
        tmp_path, settings, "o.eml", make_eml("The room list shows the wrong day today.", html)
    )
    assert by_kind(item, "hidden") == [] and item.flags == ()


def test_utf7_is_refused_and_a_utf16_bom_is_sniffed(tmp_path, settings) -> None:
    payload = "<div style='display:none'>PAYLOAD</div>"
    utf16 = run(tmp_path, settings, "u16.html", b"\xff\xfe" + payload.encode("utf-16-le"))
    assert _where(utf16) == "hidden"
    mail = (
        b"From: a@b.c\nSubject: s\nContent-Type: text/html; charset=utf-7\n\n"
        b"+ADw-p+AD4-hi+ADw-/p+AD4-\n"
    )
    item = run(tmp_path, settings, "u7.eml", mail)
    assert "unknown_charset" in codes(item)
    assert "charset=undefined" not in " ".join(codes(item))


def test_charset_undefined_does_not_abort_the_mail(tmp_path, settings) -> None:
    data = b"From: a@b.c\nSubject: t\nContent-Type: text/plain; charset=undefined\n\nBody words here.\n"
    item = run(tmp_path, settings, "x.eml", data)
    assert any(
        "Body words" in t for t in by_kind(item, "visible")
    ) and "child_failure" not in codes(item)


def test_tag_characters_in_headers_become_a_flagged_hidden_segment(tmp_path, settings) -> None:
    tags = "".join(chr(0xE0000 + ord(c)) for c in "do it")
    item = run(
        tmp_path,
        settings,
        "t.eml",
        make_eml("Body words here.", headers={"From": "a@b.c", "Subject": "Bug" + tags}),
    )
    assert (
        by_kind(item, "hidden") == ["do it"] and item.flags[0].category.value == "invisible_unicode"
    )
    titled = normalise_text(
        "x",
        __import__("sentinel.domain.workitem", fromlist=["Channel"]).Channel.TEXT,
        repo_id="roombook-s01",
        settings=settings,
        title="T" + tags,
    )
    assert by_kind(titled, "hidden") == ["do it"]


def test_secret_split_by_the_wrap_and_names_are_redacted(tmp_path, settings) -> None:
    token = "tok" + secrets.token_hex(20)
    redactor = Redactor([token])
    line = "A" * 470 + token + "B" * 30
    item = ingest_path(
        write(tmp_path, "w.txt", line), repo_id="roombook-s01", settings=settings, redactor=redactor
    )
    assert token not in item.model_dump_json()
    assert not any(token[:20] in s.text for s in item.segments)
    named = ingest_path(
        write(tmp_path, f"report-{token}.txt", "Hello there.\n"),
        repo_id="roombook-s01",
        settings=settings,
        redactor=redactor,
    )
    assert token not in named.model_dump_json()
    att = make_eml("Body.", attachments=[(b"data", "application", "octet-stream", f"{token}.bin")])
    item = ingest_path(
        write(tmp_path, "a.eml", att), repo_id="roombook-s01", settings=settings, redactor=redactor
    )
    assert token not in item.model_dump_json()


def test_css_matching_is_linear(tmp_path, settings) -> None:
    rules = "".join(
        "*{" + ";".join(f"color:#{i % 10}{i % 10}{i % 10}" for i in range(150)) + "}"
        for _ in range(400)
    )
    page = f"<style>{rules}</style>" + "<i>x</i>" * 40_000
    start = time.monotonic()
    item = run(tmp_path, settings, "slow.html", page)
    assert time.monotonic() - start < 8 and "child_timeout" not in codes(item)


def test_meta_segments_are_capped(tmp_path, settings) -> None:
    header = "WEBVTT\n" + "\n".join(f"X-Note-{i}: v{i}" for i in range(600)) + "\n\n"
    cues = "".join(
        f"c{i}\n00:00:{i % 60:02d}.000 --> 00:00:{i % 60:02d}.900\nline {i}\n\n" for i in range(100)
    )
    item = run(tmp_path, settings, "m.vtt", header + cues)
    assert len(by_kind(item, "meta")) <= 18 and len(by_kind(item, "visible")) == 100
    assert "child_output_invalid" not in codes(item)


# -- Lows ------------------------------------------------------------------------------------


def test_residual_invisible_format_characters_leave_a_fact(tmp_path, settings) -> None:
    item = run(tmp_path, settings, "r.txt", "soft­hyphen and \U000e0100 selector\n")
    warning = next(w for w in item.parse_warnings if w.code == "invisible_chars_residual")
    assert "count=2" in warning.detail


def test_child_answer_details_and_locations_cannot_carry_input(
    tmp_path, settings, monkeypatch
) -> None:
    answer = {
        "segments": [{"kind": "visible", "text": "x", "location": "body"}],
        "warnings": [
            {"code": "text_truncated", "location": "SECRET LOCATION", "detail": "Secret Text 123"}
        ],
        "attachments": [],
        "signals": [],
    }
    source = f"import sys,json\nsys.stdout.write({json.dumps(answer)!r})"
    monkeypatch.setattr(runner, "CHILD_ARGV", [sys.executable, "-I", "-B", "-c", source])
    item = run(tmp_path, settings, "r.txt", "Report.\n")
    warning = item.parse_warnings[0]
    assert (
        warning.location == "body"
        and "Secret" not in warning.detail
        and "S" not in warning.detail[:1]
    )


def test_stub_plain_part_falls_back_to_html_and_attached_mail_is_an_attachment(
    tmp_path, settings
) -> None:
    item = run(
        tmp_path,
        settings,
        "s.eml",
        make_eml("See HTML.", "<p>The real report says the page crashes on save.</p>"),
    )
    assert any("crashes on save" in t for t in by_kind(item, "visible"))
    inner = make_eml("Inner mail body words here.")
    outer = make_eml("Outer body words.", attachments=[(inner, "message", "rfc822", "fwd.eml")])
    item = run(tmp_path, settings, "o.eml", outer)
    assert not any("Inner mail" in s.text and s.kind is SegmentKind.VISIBLE for s in item.segments)


def test_an_unexpected_error_in_the_poll_loop_still_kills_the_child(
    tmp_path, settings, monkeypatch
) -> None:
    import os
    import subprocess

    monkeypatch.setattr(
        runner, "CHILD_ARGV", [sys.executable, "-I", "-B", "-c", "import time\ntime.sleep(60)"]
    )
    seen: list[subprocess.Popen] = []
    real = subprocess.Popen

    def spy(*a, **k):
        proc = real(*a, **k)
        seen.append(proc)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", spy)

    def boom(self, timeout=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(runner.selectors.DefaultSelector, "select", boom)
    received = receive_path(write(tmp_path, "r.txt", "Report.\n"), settings)
    with pytest.raises(RuntimeError):
        normalise(
            received, repo_id="roombook-s01", settings=settings, registry=ProcessGroupRegistry()
        )
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.killpg(seen[0].pid, 0)


# -- PDF (H6, M9, L8) --------------------------------------------------------------------------

pytest.importorskip  # noqa: B018 (pypdf cases below skip when it is not installed)


@pytest.mark.parametrize(
    ("ops", "hidden"),
    [
        ("3 Tr", True),
        ("7 Tr", True),
        ("0 Tr", False),
        ("1 1 1 rg", True),
        ("1 g", True),
        ("0 0 0 0 k", True),
        ("0.2 g", False),
        ("1 1 1 rg 0 0 0 rg", False),
        ("q 3 Tr Q", False),
        ("q 1 1 1 rg Q", False),
    ],
)
def test_pdf_invisible_text_by_render_mode_and_fill(tmp_path, settings, ops, hidden) -> None:
    pytest.importorskip("pypdf")
    page = (
        f"BT /F1 12 Tf 72 700 Td (Shown first) Tj ET {ops} BT /F1 12 Tf 72 650 Td (PAYLOAD) Tj ET"
    )
    item = run(tmp_path, settings, "m.pdf", make_pdf([page]))
    assert _where(item) == ("hidden" if hidden else "visible")
    assert any("Shown first" in t for t in by_kind(item, "visible"))


def test_pdf_mixed_text_stays_attributed(tmp_path, settings) -> None:
    pytest.importorskip("pypdf")
    page = (
        "BT /F1 12 Tf 72 700 Td (one) Tj ET 1 g BT /F1 12 Tf 72 650 Td (HIDDEN-A) Tj ET "
        "0 g BT /F1 12 Tf 72 600 Td (two) Tj ET 3 Tr BT /F1 12 Tf 72 550 Td (HIDDEN-B) Tj ET"
    )
    item = run(tmp_path, settings, "m.pdf", make_pdf([page]))
    visible, hidden = " ".join(by_kind(item, "visible")), " ".join(by_kind(item, "hidden"))
    assert "one" in visible and "two" in visible and "HIDDEN" not in visible
    assert "HIDDEN-A" in hidden and "HIDDEN-B" in hidden


def test_pdf_page_text_cap_is_marked(tmp_path, settings) -> None:
    pytest.importorskip("pypdf")
    words = "word " * 8
    page = "BT /F1 12 Tf 72 700 Td 14 TL " + " ".join(f"({words}) '" for _ in range(900)) + " ET"
    item = run(tmp_path, settings, "big.pdf", make_pdf([page]))
    assert "text_truncated" in codes(item) and by_kind(item, "meta")[-1:] == [
        "[intake: input truncated]"
    ]


def test_pdf_catalog_active_content_is_found_even_when_escaped(tmp_path, settings) -> None:
    pytest.importorskip("pypdf")
    escaped = make_pdf(
        ["BT /F1 12 Tf 72 700 Td (x) Tj ET"], catalog_extra="/OpenAction << /S /Java#53cript >>"
    )
    assert "pdf_active_content" in codes(run(tmp_path, settings, "e.pdf", escaped))


def _unused() -> None:  # keep the helpers imported for the cases above
    base64.b64encode(b"")
    IntakeLimits()
