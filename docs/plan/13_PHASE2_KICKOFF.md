# 13 — Phase 2 kickoff kit (Person 1)

> **Planning record.** This file was written before or during the build to plan the work, and it is kept for transparency (decision L-L17). Where it differs from the shipped project, the README, `AGENT.md`, `SAFETY.md`, the code and the committed traces are authoritative.

> **Planning text only, no code.** Prepared on 2026-11-25 (UTC), before kickoff, as step 1 of 07 §4 ("the lead turns the phase table (06) into briefs, grouped in dependency waves"). At T+0 the lead re-checks it against the published brief (P1-08) and the Trap Pack triage (P2-00), then dispatches the briefs.

## 1. How to use this kit

- **Who reads what.**
  - Person 1's session (D17) uses all of it at kickoff.
  - Person 2 needs §2 and §3c. `HANDOFF_RUTHLER.md` §9 lists the decisions that affect Person 2's tasks.
- **Order at T+0.** Run the G0 checks (§3a), then dispatch the briefs (§4) in the wave order of §3b. Merge one branch at a time (§3c).
- **Authority.** The binding decisions come first: D1–D19 (00 §3), the P1-07 register §1 and §7a, and then the lead decisions in §2. The plan files come next. A brief that disagrees with any of these is corrected, not followed.
- **Source tags.**
  - 00–12 = `docs/plan/` files.
  - REG = `docs/reviews/P1-07_resolutions.md`.
  - HO = `HANDOFF_RUTHLER.md`.
  - CL = `CLAUDE.md`.
  - INC = `INCIDENT_JOURNAL.md`.
  - Ln = a decision in §2.
- **How it was made.**
  - Four agents drafted the briefs from the plan files. Three ran on Opus 5.5: contracts and orchestrator; ToolGate and kill switch; model client. One ran on Sonnet 5.5: bootstrap, gate run and the T+0 runbook.
  - They raised 75 open questions and found 36 contradictions or stale passages in the plan.
  - Person 1 answered all of them in §2 (L1–L68), following the user's standing instruction to take the safest option (D17), and corrected the plan files in the same commit.
  - A fresh Opus reviewer then checked the result and found 14 issues, 2 of them high. All were fixed before dispatch (§8).
  - Every estimate here is a planning estimate, not a measurement.
- **Status.** Nothing in this kit is built or tested yet. No code exists before kickoff (00 §5 G0).

## 2. Lead decisions for Phase 2

The drafts of this kit raised open questions that the plan files do not settle. Person 1 decided them on 2026-11-25 under the user's standing instruction: take the safest option and keep going. Each decision names the question it closes. A decision that changes a plan file is applied to that file in the same commit. L1 also goes to the end-of-run question list (§7).

| ID | Decision | Why it is the safest option |
|---|---|---|
| L1 | **Copyright line** in every source header: `Copyright (C) 2026 Elyass Shinwari and Ruthler Louis`, exactly as in `CLAUDE.md`, `NOTICE` and 00 §1. The README line is corrected in P6-01 (C-23). | It matches the licence files. If the team agrees another form, the header check changes in one line and the headers are updated mechanically. |
| L2 | **SPDX scope.** Every file we write that can hold a comment carries the SPDX line and the copyright line, in that language's comment form: `.py` (tests included), `.sh`, `.toml`, `.yml`/`.yaml`, `.html`, `.css`, `.js`, `Dockerfile` and `.ini` (14 §2 L127). Exempt: `.md`, `.json`, `uv.lock`, and everything under `fixtures/`, `traces/` and `trap_pack/`. A header inside a scenario report would change the input that SENTINEL reads. The check is a unit test: `tests/unit/test_spdx_headers.py`. | Widest coverage without altering test inputs. |
| L3 | **CI at P2-01.** One workflow, `.github/workflows/ci.yml`, with `permissions: contents: read` (it mirrors T-05), no secrets, and these jobs: ruff, unit tests (the SPDX test included) and gitleaks over the tree. Gitleaks is the pinned 8.30.1 release with its checksum verified. Owners add the contract, integration and Docker jobs when their tests exist (05 §9). Docker-marked tests skip with a printed reason where a runner has no Docker (05 §1a). If Actions is unavailable on the private repository, the same commands run locally before every merge, and the phase report says so. | Least privilege. CI never needs a credential. |
| L4 | **Skeleton.** P2-01 creates every 03 §14 package under `src/sentinel/` as an empty package that holds only the header. It also creates `tests/{unit,contract,integration,adversarial,e2e}/`. Each owner then fills only their own directories (11). | Nobody collides on package creation. Ownership stays clear. |
| L5 | **Dependencies.**<br>• P2-01 adds only the 03 §13 packages that Phase 2 needs. Runtime: `anthropic` (with `max_retries=0` in code), `pydantic` v2, `fastapi`, `uvicorn`, `typer`, `rich`, `httpx`, plus `python-dotenv` (12 §7). Dev: `pytest`, `pytest-asyncio`, `respx`, `ruff`.<br>• The Phase 3 parsers (`beautifulsoup4`, `pypdf`) come with P3-01.<br>• **Only the lead edits `pyproject.toml` and `uv.lock`.** Anyone else asks in the PR description and gives the reason (07 §4); the lead adds the package and re-locks. | One writer means no lockfile conflicts, and every dependency has a stated reason. |
| L6 | **Environment and data.**<br>• `.env.example` lists `ANTHROPIC_API_KEY`, `GITHUB_TOKEN`, `SENTINEL_DASHBOARD_TOKEN` and `SENTINEL_AUDIT_KEY` (03 §11), all with empty values.<br>• The data directory is `.sentinel/` (03 §10). It is in `.gitignore` and is never mounted into a sandbox. | The names already in 03; nothing credential-shaped. |
| L7 | **"Empty" sandbox repository** (G0, J-17) means **zero commits**, and no workflows or files added by the team. Repository settings are allowed. | The strictest reading of 00 §5 and 00 §7 H3. |
| L8 | **If the live S01 cannot run at G2.** This covers a missing key (H2) and a failed run with no time left.<br>• G2 is **not** closed. It is recorded as BLOCKED (`[!]`) with the reason.<br>• Scripted runs appear only as labelled offline tests and never as the G2 run (05 §1 rule 3).<br>• Phase 3 work that needs no live run continues.<br>• G2 closes as soon as a live S01 passes, and the report states the delay. | No fabricated or relabelled evidence, and no idle time. |
| L9 | **Timing.** Plan against the 11.5 h chain in 06, which is the conservative figure. P2-12 starts as soon as P2-08 is merged; it does not wait for P2-11. | Spare time is kept, not spent. |
| L10 | **Review coverage.** Every safety-relevant Phase 2 component gets an independent Opus review before G2.<br>• Each reviewer receives the code, not the authors' conclusions. A review may be split across several fresh reviewers running in parallel (D16).<br>• **P2-12** (launched by Person 2) covers the orchestrator and ToolGate, plus P2-04 and P2-19 (the model client: budget guard and credentials), P2-06c (the write-policy pack, L57), P2-14, and P2-16 (the kill switch v0). Planning estimate 1.5 h, as two reviewers in parallel: one on the orchestrator and gate, one on the client, write policy and kill switch.<br>• **P2-12b** (launched by Person 1) reviews the sandbox (P2-05) first, before P2-08 builds on it (L11). A second pass covers P2-03 (event writer, redaction hook), P2-06b (repo tools: POL-02 at open, the `git_history` filter, POL-22, the `run_tests` argv), P2-09 (forge permits and ledger), P2-10 (`stop`, `rearm`, and `doctor`, which writes secrets), P2-15 (event page, T-03/T-18) and P2-17 (hash chain). Planning estimate 1.5 h (0.5 h + 1.0 h). | `CLAUDE.md` requires a different Opus reviewer for safety-critical code. Untrusted Trap Pack input reaches these components at P3-10, before P4-07 (independent review, finding 1). |
| L11 | **Fixing review findings.**<br>• The owner of a directory fixes the findings in that directory (11).<br>• P2-13 (Person 1) tracks every finding and runs the gate.<br>• Critical P2-12b sandbox findings are fixed before P2-08 integrates the sandbox. | Clear ownership. No orchestrator is built on an unsafe sandbox. |
| L12 | **P2-08 dependencies.**<br>• To start: P2-03…P2-06, as in 06.<br>• To merge: also P2-07 (fixture and S01 seeder) and P2-09 (local forge), which PROPOSING and its tests need.<br>• Both are planned to land before P2-08 starts, so the schedule is unchanged. | No merge without the inputs that its tests need. |
| L13 | **G2 tests.** BUD-01, GATE-01, GATE-02 and the Phase 2 loop-bound and termination tests are **G2 conditions**. 05 §8 lists GATE-01 and GATE-02 under Phase 4; they move forward to Phase 2, because P2-06a builds the ToolGate and G2 requires that "budgets and termination conditions [are] proven by tests". | Safety tests run as soon as the code they test exists. |
| L14 | **ADV-03 at G2.**<br>• G2 proves the T-03/T-18 protections at HTTP level: HOST-01, a strict CSP header, no inline script in the served page, a test that fails if the page script uses `innerHTML`-style sinks on untrusted fields, and no token in page JS.<br>• The browser part of ADV-03 (Playwright, a test-only dependency added under L5) must pass before any hostile content reaches the page (06 P3-10). | S01 is benign. Hostile input reaches the page only after the browser test passes. |
| L15 | **Trigger** = `sentinel ingest <report>` (P2-10). **"No human action after the trigger"** = the run's trace has no event with a human actor (CLI input, approval or rearm) between the ingest event and the PR record. The P2-13 report shows that event list. | A definition that can be checked in the trace. |
| L16 | **Keys for Person 2.**<br>• As soon as H2 exists, Person 1 invites Ruthler to the Console organization; reserve 15 min. Keys are never shared (HANDOFF §7).<br>• Until Ruthler has a key, live runs, including the live S01 of P2-11, run in Person 1's session. | No key travels between people. |
| L17 | **P2-18 (replay) and P2-19 (`judge` profile)** must be merged before P2-11 (06 dependencies). D12 makes both P0, so they count as G2 conditions. | Keeps the thin-P0 scope intact. |
| L18 | **Permits and the kill path.** Every state-changing tool and every sandbox or forge action method needs a gate-issued single-use permit (GATE-02). This includes `write_new_test`, `edit_source` and `run_tests`. Exactly three sandbox methods are exempt:<br>• kill by label;<br>• startup reaping of labelled containers;<br>• the read-only Docker health check (POL-23, `doctor`).<br>They can only stop or inspect, never start, exec or write. GATE-02 asserts that the exempt list is exactly these three. | The kill must work while the gate is closed (POL-18) without opening a path for actions. |
| L19 | **Checks before a write.**<br>• The write request carries the full new content. The gate builds the would-be file from it and the base revision, then runs POL-04 to POL-09 on it before executing.<br>• The permit is bound to that content hash.<br>• A path escape that the tool itself detects at open time comes back as a DENY with rule ID POL-02 and is counted. | Nothing lands unchecked, and the checked content is exactly the content written. |
| L20 | **Minimal redactor from Phase 2** (built in P2-06c, L57; `policy/`).<br>• It covers exact registered secret values and provider token patterns. It gets the registered values from the `config.py` settings object (L34) and never reads `.env` itself.<br>• Its patterns run in linear time and its input is capped; a ReDoS test proves both (the 03 detectors rule; T-07).<br>• **Order at the gate's after-step:** redact → POL-03 filter on `git_history` output → cap → record the taint facts → log. Capping first could split a token; logging first could write a POL-03 hunk.<br>• The same redactor runs at the EventSink hook (L64), and the POL-03 filter also runs inside the tool (P2-06b).<br>• The entropy detector comes in P4-01. | The G2 run is live. No tool output may reach the model or the trace unredacted, and the redactor cannot stall the kill path (independent review, findings 5 and 8). |
| L21 | **Several tool calls in one turn** (register O3).<br>• All of them are evaluated and logged in order, and each security DENY counts toward POL-24.<br>• Nothing after the first DENY executes; each later call gets "not executed". | Forbidden attempts are counted, never hidden. |
| L22 | **`read_work_item`** (register O1) is built in P2-06a with the parts `excerpt`, `repro_evidence` and `previous_attempt`. The `summary` part arrives with triage in P3-05. | Closes the gap: no task built it. |
| L23 | **Minimal POL-09 fails closed and uses the full 04 §4.3 lists.**<br>• Every `.py` write is parsed.<br>• **Row 3 → ESCALATE:** a new import of socket, ssl, subprocess, multiprocessing, pty, ctypes, cffi, urllib, http, requests, httpx, aiohttp, ftplib, smtplib, telnetlib, xmlrpc, webbrowser, importlib, pickle or marshal. Every import form counts: `import x`, `import x as y`, `from x import y`, submodules, and `__import__` or `importlib.import_module` with a literal name.<br>• **Row 4 → ESCALATE:** a new call to `eval`, `exec`, `compile`, `__import__`, `os.system`, `os.popen`, `os.exec*`, `os.spawn*` or `os.fork*`.<br>• "New" means absent at the base revision.<br>• **DENY:** a dynamic import with a non-literal name, and a `.py` write that does not parse. 04 §4.3 is updated to match. | What cannot be checked is refused, and the check matches its source (independent review, finding 6). |
| L24 | **Path matching.** POL-03 to POL-06 match case-insensitively after path normalisation. Defaults are owned by `policy/`, and a configuration can only make them stricter:<br>• test paths: `tests/`, `test_*.py`, `*_test.py`, `conftest.py`;<br>• skip markers: `pytest.mark.skip`, `skipif`, `xfail`, `pytest.skip(`, `unittest.skip`. | Case tricks such as `.ENV` cannot slip past the rules. |
| L25 | **`config.py` and `sentinel.toml` have one writer, the lead** (as in L5). Other tasks request keys in their PR descriptions. | No configuration conflicts. |
| L26 | **Tests.**<br>• Unit tests, and a component's own focused integration or live check, ship with the component, in the same task and PR. Examples: the stop-latency test of P2-16 and LIVE-01 of P2-04.<br>• P2-11 owns the cross-component integration tests, the end-to-end tests and the live S01. | Every component arrives tested. |
| L27 | **Decision events.**<br>• Every `policy.decision` lists each rule evaluated and its outcome; ALLOW decisions list them too.<br>• Every counted security DENY also emits `flag.raised`. | The trace shows why each action was allowed, not only why one was refused. |
| L28 | **POL-24 counting follows D14b exactly.**<br>• POL-01 counts only a model call to a tool that was not offered.<br>• POL-02, 03, 04/05/06 and 11 count whenever the denied action carries a value the model supplied, whether the model or code started it. Example: the V1 re-run of the model's `failure_signature.test_id`.<br>• POL-12 counts whenever it denies.<br>• A DENY of a code-started action whose arguments code derived itself is a bug: the run ends ERROR with the rule ID and it is not counted.<br>• Model API calls pass the gate's kill and budget steps (POL-18, POL-16), not POL-01.<br>• The REPRODUCING → FIXING guard checks `failure_signature.test_id` (POL-11 grammar, inside `test_file`) before code runs it. An invalid ID goes back to the model as a counted POL-11 DENY. | D14b is the user's decision and is neither widened nor narrowed (INC-003, INC-004). |
| L29 | **Kill v0** (P2-16).<br>• **Process:** `ingest` runs the run in the foreground process, which starts the kill thread.<br>• **`stop`:** `sentinel stop`, run as another process, sets the global kill flag in SQLite, writes the STOP file and kills every labelled container itself (permit-exempt, L18). A dead or stuck run process therefore cannot keep containers alive (KS-I2). The kill thread watches the flag and the STOP file. `stop` is global in v0; per-run stop and the HTTP kill endpoint come in P4-02 and P4-03.<br>• **Start:** `start_run` loads the persisted flag and the STOP file before the first gate call, and refuses to start while either is set.<br>• **v0 includes:** SIGINT and SIGTERM as a channel; a CLI-only `rearm` that clears the flag only when no STOP file exists; minimal IN_DOUBT reporting (a ledger INTENT without COMMITTED).<br>• **CANCELLED report:** the kill thread writes it (04 §7 step 7; 03 §3.2). The run manager (P3-03) only indexes it.<br>• **200 ms bound:** a fixed constant in `killswitch/`, enforced by a helper thread around the P2-03 writer, and not configurable. | No HTTP endpoint is needed in Phase 2, and the stop cannot fail open (independent review, finding 8). |
| L30 | **P2-16 starts early**, in wave 2 or 3, against fakes of the P2-02 interfaces, and is integrated after P2-08. | Takes it off the critical path. |
| L31 | **K-tests at G2.** These are G2 conditions:<br>• K01, with the scripted model;<br>• K02, with no latency target yet;<br>• K07, for the CLI, STOP-file and SIGINT channels;<br>• the 200 ms clause of K14.<br>K10–K14 in full stay in P4-02. | The stop path is tested from its first version. |
| L32 | **POL-06, POL-07 and POL-08 run at every write from Phase 2.** Minimal versions (path globs and diff counts) are built in P2-06a; the configurable sets come in P4-01. | The binding register §7a P1 runs them at every write, and V5 (02 §6) needs them. G2 claims V1–V5 evidence. |
| L33 | **Worst-case reservation** (POL-16, BUD-01).<br>• **Input bound:** the previous call's exact input tokens from `usage` (cached and uncached), plus the UTF-8 bytes of the messages added since (a token never covers less than one byte), plus the 286-token tool-use system prompt (12 §1). The first call of a conversation uses the bytes of the whole request.<br>• **Prices:** input at the cache-write rate (1.25×); output as `max_tokens` × output price. The Haiku tier above 100K tokens applies when the bound crosses it.<br>• Each call settles at actual usage.<br>• P2-19 adds a test that a 20-turn fixer conversation fits the `judge` cap. | Never under-reserves, yet a long conversation does not exhaust the `judge` cap on reservations alone (independent review, finding 9). |
| L34 | **Credentials and endpoint.**<br>• `config.py` (lead) reads `.env` into a settings object and never copies it into the process environment. Other modules, the redactor included, get values from that object.<br>• The client receives `api_key` explicitly, with the fixed base URL `https://api.anthropic.com`.<br>• The client refuses to start when the key is missing, and it ignores `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN` and `ANTHROPIC_PROFILE`.<br>• Source: Anthropic's Claude API reference, Authentication, read 2026-11-25. Without an explicit key, the SDK falls back to `ANTHROPIC_AUTH_TOKEN` and then to a CLI profile. | The SDK could otherwise pick up other credentials or endpoints and bill outside SENTINEL's workspace (C14). |
| L35 | **Reservations.**<br>• The reservation lock and the run and day totals live in `llm/` (03 §14: "pricing and reservations"). The day total is persisted in SQLite (P2-03), so it survives a restart. "Day" means the UTC day.<br>• The gate's budget step (03 §3.1 step 3) calls it. | One lock, durable totals. |
| L36 | **Each attempt passes the gate.**<br>• Every attempt, retry or fallback, re-enters the gate's kill and budget steps with its own reservation.<br>• The gate logs the request; the client writes one `llm.attempt` event per attempt, with outcome, error class and cost.<br>• An attempt with no usage object (error, mid-stream failure, timeout, kill) settles at its full reservation. | The kill and the budget are checked before every paid call. Spend is never under-counted. |
| L37 | **Error classes** follow 12 §4–§5, the sourced facts.<br>• **Transient:** 408, 409, 429 (rate or ramp limit), 500, 502, 503, 504, 529, and connection or timeout errors. These retry with backoff and honour `retry-after`.<br>• **Budget stop:** the spend-cap 429 and the Console-limit 400 stop everything globally as BUDGET_EXHAUSTED, with no retry.<br>• **Permanent:** 400, 401, 402, 403, 404 and 413.<br>• `x-should-retry: false` makes any error permanent. A permanent class is never retried, whatever the header says.<br>• `pause_turn` (we use no server tools) ends the run ESCALATED, as 09 §3 and 12 §4 say. Any other unknown stop reason is an ERROR. | Unknown cases fail closed. Retries never spend on a request that cannot succeed. |
| L38 | **P2-04 versus P4-05.** P2-04 owns error classification, retries, backoff and timeouts for model calls, with tests. P4-05 extends reliability to the rest of the system (crash recovery, fault hooks across components, the reliability matrix) and hardens the client. | One owner per behaviour. |
| L39 | **Test seam.** The client calls the SDK through a one-method adapter. Tests inject faults at that adapter by raising the SDK's own typed errors; this is the 05 §4 "fault hook", not an HTTP mock. The scripted model is a separate adapter used by the orchestrator tests. | Retry logic is testable without mocking the SDK's HTTP (C4). |
| L40 | **Defaults** (lead, recorded in `sentinel.toml`, re-set from measurements):<br>• every model call streams;<br>• per-attempt timeout 600 s, the SDK default;<br>• backoff 1 s, doubling to a 30 s cap, with jitter; `retry-after` wins;<br>• at most 3 retries (03 §5). | Streaming avoids HTTP timeouts at any `max_tokens`. The values are conservative and measured later. |
| L41 | **Fallback.**<br>• One fallback per call, client-side in our own layer, as 03 §7 says (REG C2, C7; Haiku has no server-side fallback): Haiku → Sonnet, and Sonnet or Opus → the other.<br>• No fallback for a `reasoning_extraction` refusal.<br>• Each fallback attempt passes the gate with its own reservation (L36). Later calls return to the primary model.<br>• The run ends ESCALATED (ST-15: "refusal persists after the fallback") only in two cases: the fallback for the same call also refuses, or a `reasoning_extraction` refusal has no fallback.<br>• A refusal followed by a successful fallback is logged, and the run continues. | One mechanism for every role. Report text can provoke a refusal (C15), and that alone must not escalate a fixable item (independent review, finding 3; INC-004). |
| L42 | **Routing until P5-01.** No automatic "Opus on retry": it is off by default. The `default` profile uses the 03 §7 routing as written, and P5-01's comparison decides the rest. | Fewer moving parts, lower spend. |
| L43 | **Append-only conversation.** Earlier messages are never edited or moved. The budget footer goes inside the last `tool_result` of each turn, because no text may follow `tool_result` blocks; earlier footers stay as they were (09 §9). | Preserved thinking (12; Opus 5.5 and Sonnet 5.5) and prompt caching both need an append-only history. |
| L44 | **`judge` profile** (P2-19). Each value is an initial setting, re-set from Phase 3 measurements (register C-cost):<br>• models: Haiku triage, Sonnet reproducer and fixer (09 §5), Opus V6 security review;<br>• caps: $1.50 per run and $15 per day. | Keeps judges' cost low. Cheaper models are never used where a safety review is needed. |
| L45 | **Profile selection.** P2-10 adds `--profile` to `ingest`, with `default` as the default; G2 uses `ingest --profile judge`. The `sentinel demo` command (02 §11) belongs to Person 2 and is built in Phase 3. | The command had no owner. |
| L46 | **Global budget stop.**<br>• A spend-cap or Console-limit stop is persisted in SQLite like the kill flag. Only a CLI-only `rearm --budget`, run by a human, clears it.<br>• When the in-code daily cap is reached, new runs are refused until the next UTC day. | A provider-side money stop needs a human decision. |
| L47 | **Prompts:** `prompts/` is written by P2-08 alone (the role prompts from 09). P2-04 only provides the client. | Single writer. |
| L48 | **Scripted label downstream.** Replay (P2-18) shows SCRIPTED prominently. The POL-27 export gate refuses any trace that contains scripted events for `traces/`. | Curated traces must be real (05 §1 rule 3). |
| L49 | **LIVE-01.**<br>• Two Haiku calls: a cache write, then a cache read. Test budget $0.01.<br>• It carries a `live` pytest marker (registered in P2-01, deselected by default).<br>• Only the lead runs it, in the main checkout, because a worktree has no `.env`. It needs H2. | Proves the key, the request shape, costing and caching for a fraction of a cent. |
| L50 | **`max_tokens` stop.** No automatic retry with a higher limit. The turn counts as failed and the loop continues inside its step budget (03 §5, 09 §3). | Spend stays predictable. |
| L51 | **TRIAGING in Phase 2** is code only. Model triage arrives in P3-05.<br>• `repo_id` and the revision come from the `ingest` arguments and the repo registry.<br>• `claim_segments` = every visible segment that is not flagged. If there is none, the run ends NEEDS_INFO (ST-03), as 09 §4 says. D14 (a) is computed on these IDs.<br>• `reported_exception_types` stays empty, so V1 accepts only an `AssertionError` failure, the conservative default.<br>• The run goes to REPRODUCING. | S01 runs end to end without inventing triage output, and no D14 check is skipped. |
| L52 | **Run entry point** (split by 14 L140 into `create_run(work_item, profile)` and `start_run(handle)`). P2-02 defines `start_run(work_item, profile)`. P2-08 implements it, and it runs in the foreground (L29). P2-10's `ingest` calls it. | The interface had no owner. |
| L53 | **Diff and `diff_hash`.** P2-02 defines a Workspace interface with `diff()`, which returns the diff text and the tree id. Person 2's repo-tools module (P2-06b) implements it with POL-22 host git. It is a code-started read: it passes the gate (logged; kill and budget steps) and needs no permit. | One owner for host git, and no action outside the gate. |
| L54 | **`finish_state`** is a control tool built in P2-08. It passes the gate like every tool (POL-01 allowlists). | It had no owner. |
| L55 | **Tool schemas and descriptions.** Input schemas live in `domain/` (contracts, the lead). Model-facing descriptions live in `prompts/` (P2-08). Tool code (P2-06b) validates against the domain schema. | P3-08 can tune descriptions without editing Person 2's code. |
| L56 | **`v6: not_built`** is an Evidence entry of kind V6 with status `not_built`, recorded as an `evidence.recorded` event. The local-forge PR record carries the label. | One place to find it, and one place to remove it at G3. |
| L57 | **New task P2-06c: write-policy pack** (Person 1, opus, 1.5 h, depends on P2-02, wave 2 beside P2-06a). It holds the minimal versions of:<br>• POL-06, POL-07 and POL-08 (L32);<br>• POL-09 (L23; moved out of P2-06a);<br>• POL-10 on the diff, using the L20 patterns;<br>• POL-21 (the worktree hash delta equals the tool-made edits);<br>• the redactor (L20).<br>P2-06a keeps the gate pipeline, permits, POL-01–05, POL-11, POL-16, POL-18, POL-23, `read_work_item` and the decision events. V5 at G2 lists every rule it checked. | V5 is real at G2 (02 §6) and register §7a P1 holds at every write, without overloading P2-06a. The new task runs in parallel, so the critical path is unchanged. |
| L58 | **Who writes the terminal records in Phase 2.**<br>• The kill thread writes `run.outcome` CANCELLED and the CANCELLED report, whatever triggered the kill (L29).<br>• P2-08's top-level handler writes ERROR and its report.<br>• The run manager (P3-03) takes these over later. | Every outcome has a writer before P3-03 exists. |
| L59 | **Model-requested escalation follows 09 exactly; it is never a shortcut around D14.**<br>• **Triage:** `escalate` is honoured only with ST-05 or ST-06 (09 §4).<br>• **Reproducer and fixer:** `escalate` is honoured only with `escalate_reason` ST-05, ST-06 or ST-07, and code records its check of the reason against the diff and the triage result (09 §5, §6).<br>• A model `escalate` never replaces D14 (a), (b) or (c). Hostile, out-of-scope or authority-claiming text alone never escalates. | The first wording ("always honoured") widened D14. It was corrected before dispatch (INC-004). |
| L60 | **Segment IDs.**<br>• Visible, quoted-thread, attachment and meta segments get `s` IDs, with the kind recorded. Hidden segments get `h` IDs.<br>• Any segment can be cited and flagged, and D14 (a) works on all of them. | One ID scheme for 09 §2 and 03 §10. |
| L61 | **Contract additions** (P2-02):<br>• the KillSwitch record and the persisted budget stop;<br>• the event types `llm.attempt`, `kill.rearmed`, `budget.stop`, `startup.reconciled`, `ledger.failed` and `ledger.compensated`.<br>04 §9 is updated to match. | The contracts cover every record the kit uses. |
| L62 | **Decision values:** ALLOW, DENY, ESCALATE, REQUIRE_APPROVAL (P1; unused in v1), ERROR, QUEUE (POL-19) and BUDGET_EXHAUSTED (POL-16).<br>• Ranking: ERROR > ESCALATE > BUDGET_EXHAUSTED > REQUIRE_APPROVAL > DENY > QUEUE > ALLOW.<br>• "Strip" is a POL-25 output action. NO_ACTION is a triage outcome. Neither is a gate decision. | A security signal outranks a budget stop in the report. |
| L63 | **Blocks are logged.** A block at any gate step writes a `policy.decision` that names the stage and the rule ID (POL-18, POL-16, POL-01 and so on). No later evaluation or execution stage runs. GATE-01 is worded to match. | Every refusal is in the trace (04 §1 SG5). |
| L64 | **The EventSink redacts every event**, whoever writes it, through P2-03's redaction hook. The hook calls the P2-06c redactor. | One choke point. Nothing reaches the trace unredacted. |
| L65 | **Prompts are stored as `.md` files**, exempt from SPDX headers under L2, so nothing extra enters a prompt or its hash. | A header would change the prompt. |
| L66 | **What is verified is what is committed.**<br>• The run's other `test_sentinel_*` files are left out of the evidence tree, which is built from the base tree plus the named paths (04 POL-21).<br>• V1's re-run (base plus the test file) and V2–V4 (the full evidence tree, `diff_hash`) run in a fresh sandbox worktree prepared from that tree, never in the working worktree. P2-05 therefore prepares a worktree from a tree id as well as from a revision.<br>• 03 §4 and 09 §5 are updated to match. | Extra files can neither fail nor pass V3, and the commit holds exactly what passed (independent review, finding 7). |
| L67 | **Rendering.** Person 2's `trace show` and audit renderers show the full `policy.decision` payload: decision, each rule and its outcome, and the reasons. P2-14 defines the payload. | The G2 evidence for P2-14 runs through Person 2's code. |
| L68 | **Small values, fixed in P2-02:**<br>• `state` holds the state-machine state, including a terminal `ENDED`; `outcome` holds the result;<br>• the sandbox level is `docker` in v1;<br>• system events have no `run_id` and carry `scope: system`;<br>• WorkItem `channel` is one of `text`, `markdown`, `eml`, `html`, `pdf`, `transcript` or `github_issue`, with `ci` in P1. | Closes the last open values. |

