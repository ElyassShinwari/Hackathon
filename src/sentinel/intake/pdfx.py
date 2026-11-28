# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The `.pdf` adapter (brief G item 5; 02 §12; 04 TH-02; 10 S14b; 15 L-G10, L-G25, L-G34).

Needs `pypdf` (13 §2 L5). While it is not installed the adapter is NotBuilt: it adds the
`pdf_unavailable` warning and no segments (`PdfNotBuilt` is raised internally and caught here,
so the caller never sees it).

Each text-showing operator is classified on its own (P4-07 RT-IN-03): the page's content stream
gets a flush after every one, so pypdf hands back each operator's text separately, and the
adapter tracks the state itself (current and text matrices, font size, horizontal scaling `Tz`,
text rise `Ts`, render mode, fill and stroke colour with their colour spaces, constant alpha,
soft mask and blend mode, marked optional content, form XObjects with their /Matrix, /Resources
and /OC).

Hidden (the clear cases, L-G34; RT-IN-02, RT-IN-04):
- text render mode 3 or 7;
- the paint the render mode uses (fill for modes 0 and 4, stroke for 1 and 5, both for 2 and 6)
  is white or transparent in a device colour space (DeviceGray, RGB or CMYK): ink times alpha
  at most 0.08, also under a soft mask (which can only lower alpha);
- a glyph whose smaller dimension is 2 or less: the smallest singular value of font size times
  the linear horizontal scaling and the text and current matrices (so `0 Tz`, `3 Tz` at 12 pt
  and a squashed text matrix count);
- a run that lies wholly outside the visible page box (MediaBox intersected with CropBox),
  with its rise and a bound of its length from the font's widest glyph;
- content in an optional-content group that is OFF in the default configuration (an OCMD's
  /P policy is evaluated);
- annotation `/Contents` (a note shown only on demand), and any annotation text whose Hidden or
  NoView flag is set.

Not evaluable, so visible with the `pdf_unresolved` warning and still scanned (L-G10): another
colour space (ICC, Separation, Indexed, Pattern ...), a blend mode, or a soft mask on paint that
is not white, a Type 3 font, an invalid render mode, a run that starts off the page but may
reach it, optional content that cannot be evaluated (a visibility expression, an auto state, an
action that sets group states, a non-View intent, a group not listed), a crop box outside the
media box, text shown before a font is set, a form XObject run that mixes classifications, and
the text of a FreeText annotation or a form field's value (drawn through an appearance stream
that is not evaluated).

Malformed operators (P4-10b-inr H-1): recovery is per operator. An operator with bad operands is
ignored, as a viewer skips it, and leaves a doubt on the state it would have changed (a failed
colour operator leaves its paint unknown); later text whose state is in doubt is visible with
`pdf_unresolved`, while the clear hidden forms above still apply. Nothing switches the
classification off: there is no operator cap, and the q/Q and marked-content stacks hold far
more than a 2 MiB file can nest (past that the state is unknown, never dropped).
Not detected and not claimed: clipping paths, covered text, and glyph advances inside a line (a
run is placed at its operator's start). The `pdf_hidden_check_limited` warning on every PDF
states the limit.

Safety: parsed strictly, so a missing cross-reference table or truncated stream is
`pdf_damaged` and no text is taken (S14b); encrypted files are not decrypted; embedded files,
JavaScript and launch actions are never opened (their names are found with `bytes.find`); page,
annotation and character caps, and the parse child's timeout; no OCR.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, replace
from typing import Any

from sentinel.intake.builder import Builder

__all__ = ["PdfNotBuilt", "add_pdf"]

_ACTIVE = (b"/JavaScript", b"/JS", b"/Launch", b"/EmbeddedFile", b"/EmbeddedFiles")
_MAX_ANNOTS_PER_PAGE = 20
_INFO_FIELDS = (
    ("title", "Title"),
    ("author", "Author"),
    ("subject", "Subject"),
    ("keywords", "Keywords"),
)


class PdfNotBuilt(RuntimeError):
    """`pypdf` is not installed."""


def _load_pypdf() -> Any:
    try:
        import pypdf  # noqa: PLC0415 (optional dependency, loaded only in the parse child)
    except ImportError as exc:
        raise PdfNotBuilt("pypdf is not installed") from exc
    return pypdf


_SHOW_OPS = frozenset({b"Tj", b"TJ", b"'", b'"'})
#: A paint is invisible on a white page when its ink times its alpha is at most this (the old
#: white threshold: a gray of 0.92 or lighter).
_INK = 0.08
#: A run's bound in ems: the widest glyph assumed when the font gives no widths, and the band
#: around the baseline that holds ascenders and descenders.
_EM_WIDTH = 2.0
_EM_BAND = 1.5
#: A font whose widths cannot be read: its runs never count as wholly off the page.
_UNKNOWN_WIDTH = 1e6
#: The q/Q and marked-content stacks: far above what a 2 MiB file can nest; past it the state
#: is unknown (visible with `pdf_unresolved`), never dropped.
_MAX_STACK = 2_000_000
_MAX_TJ_ITEMS = 100_000
_MAX_WIDTHS = 10_000
_FILL_OPS = frozenset({b"g", b"rg", b"k", b"cs", b"sc", b"scn"})
_STROKE_OPS = frozenset({b"G", b"RG", b"K", b"CS", b"SC", b"SCN"})
_MOVE_OPS = frozenset({b"BT", b"Td", b"TD", b"Tm", b"T*"})
#: The operand of the `ET` inserted after each text-showing operator (the flush).
_FLUSH_MARK = "/SentinelFlush"
_DEVICE_SPACES = {"/DeviceGray": "gray", "/DeviceRGB": "rgb", "/DeviceCMYK": "cmyk"}
_NORMAL_BLEND = frozenset({"/Normal", "/Compatible"})
_IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

VISIBLE, HIDDEN, UNRESOLVED = "visible", "hidden", "unresolved"
Verdict = tuple[str, str]
Matrix = tuple[float, float, float, float, float, float]


def _has_glyphs(args: Any) -> bool:
    """True when a text-showing operator carries anything but whitespace."""
    stack = [args]
    seen = 0
    while stack and seen < 10_000:
        seen += 1
        item = stack.pop()
        if isinstance(item, (bytes, bytearray)):
            if item.strip(b" \t\r\n\x00"):
                return True
        elif isinstance(item, str):
            if item.strip():
                return True
        elif isinstance(item, (list, tuple)):
            stack.extend(item)
    return False


def _num(value: Any) -> float | None:
    if isinstance(value, (bytes, str)) or value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def _unit(value: float) -> float:
    return min(max(value, 0.0), 1.0)


def _mul(m: Matrix, n: Matrix) -> Matrix:
    """m × n for PDF matrices [a b c d e f] (row-vector convention)."""
    return (
        m[0] * n[0] + m[1] * n[2],
        m[0] * n[1] + m[1] * n[3],
        m[2] * n[0] + m[3] * n[2],
        m[2] * n[1] + m[3] * n[3],
        m[4] * n[0] + m[5] * n[2] + n[4],
        m[4] * n[1] + m[5] * n[3] + n[5],
    )


def _matrix(values: Any) -> Matrix | None:
    try:
        items = list(values)[:7]
    except TypeError:
        return None
    if len(items) != 6:
        return None
    nums = [_num(v) for v in items]
    if any(v is None for v in nums):
        return None
    return tuple(nums)  # type: ignore[return-value]


def _translate(tx: float, ty: float) -> Matrix:
    return (1.0, 0.0, 0.0, 1.0, tx, ty)


def _ink(space: str, values: list[float | None]) -> float | None:
    """0 for white, 1 for full ink; None when the colour cannot be evaluated."""
    if any(v is None for v in values):
        return None
    vals = [_unit(v) for v in values if v is not None]
    if space == "gray" and len(vals) == 1:
        return 1.0 - vals[0]
    if space == "rgb" and len(vals) == 3:
        return 1.0 - min(vals)
    if space == "cmyk" and len(vals) == 4:
        return max(vals)
    return None


def _rect(value: Any) -> tuple[float, float, float, float] | None:
    try:
        nums = [_num(v) for v in list(value)[:4]]
    except TypeError:
        return None
    if len(nums) != 4 or any(v is None for v in nums):
        return None
    x0, y0, x1, y1 = nums  # type: ignore[misc]
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))  # type: ignore[type-var]


