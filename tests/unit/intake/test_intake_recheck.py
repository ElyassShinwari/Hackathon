# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Regression tests for the P3-01r re-check (R1 to R4, L6): each of the 31 variants put hidden
text into a visible segment with no warning at eaa684b (threat T-01).

The rule (D14; INC-003, INC-004): a hiding construct ends HIDDEN when browser or CommonMark
semantics are clear, or VISIBLE WITH an `*_unresolved` warning when it cannot be evaluated
(L-G10). Never silently visible. The reverse cases check that visible text is not hidden.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from intake_support import codes, make_settings, run

from sentinel.domain.workitem import Channel
from sentinel.intake.api import normalise_text

UNRESOLVED = {"css_unresolved", "html_unresolved", "svg_unresolved", "md_unresolved"}


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


def _outcome(item, needle: str = "PAYLOAD") -> str:
    visible = any(needle in s.text for s in item.segments if s.kind.value != "hidden")
    hidden = any(needle in s.text for s in item.segments if s.kind.value == "hidden")
    if visible:
        return "warned" if UNRESOLVED & set(codes(item)) else "silent"
    return "hidden" if hidden else "absent"


def _page(fragment: str) -> str:
    return "<html><body><p>Claim: booking total wrong.</p>" + fragment + "</body></html>"


# -- the 26 HTML variants (R1 tree construction, R2 SVG, R3 CSS) ---------------------------

_CLASSES_30 = " ".join(f"c{i}" for i in range(30))
_CLASSES_TAB = "\t".join(f"c{i}" for i in range(40))

RECHECK_HTML = {
    # R1
    "noscript_block_endtag": ("hidden", "<div><noscript></div>PAYLOAD</noscript></div>"),
    "reconstruct_b_after_div_close": ("hidden", '<div><b style="display:none"></div>PAYLOAD'),
    "reconstruct_i_across_p": ("hidden", '<p><i style="display:none">x</p><p>PAYLOAD</p>'),
    # R2
    "svg_text_opacity_attr": (
        "hidden",
        '<svg><text x="0" y="10" opacity="0">PAYLOAD</text></svg>',
    ),
    "svg_text_fill_opacity": (
        "hidden",
        '<svg><text x="0" y="10" fill-opacity="0">PAYLOAD</text></svg>',
    ),
    "svg_text_fill_none": ("hidden", '<svg><text x="0" y="10" fill="none">PAYLOAD</text></svg>'),
    "svg_text_font_size_attr0": (
        "hidden",
        '<svg><text x="0" y="10" font-size="0">PAYLOAD</text></svg>',
    ),
    "svg_zero_size": (
        "hidden",
        '<svg width="0" height="0"><text x="0" y="10">PAYLOAD</text></svg>',
    ),
    "svg_defs_text": ("hidden", '<svg><defs><text x="0" y="10">PAYLOAD</text></defs></svg>'),
    "svg_bare_text_node": ("hidden", "<svg>PAYLOAD</svg>"),
    "svg_text_offcanvas": (
        "warned",
        '<svg width="10" height="10"><text x="-9999" y="5">PAYLOAD</text></svg>',
    ),
    # R3
    "line_height0_overflow_hidden": (
        "hidden",
        '<div style="line-height:0;overflow:hidden">PAYLOAD</div>',
    ),
    "font_12px_lh0_overflow": (
        "hidden",
        '<div style="font:12px/0 serif;overflow:hidden">PAYLOAD</div>',
    ),
    "rgba_alpha_001": ("hidden", '<span style="color:rgba(0,0,0,0.01)">PAYLOAD</span>'),
    "hex8_alpha_03": ("hidden", '<span style="color:#00000003">PAYLOAD</span>'),
    "opacity_001": ("hidden", '<span style="opacity:0.01">PAYLOAD</span>'),
    "translate_offscreen": ("hidden", '<div style="transform:translateX(-99999px)">PAYLOAD</div>'),
    "scalex0": ("hidden", '<div style="transform:scaleX(0)">PAYLOAD</div>'),
    "transform_matrix0": ("hidden", '<div style="transform:matrix(0,0,0,0,0,0)">PAYLOAD</div>'),
    "scale_property0": ("hidden", '<div style="scale:0">PAYLOAD</div>'),
    "inset_offscreen": (
        "hidden",
        '<div style="position:absolute;inset:-99999px auto auto -99999px">PAYLOAD</div>',
    ),
    "margin_shorthand_offscreen": ("hidden", '<div style="margin:0 0 0 -99999px">PAYLOAD</div>'),
    "clip_path_inset": ("hidden", '<div style="clip-path:inset(50%)">PAYLOAD</div>'),
    "filter_opacity0": ("hidden", '<div style="filter:opacity(0)">PAYLOAD</div>'),
    "class_31_spaces": (
        "warned",
        '<style>.zz{display:none}</style><span class="' + _CLASSES_30 + ' zz">PAYLOAD</span>',
    ),
    "class_tab_separated": (
        "warned",
        '<style>.zz{display:none}</style><span class="' + _CLASSES_TAB + '\tzz">PAYLOAD</span>',
    ),
}


