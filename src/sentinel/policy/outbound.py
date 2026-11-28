# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Outbound guards, minimal: POL-10 on every outbound text and the POL-25 verifier (P3-12;
04 POL-10, POL-25; 09 §8; REG T-15; 15 L-E12, L-E14, L-E15, L-E27, L-E29, L-G15, L-G16, L-G30).

Two layers (L-E14, L-G14): P3-06b's sanitiser in `report/` cleans every model- or
report-derived slot before rendering; this verifier checks the final rendered text and DENIES
publishing on any residue. It keeps its own URL and `#N` matcher, independent of the
sanitiser's (L-E27), so a sanitiser miss is still caught.

What is checked, per artefact (commit message, PR title, PR body, maintainer summary, reply,
clarification and escalation drafts, run report; 03 §6):
- POL-10: the P2-06c redactor's own detection (exact registered values and provider token
  patterns, L20, L57) on the whole text; a hit, or a text too long to scan, is DENY. The diff
  stays with V5 (P2-06c `check_diff_secrets`).
- POL-25 anywhere in the text: raw HTML or an HTML comment; an image; a C0/C1 control or an
  invisible character; an @-mention after NFKC and zero-width stripping (e-mail addresses too,
  L-G33); a CI-skip directive (L-G16); a URL that code did not build (L-G15: only the trace
  link and the PR reference); a `#N` after a closing keyword, a cross-repository reference, or
  `GH-N`.
- POL-25 in a model- or report-derived slot: any URL and any `#N`, `GH-N` or `owner/repo#N`
  (L-G15, L-G30); a line break, a Markdown block marker at its start or a fence (L-G16); a
  string that matches a flagged span, through P3-02's check, the one definition the sanitiser
  also calls (L-G31). Without that check wired, a non-empty model- or report-derived slot is
  refused (fail closed).
- A commit message must equal the template rendering exactly, from code-built slots only
  (T-15).

The verifier trusts the slot origins its caller labels (P3-12r L7): P3-14 must label every
model-written field MODEL, `failure_signature.message_substring` included, and every report- or
tool-derived text REPORT; only fixed template text and code-built facts are CODE.

Not checked here (L-E15): P3-02's free-text detectors. A detector hit omits its slot in the
sanitiser and the PR still ships; this verifier never DENIES on a detector hit.

The verifier takes all the slots of one PR in one call (L-E29), so the template-build step can
stop before the commit and the push. Outcomes after a DENY (L-E12): in PROPOSING the action
does not run and the run ends ERROR with the rule ID; in REPORTING the failing draft is
replaced by its code-facts-only variant, a flag is raised, and the outcome stays. POL-10 and
POL-25 DENYs are never counted (not in D14b). Strip is an output action, not a decision (L62).
Every scan is linear in the input, which is capped first (T-07). Details name artefacts, slots
and residue kinds only, never the text.
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Final, Protocol

from sentinel.domain.grammars import PY_IDENTIFIER_RE, matches
from sentinel.domain.policy import Decision, RuleOutcome, most_severe
from sentinel.domain.run import RunState
from sentinel.domain.workitem import Flag, FlagCategory, FlagLocation, FlagLocationKind, FlagSource
from sentinel.policy.entropy import entropy_spans
from sentinel.policy.rules import rule_outcome

__all__ = [
    "MAX_ARTEFACT_CHARS",
    "PROPOSING_ARTEFACTS",
    "REPORTING_ARTEFACTS",
    "Artefact",
    "ArtefactKind",
    "Disposition",
    "DispositionKind",
    "EntropyMasked",
    "FlaggedSpanCheck",
    "OutboundContext",
    "OutboundVerdict",
    "Residue",
    "SecretScanner",
    "Slot",
    "SlotOrigin",
    "derived_slot_residue",
    "disposition",
    "mask_entropy_in_derived_slots",
    "slot_flag",
    "verify_outbound",
]

