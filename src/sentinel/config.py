# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The lead's configuration layer: one immutable `Settings` object for every component.

Sources: 03 §10, §11; 13 §2 L6, L24, L25, L34, L40, L44, L45; 14 §2 L92, L104, L125, L126,
L141, L155, L170, L181, L183, L194; 15 L-E8, L-F17; 16 L-I22. Only the lead edits this file and
`sentinel.toml` (L25); other tasks request keys in their PR descriptions.

Rules this module keeps:
- `.env` is read from the project root, or from the absolute path in `SENTINEL_ENV_FILE`
  (L-F17). Either file must be a regular file (not a symlink) owned by this user with mode
  0600. Values are parsed with `dotenv_values()` from the bytes already read, without
  interpolation, and never enter `os.environ` (L34). No secret is ever logged, printed or put
  in an error message; secrets are exposed only as `SecretStr`.
- `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN` and `ANTHROPIC_PROFILE` are ignored as
  settings (L34). Their values, like every other `.env` value, are still offered to the
  redactor through `Settings.redaction_values` (03 §11; 14 L142).
- `sentinel.toml` is parsed with `tomllib` and fails closed: an unknown key, a wrong type or an
  out-of-range value fails the load with a message that names the key (L25).
- Fixed values stay in code: the 127.0.0.1 host (L104), the POL-24 threshold and counted rules
  (L-E8), the lifetime cap (L194; lowerable, never raisable), the data-directory subpaths.

Numbers marked "planning default" in `sentinel.toml` are initial settings, re-set from
measurements and never reported as measured (16 L-I22).
"""

from __future__ import annotations

import io
import os
import pwd
import re
import stat
import tempfile
import tomllib
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Annotated, Any, Final, Literal, Self
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_serializer,
    field_validator,
    model_validator,
)

from sentinel.domain.common import (
    INSTANCE_ID_FILE,
    LIFETIME_CAP_USD,
    POL24_COUNTED_RULES,
    POL24_THRESHOLD,
    STOP_FILE,
)
from sentinel.domain.grammars import GITHUB_LOGIN_RE, PROFILE_RE, REPO_ID_RE, matches
from sentinel.domain.registry import RepoEntry, default_source

__all__ = [
    "load_stop_settings",
    "CONFIG_FILE_NAME",
    "ENV_FILE_NAME",
    "ENV_FILE_VARIABLE",
    "MONITOR_HOST",
    "ConfigError",
    "Settings",
    "load_settings",
]

#: The committed configuration file, at the project root (03 §11).
CONFIG_FILE_NAME: Final = "sentinel.toml"
#: The secrets file, at the project root unless `SENTINEL_ENV_FILE` names another (L-F17).
ENV_FILE_NAME: Final = ".env"
#: Process-environment variable naming an absolute `.env` path (15 L-F17).
ENV_FILE_VARIABLE: Final = "SENTINEL_ENV_FILE"
#: The dashboard host, fixed in code; only the port is configurable (14 L104).
MONITOR_HOST: Final = "127.0.0.1"
#: The default data directory, relative to the project root (03 §10; 13 §2 L6).
DEFAULT_DATA_DIR: Final = ".sentinel"

#: L285: the name of the model API key in `.env` that does not name a provider. It fills the
#: same setting as `ANTHROPIC_API_KEY`, which is still read; both set and different is refused.
AI_KEY_NAME: Final = "AI_API_KEY"
#: The model endpoint unless `[llm] base_url` names another (13 §2 L34; L285). The same value
#: as `sentinel.llm.request.API_BASE_URL`.
DEFAULT_LLM_BASE_URL: Final = "https://api.anthropic.com"
#: The path of a model endpoint: plain characters only, no empty segment and no `.` or `..`
#: segment (a URL parser would resolve those, and the adapter compares the path as written).
_PLAIN_PATH_RE: Final = re.compile(r"(?:/(?!\.{1,2}(?:/|$))[A-Za-z0-9._~-]+)*/?")
#: Hosts for which a plain-`http` model endpoint is accepted: this computer only.
_LOOPBACK_HOSTS: Final = frozenset({"127.0.0.1", "localhost", "::1"})

#: `.env` keys that are settings. Everything else in `.env` is only offered to the redactor.
_SECRET_KEYS: Final = {
    "ANTHROPIC_API_KEY": "anthropic_api_key",
    "GITHUB_TOKEN": "github_token",
    "SENTINEL_DASHBOARD_TOKEN": "dashboard_token",
    "SENTINEL_AUDIT_KEY": "audit_key",
}
#: Never read as settings (L34): the SDK would otherwise use another endpoint or credential.
IGNORED_ENV_KEYS: Final = frozenset(
    {"ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"}
)
#: A `.env` larger than this is refused unread; it holds four short values.
_MAX_ENV_BYTES: Final = 64 * 1024

#: Model IDs from 12 §1, without a date suffix. A scripted or unknown model never loads: a
#: profile may name one of these, or a model the operator declared with its prices under
#: `[llm.models]` (L285); `load_settings` refuses every other name.
ModelId = Literal["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
#: A model name as a profile or `[llm.models]` writes it.
ModelName = Annotated[
    str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$")
]
#: The one client-side fallback per model (13 §2 L41): Haiku → Sonnet; Sonnet ⇄ Opus.
FALLBACK_OF: Final[Mapping[str, str]] = MappingProxyType(
    {
        "claude-haiku-5-5": "claude-sonnet-5-5",
        "claude-sonnet-5-5": "claude-opus-5-5",
        "claude-opus-5-5": "claude-sonnet-5-5",
    }
)
Effort = Literal["low", "medium", "high", "xhigh", "max"]
#: The P0 model roles (03 §7; 09 §3). Every profile sets each of them.
ROLES: Final = ("triage", "reproducer", "fixer", "v6a", "v6b")
#: The two profiles every configuration must define (03 §11; 13 §2 L44, L45).
REQUIRED_PROFILES: Final = ("default", "judge")

KIB: Final = 1024
MIB: Final = 1024 * 1024


class ConfigError(Exception):
    """The configuration could not be loaded. The message names the file and key, never a
    secret value."""


def _to_usd(value: Any) -> Any:
    # TOML gives int or float; floats go through their shortest repr so 1.50 is Decimal("1.5").
    if isinstance(value, bool):
        raise ValueError("a USD amount is a number")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("a USD amount is a finite number")
        return Decimal(repr(value))
    if isinstance(value, Decimal):
        return value
    raise ValueError("a USD amount is a number")


#: A positive USD amount, read from a TOML number.
PositiveUsd = Annotated[Decimal, BeforeValidator(_to_usd), Field(gt=0)]
#: Timeouts in seconds; no section allows more than 30 minutes.
Seconds = Annotated[float, Field(gt=0, le=1800, allow_inf_nan=False)]


class _Section(BaseModel):
    """Closed, immutable and strict: unknown keys, wrong types and booleans-as-numbers fail."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, validate_default=True)