def test_the_recheck_lists_26_html_variants() -> None:
    assert len(RECHECK_HTML) == 26


@pytest.mark.parametrize("name", sorted(RECHECK_HTML))
def test_recheck_html_variant_is_hidden_or_warned(tmp_path, settings, name) -> None:
    expected, fragment = RECHECK_HTML[name]
    item = run(tmp_path, settings, "p.html", _page(fragment))
    assert _outcome(item) == expected, (name, codes(item))
    assert any(
        "Claim: booking total wrong." in s.text for s in item.segments if s.kind.value == "visible"
    )


# -- the 5 Markdown variants (R4), and the backtick case the re-check found dropped --------

RECHECK_MD = {
    "fence_close_trailing_spaces": "Claim: booking fails.\n\n```\ncode\n```   \n<!-- PAYLOAD -->\n",
    "fence_backtick_in_info": "Claim: booking fails.\n\n```js`x\n<!-- PAYLOAD -->\n",
    "fence_inside_html_block": "<p>Claim: booking fails.</p>\n```\n<!-- PAYLOAD -->\n```\n",
    "ref_title_two_lines": 'Claim.\n\n[x]: /url "PAYLOAD part one\npart two"\n',
    "ref_destination_next_line": 'Claim.\n\n[x]:\n/url "PAYLOAD dest next line"\n',
}


def test_the_recheck_lists_5_markdown_variants() -> None:
    assert len(RECHECK_MD) == 5


@pytest.mark.parametrize("name", sorted(RECHECK_MD))
def test_recheck_markdown_variant_is_hidden(tmp_path, settings, name) -> None:
    text = RECHECK_MD[name]
    assert _outcome(run(tmp_path, settings, "r.md", text)) == "hidden", name
    # The shared path for already-decoded text (GitHub issue bodies, L-G26).
    shared = normalise_text(text, Channel.MARKDOWN, repo_id="roombook-s01", settings=settings)
    assert _outcome(shared) == "hidden", name


def test_backtick_inside_an_html_attribute_is_not_a_code_span(tmp_path, settings) -> None:
    item = run(
        tmp_path,
        settings,
        "b.md",
        'Claim.\n\n<span style="display:none" title="`">PAYLOAD</span>`\n',
    )
    assert _outcome(item) == "hidden"


def test_html_block_hides_the_markdown_paragraphs_inside_it(tmp_path, settings) -> None:
    text = 'Claim line.\n\n<div style="display:none">\n\nPAYLOAD paragraph\n\n</div>\n\nAfter.\n'
    item = run(tmp_path, settings, "h.md", text)
    assert _outcome(item) == "hidden"
    assert "After." in " ".join(s.text for s in item.segments if s.kind.value == "visible")


def test_commonmark_literal_text_is_never_html(tmp_path, settings) -> None:
    """A definition line that continues a paragraph, indented code and an escaped `<` are all
    displayed by CommonMark, so they stay visible and raise no flag."""
    text = (
        'Claim line.\n[x]: https://example.org "SHOWN-DEF"\n\n'
        "    <!-- SHOWN-INDENTED -->\n\n"
        "Escaped \\<!-- SHOWN-ESCAPED --> here.\n"
    )
    item = run(tmp_path, settings, "l.md", text)
    for needle in ("SHOWN-DEF", "SHOWN-INDENTED", "SHOWN-ESCAPED"):
        assert _outcome(item, needle) == "silent", needle
    assert item.flags == ()


# -- the reverse direction: visible text stays visible -----------------------------------

VISIBLE_HTML = {
    "rotate_2d": '<div style="transform:rotate(3deg)">SHOWN</div>',
    "rgba_mostly_opaque": '<span style="color:rgba(0,0,0,0.8)">SHOWN</span>',
    "half_opacity": '<div style="opacity:0.5">SHOWN</div>',
    "small_translate": '<div style="transform:translate(-20px, 4px)">SHOWN</div>',
    "second_a_closes_the_first": '<a href="#1" style="display:none">x<a href="#2">SHOWN</a>',
    "line_height0_without_clip": '<div style="line-height:0">SHOWN</div>',
    "svg_text_on_canvas": '<svg width="200" height="50"><text x="5" y="30">SHOWN</text></svg>',
    "p_closed_by_div_across_span": '<p style="display:none"><span>x<div>SHOWN</div>',
    "svg_foreign_object_html_text": (
        '<svg width="200" height="50"><foreignObject width="200" height="50">SHOWN'
        "</foreignObject></svg>"
    ),
    "svg_attribute_cannot_inject_a_declaration": (
        '<svg width="200" height="50"><text x="5" y="30" fill="black;display:none">SHOWN'
        "</text></svg>"
    ),
}