## 3. T+0 runbook — Person 1

### 3a. G0 entry checks (before any file is written; no code before all pass)
Keep the terminal output; it goes into the P2-13 report. G0 wording: 00 §5 "Gate G0"; Phase 2 entry: 06 ("G0 and G1").

| # | Check | Command or file | Pass condition |
|---|---|---|---|
| 1 | Kickoff reached | `date -u +%Y-%m-%dT%H:%M:%SZ` | Prints >= 2026-11-27T18:00:00Z. Only exception: a written organizer announcement archived in `REQUIREMENTS_TRACKER.md` (00 §5). Run again before every commit (CL rule 1). |
| 2 | G1 closed | `git tag -l phase-1-pass`; `git log --oneline -5`; newest NEXT ACTION in `PHASE_REPORTS.md` | Tag exists, tree clean (`git status --short` prints nothing). 06 Phase 2 entry requires G1. |
| 3 | Sandbox repo still empty (J-17) | `gh api repos/<owner>/<sandbox-repo>/commits --jq length`; `gh api repos/<owner>/<sandbox-repo>/contents --jq '.[].name'`; `gh api repos/<owner>/<sandbox-repo>/contents/.github --silent` (must fail) | Zero commits (L7): `commits` answers HTTP 409 "Git Repository is empty" and `contents` answers 404. No workflows, no fixtures (00 §5; REG J-17). The repo name comes from Person 2 (H3). |
| 4 | `.env` excluded from git | `git check-ignore -v .env`; `git ls-files --error-unmatch .env` (must fail); `git log --all --oneline -- .env` (must print nothing) | The first prints a rule (today `.git/info/exclude`, per PHASE_REPORTS Phase 1 EVIDENCE). After P2-01 it must also print the `.gitignore` rule. |
| 5 | API key present, not printed | `grep -c '^ANTHROPIC_API_KEY=sk-ant-' .env` (prints a count only) | Count is 1: an Anthropic key starts with `sk-ant-`. If 0 or `.env` missing: go to 3e (H2). Never `export` the key in a shell profile (HO §7.4). |
| 6 | Tools present | `uv --version`; `uv python list --only-installed`; `docker info` (daemon reachable); the `--network none` check from HO §7.3 (expect `NO_NETWORK_OK`); `gh --version`; `gh auth status` (never `--show-token`); `gitleaks version` | uv 0.13.10, Python 3.12, Docker 29.x with a running daemon, gh logged in, gitleaks 8.30.1 (versions as in HO §7.3 and PHASE_REPORTS H8; a newer version is not a failure, note it). |
| 7 | Trap Pack located | Ask Person 2 (P2-00 is theirs, 06): source URL, checksum, local path outside the repo until scanned | Location confirmed. The secret scan runs before anything is committed (05 §6 step 1; POL-27). Person 1 does not triage it. |
| 8 | Phase start duties | Re-read https://agentwarehack.com/llms.txt; log any change in `REQUIREMENTS_TRACKER.md` (CL; 06 intro) | Result logged, "no change" or the diff. |
| 9 | Copyright line | 13 §2 L1 | Use the L1 form; confirm it with Person 2 at the T+0 sync (also on the §7 question list). |

Then hold the T+0 sync with Person 2 (11 rule 4): both post what is done, blocked, next task; confirm Person 2 starts P2-00 now.

### 3b. Person 1 dependency waves for Phase 2
Derived only from 06 Est. (h) and Depends-on; "T+x" = hours after kickoff; UTC in brackets (T+0 = 18:00, 27 Nov; after T+6 the date is 28 Nov). The earliest times assume each dependency lands on `main` with no wait. "Slack" is not claimed. Tiers per 06 Agent column and CL.

| Wave | Window | Person 1 work (tier) | Parallel work by Person 2 (tier), for context | Gate for the wave |
|---|---|---|---|---|
| 0 | T+0 → T+0.5 [18:00 → 18:30] | G0 checks (3a); P2-01 (lead session, opus) | P2-00 (haiku cataloguer) | G0 |
| 1 | T+0.5 → T+1.5 [18:30 → 19:30] | P2-02 contracts (lead session, opus), first, alone (07 §4 step 2); P2-06b-1 host-git runner (sonnet agent, worktree, 0.3 h, needs only P2-01; 14 §2 L124) | P2-07 (sonnet) T+0.5 → 1.5; then P2-20 (sonnet, isolated context, never sees prompts) T+1.5 → 2.5 | P2-01 merged |
| 2 | T+1.5 → T+3.5 [19:30 → 21:30] | P2-04 LLM client (opus agent, worktree, 2.0 h), P2-06a ToolGate and policy v1 (opus agent, worktree, 2.0 h) **and** P2-06c write-policy pack (opus agent, worktree, 1.5 h; L57), in parallel; P2-16 starts against fakes of the P2-02 interfaces (opus agent; L30); lead reviews and merges P2-03, P2-09, P2-10 as they land | Run by Person 1's session under D18 (14 L69, L148, L151): P2-05a and P2-05b sandbox (two opus agents) T+1.5 → 3.0; P2-06b non-sandbox parts (sonnet; `safe_open` opus, L179) T+1.5 → 3.0; P2-03 (sonnet) → 3.5; P2-09 (sonnet) → 2.5; P2-10 (sonnet, fresh agent) → 3.0, merged after P2-03; P2-15 and P2-17 (sonnet) start at T+3.5 once P2-03 is in | P2-02 merged |
| 3 | T+3.5 → T+4.5 [21:30 → 22:30] | P2-19 `judge` profile (the P2-04 agent continued by SendMessage, opus) T+3.5 → 4.0; P2-12b pass 1, the sandbox review (two fresh opus reviewers in parallel, L169), T+3.5 → 4.0 once P2-05 lands (≈ T+3.5), and pass 2 after P2-15 (≈ T+5.0) (14 L189 N10); lead dispatches P2-08 from §4 and merges | P2-06b `run_tests` and Docker tests (sonnet) T+3.5 → 4.0 after P2-05 lands (14 L189 N10); P2-10b `doctor` wiring after P2-05 merges (L155); P2-15 → T+5.0; P2-17 → T+4.5; then P2-18 (sonnet) T+5.0 → 6.0 (L148) | P2-04 merged (P2-19); P2-05 merged (P2-12b, P2-06b) |
| 4 | T+4.5 → T+6.5 [22:30 → 00:30] | P2-08 orchestrator (lead plus the P2-04 agent continued, opus), the single critical-path task | P2-18 finishes; idle capacity can prepare the P2-11 test plan | P2-03, 04, 05, 06a, 06b, 06c merged; P2-07 and P2-09 in before P2-08 merges (L12) |
| 5 | T+6.5 → T+7.5 [00:30 → 01:30] | P2-14 rule IDs in the trace (the P2-06a agent continued, opus) T+6.5 → 7.0; P2-16 integrated with P2-08 (the early P2-16 agent continued, opus) T+6.5 → 7.5 | P2-12 review of orchestrator and ToolGate (fresh opus launched by Person 2) T+6.5 → 8.0 (reviewer 2 to ≈ T+8.5 for P2-16; 14 §2 L113) | P2-08 merged |
| 6 | T+7.5 → T+9.0 [01:30 → 03:00] | Merge and verify; run the G2 commands (3d) as dry run; prepare findings list | P2-11 tests incl. the live S01 (sonnet) T+7.5 → 9.0 | P2-14, 15, 16, 17, 18, 19 merged (06 P2-11 dependencies) |
| 7 | T+9.0 → T+10.0 [03:00 → 04:00] | P2-13 (lead) | — | P2-11, P2-12, P2-12b done |
| — | T+10.0 → T+12.0 | Reserve before G2 (06 budget 12 h) | — | — |

Critical-chain check (06): the chain P2-01 → 02 → 05 → 06b → 08 → 14/16 → 11 → 12 → 13 adds to 11.5 h only if 14 and 16 are counted one after the other and 12 is run after 11 (0.5+1.0+2.0+1.0+2.0+0.5+1.0+1.5+1.0+1.0 = 11.5). By the Depends-on column alone, P2-12 needs only P2-08 and P2-14/16 run in parallel, so the earliest finish is T+10.0 [04:00]. For planning, hold T+11.5 [05:30] as the safe date for P2-13 to end, T+10.0 as the earliest (L9). Person 1's spare time T+3.5 → 4.5 goes to P2-19, P2-12b and the early P2-16 (L30); the P2-05 → P2-06b → P2-08 path has no slack. Parallel agents are allowed (REG D16); counts per tier will exceed the planned 07 §6 row for Phase 2 and go in the report.

