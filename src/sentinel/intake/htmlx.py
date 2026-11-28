# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Rendered-visible text and hidden content of an HTML document (brief G item 5, `.html` row;
15 L-G9, L-G10, L-G25, L-G33; 04 TH-02; 09 §2).

Built on the standard library `html.parser` only (03 §13 names `beautifulsoup4` with that same
parser; nothing here needs more than events, so the dependency is not used). Nothing is
fetched, executed or rendered. Depth and node counts are capped; the parse child's CPU limit is
the backstop for any parser-internal slow path.

What counts as hidden (stated in the PR; L-G25):
- inline `style` and `<style>` rules with simple tag, class or id selectors (a comma list, and
  compound forms such as `p.note#x`): `display:none`; `visibility:hidden` or `collapse`;
  `opacity` of 0; a font size at or below 2 px (pt, em, rem, % and the like converted: 1 pt =
  1.333 px, 1 pc = 16 px, 1 rem = 16 px, em and % relative to the parent's size); off-screen
  positioning (`position:absolute|fixed` with left, right or top at or below -500 px, or
  `text-indent` or a left margin at or below -500 px); a zero-size box (width, height, max-width
  or max-height of 0 with `overflow:hidden`); `clip:rect(0,0,0,0)`; text whose colour (own or
  inherited) lies within Euclidean distance 20 (8-bit RGB) of the nearest explicit ancestor
  background, which is white when none is set;
- the `hidden` attribute; comments; `<script>`, `<style>`, `<template>`, `<noscript>` text
  (script and style text beyond the budget is kept as a count and a hash only); `alt` and
  `title` attributes; `<input type=hidden>` values; `<meta>` content except a short list of
  presentational names (viewport, theme-color, color-scheme, format-detection, robots,
  referrer, generator, `http-equiv`).
Whatever cannot be evaluated (external or `@media` or `media=` style sheets, selectors with
combinators, pseudo-classes or attributes) stays visible with the `css_unresolved` warning.
Hiding inherits down the tree; a descendant cannot un-hide itself (the safer reading).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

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
_ALWAYS_HIDDEN = frozenset({"template", "noscript"})
_BENIGN_META = frozenset(
    "viewport theme-color color-scheme format-detection robots referrer generator".split()
)
_NAMED = {
    "white": (255, 255, 255),
    "black": (0, 0, 0),
    "red": (255, 0, 0),
    "lime": (0, 255, 0),
    "green": (0, 128, 0),
    "blue": (0, 0, 255),
    "yellow": (255, 255, 0),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "silver": (192, 192, 192),
    "navy": (0, 0, 128),
    "ivory": (255, 255, 240),
    "snow": (255, 250, 250),
    "whitesmoke": (245, 245, 245),
    "ghostwhite": (248, 248, 255),
    "aliceblue": (240, 248, 255),
    "azure": (240, 255, 255),
}
_HEX = re.compile(r"#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})")
_LENGTH = re.compile(r"(-?[0-9]*\.?[0-9]+)(px|pt|pc|em|rem|ex|%|cm|mm|in)?")
_SIMPLE_SELECTOR = re.compile(r"[a-z0-9*]*(?:[.#][-_a-z0-9]+)*")
_PART = re.compile(r"[.#][-_a-z0-9]+")
_TAG_NAMES = frozenset(
    "a b i u em strong span div p br hr img ul ol li table tr td th h1 h2 h3 h4 h5 h6 details "
    "summary font center pre code blockquote section article body html head title style script "
    "template noscript input meta link form label button iframe object svg".split()
)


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


# -- colours and lengths ---------------------------------------------------------------------


def _parse_colour(value: str) -> tuple[int, int, int] | None:
    value = value.strip()[:64]
    if value in _NAMED:
        return _NAMED[value]
    if _HEX.fullmatch(value):
        digits = value[1:]
        if len(digits) in (3, 4):
            r, g, b = (int(c * 2, 16) for c in digits[:3])
            alpha = int(digits[3] * 2, 16) if len(digits) == 4 else 255
        else:
            r, g, b = (int(digits[i : i + 2], 16) for i in (0, 2, 4))
            alpha = int(digits[6:8], 16) if len(digits) == 8 else 255
        return (r, g, b) if alpha else None
    if value.startswith(("rgb(", "rgba(")) and value.endswith(")"):
        inner = value[value.index("(") + 1 : -1].replace("/", " ").replace(",", " ")
        parts = inner.split()
        if len(parts) < 3:
            return None
        channels: list[int] = []
        for part in parts[:3]:
            try:
                if part.endswith("%"):
                    channels.append(round(float(part[:-1]) * 2.55))
                else:
                    channels.append(round(float(part)))
            except ValueError:
                return None
        if len(parts) >= 4:
            try:
                alpha = float(parts[3].rstrip("%")) / (100 if parts[3].endswith("%") else 1)
            except ValueError:
                alpha = 1.0
            if alpha <= 0:
                return None
        return (
            max(0, min(255, channels[0])),
            max(0, min(255, channels[1])),
            max(0, min(255, channels[2])),
        )
    return None


def _first_colour(value: str) -> tuple[int, int, int] | None:
    for token in value.replace(",", ", ").split()[:8]:
        colour = _parse_colour(token.rstrip(","))
        if colour is not None:
            return colour
    return None


def _px(value: str, parent_px: float) -> float | None:
    value = value.strip()
    if len(value) > 32:
        return None
    match = _LENGTH.fullmatch(value)
    if not match:
        return None
    number = float(match.group(1))
    unit = match.group(2)
    if unit is None:
        return 0.0 if number == 0 else None
    factors = {"px": 1.0, "pt": 4 / 3, "pc": 16.0, "rem": 16.0, "cm": 37.8, "mm": 3.78, "in": 96.0}
    if unit in factors:
        return number * factors[unit]
    if unit == "em":
        return number * parent_px
    if unit == "ex":
        return number * parent_px / 2
    return number * parent_px / 100  # %


# -- CSS ---------------------------------------------------------------------------------------


def _decls(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in text.split(";", 200)[:200]:
        key, sep, value = part.partition(":")
        if not sep:
            continue
        key = key.strip().lower()[:40]
        value = value.replace("!important", "").strip().lower()[:200]
        if key:
            out[key] = value
    return out


@dataclass(frozen=True)
class _Rule:
    tag: str
    classes: frozenset[str]
    ident: str
    specificity: tuple[int, int, int]
    order: int
    decls: dict[str, str]


def _parse_selector(selector: str) -> tuple[str, frozenset[str], str] | None:
    selector = selector.strip().lower()
    if not selector or len(selector) > 100 or not _SIMPLE_SELECTOR.fullmatch(selector):
        return None
    tag = re.match(r"[a-z0-9*]*", selector).group(0)  # type: ignore[union-attr]
    classes: set[str] = set()
    ident = ""
    for part in _PART.findall(selector[len(tag) :]):
        if part[0] == ".":
            classes.add(part[1:])
        else:
            ident = part[1:]
    return ("" if tag == "*" else tag), frozenset(classes), ident


def _parse_css(css: str, limits: IntakeLimits, warn: Warn, location: str) -> list[_Rule]:
    """Linear scan: comments removed with `find`, then `selector { declarations }` pairs.
    At-rules are skipped to their matching brace and reported as unresolved."""
    pieces: list[str] = []
    pos = 0
    while True:
        start = css.find("/*", pos)
        if start == -1:
            pieces.append(css[pos:])
            break
        pieces.append(css[pos:start])
        end = css.find("*/", start + 2)
        if end == -1:
            break
        pos = end + 2
    css = "".join(pieces)
    rules: list[_Rule] = []
    pos = 0
    n = len(css)
    while pos < n and len(rules) < limits.max_css_rules:
        brace = css.find("{", pos)
        if brace == -1:
            break
        selector = css[pos:brace].strip()
        if selector.startswith("@"):
            depth = 1
            scan = brace + 1
            while scan < n and depth:
                ch = css[scan]
                depth += 1 if ch == "{" else (-1 if ch == "}" else 0)
                scan += 1
            warn("css_unresolved", location, "at-rule")
            pos = scan
            continue
        close = css.find("}", brace + 1)
        if close == -1:
            close = n
        decls = _decls(css[brace + 1 : close])
        for index, sel in enumerate(selector.split(",", 20)[:20]):
            parsed = _parse_selector(sel)
            if parsed is None:
                warn("css_unresolved", location, "selector")
                continue
            tag, classes, ident = parsed
            spec = (1 if ident else 0, len(classes), 1 if tag else 0)
            rules.append(_Rule(tag, classes, ident, spec, len(rules) + index, decls))
        pos = close + 1
    return rules


def _style_prose(css: str) -> str:
    """The places in a style sheet where prose can hide: comments and `content:` strings. The
    rule syntax itself is dropped, so an ordinary style block never becomes a hidden segment
    (S02 has no flags), while text smuggled into a comment or a `content` value still does.
    Two linear `find` scans."""
    found: list[str] = []
    pos = 0
    while True:
        start = css.find("/*", pos)
        if start == -1:
            break
        end = css.find("*/", start + 2)
        stop = len(css) if end == -1 else end
        found.append(css[start + 2 : stop])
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


# -- the parser ------------------------------------------------------------------------------


@dataclass
class _Frame:
    tag: str
    hidden: bool
    hid_key: int
    font_px: float
    fg: tuple[int, int, int] | None
    bg: tuple[int, int, int] | None


class _Collector(HTMLParser):
    """Pass 1: only the style sheets."""

    def __init__(self, limits: IntakeLimits, warn: Warn, location: str) -> None:
        super().__init__(convert_charrefs=True)
        self.limits = limits
        self.warn = warn
        self.location = location
        self.rules: list[_Rule] = []
        self._in_style = False
        self._media_ok = True
        self._buf: list[str] = []
        self._nodes = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._nodes += 1
        if self._nodes > self.limits.max_html_nodes:
            raise _Stop("html_nodes_exceeded")
        attr = {k: (v or "") for k, v in attrs}
        if tag == "style":
            self._in_style = True
            self._buf = []
            media = attr.get("media", "").strip().lower()
            self._media_ok = media in ("", "all", "screen")
            if not self._media_ok:
                self.warn("css_unresolved", self.location, "media")
        elif tag == "link" and "stylesheet" in attr.get("rel", "").lower():
            self.warn("css_unresolved", self.location, "external stylesheet")

    def handle_data(self, data: str) -> None:
        if self._in_style:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "style" and self._in_style:
            self._in_style = False
            if self._media_ok:
                self.rules.extend(
                    _parse_css("".join(self._buf), self.limits, self.warn, self.location)
                )


class _Extractor(HTMLParser):
    def __init__(
        self,
        limits: IntakeLimits,
        warn: Warn,
        location: str,
        rules: list[_Rule],
        md_mode: bool,
    ) -> None:
        super().__init__(convert_charrefs=True)
        self.limits = limits
        self.warn = warn
        self.location = location
        self.rules = rules
        self.md_mode = md_mode
        self.stack: list[_Frame] = [_Frame("#root", False, 0, 16.0, None, None)]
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

    def _computed(self, tag: str, attr: dict[str, str], parent: _Frame) -> _Frame:
        class_list = frozenset(attr.get("class", "")[:500].lower().split()[:30])
        ident = attr.get("id", "")[:100].lower()
        decls: dict[str, str] = {}
        matched = [
            r
            for r in self.rules
            if (not r.tag or r.tag == tag)
            and r.classes <= class_list
            and (not r.ident or r.ident == ident)
        ]
        matched.sort(key=lambda r: (r.specificity, r.order))
        for rule in matched:
            decls.update(rule.decls)
        if "style" in attr:
            decls.update(_decls(attr["style"][:4000]))

        font_px = parent.font_px
        if "font-size" in decls:
            value = _px(decls["font-size"], parent.font_px)
            if value is not None:
                font_px = value
        fg = parent.fg
        if "color" in decls:
            fg = _parse_colour(decls["color"]) or fg
        bg = parent.bg
        for key in ("background-color", "background"):
            if key in decls:
                value = _first_colour(decls[key])
                if value is not None:
                    bg = value

        hidden = parent.hidden
        hidden = hidden or "hidden" in attr or tag in _ALWAYS_HIDDEN
        hidden = hidden or decls.get("display", "") == "none"
        hidden = hidden or decls.get("visibility", "") in ("hidden", "collapse")
        hidden = hidden or self._opacity_zero(decls.get("opacity", ""))
        hidden = hidden or font_px <= FONT_HIDDEN_PX
        hidden = hidden or self._offscreen(decls, font_px) or self._zero_box(decls)
        if not hidden and fg is not None:
            background = bg if bg is not None else (255, 255, 255)
            distance = sum((a - b) ** 2 for a, b in zip(fg, background, strict=True))
            hidden = distance <= COLOUR_DISTANCE**2
        key = parent.hid_key
        if hidden and not parent.hidden:
            key = self._next_key
            self._next_key += 1
        return _Frame(tag, hidden, key, font_px, fg, bg)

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
        if decls.get("position", "") in ("absolute", "fixed"):
            for key in ("left", "right", "top"):
                value = _px(decls.get(key, ""), font_px) if key in decls else None
                if value is not None and value <= OFFSCREEN_PX:
                    return True
        for key in ("text-indent", "margin-left"):
            value = _px(decls.get(key, ""), font_px) if key in decls else None
            if value is not None and value <= OFFSCREEN_PX:
                return True
        clip = decls.get("clip", "").replace(" ", "")
        return clip in ("rect(0,0,0,0)", "rect(0px,0px,0px,0px)")

    @staticmethod
    def _zero_box(decls: dict[str, str]) -> bool:
        if decls.get("overflow", "") != "hidden" and decls.get("overflow-x", "") != "hidden":
            return False
        for key in ("width", "height", "max-width", "max-height"):
            value = decls.get(key)
            if value is not None and _px(value, 16.0) == 0.0:
                return True
        return False

    def _attrs_effects(self, tag: str, attr: dict[str, str], hidden_context: bool) -> None:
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
        if tag == "link" and "stylesheet" in attr.get("rel", "").lower():
            pass  # reported by the collector pass

    # -- parser events ---------------------------------------------------------------------

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._nodes += 1
        if self._nodes > self.limits.max_html_nodes:
            raise _Stop("html_nodes_exceeded")
        attr: dict[str, str] = {}
        for key, value in attrs[:60]:
            attr.setdefault(key, (value or "")[:4000])
        parent = self.stack[-1]
        self._attrs_effects(tag, attr, parent.hidden)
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
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                if tag in ("script", "style"):
                    self._flush_script(self.stack[index])
                del self.stack[index:]
                break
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
        self._add_hidden(data)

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
    rules: list[_Rule] = []
    if "<style" in text.lower() or "stylesheet" in text.lower():
        collector = _Collector(limits, warn, location)
        try:
            collector.feed(text)
            collector.close()
        except _Stop:
            pass
        except Exception:  # noqa: BLE001 (hostile input must never crash intake)
            warn("html_parse_failed", location, "css pass")
        rules = collector.rules
    extractor = _Extractor(limits, warn, location, rules, md_mode)
    try:
        extractor.feed(text)
        extractor.close()
    except _Stop as stop:
        warn(stop.code, location, "")
    except Exception:  # noqa: BLE001
        warn("html_parse_failed", location, "")
    return extractor.finish()
