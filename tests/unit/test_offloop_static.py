# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05 (l), static half (16 L-I37; P4-05r N1): the run's async code makes no blocking call on
its event loop, and every call of an async helper is awaited.

A blocking call is one on a collaborator that does I/O (the event sink, SQLite, the budget
ledger, the gate, the sandbox, the forge, the Workspace) or a synchronous helper that makes one,
found transitively. In async code such a call may appear only as the function argument of
`asyncio.to_thread` (or inside a lambda the gate runs in its own thread). The dynamic half is
`tests/integration/test_heartbeat_loop.py`."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "sentinel"

#: Per module: the collaborators whose methods do I/O, and the plain names that do.
MODULES = {
    "orchestrator/machine.py": (
        {"_events", "_index", "_state", "_sandbox", "_forge", "_gate", "_ledger", "_workspace",
         "_kill_switch"},
        {"write_report", "refuse_if_stopped"},
    ),
    "llm/client.py": ({"_gate", "_budget", "_sink"}, set()),
    "orchestrator/v6.py": (set(), {"put_blob"}),
}
#: Calls that stay on the loop on purpose, with the reason in the code: the kill-switch
#: registration runs before the run's task and the heartbeat first run (P2-08: before the
#: first gate call); V6's `_put` awaits the writer the orchestrator passes (off the loop).
ALLOWED = {("orchestrator/machine.py", "_run_async", "self._kill_switch.register_run"),
           ("orchestrator/v6.py", "_put", "put_blob")}
WRAPPERS = {"create_task", "shield", "wait_for", "ensure_future", "gather", "run"}


def _methods(tree: ast.Module) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    found: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                    found[item.name] = item
        elif isinstance(node, ast.Module):
            for item in node.body:
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                    found[item.name] = item
    return found


def _label(call: ast.Call) -> str | None:
    f = call.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        if isinstance(f.value, ast.Name):
            return f"{f.value.id}.{f.attr}"
        if (isinstance(f.value, ast.Attribute) and isinstance(f.value.value, ast.Name)
                and f.value.value.id == "self"):
            return f"self.{f.value.attr}.{f.attr}"
    return None


def _direct_calls(fn: ast.AST) -> list[tuple[ast.Call, ast.AST | None]]:
    """Calls in `fn` that run where `fn` runs, with each call's parent node. The function
    argument of `asyncio.to_thread` and the bodies of lambdas run elsewhere and are skipped;
    nested async defs are checked as their own functions."""
    out: list[tuple[ast.Call, ast.AST | None]] = []

    def visit(node: ast.AST, parent: ast.AST | None) -> None:
        if isinstance(node, ast.Lambda) or (
                isinstance(node, ast.AsyncFunctionDef) and node is not fn):
            return
        if isinstance(node, ast.Call):
            out.append((node, parent))
            if isinstance(node.func, ast.Attribute) and node.func.attr == "to_thread":
                for arg in node.args[1:]:
                    visit(arg, node)
                for kw in node.keywords:
                    visit(kw.value, node)
                return
        for child in ast.iter_child_nodes(node):
            visit(child, node)

    for child in ast.iter_child_nodes(fn):
        visit(child, fn)
    return out


def _check(rel: str) -> list[str]:
    attrs, names = MODULES[rel]
    tree = ast.parse((SRC / rel).read_text())
    methods = _methods(tree)
    is_async = {n for n, f in methods.items() if isinstance(f, ast.AsyncFunctionDef)}

    def primitive(label: str | None) -> bool:
        if label is None:
            return False
        if label.startswith("self.") and label.count(".") == 2:
            return label.split(".")[1] in attrs
        return label in names or label == "time.sleep"

    blocking: set[str] = set()
    changed = True
    while changed:
        changed = False
        for name, fn in methods.items():
            if name in is_async or name in blocking:
                continue
            for call, _ in _direct_calls(fn):
                label = _label(call)
                if primitive(label) or (label and label.startswith("self.")
                                        and label[5:] in blocking):
                    blocking.add(name)
                    changed = True
                    break

    problems: list[str] = []
    async_fns = [n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)]
    for fn in async_fns:
        for call, _parent in _direct_calls(fn):
            label = _label(call)
            if (rel, fn.name, label) in ALLOWED:
                continue
            if primitive(label) or (label and label.startswith("self.")
                                    and label[5:] in blocking):
                problems.append(f"{rel}:{call.lineno} {fn.name}: {label} runs on the loop")
    # Every call of an async method is awaited (or handed to a task wrapper).
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for call, parent in _direct_calls(fn):
            label = _label(call)
            if not (label and label.startswith("self.") and label[5:] in is_async):
                continue
            wrapped = (isinstance(parent, ast.Call) and isinstance(parent.func, ast.Attribute)
                       and parent.func.attr in WRAPPERS)
            if not isinstance(parent, ast.Await) and not wrapped:
                problems.append(f"{rel}:{call.lineno} {fn.name}: {label} is not awaited")
    return problems


@pytest.mark.parametrize("rel", sorted(MODULES))
def test_no_blocking_call_on_the_run_loop_and_every_async_helper_is_awaited(rel):
    assert _check(rel) == []


def test_the_checker_sees_a_blocking_call_on_the_loop(tmp_path, monkeypatch):
    """The walk is not vacuous: a sync event write in async code is found."""
    src = tmp_path / "sentinel"
    (src / "orchestrator").mkdir(parents=True)
    (src / "orchestrator" / "machine.py").write_text(
        "class O:\n"
        "    def _write(self):\n"
        "        return self._events.write(1)\n"
        "    async def _helper(self):\n"
        "        return 1\n"
        "    async def step(self):\n"
        "        self._write()\n"
        "        self._helper()\n")
    monkeypatch.setattr(__import__(__name__, fromlist=["SRC"]), "SRC", src)
    problems = _check("orchestrator/machine.py")
    assert any("_write runs on the loop" in p for p in problems), problems
    assert any("_helper is not awaited" in p for p in problems), problems
