# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-08 PR 1: the POL-27 export gate (AUD-02, EXP-01 to EXP-04, the P4-08r findings, L242).

Every fake secret is assembled at runtime from fragments and a fixed seed, in shapes that the
rules always detect (no stopword, never letters-only), so each test is deterministic. No
credential-shaped string is committed and no value is printed (CL rule 2)."""

from __future__ import annotations

import base64
import contextlib
import gzip
import hashlib
import io
import json
import os
import random
import secrets
import sqlite3
import stat
import sys
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import pytest
from pydantic import SecretStr
from typer.testing import CliRunner

from sentinel import cli
from sentinel.audit import export_gate
from sentinel.audit.export_gate import (
    ALLOWED_DIRS,
    ALLOWED_FILES,
    ExportVerdict,
    export_artefact,
)
from sentinel.audit.verify import verify_trace
from sentinel.config import TraceSettings
from sentinel.domain.common import Actor, branch_name, new_ulid, utc_now
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventType,
    EvidenceRecordedData,
    ManagerAdmittedData,
    ManagerQueuedData,
    RunOutcomeData,
    ToolResultData,
    WriteResult,
    WriteStatus,
)
from sentinel.domain.evidence import Evidence, EvidenceKind, EvidenceStatus
from sentinel.domain.forge import ForgeKind, PrRecord
from sentinel.domain.grammars import REPO_ID_RE, matches
from sentinel.domain.run import Outcome, RunState
from sentinel.domain.workitem import Channel
from sentinel.storage.layout import StorageLayout
from sink_support import heartbeat, make_writer, new_key, run_created, system_event

_HEX = "0123456789abcdef"
_CONS = "bcdfghjkmnpqrstvwxz"
_DIGITS = "23456789"
_UP = "ABCDEFGHJKLMNPQRSTUVWXYZ"
_LOW = "abcdefghijkmnopqrstuvwxyz"


class Fakes:
    """Runtime fakes from a fixed seed: deterministic, and never written to a file."""

    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)

    def hexs(self, n: int) -> str:
        return "".join(self.rng.choice(_HEX) for _ in range(n))

    def provider(self) -> str:
        """GitHub-token shaped: SENTINEL's provider pattern and gitleaks both flag it."""
        return "gh" + "p_" + self.hexs(36)

    def gitleaks_only(self) -> str:
        """DigitalOcean-token shaped: a gitleaks rule; SENTINEL has no pattern for it."""
        return "dop" + "_v1_" + self.hexs(64)

    def generic(self) -> str:
        """Alternating consonant and digit: no stopword, not letters-only (P4-08r: 3000/3000)."""
        return "".join(self.rng.choice(_CONS) + self.rng.choice(_DIGITS) for _ in range(12))

    def random_token(self) -> str:
        """Upper, lower and digit in turn: what the entropy rule always flags."""
        return "".join(
            self.rng.choice(_UP) + self.rng.choice(_LOW) + self.rng.choice(_DIGITS)
            for _ in range(14)
        )

    def value(self) -> str:
        return "V" + "".join(self.rng.choice(_UP + _LOW + _DIGITS) for _ in range(30))


def settings_for(data: Path, key: str, values: list[str] | None = None, h3: str | None = None) -> Any:
    return SimpleNamespace(
        data_dir=data,
        audit_key=SecretStr(key),
        dashboard_token=None,
        trace=TraceSettings(),
        redaction_values=tuple(SecretStr(v) for v in (values or [])),
        github=SimpleNamespace(repo_id=h3),
    )


class World:
    def __init__(self, base: Path, values: list[str] | None = None, h3: str | None = None) -> None:
        self.base = base
        self.repo = base / "repo"
        for d in ("traces", "tests/trap_pack", "tests/integration/reliability"):
            (self.repo / d).mkdir(parents=True)
        self.data = base / ".sentinel"
        self.key = new_key()
        self.settings = settings_for(self.data, self.key, values, h3)
        self.src = base / "src"
        self.src.mkdir()

    def export(self, source: Path, dest: str, **kw: Any) -> ExportVerdict:
        """The gate with its decisions written to this data directory's system trace, under
        the key the settings hold (16 L-J10)."""
        kw.setdefault("source_data_dir", self.data)
        if "events" in kw:
            return export_artefact(self.settings, source, self.repo / dest, repo_root=self.repo,
                                   **kw)
        sink = make_writer(self.data, self.settings.audit_key.get_secret_value())
        try:
            return export_artefact(self.settings, source, self.repo / dest, repo_root=self.repo,
                                   events=sink, **kw)
        finally:
            sink.close()

    def file(self, body: str | bytes, name: str = "note.md") -> Path:
        path = self.src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(body, bytes):
            path.write_bytes(body)
        else:
            path.write_text(body, "utf-8")
        return path

    def trace(
        self,
        data: dict[str, Any] | None = None,
        *,
        scripted: bool = False,
        blobs: list[str] = (),  # type: ignore[assignment]
        extra: list[EventDraft] = (),  # type: ignore[assignment]
        extra_for: Any = None,
        close: Outcome | None = None,
        repo_id: str = "roombook-s01",
    ) -> tuple[Path, str, Any]:
        writer = make_writer(self.data, self.key)
        run_id = new_ulid()
        created = run_created(run_id)
        if scripted:
            created.data["provenance"] = "scripted"
        assert writer.write(created).persisted
        payload = {"repo_id": repo_id, **(data or {})}
        assert writer.write(heartbeat(run_id, data=payload)).persisted
        for text in blobs:
            result = writer.put_blob(text.encode("utf-8"))
            assert result.sha256 is not None, result.error_class
            done = ToolResultData(action="run_tests", result_class="ok", summary="done",
                                  duration_ms=1, output_blob=result.sha256)
            assert writer.write(EventDraft(
                scope=EventScope.RUN, run_id=run_id, type=EventType.TOOL_FINISHED,
                state=RunState.REPRODUCING, actor=Actor.SYSTEM, summary="tool finished",
                data=done.model_dump(mode="json"))).persisted
        for draft in [*extra, *(extra_for(run_id) if extra_for else [])]:
            assert writer.write(draft.model_copy(update={"run_id": run_id})).persisted
        if matches(REPO_ID_RE, repo_id):
            # F-22: the run's repository at a code-written position too, as in a real run (the
            # heartbeat above is not one). Written last, so no earlier line moves; an ID the
            # event schema refuses stays in the heartbeat alone.
            admitted = ManagerAdmittedData(repo_id=repo_id, active_runs=1, concurrency_limit=1)
            assert writer.write(EventDraft(
                scope=EventScope.RUN, run_id=run_id, type=EventType.MANAGER_ADMITTED,
                state=RunState.QUEUED, actor=Actor.SYSTEM, summary="manager: admitted",
                data=admitted.model_dump(mode="json"))).persisted
        if close is not None:
            assert writer.close_run(run_id, close).persisted
        return StorageLayout(self.data).run_trace_path(run_id), run_id, writer


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def rules(verdict: ExportVerdict) -> set[str]:
    return {f.rule for f in verdict.findings}


def shown(verdict: ExportVerdict) -> str:
    return " ".join(f.render() for f in verdict.findings)


