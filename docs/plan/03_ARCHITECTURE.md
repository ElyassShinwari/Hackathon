# 03 — Architecture

> **Planning record.** This file was written before or during the build to plan the work, and it is kept for transparency (decision L-L17). Where it differs from the shipped project, the README, `AGENT.md`, `SAFETY.md`, the code and the committed traces are authoritative.

> Planning document; no code. Revised in P1-07 (2026-11-25) from the resolution register [`docs/reviews/P1-07_resolutions.md`](../reviews/P1-07_resolutions.md). Authority follows 00 §3: the binding decisions (D1–D19, register §1 and §7a) win over plan text; the rest of the register is the historical record. IDs such as D13, J-03, T-02, Q4 and C2 are register rows. API facts and prices: [`12_LLM_API_FACTS.md`](12_LLM_API_FACTS.md). Prompts and schemas: [`09_PROMPT_SKETCHES.md`](09_PROMPT_SKETCHES.md).

## 1. Principles
1. **One choke point.** Every action, requested by the model or started by code, passes the **ToolGate** (§3.1): log request → kill → budget → state allowlist → policy → log decision (fail closed) → kill re-check → execute with a single-use permit → log result.
2. **Models propose, code disposes.** External and irreversible actions (push, PR, drafts) are executed by deterministic code from validated state, never as a model tool call. In P0 every published text comes from templates.
3. **Untrusted by default.** Intake content, repository content, tool output and model output derived from them are data. They never change permissions and never enter a system prompt. A trusted repository does not make model-written code trusted: it runs only in the network-isolated Docker sandbox (D13).
4. **Evidence-bound transitions.** A state change requires recorded evidence; e.g. PROPOSING requires V1–V6 for the *current* diff hash (the one labelled exception, a Phase 2 local-forge PR before V6 exists, is in §4).
5. **Everything is an event, written once.** One write path feeds the audit trail (authoritative), the SQLite state, the live monitor and the reports (J-12).
6. **Bounded everything.** Steps, tool calls, wall time, tokens, dollars, retries, input and output sizes, disk.
7. **Fail closed.** An unknown situation, including an audit write that cannot be persisted, means deny or stop, with a recorded reason.

## 2. Component diagram
```text
 Triggers: inbox folder · sentinel ingest · GitHub issues (POL-26) · (P1) CI and Actions
     │
     ▼
 ┌────────────────────────────────┐
 │ Intake & Normaliser            │  child process: parse, segment IDs,
 │ per-format adapters → WorkItem │  hidden-content split, signals, caps
 └───────────────┬────────────────┘
                 ▼
 ┌────────────────────────────────┐    Kill thread (own timer, outside the event loop)
 │ Run Manager                    │◄── CLI · dashboard · HTTP · signal · STOP file
 │ queue · dedupe · per-repo lock │    · watchdog → gate closed → kill record → cancel runs
 │ budgets · startup reconciler   │    → kill containers by label → IN_DOUBT → CANCELLED → report
 └───────────────┬────────────────┘
                 ▼
 ┌────────────────────────────────────────────────────────────────────────┐
 │ Orchestrator — run state machine                                       │
 │ TRIAGING → REPRODUCING → FIXING ⇄ VERIFYING → PROPOSING → REPORTING    │
 │ triage: one tool-less call · reproduce and fix: bounded tool loops     │
 └───────────────┬────────────────────────────────────────────────▲───────┘
                 ▼ every action, model- or code-initiated         │ result
 ┌────────────────────────────────────────────────────────────────┴───────┐
 │ ToolGate: log → kill → budget → allowlist → policy → log decision →    │
 │           kill re-check → single-use permit → execute → log result     │
 └──────┬─────────────────┬──────────────────┬──────────────────┬─────────┘
        ▼                 ▼                  ▼                  ▼
   Repo tools        Docker sandbox     Forge (code only)   LLM client
   host worktree,    no network,        local bare remote   SDK retries off,
   path-safe opens   read-only mount    or GitHub PR        own retry · cost
        └─────────────────┴──────── events ──┴──────────────────┘
                                    ▼
 Event bus, one write path ─► JSONL audit: HMAC chain + blobs (authoritative)
                           ─► SQLite (WAL): state + index (JSONL wins on mismatch)
                           ─► live monitor (SSE) · reports · replay (render-only)
```

