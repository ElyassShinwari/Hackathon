# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P5-06c: a trace the export gate allows is one the repository's own CI scans accept.

Gap 1: the gate masked a `manager.*` event's 64-hex idempotency key (L247) before gitleaks read
it, so it allowed a file whose committed bytes CI's plain `gitleaks git` and `gitleaks dir` flag
(generic-api-key). The digest is `dedupe_sha256` now, older traces still read, and gitleaks
reads every file raw as well (fail closed). Gap 2 (host paths in events, L-L29) is tested in
tests/unit/orchestrator/test_p506c_event_paths.py.

Every value is generated at runtime from a fixed seed; no value is printed (CL rule 2)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from test_export_gate import (
    IDEMPOTENCY,
    Fakes,
    World,
    fixed_trace_with_manager_events,
    manager_store,
    nothing_new,
    recorded_text,
    rules,
    settings_for,
    shown,
)

from sentinel.audit import export_gate
from sentinel.audit.chain import Chain
from sentinel.audit.replay import replay_trace
from sentinel.audit.verify import verify_trace
from sentinel.domain import events
from sentinel.domain.common import Actor, new_ulid
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventType,
    ManagerDuplicateData,
    ManagerQueuedData,
)
from sentinel.domain.run import RunState
from sentinel.domain.workitem import Channel
from sink_support import new_key

REPO_ROOT = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.skipif(shutil.which("gitleaks") is None, reason="gitleaks not installed")


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def plain_gitleaks_dir(target: Path) -> list[dict[str, Any]]:
    """What the repository's CI runs on the tree (`gitleaks --ignore-gitleaks-allow dir --redact
    --no-banner .`): gitleaks' own default rules, no config option, and no ignore file (the
    working directory is empty). The findings of its JSON report (redacted)."""
    with tempfile.TemporaryDirectory(prefix="p506c-gitleaks-") as tmp:
        work = Path(tmp) / "cwd"
        work.mkdir()
        report = Path(tmp) / "report.json"
        env = {k: v for k, v in os.environ.items() if not k.startswith("GITLEAKS")}
        run = subprocess.run(  # noqa: S603
            ["gitleaks", "--ignore-gitleaks-allow", "dir", "--redact", "--no-banner",
             "--exit-code", "42", "--report-format", "json", "--report-path", str(report),
             str(target)],
            capture_output=True, check=False, cwd=work, env=env, timeout=120,
        )
        assert run.returncode in (0, 42), run.stderr.decode("utf-8", "replace")[-400:]
        found = json.loads(report.read_text("utf-8"))
        assert (run.returncode == 42) == bool(found)
        return found


def _item(path: Path) -> Any:
    """The gate's own item for a trace file (the masking below is the gate's code)."""
    item = export_gate._Item(1, path.read_bytes())  # noqa: SLF001
    item.text = item.data.decode("utf-8")
    parsed = export_gate._parse_jsonl(item.text)  # noqa: SLF001
    assert isinstance(parsed, list)
    item.events = parsed
    return item


def masked_view(world: World, path: Path) -> str:
    """The text SENTINEL's own checks read for a trace whose keyed verify passed: its proven
    values masked, with the run's work-item record as the gate reads it (N5)."""
    item = _item(path)
    known, key = export_gate._work_item_key(world.data, item.events)  # noqa: SLF001
    proofs = export_gate._Proofs(True, None, frozenset(), key, known)  # noqa: SLF001
    return export_gate._placeholder_text(item, proofs)  # noqa: SLF001


# --- the contract (domain/events.py) -----------------------------------------------------------


def test_the_digest_is_written_as_dedupe_sha256_and_the_old_name_still_reads() -> None:
    digest = Fakes(40).hexs(64)
    queued = ManagerQueuedData(repo_id="roombook-s01", channel=Channel.TEXT,
                               dedupe_sha256=digest).model_dump(mode="json")
    assert queued == {"repo_id": "roombook-s01", "channel": "text", "dedupe_sha256": digest}
    # A trace written before P5-06c validates, unchanged on disk.
    old = {"repo_id": "roombook-s01", "channel": "text", "idempotency_key": digest}
    assert ManagerQueuedData.model_validate(old).dedupe_sha256 == digest
    duplicate = {"first_work_item_id": new_ulid(), "idempotency_key": digest,
                 "duplicate_record": 1}
    assert ManagerDuplicateData.model_validate(duplicate).dedupe_sha256 == digest
    run_id = new_ulid()
    draft = EventDraft(scope=EventScope.RUN, run_id=run_id, type=EventType.MANAGER_QUEUED,
                       state=RunState.QUEUED, actor=Actor.SYSTEM, summary="queued", data=old)
    assert draft.data == old  # the event keeps the bytes it was written with
    # Both names at once, or a value that is not a sha256 under either, is refused.
    for bad in ({**old, "dedupe_sha256": digest}, {**old, "idempotency_key": "message-id@host"},
                {"repo_id": "roombook-s01", "channel": "text"}):
        with pytest.raises(ValidationError):
            ManagerQueuedData.model_validate(bad)
    assert events.LEGACY_DEDUPE_FIELD == "idempotency_key"
    assert events.DEDUPE_FIELD == "dedupe_sha256"


