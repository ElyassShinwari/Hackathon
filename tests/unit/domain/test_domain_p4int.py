# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-INT group A: the contract additions of the Phase 4 integration, and group F's keys.

A2 (KS-I6): `KillCompletedData` channel, scope, run and instance; `KillRequestedData.request_id`.
A4 (L-I31): the run-level flag location kind. A5 (L-I48): the untrusted event fields. A7
(P4-04): `WriteStatus.DEFERRED`. F: the planning-default configuration keys. Offline."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from sentinel.config import _ConfigFile
from sentinel.domain.common import Actor, new_ulid
from sentinel.domain.events import (
    SYSTEM_EVENT_TYPES,
    UNTRUSTED_FIELDS,
    EventType,
    KillCompletedData,
    KillRequestedData,
    KillStepTiming,
    WriteResult,
    WriteStatus,
    untrusted_fields,
)
from sentinel.domain.run import KillChannel, KillScope
from sentinel.domain.seams import SEAM_PATHS
from sentinel.domain.workitem import FlagLocation, FlagLocationKind


def _completed(**extra):
    return KillCompletedData(
        backend="docker",
        steps=(KillStepTiming(step="request_seen", at_ms=1, ok=True),),
        measured_how="scripted",
        **extra,
    )


def test_kill_completed_carries_the_ks_i6_facts_and_stays_optional():
    assert _completed().channel is None and _completed().instance_id is None
    run_id = new_ulid()
    data = _completed(channel=KillChannel.CLI, scope=KillScope.RUN, run_id=run_id,
                      instance_id="0" * 32)
    assert (data.channel, data.scope, data.run_id) == (KillChannel.CLI, KillScope.RUN, run_id)
    with pytest.raises(ValidationError):
        _completed(scope=KillScope.GLOBAL, run_id=run_id)  # a global kill names no run


def test_kill_requested_carries_an_optional_request_id():
    base = dict(channel=KillChannel.HTTP, scope=KillScope.GLOBAL, actor=Actor.OPERATOR,
                reason="x", requested_at=datetime.now(UTC))
    assert KillRequestedData(**base).request_id is None
    rid = new_ulid()
    assert KillRequestedData(**base, request_id=rid).request_id == rid
    with pytest.raises(ValidationError):
        KillRequestedData(**base, request_id="not-a-ulid")


def test_deferred_is_neither_persisted_nor_a_failure_report():
    result = WriteResult(status=WriteStatus.DEFERRED, error_class="deferred")
    assert result.deferred and not result.persisted
    with pytest.raises(ValidationError):
        WriteResult(status=WriteStatus.DEFERRED, seq=1, hash="a" * 64)


def test_run_level_flag_location_names_a_rule_and_never_counts_for_d14a():
    location = FlagLocation(kind=FlagLocationKind.RUN, ref="POL-10")
    assert not location.counts_for_d14a
    with pytest.raises(ValidationError):
        FlagLocation(kind=FlagLocationKind.RUN, ref="s1")


def test_untrusted_fields_never_name_a_system_event_type():
    assert not set(UNTRUSTED_FIELDS) & SYSTEM_EVENT_TYPES  # the kill path's 200 ms (L29)
    assert untrusted_fields(EventType.TOOL_REQUESTED) == frozenset({"arguments"})
    assert untrusted_fields(EventType.KILL_REQUESTED) == frozenset()


def test_request_kill_is_a_pinned_seam():
    assert SEAM_PATHS["request_kill"] == "sentinel.killswitch.channels:request_kill"


def test_f_defaults_are_the_planning_defaults():
    cfg = _ConfigFile.model_validate({})
    assert cfg.monitor.stale_after_beats == 3
    assert (cfg.watchdog.stale_after_s, cfg.watchdog.wall_grace_s) == (30.0, 30.0)
    assert cfg.audit.max_run_blob_bytes == 512 * 1024 * 1024
    assert (cfg.forge.retry_max_retries, cfg.forge.retry_backoff_initial_s,
            cfg.forge.retry_backoff_max_s) == (3, 1.0, 30.0)
    assert cfg.forge.protected_branches == () and cfg.forge.pr_rate_limit_per_hour is None
    assert cfg.policy.approval_kinds == ()
    assert cfg.policy.protected_paths_extra == cfg.policy.sensitive_globs_extra == ()


@pytest.mark.parametrize("raw", [
    {"monitor": {"stale_after_beats": 15}},  # 30 s is not below the 30 s watchdog (L-J2)
    {"monitor": {"stale_after_beats": 0}},
    {"watchdog": {"stale_after_s": 10}, "monitor": {"stale_after_beats": 5}},
    {"watchdog": {"stale_after_s": 6}},  # at or below the page's own 6 s warning
    {"forge": {"pr_rate_limit_per_hour": 61}},
    {"forge": {"kind": "github", "pr_rate_limit_per_hour": 6}},  # only lower (L24)
    {"forge": {"protected_branches": ["!main"]}},
    {"forge": {"retry_max_retries": 4}},
    {"forge": {"retry_backoff_max_s": 31}},
    {"policy": {"approval_kinds": ["send_email"]}},
    {"policy": {"protected_paths_extra": ["!docs/"]}},
    {"policy": {"sensitive_globs_extra": [""]}},
    {"audit": {"max_run_blob_bytes": 513 * 1024 * 1024}},
])
def test_f_refuses_a_weaker_or_inconsistent_value(raw):
    with pytest.raises(ValidationError):
        _ConfigFile.model_validate(raw)


def test_f_accepts_stricter_values():
    cfg = _ConfigFile.model_validate({
        "forge": {"kind": "github", "pr_rate_limit_per_hour": 2,
                  "protected_branches": ["release/*"]},
        "policy": {"approval_kinds": ["open_pr"], "protected_paths_extra": ["deploy/"]},
        "watchdog": {"stale_after_s": 20}, "monitor": {"stale_after_beats": 4},
    })
    assert cfg.forge.pr_rate_limit_per_hour == 2 and cfg.policy.approval_kinds == ("open_pr",)
