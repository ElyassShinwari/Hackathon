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



# --- A link or a name instead of a folder (decision L287) -----------------------------------------


@pytest.mark.parametrize(("typed", "url"), [
    ("https://github.com/octo-org/tiny_cart", "https://github.com/octo-org/tiny_cart.git"),
    ("https://github.com/octo-org/tiny_cart.git", "https://github.com/octo-org/tiny_cart.git"),
    ("https://github.com/octo-org/tiny_cart/", "https://github.com/octo-org/tiny_cart.git"),
    ("octo-org/tiny_cart", "https://github.com/octo-org/tiny_cart.git"),
    ("  octo-org/tiny.cart.git ", "https://github.com/octo-org/tiny.cart.git"),
])  # fmt: skip
def test_a_github_link_or_name_becomes_the_plain_https_address(typed: str, url: str) -> None:
    assert cli.repository_origin(typed) == url


@pytest.mark.parametrize("typed", [
    "https://gitlab.com/octo-org/tiny_cart",         # github.com only, as for the push
    "http://github.com/octo-org/tiny_cart",          # never in clear text
    "https://user:word@github.com/octo-org/tiny_cart",
    "https://github.com/octo-org/tiny_cart?tab=readme",
    "https://github.com/octo-org/tiny_cart/tree/main",
    "https://github.com.evil.example/octo-org/tiny_cart",
    "git@github.com:octo-org/tiny_cart.git",
    "ssh://git@github.com/octo-org/tiny_cart",
    "file:///etc",
    "no-such-folder-and-no-name",
    "../octo-org/tiny_cart",
    "",
])  # fmt: skip
def test_anything_else_is_not_a_repository(typed: str, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)  # so that no relative folder of that name exists
    with pytest.raises(ValueError):
        cli.repository_origin(typed)


def test_a_folder_that_exists_wins_over_the_short_name(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "octo-org" / "tiny_cart").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    assert cli.repository_origin("octo-org/tiny_cart") == (tmp_path / "octo-org" / "tiny_cart")


def test_the_github_clone_takes_only_the_credential_free_address(tmp_path: Path) -> None:
    """The wrapper's own check, and what it hands to git: `https` with the hardening of `_run`
    (no credential helper, no redirect, no proxy), bare, one branch, the address after
    `--end-of-options`. No network is used: `_run` is replaced."""
    from sentinel.hostgit import HostGit, HostGitError

    git = HostGit(tmp_path / "runner")
    for bad in ("https://gitlab.com/o/n.git", "http://github.com/o/n.git",
                "https://x:y@github.com/o/n.git", "https://github.com/o/n.git?x=1",
                "--upload-pack=touch /tmp/x", "https://github.com/o"):  # fmt: skip
        with pytest.raises(HostGitError):
            git.clone_bare_github(bad, tmp_path / "dest")
    seen: dict = {}

    def run(op, args, **kwargs):
        seen.update(op=op, args=list(args), **kwargs)

    git._run = run  # noqa: SLF001
    git.clone_bare_github("https://github.com/octo-org/tiny_cart.git", tmp_path / "dest")
    assert seen["protocol"] == "https" and seen["op"] == "clone"
    args = seen["args"]
    assert args[:2] == ["clone", "--bare"] and "--single-branch" in args and "--template=" in args
    assert args[args.index("--end-of-options") + 1] == "https://github.com/octo-org/tiny_cart.git"


def _github_from(monkeypatch: pytest.MonkeyPatch, library: Path) -> list[str]:
    """Stand in for the network: a GitHub clone copies `library` instead."""
    from sentinel.hostgit import HostGit

    asked: list[str] = []

    def clone_bare_github(self, url: str, dest: Path) -> None:
        asked.append(url)
        self.clone_bare(library, dest)

    monkeypatch.setattr(HostGit, "clone_bare_github", clone_bare_github)
    return asked


