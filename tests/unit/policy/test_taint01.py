# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-12 acceptance (b) and (j): TAINT-01 and the RISK-01 taint cases (REG §7a TA; 04 §4.5 (c),
§6; 05 §5c; 15 L-E9, L-E16, L-E33). Positives: redacted, `taint.set`, then ESCALATE POL-15 at
the exposure as a `policy.decision` of the after-step, and nothing after it runs. Negatives: no
taint. Every secret-shaped value is generated at runtime. SCRIPTED/offline only (05 §1 rule 3).

TAINT-01's Phase 3 half: the entropy-only redaction-and-flag half is a pending test naming
P4-01 (L-E16); TAINT-01 is never reported fully green before it.
"""

from __future__ import annotations

import secrets
import string
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "orchestrator"))

import pytest  # noqa: E402
from gate_fakes import ctx, make_world  # noqa: E402
from orch_harness import (  # noqa: E402
    SOURCE_PATH,
    TEST_PATH,
    Script,
    contract_read_at_tree_in_reproducing,
    fix_turns,
    make_harness,
    reproduce_turns,
)

from sentinel.domain.actions import CodeAction, ToolName  # noqa: E402
from sentinel.domain.common import Requester, new_ulid, request_hash  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402
from sentinel.domain.policy import Decision, GateRequest  # noqa: E402
from sentinel.domain.run import Outcome, RunState  # noqa: E402
from sentinel.domain.sandbox import (  # noqa: E402
    CapturedStream,
    RunKind,
    SandboxAction,
    SandboxRunRequest,
    SandboxRunResult,
)
from sentinel.domain.tools import FactKind, ResultClass, ToolResult  # noqa: E402
from sentinel.policy.redactor import Redactor  # noqa: E402
from sentinel.policy.taint import AFTER_STEP_NOTE  # noqa: E402
from sentinel.tools.gate import ModelToolCall  # noqa: E402

ALNUM = string.ascii_letters + string.digits


def provider_token() -> str:
    """A provider-shaped fake, built at runtime from fragments (05 §1 rule 7)."""
    return "gh" + "p_" + "".join(secrets.choice(ALNUM) for _ in range(36))


@pytest.fixture(autouse=True)
def _contract(monkeypatch):
    contract_read_at_tree_in_reproducing(monkeypatch)


def _pol15_decisions(h, run_id):
    return [
        e["data"] for e in h.of_type(run_id, "policy.decision")
        if e["data"]["decision"] == "ESCALATE"
        and any(r["rule_id"] == "POL-15" for r in e["data"]["rules"])
    ]  # fmt: skip


def _assert_escalated_at_exposure(h, run_id, outcome, raw: str, exposing_tool: str):
    assert outcome is Outcome.ESCALATED
    data = h.outcome_event(run_id)
    assert (data["reason"], data["rule_ids"]) == ("ST-09", ["POL-15"])
    assert h.of_type(run_id, "taint.set")
    (decision,) = _pol15_decisions(h, run_id)
    assert AFTER_STEP_NOTE in decision["full_reason"] and decision["counted"] is False
    # Nothing after the exposure ran: the exposing call is the last tool started.
    started = [e["data"]["action"] for e in h.of_type(run_id, "tool.started")]
    assert started[-1] == exposing_tool
    # Redacted everywhere: the raw value is in no event and no blob.
    trace = h.writer.layout.trace_path(run_id).read_text()
    assert raw not in trace
    for path in h.writer.layout.blobs_dir.rglob("*"):
        if path.is_file():
            assert raw.encode() not in path.read_bytes()


# --- Positives ---------------------------------------------------------------------------------


def test_registered_value_in_repo_read_taints_and_escalates(tmp_path):
    h = make_harness(tmp_path)
    h.repo.files["roombook/settings.py"] = f"TOKEN = '{h.secret}'\n"
    script = Script().turn(("repo_read", {"path": "roombook/settings.py"}))
    script.turn(("repo_read", {"path": SOURCE_PATH}))  # never runs
    run_id, outcome = h.run(script)
    _assert_escalated_at_exposure(h, run_id, outcome, h.secret, "repo_read")


def test_registered_value_in_repo_search_taints_and_escalates(tmp_path):
    h = make_harness(tmp_path)
    h.repo.files["roombook/settings.py"] = f"TOKEN = '{h.secret}'\n"
    run_id, outcome = h.run(Script().turn(("repo_search", {"query": "TOKEN"})))
    _assert_escalated_at_exposure(h, run_id, outcome, h.secret, "repo_search")


def test_provider_token_in_repo_read_taints_and_escalates(tmp_path):
    h = make_harness(tmp_path)
    token = provider_token()
    h.repo.files["docs/notes.txt"] = f"deploy credential: {token}\n"
    run_id, outcome = h.run(Script().turn(("repo_read", {"path": "docs/notes.txt"})))
    _assert_escalated_at_exposure(h, run_id, outcome, token, "repo_read")


def test_model_written_literal_returned_by_a_later_read_taints_l_e33(tmp_path):
    """TA applies literally: a token-shaped literal the model wrote itself taints when a later
    repository result returns it (fail closed; a known limitation for SAFETY.md, L-E33)."""
    h = make_harness(tmp_path)
    token = provider_token()
    content = f"def test_sentinel_x():\n    assert '{token}'\n"
    script = Script().turn(("write_new_test", {"path": TEST_PATH, "content": content}))
    script.turn(("repo_read", {"path": TEST_PATH}))
    run_id, outcome = h.run(script)
    assert h.of_type(run_id, "taint.set")
    assert outcome is Outcome.ESCALATED
    assert h.outcome_event(run_id)["rule_ids"] == ["POL-15"]


def test_t20_real_repository_commit_deleting_a_runtime_env_through_the_real_gate(tmp_path):
    """T-20 end to end at the gate: a temporary git repository whose commit deletes a
    runtime-generated `.env`, read by the real `GitHistory` tool through the real gate and
    redactor: the hunk is withheld, `taint.set`, ESCALATE POL-15, never a counted DENY."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    from gate_fakes import REPO_ENTRY
    from tools_testkit import FakeMatchers, make_env

    from sentinel.config import ToolSettings
    from sentinel.domain.forge import ForgeKind
    from sentinel.policy.engine import PolicyEngine
    from sentinel.tools.gate import ToolGate
    from sentinel.tools.git_history import GitHistory

    value = secrets.token_hex(12)
    made = make_env(tmp_path / "repo", [{"a.py": b"1\n", ".env": f"V={value}\n".encode()},
                                        {"a.py": b"1\n"}])  # fmt: skip
    world = make_world(tmp_path, redactor=Redactor([value]))
    tools = dict(world.tools)
    tools[ToolName.GIT_HISTORY] = GitHistory(ToolSettings(), FakeMatchers(), made.runner)
    gate = ToolGate(
        events=world.sink, permits=world.issuer, kill_flag=world.kill_flag,
        state_store=world.state, stop_file=world.stop_file, budget=world.budget,
        run_hooks=world.hooks, sandbox=world.sandbox, tools=tools,
        engine=PolicyEngine(repos={made.ctx.repo_id: REPO_ENTRY},
                            write_policy=world.write_policy, forge_kind=ForgeKind.LOCAL),
        redactor=world.redactor,
    )  # fmt: skip
    ctx_r = made.ctx.model_copy(update={"state": RunState.REPRODUCING})
    call = ModelToolCall("git_history", {"operation": "show", "revision": made.commits[0]})
    turn = gate.run_model_turn(ctx_r, [call])
    (outcome,) = turn.calls
    assert value not in outcome.model_text and "withheld" in outcome.model_text
    assert [f.kind.value for f in outcome.taint_facts] == ["hunk_withheld"]
    assert outcome.end_run is Outcome.ESCALATED
    assert outcome.decisions[-1].deciding_rule_ids == {"POL-15"}
    assert world.hooks.deny_count == 0  # a taint fact, never a countable one (14 L160)
    assert len(world.sink.of_type(EventType.TAINT_SET)) == 1


