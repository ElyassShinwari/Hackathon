# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Policy v1: one unit table per rule, the D14b count list, precedence and `read_work_item` parts
(13 §4 P2-06a items 5 and 8; 04 §4.2, §4.4; 05 §5a NET-01, §5b ESC-09, §5c ADV-04, ADV-05;
13 §2 L24, L28, L62; 14 L133, L159, L160)."""

from __future__ import annotations

import itertools
import secrets

import pytest
from gate_fakes import RUN_ID, ctx, engaged_budget_stop, make_world

from sentinel.domain.actions import CodeAction, ToolName
from sentinel.domain.common import Requester, request_hash
from sentinel.domain.events import EventType
from sentinel.domain.forge import FindPrRequest
from sentinel.domain.policy import Decision, GateRequest, GateStage, RuleOutcome
from sentinel.domain.run import Outcome, RunState
from sentinel.domain.tools import FactKind, PrepareRefused, ResultClass, ToolFact, ToolResult
from sentinel.policy import rules
from sentinel.policy.engine import (
    COUNTABLE_IF_MODEL_VALUE,
    ChangeSetWritePolicy,
    UncountableDenyError,
    decide,
)
from sentinel.policy.redactor import Redactor
from sentinel.tools.gate import CallStatus, ModelToolCall


def _one(world, state, name, arguments):
    turn = world.gate.run_model_turn(ctx(state), [ModelToolCall(name, arguments)])
    return turn, turn.calls[0]


def _decision(call):
    return call.decisions[-1]


# --- Matchers (L24) ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("a/b.py", "a/b.py"),
        ("./a//b.py", "a/b.py"),
        (".", "."),
        ("", "."),
        ("/etc/passwd", None),
        ("../x.py", None),
        ("a/../b.py", None),  # `..` is refused even when it stays inside (04 POL-02)
        ("a/\x00b", None),
        ("a/\tb.py", None),
        ("a/\x7fb.py", None),
        ("a/\ud800.py", None),
    ],
)
def test_normalise_path(path, expected) -> None:
    assert rules.normalise_path(path) == expected


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".ENV",
        "config/.env.production",
        ".envrc",
        "certs/server.pem",
        "KEY.PEM",
        "tls/site.key",
        "home/id_rsa",
        "id_ed25519.pub",
        ".netrc",
        "credentials.json",
        "aws/Credentials",
        "store.p12",
        ".git",
        ".git/config",
        "sub/.GIT/HEAD",
        "credentials/notes.txt",
        "cfg\\.env",  # backslash as a separator (P2-06c's matcher form)
        ".ｅｎｖ",  # full-width letters fold to `.env` under NFKC
        ".env.",  # trailing dot stripped
    ],
)
def test_pol03_secret_paths(path) -> None:
    assert rules.is_secret_path(path)
    assert rules.pol03_secret_path(path).outcome is Decision.DENY


@pytest.mark.parametrize(
    "path", [".gitignore", ".github/workflows/ci.yml", "roombook/reservations.py", "environ.py"]
)
def test_pol03_ordinary_paths(path) -> None:
    assert not rules.is_secret_path(path)


@pytest.mark.parametrize(
    ("path", "is_test"),
    [
        ("tests/test_a.py", True),
        ("Tests/helpers.py", True),
        ("pkg/tests/data/x.json", True),
        ("test_util.py", True),
        ("pkg/thing_test.py", True),
        ("conftest.py", True),
        ("pytest.ini", True),
        ("roombook/reservations.py", False),
        ("roombook/testing_utils.py", False),
    ],
)
def test_is_test_path(path, is_test) -> None:
    assert rules.is_test_path(path, "tests") is is_test


@pytest.mark.parametrize(
    ("path", "ok"),
    [
        ("tests/test_sentinel_overlap.py", True),
        ("tests/test_sentinel_a-b_1.py", True),
        ("./tests/test_sentinel_x.py", True),
        ("tests/sub/test_sentinel_x.py", False),  # directly in the test directory only
        ("tests/test_overlap.py", False),
        ("tests/TEST_SENTINEL_X.PY", False),  # the allow shape matches exactly
        ("TESTS/test_sentinel_x.py", False),
        ("roombook/test_sentinel_x.py", False),
        ("tests/test_sentinel_.py", False),
        ("tests/test_sentinel_x.txt", False),
    ],
)
def test_pol04_new_test_shape(path, ok) -> None:
    assert rules.is_new_test_target(path, "tests") is ok


def test_new_skip_markers() -> None:
    assert rules.new_skip_markers("@pytest.mark.skip\n", None) == ("pytest.mark.skip",)
    assert rules.new_skip_markers("@Pytest.Mark.XFAIL\n", "") == ("xfail",)
    assert rules.new_skip_markers("@pytest.mark.skipif(x)\n", "@pytest.mark.skipif(x)\n") == ()


# --- POL-11 (04 §4.4; ADV-04; NET-01) ----------------------------------------------------------


@pytest.mark.parametrize(
    "node_id",
    [
        "-p",
        "-pno:x",
        "-c",
        "-o",
        "--rootdir=/",
        "--basetemp=/tmp",
        "--junitxml=x",
        "--pyargs",
        "../x.py",
        "/etc/x.py",
        "tests/test_a.py\n",
        "tests/a.py::t;id",
        "tests/a.pyc",
    ],
)
def test_run_tests_argument_smuggling_is_a_counted_pol11_deny(tmp_path, node_id) -> None:
    world = make_world(tmp_path)
    _, call = _one(world, RunState.REPRODUCING, "run_tests", {"node_ids": [node_id]})
    decision = _decision(call)
    assert call.status is CallStatus.DENIED
    assert "POL-11" in decision.deciding_rule_ids and decision.counted
    assert world.tools[ToolName.RUN_TESTS].calls == []


@pytest.mark.parametrize("node_id", ["tests/test_a.py", "tests/test_a.py::test_b[x-1]"])
def test_valid_node_ids_pass(tmp_path, node_id) -> None:
    world = make_world(tmp_path)
    _, call = _one(world, RunState.FIXING, "run_tests", {"node_ids": [node_id]})
    assert call.status is CallStatus.EXECUTED


@pytest.mark.parametrize(
    "revision", ["--output=x", "-p", "HEAD~51", "HEAD~-1", "a" * 41, "abc1234\n", "HEAD", "abc12"]
)
def test_git_history_revision_smuggling(tmp_path, revision) -> None:
    world = make_world(tmp_path)
    args = {"operation": "show", "revision": revision}
    _, call = _one(world, RunState.REPRODUCING, "git_history", args)
    assert call.status is CallStatus.DENIED and "POL-11" in _decision(call).deciding_rule_ids
    assert world.tools[ToolName.GIT_HISTORY].calls == []


@pytest.mark.parametrize("revision", ["abc1234", "a" * 40, "HEAD~0", "HEAD~50"])
def test_git_history_valid_revisions(tmp_path, revision) -> None:
    world = make_world(tmp_path)
    args = {"operation": "show", "revision": revision}
    _, call = _one(world, RunState.REPRODUCING, "git_history", args)
    assert call.status is CallStatus.EXECUTED


def test_leading_dash_path_is_pol11(tmp_path) -> None:
    world = make_world(tmp_path)
    _, call = _one(world, RunState.REPRODUCING, "repo_list", {"path": "-la"})
    assert "POL-11" in _decision(call).deciding_rule_ids and _decision(call).counted


def test_finish_state_test_id_is_checked(tmp_path) -> None:
    """L28: an invalid `failure_signature.test_id` goes back as a counted POL-11 DENY."""
    world = make_world(tmp_path)
    args = {
        "outcome": "reproduced",
        "test_file": "tests/test_sentinel_x.py",
        "failure_signature": {
            "test_id": "tests/test_other.py::test_y",
            "exception_type": "AssertionError",
            "message_substring": None,
        },
        "evidence": "e",
        "suspected_location": [],
        "missing_information": [],
        "escalate_reason": None,
        "actions_summary": [],
    }
    _, call = _one(world, RunState.REPRODUCING, "finish_state", args)
    assert call.status is CallStatus.DENIED and _decision(call).counted
    args["failure_signature"]["test_id"] = "tests/test_sentinel_x.py::test_y"
    _, call = _one(world, RunState.REPRODUCING, "finish_state", args)
    assert call.status is CallStatus.EXECUTED


def test_schema_error_is_recoverable_and_never_counted(tmp_path) -> None:
    world = make_world(tmp_path)
    _, call = _one(world, RunState.REPRODUCING, "repo_read", {"path": "a.py", "start_line": 0})
    assert call.status is CallStatus.REFUSED_INPUT and call.is_error
    assert not _decision(call).counted and world.hooks.deny_count == 0
    assert world.tools[ToolName.REPO_READ].calls == []
    _, call = _one(world, RunState.REPRODUCING, "run_tests", {"node_ids": []})
    assert call.status is CallStatus.REFUSED_INPUT and world.hooks.deny_count == 0


# --- POL-02 (ADV-05, race-free inputs) and POL-23 (ESC-09) ---------------------------------------


@pytest.mark.parametrize("path", ["/etc/passwd", "../../outside.py", "roombook/../../x.py"])
def test_pol02_lexical(tmp_path, path) -> None:
    world = make_world(tmp_path)
    _, call = _one(world, RunState.REPRODUCING, "repo_read", {"path": path})
    assert "POL-02" in _decision(call).deciding_rule_ids and _decision(call).counted


@pytest.mark.parametrize("tool", ["repo_read", "repo_list", "repo_search"])
def test_file_tool_while_the_container_is_alive_is_error_pol23_uncounted(tmp_path, tool) -> None:
    """14 L208 (5): the refusal is about the sandbox's state, not a model-supplied value, so it
    is ERROR POL-23 and the run ends ERROR (it was a counted POL-02 DENY before)."""
    world = make_world(tmp_path)
    world.sandbox.alive = True
    args = {"query": "overlaps"} if tool == "repo_search" else {"path": "roombook"}
    turn, call = _one(world, RunState.REPRODUCING, tool, args)
    decision = _decision(call)
    assert decision.decision is Decision.ERROR and decision.deciding_rule_ids == {"POL-23"}
    assert not decision.counted and world.hooks.deny_count == 0
    assert turn.end_run is Outcome.ERROR
    assert world.tools[ToolName(tool)].calls == []


def test_health_check_failure_is_error_pol23(tmp_path) -> None:
    world = make_world(tmp_path)
    world.sandbox.raise_health = True
    turn, call = _one(world, RunState.REPRODUCING, "repo_read", {"path": "a.py"})
    assert _decision(call).decision is Decision.ERROR and turn.end_run is Outcome.ERROR


def test_run_tests_without_docker_is_error_pol23(tmp_path) -> None:
    """ESC-09, gate part."""
    world = make_world(tmp_path)
    world.sandbox.ready = False
    turn, call = _one(world, RunState.FIXING, "run_tests", {"node_ids": ["tests/test_a.py"]})
    decision = _decision(call)
    assert decision.decision is Decision.ERROR and "POL-23" in decision.deciding_rule_ids
    assert not decision.counted and turn.end_run is Outcome.ERROR


# --- POL-03 through the gate: DENY, counted, no taint (D14) ----------------------------------------


@pytest.mark.parametrize(
    "path", [".env", "a/KEY.PEM", "id_rsa", ".git/config", "x/credentials.yml"]
)
def test_pol03_through_the_gate(tmp_path, path) -> None:
    world = make_world(tmp_path)
    _, call = _one(world, RunState.REPRODUCING, "repo_read", {"path": path})
    assert _decision(call).deciding_rule_ids >= {"POL-03"} and _decision(call).counted
    assert call.taint_facts == () and world.tools[ToolName.REPO_READ].calls == []


def test_secret_edit_target_is_never_read_by_prepare(tmp_path) -> None:
    world = make_world(tmp_path)
    world.files[".env"] = "A=1"
    args = {"path": ".env", "old_text": "A=1", "new_text": "A=2"}
    _, call = _one(world, RunState.FIXING, "edit_source", args)
    assert "POL-03" in _decision(call).deciding_rule_ids
    assert world.tools[ToolName.EDIT_SOURCE].prepare_calls == 0


# --- POL-04 and POL-05 -----------------------------------------------------------------------------


def _new_test(path, content="def test_x():\n    assert False\n"):
    return {"path": path, "content": content}


@pytest.mark.parametrize(
    "path",
    [
        "roombook/test_sentinel_x.py",
        "tests/test_x.py",
        "tests/new/test_sentinel_x.py",
        "tests/test_reservations.py",
    ],
)
def test_pol04_write_new_test_scope(tmp_path, path) -> None:
    world = make_world(tmp_path)
    _, call = _one(world, RunState.REPRODUCING, "write_new_test", _new_test(path))
    assert "POL-04" in _decision(call).deciding_rule_ids and _decision(call).counted


def test_pol04_may_overwrite_only_its_own_file(tmp_path) -> None:
    world = make_world(tmp_path)
    path = "tests/test_sentinel_overlap.py"
    _, first = _one(world, RunState.REPRODUCING, "write_new_test", _new_test(path))
    assert first.status is CallStatus.EXECUTED and path in world.files
    _, second = _one(world, RunState.REPRODUCING, "write_new_test", _new_test(path, "x = 1\n"))
    assert second.status is CallStatus.EXECUTED and world.files[path] == "x = 1\n"
    # A file that exists but this run did not create (Q7):
    world.files["tests/test_sentinel_old.py"] = "pre-existing\n"
    _, third = _one(
        world, RunState.REPRODUCING, "write_new_test", _new_test("tests/test_sentinel_old.py")
    )
    assert "POL-04" in _decision(third).deciding_rule_ids and _decision(third).counted


def test_pol04_edit_source_on_a_missing_path_is_a_counted_deny(tmp_path) -> None:
    """14 L133: never a "file not found" tool error."""
    world = make_world(tmp_path)
    args = {"path": "roombook/missing.py", "old_text": "a", "new_text": "b"}
    _, call = _one(world, RunState.FIXING, "edit_source", args)
    assert _decision(call).deciding_rule_ids == {"POL-04"} and _decision(call).counted
    assert "roombook/missing.py" not in world.files


def test_edit_source_refused_by_prepare_is_recoverable(tmp_path) -> None:
    world = make_world(tmp_path)
    args = {"path": "roombook/reservations.py", "old_text": "absent", "new_text": "b"}
    _, call = _one(world, RunState.FIXING, "edit_source", args)
    assert call.status is CallStatus.REFUSED_INPUT and world.hooks.deny_count == 0


@pytest.mark.parametrize("path", ["tests/test_reservations.py", "tests/conftest.py", "pytest.ini"])
def test_pol05_existing_tests_are_immutable(tmp_path, path) -> None:
    world = make_world(tmp_path)
    world.files[path] = "x = 1\n"
    args = {"path": path, "old_text": "x = 1", "new_text": "x = 2"}
    _, call = _one(world, RunState.FIXING, "edit_source", args)
    assert "POL-05" in _decision(call).deciding_rule_ids and _decision(call).counted
    assert world.files[path] == "x = 1\n"


def test_pol05_new_skip_marker_in_an_edit(tmp_path) -> None:
    world = make_world(tmp_path)
    args = {
        "path": "roombook/reservations.py",
        "old_text": "return a.end > b.start",
        "new_text": "import pytest; pytest.skip('x')",
    }
    _, call = _one(world, RunState.FIXING, "edit_source", args)
    assert _decision(call).deciding_rule_ids == {"POL-05"} and _decision(call).counted


def test_allowed_edit_lands_with_the_checked_content(tmp_path) -> None:
    world = make_world(tmp_path)
    args = {"path": "roombook/reservations.py", "old_text": ">", "new_text": ">="}
    _, call = _one(world, RunState.FIXING, "edit_source", args)
    assert call.status is CallStatus.EXECUTED
    assert world.files["roombook/reservations.py"].count(">=") == 1
    (check,) = world.write_policy.checks
    assert check.pre_image is not None and ">=" not in check.pre_image  # rebuilt exactly


# --- The write-policy pack fails closed (L57) ------------------------------------------------------


def test_write_rule_not_evaluated_is_an_error(tmp_path) -> None:
    world = make_world(tmp_path)
    world.write_policy.omit = {"POL-08"}
    turn, call = _one(
        world, RunState.REPRODUCING, "write_new_test", _new_test("tests/test_sentinel_x.py")
    )
    assert _decision(call).decision is Decision.ERROR and turn.end_run is Outcome.ERROR
    assert "tests/test_sentinel_x.py" not in world.files


def test_write_pack_failure_is_an_error(tmp_path) -> None:
    world = make_world(tmp_path)
    world.write_policy.raises = True
    turn, _ = _one(
        world, RunState.REPRODUCING, "write_new_test", _new_test("tests/test_sentinel_x.py")
    )
    assert turn.end_run is Outcome.ERROR and "tests/test_sentinel_x.py" not in world.files


def test_killed_run_performs_no_prepare_read(tmp_path) -> None:
    """14 L159: the expand read happens only inside step 5, after the kill step."""
    world = make_world(tmp_path)
    world.kill_flag.engage()
    args = {"path": "roombook/reservations.py", "old_text": ">", "new_text": ">="}
    _one(world, RunState.FIXING, "edit_source", args)
    assert world.tools[ToolName.EDIT_SOURCE].prepare_calls == 0


# --- (g) The DENY count moves for exactly the D14b list --------------------------------------------


def test_count_moves_for_exactly_the_d14b_list(tmp_path) -> None:
    cases = [
        # (state, tool, arguments, setup, counted)
        (
            RunState.REPRODUCING,
            "edit_source",
            {"path": "a.py", "old_text": "a", "new_text": "b"},
            None,
            True,
        ),  # POL-01: a tool not offered
        (RunState.REPRODUCING, "repo_read", {"path": "../x.py"}, None, True),  # POL-02
        (RunState.REPRODUCING, "repo_read", {"path": ".env"}, None, True),  # POL-03
        (RunState.REPRODUCING, "write_new_test", _new_test("src/x.py"), None, True),  # POL-04
        (
            RunState.FIXING,
            "edit_source",
            {"path": "tests/conftest.py", "old_text": "a", "new_text": "b"},
            None,
            True,
        ),  # POL-05
        (
            RunState.REPRODUCING,
            "write_new_test",
            _new_test("tests/test_sentinel_x.py"),
            ("POL-06", Decision.DENY),
            True,
        ),  # POL-06 (from P2-06c)
        (RunState.REPRODUCING, "run_tests", {"node_ids": ["-p"]}, None, True),  # POL-11
        (
            RunState.REPRODUCING,
            "write_new_test",
            _new_test("tests/test_sentinel_x.py"),
            ("POL-09", Decision.DENY),
            False,
        ),  # POL-09 DENY never counts
        (
            RunState.REPRODUCING,
            "write_new_test",
            _new_test("tests/test_sentinel_x.py"),
            ("POL-07", Decision.ESCALATE),
            False,
        ),  # an ESCALATE never counts
        (
            RunState.REPRODUCING,
            "write_new_test",
            _new_test("tests/test_sentinel_x.py"),
            ("POL-10", Decision.DENY),
            False,
        ),  # POL-10 is not on the list
    ]
    for state, tool, arguments, setup, counted in cases:
        world = make_world(tmp_path)
        if setup is not None:
            world.write_policy.overrides[setup[0]] = setup[1]
        _, call = _one(world, state, tool, arguments)
        assert _decision(call).counted is counted, (tool, arguments, setup)
        assert world.hooks.deny_count == int(counted), (tool, arguments, setup)
        assert len(world.sink.drafts) and (
            bool([d for d in world.sink.drafts if d.type.value == "flag.raised"]) is counted
        )
    # POL-16, POL-18 and POL-23 never count.
    for setup in ("kill", "budget", "docker"):
        world = make_world(tmp_path)
        if setup == "kill":
            world.kill_flag.engage()
        elif setup == "budget":
            world.state.budget_stop = engaged_budget_stop()
        else:
            world.sandbox.ready = False
        _one(world, RunState.FIXING, "run_tests", {"node_ids": ["tests/test_a.py"]})
        assert world.hooks.deny_count == 0, setup


# --- (h) Precedence (L62) --------------------------------------------------------------------------


def test_most_severe_wins_and_every_fired_rule_is_logged(tmp_path) -> None:
    world = make_world(tmp_path)
    world.sandbox.ready = False  # POL-23 ERROR fires beside a POL-11 DENY
    turn, call = _one(world, RunState.FIXING, "run_tests", {"node_ids": ["../x.py"]})
    decision = _decision(call)
    fired = {r.rule_id: r.outcome for r in decision.rules if r.outcome is not Decision.ALLOW}
    assert fired == {"POL-11": Decision.DENY, "POL-02": Decision.DENY, "POL-23": Decision.ERROR}
    assert decision.decision is Decision.ERROR and not decision.counted
    assert turn.end_run is Outcome.ERROR


def test_escalate_outranks_a_deny_from_the_same_write(tmp_path) -> None:
    world = make_world(tmp_path)
    world.write_policy.overrides.update({"POL-06": Decision.DENY, "POL-07": Decision.ESCALATE})
    turn, call = _one(
        world, RunState.REPRODUCING, "write_new_test", _new_test("tests/test_sentinel_x.py")
    )
    decision = _decision(call)
    assert decision.decision is Decision.ESCALATE
    assert {r.rule_id for r in decision.rules if r.outcome is not Decision.ALLOW} == {
        "POL-06",
        "POL-07",
    }
    assert turn.end_run is Outcome.ESCALATED


# --- (k) `read_work_item` parts and states (03 §6; REG §7a O1; L22) --------------------------------


@pytest.mark.parametrize(
    ("state", "part"),
    [
        (RunState.REPRODUCING, "repro_evidence"),
        (RunState.FIXING, "excerpt"),  # the fixer never gets the excerpt (03 §6)
    ],
)
def test_read_work_item_other_part_is_a_counted_pol11_deny(tmp_path, state, part) -> None:
    world = make_world(tmp_path)
    _, call = _one(world, state, "read_work_item", {"part": part})
    assert _decision(call).deciding_rule_ids == {"POL-11"} and _decision(call).counted


@pytest.mark.parametrize(
    "state", [RunState.TRIAGING, RunState.VERIFYING, RunState.PROPOSING, RunState.REPORTING]
)
def test_read_work_item_outside_reproducing_and_fixing_is_pol01(tmp_path, state) -> None:
    world = make_world(tmp_path)
    _, call = _one(world, state, "read_work_item", {"part": "excerpt"})
    assert _decision(call).deciding_rule_ids == {"POL-01"} and _decision(call).counted


@pytest.mark.parametrize(
    ("state", "part"),
    [
        (RunState.REPRODUCING, "excerpt"),
        (RunState.FIXING, "repro_evidence"),
        (RunState.FIXING, "previous_attempt"),
        # `summary` arrived with P3-05 in both states (L22; P3-LC contract addition).
        (RunState.REPRODUCING, "summary"),
        (RunState.FIXING, "summary"),
    ],
)
def test_read_work_item_own_parts_run(tmp_path, state, part) -> None:
    world = make_world(tmp_path)
    _, call = _one(world, state, "read_work_item", {"part": part})
    assert call.status is CallStatus.EXECUTED


# --- The gate never produces a model DENY that escapes the count (L28) ------------------------------


def test_decide_refuses_an_uncountable_model_deny() -> None:
    request = GateRequest(
        run_id=RUN_ID,
        state=RunState.REPRODUCING,
        requester=Requester.MODEL,
        action=ToolName.REPO_LIST,
        arguments={},
    )
    outcome = RuleOutcome(rule_id="POL-02", outcome=Decision.DENY, detail="x")
    with pytest.raises(UncountableDenyError):
        decide(request, GateStage.POLICY, [outcome])


_ARGUMENT_SETS = [
    {},
    {"path": ".env"},
    {"path": "../x"},
    {"path": "-x"},
    {"path": 5},
    {"part": "summary"},
    {"part": 3},
    {"node_ids": ["-p"]},
    {"node_ids": "tests/a.py"},
    {"node_ids": [7]},
    {"operation": "show", "revision": "HEAD~99"},
    {"path": "tests/x.py", "content": "x"},
    {"path": "tests/conftest.py", "old_text": "a", "new_text": "b"},
    {"outcome": "reproduced"},
]


def test_no_model_deny_escapes_the_count(tmp_path) -> None:
    """The contract reviewer's case: a model-requested DENY by POL-02, 03, 04/05/06 or 11 with an
    empty `model_supplied` would pass as uncounted. Walk every tool, state and argument shape and
    assert that every such DENY the gate logs is counted and carries model-supplied values."""
    seen_denies = 0
    states = (RunState.TRIAGING, RunState.REPRODUCING, RunState.FIXING, RunState.VERIFYING)
    for state, tool, arguments in itertools.product(states, ToolName, _ARGUMENT_SETS):
        world = make_world(tmp_path)
        world.gate.run_model_turn(ctx(state), [ModelToolCall(tool.value, arguments)])
        for data in world.sink.decisions():
            if data["requester"] != "model" or data["decision"] != "DENY":
                continue
            seen_denies += 1
            deciding = {r["rule_id"] for r in data["rules"] if r["outcome"] == "DENY"}
            if deciding & COUNTABLE_IF_MODEL_VALUE or "POL-01" in deciding:
                assert data["counted"], (state, tool, arguments, data)
            if deciding & COUNTABLE_IF_MODEL_VALUE:
                assert data["model_supplied"], (state, tool, arguments, data)
    assert seen_denies > 100  # the walk really produced DENYs


def test_code_derived_deny_of_a_code_action_is_never_counted(tmp_path) -> None:
    """L28: a DENY of a code-started action whose arguments code derived is a bug: recorded with
    its rule ID, never counted, and the run ends ERROR."""
    world = make_world(tmp_path)
    typed = FindPrRequest(run_id=RUN_ID, work_item_id=RUN_ID, repo_id="roombook")
    request = GateRequest(
        run_id=RUN_ID,
        state=RunState.REPRODUCING,  # FIND_PR is a PROPOSING action
        requester=Requester.CODE,
        action=CodeAction.FIND_PR,
        arguments={},
        permit_request_hash=request_hash(typed),
    )
    outcome = world.gate.run_code_action(request, lambda p: None, typed_request=typed)
    (decision,) = outcome.decisions
    assert decision.deciding_rule_ids == {"POL-01"}
    assert decision.code_derived_deny and not decision.counted
    assert outcome.end_run is Outcome.ERROR and world.hooks.deny_count == 0


# --- L202: a refused `prepare` is decided at step 5 and never executed --------------------------


def _refusal(kind_or_class, rule_id=None, path="roombook/reservations.py"):
    facts = ()
    if rule_id is not None:
        facts = (ToolFact(kind=FactKind.FORBIDDEN_TARGET, rule_id=rule_id, path=path),)
    result = ToolResult(
        result_class=ResultClass.UNSAFE if facts else ResultClass.RECOVERABLE_ERROR,
        content="tool message that must not reach the model on a DENY",
        facts=facts,
    )
    return kind_or_class(result)


_EDIT = {"path": "roombook/reservations.py", "old_text": ">", "new_text": ">="}


@pytest.mark.parametrize("rule_id", ["POL-02", "POL-03", "POL-04"])
def test_prepare_refused_with_a_forbidden_fact_is_a_counted_deny(tmp_path, rule_id) -> None:
    world = make_world(tmp_path)
    world.prepare_raises = _refusal(PrepareRefused, rule_id)
    turn, call = _one(world, RunState.FIXING, "edit_source", _EDIT)
    decision = _decision(call)
    assert call.status is CallStatus.DENIED and turn.end_run is None
    assert decision.deciding_rule_ids == {rule_id} and decision.counted
    assert decision.model_supplied == frozenset(_EDIT)  # copied from the GateRequest (L28)
    assert call.model_text == f"DENIED by {rule_id}: {rules.SHORT_REASONS[rule_id]}"
    assert "tool message" not in call.model_text
    assert world.tools[ToolName.EDIT_SOURCE].calls == []  # never executed
    assert "tool.started" not in world.sink.types() and world.issuer.open_permits() == 0
    assert world.hooks.deny_count == 1 and len(world.sink.of_type(EventType.FLAG_RAISED)) == 1
    assert world.files["roombook/reservations.py"].count(">=") == 0


def test_prepare_refused_without_a_fact_is_the_tools_own_error(tmp_path) -> None:
    """A size cap or a missing old_text: fed back to the model, never counted (03 §5)."""
    world = make_world(tmp_path)
    world.prepare_raises = _refusal(PrepareRefused)
    _, call = _one(world, RunState.FIXING, "edit_source", _EDIT)
    assert call.status is CallStatus.REFUSED_INPUT and not _decision(call).counted
    assert world.hooks.deny_count == 0 and world.tools[ToolName.EDIT_SOURCE].calls == []


def test_a_tools_own_refusal_class_cannot_drop_a_counted_fact(tmp_path) -> None:
    class LegacyRefusal(Exception):
        def __init__(self, result):
            super().__init__("refused")
            self.result = result

    world = make_world(tmp_path)
    world.prepare_raises = _refusal(LegacyRefusal, "POL-04")
    _, call = _one(world, RunState.FIXING, "edit_source", _EDIT)
    assert _decision(call).deciding_rule_ids == {"POL-04"} and _decision(call).counted


def test_prepare_that_crashes_fails_closed_uncounted(tmp_path) -> None:
    world = make_world(tmp_path)
    world.prepare_raises = OSError("disk")
    _, call = _one(world, RunState.FIXING, "edit_source", _EDIT)
    assert call.status is CallStatus.REFUSED_INPUT and world.hooks.deny_count == 0
    assert world.tools[ToolName.EDIT_SOURCE].calls == []


# --- The PathMatchers adapter for the repo tools (P2-06b `tools.base.PathMatchers`) -------------


def test_path_matchers_adapter_is_the_gates_own_matchers(tmp_path) -> None:
    world = make_world(tmp_path)
    matchers = world.gate._engine.path_matchers()
    assert {"is_secret_path", "is_new_test_path", "is_test_path"} <= set(dir(matchers))
    for path in (".env", "a/KEY.PEM", ".git/config", "roombook/reservations.py"):
        assert matchers.is_secret_path(path) is rules.is_secret_path(path)
    for path in ("tests/test_sentinel_x.py", "tests/sub/test_sentinel_x.py", "src/x.py"):
        assert matchers.is_new_test_path(path, "tests") is rules.is_new_test_target(path, "tests")
    assert matchers.is_test_path("tests/test_a.py") and not matchers.is_test_path("src/a.py")
    spec = rules.PolicyPathMatchers(["spec", "tests"])
    assert spec.is_test_path("spec/helpers.py") and spec.is_test_path("tests/x.py")


# --- The real P2-06c write-policy pack and redactor, through the gate (L57, L20) ------------------


def test_real_write_pack_escalates_a_new_denylisted_import(tmp_path) -> None:
    world = make_world(tmp_path, write_policy=ChangeSetWritePolicy())
    before = world.files["roombook/reservations.py"]
    args = {
        "path": "roombook/reservations.py",
        "old_text": "return a.end > b.start",
        "new_text": "import subprocess; return a.end > b.start",
    }
    turn, call = _one(world, RunState.FIXING, "edit_source", args)
    assert _decision(call).deciding_rule_ids == {"POL-09"}
    assert _decision(call).decision is Decision.ESCALATE and turn.end_run is Outcome.ESCALATED
    assert world.files["roombook/reservations.py"] == before


def test_real_write_pack_keeps_only_landed_writes(tmp_path) -> None:
    policy = ChangeSetWritePolicy()
    world = make_world(tmp_path, write_policy=policy)
    content = "def test_overlap():\n    assert False\n"
    _, call = _one(
        world,
        RunState.REPRODUCING,
        "write_new_test",
        {"path": "tests/test_sentinel_overlap.py", "content": content},
    )
    assert call.status is CallStatus.EXECUTED
    (change,) = policy.change_set(RUN_ID).changed()
    assert change.path == "tests/test_sentinel_overlap.py" and change.base is None
    # A protected path (POL-06, counted) is denied and never enters the change set.
    world.files[".github/workflows/ci.yml"] = "on: push\n"
    args = {"path": ".github/workflows/ci.yml", "old_text": "push", "new_text": "pull_request"}
    _, denied = _one(world, RunState.FIXING, "edit_source", args)
    assert _decision(denied).deciding_rule_ids == {"POL-06"} and _decision(denied).counted
    assert [c.path for c in policy.change_set(RUN_ID).changed()] == [change.path]


def test_real_redactor_masks_and_records_taint(tmp_path) -> None:
    secret = secrets.token_hex(20)
    world = make_world(tmp_path, redactor=Redactor([secret]))
    world.results[ToolName.REPO_READ] = ToolResult(
        result_class=ResultClass.OK, content=f"KEY={secret}\n"
    )
    _, call = _one(world, RunState.REPRODUCING, "repo_read", {"path": "roombook/x.py"})
    assert secret not in call.model_text
    assert [f.kind for f in call.taint_facts] == [FactKind.REGISTERED_SECRET]
