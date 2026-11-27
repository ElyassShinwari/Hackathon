# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""write_new_test and edit_source (P2-06b acceptance g, h, i; 04 POL-04; REG Q7, Q8; 13 §2 L19;
14 L120, L133, L159, L160, L165)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
from tools_testkit import FakeHealth, FakeMatchers, FakeRegistry, make_env

from sentinel.config import ToolSettings
from sentinel.domain.common import new_ulid
from sentinel.domain.policy import binding_for
from sentinel.domain.run import CancellationToken, RunState
from sentinel.domain.tools import (
    EditSourceInput,
    FactKind,
    ResultClass,
    WriteNewTestInput,
    WriteRequest,
)
from sentinel.tools.base import PrepareRefused, WriteLedger
from sentinel.tools.write_tools import EditSource, WriteNewTest

BASE = {
    "src/app.py": b"def book(room):\n    return room\n",
    "tests/test_sentinel_old.py": b"def test_old():\n    pass\n",
    "tests/test_existing.py": b"def test_e():\n    pass\n",
    "dup.py": b"x = 1\nx = 1\n",
}


@pytest.fixture
def env(tmp_path: Path):
    return make_env(tmp_path, [BASE])


class Kit:
    def __init__(self, env, cfg: ToolSettings | None = None, health=None, test_dir="tests") -> None:
        self.env = env
        self.registry = FakeRegistry()
        self.ledger = WriteLedger()
        cfg = cfg or ToolSettings()
        self.health = health or FakeHealth(False)
        common = (cfg, FakeMatchers(), self.health, self.registry)
        self.new_test = WriteNewTest(*common, env.runner, test_dir, self.ledger)
        self.edit = EditSource(*common, self.ledger)
        self.cancel = CancellationToken()

    def permit(self, tool, args, ctx=None):
        ctx = ctx or self.env.ctx
        prepared = tool.prepare(ctx, args)
        request = tool.permit_request(ctx, args, prepared)
        assert isinstance(request, WriteRequest)
        return self.registry.issue(
            binding_for(
                tool.name,
                request,
                content_sha256=prepared.new_content_sha256,
                pre_image_sha256=prepared.pre_image_sha256,
            )
        )

    def run(self, tool, args, permit, ctx=None):
        return tool.execute(ctx or self.env.ctx, args, permit=permit, cancel=self.cancel)


def facts(result):
    return [(f.kind, f.rule_id, f.path) for f in result.facts]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- write_new_test ---------------------------------------------------------------------------


def test_create_then_overwrite_in_the_same_run(env) -> None:
    kit = Kit(env)
    first = WriteNewTestInput(
        path="tests/test_sentinel_x.py", content="def test_a():\n    assert 0\n"
    )
    prepared = kit.new_test.prepare(env.ctx, first)
    assert prepared.pre_image_sha256 is None and prepared.pre_image is None
    result = kit.run(kit.new_test, first, kit.permit(kit.new_test, first))
    assert result.result_class is ResultClass.OK
    target = env.worktree / "tests/test_sentinel_x.py"
    assert target.read_text() == first.content and (target.stat().st_mode & 0o777) == 0o644

    second = WriteNewTestInput(
        path="tests/test_sentinel_x.py", content="def test_a():\n    assert 1\n"
    )
    again = kit.new_test.prepare(env.ctx, second)
    assert again.pre_image_sha256 == sha(first.content.encode())
    assert again.pre_image == first.content  # L205
    assert kit.run(kit.new_test, second, kit.permit(kit.new_test, second)).result_class is (
        ResultClass.OK
    )
    assert target.read_text() == second.content
    assert kit.ledger.files(env.ctx.run_id) == {
        "tests/test_sentinel_x.py": sha(second.content.encode())
    }


@pytest.mark.parametrize(
    "path",
    [
        "tests/test_sentinel_old.py",  # exists at the base revision
        "tests/test_existing.py",  # an existing test, wrong name
        "src/test_sentinel_x.py",  # elsewhere
        "tests/sub/test_sentinel_x.py",  # a new directory
        "TESTS/TEST_SENTINEL_X.PY",
    ],
)
def test_forbidden_targets_are_pol04_facts_and_nothing_is_written(env, path: str) -> None:
    kit = Kit(env)
    args = WriteNewTestInput(path=path, content="x = 1\n")
    with pytest.raises(PrepareRefused) as caught:
        kit.new_test.prepare(env.ctx, args)
    assert caught.value.result.result_class is ResultClass.UNSAFE
    assert facts(caught.value.result)[0][:2] == (FactKind.FORBIDDEN_TARGET, "POL-04")
    result = kit.run(kit.new_test, args, None)
    assert facts(result)[0][:2] == (FactKind.FORBIDDEN_TARGET, "POL-04")
    assert not (env.worktree / "tests/sub").exists()
    assert (env.worktree / "tests/test_sentinel_old.py").read_bytes() == BASE[
        "tests/test_sentinel_old.py"
    ]