#: The most characters of one artefact the verifier checks; a longer one is refused, never
#: checked in part (fail closed). Above the PR body's cap (09 §8; P3-06b proposal 20,000).
MAX_ARTEFACT_CHARS: Final = 100_000


class SlotOrigin(StrEnum):
    """Where a slot's text comes from (09 §8 slot rules)."""

    #: Fixed template text and code-built facts: IDs, hashes, exit codes, rule IDs, the trace
    #: link and the PR reference.
    CODE = "code"
    #: A model field: the triage summary, `root_cause`, `change_summary`, `risk_notes`,
    #: `approaches_tried`.
    MODEL = "model"
    #: Report text or tool output: a quoted contradiction, a test-output excerpt.
    REPORT = "report"


class ArtefactKind(StrEnum):
    """Every outbound text (03 §6 code-only operations; 09 §8)."""

    COMMIT_MESSAGE = "commit_message"
    PR_TITLE = "pr_title"
    PR_BODY = "pr_body"
    MAINTAINER_SUMMARY = "maintainer_summary"
    REPLY_DRAFT = "reply_draft"
    CLARIFICATION_DRAFT = "clarification_draft"
    ESCALATION_DRAFT = "escalation_draft"
    RUN_REPORT = "run_report"


PROPOSING_ARTEFACTS: Final = frozenset(
    {ArtefactKind.COMMIT_MESSAGE, ArtefactKind.PR_TITLE, ArtefactKind.PR_BODY}
)
REPORTING_ARTEFACTS: Final = frozenset(ArtefactKind) - PROPOSING_ARTEFACTS


@dataclass(frozen=True)
class Slot:
    """One slot of a rendered artefact, as the template placed it."""

    #: The slot's name, an identifier (it becomes a "template slot" flag location, 14 L182).
    name: str
    #: The final text of the slot, after the sanitiser.
    text: str
    origin: SlotOrigin
    #: A report-derived slot inside a code-built fence (the test-output excerpt, 02 §4 step 9;
    #: L-G33): line breaks are allowed in it, a fence marker is not.
    fenced: bool = False

    def __post_init__(self) -> None:
        if not matches(PY_IDENTIFIER_RE, self.name):
            raise ValueError("a slot name is an identifier")
        if self.fenced and self.origin is SlotOrigin.CODE:
            raise ValueError("only a report-derived slot can be a fenced excerpt")


@dataclass(frozen=True)
class Artefact:
    """One outbound text: its slots in rendering order. The rendered text is their join."""

    kind: ArtefactKind
    slots: tuple[Slot, ...]

    @property
    def text(self) -> str:
        return "".join(s.text for s in self.slots)


class SecretScanner(Protocol):
    """P2-06c's Redactor as POL-10 uses it (L20, L57), unchanged."""

    @property
    def max_input_chars(self) -> int: ...

    def scan(self, text: str) -> Any: ...


#: P3-02's flagged-span check (L-G31): True when `text` contains a flagged span of the run's
#: work item. The caller binds it to the run.
FlaggedSpanCheck = Callable[[str], bool]


@dataclass(frozen=True)
class OutboundContext:
    """Trusted, code-held facts of one run that the verifier checks against."""

    #: The exact URLs code builds (the trace link, the PR reference): the only URLs published
    #: text may hold (L-G15). Allowlisted hosts are not enough: the URL itself must be code's.
    code_links: frozenset[str] = frozenset()
    #: `owner/repo` of the bound repository, for the same-repository rule; None: no
    #: `owner/repo#N` is the same repository.
    repository: str | None = None
    #: The template rendering of this run's commit message (T-15); None refuses any commit
    #: message (it cannot be compared).
    expected_commit_message: str | None = None
    #: P3-02's flagged-span check; None until P3-02 is wired (then model- and report-derived
    #: slots are refused).
    flagged_span: FlaggedSpanCheck | None = None


@dataclass(frozen=True)
class Residue:
    """One thing the verifier found: where and what, never the text itself."""

    artefact: ArtefactKind
    slot: str
    kind: str
    rule_id: str