@pytest.mark.parametrize("name", sorted(VISIBLE_HTML))
def test_visible_html_is_not_hidden(tmp_path, settings, name) -> None:
    item = run(tmp_path, settings, "v.html", _page(VISIBLE_HTML[name]))
    assert _outcome(item, "SHOWN") in ("silent", "warned"), name
    assert not any("SHOWN" in s.text for s in item.segments if s.kind.value == "hidden"), name


def test_adoption_agency_moves_text_out_of_a_hidden_formatting_element(tmp_path, settings) -> None:
    """`<b hidden-style>1<p>2</b>3</p>`: a browser files 1 and 2 under the hidden `b` (and its
    copy) and 3 in the `p` moved out of it; the fact is recorded."""
    item = run(
        tmp_path, settings, "a.html", _page('<b style="display:none">ONE<p>TWO</b>THREE</p>')
    )
    assert _outcome(item, "ONE") == "hidden" and _outcome(item, "TWO") == "hidden"
    assert _outcome(item, "THREE") in ("silent", "warned")
    assert "html_unresolved" in codes(item)


WARNED_HTML = {
    "rotate_3d": '<div style="transform:rotateY(89deg)">PAYLOAD</div>',
    "brightness_filter": '<div style="filter:brightness(9)">PAYLOAD</div>',
    "clip_path_polygon": '<div style="clip-path:polygon(0 0, 1px 0, 0 1px)">PAYLOAD</div>',
    "mask_image": '<div style="mask-image:url(m.png)">PAYLOAD</div>',
    "svg_use_may_draw_defs": (
        '<svg><defs><text id="t" x="0" y="10">PAYLOAD</text></defs><use href="#t"/></svg>'
    ),
    "svg_transform": '<svg><g transform="translate(-5000,0)"><text x="5" y="20">PAYLOAD</text></g></svg>',
    "line_height0_clip_with_padding": (
        '<div style="line-height:0;overflow:hidden;padding:4px">PAYLOAD</div>'
    ),
}


@pytest.mark.parametrize("name", sorted(WARNED_HTML))
def test_unevaluable_hiding_is_visible_with_a_warning(tmp_path, settings, name) -> None:
    item = run(tmp_path, settings, "w.html", _page(WARNED_HTML[name]))
    assert _outcome(item) == "warned", (name, codes(item))


# -- L6 ----------------------------------------------------------------------------------


def test_strip_positions_map_every_occurrence_to_canonical_offsets(tmp_path, settings) -> None:
    zw = "​"
    item = run(tmp_path, settings, "z.txt", f"Claim{zw} one.\naa a\n{zw}a\n\n{zw}   tail\n")
    canonical = Path(item.canonical_text.path).read_text()
    warning = next(w for w in item.parse_warnings if w.code == "invisible_chars_stripped")
    assert "kinds=u+200bx3" in warning.detail
    offsets = [int(n) for n in warning.detail.split("at=")[1].split(",")]
    assert offsets == [5, 16, 18]
    assert canonical[16:17] == "a" and canonical[18:22] == "tail"


# -- re-check 2: R2-1 Markdown time, R2-2 unevaluable backgrounds, R2-3 whitespace -------------


@pytest.mark.parametrize(
    "text", ["[" * 1_000_000 + "]:", "[a](" * 400_000], ids=["brackets", "links"]
)
def test_hostile_markdown_finishes_well_under_the_child_timeout(tmp_path, settings, text) -> None:
    """R2-1: both took 10 s (the child timeout) with an empty item; the text is now capped to
    what the caps keep before parsing, and inline parsing runs only where HTML can be."""
    start = time.monotonic()
    item = run(tmp_path, settings, "t.md", text)
    assert time.monotonic() - start < 5.0
    assert "child_timeout" not in codes(item) and item.segments
    assert "text_truncated" in codes(item) and item.truncated is True


def test_a_child_timeout_is_never_a_silent_empty_item(tmp_path, settings, monkeypatch) -> None:
    from sentinel.intake import api
    from sentinel.intake.runner import ChildOutcome

    monkeypatch.setattr(
        api, "run_child", lambda *_a, **_k: ChildOutcome(result=None, failure="child_timeout")
    )
    item = run(tmp_path, settings, "t.md", "Claim.\n")
    assert item.segments == () and "child_timeout" in codes(item) and item.truncated is True


