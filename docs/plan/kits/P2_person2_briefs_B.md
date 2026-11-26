# Draft briefs B for Person 2's Phase 2 tasks (P2-03, P2-09, P2-10, P2-17, P2-18) — planning text, no code — drafted 2026-11-27 for review

> **Status.** Planning text only. Nothing here is built or tested. Every hour figure is a planning estimate from 06, not a measurement. The briefs follow the format of the P2-01 brief in 13 §4 and do not repeat the "Shared rules for every brief" of 13 §4 (date check, worktree, SPDX header, one writer for `pyproject.toml`/`config.py`/`sentinel.toml`, no credential-shaped strings, no AI attribution lines, no claim without output). Where the plan files are silent or disagree, the item says "(see OQ-B<n>)" and the question is listed at the end.
>
> **Source tags** as in 13 §1: 00–12 = `docs/plan/`, REG = `docs/reviews/P1-07_resolutions.md`, HO = `HANDOFF_RUTHLER.md`, CL = `CLAUDE.md`, Ln = 13 §2.
>
> **File names are proposals.** L4 makes P2-01 create only empty packages under `src/sentinel/`. The module names below are suggestions; if P2-02 or the owner chooses others, the owner records the real names in the PR description.
>
> **Who runs these.** Person 2's session at kickoff, or Person 1's session under the D15 fallback (11 rule 6). Each brief is self-contained for a fresh `sonnet` subagent in its own worktree.

---

### P2-03 — Storage (SQLite WAL) + event bus + audit writer (Person 2, sonnet; est. 1.5 h; depends on P2-02)

Branch `p2/P2-03` (or `p1/P2-03` under the D15 fallback, 14 §1). Agent: backend engineer (06 P2-03).

1. **Goal and why.**
   - Build the one write path of the system: `EventSink` (the P2-02 interface) behind which every event is written, JSONL first and authoritative, then SQLite state and index, in one synchronous, thread-safe call (06 P2-03; 03 §1 item 5, §10; 04 §9; REG J-12).
   - The same package holds the small durable state that other tasks need: the persisted kill flag, the persisted global budget stop, the UTC-day spend total, and the run, evidence and ledger projections (L29, L35, L46).
   - P2-08, P2-15, P2-16, P2-17 and P2-10 all wait for it (13 §3c, T+4.5 hand-off). A wrong choice here is costly for both people, so follow the P2-02 contract exactly.
2. **Read first.**
   - CL: Hard rules 1–3, Engineering conventions. 13 §2 L2, L4, L5, L6, L20, L25, L26, L29, L35, L46, L48, L61, L63, L64, L68.
   - 13 §4 P2-02 brief: the Event, Run, Evidence, LedgerEntry and KillSwitch rows; the EventSink row; "What Person 2's tasks take from it".
   - 03 §1 (principles 5 and 7), §3.2 (races, "Fail closed", reconciler), §10 (storage, one write path), §11 (`.env`), §14 (layout). 04 §6 (secrets, redaction, "IDs are not entropy hits"), §7 (sequence step 2, KS-I6), §9 (fields, integrity, event types).
   - 05 §1 rules 3, 5, 7, §2, §5 (K14), §5a (ID-01; SEC-01 and AUD-01 are in 05 §5c). REG J-11, J-12, T-08, T-23, T-25.
   - 13 §4 P2-16 brief items 5 and 8: it calls your writer from a thread outside the event loop and wraps it in the 200 ms helper.
3. **Owns** (only these; everything else is read-only). File names are proposals.
   - `src/sentinel/storage/`: schema and migrations, the state store (kill flag, budget stop, day spend, run/evidence/ledger projections), the readers, the rebuild-from-JSONL function.
   - `src/sentinel/audit/`: the event writer, the per-file trace handling (run trace and system trace), the blob store. Not `audit/chain.py`, `audit/verify.py` (P2-17), `audit/render.py` (P2-10) or `audit/replay.py` (P2-18).
   - Tests: `tests/unit/storage/`, `tests/unit/audit/test_writer*.py`, `tests/contract/test_eventsink_contract.py`.
   - Never edit `domain/`, `config.py`, `sentinel.toml`, `pyproject.toml`, `killswitch/`, `policy/`, `cli.py`. Config keys you need (busy timeout, maximum event size, data directory) go in the PR description for the lead (L25).
4. **Content requirements: the write path** (03 §10; 04 §9).
   - **Order for each event.** Validate against the P2-02 Event model → redact (below) → take the trace's exclusive lock → read the head → assign `seq` (per run, gap-free from the first event) and the chain fields → append one canonical JSON line to the JSONL → flush and sync → apply the state change and the index row to SQLite in one transaction → release the lock → return the result. Blobs are written before the event that references them.
   - **Result to the caller.** The EventSink contract says the caller learns whether the event was persisted (P2-02). Return that result with the assigned `seq` and `hash` and a short error class on failure. The caller (the gate) fails closed when the result says "not persisted" (03 §3.1 step 6; 04 §9 "Fail closed"; K14).
   - **Which file.** Run events go to the run's trace. Events with no `run_id` carry `scope: system` and go to the system trace (L68). Both are separate chains with their own gap-free sequence.
   - **Cross-process safety.** The CLI `stop` and `rearm` run as another process (L29) and write system events while a run process may write too. Hold an advisory file lock (OS level) on the trace file for the whole read-head-and-append step, in addition to the in-process lock. SQLite runs in WAL mode with foreign keys on and a busy timeout from config (03 §10).
   - **JSONL wins.** The head used for the next `seq` and `prev_hash` is read from the trace file under the lock, not from memory or SQLite. On open and at startup, if SQLite lags behind the JSONL, replay the missing events into SQLite. If SQLite disagrees with the JSONL in any other way, rebuild SQLite from the JSONL (J-12). The startup reconciler event (`startup.reconciled`, L61) is written by the reconciler, not by you; you expose the catch-up and rebuild functions it calls.
   - **Atomic from the caller's view.** P2-16 wraps the write in a helper thread that gives up after 200 ms (L29). A write whose caller gave up must still finish completely or not at all, in order. It must not leave a half line, a skipped `seq` or a held lock.
   - **Torn tail.** If a crash left a partial last line, the event was never acknowledged. Do not delete bytes silently: move the partial tail to a side file, then continue, and report it through the catch-up function's return value (see OQ-B6).
   - **Closing.** At a terminal state the run's trace is closed and its final head anchored in the SQLite run row (03 §4 "any → terminal"). No new event type is added for this (L61 fixes the list). A write to a closed run is refused with a distinct error class.
   - **Head.** Expose the current `(seq, hash)` per trace, for the PR record (13 §4 P2-02, EventSink row).
5. **Content requirements: redaction hook and chain seam** (L20, L64; 04 §6; REG T-10).
   - **Redaction.** The writer takes the redactor as a constructor argument. It is the P2-06c redactor in production (L64, L57). There is no default and no pass-through: a writer without a redactor refuses to construct. Redact every string in the event (`summary`, `data`, any nested value) and every blob before it is hashed or written. A redactor that raises means the event is not persisted (fail closed).
   - **Tests use fakes.** P2-06c is built in parallel (L57). Use a test double and a secret-shaped string generated at runtime (CL rule 2; 05 §1 rule 7). Never write a credential-shaped literal.
   - **Chain seam.** P2-17 supplies the HMAC chain. Your writer accepts a chain object that fills `prev_hash` and `hash` while the trace lock is held. Until P2-17 merges, the production wiring uses a clearly named "unchained" object that writes an obviously non-HMAC marker, and `trace verify` fails on it; nothing may present such a trace as chained (see OQ-B5; CL rule 3).
   - **Size.** Refuse an event line above the configured maximum with a distinct error class. Large model inputs and outputs belong in blobs by hash (04 §9).