def test_a_missing_test_directory_is_a_new_directory_pol04(env) -> None:
    kit = Kit(env, test_dir="newtests")
    args = WriteNewTestInput(path="newtests/test_sentinel_a.py", content="x = 1\n")
    result = kit.run(kit.new_test, args, None)
    assert facts(result)[0][:2] == (FactKind.FORBIDDEN_TARGET, "POL-04")
    assert not (env.worktree / "newtests").exists()


@pytest.mark.parametrize("bad", ["/tmp/test_sentinel_x.py", "tests/../../test_sentinel_x.py"])
def test_unsafe_write_paths_are_pol02(env, bad: str) -> None:
    kit = Kit(env)
    result = kit.run(kit.new_test, WriteNewTestInput(path=bad, content="x\n"), None)
    assert facts(result)[0][:2] == (FactKind.FORBIDDEN_TARGET, "POL-02")


def test_a_symlinked_target_is_pol02_and_the_outside_file_is_untouched(env) -> None:
    outside = env.tmp / "outside.py"
    outside.write_text("untouched")
    (env.worktree / "tests/test_sentinel_l.py").symlink_to(outside)
    kit = Kit(env)
    result = kit.run(
        kit.new_test, WriteNewTestInput(path="tests/test_sentinel_l.py", content="boom\n"), None
    )
    assert facts(result)[0][:2] == (FactKind.FORBIDDEN_TARGET, "POL-02")
    assert outside.read_text() == "untouched"


def test_content_that_differs_from_the_permit_is_refused(env) -> None:
    kit = Kit(env)
    permitted = WriteNewTestInput(path="tests/test_sentinel_x.py", content="a = 1\n")
    permit = kit.permit(kit.new_test, permitted)
    other = WriteNewTestInput(path="tests/test_sentinel_x.py", content="a = 2\n")
    result = kit.run(kit.new_test, other, permit)
    assert result.result_class is ResultClass.RECOVERABLE_ERROR
    assert not (env.worktree / "tests/test_sentinel_x.py").exists()
    assert kit.registry.consumed == []


def test_permits_missing_used_other_run_and_other_path_are_refused_before_any_write(env) -> None:
    kit = Kit(env)
    args = WriteNewTestInput(path="tests/test_sentinel_x.py", content="a = 1\n")
    target = env.worktree / "tests/test_sentinel_x.py"
    assert kit.run(kit.new_test, args, None).result_class is ResultClass.RECOVERABLE_ERROR
    assert not target.exists()

    # another path
    other_path = WriteNewTestInput(path="tests/test_sentinel_y.py", content="a = 1\n")
    wrong = kit.permit(kit.new_test, other_path)
    assert kit.run(kit.new_test, args, wrong).result_class is ResultClass.RECOVERABLE_ERROR
    assert not target.exists()

    # another run
    prepared = kit.new_test.prepare(env.ctx, args)
    foreign = WriteRequest(
        run_id=new_ulid(),
        action=kit.new_test.name,
        path=prepared.path,
        new_content_sha256=prepared.new_content_sha256,
        pre_image_sha256=prepared.pre_image_sha256,
    )
    other_run = kit.registry.issue(
        binding_for(kit.new_test.name, foreign, content_sha256=prepared.new_content_sha256)
    )
    assert kit.run(kit.new_test, args, other_run).result_class is ResultClass.RECOVERABLE_ERROR
    assert not target.exists()

    # a good permit works once; the second use is refused
    good = kit.permit(kit.new_test, args)
    assert kit.run(kit.new_test, args, good).result_class is ResultClass.OK
    target.unlink()
    assert kit.run(kit.new_test, args, good).result_class is ResultClass.RECOVERABLE_ERROR
    assert not target.exists()


def test_a_file_changed_between_prepare_and_apply_is_refused(env) -> None:
    kit = Kit(env)
    args = WriteNewTestInput(path="tests/test_sentinel_x.py", content="a = 1\n")
    target = env.worktree / "tests/test_sentinel_x.py"
    target.write_text("earlier\n")
    permit = kit.permit(kit.new_test, args)
    target.write_text("changed behind our back\n")
    result = kit.run(kit.new_test, args, permit)
    assert result.result_class is ResultClass.RECOVERABLE_ERROR
    assert target.read_text() == "changed behind our back\n"