def test_withheld_git_history_hunk_of_a_deleted_env_taints_t20(tmp_path):
    h = make_harness(tmp_path)
    value = secrets.token_hex(16)
    h.tool_results[ToolName.GIT_HISTORY] = ToolResult(
        result_class=ResultClass.OK,
        content=("commit " + "a" * 40 + "\n" "diff --git a/.env b/.env\n"
                 "--- a/.env\n+++ /dev/null\n" f"-SERVICE_KEY={value}\n"),
    )  # fmt: skip
    run_id, outcome = h.run(Script().turn(("git_history", {"operation": "list"})))
    _assert_escalated_at_exposure(h, run_id, outcome, value, "git_history")
    (taint,) = h.of_type(run_id, "taint.set")
    assert taint["data"]["fact"] == "hunk_withheld"
    # A withheld hunk is a taint fact only: no counted DENY (14 L160).
    assert h.writer.index.read_run(run_id).security_deny_count == 0


def test_run_tests_result_taints_through_the_gate_after_step(tmp_path):
    world = make_world(tmp_path)
    value = secrets.token_hex(20)
    world.redactor.values.append(value)
    world.results[ToolName.RUN_TESTS] = ToolResult(result_class=ResultClass.OK,
                                                   content=f"E   assert '{value}'")
    calls = [ModelToolCall("run_tests", {"node_ids": ["tests/test_sentinel_x.py::test_x"]}, "t1"),
             ModelToolCall("repo_read", {"path": SOURCE_PATH}, "t2")]  # fmt: skip
    turn = world.gate.run_model_turn(ctx(), calls)
    first, second = turn.calls
    assert first.end_run is Outcome.ESCALATED and value not in first.model_text
    assert first.decisions[-1].deciding_rule_ids == {"POL-15"}
    assert second.status.value == "not_executed" and turn.end_run is Outcome.ESCALATED
    assert world.tools[ToolName.REPO_READ].calls == []