def checked(world: World) -> list[dict[str, Any]]:
    """The `export.checked` records in the data directory's system trace."""
    path = StorageLayout(world.data).system_trace_path
    if not path.is_file():
        return []
    events = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]
    return [e["data"] for e in events if e["type"] == "export.checked"]


def recorded_text(world: World) -> str:
    """Everything the gate recorded: the system trace and, if it was used, export.log."""
    path = StorageLayout(world.data).system_trace_path
    log = world.data / "export.log"
    return (path.read_text("utf-8") if path.is_file() else "") + (
        log.read_text("utf-8") if log.is_file() else ""
    )


SCAN_PREFIXES = ("gitleaks:", "provider:", "value:", "entropy:")


def refused_with(verdict: ExportVerdict, expected: set[str]) -> bool:
    """`expected` are all among the rules, and every other rule is a secret scan's finding."""
    extra = rules(verdict) - expected
    return expected <= rules(verdict) and all(r.startswith(SCAN_PREFIXES) for r in extra)


def nothing_new(world: World) -> bool:
    """No file below the repository's export roots."""
    return not any(p.is_file() for p in (world.repo / "traces").rglob("*")) and not any(
        p.is_file() for p in (world.repo / "tests/trap_pack").rglob("*")
    )


# --- AUD-02 (a) ------------------------------------------------------------------------------------


def test_aud02_token_in_a_trace_a_blob_a_report_and_results_is_refused(tmp_path: Path) -> None:
    fakes = Fakes(1)
    cases = []
    w = World(tmp_path / "trace")
    path, run_id, _ = w.trace({"note": "x " + fakes.provider()})
    cases.append((w, path, f"traces/{run_id}.jsonl"))
    w = World(tmp_path / "blob")
    path, run_id, _ = w.trace(blobs=["output " + fakes.provider() + "\n"])
    cases.append((w, path, f"traces/{run_id}.jsonl"))
    w = World(tmp_path / "report")
    cases.append((w, w.file("# Report\nkey " + fakes.provider() + "\n"), "traces/report.md"))
    w = World(tmp_path / "results-md")
    cases.append((w, w.file("| a | " + fakes.provider() + " |\n", "r.md"), ALLOWED_FILES[0]))
    w = World(tmp_path / "results-json")
    body = json.dumps({"rows": [{"x": fakes.provider()}]})
    cases.append((w, w.file(body, "r.json"), ALLOWED_FILES[1]))
    for w, source, dest in cases:
        token_text = source.read_text("utf-8")
        verdict = w.export(source, dest)
        assert not verdict.allowed and verdict.copied == (), dest
        assert nothing_new(w), dest
        assert any(r.startswith(("provider:", "gitleaks:")) for r in rules(verdict)), dest
        assert any(r["verdict"] == "DENY" for r in checked(w)), dest
        text = shown(verdict) + recorded_text(w)
        assert "gh" + "p_" not in text and source.name not in text, dest
        assert token_text not in text


def value_forms(value: str) -> dict[str, str]:
    raw = value.encode()
    out = {
        "plain": value,
        "url": quote(value, safe=""),
        "json": json.dumps(value)[1:-1],
        "hex": raw.hex(),
        "HEX": raw.hex().upper(),
    }
    rng = random.Random(7)
    for offset in range(3):
        padded = rng.randbytes(4 + offset) + raw + rng.randbytes(7)
        for name, enc in (("b64", base64.b64encode), ("b64u", base64.urlsafe_b64encode)):
            out[f"{name}{offset}"] = enc(padded).decode()
    return out


FORM_NAMES = ["plain", "url", "json", "hex", "HEX"] + [
    f"{n}{o}" for n in ("b64", "b64u") for o in range(3)
]


@pytest.mark.parametrize("name", FORM_NAMES)
def test_aud02_registered_value_in_every_form_is_refused(tmp_path: Path, name: str) -> None:
    value = "q/" + Fakes(2).value() + '+="\\x'  # characters the URL, JSON and base64 forms change
    world = World(tmp_path, [value])
    form = value_forms(value)[name]
    verdict = world.export(world.file(f"prefix {form} suffix\n"), "traces/x.md")
    assert not verdict.allowed and nothing_new(world)
    assert any(r.startswith("value:") for r in rules(verdict)), rules(verdict)
    assert value not in shown(verdict)


# --- EXP-01 (b) ------------------------------------------------------------------------------------


def fake_scanner(base: Path, body: str) -> str:
    path = base / f"scanner-{secrets.token_hex(4)}"
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def test_exp01_scanner_missing_wrong_version_error_and_timeout_are_deny(
    world: World, tmp_path: Path
) -> None:
    src = world.file("clean\n")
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
    # "No leaks" (exit 0) without a report is an error too: the scanner must prove it ran.
    silent = fake_scanner(tmp_path, 'if [ "$1" = version ]; then echo 8.30.1; else exit 0; fi')
    assert rules(world.export(src, "traces/silent.md", gitleaks_bin=silent)) == {"scanner:error"}
    slow = fake_scanner(tmp_path, 'if [ "$1" = version ]; then echo 8.30.1; else sleep 5; fi')
    verdict = world.export(src, "traces/slow.md", gitleaks_bin=slow, timeout=0.5)
    assert rules(verdict) == {"scanner:timeout"}
    assert nothing_new(world)


def test_exp01_file_changed_between_scan_and_copy_is_refused(world: World) -> None:
    src = world.file("clean\n")

    def tamper(payload: Path) -> None:
        (payload / "000001").write_text("changed after the scan\n")

    verdict = world.export(src, "traces/n.md", _after_scan=tamper)
    assert rules(verdict) == {"copy:changed-since-scan"}
    assert nothing_new(world)


def test_exp01_symlink_oversize_and_special_sources_are_refused(world: World) -> None:
    real = world.file("clean\n")
    link = world.src / "link.md"
    link.symlink_to(real)
    assert rules(world.export(link, "traces/l.md")) == {"source:symlink"}
    big = world.file("a" * 5000, "big.md")
    assert rules(world.export(big, "traces/b.md", max_bytes=1000)) == {"source:oversize"}
    fifo = world.src / "fifo"
    os.mkfifo(fifo)
    assert rules(world.export(fifo, "traces/f.md")) == {"source:not-a-file-or-directory"}
    folder = world.src / "d"
    folder.mkdir()
    (folder / "inner.md").symlink_to(real)
    assert rules(world.export(folder, "traces/d")) == {"source:symlink"}
    assert nothing_new(world)


def test_exp01_destination_must_be_on_the_exact_allowlist(world: World, tmp_path: Path) -> None:
    assert ALLOWED_DIRS == ("traces",)
    assert ALLOWED_FILES == ("tests/trap_pack/RESULTS.md", "tests/trap_pack/results.json")
    src = world.file("clean\n")
    (world.repo / "src").mkdir()
    for bad in (
        "src/x.md", "README.md", "trap_pack/x.md", "tests/trap_pack/other.md",
        "tests/integration/reliability/MATRIX_RESULTS.md", "tracesx/a.md",
        "tests/trap_pack_x/a.md", "traces",
    ):
        verdict = world.export(src, bad)
        assert rules(verdict) == {"dest:not-allowlisted"}, bad
    assert rules(world.export(src, "traces/../src/x.md")) == {"dest:dotdot"}
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    verdict = export_artefact(world.settings, src, outside / "a.md", repo_root=world.repo)
    assert rules(verdict) == {"dest:outside-repo"}
    (world.repo / "traces" / "sub").symlink_to(outside)
    assert rules(world.export(src, "traces/sub/a.md")) == {"dest:symlink"}
    assert not (outside / "a.md").exists()
    assert world.export(src, ALLOWED_FILES[0]).allowed