def test_size_caps_per_write_and_per_run(env) -> None:
    kit = Kit(env, ToolSettings(write_max_bytes=1024, run_write_max_bytes=1500))
    big = WriteNewTestInput(path="tests/test_sentinel_a.py", content="#" * 1025)
    with pytest.raises(PrepareRefused) as caught:
        kit.new_test.prepare(env.ctx, big)
    assert caught.value.result.result_class is ResultClass.RECOVERABLE_ERROR
    one = WriteNewTestInput(path="tests/test_sentinel_a.py", content="#" * 1000)
    assert kit.run(kit.new_test, one, kit.permit(kit.new_test, one)).result_class is ResultClass.OK
    two = WriteNewTestInput(path="tests/test_sentinel_b.py", content="#" * 1000)
    with pytest.raises(PrepareRefused):
        kit.new_test.prepare(env.ctx, two)
    assert not (env.worktree / "tests/test_sentinel_b.py").exists()


@pytest.mark.parametrize("alive", [True, None])
def test_no_write_while_the_container_is_alive_or_unknown(env, alive) -> None:
    kit = Kit(env, health=FakeHealth(alive))
    args = WriteNewTestInput(path="tests/test_sentinel_x.py", content="a = 1\n")
    with pytest.raises(PrepareRefused):
        kit.new_test.prepare(env.ctx, args)
    result = kit.run(kit.new_test, args, None)
    assert result.result_class is ResultClass.PERMANENT_ERROR and not result.facts
    assert not (env.worktree / "tests/test_sentinel_x.py").exists()


def test_a_cancelled_run_writes_nothing_and_keeps_the_permit(env) -> None:
    kit = Kit(env)
    args = WriteNewTestInput(path="tests/test_sentinel_x.py", content="a = 1\n")
    permit = kit.permit(kit.new_test, args)
    kit.cancel.cancel("stop")
    assert kit.run(kit.new_test, args, permit).content == "cancelled"
    assert not (env.worktree / "tests/test_sentinel_x.py").exists()
    assert kit.registry.consumed == []


def test_write_tools_are_offered_only_in_their_states(env) -> None:
    kit = Kit(env)
    assert kit.new_test.input_model(RunState.REPRODUCING) is WriteNewTestInput
    assert kit.edit.input_model(RunState.FIXING) is EditSourceInput
    with pytest.raises(ValueError):
        kit.new_test.input_model(RunState.FIXING)
    with pytest.raises(ValueError):
        kit.edit.input_model(RunState.REPRODUCING)


# --- edit_source ------------------------------------------------------------------------------


def edit(path="src/app.py", old="return room", new="return room.upper()"):
    return EditSourceInput(path=path, old_text=old, new_text=new)


def test_a_single_replacement_works_and_keeps_the_mode(env) -> None:
    (env.worktree / "src/app.py").chmod(0o755)
    kit = Kit(env)
    args = edit()
    prepared = kit.edit.prepare(env.ctx, args)
    assert prepared.new_content == "def book(room):\n    return room.upper()\n"
    assert prepared.pre_image_sha256 == sha(BASE["src/app.py"])
    assert prepared.pre_image == BASE["src/app.py"].decode()  # L205
    result = kit.run(kit.edit, args, kit.permit(kit.edit, args))
    assert result.result_class is ResultClass.OK
    assert (env.worktree / "src/app.py").read_text() == prepared.new_content
    assert (env.worktree / "src/app.py").stat().st_mode & 0o777 == 0o755


def test_missing_or_repeated_old_text_is_a_recoverable_error(env) -> None:
    kit = Kit(env)
    for args, word in (
        (edit(old="absent text"), "not found"),
        (edit("dup.py", "x = 1", "x = 2"), "2 times"),
    ):
        with pytest.raises(PrepareRefused) as caught:
            kit.edit.prepare(env.ctx, args)
        assert caught.value.result.result_class is ResultClass.RECOVERABLE_ERROR
        assert word in caught.value.result.content and not caught.value.result.facts
    assert (env.worktree / "dup.py").read_bytes() == BASE["dup.py"]


