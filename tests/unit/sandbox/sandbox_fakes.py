# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Fakes for the sandbox unit tests (P2-05a): a fake Docker daemon behind the runner seam, a
fake attached process with real pipes, and a fake worktree manager. No program is started:
the fakes only simulate the Docker CLI (brief A item 4 "Test seams")."""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sentinel.config import Settings
from sentinel.domain.run import CancellationToken
from sentinel.domain.sandbox import (
    PrepareFromRevisionRequest,
    PrepareFromTreeRequest,
    RunKind,
    SandboxAction,
    SandboxRunRequest,
    WorktreeHandle,
)
from sentinel.sandbox.collaborators import DockerCallResult

RUN_ID = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGH"
OTHER_RUN_ID = "01JDQ8Z5V3W6X7Y8Z9ABCDEFGJ"
IMAGE_ID = "sha256:" + "d" * 64
#: What this host's daemon reports (`docker info --format '{{json .SecurityOptions}}'`).
SECURITY_OPTIONS = ["name=apparmor", "name=seccomp,profile=builtin", "name=cgroupns"]
COMMIT = "b" * 40
TREE = "c" * 40


class FakeProcess:
    """A stand-in for `docker start --attach`: writes scripted output through real pipes, then
    exits with a code, or hangs until the container is killed (exit 137)."""

    def __init__(
        self,
        *,
        stdout: bytes = b"",
        stderr: bytes = b"",
        exit_code: int = 0,
        hang: bool = False,
        on_exit: Callable[[], None] | None = None,
    ) -> None:
        out_r, out_w = os.pipe()
        err_r, err_w = os.pipe()
        self.stdout = os.fdopen(out_r, "rb")
        self.stderr = os.fdopen(err_r, "rb")
        self.returncode: int | None = None
        self.cli_killed = False
        self.closed = False
        self._killed = threading.Event()
        self._done = threading.Event()
        self._on_exit = on_exit
        threading.Thread(
            target=self._play, args=(out_w, err_w, stdout, stderr, exit_code, hang), daemon=True
        ).start()

    def _play(self, out_w, err_w, stdout, stderr, exit_code, hang) -> None:
        for fd, data in ((out_w, stdout), (err_w, stderr)):
            view = memoryview(data)
            while view:
                written = os.write(fd, view[: 64 * 1024])
                view = view[written:]
        if hang:
            self._killed.wait()
        code = 137 if self._killed.is_set() else exit_code
        os.close(out_w)
        os.close(err_w)
        if self._on_exit is not None:
            self._on_exit()
        self.returncode = code
        self._done.set()

    def container_killed(self) -> None:
        self._killed.set()

    def poll(self) -> int | None:
        return self.returncode if self._done.is_set() else None

    def wait(self, timeout: float | None = None) -> int | None:
        """Like P2-05b's DockerProcess: None while still running after `timeout`."""
        if not self._done.wait(timeout):
            return None
        return self.returncode

    def kill(self) -> None:
        self.cli_killed = True
        self._killed.set()

    def close(self) -> None:
        self.closed = True
        for stream in (self.stdout, self.stderr):
            stream.close()


@dataclass
class FakeContainer:
    container_id: str
    name: str
    labels: dict[str, str]
    argv: list[str]
    state: str = "created"
    process: FakeProcess | None = None


@dataclass
class Behaviour:
    """What the next started container does."""

    stdout: bytes = b""
    stderr: bytes = b""
    exit_code: int = 0
    hang: bool = False


def _labels(argv: Sequence[str]) -> dict[str, str]:
    labels = {}
    for flag, value in zip(argv, argv[1:], strict=False):
        if flag == "--label":
            key, _, val = value.partition("=")
            labels[key] = val
    return labels


def _option(argv: Sequence[str], flag: str) -> str:
    return argv[list(argv).index(flag) + 1]


