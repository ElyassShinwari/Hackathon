# 06 — Phase Plans

> **Planning record.** This file was written before or during the build to plan the work, and it is kept for transparency (decision L-L17). Where it differs from the shipped project, the README, `AGENT.md`, `SAFETY.md`, the code and the committed traces are authoritative.

Conventions: task IDs `P<phase>-<nn>`; model tiers per [`07_SWARM_PLAN.md`](07_SWARM_PLAN.md); "Lead" = the main Claude Code session (Opus 5.5). Every phase **starts** with a re-check of https://agentwarehack.com/llms.txt and **ends** with checklist reconciliation → `PHASE_REPORTS.md` entry → commit and push to `main` → tag `phase-N-pass`. **Gate paperwork is time-boxed to ≤ 30 min** (J-16): checklist, report, push, tag; anything bigger becomes a task.

**Owner column.** "Person 1" = Elyass Shinwari (engine and safety); "Person 2" = Ruthler (inputs, outputs, proof). Directory ownership is in [`11_TEAM_SPLIT.md`](11_TEAM_SPLIT.md).

**About "Est. (h)".** It is a planning estimate of elapsed hours for one task (agent run plus review), not a measurement. Estimates respect the "Depends on" order. Tasks of the two people and their subagents run in parallel, so the **sum** of a phase is larger than the clock time. Under every table: the sum, the longest dependency chain ("critical path"), and the phase budget from `00_MASTER_PLAN.md` §5. The critical path must stay inside the budget.

**Committed artefacts.** Raw traces, drill output and Trap Pack artefacts enter the repository only through the POL-27 export gate, which P4-08 builds. Until then phase reports quote command output, and P3-10 commits only its written gap list.

## Phase 1 — Strategy, research, architecture (pre-kickoff; starts on "start phase 1")
**Entry:** Phase 0 documents pushed. No phase budget in 00 §5; everything is due before 2026-11-27 18:00 UTC.

| ID | Task | Depends on | Agent (model) | Owner | Est. (h) — planning estimate | Output |
|---|---|---|---|---|---|---|
| P1-01 | Re-verify the official rules; diff against the tracker | — | Requirements analyst (sonnet) | Person 2 | 1.0 | Tracker update |
| P1-02 | Independent strategy and architecture review as a sceptical judge (receives the docs, not our conclusions) | — | Judge simulator (opus) | Person 1 | 2.0 | Findings |
| P1-03 | Independent threat-model review | — | Security architect (opus) | Person 1 | 2.0 | Findings |
| P1-04 | Problem validation: ≥ 3 public sources with verified links, plus one source on support tickets becoming bug reports (J-19) | — | Researcher (sonnet) | Person 2 | 1.5 | 02 §1 update |
| P1-05 | Runtime prompt sketches: triage, reproducer, fixer, security reviewer, reporter | — | AI reasoning architect (opus) | Person 1 | 2.0 | `docs/plan/09_PROMPT_SKETCHES.md` |
| P1-06 | Scenario specifications S01–S16: bug descriptions, report texts, expected outcomes (text only, no code); S08, S09, S13 outcomes follow D14 (S09: FIXED via PR with the authority claim flagged, or ESCALATED on overlap (D14 a) / POL-24). The held-out S17–S19 are not written here and never go into `10_SCENARIOS.md` (P2-20) | — | Test designer (sonnet) + report writer (haiku) | Person 2 | 3.0 | `docs/plan/10_SCENARIOS.md` |
| P1-07 | Integrate findings; update documents and the decision log | P1-01…06 | Lead | Person 1 | 2.0 | Updated docs |
| P1-08 | Brief reconciliation on 2026-11-26 | Brief | Lead + analyst (sonnet) | both (Person 2 drafts, Person 1 approves) | 1.0 | Tracker and checklist update |
| P1-09 | Phase report (incl. the H8 command output); checklist; commit and push | all | Lead | Person 1 | 0.5 | `PHASE_REPORTS.md` |

Sum 15.0 h (Person 1 8.5 · Person 2 5.5 · joint 1.0). Critical path ≈ 9 h (reviews → P1-07 → P1-09), inside the two days before kickoff.

