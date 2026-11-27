Reviewer A, fresh Opus agent launched by Person 1's session; no second person launched this review (14 L137)

# P2-12b pass 1, reviewer A (R1a): the sandbox and the host-git runner, items S1–S7, S12, S13

- Date: 2026-11-27, started 20:23:05 UTC (`date -u`).
- Reviewed commit: `1d3f4f21d5097786c9bd2e4daf2ad13d76e92c74` (`git switch --detach origin/main`, then `git rev-parse HEAD`; L177).
- Checkout: own git worktree, `NO_ENV_FILE` (`test ! -e .env && echo NO_ENV_FILE`); nothing in the repository was edited, committed or pushed. Probes and the mutation copy live outside the repository, in the scratchpad (`p2/probeA/`).
- Scope read: `src/sentinel/sandbox/` (all modules and `image/`), `src/sentinel/hostgit.py` (skimmed for S1 only; S11 is reviewer B's), `tests/unit/sandbox/`, `tests/integration/sandbox/`, `tests/conftest.py`, the CI Docker job, `config.py` (`SandboxSettings`, worktree-root rules), `domain/sandbox.py` (same-run rules), `domain/registry.py` (command validation).
- Specification read: brief A "P2-12b" (items 4–6, the pass-1 checklist), the shared "P2-05" section, P2-05a, P2-05b; 14 §2 rows cited there (L139, L150, L155, L161, L172, L188, L193, L206). Not read, as instructed: `COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md`, other files under `scratchpad/p2/`.
- Host rule L193 kept: my two probe containers carried `sentinel.review=ea4e2b7e6209` and `sentinel.review=96d94f34fd54`, ran with `--rm`, and `docker ps -a --filter label=sentinel.review=<id>` was empty after each. No other container, image or volume was touched; no prune.

## Verdict

**The sandbox is safe for P2-08 to integrate, for my checklist items: yes.** No CRITICAL or HIGH finding. Two MEDIUM findings (R1a-01 core dumps reach the host's crash handler; R1a-03 the seccomp/AppArmor property is untested and unchecked) should be fixed before hostile Trap Pack input reaches the sandbox at P3-10.

Counts: CRITICAL 0 · HIGH 0 · MEDIUM 2 · LOW 6.

## Findings

| ID | Severity | File:line | Spec violated | Failure scenario | Suggested fix |
|---|---|---|---|---|---|
| R1a-01 | Medium | `src/sentinel/sandbox/launch.py:328-371` (`create_argv`), `:379-441` (`verify_created`) | S7 Bounds and S4 Writable areas (03 §8: the capped tmpfs mounts are the only writable area; TH-09; REG T-19) | No `--ulimit core=…` is set, so the container inherits the daemon's unlimited core size: the probe with the exact launch flags printed `RLIMIT_CORE (-1, -1)`. The kernel's `core_pattern` is global and runs on the host: here it is `\|/usr/share/apport/apport …`. On this host apport only logs crashes from containers, because the read-only root holds no `/run/apport.socket`. On a Linux host whose handler is `systemd-coredump`, however, a model-written test that forks up to the pids limit and calls `os.abort()` in each process makes the host store core files of up to the 1 GiB memory limit each under `/var/lib/systemd/coredump`. These are host-disk writes that no SENTINEL cap bounds (only systemd's `MaxUse`), triggered from inside the sandbox on every run. `systemd-coredump` skips storing a core when `RLIMIT_CORE` is below the page size. | Add the fixed flag `--ulimit core=0`, and in `verify_created` require `HostConfig.Ulimits` to hold `{"Name":"core","Soft":0,"Hard":0}`. Regression test: ESC-06 or ESC-08 asserts `resource.getrlimit(resource.RLIMIT_CORE) == (0, 0)` and that raising it fails. Probe with the fix: `RLIMIT_CORE (0, 0)`, `cannot raise core limit: ValueError`. |
| R1a-02 | Low | `src/sentinel/sandbox/launch.py:328-371`; the claim in brief A item 5 ("the two capped tmpfs mounts stay the only writable areas", L172) | S4 Writable areas (L172; 04 §4.6) | `/dev/mqueue` (an `mqueue` filesystem, mounted rw) is writable by the sandbox user: the probe printed `WRITABLE /dev/mqueue`. Its size is bounded by `RLIMIT_MSGQUEUE` (819200 bytes). It lives in the container's private IPC namespace (`--ipc none`) as kernel memory and disappears with the container, so it gives no host write and no persistence across runs. Only the stated invariant is false. | Add the fixed flag `--ulimit msgqueue=0` and check it in `verify_created`. The probe with the fix printed `no /dev/mqueue EMFILE`. Regression test: ESC-03 asserts that creating `/dev/mqueue/probe` fails. Better still, ESC-03 enumerates every rw mount in `/proc/self/mountinfo` and asserts that only `/tmp` and HOME accept a new file. |
| R1a-03 | Medium | `tests/integration/sandbox/test_sandbox_esc_escape.py:176-200` (ESC-07/08); `src/sentinel/sandbox/health.py:180-225`; `src/sentinel/sandbox/launch.py:379-441` | S6 Privilege ("the default seccomp and AppArmor profiles kept"; ESC-08; L188) | On the code side SENTINEL never loosens seccomp or AppArmor: the argv test pins `--security-opt` to exactly `no-new-privileges`. But SENTINEL relies on the daemon's defaults and checks them nowhere. Suppose the daemon runs with `"seccomp-profile": "unconfined"` in `daemon.json`, or on a host with AppArmor disabled. Every sandbox container then runs without a syscall filter, ESC-01…ESC-09 still pass, and the health check still reports `docker`. ESC-08 checks only the capability sets and `NoNewPrivs`. On this host the probe shows the property holds today: `Seccomp 2`, `Seccomp_filters 1`, `apparmor docker-default (enforce)`. The property is untested, though. | In ESC-08, assert `Seccomp: 2` from `/proc/self/status`, and, when the host has AppArmor enabled, that `/proc/self/attr/current` starts with `docker-default`. Defence in depth: the health check reads `docker info --format '{{json .SecurityOptions}}'` and reports "not ready" when seccomp is missing or shows `profile=unconfined`. |
| R1a-04 | Low | `src/sentinel/cli.py:255-267` (`_git`), used at `:278-285` and `:388` | S1 Confinement ("every subprocess is the Docker CLI, through the one runner (L129), or host git, through `sentinel.hostgit` (L124)") | `doctor` starts `git` with its own `subprocess.run`: `--version`, `rev-parse`, `ls-files` and `check-ignore`, run in SENTINEL's checkout. The environment is reduced (`HOME=/nonexistent`, `GIT_CONFIG_NOSYSTEM`, `GIT_CONFIG_GLOBAL=/dev/null`), but the runner's `-c` overrides (`core.hooksPath=/dev/null`, `core.fsmonitor=`) are absent. The target is the operator's own checkout, not a hostile repository, so the safety effect is nil today. It is still a second host-git path that the S1 rule and any future import check would have to exempt. (`cli.py` belongs to P2-10, pass 2 R4; S1 applies to all of `src`.) | Add a read-only `check_ignored(root, path)` (and `version()`) operation to `sentinel.hostgit` through the P2-06b-1 agent (L189 N3), and call it from `doctor`. Regression test: a walk over `src/sentinel` that finds `subprocess` imported only by `hostgit.py` and `sandbox/dockercli.py`. |
| R1a-05 | Low | `tests/integration/sandbox/test_sandbox_health_docker.py:28-47` | S13 No Docker (05 §1a; ESC-09; L154: "tests skip only when the daemon is unreachable, and print the reason") | ESC-09 is `skipif(shutil.which("docker") is None, reason="the Docker CLI is not installed")`. On a machine with no Docker at all, which is exactly ESC-09's case, the test skips with a reason other than "Docker daemon not available". There the production path (`DockerSandbox(settings, …)` without `runner`, so `_default_runner` → `DockerNotFound` → `CliRunner(None)`) is run by no test. The unit tests cover `CliRunner(None)` and POL-23 with a fake runner, but not the constructor path. The test also exercises only `prepare_from_revision` against the real CLI. | Drop the `skipif`. When no CLI exists, build the sandbox without a `runner` argument, so the real default path runs. Parametrize over the four action methods and assert `SandboxUnavailable`, no container and no worktree. |
| R1a-06 | Low | `src/sentinel/sandbox/launch.py:204-264` (`forbidden_mount_roots`, `check_mount_source`); `src/sentinel/sandbox/docker_sandbox.py:222-226` | S3 Mounts (03 §8 Mounts; L126, L165), defence in depth beyond the letter | The check accepts any existing directory strictly under the worktree root, as long as it is not a forbidden root, an ancestor of one, or a holder of a top-level `.git`. With the default root, the shared system `/tmp`, that includes directories that are not SENTINEL worktrees: SSH-agent or X11 socket directories, other tools' or other users' directories, and a Docker socket directory named by `DOCKER_HOST` (the forbidden list names only `/var/run/docker.sock`, `/run/docker.sock` and `/run/user/<uid>/docker.sock`). Today the source is code-derived (the manager's `WorktreeHandle`, the same-run rule, the permit hash), so no model input reaches it. A future caller that rebuilds a handle from a stored path would mount whatever it names. | In `run`, require the real source to equal `<real worktree root>/sentinel-run-<request.run_id>/wt-(rev\|tree)-<16 hex>` (the manager's layout), owned by this UID. Add the socket path of `DOCKER_HOST` or of the current context to the forbidden roots. Regression test: a directory under the root that is not this run's layout is refused before any container is created. |
| R1a-07 | Low | `tests/integration/sandbox/test_sandbox_run_docker.py:103-137`, with `tests/conftest.py:414-428` (`make_rig`) | S5 Secrets and environment ("a fake secret generated at runtime reaches neither"; P2-05a acceptance (q); L161) | The fake secret is set with `monkeypatch.setenv` after the `docker_rig` fixture has built the runner. `DockerCli` snapshots its environment in `__init__`, so the secret was never in the CLI process's environment. As written, the end-to-end test cannot fail for a runner that forwards the whole environment combined with an `--env NAME` without a value. In production the runner is built while the real secrets are already in the environment. The two halves are each tested (the argv unit test, and runner unit test (g)), so this is a test-strength gap only. | Set the fake secret before building the rig: a fixture that sets it, then calls `make_rig`. Then assert on the container's environment. |
| R1a-08 | Low | `src/sentinel/sandbox/launch.py:427-436` (`verify_created`) | S3 Mounts and S4 Writable areas ("exactly one bind mount"; nothing else writable), defence in depth | `verify_created` checks `HostConfig.Mounts`, the mounts the launch asked for, but not the container's effective `Mounts`. A `VOLUME` in the image would add a writable anonymous volume on host disk with no size cap, and the launch would not refuse it. That could come from a base-image bump or a Dockerfile edit. Today `Config.Volumes` is `null` (`docker image inspect`), so nothing is open now. | In `verify_created`, also require the top-level `inspect["Mounts"]` to hold exactly one entry: `Type` bind, `Destination` `/work`, `RW` false. Alternatively, the health check reports "not ready" for an image with non-null `Config.Volumes`. Regression test: a fake inspect with an extra volume mount is refused. |

**Checked by** (for each finding, the real output):

- R1a-01: the probe container, with every flag of `create_argv`, printed:
  ```
  RLIMIT_CORE (-1, -1)
  ```
  `cat /proc/sys/kernel/core_pattern` printed:
  ```
  |/usr/share/apport/apport -p%p -s%s -c%c -d%d -P%P -u%u -g%g -F%F -- %E
  ```
  `grep -n "container" /usr/share/apport/apport` shows `forward_crash_to_container` and "host pid %s crashed in a container without apport support". The systemd-coredump behaviour is from reading, not tested here; this host has no `/lib/systemd/systemd-coredump`. The fix probe printed `RLIMIT_CORE (0, 0)` and `cannot raise core limit: ValueError`.
- R1a-02: the probe printed:
  ```
  /dev/mqueue rw,nosuid,nodev,noexec,relatime mqueue rw
  WRITABLE /dev/mqueue
  RLIMIT_MSGQUEUE (819200, 819200)
  ```
  The fix probe printed `RLIMIT_MSGQUEUE (0, 0)` and `no /dev/mqueue EMFILE`. The other write probes printed `no / EROFS`, `no /work EROFS`, `WRITABLE /tmp`, `WRITABLE /home/sandbox`, `no /dev EACCES`, `no /dev/shm ENOENT`, `no /run EROFS`, `no /var/tmp EROFS`, `no /etc EROFS`, `no /dev/pts EACCES`, and `no /etc/hosts EACCES` (the same for `/etc/hostname` and `/etc/resolv.conf`).
- R1a-03: the probe printed:
  ```
  Seccomp 2
  Seccomp_filters 1
  NoNewPrivs 1
  CapEff 0000000000000000
  CapBnd 0000000000000000
  apparmor docker-default (enforce)
  ```
  The ESC-07/08 test source was read; it has no seccomp or AppArmor assertion.
- R1a-04: code reading. `grep -nE "subprocess|Popen|os\.exec|os\.system"` found `src/sentinel/cli.py:35:import subprocess` and `:259: return subprocess.run(`.
- R1a-05: code reading of the test and of `docker_sandbox._default_runner`. `grep -rn "_default_runner\|CliRunner(None)\|DockerNotFound" tests` shows only a monkeypatched `_default_runner` and direct `CliRunner(None)` unit calls.
- R1a-06: code reading of `check_mount_source` and `forbidden_mount_roots`, `config.py:767-776` (the default root is `tempfile.gettempdir()`), and `worktree.py:311-354` (the layout `sentinel-run-<id>/wt-…`).
- R1a-07: code reading. `conftest.py:414-428` builds `RecordingRunner(make_real_runner(settings))` inside the fixture; `dockercli.py:259-262` copies the environment at construction.
- R1a-08: code reading, plus `docker image inspect --format '{{json .Config.Volumes}} …' sha256:d56df5b6…`, which printed `null [...]`.

## Coverage table (my items)

| Item | Coverage | How | Findings |
|---|---|---|---|
| S1 Confinement | checked | `grep -rn "shell=True" src/sentinel` printed nothing. `grep -rnlE "subprocess\|os\.system\|os\.popen\|os\.exec\|os\.spawn\|pty\.\|create_subprocess" src/sentinel`, then per-file greps, show real process starts only in `hostgit.py` (git), `sandbox/dockercli.py` (docker) and `cli.py` (`_git`). Reading of `_default_runner`: without a CLI it builds `CliRunner(None)`, so the sandbox is not ready and every action refuses (no fallback backend). Only `docker_sandbox.py` imports `dockercli` and `worktree`, and `builder.py` imports `dockercli` (grep). | R1a-04 |
| S2 Flags | checked | Reading of `create_argv`: every brief A item 5 flag, `--log-driver none` and `--ipc none` included, `--pull=never` before the recorded `sha256:` ID, and both labels; only numbers come from `SandboxSettings`, which has bounds (`pids_limit ≥16`, `memory_mib ≥128`, `cpus >0`, tmpfs `≥1`). A launch without an instance ID refuses (`_require_instance_id` before create; unit test `test_no_instance_id_refuses_the_launch`). A dropped or warned flag refuses, through the "WARNING" check plus `verify_created` (unit tests `test_a_dropped_flag_refuses…` and `test_a_created_container_lacking_a_setting…`). `grep -rnF -e privileged -e cap-add -e --device -e unconfined -e docker.sock -e =host src/sentinel`: every hit is in the forbidden list or a verify check. Mutation spot-check: removing `"--read-only"` from `create_argv` in a scratch copy made 9 unit tests fail. | R1a-08 (and the extra flags of R1a-01, R1a-02) |
| S3 Mounts | checked | Reading of `check_mount_source` and `forbidden_mount_roots` (data dir, checkout, config, `.env`, home from `pwd`, XDG state and cache, Docker sockets; inside, equal or ancestor; `realpath(strict=True)`, so a missing source fails; CSV-unsafe characters refused; top-level `.git` refused). The worktree root lies outside the data dir (`config.py:773`) and outside the checkout (`worktree.py:_check_root`). `--mount type=bind,…,readonly` is the only `--mount`. Unit test `test_mount_source_refusals` exists and passed. | R1a-06, R1a-08 |
| S4 Writable areas | checked | Probe: only `/tmp`, `/home/sandbox` and `/dev/mqueue` accept a new file; `/dev/shm` is absent (ENOENT). Both tmpfs mounts are `size=…,nosuid,nodev,noexec`. `PYTHONDONTWRITEBYTECODE=1` is in the argv and the image. pytest gets `-p no:cacheprovider -c /etc/sentinel/pytest.ini --rootdir=/work --basetemp=/tmp/pytest`, then `--` and node IDs re-checked against the grammar; ruff gets `--no-cache`; the argv is built from the typed request (`command_argv`). The ESC-03 docker test passed. | R1a-02 |
| S5 Secrets and environment | checked | `CONTAINER_ENV`: four variables with values, plus ten proxy variables set empty; no `-e` and no `--env-file` (argv unit test). The runner's allowlist is exactly the seven L129 names (`dockercli.py:58-66`), and unit test (g) sets the fake secrets before construction. The docker test `test_container_environment_is_the_allowlist` passed (equality with allowlist ∪ {HOSTNAME} ∪ image variables). The image variables are PATH, LANG, GPG_KEY, PYTHON_VERSION, PYTHON_SHA256 and PYTHONDONTWRITEBYTECODE, none of them secret. | R1a-07 |
| S6 Privilege | checked | `layout.py`: `10001:10001`, `/home/sandbox`, `/work`, `/etc/sentinel/pytest.ini`. The Dockerfile matches (unit test `test_fixed_values_equal_layout_py`). Probe: `uid 10001 10001 [10001]`, CapEff/CapBnd 0, NoNewPrivs 1, Seccomp 2, AppArmor docker-default (enforce). `verify_created` checks User, CapDrop ALL, no CapAdd, not Privileged, and no-new-privileges. | R1a-03 |
| S7 Bounds | checked | Argv and `verify_created`: PidsLimit, Memory, MemorySwap equal to Memory, NanoCpus. A timeout or a stop kills by the run label (`supervise` → `sweeper.sweep(RUN)`), then step 10 confirms reaping. `capture.py` holds head, tail and one chunk, cuts at line breaks, and marks non-UTF-8. Every Docker call is bounded (runner timeout; process-group kill). Docker tests passed: the timeout test, and the log test (`LogConfig.Type none`, empty `LogPath`, 1 GiB output stays within the caps). | R1a-01 |
| S12 Image | checked | The `FROM` digest `191083cdf6…51b4b` equals the brief §1 RepoDigest. pip runs `--isolated … --require-hashes --only-binary :all: --requirement` from the committed export (44 lines, `uv export --frozen --only-group sandbox`). The build context is `-- <image dir>` with `--file <image dir>/Dockerfile`, and the directory holds only the three files (unit test). `build_image` writes `settings.sandbox_image_id_file` atomically, and the health check reads the same path with `read_image_id`. The import walk test exists. No `src` module imports the builder yet (P2-10b pending), which is allowed ("at most `cli.py`"). The run path never builds or pulls (`--pull=never`). Docker build tests `test_i_…` passed. | none |
| S13 No Docker | checked | `HealthChecker.check`: daemon unreachable gives level `NONE`, `ready=False` and the reason "Docker daemon not reachable"; a missing, malformed or absent image gives "sandbox image missing: …". `_admit` raises `SandboxUnavailable` before any create or manager call. Unit tests: `test_unreachable_daemon_refuses_every_action_with_pol23`, `test_missing_image_refuses_with_pol23`. Skip hook: `docker_skip_reason` skips only for the daemon reason, with "Docker daemon not available"; both branches are unit-tested (`test_skip_only_when_the_daemon_is_unreachable`, `test_a_missing_or_stale_image_never_skips`). The image fixture builds and fails, never skips. | R1a-05 |

Not checked (outside my items, or time-boxed): S8–S11, S14 and S15 in depth (reviewer B). I read `hostgit.py` only for its isolation settings (`core.hooksPath=/dev/null`, `core.fsmonitor=`, `protocol.allow=never`, `GIT_CONFIG_NOSYSTEM`, `GIT_CONFIG_GLOBAL=/dev/null`, a private HOME). I did not test the hostile-repository canaries. Neither did I test macOS or Docker Desktop, nor a cgroup-v1 or rootless host, beyond reading `verify_created`.

## The three largest risks

1. Host services that a container can trigger lie outside the fixed flag list. The kernel `core_pattern` handler is the concrete case (R1a-01); `--ulimit` is entirely unset.
2. The sandbox trusts the daemon's default seccomp and AppArmor profiles and never verifies them (R1a-03).
3. Mount-source safety is a path check on a shared `/tmp` root, so it depends on every caller passing the manager's handle (R1a-06, R1a-08).

## Tests I wish existed

- ESC: `RLIMIT_CORE == (0, 0)`; `Seccomp: 2` and the AppArmor profile; an enumeration of every rw mount in `/proc/self/mountinfo` with a create-file probe, expecting only `/tmp` and HOME.
- `verify_created` over the effective `Mounts`: an image `VOLUME` is refused.
- The environment test with the fake secret set before the runner is built (end to end).
- ESC-09 on the production constructor path without a Docker CLI, over all four action methods.
- A mount source under the worktree root that is not this run's manager layout is refused.

## Commands run and their real output (shortened, never edited)

```
$ date -u
Fri Nov 27 08:23:05 PM UTC 2026
$ git fetch origin && git switch --detach origin/main
HEAD is now at 1d3f4f2 Board: claim P2-08, P2-10b, P2-12b, P2-14; L208 (P2-06a readings, two corrected per D14b), L209 (D18)
$ git rev-parse HEAD
1d3f4f21d5097786c9bd2e4daf2ad13d76e92c74
$ test ! -e .env && echo NO_ENV_FILE
NO_ENV_FILE
$ uv sync            # ok
$ docker version --format '{{.Server.Version}}'
29.1.3
$ uv run pytest -q -rs tests/unit/sandbox tests/unit/test_hostgit*.py
281 passed in 22.43s
$ uv run pytest -q -m docker -rs tests/integration/sandbox
waiting for the host-wide docker test lock /home/es/.cache/sentinel/docker-tests.lock
docker test session instance ID: 6b4f6632655c95e19a37b1953bd10e90
sandbox image ID: sha256:d56df5b668a9f1687067c1da4c37df9aa98f8588180bfb587cc594943660ed29
....................docker test session sweep: removed 0, remaining 0
20 passed, 1 deselected in 40.64s
$ docker ps -a --filter label=sentinel.instance=6b4f6632655c95e19a37b1953bd10e90 --format '{{.ID}} {{.Status}}'
(no output)
$ uv run pytest -q -rs -p no:cacheprovider          # the full suite, docker tests included
....docker test session sweep: removed 0, remaining 0
2090 passed, 1 deselected in 93.78s (0:01:33)
$ docker ps -a --filter label=sentinel.run --format '{{.ID}} {{.Status}}'   # after all sessions
(no output)
$ git status --short
(no output: the checkout is clean)
$ uv run ruff check .
All checks passed!
$ grep -rn "shell=True" src/sentinel
(no output)
# mutation spot-check (scratch copy outside the repository, "--read-only" removed from create_argv)
$ PYTHONPATH=<scratch>/src .venv/bin/python -m pytest -q -p no:cacheprovider tests/unit/sandbox/test_sandbox_launch_argv.py tests/unit/sandbox/test_sandbox_run_fake.py
9 failed, 49 passed in 1.77s
# probe 1 (label sentinel.review=ea4e2b7e6209; the launch flags of create_argv; the built image)
RLIMIT_CORE (-1, -1)  RLIMIT_MSGQUEUE (819200, 819200)  Seccomp 2  NoNewPrivs 1  CapEff 0
apparmor docker-default (enforce)  WRITABLE /tmp  WRITABLE /home/sandbox  WRITABLE /dev/mqueue
no /dev/shm ENOENT  no / EROFS  no /work EROFS   exit=0
# probe 2 (label sentinel.review=96d94f34fd54; probe 1 flags plus --ulimit core=0 --ulimit msgqueue=0)
RLIMIT_CORE (0, 0)  RLIMIT_MSGQUEUE (0, 0)  no /dev/mqueue EMFILE  cannot raise core limit: ValueError   exit=0
$ docker ps -a --filter label=sentinel.review=<each id> --format '{{.ID}}'
(no output, both)
```

## Re-check (16 L-K9: the same reviewer, given the findings and the fix)

- Date: 2026-11-27, started 21:04:18 UTC (`date -u`).
- Reviewed: `origin/p1/P2-12b-fix-05a` = `47fd8c7f7f9c31545ed3929dccdea3207e7a4fb4`, against its base `ea5b30f36d8f74a74d7f3939aee4f28795630029` (`git diff ea5b30f..47fd8c7`: 16 files, +628 −62; one commit). My worktree was gone, so the commit was exported with `git archive` to `scratchpad/recheckA/` (`NO_ENV_FILE`), then `uv sync`. The main checkout was not touched beyond `git fetch origin`. I did not read the author's notes.
- R1a-04 is not in this diff. At `origin/main` `44b5d16`, `cli.py` has no `import subprocess` and uses `HostGit` (`_host_git(settings)`, line 245). I confirmed this by grep only; I did not review that change.

| Finding | Status | Evidence |
|---|---|---|
| R1a-01 core dumps | **fixed** | `ULIMITS = (("core",0,0),("msgqueue",0,0))`; `create_argv` adds `--ulimit core=0 --ulimit msgqueue=0`; `verify_created` requires exactly that set. The new ESC test asserts `RLIMIT_CORE == (0, 0)` and that `setrlimit(..., (1, 1))` raises. It passed in the docker run below. |
| R1a-02 `/dev/mqueue` | **fixed** | ESC-03 now asserts that `open("/dev/mqueue/probe","w")` fails, and walks `/proc/self/mountinfo`, asserting that only `/tmp` and HOME accept a new file. It passed. |
| R1a-03 seccomp/AppArmor | **fixed** | The health check reads `docker info --format '{{json .SecurityOptions}}'` and is not ready with "Docker seccomp profile not in force" when seccomp is absent, unconfined or unreadable. `verify_created` requires `SecurityOpt == ["no-new-privileges"]` exactly. ESC-08 asserts `Seccomp: 2`, and `docker-default` when the daemon lists AppArmor. This daemon answers `["name=apparmor","name=seccomp,profile=builtin","name=cgroupns"]`. Probe with the real runner, only `info` rewritten to `profile=unconfined`: `health: Docker seccomp profile not in force`; `run refused: SandboxUnavailable - Docker seccomp profile not in force`; `docker verbs called: ['version', 'info', 'version', 'info']` (no create); `containers with the run label: (none)`. |
| R1a-05 ESC-09 skip | **fixed** | The `skipif` is gone. The test uses the production constructor (no `runner`), is parametrized over `run`, `prepare_from_revision`, `prepare_from_tree` and `release`, and asserts no new file under the worktree root and no container with the run label. It ran rather than skipped (result below). |
| R1a-06 mount source | **fixed** | `check_mount_source(..., run_id=...)` requires `<real root>/sentinel-run-<run_id>/wt-(rev\|tree)-<16 hex>`, with the worktree and its run directory owned by this UID. The `DOCKER_HOST` unix socket joins the forbidden roots. A unit test pins both layout copies to `worktree.py`. Probe on the real file system: `ACCEPTED own layout, run A`; refused: `own layout, asked as run B`, `other dir under root`, `symlink in layout to other dir`, `lower-case run dir`, `nested wt below a worktree`, and `root itself`. |
| R1a-07 env test order | **fixed** | The fake secret is set before `make_rig(docker_session)` builds the runner. |
| R1a-08 effective mounts | **fixed** | `verify_created` requires `inspect["Mounts"]` to hold exactly one bind, source as given, destination `/work`, `RW` false. Probe with real `docker create` output, using the exact `create_argv` plus `sentinel.review=4e03dd1992a6`: the clean launch gave `problems: []`, `Mounts types: ['bind']`; with an anonymous volume (what an image `VOLUME` makes) it gave `problems: ['effective mounts']`, `Mounts types: ['bind', 'volume']`. Both containers were removed with `rm --force --volumes`; `left: (none)`. |

Your extra points:

- **"Unknown answers alive" when `docker ps` fails.** `_run_alive` returns `found is None or bool(found)`, and `LabelSweeper.list` returns None for any call that is not ok. The new unit test `test_run_query_answers_alive_when_the_listing_fails[ps_fails, ps_times_out]` passed.
- **Commands of one run serialised.** A process-wide `_RUNS_IN_FLIGHT` set refuses a second concurrent command of the same run with `LaunchRefused`, before anything is created and without reaping the first. The run query of any `DockerSandbox` object answers "alive" while a command is in flight. Unit tests passed: `test_a_second_command_of_the_same_run_is_refused_not_killed` and `test_another_sandbox_object_answers_alive_while_a_run_is_in_flight`.
- **A killed command is never a result.** `supervise` marks `killed` for a return code below 0 or of 128 and above (a label kill from outside, the OOM killer, the CLI backstop), and then reports `exit_code=None`. Unit test `test_a_command_ended_by_a_signal_is_killed_never_a_result[137, 143, -9]` passed.

New observations (not blocking, not regressions of this diff):

- **N1 (Low, pre-existing; S8, reviewer B's area).** `run` enters `_tracking` only after `_admit`, that is, after the permit and the four health-check calls. In that window a run query answers from the listing ("none") although `run` has been entered. This matters only if a file tool of the same run runs concurrently with `run_tests`. Fix: enter `_tracking` before `_admit`. A concurrent second command is then also refused before its permit is spent.
- **N2 (Low, for pass 2 and P2-08).** Docker CLI exit codes 125–127 (a daemon or CLI error, a command that cannot run) are still reported as the command's `exit_code`. P2-08 must not read them as a test outcome, for example as a failing reproduction.

No new blocking problem found.

Re-check commands and their real output (in `scratchpad/recheckA`, the export of 47fd8c7):

```
$ uv run pytest -q -rs -p no:cacheprovider tests/unit/sandbox
218 passed in 21.67s
$ uv run pytest -q -rs -p no:cacheprovider tests/integration/sandbox tests/integration/tools/test_tools_run_tests_docker.py
waiting for the host-wide docker test lock /home/es/.cache/sentinel/docker-tests.lock
docker test session instance ID: ee63cc6b2eb0ed3ae0a5d3628a937d96
sandbox image ID: sha256:d56df5b668a9f1687067c1da4c37df9aa98f8588180bfb587cc594943660ed29
............................docker test session sweep: removed 0, remaining 0
28 passed in 190.11s (0:03:10)          # no skip line under -rs: ESC-09 ran for all four methods
$ uv run pytest -q -p no:cacheprovider -m "not docker" tests/unit
2252 passed, 1 deselected in 67.21s (0:01:07)
$ uv run ruff check .
All checks passed!
$ docker ps -a --filter label=sentinel.instance=ee63cc6b2eb0ed3ae0a5d3628a937d96 --format '{{.ID}} {{.Status}}'
(no output)
$ docker ps -a --filter label=sentinel.review --format '{{.ID}}'
(no output)
```

**Re-check verdict: MERGE.** All my findings are fixed and confirmed: R1a-01, R1a-02, R1a-03, R1a-05, R1a-06, R1a-07 and R1a-08 in 47fd8c7, and R1a-04 on main. No new blocking problem. N1 and N2 are Low and need not block this merge. The branch is based on `ea5b30f`; main has since changed `worktree.py` and `materialise.py`. Both still use `sentinel-run-` and `wt-(rev|tree)-<16 hex>`, which is what the new launch check expects. Re-run the sandbox suites on the merge result.