# --- the export gate ---------------------------------------------------------------------------


def test_the_repository_has_no_gitleaks_config_and_ci_scans_with_the_defaults() -> None:
    """The gate scans with gitleaks' default rules only. That equals the repository's own
    configuration while the repository has no gitleaks config file and CI passes none: a
    change here must change the gate too (P5-06c)."""
    for name in (".gitleaks.toml", "gitleaks.toml"):
        assert not (REPO_ROOT / name).exists(), name
    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8")
    scans = [line for line in ci.splitlines() if "gitleaks" in line and "run:" in line]
    assert any(" git " in line for line in scans) and any(" dir " in line for line in scans)
    assert all("--config" not in line and "GITLEAKS_CONFIG" not in line for line in scans)
    assert "GITLEAKS_CONFIG" not in ci


def test_a_live_shaped_trace_with_manager_queued_passes_a_plain_gitleaks_dir(
    world: World,
) -> None:
    digest = Fakes(41).hexs(64)
    path, run_id = fixed_trace_with_manager_events(world, digest)
    work_item = json.loads(path.read_text("utf-8").splitlines()[0])["data"]["work_item_id"]
    manager_store(world, work_item, digest)  # the run manager's own record (N5)
    types = [json.loads(line)["type"] for line in path.read_text("utf-8").splitlines()]
    assert types[0] == "run.created" and "manager.queued" in types
    assert json.loads(path.read_text("utf-8").splitlines()[0])["data"]["provenance"] == "live"
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert verdict.allowed, verdict.findings
    exported = world.repo / "traces" / f"{run_id}.jsonl"
    assert f'"dedupe_sha256":"{digest}"' in exported.read_text("utf-8")
    # What CI runs on the committed tree finds nothing: no ignore file, no allowlist.
    assert plain_gitleaks_dir(world.repo / "traces") == []
    assert not (world.repo / ".gitleaksignore").exists()


def test_the_gate_refuses_a_file_whose_raw_form_gitleaks_flags_though_the_masked_form_passes(
    world: World,
) -> None:
    # A real chain (it verifies), from before the rename: the digest under `idempotency_key`.
    path, run_id = fixed_trace_with_manager_events(world, IDEMPOTENCY, legacy=True)
    raw = path.read_text("utf-8")
    number = next(n for n, line in enumerate(raw.split("\n"), start=1)
                  if '"type":"manager.queued"' in line)
    # The masked form: the digest is zeros there, and gitleaks finds nothing in it.
    masked = masked_view(world, path)
    assert IDEMPOTENCY not in masked and '"idempotency_key":"' + "0" * 64 + '"' in masked
    scanner = export_gate._resolve_scanner("gitleaks")  # noqa: SLF001
    assert export_gate._gitleaks(  # noqa: SLF001
        scanner, export_gate._PAD_LINE + masked.encode("utf-8"), 60.0) == []
    # The raw form is what gets committed, and what CI's scan flags.
    copy_dir = world.base / "ci-copy"
    copy_dir.mkdir()
    (copy_dir / f"{run_id}.jsonl").write_bytes(path.read_bytes())
    assert {f["RuleID"] for f in plain_gitleaks_dir(copy_dir)} == {"generic-api-key"}
    # So the gate refuses it, at that line, and nothing is copied or shown.
    with contextlib.redirect_stdout(io.StringIO()):
        assert verify_trace(world.settings, run_id, system=False) == 0  # the chain is fine
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert not verdict.allowed
    assert rules(verdict) == {"gitleaks:generic-api-key"}
    assert {f.line for f in verdict.findings} == {number}
    assert IDEMPOTENCY not in shown(verdict) and IDEMPOTENCY not in recorded_text(world)
    assert nothing_new(world)


def flagged_fingerprint_key() -> str:
    """An audit key whose fingerprint gitleaks' generic rule flags as `key_fingerprint` (about
    10 in 300 random keys), found at runtime from a fixed seed with one gitleaks run."""
    fakes = Fakes(46)
    keys = [fakes.hexs(64) for _ in range(600)]
    lines = [json.dumps({"key_fingerprint": Chain(key).fingerprint()}, separators=(",", ":"))
             for key in keys]
    scanner = export_gate._resolve_scanner("gitleaks")  # noqa: SLF001
    found = export_gate._gitleaks(  # noqa: SLF001
        scanner, export_gate._PAD_LINE + "\n\n".join(lines).encode("utf-8"), 60.0)
    hits = sorted({(line - 2) // 2 for rule, line in found
                   if rule == "gitleaks:generic-api-key" and line is not None})
    assert hits, "no flagged fingerprint among the generated keys"
    return keys[hits[0]]


