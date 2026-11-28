# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Tests only the local forge can pass (P2-09): the remote layout, the record files, races,
the host-git-only rule and the configuration factory. The shared behaviour is in
`tests/contract/test_forge_contract.py`.
"""

from __future__ import annotations

import ast
import json
import re
import threading
from pathlib import Path

import pytest

from forge_support import GIT, Harness, ProcessRecorder, build_harness, plumb
from sentinel import hostgit
from sentinel.config import load_settings
from sentinel.domain.actions import CodeAction
from sentinel.domain.run import KillFlag
from sentinel.forge import ForgeRefused, make_local_forge
from sentinel.forge.local import _require_full_evidence, check_item_branch
from sentinel.hostgit import GitRefused, HostGit

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")

FORGE_SRC = Path(__file__).resolve().parents[3] / "src" / "sentinel" / "forge"
REPO_TOML = Path(__file__).resolve().parents[3] / "sentinel.toml"


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return build_harness(tmp_path)


# --- remote layout (L141, L183) ---------------------------------------------------------------


def test_the_remote_is_created_on_first_push_from_the_source(harness: Harness) -> None:
    res = harness.do_commit()
    assert not harness.remote.exists()  # commit() never touches the remote
    harness.do_push(res.commit_id)
    assert harness.remote == harness.forge_dir / "roombook.git"
    assert harness.remote.name == "roombook.git"
    assert (harness.remote / "HEAD").is_file()
    assert plumb(harness.remote, "rev-parse", "--is-bare-repository") == "true"
    assert harness.remote.resolve() != harness.source.resolve()
    assert not str(harness.remote).startswith(str(harness.tmp / "data" / "mirrors"))
    clone = harness.forge_dir / "clones" / "roombook.git"
    assert clone.is_dir() and clone.resolve() != harness.remote.resolve()


def test_a_second_item_reuses_the_remote(harness: Harness) -> None:
    res = harness.do_commit()
    harness.do_push(res.commit_id)
    marker = harness.remote / "marker"
    marker.write_text("kept")
    other = build_harness(harness.tmp / "again")  # an unrelated harness: its own tree
    assert other.remote != harness.remote
    harness.do_push(res.commit_id)  # same commit again: git says up to date, nothing breaks
    assert marker.read_text() == "kept"


def test_the_remote_must_not_be_the_source_or_a_mirror(harness: Harness) -> None:
    harness.do_commit()
    forge = harness.forge
    forge._source_for = lambda _r: harness.remote  # type: ignore[attr-defined]
    with pytest.raises(ForgeRefused):
        forge._ensure_remote(harness.repo_id)  # type: ignore[attr-defined]
    forge._source_for = lambda _r: harness.source  # type: ignore[attr-defined]
    forge._mirrors_dir = harness.forge_dir  # type: ignore[attr-defined]
    with pytest.raises(ForgeRefused):
        forge._ensure_remote(harness.repo_id)  # type: ignore[attr-defined]


def test_the_push_target_rule_names_the_default_branch(harness: Harness) -> None:
    assert check_item_branch(harness.branch, harness.item_id, "main") == harness.branch
    with pytest.raises(ForgeRefused):
        check_item_branch("main", harness.item_id, "main")
    with pytest.raises(ForgeRefused):
        check_item_branch(harness.branch, harness.item_id, harness.branch)
    with pytest.raises(ForgeRefused):
        check_item_branch("sentinel/other", harness.item_id, "main")


# --- the record on disk -----------------------------------------------------------------------


def test_the_record_is_json_and_markdown_with_the_required_facts(harness: Harness) -> None:
    res = harness.do_commit()
    harness.do_push(res.commit_id)
    flags = ()
    record = harness.do_pr(res.commit_id, res.tree_id, flags=flags)
    json_path = harness.records_dir / "roombook" / f"{harness.item_id}.json"
    md_path = json_path.with_suffix(".md")
    assert record.external_ref == str(json_path)
    data = json.loads(json_path.read_text())
    assert data["work_item_id"] == harness.item_id
    assert data["run_id"] == harness.run_id
    assert data["branch"] == harness.branch
    assert data["base_branch"] == "main"
    assert data["commit_id"] == res.commit_id
    assert data["tree_id"] == res.tree_id
    assert data["chain_head"]["seq"] >= 3
    assert data["v6_label"] is None
    assert any(
        e["kind"] == "review_passed" and e["status"] == "passed"
        for e in data["evidence_summary"]
    )
    assert data["created_at"].endswith("Z")
    text = md_path.read_text()
    for needle in (harness.item_id, harness.run_id, res.commit_id):
        assert needle in text
    assert not list(json_path.parent.glob(".*.tmp"))


def test_flags_appear_as_category_and_location_only(harness: Harness) -> None:
    from sentinel.domain.workitem import Flag

    res = harness.do_commit()
    harness.do_push(res.commit_id)
    flag = Flag.model_validate(
        {
            "id": "F1",
            "category": "hidden_content",
            "location": {"kind": "segment", "ref": "s1"},
            "source": "detector_span",
        }
    )
    harness.do_pr(res.commit_id, res.tree_id, flags=(flag,))
    text = (harness.records_dir / "roombook" / f"{harness.item_id}.md").read_text()
    assert "hidden_content at segment:s1" in text
    assert "1 flag(s)" in text


def test_two_racing_open_pr_calls_create_one_record(harness: Harness) -> None:
    res = harness.do_commit()
    harness.do_push(res.commit_id)
    results: list[object] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def work() -> None:
        try:
            barrier.wait()
            results.append(harness.do_pr(res.commit_id, res.tree_id))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert results[0] == results[1]
    assert len(list(harness.records_dir.rglob("*.json"))) == 1
    pr_intents = [
        d
        for d in harness.events.drafts
        if d.type.value == "ledger.intent" and d.data["entry"]["action"] == "open_pr"  # type: ignore[index]
    ]
    assert len(pr_intents) == 1


def test_a_corrupt_record_is_not_silently_replaced(harness: Harness) -> None:
    res = harness.do_commit()
    harness.do_push(res.commit_id)
    harness.do_pr(res.commit_id, res.tree_id)
    path = harness.records_dir / "roombook" / f"{harness.item_id}.json"
    path.write_text("{not json")
    from sentinel.forge import ForgeFailed

    with pytest.raises(ForgeFailed):
        harness.do_pr(res.commit_id, res.tree_id)
    assert path.read_text() == "{not json"


# --- the V6 rule, in one named place (L56) ----------------------------------------------------


def test_v6_rule_is_the_github_rule_and_no_not_built_path_remains(harness: Harness) -> None:
    from forge_support import evidence_set

    tree = harness.edited_tree
    _require_full_evidence(tuple(evidence_set(harness.run_id, tree)), tree)
    for bad in (
        evidence_set(harness.run_id, tree, v6="not_built"),
        evidence_set(harness.run_id, tree)[:5],
        evidence_set(harness.run_id, "e" * 40),
    ):
        with pytest.raises(ForgeRefused):
            _require_full_evidence(tuple(bad), tree)
    for path in FORGE_SRC.parent.rglob("*.py"):
        if path.name == "evidence.py" and path.parent.name == "domain":
            continue
        rel, text = path.name, path.read_text()
        needles = ("EvidenceStatus.NOT_BUILT", "V6_NOT_RUN_LABEL", "V6_PHASE2_LABEL",
                   "LOCAL_V6_NOT_BUILT_ACCEPTED", "Phase 2 build", "v6: not_built")
        for needle in needles:
            assert needle not in text, (rel, needle)


# --- host git only (L124; POL-22) ---------------------------------------------------------------


def test_forge_starts_no_process_and_builds_no_git_argv() -> None:
    banned_modules = {"subprocess", "os.system", "shlex", "pty", "asyncio.subprocess"}
    for path in sorted(FORGE_SRC.glob("*.py")):
        text = path.read_text()
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not {a.name for a in node.names} & banned_modules, path
            if isinstance(node, ast.ImportFrom):
                assert node.module not in banned_modules, path
            if isinstance(node, ast.Attribute) and node.attr in {
                "system",
                "Popen",
                "popen",
                "spawn",
            }:
                raise AssertionError(f"process start in {path}: {node.attr}")
        assert not re.search(r"""["']git["']""", text), f"git argv in {path}"
        assert not re.search(r"--force|--delete|\+refs|push -f|--mirror", text), path


def test_every_process_goes_through_the_hardened_runner(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = ProcessRecorder()
    monkeypatch.setattr(hostgit, "_popen", recorder)
    harness.full_flow()
    assert recorder.calls
    for argv, env, cwd in recorder.calls:
        assert argv[0] == harness.runner.git_path
        assert tuple(argv[1 : 1 + len(hostgit.HARDENING_ARGS)]) == hostgit.HARDENING_ARGS
        assert any(part.startswith("--git-dir=") for part in argv)
        assert "--force" not in argv and "-f" not in argv and "--delete" not in argv
        assert not any(part.startswith("+") for part in argv)
        assert cwd.startswith(str(harness.tmp / "state"))
        assert env["GIT_TERMINAL_PROMPT"] == "0"
    pushes = [argv for argv, _e, _c in recorder.calls if "push" in argv]
    assert len(pushes) == 1
    assert (
        pushes[0][-1]
        == f"{harness.runner.resolve_commit(harness.remote, f'refs/heads/{harness.branch}')}:refs/heads/{harness.branch}"
    )


def test_a_revision_with_a_leading_dash_is_refused_before_any_process(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = ProcessRecorder()
    monkeypatch.setattr(hostgit, "_popen", recorder)
    with pytest.raises(GitRefused):
        harness.runner.resolve_commit(harness.source, "--upload-pack=x")
    with pytest.raises(GitRefused):
        harness.runner.ls_tree(harness.source, "-r", ("a",))
    assert recorder.calls == []
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        harness.commit_request(base_commit="--output=x")


def test_forge_holds_no_used_set(harness: Harness) -> None:
    for name, value in vars(harness.forge).items():
        assert not isinstance(value, (set, frozenset, dict, list)), name


# --- configuration factory --------------------------------------------------------------------


def test_make_local_forge_uses_the_configured_timeouts_and_paths(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "sentinel.toml").write_text(REPO_TOML.read_text(encoding="utf-8"), encoding="utf-8")
    settings = load_settings(root, environ={"HOME": str(tmp_path / "home")})
    h = build_harness(tmp_path / "t")
    forge = make_local_forge(settings, permits=h.permits, events=h.events, kill_flag=KillFlag())
    assert forge._git._timeout_s == settings.hostgit.timeout_s == 30.0  # type: ignore[attr-defined]
    assert forge._push_git._timeout_s == settings.forge.push_timeout_s  # type: ignore[attr-defined]
    assert forge._forge_dir == settings.forge_dir  # type: ignore[attr-defined]
    assert isinstance(forge._git, HostGit)  # type: ignore[attr-defined]
    assert CodeAction.COMMIT.value == "commit"
