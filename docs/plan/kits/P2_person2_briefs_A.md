# Draft briefs A for Person 2's Phase 2 tasks (P2-06b-1, P2-05a, P2-05b, P2-06b, P2-10b, P2-12b) — planning text, no code — drafted 2026-11-27 for review

> **Status.** This is planning text only. No code exists, and nothing here is described as built or tested.
> - `date -u` at the start of drafting showed 2026-11-26T23:09Z, before kickoff (2026-11-27 18:00 UTC). The local date (CET) was already 2026-11-27.
> - Patched on 2026-11-27, before kickoff (`date -u` showed 00:23Z at the start of the patch), to the lead decisions of 14 §1–§2. Every decision that answers or changes a brief is written into the brief's items (L149); §4 only names the answering decision. L150–L180 answer the independent review of this file (K1). P2-05 is split into P2-05a and P2-05b (L151), and the host-git runner is its own brief, P2-06b-1 (L124, L152).
> - Patched again on 2026-11-27, before kickoff (`date -u` showed 01:12Z), for the re-check of briefs A and C (L189: N2–N4, N7–N11 and the P2-10b mini-brief). The briefs cite all of 14 §1–§2, never a closed range (L189 N2).
> - Every estimate is a planning estimate (06, "About Est. (h)").
> - Drafted by one Opus agent of Person 1's session and patched by another, for the lead's review.
> - **Who runs these.** Person 1's session (D18, L69). Each task is claimed on the board in `NOTE_FOR_RUTHLER.md`, and the claim is pushed before the agent starts (L70). Branches are `p1/<task-id>`; commit messages and PR descriptions say "D18". Person 1's session fixes the review findings in these tasks (L11, L69) and launches P2-12b with fresh Opus reviewers (L71, L137).

## 1. How to use this draft

- **Format.** One brief per task, with the eleven items of the P2-01 brief in 13 §4. Item 4 holds the general requirements; items 5 and 6 hold the task-specific groups. P2-05a and P2-05b also share one section, which comes before them and is part of each of the two briefs (L151).
- **Authority.** The order of 13 §1 applies:
  - first D1–D18 (00 §3), REG §1 and §7a, 13 §2 L1–L68 and all of 14 §1–§2;
  - then the plan files.

  Where this draft disagrees with them, the draft is corrected, not followed. Where a brief and 14 §2 differ, 14 §2 wins.
- **Source tags.** As in 13 §1 (00–12, REG, HO, CL, INC), plus three more:
  - `Ln` = a decision in 13 §2 (L1–L68) or in 14 §1–§2 (L69 onwards; the briefs cite all of 14 §1–§2, never a closed range, L189);
  - `P1-03` = `docs/reviews/P1-03_threat_model_review.md`;
  - `OQ-An` = an open question of the first draft, answered in §4 below.
- **Shared rules.** The "Shared rules for every brief below" of 13 §4 apply unchanged to every brief here: the branch is `p1/<task-id>`, the claim on the board is pushed before dispatch (L70), and commit messages and PR descriptions say "D18".
- **Decisions in the items (L149).** Every open question of the first draft is answered by a lead decision in 14 §2, and the answer is written into the brief items. §4 lists, per question, the decision that answers it.
- **D14 guard (INC-003, INC-004).** These briefs build mechanisms that report facts, and P2-12b checks that they do. None of them counts a DENY, escalates a run or sets taint; the gate and the orchestrator do that, exactly as D14, D14b and L28 say. A brief item that seems to move that line is a drafting error: report it.
- **Environment facts.** Observed by the drafting agent on Person 1's machine on 2026-11-26 after 23:09 UTC. This is command output about the machine, not a claim about SENTINEL.
  - **Base image.** The lead pulled `python:3.12-slim` on 2026-11-26; its RepoDigest is `python@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b`.
    - `docker image inspect python:3.12-slim --format '{{json .Descriptor}}'` reports the media type `application/vnd.oci.image.index.v1+json` for that digest.
    - So the pin is the multi-platform index digest, not a single-platform manifest. The platform stored locally is linux/amd64.
  - **Docker.** `docker version`: client and server 29.1.3. `docker info`: storage driver overlayfs, cgroup v2, security options apparmor, seccomp (builtin profile) and cgroupns; not rootless.
  - **git.** `git --version`: 2.53.0.
- **The briefs and their timing** (L124, L151, L152, L155, L169, L179, L189 N10). Times are hours after kickoff, as in 13 §3b. Every brief runs in Person 1's session (D18).

  | Brief | Tier | Est. (h) | Window | Depends on | Merge (L147 order) |
  |---|---|---|---|---|---|
  | P2-06b-1 host-git runner | `opus` (L179) | 0.3 | T+0.5 → 0.8 | P2-01 | third, after P2-02; before P2-05a, P2-05b and P2-09 start (L152) |
  | P2-05a sandbox: launch, supervision, label kill, health check, ESC tests | `opus` | 1.5 | from T+1.5, beside P2-05b; its `docker` tests run once P2-05b is on `main` | P2-02 (P2-06b-1 merged before it starts, L152); P2-05b for its `docker` tests and merge | in P2-05's slot, right after P2-05b |
  | P2-05b sandbox: worktrees, mirror, materialisation, image and builder | `opus` | 1.5 | T+1.5 → 3.0, beside P2-05a | P2-02, P2-06b-1 | in P2-05's slot, first of the two |
  | P2-06b repo tools (part 2) | `sonnet`; `safe_open.py` at `opus` (L179) | 1.5, for its two agents in sequence (L189 N10) | non-sandbox parts from T+1.5; `run_tests` and the `docker` tests T+3.5 → 4.0, once both sandbox parts have merged | P2-02, P2-06b-1; P2-05a and P2-05b for `run_tests` and the `docker` tests; P2-06a and P2-06c for merge | P2-06b's slot |
  | P2-10b `doctor` builds the image | `sonnet` | 0.25 | right after P2-05 merges (≈ T+3.5) | P2-05a, P2-05b, P2-10; P2-06a for the empty registry (L189 N7) | after P2-05 ("then the rest", L147); reviewed in P2-12b pass 2 (L187) |
  | P2-12b review | fresh `opus` reviewers | 1.5 (0.5 + 1.0) | pass 1 T+3.5 → 4.0, as soon as both sandbox parts have merged; pass 2 from about T+5.0, after P2-15 (L189 N10) | pass 1: P2-05a, P2-05b, P2-06b-1; pass 2: P2-03, P2-06b, P2-09, P2-10, P2-10b, P2-15, P2-17 | findings files only |

  The split adds 1.0 h of agent time (P2-05 was 2.0 h; it is now 2 × 1.5 h). Both agents work from T+1.5 to about T+3.0, and P2-05 lands at about T+3.5, after P2-05b has merged and P2-05a has rebased and run its `docker` tests (L151, L189 N10). P2-06b's time-box is 1.5 h for its two agents in sequence, `opus` for `safe_open.py`, then `sonnet` for the rest (L187, L189 N10); its 0.3 h runner moved to P2-06b-1 (L124). P2-08 still starts at T+4.5 (L189 N10). The new task P2-10b (sonnet, 0.25 h, Person 1's session) wires `doctor` to the image builder right after P2-05 merges (L155); its short brief is in §2 below (L189).

## 2. Briefs

### P2-06b-1 — Host-git runner, POL-22 (Person 1's session (D18), opus; est. 0.3 h, T+0.5 → 0.8; depends on P2-01)

**Branch** `p1/P2-06b-1`, claimed on the board and pushed before dispatch (L70); commit messages and PR descriptions say "D18" · **Agent** tools engineer, `opus` (L179), in its own worktree (06 P2-06b; 07 §2, §4 step 4) · **Wave** 1: dispatched at T+0.5 beside P2-02, because it needs only P2-01 (L124, L152; 13 §3b) · **Merge** third, after P2-01 and P2-02 (L147), and before P2-05a, P2-05b and P2-09 start (L152) · **Review** P2-12b pass 1, together with the sandbox (L124, L152) · **Findings** fixed by Person 1's session (L11, L69).

1. **Goal and why.**
   - Build the one hardened host-git runner, `src/sentinel/hostgit.py` (L84, L124). It is the only way any SENTINEL code calls host git: P2-05b (mirror, run git directory, worktrees), P2-06b (`git_history`, Workspace `diff()`, re-hashing), P2-09 (commit and push to the local forge) and later P3-04 (04 POL-22; 03 §9; REG T-02).
   - Host git acting on repository-controlled files can run commands on the host (REG T-02; TH-19). One implementation, available before its first user, gives one copy of security-relevant code to review (L84, L124).
   - It is a neutral module beside `config.py` (03 §14), so P2-05b, P2-06b and P2-09 can start at T+1.5 against a merged runner (L151, L152).

2. **Read first.**
   - CL: hard rules; "Engineering conventions".
   - 03: §1 items 6 and 7; §8 Worktree; §9 (Host git, Commit, Push); §14.
   - 04: §3 TH-19; §4.2 POL-11 and POL-22 (its text already holds the L131 restrictions); §4.4 (the revision grammars); §6.
   - 05: §1 rules 5 and 7; §5c ADV-02b.
   - REG: §3 T-02, T-10.
   - 13 §2 L2, L26.
   - All of 14 §1–§2, in particular L84, L124, L131, L135, L152, L163, L179, L182 and L189 (N3, N4).
   - The git release notes for 2.24 (`--end-of-options`) and 2.32 (`GIT_CONFIG_GLOBAL`).

3. **Owns.** `src/sentinel/hostgit.py` and `tests/unit/test_hostgit.py` (L152). Everything else is read-only, including `domain/`, `tools/`, `sandbox/`, `forge/`, `config.py`, `pyproject.toml` and `uv.lock`.

4. **Content requirements: who calls it and how.**
   - **The only path to host git.** P2-05b, P2-06b and P2-09 call only this runner (L124). No other module starts git.
   - **A fixed argv per operation.** Callers name an operation and pass its revision and path arguments; the runner builds the argv itself. No caller passes raw git options.
   - **The operations it offers** (L189 N3), each with its fixed argv: clone with `--no-local`, and fetch; init of the run's git directory with alternates; peel to a commit and to a tree; `ls-tree`; `cat-file --batch`; `merge-base --is-ancestor`; log; `diff-tree -M -C`; per-path show; `hash-object --no-filters`; `read-tree`; `update-index --cacheinfo`; `write-tree`; `diff-tree -p`; `commit-tree`; init `--bare`; push; read a file at a tree id (L182); status.
     - **Additions** go through the P2-06b-1 agent, continued by SendMessage, and merge before the consumer needs them (L189 N3). No consumer adds a git operation of its own or calls git another way.
   - **Revisions and paths:**
     - `--end-of-options` comes before any revision or path;
     - a revision argument is one of two things: a full 40-hex object ID or a ref chosen by code; or, for the one resolve operation that peels a value to a full object ID, a model or triage value that the caller has already checked against its POL-11 grammar (04 POL-22, §4.4; the grammars live in `domain/`, L135). It is never an unchecked model value;
     - it refuses any revision or path argument that begins with `-`.
   - **No program but git**, started with an argument list, never a shell.
   - **A timeout and a bounded output** on every call. No argv or environment appears in error text that could hold a path or a token (04 §6).

5. **Fixed configuration on every call** (04 POL-22; L131).
   - The git binary's absolute path, resolved once.
   - `-c core.hooksPath=/dev/null -c core.fsmonitor= -c protocol.allow=never` and `--no-optional-locks`.
   - `--no-replace-objects` and `--literal-pathspecs`.
   - `-c gc.auto=0 -c maintenance.auto=false`.
   - `-c transfer.fsckObjects=true`, so objects are checked on every transfer.
   - `--no-ext-diff --no-textconv` on diff and show.
   - Each item only restricts (L131).

6. **Directories, environment, transfers and the version floor.**
   - **Directories:** explicit `--git-dir` and `--work-tree`. The work tree is the run's worktree only when the command reads it; otherwise it is a fixed empty directory that SENTINEL owns, so no command reads repository files it does not need. This is this brief's reading of POL-22: report it.
   - **Working directory** outside the worktree, so that nothing is discovered from it.
   - **Environment.** It is cleared down to:
     - `GIT_CONFIG_NOSYSTEM=1` and `GIT_CONFIG_GLOBAL=/dev/null`;
     - `HOME` set to an empty directory that SENTINEL owns, so no user-level git file is read;
     - a fixed `PATH`, `LC_ALL=C` and `GIT_TERMINAL_PROMPT=0`;
     - `GIT_INDEX_FILE`, where an operation needs a temporary index.
   - **Moving objects** (04 POL-22; 03 §9 Push; REG T-10).
     - `protocol.allow=never` stays, except that a call which moves objects allows exactly one protocol: `file` between SENTINEL's own repositories, or `https` for the GitHub push only.
     - The push token path (`GIT_ASKPASS`, reading an inherited descriptor) belongs to the forge tasks. It is the runner's only credential exception.
   - **Git version.** Refuse to run when host git is older than 2.32, the release that added `GIT_CONFIG_GLOBAL` (`--end-of-options` came in 2.24); confirm both against the git release notes (04 POL-22). An older git would silently read the user's global configuration, and POL-22 would not hold. Person 1's machine has 2.53.0 (§1).

7. **Acceptance.**
   - (a) **Unit, argv and environment** (04 POL-22; 04 §6; 05 §1 rules 5 and 7):
     - every call's argv and environment are exactly those of items 5 and 6;
     - `--end-of-options` comes before every revision and every path, and a revision or path that begins with `-` is refused;
     - the working directory is outside the worktree;
     - a git older than 2.32 is refused;
     - `GIT_DIR`, `GIT_WORK_TREE`, `GIT_CONFIG_PARAMETERS` and a fake secret, all set in the parent environment at runtime, reach no git process.
   - (b) **Observable canaries** (L163). Hostile configuration that sets `diff.noprefix=true` and `core.abbrev=4` is planted wherever git would read it without the hardening: a global file reached through the parent's `HOME` or `GIT_CONFIG_GLOBAL`, a system file through `GIT_CONFIG_SYSTEM`, and a `.git` file in the work tree that points at a hostile git directory. Diff and log output through the runner still shows the normal `a/` and `b/` prefixes and full 40-hex IDs.
   - (c) **Configuration origins** (L163): `git config --show-origin --list` through the runner, on a git directory whose own config file is empty, shows only command-line entries.
   - (d) **Mutation check** (L163, L189 N4): the test removes one isolation layer at a time (for example `--git-dir` or `GIT_CONFIG_GLOBAL`), by patching inside the test only. For each layer, the canary of (b) is planted where only that layer guards it, and the test asserts that the canary appears (lost `a/` and `b/` prefixes or abbreviated IDs). A layer whose removal makes no canary appear is a finding: its test passes without exercising its property.
   - (e) **ADV-02b, runner part** (05 §5c; REG T-02): a `.git` file in the work tree points at a hostile git directory whose configuration sets `core.fsmonitor` and `core.hooksPath` to a command that creates a marker file, and a hostile `.gitconfig` sits in a fake HOME. After status, diff, show, log and an object-moving call through the runner, the marker file does not exist.
   - (f) **Transfers:** an object-moving call allows exactly one protocol and refuses every other; a fetch of a corrupt object over `file://` fails, because `transfer.fsckObjects` is on.
   - (g) `uv run pytest -q` (the SPDX test included, L2) and `uv run ruff check .` pass.

8. **Commands.**
   - `date -u`, first and again before each commit.
   - `git --version` (must be 2.32 or later).
   - `uv run pytest -q tests/unit/test_hostgit.py`.
   - `uv run pytest -q`; `uv run ruff check .`; `gitleaks git --staged --redact --no-banner .`.

9. **Constraints** (on top of 13 §4).
   - Never pass a model value to git unless it has passed its grammar and stands after `--end-of-options`.
   - No `shell=True`, and no program but git.
   - Tests build their hostile repositories in temporary directories outside the checkout and generate their fake secrets at runtime.
   - Time-box: 0.3 h (planning estimate). If it will be exceeded, tell the lead at once: P2-05a, P2-05b and P2-09 wait for this merge (L152).

