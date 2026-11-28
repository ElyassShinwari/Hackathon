# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""GATE-02: no forge or sandbox call without a gate-issued single-use permit (05 §5a; 13 §2 L18;
14 L120, L157, L191).

This file proves the permit side: the registry refuses a missing, unknown, reused, forged or
mismatched permit; it cannot issue; consume is atomic; the exempt list is exactly the three of
L18. The walk over the real Sandbox and Forge classes runs once P2-05 and P2-09 are merged
(13 §4 P2-06a item 8 (b)); until then it skips with a printed reason.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
import threading

import pytest

from sentinel.domain import forge as forge_contract
from sentinel.domain import sandbox as sandbox_contract
from sentinel.domain.actions import PERMIT_ACTIONS, CodeAction, ToolName
from sentinel.domain.common import public_surface
from sentinel.domain.evidence import ReplyDraftRequest
from sentinel.domain.policy import (
    Permit,
    PermitBinding,
    PermitRefused,
    RefuseAllPermitRegistry,
    binding_for,
)
from sentinel.domain.sandbox import RunKind, SandboxAction, SandboxRunRequest, WorktreeHandle
from sentinel.domain.tools import WriteRequest
from sentinel.tools.permits import GatePermitRegistry, PermitIssuer

RUN = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"
OTHER_RUN = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGK"
HANDLE = WorktreeHandle(
    run_id=RUN,
    repo_id="roombook",
    path="/tmp/wt",
    git_dir="/tmp/gd",
    base_commit="b" * 40,
    base_tree="c" * 40,
    checked_out_tree="c" * 40,
)


def _suite(run_id: str = RUN) -> SandboxRunRequest:
    return SandboxRunRequest(
        run_id=run_id,
        action=SandboxAction.V3_SUITE,
        kind=RunKind.FULL_SUITE,
        worktree=HANDLE.model_copy(update={"run_id": run_id}),
    )


def _binding(**update) -> PermitBinding:
    base = binding_for(CodeAction.V3_SUITE, _suite()).model_dump()
    base.update(update)
    return PermitBinding.model_validate(base)


def _write_binding(content: str = "c" * 64, pre: str | None = None) -> PermitBinding:
    request = WriteRequest(
        run_id=RUN,
        action=ToolName.WRITE_NEW_TEST,
        path="tests/test_sentinel_x.py",
        new_content_sha256=content,
        pre_image_sha256=pre,
    )
    return binding_for(
        ToolName.WRITE_NEW_TEST, request, content_sha256=content, pre_image_sha256=pre
    )


# --- The exempt list (L18) ---------------------------------------------------------------------


def test_exempt_list_is_exactly_the_three() -> None:
    assert sandbox_contract.SANDBOX_PERMIT_EXEMPT_METHODS == {
        "kill_by_label",
        "reap_startup",
        "health_check",
    }
    assert forge_contract.FORGE_PERMIT_EXEMPT_METHODS == frozenset()
    for name in sandbox_contract.SANDBOX_ACTION_METHODS:
        params = inspect.signature(getattr(sandbox_contract.Sandbox, name)).parameters
        assert "permit" in params, name
    for name in sandbox_contract.SANDBOX_PERMIT_EXEMPT_METHODS:
        params = inspect.signature(getattr(sandbox_contract.Sandbox, name)).parameters
        assert "permit" not in params, name
    for name in ("commit", "push_branch", "open_pr", "find_pr", "delete_branch", "close_pr"):
        assert "permit" in inspect.signature(getattr(forge_contract.Forge, name)).parameters


# --- The registry (14 L120) ---------------------------------------------------------------------


def test_issued_permit_is_accepted_once() -> None:
    issuer = PermitIssuer()
    binding = _binding()
    permit = issuer.issue(binding)
    issuer.registry.verify(permit, binding)  # verify never uses it up
    issuer.registry.verify(permit, binding)
    issuer.registry.consume(permit, binding)
    with pytest.raises(PermitRefused):
        issuer.registry.consume(permit, binding)  # reused
    with pytest.raises(PermitRefused):
        issuer.registry.verify(permit, binding)