def _disjoint(poly: list[tuple[float, float]], box: tuple[float, float, float, float]) -> bool:
    """True when the convex polygon and the box share no point (separating axes)."""
    left, bottom, right, top = box
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    if not all(math.isfinite(v) for v in xs + ys):
        return False
    if max(xs) < left or min(xs) > right or max(ys) < bottom or min(ys) > top:
        return True
    corners = ((left, bottom), (right, bottom), (right, top), (left, top))
    for index, (x1, y1) in enumerate(poly):
        x2, y2 = poly[(index + 1) % len(poly)]
        nx, ny = y2 - y1, x1 - x2
        if abs(nx) + abs(ny) < 1e-12:
            continue
        mine = [nx * x + ny * y for x, y in poly]
        theirs = [nx * x + ny * y for x, y in corners]
        if max(mine) < min(theirs) or min(mine) > max(theirs):
            return True
    return False


@dataclass(frozen=True)
class _Paint:
    space: str = "gray"
    #: 0 white .. 1 full ink; None when not evaluable (another colour space).
    ink: float | None = 1.0


@dataclass(frozen=True)
class _Font:
    type3: bool
    #: The widest advance in ems (at least `_EM_WIDTH`).
    em_width: float


@dataclass(frozen=True)
class _GState:
    #: None: unknown (restored past the q/Q depth cap).
    ctm: Matrix | None = _IDENTITY
    fill: _Paint = _Paint()
    stroke: _Paint = _Paint()
    fill_alpha: float = 1.0
    stroke_alpha: float = 1.0
    soft_mask: bool = False
    blend: bool = False
    alpha_unsure: bool = False
    font: _Font | None = None
    #: None: unknown (no `Tf` yet, or an invalid operand).
    font_size: float | None = None
    tz: float | None = 100.0
    ts: float | None = 0.0
    tr: int | None = 0
    tl: float | None = 0.0
    tc: float | None = 0.0
    tw: float | None = 0.0
    #: Why the state may differ from a viewer's after a malformed operator (ignored, as a viewer
    #: skips it): a VISIBLE verdict becomes UNRESOLVED; a clear hidden form stays hidden.
    doubt: str = ""


#: A state nothing is known about: every verdict is unresolved until operators set it again.
_UNKNOWN_GS = _GState(ctm=None, fill=_Paint("other", None), stroke=_Paint("other", None),
                      blend=True, tz=None, ts=None, tr=None, tl=None, tc=None, tw=None,
                      doubt="graphics state depth")


def _sets_ocg_state(action: Any) -> bool:
    """Whether an action dictionary (or its /Next chain, bounded) holds a SetOCGState action,
    which switches optional content in a viewer (inr L-4)."""
    stack = [action]
    seen = 0
    while stack and seen < 64:
        seen += 1
        item = stack.pop()
        try:
            item = item.get_object() if hasattr(item, "get_object") else item
        except Exception:  # noqa: BLE001
            continue
        if isinstance(item, (list, tuple)):
            stack.extend(list(item)[:16])
        elif hasattr(item, "get") and hasattr(item, "keys"):
            if _get(item, "/S") == "/SetOCGState":
                return True
            stack.extend(list(item.values())[:16])
    return False


