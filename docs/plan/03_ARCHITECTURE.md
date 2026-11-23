# 03 — Architecture

## 1. Principles
1. **One choke point.** Every action — requested by the model or started by code — passes the **ToolGate**: kill check → budget → state allowlist → policy → audit → execute → audit.
2. **Models propose, code disposes.** External and irreversible actions (push, PR, outbox) are executed by deterministic code from validated state, never as a model tool call.
3. **Untrusted by default.** Intake content, repository content and tool output are data. They can never change permissions.
4. **Evidence-bound transitions.** A state change requires recorded evidence; e.g. PROPOSING requires V1–V6 for the *current* diff hash.
5. **Everything is an event.** Audit trail, live monitor and reports are views over one event stream.
6. **Bounded everything.** Steps, tool calls, wall time, tokens, dollars, retries, input and output sizes.
7. **Fail closed.** An unknown situation means deny or stop — with a recorded reason.

## 2. Component diagram
```
 Triggers: inbox folder · sentinel ingest · GitHub issues · (P1) local CI · (P1) GitHub Actions
     │
     ▼
 ┌────────────────────────┐          ┌──────────────────────────────────┐
 │ Intake & Normaliser    │─────────►│ SQLite (WAL)                     │
 │ per-format adapters    │          │ work items · runs · evidence     │
 │ hidden-content split   │          │ ledger · kill switch · keys      │
 │ injection signals      │          └────────────────▲─────────────────┘
 └───────────┬────────────┘                           │
             ▼ WorkItem                               │
 ┌────────────────────────┐   Kill switch: CLI · dashboard · API · signal · STOP file
 │ Run Manager            │◄──────────────────────────┤
 │ queue · dedupe · locks │                           │
 │ budgets · watchdog     │                           │
 └───────────┬────────────┘                           │
             ▼                                        │
 ┌──────────────────────────────────────────────────────────────────────┐
 │ Orchestrator — run state machine                                     │
 │ TRIAGING → REPRODUCING → FIXING ⇄ VERIFYING → PROPOSING → REPORTING  │
 │ bounded model loop per state: observe → plan → tool → inspect        │
 └───────────┬───────────────────────────────────────────────▲──────────┘
             ▼ every action                                  │ result
 ┌───────────────────────────────────────────────────────────┴──────────┐
 │ ToolGate:  kill → budget → state allowlist → Policy Engine → audit   │
 └──────┬────────────────┬──────────────────┬──────────────────┬────────┘
        ▼                ▼                  ▼                  ▼
   Repo tools       Sandbox runner     Forge (code only)   LLM client
   worktree only    Docker, no network  local bare remote  Anthropic SDK
                    or local restricted or GitHub PR       retries · cost
        └────────────────┴───────── events ─┴──────────────────┘
                                    ▼
             Event bus ─► Audit trail (hash-chained JSONL + blobs)
                       ─► Live monitor (SSE dashboard · terminal watch)
                       ─► Reports (PR body · reply draft · run report)
```

## 3. Components
| Component | Responsibility |
|---|---|
| Intake & Normaliser | One adapter per format/channel → `WorkItem`; hidden-content split; injection signals; parse warnings; size caps; idempotency key |
| Run Manager | Queue, dedupe, per-repo lock, global concurrency, budgets, heartbeat watchdog, crash recovery (INTERRUPTED) |
| Orchestrator | Run state machine; bounded model loop per state; transition guards; verification step |
| ToolGate | Single entry point for every action, in the fixed order kill → budget → allowlist → policy → audit |
| Policy Engine | Deterministic rules (POL-xx, `04_SAFETY_DESIGN.md` §4) from code + `sentinel.toml`; decisions ALLOW / DENY / ESCALATE / REQUIRE_APPROVAL with rule ID and reason |
| Sandbox | Docker (no network) or restricted local subprocess; per-run worktree; process-group supervision; output caps |
| Repo tools | Read, list, search, history; write a new test; edit source; run tests |
| Forge | Local bare remote + PR records, or GitHub; push branch, open PR, find existing PR; compensation only on a human command |
| LLM client | Anthropic SDK; model routing; retries; refusal fallback; prompt caching; token and cost accounting |
| Kill Switch | Channels → persisted flag → cancellation → process termination → ledger reconciliation → kill report |
| Ledger | Intent / committed / failed / in-doubt record of every external side effect |
| Audit | Hash-chained JSONL per run, blobs holding the exact model input/output, renderers, `verify` |
| Monitor | FastAPI + SSE + static dashboard; terminal `watch` |
| CLI | `doctor`, `demo`, `serve`, `ingest`, `status`, `watch`, `stop`, `rearm`, `trace`, `trap`, `drill`, `replay`, `eval` |