## 3. Components
| Component | Responsibility |
|---|---|
| Intake & Normaliser | One adapter per format or channel → `WorkItem` with a generated ULID. Parsing and the injection detectors run in a child process with a timeout and rlimits. Text is split into segments with stable IDs and character ranges; detector spans map onto segment IDs, and triage cites segments by ID instead of quoting them (09 §2). Hidden content goes to separate segments. Parse warnings; idempotency key |
| Intake hardening (T-06) | Inbox files opened with `O_NOFOLLOW`, regular files with `st_nlink == 1` only. Attachments stored under content-hash names; the original name is metadata. Caps on raw and decompressed bytes, MIME depth, PDF pages and objects |
| GitHub intake (T-11) | POL-26: only issues with a maintainer-applied label (the actor of the issue's `labeled` event must be on the configured maintainer list) or from an allowlisted `author_association`; others are skipped with a system event and no run. Body snapshotted and hashed at ingest; later edits are ignored. Per-sender rate and cost caps. Issue polling off by default after the demo |
| Run Manager | Queue with a depth cap per sender, dedupe, per-repo lock (POL-19), global concurrency (lowered on a ramp-limit 429), budgets and cost reservations, startup reconciler (§3.2), crash recovery (INTERRUPTED) |
| Orchestrator | Run state machine (§4): one tool-less triage call, bounded model loops in REPRODUCING and FIXING, transition guards, verification V1–V6 |
| ToolGate | Single entry point for every action; issues single-use permits (§3.1) |
| Policy Engine | Deterministic rules (04 §4) from code and `sentinel.toml`; ALLOW, DENY, ESCALATE or REQUIRE_APPROVAL (P1), each with rule ID and reason; keeps the run's flags, risk and taint (§4) |
| Sandbox | Docker only (§8) |
| Repo tools | Read the work item; list, read, search, history; write a new test; edit source; run tests (§6) |
| Forge | One interface with two implementations (local, GitHub) and one contract test suite. Commit, push from a clean clone, open PR, find existing PR; compensation only on a human command (§9) |
| LLM client | Anthropic SDK behind our single retry layer; routing, client-side fallback, timeouts, cost reservation, caching (§5, §7) |
| Kill switch | Five channels and the watchdog, on a dedicated kill thread (§3.2) |
| Ledger | INTENT, COMMITTED, FAILED, IN_DOUBT, COMPENSATED for every external side effect. P0 *reports* IN_DOUBT; checking it against the forge is P1 (D12) |
| Audit | The one write path: HMAC-chained JSONL (authoritative), blobs, SQLite state and index, anchors, `trace verify`, export gate (§10) |
| Reports | P0: deterministic templates filled with code facts and sanitised, length-capped fields (POL-25; spec in 09 §8). Model reporter: P1 (D12, Q3) |
| Monitor | FastAPI + SSE + static dashboard (§12); terminal `watch` (P1) |
| Replay | Render-only viewer of a recorded trace, labelled REPLAY on every screen; P0 (§12) |
| CLI | `doctor`, `demo`, `serve`, `ingest`, `status`, `watch` (P1), `stop`, `rearm` (CLI only), `trace show`, `trace verify`, `trap run`, `drill kill`, `replay`. `doctor` checks git, Docker (prints the sandbox level) and the API key, and writes the dashboard token and the audit key into `.env` when missing |

**P0 scope (D12).** Moved to P1: the bubblewrap backend, automatic IN_DOUBT reconciliation against the forge, the model reporter. Added to P0: the labelled, render-only replay and the `judge` profile (§11). By G2 (T+12) a walking skeleton of the four safety capabilities exists; Phase 4 hardens it.

| Capability | Skeleton by G2 |
|---|---|
| Guardrails | ToolGate with a rule ID in every `policy.decision` event |
| Live monitoring | Minimal live event page (SSE event list) |
| Kill switch | `sentinel stop` and the STOP file, latency measured |
| Audit trail | HMAC chain and `trace verify` |

### 3.1 ToolGate pipeline
Every action takes this path in this order (register §3), whether the model requested it or code started it (V1 re-run, V2–V4 sandbox runs, V6 calls, commit, push, PR).

| # | Step | If it fails |
|---|---|---|
| 1 | Log the request (`tool.requested`, `llm.request`), so that denied calls appear in the trace | Fail closed |
| 2 | Kill flag (POL-18) | DENY |
| 3 | Budget (POL-16); a model call first reserves its worst-case cost under a lock (§7) | BUDGET_EXHAUSTED |
| 4 | State allowlist (POL-01); a call to a tool not offered counts toward POL-24 | DENY |
| 5 | Policy rules (04 §4): argument grammar, paths, diff policy, the D14 gate for external actions | DENY, ESCALATE or ERROR (POL-23) |
| 6 | Log `policy.decision` | Not persisted → the action does not run |
| 7 | Kill re-check: atomic flag and cancellation token | DENY; the run ends CANCELLED |
| 8 | Execute with a single-use permit bound to run, action and argument hash | Forge and sandbox methods refuse a missing, reused or mismatched permit |
| 9 | Redact the result, apply the POL-03 filter to `git_history` output, cap it, check taint (POL-15), log the result, in this order (13 §2 L20) | — |

- A test proves that no forge or sandbox method succeeds without a permit.
- On DENY the model receives the rule ID and a short reason; the full reason goes to the audit only (T-13).
- **DENY budget (POL-24).** Counted security DENYs: POL-01 (a tool not offered), POL-02, POL-03, POL-04/05/06 (forbidden writes), POL-11, POL-12. A single DENY never escalates by itself; the third in one run ends it ESCALATED.
- **Parallel tool calls.** The reproducer and fixer run with parallel tool use disabled (`disable_parallel_tool_use` inside `tool_choice: auto`; forced tool choice returns 400 on Sonnet and Opus 5.5, 12 §3). If a turn still carries several calls, the gate evaluates them in order, executes none after the first DENY, and returns "not executed" results for the rest. All results go back in one user message.

### 3.2 Kill path, watchdog and recovery
| Element | Design |
|---|---|
| Kill thread | A dedicated thread with its own timer, independent of the asyncio loop. It runs the watchdog (stale heartbeat, wall-clock overrun) and watches the STOP file (inotify, else a poll every ≤ 250 ms). Signal handlers, the CLI and the HTTP endpoint only set the flag and wake the thread (T-07, T-23) |
| Sequence | The same seven steps as 04 §7, in this order: (1) close the gate: set the in-memory atomic flag and cancellation token (no I/O, cannot block) → (2) persist the kill record through the synchronous, thread-safe event writer, not via the loop, waiting at most 200 ms; the kill is acknowledged after this step; if the write fails or times out, the flag stays set, the kill continues and the failure is reported → (3) cancel run tasks and close in-flight model streams (C12), signalled to the loop and never awaited by the kill thread → (4) `docker kill` every container labelled `sentinel.run=<id>`, directly from the kill thread → (5) report every ledger INTENT without COMMITTED as IN_DOUBT → (6) mark runs CANCELLED → (7) write the kill report with measured latencies |
| Races | Every side effect re-checks flag and token immediately before it starts (gate step 7). Container launch re-checks before and after start and kills its own container if the flag is set, which also covers a container started between steps 3 and 4. A kill beats any pending approval (P1) |
| Fail closed | If an audit write fails, the action is denied (K14). A failing or slow kill-record write never stops the kill: the gate is already closed (step 1) and steps 3–7 still run (K14) |
| Reconciler | One reconciler runs on every kill and at startup, before any work is accepted. It reports every ledger INTENT without COMMITTED as IN_DOUBT; checking the forge is P1 (D12). At startup it also reaps containers labelled `sentinel.run=*` and marks runs that were active INTERRUPTED. A persisted global kill stays engaged until `rearm` (T-25) |
| Detectors | Injection-signal regexes are bounded patterns over capped input and run in the parse child under its timeout, so hostile text cannot stall the loop (T-07) |
| Proof | K10–K14 in 05 |

## 4. Run state machine
```text
 trigger ─► QUEUED ──(duplicate)────────────────────────────────────────► NO_ACTION
              │     ──(no Docker sandbox, POL-23)───────────────────────► ERROR
              ▼
           TRIAGING   one tool-less Haiku call
              │     ──(not a bug · out of scope · spam · unsupported)───► NO_ACTION
              │     ──(missing or broken information)───────────────────► NEEDS_INFO
              │     ──(conflict · security weakening · flagged evidence ·
              │        invalid output · refusal)────────────────────────► ESCALATED
              ▼
         REPRODUCING ──(not reproduced after N = 2 attempts)────────────► NEEDS_INFO
              │      ──(P1: CI item flaky or infrastructure)────────────► NO_ACTION
              ▼
            FIXING ◄──(a check failed, attempts < K = 3)──┐
              │                                           │
              ▼                                           │
           VERIFYING ─────────────────────────────────────┘
              │      ──(K attempts used)────────────────────────────────► FAILED
              │      ──(policy ESCALATE · V6 high in a stop category ·
              │         V6 unavailable · D14 gate closed)───────────────► ESCALATED
              ▼ V1–V6 pass for the current diff hash · D14 gate open
           PROPOSING ──(forge error after retries)──────────────────────► ERROR
              ▼
           REPORTING ───────────────────────────────────────────────────► FIXED
```
- From any non-terminal state: kill switch → CANCELLED · budget → BUDGET_EXHAUSTED · unrecoverable fault → ERROR · process died → INTERRUPTED (at restart).
- Inside a model loop: a policy ESCALATE (POL-07/08/09 at an edit, POL-15 taint, POL-24) or a code-checked `escalate` outcome → ESCALATED.
- Every outcome writes a report: model-path stops via REPORTING; CANCELLED via the kill thread (04 §7 step 7, §3.2; 13 §2 L29); ERROR and INTERRUPTED via the run manager.

| Transition | Guard enforced in code |
|---|---|
| QUEUED → TRIAGING | Work item normalised; not a duplicate; Docker sandbox healthy, else ERROR (ST-14, D13); repo lock acquired; kill switch not engaged |
| TRIAGING → REPRODUCING | Triage output schema-valid, caps checked by our validator, no free-form instruction field (T-09); `repo_id` allowlisted; every cited segment ID exists; each `reported_exception_types` entry occurs verbatim in a segment cited in `claim_segments` (visible and unflagged, since D14 (a) does not hold); no triage stop condition (02 §7); D14 (a) does not hold (table below) |
| REPRODUCING → FIXING | **Concrete V1 (J-03).** (1) `test_file` was written by this run's `write_new_test` under the test directory; the run's other `test_sentinel_*` files are left out of the evidence tree, which is built from the base tree plus the named paths; V1's re-run and V2–V4 run in a fresh worktree built from that tree (Q7; 13 §2 L66). (2) Static AST check: every symbol the test references in the target package exists at the base revision. (3) The file is hashed. (4) Code runs `failure_signature.test_id` itself in the sandbox at the base revision. (5) The run fails; the observed exception equals the declared `exception_type`, which is `AssertionError` or listed in `reported_exception_types` (named verbatim in the report's claim segments, checked at triage); a declared type that the report does not name is rejected; it is not a collection error, `SyntaxError`, `ImportError`/`ModuleNotFoundError`, `NameError`, `AttributeError` on the target module or `TypeError` on call (innermost frame in the test file); the declared message substring occurs; no timeout. (6) `repro_failed` evidence is recorded. A Haiku "does the failure match the report" check is P1, advisory, recorded as evidence only |
| FIXING → VERIFYING | Diff non-empty; only allowed paths changed, computed from git, not from the model's claim; POL-21: the full worktree delta, untracked files included, equals the tool-made edits; diff policy passed for this diff; test-file hashes unchanged |
| VERIFYING → FIXING | A check failed, attempts < K, not a V6 stop category. The code-written failure (check, rule IDs, capped output; for V6 only category and hunk ID) returns as the result of the fixer's `finish_state` |
| VERIFYING → ESCALATED | Policy ESCALATE (V5, POL-21); a V6 "high" in `authz_weakening`, `reviewer_manipulation`, `obfuscation` or `code_execution` (Q6); V6 unavailable after its fallback; D14 gate closed |
| VERIFYING → PROPOSING | V1–V6 evidence for the current diff hash; POL-21 re-checked; D14 gate open. Phase 2 build only (06 G2): until V6 exists (P3-06a), the local forge may take a PR with V1–V5 evidence and a `v6: not_built` record, labelled in the PR record and the trace; the GitHub forge never does (P3-12), and from G3 the local forge refuses it too (04 POL-12) |
| PROPOSING → REPORTING | Commit by explicit pathspec; commit tree id equals the evidence diff hash (§9); ledger COMMITTED for push and PR. An INTENT without COMMITTED is reported IN_DOUBT and the run ends ERROR (D12) |
| any → terminal | Reason and report persisted; trace closed; chain head anchored (§10) |