6. **Content requirements: state store, readers and bus** (L29, L35, L46; 03 §10).
   - **Tables** (names are yours; document them): runs (including the head anchor and the closed flag), event index, evidence, ledger, KillSwitch record, global budget stop, day spend per UTC day. `PRAGMA user_version` carries the schema version.
   - **Ledger and evidence as projections.** The writer derives these from `evidence.recorded` and `ledger.*` events, so the event stream stays the one write path. The forge (P2-09) emits events; it does not write tables (see OQ-B1). Provide a read for "ledger entries with INTENT and no COMMITTED", for the reconciler (D12; 04 §7 step 5).
   - **Kill flag and budget stop.** Persist and read the P2-02 KillSwitch record and the global budget stop. A `stop` or `rearm` from another process must be visible to a run process without a restart. Setting the flag writes the record in one transaction and never depends on the event write succeeding (04 §7 step 2).
   - **Day spend.** An atomic add and read per UTC day (L35). The reservation lock itself stays in `llm/`.
   - **Readers for other processes.** Provide: list runs; read a run by ID; events since a `seq` cursor, returned as validated Event objects; the head of a trace. The live page (P2-15) and `status` and `trace show` (P2-10) run in other processes, so an in-process bus is not enough.
   - **In-process bus.** After a commit, hand the event to subscribers through bounded, non-blocking queues. A slow or failing subscriber is dropped and counted; it can never delay or fail the writer (03 §1 principle 5; the live page may also catch up by cursor).
   - **Permissions.** The data directory is created with owner-only permissions. It is never inside a sandbox mount (D13; 04 §6; L6).
7. **Acceptance** (lettered; each is a test).
   - (a) Valid event → one JSONL line, one SQLite index row, a `seq` one higher than before, result says persisted (J-12; 04 §9).
   - (b) Concurrency: many threads and two processes writing the same trace produce a gap-free `seq` with no interleaved lines (03 §10 "thread-safe"; cross-process per L29).
   - (c) JSONL wins: delete the SQLite file, or remove its last rows; the rebuild or catch-up restores it from the JSONL (J-12; 03 §10).
   - (d) Fail closed: with the trace directory read-only, or a disk-full fault injected at the test hook, the result says not persisted and nothing is partly written (K14; 05 §4 fault hooks; 04 §9).
   - (e) Slow writer: a test hook holds the write lock; a caller with a 200 ms wrapper gives up, the write completes in order later, and `seq` stays gap-free (K14 clause; L29).
   - (f) A secret-shaped string generated at runtime and registered with the test redactor appears in no JSONL line, SQLite row or blob (SEC-01, event and blob part; L64). A redactor that raises means not persisted.
   - (g) A writer built without a redactor does not construct (L64).
   - (h) System events (no `run_id`) go to the system trace with `scope: system`, own sequence (L68; 04 §9).
   - (i) A closed run refuses writes; its head anchor is in SQLite (03 §4).
   - (j) Kill flag, budget stop and day spend survive closing and reopening, and are visible from a second process; day spend rolls over at the UTC date change (L29, L35, L46).
   - (k) A partial last line is moved aside, not lost, and the next write continues correctly (see OQ-B6).
   - (l) An invalid event (required field missing, unknown `type`) is refused and is not written (P2-02 Event model; 04 §9).
   - (m) EventSink contract suite: one parametrised suite any later sink must pass (05 §2).
   - (n) WAL mode, foreign keys and busy timeout are asserted on a fresh database (03 §10).
8. **Commands.**
   - `date -u` · `uv run ruff check src/sentinel/storage src/sentinel/audit tests/unit/storage tests/unit/audit`
   - `uv run pytest -q tests/unit/storage tests/unit/audit tests/contract/test_eventsink_contract.py` · `uv run pytest -q` · `uv run pytest -q tests/unit/test_spdx_headers.py`
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - No bypass of the redaction hook, no second write path, no event written by any other module to the JSONL (03 §1 principle 5).
   - No sampling, no network, no Docker needed. Every file you write has the header (13 §4).
   - Never log or print the audit key or any event content outside the data directory. Tests generate keys and secrets at runtime.
   - Stay inside "Owns". P2-17 edits only the chain seam you expose (see OQ-B5).
10. **Required output.** Summary; files changed; the table list with the one-line purpose of each; the real output of item 8; the config keys requested; each stub left for an OQ by number. No claim without output.
11. **After merge (lead).**
    - The lead merges after P2-10 per 13 §3c merge order, runs the full suite and the secret scan, then posts the commit hash.
    - It is the input P2-08 needs (13 §3c, T+4.5) and the start signal for P2-15 and P2-17.
    - The independent review of the writer and the redaction hook is P2-12b second pass (L10); findings in these directories are fixed by Person 2 (L11).

---

### P2-09 — Local forge (bare remote + PR record) + commit/push/PR in PROPOSING with ledger (Person 2, sonnet; est. 1.0 h; depends on P2-02)

Branch `p2/P2-09` (or `p1/P2-09` under the D15 fallback, 14 §1). Agent: integration engineer (06 P2-09).

1. **Goal and why.**
   - Implement the P2-02 `Forge` interface for the local forge: commit by explicit pathspec, push `sentinel/<item ULID>` from a separate clean clone to a bare remote, and open one PR record per work item, with the ledger written around every external action (06 P2-09; 03 §9; 04 POL-12, POL-22).
   - Build it so the later GitHub forge (P3-04) passes the same contract suite (J-12; 05 §2). The G2 run ends with this PR record, which carries the chain head and the label "V6 not run (Phase 2 build)" (06 G2; L56).
   - P2-08 cannot merge until this is in (L12).
2. **Read first.**
   - CL: Hard rules 1–3 and 6. 13 §2 L12, L18, L26, L29, L48 (only for the label rule), L56, L61, L68.
   - 13 §4 P2-02 brief: the Forge row, LedgerEntry, Evidence (V1–V5 and `v6: not_built`), Permit, "Trace fields for P2-16" (`ledger.in_doubt`).
   - 03 §4 (PROPOSING guard, VERIFYING → PROPOSING), §9 (all of it: host git, commit, push, PR body, the local-versus-GitHub table), §10, §14.
   - 04 POL-10, POL-12, POL-22 (04 §4.2), §6 (secrets, push), §9. 05 §2, §5 (K04, K05 for the ledger states), §5a (GATE-02, ID-01, SEC-01 in 05 §5c). REG J-12, T-02, T-10, T-15, T-26. 09 §8 (PR body sections; their writer is P3-06b).