## 4. Run state machine
```
 trigger ─► QUEUED ──(duplicate)──────────────────────────────────────────► NO_ACTION
              │
              ▼
           TRIAGING ──(not a bug · out of scope · spam)──────────────────► NO_ACTION
              │     ──(missing or broken information)────────────────────► NEEDS_INFO
              │     ──(conflict · sensitive · unsafe request)────────────► ESCALATED
              ▼
         REPRODUCING ──(not reproduced after N tries)────────────────────► NEEDS_INFO
              │      ──(CI item passes on rerun: flaky / infrastructure)─► NO_ACTION
              ▼
            FIXING ◄──(a check failed, attempts < K)──┐
              │                                        │
              ▼                                        │
           VERIFYING ─────────────────────────────────┘
              │      ──(K attempts used)──────────────────────────────────► FAILED
              │      ──(policy escalation)────────────────────────────────► ESCALATED
              ▼ V1–V6 pass
           PROPOSING ──(forge error after retries)────────────────────────► ERROR
              ▼
           REPORTING ─────────────────────────────────────────────────────► FIXED

 From any non-terminal state:  kill switch ► CANCELLED · budget ► BUDGET_EXHAUSTED
                               unrecoverable fault ► ERROR · process died ► INTERRUPTED (at restart)
 Every outcome writes a report: model-path stops via REPORTING; CANCELLED, ERROR and
 INTERRUPTED via the run manager.
```

| Transition | Guard enforced in code |
|---|---|
| QUEUED → TRIAGING | Work item normalised; not a duplicate; repo lock acquired; kill switch not engaged |
| TRIAGING → REPRODUCING | Triage output schema-valid; repo identified and allowlisted; no stop condition ST-01…ST-09 |
| REPRODUCING → FIXING | Evidence `repro_failed`: a new test file (hash recorded) fails on the original code with an assertion or exception matching the report — not an import, syntax or collection error |
| FIXING → VERIFYING | Diff is non-empty; only allowed paths changed |
| VERIFYING → FIXING | A check failed and attempts < K; failure details fed back to the model |
| VERIFYING → PROPOSING | Evidence V1–V6 recorded for the current diff hash |
| PROPOSING → REPORTING | Ledger entries COMMITTED for push and PR (any IN_DOUBT entry reconciled) |
| any → terminal | Reason and report persisted; trace closed |

## 5. The agent loop inside a state
TRIAGING, REPRODUCING and FIXING run a bounded model loop:
1. **Observe** — context = state goal, structured work-item summary, delimited untrusted excerpts, recent tool results (redacted, capped), remaining budget.
2. **Plan** — the model states or updates a short plan (event `plan.updated`).
3. **Select tool** — a tool call from the state's allowlist (strict schemas).
4. **Policy check** — ToolGate: kill → budget → allowlist → rules.
5. **Execute** — in the worktree or the sandbox, with a per-tool timeout.
6. **Inspect** — classify the result (ok, recoverable error, permanent error, unsafe); redact; cap size.
7. **Update state** — persist events, evidence and budget usage; heartbeat.
8. **Continue, recover or stop** — the model continues, or calls `finish_state` with a structured result. Code validates the result and the transition guard; a failed guard is fed back as an error (bounded), never ignored.

Limits per state (initial values, tuned in Phase 3): reproduce ≤ 12 turns, fix ≤ 20 turns, ≤ 3 consecutive tool errors, ≤ 2 re-prompts for a missing `finish_state`. VERIFYING, PROPOSING and REPORTING use deterministic code and tool-less model calls only.

**Error classes**
| Class | Examples | Handling |
|---|---|---|
| Transient | 429, 5xx, timeouts, connection resets | Exponential backoff with jitter, at most 3 retries, respecting `retry-after`; then ERROR |
| Permanent | 400, 401, 403, 404, schema errors | No retry; recorded; ERROR or fed back to the model |
| Invalid model output | Bad JSON, missing `finish_state`, schema violation | Re-prompt with the validation error, at most 2 times |
| Refusal | `stop_reason: refusal` | One fallback model attempt; then ESCALATED |
| Unsafe | Policy DENY / ESCALATE | DENY → the model is told why and the loop continues; ESCALATE → stop |
| Budget | A limit is reached | BUDGET_EXHAUSTED |
| Cancelled | Kill switch | CANCELLED |

