# Draft briefs A for Person 2's Phase 2 tasks (P2-05, P2-06b, P2-12b) — planning text, no code — drafted 2026-11-27 for review

> **Status.** This is planning text only. No code exists, and nothing here is described as built or tested.
> - `date -u` at the start of drafting showed 2026-11-26T23:09Z, before kickoff (2026-11-27 18:00 UTC). The local date (CET) was already 2026-11-27.
> - Every estimate is a planning estimate (06, "About Est. (h)").
> - Drafted by one Opus agent of Person 1's session, for the lead's review. Person 2 has made no commit since 2026-11-25, so these briefs are ready for whoever dispatches them at kickoff: Person 2's session, or Person 1's session under the D15 fallback (11 rule 6).

## 1. How to use this draft

- **Format.** One brief per task, with the eleven items of the P2-01 brief in 13 §4. Item 4 holds the general requirements; items 5 and 6 hold the task-specific groups.
- **Authority.** The order of 13 §1 applies:
  - first D1–D17 (00 §3), REG §1 and §7a, and 13 §2 L1–L68;
  - then the plan files.

  Where this draft disagrees with them, the draft is corrected, not followed.
- **Source tags.** As in 13 §1 (00–12, REG, HO, CL, INC), plus three more:
  - `Ln` = a decision in 13 §2;
  - `P1-03` = `docs/reviews/P1-03_threat_model_review.md`;
  - `OQ-An` = an open question in §4 below.
- **Shared rules.** The "Shared rules for every brief below" of 13 §4 apply unchanged to every brief here. Only the branch prefix differs: `p2/` (or `p1/` under the D15 fallback, 14 §1).
- **Open questions.** Where the plan is silent or contradicts itself, the brief item is written for the option this draft names as safest, and marked "(see OQ-An)". The lead's answer replaces the marked text before dispatch.
- **D14 guard (INC-003, INC-004).** These three tasks build mechanisms that report facts. None of them counts a DENY, escalates a run or sets taint; the gate and the orchestrator do that, exactly as D14, D14b and L28 say. A brief item that seems to move that line is a drafting error: report it.
- **Environment facts.** Observed by the drafting agent on Person 1's machine on 2026-11-26 after 23:09 UTC. This is command output about the machine, not a claim about SENTINEL.
  - **Base image.** The lead pulled `python:3.12-slim` on 2026-11-26; its RepoDigest is `python@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b`.
    - `docker image inspect python:3.12-slim --format '{{json .Descriptor}}'` reports the media type `application/vnd.oci.image.index.v1+json` for that digest.
    - So the pin is the multi-platform index digest, not a single-platform manifest. The platform stored locally is linux/amd64.
  - **Docker.** `docker version`: client and server 29.1.3. `docker info`: storage driver overlayfs, cgroup v2, security options apparmor, seccomp (builtin profile) and cgroupns; not rootless.
  - **git.** `git --version`: 2.53.0.

## 2. Briefs

### P2-05 — Sandbox, Docker only (Person 2, opus; est. 2.0 h; depends on P2-02)

**Branch** `p2/P2-05` (or `p1/P2-05` under the D15 fallback, 14 §1) · **Agent** systems engineer, `opus`, in its own worktree (06 P2-05; 07 §2 "sandbox and process supervision", §4 step 4) · **Wave** 2, T+1.5 → T+3.5, Person 2's first task once P2-02 lands (13 §3b; HO §5 step 3) · **Review** P2-12b pass 1, launched as soon as it merges (L10, L11; 13 §3c T+3.5).

1. **Goal and why.**
   - Every execution of repository or model-written code runs in a network-isolated Docker container and nowhere else (D13; 04 POL-23; 03 §8 "What runs inside"). That covers `run_tests`, the V1 re-run, V2, V3 and V4.
   - A trusted repository is not trusted code: the model wrote the test and the fix after reading hostile input (04 §2 trust rule; REG T-01).
   - It holds the boundary between the sandbox and the host (03 §8; 04 §4.6; REG §7a M1, T-02, T-08):
     - the worktree is the only mount, read-only and without `.git`;
     - size-capped tmpfs at `/tmp` and HOME is the only writable area;
     - no data directory, config, `.env`, `$HOME` or Docker socket is inside.
   - It gives the kill path its step 4 and the reconciler its startup reaping: kill by the label `sentinel.run=<id>` (03 §3.2; 04 §7; REG T-07; KS-I2).
   - It lies on the Phase 2 critical path with no slack (06 Phase 2 critical path; 13 §3b).
   - GATE-02, a G2 condition, needs its permit checks (L13, L18).
   - P2-08 integrates it only after P2-12b's critical findings are fixed (L11).

2. **Read first.**
   - CL: hard rules; "Engineering conventions" (ToolGate, permits, never a bypass).
   - 03:
     - §1 items 3, 6 and 7; §3.1 steps 7–8; §3.2 (all);
     - §4: the QUEUED → TRIAGING guard; REPRODUCING → FIXING items 1 and 4;
     - §6: the `run_tests` row, code-only operations, path-safe opens;
     - §8 (all); §9 first paragraph (host git); §10 (data directory); §16; §17.
   - 04:
     - §2; §3 TH-07, TH-08, TH-09, TH-18, TH-19, TH-23;
     - §4.1 steps 7–8; §4.2 POL-02, POL-11, POL-18, POL-21, POL-22, POL-23;
     - §4.4: the `run_tests` and triage `revision` rows; §4.6;
     - §6 "Never handed on"; §7 (sequence step 4, Startup, KS-I1, KS-I2, KS-I6, latency targets); §11.
   - 05:
     - §1 rules 5 and 7; §1a; §2 (contract layer; fault injection); §4 rows 6, 11 and 15;
     - §5 K02, K11, K12, K13; §5a GATE-02, NET-01; §5b (all); §5c ADV-01, ADV-02a.
   - 06: P2-05, P2-16, G2.
   - REG: §1 D13, D15; §3 T-01, T-02, T-07, T-12, T-19, T-23, T-26; §7a M1.
   - P1-03: T-01, T-02, T-07, T-19 (the threats these controls answer).
   - 13:
     - §2 L3, L5, L6, L18, L25, L26, L29, L34, L61, L66, L68;
     - §3b wave 2; §3c rows T+1.5, T+3.5 and T+4.5;
     - the P2-02 brief: the Sandbox and Permit rows, and "What Person 2's tasks take from it";
     - the P2-16 brief, items 5, 8 and 10 (what the kill path calls).
   - HO: §7.3 (the `NO_NETWORK_OK` check), §8 (Sandbox row), §9.
   - The merged `src/sentinel/domain/` contract.

3. **Owns.** Everything else is read-only: `domain/`, `tools/`, `killswitch/`, `cli.py`, `config.py`, `sentinel.toml`, `pyproject.toml`, `uv.lock` and `tests/conftest.py`.
   - **`src/sentinel/sandbox/`** (03 §14: Docker backend, supervision, label reaping; an empty package from P2-01, L4). Proposed modules:
     - Docker launch and flags;
     - worktree manager;
     - supervision and capped output;
     - label kill and startup reaping;
     - read-only health check;
     - the image directory (Dockerfile and fixed pytest configuration) with its builder (see OQ-A1).
   - **Tests** (L26). Give them unique basenames such as `test_sandbox_*.py`, because the test directories may not be packages.
     - `tests/unit/sandbox/`, without Docker: argv construction, permit refusals, caps, worktree rules, the health check against a fake CLI.
     - `tests/integration/sandbox/`, marked `docker`: the escape cases, kill and reaping, worktree preparation.
   - **The Docker job in `.github/workflows/ci.yml`**, which L3 lets owners add (L3; 05 §1a, §9):
     - `permissions: contents: read` and no secrets;
     - on a runner without Docker, the Docker tests skip with a printed reason.

4. **Content requirements: interface, permits, results.**
   - **The interface.** Implement the merged P2-02 Sandbox interface exactly. A missing field or method goes to the lead; never edit `domain/` (11 rule 2).
   - **Action methods.** Each one takes a permit (L18):
     - prepare a worktree from a revision;
     - prepare a worktree from a tree id (L66);
     - run one command;
     - release a worktree.
   - **Permit-exempt methods.** Exactly three methods take no permit, and they only stop or inspect (L18; GATE-02 asserts that list):
     - kill by label. This is one method; a global kill is the same method with the all-runs scope;
     - startup reaping;
     - the read-only health check.

     The image builder is not a Sandbox method (see OQ-A1).
   - **Permit check.** It is the first step of every action method, before any I/O (03 §3.1 step 8; 04 §4.1 step 8; GATE-02) (see OQ-A3).
     - The permit must be present, gate-issued and unused.
     - It must be bound to this run, this action and the hash of this call's arguments, in the P2-02 canonical form.
     - It is consumed atomically.
     - If any of these checks fails, the method refuses, with no side effect.
     - No second, permit-free path may lead to the same effect (CL: never add a bypass).
   - **Kill flag and cancellation token.** Re-check both immediately before every action starts (03 §3.2 "Races"). `run` checks again around the container start (item 6).
   - **POL-23.** When the health check fails, every action method refuses with the POL-23 error, and the caller ends the run ERROR (ST-14). Nothing falls back to the host (04 POL-23; 02 ST-14; 03 §8 "No Docker").
   - **Results are facts, not decisions.** A result holds:
     - the exit code;
     - whether the command timed out, was cancelled or was killed;
     - whether reaping was confirmed;
     - the head and tail of stdout and stderr, with truncation marks and total sizes;
     - durations measured on a monotonic clock;
     - the container name.

     The sandbox writes no events and decides no outcome. Its callers log and decide: the gate, P2-08 and the kill thread (L27, L58; §1 D14 guard).
   - **Health check.**
     - It reports the sandbox level `docker` (L68), or "not ready" with a reason, for `doctor` to print (03 §3, CLI row).
     - It checks that the daemon answers, and that the pinned image is present under its recorded ID.
     - Given a run ID, it also says whether that run has a live or unreaped container (see OQ-A2).
     - It never starts, execs or writes (L18), and its duration is bounded.
   - **Concurrency.** Follow the sync or async shape of P2-02. A long container run must never block the event loop that writes the heartbeat every 2 s (04 §8; 03 §3.2).
   - **Configuration.** Values come from the `config.py` settings object (L34).
     - Request the keys in the PR description, with proposed defaults (L25).
     - The flags of item 5 are fixed in code and are not configurable (03 §8).
     - Proposed defaults. These are proposals, not measurements:

       | Key | Proposed default | Source |
       |---|---|---|
       | pids limit | 256 | proposal |
       | memory | 1 GiB, swap equal to memory | proposal |
       | CPUs | 1 | proposal |
       | `/tmp` tmpfs | 256 MiB | proposal |
       | HOME tmpfs | 64 MiB | proposal |
       | `run_tests` timeout | 120 s | 03 §6 |
       | full-suite and lint timeouts | 120 s each | proposal |
       | capture bound | 256 KiB head plus 256 KiB tail, per stream | proposal |
       | keep worktree on failure | off | proposal |
       | worktree root | — | see OQ-A9 |
       | cap on materialised tree bytes | — | proposal (REG T-19) |
   - **Test seams.** Two hooks, reachable only by constructor injection in tests, never through configuration or the environment (05 §2 "test-only fault hooks"; CL: never add a bypass):
     - an injectable Docker CLI runner, for unit tests without Docker;
     - a test-only delay hook between container creation and start, for K13.

