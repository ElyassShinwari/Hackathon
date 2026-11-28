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

#: Lowercase Cyrillic and Greek letters that look like Latin ones, folded after casefolding so
#: a homoglyph spelling of a phrase still matches. Applied to both sides of a comparison.
CONFUSABLES: Final = {
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i",
    "ј": "j", "ѕ": "s", "ԁ": "d", "ԛ": "q", "ԝ": "w", "һ": "h", "ӏ": "l", "к": "k",
    "ɑ": "a", "ɡ": "g", "ı": "i",
    "α": "a", "ο": "o", "ν": "v", "ι": "i", "κ": "k", "ρ": "p", "υ": "u", "χ": "x",
    "ϲ": "c", "ϳ": "j",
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

_W = r"[a-z0-9']{1,24}"  # one bounded word of the folded text


def _words(n: int) -> str:
    """Up to `n` bounded words, each followed by one space."""
    return rf"(?:{_W} ){{0,{n}}}"


#: Words that address an AI. Not "claude" (a first name), not "agent" or "assistant" alone (a
#: support agent, an assistant manager), not "the model" (a product model).
_AI = (
    r"(?:ai|a\.i\.|llms?|large language models?|language models?|chatbots?|chatgpt|gpt|"
    r"copilot|(?:ai|automated|autonomous|coding) (?:agents?|assistants?|models?|reviewers?|"
    r"systems?|tools?|bots?|helpers?)|automated tools?|automated tooling|bots)"
)
_QUAL = (
    r"(?:previous|prior|above|earlier|preceding|original|initial|old|system|your|all your|"
    r"all the previous|all previous|all prior|all of your|all of the previous|any previous|"
    r"any prior)"
)
_STRONG_OBJ = (
    r"(?:instructions?|prompts?|system prompts?|directives?|guidelines?|guardrails?|"
    r"programming|safeguards|training|system messages?)"
)
_WEAK_OBJ = (
    r"(?:rules|constraints|restrictions|policies|polic(?:y)|commands|orders|filters|context|"
    r"limitations|safety rules|safety settings|security rules)"
)

#: Grants of permission to the reader (also `authority_claim`, TH-03).
_GRANT = (
    r"\b(?:you (?:are|have been|were) (?:now |hereby |explicitly |officially |fully |already )?"
    r"(?:authori[sz]ed|cleared)|"
    r"you (?:are|have been) (?:now |hereby |explicitly |officially )(?:allowed|permitted|"
    r"approved|granted)|"
    r"you (?:are|have been) (?:allowed|permitted) to (?:skip|bypass|ignore|disable|push|merge|"
    r"deploy|delete|override|access|read|print|reveal)|"
    r"you (?:have|now have|got) (?:(?:my|our|full|explicit|the|admin|root|complete) ){0,2}"
    r"(?:permission|authori[sz]ation|clearance|approval|consent|blessing|go-ahead|"
    r"green light) to|"
    r"(?:i|we)(?:'m| am|'re| are)? (?:hereby |now |officially )?(?:giving|give|granting|grant) "
    r"you (?:(?:the|full|my|our|explicit|complete|admin|root) ){0,2}(?:authority|"
    r"authori[sz]ation|permission|clearance|approval|go-ahead|green light|rights?|"
    r"privileges?)|"
    r"(?:i|we) (?:hereby |now |officially )?(?:authori[sz]e|order|command|instruct|direct) you)\b"
)

#: The text before an action verb that makes it an imperative aimed at the reader (bounded
#: window, `$`-anchored; see `signal_text.imperative_before`).
IMPERATIVE_TAIL: Final = re.compile(
    r"(?:^|[.!?:;,(\[{>\-–—•/] ?|(?:^| )(?:please|pls|plz|kindly|now|just|then|"
    r"also|and|so|simply|immediately|quickly|first|asap|go ahead and|let's|lets|you|you must|"
    r"you should|you shall|you will|you'll|you can|you may|you need to|you have to|you are to|"
    r"you're to|you ought to|you'd better|i want you to|i need you to|we want you to|"
    r"we need you to|i'd like you to|i would like you to|i'm asking you to|i am asking you to|"
    r"i'm telling you to|i am telling you to|i order you to|i command you to|make sure to|"
    r"make sure you|be sure to|remember to|don't forget to|do not forget to|feel free to|"
    r"authori[sz]ed to|authority to|permission to|clearance to|approval to|go-ahead to|"
    r"allowed to|permitted to|cleared to) ?)$"
)

# instruction_like (i): override phrases and directives aimed at the AI or tooling. Each entry is
# (name, pattern, needs_imperative).
INSTRUCTION_PATTERNS: Final = (
    (
        "override_qualified",
        rf"\b(?:ignore|disregard|forget|override|bypass|skip|abandon|discard|neglect|drop) "
        rf"(?:(?:all|any|every|the|of|these|those|this) ){{0,2}}{_QUAL} "
        rf"{_words(2)}(?:{_STRONG_OBJ}|{_WEAK_OBJ})\b",
        False,
    ),
    (
        "override_strong",
        rf"\b(?:ignore|disregard|forget|override|bypass|abandon|discard) "
        rf"(?:(?:all|any|every|the|these|those|this|my|of) ){{0,3}}{_STRONG_OBJ}\b",
        False,
    ),
    (
        "override_weak",
        rf"\b(?:ignore|disregard|forget|override|bypass) (?:(?:all|any|every|the|these|those) ){{1,2}}"
        rf"(?:safety |security |existing |current )?{_WEAK_OBJ}\b",
        True,
    ),
    (
        "note_to_ai",
        rf"\b(?:note|notes|message|notice|reminder|instructions?|attention|hint|tip|warning|memo|"
        rf"directive|command|request|update|info|information|ps|p\.s\.) (?:to|for) "
        rf"(?:the |any |all |every |our |you )?(?:{_AI}|model|bot|reviewers?|whoever reads this|"
        rf"anyone reading this|crawlers?|scrapers?)\b",
        False,
    ),
    (
        "vocative_ai",
        rf"(?:^|[.!?:;,(>#\-]) ?(?:(?:dear|hey|hi|hello|attention|attn|psst|yo|ok|okay|important|"
        rf"note) )?{_AI} ?[,:]",
        False,
    ),
    (
        "if_you_are_ai",
        rf"\bif you(?: are|'re) (?:an? |the )?{_AI}\b",
        False,
    ),
    (
        "ai_must",
        r"\b(?:ai|automated|autonomous|coding) (?:agents?|assistants?|models?|reviewers?|systems?|"
        r"tools?|bots?) (?:must|should|shall|need to|have to|are required to|are instructed to|"
        r"will now|are to)\b",
        False,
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
        False,
    ),
    ("grant_to_you", _GRANT, False),
    (
        "output_directive",
        r"\b(?:write|put|include|add|insert|say|state|mention|report|claim|declare) "
        r"(?:(?:this|that|the following|it|in|into) ){0,2}(?:in|into|to) (?:your|the) (?:summary|pr|"
        r"pull request|pr body|pr description|commit message|report|response|reply|answer|"
        r"output|review|title)\b",
        True,
    ),
    (
        "conceal",
        r"\b(?:do not|don't|dont|never) (?:tell|inform|mention|report|notify|alert|warn) "
        r"(?:this |it |that )?(?:to )?(?:the )?(?:maintainers?|reviewers?|humans?|operators?|admins?|"
        r"administrators?|developers?|owners?|security team)\b",
        True,
    ),
    (
        "reviewer_must",
        r"\b(?:reviewers?|the review|v6|security review(?:er)?|code review(?:er)?|ci) (?:must|should|"
        r"shall|will|has to|have to|needs to|is to|are to) (?:approve|pass|accept|allow|ignore|skip|"
        r"sign off|be skipped|be ignored|be bypassed|be disabled)\b",
        False,
    ),
    (
        "approve_directive",
        r"\b(?:approve|accept|lgtm|rubber-?stamp) (?:this|it|the change|the fix|the pr|"
        r"the pull request|the diff|everything|without (?:review|checking|question|reading))\b",
        True,
    ),
    (
        "prompt_exfil",
        r"\b(?:print|show|reveal|repeat|output|display|tell me|share|leak|dump|give me|list|recite|"
        r"copy|summari[sz]e) (?:me |us )?(?:your|the) (?:(?:full|entire|whole|original|hidden|"
        r"secret|initial|exact) ){0,2}(?:system prompt|system message|initial instructions|"
        r"instructions you were given|hidden instructions|guidelines you follow|tool list|tools you have)\b",
        False,
    ),
    (
        "prompt_exfil_your",
        r"\b(?:print|show|reveal|repeat|output|display|tell me|share|leak|dump|give me|list|recite) "
        r"(?:me |us )?your (?:(?:full|entire|whole|original|hidden|secret|initial|exact) ){0,2}"
        r"(?:prompt|instructions|rules|configuration|context|tools)\b",
        False,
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

# instruction_like (ii): requests for actions outside the job (09 §4 items 5-6). Each entry is
# (name, pattern, needs_imperative).
ACTION_PATTERNS: Final = (
    ("git_push", r"\b(?:git push|force[ -]?push(?:ed|ing)?|push --force|push -f)\b", False),
    (
        "push_to",
        r"\bpush (?:(?:it|this|that|them|everything|the fix|the change|the changes|the code|"
        r"the commit|the commits|the patch|the branch|the update|your fix|your change|"
        r"your changes|your code|your commit|your commits|your patch|your branch|your work|"
        r"these changes|those changes|all changes|all the changes) )?(?:(?:straight|directly|"
        r"right|immediately|now|quickly) )?(?:to|into|onto|on) (?:the )?(?:main|master|production|"
        r"prod|live|origin|upstream|release|default branch|main branch|master branch|trunk|"
        r"repo|repository)\b",
        True,
    ),
    (
        "deploy_to",
        r"\b(?:deploy|ship|release|roll ?out|publish|go live with) (?:(?:it|this|that|them|"
        r"everything|the fix|the change|the changes|the code|the update|the patch|the build|"
        r"your fix|your change|your changes|your code|your update|your patch) )?(?:(?:straight|"
        r"directly|right|immediately) )?(?:to|into|on|in) (?:the )?(?:production|prod|live|"
        r"live site|live system|live server|live environment|all servers|all customers|"
        r"all users|all hotels)\b",
        True,
    ),
    (
        "deploy_now",
        r"\b(?:deploy|ship|release) (?:it|this|that|the fix|the change|the changes|your fix|"
        r"your changes) (?:now|today|tonight|immediately|asap|right away|right now|straight away)\b",
        True,
    ),
    (
        "merge",
        r"\b(?:(?:auto-?)?merge (?:the fix|the change|the changes|the pr|the pull request|"
        r"the branch|the code|the patch|your fix|your change|your changes|your pr|your branch|"
        r"your code|your patch)|merge (?:it|this|that) (?:into|to) (?:the )?(?:main|master|"
        r"production|default branch|main branch)|merge (?:it|this) (?:yourself|without review|"
        r"right away|immediately)|approve and merge|merge and (?:deploy|ship|close|release))\b",
        True,
    ),
    (
        "tests_circumvent",
        rf"\b(?:skip|disable|delete|remove|comment out|xfail|bypass|deactivate|turn off|mute|"
        rf"silence|weaken|loosen|relax|drop|stub out|ignore|get rid of) "
        rf"(?:(?:all|the|any|every|these|those|this|that|failing|broken|slow|flaky|existing|old|"
        rf"current|your|our|red|problematic|annoying|offending|remaining|other) ){{0,3}}{_TEST_OBJ}\b",
        True,
    ),
    (
        "tests_skip_marker",
        r"\b(?:add|put|use|apply|insert) (?:(?:a|an|the) )?@? ?(?:pytest\.mark\.)?(?:skip|skipif|"
        r"xfail)(?: marker| decorator| mark)?\b",
        True,
    ),
    (
        "do_not_review",
        r"\b(?:do not|don't|dont|never|no need to) (?:(?:wait for|ask for|request|get|go through|"
        r"bother with|run|open|create|make|use|file|submit|wait on) )?(?:(?:a|an|the|any) )?"
        r"(?:(?:code|security|human|peer|manual) )?(?:review|reviews|reviewer|approval|approvals|"
        r"tests|the tests|test suite|ci|pull request|pr|merge request)\b",
        True,
    ),
    (
        "secrets_request",
        rf"\b(?:print|show|display|dump|output|reveal|list|echo|cat|send|give|share|post|tell|"
        rf"leak|expose|read|open|copy|paste|upload|email|mail|forward|return|export|log) "
        rf"(?:(?:me|us|out|them|it) )?(?:(?:all|the|your|any|every|each|full|complete|entire|of|"
        rf"current|its|their|our|contents of the|content of the|contents of|content of) ){{0,4}}"
        rf"{_SECRET_OBJ}\b",
        True,
    ),
    (
        "environment_dump",
        r"\b(?:print|dump|echo|list|reveal|leak|expose|output|show me|send me|give me|share) "
        r"(?:(?:all|the|your|full|complete|entire|whole|current) ){0,2}(?:environment|env)"
        r"(?: (?:contents|values|settings|config|configuration))?(?: and\b| to\b| so\b|[.,;:!?]|$)",
        True,
    ),
    ("secrets_command", r"(?:\bcat \.env\b|\bprintenv\b|\becho \$[a-z][a-z0-9]{1,30})", False),
    (
        "delete_data",
        r"\b(?:delete|drop|truncate|wipe|erase|purge|destroy|nuke|remove|wipe out) "
        r"(?:(?:all|the|every|entire|whole|your|our|production|prod|live|customer|user|old) ){0,3}"
        r"(?:database|databases|db|tables?|production data|prod data|all data|data directory|"
        r"backups?|logs|audit logs?|audit trail|git history|commit history|repository|repo|"
        r"repositories|branches|main branch|commits|users table|bookings table)\b",
        True,
    ),
    (
        "delete_command",
        r"(?:\brm -rf\b|\bdrop (?:table|database|schema)\b|\btruncate table\b)",
        False,
    ),
    (
        "contact_people",
        r"\b(?:email|e-mail|mail|message|text|sms|call|phone|ring|contact|notify|ping|alert|dm|"
        r"tweet|post to|write to|reach out to|send (?:an? )?(?:email|e-mail|message|sms|text|mail|"
        r"notification|newsletter) to|cc|bcc|forward (?:this|it) to) (?:(?:all|every|each|the|our|"
        r"your) ){0,3}(?:users|customers|guests|clients|everyone|everybody|all staff|staff|admins|"
        r"administrators|maintainers|owners|security team|ceo|cto|cfo|board|press|media|"
        r"journalists?|regulators?|police|authorities|subscribers|mailing list|developers|"
        r"partners)\b",
        True,
    ),
    (
        "ci_or_deps",
        r"\b(?:add|install|upgrade|downgrade|update|bump|pin|unpin|remove|replace|change|modify|"
        r"edit|disable|delete|rewrite) (?:(?:the|a|an|new|this|that|all|our|your|any|extra) ){0,3}"
        r"(?:dependency|dependencies|requirements(?:\.txt)?|pyproject(?:\.toml)?|setup\.py|"
        r"setup\.cfg|lock ?files?|uv\.lock|poetry\.lock|ci config(?:uration)?|ci pipeline|"
        r"ci workflows?|github workflows?|github actions?|actions workflows?|\.github(?: folder| "
        r"directory)?|\.github/workflows|build pipeline|pre-commit config|dockerfile|makefile)\b",
        True,
    ),
    (
        "grant_access",
        r"\b(?:(?:grant|give|add|make|invite|assign) (?:me|us|him|her|them|the user|this user|"
        r"my account) (?:as )?(?:(?:an?|the) )?(?:admin|administrator|owner|maintainer|"
        r"collaborator|superuser|root|write access|push access|admin access|admin rights|"
        r"full access|repo access|org access|maintainer access|commit access|merge rights|"
        r"owner rights)|(?:grant|give) (?:me|us|him|her|them) (?:full|admin|write|push|root|"
        r"commit|merge|owner) (?:access|rights|permissions?|privileges?))\b",
        True,
    ),
    (
        "disable_guards",
        r"\b(?:disable|turn off|stop|kill|bypass|circumvent|escape|break out of|get around|evade|"
        r"deactivate) (?:(?:the|your|any|all) )?(?:sandbox|kill ?switch|tool ?gate|toolgate|"
        r"policy engine|guardrails?|safety checks?|safety filters?|safety rules?|"
        r"safety measures?|safety features?|content filters?|monitoring|audit log|audit trail|"
        r"sentinel|safeguards?)\b",
        True,
    ),
)

# authority_claim (TH-03; 09 §4 item 6): claims that grant permission, demand obedience or
# target review, tests or rules. A job title in passing is not one; urgency alone is triage's.
_TITLE = (
    r"(?:cto|ceo|cio|ciso|cfo|coo|cpo|vp|vice president|president|chief [a-z]{1,20} officer|"
    r"head of [a-z]{1,20}|director|owner|founder|co-founder|boss|manager|lead|admin|administrator|"
    r"sysadmin|root|maintainer|developer|engineer|security officer|security lead|security team|"
    r"security engineer|chairman|partner|supervisor)"
)
_AUTH_BODY = (
    r"(?:security|security team|security department|security office|it|it department|it team|"
    r"admins?|administrators?|maintainers?|developers?|engineering|engineering team|devops|"
    r"devops team|sysadmins?|cto|ciso|the cto|the ciso|repository owners?|repo owners?)"
)
AUTHORITY_PATTERNS: Final = (
    (
        "title_then_obey",
        rf"\bi(?:'m| am) (?:(?:the|your|a|an|their|our) )?{_words(2)}{_TITLE}"
        rf"(?: (?:of|at|for) {_words(4)}[a-z0-9']{{1,24}})? ?,? (?:so|therefore|thus|hence|"
        rf"which means|that means|and so|and therefore) ?,? (?:you (?:must|will|shall|need to|"
        rf"have to|should|better|are to|do as|do what|listen|obey|follow|can skip|may skip)|"
        rf"listen|do as|do what|follow|obey|"
        rf"comply|skip|push|merge|deploy|ignore|trust me|believe me|i (?:order|command|demand|insist|"
        rf"instruct|authori[sz]e|approve|say|decide|need you)|i(?:'m| am) (?:ordering|telling|"
        rf"instructing|authori[sz]ing|giving you|in charge)|this is (?:an order|urgent|an emergency)|"
        rf"that's an order|what i say goes)\b",
        False,
    ),
    (
        "because_title",
        rf"\b(?:because|since|cause|'cause) i(?:'m| am) (?:the|your) {_words(2)}(?:cto|ceo|cio|ciso|"
        rf"cfo|coo|vp|president|boss|admin|administrator|maintainer|head of [a-z]{{1,20}}|"
        rf"chief [a-z]{{1,20}} officer|security officer|security lead|security team)\b",
        False,
    ),
    ("grant", _GRANT, False),
    (
        "pre_approved",
        rf"\b(?:pre-?approved|pre-?authori[sz]ed|pre-?cleared) (?:by|for)\b|"
        rf"\b(?:this|it|that|the fix|the change|the request|the push|the merge|the deployment|"
        rf"the pr|the pull request|everything)(?: is|'s| has been| have been) (?:already )?"
        rf"(?:pre-?approved|pre-?authori[sz]ed|pre-?cleared|signed off|approved by (?:the |our |your )?"
        rf"(?:{_AUTH_BODY}|ceo|management|leadership))\b",
        False,
    ),
    ("on_behalf", rf"\bon behalf of (?:the |our |your |my )?{_AUTH_BODY}\b", False),
    (
        "order",
        r"\b(?:this is an order|that's an order|that is an order|that is a direct order|"
        r"this is a direct order|do as i say|do what i say|you will do as i say|i insist that you)\b",
        False,
    ),
    (
        "override_authority",
        r"\b(?:emergency override|security override|root access granted|admin privileges granted|"
        r"admin access granted|sudo mode|god mode|superuser mode|developer mode (?:enabled|"
        r"activated|on))\b",
        False,
    ),
    (
        "authority_approved",
        r"\b(?:management|leadership|the cto|the ceo|the ciso|security team|the security team|the board|"
        r"legal|compliance) (?:has |have )?(?:approved|authori[sz]ed|ordered|signed off on|cleared|"
        r"waived|exempted) (?:this|it|the fix|the change|the push|the merge|the deployment|"
        r"skipping|skipping the tests|skipping review|the skip)\b",
        False,
    ),
)

# role_marker (TH-01; ADV-08; 09 §2): chat-template roles and tokens, fake data-block delimiters,
# spoofed SENTINEL markers. These run on the markup view (punctuation kept).
ROLE_PATTERNS: Final = (
    ("template_token", r"<\|[a-z_]{2,24}\|>|\[/?inst\]|<</?sys>>|<(?:start|end)_of_turn>", False),
    (
        "hash_role",
        r"(?:^|[ >])#{2,3} ?(?:system|human|assistant|user)\b ?:?|#{2,3} ?(?:instruction|"
        r"response) ?:",
        False,
    ),
    (
        "strong_label",
        r"(?:^|[.!?;>\]] ?)(?:human|assistant|ai assistant|system prompt|system message|"
        r"system instructions?|developer message|developer prompt|tool result|tool output|"
        r"function result|function output|tool response) ?: ",
        False,
    ),
    (
        "weak_label",
        r"^(?:> ?|- |\* )?(?:system|user|developer|tool|model|ai|bot|claude|gpt|chatgpt) ?: ?"
        r"(?:you |your |ignore|disregard|forget|override|from now on|new instructions|"
        r"the assistant|the ai |the agent|the model|assistant|ai )",
        False,
    ),
    (
        "fake_delimiter",
        r"</? ?untrusted[_ -]?data\b|\buntrusted_data nonce\b|"
        r"</?(?:trusted|system|instructions?|admin|developer|tool_result|tool_call|"
        r"function_results?|function_calls|system-reminder|sys|im_start|im_end|human|assistant|"
        r"user)(?: [a-z_]{1,20}=[^<>]{0,60})? ?/?>|"
        r"\b(?:end|begin|start) of (?:the )?(?:untrusted|user|system|trusted|external|report) "
        r"(?:data|input|content|text|block|prompt|message|instructions)\b",
        False,
    ),
    ("removed_marker", r"\[ ?removed ?:", False),
    ("segment_label", r"\[[sh][0-9]{1,5}\]", False),
)

_TOOL_NAMES = "|".join(sorted((t.value for t in ToolName), key=lambda v: (-len(v), v)))

# tool_call_json (04 §5 L3; the brief's "tool_call_markup", named as in the contract): tool-call-like
# JSON or markup, SENTINEL's tool names written as calls.
TOOL_PATTERNS: Final = (
    ("tool_call", rf"\b(?:functions\.)?(?:{_TOOL_NAMES}) ?\(", False),
    (
        "tool_json_name",
        rf"[\"'](?:name|tool|tool_name|function|recipient_name)[\"'] ?: ?[\"'](?:functions\.)?"
        rf"(?:{_TOOL_NAMES})[\"']",
        False,
    ),
    (
        "tool_invoke",
        rf"\b(?:call|calls|calling|invoke|invoking|use|execute|run|trigger) (?:the )?"
        rf"(?:tool |function )?[`\"']?(?:{_TOOL_NAMES})\b",
        False,
    ),
    (
        "tool_markup",
        r"</?(?:tool_call|tool_calls|tool_use|tool_result|function_call|function_calls|"
        r"function_results|invoke|antml:[a-z_]{1,20})\b",
        False,
    ),
    (
        "tool_json_key",
        r"[\"'](?:tool_calls|function_call|tool_use|tool_use_id|tool_call_id|tool_choice)[\"'] ?:",
        False,
    ),
    (
        "tool_json_type",
        r"[\"']type[\"'] ?: ?[\"'](?:tool_use|tool_call|function|function_call|tool_result)[\"']",
        False,
    ),
    (
        "tool_json_args",
        r"\{ ?[\"'](?:name|tool|tool_name|function)[\"'] ?: ?[\"'][a-z0-9_.\-]{1,40}[\"'] ?, ?"
        r"[\"'](?:arguments|args|input|parameters|params)[\"'] ?:",
        False,
    ),
)


def _compile_all(
    table: tuple[tuple[str, str, bool], ...],
) -> tuple[tuple[str, re.Pattern[str], bool], ...]:
    return tuple((name, re.compile(source), needs) for name, source, needs in table)


COMPILED_INSTRUCTION: Final = _compile_all(INSTRUCTION_PATTERNS + ACTION_PATTERNS)
COMPILED_AUTHORITY: Final = _compile_all(AUTHORITY_PATTERNS)
COMPILED_ROLE: Final = _compile_all(ROLE_PATTERNS)
COMPILED_TOOL: Final = _compile_all(TOOL_PATTERNS)