## 6. Tool catalogue
| Model tool | Purpose | States | Side effect | Key checks | Timeout |
|---|---|---|---|---|---|
| `repo_list` | List a directory | TRIAGING, REPRODUCING, FIXING | none | POL-02 | 5 s |
| `repo_read` | Read a file (line range) | same | none | POL-02, POL-03, size cap, redaction | 5 s |
| `repo_search` | Text search | same | none | POL-02, result cap | 10 s |
| `git_history` | Recent commits; show one commit | same | none | read-only | 10 s |
| `write_new_test` | Create a new regression test file | REPRODUCING | worktree write | POL-04 | 5 s |
| `edit_source` | Replace text in an existing source file | FIXING | worktree write | POL-04 to POL-08 | 5 s |
| `run_tests` | Run the configured test command on selected tests | REPRODUCING, FIXING | sandbox process | POL-11, POL-17, output cap | 120 s |
| `finish_state` | End the state with a structured result | all model states | none | schema + transition guard | — |

| Code-only operation | State | Side effect | Key checks |
|---|---|---|---|
| Full suite, lint, diff policy, secret scan, security review | VERIFYING | sandbox process; tool-less model call | V1–V6 |
| Commit, push branch, open PR, find existing PR | PROPOSING | external | POL-12, ledger |
| Write reply / clarification draft | REPORTING | local file | POL-13, POL-10 |

There is deliberately **no** shell tool, network tool, secret-reading tool, branch-deletion tool or merge tool.

## 7. Models, prompting and cost
| Role | Default model | Effort | Tools | Output |
|---|---|---|---|---|
| Intake triage and extraction | `claude-haiku-5-5` | low | none | Structured JSON (`output_config.format`) |
| Reproducer / fixer | `claude-opus-5-5`, **or** `claude-sonnet-5-5` with Opus on retry — decided by Phase 5 measurement | medium | per-state allowlist | Tool calls + `finish_state` |
| Security reviewer | `claude-opus-5-5`, fresh context; sees the diff and the structured triage summary, not the raw report | medium | none | Structured findings |
| Reporter (PR body, reply drafts) | `claude-sonnet-5-5` | low | none | Structured text |
| Injection classifier (P1) | `claude-haiku-5-5` | low | none | Structured |

**API notes — re-verify against the SDK docs at Phase 2 start** (Claude API reference, cached 2026-11-03):
- Adaptive thinking; depth is set with `output_config.effort`. Opus 5.5 defaults to `medium`, so effort is always set explicitly.
- Forced `tool_choice` (`any` / `tool`) returns 400 on Opus 5.5 and Sonnet 5.5 → use `auto`, strict tool schemas, a `finish_state` tool and bounded re-prompts; structured outputs for JSON-only steps.
- Check `stop_reason` before reading content: handle `refusal` (server-side fallbacks; otherwise ESCALATED) and `max_tokens`.
- Pass thinking blocks back unchanged; keep message history append-only.
- Prompt caching: stable tools and system prompt first, volatile content last; verify `cache_read_input_tokens` > 0.
- Typed errors: rate limit → back off (respect `retry-after`); 5xx, connection, timeout → bounded retry; other 4xx → no retry.
- Untrusted content only inside tool results or clearly delimited data blocks; operator guidance only in the system prompt.

**Prices** per million tokens, input / output (Claude API reference cached 2026-11-03 — re-check the official pricing page before quoting in the README): Haiku 5.5 $0.10 / $0.50 (prompts ≤ 100K tokens); Sonnet 5.5 $2 / $10 (cache read $0.10); Opus 5.5 $4 / $20 (cache read $0.20); Fable 5.2 $8 / $40 (cache read $0.20).

**Per-run estimate (planning only — replaced by Phase 5 measurements).** About 20 model turns × ~25K prompt tokens with ~80 % cache hits, plus ~16K output tokens → Opus 5.5 ≈ $0.80, Sonnet 5.5 ≈ $0.40; triage ≈ $0.002; security review ≈ $0.05. Planning range: $0.20–$2.00 per run.

