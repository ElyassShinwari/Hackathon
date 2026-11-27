# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The exact launch argv, the fixed command argv and the mount-source rules (P2-05a acceptance
(a) and (r); 03 §8; 04 §4.6, §6; 14 L121, L126, L139, L150, L161, L165, L172, L187)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from sandbox_fakes import IMAGE_ID, OTHER_RUN_ID, RUN_ID

from sentinel.config import Settings
from sentinel.domain.common import new_instance_id
from sentinel.domain.registry import RepoEntry
from sentinel.domain.sandbox import RunKind
from sentinel.sandbox import launch
from sentinel.sandbox.launch import (
    CONTAINER_ENV,
    FORBIDDEN_OPTIONS,
    PROXY_VARIABLES,
    LaunchLimits,
    check_mount_source,
    command_argv,
    create_argv,
    forbidden_mount_roots,
    new_container_name,
    read_instance_id,
    verify_created,
)
from sentinel.sandbox.layout import CONTAINER_HOME, CONTAINER_USER, PYTEST_CONFIG
from sentinel.sandbox.sandbox_errors import InstanceIdUnavailable, LaunchRefused

LIMITS = LaunchLimits(
    pids_limit=256, memory_mib=1024, cpus=1.0, tmp_tmpfs_mib=256, home_tmpfs_mib=64
)
REPO = RepoEntry(
    source="/src", default_branch="main", test_command="pytest", lint_command="ruff check ."
)


def _argv(mount: str = "/wt/run", command: tuple[str, ...] = ("pytest",)) -> list[str]:
    return create_argv(
        name=new_container_name(RUN_ID),
        run_id=RUN_ID,
        instance_id="f" * 32,
        image_id=IMAGE_ID,
        mount_source=mount,
        limits=LIMITS,
        command=command,
    )


def _options(argv: list[str]) -> list[str]:
    """The option part of a create argv: everything before the image ID."""
    return argv[: argv.index(IMAGE_ID)]


def _values(options: list[str], flag: str) -> list[str]:
    return [options[i + 1] for i, item in enumerate(options) if item == flag]


def test_argv_holds_every_fixed_flag_with_its_value() -> None:
    options = _options(_argv())
    assert options[0] == "create"
    for flag in ("--rm", "--init", "--read-only", "--pull=never"):
        assert flag in options
    assert _values(options, "--network") == ["none"]
    assert _values(options, "--ipc") == ["none"]  # L172: no writable /dev/shm
    assert _values(options, "--cap-drop") == ["ALL"]
    assert _values(options, "--security-opt") == ["no-new-privileges"]
    assert _values(options, "--log-driver") == ["none"]  # L150
    assert _values(options, "--user") == [CONTAINER_USER]
    assert _values(options, "--pids-limit") == ["256"]
    assert _values(options, "--memory") == ["1024m"]
    assert _values(options, "--memory-swap") == ["1024m"]  # swap equal to memory
    assert _values(options, "--cpus") == ["1"]
    assert _values(options, "--tmpfs") == [
        "/tmp:size=256m,nosuid,nodev,noexec,mode=1777",
        f"{CONTAINER_HOME}:size=64m,nosuid,nodev,noexec,uid=10001,gid=10001,mode=0700",
    ]
    assert _values(options, "--workdir") == ["/work"]
    assert _values(options, "--ulimit") == ["core=0", "msgqueue=0"]  # P2-12b R1a-01, R1a-02


def test_argv_carries_both_labels() -> None:  # L139
    labels = _values(_options(_argv()), "--label")
    assert labels == [f"sentinel.run={RUN_ID}", f"sentinel.instance={'f' * 32}"]


def test_argv_has_exactly_one_mount_read_only() -> None:
    options = _options(_argv("/wt/run"))
    assert _values(options, "--mount") == ["type=bind,source=/wt/run,target=/work,readonly"]
    for flag in ("-v", "--volume", "--volumes-from"):
        assert flag not in options


def test_argv_ends_with_the_recorded_image_and_the_command() -> None:
    argv = _argv(command=("pytest", "-q"))
    assert argv[argv.index(IMAGE_ID) :] == [IMAGE_ID, "pytest", "-q"]
    assert argv.index("--pull=never") == argv.index(IMAGE_ID) - 1


def test_environment_is_the_allowlist_with_explicit_values() -> None:  # L161
    env = _values(_options(_argv()), "--env")
    assert all("=" in item for item in env)  # never `-e NAME` without a value
    pairs = dict(item.split("=", 1) for item in env)
    assert pairs == dict(CONTAINER_ENV)
    assert pairs["PYTHONDONTWRITEBYTECODE"] == "1"
    assert pairs["HOME"] == CONTAINER_HOME
    assert len(PROXY_VARIABLES) == 10
    assert all(pairs[name] == "" for name in PROXY_VARIABLES)
    assert set(pairs) == {"PYTHONDONTWRITEBYTECODE", "HOME", "PATH", "LANG", *PROXY_VARIABLES}
    assert "-e" not in _options(_argv())


