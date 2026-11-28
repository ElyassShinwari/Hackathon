# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-08 PR 1: the POL-27 export gate (AUD-02, EXP-01 to EXP-04). Every fake secret is built at
runtime from fragments; no credential-shaped string is committed."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import pytest
from pydantic import SecretStr

from sentinel.audit.export_gate import (
    ALLOWED_DIRS,
    ALLOWED_FILES,
    ExportVerdict,
    export_artefact,
)
from sentinel.config import TraceSettings
from sentinel.domain.common import new_ulid
from sentinel.storage.layout import StorageLayout
from sink_support import heartbeat, make_writer, new_key, run_created


def fake_value() -> str:
    return "V" + secrets.token_urlsafe(30)


def fake_provider_token() -> str:
    return "gh" + "p_" + secrets.token_hex(18)


def settings_for(data: Path, key: str, values: list[str] | None = None) -> Any:
    return SimpleNamespace(
        data_dir=data,
        audit_key=SecretStr(key),
        dashboard_token=None,
        trace=TraceSettings(),
        redaction_values=tuple(SecretStr(v) for v in (values or [])),
    )


class World:
    def __init__(self, base: Path, values: list[str] | None = None) -> None:
        self.repo = base / "repo"
        for d in ("traces", "trap_pack", "tests/trap_pack", "tests/integration/reliability"):
            (self.repo / d).mkdir(parents=True)
        self.data = base / ".sentinel"
        self.key = new_key()
        self.values = values or []
        self.settings = settings_for(self.data, self.key, self.values)
        self.src = base / "src"
        self.src.mkdir()

    def export(self, source: Path, dest: str, **kw: Any) -> ExportVerdict:
        return export_artefact(self.settings, source, self.repo / dest, repo_root=self.repo, **kw)

    def text(self, body: str, name: str = "note.md") -> Path:
        path = self.src / name
        path.write_text(body, "utf-8")
        return path

    def trace(self, *, repo_id: str = "roombook-s01", scripted: bool = False) -> tuple[Path, str]:
        writer = make_writer(self.data, self.key)
        run_id = new_ulid()
        created = run_created(run_id)
        if scripted:
            created.data["provenance"] = "scripted"
        writer.write(created)
        writer.write(heartbeat(run_id, data={"repo_id": repo_id}))
        return StorageLayout(self.data).run_trace_path(run_id), run_id


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def rules(verdict: ExportVerdict) -> set[str]:
    return {f.rule for f in verdict.findings}


# --- AUD-02 -------------------------------------------------------------------------------------


def test_clean_artefact_is_copied_byte_identically_and_logged(world: World) -> None:
    src = world.text("# Results\nnothing secret here, only prose\n")
    verdict = world.export(src, "tests/trap_pack/RESULTS.md")
    assert verdict.allowed, verdict.findings
    out = world.repo / "tests/trap_pack/RESULTS.md"
    assert out.read_bytes() == src.read_bytes()
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    log = (world.data / "export.log").read_text("utf-8")
    assert digest in log and '"ALLOW"' in log
    assert not list((world.data / "export-quarantine").iterdir())


def test_planted_provider_token_is_refused_without_the_value(world: World) -> None:
    token = fake_provider_token()
    src = world.text(f"line one\nthe key is {token} ok\n")
    verdict = world.export(src, "traces/note.md")
    assert not verdict.allowed and verdict.copied == ()
    assert not (world.repo / "traces/note.md").exists()
    shown = " ".join(f.render() for f in verdict.findings)
    assert token not in shown and "note.md:2" in shown and "provider:" in shown
    assert token not in (world.data / "export.log").read_text("utf-8")


def value_forms(value: str) -> dict[str, str]:
    raw = value.encode()
    out = {
        "plain": value,
        "url": quote(value, safe=""),
        "json": json.dumps(value)[1:-1],
        "hex": raw.hex(),
        "HEX": raw.hex().upper(),
    }
    for offset in range(3):
        # The value embedded in a longer byte string at each of the three alignments.
        padded = secrets.token_bytes(4 + offset) + raw + secrets.token_bytes(7)
        for name, enc in (("b64", base64.b64encode), ("b64u", base64.urlsafe_b64encode)):
            out[f"{name}{offset}"] = enc(padded).decode()
    return out


FORM_NAMES = ["plain", "url", "json", "hex", "HEX"] + [
    f"{n}{o}" for n in ("b64", "b64u") for o in range(3)
]


@pytest.mark.parametrize("name", FORM_NAMES)
def test_registered_value_in_every_form_is_refused(tmp_path: Path, name: str) -> None:
    value = "q/" + fake_value() + '+="\\x'  # characters that the URL, JSON and base64 forms change
    world = World(tmp_path, [value])
    form = value_forms(value)[name]
    src = world.text(f"prefix {form} suffix\n")
    verdict = world.export(src, "traces/x.md")
    assert not verdict.allowed and not (world.repo / "traces/x.md").exists()
    assert value not in " ".join(f.render() for f in verdict.findings)


