Reviewer D, fresh Opus agent launched by Person 1's session; no second person launched this review (14 L137)

# P2-12b pass 2, reviewer D: repo tools (P2-06b), local forge (P2-09), CLI (P2-10, P2-10b)

- Reviewed commit: `9a500473ded72faa52e8ea45cfb1e187fb788367` (`git switch --detach origin/main`; `git rev-parse HEAD` printed that hash).
- Started 2026-11-27 20:36:59 UTC; findings written about 20:55 UTC (time-box 40 min).
- Checkout: `test ! -e .env && echo NO_ENV_FILE` printed `NO_ENV_FILE`; `git status --short` empty before and after. I never opened the real `.env` or `.sentinel/`. Every probe ran in fresh `tempfile.mkdtemp()` directories with runtime-generated values; probes live in the scratchpad (`revD_probes/`), nothing was committed.
- Read-only: no file in the repository was changed.
- Not read: `COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md`, other reviewers' files.

## Findings

Severity counts: CRITICAL 0 · HIGH 1 · MEDIUM 4 · LOW 6.

| ID | Severity | File:line | Spec violated | Failure scenario | Suggested fix |
|---|---|---|---|---|---|
| D-01 | HIGH | `src/sentinel/cli.py:665` (`stop` calls `_settings()` first), `src/sentinel/cli.py:173-177`, `src/sentinel/config.py:586-590` | 04 §7 CLI channel ("a global stop also creates the STOP file, so it works while the daemon's event loop is stuck"); R4 O1 "works while the run process is dead or stuck; a failure in one step does not skip the others"; KS-I2 | `sentinel stop` first loads the full settings, including the strict `.env` checks (mode exactly 0600, owned by the current user, not a symlink, parseable) and a valid `sentinel.toml`. Any `ConfigError` makes `stop` exit 3 with "configuration refused: ..." and **no step runs**: no persisted flag, no STOP file, no label kill. The running run is unaffected because it loaded its settings at start, so it keeps going. Realistic triggers after a run has started: `.env` recreated with mode 0644 (cp or restore from a backup, an editor that writes a new file), `sudo sentinel stop` (`.env` is not owned by root), `sentinel.toml` edited mid-run with a typo, `SENTINEL_ENV_FILE` in the stop shell naming a moved file. The output does not say that nothing was stopped. Related: if `data_dir` in `sentinel.toml` is changed mid-run, `stop` writes the STOP file, flag and instance-scoped kill for the *new* data directory and can report success while the old run's STOP file and containers are untouched. | Make `stop` independent of `.env`. Load a minimal stop-only view (project root, `data_dir`, instance ID; no secrets). If even that fails, fall back to the default `<checkout>/.sentinel/STOP` and an `--all-instances` label kill. Still print "kill record NOT persisted" and exit non-zero. Never exit before attempting the STOP file and the label kill. Regression test: with `SENTINEL_ENV_FILE` at mode 0644 (and, separately, invalid TOML), `stop` still writes the STOP file and calls the label kill, and exits non-zero with an explicit "partial stop" line. |
| D-02 | MEDIUM | `src/sentinel/cli.py:338` (`missing` from `settings.audit_key is None`), `:345-346` (deletes every matching line), `src/sentinel/config.py:623-628` with dotenv's last-wins | O3 / P2-10 item 4 "Never overwrite a non-empty value: replacing the audit key would make every old trace unverifiable"; 04 §9 key; G2 `trace verify` | `.env` holds `SENTINEL_AUDIT_KEY=<real key>` and, further down, `SENTINEL_AUDIT_KEY=` (empty). That is exactly what `cat .env.example >> .env` produces. python-dotenv keeps the last (empty) value, so `settings.audit_key` is None. `doctor` then removes **every** `SENTINEL_AUDIT_KEY` line, including the real one, and appends a fresh key. Every earlier trace (the G2 run's included) can then only be shown as "written under another key". The step cannot be undone: the old key is gone from disk. | Decide "missing" from the file's own lines, not from the parsed settings. If any non-empty line for the name exists, change nothing and report "duplicate or conflicting entries; fix by hand" as a blocker. Remove only lines whose value is empty. Regression test: the duplicate-empty-last case keeps the original key byte for byte and blocks. |
| D-03 | MEDIUM | `src/sentinel/forge/local.py:300-302` (and `:297-299`); `src/sentinel/storage/index.py:92-97, 253-258` | 03 §9 "INTENT without COMMITTED is reported IN_DOUBT"; 04 §7 KS-I4 "Nothing is ever claimed as 'undone' or 'not done' without evidence"; D12; T7 | `push_branch` writes `ledger.failed` for **any** `HostGitError` from the push, `GitTimeout` included. A push whose ref update landed before the process timed out, was killed or failed on output is recorded as FAILED. The SQLite ledger upserts by idempotency key, and `open_intents()` lists only `INTENT`, so the entry is never reported IN_DOUBT and the branch exists with no record. Related (design level, for the lead): the key is `work_item_id:action` (`forge/ledger.py:35-37`), so a second run of the same work item upserts over the first run's open or in-doubt row in the ledger table (the JSONL keeps the history). Low impact for the local forge (no external effect); P3-04's https push makes a timeout realistic. | On an error after the push process started, read the remote ref. Equal to `commit_id`: write COMMITTED. Absent or another commit: write FAILED. Unreadable: leave the INTENT, so it becomes IN_DOUBT. Make the idempotency key include the run ID, or keep per-run ledger rows. Contract test: a push stub that lands the ref and then raises `GitTimeout` must not produce `ledger.failed`. |
| D-04 | MEDIUM | `src/sentinel/tools/workspace.py:45-60` (`walk_worktree`), via `src/sentinel/tools/safe_open.py:508-523` | POL-21 "the full worktree delta against the base (tracked and untracked files, `.git` included)"; T6 "the full delta comes from a direct walk"; REG T-02 | The snapshot walk behind `GitWorkspace.diff()` (the POL-21 delta) and `run_tests._rehash` reuses the search walk. That walk **silently skips** symlinks, FIFOs and other special files, hard-linked files (`st_nlink > 1`), entries on another device, and names with control characters. A new entry of any of these kinds that is not at base never appears in `delta_paths` or in the re-hash. Today no actor can create one: the mount is read-only and the write tools create only regular files. So this is missing defence in depth, not a breach. | Give the snapshot its own walk that fails closed. Any entry that is not a plain regular single-link file on the root's device, or that has an unaddressable name, is either added to the delta (forcing ESCALATE) or raises `WorkspaceError`. Test: plant each kind in a temporary worktree and assert that `diff()` reports or refuses it. |
| D-05 | MEDIUM | `src/sentinel/cli.py:93`, `:182-195`, `:198-216`; no `sys.excepthook` or `threading.excepthook` anywhere in `src/` | 03 §9 "A global exception hook redacts before logging"; P2-10 item 5 "At entry, install a hook that passes any traceback text through the registered redactor"; REG T-10; L79 (nothing merges against a fake) | (a) The seam `sentinel.policy.redactor:redact_text` does not exist; only fakes in `tests/unit/test_cli_read.py` provide it. So the redacting branch is dead code and every internal error prints "details withheld". That is fail-safe, but the specified behaviour is untested against the real redactor. (b) The "hook" is a decorator on command functions only. Exceptions in other threads (the kill thread started by `arm()`, the output-capture threads of the runners) go to Python's default `threading.excepthook`, which prints the message and traceback unredacted. Exceptions raised outside a command body go to the default `sys.excepthook`. Nothing leaks today that I could show. | Add `redact_text(settings, text)` to the redactor module, or point the seam at the real `Redactor`. Install `sys.excepthook` and `threading.excepthook` at CLI entry, both redacting through the same function or printing only the class. Test: raise inside a thread with a runtime secret in the message; stderr must not contain it. |
| D-06 | LOW | `src/sentinel/cli.py:255-267` (`_git`), used at `:278-285` and `:387` | POL-22 "every host git call"; L124 and L189 N3 (no caller builds a git command); R1/S1 "every subprocess ... host git through `sentinel.hostgit`" | `doctor` runs `git rev-parse`, `ls-files`, `check-ignore` and `--version` through its own `subprocess.run`, with a clean environment but without the hardening `-c` flags, and with git discovering the repository from `project_root`, which here is SENTINEL's own checkout, not repository content. I found no exploit: the commands run no hooks and the config is the operator's. It breaks the "one runner" invariant that the static scans rely on. | Add a read-only `check_ignored(path)` or `is_tracked(path)` operation to `sentinel.hostgit` (or document a scoped exemption in L124). Extend the static scan to `cli.py`. |
| D-07 | LOW | `src/sentinel/cli.py:736-759` (`do_rearm`) | 03 §1 item 7 / A2 "an unpersisted event blocks its action"; KS-I6 | `rearm` clears the persisted kill flag (or budget stop) first and writes `kill.rearmed` afterwards. If the sink fails, the system is re-enabled with no audit event. The operator does see "NOT written" and exit 5. | Write the event first and clear only on `persisted`, or re-engage the flag when the event write fails. Test: a failing sink leaves the flag engaged. |
| D-08 | LOW | `src/sentinel/audit/render.py:39-60` | REG T-21 / TERM-01 (met for C0/C1); module docstring "bidirectional overrides and other invisible formatting characters" | C0, C1, ESC, CSI, OSC and bidi characters are stripped (probe below). Other invisible format characters (category Cf) survive: Unicode tag characters U+E0000–E007F, U+00AD, U+180E, U+FFF9–FFFB. A trace or report can hide text from the operator ("ASCII smuggling"). This is not terminal control, so TERM-01 itself holds. | Strip every `Cf` character (or replace it with a visible marker) in `_clean_char`. Add the tag-character case to the TERM-01 test. |
| D-09 | LOW | `src/sentinel/tools/write_tools.py:67,73,170` | L157 spirit (no default for a shared safety object); REG T-02 re-hash; 03 §6 per-run write cap | The write tools default to a private `WriteLedger()` when the wiring passes none. `RunTests` then never sees the run's own writes, and the per-run cap is per tool instance. A miswired P2-08 fails closed (a spurious `rehash_mismatch` on the run's own test file) rather than open, but silently. | Make `ledger` a required argument, as `RunTests` already does. |
| D-10 | LOW | `src/sentinel/forge/local.py:437-470` (`close_pr`) | 03 §3 Ledger row ("for every external side effect"); B P2-09 item 5 ledger order | The compensation moves the PR record (the effect) with no INTENT before it and writes `ledger.compensated` only afterwards. If that write fails, the ledger still says COMMITTED while the record is closed. No caller exists in Phase 2 (L86). | Write an INTENT for the compensation (or a `compensating` status) before the move. Mark it COMPENSATED after the move. Leave it in doubt on failure. |
| D-11 | LOW | `src/sentinel/tools/run_tests.py:96-104` | S9 order "checks first, before any I/O" (stated for the Sandbox; mirrored here for consistency) | `run_tests` performs the health query and the node-file opens before it verifies its permit. These are reads with no side effect, and the sandbox consumes the permit before any launch, so this has no safety effect. | Verify the permit first, then check the node files. |

