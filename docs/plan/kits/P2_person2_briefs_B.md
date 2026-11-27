# Draft briefs B for Person 2's Phase 2 tasks (P2-03, P2-09, P2-10, P2-17, P2-18) — planning text, no code — drafted 2026-11-27 for review

> **Status.** Planning text only. Nothing here is built or tested. Every hour figure is a planning estimate from 06, not a measurement. The briefs follow the format of the P2-01 brief in 13 §4 and do not repeat the "Shared rules for every brief" of 13 §4 (date check, worktree, SPDX header, one writer for `pyproject.toml`/`config.py`/`sentinel.toml`, no credential-shaped strings, no AI attribution lines, no claim without output). Every open question of the first draft is now answered by a lead decision in 14 §2 (the briefs cite all of 14 §1–§2, never a closed range; L189), and the decision is written into the brief items themselves (L149); the section at the end only points to the answering decision. Where a brief and 14 §2 differ, 14 §2 wins.
>
> **Source tags** as in 13 §1: 00–12 = `docs/plan/`, REG = `docs/reviews/P1-07_resolutions.md`, HO = `HANDOFF_RUTHLER.md`, CL = `CLAUDE.md`, Ln = 13 §2.
>
> **File names are proposals.** L4 makes P2-01 create only empty packages under `src/sentinel/`. The module names below are suggestions; if P2-02 or the owner chooses others, the owner records the real names in the PR description.
>
> **Who runs these.** Person 1's session (D18, L69). Each task is claimed on the board in `NOTE_FOR_RUTHLER.md` and the claim is pushed before the agent starts (L70); the branch is `p1/<task-id>`; commit messages and PR descriptions say "D18". Person 1's session fixes review findings in these tasks. Each brief is self-contained for a fresh `sonnet` subagent in its own worktree.

---

### P2-03 — Storage (SQLite WAL) + event bus + audit writer + HMAC chain (Person 1's session (D18), sonnet; est. 2.0 h, T+1.5 → 3.5; depends on P2-02)

Branch `p1/P2-03`, claimed on the board and pushed before dispatch (L70). Agent: backend engineer (06 P2-03). The estimate is 2.0 h because this task now builds the chain (L82, L148).

1. **Goal and why.**
   - Build the one write path of the system: `EventSink` (the P2-02 interface) behind which every event is written, JSONL first and authoritative, then SQLite state and index, in one synchronous, thread-safe call (06 P2-03; 03 §1 item 5, §10; 04 §9; REG J-12).
   - The same package holds the small durable state that other tasks need: the persisted kill flag, the persisted global budget stop, the UTC-day spend total, and the run, evidence and ledger projections (L29, L35, L46). It implements the P2-02 interfaces **StateStore** and **LedgerReader** exactly (L78).
   - It also builds the real HMAC chain in `audit/chain.py` (L82). No unchained or placeholder writer exists at any time, tests included.
   - P2-08, P2-15, P2-16, P2-17 and P2-10 all wait for it (13 §3c, T+4.5 hand-off; P2-15 and P2-17 start at T+3.5, L148). A wrong choice here is costly for both people, so follow the P2-02 contract exactly.
2. **Read first.**
   - CL: Hard rules 1–3, Engineering conventions. 13 §2 L2, L4, L5, L6, L20, L25, L26, L29, L34, L35, L46, L48, L61, L63, L64, L68. All of 14 §1–§2, in particular L70, L78, L82, L83 with 16 L-I24, L142, L147, L148.
   - 13 §4 P2-02 brief: the Event, Run, Evidence, LedgerEntry and KillSwitch rows; the EventSink row; "What Person 2's tasks take from it".
   - 03 §1 (principles 5 and 7), §3.2 (races, "Fail closed", reconciler), §10 (storage, one write path), §11 (`.env`), §14 (layout). 04 §6 (secrets, redaction, "IDs are not entropy hits"), §7 (sequence step 2, KS-I6), §9 (fields, integrity, event types).
   - 05 §1 rules 3, 5, 7, §2, §5 (K14), §5a (ID-01; SEC-01 and AUD-01 are in 05 §5c). REG J-11, J-12, T-08, T-23, T-25.
   - 13 §4 P2-16 brief items 5 and 8: it calls your writer from a thread outside the event loop and wraps it in the 200 ms helper.
3. **Owns** (only these; everything else is read-only). File names are proposals.
   - `src/sentinel/storage/`: schema and migrations, the state store (kill flag, budget stop, day spend, run/evidence/ledger projections), the readers, the rebuild-from-JSONL function.
   - `src/sentinel/audit/`: the event writer, the per-file trace handling (run trace and system trace), the blob store, and `audit/chain.py` (canonicalisation, key loading from the settings object, the chain object the writer calls). Not `audit/verify.py` (P2-17), `audit/render.py` (P2-10) or `audit/replay.py` (P2-18).
   - Tests: `tests/unit/storage/`, `tests/unit/audit/test_writer*.py`, `tests/unit/audit/test_chain.py` (with the canonical-JSON vectors), `tests/contract/test_eventsink_contract.py`, and the StateStore and LedgerReader parts of the contract suite (L78; file name is a proposal).
   - Never edit `domain/`, `config.py`, `sentinel.toml`, `pyproject.toml`, `killswitch/`, `policy/`, `cli.py`. Config keys you need (busy timeout, maximum event size, data directory) go in the PR description for the lead (L25). `src/sentinel/wiring.py` (`make_event_sink(settings)`, L142) is the lead's, written after P2-03 and P2-06c have merged; you do not create it.
4. **Content requirements: the write path** (03 §10; 04 §9).
   - **Order for each event.** Validate against the P2-02 Event model → redact (below) → take the trace's exclusive lock → read the head → assign `seq` (per run, gap-free from the first event) and the chain fields → append one canonical JSON line to the JSONL → flush and fsync after every event (L83) → apply the state change, the index row and the trace head to SQLite in one transaction → release the lock → return the result. Blobs are written before the event that references them.
   - **Result to the caller.** The EventSink contract says the caller learns whether the event was persisted (P2-02). Return that result with the assigned `seq` and `hash` and a short error class on failure. The caller (the gate) fails closed when the result says "not persisted" (03 §3.1 step 6; 04 §9 "Fail closed"; K14).
   - **Which file.** Run events go to the run's trace. Events with no `run_id` carry `scope: system` and go to the system trace (L68). Both are separate chains with their own gap-free sequence.
   - **Cross-process safety.** The CLI `stop` and `rearm` run as another process (L29) and write system events while a run process may write too. Hold an advisory file lock (OS level) on the trace file for the whole read-head-and-append step, in addition to the in-process lock. SQLite runs in WAL mode with foreign keys on and a busy timeout from config (03 §10).
   - **JSONL wins.** The head used for the next `seq` and `prev_hash` is read from the trace file under the lock, not from memory or SQLite. On open and at startup, if SQLite lags behind the JSONL, replay the missing events into SQLite. If SQLite disagrees with the JSONL in any other way, rebuild SQLite from the JSONL (J-12). The startup reconciler event (`startup.reconciled`, L61) is written by the reconciler, not by you; you expose the catch-up and rebuild functions it calls.
   - **Atomic from the caller's view.** P2-16 wraps the write in a helper thread that gives up after 200 ms (L29). A write whose caller gave up must still finish completely or not at all, in order. It must not leave a half line, a skipped `seq` or a held lock.
   - **Layout and size.** Propose the `.sentinel/` layout (run trace, system trace, blobs, SQLite file) in your PR description; the lead checks it because P2-15, P2-16 and P2-17 read it (L83). An event line over the configured size cap is refused (fail closed) with a distinct error class; large payloads go to blobs by hash.
   - **Torn tail (L83, amended by 16 L-I24).** If a crash left a partial last line, the event was never acknowledged. The torn line **stays in place**; nothing is moved, rewritten or deleted. The writer appends a `trace.torn_tail` event (L183) on a **new line** after it, continues the sequence correctly, and reports the defect through the catch-up function's return value. `trace verify` (P2-17) reports the torn line as a defect.
   - **Closing.** At a terminal state the run's trace is closed and its final head marked **final** in the SQLite run row (03 §4 "any → terminal"). The head is updated in each event's SQLite transaction, not only at close (04 §9). No new event type is added for this (L61 fixes the list). A write to a closed run is refused with a distinct error class.
   - **Head.** Expose the current `(seq, hash)` per trace, for the PR record (13 §4 P2-02, EventSink row).
