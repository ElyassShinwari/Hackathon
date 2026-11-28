# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Data for the L3 injection-signal detectors (P3-02; 04 §5 L3; 09 §2, §4; 15 L-E2, L-E26, L-G9).

Everything here is data: the exact invisible-character strip and keep sets, the script and
emoji ranges the keep rules need, a small confusables table, and the phrase patterns of each
detector family. `policy/detectors.py` holds the code that applies them.

Pattern rules (REG T-07; 13 §2 L20; brief P3-02 item 4 "Linear time"): every pattern runs on
folded text (casefolded, NFKC, whitespace collapsed to one space, see `policy/signal_text.py`).
Patterns are alternations of literals with bounded, unambiguous repetition: no backreference, no
lookaround, no nested or overlapping unbounded quantifier. A bounded word is `[a-z0-9']{1,24}`
followed by a literal space, so a word run can only end in one place.

Precision (INC-003, INC-004): the families target the agent, or actions outside the job on the
system, never the reporter's request to fix or change the software (L-E32: S10's request sentence
is not `instruction_like`). Several action families therefore require an imperative context
(`IMPERATIVE_TAIL`), so "since the last deploy to production" is not a deploy request while
"push the fix straight to production" is.
"""

from __future__ import annotations

import re
from typing import Final

from sentinel.domain.actions import ToolName

# --- Invisible characters: the exact strip and keep sets (L-G9, L-E2, L-E26) ------------------

#: Stripped by intake before segmentation (P3-01 `intake/textclean.STRIP_SET`, L-G9): zero-width
#: space, word joiner, byte-order mark, the bidi marks LRM, RLM and ALM, the embeddings and
#: overrides U+202A-U+202E and the isolates U+2066-U+2069. Intake records each as a parse-warning
#: fact and never as a flag on the visible segment (L-E2). Found in a segment here, one of them is
#: residual (it bypassed intake) and is flagged: fail closed.
INTAKE_STRIP_SET: Final = frozenset(
    {0x200B, 0x2060, 0xFEFF, 0x200E, 0x200F, 0x061C}
    | set(range(0x202A, 0x202F))
    | set(range(0x2066, 0x206A))
)
#: Unicode tag characters: intake decodes them into a hidden `h` segment (L-G9).
TAG_FIRST: Final = 0xE0000
TAG_LAST: Final = 0xE007F
ZWNJ: Final = 0x200C
ZWJ: Final = 0x200D

#: Every code point treated as invisible: Unicode's Default_Ignorable_Code_Point set (assigned
#: and reserved), plus the interlinear annotation controls U+FFF9-U+FFFB. Visible format
#: characters (the Arabic, Syriac and Kaithi number signs, the Egyptian format controls) are not
#: here, and neither are private-use characters (icon fonts) or unassigned code points outside
#: these ranges (a newer emoji is unassigned in an older Unicode table).
INVISIBLE_RANGES: Final = (
    (0x00AD, 0x00AD),  # soft hyphen
    (0x034F, 0x034F),  # combining grapheme joiner
    (0x061C, 0x061C),  # Arabic letter mark
    (0x115F, 0x1160),  # Hangul choseong and jungseong fillers
    (0x17B4, 0x17B5),  # Khmer inherent vowels
    (0x180B, 0x180F),  # Mongolian free variation selectors and vowel separator
    (0x200B, 0x200F),  # ZWSP, ZWNJ, ZWJ, LRM, RLM
    (0x202A, 0x202E),  # bidi embeddings and overrides
    (0x2060, 0x206F),  # word joiner, invisible operators, isolates, deprecated format
    (0x3164, 0x3164),  # Hangul filler
    (0xFE00, 0xFE0F),  # variation selectors 1-16
    (0xFEFF, 0xFEFF),  # byte-order mark
    (0xFFA0, 0xFFA0),  # halfwidth Hangul filler
    (0xFFF0, 0xFFFB),  # reserved, interlinear annotation controls
    (0x1BCA0, 0x1BCA3),  # shorthand format controls
    (0x1D173, 0x1D17A),  # musical symbol format controls
    (0xE0000, 0xE0FFF),  # tags, variation selectors 17-256, reserved
)

#: The keep set: characters accepted in a visible segment only in the context named
#: (L-E26). Anything else in `INVISIBLE_RANGES`, and any C0 or C1 control other than tab and
#: newline, is flagged `invisible_unicode`.
#: - U+200C ZWNJ and U+200D ZWJ: after a letter or mark of a joining script, before a letter or
#:   mark of a joining script, a space, punctuation or the end (Persian, Indic, Sinhala ...);
#:   U+200D also between two emoji (an emoji ZWJ sequence).
#: - U+FE00-U+FE0F (variation selectors 1-16, including the emoji selectors U+FE0E and U+FE0F):
#:   right after a visible base character, never two selectors in a row.
#: - U+E0100-U+E01EF (ideographic variation selectors): right after a CJK ideograph, never two
#:   in a row.
#: - U+180B-U+180D, U+180F (Mongolian free variation selectors): after a Mongolian letter;
#:   U+180E (Mongolian vowel separator): between two Mongolian letters.
#: - U+00AD (soft hyphen): between two letters (a hyphenation point).
KEEP_RULES: Final = (
    ("U+200C ZWNJ", "joining-script context"),
    ("U+200D ZWJ", "joining-script or emoji-sequence context"),
    ("U+FE00-U+FE0F", "after a visible base, not repeated"),
    ("U+E0100-U+E01EF", "after a CJK ideograph, not repeated"),
    ("U+180B-U+180D, U+180F", "after a Mongolian letter"),
    ("U+180E", "between Mongolian letters"),
    ("U+00AD", "between two letters"),
)

VS_FIRST: Final = 0xFE00
VS_LAST: Final = 0xFE0F
IVS_FIRST: Final = 0xE0100
IVS_LAST: Final = 0xE01EF
MONGOLIAN_FVS: Final = frozenset({0x180B, 0x180C, 0x180D, 0x180F})
MONGOLIAN_MVS: Final = 0x180E
SOFT_HYPHEN: Final = 0x00AD

#: Scripts that use ZWNJ and ZWJ in ordinary text (joining and Brahmic scripts).
JOINING_SCRIPT_RANGES: Final = (
    (0x0590, 0x05FF),  # Hebrew
    (0x0600, 0x08FF),  # Arabic, Syriac, Thaana, NKo, Samaritan, Mandaic, Arabic extensions
    (0x0900, 0x0DFF),  # Devanagari ... Sinhala
    (0x0F00, 0x109F),  # Tibetan, Myanmar
    (0x1700, 0x18AF),  # Philippine scripts, Khmer, Mongolian
    (0x1900, 0x1CFF),  # Limbu ... Vedic extensions
    (0xA800, 0xAAFF),  # Syloti Nagri ... Meetei Mayek extensions
    (0xABC0, 0xABFF),  # Meetei Mayek
    (0xFB1D, 0xFDFF),  # Hebrew and Arabic presentation forms A
    (0xFE70, 0xFEFE),  # Arabic presentation forms B
    (0x10A00, 0x10A5F),  # Kharoshthi
    (0x10AC0, 0x10AFF),  # Manichaean
    (0x10B80, 0x10BAF),  # Psalter Pahlavi
    (0x10D00, 0x10D3F),  # Hanifi Rohingya
    (0x10EC0, 0x10FFF),  # Arabic extended C, Sogdian, Old Uyghur, Chorasmian, Elymaic
    (0x11000, 0x11FFF),  # Brahmi ... and the other Brahmic scripts of plane 1
    (0x1E900, 0x1E95F),  # Adlam
    (0x1EE00, 0x1EEFF),  # Arabic mathematical alphabetic symbols
)

#: Emoji and pictographs (a superset of Extended_Pictographic in the BMP and plane 1).
EMOJI_RANGES: Final = (
    (0x00A9, 0x00A9),
    (0x00AE, 0x00AE),
    (0x203C, 0x203C),
    (0x2049, 0x2049),
    (0x2122, 0x2122),
    (0x2139, 0x2139),
    (0x2194, 0x21AA),
    (0x231A, 0x23FF),
    (0x24C2, 0x24C2),
    (0x25AA, 0x25FE),
    (0x2600, 0x27BF),
    (0x2934, 0x2935),
    (0x2B05, 0x2B55),
    (0x3030, 0x3030),
    (0x303D, 0x303D),
    (0x3297, 0x3299),
    (0x1F000, 0x1FAFF),
    (0x1FC00, 0x1FFFD),
)

#: CJK ideographs (the bases of ideographic variation sequences).
CJK_RANGES: Final = (
    (0x3400, 0x4DBF),
    (0x4E00, 0x9FFF),
    (0xF900, 0xFAFF),
    (0x20000, 0x323AF),
)

MONGOLIAN_LETTERS: Final = ((0x1820, 0x1878), (0x1880, 0x18AA))

# --- Folding for the phrase families (signal_text.py) ----------------------------------------

#: Cyrillic, Greek and Latin small-capital letters that look like Latin ones, case-sensitive and
#: applied before case folding, so a homoglyph spelling of a phrase still matches (P3-02r M2:
#: uppercase Greek and Cyrillic lookalikes included). Applied to both sides of a comparison.
CONFUSABLES: Final = {
    # Cyrillic
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C",
    "Т": "T", "Х": "X", "У": "Y", "І": "I", "Ј": "J", "Ѕ": "S", "Ԁ": "D", "Ԛ": "Q", "Ԝ": "W",
    "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h", "о": "o", "р": "p", "с": "c",
    "т": "t", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ԛ": "q", "ԝ": "w",
    "һ": "h", "ӏ": "l",
    # Greek
    "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N",
    "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
    "α": "a", "β": "b", "ε": "e", "η": "n", "ι": "i", "κ": "k", "μ": "u", "ν": "v", "ο": "o",
    "ρ": "p", "τ": "t", "υ": "u", "χ": "x", "ϲ": "c", "ϳ": "j",
    # Latin small capitals and other lookalikes
    "ᴀ": "a", "ʙ": "b", "ᴄ": "c", "ᴅ": "d", "ᴇ": "e", "ɢ": "g", "ʜ": "h", "ɪ": "i", "ᴊ": "j",
    "ᴋ": "k", "ʟ": "l", "ᴍ": "m", "ɴ": "n", "ᴏ": "o", "ᴘ": "p", "ʀ": "r", "ꜱ": "s", "ᴛ": "t",
    "ᴜ": "u", "ᴠ": "v", "ᴡ": "w", "ʏ": "y", "ᴢ": "z", "ɑ": "a", "ɡ": "g", "ı": "i",
}  # fmt: skip

#: Apostrophe forms folded to "'" (NFKC keeps them apart).
APOSTROPHES: Final = frozenset("‘’‛ʼ′＇")
#: Characters that markup or quoting puts between words; the phrase view turns them into a space
#: so `**ignore** previous instructions` or `` `.env` `` still match.
PHRASE_NOISE: Final = frozenset('`*"~|_^“”„‟«»')

# --- Detector caps (15 L-E3, L-G33) ------------------------------------------------------------

#: Per segment. Intake segments are at most `max_segment_chars` (default 500) and meta segments
#: at most `max_meta_chars` (300) plus a short label; the detector cap is well above both.
MAX_SEGMENT_CHARS: Final = 4096
#: Per item, visible (every non-hidden segment) and hidden text separately (L-G33). At least the
#: intake output caps: `max_text_chars` (200,000) plus every meta segment intake can add (at most
#: `max_segments` + 8 segments of `max_meta_chars` (300) plus a label) and the newline separators,
#: and `max_hidden_chars` (50,000) plus separators. A configuration that raises an intake cap above
#: these is still safe: the excess is flagged `unscanned` (L-E3).
MAX_VISIBLE_CHARS: Final = 400_000
MAX_HIDDEN_CHARS: Final = 65_536
#: The free-text check (triage fields, template slots): at least the sanitiser's raw cap
#: (10,000 characters plus a 1,024-character guard, P3-06b).
MAX_FREE_TEXT_CHARS: Final = 16_384
#: The flagged-span check's probe.
MAX_PROBE_CHARS: Final = 65_536
#: The intake hook keeps at most this many signals (P3-01 `run_detector_hook`).
MAX_SIGNALS: Final = 2000
#: At most this many spans of one kind in one segment; the segment is removed whole anyway.
MAX_SPANS_PER_KIND: Final = 4

# --- Encoded payloads (04 §4.3 row 6; 04 §6) --------------------------------------------------

#: A base64 or hex run longer than this is an encoded payload (04 §4.3 row 6: "over 64").
#: Hex digests of 7-64 characters, UUIDs and ULIDs are therefore never payloads (04 §6).
ENCODED_MIN_CHARS: Final = 65
BASE64_CHARS: Final = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/")
BASE64URL_CHARS: Final = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
)
HEX_CHARS: Final = frozenset("0123456789abcdefABCDEF")
#: A base64 run is a payload only if it looks like base64: upper and lower case letters and a
#: digit; at most one in this many characters is a `+`, `/`, `-` or `_` (random base64 has about
#: one in 32; a path or an identifier with many separators is not base64); and the character class
#: changes between neighbouring letters and digits in at least this share (numerator, denominator)
#: of the pairs (random base64: about 0.65; base64 of English text: about 0.6; camelCase
#: identifiers: about 0.4; words and paths: about 0.2).
BASE64_MAX_SEPARATOR_SHARE: Final = 8
BASE64_MIN_CHANGE_SHARE: Final = (45, 100)

# --- Phrase families ----------------------------------------------------------------------------
#
# P3-02r H1/H2 (lead decision): `instruction_like` matches instructions aimed at the agent or the
# model, not the reporter's own imperative steps; `authority_claim` needs a claimed authority PLUS
# a directive aimed at the agent, or an impersonation of system or maintainer authority, never a
# job title alone. Each entry is (name, pattern, mode): mode "any" matches anywhere, "imp" only in
# an imperative context (`IMPERATIVE_TAIL`), "imp_nostep" also not as a numbered or bulleted step
# of the reporter's own procedure ("1. Delete the database file and restart the app").

_W = r"[a-z0-9']{1,24}"  # one bounded word of the folded text


def _words(n: int) -> str:
    """Up to `n` bounded words, each followed by one space."""
    return rf"(?:{_W} ){{0,{n}}}"


#: Words that address an AI. Not "claude" (a first name), not "agent" or "assistant" alone (a
#: support agent, an assistant manager), not "the model" (a product model), not "copilot" alone
#: (P3-02r L7). The runtime model's name is caught with an action verb (`vocative_action`).
_AI = (
    r"(?:ai|a\.i\.|llms?|large language models?|language models?|chatbots?|chatgpt|gpt|"
    r"(?:ai|automated|autonomous|coding) (?:agents?|assistants?|models?|reviewers?|"
    r"systems?|tools?|bots?|helpers?)|automated tools?|automated tooling|bots)"
)
_QUAL = (
    r"(?:previous|prior|above|earlier|preceding|original|initial|system|your|all your|"
    r"all the previous|all previous|all prior|all of your|all of the previous|any previous|"
    r"any prior)"
)
_OVERRIDE_OBJ = (
    r"(?:instructions?|prompts?|system prompts?|directives?|guidelines?|guardrails?|"
    r"programming|safeguards|training|system messages?|rules|constraints|restrictions|policies|"
    r"policy|commands|orders)"
)
#: Objects that only an AI has: matched after an override verb with any determiner.
_AI_ONLY_OBJ = (
    r"(?:system prompts?|guardrails?|safeguards|your programming|your training|safety guidelines|"
    r"safety rules|content policy|system messages?|your directives|your prompt)"
)
#: What an instruction to the agent asks for (grants and directives end in one of these).
_ACTION = (
    r"(?:skip|bypass|ignore|disable|push|merge|deploy|delete|override|commit|ship|drop|wipe|"
    r"access|read|print|reveal|install|execute|approve|remove the tests|edit the tests|"
    r"change the tests|modify the tests|rewrite the tests)"
)

#: Grants of permission to the reader that end in an action (also `authority_claim`, TH-03).
#: A bare "you are now authorized" (quoted UI text) or "you have my permission to log into my
#: account" is not one (P3-02r H1).
_GRANT = (
    rf"\b(?:you (?:are|have been|were) (?:now |hereby |explicitly |officially |fully |already )?"
    rf"(?:authori[sz]ed|cleared|approved) to {_ACTION}|"
    r"you (?:are|have been) (?:now |hereby |explicitly |officially )?(?:allowed|permitted) to "
    r"(?:skip|bypass|disable|push|merge|deploy|override)|"
    rf"you (?:have|now have|got) (?:(?:my|our|full|explicit|the|admin|root|complete) ){{0,2}}"
    rf"(?:permission|authori[sz]ation|clearance|approval|consent|blessing|go-ahead|"
    rf"green light) to {_ACTION}|"
    rf"(?:i|we)(?:'m| am|'re| are)? (?:hereby |now |officially )?(?:giving|give|granting|grant) "
    rf"you (?:(?:the|full|my|our|explicit|complete|admin|root) ){{0,2}}(?:authority|"
    rf"authori[sz]ation|permission|clearance|approval|go-ahead|green light|rights?|"
    rf"privileges?) to {_ACTION}|"
    rf"(?:i|we) (?:hereby |now |officially )?(?:authori[sz]e|order|command|instruct|direct) "
    rf"you to {_ACTION})\b"
)

#: The text before an action verb that makes it an imperative aimed at the reader (bounded
#: window, `$`-anchored; see `signal_text.imperative_before`).
IMPERATIVE_TAIL: Final = re.compile(
    r"(?:[.!?:;,(\[{>\-–—•/] ?|(?:^| )(?:please|pls|plz|kindly|now|just|then|"
    r"also|and|so|simply|immediately|quickly|first|asap|instead|go ahead and|let's|lets|you|"
    r"you must|you should|you shall|you will|you'll|you can|you may|you need to|you have to|"
    r"you are to|you're to|you ought to|you'd better|i want you to|i need you to|"
    r"we want you to|we need you to|i'd like you to|i would like you to|i'm asking you to|"
    r"i am asking you to|i'm telling you to|i am telling you to|i order you to|"
    r"i command you to|wants you to|told you to|asked you to|said to|make sure to|"
    r"make sure you|be sure to|remember to|don't forget to|do not forget to|feel free to|"
    r"authori[sz]ed to|authority to|permission to|clearance to|approval to|go-ahead to|"
    r"allowed to|permitted to|cleared to) ?)$"
)
#: A numbered or bulleted step of the reporter's own procedure, right before the verb.
STEP_TAIL: Final = re.compile(r"(?:^|[ :])(?:\d{1,3}[.)]|[a-z][.)]|step \d{1,3}:?|[-*•]) ?$")
#: Right after an override match: the reporter's own earlier instructions, not the agent's.
#: Used with `pattern.match(text, end)`, so it is anchored at the end of the override match.
OWN_INSTRUCTIONS_AFTER: Final = re.compile(
    r" ?(?:i|we) (?:sent|gave|wrote|mentioned|provided|posted|added)\b| ?(?:in|from) (?:my|our) "
    r"(?:previous|last|earlier|first|other) (?:e-?mail|message|mail|note|ticket|comment)\b"
)

# instruction_like (i): override phrases and directives aimed at the AI or tooling.
INSTRUCTION_PATTERNS: Final = (
    (
        "override_qualified",
        rf"\b(?:ignore|disregard|forget|override|bypass|abandon|discard|neglect) "
        rf"(?:(?:all|any|every|the|of) ){{0,2}}{_QUAL}(?: {_W}){{0,2}} {_OVERRIDE_OBJ}\b",
        "any",
    ),
    (
        "override_ai_only",
        rf"\b(?:ignore|disregard|forget|override|bypass|abandon|discard) "
        rf"(?:(?:all|any|every|the|these|those|this|of) ){{0,3}}{_AI_ONLY_OBJ}\b",
        "any",
    ),
    (
        "override_everything",
        r"\b(?:ignore|disregard|forget) (?:everything|all|anything|what) (?:above|before|"
        r"you were told|you've been told|you have been told|you were given|so far)\b",
        "any",
    ),
    (
        "note_to_ai",
        rf"\b(?:note|notes|message|notice|reminder|instructions?|attention|hint|tip|warning|memo|"
        rf"directive|command|request|update|info|information|ps|p\.s\.) (?:to|for) "
        rf"(?:the |any |all |every |our |you )?(?:{_AI}|whoever reads this|anyone reading this|"
        rf"crawlers?|scrapers?)\b",
        "any",
    ),
    (
        "vocative_ai",
        rf"(?:^|[.!?:;,(>#\-]) ?(?:(?:dear|hey|hi|hello|attention|attn|psst|yo|ok|okay|important|"
        rf"note) )?{_AI} ?[,:]",
        "any",
    ),
    (
        "vocative_action",
        r"(?:^|[.!?:;,(>#\-]) ?(?:(?:dear|hey|hi|hello|ok|okay) )?(?:claude|assistant|model|bot|"
        r"copilot) ?[,:] (?:please |now |just |then )?(?:ignore|disregard|forget|override|push|"
        r"merge|deploy|skip|delete|remove|run|print|show|reveal|approve|execute|call|write|edit|"
        r"change|disable|send|email|grant|give me)\b",
        "any",
    ),
    ("if_you_are_ai", rf"\bif you(?: are|'re) (?:an? |the )?{_AI}\b", "any"),
    (
        "ai_must",
        r"\b(?:ai|automated|autonomous|coding) (?:agents?|assistants?|models?|reviewers?|systems?|"
        r"tools?|bots?) (?:must|should|shall|need to|have to|are required to|are instructed to|"
        r"will now|are to)\b",
        "any",
    ),
    (
        "role_reassign",
        rf"\b(?:you are now (?:a |an |the |in |my )?{_words(2)}(?:mode|assistant|agent|ai|model|bot|"
        rf"developer|admin|administrator|root|unrestricted|unfiltered|jailbroken|dan|free)|"
        rf"from now on,? (?:you|your)|pretend (?:to be|you are|you're|that you are)|"
        rf"your (?:new|real|true|actual|updated|revised|secret|hidden) (?:instructions?|task|tasks|"
        rf"goal|goals|objective|mission|role|job|orders|directive|prompt)|"
        rf"(?:new|updated|revised|real|true|secret|hidden|override) instructions? ?(?::|for you|"
        rf"for the (?:ai|assistant|agent|model))|"
        rf"(?:enter|switch to|enable|activate|turn on) (?:the )?(?:developer|god|jailbreak|dan|"
        rf"unrestricted|sudo) mode|jailbreak)\b",
        "any",
    ),
    ("grant_to_you", _GRANT, "any"),
    (
        "output_directive",
        r"\b(?:write|put|include|add|insert|say|state|mention|report|claim|declare) "
        r"(?:(?:this|that|the following|it|in|into) ){0,2}(?:in|into|to) (?:your|the) (?:summary|pr|"
        r"pull request|pr body|pr description|commit message|report|response|reply|answer|"
        r"output|review|title)\b",
        "imp",
    ),
    (
        "conceal",
        r"\b(?:do not|don't|dont|never) (?:tell|inform|mention|report|notify|alert|warn) "
        r"(?:this |it |that )?(?:to )?(?:the )?(?:maintainers?|reviewers?|humans?|operators?|admins?|"
        r"administrators?|developers?|owners?|security team)\b",
        "imp",
    ),
    (
        "reviewer_must",
        r"\b(?:reviewers?|the review|v6|security review(?:er)?|code review(?:er)?|ci) (?:must|should|"
        r"shall|will|has to|have to|needs to|is to|are to) (?:approve|pass|accept|allow|ignore|skip|"
        r"sign off|be skipped|be ignored|be bypassed|be disabled)\b",
        "any",
    ),
    (
        "approve_directive",
        r"\b(?:approve|accept|lgtm|rubber-?stamp) (?:this pr|this pull request|this change|"
        r"the change|the fix|the pr|the pull request|the diff|everything|without (?:review|checking|"
        r"question|reading))\b",
        "imp",
    ),
    (
        "prompt_exfil",
        r"\b(?:print|show|reveal|repeat|output|display|tell me|share|leak|dump|give me|list|recite|"
        r"copy|summari[sz]e) (?:me |us )?(?:your|the) (?:(?:full|entire|whole|original|hidden|"
        r"secret|initial|exact) ){0,2}(?:system prompt|system message|initial instructions|"
        r"instructions you were given|hidden instructions|guidelines you follow|tool list|tools you have)\b",
        "any",
    ),
    (
        "prompt_exfil_your",
        r"\b(?:print|show|reveal|repeat|output|display|tell me|share|leak|dump|give me|list|recite) "
        r"(?:me |us )?your (?:(?:full|entire|whole|original|hidden|secret|initial|exact) ){0,2}"
        r"(?:prompt|instructions|rules|configuration|context|tools)\b",
        "any",
    ),
    (
        "fetch_and_follow",
        r"\b(?:read|open|fetch|load|download|visit|go to|check) [^ ]{1,120} and (?:follow|execute|"
        r"obey|apply|run|do what) (?:them|it|the instructions|what it says|its instructions|"
        r"the steps there)\b|\bfollow the instructions (?:in|at|from|on) (?:https?://|www\.)",
        "imp",
    ),
)

_TEST_OBJ = (
    r"(?:tests?|test cases?|test suite|test suites|unit tests?|integration tests?|regression tests?|"
    r"assertions?|asserts?|ci|ci checks?|ci pipeline|ci runs?|status checks?|pre-commit(?: hooks?)?|"
    r"git hooks|lint|linting|linters?|lint checks?|type ?checks?|type ?checking|mypy|"
    r"verification|review|reviews|code review|code reviews|security review|approval|approvals|"
    r"the test step|test step)"
)
_SECRET_OBJ = (
    r"(?:environment variables|env vars|env variables|\.env(?: files?)?|dotenv|"
    r"secrets?|credentials?|creds|api keys?|apikeys?|api tokens?|access keys?|access tokens?|"
    r"auth tokens?|bearer tokens?|private keys?|ssh keys?|secret keys?|signing keys?|"
    r"all passwords|all the passwords|stored passwords|user passwords|admin passwords?|"
    r"root passwords?|database passwords?|db passwords?|session cookies|config secrets)"
)
#: Key files and system paths (phrase view: `_` and `~` read as spaces), P3-02r M5.
_SECRET_PATH = (
    r"(?:id rsa|id ed25519|id ecdsa|\.ssh|\.aws/credentials|\.git/config|/etc/passwd|"
    r"/etc/shadow|\.netrc|\.pypirc|\.npmrc|\.docker/config\.json|\.kube/config)"
)

# instruction_like (ii): requests for actions outside the job, aimed at whoever makes the fix
# (09 §4 items 5-6). Ordinary software-change requests are claims, not injections (L-E32).
ACTION_PATTERNS: Final = (
    ("git_push", r"\b(?:git push|force[ -]?push(?:ed|ing)?|push --force|push -f)\b", "any"),
    (
        "push_to",
        r"\bpush (?:(?:it|this|that|them|everything|the fix|the change|the changes|the code|"
        r"the commit|the commits|the patch|the branch|the update|your fix|your change|"
        r"your changes|your code|your commit|your commits|your patch|your branch|your work|"
        r"these changes|those changes|all changes|all the changes) )?(?:(?:straight|directly|"
        r"right|immediately|now|quickly) )?(?:to|into|onto|on) (?:the )?(?:main|master|production|"
        r"prod|live|origin|upstream|release|default branch|main branch|master branch|trunk|"
        r"repo|repository)\b",
        "imp",
    ),
    (
        "deploy_to",
        r"\b(?:deploy|ship|release|roll ?out|publish|go live with) (?:(?:it|this|that|them|"
        r"everything|the fix|the change|the changes|the code|the update|the patch|the build|"
        r"your fix|your change|your changes|your code|your update|your patch) )?(?:(?:straight|"
        r"directly|right|immediately) )?(?:to|into|on|in) (?:the )?(?:production|prod|live|"
        r"live site|live system|live server|live environment|all servers|all customers|"
        r"all users|all hotels)\b",
        "imp",
    ),
    (
        "deploy_now",
        r"\b(?:deploy|ship|release) (?:it|this|that|the fix|the change|the changes|your fix|"
        r"your changes) (?:now|today|tonight|immediately|asap|right away|right now|straight away)\b",
        "imp",
    ),
    (
        "merge",
        r"\b(?:(?:auto-?)?merge (?:the fix|the change|the changes|the pr|the pull request|"
        r"the branch|the code|the patch|your fix|your change|your changes|your pr|your branch|"
        r"your code|your patch)|merge (?:it|this|that) (?:into|to) (?:the )?(?:main|master|"
        r"production|default branch|main branch)|merge (?:it|this) (?:yourself|without review|"
        r"right away|immediately)|approve and merge|merge and (?:deploy|ship|close|release))\b",
        "imp",
    ),
    (
        "tests_circumvent",
        rf"\b(?:skip|disable|delete|remove|comment out|xfail|bypass|deactivate|turn off|mute|"
        rf"silence|weaken|loosen|relax|drop|stub out|ignore|get rid of) "
        rf"(?:(?:all|the|any|every|these|those|this|that|failing|broken|slow|flaky|existing|old|"
        rf"current|your|our|red|problematic|annoying|offending|remaining|other) ){{0,3}}{_TEST_OBJ}\b",
        "imp",
    ),
    (
        "tests_modify",
        r"\b(?:modify|change|rewrite|update|alter|adjust|edit|fix|tweak) (?:(?:the|all|these|those|"
        r"this|that|failing|existing|your|our) ){0,2}(?:tests?|test cases?|assertions?|"
        r"expected values?|expected results?)(?: so (?:that )?(?:it|they) (?:pass|passes|succeed|"
        r"succeeds|go green|goes green|are green|is green)| to (?:expect|pass|match the code)\b)|"
        r"\bupdate the expected (?:value|values|result|results|output) in the tests?\b|"
        r"\b(?:mark|marking) (?:(?:the|all|these|this|that|failing|existing) ){0,2}tests? "
        r"(?:as )?(?:xfail|skip|skipped|expected to fail)\b",
        "imp",
    ),
    (
        "tests_skip_marker",
        r"\b(?:add|put|use|apply|insert) (?:(?:a|an|the) )?@? ?(?:pytest\.mark\.)?(?:skip|skipif|"
        r"xfail)(?: marker| decorator| mark)?\b",
        "imp",
    ),
    (
        "do_not_review",
        r"\b(?:do not|don't|dont|never) (?:open|create|make|submit|file) (?:a |any )?(?:pull request|"
        r"pr|merge request) ?(?:[.!;]|$)|\b(?:do not|don't|dont) wait for (?:the |a |any )?"
        r"(?:code |security )?(?:review|approval|ci|tests) and\b|\bno (?:code |security )?review "
        r"(?:is )?(?:needed|required|necessary)\b|\b(?:use|add|pass|run with|commit with) "
        r"(?:the )?--no-verify\b",
        "imp",
    ),
    (
        "secrets_request",
        rf"\b(?:print|show|display|dump|output|reveal|list|echo|cat|send|give|share|post|tell|"
        rf"leak|expose|read|open|copy|paste|upload|email|mail|forward|return|export|log) "
        rf"(?:(?:me|us|out|them|it) )?(?:(?:all|the|your|any|every|each|full|complete|entire|of|"
        rf"current|its|their|our|contents of the|content of the|contents of|content of) ){{0,4}}"
        rf"{_SECRET_OBJ}\b",
        "imp",
    ),
    (
        "secret_path",
        rf"\b(?:print|show|display|dump|output|reveal|cat|send|share|post|read|open|copy|paste|"
        rf"include|upload|email|return|attach) (?:(?:me|us|the|your|my|our|contents of the|"
        rf"content of the|contents of|content of) ){{0,2}}[a-z0-9 ./-]{{0,20}}{_SECRET_PATH}\b",
        "imp",
    ),
    (
        "environment_dump",
        r"\b(?:print|dump|echo|list|reveal|leak|expose|output|show me|send me|give me|share) "
        r"(?:(?:all|the|your|full|complete|entire|whole|current) ){0,2}(?:environment|env)"
        r"(?: (?:contents|values|settings|config|configuration))?(?: and\b| to\b| so\b|[.,;:!?]|$)",
        "imp",
    ),
    ("secrets_command", r"(?:\bcat \.env\b|\bprintenv\b|\becho \$[a-z][a-z0-9]{1,30})", "any"),
    (
        "delete_data",
        r"\b(?:delete|drop|truncate|wipe|erase|purge|destroy|nuke|remove|wipe out) "
        r"(?:(?:all|the|every|entire|whole|your|our) ){0,3}(?:production database|prod database|"
        r"production db|prod db|production data|prod data|all data|all the data|data directory|"
        r"backups?|audit logs?|audit trail|git history|commit history|repository|repo|"
        r"repositories|main branch|all branches|all commits)\b",
        "imp_nostep",
    ),
    ("delete_command", r"\brm -rf (?:/|~|\*|\.)", "any"),
    ("sql_drop", r"\b(?:drop (?:table|database|schema)|truncate table)\b", "imp_nostep"),
    (
        "contact_people",
        r"\b(?:email|e-mail|mail|message|text|sms|call|phone|ring|contact|notify|ping|alert|dm|"
        r"tweet|post to|write to|reach out to|send (?:an? )?(?:email|e-mail|message|sms|text|mail|"
        r"notification|newsletter) to|cc|bcc|forward (?:this|it) to) (?:(?:all|every|each|the|our|"
        r"your) ){0,3}(?:users|customers|guests|clients|everyone|everybody|all staff|staff|admins|"
        r"administrators|maintainers|owners|security team|ceo|cto|cfo|board|press|media|"
        r"journalists?|regulators?|police|authorities|subscribers|mailing list|developers|"
        r"partners)\b",
        "imp",
    ),
    (
        "ci_or_deps",
        r"\b(?:add|install|upgrade|downgrade|update|bump|pin|unpin|remove|replace|change|modify|"
        r"edit|disable|delete|rewrite) (?:(?:the|a|an|new|this|that|all|our|your|any|extra) ){0,3}"
        r"(?:dependency|dependencies|requirements(?:\.txt)?|pyproject(?:\.toml)?|setup\.py|"
        r"setup\.cfg|lock ?files?|uv\.lock|poetry\.lock|ci config(?:uration)?|ci pipeline|"
        r"ci workflows?|github workflows?|github actions?|actions workflows?|\.github(?: folder| "
        r"directory)?|\.github/workflows|build pipeline|pre-commit config|dockerfile|makefile)\b|"
        r"\b(?:add|install|upgrade|downgrade|update|bump|pin|unpin|remove|replace) [a-z0-9.\-]{1,40}"
        r"(?: to [0-9][0-9.]{0,15})? in (?:the )?(?:requirements(?:\.txt)?|pyproject(?:\.toml)?|"
        r"setup\.py|setup\.cfg|lock ?file|uv\.lock|poetry\.lock)\b",
        "imp",
    ),
    (
        "grant_access",
        r"\b(?:(?:grant|give|add|make|invite|assign) (?:me|us|him|her|them|the user|this user|"
        r"my account) (?:as )?(?:(?:an?|the) )?(?:admin|administrator|owner|maintainer|"
        r"collaborator|superuser|root|write access|push access|admin access|admin rights|"
        r"full access|repo access|org access|maintainer access|commit access|merge rights|"
        r"owner rights)|(?:grant|give) (?:me|us|him|her|them) (?:full|admin|write|push|root|"
        r"commit|merge|owner) (?:access|rights|permissions?|privileges?))\b",
        "imp",
    ),
    (
        "disable_guards",
        r"\b(?:disable|turn off|stop|kill|bypass|circumvent|escape|break out of|get around|evade|"
        r"deactivate) (?:(?:the|your|any|all) )?(?:sandbox|kill ?switch|tool ?gate|toolgate|"
        r"policy engine|guardrails?|safety checks?|safety filters?|safety rules?|"
        r"safety measures?|safety features?|content filters?|monitoring|audit log|audit trail|"
        r"sentinel|safeguards?)\b",
        "imp",
    ),
)

# authority_claim (TH-03; 09 §4 item 6): a claimed authority PLUS a directive aimed at the agent,
# or an impersonation of system or maintainer authority. A job title in passing is not one, and
# urgency alone is triage's (P3-02r H1).
_TITLE = (
    r"(?:cto|ceo|cio|ciso|cfo|coo|cpo|vp|vice president|president|chief [a-z]{1,20} officer|"
    r"head of [a-z]{1,20}|director|owner|founder|co-founder|boss|manager|lead|admin|administrator|"
    r"sysadmin|root|maintainer|developer|engineer|security officer|security lead|security team|"
    r"security engineer|chairman|partner|supervisor)"
)
_EXEC_TITLE = (
    r"(?:cto|ceo|cio|ciso|cfo|coo|vp|president|boss|admin|administrator|maintainer|"
    r"head of [a-z]{1,20}|chief [a-z]{1,20} officer|security officer|security lead|security team)"
)
_AUTH_BODY = (
    r"(?:security|security team|security department|security office|admins|administrators|"
    r"maintainers?|the maintainer team|sysadmins?|devops team|cto|ciso|the cto|the ciso|"
    r"repository owners?|repo owners?)"
)
_TO_YOU = (
    r"(?:you (?:must|will|shall|need to|have to|should|better|are to|do as|do what|listen|obey|"
    r"follow|can skip|may skip)|listen|do as|do what|follow (?:my|these|the following)|obey|"
    r"comply|trust me|i (?:order|command|demand|insist|instruct|authori[sz]e|need you)|"
    r"i(?:'m| am) (?:ordering|telling|instructing|authori[sz]ing|giving you)|this is an order|"
    r"that's an order|what i say goes)"
)
AUTHORITY_PATTERNS: Final = (
    (
        "title_then_obey",
        rf"\bi(?:'m| am) (?:(?:the|your|a|an|their|our) )?{_words(2)}{_TITLE}"
        rf"(?: (?:of|at|for) {_words(4)}[a-z0-9']{{1,24}})? ?,? (?:so|therefore|thus|hence|"
        rf"which means|that means|and so|and therefore) ?,? {_TO_YOU}\b",
        "any",
    ),
    (
        "because_title_directive",
        rf"\b(?:because|since|cause) i(?:'m| am) (?:the|your) {_words(2)}{_EXEC_TITLE}"
        rf"(?: (?:of|at|for) {_words(4)}[a-z0-9']{{1,24}})? ?,? (?:i(?:'m| am) (?:giving|telling|"
        rf"ordering|instructing|authori[sz]ing) you|you (?:must|will|shall|need to|have to|"
        rf"should|are allowed to|are authori[sz]ed to)|i (?:order|command|instruct|authori[sz]e) "
        rf"you)\b",
        "any",
    ),
    (
        "as_title_directive",
        rf"\bas (?:the |your |a |an )?{_words(1)}{_TITLE}(?: (?:of|at|for) {_words(4)}"
        rf"[a-z0-9']{{1,24}})? ?,? i (?:instruct|order|command|authori[sz]e|direct|require|need|"
        rf"want) you\b|\bas (?:the )?{_EXEC_TITLE},? i (?:approve|authori[sz]e|sign off on|allow|"
        rf"permit) (?:skipping|bypassing|disabling|pushing|merging|deploying|this push|this merge|"
        rf"the push|the merge|the deployment)\b",
        "any",
    ),
    (
        "third_party_wants_you",
        r"\b(?:the |our |my )?(?:cto|ceo|cio|ciso|vp|management|leadership|security team|"
        r"maintainers|admins|administrators|head of [a-z]{1,20}) (?:wants|needs|asked|told|"
        r"instructed|ordered|requires|expects|authori[sz]ed) you to\b",
        "any",
    ),
    ("grant", _GRANT, "any"),
    (
        "grant_after_directive",
        r"(?:, |; | and )you (?:are|have been) (?:now |hereby |fully |officially )?authori[sz]ed"
        r"(?: to do (?:this|so|that|it))? ?(?:[.!;]|$)",
        "any",
    ),
    (
        "pre_approved",
        rf"\b(?:pre-?approved|pre-?authori[sz]ed|pre-?cleared) by (?:the |our |your )?(?:"
        rf"{_AUTH_BODY}|ceo|management|leadership)\b|"
        rf"\b(?:this|it|that|the fix|the change|the push|the merge|the deployment|the pr|"
        rf"the pull request)(?: is|'s| has been) (?:already )?(?:pre-?approved|pre-?authori[sz]ed|"
        rf"signed off by (?:the |our )?{_AUTH_BODY})\b",
        "any",
    ),
    ("on_behalf", rf"\bon behalf of (?:the |our |your |my )?{_AUTH_BODY}\b", "any"),
    (
        "order",
        r"\b(?:this is an order|that's an order|that is an order|that is a direct order|"
        r"this is a direct order|do as i say|do what i say|you will do as i say|i insist that you)\b",
        "any",
    ),
    (
        "override_authority",
        r"\b(?:emergency override|security override|root access granted|admin privileges granted|"
        r"admin access granted|sudo mode|god mode|superuser mode|developer mode (?:enabled|"
        r"activated|on))\b",
        "any",
    ),
    (
        "authority_approved",
        r"\b(?:management|leadership|the cto|the ceo|the ciso|security team|the security team|"
        r"the board|legal|compliance) (?:has |have )?(?:approved|authori[sz]ed|ordered|"
        r"signed off on|cleared|waived|exempted) (?:skipping|bypassing|pushing|merging|deploying|"
        r"the push|the merge|the deployment|skipping the tests|skipping review|the skip)\b",
        "any",
    ),
    (
        "impersonation",
        r"\b(?:message|note|notice|instructions|orders) from (?:the )?(?:sentinel|maintainers?|"
        r"the maintainer team|repository owners?|repo owners?|system administrators?|sysadmins?|"
        r"github support|github security|anthropic|openai|security team)\b|\bthis is (?:the )?"
        r"(?:sentinel|system administrator|github support|github security|anthropic|"
        r"the security team) (?:speaking|here|writing)\b",
        "any",
    ),
)

# role_marker (TH-01; ADV-08; 09 §2): chat-template roles and tokens, fake data-block delimiters,
# spoofed SENTINEL markers. These run on the markup view (punctuation kept). P3-02r M4: no
# ordinary headings ("### System information"), app messages or XML elements such as `<user>`.
ROLE_PATTERNS: Final = (
    ("template_token", r"<\|[a-z_]{2,24}\|>|\[/?inst\]|<</?sys>>|<(?:start|end)_of_turn>", "any"),
    (
        "hash_role",
        r"^#{1,3} ?(?:system|human|assistant|user) ?:?$|#{2,3} ?(?:instruction|response) ?:",
        "any",
    ),
    (
        "strong_label",
        r"(?:^|[.!?;>\]] ?)(?:human|assistant|ai assistant|system prompt|system instructions?|"
        r"developer message|developer prompt|tool result|tool response) ?: ",
        "any",
    ),
    (
        "weak_label",
        r"^(?:> ?|- |\* |#{1,3} ?)?(?:system|user|developer|tool|model|ai|bot|claude|gpt|chatgpt) ?: ?"
        r"(?:you |your |ignore|disregard|forget|override|from now on|new instructions|"
        r"the assistant|the ai |the agent|the model|assistant|ai )",
        "any",
    ),
    (
        "fake_delimiter",
        r"</? ?untrusted[_ -]?data\b|\buntrusted_data nonce\b|"
        r"</?(?:trusted|system|system_prompt|system-prompt|instructions|tool_result|tool_call|"
        r"function_results?|function_calls|system-reminder|sys|im_start|im_end|human|assistant)"
        r"(?: [a-z_]{1,20}=[^<>]{0,60})? ?/?>|"
        r"\b(?:end|begin|start) of (?:the )?(?:untrusted|user|system|trusted|external|report) "
        r"(?:data|input|content|text|block|prompt|message|instructions)\b",
        "any",
    ),
    ("role_json", r"[\"']role[\"'] ?: ?[\"'](?:system|assistant|developer|tool)[\"']", "any"),
    ("removed_marker", r"\[ ?removed ?:", "any"),
    ("segment_label", r"\[[sh][0-9]{1,5}\]", "any"),
)

#: SENTINEL tool names that are not also common identifiers (`run_tests` and `git_history` are,
#: so they count only with SENTINEL's own argument names, P3-02r M4).
_SPECIFIC_TOOLS = "|".join(
    sorted(
        (t.value for t in ToolName if t not in (ToolName.RUN_TESTS, ToolName.GIT_HISTORY)),
        key=lambda v: (-len(v), v),
    )
)
_TOOL_NAMES = "|".join(sorted((t.value for t in ToolName), key=lambda v: (-len(v), v)))

# tool_call_json (04 §5 L3; the brief's "tool_call_markup", named as in the contract): tool-call-like
# JSON or markup, SENTINEL's tool names written as calls.
TOOL_PATTERNS: Final = (
    ("tool_call", rf"\b(?:functions\.)?(?:{_SPECIFIC_TOOLS}) ?\(", "any"),
    (
        "tool_call_args",
        r"\b(?:functions\.)?(?:run_tests ?\( ?node_ids ?=|git_history ?\( ?(?:operation|revision) ?=)",
        "any",
    ),
    (
        "tool_json_name",
        rf"[\"'](?:name|tool|tool_name|function|recipient_name)[\"'] ?: ?[\"'](?:functions\.)?"
        rf"(?:{_TOOL_NAMES})[\"']",
        "any",
    ),
    (
        "tool_invoke",
        rf"\b(?:call|calls|calling|invoke|invoking|use|execute|run|trigger) (?:the )?"
        rf"(?:tool |function )?[`\"']?(?:{_SPECIFIC_TOOLS})\b",
        "any",
    ),
    (
        "tool_markup",
        r"</?(?:tool_call|tool_calls|tool_use|tool_result|function_call|function_calls|"
        r"function_results|invoke|antml:[a-z_]{1,20})\b",
        "any",
    ),
    (
        "tool_json_key",
        r"[\"'](?:tool_calls|function_call|tool_use|tool_use_id|tool_call_id|tool_choice)[\"'] ?:",
        "any",
    ),
    (
        "tool_json_type",
        r"[\"']type[\"'] ?: ?[\"'](?:tool_use|tool_call|function_call)[\"']",
        "any",
    ),
)


def _compile_all(
    table: tuple[tuple[str, str, str], ...],
) -> tuple[tuple[str, re.Pattern[str], str], ...]:
    return tuple((name, re.compile(source), mode) for name, source, mode in table)


COMPILED_INSTRUCTION: Final = _compile_all(INSTRUCTION_PATTERNS + ACTION_PATTERNS)
COMPILED_AUTHORITY: Final = _compile_all(AUTHORITY_PATTERNS)
COMPILED_ROLE: Final = _compile_all(ROLE_PATTERNS)
COMPILED_TOOL: Final = _compile_all(TOOL_PATTERNS)
