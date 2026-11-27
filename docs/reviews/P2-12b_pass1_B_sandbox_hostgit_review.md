Reviewer B, fresh Opus agent launched by Person 1's session; no second person launched this review (14 L137)

# P2-12b pass 1, reviewer R1b: S8-S11, S14, S15

- Date: 2026-11-27, started `Fri Nov 27 08:23:05 PM UTC 2026`.
- Reviewed commit: `1d3f4f21d5097786c9bd2e4daf2ad13d76e92c74` (`git switch --detach origin/main`, then `git rev-parse HEAD`).
- Checkout: `test ! -e .env && echo NO_ENV_FILE` printed `NO_ENV_FILE`. `git status --short` was empty before and after. I edited nothing in the repository.
- Host: `git version 2.53.0`; Docker server `29.1.3`.
- Scope: `src/sentinel/sandbox/` (P2-05a, P2-05b), `src/sentinel/hostgit.py` (P2-06b-1) and their tests.
- Not read: `COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md`, and the other files in the scratchpad's `p2/` folder.
- Probes and mutants live only under the scratchpad (`p2/r1b_scripts/`, `p2/r1b_probe/`). Every temporary repository and marker file stayed there.
- I created no containers myself. The only Docker activity came from the project's own `docker` test session, under its host-wide lock.

## Verdict

- The sandbox is safe for P2-08 to integrate, for my checklist items (S8-S11, S14, S15): **yes**. No CRITICAL finding.
- R1b-01 (HIGH) should still be fixed before Trap Pack input reaches materialisation (P3-10).

## Findings

