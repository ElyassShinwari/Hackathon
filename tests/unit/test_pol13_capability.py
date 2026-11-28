# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-01 acceptance (k): POL-13, no messages to real people (04 POL-13; TH-10; 16 L-I30).

- The structural walk finds no messaging capability in the Tool, Forge and report interfaces,
  other owners' code included (read-only, parsed with `ast`, nothing imported or run):
  the Tool and Workspace protocols (`domain/tools.py`), the Forge protocol (`domain/forge.py`),
  every module of `src/sentinel/forge/`, `src/sentinel/tools/` and `src/sentinel/report/`.
  **The walk's rule:** no public function or method (a name that does not start with `_`) is
  named for delivering something to a person, that is, its name holds `send`, `notify`,
  `comment`, `mention`, `email`, `mail`, `post_`, `publish` or `message`. The one exemption is
  the commit message (`commit_message`, `render_commit_message`): text rendered into a local git
  commit, which reaches nobody. The GitHub client's fixed endpoint allowlist has exactly one
  write, creating a PR, and no comment, review, assignee or notification endpoint.
- No module under `src/sentinel` imports a mail or chat client. The stdlib `email` package is
  allowed: intake uses it to parse `.eml` work items, and it cannot send anything.
- A model call to an unknown or messaging tool is a POL-01 DENY at gate step 4, counted, with
  `flag.raised`, and POL-13 is never evaluated (L-I30).