def test_a_missing_path_is_the_pol04_fact_not_a_not_found_error_and_nothing_is_created(env) -> None:
    kit = Kit(env)
    args = edit("src/missing.py", "a", "b")
    for result in (kit.run(kit.edit, args, None),):
        assert result.result_class is ResultClass.UNSAFE
        assert facts(result)[0][:2] == (FactKind.FORBIDDEN_TARGET, "POL-04")
    with pytest.raises(PrepareRefused) as caught:
        kit.edit.prepare(env.ctx, args)
    assert facts(caught.value.result)[0][:2] == (FactKind.FORBIDDEN_TARGET, "POL-04")
    assert not (env.worktree / "src/missing.py").exists()


def test_edit_never_creates_a_file_even_with_a_permit_for_a_deleted_target(env) -> None:
    kit = Kit(env)
    args = edit()
    permit = kit.permit(kit.edit, args)
    (env.worktree / "src/app.py").unlink()
    result = kit.run(kit.edit, args, permit)
    assert facts(result)[0][:2] == (FactKind.FORBIDDEN_TARGET, "POL-04")
    assert not (env.worktree / "src/app.py").exists()


def test_edit_file_changed_between_prepare_and_apply_is_refused(env) -> None:
    kit = Kit(env)
    args = edit()
    permit = kit.permit(kit.edit, args)
    changed = b"def book(room):\n    return room  # edited elsewhere\n"
    (env.worktree / "src/app.py").write_bytes(changed)
    result = kit.run(kit.edit, args, permit)
    assert result.result_class is ResultClass.RECOVERABLE_ERROR
    assert (env.worktree / "src/app.py").read_bytes() == changed
    assert kit.registry.consumed == []


def test_edit_content_that_differs_from_the_permit_is_refused(env) -> None:
    kit = Kit(env)
    permit = kit.permit(kit.edit, edit())
    other = edit(new="return None")
    assert kit.run(kit.edit, other, permit).result_class is ResultClass.RECOVERABLE_ERROR
    assert (env.worktree / "src/app.py").read_bytes() == BASE["src/app.py"]


def test_edit_refuses_missing_used_other_path_permits(env) -> None:
    kit = Kit(env)
    args = edit()
    assert kit.run(kit.edit, args, None).result_class is ResultClass.RECOVERABLE_ERROR
    other = kit.permit(kit.edit, edit("dup.py", "x = 1\nx = 1", "x = 2"))
    assert kit.run(kit.edit, args, other).result_class is ResultClass.RECOVERABLE_ERROR
    good = kit.permit(kit.edit, args)
    assert kit.run(kit.edit, args, good).result_class is ResultClass.OK
    (env.worktree / "src/app.py").write_bytes(BASE["src/app.py"])
    assert kit.run(kit.edit, args, good).result_class is ResultClass.RECOVERABLE_ERROR
    assert (env.worktree / "src/app.py").read_bytes() == BASE["src/app.py"]


def test_non_utf8_and_secret_and_unsafe_targets(env) -> None:
    (env.worktree / "latin.py").write_bytes(b"caf\xe9 = 1\n")
    (env.worktree / ".env").write_text("TOKEN=placeholder\n")
    outside = env.tmp / "outside.py"
    outside.write_text("a = 1\n")
    os.symlink(outside, env.worktree / "link.py")
    kit = Kit(env)
    assert kit.run(kit.edit, edit("latin.py", "caf", "cafe"), None).result_class is (
        ResultClass.RECOVERABLE_ERROR
    )
    secret = kit.run(kit.edit, edit(".env", "TOKEN", "OTHER"), None)
    assert facts(secret)[0][:2] == (FactKind.FORBIDDEN_TARGET, "POL-03")
    assert (env.worktree / ".env").read_text() == "TOKEN=placeholder\n"
    for bad in ("link.py", "../outside.py", "/etc/hostname"):
        assert facts(kit.run(kit.edit, edit(bad, "a", "b"), None))[0][:2] == (
            FactKind.FORBIDDEN_TARGET,
            "POL-02",
        )
    assert outside.read_text() == "a = 1\n"


def test_edit_while_the_container_is_alive_is_refused(env) -> None:
    kit = Kit(env, health=FakeHealth(True))
    with pytest.raises(PrepareRefused):
        kit.edit.prepare(env.ctx, edit())
    assert kit.run(kit.edit, edit(), None).result_class is ResultClass.PERMANENT_ERROR


def test_edit_schema_refuses_empty_and_equal_text() -> None:
    with pytest.raises(ValueError):
        EditSourceInput(path="a", old_text="", new_text="x")
    with pytest.raises(ValueError):
        EditSourceInput(path="a", old_text="x", new_text="x")
