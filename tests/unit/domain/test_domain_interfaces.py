# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Interface shape checks: the GATE-02 walk over every public Forge and Sandbox method, the
exact exempt list of 13 §2 L18, the refuse-all registry (14 L191), and the seam table."""

from __future__ import annotations

import importlib
import inspect

import pytest
from domain_examples import PERMIT_BINDING, example

from sentinel.domain import forge, policy, sandbox, seams, tools
from sentinel.domain.common import public_methods
from sentinel.domain.policy import Permit, PermitRefused, RefuseAllPermitRegistry


def _permit_parameter(cls: type, method: str) -> inspect.Parameter | None:
    signature = inspect.signature(getattr(cls, method))
    return signature.parameters.get("permit")


def test_sandbox_exempt_list_is_exactly_the_three_of_l18() -> None:
    assert sandbox.SANDBOX_PERMIT_EXEMPT_METHODS == {
        "kill_by_label",
        "reap_startup",
        "health_check",
    }


def test_gate02_walk_sandbox() -> None:
    methods = public_methods(sandbox.Sandbox)
    assert methods == sandbox.SANDBOX_ACTION_METHODS | sandbox.SANDBOX_PERMIT_EXEMPT_METHODS
    assert not sandbox.SANDBOX_ACTION_METHODS & sandbox.SANDBOX_PERMIT_EXEMPT_METHODS
    for name in sandbox.SANDBOX_ACTION_METHODS:
        param = _permit_parameter(sandbox.Sandbox, name)
        assert param is not None, f"Sandbox.{name} takes no permit"
        assert param.kind is inspect.Parameter.KEYWORD_ONLY
        assert param.default is inspect.Parameter.empty, f"Sandbox.{name}: permit has a default"
        assert param.annotation in (Permit, "Permit")
        assert "cancel" in inspect.signature(getattr(sandbox.Sandbox, name)).parameters
    for name in sandbox.SANDBOX_PERMIT_EXEMPT_METHODS:
        assert _permit_parameter(sandbox.Sandbox, name) is None


def test_gate02_walk_forge_has_no_exempt_method() -> None:
    assert forge.FORGE_PERMIT_EXEMPT_METHODS == frozenset()
    methods = public_methods(forge.Forge)
    assert methods == {a.value for a in forge.ForgeAction}
    for name in methods:
        param = _permit_parameter(forge.Forge, name)
        assert param is not None, f"Forge.{name} takes no permit"
        assert param.kind is inspect.Parameter.KEYWORD_ONLY
        assert param.default is inspect.Parameter.empty


def test_sandbox_action_vocabulary_is_l157() -> None:
    assert {a.value for a in sandbox.SandboxAction} == {
        "run_tests",
        "v1_rerun",
        "v2",
        "v3_suite",
        "v4_lint",
        "prepare_from_revision",
        "prepare_from_tree",
        "release",
    }


def test_refuse_all_registry_refuses_everything() -> None:
    registry = RefuseAllPermitRegistry()
    permit = Permit.model_validate(example(Permit))
    binding = policy.PermitBinding.model_validate(PERMIT_BINDING)
    for call in (registry.verify, registry.consume):
        with pytest.raises(PermitRefused):
            call(permit, binding)
        with pytest.raises(PermitRefused):
            call(None, binding)
    assert public_methods(RefuseAllPermitRegistry) == public_methods(policy.PermitRegistry)


def test_permit_tools_are_l18() -> None:
    assert {t.value for t in tools.PERMIT_TOOLS} == {"write_new_test", "edit_source", "run_tests"}
    execute = inspect.signature(tools.Tool.execute).parameters
    assert execute["permit"].kind is inspect.Parameter.KEYWORD_ONLY


def test_seam_paths_name_owned_modules() -> None:
    assert set(seams.SEAM_PATHS) == {
        "create_run",
        "start_run",
        "stop_request",
        "arm",
        "ingest_text",
        "serve",
        "create_app",
        "make_event_sink",
        "build_image",
        "request_kill",
    }
    for path in seams.SEAM_PATHS.values():
        module, _, attribute = path.partition(":")
        assert module.startswith("sentinel.") and attribute.isidentifier()
    # The seams are owned by other tasks; none may live in domain/.
    assert not any(p.startswith("sentinel.domain") for p in seams.SEAM_PATHS.values())


def test_create_run_has_the_test_only_model_adapter_seam() -> None:
    params = inspect.signature(seams.CreateRun.__call__).parameters
    assert list(params)[:4] == ["self", "work_item", "profile", "trigger"]
    assert params["trigger"].default == seams.DEFAULT_TRIGGER
    assert params["model_adapter"].kind is inspect.Parameter.KEYWORD_ONLY
    assert params["model_adapter"].default is None
    assert seams.DEFAULT_TRIGGER.actor.value == "operator"
    assert seams.DEFAULT_TRIGGER.channel == "cli"


def test_stop_request_signature() -> None:
    params = inspect.signature(seams.StopRequest.__call__).parameters
    assert list(params) == ["self", "reason", "actor", "scope", "settings"]
    assert params["scope"].default is sandbox.ContainerScope.INSTANCE
    assert params["settings"].kind is inspect.Parameter.KEYWORD_ONLY


def test_domain_imports_no_implementation_package() -> None:
    # domain/ is the bottom layer: it imports only the standard library and pydantic.
    for name in ("common", "events", "forge", "llm", "policy", "sandbox", "seams", "tools"):
        module = importlib.import_module(f"sentinel.domain.{name}")
        source = inspect.getsource(module)
        for line in source.splitlines():
            if line.startswith(("import ", "from ")) and "sentinel" in line:
                assert line.split()[1].startswith("sentinel.domain"), line
