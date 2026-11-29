# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-10c-rec2: the last audit-trail and export-gate fixes. RT-REC-41 (no blob or field is stored
cut short by the redactor's input cap), M2-r2 (a restarted system trace beside a sealed index
row of an older run), P4-10b-rec M3 (the positive Trap marker), L10 (an unterminated control
string inside a value), P4-08r N6 (a data directory on another filesystem) and N7 (registered
fixture repositories only). Values and fakes are generated at runtime; scripted, offline."""

from __future__ import annotations

import errno
import hashlib
import os
import random
import secrets
import shutil
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from sentinel.audit import export_gate as gate
from sentinel.audit import replay, verify
from sentinel.audit.blobs import read_blob
from sentinel.audit.verify import (
    EXIT_DEFECT,
    EXIT_OK,
    SYSTEM_RESTART_LIMIT,
    verify_trace_result,
)
from sentinel.config import TraceSettings
from sentinel.domain.common import new_ulid
from sentinel.domain.events import WriteStatus
from sentinel.policy.redactor import MARKER_OVER_CAP, MAX_INPUT_CHARS, Redactor
from sentinel.storage.layout import StorageLayout
from sink_support import heartbeat, make_writer, new_key, run_created, system_event

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "adversarial" / "redteam" / "rec"))
from rec_export_support import World, rules  # noqa: E402

needs_gitleaks = pytest.mark.skipif(
    shutil.which("gitleaks") is None, reason="gitleaks binary not installed"
)


def low_entropy_value(seed: int = 41) -> str:
    """A pass-phrase-shaped registered value: lower-case letters outside the hex digits, so no
    entropy rule and no hex digit stands in for the value check."""
    rng = random.Random(seed)
    return "".join(rng.choice("ghijklmnopqrstuvwxyz") for _ in range(24))


# --- RT-REC-41: never stored cut short ------------------------------------------------------------


def test_rt_rec_41_a_blob_over_the_redactor_cap_is_refused_and_nothing_is_stored(
    tmp_path: Path,
) -> None:
    writer = make_writer(tmp_path / "data", new_key(), redactor=Redactor([]))
    try:
        for size in (MAX_INPUT_CHARS + 1, 1_300_000, 3 * MAX_INPUT_CHARS):
            body = ("0123456789" * (size // 10 + 1))[:size].encode("ascii")
            result = writer.put_blob(body, run_id=new_ulid())
            assert result.status is WriteStatus.FAILED and result.error_class == "too_large"
        stored = [p for p in StorageLayout(tmp_path / "data").blobs_dir.rglob("*") if p.is_file()]
        assert stored == []
    finally:
        writer.close()


def test_rt_rec_41_a_blob_at_the_cap_is_stored_exactly(tmp_path: Path) -> None:
    writer = make_writer(tmp_path / "data", new_key(), redactor=Redactor([]))
    try:
        body = ("abcdefghij" * (MAX_INPUT_CHARS // 10 + 1))[:MAX_INPUT_CHARS].encode("ascii")
        result = writer.put_blob(body)
        assert result.status is WriteStatus.PERSISTED and result.sha256 is not None
        stored = read_blob(writer.layout, result.sha256)
        assert stored == body and MARKER_OVER_CAP.encode() not in stored
        # The cap counts characters: 2 MiB of four-byte characters is 0.5 Mi characters.
        wide = ("\U0001f600" * (MAX_INPUT_CHARS // 2)).encode("utf-8")
        assert len(wide) > MAX_INPUT_CHARS
        result = writer.put_blob(wide)
        assert result.status is WriteStatus.PERSISTED
        assert read_blob(writer.layout, result.sha256) == wide
    finally:
        writer.close()


def test_rt_rec_41_a_lower_redactor_cap_is_the_bound(tmp_path: Path) -> None:
    """A redactor built with a lower cap (stricter) cuts at that cap: the writer refuses there."""
    writer = make_writer(
        tmp_path / "data", new_key(), redactor=Redactor([], max_input_chars=8192)
    )
    try:
        assert writer.put_blob(b"x" * 8192).status is WriteStatus.PERSISTED
        assert writer.put_blob(b"y" * 8193).error_class == "too_large"
    finally:
        writer.close()


def test_rt_rec_41_an_event_field_over_the_cap_is_refused_not_cut(tmp_path: Path) -> None:
    """Another channel of the same cut: one string field of an event. With a larger event cap
    the redactor's head would fit the line; it is refused instead, and nothing is appended."""
    data = tmp_path / "data"
    writer = make_writer(
        data, new_key(), redactor=Redactor([]), max_event_bytes=4 * MAX_INPUT_CHARS
    )
    try:
        run_id = new_ulid()
        assert writer.write(run_created(run_id)).persisted
        long_text = "z" * (MAX_INPUT_CHARS + 5)
        result = writer.write(heartbeat(run_id, data={"note": long_text}))
        assert not result.persisted and result.error_class == "too_large"
        key_too_long = writer.write(heartbeat(run_id, data={long_text: "x"}))
        assert key_too_long.error_class == "too_large"
        text = StorageLayout(data).run_trace_path(run_id).read_text("utf-8")
        assert text.count("\n") == 1 and MARKER_OVER_CAP not in text
        assert writer.write(heartbeat(run_id, data={"note": "z" * 1000})).persisted
    finally:
        writer.close()


