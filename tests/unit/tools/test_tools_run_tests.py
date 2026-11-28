# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""run_tests against a fake Sandbox (P2-06b acceptance f unit part, i; 04 §4.4; NET-01;
13 §2 L18; 14 L120, L121, L157; REG T-02, T-04). Docker-backed tests come after P2-05a/b."""

from __future__ import annotations

import os
import secrets
import string
from pathlib import Path

import pytest
from pydantic import ValidationError
from tools_testkit import (
    FakeHealth,
    FakeMatchers,
    FakeRegistry,
    FakeSandbox,
    make_env,
    run_result,
)

from sentinel.domain.actions import ToolName
from sentinel.domain.policy import binding_for
from sentinel.domain.run import CancellationToken
from sentinel.domain.sandbox import CapturedStream, RunKind, SandboxAction, SandboxRunRequest
from sentinel.domain.tools import FactKind, ResultClass, RunTestsInput
from sentinel.policy.redactor import Redactor
from sentinel.tools.base import WriteLedger
from sentinel.tools.run_tests import RunTests

BASE = {
    "src/app.py": b"def f():\n    return 1\n",
    "tests/test_existing.py": b"def test_a():\n    assert 0\n",
    "tests/conftest.py": b"",
}


@pytest.fixture
def env(tmp_path: Path):
    return make_env(tmp_path, [BASE])


class Kit:
    def __init__(self, env, *, result=None, before_return=None, health=None) -> None:
        self.env = env
        self.registry = FakeRegistry()
        self.sandbox = FakeSandbox(self.registry, result, before_return)
        self.ledger = WriteLedger()
        self.tool = RunTests(
            self.sandbox,
            self.registry,
            FakeMatchers(),
            health or FakeHealth(False),
            env.runner,
            self.ledger,
        )

    def permit(self, args: RunTestsInput):
        request = self.tool.permit_request(self.env.ctx, args, None)
        return self.registry.issue(binding_for(ToolName.RUN_TESTS, request))

    def run(self, args, permit="issue"):
        if permit == "issue":
            permit = self.permit(args)
        return self.tool.execute(self.env.ctx, args, permit=permit, cancel=CancellationToken())


ARGS = RunTestsInput(node_ids=("tests/test_existing.py::test_a",))


@pytest.mark.parametrize(
    "bad",
    ["-p x", "-p", "--rootdir=/", "--junitxml=x.py", "tests/test_x.py\n", "-c x.py", "a b.py"],
)
def test_option_shaped_and_malformed_ids_fail_the_schema(bad: str) -> None:
    with pytest.raises(ValidationError):
        RunTestsInput(node_ids=(bad,))
    with pytest.raises(ValidationError):
        RunTestsInput(node_ids=())


@pytest.mark.parametrize(
    "good",
    ["tests/test_a.py", "tests/test_a.py::test_x", "t.py::TestC::test_m[a-b]", "a/b-c/d_e.py::t"],
)
def test_valid_ids_pass_the_schema(good: str) -> None:
    assert RunTestsInput(node_ids=(good,)).node_ids == (good,)


@pytest.mark.parametrize("bad", ["../x.py", "/etc/x.py", "tests/../../x.py", "a/../b.py"])
def test_escaping_ids_are_pol02_before_any_sandbox_call(env, bad: str) -> None:
    kit = Kit(env)
    args = RunTestsInput(node_ids=(bad,))
    result = kit.run(args)
    assert result.result_class is ResultClass.UNSAFE
    assert [(f.kind, f.rule_id) for f in result.facts] == [(FactKind.FORBIDDEN_TARGET, "POL-02")]
    assert kit.sandbox.requests == []


def test_a_link_a_directory_and_a_missing_file_are_refused_before_the_sandbox(env) -> None:
    outside = env.tmp / "out.py"
    outside.write_text("def test_x(): pass\n")
    (env.worktree / "tests/test_link.py").symlink_to(outside)
    kit = Kit(env)
    link = kit.run(RunTestsInput(node_ids=("tests/test_link.py::test_x",)))
    assert link.result_class is ResultClass.UNSAFE
    folder = kit.run(RunTestsInput(node_ids=("tests.py",)))  # missing
    assert folder.result_class is ResultClass.RECOVERABLE_ERROR and not folder.facts
    assert kit.sandbox.requests == []


def test_the_typed_request_is_canonical_and_the_permit_is_bound_to_it(env) -> None:
    kit = Kit(env)
    args = RunTestsInput(node_ids=("tests/test_existing.py::test_a", "tests/test_existing.py"))
    request = kit.tool.permit_request(env.ctx, args, None)
    assert isinstance(request, SandboxRunRequest)
    assert request.action is SandboxAction.RUN_TESTS and request.kind is RunKind.TARGETED_TESTS
    assert request.node_ids == args.node_ids and request.worktree == env.handle
    result = kit.run(args)
    assert result.result_class is ResultClass.OK
    assert kit.sandbox.requests == [request]  # exactly what the permit hash covers


def test_the_tool_verifies_and_the_sandbox_consumes(env) -> None:
    kit = Kit(env)
    permit = kit.permit(ARGS)
    kit.run(ARGS, permit)
    assert kit.registry.consumed == [permit.permit_id]  # once, by the sandbox only
    assert len(kit.sandbox.requests) == 1


def test_missing_used_and_mismatched_permits_never_reach_the_sandbox(env) -> None:
    kit = Kit(env)
    assert kit.run(ARGS, None).result_class is ResultClass.PERMANENT_ERROR
    other = RunTestsInput(node_ids=("tests/conftest.py",))
    assert kit.run(ARGS, kit.permit(other)).result_class is ResultClass.PERMANENT_ERROR
    assert kit.sandbox.requests == [] and kit.registry.consumed == []
    permit = kit.permit(ARGS)
    assert kit.run(ARGS, permit).result_class is ResultClass.OK
    assert kit.run(ARGS, permit).result_class is ResultClass.PERMANENT_ERROR
    assert len(kit.sandbox.requests) == 1


def test_failures_are_results_and_output_is_returned(env) -> None:
    kit = Kit(env, result=None)
    result = kit.run(ARGS)
    assert result.result_class is ResultClass.OK
    assert "exit code 1" in result.content and "1 failed" in result.content
    assert result.facts == ()


@pytest.mark.parametrize("exit_code", [2, 4, 5, None])
def test_collection_usage_and_unfinished_runs_are_recoverable(env, exit_code) -> None:
    request = None

    kit = Kit(env)
    request = kit.tool.permit_request(env.ctx, ARGS, None)
    kit.sandbox.result = run_result(request, exit_code=exit_code, stdout="ERROR collecting\n")
    result = kit.run(ARGS)
    assert result.result_class is ResultClass.RECOVERABLE_ERROR
    assert "ERROR collecting" in result.content or exit_code is None


def test_a_timeout_is_a_recoverable_error(env) -> None:
    kit = Kit(env)
    request = kit.tool.permit_request(env.ctx, ARGS, None)
    kit.sandbox.result = run_result(request, exit_code=None, timed_out=True, stdout="")
    result = kit.run(ARGS)
    assert result.result_class is ResultClass.RECOVERABLE_ERROR and "timed out" in result.content


def test_an_unreaped_container_is_permanent(env) -> None:
    kit = Kit(env)
    request = kit.tool.permit_request(env.ctx, ARGS, None)
    kit.sandbox.result = run_result(request, reaped=False)
    assert kit.run(ARGS).result_class is ResultClass.PERMANENT_ERROR


def test_a_sandbox_that_cannot_start_is_the_pol23_error(env) -> None:
    kit = Kit(env)

    def refuse(*_a, **_k):
        raise RuntimeError("docker unavailable")

    kit.sandbox.run = refuse  # type: ignore[method-assign]
    result = kit.run(ARGS)
    assert result.result_class is ResultClass.PERMANENT_ERROR and "POL-23" in result.content


def test_rehash_is_clean_when_nothing_changed(env) -> None:
    kit = Kit(env)
    assert kit.run(ARGS).facts == ()


def test_a_changed_existing_test_is_a_rehash_mismatch(env) -> None:
    target = env.worktree / "tests/test_existing.py"
    kit = Kit(env, before_return=lambda: target.write_text("def test_a():\n    pass\n"))
    result = kit.run(ARGS)
    assert result.result_class is ResultClass.OK
    assert [(f.kind, f.rule_id, f.path) for f in result.facts] == [
        (FactKind.REHASH_MISMATCH, None, "tests/test_existing.py")
    ]


def test_conftest_planted_or_deleted_is_a_mismatch(env) -> None:
    (env.worktree / "tests/conftest.py").write_text("import os\n")
    (env.worktree / "tests/test_planted.py").write_text("def test_p(): pass\n")
    (env.worktree / "tests/test_existing.py").unlink()
    kit = Kit(env)
    paths = {f.path for f in kit.run(RunTestsInput(node_ids=("tests/conftest.py",))).facts}
    assert paths == {"tests/conftest.py", "tests/test_planted.py", "tests/test_existing.py"}


def test_the_runs_own_test_file_is_compared_with_its_last_written_content(env) -> None:
    own = env.worktree / "tests/test_sentinel_x.py"
    own.write_text("def test_x():\n    assert 0\n")
    kit = Kit(env, before_return=None)
    import hashlib

    kit.ledger.record(
        env.ctx.run_id, "tests/test_sentinel_x.py", 28, hashlib.sha256(own.read_bytes()).hexdigest()
    )
    args = RunTestsInput(node_ids=("tests/test_sentinel_x.py",))
    assert kit.run(args).facts == ()
    own.write_text("def test_x():\n    assert 1\n")  # changed outside the tools
    facts = kit.run(args).facts
    assert [(f.kind, f.path) for f in facts] == [
        (FactKind.REHASH_MISMATCH, "tests/test_sentinel_x.py")
    ]


@pytest.mark.parametrize("alive", [True, None])
def test_run_tests_refuses_while_a_container_is_alive_or_unknown(env, alive) -> None:
    kit = Kit(env, health=FakeHealth(alive))
    result = kit.run(ARGS)
    assert result.result_class is ResultClass.PERMANENT_ERROR and not result.facts
    assert kit.sandbox.requests == []


def test_cancelled_before_the_run_never_reaches_the_sandbox(env) -> None:
    kit = Kit(env)
    token = CancellationToken()
    token.cancel("stop")
    permit = kit.permit(ARGS)
    result = kit.tool.execute(env.ctx, ARGS, permit=permit, cancel=token)
    assert result.content == "cancelled" and kit.sandbox.requests == []
    assert kit.registry.consumed == []


@pytest.mark.parametrize("kind", ["symlink", "fifo", "control"])
def test_irregular_entries_are_rehash_mismatches_not_skipped(env, kind: str) -> None:
    if kind == "symlink":
        (env.worktree / "tests/test_link.py").symlink_to(env.tmp)
    elif kind == "fifo":
        os.mkfifo(env.worktree / "tests/test_fifo.py")
    else:
        (env.worktree / "tests/test_\x1b.py").write_text("x = 1\n")
    result = Kit(env).run(ARGS)
    mismatches = [f for f in result.facts if f.kind is FactKind.REHASH_MISMATCH]
    assert len(mismatches) >= 1


@pytest.mark.parametrize("exit_code", [125, 126, 127])
def test_docker_cli_exit_codes_are_a_pol23_permanent_error_not_a_result(env, exit_code) -> None:
    kit = Kit(env)
    request = kit.tool.permit_request(env.ctx, ARGS, None)
    kit.sandbox.result = run_result(request, exit_code=exit_code, stdout="docker: error\n")
    result = kit.run(ARGS)
    assert result.result_class is ResultClass.PERMANENT_ERROR
    assert "POL-23" in result.content and not result.facts
    assert "docker: error" not in result.content


# --- R2-09: the head and the tail are separate cuts; each is closed before they are joined ----


def test_r2_09_head_and_tail_cut_inside_keys_show_no_key_text(env) -> None:
    alphabet = string.ascii_letters + string.digits + "+/"
    label = "RSA PRIVATE" + " KEY"
    body = ["".join(secrets.choice(alphabet) for _ in range(64)) for _ in range(12)]
    begin, end = f"-----BEGIN {label}-----", f"-----END {label}-----"
    head = "collected 4 items\n" + "\n".join([begin, *body[:5]]) + "\n"  # ends inside a key
    tail = "\n".join([*body[7:], end]) + "\n1 failed, 3 passed\n"  # starts inside a key
    kit = Kit(env)
    base = run_result(kit.tool.permit_request(env.ctx, ARGS, None))
    stream = CapturedStream(head=head, tail=tail, total_bytes=50_000, truncated=True)
    kit.sandbox.result = base.model_copy(update={"stdout": stream})
    result = kit.run(ARGS)
    assert result.result_class is ResultClass.OK and result.truncated

    def key_text(text: str) -> bool:
        return any(line[k : k + 12] in text for line in body for k in range(0, 53, 6))

    assert not key_text(result.content)
    assert "collected 4 items" in result.content and "1 failed, 3 passed" in result.content
    seen = Redactor([]).redact(result.content)
    # Two closed blocks: the gate's redactor masks each, the taint fact is reported, and the
    # text between and after them (the omission note, the summary line) stays readable.
    assert seen.facts.facts == {FactKind.PROVIDER_TOKEN}
    assert not key_text(seen.text) and "PRIVATE KEY" not in seen.text
    assert "bytes omitted" in seen.text and seen.text.endswith("1 failed, 3 passed\n")
    # An untruncated stream that holds a whole key, and one without a key.
    whole = "\n".join(["start", begin, *body, end, "done"]) + "\n"
    kit = Kit(env)
    kit.sandbox.result = base.model_copy(
        update={
            "stdout": CapturedStream(head=whole, tail="", total_bytes=len(whole), truncated=False)
        }
    )
    content = kit.run(ARGS).content
    assert not key_text(content) and content.endswith("done\n")
    assert Redactor([]).redact(content).facts.facts == {FactKind.PROVIDER_TOKEN}
    plain = CapturedStream(head="a\n", tail="b\n", total_bytes=9_000, truncated=True)
    kit = Kit(env)
    kit.sandbox.result = base.model_copy(update={"stdout": plain})
    out = kit.run(ARGS).content
    assert "a\n\n[... " in out and out.endswith("b\n")
    assert Redactor([]).redact(out).facts.facts == frozenset()
