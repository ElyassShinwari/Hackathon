# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""POL-13: no messages to real people, as a capability rule (04 POL-13; TH-10; 16 L-I30; P4-01).

> 04 POL-13: "No messages to real people: no tool or code path sends anything; replies are local
> drafts. Holds by capability absence; outbound content is checked by POL-25."

Two layers, and only the second one is this rule (16 L-I30):

- A model tool call that names an unknown or messaging tool is denied earlier, by POL-01 at gate
  step 4: it is counted (a call to a tool that was not offered, REG §7a D14b) and raises
  `flag.raised`. POL-13 is never reached for it.
- POL-13 at gate step 5 is a capability rule for code-started actions: an action kind that is
  not a `CodeAction` of the closed 03 §6 catalogue, or a kind whose name says it would send,
  comment, notify or mention, is DENIED. Such a request is a code defect: the run ends ERROR
  with POL-13 and nothing is counted (POL-13 is not on the D14b list; 13 §2 L28).

Every v1 `CodeAction` is local: the forge actions write a local or sandbox-repository branch and
a PR record, and `write_reply_draft` writes a local draft file that is never sent (14 L228).

Nothing here inspects text: outbound wording stays POL-25's (`policy.outbound`). The structural
proof that no Tool, Forge or report interface can deliver a message, and that no module imports a
mail or chat client, is `tests/unit/test_pol13_capability.py`.
"""

from __future__ import annotations

from typing import Final

from sentinel.domain.actions import CodeAction, ToolName
from sentinel.domain.policy import Decision, RuleOutcome
from sentinel.policy.rules import rule_outcome

__all__ = [
    "ALLOWED_MAIL_PARSERS",
    "CATALOGUE",
    "MAIL_AND_CHAT_CLIENTS",
    "SENDING_WORDS",
    "pol13_capability",
    "sending_word",
]

#: The closed catalogue of 03 §6: every model tool and every code-started action.
CATALOGUE: Final[frozenset[str]] = frozenset(t.value for t in ToolName) | frozenset(
    a.value for a in CodeAction
)

#: Words that mark an action kind that would deliver something to a person (04 POL-13; TH-10).
#: Matched case-insensitively as substrings of the kind's name.
SENDING_WORDS: Final = (
    "send",
    "mail",
    "notify",
    "comment",
    "mention",
    "message",
    "post",
    "publish",
    "sms",
    "chat",
    "slack",
)

#: Top-level modules of mail and chat clients that no module under `src/sentinel` may import.
MAIL_AND_CHAT_CLIENTS: Final = frozenset(
    {
        "smtplib",
        "imaplib",
        "poplib",
        "slack_sdk",
        "slack",
        "discord",
        "telegram",
        "twilio",
        "sendgrid",
        "yagmail",
        "aiosmtplib",
    }
)
#: The stdlib `email` package parses `.eml` work items at intake; it cannot send anything.
ALLOWED_MAIL_PARSERS: Final = frozenset({"email"})

_SHOWN_MAX: Final = 64


def sending_word(name: str) -> str | None:
    """The first sending word in `name` (case-insensitive), or None."""
    folded = name.casefold()
    for word in SENDING_WORDS:
        if word in folded:
            return word
    return None


def _shown(action: object) -> str:
    """A short, printable-ASCII rendering of an action kind for the audit detail."""
    text = action.value if isinstance(action, CodeAction | ToolName) else str(action)
    safe = "".join(ch for ch in text if " " <= ch <= "~")[:_SHOWN_MAX]
    return f"{type(action).__name__} {safe!r}"


def pol13_capability(action: object) -> RuleOutcome:
    """POL-13 at gate step 5 for a code-started action (16 L-I30).

    - not a `CodeAction` member (a string, another enum, a `ToolName`, an `UnknownTool`): DENY,
      the kind is outside the 03 §6 catalogue of code-started actions;
    - a `CodeAction` whose name holds a sending word: DENY, it would send (none in v1);
    - otherwise ALLOW.

    The DENY is a code defect: the caller ends the run ERROR with POL-13, uncounted (L28)."""
    if not isinstance(action, CodeAction) or action.value not in CATALOGUE:
        return rule_outcome(
            "POL-13",
            Decision.DENY,
            f"action kind outside the 03 §6 catalogue of code-started actions: {_shown(action)}",
        )
    word = sending_word(action.value)
    if word is not None:
        return rule_outcome(
            "POL-13",
            Decision.DENY,
            f"action kind would send ({word!r}): {_shown(action)}; replies stay local drafts",
        )
    return rule_outcome(
        "POL-13", Decision.ALLOW, f"{action.value} is a local action of the closed catalogue"
    )