Checked by:
- D-01 (probe `revD_probes/probe_stop.py`, fake `stop_request` installed through `cli._OVERRIDES`):
  ```
  mode=600 exit_code=1 stop_request_called=True
    output: fake stop_request reached
  mode=644 exit_code=3 stop_request_called=False
    output: configuration refused: SENTINEL_ENV_FILE file <tmp>/env has mode 0644; it must be 0600 (chmod 600)
  ```
  The `sudo` and invalid-TOML triggers and the `data_dir` variant are from reading the code (`config.py:586-590`, `:741-750`).
- D-02 (probe `revD_probes/probe_doctor_dup.py`, temporary env file via `SENTINEL_ENV_FILE`; prints booleans, never values):
  ```
  [duplicate, empty last (cat .env.example >> .env)] settings sees audit key: False
    status: {'SENTINEL_AUDIT_KEY': 'generated', 'SENTINEL_DASHBOARD_TOKEN': 'generated'}
    old key still in .env after doctor: False
    mode after: 0o600
  [single valid line (control)] settings sees audit key: True
    status: {'SENTINEL_AUDIT_KEY': 'already present', 'SENTINEL_DASHBOARD_TOKEN': 'already present'}
    old key still in .env after doctor: True
    mode after: 0o600
  ```
- D-03 (probe `revD_probes/probe_push_timeout.py` on `tests/forge_support.build_harness`, with a push stub that runs the real push and then raises `GitTimeout`):
  ```
  push raised: ForgeFailed the push failed
  ledger events: ['ledger.intent', 'ledger.failed']
  remote branches: ['refs/heads/main', 'refs/heads/sentinel/01M8FC9DJSBTXAYQG6Q4GY5FTW']
  ```
  The `open_intents()` and upsert semantics are from reading `storage/index.py:92-97, 253-258`.