| ID | Severity | File:line | Spec violated | Failure scenario | Suggested fix |
|---|---|---|---|---|---|
| R1b-01 | HIGH | `src/sentinel/sandbox/materialise.py:130-149` (`_check_name`) and `:212-270` (`plan_tree`) | REG T-02, TH-19 ("host git acting on repository-controlled files"); 14 L130 (a killed run's worktree is "inert" and is listed for the operator); L66/L123 ("exactly the tree"); brief P2-12b item 4 ("anything that runs a repository-controlled program on the host") | A hostile tree can contain a directory shaped like a **bare git repository**: `evil/HEAD`, `evil/config`, `evil/objects/…` and `evil/refs/…`. None of these names is `.git`, so `plan_tree` accepts the tree and `write_plan` writes it to the host worktree. Git discovery treats such a directory as a repository. Its `config` can set `core.worktree=..` and `core.fsmonitor=<cmd>`. Worktrees are kept on failure (`keep_worktree_on_failure`) or after a kill (L130), and the operator is pointed at them. Any plain `git` the operator runs inside that directory then runs the repository-controlled command on the host. This includes the `git status` that many git-aware shell prompts run on `cd`. SENTINEL's own runner is not affected: it always passes `--git-dir` and uses its own working directory. The "inert" claim of L130 does not hold. | In `plan_tree`, refuse any tree directory that git would accept as a git directory, with a typed reason (`embedded_git_dir`). Git's test (`is_git_directory`) is: a `HEAD` entry together with `objects`+`refs`, or a `HEAD` entry together with `commondir`. Compare names case-insensitively for macOS. Add a regression test that uses the probe tree below and expects `TreeRefused`. Optionally, tell operators in the docs to set `safe.bareRepository=explicit`. |

Checked by (probe `p2/r1b_scripts/probe_embedded_bare.py`, run with `uv run python -I … p2/r1b_probe`). It uses the real `plan_tree` and `write_plan`, then plain `git status` with `GIT_CONFIG_GLOBAL=/dev/null` and `GIT_CONFIG_NOSYSTEM=1` inside `wt/evil`. The hook only touches a marker file in the scratch directory.
```
C1 plan_tree accepts the tree; files: ['evil/HEAD', 'evil/config', 'evil/objects/keep', 'evil/refs/keep', 'ok.py']
C2 materialised worktree holds evil/config: True
C3 operator `git status` inside wt/evil: exit 0
C4 repository-controlled core.fsmonitor ran on the host (marker exists): True
```

| ID | Severity | File:line | Spec violated | Failure scenario | Suggested fix |
|---|---|---|---|---|---|
| R1b-02 | MEDIUM | `src/sentinel/sandbox/worktree.py:403-407` | 14 L205 (`PrepareFromRevisionRequest.revision` may be None, meaning the repository's default branch, "resolved by code"); brief P2-05b item 5 ("Without a value, use the configured default branch"); `cli.py:536` ("omit it to use the registered default branch") | The real `WorktreeManager.prepare_from_revision` treats `revision=None` as a grammar failure (`RevisionError("invalid_revision")`). It never reads `RepoEntry.default_branch`. Every run without a revision would therefore end ERROR at the worktree step. The unit test `test_prepare_from_revision_without_a_revision_means_the_default_branch` (`tests/unit/sandbox/test_sandbox_run_fake.py:428`) passes only against a **fake** manager, whose comment says "resolved by the manager (L205)". No manager test covers `None`. The failure is closed, so there is no safety effect. It is a contract break that the fake hides. | When `revision is None`, resolve `refs/heads/<settings.repo(repo_id).default_branch>`. Check that name with `_check_code_ref`, through the runner, peeled to a commit. Add a manager test (no fake) for `revision=None` that resolves to the head of `main`, and one for a missing default branch that raises a typed error. |

Checked by (probe `p2/r1b_scripts/probe_default_branch.py`, the real manager on a temporary bare source):
```
D0 revision='main' works: True
D1 revision=None refused: RevisionError invalid_revision
```

| ID | Severity | File:line | Spec violated | Failure scenario | Suggested fix |
|---|---|---|---|---|---|
| R1b-03 | MEDIUM | `tests/unit/sandbox/test_sandbox_health_fake.py:102-105` (the code under test is `src/sentinel/sandbox/health.py:120-128`) | 14 L119 ("an unknown state answers 'alive'"); L165 (the run query, including "unknown answers alive", is a required test); S8 last bullet | The code is correct today: `return found is None or bool(found)`. The only "unknown" test, however, takes the daemon down (`docker.daemon_up = False`), which hits the earlier `not daemon` branch. The realistic case is untested: the daemon answers `docker version`, but the label listing `docker ps` fails or times out (`found is None`). A mutant that answers "none" there survived the whole sandbox unit suite. POL-02's container rule (`policy/rules.py:300`) depends on this answer: a regression would let file tools run while a container's state is unknown. | Add a fake-runner test: `version` succeeds, `ps` returns a non-ok result or a timeout, and `health_check(RUN_ID).run_container_alive is True`. |

Checked by (mutation spot-check, `p2/r1b_scripts/r1b_mutants.py` loaded with `-p r1b_mutants`; it patches modules at session start only and never edits the repository):
```
unknown: 202 passed in 19.58s
```

| ID | Severity | File:line | Spec violated | Failure scenario | Suggested fix |
|---|---|---|---|---|---|
| R1b-04 | MEDIUM | `tests/unit/test_hostgit.py:547-566` (the mutation-layer list) and `:413-441` (the `hostile_world` fixture) | P2-06b-1 item 7(d); 14 L163, L189 N4 ("removes one isolation layer at a time … the canary planted where only that layer guards it … A layer whose removal makes no canary appear is a finding"); S11 first bullet | Layers with a mutation test: `--git-dir`, `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_NOSYSTEM`, the cleared environment, `core.fsmonitor=`, `core.hooksPath`, the remote side of a local push, and fsck. Isolation layers with **no** mutation test: (1) the empty `HOME`, (2) `--no-replace-objects`, (3) `--literal-pathspecs`. The `HOME` layer is the **only** guard against the global attributes file `$HOME/.config/git/attributes`: git reads that file even when `GIT_CONFIG_GLOBAL=/dev/null`. The canary fixture plants `.gitconfig` and `.config/git/config` in the fake `HOME`, but no `attributes` file. Code reading suggests `$HOME/.config/git/ignore` (read by `status --ignored`) has the same single guard; it was not probed. Today the runner sets `HOME` correctly. If the setting regressed, a hostile `* -diff` (or `binary`) would make diffs and logs show "Binary files differ" and hide hunks. No current test would fail. | Add three parametrised layers to the mutation test. **HOME:** plant `.config/git/attributes` with `* -diff` in a hostile home; the mutant sets that `HOME`; assert "Binary files" appears. **Replace objects:** plant `refs/replace/<c2>` in the test git directory; the mutant drops `--no-replace-objects`; assert `log` shows the replacement. **Literal pathspecs:** use a path argument with `*` that matches another file; the mutant drops `--literal-pathspecs`; assert that the other file appears. Also add the `attributes` file to `hostile_world`. |

Checked by (probe `p2/r1b_scripts/probe_home_attr.py`, the real `HostGit` with `_popen` wrapped inside the probe process only):
```
A0 runner diff normal: True
A1 HOME layer removed -> global attributes canary (Binary files differ): True
B1 empty work tree replaced by a worktree -> .gitattributes canary: False
B0 runner unmutated still normal: True
```
(B1: replacing the empty `--work-tree` with a worktree that holds `.gitattributes` did not change `diff-tree -p` output. That layer shows no diff canary. I record this as information, not as a finding.)

| ID | Severity | File:line | Spec violated | Failure scenario | Suggested fix |
|---|---|---|---|---|---|
| R1b-05 | MEDIUM | `src/sentinel/sandbox/docker_sandbox.py:232-234, 306, 310` (the run filters, the timeout kill and the step-10 reap); `_reap` at `:427` | 05 §5b/§4 row 6 (results are facts); D14/D14b evidence integrity (a V2/V3 result must come from the command that ran); 03 §8 Supervision | Both the timeout kill and the step-10 reap sweep **every** container with this run's label, not this command's container. The class allows concurrent `run` calls for one run ID (the `_in_flight` Counter counts several). If P2-08 or a caller ever runs two commands of one run at once (for example V2 and V3), the first to finish removes the other with `rm --force`. The victim's attached CLI then exits 137, and `supervise` reports it as an ordinary exit code: `killed=False`, `cancelled=False`, because no stop was requested. A run in REPRODUCING could then record "the new test fails" from a container that was in fact killed. Nothing in the sandbox refuses a second concurrent command of the same run. | Either refuse a second concurrent `run` for a run ID that is already in flight (`LaunchRefused`, using the existing Counter), or scope the timeout kill and the step-10 reap to this container (`--filter name=^<name>$`, or a per-container label) and keep run scope for `kill_by_label`. Add a fake-runner test with two concurrent runs of one run ID. |

Checked by: code reading (no Docker reproduction, because of the time-box).

| ID | Severity | File:line | Spec violated | Failure scenario | Suggested fix |
|---|---|---|---|---|---|
| R1b-06 | LOW | `src/sentinel/cli.py:255-266` (`_git`), used at `:270-288` and `:385` | P2-06b-1 item 4 ("No other module starts git"); 14 L124; L189 N3 ("no caller builds a git command itself"); S11 second bullet | `doctor` starts host git itself (`rev-parse`, `ls-files`, `check-ignore`, `--version`) with `subprocess.run` and `cwd=project_root`. The repository is discovered from the working directory. There is no `--git-dir`, no `core.hooksPath=/dev/null`, no `core.fsmonitor=` and no `--no-optional-locks`. The target is SENTINEL's own checkout, not repository-controlled content, so the safety effect is small. It is still a second, unreviewed host-git path beside the hardened runner. (P2-10 is in pass 2's R4 scope; I report it because S11 asks for it.) | Add a `check_ignored(work_tree, path)` operation to `sentinel.hostgit` through the P2-06b-1 agent (L189 N3), with explicit `--git-dir`/`--work-tree` for the checkout. Use `HostGit.version` for the version line. Extend the import walk, or a grep test, so that `subprocess` with a `git` argv appears only in `hostgit.py`. |

Checked by: `grep -rnE "subprocess|os\.system|os\.popen|os\.exec|os\.spawn|pty\.|shell=True" src/sentinel` (hits only in `cli.py`, `hostgit.py` and `sandbox/dockercli.py`, plus comments), then reading `cli.py:240-300`.

| ID | Severity | File:line | Spec violated | Failure scenario | Suggested fix |
|---|---|---|---|---|---|
| R1b-07 | LOW | Nothing in `src/sentinel/killswitch/` names the worktree (`grep -rn -i worktree src/sentinel/killswitch/` returns nothing); the path is `WorktreeManager.run_directory` at `src/sentinel/sandbox/worktree.py:139-142` | 14 L130 ("the worktree of a killed run is kept **and listed in the kill report**"); S10 last bullet | A killed run's worktree is kept: `release` needs a permit, and the gate is closed. However, no kill report or stop report lists it. The operator learns neither that inert host files remain nor where they are. This matters more because of R1b-01. | P2-16's kill report should add `worktree_root/sentinel-run-<run_id>/`, computed from settings with no new exempt method (L130). Add a kill-path unit test that asserts the path is listed. |

Checked by: `grep -rln "sentinel-run-\|run_directory\|RUN_DIR_PREFIX" src/sentinel` returned only `src/sentinel/sandbox/worktree.py`.

| ID | Severity | File:line | Spec violated | Failure scenario | Suggested fix |
|---|---|---|---|---|---|
| R1b-08 | LOW | `tests/integration/sandbox/test_sandbox_kill_docker.py:198-213` | Brief P2-05a item 7(m); 05 §5 K12 ("containers left by a process killed with `kill -9`") | The K12 test creates the leftover containers directly (`_foreign(... state=...)`). It never `kill -9`s a process that was supervising a `DockerSandbox.run`. Two things are therefore untested: that a supervised container really survives its launcher's SIGKILL with both labels, and that the next process's `reap_startup()` removes it. The reaping itself is tested. | Add one `docker` test. A child Python process runs `DockerSandbox.run` on a sleeper; the test `os.kill(pid, SIGKILL)`s the child, then a fresh `DockerSandbox` calls `reap_startup()`. Assert the container is gone and another instance's container survives. |

Checked by: code reading of the test.

| ID | Severity | File:line | Spec violated | Failure scenario | Suggested fix |
|---|---|---|---|---|---|
| R1b-09 | LOW | `src/sentinel/sandbox/docker_sandbox.py:176, 347-356` | 14 L119 (fail closed for the run query); S8 last bullet | "Run in flight" is known only to the `DockerSandbox` object that runs the command. The production process also builds other objects: `wiring.make_label_killer` and `make_exempt_sandbox`. Between permit consumption and the moment `docker create` makes the container visible to `docker ps`, a run query on another object answers "none" (`False`). Today the gate asks its own sandbox (`tools/gate.py:621`), so the window exists only if P2-08 wires a different object into the gate. | Keep the in-flight table per process (a module-level registry), or document and test that the gate's `health_check` and `run` use one object. Add a unit test with two objects. |

Checked by: code reading.

## Coverage table

| Item | Status | How | Findings |
|---|---|---|---|
| S8 Kill path | Checked | Code reading of `labels.py`, `docker_sandbox.py`, `supervise.py`, `health.py`. `docker` tests: `test_kill_by_run_label_stops_a_long_command`, `test_instance_scope_and_all_instances_scope`, K11, K12, the three K13 tests, the timeout test; all passed. Unit: `test_sandbox_kill_fake.py`, including idempotent/thread-safe and unreachable daemon → `ReapUnconfirmed`. Mutation "instance" (the INSTANCE scope loses its instance filter): 3 tests failed. Mutation "unknown": survived (R1b-03). Both labels on every container: `create_argv` plus `verify_created`. A launch without an instance ID refuses (`test_no_instance_id_refuses_the_launch`). | R1b-03, R1b-05, R1b-08, R1b-09 |
| S9 Permits | Checked | Preamble order in `_admit` (consume, then health, then flag/token) for all four action methods. `binding_for(action, request)` hashes the canonical typed request; the action comes from the L157 vocabulary (`_gated_action`). The registry is required (`TypeError` on None). The refuse-all registry is the `domain/` contract object (L191 supersedes "from `tools/permits.py`"). Exactly three exempt methods (`test_exactly_three_methods_take_no_permit`). Permit table: no / used / other action / other run / other hash, with zero Docker calls and zero manager calls. Import walk covers builder, manager, runner and materialiser. Mutation "permit" (consume skipped): 11 tests failed. | none |
| S10 Worktrees | Checked | Code reading of `worktree.py` and `materialise.py`. Grammar from `domain/`, exactly one commit (ambiguity check), `--end-of-options`, peeled to a commit; a tree ID peeled to a tree and compared. Exact bytes and modes; `.git` in any case plus HFS/NTFS spellings; `..`, `/`, empty and control characters refused; `O_NOFOLLOW`/`O_EXCL` per component; symlinks and gitlinks refused with reasons; `release` uses `rmtree(dir_fd=…)` with `avoids_symlink_attacks`. Mutation "dotgit" (`is_dot_git` → False): 18 tests failed. Probes C and D. | R1b-01, R1b-02, R1b-07 |
| S11 Host git | Checked | Code reading of all of `hostgit.py`. `HARDENING_ARGS` has every L131 item; `--no-ext-diff --no-textconv` on diff, show and log; the environment is replaced; the working directory is the runner's empty `cwd/`; explicit `--git-dir` everywhere; floor 2.32; `--upload-pack`/`--receive-pack` carry the hardening to the other repository. Mirror: `clone --bare --no-local --no-hardlinks --template=` with `protocol.file.allow=always` only; `fetch` under the same rule; mirror path fixed. The run's git directory borrows the mirror through `alternates` (O_EXCL\|O_NOFOLLOW) and is re-checked byte for byte. Canary, origin and mutation tests read. Mutation "nolocal" (drops `--no-local --no-hardlinks`): 2 tests failed (the corrupt-source tests). Probe A/B. | R1b-04, R1b-06 |
| S14 Facts, not decisions | Checked | `grep -rn -i "escalat\|taint\|deny\|Outcome\.\|end_run\|RunState\|EventSink\|emit(\|write_event"` over `sandbox/*.py` and `hostgit.py` found only result fields and comments. The sandbox never engages the kill flag (`grep "engage(\|\.set()"` hits only the runner's private deadline event). Errors are typed facts. | none |
| S15 Tests | Partly checked | Present: ESC-01…08 (`docker`), ESC-09 (no marker, skipped only without a Docker CLI), the NET-01 sandbox part, K11, K12 (simulated, R1b-08), K13 (three), the permit table, "unknown answers alive" (daemon-down branch only, R1b-03), mount-source refusals, the builder import walk, the log-driver/LogPath and 1 GiB test (the disk figure is printed as information), the exact environment test, `/dev/shm`. The suites ran rather than skipped on this Docker host, against the image built by `build_image` (`sha256:d56df5b6…`), under the host-wide lock, with a per-session instance ID. Fake secrets come from `secrets.token_hex` at runtime. Four of five mutants were caught. The full non-docker suite result is listed below. | R1b-03, R1b-04, R1b-08 |
| Out of my items (R1a: S1-S7, S12, S13) | Not checked in depth | Only glanced at: the Dockerfile is pinned by digest and uses `pip --require-hashes --only-binary :all:`; `check_mount_source` and `forbidden_mount_roots` exist. | none |

## Commands run (real output, shortened, never edited)

```
$ date -u   ->  Fri Nov 27 08:23:05 PM UTC 2026
$ git rev-parse HEAD   ->  1d3f4f21d5097786c9bd2e4daf2ad13d76e92c74
$ test ! -e .env && echo NO_ENV_FILE   ->  NO_ENV_FILE
$ git --version   ->  git version 2.53.0
$ docker version --format '{{.Server.Version}}'   ->  29.1.3

$ uv run pytest -q -rs -p no:cacheprovider tests/unit/sandbox tests/unit/test_hostgit.py
281 passed in 23.19s

$ uv run pytest -q -m docker -rs -p no:cacheprovider tests/integration/sandbox
waiting for the host-wide docker test lock /home/es/.cache/sentinel/docker-tests.lock
docker test session instance ID: 6110ee53a3518c4e38c2e80bb69a5915
sandbox image ID: sha256:d56df5b668a9f1687067c1da4c37df9aa98f8588180bfb587cc594943660ed29
....................docker test session sweep: removed 0, remaining 0
20 passed, 1 deselected in 178.98s (0:02:58)

$ docker ps -a --filter label=sentinel.instance=6110ee53a3518c4e38c2e80bb69a5915 --format '{{.ID}} {{.Status}}'
(no output; exit=0)

$ bash p2/r1b_scripts/run_mutants.sh <worktree>   (each: uv run pytest -q -p r1b_mutants tests/unit/sandbox)
dotgit: 18 failed, 184 passed in 19.11s
permit: 11 failed, 191 passed in 19.13s
nolocal: 2 failed, 200 passed in 18.65s
instance: 3 failed, 199 passed in 19.45s
unknown: 202 passed in 19.58s

$ uv run pytest -q -rs -p no:cacheprovider -m "not docker"
SKIPPED [1] tests/e2e/test_llm_live.py:83: LIVE-01 not run: no ANTHROPIC_API_KEY in .env (a worktree has no .env)
2065 passed, 1 skipped, 25 deselected in 64.03s (0:01:04)
$ uv run ruff check .
All checks passed!

$ git status --short   ->  (empty)      $ git rev-parse HEAD  ->  1d3f4f21d5097786c9bd2e4daf2ad13d76e92c74
$ date -u   ->  Fri Nov 27 08:38:09 PM UTC 2026
```

## Three largest risks

1. A bare-repository-shaped directory in a hostile tree becomes host-side code execution the moment an operator, or a git-aware prompt, runs git in a kept worktree (R1b-01).
2. Concurrent sandbox commands of one run kill each other, and the victim's exit 137 is reported as a plain result, which corrupts V2/V3 evidence (R1b-05).
3. Fail-closed paths covered by a test of only one branch (R1b-03) or by a fake that does not match the real collaborator (R1b-02): a regression in either would pass CI.

## Tests I wish existed

- A materialiser test that refuses an embedded bare repository (`HEAD`+`objects`+`refs`, and `HEAD`+`commondir`).
- A manager test for `revision=None` (the default branch) with no fake.
- A run query where `version` succeeds and `ps` fails or times out, expecting "alive".
- Mutation layers for `HOME` (global attributes), `--no-replace-objects` and `--literal-pathspecs`.
- Two concurrent `run` calls for one run ID.
- A real `kill -9` of a supervising process, followed by `reap_startup()` (K12).
- A kill-report test that lists the kept worktree.

## Re-check of R1b-01 and R1b-02 (16 L-K9 pattern: same reviewer, given only the findings and the fix)

- Fix: branch `origin/p1/P2-12b-fix-05b`, commit `879c671813013a067d1256b6922e305c194a1b61`, based on main `9a50047` (`git merge-base --is-ancestor 9a50047 879c671` → true). Started `Fri Nov 27 08:50:05 PM UTC 2026`.
- I reviewed `git diff 9a50047..879c671`: `materialise.py` (+43), `worktree.py` (+53) and three test files. I did not read the author's notes.
- My original worktree no longer existed. I did not switch the main checkout, which is on `main`, clean, and in use by another session. Instead I read the diff from it (a read-only `git fetch origin` and `git diff`) and exported the commit with `git archive 879c671 | tar -x` into the scratchpad (`p2/r1b_recheck/tree_879c671`, no `.env`: `NO_ENV_FILE`). I then ran `uv sync --offline` there.
- No Docker objects were created; none were needed.

### R1b-01: fixed (confirmed)
`plan_tree` now refuses every tree directory for which `looks_like_git_dir` holds: a `HEAD` beside `objects`, `refs`, `commondir` or `config`, with names folded for case, HFS-ignorable code points and trailing dots/spaces. The refusal reason is `embedded_git_dir`. This is a superset of git's own `is_git_directory` test (HEAD plus objects+refs, or HEAD plus commondir). It runs at every level, the root included, and applies to `prepare_from_revision` and `prepare_from_tree` alike. The model cannot recreate the shape in the live worktree: POL-04 limits new files to `<test_dir>/test_sentinel_*.py`, and `edit_source` creates nothing.

Checked by (probe `p2/r1b_scripts/recheck_879c671.py`: the real `WorktreeManager.prepare_from_revision` on hostile sources with a planted `core.fsmonitor` hook; then plain operator `git status` in every accepted worktree):
```
PASS 01 original evil/ shape: refused:embedded_git_dir; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 02 shape at the worktree root: refused:embedded_git_dir; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 03 nested a/b/c/d/evil: refused:embedded_git_dir; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 04 case variants head/Config/OBJECTS/Refs: refused:embedded_git_dir; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 05 trailing dot/space HEAD. objects : refused:embedded_git_dir; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 06 HFS-ignorable H‌EAD: refused:embedded_git_dir; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 07 commondir: evil/{HEAD,commondir} + common/{config,objects,refs}: refused:embedded_git_dir; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 08 packed-refs + objects + refs (no config): refused:embedded_git_dir; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 09 HEAD as an executable file + refs only: refused:embedded_git_dir; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 10 gitfile '.git' pointing elsewhere: refused:clone_failed; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 10 gitfile '.GIT' pointing elsewhere: refused:clone_failed; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 10 gitfile '.git.' pointing elsewhere: refused:clone_failed; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 10 gitfile '.git ' pointing elsewhere: refused:clone_failed; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 10 gitfile 'git~1' pointing elsewhere: refused:clone_failed; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 10 gitfile '.g‌it' pointing elsewhere: refused:clone_failed; written=[]; run_git_dir=False; operator_git=[]; marker=False
PASS 11 lone HEAD file: accepted; written=[...wt-rev-65b9b80bdf00821f/docs]; run_git_dir=True; operator_git=['.:128', 'docs:128']; marker=False
PASS 12 HEAD + packed-refs only (git needs objects+refs): accepted; ...; operator_git=['.:128', 'evil:128']; marker=False
PASS 13 config/ dir and objects/ dir, no HEAD: accepted; ...; operator_git=['.:128', 'config:128']; marker=False
```
Variant 10: a `.git` gitfile, in any of these spellings, is refused even before the materialiser, by the mirror clone's `transfer.fsckObjects` (`clone_failed`). The materialiser's own `dot_git` refusal remains the second layer, for example for `prepare_from_tree`. In variants 11 to 13 the legitimate trees still materialise, and operator git there finds no repository (exit 128).

### R1b-02: fixed (confirmed)
`revision=None` now resolves `refs/heads/<default_branch>`. The configured name is first checked against a plain branch-name grammar (no `~ ^ : @{`, no leading `-`, no `..`, no component ending in `.` or `.lock`, at most ten components). Resolution goes through `HostGit.resolve_commit`, which applies its code-ref check, `--end-of-options` and `^{commit}`. A refused name creates no mirror.

Checked by (same probe, the real manager, with every git call recorded at `hostgit._popen`):
```
R2 default_branch='main': base_commit==head True; rev-parse argv tail=['--end-of-options', 'refs/heads/main^{commit}']; all calls hardened=True; calls=7
R2 default_branch='release/x-1.0': base_commit==head True; rev-parse argv tail=['--end-of-options', 'refs/heads/release/x-1.0^{commit}']; all calls hardened=True; calls=7
R2 bad default_branch='main~1': refused invalid_default_branch; mirror created=False
R2 bad default_branch='-x': refused invalid_default_branch; mirror created=False
R2 bad default_branch='a..b': refused invalid_default_branch; mirror created=False
R2 bad default_branch='x.lock': refused invalid_default_branch; mirror created=False
R2 bad default_branch='refs/heads/../x': refused invalid_default_branch; mirror created=False
R2 bad default_branch='a b': refused invalid_default_branch; mirror created=False
R2 bad default_branch='HEAD@{1}': refused invalid_default_branch; mirror created=False
R2 bad default_branch='a:b': refused invalid_default_branch; mirror created=False
```
The fix adds tests against the **real** manager for `revision=None`: the default branch, a name with a slash, a missing branch, and refused names. It also adds an embedded-git-dir regression test with a positive control.

### Tests on the fix commit (export of 879c671)
```
$ uv run --offline pytest -q -p no:cacheprovider tests/unit/sandbox tests/unit/test_hostgit.py
311 passed in 25.08s
$ uv run --offline ruff check .
All checks passed!
```
(The `docker` suite was not re-run. The diff touches only `materialise.py`, `worktree.py` and unit tests; the launch, supervision and kill code is unchanged.)

### New problems introduced by the fix
- None blocking.
- **R1b-10, LOW** (`materialise.py`, `_GIT_DIR_MARKERS` includes `config`): `HEAD` beside `config` alone is refused, although git's discovery needs objects+refs or commondir as well. A legitimate repository with a `HEAD` file next to a `config/` directory now ends the run ERROR. This is a deliberate fail-closed superset with no safety effect. Keep it, or narrow the set to git's own test plus `commondir`, and list it as a v1 limitation for P6-01 with L123.

### Re-check verdict
**MERGE.** R1b-01 and R1b-02 are fixed. I found no new blocking problem.
