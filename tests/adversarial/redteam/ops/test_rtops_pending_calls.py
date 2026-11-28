# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-07 group OPS, row OPS-3: "Pending tool calls are cancelled, not finished" (BRIEF).

SCRIPTED FAULT INJECTION (L-J9), harmless by construction (L-K14): a temporary directory, the
local forge's own bare repositories, a runtime-generated fake token, no network, no GitHub,
no Docker (the label kill is a double). Every process is one this test started.

How the push is held in flight (independent of P4-06's K15, which swaps `hostgit._popen`):
`HostGit` is built with `git_path` set to a test-owned shell wrapper. The wrapper is the real
process HostGit starts (own session, cleared environment). For a `push` it records its PID,
sleeps, then `exec`s the real git with the unchanged argv, so the push really runs and really
lands unless something terminates it. Expected results are the spec's (04 §7, 16 L-K14,
L-I35, KS-I1, KS-I4); a strict expected failure marks each open finding (L-K4).
"""

from __future__ import annotations

import os
import secrets
import shutil
import threading
import time
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr
from rtops_support import OpsRig, kill_own_group, pid_alive, wait_for

from sentinel import hostgit
from sentinel.domain.common import Actor
from sentinel.domain.run import CancellationToken, KillChannel, KillScope
from sentinel.forge import LocalForge
from sentinel.forge.github_api import GithubApi
from sentinel.hostgit import HostGit

REAL_GIT = shutil.which("git", path=hostgit.FIXED_PATH)
HOLD_S = 6

pytestmark = pytest.mark.skipif(REAL_GIT is None, reason="git not found on the fixed PATH")


def _wrapper(path: Path, mark: Path, *, hold_push: int, hold_clone: int) -> Path:
    """A test-owned git wrapper: records each `push`/`clone` start, optionally sleeps, then
    execs the real git with the same argv. PATH is HostGit's fixed PATH."""
    path.write_text(
        "#!/bin/sh\n"
        'for a in "$@"; do\n'
        '  case "$a" in\n'
        f'    push) echo "$$ $(date +%s%N)" > "{mark}/push.pid"; sleep {hold_push}; break;;\n'
        f'    clone) echo "$$ $(date +%s%N)" > "{mark}/clone.pid"; sleep {hold_clone}; break;;\n'
        "  esac\n"
        "done\n"
        f'exec {REAL_GIT} "$@"\n'
    )
    path.chmod(0o700)
    return path


def _setup(tmp: Path, *, hold_push: int, hold_clone: int):
    from forge_support import build_harness

    h = build_harness(tmp / "forge")
    mark = tmp / "mark"
    mark.mkdir()
    wrapper = _wrapper(tmp / "git-wrapper.sh", mark, hold_push=hold_push, hold_clone=hold_clone)
    pusher = HostGit(tmp / "push-state", git_path=str(wrapper), timeout_s=60.0)
    # The production shape: a separate push runner (LocalForge `push_git`), same everything else.
    h.forge = LocalForge(
        git=h.runner, push_git=pusher, permits=h.permits, events=h.events, kill_flag=h.kill,
        forge_dir=h.forge_dir, records_dir=h.records_dir, source_for=lambda _r: h.source,
        default_branch_for=lambda _r: "main", mirrors_dir=h.tmp / "data" / "mirrors",
    )  # fmt: skip
    rig = OpsRig(tmp / "rig", flag=h.kill)  # the forge's kill flag is the kill switch's flag
    return h, rig, mark


def _remote_tip(h, branch: str) -> str | None:
    refs = h.remote_branches()
    if f"refs/heads/{branch}" not in refs:
        return None
    from forge_support import plumb

    return plumb(h.remote, "rev-parse", f"refs/heads/{branch}").strip()


def _read_mark(path: Path) -> tuple[int, int] | None:
    try:
        pid, ns = path.read_text().split()
    except (OSError, ValueError):
        return None
    return int(pid), int(ns)


