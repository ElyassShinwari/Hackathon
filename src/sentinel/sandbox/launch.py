# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Container launch: the fixed flags, the one mount, the environment and the command argv
(P2-05a).

Sources: 03 §1 item 7, §8 (Container, Mounts, Fixed test configuration); 04 §4.4, §4.6, §6
"Never handed on"; TH-07, TH-09, TH-18; REG §7a M1, T-02, T-08; 13 §2 L6; 14 L121, L126, L135,
L139, L150, L161, L165, L172, L187, L188; review R1-15 (the full suite's `--ignore`).

Everything here is pure except `read_instance_id`, `check_mount_source` (which only read the
file system) and nothing starts a process. The flags are fixed in code and not configurable
(03 §8); only the limits come from the settings object (L34).
"""

from __future__ import annotations

import os
import pwd
import re
import secrets
import stat
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from sentinel.config import SandboxSettings, Settings
from sentinel.domain.grammars import INSTANCE_ID_RE, NODE_ID_RE, ULID_RE, matches
from sentinel.domain.registry import RepoEntry
from sentinel.domain.sandbox import EXCLUDED_TEST_PATH_RE, RunKind
from sentinel.sandbox.layout import (
    CONTAINER_GID,
    CONTAINER_HOME,
    CONTAINER_TMP,
    CONTAINER_UID,
    CONTAINER_USER,
    LABEL_INSTANCE,
    LABEL_RUN,
    PYTEST_CONFIG,
    WORKTREE_MOUNT,
)
from sentinel.sandbox.sandbox_errors import InstanceIdUnavailable, LaunchRefused

__all__ = [
    "CONTAINER_ENV",
    "CONTAINER_LOCALE",
    "CONTAINER_PATH",
    "FORBIDDEN_OPTIONS",
    "IMAGE_ID_RE",
    "RUN_DIR_PREFIX",
    "ULIMITS",
    "WORKTREE_NAME_RE",
    "PROXY_VARIABLES",
    "LaunchLimits",
    "check_mount_source",
    "command_argv",
    "create_argv",
    "forbidden_mount_roots",
    "new_container_name",
    "read_instance_id",
    "verify_created",
]

#: The image ID recorded by `build_image(settings)` (shared section (c); L155).
IMAGE_ID_RE: Final = re.compile(r"sha256:[0-9a-f]{64}", re.ASCII)
#: Container names: `sentinel-<run ULID, lower case>-<8 random hex>`; one per command.
CONTAINER_NAME_RE: Final = re.compile(r"sentinel-[0-9a-z]{26}-[0-9a-f]{8}", re.ASCII)

#: PATH inside the container: where the image's Python, pytest and ruff live.
CONTAINER_PATH: Final = "/usr/local/bin:/usr/bin:/bin"
#: The locale of the fixed environment (03 §8).
CONTAINER_LOCALE: Final = "C.UTF-8"
#: Set to an explicit empty value, so the Docker CLI cannot inject proxy settings or any
#: credentials in them (14 L161).
PROXY_VARIABLES: Final = tuple(
    name
    for base in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "FTP_PROXY", "ALL_PROXY")
    for name in (base, base.lower())
)
#: The container's whole environment: a fixed allowlist, each with an explicit value (03 §8;
#: 04 §4.6 Environment; L161). `-e NAME` without a value and `--env-file` are never used.
CONTAINER_ENV: Final[tuple[tuple[str, str], ...]] = (
    ("PYTHONDONTWRITEBYTECODE", "1"),
    ("HOME", CONTAINER_HOME),
    ("PATH", CONTAINER_PATH),
    ("LANG", CONTAINER_LOCALE),
    *((name, "") for name in PROXY_VARIABLES),
)

#: Options a launch never uses (03 §8 Mounts; 04 §6 "Never handed on"). The argv tests check
#: the option part of every launch against this list.
FORBIDDEN_OPTIONS: Final = (
    "--privileged",
    "--cap-add",
    "--device",
    "--add-host",
    "--env-file",
    "--volume",
    "-v",
    "--volumes-from",
    "--pid",
    "--uts",
    "--userns",
    "--cgroupns",
    "--security-opt=seccomp=unconfined",
    "--security-opt=apparmor=unconfined",
)

#: Fixed resource limits (P2-12b R1a-01, R1a-02): no core file can reach the host's crash
#: handler, and no POSIX message queue makes `/dev/mqueue` a third writable area.
ULIMITS: Final = (("core", 0, 0), ("msgqueue", 0, 0))

#: pytest's fixed flags (03 §8; 04 §4.4; L121). pytest 9 makes the `-c` file's directory the
#: rootdir unless `--rootdir` is given (checked in `_pytest.config.findpaths.determine_setup`
#: of the pinned 9.2.0), so the rootdir is fixed to the mount point and node IDs resolve
#: inside the worktree.
PYTEST_FIXED_ARGS: Final = (
    "-p",
    "no:cacheprovider",
    "-c",
    PYTEST_CONFIG,
    f"--rootdir={WORKTREE_MOUNT}",
    f"--basetemp={CONTAINER_TMP}/pytest",
)
#: ruff's fixed flag (03 §8).
RUFF_NO_CACHE: Final = "--no-cache"

#: The worktree manager's layout (P2-05b `worktree.py`; L126): one run directory per run below
#: the worktree root, one directory per worktree in it. Repeated here because only the Sandbox
#: class module may import the manager (L187); a unit test checks both copies agree.
RUN_DIR_PREFIX: Final = "sentinel-run-"
WORKTREE_NAME_RE: Final = re.compile(r"wt-(?:rev|tree)-[0-9a-f]{16}", re.ASCII)

#: Characters that `--mount`'s CSV syntax would interpret, plus control characters: a source
#: containing one is refused, never quoted (03 §1 item 7).
_MOUNT_UNSAFE = re.compile(r"[,\"\x00-\x1f\x7f]")
_INSTANCE_ID_MAX_BYTES: Final = 128
_DOCKER_SOCKETS: Final = ("/var/run/docker.sock", "/run/docker.sock")
_MIB: Final = 1024 * 1024


@dataclass(frozen=True)
class LaunchLimits:
    """The configurable limits of one container (03 §8; brief A item 4 proposals)."""

    pids_limit: int
    memory_mib: int
    cpus: float
    tmp_tmpfs_mib: int
    home_tmpfs_mib: int

    @classmethod
    def from_settings(cls, sandbox: SandboxSettings) -> LaunchLimits:
        return cls(
            pids_limit=sandbox.pids_limit,
            memory_mib=sandbox.memory_mib,
            cpus=sandbox.cpus,
            tmp_tmpfs_mib=sandbox.tmp_tmpfs_mib,
            home_tmpfs_mib=sandbox.home_tmpfs_mib,
        )

    @property
    def cpus_text(self) -> str:
        return f"{self.cpus:g}"

    def tmpfs(self, target: str, mib: int) -> str:
        """The two writable areas (03 §8; 04 §4.6): size-capped, nosuid, nodev, noexec. HOME
        belongs to the sandbox user with mode 0700, and /tmp is 1777, whatever the image's
        directories are: a tmpfs over an existing directory otherwise takes that directory's
        owner and mode, and a root-owned HOME would not be writable (seen on Docker 29.1.3)."""
        options = f"size={mib}m,nosuid,nodev,noexec"
        if target == CONTAINER_HOME:
            return f"{target}:{options},uid={CONTAINER_UID},gid={CONTAINER_GID},mode=0700"
        return f"{target}:{options},mode=1777"


def new_container_name(run_id: str) -> str:
    """A fresh name for one command's container. The run ID is SENTINEL's own (ID-01)."""
    if not matches(ULID_RE, run_id):
        raise LaunchRefused("the run ID is not a ULID")
    return f"sentinel-{run_id.lower()}-{secrets.token_hex(4)}"


def read_instance_id(path: Path) -> str:
    """Read `.sentinel/instance_id` (14 L139, L183): a regular file, not followed through a
    link, holding 32 lowercase hex characters and at most one trailing newline. Anything else
    refuses the launch (14 L187)."""
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        fd = os.open(path, flags)
    except OSError:
        raise InstanceIdUnavailable("the instance ID file is missing or unreadable") from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise InstanceIdUnavailable("the instance ID file is not a regular file")
        raw = os.read(fd, _INSTANCE_ID_MAX_BYTES + 1)
    except OSError:
        raise InstanceIdUnavailable("the instance ID file is unreadable") from None
    finally:
        os.close(fd)
    text = raw.decode("ascii", errors="replace")
    if text.endswith("\n"):
        text = text[:-1]
    if len(raw) > _INSTANCE_ID_MAX_BYTES or not matches(INSTANCE_ID_RE, text):
        raise InstanceIdUnavailable("the instance ID file is malformed")
    return text


def _real(path: Path | str) -> Path:
    return Path(os.path.realpath(path))


def _within(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def forbidden_mount_roots(
    settings: Settings, *, docker_socket: str | None = None
) -> tuple[Path, ...]:
    """What a mount source may never be, lie inside or be an ancestor of (03 §8 Mounts; 13 §2
    L6; 14 L126, L165): the data directory, SENTINEL's checkout and config, `.env`, the
    account's home directory, SENTINEL's host-level state and cache directories, and the
    Docker sockets, including the one the Docker CLI's `DOCKER_HOST` names (P2-12b R1a-06).
    The home directory comes from the account database, not the environment (L34: only
    `config.py` and the runner read the environment)."""
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    extra: list[str] = [docker_socket] if docker_socket and os.path.isabs(docker_socket) else []
    paths: list[Path | str] = [
        settings.data_dir,
        settings.project_root,
        settings.config_file,
        settings.env_file,
        home,
        settings.host_state_dir,
        settings.host_cache_dir,
        *_DOCKER_SOCKETS,
        f"/run/user/{os.getuid()}/docker.sock",
        *extra,
    ]
    roots: list[Path] = []
    for path in paths:
        for candidate in (Path(os.path.normpath(path)), _real(path)):
            if candidate not in roots:
                roots.append(candidate)
    return tuple(roots)


def check_mount_source(
    source: str, *, run_id: str, worktree_root: Path, forbidden: Iterable[Path]
) -> str:
    """Return the real path of a worktree that may be mounted, or raise LaunchRefused.

    Checked before any container is created (L165): an absolute, existing directory with
    exactly the worktree manager's layout for this run, `<worktree root>/sentinel-run-<run
    id>/wt-(rev|tree)-<16 hex>` (L126; P2-12b R1a-06: never any other directory under a shared
    root such as `/tmp`), owned by this user; not a `.git` and holding no top-level `.git`
    entry, in any case (L24 matching); not equal to, inside or an ancestor of a forbidden root;
    and free of characters that `--mount`'s CSV syntax would read as another field."""
    if not source or _MOUNT_UNSAFE.search(source) or not os.path.isabs(source):
        raise LaunchRefused("the worktree path is not a plain absolute path")
    try:
        real = Path(os.path.realpath(source, strict=True))
    except OSError:
        raise LaunchRefused("the worktree does not exist") from None
    if _MOUNT_UNSAFE.search(str(real)):
        raise LaunchRefused("the worktree path is not a plain absolute path")
    if not real.is_dir():
        raise LaunchRefused("the worktree is not a directory")
    root = _real(worktree_root)
    if real == root or root not in real.parents:
        raise LaunchRefused("the worktree is not inside the configured worktree root")
    if not matches(ULID_RE, run_id):
        raise LaunchRefused("the run ID is not a ULID")
    in_layout = real.parent == root / f"{RUN_DIR_PREFIX}{run_id}"
    if not in_layout or not WORKTREE_NAME_RE.fullmatch(real.name):
        raise LaunchRefused("the path is not one of this run's worktrees (manager layout)")
    try:
        owners = {os.stat(real).st_uid, os.stat(real.parent).st_uid}
    except OSError:
        raise LaunchRefused("the worktree cannot be checked") from None
    if owners != {os.getuid()}:
        raise LaunchRefused("the worktree is not owned by SENTINEL's user")
    if any(part.casefold() == ".git" for part in real.parts):
        raise LaunchRefused("a .git directory is never mounted")
    for path in forbidden:
        if _within(real, path) or _within(path, real):
            raise LaunchRefused(
                "the worktree is, lies inside or contains a path that is never mounted "
                "(data directory, checkout, config, home, Docker socket)"
            )
    try:
        with os.scandir(real) as entries:
            if any(entry.name.casefold() == ".git" for entry in entries):
                raise LaunchRefused("the worktree holds a .git entry")
    except OSError:
        raise LaunchRefused("the worktree cannot be listed") from None
    return str(real)


def _insert_before_separator(argv: list[str], extra: Sequence[str]) -> list[str]:
    if "--" in argv:
        at = argv.index("--")
        return [*argv[:at], *extra, *argv[at:]]
    return [*argv, *extra]


def _ignore_args(exclude_paths: Sequence[str], repo: RepoEntry) -> list[str]:
    """The full suite's fixed `--ignore=` arguments (review R1-15): each path is re-checked as
    defence in depth, so the exclusion can name only a `test_sentinel_<name>.py` file directly
    in the repository's configured test directory, never another test, a directory or an
    option. The path is absolute below the mount point, so it does not depend on the working
    directory, and pytest never imports the file."""
    test_dir = "/".join(part for part in repo.test_dir.split("/") if part not in ("", "."))
    args: list[str] = []
    for path in exclude_paths:
        if not isinstance(path, str) or not matches(EXCLUDED_TEST_PATH_RE, path):
            raise LaunchRefused("an excluded path is not <test dir>/test_sentinel_<name>.py")
        if not test_dir or path.rpartition("/")[0] != test_dir:
            raise LaunchRefused("an excluded path is not in the repository's test directory")
        args.append(f"--ignore={WORKTREE_MOUNT}/{path}")
    if len(set(args)) != len(args):
        raise LaunchRefused("an excluded path is given twice")
    return args


def command_argv(
    kind: RunKind,
    node_ids: Sequence[str],
    repo: RepoEntry,
    exclude_paths: Sequence[str] = (),
) -> list[str]:
    """Build the command from the configured commands and the fixed flags (L121), so no caller
    can drop a fixed flag. Node IDs are re-checked against the 04 §4.4 grammar from `domain/`
    (full match, ASCII; L135) as defence in depth; POL-11 at the gate stays the decision. The
    full suite's excluded paths become fixed `--ignore=` arguments (review R1-15)."""
    if exclude_paths and kind is not RunKind.FULL_SUITE:
        raise LaunchRefused("only the full suite leaves paths out")
    if kind is RunKind.LINT:
        if node_ids:
            raise LaunchRefused("lint takes no node IDs")
        argv = list(repo.lint_command)
        if RUFF_NO_CACHE not in argv:
            argv = _insert_before_separator(argv, [RUFF_NO_CACHE])
        return argv
    argv = list(repo.test_command)
    if "--" in argv:
        raise LaunchRefused("the configured test command must not contain '--'")
    argv.extend(PYTEST_FIXED_ARGS)
    if kind is RunKind.FULL_SUITE:
        if node_ids:
            raise LaunchRefused("the full suite takes no node IDs")
        return [*argv, *_ignore_args(exclude_paths, repo)]
    if not node_ids:
        raise LaunchRefused("targeted tests need node IDs")
    for node_id in node_ids:
        if not matches(NODE_ID_RE, node_id) or node_id.startswith("-"):
            raise LaunchRefused("a node ID does not match the 04 §4.4 grammar")
    return [*argv, "--", *node_ids]


def create_argv(
    *,
    name: str,
    run_id: str,
    instance_id: str,
    image_id: str,
    mount_source: str,
    limits: LaunchLimits,
    command: Sequence[str],
) -> list[str]:
    """`docker create` arguments with every fixed flag (03 §8; 04 §4.6; brief A item 5). The
    binary itself is the runner's (shared section (a))."""
    if not CONTAINER_NAME_RE.fullmatch(name):
        raise LaunchRefused("the container name is not SENTINEL's")
    if not matches(ULID_RE, run_id):
        raise LaunchRefused("the run ID is not a ULID")
    if not matches(INSTANCE_ID_RE, instance_id):
        raise InstanceIdUnavailable("the instance ID is malformed")
    if not IMAGE_ID_RE.fullmatch(image_id):
        raise LaunchRefused("the image ID is malformed")
    if _MOUNT_UNSAFE.search(mount_source) or not os.path.isabs(mount_source):
        raise LaunchRefused("the worktree path is not a plain absolute path")
    if not command:
        raise LaunchRefused("no command")
    env: list[str] = []
    for key, value in CONTAINER_ENV:
        env += ["--env", f"{key}={value}"]
    return [
        "create",
        "--name",
        name,
        "--rm",
        "--init",
        "--network",
        "none",
        "--ipc",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--log-driver",
        "none",
        "--ulimit",
        "core=0",
        "--ulimit",
        "msgqueue=0",
        "--user",
        CONTAINER_USER,
        "--pids-limit",
        str(limits.pids_limit),
        "--memory",
        f"{limits.memory_mib}m",
        "--memory-swap",
        f"{limits.memory_mib}m",
        "--cpus",
        limits.cpus_text,
        "--tmpfs",
        limits.tmpfs(CONTAINER_TMP, limits.tmp_tmpfs_mib),
        "--tmpfs",
        limits.tmpfs(CONTAINER_HOME, limits.home_tmpfs_mib),
        "--label",
        f"{LABEL_RUN}={run_id}",
        "--label",
        f"{LABEL_INSTANCE}={instance_id}",
        "--mount",
        f"type=bind,source={mount_source},target={WORKTREE_MOUNT},readonly",
        "--workdir",
        WORKTREE_MOUNT,
        *env,
        "--pull=never",
        image_id,
        *command,
    ]


def _expect(problems: list[str], what: str, ok: bool) -> None:
    if not ok:
        problems.append(what)


def verify_created(
    inspect: Mapping[str, Any],
    *,
    run_id: str,
    instance_id: str,
    image_id: str,
    mount_source: str,
    limits: LaunchLimits,
) -> list[str]:
    """Compare `docker container inspect` of the created container with the flags asked for.

    Returns the list of differences; an empty list means every isolation setting holds. A
    host that silently drops a flag (for example a missing cgroup controller) therefore
    refuses the launch instead of running a weaker container (03 §1 item 7; 04 POL-23)."""
    problems: list[str] = []
    host = inspect.get("HostConfig") or {}
    config = inspect.get("Config") or {}
    log = host.get("LogConfig") or {}
    labels = config.get("Labels") or {}
    memory = limits.memory_mib * _MIB
    _expect(problems, "network", host.get("NetworkMode") == "none")
    _expect(problems, "ipc", host.get("IpcMode") == "none")
    _expect(problems, "read-only root", host.get("ReadonlyRootfs") is True)
    _expect(problems, "cap-drop", [str(c).upper() for c in host.get("CapDrop") or []] == ["ALL"])
    _expect(problems, "cap-add", not host.get("CapAdd"))
    _expect(problems, "privileged", host.get("Privileged") is False)
    # Exactly no-new-privileges: nothing may loosen or replace the daemon's default seccomp and
    # AppArmor profiles (P2-12b R1a-03); the health check requires seccomp in force.
    security = list(host.get("SecurityOpt") or [])
    _expect(problems, "security options", security == ["no-new-privileges"])
    ulimits = {
        (str(item.get("Name")), item.get("Soft"), item.get("Hard"))
        for item in host.get("Ulimits") or []
        if isinstance(item, Mapping)
    }
    _expect(problems, "ulimits", ulimits == set(ULIMITS))
    _expect(problems, "log driver", log.get("Type") == "none")
    _expect(problems, "auto-remove", host.get("AutoRemove") is True)
    _expect(problems, "init", host.get("Init") is True)
    _expect(problems, "pids limit", host.get("PidsLimit") == limits.pids_limit)
    _expect(problems, "memory", host.get("Memory") == memory)
    _expect(problems, "memory-swap", host.get("MemorySwap") == memory)
    _expect(problems, "cpus", host.get("NanoCpus") == round(limits.cpus * 1e9))
    _expect(problems, "devices", not host.get("Devices"))
    _expect(problems, "binds", not host.get("Binds"))
    _expect(problems, "volumes-from", not host.get("VolumesFrom"))
    for mode in ("PidMode", "UTSMode", "UsernsMode", "CgroupnsMode"):
        _expect(problems, mode, str(host.get(mode) or "") != "host")
    _expect(
        problems,
        "tmpfs",
        host.get("Tmpfs")
        == {
            CONTAINER_TMP: limits.tmpfs(CONTAINER_TMP, limits.tmp_tmpfs_mib).split(":", 1)[1],
            CONTAINER_HOME: limits.tmpfs(CONTAINER_HOME, limits.home_tmpfs_mib).split(":", 1)[1],
        },
    )
    mounts = host.get("Mounts") or []
    _expect(
        problems,
        "mount",
        len(mounts) == 1
        and mounts[0].get("Type") == "bind"
        and mounts[0].get("Source") == mount_source
        and mounts[0].get("Target") == WORKTREE_MOUNT
        and mounts[0].get("ReadOnly") is True,
    )
    # The container's effective mounts: exactly the one read-only bind, so a VOLUME in the
    # image (an uncapped writable area on host disk) refuses the launch (P2-12b R1a-08).
    effective = inspect.get("Mounts") or []
    _expect(
        problems,
        "effective mounts",
        len(effective) == 1
        and isinstance(effective[0], Mapping)
        and effective[0].get("Type") == "bind"
        and effective[0].get("Source") == mount_source
        and effective[0].get("Destination") == WORKTREE_MOUNT
        and effective[0].get("RW") is False,
    )
    _expect(problems, "user", config.get("User") == CONTAINER_USER)
    _expect(problems, "run label", labels.get(LABEL_RUN) == run_id)
    _expect(problems, "instance label", labels.get(LABEL_INSTANCE) == instance_id)
    _expect(problems, "image", inspect.get("Image") == image_id)
    return problems
