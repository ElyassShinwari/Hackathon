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


# -- re-check 3: R3-1 unrelated triggers must not un-hide clear colour cases; R3-2 Markdown ----

_WHITE = '<p style="color:#fff">PAYLOAD</p>'
_SVG_WHITE = '<text x="10" y="25" fill="#ffffff">PAYLOAD</text>'
_SVG_OPEN = '<svg width="120" height="40">'

R3_CLEAR_HIDDEN = {
    "baseline_white_on_white": _WHITE,
    # R3-1: each of these made the baseline visible with `css_unresolved`/`svg_unresolved`.
    "z_index_in_prose": "<p>We set z-index:-1 on the banner.</p>" + _WHITE,
    "z_index_in_a_comment": "<!-- z-index: -1 -->" + _WHITE,
    "z_index_in_script_text": "<script>var s = 'z-index:-1';</script>" + _WHITE,
    "z_index_rule_matching_no_element": (
        "<style>.none{position:absolute;z-index:-1;background:#000}</style>" + _WHITE
    ),
    "position_sticky": '<p style="position:sticky;color:#fff">PAYLOAD</p>',
    "absolute_ancestor": '<div style="position:absolute;top:0">' + _WHITE + "</div>",
    "fixed_ancestor": '<div style="position:fixed">' + _WHITE + "</div>",
    "relative_self": '<p style="position:relative;color:#fff">PAYLOAD</p>',
    "svg_1x1_rect": _SVG_OPEN + '<rect width="1" height="1"/>' + _SVG_WHITE + "</svg>",
    "svg_rect_clear_of_the_text_line": (
        '<svg width="120" height="200"><rect x="0" y="150" width="120" height="40"/>'
        + _SVG_WHITE
        + "</svg>"
    ),
    "svg_rect_of_the_text_colour": (
        _SVG_OPEN + '<rect width="120" height="40" fill="#fff"/>' + _SVG_WHITE + "</svg>"
    ),
    "svg_unfilled_rect": (
        _SVG_OPEN
        + '<rect width="120" height="40" fill="none" stroke="#000"/>'
        + _SVG_WHITE
        + "</svg>"
    ),
    "svg_tiny_circle": _SVG_OPEN + '<circle cx="12" cy="20" r="1"/>' + _SVG_WHITE + "</svg>",
    # Related: a layer that cannot be behind this element, or that changes nothing.
    "layer_without_a_background": '<div style="position:absolute;z-index:-1">x</div>' + _WHITE,
    "layer_without_a_z_index": '<div style="position:absolute;background:#000">x</div>' + _WHITE,
    "layer_not_positioned": '<div style="z-index:-1;background:#000">x</div>' + _WHITE,
    "layer_of_the_text_colour": (
        '<div style="position:absolute;z-index:-1;background:#fff">x</div>' + _WHITE
    ),
    "layer_that_is_not_displayed": (
        '<div style="display:none;position:absolute;z-index:-1;background:#000">x</div>' + _WHITE
    ),
    "layer_in_another_containing_block": (
        '<div style="position:relative"><div style="position:absolute;z-index:-1;'
        'background:#000">x</div></div>' + _WHITE
    ),
    "front_layer_and_unpositioned_text": (
        '<div style="position:absolute;z-index:5;background:#000">x</div>' + _WHITE
    ),
    "use_named_only_in_a_comment": (
        '<!-- <use href="#t"/> --><svg><defs><text id="t" x="0" y="10">PAYLOAD</text></defs></svg>'
    ),
}


@pytest.mark.parametrize("name", sorted(R3_CLEAR_HIDDEN))
def test_an_unrelated_trigger_never_unhides_a_clear_colour_case(tmp_path, settings, name) -> None:
    """R3-1: nothing here can paint behind the text, so the clear L-G25 result stands."""
    item = run(tmp_path, settings, "r3.html", _page(R3_CLEAR_HIDDEN[name]))
    assert _outcome(item) == "hidden", (name, codes(item))


_LAYER = '<div style="position:absolute;inset:0;z-index:-1;background:#024">x</div>'