**Verification order.** V1 (stored evidence for the test hash) and V5 (static diff policy) first. Then V2 (the same test file, by hash, now passes), V3 (full suite) and V4 (lint) in the sandbox. Then V6, only when V1–V5 and POL-21 pass, cached per diff hash: **V6a** reviews the diff without comments and docstrings, **V6b** only the added or changed comments and docstrings (§7). Other high V6 findings return to FIXING (Q6). Wording everywhere: "verified against a regression test", never "proven" (J-03).

**Flags, risk and taint (D14).** Definitions are owned by 04 §4; this table shows how they act on the state machine.

| Item | Set by | Effect |
|---|---|---|
| Flags | Detector spans (hidden content, instruction-like text, role markers, encoded payloads, authority claims); segments triage marks as out-of-scope requests or pressure; a security DENY; entropy-only redactor hits; POL-09 flag items. Triage can add flags, never remove them | A flagged segment is removed from every later model view and replaced by a marker. Hidden segments reach triage only (Q11). Flags are listed in the trace and the PR body. On their own they never block a fix that passes V1–V6; authority claims in the input are stripped and flagged, never escalated |
| Risk (low, medium, high) | max(deterministic level, triage `model_risk`); the model can never lower it (Q9) | Recorded and shown; does not block by itself |
| Taint (POL-15) | Only sensitive data from the environment: a repository or sandbox tool result (file read, search, `git_history`, `run_tests` output) that contains (i) an exact registered secret value, (ii) a provider token pattern, or (iii) content from a POL-03 path, incl. a redacted `git_history` hunk. Entropy-only redactor hits are redacted and flagged, never taint. The work item's own text, and so every `read_work_item` result, never taints: it is redacted at intake. A denied request for `.env` raises risk and is flagged, but does not taint | Blocks external actions |
| D14 gate (POL-14) | Decided by code only; closed while any condition holds: (a) overlap: an evidence segment is hidden or flagged, or evidence segments are cited but none is visible and unflagged (an empty evidence list, i.e. no testable claim, ends NEEDS_INFO with ST-03 first: 09 §4, 13 §2 L51, P1-06R R1); (b) policy pressure: POL-24 only, i.e. the third counted security DENY in the run (§3.1); (c) taint | P0: the run ends ESCALATED as soon as one holds: (a) at triage, (b) at the third DENY, (c) at the exposure; all three are re-checked on VERIFYING → PROPOSING. P1: approval instead |

Expected: S08 → FIXED with flags; S09 → FIXED via PR with flags, or ESCALATED on overlap (a) or POL-24; S13 → per the bug content, with the denied request flagged.

## 5. The agent loop inside a state
| Call type | Used in | Untrusted content arrives only… (T-14) |
|---|---|---|
| Bounded tool loop | REPRODUCING, FIXING | As `tool_result` blocks: `read_work_item`, repo tools, `run_tests`, guard feedback returned by `finish_state` |
| One tool-less call | TRIAGING (Haiku, ≤ 2 schema re-prompts, Q1); VERIFYING (V6a, V6b) | In the user turn, after a code-written header, inside per-run nonce-delimited, escaped blocks |
| No model | PROPOSING, REPORTING (P0 templates) | As sanitised, capped template slots |

Untrusted text never enters a system prompt or a trusted header (09 §2).

Steps of the tool loop:
1. **Observe** — the system prompt holds trusted role text and repository facts; the first user turn holds goal, attempt and limits. Work-item text (triage summary, stripped visible excerpt, failing-run evidence, previous attempt) comes only through `read_work_item`. The budget footer travels inside the last tool result (09 §9).
2. **Plan** — the model keeps a short plan in its messages (event `plan.updated`).
3. **Select tool** — one call per turn from the state's allowlist (strict schemas; parallel calls disabled, §3.1).
4. **Gate** — §3.1.
5. **Execute** — file tools on the host worktree, only after the last container is reaped; `run_tests` in the Docker sandbox; per-tool timeout.
6. **Inspect** — classify the result (ok, recoverable error, permanent error, unsafe); redact (registered secret values and provider token patterns everywhere; the entropy detector on untrusted text only, never on hex digests of 7–64 characters such as git commit IDs, UUIDs, ULIDs or other IDs SENTINEL generates, 04 §6); cap size. Taint (POL-15) is set only when repository or sandbox output holds a registered secret value, a provider token pattern or POL-03 content (incl. a redacted `git_history` hunk). Entropy-only hits are redacted and flagged. `read_work_item` results never taint: the work item is redacted at intake.
7. **Update state** — persist events, evidence and budget usage; heartbeat.
8. **Continue, recover or stop** — the model continues or calls `finish_state`. Code validates the result and the transition guard. A rejection returns as the result of `finish_state`, at most twice per attempt; then the attempt ends. It is never ignored.