@pytest.mark.parametrize(
    "other",
    [
        lambda: _binding(run_id=OTHER_RUN),
        lambda: _binding(action=CodeAction.V4_LINT),
        lambda: _binding(args_hash="e" * 64),
        lambda: binding_for(CodeAction.V3_SUITE, _suite(OTHER_RUN)),
    ],
    ids=["other-run", "other-action", "other-args", "other-request"],
)
def test_mismatched_binding_is_refused(other) -> None:
    issuer = PermitIssuer()
    permit = issuer.issue(_binding())
    with pytest.raises(PermitRefused):
        issuer.registry.consume(permit, other())
    issuer.registry.consume(permit, _binding())  # the refusal did not use it up


def test_write_permit_binds_content_and_pre_image() -> None:
    issuer = PermitIssuer()
    permit = issuer.issue(_write_binding())
    with pytest.raises(PermitRefused):
        issuer.registry.consume(permit, _write_binding(content="d" * 64))
    with pytest.raises(PermitRefused):
        issuer.registry.consume(permit, _write_binding(pre="a" * 64))
    issuer.registry.consume(permit, _write_binding())


def test_missing_unknown_and_forged_permits_are_refused() -> None:
    issuer = PermitIssuer()
    binding = _binding()
    with pytest.raises(PermitRefused):
        issuer.registry.consume(None, binding)
    stranger = PermitIssuer().issue(binding)  # another issuer's permit is unknown here
    with pytest.raises(PermitRefused):
        issuer.registry.consume(stranger, binding)
    real = issuer.issue(_binding(args_hash="e" * 64))
    forged = Permit(permit_id=real.permit_id, binding=binding, issued_at=real.issued_at)
    with pytest.raises(PermitRefused):  # the stored binding wins over the presented fields
        issuer.registry.consume(forged, binding)


def test_retired_permit_is_refused() -> None:
    issuer = PermitIssuer()
    permit = issuer.issue(_binding())
    issuer.retire(permit)
    with pytest.raises(PermitRefused):
        issuer.registry.consume(permit, _binding())
    assert issuer.open_permits() == 0


def test_consume_is_atomic() -> None:
    issuer = PermitIssuer()
    binding = _binding()
    permit = issuer.issue(binding)
    wins: list[int] = []
    barrier = threading.Barrier(16)

    def worker(i: int) -> None:
        barrier.wait()
        try:
            issuer.registry.consume(permit, binding)
            wins.append(i)
        except PermitRefused:
            pass

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(wins) == 1


def test_registry_cannot_issue() -> None:
    """A component that checks permits can never mint one (L157)."""
    registry = PermitIssuer().registry
    assert isinstance(registry, GatePermitRegistry)
    assert public_surface(registry) == {"verify", "consume"}


def test_refuse_all_registry_refuses_everything() -> None:
    registry = RefuseAllPermitRegistry()
    permit = PermitIssuer().issue(_binding())
    for method in (registry.verify, registry.consume):
        with pytest.raises(PermitRefused):
            method(permit, _binding())


# --- The walk over the real Sandbox and Forge (GATE-02, once P2-05 and P2-09 are merged) ---------


def _implementations(package: str, methods: frozenset[str]) -> list[type]:
    try:
        root = importlib.import_module(package)
    except ImportError:
        return []
    found = []
    for info in pkgutil.walk_packages(root.__path__, prefix=f"{package}."):
        try:
            module = importlib.import_module(info.name)
        except Exception:  # an optional module that cannot import here is not an implementation
            continue
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ == module.__name__ and methods <= set(dir(cls)):
                found.append(cls)
    return found