3. **Owns.** `src/sentinel/forge/` (interface helpers, local forge, the hardened git runner, the PR record writer, the push clone manager); `tests/contract/test_forge_contract.py` (the one suite, parameterised by forge, with the local forge enabled now); `tests/unit/forge/`. Never edit `domain/`, `tools/`, `sandbox/`, `report/`, `orchestrator/`, `storage/`, `audit/`, or any shared file.
4. **Content requirements: what each method does** (03 §9; 04 POL-12, POL-22).
   - **Hardened git runner (POL-22).** All host git calls go through one helper in `forge/`. Fixed configuration: no hooks, no fsmonitor, `protocol.allow=never` except one protocol, explicit `--git-dir` and `--work-tree`, `--no-optional-locks`, `--end-of-options`, a cleared environment (with `GIT_CONFIG_NOSYSTEM=1` and `GIT_CONFIG_GLOBAL=/dev/null`), fixed argv, a timeout. Every revision and path argument passes a POL-11 grammar check before use. A call that moves objects allows only `file`, between SENTINEL's own repositories (see OQ-B7 for who else uses this runner).
   - **Commit.** Build a temporary index from the base tree plus the tool-edited paths, named explicitly (never `add -A`). Write the tree. The tree id must equal the Evidence `diff_hash` handed in; if not, refuse (the evidence-bound transition, 03 §1 item 4). The message comes from a fixed template, no trailers, no model text (T-15). The author and committer identity is a fixed SENTINEL identity, never the operator's git identity or environment.
   - **Push (T-10).**
     - From a separate clean clone in the data directory, never mounted into a sandbox (D13). The branch is `sentinel/<item ULID>`.
     - Before use, check the ULID against the ULID grammar; the branch name derives only from it (ID-01; T-26). Never force, never the default branch of the remote, never delete a ref.
     - The local forge needs no credential; the subprocess environment is cleared and the test asserts it contains no token variable.
   - **Open PR.**
     - One record per work item, JSON and Markdown, in the data directory: item ULID, run ID, branch, base, commit id, tree id, Evidence V1–V5 summaries, the explicit V6 `not_built` record, the label "V6 not run (Phase 2 build)", the chain head `(seq, hash)` from the EventSink at creation, a creation time.
     - Written atomically (temp file and rename). An existing record for the item is reused (idempotent), also when two calls race.
     - Contains code facts and flag categories and locations only, never the verbatim text of a flagged segment (04 §4.5; 09 §8; see OQ-B8 for the PR title and body text).
   - **Find existing PR.** Looks up the record by work item.
   - **Compensation.** Delete branch and close record exist as methods, need their own permit, and no state in the orchestrator reaches them; they are for a human command only (03 §9; D12). There is no CLI command in Phase 2 (see OQ-B9).
5. **Content requirements: permits, ledger, V6 rule** (L18, L29, L56).
   - **Permits.** Every public Forge method requires a gate-issued single-use permit bound to run, action and argument hash, and refuses a missing, reused or mismatched one (GATE-02). There are no exempt forge methods.
   - **Ledger.**
     - For `push_branch` and `open_pr`: write a `ledger.intent` event, confirm it is persisted, run the external action, then write `ledger.committed` (or `ledger.failed`). The idempotency key derives from the work item ULID and the action.
     - If the INTENT is not persisted, the action does not run (fail closed). An INTENT without COMMITTED is left as is for the reconciler to report as IN_DOUBT. The local forge never resolves it by itself (D12).
     - Entries are the P2-02 LedgerEntry shape, carried in the events (see OQ-B1).
   - **Kill re-check.** Immediately before the external effect, re-check the kill flag and cancellation token (T-23; 03 §3.2 "Races"); if set, no effect and a failed ledger entry.
   - **V6 rule in one place.** The local forge accepts a PR with V1–V5 evidence for the current `diff_hash` plus the `v6: not_built` record, and refuses any other missing evidence (04 POL-12 "Phase 2 build only"). Implement that acceptance as one named code path, with a comment pointing to L56, so it is removed in one step at G3, when the local forge refuses it too (03 §4; 06 G2).
   - **Permit-exempt: none.** Reads such as "find existing PR" also need their permit unless P2-02 lists them as exempt; follow P2-02 exactly.
6. **Content requirements: one contract suite** (J-12; 05 §2).
   - Write `tests/contract/test_forge_contract.py` so that each test takes a forge fixture and the local forge is the first parameter. P3-04 adds the GitHub forge with recorded responses.
   - The suite covers the behaviours both forges must share: permit enforcement, idempotent PR open, branch from ULID only, never the default branch, never force, tree id equal to `diff_hash`, ledger order, no credential in subprocess environments, compensation only with its own permit, refusal when V1–V5 evidence is missing.
   - Tests that only the local forge can pass (record files on disk, bare remote layout) live in `tests/unit/forge/`.
7. **Acceptance.**
   - (a) GATE-02, forge half: each public method called with no permit, a reused permit and a permit for another action is refused; a test walks the public interface and fails if a method lacks the check (GATE-02; L18).
   - (b) The commit's tree id equals the supplied `diff_hash`; a different edit set is refused (03 §9; 04 POL-21 hand-off; L66).
   - (c) The pushed branch is `sentinel/<ULID>` and nothing else; pushes to the default branch, non-fast-forward pushes and non-ULID names are refused (ID-01; T-26; POL-12).
   - (d) Second `open_pr` for the same work item returns the same record and creates no second (03 §9 "Idempotency").
   - (e) The ledger events appear in the order INTENT, effect, COMMITTED; with the INTENT write failing, no commit or push happens (04 §9 fail closed; D12).
   - (f) A kill set between INTENT and the effect prevents the effect (T-23; K13 style).
   - (g) The PR record holds the chain head, the V1–V5 summaries, the `v6: not_built` record and the label (06 G2; L56); a missing V1–V5 item refuses (POL-12).
   - (h) The subprocess environment passed to git is cleared and holds no credential variable; a forced push failure leaves no token-shaped string anywhere in the data directory (SEC-01 pattern, runtime-generated value; T-10).
   - (i) Host git calls use the POL-22 fixed configuration (asserted on the argv and environment the helper builds) and reject a revision with a leading `-` (04 §4.4; POL-22).
   - (j) The same contract suite file runs and passes with the local forge.
8. **Commands.**
   - `date -u` · `uv run ruff check src/sentinel/forge tests/contract tests/unit/forge`
   - `uv run pytest -q tests/contract/test_forge_contract.py tests/unit/forge` · `uv run pytest -q`
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - No network, no real remote, no GitHub (06 P3-04 owns it). No token or credential handling beyond proving there is none. Never act on a repository SENTINEL does not own (CL rule 6).
   - No merge, no force, no ref deletion in any normal path. No model text in any record in Phase 2 (04 §5 L4 output controls).
   - Hardened git only; no shell strings; fixed argv.
10. **Required output.** Summary; files changed; the exact argv list and environment keys the git helper uses (names only); the real output of item 8; the contract suite's test list; each stub left for an OQ by number.
11. **After merge (lead).**
    - Merge order per 13 §3c: after P2-03 and before P2-07 and P2-05.
    - Tell Person 1's P2-08 agent the forge entry points and the ledger event types. P2-08 cannot merge before this and P2-07 (L12).
    - P2-12b second pass reviews permits and ledger (L10). P3-04 reuses the contract suite.

---

### P2-10 — CLI v1: `doctor`, `ingest --profile`, `serve` (minimal), `status`, `stop`, `rearm`, `rearm --budget`, `trace show` (Person 2, sonnet; est. 0.5 h; depends on P2-02, and in practice on P2-03; see OQ-B2)