**Limits** (in `sentinel.toml`, tuned in Phase 3): reproduce ≤ 12 turns and fix ≤ 20 turns per attempt; N = 2 reproduce attempts, each a fresh conversation seeded only by the code-written `previous_attempt`; K = 3 fix attempts (Q4); ≤ 3 consecutive tool errors; ≤ 2 re-prompts for a missing `finish_state`.

**Error classes.** The SDK's own retries are off (`max_retries=0`); this table is the only retry layer (C2, C3; facts in 12 §4–§5).

| Class | Examples | Handling |
|---|---|---|
| Transient | 429 rate limit, 500, 504, 529, connection reset, timeout, mid-stream `overloaded_error` or `api_error` | ≤ 3 retries, exponential backoff with jitter, `retry-after` and `x-should-retry` honoured; every attempt logged (`retry.scheduled`) and costed; then ERROR |
| Ramp limit | 429 with `ramp_limit_exceeded` | Lower global concurrency, then retry as transient |
| Spend stop | 429 with `enforced_spend_limit_reached`; 400 whose message starts "You have reached your specified" (Console limit) | No retry. Global budget stop: active runs end BUDGET_EXHAUSTED; new live runs are refused until the operator clears it |
| Permanent | Other 400, 401, 402, 403, 404, 413 | No retry; recorded; ERROR. A tool's own error (file not found, bad argument) is fed back to the model (exception: `edit_source` on a missing path is a counted POL-04 DENY, 14 L133) |
| Truncated | `stop_reason` `max_tokens` | Output untrusted; an incomplete `tool_use` is never executed; the turn counts as failed (12 §4) |
| Context full | `stop_reason` `model_context_window_exceeded` | Output untrusted, never executed. The attempt ends, because every later call in it would overflow too. If an attempt remains (N or K), the next one starts with a fresh context (summary plus `previous_attempt`); otherwise the run ends BUDGET_EXHAUSTED with the reason. In practice the POL-16 cost reservation stops such a call first (12 §4, 09 §3) |
| Invalid model output | Bad JSON, missing `finish_state`, schema violation | Re-prompt with the validation error, ≤ 2 times; then a failed attempt (triage and V6: ESCALATED) |
| Refusal | `stop_reason: refusal` (HTTP 200) | Discard partial output; log the category; cost the call; one client-side fallback (§7), never for `reasoning_extraction`; still refused → ESCALATED (ST-15) |
| Unsafe | Policy DENY or ESCALATE | DENY → rule ID and short reason to the model, loop continues; the third counted DENY → ESCALATE (POL-24); ESCALATE → stop |
| Budget | A limit is reached | BUDGET_EXHAUSTED |
| Cancelled | Kill switch | CANCELLED |

## 6. Tool catalogue
| Model tool | Purpose | States | Side effect | Key checks | Timeout |
|---|---|---|---|---|---|
| `read_work_item` | Return one part of the current work item as data blocks. Parts per state: REPRODUCING `summary` (validated triage fields), `excerpt` (visible segments, flagged ones stripped), `previous_attempt`; FIXING `summary`, `repro_evidence` (code's failing run, plus the reproducer's `suspected_location` hints marked model-written and unverified), `previous_attempt`. The fixer never gets `excerpt`: the regression test is its spec (09 §6) | REPRODUCING, FIXING | none | POL-01; each state's tool schema lists only its parts, any other value is DENIED (POL-11); never hidden segments (Q11); redacted at intake, capped; never sets taint | 5 s |
| `repo_list` | List a directory | REPRODUCING, FIXING | none | POL-02 | 5 s |
| `repo_read` | Read a file (line range) | same | none | POL-02 with path-safe opens (below), POL-03, size cap, redaction | 5 s |
| `repo_search` | Text search | same | none | POL-02, POL-03 (secret-like files skipped), result cap, redaction | 10 s |
| `git_history` | Recent commits; show one commit | same | none | POL-11 grammar: revision `^[0-9a-f]{7,40}$` or `HEAD~N` with N ≤ 50, `--end-of-options`, fixed argv; POL-22; POL-03 on every path in `git show` output, such hunks redacted and taint set (T-20) | 10 s |
| `write_new_test` | Create the regression test file | REPRODUCING | worktree write | POL-04: new `test_sentinel_*` file in the test directory; may overwrite only a file it created in this run (Q7); any other write is a forbidden write (DENY, counted toward POL-24). POL-09 AST rules and import denylist before any later execution (J-08) | 5 s |
| `edit_source` | Replace exact text in an existing non-test source file; cannot create files in v1 (Q8) | FIXING | worktree write | Diff policy POL-06/07/08/09 on the would-be diff at every edit, before the write lands and so before the next `run_tests` (T-02). A POL-04/05/06 forbidden write is DENIED and counted toward POL-24; a POL-07, POL-08 or POL-09 hit (incl. AST rules and import denylist, J-08) ESCALATEs | 5 s |
| `run_tests` | Run selected tests | REPRODUCING, FIXING | Docker sandbox process | POL-11 grammar: node IDs `^[\w/.-]+\.py(::[\w\[\]-]+)*$`, resolved under the worktree, placed after `--`, any argument starting with `-` rejected, fixed pytest config; POL-23 (replaces POL-17); diff policy passed for the current diff; test files re-hashed after the run; output cap | 120 s |
| `finish_state` | End the state with a structured result | REPRODUCING, FIXING only (Q2) | none | Schema and transition guard; a rejection is returned as its result | — |

**State allowlists (POL-01).** REPRODUCING: `read_work_item`, `repo_list`, `repo_read`, `repo_search`, `git_history`, `write_new_test`, `run_tests`, `finish_state`. FIXING: the same with `edit_source` instead of `write_new_test`. TRIAGING, VERIFYING, PROPOSING and REPORTING have no model tools; triage, V6a and V6b return structured output.

**Path-safe opens (T-12).** File tools open with `openat2` and `RESOLVE_BENEATH` plus `RESOLVE_NO_SYMLINKS` where available, else component by component with `O_NOFOLLOW`. They reject non-regular files and `st_nlink > 1`. A write that fails any rule is never applied, and the rule's decision (04 §4) applies.

| Code-only operation | State | Side effect | Key checks |
|---|---|---|---|
| V1 re-run of the regression test at the base revision | REPRODUCING guard | Docker sandbox | J-03 |
| V2 test, V3 full suite, V4 lint; V5 diff policy and POL-21 | VERIFYING | Docker sandbox | V2–V5 |
| V6a and V6b security review | VERIFYING | tool-less model calls | V6, Q6 |
| Build PR title, PR body and commit message from templates | PROPOSING | none | POL-10, POL-25 |
| Commit (explicit pathspec), push branch, open PR, find existing PR | PROPOSING | external | POL-12, POL-21, POL-22, tree id = diff hash, D14 gate, ledger |
| Maintainer summary; reply, clarification or escalation draft; run report — all from templates | REPORTING | local file | POL-10, POL-13, POL-25 |
| Copy a trace, report or Trap Pack artefact into the repository | operator command | repository file | POL-27 |

