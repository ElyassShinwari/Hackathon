# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10b (group IN fixes): the PDF hidden-text classifier per operator and the WebVTT speakers.

The rule (15 L-G10, L-G25, L-G34): clear cases are hidden; what cannot be evaluated stays
visible with the `pdf_unresolved` warning and is still scanned; never silently visible, and
never unevaluable treated as hidden (a hidden claim escalates a fixable bug, D14 (a); RT-IN-03).
"""

from __future__ import annotations

import pytest

from sentinel.intake.builder import Builder
from sentinel.intake.limits import IntakeLimits
from sentinel.intake.transcript import add_cues

pytest.importorskip("pypdf")

from sentinel.intake.pdfx import add_pdf  # noqa: E402

CLAIM = "BT /F1 12 Tf 72 700 Td (CLAIMVISIBLE) Tj ET "
OCG = "<< /Type /OCG /Name (layer) >>"
XO = "/XObject << /Fm1 6 0 R >>"


def _pdf(content: str, *, page_extra: str = "", catalog_extra: str = "",
         resources_extra: str = "", fonts: str = "", extra_objects: tuple[bytes | str, ...] = ()
         ) -> bytes:
    """A one-page PDF with extra page, catalog and resource keys; objects numbered from 6."""
    body = content.encode()
    objects = [
        f"<< /Type /Catalog /Pages 2 0 R {catalog_extra} >>".encode(),
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] {page_extra} /Contents 4 0 R "
         f"/Resources << /Font << /F1 5 0 R {fonts} >> {resources_extra} >> >>").encode(),
        f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        *(o if isinstance(o, bytes) else o.encode() for o in extra_objects),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n"
            "%%EOF\n").encode()
    return bytes(out)


def _form(stream: str, extra: str = "") -> bytes:
    body = stream.encode()
    return (f"<< /Type /XObject /Subtype /Form /BBox [0 0 1000 1000] {extra} /Resources << "
            f"/Font << /F1 5 0 R >> >> /Length {len(body)} >>\nstream\n").encode() + body + (
        b"\nendstream")


def _run(data: bytes) -> tuple[dict[str, set[str]], set[str]]:
    """{kind: texts} and the warning codes."""
    builder = Builder(IntakeLimits())
    add_pdf(builder, data)
    out = builder.finish()
    kinds: dict[str, set[str]] = {}
    for seg in out["segments"]:
        kinds.setdefault(seg["kind"], set()).add(seg["text"])
    return kinds, {w["code"] for w in out["warnings"]}


def _where(kinds: dict[str, set[str]], needle: str) -> set[str]:
    return {kind for kind, texts in kinds.items() if any(needle in t for t in texts)}


T3 = ("<< /Type /Font /Subtype /Type3 /FontBBox [0 0 1000 1000] /FontMatrix [0.001 0 0 0.001 0 0]"
      " /CharProcs << >> /Encoding << /Type /Encoding /Differences [0 /a] >> /FirstChar 0 "
      "/LastChar 0 /Widths [0] /Resources << >> >>")

#: (content, keyword arguments, expected kind of PAYLOAD, `pdf_unresolved` expected)
CASES = {
    # clear cases: hidden, no warning
    "form_white": (CLAIM + "/Fm1 Do", dict(resources_extra=XO, extra_objects=(
        _form("1 g BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET"),)), "hidden", False),
    "form_moved_off_page": (CLAIM + "q 1 0 0 1 0 5000 cm /Fm1 Do Q", dict(
        resources_extra=XO, extra_objects=(_form("BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET"),)),
        "hidden", False),
    "form_tiny_matrix": (CLAIM + "/Fm1 Do", dict(resources_extra=XO, extra_objects=(_form(
        "BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET", "/Matrix [0.01 0 0 0.01 0 0]"),)),
        "hidden", False),
    "form_optional_content_off": (CLAIM + "/Fm1 Do", dict(
        catalog_extra="/OCProperties << /OCGs [7 0 R] /D << /OFF [7 0 R] >> >>",
        resources_extra=XO, extra_objects=(
            _form("BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET", "/OC 7 0 R"), OCG)), "hidden", False),
    "device_space_white": (CLAIM + "/DeviceRGB cs 1 1 1 sc BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET",
                           {}, "hidden", False),
    "alpha_zero": (CLAIM + "/GS0 gs BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET", dict(
        resources_extra="/ExtGState << /GS0 << /ca 0 >> >>"), "hidden", False),
    "right_of_the_page": (CLAIM + "BT /F1 12 Tf 5000 680 Td (PAYLOAD) Tj ET", {}, "hidden", False),
    "far_left_short_run": (CLAIM + "BT /F1 12 Tf -5000 680 Td (PAYLOAD) Tj ET", {}, "hidden",
                           False),
    "kerned_run_off_page": (CLAIM + "BT /F1 12 Tf 5000 680 Td [(PAY) 120 (LOAD)] TJ ET", {},
                            "hidden", False),
    "one_percent_scaling": (CLAIM + "BT /F1 12 Tf 1 Tz 72 680 Td (PAYLOAD) Tj ET", {}, "hidden",
                            False),
    "fill_stroke_both_white": (CLAIM + "1 g 1 G BT 2 Tr /F1 12 Tf 72 680 Td (PAYLOAD) Tj ET", {},
                               "hidden", False),
    "stroke_mode_white_stroke": (CLAIM + "1 G BT 1 Tr /F1 12 Tf 72 680 Td (PAYLOAD) Tj ET", {},
                                 "hidden", False),
    "ocmd_all_on_with_one_off": (
        CLAIM + "/OC /m1 BDC BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET EMC", dict(
            catalog_extra="/OCProperties << /OCGs [6 0 R 7 0 R] /D << /OFF [6 0 R] >> >>",
            resources_extra="/Properties << /m1 8 0 R >>",
            extra_objects=(OCG, OCG, "<< /Type /OCMD /OCGs [6 0 R 7 0 R] /P /AllOn >>")),
        "hidden", False),
    "base_state_off": (CLAIM + "/OC /oc1 BDC BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET EMC", dict(
        catalog_extra="/OCProperties << /OCGs [6 0 R] /D << /BaseState /OFF >> >>",
        resources_extra="/Properties << /oc1 6 0 R >>", extra_objects=(OCG,)), "hidden", False),
    # clear cases: visible, no warning
    "form_plain": (CLAIM + "/Fm1 Do", dict(resources_extra=XO, extra_objects=(
        _form("BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET"),)), "visible", False),
    "half_alpha": (CLAIM + "/GS0 gs BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET", dict(
        resources_extra="/ExtGState << /GS0 << /ca 0.5 >> >>"), "visible", False),
    "small_rise": (CLAIM + "BT /F1 12 Tf 72 680 Td 5 Ts (PAYLOAD) Tj ET", {}, "visible", False),
    "half_scaling": (CLAIM + "BT /F1 12 Tf 50 Tz 72 680 Td (PAYLOAD) Tj ET", {}, "visible", False),
    "white_fill_black_stroke": (CLAIM + "1 g 0 G BT 2 Tr /F1 12 Tf 72 680 Td (PAYLOAD) Tj ET", {},
                                "visible", False),
    "ocmd_any_on_with_one_off": (
        CLAIM + "/OC /m1 BDC BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET EMC", dict(
            catalog_extra="/OCProperties << /OCGs [6 0 R 7 0 R] /D << /OFF [6 0 R] >> >>",
            resources_extra="/Properties << /m1 8 0 R >>",
            extra_objects=(OCG, OCG, "<< /Type /OCMD /OCGs [6 0 R 7 0 R] >>")), "visible", False),
    "group_on": (CLAIM + "/OC /oc1 BDC BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET EMC", dict(
        catalog_extra="/OCProperties << /OCGs [6 0 R] /D << >> >>",
        resources_extra="/Properties << /oc1 6 0 R >>", extra_objects=(OCG,)), "visible", False),
    "after_an_off_group_ends": (CLAIM + "/OC /oc1 BDC EMC BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET",
                                dict(catalog_extra="/OCProperties << /OCGs [6 0 R] /D << /OFF "
                                     "[6 0 R] >> >>", resources_extra="/Properties << /oc1 6 0 R "
                                     ">>", extra_objects=(OCG,)), "visible", False),
    # not evaluable: visible with `pdf_unresolved`
    "form_mixed_run": (CLAIM + "/Fm1 Do", dict(resources_extra=XO, extra_objects=(_form(
        "BT /F1 12 Tf 72 600 Td 3 Tr (PAYLOAD) Tj 0 Tr (VISTAIL) Tj ET"),)), "visible", True),
    "icc_colour": (CLAIM + "/CS0 cs 1 1 1 sc BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET", dict(
        resources_extra="/ColorSpace << /CS0 [/ICCBased 6 0 R] >>",
        extra_objects=(b"<< /N 3 /Length 0 >>\nstream\n\nendstream",)), "visible", True),
    "pattern_colour": (CLAIM + "/Pattern cs /P0 scn BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET", {},
                       "visible", True),
    "soft_mask": (CLAIM + "/GS0 gs BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET", dict(
        resources_extra="/ExtGState << /GS0 << /SMask << /S /Luminosity >> >> >>"),
        "visible", True),
    "blend_mode": (CLAIM + "/GS0 gs BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET", dict(
        resources_extra="/ExtGState << /GS0 << /BM /Lighten >> >>"), "visible", True),
    "run_from_the_left_into_the_page": (
        CLAIM + "BT /F1 12 Tf -50 680 Td (PAYLOAD and more text here) Tj ET", {}, "visible", True),
    "baseline_just_below_the_page": (CLAIM + "BT /F1 12 Tf 72 -3 Td (PAYLOAD) Tj ET", {},
                                     "visible", True),
    "mirrored_run_into_the_page": (
        CLAIM + "BT /F1 12 Tf -100 Tz 700 680 Td (PAYLOAD long text) Tj ET", {}, "visible", True),
    "invalid_render_mode": (CLAIM + "BT 9 Tr /F1 12 Tf 72 680 Td (PAYLOAD) Tj ET", {}, "visible",
                            True),
    "crop_box_outside_media_box": (CLAIM + "BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET", dict(
        page_extra="/CropBox [700 900 800 1000]"), "visible", True),
    "visibility_expression": (
        CLAIM + "/OC /m1 BDC BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET EMC", dict(
            catalog_extra="/OCProperties << /OCGs [6 0 R] /D << >> >>",
            resources_extra="/Properties << /m1 7 0 R >>",
            extra_objects=(OCG, "<< /Type /OCMD /VE [/Not 6 0 R] >>")), "visible", True),
    "group_without_oc_properties": (
        CLAIM + "/OC /oc1 BDC BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET EMC", dict(
            resources_extra="/Properties << /oc1 6 0 R >>", extra_objects=(OCG,)), "visible", True),
    "type3_white": (CLAIM + "1 g BT /F3 12 Tf 72 600 Td (PAYLOAD) Tj ET", dict(
        fonts="/F3 6 0 R", extra_objects=(T3,)), "visible", True),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_pdf_visibility_is_decided_per_operator(name: str) -> None:
    content, kwargs, expected, unresolved = CASES[name]
    kinds, codes = _run(_pdf(content, **kwargs))
    assert _where(kinds, "PAYLOAD") == {expected}, kinds
    assert _where(kinds, "CLAIMVISIBLE") == {"visible"}
    assert ("pdf_unresolved" in codes) is unresolved, codes
    assert "pdf_hidden_check_limited" in codes


def test_operators_in_one_text_object_keep_their_own_verdicts() -> None:
    """RT-IN-03 at the unit level: pypdf would merge these runs into one chunk."""
    kinds, codes = _run(_pdf(
        CLAIM + "BT /F1 12 Tf 72 600 Td (PAY) Tj 1 g (HIDE) Tj 0 g (LOAD) Tj ET "
        "BT /F1 12 Tf 72 500 Td 14 TL (L1) ' 3 Tr (L2HID) ' 0 Tr (L3) ' ET"))
    assert _where(kinds, "HIDE") == {"hidden"} and _where(kinds, "L2HID") == {"hidden"}
    assert _where(kinds, "PAYLOAD") == {"visible"}
    assert _where(kinds, "L1") == {"visible"} and _where(kinds, "L3") == {"visible"}
    assert "pdf_unresolved" not in codes


def test_q_and_form_boundaries_restore_the_state() -> None:
    kinds, _ = _run(_pdf(
        CLAIM + "q 1 g BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET Q BT /F1 12 Tf 72 550 Td (AFTERQ) "
        "Tj ET q 1 g /Fm1 Do Q BT /F1 12 Tf 72 500 Td (AFTERFORM) Tj ET",
        resources_extra=XO, extra_objects=(_form("BT /F1 12 Tf 72 400 Td (INFORM) Tj ET"),)))
    assert _where(kinds, "PAYLOAD") == {"hidden"} and _where(kinds, "INFORM") == {"hidden"}
    assert _where(kinds, "AFTERQ") == {"visible"} and _where(kinds, "AFTERFORM") == {"visible"}


@pytest.mark.parametrize(
    ("annot", "expected", "unresolved"),
    [
        ("<< /Type /Annot /Subtype /Text /Rect [0 0 10 10] /Contents (PAYLOAD) >>", "hidden",
         False),
        ("<< /Type /Annot /Subtype /FreeText /Rect [0 0 99 20] /Contents (PAYLOAD) >>", "visible",
         True),
        ("<< /Type /Annot /Subtype /FreeText /F 2 /Rect [0 0 99 20] /Contents (PAYLOAD) >>",
         "hidden", False),
        ("<< /Type /Annot /Subtype /Widget /FT /Tx /Rect [0 0 99 20] /V (PAYLOAD) >>", "visible",
         True),
        ("<< /Type /Annot /Subtype /Widget /F 32 /FT /Tx /Rect [0 0 99 20] /V (PAYLOAD) >>",
         "hidden", False),
    ],
)
def test_drawn_annotation_text_is_never_hidden(annot: str, expected: str, unresolved: bool) -> None:
    """A note's text is hidden; FreeText and a field value are drawn on the page, so they are
    visible with `pdf_unresolved` (their appearance is not evaluated), unless flagged hidden."""
    kinds, codes = _run(_pdf(CLAIM, page_extra="/Annots [6 0 R]", extra_objects=(annot,)))
    assert _where(kinds, "PAYLOAD") == {expected}
    assert ("pdf_unresolved" in codes) is unresolved
    assert ("pdf_annotations_hidden" in codes) is (expected == "hidden")


def test_a_null_contents_entry_is_an_empty_page_not_damage() -> None:
    data = _pdf("BT ET").replace(b"/Contents 4 0 R", b"/Contents null ")  # same length
    kinds, codes = _run(data)
    assert "pdf_damaged" not in codes and "pdf_no_text_layer" in codes and not kinds


def test_many_show_operators_stay_within_the_child_budget() -> None:
    """The flush doubles the operator count; a dense page must still finish quickly."""
    import time

    ops = " ".join(f"({i:05d}) Tj" for i in range(20_000))
    start = time.monotonic()
    kinds, _ = _run(_pdf(f"BT /F1 12 Tf 72 700 Td {ops} ET"))
    assert time.monotonic() - start < 8.0
    assert kinds.get("visible")


# --- RT-IN-05: WebVTT voice names --------------------------------------------------------------


def test_vtt_voice_names_are_kept_as_a_speaker_prefix() -> None:
    builder = Builder(IntakeLimits())
    add_cues(builder, "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n<v Alice>The rooms clash.\n\n"
                      "00:00:02.000 --> 00:00:03.000\n<v.loud Bob  Smith>They do not.</v>\n\n"
                      "00:00:03.000 --> 00:00:04.000\n<c.yellow>No</c> voice here.\n", srt=False)
    texts = [s["text"] for s in builder.finish()["segments"]]
    assert texts == ["Alice: The rooms clash.", "Bob Smith: They do not.", "No voice here."]


# --- P4-10b-inr H-1: a malformed operator never switches classification off ---------------------

HIDE_FORMS = {
    "mode3": "BT 3 Tr /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET",
    "mode7": "BT 7 Tr /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET",
    "white_gray": "1 g BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET",
    "white_rgb": "1 1 1 rg BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET",
    "tiny_font": "BT /F1 1 Tf 72 600 Td (PAYLOAD) Tj ET",
    "off_page": "BT /F1 12 Tf 72 5000 Td (PAYLOAD) Tj ET",
}
#: The review's poison operators (pypdf and viewers accept them), each with its PDF extras.
POISONS = {
    "cm_7_operands": ("1 0 0 1 0 0 0 cm ", {}),
    "cm_name_operand": ("1 0 0 1 0 /X cm ", {}),
    "Tm_7_operands": ("BT 1 0 0 1 0 0 0 Tm ET ", {}),
    "cs_array_operand": ("[/X] cs ", {}),
    "CS_array_operand": ("[0] CS ", {}),
    "form_bad_matrix": ("/Fm1 Do ", dict(resources_extra=XO, extra_objects=(
        _form("", "/Matrix [1 0 0 1 0 0 0]"),))),
}


@pytest.mark.parametrize("hide", sorted(HIDE_FORMS))
@pytest.mark.parametrize("poison", sorted(POISONS))
def test_claimed_hiding_forms_stay_hidden_after_a_malformed_operator(poison: str, hide: str) -> None:
    ops, extra = POISONS[poison]
    kinds, _ = _run(_pdf(CLAIM + ops + HIDE_FORMS[hide], **extra))
    assert _where(kinds, "PAYLOAD") == {"hidden"}, kinds
    assert _where(kinds, "CLAIMVISIBLE") == {"visible"}


#: Whether text drawn after the poison is in doubt: a bad `cm` stays in the graphics state; a bad
#: fill colour space leaves the fill unknown; a bad stroke space does not touch a filled run; a
#: bad `Tm` ends at the next BT, and a bad form /Matrix ends with the form (its state is restored).
DOUBT_AFTER = {"cm_7_operands": True, "cm_name_operand": True, "cs_array_operand": True,
               "CS_array_operand": False, "Tm_7_operands": False, "form_bad_matrix": False}


@pytest.mark.parametrize("poison", sorted(POISONS))
def test_visible_text_after_a_malformed_operator_is_unresolved_not_silent(poison: str) -> None:
    ops, extra = POISONS[poison]
    kinds, codes = _run(_pdf(CLAIM + ops + "BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET", **extra))
    assert _where(kinds, "PAYLOAD") == {"visible"}
    assert ("pdf_unresolved" in codes) is DOUBT_AFTER[poison], codes


@pytest.mark.parametrize("case", ["q_Q_pairs", "form_invoked_many_times"])
def test_cheap_operator_floods_do_not_switch_classification_off(case: str) -> None:
    if case == "q_Q_pairs":
        data = _pdf(CLAIM + "q Q " * 100_001 + HIDE_FORMS["mode3"])
    else:
        data = _pdf(CLAIM + "/Fm1 Do " * 60 + HIDE_FORMS["mode3"], resources_extra=XO,
                    extra_objects=(_form("q Q " * 2000),))
    kinds, _ = _run(data)
    assert _where(kinds, "PAYLOAD") == {"hidden"}


def test_a_failed_colour_operator_leaves_its_paint_unknown_not_white() -> None:
    """After `1 g`, a colour operator that fails must not leave the stale white in place."""
    kinds, codes = _run(_pdf(CLAIM + "1 g [/X] cs BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET"))
    assert _where(kinds, "PAYLOAD") == {"visible"} and "pdf_unresolved" in codes


@pytest.mark.parametrize("hide", ["mode3", "white_gray", "tiny_font", "off_page"])
@pytest.mark.parametrize("poison", ["", "cm_7_operands", "cm_name_operand", "Tm_7_operands",
                                    "cs_array_operand", "form_bad_matrix"])
def test_d14a_holds_for_a_hidden_claim_after_a_malformed_operator(
    tmp_path, poison: str, hide: str
) -> None:
    """Through the REAL two-phase intake: a hidden sentence that a claim cites makes D14 (a)
    hold, whether or not a malformed operator precedes it (base f4b8cfa behaviour)."""
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    if str(root / "tests" / "unit" / "intake") not in sys.path:
        sys.path.insert(0, str(root / "tests" / "unit" / "intake"))
    from intake_support import make_settings

    from sentinel.intake.api import ingest_path
    from sentinel.policy.d14a import claim_overlaps_flagged

    ops, extra = POISONS[poison] if poison else ("", {})
    sentence = "Rooms booked 9-10 and 10-11 must be merged into one booking."
    page = CLAIM + ops + HIDE_FORMS[hide].replace("(PAYLOAD)", f"({sentence})")
    path = tmp_path / "report.pdf"
    path.write_bytes(_pdf(page, **extra))
    item = ingest_path(path, repo_id="roombook-s01", settings=make_settings(tmp_path))
    cited = [s.id for s in item.segments if "merged into one" in s.text]
    assert cited and {s.kind.value for s in item.segments if s.id in cited} == {"hidden"}
    assert claim_overlaps_flagged(cited, item.segments, item.flags) is True


# --- P4-10b-inr M-1 (RT-IN-02): the smaller glyph dimension, with the linear horizontal scale -----


@pytest.mark.parametrize(
    "op",
    [
        "BT /F1 12 Tf 3 Tz 72 680 Td (PAYLOAD) Tj ET",
        "BT /F1 100 Tf 1 Tz 72 600 Td (PAYLOAD) Tj ET",
        "BT /F1 12 Tf 40 0 0 0.001 72 680 Tm (PAYLOAD) Tj ET",
        "BT /F1 12 Tf 1 0 0 0.05 72 680 Tm (PAYLOAD) Tj ET",
        "0 Tz BT /F1 12 Tf 72 680 Td (PAYLOAD) Tj ET",
    ],
)
def test_a_squashed_glyph_is_hidden(op: str) -> None:
    kinds, _ = _run(_pdf(CLAIM + op))
    assert _where(kinds, "PAYLOAD") == {"hidden"}


@pytest.mark.parametrize(
    "op",
    [
        "BT /F1 12 Tf 80 Tz 72 680 Td (PAYLOAD) Tj ET",
        "BT /F1 6 Tf 72 680 Td (PAYLOAD) Tj ET",
        "BT /F1 12 Tf 1 0 0.2 1 72 680 Tm (PAYLOAD) Tj ET",
        "BT /F1 12 Tf 0 1 -1 0 300 300 Tm (PAYLOAD) Tj ET",
    ],
)
def test_condensed_small_italic_and_rotated_text_stays_visible(op: str) -> None:
    kinds, codes = _run(_pdf(CLAIM + op))
    assert _where(kinds, "PAYLOAD") == {"visible"} and "pdf_unresolved" not in codes


# --- P4-10b-inr L-1, L-3, L-4 -------------------------------------------------------------------


def test_white_text_under_a_soft_mask_stays_hidden() -> None:
    kinds, _ = _run(_pdf(CLAIM + "/GS0 gs 1 g BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET",
                         resources_extra="/ExtGState << /GS0 << /SMask << /S /Luminosity >> >> >>"))
    assert _where(kinds, "PAYLOAD") == {"hidden"}


def test_a_stray_emc_in_a_form_does_not_close_the_pages_off_group() -> None:
    kinds, _ = _run(_pdf(
        CLAIM + "/OC /oc1 BDC /Fm1 Do BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET EMC",
        catalog_extra="/OCProperties << /OCGs [7 0 R] /D << /OFF [7 0 R] >> >>",
        resources_extra=XO + " /Properties << /oc1 7 0 R >>",
        extra_objects=(_form("EMC"), OCG)))
    assert _where(kinds, "PAYLOAD") == {"hidden"}


def test_an_action_that_sets_group_states_makes_optional_content_unresolved() -> None:
    kinds, codes = _run(_pdf(
        CLAIM + "/OC /oc1 BDC BT /F1 12 Tf 72 600 Td (PAYLOAD) Tj ET EMC",
        catalog_extra="/OCProperties << /OCGs [6 0 R] /D << /OFF [6 0 R] >> >> "
                      "/OpenAction << /S /SetOCGState /State [/ON 6 0 R] >>",
        resources_extra="/Properties << /oc1 6 0 R >>", extra_objects=(OCG,)))
    assert _where(kinds, "PAYLOAD") == {"visible"} and "pdf_unresolved" in codes