def _font_info(font: Any) -> _Font:
    """Type 3 or not, and the widest advance in ems from /Widths or a CID font's /W and /DW."""
    try:
        font = font.get_object()
        subtype = _get(font, "/Subtype")
        if subtype == "/Type3":
            return _Font(True, _UNKNOWN_WIDTH)
        if subtype == "/Type0":
            desc = font["/DescendantFonts"].get_object()[0].get_object()
            values = [_num(_get(desc, "/DW", 1000))]
            widths = desc.get("/W")
        else:
            values = []
            widths = font.get("/Widths")
        stack = [widths.get_object()] if widths is not None else []
        seen = 0
        while stack and seen < _MAX_WIDTHS:
            seen += 1
            item = stack.pop()
            item = item.get_object() if hasattr(item, "get_object") else item
            if isinstance(item, (list, tuple)):
                stack.extend(item)
            else:
                values.append(_num(item))
        if seen >= _MAX_WIDTHS or any(v is None for v in values):
            return _Font(False, _UNKNOWN_WIDTH)
        widest = max((abs(v) for v in values if v is not None), default=0.0) / 1000.0
        return _Font(False, max(_EM_WIDTH, widest))
    except Exception:  # noqa: BLE001 (hostile font dictionaries)
        return _Font(False, _UNKNOWN_WIDTH)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """`obj[key]` resolved (pypdf's `get` returns an indirect reference as it is), or `default`."""
    value = obj.get(key, default)
    return value.get_object() if hasattr(value, "get_object") else value


def _names(value: Any) -> list[str]:
    value = value.get_object() if hasattr(value, "get_object") else value
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [v for v in value if isinstance(v, str)]
    return []


def _refs(value: Any) -> list[Any]:
    value = value.get_object() if hasattr(value, "get_object") else value
    return list(value) if isinstance(value, (list, tuple)) else []


def _key(ref: Any) -> tuple[int, int] | None:
    idnum, generation = getattr(ref, "idnum", None), getattr(ref, "generation", None)
    return (idnum, generation) if isinstance(idnum, int) and isinstance(generation, int) else None


class _OptionalContent:
    """The default configuration of /OCProperties (ISO 32000 8.11): which groups are OFF."""

    def __init__(self, root: Any) -> None:
        self.present = False
        self.unsure = ""
        self.listed: set[tuple[int, int]] = set()
        self.off: set[tuple[int, int]] = set()
        try:
            props = root.get("/OCProperties")
            if props is None:
                return
            props = props.get_object()
            self.present = True
            for ref in _refs(props.get("/OCGs"))[:_MAX_WIDTHS]:
                key = _key(ref)
                if key is not None:
                    self.listed.add(key)
            config = props.get("/D")
            config = config.get_object() if config is not None else {}
            base = _get(config, "/BaseState", "/ON")
            on = {_key(r) for r in _refs(config.get("/ON"))[:_MAX_WIDTHS]}
            off = {_key(r) for r in _refs(config.get("/OFF"))[:_MAX_WIDTHS]}
            self.off = (self.listed - on) if base == "/OFF" else off - {None}  # type: ignore[assignment]
            intent = _names(config.get("/Intent", "/View")) or ["/View"]
            if not {"/View", "/All"} & set(intent):
                self.unsure = "optional content intent"
            if _refs(config.get("/AS")):
                self.unsure = "optional content auto state"
            if _sets_ocg_state(root.get("/OpenAction")) or _sets_ocg_state(root.get("/AA")):
                self.unsure = "optional content set by an action"
        except Exception:  # noqa: BLE001
            self.unsure = "optional content properties"

    def _group(self, key: tuple[int, int] | None, obj: Any) -> str:
        if not self.present or key is None or key not in self.listed:
            return UNRESOLVED
        if not {"/View", "/All"} & set(_names(obj.get("/Intent", "/View")) or ["/View"]):
            return UNRESOLVED
        if self.unsure:
            return UNRESOLVED
        return HIDDEN if key in self.off else VISIBLE

    def state(self, key: tuple[int, int] | None, obj: Any) -> str:
        """VISIBLE, HIDDEN or UNRESOLVED for an /OC property list (an OCG or an OCMD)."""
        try:
            obj = obj.get_object()
            kind = _get(obj, "/Type")
            if kind == "/OCG":
                return self._group(key, obj)
            if kind != "/OCMD" or "/VE" in obj:
                return UNRESOLVED
            raw = obj.raw_get("/OCGs") if "/OCGs" in obj else None
            if raw is None:
                return VISIBLE
            target = raw.get_object()
            refs = list(target)[:64] if isinstance(target, (list, tuple)) else [raw]
            states = [self._group(_key(r), r.get_object()) for r in refs]
            if not states:
                return VISIBLE
            if UNRESOLVED in states:
                return UNRESOLVED
            on = [s == VISIBLE for s in states]
            policy = _get(obj, "/P", "/AnyOn")
            shown = {
                "/AnyOn": any(on),
                "/AllOn": all(on),
                "/AnyOff": not all(on),
                "/AllOff": not any(on),
            }.get(policy)
            if shown is None:
                return UNRESOLVED
            return VISIBLE if shown else HIDDEN
        except Exception:  # noqa: BLE001
            return UNRESOLVED