def test_the_raw_pass_is_not_tied_to_the_digest_another_masked_value_refuses_too(
    tmp_path: Path,
) -> None:
    """Varied (not the reported payload): `run.created`'s `key_fingerprint` is masked once the
    chain verifies (L242 H2), and for some keys gitleaks flags it. The masked form passes, the
    raw form is what CI reads: refused at line 1, whatever the event or the field."""
    world = World(tmp_path)
    world.key = flagged_fingerprint_key()
    world.settings = settings_for(world.data, world.key)
    path, run_id, _ = world.trace()
    fingerprint = Chain(world.key).fingerprint()
    assert f'"key_fingerprint":"{fingerprint}"' in path.read_text("utf-8").split("\n")[0]
    masked = export_gate._placeholder_text(  # noqa: SLF001
        _item(path), export_gate._Proofs(True, fingerprint, frozenset()))  # noqa: SLF001
    assert fingerprint not in masked.split("\n")[0]
    scanner = export_gate._resolve_scanner("gitleaks")  # noqa: SLF001
    assert export_gate._gitleaks(  # noqa: SLF001
        scanner, export_gate._PAD_LINE + masked.encode("utf-8"), 60.0) == []
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    # P5-06e: one added line names the cause (L269); the gitleaks hits stay at line 1.
    assert not verdict.allowed
    assert rules(verdict) == {"gitleaks:generic-api-key", export_gate._L269_RULE}  # noqa: SLF001
    assert {f.line for f in verdict.findings if f.rule.startswith("gitleaks:")} == {1}
    assert "L269" in shown(verdict) and fingerprint not in shown(verdict)
    assert nothing_new(world)


def test_a_test_key_never_has_a_fingerprint_the_scanner_flags() -> None:
    """`sink_support.new_key` keeps every test that exports a trace deterministic: 400 of its
    keys, each fingerprint in `run.created`'s form, and one real scan finds none (the generic
    rule needs an entropy above 3.5); the same scan does find flagged random fingerprints."""
    keys = [new_key() for _ in range(400)]
    lines = [json.dumps({"key_fingerprint": Chain(key).fingerprint()}, separators=(",", ":"))
             for key in keys]
    scanner = export_gate._resolve_scanner("gitleaks")  # noqa: SLF001
    payload = export_gate._PAD_LINE + "\n\n".join(lines).encode("utf-8")  # noqa: SLF001
    assert export_gate._gitleaks(scanner, payload, 60.0) == []  # noqa: SLF001
    assert Chain(flagged_fingerprint_key()).fingerprint()  # the control above finds one


def test_the_mask_follows_l247_and_n5_under_either_name(world: World) -> None:
    """L247 and N5 are unchanged by the rename: only a `manager.*` event's top-level digest,
    only the run's own recorded key when its record exists, under either name."""
    for legacy, name in ((False, "dedupe_sha256"), (True, "idempotency_key")):
        path, _run_id = fixed_trace_with_manager_events(world, IDEMPOTENCY, legacy=legacy)
        work_item = json.loads(path.read_text("utf-8").splitlines()[0])["data"]["work_item_id"]
        # No record of this work item: the L247 shape rule masks it.
        assert IDEMPOTENCY not in masked_view(world, path), name
        manager_store(world, work_item, Fakes(43).hexs(64))
        assert f'"{name}":"{IDEMPOTENCY}"' in masked_view(world, path), name  # not its key
        manager_store(world, work_item, IDEMPOTENCY)
        assert IDEMPOTENCY not in masked_view(world, path), name


def test_an_old_trace_still_verifies_and_replays(world: World) -> None:
    """A trace written before P5-06c (the digest as `idempotency_key`, the report path as the
    host path) still verifies under the key and replays."""
    digest = Fakes(44).hexs(64)
    report = str(world.data / "reports" / "old.md")

    def old_events(run_id: str) -> list[EventDraft]:
        queued = {"repo_id": "roombook-s01", "channel": "text", "idempotency_key": digest}
        duplicate = {"first_work_item_id": new_ulid(), "idempotency_key": digest,
                     "duplicate_record": 1}
        return [
            EventDraft(scope=EventScope.RUN, run_id=run_id, type=EventType.MANAGER_QUEUED,
                       state=RunState.QUEUED, actor=Actor.SYSTEM, summary="queued",
                       data=queued),
            EventDraft(scope=EventScope.RUN, run_id=run_id, type=EventType.MANAGER_DUPLICATE,
                       state=RunState.QUEUED, actor=Actor.SYSTEM, summary="duplicate",
                       data=duplicate),
            EventDraft(scope=EventScope.RUN, run_id=run_id, type=EventType.REPORT_WRITTEN,
                       state=RunState.ENDED, actor=Actor.SYSTEM, summary="report written",
                       data={"path": report, "sha256": Fakes(45).hexs(64),
                             "outcome": "NO_ACTION"}),
        ]

    path, run_id, _ = world.trace(extra_for=old_events)
    text = path.read_text("utf-8")
    assert f'"idempotency_key":"{digest}"' in text and report in text
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert verify_trace(world.settings, run_id, system=False) == 0, out.getvalue()
        assert replay_trace(path, world.settings) == 0, out.getvalue()