Branch `p2/P2-10` (or `p1/P2-10` under the D15 fallback, 14 §1). Agent: integration engineer, continued from P2-09 (06 P2-10).

1. **Goal and why.**
   - The operator's command-line surface in Phase 2: every G2 evidence command except `trace verify` and `replay` runs through it (13 §3d items 1, 2, 7, 9, 10).
   - `ingest` is the trigger of the G2 run (L15). `doctor` creates the audit key and the dashboard token. `stop` and `rearm` are the CLI channels of the kill switch; the kill logic is Person 1's P2-16 (L29).
   - It also owns the one terminal-safe renderer that `trace show`, `verify` and `replay` share (T-21; TERM-01). Estimate 0.5 h is tight; the work that does not need storage goes first.
2. **Read first.**
   - CL: Hard rules 1, 2, 6. 13 §2 L2, L5, L6, L15, L16, L25, L29, L34, L45, L46, L51, L52, L61, L64, L67, L68.
   - 13 §4 P2-02 brief: "What Person 2's tasks take from it" (P2-10 row), WorkItem and Segment rows, Run entry, KillSwitch record. 13 §4 P2-16 brief items 3, 5, 7, 8.
   - 03 §3 (Intake hardening T-06 row; CLI row), §3.2, §10, §11, §12 (Terminal bullet), §14. 04 §6, §7, §9. 02 §5 and §11 (commands), §7 (ST-14).
   - 05 §1a, §5 (K07), §5a (TERM-01). 06 P2-10. REG T-06, T-10, T-21, T-25. HO §7.4, §8.
3. **Owns.**
   - `src/sentinel/cli.py`.
   - `src/sentinel/audit/render.py` (terminal-safe text helper and the trace timeline renderer; P2-17 and P2-18 reuse it).
   - `src/sentinel/intake/text.py` (the minimal plain-text and Markdown adapter for `ingest`; P3-01 extends it; see OQ-B3).
   - Tests: `tests/unit/test_cli_*.py`, `tests/unit/audit/test_render.py`, `tests/unit/intake/test_text.py`.
   - Never edit `domain/`, `killswitch/`, `orchestrator/`, `config.py`, `sentinel.toml`, `pyproject.toml`. The `trace verify` and `replay` commands are added to `cli.py` by P2-17 and P2-18 after this merges (see OQ-B4).
4. **Content requirements: the commands** (06 P2-10; 03 §3, §12; L29, L45, L46).
   - **`doctor`.**
     - Checks, each with a clear line: git version; the Docker daemon, through the Sandbox read-only health check, one of the three permit-exempt methods (L18); the API key, as present or missing only (no live call; see OQ-B3 and 3e); `GITHUB_TOKEN` as present or missing, no call in Phase 2; the data directory and `.env` being gitignored and untracked.
     - Prints the sandbox level (`docker` or `none: live runs refuse, POL-23`) and the reason when `none` (02 §7 (ST-14); 04 §6; 05 §1a). Without a key or without Docker it reports cleanly and exits non-zero only for what blocks live runs (13 §3e).
     - **Secrets it creates.** If `SENTINEL_AUDIT_KEY` or `SENTINEL_DASHBOARD_TOKEN` is missing or empty in `.env`, generate it from the operating system's cryptographically secure random source, at least 32 random bytes each, encoded as text. Never use `random`, a timestamp or any derived value. Never print, log or echo a generated value; print only "generated" or "already present". Never overwrite a non-empty value: replacing the audit key would make every old trace unverifiable.
     - **How it writes `.env`.** Read the file, keep all other lines and comments, write a temporary file in the same directory with owner-only permissions, sync, then rename over `.env`. Refuse to write if `.env` is tracked by git or not ignored (check with git before writing). Reading `.env` goes through the lead's `config.py` settings object; `doctor` itself never copies values into the process environment (L34).
     - **Re-running.** Idempotent. The new values reach the redactor at the next start (03 §11; T-10).
   - **`ingest <file> --repo <id> [--revision <rev>] [--profile default|judge]`.**
     - Text and Markdown only in Phase 2 (06). `--profile` defaults to `default` (L45); an unknown profile is an error that lists the names from config.
     - Open the file with no symlink following, regular file only, single hard link only, size cap from config (T-06 minimal; 03 §3). Store the raw bytes under a content-hash name in the data directory, and record `raw_path`.
     - Build the WorkItem per the P2-02 shape: a generated ULID, never derived from input (ID-01); channel `text` or `markdown` (L68); content hash; idempotency key; segments `s1, s2, …` with kind, character range and one sentence or line each (L60); no hidden segments, no injection signals in Phase 2 (P3-01, P3-02). `repo_id` and revision come from the arguments and the registry in `sentinel.toml` (L51); an unknown repository is an error.
     - Write the trigger event (the last event with an operator or CLI actor in a G2 run, L15), then call `start_run(work_item, profile)` in the foreground (L29, L52) and start the kill thread and signal handlers there through the P2-16 entry points (see OQ-B3). Refuse to start when the persisted kill flag or the STOP file is set (L29).
     - Print the run ID at once, then the outcome, and exit with a documented code per outcome (see OQ-B3). No duplicate detection here: the idempotency key is stored, and dedupe is P3-03.
   - **`serve`** (minimal). Starts the P2-15 monitor app on `127.0.0.1` only, with host and port from config; refuses any non-loopback host (03 §12). Prints the URL and the one-time login code that P2-15 produces, never the dashboard token (03 §12; T-03/T-18). Until P2-15 exists, `serve` exits non-zero saying the monitor is not built (see OQ-B3).
   - **`status [<run>]`.** Lists runs (ID, state, outcome, reason, profile, times, spend), the kill state (flag, STOP file present or not), the global budget stop, and today's UTC spend against the cap. All values read from the P2-03 readers, and printed through the safe renderer.
   - **`stop`.** Calls P2-16's `stop_request` (L29), which sets the global flag in SQLite, writes the STOP file and kills every labelled container itself. In v0 `stop` is global: a run argument is rejected with a message that per-run stop arrives in P4-02 (06). An optional reason is capped and redacted. If `stop_request` is not importable, exit non-zero and say so; never succeed silently (see OQ-B3).
   - **`rearm`.** Clears the persisted kill flag only when no STOP file exists (L29); if one exists, say so and change nothing. CLI-only, never callable from a model tool or HTTP (04 §7; 03 §12). It writes `kill.rearmed` with actor `operator` (L61) and updates `rearmed_at` and `rearmed_by` (channel `cli`, no personal name; see OQ-B10).
   - **`rearm --budget`.** Clears only the persisted provider spend stop (L46). It does not reset the day total and does not lift the in-code daily-cap refusal, which ends at the next UTC day (L46; see OQ-B10).
   - **`trace show <run> [--system]`.** Reads the run's JSONL (authoritative) and prints a timeline. Every event is validated against the P2-02 Event model; a malformed line is reported, not skipped. For `policy.decision` events print the full payload: decision, each rule evaluated with its outcome, and both reasons (L67; L27); for evidence events show V1–V5 and the `v6: not_built` record (L56). End with a note that this command does not check the chain.
