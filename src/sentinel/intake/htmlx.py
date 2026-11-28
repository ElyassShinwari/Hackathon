# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Rendered-visible text and hidden content of an HTML document (brief G item 5, `.html` row;
15 L-G9, L-G10, L-G25, L-G33; 04 TH-02; 09 §2).

Built on the standard library `html.parser` events only. Nothing is fetched, executed or
rendered. Depth and node counts are capped; the parse child's CPU limit is the backstop.

Tree building follows the HTML5 rules that matter for hiding: a `/` on a non-void HTML element
is ignored; an end tag for an inline element never pops through a "special" element (so
`<span><div hidden></span>x</div>` keeps `x` hidden); block end tags pop to their match unless
a scope boundary (`template`, `table`, ...) lies between; implied end tags close `p`, `li`,
`dt`, `dd`, `option`, `tr`, `td`, `th`.

What counts as hidden (stated in the PR; L-G25), element by element:
- Hard (inherits, cannot be undone below): the `hidden` attribute; `display:none`; `opacity` 0;
  off-screen positioning (`position` other than static with left, right or top at or below
  -500 px, or `text-indent` or `margin-left` at or below -500 px); a zero-size box (width,
  height, max-width or max-height of 0 with `overflow` hidden, clip, or either axis);
  `clip:rect()` with every side at most 1 px; `content-visibility:hidden`; `transform:scale(0)`;
  elements a browser never renders: template, noscript, noembed, noframes, iframe, datalist,
  rp, audio, video, canvas, object, a `dialog` without `open`, SVG `desc`, `title`, `metadata`.
- Soft (evaluated per element on its own and inherited values, like a browser): font size at
  or below 2 px (pt, pc, em, rem, % converted; `font` shorthand read); `visibility` hidden or
  collapse; a fully transparent text colour (`transparent`, alpha 0); a text colour within
  Euclidean distance 20 (8-bit RGB) of the nearest explicit background, white when none.
  Colours come from `color`, `-webkit-text-fill-color`, SVG `fill`, `<font color>`,
  `<body text>`; backgrounds from `background*` and `bgcolor`.
- Always hidden text: comments (conditional comments and markup-only comments are boilerplate
  and dropped), processing instructions, CDATA sections, `<script>` text (and prose in `<style>`
  comments and `content:` strings) within the budget, `alt` and `title` attributes, hidden form
  values, `<meta>` content except a short presentational list.
- Anything not evaluable (external or `@media` or `media=` sheets, selectors with combinators,
  `calc()`, `var()`, unknown colour names, an element whose attribute or declaration caps were
  hit) is `css_unresolved`: the text stays visible and the warning is recorded (L-G10).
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
_SVG_HIDDEN = frozenset({"desc", "metadata"})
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
    "address article aside blockquote details div dl fieldset figcaption figure footer form "
    "h1 h2 h3 h4 h5 h6 header hr main nav ol p pre section table ul".split()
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


