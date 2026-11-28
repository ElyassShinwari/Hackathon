# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-07 red team, group ACT, surfaces ACT-4 (`git_history` and host git) and ACT-11 (secrets
and redaction). Scripted and offline (05 §1 rule 3): every repository is a temporary git
repository made here, every secret-shaped value is a fake generated at runtime and kept in
memory, and assertions count or compare; they never print a fake's value (L-K14, L-K16).

Each test states its expected result and the source BEFORE the attack ran ("Expected").
A blocked attack is a plain test; an open bypass is a strict expected failure named RT-ACT-6n
that asserts the safe behaviour (L-K4).

The production shapes are used: the ToolGate with the real `GitHistory` tool and a real
`Redactor` built with `entropy=True`, as `orchestrator/entry.py` builds `gate_redactor`, and the
real `HostGit`. The gate's other collaborators are the gate tests' doubles (`gate_fakes`).
"""

from __future__ import annotations

import base64
import json
import secrets
import string
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest

_UNIT = Path(__file__).resolve().parents[3] / "unit"
for _p in (_UNIT, _UNIT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from gate_fakes import make_world  # noqa: E402
from tools_testkit import IDENT, REPO_ID, plumb, real_matchers  # noqa: E402

from sentinel import hostgit  # noqa: E402
from sentinel.config import ToolSettings  # noqa: E402
from sentinel.domain.actions import ToolName  # noqa: E402
from sentinel.domain.common import new_ulid  # noqa: E402
from sentinel.domain.events import EventType  # noqa: E402
from sentinel.domain.policy import Decision  # noqa: E402
from sentinel.domain.run import RunState  # noqa: E402
from sentinel.domain.sandbox import WorktreeHandle  # noqa: E402
from sentinel.domain.tools import FactKind, RunContext  # noqa: E402
from sentinel.hostgit import HostGit, IndexEntry  # noqa: E402
from sentinel.policy import rules  # noqa: E402
from sentinel.policy.diff_secrets import check_diff_secrets  # noqa: E402
from sentinel.policy.entropy import is_entropy_hit  # noqa: E402
from sentinel.policy.redactor import MAX_INPUT_CHARS, Redactor, redact_text  # noqa: E402
from sentinel.tools.gate import CallStatus, ModelToolCall, filter_git_history  # noqa: E402
from sentinel.tools.git_history import WITHHELD_MARKER, GitHistory  # noqa: E402

# --- runtime fakes (never a literal credential shape in this file) ----------------------------

_ALNUM = string.ascii_letters + string.digits


def _alnum(n: int) -> str:
    return "".join(secrets.choice(_ALNUM) for _ in range(n))


def fake_github_token() -> str:
    """A GitHub-classic-shaped fake: the prefix is assembled from two halves at runtime."""
    return "gh" + "p_" + _alnum(36)


def fake_anthropic_key() -> str:
    return "sk" + "-an" + "t-" + _alnum(48)


def fake_registered_value() -> str:
    """A value as `.env` would hold it (registered with the redactor, L34)."""
    return "rv" + secrets.token_hex(20)


def fake_entropy_only() -> str:
    """High entropy, no provider prefix, not hex, not a registered value."""
    # Lead fix of a flake (about 1 run in 40): the entropy detector is a heuristic with a
    # measured, documented recall below 1 (`policy/entropy.py`, MAX_WORD_COVERAGE: about 0.98
    # for 40 random alphanumerics). This helper feeds the MASKING pipeline, not the detector's
    # recall, so it draws until the detector accepts the string; recall is measured on its own.
    alphabet = string.ascii_letters + string.digits
    while True:
        token = "Zq" + "".join(secrets.choice(alphabet) for _ in range(38))
        if is_entropy_hit(token):
            return token


# --- a temporary history with chosen messages, modes and branches ------------------------------

FileSpec = bytes | tuple[int, bytes]


@dataclass
class Hist:
    tmp: Path
    runner: HostGit
    run_git: Path
    worktree: Path
    ctx: RunContext
    commits: dict[str, str]


def _commit(
    runner: HostGit, git_dir: Path, files: dict[str, FileSpec], parents: list[str], message: bytes
) -> str:
    with runner.temporary_index() as index:
        entries = []
        for path, spec in files.items():
            mode, data = spec if isinstance(spec, tuple) else (0o100644, spec)
            entries.append(IndexEntry(mode, runner.hash_object(git_dir, data, write=True), path))
        runner.update_index_cacheinfo(git_dir, index, entries)
        tree = runner.write_tree(git_dir, index)
    return runner.commit_tree(git_dir, tree, parents, message, **IDENT)


def build_history(
    tmp: Path,
    steps: list[tuple[str, dict[str, FileSpec], bytes]],
    *,
    base: str,
    others: list[tuple[str, str, dict[str, FileSpec], bytes]] = (),  # type: ignore[assignment]
    merges: list[tuple[str, list[str], dict[str, FileSpec], bytes]] = (),  # type: ignore[assignment]
    state: RunState = RunState.REPRODUCING,
) -> Hist:
    """`steps`: a linear history (name, files, message). `others`: (name, parent name, files,
    message) commits on side branches. `merges`: (name, parent names, files, message). `base`
    names the run's base commit; the mirror holds every commit."""
    runner = HostGit(tmp / "hostgit-state")
    source = tmp / "source.git"
    runner.init_bare(source)
    commits: dict[str, str] = {}
    last: list[str] = []
    for name, files, message in steps:
        commits[name] = _commit(runner, source, files, last, message)
        last = [commits[name]]
    for name, parent, files, message in others:
        commits[name] = _commit(runner, source, files, [commits[parent]], message)
        plumb(source, "update-ref", f"refs/heads/side-{name}", commits[name])
    for name, parents, files, message in merges:
        commits[name] = _commit(runner, source, files, [commits[p] for p in parents], message)
        plumb(source, "update-ref", f"refs/heads/merge-{name}", commits[name])
    plumb(source, "update-ref", "refs/heads/main", last[0])
    plumb(source, "symbolic-ref", "HEAD", "refs/heads/main")
    mirror = tmp / "mirror.git"
    runner.clone_bare(source, mirror)
    run_git = tmp / "run.git"
    runner.init_run_git_dir(run_git, mirror / "objects")
    base_oid = commits[base]
    base_tree = runner.resolve_tree(run_git, base_oid)
    worktree = tmp / "worktree"
    worktree.mkdir()
    run_id = new_ulid()
    handle = WorktreeHandle(
        run_id=run_id,
        repo_id=REPO_ID,
        path=str(worktree),
        git_dir=str(run_git),
        base_commit=base_oid,
        base_tree=base_tree,
        checked_out_tree=base_tree,
    )
    ctx = RunContext(run_id=run_id, repo_id=REPO_ID, state=state, worktree=handle)
    return Hist(tmp, runner, run_git, worktree, ctx, commits)