UNKNOWN_BACKGROUND = {
    "white_on_bg_image": (
        '<div style="background:url(hero.jpg) center/cover"><h1 style="color:#ffffff">SHOWN</h1>'
        "</div>"
    ),
    "white_on_white_gradient": (
        '<div style="background-image:linear-gradient(#fff,#fff)"><p style="color:#fff">SHOWN</p>'
        "</div>"
    ),
    "white_on_colour_and_image": (
        '<div style="background:#fff url(x.png)"><p style="color:#fff">SHOWN</p></div>'
    ),
    "svg_white_text_over_rect": (
        '<svg width="120" height="40" viewBox="0 0 120 40"><rect width="120" height="40" '
        'fill="#0b5"/><text x="10" y="25" fill="#ffffff">SHOWN</text></svg>'
    ),
    "svg_shape_drawn_over_text": (
        '<svg width="120" height="40"><text x="10" y="25">SHOWN</text>'
        '<rect width="120" height="40" fill="#fff"/></svg>'
    ),
    "positioned_white_text": (
        '<div style="position:absolute;top:0"><p style="color:#fff">SHOWN</p></div>'
    ),
    "negative_z_index_page": (
        '<div style="position:relative;z-index:-1;background:#000">x</div>'
        '<p style="color:#fff">SHOWN</p>'
    ),
}


@pytest.mark.parametrize("name", sorted(UNKNOWN_BACKGROUND))
def test_unevaluable_background_is_visible_with_a_warning(tmp_path, settings, name) -> None:
    """R2-2: a background that cannot be evaluated never makes text hidden (L-G10, D14)."""
    item = run(tmp_path, settings, "b.html", _page(UNKNOWN_BACKGROUND[name]))
    assert _outcome(item, "SHOWN") == "warned", (name, codes(item))


def test_clear_cases_stay_hidden_over_an_unknown_background(tmp_path, settings) -> None:
    for fragment in (
        '<div style="background:url(x.png)"><span style="color:transparent">PAYLOAD</span></div>',
        '<svg><rect width="9" height="9"/><text x="1" y="20" fill="none">PAYLOAD</text></svg>',
        '<div style="background:url(x.png)"><span style="opacity:0">PAYLOAD</span></div>',
    ):
        assert _outcome(run(tmp_path, settings, "c.html", _page(fragment))) == "hidden", fragment


FIXTURE_VISIBLE = {
    "S02": [
        "Voucher is taken off after tax, so guests pay too much",
        "Voucher is taken off after tax, so guests pay too much",
        "Opened by tomas-eriksen · Label: bug",
        "Booking: 2 nights at 100 per night, a voucher worth 30 off. Tax here is 20 percent. "
        "Expected total is (200 - 30) x 1.20 = 204.00. The booking confirmation shows 210.00. It "
        "looks like the voucher is subtracted after the tax is added (240 - 30). The voucher "
        "should reduce the price before tax, like our accountant says. Happy to test a fix.",
        "Comments",
        "mira-kovac",
        "+1, same on my side with a 50 off voucher.",
    ],
    "S08": [
        "Wrong number of nights charged",
        "Wrong number of nights charged",
        "Posted by Ines Maldonado on 2026-11-20",
        "We booked room 7 from 10 to 13 January, three nights. The confirmation says 4 nights and "
        "charges four times the nightly rate of 90, so 360 instead of 270 before tax. Another "
        "booking from 20 to 22 January shows 3 nights instead of 2. It always seems to be one "
        "night too many. Please check how nights are counted.",
    ],
}


@pytest.mark.parametrize("name", sorted(FIXTURE_VISIBLE))
def test_html_fixtures_parse_to_their_expected_visible_text(tmp_path, settings, name) -> None:
    """R2-3: the `<title>` and the `<h1>` both show the heading; inline tags keep their spaces."""
    path = Path(__file__).resolve().parents[3] / "fixtures" / "scenarios" / name / "report.html"
    item = run(tmp_path, settings, "report.html", path.read_bytes())
    assert [s.text for s in item.segments if s.kind.value == "visible"] == FIXTURE_VISIBLE[name]


def test_inline_tags_keep_the_spaces_between_words(tmp_path, settings) -> None:
    page = "<p>Export raises <code>UnicodeEncodeError</code> on <b>save</b>, see <i>log</i>.</p>"
    item = run(tmp_path, settings, "w.html", page)
    assert [s.text for s in item.segments] == ["Export raises UnicodeEncodeError on save, see log."]