5. **Content requirements: terminal safety and failure behaviour** (03 §12; REG T-21, T-10).
   - **One renderer.** Every string that came from outside (report text, event summaries and data, reasons, trace content) passes one helper that strips C0 and C1 control characters (keeping newline and tab) and caps line length, and Rich runs with `markup=False` (TERM-01). Command output never relies on Rich markup for untrusted text.
   - **No credential in argv or output.** No option takes a secret on the command line. No command prints a settings object, the environment, or a key. Typer's rich tracebacks and local-variable display are off (they would print secrets held in locals).
   - **Exception hook.** At entry, install a hook that passes any traceback text through the registered redactor before printing (03 §9; REG T-10). If the redactor is not yet available, print the exception class and "details withheld".
   - **Exit codes.** 0 only for success of the command's own check; distinct non-zero values for usage error, refused (kill flag, missing key), run ended in a non-FIXED outcome, and internal error.
6. **Content requirements: the intake adapter**
   - The adapter splits text into segments per the P2-02 Segment shape, line first, then sentences, with a per-segment length cap and a total segment cap from config. Each segment records its character range in the raw text so detectors (P3-02) can map spans onto IDs later (03 §3).
   - Plain text and Markdown share one path in Phase 2; Markdown is not rendered or parsed for links, HTML or images, so there is nothing to hide (the hidden-content split is P3-01).
7. **Acceptance.**
   - (a) `ingest` on a text file creates a WorkItem with a ULID, `s1…` segments whose ranges reproduce the text, and calls `start_run` once with the chosen profile; with `--profile judge` the profile name reaches `start_run` (L45; ID-01).
   - (b) `ingest` refuses when the kill flag or the STOP file is set, and does not call `start_run` (L29; K06 shape).
   - (c) A symlink, a hard-linked file, a directory and an oversize file are refused (T-06 minimal; 03 §3).
   - (d) `doctor` on an empty temporary `.env` creates both values, files them with owner-only permissions, prints neither, and a second run changes nothing; the values have the required length and differ between runs of a fresh directory; the output and the captured log contain no generated value (06 P2-10; 04 §9 Key; SEC-01 pattern).
   - (e) `doctor` refuses to write when `.env` is not git-ignored or is tracked (CL rule 2).
   - (f) `doctor` with no Docker daemon and no key exits with the sandbox level `none`, the reason, and "key missing", without a traceback (13 §3e; 04 §6; ST-14).
   - (g) `stop` calls the P2-16 entry with the global scope and no run argument; a run argument is rejected; a failing `stop_request` gives a non-zero exit (L29). K07, CLI channel: the invariants checked in P2-16's test with this command on the kill side (13 §2 L31).
   - (h) `rearm` does nothing while a STOP file exists, clears the flag when none exists, and writes `kill.rearmed` with actor `operator`; `rearm --budget` clears only the budget stop (L29, L46, L61).
   - (i) `serve` refuses a non-loopback host (03 §12).
   - (j) TERM-01: a trace holding ESC sequences, C0/C1 controls and Rich markup such as `[bold red]` is shown literally with controls stripped, by `trace show` and `status` (05 §5a).
   - (k) `trace show` prints the full `policy.decision` payload (each rule and outcome, both reasons), and a malformed event is flagged, not skipped (L67; L27).
   - (l) A forced exception with a runtime-generated secret in its message prints no secret (T-10; SEC-01 pattern).
8. **Commands.**
   - `date -u` · `uv run ruff check src/sentinel/cli.py src/sentinel/audit/render.py src/sentinel/intake/text.py tests/unit`
   - `uv run pytest -q tests/unit/test_cli_*.py tests/unit/audit/test_render.py tests/unit/intake/test_text.py` · `uv run pytest -q`
   - In a temporary directory: `uv run sentinel doctor` twice, then `git check-ignore -v .env`, and `grep -c` for a runtime-generated value in the output file (must print 0).
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - Nothing generated by `doctor` is ever printed, committed, put in argv or passed through a URL. Tests build secret-shaped values at runtime.
   - `ingest` never lets input text choose the ULID, the repo path or the profile. No `sentinel demo` (Phase 3, L45).
   - `rearm` has no non-interactive bypass added by you; see OQ-B10.
   - Only `cli.py`, `audit/render.py` and `intake/text.py` change; stubs for P2-16, P2-15 and P2-08 entry points are listed, not invented in their directories.
10. **Required output.** Summary; files changed; the real output of item 8; the table of exit codes; a list of each seam you coded against a fake (name, file, expected signature) for the lead to check at merge; each stub left for an OQ by number.
11. **After merge (lead).**
    - Merge first of the Person 2 tasks after P2-02 (13 §3c merge order).
    - Check the seams against the real P2-16, P2-15 and P2-08 signatures. A mismatch is fixed by the owner of the called module, not by editing `cli.py` from another branch.
    - Tell Person 2 that P2-17 and P2-15 may start once P2-03 is also in.
    - P2-12b second pass covers `stop`, `rearm` and `doctor` (it writes secrets; L10).

---

### P2-17 — HMAC-keyed hash chain + `trace verify` (Person 2, sonnet; est. 1.0 h; depends on P2-03, P2-10)

Branch `p2/P2-17` (or `p1/P2-17` under the D15 fallback, 14 §1). Agent: audit engineer (06 P2-17).

1. **Goal and why.**
   - Make each trace a chain that detects edits and gaps: `hash = HMAC-SHA-256(key, prev_hash + canonical JSON of the event)`, keyed by `SENTINEL_AUDIT_KEY`, and add `sentinel trace verify` (06 P2-17; 04 §9 Integrity; REG J-11, T-08).
   - It is one of the four skeleton capabilities that G2 requires (06 G2; 13 §3d item 10). The claim is "detects edits and gaps" and never "tamper-proof".
2. **Read first.**
   - CL: Hard rules 2 and 3. 13 §2 L2, L25, L34, L48 (provenance label only), L61, L64, L68.
   - 13 §4 P2-02 brief: the Event row (`seq`, `prev_hash`, `hash`), the EventSink row ("fills seq, prev_hash, hash; exposes the current head; closes and anchors a run's trace").
   - 03 §10 ("HMAC chain", "Storage: one write path"), §11, §14. 04 §6 (secrets), §9 (the whole section, especially Integrity and Claim).
   - 05 §5a (AUD-01 and SEC-01 are in 05 §5c), §8 (Phase 2 row). REG J-11, T-08. 06 P2-17, G2.
   - The P2-03 and P2-10 PR descriptions: the chain seam, the trace file layout, the `render.py` helper.
3. **Owns.** `src/sentinel/audit/chain.py` (canonicalisation, key loading, the chain object the writer calls), `src/sentinel/audit/verify.py`; tests `tests/unit/audit/test_chain.py`, `tests/unit/audit/test_verify.py`. In `cli.py` you edit only the `trace verify` command body and its registration (see OQ-B4). Never edit the writer, `storage/`, `domain/`, `config.py`, `render.py`.
4. **Content requirements: the chain** (04 §9; 03 §10).
   - **Construction.**
     - The chain object plugs into the P2-03 chain seam and is called under the trace lock, so `prev_hash` is always the previous event's `hash` in the same file.
     - The first event of a trace uses a fixed, documented starting value (see OQ-B5).
     - Canonical JSON: one documented rule (key order, separators, character encoding, number and string forms), fixed by test vectors built at runtime from a runtime-generated key. Use the standard-library HMAC with SHA-256 and a constant-time comparison.
   - **Which fields are covered.** Every Event field except `hash` itself, including `prev_hash` and `seq`, `ts`, `run_id`, `type`, `state`, `actor`, `summary`, `data`. A change to any covered field breaks the chain.
   - **Key.** Read only from the settings object (L34), never from the environment or by opening `.env` yourself. A missing key, or one shorter than 32 bytes, means the chain object refuses to construct, and so does the writer: fail closed (04 §9). The key is never printed, logged or put in an event. It is registered with the redactor by the lead's startup wiring (03 §11).
   - **Scope.** A chain per trace file: one per run, one for the system trace (L68).