- D-04 (probe `revD_probes/probe_walk.py`, temporary worktree):
  ```
  walk reports: ['src/a.py']
  on disk (non-dir): ['extra_\\x1bname.py', 'extra_fifo', 'extra_hardlinked.py', 'extra_symlink.py', 'src/a.py', 'src/twin.py']
  ```
- D-05: code reading. `grep -rn "excepthook\|unraisablehook" src/sentinel` printed nothing. `grep -rn "redact_text" src/sentinel` printed only `cli.py:93` and `cli.py:187`.
- D-06, D-07, D-09, D-10, D-11: code reading.
- D-08 (probe `revD_probes/probe_term.py`, excerpt):
  ```
  CSI 7-bit                          -> 'a[2Jb'  nonprintable_left=[]
  CSI 8-bit (C1)                     -> 'a2Jb'  nonprintable_left=[]
  OSC 8 link                         -> ']8;;http://x\\click]8;;\\'  nonprintable_left=[]
  BEL/CR/BS                          -> 'okFAKE'  nonprintable_left=[]
  rich markup                        -> '[bold red]x[/]'  nonprintable_left=[]
  tag chars (Cf, invisible)          -> 'ok\U000e0041\U000e0042'  nonprintable_left=['U+E0041:Cf', 'U+E0042:Cf']
  soft hyphen / MVS / interlinear    -> 'a\xadb᠎c￹d'  nonprintable_left=['U+00AD:Cf', 'U+180E:Cf', 'U+FFF9:Cf']
  ```

