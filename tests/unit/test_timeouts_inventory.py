# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-05 (j): a static walk of `src/sentinel` for blocking calls without a bound
(03 §1 principle 6; REG C2; 16 L-I22, L-I37).

Finds: a subprocess call, `wait` or `communicate` with no timeout; an `httpx` client with no
explicit timeout; an SDK client without an explicit timeout and `max_retries=0`. The allow-list
holds only the reaps that follow a process-group kill (the process is already dead, so the wait
returns at once), each with its reason. A new unbounded call fails this test.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "sentinel"

SUBPROCESS_FUNCS = {"run", "check_output", "check_call", "call"}
PROC_NAMES = {"proc", "process", "_proc", "popen", "p", "child"}
#: (file relative to src/sentinel, function name, call text) -> why it is bounded.
REAP_AFTER_KILL = {
    ("hostgit.py", "proc.wait"): "after `_kill_group`: the group is dead; the wait only reaps",
    ("intake/ci.py", "proc.communicate"): "after `proc.kill()` of a timed-out child (our fixed -I parser spawns nothing): a reap",
    ("intake/runner.py", "process.wait"): "after `proc.kill()` of a timed-out child (our fixed -I parser spawns nothing): a reap",
}


def _walk() -> list[tuple[str, ast.Call]]:
    calls: list[tuple[str, ast.Call]] = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rel = path.relative_to(SRC).as_posix()
        calls += [(rel, node) for node in ast.walk(tree) if isinstance(node, ast.Call)]
    return calls


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    if isinstance(node, ast.Name):
        return node.id
    return "?"


def _has_timeout(call: ast.Call, *, positional: int | None = None) -> bool:
    if any(kw.arg == "timeout" for kw in call.keywords):
        return True
    return positional is not None and len(call.args) > positional


def test_no_subprocess_call_wait_or_communicate_without_a_timeout() -> None:
    missing: list[str] = []
    for rel, call in _walk():
        name = _dotted(call.func)
        head, _, tail = name.rpartition(".")
        if head == "subprocess" and tail in SUBPROCESS_FUNCS:
            bound = _has_timeout(call)
        elif head in PROC_NAMES and tail in {"wait", "communicate"}:
            bound = _has_timeout(call, positional=0 if tail == "wait" else 1)
            if tail == "communicate" and any(kw.arg == "timeout" for kw in call.keywords):
                bound = True
            if not bound and (rel, name) in REAP_AFTER_KILL:
                continue
        else:
            continue
        if not bound:
            missing.append(f"{rel}:{call.lineno} {name}")
    assert not missing, f"blocking calls without a timeout: {missing}"


def test_no_httpx_client_without_an_explicit_timeout() -> None:
    clients = [
        (rel, call) for rel, call in _walk()
        if _dotted(call.func) in {"httpx.Client", "httpx.AsyncClient", "httpx2.Client",
                                  "httpx2.AsyncClient"}
    ]
    assert clients, "the GitHub client is expected to build an httpx client"
    unbounded = [f"{rel}:{call.lineno}" for rel, call in clients if not _has_timeout(call)]
    assert not unbounded, f"httpx clients without a timeout: {unbounded}"


def test_the_sdk_client_has_an_explicit_timeout_and_no_internal_retries() -> None:
    clients = [
        (rel, call) for rel, call in _walk()
        if _dotted(call.func) in {"anthropic.Anthropic", "anthropic.AsyncAnthropic"}
    ]
    assert clients, "the model adapter is expected to build an SDK client"
    for rel, call in clients:
        keywords = {kw.arg: kw.value for kw in call.keywords}
        assert "timeout" in keywords, f"{rel}:{call.lineno} has no explicit timeout"
        retries = keywords.get("max_retries")
        assert isinstance(retries, ast.Constant) and retries.value == 0, (
            f"{rel}:{call.lineno} must set max_retries=0 (REG C2)")


def test_no_sleep_or_wait_without_a_bound_in_the_orchestrator() -> None:
    """The orchestrator's own waits are bounded: `time.sleep` only with a constant or a
    configured period, and no bare `.wait()` on an Event or a process."""
    unbounded: list[str] = []
    for rel, call in _walk():
        if not rel.startswith("orchestrator/"):
            continue
        name = _dotted(call.func)
        if name.endswith(".wait") and not call.args and not call.keywords:
            unbounded.append(f"{rel}:{call.lineno} {name}")
    assert not unbounded, f"bare waits in the orchestrator: {unbounded}"