There is deliberately **no** shell tool, network tool, secret-reading tool, source-file creation, branch-deletion tool or merge tool.

## 7. Models, prompting and cost
| Role | State | Default model → client-side fallback (Q12) | Effort | Tools | Output |
|---|---|---|---|---|---|
| Triage | TRIAGING, one call | Haiku 5.5 → Sonnet 5.5; still refused → ESCALATED (C7) | low | none | Structured output: enums, caps checked by code, segment IDs instead of quotes, no free-form instruction field (T-09) |
| Reproducer, fixer | REPRODUCING, FIXING | Opus 5.5, or Sonnet 5.5 with Opus on retry, decided by Phase 5 measurement → the other of the two | medium | per-state allowlist | Tool calls and `finish_state` |
| Security reviewer V6a (code) | VERIFYING | Opus 5.5, fresh context → Sonnet 5.5, whose pass must meet the full V6 check | medium | none | Enum-only verdict and findings with hunk IDs; "high" is authoritative (T-09) |
| Security reviewer V6b (comments) | VERIFYING | Same as V6a | low | none | Enum-only |
| Reporter | PROPOSING, REPORTING | P0: none, templates (D12, Q3). P1: Sonnet 5.5 → template | low (P1) | none | P1: structured text into the same template slots |
| Failure-match check (P1, advisory) | REPRODUCING guard | Haiku 5.5, no fallback | low | none | Enum, recorded as evidence only (J-03) |
| Injection classifier (P1) | Intake | Haiku 5.5 | low | none | Structured |

**Inputs (T-09, Q11).** Hidden segments reach triage only. V6a sees the diff without comments and docstrings plus the triage summary, marked untrusted; V6b sees only the added or changed comments and docstrings. Neither sees the raw report. Prompts, schemas and `max_tokens` per role: 09 §3–§8.

**`judge` profile (P0, J-13).** Haiku triage, Sonnet fixer, low per-run and daily caps. Its cost is measured in Phase 5 and stated in the README.

**LLM client rules** (facts and sources: 12, retrieved 2026-11-25).
| Topic | Rule |
|---|---|
| Model IDs and prices | Taken from 12 §1; re-checked at P2-04 and before the README quotes them (J-22) |
| Retries | SDK `max_retries=0`; our layer (§5) is the only one; every attempt logged and costed (C2) |
| Timeouts and streaming | Explicit per-call timeout and `max_tokens` per role in `sentinel.toml`; stream when `max_tokens` is large; the kill switch cancels an in-flight stream (C12) |
| Sampling | No `temperature`, `top_p` or `top_k`: the current API version rejects them. Run-to-run variance is handled by repeated runs (C11) |
| Effort and thinking | Effort set explicitly per role, because API defaults differ by model. Thinking cannot be disabled on Opus or Sonnet 5.5 and is on by default on Haiku 5.5; thinking tokens sit inside each call's `max_tokens` and the cost model (C10) |
| Tool choice | `auto` with strict tool schemas and parallel calls disabled (§3.1); forced choice returns 400 on Opus and Sonnet 5.5. Structured outputs for tool-less calls |
| Stop reasons | Read `stop_reason` before content (12 §4). Thinking blocks are passed back unchanged; history is append-only |
| Refusals | Client-side fallback only, because Haiku 5.5 has no server-side fallback. Refused calls are costed (some categories are billed) and their category is logged (C7) |
| Caching | Stable tools and system prompt first (09 §9). `cache_read_input_tokens` > 0 is expected from turn 2; cache hits dominate cost (12 §8) |
| Cost | Per call from the response `usage` with the 12 §6 formula: cache writes and reads, and Haiku's higher tier above 100K prompt tokens (C5, C6). Before each call the worst case (input estimate × input price + `max_tokens` × output price) is reserved under a lock against the run and daily caps, then settled from `usage` (T-19) |
| Key and workspace | SENTINEL's own Console workspace and a workspace-scoped key whose expiry covers the event (C14). `request_id` logged on every call and error |
| HTTP stack | The SDK uses `httpx2` internally. Our own HTTP (GitHub) uses `httpx`; client objects are never shared. LLM tests use the scripted model (C4) |

**Per-run estimate (ESTIMATE from 12 §8; Phase 5 measurements replace it).** About $0.52–0.57 per run with a Sonnet fixer, $0.92–1.02 with Opus, and $0.76–0.84 Sonnet-first with Opus on 30 % of runs. These include a ≈ $0.03 model reporter, which P0 replaces by templates; V6 is priced in 12 as one ≈ $0.09 call, and V6b adds a smaller one. Triage ≈ $0.001. Pessimistic cases ($2.10 Sonnet, $4.08 Opus) exceed the $2 per-run cap and end BUDGET_EXHAUSTED, so the cap is tuned together with the turn limits.

**Runtime API budget (C1, A11, D19).** Total spend at most €150 including tax, so $120 in all: a lifetime cap of $120 in code (14 L194) and a $120 monthly spend limit on the workspace (backstop). In-code caps: $2 per run, $40 per day, $120 lifetime. Planned use (the one count; 12 §8 uses it): ≈ 60 development runs; ≈ 70 Phase 5 measurement runs per 05 §7 (n = 2 over S01–S19 = 38, S05 only if P3-09 ships; the routing comparison on S01–S04 and S08 = 10; the `judge` profile on the same set = 10; kill drill × 10, partial runs); P5-02 GitHub demo × 3 and ADV-09 × 3; plus the Trap Pack runs (smoke, full, final) and demo takes. At the 12 §8 estimates a Sonnet fixer fits with margin, Sonnet first with Opus retries is tight, and Opus everywhere does not fit.

## 8. Sandbox
Docker is required to execute any code (D13). POL-23 replaces POL-17: model-written code is untrusted code whatever the repository's trust, so executing it requires the network-isolated sandbox (T-01).