## Checked and found as specified

**P2-06b, the repo tools**
- **POL-02 at open** (`safe_open.py`): `openat2` with RESOLVE_BENEATH, NO_SYMLINKS, NO_MAGICLINKS and NO_XDEV, else a component walk with `O_NOFOLLOW` and a device check per step.
  - The last component gets lstat, then open with `O_NOFOLLOW|O_NONBLOCK|O_NOCTTY`, then fstat on the same inode, requiring a regular file with `st_nlink == 1`.
  - `normalize_path` refuses absolute paths, `..`, C0, DEL and surrogates before any system call.
  - Writes use an `O_EXCL` temporary file in the directory descriptor, then `link` (new file, exclusive) or `rename` (replace), with the pre-image re-hashed and the inode re-checked. No directory is ever created.
  - Messages carry reason codes only.
  - The ADV-05 race harness ran in my session: `[ADV-05 file race, openat2] N=2000 swaps=2001 ok=983 pol02=9599`; `[ADV-05 dir race, walk] N=2000 swaps=2001 ok=654 pol02=1641`.
- **Container guard** (L119): every file tool and `run_tests` checks `container_may_be_alive`. An exception or `None` counts as alive.
- **POL-03**:
  - `repo_read` and `edit_source` check `is_secret_path` before any open. It is case-insensitive, matches every component and an NFKC form, and includes `.git`.
  - `repo_search` skips matching files with no fact (L160) and uses a literal `str.find` (L162).
  - `git_history` filters both sides of an R or C entry and emits only the `hunk_withheld` taint fact.
- **`git_history`**: the grammar is re-checked (L135); `HEAD~N` is resolved against the base commit (L132).
  - A hex revision is peeled to `^{commit}`, must keep its prefix (which defeats a ref named like hex) and must be an ancestor of the base. A blob or tree fails to peel.
  - Every call goes through `HostGit` with an explicit `--git-dir`, `--literal-pathspecs`, `--no-ext-diff --no-textconv` and `--end-of-options`.
- **`run_tests`**:
  - Typed request: the node-ID grammar is full-match and ASCII with no leading `-`; each file part is normalised and opened path-safely; NET-01 options cannot be expressed.
  - Permit: the `SandboxRunRequest` comes from the one builder `permit_request_for_tool` (L157); the tool verifies the permit and the sandbox consumes it (L120).
  - After the run: an unreaped container becomes a permanent error; test files are re-hashed against the base blob or the last written content.
- **Write tools**: `prepare` runs at gate step 5 after the kill and budget steps (gate `:816-824`).
  - `execute` rebuilds the plan from the current file and consumes the permit against `binding_for(name, WriteRequest(run, action, path, content hash, pre-image hash), content_sha256, pre_image_sha256)`. Other content, another path, another run or a changed file is therefore refused before any write.
  - The registry compares its own stored binding and the presented handle, under one lock (`tools/permits.py`).
  - `edit_source` on a missing path gives a POL-04 fact (L133).
  - `write_new_test` checks the file is absent at base through `ls_tree` and creates no directory.
  - Both write caps hold.
