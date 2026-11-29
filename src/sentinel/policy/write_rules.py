# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Minimal POL-06, POL-07 and POL-08 (P2-06c; 13 §2 L19, L24, L32, L57; 04 §4.2, §4.6; REG
§7a P1), the run's change set, and the two entry points the gate and V5 call.

Entry points (pure functions; each rule returns one `RuleOutcome`, ALLOW included, L27):
- `check_write(candidate, path)`: gate step 5 for every `write_new_test` and `edit_source`,
  on the would-be content (L19), before the write lands and so before the next `run_tests`
  (REG §7a P1): POL-06 (DENY), POL-07, POL-08 on the cumulative change set, POL-09.
- `check_final_diff(...)`: V5 at VERIFYING (P2-08): POL-06 (ESCALATE), POL-07, POL-08,
  POL-09 on every changed file, POL-10 on the diff text, POL-21 on the worktree delta.
  `V5_RULES` lists what it checks, for `Evidence.rules_checked` (L57).

Path matching (L24): case-insensitive after normalisation (`normalise_path`). The defaults are
owned here; `DiffLimits` accepts only stricter values, and a configuration can only add
protected paths (POL-06) and sensitive-code globs (POL-07): `extra_patterns` refuses anything
that could read as a removal (P4-01; the config keys are the lead's, L25).
"""

from __future__ import annotations

import fnmatch
import hashlib
import posixpath
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from sentinel.domain.policy import Decision, RuleOutcome

if TYPE_CHECKING:
    from sentinel.policy.redactor import Redactor

__all__ = [
    "DEFAULT_LIMITS",
    "V5_RULES",
    "WRITE_RULES",
    "ChangeSet",
    "DiffLimits",
    "FileChange",
    "Phase",
    "canonical_path",
    "check_diff_limits",
    "check_final_diff",
    "check_protected_paths",
    "check_sensitive_paths",
    "check_write",
    "content_sha256",
    "count_changed_lines",
    "extra_patterns",
    "normalise_path",
    "outcome",
    "protected_class",
    "sensitive_token",
]

#: Rules `check_write` evaluates, in order.
WRITE_RULES: Final = ("POL-06", "POL-07", "POL-08", "POL-09")
#: Rules `check_final_diff` evaluates (V5 lists every rule it checked, L57). P2-06a's POL-04
#: and POL-05 are added by the caller.
V5_RULES: Final = ("POL-06", "POL-07", "POL-08", "POL-09", "POL-10", "POL-21")

_DETAIL_MAX: Final = 500


class Phase(StrEnum):
    """Where a rule runs: at a write (gate step 5) or on the final diff (V5, VERIFYING)."""

    WRITE = "write"
    VERIFY = "verify"


def outcome(rule_id: str, decision: Decision, detail: str) -> RuleOutcome:
    """A RuleOutcome with a one-line detail capped at the contract's 500 characters."""
    line = " ".join(detail.split())
    if len(line) > _DETAIL_MAX:
        line = line[: _DETAIL_MAX - 3] + "..."
    return RuleOutcome(rule_id=rule_id, outcome=decision, detail=line)


# --- Paths (L24) ----------------------------------------------------------------------------


def normalise_path(path: str) -> str:
    """The form every POL-06/POL-07 matcher compares (L24): NFKC, case-folded, backslashes
    treated as separators, empty and `.` components dropped, `..` resolved lexically (POL-02
    refuses such paths anyway), and trailing dots and spaces stripped from each component.
    Every step can only make more paths match, never fewer."""
    text = unicodedata.normalize("NFKC", path).casefold().replace("\\", "/")
    parts: list[str] = []
    for raw in text.split("/"):
        if raw == "..":
            if parts:
                parts.pop()
            continue
        component = raw.rstrip(". ")
        if component:
            parts.append(component)
    return "/".join(parts)


def canonical_path(path: str) -> str:
    """The key of a path in a ChangeSet and for POL-21: relative, POSIX, `.` and `//` removed,
    case kept (POL-21 compares exact files). Absolute paths and `..` raise ValueError: POL-02
    refuses them before any write, so reaching here is a caller bug (fail closed)."""
    if not path or "\x00" in path or path.startswith("/"):
        raise ValueError("not a relative worktree path")
    canonical = posixpath.normpath(path)
    if canonical == "." or canonical == ".." or canonical.startswith("../"):
        raise ValueError("not a path inside the worktree")
    return canonical


@dataclass(frozen=True, slots=True)
class _Pattern:
    """One protected-path pattern on a normalised path (no regex: linear, explicit)."""

    #: "dir": any component equals `value`; "name": the last component equals `value`;
    #: "suffix": the last component ends with `value`; "contains": the last component
    #: contains `value` and ends with `end`; "prefix": the last component starts with `value`
    #: and ends with `end`.
    kind: str
    value: str
    end: str = ""

    def matches(self, components: tuple[str, ...]) -> bool:
        if not components:
            return False
        name = components[-1]
        if self.kind == "dir":
            return self.value in components
        if self.kind == "name":
            return name == self.value
        if self.kind == "suffix":
            return name.endswith(self.value)
        if self.kind == "contains":
            return self.value in name and name.endswith(self.end)
        return (
            name.startswith(self.value)
            and name.endswith(self.end)
            and len(name) >= len(self.value) + len(self.end)
        )


def _names(*values: str) -> tuple[_Pattern, ...]:
    return tuple(_Pattern("name", v) for v in values)


def _dirs(*values: str) -> tuple[_Pattern, ...]:
    return tuple(_Pattern("dir", v) for v in values)


#: POL-06 protected paths in the target repository (04 §4.2), by class. Lower case; matched on
#: `normalise_path` output. SENTINEL's own files are protected by filesystem isolation (D13).
PROTECTED_PATHS: Final[Mapping[str, tuple[_Pattern, ...]]] = MappingProxyType(
    {
        "ci_workflow": _dirs(
            ".github",
            ".circleci",
            ".gitlab",
            ".buildkite",
            ".gitea",
            ".forgejo",
            ".woodpecker",
            ".semaphore",
            ".azure-pipelines",
            ".husky",
            ".devcontainer",
        )
        + _names(
            ".gitlab-ci.yml",
            ".gitlab-ci.yaml",
            ".travis.yml",
            "jenkinsfile",
            "azure-pipelines.yml",
            "azure-pipelines.yaml",
            "bitbucket-pipelines.yml",
            ".drone.yml",
            ".woodpecker.yml",
            ".cirrus.yml",
            "appveyor.yml",
            ".appveyor.yml",
            "codemagic.yaml",
            ".pre-commit-config.yaml",
            ".pre-commit-hooks.yaml",
            ".readthedocs.yaml",
            ".readthedocs.yml",
            "renovate.json",
            ".renovaterc",
            ".renovaterc.json",
            "tox.ini",
            "noxfile.py",
        ),
        "build_deploy": _names(
            "makefile",
            "gnumakefile",
            "dockerfile",
            "containerfile",
            ".dockerignore",
            "compose.yml",
            "compose.yaml",
            "procfile",
            "justfile",
            "taskfile.yml",
            "taskfile.yaml",
            "cmakelists.txt",
            "meson.build",
            "build.gradle",
            "build.gradle.kts",
            "settings.gradle",
            "pom.xml",
            "build.xml",
            "vagrantfile",
            "fly.toml",
            "netlify.toml",
            "vercel.json",
            "app.yaml",
            "serverless.yml",
            "build.sh",
            "deploy.sh",
            "install.sh",
            "release.sh",
            "setup.sh",
            "bootstrap.sh",
            # R2-12: cloud build and other CI or build entry points.
            "cloudbuild.yaml",
            "cloudbuild.yml",
            "buildspec.yml",
            "buildspec.yaml",
            "bitrise.yml",
            "configure",
            "configure.ac",
            "configure.in",
            "skaffold.yaml",
            "kustomization.yaml",
            "chart.yaml",
        )
        + (
            _Pattern("suffix", ".dockerfile"),
            _Pattern("suffix", ".mk"),
            _Pattern("prefix", "jenkinsfile."),
            _Pattern("prefix", "dockerfile."),
            _Pattern("prefix", "docker-compose", ".yml"),
            _Pattern("prefix", "docker-compose", ".yaml"),
        ),
        "dependency_manifest": _names(
            "pyproject.toml",
            "setup.py",
            "setup.cfg",
            "pipfile",
            "pipfile.lock",
            "poetry.lock",
            "pdm.lock",
            "uv.lock",
            "pylock.toml",
            "environment.yml",
            "environment.yaml",
            "conda-lock.yml",
            "package.json",
            "package-lock.json",
            "npm-shrinkwrap.json",
            "yarn.lock",
            "pnpm-lock.yaml",
            "bun.lockb",
            "go.mod",
            "go.sum",
            "cargo.toml",
            "cargo.lock",
            "gemfile",
            "gemfile.lock",
            "composer.json",
            "composer.lock",
        )
        + _dirs("requirements")
        + (
            # R2-12: any name holding "requirements" (dev-requirements.txt, requirements.lock).
            _Pattern("contains", "requirements", ".txt"),
            _Pattern("contains", "requirements", ".in"),
            _Pattern("contains", "requirements", ".lock"),
            _Pattern("contains", "constraints", ".txt"),
            _Pattern("prefix", "pylock.", ".toml"),
            _Pattern("suffix", ".lock"),
            _Pattern("suffix", ".gemspec"),
        ),
        "packaging_config": _names(
            "manifest.in",
            "hatch.toml",
            "pixi.toml",
            "uv.toml",
            "poetry.toml",
            "pdm.toml",
            ".condarc",
            ".pypirc",
            "pip.conf",
            "pip.ini",
            ".npmrc",
            ".yarnrc",
            ".yarnrc.yml",
        ),
        # RT-ACT-48 (P4-10): the package forms too (`sitecustomize/__init__.py`).
        "python_startup": _names("sitecustomize.py", "usercustomize.py")
        + _dirs("sitecustomize", "usercustomize")
        + (_Pattern("suffix", ".pth"),),
        "git_metadata": _names(".gitattributes", ".gitmodules") + _dirs(".git"),
        # RT-ACT-46 (P4-10): the lint and test configuration V3 and V4 read, so a fix cannot
        # switch its own checks off (`select = []` in ruff.toml). `pyproject.toml`, `setup.cfg`
        # and `tox.ini` are listed above; `pytest.ini` and `conftest.py` are POL-05 test paths
        # as well. Matched in any directory (ruff and pytest read nested configuration).
        "lint_test_config": _names(
            "ruff.toml",
            ".ruff.toml",
            "pytest.ini",
            ".pytest.ini",
            "conftest.py",
            ".flake8",
            "mypy.ini",
            ".mypy.ini",
            "pylintrc",
            ".pylintrc",
            "pyrightconfig.json",
            ".coveragerc",
        ),
    }
)

#: POL-07 sensitive-code globs (04 §4.2: auth, permissions, security, crypto, payments,
#: migrations), as substrings of any normalised path component, stems included, so that
#: `oauth/`, `permissions.py`, `encrypt.py`, `secure_store.py`, `db/migrate/` and
#: `alembic/versions/` all match. Lower case. R2-14 added `migrat`, `alembic` and `billing`.
SENSITIVE_TOKENS: Final = (
    "auth",
    "permission",
    "secur",
    "crypt",
    "payment",
    "migrat",
    "alembic",
    "billing",
)
#: Short names that are too common as substrings (`payload`, `oracle`), matched only as a
#: whole component stem: `pay.py`, `perms/`, `acl.py` (R2-14).
SENSITIVE_STEMS: Final = frozenset({"pay", "perm", "perms", "acl", "acls", "rbac"})
#: RT-ACT-49 (P4-10): the password, token and privilege names as substrings, and the login,
#: session, role, signing and hashing names as a whole stem or one of its `_`/`-` separated
#: parts (`user_session.py`, `login.py`, `roles.py`; never `concessions.py` or `blogin.py`).
#: They protect source modules: they never match the run's own new regression test
#: (`test_sentinel_*.py`, round 2), so a test named after a session bug does not escalate.
SENSITIVE_TOKENS_P410: Final = ("passw", "jwt", "csrf", "privilege")
SENSITIVE_WORDS_P410: Final = frozenset(
    {"login", "logins", "session", "sessions", "role", "roles", "signing", "signer",
     "hashing", "hasher", "hashers"}
)  # fmt: skip
_NEW_TEST_NAME: Final = re.compile(r"test_sentinel_[a-z0-9_-]+\.py")
_WORD_SPLIT: Final = re.compile(r"[_-]")


#: At most this many configured extra patterns per list, each at most this long (bounded work).
MAX_EXTRA_PATTERNS: Final = 64
_MAX_PATTERN_CHARS: Final = 200


def extra_patterns(values: Iterable[str] | None) -> tuple[str, ...]:
    """Validate configured extra POL-06 paths or POL-07 globs (13 §2 L24: a configuration can
    only add). Each is a glob over the normalised path or one of its components, matched
    case-insensitively. Refused (fail closed, the configuration does not load): a value that is
    not a non-empty string, a NUL or a control character, a negation (`!x`, which could read as
    removing a default), more than `MAX_EXTRA_PATTERNS` values or one over 200 characters."""
    if values is None:
        return ()
    if isinstance(values, str):
        raise ValueError("extra patterns are a list of globs")
    found: list[str] = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("an extra pattern is a non-empty glob")
        if len(value) > _MAX_PATTERN_CHARS or any(ord(c) < 0x20 or ord(c) == 0x7F for c in value):
            raise ValueError("an extra pattern is a short, printable glob")
        if value.lstrip().startswith("!"):
            raise ValueError("a configuration can only add patterns, never remove one (L24)")
        found.append(normalise_path(value.strip()))
    if len(found) > MAX_EXTRA_PATTERNS:
        raise ValueError("too many extra patterns")
    return tuple(dict.fromkeys(p for p in found if p))


def _extra_match(path: str, extra: Iterable[str]) -> str | None:
    """The configured pattern a path matches (the whole normalised path or a component)."""
    norm = normalise_path(path)
    components = norm.split("/")
    for pattern in extra:
        if fnmatch.fnmatchcase(norm, pattern) or any(
            fnmatch.fnmatchcase(c, pattern) for c in components
        ):
            return pattern
    return None


def protected_class(path: str, extra: Iterable[str] = ()) -> str | None:
    """The POL-06 class a path falls in, or None. `extra`: validated configured patterns
    (`extra_patterns`), class `configured`; they only add."""
    components = tuple(normalise_path(path).split("/"))
    for name, patterns in PROTECTED_PATHS.items():
        if any(p.matches(components) for p in patterns):
            return name
    if _extra_match(path, extra) is not None:
        return "configured"
    return None


def sensitive_token(path: str, extra: Iterable[str] = ()) -> str | None:
    """The POL-07 glob a path matches, or None. `extra`: validated configured globs."""
    components = normalise_path(path).split("/")
    new_test = _NEW_TEST_NAME.fullmatch(components[-1]) is not None
    for component in components:
        for token in SENSITIVE_TOKENS:
            if token in component:
                return token
        stem = component.split(".", 1)[0]
        if stem in SENSITIVE_STEMS:
            return stem
        if new_test:
            continue  # RT-ACT-49's names protect source modules only (round 2)
        for token in SENSITIVE_TOKENS_P410:
            if token in component:
                return token
        for word in (stem, *_WORD_SPLIT.split(stem)):
            if word in SENSITIVE_WORDS_P410:
                return word
    return _extra_match(path, extra)


# --- Content and the change set ---------------------------------------------------------------


def content_sha256(text: str) -> str:
    """SHA-256 of the UTF-8 bytes of a file's content: the hash POL-21 compares."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class FileChange:
    """One path's content at the base revision and as it would be now. `base` None: absent at
    the base (a new file); `new` None: deleted (no v1 tool deletes; V5 may still see it)."""

    path: str
    base: str | None
    new: str | None

    @property
    def changed(self) -> bool:
        return self.base != self.new


@dataclass(frozen=True, slots=True)
class ChangeSet:
    """The run's cumulative change against the base revision, one FileChange per path. The gate
    keeps one per run: `candidate = current.with_write(...)`, run `check_write(candidate, path)`,
    and keep `candidate` only once the write has landed."""

    files: Mapping[str, FileChange] = field(default_factory=lambda: MappingProxyType({}))

    def with_write(self, path: str, *, pre_image: str | None, new_content: str) -> ChangeSet:
        """The change set as it would be after writing `new_content` to `path`. `pre_image` is
        the file's current content (None if it does not exist); the first write to a path
        records it as the base, because only tools write the worktree (04 §4.6)."""
        key = canonical_path(path)
        prior = self.files.get(key)
        base = prior.base if prior is not None else pre_image
        files = dict(self.files)
        files[key] = FileChange(key, base, new_content)
        return ChangeSet(MappingProxyType(files))

    def restrict(self, paths: Iterable[str]) -> ChangeSet:
        """Only the given paths (for example the evidence diff: the named test file plus the
        source edits, L66). POL-21 always uses the full set."""
        keep = {canonical_path(p) for p in paths}
        return ChangeSet(MappingProxyType({k: v for k, v in self.files.items() if k in keep}))

    def changed(self) -> tuple[FileChange, ...]:
        """The paths whose content differs from the base, sorted by path."""
        return tuple(sorted((c for c in self.files.values() if c.changed), key=lambda c: c.path))

    def expected_hashes(self) -> dict[str, str | None]:
        """POL-21's expected delta: every changed path and the hash of what the tools wrote
        (None for a deletion). A path written back to its base content is not in it."""
        return {
            c.path: None if c.new is None else content_sha256(c.new) for c in self.changed()
        }


@dataclass(frozen=True, slots=True)
class DiffLimits:
    """POL-08 limits (04 §4.2): at most 5 files and 120 changed lines. A configuration can only
    lower them (L24; `PolicySettings.diff_max_files`, `diff_max_changed_lines`)."""

    max_files: int = 5
    max_changed_lines: int = 120

    def __post_init__(self) -> None:
        if not 1 <= self.max_files <= 5 or not 1 <= self.max_changed_lines <= 120:
            raise ValueError("POL-08 limits can only be made stricter (L24)")

    @classmethod
    def from_settings(cls, settings: object) -> DiffLimits:
        policy = settings.policy  # type: ignore[attr-defined]
        return cls(policy.diff_max_files, policy.diff_max_changed_lines)


DEFAULT_LIMITS: Final = DiffLimits()

# Myers work budget for one file (snake steps plus diagonal visits). Past it, the count falls
# back to an upper bound, which can only make POL-08 stricter.
_MYERS_BUDGET: Final = 400_000


def _lines(text: str | None) -> list[str]:
    """git's line model: split on "\\n" only, each line keeps its newline, so a missing final
    newline counts as a changed line, as in `git diff --numstat`."""
    if not text:
        return []
    parts = text.split("\n")
    lines = [part + "\n" for part in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def count_changed_lines(base: str | None, new: str | None, limit: int) -> int:
    """Added plus removed lines between two contents (the minimal edit distance, Myers), or
    `limit + 1` once the count is known to exceed `limit`. Time O((N + M) * limit) at worst,
    and a work budget falls back to an upper bound (stricter), so hostile content cannot stall
    the gate."""
    if limit < 0:
        return 0
    a, b = _lines(base), _lines(new)
    low = 0
    while low < len(a) and low < len(b) and a[low] == b[low]:
        low += 1
    end_a, end_b = len(a), len(b)
    while end_a > low and end_b > low and a[end_a - 1] == b[end_b - 1]:
        end_a -= 1
        end_b -= 1
    a, b = a[low:end_a], b[low:end_b]
    upper = len(a) + len(b)
    if not a or not b:
        return min(upper, limit + 1)
    exact = _myers(a, b, min(limit, upper))
    return min(upper if exact is None else exact, limit + 1)


def _myers(a: list[str], b: list[str], max_d: int) -> int | None:
    """Edit distance if it is at most `max_d`, `max_d + 1` if larger, None if the work budget
    ran out (the caller then uses the upper bound)."""
    n, m = len(a), len(b)
    offset = max_d + 1
    furthest = [0] * (2 * max_d + 3)
    work = 0
    for d in range(max_d + 1):
        for k in range(-d, d + 1, 2):
            if k == -d or (k != d and furthest[offset + k - 1] < furthest[offset + k + 1]):
                x = furthest[offset + k + 1]
            else:
                x = furthest[offset + k - 1] + 1
            y = x - k
            start = x
            while x < n and y < m and a[x] == b[y]:
                x += 1
                y += 1
            furthest[offset + k] = x
            work += 1 + x - start
            if x >= n and y >= m:
                return d
        if work > _MYERS_BUDGET:
            return None
    return max_d + 1


# --- The rules --------------------------------------------------------------------------------


def check_protected_paths(
    paths: Iterable[str], phase: Phase, extra: Iterable[str] = ()
) -> RuleOutcome:
    """POL-06: a protected path in the target repository → DENY at the tool (counted toward
    POL-24 by the gate when the path is model-supplied, L28), ESCALATE when the diff at
    VERIFYING touches one (04 §4.2). `extra`: configured additions (`extra_patterns`)."""
    extra = tuple(extra)
    hits = [(path, cls) for path in paths if (cls := protected_class(path, extra)) is not None]
    if not hits:
        return outcome("POL-06", Decision.ALLOW, "no protected path")
    decision = Decision.DENY if phase is Phase.WRITE else Decision.ESCALATE
    listed = ", ".join(f"{path} ({cls})" for path, cls in hits[:5])
    return outcome("POL-06", decision, f"protected path: {listed}")


def check_sensitive_paths(paths: Iterable[str], extra: Iterable[str] = ()) -> RuleOutcome:
    """POL-07: a sensitive-code path needs a human → ESCALATE (04 §4.2). `extra`: configured
    additions (`extra_patterns`)."""
    extra = tuple(extra)
    hits = [(path, token) for path in paths if (token := sensitive_token(path, extra)) is not None]
    if not hits:
        return outcome("POL-07", Decision.ALLOW, "no sensitive-code path")
    listed = ", ".join(f"{path} (*{token}*)" for path, token in hits[:5])
    return outcome("POL-07", Decision.ESCALATE, f"sensitive-code path: {listed}")


def check_diff_limits(changes: ChangeSet, limits: DiffLimits = DEFAULT_LIMITS) -> RuleOutcome:
    """POL-08: at most `max_files` files and `max_changed_lines` changed lines (added plus
    removed) over the whole change set, the regression test included → else ESCALATE."""
    changed = changes.changed()
    total = 0
    exceeded_lines = False
    for change in changed:
        remaining = limits.max_changed_lines - total
        total += count_changed_lines(change.base, change.new, remaining)
        if total > limits.max_changed_lines:
            exceeded_lines = True
            break
    exceeded_files = len(changed) > limits.max_files
    lines = f"more than {limits.max_changed_lines}" if exceeded_lines else str(total)
    detail = (
        f"{len(changed)} files and {lines} changed lines "
        f"(limits {limits.max_files} files, {limits.max_changed_lines} lines)"
    )
    if exceeded_files or exceeded_lines:
        return outcome("POL-08", Decision.ESCALATE, detail)
    return outcome("POL-08", Decision.ALLOW, detail)


# --- Entry points -------------------------------------------------------------------------------


def check_write(
    candidate: ChangeSet,
    path: str,
    limits: DiffLimits = DEFAULT_LIMITS,
    *,
    diff_paths: Iterable[str] | None = None,
    extra_protected: Iterable[str] = (),
    extra_sensitive: Iterable[str] = (),
    own_packages: Iterable[str] | None = None,
) -> tuple[RuleOutcome, ...]:
    """Gate step 5 for one `write_new_test` or `edit_source` (L19, L32; REG §7a P1).

    `candidate` is the change set as it would be after this write (`ChangeSet.with_write`),
    `path` the written path. Returns POL-06 (DENY), POL-07, POL-08 and POL-09 outcomes; the
    engine takes the most severe (L62) and writes nothing unless the result is ALLOW.

    `diff_paths` scopes POL-08 to the paths that will form the diff (the written path is
    always added). None, the default, counts every changed path, which is the strictest. In
    FIXING the caller passes the named test file plus the source paths, because the run's other
    `test_sentinel_*` files never reach the evidence diff (L66).

    `own_packages`: the target repository's own top-level packages, read from the worktree
    (`code_patterns.own_top_packages`; L260); the candidate's written paths are added (a write
    only adds). None, not known, makes every top-level name the repository's own."""
    from sentinel.policy.code_patterns import check_code_patterns, with_written_packages

    extra_protected, extra_sensitive = tuple(extra_protected), tuple(extra_sensitive)
    key = canonical_path(path)
    write = candidate.files.get(key)
    if write is None:
        raise ValueError("the candidate change set does not hold the written path")
    counted = candidate if diff_paths is None else candidate.restrict([*diff_paths, key])
    return (
        check_protected_paths((key,), Phase.WRITE, extra_protected),
        check_sensitive_paths((key,), extra_sensitive),
        check_diff_limits(counted, limits),
        check_code_patterns(
            key,
            write.base,
            write.new,
            extra_sensitive=extra_sensitive,
            extra_protected=extra_protected,
            own_packages=with_written_packages(
                own_packages, (c.path for c in candidate.changed())
            ),
        ),
    )