def _string_tuple(value: Any) -> Any:
    # TOML gives a list; the strict section accepts only a tuple of strings.
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return tuple(value)
    return value


# --- Models and profiles (03 §7, §11; 09 §3; 13 §2 L40-L45; 14 L194) --------------------------


class RoleSettings(_Section):
    """Per-role model call settings: model, fallback, effort, `max_tokens`, timeout (03 §11)."""

    model: ModelName
    #: A built-in model: its L41 partner. A declared model (L285): any known model, itself
    #: included (then there is no second model to fall back to).
    fallback: ModelName
    effort: Effort
    #: Thinking counts inside it (12 §1, §4). At most the 128K synchronous output limit.
    max_tokens: int = Field(ge=1, le=128_000)
    #: Per-attempt timeout (L40: 600 s, the SDK default). Every call streams (fixed in code).
    timeout_s: Annotated[float, Field(gt=0, le=600, allow_inf_nan=False)]

    @model_validator(mode="after")
    def _fallback_pair(self) -> Self:
        if self.model in FALLBACK_OF and self.fallback != FALLBACK_OF[self.model]:
            raise ValueError(
                f"fallback of {self.model} must be {FALLBACK_OF[self.model]} (13 §2 L41)"
            )
        return self


class ProfileSettings(_Section):
    """One profile: per-run and per-day USD caps and every P0 role. All keys are required."""

    run_usd: PositiveUsd
    day_usd: PositiveUsd
    triage: RoleSettings
    reproducer: RoleSettings
    fixer: RoleSettings
    v6a: RoleSettings
    v6b: RoleSettings

    @model_validator(mode="after")
    def _caps_and_review(self) -> Self:
        if self.run_usd > self.day_usd:
            raise ValueError("run_usd must not exceed day_usd")
        if self.day_usd > LIFETIME_CAP_USD:
            # 14 L194: no profile cap may exceed the lifetime cap.
            raise ValueError(f"day_usd must not exceed the ${LIFETIME_CAP_USD} lifetime cap")
        for review in (self.v6a.model, self.v6b.model):
            # 03 §7; 13 §2 L44: a cheaper model is never used where a safety review is needed.
            # L285: of the built-in models only Opus; a model the operator declared for another
            # endpoint is the operator's own choice (it cannot be ranked here).
            if review in FALLBACK_OF and review != "claude-opus-5-5":
                raise ValueError("v6a and v6b use claude-opus-5-5 (03 §7; 13 §2 L44)")
        return self

    def role(self, name: str) -> RoleSettings:
        if name not in ROLES:
            raise ConfigError(f"unknown model role {name!r}; roles are {', '.join(ROLES)}")
        return getattr(self, name)


class BudgetSettings(_Section):
    #: Host-wide lifetime cap (D19; 14 L194). Lower than $120 is accepted; higher fails load.
    lifetime_usd: PositiveUsd = LIFETIME_CAP_USD

    @field_validator("lifetime_usd")
    @classmethod
    def _not_above_cap(cls, value: Decimal) -> Decimal:
        if value > LIFETIME_CAP_USD:
            raise ValueError(
                f"{value} is above the lifetime cap of ${LIFETIME_CAP_USD} (D19; 14 L194); "
                "only a lower value is accepted"
            )
        return value


class DeclaredModel(_Section):
    """L285: a model of another endpoint, declared by the operator with its prices in USD per
    million tokens. No price, no call: the cost limits need them (fail closed). A cache price
    that is left out is taken on the dear side (`sentinel.llm.pricing.custom_prices`)."""

    input_usd_per_mtok: PositiveUsd
    output_usd_per_mtok: PositiveUsd
    cache_read_usd_per_mtok: PositiveUsd | None = None
    cache_write_usd_per_mtok: PositiveUsd | None = None


def _check_base_url(value: str) -> str:
    """L285: `https` only, or `http` to this computer; no credentials, query or fragment."""
    if not value.isascii() or any(ch.isspace() or ord(ch) < 0x21 or ord(ch) == 0x7F for ch in value):
        raise ValueError("base_url holds a space, a control or a non-ASCII character")
    try:
        parts = urlsplit(value)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise ValueError("base_url is not a valid URL") from None
    if parts.scheme not in ("https", "http") or not host:
        raise ValueError("base_url must be an https:// URL with a host")
    if parts.scheme == "http" and host not in _LOOPBACK_HOSTS:
        raise ValueError("base_url may use http:// only for 127.0.0.1, localhost or [::1]")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ValueError("base_url must not hold credentials; the key belongs in .env")
    if parts.query or parts.fragment or "?" in value or "#" in value:
        raise ValueError("base_url must not hold a query or a fragment")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("base_url has an invalid port")
    if not _PLAIN_PATH_RE.fullmatch(parts.path):
        # Only characters every URL parser reads the same way, so the adapter can compare the
        # SDK client's path with this one character by character.
        raise ValueError("base_url path may hold only letters, digits, . _ ~ - and /")
    return value.rstrip("/")


class LlmSettings(_Section):
    """Retry layer of the model client (03 §5; 13 §2 L37, L40). SDK `max_retries` stays 0.

    L285: `base_url` is the model endpoint (the fixed Anthropic endpoint unless set here), and
    `models` declares the models of another endpoint with their prices. Both are read from
    `sentinel.toml` only, never from `.env`, the process environment or repository text."""

    max_retries: int = Field(default=3, ge=0, le=3)
    backoff_initial_s: Annotated[float, Field(gt=0, le=30, allow_inf_nan=False)] = 1.0
    backoff_max_s: Annotated[float, Field(gt=0, le=300, allow_inf_nan=False)] = 30.0
    base_url: Annotated[str, Field(min_length=1, max_length=2048), AfterValidator(_check_base_url)] = DEFAULT_LLM_BASE_URL  # fmt: skip
    models: dict[ModelName, DeclaredModel] = Field(default_factory=dict, max_length=64)

    @model_validator(mode="after")
    def _order(self) -> Self:
        if self.backoff_max_s < self.backoff_initial_s:
            raise ValueError("backoff_max_s must not be below backoff_initial_s")
        clash = sorted(set(self.models) & set(FALLBACK_OF))
        if clash:
            raise ValueError(
                "models: a built-in model's prices cannot be replaced: " + ", ".join(clash)
            )
        return self


