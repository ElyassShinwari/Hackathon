# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The small CSS subset the HTML adapter evaluates (15 L-G10, L-G25; 04 TH-02).

Declarations are normalised the way a browser reads them: comments removed, escapes decoded,
case folded, `!important` in any case or spacing recorded, and an invalid value for a tracked
property dropped (so an earlier valid value stands). A value the adapter cannot evaluate
(`calc()`, `var()`, `env()`, an unknown colour name) is reported as `css_unresolved`, never
silently treated as "no hiding". Rules are indexed by tag, class and id so matching is linear
in the document (T-07). Every scan is a `find` loop or a fixed-shape pattern.
"""

from __future__ import annotations

import colorsys
import re
from collections.abc import Callable
from dataclasses import dataclass

__all__ = [
    "TRACKED",
    "TRANSPARENT",
    "Rule",
    "RuleIndex",
    "decls",
    "font_shorthand_size",
    "parse_colour",
    "parse_css",
    "px",
    "strip_comments",
]

#: Colour value meaning "fully transparent" (text in it cannot be seen).
TRANSPARENT = (-1, -1, -1)
Colour = tuple[int, int, int]
Unresolved = Callable[[str], None]

TRACKED = frozenset(
    {
        "display",
        "visibility",
        "opacity",
        "font-size",
        "font",
        "color",
        "background-color",
        "background",
        "position",
        "left",
        "right",
        "top",
        "text-indent",
        "margin-left",
        "clip",
        "overflow",
        "overflow-x",
        "overflow-y",
        "width",
        "height",
        "max-width",
        "max-height",
        "content-visibility",
        "transform",
        "-webkit-text-fill-color",
        "fill",
    }
)
_DISPLAY = frozenset(
    "none block inline inline-block flex inline-flex grid inline-grid table inline-table "
    "table-row table-cell table-row-group table-header-group table-footer-group table-column "
    "table-column-group table-caption list-item contents flow-root ruby ruby-text run-in".split()
)
_ENUMS = {
    "visibility": frozenset({"visible", "hidden", "collapse"}),
    "position": frozenset({"static", "relative", "absolute", "fixed", "sticky"}),
    "overflow": frozenset({"visible", "hidden", "clip", "scroll", "auto"}),
    "content-visibility": frozenset({"visible", "hidden", "auto"}),
}
_KEYWORDS = frozenset({"inherit", "initial", "unset", "revert", "revert-layer", "currentcolor"})
_DYNAMIC = ("calc(", "var(", "env(", "min(", "max(", "clamp(")

_NAMED_SRC = (
    "aliceblue:f0f8ff,antiquewhite:faebd7,aqua:00ffff,aquamarine:7fffd4,azure:f0ffff,"
    "beige:f5f5dc,bisque:ffe4c4,black:000000,blanchedalmond:ffebcd,blue:0000ff,"
    "blueviolet:8a2be2,brown:a52a2a,burlywood:deb887,cadetblue:5f9ea0,chartreuse:7fff00,"
    "chocolate:d2691e,coral:ff7f50,cornflowerblue:6495ed,cornsilk:fff8dc,crimson:dc143c,"
    "cyan:00ffff,darkblue:00008b,darkcyan:008b8b,darkgoldenrod:b8860b,darkgray:a9a9a9,"
    "darkgreen:006400,darkgrey:a9a9a9,darkkhaki:bdb76b,darkmagenta:8b008b,"
    "darkolivegreen:556b2f,darkorange:ff8c00,darkorchid:9932cc,darkred:8b0000,"
    "darksalmon:e9967a,darkseagreen:8fbc8f,darkslateblue:483d8b,darkslategray:2f4f4f,"
    "darkslategrey:2f4f4f,darkturquoise:00ced1,darkviolet:9400d3,deeppink:ff1493,"
    "deepskyblue:00bfff,dimgray:696969,dimgrey:696969,dodgerblue:1e90ff,firebrick:b22222,"
    "floralwhite:fffaf0,forestgreen:228b22,fuchsia:ff00ff,gainsboro:dcdcdc,ghostwhite:f8f8ff,"
    "gold:ffd700,goldenrod:daa520,gray:808080,green:008000,greenyellow:adff2f,grey:808080,"
    "honeydew:f0fff0,hotpink:ff69b4,indianred:cd5c5c,indigo:4b0082,ivory:fffff0,khaki:f0e68c,"
    "lavender:e6e6fa,lavenderblush:fff0f5,lawngreen:7cfc00,lemonchiffon:fffacd,"
    "lightblue:add8e6,lightcoral:f08080,lightcyan:e0ffff,lightgoldenrodyellow:fafad2,"
    "lightgray:d3d3d3,lightgreen:90ee90,lightgrey:d3d3d3,lightpink:ffb6c1,lightsalmon:ffa07a,"
    "lightseagreen:20b2aa,lightskyblue:87cefa,lightslategray:778899,lightslategrey:778899,"
    "lightsteelblue:b0c4de,lightyellow:ffffe0,lime:00ff00,limegreen:32cd32,linen:faf0e6,"
    "magenta:ff00ff,maroon:800000,mediumaquamarine:66cdaa,mediumblue:0000cd,"
    "mediumorchid:ba55d3,mediumpurple:9370db,mediumseagreen:3cb371,mediumslateblue:7b68ee,"
    "mediumspringgreen:00fa9a,mediumturquoise:48d1cc,mediumvioletred:c71585,"
    "midnightblue:191970,mintcream:f5fffa,mistyrose:ffe4e1,moccasin:ffe4b5,"
    "navajowhite:ffdead,navy:000080,oldlace:fdf5e6,olive:808000,olivedrab:6b8e23,"
    "orange:ffa500,orangered:ff4500,orchid:da70d6,palegoldenrod:eee8aa,palegreen:98fb98,"
    "paleturquoise:afeeee,palevioletred:db7093,papayawhip:ffefd5,peachpuff:ffdab9,peru:cd853f,"
    "pink:ffc0cb,plum:dda0dd,powderblue:b0e0e6,purple:800080,rebeccapurple:663399,red:ff0000,"
    "rosybrown:bc8f8f,royalblue:4169e1,saddlebrown:8b4513,salmon:fa8072,sandybrown:f4a460,"
    "seagreen:2e8b57,seashell:fff5ee,sienna:a0522d,silver:c0c0c0,skyblue:87ceeb,"
    "slateblue:6a5acd,slategray:708090,slategrey:708090,snow:fffafa,springgreen:00ff7f,"
    "steelblue:4682b4,tan:d2b48c,teal:008080,thistle:d8bfd8,tomato:ff6347,turquoise:40e0d0,"
    "violet:ee82ee,wheat:f5deb3,white:ffffff,whitesmoke:f5f5f5,yellow:ffff00,"
    "yellowgreen:9acd32"
)
_NAMED: dict[str, Colour] = {
    name: (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    for name, h in (item.split(":") for item in _NAMED_SRC.split(","))
}
_HEX = re.compile(r"#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})")
_LENGTH = re.compile(r"(-?[0-9]*\.?[0-9]+)(px|pt|pc|em|rem|ex|%|cm|mm|in)?")
_ESCAPE = re.compile(r"\\([0-9a-fA-F]{1,6})[ \t\n]?|\\(.)", re.S)


def strip_comments(text: str) -> str:
    """Remove `/* ... */` (an unterminated one runs to the end), with `find` only."""
    if "/*" not in text:
        return text
    pieces: list[str] = []
    pos = 0
    while True:
        start = text.find("/*", pos)
        if start == -1:
            pieces.append(text[pos:])
            break
        pieces.append(text[pos:start])
        end = text.find("*/", start + 2)
        if end == -1:
            break
        pos = end + 2
    return "".join(pieces)


def _unescape(text: str) -> str:
    if "\\" not in text:
        return text

    def repl(match: re.Match[str]) -> str:
        if match.group(1):
            code = int(match.group(1), 16)
            return chr(code) if 0 < code <= 0x10FFFF and not 0xD800 <= code <= 0xDFFF else "�"
        return match.group(2)

    return _ESCAPE.sub(repl, text)


def _channel(part: str) -> float | None:
    try:
        return float(part[:-1]) * 2.55 if part.endswith("%") else float(part)
    except ValueError:
        return None


def parse_colour(value: str) -> Colour | None:
    """An RGB triple, `TRANSPARENT`, or None when the value is not a colour we understand."""
    value = value.strip().lower()[:64]
    if value == "transparent":
        return TRANSPARENT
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
        return (r, g, b) if alpha else TRANSPARENT
    if value.endswith(")") and value.startswith(("rgb(", "rgba(", "hsl(", "hsla(")):
        inner = value[value.index("(") + 1 : -1].replace("/", " ").replace(",", " ")
        parts = inner.split()
        if len(parts) < 3:
            return None
        if len(parts) >= 4:
            try:
                alpha = float(parts[3][:-1]) / 100 if parts[3].endswith("%") else float(parts[3])
            except ValueError:
                alpha = 1.0
            if alpha <= 0:
                return TRANSPARENT
        if value.startswith("hsl"):
            try:
                hue = float(parts[0].removesuffix("deg")) / 360.0
                sat = float(parts[1].rstrip("%")) / 100.0
                light = float(parts[2].rstrip("%")) / 100.0
            except ValueError:
                return None
            r, g, b = colorsys.hls_to_rgb(hue % 1.0, min(max(light, 0), 1), min(max(sat, 0), 1))
            return (round(r * 255), round(g * 255), round(b * 255))
        channels = [_channel(p) for p in parts[:3]]
        if any(c is None for c in channels):
            return None
        return tuple(max(0, min(255, round(c))) for c in channels)  # type: ignore[return-value,arg-type]
    return None


def px(value: str, parent_px: float) -> float | None:
    """A length in pixels, or None when it cannot be evaluated."""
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


def font_shorthand_size(value: str, parent_px: float) -> float | None:
    """The size in a `font:` shorthand (`0/0 a`, `12px/1.5 serif`)."""
    for token in value.split()[:8]:
        size = px(token.split("/", 1)[0], parent_px)
        if size is not None:
            return size
    return None


def _valid(key: str, value: str, unresolved: Unresolved) -> bool:
    """False drops the declaration, as a browser does for an invalid value."""
    if value in _KEYWORDS:
        return False
    if any(d in value for d in _DYNAMIC):
        unresolved(f"{key} uses a computed value")
        return False
    if key == "display":
        return value in _DISPLAY or value.split(" ", 1)[0] in _DISPLAY
    if key in _ENUMS:
        return value in _ENUMS[key]
    if key == "opacity":
        try:
            float(value[:-1] if value.endswith("%") else value)
        except ValueError:
            return False
        return True
    if key in ("color", "-webkit-text-fill-color", "fill", "background-color"):
        if parse_colour(value) is None:
            if value not in ("none",):
                unresolved(f"{key} value not understood")
            return False
    return True


def decls(text: str, unresolved: Unresolved) -> tuple[dict[str, str], dict[str, str]]:
    """(normal, important) tracked declarations of a declaration block."""
    normal: dict[str, str] = {}
    important: dict[str, str] = {}
    parts = strip_comments(text).split(";", 400)
    if len(parts) > 400:
        unresolved("more than 400 declarations")
    for part in parts[:400]:
        key, sep, value = part.partition(":")
        if not sep:
            continue
        key = _unescape(key).strip().lower()[:40]
        if key not in TRACKED:
            continue
        value = _unescape(value).strip().lower()[:200]
        flag = False
        bang = value.find("!")
        if bang != -1:
            if value[bang + 1 :].replace(" ", "").replace("\t", "") != "important":
                continue
            flag = True
            value = value[:bang].strip()
        if not value or not _valid(key, value, unresolved):
            continue
        (important if flag else normal)[key] = value
    return normal, important


@dataclass(frozen=True)
class Rule:
    tag: str
    classes: frozenset[str]
    ident: str
    specificity: tuple[int, int, int]
    order: int
    normal: dict[str, str]
    important: dict[str, str]


_SIMPLE_SELECTOR = re.compile(r"[a-z0-9*]*(?:[.#][-_a-z0-9]+)*")
_PART = re.compile(r"[.#][-_a-z0-9]+")
_TAG_PART = re.compile(r"[a-z0-9*]*")


def _selector(selector: str) -> tuple[str, frozenset[str], str] | None:
    selector = selector.strip().lower()
    if not selector or len(selector) > 100 or not _SIMPLE_SELECTOR.fullmatch(selector):
        return None
    tag = _TAG_PART.match(selector).group(0)  # type: ignore[union-attr]
    classes: set[str] = set()
    ident = ""
    for part in _PART.findall(selector[len(tag) :]):
        if part[0] == ".":
            classes.add(part[1:])
        else:
            ident = part[1:]
    return ("" if tag == "*" else tag), frozenset(classes), ident


def parse_css(css: str, max_rules: int, unresolved: Unresolved) -> list[Rule]:
    """`selector { declarations }` pairs; at-rules are skipped to their matching brace and
    reported as unresolved. Linear."""
    css = strip_comments(css)
    rules: list[Rule] = []
    pos = 0
    n = len(css)
    while pos < n:
        if len(rules) >= max_rules:
            unresolved("rule cap reached")
            break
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
            unresolved("at-rule")
            pos = scan
            continue
        close = css.find("}", brace + 1)
        if close == -1:
            close = n
        normal, important = decls(css[brace + 1 : close], unresolved)
        for sel in selector.split(",", 20)[:20]:
            parsed = _selector(sel)
            if parsed is None:
                unresolved("selector")
                continue
            tag, classes, ident = parsed
            spec = (1 if ident else 0, len(classes), 1 if tag else 0)
            rules.append(Rule(tag, classes, ident, spec, len(rules), normal, important))
        pos = close + 1
    return rules


class RuleIndex:
    """Rules indexed by id, first class, tag, or universal; merged results are cached per
    (tag, classes, id), so the cost is per distinct element shape, not per node."""

    MAX_WORK = 1_000_000

    def __init__(self, rules: list[Rule]) -> None:
        self.by_id: dict[str, list[Rule]] = {}
        self.by_class: dict[str, list[Rule]] = {}
        self.by_tag: dict[str, list[Rule]] = {}
        self.universal: list[Rule] = []
        for rule in rules:
            if rule.ident:
                self.by_id.setdefault(rule.ident, []).append(rule)
            elif rule.classes:
                self.by_class.setdefault(min(rule.classes), []).append(rule)
            elif rule.tag:
                self.by_tag.setdefault(rule.tag, []).append(rule)
            else:
                self.universal.append(rule)
        self._cache: dict[
            tuple[str, tuple[str, ...], str], tuple[dict[str, str], dict[str, str]]
        ] = {}
        self.work = 0
        self.exhausted = False

    def merged(
        self, tag: str, classes: frozenset[str], ident: str
    ) -> tuple[dict[str, str], dict[str, str]]:
        key = (tag, tuple(sorted(classes)), ident)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        if self.exhausted:
            return {}, {}
        candidates = list(self.universal) + self.by_tag.get(tag, [])
        if ident:
            candidates += self.by_id.get(ident, [])
        for cls in classes:
            candidates += self.by_class.get(cls, [])
        self.work += len(candidates) + 1
        if self.work > self.MAX_WORK:
            self.exhausted = True
            return {}, {}
        matched = [
            r
            for r in candidates
            if (not r.tag or r.tag == tag)
            and r.classes <= classes
            and (not r.ident or r.ident == ident)
        ]
        matched.sort(key=lambda r: (r.specificity, r.order))
        normal: dict[str, str] = {}
        important: dict[str, str] = {}
        for rule in matched:
            normal.update(rule.normal)
            important.update(rule.important)
        self._cache[key] = (normal, important)
        return normal, important