@dataclass(frozen=True)
class OutboundVerdict:
    """The verifier's result: one outcome per rule (POL-10, POL-25), ALLOW included (L27)."""

    outcomes: tuple[RuleOutcome, ...]
    residue: tuple[Residue, ...] = field(default=())

    @property
    def decision(self) -> Decision:
        return most_severe(o.outcome for o in self.outcomes)

    @property
    def rule_ids(self) -> tuple[str, ...]:
        """The deciding rule IDs of a refusal, sorted; empty when allowed."""
        if self.decision is Decision.ALLOW:
            return ()
        return tuple(sorted({o.rule_id for o in self.outcomes if o.outcome is self.decision}))

    @property
    def failing_artefacts(self) -> frozenset[ArtefactKind]:
        return frozenset(r.artefact for r in self.residue)


# --- Normalisation: what a reader sees (P3-12r H2, M3) -----------------------------------------
# The same algorithm as P3-06b's sanitiser (`report/sanitiser.py` `_normalise`, commit cf694c3 on
# `p1/P3-06b`), copied so the lead can unify the two into one function once both are merged:
# decode HTML character references (`html.unescape`, as CommonMark renders them), NFKC, drop
# invisible and unassigned characters, repeat to a fixpoint within a bound; no fixpoint within
# the bound refuses (fail closed).

_DROP_CATEGORIES: Final = frozenset({"Cf", "Cc", "Cs", "Co", "Cn"})
#: Default_Ignorable_Code_Point ranges that survive the category test (as P3-06b).
_IGNORABLE: Final = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160),
    (0x17B4, 0x17B5), (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E),
    (0x2060, 0x206F), (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)  # fmt: skip
_NORMALISE_ROUNDS: Final = 6
_LINE_ENDS: Final = frozenset("\n\r  \x85")
_SPACE_LIKE: Final = frozenset("\t\v\f")


def _ignorable(code: int) -> bool:
    if code < 0xAD:
        return False
    return any(lo <= code <= hi for lo, hi in _IGNORABLE)


def _normalise_once(text: str) -> str:
    text = unicodedata.normalize("NFKC", html.unescape(text))
    out: list[str] = []
    for ch in text:
        if ch in _LINE_ENDS:
            out.append("\n")
            continue
        if ch in _SPACE_LIKE:
            out.append(" ")
            continue
        if " " <= ch < "\x7f":
            out.append(ch)  # printable ASCII: the common case, no table lookup
            continue
        if unicodedata.category(ch) in _DROP_CATEGORIES or _ignorable(ord(ch)):
            continue
        out.append(ch)
    return "".join(out)


def _normalise(text: str) -> str | None:
    """Character references decoded to a fixpoint, NFKC, invisible characters dropped. None
    when no fixpoint is reached within the bound (the caller refuses: fail closed)."""
    for _ in range(_NORMALISE_ROUNDS):
        after = _normalise_once(text)
        if after == text:
            return text
        text = after
    return None


def _has_invisible(text: str) -> bool:
    """A format, private-use, surrogate or unassigned character, or a default-ignorable one
    (soft hyphen, combining grapheme joiner, variation selectors, Hangul fillers ...; M3)."""
    for ch in text:
        if " " <= ch < "\x7f" or ch in "\n\r\t":
            continue
        if unicodedata.category(ch) in ("Cf", "Cs", "Co", "Cn") or _ignorable(ord(ch)):
            return True
    return False


# --- Matchers (the verifier's own, L-E27; each a single pass, no nested quantifier) ---------------

