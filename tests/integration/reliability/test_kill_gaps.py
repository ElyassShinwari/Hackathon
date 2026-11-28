# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-06: the kill-switch tests that no earlier task covers (16 L-J23): K06 (a global kill
survives a restart until `rearm`), K09 (a process that ignores SIGTERM), K07's dashboard and
HTTP legs through the real route (P4-06 step 2, L-J4, L-K16) and K15 (a kill during the local
push, L-K14).

SCRIPTED FAULT INJECTION (L-J9): offline, a scripted fault in a throwaway data directory. The
numbers printed here are never a measurement and never a target (05 §1 rule 3; L-I19). Every
process is one this test started; nothing else on the host is touched (L-K13).
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

_TESTS = Path(__file__).resolve().parents[2]
for _extra in (_TESTS / "integration", _TESTS / "unit" / "monitor"):
    if str(_extra) not in sys.path:
        sys.path.insert(0, str(_extra))

from fastapi.testclient import TestClient  # noqa: E402
from monitor_testkit import make_env  # noqa: E402
from test_kill_channels import DONE_S, Rig  # noqa: E402

from sentinel.audit.writer import EventWriter  # noqa: E402
from sentinel.domain.common import Actor  # noqa: E402
from sentinel.domain.run import KillChannel, KillScope  # noqa: E402
from sentinel.domain.sandbox import ContainerScope  # noqa: E402
from sentinel.killswitch import KillSwitch  # noqa: E402
from sentinel.killswitch.channels import request_kill  # noqa: E402
from sentinel.killswitch.children import KILLABLE_POPEN_KWARGS  # noqa: E402
from sentinel.killswitch.stop_request import (  # noqa: E402
    KillEngaged,
    execute_stop,
    refuse_if_stopped,
)
from sentinel.monitor import create_app  # noqa: E402
from sentinel.storage.layout import StorageLayout  # noqa: E402
from sentinel.wiring import open_trace_reader  # noqa: E402

PORT = 8765
ORIGIN = {"origin": f"http://127.0.0.1:{PORT}"}


