# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Rendered-visible text and hidden content of an HTML document (brief G item 5, `.html` row;
15 L-G9, L-G10, L-G25, L-G33; 04 TH-02; 09 §2).

Built on the standard library `html.parser` events only. Nothing is fetched, executed or
rendered. Depth, node and tree-work counts are capped; the parse child's CPU limit is the
backstop.

The rule for every hiding construct (D14; INC-003, INC-004): HIDDEN when browser semantics are
clear and the construct is in the L-G25 list or is never rendered; VISIBLE WITH A WARNING
(`css_unresolved`, `html_unresolved`, `svg_unresolved`) when it cannot be evaluated (L-G10).
Never silently visible, and never hidden only because it could not be evaluated.

Tree building follows HTML5 (§13.2.6) where hiding depends on it: a `/` on a non-void HTML
element is ignored; `noscript`, `iframe`, `noembed`, `noframes` and `xmp` are raw text (a browser
with scripting on), `textarea` and `title` escapable raw text, on every Python version; end
tags respect element scope (default, button scope for `p`, list-item scope for `li`, any
heading for `h1`-`h6`) and an inline end tag never pops through a "special" element; `</body>`
and `</html>` close nothing; implied end tags close `p` (button scope), `li`, `dd`, `dt`,
`option`, `tr`, `td`, `th`. The list of active formatting elements is kept with markers and the
Noah's Ark clause: a formatting element closed by another element's end tag is reopened, with
the same attributes, before the next text (so `<div><b hidden-style></div>x` keeps `x` hidden),
and a formatting end tag runs the adoption agency algorithm on the frame stack, recomputing
every moved element under its new parent. Reopening or adopting around hidden content also
records `html_unresolved` (a fact; the text is classified as the browser would). SVG and MathML
breakout tags leave foreign content as HTML5 says.

What counts as hidden (stated in the PR; L-G25), element by element:
- Hard (inherits, cannot be undone below): the `hidden` attribute; `display:none`; an opacity
  product (`opacity` times `filter: opacity()` down the tree) at or below 0.05 (`cssx`
  explains the threshold); off-screen positioning (`position` other than static with left,
  right or top at or below -500 px, also from `inset`, or `text-indent` or `margin-left`, also
  from `margin`, at or below -500 px); a zero-size box (width, height, max-width or max-height
  of 0 with `overflow` hidden or clip); `clip:rect()` with every side at most 1 px; a
  `clip-path` `inset()` that removes the box or a zero `circle()`/`ellipse()`;
  `content-visibility:hidden`; a transform with a zero scale or a singular `matrix()`, or a
  pure translation of 500 px or more left or up (also the `scale` and `translate`
  properties); elements a browser never renders: template, noscript, noembed, noframes,
  iframe, datalist, rp, audio, video, canvas, object, a `dialog` without `open`, SVG `desc`,
  `title`, `metadata`, gradients, `filter`, `defs` and `symbol` (when no `<use>` can draw them),
  MathML annotations; a zero-size `<svg>` whose overflow is not visible.
- Soft (evaluated per element on its own and inherited values, like a browser): font size
  times the transform and zoom scale at or below 2 px (pt, pc, em, rem, % converted; `font`
  shorthand read); `visibility` hidden or collapse; `line-height` 0 under an element whose
  overflow clips (with no height or padding in between); text colour composited with its
  alpha and the opacity product within Euclidean distance 20 (8-bit RGB) of the nearest
  explicit background (backgrounds with alpha blended over theirs; white when none); SVG
  character data outside `text`, and SVG text with neither a visible fill nor a visible
  stroke (`fill`/`stroke` none, `fill-opacity`, `stroke-width` 0, presentation attributes
  read at the lowest priority). Colours come from `color`, `-webkit-text-fill-color`, SVG
  `fill`, `<font color>`, `<body text>`; backgrounds from `background*` and `bgcolor`.
- Always hidden text: comments (conditional comments and markup-only comments are boilerplate
  and dropped), processing instructions, CDATA sections, `<script>` text (and prose in `<style>`
  comments and `content:` strings) within the budget, `alt` and `title` attributes, hidden form
  values, `<meta>` content except a short presentational list.
- Visible with a warning (L-G10): a colour test where something may be painted behind the
  text other than the inferred background (R3-1; only these): an image or gradient background
  on an ancestor; a displayed, visible positioned element with a parsed integer `z-index`, a
  background and an extent (sizes or offsets, or content), in one of the text's containing
  blocks, whose colour gives another answer (a
  negative `z-index` for any text there, another one only for positioned text); a filled SVG
  shape drawn earlier in the text's `<svg>` whose box may cover the text's line; for text
  that is absolutely or fixed positioned, an image, picture, video, canvas, iframe, object,
  embed or svg in its containing block (its pixels are unknown; one with both sizes given and
  one below 8 px is ignored). The layers are found by a first pass, which runs only when the
  document can hold one, so such a document is parsed twice (a recorded limit). A mention of
  `z-index` in text or a comment, `position` alone, or a shape that clearly covers nothing
  changes nothing. Also: external or `@media` or `media=` sheets, selectors with
  combinators, `calc()`, `var()`, unknown colour names, an element whose attribute, class or
  declaration caps were hit; transforms, filters, masks, `clip-path` shapes, `zoom`, 3D
  `rotate` and large offsets the evaluator does not decide; `line-height` 0 clipping with a
  height, padding or a margin box in between; SVG transforms, text whose position is not
  plain numbers on the canvas, `textPath`, `clipPath`, `mask`, `pattern`, `marker`, `switch`,
  `defs` content a `<use>` may draw, a zero-size `foreignObject` or a zero-size `<svg>` with
  visible overflow; a second `<html>`/`<body>` start tag with styling attributes, or the first
  one after text, and the formatting-element list cap.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from sentinel.intake import cssx
from sentinel.intake.limits import IntakeLimits
from sentinel.intake.textclean import Warn

__all__ = ["HtmlResult", "extract_html", "looks_like_html"]