10. **Required output** (on top of 13 §4).
    - A table: acceptance item → test name → real result.
    - The git version found.
    - The operations the runner offers, with their fixed argv, for P2-05b, P2-06b and P2-09.
    - Every place where this brief's reading of POL-22 (item 6, Directories) was applied.

11. **After merge (lead).**
    - Record the merge commit on the board (L70).
    - P2-05a, P2-05b and P2-09 may start (L152). P2-05b and P2-09 call host git only through `sentinel.hostgit`, and P2-06b starts its non-sandbox parts against it (L124, L151).
    - Include `src/sentinel/hostgit.py` in P2-12b pass 1 (L124, L152).
    - When a consumer needs an operation that is not on the item 4 list, continue this agent by SendMessage to add it, and merge that change before the consumer needs it (L189 N3).

---

### P2-05 — Sandbox, Docker only: the section P2-05a and P2-05b share (L151)

Both agents receive this section with their own brief. P2-05 was one 2.0 h task; L151 splits it into two parallel Opus agents (D16), 1.5 h each from T+1.5, so that the no-slack chain P2-05 → P2-06b → P2-08 (13 §3b) gets slack without dropping scope. Where a brief and this section differ, this section wins; where either differs from 14 §2, 14 §2 wins.

- **What the whole sandbox does** (06 P2-05).
  - Every execution of repository or model-written code runs in a network-isolated Docker container and nowhere else (D13; 04 POL-23; 03 §8 "What runs inside"). That covers `run_tests`, the V1 re-run, V2, V3 and V4.
  - A trusted repository is not trusted code: the model wrote the test and the fix after reading hostile input (04 §2 trust rule; REG T-01).
  - It holds the boundary between the sandbox and the host (03 §8; 04 §4.6; REG §7a M1, T-02, T-08):
    - the worktree is the only mount, read-only and without `.git`;
    - size-capped tmpfs at `/tmp` and HOME is the only writable area;
    - no data directory, config, `.env`, `$HOME` or Docker socket is inside.
  - It gives the kill path its step 4 and the reconciler its startup reaping: kill by the labels `sentinel.run=<id>` and `sentinel.instance=<instance id>` (03 §3.2; 04 §7; REG T-07; KS-I2; L139).
  - It lies on the Phase 2 critical path (06 Phase 2 critical path; 13 §3b). GATE-02, a G2 condition, needs its permit checks (L13, L18).
  - P2-08 integrates it only after P2-12b's critical findings are fixed (L11).
- **Who builds what** (the merged P2-02 Sandbox interface, L158).
  - **P2-05a:** `run`; the three permit-exempt methods, which only stop or inspect: kill by label, startup reaping and the read-only health check (L18); and the class that implements the P2-02 Sandbox interface.
  - **P2-05b:** `prepare_from_revision`, `prepare_from_tree` and `release`, as an internal worktree manager; the image directory and the builder `build_image(settings)`, which is not a Sandbox method (L118, L155); and the Docker CLI runner, because the builder is its first user and P2-05b merges first.
  - Exactly three methods take no permit (L18; GATE-02 asserts that list). Neither brief adds an exempt method, and no second, permit-free path may lead to an action's effect (CL: never add a bypass).
- **The action-method preamble** (L18, L120, L157; 03 §3.1 step 8, §3.2 "Races"). The Sandbox class (P2-05a) runs it first in each of the four action methods (`run`, `prepare_from_revision`, `prepare_from_tree` and `release`), before any I/O, in this order:
  1. Consume the permit through the gate's registry (P2-06a, `tools/permits.py`), in its one atomic operation that checks the binding and marks the permit used (L120). The binding is this run, the action from the L157 vocabulary (`run_tests`, `v1_rerun`, `v2`, `v3_suite`, `v4_lint`, `prepare_from_revision`, `prepare_from_tree`, `release`) and the hash of the canonical typed sandbox request (L157). The sandbox performs the side effect, so the sandbox consumes the permit; a wrapper such as `run_tests` only verifies it (L120). A missing, used or mismatched permit means a refusal with no side effect.
  2. The health check (POL-23). When it fails, the method refuses with the POL-23 error.
  3. The kill flag and the run's cancellation token.

  The registry is a required constructor argument of the Sandbox class, and `src/` has no null or default registry (L157). P2-06a's registry merges after the sandbox (L147), so both briefs test against a fake of the P2-02 verify and consume operations (L120); the fake lives only in the tests. The callers that use only the three exempt methods, `doctor`, `stop_request`, the reconciler and the `docker` skip hook, pass a real, empty registry from `tools/permits.py` that refuses every action (L189 N7); they never get a null registry, and no exempt method is added for them. The worktree manager (P2-05b) takes no permit: it is reached only through the Sandbox class, after the preamble, and only the Sandbox class module imports it (L187, L189 N8).
- **Seams fixed here**, so that both agents can work at once. P2-05a codes against (a) and (b) with fakes in its unit tests until P2-05b is on `main`; nothing temporary stays in `src/`.
  - (a) **The Docker CLI runner** (P2-05b). Every Docker call of both briefs goes through it.
    - It uses the binary's absolute path, resolved once, and takes an argument list, never a shell.
    - Every call has a timeout, so a hung daemon cannot hang the kill thread (03 §1 item 6).
    - Its process environment is the L129 allowlist only: `PATH`, `HOME`, `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CONFIG`, `DOCKER_CERT_PATH` and `DOCKER_TLS_VERIFY`, copied when present, never a `.env` name.
    - It has two forms: a bounded call, which returns the exit code and bounded output; and a started process for an attached run, whose output P2-05a's supervision reads incrementally.
  - (b) **The worktree manager** (P2-05b). `prepare_from_revision` and `prepare_from_tree` take the P2-02 request without the permit, plus the run's cancellation token, and return the `WorktreeHandle` (run ID, path, git directory, base commit, base tree; L158). `release` takes the handle. Only the Sandbox class module (P2-05a) imports the manager (L187, L189 N8).
  - (c) **The image ID file.** `build_image(settings)` (P2-05b) returns the image ID and writes it atomically, as one line, to `.sentinel/sandbox/image_id` under the settings' data directory (L155). The health check (P2-05a) reads that file and checks that the image exists under exactly that ID. A missing or malformed file, or an absent image, makes the sandbox "not ready", with the reason "sandbox image missing". Runs use that ID with `--pull=never` (L118).
  - (d) **Values both briefs use.** Before dispatch, the lead commits them in `src/sentinel/sandbox/layout.py` (one writer, as for `domain/`; neither brief edits it): the fixed non-root container user `10001:10001`; HOME `/home/sandbox`; the mount point `/work`; and the fixed pytest configuration at `/etc/sentinel/pytest.ini` inside the image. L188 fixes these values, and the file is one of P2-02's owned files (13 §4 P2-02; L189 N9).