5. **Content requirements: `trace verify`** (04 §9 "Verify"; 05 §5c AUD-01).
   - **Chain checks.** Read the trace; for each event in order: validate against the Event model, check `seq` follows the previous (no gap, no repeat, no reorder), check `prev_hash`, recompute the HMAC and compare in constant time. Report the first failing `seq` and the reason class (edit, gap, reorder, torn line, bad key or unreadable). Continue enough to say whether later events are also affected.
   - **Anchors.** Compare with each anchor that exists:
     - the head in the SQLite run row (the SQLite anchor);
     - the head in the local PR record, which must equal the hash of an existing event at that `seq`;
     - the head in the run report if one exists (see OQ-B13).
     Print each anchor as MATCH, MISMATCH, ABSENT or REBUILT (head derived by a SQLite rebuild from the JSONL, so not independent evidence; see OQ-B13).
   - **Result.**
     - Exit 0 only when the chain is intact and no anchor is MISMATCH. Exit 1 for a detected problem. Exit 2 when verification cannot run (missing key, missing file).
     - A one-line summary says what was checked and what was not (for example "PR anchor: absent"). Wording is "detects edits and gaps in this trace"; the strings "tamper-proof", "tamper proof" and "unforgeable" appear nowhere in code output, docs or tests except in a test that asserts their absence (04 §9 Claim; HO §8).
   - **`--system`** verifies the system trace.
   - **Safe output.** Event content shown in a failure message goes through the P2-10 renderer; hashes are shown as short prefixes; never the key.
   - **Read-only.** `trace verify` opens the trace read-only, never repairs, never rebuilds SQLite, never writes an event.
6. **Honest limits** (04 §9 Claim).
   - Someone who holds the key and rewrites every host-side anchor is not detected (the PR body on GitHub is the one anchor off the host, from P3-04). Say this in the module docstring and in the `--help` text for the command.
   - A run with no closed head anchor is verified for chain and gaps only; the output says so.
7. **Acceptance.**
   - (a) AUD-01: edit one event's field and `trace verify` fails at that `seq` on the HMAC; the unedited file passes (05 §5c; 04 §9).
   - (b) Delete one event: the failure reports a gap at that position. Reorder two events, duplicate one, truncate the tail: each fails (06 P2-17 "detects edits and gaps").
   - (c) Tail truncation with an unchanged SQLite row: the SQLite anchor says MISMATCH (04 §9 anchors).
   - (d) A wrong key fails every event; a missing or short key exits 2 and no run starts without a chain (04 §9 fail closed).
   - (e) A PR record whose head does not match any event, or an edited PR record head, gives MISMATCH (J-11).
   - (f) The writer under P2-03 with this chain object: concurrent writers from two processes still verify cleanly (P2-03 acceptance (b) re-run with the chain on).
   - (g) The key and generated test values appear in no output, no log and no event (SEC-01 pattern).
   - (h) The output claim wording test described in item 5.
   - (i) Canonicalisation vectors: the same event gives the same bytes on repeat; two events differing in one field give different hashes.
   - (j) The G2 evidence run, to be produced by the lead: `trace verify` on the S01 trace passes; on an edited copy it fails (13 §3d item 10). This brief produces the tests; the lead produces the G2 output.
8. **Commands.**
   - `date -u` · `uv run ruff check src/sentinel/audit tests/unit/audit`
   - `uv run pytest -q tests/unit/audit` · `uv run pytest -q`
   - A manual drill in a temporary data directory: write a small trace through the real writer, `uv run sentinel trace verify <run>`, edit one byte of the copy, run it again, and paste both outputs.
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - No new dependency (standard library only; L5). No home-made cipher or hash. No "tamper-proof" wording anywhere.
   - Never change the Event fields of P2-02; a change needs both people (CL; 11 rule 2).
   - The chain code must stay cheap enough that P2-16's 200 ms wrapper is not stressed: record the measured per-event time in your output, labelled as a local measurement.
10. **Required output.** Summary; files changed; the canonicalisation rule in one paragraph; the real output of item 8, including both verify outputs of the drill; each stub left for an OQ by number.
11. **After merge (lead).**
    - Merge after P2-03 and P2-15 per 13 §3c order; check that the production writer wiring now uses the chain object and not the unchained one (see OQ-B5).
    - P2-12b second pass reviews the chain (L10). Unblocks P2-18 and P2-11.
    - At P2-13 run the G2 item 10 commands for evidence.

---

### P2-18 — Labelled replay, render-only (Person 2, sonnet; est. 1.0 h; depends on P2-15, P2-17)

Branch `p2/P2-18` (or `p1/P2-18` under the D15 fallback, 14 §1). Agent: integration engineer (06 P2-18).

1. **Goal and why.**
   - `sentinel replay <trace>`: read a recorded trace, validate it, and show it with a REPLAY label on every screen and every CLI output, with no ability to act (06 P2-18; REG J-13, T-24; 03 §12 "Replay").
   - Judges without Docker or an API key can still see a run (05 §1a). The label stops a replay being mistaken for a live run (CL rule 3). SCRIPTED traces are marked prominently (L48).
   - It is a G2 condition (L17).
2. **Read first.**
   - CL: Hard rule 3. 13 §2 L2, L17, L26, L48, L61, L67, L68.
   - 13 §4 P2-02 brief: Run (scripted marker), Event row ("a schema that replay validates a trace against"), the acceptance line for REPLAY-01.
   - 03 §12 (Terminal, Replay). 04 §9 (events, claim). 05 §1 rule 3, §1a, §5a (REPLAY-01, TERM-01, ID-01). REG J-13, T-21, T-24. 06 P2-18.
   - The P2-10 `render.py` and P2-17 `verify.py` PR descriptions.
3. **Owns.** `src/sentinel/audit/replay.py`; tests `tests/unit/audit/test_replay.py` (including REPLAY-01) and `tests/unit/audit/test_replay_hostile.py`. In `cli.py` you edit only the `replay` command and its registration (see OQ-B4). Never edit `render.py`, `verify.py`, `monitor/` (see OQ-B12), `domain/`, or any component that executes actions.
4. **Content requirements: input and validation** (REPLAY-01; 03 §12).
   - **Input.** A path to a local JSONL trace. Not a URL. Open with no symlink following, regular file only, a size cap and a line-length cap from config (request keys in the PR description, L25). Bounded JSON nesting depth. Duplicate keys, non-finite numbers and invalid UTF-8 are rejected.
   - **Schema validation.** Every line validates against the P2-02 Event model; `v` is a known version; `type` is in the 04 §9 list plus L61; `seq` is gap-free; all events share one `run_id` (or all are `scope: system`). Any failure rejects the whole trace with a message naming the line and rule, a non-zero exit, and no partial rendering (REPLAY-01 "a malformed trace is rejected").
   - **Chain status** (line in the output): VERIFIED or FAILED when the audit key is configured; NOT CHECKED (no key) otherwise, as for a curated exported trace on a judge's machine. Replay never repairs a trace and a FAILED chain is shown in the header and footer, not hidden (see OQ-B11).