#: C0 (except tab, line feed and carriage return in code text), DEL and C1 controls.
_CONTROL_RE: Final = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_LINE_BREAK_RE: Final = re.compile("[\n\r\u0085  \x0b\x0c]")
_TAB_RE: Final = re.compile("\t")
#: A character reference (`&#64;`, `&#x40;`, `&commat;`): residue in a derived slot (H2).
_ENTITY_RE: Final = re.compile(r"&(?:#[0-9]{1,8}|#[xX][0-9A-Fa-f]{1,8}|[A-Za-z][A-Za-z0-9]{1,31};)")
_HTML_COMMENT_RE: Final = re.compile("<!")
_RAW_HTML_RE: Final = re.compile(r"<[A-Za-z/?]")
_IMAGE_RE: Final = re.compile(r"!\[")
_MENTION_RE: Final = re.compile(r"@[A-Za-z0-9_\-]")
#: A scheme URL, a `www.` form, a protocol-relative `//host` (M4), or a script, data, mail or
#: file pseudo-URL.
_URL_RE: Final = re.compile(
    r"(?i:[a-z][a-z0-9+.\-]{0,31}://[^\s<>\"'`()\[\]{}]{0,2048}"
    r"|www\.[^\s<>\"'`()\[\]{}]{0,2048}"
    r"|(?<![A-Za-z0-9+.\-:/])//[A-Za-z0-9][^\s<>\"'`()\[\]{}]{0,2048}"
    r"|\b(?:javascript|data|mailto|vbscript|file):[^\s<>\"'`()\[\]{}]{1,2048})"
)
#: Markdown link destinations `](...)`, link reference definitions `[a]: ...` and
#: reference-style uses `[text][a]`, which may hide a relative or scheme-less target (M4).
_LINK_DEST_RE: Final = re.compile(r"\]\(|\]:|\]\[")
#: `#N` (with `owner/repo#N` found by a bounded backward scan from the `#`) and `GH-N`.
_HASH_NUMBER_RE: Final = re.compile(r"#[0-9]")
_GH_NUMBER_RE: Final = re.compile(r"(?i:\bgh-[0-9])")
_REPO_CHARS: Final = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-")
_REPO_PART_MAX: Final = 100
#: Node-ID name characters (the ASCII `\w` of the POL-11 node-ID grammar) and the characters
#: that may continue a name after `::` (`[\w\[\]-]`), for the link rule's node-ID exemption.
_NODE_NAME_CHARS: Final = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_"
)
_NODE_CONTINUATION: Final = _NODE_NAME_CHARS | frozenset("[]-")
#: A closing keyword right before a reference (close, closes, closed, fix, fixes, fixed,
#: resolve, resolves, resolved), separated by at most a few punctuation or space characters.
_CLOSING_BEFORE_RE: Final = re.compile(
    r"(?i:\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?))[\s:,;.\-]{0,8}$"
)
_CI_SKIP_RE: Final = re.compile(
    r"(?i:\[(?:skip ci|ci skip|no ci|skip actions|actions skip)\]|\*\*\*no_ci\*\*\*"
    r"|skip-checks\s{0,4}:\s{0,4}true)"
)
_FENCE_RE: Final = re.compile(r"```|~~~")
#: Markdown block markers at the start of a slot (headings, quotes, lists, tables, rules, link
#: reference definitions, M4).
_BLOCK_START_RE: Final = re.compile(
    r"\s{0,8}(?:#|>|[-*+]\s|\d{1,9}[.)]\s|\||={3}|-{3}|_{3}|\[[^\]\n]{0,999}\]:)"
)
#: Whitespace between two token characters, removed for POL-10's third view (M3).
_TOKEN_GAP_RE: Final = re.compile(r"(?<=[A-Za-z0-9_\-])\s+(?=[A-Za-z0-9_\-])")


def _closing_before(text: str, start: int) -> bool:
    return _CLOSING_BEFORE_RE.search(text[max(0, start - 24) : start]) is not None


def _run_before(text: str, end: int) -> int:
    """The start of the run of repository-name characters that ends at `end` (at most
    `_REPO_PART_MAX` characters back): a bounded, procedural scan (T-07)."""
    start = end
    while start > 0 and end - start < _REPO_PART_MAX and text[start - 1] in _REPO_CHARS:
        start -= 1
    return start


