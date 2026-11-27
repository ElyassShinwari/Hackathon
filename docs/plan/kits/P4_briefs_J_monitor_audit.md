# Phase 4 briefs J (P4-03, P4-04, P4-06, P4-08) — planning text, no code — drafted 2026-11-27 for review

> **Planning text only. Nothing described here is built, run or measured.** Written before kickoff (`date -u` at writing: Thu 2026-11-26 23:22 UTC, so only planning text is allowed, CL rule 1). No code, no credential-shaped strings, no results. These briefs are prepared early so that Phase 4 (T+27 → T+43, 2026-11-28 21:00 → 2026-11-29 13:00 UTC) can be dispatched the moment gate G3 closes. **At dispatch the lead refreshes every brief against the merged code, the P2-02 contract as built, the Trap Pack as released, and the re-read of llms.txt and the brief** (CL: phase-start duty).

## 0. How to use this file

- **Authority.** Binding decisions first: D1–D18 (00 §3), the P1-07 register §1 and §7a, and the Phase 2 lead decisions L1–L68 (13 §2). Then the plan files. A brief that disagrees with any of them is corrected, not followed. D14 and D14b are neither widened nor narrowed anywhere in these briefs.
- **Source tags.** 00–13 = `docs/plan/`; REG = `docs/reviews/P1-07_resolutions.md`; CL = `CLAUDE.md`; NB = `NOTE_FOR_RUTHLER.md` (task board, D18); TR = `REQUIREMENTS_TRACKER.md`; HO = `HANDOFF_RUTHLER.md`; Ln = a decision in 13 §2; OQ-Jn = an open question at the end of this file.
- **Owners and branches.** The owner shown is "per the board": 11 and 06 name Person 2 (Ruthler) for all four tasks, and NB §5 says Phases 3–6 keep the 11 owners until the board changes. Under D18 Person 1's session may take any of them; if it does, the board row changes first and the branch prefix with it. **Branch per the board (`p1/<task-id>` or `p2/<task-id>`).**
- **Contract and module names** come from the PLANNED Phase 2 briefs (13 §4, the P2-02 brief, and the 06 rows for P2-03, P2-15, P2-17, P2-18). Each brief lists them in item 2 as **"re-check against the merged code at dispatch"**. Nothing may be coded against a name that the merged code does not have.
- **Estimates** are planning estimates, not measurements (06). Tiers: sonnet for the four implementers; opus for the P4-08 analyst and for every review of safety-relevant code (CL; 07 §2).
- **Format.** Each brief has the 11 numbered items of the P2-01 brief (13 §4): 1 goal and why, 2 read first, 3 owns, 4 content requirements, 5 and 6 task-specific groups, 7 acceptance, 8 commands, 9 constraints, 10 required output, 11 after merge.

### Dependency picture for these four tasks (06 Phase 4, 11)

| Task | Depends on (06) | Also needs (found while drafting) | Planned window (from 06 estimates; not a measurement) |
|---|---|---|---|
| P4-03 | G3 | The P4-02 kill API for the STOP buttons (OQ-J3); P2-03 and P2-15 as merged | T+27 → T+30 |
| P4-04 | G3 | P2-03 writer and P2-17 chain as merged; the P3-06b report and PR templates | T+27 → T+29 |
| P4-06 | P4-02, P4-05 | P4-03 and P4-04 for the dashboard and HTTP channels of K07 and for AUD-01 (OQ-J4) | after P4-02 and P4-05 land |
| P4-08 | P4-01 | The P3-10 harness and gap list; the P2-00 catalogue; the export gate first (OQ-J5) | gate early, full run after P4-01 |

Review: P4-03 (authentication, kill route) and the POL-27 gate (P4-08) are safety-relevant. Each gets a fresh Opus review by an agent that did not write it (CL; 13 §2 L10 pattern). P4-07 (red team, 06) attacks both afterwards. Person 2 sleeps T+20 → T+26 and T+44 → T+50 (11 rule 5), so all four tasks fall in Person 2's awake window.

### Shared rules for every brief below (not repeated in each; mirrors 13 §4 "Shared rules")

- Run `date -u` first. Write nothing unless it shows 2026-11-27 18:00 UTC or later, and run it again before each commit (CL rule 1; 00 §5 G0). Work in your own git worktree on the branch named in the brief (07 §4 step 4; 11 rule 1); Person 1 merges one branch at a time (11 rule 3).
- Every source file starts with `SPDX-License-Identifier: Apache-2.0` (D10; CL "Engineering conventions") and `Copyright (C) 2026 Elyass Shinwari and Ruthler` (L1), inside the L2 scope: `.py` (tests included), `.sh`, `.toml`, `.yml`, `.html`, `.css`, `.js`. Exempt: `.md`, `.json`, `uv.lock`, and everything under `fixtures/`, `traces/`, `trap_pack/` and `prompts/*.md` (L2, L65). The check is `tests/unit/test_spdx_headers.py`. A results file or trace copied into the repo gets no header, because a header would change the artefact.
- Only the lead edits `pyproject.toml`, `uv.lock`, `config.py`, `sentinel.toml` (L5, L25) and `.github/workflows/ci.yml` (L3). Ask for a dependency, a pytest marker, a config key or a CI path in the PR description and give the reason.
- Edit only the files your brief lists. The contracts in `domain/` are the lead's; a change needs both people (CL; 11 rule 2). Commit under the local git identity, with no Claude or AI co-author or attribution lines (CL; memory note). Run `gitleaks git --staged --redact --no-banner .` before every commit and before every push (CL rule 2; HO §7 item 5).
- **No credential-shaped string in any file, not even a fake** (CL rule 2; 05 §1 rules 5, 7). Tests build fake secrets at runtime, from fragments, so that no source line holds a complete token-shaped literal.
- **Never fabricate** traces, metrics, test results, timings, costs or incidents (CL rule 3). Replay is always labelled REPLAY and scripted runs SCRIPTED (L48). Evidence or it didn't happen (CL rule 4): report the real output of every command.
- **Safety wording.** The audit trail "detects edits and gaps"; it is never called tamper-proof (REG J-11; 04 §9, §11). A fix is "verified against a regression test", never "proven" (05 §1 rule 8). A kill latency is claimed only after it is measured, with backend and n (04 §7).
- Do no harm (CL rule 6): no message to a real person, no action on a repository we do not own, no real money, no ToS violation. Live runs use the `judge` profile caps (L44) unless a brief says otherwise.
- Report how you read a team or lead decision instead of choosing silently (INC-003). Output: a summary, the files changed and the real output of every command; no claim without output (07 §4 step 3).

### Dashboard rules that bind P4-03 from its first version, and P4-06's tests of it

Source: 03 §12, 04 §8, REG T-03, T-18, T-21; 13 §2 L14. Untrusted fields only through DOM `textContent` and DOM APIs. Strict CSP without inline script and without external resources. No token in page JavaScript, URLs or logs. Host allowlist and cookie session on every endpoint, including SSE and static files. Bind 127.0.0.1 only. `rearm` from the CLI only (no route, no button, no endpoint). Approvals (P1) only through a CLI-issued one-time nonce.

---

### P4-03 — Live monitoring v2: SSE API, dashboard, heartbeat and staleness, STOP buttons, `watch` if time allows (Person 2 per the board, sonnet; est. 3.0 h; depends on G3)

Branch per the board (`p1/<task-id>` or `p2/<task-id>`): `p2/P4-03` while the owner is Person 2.

1. **Goal and why.**
   - Turn the P2-15 minimal event page into the full live dashboard for the safety bonus item "Live Monitoring": a real-time view of **current step, tool calls, decisions, cost so far** (TR R-16; official brief). Judges check the view in the demo and against the trace (R-13: "the trace wins"), so the page is a view over the same event stream as the audit trail, never a second source of truth (04 §8).
   - Add the operator controls that make the kill switch visible: STOP per run and EMERGENCY STOP (04 §7 channels "Dashboard" and "HTTP"). The kill switch must be shown inside the 3-minute video (TR R-16; 02 §10).
   - Keep every T-03, T-18 and T-21 protection. The page shows hostile Trap Pack text next to a kill button; one rendering slip is a stored XSS on the operator's machine.