5. **Content requirements: rendering and the label** (J-13; L48; T-21).
   - **REPLAY on every output.** The first line, the last line and every page of output start or end with a banner stating "REPLAY of a recorded trace: no action is being taken". If output is split into sections or paged, each carries the label. Piped output carries it too. A test counts the labels.
   - **Provenance line.** Show whether the trace is marked scripted. A scripted trace shows "SCRIPTED (offline test model): not a live result" in the header and footer (L48; 05 §1 rule 3). If the trace carries no marker, show "PROVENANCE UNKNOWN: not marked live or scripted" (see OQ-B11).
   - **Content.** The same timeline as `trace show`, rendered by the P2-10 renderer, including the full `policy.decision` payload (L67), evidence including the `v6: not_built` record, and the outcome. Strip controls; Rich `markup=False` (T-21).
   - **Limits.** A cap on rendered events and per-line length with a visible "truncated" notice, so a hostile trace cannot flood the terminal or stall replay.
6. **Content requirements: no bindings** (REPLAY-01; T-24).
   - The replay module imports no tool, sandbox, forge, LLM client, orchestrator, policy or kill switch module, and constructs no object of them. A test asserts this from the import graph (a static scan of the module's imports) and at runtime (import the replay module in a fresh interpreter and check that those packages were not loaded).
   - Replay opens no network connection and starts no subprocess. A test makes socket creation and subprocess starts raise, then runs replay on a hostile trace.
   - Replay writes nothing: no event, no SQLite change, no file. The data directory is opened read-only if at all.
7. **Acceptance.**
   - (a) REPLAY-01, zero calls: replaying a hostile trace makes zero tool, forge, sandbox or model calls; the import checks of item 6 pass; sockets and subprocess starts are forbidden during the run and the run still completes (05 §5a; T-24).
   - (b) A malformed trace (bad JSON, missing required field, unknown type, a gap, mixed run IDs, oversize line, invalid UTF-8, excessive nesting) is rejected with a non-zero exit and no rendered events (REPLAY-01; J-13).
   - (c) The REPLAY label appears on the first line, the last line and each section of the output, for a valid trace and for a rejected one (J-13; 06 P2-18).
   - (d) A trace marked scripted shows the SCRIPTED banner; a trace without a marker shows PROVENANCE UNKNOWN (L48).
   - (e) TERM-01 for replay: ESC sequences, C0/C1 controls and `[bold red]` markup inside event fields are shown literally with controls stripped (05 §5a; T-21).
   - (f) Chain status shows VERIFIED for a good trace with the key, FAILED for an edited one, NOT CHECKED without a key (J-11; 04 §9).
   - (g) Replay leaves the data directory and SQLite unchanged (checked by a before and after listing of a temporary data directory).
   - (h) A symlinked or non-regular trace path is refused.
   - (i) All traces used in tests are built at runtime in temporary directories; nothing is added to `traces/` and no hostile string is committed (CL rule 2; L2).
8. **Commands.**
   - `date -u` · `uv run ruff check src/sentinel/audit tests/unit/audit`
   - `uv run pytest -q tests/unit/audit/test_replay.py tests/unit/audit/test_replay_hostile.py` · `uv run pytest -q`
   - Manual: replay a runtime-built valid trace and a runtime-built malformed one; paste both outputs.
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - Render only. No option to "continue", "resume", "re-run" or "approve". No import of anything that can act. No trace is ever sent anywhere.
   - Never present a replay as a result, a live run or a measurement (CL rule 3).
   - POL-27 (the export gate) is P4-08's; replay does not copy traces into the repository.
10. **Required output.** Summary; files changed; the real output of item 8, including one accepted and one rejected replay; the method of each "no calls" test (static, runtime); each stub left for an OQ by number.
11. **After merge (lead).**
    - Merge after P2-17 (13 §3c). It counts toward the P2-11 dependencies and G2 (L17; 13 §3d item 11).
    - P3-10 and Phase 6 will use replay for judges; the scripted marker rule feeds the POL-27 export gate (L48).
    - Reviewer: P2-12b second pass does not list P2-18 (L10); the lead may add it to the pass, because replay reads untrusted files.

---

## Open questions

Each question lists the options and marks the safest. Until answered, the brief item marked "(see OQ-B<n>)" follows the safest option.

**OQ-B1 — No ledger or state-store interface in P2-02.** P2-02 lists the LedgerEntry model and the EventSink interface but names no interface for ledger writes, ledger reads or the persisted kill, budget and spend state (13 §4 P2-02 tables). P2-03 (storage), P2-09 (forge) and P2-16 (reconciler, `stop`) all need them.
- Option A (safest, used in the briefs): the forge and others emit `ledger.*` events through the EventSink only; P2-03 derives the ledger, evidence and run tables from events and offers read functions; the kill flag, budget stop and day spend get a small store API in `storage/`, and P2-16 and P2-10 call it.
- Option B: the lead adds a `LedgerStore` and `StateStore` interface to P2-02.
- Option C: the forge writes ledger rows directly (a second write path; rejected by 03 §1 item 5).

**OQ-B2 — P2-10 is listed as depending only on P2-02, but `ingest`, `status`, `stop`, `rearm` and `trace show` need P2-03's writer, readers and kill store.** 06 gives P2-10 0.5 h from T+1.5 while P2-03 ends at T+3.0 (13 §3b).
- Option A (safest, used): P2-10 starts with what needs no storage (`doctor`, the renderer, the text adapter, `serve` shell, `trace show` reading JSONL directly) and finishes the storage-backed commands against fakes, then integrates once P2-03 is on `main`; the dependency is recorded as "P2-02, and P2-03 for integration". This delays P2-15 and P2-17 by at most about 0.5 h and does not touch the P2-08 critical path.
- Option B: add P2-03 as a hard dependency and start P2-10 at T+3.0.

**OQ-B3 — Cross-task seams that P2-02 does not name.** P2-10 must call code from other owners: the kill thread start and signal handlers, `stop_request` (P2-16, L29); the monitor app factory and one-time login code (P2-15, 03 §12); the exit status of `start_run` (P2-08, L52); the Sandbox health check call (P2-05); and the minimal text adapter location (the 03 §14 layout puts intake adapters in `intake/`, P3-01).
- Option A (safest, used): P2-10 codes against fakes and the signatures the owning brief states (13 §4 P2-16 items 3 and 8), imports each lazily, fails loudly with a non-zero exit and a message if the module is missing (never a silent no-op), lists every seam in its output, and the lead checks signatures at merge. `ingest` exit codes are documented per outcome. `doctor` checks the API key by presence only, with no live call (a live check is LIVE-01's job, L49; 13 §3e).
- Option B: the lead defines these signatures in P2-02 before dispatch.
- Option C: `doctor` makes one live metadata call to test the key (costs a request, adds a network path; not planned in 02 §11).

**OQ-B4 — Several tasks edit `cli.py`.** `cli.py` is P2-10's (11), but `trace verify` belongs to P2-17 and `replay` to P2-18 (06), and 03 §14 shows a single Typer entry point.
- Option A (safest, used): P2-17 and P2-18 each edit only their own command body and its registration, one after the other, after P2-10 has merged; the lead merges one branch at a time (11 rule 3). No two branches touch `cli.py` at once.
- Option B: P2-10 creates stubs for `trace verify` and `replay` that call functions in `audit/verify.py` and `audit/replay.py` by name, so P2-17 and P2-18 never touch `cli.py`.
- Option C: split commands into modules per owner (needs the lead's layout decision).

**OQ-B5 — Order of P2-03 and P2-17 for the chain fields.** P2-03 must fill `prev_hash` and `hash` (13 §4 EventSink row) but the HMAC chain is P2-17 (06). P2-08 needs a working writer before P2-17 may be merged. The first event's `prev_hash` value, and the exact canonical JSON rule, are not fixed in 03 §10 or 04 §9.
- Option A (safest, used): P2-03 ships a chain seam and a clearly named unchained placeholder that `trace verify` always rejects; P2-17 supplies the real chain; the lead confirms the production wiring uses the real one before G2. Starting value of the chain: a fixed documented constant combined with the trace's identifier (run ID or "system") so chains of different runs differ. The canonical rule is fixed by test vectors.
- Option B: P2-03 implements the HMAC chain itself and P2-17 only adds `verify` (changes the 06 split).
- Option C: P2-03 waits for P2-17 (breaks the schedule).

**OQ-B6 — Storage details the plans leave open.** The data layout under `.sentinel/` (run trace, system trace, blobs, SQLite file, forge directories), whether the writer syncs the JSONL file after every event, what to do with a partial last line after a crash, and the maximum event size.
- Option A (safest, used): layout proposed in each PR description and checked by the lead because P2-15, P2-16 and P2-17 read it; sync after every event (the bound is measured, not assumed, and K14 tests the 200 ms wrapper); a partial tail is moved to a side file and reported, never deleted; an oversize event is refused (fail closed) with large payloads going to blobs.
- Option B: batch syncs for speed (risks losing an acknowledged event on a crash).
- Option C: truncate a partial tail silently (loses evidence of a crash).

**OQ-B7 — Who owns the POL-22 hardened git runner.** 06 gives "fixed host-git hardening (POL-22)" to P2-06b (`tools/`, T+3.5 to 4.5), but the local forge (P2-09, done by T+2.5) needs the same runner for commit and push.
- Option A (safest, used): P2-09 builds the one runner in `forge/`; P2-06b reuses it for `git_history` and `Workspace.diff()` (L53); the lead checks for duplicates at merge; a single set of tests asserts the fixed configuration.
- Option B: two runners (duplicate hardening code; risk of drift).
- Option C: the lead puts a shared helper in a neutral package (needs a layout decision).

**OQ-B8 — Source of the PR title, PR body and commit message in Phase 2.** The templates and the sanitiser are P3-06b (`report/`); P2-09 cannot wait for them (09 §8; 03 §9).
- Option A (safest, used): the forge takes only code-derived facts (IDs, hashes, evidence summaries, flag categories and locations, counts) and renders a minimal fixed template in `forge/`, with no model-derived text; P3-06b replaces it and adds the sanitised slots.
- Option B: P2-09 waits for P3-06b (not possible).
- Option C: the orchestrator passes pre-rendered text (puts text creation outside the template rule).

**OQ-B9 — "Human command" for compensation.** 03 §9 and D12 say compensation (delete branch, close record) runs only on a human command. P2-02's Permit is bound to run, action and arguments, and the gate request has a requester of model or code; no operator requester is described, and no CLI command for compensation is in 06 P2-10.
- Option A (safest, used): P2-09 builds the methods with their own permit and no caller in the orchestrator; no CLI in Phase 2; the report lists compensation commands for a human; a later phase adds an operator command.
- Option B: add an operator requester to P2-02 and a `compensate` CLI command now.
- Option C: leave compensation out of Phase 2 (K04 and K05 in Phase 4 would then lack it).

**OQ-B10 — `rearm` safeguards and event types.**
- (1) Whether `rearm` must refuse to run without an interactive terminal. The plans say CLI-only and a human decision (04 §7; L46) but not how a script or an agent is stopped from running it.
- (2) Which event type records `rearm --budget`: L61 lists `kill.rearmed` and `budget.stop`, nothing for a budget rearm.
- (3) What `rearmed_by` holds without leaking a personal name into traces that may later be exported.
- (4) Whether `rearm --budget` also lifts the in-code daily cap before the UTC day ends (L46 reads: no).
- Option A (safest, used): require a typed confirmation on an interactive terminal and refuse otherwise, with no `--yes` flag (tests call the function under it directly); use `kill.rearmed` with a `scope` field of `kill` or `budget`; set `rearmed_by` to the channel label `cli`, no user name; `rearm --budget` never touches the daily cap or total.
- Option B: allow `--yes` for scripting (an agent could rearm).
- Option C: add a new event type `budget.rearmed` (a contract change for P2-02 and 04 §9).

**OQ-B11 — Where the scripted marker lives in a trace, and what replay does without one.** L48 puts the scripted marker on the Run record, which is in SQLite, while replay reads a JSONL trace that can be copied elsewhere. Chain status for a trace exported without the key is also open.
- Option A (safest, used): the marker travels in the data of the first event (`run.created`, or the equivalent in P2-02); replay shows PROVENANCE UNKNOWN when it is absent, and NOT CHECKED for the chain when there is no key; the lead confirms the marker's place when P2-02 lands.
- Option B: replay refuses traces without a marker (safest against mislabelling, but rejects older traces).
- Option C: replay reads SQLite for the marker (breaks "render-only from a file").

**OQ-B12 — Replay in the dashboard.** 03 §12 allows replay "in the dashboard in replay mode", and 06 makes P2-18 depend on P2-15, but 06 names only a `replay` command as output.
- Option A (safest, used): P2-18 is CLI-only; dashboard replay mode comes with P4-03, after the ADV-03 browser test, because it would feed an untrusted file into the browser page (T-03/T-18).
- Option B: add a read-only replay view to the P2-15 page now (needs the P2-15 brief's agreement and ADV-03 re-run).

**OQ-B13 — Anchors `trace verify` can check in Phase 2.** 03 §10 and 04 §9 name three anchors: the SQLite run row, the run report and the PR body. In Phase 2 the run report's writer and file location are not fixed (P2-08 and P3-06b), the PR record is local, and SQLite can be rebuilt from the JSONL, which would regenerate an anchor from the data it should check.
- Option A (safest, used): verify checks the SQLite anchor, the local PR record's head, and the report head when a report path is recorded in a `report.written` event; each result is printed as MATCH, MISMATCH, ABSENT or REBUILT, a rebuild marks its anchors REBUILT, and MISMATCH or a chain failure gives a non-zero exit. An ABSENT optional anchor is printed prominently but does not fail the run.
- Option B (stricter): an ABSENT anchor for a FIXED run fails verification.
- Option C: check only the chain and gaps in Phase 2 and defer anchors (weakens 06 P2-17 and AUD-01).

— End of draft B —