R3_LAYER_BEHIND = {
    "negative_layer_before": _LAYER + _WHITE,
    "negative_layer_after": _WHITE + _LAYER,
    "negative_layer_from_a_style_rule": (
        "<style>.bg{position:fixed;z-index:-2;background-color:navy}</style>"
        '<div class="bg">x</div>' + _WHITE
    ),
    "negative_layer_with_an_image": (
        '<div style="position:absolute;z-index:-1;background:url(hero.jpg)">x</div>' + _WHITE
    ),
    "layer_in_the_same_containing_block": (
        '<div style="position:relative"><div style="position:absolute;z-index:-1;'
        'background:#000">x</div>' + _WHITE + "</div>"
    ),
    "positioned_text_over_a_layer": (
        '<div style="position:absolute;inset:0;z-index:0;background:#000">x</div>'
        '<p style="position:relative;z-index:1;color:#fff">PAYLOAD</p>'
    ),
    "svg_rect_covering_the_text": (
        _SVG_OPEN + '<rect width="120" height="40" fill="#0b5"/>' + _SVG_WHITE + "</svg>"
    ),
    "svg_path_that_is_not_evaluated": (
        _SVG_OPEN + '<path d="M0 0h120v40H0z" fill="#0b5"/>' + _SVG_WHITE + "</svg>"
    ),
    "svg_rect_with_percent_size": (
        _SVG_OPEN + '<rect width="100%" height="100%" fill="#0b5"/>' + _SVG_WHITE + "</svg>"
    ),
    # The reverse: dark text reads as visible on the page, but a dark shape or layer may hide it.
    "svg_black_text_over_a_black_rect": (
        _SVG_OPEN + '<rect width="120" height="40"/><text x="10" y="25">PAYLOAD</text></svg>'
    ),
    "black_text_over_a_black_negative_layer": (
        '<div style="position:absolute;inset:0;z-index:-1;background:#000">x</div><p>PAYLOAD</p>'
    ),
}


@pytest.mark.parametrize("name", sorted(R3_LAYER_BEHIND))
def test_a_layer_that_may_be_behind_the_text_gives_visible_with_a_warning(
    tmp_path, settings, name
) -> None:
    """L-G10: a parsed layer in the element's own containing block or `<svg>` cannot be
    evaluated, so the text is visible with a warning: never hidden, never silent."""
    item = run(tmp_path, settings, "r3.html", _page(R3_LAYER_BEHIND[name]))
    assert _outcome(item) == "warned", (name, codes(item))


def test_a_layer_does_not_warn_about_text_it_cannot_change(tmp_path, settings) -> None:
    page = _page('<div style="position:absolute;z-index:-1;background:#eee">x</div><p>SHOWN</p>')
    item = run(tmp_path, settings, "r3.html", page)
    assert _outcome(item, "SHOWN") == "silent" and not UNRESOLVED & set(codes(item))


R3_MARKDOWN = {
    "link_title_inline": 'See the [docs](http://example.test/guide "PAYLOAD") page.\n',
    "link_title_single_quotes": "See the [docs](http://example.test/guide 'PAYLOAD') page.\n",
    "link_title_parentheses": "See the [docs](http://example.test/guide (PAYLOAD)) page.\n",
    "image_alt": "Total is wrong.\n\n![PAYLOAD](shot.png)\n",
    "image_title": 'Total is wrong. ![shot](shot.png "PAYLOAD")\n',
    "image_alt_reference": "Total is wrong. ![PAYLOAD][shot]\n\n[shot]: shot.png\n",
    "image_alt_shortcut_reference": "Total is wrong. ![PAYLOAD]\n\n[payload]: shot.png\n",
    "image_alt_inside_a_link": "[![PAYLOAD](a.png)](http://example.test/)\n",
    "link_title_in_a_heading": '# Bug in [totals](http://example.test/ "PAYLOAD")\n',
    "link_title_in_a_list_item": '- see [docs](http://example.test/ "PAYLOAD")\n',
    "link_title_in_a_block_quote": '> see [docs](http://example.test/ "PAYLOAD")\n',
    "link_title_next_to_inline_html": 'A <b>bold</b> [docs](http://example.test/ "PAYLOAD").\n',
}


@pytest.mark.parametrize("name", sorted(R3_MARKDOWN))
def test_markdown_link_titles_and_image_alt_text_are_hidden(tmp_path, settings, name) -> None:
    """R3-2: none of these is shown to a reader; all were visible with no warning."""
    item = run(tmp_path, settings, "r3.md", R3_MARKDOWN[name])
    assert _outcome(item) == "hidden", (name, [s.text for s in item.segments], codes(item))