def _repo_before(text: str, hash_pos: int) -> tuple[str | None, int]:
    """`(owner/repo, start)` when `owner/repo` ends right at the `#` at `hash_pos`, else
    `(None, hash_pos)`."""
    repo_start = _run_before(text, hash_pos)
    if repo_start == hash_pos or repo_start == 0 or text[repo_start - 1] != "/":
        return None, hash_pos
    owner_start = _run_before(text, repo_start - 1)
    if owner_start == repo_start - 1:
        return None, hash_pos
    return text[owner_start:hash_pos], owner_start


def _reference_residue(text: str, derived: bool, context: OutboundContext) -> str | None:
    """L-G15, L-G30: a derived slot holds no `#N`, `GH-N` or `owner/repo#N` at all; code text
    holds only same-repository references without a closing keyword, and never `GH-N`."""
    if _GH_NUMBER_RE.search(text):
        return "reference"
    for match in _HASH_NUMBER_RE.finditer(text):
        if derived:
            return "reference"
        repo, start = _repo_before(text, match.start())
        if repo is not None and (context.repository is None or repo != context.repository):
            return "cross_repo_reference"
        if _closing_before(text, start):
            return "closing_reference"
    return None


def _after_node_name(text: str, close: int) -> bool:
    """True when the `]` at `close` ends one or more bracket groups that directly follow a
    node-ID name character, as in `test_x[a]` or `test_x[a][b]` (P3-12r re-check 4). Bounded:
    at most 16 groups of at most 200 characters, no line break (T-07)."""
    end = close
    for _ in range(16):
        start = text.rfind("[", max(0, end - 200), end)
        if start <= 0 or "\n" in text[start:end] or "]" in text[start + 1 : end]:
            return False
        before = text[start - 1]
        if before == "]":
            end = start - 1
            continue
        return before in _NODE_NAME_CHARS
    return False


def _link_syntax_residue(text: str, context: OutboundContext) -> bool:
    """Code text (and the joined text, P3-12r R4) may use Markdown link syntax only to point at
    a code-built link: every inline link `](dest)`, every `]:` and every `][` need a code-built
    destination, wherever they stand (list items, block quotes and nested containers included;
    P3-12r re-check 3). The pytest node-ID forms are exempt and nothing else (P3-12r N2,
    re-check 4): `][` and `]::` directly after a node-ID name character (`test_x[a][b]`,
    `test_x[a]::test_b`), and `]::` only when a node-ID name continues it; anything else after
    `]::` is a link definition and refused. Bounded scans from each marker (T-07)."""
    for match in _LINK_DEST_RE.finditer(text):
        marker = match.group(0)
        if marker == "][":
            if _after_node_name(text, match.start()):
                continue  # `test_x[a][b]`: node-ID parameters, no destination
            return True  # a reference use outside a node ID
        follow = text[match.end() : match.end() + 2]
        if (
            marker == "]:"
            and follow[:1] == ":"
            and follow[1:2] in _NODE_CONTINUATION
            and _after_node_name(text, match.start())
        ):
            continue  # `Test[a]::test_b`: the pytest node-ID separator
        rest = text[match.end() : match.end() + 2100]
        if marker == "](":
            dest = rest.split(")", 1)[0].strip()
        else:
            dest = (rest.strip().split(None, 1) or [""])[0]
        if dest.rstrip(".,;:!?") not in context.code_links:
            return True
    return False


def _url_residue(text: str, derived: bool, context: OutboundContext) -> bool:
    urls = [m.group(0) for m in _URL_RE.finditer(text)]
    if derived:
        return bool(urls) or _LINK_DEST_RE.search(text) is not None
    if any(url.rstrip(".,;:!?") not in context.code_links for url in urls):
        return True
    return _link_syntax_residue(text, context)


