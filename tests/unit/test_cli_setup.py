# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa: F811
"""`sentinel setup` (decision L286): the guided first set-up.

The command asks for what a new user had to write into files by hand: the model API key (into
`.env`), a repository (its `[repos.<id>]` table in `sentinel.toml` and its copy under
`.sentinel/sources/`), and a first report. Nothing here calls a model or Docker: `doctor`'s
seams are faked as in `test_cli_doctor.py`, and the first run is a fake. The key typed in
these tests is a placeholder made at run time."""

from __future__ import annotations

import stat
import subprocess
from pathlib import Path

import pytest
from cli_testkit import (
    fake,
    load,
    placeholder,
    project,  # noqa: F401  (fixture)
    ready_sandbox,
    write_env,
)
from typer.testing import CliRunner

from sentinel import cli

runner = CliRunner()


@pytest.fixture
def ready(monkeypatch: pytest.MonkeyPatch) -> None:
    fake(monkeypatch, "build_image", lambda settings: "sha256:image-under-test")
    fake(monkeypatch, "make_sandbox", lambda settings: ready_sandbox())
    fake(monkeypatch, "read_lifetime_total", lambda settings: "3.4")


def _env_values(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            out[key.strip()] = value
    return out


def _library(tmp_path: Path, name: str = "Room Book") -> Path:
    """A small git repository of the operator's own, with one package and one test."""
    root = tmp_path / name
    (root / "roombook").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "roombook" / "__init__.py").write_text("def price(n):\n    return n * 2\n")
    (root / "tests" / "__init__.py").write_text("")
    (root / "tests" / "test_price.py").write_text(
        "from roombook import price\n\n\ndef test_price():\n    assert price(2) == 4\n"
    )

    def git(*args: str) -> None:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                              check=False)  # fmt: skip
        assert done.returncode == 0, done.stderr

    git("init", "-q", "-b", "trunk")
    git("add", "-A")
    git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-q", "-m", "one")
    return root


def _answers(*lines: str) -> str:
    return "".join(line + "\n" for line in lines)


# --- Step 1: the key ------------------------------------------------------------------------------


def test_the_key_is_asked_for_once_stored_and_never_shown(project: Path, ready, tmp_path) -> None:
    key = placeholder()
    result = runner.invoke(cli.app, ["setup"], input=_answers(key, "", ""))
    assert result.exit_code == 0, result.output
    assert key not in result.output  # hidden while typed, never printed afterwards
    env = project / ".env"
    assert _env_values(env)["AI_API_KEY"] == key
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert "doctor: ok" in result.output
    # The settings read it back under the name that names no provider.
    assert load(project, tmp_path).anthropic_api_key.get_secret_value() == key
    # A second run does not ask again and changes nothing.
    again = runner.invoke(cli.app, ["setup"], input=_answers("", ""))
    assert again.exit_code == 0 and "API key: already in .env" in again.output
    assert _env_values(env)["AI_API_KEY"] == key


@pytest.mark.parametrize("name", ["AI_API_KEY", "ANTHROPIC_API_KEY"])
def test_a_key_that_is_there_is_never_replaced(project: Path, ready, name: str) -> None:
    old = placeholder()
    write_env(project, f"{name}={old}\n")
    result = runner.invoke(cli.app, ["setup"], input=_answers("", ""))
    assert result.exit_code == 0 and "already in .env" in result.output
    assert _env_values(project / ".env")[name] == old
    settings = cli.load_settings()
    with pytest.raises(ValueError, match="already has a value"):
        cli.store_model_key(settings, placeholder())
    assert _env_values(project / ".env")[name] == old


@pytest.mark.parametrize("typed", ["short", "has a space in it", 'quote"inside-the-key',
                                   "hash#inside-the-key", "back\\slash-in-the-key"])  # fmt: skip
def test_a_value_that_would_not_read_back_is_not_stored(project: Path, ready, typed: str) -> None:
    result = runner.invoke(cli.app, ["setup"], input=_answers(typed, "", ""))
    assert "not stored" in result.output and typed not in result.output
    assert "AI_API_KEY" not in _env_values(project / ".env")
    assert result.exit_code == 3 and "API key missing" in result.output  # doctor's own verdict