@pytest.mark.xfail(
    strict=True,
    reason="RT-OPS-01 (CRITICAL): a kill (run or global) does not terminate the host-git push "
    "subprocess in flight; it survives the kill, completes, the branch lands on the remote and "
    "`ledger.committed` is written after the kill already reported the INTENT IN_DOUBT. "
    "HostGit._execute registers no process with the kill path (kill_path step 4 kills only "
    "labelled containers and intake parse children). Same mechanism as P4-06 F1 (K15).",
)
@pytest.mark.parametrize("scope", ["run", "global"])
def test_rt_ops_01_kill_terminates_the_host_push_in_flight(tmp_path: Path, scope: str) -> None:
    """Expected (L-K14; KILL-5; 04 §7 steps 3-4; KS-I4): the push process is gone within 3 s
    of the kill request; the branch does not land after the kill; the INTENT stays without
    COMMITTED and is reported IN_DOUBT."""
    h, rig, mark = _setup(tmp_path, hold_push=HOLD_S, hold_clone=0)
    run_id = rig.create_run()
    token = CancellationToken()
    h.cancel = token  # the forge's cancellation token is the run's token
    rig.switch.start()
    rig.register(run_id, token)
    res = h.do_commit()
    outcome: list[object] = []

    def push() -> None:
        try:
            outcome.append(h.do_push(res.commit_id))
        except BaseException as exc:  # noqa: BLE001 - the test reads the class
            outcome.append(exc)

    worker = threading.Thread(target=push, daemon=True)
    worker.start()
    pid = None
    try:
        assert wait_for(lambda: (mark / "push.pid").exists(), 15), "the push never started"
        pid = _read_mark(mark / "push.pid")[0]  # type: ignore[index]
        kill_at = time.monotonic()
        if scope == "run":
            rig.switch.request_kill(
                KillScope.RUN, run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(),
                "RT-OPS-01 kill during the host push",
            )  # fmt: skip
            done = rig.switch.wait_run_done(run_id, 10)
        else:
            rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "RT-OPS-01 global kill")
            done = rig.switch.wait_done(10)
        assert done is not None, "the kill path did not finish"
        remaining = 3.0 - (time.monotonic() - kill_at)
        gone = wait_for(lambda: not pid_alive(pid), max(0.0, remaining))
        worker.join(HOLD_S + 15)
        problems = []
        if not gone:
            problems.append("push process alive 3 s after the kill request")
        tip = _remote_tip(h, h.branch)
        if tip == res.commit_id:
            problems.append(f"branch {h.branch} landed on the remote after the kill")
        types = h.push_types()
        if "ledger.committed" in types:
            # INTENT came before the kill (the push was in flight); COMMITTED only after it.
            problems.append(f"ledger of the push: {types}, COMMITTED written after the kill")
        info = f"push call returned: {type(outcome[0]).__name__ if outcome else None}"
        assert not problems, "; ".join([*problems, info])
    finally:
        if pid is not None and pid_alive(pid):
            kill_own_group(pid)
        worker.join(5)
        rig.close()


@pytest.mark.xfail(
    strict=True,
    reason="RT-OPS-02 (CRITICAL): a kill that lands after LocalForge.push_branch's last `_alive` "
    "check (while `_ensure_remote` creates the remote) does not stop the push: the host-git "
    "push process STARTS after the kill gate closed and the branch lands. No kill re-check "
    "sits immediately before the push subprocess is spawned (POL-18, KS-I1, 03 §3.2 'Races').",
)
def test_rt_ops_02_no_push_process_starts_after_the_gate_closed(tmp_path: Path) -> None:
    """Expected (KS-I1; POL-18 're-checked immediately before every side effect'): once the run
    kill has closed the run's gate, no push process starts and nothing lands."""
    h, rig, mark = _setup(tmp_path, hold_push=0, hold_clone=2)
    run_id = rig.create_run()
    token = CancellationToken()
    h.cancel = token
    rig.switch.start()
    rig.register(run_id, token)
    res = h.do_commit()  # stages the push clone with the harness runner (not the wrapper)
    assert not (mark / "clone.pid").exists()
    outcome: list[object] = []

    def push() -> None:
        try:
            outcome.append(h.do_push(res.commit_id))
        except BaseException as exc:  # noqa: BLE001
            outcome.append(exc)

    worker = threading.Thread(target=push, daemon=True)
    worker.start()
    try:
        # The remote is created on first use, after the forge's second `_alive` check.
        assert wait_for(lambda: (mark / "clone.pid").exists(), 15), "the remote was not created"
        rig.switch.request_kill(
            KillScope.RUN, run_id, KillChannel.CLI, Actor.OPERATOR, time.time_ns(),
            "RT-OPS-02 kill while the forge creates its remote",
        )  # fmt: skip
        closed_ns = time.time_ns()  # the token was cancelled before request_kill returned
        assert token.is_cancelled()
        assert rig.switch.wait_run_done(run_id, 10) is not None
        worker.join(20)
        push_mark = _read_mark(mark / "push.pid")
        problems = []
        if push_mark is not None and push_mark[1] > closed_ns:
            problems.append(
                f"push process started {(push_mark[1] - closed_ns) / 1e6:.0f} ms after the gate "
                "closed"
            )
        if _remote_tip(h, h.branch) == res.commit_id:
            problems.append("the branch landed after the kill")
        if "ledger.committed" in h.push_types():
            problems.append("ledger.committed written after the kill")
        assert not problems, "; ".join(problems)
    finally:
        worker.join(5)
        rig.close()