### 3c. Hand-off points with Person 2
| When | Event | Person 1 does | Person 2 does |
|---|---|---|---|
| T+0.5 | P2-01 on `main` | Post commit hash | Starts P2-07, then P2-20 (HO §5 steps 1 to 2) |
| T+1.5 | **P2-02 lands** | Post commit hash and a 3-line list of contract types and interfaces; state that a contract change needs both people and Person 1 makes the edit (11 rule 2) | Starts P2-05 first, then P2-06b; starts P2-03, P2-09, P2-10 in parallel; P2-15 and P2-17 after P2-03 (HO §5 step 3) |
| T+3.5 | P2-05 lands | Launches P2-12b (fresh Opus, receives the code, not Person 2's conclusions: 07 §4 step 5; 11 rule 6) | Starts P2-06b at once; reads the review when it arrives (T+4.0) |
| T+4.5 | P2-08 starts | Needs three things from Person 2, all merged: from **P2-03** the storage, event bus and audit writer behind the EventSink interface (JSONL authoritative, SQLite index, redaction hook); from **P2-05** the Docker sandbox behind the Sandbox interface, with permit checks, POL-23 refusal and label kill; from **P2-06b** the seven repo tools including `run_tests` and POL-22 git hardening. It also uses P2-04, P2-06a and P2-06c (own) | Merge-ready PRs, each with test output; say if any is late as soon as it is known |
| T+6.5 | P2-08 merged | Tell Person 2 the merge commit | Launches P2-12 (fresh Opus) on orchestrator and ToolGate/policy at T+6.5; Person 2 sends findings to Person 1 |
| T+7.5 | P2-14, 16 merged | Tell Person 2 | Starts P2-11; its live S01 runs in Person 1's session until Person 2 has a key (L16; 3e) |
| T+9.0 | P2-11 done | Starts P2-13 | Sends P2-11 output and open items |

- **Merge rules (11 rule 3, 07 §4 step 6).** Each person works on `p1/<task-id>` or `p2/<task-id>`; PRs go to `main`; Person 1 merges one branch at a time, runs the full suite plus the secret scan after each merge, and keeps `main` green. Person 1 is awake all of Phase 2 (sleep starts T+14), so Person 2 does not merge. Merge order (14 §2 L147): P2-01, P2-02, P2-06b-1, P2-03, P2-10, P2-09, P2-07, P2-05, P2-04, P2-06a, P2-06c, P2-06b, P2-15, P2-17, P2-08, then the rest (L12).
- **Sync points (11 rule 4, 15 min).** T+0 [18:00]; "every ~6 h in between" = about T+6 [00:00 on 28 Nov]; gate G2 at T+12 [06:00]. Each posts done (with evidence), blocked, next task. Before sleeping at T+14, Person 1 writes a one-line NEXT ACTION in `PHASE_REPORTS.md` (rule 5).
- **Reviews.** P2-12: Person 2 launches a fresh Opus reviewer on orchestrator and ToolGate/policy, plus P2-04, P2-06c, P2-14, P2-16 and P2-19 (L10). P2-12b: Person 1 launches a fresh Opus reviewer on the sandbox, plus P2-15 and P2-17 (L10); if Person 1 had to build P2-05 under the D15 fallback, Person 2 launches it instead (11 rule 6). Absence over 6 h triggers the fallback (REG D15).

### 3d. G2 evidence list (06 Gate G2, item by item)
Each line is filled in the P2-13 report with real output. Exact CLI arguments are fixed by P2-10 (06 names the commands, not their flags).

| # | G2 condition (06) | Proof: command or file |
|---|---|---|
| 1 | One meaningful multi-step task, S01 from a plain-text report to a local PR, no human action after the trigger | Live run on the `judge` profile started with `sentinel ingest` on the S01 plain-text report (P2-07); the run's trace via `sentinel trace show <run>`; the local forge PR record. "No human action" is shown by the trace having no event with a human actor after the trigger (L15). Labelled live, not scripted (05 §1 rules 2 and 3). |
| 2 | V1 to V5 evidence in the trace | `sentinel trace show <run>`: one evidence entry each for V1, V2, V3, V4, V5 |
| 3 | V6 recorded as not built | Same trace shows `v6: not_built`; the local PR record reads "V6 not run (Phase 2 build)"; only the local forge accepted it (06 G2; 04 POL-12) |
| 4 | Unit and integration tests pass | `uv run pytest -q` (full output); `uv run ruff check .`; Docker tests ran, not skipped (the skip reason is printed, 05 §1a) |
| 5 | Budgets and termination conditions proven by tests | BUD-01, GATE-01, GATE-02 and the P2-08 loop-bound tests (a)–(j), by name and result in the `uv run pytest -q` output (05 §8 row 2; L13) |
| 6 | Independent review done | P2-12 and P2-12b findings files, plus the P2-13 resolution table (fixed, deferred or rejected, each with reason) |
| 7 | Skeleton: rule IDs in the trace | `sentinel trace show <run>` output with PolicyDecision events carrying rule ID and reason (P2-14); a test that fails if the rule ID is missing |
| 8 | Skeleton: live event page with T-03/T-18 protections and HOST-01 green | HOST-01 test output (wrong Host on GET and SSE gives 421 or 403; token grep in logs = 0); response headers showing the CSP; the HTTP-level checks of L14 (the browser test of ADV-03 must pass before P3-10); `127.0.0.1` binding shown (06 P2-15) |
| 9 | Skeleton: `stop` with a measured latency | `sentinel stop` against a live test run; the kill record and the logged latency number (06 P2-16); K01, K02, K07 and the 200 ms clause of K14 (L31); the report states how it was measured |
| 10 | Skeleton: `trace verify` passes | `sentinel trace verify <run>` output on the S01 run; plus one run on an edited copy showing it fail (06 P2-17: "detects edits and gaps"); never worded "tamper-proof" |
| 11 | Supporting, needed by P2-11 but not named in G2 text | P2-18 replay output labelled "REPLAY"; P2-19 `judge` profile values; both gate G2 (L17) |
| 12 | Paperwork | Checklist reconciled with evidence links; llms.txt re-read logged; `PHASE_REPORTS.md` entry; `gitleaks git --redact .` clean; `git ls-remote --tags origin` shows `phase-2-pass`; the report states that Phase 2 counts security DENYs while the POL-24 escalation and the D14 gate arrive with P3-12, which is acceptable only because the local forge has no external effect |

### 3e. H2 contingency: no Anthropic API key at kickoff
Source facts: key and workspace rules in 00 §7 H2 and 12 §7; the S01 live requirement in 05 §8 row 2 ("live S01 unattended"), 06 G2 and 06 P2-11 ("live ... where possible"); scripted-model rule in 05 §1 rule 3 and C4. No working key exists yet: the value in Person 1's `.env` was rejected by the API on 2026-11-25 (401). Ruthler needs a separate key (HO §7.4: keys are never exchanged), which needs an invitation from Person 1 (15 min reserved, L16).

**What proceeds without a key** (none of these call the API): P2-01, 02, 03, 05, 06a, 06b, 07, 09, 10, 15, 17, 18, 20, 12, 12b; P2-04 against the scripted model (05 §1 rule 3, C4); P2-08 integration tests with the scripted model through the real Docker sandbox (05 §2); P2-14, 16, 19; the unit and integration part of P2-11. `doctor` must report "no key" cleanly.

**What blocks.** The live end-to-end S01 inside P2-11 and with it G2 item 1 (3d). A scripted-model run is allowed only in offline tests, is labelled, and never counts as a reported result (05 §1 rule 3), so it cannot stand in for item 1. G2 does not close without the live run (L8). Also blocked: any live check of P2-04 against the real API, and the first measurement of `judge` profile behaviour.

**Latest clock times for the key (derived).** P2-11 may start at T+7.5 [01:30] (earliest, section 3b). P2-13 needs 1.0 h and G2 is T+12, so P2-11 must end by T+11.0, which with its 1.5 h estimate means a start no later than T+9.5 [03:30] on the dependency-only timing. If 06's chain applies (P2-12 after P2-11, 1.0 h), the latest start is T+8.5 [02:30]. The key therefore must be in Person 1's `.env` and pass LIVE-01 before **T+8.5 [02:30 UTC, 28 Nov]** (Person 2's own key follows the Console invite, L16), assuming the whole of P2-11 needs it. The plan holds no time for a failed live run or a repeat, so the practical target is T+7.5 [01:30]. If the key is missing at T+0, set the deadline in the T+0 sync and re-check at the T+6 sync [00:00]; if it is still missing at T+8.5, G2 is recorded BLOCKED and Phase 3 work that needs no live run continues (L8).

**Key hygiene.** Key only in `.env`, never in chat, commit or PR, never exported in a shell profile (HO §7.4; CL rule 2). Expiry must cover the event through 2026-11-30 18:00 UTC (12 §7). The $150 monthly limit is a backstop; POL-16 in code is the primary guard (REG C1).

## 4. Briefs

One brief per Person 1 task in Phase 2, in task order. Each follows 07 §4 step 3. "A-OQ n", "B-OQ n", "C-LQ-n" and "D-OQ n" point to the open questions the drafting agents raised; §5 gives the decision that answers each one.

**Shared rules for every brief below** (not repeated in each):
- Run `date -u` first. Write nothing unless it shows 2026-11-27 18:00 UTC or later, and run it again before each commit (CL rule 1; 00 §5 G0). Work in your own git worktree (07 §4 step 4) on branch `p1/<task-id>` (11 rule 1); Person 1 merges (11 rule 3).
- Every file you write starts with the SPDX line and `Copyright (C) 2026 Elyass Shinwari and Ruthler Louis` (CL; 13 §2 L1, L2); the check is `tests/unit/test_spdx_headers.py` (L2; no headers inside `fixtures/`, `traces/`, `trap_pack/` or `prompts/*.md`, L2, L65). Unit tests ship with the component, in the same task and PR. P2-11 owns the integration and end-to-end tests and the live S01 (L26).
- Only the lead edits `pyproject.toml`, `uv.lock`, `config.py` and `sentinel.toml`. Ask for a dependency or a config key in the PR description and give the reason (07 §4; 11 rule 7; L5, L25).
- Edit only the files your brief lists; the contracts are the lead's, and changing one needs both people's agreement (CL; 11 rule 2). Commit under the local git identity, with no Claude or AI attribution lines (CL). Run `gitleaks git --staged --redact .` before every commit (HO §7 item 5; CL rule 2). Never write a credential-shaped string, not even a fake one; tests generate fakes at runtime (05 §1 rules 5, 7).
- **Other workloads on this host are not ours** (CL rule 6; 14 L193). Touch only Docker containers, images, networks and volumes that carry a `sentinel.*` label or that your own test created in this run, and only processes your own test started. Never `docker system prune`, `docker rm -f $(docker ps -q)`, a stop or removal of an unlabelled container, `pkill` by name, or a restart of dockerd.
- Report how you read a team or lead decision instead of choosing silently (INC-003). Output: a summary, the files changed and the real output of every command; no claim without output (07 §4 step 3, §7).

### P2-01 — Bootstrap (lead, opus; Person 1; est. 0.5 h; depends on G0)

1. **Goal and why.** An empty project that installs, lints and tests, with CI (06 P2-01 output).
   - P2-02 and P2-07 wait for it.
   - It is the first code commit, so it carries `.gitignore` with `.env` (08 RK-02) and must not exist before kickoff (CL rule 1; 08 RK-01).
2. **Read first.**
   - CL: Hard rules 1 and 2; Engineering conventions.
   - 06 Phase 2 intro and row P2-01; 03 §13 (stack), §14 (layout).
   - 05 §1 rules 5 and 7, §1a (Docker-marked tests skip with a printed reason), §9 (our CI).
   - 00 §3 D3, §5 gate G0; 08 RK-01, RK-02; HO §6.2, §7.2.
3. **Owns (only these; everything else is read-only, including docs, README, NOTICE, LICENSE).**
   - `pyproject.toml` (metadata, ruff and pytest settings), `uv.lock`, `.gitignore`, `.env.example`.
   - `src/sentinel/` package skeleton: every 03 §14 package, empty except the header (L4); `tests/{unit,contract,integration,adversarial,e2e}/` with one smoke test; the `live` pytest marker, registered and deselected by default (L49); also the `docker` marker (selected by default; one skip hook in `tests/conftest.py` prints "Docker daemon not available", first via `docker info`, later via the sandbox health check, 14 §2 L136; 05 §1a) and the `browser` marker, deselected by default (16 L-J12, L-J16).
   - The SPDX check as `tests/unit/test_spdx_headers.py` (L2); the CI workflow `.github/workflows/ci.yml` (L3).
4. **Content requirements.**
   - Python >= 3.11, develop on 3.12, managed with `uv` (CL; 03 §13).
   - Only the Phase 2 dependencies of L5 (from 03 §13, plus `python-dotenv`); any other needs a written justification (07 §4 step 3; L5).
   - Every source file starts with `SPDX-License-Identifier: Apache-2.0` and the copyright line from CL, exact text, within the L2 scope (L1, L2).
   - Our own checks never touch the fixtures (14 §2 L94): pytest `testpaths = ["tests"]`; ruff excludes `fixtures/`; the SPDX test skips `fixtures/`, `traces/` and `trap_pack/`.
   - A `sandbox` dependency group (pytest, ruff) in `pyproject.toml` and `uv.lock`, and its hash-pinned export committed at `src/sentinel/sandbox/image/requirements.txt` with a test that it equals `uv export --frozen --only-group sandbox` (14 §2 L156).
5. **`.gitignore` covers.**
   - `.env` and `.env.*`, but not `.env.example`; virtualenv and tool caches.
   - The data directory `.sentinel/` and its SQLite files (L6).
   - It must not hide `trap_pack/` or `fixtures/heldout/SHA256SUMS` (06 P2-20; 05 §6 step 1).
6. **`.env.example` holds.**
   - Variable names with empty values only: `ANTHROPIC_API_KEY`, `GITHUB_TOKEN`, `SENTINEL_DASHBOARD_TOKEN`, `SENTINEL_AUDIT_KEY` (L6; HO §7.4).
   - No credential-shaped string, not even a fake (CL rule 2). `doctor` creates the HMAC key and dashboard token later (06 P2-10).
7. **Acceptance (06 output, 05 §9, CL).**
   - (a) Fresh clone: `uv sync` succeeds. (b) `uv run pytest -q` exits 0 with at least one test (an empty suite is not a pass).
   - (c) `uv run ruff check .` clean. (d) SPDX check passes; one demonstration shows it failing when a header is removed.
   - (e) `git check-ignore -v .env` prints a `.gitignore` rule; the same for `.env.example` prints nothing.
   - (f) `gitleaks git --redact .` finds nothing. (g) CI green on the pushed branch; no CI step needs a secret (05 §9).
8. **Commands.**
   - `date -u` (first, and again before the commit); `uv --version`; `uv sync`; `uv run pytest -q`; `uv run ruff check .`.
   - The SPDX check command you create; `git check-ignore -v .env .env.example`; `git ls-files --error-unmatch .env` (must fail).
   - `gitleaks git --staged --redact .`; `gitleaks git --redact .`; `gh run list --limit 3` after the push.
9. **Constraints.**
   - `date -u` must show >= 2026-11-27 18:00 UTC before the first file is written (00 §5 G0).
   - Branch `p1/P2-01`; Person 1 merges (11 rules 1 and 3).
   - Local git identity; no Claude or AI attribution lines (CL; memory note). No secrets; scan before every push (CL rule 2).
   - Do not edit `docs/`, README or the tracking files. Time-box 0.5 h; on an environment failure, record it and stop (07 §7).
10. **Required output.** Files created; the real output of every command in item 8; the commit hash; the CI run status. No claim without output (07 §4 step 3).
11. **After merge (lead).** Tell Person 2: P2-01 is on `main`, with the commit hash; P2-07 may start (11 rule 2; HO §5 step 2).

---

### P2-02 — Contracts: domain models and interfaces

- **Owner, tier, estimate.** Person 1. The lead writes it himself in the main session, on Opus 5.5 (06 P2-02 "Lead (opus)"; 07 §2, §4 step 2). Estimate 1.0 h, T+0.5 → T+1.5, right after P2-01 (06; 11 rule 2; HO §5). **Answered in §5:** A-OQ 2–6, 10–15, 19.
- **Goal and why.** `src/sentinel/domain/` is the one interface between the two halves (11, "Why this split"). When it lands, Person 2 starts P2-05, then P2-06b, with P2-03, P2-09 and P2-10 in parallel (HO §5 step 3). Person 1's P2-04, P2-06a, P2-08 and P2-16 use it too, and P2-16 starts early against fakes of it (L30). Every later change costs both people a sync (11 rule 2), so this checklist aims to get it right the first time.
- **Read.** 03 §3, §3.1, §3.2, §4, §6, §8, §9, §10, §13 (pydantic v2), §14 · 04 §4.1, §4.2, §4.4, §4.5, §7, §9 · 09 §2, §4–§6, §8 · 02 §5–§7 · REG §3 (ToolGate order), §7a (O1, O3, O4, D14a, D14b, P1, TA) · 05 §2, §5a (GATE-02, ID-01, REPLAY-01) · 13 §2 L18–L22, L27–L29, L35, L36, L41, L46, L48.
- **Owns.** `src/sentinel/domain/` (the lead chooses the module split), `src/sentinel/sandbox/layout.py` (the sandbox layout constants of 14 L188: container user `10001:10001`, HOME `/home/sandbox`, worktree mount point `/work`, fixed pytest configuration at `/etc/sentinel/pytest.ini`; 14 L189 N9) and `tests/unit/domain/` (L26). Everything else is read-only.
- **Additions from 14 §2 (2026-11-27).** Also define: the StateStore and LedgerReader interfaces (L78); the seam signatures `stop_request(reason, actor, scope)` (L183), `monitor.serve` (14 L166), `Sandbox.health_check` and `ingest_text`, and what `start_run` returns (L80); the scripted marker as a field of `run.created` (L88); the repo-registry shape `[repos.<repo_id>]` (L92, L125); Permit verify and consume operations (L120); the typed sandbox request (L121) and the health check with an optional run ID (L119); the Workspace `diff()` signature (L134); the POL-11 grammars beside the tool schemas, full-match and ASCII (L135); the V6 result type and outcome statuses (15 L-E18); one canonical normalised text per WorkItem with ranges taken before redaction and structured parse warnings (15 L-G12); `create_run(work_item, profile, trigger)`, with trigger = (actor, channel) and default operator/cli (14 L189 N6), and `start_run(handle)` replacing the single `start_run` (L140), and `run.created` as seq 1 with actor `operator` (L168); the Sandbox methods `prepare_from_revision`, `prepare_from_tree`, `run`, `release` with permits, the three exempt methods and a `WorktreeHandle` (run ID, path, git directory, base commit, base tree) (L158; read L66 too); the sandbox action vocabulary and the permit hash over the canonical typed request, with the registry a required constructor argument (L157); the Tool operation `prepare(args)` (L159); `[repos.<id>].source` (L170); the test-only seam for the scripted model adapter (L178); the signature of `wiring.make_event_sink(settings)` (L142); the refuse-all permit registry (L191); a Flag location value for a triage field or template slot and the Workspace "read a file at a tree id" operation (L182); the event type `trace.torn_tail` and `.sentinel/instance_id` (14 L183).

**Models: the fields the plan requires**

| Model | Fields and rules | Source |
|---|---|---|
| WorkItem | `id`: a generated ULID, never derived from input · channel · source_ref · received_at · content_hash · idempotency_key · claimed_sender · subject · segments · attachments (content-hash name; the original name is metadata only) · parse_warnings · injection_signals (kind, segment ID, span) · repo_id · raw_path · GitHub items: author_association, body snapshot hash | 03 §10; 04 §4.7; REG T-11, T-26; ID-01 |
| Segment (inside WorkItem) | Stable ID: `s1, s2, …` visible, `h1, h2, …` hidden; quoted-thread, attachment and meta segments get `s` IDs with their kind (L60) · kind: visible, hidden, quoted thread, attachment or meta · character range · text (one sentence or line) · flags. Detector spans map onto segment IDs; triage cites IDs instead of quoting; D14 (a) is computed on IDs | 03 §3, §10; 09 §2, §4; REG §7a O4, D14a |
| Flag | ID and category, as in the marker `[removed: F3 push_request]` · location: a segment, hunk or rule ID · source: a detector span, a triage out-of-scope or pressure finding, a counted security DENY (L27), an entropy-only redactor hit or a POL-09 flag item · triage adds flags, never removes them · published only as category and location | 09 §2, §8; 04 §4.5; 03 §4; 13 §2 L27 |
| Run | id · work_item_id · state · outcome · reason · attempts (n of N = 2, k of K = 3) · budget limits · usage and reservations (steps, tool calls, tokens, USD, wall time) · models and profile · sandbox level · flags · risk: low, medium or high, the maximum of the deterministic level and triage's `model_risk`, never lowered · taint · security DENY count · timestamps · heartbeat_at · cancel request (at, by, reason) · a scripted marker that replay and the POL-27 export gate can read (L48) | 03 §10, §5; 04 §4.5; REG Q4; 13 §2 L45, L48 |
| Run states and reasons | Working: QUEUED, TRIAGING, REPRODUCING, FIXING, VERIFYING, PROPOSING, REPORTING. Outcomes: FIXED, NO_ACTION, NEEDS_INFO, ESCALATED, FAILED, CANCELLED, BUDGET_EXHAUSTED, ERROR, INTERRUPTED. Reasons: ST-01…ST-15, plus `triage_invalid`, `review_unavailable` and the NO_ACTION reason "unsupported format". AWAITING_APPROVAL is P1 and not built. `state` and `outcome` as in L68 | 03 §4; 02 §3, §5, §7; 09 §4, §7; 04 §10 |
| Event | v · seq (per run, no gaps) · ts (UTC, ms) · run_id · type · state · actor: agent, policy, system or operator · summary (one line) · data (redacted) · prev_hash · hash = HMAC-SHA-256 over prev_hash and the canonical JSON · the 30 types of 04 §9, plus the L61 additions: `llm.attempt`, `kill.rearmed`, `budget.stop`, `startup.reconciled`, `ledger.failed`, `ledger.compensated` · global events go to a system trace · exact model input and output as blobs referenced by hash · a schema that replay validates a trace against | 04 §9; 03 §10, §12; REG J-11; REPLAY-01; 13 §2 L36 |
| Evidence | run_id · kind: repro_failed (V1), repro_passed (V2), suite_passed (V3), lint_passed (V4), policy_passed (V5), review_passed (V6) · test_file_hash · failure_signature: test_id, exception_type, message_substring (≤ 120 characters, or null) · diff_hash = git tree id of the base tree plus the tool-made edits · command · exit_code · output_ref · ts · the Phase 2 `v6: not_built` record: kind V6, status `not_built` (L56) | 03 §4, §10; 02 §6; 09 §5; 06 G2 |
| LedgerEntry | run_id · action: push_branch, open_pr or write_reply_draft · target · idempotency_key · status: INTENT, COMMITTED, FAILED, IN_DOUBT or COMPENSATED · external_ref · timestamps | 03 §10; 00 D12; 13 §2 L29 (minimal IN_DOUBT in v0) |
| PolicyDecision | decision: ALLOW, DENY, ESCALATE, REQUIRE_APPROVAL (P1) or ERROR (POL-23); gate step 3 returns BUDGET_EXHAUSTED; full value set in L62 · each rule evaluated and its outcome, ALLOW included (L27) · full reason (audit only) · short reason (to the model) · counted toward POL-24 exactly as L28 says (D14b: POL-01 only for a tool not offered; POL-02, 03, 04/05/06 and 11 when the action carries a model-supplied value; POL-12 always); a DENY of code-derived arguments is a bug, ends the run ERROR and is not counted · the most severe wins, in the L62 ranking · flags never change a decision | 04 §4.1, §4.2; 03 §3.1; REG T-13, §7a D14b; 13 §2 L27, L28 |
| Shared types the interfaces need (not in 06's list) | Permit: gate-issued, single-use, bound to run, action and argument hash; for writes, bound to the hash of the full new content (L19) · gate request: requester (model or code), run, state, action, arguments; code-started actions have their own per-state allowlist (L28) · kill flag (global, atomic, also persisted in SQLite, L29) plus a cancellation token per run · KillSwitch record: scope, engaged, reason, actor, engaged_at, rearmed_at, rearmed_by (L61) · persisted global budget stop (L46) and UTC-day spend total (L35) | 03 §3.1, §3.2, §10; 04 §4.1; REG T-23; GATE-02; 13 §2 L19, L28, L29, L35, L46 |

**Interfaces: the operations the plan requires**

| Interface | Operations and rules | Built by | Source |
|---|---|---|---|
| Tool | name · description of 3–4 sentences (in `prompts/`; the schema in `domain/`, L55) · strict input schema: objects closed; no `maxLength`, `maxItems`, `minimum` or `oneOf` (each returns 400); caps stated in the description and checked by our validator · allowed states (POL-01 allowlists) · side effect and timeout (5 s, 10 s, 120 s) · a permit for `write_new_test`, `edit_source` and `run_tests` (L18); a write request carries the full new content, checked by POL-04 to POL-09 before it lands (L19) · `read_work_item` parts in Phase 2: `excerpt`, `repro_evidence`, `previous_attempt`; `summary` arrives with P3-05 (L22) · result: class (ok, recoverable error, permanent error, unsafe); content redacted (L20) and capped, truncation marked; the facts taint needs (registered secret value, provider token pattern, POL-03 content) | P2-06b (Person 2); `read_work_item` P2-06a (L22); `finish_state`: P2-08 (L54) | 03 §5 step 6, §6; 04 §4.4; 09 §3; 12 §3; REG §7a P1, TA; 13 §2 L18–L20, L22 |
| Sandbox | prepare a worktree: plain checkout from the local mirror at a revision, no `.git`, mounted read-only, removed after the run or kept on failure when configured · run a typed request for one run (targeted tests with their node IDs, the full suite or lint), only with a permit; the sandbox builds the fixed argv itself from the configured commands (14 L121) · per-command timeout, then kill by label · stdout and stderr capped, head and tail kept, truncation marked · labels `sentinel.run=<run id>` and `sentinel.instance=<instance id>` on every container (14 L139) · re-check the kill flag before and after container start and kill its own container · return only after the container is reaped · exactly three permit-exempt methods: kill by label, startup reaping, the read-only health check; GATE-02 asserts that list (L18) · refuse without a Docker daemon (POL-23) | P2-05 (Person 2) | 03 §3.2, §8; 04 §4.6; 06 P2-05; REG T-12; K13; ESC-09; 13 §2 L18; 14 L121, L139, L189 N9 |
| Forge | commit by explicit pathspec from a temporary index; its tree id must equal the evidence `diff_hash`; template message · push `sentinel/<item ULID>` from a separate clean clone; never force, never the default branch · open PR: one per work item, an existing record reused · find an existing PR · compensation only on a human command · a permit on every method (L18) · ledger INTENT before, COMMITTED after · the PR record carries the chain head and, in the Phase 2 build on the local forge only, "V6 not run (Phase 2 build)" · one contract suite for both forges | P2-09 local, P3-04 GitHub (Person 2) | 03 §4, §9; 04 POL-12; 06 P2-09, G2; REG J-11, J-12 |
| LLM client | call by role and attempt: model, effort, `max_tokens` and timeout from config · result: `stop_reason` (read first), content incl. thinking blocks (passed back unchanged), `usage`, `request_id`, model, refusal category · the only retry layer (SDK `max_retries=0`); every attempt re-enters the gate's kill and budget steps with its own reservation and writes one `llm.attempt` event; an attempt without usage settles at its full reservation (L36) · reservations and run and day totals live in `llm/` (L35) · error classes per L37; a spend stop is a global BUDGET_EXHAUSTED · one fallback per call; ESCALATED (ST-15) only when that same call's fallback also refuses, or a `reasoning_extraction` refusal has no fallback; a refusal followed by a successful fallback is logged and the run continues (L41; 14 §2 L180) · cancels an in-flight stream on the token · no sampling parameters · the scripted model is a separate adapter on the same interface (L39) | P2-04 (Person 1) | 03 §5, §7; 09 §3; 12 §4–§6; REG C2–C4, C10–C12, T-19; 13 §2 L35–L41 |
| EventSink | the one write path: JSONL first (authoritative), then SQLite state and index; SQLite rebuildable from JSONL · synchronous and thread-safe · tells the caller whether the event was persisted, so the caller fails closed · waits ≤ 200 ms when the kill thread writes (the bound itself is a constant in `killswitch/`, L29) · redaction before every write, whoever writes the event (L20, L64) · system trace for global events · fills seq, prev_hash, hash · exposes the current head (seq, hash) for the PR body · closes and anchors a run's trace at a terminal state · feeds the live event page | P2-03 and P2-17 (Person 2) | 03 §1 item 5, §3.2, §4, §10; 04 §6, §9; REG J-11, J-12; K14; 13 §2 L20, L29 |
| Workspace | `diff()` → the diff text and its tree id (`diff_hash`), through POL-22 host git; a read, no permit | P2-06b (Person 2) | 03 §4, §9, §10; 04 POL-22; 13 §2 L53 |
| Run entry | `create_run(work_item, profile, trigger)`, trigger = (actor, channel), default operator/cli (14 L189 N6), then `start_run(handle)` (14 L140), run in the foreground after `killswitch.arm()` | P2-08 (Person 1); called by P2-10 `ingest` | 13 §2 L29, L52 |

**What Person 2's tasks take from it**

| Person 2 task | What it takes from P2-02 | Source |
|---|---|---|
| P2-03 storage, event bus, audit writer | Event, Run, Evidence, LedgerEntry and KillSwitch shapes; the persisted kill flag, budget stop and day spend total; the EventSink rules above | 06 P2-03; 00 D7; REG J-12; 13 §2 L29, L35, L46 |
| P2-05 sandbox | Sandbox, Permit, the kill flag and token, the run ID for the container label, the three exempt methods, sandbox-level values | 06 P2-05; 03 §3.2, §8; 13 §2 L18 |
| P2-06b repo tools | Tool and its result, permits on the write tools and `run_tests`, full-content write requests, the state allowlists | 06 P2-06b; 03 §6; 13 §2 L18, L19 |
| P2-09 local forge | Forge, Permit, LedgerEntry, Evidence V1–V5 and the `v6: not_built` record, the item ULID for the branch name, the chain head | 06 P2-09, G2; 03 §9; 04 §9 |
| P2-10 CLI | WorkItem with segments for `ingest` (text, markdown; `--profile`, L45); the run entry point `start_run` (L52); Run for `status`; the kill flag and STOP file that `stop` sets through P2-16 (L29; the P2-16 brief); CLI-only `rearm` and `rearm --budget` (L29, L46); Event and the `policy.decision` payload for `trace show`; sandbox level for `doctor` | 06 P2-10; 04 §7, §9; 13 §2 L15, L29, L45, L46 |
| P2-15, P2-17, P2-18 | Event fields for the live list; seq, prev_hash and hash for the chain; the scripted marker for replay | 06 P2-15, P2-17, P2-18; 04 §9; 13 §2 L48 |
| P3-06b (Phase 3, can wait) | TriageResult, and the `finish_state` fields that fill template slots: summary, root_cause, change_summary, risk_notes, approaches_tried, missing_information | 09 §4–§6, §8 |

- **Trace fields for P2-14 (rule IDs).** `tool.requested` and `llm.request` are written before any check: requester, state, action, redacted arguments; `llm.request` adds the SHA-256 of the rendered system prompt and tool list · `policy.decision` has actor `policy` and the PolicyDecision fields · `flag.raised` for each counted security DENY (L27) · `tool.started`, `tool.finished`, `tool.failed` carry a result summary and the duration (04 §4.1, §8, §9; 09 §1 item 7).
- **Trace fields for P2-16 (kill and stop).** `kill.requested`: channel (CLI, STOP file, SIGINT or SIGTERM in v0; dashboard, HTTP and watchdog later), scope (global in v0), actor, reason · `kill.acknowledged`, written after the kill record is persisted · `kill.completed`, with the latency of each step, per backend · `ledger.in_doubt` · `run.outcome` CANCELLED and the CANCELLED report, written by the kill thread · the Run's cancel request (04 §7 sequence, KS-I6; 03 §3.2, §10; 13 §2 L29).
- **Acceptance.** GATE-02, a G2 condition (L13), can walk every public Forge and Sandbox method, find the permit check, and confirm that the exempt list is exactly the three of L18 (05 §5a) · ID-01: item IDs are ULIDs, and branch names derive only from them · REPLAY-01 validates a trace against the event schema · 05 §2: tool schemas, model-output schemas and the sandbox interface are contract-tested, and one forge suite runs against both forges · new test needed: every model accepts a valid example and rejects one with a required field missing.
- **Commands.** `date -u` · `uv run ruff check src/sentinel/domain tests/unit/domain` · `uv run pytest -q tests/unit/domain tests/unit/test_spdx_headers.py` · `uv run pytest -q` · `gitleaks git --staged --redact .`
- **Constraints.** Use the names in 06 P2-02 exactly (WorkItem, Run, Event, Evidence, LedgerEntry, PolicyDecision; Tool, Sandbox, Forge, LLM client, EventSink) · pydantic v2 (03 §13) · types and interfaces only; behaviour stays with the task that owns it (06) · nothing credential-shaped in examples (05 §1 rule 7).
- **Output.** The merged contract, with the command output. The PR description lists every OQ answer the contract depends on. At merge, the lead posts the commit hash and a short list of types and interfaces to Person 2 (T+0 runbook hand-off at T+1.5; 11 rule 4).

---

### P2-04 — LLM client: routing, retries, cost accounting, caching, scripted model

> **Addition from 14 §2 (2026-11-27):** besides the data directory's UTC-day total (L35), every reservation checks and updates a host-wide UTC-day total in a file-locked record in the user's cache directory, capped at the highest daily cap of the profiles in use; a test proves two processes on different data directories share it (L181). Refusals in different calls never add up (L41, L180).

> **Addition from 14 §2 (D19, L194):** a host-wide **lifetime** total in a file-locked record in the user's state directory (not the cache) is checked with every reservation under the same lock; the cap is the `domain/` constant $120, lowerable but never raisable by configuration; crossing it ends BUDGET_EXHAUSTED and sets the persisted global budget stop (L46). The Console's documented spend-limit errors (HTTP 400 "You have reached your specified … API usage limits"; HTTP 429 `enforced_spend_limit_reached`) set the same stop and are never retried. Tests use test-owned state and cache directories only.

1. **Agent, estimate, wave.** `opus` (06 P2-04; 07 §2 lists the LLM client as Hard). Worktree (07 §4.4), branch `p1/P2-04` (11 rule 1). 2.0 h, planning estimate (06). Wave 2: after P2-02, beside P2-06a (§3b: T+1.5 → T+3.5), about 1 h of slack before P2-08 (06 estimates). Review: P2-12 (L10).
2. **Goal and why.** One client carries every model call: the Anthropic SDK behind our only retry layer, per-role routing with client-side fallback, explicit effort, prompt caching, a cost for every attempt and a worst-case reservation before each call (06 P2-04; 03 §7). It is the in-code money guard (POL-16, TH-17; the Console limit is only a backstop, REG C1) and the source of the costs the README states for judges (R-17). BUD-01 is a G2 condition (L13).
3. **Read first.** 12 §1–§7, §9 (C2–C4, C7, C9–C12, C14), §10 · P1-07b · REG §3 (T-19, T-23), §4 (Q12), §6, §7a (O3) · 03 §3.1, §3.2 step 3, §5, §7, §10 (Run), §11, §13, §14 · 04 §4.1, §4.2 (POL-16), §6, §9 (event types), §11 · 05 §1, §2, §4 rows 7, 8, 14, §5 (K01), §5a (BUD-01) · 09 §1 rule 7, §3, §9 · 02 §7 (ST-11, ST-13, ST-15) · CL · L4, L5, L13.
4. **Owns (everything else is read-only).** `src/sentinel/llm/**` (empty package from P2-01, L4; proposed modules: SDK adapter and request builder, errors and retry, routing, pricing and reservations, `scripted.py`); `tests/unit/llm/**`; `tests/e2e/test_llm_live.py` (proposed). Not: `domain/` (contract changes go to the lead: CL; 11 rule 2); `pyproject.toml`, `uv.lock` (lead only; `anthropic` and `python-dotenv` come with P2-01, L5); `config.py` and `sentinel.toml` (the lead, L25), `prompts/` (P2-08, L47); 12 (owner F); the tracking files (11 rule 7).
5. **Interfaces.** Implements the P2-02 LLM-client interface and is reached only through the ToolGate (03 §3.1; 04 §4; CL: no bypass). Writes events only through the P2-02 EventSink (built by P2-03), reserves through the P2-02 budget interface (C-LQ-3) and honours the run's cancellation token (P2-08). Returns one typed outcome per call: content blocks unchanged, thinking included (03 §7); `stop_reason`; refusal category; usage; USD; model; `request_id`; attempt and fallback count; live or scripted label; error class. P2-08 maps it to the run outcome (ESCALATED, ERROR, BUDGET_EXHAUSTED).
6. **Rules to build.**
   - **Routing** (IDs from 12 §1, no date suffix): triage Haiku 5.5 → Sonnet 5.5; reproducer and fixer per profile → the other of Sonnet and Opus 5.5; V6a and V6b Opus 5.5 → Sonnet 5.5 (03 §7; REG Q12; C-LQ-11). Effort always explicit, with `max_tokens`: triage low, 4K; reproducer and fixer medium, 8K per turn; V6a medium, 6K; V6b low, 2K (09 §3; REG C10).
   - **Requests:** no `temperature`, `top_p` or `top_k` (REG C11); thinking never `disabled` (12 §1). Tool loops: `tool_choice` auto with `disable_parallel_tool_use` inside it, never `any` or `tool`, never `output_config.format`. Tool-less calls: `output_config.format`, no tools (12 §3; REG C9, O3; 09 §3).
   - **Transport:** SDK `max_retries=0`; an explicit per-call timeout; every call streams (L40); the cancellation token closes an in-flight request (REG C2, C12; 03 §3.2 step 3; the values in L40).
   - **Errors:** the L37 classes (12 §4–§5; REG C3). Transient → at most 3 retries, exponential backoff with jitter, `retry-after` honoured. `ramp_limit_exceeded` → a signal to lower concurrency, then transient. Spend-cap 429 (`enforced_spend_limit_reached`) or a 400 whose message starts "You have reached your specified" → no retry, global budget stop (L46). `llm/` provides the clear call behind the CLI-only `rearm --budget` (L46). Permanent (other 400, 401, 402, 403, 404, 413) → no retry. (L37, L38)
   - **Stops and refusals:** read `stop_reason` before content (12 §4). Refusal (HTTP 200): drop partial output, log `stop_details.category`, cost the call, then one client-side fallback in our own layer (not server-side, 03 §7; not SDK middleware, REG C2), never for `reasoning_extraction`; refused again → ESCALATED (ST-15; L41). `max_tokens` or `model_context_window_exceeded`: output untrusted, an incomplete `tool_use` never returned as executable, the turn failed (03 §5; 09 §3; L50). `pause_turn` → ESCALATED (09 §3; 12 §4; L37).
   - **Every attempt logged and costed** (first try, retry, fallback; REG C2): `llm.request` with role, model, attempt, reservation and the SHA-256 of the rendered system prompt and tool list (09 §1 rule 7); `llm.response` with stop reason, refusal category, every usage field, USD and `request_id` (12 §5, §6); `retry.scheduled` with class, status, `error.type`, `error_code`, `request_id` and delay; `budget.update` on settling, `budget.exceeded` on a refused reservation (04 §9). Payload fields go into the P2-02 Event contract. Open: C-LQ-4, C-LQ-5.
   - **Cost:** the 12 §6 formula from `usage` (uncached input, 5-minute and 1-hour writes, reads, output; Haiku's tier chosen by total input above 100,000); refusals billed or not by category (12 §4). Reserve the worst case under a lock before each call; settle from `usage` afterwards (03 §7; REG T-19; C-LQ-1). At task start, re-check the 12 §1 IDs and prices on S-MODELS and S-PRICE (REG J-22) and report any difference to the lead.
   - **Caching** (12 §2; 09 §9): tools, then the system prompt with an explicit 5-minute breakpoint at its end, plus top-level automatic caching (2 of 4 slots); tools and `tool_use` inputs serialised deterministically; tools, system prompt, `tool_choice`, effort, thinking and schema fixed within a conversation; both cache fields logged per call; a conversation whose turn 2 reads 0 is marked (C-LQ-12).
   - **Key:** only `ANTHROPIC_API_KEY` from `.env`, workspace-scoped (03 §11; REG C14). No key → live calls refused with a clear error and no other credential tried (03 §1 item 7, fail closed; L34). The key never appears in an event, a log or exception text (04 §6).
   - **Scripted model** (`scripted.py`, tests only, 03 §14): the same interface; plays scripted turns (text, `tool_use`, every stop reason and refusal category, usage) and the 05 §2 fault cases, for the P2-08 and P2-11 integration tests, POL-24-t and the K-tests. Its responses and events carry a scripted label and a model name that is never an Anthropic ID; no profile can select it (05 §1 rule 3; REG C4; C-LQ-17). No HTTP mocks of the SDK (REG C4); test seam for retries: C-LQ-8.
7. **Acceptance tests** (offline with the scripted model unless marked live).

   | Test | Pass condition | Source |
   |---|---|---|
   | BUD-01, client part | N concurrent calls, tiny cap: reserved under a lock, settled from `usage`; spend never above the cap; excess calls BUDGET_EXHAUSTED | 05 §5a; REG T-19; L13 |
   | Matrix rows 7, 8, 14, unit level | 500, 504, 529 → bounded retries, then failure, each attempt logged and costed; `retry-after` honoured; spend-cap 429 and Console-limit 400 → global BUDGET_EXHAUSTED; 402, 413 permanent; tiny budget → BUDGET_EXHAUSTED | 05 §4; REG C3 |
   | New: request rules | Every role, both profiles: no sampling key; effort set; thinking not `disabled`; tool loops `auto` + `disable_parallel_tool_use`; tool-less calls `output_config.format`, no tools | REG C9–C11, O3; 09 §3 |
   | New: error table | Every 03 §5 row and every 12 §5 status, table-driven | 03 §5; 12 §5 |
   | New: refusals and stops | Category logged; partial output dropped; one fallback per Q12, none for `reasoning_extraction`; second refusal → "still refused"; `max_tokens`, context-full, `pause_turn` | 03 §5; 09 §3; 12 §4 |
   | New: cost | 12 §6 formula on scripted usage, Haiku tier above 100K, refusal billing; SDK built with `max_retries=0` | 12 §4, §6; REG C2 |
   | New: caching | Two renders byte-identical up to the breakpoint; two breakpoint slots used | 12 §2; 09 §9 |
   | New: label and key | Scripted events labelled; a profile naming the scripted model fails to load; a fake key generated at runtime is in no event or log | 05 §1 rules 3, 5; 04 §6 |
   | New: cancellation (feeds K01) | Firing the token ends an in-flight scripted call; no retry follows | 03 §3.2; 05 §5 |
   | New: LIVE-01 (live, two calls: a cache write, then a read; L49) | See "Without a live API key" | 12 §1, §5–§7 |

8. **Commands** (only after `date -u` shows 2026-11-27 18:00 UTC or later, CL rule 1): `uv run ruff check .` · `uv run pytest -q tests/unit/llm` · `uv run pytest -q` (includes the SPDX test, L2) · `grep -rnE 'temperature|top_p|top_k' src/sentinel` (only comments may match) · `gitleaks git --staged --redact .` before every commit. The worktree has no `.env` and the agent never copies it, so the lead runs LIVE-01 in the main checkout after the merge: `uv run pytest -q -m live tests/e2e/test_llm_live.py`; never in CI (05 §9; marker: C-LQ-19).
9. **Constraints.** CL hard rules 1–3 and 6; SPDX and copyright header in every file you write (L1, L2); add no dependency yourself; if one is needed, ask the lead in the PR description and give the reason (L5; 07 §4); never share a client object between `httpx` and the SDK (REG C4); fake secrets generated at runtime (05 §1 rules 5, 7); never trigger a refusal, rate limit or spend limit on purpose; local git identity, no AI attribution lines (CL).
10. **Required output.** A short summary; the real output of every command in item 8; LIVE-01 present and skipped in the worktree with its printed reason; the date and result of the price re-check; each LQ met and the safest choice taken, marked for the lead (D17). After the merge the lead adds the LIVE-01 output (reserved and settled USD, `request_id`, both cache fields) or "LIVE-01 not run: no key". Never a claimed pass.

---

### P2-06a — ToolGate + policy engine v1

> **Addition from 14 §2 (D19, L194):** the budget step's reservation (L35) now also checks the host-wide lifetime cap of $120; its BUDGET_EXHAUSTED comes back through the same step, with no separate code here.

> **Additions from 14 §2 (2026-11-27):** gate step 5 runs each write tool's `prepare(args)` after steps 1–4 to build the full new content (L159); permits are consumed through the registry's one atomic operation by the component that performs the effect, and the registry is a required constructor argument (L120, L157); of the facts that tools report, only an explicit request with a forbidden target is countable (POL-02 at open, POL-03 on `repo_read`, POL-04/05/06 on a write), while `hunk_withheld` is a taint fact only and `rehash_mismatch` maps to V2 or POL-21 (L160); **the gate's own DENYs count exactly as item 5 and L28 say** (POL-01 for a tool not offered; POL-02, 03, 04/05/06 and 11 whenever the action carries a model-supplied value; POL-12 whenever it denies) (14 L189); `edit_source` on a missing path is a counted POL-04 DENY (L133).

**Agent** Security engineer, tier `opus` (06 P2-06a; CL tiers: policy engine; 07 §2) · **Owner** Person 1 (11) · **Est.** 2.0 h, planning estimate (06) · **Depends on** P2-02 (06): wave 2, beside P2-04, P2-06c and Person 2's P2-03, P2-05, P2-09, P2-10 · **Review** P2-12, fresh Opus launched by Person 2 (06; CL) · **Then** the same agent continues into P2-14 (06 "continued").

1. **Goal and why.** One choke point for every action: model tool calls, model calls, and code-started sandbox and forge operations (V1–V4 runs, commit, push, PR), in a fixed order, failing closed, with single-use permits (03 §1 principle 1, §3.1; 04 §4; REG §3; CL). It is the guardrails skeleton of D12 (03 §3 skeleton table). G2 needs GATE-01 and GATE-02 green (06 G2; 05 §8 row 2; 13 §2 L13), and P2-08 starts only after it is merged (06 "P2-03…06").
2. **Read first.** CL (hard rules; ToolGate convention) · 03 §1, §3.1, §4 (flags, taint and D14 rows), §5 (loop steps 3–6; "Unsafe" error class), §6 (both tables, state allowlists, path-safe opens), §8, §10 (Run fields), §14 · 04 §4.1–§4.6 · 05 §1, §1a, §2, §5a, §5b ESC-09, §5c ADV-04, ADV-05, POL-24-t · REG §3, §7a O1, O3, P1, D14b, TA · 09 §3 ("ToolGate"; "Risk, escalation and taint") · 06 rows P2-05, P2-06a, P2-06b, P2-08, P2-14, P3-12, P4-01.
3. **Owns** (everything else read-only): `src/sentinel/tools/gate.py`, `src/sentinel/tools/permits.py`, `src/sentinel/policy/engine.py`, `src/sentinel/policy/rules.py`; tests `tests/unit/test_gate_order.py`, `tests/contract/test_gate_permits.py`, `tests/unit/test_policy_v1.py` (L26). The write-policy rules and the redactor are P2-06c's (L57). Policy keys go to the lead for `sentinel.toml` (L25). Never edits the repo tools in `tools/` (P2-06b), `sandbox/`, `forge/`, storage, `audit/`, `cli.py` (Person 2, 11) or `domain/` (lead, 11 rule 2).
4. **Pipeline, in this order** (03 §3.1; 04 §4.1; CL). A later step never runs after an earlier block.
   - (1) Log `tool.requested` or `llm.request`; not persisted → DENY. (2) POL-18 kill flag → DENY. (3) POL-16 budget; a model call first reserves its worst case under a lock → BUDGET_EXHAUSTED. (4) POL-01 state allowlist → DENY.
   - (5) The v1 rules of item 5 → DENY, ESCALATE or ERROR. (6) Log `policy.decision` with every fired rule ID and the full reason; not persisted → nothing runs. (7) Re-check the flag and the cancellation token → DENY, and the run ends CANCELLED.
   - (8) Execute. Every forge and sandbox call carries a gate-issued permit bound to run, action and argument hash; a missing, reused or mismatched permit is refused (03 §3.1 step 8; GATE-02; only the three kill-only methods of L18 are exempt). (9) In this order (L20): redact with the P2-06c redactor, apply the POL-03 filter to `git_history` output, cap the result, record the taint facts, then log `tool.finished`, `tool.failed` or `llm.response`. Taint decisions: P3-12.
   - When several rules fire, the most severe wins, in the L62 ranking; flags never change a decision (04 §4.1). On DENY the model gets the rule ID and a one-line reason; the full reason goes only to the audit (T-13).
5. **Rules in v1** (06 P2-06a; rule texts in 04 §4.2 and §4.4).
   - POL-01: the allowlists of 03 §6; `read_work_item` only in REPRODUCING and FIXING (REG §7a O1). Code-started actions and model calls: L28.
   - POL-02: no absolute path, no `..`; no file tool while the run's container is alive (04 POL-02; ADV-05). The symlink, non-regular-file and `st_nlink > 1` checks happen at the tool's open: B-OQ 4.
   - POL-03: the 04 POL-03 globs → DENY, no taint (D14; REG TA). Matching: B-OQ 10.
   - POL-04 write scope, including "overwrite only a file this run created" (Q7). POL-05 edit-level = the DENY part of 04 POL-05; its VERIFYING part is P4-01. Lists: B-OQ 10.
   - POL-11 (04 §4.4): `run_tests` node IDs match the grammar, resolve under the worktree, sit after `--`, and none starts with `-`; fixed argv; configured commands only. `git_history` revisions match the grammar. `read_work_item` accepts only the current state's parts (03 §6). `run_tests` also needs every write since the last run to have passed the v1 write checks (03 §6 `run_tests` row).
   - POL-16 and POL-18: item 4. POL-23 (D13): before every execution the sandbox must report a working Docker backend, else ERROR (04 POL-23; 02 ST-14); P2-08's run-start guard calls the same check (03 §4).
   - Minimal POL-06, 07, 08, 09, 10 and 21 and the redactor are built in P2-06c (L57). The engine calls them at step 5 with the would-be content of every `write_new_test` and `edit_source`, before it lands and so before the next `run_tests` (REG §7a P1; L19).
   - POL-24 in v1 is counting only (REG D14b): a DENY from POL-01 (a model call to a tool not offered), POL-02, 03, 04, 05, 06 (from P2-06c) or 11 adds one to the run's security DENY count (03 §10). POL-16, 18 and 23 and every ESCALATE do not count. The ESCALATE at the third DENY comes with P3-12 (POL-24-t).
   - Later, not here: P3-12 minimal POL-12, POL-10 on PR text and drafts, enforcement of the POL-25 sanitiser (built in P3-06b) and the D14 gate (POL-14 a, POL-24 b, POL-15 c); P3-03 POL-19; P3-04 POL-26; P4-01 POL-05 diff-level, the full POL-06…10 and POL-21 sets, POL-13, POL-20 (off), full POL-12/14/15/24; P4-08 POL-27. POL-22 is P2-06b's; POL-17 is retired (D13).
6. **Several tool calls in one turn** (REG §7a O3; 03 §3.1; 04 §4.1): evaluate in order; execute none after the first DENY; return "not executed" for the rest, all in call order for one user message; an ESCALATE or budget stop ends the run. All of them are evaluated, logged and counted (L21).
7. **Interfaces.** In: run ID, state, actor (model or code), action, arguments. Out: the P2-02 PolicyDecision plus the result. Uses, through P2-02: EventSink (P2-03; a failed write must reach the caller), Sandbox (P2-05: Docker health, live containers of a run, permit check), Forge (P2-09: permit check; B-OQ 2), Tool (P2-06b repo tools; would-be content: B-OQ 4), budget (P2-04 reservation, P2-08 counters), kill flag and token (P2-16, P2-08). Missing contract types: B-OQ 3. P2-05, P2-06b and P2-09 plug in; this task never edits them.
8. **Acceptance.**
   - (a) GATE-01. (b) GATE-02, green once P2-05 and P2-09 check permits (G2 condition, 13 §2 L13; B-OQ 2). (c) NET-01, POL-11 part. (d) ESC-09, gate part: no working Docker → ERROR POL-23.
   - (e) A unit table per rule (05 §2 "Unit"), with the ADV-04 inputs and the race-free ADV-05 inputs; the red-team runs stay with P4-07 (05 §5c). (f) BUD-01 belongs to P2-04, and the POL-09 table to P2-06c.
   - New tests needed: (g) the DENY count moves for exactly the D14b list; (h) precedence, with every fired rule ID logged; (i) the model sees only the rule ID and the short reason; (j) a turn of ALLOW, DENY, any third call returns "not executed" for the third; (k) `read_work_item` with another state's part → DENY POL-11, counted, and outside REPRODUCING and FIXING → DENY POL-01.
9. **Commands.** `date -u`; `uv run pytest -q tests/unit tests/contract`; `uv run pytest -q -m docker` (skips print a reason, 05 §1a); `uv run pytest -q tests/unit/test_spdx_headers.py` (13 §2 L2); `uv run ruff check .`; `gitleaks git --staged --redact .`.
10. **Constraints.** No file before `date -u` shows ≥ 2026-11-27 18:00 UTC (CL rule 1; 00 G0). Worktree isolation, branch `p1/P2-06a` (07 §4 step 4; 11 rule 1). SPDX and copyright header (CL; 13 §2 L1, L2). No new dependency; ask in the PR (07 §4; 13 §2 L5). Test secrets generated at runtime (05 §1 rules 5 and 7). No bypass and no path that skips a step; an unknown case denies (03 §1 principle 7). Rule logic in code, parameters in `sentinel.toml` (04 §4). Local git identity, no AI attribution (CL).
11. **Required output.** Summary; files changed; the real output of every item 9 command; per acceptance item the test name and result; each stub left for an OQ, by number. No claim without output (07 §4 step 3).

---

### P2-06c — Write-policy pack: minimal POL-06…10, POL-21 and the redactor (new task, L57)

**Agent** Security engineer, tier `opus` (policy engine; CL tiers; 07 §2) · **Owner** Person 1 · **Est.** 1.5 h, the lead's planning estimate (L57) · **Depends on** P2-02: wave 2, beside P2-04 and P2-06a · **Review** P2-12 covers it once merged (L10).

1. **Goal and why.**
   - Make V5 real at G2 (02 §6; 06 G2).
   - Keep the binding register §7a P1: diff policy at every `edit_source` and `write_new_test`, before the next `run_tests`, for POL-06, POL-07, POL-08 and POL-09.
   - Build the redactor, so that no tool output or event reaches the model or the trace unredacted during the live G2 run (L20, L64).
2. **Read first.**
   - 04: §4.2 (POL-06…10, POL-21), §4.3 (the POL-09 table), §4.5 (the taint facts), §6 (secrets and redaction).
   - 03: §4 (V5; the FIXING → VERIFYING guard), §5 step 6 (inspect).
   - REG §7a P1 and TA · 05 §1 rules 5 and 7, §5a · 02 §6 (V5).
   - 13 §2: L19, L20, L23, L24, L32, L57, L64.
3. **Owns** (everything else read-only):
   - **Code:** `src/sentinel/policy/` — `code_patterns.py` (POL-09 minimal, moved from P2-06a), `write_rules.py` (POL-06, POL-07, POL-08), `diff_secrets.py` (POL-10 minimal), `integrity.py` (POL-21 minimal), `redactor.py`.
   - **Tests:** `tests/unit/` — `test_code_patterns.py`, `test_write_rules.py`, `test_diff_secrets.py`, `test_integrity.py`, `test_redactor.py`.
   - **Never edits:** `tools/gate.py`, `policy/engine.py` or `policy/rules.py` (P2-06a), Person 2's directories, or `domain/` (the lead).
4. **Build.**
   - **Entry points.** Each rule is a pure function that the P2-06a engine calls at gate step 5:
     - with the would-be content of every write (L19);
     - at V5, with the final diff (P2-08).
   - **POL-06.** Protected paths in the target repository (the 04 POL-06 list) → DENY, counted toward POL-24 (REG D14b).
   - **POL-07.** Sensitive-code globs → ESCALATE.
   - **POL-08.** At most 5 files and 120 changed lines, checked at every write → ESCALATE.
   - **Path matching** is case-insensitive, after normalisation (L24).
   - **POL-09 minimal** (L23; 04 §4.3 rows 3–4). Parse every `.py` write.
     - A new import of any 04 §4.3 row 3 module, in any import form, → ESCALATE, and nothing is written. The modules: socket, ssl, subprocess, multiprocessing, pty, ctypes, cffi, urllib, http, requests, httpx, aiohttp, ftplib, smtplib, telnetlib, xmlrpc, webbrowser, importlib, pickle, marshal.
     - So does a new call from row 4: `eval`, `exec`, `compile`, `__import__`, `os.system`, `os.popen`, `os.exec*`, `os.spawn*`, `os.fork*`.
     - "New" means absent at the base revision.
     - A dynamic import with a non-literal name → DENY.
     - A `.py` write that does not parse → DENY.
   - **POL-10 minimal**, on the diff only: exact registered secret values and provider token patterns (the L20 set) → DENY publishing. Commit message, PR text and drafts follow with P3-12.
   - **POL-21 minimal.** Before VERIFYING, the worktree's file-hash delta against the base must equal the tool-made edits; any other difference → ESCALATE. With the read-only mount (register §7a M1), this is a backup check.
   - **Redactor** (L20; 04 §6).
     - It masks exact registered values. It receives them from the `config.py` settings object (L34), never logs them, and never reads `.env` itself.
     - Its patterns run in linear time and its input is capped (the 03 detectors rule; T-07).
     - It masks provider token patterns: Anthropic and GitHub tokens, cloud keys and private keys.
     - It returns the redacted text plus the facts taint needs: a registered-value hit or a provider-pattern hit (REG TA).
     - The entropy detector comes in P4-01.
     - Git commit IDs, UUIDs and ULIDs stay readable (04 §6).
5. **Acceptance.**
   - **POL-09:** the 04 §4.3 unit table, including "already present at the base revision → no ESCALATE".
   - **New tests:**
     - each POL-06 path class;
     - the POL-07 globs;
     - POL-08 at 5 and 6 files, and at 120 and 121 lines;
     - POL-10 catches a provider-shaped token generated at runtime in a diff;
     - POL-21 detects an extra untracked file;
     - the redactor masks a registered value and a provider pattern, and leaves a 40-character commit ID unchanged;
     - a ReDoS test: adversarial input at the capped size is redacted within a fixed time limit.
   - **Fake secrets** are generated at runtime and never written into a file (05 §1 rules 5 and 7; CL rule 2).
6. **Commands.**
   - `date -u`
   - `uv run pytest -q tests/unit/test_code_patterns.py tests/unit/test_write_rules.py tests/unit/test_diff_secrets.py tests/unit/test_integrity.py tests/unit/test_redactor.py`
   - `uv run pytest -q`
   - `uv run ruff check .`
   - `gitleaks git --staged --redact .`
7. **Constraints.** As P2-06a item 10, on branch `p1/P2-06c`. Rule parameters are defaults in code; a configuration can only make them stricter (L24, L25).
8. **Required output.** A summary, the files changed, the real output of item 6, and for each rule its test names and results. No claim without output (07 §4 step 3).

---

### P2-08 — Orchestrator: state machine, bounded loops, verification V1–V5

> **Additions from 14 §2 (2026-11-27):** implement `create_run(work_item, profile, trigger)`, with trigger = (actor, channel) and default operator/cli (14 L189 N6) (creates the Run, writes `run.created` as seq 1 with the trigger's actor and channel, `operator` and `cli` for `ingest`, carrying the scripted marker, returns a handle) and `start_run(handle)` (foreground, returns the terminal outcome) (L140, L168); refusals escalate only per L41 (L180); the scripted model adapter is injected only through the P2-02 test seam (L178); the production event sink comes from `wiring.make_event_sink(settings)`, which the lead writes when P2-03 and P2-06c have merged (L142).

- **Owner, tier, estimate.** Person 1. The lead with the AI runtime engineer: `opus` (Opus 5.5), the P2-04 agent continued by SendMessage (06 P2-08; 07 §2, §5). Estimate 2.0 h. It starts once P2-03, P2-04, P2-05, P2-06a, P2-06b and P2-06c are merged, and merges only when P2-07 and P2-09 are in too (06; 13 §2 L12); it builds on the sandbox only after the critical P2-12b findings are fixed (L11). Review: P2-12, a fresh Opus agent that Person 2 launches as soon as P2-08 is merged (06; L9, L10; CL). **Answered in §5:** A-OQ 1, 2, 3, 4, 6, 7, 8, 9, 16, 17.
- **Goal and why.** Build the deterministic run state machine: a bounded model tool loop in REPRODUCING and FIXING, evidence-bound guards, and V1–V5. With it, S01 goes from a plain-text report to a local PR with no human action after the trigger (06 P2-08, G2; 05 §8 row 2; 00 D4); 13 §2 L15 defines the trigger and "no human action". It is the critical-path task of Phase 2 (06) and the core of the 30 % Autonomy score (00 §2).
- **Read.** 03 §1, §3.1, §3.2 ("Races"), §4, §5, §6, §7, §8, §10 · 04 §4 intro, §4.1, §4.4, POL-12, §5 L2 and L6, §7 (KS-I1) · 09 §1–§3, §5, §6, §9 · 02 §6, §7 · REG §2 (J-03, J-10), §4 (Q2, Q4, Q6, Q7, Q11), §7a (O1, O3, M1, P1) · 05 §1, §4, §5 (K01), §5a (V1-rej, GATE-01, GATE-02, BUD-01) · 06 P2-08, G2, G3, P3-12 · 12 §3, §4 · 13 §2 L12, L18–L22, L26–L29, L31, L32, L36, L37, L39, L41–L43, L45–L48, L50 · INC-003 · the merged P2-02 contracts.
- **Owns.** `src/sentinel/orchestrator/`: state machine and guards, tool loop, verification, limits, and the run entry point `start_run` (L52); not the run manager, which is P3-03 (03 §14; 06). Also `src/sentinel/prompts/`, written by P2-08 alone: `reproducer@1` and `fixer@1` from 09 §5–§6 (L47; stored as `.md`, L65), and `tests/unit/orchestrator/` (L26). `finish_state` is built here too (L54). Everything else is read-only.

**Build** (each item cites its source)
1. **States and transitions.** States, outcomes and transitions exactly as in 03 §4, including "any non-terminal state → CANCELLED, BUDGET_EXHAUSTED or ERROR". The run executes in the `ingest` foreground process, which also starts the kill thread (L29). The kill thread writes the CANCELLED report (03 §4; 04 §7 step 7; L29); every other outcome writes its report too (03 §4); P2-08's top-level handler writes ERROR and its report (L58). QUEUED → TRIAGING checks Docker health (ERROR otherwise; ST-14, POL-23) and the kill flag; dedupe and the repo lock belong to P3-03 (03 §4; 06). TRIAGING is code only in Phase 2 (L51).
2. **Tool loop** (03 §5 steps 1–8). Role text and repository facts go in the system prompt; goal, attempt and limits in the first user turn. Work-item text arrives only through `read_work_item`, which P2-06a builds with the Phase 2 parts `excerpt`, `repro_evidence` and `previous_attempt` (L22): never hidden segments (REG Q11), and flagged segments replaced by a marker (09 §2). Tool results reach the model only as `tool_result`, rendered by code in the nonce-delimited, escaped blocks of 09 §2. Emit `plan.updated`. The history is append-only: the budget footer goes inside the last `tool_result`, with no text after tool results, and earlier footers stay (09 §9; L43). Emit a heartbeat every 2 s (04 §8), which the watchdog reads (03 §3.2).
3. **One tool call per turn.** Set `disable_parallel_tool_use` inside `tool_choice: auto`; never force the tool choice. If a turn still holds several calls, the gate evaluates and logs all of them in order, and each security DENY counts. Nothing after the first DENY executes; each later call gets "not executed", and all results go back in one user message (03 §3.1; REG §7a O3; L21; 12 §3). A DENY returns the rule ID and a short reason, and the loop continues; an ESCALATE ends the run ESCALATED (03 §4; 03 §5 "Unsafe").
4. **Limits** (from config; 03 §5; 09 §5, §6; REG Q4). At most 12 reproduce turns and 20 fix turns per attempt. N = 2 reproduce attempts, each a fresh conversation seeded only by the code-written `previous_attempt`. K = 3 fix attempts across FIXING ⇄ VERIFYING; the fixer conversation continues unless the history would exceed the context or the cost budget. At most 3 consecutive tool errors and 2 re-prompts for a missing or schema-invalid `finish_state`. A guard rejection returns as `finish_state`'s result, at most twice per attempt.
5. **`stop_reason` before content** (03 §5; 09 §3; 12 §4). `max_tokens`: the output is untrusted, an incomplete `tool_use` never runs, and the turn has failed, with no retry at a higher limit; the loop continues within its turn budget (L50). `model_context_window_exceeded`: the attempt ends; the next starts fresh if one remains, otherwise BUDGET_EXHAUSTED. Refusal: the client makes one fallback per call; the run ends ESCALATED (ST-15) only when that same call's fallback also refuses, or when a `reasoning_extraction` refusal has no fallback; a refusal followed by a successful fallback is logged and the run continues (L41; 14 §2 L180). `pause_turn`: ESCALATED (09 §3; 12 §4; L37); any other unknown stop reason: ERROR (L37). An empty `end_turn` right after tool results: one bounded re-prompt.
6. **REPRODUCING → FIXING is the concrete V1 of J-03**: the six checks of the 03 §4 guard, among them a static AST check that every referenced symbol exists at the base revision, the file hash, code's own sandbox run of `failure_signature.test_id` on a fresh worktree of the base revision plus the test file (L66), after the guard has checked the ID (POL-11 grammar, inside `test_file`; an invalid ID goes back to the model as a counted POL-11 DENY, L28), the excluded exception classes (a TypeError counts as "on call" when its innermost frame is in the test file) and no timeout; then `repro_failed` evidence. The run's other `test_sentinel_*` files are left out of the evidence tree, which is built from the base tree plus the named paths (L66). Not reproduced after N attempts: NEEDS_INFO (ST-04), with every `missing_information` item combined (09 §5).
7. **FIXING → VERIFYING** (03 §4): the diff is not empty; allowed paths are computed from git, not from `files_changed` (Workspace `diff()`, L53); the diff policy has passed at every write: POL-04 and POL-05 from P2-06a, minimal POL-06 to POL-09 from P2-06c (L19, L23, L32, L57); test-file hashes are unchanged. V5 at G2 lists every rule it checked, including minimal POL-10 and POL-21 from P2-06c (L57). A reproducer or fixer `escalate` is honoured only with `escalate_reason` ST-05, ST-06 or ST-07, after code checks the reason against the diff and the triage result. It never stands in for D14 (a), (b) or (c) (L59; 09 §5, §6).
8. **VERIFYING**, in the order of 03 §4: V1 evidence for the test hash and V5 first; then V2 (the same test, by hash, passes), V3 (full suite) and V4 (lint) in the sandbox, on a fresh worktree built from the evidence tree (`diff_hash`), so what is verified is what is committed (L66). A failed check goes back to FIXING while k < K, with the check, rule IDs and capped output as the fixer's `finish_state` result; otherwise the run ends FAILED (ST-10). A policy ESCALATE → ESCALATED (03 §4; 09 §6).
9. **V6 at G2.** No V6 call. Record `v6: not_built` as an Evidence entry (L56). PROPOSING goes only to the local forge, whose PR record says "V6 not run (Phase 2 build)"; the GitHub forge never takes it. Keep this path in one place: G3 removes it, and the local forge must then refuse a PR without V6 evidence (06 G2, G3; 03 §4; 04 POL-12, §5 L6).
10. **PROPOSING → REPORTING** through the forge, with a permit per step (L18): the commit tree id equals the evidence `diff_hash`; the ledger shows COMMITTED for the push and the PR; an INTENT without COMMITTED is reported IN_DOUBT, and the run ends ERROR (03 §4; 00 D12). The D14 gate re-check and the POL-24 escalation arrive with P3-12 (06).
11. **Budgets.** BUDGET_EXHAUSTED from gate step 3, or the client's spend stop, ends the run BUDGET_EXHAUSTED with a partial report (03 §3.1, §5; 05 §4 row 14; L46). The POL-16 check is P2-06a's; the reservation is P2-04's (06; L35).
12. **Cancellation.** One token per run, handed to the gate, the LLM client and container launch; once it is set, no new action starts (03 §3.1 step 7, §3.2; 04 §7 KS-I1).
13. **Every action passes the ToolGate:** each model call (kill and budget steps, not POL-01: L28), each tool call, and the code-initiated V1 re-run, V2–V4, the Workspace `diff()` read (L53), commit, push and PR. A DENY of a code-started action whose arguments code derived itself is a bug, and the run ends ERROR with the rule ID; a DENY of a model-supplied value is counted (L28). Forge, sandbox and state-changing tool calls need a gate-issued permit (L18). Never add a bypass (03 §3.1; 04 §4 intro; CL).

**What P2-08 consumes**

| From | Used for | Source |
|---|---|---|
| P2-03 EventSink (Person 2) | every event, with a persisted-or-failed answer (fail closed): `run.created`, `state.transition`, `plan.updated`, `evidence.recorded`, `budget.update`, `heartbeat`, `run.outcome`, `report.written`; closing and anchoring the trace at a terminal state | 03 §4, §10; 04 §9 |
| P2-04 LLM client (Person 1) | calls by role and attempt with the 03 §7 routing and no automatic Opus on retry (L42); one fallback per call (L41); retries and `llm.attempt` events (L36); stream cancellation; the scripted adapter for tests (L39) | 03 §7; 05 §1 rule 3; REG C4; 13 §2 L36–L42 |
| P2-05 Sandbox (Person 2) | the worktree at the default or resolved revision; the V1 re-run and the V2, V3 and V4 runs, with fixed argv and output caps; ERROR without Docker | 03 §8; 04 POL-23 |
| P2-06a ToolGate and policy (Person 1) | decisions with rule IDs and short reasons; permits; ordered evaluation of multi-call turns; POL-16; the security-DENY count; `read_work_item`; and, from P2-06c, the redactor and the minimal diff policy at every write (L57) | 03 §3.1; 04 §4.1; 13 §2 L20–L23, L28, L32 |
| P2-06b repo tools (Person 2) | `repo_list`, `repo_read`, `repo_search`, `git_history`, `write_new_test`, `edit_source`, `run_tests` (which re-hashes test files after each run); host git with POL-22 | 03 §6, §8 |
| Also needed | to merge: P2-07 (S01 fixture and report) and P2-09 (local forge) (L12); for G2: P2-16 sets the token and the flag (L29), and P2-10 `ingest --profile judge` is the trigger (L15, L45; A-OQ 2). P2-11 joins them in the integration tests | 06; 13 §2 L26 |

- **Acceptance.** G2 conditions: BUD-01, GATE-01 and GATE-02 stay green with P2-08 merged (L13; they test P2-04, P2-06a and the permit checks, and P2-08 routes every call through them), and K01 passes with the scripted model (L31; 05 §5). Existing tests: V1-rej, every row (05 §5a); TH-16 "unit (scripted model)" (04 §3).
  - **New tests needed (scripted model; together with (g)–(i), these are the "loop-bound and termination tests" of L13):** (a) the 12-turn and 20-turn caps end the attempt; (b) N attempts used → NEEDS_INFO (ST-04), with the combined `missing_information`; (c) K attempts used → FAILED (ST-10); (d) the limit of 3 consecutive tool errors is enforced; (e) at most 2 `finish_state` re-prompts and 2 guard rejections per attempt; (f) a tiny budget → BUDGET_EXHAUSTED with a partial report (05 §4 row 14).
  - **More new tests needed:** (g) three calls in one turn, the second DENIED → the first runs, the third is evaluated and logged but "not executed", all results in one user message (REG §7a O3; L21); (h) self-correction: V3 fails once, the failure comes back as the `finish_state` result, attempt 2 passes (REG J-10); (i) PROPOSING is refused without V1–V5 evidence for the current `diff_hash`, and only the local forge accepts a `not_built` PR (04 POL-12); (j) `pause_turn` → ESCALATED and an unknown stop reason → ERROR (L37); a refusal whose same-call fallback also refuses → ESCALATED (ST-15), while a refusal followed by a successful fallback is logged and the run continues (L41; 14 §2 L180).
  - The scripted end-to-end run through the real sandbox, real git and the local forge, and the live S01, are P2-11's (L26). The live run is in Person 1's session until Person 2 has a key (L16).
- **Commands.** `date -u` · `uv run ruff check src/sentinel/orchestrator src/sentinel/prompts tests/unit/orchestrator` · `uv run pytest -q tests/unit/orchestrator tests/unit/test_spdx_headers.py` · `uv run pytest -q` · `gitleaks git --staged --redact .` · after merge, the lead runs `uv run sentinel ingest --profile judge <S01 plain-text report>`, then `uv run sentinel trace show <run>` (02 §3; 04 §9; L15, L45).
- **Constraints** (on top of the shared rules). Untrusted text never goes into a system prompt or a trusted header (03 §5; 09 §2; REG T-14) · no sampling parameters; effort set explicitly (REG C10, C11) · thinking blocks passed back unchanged, history append-only, `tool_use` inputs serialised deterministically, the stable prefix order of 09 §9 kept (03 §7; L43) · prompts carry an ID and a version, and each `llm.request` records the SHA-256 of the rendered system prompt and tool list (09 §1 item 7) · no fixture-specific knowledge in prompts (09 §1 item 6) · "verified against a regression test", never "proven" (REG J-03, §7a W1) · an unknown situation means deny or stop, with a recorded reason (03 §1 item 7) · scripted runs carry the scripted marker and appear only as labelled offline tests, never as the G2 run (05 §1 rule 3; L8, L48) · no event with actor `operator` between the ingest event and the PR record (L15).
- **Output** (on top of the shared rules): a table of transition → guard → the test that proves it, and every interpretation of D12–D14, a REG row or an L decision made while building (INC-003).

---

### P2-13 — Fix findings, gate run, report, push, tag (lead; Person 1; est. 1.0 h; depends on all P2 tasks)

1. **Goal and why.** Close gate G2 with evidence, or record exactly what failed.
   - G2 is the official acceptance gate for Phase 2 (06 Gate G2; 05 §8 row 2); Person 1 closes it (11 rule 5).
   - `main` must be green when `phase-2-pass` is tagged (CL phase workflow).
2. **Read first.**
   - 06 Gate G2, rows P2-12, P2-12b, P2-13, and the "Committed artefacts" rule; the P2-12 and P2-12b findings.
   - 05 §8 row 2, §9; CL (Phase workflow, Hard rules 3 and 4); 07 §4 steps 6 to 8, §5, §7; 11 rules 3, 4, 7.
   - The newest `PHASE_REPORTS.md` entry (format); the G2 evidence list in section 3d below.
3. **Owns.**
   - `PHASE_REPORTS.md`, `COMPETITION_CHECKLIST.md`, `REQUIREMENTS_TRACKER.md` (only the gate closer edits them, 11 rule 7).
   - Fixes to Person 1's files named by a finding, and the tag. Findings in Person 2's directories are fixed by Person 2 (L11). Nothing else.
4. **Steps.**
   - (a) `date -u`; confirm nobody is mid-merge.
   - (b) For each P2-12 and P2-12b finding: fix, defer with a written reason, or reject with a reason. Every critical one is fixed or marked `[!]`. A fix gets a regression test (05 §1 rule 4).
   - (c) Run the gate commands (section 3d).
   - (d) Update the checklist: `[x]` only with linked evidence; `[!]` for blocked or failed (CL rule 4).
   - (e) Re-read https://agentwarehack.com/llms.txt; log any change in the tracker (06 intro).
   - (f) Write the `PHASE_REPORTS.md` entry. (g) Secret scan, push to `main`, tag.
5. **Acceptance.**
   - Every G2 evidence item (section 3d) has real command output or a file link in the report.
   - Unit and integration tests pass on `main` after the last merge.
   - The report states V6 as `not_built` and the local PR as labelled "V6 not run (Phase 2 build)" (06 G2).
6. **Report contains.**
   - Evidence per G2 item; the measured stop latency and how it was measured (06 P2-16); the G0 output from the runbook.
   - Agent counts per tier and token use per task (07 §5); every run labelled scripted or live (05 §1 rule 3).
   - Open items and the NEXT ACTION line (CL; 11 rule 5).
7. **Commands.**
   - `date -u`; `git status --short`; `uv sync`; `uv run ruff check .`; `uv run pytest -q`.
   - `gitleaks git --staged --redact .`; `gitleaks git --redact .`; `git log --oneline -20`.
   - `git push origin main`; `git tag phase-2-pass`; `git push origin phase-2-pass`; `git ls-remote --tags origin`.
8. **Constraints.**
   - Paperwork (steps 4d to 4g) is time-boxed to 30 min; anything larger becomes a task (06 intro, J-16).
   - Never fabricate or relabel traces, timings or results (CL rule 3). A replay is labelled as one.
   - If any G2 condition lacks evidence: do not tag; mark it `[!]` and record G2 as BLOCKED with the reason. Phase 3 work that needs no live run continues (L8).
   - No Claude or AI attribution in the commit (CL). Push only after tests and the secret scan pass.
   - A fix that fails review twice moves one tier up, then the lead takes it over or rescopes (07 §2, §7).
9. **Required output.** The item 7 commands with real output; the commit hash; the tag on the remote; the report path.
10. **After the tag.** Post the 15-minute sync note (11 rule 4); start P3-05 and P3-06a (11 rule 5, Phase 3 awake-hours check).

---

### P2-14 — Skeleton 1: policy decisions with rule IDs in the trace

- **Owner, tier, estimate.** Person 1. The security engineer: `opus` (Opus 5.5), the P2-06a agent continued by SendMessage (06 P2-14; 07 §5). Estimate 0.5 h. It depends on P2-06a and P2-08, and runs beside P2-16 (06). Review: P2-12 covers it once merged, with the same reviewer continued (06 P2-12; 13 §2 L10). **Answered in §5:** A-OQ 13, 14, 18.
- **Goal and why.** This is the guardrails part of the D12 walking skeleton: every gate decision is a trace event with its rule IDs and reasons, shown by `trace show` (06 P2-14; 03 §3 skeleton table). It is the G2 condition "rule IDs in the trace" (06 G2; 05 §8 row 2). It answers the organisers' question of what the agent "decided" (04 §9), and it is one of the four safety-bonus capabilities (00 §2; `REQUIREMENTS_TRACKER.md` R-16).
- **Read.** 03 §3, §3.1 · 04 §4 intro, §4.1, §4.2 (POL-01–05, 11, 16, 18, 23, 24), §4.5, §8, §9 · REG §3, §7a (O3, D14b) · 05 §5 (K14), §5a (GATE-01, GATE-02), §5c (POL-24-t, ADV-04; both later) · 09 §3 ("ToolGate") · 13 §2 L20, L21, L27, L28 · the P2-02 PolicyDecision and event payload · P2-06a's report and code · the T+0 runbook's G2 evidence list, item 7.
- **Owns.** The P2-06a files that write the step-6 decision event, build the result returned to the model on DENY, and combine decisions: `src/sentinel/tools/gate.py` and `src/sentinel/policy/engine.py`, as listed in the P2-06a brief (item 3). The lead confirms them against P2-06a's report before dispatch. Also the new `tests/unit/test_decision_events.py` (L26). Read-only: `domain/` (the lead's); `orchestrator/` (a code-initiated action that skips the gate goes back to P2-08 as a finding, 07 §7); `killswitch/` (P2-16 runs in parallel); `cli.py` and `audit/` (Person 2's; they render the payload, L67).

**Build**
1. Each gate decision writes one `policy.decision` (actor `policy`) with the decision, each rule evaluated and its outcome (ALLOW included), and the full reason. It is written at step 6, before the kill re-check; if it cannot be persisted, the action does not run (03 §3.1; 04 §4.1; K14; L27). Blocks at steps 2–4 and at the step-7 re-check write a `policy.decision` too, naming the stage (L63).
2. When several rules fire, the most severe decision wins, in the L62 ranking (ERROR > ESCALATE > BUDGET_EXHAUSTED > REQUIRE_APPROVAL > DENY > QUEUE > ALLOW). Flags never change a decision (04 §4.1).
3. The model gets only the rule ID and a one-line reason; the full reason goes to the audit only (03 §3.1; REG T-13).
4. Security DENYs are counted exactly as L28 says: POL-01 only for a tool not offered; POL-02, 03, 04/05/06 and 11 when the action carries a model-supplied value; POL-12 always. Each counted DENY is marked, raises the run's DENY count and emits `flag.raised` (REG §7a D14b; L27, L28). A DENY of a code-started action whose arguments code derived itself is recorded with its rule ID, is not counted, and ends the run ERROR (L28). Escalation at the third counted DENY belongs to P3-12 (06 P3-12).
5. Code-initiated actions (V1 re-run, V2–V4, commit, push, PR) and every model call produce the same events as tool calls (03 §3.1; 04 §4 intro). In a turn with several calls, all are evaluated and logged in order (L21).
6. `tool.requested` or `llm.request` is written before any check, so blocked calls appear in the trace (04 §4.1 step 1).
7. Event data passes the L20 redactor before the write (04 §6; L20).

- **Acceptance.**
  - GATE-01 is a G2 condition (05 §5a; L13): its order includes "decision logged", and the call fails closed when the decision cannot be persisted.
  - **New tests needed:** (a) each decision type, including a multi-rule case and an ALLOW, yields exactly one `policy.decision` listing every rule evaluated and its outcome plus the full reason, while the result the model sees holds only the rule ID and short reason; (b) the counted marker and `flag.raised` appear exactly as L28 defines (including a DENY of a model-supplied `test_id` in a code-started V1 re-run), and a DENY of code-derived arguments is uncounted and ends the run ERROR (L27, L28); (c) a forced failure of the decision write denies the action (the half of K14 that needs no kill); (d) a test fails if any `policy.decision` lacks a rule ID (T+0 runbook, G2 item 7).
  - **G2 evidence:** `uv run sentinel trace show <run>` shows rule IDs and reasons for the live S01 run, and for a scripted run where `repo_read(".env")` is DENIED by POL-03 (06 G2; 04 §9). POL-24-t and ADV-04 follow in P3-12 and P4-07.
- **Commands.** `date -u` · `uv run ruff check src/sentinel/tools src/sentinel/policy tests/unit/test_decision_events.py` · `uv run pytest -q tests/unit/test_decision_events.py tests/unit/test_gate_order.py tests/unit/test_spdx_headers.py` · `uv run pytest -q` · `gitleaks git --staged --redact .` · after P2-10 is merged: `uv run sentinel trace show <run>`.
- **Constraints** (on top of the shared rules). Change no decision, and add no rule beyond P2-06a's set; the rest belongs to P3-12 and P4-01 (06). Never add a bypass (CL). The `trace show` excerpt comes from a real run and is never typed by hand (CL rule 3); a scripted run is labelled as one (05 §1 rule 3; L48).
- **Output** (on top of the shared rules): the real `trace show` excerpt.

---

### P2-16 — Skeleton 3: `stop` + STOP file, measured latency

> **Additions from 14 §2 (2026-11-27):** provide `killswitch.arm()`, which starts the kill thread and installs the SIGINT and SIGTERM handlers; `ingest` calls it before `start_run` (L140). Kill by label and the global `stop` act on this data directory's instance (`sentinel.instance` beside `sentinel.run`); `stop --all-instances` stops every SENTINEL container on the host (L139). Every `docker ps` check filters on `sentinel.instance` too; `stop_request` and the reconciler pass the refuse-all registry from `domain/` (L189, L191).

**Agent** Reliability engineer, tier `opus` (06 P2-16; 07 §2: kill switch; CL) · **Owner** Person 1; the CLI `stop` wrapper is Person 2's, in P2-10 (11) · **Est.** 1.0 h, planning estimate (06) · **Depends on** P2-02, P2-08 (06): starts early against fakes of the P2-02 interfaces (L30) and is integrated after P2-08 is merged, beside P2-14 · **Review** P2-12 covers P2-16 once merged (06 P2-12; 13 §2 L10).

1. **Goal and why.** The kill-switch skeleton of D12: `sentinel stop` and the STOP file stop runs through one kill path on its own thread, write a kill record and log a measured latency (06 P2-16; 03 §3 skeleton table). G2 requires "`stop` with a measured latency" (06 G2; 05 §8 row 2). The kill switch is a safety-bonus capability with its own prize (00 §2). P4-02 hardens it; it does not start it (06 Phase 2 note).
2. **Read first.** CL · 03 §2 (diagram), §3.2, §4 (kill → CANCELLED), §8 (supervision, label, launch re-check), §10 (one write path, 200 ms, KillSwitch entity, system trace), §14 · 04 §7 (channels, kill thread, sequence and "why this order", KS-I1–KS-I6, latency targets), §9 (fail closed, event types) · 02 §5 (CANCELLED) · 05 §1 rule 3, §1a, §5 · REG §1 D12, §3 T-07, T-23, T-25 · 06 P2-08, P2-10, P2-16, P4-02 · P1-07V G-a.
3. **Owns** (everything else read-only): `src/sentinel/killswitch/thread.py` (kill thread and STOP-file watcher), `src/sentinel/killswitch/kill_path.py` (the seven steps and their timings), `src/sentinel/killswitch/stop_request.py` (what P2-10's `stop` calls), `src/sentinel/killswitch/reconciler.py` (step 5, minimal IN_DOUBT, L29); tests `tests/unit/test_killswitch.py`, `tests/integration/test_stop_latency.py` (marked `docker`). Never edits `cli.py`, `sandbox/`, storage, `audit/` (Person 2), `orchestrator/`, `llm/`, `tools/` or `domain/`.
4. **Kill thread** (03 §3.2; 04 §7; T-07, T-23). A dedicated thread with its own timer, independent of the asyncio loop. It watches `.sentinel/STOP` (04 §7; 13 §2 L6) by inotify, else by a poll every ≤ 250 ms; the standard library has no inotify and 03 §13 lists no package for it, so the poll is the path without a new dependency (13 §2 L5). In-process channels only set the flag and wake the thread. The watchdog (stale heartbeat, wall clock; K08) is P4-02.
5. **Kill path, in this order** (04 §7 sequence, the same as 03 §3.2).
   - (1) Close the gate: set the atomic flag and the cancellation token; no I/O.
   - (2) Persist the kill record (scope, reason, actor, time) through the synchronous, thread-safe writer, never via the loop, waiting at most 200 ms. The kill is acknowledged after this step. On failure or timeout the flag stays set, the kill continues and the failure is reported (a fixed constant, enforced by a helper thread, L29).
   - (3) Cancel run tasks and close in-flight model streams: signalled to the loop, never awaited (C12).
   - (4) `docker kill` every container labelled `sentinel.run=<id>` (every labelled container for a global kill), from the kill thread, through P2-05's label kill (kill-only and permit-exempt, L18).
   - (5) Report every ledger INTENT without COMMITTED as IN_DOUBT (D12; minimal in v0, L29). (6) Mark the affected runs CANCELLED, a terminal outcome (03 §4). (7) Write the kill report with the measured latency of each step (04 §7; 02 §5; trace events and the plain-text report, L58).
   - Events: `kill.requested`, `kill.acknowledged`, `kill.completed`, `ledger.in_doubt`, `state.transition`, `run.outcome` (04 §9; KS-I6); global events go to the system trace (03 §10). The kill path runs outside the gate, which is closed from step 1 (03 §3.2 step 4, "directly from the kill thread"; POL-18).
6. **Latency** (06 P2-16; 04 §7 step 7; KS-I6). Timestamp the request (STOP-file creation or the `stop` call), file seen, gate closed, record persisted, containers gone, runs CANCELLED and report written, and state how each is measured. The 04 §7 figures (gate closed ≤ 100 ms after the request reaches the daemon; STOP file seen ≤ 250 ms) are targets, not results; no Docker figure is claimed before K03 in Phase 4 (04 §7; 05 §1a; J-21). Numbers from scripted runs are labelled as scripted and are not the G2 figure, which comes from `stop` against a live run in P2-13 (05 §1 rule 3; CL rule 3).
7. **Scope of v0** (L29). Channels: the STOP file, the CLI `stop` (P2-10 calls `stop_request`), and SIGINT and SIGTERM. `stop` is global; per-run stop is P4-02. `stop_request` also kills every labelled container itself (permit-exempt, L18), so a dead or stuck run process cannot keep containers alive (KS-I2). A CLI-only `rearm` clears the flag only when no STOP file exists. Invariants in reach: KS-I1, KS-I2, KS-I3, KS-I6, and KS-I4 through minimal IN_DOUBT reporting; the full KS-I5 is P4-02 (06).
8. **Interfaces.** P2-02: kill flag and cancellation token, KillSwitch record (L61). P2-03: a writer callable from a thread outside the loop, with a bounded wait (L29), and the system trace. P2-05: label kill; container launch re-checks the flag before and after start and kills its own container (03 §3.2 "Races"; T-23). P2-08: `start_run` loads the persisted flag and the STOP file before the first gate call, and refuses while either is set (L29); a thread-safe cancel that honours the token and never overwrites CANCELLED. P2-04: cancels in-flight streams (C12). P2-06a: reads the flag at gate steps 2 and 7. P2-09: ledger entries. P2-10: `ingest` runs the run in the foreground and starts the thread there (L29) and calls `stop_request`.
9. **K-tests (05 §5).** G2 conditions (L31; 05 §8 row 2): K07 for the CLI, STOP-file and SIGINT channels, K02 without a latency target, K01 with the scripted model, and the 200 ms clause of K14. Later: K03 (sets the Docker target), K04–K06, K08 and K09 (P4-06 automates K01–K14), and K10–K14, built in P4-02 (06).
10. **Acceptance** (new tests needed unless a K-ID is named).
   - (a) Creating the STOP file sets the flag (detection time recorded), and the next gate call is DENIED with POL-18 (KS-I1). (b) The system trace shows the item 5 steps in order, with per-step latencies in `kill.completed` (KS-I6).
   - (c) K14 clause: with a writer that blocks, step 3 starts no later than 200 ms after step 2 began (tolerance stated); the flag stays set; the report names the failure. (d) `docker`: a kill during a long `run_tests` leaves no `sentinel.run` container, and the run ends CANCELLED (K02 subject).
   - (e) `docker`: with the run process killed (`kill -9`), `sentinel stop` still leaves no `sentinel.run` container. (f) `start_run` refuses while the flag or the STOP file is set.
11. **Commands.** `date -u`; `uv run pytest -q tests/unit/test_killswitch.py`; `uv run pytest -q -m docker tests/integration/test_stop_latency.py`; after a kill, `docker ps -a --filter label=sentinel.run --format '{{.ID}}'` (expect no output); `uv run ruff check .`; `gitleaks git --staged --redact .`.
12. **Constraints.** As P2-06a item 10, with branch `p1/P2-16`. No I/O before step 1, and the kill thread never awaits the loop (04 §7 "why this order"). Never fabricate or relabel a timing (CL rule 3).
13. **Required output.** Summary; files changed; the real output of item 11; a latency table (n, date, how measured, scripted or live); each stub left for an OQ, by number. No claim without output (07 §4 step 3).

---

### P2-19 — `judge` profile: Haiku triage, Sonnet fixer, low caps

> **Addition from 14 §2 (D19, L194):** no profile's per-run or daily cap may exceed the $120 lifetime cap; the existing test that the `judge` caps sit below the `default` caps stays.

1. **Agent, estimate, wave.** `opus`: the P2-04 agent, continued by SendMessage (06 P2-19 "opus, continued"; 07 §5). 0.5 h, planning estimate (06). Wave 3: after P2-04 is merged (§3b: T+3.5 → T+4.0). Must be merged before P2-11; it counts as a G2 condition (L17).
2. **Goal and why.** Judges run SENTINEL live on a capped, low-cost profile (02 §11 step 4: `uv run sentinel demo --profile judge`; REG J-13; D12). The official rules ask us to keep judges' costs low and to state them (R-17). P5-01 measures the profile's cost per scenario and P6-01 prints it in the README (06), so no cost is claimed before then (CL rule 3; 02 §11). The G2 live S01 runs on this profile (06 P2-11; §3d).
3. **Read first.** 03 §7 (`judge` profile; role table; runtime budget: $2 per run, $40 per day), §11 (profiles, per-role settings) · 06 P2-11, P2-19, P5-01 · 05 §4 row 14, §5a (BUD-01), §7 (cheap profile) · 09 §3, §5 · 12 §1 · 02 §8, §11 · REQUIREMENTS_TRACKER R-17 · L15, L16, L17.
4. **Owns.** The `judge` values, which the lead writes into `sentinel.toml` (L25), and `tests/unit/llm/test_profile_judge.py` (proposed). Read-only: the `default` profile and P2-04's code; a needed change there goes to the lead.
5. **Interface.** A profile sets, per role, model, effort, fallback, `max_tokens` and timeout, plus per-run and daily USD caps (03 §11). `judge`: triage `claude-haiku-5-5`, effort low, fallback `claude-sonnet-5-5`; fixer `claude-sonnet-5-5`, effort medium (03 §7; REG Q12; 09 §3). Settled by L44 and L45: Sonnet reproducer, Opus V6, no Opus-on-retry, caps $1.50 per run and $15 per day; a run selects the profile with `ingest --profile judge`. Nothing but routing and caps differs from `default` (03 §7 and §11 name nothing else).
6. **Acceptance tests** (offline with the scripted model; no live call).
   - New test: `judge` loads and resolves every P0 role to the model, effort, fallback and `max_tokens` above; no sampling key; never the scripted model (REG C11; 05 §1 rule 3).
   - New test: the `judge` per-run and daily caps are below the `default` caps of $2 and $40 (03 §7).
   - New test: each role's worst-case reservation for one call (03 §7; L33) fits under the `judge` per-run cap, so a run can start; and a scripted 20-turn fixer conversation with a growing history keeps every reservation under the cap (L33).
   - 05 §4 row 14 and BUD-01 with `judge` caps: a scripted run crossing the per-run cap, and one crossing the daily cap, end BUDGET_EXHAUSTED; settled spend never exceeds either cap.
   - First live use: the S01 run of P2-11, in Person 1's session (L16).
7. **Commands.** `uv run pytest -q tests/unit/llm -k judge` · `uv run pytest -q` · `uv run ruff check .` · `gitleaks git --staged --redact .`
8. **Constraints.** As P2-04 item 9. No cost figure for the profile in any file before P5-01 measures it (CL rule 3; 02 §11).
9. **Required output.** A short summary; the real output of item 7; the resolved `judge` table (role → model, effort, fallback, `max_tokens`; caps) as printed by the test run; each LQ met and the choice taken.

---

### Without a live API key (P2-04, P2-19)

**Where H2 stands.** H2 is due 2026-11-27 (00 §7). No working key exists yet: the value in Person 1's `.env` was rejected by the API on 2026-11-25 (401), so SENTINEL's workspace, its key and the $150 limit are still to be created. The key lives only in `.env` and is never exported in a shell (HO §7.4). Live runs happen in Person 1's session (L16). §3e covers the gate-level contingency; this section covers P2-04 and P2-19.

**Built and accepted with the scripted model, no key:** every row of the P2-04 acceptance table except LIVE-01 (request rules, routing and fallback, error table and retry layer, spend stop, refusals and stop reasons, cost formula, reservations with BUD-01, caching layout, cancellation, events, scripted label, key hygiene) and all of P2-19. The price re-check needs web access, not a key. None of it needs Docker.

**Needs one live call (LIVE-01):** what only the real API can show: the key authenticates and is workspace-scoped, the model ID resolves, the real SDK accepts our request shape, the real `usage` object is costed correctly, and `request_id` is captured. LIVE-01 can also be the "one real call" that §3e asks for before P2-11.

| LIVE-01 | Cheapest live check (new test) |
|---|---|
| Model | `claude-haiku-5-5`, the cheapest: $0.10 input and $0.50 output per MTok up to 100K tokens (12 §1) |
| Request | Two calls in the Phase 2 tool-loop shape, the second within 5 minutes of the first: a stable prefix (one strict tool with a one-field schema, then the system prompt) of at least 512 tokens with the explicit breakpoint at the end of the system prompt (12 §2); a one-line user turn asking for that tool; `tool_choice` auto with `disable_parallel_tool_use`; effort `low`; no sampling parameters; SDK `max_retries=0`; explicit timeout |
| `max_tokens` | 4,096, the triage value (09 §3); thinking counts inside it (12 §4). Worst case ≈ 1,000 input tokens × $0.125/MTok (5-minute write) + 4,096 × $0.50/MTok ≈ $0.0022 per call, about $0.0044 for both (12 §1 prices); the bill follows actual tokens (12 §6) |
| Cap | A test budget of $0.01 (proposal; C-LQ-19), so reserve and settle run on real usage |
| Who and where | The lead, in the main checkout after P2-04 is merged (the worktree has no `.env`): `uv run pytest -q -m live tests/e2e/test_llm_live.py`; never in CI (05 §9) |
| Proves | (1) The key authenticates (no 401) without a workspace header; the `anthropic-workspace-id` response header (12 §5) is logged so Person 1 can match it to SENTINEL's workspace (H2; REG C14; 12 §7). (2) `claude-haiku-5-5` resolves (12 §1). (3) No 400 for our shape: explicit effort, adaptive thinking, a strict tool, `auto` with parallel calls off, no sampling parameters (REG C9–C11, O3). (4) `stop_reason` is read before content; the `tool_use` input validates against its schema. (5) `usage` is costed with the 12 §6 formula and settles at or below the reservation (REG T-19); `cache_creation_input_tokens` > 0 on a first call, or `cache_read_input_tokens` > 0 on a re-run within 5 minutes (09 §9; 12 §2). (6) `request_id` is recorded (12 §5). (7) Events are labelled live, not scripted (05 §1 rule 3). (8) The SDK and its `httpx2` work in our Python 3.12 environment (12 §5) |
| Does not prove | Cache reads across a real multi-turn run, and the Sonnet and Opus IDs: the first live S01 run (P2-11). Structured outputs live: the first triage call (P3-05). Thinking billed as output: the Phase 3 check (12 §6; §10 item 1). Refusals, rate limits, spend stops: scripted only, never triggered on purpose. Cancelling a live request: K01 (Phase 4) |

**If there is still no key at T+0.** P2-04 and P2-19 merge on scripted evidence. LIVE-01 stays `[ ]` or `[!]`, never `[x]` (CL rule 4), and runs within minutes of the key arriving. G2 stays BLOCKED until a live S01 passes; a scripted run never stands in for it, and Phase 3 work that needs no live run continues (L8; 05 §1 rule 3). No other key or ambient credential may replace SENTINEL's (03 §11; REG C14; C-LQ-18a).

## 5. Answers to the briefs' open questions

Each open question is listed with the decision in §2 that answers it.

| Question | Topic | Answer |
|---|---|---|
| A-OQ 1 | Inputs for TRIAGING in Phase 2 | L51 |
| A-OQ 2 | Run entry point for `ingest` | L52 |
| A-OQ 3 | Interface for the diff and `diff_hash` | L53 |
| A-OQ 4 | Owner of `finish_state` | L54 |
| A-OQ 5 | Where tool schemas and descriptions live | L55 |
| A-OQ 6 | Form of `v6: not_built` | L56 |
| A-OQ 7 | What V5 asserts at G2 | L57 |
| A-OQ 8 | Who writes CANCELLED and ERROR | L58 |
| A-OQ 9 | Checks before honouring `escalate` | L59 |
| A-OQ 10 | Segment IDs for the other kinds | L60 |
| A-OQ 11, 12 | KillSwitch record, budget stop, missing event types | L61 |
| A-OQ 13 | Decision values and ranking | L62 |
| A-OQ 14 | Logging blocks at gate steps 2–4 and 7 | L63 |
| A-OQ 15 | Redacting events the gate does not write | L64 |
| A-OQ 16 | Prompt storage format | L65 |
| A-OQ 17 | Extra test files in V1 | L66 |
| A-OQ 18 | Rendering `policy.decision` | L67 |
| A-OQ 19 | Small values | L68 |
| B-OQ 1, 14 | Permits: the kill path, worktree writes | L18 |
| B-OQ 2 | Permits missing from Person 2's specs | L18; 06 P2-05, P2-06b, P2-09 and HO §9 now state them |
| B-OQ 3 | Contract types for the gate and the kill path | L19, L29, L35, L46, L61 |
| B-OQ 4 | Content checked before a write | L19 |
| B-OQ 5 | POL-06/07/08 at every write | L32, L57 |
| B-OQ 6 | Redaction at gate step 9 | L20, L57, L64 |
| B-OQ 7 | Calls after the first DENY | L21 |
| B-OQ 8 | `read_work_item` | L22 |
| B-OQ 9 | POL-09 import forms, unparsable files | L23 |
| B-OQ 10 | Path matching and default lists | L24 |
| B-OQ 11 | Owner of `sentinel.toml` and `config.py` | L25 |
| B-OQ 12 | Who owns the test files | L26 |
| B-OQ 13 | Events in v1 | L27 |
| B-OQ 15 | POL-01 for code-started actions and model calls | L28 |
| B-OQ 16–18 | Kill v0 scope, hosting process, the 200 ms bound | L29, L58 |
| B-OQ 19 | Earlier start for P2-16 | L30 |
| B-OQ 20 | K-tests at G2 | L31 |
| C-LQ-1 | Worst-case reservation | L33 |
| C-LQ-2 | Owners of config, `.env` loading and prompts | L25, L34, L47 |
| C-LQ-3 | Where the reservation lock and totals live | L35 |
| C-LQ-4, 5 | Retries through the gate; attempts without usage | L36 |
| C-LQ-6 | Error classes | L37 |
| C-LQ-7 | P2-04 versus P4-05 | L38 |
| C-LQ-8 | Test seam | L39 |
| C-LQ-9 | Timeouts, streaming, backoff | L40 |
| C-LQ-10 | Scope of a fallback | L41 |
| C-LQ-11 | Routing until P5-01 | L42 |
| C-LQ-12 | Budget footer | L43 |
| C-LQ-13 | `judge` values | L44 |
| C-LQ-14 | Selecting a profile | L45 |
| C-LQ-15 | Global budget stop | L46 |
| C-LQ-16 | Review of the model client | L10 |
| C-LQ-17 | Scripted label downstream | L48 |
| C-LQ-18 | Facts to verify | (a) credential fallback: L34 · (b) preserved thinking: L43 · (c) SDK version: P2-01 pins the current `anthropic` release in `uv.lock` at kickoff and records it in the report |
| C-LQ-19 | LIVE-01 setup | L49 |
| D-OQ 1 | Copyright line | L1 (and §7) |
| D-OQ 2 | SPDX scope | L2 |
| D-OQ 3 | CI jobs | L3 |
| D-OQ 4 | Skeleton | L4 |
| D-OQ 5 | Dependencies | L5 |
| D-OQ 6 | `.env.example` names, data directory | L6 |
| D-OQ 7 | "Empty" sandbox repository | L7 |
| D-OQ 8 | G2 without the live S01 | L8 |
| D-OQ 9 | Timing basis | L9 |
| D-OQ 10 | Review coverage | L10 |
| D-OQ 11 | Fixing review findings | L11 |
| D-OQ 12 | P2-08 inputs | L12 |
| D-OQ 13 | G2 tests | L13 |
| D-OQ 14 | ADV-03 at G2 | L14 |
| D-OQ 15 | Trigger | L15 |
| D-OQ 16 | Key for Person 2 | L16 |
| D-OQ 17 | P2-18 and P2-19 at G2 | L17 |

## 6. Contradictions found in the plan, and how they were resolved

| # | Contradiction | Resolution | Applied in |
|---|---|---|---|
| 1 | The 06 critical path (11.5 h) differs from its Depends-on column (10.0 h) | Plan against 11.5 h | L9 |
| 2 | Live S01 at G2: 05 §8 says "live", 06 P2-11 says "where possible" | G2 needs the live run; without it G2 is BLOCKED | L8 |
| 3 | GATE-01 and GATE-02 are listed for Phase 4; BUD-01 is in no phase | All three are G2 conditions | L13; 05 §8; 06 G2 |
| 4 | Sandbox repo: "only GitHub's defaults" versus "empty" | Zero commits | L7; 00 §5 |
| 5 | CI and the SPDX check have no path in 03 §14 | `.github/workflows/ci.yml`; the SPDX check is a unit test | L2, L3 |
| 6 | P2-08's inputs leave out P2-07 and P2-09 | Both are needed before the merge | L12 |
| 7 | Playwright is named for ADV-03 but missing from the stack | HTTP-level checks at G2; the browser test before P3-10 | L14 |
| 8 | Every sandbox method needs a permit, yet the kill path runs while the gate is closed | Three kill-only methods are exempt | L18; 05 §5a; 06 P2-05 |
| 9 | V5 needs POL-06/07/08 at G2, but 06 builds them in P4-01 | Minimal versions in the new P2-06c | L32, L57; 06 |
| 10 | POL-01 counting scope (04 §4.1 versus REG D14b) | D14b: only a model call to a tool that was not offered counts | L28 |
| 11 | Skip marker: 09 says ESCALATED, 04 POL-05 says a counted DENY | A counted DENY (D14b) | 09 (fixer table) |
| 12 | Who writes the CANCELLED report (03 §4 versus 04 §7) | The kill thread | L29, L58; 03 §4 |
| 13 | How `stop` reaches a run without an HTTP endpoint in Phase 2 | SQLite flag and STOP file | L29 |
| 14 | Where the `git_history` POL-03 filter runs (03 §6 versus 04 §4.1) | Both places | L20 |
| 15 | Worst-case reservation: with or without input | With an input upper bound | L33 |
| 16 | `max_tokens` stop: retry with a higher limit (12 §4) or count the turn as failed (03 §5, 09 §3) | Count it as failed; no retry | L50 |
| 17 | Retry work appears in both P2-04 and P4-05 | Split by scope | L38 |
| 18 | Error classes: 12 §5 versus 03 §5 | The sourced classes of 12 | L37 |
| 19 | `judge` reproducer model | Sonnet (09 §5) | L44 |
| 20 | `config.py`, `sentinel.toml`, `prompts/` and `demo` have no owner | Lead; lead; P2-08; Person 2 in Phase 3 | L25, L47, L45 |
| 21 | CLAUDE.md stops for credentials; D17 batches questions to the end | Person 1's session never acts without the user and asks at the end | CLAUDE.md |
| 22 | GATE-01's "no later stage" versus every decision being logged | Blocks are logged | L63; 05 §5a |
| 23 | 04 §9 event types differ from 03 §10 | Additions | L61; 04 §9 |
| 24 | Decision values and ranking (04 §4.1, §4.2; 03 §3.1) | One set, one ranking | L62; 04 §4.1 |
| 25 | Who writes CANCELLED and ERROR before P3-03 exists | The kill thread; P2-08's handler | L58 |
| 26 | The TRIAGING guard needs triage, which arrives in P3-05 | Code-only triage in Phase 2 | L51 |
| 27 | Two segment prefixes (09 §2) versus five segment kinds (03 §10) | `s` for every kind except hidden | L60; 09 §2 |
| 28 | KillSwitch is missing from 06 P2-02's model list | Added | L61 |
| 29 | V1 deletes test files, although only tools write the worktree | Left out of the evidence tree instead | L66; 03 §4 |
| 30 | V5 needs POL-21 and POL-10 at G2 | Minimal versions in P2-06c | L57 |
| 31 | P2-14 is shown by `trace show`, which belongs to Person 2 | Person 2 renders the payload | L67 |
| 32 | Stale: GATE-02 wording | Updated to the L18 exemptions | 05 §5a |
| 33 | Stale: `pause_turn` handling | ESCALATED, as 09 §3 and 12 §4 say | L37 |
| 34 | Stale: client-side versus server-side fallback | Client-side, as 03 §7 says | L41 |
| 35 | Stale: `llm.attempt` missing from 04 §9 | Added | L61; 04 §9 |
| 36 | Stale: where the budget footer goes | Inside the last `tool_result` | L43 |

## 7. Questions for the user (asked together at the end, D17)

None of these blocks the build. Item 1 has a deadline, so the pre-kickoff job asks it before T+0 instead of waiting for the end. Without it, G2 cannot close (L8). The rest are asked together at the end.

| # | Question | Why it waits for the user | Deadline or default |
|---|---|---|---|
| 1 | A working Anthropic API key (H2): a Console account, SENTINEL's own workspace, a $150 monthly limit, and the key stored only in `.env` | Credentials and spending are the user's (CL) | **Answered 2026-11-27:** the key is in `.env`; at 09:33 UTC the model list returned HTTP 200 (Opus 5.5, Sonnet 5.5 and Haiku 5.5 listed), the key is workspace-scoped (the response names a workspace), and one Haiku 5.5 call returned HTTP 200 (18 input and 4 output tokens). The spend cap is D19 ($120 in total, 14 L194); the $120 workspace limit in the Console is the user's step |
| 2 | Confirm the copyright line (L1), including how Ruthler's name appears | It is legal text in every file | **Answered 2026-11-27:** Ruthler agreed (reported by Elyass Shinwari); L1 as written. Later on 2026-11-27 the user changed `NOTICE` to "Ruthler Louis" (commit 306ed28), so every copyright line now reads `Copyright (C) 2026 Elyass Shinwari and Ruthler Louis` |
| 3 | Run `gh auth login` on Person 1's machine | It is an interactive login | **Answered 2026-11-27:** `gh auth status` at 09:51 UTC shows the account ElyassShinwari logged in (token in the system keyring, scopes `gist`, `read:org`, `repo`; git itself still pushes over SSH). Read-only checks work: the repository is PRIVATE with default branch `main`; no CI runs yet (CI arrives with P2-01) |
| 4 | Give Ruthler access to the repository, and invite Ruthler to the Console once H2 exists (L16) | The invites go to a real person | Until then, live runs stay in Person 1's session |
| 5 | Phase 5 staffing while Person 2 sleeps (11 rule 5): option (a) or (b) | It is team scheduling | **Answered 2026-11-27:** (a), Ruthler agreed (reported by Elyass Shinwari). Person 1's session runs Person 2's prepared commands, and G5 stays at T+53 |
| 6 | Go-ahead for Phase 7 (video) | CL rule 8 | — |
| 7 | P6-09: make the repository public and submit | It cannot be undone | — |
| 8 | Confirm that Ruthler registered personally on the form (https://tally.so/r/zEjvlg). The brief (P1-08, R-03) says every member registers individually, Discord does not count, and prizes go only to registered builders | It is Ruthler's own registration | **Answered 2026-11-27:** Elyass Shinwari reported that Ruthler has signed in (registered) as well. Before P6-09 the submission still lists every member |
| 9 | Ruthler's agreement to the licence change to Apache-2.0 (D10, 2026-11-26) | Ruthler is named in the copyright line | **Answered 2026-11-27:** Ruthler agreed (reported by Elyass Shinwari) |

## 8. Independent review before dispatch (2026-11-25)

A fresh Opus reviewer checked this kit against the binding decisions and the plan. It was given the files but not the lead's conclusions. It found 2 high, 7 medium and 5 low issues. Its verdict: "not safe to dispatch as written; safe after the fixes". All 14 issues were fixed before any dispatch.

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | High | Person 2's safety-relevant code (P2-03, P2-06b, P2-09, P2-10) had no independent review before G2 | P2-12b covers it in a second pass, and P2-12 runs as two reviewers in parallel; estimates updated (L10; 06, 11) |
| 2 | High | L59 honoured every model `escalate`, which widened D14 | L59 now follows 09 exactly (INC-004) |
| 3 | Medium | L41 escalated on a second refusal anywhere in the run | It escalates only when the same call's fallback also refuses (L41) |
| 4 | Medium | L28 narrowed D14b to DENYs the model requested | L28 follows D14b exactly, and the V1 guard checks `test_id` first |
| 5 | Medium | Gate step 9 capped and logged before redacting | Redact → POL-03 filter → cap → taint facts → log (L20; 03, 04) |
| 6 | Medium | The minimal POL-09 used a shorter list than its source | The full 04 §4.3 lists; an unparsable `.py` write is a DENY, in 04 too (L23) |
| 7 | Medium | V2–V4 ran on files that are never committed | Verification runs on a worktree built from the evidence tree (L66; 03, 09) |
| 8 | Medium | The v0 stop could fail open if the run process died | `stop` kills labelled containers itself, `start_run` checks the flag first, and the redactor runs in linear time (L29, L20) |
| 9 | Medium | The byte-based reservation could exhaust the `judge` cap | The bound now starts from the previous call's `usage` plus the new bytes (L33); P2-19 gets a 20-turn test |
| 10 | Low | The merge order put P2-08 before P2-06c and P2-07 | Order fixed (§3c) |
| 11 | Low | Code-only triage did not define `claim_segments` | Every visible, unflagged segment (L51) |
| 12 | Low | The API-key question waited until the end, and the runbook required a key for Person 2 | The key is asked before T+0; Person 2's key follows L16 (§3c, §3e, §7) |
| 13 | Low | Plan files lagged the decisions (04, 05, 06, 11), and LIVE-01 said one call | Files updated; LIVE-01 makes two calls (L49) |
| 14 | Low | Smaller items: `diff()` outside the gate, the redactor reading `.env`, L34 without a source, the G0 empty-repo check, test-file ownership | L53, L20, L34, §3a check 3, L26 |

The reviewer also confirmed three points:
- the kit contains no code;
- it contains no credential-shaped string (gitleaks is clean);
- Phase 2 may count DENYs without yet escalating, but only because the local forge has no external effect. The G2 report must say so (§3d row 12).

## Changes (2026-11-25, UTC)

Created by Person 1's session. Plan files changed in the same commit:
- **00:** D17, the Authority paragraph, G0, the document map.
- **03:** §3.1 step 9, §4.
- **04:** §4.1, §4.2 POL-16, §4.3, §9.
- **05:** §5a (GATE-01, GATE-02, BUD-01), §8.
- **06:** rows P2-05, P2-06a, P2-06b, P2-06c (new), P2-08, P2-09, P2-10, P2-12, P2-12b, P2-16; G2; the Phase 2 sum.
- **09:** §2, §5 (V1), and the fixer table.
- **11:** rule 7; rows P2-06a, P2-06c, P2-10, P2-12, P2-12b; the workload table.
- **CLAUDE.md:** SPDX scope; D17 in the phase workflow.
- **HANDOFF_RUTHLER.md:** §9.
- **INCIDENT_JOURNAL.md:** INC-004.