**Runtime API budget (needs team approval).** ≈ 60 development runs + ≈ 60 measurement runs + Trap Pack + demo takes ≈ $100–$150. Proposal: a hard $150 limit in the Anthropic console; configured caps of $2 per run and $40 per day.

## 8. Sandbox
- **Worktree per run:** `git worktree` from a local mirror of the target repo at the target revision, inside the run's temp directory; removed afterwards (kept on failure when configured).
- **Docker backend (default when Docker is available):** pinned image with Python, pytest and ruff (built on first use). One container per command: networking off, read-only root, worktree mounted read-write, tmpfs `/tmp`, non-root user, all capabilities dropped, no-new-privileges, pids/memory/CPU limits. `docker kill` on cancel.
- **Local backend (trusted, allowlisted repos only — e.g. the bundled fixtures):** no shell; new session and process group; environment allowlist (no credentials); resource limits (CPU time, memory, file size, open files, processes); timeout → SIGTERM to the group → 2 s grace → SIGKILL; output capped (head and tail kept, truncation marked).
- **POL-17:** an untrusted repository never runs outside Docker.
- **No dependency installation at run time in v1:** the target repo must work with the image's toolchain (documented limitation; removes a supply-chain path).

## 9. Forge — where fixes are proposed
| | Local forge (judges, default) | GitHub forge (demo) |
|---|---|---|
| Remote | Bare git repo in the data directory | Allowlisted sandbox repository |
| Push | Branch `sentinel/<item-id>` | Same; never the default branch; never forced |
| Pull request | JSON + Markdown record, shown in the dashboard | REST API pull request; never merged |
| Idempotency | One PR per work item; an existing record is reused | Look up an existing PR for the branch before creating one |
| Credentials | None | Fine-grained token for that one repository |
| Compensation | Delete the branch / close the record (human command) | Close the PR / delete the branch (human command) |

## 10. Data model and storage
| Entity | Key fields |
|---|---|
| WorkItem | id, channel, source_ref, received_at, content_hash, idempotency_key, claimed_sender, subject, visible_text, hidden_segments, attachments, parse_warnings, injection_signals, repo_id, raw_path |
| Run | id, work_item_id, state, outcome, reason, attempts, budget limits and usage (steps, tool calls, tokens, USD, wall time), models, sandbox kind, timestamps, heartbeat_at, cancel request (at, by, reason) |
| Evidence | run_id, kind (repro_failed, repro_passed, suite_passed, lint_passed, policy_passed, review_passed), test_file_hash, diff_hash, command, exit_code, output_ref, ts |
| LedgerEntry | run_id, action (push_branch, open_pr, write_reply_draft), target, idempotency_key, status (INTENT, COMMITTED, FAILED, IN_DOUBT, COMPENSATED), external_ref, timestamps |
| KillSwitch | scope (global or run), engaged, reason, actor, engaged_at, rearmed_at, rearmed_by |
| Approval (P1) | run_id, action, requested_at, decision, decided_by, decided_at |
| Event | See `04_SAFETY_DESIGN.md` §9 |

Storage: SQLite (WAL, foreign keys, busy timeout) plus JSONL traces and blobs in the data directory `.sentinel/`. Selected real traces are copied into `traces/` for the submission.

## 11. Configuration
- **`.env`** (never committed): `ANTHROPIC_API_KEY` (live runs), `GITHUB_TOKEN` (GitHub mode only), `SENTINEL_DASHBOARD_TOKEN` (generated if empty).
- **`sentinel.toml`** (committed defaults): repositories (id, path or URL, default branch, test and lint commands, trust level), budgets, model and effort per role, policy parameters (sensitive and protected globs, diff limits, allowlists), intake (inbox path, poll intervals), forge (local or GitHub), monitor (host, port).

## 12. Local interfaces
- HTTP on 127.0.0.1 only: list runs, run detail, per-run event stream (SSE), kill, rearm, approve (P1). Every state-changing endpoint requires the session token and passes Host-header and Origin checks (`04_SAFETY_DESIGN.md` T14).
- The static dashboard page is served by the same app.

