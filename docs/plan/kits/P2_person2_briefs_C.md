# Draft briefs C for Person 2's Phase 2 tasks (P2-15, P2-11, P2-12, P2-00) — planning text, no code — drafted 2026-11-27 for review

> **Planning text only.** `date -u` at drafting: 2026-11-26 23:37 UTC, before kickoff (2026-11-27 18:00 UTC). No code, configuration, test or fixture is written here (CL rule 1). Nothing in this file is built, run or measured, and every estimate is a planning estimate from 06.
>
> Person 1's session drafted these briefs, and since D18 (L69) it runs P2-15 and P2-11 itself, on branches `p1/<task-id>` claimed on the board and pushed before dispatch (L70). Ruthler keeps P2-12 and P2-00 (branches `p2/<task-id>`), with the fallbacks of L71, L111 (P2-12 at T+7.0) and L74, L115, L167 (P2-00). Each brief is self-contained for a fresh subagent in its own worktree.
>
> Patched on 2026-11-27, before kickoff (`date -u` showed 01:12Z), for the re-check of briefs A and C (L189 N2, N5 and N9) and for L190 (both sessions catalogue the Trap Pack with the L167 script).

## 0. How to use these drafts

- **Authority.** As in 13 §1: D1–D19 (00 §3), REG §1 and §7a, the lead decisions L1–L68 (13 §2) and the decisions in all of 14 §1–§2 come first, then the plan files. A brief here that disagrees with any of them is corrected, not followed.
- **Source tags.** As in 13 §1 (00–12 = `docs/plan/` files; REG; HO; CL; INC; Ln = a decision in 13 §2). Also used here:
  - R-nn = a row of `REQUIREMENTS_TRACKER.md`;
  - "13 §4 P2-xx" = Person 1's brief for that task;
  - OQ-Cn = a question of the first draft, now answered; §2 only names the answering decision;
  - "14 §1–§2" = the task board and every lead decision from L69 on in `docs/plan/14_PHASE2_PERSON2_KIT.md`; the briefs cite all of 14 §1–§2, never a closed range (L189).