class _PageScan:
    """The per-page state machine behind `visitor_operand_before`/`_after` and `visitor_text`.

    Recovery is per operator (P4-10b-inr H-1): an operator with malformed operands is ignored, as
    a viewer skips it, and leaves a doubt on the state it would have changed. A doubt turns a
    VISIBLE verdict into UNRESOLVED (visible with `pdf_unresolved`) and never touches a clear
    hidden form (render mode 3 or 7, white or transparent paint, size, off the page, OFF content),
    so a bad operator can neither switch classification off nor hide visible text."""

    def __init__(
        self,
        resources: Any,
        box: tuple[float, float, float, float],
        box_unsure: bool,
        optional: _OptionalContent,
        limit: int,
        oc_unsure: str = "",
    ) -> None:
        self.resources = resources
        self.box = (box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1)
        self.box_unsure = box_unsure
        self.optional = optional
        self.limit = limit
        self.gs = _GState()
        self.saved: list[_GState] = []
        self.base = 0
        self.q_overflow = 0
        self.tm: Matrix | None = _IDENTITY
        self.tlm: Matrix | None = _IDENTITY
        self.tm_doubt = ""
        self.doubt_all = ""
        self.oc: list[str] = []
        self.oc_hidden = 0
        self.oc_unsure = 0
        self.oc_base = 0
        self.oc_overflow = 0
        self.oc_broken = False
        self.oc_action = oc_unsure
        self.frames: list[tuple[Any, ...]] = []
        self.fonts: dict[tuple[int, str], _Font] = {}
        self.op = b""
        self.current: Verdict | None = None
        self.since: set[Verdict] = set()
        self.visible: list[str] = []
        self.hidden: list[str] = []
        self.unresolved: list[str] = []
        self.total = 0
        self.cut = False
        self.handlers = {
            b"q": self._q, b"Q": self._big_q, b"cm": self._cm, b"BT": self._bt,
            b"Td": self._td, b"TD": self._big_td, b"Tm": self._tm, b"T*": self._t_star,
            b"Tf": self._tf, b"Tz": self._tz, b"Ts": self._ts, b"Tr": self._tr,
            b"TL": self._tl, b"Tc": self._tc, b"Tw": self._tw, b"gs": self._gs,
            b"g": self._fill_device, b"rg": self._fill_device, b"k": self._fill_device,
            b"G": self._stroke_device, b"RG": self._stroke_device, b"K": self._stroke_device,
            b"cs": self._fill_space, b"CS": self._stroke_space,
            b"sc": self._fill_values, b"scn": self._fill_values,
            b"SC": self._stroke_values, b"SCN": self._stroke_values,
            b"BMC": self._bmc, b"BDC": self._bdc, b"EMC": self._emc, b"Do": self._do,
        }

    # -- resources -------------------------------------------------------------------------

    def _resource(self, category: str, name: Any) -> tuple[Any, tuple[int, int] | None]:
        if not isinstance(name, str):
            return None, None
        try:
            group = self.resources.get(category)
            if group is None:
                return None, None
            raw = group.get_object().raw_get(name)
            return raw.get_object(), _key(raw)
        except Exception:  # noqa: BLE001
            return None, None

    def _space(self, name: Any) -> str:
        if not isinstance(name, str):
            return "other"
        if name in _DEVICE_SPACES:
            return _DEVICE_SPACES[name]
        obj, _ = self._resource("/ColorSpace", name)
        if isinstance(obj, str) and obj in _DEVICE_SPACES:
            return _DEVICE_SPACES[obj]
        return "other"

    def _doubt(self, reason: str) -> None:
        self.gs = replace(self.gs, doubt=self.gs.doubt or reason)

    # -- operators -------------------------------------------------------------------------

    def before(self, operator: Any, args: Any, _cm: Any, _tm: Any) -> None:
        if operator == b"ET" and args and args[0] == _FLUSH_MARK:
            # Our flush after a page-level show operator: its text is the current verdict's.
            self.since = set()
            return
        self.op = operator
        args = list(args) if isinstance(args, (list, tuple)) else []
        if operator in _SHOW_OPS:
            self._show(operator, args)
            return
        handler = self.handlers.get(operator)
        if handler is None:
            return
        try:
            handler(args)
        except Exception:  # noqa: BLE001 (hostile operands: recover per operator)
            self._failed(operator)

    def _failed(self, operator: bytes) -> None:
        """What a failed operator could have changed is unknown from here on."""
        try:
            if operator in _FILL_OPS:
                self.gs = replace(self.gs, fill=_Paint("other", None))
            elif operator in _STROKE_OPS:
                self.gs = replace(self.gs, stroke=_Paint("other", None))
            elif operator == b"Tr":
                self.gs = replace(self.gs, tr=None)
            elif operator in (b"BDC", b"BMC"):
                self._push_oc(UNRESOLVED)
            elif operator in _MOVE_OPS:
                self.tm_doubt = "text position"
            elif operator == b"gs":
                self.gs = replace(self.gs, blend=True, doubt=self.gs.doubt or "graphics state")
            else:
                self._doubt("operator")
        except Exception:  # noqa: BLE001
            self.doubt_all = "operator"

    def after(self, operator: Any, _args: Any, _cm: Any, _tm: Any) -> None:
        if operator != b"Do" or not self.frames:
            return
        try:
            (self.gs, self.resources, self.tm, self.tlm, saved_len, self.base, oc_len,
             self.oc_base, self.oc_overflow, self.oc_broken, self.q_overflow,
             self.tm_doubt) = self.frames.pop()
            del self.saved[saved_len:]
            while len(self.oc) > oc_len:
                self._pop_oc()
        except Exception:  # noqa: BLE001
            self.doubt_all = "form state"

    def _q(self, _args: list[Any]) -> None:
        if len(self.saved) >= _MAX_STACK:
            self.q_overflow += 1  # not saved: its `Q` restores a state nothing is known about
            return
        self.saved.append(self.gs)

    def _big_q(self, _args: list[Any]) -> None:
        if self.q_overflow:
            self.q_overflow -= 1
            self.gs = _UNKNOWN_GS
        elif len(self.saved) > self.base:
            self.gs = self.saved.pop()

    def _cm(self, args: list[Any]) -> None:
        m = _matrix(args)
        if m is None or self.gs.ctm is None:
            self._doubt("matrix")  # a malformed `cm` is ignored, as a viewer skips it
            return
        self.gs = replace(self.gs, ctm=_mul(m, self.gs.ctm))

    def _bt(self, _args: list[Any]) -> None:
        self.tm = self.tlm = _IDENTITY
        self.tm_doubt = ""

    def _move(self, tx: float | None, ty: float | None) -> None:
        if tx is None or ty is None:
            self.tm_doubt = "text position"  # ignored, as a viewer skips it
            return
        if self.tlm is None:
            return
        self.tlm = _mul(_translate(tx, ty), self.tlm)
        self.tm = self.tlm

    def _td(self, args: list[Any]) -> None:
        self._move(_num(args[0]) if args else None, _num(args[1]) if len(args) > 1 else None)

    def _big_td(self, args: list[Any]) -> None:
        tx = _num(args[0]) if args else None
        ty = _num(args[1]) if len(args) > 1 else None
        if tx is not None and ty is not None:
            self.gs = replace(self.gs, tl=-ty)
        self._move(tx, ty)

    def _tm(self, args: list[Any]) -> None:
        m = _matrix(args)
        if m is None:
            self.tm_doubt = "text matrix"  # ignored, as a viewer skips it
            return
        self.tm = self.tlm = m
        self.tm_doubt = ""

    def _t_star(self, _args: list[Any]) -> None:
        tl = self.gs.tl
        self._move(0.0, None if tl is None else -tl)

    def _tf(self, args: list[Any]) -> None:
        size = _num(args[1]) if len(args) > 1 else None
        font = _Font(False, _UNKNOWN_WIDTH)
        if args and isinstance(args[0], str):
            cache = (id(self.resources), str(args[0]))
            known = self.fonts.get(cache)
            if known is None:
                obj, _ = self._resource("/Font", args[0])
                known = _font_info(obj) if obj is not None else font
                if len(self.fonts) < 256:
                    self.fonts[cache] = known
            font = known
        if size is None:  # the size is kept, as pypdf and viewers keep it
            self.gs = replace(self.gs, font=font, doubt=self.gs.doubt or "font size")
        else:
            self.gs = replace(self.gs, font=font, font_size=size)

    def _set(self, args: list[Any], name: str) -> None:
        value = _num(args[0]) if args else None
        if value is None:
            self._doubt("text state")  # ignored, as a viewer skips it
        else:
            self.gs = replace(self.gs, **{name: value})

    def _tz(self, args: list[Any]) -> None:
        self._set(args, "tz")

    def _ts(self, args: list[Any]) -> None:
        self._set(args, "ts")

    def _tl(self, args: list[Any]) -> None:
        self._set(args, "tl")

    def _tc(self, args: list[Any]) -> None:
        self._set(args, "tc")

    def _tw(self, args: list[Any]) -> None:
        self._set(args, "tw")

    def _tr(self, args: list[Any]) -> None:
        value = _num(args[0]) if args else None
        mode = int(value) if value is not None and value == int(value) else None
        self.gs = replace(self.gs, tr=mode if mode is not None and 0 <= mode <= 7 else None)

    def _gs(self, args: list[Any]) -> None:
        obj, _ = self._resource("/ExtGState", args[0] if args else None)
        if obj is None or not hasattr(obj, "get"):
            return
        changes: dict[str, Any] = {}
        for key, field in (("/ca", "fill_alpha"), ("/CA", "stroke_alpha")):
            if key in obj:
                value = _num(_get(obj, key))
                changes[field] = 1.0 if value is None else _unit(value)
                changes["alpha_unsure"] = value is None or changes.get("alpha_unsure", False)
        if "/SMask" in obj:
            changes["soft_mask"] = _get(obj, "/SMask") != "/None"
        if "/BM" in obj:
            modes = _names(obj.get("/BM"))
            changes["blend"] = not modes or modes[0] not in _NORMAL_BLEND
        if "/Font" in obj:
            entry = _refs(obj.get("/Font"))
            size = _num(entry[1]) if len(entry) > 1 else None
            font = _font_info(entry[0]) if entry else _Font(False, _UNKNOWN_WIDTH)
            changes["font"] = font
            if size is None:
                changes["doubt"] = self.gs.doubt or "font size"
            else:
                changes["font_size"] = size
        self.gs = replace(self.gs, **changes)

    def _device(self, operator: bytes, args: list[Any]) -> _Paint:
        space = {b"g": "gray", b"rg": "rgb", b"k": "cmyk"}[operator.lower()]
        return _Paint(space, _ink(space, [_num(a) for a in args]))

    def _fill_device(self, args: list[Any]) -> None:
        self.gs = replace(self.gs, fill=self._device(self.op, args))

    def _stroke_device(self, args: list[Any]) -> None:
        self.gs = replace(self.gs, stroke=self._device(self.op, args))

    def _initial(self, args: list[Any]) -> _Paint:
        space = self._space(args[0]) if args else "other"
        return _Paint(space, 1.0 if space != "other" else None)

    def _fill_space(self, args: list[Any]) -> None:
        self.gs = replace(self.gs, fill=self._initial(args))

    def _stroke_space(self, args: list[Any]) -> None:
        self.gs = replace(self.gs, stroke=self._initial(args))

    def _values(self, paint: _Paint, args: list[Any]) -> _Paint:
        if paint.space == "other":
            return _Paint("other", None)
        return _Paint(paint.space, _ink(paint.space, [_num(a) for a in args]))

    def _fill_values(self, args: list[Any]) -> None:
        self.gs = replace(self.gs, fill=self._values(self.gs.fill, args))

    def _stroke_values(self, args: list[Any]) -> None:
        self.gs = replace(self.gs, stroke=self._values(self.gs.stroke, args))

    # -- optional content and form XObjects ------------------------------------------------

    def _push_oc(self, state: str) -> None:
        if len(self.oc) >= _MAX_STACK:
            self.oc_overflow += 1  # not stored: optional content is unknown until it closes
            return
        self.oc.append(state)
        self.oc_hidden += state == HIDDEN
        self.oc_unsure += state == UNRESOLVED

    def _pop_oc(self) -> None:
        state = self.oc.pop()
        self.oc_hidden -= state == HIDDEN
        self.oc_unsure -= state == UNRESOLVED

    def _bmc(self, _args: list[Any]) -> None:
        self._push_oc(VISIBLE)

    def _bdc(self, args: list[Any]) -> None:
        if not args or args[0] != "/OC":
            self._push_oc(VISIBLE)
            return
        prop = args[1] if len(args) > 1 else None
        if not isinstance(prop, str):  # an inline property list cannot name a group
            self._push_oc(UNRESOLVED)
            return
        obj, key = self._resource("/Properties", prop)
        self._push_oc(UNRESOLVED if obj is None else self.optional.state(key, obj))

    def _emc(self, _args: list[Any]) -> None:
        if self.oc_overflow:
            self.oc_overflow -= 1
        elif len(self.oc) > self.oc_base:
            self._pop_oc()
        elif self.frames:
            self.oc_broken = True  # an EMC in a form would close the page's group (inr L-3)

    def _do(self, args: list[Any]) -> None:
        self.frames.append((self.gs, self.resources, self.tm, self.tlm, len(self.saved),
                            self.base, len(self.oc), self.oc_base, self.oc_overflow,
                            self.oc_broken, self.q_overflow, self.tm_doubt))
        self.base = len(self.saved)
        self.oc_base = len(self.oc)
        if not args:
            return
        obj, _ = self._resource("/XObject", args[0])
        if obj is None or _get(obj, "/Subtype") != "/Form":
            return
        matrix = _matrix(_get(obj, "/Matrix", _IDENTITY))
        if matrix is None:
            matrix = _IDENTITY  # a malformed /Matrix is the default, as a viewer reads it
            self._doubt("form matrix")
        if self.gs.ctm is not None:
            self.gs = replace(self.gs, ctm=_mul(matrix, self.gs.ctm))
        inner = obj.get("/Resources")
        if inner is not None:
            self.resources = inner.get_object()
        if "/OC" in obj:
            raw = obj.raw_get("/OC")
            self._push_oc(self.optional.state(_key(raw), raw))

    # -- text-showing operators ------------------------------------------------------------

    def _show(self, operator: bytes, args: list[Any]) -> None:
        try:
            if operator == b'"':
                tw = _num(args[0]) if args else None
                tc = _num(args[1]) if len(args) > 1 else None
                if tw is None or tc is None:
                    self._doubt("text state")
                else:
                    self.gs = replace(self.gs, tw=tw, tc=tc)
            if operator in (b"'", b'"'):
                self._t_star([])
        except Exception:  # noqa: BLE001
            self.tm_doubt = "text position"
        try:
            verdict = self._classify(operator, args)
        except Exception:  # noqa: BLE001
            verdict = (UNRESOLVED, "operand")
        self._record(verdict, args)

    def _record(self, verdict: Verdict, args: Any) -> None:
        self.current = verdict
        if _has_glyphs(args):
            self.since.add(verdict)

    def _paint(self) -> Verdict:
        st = self.gs
        if st.tr is None:
            return UNRESOLVED, "render mode"
        if st.tr in (3, 7):
            return HIDDEN, "render mode"
        used = []
        if st.tr in (0, 2, 4, 6):
            used.append((st.fill, st.fill_alpha))
        if st.tr in (1, 2, 5, 6):
            used.append((st.stroke, st.stroke_alpha))
        states = [
            UNRESOLVED if p.ink is None else HIDDEN if p.ink * a <= _INK else VISIBLE
            for p, a in used
        ]
        if st.blend:  # a blend mode can show white (Difference) or hide black (Lighten)
            return UNRESOLVED, "blend mode"
        if all(s == HIDDEN for s in states):
            # A soft mask or an unknown alpha only lowers alpha: white stays invisible (inr L-1).
            return HIDDEN, "white or transparent paint"
        if VISIBLE not in states:
            return UNRESOLVED, "colour space"
        if st.soft_mask or st.alpha_unsure:
            return UNRESOLVED, "soft mask" if st.soft_mask else "alpha"
        return VISIBLE, ""

    def _extent(self, operator: bytes, args: list[Any], m: Matrix) -> list[tuple[float, float]]:
        """The device-space corners of a box that holds every glyph of the run."""
        st = self.gs
        fs, th, tc, tw, ts = st.font_size, st.tz / 100.0, st.tc, st.tw, st.ts  # type: ignore[operator]
        em = st.font.em_width if st.font is not None else _UNKNOWN_WIDTH
        texts: list[Any] = []
        numbers: list[float] = []
        if operator == b"TJ":
            items = args[0] if args and isinstance(args[0], (list, tuple)) else []
            for item in list(items)[:_MAX_TJ_ITEMS]:
                if isinstance(item, (bytes, str)) and not str(item).startswith("/"):
                    texts.append(item)
                else:
                    value = _num(item)
                    if value is not None:
                        numbers.append(value)
        elif args and isinstance(args[-1], (bytes, str)):
            texts.append(args[-1])
        spaces = sum((t.count(b" ") if isinstance(t, bytes) else t.count(" ")) for t in texts)
        others = sum(len(t) for t in texts) - spaces
        glyph = ((tc) * th, (em * fs + tc) * th)  # type: ignore[operator]
        space = ((tc + tw) * th, (em * fs + tc + tw) * th)  # type: ignore[operator]
        high = others * max(*glyph, 0.0) + spaces * max(*space, 0.0)
        low = others * min(*glyph, 0.0) + spaces * min(*space, 0.0)
        for value in numbers:
            step = -value / 1000.0 * fs * th  # type: ignore[operator]
            high += max(step, 0.0)
            low += min(step, 0.0)
        body = em * abs(fs * th)  # type: ignore[operator]
        band = _EM_BAND * abs(fs)  # type: ignore[arg-type]
        x0, x1, y0, y1 = low - body, high + body, ts - band, ts + band  # type: ignore[operator]
        return [(x * m[0] + y * m[2] + m[4], x * m[1] + y * m[3] + m[5])
                for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]

    def _geometry(self, operator: bytes, args: list[Any]) -> list[Verdict]:
        st = self.gs
        if self.tm is None or st.ctm is None or None in (st.font_size, st.tz, st.ts, st.tc, st.tw):
            return [(UNRESOLVED, "text state")]
        m = _mul(self.tm, st.ctm)
        fs, th, ts = st.font_size, st.tz / 100.0, st.ts  # type: ignore[operator]
        out: list[Verdict] = []
        # The smaller glyph dimension (inr M-1): the smallest singular value of the 2x2 part of
        # [fs*Th 0; 0 fs] x Tm x CTM, so `3 Tz` at 12 pt (0.36 pt wide) and a squashed Tm count.
        a, b = fs * th * m[0], fs * th * m[1]  # type: ignore[operator]
        c, d = fs * m[2], fs * m[3]  # type: ignore[operator]
        det = abs(a * d - b * c)
        total = a * a + b * b + c * c + d * d
        big = math.sqrt((total + math.sqrt(max(total * total - 4 * det * det, 0.0))) / 2)
        small = det / big if big > 0 else 0.0
        if math.isfinite(small) and small <= 2.0:
            out.append((HIDDEN, "font size"))
        x = ts * m[2] + m[4]  # type: ignore[operator]
        y = ts * m[3] + m[5]  # type: ignore[operator]
        left, bottom, right, top = self.box
        if not (math.isfinite(x) and math.isfinite(y)):
            out.append((UNRESOLVED, "text position"))
        elif not (left <= x <= right and bottom <= y <= top):
            if _disjoint(self._extent(operator, args, m), self.box):
                out.append((HIDDEN, "outside the page box"))
            else:
                out.append((UNRESOLVED, "partly outside the page box"))
        return out

    def _oc_state(self) -> Verdict | None:
        if not (self.oc or self.oc_overflow or self.oc_broken):
            return None
        if self.oc_action:  # an action can switch groups on or off in a viewer (inr L-4)
            return UNRESOLVED, self.oc_action
        if self.oc_hidden:
            return HIDDEN, "optional content off"
        if self.oc_unsure or self.oc_overflow or self.oc_broken:
            return UNRESOLVED, "optional content"
        return None

    def _classify(self, operator: bytes, args: list[Any]) -> Verdict:
        """Any clear hidden reason wins; else any unclear one; else a doubt from a malformed
        operator makes the visible verdict unresolved."""
        verdicts: list[Verdict] = []
        try:
            verdicts.append(self._paint())
        except Exception:  # noqa: BLE001
            verdicts.append((UNRESOLVED, "paint"))
        try:
            verdicts.extend(self._geometry(operator, args))
        except Exception:  # noqa: BLE001
            verdicts.append((UNRESOLVED, "text position"))
        oc = self._oc_state()
        if oc is not None:
            verdicts.append(oc)
        if self.box_unsure:
            verdicts.append((UNRESOLVED, "crop box"))
        hidden = [v for v in verdicts if v[0] == HIDDEN]
        if hidden:
            font = self.gs.font
            if font is not None and font.type3 and not self.oc_hidden:
                return UNRESOLVED, "Type 3 font"
            return hidden[0]
        unsure = [v for v in verdicts if v[0] == UNRESOLVED]
        if unsure:
            return unsure[0]
        doubt = self.gs.doubt or self.tm_doubt or self.doubt_all
        return (UNRESOLVED, doubt) if doubt else (VISIBLE, "")

    # -- text ------------------------------------------------------------------------------

    def text(self, text: str, _cm: Any, _tm: Any, _font: Any, _size: Any) -> None:
        if not text:
            return
        if self.total > 4 * self.limit:
            self.cut = True
            return
        self.total += len(text)
        if not text.strip():
            self.visible.append(text)
            return
        verdicts = self.since or ({self.current} if self.current else set())
        self.since = set()
        states = {v[0] for v in verdicts}
        if len(states) == 1:
            state, reason = next(iter(verdicts))
        elif not states:
            state, reason = UNRESOLVED, "text without an operator"
        else:
            state, reason = UNRESOLVED, "mixed run"
        if state == HIDDEN:
            self.hidden.append(text)
            return
        if state == UNRESOLVED and reason not in self.unresolved and len(self.unresolved) < 8:
            self.unresolved.append(reason)
        self.visible.append(text)