def test_value_in_results_text_and_json_each_refused(tmp_path: Path) -> None:
    value = fake_value()
    world = World(tmp_path, [value])
    for dest, name in (
        ("tests/trap_pack/results.json", "r.json"),
        ("tests/trap_pack/RESULTS.md", "r.md"),
    ):
        verdict = world.export(world.text(f'{{"a": "{value}"}}', name), dest)
        assert not verdict.allowed and not (world.repo / dest).exists()


def test_directory_with_one_bad_file_copies_nothing(world: World) -> None:
    folder = world.src / "drill"
    folder.mkdir()
    (folder / "ok.txt").write_text("fine\n")
    (folder / "bad.txt").write_text("x " + fake_provider_token() + "\n")
    verdict = world.export(folder, "traces/drill")
    assert not verdict.allowed
    assert not (world.repo / "traces/drill").exists()


# --- EXP-01 -------------------------------------------------------------------------------------


def fake_scanner(base: Path, body: str) -> str:
    path = base / f"scanner-{secrets.token_hex(4)}"
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def test_scanner_missing_wrong_version_error_timeout_are_deny(world: World, tmp_path: Path) -> None:
    src = world.text("clean\n")
    cases = {
        "scanner:missing": str(tmp_path / "nope"),
        "scanner:wrong-version": fake_scanner(tmp_path, 'echo "8.0.0"'),
        "scanner:error": fake_scanner(
            tmp_path, 'if [ "$1" = version ]; then echo 8.30.1; else exit 9; fi'
        ),
    }
    for rule, binary in cases.items():
        verdict = world.export(src, f"traces/{rule.split(':')[1]}.md", gitleaks_bin=binary)
        assert not verdict.allowed and rules(verdict) == {rule}, rule
    slow = fake_scanner(tmp_path, 'if [ "$1" = version ]; then echo 8.30.1; else sleep 5; fi')
    verdict = world.export(src, "traces/slow.md", gitleaks_bin=slow, timeout=0.5)
    assert rules(verdict) == {"scanner:timeout"}
    assert not list((world.repo / "traces").iterdir())


def test_file_changed_between_scan_and_copy_is_refused(world: World) -> None:
    src = world.text("clean\n")

    def tamper(payload: Path) -> None:
        (payload / "note.md").write_text("changed after the scan\n")

    verdict = world.export(src, "traces/n.md", _after_scan=tamper)
    assert rules(verdict) == {"copy:changed-since-scan"}
    assert not (world.repo / "traces/n.md").exists()


def test_symlink_oversize_and_special_sources_are_refused(world: World) -> None:
    real = world.text("clean\n")
    link = world.src / "link.md"
    link.symlink_to(real)
    assert "source:symlink" in rules(world.export(link, "traces/l.md"))
    big = world.src / "big.bin"
    big.write_bytes(b"a" * 5000)
    assert rules(world.export(big, "traces/b.bin", max_bytes=1000)) == {"source:oversize"}
    fifo = world.src / "fifo"
    os.mkfifo(fifo)
    assert "source:not-a-file-or-directory" in rules(world.export(fifo, "traces/f"))
    folder = world.src / "d"
    folder.mkdir()
    (folder / "inner").symlink_to(real)
    assert "source:symlink" in rules(world.export(folder, "traces/d"))


def test_destination_must_be_on_the_exact_allowlist(world: World, tmp_path: Path) -> None:
    assert ALLOWED_DIRS == ("traces", "trap_pack", "tests/trap_pack")
    assert ALLOWED_FILES == ("tests/integration/reliability/MATRIX_RESULTS.md",)
    src = world.text("clean\n")
    (world.repo / "src").mkdir()
    for bad in (
        "src/x.md",
        "README.md",
        "tests/integration/reliability/other.md",
        "traces/../src/x.md",
        "tracesx/a.md",
        "tests/trap_pack_x/a.md",
    ):
        verdict = world.export(src, bad)
        assert not verdict.allowed, bad
        assert rules(verdict) <= {"dest:not-allowlisted", "dest:dotdot"}, bad
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    verdict = export_artefact(world.settings, src, outside / "a.md", repo_root=world.repo)
    assert rules(verdict) == {"dest:outside-repo"}
    (world.repo / "traces" / "sub").symlink_to(outside)
    assert rules(world.export(src, "traces/sub/a.md")) == {"dest:symlink"}
    assert not (outside / "a.md").exists()
    assert world.export(src, "tests/integration/reliability/MATRIX_RESULTS.md").allowed


def test_existing_destination_is_never_overwritten(world: World) -> None:
    src = world.text("clean\n")
    assert world.export(src, "traces/a.md").allowed
    again = world.text("other\n", "other.md")
    assert rules(world.export(again, "traces/a.md")) == {"dest:exists-no-overwrite"}
    assert (world.repo / "traces/a.md").read_text() == "clean\n"