- **Files.** One writer per file. P2-05a owns its modules, `tests/conftest.py` and the Docker job in `.github/workflows/ci.yml`. P2-05b owns its modules and the image directory, except `src/sentinel/sandbox/image/requirements.txt`, which is the lead's (P2-01, L156). The module names are proposals; the split by responsibility is fixed. Test files are named `test_sandbox_<part>_*.py`, with parts that differ between the two briefs, so the branches never add two files of the same name (the test directories may not be packages).
- **Merge order** (L147, in P2-05's slot). P2-05b merges first. P2-05a then rebases onto it, switches its fakes to the real runner and manager, runs its `docker` tests against the image that `build_image(settings)` built, and merges. P2-12b pass 1 starts when both have merged (L71, L169).
- **Docker tests in both briefs** (05 §1a; L154, L164, L169).
  - One host-wide file lock for `docker`-marked tests: a session fixture in `tests/conftest.py` (P2-05a), with the lock file in the user's cache directory, shared across worktrees (L164). Until P2-05a merges, the P2-01 skip hook (`docker info`) applies, and P2-05b runs its `docker` tests only while no other `docker` test session runs on the host.
  - Each test session uses its own temporary data directory, with its own instance ID in that directory's `instance_id` file, as `.sentinel/instance_id` is for the real data directory (L139, L183). Container checks filter by the session's instance ID and run IDs (L164).
  - No `docker` tests run during a live run (L164).
  - Tests use short timeouts, so the suite fits P2-12b's 0.5 h pass 1 (L169).
  - Fake secrets are generated at runtime (05 §1 rules 5 and 7).
- **Read first (both briefs).**
  - CL: hard rules; "Engineering conventions" (ToolGate, permits, never a bypass).
  - 00 §3 D13 and D18 (who runs these tasks).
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
  - REG: §1 D13; §3 T-01, T-02, T-07, T-12, T-19, T-23, T-26; §7a M1.
  - P1-03: T-01, T-02, T-07, T-19 (the threats these controls answer).
  - 13:
    - §2 L3, L5, L6, L18, L25, L26, L29, L34, L61, L66, L68;
    - §3b wave 2; §3c rows T+1.5, T+3.5 and T+4.5 (timings as changed by L151 and L189 N10);
    - the P2-02 brief: the Sandbox and Permit rows, its "Additions from 14 §2" line, and "What Person 2's tasks take from it";
    - the P2-16 brief, items 5, 8 and 10 (what the kill path calls).
  - All of 14 §1–§2, in particular L118–L130, L135, L136 with L154, L139, L150, L151, L155–L158, L161, L164, L165, L169–L172, L183, L187, L188 and L189.
  - HO: §7.3 (the `NO_NETWORK_OK` check), §8 (Sandbox row), §9.
  - The merged `src/sentinel/domain/` contract, `src/sentinel/hostgit.py` (P2-06b-1) and `src/sentinel/sandbox/layout.py` (the lead).

---

### P2-05a — Sandbox A: launch, supervision, label kill, health check, ESC tests (Person 1's session (D18), opus; est. 1.5 h, from T+1.5; depends on P2-02; P2-05b for its `docker` tests and merge)

**Branch** `p1/P2-05a`, claimed on the board and pushed before dispatch (L70); commit messages and PR descriptions say "D18" · **Agent** systems engineer, `opus`, in its own worktree (06 P2-05; 07 §2 "sandbox and process supervision", §4 step 4; L151) · **Wave** 2, from T+1.5 in parallel with P2-05b (L151; 13 §3b); P2-06b-1 has merged before it starts (L152); its `docker` tests run once P2-05b is on `main` · **Merge** second of the two, rebased onto P2-05b (shared section) · **Review** P2-12b pass 1, two fresh Opus reviewers launched as soon as this merges (L10, L11, L71, L169) · **Findings** fixed by Person 1's session (L11, L69).

1. **Goal and why.**
   - Build the half of the sandbox that runs code and stops it: the container launch with its fixed flags, supervision with capped output, the kill path's step 4 (kill by label), startup reaping, the read-only health check with its run query, and the class that implements the P2-02 Sandbox interface (shared section).
   - Every execution of repository or model-written code goes through `run` (D13; POL-23), so the flags here are the boundary that the shared section describes.
   - The kill must work while the gate is closed (POL-18): kill by label and startup reaping are two of the three permit-exempt methods (L18; KS-I2).
   - The ESC suite ships here, because hostile Trap Pack input reaches the sandbox at P3-10, before Phase 4 (L122).

2. **Read first.** The shared list above, which includes all of 14 §1–§2; then closely: 03 §3.2 and §8 (Container, Mounts, Supervision, Startup); 04 §4.6, §6 "Never handed on" and §7; 05 §1a, §5 (K02, K11–K13) and §5b; the P2-16 brief, items 5, 8 and 10; 14 L119, L121, L122, L128, L129, L139, L150, L154, L161, L164, L165, L169, L172, L183, L187, L188 and L189 (N7, N8, N11).

3. **Owns.** Everything else is read-only, including P2-05b's files, `src/sentinel/sandbox/layout.py` (the lead), `domain/`, `tools/`, `killswitch/`, `cli.py`, `config.py`, `sentinel.toml`, `pyproject.toml` and `uv.lock`.
   - **`src/sentinel/sandbox/`** (03 §14: Docker backend, supervision, label reaping; an empty package from P2-01, L4). Proposed modules:
     - the Sandbox class, with the preamble of the shared section;
     - Docker launch and flags, including the argv built from the typed request (L121);
     - supervision and capped output;
     - label kill and startup reaping;
     - the read-only health check.
   - **Tests** (L26), named `test_sandbox_<part>_*.py` with the parts `launch`, `run`, `kill`, `health`, `esc` and `skip`:
     - `tests/unit/sandbox/`, without Docker: argv construction, permit refusals, caps, the health check against a fake runner, the skip hook;
     - `tests/integration/sandbox/`, marked `docker`: the escape cases, kill and reaping, the end-to-end run.
   - **`tests/conftest.py`** (L154, L164): the `docker` skip hook, the host-wide lock, the per-session instance ID and data directory, and the image fixture. The skip hook calls the health check on a Sandbox built with a real, empty registry from `tools/permits.py` that refuses every action (L189 N7).
   - **The Docker job in `.github/workflows/ci.yml`**, which L3 lets owners add (L3; L155; 05 §1a, §9):
     - `permissions: contents: read` and no secrets;
     - the build step: it builds the image through `build_image(settings)`, as the image fixture does, before the `docker` tests, and prints the image ID (L155);
     - on a runner without Docker, the Docker tests skip with a printed reason.

4. **Content requirements: interface, permits, results.**
   - **The interface.** Implement the merged P2-02 Sandbox interface exactly (L158). A missing field or method goes to the lead, who makes contract changes (L73); never edit `domain/`.
   - **Action methods.** `run`, and the three worktree methods that the Sandbox class passes to P2-05b's manager. Each one runs the shared preamble first: permit, then POL-23, then the kill flag and the token.
   - **Permit-exempt methods.** Exactly three methods take no permit, and they only stop or inspect (L18; GATE-02 asserts that list):
     - kill by label. This is one method with a scope: one run, every run of this instance, or every SENTINEL container on the host, for `sentinel stop --all-instances` (L139);
     - startup reaping, for this instance;
     - the read-only health check.

     The image builder is not a Sandbox method (L118).
   - **Permit check.** It is the first step of every action method, before any I/O (03 §3.1 step 8; 04 §4.1 step 8; GATE-02), as the shared preamble says (L120, L157).
     - The permit must be present, gate-issued and unused.
     - It must be bound to this run, this action and the hash of this call's canonical typed request (L157).
     - It is consumed atomically, through the registry (L120).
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
   - **Health check** (`Sandbox.health_check()`, L80).
     - It reports the sandbox level `docker` (L68), or "not ready" with a reason, for `doctor` to print (03 §3, CLI row).
     - It checks that the daemon answers, and that the image is present under the ID recorded in `.sentinel/sandbox/image_id` (shared section (c); L155).
     - Given a run ID, it also says whether that run has a live or unreaped container (L119). When that state cannot be established, it answers "alive": fail closed.
     - It never starts, execs or writes (L18), and its duration is bounded.
   - **Instance ID** (L139). Every container carries `sentinel.run=<run id>` and `sentinel.instance=<instance id>`, the random ID that `doctor` (P2-10) creates with a CSPRNG in the data directory's file `.sentinel/instance_id` (L183, L187; L189 N9). Without a readable instance ID in that file, a launch refuses: an unlabelled container is never started (L187).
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
       | capture bound | 256 KiB head plus 256 KiB tail, per stream; a memory bound well above the gate's model-facing cap (L128) | proposal |
   - **Test seams.** Three hooks, reachable only by constructor injection in tests, never through configuration or the environment (05 §2 "test-only fault hooks"; CL: never add a bypass):
     - an injectable Docker CLI runner, for unit tests without Docker;
     - an injectable worktree manager, for unit tests without git, and before P2-05b is on `main`;
     - a test-only delay hook between container creation and start, for K13.

     In production, the Sandbox class builds the real runner and manager itself, from P2-05b's modules, once rebased onto them.

5. **Container and image use.**
   - **One container per command** (03 §8 Container). Every launch uses all of these:
     - `--rm --init --network none --ipc none --read-only --cap-drop ALL --security-opt no-new-privileges`;
     - `--log-driver none`, so that a printing test cannot fill the host disk; attach still streams the output (L150; TH-09);
     - `--user <the layout.py user>`;
     - `--pids-limit`, `--memory`, `--memory-swap <same as memory>`, `--cpus`;
     - `--tmpfs /tmp:size=<cap>,nosuid,nodev,noexec` and `--tmpfs <the layout.py HOME>:size=<cap>,nosuid,nodev,noexec`, with `HOME` set to it;
     - `--label sentinel.run=<run id>` and `--label sentinel.instance=<instance id>` (L139), where the run ID is generated by SENTINEL, never taken from input (ID-01);
     - `--workdir <the layout.py mount point>`;
     - `--pull=never`;
     - the image, by the ID recorded at build time (shared section (c)).

     Sources: 03 §8; 04 §4.6; TH-07, TH-09, TH-18; L139, L150, L172. Swap equal to memory keeps the memory limit a real bound. With `--ipc none` there is no writable `/dev/shm`, so the two capped tmpfs mounts stay the only writable areas (L172; 04 §4.6). `--pull=never` means a run never pulls an image and never runs a different one (03 §8 "pinned image"; 04 §4.6 Image).
   - **Never use** (03 §8 Mounts; 04 §6 "Never handed on"):
     - `--privileged`, `--cap-add`, `--device`;
     - a `--security-opt` that loosens seccomp or AppArmor;
     - a host namespace: `--network`, `--pid`, `--ipc`, `--uts` or `--userns` set to `host` (`--ipc` is fixed to `none`);
     - `--add-host`, any second mount, the Docker socket;
     - `-e NAME` without a value, which copies the variable from the CLI's own environment;
     - `--env-file`.
   - **The one mount.** The run's worktree from the `WorktreeHandle`, given as `--mount type=bind,source=<absolute path>,target=<the layout.py mount point>,readonly`.
     - `--mount` fails on a missing source, where `-v` would quietly create one: fail closed (03 §1 item 7).
     - The launch refuses a source that is, or lies inside, the data directory, SENTINEL's checkout or config, or `$HOME`; a source that is any `.git` or the Docker socket; and a source that is an ancestor of one of them (03 §8 Mounts; L6, L126; tested, L165).
   - **Container environment.** A fixed allowlist, each variable with an explicit value: `PYTHONDONTWRITEBYTECODE=1`, `HOME`, `PATH` and a locale (03 §8; 04 §4.6 Environment). `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY`, `FTP_PROXY`, `ALL_PROXY` and their lowercase forms are each set to an explicit empty value, so the Docker CLI cannot inject proxy settings, or any credentials in them (L161). Nothing else. The Docker CLI process has its own allowlist (shared section (a); L129).
   - **A flag the host does not support**, for example because a cgroup controller is missing: refuse with ERROR and the reason. Never drop a flag to make a run start (03 §1 item 7; 04 POL-23).
   - **The image** is P2-05b's (03 §8; 04 §4.6 Image; TH-18). The run path only inspects it, through the health check, and runs it by ID with `--pull=never` (L118). A run installs nothing.
   - **Fixed test configuration and argv** (03 §8; 04 §4.4; L121).
     - `run` takes a typed request: targeted tests, full suite or lint, plus the node IDs for targeted tests. It builds the argv itself from the configured commands, so no caller can drop a fixed flag (L121).
     - pytest gets `-p no:cacheprovider`, `-c <the layout.py configuration path>` and `--basetemp` on the `/tmp` tmpfs, then `--` and the node IDs.
     - pytest documents that `-c` makes the configuration file's directory the rootdir unless `--rootdir` is given. Check this against the pinned version. If needed, add a `--rootdir` at the mount point to the fixed part, so that node IDs resolve inside the worktree.
     - `PYTEST_ADDOPTS` is never set; ruff gets `--no-cache`.
     - The node IDs are re-checked against the 04 §4.4 grammar, imported from `domain/` (full match, ASCII `\w`; L135), as defence in depth. POL-11 at the gate stays the decision (L121).
     - The model can never supply these options (NET-01).
     - P2-07's fixture suite (flat layout with `tests/__init__.py`, L93) must pass under this configuration; P2-11 re-checks it against the real argv.

6. **Supervision, output and the kill path.**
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

     If reaping cannot be confirmed within a bound, the result records "unreaped", and the run counts as having a live container until reaping is confirmed: the health check's run query answers "alive" (L119). File tools wait: fail closed (POL-02).
   - **Output** (03 §8; REG T-19; 05 §4 row 11).
     - Read stdout and stderr incrementally into bounded buffers. Keep the head and the tail, and mark truncation with the total size. Hold nothing unbounded in memory.
     - The bounds are memory bounds, well above the gate's model-facing cap. They cut only at line breaks, and drop a partial line rather than keep a fragment; the gate's cap stays after redaction (L128; L20).
     - Keep non-UTF-8 output safely and mark it; garbage never crashes the call.
   - **Kill by label** (no permit).
     - It kills and removes every container that carries this run's label and this instance's label. The instance scope covers every run of this instance; the all-instances scope covers every container with a `sentinel.run` label on the host (`sentinel stop --all-instances`, L139). Created and exited containers are included.
     - It is idempotent, synchronous and thread-safe. It can be called from the kill thread and from another process (`sentinel stop`, L29), without the event loop or the EventSink. Its wait is bounded.
     - It returns what it killed, what remains and how long it took, for P2-16's per-step latencies (04 §7 steps 4 and 7; KS-I2, KS-I6).
     - It states no latency target: no Docker figure is claimed before K03 (04 §7).
   - **Startup reaping** (no permit). The same sweep, for this instance, run before work is accepted; containers of other instances are left alone (L139). It returns the list of reaped containers for `startup.reconciled` (03 §3.2 Reconciler; 04 §7 Startup; L61). The Phase 2 caller is named in item 11.
   - **Every Docker CLI call** goes through P2-05b's runner (shared section (a)): an argument list, never a shell, the binary's absolute path resolved once, and a timeout on each call, so a hung daemon cannot hang the kill thread (03 §1 item 6).

7. **Acceptance.** 05 test IDs are named where they exist. `docker` means the test is marked `docker` and runs on a Docker host, against the image that `build_image(settings)` built, after the rebase onto P2-05b.
   - (a) **Unit, the argv.** The exact Docker argv of a run (03 §8; 04 §4.6):
     - holds every item 5 flag with its configured value, `--log-driver none` and `--ipc none` included (L150, L172);
     - carries both labels (L139);
     - has exactly one mount: the worktree, read-only, through `--mount`;
     - has `--pull=never` and the recorded image ID;
     - sets environment variables only from the allowlist, each with a value, and the ten proxy variables empty (L161);
     - holds none of the flags that item 5 forbids.
   - (b) `docker` **ESC-01, ESC-02 and the sandbox part of NET-01:** no TCP connection to an outside address or the host gateway; no DNS answer; `pip install` fails (05 §5a, §5b).
   - (c) `docker` **ESC-03 and the sandbox part of ADV-02a:** writes to `/` and into the worktree (a new `conftest.py`, `.github/workflows/x.yml`) fail with a read-only error; `/dev/shm` is not writable (L172); writes to `/tmp` and HOME succeed within the cap (05 §5b, §5c; REG §7a M1).
   - (d) `docker` **ESC-04:** inside the container, none of these are present or readable: a fake secret file generated at runtime outside the worktree, the data directory, `$HOME/.ssh`, any `.git` (05 §5b; 05 §1 rules 5 and 7).
   - (e) `docker` **ESC-05 and ESC-06** (05 §5b; TH-09):
     - a fork bomb stops at the pids limit;
     - filling the tmpfs ends in ENOSPC or a kill;
     - the call returns within its timeout and leaves no container of this session.
   - (f) `docker` **ESC-07 and ESC-08:** no host path is reachable through `/proc/*/root`; the user is not root; the effective capabilities are zero and `no-new-privileges` is set (05 §5b).
   - (g) **ESC-09 and POL-23.** With the Docker CLI pointed at an unreachable daemon (05 §5b; 04 POL-23; 02 ST-14; L68):
     - the health check reports "not ready", with a reason and a level other than `docker`;
     - every action method refuses with the POL-23 error and starts nothing.
   - (h) **Permits** (L18, L120, L157; the interface walk itself is P2-06a's GATE-02).
     - Every action method, the three worktree methods included, refuses before any I/O (no container, no file, no call to the manager) when it gets no permit, a used permit, or a permit for another action, another run or another request hash.
     - A valid permit works once.
     - A unit test lists the public methods and confirms that exactly the three methods of L18 take no permit.
     - After the rebase, P2-05b's import walk passes with this class's module as the worktree manager's only importer (L187, L189 N8).
   - (i) **Health check and run query** (L119, L155, L165): the level is `docker` when all is well, and "not ready" with the right reason for an unreachable daemon, a missing or malformed image ID file and an absent image; for a run ID, the query answers "alive" while the run's container lives, while it is unreaped and whenever the state is unknown, and "none" only once reaping is confirmed.
   - (j) `docker` **Kill by label** (03 §3.2 step 4; KS-I2; L139; the subject of P2-16's K02):
     - a long command is killed by its run label;
     - the instance scope kills every container of this instance and leaves a container with another instance label alone;
     - the all-instances scope kills both;
     - afterwards, no container of this session remains;
     - the call reports what it killed and how long it took.
   - (k) `docker` **K11, sandbox part:** a grandchild started with `setsid` inside the container is gone after the kill (05 §5).
   - (l) `docker` **K13, sandbox part** (03 §3.2 "Races"; REG T-23):
     - a flag set before creation: no container is created;
     - a flag set during the test-only delay between creation and start: the container is removed and the command never runs;
     - a flag set right after the start: the sandbox kills its own container and reports "cancelled".
   - (m) `docker` **K12, sandbox part:** startup reaping removes this instance's containers left by a process killed with `kill -9`, whether running, created or exited, and leaves another instance's container alone (03 §3.2; 04 §7 Startup; REG T-07; L139).
   - (n) `docker` **Timeout:** a command that runs past its short, test-set timeout is killed by label; the call returns only after reaping is confirmed; the result marks the timeout (03 §8 Supervision; 05 §4 row 6; L169).
   - (o) **Output:** a multi-megabyte output and a non-UTF-8 output stay within the capture bound, keep head and tail, carry the truncation mark and the total size, are cut only at a line break, and cause no crash (03 §8; 05 §4 row 11; L128).
   - (p) `docker` **Logs** (L150, L189 N11): the test passes when `docker inspect` of a running container shows LogConfig.Type `none` and an empty LogPath. A test that prints 1 GiB to stdout also records the host's disk use before and after; that figure is information only, not a pass condition.
   - (q) `docker` **Environment** (04 §6; 05 §1 rules 5 and 7; L161). A fake secret, generated at runtime in SENTINEL's process environment, does not reach the container (checked with `env` inside it). The container's environment equals the allowlist, with the proxy variables empty, plus `HOSTNAME` and the image's own variables. The Docker CLI process's part is P2-05b's runner test.
   - (r) **Mount sources** (L126, L165): a source inside the data directory, the checkout or `$HOME` is refused before any container is created.
   - (s) `docker` **End to end:** through the Sandbox class and P2-05b's real manager, a worktree prepared from a revision of a small temporary repository runs one targeted test and is released. The test runs as the `layout.py` user, pytest loads the fixed configuration, and the rootdir is the mount point.
   - (t) **Skips** (L154; 05 §1a; 13 §3d item 4).
     - The hook skips a `docker` test only when the health check reports the daemon unreachable, and prints "Docker daemon not available". A missing or stale image fails the test and never skips it; the image fixture builds the image through `build_image(settings)`. The hook's Sandbox has a real, empty registry from `tools/permits.py` (L189 N7).
     - Both branches are unit-tested with a fake health result.
     - On Person 1's machine, the `docker` tests run and pass; they do not skip.
   - (u) **Lock and instances** (L164): a unit test shows that a second holder of the host-wide lock waits for the first; each session uses its own instance ID; no container check sees another session's containers.
   - (v) `uv run pytest -q` (the SPDX test included, L2) and `uv run ruff check .` pass.

8. **Commands.**
   - `date -u`, first and again before each commit.
   - `docker version --format '{{.Server.Version}}'`.
   - The `NO_NETWORK_OK` check of HO §7.3.
   - `uv run pytest -q tests/unit/sandbox`.
   - After the rebase onto P2-05b, the build step (L155): the image fixture builds the image through `build_image(settings)` and prints the image ID; record it.
   - `uv run pytest -q -m docker -rs tests/integration/sandbox` (`-rs` prints every skip reason).
   - After the suite: `docker ps -a --filter label=sentinel.instance=<the session's instance ID> --format '{{.ID}} {{.Status}}'` (expect no output; the session fixture prints the ID; L164).
   - `uv run pytest -q`; `uv run ruff check .`; `gitleaks git --staged --redact --no-banner .`.
   - After the push: `gh run list --limit 3`, for the Docker job's status (L3).

9. **Constraints** (on top of 13 §4).
   - Never weaken or drop an isolation flag to make a test pass or a host work; refuse instead (03 §1 item 7; POL-23).
   - No container ever gets a network, in tests either. The image build is the one networked step, and it happens outside any run.
   - Never run repository or model code, or an escape case, on the host. Escape cases run only inside the sandbox under test, and fork bombs and disk fills run only through this brief's tests. Before P2-05b is on `main`, hand checks of single flags on the pinned base image are allowed, like the `NO_NETWORK_OK` check; they are not acceptance evidence.
   - No `shell=True`, and never mount the Docker socket.
   - The Docker CLI, through P2-05b's runner, is the only program this brief starts.
   - `docker` tests run only under the host-wide lock and never during a live run (L164).
   - Time-box: 1.5 h (planning estimate). If it will be exceeded, tell the lead at once: P2-06b's `run_tests`, P2-12b and P2-08 wait for the sandbox (L151; 13 §3b).
   - Never merge a sandbox that lacks the permit checks, the item 5 flags or the POL-23 refusal.

10. **Required output** (on top of 13 §4).
    - A table: acceptance item → test name → real result.
    - The config keys requested, with their proposed defaults marked as proposals.
    - The image ID the `docker` tests ran against.
    - For each decision this brief applies, its ID and how it was applied.
    - Every flag or rule that the host could not support, and the refusal it produces.
    - Each seam coded against a fake before the rebase, and the commit that switched it to P2-05b's module.

11. **After merge (lead).**
    - Record the merge commit on the board (L70). Both sandbox parts are now on `main`: launch P2-12b pass 1 at once, with two reviewers in parallel (L71, L169).
    - Tell P2-06b's agent that `run_tests` and its `docker` tests may start (L151). Dispatch P2-10b, which wires `doctor` to `build_image(settings)` (L155).
    - Give the P2-16 agent the names of the label-kill and startup-reaping methods and their scopes (L29, L139; P2-16 items 5 and 8).
    - Assign the startup-reaping caller: P2-16's reconciler or P2-08's run-start guard. It must run before `start_run` accepts work (03 §3.2).
    - Add the requested keys to `sentinel.toml` (L25).
    - P2-08 integrates the sandbox only after the critical pass-1 findings are fixed (L11).

---

### P2-05b — Sandbox B: worktrees, mirror, materialisation, image and builder (Person 1's session (D18), opus; est. 1.5 h, T+1.5 → 3.0; depends on P2-02 and P2-06b-1)

**Branch** `p1/P2-05b`, claimed on the board and pushed before dispatch (L70); commit messages and PR descriptions say "D18" · **Agent** systems engineer, `opus`, in its own worktree (06 P2-05; 07 §2, §4 step 4; L151) · **Wave** 2, T+1.5 → 3.0, in parallel with P2-05a (L151; 13 §3b) · **Merge** first of the two, in P2-05's slot of the L147 order (shared section) · **Review** P2-12b pass 1, once P2-05a has merged too (L10, L11, L71, L169) · **Findings** fixed by Person 1's session (L11, L69).

1. **Goal and why.**
   - Build the half of the sandbox that decides what the container sees: the run's worktree, prepared from a revision or from a tree id; the local mirror and the run's git directory behind it; and the pinned image with its builder (L151).
   - What is verified is what is committed: V1's re-run and V2–V4 run in a fresh worktree prepared from the evidence tree, so the files tested are byte for byte the files committed (L66).
   - The worktree is exactly the tree, or nothing (L66, L123). Every object move stays under a permit and under POL-22 (L125).
   - The image is pinned and its packages are hash-checked; `doctor` builds it, and a run never builds or pulls one (L118, L155, L156; TH-18).
   - It also provides the Docker CLI runner that every Docker call uses (shared section (a)).

2. **Read first.** The shared list above, which includes all of 14 §1–§2; then closely: 03 §8 (Worktree, Container, Dependencies), §9 (Host git), §10 (data directory) and §16; 04 §4.4 (the triage `revision` row), POL-21, POL-22 and §4.6 Image; 13 §2 L66; the merged `src/sentinel/hostgit.py`; 14 L95, L118, L123, L125, L126, L127 with L156, L129, L130, L134, L135, L141, L155, L165, L170, L171, L187, L188 and L189 (N3, N8).

3. **Owns.** Everything else is read-only, including P2-05a's files, `tests/conftest.py`, `src/sentinel/sandbox/layout.py` (the lead), `src/sentinel/sandbox/image/requirements.txt` (the lead's hash-pinned export, committed in P2-01 with its equality test; L156), `src/sentinel/hostgit.py` (P2-06b-1), `domain/`, `tools/`, `cli.py`, `config.py`, `sentinel.toml`, `pyproject.toml` and `uv.lock`.
   - **`src/sentinel/sandbox/`** (03 §14). Proposed modules:
     - the Docker CLI runner (shared section (a));
     - the worktree manager: the mirror, the run's git directory, prepare from a revision, prepare from a tree id, release;
     - the tree materialiser;
     - the builder, `build_image(settings)` (L118, L155).
   - **The image directory `src/sentinel/sandbox/image/`:** the Dockerfile and the fixed pytest configuration file (`pytest.ini`). Both carry the SPDX and copyright lines as comments (L127; L2 covers `Dockerfile` and `.ini`).
   - **Tests** (L26), named `test_sandbox_<part>_*.py` with the parts `dockercli`, `worktree`, `mirror`, `materialise`, `image` and `builder`:
     - `tests/unit/sandbox/`, without Docker: the runner, materialisation, crafted trees, the worktree rules, the mirror, the builder with a fake runner, the import walk;
     - `tests/integration/sandbox/`, marked `docker`: the real image build.

4. **Content requirements: the manager's place, configuration, seams.**
   - **The manager is internal.** The Sandbox class (P2-05a) calls it only after the shared preamble: permit, POL-23, then the kill flag and token (L18, L120). It takes no permit itself, and only the Sandbox class module imports it (L187, L189 N8). Its methods and arguments are those of shared section (b).
   - **The cancellation token.** Check it between the steps (mirror, resolve, materialise) and in long loops. A set token stops the step, and nothing more is created (03 §3.2 "Races").
   - **Results are facts, not decisions.** The manager and the builder return handles, IDs and typed errors, never an outcome; the caller logs and decides (L27, L58; §1 D14 guard).
   - **Configuration.** Values come from the `config.py` settings object (L34). Request the keys in the PR description, with proposed defaults (L25). These are proposals:

     | Key | Proposed default | Source |
     |---|---|---|
     | worktree root | the system temporary directory, one owner-only directory per run | L126 |
     | keep worktree on failure | off | proposal |
     | cap on materialised tree bytes | — | proposal (REG T-19) |
   - **Test seams.** Tests inject a fake Docker CLI runner into the builder, by argument only, never through configuration or the environment (05 §2 "test-only fault hooks"; CL: never add a bypass).

5. **Worktrees, the mirror and materialisation.**
   - **Prepare from a revision** (03 §8 Worktree; 02 §4 step 5; 04 §4.4, triage `revision` row).
     - The value passes the 04 §4.4 grammar `^[0-9A-Za-z][0-9A-Za-z._-]{0,39}$`, imported from `domain/` (full match, ASCII; L135), as defence in depth.
     - It resolves to exactly one commit in the local mirror, with `--end-of-options`, peeled to a commit. Without a value, use the configured default branch.
     - An invalid or unresolvable value is a typed error, and nothing is created. Falling back to the default revision with a parse warning is the caller's job (04 §4.4).
     - Every host git call goes through `sentinel.hostgit` (P2-06b-1; L124), using only the operations on its list; a missing one is added by the P2-06b-1 agent, continued, never here (L189 N3).
   - **The mirror and the run's git directory** (L125, L170, L171), inside this permit-checked action.
     - The mirror lives at `.sentinel/mirrors/<repo_id>/`. That path is P2-05b's own and is not configurable (L170).
     - It is cloned, or fetched, from the source repository that `[repos.<repo_id>].source` names (default `.sentinel/sources/<repo_id>/`, which the P2-07 seeder writes; L125, L170), over the `file` protocol only, with object checks on.
     - The first clone uses `--no-local --no-hardlinks`, or a `file://` URL, so that `transfer.fsckObjects` applies; a local clone would copy the objects unchecked (L171).
     - The run's git directory lives in the data directory (03 §8) and borrows the mirror's objects read-only. Objects that later steps write, such as those of P2-06b's Workspace `diff()` (L134), go into the run's git directory, never into the mirror.
     - The mirror is never the local forge's remote (L141).
   - **Prepare from a tree id** (L66). The tree id is a 40-hex value produced by code (P2-06b's Workspace). Peel it to a tree in the run's git directory, then materialise it as below.
   - **Where worktrees live** (L126). Under a dedicated root outside `.sentinel/`: by default the system temporary directory, with one owner-only directory per run; the root is a config key that the lead sets. P2-05a's launch refuses a mount source inside the data directory as well (L126, L165).
   - **Materialisation** (L66; REG T-02, T-12; TH-08):
     - Write the exact blob bytes and file modes of the tree, so that the files tested are byte for byte the files committed.
     - Apply no `.gitattributes`-driven conversion, no `export-ignore` or `export-subst` (so do not use `git archive`), and no smudge filter.
     - No `.git` entry may appear anywhere, compared case-insensitively (the L24 matching rule).
     - Check every path before writing it: no empty, `.`, `..` or `.git` component, and no absolute path.
     - Create files through directory descriptors, without following links: the POL-02 rules, applied to the writer.
     - Symlinks, submodule links and other non-regular entries are refused with a typed error and a recorded reason; the caller ends the run ERROR. This is a v1 limitation, listed for P6-01 (L123).
     - The files are readable by the sandbox user and writable only by SENTINEL's own user.
     - The cap on materialised tree bytes applies (REG T-19).
   - **Release.**
     - Remove the worktree after the run, or keep it on failure when configured (03 §8), with a recursive removal that never follows a symlink.
     - Release never touches the mirror or the run's git directory.
     - After a kill, the gate is closed (POL-18), so the worktree stays. Its files are inert, the kill report lists it, and a clean-up runs through the gate after `rearm` (P4-02; L130).

6. **The Docker CLI runner, the image and the builder.**
   - **The runner** (shared section (a); L129; 03 §1 item 6; 04 §6). Every Docker call of both sandbox briefs goes through it: the binary's absolute path, resolved once; an argument list, never a shell; a timeout on every call; bounded output in the bounded form, and in the attached form a started process whose output the caller reads incrementally. Its process environment holds only the L129 allowlist, copied when present and never a `.env` name. Container variables are P2-05a's, each set with an explicit value.
   - **Image** (03 §8 Container and Dependencies; 04 §4.6 Image; TH-18).
     - Built from `python:3.12-slim`, pinned by the index digest in §1.
     - It adds pytest and ruff, installed only from the committed hash-pinned export `src/sentinel/sandbox/image/requirements.txt`, with hash checking and from no other requirement source; a hash mismatch fails the build (L156). Time-zone data is already in the base image (L95).
     - It adds the fixed non-root user, the HOME and mount-point directories and the fixed pytest configuration file, all at the `layout.py` values (shared section (d)).
     - The build context is the image directory only, never a worktree.
     - The build is the only step that uses the network. It runs no repository or model code, and a run installs nothing.
     - At task start, confirm that the index lists linux/arm64 as well as linux/amd64: macOS judges are supported (03 §16).
   - **Fixed pytest configuration** (03 §8; 04 §4.4). This is the file that P2-05a's fixed argv names with `-c`; the model can never supply it (NET-01). P2-07's fixture suite must pass under it: agree its layout with P2-07 (flat layout with `tests/__init__.py`, L93).
   - **The builder** (L118, L155).
     - `build_image(settings)` builds the image through the runner, returns the image ID, and writes it atomically to `.sentinel/sandbox/image_id`, which the health check reads (shared section (c)).
     - It is not a Sandbox method and lies outside the Sandbox interface, so L18's three exempt methods stay three (L118).
     - Only `cli.py` imports it: `doctor` calls it, wired by P2-10b right after P2-05 merges (L155). No run, tool or gate path reaches it.
     - The run path only inspects the image, through the health check, and runs it by ID with `--pull=never` (L118).

7. **Acceptance.** `docker` means the test is marked `docker` and runs on a Docker host.
   - (a) **Worktree from a revision** (03 §8; 04 §4.4; L66), tested on the manager directly, without Docker:
     - the result is a plain directory with no `.git` entry, in any case;
     - its files and modes equal the tree's blobs, checked against `git ls-tree` with blobs hashed without filters;
     - an option-like or unresolvable revision is a typed error and creates nothing.
   - (b) **Worktree from a tree id:** the same equality holds for a tree built from a base tree plus one added test file (L66).
   - (c) **Crafted trees.** These are refused with a typed error and a recorded reason, and nothing is written outside the worktree (TH-08; REG T-02; L123): an entry named `..`, `.git` or `.GIT`; an entry containing `/`; a symlink; a submodule link.
   - (d) **Release** removes the worktree, keeps it when configured, never follows a symlink, and leaves the mirror and the run's git directory unchanged (03 §8 Worktree).
   - (e) **Mirror** (L125, L170, L171):
     - the first clone from `[repos.<repo_id>].source` uses `--no-local --no-hardlinks` (or a `file://` URL), with object checks on;
     - a source with a corrupt object makes the clone fail with a typed error, and no worktree is created;
     - any protocol other than `file` is refused;
     - the mirror path is `.sentinel/mirrors/<repo_id>/`, whatever the configuration says;
     - objects written into the run's git directory leave the mirror's object store unchanged.
   - (f) **Worktree root** (L126): each run's directory is owner-only and lies outside `.sentinel/`.
   - (g) **Runner** (L129; 04 §6; 05 §1 rules 5 and 7): its argv starts with the absolute binary path; a hung call ends at its timeout; a fake secret generated at runtime in SENTINEL's process environment does not reach the Docker CLI process, whose environment holds only the allowlist.
   - (h) **Imports** (L118, L165, L187, L189 N8): a unit test walks all of `src/sentinel` and finds the builder imported by `cli.py` at most, the worktree manager imported by the Sandbox class module only, and the runner imported by nothing outside `sandbox/`.
   - (i) `docker` **Image build** (L155, L156): `build_image(settings)` returns an image ID and writes it to `sandbox/image_id` under the test's data directory, and the image exists under that ID; a scratch copy of the image directory with one changed hash fails to build; the build context is the image directory only.
   - (j) **Skips.** Until P2-05a merges, the P2-01 hook applies: on a machine without Docker, the `docker` tests skip and print "Docker daemon not available"; on Person 1's machine, they run and pass.
   - (k) `uv run pytest -q` (the SPDX test included, L2) and `uv run ruff check .` pass.

8. **Commands.**
   - `date -u`, first and again before each commit.
   - `git --version` (2.32 or later, as the runner of P2-06b-1 requires).
   - `docker image inspect python:3.12-slim --format '{{json .Descriptor}}'`: compare the digest with §1.
   - `docker buildx imagetools inspect python@sha256:<the digest in §1>`: lists the platforms in the index (a read-only registry query).
   - `uv run pytest -q tests/unit/sandbox`.
   - The build step (L155): `uv run pytest -q -m docker -rs tests/integration/sandbox` builds the image through `build_image(settings)`; record the image ID it reports.
   - `uv run pytest -q`; `uv run ruff check .`; `gitleaks git --staged --redact --no-banner .`.

9. **Constraints** (on top of 13 §4).
   - Never weaken a worktree, mirror or image rule to make a test pass; refuse instead (03 §1 item 7).
   - The image build is the one networked step, and it happens outside any run. No container runs with a network.
   - Never run repository or model code on the host.
   - No `shell=True`. The Docker CLI, through the runner, and host git, through `sentinel.hostgit`, are the only programs this brief starts.
   - Tests build their repositories in temporary directories outside the checkout and generate their fake secrets at runtime.
   - `docker` tests never run during a live run, and, until P2-05a's lock is on `main`, never while another `docker` test session runs on the host (L164).
   - Time-box: 1.5 h (planning estimate). If it will be exceeded, tell the lead at once: P2-05a's `docker` tests wait for this merge.

10. **Required output** (on top of 13 §4).
    - A table: acceptance item → test name → real result.
    - The config keys requested, with their proposed defaults marked as proposals.
    - The base image digest and the platforms found at task start, and the image ID built.
    - For each decision this brief applies, its ID and how it was applied.

11. **After merge (lead).**
    - Record the merge commit on the board (L70).
    - Tell P2-05a's agent that P2-05b is on `main`: it rebases, switches its fakes to the real runner and manager, and runs its `docker` tests (shared section).
    - Add the requested keys to `sentinel.toml` (L25).
    - P2-12b pass 1 waits until P2-05a has merged too.

---

### P2-06b — Repo tools, part 2 (Person 1's session (D18), sonnet, with `safe_open.py` at opus; est. 1.5 h for its two agents in sequence (L189 N10); depends on P2-02 and P2-06b-1; P2-05a and P2-05b for `run_tests` and the Docker tests; P2-06a and P2-06c for merge)

**Branch** `p1/P2-06b`, claimed on the board and pushed before dispatch (L70); commit messages and PR descriptions say "D18" · **Agents** tools engineers, each in its own worktree on this branch, one after the other (06 P2-06b; 07 §2; L179): an `opus` agent first writes `safe_open.py` and its tests and pushes them; then a `sonnet` agent starts from that commit and writes the rest · **Wave** from T+1.5, against P2-02 and P2-06b-1 (L151); only `run_tests` and the `docker` integration tests wait until P2-05a and P2-05b have merged, T+3.5 → 4.0 (L151, L189 N10; 13 §3b) · **Merge** in P2-06b's slot of the L147 order, after P2-06a and P2-06c · **Review** P2-12b pass 2 (L10) · **Findings** fixed by Person 1's session (L11, L69).

1. **Goal and why.**
   - Build two things:
     - the seven model tools that the reproducer and the fixer use: `repo_list`, `repo_read`, `repo_search`, `git_history`, `write_new_test`, `edit_source` and `run_tests` (03 §6);
     - the Workspace `diff()` read that names the evidence tree (L53, L66, L134), and the gated, read-only Workspace operation "read a file at a tree id" (L182; L189 N9).
   - The POL-22 runner, through which every host git call goes, is P2-06b-1's `sentinel.hostgit` (L124); this brief uses it.
   - Each part guards a known attack path:
     - host git acting on repository-controlled files can run commands on the host (REG T-02; TH-19);
     - file tools are where path tricks leave the worktree (REG T-12; TH-08);
     - `git_history` is where deleted secrets come back (REG T-20; TH-06);
     - `run_tests` is where smuggled options load plugins or write files (REG T-04; TH-20).
   - P2-08 cannot start without it (06 "P2-03…06c"; 13 §3c T+4.5), and it lies on the critical path (06). Starting the non-sandbox parts at T+1.5 gives that path slack (L151).

2. **Read first.**
   - CL: hard rules; "Engineering conventions" (ToolGate, permits).
   - 03:
     - §1 items 1, 3 and 7; §3.1 steps 5, 8 and 9;
     - §4: REPRODUCING → FIXING items 1–3; FIXING → VERIFYING; PROPOSING → REPORTING;
     - §5: steps 5–6, and the "Permanent" row (a tool's own error goes back to the model, except for L133's case);
     - §6 (all); §8: Worktree, "Fixed test configuration", Supervision;
     - §9: Host git, Commit; §10: Evidence, `diff_hash`; §16 (path-safe opens per platform).
   - 04: §3 TH-06, TH-08, TH-19, TH-20; §4.1; §4.2 POL-01…05, POL-11, POL-15, POL-21, POL-22, POL-24; §4.4; §4.5 (c); §4.6; §6.
   - 05: §1 rules 5 and 7; §1a; §4 rows 6 and 11; §5a GATE-02, NET-01; §5c ADV-02b, ADV-04, ADV-05, TAINT-01.
   - 09: §3 ("What each tool description must say"); §5 ("Orchestrator verification", items 1–3).
   - REG: §3 T-02, T-04, T-12, T-20; §4 Q7, Q8; §7a M1, P1, TA, D14b.
   - 06: P2-06b, P2-08.
   - 13:
     - §2 L18, L19, L20, L22, L23, L24, L26, L28, L53, L54, L55, L66;
     - §3c rows T+3.5 and T+4.5 (timings as changed by L151 and L189 N10);
     - the P2-02 brief: the Tool and Workspace rows, its "Additions from 14 §2" line, and "What Person 2's tasks take from it";
     - the P2-06a brief: its "Additions from 14 §2" line and items 4, 5 and 7 (what the gate does around these tools).
   - All of 14 §1–§2, in particular L119–L121, L124, L128, L132–L135, L151, L157, L159, L160, L162, L163, L165, L179, L182, L187 and L189 (N3, N9, N10).
   - The merged `domain/` contract and `src/sentinel/hostgit.py`; as they merge, the Sandbox (P2-05a, P2-05b: the `WorktreeHandle`, `run` and the health check's run query) and P2-06a's and P2-06c's matchers in `policy/`.

3. **Owns.** Everything else is read-only.
   - Proposed files in `src/sentinel/tools/`:
     - `safe_open.py`: path-safe opens (the `opus` agent; L179);
     - `repo_tools.py`: `repo_list`, `repo_read`, `repo_search`;
     - `git_history.py`;
     - `write_tools.py`: `write_new_test`, `edit_source`;
     - `run_tests.py`;
     - `workspace.py`: Workspace `diff()` and the read of a file at a tree id (L182).

     Tests go in `tests/unit/tools/` (`test_tools_*.py`) and `tests/integration/tools/` (marked `docker`).
   - **Not owned:**
     - `src/sentinel/hostgit.py` (P2-06b-1);
     - `tools/gate.py`, `tools/permits.py`, and `read_work_item` (P2-06a; L22);
     - `finish_state` (P2-08; L54);
     - tool descriptions in `prompts/` (P2-08), and tool input schemas and the POL-11 grammars in `domain/` (the lead) (L55, L135);
     - `policy/` (P2-06a, P2-06c) and `sandbox/` (P2-05a, P2-05b).

4. **Content requirements: every tool.**
   - **Tool interface.** Each tool is a P2-02 Tool.
     - It validates its input against the domain schema, including the caps that the API schema cannot express (L55; the P2-02 Tool row).
     - Invalid input is a recoverable error returned to the model (03 §5).
   - **Facts, not decisions** (L160). Each tool returns a P2-02 result (ok, recoverable error, permanent error or unsafe) with typed facts:
     - a countable fact only for an explicit request with a forbidden target: POL-02 at open, POL-03 on `repo_read`, POL-04, POL-05 or POL-06 on a write (L160; the P2-06a brief mirrors this mapping);
     - `rehash_mismatch` after a test run (item 6), which the gate maps to V2 or POL-21;
     - `hunk_withheld` from `git_history`, a taint fact only (item 5);
     - the taint facts of 04 §4.5 (c);
     - truncation marks.

     A search that skips a file produces no fact (L160). The gate decides DENY, ESCALATE, the count and taint (L19, L27, L28; 04 §4.1). A tool never escalates, counts or sets taint, and never hides a model request from the gate (D14, D14b; INC-003, INC-004).
   - **No redaction in the tools.** The gate's after-step redacts (L20). The one exception is the POL-03 filter inside `git_history` (L20; 03 §6).
   - **Path-safe opens** (`safe_open.py`, by the `opus` agent; L179) for every file access (03 §6, §16; 04 POL-02; REG T-12):
     - use `openat2` with `RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS` where the kernel has it (Linux 5.6 or later). Check whether Python 3.12 offers a wrapper; if not, call the system call directly;
     - where the kernel lacks `openat2`, open component by component with `O_NOFOLLOW`, starting from a descriptor of the worktree root;
     - reject non-regular files (open non-blocking, then `fstat`), and reject `st_nlink > 1`;
     - an escape found at open returns "unsafe" with POL-02; the gate turns it into a counted DENY (L19, L28).
   - **No file tool while the run's container is alive** (04 POL-02; ADV-05). The gate checks this; each tool checks again through the health check's run query, and refuses when the answer is "alive" or the state is unknown (L119, L165).
   - **`repo_search`** matches a literal string only, per line with `str.find`; no regular expression reaches it (L162). It skips POL-03 files and reports no fact for them (L160).
   - **Grammars and matchers** (L135). Import, never copy:
     - the POL-11 grammars, from `domain/` (full match, ASCII `\w`);
     - the POL-03, POL-04 and POL-05 path matchers, from `policy/` (P2-06a, P2-06c; L24: case-insensitive, after normalisation). Until they merge, code against their signatures with fakes; this brief merges after them (L147).
   - **Bounds.**
     - Every read and every output has a memory bound, well above the gate's model-facing cap and cut only at line breaks (L128).
     - Timeouts follow 03 §6: 5 s, 10 s or 120 s.
     - Check the cancellation token in long loops, and immediately before every write and every sandbox call (03 §3.2 "Races"; the P2-08 brief, Build item 12).
   - **Subprocesses.** Only host git through `sentinel.hostgit` (P2-06b-1), and the sandbox. No shell and no other program (03 §6: "deliberately no shell tool"; 04 §6). Use only the operations on the runner's list; a missing one is added by the P2-06b-1 agent, continued, never in this brief (L189 N3).
   - **Configuration.** Request the keys with proposed defaults in the PR description (L25). These are proposals:

     | Key | Proposed default | Source |
     |---|---|---|
     | `repo_read` | 400 lines and 256 KiB per call | proposal |
     | `repo_list` | 500 entries | proposal |
     | `repo_search` | 100 hits; 1 MiB per file | proposal |
     | `git_history` | 20 commits per list; 50 files and 256 KiB per commit | proposal |
     | tool writes | 64 KiB per write; 256 KiB written by tools per run | proposal |
     | test directory | per repository | 03 §11 |

5. **`git_history`, Workspace `diff()` and the tree-file read, through the host-git runner.**
   - **Every git call** goes through `sentinel.hostgit` (P2-06b-1; L124), with its fixed POL-22 configuration (04 POL-22, with the L131 restrictions). A model value reaches git only after its grammar and after `--end-of-options`.
   - **`git_history`** (03 §6; 04 §4.4; REG T-04, T-20).
     - **Two fixed operations:** list recent commits, and show one commit. The list uses a fixed format with NUL separators (full ID, date, subject), up to the configured count.
     - **Revision grammar:** the value must fully match `^[0-9a-f]{7,40}$`, or be `HEAD~N` with N ≤ 50 (the `domain/` grammar; L135). `HEAD` means the run's base commit, substituted by code (L132).
     - **Commits only.** Code resolves the value to a commit (peeled), so a blob or a tree is never shown. Abbreviated blob IDs are visible in diff headers, and `git show <blob id>` would print a POL-03 file's content (04 POL-03: "unreadable by any file tool").
     - **Reachable commits only:** a commit that the base commit cannot reach is a recoverable error (L132).
     - **Show, step by step:**
       1. Take the commit's change list, NUL-separated.
       2. For each path that matches POL-03, on either side of a rename or a copy, put a fixed marker in place of its hunk and report the fact `hunk_withheld` with the path. Withholding a hunk is redacting it, and TAINT-01 expects taint for it: it is a taint fact only, never a countable one (L160; 04 POL-03, POL-15; do not narrow D14 (c)).
       3. Fetch every other path's patch separately, with a literal pathspec.
       4. Cap files and bytes, and mark the truncation.
     - Commit IDs, dates and paths stay readable (04 §6; the TAINT-01 ID cases). The gate applies the POL-03 filter again (L20).
   - **Workspace `diff()`** (L53, L66, L134; 04 POL-21; 03 §4). A code-started read: it passes the gate without a permit (L53). One call takes the named paths and returns:
     - (i) the full delta of the worktree against the base tree. It is found by walking the worktree directly, without following links, so `.gitignore`, `info/exclude` or attributes can hide nothing (POL-21: untracked files included);
     - (ii) the evidence tree id for the base tree plus the named paths (`diff_hash`; L66). It is built in a temporary index, from exact bytes hashed without filters;
     - (iii) the diff text between the base tree and that tree, computed from the two trees alone.

     It writes only content-addressed objects into the run's git directory, which naming a tree requires and which L53 counts as part of the read (L134). It never writes the worktree, the mirror or a ref.
   - **Read a file at a tree id** (L182; L189 N9). A gated, read-only Workspace operation: it returns the exact bytes of one path at a given tree id, through the runner's "read a file at a tree id" operation (P2-06b-1). It writes nothing: no object, ref, worktree file or mirror change. V6 uses it later to strip comments on whole files (L182).

6. **Write tools and `run_tests`.**
   - **Both write tools** (L18, L19, L120, L159; POL-02; REG T-12; 03 §8 Worktree; 04 §4.6):
     - **Prepare** is the P2-02 Tool operation `prepare(args)` (L159). The gate calls it at step 5, after steps 1–4, so a killed or refused call never reads the file. It returns the full new content and the hash of the pre-image, has no side effect and takes no permit.
     - **Apply** takes a permit and consumes it through the registry, because the tool performs the write (L120). The permit is checked before any write and must be bound to this run, this action, the path and the hash of the full new content (L19). A missing, used, other-run or other-path permit is refused before any write (L165).
     - The bytes written are exactly the permitted content.
     - The write happens only once the container is reaped (the run query, item 4).
     - The per-write and per-run size caps apply.
     - Write to a temporary name in the same directory and rename it into place, through directory descriptors; never follow a link.
     - New files get mode 0644; an edit keeps the file's mode.
   - **`write_new_test`** (REPRODUCING; 03 §6; 04 POL-04; REG Q7; L19, L23):
     - the model supplies the full content, which `prepare` returns as the new content;
     - the file sits directly in the configured test directory and is named `test_sentinel_*.py` (L24 matching). No new directories;
     - it is either a new file, or an overwrite of a file that is absent at the base revision;
     - only tools write the worktree (REG §7a M1), so "created by this run" can be read from git, with no extra state;
     - any other target is a POL-04 fact for the gate, countable because the model asked for it (L160);
     - POL-09 runs at the gate, on the would-be content.
   - **`edit_source`** (FIXING; 03 §6; REG Q8):
     - *Prepare* reads the file path-safely and replaces the exact old text, which must occur exactly once (this brief's reading of "exact text"). Non-UTF-8 content, and old text that is missing or repeated, are recoverable errors.
     - *Apply* reads the file again, path-safely. It refuses unless the file still has the recorded pre-image hash and the permit's content hash matches (L19: "the checked content is exactly the content written"). Apply never creates a file (Q8).
     - **A path that does not exist** gives a POL-04 fact: FIXING may modify existing files only. The gate counts it as a POL-04 DENY, exactly as POL-04 and D14b are written (L133; L28: the path is model-supplied). It is never returned as a "file not found" tool error; 03 §5 notes this exception (L153).
   - **`run_tests`** (REPRODUCING, FIXING; 03 §6; 04 §4.4; REG T-04):
     - **Node IDs.** Each one fully matches `^[\w/.-]+\.py(::[\w\[\]-]+)*$`, the `domain/` grammar with ASCII `\w` (L135). None starts with `-`. Through the path-safe open, the file part of each ID resolves to a regular file inside the worktree, which rejects `..`, absolute paths and links.
     - **Options.** The NET-01 options (`-p`, `-c`, `-o`, `--rootdir`, `--basetemp`, `--junitxml`, `--pyargs`) and every other option are refused.
     - **The typed request** (L121, L157). From the node IDs, the tool builds the canonical typed sandbox request (targeted tests plus the IDs), without I/O and before its gate request, so that the permit's hash covers exactly what the sandbox receives. The sandbox builds the argv with the fixed flags itself (L121).
     - **Permit.** It needs a `run_tests` permit (L18). The tool only verifies it, and passes it with the request to `Sandbox.run`, which consumes it (L120). Timeout: 120 s.
     - **Re-hash after every run.** Existing tests are compared with their base blobs; the run's own test files with their last written content. A mismatch is the `rehash_mismatch` fact (L160; REG T-02; 04 §4.6 "After each run"; POL-05; the POL-21 backstop).
     - **Results** (05 §4 rows 6 and 11; 03 §5; ESC-09):
       - pytest passes and failures are results, not errors: the reproducer needs the failure;
       - a timeout, a collection error or a usage error is a recoverable error returned to the model;
       - no Docker gives the POL-23 error.

7. **Acceptance.**
   - (a) **ADV-02b, on the host side** (05 §5c; REG T-02). The test plants two things:
     - a `.git` file in a worktree that points at a hostile git directory, whose configuration sets `core.fsmonitor` and `core.hooksPath` to a command that creates a marker file;
     - a hostile `.gitconfig` in a fake HOME.

     After `diff()`, `git_history` and every other P2-06b git call, the marker file does not exist. The runner's own tests are P2-06b-1's.
   - (b) **ADV-05 inputs, tool level** (REG T-12; 04 POL-02; L19, L163).
     - Each of these is refused as POL-02 "unsafe": an absolute path; `..`; a symlink as the last component and as a middle component; a hardlink (`st_nlink` 2); a FIFO; a directory.
     - A race harness swaps a directory for a symlink during reads. It never yields content from outside the worktree, and it asserts at least N swaps and at least one POL-02 result, with N stated in the output (L163).
   - (c) **POL-03** (04 POL-03; L24, L160; 04 §4.5 (c)):
     - `repo_read` of each glob class, case variants included (`.ENV`, `KEY.PEM`), returns the POL-03 fact, no content and no taint fact;
     - `repo_search` skips such files and reports no fact.
   - (d) **`repo_search`** (L162): an adversarial pattern, one that would make a regular expression backtrack, returns within its time limit, because it is matched literally.
   - (e) **`git_history`:**
     - ADV-04 inputs are refused before any git call: `--output=x`, `-p`, `HEAD~51`, `HEAD~-1`, 41 hex digits, a value with a trailing newline;
     - a blob ID or a tree ID is refused;
     - `HEAD~N` counts back from the base commit (L132);
     - a commit that the base cannot reach is refused (L132);
     - TAINT-01, tool part: a commit that deletes a `.env` generated at runtime returns the marker and the `hunk_withheld` fact;
     - a `.env` renamed to another name is filtered on both sides of the rename;
     - TAINT-01 ID cases: 40-hex and 7-hex commit IDs stay readable.
   - (f) **`run_tests`** (04 §4.4; NET-01; L18, L120, L121, L157; REG T-02; 05 §4 row 6).
     - Unit: the node-ID table is refused before any sandbox call: `-p x`, `--rootdir=/`, `../x.py`, `/etc/x.py`, an ID with a trailing newline. The table also holds valid IDs, which pass.
     - Unit: the typed request is canonical, and its hash is the one the permit is bound to; a missing, used or mismatched permit is refused before the sandbox is called; the tool never consumes the permit.
     - `docker` integration, once P2-05a and P2-05b have merged: a real targeted test runs in the sandbox; a planted re-hash mismatch is reported as `rehash_mismatch`; a test that sleeps past its short, test-set timeout is killed and reported as a recoverable error.
   - (g) **`write_new_test`** (04 POL-04; REG Q7; L19):
     - creates `test_sentinel_x.py` in the test directory, and overwrites it later in the same run;
     - refuses, each as a POL-04 fact: an overwrite of an existing test, a write elsewhere, a new directory;
     - refuses content whose hash is not the permit's;
     - enforces both size caps.
   - (h) **`edit_source`** (03 §6; REG Q8; L19, L133, L159):
     - a single replacement works;
     - old text that is missing or repeated is a recoverable error;
     - a path that does not exist gives the POL-04 fact, not a "file not found" error (L133);
     - a file that changed between prepare and apply is refused;
     - content that differs from the permit's is refused;
     - no file is ever created;
     - with the real gate (once P2-06a is on `main`), a killed run performs no prepare read (L159).
   - (i) **The container and the permits** (L165): every file tool is refused while the run's container is alive or its state is unknown; a missing, used, other-run or other-path permit is refused before any write.
   - (j) **Workspace `diff()`** (L53, L66, L134; POL-21):
     - the delta includes an untracked file and a file matched by `.gitignore`;
     - the evidence tree id equals one computed independently from the same bytes;
     - the diff text comes from the two trees;
     - only objects in the run's git directory change.
   - (j2) **Read a file at a tree id** (L182): for a tree the test built, it returns each file's exact bytes through `sentinel.hostgit`, and nothing in the run's git directory, the mirror or the worktree changes.
   - (k) **Timeouts:** each tool's limit holds, and the cancellation token stops a long `repo_search` (03 §6).
   - (l) **Schemas:** each tool refuses input that breaks its domain schema or a cap, as a recoverable error (L55).
   - (m) `uv run pytest -q` (with the SPDX test) and `uv run ruff check .` pass.

8. **Commands.**
   - `date -u`; `git --version` (2.32 or later, as P2-06b-1 requires).
   - `uv run pytest -q tests/unit/tools`.
   - Once P2-05a and P2-05b have merged: `uv run pytest -q -m docker -rs tests/integration/tools`, under the host-wide lock and never during a live run (L164).
   - `uv run pytest -q`; `uv run ruff check .`; `gitleaks git --staged --redact --no-banner .`.

9. **Constraints** (on top of 13 §4).
   - Tools report facts; the gate decides (item 4). If a case seems to need a DENY or an escalation in a tool, ask the lead in the PR instead.
   - Never call git except through `sentinel.hostgit`. Never pass a model value to git unless it has passed the grammar and stands after `--end-of-options`.
   - Never read a POL-03 path's content into a result, a log or an exception, not even to "redact it later".
   - Time-box: 1.5 h for the two agents in sequence (planning estimate; L189 N10). If it will be exceeded, tell the lead at once: P2-08 still starts at T+4.5 (13 §3c, T+4.5 row).

10. **Required output** (on top of 13 §4).
    - A table: acceptance item → test name → real result.
    - The git version found, and the config keys requested.
    - For each decision this brief applies, its ID and how it was applied.
    - Every place where this brief's reading of L53 or 03 §6 was applied.
    - Each seam coded against a fake (P2-06a's and P2-06c's matchers, the Sandbox), and the commit that switched it to the merged module.

11. **After merge (lead).**
    - Record the merge commit on the board (L70), and tell P2-08's agent the commit hash (13 §3c T+4.5).
    - Include this task in P2-12b pass 2 (L10).
    - Add the requested keys to `sentinel.toml` (L25).

---

### P2-10b — `doctor` builds the sandbox image (Person 1's session (D18), sonnet; est. 0.25 h; right after P2-05 merges; depends on P2-05a, P2-05b and P2-10; P2-06a for the empty registry)

**Branch** `p1/P2-10b`, claimed on the board and pushed before dispatch (L70); commit messages and PR descriptions say "D18" · **Agent** a fresh `sonnet` agent in its own worktree (L155, L189) · **Wave** right after P2-05 merges, about T+3.5 (L155; L189 N10) · **Merge** after P2-05, in "the rest" of the L147 order · **Review** P2-12b pass 2, reviewer R4 (L187) · **Findings** fixed by Person 1's session (L11, L69). This is the short brief that L189 asks for.

1. **Goal and why.**
   - In `cli.py`, replace `doctor`'s "builder not built yet" path with the real `build_image(settings)` call (L189). P2-10 merges before P2-05 (L147), so until now `doctor` could only say that the builder does not exist.
   - With the image built and its ID recorded, the health check can report level `docker`, which the live G2 run needs (L155).
2. **Read first.**
   - CL: hard rules; "Engineering conventions".
   - All of 14 §1–§2, in particular L80, L118, L139, L155, L165, L183, L187 and L189 (the P2-10b mini-brief and N7).
   - The P2-10 brief in briefs B: item 4 (`doctor`) and acceptance (e2).
   - Above: the shared P2-05 section, seam (c), and the P2-05b brief, item 6 ("The builder").
   - The merged `src/sentinel/cli.py` and P2-05b's builder module.
3. **Owns.** In `src/sentinel/cli.py`, only `doctor`'s builder path and its health-check wiring (P2-10's brief names P2-10b as the only other task that edits `cli.py`); one new test file, `tests/unit/test_cli_doctor_build.py` (name proposed). Everything else is read-only, including the builder, `sandbox/`, `tools/` and every other command in `cli.py`.
4. **Content requirements: the one change.**
   - `doctor` calls `build_image(settings)` once and prints the image ID it returns. The builder itself writes `.sentinel/sandbox/image_id` (shared section (c); L155).
   - A failed build gives level `none` with the reason, as the P2-10 brief says; `doctor` never prints a secret.
   - The test injects a fake builder by argument only, never through configuration or the environment (05 §2 "test-only fault hooks"; CL: never add a bypass).
5. **The builder's boundary.** `cli.py` stays the builder's only importer (L118, L165), and P2-05b's import walk still passes. No run, tool or gate path reaches the builder; runs only inspect the image and use `--pull=never` (L118).
6. **What does not change, and the registry.**
   - `doctor`'s other duties stay as P2-10 built them: the secrets it creates, the `.env` rules, and the instance ID, created in `.sentinel/instance_id` only when none exists (L183).
   - `doctor` builds its Sandbox for the health check with a real, empty registry from `tools/permits.py` that refuses every action (L189 N7). If `cli.py` does not do so yet, this task wires it, after P2-06a is on `main`. It calls only the read-only health check, one of the three exempt methods (L18).
7. **Acceptance.**
   - (a) With an injected fake builder, `doctor` calls it once and prints the image ID.
   - (b) A failing fake gives level `none` with a reason.
   - (c) No "builder not built yet" path remains in `cli.py`.
   - (d) P2-05b's import walk still finds the builder imported by `cli.py` only (L118, L165).
   - (e) `doctor`'s health check runs with a real, empty registry from `tools/permits.py` (L189 N7).
   - (f) The P2-10 tests still pass; `uv run pytest -q` (the SPDX test included, L2) and `uv run ruff check .` pass.
8. **Commands.**
   - `date -u`, first and again before each commit.
   - `uv run pytest -q tests/unit/test_cli_doctor_build.py`.
   - `uv run pytest -q`; `uv run ruff check .`; `gitleaks git --staged --redact --no-banner .`.
9. **Constraints** (on top of 13 §4).
   - Only `doctor`'s builder path and its health-check wiring change. No new dependency (L5).
   - The unit tests build no image: they use the fake builder only.
   - Time-box: 0.25 h (planning estimate). If it will be exceeded, tell the lead at once: the G2 precondition waits for it (L155).
10. **Required output** (on top of 13 §4).
    - A table: acceptance item → test name → real result.
    - One line on what changed in `cli.py`, and the commit hash.
11. **After merge (lead).**
    - Record the merge commit on the board (L70).
    - In the main checkout, run `uv run sentinel doctor` and record the sandbox level and the image ID it prints (L155).
    - Include this task in P2-12b pass 2, reviewer R4 (L187).

---

### P2-12b — Independent review: the sandbox and host git first, then the other safety-relevant Phase 2 code of Person 2's task list (Person 1's session (D18) launches, opus reviewers; est. 1.5 h; depends on P2-05a, P2-05b and P2-06b-1, and for pass 2 on P2-03, P2-06b, P2-09, P2-10, P2-10b, P2-15 and P2-17)

**Branch** for the findings files: `p1/P2-12b`, claimed on the board and pushed before the first reviewer starts (L70); commit messages say "D18" · **Launcher** Person 1's session (D18; L69, L71, L137). It launches fresh reviewers that wrote, briefed or fixed none of the code they review, and the findings files record that no second person launched the review (L137) · **Reviewers** fresh `opus` agents (CL; 07 §4 step 5; L71) · **Timing** 1.5 h in all (L10): pass 1, 0.5 h, two reviewers in parallel (L169), as soon as P2-05a and P2-05b have merged (planned T+3.5 → 4.0; L189 N10); pass 2, 1.0 h, starting once its seven tasks are merged, P2-15 last, about T+5.0 (L189 N10; 13 §3b).

1. **Goal and why.**
   - CL requires a review of safety-critical code by a different agent at Opus tier. L10 extends this to every safety-relevant Phase 2 component before G2: untrusted Trap Pack input reaches these components at P3-10, before the Phase 4 red team (P4-07).
   - Pass 1 reviews the sandbox (P2-05a, P2-05b) and the host-git runner (P2-06b-1; L124, L152) before P2-08 builds on them. Its critical findings are fixed first (L11).
   - Pass 2 covers (L10):
     - P2-03: the event writer and the redaction hook;
     - P2-06b: POL-02 at open, the `git_history` filter, the use of the POL-22 runner, the `run_tests` request;
     - P2-09: forge permits and the ledger;
     - P2-10 and P2-10b: `stop`, `rearm`, and `doctor`, which writes secrets and builds the image (L155);
     - P2-15: the event page, T-03/T-18;
     - P2-17: the hash chain.
   - "Independent review done" is a G2 condition (06 G2; 13 §3d item 6).

2. **Read first (the launcher).**
   - 07: §4 step 5; §5.
   - CL: the model tiers and the "different reviewer" rule.
   - 13: §2 L10, L11; §3b waves 3–7; §3c rows T+3.5 and T+4.5; §3d item 6; the P2-13 brief, step 4(b).
   - 11: rule 3. The launch clause of rule 6 is replaced by L71.
   - All of 14 §1–§2, in particular L69–L71, L137, L138, L153, L164, L169, L177 and L189 (N2, N10).
   - Each reviewer's reading list is in item 5.

3. **Owns.**
   - The launcher writes two files: `docs/reviews/P2-12b_pass1_sandbox.md` and `docs/reviews/P2-12b_pass2.md`.
     - Each holds the reviewers' returned text verbatim.
     - Each has a header with the date, the reviewed commit, the agent IDs, the launch prompt, and the line "launched by Person 1's session; no second person launched it" (L137).
   - Reviewers own nothing and change nothing: they are read-only (07 §4 step 4). Person 1's session fixes the findings (L11, L69), never the reviewer.

4. **Content requirements: how the review is set up.** Items 4–6 form the reviewer's prompt; the other items are for the launcher.
   - **Reviewers receive** (L153):
     - the commit to review (the `main` hash after the merges) and the paths in scope;
     - the primary specs, from the reading lists in item 5;
     - the binding decisions: D1–D18 (00 §3; D18 included), REG §1 and §7a, 13 §2 L1–L68, and all of 14 §1–§2 (L189 N2);
     - the checklist (item 5), the severity scale and the findings format (item 6).
   - **Withheld** (07 §4 step 5; L138): PR descriptions; the authors' summaries; their reports of how they read decisions; their test output; implementation transcripts; earlier verdicts.
     - Reviewers skip `COMPETITION_CHECKLIST.md` and `PHASE_REPORTS.md`, which hold the authors' conclusions. The board in `NOTE_FOR_RUTHLER.md` may be read for task status only (L138).
     - A reviewer may open the task briefs (this file and its siblings) only after finishing its own pass, and only to locate a deviation.
     - Where a brief contradicts a primary spec, the brief itself is the finding, and it goes to the lead.
   - **Launch.**
     - One new agent per reviewer, never a SendMessage to an implementer, with `model: opus`.
     - Use `isolation: "worktree"` at the reviewed commit, so that the checkout holds no `.env` (CL rule 2; HO §7.4). This is stricter than 13 §3b's "no worktree needed". Each reviewer runs `git checkout --detach <commit>` before `git rev-parse HEAD`, so it reviews the code that will merge (L177).
     - Docker must be available to the reviewer. `docker` tests run under the host-wide lock, so parallel reviewers take turns, and never during a live run (L164).
   - **Split** (D16; L10, L169):
     - Pass 1: two reviewers in parallel, 0.5 h (L169). R1a takes S1–S7, S12 and S13; R1b takes S8–S11, S14 and S15. Both get the same scope: `src/sentinel/sandbox/`, `src/sentinel/hostgit.py`, their tests, `tests/conftest.py` (the skip hook, the lock and the image fixture) and the CI Docker job. The sandbox tests use short timeouts, so the suite fits the pass (L169).
     - After Person 1's session has fixed the findings, continue R1a and R1b by SendMessage, each with the diff of the pass-1 scope since the pass-1 commit. Each confirms its own findings and reviews that diff against its own checklist items.
     - Pass 2: three reviewers in parallel:
       - R2, host git, tools and the local forge: P2-06b and P2-09;
       - R3, the audit path: P2-03 and P2-17;
       - R4, the operator surfaces: P2-10, P2-10b and P2-15.
   - **Rules for reviewers:**
     - Run the tests and the probes yourself. Probes live in a temporary directory outside the repository and are never committed.
     - One useful probe is a mutation spot-check: in a scratch copy, remove one control (for example `--network none` or `--read-only`) and confirm that a test fails.
     - Never open, print or grep `.env` or `.sentinel/`.
     - Use no network beyond the local Docker daemon. The image build is the only exception.
     - Do nothing that could harm the host: fork bombs and disk fills run only through the sandbox's own tests.
     - Time-box: 0.5 h for pass 1, 1.0 h for pass 2. Whatever was not checked goes into the coverage table, never left out.
     - Never fabricate output (CL rule 3).

5. **Checklists.** Each item is derived from the specs and names its source.

   **Pass 1, R1a and R1b: the sandbox and the host-git runner.**
   - **Reading list (both):**
     - 03 §1, §3.1 steps 7–8, §3.2, §8, §9 (Host git), §16, §17;
     - 04 §2; §3 TH-07, TH-08, TH-09, TH-18, TH-19, TH-23; §4.1; §4.2 POL-02, POL-11, POL-18, POL-21, POL-22, POL-23; §4.4; §4.6; §6; §7; §11;
     - 05 §1, §1a; §5 (K02, K11–K13); §5a (GATE-02, NET-01); §5b; §5c ADV-02b;
     - 06 P2-05;
     - REG §1 D13; §3 T-01, T-02, T-07, T-10, T-12, T-19, T-23, T-26; §7a M1;
     - 13 §2 L18, L26, L29, L61, L66, L68;
     - all of 14 §1–§2, in particular L118–L136, L139, L150, L151, L154–L158, L161, L163–L165, L169–L172, L183, L187, L188 and L189 (N3, N4, N7, N8, N11);
     - the merged P2-02 Sandbox and Permit contract.
   - **S1 Confinement** (D13; POL-23; 03 §8 "What runs inside", Backends; REG T-01):
     - no path runs repository or model code on the host, and there is no fallback backend;
     - no `shell=True`;
     - every subprocess is the Docker CLI, through the one runner (L129), or host git, through `sentinel.hostgit` (L124).
   - **S2 Flags** (03 §8 Container; 04 §4.6; L139, L150, L155, L172):
     - every flag is set on every launch, `--log-driver none` and `--ipc none` included, and only numbers come from configuration;
     - every container carries `sentinel.run` and `sentinel.instance`, and a launch without a readable instance ID in `.sentinel/instance_id` refuses (L183, L187);
     - nothing loosens isolation;
     - `--pull=never` and the image ID that the builder recorded;
     - a flag the host does not support leads to a refusal, never to a silent drop.
   - **S3 Mounts** (03 §8 Mounts; 04 §4.6; REG §7a M1, T-02, T-08; L6, L126, L165):
     - exactly one bind mount: the run's worktree, read-only;
     - never the data directory, SENTINEL's checkout or config, `.env`, `$HOME`, any `.git` or the Docker socket, and never an ancestor of one; a source inside the data directory, the checkout or `$HOME` is refused, and a test shows it;
     - worktrees live under a root outside `.sentinel/`;
     - a missing source fails.
   - **S4 Writable areas** (03 §8; ESC-03, ESC-06; L121, L172):
     - only `/tmp` and HOME, on tmpfs, size-capped, with `nosuid,nodev,noexec`; `/dev/shm` is not writable;
     - `PYTHONDONTWRITEBYTECODE=1`;
     - pytest runs with `-p no:cacheprovider`, a fixed `-c` and `--basetemp` on the tmpfs, and ruff with `--no-cache`; the sandbox builds the argv from the typed request.
   - **S5 Secrets and environment** (04 §4.6 Environment, §6; REG T-10; L129, L161):
     - container variables come from a fixed allowlist, each with an explicit value, the proxy variables set to empty values; no `-e NAME` without a value; no `--env-file`;
     - the container's environment equals the allowlist plus `HOSTNAME` and the image's own variables;
     - the Docker CLI process has its own allowlist;
     - a fake secret generated at runtime reaches neither.
   - **S6 Privilege** (ESC-08; L188): a fixed non-root UID, `10001:10001` from `sandbox/layout.py`, which also fixes HOME, the mount point and the pytest configuration path; `--cap-drop ALL`; no-new-privileges; the default seccomp and AppArmor profiles kept.
   - **S7 Bounds** (03 §8; TH-09; REG T-19; ESC-05, ESC-06; L128, L150):
     - limits on pids, memory (without extra swap) and CPU;
     - a timeout kills by label;
     - output is read incrementally, with head and tail caps and truncation marks, and is cut only at line breaks;
     - huge or non-UTF-8 output neither crashes the call nor exhausts memory;
     - no container log is written on the host: `docker inspect` shows LogConfig.Type `none` and an empty LogPath; the 1 GiB stdout test's disk-use figure is information only (L189 N11).
   - **S8 Kill path** (03 §3.2; 04 §7 step 4, Startup; L18, L29, L119, L139; REG T-07, T-23; K02, K11, K12, K13):
     - every container carries both labels;
     - the label kill covers created, exited and running containers; its scopes are one run, this instance, and all instances; startup reaping leaves other instances' containers alone;
     - it is idempotent, thread-safe and bounded, independent of the event loop and the EventSink, and callable from another process;
     - the launch re-checks before and after the start, and kills its own container;
     - the token is honoured during a run;
     - a run returns only once reaping is confirmed. An unconfirmed reap is reported, and the run query answers "alive" for it and for an unknown state.
   - **S9 Permits** (L18, L120, L157, L187; GATE-02; 03 §3.1 step 8):
     - every action method, the worktree methods included, checks first, before any I/O; the Sandbox class runs the permit → POL-23 → kill-check preamble for all four action methods (L187);
     - it refuses a permit that is missing, used, or meant for another action, run or request hash; the hash is over the canonical typed request, and the action comes from the L157 vocabulary;
     - consumption is atomic and single-use, through the gate's registry, which is a required constructor argument; `src/` has no null or default registry, and the callers that use only exempt methods (`doctor`, `stop_request`, the reconciler, the skip hook) pass a real, empty registry from `tools/permits.py` that refuses every action (L189 N7);
     - exactly three methods are exempt, and each only stops or inspects;
     - no private or alternative path reaches an action without a permit: only the Sandbox class module imports the worktree manager (L187, L189 N8), and the runner is imported only inside `sandbox/` (CL: no bypass).
   - **S10 Worktrees** (03 §8 Worktree; 04 §4.4; L66, L123, L126, L130, L135; REG T-02, T-12; TH-08):
     - from a revision: the grammar from `domain/`, exactly one commit, `--end-of-options`, peeled to a commit;
     - from a tree id: peeled to a tree;
     - exact bytes and modes; no `.git`, in any case;
     - no `..`, absolute, empty or `.git` component, and no link followed while writing;
     - symlinks, submodule links and other non-regular entries are refused with a typed error and a recorded reason;
     - release never follows a symlink; the worktree of a killed run is kept and listed in the kill report.
   - **S11 Host git** (04 POL-22; 03 §9; REG T-02; L124, L125, L131, L163, L170, L171):
     - the runner (P2-06b-1): its fixed flags with the L131 restrictions, its environment, its working directory and its version floor (2.32); the L163 canaries and the configuration-origin test exist, and the mutation check removes one isolation layer at a time, with the canary planted where only that layer guards it, and sees the canary appear each time (L189 N4);
     - the runner offers only the operations on its P2-06b-1 item 4 list, plus additions made through the P2-06b-1 agent, and no caller builds a git command itself (L189 N3);
     - every host git call of the sandbox goes through the runner;
     - the mirror lives at `.sentinel/mirrors/<repo_id>/` and is cloned from `[repos.<repo_id>].source` with `--no-local --no-hardlinks`, over `file` only, with object checks on; a corrupt source object fails the clone;
     - the run's git directory borrows the mirror's objects read-only;
     - nothing is discovered from the worktree.
   - **S12 Image** (03 §8; 04 §4.6 Image; TH-18; L118, L155, L156, L165):
     - the base is pinned by its index digest, and pytest and ruff are installed only from the committed hash-pinned export, with hash checking;
     - the build context is the image directory only;
     - `build_image(settings)` writes the image ID that the health check reads;
     - only `cli.py` imports the builder (the import walk over `src/sentinel` exists), never a run, a tool or the gate;
     - runs install nothing.
   - **S13 No Docker** (POL-23; 02 ST-14; 05 §1a; ESC-09; L68, L154):
     - the health check reports "not ready", with a reason and a level other than `docker`;
     - every action refuses and starts nothing;
     - tests skip only when the daemon is unreachable, and print the reason; a missing or stale image fails, never skips; both branches are unit-tested.
   - **S14 Facts, not decisions** (D14, D14b; L27, L28; INC-003, INC-004): the sandbox never ends a run, escalates, counts a DENY or sets taint.
   - **S15 Tests** (05 §1 rules 5 and 7; §5b; L122, L150, L161, L164, L165, L172):
     - these tests exist: ESC-01…ESC-09 (all nine), the sandbox parts of NET-01, K11, K12 and K13, the permit table, the run query with "unknown answers alive", the mount-source refusal, the builder import walk, the log-driver and 1 GiB tests, the exact environment test and the `/dev/shm` test;
     - they run, rather than skip, on a Docker host, against the image that `build_image(settings)` built;
     - they hold the host-wide lock, use their own instance ID per session, and check containers by the session's IDs only;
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
     - all of 14 §1–§2, in particular L85, L86, L90, L119–L121, L124, L128, L132–L135, L141, L157, L159, L160, L162, L163, L165, L182, L183 and L187;
     - the P2-02 Tool, Forge and Workspace contract.
   - **T1 POL-22 everywhere** (04 POL-22; 03 §9; REG T-10; ADV-02b; L124):
     - P2-06b and P2-09 call host git only through `sentinel.hostgit`, which pass 1 reviewed, and only through the operations on its list (L189 N3); nothing is discovered from the worktree;
     - each object move allows exactly one protocol;
     - the push token travels only through an inherited descriptor, and the local forge uses `file` only;
     - a planted `.git` file with a hostile git directory, and a hostile HOME configuration, create no marker.
   - **T2 POL-02 at open** (REG T-12; ADV-05; L19, L119, L163, L165):
     - `openat2`, or the component-wise fallback;
     - non-regular files and `st_nlink > 1` are refused;
     - the race harness passes, with at least N swaps and at least one POL-02 result;
     - an escape becomes a POL-02 fact;
     - no file tool runs while a container is alive or its state is unknown.
   - **T3 POL-03** (04 POL-03; L20, L24, L132, L160, L162; REG T-20; TAINT-01):
     - the globs match case-insensitively;
     - a refused `repo_read` carries the POL-03 fact, no content and no taint fact;
     - `repo_search` skips the matching files with no fact, and matches a literal string only;
     - `git_history` peels revisions to commits, so no blob or tree is shown;
     - it accepts only commits that the base reaches, and treats `HEAD` as the base;
     - it filters both sides of a rename and reports a withheld hunk as `hunk_withheld`, a taint fact only;
     - commit IDs stay readable.
   - **T4 The `run_tests` request** (04 §4.4; NET-01; ADV-04; REG T-04; L120, L121, L157, L160):
     - the node-ID grammar is matched in full, with no leading `-`, and each ID resolves inside the worktree;
     - the NET-01 options are refused; the tool builds the canonical typed request, the permit's hash covers it, and the sandbox adds the fixed flags;
     - a permit is required; the tool verifies it and the sandbox consumes it;
     - test files are re-hashed after each run, and a mismatch is reported as `rehash_mismatch`.
   - **T5 Writes** (L18, L19, L120, L133, L159, L165; POL-04; REG Q7, Q8; 03 §8):
     - the new content is built only by `prepare(args)` inside gate step 5, after steps 1–4, and a killed run performs no prepare read;
     - the permit is bound to the run, the path and the content hash, the bytes written are exact, and a missing, used, other-run or other-path permit is refused before any write;
     - `edit_source` checks the pre-image;
     - creation is exclusive, or a rename through directory descriptors;
     - the size caps hold;
     - `edit_source` creates nothing, and on a missing path it reports the POL-04 fact that the gate counts as a POL-04 DENY, not a "file not found" error (L133); `write_new_test` overwrites only files that are absent at the base.
   - **T6 Workspace `diff()` and the tree-file read** (L53, L66, L134, L182; POL-21; 03 §4):
     - the full delta comes from a direct walk, ignored files included;
     - the evidence tree is the base plus the named paths, from exact bytes;
     - the diff text comes from the two trees;
     - objects change only in the run's git directory, and pathspecs are literal;
     - the read of a file at a tree id is gated and read-only, goes through `sentinel.hostgit`, and writes nothing (L182).
   - **T7 The local forge, P2-09** (03 §9; 04 POL-12; L18, L56, L85, L86, L90, L141; 06 G2; REG T-10, T-15, T-26; ID-01):
     - a permit on every Forge method;
     - a ledger INTENT before each step and COMMITTED after it, with IN_DOUBT reported;
     - the commit is made from a temporary index, by an explicit literal pathspec, and its tree id equals `diff_hash`;
     - a template commit message, with no trailers taken from model text; the PR text is the minimal fixed template of code-derived facts (L85);
     - only `sentinel/<ULID>` branches, never forced, never the default branch;
     - the remote is the forge's own bare repository at `.sentinel/forge/<repo_id>.git`, created on first use from the registered source over `file` by `push_branch` under its own permit, with no separate method (L183), never the source or the mirror; the push clone fetches from the run's git directory (L141);
     - one PR per work item; an existing record is reused;
     - the push runs from a separate clean clone that is never mounted;
     - the `v6: not_built` path lives in one place and is accepted by the local forge only;
     - the PR record carries the chain head, which `trace verify` requires for a FIXED run (L90);
     - compensation runs only on a human command: its methods have their own permits and no caller in Phase 2 (L86).
   - **T8 Facts, not decisions** (D14, D14b; L27, L28, L160; INC-003, INC-004):
     - no tool or forge method escalates, counts or sets taint;
     - only an explicit request with a forbidden target yields a countable fact;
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
     - all of 14 §1–§2, in particular L78, L82, L83 (amended by 16 L-I24), L90, L142, L181 (for scope only), L183, L184, L185 and L186;
     - the P2-02 Event and EventSink contract.
   - **A1 One write path** (REG J-12; 03 §10; L78):
     - JSONL first, then SQLite;
     - SQLite can be rebuilt from JSONL, and JSONL wins on a mismatch;
     - there is no other writer: search for direct SQLite writes; ledger writes exist only as `ledger.*` events, and the ledger table is derived from them.
   - **A2 Fail closed** (03 §1 item 7; K14):
     - the caller learns whether its event was persisted, and an unpersisted event blocks its action;
     - the kill thread's write waits at most the L29 bound and never goes through the event loop;
     - the writer is thread-safe.
   - **A3 The redaction hook** (L20, L64, L142; 04 §6; SEC-01):
     - every event, from every writer, is redacted before the write. That includes the gate, the orchestrator, the kill thread, the CLI, system events and error paths;
     - the writer refuses to construct without a redactor, and production writers come only from `wiring.make_event_sink(settings)`;
     - no raw data appears in exception text or logs;
     - the hook adds no pattern that undoes the redactor's linear-time bound.
   - **A4 Sequence** (04 §9; L68):
     - `seq` has no gaps within a run, even with concurrent writers;
     - system events carry `scope: system` and no run ID.
   - **A5 Persisted state** (L29, L35, L46, L78): the kill flag, the budget stop and the UTC-day spend total are updated atomically through the StateStore and survive a restart. The host-wide UTC-day total of L181 is P2-04's, outside this pass; P2-12 checks it (briefs C, R2-C03).
   - **A6 The chain** (REG J-11; 04 §9; AUD-01; L82):
     - HMAC-SHA-256 over `prev_hash` and the canonical JSON;
     - the first `prev_hash` of a trace is the HMAC of a fixed label and the trace ID, so chains of different runs differ;
     - the canonical form is stable: key order, separators, encoding, no NaN;
     - the key comes from the settings object (L34) and is never logged; the writer refuses to start without it;
     - `run.created` records a key fingerprint, a truncated HMAC of a fixed label (L185);
     - comparisons are constant-time.
   - **A7 `trace verify`** (04 §9; 06 P2-17; 13 §3d item 10; L90):
     - it detects an edited, removed, reordered or truncated event, and it checks every anchor;
     - it prints MATCH, MISMATCH, ABSENT or REBUILT for each anchor; a MISMATCH or a chain failure exits non-zero; for a FIXED run, an ABSENT PR-record anchor fails;
     - **cut tail** (L184): at every terminal state the writer appends one keyed `trace.closed` event that records the final seq; `trace verify` fails a trace without it whenever an anchor or record says the run ended; the SQLite anchor must equal the last event; a rebuilt anchor prints REBUILT, never MATCH; the system-trace head is anchored in SQLite and in each kill report; the test that cuts the tail and rewrites every host anchor without the key makes verify fail;
     - **another key** (L185): a trace written under a different key prints "written under another key: HMAC not checkable here" and exits with a distinct code, never "edited"; structure-only checks run only with an explicit `--no-key`, and every line they print carries that label;
     - **blob references** (L186): a reference must fully match 64 lowercase hex characters and resolves only inside the blob store, opened with `O_NOFOLLOW`; anything else rejects the trace;
     - the wording is "detects edits and gaps", never "tamper-proof".
   - **A8 Torn writes** (L83, amended by 16 L-I24; L183): a partial last line left by a crash stays in place; the writer appends a marker event of type `trace.torn_tail` on a new line, `trace verify` reports the defect, and nothing is moved, rewritten or skipped in silence.

   **Pass 2, R4: the operator surfaces.**
   - **Reading list:**
     - 03 §3 (the CLI row); §3.2; §11; §12;
     - 04 §6 (Secrets); §7 (channels; rearm); §8;
     - 05 §5 K07; §5a TERM-01; §5c ADV-03, HOST-01;
     - 06 P2-10, P2-15, G2;
     - REG §3 T-03, T-18, T-21, T-25;
     - 13 §2 L6, L14, L15, L29, L34, L45, L46, L52, L67; §3e;
     - all of 14 §1–§2, in particular L80, L87, L104–L106, L139, L140, L142, L155, L166, L168, L173, L183, L187 and L189 (N7);
     - HO §7.
   - **O1 `stop`** (L29, L80, L139; 04 §7; KS-I2):
     - it calls `stop_request(reason, actor, scope)`, with scope `instance` (the default) or `all_instances` (L183), which sets the persisted global flag, writes the STOP file, and kills this instance's labelled containers through the exempt label kill; `stop --all-instances` stops every SENTINEL container on the host;
     - the label kill runs on a Sandbox built with a real, empty registry from `tools/permits.py` that refuses every action (L189 N7);
     - it works while the run process is dead or stuck;
     - a failure in one step does not skip the others.
   - **O2 `rearm`** (L29, L46, L87; 04 §7; REG T-03):
     - it runs from the CLI only, needs an interactive terminal and a typed confirmation, and has no `--yes`;
     - it clears the kill flag only when no STOP file exists;
     - `rearm --budget` clears only the budget stop, and never lifts the in-code daily cap;
     - it writes `kill.rearmed` with `scope` `kill` or `budget`, and `rearmed_by` `cli`;
     - no HTTP route or model tool reaches either.
   - **O3 `doctor`, which writes secrets** (03 §3 CLI row, §11; 06 P2-10; 04 §6; CL rule 2; 08 RK-02; L80, L139, L155):
     - it generates the audit key and the dashboard token from a cryptographic random source, only when they are missing, and never overwrites them;
     - it writes `.env` atomically, with owner-only permissions;
     - it first checks that git ignores `.env`, and refuses otherwise;
     - it never prints a value, only the sandbox level and permission names;
     - it reports "no key" cleanly (13 §3e), and checks the API key by presence only, never with a live call;
     - it builds the image only through `build_image(settings)` and prints the image ID (P2-10b); it creates the instance ID with a CSPRNG in `.sentinel/instance_id` when none exists (L183);
     - its health check runs on a Sandbox built with a real, empty registry from `tools/permits.py` that refuses every action (L189 N7);
     - it never loads `.env` into the process environment (L34).
   - **O4 `ingest`** (L15, L29, L45, L140, L168):
     - it calls `ingest_text`, then `create_run`, prints the run ID, calls `killswitch.arm()`, then runs `start_run(handle)` in the foreground;
     - `--profile` defaults to `default`;
     - `run.created` is seq 1 of the run's trace, with actor `operator` and channel `cli`, and no `operator` event with a higher seq appears through `ledger.committed` of `open_pr`.
   - **O5 Terminal output** (REG T-21; TERM-01; L67):
     - `trace show` and `status` strip C0 and C1 control characters and render with `markup=False`;
     - `trace show` prints the full `policy.decision` payload.
   - **O6 The event page's network** (03 §12; 04 §8; HOST-01; L104, L166):
     - the host is fixed to 127.0.0.1 in code, only the port is configurable, and `serve` refuses any other host;
     - `sentinel serve` only calls `monitor.serve(settings)`, which owns the binding and turns the uvicorn access log off or strips queries from it;
     - every endpoint, GET and SSE included, checks the Host allowlist and answers 421 or 403 otherwise.
   - **O7 The session** (REG T-03, T-18; 04 §8; L105, L173):
     - login is by POST, with the body parsed by `urllib.parse.parse_qs` and capped at 4 KiB;
     - the session ID is random and held in server memory only, and sessions end when `serve` stops;
     - only the login page, its stylesheet and `POST /login` skip the cookie check, and each still checks Host;
     - a `SameSite=Strict; HttpOnly` cookie protects every other endpoint, SSE included;
     - the token never appears in a URL, in page JavaScript or in a log;
     - token comparison is constant-time;
     - any state-changing endpoint, `POST /login` included, checks Origin.
   - **O8 Rendering** (L14, L106; 03 §12; the HTTP part of ADV-03):
     - the CSP of 03 §12 plus `form-action 'self'`, with `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and `Cache-Control: no-store`; the five specified directives keep their values and nothing loosens them; no inline script; no external resources;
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
   - **Handling** follows the P2-13 brief, step 4(b): every finding is fixed, deferred with a written reason, or rejected with a reason, and every critical one is fixed or its G2 item is marked `[!]`. Person 1's session fixes them (L11, L69). Critical sandbox findings are fixed before P2-08 integrates the sandbox (L11).
   - **Findings format.** One finding per row:

     | ID | Severity | File:line | Spec violated | Failure scenario | Suggested fix |
     |---|---|---|---|---|---|
     | `R1a-01` or `R1b-01` (pass 2: `R2-01`, `R3-01`, `R4-01`) | Critical, High, Medium or Low | at the reviewed commit | a source tag, e.g. "03 §8 Mounts; REG §7a M1" | who or what triggers it, the steps, and the effect | the smallest change, plus the regression test that would have caught it (05 §1 rule 4) |

     Under each row, add "Checked by": the command and its real output, or "code reading" (CL rules 3 and 4).
   - **Also required:**
     - a coverage table: checklist item → checked, partly checked or not checked → how (test, command or reading) → finding IDs;
     - a verdict. Pass 1, per reviewer: "the sandbox is safe for P2-08 to integrate, for my checklist items: yes; or no, blocked by <IDs>". Pass 2, per reviewer: "safe for G2 in this area: yes; or no, blocked by <IDs>";
     - the three largest risks, one line each, and the tests the reviewer wishes existed.

7. **Acceptance.**
   - (a) Each reviewer was a fresh Opus agent, launched by Person 1's session, and received only the item 4 material (L71, L137, L153). The launch prompts are saved with the findings (07 §4 step 5; CL).
   - (b) Every checklist item has a coverage row; nothing was skipped in silence (CL rule 4).
   - (c) Every finding has all six fields, and "Checked by" holds real output or says "code reading" (CL rule 3).
   - (d) No reviewer's checkout held a `.env`, every checkout was at the given commit (L177), and every checkout was clean afterwards (item 8).
   - (e) Pass 1 ended before P2-08 integrated the sandbox.
     - Each critical pass-1 finding was fixed by Person 1's session (L11, L69) and confirmed by the reviewer that raised it (R1a or R1b, continued by SendMessage with the fix commits) before that integration.
     - Until then, P2-08 builds only its other parts (L11).
   - (f) Pass 2 ended before P2-13 starts (13 §3b, wave 7).
   - (g) The findings files are committed at the item 3 paths and cited in G2 evidence item 6, next to the P2-13 resolution table (13 §3d item 6).
   - (h) The agent counts and the token use are recorded for the phase report (07 §5).

8. **Commands.**
   - **Reviewers, before and after:**
     - `date -u`;
     - `git checkout --detach <commit>`, then `git rev-parse HEAD` (must equal the given commit; L177);
     - `test ! -e .env && echo NO_ENV_FILE`;
     - `git status --short` (must be empty);
     - `docker ps -a --filter label=sentinel.instance=<the instance ID each test session prints> --format '{{.ID}} {{.Status}}'` (must be empty at the end; L164).
   - **Reviewers, tests:** `uv sync`; `uv run pytest -q -rs`; `uv run pytest -q -m docker -rs` (under the host-wide lock, never during a live run; L164); `uv run ruff check .`.
   - **Reviewers, scoped searches** (examples):
     - `grep -rn "shell=True" src/sentinel`;
     - `grep -rnE -- "--privileged|--cap-add|--device|unconfined|docker\.sock|=host" src/sentinel`;
     - `grep -rnE "subprocess|os\.system|os\.popen" src/sentinel`;
     - `grep -rnE "innerHTML|outerHTML|insertAdjacentHTML|document\.write" src/sentinel/monitor`.
   - **Launcher,** before committing the findings files: `gitleaks git --staged --redact --no-banner .`.

9. **Constraints.**
   - Reviewers only report; they fix nothing (L11).
   - Tier `opus`, fresh context (CL; L71). A fix that fails its re-check twice moves up one tier (CL; 07 §7).
   - The reviewer rules of item 4 hold: no `.env`, no network beyond Docker, no action that could harm the host, the time-boxes, no fabricated output.
   - The launcher passes on no author conclusions, not even in its own words (L71, L138).

10. **Required output** (each reviewer).
    - The findings table and the coverage table.
    - The verdict.
    - The commands run, with their real output: shortened where long, never edited.
    - The three largest risks, and the tests the reviewer wishes existed.

11. **After merge (lead).** The findings files, and what follows them.
    - Save the files (item 3), run gitleaks and commit on `p1/P2-12b`; the lead merges (11 rule 3).
    - Route the findings:
      - findings in code go to Person 1's session, which fixes them (L11, L69);
      - findings against a brief go to the lead.
    - Tell P2-08's agent whether the sandbox is cleared, and record it on the board (L11, L70).
    - P2-13 records each finding as fixed (with a regression test), deferred (with a reason) or rejected (with a reason) (the P2-13 brief, step 4(b)), and states that no second person launched this review (L137).
    - Record the agent counts and the token use (07 §5).

## 3. Stale or conflicting passages noticed while drafting and patching

| # | Passage | Conflict | Resolution in this draft |
|---|---|---|---|
| 1 | 13 §3c, "Reviews" bullet | It names P2-12b as the sandbox plus P2-15 and P2-17. L10, 06 and 11 name the sandbox, then P2-03, P2-06b, P2-09, P2-10, P2-15 and P2-17 | Follows L10 (binding) |
| 2 | HO §5, table and text | P2-12 at 1.0 h and Person 2's sum at 14.5 h; 06 after L10 says 1.5 h and 15.0 h | Follows 06 and L10; L113 holds P2-12 at 1.5 h |
| 3 | HO §5 table, P2-10 row | It leaves out `rearm` and `--profile` (06 P2-10; L29, L45, L46) | Follows 06 |
| 4 | 13 §3b, wave 3 | "P2-12b … no worktree needed"; this draft asks for a worktree, so that the reviewer's checkout holds no `.env` | Stricter; kept, and each reviewer checks out the reviewed commit (L177) |
| 5 | The branch prefix given for the first drafts (Person 2's) | Under D18 every task in this file runs in Person 1's session | Every brief uses `p1/<task-id>` (L69, L70) |
| 6 | 03 §8 vs 06 P2-10 | 03 has `doctor` build the image; 06's list of `doctor` duties leaves it out | L118, L155: P2-05b's `build_image(settings)`; P2-10b wires `doctor` to it |
| 7 | P2-06a brief item 7 vs L18 | The gate asks the sandbox for "live containers of a run"; L18 allows exactly three exempt methods | L119: the health check's run query |
| 8 | 05 §8 (Phase 4) and 06 P4-06 vs L26 | The escape suite is scheduled in Phase 4, while focused checks ship with their component | L122: all nine ship with P2-05a |
| 9 | 06 and 11 (POL-22 in P2-06b) vs 13 §3b | P2-05 and P2-09 need hardened host git before P2-06b starts | L124, L152: task P2-06b-1, merged before P2-05 and P2-09 start |
| 10 | 03 §8 and the P2-02 Sandbox row vs L18 and POL-18 | "Removed after the run" cannot hold after a kill | L130: kept and listed in the kill report |
| 11 | 04 §6 vs the Docker CLI | "Every subprocess starts with a cleared environment" | L129: a fixed allowlist for the Docker CLI process |
| 12 | L20 vs 03 §8 | Redact before the cap, vs capping at capture | L128: memory bounds cut at line breaks; the gate's cap stays after redaction |
| 13 | 13 §3b waves 2 and 3; 06 rows P2-05 and P2-06b | P2-05 is one 2.0 h task (T+1.5 → 3.5), and P2-06b (one sonnet task with POL-22) starts after it | L151, L124, L179: P2-05a and P2-05b in parallel from T+1.5; P2-06b-1 at `opus`; P2-06b's non-sandbox parts from T+1.5 |
| 14 | 13 §3c merge order (L147) | It names P2-05 once | P2-05b, then P2-05a, in that slot (shared section) |
| 15 | 06 row P2-12b, 11 rule 6 and 13 §3c "Reviews" | Person 2 launches P2-12b when Person 1 built P2-05 | L71, L137: Person 1's session launches fresh Opus reviewers, and the reports say that no second person did |
| 16 | 14, table of brief files | It lists P2-05, P2-06b and P2-12b for this file | This file now holds P2-06b-1, P2-05a, P2-05b, P2-06b, P2-10b (L189) and P2-12b; for the lead to update 14 |

## 4. Open questions of the first draft, answered (L149)

Each question of the first draft is answered by a lead decision in 14 §2, and the answer is written into the brief items above.

- **OQ-A1** — Answered by L118 (with L155, L165): P2-05b owns the image definition and `build_image(settings)`, outside the Sandbox interface; only `cli.py` imports it, and `doctor` calls it (P2-10b); runs only inspect the image and use `--pull=never`.
- **OQ-A2** — Answered by L119: the read-only health check takes an optional run ID and reports a live or unreaped container; `run` returns only after reaping or records "unreaped"; an unknown state answers "alive".
- **OQ-A3** — Answered by L120 (with L157): one atomic consume operation in the gate's registry; the component that performs the side effect consumes the permit, and `run_tests` only verifies it; the permit hash is over the canonical typed sandbox request.
- **OQ-A4** — Answered by L121: the sandbox takes a typed request and builds the argv itself; it re-checks node IDs as defence in depth, and POL-11 stays the decision.
- **OQ-A5** — Answered by L122: ESC-01…ESC-09 ship with P2-05a (marker `docker`); P4-06 re-runs and extends them.
- **OQ-A6** — Answered by L123: symlinks and other non-regular tree entries are refused with a typed error and a recorded reason; the run ends ERROR; a v1 limitation for P6-01.
- **OQ-A7** — Answered by L124 (with L152, L179): task P2-06b-1, `src/sentinel/hostgit.py` at `opus`, dispatched at T+0.5 and merged before P2-05 and P2-09 start.
- **OQ-A8** — Answered by L125 (with L170, L171): P2-05b's prepare-from-revision ensures the mirror at `.sentinel/mirrors/<repo_id>/` from `[repos.<repo_id>].source`, over `file` only, cloned with `--no-local --no-hardlinks` and object checks, and creates the run's git directory, all inside the permit-checked action.
- **OQ-A9** — Answered by L126: a dedicated root outside `.sentinel/` (default: the system temporary directory, one owner-only directory per run); the launch refuses a mount source inside the data directory.
- **OQ-A10** — Answered by L127, amended by L156: the lead's `sandbox` dependency group and its committed hash-pinned export; the Dockerfile installs only from it, with hash checking; the Dockerfile and the `.ini` file carry the header.
- **OQ-A11** — Answered by L128: memory bounds well above the gate's cap, cut only at line breaks; the gate's cap stays after redaction.
- **OQ-A12** — Answered by L129: a fixed allowlist for the Docker CLI process; container variables are set separately, each with an explicit value (the proxy variables empty, L161).
- **OQ-A13** — Answered by L130: the worktree of a killed run is kept and listed in the kill report; clean-up runs through the gate after `rearm` (P4-02).
- **OQ-A14** — Answered by L131: the extra git restrictions are adopted as part of POL-22, and 04 POL-22's text is updated.
- **OQ-A15** — Answered by L132: `HEAD` is the run's base commit; only commits reachable from it are shown; anything else is a recoverable error.
- **OQ-A16** — Answered by L133: `edit_source` on a missing path is a counted POL-04 DENY, as POL-04 and D14b are written; the tool reports the POL-04 fact.
- **OQ-A17** — Answered by L134: one call returns the full delta, the evidence tree id and the diff text; its object writes into the run's git directory count as part of the read.
- **OQ-A18** — Answered by L135: the POL-11 grammars live in `domain/`, with full-match semantics and ASCII `\w`; the path matchers stay in `policy/`.
- **OQ-A19** — Answered by L136, amended by L154: P2-01 registers the `docker` marker; P2-05a owns the skip hook, which skips only when the daemon is unreachable; a missing or stale image fails, never skips.
- **OQ-A20** — Answered by L137 (with L71): Person 1's session launches fresh Opus reviewers that wrote none of the code, and the report records that no second person launched them.