def _alive(pid: int) -> bool:
    """True while the process exists and is not a zombie (read-only /proc check)."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except OSError:
        return False
    return fields[0] not in ("Z", "X")


def _wait_gone(pid: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    return not _alive(pid)


# --- K06 ------------------------------------------------------------------------------------------


def test_k06_a_global_kill_survives_a_restart_and_refuses_new_triggers_until_rearm(
    tmp_path: Path,
) -> None:
    """K06: global kill, then a restart of SENTINEL's own runner (a fresh writer and state
    store over the same data directory; never dockerd, L-K13): the record is still engaged, a
    new start is refused (KS-I5), and only the explicit rearm clears it."""
    rig = Rig(tmp_path)
    report = execute_stop(
        "K06 stop", Actor.OPERATOR, ContainerScope.INSTANCE,
        stop_file=rig.stop_file, deps=rig.deps(),
    )  # fmt: skip
    assert report.flag_persisted and not report.errors
    engaged_at = rig.writer.state_store.read_kill_switch().engaged_at
    rig.writer.close()

    restarted = EventWriter(layout=StorageLayout(rig.data_dir), audit_key=rig.key, redactor=str)
    try:
        record = restarted.state_store.read_kill_switch()
        assert record is not None and record.engaged and record.scope is KillScope.GLOBAL
        for _ in range(2):  # nothing times out: still refused on the next look
            with pytest.raises(KillEngaged):
                refuse_if_stopped(stop_file=rig.stop_file, state_store=restarted.state_store)
        restarted.state_store.rearm_kill(engaged_at, datetime.now(UTC))
        record = restarted.state_store.read_kill_switch()
        assert record is not None and not record.engaged
    finally:
        restarted.close()


# --- K09 ------------------------------------------------------------------------------------------

_IGNORES_TERM = (
    "import signal, subprocess, sys, time\n"
    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "g = subprocess.Popen([sys.executable, '-c',\n"
    "    'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(120)'])\n"
    "print(g.pid, flush=True)\n"
    "while True:\n"
    "    time.sleep(1)\n"
)


def test_k09_a_process_that_ignores_sigterm_is_killed_with_its_group_no_orphan(
    tmp_path: Path,
) -> None:
    """K09: a registered child that ignores SIGTERM, with a grandchild that does too. The kill
    path sends SIGKILL to the group (it never relies on SIGTERM): both are gone, none orphaned."""
    rig = Rig(tmp_path)
    child = subprocess.Popen(
        [sys.executable, "-I", "-c", _IGNORES_TERM],
        stdout=subprocess.PIPE, text=True, **KILLABLE_POPEN_KWARGS,
    )  # fmt: skip
    grandchild = 0
    try:
        assert child.stdout is not None
        grandchild = int(child.stdout.readline())
        child.send_signal(signal.SIGTERM)  # proof that SIGTERM alone does not stop it
        time.sleep(0.3)
        assert child.poll() is None and _alive(grandchild), "the child must ignore SIGTERM"
        registry = rig.switch._path._children
        assert registry is not None
        registry.register(child, "K09 child (test)")
        rig.switch.start()
        started = time.monotonic()
        rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "K09 stop")
        outcome = rig.switch.wait_done(DONE_S)
        assert outcome is not None and outcome.ok, outcome and outcome.failures
        assert child.wait(DONE_S) == -signal.SIGKILL
        assert _wait_gone(grandchild, DONE_S), "a descendant ignoring SIGTERM survived"
        assert outcome.children_killed == (f"K09 child (test) (process group {child.pid})",)
        print(f"SCRIPTED K09: all gone {time.monotonic() - started:.3f} s after the request")
    finally:
        rig.switch.shutdown()
        for pid in (child.pid, grandchild):  # only the processes this test started
            if pid and _alive(pid):
                os.kill(pid, signal.SIGKILL)
        child.wait(DONE_S)
        rig.writer.close()


# --- K07, dashboard and HTTP legs (step 2) ----------------------------------------------------


def _login(client: TestClient, token: str) -> None:
    response = client.post("/login", data={"token": token}, headers=ORIGIN, follow_redirects=False)
    assert response.status_code == 303


def _click(client: TestClient, body: dict, who: str):
    headers = {**ORIGIN, "x-sentinel-client": who, "content-type": "application/json"}
    return client.post("/api/kill", content=json.dumps(body).encode(), headers=headers)


@pytest.fixture
def route(tmp_path: Path):
    """The real P4-03 app over a throwaway project, with the real `request_kill` and a real
    kill switch (P4-02) over its own data directory."""
    (tmp_path / "monitor").mkdir()
    env = make_env(tmp_path / "monitor", port=PORT)
    (tmp_path / "rig").mkdir()
    rig = Rig(tmp_path / "rig")
    app = create_app(
        env.settings, reader=open_trace_reader(env.settings),
        kill_api=request_kill, kill_switch=rig.switch,
    )  # fmt: skip
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        yield env, rig, client
    rig.switch.shutdown()
    rig.writer.close()


@pytest.mark.parametrize("who", ["dashboard", "http"])
def test_k07_dashboard_and_http_global_click_gives_the_same_invariants(route, who: str) -> None:
    """K07 legs 4 and 5: `POST /login`, then the cookie route. KS-I1 (gate closed, token
    cancelled), KS-I5 (record persisted), KS-I2 (the instance sweep), the chains, and the
    channel named in the request."""
    env, rig, client = route
    run_id, token = rig.run()
    rig.switch.start()
    _login(client, env.token)
    response = _click(client, {"scope": "global"}, who)
    assert response.status_code == 202, response.text
    outcome = rig.switch.wait_done(DONE_S)
    assert outcome is not None and outcome.ok, outcome and outcome.failures
    assert rig.switch.flag.is_engaged() and token.is_cancelled()
    record = rig.writer.state_store.read_kill_switch()
    assert record is not None and record.engaged and record.scope is KillScope.GLOBAL
    assert (ContainerScope.INSTANCE, None) in rig.killer.calls
    assert outcome.request.channel is (
        KillChannel.DASHBOARD if who == "dashboard" else KillChannel.HTTP
    )
    types = [e["type"] for e in rig.events(rig.layout.run_trace_path(run_id))]
    assert types[-3:] == ["run.outcome", "report.written", "trace.closed"]
    assert rig.chain_ok(rig.layout.run_trace_path(run_id), run_id)
    assert rig.chain_ok(rig.layout.system_trace_path, "system")
    print(f"SCRIPTED K07 {who} click: seen={outcome.seen_ms} ms")


@pytest.mark.parametrize("who", ["dashboard", "http"])
def test_k07_dashboard_and_http_run_click_stops_one_run_only(route, who: str) -> None:
    env, rig, client = route
    target, token = rig.run()
    other, other_token = rig.run()
    rig.switch.start()
    _login(client, env.token)
    response = _click(client, {"scope": "run", "run_id": target}, who)
    assert response.status_code == 202, response.text
    outcome = rig.switch.wait_run_done(target, DONE_S)
    assert outcome is not None and outcome.ok, outcome and outcome.failures
    assert token.is_cancelled() and not other_token.is_cancelled()
    assert not rig.switch.flag.is_engaged()
    assert rig.writer.state_store.read_kill_switch() is None
    assert all(scope is ContainerScope.RUN for scope, _ in rig.killer.calls)
    assert [e["type"] for e in rig.events(rig.layout.run_trace_path(other))] == ["run.created"]
    assert rig.chain_ok(rig.layout.system_trace_path, "system")


def test_k07_a_click_without_the_session_cookie_kills_nothing(route) -> None:
    env, rig, client = route
    _, token = rig.run()
    rig.switch.start()
    assert _click(client, {"scope": "global"}, "dashboard").status_code == 401
    time.sleep(0.5)
    assert not rig.switch.flag.is_engaged() and not token.is_cancelled()
    assert rig.switch.outcome is None


# --- K15: a kill during the local push (L-K14) ------------------------------------------------

_SLEEPER = "import time; time.sleep(120)"


@pytest.mark.xfail(
    strict=True,
    reason="FINDING P4-06 F1: the kill path has no handle on the host-git push subprocess "
    "(only intake parse children are registered); it ends only at HostGit's own timeout. "
    "Strict, so a fix turns this into a failure that asks for the marker to be removed.",
)
def test_k15_a_kill_during_the_local_push_terminates_the_push_process_and_reports_in_doubt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """K15 (L-K14): the host-git push to the local forge is in flight (its argv is replaced by
    a sleeping process the test owns, started in its own session as HostGit starts it). A
    global kill: the push subprocess is terminated within 3 s, the INTENT has no COMMITTED
    (reported as IN_DOUBT, never "undone") and no PR is attempted."""
    import sentinel.hostgit as hostgit
    from forge_support import build_harness

    h = build_harness(tmp_path / "forge")
    (tmp_path / "rig").mkdir()
    rig = Rig(tmp_path / "rig")
    rig.switch = KillSwitch(  # the forge's own flag is the kill switch's flag
        stop_file=rig.stop_file, state_store=rig.writer.state_store, event_sink=rig.writer,
        label_killer=rig.killer, ledger_reader=rig.writer.index,
        report_dir=rig.data_dir / "reports", signal_exit_grace_s=0.05,
        exit_fn=rig.exits.append, host_stop_file=rig.host_stop_file, flag=h.kill,
    )  # fmt: skip
    res = h.do_commit()
    spawned: list[int] = []
    real_popen = hostgit._popen

    def popen(argv, **kwargs):
        if "push" in argv:
            proc = real_popen([sys.executable, "-I", "-c", _SLEEPER], **kwargs)
            spawned.append(proc.pid)
            return proc
        return real_popen(argv, **kwargs)

    monkeypatch.setattr(hostgit, "_popen", popen)
    result: list[BaseException | None] = []

    def push() -> None:
        try:
            h.do_push(res.commit_id)
            result.append(None)
        except BaseException as exc:  # noqa: BLE001 - the test reads the class
            result.append(exc)

    thread = threading.Thread(target=push, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not spawned and time.monotonic() < deadline:
            time.sleep(0.02)
        assert spawned, "the push never started"
        rig.switch.start()
        rig.switch.request(KillChannel.CLI, Actor.OPERATOR, "K15 kill during the push")
        assert rig.switch.wait_done(DONE_S) is not None
        assert _wait_gone(spawned[0], 3.0), "the push subprocess outlived the kill"
        thread.join(5)
        assert h.push_types() == ["ledger.intent"], "INTENT without COMMITTED expected"
        assert not list(h.records_dir.glob("*")), "no PR may be attempted"
    finally:
        for pid in spawned:  # only the process this test started
            if _alive(pid):
                os.killpg(pid, signal.SIGKILL)
        thread.join(5)
        rig.switch.shutdown()
        rig.writer.close()