def test_argv_holds_no_forbidden_option() -> None:
    options = _options(_argv())
    for item in options:
        assert item not in FORBIDDEN_OPTIONS
        assert not item.startswith(("--privileged", "--cap-add", "--device", "--add-host"))
    for flag in ("--network", "--pid", "--ipc", "--uts", "--userns"):
        assert "host" not in _values(options, flag)
    assert all("unconfined" not in value for value in _values(options, "--security-opt"))
    assert not any("docker.sock" in item for item in options)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("run_id", "not-a-ulid"),
        ("instance_id", "ABC"),
        ("image_id", "python:3.12-slim"),
        ("mount_source", "/wt/a,target=/etc"),
        ("mount_source", 'relative/"x'),
        ("name", "other-container"),
    ],
)
def test_create_argv_refuses_malformed_inputs(field: str, value: str) -> None:
    kwargs = dict(
        name=new_container_name(RUN_ID),
        run_id=RUN_ID,
        instance_id="f" * 32,
        image_id=IMAGE_ID,
        mount_source="/wt/run",
        limits=LIMITS,
        command=("pytest",),
    )
    kwargs[field] = value
    with pytest.raises(LaunchRefused):
        create_argv(**kwargs)  # type: ignore[arg-type]


# --- The command argv (L121) -------------------------------------------------------------------


def test_targeted_tests_get_the_fixed_pytest_flags_then_node_ids() -> None:
    argv = command_argv(RunKind.TARGETED_TESTS, ("tests/test_a.py::test_b",), REPO)
    assert argv == [
        "pytest",
        "-p",
        "no:cacheprovider",
        "-c",
        PYTEST_CONFIG,
        "--rootdir=/work",
        "--basetemp=/tmp/pytest",
        "--",
        "tests/test_a.py::test_b",
    ]


def test_full_suite_and_lint() -> None:
    suite = command_argv(RunKind.FULL_SUITE, (), REPO)
    assert suite[:5] == ["pytest", "-p", "no:cacheprovider", "-c", PYTEST_CONFIG]
    assert "--" not in suite
    assert command_argv(RunKind.LINT, (), REPO) == ["ruff", "check", ".", "--no-cache"]
    configured = REPO.model_copy(update={"lint_command": ("ruff", "check", "--no-cache", ".")})
    assert command_argv(RunKind.LINT, (), configured).count("--no-cache") == 1


@pytest.mark.parametrize(
    "node_id", ["-k", "--help", "tests/x.py::t;rm", "tests/ü.py", "tests/x.py\n", "x.txt"]
)
def test_node_ids_are_rechecked_against_the_grammar(node_id: str) -> None:
    with pytest.raises(LaunchRefused):
        command_argv(RunKind.TARGETED_TESTS, (node_id,), REPO)


def test_command_shape_is_enforced() -> None:
    with pytest.raises(LaunchRefused):
        command_argv(RunKind.TARGETED_TESTS, (), REPO)
    with pytest.raises(LaunchRefused):
        command_argv(RunKind.FULL_SUITE, ("tests/test_a.py",), REPO)
    with pytest.raises(LaunchRefused):
        command_argv(RunKind.LINT, ("tests/test_a.py",), REPO)
    sneaky = REPO.model_copy(update={"test_command": ("pytest", "--", "tests")})
    with pytest.raises(LaunchRefused):
        command_argv(RunKind.TARGETED_TESTS, ("tests/test_a.py",), sneaky)


def test_no_pytest_addopts_and_no_caller_flags() -> None:
    env_names = {name for name, _ in CONTAINER_ENV}
    assert "PYTEST_ADDOPTS" not in env_names
    assert "PYTEST_PLUGINS" not in env_names


# --- Mount sources (L126, L165) ----------------------------------------------------------------


def _worktree(
    settings: Settings, name: str = "wt-rev-0123456789abcdef", run_id: str = RUN_ID
) -> Path:
    """A directory in the manager's layout (L126): `sentinel-run-<run id>/<name>`."""
    run_dir = settings.worktree_root / f"sentinel-run-{run_id}"
    run_dir.mkdir(mode=0o700, exist_ok=True)
    path = run_dir / name
    path.mkdir()
    return path