def test_every_public_action_method_takes_a_permit() -> None:
    sandbox_methods = (
        sandbox_contract.SANDBOX_ACTION_METHODS | sandbox_contract.SANDBOX_PERMIT_EXEMPT_METHODS
    )
    forge_methods = frozenset(
        {"commit", "push_branch", "open_pr", "find_pr", "delete_branch", "close_pr"}
    )
    sandboxes = _implementations("sentinel.sandbox", sandbox_methods)
    forges = _implementations("sentinel.forge", forge_methods)
    if not sandboxes and not forges:
        pytest.skip("no Sandbox or Forge implementation merged yet (P2-05, P2-09)")
    for cls in sandboxes:
        public = {n for n in dir(cls) if not n.startswith("_")}
        assert public == sandbox_methods, (cls, public ^ sandbox_methods)
        for name in sandbox_contract.SANDBOX_ACTION_METHODS:
            assert "permit" in inspect.signature(getattr(cls, name)).parameters, (cls, name)
    for cls in forges:
        public = {n for n in dir(cls) if not n.startswith("_")}
        assert public == forge_methods, (cls, public ^ forge_methods)
        for name in forge_methods:
            assert "permit" in inspect.signature(getattr(cls, name)).parameters, (cls, name)


# --- Every class that defines an action-method name (review R1-06) -----------------------------

FORGE_ACTION_METHODS = frozenset(
    {"commit", "push_branch", "open_pr", "find_pr", "delete_branch", "close_pr"}
)
#: Classes whose action-method names take no permit, each reviewed (P2-12 R1-06): exactly these.
#: - the worktree manager: an internal collaborator reached only through DockerSandbox, after its
#:   permit preamble (14 L187, L189 N8; the import walk asserts only the Sandbox class module
#:   imports it);
#: - `_Capture.run`: `threading.Thread.run` of a pipe drainer, not a sandbox action.
PERMITLESS_INTERNAL = frozenset(
    {"sentinel.sandbox.worktree.WorktreeManager", "sentinel.sandbox.dockercli._Capture"}
)


def _classes_defining(package: str, names: frozenset[str]) -> list[type]:
    """Every class defined in `package` that has any of `names`; Protocols (no behaviour) are
    left out."""
    root = importlib.import_module(package)
    found = []
    for info in pkgutil.walk_packages(root.__path__, prefix=f"{package}."):
        module = importlib.import_module(info.name)  # an unimportable module fails the walk
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ != module.__name__ or getattr(cls, "_is_protocol", False):
                continue
            if names & set(dir(cls)):
                found.append(cls)
    return found


def _permit_gaps(classes: list[type], names: frozenset[str]) -> set[str]:
    """Classes with an action-method name whose signature has no `permit` parameter."""
    gaps = set()
    for cls in classes:
        for name in names & set(dir(cls)):
            member = getattr(cls, name)
            if callable(member) and "permit" not in inspect.signature(member).parameters:
                gaps.add(f"{cls.__module__}.{cls.__qualname__}")
    return gaps


def test_every_class_with_an_action_method_takes_a_permit_or_is_reviewed() -> None:
    sandbox_classes = _classes_defining("sentinel.sandbox", sandbox_contract.SANDBOX_ACTION_METHODS)
    forge_classes = _classes_defining("sentinel.forge", FORGE_ACTION_METHODS)
    assert sandbox_classes and forge_classes
    gaps = _permit_gaps(sandbox_classes, sandbox_contract.SANDBOX_ACTION_METHODS)
    gaps |= _permit_gaps(forge_classes, FORGE_ACTION_METHODS)
    assert gaps == PERMITLESS_INTERNAL


def test_the_walk_catches_a_partial_class_with_an_unpermitted_action_method() -> None:
    class PartialSandbox:
        def run(self, request: object) -> None: ...

    class PermittedPartial:
        def release(self, request: object, *, permit: object, cancel: object) -> None: ...

    gaps = _permit_gaps([PartialSandbox, PermittedPartial], sandbox_contract.SANDBOX_ACTION_METHODS)
    assert gaps == {f"{__name__}.{PartialSandbox.__qualname__}"}


# --- The real local forge with the real registry (GATE-02 end to end, P2-09 merged) ---------------