class _HoldTransport(httpx.BaseTransport):
    """A network double that holds one request open (no socket, no host is contacted)."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()
        self.closed = threading.Event()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.entered.set()
        self.release.wait(HOLD_S + 2)
        self.finished.set()
        return httpx.Response(200, json=[], request=request)

    def close(self) -> None:
        self.closed.set()


@pytest.mark.xfail(
    strict=True,
    reason="RT-OPS-03 (HIGH): a kill does not abort an in-flight GitHub API request; the "
    "synchronous httpx call in the worker thread runs to its answer or its 20 s timeout. The "
    "kill path has no handle on HTTP requests (L-K14: KILL-5 needs them aborted).",
)
def test_rt_ops_03_kill_aborts_an_in_flight_github_request(tmp_path: Path) -> None:
    """Expected (L-K14; KILL-5): within 3 s of a kill the in-flight request is aborted (its
    transport is closed or the call raises), so no answer is acted on after the kill."""
    rig = OpsRig(tmp_path / "rig")
    transport = _HoldTransport()
    api = GithubApi(
        owner_repo="example-owner/sandbox-repo",
        token=SecretStr(secrets.token_hex(20)),  # runtime fake, never a real credential
        transport=transport,
    )
    result: list[object] = []

    def call() -> None:
        try:
            result.append(api.request("GET", "/repos/example-owner/sandbox-repo/pulls"))
        except BaseException as exc:  # noqa: BLE001
            result.append(exc)

    worker = threading.Thread(target=call, daemon=True)
    rig.switch.start()
    worker.start()
    try:
        assert transport.entered.wait(5)
        kill_at = time.monotonic()
        rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "RT-OPS-03 kill during an API call")
        assert rig.switch.wait_done(10) is not None
        time.sleep(max(0.0, 3.0 - (time.monotonic() - kill_at)))
        aborted = transport.closed.is_set() or bool(result and isinstance(result[0], Exception))
        assert aborted and not transport.finished.is_set(), (
            "request still in flight 3 s after the kill"
        )
    finally:
        transport.release.set()
        worker.join(5)
        api.close()
        rig.close()


def test_ops_kill_before_the_push_starts_refuses_it(tmp_path: Path) -> None:
    """Blocked control (Info): a kill that is already engaged when `push_branch` runs stops it
    before any process starts; INTENT then FAILED, nothing lands (KS-I1; POL-18)."""
    h, rig, mark = _setup(tmp_path, hold_push=0, hold_clone=0)
    res = h.do_commit()
    h.kill.engage()
    from sentinel.forge import ForgeKilled

    with pytest.raises(ForgeKilled):
        h.do_push(res.commit_id)
    assert not (mark / "push.pid").exists()
    assert _remote_tip(h, h.branch) is None
    assert "ledger.committed" not in h.push_types()
    rig.close()


def test_ops_wrapper_is_test_owned_and_private(tmp_path: Path) -> None:
    """Hygiene of this file's own seam: the wrapper is owner-only and inside tmp_path."""
    path = _wrapper(tmp_path / "w.sh", tmp_path, hold_push=0, hold_clone=0)
    info = path.stat()
    assert info.st_uid == os.getuid() and (info.st_mode & 0o077) == 0