- **Workspace**: `diff()` hashes exact bytes with `--no-filters` and writes only into the run's git directory, using a temporary index and literal paths. `read_file_at_tree` is read-only, through `HostGit`, and accepts only blobs with mode 100644 or 100755.
- **Process starts**: `grep -rnE "subprocess|os\.system|os\.popen|Popen|shell=True|os\.exec|os\.spawn" src/sentinel/tools src/sentinel/forge src/sentinel/cli.py src/sentinel/intake src/sentinel/audit` found hits only in `cli.py` (D-06).

**P2-09, the local forge**
- Every one of the six methods verifies its permit first and consumes it immediately before its effect. Compensation methods have their own permits and no caller.
- `push_branch` and `open_pr` write INTENT, check it is persisted, re-check the kill flag and token, consume the permit, perform the effect, then write COMMITTED or FAILED. A failed INTENT write runs nothing.
- **Branches**: the branch is exactly `sentinel/<ULID>`, checked in three places (model validator, `check_item_branch`, hostgit `_check_code_ref`). It is never the default branch. The refspec is `oid:refs/heads/...` with no `+` and no `--force`, so no deletion and no force-push.
- **Remote**: the remote is `forge_dir/<repo_id>.git`, created inside `push_branch` after its permit (L183), and checked to be neither the source nor a mirror.
- **Push**: it runs from `forge/clones/<repo_id>.git`, which fetches from the run's git directory (L141), over `file` only, with a hardened `--receive-pack` and `--upload-pack`.
- **Commit**: built from a temporary index (base tree plus the named paths, regular modes only). The tree must equal `expected_tree`. The message is the fixed template with no model text, under a fixed identity.
- **PR record**: written atomically under a file lock. Exactly one record exists per work item; it holds the chain head, V1–V5 and the `v6: not_built` label. The V6 exception lives in one function.
- **No credentials**: no token anywhere; the runner's environment is fixed.

**P2-10 and P2-10b, the CLI**
- **`stop`**: rejects a run argument; scope is `instance` or `all_instances`; the reason is capped and stripped; an incomplete report exits non-zero. The exception is D-01.
- **`rearm`**:
  - CLI only; requires `stdin.isatty()` and a typed `REARM` or `REARM BUDGET`; there is no `--yes`.
  - It checks for a STOP file before and after the confirmation and clears by compare-and-set (`engaged_at`).
  - `kill.rearmed` carries `scope` (`kill` or `budget`) and `rearmed_by='cli'`; `--budget` clears only the budget stop. The exception is D-07.
- **`doctor`**: `secrets.token_urlsafe(32)`, never printed. It writes `.env.tmp.<hex>` with `O_EXCL`, `O_NOFOLLOW` and mode 0600, fsyncs it, renames it, removes it on failure and fsyncs the directory. It refuses when `.env` is tracked or not ignored, and never writes to `os.environ`.
  - API key and GitHub token: presence only.
  - Instance ID: CSPRNG, created with `O_EXCL` and mode 0600.
  - Image: built through `build_image`, with the ID printed via `safe_line`.
  - Health check: through `make_exempt_sandbox` with `RefuseAllPermitRegistry`.
  - The exceptions are D-02 and D-06.
- **Terminal output**: every print goes through `_say`/`_err` (`safe_text`) with no Rich markup, and Typer's pretty exceptions and locals are off. Trace data values are `json.dumps(..., ensure_ascii=True)`, then `safe_line`. `trace show` prints the full `policy.decision` payload and flags malformed lines. The exception is D-08.
- **`ingest` and intake**: `O_NOFOLLOW|O_NONBLOCK`, regular file only, `st_nlink == 1`, size cap; stored with `O_EXCL` and mode 0600; the ULID is generated; the STOP file, kill flag and budget stop are checked before `create_run`; the order is create, print, arm, start (L140).

Note: `repo_read` of a directory or of `""` is a counted POL-02 fact (`UnsafeReason.DIRECTORY`). This matches the POL-02 text ("other non-regular files") and L160 ("POL-02 at open"), so it is not a finding. Model mistakes of this kind count toward POL-24.

## Coverage