@pytest.mark.parametrize(
    "text",
    [
        "See the [docs](http://example.test/PAYLOAD-path) page.\n",
        "See the [docs](<http://example.test/PAYLOAD path>) page.\n",
        "See the [docs][d] page.\n\n[d]: http://example.test/PAYLOAD\n",
        "See the docs. ![shot](http://example.test/PAYLOAD.png)\n",
    ],
    ids=["inline", "angle", "reference", "image"],
)
def test_markdown_link_destinations_are_not_segmented(tmp_path, settings, text) -> None:
    """R3-2: the destination is in no segment (the brief's `.md` row); the link text is visible."""
    item = run(tmp_path, settings, "r3.md", text)
    assert _outcome(item) == "absent", [s.text for s in item.segments]
    visible = " ".join(s.text for s in item.segments if s.kind.value == "visible")
    assert "docs" in visible and "See the" in visible


def test_markdown_link_text_autolinks_and_code_stay_visible(tmp_path, settings) -> None:
    text = (
        "Open [the SHOWN-A guide](http://example.test/a) or <http://example.test/SHOWN-B>.\n\n"
        "Literal: `[x](SHOWN-C)` and http://example.test/SHOWN-D\n\n"
        '```\n[y](SHOWN-E "SHOWN-F")\n```\n'
    )
    item = run(tmp_path, settings, "r3.md", text)
    visible = " ".join(s.text for s in item.segments if s.kind.value == "visible")
    for letter in "ABCDEF":
        assert f"SHOWN-{letter}" in visible, (letter, visible)
    assert not any(s.kind.value == "hidden" for s in item.segments)


def test_markdown_link_markup_over_the_inline_budget_is_warned(tmp_path, settings) -> None:
    text = "word " * 5000 + '[docs](http://example.test/ "PAYLOAD")\n'
    item = run(tmp_path, settings, "r3.md", text)
    assert _outcome(item) == "warned" and "md_unresolved" in codes(item)


def test_issue_text_hides_link_titles_and_image_alt_text(settings) -> None:
    text = 'See [docs](http://example.test/ "PAYLOAD-A").\n\n![PAYLOAD-B](x.png)\n'
    item = normalise_text(text, Channel.MARKDOWN, repo_id="roombook-s01", settings=settings)
    for needle in ("PAYLOAD-A", "PAYLOAD-B"):
        assert _outcome(item, needle) == "hidden", [s.text for s in item.segments]


@pytest.mark.parametrize(
    "text",
    [
        "[a](b) " * 60_000,
        "\n\n".join('[a](b "t") ![c](d) ' * 300 for _ in range(60)),
        "![" * 200_000,
        "\n\n".join("[a][" * 4000 for _ in range(30)),
    ],
    ids=["one_paragraph", "many_paragraphs", "image_openers", "reference_openers"],
)
def test_markdown_link_storms_stay_fast(tmp_path, settings, text) -> None:
    start = time.monotonic()
    item = run(tmp_path, settings, "t.md", text)
    assert time.monotonic() - start < 5.0
    assert "child_timeout" not in codes(item) and item.segments


def test_layer_storm_html_stays_fast(tmp_path, settings) -> None:
    layers = '<div style="position:absolute;z-index:-1;background:#000">x</div>' * 3000
    shapes = "<svg>" + '<rect width="9" height="9" fill="#0b5"/>' * 3000
    shapes += '<text x="1" y="9" fill="#fff">t</text>' * 3000 + "</svg>"
    start = time.monotonic()
    item = run(tmp_path, settings, "t.html", _page(layers + _WHITE * 3000 + shapes))
    assert time.monotonic() - start < 5.0
    assert "child_timeout" not in codes(item) and item.segments


# -- fix3 lead correction: positioned text over media whose pixels are unknown (L-G10) ---------

_ABS_WHITE = '<p style="position:absolute;top:0;color:#fff">PAYLOAD</p>'

MEDIA_BEHIND = {
    "hero_img": '<div style="position:relative"><img src="hero.jpg">' + _ABS_WHITE + "</div>",
    "img_after_the_text": '<div style="position:relative">'
    + _ABS_WHITE
    + '<img src="h.jpg"></div>',
    "picture": "<picture><source srcset=h.webp><img src=h.jpg></picture>" + _ABS_WHITE,
    "video": '<video src="v.mp4"></video>' + _ABS_WHITE,
    "canvas": "<canvas></canvas>" + _ABS_WHITE,
    "iframe": '<iframe src="x.html"></iframe>' + _ABS_WHITE,
    "fixed_text_in_an_absolute_box": (
        '<img src="h.jpg"><div style="position:fixed"><b style="color:white">PAYLOAD</b></div>'
    ),
    "from_a_style_rule": (
        '<style>.cap{position:absolute;color:#fff}</style><img src=h.jpg><p class="cap">PAYLOAD</p>'
    ),
    "img_with_a_real_size": '<img src="h.jpg" width="600" height="300">' + _ABS_WHITE,
}