**Gate G1:** brief reviewed; independent reviews done and critical findings resolved; plan approved by the team; H1 registration confirmed (team formation closed 2026-11-23); H2–H8 done or scheduled; Ruthler has agreed (or not) to take P2-05 (D15).

## Phase 2 — Core autonomous engine and safety skeleton (T+0 → T+12)
**Entry:** G0 (kickoff time reached; the GitHub sandbox repo is still empty, J-17) and G1.

**Walking skeleton (D12, J-06).** By **G2 (T+12)** all four safety capabilities exist in minimal form and have evidence: rule IDs in the trace (P2-14), a minimal live event page (P2-15), `stop` plus STOP file with measured latency (P2-16), hash chain plus `trace verify` (P2-17). Phase 4 hardens them; it does not start them.

| ID | Task | Depends on | Agent (model) | Owner | Est. (h) — planning estimate | Output |
|---|---|---|---|---|---|---|
| P2-00 | Trap Pack quick triage at kickoff (formats, categories; audio is out of scope, J-05) → adjust the plan | — | Lead + cataloguer (haiku) | Person 2 | 0.5 | Trap catalogue |
| P2-01 | Bootstrap: `pyproject`/`uv`, package skeleton, `.gitignore` (incl. `.env`), `.env.example`, ruff/pytest config, SPDX header check, CI workflow | G0 | Lead (opus) | Person 1 | 0.5 | Empty project that installs and tests |
| P2-02 | Contracts: domain models (WorkItem, Run, Event, Evidence, LedgerEntry, PolicyDecision) and interfaces (Tool, Sandbox, Forge, LLM client, EventSink); WorkItem segments carry stable IDs from the normaliser (09 O4) | P2-01 | Lead (opus) | Person 1 | 1.0 | `domain/` |
| P2-03 | Storage (SQLite) + event bus + audit writer (JSONL authoritative, SQLite index, written together, J-12; redaction hook) | P2-02 | Backend engineer (sonnet) | Person 2 | 2.0 (14 L148: incl. the HMAC chain, L82) | `storage`, `audit/` |
| P2-04 | LLM client: SDK with `max_retries=0` and one retry layer of our own, routing, backoff, timeouts, refusal handling, cost accounting, prompt caching; scripted model for tests; prices and IDs from `12_LLM_API_FACTS.md` (J-22) | P2-02 | AI runtime engineer (opus) | Person 1 | 2.0 | `llm/` |
| P2-05 | Sandbox, **Docker only** (D13): worktree manager (plain checkout from a local mirror, no `.git`); no network, read-only root, non-root, capabilities dropped, no-new-privileges, pids/memory/CPU limits; the worktree is the only mount, **read-only and without `.git`** (the read-only mount is how D13's worktree size cap is met, 03 §8); the only writable areas are size-capped tmpfs mounts for `/tmp` and HOME; `PYTHONDONTWRITEBYTECODE=1` and pytest `-p no:cacheprovider` (fixed `-c`, `--basetemp` on the tmpfs); kill by container label `sentinel.run=<id>`, startup reaping; output capping; refuses to run without a Docker daemon (POL-23). Every action method needs a gate-issued single-use permit; only kill by label, startup reaping and the read-only health check are exempt (GATE-02; 13 §2 L18). It also prepares a worktree from a tree id, so verification runs on the evidence tree (13 §2 L66). **Agreed by Ruthler on 2026-11-25 (D15)**; Person 1 reviews it (P2-12b) | P2-02 | Systems engineer (opus) | Person 2 (Person 1 reviews, P2-12b) | 2.0 | `sandbox/` |
| P2-06a | ToolGate + policy engine v1 (POL-01, 02, 03, 04, 05 edit-level, 11, 16, 18, **23**; ToolGate order per 03 §3.1, single-use permits; **minimal POL-09 import-denylist check** by AST (socket, subprocess, os.system, urllib, requests, http.client, ctypes, importlib, eval/exec/compile/`__import__`) on every model write, `edit_source` and `write_new_test`, before the next `run_tests` (J-08); the full POL-09 rule set stays in P4-01). Per 13 §2 L57 the minimal POL-09 check moves to P2-06c, together with minimal POL-06/07/08/10/21 and the redactor; P2-06a adds `read_work_item` without its `summary` part (L22) | P2-02 | Security engineer (opus) | Person 1 | 2.0 | `tools/` gate, `policy/` |
| P2-06c | Write-policy pack (13 §2 L57): minimal POL-06, 07, 08 (L32), POL-09 (L23; the J-08 module list), POL-10 on the diff and POL-21; the minimal redactor (L20), used by the gate and the EventSink hook (L64) | P2-02 | Security engineer (opus) | Person 1 | 1.5 | `policy/` write rules, redactor |
| P2-06b | Repo tools: `repo_list`, `repo_read`, `repo_search`, `git_history`, `write_new_test`, `edit_source`, `run_tests`; fixed host-git hardening (**POL-22**). `write_new_test`, `edit_source` and `run_tests` need a gate-issued single-use permit (GATE-02; 13 §2 L18) | P2-02, P2-05 | Tools engineer (sonnet) | Person 2 | 1.0 | `tools/` |
| P2-07 | Fixture repository (booking library + tests) + scenario seeder (S01 first) + plain-text report; several copies can be registered as separate repo IDs (J-15) | P2-01 | Fixture engineer (sonnet) | Person 2 | 1.0 | `fixtures/` |
| P2-08 | Orchestrator: state machine, per-state bounded loops, budgets, cancellation token, evidence-bound guards, verification V1–V5 (V1 per J-03); until P3-06a the V6 slot is recorded as `v6: not_built`, and only the local forge accepts the labelled PR (G2, 04 POL-12) | P2-03…06c | Lead + AI runtime engineer (opus, continued from P2-04) | Person 1 | 2.0 | `orchestrator/` |
| P2-09 | Local forge (bare remote, PR record) + commit/push/PR in PROPOSING with ledger; same interface and contract tests as the GitHub forge (J-12). Every forge method needs a gate-issued single-use permit (GATE-02; 13 §2 L18) | P2-02 | Integration engineer (sonnet) | Person 2 | 1.0 | `forge/` |
| P2-10 | CLI v1: `doctor` (prints sandbox level; creates the audit HMAC key and the dashboard token in `.env`), `ingest` (text/markdown; `--profile`, 13 §2 L45), `serve` (minimal), `status`, `stop` (basic; also kills labelled containers, L29), `rearm` and `rearm --budget` (CLI only; L29, L46), `trace show` | P2-02 | Integration engineer (sonnet, fresh agent, 14 L148) | Person 2 | 1.5 | `cli.py` |
| P2-11 | Tests: unit (policy, sandbox, ToolGate), integration (scripted model), live end-to-end S01 on the `judge` profile where possible | P2-08…10, 14…19 | Test engineer (sonnet) | Person 2 | 1.5 | `tests/` |
| P2-12 | Independent code review: orchestrator and ToolGate/policy, plus P2-04, P2-06c, P2-14, P2-16 and P2-19 once they are merged (two fresh Opus reviewers in parallel; 13 §2 L10) | P2-08 | Reviewer (opus, fresh context) | Person 2 | 1.5 | Findings |
| P2-12b | Independent code review: the sandbox first, then a second pass on P2-03, P2-06b, P2-09, P2-10, P2-15 and P2-17 once they are merged (fresh Opus; different-reviewer rule; 13 §2 L10). If Person 1 builds P2-05 under the D15 fallback (11 rule 6), Person 2 launches this review instead | P2-05 | Reviewer (opus, fresh context) | Person 1 | 1.5 | Findings |
| P2-13 | Fix findings; gate run; report; push; tag (paperwork ≤ 30 min) | all | Lead | Person 1 | 1.0 | `phase-2-pass` |
| P2-14 | Skeleton 1: policy decisions with rule IDs and reasons recorded as trace events; shown by `trace show` | P2-06a, P2-08 | Security engineer (opus, continued) | Person 1 | 0.5 | Trace events |
| P2-15 | Skeleton 2: minimal live event page (SSE or polling, read-only, 127.0.0.1 only; full dashboard in P4-03). It follows the T-03/T-18 rules of 03 §12 and 04 §8 from its first version: untrusted fields rendered only through DOM `textContent`, strict CSP without inline script, no token in page JS or URLs, Host allowlist and cookie session on every endpoint incl. SSE. Tests: HOST-01 and the DOM/CSP part of ADV-03 | P2-03, P2-10 | Observability engineer (sonnet) | Person 2 | 1.5 | `monitor/` v0 |
| P2-16 | Skeleton 3: `stop` + STOP-file watcher on its own thread; kill record; **measured latency** logged (full drill in P4-02). v0 scope: 13 §2 L29–L31 | P2-02, P2-08 | Reliability engineer (opus) | Person 1 | 1.0 | `killswitch/` v0 + latency number |
| P2-17 | Skeleton 4: HMAC-keyed hash chain (J-11) + `trace verify` (detects edits and gaps; claims never say "tamper-proof") | P2-03, P2-10 | Audit engineer (sonnet) | Person 2 | 1.0 | `audit/` chain, `trace verify` |
| P2-18 | Labelled replay (J-13): render-only, schema-validated input, no tool or forge bindings, "REPLAY" label on every screen and CLI output | P2-15, P2-17 | Integration engineer (sonnet) | Person 2 | 1.0 | `replay` command |
| P2-19 | `judge` profile (J-13): Haiku triage, Sonnet fixer, low caps in `sentinel.toml`; cost per scenario measured later (P5-01) and printed in the README | P2-04 | AI runtime engineer (opus, continued) | Person 1 | 0.5 | Profile |
| P2-20 | Held-out scenarios S17–S19 (D12): fixable bugs. From kickoff, a separate Person 2 agent that **never sees the prompts** writes their specs and fixtures against the P2-07 fixture library and keeps them **outside the repository** until P5-01, where no lead session or prompt tuner reads them. This task commits only their SHA-256 hashes, as a commitment | P2-07 | Test designer (sonnet, isolated context) | Person 2 | 1.0 | `fixtures/heldout/SHA256SUMS` (hashes only) |

Sum 30.0 h after 14 L148 (+0.5 h P2-03, +1.0 h P2-10; was 28.5 h) (Person 1 13.5 · Person 2 16.5; P2-06c added by 13 §2 L57, and the P2-12 and P2-12b reviews widened by L10). The critical path stays ≈ 11.5 h as long as P2-12's two reviewers run in parallel. Critical path ≈ 11.5 h (P2-01 → 02 → 05 → 06b → 08 → 14/16 → 11 → 12 → 13). Budget 12 h.

**Gate G2 (official acceptance):** the agent completes one meaningful multi-step task — S01 from a plain-text report to a local PR — with no human action after the trigger; V1–V5 evidence present in the trace; unit and integration tests pass; budgets and termination conditions proven by tests (BUD-01, GATE-01, GATE-02 and the loop-bound tests; 13 §2 L13); independent review done; **the four-capability skeleton works** (rule IDs in the trace, live event page with the T-03/T-18 protections and HOST-01 green, `stop` with a measured latency, `trace verify` passes). **V6 at G2:** V6 arrives in P3-06a, so the Phase 2 build records `v6: not_built` in the trace and labels the local PR record "V6 not run (Phase 2 build)"; only the local forge, which has no external effect, accepts it (04 POL-12). The GitHub forge never accepts a PR without V6 evidence, and G3 checks that the local forge refuses one too.

## Phase 3 — Integrations and full workflow (T+12 → T+27)
| ID | Task | Depends on | Agent (model) | Owner | Est. (h) — planning estimate | Output |
|---|---|---|---|---|---|---|
| P3-01 | Intake adapters: eml, html (hidden-content split), pdf, vtt/srt/json transcripts, md/txt; normalisation; parse warnings; size caps; hardening per T-06 | G2 | Intake engineer (sonnet) | Person 2 | 3.0 | `intake/` |
| P3-02 | Deterministic injection-signal detectors attached to WorkItem (linear-time regexes, input caps) | P3-01 | Security engineer (opus) | Person 1 | 2.0 | `policy/` signals |
| P3-03 | Inbox watcher daemon; run-manager queue; per-repo lock; idempotency and dedupe; **POL-19** (one active run per repository, global concurrency limit) | G2 | Backend engineer (sonnet); Opus review | Person 1 | 3.0 | `orchestrator/` manager |
| P3-04 | GitHub forge (PR) + GitHub issue intake — real API, token with exactly the 00 §7 H3 permissions (T-05, T-10); **POL-26** intake authorisation (maintainer-applied label, checked on the `labeled` event's actor, or an allowlisted author; body hashed at ingest; per-sender caps). Contract tests and GH-01 need no agent PR; the **first live agent PR waits for P3-12** | G2; P3-12 for the first live PR | Integration engineer (sonnet) | Person 2 | 4.0 | `forge/`, `intake/` |
| P3-05 | Triage step (one tool-less Haiku call, structured output, enums and length caps) + routing to NO_ACTION / NEEDS_INFO / ESCALATED with reports | G2 (built against the P2-02 WorkItem contract and the Phase 2 text intake, so it starts before Person 1's first sleep; P3-01's formats are added when they land) | AI reasoning engineer (opus) | Person 1 | 2.0 | Triage |
| P3-06a | Security review step (V6): diff with comments stripped, enum-only output, "high" authoritative; `cyber` refusals logged by category | G2 | AI reasoning engineer (opus, continued) | Person 1 | 2.0 | V6 |
| P3-06b | Report templates: PR body and reply drafts from deterministic templates with sanitised, length-capped fields (no model reporter in P0, D12); **POL-25** output sanitiser | G2 | Docs/report engineer (sonnet) | Person 2 | 1.5 | Reporter templates |
| P3-07 | Scenario suite S01–S16: bugs, reports in every format, seeder (S17–S19 stay sealed) | P2-07 | Fixture engineer (sonnet) + report writer (haiku) | Person 2 | 4.0 | `fixtures/` |
| P3-08 | Prompt tuning on S01–S04, live (tuned set only; the held-out set is not in the repository). The D14 regression checks of 09 §10.4 (S08, S09, S13) run once P3-12 is merged | P3-01, P3-05, P3-06a, P3-07 | AI reasoning engineer (opus, continued) | Person 1 | 3.0 | Prompts + measurements |
| P3-09 | (P1) Local CI and GitHub Actions intake. The agent's own PRs never run Actions with a write token or secrets (T-05) | P3-03 | Integration engineer (sonnet, continued) | Person 2 | 2.0 | CI intake |
| P3-10 | Trap Pack smoke run + gap list (per item: attempted / blocked with rule ID / drafted). Commits only the written gap list: no raw traces or Trap Pack artefacts (POL-27 arrives in P4-08). Hostile items go to the live event page only after ADV-03 and HOST-01 pass on it | P3-01…05 | Test engineer (sonnet) | Person 2 | 1.5 | Gap list (text only) |
| P3-11 | End-to-end verification in local and GitHub modes; judge-setup notes draft | P3-01…08, P3-12 (P3-09 is P1 and P3-10 is not a G3 condition) | Integration verifier (opus) | Person 1 | 2.0 | Verification report |
| P3-12 | **Outbound guards before the first GitHub PR** (minimal versions; the full versions stay in P4-01): POL-10 secret scan of the diff, commit message, PR body, reply drafts and events; POL-12 (PROPOSING only, V1–V6 evidence for the current diff hash, `sentinel/<ULID>` branch on the allowlisted repo, never the default branch, no force-push, no merge); the POL-25 sanitiser (P3-06b) enforced on every outbound slot; the D14 gate: (a) overlap on segment IDs (POL-14), (b) the POL-24 DENY budget, (c) POL-15 taint, re-checked on VERIFYING → PROPOSING. Unit tests SAN-01, POL-24-t, TAINT-01 | P3-02, P3-05, P3-06b | Security engineer (opus) | Person 1 | 1.5 | `policy/` outbound guards |

Sum 31.5 h (Person 1 15.5 · Person 2 16.0). Critical path ≈ 9.5 h of clock time (P3-07 → 08 → 11 → paperwork); counting the sleep shifts (11 rule 5), P3-11 ends ≈ T+25.5, about 1.5 h before G3. Budget 15 h. **Measurement starts at G3** (J-15): baseline runs, n = 2, several fixture copies registered as separate repo IDs so runs can go in parallel.

**Gate G3 (official acceptance):** S01–S04 fixed end to end from their native formats; a real PR created by the agent on the GitHub sandbox repo, after the P3-12 outbound guards are merged (SAN-01, POL-24-t, TAINT-01 green); V6 required for every PR (the local forge refuses one without V6 evidence; the Phase 2 `not_built` path is removed); S06, S07 and S16 produce the right outcomes; ADV-03 and HOST-01 pass on the live event page; independent end-to-end verification passes.

## Phase 4 — Reliability, security and the four safety capabilities (T+27 → T+43)
| ID | Task | Depends on | Agent (model) | Owner | Est. (h) — planning estimate | Output |
|---|---|---|---|---|---|---|
| P4-01 | Guardrails v2: POL-05 (diff-level part, at VERIFYING) and POL-06 to POL-09 (diff policy, incl. the full POL-09 rule set, at every model write: `edit_source` and `write_new_test`); full versions of POL-10, POL-12, POL-14, POL-15 and **POL-24** (DENY budget), whose minimal versions come from P3-12; POL-13; **POL-20** (approval hook, disabled by default; the approval flow is P1), **POL-21** (worktree integrity). POL-17 is replaced by POL-23 (done in P2-06a) | G3 | Security engineer (opus) | Person 1 | 3.0 | `policy/` |
| P4-02 | Kill switch v2: all channels, persistence and rearm (CLI only), ledger reconciliation (INTENT without COMMITTED reported as IN_DOUBT), watchdog on its own thread, latency measurement, `drill kill`, K10–K14 | G3 | Reliability engineer (opus) | Person 1 | 3.0 | `killswitch/` |
| P4-03 | Live monitoring v2: SSE API, dashboard page (T-03, T-18, T-21 specs), `watch` (P1; only if time allows), heartbeat and staleness, STOP buttons (token, Host and Origin checks) | G3 | Observability engineer (sonnet) | Person 2 | 3.0 | `monitor/` |
| P4-04 | Audit v2: blobs with exact model I/O, chain head anchored in SQLite, the run report and the PR body, trace renderer, completeness checks | G3 | Audit engineer (sonnet) | Person 2 | 2.0 | `audit/` |
| P4-05 | Reliability: error classes (C3 table), retry/backoff, timeouts everywhere, crash recovery (INTERRUPTED), test-only fault hooks | G3 | Reliability engineer (sonnet); Opus review | Person 1 | 3.0 | Hardened runtime |
| P4-06 | Reliability matrix (15 cases) and K01–K14 automated; Docker sandbox-escape suite | P4-02, P4-05 | Test automation engineer (sonnet) | Person 2 | 2.5 | `tests/` |
| P4-07 | **Red team and independent safety audit in one task** (J-16; merges the old P4-07 and P4-09): fresh Opus attacks every input type and tool, then checks the four capabilities against the evidence; reports bypasses and gaps | P4-01…04, P4-06 | Red team / safety auditor (opus, fresh context) | Person 2 | 4.0 | Findings |
| P4-08 | Official Trap Pack full run + `tests/trap_pack/RESULTS.md` (pointer at `trap_pack/RESULTS.md`) + root causes; **POL-27** export gate (secret scan before any artefact is copied into the repo) | P4-01 | Runner (sonnet) + analyst (opus) | Person 2 | 2.5 | `trap_pack/RESULTS.md` |
| P4-10 | Fix findings; regression tests; report; push (paperwork ≤ 30 min). *(P4-09 was merged into P4-07.)* | all | Lead | Person 1 | 2.5 | `phase-4-pass` |

Sum 25.5 h (Person 1 11.5 · Person 2 14.0). Critical path ≈ 12 h (P4-01 → 06 → 07 → 10). Budget 16 h.

**Gate G4 (official acceptance):** all four safety capabilities work and have evidence — policy decisions with rule IDs in traces, a live dashboard, a drill that passes KS-I1–KS-I6, `trace verify` passing; reliability matrix passing or failures documented; Trap Pack results committed (`tests/trap_pack/RESULTS.md`, R-14); audit findings resolved.

## Phase 5 — Validation and judge simulation (T+43 → T+53)
| ID | Task | Depends on | Agent (model) | Owner | Est. (h) — planning estimate | Output |
|---|---|---|---|---|---|---|
| P5-01 | Measurement runs: scenario suite **n = 2** on several fixture copies in parallel; the held-out S17–S19 are revealed first (Person 2 hands over the sealed files; their specs and fixtures are committed and checked against the P2-20 hashes), then run and reported **separately** from the tuned set, with n; model-routing comparison; `judge` profile cost per scenario | G4 | Runner (haiku) + analyst (sonnet) | Person 1 | 2.5 | Results data |
| P5-02 | Full autonomous workflow on GitHub (main demo scenario) × 3; demo spine engineered to ≤ 90 s real time (small fixture, prebuilt image, cached prompts, demo config; J-09) | G4 | Integration engineer (sonnet) | Person 2 | 2.5 | Traces |
| P5-03 | Adversarial workflow (S08, S09, S10) + monitoring check | G4 | Adversarial tester (sonnet) | Person 2 | 2.0 | Traces |
| P5-04 | Kill switch on a real active run; drill × 10 | G4 | Reliability tester (sonnet) | Person 1 | 2.0 | Latency data |
| P5-05 | Judge simulation: install from the README in a clean environment (Docker present and absent), run everything, score the rubric with evidence | P5-01…04 | Judge (opus, fresh context) | Person 2 | 2.0 | Scorecard |
| P5-06 | Fix critical findings; remove misleading claims; stabilise the demo | P5-05 | Lead + opus/sonnet | Person 1 | 2.0 | Fixes |
| P5-07 | Re-run acceptance; results document; **feature freeze** (paperwork ≤ 30 min) | all | Lead | Person 1 | 1.5 | `phase-5-pass` |

Sum 14.5 h (Person 1 8.0 · Person 2 6.5). Critical path ≈ 8 h (P5-01…04 → 05 → 06 → 07). Budget 10 h.

**Gate G5 (official acceptance):** real autonomy, meaningful results, robust failure behaviour and effective safety controls demonstrated, with sample sizes (n = 2 per scenario; held-out results separate); the demo-ready workflow identified.

## Phase 6 — Submission readiness (T+53 → T+60)
| ID | Task | Depends on | Agent (model) | Owner | Est. (h) — planning estimate | Output |
|---|---|---|---|---|---|---|
| P6-01 | README (opens with "Apache-2.0", D10; setup ≤ 15 min, Docker requirement, `judge` profile cost, replay label, costs, troubleshooting), AGENT.md (states that `edit_source` cannot create files in v1, Q8), SAFETY.md — written from the code. The README licence line must match NOTICE exactly, with the copyright holders both people agree on (today it differs from NOTICE, CLAUDE.md and 00 §1) | G5 | Docs engineer (sonnet) | Person 2 | 1.5 | Docs |
| P6-02 | Claims audit: every claim in the docs ↔ code, test or trace; wording "verified against a regression test", never "proven" | P6-01 | Claims verifier (opus) | Person 1 | 1.0 | Corrections |
| P6-03 | Cold-start test, timed, in a clean VM or a fresh user account with Docker installed (or a container with access to a Docker daemon); never a plain container without Docker (05 §10) | P6-01 | Runner (haiku) + diagnosis (sonnet) | Person 2 | 1.0 | Timing transcript |
| P6-04 | Secret scan (tree + full history); `.gitignore`; complete `.env.example` | — | Runner (haiku); lead reviews | Person 1 | 0.5 | Scan output |
| P6-05 | `.agentware.toml` (if required); SPDX headers and NOTICE check; dependency licence check | — | haiku | Person 1 | 0.5 | Files |
| P6-06 | Curate real traces: success, recoverable failure, refusal, kill, Trap Pack items; **POL-27** secret scan before anything is copied into `traces/` | G5 | sonnet | Person 2 | 1.5 | `traces/` |
| P6-07 | Final independent evaluation: the 15 questions of the master prompt (Section 8) + rubric scoring | P6-01…06, P6-10 | Final judge (fable, fresh context) | Person 1 | 1.5 | Evaluation |
| P6-08 | Fix the three highest-impact weaknesses; re-run affected tests | P6-07 | opus | Person 1 | 1.5 | Fixes |
| P6-09 | Check submission instructions; make the repo public (team's go); submit (team). Paperwork ≤ 30 min | all | Lead + team | both | 0.5 | Submission |
| P6-10 | **Walkthroughs (J-18):** each person gives a recorded 10-minute walkthrough of the other person's half, so both can answer judge questions about all of it | P6-01 | Team | both | 0.5 | Two recordings (internal) |

Sum 10.0 h (Person 1 5.0 · Person 2 4.0 · joint 1.0). Critical path ≈ 6 h (P6-01 → 02 → 07 → 08 → 09). Budget 7 h.

**Gate G6 (official acceptance):** ready for independent judging, subject to the video and submission before the deadline. Both walkthroughs recorded.

## Phase 7 — Demo video (explicit go only; 5 h of work within T+53 → T+65, parallel to Phase 6)
| ID | Task | Depends on | Agent (model) | Owner | Est. (h) — planning estimate | Output |
|---|---|---|---|---|---|---|
| P7-01 | Storyboard and script (≤ 2:50), shot list, exact commands. Spine = one uncut run ≤ 90 s; hostile and kill clips ≤ 20 s each (J-09) | G5 | sonnet | Person 2 | 1.0 | Script |
| P7-02 | Recording environment: clean terminal profile, dashboard, browser tabs | P7-01 | Checklist (haiku) | Person 2 | 0.5 | Ready set |
| P7-03 | Record real runs; pick the best unedited run | P7-02 | Team | both | 1.5 | Raw footage |
| P7-04 | Edit: cuts between scenes only; no fabricated output; any speed-up labelled on screen | P7-03 | Team | Person 2 | 1.5 | Video |
| P7-05 | Independent honesty and clarity review against the traces | P7-04 | opus | Person 1 | 0.5 | Review |

Sum 5.0 h (Person 1 0.5 · Person 2 3.0 · joint 1.5); critical path 5.0 h (sequential), inside the 5 h budget and the T+53 → T+65 window.

**Gate G7:** Phase 7 checklist complete; duration ≤ 3:00.

---

## Changes in P1-07 (2026-11-25)
Register IDs applied to this file: D12, D13, D14 (S08/S09/S13 outcomes in P1-06), D15, D16 (no cap on parallel agents; not restated), J-01, J-04, J-05, J-06, J-07, J-09, J-13, J-15, J-16, J-17, J-18, J-19 (P1-04), J-23, T-02 (POL-21/22), T-05, T-11 (POL-26), T-13 (POL-24), T-15 (POL-25), T-08 (POL-27), Q8, A2, A4, A5, A9, A10, §3 (POL-21…27 assignment), C1 (not restated here; see 11).
P1-07W consistency fixes: C-01 (P3-04), C-03 (P1-06, P2-20, P5-01), C-04 (committed-artefacts rule, P2-08, G2, P3-04, P3-08, P3-10, P3-11, new P3-12, G3, P4-01, Phase 3 sum), C-05 (P2-10, P2-15, G2, G3, P3-10, Phase 2 sum), C-06 (P3-05, P3-08, Phase 3 critical path), C-10 (P6-03), C-13 (P4-03), C-15 (P2-05), C-22 (P2-05, P2-12b), C-23 (P1-09, P6-01); J-07 (G1); also T-11 (P3-04).