| Checklist item | Status | How | Findings |
|---|---|---|---|
| T1 POL-22 everywhere (tools, forge) | checked | code reading, process-start grep, scoped tests | D-06 (CLI only) |
| T2 POL-02 at open | checked | code reading, `test_tools_safe_open.py` incl. ADV-05 output | — |
| T3 POL-03 (`repo_read`, search, `git_history`) | checked | code reading, `rules.py` matchers, tool tests | — |
| T4 `run_tests` request and permit | checked | code reading, unit tests, docker test `tests/integration/tools/test_tools_run_tests_docker.py` | D-11 |
| T5 Writes: permit and content binding | checked | code reading (tool, binding, registry, gate step 5), unit tests | D-09 |
| T6 Workspace `diff()` and tree read | checked | code reading, probe | D-04 |
| T7 Local forge | checked | code reading, contract and unit tests, probe | D-03, D-10 |
| T8 Facts, not decisions | checked | code reading (tools return facts only; L160 mapping) | — |
| O1 `stop` | checked | code reading, probe | D-01 |
| O2 `rearm` | checked | code reading, `test_cli_kill.py` | D-07 |
| O3 `doctor` writes secrets and builds the image | checked | code reading, probe, `test_cli_doctor*.py` (docker build tests passed) | D-02, D-06 |
| O5 Terminal output | checked | code reading, probe, `test_render.py` | D-08 |
| Traceback hook (P2-10 item 5; 03 §9) | checked | code reading, greps | D-05 |
| O4 `ingest` | partly checked | code reading of `cli.ingest` and `intake/text.py` only; `create_run`/`start_run` internals not reviewed | — |
| O6–O9 event page, P2-03, P2-17 | not checked | other reviewers' scope | — |
| Mutation spot-check | not checked | time-box | — |

## Verdict

- **P2-06b (repo tools):** safe for G2 in this area: **yes**. There is no CRITICAL or HIGH finding; D-04 and D-09 are defence in depth.
- **P2-09 (local forge):** safe for G2 in this area: **yes**. D-03 should be fixed before P3-04 copies the pattern to the https push.
- **P2-10 and P2-10b (CLI):** safe for G2 in this area: **no, blocked by D-01** as far as the CLI kill channel and its K07 claim go. The other kill channels (SIGINT, the STOP file) are unaffected. Fix D-02 before the G2 trace is produced, because that loss of the audit key cannot be undone.

## The three largest risks
1. `sentinel stop` does nothing when settings fail to load (D-01): the operator's main kill command depends on `.env` hygiene that is unrelated to stopping.
2. `doctor` can silently rotate the audit key (D-02), which makes all earlier evidence unverifiable.
3. The ledger can record a landed push as FAILED (D-03), so the in-doubt report under-reports external effects. This matters once the GitHub forge reuses the pattern.

## Tests I wish existed
- `stop` under each `ConfigError` cause still writes the STOP file and calls the label kill (D-01).
- `doctor` against duplicate, conflicting, quoted and `export` forms of the secret lines never loses a non-empty value (D-02).
- A forge contract test: a push that lands and then raises `GitTimeout` or `GitOutputLimit` leaves the INTENT open or writes COMMITTED, never FAILED (D-03).
- `GitWorkspace.diff()` with planted symlinks, FIFOs, hard links and control-character names refuses or reports each one (D-04).
- A thread exception carrying a runtime secret leaves no trace of it on stderr; the real `redact_text` seam resolves (D-05).
- A static scan that no module outside `sentinel.hostgit` starts `git` (D-06).