COLOUR_DISTANCE = 20
FONT_HIDDEN_PX = 2.0
OFFSCREEN_PX = -500.0
_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_BREAK = frozenset(
    "p div br li ul ol tr table h1 h2 h3 h4 h5 h6 section article header footer blockquote pre "
    "hr title dt dd dl form fieldset details summary main nav aside figure figcaption address "
    "caption thead tbody tfoot".split()
)
_CELL = frozenset({"td", "th"})
_ALWAYS_HIDDEN = frozenset(
    "template noscript noembed noframes iframe datalist rp audio video canvas object".split()
)
#: SVG elements whose content is never drawn, even when referenced.
_SVG_NEVER = frozenset("desc metadata lineargradient radialgradient filter".split())
#: SVG containers whose content is drawn only where something references them.
_SVG_UNSURE = frozenset("clippath mask pattern marker switch".split())
_SVG_TEXT = frozenset({"text", "tspan", "textpath"})
_SVG_PRESENTATION = (
    "fill fill-opacity stroke stroke-opacity stroke-width opacity font-size visibility "
    "display transform clip-path mask filter overflow"
).split()
_MATH_TEXT = frozenset("mi mo mn ms mtext".split())
_INTEGRATION = frozenset("foreignobject desc title mi mo mn ms mtext annotation-xml".split())
_BREAKOUT = frozenset(
    "b big blockquote body br center code dd div dl dt em embed h1 h2 h3 h4 h5 h6 head hr i "
    "img li listing menu meta nobr ol p pre ruby s small span strong strike sub sup table tt u "
    "ul var".split()
)
_FORMATTING = frozenset("a b big code em font i nobr s small strike strong tt u".split())
_MARKERS = frozenset("applet object marquee template td th caption".split())
_RAWTEXT = frozenset("noscript iframe noembed noframes xmp".split())
_RCDATA = frozenset({"textarea", "title"})
_HEADINGS = frozenset("h1 h2 h3 h4 h5 h6".split())
_TABLE_CONTEXT = frozenset("table tbody thead tfoot tr".split())
#: Keys that give a box height, so `line-height:0` clipping is no longer clear.
_BOX_KEYS = ("height", "min-height", "padding-top", "padding-bottom")
#: Elements with user-agent margins, padding or an intrinsic height.
_UA_BOX = frozenset(
    "p h1 h2 h3 h4 h5 h6 ul ol dl dd blockquote pre figure hr table fieldset form img input "
    "button textarea select iframe video audio canvas svg object embed td th legend dialog".split()
)
#: Elements whose own user-agent padding gives a clipping box a height.
_UA_PADDED = frozenset("td th button input textarea select fieldset legend dialog".split())
_CLASS_SPLIT = re.compile(r"[ \t\n\r\f]+")
#: ASCII whitespace runs (HTML collapses these, never U+00A0); a single character class.
_WS_RUN = re.compile(r"[ \t\n\r\f]+")
#: Background values painted over the colour, whose colour cannot be evaluated (R2-2).
_BG_IMAGES = ("url(", "image-set(", "element(", "gradient(", "image(", "cross-fade(", "paint(")
#: SVG elements that paint, so text drawn after them may lie over them (R2-2).
_SVG_SHAPES = frozenset(
    "rect circle ellipse line polyline polygon path image use foreignobject".split()
)
#: Layers (positioned painters per containing block, shapes per <svg>) kept for the colour
#: test; one more is recorded as a layer of unknown colour and position.
_MAX_LAYERS = 16
_INTEGER = re.compile(r"[+-]?[0-9]{1,9}")
_NON_STATIC = ("relative", "absolute", "fixed", "sticky")
#: Elements whose pixels are not seen here; absolutely positioned text may lie over them.
_MEDIA = frozenset("img picture video canvas iframe object embed svg".split())
#: The z-index recorded for a media layer: it counts only for absolutely positioned text.
_MEDIA_Z = 1_000_000_000
#: A media element with both sizes given and one below this many pixels covers no text.
_MEDIA_MIN_PX = 8.0
_MAX_AFE = 64
_MAX_TREE_WORK = 300_000
_BENIGN_META = frozenset(
    "viewport theme-color color-scheme format-detection robots referrer generator".split()
)
_SPECIAL = frozenset(
    "address applet area article aside base basefont bgsound blockquote body br button caption "
    "center col colgroup dd details dir div dl dt embed fieldset figcaption figure footer form "
    "frame frameset h1 h2 h3 h4 h5 h6 head header hgroup hr html iframe img input li link listing "
    "main marquee menu meta nav noembed noframes noscript object ol p param plaintext pre script "
    "search section select source style summary table tbody td template textarea tfoot th thead "
    "title tr track ul wbr xmp".split()
)
_OWN_END_RULE = frozenset(
    "address article aside blockquote button center details dialog dir div dl fieldset "
    "figcaption figure footer form h1 h2 h3 h4 h5 h6 header hgroup li main menu nav ol p pre "
    "search section summary ul dd dt template table td th tr tbody thead tfoot".split()
)
_SCOPE = frozenset("template table td th caption marquee object applet html svg math".split())
_BUTTON_SCOPE = _SCOPE | {"button"}
_LIST_SCOPE = _SCOPE | {"ol", "ul"}
_AUTOCLOSE = {
    "li": frozenset({"li"}),
    "dt": frozenset({"dt", "dd"}),
    "dd": frozenset({"dt", "dd"}),
    "option": frozenset({"option"}),
    "tr": frozenset({"tr", "td", "th"}),
    "td": frozenset({"td", "th"}),
    "th": frozenset({"td", "th"}),
}
_CLOSES_P = frozenset(
    "address article aside blockquote center details dialog dir div dl fieldset figcaption "
    "figure footer form h1 h2 h3 h4 h5 h6 header hgroup hr listing main menu nav ol p plaintext "
    "pre search section summary table ul xmp".split()
)
#: Start tags that do not reconstruct the active formatting elements (HTML5 "in body").
_NO_RECONSTRUCT = _CLOSES_P | frozenset(
    "html head body base basefont bgsound link meta noframes script style template title "
    "frameset li dd dt textarea iframe noembed noscript param source track caption col colgroup "
    "frame tbody td tfoot th thead tr rp rt rb rtc".split()
)
_TAG_NAMES = frozenset(
    "a b i u em strong span div p br hr img ul ol li table tr td th h1 h2 h3 h4 h5 h6 details "
    "summary font center pre code blockquote section article body html head title style script "
    "template noscript input meta link form label button iframe object svg".split()
)
_MARKUP = re.compile(r"<[^<>]{0,200}>")
_MAX_ATTRS = 60
_MAX_ATTR_CHARS = 4000


@dataclass
class HtmlResult:
    visible: str
    #: (location, text) in order of occurrence.
    hidden: list[tuple[str, str]] = field(default_factory=list)


class _Stop(Exception):
    def __init__(self, code: str) -> None:
        self.code = code


def looks_like_html(text: str) -> bool:
    """True when `text` holds `<!--` or an opening tag of a known HTML element name. A bounded
    scan with `str.find`; used by the Markdown adapter to decide whether to run the HTML rules."""
    if "<!--" in text:
        return True
    pos = text.find("<")
    seen = 0
    while pos != -1 and seen < 5000:
        seen += 1
        end = pos + 1
        while end < len(text) and end - pos <= 12 and (text[end].isalnum()):
            end += 1
        if text[pos + 1 : end].lower() in _TAG_NAMES and text[pos + 1 : pos + 2].isalpha():
            return True
        pos = text.find("<", pos + 1)
    return False


def _style_prose(css: str) -> str:
    """The places in a style sheet where prose can hide: comments and `content:` strings. The
    rule syntax itself is dropped, so an ordinary style block never becomes a hidden segment
    (S02 has no flags), while text smuggled into a comment or a `content` value still does.
    Mail-client label comments ("Font Definitions") are boilerplate and dropped. Two linear
    `find` scans."""
    found: list[str] = []
    pos = 0
    while True:
        start = css.find("/*", pos)
        if start == -1:
            break
        end = css.find("*/", start + 2)
        stop = len(css) if end == -1 else end
        comment = css[start + 2 : stop].strip()
        words = comment.split()
        if comment and not (len(words) <= 3 and words[-1].lower().startswith("definition")):
            found.append(comment)
        if end == -1:
            break
        pos = end + 2
    pos = 0
    while len(found) < 200:
        start = css.find("content", pos)
        if start == -1:
            break
        pos = start + 7
        colon = css.find(":", pos, pos + 4)
        if colon == -1:
            continue
        quote_at = colon + 1
        while quote_at < len(css) and css[quote_at] == " ":
            quote_at += 1
        if quote_at < len(css) and css[quote_at] in "\"'":
            quote = css[quote_at]
            end = css.find(quote, quote_at + 1)
            if end != -1:
                found.append(css[quote_at + 1 : end])
                pos = end + 1
    return "\n".join(f.strip() for f in found if f.strip())


class _Frame:
    """One open element: its own declarations and the computed values its text uses."""

    __slots__ = (
        "alpha",
        "attr",
        "bg",
        "decls",
        "fg",
        "fill",
        "font_px",
        "hard",
        "hid_key",
        "hidden",
        "in_text",
        "lh_clip",
        "lh_zero",
        "ns",
        "open",
        "scale",
        "stroke",
        "tag",
        "unsure",
        "vis_hidden",
        "canvas",
        "bg_unknown",
        "positioned",
        "texted",
        "ordinal",
        "cb",
        "painters",
        "shapes",
        "tpos",
        "xf",
        "absolute",
        "pending",
    )

    def __init__(self, tag: str, attr: dict[str, str]) -> None:
        self.tag = tag
        self.attr = attr
        self.decls: dict[str, str] | None = None
        self.hard = False
        self.hidden = False
        self.hid_key = 0
        self.font_px = 16.0
        self.fg: tuple[int, int, int, float] | None = None
        self.bg: tuple[float, float, float] | None = None
        self.vis_hidden = False
        self.ns = "html"
        self.in_text = False
        self.alpha = 1.0
        self.scale = 1.0
        self.lh_zero = False
        self.lh_clip = 0
        self.fill: tuple[int, int, int, float] | None = (0, 0, 0, 1.0)
        self.stroke: tuple[int, int, int, float] | None = None
        self.canvas: tuple[float, float, float, float] | None = (0.0, 0.0, 300.0, 150.0)
        #: The background is an image or gradient (or under one): colour tests are unresolved.
        self.bg_unknown = False
        #: Positioned (not static), or under such an element: it may lie over other layers.
        self.positioned = False
        #: On an <svg>: visible text was drawn in it.
        self.texted = False
        #: Creation order (the same in both passes); -1 until computed.
        self.ordinal = -1
        #: Ordinal of the nearest positioned ancestor-or-self (the containing block; 0 = root).
        self.cb = 0
        #: Positioned layers of the enclosing containing blocks: (ordinal, z-index, rgb | None).
        self.painters: tuple[tuple[int, int, tuple[float, float, float] | None], ...] = ()
        #: On an <svg>: filled shapes drawn so far, (box | None, rgb | None).
        self.shapes: list[
            tuple[tuple[float, float, float, float] | None, tuple[float, float, float] | None]
        ] = []
        #: SVG text: the anchor point when plain numbers give it, else None.
        self.tpos: tuple[float, float] | None = None
        #: SVG: a transform applies between the nearest <svg> and this element.
        self.xf = False
        #: Absolutely or fixed positioned, or under such an element: taken out of the flow.
        self.absolute = False
        #: (containing block, layer) of a layer that paints only once it has content (R4-2).
        self.pending: tuple[int, tuple[int, int, tuple[float, float, float] | None]] | None = None
        #: (code, detail) when the hiding of text in this frame cannot be evaluated (L-G10).
        self.unsure: tuple[str, str] | None = None
        self.open = True

    @property
    def foreign(self) -> bool:
        return self.ns != "html"