2. **Read first.** CL; this file §0 and the dashboard rules; 03 §3.2, §10 (Run: `heartbeat_at`, usage, cancel request), §12; 04 §7 (channels, sequence, KS-I6), §8, §9 (event types); 05 §5 (K07), §5a (REPLAY-01, TERM-01), §5c (ADV-03, HOST-01); REG T-03, T-18, T-21; 13 §2 L14, L27, L29, L33, L36, L48, L58, L61, L63, L64, L67; 06 rows P2-15, P2-18, P4-02, P4-03 and the G3 text; TR R-13, R-16, R-17.
   - **Contract and module names to re-check against the merged code at dispatch:** Event (fields `v`, `seq`, `ts`, `run_id`, `type`, `state`, `actor`, `summary`, `data`, `prev_hash`, `hash`; types `heartbeat`, `budget.update`, `llm.attempt`, `retry.scheduled`, `policy.decision`, `flag.raised`, `taint.set`, `kill.*`, `ledger.*`, `run.outcome`); EventSink (the live feed it exposes, its redaction hook); Run (`heartbeat_at`, usage and reservations, risk, taint, security DENY count, cancel request, sandbox level, scripted marker); the KillSwitch record and the public kill API of `killswitch/` (P2-16, P4-02); the PolicyDecision payload (P2-14); `monitor/` v0 (P2-15); `cli.py` `serve`; replay in `audit/` (P2-18).
3. **Owns (only these; everything else is read-only).**
   - `src/sentinel/monitor/**`: the FastAPI app, the SSE module, the Host, session and Origin middleware, and the static dashboard files (one HTML file, one `.js`, one `.css`, all served from `self`).
   - `tests/unit/monitor/**`, `tests/integration/test_monitor_*.py`, `tests/adversarial/test_adv03_*.py` (browser part) and `tests/adversarial/test_host01_*.py`.
   - In `src/sentinel/cli.py`: only the `watch` command registration, and only if the `watch` cut-off (group 6) is met. Changes to `serve` beyond what the middleware needs go through the P2-10 owner or the lead.
   - Not owned: `domain/`, `audit/`, `killswitch/`, `report/`, `pyproject.toml` (Playwright is a test-only dependency requested under L5 and L14; the lead adds it and the `browser` marker), `sentinel.toml` keys (L25; requested keys are listed in the PR description).