def test_a_worktree_inside_the_root_is_accepted(sandbox_settings: Settings) -> None:
    wt = _worktree(sandbox_settings)
    real = check_mount_source(
        str(wt),
        run_id=RUN_ID,
        worktree_root=sandbox_settings.worktree_root,
        forbidden=forbidden_mount_roots(sandbox_settings),
    )
    assert real == os.path.realpath(wt)


def test_mount_source_refusals(sandbox_settings: Settings, tmp_path: Path) -> None:
    settings = sandbox_settings
    forbidden = forbidden_mount_roots(settings)
    wt_root = settings.worktree_root

    def refused(source: Path | str, root: Path = wt_root, extra: tuple[Path, ...] = ()) -> None:
        with pytest.raises(LaunchRefused):
            check_mount_source(
                str(source), run_id=RUN_ID, worktree_root=root, forbidden=(*forbidden, *extra)
            )

    # Inside the data directory, the checkout or the home directory (L165), even when the
    # worktree root is configured there.
    inside_data = settings.data_dir / "wt"
    inside_data.mkdir()
    refused(inside_data, root=settings.data_dir)
    inside_project = settings.project_root / "wt"
    inside_project.mkdir()
    refused(inside_project, root=settings.project_root)
    home = Path(launch.pwd.getpwuid(os.getuid()).pw_dir)
    refused(home, root=home.parent)
    # An ancestor of a forbidden path: the worktree root's parent holds the data directory.
    refused(tmp_path, root=tmp_path.parent)
    # Outside the worktree root, or the root itself.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    refused(elsewhere)
    refused(wt_root)
    # A `.git`, in any case, as the source or inside it.
    git_dir = _worktree(settings, ".GIT")
    refused(git_dir)
    holder = _worktree(settings, "wt-tree-0123456789abcdef")
    (holder / ".Git").mkdir()
    refused(holder)
    # Missing, relative, not a directory, CSV-unsafe characters.
    refused(wt_root / "missing")
    refused("relative/path")
    a_file = wt_root / "file"
    a_file.write_text("x")
    refused(a_file)
    comma = _worktree(settings, "a,target=etc")
    refused(comma)
    # A symlink that points into the data directory resolves there and is refused.
    link = wt_root / f"sentinel-run-{RUN_ID}" / "wt-rev-aaaaaaaaaaaaaaaa"
    link.symlink_to(inside_data)
    refused(link)
    # The Docker socket and its ancestors are always forbidden roots.
    assert Path("/var/run/docker.sock") in forbidden or Path("/run/docker.sock") in forbidden


def test_forbidden_roots_cover_the_brief_list(sandbox_settings: Settings) -> None:
    roots = set(forbidden_mount_roots(sandbox_settings))
    for path in (
        sandbox_settings.data_dir,
        sandbox_settings.project_root,
        sandbox_settings.config_file,
        sandbox_settings.env_file,
        sandbox_settings.host_state_dir,
        sandbox_settings.host_cache_dir,
        Path(launch.pwd.getpwuid(os.getuid()).pw_dir),
    ):
        assert Path(os.path.normpath(path)) in roots


# --- Instance ID (L139, L183, L187) ------------------------------------------------------------


def test_instance_id_file_rules(tmp_path: Path) -> None:
    good = new_instance_id()
    path = tmp_path / "instance_id"
    with pytest.raises(InstanceIdUnavailable):
        read_instance_id(path)  # missing
    path.write_text(good + "\n")
    assert read_instance_id(path) == good
    for bad in ("", "XYZ", good.upper(), good + "\n\n", good + "0", "f" * 200):
        path.write_text(bad)
        with pytest.raises(InstanceIdUnavailable):
            read_instance_id(path)
    link = tmp_path / "link"
    path.write_text(good)
    link.symlink_to(path)
    with pytest.raises(InstanceIdUnavailable):
        read_instance_id(link)  # never followed through a link
    directory = tmp_path / "dir"
    directory.mkdir()
    with pytest.raises(InstanceIdUnavailable):
        read_instance_id(directory)


# --- The created container must hold every setting (03 §1 item 7) -------------------------------