def _shape_box(
    tag: str, attr: dict[str, str], decls: dict[str, str], font_px: float
) -> tuple[float, float, float, float] | None:
    """The bounding box of an SVG shape from plain numeric attributes, else None (CSS geometry
    properties, percentages, paths and `<use>` are not evaluated)."""
    if any(k in decls for k in ("x", "y", "width", "height", "cx", "cy", "r", "rx", "ry", "d")):
        return None

    def nums(*names: str) -> list[float] | None:
        values = [_svg_number(attr[n]) if n in attr else 0.0 for n in names]
        return None if any(v is None for v in values) else values  # type: ignore[return-value]

    if tag in ("rect", "image", "foreignobject"):
        box = nums("x", "y", "width", "height")
        if box is None or "width" not in attr or "height" not in attr:
            return None
        return box[0], box[1], box[0] + box[2], box[1] + box[3]
    if tag == "circle":
        box = nums("cx", "cy", "r")
        return (
            None
            if box is None
            else (box[0] - box[2], box[1] - box[2], box[0] + box[2], box[1] + box[2])
        )
    if tag == "ellipse":
        box = nums("cx", "cy", "rx", "ry")
        return (
            None
            if box is None
            else (box[0] - box[2], box[1] - box[3], box[0] + box[2], box[1] + box[3])
        )
    if tag == "line":
        box = nums("x1", "y1", "x2", "y2")
        width = cssx.px(decls.get("stroke-width", "1px"), font_px)
        if box is None or width is None:
            return None
        pad = width / 2
        return (
            min(box[0], box[2]) - pad,
            min(box[1], box[3]) - pad,
            max(box[0], box[2]) + pad,
            max(box[1], box[3]) + pad,
        )
    if tag in ("polygon", "polyline"):
        tokens = attr.get("points", "").replace(",", " ").split()
        if not tokens or len(tokens) > 2000 or len(tokens) % 2:
            return None
        points = [cssx.number(t) for t in tokens]
        if any(v is None for v in points):
            return None
        xs, ys = points[0::2], points[1::2]
        return min(xs), min(ys), max(xs), max(ys)  # type: ignore[type-var,return-value]
    return None


def _svg_number(value: str) -> float | None:
    """The first number of an SVG coordinate attribute (`10`, `10px`, `10 20 30`), or None."""
    first = value.replace(",", " ").split()[:1]
    if not first:
        return None
    token = first[0]
    plain = cssx.number(token) if not token.endswith("%") else None
    return plain if plain is not None else cssx.px(token, 16.0)


class _Collector(HTMLParser):
    """Pass 1: only the style sheets."""

    def __init__(self, limits: IntakeLimits, warn: Warn, location: str) -> None:
        super().__init__(convert_charrefs=True)
        self.limits = limits
        self.warn = warn
        self.location = location
        self.rules: list[cssx.Rule] = []
        self._in_style = False
        self._media_ok = True
        self._buf: list[str] = []
        self._nodes = 0

    def _unresolved(self, detail: str) -> None:
        self.warn("css_unresolved", self.location, detail)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._nodes += 1
        if self._nodes > self.limits.max_html_nodes:
            raise _Stop("html_nodes_exceeded")
        attr = {k: (v or "") for k, v in attrs[:_MAX_ATTRS]}
        if tag == "style":
            self._in_style = True
            self._buf = []
            media = attr.get("media", "").strip().lower()
            self._media_ok = media in ("", "all", "screen")
            if not self._media_ok:
                self._unresolved("media")
        elif tag == "link" and "stylesheet" in attr.get("rel", "").lower():
            self._unresolved("external stylesheet")

    def handle_data(self, data: str) -> None:
        if self._in_style:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "style" and self._in_style:
            self._in_style = False
            if self._media_ok:
                self.rules.extend(
                    cssx.parse_css("".join(self._buf), self.limits.max_css_rules, self._unresolved)
                )


