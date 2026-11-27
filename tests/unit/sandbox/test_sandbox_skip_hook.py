# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The `docker` skip decision and the host-wide lock (P2-05a acceptance (t) and (u); 05 §1a;
14 L154, L164)."""

from __future__ import annotations

import threading
import time

from sentinel.domain.run import SandboxLevel
from sentinel.domain.sandbox import HealthReport
from sentinel.sandbox.health import (
    DOCKER_SKIP_REASON,
    REASON_DAEMON_UNREACHABLE,
    REASON_IMAGE_MISSING,
    docker_skip_reason,
)


def _report(reason: str | None) -> HealthReport:
    ready = reason is None
    return HealthReport(
        level=SandboxLevel.DOCKER if ready else SandboxLevel.NONE,
        ready=ready,
        reason=reason,
        image_id=("sha256:" + "d" * 64) if ready else None,
    )


def test_skip_only_when_the_daemon_is_unreachable() -> None:
    assert docker_skip_reason(_report(REASON_DAEMON_UNREACHABLE)) == DOCKER_SKIP_REASON
    assert DOCKER_SKIP_REASON == "Docker daemon not available"


def test_a_missing_or_stale_image_never_skips() -> None:
    assert docker_skip_reason(_report(f"{REASON_IMAGE_MISSING}: no valid image ID")) is None
    assert docker_skip_reason(_report(f"{REASON_IMAGE_MISSING}: not present")) is None
    assert docker_skip_reason(_report(None)) is None


def test_the_conftest_reason_text_matches() -> None:
    import conftest

    assert conftest.DOCKER_SKIP_REASON == DOCKER_SKIP_REASON


def test_a_second_holder_of_the_host_lock_waits_for_the_first(host_lock_class, tmp_path) -> None:
    path = tmp_path / "cache" / "docker-tests.lock"
    first, second = host_lock_class(path), host_lock_class(path)
    assert first.acquire(timeout=1)
    began = time.monotonic()
    assert second.acquire(timeout=0.3) is False  # waits, then gives up while the first holds
    assert time.monotonic() - began >= 0.3
    got: list[float] = []

    def wait_for_it() -> None:
        assert second.acquire(timeout=5)
        got.append(time.monotonic())

    waiter = threading.Thread(target=wait_for_it)
    waiter.start()
    time.sleep(0.3)
    assert got == []  # still waiting
    released = time.monotonic()
    first.release()
    waiter.join(timeout=5)
    assert got and got[0] >= released
    second.release()


def test_each_session_gets_its_own_instance_id(tmp_path) -> None:
    from conftest import make_sandbox_settings, write_instance_id

    a = make_sandbox_settings(tmp_path / "a")
    b = make_sandbox_settings(tmp_path / "b")
    id_a, id_b = write_instance_id(a), write_instance_id(b)
    assert id_a != id_b
    assert a.instance_id_file.read_text().strip() == id_a
    assert a.data_dir != b.data_dir