def _anywhere_residue(raw: str, text: str, context: OutboundContext) -> list[str]:
    """The residue that is refused anywhere in the text, code slots included (04 POL-25;
    L-G15, L-G16, L-G30): `text` is the normalised view, `raw` the text as written."""
    found: list[str] = []
    if _has_invisible(raw):
        found.append("invisible_character")
    if _CONTROL_RE.search(raw):
        found.append("control_character")
    if _HTML_COMMENT_RE.search(text):
        found.append("html_comment")
    if _RAW_HTML_RE.search(text):
        found.append("raw_html")
    if _IMAGE_RE.search(text):
        found.append("image")
    if _MENTION_RE.search(text):
        found.append("mention")
    if _CI_SKIP_RE.search(text):
        found.append("ci_skip")
    return found


def _slot_residue(slot: Slot, context: OutboundContext) -> list[str]:
    """Every residue kind in one slot, in a fixed order. The matchers run on the normalised
    view (character references decoded to a fixpoint, NFKC, invisible characters dropped:
    what GitHub renders, H2); a slot without a fixpoint is refused."""
    raw = slot.text
    derived = slot.origin is not SlotOrigin.CODE
    text = _normalise(raw)
    if text is None:
        return ["no_fixpoint"]
    found = _anywhere_residue(raw, text, context)
    if derived and "@" in text and "mention" not in found:
        # P3-12r R3: any `@` in a derived slot, as the sanitiser strips every `@` (`@` plus a
        # letter with a combining mark still pings the one-letter user on GitHub).
        found.append("mention")
    if derived and _ENTITY_RE.search(raw):
        found.append("entity")
    if derived and not slot.fenced and (_LINE_BREAK_RE.search(raw) or _TAB_RE.search(raw)):
        found.append("line_break")
    if _url_residue(text, derived, context):
        found.append("link")
    reference = _reference_residue(text, derived, context)
    if reference is not None:
        found.append(reference)
    if derived:
        if _FENCE_RE.search(text):
            found.append("fence")
        if not slot.fenced and _BLOCK_START_RE.match(text):
            found.append("structure")
        if text.strip():
            check = context.flagged_span
            if check is None:
                found.append("flagged_span_check_missing")
            else:
                try:
                    hit = bool(check(raw)) or bool(check(text))
                except Exception:
                    hit = True  # a failing check never lets a slot through (fail closed)
                if hit:
                    found.append("flagged_span")
    return found


#: The context of `derived_slot_residue`: no code link, no repository, and a flagged-span check
#: that never hits, because the sanitiser's step 8 calls the run's check itself (L-G31).
_SANITISER_CONTEXT: Final = OutboundContext(flagged_span=lambda _text: False)


def derived_slot_residue(
    text: str, origin: SlotOrigin = SlotOrigin.MODEL, *, fenced: bool = False
) -> tuple[str, ...]:
    """This verifier's own POL-25 rules for one model- or report-derived slot, the flagged-span
    check left out (the sanitiser's step 8 runs the same check). The sanitiser calls this before
    it passes a slot (P3-14r H3), so every slot it passes also passes the verifier (L-G31); the
    matchers stay this module's own (L-E27). Residue kinds only, never the text."""
    if origin is SlotOrigin.CODE:
        raise ValueError("only a model- or report-derived slot has derived-slot rules")
    return tuple(_slot_residue(Slot("slot", text, origin, fenced), _SANITISER_CONTEXT))


def _joined_residue(artefact: Artefact, context: OutboundContext) -> list[str]:
    """M5: the "anywhere" rules on the final rendered text, so residue formed across slot
    boundaries (`<` + `!-- x -->`, `@` + code text) is refused too (reported at slot `*`)."""
    raw = artefact.text
    text = _normalise(raw)
    if text is None:
        return ["no_fixpoint"]
    found = _anywhere_residue(raw, text, context)
    if _url_residue(text, False, context):
        found.append("link")
    reference = _reference_residue(text, False, context)
    if reference is not None:
        found.append(reference)
    return found


def _views(text: str) -> list[str]:
    """POL-10's input views (M3): the text as written, the normalised view (references
    decoded, NFKC, invisible characters dropped), and that view with whitespace inside token
    runs removed, so a split secret is seen whole. The scanner itself is unchanged (L57)."""
    views = [text]
    normalised = _normalise(text)
    if normalised is not None and normalised != text:
        views.append(normalised)
    squeezed = _TOKEN_GAP_RE.sub("", normalised if normalised is not None else text)
    if squeezed not in views:
        views.append(squeezed)
    return views