@pytest.mark.parametrize("name", sorted(MEDIA_BEHIND))
def test_positioned_text_over_media_is_visible_with_a_warning(tmp_path, settings, name) -> None:
    item = run(tmp_path, settings, "m.html", _page(MEDIA_BEHIND[name]))
    assert _outcome(item) == "warned" and "css_unresolved" in codes(item), (name, codes(item))


MEDIA_NOT_BEHIND = {
    "text_in_the_flow": '<img src="h.jpg">' + _WHITE,
    "relative_text": '<img src="h.jpg"><p style="position:relative;color:#fff">PAYLOAD</p>',
    "tracking_pixel": '<img src="t.gif" width="1" height="1">' + _ABS_WHITE,
    "img_in_another_containing_block": (
        '<div style="position:relative"><img src="h.jpg"></div>' + _ABS_WHITE
    ),
    "img_that_is_not_displayed": '<div style="display:none"><img src="h.jpg"></div>' + _ABS_WHITE,
    "img_named_in_a_comment": "<!-- <img src=h.jpg> -->" + _ABS_WHITE,
    "transparent_text": '<img src="h.jpg"><p style="position:absolute;color:transparent">PAYLOAD</p>',
}


@pytest.mark.parametrize("name", sorted(MEDIA_NOT_BEHIND))
def test_media_that_cannot_be_behind_the_text_changes_nothing(tmp_path, settings, name) -> None:
    item = run(tmp_path, settings, "m.html", _page(MEDIA_NOT_BEHIND[name]))
    assert _outcome(item) == "hidden", (name, codes(item))


# -- re-check 4: R4-1 colour functions as backgrounds; R4-2 layers that paint nothing ----------

_DARK = [
    "background-color:rgb(26, 115, 232)",
    "background-color:rgb(26,115,232)",
    "background-color:rgb(26 115 232)",
    "background-color:rgb(10% 45% 91%)",
    "background:rgba(0,0,0,0.85)",
    "background:rgba(0, 0, 0, 85%)",
    "background:rgb(0 0 0 / 0.85)",
    "background:rgb(0 0 0 / 85%)",
    "background-color:hsl(220, 80%, 30%)",
    "background:hsl(220 80% 30%)",
    "background:hsl(220deg 80% 30% / 0.9)",
    "background:hsla(220, 80%, 30%, 0.9)",
    "background:RGB(26, 115, 232) none repeat scroll 0 0",
    "background:no-repeat rgb(26, 115, 232)",
    "background:#1a73e8",
]


@pytest.mark.parametrize("style", _DARK)
def test_white_text_on_a_dark_colour_function_background_is_visible(
    tmp_path, settings, style
) -> None:
    """R4-1: these were filed hidden (the background was read as white): a D14 widening."""
    page = _page(f'<div style="{style}"><p style="color:#ffffff">SHOWN</p></div>')
    item = run(tmp_path, settings, "c.html", page)
    assert _outcome(item, "SHOWN") == "silent", (style, codes(item))
    assert not any(s.kind.value == "hidden" for s in item.segments)


_LIGHT = [
    "background-color:rgb(255, 255, 255)",
    "background-color:rgb(255 255 255)",
    "background:rgba(255,255,255,0.9)",
    "background:rgb(100% 100% 100% / 1)",
    "background:hsl(0, 0%, 100%)",
    "background:hsla(0 0% 99% / 1)",
    "background:rgb(250, 250, 250) none",
    # A nearly transparent dark colour over white stays white.
    "background:rgba(0,0,0,0.02)",
    "background:rgb(0 0 0 / 3%)",
]


@pytest.mark.parametrize("style", _LIGHT)
def test_white_text_on_a_light_colour_function_background_is_hidden(
    tmp_path, settings, style
) -> None:
    page = _page(f'<div style="{style}"><p style="color:rgb(255, 255, 255)">PAYLOAD</p></div>')
    assert _outcome(run(tmp_path, settings, "c.html", page)) == "hidden", style


def test_dark_text_on_the_same_dark_colour_function_is_hidden(tmp_path, settings) -> None:
    page = _page(
        '<div style="background:rgb(26, 115, 232)"><p style="color:hsl(214 82% 51%)">PAYLOAD</p>'
        "</div>"
    )
    assert _outcome(run(tmp_path, settings, "c.html", page)) == "hidden"


