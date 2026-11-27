# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The lead's configuration layer (P2-CFG): `.env` rules, fail-closed `sentinel.toml`, paths.

Every test builds its own project root in a temporary directory. No test reads the real
`.env` or the checkout's data directory; the `.env` files written here hold placeholder words
only (CLAUDE.md rule 2; 05 §1 rules 5 and 7).
"""

from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from sentinel.config import ConfigError, Settings, load_settings
from sentinel.domain.common import LIFETIME_CAP_USD, POL24_THRESHOLD

REPO_TOML = Path(__file__).resolve().parents[2] / "sentinel.toml"
SECRET_ENV_KEYS = (
    "ANTHROPIC_API_KEY",
    "GITHUB_TOKEN",
    "SENTINEL_DASHBOARD_TOKEN",
    "SENTINEL_AUDIT_KEY",
)


def _project(tmp_path: Path, toml_text: str | None = None) -> Path:
    root = tmp_path / "project"
    root.mkdir(parents=True)
    text = REPO_TOML.read_text(encoding="utf-8") if toml_text is None else toml_text
    (root / "sentinel.toml").write_text(text, encoding="utf-8")
    return root


def _environ(tmp_path: Path, **extra: str) -> dict[str, str]:
    return {"HOME": str(tmp_path / "home"), **extra}


def _env_file(path: Path, mode: int = 0o600, **values: str) -> Path:
    path.write_text("".join(f"{key}={value}\n" for key, value in values.items()))
    path.chmod(mode)
    return path


def _load(tmp_path: Path, toml_text: str | None = None, **extra: str) -> Settings:
    return load_settings(_project(tmp_path, toml_text), environ=_environ(tmp_path, **extra))


def _refused(tmp_path: Path, toml_text: str, *fragments: str) -> str:
    with pytest.raises(ConfigError) as caught:
        _load(tmp_path, toml_text)
    message = str(caught.value)
    for fragment in fragments:
        assert fragment in message, message
    return message


# --- .env ---------------------------------------------------------------------------------------


def test_missing_env_file_loads_with_secrets_absent(tmp_path: Path) -> None:
    settings = _load(tmp_path)
    assert settings.env_file == settings.project_root / ".env"
    assert settings.env_file_found is False
    assert settings.anthropic_api_key is None
    assert settings.github_token is None
    assert settings.dashboard_token is None
    assert settings.audit_key is None
    assert settings.redaction_values == ()


def test_env_values_are_secret_and_never_shown(tmp_path: Path) -> None:
    root = _project(tmp_path)
    values = {key: f"placeholder-{key.lower()}" for key in SECRET_ENV_KEYS}
    _env_file(root / ".env", **values)
    settings = load_settings(root, environ=_environ(tmp_path))
    assert settings.env_file_found is True
    fields = {
        "ANTHROPIC_API_KEY": settings.anthropic_api_key,
        "GITHUB_TOKEN": settings.github_token,
        "SENTINEL_DASHBOARD_TOKEN": settings.dashboard_token,
        "SENTINEL_AUDIT_KEY": settings.audit_key,
    }
    for key, secret in fields.items():
        assert isinstance(secret, SecretStr)
        assert secret.get_secret_value() == values[key]
    shown = repr(settings) + str(settings) + str(settings.model_dump(mode="json"))
    assert not any(value in shown for value in values.values())
    assert {s.get_secret_value() for s in settings.redaction_values} == set(values.values())


def test_empty_values_are_absent(tmp_path: Path) -> None:
    root = _project(tmp_path)
    _env_file(root / ".env", **dict.fromkeys(SECRET_ENV_KEYS, ""))
    settings = load_settings(root, environ=_environ(tmp_path))
    assert settings.env_file_found is True
    assert settings.anthropic_api_key is None
    assert settings.redaction_values == ()


def test_endpoint_and_other_credential_keys_are_ignored(tmp_path: Path) -> None:
    root = _project(tmp_path)
    _env_file(
        root / ".env",
        ANTHROPIC_BASE_URL="placeholder-url",
        ANTHROPIC_AUTH_TOKEN="placeholder-auth",
        ANTHROPIC_PROFILE="placeholder-profile",
    )
    settings = load_settings(root, environ=_environ(tmp_path))
    assert settings.anthropic_api_key is None
    dumped = settings.model_dump()
    assert not any("placeholder" in str(value) for value in dumped.values())
    # Still offered to the redactor (03 §11; 14 L142).
    assert {s.get_secret_value() for s in settings.redaction_values} == {
        "placeholder-url",
        "placeholder-auth",
        "placeholder-profile",
    }


def test_no_interpolation_from_the_process_environment(tmp_path: Path) -> None:
    root = _project(tmp_path)
    (root / ".env").write_text("ANTHROPIC_API_KEY=${HOME}\n")
    (root / ".env").chmod(0o600)
    settings = load_settings(root, environ=_environ(tmp_path))
    assert settings.anthropic_api_key is not None
    assert settings.anthropic_api_key.get_secret_value() == "${HOME}"


def test_named_env_file_with_mode_0600_is_read_in_place(tmp_path: Path) -> None:
    named = _env_file(tmp_path / "main.env", ANTHROPIC_API_KEY="placeholder-named")
    settings = _load(tmp_path, SENTINEL_ENV_FILE=str(named))
    assert settings.env_file == named
    assert settings.anthropic_api_key is not None
    assert settings.anthropic_api_key.get_secret_value() == "placeholder-named"


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604, 0o400, 0o700])
def test_named_env_file_with_another_mode_is_refused(tmp_path: Path, mode: int) -> None:
    named = _env_file(tmp_path / "main.env", mode=mode, ANTHROPIC_API_KEY="placeholder-mode")
    with pytest.raises(ConfigError) as caught:
        _load(tmp_path, SENTINEL_ENV_FILE=str(named))
    assert "0600" in str(caught.value)
    assert "placeholder-mode" not in str(caught.value)


def test_project_env_file_with_another_mode_is_refused(tmp_path: Path) -> None:
    # Safer reading (reported): the 0600 rule of L-F17 also applies to the project's `.env`.
    root = _project(tmp_path)
    _env_file(root / ".env", mode=0o644, ANTHROPIC_API_KEY="placeholder-default")
    with pytest.raises(ConfigError, match="0600"):
        load_settings(root, environ=_environ(tmp_path))


def test_named_env_file_must_be_absolute_existing_and_regular(tmp_path: Path) -> None:
    target = _env_file(tmp_path / "real.env", ANTHROPIC_API_KEY="placeholder-link")
    link = tmp_path / "link.env"
    link.symlink_to(target)
    directory = tmp_path / "dir.env"
    directory.mkdir()
    cases = {
        "relative.env": "absolute",
        "": "absolute",
        str(tmp_path / "missing.env"): "does not exist",
        str(link): "symlink",
        str(directory): "not a regular file",
    }
    for index, (value, fragment) in enumerate(cases.items()):
        case_dir = tmp_path / f"case{index}"
        case_dir.mkdir()
        with pytest.raises(ConfigError, match=fragment):
            _load(case_dir, SENTINEL_ENV_FILE=value)


def test_os_environ_is_unchanged_after_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    named = _env_file(
        tmp_path / "main.env", **{key: f"placeholder-{key.lower()}" for key in SECRET_ENV_KEYS}
    )
    for key in SECRET_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SENTINEL_ENV_FILE", str(named))
    before = dict(os.environ)
    settings = load_settings(_project(tmp_path))  # the real process environment
    assert settings.audit_key is not None
    assert dict(os.environ) == before
    assert not any(key in os.environ for key in SECRET_ENV_KEYS)


# --- sentinel.toml --------------------------------------------------------------------------


def test_committed_file_loads_and_matches_code_defaults(tmp_path: Path) -> None:
    committed = _load(tmp_path / "a")
    empty = _load(tmp_path / "b", "")
    for section in (
        "budget", "llm", "limits", "policy", "sandbox", "tools", "hostgit", "forge",
        "storage", "trace", "intake", "monitor",
    ):  # fmt: skip
        assert getattr(committed, section) == getattr(empty, section), section
    assert dict(committed.profiles) == dict(empty.profiles)
    assert committed.data_dir == committed.project_root / ".sentinel"
    assert empty.repos == {}


def test_registry_entry_becomes_argv_tuples(tmp_path: Path) -> None:
    settings = _load(tmp_path)
    entry = settings.repo("roombook-s01")
    assert entry.source == ".sentinel/sources/roombook-s01"
    assert entry.default_branch == "main"
    assert entry.test_command == ("pytest",)
    assert entry.lint_command == ("ruff", "check", "--no-cache", ".")
    assert settings.repo_source("roombook-s01") == (
        settings.project_root / ".sentinel" / "sources" / "roombook-s01"
    )
    with pytest.raises(ConfigError, match="not registered"):
        settings.repo("unknown")


def test_registry_source_defaults_and_repo_id_grammar(tmp_path: Path) -> None:
    entry = 'default_branch = "main"\ntest_command = "pytest"\nlint_command = "ruff check ."\n'
    settings = _load(tmp_path / "a", "[repos.demo-2]\n" + entry)
    assert settings.repo("demo-2").source == ".sentinel/sources/demo-2/"
    _refused(tmp_path / "b", '[repos."Bad.ID"]\n' + entry, "not a valid repository ID")
    _refused(
        tmp_path / "c",
        '[repos.demo]\nsource = ".sentinel/mirrors/demo"\n' + entry,
        "must not be a mirror",
    )
    _refused(tmp_path / "d", "[repos.demo]\n" + entry + "shell = true\n", "unknown key")


def test_lifetime_cap_can_be_lowered_but_never_raised(tmp_path: Path) -> None:
    assert _load(tmp_path / "a", "").budget.lifetime_usd == LIFETIME_CAP_USD
    assert _load(tmp_path / "b", "[budget]\nlifetime_usd = 50\n").budget.lifetime_usd == Decimal(
        "50"
    )
    for index, value in enumerate(("120.01", "150", "1e9")):
        _refused(
            tmp_path / f"c{index}", f"[budget]\nlifetime_usd = {value}\n", "lifetime cap", "$120"
        )
    _refused(tmp_path / "d", "[budget]\nlifetime_usd = 0\n", "budget.lifetime_usd")


def test_unknown_keys_are_refused(tmp_path: Path) -> None:
    cases = [
        'colour = "blue"\n',
        "[sandbox]\nnetwork = true\n",
        "[profiles.default]\nrun_usd = 1\n",  # incomplete profile: required keys missing
        "[extra]\nx = 1\n",
    ]
    _refused(tmp_path / "a", cases[0], "colour: unknown key, refused")
    _refused(tmp_path / "b", cases[1], "sandbox.network: unknown key, refused")
    _refused(tmp_path / "c", cases[2], "profiles.default")
    _refused(tmp_path / "d", cases[3], "extra: unknown key, refused")
    text = REPO_TOML.read_text().replace(
        "[profiles.judge.v6b]\n", "[profiles.judge.v6b]\ntemperature = 0\n"
    )
    _refused(tmp_path / "e", text, "profiles.judge.v6b.temperature: unknown key, refused")


def test_monitor_host_other_than_loopback_is_refused(tmp_path: Path) -> None:
    for index, host in enumerate(("0.0.0.0", "localhost", "::", "127.0.0.2")):
        _refused(tmp_path / f"h{index}", f'[monitor]\nhost = "{host}"\n', "127.0.0.1", "L104")
    settings = _load(tmp_path / "ok", '[monitor]\nhost = "127.0.0.1"\nport = 9000\n')
    assert settings.monitor_host == "127.0.0.1"
    assert settings.monitor.port == 9000
    _refused(tmp_path / "p", "[monitor]\nport = 80\n", "monitor.port")


def test_pol24_threshold_is_not_configurable(tmp_path: Path) -> None:
    assert _load(tmp_path / "a", "[policy]\npol24_threshold = 3\n").pol24_threshold == 3
    assert POL24_THRESHOLD == 3
    for index, value in enumerate(("2", "4", "0")):
        _refused(tmp_path / f"b{index}", f"[policy]\npol24_threshold = {value}\n", "L-E8")
    _refused(tmp_path / "c", '[policy]\npol24_counted_rules = ["POL-01"]\n', "L-E8")


def test_policy_limits_only_get_stricter(tmp_path: Path) -> None:
    settings = _load(tmp_path / "a", "[policy]\ndiff_max_files = 3\ndiff_max_changed_lines = 80\n")
    assert (settings.policy.diff_max_files, settings.policy.diff_max_changed_lines) == (3, 80)
    _refused(tmp_path / "b", "[policy]\ndiff_max_files = 6\n", "policy.diff_max_files")
    _refused(tmp_path / "c", "[policy]\ndiff_max_changed_lines = 121\n", "diff_max_changed_lines")


def test_out_of_range_and_wrong_types_are_refused(tmp_path: Path) -> None:
    cases = {
        "[limits]\nfix_turns = 0\n": "limits.fix_turns",
        "[limits]\nfix_turns = 2.5\n": "limits.fix_turns",
        "[limits]\nfinish_state_reprompts = 3\n": "limits.finish_state_reprompts",
        "[llm]\nmax_retries = 4\n": "llm.max_retries",
        "[llm]\nmax_retries = true\n": "llm.max_retries",
        "[sandbox]\nsuite_timeout_s = -1\n": "sandbox.suite_timeout_s",
        "[sandbox]\nsuite_timeout_s = nan\n": "sandbox.suite_timeout_s",
        '[sandbox]\nworktree_root = "relative/dir"\n': "absolute",
        "[storage]\nmax_event_bytes = 1048576\n[trace]\nmax_line_bytes = 4096\n": "max_line_bytes",
        '[forge]\nkind = "github"\n': "forge.kind",
    }
    for index, (text, fragment) in enumerate(cases.items()):
        _refused(tmp_path / f"c{index}", text, fragment)


def test_profiles_default_and_judge(tmp_path: Path) -> None:
    settings = _load(tmp_path)
    default, judge = settings.profile("default"), settings.profile("judge")
    assert (default.run_usd, default.day_usd) == (Decimal("2.0"), Decimal("40.0"))
    assert (judge.run_usd, judge.day_usd) == (Decimal("1.5"), Decimal("15.0"))
    assert judge.triage.model == "claude-haiku-5-5"
    assert judge.fixer.model == judge.reproducer.model == "claude-sonnet-5-5"
    assert judge.v6a.model == judge.v6b.model == "claude-opus-5-5"
    assert judge.role("fixer").effort == "medium"
    assert settings.host_day_usd == Decimal("40.0")
    with pytest.raises(ConfigError, match="unknown profile"):
        settings.profile("cheap")


def test_profile_rules_fail_closed(tmp_path: Path) -> None:
    text = REPO_TOML.read_text()
    judge_fixer = (
        '[profiles.judge.fixer]\nmodel = "claude-sonnet-5-5"\nfallback = "claude-opus-5-5"'
    )
    assert judge_fixer in text
    cases = {
        "scripted": (judge_fixer, '[profiles.judge.fixer]\nmodel = "scripted-model"\n'
                     'fallback = "claude-opus-5-5"'),
        "fallback": (judge_fixer, '[profiles.judge.fixer]\nmodel = "claude-sonnet-5-5"\n'
                     'fallback = "claude-haiku-5-5"'),
        "v6": ('[profiles.judge.v6a]\nmodel = "claude-opus-5-5"\nfallback = "claude-sonnet-5-5"',
               '[profiles.judge.v6a]\nmodel = "claude-sonnet-5-5"\nfallback = "claude-opus-5-5"'),
        "run above day": ("run_usd = 1.50", "run_usd = 16"),
        "day above lifetime": ("day_usd = 40.00", "day_usd = 121"),
    }  # fmt: skip
    for index, (old, new) in enumerate(cases.values()):
        assert old in text
        with pytest.raises(ConfigError):
            _load(tmp_path / f"c{index}", text.replace(old, new, 1))
    missing_judge = text[: text.index("[profiles.judge]")] + text[text.index("[llm]") :]
    _refused(tmp_path / "m", missing_judge, "missing judge")


def test_data_directory_and_its_fixed_subpaths(tmp_path: Path) -> None:
    settings = _load(tmp_path)
    data = settings.project_root / ".sentinel"
    assert settings.data_dir == data
    assert settings.stop_file == data / "STOP"
    assert settings.instance_id_file == data / "instance_id"
    assert settings.sources_dir == data / "sources"
    assert settings.mirrors_dir == data / "mirrors"
    assert settings.forge_dir == data / "forge"
    assert settings.sandbox_image_id_file == data / "sandbox" / "image_id"
    assert settings.hostgit_state_dir == data / "hostgit"
    assert not settings.worktree_root.is_relative_to(data)
    assert not data.exists()  # loading creates nothing


def test_data_directory_stays_git_ignored_and_below_the_root(tmp_path: Path) -> None:
    assert _load(tmp_path / "a", 'data_dir = ".sentinel/p5-1"\n').data_dir.name == "p5-1"
    for index, value in enumerate(("data", ".", "..", ".sentinel/../data", "src")):
        _refused(tmp_path / f"b{index}", f'data_dir = "{value}"\n', "data_dir")
    outside = tmp_path / "elsewhere"
    assert _load(tmp_path / "c", f'data_dir = "{outside}"\n').data_dir == outside


def test_worktree_root_must_be_outside_the_data_directory(tmp_path: Path) -> None:
    root = tmp_path / "w" / "project"
    _refused(tmp_path / "w", f'[sandbox]\nworktree_root = "{root / ".sentinel" / "wt"}"\n', "L126")
    chosen = tmp_path / "worktrees"
    assert _load(tmp_path / "ok", f'[sandbox]\nworktree_root = "{chosen}"\n').worktree_root == (
        chosen
    )


def test_host_level_directories_follow_xdg(tmp_path: Path) -> None:
    home = tmp_path / "home"
    settings = load_settings(_project(tmp_path / "a"), environ={"HOME": str(home)})
    assert settings.host_state_dir == home / ".local" / "state" / "sentinel"
    assert settings.host_cache_dir == home / ".cache" / "sentinel"
    state, cache = tmp_path / "state", tmp_path / "cache"
    settings = load_settings(
        _project(tmp_path / "b"),
        environ={"HOME": str(home), "XDG_STATE_HOME": str(state), "XDG_CACHE_HOME": str(cache)},
    )
    assert (settings.host_state_dir, settings.host_cache_dir) == (
        state / "sentinel",
        cache / "sentinel",
    )
    relative = load_settings(
        _project(tmp_path / "c"), environ={"HOME": str(home), "XDG_STATE_HOME": "rel"}
    )
    assert relative.host_state_dir == home / ".local" / "state" / "sentinel"


def test_settings_are_immutable(tmp_path: Path) -> None:
    settings = _load(tmp_path)
    with pytest.raises(ValidationError):
        settings.data_dir = tmp_path  # type: ignore[misc]
    with pytest.raises(ValidationError):
        settings.budget.lifetime_usd = Decimal("1")  # type: ignore[misc]
    with pytest.raises(TypeError):
        settings.repos["x"] = settings.repo("roombook-s01")  # type: ignore[index]
    with pytest.raises(TypeError):
        settings.profiles["x"] = settings.profile("judge")  # type: ignore[index]


def test_missing_or_broken_sentinel_toml_fails_closed(tmp_path: Path) -> None:
    root = tmp_path / "empty"
    root.mkdir()
    with pytest.raises(ConfigError, match="not found"):
        load_settings(root, environ=_environ(tmp_path))
    _refused(tmp_path / "bad", "[budget\nlifetime_usd = 1\n", "not valid TOML")
