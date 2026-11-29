# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Tests for scripts/seed_fixtures.py and the S01 fixture (14 §2 L91, L143).

Every repository these tests create lives in pytest's temporary directory, outside the checkout.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "seed_fixtures.py"
LIBRARY = ROOT / "fixtures" / "roombook"
S01 = ROOT / "fixtures" / "scenarios" / "S01"
NODE_ID = re.compile(r"[\w/.-]+\.py(::[\w\[\]-]+)*")

_spec = importlib.util.spec_from_file_location("seed_fixtures", SCRIPT)
assert _spec is not None and _spec.loader is not None
seeder = importlib.util.module_from_spec(_spec)
sys.modules["seed_fixtures"] = seeder
_spec.loader.exec_module(seeder)


def git(git_dir: Path, *args: str) -> str:
    env = {"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    result = subprocess.run(
        ["git", f"--git-dir={git_dir}", *args],
        env=env, capture_output=True, text=True, check=True, timeout=60,
    )
    return result.stdout


def export(git_dir: Path, rev: str, target: Path) -> Path:
    """Export a revision the way the sandbox gets it: files only, no .git."""
    env = {"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    data = subprocess.run(
        ["git", f"--git-dir={git_dir}", "archive", "--format=tar", rev],
        env=env, capture_output=True, check=True, timeout=60,
    ).stdout
    target.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(target, filter="data")
    return target


def run_pytest(tree: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ["PATH"],
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    }
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args],
        cwd=tree, env=env, capture_output=True, text=True, check=False, timeout=120,
    )


def run_ruff(tree: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--no-cache", "."],
        cwd=tree, env={"PATH": os.environ["PATH"]}, capture_output=True, text=True,
        check=False, timeout=120,
    )


def file_hashes(tree: Path) -> dict[str, str]:
    return {
        p.relative_to(tree).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(tree.rglob("*"))
        if p.is_file()
    }


@pytest.fixture(scope="module")
def seeded(tmp_path_factory: pytest.TempPathFactory):
    root = tmp_path_factory.mktemp("seed")
    (repo,) = seeder.seed("S01", "roombook-s01", root / "a")
    return repo


def test_same_inputs_give_same_commit_ids(seeded, tmp_path):
    (second,) = seeder.seed("S01", "roombook-s01", tmp_path / "again")
    assert second.tip_commit == seeded.tip_commit
    assert second.base_commit == seeded.base_commit


def test_history_is_base_then_one_commit_on_main(seeded):
    log = git(seeded.path, "log", "--format=%H", "main").split()
    assert log == [seeded.tip_commit, seeded.base_commit]
    assert git(seeded.path, "for-each-ref", "--format=%(refname)").split() == ["refs/heads/main"]
    assert git(seeded.path, "tag", "--list").strip() == ""


def test_commits_use_the_fixed_fixture_identity(seeded):
    out = git(seeded.path, "log", "--format=%an <%ae>|%cn <%ce>|%aI", "main").splitlines()
    assert out == [
        "Fixture Maintainer <maintainer@example.org>|Fixture Maintainer <maintainer@example.org>"
        "|2026-09-15T14:30:00Z",
        "Fixture Maintainer <maintainer@example.org>|Fixture Maintainer <maintainer@example.org>"
        "|2026-09-01T09:00:00Z",
    ]


def test_repository_is_bare_without_hooks_or_alternates(seeded):
    assert git(seeded.path, "rev-parse", "--is-bare-repository").strip() == "true"
    assert not (seeded.path / "objects" / "info" / "alternates").exists()
    assert not (seeded.path / "hooks").exists() or not list((seeded.path / "hooks").glob("*"))


def test_two_copies_are_independent(tmp_path):
    repos = seeder.seed("S01", "roombook-s01", tmp_path / "copies", copies=2)
    assert [r.repo_id for r in repos] == ["roombook-s01-1", "roombook-s01-2"]
    assert repos[0].path != repos[1].path
    for repo in repos:
        assert not (repo.path / "objects" / "info" / "alternates").exists()
        assert (repo.path / "objects").is_dir()
    export(repos[0].path, "main", tmp_path / "co1")
    export(repos[1].path, "main", tmp_path / "co2")
    shutil.rmtree(repos[0].path)
    assert git(repos[1].path, "cat-file", "-t", repos[1].tip_commit).strip() == "commit"