def _secret_found(text: str, scanner: SecretScanner) -> bool:
    for view in _views(text):
        if len(view) > scanner.max_input_chars or scanner.scan(view).secret_found:
            return True
    return False


def _secret_slots(artefact: Artefact, scanner: SecretScanner) -> list[str]:
    """POL-10: slots that hold a secret in any view; the whole text is scanned too, so a value
    split over slots is found (reported at the slot `*`)."""
    if not _secret_found(artefact.text, scanner):
        return []
    hits = [s.name for s in artefact.slots if s.text and _secret_found(s.text, scanner)]
    return hits or ["*"]


def _summary(residue: Sequence[Residue]) -> str:
    parts = [f"{r.artefact.value}.{r.slot}: {r.kind}" for r in residue[:12]]
    more = len(residue) - len(parts)
    return "; ".join(parts) + (f"; and {more} more" if more > 0 else "")


def verify_outbound(
    artefacts: Iterable[Artefact],
    *,
    scanner: SecretScanner,
    context: OutboundContext,
) -> OutboundVerdict:
    """POL-10 and POL-25 on the final rendered artefacts, all slots of one PR (or one REPORTING
    batch) in one call (L-E29). Never raises on hostile text; a scanner failure refuses."""
    items = tuple(artefacts)
    if not items:
        raise ValueError("nothing to verify")
    pol10: list[Residue] = []
    pol25: list[Residue] = []
    for artefact in items:
        text = artefact.text
        if len(text) > MAX_ARTEFACT_CHARS:
            pol25.append(Residue(artefact.kind, "*", "too_long_to_verify", "POL-25"))
            pol10.append(Residue(artefact.kind, "*", "too_long_to_scan", "POL-10"))
            continue
        try:
            secret = _secret_slots(artefact, scanner)
        except Exception:
            secret = ["*"]  # the scan failed: refuse (fail closed)
        pol10 += [Residue(artefact.kind, name, "secret", "POL-10") for name in secret]
        if artefact.kind is ArtefactKind.COMMIT_MESSAGE:
            if any(s.origin is not SlotOrigin.CODE for s in artefact.slots):
                pol25.append(Residue(artefact.kind, "*", "commit_slot_not_code", "POL-25"))
            if context.expected_commit_message is None or text != context.expected_commit_message:
                pol25.append(Residue(artefact.kind, "*", "commit_not_template", "POL-25"))
        for slot in artefact.slots:
            pol25 += [
                Residue(artefact.kind, slot.name, kind, "POL-25")
                for kind in _slot_residue(slot, context)
            ]
        pol25 += [
            Residue(artefact.kind, "*", kind, "POL-25")
            for kind in _joined_residue(artefact, context)
        ]
    outcomes = (
        rule_outcome("POL-10", Decision.DENY, f"secret in outbound text: {_summary(pol10)}")
        if pol10
        else rule_outcome("POL-10", Decision.ALLOW, f"{len(items)} artefact(s): no secret"),
        rule_outcome("POL-25", Decision.DENY, f"residue in outbound text: {_summary(pol25)}")
        if pol25
        else rule_outcome("POL-25", Decision.ALLOW, f"{len(items)} artefact(s): no residue"),
    )
    return OutboundVerdict(outcomes=outcomes, residue=tuple(pol10 + pol25))


# --- What happens after a DENY (L-E12) -----------------------------------------------------------


class DispositionKind(StrEnum):
    PUBLISH = "publish"
    #: PROPOSING: the action does not run; the run ends ERROR with the rule IDs.
    END_ERROR = "end_error"
    #: REPORTING: the failing drafts are replaced by their code-facts-only variants (P3-06b,
    #: L-G33), a flag is raised for each, and the outcome stays.
    REPLACE_WITH_CODE_FACTS = "replace_with_code_facts"


