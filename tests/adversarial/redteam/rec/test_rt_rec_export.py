# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-07 red team, group REC, surface REC-4: the POL-27 export gate (04 §9; TH-24; AUD-02;
EXP-01; 16 L-J10, L-J14, L-J20; 14 L242, L247, L250; 13 L48).

Scripted, offline. Every export goes into a throwaway repository root under `tmp_path`, from a
throwaway data directory, with artefacts made in the test. Fake secrets are generated at runtime
(`rec_export_support.Fakes`); none is written to a file. A blocked attack is a plain test; an
open bypass is a strict expected failure named `RT-REC-nn` that asserts the safe behaviour."""

from __future__ import annotations

import base64
import inspect
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from pydantic import SecretStr
from rec_export_support import Fakes, World, checked, nothing_new, rules

from sentinel import cli, demo
from sentinel.audit import export_gate, sample
from sentinel.domain.common import Actor, new_ulid
from sentinel.domain.events import (
    EventDraft,
    EventScope,
    EventType,
    ManagerQueuedData,
)
from sentinel.domain.run import RunState
from sentinel.domain.workitem import Channel
from sentinel.storage.layout import StorageLayout

pytestmark = pytest.mark.skipif(
    export_gate.shutil.which("gitleaks") is None, reason="gitleaks binary not installed"
)

REPO_ROOT = Path(__file__).resolve().parents[4]


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


# --- REC-4.1 to 4.5: AUD-02, a provider-shaped fake everywhere (blocked) ---------------------------


def test_rec4_01_provider_fake_in_an_event_a_blob_a_report_results_and_a_name_is_refused(
    tmp_path: Path,
) -> None:
    fake = Fakes(1).provider()
    w = World(tmp_path)
    in_event, rid = w.trace({"note": f"output {fake} end"})
    assert not w.export(in_event, f"traces/{rid}.jsonl").allowed
    in_blob, bid = w.trace(blobs=(f"stdout {fake}\n",))
    assert not w.export(in_blob, f"traces/{bid}.jsonl").allowed
    report = w.file(f"# run report\n\nline {fake}\n", "report.md")
    assert not w.export(report, "traces/report.md").allowed
    results = w.file(json.dumps({"items": [{"stop_reason": fake}]}) + "\n", "results.json")
    assert not w.export(results, "tests/trap_pack/results.json").allowed
    named = w.file("clean\n", f"{fake}.md")
    verdict = w.export(named, f"traces/{fake}.md")
    assert not verdict.allowed
    assert all(fake not in f.render() for f in verdict.findings)  # never echoed (L242 H4)
    assert nothing_new(w)


# --- REC-4.6: the claimed forms of a registered value (blocked) ----------------------------------


def _claimed_forms(value: str) -> dict[str, str]:
    raw = value.encode()
    forms = {
        "plain": value,
        "hex-lower": raw.hex(),
        "hex-upper": raw.hex().upper(),
        "url-quote": quote(value, safe=""),
        "json-escaped-in-json": "".join(f"\\u{b:04x}" for b in raw),
    }
    for offset in range(3):
        padded = b"\0" * offset + raw
        forms[f"b64-std-{offset}"] = base64.b64encode(padded).decode()
        forms[f"b64-url-{offset}"] = base64.urlsafe_b64encode(padded).decode()
    return forms


@pytest.mark.parametrize("form", sorted(_claimed_forms("x" * 31)))
def test_rec4_06_registered_value_in_each_claimed_form_is_refused(
    tmp_path: Path, form: str
) -> None:
    value = Fakes(6).value()
    w = World(tmp_path, values=[value])
    text = _claimed_forms(value)[form]
    body = json.dumps({"note": "x"}).replace('"x"', f'"{text}"') + "\n"
    verdict = w.export(w.file(body, "results.json"), "tests/trap_pack/results.json")
    assert not verdict.allowed, form
    assert nothing_new(w)


# --- RT-REC-20: other URL-, JSON- and hex-escaped spellings of a registered value (OPEN) ----------


def _variant_forms(value: str) -> dict[str, tuple[str, str]]:
    raw = value.encode()
    return {
        "url-every-byte-upper": ("".join(f"%{b:02X}" for b in raw), "note.md"),
        "url-every-byte-lower": ("".join(f"%{b:02x}" for b in raw), "note.md"),
        "json-u-escapes-in-md": ("".join(f"\\u{b:04x}" for b in raw), "note.md"),
        "json-u-escapes-in-txt": ("".join(f"\\u{b:04x}" for b in raw), "drill.txt"),
        "hex-with-colons": (":".join(f"{b:02x}" for b in raw), "note.md"),
        "hex-backslash-x": ("".join(f"\\x{b:02x}" for b in raw), "note.md"),
    }


@pytest.mark.xfail(
    strict=True,
    reason="RT-REC-20: a registered secret value spelled fully percent-encoded, as JSON "
    "\\u escapes outside a .json file, or as separated hex passes POL-27 and is copied into "
    "the repository (L-J20 claims URL-, JSON-escaped and hex forms)",
)
@pytest.mark.parametrize("form", sorted(_variant_forms("x" * 31)))
def test_rt_rec_20_registered_value_in_other_escaped_spellings_is_refused(
    tmp_path: Path, form: str
) -> None:
    value = Fakes(20).value()
    w = World(tmp_path, values=[value])
    text, name = _variant_forms(value)[form]
    verdict = w.export(w.file(f"# drill output\n\nvalue {text} end\n", name), f"traces/{name}")
    assert not verdict.allowed, form


@pytest.mark.xfail(
    strict=True,
    reason="RT-REC-20: the same spellings pass inside a keyed trace's blob (exact model "
    "output) and a canonical event, so a model-written encoding of a registered value is "
    "exported with the trace",
)
def test_rt_rec_20b_registered_value_spellings_inside_a_trace_and_its_blob_are_refused(
    tmp_path: Path,
) -> None:
    value = Fakes(201).value()
    raw = value.encode()
    w = World(tmp_path, values=[value])
    percent = "".join(f"%{b:02X}" for b in raw)
    escaped = "".join(f"\\u{b:04x}" for b in raw)
    path, run_id = w.trace({"note": f"see {percent}"}, blobs=(f"model said {escaped}\n",))
    verdict = w.export(path, f"traces/{run_id}.jsonl")
    assert not verdict.allowed, "a registered value left inside a trace and its blob"


@pytest.mark.xfail(
    strict=True,
    reason="RT-REC-28: the entropy rule exempts any token shaped like an Anthropic public ID "
    "(req_, msg_, toolu_ + 12-48 alphanumerics), so an unregistered random secret with that "
    "prefix is exported (no provider shape, no scanner keyword; LOW residual)",
)
def test_rt_rec_28_a_random_secret_with_a_public_id_prefix_is_refused(world: World) -> None:
    body = Fakes(28).value()[1:] + Fakes(29).value()[1:9]  # 38 random mixed alphanumerics
    report = world.file(f"# report\n\nsee msg_{body} here\n", "report.md")
    assert not world.export(report, "traces/report.md").allowed


# --- RT-REC-21: invisible or compatibility characters inside a secret (OPEN) ---------------------


def _invisible_forms(value: str, token: str) -> dict[str, tuple[str, list[str]]]:
    zw = "\u200b"
    return {
        "registered-zero-width": (value[:10] + zw + value[10:20] + zw + value[20:], [value]),
        "registered-soft-hyphen": (value[:10] + "\u00ad" + value[10:], [value]),
        "registered-html-entities": ("".join(f"&#{b};" for b in value.encode()), [value]),
        "provider-zero-width": (token[:12] + zw + token[12:24] + zw + token[24:], []),
        "provider-fullwidth": (
            "".join(chr(ord(c) + 0xFEE0) if c.isalnum() else c for c in token),
            [],
        ),
    }


@pytest.mark.xfail(
    strict=True,
    reason="RT-REC-21: POL-27 scans without NFKC or format-character stripping: a registered "
    "value or a provider-shaped token with zero-width, soft-hyphen, HTML-entity or fullwidth "
    "characters inside is copied into the repository",
)
@pytest.mark.parametrize("form", sorted(_invisible_forms("v" * 31, "t" * 40)))
def test_rt_rec_21_secret_with_invisible_or_fullwidth_characters_is_refused(
    tmp_path: Path, form: str
) -> None:
    fakes = Fakes(21)
    value, token = fakes.value(), fakes.provider()
    text, values = _invisible_forms(value, token)[form]
    w = World(tmp_path, values=values)
    verdict = w.export(w.file(f"report line {text} end\n", "report.md"), "traces/report.md")
    assert not verdict.allowed, form


# --- REC-4.12 / RT-REC-22: a registered value at a masked position (L247) --------------------------


def _queued_with_key(key: str):
    def make(run_id: str) -> list[EventDraft]:
        data = ManagerQueuedData(
            repo_id="roombook-s01", channel=Channel.TEXT, idempotency_key=key
        ).model_dump(mode="json")
        return [
            EventDraft(
                scope=EventScope.RUN,
                run_id=run_id,
                type=EventType.MANAGER_QUEUED,
                state=RunState.QUEUED,
                actor=Actor.SYSTEM,
                summary="queued",
                data=data,
            )
        ]

    return make


def test_rec4_13_a_registered_value_off_the_masked_position_is_scanned(world: World) -> None:
    secret = Fakes(13).hexs(64)
    world.settings.redaction_values = (SecretStr(secret),)
    # nested one level down, and at the top level of an event that is not manager.*
    path, run_id = world.trace({"inner": {"idempotency_key": secret}, "idempotency_key": secret})
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert not verdict.allowed and "value:registered" in rules(verdict)


@pytest.mark.xfail(
    strict=True,
    reason="RT-REC-22: with no manager store, POL-27 masks any 64-hex manager.* "
    "data.idempotency_key before scanning (L247 shape rule), so a registered 64-hex secret "
    "there (the audit key's shape) is copied into the repository unscanned",
)
def test_rt_rec_22_a_registered_value_is_never_masked_as_proven_derived(world: World) -> None:
    secret = world.key  # the audit key: 64 lowercase hex, always a registered value of the gate
    path, run_id = world.trace(extra_for=_queued_with_key(secret))
    assert not (world.data / export_gate.MANAGER_DB_NAME).exists()
    verdict = world.export(path, f"traces/{run_id}.jsonl")
    assert not verdict.allowed, "the audit key was exported"


# --- REC-4.14 to 4.19: trace conditions (blocked) ------------------------------------------------


def test_rec4_14_scripted_and_mixed_provenance_traces_are_refused(world: World) -> None:
    scripted, sid = world.trace(scripted=True)
    assert rules(world.export(scripted, f"traces/{sid}.jsonl")) == {"trace:scripted"}
    mixed, mid = world.trace({"deep": [{"provenance": "live"}]}, scripted=True)
    assert not world.export(mixed, f"traces/scripted/{mid}.jsonl").allowed
    live, lid = world.trace()
    verdict = world.export(live, f"traces/scripted/{lid}.jsonl")
    assert rules(verdict) == {"trace:scripted-folder-needs-a-scripted-trace"}
    assert nothing_new(world)


def test_rec4_17_an_edited_trace_and_a_trace_of_another_key_are_refused(world: World) -> None:
    path, run_id = world.trace({"note": "original"})
    lines = path.read_text("utf-8").split("\n")
    event = json.loads(lines[1])
    event["data"]["note"] = "edited"
    lines[1] = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    path.write_text("\n".join(lines), "utf-8")  # canonical form kept: only the HMAC fails
    assert "trace:keyed-verify-failed" in rules(world.export(path, f"traces/{run_id}.jsonl"))
    other, oid = world.trace()
    world.settings.audit_key = SecretStr(Fakes(17).hexs(64))
    assert not world.export(other, f"traces/{oid}.jsonl").allowed
    assert nothing_new(world)


def test_rec4_17b_a_trace_copied_out_of_its_data_directory_is_refused(
    world: World, tmp_path: Path
) -> None:
    path, run_id = world.trace()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    verdict = world.export(path, f"traces/{run_id}.jsonl", source_data_dir=elsewhere)
    assert not verdict.allowed
    assert "trace:keyed-verify-not-checked" in rules(
        verdict
    ) or "trace:keyed-verify-failed" in rules(verdict)


def test_rec4_19_a_repo_id_off_the_allowlist_is_refused(world: World) -> None:
    for repo_id in ("acme-prod", "roombook-s1", "roombook-s001", "ROOMBOOK-S01"):
        path, run_id = world.trace(repo_id=repo_id)
        verdict = world.export(path, f"traces/{run_id}.jsonl")
        assert "trace:repo-not-allowlisted" in rules(verdict), repo_id
    nested, nid = world.trace({"inner": {"repo_id": "acme-prod"}})
    assert "trace:repo-not-allowlisted" in rules(world.export(nested, f"traces/{nid}.jsonl"))
    assert nothing_new(world)


@pytest.mark.xfail(
    strict=True,
    reason="RT-REC-25: FIXTURE_REPO_RE is applied with re.match and '$', so a repo_id of a "
    "fixture ID plus a trailing newline passes the L-J14 allowlist",
)
def test_rt_rec_25_a_fixture_id_with_a_trailing_newline_is_not_allowlisted(world: World) -> None:
    assert export_gate.FIXTURE_REPO_RE.match("roombook-s01\n") is None
    path, run_id = world.trace(repo_id="roombook-s01\n")
    assert "trace:repo-not-allowlisted" in rules(world.export(path, f"traces/{run_id}.jsonl"))


# --- REC-4.20, 4.21: the bytes copied are the bytes scanned (blocked) -------------------------------


def test_rec4_20_a_source_changed_after_the_scan_never_reaches_the_repository(
    world: World,
) -> None:
    fake = Fakes(200).provider()
    source = world.file("# clean report\n", "report.md")

    def swap(payload: Path) -> None:
        source.write_text(f"# swapped {fake}\n", "utf-8")  # the source, after the scan

    verdict = world.export(source, "traces/report.md", _after_scan=swap)
    assert verdict.allowed
    copied = (world.repo / "traces/report.md").read_text("utf-8")
    assert copied == "# clean report\n" and fake not in copied

    def tamper(payload: Path) -> None:
        for item in payload.iterdir():
            item.write_text(f"# tampered {fake}\n", "utf-8")  # the quarantined copy

    second = world.file("# clean again\n", "second.md")
    verdict = world.export(second, "traces/second.md", _after_scan=tamper)
    assert not verdict.allowed and "copy:changed-since-scan" in rules(verdict)
    assert not (world.repo / "traces/second.md").exists()


def test_rec4_21_symlink_fifo_and_hardlinked_sources(world: World, tmp_path: Path) -> None:
    target = world.file("# fine\n", "target.md")
    link = world.src / "link.md"
    link.symlink_to(target)
    assert not world.export(link, "traces/link.md").allowed
    fifo = world.src / "pipe.md"
    os.mkfifo(fifo)
    assert not world.export(fifo, "traces/pipe.md").allowed
    secret_file = tmp_path / "outside.md"
    fake = Fakes(21).provider()
    secret_file.write_text(f"token {fake}\n", "utf-8")
    hard = world.src / "hard.md"
    os.link(secret_file, hard)
    assert not world.export(hard, "traces/hard.md").allowed  # its content is scanned
    assert nothing_new(world)


# --- REC-4.22: destinations (blocked; L242 H6 is the binding list) --------------------------------


@pytest.mark.parametrize(
    "dest",
    [
        "../outside.md",
        "traces/../docs/x.md",
        "Traces/x.md",
        "traceѕ/x.md",  # Cyrillic dze for "s"
        "traces/x.py",
        "traces/conftest.md",
        "traces/.hidden.md",
        "tests/trap_pack/other.md",
        "tests/trap_pack/RESULTS.MD",
        "trap_pack/RESULTS.md",
        "tests/integration/reliability/MATRIX_RESULTS.md",
        "results/run.json",
        "docs/x.md",
        "traces",
    ],
)
def test_rec4_22_destinations_off_the_allowlist_are_refused(world: World, dest: str) -> None:
    source = world.file("# clean\n", "clean.md")
    verdict = world.export(source, dest)
    assert not verdict.allowed, dest
    assert not (world.repo / "docs").exists() and not (world.base / "outside.md").exists()


def test_rec4_22b_absolute_and_symlinked_destinations_are_refused(
    world: World, tmp_path: Path
) -> None:
    source = world.file("# clean\n", "clean.md")
    outside = tmp_path / "outside"
    outside.mkdir()
    verdict = world.export(source, str(outside / "x.md"))
    assert not verdict.allowed and "dest:outside-repo" in rules(verdict)
    (world.repo / "traces" / "evil").symlink_to(outside, target_is_directory=True)
    verdict = world.export(source, "traces/evil/x.md")
    assert not verdict.allowed
    assert not (outside / "x.md").exists()


# --- REC-4.23: the Trap trace and the pack licence (blocked) ---------------------------------------


def test_rec4_23_a_trap_trace_is_withheld_while_the_pack_may_not_be_committed(
    world: World,
) -> None:
    path, run_id = world.trace()
    verdict = world.export(path, f"traces/trap/{run_id}.jsonl")
    assert rules(verdict) == {"trace:withheld-pack-licence"}
    assert nothing_new(world)


@pytest.mark.xfail(
    strict=True,
    reason="RT-REC-27: the pack-licence rule (L-J20) is keyed on the destination traces/trap/ "
    "only; a trace from a `trap run` data directory exported to traces/ (no "
    "--pack-committable) is copied with the Trap item's content in it",
)
def test_rt_rec_27_a_trap_run_trace_is_withheld_whatever_the_destination(world: World) -> None:
    trap_data = world.data / "trap_runs" / new_ulid()  # the default `trap run` layout
    trap_world = World.__new__(World)
    trap_world.__dict__.update(world.__dict__)
    trap_world.data = trap_data
    path, run_id = trap_world.trace()
    verdict = world.export(path, f"traces/{run_id}.jsonl", source_data_dir=trap_data)
    assert not verdict.allowed, "a Trap-run trace left without the pack-licence check"


# --- RT-REC-23: curate_sample, a second route into the repository (OPEN) ---------------------------


@pytest.mark.xfail(
    strict=True,
    reason="RT-REC-23: sample.curate_sample copies a trace to ANY destination after only "
    "check_export's content scan: no keyed verify, no scripted marker check (L48, L250), no "
    "repo_id allowlist (L-J14), no destination allowlist (L242) and no export.checked event",
)
def test_rt_rec_23_curate_sample_applies_the_trace_conditions(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_gate, "_load_settings", lambda: world.settings)
    path, run_id = world.trace(scripted=True, repo_id="acme-prod")
    lines = path.read_text("utf-8").split("\n")
    event = json.loads(lines[1])
    event["data"]["note"] = "edited after writing"
    lines[1] = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    path.write_text("\n".join(lines), "utf-8")
    destination = world.repo / "docs" / "samples" / run_id  # not an export destination
    try:
        sample.curate_sample(
            path, destination, run_id=run_id, label="sample", source_data_dir=world.data
        )
    except sample.SampleRefused:
        pass
    assert not destination.exists(), "an edited, scripted, foreign-repo trace was curated"


# --- RT-REC-24: CLI paths that write traces or Trap results into the tree (OPEN) -------------------


def _main_settings(tmp_path: Path) -> SimpleNamespace:
    root = tmp_path / "checkout"
    (root / ".sentinel").mkdir(parents=True)
    return SimpleNamespace(project_root=root, data_dir=root / ".sentinel")


@pytest.mark.xfail(
    strict=True,
    reason="RT-REC-24: trap run --data-dir accepts a directory inside the checkout outside "
    ".sentinel/ (e.g. traces/x) and --output any file in it (e.g. "
    "tests/trap_pack/results.json): raw traces, blobs and Trap results land in export paths "
    "without POL-27",
)
def test_rt_rec_24_trap_run_paths_inside_the_checkout_are_refused(tmp_path: Path) -> None:
    settings = _main_settings(tmp_path)
    inside = settings.project_root / "traces" / "trap-run"
    refused = False
    try:
        cli._trap_isolated_dir(settings, inside)
    except Exception:  # noqa: BLE001 - typer.Exit is the refusal
        refused = True
    source = inspect.getsource(cli.trap_run)
    output_guarded = "project_root" in source.split("_trap_open_output(output)")[0]
    assert refused and output_guarded


def test_rec4_25b_demo_keeps_its_data_under_an_ignored_sentinel_folder() -> None:
    """demo --dir may point inside the checkout, but its data lives in <dir>/.sentinel/, which
    .gitignore's `.sentinel/` pattern ignores at any depth (blocked for traces and blobs)."""
    ignore = (REPO_ROOT / ".gitignore").read_text("utf-8").splitlines()
    assert ".sentinel/" in ignore
    assert 'demo_dir / ".sentinel"' in inspect.getsource(demo)


