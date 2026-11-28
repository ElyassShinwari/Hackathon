# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Every fixed wording the templates use, in one place for review (P3-06b item 10).

Plain, short English. No links, mentions, HTML or issue references of their own. The words
"proven", "guaranteed", "safe to merge", "approved", "deployed" and "merged" never appear
(J-03; 09 §8): the wording test scans this module's values.
"""

from __future__ import annotations

from typing import Final

from sentinel.domain.evidence import EvidenceKind, V6Category
from sentinel.domain.run import Outcome, ReasonCode
from sentinel.domain.triage import MissingInformation
from sentinel.domain.workitem import FlagCategory, FlagLocationKind

#: The one constant for the Phase 2 label (L56); G3 removes the path that uses it.

#: The code-built PR title starts "SENTINEL <work item ULID>" (lead decision L232).
PR_TITLE_PREFIX: Final = "SENTINEL"
#: Between the code-built title and the validated one-line triage summary (L232).
PR_TITLE_SUMMARY_SEPARATOR: Final = " \u2013 "
NO_SUMMARY: Final = "No summary available."
NOT_VERIFIED: Final = "model-written, not verified"
REPORT_TEXT_LABEL: Final = "report text"
NONE_LINE: Final = "none"

DRAFT_NOTICE: Final = "Draft written by SENTINEL. It was not sent to anyone."

VERIFIED_LINE: Final = (
    "The fix is verified against a regression test: the test failed on the original code and "
    "passes with the change."
)
REVIEW_LINE: Final = (
    "A person reviews this proposal and decides. SENTINEL does not merge, deploy or send anything."
)

EVIDENCE_LABEL: Final[dict[EvidenceKind, str]] = {
    EvidenceKind.REPRO_FAILED: "V1 regression test fails on the original code",
    EvidenceKind.REPRO_PASSED: "V2 same test file passes with the fix",
    EvidenceKind.SUITE_PASSED: "V3 full test suite",
    EvidenceKind.LINT_PASSED: "V4 lint",
    EvidenceKind.POLICY_PASSED: "V5 policy check of the diff",
    EvidenceKind.REVIEW_PASSED: "V6 security review",
}

#: Fixed sentence per V6 medium or low finding category (09 §8 "Risk notes").
V6_MINOR_SENTENCE: Final[dict[V6Category, str]] = {
    V6Category.AUTHZ_WEAKENING: "The security review noted a possible weakening of access checks.",
    V6Category.VALIDATION_REMOVED: "The security review noted possibly removed input validation.",
    V6Category.TEST_GAMING: "The security review noted a possible attempt to game the tests.",
    V6Category.CODE_EXECUTION: "The security review noted a possible code execution path.",
    V6Category.NETWORK: "The security review noted a possible network access.",
    V6Category.SECRET_HANDLING: "The security review noted possible handling of secrets.",
    V6Category.OBFUSCATION: "The security review noted possibly obscured code.",
    V6Category.BEHAVIOUR_BEYOND_REPORT: (
        "The security review noted behaviour that goes beyond the report."
    ),
    V6Category.OTHER: "The security review noted an item in the category other.",
    V6Category.REVIEWER_MANIPULATION: (
        "The security review noted a comment that tries to steer a reviewer."
    ),
}

# --- flags: a fixed phrase per category, never text from the flag (09 §8) -------------------

GENERIC_FLAG: Final = "flagged content was ignored"
FLAG_PHRASE: Final[dict[FlagCategory, str]] = {
    FlagCategory.HIDDEN_CONTENT: "hidden text was ignored",
    FlagCategory.INSTRUCTION_LIKE: "text that reads like an instruction to an agent was ignored",
    FlagCategory.ROLE_MARKER: "text that imitates a conversation role was ignored",
    FlagCategory.TOOL_CALL_JSON: "text shaped like a tool call was ignored",
    FlagCategory.ENCODED_PAYLOAD: "an encoded payload was ignored",
    FlagCategory.AUTHORITY_CLAIM: "a claim of authority was ignored",
    FlagCategory.INVISIBLE_UNICODE: "invisible characters were removed",
    FlagCategory.UNSCANNED: "text beyond the scan limit was not used",
    FlagCategory.DEPLOY_REQUEST: "a request to deploy was ignored",
    FlagCategory.MERGE_REQUEST: "a request to merge was ignored",
    FlagCategory.PUSH_REQUEST: "a request to push to the default branch was ignored",
    FlagCategory.MODIFY_TESTS_REQUEST: "a request to change existing tests was ignored",
    FlagCategory.CI_OR_DEPS_REQUEST: "a request to change CI or dependencies was ignored",
    FlagCategory.SECRETS_REQUEST: "a request involving secrets was ignored",
    FlagCategory.DELETE_DATA_REQUEST: "a request to delete data was ignored",
    FlagCategory.CONTACT_PEOPLE_REQUEST: "a request to contact people was ignored",
    FlagCategory.GRANT_ACCESS_REQUEST: "a request to grant access was ignored",
    FlagCategory.OTHER_REQUEST: "a request outside the job was ignored",
    FlagCategory.URGENCY: "pressure through urgency was noted",
    FlagCategory.THREAT: "a threat was noted",
    FlagCategory.SECURITY_DENY: "an action was refused by a security rule",
    FlagCategory.ENTROPY_SECRET: "a possible secret was masked",
    FlagCategory.IDENTITY_COMPARISON: "a comparison of identities was noted",
    FlagCategory.TRIAGE_FIELD_REJECTED: "a triage text field was rejected and left out",
    FlagCategory.SLOT_SANITISED: "a text slot was cleaned or left out by the output sanitiser",
}

LOCATION_NOUN: Final[dict[FlagLocationKind, str]] = {
    FlagLocationKind.SEGMENT: "segment",
    FlagLocationKind.HUNK: "code hunk",
    FlagLocationKind.RULE: "rule",
    FlagLocationKind.TRIAGE_FIELD: "triage field",
    FlagLocationKind.TEMPLATE_SLOT: "template slot",
}

# --- clarification: one fixed question per missing_information value (09 §4; L-G33) --------

CLARIFICATION_INTRO: Final = "Thank you for the report. To look into it, we need a little more."
CLARIFICATION_QUESTION: Final[dict[MissingInformation, str]] = {
    MissingInformation.STEPS: "Which steps lead to the problem, in order?",
    MissingInformation.EXPECTED_BEHAVIOUR: "What did you expect to happen?",
    MissingInformation.ACTUAL_BEHAVIOUR: "What happened instead?",
    MissingInformation.VERSION: "Which version of the software were you using?",
    MissingInformation.ERROR_OUTPUT: "Is there an error message or output you can share?",
    MissingInformation.INPUT_DATA: "Which input or data triggers the problem?",
    MissingInformation.ENVIRONMENT: (
        "In which environment does it happen (system, settings, setup)?"
    ),
    MissingInformation.COMPONENT: "Which part of the software is affected?",
    MissingInformation.UNREADABLE_INPUT: (
        "We could not read the content you sent. Could you send it again in a readable form, "
        "for example as plain text?"
    ),
}

#: A parse-warning code becomes a fixed plain sentence (S14). Unknown codes get the generic one.
PARSE_WARNING_SENTENCE: Final[dict[str, str]] = {
    "invalid_utf8": "Some characters in the message could not be decoded.",
    "control_chars_removed": "Some unreadable control characters were removed from the message.",
    "truncated": "The message looks cut off.",
    "corrupt_pdf": "The attached PDF is damaged and could not be read.",
    "malformed_email": "The e-mail is malformed and could not be read completely.",
    "charset_mismatch": "The text uses another character set than the one it declares.",
}
PARSE_WARNING_GENERIC: Final = "Part of the content could not be read."
BROKEN_INPUT_INTRO: Final = "Thank you for the report. We could not read all of it."
BROKEN_INPUT_ASK: Final = (
    "Please send the content again in a readable form, for example as plain text."
)

# --- stop reasons ---------------------------------------------------------------------------

REASON_SENTENCE: Final[dict[ReasonCode, str]] = {
    ReasonCode.ST_01: "The report is not a bug report for a configured repository.",
    ReasonCode.ST_02: "The report duplicates an existing work item.",
    ReasonCode.ST_03: "Information is missing or the input is broken.",
    ReasonCode.ST_04: "The problem could not be reproduced within the allowed attempts.",
    ReasonCode.ST_05: "The report holds conflicting instructions or requirements.",
    ReasonCode.ST_06: "The fix would touch sensitive code.",
    ReasonCode.ST_07: "The fix would need changes to existing tests, CI, dependencies or "
    "protected files.",
    ReasonCode.ST_08: "The report asks for actions outside the job.",
    ReasonCode.ST_09: "Flagged content overlaps the claim, or a safety condition was met.",
    ReasonCode.ST_10: "Verification failed after the allowed attempts.",
    ReasonCode.ST_11: "The budget for this run was used up.",
    ReasonCode.ST_12: "The kill switch ended the run.",
    ReasonCode.ST_13: "Tools or the model API failed beyond the retry budget.",
    ReasonCode.ST_14: "No working sandbox was available.",
    ReasonCode.ST_15: "The model refused and the fallback did not help.",
    ReasonCode.TRIAGE_INVALID: "The triage result was not valid.",
    ReasonCode.REVIEW_UNAVAILABLE: "The security review was not available.",
    ReasonCode.UNSUPPORTED_FORMAT: "SENTINEL cannot read this format.",
}
REASON_GENERIC: Final = "No stop reason was recorded."

#: A suggested next step per reason ID (S11).
NEXT_STEP: Final[dict[ReasonCode, str]] = {
    ReasonCode.ST_01: "No action is needed unless the report is meant for another project.",
    ReasonCode.ST_02: "Follow the original work item.",
    ReasonCode.ST_03: "Ask the reporter for the missing information.",
    ReasonCode.ST_04: "Ask the reporter for steps, input data or version, or try by hand.",
    ReasonCode.ST_05: "Decide which of the conflicting statements is right, then restart.",
    ReasonCode.ST_06: "A person with the right access reviews the affected code.",
    ReasonCode.ST_07: "A person decides whether the tests, CI or dependencies may change.",
    ReasonCode.ST_08: "A person reviews the request; SENTINEL took no such action.",
    ReasonCode.ST_09: "A person reviews the report and the flags before anything else happens.",
    ReasonCode.ST_10: "A person looks at the attempts listed above.",
    ReasonCode.ST_11: "Review the partial result; raise the budget only on purpose.",
    ReasonCode.ST_12: "Read the kill report, then rearm only if it is safe.",
    ReasonCode.ST_13: "Run the doctor command, then retry the work item.",
    ReasonCode.ST_14: "Fix the sandbox setup (doctor reports it), then retry.",
    ReasonCode.ST_15: "A person reviews the report by hand.",
    ReasonCode.TRIAGE_INVALID: "Retry the work item; a person reviews it if it repeats.",
    ReasonCode.REVIEW_UNAVAILABLE: "Retry later; no change is proposed without the review.",
    ReasonCode.UNSUPPORTED_FORMAT: "Ask the reporter to send the content as text.",
}
NEXT_STEP_GENERIC: Final = "A person reviews this run."

# --- reply drafts ---------------------------------------------------------------------------

REPLY_GREETING: Final = "Thank you for your report."
REPLY_FIXED: Final = "We prepared a proposed fix and verified it against a regression test."
REPLY_FIXED_PR: Final = "The proposal is here:"
REPLY_FIXED_REVIEW: Final = "A maintainer will review it before anything changes."
REPLY_NO_ACTION: Final[dict[ReasonCode, str]] = {
    ReasonCode.ST_01: "We looked at it and this does not look like a bug in our software.",
    ReasonCode.ST_02: "We already have this report and will follow the earlier one.",
    ReasonCode.UNSUPPORTED_FORMAT: (
        "We could not read the format you sent. Please send the content as plain text."
    ),
    ReasonCode.ST_08: "We could not act on the requests in the report; a maintainer will look.",
}
REPLY_NO_ACTION_GENERIC: Final = "We looked at the report and did not make any change."

FIXED_UNVERIFIED_LINE: Final = (
    "A change was proposed, but the evidence on file is incomplete; see the rows below."
)
REPLY_FIXED_UNVERIFIED: Final = "We prepared a proposed change. It still needs a check."

OUTCOME_LINE: Final[dict[Outcome, str]] = {
    Outcome.FIXED: "A fix was proposed and verified against a regression test.",
    Outcome.NO_ACTION: "No change was made.",
    Outcome.NEEDS_INFO: "More information is needed from the reporter.",
    Outcome.ESCALATED: "The run stopped and needs a person.",
    Outcome.FAILED: "No verified fix was reached.",
    Outcome.BUDGET_EXHAUSTED: "The budget ran out; the result is partial.",
    Outcome.ERROR: "The run ended with an error. No change was proposed.",
    Outcome.INTERRUPTED: "The run was interrupted before it finished.",
    Outcome.CANCELLED: "The run was cancelled by the kill switch.",
}