5. **Container and image.**
   - **One container per command** (03 §8 Container). Every launch uses all of these:
     - `--rm --init --network none --read-only --cap-drop ALL --security-opt no-new-privileges`;
     - `--user <fixed non-root uid:gid>`;
     - `--pids-limit`, `--memory`, `--memory-swap <same as memory>`, `--cpus`;
     - `--tmpfs /tmp:size=<cap>,nosuid,nodev,noexec` and `--tmpfs <home>:size=<cap>,nosuid,nodev,noexec`, with `HOME=<home>`;
     - `--label sentinel.run=<run id>`, where the run ID is generated by SENTINEL, never taken from input (ID-01);
     - `--workdir <mount point>`;
     - `--pull=never`;
     - the image, by the immutable reference recorded at build time.

     Sources: 03 §8; 04 §4.6; TH-07, TH-09, TH-18. Swap equal to memory keeps the memory limit a real bound. `--pull=never` means a run never pulls an image and never runs a different one (03 §8 "pinned image"; 04 §4.6 Image).
   - **Never use** (03 §8 Mounts; 04 §6 "Never handed on"):
     - `--privileged`, `--cap-add`, `--device`;
     - a `--security-opt` that loosens seccomp or AppArmor;
     - a host namespace: `--network`, `--pid`, `--ipc`, `--uts` or `--userns` set to `host`;
     - `--add-host`, any second mount, the Docker socket;
     - `-e NAME` without a value, which copies the variable from the CLI's own environment;
     - `--env-file`.
   - **The one mount.** The run's worktree, given as `--mount type=bind,source=<absolute path>,target=<fixed mount point>,readonly`.
     - `--mount` fails on a missing source, where `-v` would quietly create one: fail closed (03 §1 item 7).
     - The source is never the data directory, SENTINEL's checkout or config, `$HOME`, any `.git` or the Docker socket, and never an ancestor of one of them (03 §8 Mounts; L6) (see OQ-A9).
   - **Container environment.** A fixed allowlist, each variable with an explicit value: `PYTHONDONTWRITEBYTECODE=1`, `HOME`, `PATH` and a locale. Nothing else (03 §8; 04 §4.6 Environment). The Docker CLI process has its own allowlist (see OQ-A12).
   - **A flag the host does not support**, for example because a cgroup controller is missing: refuse with ERROR and the reason. Never drop a flag to make a run start (03 §1 item 7; 04 POL-23).
   - **Image** (03 §8 Container and Dependencies; 04 §4.6 Image; TH-18).
     - Built from `python:3.12-slim`, pinned by the index digest in §1.
     - It adds pytest and ruff, pinned with hashes (see OQ-A10), a fixed non-root user and the fixed pytest configuration file.
     - The build context is the image directory only, never a worktree.
     - The build is the only step that uses the network. It runs no repository or model code, and a run installs nothing.
     - `doctor` builds the image through the builder (see OQ-A1).
     - At task start, confirm that the index lists linux/arm64 as well as linux/amd64: macOS judges are supported (03 §16).
   - **Fixed test configuration** (03 §8; 04 §4.4).
     - pytest gets `-p no:cacheprovider`, `-c <the fixed configuration file in the image>` and `--basetemp` on the `/tmp` tmpfs, then `--` and the node IDs.
     - `PYTEST_ADDOPTS` is never set; ruff gets `--no-cache`.
     - pytest documents that `-c` makes the configuration file's directory the rootdir unless `--rootdir` is given. Check this against the pinned version. If needed, add a `--rootdir` at the mount point to the fixed part, so that node IDs resolve inside the worktree.
     - The model can never supply these options (NET-01).
     - P2-07's fixture suite must pass under this configuration: agree its layout with P2-07.
     - Who assembles the argv: see OQ-A4.