def test_exp01_existing_destination_is_never_overwritten(world: World) -> None:
    src = world.file("clean\n")
    assert world.export(src, "traces/a.md").allowed
    again = world.file("other\n", "other.md")
    assert rules(world.export(again, "traces/a.md")) == {"dest:exists-no-overwrite"}
    assert (world.repo / "traces/a.md").read_text() == "clean\n"


# --- EXP-02 (c) ------------------------------------------------------------------------------------


def test_exp02_scripted_trace_is_refused_for_traces(world: World) -> None:
    path, run_id, _ = world.trace(scripted=True)
    assert rules(world.export(path, f"traces/{run_id}.jsonl")) == {"trace:scripted"}
    assert rules(world.export(path, f"traces/drill/{run_id}.jsonl")) == {"trace:scripted"}
    assert nothing_new(world)


def test_exp02_trace_edited_after_a_passing_export_is_refused(world: World) -> None:
    path, run_id, _ = world.trace()
    assert world.export(path, f"traces/{run_id}.jsonl").allowed
    lines = path.read_bytes().split(b"\n")
    event = json.loads(lines[1])
    event["summary"] = "tampered"
    lines[1] = json.dumps(event).encode()
    path.write_bytes(b"\n".join(lines))
    verdict = world.export(path, f"traces/again/{run_id}.jsonl")
    # json.dumps with spaces is not the writer's canonical JSON (N2), and the HMAC fails.
    assert rules(verdict) == {"trace:not-canonical", "trace:keyed-verify-failed"}
    assert not (world.repo / f"traces/again/{run_id}.jsonl").exists()


def test_exp02_trace_of_another_key_is_refused(world: World) -> None:
    path, run_id, _ = world.trace()
    world.settings.audit_key = SecretStr(new_key())
    # NOT CHECKED under L244 (a whole-directory rotation) is the rule. Nothing is proven under
    # this key, so nothing is masked and the scans may add findings (the other key's
    # fingerprint is a 16-hex value under a "key" name); they never replace the verdict.
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert not verdict.allowed and refused_with(verdict, {"trace:keyed-verify-not-checked"})


def test_exp02_foreign_repo_and_no_data_dir_are_refused(world: World) -> None:
    path, run_id, _ = world.trace(repo_id="acme-prod")
    assert rules(world.export(path, f"traces/{run_id}.jsonl")) == {"trace:repo-not-allowlisted"}
    path2, run2, _ = world.trace()
    verdict = world.export(path2, f"traces/{run2}.jsonl", source_data_dir=None)
    assert rules(verdict) == {"trace:no-data-dir-for-keyed-verify"}


# --- EXP-03 (d) ------------------------------------------------------------------------------------


def test_exp03_clean_artefacts_are_copied_byte_identically_and_logged(world: World) -> None:
    src = world.file("# Results\nnothing secret here, only prose\n")
    verdict = world.export(src, ALLOWED_FILES[0])
    assert verdict.allowed, verdict.findings
    out = world.repo / ALLOWED_FILES[0]
    assert out.read_bytes() == src.read_bytes()
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    rows = checked(world)  # export.checked system events (16 L-J10), not export.log
    assert any(r["verdict"] == "ALLOW" and r["sha256"] == digest for r in rows)
    assert not any("file" in r for r in rows)  # hashes and indexes only, never a name
    assert verdict.fallback == 0 and not (world.data / "export.log").exists()
    assert not list((world.data / "export-quarantine").iterdir())
    path, run_id, _ = world.trace(blobs=["clean tool output\n"])
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert verdict.allowed, verdict.findings
    assert (world.repo / f"traces/{run_id}.jsonl").read_bytes() == path.read_bytes()
    blob = next(p for p in verdict.copied if "blobs" in p.parts)
    assert blob.read_bytes() == StorageLayout(world.data).blob_path(blob.name).read_bytes()