def inspect_from_argv(argv: Sequence[str]) -> dict:
    """What a real daemon reports for a container created with this argv (the subset that
    `verify_created` reads)."""
    tmpfs = {}
    for flag, value in zip(argv, argv[1:], strict=False):
        if flag == "--tmpfs":
            target, _, options = value.partition(":")
            tmpfs[target] = options
    mount = dict(part.split("=", 1) for part in _option(argv, "--mount").split(",") if "=" in part)
    read_only = "readonly" in _option(argv, "--mount").split(",")
    ulimits = []
    for flag, value in zip(argv, argv[1:], strict=False):
        if flag == "--ulimit":
            name, _, limit = value.partition("=")
            ulimits.append({"Name": name, "Hard": int(limit), "Soft": int(limit)})
    security = [v for f, v in zip(argv, argv[1:], strict=False) if f == "--security-opt"]
    memory = int(_option(argv, "--memory").rstrip("m")) * 1024 * 1024
    image = next(arg for arg in argv if arg.startswith("sha256:"))
    return {
        "Image": image,
        "Mounts": [
            {
                "Type": mount["type"],
                "Source": mount["source"],
                "Destination": mount["target"],
                "Mode": "",
                "RW": not read_only,
                "Propagation": "rprivate",
            }
        ],
        "Config": {"User": _option(argv, "--user"), "Labels": _labels(argv)},
        "HostConfig": {
            "NetworkMode": _option(argv, "--network"),
            "IpcMode": _option(argv, "--ipc"),
            "ReadonlyRootfs": "--read-only" in argv,
            "CapDrop": [_option(argv, "--cap-drop")],
            "CapAdd": None,
            "Privileged": False,
            "SecurityOpt": security,
            "Ulimits": ulimits,
            "LogConfig": {"Type": _option(argv, "--log-driver"), "Config": {}},
            "AutoRemove": "--rm" in argv,
            "Init": "--init" in argv,
            "PidsLimit": int(_option(argv, "--pids-limit")),
            "Memory": memory,
            "MemorySwap": int(_option(argv, "--memory-swap").rstrip("m")) * 1024 * 1024,
            "NanoCpus": round(float(_option(argv, "--cpus")) * 1e9),
            "Devices": [],
            "Binds": None,
            "VolumesFrom": None,
            "PidMode": "",
            "UTSMode": "",
            "UsernsMode": "",
            "CgroupnsMode": "private",
            "Tmpfs": tmpfs,
            "Mounts": [
                {
                    "Type": mount["type"],
                    "Source": mount["source"],
                    "Target": mount["target"],
                    "ReadOnly": read_only,
                }
            ],
        },
    }


@dataclass
class FakeDocker:
    """A fake daemon behind the runner seam. Every call is recorded."""

    daemon_up: bool = True
    image_id: str | None = IMAGE_ID
    behaviour: Behaviour = field(default_factory=Behaviour)
    create_warning: bytes = b""
    security_options: list[str] | None = field(default_factory=lambda: list(SECURITY_OPTIONS))
    ps_fails: bool = False
    ps_times_out: bool = False
    create_fails: bool = False
    inspect_patch: Callable[[dict], None] | None = None
    containers: dict[str, FakeContainer] = field(default_factory=dict)
    calls: list[list[str]] = field(default_factory=list)
    started: list[str] = field(default_factory=list)
    _ids: itertools.count = field(default_factory=lambda: itertools.count(1))
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # The runner seam ------------------------------------------------------------------------

    def call(self, args: Sequence[str], *, timeout: float) -> DockerCallResult:
        args = list(args)
        with self._lock:
            self.calls.append(args)
        if not self.daemon_up:
            return DockerCallResult(1, b"", b"Cannot connect to the Docker daemon")
        if args[0] == "version":
            return DockerCallResult(0, b"29.1.3\n", b"")
        if args[0] == "info":
            if self.security_options is None:
                return DockerCallResult(1, b"", b"info failed")
            return DockerCallResult(0, json.dumps(self.security_options).encode(), b"")
        if args[:2] == ["image", "inspect"]:
            if self.image_id is not None and args[-1] == self.image_id:
                return DockerCallResult(0, (self.image_id + "\n").encode(), b"")
            return DockerCallResult(1, b"", b"Error: No such image")
        if args[0] == "ps":
            if self.ps_times_out:
                return DockerCallResult(None, b"", b"DockerTimeout", timed_out=True)
            if self.ps_fails:
                return DockerCallResult(1, b"", b"Error response from daemon")
            return self._ps(args)
        if args[0] == "rm":
            return self._rm(args[2:])
        if args[0] == "create":
            return self._create(args)
        if args[:2] == ["container", "inspect"]:
            return self._inspect(args[2])
        return DockerCallResult(1, b"", b"unknown fake command")

    def start(self, args: Sequence[str], *, timeout_s: float):
        assert timeout_s > 0
        args = list(args)
        with self._lock:
            self.calls.append(args)
            name = args[-1]
            container = next(c for c in self.containers.values() if c.name == name)
            self.started.append(name)
        b = self.behaviour

        def removed() -> None:  # --rm: the daemon removes the container after its exit
            with self._lock:
                self.containers.pop(container.container_id, None)

        container.state = "running"
        container.process = FakeProcess(
            stdout=b.stdout, stderr=b.stderr, exit_code=b.exit_code, hang=b.hang, on_exit=removed
        )
        return container.process

    # Helpers --------------------------------------------------------------------------------

    def add_container(self, name: str, labels: dict[str, str], state: str = "running") -> str:
        container_id = f"{next(self._ids):064x}"
        with self._lock:
            self.containers[container_id] = FakeContainer(container_id, name, labels, [], state)
        return container_id

    def names(self) -> set[str]:
        with self._lock:
            return {c.name for c in self.containers.values()}

    def commands(self, verb: str) -> list[list[str]]:
        with self._lock:
            return [c for c in self.calls if c and c[0] == verb]

    def _ps(self, args: list[str]) -> DockerCallResult:
        wanted = [args[i + 1].removeprefix("label=") for i, a in enumerate(args) if a == "--filter"]
        lines = []
        with self._lock:
            for c in self.containers.values():
                ok = True
                for want in wanted:
                    key, eq, value = want.partition("=")
                    if key not in c.labels or (eq and c.labels[key] != value):
                        ok = False
                if ok:
                    lines.append(f"{c.container_id}\t{c.name}")
        return DockerCallResult(0, ("\n".join(lines) + "\n").encode(), b"")

    def _rm(self, ids: list[str]) -> DockerCallResult:
        with self._lock:
            victims = [self.containers.pop(i) for i in ids if i in self.containers]
        for victim in victims:
            if victim.process is not None:
                victim.process.container_killed()
        # As Docker does, each container this call removed is printed, as named (RT-AUD-03).
        printed = "".join(f"{victim.container_id}\n" for victim in victims).encode()
        return DockerCallResult(0 if len(victims) == len(ids) else 1, printed, b"")

    def _create(self, args: list[str]) -> DockerCallResult:
        if self.create_fails:
            return DockerCallResult(125, b"", b"docker: Error response from daemon: fake")
        name = _option(args, "--name")
        container_id = f"{next(self._ids):064x}"
        with self._lock:
            self.containers[container_id] = FakeContainer(
                container_id, name, _labels(args), args, "created"
            )
        return DockerCallResult(0, (container_id + "\n").encode(), self.create_warning)

    def _inspect(self, name: str) -> DockerCallResult:
        with self._lock:
            match = [c for c in self.containers.values() if c.name == name]
        if not match:
            return DockerCallResult(1, b"[]", b"Error: No such container")
        data = inspect_from_argv(match[0].argv)
        if self.inspect_patch is not None:
            self.inspect_patch(data)
        return DockerCallResult(0, json.dumps([data]).encode(), b"")