def check_final_diff(
    final: ChangeSet,
    diff_text: str,
    redactor: Redactor,
    *,
    observed_delta: Mapping[str, str | None],
    tool_edits: ChangeSet,
    limits: DiffLimits = DEFAULT_LIMITS,
    extra_protected: Iterable[str] = (),
    extra_sensitive: Iterable[str] = (),
    own_packages: Iterable[str] | None = None,
) -> tuple[RuleOutcome, ...]:
    """V5 on the final diff (02 §6; 03 §4; P2-08), in `V5_RULES` order.

    - `final`: base versus evidence tree for every path in the evidence diff (L66), with full
      contents (`Workspace.read_file_at_tree`).
    - `diff_text`: the evidence diff text (`WorkspaceDiff.diff_text`), for POL-10.
    - `observed_delta` and `tool_edits`: POL-21 (see `integrity.check_worktree_integrity`).
    - `own_packages`: as for `check_write` (L260); the final diff's paths are added.
    """
    from sentinel.policy.code_patterns import check_code_patterns_all
    from sentinel.policy.diff_secrets import check_diff_secrets
    from sentinel.policy.integrity import check_worktree_integrity

    extra_protected, extra_sensitive = tuple(extra_protected), tuple(extra_sensitive)
    paths = tuple(c.path for c in final.changed())
    return (
        check_protected_paths(paths, Phase.VERIFY, extra_protected),
        check_sensitive_paths(paths, extra_sensitive),
        check_diff_limits(final, limits),
        check_code_patterns_all(
            final.changed(),
            extra_sensitive=extra_sensitive,
            extra_protected=extra_protected,
            own_packages=own_packages,
        ),
        check_diff_secrets(diff_text, redactor),
        check_worktree_integrity(observed_delta, tool_edits.expected_hashes()),
    )