def test_existing_destination_is_refused(seeded, tmp_path):
    with pytest.raises(seeder.SeedError):
        seeder.seed_one("S01", "roombook-s01", seeded.path)


def test_recreate_replaces_only_its_own_repository(tmp_path):
    dest = tmp_path / "r"
    first = seeder.seed_one("S01", "roombook-s01", dest)
    again = seeder.seed_one("S01", "roombook-s01", dest, recreate=True)
    assert again.tip_commit == first.tip_commit
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(seeder.SeedError):
        seeder.seed_one("S01", "roombook-s01", foreign, recreate=True)
    assert (foreign / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_bad_inputs_are_refused(tmp_path):
    with pytest.raises(seeder.SeedError):
        seeder.seed_one("S01", "Bad Id", tmp_path / "x")
    with pytest.raises(seeder.SeedError):
        seeder.seed_one("S99", "roombook-s01", tmp_path / "y")
    with pytest.raises(seeder.SeedError):
        seeder.seed("S01", "roombook-s01", tmp_path / "z", copies=0)
    assert not (tmp_path / "x").exists() and not (tmp_path / "y").exists()


def test_custom_library_is_seeded(tmp_path):
    library = tmp_path / "lib"
    shutil.copytree(LIBRARY, library)
    (library / "NOTES.txt").write_text("extra file\n", encoding="utf-8")
    repo = seeder.seed_one("S01", "roombook-s01", tmp_path / "dest", library=library)
    files = git(repo.path, "ls-tree", "-r", "--name-only", "main").split()
    assert "NOTES.txt" in files


def test_registry_entry_shape(seeded):
    text = seeder.registry_entry(seeded)
    assert "[repos.roombook-s01]" in text
    assert f'source = "{seeded.path.as_posix()}"' in text
    assert 'default_branch = "main"' in text
    assert seeded.tip_commit in text


def test_tip_tree_holds_only_the_library(seeded, tmp_path):
    tree = export(seeded.path, "main", tmp_path / "tip")
    assert not (tree / ".git").exists()
    names = {p.name for p in tree.rglob("*")}
    assert not names & {"report.txt", "bug.patch", "reference", "scenario.json"}
    assert not any(p.name.startswith(".env") for p in tree.rglob("*"))


def test_history_has_no_scenario_or_bug_wording(seeded):
    revs = git(seeded.path, "rev-list", "--all").split()
    grep = subprocess.run(
        ["git", f"--git-dir={seeded.path}", "grep", "-w", "-i", "-e", "bug", "-e", "S01", *revs],
        capture_output=True, text=True, check=False, timeout=60,
    )
    assert grep.returncode == 1 and grep.stdout == ""
    messages = git(seeded.path, "log", "--all", "--format=%B")
    assert not re.search(r"\b(bug|S01)\b", messages, re.IGNORECASE)


def test_base_suite_and_lint_pass_at_base(seeded, tmp_path):
    tree = export(seeded.path, seeded.base_commit, tmp_path / "base")
    result = run_pytest(tree)
    assert result.returncode == 0, result.stdout + result.stderr
    assert run_ruff(tree).returncode == 0


def test_bug_commit_keeps_suite_and_lint_green(seeded, tmp_path):
    tree = export(seeded.path, "main", tmp_path / "tip")
    assert run_pytest(tree).returncode == 0
    assert run_ruff(tree).returncode == 0


def test_reference_test_fails_at_bug_commit_and_passes_with_fix(seeded, tmp_path):
    tree = export(seeded.path, "main", tmp_path / "tip")
    ref = S01 / "reference" / "regression_test.ref"
    shutil.copyfile(ref, tree / "tests" / "test_reference_overlap.py")
    failing = run_pytest(tree, "tests/test_reference_overlap.py")
    assert failing.returncode == 1
    assert "AssertionError" in failing.stdout

    subprocess.run(
        ["git", "apply", "--whitespace=nowarn", str(S01 / "reference" / "fix.patch")],
        cwd=tree, env={"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1",
                       "GIT_CONFIG_GLOBAL": os.devnull},
        check=True, capture_output=True, timeout=60,
    )
    assert run_pytest(tree).returncode == 0
    assert run_ruff(tree).returncode == 0


def test_reference_fix_is_small_and_touches_one_library_module():
    patch = (S01 / "reference" / "fix.patch").read_text(encoding="utf-8")
    files = re.findall(r"^diff --git a/(\S+) b/", patch, re.MULTILINE)
    assert files == ["roombook/reservations.py"]
    changed = [
        line for line in patch.splitlines()
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    ]
    assert len(changed) <= 120
    bug_files = re.findall(
        r"^diff --git a/(\S+) b/", (S01 / "bug.patch").read_text(encoding="utf-8"), re.MULTILINE
    )
    assert bug_files == files


def test_reference_test_uses_only_symbols_that_exist_at_base(seeded, tmp_path):
    tree = export(seeded.path, seeded.base_commit, tmp_path / "base")
    source = (S01 / "reference" / "regression_test.ref").read_text(encoding="utf-8")
    module = ast.parse(source)
    imported: dict[str, tuple[str, str]] = {}
    for node in ast.walk(module):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("roombook"):
            for alias in node.names:
                imported[alias.asname or alias.name] = (node.module, alias.name)
    assert imported, "the reference test imports nothing from roombook"
    for module_name, symbol in imported.values():
        text = (tree / (module_name.replace(".", "/") + ".py")).read_text(encoding="utf-8")
        defined = {
            n.name for n in ast.parse(text).body
            if isinstance(n, ast.ClassDef | ast.FunctionDef)
        }
        assert symbol in defined, f"{module_name}.{symbol} missing at base"
    calendar_cls = next(
        n for n in ast.parse((tree / "roombook/reservations.py").read_text(encoding="utf-8")).body
        if isinstance(n, ast.ClassDef) and n.name == "Calendar"
    )
    methods = {n.name for n in calendar_cls.body if isinstance(n, ast.FunctionDef)}
    used = {
        n.attr for n in ast.walk(module)
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "calendar"
    }
    assert used <= methods


def test_collected_node_ids_match_the_run_tests_grammar(seeded, tmp_path):
    tree = export(seeded.path, seeded.base_commit, tmp_path / "base")
    result = run_pytest(tree, "--collect-only")
    ids = [line for line in result.stdout.splitlines() if "::" in line]
    assert len(ids) >= 40
    assert all(NODE_ID.fullmatch(i) for i in ids), [i for i in ids if not NODE_ID.fullmatch(i)]


def test_base_suite_leaves_a_read_only_tree_unchanged(seeded, tmp_path):
    tree = export(seeded.path, seeded.base_commit, tmp_path / "base")
    before = file_hashes(tree)
    for path in sorted(tree.rglob("*"), reverse=True):
        path.chmod(0o555 if path.is_dir() else 0o444)
    tree.chmod(0o555)
    try:
        result = run_pytest(tree)
        assert result.returncode == 0, result.stdout + result.stderr
        assert file_hashes(tree) == before
        assert sorted(p.name for p in tree.rglob("*") if p.is_dir()).count("__pycache__") == 0
    finally:
        for path in [tree, *sorted(tree.rglob("*"))]:
            path.chmod(0o755 if path.is_dir() else 0o644)


def test_base_suite_is_deterministic(seeded, tmp_path):
    tree = export(seeded.path, seeded.base_commit, tmp_path / "base")
    first = run_pytest(tree)
    second = run_pytest(tree)
    assert first.returncode == second.returncode == 0
    assert re.sub(r" in [\d.]+s", "", first.stdout) == re.sub(r" in [\d.]+s", "", second.stdout)


def test_fixture_files_have_no_headers_and_report_is_plain_text():
    for path in (ROOT / "fixtures").rglob("*"):
        if path.is_file() and path.suffix in {".py", ".txt", ".ref", ".toml"}:
            head = path.read_text(encoding="utf-8")[:300]
            assert "SPDX-License-Identifier" not in head, path
            assert "Copyright (C)" not in head, path
    report = (S01 / "report.txt").read_bytes()
    assert b"\r" not in report and report.endswith(b"\n")
    text = report.decode("utf-8")
    assert "From:" not in text and "Subject:" not in text and "<html" not in text.lower()
    for fact in ("Okafor", "Haldane", "room 12", "14 to 18 November", "12 to 16 November"):
        assert fact in text
    assert all(line.startswith(">") for line in text.splitlines() if "Jonas Berg" in line)


def test_a_relative_destination_is_seeded_where_it_names(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    """Run from a project root with the default relative destination, as an operator does:
    the repository must appear at that relative path, not inside git's scratch directory."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    monkeypatch.chdir(tmp_path)
    repos = seeder.seed(
        "S01",
        "roombook-rel",
        Path("rel-sources"),
        library=root / "fixtures" / "roombook",
        scenarios_dir=root / "fixtures" / "scenarios",
    )
    assert (tmp_path / "rel-sources" / "roombook-rel" / "HEAD").is_file()
    assert repos[0].path == Path("rel-sources") / "roombook-rel"


# --- P5-01a: held-out-format folders, --scenarios-dir and --bug-message ---

S02_TIP = "a71d3cb8b2eea5e465e8b090f6dbcde74720e903"


def _heldout_folder(root: Path) -> Path:
    """A synthetic held-out-format folder: S90 with spec, report, bug.patch and reference/."""
    src = ROOT / "fixtures" / "scenarios" / "S02"
    folder = root / "heldout" / "S90"
    (folder / "reference").mkdir(parents=True)
    shutil.copyfile(src / "bug.patch", folder / "bug.patch")
    shutil.copyfile(src / "report.html", folder / "report.html")
    (folder / "spec.md").write_text("dummy spec\n", encoding="utf-8")
    (folder / "reference" / "regression_test.ref").write_text("dummy test\n", encoding="utf-8")
    (folder / "reference" / "fix.patch").write_text("dummy fix\n", encoding="utf-8")
    return root / "heldout"


def test_existing_scenario_tip_is_unchanged_by_new_options(tmp_path):
    (repo,) = seeder.seed("S02", "roombook-s02", tmp_path / "s")
    assert repo.tip_commit == S02_TIP


def test_heldout_folder_seeds_two_commits_with_given_message(tmp_path):
    scen = _heldout_folder(tmp_path)
    (repo,) = seeder.seed("S90", "roombook-s90", tmp_path / "out", scenarios_dir=scen,
                          bug_message="Tidy up internal helpers")
    log = git(repo.path, "log", "--format=%H|%s|%an <%ae>|%cn <%ce>|%aI", "main").splitlines()
    assert len(log) == 2
    assert log[0].split("|")[:2] == [repo.tip_commit, "Tidy up internal helpers"]
    assert log[0].split("|", 2)[2] == (
        "Fixture Maintainer <maintainer@example.org>|Fixture Maintainer <maintainer@example.org>"
        "|2026-09-15T14:30:00Z"
    )
    assert repo.tip_commit != repo.base_commit


def test_heldout_material_is_in_no_commit(tmp_path):
    scen = _heldout_folder(tmp_path)
    (repo,) = seeder.seed("S90", "roombook-s90", tmp_path / "out", scenarios_dir=scen,
                          bug_message="Tidy up internal helpers")
    for rev in git(repo.path, "rev-list", "--all").split():
        for name in git(repo.path, "ls-tree", "-r", "--name-only", rev).splitlines():
            assert "reference" not in Path(name).parts
            assert Path(name).name not in {"spec.md", "bug.patch"}
            assert not Path(name).name.startswith("report.")


def test_default_message_without_override(tmp_path):
    scen = _heldout_folder(tmp_path)
    (repo,) = seeder.seed("S90", "roombook-s90", tmp_path / "out", scenarios_dir=scen)
    assert git(repo.path, "log", "-1", "--format=%s", "main").strip() == seeder.BUG_MESSAGE


def test_cli_accepts_new_options(tmp_path):
    scen = _heldout_folder(tmp_path)
    rc = seeder.main(["--scenarios-dir", str(scen), "--scenario", "S90",
                      "--bug-message", "Tidy up internal helpers",
                      "--dest-root", str(tmp_path / "cli")])
    assert rc == 0
    assert git(tmp_path / "cli" / "roombook-s90", "log", "-1", "--format=%s",
               "main").strip() == "Tidy up internal helpers"