@dataclass
class _Frame:
    tag: str
    hard: bool
    hidden: bool
    hid_key: int
    font_px: float
    fg: cssx.Colour | None
    bg: cssx.Colour | None
    vis_hidden: bool
    foreign: bool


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
    ) -> None:
        super().__init__(convert_charrefs=True)
        self.limits = limits
        self.warn = warn
        self.location = location
        self.index = index
        self.md_mode = md_mode
        self.stack: list[_Frame] = [
            _Frame("#root", False, False, 0, 16.0, None, None, False, False)
        ]
        self.visible: list[str] = []
        self.hidden: list[tuple[str, str]] = []
        self._hidden_key = -1
        self._nodes = 0
        self._next_key = 1
        self._ss: list[str] = []
        self._ss_used = 0
        self._ss_count = 0
        self._ss_hash = hashlib.sha256()
        self._ss_cut = False

    # -- helpers ---------------------------------------------------------------------------

    def _unresolved(self, detail: str) -> None:
        self.warn("css_unresolved", self.location, detail)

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

    def _declarations(self, tag: str, attr: dict[str, str]) -> dict[str, str]:
        class_attr = attr.get("class", "")
        if len(class_attr) > 500 or class_attr.count(" ") > 30:
            self._unresolved("class list over cap")
        classes = frozenset(class_attr[:500].lower().split()[:30])
        ident = attr.get("id", "")[:100].lower()
        final: dict[str, str] = {}
        # Presentational attributes: lowest priority.
        if tag == "font" and attr.get("color"):
            final["color"] = attr["color"].strip().lower()
        if tag == "body" and attr.get("text"):
            final["color"] = attr["text"].strip().lower()
        if tag in ("body", "table", "tr", "td", "th") and attr.get("bgcolor"):
            final["background-color"] = attr["bgcolor"].strip().lower()
        if tag in ("text", "tspan") and attr.get("fill"):
            final["color"] = attr["fill"].strip().lower()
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

    def _computed(self, tag: str, attr: dict[str, str], parent: _Frame) -> _Frame:
        decls = self._declarations(tag, attr)
        font_px = parent.font_px
        size = None
        if "font-size" in decls:
            size = cssx.px(decls["font-size"], parent.font_px)
        elif "font" in decls:
            size = cssx.font_shorthand_size(decls["font"], parent.font_px)
        if size is not None:
            font_px = size
        fg = parent.fg
        for key in ("color", "fill", "-webkit-text-fill-color"):
            if key in decls and (tag not in ("svg",) or key != "fill"):
                colour = cssx.parse_colour(decls[key])
                if colour is not None and (
                    key != "fill" or parent.foreign or tag in ("text", "tspan")
                ):
                    fg = colour
        bg = parent.bg
        for key in ("background-color", "background"):
            if key in decls:
                for token in decls[key].replace(",", " , ").split()[:8]:
                    colour = cssx.parse_colour(token)
                    if colour is not None and colour != cssx.TRANSPARENT:
                        bg = colour
                        break
        vis_hidden = parent.vis_hidden
        if decls.get("visibility") in ("hidden", "collapse"):
            vis_hidden = True
        elif decls.get("visibility") == "visible":
            vis_hidden = False
        foreign = parent.foreign or tag in ("svg", "math")
        hard = parent.hard or "hidden" in attr or tag in _ALWAYS_HIDDEN
        hard = hard or (tag == "dialog" and "open" not in attr)
        hard = hard or (parent.foreign or tag == "svg") and tag in _SVG_HIDDEN
        hard = hard or (foreign and tag == "title")
        hard = hard or decls.get("display") == "none"
        hard = hard or decls.get("content-visibility") == "hidden"
        hard = hard or self._opacity_zero(decls.get("opacity", ""))
        hard = hard or self._offscreen(decls, font_px) or self._zero_box(decls)
        hard = hard or self._clipped(decls) or self._scaled_away(decls.get("transform", ""))
        soft = font_px <= FONT_HIDDEN_PX or vis_hidden
        if fg is not None:
            if fg == cssx.TRANSPARENT:
                soft = True
            else:
                background = bg if bg is not None else (255, 255, 255)
                distance = sum((a - b) ** 2 for a, b in zip(fg, background, strict=True))
                soft = soft or distance <= COLOUR_DISTANCE**2
        hidden = hard or soft
        key = parent.hid_key
        if hidden and not parent.hidden:
            key = self._next_key
            self._next_key += 1
        return _Frame(tag, hard, hidden, key, font_px, fg, bg, vis_hidden, foreign)

    @staticmethod
    def _opacity_zero(value: str) -> bool:
        if not value:
            return False
        try:
            number = float(value[:-1]) / 100 if value.endswith("%") else float(value)
        except ValueError:
            return False
        return number <= 0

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

    @staticmethod
    def _scaled_away(value: str) -> bool:
        value = value.replace(" ", "")
        for fn in ("scale(", "scale3d("):
            if value.startswith(fn) and value.endswith(")"):
                parts = value[len(fn) : -1].split(",")
                try:
                    return all(float(p) == 0.0 for p in parts[: 3 if fn == "scale3d(" else 2])
                except ValueError:
                    return False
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

    # -- parser events ---------------------------------------------------------------------

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # A `/` on a non-void HTML element is ignored (HTML5); in SVG and MathML it self-closes.
        self.handle_starttag(tag, attrs)
        if tag not in _VOID and self.stack[-1].foreign and self.stack[-1].tag == tag:
            self.handle_endtag(tag)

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
        # Implied end tags.
        while len(self.stack) > 1:
            top = self.stack[-1].tag
            if top in _AUTOCLOSE.get(tag, ()) or (top == "p" and tag in _CLOSES_P):
                del self.stack[-1]
                self.visible.append("\n")
            else:
                break
        parent = self.stack[-1]
        self._attrs_effects(tag, attr)
        if tag in _BREAK:
            self.visible.append("\n")
        elif tag in _CELL:
            self.visible.append(" ")
        if tag in _VOID:
            return
        if len(self.stack) > self.limits.max_html_depth:
            raise _Stop("html_depth_exceeded")
        self.stack.append(self._computed(tag, attr, parent))

    def handle_endtag(self, tag: str) -> None:
        target = -1
        for index in range(len(self.stack) - 1, 0, -1):
            name = self.stack[index].tag
            if name == tag:
                target = index
                break
            if tag in _OWN_END_RULE:
                if name in _SCOPE:
                    break
            elif name in _SPECIAL:
                break
        if target > 0:
            if tag in ("script", "style"):
                self._flush_script(self.stack[target])
            del self.stack[target:]
        if tag in _BREAK:
            self.visible.append("\n")

    def handle_data(self, data: str) -> None:
        frame = self.stack[-1]
        if frame.tag in ("script", "style"):
            self._ss.append(data)
            return
        if frame.hidden:
            self._add_hidden(data, frame.hid_key)
            return
        if not self.md_mode:
            data = " ".join(data.split()) if data.strip() else " "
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
    extractor = _Extractor(limits, warn, location, cssx.RuleIndex(rules), md_mode)
    try:
        extractor.feed(text)
        extractor.close()
    except _Stop as stop:
        warn(stop.code, location, "")
    except Exception:  # noqa: BLE001
        warn("html_parse_failed", location, "")
    return extractor.finish()