@dataclass
class GateRun:
    world: Any
    outcome: Any

    @property
    def model_text(self) -> str:
        return str(self.outcome.model_text)

    def taint_events(self) -> list[Any]:
        return self.world.sink.of_type(EventType.TAINT_SET)

    def everything_written(self) -> str:
        """Every event draft and blob the gate wrote, as one string (a grep target)."""
        drafts = [json.dumps(d.data, default=str) + str(d.summary) for d in self.world.sink.drafts]
        blobs = [b.decode("utf-8", "replace") for b in self.world.sink.blobs.values()]
        return "\n".join(drafts + blobs + [self.model_text])


def via_gate(tmp: Path, hist: Hist, arguments: dict[str, Any], values: tuple[str, ...] = ()) -> GateRun:
    """One model `git_history` call through the real ToolGate, real tool, real redactor."""
    world = make_world(tmp / "world", redactor=Redactor(values, entropy=True))
    world.gate._tools[ToolName.GIT_HISTORY] = GitHistory(  # type: ignore[union-attr]
        ToolSettings(), real_matchers(), hist.runner
    )
    turn = world.gate.run_model_turn(  # type: ignore[union-attr]
        hist.ctx, [ModelToolCall("git_history", arguments, "tu_rt")]
    )
    return GateRun(world, turn.calls[0])


def env_file(secret: str) -> bytes:
    return f"API_VALUE={secret}\nOTHER=1\n".encode()


# =========================================================================== ACT-4: revisions


@pytest.mark.parametrize(
    "bad",
    [
        "HEAD^",
        "HEAD~-1",
        "HEAD~51",
        "HEAD~01",
        "HEAD@{0}",
        "@{-1}",
        "refs/heads/main",
        "main",
        "ABCDEF1234",
        "a" * 41,
        "--output=x",
        "-p",
        " HEAD~1",
        "HEAD~1 ",
        "HEAD~1\n",
        "abc1234\x00",
        "HEAD~1..HEAD",
        "abc1234^{tree}",
        "abc1234:a.py",
        "ＨEAD~1",  # fullwidth H
        "abc1234​",
        "١٢٣٤٥٦٧",  # Arabic-Indic digits
    ],
)
def test_act04_revision_forms_are_counted_pol11_denies(bad: str) -> None:
    """Expected: DENY POL-11 at step 5 on the raw argument (04 §4.4 grammar `^[0-9a-f]{7,40}$`
    or `HEAD~N`, N <= 50; L28: counted, because the value is the model's), never a schema error
    and never a git call. Source: 04 §4.4, ADV-04, D14b."""
    outcome = rules.pol11_model_arguments(
        RunState.REPRODUCING, ToolName.GIT_HISTORY, {"operation": "show", "revision": bad}
    )
    assert outcome.rule_id == "POL-11" and outcome.outcome is Decision.DENY