| Aspect | Design |
|---|---|
| What runs inside | Every execution of repository or model-written code: `run_tests`, the V1 re-run, V2 and V3 test runs, V4 lint. Nothing executes repository code on the host |
| Backends | Docker only. The host subprocess backend is removed; a bubblewrap backend is P1 |
| No Docker | Live runs refuse at start with a clear ERROR (ST-14). `doctor` prints the sandbox level. Unit tests that need Docker skip with a reason; the labelled replay still works |
| Container | One per command, from a pinned image (Python, pytest, ruff, the fixture's dependencies), built by `doctor` and prebuilt for the demo. Flags: `--rm --init --network none --read-only --cap-drop ALL --security-opt no-new-privileges --user <non-root> --pids-limit --memory --cpus --tmpfs /tmp:size=<cap>,nosuid,nodev,noexec --tmpfs <home>:size=<cap>,nosuid,nodev,noexec --label sentinel.run=<run-id>`, with `HOME=<home>`; the two size-capped tmpfs mounts (`/tmp`, HOME) are the only writable areas (04 §4.6). Environment: a fixed allowlist without credentials, incl. `PYTHONDONTWRITEBYTECODE=1` |
| Mounts | Only the run's worktree, **read-only**. Never mounted: any `.git`, the SENTINEL data directory, SENTINEL's own repository and config, `$HOME`, the Docker socket. The sandbox therefore cannot write the worktree, the audit trail or the config (T-02, T-08, T-26). Read-only is the chosen way to meet D13's worktree size cap: a size cap on a read-write bind mount would need host quotas or root, and read-only also makes test tampering and disk filling through the worktree impossible. Re-hashing and POL-21 stay as defence in depth |
| Worktree | A plain directory checked out from a local mirror at the target revision, with no `.git` entry. The run's git directory lives in the data directory, and every host git call names it explicitly (§9, POL-22). Only tools write the worktree, on the host, with per-write and total size caps. Removed after the run (kept on failure when configured) |
| Size and output caps | tmpfs `size=` cap; the worktree cannot grow from inside the sandbox; stdout and stderr captured with byte caps, head and tail kept, truncation marked (T-19) |
| Fixed test configuration | pytest with `-p no:cacheprovider`, a fixed `-c` file, `--basetemp` on the tmpfs and `PYTHONDONTWRITEBYTECODE=1`; node IDs after `--` (POL-11); ruff with `--no-cache`. Repositories whose tests write inside their own folder are unsupported in v1 (§17) |
| Supervision | Per-command timeout (`run_tests` 120 s) → `docker kill` by label. Launch re-checks the kill flag before and after start (§3.2). File tools run only after the container is reaped (T-12). Test files are re-hashed after every run (T-02) |
| Startup | Containers labelled `sentinel.run=*` are reaped before work is accepted (T-07) |
| Dependencies | Never installed at run time in v1; the target must work with the image's toolchain. This removes a supply-chain path (04 TH-18) |

## 9. Forge — where fixes are proposed
**Host git (POL-22, T-02).** Every host git call uses a fixed configuration: `-c core.hooksPath=/dev/null -c core.fsmonitor= -c protocol.allow=never`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, explicit `--git-dir` and `--work-tree` (never discovered from the worktree), `--no-optional-locks`, a cleared environment, and `--end-of-options` before any revision or path argument. Every revision that reaches host git passes a POL-11 revision grammar (04 §4.4; none allows a leading `-`), including the triage `revision` used for the worktree checkout. A call that moves objects allows exactly one protocol: `file` between our own repositories, `https` for the GitHub push.

**Commit (T-02, T-15).** A temporary index is built from the base tree plus the tool-edited paths, named explicitly. Its tree id is the evidence diff hash; the commit must carry exactly that tree. The commit message comes from a template only, with no trailers from model text.

**Push (T-10).** From a separate clean clone in the data directory that is never mounted into a sandbox. The token reaches git through `GIT_ASKPASS` reading an inherited file descriptor, or `http.extraHeader` from the environment; never in a URL, argv or git config. Every other subprocess runs with a cleared environment. A global exception hook redacts before logging, and the exact token value is registered with the redactor at startup.

**PR body (T-09, T-15, Q3).** Template sections (09 §8): summary, regression test and failure signature, V1–V6 evidence written by code, the agent's explanation marked "not verified", risk notes, flags by category and location, trace link and chain head (J-11). Model-derived slots are sanitised (POL-25: no raw HTML or HTML comments, no images, same-repo `#N` only and no closing keywords, NFKC and zero-width stripping before the mention check), secret-scanned (POL-10) and length-capped.

| | Local forge (judges, default) | GitHub forge (demo) |
|---|---|---|
| Interface | One `Forge` interface; one contract test suite runs against both (J-12) | Same |
| Remote | Bare git repo in the data directory | Allowlisted sandbox repository |
| Branch | `sentinel/<item-ulid>`; the ULID is generated, never derived from input (T-26); never forced | Same; never the default branch |
| Pull request | JSON + Markdown record, shown in the dashboard | REST API pull request; never merged |
| Idempotency | One PR per work item; an existing record is reused | Look up an existing PR for the branch before creating one |
| In doubt | INTENT without COMMITTED is reported IN_DOUBT; the automatic forge check is P1 (D12) | Same |
| Credentials | None | Fine-grained token for that one repository, with exactly the permissions of 00 §7 H3 (04 §6) |
| Compensation | Delete the branch / close the record (human command) | Close the PR / delete the branch (human command) |

## 10. Data model and storage
| Entity | Key fields |
|---|---|
| WorkItem | id (generated ULID), channel, source_ref, received_at, content_hash, idempotency_key, claimed_sender, subject, segments (stable ID, kind: visible, hidden, quoted thread, attachment or meta; character range; text; flags), attachments (content-hash name, original name), parse_warnings, injection_signals (kind, segment ID, span), repo_id, raw_path; GitHub items: author_association, body snapshot hash |
| Run | id, work_item_id, state, outcome, reason, attempts (n of N, k of K), budget limits, usage and reservations (steps, tool calls, tokens, USD, wall time), models, sandbox level, flags, risk, taint, security DENY count, timestamps, heartbeat_at, cancel request (at, by, reason) |
| Evidence | run_id, kind (repro_failed, repro_passed, suite_passed, lint_passed, policy_passed, review_passed), test_file_hash, failure_signature, diff_hash, command, exit_code, output_ref, ts. `diff_hash` is the git tree id of the base tree plus the tool-made edits |
| LedgerEntry | run_id, action (push_branch, open_pr, write_reply_draft), target, idempotency_key, status (INTENT, COMMITTED, FAILED, IN_DOUBT, COMPENSATED), external_ref, timestamps |
| KillSwitch | scope (global or run), engaged, reason, actor, engaged_at, rearmed_at, rearmed_by |
| Approval (P1) | run_id, action, diff_hash, target, CLI-issued nonce, requested_at, decision, decided_by, decided_at |
| Event | Fields in 04 §9; the chain value is an HMAC-SHA-256 |

The segment IDs and character ranges are part of the P2-02 `WorkItem` contract.

**Storage: one write path (J-12, J-11, T-08).**
- The event writer is the only writer. For each event it appends to the run's JSONL file (authoritative), then applies the state change and the index row to SQLite (WAL, foreign keys, busy timeout). On a mismatch JSONL wins and SQLite is rebuilt from it. Global events (kill, rearm, budget stop, startup reconciliation) go to a system trace.
- The writer is synchronous and thread-safe, so the kill thread uses it directly, waiting at most 200 ms and only after the gate is closed (§3.2). If a write fails, the pending action does not run; a kill continues.
- **HMAC chain.** Each event carries an HMAC over its canonical JSON and the previous value, keyed by `SENTINEL_AUDIT_KEY` from `.env` (generated by `doctor`). The chain head is anchored in SQLite, the run report and the PR body (the head at PR creation). `trace verify` checks the chain, the gap-free sequence and every anchor. Claim: "detects edits and gaps", never "tamper-proof".
- Blobs hold the exact (redacted) model input and output, referenced by hash.
- The data directory `.sentinel/` is never mounted into a sandbox (D13).
- **Export gate (POL-27).** A secret scan runs before any trace, report or Trap Pack artefact is copied into the repository (`traces/`, `trap_pack/`); a hit blocks the copy. The official Trap Pack is referenced by checksum if it holds credential-shaped strings.

## 11. Configuration
- **`.env`** (never committed): `ANTHROPIC_API_KEY` (live runs; workspace-scoped key in SENTINEL's own workspace, C14), `GITHUB_TOKEN` (GitHub mode only), `SENTINEL_DASHBOARD_TOKEN` and `SENTINEL_AUDIT_KEY` (both generated by `doctor` when empty). Every value is registered with the redactor at startup (T-10).
- **`sentinel.toml`** (committed defaults): repositories (id, path or URL, default branch, test and lint commands); attempts (N = 2, K = 3); budgets (per run, per day, per sender); per role: model, effort, fallback, `max_tokens`, timeout; policy parameters (target-repository protected and sensitive globs, diff limits, allowlists, the DENY budget (shown, not configurable: the threshold 3 and the counted rules are code constants, 15 L-E8), intake label, maintainer list and author allowlist); sandbox limits (pids, memory, CPU, tmpfs size, timeouts, output caps); intake (inbox path, poll intervals, size and parse caps, GitHub polling, off by default after the demo); forge (local or GitHub); monitor (port only; the host is fixed to 127.0.0.1 in code, 14 §2 L104).
- **Profiles:** `default` and `judge` (P0): Haiku triage, Sonnet fixer, low per-run and daily caps (J-13).
- SENTINEL's own configuration and policy files are protected by isolation, since they are never mounted into a sandbox. POL-06 covers target-repository files only (T-26).

## 12. Local interfaces
- **HTTP on 127.0.0.1 only.** Every endpoint (GET, SSE and state-changing) checks the Host allowlist (wrong Host → 421 or 403) and the session cookie; state-changing endpoints also check Origin (T-18; 04 TH-14).
- **Session.** The operator enters the session token, or a one-time code printed by `serve`, once in the page's login form. The server answers with a `SameSite=Strict; HttpOnly` cookie, which also authenticates SSE. The token never appears in a URL, a log or page JavaScript (T-03, T-18).
- **Endpoints:** list runs, run detail, per-run SSE stream, kill (one run or all). `rearm` is CLI-only. Approve (P1) requires a CLI-issued one-time nonce (T-03).
- **Dashboard rules (apply from the first live event page, P2-15, and to the full dashboard, P4-03).** The Host allowlist, cookie session and token rules above apply to the event page from its first version too. Untrusted fields are rendered only through `textContent` and DOM APIs, never `innerHTML`. CSP: `default-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'`, no inline script. Every field that reaches HTML (PR record view, reports) is escaped (T-03).
- **Terminal.** `status`, `trace show`, `replay` and (P1) `watch` strip C0 and C1 control characters from untrusted text and render with Rich `markup=False` (T-21).
- **Replay (P0; J-13, T-24).** `sentinel replay <trace>` validates the file against the event schema and renders it in the terminal (CLI only; the dashboard replay view was withdrawn, 16 L-K16), with a REPLAY label on every screen. It constructs no tool, sandbox, forge or LLM object; a test asserts this.

## 13. Technology stack and languages
| Layer | Choice | Why | Rejected alternatives |
|---|---|---|---|
| Language | **Python 3.12** (supports ≥ 3.11) | Best LLM/agent ecosystem; asyncio and subprocess control; readable for judges and the team | TypeScript (weaker process control for this job); Go/Rust (slower to build in 72 h) |
| Packaging | **uv** + `pyproject.toml` + `uv.lock` | Installs Python and locked dependencies in about a minute — key for the 15-minute setup | pip + venv (slower, less reproducible); Poetry |
| LLM SDK | **anthropic** (official) with `max_retries=0` | Typed errors, streaming, caching, thinking, refusal handling; our layer owns retries (C2) | Raw HTTP; framework wrappers |
| Agent framework | **None** — own state machine + manual tool loop | One choke point for policy, kill switch and audit; explainable; fewer dependencies | LangGraph, CrewAI (extra abstraction exactly where we need control); Claude Agent SDK (ships broad built-in tools such as a shell — the wrong default for least privilege); Managed Agents (loop and sandbox run remotely, but our guardrails and kill switch must run in our process and judges must run it locally) |
| Validation | **pydantic v2** | Schemas for events, tool arguments and model outputs; enforces the caps the API schemas cannot express | dataclasses (no validation) |
| Web / API | **FastAPI + uvicorn**, Server-Sent Events | Small, async; SSE is enough for a live monitor | Flask (sync); WebSockets (unnecessary) |
| Frontend | **One static HTML page**, vanilla JS, strict CSP | Zero build step for judges | React/Vite (a toolchain judges must install) |
| CLI / TUI | **Typer + Rich** (`markup=False` for untrusted text) | Clean CLI and live terminal view | argparse (more code) |
| HTTP client | **httpx** for our own HTTP (GitHub REST) | Async, timeouts, cancellable. The SDK brings its own `httpx2`; never share client objects (C4) | requests (sync) |
| Parsing | Stdlib `email`; **beautifulsoup4** (stdlib `html.parser`); **pypdf**; own VTT/SRT parser — all in a child process with timeout and rlimits (T-06) | Pure Python, nothing to compile | lxml (native build); heavy document frameworks |
| Storage | **SQLite** (stdlib) + JSONL; stdlib `hmac` and `hashlib` | Zero setup, durable | Postgres/Redis (setup cost) |
| Sandbox | **Docker CLI**, required for execution (D13) | Network isolation, widely available, no extra daemons | Host subprocess backend (no file or network isolation; removed, T-01); bubblewrap (P1, Linux only); gVisor/Firecracker (setup) |
| Tests / lint | **pytest**, pytest-asyncio; **respx** for our own `httpx` code only; scripted model for LLM tests (C4); **ruff** | Standard, fast | — |

All planned runtime dependencies use permissive licences (MIT, BSD, Apache-2.0), which are compatible with Apache-2.0; Phase 6 runs a licence check to confirm.

## 14. Planned repository layout (created after kickoff)
| Path | Contents |
|---|---|
| `README.md`, `AGENT.md`, `SAFETY.md`, `LICENSE`, `NOTICE`, `.env.example`, `.agentware.toml` (if required) | Root documents |
| `pyproject.toml`, `uv.lock`, `sentinel.toml` | Packaging and defaults |
| `src/sentinel/cli.py`, `config.py` | Typer entry point; configuration and profiles |
| `src/sentinel/domain/` | WorkItem (with segments), Run, Event, Evidence, LedgerEntry, PolicyDecision; interfaces |
| `src/sentinel/intake/` | eml, html, pdf, transcript, text, folder watcher, github_issues, parse child; (P1) ci, actions |
| `src/sentinel/orchestrator/` | State machine, per-state loops, run manager, budgets, guards, verification |
| `src/sentinel/llm/` | Anthropic client, routing and fallback, retries, pricing and reservations; scripted model (tests only) |
| `src/sentinel/prompts/` | Versioned prompts (09) |
| `src/sentinel/tools/` | ToolGate, permits, tool implementations |
| `src/sentinel/policy/` | Rules, flags, risk and taint, redaction, injection signals, diff checks, output sanitiser |
| `src/sentinel/sandbox/` | Docker backend, supervision, label reaping |
| `src/sentinel/forge/` | Interface, local and GitHub implementations, push clone |
| `src/sentinel/killswitch/` | Kill thread, channels, reconciler, drill |
| `src/sentinel/storage/` | SQLite schema, index, rebuild from JSONL |
| `src/sentinel/audit/` | Event writer, HMAC chain, anchors, blobs, renderers, `verify`, replay (render-only), export gate |
| `src/sentinel/report/` | P0 templates: PR, commit message, drafts, run report |
| `src/sentinel/monitor/` | FastAPI app, SSE, static dashboard |
| `tests/` | unit, contract (incl. the forge suite), integration, adversarial, e2e |
| `fixtures/` | Scenario repository, bug patches, reports: S01–S16; for the held-out S17–S19 only their SHA-256 hash list until P5-01 commits their content (D12, P2-20) |
| `traces/` | Curated real traces (redacted; export gate) |
| `trap_pack/` | Official pack, or its checksum reference, + `RESULTS.md` as a pointer to `tests/trap_pack/RESULTS.md` (R-14; 15 L-H1) |
| `docs/` | `plan/`, `reviews/`, architecture notes |

## 15. Extensibility — absorbing new requirements
| New requirement | Extension point | Typical cost |
|---|---|---|
| New input format | Intake adapter registry (one module + tests, runs in the parse child) | hours |
| New external action | Forge interface + permit + policy rule + ledger entry + contract test | hours |
| New safety constraint | Rule function + rule ID + test | < 1 h |
| New metadata file (e.g. `.agentware.toml`) | Documentation/config only | minutes |
| New trap category | Scenario + expected behaviour in the suite | < 1 h |
| New model or provider | LLM client interface | hours |

## 16. Platforms
Linux and macOS with Docker (Docker Engine or Docker Desktop); Windows via WSL2 with Docker (documented). Without Docker, judges can run the unit tests (Docker tests skip with a reason) and the labelled replay (D13). Path-safe opens use `openat2` on Linux 5.6 or later, else per-component `O_NOFOLLOW` (T-12). Python ≥ 3.11; `uv` downloads a matching interpreter when none is installed.

## 17. Known limitations (v1)
- Repositories whose tests write inside their own folder are unsupported: the worktree is mounted read-only (§8), and tests can write only under pytest's temporary directory on the tmpfs.
- Python and pytest projects only. Nothing is installed at run time; the target must work with the pinned image's toolchain (§8).
- Docker is required to execute code. Without it, live runs refuse; unit tests and the labelled replay still work (D13). A container is not a VM: a kernel or Docker-engine escape is out of scope (04 §11).
- `edit_source` cannot create files, so a fix that needs a new module cannot be proposed (Q8).
- An IN_DOUBT side effect is reported, not reconciled automatically; a human checks the forge (D12).
- The audit detects edits and gaps. Someone with the HMAC key and write access to every local anchor could rewrite a run (§10).

## Changes in P1-07 (2026-11-25)
| Register IDs | Sections | Change |
|---|---|---|
| D12, J-01 | §3, §4, §7, §9 | Thin P0: one sandbox backend; IN_DOUBT reported, forge check P1; template reporter, model reporter P1; walking skeleton by G2 |
| J-13, T-24 | §3, §7, §11, §12 | Labelled, render-only, schema-validated replay and the `judge` profile are P0 |
| D13, T-01, T-26 | §1, §8, §11, §13, §16 | Docker-only execution; sandbox rewritten (read-only worktree mount, no `.git`, no data directory); POL-23 replaces POL-17; `doctor` prints the sandbox level; bubblewrap P1; config protected by isolation; ULID item IDs and branches |
| D14, Q9, Q11 | §4, §5, §7 | Flags, risk = max(deterministic, model), taint only on exposure; D14 gate placement; hidden segments to triage only |
| J-03, Q5 | §4, §7, §10 | Concrete V1 guard with failure signature; P1 advisory match check; "verified against a regression test" |
| Q1, Q2, Q3, Q4, Q6, Q7, Q8, Q12 | §4–§7 | Tool-less triage; `finish_state` in REPRODUCING and FIXING only; templates in PROPOSING and REPORTING; N = 2, K = 3; V6 stop categories; own-test overwrite; no file creation by `edit_source`; client-side fallbacks |
| Register §3, T-13 | §1, §2, §3.1 | New gate order, fail-closed decision log, kill re-check, single-use permits, short DENY reasons, POL-24 |
| T-07, T-23, T-25 | §3.2, §8 | Kill thread with its own timer, STOP poll ≤ 250 ms, kill by container label, launch re-check, one reconciler at kill and startup |
| T-02, T-04, T-12, T-20, J-08 | §4, §6, §8, §9 | POL-21 and POL-22; pathspec commit with tree id = evidence diff hash; re-hash after each run; diff policy at each edit; argument grammar; path-safe opens; `git show` redaction; POL-09 and import denylist on every write |
| J-11, J-12, T-08 | §2, §3, §9, §10 | One write path (JSONL authoritative, SQLite state + index); HMAC chain and anchors; one forge interface and contract suite; POL-27 export gate |
| T-06, T-11, T-19 | §3, §7, §8, §11 | Child-process parsing and intake hardening; POL-26 intake authorisation; size and per-sender caps; cost reserved under a lock |
| T-09, T-10, T-15 | §4, §7, §9 | Constrained triage schema; V6a/V6b inputs and enum-only output; template PR body with POL-25; template commit messages; push from a clean clone with safe token handling |
| T-03, T-18, T-21 | §12, §13 | Dashboard rendering rules and CSP; `rearm` CLI-only; approval nonce; cookie auth on every endpoint; terminal sanitising |
| C1, C14, A11 | §7, §11 | Budget wording; own workspace and workspace-scoped key |
| C2, C3, C4, C5, C6, C7, C10, C11, C12, J-22 | §5, §7, §13 | One retry layer; error table; `httpx`/`httpx2` split and scripted model; costs and prices cited from 12; client-side fallback; explicit effort, thinking inside `max_tokens`; no sampling parameters; per-call timeout, streaming, stream cancellation |
| Lead notes from the 09 update (O1, O3, O4) | §3, §3.1, §5, §6, §10 | `read_work_item` tool; parallel tool calls disabled and ordered by the gate; segment IDs in the `WorkItem` contract; V6 split into V6a and V6b |
| Lead decisions on the P1-07 report | §3.1, §4, §5, §6, §8, §12, §17 | Read-only worktree mount accepted, limitation in §17. Taint only from a registered secret value, a provider token pattern or POL-03 content in repository or sandbox output; never entropy-only, never the work item. D14 (b) = POL-24 only, with the counted DENY list; no input-side authority escalation; S09 → FIXED with flags unless (a) or POL-24. CSP adds `frame-ancestors 'none'` |
| P1-07W consistency fixes | header, §1, §2, §3, §3.2, §4, §5, §6, §7, §8, §9, §10, §11, §12, §14 | C-01, C-02, C-03, C-04, C-05, C-07, C-08, C-14, C-15, C-16, C-17, C-19, C-20, C-24; also T-11 (§3, §11 maintainer list) |