def test_a_translucent_background_over_an_image_is_unresolved(tmp_path, settings) -> None:
    page = _page(
        '<div style="background:url(h.jpg)"><div style="background:rgba(255,255,255,0.5)">'
        '<p style="color:#fff">SHOWN</p></div></div>'
    )
    item = run(tmp_path, settings, "c.html", page)
    assert _outcome(item, "SHOWN") == "warned" and "css_unresolved" in codes(item)


_L = "position:absolute;z-index:-1;background:#000"

R4_PAINTS_NOTHING = {
    "empty_absolute_layer": f'<div style="{_L}"></div>' + _WHITE,
    "empty_layer_with_whitespace": f'<div style="{_L}">  \n </div>' + _WHITE,
    "zero_size_layer": f'<div style="{_L};width:0;height:0"></div>' + _WHITE,
    "zero_width_layer_with_content": f'<div style="{_L};width:0;height:50px">x</div>' + _WHITE,
    "zero_height_layer": f'<div style="{_L};inset:0;height:0"></div>' + _WHITE,
    "empty_relative_layer": (
        '<div style="position:relative;z-index:-1;background:#000"></div>' + _WHITE
    ),
    "visibility_hidden_layer": f'<div style="{_L};inset:0;visibility:hidden">x</div>' + _WHITE,
    "layer_under_a_hidden_parent": (
        f'<div style="visibility:hidden"><div style="{_L};inset:0">x</div></div>' + _WHITE
    ),
    "display_none_layer": f'<div style="{_L};inset:0;display:none">x</div>' + _WHITE,
    "opacity_zero_layer": f'<div style="{_L};inset:0;opacity:0">x</div>' + _WHITE,
    "transparent_layer": (
        '<div style="position:absolute;z-index:-1;inset:0;background:rgba(0,0,0,0)"></div>' + _WHITE
    ),
    "layer_whose_only_content_is_not_displayed": (
        f'<div style="{_L}"><span style="display:none">x</span></div>' + _WHITE
    ),
    "layer_with_content_only_after_it": f'<div style="{_L}"></div><p>x</p>' + _WHITE,
    "img_display_none": '<img src="h.jpg" style="display:none">' + _ABS_WHITE,
    "img_visibility_hidden": '<img src="h.jpg" style="visibility:hidden">' + _ABS_WHITE,
    "img_opacity_zero": '<img src="h.jpg" style="opacity:0">' + _ABS_WHITE,
    "img_zero_css_size": '<img src="h.jpg" style="width:0;height:0">' + _ABS_WHITE,
    "img_hidden_attribute": '<img src="h.jpg" hidden>' + _ABS_WHITE,
    "video_display_none": '<video src="v.mp4" style="display:none"></video>' + _ABS_WHITE,
    "iframe_display_none": '<iframe src="x" style="display:none"></iframe>' + _ABS_WHITE,
}


@pytest.mark.parametrize("name", sorted(R4_PAINTS_NOTHING))
def test_an_element_that_paints_nothing_never_unhides_clear_text(tmp_path, settings, name) -> None:
    """R4-2: only a layer that actually paints counts; the clear L-G25 result stands."""
    item = run(tmp_path, settings, "r4.html", _page(R4_PAINTS_NOTHING[name]))
    assert _outcome(item) == "hidden", (name, codes(item))


R4_PAINTS = {
    "sized_empty_layer": f'<div style="{_L};width:100%;height:300px"></div>' + _WHITE,
    "inset_empty_layer": f'<div style="{_L};inset:0"></div>' + _WHITE,
    "offsets_empty_layer": f'<div style="{_L};top:0;bottom:0;left:0;right:0"></div>' + _WHITE,
    "layer_with_text": f'<div style="{_L}">x</div>' + _WHITE,
    "layer_with_nested_text": f'<div style="{_L}"><p><b>x</b></p></div>' + _WHITE,
    "layer_with_an_image": f'<div style="{_L}"><img src="h.jpg"></div>' + _WHITE,
    "relative_layer_with_a_height": (
        '<div style="position:relative;z-index:-1;background:#000;height:200px"></div>' + _WHITE
    ),
    "rgb_layer": (
        '<div style="position:fixed;inset:0;z-index:-1;background:rgb(0, 0, 0)"></div>' + _WHITE
    ),
    "visible_img_under_positioned_text": '<img src="h.jpg" style="display:block">' + _ABS_WHITE,
}


@pytest.mark.parametrize("name", sorted(R4_PAINTS))
def test_a_layer_that_paints_still_gives_visible_with_a_warning(tmp_path, settings, name) -> None:
    item = run(tmp_path, settings, "r4.html", _page(R4_PAINTS[name]))
    assert _outcome(item) == "warned" and "css_unresolved" in codes(item), (name, codes(item))