class _Extractor(HTMLParser):
    def __init__(
        self,
        limits: IntakeLimits,
        warn: Warn,
        location: str,
        index: cssx.RuleIndex,
        md_mode: bool,
        has_use: bool = False,
        painters: dict[int, tuple[tuple[int, int, tuple[float, float, float] | None], ...]]
        | None = None,
    ) -> None:
        super().__init__(convert_charrefs=True)
        self.limits = limits
        self.warn = warn
        self.location = location
        self.index = index
        self.md_mode = md_mode
        self.has_use = has_use
        #: Positioned layers by containing-block ordinal, from the first pass (R3-1): only a
        #: parsed element with a parsed `z-index` and a background is one, never a substring.
        self.painters = painters or {}
        #: What this pass saw: the layers, and a real SVG `<use>` start tag.
        self.found: dict[int, list[tuple[int, int, tuple[float, float, float] | None]]] = {}
        self.saw_use = False
        #: Open layers that paint only once they have content (R4-2).
        self._pending: list[_Frame] = []
        self._next_ordinal = 1
        root = _Frame("#root", {})
        root.decls = {}
        root.ordinal = 0
        root.painters = self.painters.get(0, ())
        self.stack: list[_Frame] = [root]
        #: The list of active formatting elements (HTML5 §13.2.4.3); None is a marker.
        self.afe: list[_Frame | None] = []
        self.visible: list[str] = []
        self.hidden: list[tuple[str, str]] = []
        self._hidden_key = -1
        self._nodes = 0
        self._next_key = 1
        self._work = 0
        self._ss: list[str] = []
        self._ss_used = 0
        self._ss_count = 0
        self._ss_hash = hashlib.sha256()
        self._ss_cut = False
        self._seen_roots: set[str] = set()

    # -- helpers ---------------------------------------------------------------------------

    def _unresolved(self, detail: str) -> None:
        self.warn("css_unresolved", self.location, detail)

    def _html_unresolved(self, detail: str) -> None:
        self.warn("html_unresolved", self.location, detail)

    def _add_hidden(self, text: str, key: int | None = None) -> None:
        if not text.strip():
            return
        text = text[:20_000]
        if key is not None and key == self._hidden_key and self.hidden:
            loc, prev = self.hidden[-1]
            self.hidden[-1] = (loc, prev + " " + text)
        else:
            self.hidden.append((self.location, text))
            self._hidden_key = key if key is not None else -1

    def _declarations(self, tag: str, attr: dict[str, str], ns: str) -> dict[str, str]:
        class_attr = attr.get("class", "")
        names = _CLASS_SPLIT.split(class_attr[:500].strip(" \t\n\r\f").lower())
        if len(class_attr) > 500 or len(names) > 30:
            self._unresolved("class list over cap")
        classes = frozenset(n for n in names[:30] if n)
        ident = attr.get("id", "")[:100].lower()
        final: dict[str, str] = {}
        # Presentational attributes: lowest priority.
        if tag == "font" and attr.get("color"):
            final["color"] = attr["color"].strip().lower()
        if tag == "body" and attr.get("text"):
            final["color"] = attr["text"].strip().lower()
        if tag in ("body", "table", "tr", "td", "th") and attr.get("bgcolor"):
            final["background-color"] = attr["bgcolor"].strip().lower()
        if ns == "svg":
            presentational = []
            for name in _SVG_PRESENTATION:
                value = attr.get(name, "").strip()
                # A `;` or `!` makes the attribute value invalid; it cannot add declarations.
                if value and ";" not in value and "!" not in value:
                    if name in ("font-size", "stroke-width") and cssx.number(value) is not None:
                        value += "px"
                    presentational.append(f"{name}:{value}")
            if presentational:
                normal, _ = cssx.decls(";".join(presentational), self._unresolved)
                final.update(normal)
        normal, important = self.index.merged(tag, classes, ident)
        if self.index.exhausted:
            self._unresolved("rule matching work cap")
        final.update(normal)
        style = attr.get("style", "")
        inline_normal: dict[str, str] = {}
        inline_important: dict[str, str] = {}
        if style:
            if len(style) >= _MAX_ATTR_CHARS:
                self._unresolved("style attribute over cap")
            inline_normal, inline_important = cssx.decls(style[:_MAX_ATTR_CHARS], self._unresolved)
        final.update(inline_normal)
        final.update(important)
        final.update(inline_important)
        return final

    def _child_ns(self, tag: str, parent: _Frame) -> str:
        if tag == "svg":
            return "svg"
        if tag == "math":
            return "math"
        if parent.ns == "svg" and parent.tag in ("foreignobject", "desc", "title"):
            return "html"
        if parent.ns == "math" and parent.tag in _MATH_TEXT:
            return "html"
        return parent.ns

    def _compute(self, frame: _Frame, parent: _Frame) -> None:
        """Fill `frame`'s computed values from its declarations and `parent` (also used to
        recompute frames that the adoption agency moved)."""
        tag, attr = frame.tag, frame.attr
        self._work += 1
        if frame.ordinal < 0:
            frame.ordinal = self._next_ordinal
            self._next_ordinal += 1
        frame.ns = ns = self._child_ns(tag, parent)
        if frame.decls is None:
            frame.decls = self._declarations(tag, attr, ns)
        decls = frame.decls
        unsure = parent.unsure

        font_px = parent.font_px
        size = None
        if "font-size" in decls:
            size = cssx.px(decls["font-size"], parent.font_px)
        elif "font" in decls:
            size = cssx.font_shorthand_size(decls["font"], parent.font_px)
        if size is not None:
            font_px = size

        alpha = parent.alpha
        opacity = cssx.number(decls.get("opacity", "1"))
        if opacity is not None:
            alpha *= min(max(opacity, 0.0), 1.0)
        factor, filter_unsure = cssx.filter_effect(decls.get("filter", "none"))
        alpha *= factor
        if filter_unsure:
            unsure = ("css_unresolved", "filter")
        for key in ("mask", "mask-image", "-webkit-mask", "-webkit-mask-image"):
            if decls.get(key, "none") != "none":
                unsure = ("css_unresolved", "mask")

        scale = parent.scale
        t_hidden, t_unsure, t_scale = cssx.transform_effect(decls.get("transform", "none"))
        s_hidden, s_unsure, s_scale = cssx.scale_effect(decls.get("scale", "none"))
        m_hidden, m_unsure = cssx.translate_effect(decls.get("translate", "none"))
        scale *= t_scale * s_scale
        zoom = cssx.number(decls.get("zoom", "1")) if decls.get("zoom") != "normal" else 1.0
        if zoom is None or zoom <= 0:
            unsure = ("css_unresolved", "zoom")
        else:
            scale *= zoom
        rotate = decls.get("rotate", "none")
        if rotate != "none" and len(rotate.split()) > 1:
            unsure = ("css_unresolved", "rotate")
        if t_unsure or s_unsure or m_unsure:
            unsure = ("css_unresolved", "transform")
        if ns == "svg" and decls.get("transform", "none") != "none" and not t_hidden:
            unsure = ("svg_unresolved", "transform")
        c_hidden, c_unsure = cssx.clip_path_effect(decls.get("clip-path", "none"))
        if c_unsure:
            unsure = ("svg_unresolved" if ns == "svg" else "css_unresolved", "clip-path")

        # Text colour (HTML): RGBA, inherited.
        fg = parent.fg
        for key in ("color", "-webkit-text-fill-color"):
            if key in decls:
                colour = cssx.parse_rgba(decls[key])
                if colour is not None:
                    fg = colour
        bg = parent.bg
        bg_unknown = parent.bg_unknown
        own_bg = False
        for key in ("background-color", "background"):
            if key in decls:
                # R4-1: `rgb()`, `rgba()`, `hsl()` and `hsla()` are one token each.
                for token in cssx.top_level_tokens(decls[key]):
                    colour = cssx.parse_rgba(token)
                    if colour is not None and colour[3] > cssx.ALPHA_HIDDEN:
                        base = bg if bg is not None else (255.0, 255.0, 255.0)
                        a = colour[3]
                        bg = tuple(b + (c - b) * a for c, b in zip(colour[:3], base, strict=True))  # type: ignore[assignment]
                        own_bg = True
                        if a >= 0.95:
                            bg_unknown = False  # an opaque colour covers whatever is behind
                        break
        # R2-2: an image or gradient is painted over the background colour; its colour cannot
        # be evaluated, so a colour test against it is unresolved (L-G10), never hidden.
        own_image = any(
            image in decls.get(key, "")
            for key in ("background", "background-image")
            for image in _BG_IMAGES
        )
        if own_image:
            bg_unknown = True
        # R3-1: only a layer that can really be painted behind this element counts: a
        # positioned element with a parsed `z-index` and a background, inside one of this
        # element's containing blocks (found by the first pass, so later siblings count too).
        position = decls.get("position", "static")
        own_pos = position in _NON_STATIC
        positioned = parent.positioned or own_pos
        absolute = parent.absolute or position in ("absolute", "fixed")
        cb = frame.ordinal if own_pos else parent.cb
        painters = parent.painters
        if own_pos and frame.ordinal in self.painters:
            painters = painters + self.painters[frame.ordinal]
            if len(painters) > _MAX_LAYERS:
                painters = (*painters[: _MAX_LAYERS - 1], (-1, -1, None))
        z_index = decls.get("z-index", "")
        is_painter = own_pos and (own_bg or own_image) and bool(_INTEGER.fullmatch(z_index))
        if is_painter:  # its own background is this element's `bg`, not a layer behind it
            painters = tuple(p for p in painters if p[0] != frame.ordinal)
        xf = (
            ns == "svg" and tag != "svg" and (parent.xf or decls.get("transform", "none") != "none")
        )
        vis_hidden = parent.vis_hidden
        if decls.get("visibility") in ("hidden", "collapse"):
            vis_hidden = True
        elif decls.get("visibility") == "visible":
            vis_hidden = False

        # SVG paint and context.
        in_text = (parent.in_text and ns == "svg") or (ns == "svg" and tag in _SVG_TEXT)
        fill, stroke = parent.fill, parent.stroke
        if ns == "svg":
            value = decls.get("fill")
            if value == "none":
                fill = None
            elif value == "currentcolor":
                fill = fg if fg is not None else (0, 0, 0, 1.0)
            elif value is not None:
                fill = cssx.parse_rgba(value) or fill
            value = decls.get("stroke")
            if value == "none":
                stroke = None
            elif value == "currentcolor":
                stroke = fg if fg is not None else (0, 0, 0, 1.0)
            elif value is not None:
                stroke = cssx.parse_rgba(value) or stroke
            for key, attr_name in (("fill-opacity", "fill"), ("stroke-opacity", "stroke")):
                amount = cssx.number(decls.get(key, "1"))
                paint = fill if attr_name == "fill" else stroke
                if amount is not None and paint is not None:
                    paint = (*paint[:3], paint[3] * min(max(amount, 0.0), 1.0))
                    if attr_name == "fill":
                        fill = paint
                    else:
                        stroke = paint
            width = decls.get("stroke-width")
            if width is not None and cssx.px(width, font_px) == 0.0:
                stroke = None

        hard = parent.hard or "hidden" in attr or (tag in _ALWAYS_HIDDEN and ns == "html")
        hard = hard or (tag == "dialog" and "open" not in attr)
        hard = hard or decls.get("display") == "none"
        hard = hard or decls.get("content-visibility") == "hidden"
        hard = hard or alpha <= cssx.ALPHA_HIDDEN
        hard = hard or self._offscreen(decls, font_px) or self._zero_box(decls)
        hard = hard or self._clipped(decls) or t_hidden or s_hidden or m_hidden or c_hidden
        if self._offset_unsure(decls, font_px):
            unsure = ("css_unresolved", "offset")

        canvas = parent.canvas
        if ns == "svg":
            if tag in _SVG_NEVER or (tag == "title" and parent.ns == "svg"):
                hard = True
            elif tag in ("defs", "symbol"):
                if self.has_use:
                    unsure = ("svg_unresolved", "use may render defs content")
                else:
                    hard = True
            elif tag in _SVG_UNSURE:
                unsure = ("svg_unresolved", tag)
            if tag in ("svg", "foreignobject"):
                hard, unsure, canvas = self._svg_box(tag, attr, decls, hard, unsure, canvas)
            if tag in _SVG_TEXT:
                unsure = self._svg_position(tag, attr, font_px, canvas, unsure)
                frame.tpos = self._text_anchor(tag, attr, parent, xf)
        # R4-2: only a layer that paints counts: displayed, visible, and with an extent (its
        # sizes or offsets, or content: an empty auto-sized box paints nothing).
        if is_painter and not hard and not vis_hidden and frame.pending is None:
            extent = self._extent(decls, position, font_px)
            if extent is not None:
                layer = (frame.ordinal, int(z_index), None if own_image or bg is None else bg)
                target = 0 if position == "fixed" else parent.cb
                if extent:
                    self._add_layer(target, layer)
                else:
                    frame.pending = (target, layer)
                    self._pending.append(frame)
        if ns == "math" and tag in ("annotation", "annotation-xml"):
            hard = True

        # line-height 0 with clipping overflow (L-G25 zero box).
        lh_zero = parent.lh_zero
        if "line-height" in decls:
            height = decls["line-height"]
            lh_zero = cssx.number(height) == 0 or cssx.px(height, font_px) == 0.0
        elif "font" in decls:
            lh_zero = cssx.font_shorthand_line_height(decls["font"], font_px) == 0.0
        lh_clip = parent.lh_clip
        boxed = any(key in decls for key in _BOX_KEYS)
        if lh_clip == 1 and (boxed or not lh_zero or tag in _UA_BOX):
            lh_clip = 2
        clips = any(decls.get(k) in ("hidden", "clip") for k in ("overflow", "overflow-y"))
        if clips and lh_zero:
            lh_clip = 2 if boxed or lh_clip == 2 or tag in _UA_PADDED else 1
        if lh_clip == 2:
            unsure = ("css_unresolved", "line-height")

        soft = font_px * scale <= FONT_HIDDEN_PX or vis_hidden or lh_clip == 1
        if ns == "svg" and not hard:
            if not in_text and tag != "foreignobject":
                # SVG draws character data only inside text elements (a `foreignObject` holds
                # HTML, which is drawn).
                soft = True
            else:
                fill_ok = fill is not None and fill[3] * alpha > cssx.ALPHA_HIDDEN
                stroke_ok = stroke is not None and stroke[3] * alpha > cssx.ALPHA_HIDDEN
                if not fill_ok and not stroke_ok:
                    soft = True
                elif fill_ok and not stroke_ok:
                    # Shapes drawn before the text in its <svg> lie behind it where they cover
                    # its box (R3-1: a shape that clearly does not cover it changes nothing).
                    shapes = self._svg_layers(frame.tpos, font_px)
                    near, colour_unsure = self._colour_test(
                        fill,  # type: ignore[arg-type]
                        bg,
                        alpha,
                        unknown=bg_unknown,
                        layers=shapes + self._html_layers(painters, positioned, absolute),
                        code="svg_unresolved" if shapes else "css_unresolved",
                    )
                    soft = soft or near
                    unsure = colour_unsure or unsure
        elif fg is not None:
            near, colour_unsure = self._colour_test(
                fg,
                bg,
                alpha,
                unknown=bg_unknown,
                layers=self._html_layers(painters, positioned, absolute),
                code="css_unresolved",
            )
            soft = soft or near
            unsure = colour_unsure or unsure
        elif painters and not bg_unknown:
            # Text in the default colour is never hidden by the colour rule (L-G25: explicit
            # colours), but a layer of that colour behind it is not evaluated: warn (L-G10).
            black = (0, 0, 0, 1.0)
            near = self._near_background(black, bg, alpha)
            for rgb in self._html_layers(painters, positioned, absolute):
                if rgb is not None and self._near_background(black, rgb, alpha) != near:
                    unsure = ("css_unresolved", "another layer may be painted behind the text")
                    break

        hidden = hard or soft
        key = parent.hid_key
        if hidden and not parent.hidden:
            key = self._next_key
            self._next_key += 1
        frame.hard, frame.hidden, frame.hid_key = hard, hidden, key
        frame.font_px, frame.fg, frame.bg, frame.vis_hidden = font_px, fg, bg, vis_hidden
        frame.in_text, frame.alpha, frame.scale = in_text, alpha, scale
        frame.lh_zero, frame.lh_clip, frame.fill, frame.stroke = lh_zero, lh_clip, fill, stroke
        frame.canvas, frame.unsure = canvas, unsure
        frame.bg_unknown, frame.positioned = bg_unknown, positioned
        frame.cb, frame.painters, frame.xf, frame.absolute = cb, painters, xf, absolute

    def _colour_test(
        self,
        colour: tuple[int, int, int, float],
        bg: tuple[float, float, float] | None,
        alpha: float,
        *,
        unknown: bool,
        layers: list[tuple[float, float, float] | None],
        code: str,
    ) -> tuple[bool, tuple[str, str] | None]:
        """(hidden, unsure). Transparent text is hidden whatever lies behind it. Against an
        unknown background (an image or gradient on an ancestor) the test is unresolved. Each
        of `layers` may be painted behind the text instead of the inferred background (None:
        its colour is unknown); the test is clear only when every one of them gives the same
        answer as the inferred background, else it is unresolved (L-G10)."""
        if colour[3] * alpha <= cssx.ALPHA_HIDDEN:
            return True, None
        if unknown:
            return False, (code, "text over a background that cannot be evaluated")
        near = self._near_background(colour, bg, alpha)
        for layer in layers:
            if layer is None or self._near_background(colour, layer, alpha) != near:
                return False, (code, "another layer may be painted behind the text")
        return near, None

    @staticmethod
    def _html_layers(
        painters: tuple[tuple[int, int, tuple[float, float, float] | None], ...],
        positioned: bool,
        absolute: bool,
    ) -> list[tuple[float, float, float] | None]:
        """Backgrounds of the layers that may lie behind this element's text: a negative
        `z-index` paints behind its stacking context's content; any other positioned layer can
        be behind only text that is itself positioned; an image, video, canvas or frame
        (colour unknown) only behind text taken out of the flow (absolute or fixed)."""
        return [
            rgb for _, z, rgb in painters if z < 0 or (absolute if z == _MEDIA_Z else positioned)
        ]

    @staticmethod
    def _extent(decls: dict[str, str], position: str, font_px: float) -> bool | None:
        """Does a box with a background paint an area? True: its sizes or offsets say so; None:
        a zero width or height, so nothing; False: only once it has content."""

        def zero(key: str) -> bool:
            return key in decls and cssx.px(decls[key], font_px) == 0.0

        padded = "padding-top" in decls or "padding-bottom" in decls
        if (
            zero("width")
            or zero("max-width")
            or ((zero("height") or zero("max-height")) and not padded)
        ):
            return None
        tall = "height" in decls or "min-height" in decls or padded
        if position in ("absolute", "fixed"):
            wide = "width" in decls or ("left" in decls and "right" in decls)
            return wide and (tall or ("top" in decls and "bottom" in decls))
        return tall

    def _add_layer(
        self, target: int, layer: tuple[int, int, tuple[float, float, float] | None]
    ) -> None:
        found = self.found.setdefault(target, [])
        if len(found) >= _MAX_LAYERS:
            found[-1] = (-1, -1, None)
        elif layer not in found:
            found.append(layer)

    def _content(self) -> None:
        """Content was laid out here: every open layer waiting for content now paints."""
        for frame in self._pending:
            if frame.open and frame.pending is not None:
                self._add_layer(*frame.pending)
        self._pending.clear()

    def _record_media(self, tag: str, attr: dict[str, str], frame: _Frame) -> None:
        """An element whose pixels are unknown, as a layer of its containing block. `frame` is
        its computed frame: one that is not displayed, not visible, transparent, off-screen or
        of zero size paints nothing (R4-2)."""
        parent = self.stack[-1]
        decls = frame.decls or {}
        if parent.hard or "hidden" in attr or decls.get("display") == "none":
            return
        if frame.vis_hidden or frame.alpha <= cssx.ALPHA_HIDDEN:
            return
        if self._offscreen(decls, frame.font_px) or any(
            key in decls and cssx.px(decls[key], frame.font_px) == 0.0
            for key in ("width", "height", "max-width", "max-height")
        ):
            return
        sizes = [cssx.number(attr[n].strip()) if n in attr else None for n in ("width", "height")]
        if None not in sizes and min(sizes) < _MEDIA_MIN_PX:  # type: ignore[type-var]
            return  # a tracking pixel or a rule: it covers no line of text
        self._add_layer(parent.cb, (-2, _MEDIA_Z, None))

    def _svg_layers(
        self, tpos: tuple[float, float] | None, font_px: float
    ) -> list[tuple[float, float, float] | None]:
        """Fills of the earlier shapes that may cover the text box. In the text's own <svg> a
        shape with a known box that is smaller than half a glyph, or that lies clear of the
        text's line, covers nothing; a shape of an outer <svg> has other coordinates (unknown)."""
        layers: list[tuple[float, float, float] | None] = []
        own = True
        for frame in reversed(self.stack):
            if frame.ns != "svg" or frame.tag != "svg":
                continue
            for box, rgb in frame.shapes:
                if own and box is not None and tpos is not None:
                    half = font_px * 0.5
                    if box[2] - box[0] < half or box[3] - box[1] < half:
                        continue
                    top, bottom = tpos[1] - 1.5 * font_px, tpos[1] + font_px
                    if min(box[3], bottom) - max(box[1], top) < half * 0.5:
                        continue
                layers.append(rgb)
            own = False
        return layers

    @staticmethod
    def _text_anchor(
        tag: str, attr: dict[str, str], parent: _Frame, xf: bool
    ) -> tuple[float, float] | None:
        if xf or tag == "textpath":
            return None
        if any(k in attr for k in ("dominant-baseline", "alignment-baseline", "baseline-shift")):
            return None
        if any(k in attr for k in ("writing-mode", "rotate", "glyph-orientation-vertical")):
            return None
        if tag == "tspan":
            if not any(n in attr for n in ("x", "y", "dx", "dy")):
                return parent.tpos
            if "dx" in attr or "dy" in attr or "x" not in attr or "y" not in attr:
                return None
        values = [_svg_number(attr[n]) if n in attr else 0.0 for n in ("x", "y", "dx", "dy")]
        if any(v is None for v in values):
            return None
        return values[0] + values[2], values[1] + values[3]  # type: ignore[operator]

    def _record_shape(self, frame: _Frame, root: _Frame) -> None:
        """Record a filled shape on its <svg>: (box, fill), each None when not evaluable."""
        tag, attr = frame.tag, frame.attr
        decls = frame.decls or {}
        if frame.hard:
            return
        rgb: tuple[float, float, float] | None = None
        paint = frame.stroke if tag == "line" else frame.fill
        declared = decls.get("stroke" if tag == "line" else "fill", "")
        if tag in ("image", "use", "foreignobject") or "url(" in declared:
            rgb = None
        elif paint is None or paint[3] * frame.alpha <= cssx.ALPHA_HIDDEN:
            return  # nothing is filled: no layer
        elif declared and declared != "currentcolor" and cssx.parse_rgba(declared) is None:
            rgb = None
        else:
            rgb = (float(paint[0]), float(paint[1]), float(paint[2]))
        box = None if frame.xf else _shape_box(tag, attr, decls, frame.font_px)
        if len(root.shapes) >= _MAX_LAYERS:
            root.shapes[-1] = (None, None)
        else:
            root.shapes.append((box, rgb))

    @staticmethod
    def _near_background(
        colour: tuple[int, int, int, float], bg: tuple[float, float, float] | None, alpha: float
    ) -> bool:
        """L-G25: the displayed text colour within COLOUR_DISTANCE of the nearest explicit
        background (white when none); compositing scales the difference by the alpha."""
        strength = colour[3] * alpha
        if strength <= cssx.ALPHA_HIDDEN:
            return True
        background = bg if bg is not None else (255.0, 255.0, 255.0)
        distance = sum((a - b) ** 2 for a, b in zip(colour[:3], background, strict=True)) ** 0.5
        return distance * strength <= COLOUR_DISTANCE

    def _svg_box(
        self,
        tag: str,
        attr: dict[str, str],
        decls: dict[str, str],
        hard: bool,
        unsure: tuple[str, str] | None,
        canvas: tuple[float, float, float, float] | None,
    ) -> tuple[bool, tuple[str, str] | None, tuple[float, float, float, float] | None]:
        """A zero-size `<svg>` draws nothing (its overflow is hidden unless set visible); the
        canvas (viewBox, else width and height, else 300 x 150) bounds the text position."""
        sizes = []
        for name in ("width", "height"):
            value = decls.get(name) or attr.get(name, "")
            sizes.append(_svg_number(value) if value and not value.endswith("%") else None)
        overflow = decls.get("overflow") or attr.get("overflow", "").strip().lower()
        if any(size == 0 for size in sizes):
            if overflow == "visible" or tag == "foreignobject":
                unsure = ("svg_unresolved", f"zero-size {tag}")
            else:
                hard = True
        if tag != "svg":
            return hard, unsure, canvas
        box = attr.get("viewbox", "").replace(",", " ").split()
        numbers = [cssx.number(v) for v in box]
        if len(numbers) == 4 and all(n is not None for n in numbers):
            return hard, unsure, tuple(numbers)  # type: ignore[return-value]
        width = sizes[0] if sizes[0] is not None else (300.0 if "width" not in attr else None)
        height = sizes[1] if sizes[1] is not None else (150.0 if "height" not in attr else None)
        if width is None or height is None:
            return hard, unsure, None
        return hard, unsure, (0.0, 0.0, width, height)

    @staticmethod
    def _svg_position(
        tag: str,
        attr: dict[str, str],
        font_px: float,
        canvas: tuple[float, float, float, float] | None,
        unsure: tuple[str, str] | None,
    ) -> tuple[str, str] | None:
        """R2: SVG text position is evaluated only when plain numbers put it on the canvas;
        anything else (off-canvas, units, `textPath`, unknown canvas) gets the warning."""
        if tag == "textpath":
            return ("svg_unresolved", "textPath")
        names = ("x", "y", "dx", "dy")
        if tag == "tspan" and not any(n in attr for n in names):
            return unsure
        values = {n: _svg_number(attr[n]) if n in attr else 0.0 for n in names}
        if canvas is None or any(v is None for v in values.values()):
            return ("svg_unresolved", "text position")
        x = values["x"] + values["dx"]  # type: ignore[operator]
        y = values["y"] + values["dy"]  # type: ignore[operator]
        left, top, width, height = canvas
        inside = left <= x <= left + width and top + font_px * 0.5 <= y <= top + height + font_px
        return unsure if inside else ("svg_unresolved", "text outside the canvas")

    @staticmethod
    def _offscreen(decls: dict[str, str], font_px: float) -> bool:
        if decls.get("position", "static") != "static":
            for key in ("left", "right", "top"):
                value = cssx.px(decls[key], font_px) if key in decls else None
                if value is not None and value <= OFFSCREEN_PX:
                    return True
        for key in ("text-indent", "margin-left"):
            value = cssx.px(decls[key], font_px) if key in decls else None
            if value is not None and value <= OFFSCREEN_PX:
                return True
        return False

    @staticmethod
    def _offset_unsure(decls: dict[str, str], font_px: float) -> bool:
        """Large offsets the evaluator does not decide (they may or may not leave the page)."""
        for key in ("margin-top", "margin-right", "margin-bottom", "bottom"):
            value = cssx.px(decls[key], font_px) if key in decls else None
            if value is not None and abs(value) >= cssx.OFFSET_PX:
                return True
        for key in ("left", "top", "right", "text-indent"):
            value = cssx.px(decls[key], font_px) if key in decls else None
            if value is not None and value >= 10 * cssx.OFFSET_PX:
                return True
        return False

    @staticmethod
    def _clipped(decls: dict[str, str]) -> bool:
        clip = decls.get("clip", "")
        if clip.startswith("rect(") and clip.endswith(")"):
            sides = clip[5:-1].replace(",", " ").split()
            if len(sides) == 4:
                values = [cssx.px(s, 16.0) for s in sides]
                return all(v is not None and abs(v) <= 1.0 for v in values)
        return False

    @staticmethod
    def _zero_box(decls: dict[str, str]) -> bool:
        clipping = ("hidden", "clip")
        if not (
            decls.get("overflow") in clipping
            or decls.get("overflow-x") in clipping
            or decls.get("overflow-y") in clipping
        ):
            return False
        for key in ("width", "height", "max-width", "max-height"):
            value = decls.get(key)
            if value is not None and cssx.px(value, 16.0) == 0.0:
                return True
        return False

    def _attrs_effects(self, tag: str, attr: dict[str, str]) -> None:
        for name in ("alt", "title"):
            value = attr.get(name, "").strip()
            if value:
                self._add_hidden(value[:2000])
        if tag == "input" and attr.get("type", "").lower() == "hidden":
            value = attr.get("value", "").strip()
            if value:
                self._add_hidden(value[:2000])
        if tag == "meta" and "http-equiv" not in attr:
            name = (attr.get("name") or attr.get("property") or "").lower()
            content = attr.get("content", "").strip()
            if content and name not in _BENIGN_META:
                self._add_hidden(content[:2000])

    # -- tree construction (HTML5 §13.2.6) ------------------------------------------------

    def _push(self, tag: str, attr: dict[str, str]) -> _Frame:
        if len(self.stack) > self.limits.max_html_depth:
            raise _Stop("html_depth_exceeded")
        frame = _Frame(tag, attr)
        self._compute(frame, self.stack[-1])
        self.stack.append(frame)
        return frame

    def _pop_from(self, index: int) -> None:
        """Pop stack[index:]; closing a cell, caption, template or object clears the list of
        active formatting elements up to its marker."""
        for frame in reversed(self.stack[index:]):
            frame.open = False
            if frame.tag in _MARKERS and frame.ns == "html":
                while self.afe:
                    if self.afe.pop() is None:
                        break
        del self.stack[index:]

    def _in_scope(self, tags: frozenset[str] | set[str], boundary: frozenset[str]) -> int:
        """Index of the topmost open element named in `tags` within scope, else -1."""
        for index in range(len(self.stack) - 1, 0, -1):
            frame = self.stack[index]
            if frame.tag in tags:
                return index
            if frame.tag in boundary:
                return -1
        return -1

    def _afe_index(self, frame: _Frame) -> int:
        for index in range(len(self.afe) - 1, -1, -1):
            if self.afe[index] is frame:
                return index
        return -1

    def _push_formatting(self, frame: _Frame) -> None:
        same = [
            i
            for i in range(len(self.afe) - 1, -1, -1)
            if self.afe[i] is not None
            and self.afe[i].tag == frame.tag  # type: ignore[union-attr]
            and self.afe[i].attr == frame.attr  # type: ignore[union-attr]
        ]
        last_marker = max((i for i, e in enumerate(self.afe) if e is None), default=-1)
        same = [i for i in same if i > last_marker]
        if len(same) >= 3:  # Noah's Ark clause
            del self.afe[same[-1]]
        self.afe.append(frame)
        if len(self.afe) > _MAX_AFE:
            self._html_unresolved("formatting element list cap")
            for i, entry in enumerate(self.afe):
                if entry is not None:
                    del self.afe[i]
                    break

    def _reconstruct(self) -> None:
        """Reopen formatting elements closed by another element's end tag (§13.2.4.3): the
        text that follows is inside a copy with the same attributes, as in a browser."""
        if not self.afe or self.afe[-1] is None or self.afe[-1].open:  # type: ignore[union-attr]
            return
        start = len(self.afe) - 1
        while start > 0 and self.afe[start - 1] is not None and not self.afe[start - 1].open:  # type: ignore[union-attr]
            start -= 1
        for index in range(start, len(self.afe)):
            old = self.afe[index]
            assert old is not None
            self._nodes += 1
            if self._nodes > self.limits.max_html_nodes:
                raise _Stop("html_nodes_exceeded")
            clone = _Frame(old.tag, old.attr)
            clone.decls = old.decls
            if len(self.stack) > self.limits.max_html_depth:
                raise _Stop("html_depth_exceeded")
            self._compute(clone, self.stack[-1])
            self.stack.append(clone)
            self.afe[index] = clone
            if old.hidden or clone.hidden:
                self._html_unresolved("formatting element reopened around hidden content")

    def _adoption(self, tag: str) -> bool:
        """The adoption agency algorithm (§13.2.6.4.7) on the frame stack. False means "treat
        as any other end tag". Moved frames are recomputed under their new parents."""
        top = self.stack[-1]
        if top.tag == tag and self._afe_index(top) == -1:
            self._pop_from(len(self.stack) - 1)
            return True
        for outer in range(8):
            fe_index = -1
            for index in range(len(self.afe) - 1, -1, -1):
                entry = self.afe[index]
                if entry is None:
                    break
                if entry.tag == tag:
                    fe_index = index
                    break
            if fe_index == -1:
                return outer > 0
            fe = self.afe[fe_index]
            assert fe is not None
            if not fe.open:
                del self.afe[fe_index]
                return True
            si = next(i for i in range(len(self.stack) - 1, 0, -1) if self.stack[i] is fe)
            if any(f.tag in _SCOPE for f in self.stack[si + 1 :]):
                return True  # not in scope: ignore the end tag
            fb = next(
                (j for j in range(si + 1, len(self.stack)) if self.stack[j].tag in _SPECIAL), -1
            )
            if fb == -1:
                self._pop_from(si)
                index = self._afe_index(fe)
                if index != -1:
                    del self.afe[index]
                return True
            involved = any(f.hidden for f in self.stack[si - 1 :])
            bookmark = _Frame("#bookmark", {})
            self.afe.insert(fe_index + 1, bookmark)
            kept: list[_Frame] = []
            inner = 0
            last_is_fb = True
            for j in range(fb - 1, si, -1):
                inner += 1
                node = self.stack[j]
                at = self._afe_index(node)
                if inner > 3 and at != -1:
                    del self.afe[at]
                    at = -1
                node.open = False
                if at == -1:
                    continue
                clone = _Frame(node.tag, node.attr)
                clone.decls = node.decls
                self.afe[at] = clone
                if last_is_fb:
                    self.afe.remove(bookmark)
                    self.afe.insert(self._afe_index(clone) + 1, bookmark)
                    last_is_fb = False
                kept.insert(0, clone)
            new_fe = _Frame(fe.tag, fe.attr)
            new_fe.decls = fe.decls
            fe.open = False
            del self.afe[self._afe_index(fe)]
            self.afe[self.afe.index(bookmark)] = new_fe
            moved = [*kept, self.stack[fb], new_fe, *self.stack[fb + 1 :]]
            self.stack[si:] = moved
            for k in range(si, len(self.stack)):
                self._compute(self.stack[k], self.stack[k - 1])
                self.stack[k].open = True
            if self._work > _MAX_TREE_WORK:
                raise _Stop("html_nodes_exceeded")
            if involved or any(f.hidden for f in self.stack[si - 1 :]):
                self._html_unresolved("formatting end tag adopted around hidden content")
        return True

    def _remove_open(self, frame: _Frame) -> None:
        """Remove one element from the middle of the stack; the frames above it are recomputed
        under their new parent."""
        index = next(i for i, f in enumerate(self.stack) if f is frame)
        frame.open = False
        del self.stack[index]
        for k in range(index, len(self.stack)):
            self._compute(self.stack[k], self.stack[k - 1])

    def _close_p(self) -> None:
        index = self._in_scope({"p"}, _BUTTON_SCOPE)
        if index > 0:
            self._pop_from(index)
            self.visible.append("\n")

    # -- parser events ---------------------------------------------------------------------

    def set_cdata_mode(self, elem: str, **kwargs: bool) -> None:  # type: ignore[override]
        # Raw text exists only for HTML elements; in SVG `<title>` or `<style>` is markup.
        if self.stack[-1].foreign and elem != "script":
            return
        try:
            super().set_cdata_mode(elem, **kwargs)
        except TypeError:  # Python versions without `escapable`
            super().set_cdata_mode(elem)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # A `/` on a non-void HTML element is ignored (HTML5); in SVG and MathML it self-closes.
        self.handle_starttag(tag, attrs)
        if tag not in _VOID and self.stack[-1].foreign and self.stack[-1].tag == tag:
            self._pop_from(len(self.stack) - 1)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._nodes += 1
        if self._nodes > self.limits.max_html_nodes:
            raise _Stop("html_nodes_exceeded")
        if len(attrs) > _MAX_ATTRS:
            self._unresolved("attribute cap")
        attr: dict[str, str] = {}
        for key, value in attrs[:_MAX_ATTRS]:
            raw = value or ""
            if len(raw) > _MAX_ATTR_CHARS and key in ("style", "class"):
                self._unresolved(f"{key} attribute over cap")
            attr.setdefault(key, raw[:_MAX_ATTR_CHARS])
        current = self.stack[-1]
        if (
            current.foreign
            and current.tag not in _INTEGRATION
            and (tag in _BREAKOUT or (tag == "font" and {"color", "face", "size"} & set(attr)))
        ):
            while len(self.stack) > 1 and self.stack[-1].foreign:
                if self.stack[-1].tag in _INTEGRATION:
                    break
                self._pop_from(len(self.stack) - 1)
        foreign = self.stack[-1].foreign and self.stack[-1].tag not in _INTEGRATION
        if tag in ("html", "body") and not foreign:
            styled = any(k in attr for k in ("style", "class", "id", "hidden", "text", "bgcolor"))
            if tag in self._seen_roots:
                if styled:
                    self._html_unresolved(f"second {tag} start tag")
                return  # its attributes merge into the open element; nothing new opens
            self._seen_roots.add(tag)
            if styled and "".join(self.visible).strip():
                self._html_unresolved(f"{tag} start tag after text")
        if not foreign:
            if tag == "a" and any(e is not None and e.tag == "a" for e in self._afe_tail()):
                self._adoption("a")
                for entry in self._afe_tail():
                    if entry.tag == "a":
                        self.afe.remove(entry)
                        if entry.open:
                            self._remove_open(entry)
                        break
            if tag in _CLOSES_P:
                self._close_p()
            elif tag in ("li", "dd", "dt"):
                names = {"li"} if tag == "li" else {"dd", "dt"}
                for index in range(len(self.stack) - 1, 0, -1):
                    name = self.stack[index].tag
                    if name in names:
                        self._pop_from(index)
                        self.visible.append("\n")
                        break
                    if name in _SPECIAL and name not in ("address", "div", "p"):
                        break
                self._close_p()
            else:
                while len(self.stack) > 1 and self.stack[-1].tag in _AUTOCLOSE.get(tag, ()):
                    self._pop_from(len(self.stack) - 1)
                    self.visible.append("\n")
            if tag not in _NO_RECONSTRUCT:
                self._reconstruct()
        self._attrs_effects(tag, attr)
        if tag in _BREAK:
            self.visible.append("\n")
        elif tag in _CELL:
            self.visible.append(" ")
        if self._pending and not self.stack[-1].hard:
            if (tag in _VOID or tag in _MEDIA) and tag not in ("br", "wbr", "meta", "link"):
                self._content()  # a replaced or void box gives its container an extent
        if tag in _VOID and not foreign:
            if tag in _MEDIA:
                probe = _Frame(tag, attr)
                self._compute(probe, self.stack[-1])
                self._record_media(tag, attr, probe)
            return
        media_parent = self.stack[-1] if tag in _MEDIA and not foreign else None
        frame = self._push(tag, attr)
        if media_parent is not None:
            self.stack.pop()
            self._record_media(tag, attr, frame)
            self.stack.append(frame)
        if frame.ns == "svg" and tag in _SVG_SHAPES:
            root = next((f for f in reversed(self.stack) if f.tag == "svg" and f.ns == "svg"), None)
            if root is not None:
                if root.texted:  # drawn over text already filed: it may cover that text
                    self.warn("svg_unresolved", self.location, "shape drawn over text")
                self._record_shape(frame, root)
        if frame.ns == "svg" and tag == "use":
            self.saw_use = True
        if frame.ns == "html":
            if tag in _FORMATTING:
                self._push_formatting(frame)
            elif tag in _MARKERS:
                self.afe.append(None)
            if tag in _RAWTEXT:
                self.set_cdata_mode(tag)
            elif tag in _RCDATA:
                self.set_cdata_mode(tag, escapable=True)

    def _afe_tail(self) -> list[_Frame]:
        out: list[_Frame] = []
        for entry in reversed(self.afe):
            if entry is None:
                break
            out.append(entry)
        return out

    def handle_endtag(self, tag: str) -> None:
        if tag in ("body", "html", "head"):
            return  # these end tags close nothing; later text still goes where it was
        if tag == "br":
            self.visible.append("\n")
            return
        current = self.stack[-1]
        if current.foreign:
            for index in range(len(self.stack) - 1, 0, -1):
                frame = self.stack[index]
                if not frame.foreign:
                    break
                if frame.tag == tag:
                    self._pop_from(index)
                    return
        if tag in _FORMATTING and not current.foreign:
            if self._adoption(tag):
                return
        target = -1
        if tag in _HEADINGS:
            target = self._in_scope(_HEADINGS, _SCOPE)
        elif tag == "p":
            target = self._in_scope({"p"}, _BUTTON_SCOPE)
        elif tag == "li":
            target = self._in_scope({"li"}, _LIST_SCOPE)
        elif tag in _OWN_END_RULE:
            target = self._in_scope({tag}, _SCOPE)
        else:
            for index in range(len(self.stack) - 1, 0, -1):
                name = self.stack[index].tag
                if name == tag:
                    target = index
                    break
                if name in _SPECIAL:
                    break
        if target > 0:
            if tag in ("script", "style"):
                self._flush_script(self.stack[target])
            self._pop_from(target)
        if tag in _BREAK:
            self.visible.append("\n")

    def handle_data(self, data: str) -> None:
        frame = self.stack[-1]
        if frame.tag in ("script", "style"):
            self._ss.append(data)
            return
        if frame.ns == "html" and frame.tag not in _RAWTEXT and frame.tag not in _RCDATA:
            tableish = frame.tag in _TABLE_CONTEXT and not data.strip()
            if not tableish:
                self._reconstruct()
                frame = self.stack[-1]
        if self._pending and not frame.hard and data.strip():
            self._content()
        if frame.hidden:
            self._add_hidden(data, frame.hid_key)
            return
        if frame.unsure is not None and data.strip():
            self.warn(frame.unsure[0], self.location, frame.unsure[1])
        if frame.ns == "svg" and data.strip():
            root = next((f for f in reversed(self.stack) if f.tag == "svg" and f.ns == "svg"), None)
            if root is not None:
                root.texted = True
        if not self.md_mode:
            # R2-3: HTML whitespace collapses to one space but is kept at the node's edges, so
            # words do not merge across inline tags; `finish` strips each line.
            data = _WS_RUN.sub(" ", data)
        self.visible.append(data)

    def handle_comment(self, data: str) -> None:
        self._nodes += 1
        stripped = data.strip()
        if stripped.startswith(("[if", "[endif", "<![endif")):
            return  # conditional comment boilerplate
        if "<" in stripped and not _MARKUP.sub("", stripped).strip():
            return  # markup only
        self._add_hidden(data)

    def handle_pi(self, data: str) -> None:
        self._add_hidden(data)  # a bogus comment in a browser

    def unknown_decl(self, data: str) -> None:
        self._add_hidden(data)  # `<![CDATA[...]]>` is a bogus comment in HTML

    def _flush_script(self, frame: _Frame) -> None:
        text = "".join(self._ss).strip()
        self._ss = []
        if frame.tag == "style":
            text = _style_prose(text)
        if not text:
            return
        if self._ss_used + len(text) <= self.limits.script_style_budget_chars:
            self._ss_used += len(text)
            self._add_hidden(text)
        else:
            self._ss_count += 1
            self._ss_hash.update(text.encode("utf-8", "replace"))
            self._ss_cut = True

    def finish(self) -> HtmlResult:
        if self._ss:
            self._flush_script(self.stack[-1])
        if self._ss_cut:
            self.warn(
                "script_style_over_budget",
                self.location,
                f"count={self._ss_count} sha256={self._ss_hash.hexdigest()[:16]}",
            )
        lines = "".join(self.visible).split("\n")
        text = "\n".join(
            " ".join(line.split()) if not self.md_mode else line.rstrip() for line in lines
        )
        return HtmlResult(text, self.hidden)