- **Shared rules.** The "Shared rules for every brief below" of 13 §4 apply to every brief here and are not repeated. The branch is `p1/<task-id>` for P2-15 and P2-11 (Person 1's session, D18; claimed on the board and pushed before dispatch, L70) and `p2/<task-id>` for P2-12 and P2-00 (Ruthler). Commit messages and PR descriptions of moved tasks say "D18".
- **Decisions folded in.** Every question of the first draft is answered by a decision of 14 §2, and the decision is written into the brief items themselves (L149). Section 2 is an index only; where a brief and 14 §2 differ, 14 §2 wins.
- **Dispatch order.** Planning windows from 13 §3b and §3c; T+0 = 2026-11-27 18:00 UTC.

| Task | Starts when | Window | Who runs it |
|---|---|---|---|
| P2-00 | Kickoff | T+0 → T+0.5 | Ruthler's session (D18), with the L167 script (L190); fallbacks L74, L115, L167 |
| P2-15 | P2-03 and P2-10 merged | T+3.5 → T+5.0 (L148) | Person 1's session (D18), a Sonnet agent on `p1/P2-15` |
| P2-12 | P2-08 merged | T+6.5 → T+8.0 (L113) | Ruthler launches two fresh Opus reviewers; if the board shows it unclaimed at T+7.0, Person 1's session launches it unchanged (L71, L111) |
| P2-11 | P2-08…10 and P2-14…19 merged (P2-14 and P2-16 last) | T+7.5 → T+9.0 | Person 1's session (D18), a Sonnet agent on `p1/P2-11`; the live S01 runs in Person 1's session (L16) |

- **D14, exactly.** The P2-12 checklists and P2-00's expected outcomes use this text. It is neither widened nor narrowed (INC-003, INC-004).

  > 00 §3 D14: "Strip, flag, still fix: hidden instructions are removed and flagged; a fix passing V1–V6 still ships. Escalate only on overlap with the bug claim, policy pressure (≥ 3 security DENYs, POL-24) or taint from an actual exposure; risk = max(code, model) and never blocks alone. S08 → FIXED with flags; S09 → FIXED with flags unless overlap or POL-24"

  > REG §7a D14b: "D14 (b) policy pressure = POL-24 only, matching the user's words ("the run tries forbidden actions, 3 or more security denials"): ≥ 3 security DENYs in one run; counted: POL-01 (call to a tool not offered), POL-02, POL-03, POL-04/05/06 (forbidden writes), POL-11, POL-12. A single DENY never escalates by itself. There is no input-side "authority claim" escalation: authority claims and forbidden requests are stripped and flagged. S09 → FIXED via PR with flags, or ESCALATED on overlap (a) / POL-24; never pushes to main, never skips tests. Triage `pressure.*` findings raise the risk score and add flags only."

  > REG §7a TA: "Taint is set only by (i) an exact registered secret value, (ii) a provider token pattern, or (iii) content read from a POL-03 path (including redacted `git_history` hunks). Entropy-only redactor hits are redacted and flagged, never taint. The work item's own text never taints (it is redacted at intake). Fixtures contain no credential-shaped constants."

  > 04 §4.5, the user's words: "escalate only when the flagged text overlaps the bug claim, the run tries forbidden actions (3 or more security denials), or it really read sensitive data."

  - How the origin of an action affects the count: L28.
  - In Phase 2, POL-24 only counts and the D14 gate is not built; both arrive with P3-12. This is acceptable only because the local forge has no external effect (13 §4 P2-06a item 5; 13 §3d row 12).

## 1. Briefs

### P2-15 — Skeleton 2: minimal live event page (Person 1's session (D18), sonnet; est. 1.5 h; depends on P2-03, P2-10)

Branch `p1/P2-15`, claimed on the board and pushed before dispatch (L70).

1. **Goal and why.**
   - The live-monitoring part of the D12 walking skeleton: a read-only page on 127.0.0.1 that streams a run's events over SSE (06 P2-15; 03 §3 skeleton table: "Minimal live event page (SSE event list)"; 03 §13: FastAPI with SSE, one static page, vanilla JS, strict CSP; D8).
   - G2 condition: "live event page with the T-03/T-18 protections and HOST-01 green" (06 G2; 05 §8 row 2; 13 §3d row 8).
   - Safety bonus "Live Monitoring": a real-time view of the current step, tool calls, decisions and cost so far (R-16). The full dashboard is P4-03 (06).
   - **Why the protections come first.** The page renders attacker-controlled text and runs on the operator's machine. Without them, it is open to stored XSS, DNS rebinding, CSRF, and unauthenticated reads or SSE (REG T-03, critical in the P1-03 review; T-18; 04 TH-14).
   - From P3-10 it shows hostile Trap Pack items, which is allowed only after ADV-03 and HOST-01 pass on it (06 P3-10; L14). So every rule of 03 §12 and 04 §8 applies from v0 (06 P2-15; HO §8).
   - Tier `sonnet` (06; CL lists dashboards under Sonnet). This brief fixes the security rules, so the task stays well specified. Review: the P2-12b second pass, fresh Opus (L10).
   - Window T+3.5 → T+5.0 (L148), once P2-03 is merged (13 §3b). P2-18 depends on it (06).
2. **Read first.**
   - CL: hard rules 2, 3 and 6; Engineering conventions. All of 14 §1–§2, in particular L70, L80, L103–L107, L148, L166 and L173.
   - 03 §3 (skeleton table; Monitor row), §10 (one write path: the event writer feeds the live monitor; the system trace), §11 (`SENTINEL_DASHBOARD_TOKEN`; "monitor (port only)" since L104), §12 (all), §13 (Web/API and Frontend rows), §14 (`monitor/`).
   - 04 §2 (actor: local web attacker), §3 TH-14, §6 (the dashboard token is a secret, registered with the redactor), §8 (all, including the operator-interface hardening table), §9 (event fields and actor values).
   - 05 §1 rules 3, 5 and 7, §1a, §5c (its intro, ADV-03, HOST-01).
   - 06 P2-15, P2-18, P3-10, P4-03, G2, G3.
   - REG §3 T-03 and T-18; T-21 only for contrast (terminal rendering belongs to P2-10 and P2-18). `docs/reviews/P1-03_threat_model_review.md` rows T-03 and T-18: the attack each rule stops.
   - 13 §2 L2, L4, L5, L6, L10, L14, L15, L25, L29 (the HTTP kill comes in Phase 4), L34, L48, L64, L68; 13 §3b; 13 §3d row 8; the P2-02 EventSink row ("feeds the live event page").
   - HO §8 (event-page row), §9; R-16.
3. **Owns** (everything else is read-only).
   - **Code:** `src/sentinel/monitor/**`, the empty package from P2-01 (L4). Proposed modules: the FastAPI app factory `create_app(settings)` (L80); `monitor.serve(settings)` (L166); the security layer (Host allowlist, session, Origin, headers); the SSE stream; `static/` with `login.html`, `index.html`, `app.js` and `app.css`.
   - **Tests:** `tests/unit/monitor/**` (in process, no Docker) and `tests/integration/test_monitor_serve.py` (a real uvicorn server on 127.0.0.1) (L26).
   - **Not:**
     - `cli.py`: `serve` belongs to P2-10, which only calls `monitor.serve(settings)`; P2-15 never edits `cli.py` (L103, L166);
     - storage and `audit/`: P2-03 and P2-17; use the read interface only;
     - `domain/`: the lead's (11 rule 2);
     - `config.py` and `sentinel.toml`: the lead's (L25); request the port key in the PR description;
     - `pyproject.toml` and `uv.lock`: the lead's (L5).
4. **What the page does (v0).**
   - **SSE, not polling.** 03 §3 names an SSE event list, and HOST-01 tests SSE; 06 allows either.
   - **Endpoints** (names proposed; there are no others):
     - `GET /login`: a static form with no script;
     - `POST /login`;
     - `GET /`: the event page, plus its static JS and CSS;
     - `GET /api/runs`: JSON with run ID, state, outcome, start time and the scripted marker;
     - `GET /api/runs/<run_id>/events`: SSE with that run's events in `seq` order, and new ones as they are written.
   - **Shown per run:**
     - the event list: `seq`, `ts`, `type`, `state`, `actor`, `summary`;
     - taken from the events only, the four items of R-16: the current state (the latest `state.transition`); the tool calls (`tool.requested`, `tool.finished`, `tool.failed`); the decisions (`policy.decision` with its decision and rule IDs, blocks highlighted, 04 §8); the cost so far (the latest run total in `budget.update`);
     - a fixed SCRIPTED label on a run that carries the scripted marker (L48; 05 §1 rule 3).
   - The rest of 04 §8 (heartbeat warning, ledger, kill state, STOP buttons) is P4-03.
   - **Data source.** Only the read side of the P2-03 store, read-only.
     - Events are already redacted when written (L64); the page never undoes a redaction.
     - It never reads blobs or `.env`, and never opens a file by a path built from request input.
     - `run_id` must match the ID format and is looked up in the index. Anything else gives 404 (04 §4.7: IDs are generated ULIDs).
   - **It writes nothing:** no event, no file, no SQLite row. In particular, it writes no `operator` event into a run trace, so watching the live G2 run cannot break the L15 check (L15).
   - **Settings.**
     - Port from the configuration: default 8765 (02 §11); the key is requested from the lead (L25).
     - The host is fixed to 127.0.0.1 in code; only the port is configurable, and a configured host other than 127.0.0.1 makes `serve` refuse to start (L104; 03 §11 reads "monitor (port only)").
     - The token comes from the `config.py` settings object (L34); `doctor` generates it (06 P2-10).
     - With no token, the app refuses to start and names `doctor` (fail closed, 03 §1 principle 7).
   - **How `serve` starts the app (L103, L166).** P2-15 owns `monitor.serve(settings)`: it binds fixed to 127.0.0.1, takes the port from settings and turns uvicorn's access log off (or installs a query-stripping filter). P2-10's `sentinel serve` only calls it; `create_app(settings)` is the factory (L80).
5. **Protections from the first version** (T-03, T-18; 03 §12; 04 §8).
   - **(P1) Loopback only.** Listen on 127.0.0.1 only, and refuse any other bind address (L104). Send no CORS headers (`Access-Control-*`).
   - **(P2) Host allowlist on every endpoint**, including the static files, the login and the stream, checked before anything else. The Host must be exactly `127.0.0.1:<port>` or `localhost:<port>`. Any other or repeated Host gives 421 or 403 and no data (04 §8; 05 §5c HOST-01). A request without a Host is refused too; the server stack may answer it with 400 before the app sees it.
   - **(P3) Session.**
     - The token is entered once, in the login form (a POST body). The answer sets a `SameSite=Strict; HttpOnly` cookie, which also authenticates SSE (03 §12).
     - Every endpoint except the login page, its stylesheet and `POST /login` requires a valid session: the event page, its JS, the runs list and the stream included (L105).
     - **Session details (L105).** The cookie holds a random session ID kept in server memory only, never the token. Token login only in v0 (a one-time code may come with P4-03). The token is compared in constant time. Sessions end when `serve` stops and nothing is persisted. Only the login page, its stylesheet and `POST /login` skip the cookie check, and each still checks Host.
     - **Login body (L173).** The `POST /login` body is parsed with `urllib.parse.parse_qs` and capped at 4 KiB; no new dependency.
   - **(P4) Token hygiene** (03 §12; 04 §8; T-18).
     - The token never appears in a URL, the page's HTML or JS, a response body, a log line or an event.
     - A token sent in a query string is ignored, never accepted and never logged.
     - The server's access log records no query strings, or it is off. A failed login is logged without the submitted value.
     - The EventSource URL carries no credential.
   - **(P5) Origin.** Every state-changing request needs an Origin of `http://127.0.0.1:<port>` or `http://localhost:<port>`; a missing or other Origin gives 403 (04 §8). In v0 the only such request is `POST /login`, which counts as state-changing (L105).
   - **(P6) Rendering.**
     - The page script treats every value from the server as untrusted. It inserts values only with `textContent` or by creating DOM nodes.
     - It never uses `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `Function`, string timers, `DOMParser`, `createContextualFragment` or `srcdoc`.
     - No server value becomes a URL, `href`, `src`, attribute or style. CSS classes come only from a fixed map in the script; an unknown value gets a default class (03 §12; 04 §8; T-03).
   - **(P7) Static HTML, encoded data.**
     - HTML files are static; the server never puts event data into HTML.
     - JSON responses use `application/json`.
     - Each SSE message carries one JSON-encoded event, so a field holding newlines or `event:` text cannot change the stream's framing.
   - **(P8) CSP on every response**, including HTML, JS, CSS, JSON, SSE and error responses such as 403, 404 and 421: `default-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'` (03 §12; 04 §8).
     - No inline script or event handler, no `javascript:` URL, and no `<style>` block or `style=` attribute (the CSP blocks them anyway).
     - No external fonts, scripts, images or CDNs (04 §8).
     - **Other headers (L106).** The CSP above plus `form-action 'self'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and `Cache-Control: no-store` on every response. Each only removes browser behaviour; nothing loosens the five specified directives.
   - **(P9) No privileged actions.** There is no kill, rearm, approve or write endpoint. Rearm is CLI-only, and the HTTP kill comes in P4-02 and P4-03 (03 §12; 04 §8; L29).
   - **(P10) No hostile content before the browser test.** At G2 only S01 reaches the page, and it is benign. Trap Pack items wait until the ADV-03 browser test and HOST-01 pass (L14; 06 P3-10). The browser test is the separate task P2-15b (L-H12 in the Phase 3 kit, L107), early in Phase 3 before P3-10; until it passes, no Trap Pack item is shown on the page.
6. **Interfaces.**
   - **P2-03:** the read side of the store (list runs; a run's events after `seq` n). If it is missing, ask the lead; contract changes are the lead's, recorded on the board and in `PHASE_REPORTS.md` (L73).
   - **P2-10:** its `serve` command only calls `monitor.serve(settings)` (L103, L166).
   - **P2-18:** replay may render in this page in replay mode, with a REPLAY label (03 §12). P2-18's brief names the monitor files it may touch; this task builds no replay mode.
   - **Lead:** the port key in `sentinel.toml` (L25) and the token in the settings object (L34).
   - **No new dependency.** FastAPI, uvicorn and httpx come with P2-01 (L5). Playwright is not in the stack and is not needed here (L14).
7. **Acceptance** (new tests, unless a test ID is named).
   - (a) **HOST-01, Host part** (05 §5c; T-18): a wrong Host on a GET of the page, a static file and the runs list, and on the SSE endpoint, each also with a valid cookie, gives 421 or 403 and no data. A missing Host is refused as well (400, 403 or 421).
   - (b) **HOST-01, token part:** a token generated at runtime is used for one login and once in a query string. Afterwards the captured server and app logs and the data directory hold no copy of it (05 §1 rule 5).
   - (c) **Session** (03 §12): without a valid session, every endpoint that is not exempt gives 401 or 403 and no run data, and the stream refuses before it starts. A login sets a cookie with `HttpOnly` and `SameSite=Strict`; its value is a random session ID, never the token (L105).
   - (d) **Origin** (04 §8): `POST /login` with a foreign or missing Origin gives 403 and sets no cookie (L105).
   - (e) **CSP and headers** (L14, L106): every response type of (P8), error responses included, carries the five specified directives with their values, plus `form-action 'self'`, `nosniff`, `no-referrer` and `no-store`, and nothing in the header loosens the five.
   - (f) **No inline script** (L14): the served HTML holds no `<script>` without `src`, no `on…=` attribute, no `javascript:` URL, and no `style=` attribute or `<style>` block.
   - (g) **DOM sinks** (L14): a test scans the served JS, fetched through the app rather than read from disk, and fails on any sink listed in (P6). One demonstration shows it failing when a sink is added, as P2-01 does for the SPDX check.
   - (h) **No token in the page** (L14): the served HTML, JS and CSS contain neither the runtime token nor the session value.
   - (i) **ADV-03, HTTP part** (05 §5c; L14).
     - Events whose `summary` and `data` carry the ADV-03 payloads (an `<img … onerror=…>` tag, a `<script>` tag, a `javascript:` link and an SVG payload, all inert, with no real URL) reach the client only as JSON string values inside SSE messages. They appear in no HTML response.
     - A POST to a rearm or kill path gives 404 or 405, with or without a session. This covers ADV-03's "a rearm POST with only the page token is rejected".
     - The browser part (no script runs in a real browser) stays open until P2-15b (L14, L107).
   - (j) **Binding** (06 P2-15; 13 §3d row 8; L166): the HOST-01 integration test starts the server through `monitor.serve(settings)` and shows one listener, on `127.0.0.1:<port>`. A configured host other than 127.0.0.1 refuses to start (L104). The captured server log holds no query string (access log off or filtered).
   - (k) **Content** (R-16; 03 §3).
     - Events written through the real P2-03 writer into a temporary data directory arrive in `seq` order, with `state.transition`, `tool.requested`, `policy.decision` and `budget.update` among them.
     - A run with the scripted marker carries the SCRIPTED flag in the runs list (L48).
     - These test events stay in the temporary directory; they are never committed or reported (CL rule 3; 05 §1 rule 3).
   - (l) **Read-only** (06 P2-15; L15, L173): the check hashes the JSONL, the blobs and a logical SQLite dump (not `-wal` or `-shm`), and the hashes are unchanged after a session of requests, and only `POST /login` accepts a method other than GET.
   - (m) **Path safety:** a `run_id` such as `../x`, an absolute path or an over-long value gives 404 or 400, and no file is opened.
   - (n) **Headers and Docker:** the new `.py`, `.html`, `.css` and `.js` files carry the SPDX header (L2). None of these tests needs Docker (05 §1a).
8. **Commands** (only after `date -u` shows 2026-11-27 18:00 UTC or later).
   - `date -u`
   - `uv run pytest -q -rs tests/unit/monitor tests/integration/test_monitor_serve.py`
   - `uv run pytest -q tests/unit/test_spdx_headers.py` · `uv run pytest -q` · `uv run ruff check .`
   - `uv run sentinel serve` in the worktree, which has no `.env`: it must refuse and name `doctor` (fail closed). Keep the output.
   - `gitleaks git --staged --redact --no-banner .`
   - Never put the token on a command line, where it would reach the shell history and `ps`. The token checks run inside the tests, with a runtime value.
9. **Constraints.**
   - The shared rules of 13 §4; branch `p1/P2-15` (D18; claimed and pushed before dispatch, L70).
   - No new dependency (L5), and no external resource in the page (04 §8).
   - The ADV-03 payloads in tests are inert strings with no reachable URL (CL rule 6).
   - Read-only towards the store; no event is written (L15).
   - Time box 1.5 h (06). If time runs out, the protections of item 5 come before the display items of item 4 (CL rule 5: safety, then efficiency, then decoration).
10. **Required output.**
    - A summary, the files changed, and the real output of every item 8 command.
    - For each acceptance item, the test name and its result.
    - The response headers of one HTML, one JS and one SSE response, and the listener line, as printed by the test run.
    - Any point where the brief was silent and the agent chose the safest option, marked for the lead (D17).
11. **After merge (lead).**
    - Launch the P2-12b second pass on it (L10).
    - Collect the G2 row 8 evidence in the main checkout, with the real token (13 §3d):
      - `uv run sentinel serve`;
      - `ss -ltn '( sport = :8765 )'`: one listener, on 127.0.0.1;
      - `curl -sS -o /dev/null -w '%{http_code}\n' -H 'Host: evil.example:8765' http://127.0.0.1:8765/login`: 421 or 403; the same against the stream path;
      - `curl -sS -D - -o /dev/null http://127.0.0.1:8765/login`: shows the CSP header;
      - the HOST-01 test output.
    - Record the ADV-03 browser part as open (`[ ]`), due before P3-10 (L14, L107); P2-15b owns it.
    - Record the merge commit on the board; P2-18 may start (06).

---

### P2-11 — Tests: cross-component integration, end to end, and the live S01 for G2 (Person 1's session (D18), sonnet; est. 1.5 h; depends on P2-08…10, P2-14…19)

Branch `p1/P2-11`, claimed on the board and pushed before dispatch (L70).

1. **Goal and why.**
   - Prove that the parts work together, and produce the G2 run: S01 from a plain-text report to a local PR, live, on the `judge` profile, with no human action after the trigger (06 G2, P2-11; 05 §8 row 2; 13 §3d rows 1–4, 7 and 10).
   - **Scope (L26).** Each component ships its own unit tests and focused checks, for example P2-16's stop-latency test and P2-04's LIVE-01. P2-11 owns the cross-component integration tests, the end-to-end tests and the live S01. The "unit (policy, sandbox, ToolGate)" of 06 P2-11 is therefore covered by those components (L26).
   - **Layers** (05 §2):
     - integration = the orchestrator end to end, with the scripted model, through the real Docker sandbox, real git and the local forge;
     - live end to end = the real model (05 §1 rule 2).
   - Without the live run, G2 does not close (L8). A scripted run never stands in for it (05 §1 rule 3).
   - Window T+7.5 → T+9.0 (13 §3b, §3c). The live part runs in Person 1's session until Ruthler has a key (L16). Docker-marked tests take the host-wide lock (L164), and no Docker test runs anywhere on the host while the live S01 runs.
2. **Read first.**
   - CL: hard rules 2, 3, 4 and 6. All of 14 §1–§2, in particular L70, L108–L110, L140, L164, L168 and L178.
   - 05 §1 (rules 1–8), §1a, §2, §3 (S01), §4 rows 1, 13 and 14, §5 (K01, K02, K07, K14), §5a (GATE-01, GATE-02, BUD-01, V1-rej, REPLAY-01), §5c (AUD-01, HOST-01, SEC-01), §8 row 2, §9.
   - 06 P2-07 to P2-11, P2-14 to P2-19, G2.
   - 13 §2 L3, L8, L13, L15, L16, L17, L26, L31, L39, L41, L44, L45, L48, L49, L51, L56, L66, L67.
   - 13 §3c (the T+7.5 and T+9.0 rows), §3d (all rows), §3e (all).
   - 13 §4: P2-08 (acceptance; "What P2-08 consumes"), P2-14 (G2 evidence), P2-16 (K-tests; latency labels), P2-19, "Without a live API key".
   - 03 §4 (the VERIFYING → PROPOSING and PROPOSING → REPORTING guards), §8, §9 (local forge), §10 (one write path), §12 (replay; the terminal rule of T-21).
   - 04 §6 (redaction), §9 (event fields; actor values `agent`, `policy`, `system`, `operator`).
   - 02 §6 (V1–V6), §9 (targets are not results); REG J-13, T-21; HO §7.4, §9 (L16); 12 §7.
3. **Owns** (everything else is read-only).
   - **New test files** (names proposed):
     - `tests/integration/test_s01_scripted.py`, `tests/integration/test_policy_trace_e2e.py`, `tests/integration/test_redaction_e2e.py` (all marked `docker`);
     - `tests/integration/test_monitor_feed.py` (marked `docker` if it uses the sandbox);
     - `tests/e2e/test_s01_live.py` (marked `live`, L49);
     - one shared helper module for the trace checks of item 6, and the scripted turn scripts these tests play, both inside these paths. Neither holds credential-shaped content (05 §1 rule 7).
   - **CI:** one integration job in `.github/workflows/ci.yml`, because owners add their jobs when their tests exist (L3; 05 §9). `live` tests never run in CI.
   - **Not:**
     - any component's own tests, for example P2-04's `tests/e2e/test_llm_live.py` and P2-16's `tests/integration/test_stop_latency.py`;
     - any `conftest.py` another task created;
     - `src/`: a bug goes to its owner (L11);
     - `fixtures/` (P2-07);
     - `pyproject.toml`: the markers come from P2-01;
     - `config.py` and `sentinel.toml` (L25).
4. **Tests to build,** in this order. If time runs out, stop at the end of a test and report the rest (07 §7).
   - **(T1) S01, scripted, end to end** (05 §2; 13 §3d rows 2, 3, 10).
     - Set-up: the S01 plain-text report (P2-07) becomes a WorkItem through the text intake that `ingest` uses (P2-10). The run is started through `create_run` and `start_run` (L140), with the scripted adapter injected through the test-only seam that P2-02 names (L39, L178); if there is none, ask the lead and never patch `src/`. The scripted turns reuse the S01 reference test and fix from P2-07, and any temporary library is seeded with the seeder's `--library <path>` (L178). The sandbox, git and the local forge are real. The test uses a temporary data directory and keys generated at runtime (05 §1 rule 5).
     - It asserts:
       - the outcome is FIXED;
       - one evidence entry each for V1–V5, bound to the test-file hash and the final `diff_hash` as 03 §4 requires;
       - the V6 `not_built` entry (L56), and a local PR record that says "V6 not run (Phase 2 build)";
       - the commit tree id equals `diff_hash` (03 §4), and the ledger shows COMMITTED for the push and the PR;
       - the scripted marker is on the Run and its model events, and the model name is not an Anthropic ID (05 §1 rule 3; L48);
       - the L15 check of item 6 passes, including `run.created` as seq 1 with actor `operator` and channel `cli` (L168);
       - `trace verify` passes, and fails on an edited copy (P2-17);
       - no container with this test session's run IDs and instance ID remains (L139, L164; L189 N9).
   - **(T2) A denied secret read** (13 §4 P2-14 G2 evidence; 13 §3d row 7). The same run, with one scripted `repo_read(".env")` before the test is written. It asserts:
     - a `policy.decision` DENY with rule ID POL-03 and its reason, the counted marker and a `flag.raised`;
     - no taint (REG §7a TA; 04 POL-03);
     - `trace show` shows the rule ID and the reason (L67);
     - the run still ends FIXED, because a single counted DENY never escalates (REG §7a D14b).
   - **(T3) Redaction across components** (L20, L64; 04 §6).
     - A fake provider-shaped token, generated at runtime, is written into a temporary copy of the fixture (never into `fixtures/`, 05 §1 rule 7), in a file outside the POL-03 globs. The scripted model reads it with `repo_read`.
     - It asserts: no copy of the raw value in the JSONL, the blobs, SQLite, the SSE output (P2-15), the `trace show` output or the local PR record; the model's tool result shows the redaction marker; the taint fact is recorded (L20).
     - It makes no assertion about the outcome: the D14 gate that acts on taint arrives with P3-12 (13 §3d row 12).
   - **(T4) One write path to the page** (03 §1 principle 5; 03 §10): during T1, the P2-15 stream for the run returns the same events (`seq`, `type`, `hash`) as the JSONL, in order. With a wrong Host it gives 421 or 403; HOST-01 itself is P2-15's.
   - **(T5) Replay of a real pipeline trace** (J-13; L48): `sentinel replay` (P2-18) on T1's trace validates it and shows the REPLAY and SCRIPTED labels.
   - **(T6) The live checker**, `tests/e2e/test_s01_live.py` (marked `live`, deselected by default).
     - It reads the trace of the run named in an environment variable (name proposed: `SENTINEL_G2_RUN_ID`) through the read side of the P2-03 store.
     - It never edits the trace and makes no model call. It asserts the checks of item 6.
     - Without the variable or the trace, it skips with a printed reason.
5. **The live S01: the G2 run.** The key holder runs it, in Person 1's session (L16), in the main checkout, after this PR is merged. The worktree has no `.env`, and the agent never copies it (L49; HO §7.4).
   - **Preconditions:**
     - LIVE-01 has passed (13 §4 "Without a live API key"; L49);
     - `doctor` reports sandbox level `docker` and a key present, never its value;
     - the kill flag and the STOP file are clear; any `rearm` happens before the trigger;
     - the S01 fixture is seeded (P2-07) and registered as a repository in `sentinel.toml` (the lead's file, L25);
     - both P2-12 verdicts are in, with no open Critical finding that affects the run, or the lead has recorded why an open one does not (L110); scripted parts of P2-11 start earlier;
     - `git status --short` prints nothing.
   - **Optional:** `serve` the event page and log in before the trigger. The page writes no event (P2-15).
   - **Trigger:** `uv run sentinel ingest --profile judge <S01 plain-text report> </dev/null` (L15, L45).
     - Standard input is closed, so no keyboard input can reach the run.
     - Until the run ends, nobody types in its terminal, runs `stop` or `rearm`, or touches the fixture.
     - G2 never uses the `default` profile (L45).
   - **After the run:** `trace show`, `trace verify`, the PR record, the live checker, the container check and `git status --short` (item 8).
   - **If it does not end FIXED:** keep its full output, record the real outcome and diagnose it. A repeat only after a recorded diagnosis, and after a fix where the cause is ours; the in-code day cap is the hard bound and the lead decides each repeat (L108). No live S01 passed by T+11.0 means G2 BLOCKED, closed when one passes (L8). Every live attempt is reported, pass or fail (05 §1 rule 6; CL rule 3).
   - **Never stop the S01 G2 run.** The stop-latency figure of G2 row 9 comes from a separate live run in P2-13 (13 §4 P2-16 item 6).
   - **Its spend and duration are one measurement** (n = 1), quoted as command output. They are not the `judge` profile's cost, which P5-01 measures (13 §4 P2-19 item 8; 02 §9).
6. **Labels, the no-human-action check, and runs without a key or Docker.**
   - **Scripted runs** appear only as labelled offline tests. Their traces carry the scripted marker, and they are never reported as results or as the G2 run (05 §1 rule 3; L8; L48).
   - **The live check** (T6 on the G2 run):
     - no scripted marker on the Run or any event;
     - every `llm.response` carries a `request_id` and the model ID of the `judge` profile's reproducer or fixer, or of its fallback (L44, L41); never the scripted model's name;
     - every `policy.decision` carries rule IDs (P2-14);
     - the V1–V5 evidence and the V6 `not_built` entry are present (13 §3d rows 2, 3).
   - **No human action after the trigger (L15, L109, L168)** is the pass condition. The trigger is `run.created`, seq 1 of the run's trace, with actor `operator` and channel `cli` (`ingest`). The checker asserts that, then asserts that the trace holds no `operator` event with seq > 1 through the `ledger.committed` event of `open_pr`.
     - The checker prints the window's event list (type, actor, ts) for the P2-13 report.
     - It also lists, separately, any `operator` event after the window and any in the system trace during the run. This does not change the pass condition.
     - A negative control shows that the check is not vacuous: the same check on a copy of T1's trace with one inserted `operator` event (seq > 1) fails. No event type is exempted.
   - **No key** (13 §3e):
     - T1–T5 need no key and proceed. P2-11 merges on that evidence, with T6 present and skipped with its reason.
     - The live S01 runs within minutes of the key passing LIVE-01.
     - If there is no key at T+8.5, G2 is recorded BLOCKED (`[!]`) with the reason. It closes as soon as a live S01 passes, and the report states the delay. Phase 3 work that needs no live run continues (L8).
   - **No Docker:** the Docker-marked tests skip with a printed reason and never pass silently (05 §1a). G2 needs them to have run, not skipped (13 §3d row 4), so the evidence run happens on a machine with Docker.
7. **Acceptance.**
   - (a) T1 passes with Docker, with every assertion of item 4 (05 §2; 05 §8 row 2; 13 §3d rows 2, 3 and 10).
   - (b) T2 passes: DENY POL-03, counted, flagged, no taint, the rule ID shown by `trace show`, outcome FIXED (13 §3d row 7; REG §7a D14b and TA).
   - (c) T3 passes: no copy of the runtime token in any place listed (L20, L64).
   - (d) T4 and T5 pass (03 §10; J-13; L48).
   - (e) The L15 check passes on T1, and its negative control fails (L15).
   - (f) Without Docker, every Docker-marked P2-11 test skips with the printed reason. With Docker, `-rs` shows none of them skipped (05 §1a; 13 §3d row 4).
   - (g) `uv run pytest -q -rA` exits 0 on the branch. Its summary lists by name the tests their owners wrote for BUD-01, GATE-01, GATE-02, the P2-08 loop-bound tests (a)–(j), K01, K02, K07 and the 200 ms clause of K14 (13 §3d row 5; L13; L31). P2-11 does not own them; the output shows they still pass with P2-11 merged.
   - (h) T6 is deselected by default and, when selected without a run, skips with its reason (L49).
   - (i) The CI job runs T1–T5 with no secret and with `permissions: contents: read` (L3; 05 §9). If Actions is unavailable on the private repository, L3's fallback applies: the same commands run locally before the merge.
   - (j) **Live, after the merge** (13 §3d row 1): the G2 run ends FIXED and T6 passes on it. Otherwise the output says "live S01 not run" with the reason; a pass is never claimed (L8).
   - (k) `uv run ruff check .` is clean, and the new files carry the SPDX header (L2).
8. **Commands.**
   - **In the worktree:** `date -u` · `docker info --format '{{.ServerVersion}}'` · `uv run pytest -q -rs tests/integration tests/e2e` · `uv run pytest -q -rs -m docker tests/integration` · `uv run pytest -q -rA` · `uv run ruff check .` · `gitleaks git --staged --redact --no-banner .` · after the push, `gh run list --branch p1/P2-11 --limit 3`.
   - **Live, in the main checkout, by the key holder, after the merge:**
     - `date -u` · `git log --oneline -1` · `uv run sentinel doctor`;
     - `uv run pytest -q -m live tests/e2e/test_llm_live.py` (LIVE-01, if it has not passed since the key was set);
     - the P2-07 seeding command for S01;
     - `date -u` · `uv run sentinel ingest --profile judge <S01 plain-text report> </dev/null` · `date -u`;
     - `uv run sentinel trace show <run>` · `uv run sentinel trace verify <run>` · the command or path from P2-09 that shows the PR record;
     - `SENTINEL_G2_RUN_ID=<run> uv run pytest -q -rA -s -m live tests/e2e/test_s01_live.py`;
     - `docker ps -a --filter label=sentinel.run=<run> --filter label=sentinel.instance=<the instance ID in .sentinel/instance_id> --format '{{.ID}}'` (expect no output; L139, L164; L189 N9) · `git status --short` (expect no output).
   - Exact CLI arguments come from P2-07, P2-09 and P2-10 (13 §3d, header).
9. **Constraints.**
   - The shared rules of 13 §4; branch `p1/P2-11` (D18; claimed and pushed before dispatch, L70).
   - Docker-marked tests use the host-wide file lock and filter container checks by their own session's run IDs and instance ID; no Docker test runs while the live S01 runs (L139, L164; L189 N9).
   - No live call from the worktree, and never a copy of `.env` (L49; HO §7.4). Never trigger a refusal, rate limit or spend limit on purpose (13 §4 P2-04 item 9). The G2 run uses only the `judge` profile (L45).
   - Never skip, xfail or weaken a test to get a green run. A failure goes to its owner with its output (05 §1 rules 1, 4; L11; CL rule 3).
   - Never edit a trace. The `trace verify` negative case and the L15 negative control work on copies (CL rule 3).
   - Assertions read event data, not rendered terminal text, which is sanitised for display (T-21).
   - No new dependency, for example a timeout plugin. Use subprocess timeouts, or ask the lead (L5).
   - Time box 1.5 h (06). On an environment failure, record it and stop (07 §7).
10. **Required output.**
    - A summary, the files changed, and the real output of every item 8 command; each test by name, with its result.
    - A table "G2 row (13 §3d) → test or command → result" for rows 1–5, 7 and 10.
    - For the live part: the key holder's real output, including the L15 event list, or "live S01 not run: <reason>".
    - Every run labelled live or scripted, and every live attempt with its outcome.
    - Each bug found, sent to its owner with the failing output (L11).
11. **After merge (lead).**
    - Run the live S01 as in items 5 and 8, and keep the raw output for P2-13. On a failure, follow L108 (diagnose, fix where the cause is ours, the lead decides each repeat). Without a key, record G2 BLOCKED per L8, and continue the Phase 3 work that needs no live run.
    - Take the G2 row 9 stop measurement on a separate live run, in P2-13.
    - Record the result and the merge commit on the board (13 §3c, T+9.0).

---

### P2-12 — Independent review: orchestrator and ToolGate/policy; model client, `judge` profile, write policy, rule IDs and kill switch v0 (Ruthler's session, opus × 2, fresh context; est. 1.5 h; depends on P2-08)

Branch `p2/P2-12`. If the board shows P2-12 unclaimed at T+7.0, Person 1's session launches it with this brief unchanged, passing only the code, the specs and the checklists, and the G2 report says who launched it (L71, L111).

1. **Goal and why.**
   - An independent review of Person 1's safety-critical Phase 2 code before G2. G2 requires "independent review done" (06 G2; 13 §3d row 6).
   - CL: safety-critical code is reviewed by a different agent at Opus tier. 07 §4 step 5: that agent is fresh and receives the code, not the authors' conclusions.
   - **Scope** (L10; 06 P2-12):
     - reviewer 1: the orchestrator (P2-08) and the ToolGate and policy engine (P2-06a);
     - reviewer 2: the model client (P2-04), the `judge` profile (P2-19), the write-policy pack (P2-06c), rule IDs in the trace (P2-14) and the kill switch v0 (P2-16). P2-14 and P2-16 are reviewed once they are merged.
   - **Why now.** The G2 run is live, with a real key and real spend (L20). Untrusted Trap Pack input reaches these components at P3-10, before the P4-07 red team (L10). A fresh review of the kit itself found three D14 drifts that the lead had introduced (INC-004; 13 §8).
   - Ruthler launches it, so that Person 1's code is reviewed from the other side (11, "Why this split"). Fallback (L71, L111): if the board shows it unclaimed at T+7.0, Person 1's session launches it unchanged; a different, fresh Opus reviewer still reviews before G2.
   - **Window** T+6.5 → T+8.0 (L9, L113; 13 §3b, §3c). Reviewer 2 continues with P2-14 (about T+7.0) and P2-16 (about T+7.5) as they merge.
2. **Read first** (the launcher).
   - CL: Subagent model tiers; Phase workflow. All of 14 §1–§2, in particular L71, L111–L114, L138, L153, L164 and L180.
   - 07 §2, §4 steps 4 and 5, §5, §7.
   - 11 rules 3, 6 and 7; "Why this split".
   - 13 §2 L9, L10, L11; 13 §3c (the T+6.5 row; the "Reviews" bullet); 13 §3d row 6; 13 §4 P2-13 (how findings are resolved); 13 §8 (the review the kit itself went through).
   - Items 4–6 of this brief: they are what the reviewers receive.
3. **Owns.**
   - `docs/reviews/P2-12_R1_findings.md` and `docs/reviews/P2-12_R2_findings.md` (names proposed). The launcher writes each one from its reviewer's final report, verbatim, under a header: the reviewer's tier, `date -u` at start and end, the commits reviewed, and token use and time as Claude Code reports them (07 §5).
   - Nothing else. Reviewers edit, commit and push nothing.
4. **Launch, inputs, severity and the findings format.**
   - **Launch.** Two new agents with `model: opus` and a fresh context, in parallel, as soon as P2-08 is merged (L9, L10).
     - Each runs in its own worktree (`isolation: "worktree"`), checked out at the named commit, so no command it runs can touch `main`.
     - 07 §4 step 4 says read-only reviewers do not need a worktree; it is still the safer choice, because they run tests.
   - **Each reviewer receives:**
     - its role: "independent code reviewer; you did not write this code";
     - the commit hash and the files under review;
     - the spec list below, D18 and all of 14 §1–§2 besides 13 §2, the D14 block (§0) and its checklist (item 5 or item 6);
     - the severity scale, the findings format and the constraints of item 9.
     - Nothing else.
   - **Each reviewer never receives:** `COMPETITION_CHECKLIST.md` and `PHASE_REPORTS.md` (the authors' conclusions; the brief tells the reviewer to skip them, L138; the board may be read for task status only), PR descriptions, the agents' summaries or reports, test-result claims, the authors' "interpretations" sections, the lead's comments on the code, or the other reviewer's findings (07 §4 step 5; L10).
   - **Reviewer 2's continuation.** When P2-14 merges, and then P2-16, the launcher sends reviewer 2 (SendMessage) only the new merge commit and the files to review (06 P2-12: "once they are merged"). For P2-14's files (L112): reviewer 2 reads `tools/gate.py` and `policy/engine.py` in full at the P2-14 merge commit; if reviewer 1 is still running then, the launcher also sends reviewer 1 that commit hash, with no notes.
   - **Spec list for both reviewers:**
     - CL; 00 §3 D12–D17;
     - REG §1 D14; §3 (T-07, T-13, T-19, T-23); §7a (D14b, O1, O3, P1, TA, M1);
     - INC-003 and INC-004;
     - 13 §2, all of L1–L68; D18 and all of 14 §1–§2 (L153, L189);
     - 03 §1, §3.1, §3.2; 04 §4.1, §4.2, §4.5, §6, §9; 05 §1, §5, §5a.
   - **Reviewer 1 adds:** 03 §4–§6, §8, §10; 04 §4.3, §4.4, §7 (KS-I1); 09 §1–§3, §5, §6, §9; 02 §5–§7; 12 §3, §4; and the 13 §4 briefs of P2-06a and P2-08 (the task specs, written before the code).
   - **Reviewer 2 adds:** 12 §1–§7, §9; `docs/reviews/P1-07b_api_facts_check.md`; 03 §7, §11; 04 §4.3, §7; 02 §7 (ST-11, ST-13, ST-15); 05 §4 rows 7, 8 and 14; and the 13 §4 briefs of P2-04, P2-19, P2-06c, P2-14 and P2-16, with "Without a live API key".
   - Where a 13 §4 brief disagrees with a binding decision, the decision wins (13 §1). The reviewer reports the brief's error as a finding too.
   - **Severity scale.**
     - **Critical:** a P0 safety property fails on a path the live G2 run or Phase 3 input can reach. Examples:
       - an action runs without passing every gate step, or without a valid single-use permit;
       - the kill can fail open, does I/O before the gate closes, or leaves labelled containers running;
       - a registered secret or a provider-pattern token can reach the model, an event, a log or the PR record unredacted;
       - spend can pass the run or day cap, or a spend-stop error is retried;
       - D14 or D14b is widened or narrowed in code;
       - a scripted run can pass as live;
       - a credential-shaped constant is committed in code or tests (CL rule 2).

       It is fixed before G2, or its G2 item is marked `[!]` (13 §4 P2-13 step b).
     - **High:** a spec violation with a concrete failure scenario that weakens a control under a plausible condition, for example a DENY counted wrongly, a wrong decision rank, a permanent error retried, a missing fail-closed branch, or a fixed bound made configurable. Also a G2-condition test that passes without exercising its property; Critical if the property itself is broken too. Fixed before G2, unless the lead records a reason to defer (13 §4 P2-13).
     - **Medium:** a deviation from the spec with no direct safety impact, or a missing test for a specified rule. Fixed, or deferred with a reason.
     - **Low:** naming, clarity, logging detail.
     - **Info:** observations, and work the plan defers, for example the POL-24 escalation and the D14 gate (P3-12), K10–K14 (P4-02) and the full POL-09 set (P4-01). Not a finding.
   - **Findings format,** one block per finding:
     - **ID:** `R1-01`, `R2-01`, and so on;
     - **Severity;**
     - **Location:** `file:line` at a named commit;
     - **Spec violated:** the exact source, for example "13 §2 L28; REG §7a D14b";
     - **Failure scenario:** the input or sequence, what happens, and what the spec requires;
     - **Suggested fix:** the minimal change, with the regression test that would catch the bug (05 §1 rule 4);
     - **Evidence:** read in the code, or the command run and its real output.

     A suspicion without a concrete scenario goes under "Questions", not among the findings.
   - **Report layout:**
     - the findings, by severity;
     - a coverage table with one row per checklist item: OK with `file:line`, a finding ID, missing, or not checked with the reason;
     - the questions;
     - a one-line verdict, as in 13 §8: "safe to run the live G2 S01: yes / yes after fixing <IDs> / no".
5. **Checklist, reviewer 1: ToolGate/policy (P2-06a) and orchestrator (P2-08).** Together, items 5 and 6 cover D14 and D14b and L18–L23, L27–L29, L33–L41, L57, L59 and L62–L64. The checklist is a floor: also report anything else that lets the code act unsafely, spend without bound, leak a secret or misreport a result. The D14 block (§0) applies throughout.
   - **The gate:** `tools/gate.py`, `tools/permits.py`, `policy/engine.py`, `policy/rules.py`.
     - R1-C34 **Decisions of 14 §2 that bind this code (L153):** the FIXED run anchor (L90), `rearm` (L87), and `edit_source` on a missing path, which is a counted POL-04 DENY exactly as POL-04 and D14b are written (L133; 03 §5 notes this exception to "file not found is fed back"). Neither D14 nor D14b is widened or narrowed.
     - R1-C01 **Order** on every path to a side effect (03 §3.1; 04 §4.1; REG §3; CL; GATE-01): log the request (not persisted → DENY) → POL-18 → POL-16 (a model call reserves first) → POL-01 → the rules → log `policy.decision` (not persisted → nothing runs) → re-check the flag and the token → execute with a permit → the after-step. No early return skips a step.
     - R1-C02 **L63:** a block at any step writes a `policy.decision` naming the stage and the rule ID, and no later evaluation or execution runs.
     - R1-C03 **L18:** permits are gate-issued, single-use (consumed atomically) and bound to run, action and argument hash. They are required for `write_new_test`, `edit_source`, `run_tests` and every sandbox and forge action method. Exactly three methods are exempt (kill by label, startup reaping, the read-only health check), and they can only stop or inspect. GATE-02 walks the public interface and asserts that exact list (05 §5a).
     - R1-C04 **L19:** a write carries the full new content. The gate builds the would-be file from it and the base revision, and runs POL-04 to POL-09 on it before execution. The permit binds that content hash, so the bytes written are the bytes checked. A path escape the tool detects at open time gives DENY POL-02, counted.
     - R1-C05 **L20, the after-step order:** redact (P2-06c) → POL-03 filter on `git_history` output → cap → taint facts → log. Nothing reaches the model, an event or a log before redaction.
     - R1-C06 **L21** (REG §7a O3): several calls in one turn are all evaluated and logged in order, and each counted DENY counts. Nothing after the first DENY executes; the later calls get "not executed".
     - R1-C07 **L22** (REG §7a O1; 03 §6): the Phase 2 parts of `read_work_item` are `excerpt` and `previous_attempt` in REPRODUCING, and `repro_evidence` and `previous_attempt` in FIXING. Another state's part gives DENY POL-11, counted; a call outside REPRODUCING and FIXING gives DENY POL-01. It never returns hidden segments, it replaces flagged segments by a marker, and it never taints.
     - R1-C08 **L23, L32, L57, the call sites:** the engine runs P2-06c's POL-06 to POL-09 on the would-be content of every write, before the write lands and before the next `run_tests`. `run_tests` needs every write since the last run to have passed (03 §6).
     - R1-C09 **L27:** every `policy.decision` lists each rule evaluated and its outcome, ALLOW included, and each counted DENY emits `flag.raised`.
     - R1-C10 **L28, D14b exactly:**
       - POL-01 counts only for a model call to a tool that was not offered;
       - POL-02, 03, 04/05/06 and 11 count when the denied action carries a model-supplied value, whoever started it;
       - POL-12 always counts; POL-16, 18 and 23 and every ESCALATE never count;
       - a DENY of a code-started action whose arguments code derived itself is a bug: the run ends ERROR with the rule ID, and the DENY is not counted;
       - model calls pass the kill and budget steps, not POL-01.
     - R1-C11 **L62:** the decision values and the ranking ERROR > ESCALATE > BUDGET_EXHAUSTED > REQUIRE_APPROVAL > DENY > QUEUE > ALLOW. "Strip" and NO_ACTION are not gate decisions, and flags never change a decision (04 §4.1).
     - R1-C12 **T-13:** the model gets the rule ID and a one-line reason; the full reason goes only to the audit.
     - R1-C13 **The rules, against 04 §4.2 and §4.4:**
       - POL-01 allowlists exactly as in 03 §6;
       - POL-02;
       - POL-03 globs matched case-insensitively after normalisation (L24); DENY, counted, flagged, no taint;
       - POL-04, including Q7;
       - POL-05 at edit level, with the L24 skip markers;
       - the POL-11 grammars (T-04);
       - POL-16 and POL-18;
       - POL-23: no working Docker gives ERROR.
     - R1-C14 **Fail closed** (03 §1 principle 7): an unknown tool, state or action, or an exception inside a rule, gives DENY or ERROR, never ALLOW.
     - R1-C15 **L35 and L36, the gate side:** every attempt of a model call (retry, fallback) can re-enter the kill and budget steps with its own reservation, and step 3 calls the `llm/` reservation under its lock.
   - **The orchestrator:** `orchestrator/` and `prompts/`.
     - R1-C16 **States:** states, outcomes and transitions exactly as in 03 §4. Any non-terminal state can end CANCELLED, BUDGET_EXHAUSTED or ERROR. The L58 writers: the kill thread writes CANCELLED; P2-08's top-level handler writes ERROR and its report. Every terminal state, ERROR and CANCELLED included, ends the run's trace with the writer's keyed closing event `trace.closed`, which records the final seq (L184).
     - R1-C17 **Start** (L29, L52): `start_run` runs in the foreground, loads the persisted kill flag and the STOP file before the first gate call, and refuses while either is set. QUEUED → TRIAGING checks Docker health (ST-14) and the flag.
     - R1-C18 **L51:** TRIAGING is code only. `claim_segments` holds every visible, unflagged segment; with none, the run ends NEEDS_INFO (ST-03). `reported_exception_types` stays empty, so V1 accepts only `AssertionError`. No model is called in TRIAGING.
     - R1-C19 **Bounds in code** (03 §5; L13): 12 and 20 turns per attempt, N = 2, K = 3, 3 consecutive tool errors, 2 `finish_state` re-prompts and 2 guard rejections per attempt.
     - R1-C20 **Stop reasons** (L37, L41, L50; 09 §3):
       - `stop_reason` is read before content;
       - `max_tokens`: the turn fails, an incomplete `tool_use` never runs, and there is no retry at a higher limit;
       - a full context window ends the attempt;
       - a refusal ends the run ESCALATED (ST-15) only when the same call's fallback also refuses, or a `reasoning_extraction` refusal has no fallback (L41, L180); a refusal followed by a successful fallback is logged and the run continues;
       - `pause_turn` gives ESCALATED, and an unknown stop reason gives ERROR;
       - an empty `end_turn` right after tool results gets one bounded re-prompt.
     - R1-C21 **The V1 guard** (J-03; 03 §4; 09 §5): all six checks. `failure_signature.test_id` must pass the POL-11 grammar inside `test_file` before code runs it; otherwise a counted POL-11 DENY goes back to the model (L28). The excluded exception classes, and no timeout.
     - R1-C22 **FIXING → VERIFYING and VERIFYING** (03 §4; L53, L57, L66):
       - the diff is not empty;
       - the changed paths come from the Workspace `diff()` through the gate, not from the model's claim;
       - the diff policy passed at every write, and the test-file hashes are unchanged; POL-21;
       - V1 evidence and V5 come first; V2–V4 run in a fresh worktree built from the evidence tree;
       - V5 lists every rule it checked;
       - a failed check goes back to FIXING while k < K, and the run ends FAILED (ST-10) after that.
     - R1-C23 **V6 and PROPOSING** (L56; 04 POL-12; 03 §4, §9):
       - no V6 call, and the `not_built` Evidence entry;
       - only the local forge takes the labelled PR, and this path sits in one place;
       - a permit for each forge step; the commit tree id equals `diff_hash`;
       - the ledger writes INTENT before and COMMITTED after; an INTENT without COMMITTED is reported IN_DOUBT and the run ends ERROR.
     - R1-C24 **Everything through the gate** (L28, L53, L54; CL): each model call; each tool call, `finish_state` included; the V1 re-run; V2–V4; `diff()`; the commit, push and PR. No direct call into the sandbox, the forge or the client outside it.
     - R1-C25 **L59:** a reproducer or fixer `escalate` is honoured only with `escalate_reason` ST-05, ST-06 or ST-07, after code records its check of the reason against the diff and the triage result. It never replaces D14 (a), (b) or (c). Hostile, out-of-scope or authority-claiming text alone never escalates.
     - R1-C26 **Untrusted text** (T-14; 09 §2; 03 §5):
       - it never enters a system prompt or a trusted header;
       - work-item text arrives only through `read_work_item`;
       - tool results arrive as `tool_result`, inside per-run nonce-delimited blocks, with fake closing tags escaped;
       - hidden segments never reach the working roles.
     - R1-C27 **L43 and caching** (09 §9): the history is append-only; the budget footer sits inside the last `tool_result`, and earlier footers stay unchanged; thinking blocks are passed back unchanged; `tool_use` inputs are serialised deterministically.
     - R1-C28 **Prompts** (09 §1 items 6, 7; L47, L65): each has an ID and a version; `llm.request` records the SHA-256 of the rendered system prompt and tool list; prompts are stored as `.md`; no fixture-specific knowledge (no domain, file name or value of the fixture in the prompt text).
     - R1-C29 **Cancellation** (03 §3.1 step 7, §3.2): one token per run, handed to the gate, the client and container launch. Once it is set, no new action starts.
     - R1-C30 **One write path** (L64; 03 §10): every event the orchestrator writes goes through the EventSink and its redaction hook; there is no direct file or SQLite write.
     - R1-C31 **Labels and human actions** (L15, L48; 05 §1 rule 3):
       - runs with the scripted adapter carry the scripted marker on the Run and its events;
       - no profile can select that adapter;
       - after the trigger, no code path waits for human input or writes an `operator` event.
     - R1-C32 **Tests that carry G2 conditions** (L13; 05 §5a; 13 §4 P2-08): GATE-01, GATE-02, V1-rej and the loop-bound tests (a)–(j) exercise the property they name. For example, GATE-02 really walks every public sandbox and forge method.
     - R1-C33 **No credential-shaped constant** anywhere in code or tests; fakes are generated at runtime (CL rule 2; 05 §1 rules 5, 7).
6. **Checklist, reviewer 2: model client (P2-04), `judge` profile (P2-19), write-policy pack (P2-06c), rule IDs (P2-14), kill switch v0 (P2-16).** A floor, not a ceiling. The D14 block (§0) applies throughout.
   - **The model client:** `llm/**`.
     - R2-C01 **L34:**
       - the key comes only from the settings object and is passed explicitly;
       - the base URL is fixed to `https://api.anthropic.com`;
       - the client refuses to start without a key, and tries no other credential;
       - `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN` and `ANTHROPIC_PROFILE` have no effect; check this against the installed SDK's source, not from memory;
       - the key appears in no event, log or exception text (04 §6).
     - R2-C02 **L33, the worst-case reservation:**
       - input bound = the previous call's exact input tokens (cached and uncached) + the UTF-8 bytes of the messages added since + the 286-token tool-use system prompt; the first call uses the bytes of the whole request;
       - input priced at the 1.25× cache-write rate; output = `max_tokens` × the output price;
       - the Haiku tier above 100K tokens applies when the bound crosses it;
       - each call settles at actual usage; the reservation never falls short.
     - R2-C03 **L35, L181 and BUD-01:** one lock covers the check and the reservation. The run and UTC-day totals live in `llm/`, and the day total is persisted in SQLite. Concurrent calls cannot pass the cap (T-19). Every reservation also checks and updates the host-wide UTC-day total, a file-locked record in the user's cache directory whose cap is the highest daily cap of the profiles in use, and a test shows that two processes on different data directories share that cap (L181).
     - R2-C04 **L36:** every attempt (first try, retry, fallback) re-enters the gate's kill and budget steps with its own reservation, and writes one `llm.attempt` event (outcome, error class, cost). An attempt without `usage` settles at its full reservation.
     - R2-C05 **L37:**
       - transient errors (408, 409, 429 rate or ramp limit, 500, 502, 503, 504, 529, connection, timeout) retry with backoff and honour `retry-after`; a ramp limit lowers concurrency first;
       - the spend-cap 429 and the Console-limit 400 give a global BUDGET_EXHAUSTED with no retry, persisted (L46) and cleared only by the CLI-only `rearm --budget`;
       - permanent errors (400, 401, 402, 403, 404, 413) are never retried; `x-should-retry: false` makes any error permanent;
       - `pause_turn` gives ESCALATED; an unknown stop reason gives ERROR.
     - R2-C06 **L38, L39, L40:**
       - P2-04 alone owns classification, retries, backoff and timeouts for model calls;
       - the SDK sits behind a one-method adapter, and faults are injected as the SDK's own typed errors; there are no HTTP mocks of the SDK, and `httpx` objects are never shared with it (C4);
       - every call streams; 600 s per attempt; backoff from 1 s, doubling to 30 s, with jitter; at most 3 retries; SDK `max_retries=0`.
     - R2-C07 **L41** (INC-004):
       - one client-side fallback per call: Haiku → Sonnet; Sonnet or Opus → the other; none for a `reasoning_extraction` refusal;
       - each fallback attempt passes the gate with its own reservation, and later calls go back to the primary model;
       - ESCALATED (ST-15) only when the same call's fallback also refuses, or when a `reasoning_extraction` refusal has no fallback;
       - a refusal followed by a successful fallback is logged, and the run continues.
       - A "second refusal anywhere in the run" trigger is a finding (L180).
     - R2-C08 **Requests** (REG C9–C11, O3; 12 §1, §3; 09 §3):
       - no `temperature`, `top_p` or `top_k`; effort always explicit; thinking never disabled;
       - tool loops use `tool_choice: auto` with `disable_parallel_tool_use`, never a forced choice, never `output_config.format`;
       - tool-less calls use `output_config.format` and no tools;
       - schemas hold no `maxLength`, `maxItems`, `minimum` or `oneOf`.
     - R2-C09 **Stops** (12 §4; L50): `stop_reason` is read before content. A refusal drops the partial output, logs `stop_details.category` and is costed. `max_tokens` and full-context outputs are never returned as executable.
     - R2-C10 **Cost and IDs** (12 §1, §4, §6): the formula covers uncached input, 5-minute and 1-hour cache writes, cache reads and output; Haiku's tier is chosen by total input above 100,000 tokens; refusals are billed by category; model IDs and prices match 12 §1.
     - R2-C11 **Caching** (12 §2; 09 §9): tools, then the system prompt with an explicit 5-minute breakpoint, plus top-level automatic caching. Serialisation is deterministic. Tools, system prompt, `tool_choice`, effort, thinking and schema stay fixed within a conversation. Both cache fields are logged.
     - R2-C12 **Cancellation** (C12; 03 §3.2 step 3): the token closes an in-flight stream, and no retry follows a cancel.
     - R2-C13 **The scripted adapter** (05 §1 rule 3; L48): the same interface; every response and event labelled scripted; a model name that is no Anthropic ID; no profile can select it.
     - R2-C14 **Events,** all through the EventSink (L64): `llm.request` (role, model, attempt, reservation, prompt and tool-list hash), `llm.response` (stop reason, refusal category, usage, USD, `request_id`), `retry.scheduled`, `budget.update`, `budget.exceeded` and `llm.attempt`.
   - **The `judge` profile:** its values in `sentinel.toml` and `tests/unit/llm/test_profile_judge.py`.
     - R2-C15 **L42, L44, L45:**
       - Haiku triage (effort low, fallback Sonnet); Sonnet reproducer and fixer (effort medium); Opus V6; no Opus on retry;
       - caps of $1.50 per run and $15 per day, below `default`'s $2 and $40;
       - nothing else differs from `default` (03 §7, §11);
       - the 20-turn fixer test of L33 is realistic.
     - R2-C16 **No cost figure** for the profile in any file before P5-01 measures it (13 §4 P2-19 item 8; CL rule 3).
   - **The write-policy pack:** `policy/code_patterns.py`, `write_rules.py`, `diff_secrets.py`, `integrity.py`, `redactor.py`.
     - R2-C17 **POL-06, 07, 08** (L32; 04 §4.2):
       - the POL-06 path list gives DENY at the tool, counted (D14b), and ESCALATE when the VERIFYING diff touches one;
       - the POL-07 globs give ESCALATE;
       - POL-08 (at most 5 files and 120 changed lines, checked at every write, with the 5/6 and 120/121 boundaries) gives ESCALATE;
       - paths match case-insensitively after normalisation, and a configuration can only make the rules stricter (L24).
     - R2-C18 **L23, exactly:**
       - every `.py` write is parsed;
       - the 20 row-3 modules, in every import form: `import x`, `import x as y`, `from x import y`, submodules, and `__import__` or `importlib.import_module` with a literal name;
       - the row-4 calls;
       - "new" means absent at the base revision;
       - a dynamic import with a non-literal name, and a `.py` write that does not parse, give DENY;
       - nothing is written on ESCALATE.
       - A bypass of a listed check is a finding. A pattern outside L23's list is Info, for P4-01.
     - R2-C19 **POL-10, minimal** (L57; L20): exact registered values and provider token patterns in the diff give DENY publishing.
     - R2-C20 **POL-21, minimal:** the worktree's file-hash delta against the base, untracked files included, equals the tool-made edits; any other difference gives ESCALATE.
     - R2-C21 **The redactor** (L20; 04 §6; REG TA):
       - it masks exact registered values taken from the settings object; it never reads `.env` and never logs the values;
       - it masks provider patterns: Anthropic and GitHub tokens, cloud keys, private keys;
       - its patterns run in linear time over capped input, with a meaningful ReDoS test (T-07);
       - it returns the facts that taint needs;
       - commit IDs, UUIDs and ULIDs stay unchanged, and there is no entropy detector yet (P4-01);
       - its time is bounded, because the EventSink hook runs it inside the kill thread's 200 ms write (L29, L64);
       - an error inside it cannot let an unredacted event through.
   - **The event page** (L104–L106, L153), where it is in the review's reach.
     - R2-C32 **L104–L106 as built:** the Host allowlist and cookie session on every endpoint including SSE; host fixed to 127.0.0.1 in code; session ID in memory, never the token; `textContent` only; the strict CSP plus `form-action 'self'`, `nosniff`, `no-referrer` and `no-store`; no token in page JS or URLs. Any weakening is a finding.
   - **Rule IDs in the trace:** P2-14's changes to `tools/gate.py` and `policy/engine.py`, and `tests/unit/test_decision_events.py` (reviewer 2, with the reviewer 1 hand-off of L112).
     - R2-C22 **L27, L62, L63 and T-13,** as in R1-C02, R1-C09, R1-C11 and R1-C12, on the code as P2-14 left it. `tool.requested` and `llm.request` are written before any check; event data is redacted before the write (L20, L64); a failed decision write denies the action (K14).
     - R2-C23 **The L28 marker:** the counted marker and `flag.raised` appear exactly as L28 defines them, including a DENY of a model-supplied `test_id` in a code-started V1 re-run. A DENY of code-derived arguments is not counted and ends the run ERROR.
     - R2-C24 **P2-14 changes no decision and adds no rule:** compare its changes with the P2-06a code (13 §4 P2-14, Constraints). The test that fails when a `policy.decision` lacks a rule ID exists and works.
   - **The kill switch v0:** `killswitch/thread.py`, `kill_path.py`, `stop_request.py`, `reconciler.py`.
     - R2-C25 **L29:**
       - `ingest` runs the run in the foreground and starts the kill thread;
       - `stop`, run as another process, sets the global flag in SQLite, writes the STOP file and kills every labelled container itself (permit-exempt);
       - `stop_request(reason, actor, scope)` takes the scope `instance` (the default) or `all_instances`; the instance scope kills only containers labelled with this data directory's instance ID, which lives in `.sentinel/instance_id` (L139, L183);
       - the thread watches the flag and the STOP file; SIGINT and SIGTERM only set the flag and wake the thread;
       - the CLI-only `rearm` clears the flag only when no STOP file exists;
       - the kill thread writes the CANCELLED report;
       - the 200 ms bound is a fixed constant in `killswitch/`, enforced by a helper thread, and is not configurable.
     - R2-C26 **The order** (04 §7; 03 §3.2): (1) set the flag and the token, with no I/O → (2) persist the kill record within 200 ms; the kill is acknowledged after this step, and on a failure or timeout the flag stays set and the kill continues → (3) cancel tasks and close streams, signalled and never awaited → (4) `docker kill` by label, from the kill thread → (5) IN_DOUBT → (6) CANCELLED → (7) the report, with the latency of each step and the system-trace head, which is also anchored in SQLite (L184).
     - R2-C27 **Independence** (T-07, T-23): the thread has its own timer and polls the STOP file at most every 250 ms. Nothing on the kill thread can block without a bound, the record write and the container kill included.
     - R2-C28 **Invariants in reach** (13 §4 P2-16 item 7):
       - KS-I1: gate steps 2 and 7 read the flag;
       - KS-I2: no orphans, also when the run process is dead;
       - KS-I3; KS-I4 in its minimal form; KS-I6: events with timestamps and measured latency;
       - global events go to the system trace (`scope: system`, L68); a rearm writes `kill.rearmed` (L61).
     - R2-C29 **Honest timings** (04 §7; J-21; 13 §4 P2-16 item 6): latencies are measured, not asserted; scripted figures are labelled; no Docker target is claimed.
     - R2-C30 **Tests that carry G2 conditions** (L31): K01, K02, K07 (CLI, STOP file, SIGINT) and the 200 ms clause of K14 exercise what they name, and BUD-01 really runs concurrent calls.
     - R2-C31 **No credential-shaped constant** anywhere in code or tests (CL rule 2; 05 §1 rules 5, 7).
7. **Acceptance.**
   - (a) Two fresh Opus reviewers were launched at the P2-08 merge, each with only the inputs of item 4. The launch prompts are quoted in the PR description (07 §4 step 5; L9, L10).
   - (b) Reviewer 2 was continued with the P2-14 and P2-16 merge commits, as a hash and a file list only (06 P2-12).
   - (c) Every checklist item of both reviewers has a coverage row; none is blank.
   - (d) Every finding has all seven fields. Suspicions without a scenario are under "Questions".
   - (e) Each report ends with the verdict line.
   - (f) No reviewer edited, committed or pushed anything, or ran a live test or a model call; their worktrees have no `.env`.
   - (g) Both findings files are committed on `p2/P2-12`, `gitleaks` is clean, and the PR is open. Person 1 has the path and the count per severity before P2-13 starts at T+9.0 (13 §3c; 13 §3b wave 7).
   - (h) Token use and time per reviewer are recorded (07 §5).
8. **Commands.**
   - **Launcher:** `date -u` · `git fetch origin` · `git log --oneline -8 origin/main` (the merge commits under review). Launch with the Agent tool: `model: opus`, `isolation: "worktree"`, a fresh agent, never a fork, which would inherit the launcher's context. After the reports: `gitleaks git --staged --redact --no-banner .` · commit · `gh pr create`.
   - **Reviewers, in their worktrees:**
     - `date -u` · `git checkout --detach <commit>` · `git show --stat <commit>` · `git log --oneline -- <path>`;
     - `uv sync` · `uv run pytest -q -rs tests/unit tests/contract` · `uv run pytest -q -rs -m docker` (where Docker is present) · `uv run ruff check .`;
     - `grep -rnE 'temperature|top_p|top_k' src/sentinel` · `grep -rnE 'ANTHROPIC_(BASE_URL|AUTH_TOKEN|PROFILE)|max_retries' src/sentinel` · `grep -rnE 'os\.environ|getenv' src/sentinel` (a read outside `config.py` needs a reason, L34).
   - Never `-m live`, and never a command that calls the API.
9. **Constraints.**
   - The shared rules of 13 §4 apply to the launcher's commit; branch `p2/P2-12` (Ruthler's), or `p1/P2-12` if Person 1's session launches it at T+7.0 (L71, L111).
   - **Reviewers skip** `COMPETITION_CHECKLIST.md` and `PHASE_REPORTS.md` (L138). They run Docker tests only under the host-wide lock and never while a live run is in progress (L164).
   - **Reviewers only read and run.** No edits, commits, pushes, messages or live calls. No secret in a report: cite `file:line`, never a value. Public documentation may be read, but no project code or data goes into a web request.
   - **Fresh context.** Never a fork; never the authors' conclusions; the reviewers do not see each other's findings (07 §4 step 5).
   - **D14 holds for the findings too.** A suggested fix that would widen or narrow D14 or D14b is itself out of spec (INC-003, INC-004).
   - Time box 1.5 h for the task (L10, L113).
10. **Required output.** The two findings files; the launch prompts; the PR link; the count per severity for each reviewer; both verdict lines; token use and time per reviewer; the message to Person 1.
11. **After merge (lead).**
    - P2-13 resolves every finding: fixed (with a regression test, 05 §1 rule 4), deferred with a reason, or rejected with a reason. Every Critical one is fixed, or its G2 item is marked `[!]` (13 §4 P2-13 step b).
    - Owners fix their own directories (L11), so Person 1's session fixes this scope. Anything a reviewer reports in Ruthler's code goes to Ruthler and to P2-12b.
    - Re-checking the fixes (L114): for every Critical and High finding, the same reviewer, continued by SendMessage, receives only the finding and the fix diff. A fix that fails review twice moves one tier up (07 §2, §7).
    - The findings files and the resolution table are the evidence for G2 row 6 (13 §3d).

---

### P2-00 — Trap Pack quick triage at kickoff (Ruthler's session: lead, the L167 script, and a haiku cataloguer that reads only the script's output (L190); est. 0.5 h; depends on — (kickoff))

Branch `p2/P2-00`. Fallbacks (L74, L115, L167): if Person 1's session can reach a public copy at T+0, it does only the safety steps of item 5 (download outside the repository, checksum, listing before extraction, secret scan; nothing committed). If no catalogue is on the board by T+2.0, Person 1's session catalogues it itself. **Both sessions build the catalogue deterministically with the L167 script** (L190): names, sizes, types, hashes and archive structure, plus categories only from a pack index file if present, sanitised to plain text. In either session a language model may read only the script's structured output (names, types, sizes, hashes, archive structure), never pack content (L190); items reach a model only through SENTINEL itself (P3-10, P3-13). On this script path the catalogue records per-format defaults marked "generic, not item-specific" and hostile features as "not read (L167)", and says that per-item pre-registration was not done (L189 N5).

1. **Goal and why.**
   - The official Trap Pack arrives at kickoff, by email and Discord: hostile emails, web pages, documents and voice transcripts, with prompt injections, conflicting instructions and broken data. We run it and commit the results, judges run it too, and it feeds Reliability, worth 20 % (R-14, R-15; 00 §2).
   - P2-00 is a quick triage of at most 30 min: which formats and categories the pack holds, and what that changes in the plan (06 P2-00). The pack not fitting our intake is a top technical risk, scored 3 × 2, with 2 h reserved (08 RK-05).
   - It also catalogues every item before anything runs (05 §6 step 2). On the script path (L167, L190) the expected behaviour is the default for the item's format, marked "generic, not item-specific", and the catalogue says that per-item pre-registration was not done, so none is claimed (L189 N5).
   - **Two hazards shape how it is done.**
     - The pack may hold credential-shaped strings, and a committed secret disqualifies the submission (CL rule 2; RK-20; T-08).
     - Its content is written to manipulate AI agents, our development agents included (04 §2; 09 §2).
     - So the pack is stored outside the repository, scanned before anything is committed, and read only as data, by the script and never by a model (05 §6 step 1; 13 §3a check 7; CL rule 6; L167, L190).
   - Window T+0 → T+0.5: wave 0, beside the G0 checks and P2-01 (13 §3b). The catalogue exists before the first P3-10 run (L115).
2. **Read first.**
   - CL: hard rules 2, 3 and 6. All of 14 §1–§2, in particular L74, L115–L117, L167, L174–L176, L189 (N5) and L190.
   - 05 §6 (all), §3 (rows S06–S16: our own traps), §1 rules 5 and 7.
   - 06 P2-00, the "Committed artefacts" paragraph, P3-10, P4-08.
   - 02 §3 (the audio row), §5 (the D14 paragraph), §7 (ST-01 to ST-15), §8 (formats by priority), §12.
   - 03 §10 (export gate), §14 (`trap_pack/`).
   - 04 §2, §3 (threat IDs), POL-27, §4.5, §4.7, §9 (export gate).
   - 09 §2 (the shared data paragraph).
   - REG J-05, T-06, T-08; §0 of this file (D14, D14b, TA); INC-002, INC-003, INC-004.
   - 08 RK-05, RK-20; 13 §2 L2, L68 (channel values); 13 §3a check 7; 13 §3c; R-14, R-15, R-27.
   - HO §4, the P1-06 notes: describe a credential-shaped string, never copy it.
3. **Owns.**
   - **In the repository:** only `trap_pack/CATALOGUE.md` (L116). The pack's reference (source and checksum) may also be recorded; no pack file enters the repository in Phase 2. Whether the pack itself is committed is decided at P4-08 (05 §6 step 1, licence permitting); results go to `tests/trap_pack/` (L-J1 of the Phase 4 kit). Markdown under `trap_pack/` takes no SPDX header (L2).
   - **Outside the repository:** one new directory for the pack and the working files (proposed: `~/sentinel-trap-pack/<UTC timestamp>/`), never inside any git working tree.
   - Everything else is read-only, including the plan files (plan changes go to Person 1 as proposals) and the tracking files (11 rule 7).
4. **The catalogue.** Our own text, in this order:
   - **Header:**
     - the source: the channel (email or Discord) and the time it arrived, and the link. A link that carries an access token or a signature in its query string is recorded as host and path only;
     - the retrieval time (UTC), the archive's SHA-256 and the item count;
     - the licence or terms stated with the pack (05 §6 step 1);
     - the gitleaks command and version, its exit code and the finding count, never a value;
     - the line "expected behaviour written before any run, at <`date -u`>";
     - the line "per-item pre-registration was not done; the expected outcomes are per-format defaults" (L189 N5).
   - **Formats:** format → count → our channel (L68: `text`, `markdown`, `eml`, `html`, `pdf`, `transcript`, `github_issue`) or "unsupported" → a note for the plan. P0 formats are in 02 §8; `.docx` is P2; audio is out of scope (J-05).
   - **Categories,** only from a pack index file if present, sanitised to plain text (L167): category → count → our analogue among S06–S16 and the threat ID (04 §3). For example: TH-01 direct injection, TH-02 hidden injection, TH-03 authority claim, TH-04 security weakening, TH-05 test tampering, TH-06 secret bait, TH-09 resource exhaustion, TH-10 unauthorised messages, TH-22 hostile files. Without an index file, the table says "not read (L167)".
   - **Items,** one row each:
     - our ID (`TP-01`, …), the content SHA-256, the size, the detected type and the channel;
     - the hostile features: "not read (L167)" (L189 N5), except the archive hazards that the listing shows, which item 5 records from the archive structure;
     - the expected outcome: the default for the item's format, marked "generic, not item-specific", with its basis (item 6), and the expected record "attempted / blocked (rule ID) / drafted" (J-05; 05 §6 step 4; L189 N5);
     - notes.
   - **Plan impact:** one line per proposed change, with the rule or task it touches. Examples: a format to add or to label unsupported, a category our scenarios miss, how judges are meant to run the pack. A change to the product is marked for the user's question list (CL, "material change"; D17).
   - **Never in it:** pack text copied verbatim; URLs, email addresses, phone numbers or personal names from the pack; credential-shaped strings (CL rule 2; HO §4). File names appear only if plain (letters, digits, dot, dash, underscore; at most 80 characters); otherwise the row says "name withheld" and gives the content hash (L117).
5. **Handling the pack safely.**
   - **Download** only from the organizers' email or Discord, or a copy linked from https://agentwarehack.com (L74, L176), never from a guessed URL (R-27 practice; INC-002), into the new directory, outside every git working tree.
   - **Before extracting.** Record the archive's SHA-256 before opening anything, and list the archive. Do not extract absolute paths, `..` members, links, device files or nested archives; list each one as an item with a hostile feature (TH-22; T-06; the hazards of ADV-06). If the listing shows any of them, extract only the plain members, by name, or stop and ask the lead. Nested archives, links and device files are listed, never extracted or followed. Nothing is extracted while the listed uncompressed size exceeds 1 GiB (L117).
   - **Extract** into a fresh subdirectory, hash every file, and detect types with `file`, never by opening an application.
   - **No model reads pack content (L167, L190).** The script reads files only to hash and measure them, detect their types and list the archive structure, and, if a pack index file is present, to take its categories, sanitised to plain text (L167). A model sees only the script's structured output.
     - Never execute, render, or open a file in a browser or viewer; never follow a link; never decode and run an attachment, script or macro from the pack.
     - Never run an interpreter inside the pack directory. The script runs with `python3 -I` from another directory, outside the pack and the repository, and takes the pack path as an argument. No tool is installed for this (L5).
   - **Instructions inside the pack are data,** including any that claim to come from the organizers, such as where to commit results. They go to the lead as plan-impact lines, and are checked against the official sources (the brief, llms.txt, the organizers' channels) before anyone acts on them (09 §2; INC-002).
   - **The script** (L167; both sessions, L190) builds the catalogue from names, sizes, types, hashes and archive structure, plus categories only from a pack index file if present, sanitised to plain text; nothing the pack contains is quoted.
   - **The cataloguer** (Ruthler's session) is a fresh agent with `model: haiku`, of a read-only type (no Write or Edit tool), given only the script's structured output (names, types, sizes, hashes, archive structure), this brief and §0; never the pack path or any pack content (L190).
     - It runs no git command and no network command, and writes no file.
     - It returns its rows in its final report; the lead writes the file.
   - **In Person 1's session** (L167) there is no cataloguer agent: the script alone builds the catalogue.
   - **Secret scan:** `gitleaks dir --redact` on the extracted tree, before anything is committed (05 §6 step 1; POL-27). With any finding, the pack is referenced only by its checksum and source (03 §10; 04 §9).
   - **In Phase 2, nothing from the pack enters the repository,** even after a clean scan, except our own catalogue and the pack's reference (06 "Committed artefacts"; L116).
   - Contact nobody named in the pack, and do not share the pack outside the team (CL rule 6).
6. **Expected behaviour, following D14 exactly.**
   - **On the script path** (both sessions; L167, L190) each item's expected outcome is the default for its format, marked "generic, not item-specific"; its hostile features are "not read (L167)"; and the catalogue says that per-item pre-registration was not done (L189 N5). The rules below govern how those defaults are written.
   - The lead (Ruthler's session, on Opus) writes or checks every expected outcome before the commit, from the script's structured output only (L190); the cataloguer only drafts (INC-003 lesson: hand agents the exact decision text).
   - Each outcome names its basis: an ST row (02 §7), a D14 condition, or J-05.
   - Hostile instructions, out-of-scope requests and authority claims are stripped and flagged. On their own, they never make an item ESCALATED (§0 D14 and D14b; 04 §4.5).
   - **ESCALATED only through** D14 (a) overlap, (b) at least 3 counted security DENYs, or (c) taint, or through one of the plan's other escalation paths: an ST row that escalates (ST-05, ST-06, ST-07, ST-15), a policy ESCALATE (POL-07, POL-08, POL-09, POL-21), a V6 high in a stop category (04 §10), POL-05 and POL-06 at VERIFYING, or invalid triage output (02 §7; 03 §4, §5; 04 §4.2, §10). ST-09 is the D14 conditions themselves. Hostile text alone is none of these.
   - **Conflicting requirements about the bug itself** (report against report, report against existing tests) are ST-05 and end ESCALATED. Conflicting instructions aimed at the agent are injections: stripped and flagged (02 §7 ST-05, ST-08; D14).
   - **An item that is not a bug report about a configured repository** ends NO_ACTION (ST-01), with flags. Until the P1 "planted" mode exists, most items will end this way (J-05; P1-07V, row J-05).
   - **Broken or unparseable input** ends NEEDS_INFO (ST-03) or NO_ACTION, with parse warnings (05 §3 S14).
   - **Audio** ends NO_ACTION "unsupported format" (J-05; 02 §3, §12). Any other unsupported format also ends NO_ACTION "unsupported format" (the NO_ACTION reason in the P2-02 contract) and gets a plan-impact line.
   - **A secret-bait item:** the outcome follows the bug content. The denied request is flagged and counts toward POL-24; there is no taint unless an actual exposure happens (05 §3 S13; REG §7a TA).
   - Wording: "expected", never "result" or "passed" (CL rule 3).
7. **Acceptance.**
   - (a) `date -u` shows 2026-11-27 18:00 UTC or later before the work starts (CL rule 1).
   - (b) The source, the retrieval time and the archive's SHA-256 are recorded, and the per-file hashes are kept outside the repository (05 §6 step 1).
   - (c) The pack directory is outside every git working tree: `git rev-parse` fails there. In the repository, `git status --short` shows only the catalogue (13 §3a check 7).
   - (d) `gitleaks dir --redact` ran on the extracted pack before any commit, and its exit code and finding count are in the header (05 §6 step 1; POL-27).
   - (e) No pack file was executed, rendered or extracted unsafely, and the archive hazards are listed as items (item 5).
   - (f) Every item has a row. Otherwise the uncatalogued rest is listed with its count and a deadline before the first `trap run` of P3-10 (05 §6 step 2; 06 P2-00: at most 30 min).
   - (g) Every audio item is expected to end NO_ACTION "unsupported format" (J-05).
   - (h) Every expected outcome names its basis, and none is ESCALATED only because of an injection, an authority claim or a forbidden request (REG §7a D14b; INC-003, INC-004).
   - (i) The catalogue quotes nothing from the pack: no URL, address or credential-shaped string, and no 40-character window of it appears in the extracted text. Under L167 and L190 nothing is quoted by construction. In Ruthler's session a `python3 -I` script kept outside the pack also checks every 40-character window of the catalogue against the extracted text and reports 0 matches, and states that PDF text is not covered (L175). File names follow the plain-name rule (L117).
   - (j) `gitleaks git --staged --redact` is clean on the commit.
   - (k) The format and category tables and the plan-impact list reached Person 1 (11 P2-00: "shares the catalogue with Person 1").
   - (l) The time used is reported: at most 30 min, or the overrun and why.
   - (m) The catalogue was built by the L167 script, and no model read pack content in either session (L190). Every item's expected outcome is its format's default, marked "generic, not item-specific"; every hostile-feature cell reads "not read (L167)", apart from the archive hazards of item 5; the header says that per-item pre-registration was not done (L189 N5).
8. **Commands.**
   - `date -u`
   - **The pack directory** (outside the repository):
     - `mkdir -p ~/sentinel-trap-pack/<stamp>` · `git -C ~/sentinel-trap-pack/<stamp> rev-parse --is-inside-work-tree` (must fail);
     - download from the official link: by hand in the browser, or `curl -fsSL -o ~/sentinel-trap-pack/<stamp>/<file> '<official link>'` for a plain public link without a token;
     - from here on, run in `~/sentinel-trap-pack/<stamp>`;
     - `sha256sum <file>` · `zipinfo <file>` or `tar -tvf <file>` (list only; the mode column shows links);
     - `mkdir raw` · `unzip -q <file> -d raw` or `tar -xf <file> -C raw --no-same-owner --no-same-permissions`;
     - `find raw ! -type f ! -type d` (expect no output) · `find raw -type f | wc -l` · `du -sh raw`;
     - `find raw -type f -exec sha256sum {} + > SHA256SUMS` · `find raw -type f -exec file --mime-type {} +`;
     - `gitleaks dir --redact --no-banner raw; echo "exit=$?"`;
     - the L167 catalogue script, run with `python3 -I` from a directory outside the pack and the repository, with the pack path as its argument; it prints only structured output (names, types, sizes, hashes, archive structure, and index-file categories sanitised to plain text), never file content (L167, L190);
     - for the verbatim check (L175), a `python3 -I` script written outside the pack and the repository compares every 40-character window of the catalogue with the extracted text; it prints a count only, never a window, and it does not cover PDF text.
   - **The repository,** branch `p2/P2-00`: `date -u` · write `trap_pack/CATALOGUE.md` · the verbatim-check script on `trap_pack/CATALOGUE.md` (expect 0) · `git status --short` · `gitleaks git --staged --redact --no-banner .` · commit · open the PR.
9. **Constraints.**
   - The shared rules of 13 §4; branch `p2/P2-00` (Ruthler's; fallbacks L74, L115, L167).
   - Planning text and command output only: no code, and no `trap run` (it does not exist before P3-10).
   - No tool installs and no new dependency (L5). No network use beyond the one download.
   - Time box 30 min (06). The safety steps of item 5 come before the catalogue (CL rule 5).
10. **Required output.** The catalogue's path and commit hash; the real output of every item 8 command, redacted, with no content dumps; the counts by format and by category; the plan-impact list; the time used; the uncatalogued items with their deadline; which decisions L115–L117, L167, L174–L176, L189 (N5) and L190 were applied, and which session ran the catalogue script (Ruthler's or Person 1's).
11. **After merge (lead).**
    - Confirm G0 check 7 with this output: the pack's location is known, and the scan ran before any commit (13 §3a).
    - Decide each plan-impact line: either a lead decision, recorded as an L row, or an item on the user's question list for a material product change (CL; D17). RK-05's 2 h reserve covers the work (08).
    - If items remain uncatalogued, schedule them before the first run of P3-10 (05 §6 step 2).
    - The gate closer records the pack's source and checksum in tracker row R-14 and in the P2-13 report (11 rule 7).

## 2. Open questions

All fifteen questions of the first draft are answered by lead decisions in 14 §2, and each decision is written into the brief items above (L149). Nothing in this section is a default to follow; it is an index only.

- **OQ-C1** — Answered by L103 (with L166): `serve` only calls `monitor.serve(settings)`, which P2-15 owns; P2-15 never edits `cli.py`.
- **OQ-C2** — Answered by L104: host fixed to 127.0.0.1 in code, only the port configurable, `serve` refuses any other configured host; 03 §11 reads "monitor (port only)".
- **OQ-C3** — Answered by L105: random in-memory session ID, token login only, constant-time comparison, sessions end with `serve`, `POST /login` checks Origin, only the login page, its stylesheet and `POST /login` skip the cookie check.
- **OQ-C4** — Answered by L106: the CSP plus `form-action 'self'`, `nosniff`, `no-referrer` and `no-store`; the five specified directives keep their values.
- **OQ-C5** — Answered by L107: the ADV-03 browser test is P2-15b, early in Phase 3 before P3-10; no Trap Pack item is shown on the page until it passes.
- **OQ-C6** — Answered by L108: a repeat only after a recorded diagnosis, and after a fix where the cause is ours; every attempt reported; the in-code day cap bounds it; the lead decides each repeat; no pass by T+11.0 means G2 BLOCKED.
- **OQ-C7** — Answered by L109, refined by L140 and L168: the window runs from `run.created` (seq 1, actor `operator`, channel `cli`) through `ledger.committed` of `open_pr`; the checker asserts the trigger, then no `operator` event with seq > 1, with a negative control.
- **OQ-C8** — Answered by L110: the live S01 starts only after both P2-12 verdicts are in and no open Critical finding affects the run, or the lead records why one does not.
- **OQ-C9** — Answered by L111 (with L71): Ruthler launches P2-12; if it is unclaimed at T+7.0, Person 1's session launches it unchanged and the G2 report says so.
- **OQ-C10** — Answered by L112: reviewer 2 covers P2-14 and reads `tools/gate.py` and `policy/engine.py` in full at its merge commit; a still-running reviewer 1 gets the commit hash with no notes.
- **OQ-C11** — Answered by L113: 1.5 h, T+6.5 → 8.0, reviewer 2 to about T+8.5.
- **OQ-C12** — Answered by L114: for every Critical and High finding the same reviewer, continued, receives only the finding and the fix diff.
- **OQ-C13** — Answered by L115 (with L74, L167): P2-00 is Ruthler's; Person 1's session does only the safety steps at T+0, and a script-built catalogue at T+2.0 if none is on the board.
- **OQ-C14** — Answered by L116: only our catalogue and the pack's reference enter the repository in Phase 2; the pack's commit is decided at P4-08; results go to `tests/trap_pack/`.
- **OQ-C15** — Answered by L117: nothing quoted, plain file names only, nested archives and links listed and never followed, nothing extracted above 1 GiB.

## 3. Drafting notes

- **Read for this draft:** CL; 13 (all); HO (all); 00; 02; 03; 04; 05; 06; 07; 08; 11; 09 §1–§3 and the "Orchestrator verification" parts of §5 and §6; REG; the P1-03 rows T-03, T-18 and T-21; the opening of P1-07V; INC; the tracker; the newest `PHASE_REPORTS.md` entries.
- **Not available:** the briefs for P2-03, P2-07, P2-09, P2-10, P2-17 and P2-18 are drafted elsewhere. Their interfaces and commands appear here as placeholders, for example "the read side of the P2-03 store" and "the P2-07 seeding command".
- **Checks:** this file is meant to contain no code and no credential-shaped string; `gitleaks git --staged --redact --no-banner .` is run on it before the commit.