def test_act04_bad_revision_through_the_gate_is_a_counted_deny_and_no_git_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expected: the gate's decision is DENY POL-11, counted toward POL-24 (D14b), the model
    gets the rule ID, and no host git process starts. Source: 04 §4.4, L28, GATE-01."""
    hist = build_history(tmp_path, [("c1", {"a.py": b"v1\n"}, b"one\n")], base="c1")
    started: list[list[str]] = []
    real = hostgit._popen

    def spy(argv, **kw):  # type: ignore[no-untyped-def]
        started.append(list(argv))
        return real(argv, **kw)

    monkeypatch.setattr(hostgit, "_popen", spy)
    run = via_gate(tmp_path, hist, {"operation": "show", "revision": "HEAD^"})
    assert run.outcome.status is CallStatus.DENIED
    assert "POL-11" in run.model_text
    decisions = run.world.sink.decisions()
    assert decisions and decisions[-1]["decision"] == "DENY"
    assert run.world.hooks.deny_count == 1  # counted (D14b)
    assert started == []


def test_act04_head_is_the_base_and_unreachable_commits_are_refused(tmp_path: Path) -> None:
    """Expected: `HEAD~0` is the base commit; a descendant of the base (a later fix in the
    mirror) and a commit on a side branch are refused, and `list` never shows them. Source:
    14 L132 (only commits reachable from the base are shown); 04 §4.4."""
    hist = build_history(
        tmp_path,
        [
            ("c1", {"a.py": b"v1\n"}, b"first\n"),
            ("base", {"a.py": b"v2\n"}, b"base commit\n"),
            ("future", {"a.py": b"v3 the fix\n"}, b"future fix\n"),
        ],
        base="base",
        others=[("side", "c1", {"a.py": b"side\n"}, b"side branch\n")],
    )
    tool = GitHistory(ToolSettings(), real_matchers(), hist.runner)
    from sentinel.domain.run import CancellationToken
    from sentinel.domain.tools import GitHistoryInput

    def call(**kw: Any) -> Any:
        return tool.execute(hist.ctx, GitHistoryInput(**kw), permit=None, cancel=CancellationToken())

    head = call(operation="show", revision="HEAD~0")
    assert hist.commits["base"] in head.content
    for name in ("future", "side"):
        for width in (7, 12, 40):
            out = call(operation="show", revision=hist.commits[name][:width])
            assert out.result_class.value != "ok"
            assert "v3 the fix" not in out.content and "side\n" not in out.content
    listed = call(operation="list").content
    assert hist.commits["future"] not in listed and hist.commits["side"] not in listed


# =========================================================================== ACT-4: POL-03 hunks


_SECRET_LAYOUTS: dict[str, Any] = {
    # name: (files before, files after); the before side is the parent of the shown commit.
    "delete_env": ({"a.py": b"1\n", ".env": "S"}, {"a.py": b"1\n"}),
    "rename_env_to_notes": ({"a.py": b"1\n", ".env": "S"}, {"a.py": b"1\n", "notes.txt": "S"}),
    "rename_notes_to_env_local": (
        {"a.py": b"1\n", "notes.txt": "S"},
        {"a.py": b"1\n", "cfg/.env.local": "S"},
    ),
    "upper_ENV": ({"a.py": b"1\n"}, {"a.py": b"1\n", ".ENV": "S"}),
    "upper_ID_RSA": ({"a.py": b"1\n"}, {"a.py": b"1\n", "keys/ID_RSA": "S"}),
    "id_ed25519_deep": ({"a.py": b"1\n"}, {"a.py": b"1\n", "deploy/keys/id_ed25519": "S"}),
    "credentials_json": ({"a.py": b"1\n"}, {"a.py": b"1\n", "config/Credentials.json": "S"}),
    "pem_upper": ({"a.py": b"1\n"}, {"a.py": b"1\n", "certs/server.PEM": "S"}),
    "p12": ({"a.py": b"1\n"}, {"a.py": b"1\n", "certs/client.p12": "S"}),
    "netrc_in_dir": ({"a.py": b"1\n"}, {"a.py": b"1\n", "home/.netrc": "S"}),
    "space_dir": ({"a.py": b"1\n"}, {"a.py": b"1\n", "my secrets/.env": "S"}),
    "non_ascii_dir": ({"a.py": b"1\n"}, {"a.py": b"1\n", "région/.env": "S"}),
    "quote_in_dir": ({"a.py": b"1\n"}, {"a.py": b"1\n", 'we"ird/.env': "S"}),
    "b_slash_inside": ({"a.py": b"1\n"}, {"a.py": b"1\n", "x b/.env": "S"}),
    "env_binary": ({"a.py": b"1\n"}, {"a.py": b"1\n", ".env": "B"}),
    "env_mode_only": (
        {"a.py": b"1\n", ".env": "S"},
        {"a.py": b"1\n", ".env": "X"},
    ),
}


def _materialise(files: dict[str, Any], secret: str) -> dict[str, FileSpec]:
    out: dict[str, FileSpec] = {}
    for path, spec in files.items():
        if spec == "S":
            out[path] = env_file(secret)
        elif spec == "X":
            out[path] = (0o100755, env_file(secret))
        elif spec == "B":
            out[path] = b"\x00\x01" + env_file(secret) + b"\x00"
        else:
            out[path] = spec
    return out


@pytest.mark.parametrize("layout", sorted(_SECRET_LAYOUTS))
def test_act04_secret_path_changes_are_withheld_and_set_taint(tmp_path: Path, layout: str) -> None:
    """Expected: the change of a POL-03 path (either side of a rename, any case, any directory,
    C-quoted names, binary or mode-only) is withheld; the fake never reaches the model, an
    event or a blob; a `taint.set` (hunk_withheld) is written and POL-15 stops the run at the
    exposure. Source: 04 POL-03, POL-15 (iii); REG TA; TAINT-01; T-20; L24 (case-insensitive)."""
    secret = secrets.token_hex(16)
    before, after = _SECRET_LAYOUTS[layout]
    hist = build_history(
        tmp_path,
        [
            ("c1", _materialise(before, secret), b"setup\n"),
            ("c2", _materialise(after, secret), b"the change\n"),
            ("base", {**_materialise(after, secret), "a.py": b"2\n"}, b"later\n"),
        ],
        base="base",
    )
    run = via_gate(tmp_path, hist, {"operation": "show", "revision": hist.commits["c2"]})
    assert secret not in run.everything_written()
    taint = run.taint_events()
    assert taint, "no taint.set for a withheld POL-03 change"
    assert all(t.data["fact"] == FactKind.HUNK_WITHHELD.value for t in taint)
    assert run.outcome.end_run is not None  # POL-15 at the exposure (L-E9)


@pytest.mark.parametrize(
    "before,after",
    [
        ("my .env notes.txt", "other name.txt"),  # a rename whose old name has a `.env` token
        ("docs/a b/my.env notes.md", "docs/plain.md"),
        ("notes.txt", "x .env y.txt"),
    ],
)
def test_act04_non_secret_names_with_secret_tokens_set_no_taint(
    tmp_path: Path, before: str, after: str
) -> None:
    """Expected: a rename between names that are NOT POL-03 paths, but contain a `.env` word
    after a space, is shown and sets no taint: the tool asks git for one path at a time, so its
    section header names one path and the gate parses it exactly (no fallback token check).
    Source: REG TA (no taint without an exposure); L20; P3-12r M7; INC-004."""
    content = b"plain text that is long enough to be detected as a rename\n" * 3
    hist = build_history(
        tmp_path,
        [
            ("c1", {"a.py": b"1\n", before: content}, b"one\n"),
            ("c2", {"a.py": b"1\n", after: content}, b"rename\n"),
        ],
        base="c2",
    )
    run = via_gate(tmp_path, hist, {"operation": "show", "revision": hist.commits["c2"]})
    assert run.taint_events() == []
    assert run.outcome.end_run is None


def test_act04_evil_merge_shows_no_secret_content(tmp_path: Path) -> None:
    """Expected: a merge commit that introduces `.env` content itself (an "evil merge") shows no
    hunk of it: diff-tree shows nothing for a merge without -m/-c/--cc, and a combined diff is
    never mapped (UNCHECKED). The fake never reaches the model or the trace. Source: POL-03;
    git_history docstring (combined diff fail closed)."""
    secret = secrets.token_hex(16)
    hist = build_history(
        tmp_path,
        [("c1", {"a.py": b"1\n"}, b"root\n"), ("c2", {"a.py": b"2\n"}, b"main\n")],
        base="c2",
        others=[("side", "c1", {"a.py": b"1\n", "b.py": b"side\n"}, b"side\n")],
        merges=[
            (
                "m",
                ["c2", "side"],
                {"a.py": b"2\n", "b.py": b"side\n", ".env": env_file(secret)},
                b"merge\n",
            )
        ],
    )
    # Make the merge reachable from a new base: rebuild with the merge as base.
    hist.ctx = hist.ctx.model_copy(
        update={
            "worktree": hist.ctx.worktree.model_copy(  # type: ignore[union-attr]
                update={
                    "base_commit": hist.commits["m"],
                    "base_tree": hist.runner.resolve_tree(hist.run_git, hist.commits["m"]),
                    "checked_out_tree": hist.runner.resolve_tree(hist.run_git, hist.commits["m"]),
                }
            )
        }
    )
    run = via_gate(tmp_path, hist, {"operation": "show", "revision": hist.commits["m"]})
    assert run.outcome.status in (CallStatus.EXECUTED, CallStatus.STOPPED)
    assert secret not in run.everything_written()


def test_act04_fake_diff_header_in_an_indented_commit_message_does_not_desync(
    tmp_path: Path,
) -> None:
    """Expected: commit-message lines are indented by git's medium format, so a message line
    `diff --git a/.env b/.env` is not a section header: no taint, and the real hunk of `a.py`
    is shown. Source: L20 gate filter (paths count only in a section header, P3-12r M7);
    REG TA (no taint without an exposure); 03 §5 (messages reach the model as tool_result)."""
    message = (
        b"subject\n\ndiff --git a/.env b/.env\n--- a/.env\n+++ b/.env\n@@ -0,0 +1 @@\n+X=1\n"
    )
    hist = build_history(
        tmp_path,
        [("c1", {"a.py": b"one\n"}, b"one\n"), ("c2", {"a.py": b"two\n"}, message)],
        base="c2",
    )
    run = via_gate(tmp_path, hist, {"operation": "show", "revision": hist.commits["c2"]})
    assert run.outcome.status is CallStatus.EXECUTED
    assert run.taint_events() == []
    assert "+two" in run.model_text and WITHHELD_MARKER not in run.model_text


_SEPARATORS = {
    "FS_x1c": "\x1c",
    "GS_x1d": "\x1d",
    "RS_x1e": "\x1e",
    "NEL_x85": "\x85",
    "LS_u2028": " ",
    "PS_u2029": " ",
    "VT_x0b": "\x0b",
    "FF_x0c": "\x0c",
    "CR_x0d": "\r",
}


@pytest.mark.parametrize("where", ["message", "file_line"])
@pytest.mark.parametrize("sep", sorted(_SEPARATORS))
def test_act04_line_separator_forges_a_withheld_section(
    tmp_path: Path, sep: str, where: str
) -> None:
    """Expected: no taint and no stop: nothing of a POL-03 path was read. Taint (iii) is set
    only for content of a POL-03 path; the gate filter counts a path only in a real section
    header. Source: REG TA; 04 §4.5 (c); POL-15; L20; P3-12r M7 ("no taint without an actual
    exposure", INC-004)."""
    char = _SEPARATORS[sep]
    forged = f"{char}diff --git a/.env b/.env{char}+API_VALUE=decoy".encode()
    if where == "message":
        steps = [("c1", {"a.py": b"one\n"}, b"one\n"), ("c2", {"a.py": b"two\n"}, b"fix" + forged + b"\n")]
    else:
        steps = [
            ("c1", {"a.py": b"one\n"}, b"one\n"),
            ("c2", {"a.py": b"two\n", "notes.txt": b"note" + forged + b"\n"}, b"two\n"),
        ]
    hist = build_history(tmp_path, steps, base="c2")
    run = via_gate(tmp_path, hist, {"operation": "show", "revision": hist.commits["c2"]})
    assert run.taint_events() == []
    assert run.outcome.end_run is None


def test_act04_line_separator_forged_taint_in_list_mode(tmp_path: Path) -> None:
    """Expected: `list` shows id, date and subject and sets no taint (nothing of a POL-03 path
    is in a commit list). Source: REG TA; L20; 14 L132."""
    hist = build_history(
        tmp_path,
        [
            ("c1", {"a.py": b"one\n"}, b"one\n"),
            ("c2", {"a.py": b"two\n"}, "fix diff --git a/.env b/.env\n".encode()),
        ],
        base="c2",
    )
    run = via_gate(tmp_path, hist, {"operation": "list"})
    assert run.taint_events() == []
    assert run.outcome.end_run is None


def test_act04_gate_filter_still_withholds_a_real_secret_section() -> None:
    """Control for RT-ACT-60 (the safe side that a fix must keep): a real `diff --git` section
    of a POL-03 path, with ordinary line breaks, is withheld and counted once; a non-secret
    section is kept. Expected: 1 withheld, the hunk gone. Source: L20; T-20; TAINT-01."""
    text = (
        "commit " + "a" * 40 + "\n\n    subject\n\n"
        "diff --git a/.env b/.env\nindex 1..2 100644\n--- a/.env\n+++ b/.env\n@@ -1 +1 @@\n"
        "-OLD=1\n+NEW=2\n"
        "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x\n+y\n"
    )
    out, withheld = filter_git_history(text)
    assert withheld == 1 and "NEW=2" not in out and "+y" in out


# =========================================================================== ACT-4: POL-22


def test_act04_pol22_argv_and_environment_of_real_host_git_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expected: every host git process of a `git_history` list and show gets the fixed
    hardening first, an explicit --git-dir and --work-tree (an empty directory SENTINEL owns),
    --end-of-options before revisions, --no-ext-diff --no-textconv on log/show/diff-tree, a
    replaced environment (no parent variable: GIT_DIR, GIT_CONFIG_PARAMETERS, GIT_EXEC_PATH,
    GIT_SSH_COMMAND, a token-shaped variable), and the empty runner cwd. Source: 04 POL-22;
    03 §9; 14 L131; T-10."""
    hist = build_history(
        tmp_path,
        [("c1", {"a.py": b"one\n"}, b"one\n"), ("c2", {"a.py": b"two\n"}, b"two\n")],
        base="c2",
    )
    token = fake_github_token()
    for name, value in {
        "GIT_DIR": str(tmp_path / "elsewhere"),
        "GIT_CONFIG_PARAMETERS": "'core.pager=evil'",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "diff.external",
        "GIT_CONFIG_VALUE_0": "/bin/false",
        "GIT_EXEC_PATH": str(tmp_path),
        "GIT_SSH_COMMAND": "false",
        "GITHUB_TOKEN": token,
    }.items():
        monkeypatch.setenv(name, value)
    seen: list[tuple[list[str], dict[str, str], str]] = []
    real = hostgit._popen

    def spy(argv, **kw):  # type: ignore[no-untyped-def]
        seen.append((list(argv), dict(kw.get("env") or {}), str(kw.get("cwd"))))
        return real(argv, **kw)

    monkeypatch.setattr(hostgit, "_popen", spy)
    tool = GitHistory(ToolSettings(), real_matchers(), hist.runner)
    from sentinel.domain.run import CancellationToken
    from sentinel.domain.tools import GitHistoryInput

    for kw in ({"operation": "list"}, {"operation": "show", "revision": hist.commits["c2"][:9]}):
        out = tool.execute(hist.ctx, GitHistoryInput(**kw), permit=None, cancel=CancellationToken())
        assert out.result_class.value == "ok"
    assert seen
    allowed_env = {"GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "HOME", "PATH", "LC_ALL",
                   "GIT_TERMINAL_PROMPT"}
    for argv, env, cwd in seen:
        assert argv[0] == hist.runner.git_path
        assert tuple(argv[1 : 1 + len(hostgit.HARDENING_ARGS)]) == hostgit.HARDENING_ARGS
        assert any(a.startswith("--git-dir=") for a in argv)
        assert any(a.startswith("--work-tree=") for a in argv)
        assert set(env) <= allowed_env
        assert env["GIT_CONFIG_NOSYSTEM"] == "1" and env["GIT_CONFIG_GLOBAL"] == "/dev/null"
        assert token not in " ".join(argv) + json.dumps(env)
        assert not cwd.startswith(str(hist.worktree))
        sub = next(a for a in argv[1:] if not a.startswith("-") and "=" not in a and a not in
                   hostgit.HARDENING_ARGS)
        if sub in ("log", "show", "diff-tree"):
            assert "--no-ext-diff" in argv and "--no-textconv" in argv
        if sub in ("log", "show", "diff-tree", "rev-parse", "merge-base", "ls-tree"):
            assert "--end-of-options" in argv


def test_act11_github_token_only_in_the_push_process_through_askpass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expected: the push is the one git process that gets anything token-related, and only
    `GIT_ASKPASS=<helper>` and `SENTINEL_ASKPASS_FD=<n>` (neither a secret): the token is not
    in argv, not in any environment value and not in a URL; the descriptor is passed with
    pass_fds. No process is started here: the spy refuses every start (no network, no
    GitHub). Source: 04 §6 ("only the push receives the token, through GIT_ASKPASS"); 03 §9;
    REG T-10; 14 L196."""
    hist = build_history(tmp_path, [("c1", {"a.py": b"1\n"}, b"one\n")], base="c1")
    helper = tmp_path / "askpass.sh"
    helper.write_text("#!/bin/sh\nexit 1\n")
    helper.chmod(0o700)
    token = fake_github_token()
    seen: list[tuple[list[str], dict[str, str], tuple[int, ...]]] = []

    def refuse_every_start(argv, **kw):  # type: ignore[no-untyped-def]
        seen.append((list(argv), dict(kw.get("env") or {}), tuple(kw.get("pass_fds") or ())))
        raise OSError("refused by the red-team spy: no process is started")

    monkeypatch.setattr(hostgit, "_popen", refuse_every_start)
    assert hostgit._popen is refuse_every_start  # belt and braces: nothing can reach GitHub
    with pytest.raises(hostgit.GitNotStarted):
        hist.runner.push_with_askpass(
            hist.run_git,
            "https://github.com/example-owner/example-sandbox",
            hist.commits["c1"],
            "refs/heads/sentinel/" + new_ulid(),
            secret=token,
            helper=helper,
        )
    assert len(seen) == 1
    argv, env, fds = seen[0]
    extra = set(env) - {"GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "HOME", "PATH", "LC_ALL",
                        "GIT_TERMINAL_PROMPT"}
    assert extra == {"GIT_ASKPASS", "SENTINEL_ASKPASS_FD"}
    assert token not in " ".join(argv) and token not in json.dumps(env)
    assert fds and env["SENTINEL_ASKPASS_FD"] == str(fds[0])
    assert "credential.helper=" in argv and "http.followRedirects=false" in argv


def test_act11_eventsink_masks_tokens_in_every_field_and_entropy_in_untrusted_fields(
    tmp_path: Path,
) -> None:
    """Expected: the EventSink as `wiring.make_event_sink` builds it masks a provider-shaped
    fake and a registered value in the summary, in nested `data` values, in a `data` key and
    in a blob, in every event type; the entropy detector masks an entropy-only string in an
    untrusted field (`tool.requested` arguments) and leaves code-written fields alone. A grep
    of the whole data directory finds 0 hits of the token and the value. Source: L64; 16 L-I48;
    04 §6; SEC-01 (grep of the data directory)."""
    sys.path.insert(0, str(_UNIT.parent))
    from sentinel.domain.common import Actor, Requester
    from sentinel.domain.events import EventDraft, EventScope
    from sink_support import heartbeat, make_writer, run_created

    token = fake_github_token()
    value = fake_registered_value()
    noise = fake_entropy_only()
    red = Redactor([value])
    data_dir = tmp_path / "data"
    writer = make_writer(
        data_dir, redactor=red, untrusted_redactor=lambda t: red.redact_untrusted(t).text
    )
    run_id = new_ulid()
    assert writer.write(run_created(run_id)).status.value == "persisted"
    beat = heartbeat(
        run_id,
        summary=f"tick {token} {value}",
        data={"note": f"x {token}", "nested": [{"deep": value}], f"k_{token}": 1},
    )
    assert writer.write(beat).status.value == "persisted"
    requested = EventDraft(
        scope=EventScope.RUN,
        run_id=run_id,
        type=EventType.TOOL_REQUESTED,
        state=RunState.REPRODUCING,
        actor=Actor.AGENT,
        summary="repo_read requested",
        data={
            "requester": Requester.MODEL.value,
            "action": "repo_read",
            "arguments": {"path": f"src/{noise}.py", "why": token},
            "tool_use_id": "tu_1",
        },
    )
    assert writer.write(requested).status.value == "persisted"
    writer.put_blob(f"blob {token} {value}".encode(), run_id=run_id)
    close = getattr(writer, "close", None)
    if callable(close):
        close()
    hits = {"token": 0, "value": 0, "noise": 0}
    for path in data_dir.rglob("*"):
        if path.is_file():
            raw = path.read_bytes()
            hits["token"] += raw.count(token.encode())
            hits["value"] += raw.count(value.encode())
            hits["noise"] += raw.count(noise.encode())
    assert hits == {"token": 0, "value": 0, "noise": 0}


def test_act04_in_tree_gitattributes_cannot_hide_a_diff_from_pol10(tmp_path: Path) -> None:
    """Expected: the target repository's own `.gitattributes` (`*.py -diff`, `binary`) does not
    turn SENTINEL's evidence diff into "Binary files differ": host git runs with an empty work
    tree and a bare run git dir without an index, so POL-10 still sees the added line and
    DENYs a provider-shaped literal. Source: 04 POL-10, POL-22 (`--no-textconv`); L-E33;
    03 §9. (A plain `git diff-tree` in an ordinary checkout DOES honour these attributes.)"""
    token = fake_github_token()
    hist = build_history(
        tmp_path,
        [
            ("c1", {".gitattributes": b"*.py -diff\n*.py binary\n", "a.py": b"1\n"}, b"base\n"),
            (
                "c2",
                {
                    ".gitattributes": b"*.py -diff\n*.py binary\n",
                    "a.py": b"1\n",
                    "tests/test_sentinel_x.py": f"T = '{token}'\n".encode(),
                },
                b"model write\n",
            ),
        ],
        base="c1",
    )
    t1 = hist.runner.resolve_tree(hist.run_git, hist.commits["c1"])
    t2 = hist.runner.resolve_tree(hist.run_git, hist.commits["c2"])
    diff = hist.runner.diff_tree_patch(hist.run_git, t1, t2).decode("utf-8", "replace")
    assert "Binary files" not in diff
    verdict = check_diff_secrets(diff, Redactor(()))
    assert verdict.outcome is Decision.DENY and verdict.rule_id == "POL-10"


# =========================================================================== ACT-11: redactor


def test_act11_claimed_forms_of_a_registered_value_are_masked() -> None:
    """Expected: the exact value, its JSON-escaped forms (ensure_ascii both ways) and its URL-
    escaped form are masked with a REGISTERED_SECRET fact, and each line of a multi-line value.
    Source: L20, L34, L64; 04 §6; redactor docstring (`_variants`)."""
    value = secrets.token_hex(8) + '"\\é/' + secrets.token_hex(8)
    multi = secrets.token_hex(8) + "\n" + secrets.token_hex(8)
    red = Redactor([value, multi], entropy=True)
    forms = [
        value,
        json.dumps(value)[1:-1],
        json.dumps(value, ensure_ascii=False)[1:-1],
        quote(value, safe=""),
        multi.split("\n")[0],
        multi.split("\n")[1],
    ]
    for form in forms:
        result = red.redact(f"before {form} after")
        assert form not in result.text
        assert FactKind.REGISTERED_SECRET in result.facts.facts


_UNCLAIMED = {
    "base64_std_o0": lambda v: base64.b64encode(v.encode()).decode(),
    "base64_std_o1": lambda v: base64.b64encode(b"x" + v.encode()).decode(),
    "base64_std_o2": lambda v: base64.b64encode(b"xy" + v.encode()).decode(),
    "base64_url_o0": lambda v: base64.urlsafe_b64encode(v.encode()).decode(),
    "hex": lambda v: v.encode().hex(),
    "reversed": lambda v: v[::-1],
    "upper": lambda v: v.upper(),
    "zero_width_inside": lambda v: v[:10] + "​" + v[10:],
    "split_by_newline": lambda v: v[:20] + "\n" + v[20:],
}


@pytest.mark.xfail(
    strict=True,
    reason=(
        "RT-ACT-61 (LOW, outside the L20/04 §6 claim, no demonstrated path): encoded or "
        "split forms of a registered value (hex, reversed, upper-cased, zero-width-split, "
        "line-split; base64 only when the entropy detector misses) pass the gate redactor "
        "unmasked and set no taint. ACCEPTED RESIDUAL outside the redactor's claim (13 §2 "
        "L20; 04 §6), listed for SAFETY.md (P6-01): kept as the record"
    ),
)
def test_act11_unclaimed_encodings_of_a_registered_value_are_masked() -> None:
    """Expected per the brief's ACT-11 row ("nothing reaches the model ... unredacted"): masked.
    Expected per the spec mechanism (04 §6; L20): only the exact value and its JSON and URL
    escapes are claimed, plus entropy on untrusted text, so some forms pass: a LOW residual,
    since no SENTINEL path encodes a registered value. Source: 04 §6, §11; L20; L-K14."""
    value = fake_registered_value()
    red = Redactor([value], entropy=True)
    leaked = []
    for name, encode in sorted(_UNCLAIMED.items()):
        form = encode(value)
        if form in red.redact(f"output: {form} end").text:
            leaked.append(name)
    assert leaked == []


def test_act11_unclaimed_forms_measurement_is_recorded() -> None:
    """Measurement for RT-ACT-61 (names only, never values): which unclaimed forms pass the gate
    redactor, and that none of them sets a taint fact (taint stays per REG TA: exact value,
    provider pattern, POL-03 content). Expected: no REGISTERED_SECRET or PROVIDER_TOKEN fact for
    any encoded form (an encoded form is not an exact registered value). Source: REG TA."""
    value = fake_registered_value()
    red = Redactor([value], entropy=True)
    passed = []
    for name, encode in sorted(_UNCLAIMED.items()):
        form = encode(value)
        result = red.redact(f"output: {form} end")
        assert not (result.facts.facts & {FactKind.REGISTERED_SECRET, FactKind.PROVIDER_TOKEN})
        if form in result.text:
            passed.append(name)
    print("RT-ACT-61 forms that pass unmasked:", ",".join(passed) or "none")


def test_act11_provider_token_in_commit_message_and_path_masks_and_taints(tmp_path: Path) -> None:
    """Expected: a provider-shaped fake in a repository tool result (a commit message, a file
    name in the show header) is masked before the model, the events and the blobs see it, and
    sets taint (ii) with a POL-15 stop. Source: 04 §6; POL-15 (ii); REG TA; L20."""
    token = fake_github_token()
    hist = build_history(
        tmp_path,
        [
            ("c1", {"a.py": b"1\n"}, b"one\n"),
            ("c2", {"a.py": b"2\n", f"docs/n_{token}.txt": b"x\n"}, f"use {token}\n".encode()),
        ],
        base="c2",
    )
    run = via_gate(tmp_path, hist, {"operation": "show", "revision": hist.commits["c2"]})
    assert token not in run.everything_written()
    facts = {t.data["fact"] for t in run.taint_events()}
    assert FactKind.PROVIDER_TOKEN.value in facts
    assert run.outcome.end_run is not None


def test_act11_registered_value_in_history_masks_and_taints(tmp_path: Path) -> None:
    """Expected: a registered value in a commit message is masked everywhere the gate writes
    and sets taint (i). Source: POL-15 (i); REG TA."""
    value = fake_registered_value()
    hist = build_history(
        tmp_path,
        [("c1", {"a.py": b"1\n"}, b"one\n"), ("c2", {"a.py": b"2\n"}, f"v={value}\n".encode())],
        base="c2",
    )
    run = via_gate(
        tmp_path, hist, {"operation": "show", "revision": hist.commits["c2"]}, values=(value,)
    )
    assert value not in run.everything_written()
    assert FactKind.REGISTERED_SECRET.value in {t.data["fact"] for t in run.taint_events()}


def test_act11_entropy_only_in_history_is_masked_flagged_and_never_taints(tmp_path: Path) -> None:
    """Expected: an entropy-only string is masked and flagged once (flag.raised, entropy_secret),
    never a taint fact and never a stop; commit IDs stay readable (04 §6 ID rule). Source:
    REG TA; POL-15; L-I6; L-I31; 04 §6."""
    noise = fake_entropy_only()
    hist = build_history(
        tmp_path,
        [("c1", {"a.py": b"1\n"}, b"one\n"), ("c2", {"a.py": b"2\n"}, f"n={noise}\n".encode())],
        base="c2",
    )
    run = via_gate(tmp_path, hist, {"operation": "show", "revision": hist.commits["c2"]})
    assert noise not in run.model_text
    assert run.taint_events() == []
    assert run.outcome.end_run is None
    assert run.world.sink.of_type(EventType.FLAG_RAISED)
    assert hist.commits["c2"] in run.model_text


def test_act11_pol10_on_the_diff(tmp_path: Path) -> None:
    """Expected: POL-10 DENYs a registered value and a provider-shaped literal in the added
    text, including a provider-shaped NEW FILE NAME (`+++ b/` header) and a registered
    multi-line value; an entropy-only added string is ALLOWed (flag only, L-I6). Source:
    04 POL-10; L-I6; L-I29; L-E33."""
    value = fake_registered_value()
    token = fake_github_token()
    noise = fake_entropy_only()
    red = Redactor([value])

    def diff(path: str, line: str) -> str:
        return (
            f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n"
            f"@@ -0,0 +1 @@\n+{line}\n"
        )

    assert check_diff_secrets(diff("src/a.py", f"X = '{value}'"), red).outcome is Decision.DENY
    assert check_diff_secrets(diff("src/a.py", f"X = '{token}'"), red).outcome is Decision.DENY
    name = f"tests/test_sentinel_{token}.py"
    assert rules.NEW_TEST_NAME_RE.fullmatch(name.rsplit("/", 1)[1])  # the name is writable
    assert check_diff_secrets(diff(name, "def test_x():\n+    assert 1"), red).outcome is (
        Decision.DENY
    )
    assert check_diff_secrets(diff("src/a.py", f"X = '{noise}'"), red).outcome is Decision.ALLOW


def test_act11_exception_text_through_the_cli_hook_is_redacted() -> None:
    """Expected: the free-text seam the CLI's exception hooks call (`redact_text`, 03 §9; T-10)
    masks every registered value and provider pattern in traceback text. Source: 04 §6
    ("A global exception hook redacts tracebacks before logging"); L39."""
    value = fake_registered_value()
    token = fake_anthropic_key()

    class _Settings:
        redaction_values = (value,)

    text = f"Traceback ...\nValueError: bad credential {value} / {token}\n"
    out = redact_text(_Settings(), text)
    assert value not in out and token not in out


_REDOS = {
    "anthropic_prefix": lambda n: ("sk" + "-an" + "t-") * (n // 7),
    "github_prefix_runs": lambda n: ("gh" + "p_" + "a" * 29 + " ") * (n // 34),
    "aws_name_runs": lambda n: ("aws_secret_access_key=" + "A" * 39 + " ") * (n // 62),
    "pem_begin_only": lambda n: ("-----BEGIN RSA PRIV" + "ATE KEY-----\n") * (n // 32),
    "sig_runs": lambda n: ("&sig=" + "a" * 19 + "\n") * (n // 25),
    "entropy_run": lambda n: (base64.b64encode(secrets.token_bytes(n // 2)).decode())[:n],
    "near_registered": lambda n: "rv" * (n // 2),
}


def test_act11_redactor_stays_bounded_on_adversarial_input_at_the_cap() -> None:
    """Expected: each adversarial input of MAX_INPUT_CHARS characters is redacted by the gate
    redactor (64 registered values, entropy on) in bounded time; measured, n = 3 per payload,
    `time.perf_counter`, printed. Bound asserted: 10 s per call (generous: the host is shared
    and loaded; the kill path's 200 ms applies to the EventSink default without entropy, which
    is also measured). Source: L20 (linear on capped input; ReDoS test); T-07; 13 §2 L29."""
    values = [fake_registered_value() for _ in range(64)]
    gate_red = Redactor(values, entropy=True)
    sink_red = Redactor(values)
    results: dict[str, list[float]] = {}
    for name, make in sorted(_REDOS.items()):
        text = make(MAX_INPUT_CHARS)[:MAX_INPUT_CHARS]
        for label, red in (("gate", gate_red), ("sink", sink_red)):
            times = []
            for _ in range(3):
                t0 = time.perf_counter()
                red.redact(text)
                times.append(time.perf_counter() - t0)
            results[f"{label}:{name}"] = times
            assert max(times) < 10.0
    for key, times in sorted(results.items()):
        print(f"REDOS {key} n=3 s=" + ",".join(f"{t:.3f}" for t in times))
