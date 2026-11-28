# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-LC2: the second batch of additive contract changes (14 L196). Each new value, field and type
gets a valid example and a rejection; every existing shape keeps validating unchanged."""

from __future__ import annotations

import pytest
from domain_examples import INTAKE_REFUSED, ITEM_ID, LEDGER_ENTRY, OID, RUN_ID, TREE, example
from pydantic import ValidationError

from sentinel.domain import events, evidence, grammars, policy, workitem
from sentinel.domain.actions import (
    CODE_ACTIONS_BY_STATE,
    PERMIT_ACTIONS,
    WRITE_ACTIONS,
    CodeAction,
)
from sentinel.domain.common import Actor, Requester, request_hash
from sentinel.domain.evidence import REPLY_DRAFT_MAX_CHARS, LedgerAction, ReplyDraftRequest
from sentinel.domain.run import RunState

DRAFT = CodeAction.WRITE_REPLY_DRAFT


def _draft(**update) -> ReplyDraftRequest:
    return ReplyDraftRequest.model_validate({**example(ReplyDraftRequest), **update})


# --- 1. `write_reply_draft`: REPORTING and ENDED, with a permit (L-G14, L18, POL-13, L228) --------


def test_write_reply_draft_matches_the_ledger_action() -> None:
    assert DRAFT.value == "write_reply_draft" == LedgerAction.WRITE_REPLY_DRAFT.value


def test_write_reply_draft_is_allowed_in_reporting_and_ended_only() -> None:
    allowed_in = {state for state, actions in CODE_ACTIONS_BY_STATE.items() if DRAFT in actions}
    assert allowed_in == {RunState.REPORTING, RunState.ENDED}
    # Additive: REPORTING keeps RELEASE; ENDED offers nothing else.
    assert CODE_ACTIONS_BY_STATE[RunState.REPORTING] == frozenset({CodeAction.RELEASE, DRAFT})
    assert CODE_ACTIONS_BY_STATE[RunState.ENDED] == frozenset({DRAFT})


def test_write_reply_draft_needs_a_permit_bound_to_the_typed_request() -> None:
    assert DRAFT in PERMIT_ACTIONS
    assert DRAFT not in WRITE_ACTIONS  # the text is in the request hash, not a content binding
    request = _draft()
    binding = policy.binding_for(DRAFT, request)
    assert binding.run_id == RUN_ID and binding.args_hash == request_hash(request)
    assert binding.content_sha256 is None and binding.pre_image_sha256 is None
    with pytest.raises(ValidationError):  # a non-write permit carries no content binding
        policy.PermitBinding.model_validate({**binding.model_dump(), "content_sha256": "a" * 64})


def test_the_request_hash_binds_the_path_and_the_full_text() -> None:
    base = request_hash(_draft())
    assert request_hash(_draft()) == base  # canonical: the same request, the same hash
    changed = (
        {"text": example(ReplyDraftRequest)["text"] + "x"},
        {"path": "other.md"},
        {"work_item_id": RUN_ID},
        {"run_id": ITEM_ID},
    )
    assert all(request_hash(_draft(**update)) != base for update in changed)


def test_a_code_gate_request_for_the_draft_carries_its_permit_hash() -> None:
    fields = {
        "run_id": RUN_ID,
        "state": "ENDED",
        "requester": Requester.CODE,
        "action": DRAFT,
        "arguments": {"path": example(ReplyDraftRequest)["path"]},
    }
    gate_request = policy.GateRequest.model_validate(
        {**fields, "permit_request_hash": request_hash(_draft())}
    )
    assert gate_request.action is DRAFT
    with pytest.raises(ValidationError, match="permit hash"):
        policy.GateRequest.model_validate(fields)
    with pytest.raises(ValidationError):  # the model can never request it
        policy.GateRequest.model_validate(
            {**fields, "requester": "model", "model_supplied": ["path"]}
        )


def test_the_draft_is_a_real_action_name_for_unknown_tool_sanitising() -> None:
    with pytest.raises(ValidationError):
        policy.UnknownTool(name="write_reply_draft", sanitised=True, requested_chars=20)


@pytest.mark.parametrize(
    "path",
    [
        "reply_draft.md",
        f"{RUN_ID}.reply_draft.md",
        f"{RUN_ID}.clarification_draft.md",
        f"drafts/{RUN_ID}/reply.md",
        "a/b/c/d.md",
    ],
)
def test_draft_paths_accepted(path: str) -> None:
    assert _draft(path=path).path == path


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/abs/reply.md",  # absolute
        "../reply.md",  # traversal
        "a/../reply.md",
        "./reply.md",
        ".reply.md",  # hidden
        "-reply.md",  # option form
        "a//reply.md",
        "a\\reply.md",
        "reply.md\n",  # full match only (L135)
        " reply.md",
        "reply.MD",
        "reply.txt",
        "reply",
        "STOP",  # control files of the data directory
        "instance_id",
        "sentinel.db",
        "traces/system.jsonl",
        "traces/system.jsonl.lock",
        "a/b/c/d/e.md",  # at most four parts
        "réply.md",  # ASCII only
        "x" * 101 + ".md",  # a part is at most 100 characters before `.md`
    ],
)
def test_draft_paths_refused(path: str) -> None:
    with pytest.raises(ValidationError):
        _draft(path=path)


def test_draft_path_is_capped_at_255_characters() -> None:
    part = "p" * 99
    path = f"{part}/{part}/{part}.md"  # matches the grammar but is 302 characters long
    assert grammars.matches(grammars.DRAFT_PATH_RE, path)
    with pytest.raises(ValidationError):
        _draft(path=path)


def test_draft_text_cap_is_exact_and_refuses_one_more() -> None:
    assert REPLY_DRAFT_MAX_CHARS == 20_000
    assert len(_draft(text="x" * REPLY_DRAFT_MAX_CHARS).text) == REPLY_DRAFT_MAX_CHARS
    with pytest.raises(ValidationError):
        _draft(text="x" * (REPLY_DRAFT_MAX_CHARS + 1))


def test_every_rendered_draft_fits_the_cap() -> None:
    from sentinel.report.renderers import BODY_CAP

    assert REPLY_DRAFT_MAX_CHARS >= BODY_CAP


@pytest.mark.parametrize(
    "text",
    ["", "   \n\t\n", "a\x00b", "line\r\n", "a\x1b[31mred", "a\x7fb", "a\x85b"],
    ids=["empty", "blank", "nul", "cr", "esc", "del", "c1"],
)
def test_draft_text_refused(text: str) -> None:
    with pytest.raises(ValidationError):
        _draft(text=text)


def test_draft_text_keeps_lf_tab_and_unicode() -> None:
    text = "Thank you.\n\n- item\twith tab\nCafé — ok\n"
    assert _draft(text=text).text == text


def test_draft_request_is_closed_and_immutable() -> None:
    with pytest.raises(ValidationError):
        ReplyDraftRequest.model_validate({**example(ReplyDraftRequest), "send_to": "x"})
    with pytest.raises(ValidationError):
        _draft().text = "changed"  # type: ignore[misc]


# --- 2. `Channel.CI` (13 §2 L68; P3-09) -------------------------------------------------------


def test_ci_channel_value() -> None:
    assert workitem.Channel.CI.value == "ci"
    assert workitem.Channel("ci") is workitem.Channel.CI


def test_a_ci_work_item_validates_without_github_metadata() -> None:
    item = workitem.WorkItem.model_validate({**example(workitem.WorkItem), "channel": "ci"})
    assert item.channel is workitem.Channel.CI and item.github is None
    with pytest.raises(ValidationError):  # GitHub metadata stays github_issue only
        workitem.WorkItem.model_validate(
            {
                **example(workitem.WorkItem),
                "channel": "ci",
                "github": example(workitem.GithubItemMeta),
            }
        )


def test_manager_payloads_take_the_ci_channel() -> None:
    queued = events.ManagerQueuedData.model_validate(
        {**example(events.ManagerQueuedData), "channel": "ci"}
    )
    assert queued.channel is workitem.Channel.CI
    rejected = events.ManagerRejectedData(code="oversize", channel=workitem.Channel.CI)
    assert rejected.channel is workitem.Channel.CI


# --- 3. `IntakeRefusedData.run_id` (P3-09) ---------------------------------------------------


def test_intake_refusal_without_run_id_is_unchanged() -> None:
    refused = events.IntakeRefusedData.model_validate(INTAKE_REFUSED)
    assert refused.run_id is None
    assert "run_id" not in INTAKE_REFUSED  # the existing shape still validates


def test_a_ci_refusal_names_its_run_and_stays_system_scope() -> None:
    data = {**INTAKE_REFUSED, "rule_id": "INTAKE:ci_fork", "reason": "fork", "run_id": RUN_ID}
    refused = events.IntakeRefusedData.model_validate(data)
    assert refused.run_id == RUN_ID
    draft = events.EventDraft(
        scope=events.EventScope.SYSTEM,
        type=events.EventType.INTAKE_REFUSED,
        actor=Actor.SYSTEM,
        summary="intake refused (INTAKE:ci_fork)",
        data=refused.model_dump(mode="json"),
    )
    assert draft.payload() == refused and draft.run_id is None
    with pytest.raises(ValidationError):  # the envelope still carries no run_id (L68)
        events.EventDraft.model_validate({**draft.model_dump(mode="json"), "run_id": RUN_ID})


@pytest.mark.parametrize("bad", ["12345", 12345, RUN_ID.lower(), RUN_ID + "\n", "8" + RUN_ID[1:]])
def test_intake_refusal_run_id_is_a_ulid(bad) -> None:
    with pytest.raises(ValidationError):
        events.IntakeRefusedData.model_validate({**INTAKE_REFUSED, "run_id": bad})


# --- 4. `LedgerEntry.commit_id` and `tree_id` (P3-04b re-check 5) ---------------------------------


def test_ledger_entry_without_commit_and_tree_is_unchanged() -> None:
    entry = evidence.LedgerEntry.model_validate(LEDGER_ENTRY)
    assert entry.commit_id is None and entry.tree_id is None
    assert "commit_id" not in LEDGER_ENTRY and "tree_id" not in LEDGER_ENTRY


@pytest.mark.parametrize(("commit", "tree"), [(OID, TREE), ("d" * 64, "e" * 64), (OID, None)])
def test_ledger_entry_names_its_commit_and_tree(commit, tree) -> None:
    entry = evidence.LedgerEntry.model_validate(
        {**LEDGER_ENTRY, "commit_id": commit, "tree_id": tree}
    )
    assert (entry.commit_id, entry.tree_id) == (commit, tree)
    payload = events.LedgerEventData(entry=entry)
    again = events.LedgerEventData.model_validate_json(payload.model_dump_json())
    assert again == payload


@pytest.mark.parametrize("field", ["commit_id", "tree_id"])
@pytest.mark.parametrize("bad", ["b" * 39, "B" * 40, "b" * 41, "HEAD", "b" * 40 + "\n", ""])
def test_ledger_commit_and_tree_are_full_object_ids(field: str, bad: str) -> None:
    with pytest.raises(ValidationError):
        evidence.LedgerEntry.model_validate({**LEDGER_ENTRY, field: bad})


def test_a_reply_draft_ledger_entry_needs_no_commit() -> None:
    entry = evidence.LedgerEntry.model_validate(
        {
            **LEDGER_ENTRY,
            "action": "write_reply_draft",
            "target": f"{RUN_ID}.reply_draft.md",
            "idempotency_key": f"{ITEM_ID}:write_reply_draft",
        }
    )
    assert entry.action is LedgerAction.WRITE_REPLY_DRAFT and entry.commit_id is None