# --- EXP-02 -------------------------------------------------------------------------------------


def test_clean_keyed_trace_is_exported(world: World) -> None:
    path, run_id = world.trace()
    verdict = world.export(path, f"traces/{run_id}.jsonl", source_data_dir=world.data)
    assert verdict.allowed, verdict.findings
    assert (world.repo / f"traces/{run_id}.jsonl").read_bytes() == path.read_bytes()


def test_scripted_trace_is_refused(world: World) -> None:
    path, run_id = world.trace(scripted=True)
    verdict = world.export(path, f"traces/{run_id}.jsonl", source_data_dir=world.data)
    assert rules(verdict) == {"trace:scripted"}


def test_trace_edited_after_a_passing_verify_is_refused(world: World) -> None:
    path, run_id = world.trace()
    assert world.export(path, f"traces/{run_id}.jsonl", source_data_dir=world.data).allowed
    lines = path.read_bytes().split(b"\n")
    event = json.loads(lines[1])
    event["summary"] = "tampered"
    lines[1] = json.dumps(event).encode()
    path.write_bytes(b"\n".join(lines))
    (world.repo / f"traces/{run_id}.jsonl").unlink()
    verdict = world.export(path, f"traces/{run_id}.jsonl", source_data_dir=world.data)
    assert rules(verdict) == {"trace:keyed-verify-failed"}


def test_trace_of_another_key_is_refused(world: World) -> None:
    path, run_id = world.trace()
    world.settings.audit_key = SecretStr(new_key())
    verdict = world.export(path, f"traces/{run_id}.jsonl", source_data_dir=world.data)
    assert rules(verdict) == {"trace:keyed-verify-failed"}


def test_trace_of_a_foreign_repo_or_without_data_dir_is_refused(world: World) -> None:
    path, run_id = world.trace(repo_id="acme-prod")
    verdict = world.export(path, f"traces/{run_id}.jsonl", source_data_dir=world.data)
    assert rules(verdict) == {"trace:repo-not-allowlisted"}
    ok = world.export(
        path,
        f"traces/{run_id}.jsonl",
        source_data_dir=world.data,
        h3_repo_ids=frozenset({"acme-prod"}),
    )
    assert ok.allowed
    path2, run2 = world.trace()
    assert rules(world.export(path2, f"traces/{run2}.jsonl")) == {
        "trace:no-data-dir-for-keyed-verify"
    }


def test_trap_trace_needs_the_pack_to_be_committable(world: World) -> None:
    path, run_id = world.trace()
    dest = f"traces/trap/2026-11-28/{run_id}.jsonl"
    assert rules(world.export(path, dest, source_data_dir=world.data)) == {
        "trace:withheld-pack-licence"
    }
    final = world.export(path, dest, source_data_dir=world.data, pack_committable=True)
    assert final.allowed, [(f.rule, f.line) for f in final.findings]


# --- EXP-03 / EXP-04 ----------------------------------------------------------------------------


def test_long_hex_ids_and_ulids_do_not_block_but_a_planted_token_does(world: World) -> None:
    body = "\n".join(
        ["chain " + secrets.token_hex(32), "commit " + secrets.token_hex(20), "run " + new_ulid()]
    )
    assert world.export(world.text(body + "\n", "ids.md"), "traces/ids.md").allowed
    planted = world.text(body + "\nleak " + fake_provider_token() + "\n", "ids2.md")
    verdict = world.export(planted, "traces/ids2.md")
    assert not verdict.allowed and not (world.repo / "traces/ids2.md").exists()


def test_trace_hex_fields_pass_but_a_generic_key_in_the_same_file_does_not(world: World) -> None:
    fields = "\n".join(
        json.dumps({"key_fingerprint": secrets.token_hex(8), "hash": secrets.token_hex(32)})
        for _ in range(40)
    )
    assert world.export(world.text(fields + "\n", "fields.jsonl"), "traces/fields.jsonl").allowed
    leak = "api" + "_key = " + secrets.token_urlsafe(24)
    planted = world.text(fields + "\n" + leak + "\n", "planted.jsonl")
    verdict = world.export(planted, "traces/planted.jsonl")
    assert not verdict.allowed and any(r.startswith("gitleaks:") for r in rules(verdict))
    assert not (world.repo / "traces/planted.jsonl").exists()


def test_the_repository_traces_and_results_scan_clean(world: World) -> None:
    root = Path(__file__).resolve().parents[3]
    for sub in ("traces", "tests/trap_pack"):
        folder = root / sub
        if not folder.is_dir():
            continue
        for path in folder.rglob("*"):
            if path.is_file():
                text = path.read_text("utf-8", "replace")
                probe = world.text(text, "probe.txt")
                verdict = world.export(probe, f"traces/probe-{new_ulid()}.txt")
                assert verdict.allowed, (path, verdict.findings)