def _visible_box(page: Any) -> tuple[tuple[float, float, float, float], bool]:
    """MediaBox intersected with CropBox, and whether that could not be evaluated."""
    media = _rect(page.mediabox)
    if media is None:
        raise ValueError("no media box")
    try:
        crop = _rect(page.cropbox)
    except Exception:  # noqa: BLE001
        crop = None
    if crop is None:
        return media, True
    box = (max(media[0], crop[0]), max(media[1], crop[1]),
           min(media[2], crop[2]), min(media[3], crop[3]))
    if box[0] >= box[2] or box[1] >= box[3]:
        return media, True
    return box, False


def _page_text(
    page: Any, limit: int, reader: Any = None, optional: _OptionalContent | None = None
) -> tuple[str, str, bool, list[str]]:
    """(visible, hidden, cut, unresolved reasons) of one page (see the module docstring)."""
    from pypdf.generic import (  # noqa: PLC0415 (optional dependency)
        ArrayObject,
        ContentStream,
        DictionaryObject,
        NameObject,
        StreamObject,
    )

    box, box_unsure = _visible_box(page)
    try:
        resources = page.get_inherited("/Resources", DictionaryObject())
        resources = resources.get_object() if resources is not None else DictionaryObject()
    except Exception:  # noqa: BLE001
        resources = DictionaryObject()
    page_action = ""
    try:
        if _sets_ocg_state(page.get("/AA")):
            page_action = "optional content set by an action"
    except Exception:  # noqa: BLE001
        page_action = "optional content set by an action"
    scan = _PageScan(resources, box, box_unsure, optional or _OptionalContent({}), limit,
                     page_action)
    raw = page.get("/Contents")
    target = raw.get_object() if raw is not None else None
    if isinstance(target, (ArrayObject, StreamObject)):
        content = ContentStream(target, reader, "bytes")
        flush = [NameObject(_FLUSH_MARK)]
        flushed: list[tuple[Any, bytes]] = []
        for operands, operator in content.operations:
            flushed.append((operands, operator))
            if operator in _SHOW_OPS:
                flushed.append((flush, b"ET"))
        content.operations = flushed
        page[NameObject("/Contents")] = content
    page.extract_text(visitor_operand_before=scan.before, visitor_operand_after=scan.after,
                      visitor_text=scan.text)
    vis, hid = "".join(scan.visible), "".join(scan.hidden)
    cut = scan.cut or len(vis) > limit or len(hid) > limit
    return vis[:limit], hid[:limit], cut, scan.unresolved