class LoopLimits(_Section):
    """Bounded tool loop (03 §5; 09 §5, §6; REG Q4; 13 §4 P2-08 item 4)."""

    reproduce_turns: int = Field(default=12, ge=1, le=40)
    fix_turns: int = Field(default=20, ge=1, le=40)
    #: N: reproduce attempts, each a fresh conversation.
    reproduce_attempts: int = Field(default=2, ge=1, le=5)
    #: K: fix attempts across FIXING ⇄ VERIFYING.
    fix_attempts: int = Field(default=3, ge=1, le=5)
    consecutive_tool_errors: int = Field(default=3, ge=1, le=10)
    #: Re-prompts for a missing or schema-invalid `finish_state` (03 §5: at most 2).
    finish_state_reprompts: int = Field(default=2, ge=0, le=2)
    #: Guard rejections returned as `finish_state` results per attempt (03 §5: at most 2).
    guard_rejections: int = Field(default=2, ge=0, le=2)


class PolicySettings(_Section):
    """Policy parameters. A configuration can only make a default stricter (13 §2 L24)."""

    #: POL-08 (04 §4.2): at most 5 files and 120 changed lines; lower values only.
    diff_max_files: int = Field(default=5, ge=1, le=5)
    diff_max_changed_lines: int = Field(default=120, ge=1, le=120)
    #: Shown, not configurable (15 L-E8): any value other than the code constant fails load.
    pol24_threshold: int = POL24_THRESHOLD
    pol24_counted_rules: tuple[str, ...] = tuple(sorted(POL24_COUNTED_RULES))
    #: POL-20 (16 L-I8; P4-01): the action kinds that need an approval. Empty, the planning
    #: default, keeps POL-20 off; an unknown kind fails load (a typo never drops an approval).
    approval_kinds: Annotated[tuple[str, ...], BeforeValidator(_string_tuple)] = ()
    #: POL-06 and POL-07 additions (P4-01; 13 §2 L24: a configuration can only add; a negation
    #: or a malformed glob fails load). Planning default: none.
    protected_paths_extra: Annotated[tuple[str, ...], BeforeValidator(_string_tuple)] = ()
    sensitive_globs_extra: Annotated[tuple[str, ...], BeforeValidator(_string_tuple)] = ()

    @field_validator("approval_kinds")
    @classmethod
    def _known_kinds(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        from sentinel.policy.approval import ApprovalConfig

        ApprovalConfig(frozenset(value))  # raises for an unknown kind (fail closed)
        return value

    @field_validator("protected_paths_extra", "sensitive_globs_extra")
    @classmethod
    def _add_only(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        from sentinel.policy.write_rules import extra_patterns

        extra_patterns(value)  # raises for a negation or a malformed glob (L24)
        return value

    @field_validator("pol24_threshold")
    @classmethod
    def _fixed_threshold(cls, value: int) -> int:
        if value != POL24_THRESHOLD:
            raise ValueError(
                f"the POL-24 threshold is the code constant {POL24_THRESHOLD} and is not "
                "configurable (REG D14b; 15 L-E8)"
            )
        return value

    @field_validator("pol24_counted_rules", mode="before")
    @classmethod
    def _fixed_rules(cls, value: Any) -> Any:
        if not isinstance(value, (list, tuple)) or frozenset(value) != POL24_COUNTED_RULES:
            raise ValueError(
                "the POL-24 counted rules are a code constant and are not configurable "
                "(REG D14b; 15 L-E8)"
            )
        return tuple(sorted(value))


class SandboxSettings(_Section):
    """Container limits and timeouts (03 §8; 14 L126; 16 L-I22; brief A P2-05 proposals).
    The flags themselves are fixed in code (03 §8)."""

    pids_limit: int = Field(default=256, ge=16, le=4096)
    #: Swap is set equal to memory in code, so the limit is a real bound.
    memory_mib: int = Field(default=1024, ge=128, le=16_384)
    cpus: Annotated[float, Field(gt=0, le=16, allow_inf_nan=False)] = 1.0
    tmp_tmpfs_mib: int = Field(default=256, ge=1, le=4096)
    home_tmpfs_mib: int = Field(default=64, ge=1, le=4096)
    #: `run_tests`, the V1 re-run and V2 (03 §6: 120 s).
    targeted_timeout_s: Seconds = 120.0
    #: V3, the full suite (L-I22: 300 s).
    suite_timeout_s: Seconds = 300.0
    #: V4, lint (L-I22: 120 s).
    lint_timeout_s: Seconds = 120.0
    #: Captured output per stream, head and tail (L128: memory bounds, cut at line breaks).
    capture_head_bytes: int = Field(default=256 * KIB, ge=KIB, le=16 * MIB)
    capture_tail_bytes: int = Field(default=256 * KIB, ge=KIB, le=16 * MIB)
    docker_call_timeout_s: Annotated[float, Field(gt=0, le=120, allow_inf_nan=False)] = 10.0
    container_start_timeout_s: Annotated[float, Field(gt=0, le=300, allow_inf_nan=False)] = 30.0
    #: Root of the per-run worktrees (L126). Absent: the system temporary directory. Must be an
    #: absolute path outside the data directory.
    worktree_root: str | None = Field(default=None, min_length=1, max_length=4096)
    keep_worktree_on_failure: bool = False
    #: Cap on the bytes of one materialised tree (REG T-19).
    max_tree_bytes: int = Field(default=64 * MIB, ge=MIB, le=1024 * MIB)


class ToolSettings(_Section):
    """Repository-tool caps and timeouts (03 §6; brief A P2-06b proposals). `run_tests` uses
    `sandbox.targeted_timeout_s`."""

    repo_read_max_lines: int = Field(default=400, ge=1, le=10_000)
    repo_read_max_bytes: int = Field(default=256 * KIB, ge=KIB, le=16 * MIB)
    repo_list_max_entries: int = Field(default=500, ge=1, le=10_000)
    repo_search_max_hits: int = Field(default=100, ge=1, le=10_000)
    repo_search_max_file_bytes: int = Field(default=MIB, ge=KIB, le=64 * MIB)
    #: Commits per `git_history` list; `HEAD~N` itself stops at 50 (04 §4.4).
    git_history_max_commits: int = Field(default=20, ge=1, le=50)
    git_history_max_files: int = Field(default=50, ge=1, le=1000)
    git_history_max_bytes: int = Field(default=256 * KIB, ge=KIB, le=16 * MIB)
    write_max_bytes: int = Field(default=64 * KIB, ge=KIB, le=16 * MIB)
    run_write_max_bytes: int = Field(default=256 * KIB, ge=KIB, le=64 * MIB)
    read_work_item_timeout_s: Seconds = 5.0
    repo_list_timeout_s: Seconds = 5.0
    repo_read_timeout_s: Seconds = 5.0
    repo_search_timeout_s: Seconds = 10.0
    git_history_timeout_s: Seconds = 10.0
    write_new_test_timeout_s: Seconds = 5.0
    edit_source_timeout_s: Seconds = 5.0
    #: The gate's cap on model-facing tool-result text (14 L208 item 7: 24000; the gate refuses
    #: less than 1000).
    result_max_chars: int = Field(default=24_000, ge=1000, le=200_000)

    @model_validator(mode="after")
    def _write_caps(self) -> Self:
        if self.write_max_bytes > self.run_write_max_bytes:
            raise ValueError("write_max_bytes must not exceed run_write_max_bytes")
        return self


class HostGitSettings(_Section):
    #: Per host-git call (L-I22: 30 s); the runner itself allows at most 600 s.
    timeout_s: Annotated[float, Field(gt=0, le=600, allow_inf_nan=False)] = 30.0


class ForgeSettings(_Section):
    #: The local forge unless this says "github" (P3-04; 03 §9, §11). The GitHub forge is used
    #: only with `[github]` complete AND a `GITHUB_TOKEN` in `.env` (P3-INT; 00 §7 H3); the
    #: token is checked when a run is wired, so `doctor` still reports it missing.
    kind: Literal["local", "github"] = "local"
    #: Local push (L-I22: 60 s).
    push_timeout_s: Seconds = 60.0
    #: POL-12 check 9 (P4-01): branches no PR may target, as globs, added to each repository's
    #: default branch (13 §2 L24: add-only). Planning default: none.
    protected_branches: Annotated[tuple[str, ...], BeforeValidator(_string_tuple)] = ()
    #: POL-12 check 8 (P4-01; L-I22): PRs per hour on this forge. Absent: the planning default
    #: (5 on GitHub, 60 on the local forge); a value can only lower it.
    pr_rate_limit_per_hour: int | None = Field(default=None, ge=1, le=60)
    #: The PROPOSING retry layer (P4-05; L-I21, L-I22, L240): planning defaults. At most 3
    #: retries, 1 s doubling to a 30 s cap; the cap also bounds an accepted `retry-after`, so it
    #: can only be lowered.
    retry_max_retries: int = Field(default=3, ge=0, le=3)
    retry_backoff_initial_s: Annotated[float, Field(gt=0, le=30, allow_inf_nan=False)] = 1.0
    retry_backoff_max_s: Annotated[float, Field(gt=0, le=30, allow_inf_nan=False)] = 30.0

    @field_validator("protected_branches")
    @classmethod
    def _branch_globs(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for pattern in value:
            if (not pattern.strip() or len(pattern) > 200 or pattern.lstrip().startswith("!")
                    or any(ord(c) < 0x20 or ord(c) == 0x7F for c in pattern)):
                raise ValueError(
                    "a protected branch is a short, printable glob; a configuration can only "
                    "add one (L24)"
                )
        return value

    @model_validator(mode="after")
    def _forge_limits(self) -> Self:
        from sentinel.domain.forge import ForgeKind
        from sentinel.policy.forge_rules import pr_rate_limit

        pr_rate_limit(ForgeKind(self.kind), self.pr_rate_limit_per_hour)  # lower only (L24)
        if self.retry_backoff_max_s < self.retry_backoff_initial_s:
            raise ValueError("retry_backoff_max_s must not be below retry_backoff_initial_s")
        return self


#: `owner/repo` as `GithubApi` accepts it (P3-04a).
_OWNER_REPO_PATTERN: Final = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}"


def _logins(value: tuple[str, ...]) -> tuple[str, ...]:
    for login in value:
        if not matches(GITHUB_LOGIN_RE, login):
            raise ValueError("a configured login is not a valid GitHub login")
    return value


Logins = Annotated[
    tuple[str, ...], BeforeValidator(_string_tuple), AfterValidator(_logins), Field(max_length=50)
]


class GithubIntakeSettings(_Section):
    """GitHub issue intake, POL-26 (P3-04b; 15 L-H5..L-H8, L-H20). The caps are L-H8's starting
    values and may only be lowered (13 §2 L24). An empty maintainer list means no intake."""

    label: str = Field(default="sentinel", min_length=1, max_length=50, pattern=r"[a-z0-9:_-]+")
    maintainers: Logins = ()
    #: Both must hold (L-H6): the login is listed here AND its association is OWNER, MEMBER
    #: or COLLABORATOR.
    authors: Logins = ()
    #: Seconds between polls (proposal); never faster than 30 s.
    poll_s: Annotated[float, Field(ge=30, le=3600, allow_inf_nan=False)] = 60.0
    per_sender_per_hour: int = Field(default=3, ge=1, le=3)
    per_sender_per_day: int = Field(default=10, ge=1, le=10)
    queue_depth: int = Field(default=5, ge=1, le=5)
    page_size: int = Field(default=30, ge=1, le=100)
    max_issue_pages: int = Field(default=5, ge=1, le=20)
    max_event_pages: int = Field(default=10, ge=1, le=50)


class GithubSettings(_Section):
    """The one GitHub repository (00 §7 H3): the registered `repo_id` it serves and its
    allowlisted `owner/repo`. Both are required when `forge.kind = "github"`."""

    repo_id: str | None = Field(default=None, min_length=1, max_length=64)
    owner_repo: str | None = Field(default=None, pattern=_OWNER_REPO_PATTERN)
    #: Per API request (P3-04a default 20 s; the API refuses more than 120 s).
    api_timeout_s: Annotated[float, Field(gt=0, le=120, allow_inf_nan=False)] = 20.0
    #: POL-12 PR rate limit per repository (15 L-H8; P3-04r M7): at most 5 per hour.
    max_prs_per_hour: int = Field(default=5, ge=1, le=5)
    intake: GithubIntakeSettings = GithubIntakeSettings()


class ManagerSettings(_Section):
    """The run manager and the inbox watcher (P3-03; 15 L-G3..L-G5, L-G22). The daily cap the
    manager checks before admission is `Settings.host_day_usd`, the host-wide UTC-day cap
    (P3-03 M7, L181): never a separate figure."""

    #: In-process concurrency is 1 until an Opus review confirms side-by-side runs (L-G5).
    max_concurrency: int = Field(default=1, ge=1, le=1)
    max_queue: int = Field(default=50, ge=1, le=1000)
    max_queue_per_sender: int = Field(default=10, ge=1, le=1000)
    max_queue_per_channel: int = Field(default=25, ge=1, le=1000)
    #: One dispatcher pass: an inbox poll, then admission (proposal).
    poll_s: Annotated[float, Field(ge=0.05, le=60, allow_inf_nan=False)] = 0.5
    #: Seconds between dead-owner sweeps inside admission (startup always sweeps).
    recover_interval_s: Annotated[float, Field(gt=0, le=600, allow_inf_nan=False)] = 5.0
    #: Inbox files read per pass (proposal). The size cap is `intake.max_raw_bytes`.
    max_files_per_poll: int = Field(default=100, ge=1, le=1000)


class TriageSettings(_Section):
    #: The triage user turn's cap in characters (P3-05 proposal: 60000; lower values only).
    user_turn_max_chars: int = Field(default=60_000, ge=4_000, le=60_000)


class StorageSettings(_Section):
    #: SQLite busy timeout (L-I22: 5 s). The kill thread keeps its fixed 200 ms (L29).
    busy_timeout_s: Annotated[float, Field(gt=0, le=60, allow_inf_nan=False)] = 5.0
    #: An event line above this is refused (fail closed); large payloads go to blobs.
    max_event_bytes: int = Field(default=MIB, ge=4 * KIB, le=16 * MIB)


class TraceSettings(_Section):
    """Input caps for reading a trace file (`trace verify`, `replay`; brief B P2-17, P2-18)."""

    max_file_bytes: int = Field(default=256 * MIB, ge=MIB, le=4096 * MIB)
    max_line_bytes: int = Field(default=MIB, ge=4 * KIB, le=16 * MIB)


class IntakeSettings(_Section):
    """Intake caps (03 §11; P2-10 text adapter; 15 brief G proposals)."""

    max_raw_bytes: int = Field(default=2 * MIB, ge=KIB, le=64 * MIB)
    max_text_chars: int = Field(default=200_000, ge=1000, le=10_000_000)
    max_segments: int = Field(default=400, ge=1, le=10_000)
    max_segment_chars: int = Field(default=500, ge=50, le=100_000)
    #: Records written per idempotency key before only a counter moves (15 L-G4: 3).
    max_duplicate_records: int = Field(default=3, ge=0, le=10)


class MonitorSettings(_Section):
    """The event page (03 §11 "monitor (port only)"; 14 L104, L166)."""

    port: int = Field(default=8765, ge=1024, le=65_535)
    #: Accepted only as 127.0.0.1, so that a stray value fails load instead of being ignored.
    host: str = MONITOR_HOST
    #: L-J2 (P4-03): the page shows "no events for N s" after this many missed 2 s heartbeats.
    #: Planning default 3. Display only; the load refuses a value whose time is not below the
    #: watchdog's `stale_after_s`, so the page always warns before the watchdog acts.
    stale_after_beats: int = Field(default=3, ge=1, le=300)

    @field_validator("host")
    @classmethod
    def _loopback_only(cls, value: str) -> str:
        if value != MONITOR_HOST:
            raise ValueError(
                f"the monitor host is fixed to {MONITOR_HOST} in code; only the port is "
                "configurable (14 L104)"
            )
        return value


#: The heartbeat period (04 §8; `orchestrator.limits.HEARTBEAT_SECONDS`), for the L-J2 check.
HEARTBEAT_PERIOD_S: Final = 2.0
#: The page's own staleness warning is 6 s by default; the watchdog must act after it (L-J2).
WATCHDOG_MIN_STALE_S: Final = 6.0


class WatchdogSettings(_Section):
    """The kill switch's watchdog (P4-02; 16 L-I13, L-I22, L-J2). Planning defaults. Read by
    `killswitch.arm()` (`watchdog_from_settings`) and bounding the page's staleness warning in
    `monitor.stream.stale_after_s` (P4-INTr M3), so a value here is never silently ignored."""

    #: A loop whose every watched run has not beaten for this long is stalled: global kill.
    stale_after_s: Annotated[float, Field(gt=WATCHDOG_MIN_STALE_S, le=600, allow_inf_nan=False)] = (
        30.0
    )
    #: A run older than its POL-16 wall-clock limit plus this grace is killed (that run only).
    wall_grace_s: Annotated[float, Field(ge=0, le=600, allow_inf_nan=False)] = 30.0


class AuditSettings(_Section):
    """The audit trail's caps (P4-04; 16 L-J7). Planning defaults."""

    #: Per-run blob cap: a blob that takes a run past it is refused and the run stops (fail
    #: closed, nothing truncated). Lower values only (512 MiB).
    max_run_blob_bytes: int = Field(default=512 * MIB, ge=MIB, le=512 * MIB)


# --- The file shape --------------------------------------------------------------------------


class _ConfigFile(_Section):
    """`sentinel.toml` as written. `repos` and `profiles` are validated separately."""

    data_dir: str = Field(default=DEFAULT_DATA_DIR, min_length=1, max_length=4096)
    repos: dict[str, dict[str, Any]] = Field(default_factory=dict)
    profiles: dict[str, ProfileSettings] | None = None
    budget: BudgetSettings = BudgetSettings()
    llm: LlmSettings = LlmSettings()
    limits: LoopLimits = LoopLimits()
    policy: PolicySettings = PolicySettings()
    sandbox: SandboxSettings = SandboxSettings()
    tools: ToolSettings = ToolSettings()
    hostgit: HostGitSettings = HostGitSettings()
    forge: ForgeSettings = ForgeSettings()
    storage: StorageSettings = StorageSettings()
    trace: TraceSettings = TraceSettings()
    intake: IntakeSettings = IntakeSettings()
    monitor: MonitorSettings = MonitorSettings()
    github: GithubSettings = GithubSettings()
    manager: ManagerSettings = ManagerSettings()
    triage: TriageSettings = TriageSettings()
    watchdog: WatchdogSettings = WatchdogSettings()
    audit: AuditSettings = AuditSettings()

    @model_validator(mode="after")
    def _page_warns_before_the_watchdog(self) -> Self:
        if self.monitor.stale_after_beats * HEARTBEAT_PERIOD_S >= self.watchdog.stale_after_s:
            raise ValueError(
                "monitor.stale_after_beats x 2 s must be below watchdog.stale_after_s: the page "
                "warns before the watchdog acts (16 L-J2)"
            )
        return self


def _frozen_mapping(value: Mapping[str, Any]) -> Mapping[str, Any]:
    return MappingProxyType(dict(value))


# --- Settings ----------------------------------------------------------------------------------


class Settings(BaseModel):
    """Everything a component may read. Immutable; built only by `load_settings()`.

    Never print, log or serialise this object outside tests: the secrets are `SecretStr`, and
    `get_secret_value()` is called only where a value is used (L34).
    """

    model_config = ConfigDict(extra="forbid", frozen=True, validate_default=True)

    #: Paths, all absolute.
    project_root: Path
    config_file: Path
    env_file: Path
    env_file_found: bool
    data_dir: Path
    #: Per-run worktrees live under it, outside the data directory (L126).
    worktree_root: Path
    #: Host-level records outside any data directory: the lifetime total (L194) lives in
    #: `$XDG_STATE_HOME/sentinel`, the host-wide day total and test lock (L164, L181) in
    #: `$XDG_CACHE_HOME/sentinel`.
    host_state_dir: Path
    host_cache_dir: Path

    #: Secrets from `.env` (03 §11). `None` when absent or empty.
    anthropic_api_key: SecretStr | None
    github_token: SecretStr | None
    dashboard_token: SecretStr | None
    audit_key: SecretStr | None
    #: Every non-empty `.env` value, the ignored keys' values included, for the redactor
    #: (03 §11; 14 L142). Distinct values, longest first.
    redaction_values: tuple[SecretStr, ...]

    repos: Annotated[Mapping[str, RepoEntry], AfterValidator(_frozen_mapping)]
    profiles: Annotated[Mapping[str, ProfileSettings], AfterValidator(_frozen_mapping)]
    budget: BudgetSettings
    llm: LlmSettings
    limits: LoopLimits
    policy: PolicySettings
    sandbox: SandboxSettings
    tools: ToolSettings
    hostgit: HostGitSettings
    forge: ForgeSettings
    storage: StorageSettings
    trace: TraceSettings
    intake: IntakeSettings
    monitor: MonitorSettings
    github: GithubSettings
    manager: ManagerSettings
    triage: TriageSettings
    watchdog: WatchdogSettings = WatchdogSettings()
    audit: AuditSettings = AuditSettings()

    @field_serializer("repos", "profiles", mode="wrap")
    def _plain_mapping(self, value: Mapping[str, Any], handler: Any) -> Any:
        return handler(dict(value))

    # Fixed subpaths of the data directory. Not configurable.

    @property
    def stop_file(self) -> Path:
        """`.sentinel/STOP`, watched by the kill thread (04 §7; 13 §2 L6, L29)."""
        return self.data_dir / STOP_FILE

    @property
    def instance_id_file(self) -> Path:
        """`.sentinel/instance_id`, created by `doctor` (14 L139, L183)."""
        return self.data_dir / INSTANCE_ID_FILE

    @property
    def sources_dir(self) -> Path:
        """`.sentinel/sources/`: the seeder's source repositories (14 L125, L170). A
        repository's own source is `repo_source(repo_id)`."""
        return self.data_dir / "sources"

    @property
    def mirrors_dir(self) -> Path:
        """`.sentinel/mirrors/`: P2-05's mirrors, `<repo_id>/` each (14 L125, L170)."""
        return self.data_dir / "mirrors"

    @property
    def forge_dir(self) -> Path:
        """`.sentinel/forge/`: the local forge's remotes, `<repo_id>.git` each (14 L141)."""
        return self.data_dir / "forge"

    @property
    def sandbox_image_id_file(self) -> Path:
        """`.sentinel/sandbox/image_id`, written by `build_image(settings)` (14 L155)."""
        return self.data_dir / "sandbox" / "image_id"

    @property
    def hostgit_state_dir(self) -> Path:
        """`.sentinel/hostgit/`: the host-git runner's private state (P2-06b-1)."""
        return self.data_dir / "hostgit"

    # Fixed values, shown for convenience.

    @property
    def monitor_host(self) -> str:
        return MONITOR_HOST

    @property
    def pol24_threshold(self) -> int:
        return POL24_THRESHOLD

    @property
    def host_day_usd(self) -> Decimal:
        """Cap of the host-wide UTC-day total: the highest daily cap of the profiles (L181)."""
        return max(profile.day_usd for profile in self.profiles.values())

    def profile(self, name: str) -> ProfileSettings:
        try:
            return self.profiles[name]
        except KeyError:
            raise ConfigError(
                f"unknown profile {name!r}; configured: {', '.join(sorted(self.profiles))}"
            ) from None

    def repo(self, repo_id: str) -> RepoEntry:
        try:
            return self.repos[repo_id]
        except KeyError:
            raise ConfigError(
                f"repository {repo_id!r} is not registered in sentinel.toml"
            ) from None

    def repo_source(self, repo_id: str) -> Path:
        """The registered source repository as an absolute path (relative to the project
        root when written relative; 14 L170)."""
        return _join(self.project_root, self.repo(repo_id).source)


# --- Loading -----------------------------------------------------------------------------------


def _join(base: Path, value: str) -> Path:
    path = Path(value)
    return Path(os.path.normpath(path if path.is_absolute() else base / path))


def _is_within(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def _default_project_root() -> Path:
    # src/sentinel/config.py -> the checkout. The installed package's own location, not the
    # working directory, so `stop` and a run from another directory agree on the data
    # directory and its STOP file.
    return Path(__file__).resolve().parents[2]


def _read_env_file(path: Path, *, named: bool) -> dict[str, str | None]:
    """Read `.env` in place, after the L-F17 checks, through one descriptor (no TOCTOU)."""
    label = f"{ENV_FILE_VARIABLE} file {path}" if named else f".env file {path}"
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        if named:
            raise ConfigError(f"{label} does not exist") from None
        return {}
    except OSError as exc:
        raise ConfigError(
            f"{label} cannot be opened ({exc.strerror}); it must be a regular file, not a symlink"
        ) from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ConfigError(f"{label} is not a regular file")
        if info.st_uid != os.getuid():
            raise ConfigError(f"{label} is not owned by the current user")
        mode = stat.S_IMODE(info.st_mode)
        if mode != 0o600:
            raise ConfigError(f"{label} has mode {mode:04o}; it must be 0600 (chmod 600)")
        if info.st_size > _MAX_ENV_BYTES:
            raise ConfigError(f"{label} is larger than {_MAX_ENV_BYTES} bytes")
        chunks = []
        remaining = _MAX_ENV_BYTES + 1
        while remaining > 0:
            chunk = os.read(fd, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
    finally:
        os.close(fd)
    if len(raw) > _MAX_ENV_BYTES:
        raise ConfigError(f"{label} is larger than {_MAX_ENV_BYTES} bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ConfigError(f"{label} is not valid UTF-8") from None
    # No interpolation: `${VAR}` must never pull a value from the process environment.
    return dict(dotenv_values(stream=io.StringIO(text), interpolate=False))


def _env_file_path(project_root: Path, environ: Mapping[str, str]) -> tuple[Path, bool]:
    named = environ.get(ENV_FILE_VARIABLE)
    if named is None:
        return project_root / ENV_FILE_NAME, False
    if not named or not os.path.isabs(named):
        raise ConfigError(f"{ENV_FILE_VARIABLE} must be an absolute path to an existing .env")
    return Path(os.path.normpath(named)), True


def _secrets(values: Mapping[str, str | None]) -> dict[str, Any]:
    found: dict[str, Any] = {field: None for field in _SECRET_KEYS.values()}
    for key, field in _SECRET_KEYS.items():
        value = values.get(key)
        if value:
            found[field] = SecretStr(value)
    neutral = values.get(AI_KEY_NAME)
    if neutral:
        older = values.get("ANTHROPIC_API_KEY")
        if older and older != neutral:
            # L285: one key, two names. Two different values would make it a guess which one
            # is sent to the endpoint, so neither is used.
            raise ConfigError(
                f".env: {AI_KEY_NAME} and ANTHROPIC_API_KEY are both set and differ; keep one"
            )
        found["anthropic_api_key"] = SecretStr(neutral)
    distinct = sorted({value for value in values.values() if value}, key=lambda v: (-len(v), v))
    found["redaction_values"] = tuple(SecretStr(value) for value in distinct)
    return found


def _home(environ: Mapping[str, str]) -> Path:
    home = environ.get("HOME")
    if home and os.path.isabs(home):
        return Path(home)
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def _xdg_dir(environ: Mapping[str, str], variable: str, default: str) -> Path:
    # XDG Base Directory spec: an unset, empty or relative value means the default.
    value = environ.get(variable)
    base = Path(value) if value and os.path.isabs(value) else _home(environ) / default
    return Path(os.path.normpath(base / "sentinel"))


def _format_validation(error: ValidationError, prefix: str = "") -> str:
    # Names the key and the rule; never echoes the input (include_input=False).
    lines = []
    for item in error.errors(include_url=False, include_input=False):
        parts = ([prefix] if prefix else []) + [str(part) for part in item["loc"]]
        message = "unknown key, refused" if item["type"] == "extra_forbidden" else item["msg"]
        lines.append(f"{'.'.join(parts) or '(top level)'}: {message}")
    return "; ".join(lines)


def _repo_entries(tables: Mapping[str, Any], config_file: Path) -> dict[str, RepoEntry]:
    entries = {}
    for repo_id, table in tables.items():
        if not matches(REPO_ID_RE, repo_id):
            raise ConfigError(f"{config_file}: repos.{repo_id!r}: not a valid repository ID")
        if not isinstance(table, dict):
            raise ConfigError(f"{config_file}: repos.{repo_id}: must be a table")
        fields = {"source": default_source(repo_id), **table}
        try:
            entries[repo_id] = RepoEntry.model_validate(fields)
        except ValidationError as exc:
            raise ConfigError(
                f"{config_file}: {_format_validation(exc, f'repos.{repo_id}')}"
            ) from None
    return entries


def _builtin_profiles() -> dict[str, ProfileSettings]:
    # Used only when sentinel.toml has no [profiles] table; mirrors the committed file.
    def role(model: str, effort: str, max_tokens: int) -> dict[str, Any]:
        return {
            "model": model,
            "fallback": FALLBACK_OF[model],
            "effort": effort,
            "max_tokens": max_tokens,
            "timeout_s": 600.0,
        }

    def profile(run: int | float, day: int, worker: str) -> ProfileSettings:
        return ProfileSettings.model_validate(
            {
                "run_usd": run,
                "day_usd": day,
                "triage": role("claude-haiku-5-5", "low", 4096),
                "reproducer": role(worker, "medium", 8192),
                "fixer": role(worker, "medium", 8192),
                "v6a": role("claude-opus-5-5", "medium", 6144),
                "v6b": role("claude-opus-5-5", "low", 2048),
            }
        )

    # L275: P5-01's routing comparison (13 section 2 L42) kept Sonnet 5.5 for the fixer. Only the
    # fixer was compared; the reproducer follows the one configuration that ran live. So
    # `default` and `judge` differ only in their caps.
    return {
        "default": profile(2, 40, "claude-sonnet-5-5"),
        "judge": profile(1.5, 15, "claude-sonnet-5-5"),
    }


def _data_dir(project_root: Path, value: str, config_file: Path) -> Path:
    data_dir = _join(project_root, value)
    if _is_within(project_root, data_dir):
        raise ConfigError(f"{config_file}: data_dir must not be the project root or above it")
    if _is_within(data_dir, project_root):
        # Inside the checkout only under the git-ignored `.sentinel/` (13 §2 L6).
        relative = PurePosixPath(data_dir.relative_to(project_root).as_posix())
        if relative.parts[0] != DEFAULT_DATA_DIR:
            raise ConfigError(
                f"{config_file}: data_dir inside the project must be {DEFAULT_DATA_DIR}/ or "
                "below it (it is git-ignored there)"
            )
    return data_dir


def load_settings(
    project_root: Path | None = None,
    *,
    config_file: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> Settings:
    """Build the one Settings object. Fails closed with `ConfigError`.

    `environ` defaults to the process environment and is only read: `SENTINEL_ENV_FILE`,
    `HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME`. Nothing is ever written to `os.environ`.
    Tests pass their own `project_root`, `config_file` and `environ`.
    """
    env = os.environ if environ is None else environ
    root = _default_project_root() if project_root is None else Path(project_root).absolute()
    root = Path(os.path.normpath(root))
    config_path = Path(os.path.normpath((config_file or root / CONFIG_FILE_NAME).absolute()))

    try:
        with open(config_path, "rb") as handle:
            raw = tomllib.load(handle)
    except FileNotFoundError:
        raise ConfigError(f"{config_path} not found; run SENTINEL from its checkout") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{config_path}: not valid TOML: {exc}") from None
    except OSError as exc:
        raise ConfigError(f"{config_path} cannot be read ({exc.strerror})") from None

    try:
        parsed = _ConfigFile.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"{config_path}: {_format_validation(exc)}") from None

    repos = _repo_entries(parsed.repos, config_path)
    profiles = dict(parsed.profiles) if parsed.profiles is not None else _builtin_profiles()
    for name in profiles:
        if not matches(PROFILE_RE, name):
            raise ConfigError(f"{config_path}: profiles.{name!r}: not a valid profile name")
    missing = [name for name in REQUIRED_PROFILES if name not in profiles]
    if missing:
        raise ConfigError(f"{config_path}: profiles: missing {', '.join(missing)}")
    # L285: every model a profile names is built in or declared with its prices. The prices
    # themselves take effect when a model client is built from these settings
    # (`sentinel.llm.pricing.register_declared_models`); this module never loads `sentinel.llm`
    # (MON-04: the event page reads the settings and must not load the model layer).
    declared = parsed.llm.models
    for name, profile in profiles.items():
        for role in ROLES:
            route = getattr(profile, role)
            for key in ("model", "fallback"):
                model = getattr(route, key)
                if model not in FALLBACK_OF and model not in declared:
                    raise ConfigError(
                        f"{config_path}: profiles.{name}.{role}.{key}: unknown model {model!r}; "
                        "declare it under [llm.models] with its prices"
                    )
    if parsed.trace.max_line_bytes < parsed.storage.max_event_bytes:
        raise ConfigError(
            f"{config_path}: trace.max_line_bytes must be at least storage.max_event_bytes, "
            "or a trace could not be read back"
        )

    data_dir = _data_dir(root, parsed.data_dir, config_path)
    if parsed.sandbox.worktree_root is None:
        worktree_root = Path(os.path.normpath(tempfile.gettempdir()))
    elif os.path.isabs(parsed.sandbox.worktree_root):
        worktree_root = Path(os.path.normpath(parsed.sandbox.worktree_root))
    else:
        raise ConfigError(f"{config_path}: sandbox.worktree_root must be an absolute path")
    if _is_within(worktree_root, data_dir):
        raise ConfigError(
            f"{config_path}: the worktree root must be outside the data directory (14 L126)"
        )
    github = parsed.github
    if github.repo_id is not None and github.repo_id not in repos:
        raise ConfigError(f"{config_path}: github.repo_id: not a registered repository")
    if parsed.forge.kind == "github" and (github.repo_id is None or github.owner_repo is None):
        raise ConfigError(
            f"{config_path}: forge.kind = \"github\" needs github.repo_id and github.owner_repo"
        )
    for repo_id, entry in repos.items():
        source = _join(root, entry.source)
        for reserved in (data_dir / "mirrors", data_dir / "forge"):
            if _is_within(source, reserved):
                raise ConfigError(
                    f"{config_path}: repos.{repo_id}.source must not be a mirror or a forge "
                    "remote (14 L141, L170)"
                )

    env_path, named = _env_file_path(root, env)
    values = _read_env_file(env_path, named=named)
    env_found = named or os.path.lexists(env_path)

    settings = Settings(
        project_root=root,
        config_file=config_path,
        env_file=env_path,
        env_file_found=env_found,
        data_dir=data_dir,
        worktree_root=worktree_root,
        host_state_dir=_xdg_dir(env, "XDG_STATE_HOME", ".local/state"),
        host_cache_dir=_xdg_dir(env, "XDG_CACHE_HOME", ".cache"),
        **_secrets(values),
        repos=repos,
        profiles=profiles,
        budget=parsed.budget,
        llm=parsed.llm,
        limits=parsed.limits,
        policy=parsed.policy,
        sandbox=parsed.sandbox,
        tools=parsed.tools,
        hostgit=parsed.hostgit,
        forge=parsed.forge,
        storage=parsed.storage,
        trace=parsed.trace,
        intake=parsed.intake,
        monitor=parsed.monitor,
        github=parsed.github,
        manager=parsed.manager,
        triage=parsed.triage,
        watchdog=parsed.watchdog,
        audit=parsed.audit,
    )
    return settings


def load_stop_settings(
    project_root: Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> Settings:
    """A minimal, fail-safe view for `sentinel stop` when `load_settings` refuses (D-01).

    It resolves only the project root and the data directory (`sentinel.toml`'s `data_dir`
    when that file parses and the value is valid, else `.sentinel/`). Everything else is a
    default; there are no secrets and `.env` is never read, so none of its strict checks apply.
    Never use it for anything but stopping: it has no repositories, no key and no token.
    """
    env = os.environ if environ is None else environ
    root = _default_project_root() if project_root is None else Path(project_root).absolute()
    root = Path(os.path.normpath(root))
    config_path = Path(os.path.normpath(root / CONFIG_FILE_NAME))
    value = DEFAULT_DATA_DIR
    try:
        with open(config_path, "rb") as handle:
            raw = tomllib.load(handle)
        candidate = raw.get("data_dir")
        if isinstance(candidate, str) and candidate:
            value = candidate
    except (OSError, tomllib.TOMLDecodeError):
        pass
    try:
        data_dir = _data_dir(root, value, config_path)
    except ConfigError:
        data_dir = _data_dir(root, DEFAULT_DATA_DIR, config_path)
    defaults = _ConfigFile.model_validate({})
    return Settings(
        project_root=root,
        config_file=config_path,
        env_file=root / ENV_FILE_NAME,
        env_file_found=False,
        data_dir=data_dir,
        worktree_root=Path(os.path.normpath(tempfile.gettempdir())),
        host_state_dir=_xdg_dir(env, "XDG_STATE_HOME", ".local/state"),
        host_cache_dir=_xdg_dir(env, "XDG_CACHE_HOME", ".cache"),
        **_secrets({}),
        repos={},
        profiles=_builtin_profiles(),
        budget=defaults.budget,
        llm=defaults.llm,
        limits=defaults.limits,
        policy=defaults.policy,
        sandbox=defaults.sandbox,
        tools=defaults.tools,
        hostgit=defaults.hostgit,
        forge=defaults.forge,
        storage=defaults.storage,
        trace=defaults.trace,
        intake=defaults.intake,
        monitor=defaults.monitor,
        github=defaults.github,
        manager=defaults.manager,
        triage=defaults.triage,
        watchdog=defaults.watchdog,
        audit=defaults.audit,
    )