def test_verify_created_reports_every_missing_setting() -> None:
    from sandbox_fakes import inspect_from_argv

    argv = _argv("/wt/run")
    expected = dict(
        run_id=RUN_ID,
        instance_id="f" * 32,
        image_id=IMAGE_ID,
        mount_source="/wt/run",
        limits=LIMITS,
    )
    good = inspect_from_argv(argv)
    assert verify_created(good, **expected) == []

    def broken(path: tuple[str, ...], value: object) -> list[str]:
        data = inspect_from_argv(argv)
        target = data
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        return verify_created(data, **expected)

    assert broken(("HostConfig", "PidsLimit"), None) == ["pids limit"]
    assert broken(("HostConfig", "NetworkMode"), "bridge") == ["network"]
    assert broken(("HostConfig", "IpcMode"), "private") == ["ipc"]
    assert broken(("HostConfig", "MemorySwap"), -1) == ["memory-swap"]
    assert broken(("HostConfig", "LogConfig"), {"Type": "json-file"}) == ["log driver"]
    assert broken(("HostConfig", "Privileged"), True) == ["privileged"]
    assert broken(("HostConfig", "CapAdd"), ["SYS_ADMIN"]) == ["cap-add"]
    assert broken(("HostConfig", "PidMode"), "host") == ["PidMode"]
    assert broken(("HostConfig", "Binds"), ["/:/host"]) == ["binds"]
    assert broken(("Config", "User"), "") == ["user"]
    assert broken(("Image",), "sha256:" + "e" * 64) == ["image"]


# --- P2-12b R1a-06: only this run's worktrees, in the manager's layout ---------------------------


def test_only_this_runs_worktrees_in_the_manager_layout_are_mounted(
    sandbox_settings: Settings, tmp_path: Path
) -> None:
    settings = sandbox_settings
    forbidden = forbidden_mount_roots(settings)
    root = settings.worktree_root

    def check(path: Path, run_id: str = RUN_ID) -> str:
        return check_mount_source(str(path), run_id=run_id, worktree_root=root, forbidden=forbidden)

    good = _worktree(settings, "wt-tree-fedcba9876543210")
    assert check(good) == os.path.realpath(good)
    stray = root / "ssh-agent-dir"  # any other directory under a shared root such as /tmp
    stray.mkdir()
    other_run = _worktree(settings, "wt-rev-1111111111111111", run_id=OTHER_RUN_ID)
    bad_name = _worktree(settings, "wt-rev-NOTHEX")
    nested = good / "wt-rev-2222222222222222"
    nested.mkdir()
    for path in (stray, other_run, bad_name, nested, root / f"sentinel-run-{RUN_ID}"):
        with pytest.raises(LaunchRefused):
            check(path)
    with pytest.raises(LaunchRefused):
        check(good, run_id="not-a-ulid")


def test_layout_constants_equal_the_managers() -> None:
    from sentinel.sandbox import worktree

    assert launch.RUN_DIR_PREFIX == worktree.RUN_DIR_PREFIX
    assert launch.WORKTREE_NAME_RE.pattern == worktree._WORKTREE_NAME_RE.pattern


def test_the_docker_host_socket_is_a_forbidden_root(sandbox_settings: Settings) -> None:
    from sentinel.sandbox.collaborators import CliRunner

    class Cli:
        environment = {"DOCKER_HOST": "unix:///srv/custom/docker.sock"}

    socket = CliRunner(Cli()).docker_socket
    assert socket == "/srv/custom/docker.sock"
    assert Path(socket) in forbidden_mount_roots(sandbox_settings, docker_socket=socket)
    assert CliRunner(None).docker_socket is None


# --- P2-12b R1a-01, R1a-03, R1a-08: what the created container must hold ----------------------


def test_verify_created_requires_ulimits_exact_security_options_and_one_mount() -> None:
    from sandbox_fakes import inspect_from_argv

    argv = _argv("/wt/run")
    expected = dict(
        run_id=RUN_ID,
        instance_id="f" * 32,
        image_id=IMAGE_ID,
        mount_source="/wt/run",
        limits=LIMITS,
    )
    assert verify_created(inspect_from_argv(argv), **expected) == []

    def check(change) -> list[str]:
        data = inspect_from_argv(argv)
        change(data)
        return verify_created(data, **expected)

    assert check(lambda d: d["HostConfig"].update(Ulimits=None)) == ["ulimits"]
    assert check(lambda d: d["HostConfig"]["Ulimits"].pop(0)) == ["ulimits"]
    assert check(lambda d: d["HostConfig"]["Ulimits"][0].update(Hard=-1)) == ["ulimits"]
    assert check(lambda d: d["HostConfig"]["SecurityOpt"].append("seccomp=unconfined")) == [
        "security options"
    ]
    assert check(lambda d: d["HostConfig"].update(SecurityOpt=["apparmor=unconfined"])) == [
        "security options"
    ]
    volume = {"Type": "volume", "Name": "x", "Destination": "/data", "RW": True}
    assert check(lambda d: d["Mounts"].append(volume)) == ["effective mounts"]
    assert check(lambda d: d["Mounts"][0].update(RW=True)) == ["effective mounts"]
    assert check(lambda d: d.update(Mounts=[])) == ["effective mounts"]