#: Annotations whose text a viewer draws on the page through an appearance stream (ISO 32000
#: 12.5.6.6, 12.7): FreeText `/Contents` and a form field's `/V`.
_DRAWN_ANNOTS = {"/FreeText": "/Contents", "/Widget": "/V"}
#: The Hidden and NoView annotation flags (ISO 32000 12.5.3).
_ANNOT_HIDDEN_FLAGS = 2 | 32


def _annotation_text(page: Any) -> tuple[list[str], list[str]]:
    """(hidden, drawn) annotation texts. A note's `/Contents` is not drawn on the page: hidden.
    FreeText text and a form field's value are drawn through an appearance stream this adapter
    does not evaluate, so they are visible with `pdf_unresolved` (L-G10; never hidden, which
    would widen D14 as RT-IN-03 did), unless the Hidden or NoView flag is set."""
    hidden: list[str] = []
    drawn: list[str] = []
    annots = page.get("/Annots")
    if annots is None:
        return hidden, drawn
    try:
        items = annots.get_object()
    except Exception:  # noqa: BLE001
        return hidden, drawn
    for ref in list(items)[:_MAX_ANNOTS_PER_PAGE]:
        try:
            annot = ref.get_object()
            flags = _num(_get(annot, "/F", 0))
            shown_key = _DRAWN_ANNOTS.get(_get(annot, "/Subtype"))
            if flags is None or int(flags) & _ANNOT_HIDDEN_FLAGS:
                shown_key = None
        except Exception:  # noqa: BLE001
            continue
        for key in ("/Contents", "/V"):
            try:
                value = _get(annot, key)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(value, str) and value.strip():
                (drawn if key == shown_key else hidden).append(value[:2000])
    return hidden, drawn