## 13. Technology stack and languages
| Layer | Choice | Why | Rejected alternatives |
|---|---|---|---|
| Language | **Python 3.12** (supports ≥ 3.11) | Best LLM/agent ecosystem; asyncio and subprocess control; readable for judges and the team | TypeScript (weaker process-group control for this job); Go/Rust (slower to build in 72 h) |
| Packaging | **uv** + `pyproject.toml` + `uv.lock` | Installs Python and locked dependencies in about a minute — key for the 15-minute setup | pip + venv (slower, less reproducible); Poetry |
| LLM SDK | **anthropic** (official) | Typed errors, streaming, caching, thinking, refusal handling | Raw HTTP; framework wrappers |
| Agent framework | **None** — own state machine + manual tool loop | One choke point for policy, kill switch and audit; explainable; fewer dependencies | LangGraph, CrewAI (extra abstraction exactly where we need control); Claude Agent SDK (ships broad built-in tools such as a shell — the wrong default for least privilege); Managed Agents (loop and sandbox run remotely, but our guardrails and kill switch must run in our process and judges must run it locally) |
| Validation | **pydantic v2** | Schemas for events, tool arguments and model outputs | dataclasses (no validation) |
| Web / API | **FastAPI + uvicorn**, Server-Sent Events | Small, async; SSE is enough for a live monitor | Flask (sync); WebSockets (unnecessary) |
| Frontend | **One static HTML page**, vanilla JS | Zero build step for judges | React/Vite (a toolchain judges must install) |
| CLI / TUI | **Typer + Rich** | Clean CLI and live terminal view | argparse (more code) |
| HTTP client | **httpx** | Async, timeouts, cancellable | requests (sync) |
| Parsing | Stdlib `email`; **beautifulsoup4** (stdlib `html.parser`); **pypdf**; own VTT/SRT parser | Pure Python, nothing to compile | lxml (native build); heavy document frameworks |
| Storage | **SQLite** (stdlib) + JSONL | Zero setup, durable | Postgres/Redis (setup cost) |
| Sandbox | **Docker CLI**; subprocess + resource limits | Widely available; no extra daemons | gVisor/Firecracker (setup); bubblewrap (Linux only) |
| Tests / lint | **pytest**, pytest-asyncio, respx; **ruff** | Standard, fast | — |

All planned runtime dependencies use permissive licences (MIT, BSD, Apache-2.0), which are compatible with AGPL-3.0; Phase 6 runs a licence check to confirm.

## 14. Planned repository layout (created after kickoff)
```
.
├── README.md  AGENT.md  SAFETY.md  LICENSE  NOTICE  .env.example  (.agentware.toml if required)
├── pyproject.toml  uv.lock  sentinel.toml
├── src/sentinel/
│   ├── cli.py            Typer entry point
│   ├── config.py
│   ├── domain/           WorkItem, Run, Event, Evidence, LedgerEntry, PolicyDecision
│   ├── intake/           eml, html, pdf, transcript, text, folder watcher, github_issues, (P1) ci, actions
│   ├── orchestrator/     state machine, per-state loops, run manager, budgets, watchdog
│   ├── llm/              Anthropic client, routing, pricing, prompts
│   ├── tools/            ToolGate + tool implementations
│   ├── policy/           rules, engine, redaction, injection signals, diff checks
│   ├── sandbox/          docker and local backends, process supervision
│   ├── forge/            local and GitHub
│   ├── killswitch/       channels, ledger reconciliation, drill
│   ├── audit/            event log, hash chain, blobs, renderers, verify
│   └── monitor/          FastAPI app, SSE, static dashboard
├── tests/                unit/ integration/ adversarial/ e2e/
├── fixtures/             scenario repository, bug patches, reports (S01–S16)
├── traces/               curated real traces (redacted)
├── trap_pack/            official pack (if its licence allows) + RESULTS.md
└── docs/                 plan/ + architecture notes
```

## 15. Extensibility — absorbing new requirements
| New requirement | Extension point | Typical cost |
|---|---|---|
| New input format | Intake adapter registry (one module + tests) | hours |
| New external action | Forge/outbox interface + policy rule + ledger entry | hours |
| New safety constraint | Rule function + rule ID + test | < 1 h |
| New metadata file (e.g. `.agentware.toml`) | Documentation/config only | minutes |
| New trap category | Scenario + expected behaviour in the suite | < 1 h |
| New model or provider | LLM client interface | hours |

## 16. Platforms
Linux and macOS are supported (POSIX process groups). Windows: via WSL2 (documented). The Docker sandbox works wherever Docker works. Python ≥ 3.11; `uv` downloads a matching interpreter when none is installed.