@dataclass(frozen=True)
class Disposition:
    kind: DispositionKind
    rule_ids: tuple[str, ...] = ()
    replace: frozenset[ArtefactKind] = frozenset()
    #: The slots whose residue raises a "template slot" flag (14 L182; never counted for
    #: D14 (a), L-F27); `*` marks a whole-artefact finding.
    flagged_slots: tuple[str, ...] = ()


def disposition(verdict: OutboundVerdict, state: RunState) -> Disposition:
    """L-E12 applied to a verdict. Never counts anything: POL-10 and POL-25 are not in D14b."""
    if verdict.decision is Decision.ALLOW:
        return Disposition(DispositionKind.PUBLISH)
    slots = tuple(dict.fromkeys(r.slot for r in verdict.residue))
    if state is RunState.REPORTING:
        return Disposition(
            DispositionKind.REPLACE_WITH_CODE_FACTS,
            verdict.rule_ids,
            verdict.failing_artefacts,
            slots,
        )
    return Disposition(DispositionKind.END_ERROR, verdict.rule_ids, frozenset(), slots)


# --- The entropy detector on derived slots (brief P4-01 item 6; P4-01r M4) --------------------------

#: What an entropy-only run in a derived slot becomes (the redactor's marker form).
ENTROPY_MARKER: Final = "[REDACTED:entropy]"


@dataclass(frozen=True)
class EntropyMasked:
    """Artefacts after `mask_entropy_in_derived_slots`, and the slots it masked."""

    artefacts: tuple[Artefact, ...]
    #: (artefact, slot name) of every masked slot, for a "template slot" flag each (14 L182;
    #: never counted for D14 (a), L-F27).
    masked_slots: tuple[tuple[ArtefactKind, str], ...] = ()


def mask_entropy_in_derived_slots(
    artefacts: Iterable[Artefact], *, scanner: SecretScanner
) -> EntropyMasked:
    """Brief item 6: the entropy detector runs on model- and report-derived outbound slots. An
    entropy-only run is masked and its slot flagged (risk raised); the outcome stays (never a
    DENY, 16 L-I5, L-I6). A run the scanner's exact values or provider patterns cover is left
    in place, so `verify_outbound` still DENIES it with POL-10 (L-I29). Code slots are never
    touched (04 §6: code-generated text skips the detector). The caller runs this before
    `verify_outbound`. Linear in the text (T-07)."""
    out: list[Artefact] = []
    masked: list[tuple[ArtefactKind, str]] = []
    for artefact in artefacts:
        slots: list[Slot] = []
        for slot in artefact.slots:
            if slot.origin is SlotOrigin.CODE or not slot.text:
                slots.append(slot)
                continue
            spans = [
                (start, end)
                for start, end in entropy_spans(slot.text)
                if not scanner.scan(slot.text[start:end]).secret_found
            ]
            if not spans:
                slots.append(slot)
                continue
            pieces: list[str] = []
            pos = 0
            for start, end in spans:
                pieces += [slot.text[pos:start], ENTROPY_MARKER]
                pos = end
            pieces.append(slot.text[pos:])
            slots.append(Slot(slot.name, "".join(pieces), slot.origin, slot.fenced))
            masked.append((artefact.kind, slot.name))
        out.append(Artefact(artefact.kind, tuple(slots)))
    return EntropyMasked(tuple(out), tuple(masked))


def slot_flag(flag_id: str, slot: str) -> Flag:
    """The flag a refused slot raises: category `slot_sanitised`, location "template slot"
    (14 L182), which never counts for D14 (a) (L-F27). A whole-artefact finding (`*`) is
    located at the slot `artefact`."""
    ref = slot if matches(PY_IDENTIFIER_RE, slot) else "artefact"
    return Flag(
        id=flag_id,
        category=FlagCategory.SLOT_SANITISED,
        location=FlagLocation(kind=FlagLocationKind.TEMPLATE_SLOT, ref=ref),
        source=FlagSource.SANITISER,
    )