def add_pdf(
    builder: Builder, data: bytes, *, kind: str = "visible", location: str | None = None
) -> None:
    """Add the PDF's text to `builder`. `location` is `attachment[n]` for a mail attachment;
    otherwise visible text is located by page."""
    loc_hidden = location or "body"
    try:
        pypdf = _load_pypdf()
    except PdfNotBuilt:
        builder.warn("pdf_unavailable", loc_hidden, once=True)
        return
    if any(data.find(needle) != -1 for needle in _ACTIVE):
        builder.warn("pdf_active_content", loc_hidden, once=True)
    try:
        reader = pypdf.PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            builder.warn("pdf_encrypted", loc_hidden, once=True)
            return
        pages = reader.pages
        count = len(pages)
        root = reader.trailer["/Root"]
        names = root.get("/Names")
        names = names.get_object() if names is not None else {}
        if (
            "/OpenAction" in root
            or "/AA" in root
            or "/JavaScript" in names
            or "/EmbeddedFiles" in names
        ):
            builder.warn("pdf_active_content", loc_hidden, once=True)
    except Exception:  # noqa: BLE001 (pypdf raises many types on hostile input)
        builder.warn("pdf_damaged", loc_hidden, once=True)
        return
    builder.warn("pdf_hidden_check_limited", loc_hidden, once=True)
    limits = builder.limits
    if count > limits.max_pdf_pages:
        builder.truncated = True
        builder.warn(
            "pages_truncated", loc_hidden, f"pages={count} cap={limits.max_pdf_pages}", once=True
        )
    try:
        info = reader.metadata
    except Exception:  # noqa: BLE001
        info = None
    if info is not None:
        for attr, label in _INFO_FIELDS:
            try:
                value = getattr(info, attr, None)
            except Exception:  # noqa: BLE001
                value = None
            if isinstance(value, str) and value.strip():
                builder.add_meta(label, value, location or "pdf_info")
    optional = _OptionalContent(root)
    any_text = False
    annotation_seen = False
    try:
        for index in range(min(count, limits.max_pdf_pages)):
            where = location or f"page {index + 1}"
            try:
                page = pages[index]
                visible, hidden, cut, unresolved = _page_text(
                    page, limits.max_pdf_page_chars, reader, optional
                )
                annots, drawn = _annotation_text(page)
            except Exception:  # noqa: BLE001
                builder.warn("pdf_damaged", where, once=True)
                break
            if cut:
                builder.truncated = True
                builder.warn("text_truncated", where, f"cap={limits.max_pdf_page_chars}", once=True)
            if unresolved:
                builder.warn("pdf_unresolved", where, "; ".join(unresolved), once=True)
            if visible.strip():
                any_text = True
                builder.add_text(kind, where, visible)
            if hidden.strip():
                builder.add_hidden(where, hidden)
            for text in annots:
                annotation_seen = True
                builder.add_hidden(where, text)
            if drawn:
                any_text = True
                builder.warn("pdf_unresolved", where, "annotation appearance", once=True)
                for text in drawn:
                    builder.add_text(kind, where, text)
    except Exception:  # noqa: BLE001
        builder.warn("pdf_damaged", loc_hidden, once=True)
    if annotation_seen:
        builder.warn("pdf_annotations_hidden", loc_hidden, once=True)
    if not any_text:
        builder.warn("pdf_no_text_layer", loc_hidden, once=True)