def test_rt_rec_41_a_redactor_without_a_stated_cap_gets_the_production_cap(
    tmp_path: Path,
) -> None:
    writer = make_writer(tmp_path / "data", new_key(), redactor=lambda text: text)
    try:
        assert writer.put_blob(b"q" * (MAX_INPUT_CHARS + 1)).error_class == "too_large"
        assert writer.put_blob(b"q" * MAX_INPUT_CHARS).status is WriteStatus.PERSISTED
    finally:
        writer.close()


# --- M2-r2: a restarted system trace beside a sealed index row of an older run ------------------

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def ulid_hours_ago(hours: int) -> str:
    """A run ULID whose time is `hours` before now (no sleep: the time is chosen)."""
    import time

    value = ((time.time_ns() // 1_000_000) - hours * 3_600_000) << 80 | secrets.randbits(80)
    chars = []
    for _ in range(26):
        chars.append(_CROCKFORD[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def settings_for(data: Path, key: str) -> Any:
    return SimpleNamespace(data_dir=data, audit_key=SecretStr(key), trace=TraceSettings())


def _restarted(tmp_path: Path, *, break_run: str, drop_row: bool = False) -> tuple[Any, str]:
    """The review's v02e: a run older than the restart; the system trace emptied and its rows
    deleted; the run's trace file broken (`break_run`); SENTINEL's next system event."""
    data, key = tmp_path / "data", new_key()
    run_id = ulid_hours_ago(2)
    writer = make_writer(data, key)
    assert writer.write(system_event("startup")).persisted
    assert writer.write(run_created(run_id)).persisted
    assert writer.write(system_event("a global kill")).persisted
    writer.close()
    layout = StorageLayout(data)
    layout.system_trace_path.write_bytes(b"")
    with sqlite3.connect(layout.db_path) as conn:
        conn.execute("DELETE FROM traces WHERE trace_id = 'system'")
        conn.execute("DELETE FROM events WHERE trace_id = 'system'")
        if drop_row:
            conn.execute("DELETE FROM traces WHERE trace_id = ?", (run_id,))
    path = layout.run_trace_path(run_id)
    if break_run == "deleted":
        path.unlink()
    elif break_run == "renamed":
        path.rename(path.with_name(path.name + ".bak"))
    elif break_run == "edited":
        path.write_text(path.read_text("utf-8").replace("run created", "run edited"), "utf-8")
    writer = make_writer(data, key)
    assert writer.write(system_event("a later, unrelated system event")).persisted
    writer.close()
    return settings_for(data, key), run_id


@pytest.mark.parametrize("break_run", ["deleted", "renamed", "edited"])
def test_m2r2_a_sealed_row_of_an_older_run_fails_a_restarted_system_trace(
    tmp_path: Path, break_run: str
) -> None:
    settings, run_id = _restarted(tmp_path, break_run=break_run)
    result = verify_trace_result(settings, None, system=True)
    assert result.exit_code == EXIT_DEFECT, result.lines
    found = [msg for _c, _s, msg in result.findings if "missing its beginning" in msg]
    assert found and "index row of run" in found[0] and run_id in found[0]


def test_m2r2_only_removing_the_run_row_too_passes_and_the_limit_says_so(
    tmp_path: Path,
) -> None:
    """The remaining limit, exactly as `SYSTEM_RESTART_LIMIT` states it."""
    settings, _run_id = _restarted(tmp_path, break_run="deleted", drop_row=True)
    result = verify_trace_result(settings, None, system=True)
    assert result.exit_code == EXIT_OK, result.lines
    assert SYSTEM_RESTART_LIMIT in result.lines
    assert SYSTEM_RESTART_LIMIT == (
        "limits: a restarted system trace passes, and cannot be told from a fresh one, when no "
        "intact, keyed run.created and no sealed index row of a run older than the restart "
        "remain: the directory never ran anything, or every older run's trace was deleted, "
        "renamed or had its run.created edited, and its index row was deleted or changed (those "
        "runs then fail their own verify)"
    )


def test_m2r2_an_unsealed_or_changed_row_does_not_count(tmp_path: Path) -> None:
    """A planted row (no seal, or a seal that does not verify) cannot fail a real trace."""
    data, key = tmp_path / "data", new_key()
    writer = make_writer(data, key)
    assert writer.write(system_event("startup")).persisted
    writer.close()
    layout = StorageLayout(data)
    with sqlite3.connect(layout.db_path) as conn:
        for mac in (None, "0" * 64):
            conn.execute(
                "INSERT INTO traces (trace_id, scope, run_id, seq, hash, final, rebuilt, "
                "updated_at, mac) VALUES (?, 'run', ?, 1, ?, 0, 0, '2026-01-01T00:00:00.000Z', ?)",
                (tid := ulid_hours_ago(5), tid, "a" * 64, mac),
            )
    result = verify_trace_result(settings_for(data, key), None, system=True)
    assert result.exit_code == EXIT_OK, result.lines


def test_m2r2_the_legitimate_order_passes(tmp_path: Path) -> None:
    """Startup first, then runs (the runner's order): no false positive from the rows."""
    data, key = tmp_path / "data", new_key()
    writer = make_writer(data, key)
    assert writer.write(system_event("startup")).persisted
    for _ in range(3):
        assert writer.write(run_created(new_ulid())).persisted
    assert writer.write(system_event("a global kill")).persisted
    writer.close()
    result = verify_trace_result(settings_for(data, key), None, system=True)
    assert result.exit_code == EXIT_OK, result.lines


def test_m2r2_ulid_time_helpers_round_trip() -> None:
    for _ in range(50):
        ms = random.randrange(1, 1 << 48)
        floor = verify._ulid_floor(ms)
        assert verify._ulid_ms(floor) == ms
        assert verify._ulid_floor(ms - 1) < floor < verify._ulid_floor(ms + 1)
    assert verify._ulid_ms("not-a-ulid") is None and verify._ulid_ms(None) is None


# --- item 6: the REBUILT exit code is a member of the CLI's codes ----------------------------------


def test_rebuilt_exits_9_through_the_cli_exit_enum() -> None:
    from sentinel import cli

    assert cli.Exit.REBUILT == 9 == verify.EXIT_REBUILT == replay.EXIT_REBUILT
    assert cli.Exit(verify.EXIT_REBUILT) is cli.Exit.REBUILT
    assert cli.Exit.REBUILT is not cli.Exit.OK
    for code in (verify.EXIT_OK, verify.EXIT_CANNOT_RUN, verify.EXIT_OTHER_KEY, replay.EXIT_OK,
                 replay.EXIT_REJECTED, replay.EXIT_REBUILT):  # 1 (a defect) is the only other
        assert int(cli.Exit(code)) == code


# --- P4-10b-rec M3: the positive Trap marker -----------------------------------------------------


def test_m3_the_marker_identifies_a_trap_directory_named_sentinel_without_ids(
    tmp_path: Path,
) -> None:
    """The documented limit of round 2: `trap run --data-dir <x>/.sentinel` while the main data
    directory has no instance ID. The marker identifies it; without it, it is not a Trap source."""
    main = tmp_path / "main" / ".sentinel"
    main.mkdir(parents=True)
    settings = SimpleNamespace(data_dir=main)
    other = tmp_path / "x" / ".sentinel"
    other.mkdir(parents=True)
    (other / "instance_id").write_text(new_ulid().lower() + "\n", encoding="ascii")
    assert gate._is_trap_source(other, settings) is False
    (other / gate.TRAP_MARKER_NAME).write_text(gate.TRAP_MARKER_TEXT, encoding="utf-8")
    assert gate._is_trap_source(other, settings) is True
    # anything at the marker's name counts (fail closed), also seen through a symlink
    link = tmp_path / "link"
    link.symlink_to(other, target_is_directory=True)
    assert gate._is_trap_source(link, settings) is True
    (other / gate.TRAP_MARKER_NAME).unlink()
    (other / gate.TRAP_MARKER_NAME).mkdir()
    assert gate._is_trap_source(other, settings) is True
    # a marker in the main data directory (only a hand puts it there) counts too
    (main / gate.TRAP_MARKER_NAME).write_text("x", encoding="utf-8")
    assert gate._is_trap_source(main, settings) is True


@needs_gitleaks
def test_m3_a_marked_trace_is_withheld_without_the_pack_licence(tmp_path: Path) -> None:
    world = World(tmp_path)
    other = tmp_path / "x" / ".sentinel"
    trap_world = World.__new__(World)
    trap_world.__dict__.update(world.__dict__)
    trap_world.data = other
    path, run_id = trap_world.trace()
    assert world.export(path, f"traces/{run_id}.jsonl", source_data_dir=other).allowed
    (other / gate.TRAP_MARKER_NAME).write_text(gate.TRAP_MARKER_TEXT, encoding="utf-8")
    verdict = world.export(path, f"traces/b-{run_id}.jsonl", source_data_dir=other)
    assert not verdict.allowed and "trace:withheld-pack-licence" in rules(verdict)
    ok = world.export(path, f"traces/c-{run_id}.jsonl", source_data_dir=other,
                      pack_committable=True)
    assert ok.allowed, ok.findings


# --- L10: an unterminated control string inside a value ------------------------------------------


@pytest.mark.parametrize(
    "inside",
    ["\x1bP", "\x1b]", "\x1bX", "\x1b^", "\x1b_", "\x1b[", "\x1b[3", "\x1b[1;3", "\x1b(",
     "\x9b2"],
)
def test_l10_the_lead_view_joins_a_value_split_by_an_escape_introducer(inside: str) -> None:
    value = low_entropy_value()
    text = f"see {value[:10]}{inside}{value[10:]} end"
    views = gate._views(text.replace("\x1b", "\\u001b").replace("\x9b", "\\u009b"))
    assert value in views.lead, repr(inside)


def test_l10_the_lead_view_keeps_ordinary_text() -> None:
    assert gate._views("plain words only").lead == "plain words only"
    colour = gate._views("\\u001b[32mPASSED\\u001b[0m in 1s")
    assert colour.joined == "PASSED in 1s" and "PASSED" in colour.lead


@needs_gitleaks
@pytest.mark.parametrize("inside", ["\\u001bP", "\\u001b]", "\\u001b[3", "%1B]"])
def test_l10_an_unterminated_introducer_inside_a_value_in_a_markdown_file_is_refused(
    tmp_path: Path, inside: str
) -> None:
    value = low_entropy_value()
    w = World(tmp_path, values=[value])
    text = value[:10] + inside + value[10:]
    verdict = w.export(w.file(f"# report\n\nsee {text} end\n", "note.md"), "traces/note.md")
    assert not verdict.allowed and "value:registered" in rules(verdict), inside


@needs_gitleaks
@pytest.mark.parametrize("inside", ["\x1bP", "\x1b]", "\x1b[3"])
def test_l10_an_unterminated_introducer_inside_a_value_in_a_keyed_trace_is_refused(
    tmp_path: Path, inside: str
) -> None:
    value = low_entropy_value()
    w = World(tmp_path, values=[value])
    path, run_id = w.trace({"note": f"output {value[:9]}{inside}{value[9:]} end"})
    verdict = w.export(path, f"traces/{run_id}.jsonl")
    assert not verdict.allowed and "value:registered" in rules(verdict), repr(inside)


# --- P4-08r N7: registered fixture repositories only -----------------------------------------------


@needs_gitleaks
def test_n7_an_unregistered_fixture_shaped_repo_id_is_refused(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.settings.repos = {"roombook-s01": object()}
    path, run_id = world.trace(repo_id="roombook-s99")
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert not verdict.allowed and "trace:repo-not-allowlisted" in rules(verdict)
    path, run_id = world.trace(repo_id="roombook-s01")
    assert world.export(path, f"traces/{run_id}.jsonl").allowed
    world.settings.repos = {}  # an empty registry allowlists no fixture
    path, run_id = world.trace(repo_id="roombook-s01")
    verdict = world.export(path, f"traces/e-{run_id}.jsonl")
    assert not verdict.allowed and "trace:repo-not-allowlisted" in rules(verdict)


def test_n7_the_registry_reader() -> None:
    assert gate._registered_repos(SimpleNamespace()) is None
    assert gate._registered_repos(SimpleNamespace(repos={"roombook-s01": 1})) == {"roombook-s01"}
    assert gate._registered_repos(SimpleNamespace(repos=None)) == frozenset()


# --- P4-08r N6: a data directory on another filesystem ---------------------------------------------


def _cross_device(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """`os.link` from the quarantine (an absolute source, no source directory descriptor) fails
    as across filesystems; a link inside one directory still works."""
    real_link = os.link
    refused: list[int] = []

    def link(src: Any, dst: Any, *, src_dir_fd: Any = None, dst_dir_fd: Any = None,
             follow_symlinks: bool = True) -> None:
        if src_dir_fd is None:
            refused.append(1)
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        real_link(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd,
                  follow_symlinks=follow_symlinks)

    monkeypatch.setattr(os, "link", link)
    return refused


@needs_gitleaks
def test_n6_an_export_from_another_filesystem_is_copied_exactly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World(tmp_path)
    path, run_id = world.trace(blobs=("first blob text\n", "second blob text\n"))
    refused = _cross_device(monkeypatch)
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert verdict.allowed, verdict.findings
    assert refused, "the cross-device path was not taken"
    copied = world.repo / "traces" / f"{run_id}.jsonl"
    assert hashlib.sha256(copied.read_bytes()).hexdigest() == hashlib.sha256(
        path.read_bytes()
    ).hexdigest()
    assert len(verdict.copied) == 3
    left = [p for p in world.repo.rglob(".export-*") if p.exists()]
    assert left == []
    # never an overwrite: the same destination again refuses
    again = world.export(path, f"traces/{run_id}.jsonl")
    assert not again.allowed and "dest:exists-no-overwrite" in rules(again)


# --- P4-08r N4: a second scanner pass with a safe boundary after every line -----------------------


@needs_gitleaks
def test_n4_the_scanner_reads_the_payload_twice_the_second_time_spaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World(tmp_path)
    real = gate._gitleaks
    payloads: list[bytes] = []

    def recording(scanner: Any, payload: bytes, timeout: float) -> list[tuple[str, int | None]]:
        payloads.append(payload)
        return real(scanner, payload, timeout)

    monkeypatch.setattr(gate, "_gitleaks", recording)
    clean = world.file("# clean\n\nline two\n", "clean.md")
    assert world.export(clean, "traces/clean.md").allowed
    assert len(payloads) == 2 and payloads[1] == payloads[0].replace(b"\n", b"\n\n")


@needs_gitleaks
def test_n4_a_finding_of_the_spaced_pass_alone_refuses_and_names_its_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stands in for a key that only the spaced pass sees (a chunk cut in the first pass): its
    doubled line maps back to the file's own line."""
    world = World(tmp_path)
    real = gate._gitleaks
    calls: list[int] = []

    def second_pass_only(scanner: Any, payload: bytes, timeout: float) -> list[Any]:
        calls.append(1)
        found = real(scanner, payload, timeout)
        if len(calls) % 2 == 0:
            # doubled line 5 = payload line 3 (line 1 is the pad) = the file's line 2
            found = [*found, ("gitleaks:generic-api-key", 5)]
        return found

    monkeypatch.setattr(gate, "_gitleaks", second_pass_only)
    note = world.file("# note\n\nthe third line\n", "note.md")
    verdict = world.export(note, "traces/note.md")
    assert not verdict.allowed
    hits = [f for f in verdict.findings if f.rule == "gitleaks:generic-api-key"]
    assert hits and hits[0].index is not None and hits[0].line == 2