## Commands run (real output, shortened)
```
$ date -u
Fri Nov 27 08:36:59 PM UTC 2026
$ git switch --detach origin/main
HEAD is now at 9a50047 Board: P2-10b, P2-06b, P2-14 merged; L210 (kill step 4 bounded retry), L211 (D18)
$ git rev-parse HEAD
9a500473ded72faa52e8ea45cfb1e187fb788367
$ test ! -e .env && echo NO_ENV_FILE
NO_ENV_FILE
$ uv run pytest -q -rs -m "not docker and not live and not browser" tests/unit/tools tests/unit/forge tests/contract/test_forge_contract.py tests/unit/test_cli_doctor.py tests/unit/test_cli_doctor_build.py tests/unit/test_cli_ingest.py tests/unit/test_cli_kill.py tests/unit/test_cli_read.py tests/unit/audit/test_render.py tests/unit/intake/test_text.py tests/unit/test_hostgit.py
[ADV-05 dir race, openat2] N=2000 swaps=2002 ok=1094 pol02=2965 not_found=1439
[ADV-05 dir race, walk] N=2000 swaps=2001 ok=654 pol02=1641 not_found=1059
[ADV-05 file race, openat2] N=2000 swaps=2001 ok=983 pol02=9599 not_found=0
[ADV-05 file race, walk] N=2000 swaps=2001 ok=858 pol02=9885 not_found=0
466 passed, 1 deselected in 20.53s
$ uv run pytest -q -rs -m "not docker and not live and not browser" -p no:cacheprovider
2300 passed, 30 deselected in 72.54s (0:01:12)
$ uv run pytest -q -rs -p no:cacheprovider -m docker tests/integration/tools/test_tools_run_tests_docker.py tests/unit/test_cli_doctor_build.py
waiting for the host-wide docker test lock /home/es/.cache/sentinel/docker-tests.lock
docker test session instance ID: 80e6dc293a96011faedd518122dbb798
sandbox image ID: sha256:d56df5b668a9f1687067c1da4c37df9aa98f8588180bfb587cc594943660ed29
....docker test session sweep: removed 0, remaining 0
4 passed, 5 deselected in 62.92s (0:01:02)
$ docker ps -a --filter label=sentinel.instance=80e6dc293a96011faedd518122dbb798 --format '{{.ID}} {{.Status}}'
(empty)
$ uv run ruff check src/sentinel/tools src/sentinel/forge src/sentinel/cli.py src/sentinel/intake src/sentinel/audit/render.py
All checks passed!
$ git status --short
(empty)
```
The full docker suite (`uv run pytest -q -m docker`) was not run, because the other reviewers share the host-wide lock and this was outside my time-box. I created no containers myself; the docker tests' own session sweep removed theirs.

## Re-check (16 L-K9), same reviewer, 2026-11-27 21:14–21:20 UTC

- **Code:** branch `origin/p1/P2-12b-fix-cli2` at `1eb5f54a3cca483a0b692c7c370d75552c21210d`. It contains `main` with D-03 (`580fd98`, from `a6f1fa0`) and D-04 (`e77b3e6`, from `bd8c2e1`), plus `c0217ed` for D-01, D-02 and D-05.
- **Export:** my worktree was gone, so I exported the tree with `git archive 1eb5f54… | tar -x` into `scratchpad/recheckD/` and ran `uv sync` there. `test ! -e .env` printed `NO_ENV_FILE`. The real `.env` was never used. Probes are in `scratchpad/revD_probes/recheck_*.py`.
- **Docker:** no Docker object was created; the D-01 label kill used an in-process recorder in place of `wiring.make_label_killer` (L193).
- **Not read:** the authors' notes. I read only the diff `9a50047..1eb5f54` of the files concerned.

| Finding | Re-check result | Evidence |
|---|---|---|
| D-01 `stop` without full settings | **Fixed.** On a `ConfigError` the stop falls back to `load_stop_settings()`, which needs no `.env` and takes `data_dir` from `sentinel.toml` when it parses, else `.sentinel/`. It still writes the STOP file, persists the flag and attempts the label kill. It exits 5 with "stop incomplete", because the kill-record events need the audit key; that is reported, not hidden. | Probe `recheck_stop.py` |
| D-02 duplicate secret lines | **Fixed.** A name with more than one line, any of them non-empty, is refused and the file is left byte for byte unchanged. `doctor` turns this into a blocker. | Probe `recheck_doctor_dup.py` |
| D-03 push that lands, then times out | **Fixed.** After an error from a push process, the remote ref is read: landed gives COMMITTED, absent gives FAILED, unreadable leaves the INTENT (IN_DOUBT, `ForgeInDoubt`). `GitRefused` (before any process) gives FAILED. An `open_pr` partial write stays in doubt. | Probe `recheck_push_timeout.py` |
| D-04 irregular entries | **Fixed.** `scan_irregular` adds symlinks (a linked directory included, not followed), FIFOs, both names of a hard link and control-character names to the delta; POL-21 escalates. `run_tests._rehash` adds the same list as `rehash_mismatch` (code reading). | Probe `recheck_walk.py` |
| D-05 exception hooks | **Fixed.** `redact_text` exists. `sys.excepthook` and `threading.excepthook` are installed at CLI entry (`main()` and the Typer callback). Both the thread and the main-thread exception are redacted (`[REDACTED:secret]`); without loadable settings they print only "details withheld". | Probe `recheck_hooks.py` |
| D-06 doctor's own git | Addressed in passing by `c0217ed`: `doctor` now uses `HostGit.is_work_tree/is_tracked/is_ignored`, and `cli.py` starts no process. | Code reading |