class FakeWorktrees:
    """A fake worktree manager: records calls, returns a handle in the worktree root."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.calls: list[str] = []
        self.released: list[tuple[WorktreeHandle, bool]] = []
        self.prepared: list[object] = []

    def handle(self, run_id: str = RUN_ID) -> WorktreeHandle:
        """A worktree in the manager's layout: `sentinel-run-<run id>/wt-rev-<16 hex>`."""
        run_dir = Path(self.settings.worktree_root) / f"sentinel-run-{run_id}"
        run_dir.mkdir(mode=0o700, exist_ok=True)
        path = run_dir / f"wt-rev-{hashlib.sha256(run_id.encode()).hexdigest()[:16]}"
        path.mkdir(mode=0o755, exist_ok=True)
        return WorktreeHandle(
            run_id=run_id,
            repo_id="demo",
            path=str(path),
            git_dir=str(self.settings.data_dir / "runs" / run_id / "git"),
            base_commit=COMMIT,
            base_tree=TREE,
            checked_out_tree=TREE,
        )

    def prepare_from_revision(
        self, request: PrepareFromRevisionRequest, *, cancel: CancellationToken
    ) -> WorktreeHandle:
        self.calls.append("prepare_from_revision")
        self.prepared.append(request)
        return self.handle(request.run_id)

    def prepare_from_tree(
        self, request: PrepareFromTreeRequest, *, cancel: CancellationToken
    ) -> WorktreeHandle:
        self.calls.append("prepare_from_tree")
        return self.handle(request.run_id)

    def release(self, handle: WorktreeHandle, *, failed: bool = False) -> None:
        self.calls.append("release")
        self.released.append((handle, failed))


def run_request(
    worktree: WorktreeHandle,
    action: SandboxAction = SandboxAction.RUN_TESTS,
    node_ids: tuple[str, ...] = ("tests/test_a.py::test_b",),
) -> SandboxRunRequest:
    kinds = {
        SandboxAction.V3_SUITE: RunKind.FULL_SUITE,
        SandboxAction.V4_LINT: RunKind.LINT,
    }
    kind = kinds.get(action, RunKind.TARGETED_TESTS)
    return SandboxRunRequest(
        run_id=worktree.run_id,
        action=action,
        kind=kind,
        worktree=worktree,
        node_ids=node_ids if kind is RunKind.TARGETED_TESTS else (),
    )