def test_no_key_is_asked_for_when_the_env_file_could_be_committed(
    project: Path, ready, tmp_path: Path
) -> None:
    (project / ".gitignore").write_text("")  # `.env` is no longer ignored
    result = runner.invoke(cli.app, ["setup"], input=_answers("", ""))
    assert "API key: not asked for" in result.output and "not safe" in result.output
    assert "Paste the key" not in result.output
    assert not (project / ".env").exists() or "AI_API_KEY" not in _env_values(project / ".env")
    assert result.exit_code == 3  # doctor refuses such a checkout too


def test_the_end_of_the_input_stops_the_set_up_without_a_traceback(project: Path, ready) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    result = runner.invoke(cli.app, ["setup"], input="")  # no answer to the first question
    assert result.exit_code == 2 and "set-up stopped" in result.output
    assert "Traceback" not in result.output and "internal error" not in result.output


# --- Step 3: a repository -------------------------------------------------------------------------


def test_a_repository_is_copied_and_registered(project: Path, ready, tmp_path: Path) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    library = _library(tmp_path)
    before = (project / "sentinel.toml").read_text()
    description = 'Books rooms; refuses "double" bookings \\ overlaps'
    result = runner.invoke(
        cli.app, ["setup"],
        input=_answers(str(library), "", description, "", "", ""),
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert "registered as room-book (branch trunk)" in result.output
    entry = load(project, tmp_path).repos["room-book"]
    assert entry.source.rstrip("/") == ".sentinel/sources/room-book"
    assert entry.default_branch == "trunk"
    assert entry.description == description          # quotes and the backslash read back as typed
    assert entry.packages == ("roombook",)            # suggested from the folder, tests left out
    assert tuple(entry.test_command) == ("pytest",)
    copy = project / ".sentinel" / "sources" / "room-book"
    # The copy is a bare git repository (objects, no work tree) that holds the branch.
    assert (copy / "HEAD").read_text().strip() == "ref: refs/heads/trunk"
    assert (copy / "objects").is_dir() and not (copy / "roombook").exists()
    assert cli._host_git(cli.load_settings()).resolve_commit(copy, "refs/heads/trunk")  # noqa: SLF001
    after = (project / "sentinel.toml").read_text()
    assert after.startswith(before.rstrip("\n")) and "[repos.room-book]" in after[len(before) - 1:]


@pytest.mark.parametrize(("repo_id", "packages", "reason"), [
    ("Bad ID", "roombook", "the ID must be"),
    ("../escape", "roombook", "the ID must be"),
    ("roombook-s01", "roombook", "already registered"),
    ("fine-id", "not a name!", "sentinel.toml refused the entry"),
])  # fmt: skip
def test_a_refused_registration_changes_nothing(
    project: Path, ready, tmp_path: Path, repo_id: str, packages: str, reason: str
) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    library = _library(tmp_path)
    before = (project / "sentinel.toml").read_bytes()
    result = runner.invoke(
        cli.app, ["setup"], input=_answers(str(library), repo_id, "", packages, "", ""),
    )  # fmt: skip
    assert "not registered" in result.output and reason in result.output, result.output
    assert (project / "sentinel.toml").read_bytes() == before
    sources = project / ".sentinel" / "sources"
    assert not sources.exists() or list(sources.iterdir()) == []
    load(project, tmp_path)  # the settings still load


def test_a_folder_that_is_no_repository_and_a_taken_source_folder_are_refused(
    project: Path, ready, tmp_path: Path
) -> None:
    settings = cli.load_settings()
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(ValueError, match="not a git repository"):
        cli.register_repository(settings, plain, "plain", description="", packages=(),
                                test_command="pytest")  # fmt: skip
    with pytest.raises(ValueError, match="not a folder"):
        cli.register_repository(settings, tmp_path / "missing", "missing", description="",
                                packages=(), test_command="pytest")  # fmt: skip
    taken = project / ".sentinel" / "sources" / "taken"
    taken.mkdir(parents=True)
    (taken / "keep.txt").write_text("the operator's own file")
    with pytest.raises(ValueError, match="exists already"):
        cli.register_repository(settings, _library(tmp_path), "taken", description="",
                                packages=(), test_command="pytest")  # fmt: skip
    assert (taken / "keep.txt").read_text() == "the operator's own file"


# --- Step 4: a first report -----------------------------------------------------------------------


def _fake_run(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    calls: list[tuple] = []

    def ingest_with(settings, file, repo, revision, profile):
        calls.append((Path(file), repo, revision, profile))
        return cli.IngestResult(exit_code=0, status="ended")

    monkeypatch.setattr(cli, "_ingest_with", ingest_with)
    return calls


def test_the_first_run_starts_only_after_a_yes(project: Path, ready, tmp_path, monkeypatch) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    calls = _fake_run(monkeypatch)
    report = tmp_path / "report.txt"
    report.write_text("Booking 2 nights costs the price of 1.\n")
    # No repository registered in this run: the ID is asked for. The default answer is no.
    declined = runner.invoke(cli.app, ["setup"], input=_answers("", str(report), "roombook-s01", ""))
    assert declined.exit_code == 0 and calls == []
    assert "not started" in declined.output and "at most $1.50" in declined.output
    started = runner.invoke(cli.app, ["setup"], input=_answers("", str(report), "roombook-s01", "y"))
    assert started.exit_code == 0, started.output
    assert calls == [(report, "roombook-s01", None, "judge")]


def test_no_run_is_offered_when_the_checks_do_not_pass(project: Path, ready, tmp_path, monkeypatch) -> None:
    calls = _fake_run(monkeypatch)
    result = runner.invoke(cli.app, ["setup"], input=_answers("", "", "anything", "y"))
    assert result.exit_code == 3 and calls == []
    assert "not offered" in result.output and "API key missing" in result.output


# --- Everything in one line -----------------------------------------------------------------------


def test_with_options_nothing_is_asked_and_the_run_starts(
    project: Path, ready, tmp_path: Path, monkeypatch
) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    calls = _fake_run(monkeypatch)
    library = _library(tmp_path)
    report = tmp_path / "report.txt"
    report.write_text("Booking 2 nights costs the price of 1.\n")
    result = runner.invoke(cli.app, [
        "setup", "--repository", str(library), "--description", "Books rooms",
        "--report", str(report), "--run",
    ], input="")  # fmt: skip  (no input at all: a question would stop the set-up)
    assert result.exit_code == 0, result.output
    assert "registered as room-book (branch trunk)" in result.output
    entry = load(project, tmp_path).repos["room-book"]
    assert entry.description == "Books rooms" and entry.packages == ("roombook",)
    assert calls == [(report, "room-book", None, "judge")]


def test_with_options_the_run_still_needs_a_yes_or_the_run_option(
    project: Path, ready, tmp_path: Path, monkeypatch
) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    calls = _fake_run(monkeypatch)
    report = tmp_path / "report.txt"
    report.write_text("x\n")
    args = ["setup", "--report", str(report), "--repo", "roombook-s01"]
    declined = runner.invoke(cli.app, args, input=_answers("", "n"))
    assert declined.exit_code == 0 and calls == [] and "not started" in declined.output
    accepted = runner.invoke(cli.app, [*args, "--run"], input=_answers(""))
    assert accepted.exit_code == 0 and calls == [(report, "roombook-s01", None, "judge")]


def test_a_repository_given_as_an_option_that_cannot_be_registered_ends_the_set_up(
    project: Path, ready, tmp_path: Path, monkeypatch
) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    calls = _fake_run(monkeypatch)
    result = runner.invoke(cli.app, ["setup", "--repository", str(tmp_path / "missing"),
                                     "--report", str(tmp_path / "r.txt"), "--run"], input="")  # fmt: skip
    assert result.exit_code == 2 and "not registered" in result.output and calls == []


def test_the_key_is_not_an_option() -> None:
    result = runner.invoke(cli.app, ["setup", "--help"])
    assert result.exit_code == 0
    assert "--key" not in result.output and "--api-key" not in result.output