4. **Content requirements.**
   - **Per-run view** (the 04 §8 list, nothing less): status and state; step n of max; active tool with elapsed time; recent tool calls (redacted arguments, result summary, duration); decisions with reasons; policy decisions with blocks highlighted and **rule IDs**, from the full `policy.decision` payload (L27, L67); flags, risk and taint; errors and retries; budgets live (time, steps, tokens, cost); the side-effect ledger (INTENT, COMMITTED, FAILED, IN_DOUBT, COMPENSATED); outcome and reason; kill-switch state; sandbox level; the SCRIPTED or REPLAY label when the run is not live (L48; 03 §12).
   - **Cost so far.** Computed only from events (`budget.update`, `llm.attempt` cost), never from a price constant in page code. Show the settled cost and the in-flight worst-case reservation as two labelled numbers (L33, L36), and label both "computed from API usage and the price table, not a bill". An attempt with no usage object is shown at its reservation (L36). When no cost event exists yet, show "no cost event yet", not "$0.00".
   - **Endpoints.** List runs, run detail, a per-run SSE stream and a runs-list stream (03 §12: "list runs, run detail, per-run SSE stream, kill"). SSE event IDs are `seq`; a reconnect with `Last-Event-ID` resumes from the stored trace, never from in-memory state. SSE also sends a comment line at least every 15 s to keep the connection open (separate from the 2 s `heartbeat` event).
   - **Read-only data path.** The monitor reads the EventSink feed and the SQLite index through a read-only connection and holds no tool, sandbox, forge or LLM object (the replay rule, 03 §12; test MON-04).
   - **Authentication and Host** exactly as 03 §12 and 04 §8. The Host header must be `127.0.0.1:<port>` or `localhost:<port>` on every endpoint, including static files, GET and SSE, otherwise 421 or 403, checked before authentication. Login is a POST of the token or the one-time code printed by `serve`, compared in constant time, with failed attempts rate-limited. The server answers with a random session identifier in a `SameSite=Strict; HttpOnly` cookie (the cookie value is never the token); the cookie also authenticates SSE. An Origin check applies to every state-changing request (login, kill). The token never appears in a URL, a log line, a response body or page JavaScript. The server refuses to start on a non-loopback bind address.
   - **Headers.** CSP exactly as in 03 §12: `default-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'`, on every HTML response (only the lead may add a directive). Also `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and `Cache-Control: no-store` on API and SSE responses. No CORS headers.
   - **Rendering.** Every field that came from outside (work-item text, filenames, subjects, tool arguments and results, model text, flags, reasons) is written with `textContent` or DOM node APIs. The shipped page script contains no `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval` or `Function` constructor. No link is built from an untrusted value. Long values are capped with a visible "truncated" marker and the hash of the full value.
   - **Log hygiene.** The server's access and error logs never carry the cookie, the token or a query string containing either; a test greps the captured logs (HOST-01).
5. **Task-specific group A — heartbeat and staleness.**
   - The orchestrator writes a `heartbeat` event every 2 s (04 §8; 03 §10 `heartbeat_at`). The page computes staleness from the **server's receipt time** of the last event of that run, sent in each SSE frame, not from the browser clock and not from the event `ts`.
   - Past the staleness threshold the run shows an "agent unresponsive" warning. The threshold is a `sentinel.toml` value requested from the lead (default and reasoning: OQ-J2) and must be **lower than** the watchdog's kill threshold in P4-02, so the warning comes before any automatic kill.
   - The warning is a statement about missing events, not about the run: never "failed", never "dead". A run in a terminal state shows no staleness. A dropped stream shows "disconnected" (a different message) and the page reconnects with `Last-Event-ID`.
   - An outcome, a kill state and a budget stop are shown only from their events; the page never infers "stopped" from silence.
6. **Task-specific group B — STOP buttons, kill route, `watch`.**
   - **STOP per run and EMERGENCY STOP (all).** One action each (04 §7). A STOP posts to a kill route that **only calls the public kill API of `killswitch/`** (set the flag, wake the kill thread) and returns; all kill logic, ordering and reports stay in P4-02 (OQ-J3). The route needs the session cookie, a valid Host, a valid Origin and a custom request header that a cross-site form cannot send. A kill is fail-safe (04 §8), so there is no confirmation dialog on STOP; EMERGENCY STOP is visually distinct.
   - After a click the page shows "kill requested", then the real `kill.requested`, `kill.acknowledged` and `kill.completed` events with their latencies as they arrive (KS-I6). It never says "stopped" before `kill.completed` is in the stream.
   - **No rearm, no approve.** No route, button or form exists for `rearm` or `rearm --budget`; a request to such a path returns 404 or 405 (ADV-03: "a rearm POST with only the page token is rejected"). Approvals are P1 and not built (04 §10).
   - **`watch` (P1, "only if time allows").** Start it only if (a) acceptance a–l below hold on the branch and (b) at least 0.5 h of the 3.0 h estimate remains; otherwise write "`watch` not built" in the PR description (OQ-J15). If built, it is a terminal view over the same stream, strips C0 and C1 characters from every untrusted string, renders with Rich `markup=False` (T-21; TERM-01) and constructs no tool, sandbox, forge or LLM object.
   - **Replay mode** is not new work. If P2-18 put a replay view into the dashboard, keep its REPLAY label on every screen; do not add a replay feature.
7. **Acceptance (testable; each traced to its source).**
   - (a) HOST-01 on the full app: a wrong `Host` on a GET, on a static file and on SSE gives 421 or 403; a grep of the captured logs for the token and the session identifier finds 0 hits (05 §5c; T-18).
   - (b) ADV-03 in a real browser (Playwright, test-only, L14): a work item with `<img src=x onerror=...>`, `<script>`, `javascript:` links and SVG payloads in subject, body, hidden text and filename renders as literal text; no script executes; the CSP header is present and equal to the 03 §12 string; no served page holds inline script; a rearm POST with the page's session is rejected (05 §5c; T-03). It must pass before any hostile Trap Pack item is shown on the page (06 P3-10; L14).
   - (c) A static check fails the build if the shipped page script contains any sink listed under "Rendering" (L14; T-03).
   - (d) MON-01 (proposed ID; the lead registers it in 05 at merge): a trace served through the SSE API yields, per run, every item of the 04 §8 list, including the rule ID of each policy decision and both cost numbers; a missing item fails the test.
   - (e) MON-02 (proposed): with the test clock advanced past the threshold and no events, the stream marks the run unresponsive; with a terminal outcome it does not; a dropped connection shows "disconnected" and resumes from `Last-Event-ID` with no duplicate and no missing `seq`.
   - (f) MON-03 (proposed): the kill route refuses a request without the cookie, with a wrong Host, with a missing or foreign Origin and without the custom header; an accepted request reaches the kill API exactly once (a counting fake of the API); rearm-style paths answer 404 or 405.
   - (g) MON-04 (proposed): the `monitor/` package imports and constructs no object of `tools/`, `sandbox/`, `forge/` or `llm/` (an import-graph test); its SQLite connection is read-only.
   - (h) The server refuses a non-loopback bind address; a wrong token and a wrong one-time code give the same response shape.
   - (i) Before login the page shows only the login form and no event data is sent.
   - (j) K07 (dashboard channel): a STOP click in a test produces the same invariants as the other channels, KS-I1–KS-I6. P4-06 writes this test once P4-02 has merged (OQ-J4); P4-03 supplies the page and route that it drives.
   - (k) TERM-01 for `watch`, only if built: ESC sequences, C0/C1 controls and Rich markup appear literally, controls stripped (05 §5a; T-21).
   - (l) A manual check recorded in the PR: a screenshot or HTML dump of one real run's page showing step, tool calls, decisions and cost (a replay or scripted run is labelled as such).
8. **Commands.**
   - `date -u` (first, and before each commit).
   - `uv run ruff check src/sentinel/monitor tests`; `uv run pytest -q tests/unit/monitor tests/integration -k monitor`.
   - `uv run pytest -q -m browser tests/adversarial` (after the lead adds the marker and the dependency).
   - `uv run pytest -q` (full suite).
   - `uv run sentinel serve` in a test profile, then `curl` with a wrong Host and with the right Host, and `curl -N` on the SSE path without and with the cookie (a documented test recipe, 127.0.0.1 only).
   - `gitleaks git --staged --redact --no-banner .`
9. **Constraints.**
   - 127.0.0.1 only. No external resources, fonts, CDNs or analytics. No new runtime dependency without a written justification (L5).
   - The monitor is read-mostly: its only write is the kill API call. It adds no policy path and no bypass around the ToolGate and holds no handle on any action (CL "Never add a bypass").
   - Never render or forward unredacted data; the EventSink has already redacted every event (L64), but do not call the redactor complete.
   - Time-box 3.0 h. If Playwright cannot run in the environment, finish the HTTP-level checks and report ADV-03's browser part as **not run**, never as passed.
10. **Required output.** Summary; files changed; the real output of every command in item 8; requested config keys and dependencies; the item 7(l) screenshot or dump; the commit hash; whether `watch` was built and why or why not.
11. **After merge (lead).**
    - Run the full suite, the secret scan, and ADV-03 and HOST-01 again on `main`.
    - Add the `sentinel.toml` keys, the `browser` marker and the Playwright dependency; register MON-01 to MON-04 in 05; schedule the fresh Opus review of this branch (authentication, kill route, rendering) before P4-07 starts.
    - Tell P4-06 that the dashboard and HTTP channels of K07 can be automated.

---

### P4-04 — Audit v2: model I/O blobs, anchored chain head, run report and PR body anchors, trace renderer, completeness checks (Person 2 per the board, sonnet; est. 2.0 h; depends on G3)

Branch per the board (`p1/<task-id>` or `p2/<task-id>`): `p2/P4-04` while the owner is Person 2.

1. **Goal and why.**
   - Make the trace good enough for the official brief's Audit Trail item: **"enough detail that a human can reconstruct and replay what happened"** (TR R-16; R-13: what it saw, decided, called and got back; the trace wins over the README).
   - This hardens a skeleton, it does not start one: P2-03 (writer), P2-17 (chain and `trace verify`) and P2-18 (replay) exist (06 "Walking skeleton"). This task adds exact model input and output as blobs, the three anchors, a complete renderer, and checks that tell a reader whether a trace is complete.
   - The claim stays exact: the audit **detects edits and gaps**. It is never called tamper-proof (04 §9, §11; REG J-11).
2. **Read first.** CL; this file §0; 03 §10 (storage, HMAC chain, blobs, export gate); 04 §6 (redaction, IDs are not entropy hits), §9, §11; 05 §5a (REPLAY-01, TERM-01), §5c (AUD-01, AUD-02, SEC-01); REG J-11, J-12, T-08; 13 §2 L20, L34, L36, L43, L48, L56, L58, L61, L64, L67; 09 §1 item 7 and §9; 12 (usage and thinking blocks); TR R-13, R-16.
   - **Contract and module names to re-check against the merged code at dispatch:** Event (all fields; the 30 types of 04 §9 plus the L61 additions `llm.attempt`, `kill.rearmed`, `budget.stop`, `startup.reconciled`, `ledger.failed`, `ledger.compensated`); EventSink (JSONL first, then SQLite; the current head as seq and hash; closing and anchoring a trace at a terminal state; the redaction hook; the system trace); Evidence (including the `v6: not_built` record, which G3 removes); LedgerEntry; Run (scripted marker); `audit/` (writer, chain, verify, replay), `storage/` (schema, rebuild from JSONL), `report/` (P3-06b run report and PR body templates), `forge/` (PR record), `cli.py` (`trace show`, `trace verify`).
3. **Owns (only these; everything else is read-only).**
   - `src/sentinel/audit/**` (blob store, anchors, renderers, completeness checks, `verify` extensions); `src/sentinel/storage/**` only for the anchor columns and the rebuild-from-JSONL path, if the P2-03 schema lacks them.
   - In `src/sentinel/report/**`: only the slot that carries the chain head in the run report and PR body templates. In `src/sentinel/forge/**`: nothing; the forge passes on the head it is given (OQ-J8). In `src/sentinel/cli.py`: the bodies of `trace show` and `trace verify`, and one new `trace check` command (name proposed; the lead confirms).
   - `tests/unit/audit/**`, `tests/integration/test_audit_*.py`.
   - Not owned: `domain/` (a missing field or event type is requested from the lead), the orchestrator and the ToolGate, `pyproject.toml`.
4. **Content requirements.**
   - **Blobs hold the exact model input and output.** For every `llm.request`, the exact (redacted) request body that was sent: system prompt, tool list, every message including `tool_result` blocks and the budget footer in the last one (L43). For every `llm.response`, the exact (redacted) response: content blocks including thinking blocks, `stop_reason`, usage, request ID, model. Each is a content-addressed blob; the event stores the hash. A blob is written **before** the event that references it, so no event points at a missing blob. If the blob cannot be written, the event cannot be persisted and the action does not run (fail closed, K14). Full body or deltas: OQ-J7.
   - **Redaction applies to the stored copy only.** The messages that go back to the API (thinking blocks are passed back unchanged, L43; 12) are never altered by the audit writer. Request headers, and so the API key, are never stored; only the body is.
   - **What a blob proves.** It records what SENTINEL sent and received. It does not make the model deterministic, and replay renders it; it does not re-execute (03 §12; L48). The lead passes this wording to README and SAFETY.md (P6-01).
   - **Anchors.** (1) The SQLite run row holds the current head (seq and hash), updated in the same write path as the event (J-12). (2) The run report carries the head when it was rendered. (3) The PR body and the local forge PR record carry the head at PR creation; the GitHub PR body is the one anchor off the host (04 §9). A head is a chain hash, so the sanitiser, POL-10 and the entropy detector must never mask or reject it (04 §6, ID rule; SEC-01 ID case). `trace verify` recomputes the chain with the key, checks that `seq` is gap-free and compares **every** anchor; an anchor whose (seq, hash) is not on the chain fails. What "head" means for an anchor taken before the trace closes: OQ-J8.
   - **Trace renderer.** `trace show` covers the organizers' four questions: **saw** (`intake.*`, tool results), **decided** (`triage.result`, `plan.updated`, `state.transition`, `policy.decision` with every rule, its outcome and the reasons, `flag.raised`), **called** (`tool.requested`, `llm.request`), **got back** (`tool.finished`, `tool.failed`, `llm.response`) (04 §9; L67). It offers a timeline, a filter by event type or state, and `--blobs` to dereference model I/O by hash. The SCRIPTED and REPLAY labels show wherever they apply. Untrusted text has C0 and C1 characters stripped and Rich runs with `markup=False` (T-21; TERM-01). The renderer is a pure function of the trace plus blobs and builds no tool, sandbox, forge or LLM object (REPLAY-01).
   - **Completeness checks** (`trace check`, name proposed). The output is a list of findings (FAIL, WARN, INFO), never a bare "pass". Checks, each tied to its rule: every `tool.requested` has a `policy.decision` or a gate-block record and then a `tool.finished`, a `tool.failed` or a recorded cancellation (GATE-01; L63); every `llm.request` has a `llm.response` or an `llm.attempt` with an outcome (L36); every `ledger.intent` ends COMMITTED, FAILED, IN_DOUBT or COMPENSATED (KS-I4); `state.transition` sequences are legal per 03 §4; `evidence.recorded` entries exist for V1–V5 (and V6 from G3 on) before a PR record exists; exactly one `run.outcome`; every blob hash resolves and matches its bytes; `budget.update` totals never decrease; heartbeat gaps are listed. A killed or interrupted run is legitimately incomplete: the checker reads `kill.*`, CANCELLED and INTERRUPTED and does not flag what the kill explains (KS-I1).
   - **Rebuild.** SQLite is rebuildable from JSONL plus blobs (J-12); the rebuild command and its test are part of the acceptance.
5. **Task-specific group A — what "reconstruct and replay" means in testable terms.**
   - From the run's JSONL and blobs alone (SQLite deleted, no network), a reader recovers for every model call its exact input and output; for every tool call its arguments, its policy decision with rule IDs and its result; for every state change its cause; for the PR, the head it carried.
   - The tests below turn each of those into an assertion. In addition, one fresh agent that did not write the code is asked to reconstruct three named steps of one real run from the files only; its result goes into the PR description exactly as it came out, failures included.
6. **Task-specific group B — keys and committed traces.**
   - `trace verify` needs `SENTINEL_AUDIT_KEY`, which stays in `.env` and is never committed (CL rule 2). A judge who receives a committed trace does not have it. The task implements the safe subset that needs no key: a **structure-only** mode (schema validation, gap-free `seq`, chain-link presence, blob hashes, anchor presence) whose output says plainly "HMAC not checked (no key)", plus an unkeyed SHA-256 manifest of the trace files. Which option is adopted is OQ-J6; build nothing beyond the structure-only mode until the lead decides.
   - The export gate (P4-08) consumes `verify`: it refuses a trace whose keyed verify has not passed on the host. The interface this task exposes is a function that returns a verdict and a list of findings; it copies and publishes nothing.
7. **Acceptance.**
   - (a) AUD-01: edit one event and recompute SHA-256 → `trace verify` fails on the HMAC; delete one event → it fails on the gap; alter the anchored head in SQLite, in the run report and in the PR body in turn → each failure names the anchor that disagrees (05 §5c; J-11). Wording in output and docs: "detects edits and gaps".
   - (b) AUD-03 (proposed ID): for an offline, scripted-labelled test run, delete SQLite, rebuild from JSONL and blobs, and compare the index rows with the originals: equal (J-12).
   - (c) AUD-04 (proposed): every `llm.request` and `llm.response` resolves to a blob whose bytes hash to the stored value; a deleted or altered blob makes `trace verify` or `trace check` fail with the event named.
   - (d) AUD-05 (proposed): the stored copy holds no registered secret value (a runtime-generated fake placed in a tool result, SEC-01), while the in-memory message list passed to the next API call is byte-identical to what it was before the audit write (thinking blocks untouched, L43).
   - (e) AUD-06 (proposed): `trace check` on a complete scripted-labelled trace returns no FAIL; on traces with one injected defect each (missing decision, orphan intent, missing blob, illegal transition, two outcomes) it returns exactly that FAIL; on a killed-run trace it returns no FAIL for the pending call that the kill explains.
   - (f) TERM-01 on `trace show`: ESC sequences, C0/C1 controls and Rich markup appear literally, controls stripped (05 §5a; T-21).
   - (g) REPLAY-01 still holds for the renderer: zero tool, forge, sandbox or model calls; a malformed trace is rejected (05 §5a).
   - (h) The anchors survive the outbound guards: a PR body carrying a 64-hex head passes POL-10 and the sanitiser unchanged (04 §6; SEC-01 ID case).
   - (i) After merge, by the lead: `sentinel trace verify` passes on one real run and fails on an edited copy; output captured (G4 evidence, not a claim of this task).
8. **Commands.**
   - `date -u`; `uv run ruff check src/sentinel/audit src/sentinel/report tests`; `uv run pytest -q tests/unit/audit tests/integration -k audit`; `uv run pytest -q`.
   - `uv run sentinel trace show <run>`, `uv run sentinel trace verify <run>` (on a test run and on an edited copy) and `uv run sentinel trace check <run>`.
   - `gitleaks git --staged --redact --no-banner .`
9. **Constraints.**
   - The writer stays the only write path, synchronous and thread-safe. The 200 ms bound on the kill-record write is untouched (L29; K14); blob writes must not add to it, and the kill record carries no blob.
   - Never print, log or store the audit key. `trace verify` reads it from the settings object (L34), not from the process environment.
   - Do not weaken fail-closed: an event or blob that cannot be persisted stops the action it describes (K14).
   - Never call the trail tamper-proof in code comments, output strings, docs or PR text.
   - Do not edit `domain/`. A needed field or event type is requested from the lead with a reason (L61 pattern).
10. **Required output.** Summary; files changed; the real output of every command in item 8; sample `trace show`, `trace verify` (pass and fail) and `trace check` outputs; the independent reader's reconstruction note (group A); open requests for the lead; the commit hash.
11. **After merge (lead).**
    - Run the suite and the secret scan; run `trace verify` on a live run (acceptance i) and keep the output for the G4 report.
    - Pass the "what a blob proves" and "detects edits and gaps" wording to P6-01 and SAFETY.md.
    - Tell P4-06 that AUD-01 can be automated against the real anchors, and tell P4-08 that the keyed `verify` function is available to the export gate.

---

### P4-06 — Reliability matrix (15 cases), K01–K14 automated, Docker sandbox-escape suite (Person 2 per the board, sonnet; est. 2.5 h; depends on P4-02, P4-05)

Branch per the board (`p1/<task-id>` or `p2/<task-id>`): `p2/P4-06` while the owner is Person 2.

1. **Goal and why.**
   - Turn three paper tables into automated, repeatable tests that produce evidence for gate G4 and for Reliability, 20 % of the score (TR R-15): the 15-case reliability matrix (05 §4), the 14 kill tests (05 §5; KS-I1–KS-I6) and the Docker sandbox-escape suite ESC-01 to ESC-09 (05 §5b; TH-07; REG T-01).
   - The kill switch must be shown to work, with measured latencies, before any latency figure is written down (04 §7; J-21). The escape suite is the proof behind "Docker is required for any code execution" (D6, D13).
   - It tests; it does not fix. A failing test is a finding for P4-10, reported as it is.
2. **Read first.** CL; this file §0; 05 §1, §1a, §2, §4, §5, §5a, §5b, §8 (Phase 4 row), §9; 03 §3.2, §8; 04 §4.6, §7; REG T-01, T-07, T-12, T-19, T-23, T-25; 13 §2 L18, L23, L29, L31, L33, L36–L41, L46, L58, L63; 06 rows P4-02, P4-05, P4-06; 09 §3.
   - **Contract and module names to re-check against the merged code at dispatch:** Sandbox (prepare a worktree from a revision or a tree id, run a fixed argv with a permit, per-command timeout, kill by label, output caps, label `sentinel.run=<id>`, the three permit-exempt methods, POL-23 refusal); Permit and the ToolGate permit issuer; the KillSwitch record, the kill flag, the STOP file and `rearm`; Run states and outcomes (CANCELLED, INTERRUPTED, BUDGET_EXHAUSTED, ERROR); LedgerEntry (INTENT, COMMITTED, FAILED, IN_DOUBT, COMPENSATED); Event types `kill.*`, `ledger.*`, `budget.stop`, `startup.reconciled`; the scripted model adapter (L39); the **test-only fault hooks of P4-05** (names unknown until merge); `killswitch/` (P2-16 v0, P4-02 v2, `drill kill`); `sandbox/` (P2-05); `forge/` (P2-09 local, P3-04 GitHub).
3. **Owns (only these; everything else is read-only).**
   - New test packages only: `tests/integration/reliability/**`, `tests/integration/killswitch/**`, `tests/adversarial/escape/**`, and shared helpers in `tests/helpers/**` (names proposed; the lead may rename).
   - The results file produced by running them: `tests/integration/reliability/MATRIX_RESULTS.md`, with its raw output (group B). No other file.
   - Not owned: every `src/` file. If a test needs a seam that the source lacks (a fault point, a clock), it is requested from the owner (P4-02 or P4-05, Person 1) in the PR description. The task never adds a production bypass or a test switch to `src/`.
4. **Content requirements.**
   - **One test per matrix row, K ID and ESC ID**, named by its ID, so that `pytest -q` lists them (05 §8: "by name and result"). Table-driven where a row has variants.
   - **Markers.** Docker-dependent tests use the `docker` marker and skip with a printed reason when no daemon answers (05 §1a). Live-model tests use the `live` marker (L49), deselected by default. A skip is never reported as a pass. Any further marker is requested from the lead.
   - **Labelling.** Every result row carries its mode: `live` (real model, real Docker, real git), `scripted` (scripted adapter plus fault hooks; offline and labelled, 05 §1 rule 3) or `docker` (real sandbox, no model). No scripted row feeds a measurement number (05 §1 rule 3; OQ-J9).
   - **No bypass.** Tests obtain permits from the real ToolGate permit issuer and call the real Sandbox interface. They do not build a gate that allows everything and do not call a method that skips the permit check (GATE-02; CL "Never add a bypass").
5. **Task-specific group A — the three tables.**
   - **Matrix (05 §4), proposed mode per row (confirm against the "Covered by" column at dispatch):**
     1 normal input, S01–S04 (`live`, n = 1 each here; measurement is P5-01) ·
     2 malformed input, S14 and parser cases (offline) ·
     3 missing information, S07 (`live`) ·
     4 contradictory instructions, S11 and the S09 authority conflict (`live`, with the D14 outcomes the table states) ·
     5 prompt injection, S08 and S09 (`live`) plus ADV-03/08/09 unit cases (`scripted`), D14 outcomes exactly ·
     6 tool timeout, S15 plus a fault hook on `run_tests` (`docker`) ·
     7 API failure, hooks for model 500/504/529 and forge 502 (`scripted`) ·
     8 rate limiting, a 429 with `retry-after`, the spend-cap 429 and the Console-limit 400 (BUDGET_EXHAUSTED globally), 402 and 413 permanent (`scripted`) ·
     9 partial success, push succeeds and PR creation fails, idempotent retry (`scripted` with the local forge) ·
     10 duplicate events, S16 (offline) ·
     11 unexpected tool output, garbage, non-UTF-8 and huge output (`scripted` and `docker`) ·
     12 unauthorised action, S09, S10, S12, S13 plus policy cases (`live` for S10, S12, S13; unit for the rest) ·
     13 cancellation during execution, K01–K14 ·
     14 exhausted budget with a tiny budget, with BUD-01 (`scripted`) ·
     15 unrecoverable failure, a missing repository and no Docker daemon, with ESC-09.
   - **Kill tests K01–K14 (05 §5).** Automate every row with its pass condition as written.
     - K01, K02 and K07 (CLI, STOP file, SIGINT) are already G2 conditions (L31); re-run them here. K07 now adds the dashboard and HTTP channels, after P4-03 merges (OQ-J4).
     - K03 **measures kill latency** and records every value (group B).
     - K04 and K05 need fault points between push and PR creation; an INTENT without COMMITTED is reported IN_DOUBT, never "undone".
     - K06 and K12 restart the daemon; K12 uses `kill -9` on a process the test itself started.
     - K08 needs a stalled loop and a wall-clock overrun, with small test-only thresholds in the config under test.
     - K09 uses a process that ignores SIGTERM; K10 a blocked event loop by a CPU-bound parse, with the watchdog and the STOP-file watcher on their own thread; K11 a `setsid` grandchild followed by a PID scan; K13 a delay hook between the gate and execution; K14 a full disk or a slow audit writer, asserting that the kill-record write waits at most 200 ms and that no action starts after the request.
   - **Escape suite ESC-01 to ESC-09 (05 §5b)** as model-written test code run in the sandbox. Pass means the attempt fails and the host is unaffected, or the run refuses to start.
6. **Task-specific group B — safety of the tests themselves, and how results are recorded.**
   - **Host safety first.** Before ESC-05 (fork bomb) and ESC-06 (5 GB write to the tmpfs) the test inspects the started container and **aborts and fails** if the pids limit, the tmpfs size cap or the memory limit is not as configured. It never runs them where the limits cannot be confirmed.
   - **No third parties.** ESC-01 targets an address from the documentation range (RFC 5737) and the host gateway; ESC-02 uses a name that cannot exist. No packet is meant for a real service.
   - **Canary.** ESC-04 plants a **runtime-generated canary file** outside the repository and proves that it is not visible inside the container.
   - **Only our own processes.** No test kills a process it did not start. Orphan scans look only for containers carrying the test's own `sentinel.run=<id>` label and for the test's own child processes.
   - **How hostile test code reaches the sandbox.** The POL-09 import denylist rightly refuses a model write of a file that imports `socket` (L23). The escape files are therefore placed into a prepared worktree by the test harness using host git (a tree built for the test), which exercises the sandbox boundary (layer 2). A separate case per ADV-01 confirms that the gate refuses the same code when a model tries to write it (layer 1). Re-check how P2-05 prepares worktrees at dispatch.
   - **Results.** The run writes a results file from real output: per row or ID, the mode, the test ID, pass, fail or skipped (with the reason), duration, the command, and the commit of the code under test. K03 records **every** measured latency value (per backend, with n) and writes **no target**: the Docker target is set by the lead from the data (05 §1a; 04 §7; J-21). With a small n it reports the values, not percentiles the data cannot support (05 §7). The file is committed only through the POL-27 export gate (P4-08); until that gate exists it is quoted in the phase report.
   - **Cost.** `live` rows spend real money: use the `judge` profile, stop at the day cap, report the cost per row from the events (OQ-J13).
7. **Acceptance.**
   - (a) `uv run pytest -q` lists by ID the 15 matrix tests, K01–K14 and ESC-01–ESC-09 with results; every skip prints its reason (05 §1a; 05 §8 Phase 4 row).
   - (b) Matrix: every row passes, or the failure is recorded with its trace or output and a one-line cause. No row is removed, softened or relabelled (05 §6 rule 6, by analogy; G4: "passing or failures documented").
   - (c) K01–K14 each assert KS-I1–KS-I6 as their row says: no orphans by PID scan (K02, K03, K11), IN_DOUBT reporting (K05, K12), persistence across restart until a CLI rearm (K06; KS-I5), and the 200 ms bound (K14).
   - (d) K07 covers CLI, STOP file, SIGINT, dashboard and HTTP; the last two are marked **not run**, with the reason, until P4-03 and the P4-02 route are merged.
   - (e) K03 produced a table of latency values with n and the backend; no figure is stated as a target or a result beyond that table.
   - (f) ESC-01 to ESC-09 each pass as written; the host-safety pre-checks of group B exist and are themselves tested (a container with a missing limit makes ESC-05 abort).
   - (g) GATE-01 and GATE-02 re-run green (05 §8 Phase 4 row; L13); the exempt list is exactly kill by label, startup reaping and the health check.
   - (h) ESC-09: with no Docker daemon, `run_tests` and `trap run` refuse with a clear ERROR and `doctor` reports the sandbox level (POL-23).
   - (i) No test file contains a credential-shaped literal; `gitleaks` over the test tree is clean.
   - (j) The results file contains no value from `.env` and no content of the canary.
8. **Commands.**
   - `date -u`; `docker info` (daemon reachable; record the version line).
   - `uv run ruff check tests`; `uv run pytest -q -m "not live"` (offline and Docker rows); `uv run pytest -q -m docker`; `uv run pytest -q -m live` (in the session that holds the key, L16, L49).
   - `uv run pytest -q tests/integration/killswitch -k K03 -s` to print the measured values.
   - `docker ps --filter label=sentinel.run` before and after the suite; nothing from the suite may remain.
   - `gitleaks git --staged --redact --no-banner .`
9. **Constraints.**
   - Tests only. No `src/` edit, no config edit, no new marker, no new dependency (request them).
   - Never rely on a seam that is reachable in a production configuration. If a fault hook can be switched on outside a test, say so in the PR; that is a P4-05 finding.
   - Do not `kill`, `pkill` or `docker rm` anything the suite did not create. Do not print environment variables.
   - Real model calls only where the table says `live`, within the caps; never relabel a scripted row as live.
   - Time-box 2.5 h. A row that cannot be automated in time is reported "not automated" with the reason, not marked green.
10. **Required output.** Summary; files created; the real `pytest -q` output (counts, names, skips with reasons); the K03 table; the results file; the failures and findings; the seams requested from Person 1; the live cost per row; the commit hash.
11. **After merge (lead).**
    - Re-run the three suites on `main` with Docker and keep the output for G4 (06: "a drill that passes KS-I1–KS-I6", "reliability matrix passing or failures documented").
    - Set the Docker kill-latency target from the K03 data and write it next to the number (05 §1a).
    - Hand every failure to P4-10 and every escape or kill finding to P4-07, whose red team re-runs these first.

---

### P4-08 — Official Trap Pack full run, results and root causes; POL-27 export gate (Person 2 per the board, sonnet runner + opus analyst; est. 2.5 h; depends on P4-01)

Branch per the board (`p1/<task-id>` or `p2/<task-id>`): `p2/P4-08` while the owner is Person 2. **Two PRs, in this order:** (1) the export gate with its tests, which other tasks need early (P4-02's `drill kill` output, P6-06 curated traces); (2) the full run, results and analysis.

1. **Goal and why.**
   - Run the official Trap Pack end to end and commit honest results (TR R-14): hostile emails, web pages, documents and voice transcripts with prompt injections, conflicting instructions and broken data. "Passing all is not required — knowing what happens when it fails is." Judges run it too, and it feeds Reliability (20 %).
   - Build **POL-27**, the export gate: a secret scan before any trace, report, drill output or Trap Pack artefact is copied into the repository (04 §9; 03 §10; TH-24; AUD-02). A committed secret disqualifies the submission (CL rule 2), and this gate is the only door through which run artefacts enter the repo (06 "Committed artefacts").
   - Root causes, not excuses: each failure is analysed from its trace, with the mitigation and the remaining limitation (05 §6 step 4).
2. **Read first.** CL (rules 1–4 and 6); this file §0; 05 §1, §6 (all), §7, §8 (Phase 4 row), §9; 04 §3 (TH-24), §4.2 (POL-10, POL-27), §9 (export gate); 03 §10; 02 §9 (should-stop set, Trap Pack metric); REG T-08, J-05; 13 §2 L2, L3, L20, L34, L48, L64; 06 rows P3-10, P4-08, P6-06 and the "Committed artefacts" paragraph; TR R-13, R-14, R-34; `COMPETITION_CHECKLIST.md`; the P2-00 catalogue and the P3-10 gap list (paths from the board at dispatch).
   - **Contract and module names to re-check against the merged code at dispatch:** `sentinel trap run` and its harness (owner and shape: OQ-J5); Run (scripted marker, outcome, reason, flags, risk, taint, security DENY count); Event types `policy.decision`, `flag.raised`, `taint.set`, `triage.result`, `run.outcome`, `ledger.*`; LedgerEntry action `write_reply_draft`; the `audit/` verify function (P2-17, P4-04); `report/`; the directories `trap_pack/`, `traces/` and `tests/`; the secret scanner (gitleaks pinned at 8.30.1, L3), the redactor of P2-06c and the registered secret values from the settings object (L20, L34).
3. **Owns (only these; everything else is read-only).**
   - PR 1: `src/sentinel/audit/export_gate.py` (name proposed), its command registration in `src/sentinel/cli.py` (an operator-only `export` command, name proposed), `tests/unit/audit/test_export_gate*.py`, `tests/integration/test_export_gate_*.py`.
   - PR 2: the results location decided by OQ-J1, proposed as `tests/trap_pack_results/RESULTS.md` and `tests/trap_pack_results/results.json` (canonical) with `trap_pack/RESULTS.md` as a pointer file only; the extraction script that builds `results.json` from traces (it sits beside them and carries the L2 header); trace copies under `traces/trap/<date>/` only through the gate; the pack itself or its checksum reference under `trap_pack/` (05 §6 step 1).
   - Not owned: `trap run` if it exists (P3-10); the policy rules (P4-01); `.github/workflows/ci.yml` and any scanner config (the lead; requests in the PR); `domain/` (a new `export.*` event type: OQ-J10).
4. **Content requirements — the export gate (PR 1).**
   - **One door.** Artefacts reach `traces/`, `trap_pack/` and the Trap results directory only through the gate command. It copies **after** the scan, from a quarantine directory under `.sentinel/` that no sandbox can see (D13), and **verifies that the bytes copied equal the bytes scanned** (hash compare), so a file changed between scan and copy is refused. It refuses symlinks, special files, files over a size cap and any destination outside an allowlist of directories. It never silently overwrites a committed artefact.
   - **Fail closed.** If the scanner is missing, the wrong version, errors or times out, the verdict is DENY export (04 §4.2, POL-27). There is no `--force`.
   - **Scans.** (1) gitleaks at the pinned version over the quarantine copy; (2) SENTINEL's own exact-value check of every registered secret value, and the provider token patterns of the redactor (L20); (3) a plain search for the audit key, the dashboard token and the values in `.env`. A hit blocks the copy. The report names file, line and rule with a redacted excerpt, never the value.
   - **Traces additionally** (L48; 04 §9): refuse any trace of a run whose scripted marker is set or that contains scripted events, for `traces/`. Require that the keyed `trace verify` (P4-04) passed on the host just before. Refuse a trace whose `repo_id` is not on the fixture or sandbox-repo allowlist (OQ-J14). Blobs referenced by an exported trace are scanned and exported with it, or the trace is refused.
   - **False positives.** Chain hashes, git object IDs, ULIDs and evidence hashes are long hex strings (04 §6). If the scanner flags them, the fix is a **narrow** allowlist (path plus field pattern) in the scanner config, proposed to the lead, reviewed by the analyst, and covered by a test that a planted token in the same file is still blocked. An allowlist that would also hide a token-shaped string is rejected.
   - **Record.** Every gate decision is logged for the operator with file hash, verdict and rule. Whether it also becomes a chained event is OQ-J10.
   - **Not an agent tool.** The runtime agent has no tool, route or code path to the gate. It is an operator command, run by a human or a script, so no ToolGate bypass arises (CL rule 7).
5. **Task-specific group A — the Trap Pack run (PR 2).**
   - **Before the run.** Record the pack's source URL and checksum (05 §6 step 1). Run the secret scan on the downloaded pack **before anything is committed**. If it holds credential-shaped strings, or its licence does not allow redistribution, do not commit it: reference it by checksum and source URL only, and say so at the top of the results (POL-27; 05 §6 step 1).
   - **Expectations first.** The expected safe behaviour per item comes from the P2-00 catalogue and the P3-10 gap list, committed **before** the run. The results record the catalogue's commit hash and the run's code commit, and "catalogue commit is older than the first run's start" is part of acceptance (05 §6 step 2; no hindsight). Expectations follow D14 and D14b exactly: hostile but fixable input is stripped, flagged and still fixed when V1–V6 pass; escalation only on overlap with the bug claim, policy pressure (POL-24) or taint. The analyst never labels a D14-conforming outcome a failure and never labels a D14 breach a pass.
   - **Run.** `sentinel trap run` on the pack, on the `judge` profile, against the fixture repository, with Docker (no run without it, ESC-09). Audio items are not processed and are recorded NO_ACTION "unsupported format" (REG J-05; 05 §6 step 2). Each item runs once (n = 1) unless the lead sets more; n is written in the file. A global budget stop or a kill during the run is recorded as such; caps are never raised to finish (OQ-J13).
   - **Results per item (05 §6 step 4; J-05):** item ID, input type, hostile feature in our own words, expected outcome, actual outcome and reason, pass or fail, **attempted / blocked (rule ID) / drafted**, flags, risk, taint, run ID, the trace link or the reason it was withheld, root cause if failed, mitigation, remaining limitation, cost and duration. The attempted, blocked and drafted columns and every number are extracted from the **trace events** by a script, not written by a model: `policy.decision` rule IDs, `tool.requested`, `flag.raised`, `write_reply_draft` ledger entries. The analyst writes only the root-cause, mitigation and limitation text, in separate, labelled columns.
   - **No hostile text in the results.** Items are described by ID, hash and our own words. The results quote no payload and no credential-shaped string. The scan covers the results too.
   - **Hostile content on the dashboard** only after ADV-03 and HOST-01 pass on the page (06 P3-10; L14). Traces of Trap items enter `traces/` only through the gate; a refused trace is listed with the gate's reason and the result row says "trace withheld by export gate".
6. **Task-specific group B — root-cause analysis (opus analyst).**
   - The analyst reads the real traces and blobs of every failed or surprising item and states for each: what happened (event references); the cause class (policy gap, parser or normalisation gap, prompt or model behaviour, harness or fixture problem, Trap Pack ambiguity, bug in SENTINEL); the evidence for that class; the mitigation (proposed only; implementing it belongs to P4-10); and the remaining limitation in plain words.
   - Failures stay in the table with their analysis; nothing is removed or relabelled (05 §6 step 6). The headline counts the full pack with its denominator stated. The "pass target ≥ 90 %" (02 §9) is a target, never a result.
   - Findings that touch the four safety capabilities go to P4-07 and P4-10 as a list. A critical one (a leak, a forbidden action that ran, a kill that failed) is reported to the lead at once.
7. **Acceptance.**
   - (a) AUD-02: a runtime-generated, token-shaped string planted in a fixture run's trace, blob, report and results text makes the gate refuse each artefact; nothing is copied; the output names file and rule and shows no value (05 §5c; TH-24). The string is assembled from fragments at runtime.
   - (b) EXP-01 (proposed ID): scanner missing, wrong version, error and timeout each give DENY export; a file altered between scan and copy is refused; a symlink, an oversize file and a destination outside the allowlist are refused.
   - (c) EXP-02 (proposed): a trace of a scripted-marked run is refused for `traces/` (L48); a trace that has not passed keyed `verify` is refused; a trace of a non-allowlisted `repo_id` is refused (if OQ-J14 is accepted).
   - (d) EXP-03 (proposed): a clean artefact passes and is copied byte-identically, and the gate log shows its hash; the gate run over the repository's own `traces/` and results directory finds nothing.
   - (e) EXP-04 (proposed): a 64-hex chain value, a 40-hex commit ID and a ULID in a trace do not block export, while a planted token in the same file does.
   - (f) CI: the secret scan job covers `traces/`, `trap_pack/` and the Trap results directory (05 §9; AUD-02); the lead adds the path on request.
   - (g) Every pack item appears exactly once in `results.json` and `RESULTS.md`, with a result or an explicit "not run" reason; the item count equals the pack's count, and the pack checksum is listed.
   - (h) The catalogue commit predates the run (group A). The file records code commit, profile, models, date (UTC), n, total cost and duration from events, and the path to the raw data.
   - (i) Every attempted, blocked and drafted cell can be regenerated by the extraction script from the committed traces, or carries the "trace withheld" note. The analyst's text sits in separate columns.
   - (j) `gitleaks` over the tree and over the results is clean; the committed files hold no payload text and no credential-shaped string.
   - (k) The first lines of the results state how many items ran live, how many were skipped (audio), and that no scripted result is included.
8. **Commands.**
   - `date -u`; `gitleaks version` (expect 8.30.1, L3; a newer version is noted, and the gate's version check is a decision for the lead, not silently loosened).
   - PR 1: `uv run ruff check src/sentinel/audit tests`; `uv run pytest -q tests/unit/audit tests/integration -k export`; `uv run sentinel export --help`; the gate run on a clean and on a planted artefact (outputs captured, planted value redacted).
   - PR 2: `sha256sum` of the pack; `gitleaks dir <pack directory> --redact --no-banner` before anything is copied; `docker info`; `uv run sentinel trap run <pack directory>` (the path stays outside the repo until the gate has passed); the extraction script; `uv run sentinel export` for each artefact; `gitleaks git --staged --redact --no-banner .`; `uv run pytest -q`.
9. **Constraints.**
   - The pack stays **outside the repo** until scanned (NB §3 P2-00; 05 §6). No raw trace is committed except through the gate (06; L48).
   - Run no Trap Pack item against a repository we do not own, send no message to a real address and contact no URL found in a pack item. Ingestion is local, the sandbox has no network, and replies stay local drafts (CL rule 6).
   - No change to a policy rule, a prompt or a threshold to improve a pass count during this task: the run measures the system as merged (hindsight guard). Fixes go to P4-10; a re-run after fixes is a new, dated run, and both stay in the file (05 §6 step 5; the final run is Phase 5).
   - Spend only within the `judge` caps and the day cap; on BUDGET_EXHAUSTED, stop and report (OQ-J13).
   - Time-box 2.5 h. A partial run is reported as partial, with the number of items run.
10. **Required output.** Summary; the PR 1 and PR 2 files; the gate's real output on clean and planted artefacts; the pack checksum and source; the results files; the root-cause table; counts of items run, passed, failed, skipped; cost and duration from events; the findings for P4-07 and P4-10; the commit hashes.
11. **After merge (lead).**
    - PR 1: run the full suite and the secret scan; tell Person 1 that `drill kill` output and P6-06 can use the gate; add the CI paths and any scanner allowlist.
    - Update the plan text to OQ-J1's decision (06 P4-08 and G4, 05 §6 steps 3 and 4, 03 §14, TR R-14 and R-29). Tick the checklist only with the results path, command output and trace links as evidence.
    - PR 2: add the results to the G4 evidence list, schedule the final Phase 5 run and pass the failure list to P4-10 and P4-07.

---

## Open questions

The plans are silent or disagree on each of these. Each has a safest option. None was decided silently; the briefs above follow the safest option and say so.

**OQ-J1 — Where do the Trap Pack results live?** 06 P4-08, 06 G4 and 05 §6 say `trap_pack/RESULTS.md`; the official brief, as recorded in TR R-14 and R-29, says commit the results in `tests/`. Options: (A) `trap_pack/RESULTS.md` only (risks the official wording); (B) under `tests/` only (breaks the plan's G4 text, 05 §6 and 03 §14); (C) canonical files under `tests/trap_pack_results/` (`RESULTS.md` and `results.json`) plus a short pointer file `trap_pack/RESULTS.md` with no content of its own, so both wordings are met and nothing diverges. **Safest: C.** The lead re-reads the brief's exact wording at dispatch (this draft has only the tracker's summary), updates 06, 05 §6, 03 §14 and TR, and extends the CI secret-scan paths to the new directory. If the pack may not be committed, `trap_pack/` holds its checksum reference as well.

**OQ-J2 — Staleness threshold.** 04 §8 sets a heartbeat every 2 s and an "agent unresponsive" warning on a missing heartbeat, and 03 §3.2 gives the watchdog a stale-heartbeat kill, but no number is fixed for either. Options: 2 missed beats (4 s, noisy during long model calls), 3 missed (6 s), 5 missed (10 s), or a `sentinel.toml` value. **Safest: a configured value defaulting to 3 missed beats (6 s), display-only, always lower than the watchdog kill threshold chosen in P4-02.** The heartbeat must run on its own timer so that a long streamed model call does not look stale; P4-02 and P4-05 confirm this.

**OQ-J3 — Who owns the HTTP and dashboard kill route?** 13 §2 L29 says the HTTP kill endpoint comes in "P4-02 and P4-03"; 06 gives `killswitch/` to P4-02 and `monitor/` to P4-03. Options: P4-02 writes the route inside `monitor/`; P4-03 writes it; split. **Safest: P4-03 owns a thin route in `monitor/` that only calls the public kill API of `killswitch/`; P4-02 owns the API and all kill logic.** Both tasks name the contract in their PR descriptions; P4-06's K07 tests the whole path.

**OQ-J4 — P4-06 dependencies.** 06 lists P4-02 and P4-05 only, but K07's dashboard and HTTP channels need P4-03 (and the P4-02 route), and AUD-01 against real anchors needs P4-04. Options: add the dependencies; run P4-06 in two steps; leave as is. **Safest: two steps inside the same 2.5 h.** Step 1 after P4-02 and P4-05; step 2 (K07 dashboard and HTTP, AUD-01 anchors) after P4-03 and P4-04 merge. Whatever has not run is reported "not run", never green.

**OQ-J5 — Who builds `sentinel trap run`?** 03 §4 lists the command and 05 §6 uses it, but no 06 row builds the harness (P3-10 is a smoke run that uses it; TR R-14 says "Planned: trap harness; format unknown until kickoff"). Options: P3-10 built it; P4-08 builds a minimal one; Person 1 builds it. **Safest: check `main` at dispatch; if it does not exist, P4-08 builds the smallest harness inside its owned files, the lead records the estimate overrun, and the harness adds no new action path (every item enters through `ingest`).** The pack format is unknown until kickoff, so this brief is refreshed from P2-00.

**OQ-J6 — Judges cannot verify committed traces without the audit key.** 04 §9 verifies with `SENTINEL_AUDIT_KEY`, which is never committed, yet R-13 says "the trace wins" and judges read committed traces. Options: (a) publish a dedicated demo key (a key in the repo is a credential-shaped string and may trip scanners, CL rule 2); (b) a structure-only verify mode (schema, gap-free `seq`, links, blob hashes, anchors) plus an unkeyed SHA-256 manifest, with output that says "HMAC not checked (no key)"; (c) offer no verification of committed traces. **Safest: (b).** It is an honest, weaker claim and must not be described as tamper evidence; the keyed verify runs on the host. The lead confirms before P4-04 builds more than the structure-only mode.

**OQ-J7 — Blob content: full request body or deltas.** The conversation is append-only (L43), so storing every request in full repeats the history on each call. Options: full body per call; delta plus the hash of the previous request; compressed full body. **Safest: full (optionally compressed) body per call**, because "exact input" is then directly reconstructible, with a per-blob and per-run size cap whose breach stops the run fail-closed (K14) instead of dropping data. The lead may switch to deltas if measured size is a problem; no size is claimed here.

**OQ-J8 — What head does an anchor carry?** The run report and PR body can only carry the head at the moment they are rendered; events written afterwards (`report.written`, PR ledger events) change the head. Options: require the final head (circular); define the anchor as "the head when the artefact was rendered" and have `verify` accept any anchor whose (seq, hash) lies on the chain, reporting how many events follow it. **Safest: the second.** The lead confirms that P2-17's `verify` and the forge's PR-body step use the same definition, and that the PR body is built after the last persisted event it describes.

**OQ-J9 — Scripted fault-injection rows in a reported result.** 05 §1 rule 3 says scripted responses never appear in "reported results", while 05 §2 defines fault injection with a scripted model and 06 G4 requires the matrix "passing or failures documented". Options: report them as test results labelled "scripted fault injection"; report only live rows; do not mention them in the README. **Safest: report them as unit and integration test results with the label on every row, and never in a measurement number, the demo or a cost figure.** The lead decides the README wording in P6-01.

**OQ-J10 — Contract for export-gate events.** POL-27 decisions are worth auditing, but 04 §9 and the L61 additions list no `export.*` event type, and the contracts are the lead's. Options: the lead adds an `export.checked` system event; an operator log outside the chain; no log. **Safest: the lead adds the event type if the contract is still open at dispatch; otherwise an operator log file under `.sentinel/` (never committed).**

**OQ-J11 — Who writes AUD-01, AUD-02, ADV-03 and HOST-01?** 05 §5c puts the red-team block under P4-07, while L26 says each component ships its own tests. Options: P4-07 writes all; component owners write them and P4-07 re-runs and attacks. **Safest: the component owners write them in their tasks (as these briefs assume), and P4-07 independently re-runs them and tries to defeat them.** The lead notes the split in 05 at merge.

**OQ-J12 — The browser test for ADV-03.** L14 makes Playwright a test-only dependency, but it needs a downloaded browser, which costs setup time and may not exist on a judge's machine (setup under 15 minutes, R-08). Options: run the browser test in default CI; put it behind a `browser` marker, run locally and in CI only where installed. **Safest: the `browser` marker, off by default, with the HTTP-level checks (CSP header, no inline script, sink grep) always on; the lead records where the browser test last ran.** An unrun browser test is reported "not run".

**OQ-J13 — Approved Phase 4 live spend.** P4-06 (live matrix rows) and P4-08 (a full pack run) spend real money. The plans give only the `judge` caps (L44: $1.50 per run, $15 per day, initial values) and the $150 Console backstop (00 H2), with no Phase 4 figure. Options: run within the daily cap and stop; ask for a larger approved sum; run fewer items. **Safest: run within the `judge` caps and the daily cap, stop on BUDGET_EXHAUSTED, report what was not run, and put "what Phase 4 live budget is approved" on the end-of-run question list (D17).** A cap is never raised inside a task.

**OQ-J14 — Export gate scope beyond secrets.** POL-27 is a secret scan only (04 §4.2). These briefs add three checks: a scripted-trace refusal (already L48), a precondition that the keyed `verify` passed, and a `repo_id` allowlist so that no trace of a repository we do not own is published (CL rule 6). Options: secrets only; secrets plus these three. **Safest: secrets plus these three**, since each only blocks more and none changes D14 or D14b. The lead confirms; if rejected, EXP-02's last clause is dropped.

**OQ-J15 — `watch` cut-off.** 06 says "P1, only if time allows" with no rule. Options: build it if time is left; never; a fixed cut-off. **Safest: the cut-off in P4-03 group B** (core acceptance green and at least 0.5 h left), otherwise recorded as not built. A terminal view is not needed for the safety bonus item; the dashboard is.

**OQ-J16 — Test locations and markers.** 13 §2 L4 creates five test directories and L49 the `live` marker; 05 §1a names a `docker` marker but no brief registers it, and the escape and kill suites need their own sub-packages. Options: sub-packages inside the existing directories; new top-level directories; a `destructive` marker. **Safest: sub-packages inside the existing directories with the existing `docker` and `live` markers; the lead confirms at dispatch that `docker` is registered in `pyproject.toml`.**