def test_exp03_the_repository_traces_and_results_scan_clean(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[3]
    files = [p for p in (root / "traces").rglob("*") if p.is_file()] if (
        root / "traces"
    ).is_dir() else []
    files += [root / f for f in ALLOWED_FILES if (root / f).is_file()]
    if not files:
        pytest.skip("no committed export artefact yet (traces/ and the two results files)")
    world = World(tmp_path)
    checked = 0
    for path in files:
        rel = path.relative_to(root).as_posix()
        if path.suffix == ".jsonl" or "blobs" in path.parts:
            continue  # a committed trace verifies only under its own key; CI's gitleaks scans it
        verdict = world.export(path, rel)
        assert verdict.allowed, (rel, verdict.findings)
        checked += 1
    assert checked or files


# --- EXP-04 (e) ------------------------------------------------------------------------------------


def test_exp04_hex_ids_and_a_ulid_in_a_trace_pass_but_a_token_in_it_does_not(
    world: World,
) -> None:
    fakes = Fakes(4)
    ids = {"chain": fakes.hexs(64), "commit": fakes.hexs(40), "run": new_ulid()}
    path, run_id, _ = world.trace(ids)
    assert world.export(path, f"traces/{run_id}.jsonl").allowed
    path2, run2, _ = world.trace({**ids, "leak": "k " + fakes.provider()})
    verdict = world.export(path2, f"traces/{run2}.jsonl")
    assert not verdict.allowed and not (world.repo / f"traces/{run2}.jsonl").exists()
    assert "provider:github_token" in rules(verdict)
    path3, run3, _ = world.trace({**ids, "api_key": fakes.generic()})
    assert "gitleaks:generic-api-key" in rules(world.export(path3, f"traces/{run3}.jsonl"))


# --- C1: content policy and full coverage ---------------------------------------------------------


def test_c1_binary_compressed_archives_pdf_utf16_and_svg_are_refused(world: World) -> None:
    fakes = Fakes(5)
    body = ("k = " + fakes.gitleaks_only() + "\n").encode()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("word/document.xml", body)
    cases = {
        "gzip.md": gzip.compress(body),
        "docx.md": archive.getvalue(),
        "pdf.md": b"%PDF-1.4\n" + body,
        "utf16.md": body.decode().encode("utf-16"),
        "utf16le.md": body.decode().encode("utf-16-le"),
        "bom.md": b"\xef\xbb\xbf" + body,
        "esc.md": b"\x1b[31m" + body,
        "svg.md": b"<svg xmlns='http://www.w3.org/2000/svg'>" + body + b"</svg>",
    }
    for name, data in cases.items():
        verdict = world.export(world.file(data, name), f"traces/{name}")
        assert not verdict.allowed and rules(verdict) <= {
            "content:not-utf8-text", "content:control-character", "content:bom",
            "content:binary-or-document-signature", "content:svg",
        }, (name, rules(verdict))
    for name in ("x.pdf", "x.docx", "x.svg", "x.zip", "x.gz", "x.py"):
        verdict = world.export(world.file("plain\n", name), f"traces/{name}")
        assert rules(verdict) == {"name:extension"}, name
    assert nothing_new(world)


def test_c1_gitleaks_sees_content_its_path_and_type_rules_would_skip(world: World) -> None:
    fakes = Fakes(6)
    names = ("package-lock.json", "gitleaks.json", "vendor.md")
    for name in names:
        src = world.file(json.dumps({"k": fakes.gitleaks_only()}) + "\n", name)
        assert "gitleaks:digitalocean-pat" in rules(world.export(src, f"traces/{name}")), name
    # "ustar" at byte 257 makes gitleaks' type sniffing call the content a tar archive.
    data = bytearray(("k = " + fakes.gitleaks_only() + "\n" + "y" * 400 + "\n").encode())
    data[257:262] = b"ustar"
    verdict = world.export(world.file(bytes(data), "tar.md"), "traces/tar.md")
    assert "gitleaks:digitalocean-pat" in rules(verdict)
    # A token followed by a JSON-escaped control character evades the raw rule boundary.
    escaped = json.dumps({"k": fakes.gitleaks_only() + "\t" + "z"}) + "\n"
    verdict = world.export(world.file(escaped, "esc.json"), "traces/esc.json")
    assert "gitleaks:digitalocean-pat" in rules(verdict)
    assert nothing_new(world)


def test_c1_the_entropy_rule_catches_a_bare_random_token(world: World) -> None:
    src = world.file("the value was " + Fakes(7).random_token() + " in the log\n", "e.md")
    assert "entropy:high" in rules(world.export(src, "traces/e.md"))
    request = "req_" + "".join(Fakes(8).rng.choice(_UP + _LOW + _DIGITS) for _ in range(24))
    ok = world.file(f"request {request} run {new_ulid()} id {secrets.token_hex(16)}\n", "ok.md")
    assert world.export(ok, "traces/ok.md").allowed


# --- H1: the inline allow marker ----------------------------------------------------------------


def test_h1_the_allow_marker_in_any_case_refuses_and_never_hides_a_token(world: World) -> None:
    fakes = Fakes(9)
    marker = "gitleaks" + ":allow"
    for n, text in enumerate((marker, marker.upper(), "GitLeaks:Allow")):
        src = world.file(f"k = {fakes.gitleaks_only()} # {text}\n", f"m{n}.md")
        assert rules(world.export(src, f"traces/m{n}.md")) == {"content:gitleaks-allow-marker"}
    path, run_id, _ = world.trace({"a": fakes.gitleaks_only(), "b": marker})
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert rules(verdict) == {"content:gitleaks-allow-marker"}
    # Without the marker the token alone is found by gitleaks (the flag --ignore-gitleaks-allow
    # is passed as well, so the marker could not switch it off either).
    path2, run2, _ = world.trace({"a": fakes.gitleaks_only()})
    assert "gitleaks:digitalocean-pat" in rules(world.export(path2, f"traces/{run2}.jsonl"))
    assert nothing_new(world)


# --- H2: no allowlist, placeholders only for proven values ----------------------------------------


def test_h2_hex_under_trace_field_names_is_scanned_everywhere_else(world: World) -> None:
    fakes = Fakes(10)
    leak = fakes.generic()
    cases = [
        ("tests-results", json.dumps({"key_fingerprint": leak, "api_key": leak}), ALLOWED_FILES[1]),
        ("free-text", f"config says key_fingerprint: {leak} api_key = {leak}\n", "traces/f.md"),
    ]
    for name, body, dest in cases:
        assert "gitleaks:generic-api-key" in rules(world.export(world.file(body, name), dest))
    for data in (
        {"tool_result": {"key_fingerprint": leak, "secret_key": leak}},
        {"api-hash": leak, "token.mac": leak, "api_key": leak},
        {"deep": [{"key_fingerprint": leak.upper(), "api_key": leak}]},
    ):
        path, run_id, _ = world.trace(data)
        verdict = world.export(path, f"traces/{run_id}.jsonl")
        assert "gitleaks:generic-api-key" in rules(verdict), data
    assert export_gate._GITLEAKS_CONFIG == "[extend]\nuseDefault = true\n"
    assert nothing_new(world)


def test_h2_placeholders_replace_only_the_proven_values(world: World) -> None:
    path, run_id, writer = world.trace(blobs=["tool output\n"])
    item = export_gate._Item(1, path.read_bytes(), kind="trace")
    item.text = item.data.decode()
    parsed = export_gate._parse_jsonl(item.text)
    assert isinstance(parsed, list)
    item.events = parsed
    sha = next(e["data"]["output_blob"] for e in parsed if e and e["type"] == "tool.finished")
    fingerprint = parsed[0]["data"]["key_fingerprint"]
    proofs = export_gate._Proofs(True, export_gate._fingerprint(world.settings), frozenset({sha}))
    text = export_gate._placeholder_text(item, proofs)
    assert len(text) == len(item.text)
    assert fingerprint not in text and sha not in text
    assert all(e["hash"] not in text and e["prev_hash"] not in text for e in parsed if e)
    # Without the proofs nothing is replaced.
    none = export_gate._Proofs(False, None, frozenset())
    assert export_gate._placeholder_text(item, none) == item.text


# --- H3: no cap ---------------------------------------------------------------------------------


def test_h3_a_value_past_the_redactor_cap_is_still_found(tmp_path: Path) -> None:
    fakes = Fakes(11)
    value = fakes.value()
    world = World(tmp_path, [value])
    long_line = "a " * 550_000 + value + "\n"
    verdict = world.export(world.file(long_line, "long.md"), "traces/long.md")
    assert "value:registered" in rules(verdict)
    many = "short line\n" * 14_000 + value + "\n"
    assert "value:registered" in rules(world.export(world.file(many, "many.md"), "traces/many.md"))
    token = "b " * 550_000 + fakes.provider() + "\n"
    verdict = world.export(world.file(token, "tok.md"), "traces/tok.md")
    assert "provider:github_token" in rules(verdict)
    assert nothing_new(world)


# --- H4: names ---------------------------------------------------------------------------------------


def test_h4_names_are_scanned_and_never_shown(tmp_path: Path) -> None:
    fakes = Fakes(12)
    value = fakes.value()
    world = World(tmp_path, [value])
    folder = world.src / "drill"
    folder.mkdir()
    (folder / "ok.md").write_text("fine\n")
    (folder / (fakes.provider() + ".md")).write_text("fine\n")
    verdict = world.export(folder, "traces/drill")
    assert any(r.startswith("name:provider:") for r in rules(verdict))
    folder2 = world.src / "drill2"
    folder2.mkdir()
    (folder2 / (value + ".md")).write_text("fine\n")
    verdict = world.export(folder2, "traces/drill2")
    assert "name:value:registered" in rules(verdict)
    assert value not in shown(verdict) and value not in recorded_text(world)
    for bad in ("a b.md", "x\ny.md", "é.md", ".hidden.md"):
        folder3 = world.src / f"bad{secrets.token_hex(2)}"
        folder3.mkdir()
        (folder3 / bad).write_text("fine\n")
        verdict = world.export(folder3, f"traces/{folder3.name}")
        assert rules(verdict) <= {"name:charset", "name:component", "name:dotfile"}, bad
        assert bad not in shown(verdict)
    finding = verdict.findings[0]
    assert finding.index == 1 and finding.sha256 is not None and isinstance(finding, str)
    assert nothing_new(world)


# --- H5: traces identified by content --------------------------------------------------------------


def test_h5_trace_conditions_run_for_every_jsonl_and_any_event_content(world: World) -> None:
    path, run_id, _ = world.trace(repo_id="acme-prod")
    renamed = world.file(path.read_bytes(), "run-copy.jsonl")
    assert rules(world.export(renamed, "traces/run-copy.jsonl")) == {"trace:repo-not-allowlisted"}
    good, good_id, _ = world.trace()
    lines = good.read_bytes().split(b"\n")
    event = json.loads(lines[1])
    event["summary"] = "edited"
    lines[1] = json.dumps(event, sort_keys=True, separators=(",", ":")).encode()
    edited = world.file(b"\n".join(lines), "edited.jsonl")
    assert rules(world.export(edited, f"traces/{good_id}.jsonl")) == {"trace:keyed-verify-failed"}
    scripted, _sid, _ = world.trace(scripted=True)
    copy_ = world.file(scripted.read_bytes(), "drill.jsonl")
    assert rules(world.export(copy_, "traces/drill/drill.jsonl")) == {"trace:scripted"}
    as_md = world.file(good.read_bytes(), "trace.md")
    assert rules(world.export(as_md, "traces/trace.md")) == {"trace:not-jsonl"}
    not_a_trace = world.file('{"a": 1}\n', "x.jsonl")
    assert rules(world.export(not_a_trace, "traces/x.jsonl")) == {"trace:not-a-trace"}
    assert nothing_new(world)


def test_h5_scripted_traces_only_in_the_scripted_folder_and_only_all_scripted(
    world: World,
) -> None:
    scripted, sid, _ = world.trace(scripted=True)
    assert world.export(scripted, f"traces/scripted/{sid}.jsonl").allowed
    live, lid, _ = world.trace()
    verdict = world.export(live, f"traces/scripted/{lid}.jsonl")
    assert rules(verdict) == {"trace:scripted-folder-needs-a-scripted-trace"}


def test_h5_the_system_trace_is_verified_as_the_system_trace(world: World) -> None:
    writer = make_writer(world.data, world.key)
    assert writer.write(system_event()).persisted
    path = StorageLayout(world.data).system_trace_path
    assert world.export(path, "traces/drill/system.jsonl").allowed
    data = path.read_bytes().replace(b"operator stop", b"operator halt")
    edited = world.file(data, "system.jsonl")
    assert rules(world.export(edited, "traces/drill2/system.jsonl")) == {
        "trace:keyed-verify-failed"
    }


# --- H6: no code reaches the tree --------------------------------------------------------------------


def test_h6_code_config_and_dotfiles_never_reach_the_tree(world: World) -> None:
    for name in ("conftest.py", "test_x.py", "pytest.ini", "pyproject.toml", "setup.cfg",
                 "tox.ini", "__init__.json", "conftest.md", ".github/ci.md", ".x.md"):
        folder = world.src / f"pack{secrets.token_hex(2)}"
        (folder / name).parent.mkdir(parents=True)
        (folder / name).write_text("x = 1\n")
        verdict = world.export(folder, f"traces/{folder.name}")
        assert not verdict.allowed and rules(verdict) <= {
            "name:extension", "name:dotfile", "name:forbidden-stem", "name:component",
        }, (name, rules(verdict))
    folder = world.src / "dir"
    folder.mkdir()
    (folder / "a.md").write_text("ok\n")
    assert rules(world.export(folder, ALLOWED_FILES[0])) == {"dest:file-entry-needs-a-file"}
    assert nothing_new(world)


# --- M1, M2: all or nothing, no symlink, shared blobs ---------------------------------------------


def test_m1_a_failed_copy_removes_everything_and_says_so(world: World) -> None:
    path, run_id, _ = world.trace(blobs=["some output\n"])
    (world.repo / "traces" / "blobs").write_text("a file where the blob directory goes\n")
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert not verdict.allowed and verdict.stage == "copy" and verdict.leftover == ()
    assert rules(verdict) == {"dest:symlink-or-not-a-directory"}
    assert verdict.copied == ()
    assert not (world.repo / f"traces/{run_id}.jsonl").exists()


def test_m2_blob_paths_are_symlink_checked_and_shared_blobs_are_fine(
    world: World, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (world.repo / "traces" / "blobs").symlink_to(outside)
    path, run_id, _ = world.trace(blobs=["shared output\n"])
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert not verdict.allowed and verdict.stage == "copy"
    assert rules(verdict) == {"dest:symlink-or-not-a-directory"}
    assert not any(outside.rglob("*")) and not (world.repo / f"traces/{run_id}.jsonl").exists()
    (world.repo / "traces" / "blobs").unlink()
    assert world.export(path, f"traces/{run_id}.jsonl").allowed
    path2, run2, _ = world.trace(blobs=["shared output\n"])
    verdict = world.export(path2, f"traces/{run2}.jsonl")
    assert verdict.allowed, verdict.findings
    assert len(verdict.copied) == 1  # the blob was already there, byte-identical


# --- M3: blob references by the schema's fields -------------------------------------------------


def test_m3_evidence_output_ref_is_exported_and_unknown_refs_refuse(world: World) -> None:
    writer = make_writer(world.data, world.key)
    sha = writer.put_blob(b"sandbox output\n").sha256
    assert sha is not None

    def evidence_for(run_id: str) -> list[EventDraft]:
        evidence = Evidence(run_id=run_id, kind=EvidenceKind.LINT_PASSED,
                            status=EvidenceStatus.PASSED, ts=utc_now(), exit_code=0,
                            output_ref=sha)
        return [EventDraft(scope=EventScope.RUN, run_id=run_id,
                           type=EventType.EVIDENCE_RECORDED, state=RunState.VERIFYING,
                           actor=Actor.SYSTEM, summary="lint passed",
                           data=EvidenceRecordedData(evidence=evidence).model_dump(mode="json"))]

    path, run_id, _ = world.trace(extra_for=evidence_for)
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert verdict.allowed, verdict.findings
    assert any(p.name == sha for p in verdict.copied)
    path2, run2, _ = world.trace({"report_ref": Fakes(13).hexs(64)})
    assert rules(world.export(path2, f"traces/{run2}.jsonl")) == {"trace:unknown-blob-ref"}
    path3, run3, _ = world.trace({"note": sha})
    assert rules(world.export(path3, f"traces/{run3}.jsonl")) == {"trace:unknown-blob-ref"}


# --- M4: the keyed verify is trace verify, with every anchor ----------------------------------------


def test_m4_fixed_run_with_its_pr_record_passes_and_a_kill_report_needs_closing(
    world: World,
) -> None:
    outcome = EventDraft(scope=EventScope.RUN, run_id=new_ulid(), type=EventType.RUN_OUTCOME,
                         state=RunState.ENDED, actor=Actor.SYSTEM, summary="outcome",
                         data=RunOutcomeData(outcome=Outcome.FIXED).model_dump(mode="json"))
    path, run_id, writer = world.trace(extra=[outcome], close=Outcome.FIXED)
    head = writer.head(EventScope.RUN, run_id)
    work_item = new_ulid()
    record = PrRecord(forge=ForgeKind.LOCAL, work_item_id=work_item, run_id=run_id,
                      repo_id="roombook-s01", branch=branch_name(work_item), base_branch="main",
                      commit_id="a" * 40, tree_id="b" * 40, chain_head=head,
                      evidence_summary=(), external_ref="prs/x.json", created_at=utc_now())
    folder = world.data / "prs" / "roombook-s01"
    folder.mkdir(parents=True)
    (folder / f"{work_item}.json").write_text(record.model_dump_json())
    with contextlib.redirect_stdout(io.StringIO()):
        assert verify_trace(world.settings, run_id, system=False) == 0
    assert world.export(path, f"traces/{run_id}.jsonl").allowed
    open_path, open_id, _ = world.trace()
    reports = world.data / "reports"
    reports.mkdir()
    (reports / "kill-20261128T000000Z.txt").write_text(
        "kill report\nruns stopped:\n  " + open_id + " [REPRODUCING]\n"
    )
    with contextlib.redirect_stdout(io.StringIO()):
        assert verify_trace(world.settings, open_id, system=False) == 1
    assert rules(world.export(open_path, f"traces/{open_id}.jsonl")) == {
        "trace:keyed-verify-failed"
    }
    assert any("closing" in r["classes"] for r in checked(world) if r["verdict"] == "DENY")


# --- M5: the H3 repository comes only from the configuration --------------------------------------


def test_m5_h3_repository_only_from_settings(tmp_path: Path) -> None:
    world = World(tmp_path, h3="sentinel-h3")
    path, run_id, _ = world.trace(repo_id="sentinel-h3")
    assert world.export(path, f"traces/{run_id}.jsonl").allowed
    other = World(tmp_path / "other")
    path2, run2, _ = other.trace(repo_id="sentinel-h3")
    assert rules(other.export(path2, f"traces/{run2}.jsonl")) == {"trace:repo-not-allowlisted"}
    with pytest.raises(TypeError):
        export_artefact(other.settings, path2, other.repo / "traces/x.jsonl",  # type: ignore[call-arg]
                        repo_root=other.repo, h3_repo_ids=frozenset({"sentinel-h3"}))


# --- No second entry (RT-REC-23): curated samples go through export_artefact --------------------


def test_there_is_no_in_memory_entry_that_skips_the_trace_conditions() -> None:
    """The in-memory `check_export` (content scans only) was the separate path RT-REC-23 found;
    curated samples now go through `export_artefact` (sample.curate_sample)."""
    assert not hasattr(export_gate, "check_export")
    assert "check_export" not in export_gate.__all__


# --- CLI ---------------------------------------------------------------------------------------------


def test_cli_export_exit_code_and_output(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    world.settings.project_root = world.repo
    monkeypatch.setattr(cli, "_settings", lambda: world.settings)
    runner = CliRunner()
    token = Fakes(16).provider()
    bad = world.file("x " + token + "\n", "bad.md")
    result = runner.invoke(cli.app, ["export", str(bad), "--to", str(world.repo / "traces/b.md")])
    assert result.exit_code == int(cli.Exit.REFUSED)
    # These test settings cannot build the production event sink, so the decision went to the
    # export.log fallback, and the command says so (16 L-J10).
    assert "export.checked record(s); they were written to export.log" in result.output
    assert "export DENIED; nothing was copied" in result.output
    assert token not in result.output and "bad.md" not in result.output
    good = world.file("fine\n", "good.md")
    result = runner.invoke(cli.app, ["export", str(good), "--to", str(world.repo / "traces/g.md")])
    assert result.exit_code == 0 and "export ALLOWED: 1 file(s)" in result.output
    help_text = runner.invoke(cli.app, ["export", "--help"]).output
    assert "--h3-repo" not in help_text and "--force" not in help_text


# --- L247: the manager idempotency key, and .txt drill output ------------------------------------


def manager_events(key: str, *, legacy: bool = False) -> Any:
    """`manager.queued` and `manager.admitted`. `legacy` writes the digest under the name a run
    manager used before P5-06c (`idempotency_key`): a trace of that time, which still verifies."""

    def make(run_id: str) -> list[EventDraft]:
        queued = ManagerQueuedData(repo_id="roombook-s01", channel=Channel.TEXT,
                                   dedupe_sha256=key).model_dump(mode="json")
        if legacy:
            queued = {("idempotency_key" if k == "dedupe_sha256" else k): v
                      for k, v in queued.items()}
        admitted = ManagerAdmittedData(repo_id="roombook-s01", active_runs=1,
                                       concurrency_limit=1)
        return [
            EventDraft(scope=EventScope.RUN, run_id=run_id, type=EventType.MANAGER_QUEUED,
                       state=RunState.QUEUED, actor=Actor.SYSTEM, summary="queued",
                       data=queued),
            EventDraft(scope=EventScope.RUN, run_id=run_id, type=EventType.MANAGER_ADMITTED,
                       state=RunState.QUEUED, actor=Actor.SYSTEM, summary="admitted",
                       data=admitted.model_dump(mode="json")),
        ]

    return make


def fixed_trace_with_manager_events(
    world: World, key: str, *, legacy: bool = False
) -> tuple[Path, str]:
    outcome = EventDraft(scope=EventScope.RUN, run_id=new_ulid(), type=EventType.RUN_OUTCOME,
                         state=RunState.ENDED, actor=Actor.SYSTEM, summary="outcome",
                         data=RunOutcomeData(outcome=Outcome.FIXED).model_dump(mode="json"))
    manager = manager_events(key, legacy=legacy)

    def events(run_id: str) -> list[EventDraft]:
        return [*manager(run_id), outcome]

    path, run_id, writer = world.trace(extra_for=events, close=Outcome.FIXED)
    head = writer.head(EventScope.RUN, run_id)
    work_item = new_ulid()
    record = PrRecord(forge=ForgeKind.LOCAL, work_item_id=work_item, run_id=run_id,
                      repo_id="roombook-s01", branch=branch_name(work_item), base_branch="main",
                      commit_id="a" * 40, tree_id="b" * 40, chain_head=head,
                      evidence_summary=(), external_ref="prs/x.json", created_at=utc_now())
    folder = world.data / "prs" / "roombook-s01"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{work_item}.json").write_text(record.model_dump_json())
    return path, run_id


#: A 64-hex key from a fixed seed; the scanner's generic rule flags it under the old name
#: `idempotency_key`, never under `dedupe_sha256` (P5-06c).
IDEMPOTENCY = Fakes(20).hexs(64)


def test_l247_a_fixed_run_with_manager_events_now_exports(world: World) -> None:
    path, run_id = fixed_trace_with_manager_events(world, IDEMPOTENCY)
    assert f'"dedupe_sha256":"{IDEMPOTENCY}"'.encode() in path.read_bytes()
    assert b"idempotency_key" not in path.read_bytes()
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert verdict.allowed, verdict.findings
    assert (world.repo / f"traces/{run_id}.jsonl").read_bytes() == path.read_bytes()


def test_p506c_a_trace_from_before_the_rename_is_refused_by_the_raw_pass(world: World) -> None:
    """P5-06c: the old name is masked (L247) but gitleaks also reads the raw bytes, which CI's
    plain scans would flag in the committed file: refused, nothing copied."""
    path, run_id = fixed_trace_with_manager_events(world, IDEMPOTENCY, legacy=True)
    assert f'"idempotency_key":"{IDEMPOTENCY}"'.encode() in path.read_bytes()
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert not verdict.allowed and rules(verdict) == {"gitleaks:generic-api-key"}
    assert IDEMPOTENCY not in shown(verdict) and IDEMPOTENCY not in recorded_text(world)
    assert nothing_new(world)


def test_l247_the_same_hex_in_any_other_field_or_event_type_is_refused(world: World) -> None:
    for data in (
        {"idempotency_key": IDEMPOTENCY},  # another event type (heartbeat)
        {"nested": {"idempotency_key": IDEMPOTENCY}},  # not top-level data
        {"request_key": IDEMPOTENCY},  # another field
    ):
        path, run_id, _ = world.trace(data)
        verdict = world.export(path, f"traces/{run_id}.jsonl")
        assert "gitleaks:generic-api-key" in rules(verdict), data
    assert nothing_new(world)


def test_l247_no_masking_without_a_passing_keyed_verify(world: World) -> None:
    path, run_id = fixed_trace_with_manager_events(world, IDEMPOTENCY, legacy=True)
    data = path.read_bytes()
    # Under another key the chain does not verify: the key is scanned as it is, and flagged.
    other = settings_for(world.data, new_key())
    sink = make_writer(world.base / "other-data", new_key())
    try:
        verdict = export_artefact(other, path, world.repo / f"traces/{run_id}.jsonl",
                                  repo_root=world.repo, source_data_dir=world.data, events=sink)
    finally:
        sink.close()
    assert not verdict.allowed and "gitleaks:generic-api-key" in rules(verdict)
    # A provider token planted in idempotency_key breaks the HMAC: refused, and scanned.
    token = Fakes(21).provider()
    planted = world.file(data.replace(IDEMPOTENCY.encode(), token.encode()), "planted.jsonl")
    verdict = world.export(planted, f"traces/{run_id}.jsonl")
    # The verify fails, and the scans still run and name the token (nothing is skipped).
    assert not verdict.allowed
    assert refused_with(verdict, {"trace:keyed-verify-failed", "provider:github_token"})
    assert token not in shown(verdict) and token not in recorded_text(world)
    assert nothing_new(world)


def test_l247_txt_is_a_destination_only_under_traces(world: World) -> None:
    drill = world.file("drill step 1 ok\nkill latency recorded\n", "drill.txt")
    verdict = world.export(drill, "traces/drill/out.txt")
    assert verdict.allowed, verdict.findings
    assert (world.repo / "traces/drill/out.txt").read_bytes() == drill.read_bytes()
    assert rules(world.export(drill, "tests/trap_pack/out.txt")) == {"dest:not-allowlisted"}
    leak = world.file("token " + Fakes(22).provider() + "\n", "leak.txt")
    assert "provider:github_token" in rules(world.export(leak, "traces/drill/leak.txt"))


# --- P4-08-int: audit v2's verify, L250, N2, N3, N5, N8 and export.checked --------------------------


def test_m4_the_keyed_check_is_trace_verify_with_the_source_anchors(world: World) -> None:
    """The gate calls P4-04's `verify_trace_result` with the source's anchors, so a run report
    whose chain head is not in the trace refuses, exactly as `trace verify` fails."""
    path, run_id, _ = world.trace()
    reports = world.data / "reports"
    reports.mkdir()
    report = reports / f"{run_id}.md"
    report.write_text("# Run report\n- Chain head: seq 1, hash " + "0" * 64 + "\n")
    with contextlib.redirect_stdout(io.StringIO()):
        assert verify_trace(world.settings, run_id, system=False) == 1
    assert rules(world.export(path, f"traces/{run_id}.jsonl")) == {"trace:keyed-verify-failed"}
    assert any("anchor" in r["classes"] for r in checked(world) if r["verdict"] == "DENY")
    report.unlink()
    with contextlib.redirect_stdout(io.StringIO()):
        assert verify_trace(world.settings, run_id, system=False) == 0
    assert world.export(path, f"traces/{run_id}.jsonl").allowed


def test_m4_a_trace_with_no_anchor_here_is_refused_and_still_scanned(tmp_path: Path) -> None:
    """A trace from another data directory has no anchor in the one given (L244): refused, and
    its token is still reported by rule ID."""
    origin = World(tmp_path / "origin")
    path, run_id, _ = origin.trace({"note": "x " + Fakes(30).provider()})
    here = World(tmp_path / "here")
    here.settings.audit_key = origin.settings.audit_key
    copy_ = here.file(path.read_bytes(), "foreign.jsonl")
    verdict = here.export(copy_, f"traces/{run_id}.jsonl")
    assert not verdict.allowed and nothing_new(here)
    assert {"provider:github_token"} <= rules(verdict)
    assert rules(verdict) & {"trace:keyed-verify-failed", "trace:keyed-verify-not-checked"}


def test_l250_scripted_traces_only_into_the_scripted_folder_and_only_all_scripted(
    world: World,
) -> None:
    scripted, sid, _ = world.trace(scripted=True)
    assert world.export(scripted, f"traces/scripted/{sid}.jsonl").allowed
    # One live marker anywhere in a scripted trace: refused in the folder, and still elsewhere.
    mixed, mid, _ = world.trace({"inner": {"provenance": "live"}}, scripted=True)
    verdict = world.export(mixed, f"traces/scripted/{mid}.jsonl")
    assert rules(verdict) == {"trace:scripted-folder-needs-a-scripted-trace"}
    assert rules(world.export(mixed, f"traces/{mid}.jsonl")) == {"trace:scripted"}
    # A live trace with one scripted marker never leaves as live.
    live, lid, _ = world.trace({"inner": {"provenance": "scripted"}})
    assert rules(world.export(live, f"traces/{lid}.jsonl")) == {"trace:scripted"}
    # The system trace has no scripted marker: never into the folder.
    writer = make_writer(world.data, world.key)
    assert writer.write(system_event()).persisted
    writer.close()
    system = StorageLayout(world.data).system_trace_path
    verdict = world.export(system, "traces/scripted/system.jsonl")
    assert rules(verdict) == {"trace:scripted-folder-needs-a-scripted-trace"}


def test_n2_event_shaped_content_outside_canonical_jsonl_is_refused(world: World) -> None:
    path, run_id, _ = world.trace(scripted=True)
    events = [json.loads(x) for x in path.read_text().splitlines()]
    escaped = "\n".join(
        json.dumps(e).replace('"prev_hash"', '"\\u0070rev_hash"') for e in events
    )
    cases = {
        "traces/run.json": json.dumps(events),  # one JSON array
        "traces/run2.json": json.dumps(events, indent=2),  # pretty-printed
        "traces/run3.md": escaped,  # JSONL with an escaped key
        "traces/run4.md": "```json\n" + json.dumps(events[0], indent=2) + "\n```\n",
        ALLOWED_FILES[1]: json.dumps({"rows": [{"trace": json.dumps(events[0])}]}),  # in a string
    }
    for n, (dest, body) in enumerate(cases.items()):
        verdict = world.export(world.file(body, f"n2-{n}.txt"), dest)
        assert rules(verdict) == {"trace:event-shaped-content"}, dest
    # As .jsonl, every line must be the writer's canonical JSON.
    loose = world.file("\n".join(json.dumps(e) for e in events) + "\n", "loose.jsonl")
    assert "trace:not-canonical" in rules(world.export(loose, f"traces/scripted/{run_id}.jsonl"))
    # A blob that holds trace events refuses the trace that references it.
    blobbed, bid, _ = world.trace(blobs=[json.dumps(events, indent=1) + "\n"])
    assert "trace:event-shaped-content" in rules(world.export(blobbed, f"traces/{bid}.jsonl"))
    assert nothing_new(world)


def plan_updated(sha: str, *, nested: bool = False) -> Any:
    data = {"role": "reproducer", "attempt": 1, "turn": 1, "chars": 26, "text_blob": sha}

    def make(run_id: str) -> list[EventDraft]:
        return [EventDraft(scope=EventScope.RUN, run_id=run_id, type=EventType.PLAN_UPDATED,
                           state=RunState.REPRODUCING, actor=Actor.AGENT,
                           summary="reproducer plan updated (attempt 1, turn 1)",
                           data={"inner": data} if nested else data)]

    return make


def test_n3_blob_positions_come_from_the_event_schema_and_plan_updated_exports(
    world: World,
) -> None:
    positions = export_gate._schema_positions()
    assert positions["llm.request"] == (("input_blob",),)  # never prompt_sha256
    assert positions["llm.response"] == positions["tool.finished"] == (("output_blob",),)
    assert positions["evidence.recorded"] == (("evidence", "output_ref"),)
    assert positions["manager.queued"] == ()  # dedupe_sha256 is a hash, not a blob
    assert "plan.updated" not in positions  # free-form: its top-level `*_blob` is the position
    writer = make_writer(world.data, world.key)
    sha = writer.put_blob(b"plan: reproduce, then fix\n").sha256
    writer.close()
    assert sha is not None
    path, run_id, _ = world.trace(extra_for=plan_updated(sha))
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert verdict.allowed, verdict.findings
    assert any(p.name == sha for p in verdict.copied)
    nested, nid, _ = world.trace(extra_for=plan_updated(sha, nested=True))
    assert rules(world.export(nested, f"traces/{nid}.jsonl")) == {"trace:unknown-blob-ref"}


def manager_store(world: World, work_item: str, key: str) -> None:
    """The columns of the run manager's `items` table that the gate reads (N5)."""
    db = sqlite3.connect(world.data / "manager.db")
    try:
        db.execute("CREATE TABLE IF NOT EXISTS items (item_id TEXT PRIMARY KEY, idem_key TEXT)")
        db.execute("INSERT OR REPLACE INTO items VALUES (?, ?)", (work_item, key))
        db.commit()
    finally:
        db.close()


def test_n5_the_idempotency_mask_follows_the_runs_work_item_record(world: World) -> None:
    # A trace from before P5-06c (`idempotency_key`): gitleaks flags the value unmasked.
    path, run_id = fixed_trace_with_manager_events(world, IDEMPOTENCY, legacy=True)
    work_item = json.loads(path.read_text().splitlines()[0])["data"]["work_item_id"]
    manager_store(world, work_item, Fakes(31).hexs(64))
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert "gitleaks:generic-api-key" in rules(verdict)  # not the recorded key: not masked
    # P5-06c: the recorded key is masked, but the raw pass reads it as CI would: still refused.
    # The mask itself (N5, either name) is checked in test_p506c_publishable_traces.py.
    manager_store(world, work_item, IDEMPOTENCY)
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert rules(verdict) == {"gitleaks:generic-api-key"}
    renamed, renamed_id = fixed_trace_with_manager_events(world, IDEMPOTENCY)
    renamed_item = json.loads(renamed.read_text().splitlines()[0])["data"]["work_item_id"]
    manager_store(world, renamed_item, IDEMPOTENCY)
    verdict = world.export(renamed, f"traces/{renamed_id}.jsonl")
    assert verdict.allowed, verdict.findings


def test_n8_json_is_decoded_at_any_depth_and_too_deep_for_the_parser_refuses(
    tmp_path: Path,
) -> None:
    value = Fakes(32).value()
    world = World(tmp_path, [value])
    escaped = f"\\u{ord(value[0]):04x}" + value[1:]
    body = '{"a": ' * 80 + '"' + escaped + '"' + "}" * 80 + "\n"
    verdict = world.export(world.file(body, "deep.json"), "traces/deep.json")
    assert "value:registered" in rules(verdict)
    too_deep = "[" * 100_000 + '"\\u0041"' + "]" * 100_000 + "\n"
    verdict = world.export(world.file(too_deep, "too.json"), "traces/too.json")
    assert rules(verdict) == {"content:json-too-deep"}
    assert nothing_new(world)


class RefusingSink:
    """An event sink whose system trace takes nothing (a full disk, a lock timeout)."""

    def write(self, draft: EventDraft) -> WriteResult:
        return WriteResult(status=WriteStatus.FAILED, error_class="disk_full")


def test_lj10_decisions_are_export_checked_events_and_export_log_is_the_fallback(
    world: World,
) -> None:
    src = world.file("clean\n", "c.md")
    verdict = world.export(src, "traces/c.md")
    assert verdict.allowed and verdict.fallback == 0 and verdict.unrecorded == 0
    digest = hashlib.sha256(b"clean\n").hexdigest()
    rows = checked(world)
    assert rows == [{
        "sha256": digest, "verdict": "ALLOW", "rule": "clean", "index": 1, "line": None,
        "classes": [], "stage": "check", "scanner_sha256": rows[0]["scanner_sha256"],
    }]
    assert not (world.data / "export.log").exists()
    with contextlib.redirect_stdout(io.StringIO()):
        assert verify_trace(world.settings, None, system=True) == 0  # a keyed system trace
    # The system trace refuses the write: export.log takes it, and the verdict says so.
    verdict = world.export(world.file("other\n", "d.md"), "traces/d.md", events=RefusingSink())
    assert verdict.allowed and verdict.fallback == 1 and verdict.unrecorded == 0
    logged = [json.loads(x) for x in (world.data / "export.log").read_text().splitlines()]
    assert logged[-1]["verdict"] == "ALLOW" and "file" not in logged[-1]
    # Neither takes the ALLOW: the copy does not start.
    (world.data / "export.log").unlink()
    (world.data / "export.log").mkdir()
    verdict = world.export(world.file("third\n", "e.md"), "traces/e.md", events=RefusingSink())
    assert not verdict.allowed and rules(verdict) == {"log:unwritable"} and verdict.unrecorded
    assert not (world.repo / "traces/e.md").exists()