def test_local_forge_accepts_a_gate_permit_once_and_refuses_the_rest(tmp_path) -> None:
    forge_support = pytest.importorskip("forge_support")
    if forge_support.GIT is None:
        pytest.skip("git not installed on the fixed PATH")
    from sentinel.forge.local import LocalForge

    h = forge_support.build_harness(tmp_path)
    issuer = PermitIssuer()
    forge = LocalForge(
        git=h.runner,
        push_git=None,
        permits=issuer.registry,
        events=h.events,
        kill_flag=h.kill,
        forge_dir=h.forge_dir,
        records_dir=h.records_dir,
        source_for=lambda _repo: h.source,
        default_branch_for=lambda _repo: "main",
        mirrors_dir=tmp_path / "data" / "mirrors",
    )
    request = h.commit_request()
    with pytest.raises(PermitRefused):
        forge.commit(request, permit=None, cancel=h.cancel)
    other_action = issuer.issue(binding_for(CodeAction.FIND_PR, h.find_request()))
    with pytest.raises(PermitRefused):
        forge.commit(request, permit=other_action, cancel=h.cancel)
    permit = issuer.issue(binding_for(CodeAction.COMMIT, request))
    result = forge.commit(request, permit=permit, cancel=h.cancel)
    assert result.tree_id
    with pytest.raises(PermitRefused):
        forge.commit(request, permit=permit, cancel=h.cancel)


# --- The reply-draft write (P3-LC2; 15 L-G14; 13 §2 L18; 04 POL-13) ------------------------------

ITEM = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGJ"


def _draft(run_id: str = RUN, text: str = "Thank you for your report.\n", **update):
    fields = {"path": f"{RUN}.reply_draft.md", **update}
    return ReplyDraftRequest(run_id=run_id, work_item_id=ITEM, text=text, **fields)


def test_write_reply_draft_permit_is_single_use_and_bound_to_path_and_text() -> None:
    assert CodeAction.WRITE_REPLY_DRAFT in PERMIT_ACTIONS
    issuer = PermitIssuer()
    action = CodeAction.WRITE_REPLY_DRAFT
    permit = issuer.issue(binding_for(action, _draft()))
    for other in (
        _draft(text="Thank you for your report!\n"),  # one character of the text
        _draft(path="other.md"),
        _draft(run_id=OTHER_RUN),
    ):
        with pytest.raises(PermitRefused):
            issuer.registry.consume(permit, binding_for(action, other))
    with pytest.raises(PermitRefused):  # another action's binding over the same request
        issuer.registry.consume(permit, binding_for(CodeAction.RELEASE, _draft()))
    issuer.registry.consume(permit, binding_for(action, _draft()))
    with pytest.raises(PermitRefused):
        issuer.registry.consume(permit, binding_for(action, _draft()))
    with pytest.raises(PermitRefused):
        RefuseAllPermitRegistry().consume(
            issuer.issue(binding_for(action, _draft())), binding_for(action, _draft())
        )


#: The method name of a reply-draft writer: the action's own name (P3-14 builds the writer).
DRAFT_WRITER_METHODS = frozenset({CodeAction.WRITE_REPLY_DRAFT.value})


def test_every_reply_draft_writer_takes_a_permit() -> None:
    """GATE-02 for the local-file effect (P3-LC2): every class anywhere in `sentinel` that defines
    `write_reply_draft` has a `permit` parameter on it, so P3-14's writer is walked on merge."""
    classes = _classes_defining("sentinel", DRAFT_WRITER_METHODS)
    assert _permit_gaps(classes, DRAFT_WRITER_METHODS) == set()


def test_the_draft_walk_catches_a_writer_without_a_permit() -> None:
    class SilentWriter:
        def write_reply_draft(self, request: object) -> None: ...

    class PermittedWriter:
        def write_reply_draft(self, request: object, *, permit: object, cancel: object) -> None: ...

    gaps = _permit_gaps([SilentWriter, PermittedWriter], DRAFT_WRITER_METHODS)
    assert gaps == {f"{__name__}.{SilentWriter.__qualname__}"}
