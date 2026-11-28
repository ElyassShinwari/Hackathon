# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The parse child: kill behaviour (K10, intake part; acceptance (g)), timeouts, answer
validation and the child's environment (03 §3.2; 15 L-G6, L-G27)."""

from __future__ import annotations

import os
import re
import sys
import threading
import time

import pytest
from intake_support import codes, make_settings, write

from sentinel.intake import runner
from sentinel.intake.api import ingest_path, normalise
from sentinel.intake.limits import IntakeLimits
from sentinel.intake.receive import receive_path
from sentinel.killswitch.children import ProcessGroupRegistry
from sentinel.killswitch.stop_request import KillEngaged

REPO = "roombook-s01"


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


def _fake(monkeypatch, source: str) -> None:
    monkeypatch.setattr(runner, "CHILD_ARGV", [sys.executable, "-I", "-B", "-c", source])


def _alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    return True


def test_kill_registry_ends_a_slow_child_group_at_once(tmp_path, settings, monkeypatch) -> None:
    _fake(monkeypatch, "import time\ntime.sleep(60)")
    registry = ProcessGroupRegistry()
    received = receive_path(write(tmp_path, "r.txt", "Report.\n"), settings)
    result: dict = {}

    def work() -> None:
        try:
            result["item"] = normalise(received, repo_id=REPO, settings=settings, registry=registry)
        except KillEngaged as exc:  # a kill is not a parse failure (L2 of the review)
            result["killed"] = exc

    thread = threading.Thread(target=work)
    started = time.monotonic()
    thread.start()
    killed: tuple[str, ...] = ()
    for _ in range(200):  # wait until the child is registered (kill_all would close the registry)
        if registry._children:  # noqa: SLF001
            break
        time.sleep(0.05)
    killed = registry.kill_all()
    thread.join(timeout=10)
    assert not thread.is_alive() and killed and time.monotonic() - started < 5
    assert "item" not in result and isinstance(result["killed"], KillEngaged)
    pgid = int(re.search(r"process group (\d+)", killed[0]).group(1))
    assert not _alive(pgid), "no child may outlive the kill"


def test_registration_after_the_kill_refuses(tmp_path, settings, monkeypatch) -> None:
    _fake(monkeypatch, "import time\ntime.sleep(60)")
    registry = ProcessGroupRegistry()
    registry.close()
    received = receive_path(write(tmp_path, "r.txt", "Report.\n"), settings)
    with pytest.raises(KillEngaged):
        normalise(received, repo_id=REPO, settings=settings, registry=registry)


def test_wall_clock_timeout_is_a_warning(tmp_path, settings, monkeypatch) -> None:
    _fake(monkeypatch, "import time\ntime.sleep(60)")
    limits = IntakeLimits(child_timeout_s=0.5)
    received = receive_path(write(tmp_path, "r.txt", "Report.\n"), settings)
    start = time.monotonic()
    item = normalise(
        received, repo_id=REPO, settings=settings, limits=limits, registry=ProcessGroupRegistry()
    )
    assert time.monotonic() - start < 5
    assert codes(item) == ["child_timeout"] and item.segments == ()


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ("import sys\nsys.exit(3)", "child_failure"),
        ("import os,signal\nos.kill(os.getpid(), signal.SIGSEGV)", "child_failure"),
        ("import sys\nsys.stdout.write('not json')", "child_output_invalid"),
        ("import sys\nsys.stdout.write('[1,2]')", "child_output_invalid"),
        ("import sys\nsys.stdout.write('[' * 100000)", "child_output_invalid"),
        ("import sys\nsys.stdout.write('x' * (9 * 1024 * 1024))", "child_output_invalid"),
        ('import sys\nsys.stdout.write(\'{"segments": "nope"}\')', "child_output_invalid"),
        (
            "import sys,json\nsys.stdout.write(json.dumps({'segments':[{'kind':'hidden','text':'a',"
            "'location':'body'},{'kind':'visible','text':'b','location':'body'}],'warnings':[]}))",
            "child_output_invalid",
        ),
        (
            "import sys,json\nsys.stdout.write(json.dumps({'segments':[{'kind':'visible',"
            "'text':'x'*5000,'location':'body'}],'warnings':[]}))",
            "child_output_invalid",
        ),
    ],
)
def test_a_bad_child_answer_is_a_warning_never_an_exception(
    tmp_path, settings, monkeypatch, source, code
) -> None:
    _fake(monkeypatch, source)
    item = ingest_path(write(tmp_path, "r.txt", "Report.\n"), repo_id=REPO, settings=settings)
    assert code in codes(item) and item.segments == ()


def test_the_child_gets_an_empty_environment_and_an_empty_directory(
    tmp_path, settings, monkeypatch
) -> None:
    source = (
        "import os,sys,json\n"
        "text = json.dumps([sorted(os.environ), sorted(os.listdir('.')), os.getsid(0) == os.getpid()])\n"
        "sys.stdout.write(json.dumps({'segments':[{'kind':'visible','text':text,'location':'body'}],"
        "'warnings':[],'attachments':[],'signals':[]}))"
    )
    _fake(monkeypatch, source)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-leak")
    item = ingest_path(write(tmp_path, "r.txt", "Report.\n"), repo_id=REPO, settings=settings)
    # Python itself may add LC_CTYPE (locale coercion); nothing of ours reaches the child.
    assert item.segments[0].text in ("[[], [], true]", '[["LC_CTYPE"], [], true]')


def test_a_garbage_header_stops_the_real_child_cleanly(tmp_path, settings) -> None:
    outcome = runner.run_child({}, b"x", IntakeLimits())
    assert outcome.result is not None and outcome.result["warnings"][0]["code"] == "child_failure"


def test_child_resource_limit_is_a_warning(tmp_path, settings) -> None:
    """A tiny address-space limit makes the real child fail; the parent only warns."""
    limits = IntakeLimits(child_address_space_mib=16)
    item = ingest_path(
        write(tmp_path, "r.txt", "Report.\n"), repo_id=REPO, settings=settings, limits=limits
    )
    assert item.segments == () and set(codes(item)) & {"child_failure", "child_output_invalid"}