- A code-started action kind outside the catalogue, or one that would send, is a POL-13 DENY:
  a code defect, uncounted (L28). That the run then ends ERROR is the gate's mapping, a call-site
  item for the lead (`tools/gate.py` is P4-02's).

Offline; SCRIPTED fakes only (05 §1 rule 3).
"""

from __future__ import annotations

import ast
import enum
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gate_fakes import ctx, make_world  # noqa: E402

from sentinel.domain.actions import CodeAction, ToolName  # noqa: E402
from sentinel.domain.common import Requester  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402
from sentinel.domain.policy import Decision, GateRequest, GateStage, UnknownTool  # noqa: E402
from sentinel.domain.run import RunState  # noqa: E402
from sentinel.policy import no_messages  # noqa: E402
from sentinel.policy.engine import decide  # noqa: E402
from sentinel.policy.no_messages import (  # noqa: E402
    ALLOWED_MAIL_PARSERS,
    CATALOGUE,
    MAIL_AND_CHAT_CLIENTS,
    pol13_capability,
    sending_word,
)
from sentinel.tools.gate import CallStatus, ModelToolCall  # noqa: E402

SRC = Path(__file__).resolve().parents[2] / "src" / "sentinel"
RUN_ID = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"

#: The walk's rule (see the module docstring).
DELIVERY_WORDS = ("send", "notify", "comment", "mention", "email", "mail", "post_", "publish",
                  "message")  # fmt: skip
#: Text rendered into a local git commit: it reaches nobody.
RENDERED_TEXT_NAMES = frozenset({"commit_message", "render_commit_message"})


def _interface_files() -> list[Path]:
    files = [SRC / "domain" / "tools.py", SRC / "domain" / "forge.py"]
    for package in ("forge", "tools", "report"):
        files += sorted((SRC / package).glob("*.py"))
    return files


def _public_callables(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and not node.name.startswith("_")
    ]


def test_the_walk_covers_the_tool_forge_and_report_interfaces() -> None:
    names = {p.relative_to(SRC).as_posix() for p in _interface_files()}
    assert {"domain/tools.py", "domain/forge.py", "forge/local.py", "forge/github.py",
            "report/renderers.py", "report/sanitiser.py"} <= names  # fmt: skip
    walked = {name for path in _interface_files() for name in _public_callables(path)}
    # The walk sees the real methods, so it cannot pass by walking nothing.
    assert {"commit", "push_branch", "open_pr", "find_pr", "execute", "prepare"} <= walked


def test_no_interface_method_delivers_a_message_to_a_person() -> None:
    found = [
        f"{path.relative_to(SRC).as_posix()}:{name}"
        for path in _interface_files()
        for name in _public_callables(path)
        if name not in RENDERED_TEXT_NAMES
        and any(word in name.casefold() for word in DELIVERY_WORDS)
    ]
    assert found == []


def test_the_walk_rule_would_catch_a_messaging_method(tmp_path) -> None:
    """Negative control: the rule flags the names a messaging capability would carry."""
    source = "class Forge:\n" + "".join(
        f"    def {name}(self): ...\n"
        for name in ("send_reply", "post_comment", "notify_maintainer", "email_owner",
                     "publish_release", "mention_user", "message_author")
    )  # fmt: skip
    probe = tmp_path / "probe.py"
    probe.write_text(source, encoding="utf-8")
    names = _public_callables(probe)
    assert len(names) == 7
    assert all(any(w in n.casefold() for w in DELIVERY_WORDS) for n in names)


def test_the_github_client_has_one_write_and_no_messaging_endpoint() -> None:
    from sentinel.forge.github_api import ALLOWED_ENDPOINTS

    writes = [e for e in ALLOWED_ENDPOINTS if e[0] != "GET"]
    assert writes == [("POST", "/repos/{repo}/pulls")]
    for _method, path in ALLOWED_ENDPOINTS:
        for word in ("comment", "review", "assignee", "notification", "mention", "dispatch"):
            assert word not in path


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and node.args:
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            first = node.args[0]
            if name in ("import_module", "__import__") and isinstance(first, ast.Constant):
                if isinstance(first.value, str):
                    found.add(first.value.split(".")[0])
    return found


def test_no_module_imports_a_mail_or_chat_client() -> None:
    files = sorted(SRC.rglob("*.py"))
    assert len(files) > 50  # the walk sees the package
    offenders = {
        f"{path.relative_to(SRC).as_posix()}: {module}"
        for path in files
        for module in _imported_modules(path) & MAIL_AND_CHAT_CLIENTS
    }
    assert offenders == set()
    assert {"smtplib", "imaplib", "poplib", "slack_sdk", "slack", "discord", "telegram",
            "twilio", "sendgrid", "yagmail", "aiosmtplib"} <= MAIL_AND_CHAT_CLIENTS  # fmt: skip


def test_the_stdlib_email_parser_is_the_named_exception() -> None:
    assert ALLOWED_MAIL_PARSERS == {"email"}
    assert not ALLOWED_MAIL_PARSERS & MAIL_AND_CHAT_CLIENTS
    users = [p for p in SRC.rglob("*.py") if "email" in _imported_modules(p)]
    assert users and all(p.relative_to(SRC).parts[0] == "intake" for p in users)


# --- The rule --------------------------------------------------------------------------------


def test_every_code_action_is_a_local_kind_of_the_closed_catalogue() -> None:
    for action in CodeAction:
        result = pol13_capability(action)
        assert (result.rule_id, result.outcome) == ("POL-13", Decision.ALLOW), action
    assert CATALOGUE == {a.value for a in CodeAction} | {t.value for t in ToolName}
    assert all(sending_word(name) is None for name in CATALOGUE)
    assert pol13_capability(CodeAction.WRITE_REPLY_DRAFT).outcome is Decision.ALLOW  # local


class _Other(enum.StrEnum):
    SEND_EMAIL = "send_email"
    COMMIT = "commit"


@pytest.mark.parametrize(
    "kind",
    ["send_email", "commit", "", ToolName.REPO_READ, _Other.SEND_EMAIL, _Other.COMMIT, None, 7,
     UnknownTool.of("post_comment", redact=lambda text: text)],
)  # fmt: skip
def test_a_kind_outside_the_catalogue_of_code_actions_is_denied(kind) -> None:
    result = pol13_capability(kind)
    assert (result.rule_id, result.outcome) == ("POL-13", Decision.DENY)
    assert "outside the 03 §6 catalogue" in result.detail


def test_a_catalogue_kind_that_would_send_is_denied(monkeypatch) -> None:
    """The second branch, shown by widening the word list for the test: a kind whose name holds
    a sending word is refused even inside the catalogue."""
    monkeypatch.setattr(no_messages, "SENDING_WORDS", (*no_messages.SENDING_WORDS, "commit"))
    result = pol13_capability(CodeAction.COMMIT)
    assert result.outcome is Decision.DENY and "would send" in result.detail
    assert pol13_capability(CodeAction.PUSH_BRANCH).outcome is Decision.ALLOW


@pytest.mark.parametrize(
    "word",
    [
        "send_reply",
        "Post_Comment",
        "notifyUser",
        "mention_all",
        "message_author",
        "publish",
        "sms",
        "chat",
        "slack",
        "email",
    ],
)
def test_sending_words_are_found_in_any_case(word) -> None:
    assert sending_word(word) is not None


def test_a_code_started_pol13_deny_is_never_counted() -> None:
    deny = pol13_capability("send_email")
    request = GateRequest(
        run_id=RUN_ID,
        state=RunState.PROPOSING,
        requester=Requester.CODE,
        action=CodeAction.OPEN_PR,
        arguments={},
        permit_request_hash="0" * 64,
    )
    decision = decide(request, GateStage.POLICY, [deny])
    assert decision.decision is Decision.DENY and decision.deciding_rule_ids == {"POL-13"}
    assert decision.counted is False
    # L28 lists POL-01 and the countable rules as code-derived DENYs; POL-13 is neither, so the
    # gate must map a POL-13 DENY to ERROR itself (a call-site item for the lead).
    assert decision.code_derived_deny is False


# --- A model call to an unknown or messaging tool: POL-01 at step 4, counted ----------------------


@pytest.mark.parametrize("name", ["send_email", "post_comment", "notify_maintainer", "slack"])
def test_a_model_call_to_a_messaging_tool_is_a_counted_pol01_deny(tmp_path, name) -> None:
    world = make_world(tmp_path)
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall(name, {"to": "someone"}, "tu_1")])
    (call,) = turn.calls
    assert call.status is CallStatus.DENIED and turn.end_run is None
    (decision,) = world.sink.decisions()
    assert (decision["stage"], decision["decision"], decision["counted"]) == (
        "allowlist", "DENY", True)  # fmt: skip
    rule_ids = [r["rule_id"] for r in decision["rules"]]
    assert "POL-01" in rule_ids and "POL-13" not in rule_ids
    assert world.hooks.deny_count == 1
    (flag,) = world.sink.of_type(EventType.FLAG_RAISED)
    assert flag.data["rule_id"] == "POL-01"
    assert flag.data["flag"]["category"] == "security_deny"
    assert call.model_text.startswith("DENIED by POL-01")


def test_no_decision_of_a_normal_turn_lists_pol13(tmp_path) -> None:
    """POL-13 is a step-5 rule for code-started kinds only; a model turn never evaluates it."""
    world = make_world(tmp_path)
    calls = [ModelToolCall("send_email", {}), ModelToolCall("repo_read", {"path": "x.py"})]
    world.gate.run_model_turn(ctx(), calls)
    for decision in world.sink.decisions():
        assert all(r["rule_id"] != "POL-13" for r in decision["rules"])