def test_a_repository_named_by_its_link_is_fetched_and_registered(
    project: Path, ready, tmp_path: Path, monkeypatch
) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    asked = _github_from(monkeypatch, _library(tmp_path))
    result = runner.invoke(
        cli.app, ["setup"],
        input=_answers("https://github.com/octo-org/Tiny_Cart", "", "A small cart", "", "", ""),
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert asked == ["https://github.com/octo-org/Tiny_Cart.git"]
    assert "registered as tiny_cart (branch trunk)" in result.output
    entry = load(project, tmp_path).repos["tiny_cart"]
    assert entry.packages == ("roombook",)  # read from the copy itself
    copy = project / ".sentinel" / "sources" / "tiny_cart"
    origin = (copy / "sentinel-setup-origin").read_text().strip()
    assert origin == "https://github.com/octo-org/Tiny_Cart.git"


def test_a_failed_fetch_registers_nothing(project: Path, ready, tmp_path: Path, monkeypatch) -> None:
    from sentinel.hostgit import HostGit, HostGitError

    def clone_bare_github(self, url: str, dest: Path) -> None:
        dest.mkdir(parents=True)
        (dest / "partial").write_text("x")
        raise HostGitError("no network")

    monkeypatch.setattr(HostGit, "clone_bare_github", clone_bare_github)
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    before = (project / "sentinel.toml").read_bytes()
    result = runner.invoke(cli.app, ["setup", "--repository", "octo-org/tiny_cart"], input="")
    assert result.exit_code == 2 and "not registered" in result.output
    assert "is it public" in result.output
    assert (project / "sentinel.toml").read_bytes() == before
    assert not (project / ".sentinel" / "sources" / "tiny_cart").exists()


# --- The same line again, for the next report -----------------------------------------------------


def test_the_same_line_runs_again_and_brings_the_copy_up_to_date(
    project: Path, ready, tmp_path: Path, monkeypatch
) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    calls = _fake_run(monkeypatch)
    library = _library(tmp_path)
    report = tmp_path / "report.txt"
    report.write_text("x\n")
    line = ["setup", "--repository", str(library), "--report", str(report), "--run"]
    first = runner.invoke(cli.app, line, input="")
    assert first.exit_code == 0 and "registered as room-book" in first.output
    table = (project / "sentinel.toml").read_bytes()
    copy = project / ".sentinel" / "sources" / "room-book"
    git = cli._host_git(cli.load_settings())  # noqa: SLF001
    old_head = git.resolve_commit(copy, "refs/heads/trunk")
    # The operator works on in the folder, then names it again for a new report.
    (library / "roombook" / "more.py").write_text("y = 2\n")
    for args in (["add", "-A"],
                 ["-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                  "commit", "-q", "-m", "two"]):  # fmt: skip
        assert subprocess.run(["git", "-C", str(library), *args], check=False).returncode == 0
    second = runner.invoke(cli.app, line, input="")
    assert second.exit_code == 0, second.output
    assert "room-book is registered already; its copy is brought up to date" in second.output
    assert (project / "sentinel.toml").read_bytes() == table  # no second table
    assert git.resolve_commit(copy, "refs/heads/trunk") != old_head
    assert calls == [(report, "room-book", None, "judge")] * 2


def test_an_id_that_belongs_to_another_repository_is_never_reused(
    project: Path, ready, tmp_path: Path, monkeypatch
) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    calls = _fake_run(monkeypatch)
    first = _library(tmp_path / "one")
    other = _library(tmp_path / "two")
    assert runner.invoke(cli.app, ["setup", "--repository", str(first)], input="\n").exit_code == 0
    copy = project / ".sentinel" / "sources" / "room-book"
    git = cli._host_git(cli.load_settings())  # noqa: SLF001
    head = git.resolve_commit(copy, "refs/heads/trunk")
    # Another folder under the same ID, and a fixture's ID that `setup` never made.
    for args in (["--repository", str(other), "--id", "room-book"],
                 ["--repository", str(other), "--id", "roombook-s01"]):  # fmt: skip
        result = runner.invoke(cli.app, ["setup", *args, "--report", "r.txt", "--run"], input="")
        assert result.exit_code == 2 and "already registered" in result.output, result.output
    assert git.resolve_commit(copy, "refs/heads/trunk") == head and calls == []


# --- From the independent review of the first version ---------------------------------------------


def test_a_read_only_settings_file_is_put_back_after_a_refused_entry(
    project: Path, ready, tmp_path: Path
) -> None:
    config = project / "sentinel.toml"
    config.chmod(0o444)
    before = config.read_bytes()
    settings = cli.load_settings()
    with pytest.raises(ValueError, match="refused the entry"):
        cli.register_repository(settings, _library(tmp_path), "fine-id", description="",
                                packages=("not a name!",), test_command="pytest")  # fmt: skip
    assert config.read_bytes() == before and stat.S_IMODE(config.stat().st_mode) == 0o444
    assert not (project / ".sentinel" / "sources" / "fine-id").exists()
    assert [p.name for p in project.iterdir() if ".tmp." in p.name] == []


@pytest.mark.parametrize("failure", [KeyboardInterrupt, RuntimeError])
def test_an_interrupt_during_the_copy_leaves_no_copy(
    project: Path, ready, tmp_path: Path, monkeypatch, failure
) -> None:
    from sentinel.hostgit import HostGit

    def clone_bare(self, source: Path, dest: Path) -> None:
        dest.mkdir(parents=True)
        (dest / "objects").mkdir()
        raise failure()

    monkeypatch.setattr(HostGit, "clone_bare", clone_bare)
    before = (project / "sentinel.toml").read_bytes()
    with pytest.raises(failure):
        cli.copy_repository(cli.load_settings(), _library(tmp_path), "fine-id")
    assert not (project / ".sentinel" / "sources" / "fine-id").exists()
    assert (project / "sentinel.toml").read_bytes() == before


def test_a_dangling_link_at_the_copy_place_is_refused(project: Path, ready, tmp_path: Path) -> None:
    sources = project / ".sentinel" / "sources"
    sources.mkdir(parents=True)
    outside = tmp_path / "outside"
    (sources / "fine-id").symlink_to(outside)
    with pytest.raises(ValueError, match="exists already"):
        cli.copy_repository(cli.load_settings(), _library(tmp_path), "fine-id")
    assert not outside.exists()


@pytest.mark.parametrize("odd", ["empty", "detached"])
def test_a_repository_without_a_usable_branch_leaves_nothing(
    project: Path, ready, tmp_path: Path, odd: str
) -> None:
    library = tmp_path / "odd"
    library.mkdir()

    def git(*args: str) -> None:
        assert subprocess.run(["git", "-C", str(library), *args], capture_output=True,
                              check=False).returncode == 0  # fmt: skip

    git("init", "-q", "-b", "trunk")
    if odd == "detached":
        (library / "a.txt").write_text("a\n")
        git("add", "-A")
        ident = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
        git(*ident, "commit", "-q", "-m", "one")
        (library / "a.txt").write_text("b\n")
        git(*ident, "commit", "-q", "-am", "two")
        git("checkout", "-q", "--detach", "HEAD~1")
    before = (project / "sentinel.toml").read_bytes()
    with pytest.raises(ValueError):
        cli.copy_repository(cli.load_settings(), library, "odd")
    assert not (project / ".sentinel" / "sources" / "odd").exists()
    assert (project / "sentinel.toml").read_bytes() == before


def test_an_unexpected_failure_while_storing_never_prints_what_it_says(
    project: Path, ready, monkeypatch
) -> None:
    key = placeholder()

    def explode(settings, value):
        raise RuntimeError(f"could not write {value}")

    monkeypatch.setattr(cli, "store_model_key", explode)
    result = runner.invoke(cli.app, ["setup"], input=_answers(key, "", ""))
    assert "not stored (RuntimeError)" in result.output and key not in result.output


@pytest.mark.parametrize("shape", ["$HOME{}", "=lead", "-lead", "a;b&c|d", "x" * 505])
def test_keys_with_shell_looking_characters_read_back_as_typed(
    project: Path, ready, tmp_path: Path, shape: str
) -> None:
    key = shape + "-" + placeholder()[:6]
    cli.store_model_key(cli.load_settings(), key)
    assert load(project, tmp_path).anthropic_api_key.get_secret_value() == key
    with pytest.raises(ValueError):
        cli.store_model_key(cli.load_settings(), "newline-at-the-end-of-key\n")


def test_no_option_starts_a_run_when_the_checks_do_not_pass(
    project: Path, ready, tmp_path: Path, monkeypatch
) -> None:
    calls = _fake_run(monkeypatch)  # no key in this project: doctor ends blocked
    report = tmp_path / "report.txt"
    report.write_text("x\n")
    result = runner.invoke(cli.app, ["setup", "--report", str(report), "--repo", "roombook-s01",
                                     "--run"], input=_answers("", ""))  # fmt: skip
    # Two questions are still asked (the key, a repository); both are left empty here.
    assert result.exit_code == 3 and calls == [] and "not offered" in result.output


# --- From the second review round -----------------------------------------------------------------


def test_stopping_at_a_later_question_leaves_no_copy_and_the_next_run_works(
    project: Path, ready, tmp_path: Path
) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    library = _library(tmp_path)
    before = (project / "sentinel.toml").read_bytes()
    # The path and the ID are answered; the input ends at the description question.
    stopped = runner.invoke(cli.app, ["setup"], input=_answers(str(library), "abc"))
    assert stopped.exit_code == 2 and "set-up stopped" in stopped.output
    assert not (project / ".sentinel" / "sources" / "abc").exists()
    assert (project / "sentinel.toml").read_bytes() == before
    again = runner.invoke(cli.app, ["setup"], input=_answers(str(library), "abc", "", "", "", ""))
    assert again.exit_code == 0 and "registered as abc" in again.output


def test_a_refresh_that_loses_the_registered_branch_runs_nothing(
    project: Path, ready, tmp_path: Path, monkeypatch
) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    calls = _fake_run(monkeypatch)
    library = _library(tmp_path)
    report = tmp_path / "report.txt"
    report.write_text("x\n")
    line = ["setup", "--repository", str(library), "--report", str(report), "--run"]
    assert runner.invoke(cli.app, line, input="").exit_code == 0 and len(calls) == 1
    done = subprocess.run(["git", "-C", str(library), "branch", "-m", "trunk", "renamed"],
                          check=False)  # fmt: skip
    assert done.returncode == 0
    result = runner.invoke(cli.app, line, input="")
    assert result.exit_code == 2, result.output
    assert "the branch trunk, which is no longer in your folder" in result.output
    assert len(calls) == 1  # no second run


def test_a_copy_is_reused_only_where_the_entry_reads_it(project: Path, ready, tmp_path: Path) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    library = _library(tmp_path)
    assert runner.invoke(cli.app, ["setup", "--repository", str(library)], input="\n").exit_code == 0
    config = project / "sentinel.toml"
    text = config.read_text()
    moved = text.replace('source = ".sentinel/sources/room-book"',
                         'source = ".sentinel/sources/roombook-s01"')  # fmt: skip
    assert moved != text
    config.write_text(moved)  # the operator pointed the entry at another folder by hand
    settings = cli.load_settings()
    assert cli.reuse_repository(settings, library.resolve(), "room-book") is None


def test_the_fetch_line_names_the_address(project: Path, ready, tmp_path: Path, monkeypatch) -> None:
    write_env(project, f"AI_API_KEY={placeholder()}\n")
    _github_from(monkeypatch, _library(tmp_path))
    result = runner.invoke(cli.app, ["setup", "--repository", "projects/myapp"], input="\n")
    assert "fetching https://github.com/projects/myapp.git" in result.output


def test_the_github_clone_goes_out_with_the_https_hardening(tmp_path: Path) -> None:
    """The real `_run`, with only the process start replaced: what git would be given."""
    from sentinel.hostgit import HostGit

    git = HostGit(tmp_path / "runner")
    seen: list[list[str]] = []

    def execute(op, argv, env, stdin, max_output, **kwargs):
        seen.append(list(argv))
        raise OSError("not started in this test")

    git._execute = execute  # noqa: SLF001
    with pytest.raises(OSError, match="not started"):
        git.clone_bare_github("https://github.com/octo-org/tiny_cart.git", tmp_path / "dest")
    (argv,) = seen
    for needed in ("protocol.https.allow=always", "credential.helper=",
                   "http.followRedirects=false", "http.sslVerify=true", "http.proxy=",
                   "--bare", "--single-branch", "--no-tags", "--end-of-options"):  # fmt: skip
        assert needed in argv, needed
    assert argv[-2:] == ["https://github.com/octo-org/tiny_cart.git", str(tmp_path / "dest")]