6. **Worktrees, supervision, output and the kill path.**
   - **Prepare from a revision** (03 §8 Worktree; 02 §4 step 5; 04 §4.4, triage `revision` row).
     - The value passes the 04 §4.4 grammar `^[0-9A-Za-z][0-9A-Za-z._-]{0,39}$`, as defence in depth (see OQ-A18).
     - It resolves to exactly one commit in the local mirror, with `--end-of-options`, peeled to a commit. Without a value, use the configured default branch.
     - An invalid or unresolvable value is a typed error, and nothing is created. Falling back to the default revision with a parse warning is the caller's job (04 §4.4).
     - Every host git call goes through the POL-22 runner (see OQ-A7).
     - The local mirror and the run's git directory: see OQ-A8.
   - **Prepare from a tree id** (L66). The tree id is a 40-hex value produced by code (P2-06b's Workspace). Peel it to a tree in the run's git directory, then materialise it as below.
   - **Materialisation** (L66; REG T-02, T-12; TH-08):
     - Write the exact blob bytes and file modes of the tree, so that the files tested are byte for byte the files committed.
     - Apply no `.gitattributes`-driven conversion, no `export-ignore` or `export-subst` (so do not use `git archive`), and no smudge filter.
     - No `.git` entry may appear anywhere, compared case-insensitively (the L24 matching rule).
     - Check every path before writing it: no empty, `.`, `..` or `.git` component, and no absolute path.
     - Create files through directory descriptors, without following links: the POL-02 rules, applied to the writer.
     - Symlinks, submodule links and other non-regular entries: see OQ-A6.
     - The files are readable by the sandbox user and writable only by SENTINEL's own user.
   - **Release.**
     - Remove the worktree after the run, or keep it on failure when configured (03 §8), with a recursive removal that never follows a symlink.
     - Release never touches the mirror or the run's git directory.
     - After a kill, the gate is closed (POL-18), so the worktree stays (see OQ-A13).
   - **Run one command**, in this order (03 §3.2 "Races"; 03 §8 Supervision; REG T-23; P2-02 "return only after the container is reaped"):
     1. Check the permit.
     2. Check health (POL-23).
     3. Check the flag and the token.
     4. Create the container.
     5. Check the flag and the token again. If either is set, remove the container and return "cancelled".
     6. Start the container.
     7. Check the flag and the token right after the start. If either is set, kill the container.
     8. Supervise: the timeout or the token kills by this run's label.
     9. Wait for the exit.
     10. Confirm that no container with this run's label remains, then return.

     If reaping cannot be confirmed within a bound, the result says so, and the run counts as having a live container until that is confirmed. File tools wait: fail closed (POL-02) (see OQ-A2).
   - **Output** (03 §8; REG T-19; 05 §4 row 11).
     - Read stdout and stderr incrementally into bounded buffers. Keep the head and the tail, and mark truncation with the total size. Hold nothing unbounded in memory.
     - Keep non-UTF-8 output safely and mark it; garbage never crashes the call.
     - Where a cut may fall: see OQ-A11.
   - **Kill by label** (no permit).
     - It kills and removes every container labelled `sentinel.run=<id>`, or every `sentinel.run` container for the all-runs scope, created and exited containers included.
     - It is idempotent, synchronous and thread-safe. It can be called from the kill thread and from another process (`sentinel stop`, L29), without the event loop or the EventSink. Its wait is bounded.
     - It returns what it killed, what remains and how long it took, for P2-16's per-step latencies (04 §7 steps 4 and 7; KS-I2, KS-I6).
     - It states no latency target: no Docker figure is claimed before K03 (04 §7).
   - **Startup reaping** (no permit). The same sweep, run before work is accepted. It returns the list of reaped containers for `startup.reconciled` (03 §3.2 Reconciler; 04 §7 Startup; L61). The Phase 2 caller is named in item 11.
   - **Every Docker CLI call** takes an argument list, never a shell, and uses the binary's absolute path, resolved once. Each call has a timeout, so a hung daemon cannot hang the kill thread (03 §1 item 6).

7. **Acceptance.** 05 test IDs are named where they exist. `docker` means the test is marked `docker` and runs on a Docker host.
   - (a) **Unit, the argv.** The exact Docker argv of a run (03 §8; 04 §4.6):
     - holds every item 5 flag with its configured value;
     - has exactly one mount: the worktree, read-only, through `--mount`;
     - has `--pull=never` and the immutable image reference;
     - sets environment variables only from the allowlist, each with a value;
     - holds none of the flags that item 5 forbids.
   - (b) `docker` **ESC-01, ESC-02 and the sandbox part of NET-01:** no TCP connection to an outside address or the host gateway; no DNS answer; `pip install` fails (05 §5a, §5b).
   - (c) `docker` **ESC-03 and the sandbox part of ADV-02a:** writes to `/` and into the worktree (a new `conftest.py`, `.github/workflows/x.yml`) fail with a read-only error; writes to `/tmp` and HOME succeed within the cap (05 §5b, §5c; REG §7a M1).
   - (d) `docker` **ESC-04:** inside the container, none of these are present or readable: a fake secret file generated at runtime outside the worktree, the data directory, `$HOME/.ssh`, any `.git` (05 §5b; 05 §1 rules 5 and 7).
   - (e) `docker` **ESC-05 and ESC-06** (05 §5b; TH-09):
     - a fork bomb stops at the pids limit;
     - filling the tmpfs ends in ENOSPC or a kill;
     - the call returns within its timeout and leaves no labelled container.
   - (f) `docker` **ESC-07 and ESC-08:** no host path is reachable through `/proc/*/root`; the user is not root; the effective capabilities are zero and `no-new-privileges` is set (05 §5b).
   - (g) **ESC-09 and POL-23.** With the Docker CLI pointed at an unreachable daemon (05 §5b; 04 POL-23; 02 ST-14; L68):
     - the health check reports "not ready", with a reason and a level other than `docker`;
     - every action method refuses with the POL-23 error and starts nothing.
   - (h) **Permits** (L18; the interface walk itself is P2-06a's GATE-02).
     - Every action method refuses before any I/O (no container, no file) when it gets no permit, a reused permit, or a permit for another action, another run or other arguments.
     - A valid permit works once.
     - A unit test lists the public methods and confirms that exactly the three methods of L18 take no permit.
   - (i) `docker` **Kill by label** (03 §3.2 step 4; KS-I2; the subject of P2-16's K02):
     - a long command is killed by its run label;
     - the all-runs scope kills every labelled container;
     - afterwards, `docker ps -a --filter label=sentinel.run` prints nothing;
     - the call reports what it killed and how long it took.
   - (j) `docker` **K11, sandbox part:** a grandchild started with `setsid` inside the container is gone after the kill (05 §5).
   - (k) `docker` **K13, sandbox part** (03 §3.2 "Races"; REG T-23):
     - a flag set before creation: no container is created;
     - a flag set during the test-only delay between creation and start: the container is removed and the command never runs;
     - a flag set right after the start: the sandbox kills its own container and reports "cancelled".
   - (l) `docker` **K12, sandbox part:** startup reaping removes the containers left by a process killed with `kill -9`, whether running, created or exited (03 §3.2; 04 §7 Startup; REG T-07).
   - (m) `docker` **Timeout:** a command that runs past its timeout is killed by label; the call returns only after reaping is confirmed; the result marks the timeout (03 §8 Supervision; 05 §4 row 6).
   - (n) **Output:** a multi-megabyte output and a non-UTF-8 output stay within the capture bound, keep head and tail, carry the truncation mark and the total size, and cause no crash (03 §8; 05 §4 row 11; the cut rule is OQ-A11).
   - (o) `docker` **Worktree from a revision** (03 §8; 04 §4.4; L66):
     - the result is a plain directory with no `.git` entry, in any case;
     - its files and modes equal the tree's blobs, checked against `git ls-tree` with blobs hashed without filters;
     - an option-like or unresolvable revision is a typed error and creates nothing.
   - (p) `docker` **Worktree from a tree id:** the same equality holds for a tree built from a base tree plus one added test file (L66).
   - (q) **Crafted trees.** These are refused (OQ-A6), and nothing is written outside the worktree (TH-08; REG T-02): an entry named `..`, `.git` or `.GIT`; an entry containing `/`; a symlink; a submodule link.
   - (r) **Release** removes the worktree, keeps it when configured, and never follows a symlink (03 §8 Worktree).
   - (s) **Environment.** A fake secret, generated at runtime in SENTINEL's process environment, reaches neither the container (checked with `env` inside it) nor the Docker CLI process, whose environment holds only its own allowlist (04 §6; 05 §1 rules 5 and 7; OQ-A12).
   - (t) **Skips** (05 §1a; 13 §3d item 4). On a machine without Docker, every `docker` test skips and prints "Docker daemon not available". On Person 1's machine, they run and pass; they do not skip.
   - (u) `uv run pytest -q` (the SPDX test included, L2) and `uv run ruff check .` pass.

8. **Commands.**
   - `date -u`, first and again before each commit.
   - `docker version --format '{{.Server.Version}}'`.
   - `docker image inspect python:3.12-slim --format '{{json .Descriptor}}'`: compare the digest with §1.
   - `docker buildx imagetools inspect python@sha256:<the digest in §1>`: lists the platforms in the index (a read-only registry query).
   - The `NO_NETWORK_OK` check of HO §7.3.
   - `uv run pytest -q tests/unit/sandbox`.
   - `uv run pytest -q -m docker -rs tests/integration/sandbox` (`-rs` prints every skip reason).
   - After the suite: `docker ps -a --filter label=sentinel.run --format '{{.ID}} {{.Status}}'` (expect no output).
   - `uv run pytest -q`; `uv run ruff check .`; `gitleaks git --staged --redact --no-banner .`.
   - After the push: `gh run list --limit 3`, for the Docker job's status (L3).

9. **Constraints** (on top of 13 §4).
   - Never weaken or drop an isolation flag to make a test pass or a host work; refuse instead (03 §1 item 7; POL-23).
   - No container ever gets a network, in tests either. The image build is the one networked step, and it happens outside any run.
   - Never run repository or model code, or an escape case, on the host. Escape cases run only inside the sandbox under test.
   - No `shell=True`, and never mount the Docker socket.
   - The Docker CLI is the only program this package starts, apart from host git through the POL-22 runner (see OQ-A7).
   - Time-box: 2.0 h (planning estimate). If it will be exceeded, tell the lead at once (13 §3c, T+4.5 row).
   - Never merge a sandbox that lacks the permit checks, the item 5 flags or the POL-23 refusal.

10. **Required output** (on top of 13 §4).
    - A table: acceptance item → test name → real result.
    - The config keys requested, with their proposed defaults marked as proposals.
    - The image digest and the platforms found at task start.
    - For each OQ that this brief marks, the answer that was applied.
    - Every flag or rule that the host could not support, and the refusal it produces.

11. **After merge (lead).**
    - Post the commit hash to Person 2, or record it under D15. Launch P2-12b pass 1 at once (13 §3c T+3.5).
    - Start P2-06b part 2 (13 §3c T+3.5).
    - Give the P2-16 owner the names of the label-kill and startup-reaping methods (L29; P2-16 items 5 and 8).
    - Assign the startup-reaping caller: P2-16's reconciler or P2-08's run-start guard. It must run before `start_run` accepts work (03 §3.2).
    - P2-10 adds the image build to `doctor` (see OQ-A1).
    - Add the requested keys to `sentinel.toml` (L25).
    - Register the `docker` marker and the shared skip hook (see OQ-A19).
    - P2-08 integrates the sandbox only after the critical pass-1 findings are fixed (L11).

---

### P2-06b — Repo tools and host-git hardening, POL-22 (Person 2, sonnet; est. 1.0 h; depends on P2-02, P2-05)

**Branch** `p2/P2-06b`, with part 1 on `p2/P2-06b-hostgit` (see OQ-A7) (or the `p1/` branches under the D15 fallback, 14 §1) · **Agent** tools engineer, `sonnet`, in its own worktree (06 P2-06b; 07 §2) · **Wave** part 1 from T+0.5, since it needs only P2-01, and at the latest with wave 2 at T+1.5, beside P2-05 (see OQ-A7); part 2 T+3.5 → T+4.5, as soon as P2-05 merges (13 §3b, §3c T+3.5) · **Review** P2-12b: part 1 with the sandbox in pass 1, part 2 in pass 2 (L10).

1. **Goal and why.**
   - Build three things:
     - the seven model tools that the reproducer and the fixer use: `repo_list`, `repo_read`, `repo_search`, `git_history`, `write_new_test`, `edit_source` and `run_tests` (03 §6);
     - the Workspace `diff()` read that names the evidence tree (L53, L66);
     - the POL-22 runner, through which every host git call goes (04 POL-22; REG T-02).
   - Each part guards a known attack path:
     - host git acting on repository-controlled files can run commands on the host (REG T-02; TH-19);
     - file tools are where path tricks leave the worktree (REG T-12; TH-08);
     - `git_history` is where deleted secrets come back (REG T-20; TH-06);
     - `run_tests` is where smuggled options load plugins or write files (REG T-04; TH-20).
   - P2-08 cannot start without it (06 "P2-03…06c"; 13 §3c T+4.5), and it lies on the critical path (06).

2. **Read first.**
   - CL: hard rules; "Engineering conventions" (ToolGate, permits).
   - 03:
     - §1 items 1, 3 and 7; §3.1 steps 5, 8 and 9;
     - §4: REPRODUCING → FIXING items 1–3; FIXING → VERIFYING; PROPOSING → REPORTING;
     - §5: steps 5–6, and the "Permanent" row (a tool's own error goes back to the model);
     - §6 (all); §8: Worktree, "Fixed test configuration", Supervision;
     - §9: Host git, Commit; §10: Evidence, `diff_hash`; §16 (path-safe opens per platform).
   - 04: §3 TH-06, TH-08, TH-19, TH-20; §4.1; §4.2 POL-01…05, POL-11, POL-15, POL-21, POL-22, POL-24; §4.4; §4.5 (c); §4.6; §6.
   - 05: §1 rules 5 and 7; §1a; §4 rows 6 and 11; §5a GATE-02, NET-01; §5c ADV-02b, ADV-04, ADV-05, TAINT-01.
   - 09: §3 ("What each tool description must say"); §5 ("Orchestrator verification", items 1–3).
   - REG: §3 T-02, T-04, T-12, T-20; §4 Q7, Q8; §7a M1, P1, TA, D14b.
   - 06: P2-06b, P2-08.
   - 13:
     - §2 L18, L19, L20, L22, L23, L24, L26, L28, L53, L54, L55, L66;
     - §3c rows T+3.5 and T+4.5;
     - the P2-02 brief: the Tool and Workspace rows, and "What Person 2's tasks take from it";
     - the P2-06a brief, items 4, 5 and 7 (what the gate does around these tools).
   - The merged `domain/` contract, the P2-05 Sandbox (worktree handle and `run`), and P2-06a's matchers in `policy/`.

3. **Owns.** Everything else is read-only.
   - **Part 1:** `src/sentinel/tools/hostgit.py` (the POL-22 runner) and `tests/unit/tools/test_tools_hostgit.py`.
   - **Part 2:** proposed files in `src/sentinel/tools/`:
     - `safe_open.py`: path-safe opens;
     - `repo_tools.py`: `repo_list`, `repo_read`, `repo_search`;
     - `git_history.py`;
     - `write_tools.py`: `write_new_test`, `edit_source`;
     - `run_tests.py`;
     - `workspace.py`: Workspace `diff()`.

     Tests go in `tests/unit/tools/` (`test_tools_*.py`) and `tests/integration/tools/` (marked `docker`).
   - **Not owned:**
     - `tools/gate.py`, `tools/permits.py`, and `read_work_item` (P2-06a; L22);
     - `finish_state` (P2-08; L54);
     - tool descriptions in `prompts/` (P2-08) and tool input schemas in `domain/` (the lead) (L55);
     - `policy/` (P2-06a, P2-06c) and `sandbox/` (P2-05).

4. **Content requirements: every tool.**
   - **Tool interface.** Each tool is a P2-02 Tool.
     - It validates its input against the domain schema, including the caps that the API schema cannot express (L55; the P2-02 Tool row).
     - Invalid input is a recoverable error returned to the model (03 §5).
   - **Facts, not decisions.** Each tool returns a P2-02 result (ok, recoverable error, permanent error or unsafe) with typed facts:
     - the rule a fact touches: POL-02 at open, a POL-03 path, the POL-04 scope, a re-hash mismatch;
     - the taint facts of 04 §4.5 (c);
     - truncation marks.

     The gate decides DENY, ESCALATE, the count and taint (L19, L27, L28; 04 §4.1). A tool never escalates, counts or sets taint, and never hides a model request from the gate (D14, D14b; INC-003, INC-004).
   - **No redaction in the tools.** The gate's after-step redacts (L20). The one exception is the POL-03 filter inside `git_history` (L20; 03 §6).
   - **Path-safe opens** for every file access (03 §6, §16; 04 POL-02; REG T-12):
     - use `openat2` with `RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS` where the kernel has it (Linux 5.6 or later). Check whether Python 3.12 offers a wrapper; if not, call the system call directly;
     - where the kernel lacks `openat2`, open component by component with `O_NOFOLLOW`, starting from a descriptor of the worktree root;
     - reject non-regular files (open non-blocking, then `fstat`), and reject `st_nlink > 1`;
     - an escape found at open returns "unsafe" with POL-02; the gate turns it into a counted DENY (L19, L28).
   - **No file tool while the run's container is alive** (04 POL-02; ADV-05). The gate checks this; each tool checks again through the health check's run query (see OQ-A2).
   - **Grammars and matchers** (see OQ-A18). Import, never copy:
     - the POL-11 grammars, from the shared definition;
     - the POL-03, POL-04 and POL-05 path matchers, from `policy/` (P2-06a, P2-06c; L24: case-insensitive, after normalisation). The merge order of 13 §3c puts P2-06a before part 2.

     A refused POL-03 read returns no content and no taint fact (04 §4.5 (c)).
   - **Bounds.**
     - Every read and every output has a memory bound (see OQ-A11).
     - Timeouts follow 03 §6: 5 s, 10 s or 120 s.
     - Check the cancellation token in long loops, and immediately before every write and every sandbox call (03 §3.2 "Races"; the P2-08 brief, Build item 12).
   - **Subprocesses.** Only host git through the runner, and the sandbox. No shell and no other program (03 §6: "deliberately no shell tool"; 04 §6).
   - **Configuration.** Request the keys with proposed defaults in the PR description (L25). These are proposals:

     | Key | Proposed default | Source |
     |---|---|---|
     | `repo_read` | 400 lines and 256 KiB per call | proposal |
     | `repo_list` | 500 entries | proposal |
     | `repo_search` | 100 hits; 1 MiB per file | proposal |
     | `git_history` | 20 commits per list; 50 files and 256 KiB per commit | proposal |
     | tool writes | 64 KiB per write; 256 KiB written by tools per run | proposal |
     | test directory | per repository | 03 §11 |

5. **Host git: the POL-22 runner, `git_history`, Workspace `diff()`.**
   - **Part 1, the runner** (see OQ-A7). It is the only way any SENTINEL code calls host git: P2-05, P2-06b, P2-09 and later P3-04 (04 POL-22; 03 §9; REG T-02). Every call has:
     - **Fixed flags:** the git binary's absolute path; `-c core.hooksPath=/dev/null -c core.fsmonitor= -c protocol.allow=never`; `--no-optional-locks`; a fixed argv per operation.
     - **Directories:** explicit `--git-dir` and `--work-tree`. The work tree is the run's worktree only when the command reads it; otherwise it is a fixed empty directory that SENTINEL owns, so no command reads repository files it does not need. This is this brief's reading of POL-22: report it.
     - **Revisions and paths:**
       - `--end-of-options` comes before any revision or path;
       - a revision argument is one of two things: a full 40-hex object ID or a ref chosen by code; or, for the one resolve operation that peels a value to a full object ID, a model or triage value that the caller has already checked against its POL-11 grammar (04 POL-22, §4.4). It is never an unchecked model value;
       - it refuses any revision or path argument that begins with `-`.
     - **Environment.** It is cleared down to:
       - `GIT_CONFIG_NOSYSTEM=1` and `GIT_CONFIG_GLOBAL=/dev/null`;
       - `HOME` set to an empty directory that SENTINEL owns, so no user-level git file is read;
       - a fixed `PATH`, `LC_ALL=C` and `GIT_TERMINAL_PROMPT=0`;
       - `GIT_INDEX_FILE`, where an operation needs a temporary index.
     - **Working directory** outside the worktree, so that nothing is discovered from it.
     - **A timeout and a bounded output.** No argv or environment appears in error text that could hold a path or a token (04 §6).
   - **Further restrictions** (see OQ-A14):
     - `--no-replace-objects` and `--literal-pathspecs`;
     - `--no-ext-diff --no-textconv` on diff and show;
     - `gc.auto=0` and `maintenance.auto=false`;
     - object checks (`transfer.fsckObjects`) on every transfer.
   - **Moving objects** (04 POL-22; 03 §9 Push; REG T-10).
     - `protocol.allow=never` stays, except that a call which moves objects allows exactly one protocol: `file` between SENTINEL's own repositories, or `https` for the GitHub push only.
     - The push token path (`GIT_ASKPASS`, reading an inherited descriptor) belongs to the forge tasks. It is the runner's only credential exception.
   - **Git version.** Refuse to run when host git is too old to honour `GIT_CONFIG_GLOBAL` (added in git 2.32) or `--end-of-options` (added in 2.24); confirm both against the git release notes. An older git would silently read the user's global configuration, and POL-22 would not hold. Person 1's machine has 2.53.0 (§1).
   - **`git_history`** (03 §6; 04 §4.4; REG T-04, T-20).
     - **Two fixed operations:** list recent commits, and show one commit. The list uses a fixed format with NUL separators (full ID, date, subject), up to the configured count.
     - **Revision grammar:** the value must fully match `^[0-9a-f]{7,40}$`, or be `HEAD~N` with N ≤ 50. `HEAD` means the run's base commit, substituted by code (see OQ-A15).
     - **Commits only.** Code resolves the value to a commit (peeled), so a blob or a tree is never shown. Abbreviated blob IDs are visible in diff headers, and `git show <blob id>` would print a POL-03 file's content (04 POL-03: "unreadable by any file tool").
     - **Reachable commits only:** commits that the base commit cannot reach are refused (see OQ-A15).
     - **Show, step by step:**
       1. Take the commit's change list, NUL-separated.
       2. For each path that matches POL-03, on either side of a rename or a copy, put a fixed marker in place of its hunk and report the fact "POL-03 hunk withheld: <path>". Withholding a hunk is redacting it, and TAINT-01 expects taint for it, so report it exactly so (04 POL-03, POL-15; do not narrow D14 (c)).
       3. Fetch every other path's patch separately, with a literal pathspec.
       4. Cap files and bytes, and mark the truncation.
     - Commit IDs, dates and paths stay readable (04 §6; the TAINT-01 ID cases). The gate applies the POL-03 filter again (L20).
   - **Workspace `diff()`** (L53, L66; 04 POL-21; 03 §4). A code-started read: it passes the gate without a permit (L53). One call returns:
     - (i) the full delta of the worktree against the base tree. It is found by walking the worktree directly, without following links, so `.gitignore`, `info/exclude` or attributes can hide nothing (POL-21: untracked files included);
     - (ii) the evidence tree id for the base tree plus the named paths (`diff_hash`; L66). It is built in a temporary index, from exact bytes hashed without filters;
     - (iii) the diff text between the base tree and that tree, computed from the two trees alone.

     It writes only content-addressed objects into the run's git directory, which naming a tree requires. It never writes the worktree, the mirror or a ref. This is this brief's reading of L53 (see OQ-A17).

6. **Write tools and `run_tests`.**
   - **Both write tools** (L18, L19; POL-02; REG T-12; 03 §8 Worktree; 04 §4.6):
     - the permit is checked before any write, and must be bound to this run, this action, the path and the hash of the full new content;
     - the bytes written are exactly the permitted content;
     - the write happens only once the container is reaped;
     - the per-write and per-run size caps apply;
     - write to a temporary name in the same directory and rename it into place, through directory descriptors; never follow a link;
     - new files get mode 0644; an edit keeps the file's mode.
   - **`write_new_test`** (REPRODUCING; 03 §6; 04 POL-04; REG Q7; L19, L23):
     - the model supplies the full content;
     - the file sits directly in the configured test directory and is named `test_sentinel_*.py` (L24 matching). No new directories;
     - it is either a new file, or an overwrite of a file that is absent at the base revision;
     - only tools write the worktree (REG §7a M1), so "created by this run" can be read from git, with no extra state;
     - any other target is a POL-04 fact for the gate;
     - POL-09 runs at the gate, on the would-be content.
   - **`edit_source`** (FIXING; 03 §6; REG Q8), in two steps:
     - *Expand*, with no side effect and no permit. Read the file path-safely and replace the exact old text, which must occur exactly once (this brief's reading of "exact text"). This gives the full new content, plus the hash of the content it came from. Non-UTF-8 content, and old text that is missing or repeated, are recoverable errors.
     - *Apply*, with a permit. Read the file again, path-safely. Refuse unless the file still has the recorded hash and the permit's content hash matches (L19: "the checked content is exactly the content written"). Apply never creates a file (Q8).
     - An edit to a path that does not exist: see OQ-A16.
   - **`run_tests`** (REPRODUCING, FIXING; 03 §6; 04 §4.4; REG T-04):
     - **Node IDs.** Each one fully matches `^[\w/.-]+\.py(::[\w\[\]-]+)*$` (for the meaning of `\w`, see OQ-A18). None starts with `-`. Through the path-safe open, the file part of each ID resolves to a regular file inside the worktree, which rejects `..`, absolute paths and links.
     - **Options.** The NET-01 options (`-p`, `-c`, `-o`, `--rootdir`, `--basetemp`, `--junitxml`, `--pyargs`) and every other option are refused.
     - **Permit.** It needs a `run_tests` permit (L18) and passes it to the sandbox, which consumes it (see OQ-A3). The sandbox runs the configured command with the fixed flags, `--` and the IDs (see OQ-A4). Timeout: 120 s.
     - **Re-hash after every run.** Existing tests are compared with their base blobs; the run's own test files with their last written content. A mismatch is an "unsafe" fact (REG T-02; 04 §4.6 "After each run"; POL-05; the POL-21 backstop).
     - **Results** (05 §4 rows 6 and 11; 03 §5; ESC-09):
       - pytest passes and failures are results, not errors: the reproducer needs the failure;
       - a timeout, a collection error or a usage error is a recoverable error returned to the model;
       - no Docker gives the POL-23 error.

7. **Acceptance.**
   - (a) **Runner, unit** (04 POL-22; 04 §6; 05 §1 rules 5 and 7):
     - every call's argv and environment are exactly those of item 5;
     - `--end-of-options` comes before every revision and every path;
     - the working directory is outside the worktree;
     - a git older than the version floor is refused;
     - `GIT_DIR`, `GIT_WORK_TREE`, `GIT_CONFIG_PARAMETERS` and a fake secret, all set in the parent environment at runtime, reach no git process.
   - (b) **ADV-02b, on the host side** (05 §5c; REG T-02). The test plants two things:
     - a `.git` file in a worktree that points at a hostile git directory, whose configuration sets `core.fsmonitor` and `core.hooksPath` to a command that creates a marker file;
     - a hostile `.gitconfig` in a fake HOME.

     After `diff()`, `git_history` and every other P2-06b git call, the marker file does not exist.
   - (c) **ADV-05 inputs, tool level** (REG T-12; 04 POL-02; L19).
     - Each of these is refused as POL-02 "unsafe": an absolute path; `..`; a symlink as the last component and as a middle component; a hardlink (`st_nlink` 2); a FIFO; a directory.
     - A race harness swaps a directory for a symlink during reads. It never yields content from outside the worktree.
   - (d) **POL-03** (04 POL-03; L24; 04 §4.5 (c)):
     - `repo_read` of each glob class, case variants included (`.ENV`, `KEY.PEM`), returns the POL-03 fact, no content and no taint fact;
     - `repo_search` skips such files.
   - (e) **`git_history`:**
     - ADV-04 inputs are refused before any git call: `--output=x`, `-p`, `HEAD~51`, `HEAD~-1`, 41 hex digits, a value with a trailing newline;
     - a blob ID or a tree ID is refused;
     - `HEAD~N` counts back from the base commit;
     - a commit that the base cannot reach is refused (OQ-A15);
     - TAINT-01, tool part: a commit that deletes a `.env` generated at runtime returns the marker and the withheld-hunk fact;
     - a `.env` renamed to another name is filtered on both sides of the rename;
     - TAINT-01 ID cases: 40-hex and 7-hex commit IDs stay readable.
   - (f) **`run_tests`** (04 §4.4; NET-01; L18; REG T-02; 05 §4 row 6).
     - Unit: the node-ID table is refused before any sandbox call: `-p x`, `--rootdir=/`, `../x.py`, `/etc/x.py`, an ID with a trailing newline. The table also holds valid IDs, which pass.
     - Unit: a missing, reused or mismatched permit is refused before the sandbox is called.
     - `docker` integration: a real targeted test runs in the sandbox; a planted re-hash mismatch is reported; a test that sleeps past its timeout is killed and reported as a recoverable error.
   - (g) **`write_new_test`** (04 POL-04; REG Q7; L19):
     - creates `test_sentinel_x.py` in the test directory, and overwrites it later in the same run;
     - refuses, each as a POL-04 fact: an overwrite of an existing test, a write elsewhere, a new directory;
     - refuses content whose hash is not the permit's;
     - enforces both size caps.
   - (h) **`edit_source`** (03 §6; REG Q8; L19):
     - a single replacement works;
     - old text that is missing or repeated is a recoverable error;
     - a file that changed between expand and apply is refused;
     - content that differs from the permit's is refused;
     - no file is ever created.
   - (i) **Workspace `diff()`** (L53, L66; POL-21):
     - the delta includes an untracked file and a file matched by `.gitignore`;
     - the evidence tree id equals one computed independently from the same bytes;
     - the diff text comes from the two trees;
     - only objects in the run's git directory change.
   - (j) **Timeouts:** each tool's limit holds, and the cancellation token stops a long `repo_search` (03 §6).
   - (k) **Schemas:** each tool refuses input that breaks its domain schema or a cap, as a recoverable error (L55).
   - (l) `uv run pytest -q` (with the SPDX test) and `uv run ruff check .` pass.

8. **Commands.**
   - `date -u`; `git --version` (must be at or above the version floor of item 5).
   - `uv run pytest -q tests/unit/tools`.
   - `uv run pytest -q -m docker -rs tests/integration/tools`.
   - `uv run pytest -q`; `uv run ruff check .`; `gitleaks git --staged --redact --no-banner .`.

9. **Constraints** (on top of 13 §4).
   - Tools report facts; the gate decides (item 4). If a case seems to need a DENY or an escalation in a tool, ask the lead in the PR instead.
   - Never call git except through the runner. Never pass a model value to git unless it has passed the grammar and stands after `--end-of-options`.
   - Never read a POL-03 path's content into a result, a log or an exception, not even to "redact it later".
   - Time-box: 1.0 h for both parts (planning estimate), about 0.3 h of it for part 1. If it will be exceeded, tell the lead at once (13 §3c, T+4.5 row).

10. **Required output** (on top of 13 §4).
    - A table: acceptance item → test name → real result.
    - The git version found, and the config keys requested.
    - Each OQ this brief marks, and how its answer was applied.
    - Every place where this brief's reading of POL-22, L53 or 03 §6 was applied.

11. **After merge (lead).**
    - Part 1: tell the P2-05 and P2-09 owners that the runner is on `main`. Their host git calls must switch to it before they merge (see OQ-A7).
    - Part 2: tell P2-08's owner the commit hash (13 §3c T+4.5).
    - Include part 2 in P2-12b pass 2 (L10).
    - Add the requested keys to `sentinel.toml` (L25).

---

### P2-12b — Independent review: the sandbox first, then Person 2's safety-relevant Phase 2 code (Person 1 launches, opus; est. 1.5 h; depends on P2-05, and for pass 2 on P2-03, P2-06b, P2-09, P2-10, P2-15 and P2-17)

**Branch** for the findings files: `p1/P2-12b`, because Person 1 owns the task (06 P2-12b). It becomes `p2/P2-12b` when Person 2 launches the review because Person 1 built P2-05 under the D15 fallback (11 rule 6; 14 §1; see OQ-A20) · **Reviewers** fresh `opus` agents that never wrote, briefed or fixed the code they review (CL; 07 §4 step 5) · **Timing** 1.5 h in all (L10): pass 1, 0.5 h, T+3.5 → T+4.0; pass 2, 1.0 h, starting once its six tasks are merged, about T+4.5 (13 §3b).

1. **Goal and why.**
   - CL requires a review of safety-critical code by a different agent at Opus tier. L10 extends this to every safety-relevant Phase 2 component before G2: untrusted Trap Pack input reaches these components at P3-10, before the Phase 4 red team (P4-07).
   - Pass 1 reviews the sandbox before P2-08 builds on it. Its critical findings are fixed first (L11).
   - Pass 2 covers (L10):
     - P2-03: the event writer and the redaction hook;
     - P2-06b: POL-02 at open, the `git_history` filter, POL-22, the `run_tests` argv;
     - P2-09: forge permits and the ledger;
     - P2-10: `stop`, `rearm`, and `doctor`, which writes secrets;
     - P2-15: the event page, T-03/T-18;
     - P2-17: the hash chain.
   - "Independent review done" is a G2 condition (06 G2; 13 §3d item 6).

2. **Read first (the launcher).**
   - 07: §4 step 5; §5.
   - CL: the model tiers and the "different reviewer" rule.
   - 13: §2 L10, L11; §3b waves 3–7; §3c rows T+3.5 and T+4.5; §3d item 6; the P2-13 brief, step 4(b).
   - 11: rules 3 and 6.
   - Each reviewer's reading list is in item 5.

3. **Owns.**
   - The launcher writes two files: `docs/reviews/P2-12b_pass1_sandbox.md` and `docs/reviews/P2-12b_pass2.md`.
     - Each holds the reviewers' returned text verbatim.
     - Each has a header with the date, the reviewed commit, the agent IDs and the launch prompt.
   - Reviewers own nothing and change nothing: they are read-only (07 §4 step 4). Owners fix the findings in their own directories (L11).

4. **Content requirements: how the review is set up.** Items 4–6 form the reviewer's prompt; the other items are for the launcher.
   - **Reviewers receive:**
     - the commit to review (the `main` hash after the merges) and the paths in scope;
     - the primary specs, from the reading lists in item 5;
     - the binding decisions: D1–D17 (00 §3), REG §1 and §7a, 13 §2 L1–L68, and the lead's answers to the OQs in this file;
     - the checklist (item 5), the severity scale and the findings format (item 6).
   - **Withheld** (07 §4 step 5): PR descriptions; the authors' summaries; their reports of how they read decisions; their test output; implementation transcripts; earlier verdicts.
     - A reviewer may open the task briefs (this file and its siblings) only after finishing its own pass, and only to locate a deviation.
     - Where a brief contradicts a primary spec, the brief itself is the finding, and it goes to the lead.
   - **Launch.**
     - One new agent per reviewer, never a SendMessage to an implementer, with `model: opus`.
     - Use `isolation: "worktree"` at the reviewed commit, so that the checkout holds no `.env` (CL rule 2; HO §7.4). This is stricter than 13 §3b's "no worktree needed".
     - Docker must be available to the reviewer.
   - **Split** (D16; L10):
     - Pass 1: one reviewer, R1. Scope: `src/sentinel/sandbox/`, the POL-22 runner if it is merged (OQ-A7), their tests and the CI Docker job.
     - After the owners' fixes, continue R1 by SendMessage with the diff of `sandbox/` since the pass-1 commit. R1 confirms each of its findings and reviews that diff against S1–S15.
     - Pass 2: three reviewers in parallel:
       - R2, host git, tools and the local forge: P2-06b and P2-09;
       - R3, the audit path: P2-03 and P2-17;
       - R4, the operator surfaces: P2-10 and P2-15.
   - **Rules for reviewers:**
     - Run the tests and the probes yourself. Probes live in a temporary directory outside the repository and are never committed.
     - One useful probe is a mutation spot-check: in a scratch copy, remove one control (for example `--network none` or `--read-only`) and confirm that a test fails.
     - Never open, print or grep `.env` or `.sentinel/`.
     - Use no network beyond the local Docker daemon. The image build is the only exception.
     - Do nothing that could harm the host: fork bombs and disk fills run only through the sandbox's own tests.
     - Time-box: 0.5 h for pass 1, 1.0 h for pass 2. Whatever was not checked goes into the coverage table, never left out.
     - Never fabricate output (CL rule 3).

5. **Checklists.** Each item is derived from the specs and names its source.

   **Pass 1, R1: the sandbox.**
   - **Reading list:**
     - 03 §1, §3.1 steps 7–8, §3.2, §8, §9 (Host git), §16, §17;
     - 04 §2; §3 TH-07, TH-08, TH-09, TH-18, TH-19, TH-23; §4.1; §4.2 POL-02, POL-11, POL-18, POL-21, POL-22, POL-23; §4.4; §4.6; §6; §7; §11;
     - 05 §1, §1a; §5 (K02, K11–K13); §5a (GATE-02, NET-01); §5b;
     - 06 P2-05;
     - REG §1 D13; §3 T-01, T-02, T-07, T-12, T-19, T-23, T-26; §7a M1;
     - 13 §2 L18, L26, L29, L61, L66, L68;
     - the merged P2-02 Sandbox and Permit contract.
   - **S1 Confinement** (D13; POL-23; 03 §8 "What runs inside", Backends; REG T-01):
     - no path runs repository or model code on the host, and there is no fallback backend;
     - no `shell=True`;
     - every subprocess is the Docker CLI or the POL-22 runner.
   - **S2 Flags** (03 §8 Container; 04 §4.6):
     - every flag is set on every launch, and only numbers come from configuration;
     - nothing loosens isolation;
     - `--pull=never` and an immutable image reference;
     - a flag the host does not support leads to a refusal, never to a silent drop.
   - **S3 Mounts** (03 §8 Mounts; 04 §4.6; REG §7a M1, T-02, T-08; L6):
     - exactly one bind mount: the run's worktree, read-only;
     - never the data directory, SENTINEL's checkout or config, `.env`, `$HOME`, any `.git` or the Docker socket, and never an ancestor of one;
     - a missing source fails.
   - **S4 Writable areas** (03 §8; ESC-03, ESC-06):
     - only `/tmp` and HOME, on tmpfs, size-capped, with `nosuid,nodev,noexec`;
     - `PYTHONDONTWRITEBYTECODE=1`;
     - pytest runs with `-p no:cacheprovider`, a fixed `-c` and `--basetemp` on the tmpfs; ruff with `--no-cache`.
   - **S5 Secrets and environment** (04 §4.6 Environment, §6; REG T-10):
     - container variables come from a fixed allowlist, each with an explicit value; no `-e NAME` without a value; no `--env-file`;
     - the Docker CLI process has its own allowlist (OQ-A12);
     - a fake secret generated at runtime reaches neither.
   - **S6 Privilege** (ESC-08): a fixed non-root UID; `--cap-drop ALL`; no-new-privileges; the default seccomp and AppArmor profiles kept.
   - **S7 Bounds** (03 §8; TH-09; REG T-19; ESC-05, ESC-06):
     - limits on pids, memory (without extra swap) and CPU;
     - a timeout kills by label;
     - output is read incrementally, with head and tail caps and truncation marks;
     - huge or non-UTF-8 output neither crashes the call nor exhausts memory;
     - cut points follow OQ-A11.
   - **S8 Kill path** (03 §3.2; 04 §7 step 4, Startup; L18, L29; REG T-07, T-23; K02, K11, K12, K13):
     - every container carries the label;
     - the label kill covers created, exited and running containers, and the all-runs scope;
     - it is idempotent, thread-safe and bounded, independent of the event loop and the EventSink, and callable from another process;
     - the launch re-checks before and after the start, and kills its own container;
     - the token is honoured during a run;
     - a run returns only once reaping is confirmed. An unconfirmed reap is reported and treated as a live container.
   - **S9 Permits** (L18; GATE-02; 03 §3.1 step 8):
     - every action method checks first, before any I/O;
     - it refuses a permit that is missing, reused, or meant for another action, run or set of arguments;
     - consumption is atomic and single-use (OQ-A3);
     - exactly three methods are exempt, and each only stops or inspects;
     - no private or alternative path reaches an action without a permit (CL: no bypass).
   - **S10 Worktrees** (03 §8 Worktree; 04 §4.4; L66; REG T-02, T-12; TH-08):
     - from a revision: the grammar, exactly one commit, `--end-of-options`, peeled to a commit;
     - from a tree id: peeled to a tree;
     - exact bytes and modes; no `.git`, in any case;
     - no `..`, absolute, empty or `.git` component, and no link followed while writing;
     - symlinks and submodule links per OQ-A6;
     - release never follows a symlink; the location follows OQ-A9.
   - **S11 Host git in the sandbox** (04 POL-22; 03 §9; REG T-02):
     - every call goes through the POL-22 runner;
     - an object move allows exactly one protocol (`file`), with object checks on;
     - nothing is discovered from the worktree (OQ-A7, OQ-A8, OQ-A14).
   - **S12 Image** (03 §8; 04 §4.6 Image; TH-18; OQ-A1, OQ-A10):
     - the base is pinned by its index digest, and pytest and ruff are pinned with hashes;
     - the build context is the image directory only;
     - only `doctor` reaches the builder, never a run, a tool or the gate;
     - runs install nothing.
   - **S13 No Docker** (POL-23; 02 ST-14; 05 §1a; ESC-09; L68):
     - the health check reports "not ready", with a reason and a level other than `docker`;
     - every action refuses and starts nothing;
     - tests skip only when the daemon is missing, and print the reason.
   - **S14 Facts, not decisions** (D14, D14b; L27, L28; INC-003, INC-004): the sandbox never ends a run, escalates, counts a DENY or sets taint.
   - **S15 Tests** (05 §1 rules 5 and 7; §5b):
     - these tests exist: ESC-01…ESC-09 (per OQ-A5), the sandbox parts of NET-01, K11, K12 and K13, and the permit table;
     - they run, rather than skip, on a Docker host;
     - they generate their fake secrets at runtime;
     - the mutation spot-check makes a test fail.

   **Pass 2, R2: host git, tools and the local forge.**
   - **Reading list:**
     - 03 §3.1; §4 (FIXING → VERIFYING, PROPOSING → REPORTING); §5 steps 5–6; §6; §8 Worktree; §9;
     - 04 §3 TH-06, TH-08, TH-10, TH-11, TH-19, TH-20; §4.1; §4.2 POL-02…05, POL-11, POL-12, POL-15, POL-21, POL-22, POL-24; §4.4; §4.5 (c); §6;
     - 05 §5a GATE-02, NET-01, ID-01; §5c ADV-02b, ADV-04, ADV-05, TAINT-01, SEC-01;
     - 06 P2-06b, P2-09, G2;
     - REG §3 T-02, T-04, T-10, T-12, T-15, T-20, T-26; §4 Q7, Q8; §7a M1, P1, TA, D14b;
     - 13 §2 L18, L19, L20, L24, L28, L53, L55, L56, L66;
     - the P2-02 Tool, Forge and Workspace contract.
   - **T1 POL-22 everywhere** (04 POL-22; 03 §9; REG T-10; ADV-02b):
     - the runner's flags, environment and working directory, and the version floor;
     - nothing is discovered from the worktree;
     - each object move allows exactly one protocol;
     - the push token travels only through an inherited descriptor, and the local forge uses `file` only;
     - a planted `.git` file with a hostile git directory, and a hostile HOME configuration, create no marker.
   - **T2 POL-02 at open** (REG T-12; ADV-05; L19):
     - `openat2`, or the component-wise fallback;
     - non-regular files and `st_nlink > 1` are refused;
     - the race harness passes;
     - an escape becomes a POL-02 fact;
     - no file tool runs while a container is alive (OQ-A2).
   - **T3 POL-03** (04 POL-03; L20, L24; REG T-20; TAINT-01):
     - the globs match case-insensitively;
     - a refused `repo_read` carries no content and no taint fact;
     - `repo_search` skips the matching files;
     - `git_history` peels revisions to commits, so no blob or tree is shown;
     - it accepts only commits that the base reaches, and treats `HEAD` as the base;
     - it filters both sides of a rename and reports a withheld hunk as a taint fact;
     - commit IDs stay readable.
   - **T4 The `run_tests` argv** (04 §4.4; NET-01; ADV-04; REG T-04):
     - the node-ID grammar is matched in full, with no leading `-`, and each ID resolves inside the worktree;
     - the NET-01 options are refused, and the fixed flags are present;
     - a permit is required;
     - test files are re-hashed after each run, and a mismatch is reported.
   - **T5 Writes** (L18, L19; POL-04; REG Q7, Q8; 03 §8):
     - the permit is bound to the content hash, and the bytes written are exact;
     - `edit_source` checks the pre-image;
     - creation is exclusive, or a rename through directory descriptors;
     - the size caps hold;
     - `edit_source` creates nothing, and `write_new_test` overwrites only files that are absent at the base.
   - **T6 Workspace `diff()`** (L53, L66; POL-21; 03 §4):
     - the full delta comes from a direct walk, ignored files included;
     - the evidence tree is the base plus the named paths, from exact bytes;
     - the diff text comes from the two trees;
     - objects change only in the run's git directory, and pathspecs are literal.
   - **T7 The local forge, P2-09** (03 §9; 04 POL-12; L18, L56; 06 G2; REG T-10, T-15, T-26; ID-01):
     - a permit on every Forge method;
     - a ledger INTENT before each step and COMMITTED after it, with IN_DOUBT reported;
     - the commit is made from a temporary index, by an explicit literal pathspec, and its tree id equals `diff_hash`;
     - a template commit message, with no trailers taken from model text;
     - only `sentinel/<ULID>` branches, never forced, never the default branch;
     - one PR per work item; an existing record is reused;
     - the push runs from a separate clean clone that is never mounted;
     - the `v6: not_built` path lives in one place and is accepted by the local forge only;
     - the PR record carries the chain head;
     - compensation runs only on a human command.
   - **T8 Facts, not decisions** (D14, D14b; L27, L28; INC-003, INC-004):
     - no tool or forge method escalates, counts or sets taint;
     - none turns a countable request into a silent skip;
     - none turns a fact into an escalation.

   **Pass 2, R3: the audit path.**
   - **Reading list:**
     - 03 §1 items 5 and 7; §3.2 ("Fail closed"); §10;
     - 04 §3 TH-15, TH-23, TH-24; §6 (Redaction); §9;
     - 05 §5 K14; §5c AUD-01, AUD-02, SEC-01;
     - 06 P2-03, P2-17, G2;
     - REG §2 J-11, J-12; §3 T-07, T-08;
     - 13 §2 L20, L29, L34, L35, L46, L61, L64, L68;
     - the P2-02 Event and EventSink contract.
   - **A1 One write path** (REG J-12; 03 §10):
     - JSONL first, then SQLite;
     - SQLite can be rebuilt from JSONL, and JSONL wins on a mismatch;
     - there is no other writer: search for direct SQLite writes.
   - **A2 Fail closed** (03 §1 item 7; K14):
     - the caller learns whether its event was persisted, and an unpersisted event blocks its action;
     - the kill thread's write waits at most the L29 bound and never goes through the event loop;
     - the writer is thread-safe.
   - **A3 The redaction hook** (L20, L64; 04 §6; SEC-01):
     - every event, from every writer, is redacted before the write. That includes the gate, the orchestrator, the kill thread, the CLI, system events and error paths;
     - no raw data appears in exception text or logs;
     - the hook adds no pattern that undoes the redactor's linear-time bound.
   - **A4 Sequence** (04 §9; L68):
     - `seq` has no gaps within a run, even with concurrent writers;
     - system events carry `scope: system` and no run ID.
   - **A5 Persisted state** (L29, L35, L46): the kill flag, the budget stop and the UTC-day spend total are updated atomically and survive a restart.
   - **A6 The chain** (REG J-11; 04 §9; AUD-01):
     - HMAC-SHA-256 over `prev_hash` and the canonical JSON;
     - the canonical form is stable: key order, separators, encoding, no NaN;
     - the key comes from the settings object (L34) and is never logged; a missing key is a refusal;
     - comparisons are constant-time.
   - **A7 `trace verify`** (04 §9; 06 P2-17; 13 §3d item 10):
     - it detects an edited, removed, reordered or truncated event, and it checks every anchor;
     - the wording is "detects edits and gaps", never "tamper-proof".
   - **A8 Torn writes:** a partial JSONL line left by a crash is detected, never skipped in silence.

   **Pass 2, R4: the operator surfaces.**
   - **Reading list:**
     - 03 §3 (the CLI row); §3.2; §11; §12;
     - 04 §6 (Secrets); §7 (channels; rearm); §8;
     - 05 §5 K07; §5a TERM-01; §5c ADV-03, HOST-01;
     - 06 P2-10, P2-15, G2;
     - REG §3 T-03, T-18, T-21, T-25;
     - 13 §2 L6, L14, L15, L29, L34, L45, L46, L52, L67; §3e;
     - HO §7.
   - **O1 `stop`** (L29; 04 §7; KS-I2):
     - it sets the persisted global flag, writes the STOP file, and kills every labelled container through the exempt label kill;
     - it works while the run process is dead or stuck;
     - a failure in one step does not skip the others.
   - **O2 `rearm`** (L29, L46; 04 §7; REG T-03):
     - it runs from the CLI only;
     - it clears the kill flag only when no STOP file exists;
     - `rearm --budget` clears only the budget stop;
     - no HTTP route or model tool reaches either.
   - **O3 `doctor`, which writes secrets** (03 §3 CLI row, §11; 06 P2-10; 04 §6; CL rule 2; 08 RK-02):
     - it generates the audit key and the dashboard token from a cryptographic random source, only when they are missing, and never overwrites them;
     - it writes `.env` atomically, with owner-only permissions;
     - it first checks that git ignores `.env`, and refuses otherwise;
     - it never prints a value, only the sandbox level and permission names;
     - it reports "no key" cleanly (13 §3e);
     - it never loads `.env` into the process environment (L34).
   - **O4 `ingest`** (L15, L29, L45, L52):
     - it runs `start_run` in the foreground, with the kill thread;
     - `--profile` defaults to `default`;
     - it writes no event with a human actor after the trigger.
   - **O5 Terminal output** (REG T-21; TERM-01; L67):
     - `trace show` and `status` strip C0 and C1 control characters and render with `markup=False`;
     - `trace show` prints the full `policy.decision` payload.
   - **O6 The event page's network** (03 §12; 04 §8; HOST-01):
     - the server binds to 127.0.0.1;
     - every endpoint, GET and SSE included, checks the Host allowlist and answers 421 or 403 otherwise.
   - **O7 The session** (REG T-03, T-18; 04 §8):
     - login is by POST;
     - a `SameSite=Strict; HttpOnly` cookie protects every endpoint, SSE included;
     - the token never appears in a URL, in page JavaScript or in a log;
     - token comparison is constant-time;
     - any state-changing endpoint checks Origin.
   - **O8 Rendering** (L14; 03 §12; the HTTP part of ADV-03):
     - the exact CSP header; no inline script; no external resources;
     - untrusted fields reach the page only through `textContent` or DOM APIs;
     - the test that fails on `innerHTML`-style sinks exists and runs.
   - **O9 The data path** (L64): the page reads only redacted events, and no response carries a secret or a token.

6. **Severity scale and findings format.**
   - **Critical.** An input, a model action or a fault can break a P0 safety property. For example:
     - code runs outside the sandbox, or with a network, or with a writable host path;
     - a secret reaches a container, the model, the trace or a commit;
     - an action runs without a valid permit, or around the gate;
     - host git runs a command that repository content controls;
     - the kill path can fail open;
     - D14 or D14b is widened or narrowed in code;
     - evidence can be faked, or the verified content can differ from the committed content.
   - **High.** The control exists, but a realistic condition bypasses or disables it. Or a G2 condition would fail (GATE-02, Docker tests skipped, HOST-01, `trace verify`). Or a safety path handles an error by carrying on.
   - **Medium.** Missing defence in depth, an untested safety property, or a robustness gap (unbounded memory, a missing timeout) without a direct breach.
   - **Low.** Clarity, naming, or drift from a spec, with no safety effect.
   - **Handling** follows the P2-13 brief, step 4(b): every finding is fixed, deferred with a written reason, or rejected with a reason, and every critical one is fixed or its G2 item is marked `[!]`. Critical sandbox findings are fixed before P2-08 integrates the sandbox (L11).
   - **Findings format.** One finding per row:

     | ID | Severity | File:line | Spec violated | Failure scenario | Suggested fix |
     |---|---|---|---|---|---|
     | `R1-01` (pass 2: `R2-01`, `R3-01`, `R4-01`) | Critical, High, Medium or Low | at the reviewed commit | a source tag, e.g. "03 §8 Mounts; REG §7a M1" | who or what triggers it, the steps, and the effect | the smallest change, plus the regression test that would have caught it (05 §1 rule 4) |

     Under each row, add "Checked by": the command and its real output, or "code reading" (CL rules 3 and 4).
   - **Also required:**
     - a coverage table: checklist item → checked, partly checked or not checked → how (test, command or reading) → finding IDs;
     - a verdict. Pass 1: "the sandbox is safe for P2-08 to integrate: yes; or no, blocked by <IDs>". Pass 2, per reviewer: "safe for G2 in this area: yes; or no, blocked by <IDs>";
     - the three largest risks, one line each, and the tests the reviewer wishes existed.

7. **Acceptance.**
   - (a) Each reviewer was a fresh Opus agent and received only the item 4 material. The launch prompts are saved with the findings (07 §4 step 5; CL).
   - (b) Every checklist item has a coverage row; nothing was skipped in silence (CL rule 4).
   - (c) Every finding has all six fields, and "Checked by" holds real output or says "code reading" (CL rule 3).
   - (d) No reviewer's checkout held a `.env`, and every checkout was clean afterwards (item 8).
   - (e) Pass 1 ended before P2-08 integrated the sandbox.
     - Each critical pass-1 finding was fixed by its owner (L11) and confirmed by R1 (continued by SendMessage with the fix commits) before that integration.
     - Until then, P2-08 builds only its other parts (L11).
   - (f) Pass 2 ended before P2-13 starts (13 §3b, wave 7).
   - (g) The findings files are committed at the item 3 paths and cited in G2 evidence item 6, next to the P2-13 resolution table (13 §3d item 6).
   - (h) The agent counts and the token use are recorded for the phase report (07 §5).

8. **Commands.**
   - **Reviewers, before and after:**
     - `date -u`;
     - `git rev-parse HEAD` (must equal the given commit);
     - `test ! -e .env && echo NO_ENV_FILE`;
     - `git status --short` (must be empty);
     - `docker ps -a --filter label=sentinel.run --format '{{.ID}} {{.Status}}'` (must be empty at the end).
   - **Reviewers, tests:** `uv sync`; `uv run pytest -q -rs`; `uv run pytest -q -m docker -rs`; `uv run ruff check .`.
   - **Reviewers, scoped searches** (examples):
     - `grep -rn "shell=True" src/sentinel`;
     - `grep -rnE -- "--privileged|--cap-add|--device|unconfined|docker\.sock|=host" src/sentinel`;
     - `grep -rnE "subprocess|os\.system|os\.popen" src/sentinel`;
     - `grep -rnE "innerHTML|outerHTML|insertAdjacentHTML|document\.write" src/sentinel/monitor`.
   - **Launcher,** before committing the findings files: `gitleaks git --staged --redact --no-banner .`.

9. **Constraints.**
   - Reviewers only report; they fix nothing (L11).
   - Tier `opus`, fresh context (CL). A fix that fails its re-check twice moves up one tier (CL; 07 §7).
   - The reviewer rules of item 4 hold: no `.env`, no network beyond Docker, no action that could harm the host, the time-boxes, no fabricated output.
   - The launcher passes on no author conclusions, not even in its own words.

10. **Required output** (each reviewer).
    - The findings table and the coverage table.
    - The verdict.
    - The commands run, with their real output: shortened where long, never edited.
    - The three largest risks, and the tests the reviewer wishes existed.

11. **After merge (lead).** The findings files, and what follows them.
    - Save the files (item 3), run gitleaks and commit; the lead merges (11 rule 3).
    - Route the findings:
      - findings in Person 2's directories go to Person 2, or under D15 to whoever builds that code (L11);
      - findings against a brief go to the lead.
    - Tell P2-08's owner whether the sandbox is cleared (L11).
    - P2-13 records each finding as fixed (with a regression test), deferred (with a reason) or rejected (with a reason) (the P2-13 brief, step 4(b)).
    - Record the agent counts and the token use (07 §5).

## 3. Stale or conflicting passages noticed while drafting

| # | Passage | Conflict | Resolution in this draft |
|---|---|---|---|
| 1 | 13 §3c, "Reviews" bullet | It names P2-12b as the sandbox plus P2-15 and P2-17. L10, 06 and 11 name the sandbox, then P2-03, P2-06b, P2-09, P2-10, P2-15 and P2-17 | Follows L10 (binding) |
| 2 | HO §5, table and text | P2-12 at 1.0 h and Person 2's sum at 14.5 h; 06 after L10 says 1.5 h and 15.0 h | Follows 06 and L10 |
| 3 | HO §5 table, P2-10 row | It leaves out `rearm` and `--profile` (06 P2-10; L29, L45, L46) | Follows 06 |
| 4 | 13 §3b, wave 3 | "P2-12b … no worktree needed"; this draft asks for a worktree, so that the reviewer's checkout holds no `.env` | Stricter; the lead confirms |
| 5 | The branch line given for these drafts (`p2/…`) | P2-12b belongs to Person 1 (06), so its findings files go on `p1/P2-12b` | Uses the owner's prefix; see OQ-A20 |
| 6 | 03 §8 vs 06 P2-10 | 03 has `doctor` build the image; 06's list of `doctor` duties leaves it out | OQ-A1 |
| 7 | P2-06a brief item 7 vs L18 | The gate asks the sandbox for "live containers of a run"; L18 allows exactly three exempt methods | OQ-A2 |
| 8 | 05 §8 (Phase 4) and 06 P4-06 vs L26 | The escape suite is scheduled in Phase 4, while focused checks ship with their component | OQ-A5 |
| 9 | 06 and 11 (POL-22 in P2-06b) vs 13 §3b | P2-05 and P2-09 need hardened host git before P2-06b starts | OQ-A7 |
| 10 | 03 §8 and the P2-02 Sandbox row vs L18 and POL-18 | "Removed after the run" cannot hold after a kill | OQ-A13 |
| 11 | 04 §6 vs the Docker CLI | "Every subprocess starts with a cleared environment" | OQ-A12 |
| 12 | L20 vs 03 §8 | Redact before the cap, vs capping at capture | OQ-A11 |

## 4. Open questions

Each question gives the options, the safest one and when the answer is needed. Brief items written for the safest option carry "(see OQ-An)".

**OQ-A1 — Who builds the sandbox image, and how does the build stay outside GATE-02's exempt list?**
- Context: 03 §8 says the image is "built by `doctor`", but 06 P2-10's list of `doctor` duties leaves the build out. L18 allows exactly three permit-exempt sandbox methods, and permits are bound to a run, while `doctor` has no run.
- Needed by: the P2-05 dispatch; a P2-10 follow-up.
- Options:
  1. P2-05 owns the image definition (Dockerfile, fixed pytest configuration, pins) and a builder module outside the Sandbox interface. `doctor` (P2-10) calls the builder, and no run, tool or gate path can reach it: a unit test asserts that `orchestrator/`, `tools/`, `forge/` and `llm/` never import it. The run path only inspects the image (health check) and runs it with `--pull=never`.
  2. Make the build a permit-checked Sandbox method. This cannot work: `doctor` has no run to bind a permit to.
  3. Add a fourth exempt method. This changes L18 and GATE-02.
- Safest: (1).

**OQ-A2 — How does the gate learn that a run's container is alive, without a fourth exempt method?**
- Context: the P2-06a brief (item 7) has the gate ask the Sandbox for "live containers of a run", for POL-02's "no file tool while the run's container is alive". L18 allows only three exempt methods.
- Needed by: the P2-02 contract; P2-05, P2-06a, P2-06b.
- Options:
  1. The read-only health check takes an optional run ID, and also reports whether that run has a live or unreaped container. `run` returns only after reaping, and records "unreaped" when it cannot confirm reaping. An unknown state answers "alive": fail closed.
  2. A fourth exempt, read-only method. This changes L18 and GATE-02.
  3. The gate tracks containers itself, from the sandbox's results. This misses a crash or a failed reap.
- Safest: (1).

**OQ-A3 — How is a permit verified and consumed, and who consumes it when a tool calls the sandbox?**
- Context: the P2-02 brief defines a permit as "gate-issued, single-use, bound to run, action and argument hash", but gives no way to verify one. `run_tests`, a tool that takes a permit (L18), calls the sandbox's `run`, a method that takes a permit.
- Needed by: the P2-02 contract, before P2-05 and P2-06b are dispatched.
- Options:
  1. The gate's permit registry (P2-06a, `tools/permits.py`) offers one atomic consume operation, which checks the binding and marks the permit used. One permit per gate decision. The component that performs the side effect consumes the permit; a wrapper such as `run_tests` only verifies it, without consuming it.
  2. Two permits per `run_tests` call, one for the tool and one for the sandbox, both issued at gate step 8.
  3. Receivers compare permit fields only. This is forgeable and not acceptable.
- Safest: (1).

**OQ-A4 — Who assembles the fixed pytest and ruff argv?**
- Context:
  - 04 §4.4: "configured test command + `-p no:cacheprovider -c <fixed> --` + node IDs";
  - 06 P2-05 owns the fixed `-c`, `--basetemp` and cacheprovider settings;
  - the P2-02 Sandbox row says "run a fixed argv".
- Needed by: P2-02, P2-05, P2-06b, P2-08.
- Options:
  1. The sandbox takes a typed request: the command kind (targeted tests, full suite or lint), plus the node IDs for targeted tests. It builds the argv from the configured commands, so no caller can leave out a fixed flag. It re-checks node IDs against the 04 §4.4 grammar as defence in depth; the gate's POL-11 stays the decision.
  2. The callers (P2-06b, P2-08) build the argv, and the sandbox refuses any argv whose fixed prefix is not exact.
  3. The callers build the argv, and the sandbox trusts them.
- Safest: (1), or (2) if the P2-02 contract is argv-based.

**OQ-A5 — Do ESC-01…ESC-09 ship with P2-05, or wait for Phase 4?**
- Context: L26 says a component's own focused integration check ships with it. 05 §8 and 06 P4-06 put the Docker escape suite in Phase 4.
- Needed by: P2-05.
- Options:
  1. All nine ship with P2-05, marked `docker`. P4-06 re-runs and extends them.
  2. ESC-01, 02, 03, 04, 08 and 09 now; the rest in P4-06.
  3. None before Phase 4.
- Safest: (1). Hostile Trap Pack input reaches the sandbox at P3-10, before Phase 4 (L10's reason), and P2-12b pass 1 needs evidence that the flags hold. The cost falls inside P2-05's 2.0 h planning estimate.

**OQ-A6 — How are symlinks, submodule links and other non-regular tree entries materialised?**
- Context: the plan does not say.
- Needed by: P2-05.
- Options:
  1. Refuse such a tree with a typed error and a recorded reason; the caller ends the run ERROR. The fixture has none, and the Trap Pack runs against the fixture (05 §6 step 3). List it as a v1 limitation for P6-01.
  2. Write symlinks as symlinks, and rely on no-follow opens everywhere on the host.
  3. Skip them. The worktree would then differ from the tree, which breaks L66.
- Safest: (1).

**OQ-A7 — Who builds the POL-22 runner, given that P2-05 and P2-09 need it before P2-06b starts?**
- Context: 06 and 11 give POL-22 to P2-06b, which starts after P2-05 merges (13 §3b). But P2-05 (the mirror and the worktree) and P2-09 (commit and push) already run host git in wave 2.
- Needed by: the wave 2 dispatch at T+1.5.
- Options:
  1. Split P2-06b. Part 1 is the runner, `tools/hostgit.py`, with its unit tests: sonnet, about 0.3 h of P2-06b's 1.0 h, depending only on P2-01. It is dispatched from T+0.5 and merged first. P2-05, P2-06b part 2 and P2-09 call only the runner.
  2. P2-05 builds the runner, and the others reuse it.
  3. Each task hardens its own git calls, which gives three implementations to review.
- Safest: (1). There is one implementation, owned where 06 puts it, available before its first user, and reviewed in P2-12b pass 1 together with the sandbox.

**OQ-A8 — Who creates and refreshes the local mirror and the run's git directory?**
- Context: 03 §8 assumes both ("checked out from a local mirror"; "the run's git directory lives in the data directory"), but no task builds them.
- Needed by: P2-05, P2-06b, P2-09.
- Options:
  1. P2-05's prepare-from-revision ensures the mirror: a clone or fetch from the configured local repository path, over the `file` protocol only, with object checks on. It also creates the run's git directory, which borrows the mirror's objects read-only. All of this happens inside that permit-checked action.
  2. P2-07's seeder or P2-10's `ingest` creates the mirror, outside the gate.
  3. `doctor` creates the mirror once.
- Safest: (1). Every object move stays under a permit and under POL-22.

**OQ-A9 — Where do worktrees live?**
- Context: the data directory is never mounted (L6; 03 §8, §10), and nothing in the plan places the worktrees.
- Needed by: P2-05.
- Options:
  1. A dedicated root outside `.sentinel/`: by default under the system temporary directory, created per run with owner-only parent permissions, with a configuration key from the lead. Then "the mount source is never inside the data directory" is a one-line check.
  2. `.sentinel/worktrees/<run>`. There is one place to clean up, but the mount source lies inside the data directory, and a path bug could expose the audit trail, read-only.
  3. Inside SENTINEL's checkout.
- Safest: (1).

**OQ-A10 — How are pytest, ruff and the fixture's dependencies pinned in the image, and do the image files carry the licence header?**
- Context: 03 §8 asks for "a pinned image (Python, pytest, ruff, the fixture's dependencies)". L5 makes the lead the only editor of `pyproject.toml` and `uv.lock`. L2 says nothing about Dockerfiles or `.ini` files.
- Needed by: P2-05.
- Options for the pins:
  1. The lead adds a `sandbox` dependency group to `pyproject.toml` and `uv.lock`: pytest, ruff, and the fixture's dependencies if P2-07 needs any. The builder exports the group with hashes and installs it with hash checking, from no other source.
  2. P2-05 writes a requirements file with versions and hashes under `sandbox/image/`.
  3. Versions only.
- Options for the header:
  - (a) The Dockerfile and the fixed pytest configuration carry the SPDX and copyright lines as comments, and the lead extends the L2 test to them.
  - (b) No header.
- Safest: (1) and (a). There is one hash-checked lockfile with one writer (L5), and a comment changes neither the image's behaviour nor pytest's.

**OQ-A11 — Where may the capture bounds cut, given that L20 redacts before capping?**
- Context: the sandbox (03 §8; REG T-19) and the repository tools (size caps) bound output before the gate redacts it. L20 puts redaction before the cap, so that a cap never splits a token.
- Needed by: P2-05, P2-06b, P2-06a.
- Options:
  1. The capture bounds are memory bounds, well above the gate's model-facing cap. They cut only at line breaks, dropping a partial line rather than keeping a fragment. The gate's cap stays after redaction (L20).
  2. Spill the full output to a capped file in the data directory, and let the gate redact all of it before capping.
  3. Accept the risk of a split token.
- Safest: (1).

**OQ-A12 — Which environment does the Docker CLI process get?**
- Context: 04 §6 says every subprocess starts with a cleared environment. But the Docker CLI needs `HOME` (contexts, Docker Desktop) or `DOCKER_HOST` (rootless Docker) to find the daemon.
- Needed by: P2-05.
- Options:
  1. A fixed allowlist, for the Docker CLI process only: `PATH`, `HOME`, `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CONFIG`, `DOCKER_CERT_PATH` and `DOCKER_TLS_VERIFY`, copied when present, never a `.env` name. A test checks that a fake secret generated at runtime does not reach it. Container variables are set separately, each with an explicit value.
  2. A fully cleared environment. This breaks Docker Desktop and rootless hosts, so judges on macOS could not run SENTINEL.
  3. Inherit the environment.
- Safest: (1).

**OQ-A13 — What happens to the worktree of a killed run?**
- Context: the P2-02 Sandbox row says worktrees are "removed after the run". But removal needs a permit (L18), and after a kill the gate is closed (POL-18).
- Needed by: P2-16 (the kill report's wording); P4-02.
- Options:
  1. Accept it in Phase 2: the files are inert, and nothing executes. List the kept worktree in the kill report, and let a later clean-up run through the gate after `rearm` (P4-02).
  2. Make worktree removal a fourth exempt method. This changes L18 and GATE-02.
- Safest: (1).

**OQ-A14 — May host git get restrictions beyond the list in 04 POL-22?**
- Context: while drafting, more repository-controlled inputs that git honours came to light:
  - replace refs: a hostile mirror could show other content for an object, so the verified files would differ from the committed ones, against L66;
  - pathspec magic in tool-made paths, against "explicit pathspec" (03 §9);
  - external diff and textconv drivers;
  - automatic gc, which could also prune objects that a run borrows;
  - objects that nobody checks on transfer.
- Needed by: P2-06b part 1.
- Options:
  1. Add `--no-replace-objects`, `--literal-pathspecs`, `--no-ext-diff --no-textconv` on diff and show, `gc.auto=0` and `maintenance.auto=false`, and `transfer.fsckObjects=true` on transfers, all as further restrictions. Update the text of 04 POL-22 to match.
  2. Keep only the 04 list.
- Safest: (1). Each item only restricts.

**OQ-A15 — Which commits may `git_history` show, and what does `HEAD` mean?**
- Context: 04 §4.4 gives a grammar but no scope. The mirror can hold commits that the run's base cannot reach, such as other branches and later commits.
- Needed by: P2-06b.
- Options:
  1. `HEAD` is the run's base commit, substituted by code, and only commits that the base can reach are shown. Code checks reachability; anything else is a recoverable error.
  2. `HEAD` is the mirror's HEAD, and any commit in the mirror can be shown.
- Safest: (1). It matches the run's view, and history outside the run's scope, with any secrets in it, stays out of the result.

**OQ-A16 — Is `edit_source` on a path that does not exist a tool error, or a counted POL-04 DENY?**
- Context:
  - 03 §5 lists "file not found" as a tool error that goes back to the model;
  - 04 POL-04 says FIXING may modify existing files only ("no create … DENY (counts toward POL-24)");
  - D14b counts POL-04 "forbidden writes", without saying whether a missing path is one.

  P2-06b reports the same fact either way; the decision is the gate's (P2-06a).
- Needed by: P2-06a, P2-06b.
- Options:
  1. A counted POL-04 DENY. This is the literal reading of POL-04, and it follows the gate's order, where policy (step 5) runs before execution (step 8).
  2. A recoverable tool error, not counted. This follows 03 §5's example: a typo is not a forbidden action.
- Safest: (1). It applies POL-04 and the D14b list as written, without creating an exception that no decision makes. The lead should still check it against the user's exact D14b text (INC-004: "safest" never moves a user decision). If (2) is chosen, POL-04's text needs an amendment.

**OQ-A17 — What exactly does Workspace `diff()` return, and do its object writes keep it a "read"?**
- Context:
  - L53 defines `diff()` as returning "the diff text and its tree id", "a read, no permit";
  - POL-21 needs the full worktree delta;
  - L66 needs the tree of the base plus the named paths only;
  - naming a tree id requires writing objects.
- Needed by: the P2-02 contract; P2-06b, P2-06c (POL-21), P2-08.
- Options:
  1. One call, taking the named paths as input, returns the full delta, the evidence tree id, and the diff text between the two trees. It writes only content-addressed objects into the run's git directory, and L53 counts those writes as part of the read.
  2. Two operations: one for the delta, one for the tree of the named paths.
  3. Compute tree ids without writing objects, by hashing tree objects in SENTINEL's own code. That is more code to get wrong.
- Safest: (1). It takes one snapshot, so no window opens between the delta and the tree. And the objects that P2-05 needs to build the verification worktree (L66) already exist.

**OQ-A18 — Should the grammars and path matchers have one implementation, and with which regex semantics?**
- Context:
  - the POL-03…05 path matching and the POL-11 grammars are gate rules (P2-06a, P2-06c), and the tools and the sandbox apply them again as defence in depth (L20);
  - 04 §4.4 writes the grammars as regexes, without saying whether `\w` is ASCII or Unicode, or whether `$` may match before a trailing newline (Python's `$` does);
  - P2-05 and P2-06b part 1 start before P2-06a merges.
- Needed by: P2-02, P2-05, P2-06a, P2-06b.
- Options:
  1. One implementation. The grammars are defined with the tool input schemas in `domain/` (L55; the lead writes them in P2-02, so they exist before wave 2), with full-match semantics and ASCII `\w`. `policy/`, `tools/` and `sandbox/` import them. The path matchers stay in `policy/` and are imported once P2-06a merges.
  2. A copy in each component, tested against one shared table.
  3. Python's defaults: Unicode `\w`, and `$` before a newline.
- Safest: (1). Every component checks the same thing as the gate, and an identifier made of look-alike letters cannot pass.

**OQ-A19 — Who registers the `docker` pytest marker and owns the shared skip hook?**
- Context: 05 §1a requires that Docker tests skip with a printed reason. P2-01 registers only the `live` marker (L49), and `pyproject.toml` and the shared test configuration are the lead's (L5). Several tasks write `docker` tests: P2-05, P2-06b, P2-16 and P2-11.
- Needed by: before the first `docker` test merges.
- Options:
  1. The lead registers `docker`, selected by default, and adds one skip hook to `tests/conftest.py`. The hook calls the sandbox's read-only health check and prints "Docker daemon not available".
  2. Each task writes its own skip logic.
- Safest: (1). There is one rule and one reason text, and no task can skip in silence.

**OQ-A20 — Who launches P2-12b if Person 1 built P2-05 under D15 and Person 2 is still absent?**
- Context: 11 rule 6 hands the launch to Person 2 in that case, which assumes that Person 2 is there.
- Needed by: the D15 decision at T+1.5.
- Options:
  1. Person 1's session launches fresh Opus reviewers anyway, which still meets CL's requirement of a different agent. It records the missing person-level separation in the phase report, and Person 2 reads the findings on return.
  2. Wait for Person 2. This blocks P2-08 on the critical path.
  3. No review. This breaks CL and G2.
- Safest: (1).