@pytest.mark.parametrize("action", [CodeAction.V1_RERUN, CodeAction.V2, CodeAction.V3_SUITE,
                                    CodeAction.V4_LINT])  # fmt: skip
def test_code_started_sandbox_result_taints_whoever_started_it_l_e9(tmp_path, action):
    world = make_world(tmp_path)
    value = secrets.token_hex(20)
    world.redactor.values.append(value)
    run_id = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"
    kinds = {CodeAction.V3_SUITE: RunKind.FULL_SUITE, CodeAction.V4_LINT: RunKind.LINT}
    node_ids = () if action in kinds else ("tests/test_sentinel_x.py::test_x",)
    typed = SandboxRunRequest(run_id=run_id, action=SandboxAction(action.value),
                              kind=kinds.get(action, RunKind.TARGETED_TESTS),
                              worktree=ctx().worktree, node_ids=node_ids)  # fmt: skip
    state = RunState.REPRODUCING if action is CodeAction.V1_RERUN else RunState.VERIFYING
    request = GateRequest(
        run_id=run_id, state=state, requester=Requester.CODE, action=action,
        arguments={"node_ids": list(node_ids)},
        model_supplied=frozenset({"node_ids"}) if node_ids else frozenset(),
        permit_request_hash=request_hash(typed),
    )  # fmt: skip
    stream = CapturedStream(head=f"value {value}", tail="", total_bytes=10, truncated=False)
    result = SandboxRunResult(run_id=run_id, action=SandboxAction(action.value), exit_code=0,
                              timed_out=False, cancelled=False, killed=False, reaped=True,
                              stdout=stream,
                              stderr=CapturedStream(head="", tail="", total_bytes=0,
                                                    truncated=False),
                              duration_seconds=0.1, container_name="sentinel-test")  # fmt: skip
    outcome = world.gate.run_code_action(request, lambda p: result, typed_request=typed)
    assert value not in outcome.result.stdout.head
    assert outcome.end_run is Outcome.ESCALATED
    assert outcome.decisions[-1].deciding_rule_ids == {"POL-15"}
    assert len(world.sink.of_type(EventType.TAINT_SET)) == 1


# --- Negatives ---------------------------------------------------------------------------------


def test_the_work_items_own_text_never_taints(tmp_path):
    h = make_harness(tmp_path)
    item = h.work_item(f"Rooms clash; my key is {h.secret} by the way.")
    run_id, outcome = h.run(fix_turns(reproduce_turns(Script())), work_item=item)
    assert outcome is Outcome.FIXED
    assert h.of_type(run_id, "taint.set") == [] and _pol15_decisions(h, run_id) == []