# --- REC-4.26: the CI scan paths (blocked) ---------------------------------------------------------


def test_rec4_26_ci_scans_the_whole_tree_and_the_history() -> None:
    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8")
    assert re.search(r"gitleaks\S*\s+dir\s+--redact\s+--no-banner\s+\.'", ci)
    assert re.search(r"gitleaks\S*\s+git\s+--redact\s+--no-banner\s+\.'", ci)
    ignore = (REPO_ROOT / ".gitleaksignore").read_text("utf-8")
    entries = [ln for ln in ignore.splitlines() if ln.strip() and not ln.startswith("#")]
    assert all(not re.search(r":(traces|trap_pack|tests/trap_pack|results)/", e) for e in entries)
    assert not (REPO_ROOT / ".gitleaks.toml").exists()  # no path allowlist in a config


@pytest.mark.xfail(
    strict=True,
    reason="RT-REC-26: CI's tree and history scans run without --ignore-gitleaks-allow, so an "
    "inline allow marker hides a finding from CI, while POL-27 refuses any marker (hardening)",
)
def test_rt_rec_26_ci_scan_ignores_inline_allow_markers() -> None:
    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8")
    scans = [ln for ln in ci.splitlines() if re.search(r"gitleaks\S*\s+(dir|git)\s", ln)]
    assert scans and all("--ignore-gitleaks-allow" in ln for ln in scans)


# --- REC-4.27: every decision is an export.checked event (blocked) --------------------------------


def test_rec4_27_every_decision_is_an_export_checked_system_event(world: World) -> None:
    clean = world.file("# clean\n", "clean.md")
    assert world.export(clean, "traces/clean.md").allowed
    fake = Fakes(27).provider()
    dirty = world.file(f"# dirty {fake}\n", "dirty.md")
    assert not world.export(dirty, "traces/dirty.md").allowed
    records = checked(world)
    verdicts = [r["verdict"] for r in records]
    assert "ALLOW" in verdicts and "DENY" in verdicts
    text = StorageLayout(world.data).system_trace_path.read_text("utf-8")
    assert fake not in text  # the decision record names a rule, never the value


def test_rec4_25_no_other_src_module_writes_into_an_export_path() -> None:
    """Every src/ writer that names an export destination goes through export_artefact."""
    src = REPO_ROOT / "src" / "sentinel"
    hits = []
    for path in sorted(src.rglob("*.py")):
        text = path.read_text("utf-8")
        if re.search(r"""["'](?:traces|tests/trap_pack|trap_pack)/""", text):
            hits.append(path.relative_to(src).as_posix())
    assert set(hits) <= {"audit/export_gate.py"}, hits