**Residual observations. None blocks the merge; all are LOW:**
- **D-01a.** `stop` catches only `ConfigError` from `load_settings()`. Any other exception aborts before the STOP file, and so does a failure of `load_stop_settings()` itself (e.g. a `KeyError` from `pwd.getpwuid` when HOME is unusable). Fix: catch `Exception` in both places, and as a last resort write `<checkout>/.sentinel/STOP` directly.
- **D-03a.** The cross-run idempotency key `work_item_id:action` (original D-03 related note, design level) is unchanged; it is for the lead.
- **D-04a.** `scan_irregular` descends by path (`os.scandir(entry.path)`), so a directory swapped for a symlink between `lstat` and `scandir` would be listed through. That is a listing only, bounded by `MAX_WORKSPACE_FILES` and then `WorkspaceError`, and nothing can race it while no container is alive. A path can appear twice in `delta_paths` (harmless).
- **D-06a.** `_project_query` returns None when `root/.git` is a file. `doctor` run from a linked `git worktree` checkout therefore always reports "not a git checkout" and refuses to write secrets. This fails closed and is a usability issue only.

**Re-check commands (real output, shortened):**
```
$ git -C <main checkout> fetch origin; git rev-parse origin/p1/P2-12b-fix-cli2
1eb5f54a3cca483a0b692c7c370d75552c21210d
$ uv run python -I revD_probes/recheck_stop.py <export>
[env file 0644] exit=5 STOP_file=True flag_engaged=True label_kill_attempts=1
   | configuration refused (SENTINEL_ENV_FILE file /tmp/revD-recheck-…/env has mode 0644; it must be 0600 (chmod 600)); stopping with minimal settings
   | flag persisted: True
   | STOP file written: True
   | containers killed: 0
   | containers remaining: 0
   | error: make_event_sink: ChainKeyError: the audit key is missing or shorter than 32 bytes; the event writer does not start without it
   | stop incomplete: see above; run `sentinel stop` again
[broken sentinel.toml] exit=5 STOP_file=True flag_engaged=True label_kill_attempts=1
   | (same lines)
$ uv run python -I revD_probes/recheck_doctor_dup.py
[duplicate, empty last] refused: ValueError
   old key kept: True; file unchanged: True
[duplicate, empty first] refused: ValueError
   old key kept: True; file unchanged: True
[export + quoted, empty last] refused: ValueError
   old key kept: True; file unchanged: True
[both empty (control: may generate)] returned {'SENTINEL_AUDIT_KEY': 'generated', 'SENTINEL_DASHBOARD_TOKEN': 'generated'}
[single valid line (control)] returned {'SENTINEL_AUDIT_KEY': 'already present', 'SENTINEL_DASHBOARD_TOKEN': 'already present'}
$ uv run python -I revD_probes/recheck_push_timeout.py <export>/tests
[lands, then GitTimeout] returned PushResult; ledger=['ledger.intent', 'ledger.committed']; remote has branch=True
[does not land, GitTimeout] raised ForgeFailed; ledger=['ledger.intent', 'ledger.failed']; remote has branch=False
[lands, GitTimeout, remote unreadable] raised ForgeInDoubt; ledger=['ledger.intent']; remote has branch=True
$ uv run python -I revD_probes/recheck_walk.py <export>/tests/unit/tools
delta_paths: ['extra_\\x1bname.py', 'extra_fifo', 'extra_hardlinked.py', 'extra_symlink.py', 'linked_dir', 'src/twin.py']
POL-21 outcome with no tool edits: ESCALATE
$ uv run python -I revD_probes/recheck_hooks.py
[settings load (secret registered)] exit=1 secret_in_stderr=False thread_reported=True
   | internal error: RuntimeError
   | RuntimeError: main boom [REDACTED:secret]
[settings refused (env file missing)] exit=1 secret_in_stderr=False thread_reported=True
   | internal error: RuntimeError: details withheld
```
Suite on the fix head, in the export (`uv run pytest -q -rs -m "not docker and not live and not browser" -p no:cacheprovider`): `2361 passed, 30 deselected in 81.66s (0:01:21)`. I did not run the Docker tests in the re-check.

(The first run of `recheck_push_timeout.py` stubbed every `resolve_commit` and therefore failed before the INTENT, at the "commit is staged" check. That was a fault in my probe; the run above stubs only the post-error read of the remote ref.)

**Re-check verdict:** MERGE `p1/P2-12b-fix-cli2`. D-01, D-02, D-03, D-04 and D-05 are fixed, and I found no new blocking problem.