5. **Content requirements: redaction hook and the real chain** (L20, L34, L64, L82; 04 §6, §9; REG T-10, J-11, T-08).
   - **Redaction.** The writer takes the redactor as a constructor argument. It is the P2-06c redactor in production (L64, L57). There is no default and no pass-through: a writer without a redactor refuses to construct. Redact every string in the event (`summary`, `data`, any nested value) and every blob before it is hashed or written. A redactor that raises means the event is not persisted (fail closed).
   - **Tests use fakes.** P2-06c is built in parallel (L57). Use a test double for the redactor and a secret-shaped string generated at runtime (CL rule 2; 05 §1 rule 7). Never write a credential-shaped literal. The production factory with the real redactor is the lead's `wiring.py` (L142).
   - **Chain (`audit/chain.py`, L82).**
     - `hash = HMAC-SHA-256(key, prev_hash ‖ canonical JSON of every event field except hash)`, with the key from the settings object (L34), never from the environment or by opening `.env` yourself. Use the standard-library `hmac` with SHA-256.
     - The first `prev_hash` of a trace is `HMAC(key, fixed label ‖ trace ID)` (run ID, or the system trace's identifier), so chains of different runs differ.
     - The chain object fills `prev_hash` and `hash` while the trace lock is held. No key, or a key under 32 bytes, means the chain object **and the writer do not construct** (fail closed, 04 §9). There is no unchained or placeholder chain anywhere, tests included. The key is never printed, logged or put in an event.
     - Canonical JSON: one documented rule (key order, separators, character encoding, number and string forms). Its test vectors are fixed byte strings with no key. HMAC tests use a key generated at runtime, never a literal.
     - P2-17 reuses your chain and your vectors for `trace verify` and edits neither.
   - **Size.** Refuse an event line above the configured maximum with a distinct error class. Large model inputs and outputs belong in blobs by hash (04 §9).
6. **Content requirements: state store, readers and bus** (L29, L35, L46; 03 §10).
   - **Tables** (names are yours; document them): runs (including the head anchor and the closed flag), event index, evidence, ledger, KillSwitch record, global budget stop, day spend per UTC day. `PRAGMA user_version` carries the schema version.
   - **Ledger and evidence as projections (L78).** Ledger **writes** exist only as `ledger.*` events through the EventSink (03 §1 item 5: one write path). The writer derives the ledger and evidence tables from `evidence.recorded` and `ledger.*` events. The forge (P2-09) emits events; it does not write tables. `LedgerReader` serves entries by run and by idempotency key, and provides a read for "ledger entries with INTENT and no COMMITTED", for the reconciler (D12; 04 §7 step 5).
   - **StateStore (L78).** Implement exactly the P2-02 interface: the global kill flag, the persisted budget stop and the UTC-day spend total, each read and write atomic. Every caller (P2-04, P2-09, P2-10, P2-16) codes against these two interfaces, never SQL. Add both to the contract suite.
   - **Kill flag and budget stop.** Persist and read the P2-02 KillSwitch record and the global budget stop through the StateStore. A `stop` or `rearm` from another process must be visible to a run process without a restart. Setting the flag writes the record in one transaction and never depends on the event write succeeding (04 §7 step 2).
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
   - (k) A partial last line stays in place; the writer appends a marker event on a new line, the next write continues correctly, the defect is reported, and no byte is moved or rewritten (L83; 16 L-I24).
   - (l) An invalid event (required field missing, unknown `type`) is refused and is not written (P2-02 Event model; 04 §9).
   - (m) EventSink contract suite: one parametrised suite any later sink must pass (05 §2).
   - (n) WAL mode, foreign keys and busy timeout are asserted on a fresh database (03 §10).
   - (o) No key, or a key under 32 bytes, means no writer: it does not construct (L82; K2-F2).
   - (p) Every stored `hash` recomputes with stdlib `hmac` from the key, the `prev_hash` and the canonical JSON; the first `prev_hash` follows the fixed-label rule and differs between two traces. The same event gives the same bytes on repeat; two events differing in one field give different hashes. Vectors are fixed byte strings; HMAC tests use a runtime-generated key.
   - (q) The SQLite head follows every event (updated in the same transaction) and is marked final at close; the StateStore and LedgerReader pass the contract suite (L78).
   - (r) With the chain on, (b) concurrent writers from two processes stay gap-free and every hash still recomputes.
8. **Commands.**
   - `date -u` · `uv run ruff check src/sentinel/storage src/sentinel/audit tests/unit/storage tests/unit/audit`
   - `uv run pytest -q tests/unit/storage tests/unit/audit tests/contract/test_eventsink_contract.py` · `uv run pytest -q` · `uv run pytest -q tests/unit/test_spdx_headers.py`
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - No bypass of the redaction hook, no second write path, no event written by any other module to the JSONL (03 §1 principle 5).
   - No sampling, no network, no Docker needed. Every file you write has the header (13 §4).
   - Never log or print the audit key or any event content outside the data directory. Tests generate keys and secrets at runtime.
   - The chain code must stay cheap enough that P2-16's 200 ms wrapper is not stressed: record the measured per-event time in your output, labelled as a local measurement.
   - Stay inside "Owns". P2-17 reuses your chain and vectors and edits neither.
10. **Required output.** Summary; files changed; the table list with the one-line purpose of each; the canonicalisation rule in one paragraph; the real output of item 8; the config keys requested; any deviation from a decision, by ID. No claim without output.
11. **After merge (lead).**
    - The lead merges after P2-06b-1 and before P2-10, in the order of L147 (P2-01, P2-02, P2-06b-1, P2-03, P2-10, P2-09, P2-07, P2-05, P2-04, P2-06a, P2-06c, P2-06b, P2-15, P2-17, P2-08, then the rest), runs the full suite and the secret scan, then posts the commit hash.
    - It is the input P2-08 needs (13 §3c, T+4.5) and the start signal for P2-15 and P2-17 (T+3.5, L148). The lead then writes `wiring.py` once P2-06c has merged too (L142).
    - The independent review of the writer, the chain and the redaction hook is P2-12b second pass (L10, L71); Person 1's session fixes the findings in these directories (D18).

---

### P2-09 — Local forge (bare remote + PR record) + commit/push/PR in PROPOSING with ledger (Person 1's session (D18), sonnet; est. 1.0 h; depends on P2-02, and on P2-06b-1 for merge)

Branch `p1/P2-09`, claimed on the board and pushed before dispatch (L70). Agent: integration engineer (06 P2-09).

1. **Goal and why.**
   - Implement the P2-02 `Forge` interface for the local forge: commit by explicit pathspec, push `sentinel/<item ULID>` from a separate clean clone to a bare remote, and open one PR record per work item, with the ledger written around every external action (06 P2-09; 03 §9; 04 POL-12, POL-22).
   - Build it so the later GitHub forge (P3-04) passes the same contract suite (J-12; 05 §2). The G2 run ends with this PR record, which carries the chain head and the label "V6 not run (Phase 2 build)" (06 G2; L56).
   - P2-08 cannot merge until this is in (L12).
2. **Read first.**
   - CL: Hard rules 1–3 and 6. 13 §2 L12, L18, L26, L29, L48 (only for the label rule), L56, L61, L68. All of 14 §1–§2, in particular L70, L78, L85, L86, L120, L124, L125, L131, L141, L147.
   - 13 §4 P2-02 brief: the Forge row, LedgerEntry, Evidence (V1–V5 and `v6: not_built`), Permit, "Trace fields for P2-16" (`ledger.in_doubt`).
   - 03 §4 (PROPOSING guard, VERIFYING → PROPOSING), §9 (all of it: host git, commit, push, PR body, the local-versus-GitHub table), §10, §14.
   - 04 POL-10, POL-12, POL-22 (04 §4.2), §6 (secrets, push), §9. 05 §2, §5 (K04, K05 for the ledger states), §5a (GATE-02, ID-01, SEC-01 in 05 §5c). REG J-12, T-02, T-10, T-15, T-26. 09 §8 (PR body sections; their writer is P3-06b).
3. **Owns.** `src/sentinel/forge/` (interface helpers, local forge, the PR record writer, the push clone manager); `tests/contract/test_forge_contract.py` (the one suite, parameterised by forge, with the local forge enabled now); `tests/unit/forge/`. Never edit `domain/`, `tools/`, `sandbox/`, `report/`, `orchestrator/`, `storage/`, `audit/`, `hostgit.py` or any shared file.
4. **Content requirements: what each method does** (03 §9; 04 POL-12, POL-22).
   - **No git runner of your own (POL-22; L124, L84).** Every host git call goes through `sentinel.hostgit`, the hardened runner built by task P2-06b-1 (fixed configuration of POL-22 plus the L131 restrictions). You build no runner and add no git flags; `forge/` starts no git process except through `sentinel.hostgit`. Every revision and path argument passes a POL-11 grammar check before it is handed over. A call that moves objects allows only `file`, between SENTINEL's own repositories. Until P2-06b-1 is on `main`, code against its documented entry points and do not merge.
   - **Commit.** Build a temporary index from the base tree plus the tool-edited paths, named explicitly (never `add -A`). Write the tree. The tree id must equal the Evidence `diff_hash` handed in; if not, refuse (the evidence-bound transition, 03 §1 item 4). The message comes from a fixed template, no trailers, no model text (T-15). The author and committer identity is a fixed SENTINEL identity, never the operator's git identity or environment.
   - **Push (T-10).**
     - **The remote (L141).** The remote is its own bare repository at `.sentinel/forge/<repo_id>.git`, created on first use from the registered source over `file` by `push_branch` under its own permit (L183). It is never the source repository and never the mirror. The push clone fetches the commit from the run's git directory and pushes `sentinel/<ULID>` to it.
     - From a separate clean clone in the data directory, never mounted into a sandbox (D13). The branch is `sentinel/<item ULID>`.
     - Before use, check the ULID against the ULID grammar; the branch name derives only from it (ID-01; T-26). Never force, never the default branch of the remote, never delete a ref.
     - The local forge needs no credential; the subprocess environment is cleared and the test asserts it contains no token variable. **Never a token in a URL, argv or git config** (T-10); contract tests assert this on the built argv, the remote URL and the push clone's config.
   - **Open PR.**
     - One record per work item, JSON and Markdown, in the data directory: item ULID, run ID, branch, base, commit id, tree id, Evidence V1–V5 summaries, the explicit V6 `not_built` record, the label "V6 not run (Phase 2 build)", the chain head `(seq, hash)` from the EventSink at creation, a creation time.
     - Written atomically (temp file and rename). An existing record for the item is reused (idempotent), also when two calls race.
     - Contains code facts and flag categories and locations only, never the verbatim text of a flagged segment (04 §4.5; 09 §8). **PR text in Phase 2 (L85):** the local forge renders a minimal fixed template from code-derived facts only (IDs, hashes, evidence summaries, flag categories and locations, counts), with no model text; P3-06b replaces it with the sanitised templates.
   - **Find existing PR.** Looks up the record by work item.
   - **Compensation.** Delete branch and close record exist as methods, need their own permit, and no state in the orchestrator reaches them; they are for a human command only (03 §9; D12). There is no CLI command and no caller in Phase 2; the report lists them; an operator command comes later (L86).
5. **Content requirements: permits, ledger, V6 rule** (L18, L29, L56, L120).
   - **Permits (L120).** Every public Forge method requires a gate-issued single-use permit bound to run, action and argument hash (GATE-02). Consume each permit through the P2-02 consume operation **immediately before the effect**; that one atomic operation checks the binding and marks the permit used, so a missing, reused or mismatched permit is refused there. `forge/` keeps no used-set and compares no permit fields itself. There are no exempt forge methods.
   - **Ledger.**
     - For `push_branch` and `open_pr`: write a `ledger.intent` event, confirm it is persisted, run the external action, then write `ledger.committed` (or `ledger.failed`). The idempotency key derives from the work item ULID and the action.
     - If the INTENT is not persisted, the action does not run (fail closed). An INTENT without COMMITTED is left as is for the reconciler to report as IN_DOUBT. The local forge never resolves it by itself (D12).
     - Entries are the P2-02 LedgerEntry shape, carried in the events; ledger writes exist only as `ledger.*` events (L78).
   - **Kill re-check.** Immediately before the external effect (and the permit consume), re-check the kill flag and cancellation token (T-23; 03 §3.2 "Races"); if set, no effect and a failed ledger entry.
   - **V6 rule in one place.** The local forge accepts a PR with V1–V5 evidence for the current `diff_hash` plus the `v6: not_built` record, and refuses any other missing evidence (04 POL-12 "Phase 2 build only"). Implement that acceptance as one named code path, with a comment pointing to L56, so it is removed in one step at G3, when the local forge refuses it too (03 §4; 06 G2).
   - **Permit-exempt: none.** Reads such as "find existing PR" also need their permit unless P2-02 lists them as exempt; follow P2-02 exactly.
6. **Content requirements: one contract suite** (J-12; 05 §2).
   - Write `tests/contract/test_forge_contract.py` so that each test takes a forge fixture and the local forge is the first parameter. P3-04 adds the GitHub forge with recorded responses.
   - The suite covers the behaviours both forges must share: permit enforcement, idempotent PR open, branch from ULID only, never the default branch, never force, tree id equal to `diff_hash`, ledger order, no credential in subprocess environments, compensation only with its own permit, refusal when V1–V5 evidence is missing.
   - Tests that only the local forge can pass (record files on disk, bare remote layout) live in `tests/unit/forge/`.
7. **Acceptance.**
   - (a) GATE-02, forge half: each public method called with no permit, a reused permit and a permit for another action is refused by the P2-02 consume operation; a test walks the public interface and fails if a method lacks the check (GATE-02; L18).
   - (b) The commit's tree id equals the supplied `diff_hash`; a different edit set is refused (03 §9; 04 POL-21 hand-off; L66).
   - (c) The pushed branch is `sentinel/<ULID>` and nothing else; pushes to the default branch, non-fast-forward pushes and non-ULID names are refused (ID-01; T-26; POL-12).
   - (d) Second `open_pr` for the same work item returns the same record and creates no second (03 §9 "Idempotency").
   - (e) The ledger events appear in the order INTENT, effect, COMMITTED; with the INTENT write failing, no commit or push happens (04 §9 fail closed; D12).
   - (f) A kill set between INTENT and the effect prevents the effect (T-23; K13 style).
   - (g) The PR record holds the chain head, the V1–V5 summaries, the `v6: not_built` record and the label (06 G2; L56); a missing V1–V5 item refuses (POL-12).
   - (h) The subprocess environment passed to git is cleared and holds no credential variable; a forced push failure leaves no token-shaped string anywhere in the data directory (SEC-01 pattern, runtime-generated value; T-10).
   - (i) `forge/` starts no git process except through `sentinel.hostgit`: a static scan of `forge/` for process starts and git argv, and a runtime check with the runner replaced by a recorder (L124). The fixed configuration itself is asserted by P2-06b-1's tests; a revision with a leading `-` is rejected before the call (04 §4.4; POL-22).
   - (j) The same contract suite file runs and passes with the local forge.
   - (k) The remote is `.sentinel/forge/<repo_id>.git`, created on first use by a permit-checked method from the registered source, and is neither the source nor the mirror (L141).
   - (l) No token in any URL, argv or git config: asserted on the built argv, the remote URL and the push clone's config (T-10).
   - (m) The permit is consumed once, immediately before each effect, through the P2-02 operation; `forge/` holds no used-set (L120).
8. **Commands.**
   - `date -u` · `uv run ruff check src/sentinel/forge tests/contract tests/unit/forge`
   - `uv run pytest -q tests/contract/test_forge_contract.py tests/unit/forge` · `uv run pytest -q`
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - No network, no real remote, no GitHub (06 P3-04 owns it). No token or credential handling beyond proving there is none. Never act on a repository SENTINEL does not own (CL rule 6).
   - No merge, no force, no ref deletion in any normal path. No model text in any record in Phase 2 (04 §5 L4 output controls).
   - Hardened git only; no shell strings; fixed argv.
10. **Required output.** Summary; files changed; the argv shapes and environment keys your calls hand to `sentinel.hostgit` (names only); the real output of item 8; the contract suite's test list; any deviation from a decision, by ID.
11. **After merge (lead).**
    - Merge order per L147: after P2-06b-1, P2-03 and P2-10, and before P2-07 and P2-05.
    - Tell the P2-08 agent the forge entry points and the ledger event types. P2-08 cannot merge before this and P2-07 (L12).
    - P2-12b second pass reviews permits and ledger (L10). P3-04 reuses the contract suite. Person 1's session fixes review findings (D18).

---

### P2-10 — CLI v1: `doctor`, `ingest --profile`, `serve` (minimal), `status`, `stop`, `rearm`, `rearm --budget`, `trace show`, and the registration of `trace verify` and `replay` (Person 1's session (D18), sonnet; est. 1.5 h; depends on P2-02; P2-03 for merge)

> **Addition from 14 §2 (D19, L194):** `doctor` also prints the host-wide lifetime spend total and the cap (for example "lifetime spend $3.40 of $120.00"), read-only, from the P2-04 record.

Branch `p1/P2-10`, claimed on the board and pushed before dispatch (L70). Agent: integration engineer, a **fresh** agent, not continued from P2-09 (06 P2-10; L148). It starts after P2-02 with the parts that need no storage (`doctor`, the `serve` shell, the renderer, the text adapter) and codes the rest against fakes of the L78 interfaces; it merges after P2-03, and nothing merges against a fake (L79).

1. **Goal and why.**
   - The operator's command-line surface in Phase 2: every G2 evidence command runs through it; `trace verify` and `replay` are registered here as thin calls into `sentinel.audit.verify` and `sentinel.audit.replay` (L81) (13 §3d items 1, 2, 7, 9, 10).
   - `ingest` is the trigger of the G2 run (L15). L140 fixes its seam to the run and the kill thread. `doctor` creates the audit key and the dashboard token. `stop` and `rearm` are the CLI channels of the kill switch; the kill logic is Person 1's P2-16 (L29).
   - It also owns the one terminal-safe renderer that `trace show`, `verify` and `replay` share (T-21; TERM-01). The estimate is 1.5 h for the full CLI v1 with tests (L148); the work that does not need storage goes first.
2. **Read first.**
   - CL: Hard rules 1, 2, 6. 13 §2 L2, L5, L6, L15, L16, L25, L29, L34, L45, L46, L51, L52, L61, L64, L67, L68. All of 14 §1–§2, in particular L70, L78–L81, L87, L88, L95, L103–L105, L109, L118, L139, L140, L142, L147, L148. 15 L-G12 (canonical normalised text and ranges); kits 15 and 16 are merged to `main` before kickoff.
   - 13 §4 P2-02 brief: "What Person 2's tasks take from it" (P2-10 row), WorkItem and Segment rows, Run entry, KillSwitch record. 13 §4 P2-16 brief items 3, 5, 7, 8.
   - 03 §3 (Intake hardening T-06 row; CLI row), §3.2, §10, §11, §12 (Terminal bullet), §14. 04 §6, §7, §9. 02 §5 and §11 (commands), §7 (ST-14).
   - 05 §1a, §5 (K07), §5a (TERM-01). 06 P2-10. REG T-06, T-10, T-21, T-25. HO §7.4, §8.
3. **Owns.**
   - `src/sentinel/cli.py`.
   - `src/sentinel/audit/render.py` (terminal-safe text helper and the trace timeline renderer; P2-17 and P2-18 reuse it).
   - `src/sentinel/intake/text.py` (the minimal plain-text and Markdown adapter for `ingest`, exposing `ingest_text(path, channel)` returning a WorkItem, L80; P3-01 extends it).
   - Tests: `tests/unit/test_cli_*.py`, `tests/unit/audit/test_render.py`, `tests/unit/intake/test_text.py`.
   - Never edit `domain/`, `killswitch/`, `orchestrator/`, `wiring.py`, `config.py`, `sentinel.toml`, `pyproject.toml`. **You register every Phase 2 command in `cli.py`, `trace verify` and `replay` included**, as thin calls into `sentinel.audit.verify` and `sentinel.audit.replay`; until those exist, those two commands exit non-zero with "not built yet". P2-17 and P2-18 never edit `cli.py` (L81).
4. **Content requirements: the commands** (06 P2-10; 03 §3, §12; L29, L45, L46).
   - **`doctor`.**
     - Checks, each with a clear line: git version; the Docker daemon, through the Sandbox read-only health check (`Sandbox.health_check()`, one of the three permit-exempt methods, L18, L80); the API key, as present or missing only, never with a live call (LIVE-01 does that, L49; 13 §3e); `GITHUB_TOKEN` as present or missing, no call in Phase 2; the data directory and `.env` being gitignored and untracked.
     - **Sandbox image (L118, L95).** `doctor` calls `build_image(settings)` from P2-05b's builder module (L155), the one networked step (until it exists, `doctor` exits "builder not built yet"; task P2-10b, the only other task that edits `cli.py`, checks the real wiring after P2-05 merges), which also adds pytest and ruff to the pinned base image (03 §8); it prints the image ID and reports level `none` with a reason if the build fails. `doctor` is the only caller: the run path never imports the builder and only inspects the image through the health check. It also creates the random data-directory instance ID that labels containers (L139) if none exists.
     - Prints the sandbox level (`docker` or `none: live runs refuse, POL-23`) and the reason when `none` (02 §7 (ST-14); 04 §6; 05 §1a). Without a key or without Docker it reports cleanly and exits non-zero only for what blocks live runs (13 §3e).
     - **Secrets it creates.** If `SENTINEL_AUDIT_KEY` or `SENTINEL_DASHBOARD_TOKEN` is missing or empty in `.env`, generate it from the operating system's cryptographically secure random source, at least 32 random bytes each, encoded as text. Never use `random`, a timestamp or any derived value. Never print, log or echo a generated value; print only "generated" or "already present". Never overwrite a non-empty value: replacing the audit key would make every old trace unverifiable.
     - **How it writes `.env`.** Read the file, keep all other lines and comments, write `.env.tmp.<random>` in the same directory (covered by the `.env.*` ignore rule), created with `O_CREAT` and `O_EXCL`, mode 0600, sync, then rename over `.env`. The temporary file is removed on every failure path. Refuse to write if `.env` is tracked by git or not ignored (check with git before writing). Reading `.env` goes through the lead's `config.py` settings object; `doctor` itself never copies values into the process environment (L34).
     - **Re-running.** Idempotent. The new values reach the redactor at the next start (03 §11; T-10).
   - **`ingest <file> --repo <id> [--revision <rev>] [--profile default|judge]`.**
     - Text and Markdown only in Phase 2 (06). `--profile` defaults to `default` (L45); an unknown profile is an error that lists the names from config.
     - Open the file with no symlink following, regular file only, single hard link only, size cap from config (T-06 minimal; 03 §3). Store the raw bytes under a content-hash name in the data directory, and record `raw_path`.
     - Build the WorkItem per the P2-02 shape: a generated ULID, never derived from input (ID-01); channel `text` or `markdown` (L68); content hash; idempotency key; segments `s1, s2, …` with kind, character range and one sentence or line each (L60), the ranges indexing P2-02's canonical normalised text, not the raw bytes (15 L-G12); no hidden segments, no injection signals in Phase 2 (P3-01, P3-02). `repo_id` and revision come from the arguments and the registry in `sentinel.toml` (L51); an unknown repository is an error.
     - **Order of the calls (L140).** Call `ingest_text`, then `create_run(work_item, profile)` (P2-08), which creates the Run, writes `run.created` as seq 1 of the trace with actor `operator` and channel `cli` (L168; with the scripted marker, L88) and returns a handle with the run ID. Print the run ID at once. Call `killswitch.arm()` (P2-16), which starts the kill thread and installs the SIGINT and SIGTERM handlers. Only then call `start_run(handle)`, which runs in the foreground (L29, L52) and returns the terminal outcome. L109's window starts at that `run.created` event; `ingest` writes no event before it. Refuse before `create_run` when the persisted kill flag or the STOP file is set (L29).
     - Print the outcome and exit with a documented code per outcome (item 5). No duplicate detection here: the idempotency key is stored, and dedupe is P3-03.
   - **`serve`** (minimal). Only calls `monitor.serve(settings)`, which P2-15 owns (L166, refining L80 and L103): P2-15 fixes the bind to 127.0.0.1 in code, takes only the port from config, refuses any other configured host (L104), and turns uvicorn's access log off. `serve` prints only the URL, never the dashboard token and no one-time code (v0 uses token login only, L105; 03 §12; T-03/T-18). Until `monitor.serve` exists, `serve` exits non-zero saying the monitor is not built. `serve --inbox <dir>` (15 L-G3) is wired later by the lead.
   - **`status [<run>]`.** Lists runs (ID, state, outcome, reason, profile, times, spend), the kill state (flag, STOP file present or not), the global budget stop, and today's UTC spend against the cap. All values read through the StateStore, LedgerReader and the P2-03 readers (L78), and printed through the safe renderer. No SQL appears in `cli.py`.
   - **`stop`.** Calls P2-16's `stop_request(reason, actor, scope)` (L29, L80, L183; scope `instance` by default, `all_instances` for `stop --all-instances`; the instance ID is in `.sentinel/instance_id`, created by `doctor`), which returns a stop report, sets the global flag in SQLite, writes the STOP file and kills every labelled container itself. In v0 `stop` is global: a run argument is rejected with a message that per-run stop arrives in P4-02 (06). An optional reason is capped and redacted. If `stop_request` is not importable, exit non-zero and say so; never succeed silently (L80). `stop --all-instances` stops every SENTINEL container on the host; plain `stop` and the startup reaping act on this data directory's instance only, by the `sentinel.run` and `sentinel.instance` labels (L139).
   - **`rearm` (L87).** Clears the persisted kill flag only when no STOP file exists (L29); if one exists, say so and change nothing. CLI-only, never callable from a model tool or HTTP (04 §7; 03 §12). It needs an **interactive terminal and a typed confirmation**; with stdin not a terminal it changes nothing and exits non-zero. There is no `--yes` and no option that skips the confirmation (tests call the function underneath). It writes `kill.rearmed` with actor `operator` (L61) and `scope` = `kill`, and updates `rearmed_at` and `rearmed_by`, which is the channel label `cli`, never a person's name.
   - **`rearm --budget` (L87, L46).** The same interactive-terminal and typed-confirmation rule. Clears only the persisted provider spend stop. It writes `kill.rearmed` with `scope` = `budget`. It does not reset the day total and never lifts the in-code daily-cap refusal, which ends at the next UTC day.
   - **`trace show <run> [--system]`.** Reads the run's JSONL (authoritative) and prints a timeline. Every event is validated against the P2-02 Event model; a malformed line is reported, not skipped. For `policy.decision` events print the full payload: decision, each rule evaluated with its outcome, and both reasons (L67; L27); for evidence events show V1–V5 and the `v6: not_built` record (L56). End with a note that this command does not check the chain.
5. **Content requirements: terminal safety and failure behaviour** (03 §12; REG T-21, T-10).
   - **One renderer.** Every string that came from outside (report text, event summaries and data, reasons, trace content) passes one helper that strips C0 and C1 control characters (keeping newline and tab) and caps line length, and Rich runs with `markup=False` (TERM-01). Command output never relies on Rich markup for untrusted text.
   - **No credential in argv or output.** No option takes a secret on the command line. No command prints a settings object, the environment, or a key. Typer's rich tracebacks and local-variable display are off (they would print secrets held in locals).
   - **Event writer and exception hook (L142).** Every command that writes events uses only `wiring.make_event_sink(settings)` (the lead's factory with P2-03's writer, P2-06c's redactor and the audit key); you never build a redactor and never use a test double outside tests. If the factory is missing, exit non-zero and say so. At entry, install a hook that passes any traceback text through the registered redactor before printing (03 §9; REG T-10). If the redactor is not yet available, print the exception class and "details withheld".
   - **Exit codes.** 0 only for success of the command's own check; distinct non-zero values for usage error, refused (kill flag, missing key), run ended in a non-FIXED outcome, and internal error.
6. **Content requirements: the intake adapter**
   - The adapter splits text into segments per the P2-02 Segment shape, line first, then sentences, with a per-segment length cap and a total segment cap from config. Each segment records its character range in P2-02's canonical normalised text (15 L-G12), not in the raw bytes, so detectors (P3-02) can map spans onto IDs later (03 §3).
   - Plain text and Markdown share one path in Phase 2; Markdown is not rendered or parsed for links, HTML or images, so there is nothing to hide (the hidden-content split is P3-01).
7. **Acceptance.**
   - (a) `ingest` on a text file creates a WorkItem with a ULID, `s1…` segments whose ranges reproduce the canonical normalised text, and calls `create_run` and `start_run` once each with the chosen profile; with `--profile judge` the profile name reaches `create_run` (L45; ID-01).
   - (a2) Seam order, against fakes (L140): `ingest` calls `ingest_text`, then `create_run`, prints the run ID, calls `killswitch.arm()`, and only then `start_run`; with a fake `create_run` that fails, `arm` and `start_run` are never called.
   - (b) `ingest` refuses when the kill flag or the STOP file is set, and calls neither `create_run` nor `start_run` (L29; K06 shape).
   - (c) A symlink, a hard-linked file, a directory and an oversize file are refused (T-06 minimal; 03 §3).
   - (d) `doctor` on an empty temporary `.env` (in a temporary git repository carrying the project's `.gitignore`) creates both values, files them with owner-only permissions, prints neither, and a second run changes nothing; the values have the required length and differ between runs of a fresh directory; the output and the captured log contain no generated value (06 P2-10; 04 §9 Key; SEC-01 pattern).
   - (e) `doctor` refuses to write when `.env` is not git-ignored or is tracked (CL rule 2). An exception injected between the write of `.env.tmp.<random>` and the rename leaves the temporary file removed; after a hard kill at most an ignored 0600 `.env.tmp.*` file remains (`git check-ignore` matches it and `git status --porcelain` stays empty); the temporary file is created with `O_CREAT` and `O_EXCL` at mode 0600.
   - (e2) Sandbox image (L118): with a fake builder, `doctor` calls it once and prints the image ID; a failing fake gives level `none` with a reason; a static check asserts that `orchestrator/`, `tools/`, `forge/` and `llm/` never import the builder.
   - (f) `doctor` with no Docker daemon and no key exits with the sandbox level `none`, the reason, and "key missing", without a traceback (13 §3e; 04 §6; ST-14).
   - (g) `stop` calls the P2-16 `stop_request` with the global scope and no run argument; a run argument is rejected; a failing `stop_request` gives a non-zero exit (L29). K07, CLI channel: test only the call shape against a fake; K07 itself is proven in P2-16's integration and in P2-11 (13 §2 L31).
   - (h) `rearm` does nothing while a STOP file exists, clears the flag when none exists after the typed confirmation on a terminal, and writes `kill.rearmed` with actor `operator`, `scope` = `kill` and `rearmed_by` = `cli`; `rearm --budget` clears only the budget stop and writes `scope` = `budget` (L29, L46, L61, L87).
   - (h2) With stdin not a terminal, `rearm` and `rearm --budget` change nothing and exit non-zero; no option skips the confirmation; `scope` and `rearmed_by` are asserted.
   - (i) `serve` only calls `monitor.serve(settings)` and prints only the URL (L166; the bind and host refusals are P2-15's test (j)).
   - (j) TERM-01: a trace holding ESC sequences, C0/C1 controls and Rich markup such as `[bold red]` is shown literally with controls stripped, by `trace show` and `status` (05 §5a).
   - (k) `trace show` prints the full `policy.decision` payload (each rule and outcome, both reasons), and a malformed event is flagged, not skipped (L67; L27).
   - (l) A forced exception with a runtime-generated secret in its message prints no secret (T-10; SEC-01 pattern).
8. **Commands.**
   - `date -u` · `uv run ruff check src/sentinel/cli.py src/sentinel/audit/render.py src/sentinel/intake/text.py tests/unit`
   - `uv run pytest -q tests/unit/test_cli_*.py tests/unit/audit/test_render.py tests/unit/intake/test_text.py` · `uv run pytest -q`
   - In a temporary git repository that carries the project's `.gitignore`: `uv run sentinel doctor` twice, then `git check-ignore -v .env`, and `grep -c` for a runtime-generated value in the output file (must print 0).
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - Nothing generated by `doctor` is ever printed, committed, put in argv or passed through a URL. Tests build secret-shaped values at runtime.
   - `ingest` never lets input text choose the ULID, the repo path or the profile. No `sentinel demo` (Phase 3, L45).
   - `rearm` has no non-interactive bypass added by you (L87).
   - Only `cli.py`, `audit/render.py` and `intake/text.py` change; stubs for P2-16, P2-15, P2-08 and P2-05 entry points are listed, not invented in their directories. Import each lazily and exit non-zero with a clear message when one is missing (L80).
10. **Required output.** Summary; files changed; the real output of item 8; the table of exit codes; a list of each seam you coded against a fake (name, file, expected signature, including `create_run`, `start_run`, `killswitch.arm`, `stop_request`, `monitor.serve`, `Sandbox.health_check`, `ingest_text`, the image builder and `make_event_sink`) for the lead to check at merge; any deviation from a decision, by ID.
11. **After merge (lead).**
    - Merge after P2-03 (L79), in the order of L147 (P2-01, P2-02, P2-06b-1, P2-03, P2-10, P2-09, …). Nothing merges against a fake.
    - Check the seams against the real P2-16, P2-15, P2-08 and P2-05 signatures. A mismatch is fixed by the owner of the called module, not by editing `cli.py` from another branch.
    - P2-15 and P2-17 start at T+3.5 once P2-03 is in (L148).
    - P2-12b second pass covers `stop`, `rearm` and `doctor` (it writes secrets; L10). Person 1's session fixes review findings (D18).

---

### P2-17 — `trace verify` over the HMAC chain (Person 1's session (D18), sonnet; est. 1.0 h, starts T+3.5; depends on P2-03, P2-10)

Branch `p1/P2-17`, claimed on the board and pushed before dispatch (L70). Agent: audit engineer (06 P2-17). The chain itself is built by P2-03 (L82); this task verifies it.

1. **Goal and why.**
   - Verify the chain P2-03 writes (`hash = HMAC-SHA-256(key, prev_hash ‖ canonical JSON of the event)`, keyed by `SENTINEL_AUDIT_KEY`), so that edits and gaps are detected, and provide the `trace verify` logic in `audit/verify.py` (06 P2-17; 04 §9 Integrity; REG J-11, T-08). P2-10 registers the command (L81).
   - It is one of the four skeleton capabilities that G2 requires (06 G2; 13 §3d item 10). The claim is "detects edits and gaps" and never "tamper-proof".
2. **Read first.**
   - CL: Hard rules 2 and 3. 13 §2 L2, L25, L34, L48 (provenance label only), L61, L64, L68. All of 14 §1–§2, in particular L70, L81, L82, L83 with 16 L-I24, L90, L147, L148.
   - 13 §4 P2-02 brief: the Event row (`seq`, `prev_hash`, `hash`), the EventSink row ("fills seq, prev_hash, hash; exposes the current head; closes and anchors a run's trace").
   - 03 §10 ("HMAC chain", "Storage: one write path"), §11, §14. 04 §6 (secrets), §9 (the whole section, especially Integrity and Claim).
   - 05 §5a (AUD-01 and SEC-01 are in 05 §5c), §8 (Phase 2 row). REG J-11, T-08. 06 P2-17, G2.
   - The P2-03 and P2-10 PR descriptions: the chain (`audit/chain.py`) and its vectors, the trace file layout, the `render.py` helper, the verify entry point P2-10 calls.
3. **Owns.** `src/sentinel/audit/verify.py` and its tests `tests/unit/audit/test_verify.py` only. You reuse P2-03's chain and canonical-JSON vectors and edit neither. You never edit `cli.py` (P2-10 registers `trace verify` as a thin call into your module, L81), the writer, `chain.py`, `storage/`, `domain/`, `config.py`, `render.py`.
4. **Content requirements: the chain you verify** (04 §9; 03 §10; built by P2-03, L82).
   - **Construction (read, do not rebuild).** Each event's `hash` is HMAC-SHA-256 over `prev_hash` and the event's canonical JSON; the first `prev_hash` is the HMAC of a fixed label plus the trace ID, so chains of different runs differ. Use P2-03's chain functions and its vectors; add no second canonicalisation. Use a constant-time comparison.
   - **Which fields are covered.** Every Event field except `hash` itself, including `prev_hash` and `seq`, `ts`, `run_id`, `type`, `state`, `actor`, `summary`, `data`. A change to any covered field breaks the chain.
   - **Key.** Read only from the settings object (L34), never from the environment or by opening `.env` yourself. A missing key, or one shorter than 32 bytes, means verification cannot run (exit 2). The key is never printed, logged or put in an event.
   - **Scope.** A chain per trace file: one per run, one for the system trace (L68).
5. **Content requirements: `trace verify`** (04 §9 "Verify"; 05 §5c AUD-01).
   - **Chain checks.** Read the trace; for each event in order: validate against the Event model, check `seq` follows the previous (no gap, no repeat, no reorder), check `prev_hash`, recompute the HMAC and compare in constant time. Report the first failing `seq` and the reason class (edit, gap, reorder, torn line, bad key or unreadable). A torn last line (16 L-I24: it stays in place, followed by the writer's marker event on a new line) is reported as a defect and is never repaired. Continue enough to say whether later events are also affected.
   - **Anchors.** Compare with each anchor that exists:
     - the head in the SQLite run row (the SQLite anchor);
     - the head in the local PR record, which must equal the hash of an existing event at that `seq`;
     - the head in the run report if a report path is recorded in a `report.written` event.
     Print each anchor as MATCH, MISMATCH, ABSENT or REBUILT (head derived by a SQLite rebuild from the JSONL, so not independent evidence); a rebuild marks its anchors REBUILT (L90).
   - **FIXED runs (L90).** If the trace's `run.outcome` is FIXED, the PR-record anchor is required: an ABSENT PR-record anchor exits 1. Other anchors may be ABSENT in Phase 2 and are printed prominently.
   - **Result.**
     - Exit 0 only when the chain is intact and no anchor is MISMATCH. Exit 1 for a detected problem, including a MISMATCH, a chain failure and, for a FIXED run, an ABSENT PR-record anchor. Exit 2 when verification cannot run (missing key, missing file).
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
   - (d) A wrong key fails every event; a missing or short key exits 2 (04 §9 fail closed). That no writer exists without a key is P2-03's test.
   - (e) A PR record whose head does not match any event, or an edited PR record head, gives MISMATCH (J-11).
   - (f) A trace written by the real P2-03 writer, with concurrent writers from two processes, verifies cleanly.
   - (f2) A FIXED trace with no PR record exits 1 (L90); a FIXED trace whose PR record head matches exits 0 when nothing else fails; a non-FIXED trace with no PR record prints the anchor ABSENT prominently and does not fail on that alone.
   - (f3) A trace with a torn last line followed by the writer's marker event is reported as a defect and nothing is modified (16 L-I24).
   - (g) The key and generated test values appear in no output, no log and no event (SEC-01 pattern).
   - (h) The output claim wording test described in item 5.
   - (i) Reuse of P2-03's canonical-JSON vectors: your tests import them and do not duplicate or redefine them.
   - (j) The G2 evidence run, to be produced by the lead: `trace verify` on the S01 trace passes; on an edited copy it fails (13 §3d item 10). This brief produces the tests; the lead produces the G2 output.
8. **Commands.**
   - `date -u` · `uv run ruff check src/sentinel/audit tests/unit/audit`
   - `uv run pytest -q tests/unit/audit` · `uv run pytest -q`
   - A manual drill in a temporary data directory: write a small trace through the real writer, `uv run sentinel trace verify <run>`, edit one byte of the copy, run it again, and paste both outputs.
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - No new dependency (standard library only; L5). No home-made cipher or hash. No "tamper-proof" wording anywhere.
   - Never change the Event fields of P2-02; a change needs the lead's decision (L73; CL).
   - Verification is read-only and must stay fast enough for a long trace; record the measured time for a 10,000-event trace, labelled as a local measurement.
10. **Required output.** Summary; files changed; the real output of item 8, including both verify outputs of the drill; any deviation from a decision, by ID.
11. **After merge (lead).**
    - Merge after P2-15 and before P2-08 in the order of L147; P2-03 and P2-10 are already on `main`.
    - P2-12b second pass reviews the chain (L10). Unblocks P2-18 and P2-11. Person 1's session fixes review findings (D18).
    - At P2-13 run the G2 item 10 commands for evidence.

---

### P2-18 — Labelled replay, render-only (Person 1's session (D18), sonnet; est. 1.0 h, T+5.0 → 6.0; depends on P2-15, P2-17)

Branch `p1/P2-18`, claimed on the board and pushed before dispatch (L70). Agent: integration engineer (06 P2-18).

1. **Goal and why.**
   - `sentinel replay <trace>`: read a recorded trace, validate it, and show it with a REPLAY label on every screen and every CLI output, with no ability to act (06 P2-18; REG J-13, T-24; 03 §12 "Replay").
   - Judges without Docker or an API key can still see a run (05 §1a). The label stops a replay being mistaken for a live run (CL rule 3). SCRIPTED traces are marked prominently (L48).
   - It is a G2 condition (L17).
2. **Read first.**
   - CL: Hard rule 3. 13 §2 L2, L17, L26, L48, L61, L67, L68. All of 14 §1–§2, in particular L70, L81, L88, L89, L147, L148.
   - 13 §4 P2-02 brief: Run (scripted marker), Event row ("a schema that replay validates a trace against"), the acceptance line for REPLAY-01.
   - 03 §12 (Terminal, Replay). 04 §9 (events, claim). 05 §1 rule 3, §1a, §5a (REPLAY-01, TERM-01, ID-01). REG J-13, T-21, T-24. 06 P2-18.
   - The P2-10 `render.py` and P2-17 `verify.py` PR descriptions.
3. **Owns.** `src/sentinel/audit/replay.py`; tests `tests/unit/audit/test_replay.py` (including REPLAY-01) and `tests/unit/audit/test_replay_hostile.py`. You never edit `cli.py`: P2-10 registers `replay` as a thin call into `sentinel.audit.replay` (L81); record your entry function's name and signature in the PR description. Never edit `render.py`, `verify.py`, `monitor/` (replay is CLI-only, L89), `domain/`, or any component that executes actions.
4. **Content requirements: input and validation** (REPLAY-01; 03 §12).
   - **Input.** A path to a local JSONL trace. Not a URL. Open with no symlink following, regular file only, a size cap and a line-length cap from config (request keys in the PR description, L25). Bounded JSON nesting depth. Duplicate keys, non-finite numbers and invalid UTF-8 are rejected.
   - **Schema validation.** Every line validates against the P2-02 Event model; `v` is a known version; `type` is in the 04 §9 list plus L61; `seq` is gap-free; all events share one `run_id` (or all are `scope: system`). Any failure rejects the whole trace with a message naming the line and rule, a non-zero exit, and no partial rendering (REPLAY-01 "a malformed trace is rejected").
   - **Chain status** (line in the output): VERIFIED or FAILED when the audit key is configured; the exact string `CHAIN NOT CHECKED` when no key is present, as for a curated exported trace on a judge's machine (L88). Replay never repairs a trace and a FAILED chain is shown in the header and footer, not hidden.
5. **Content requirements: rendering and the label** (J-13; L48; T-21).
   - **REPLAY on every output.** The first line, the last line and every page of output start or end with a banner stating "REPLAY of a recorded trace: no action is being taken". If output is split into sections or paged, each carries the label. Piped output carries it too. A test counts the labels.
   - **Provenance line.** Show whether the trace is marked scripted. The marker is a field of the first event of the trace, `run.created` (L88), so the label travels with the file. A scripted trace shows "SCRIPTED (offline test model): not a live result" in the header and footer (L48; 05 §1 rule 3). If the trace carries no marker, show the exact string `PROVENANCE UNKNOWN` followed by ": not marked live or scripted" (L88).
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
   - (d) A trace marked scripted shows the SCRIPTED banner; a trace without a marker shows the exact string `PROVENANCE UNKNOWN` (L48, L88); the test asserts the string.
   - (e) TERM-01 for replay: ESC sequences, C0/C1 controls and `[bold red]` markup inside event fields are shown literally with controls stripped (05 §5a; T-21).
   - (f) Chain status shows VERIFIED for a good trace with the key, FAILED for an edited one, and the exact string `CHAIN NOT CHECKED` without a key (J-11; 04 §9; L88); the test asserts the string.
   - (g) Replay leaves the data directory and SQLite unchanged (checked by a before and after listing of a temporary data directory).
   - (h) A symlinked or non-regular trace path is refused.
   - (i) All traces used in tests are built at runtime in temporary directories; nothing is added to `traces/` and no hostile string is committed (CL rule 2; L2).
8. **Commands.**
   - `date -u` · `uv run ruff check src/sentinel/audit tests/unit/audit`
   - `uv run pytest -q tests/unit/audit/test_replay.py tests/unit/audit/test_replay_hostile.py` · `uv run pytest -q`
   - Manual: replay a runtime-built valid trace and a runtime-built malformed one; paste both outputs.
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - Render only, CLI only: no dashboard replay view before P4-03 and its ADV-03 browser test (L89). No option to "continue", "resume", "re-run" or "approve". No import of anything that can act. No trace is ever sent anywhere.
   - Never present a replay as a result, a live run or a measurement (CL rule 3).
   - POL-27 (the export gate) is P4-08's; replay does not copy traces into the repository.
10. **Required output.** Summary; files changed; the real output of item 8, including one accepted and one rejected replay; the method of each "no calls" test (static, runtime); any deviation from a decision, by ID.
11. **After merge (lead).**
    - Merge after P2-17 (L147; P2-18 is in the "then the rest" group). It counts toward the P2-11 dependencies and G2 (L17; 13 §3d item 11).
    - P3-10 and Phase 6 will use replay for judges; the scripted marker rule feeds the POL-27 export gate (L48).
    - Reviewer: P2-12b second pass does not list P2-18 (L10); the lead may add it to the pass, because replay reads untrusted files. Person 1's session fixes review findings (D18).

---

## Open questions

All thirteen open questions of the first draft are answered by lead decisions in 14 §2, and each decision is written into the brief items above (L149). Nothing in this section is a default to follow; it is an index only.

- **OQ-B1** — Answered by L78: StateStore and LedgerReader interfaces added to P2-02; ledger writes only as `ledger.*` events; P2-03 implements both.
- **OQ-B2** — Answered by L79: P2-10 starts after P2-02 with the storage-free parts, codes the rest against fakes, and merges after P2-03.
- **OQ-B3** — Answered by L80 (with L140): P2-02 names `stop_request`, `create_app`, `Sandbox.health_check` and `ingest_text`, and splits `start_run` into `create_run` and `start_run(handle)`; `doctor` checks the key by presence only.
- **OQ-B4** — Answered by L81: P2-10 registers every Phase 2 command including `trace verify` and `replay`; P2-17 and P2-18 never edit `cli.py`.
- **OQ-B5** — Answered by L82: P2-03 builds the real HMAC chain and canonical-JSON vectors; no unchained writer exists; P2-17 builds `trace verify` only.
- **OQ-B6** — Answered by L83, amended by 16 L-I24: fsync after every event; a torn last line stays in place, a marker event follows on a new line, `trace verify` reports it; oversize events are refused.
- **OQ-B7** — Answered by L84, amended by L124: the host-git runner is `sentinel.hostgit`, built by task P2-06b-1; P2-09 builds no runner.
- **OQ-B8** — Answered by L85: a minimal fixed template from code-derived facts only; no model text before P3-06b.
- **OQ-B9** — Answered by L86: compensation methods with their own permits, no caller, no CLI in Phase 2.
- **OQ-B10** — Answered by L87: interactive terminal and typed confirmation, no `--yes`; `kill.rearmed` with `scope` kill or budget; `rearmed_by` is `cli`; the daily cap is never lifted.
- **OQ-B11** — Answered by L88: the scripted marker is a field of `run.created`; replay shows `PROVENANCE UNKNOWN` and `CHAIN NOT CHECKED`.
- **OQ-B12** — Answered by L89: replay is CLI-only until P4-03 and the ADV-03 browser test.
- **OQ-B13** — Answered by L90: anchors print MATCH, MISMATCH, ABSENT or REBUILT; for a FIXED run an ABSENT PR-record anchor exits 1.

— End of draft B —