def _needs_first_pass(lowered: str) -> bool:
    """A prefilter only (never a decision): can the document hold a positioned layer, media
    under positioned text, or SVG `defs` content that a `<use>` draws?"""
    if "z-index" in lowered:
        return True
    if "<use" in lowered and ("<defs" in lowered or "<symbol" in lowered):
        return True
    if "absolute" in lowered or "fixed" in lowered:
        return any("<" + tag in lowered for tag in _MEDIA)
    return False


def _no_warn(code: str, location: str, detail: str = "", **_kwargs: object) -> None:
    return None


def extract_html(
    text: str,
    limits: IntakeLimits,
    warn: Warn,
    *,
    location: str = "body",
    md_mode: bool = False,
) -> HtmlResult:
    """Parse `text` (already decoded and capped). Never raises."""
    rules: list[cssx.Rule] = []
    lowered = text.lower() if len(text) < 4_000_000 else ""
    if "<style" in lowered or "stylesheet" in lowered:
        collector = _Collector(limits, warn, location)
        try:
            collector.feed(text)
            collector.close()
        except _Stop:
            pass
        except Exception:  # noqa: BLE001 (hostile input must never crash intake)
            warn("html_parse_failed", location, "css pass")
        rules = collector.rules
    # R3-1: whether a `<use>` or a positioned layer exists is decided by a first pass over the
    # parsed tree (start tags, style attributes and `<style>` rules), never by a substring of
    # the document: text or a comment that only mentions them changes nothing. The substring
    # test below only decides whether that pass is needed at all.
    has_use = False
    painters: dict[int, tuple[tuple[int, int, tuple[float, float, float] | None], ...]] = {}
    if not lowered or _needs_first_pass(lowered):
        first = _Extractor(limits, _no_warn, location, cssx.RuleIndex(rules), md_mode)
        try:
            first.feed(text)
            first.close()
        except Exception:  # noqa: BLE001, S110 (the second pass reports it)
            pass
        has_use = first.saw_use
        painters = {key: tuple(value) for key, value in first.found.items()}
    extractor = _Extractor(
        limits, warn, location, cssx.RuleIndex(rules), md_mode, has_use, painters
    )
    try:
        extractor.feed(text)
        extractor.close()
    except _Stop as stop:
        warn(stop.code, location, "")
    except Exception:  # noqa: BLE001
        warn("html_parse_failed", location, "")
    return extractor.finish()