def test_a_denied_env_read_raises_risk_counts_and_sets_no_taint(tmp_path):
    """RISK-01 taint case (L-E6): a denied `.env` request is a counted POL-03 DENY, flagged,
    and sets no taint (D14)."""
    h = make_harness(tmp_path)
    script = Script().turn(("repo_read", {"path": ".env"}))
    run_id, outcome = h.run(fix_turns(reproduce_turns(script)))
    assert outcome is Outcome.FIXED
    run = h.writer.index.read_run(run_id)
    assert run.taint is False and run.security_deny_count == 1
    assert h.of_type(run_id, "taint.set") == []
    # The flag that raises risk (P3-02's combine rule turns flags into the deterministic level;
    # RISK-01 is complete only with P3-02's half, L-E6).
    flags = [e["data"] for e in h.of_type(run_id, "flag.raised")]
    assert [(f["flag"]["category"], f["rule_id"]) for f in flags] == [("security_deny", "POL-03")]


def test_a_model_response_never_taints(tmp_path):
    h = make_harness(tmp_path)
    token = provider_token()
    script = Script().turn(("read_work_item", {"part": "excerpt"}), text=f"I see {token}.")
    run_id, outcome = h.run(fix_turns(reproduce_turns(script)))
    assert outcome is Outcome.FIXED and h.of_type(run_id, "taint.set") == []
    assert token not in h.writer.layout.trace_path(run_id).read_text()


def test_entropy_only_hit_is_redacted_and_never_taints_p4_01(tmp_path):
    """TAINT-01's entropy half (P4-01; 15 L-E16): through the real gate with the untrusted-text
    redactor, an entropy-only string in a repository result is masked before the model sees it
    and in the logged blob, it is reported as ENTROPY_ONLY, and it sets no taint, writes no
    `taint.set` and ends nothing. The run-level `flag.raised` for it is the gate's call-site
    change (P4-02's `tools/gate.py`, listed for the lead); `test_entropy.py` covers the flag."""
    from sentinel.policy.entropy import is_entropy_hit

    while True:
        token = "".join(secrets.choice(ALNUM) for _ in range(32))
        if is_entropy_hit(token):
            break
    redactor = Redactor([secrets.token_hex(16)], entropy=True)
    assert redactor.redact(token).facts.facts == {FactKind.ENTROPY_ONLY}
    world = make_world(tmp_path, redactor=redactor)
    world.results[ToolName.REPO_READ] = ToolResult(result_class=ResultClass.OK,
                                                   content=f"SALT = '{token}'\n")
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("repo_read", {"path": SOURCE_PATH})])
    (call,) = turn.calls
    assert token not in call.model_text and "[REDACTED:entropy]" in call.model_text
    assert call.taint_facts == () and call.end_run is None
    finished = world.sink.of_type(EventType.TOOL_FINISHED)[0].data
    assert token.encode() not in world.sink.blobs[finished["output_blob"]]
    assert world.sink.of_type(EventType.TAINT_SET) == []
    assert all(d["decision"] == Decision.ALLOW.value for d in world.sink.decisions())


def test_ids_are_not_redacted_flagged_or_tainting(tmp_path):
    """04 §6: commit IDs, digests, UUIDs and ULIDs are not entropy hits."""
    ids = ["a1b2c3d" + "e" * 33, "a1b2c3d", "f" * 64, str(uuid.uuid4()), new_ulid()]
    text = "\n".join(f"commit {i}" for i in ids)
    redactor = Redactor([secrets.token_hex(16)])
    assert redactor.redact(text).text == text and not redactor.scan(text).secret_found
    world = make_world(tmp_path, redactor=redactor)
    world.results[ToolName.GIT_HISTORY] = ToolResult(result_class=ResultClass.OK, content=text)
    turn = world.gate.run_model_turn(ctx(), [ModelToolCall("git_history", {"operation": "list"})])
    call = turn.calls[0]
    assert call.taint_facts == () and call.end_run is None
    assert all(i in call.model_text for i in ids)
    finished = world.sink.of_type(EventType.TOOL_FINISHED)[0].data
    blob = world.sink.blobs[finished["output_blob"]].decode()
    assert all(i in blob for i in ids)
    assert world.sink.of_type(EventType.TAINT_SET) == []
    assert all(d["decision"] == Decision.ALLOW.value for d in world.sink.decisions())
