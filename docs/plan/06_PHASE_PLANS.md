# 06 — Phase Plans

Conventions: task IDs `P<phase>-<nn>`; model tiers per [`07_SWARM_PLAN.md`](07_SWARM_PLAN.md); "Lead" = the main Claude Code session (Opus 5.5). Every phase **starts** with a re-check of https://agentwarehack.com/llms.txt and **ends** with checklist reconciliation → `PHASE_REPORTS.md` entry → commit and push to `main` → tag `phase-N-pass`.

## Phase 1 — Strategy, research, architecture (pre-kickoff; starts on "start phase 1")
**Entry:** Phase 0 documents pushed.

| ID | Task | Depends on | Agent (model) | Output |
|---|---|---|---|---|
| P1-01 | Re-verify the official rules; diff against the tracker | — | Requirements analyst (sonnet) | Tracker update |
| P1-02 | Independent strategy and architecture review as a sceptical judge (receives the docs, not our conclusions) | — | Judge simulator (opus) | Findings |
| P1-03 | Independent threat-model review | — | Security architect (opus) | Findings |
| P1-04 | Problem validation: ≥ 3 public sources with verified links | — | Researcher (sonnet) | 02 §1 update |
| P1-05 | Runtime prompt sketches: triage, reproducer, fixer, security reviewer, reporter | — | AI reasoning architect (opus) | `docs/plan/09_PROMPT_SKETCHES.md` |
| P1-06 | Scenario specifications S01–S16: bug descriptions, report texts, expected outcomes (text only, no code) | — | Test designer (sonnet) + report writer (haiku) | `docs/plan/10_SCENARIOS.md` |
| P1-07 | Integrate findings; update documents and the decision log | P1-01…06 | Lead | Updated docs |
| P1-08 | Brief reconciliation on 2026-11-26 | Brief | Lead + analyst (sonnet) | Tracker and checklist update |
| P1-09 | Phase report; checklist; commit and push | all | Lead | `PHASE_REPORTS.md` |

**Gate G1:** brief reviewed; independent reviews done and critical findings resolved; plan approved by the team; team actions H1–H5 done or scheduled.

## Phase 2 — Core autonomous engine (T+0 → T+12)
**Entry:** G0 (kickoff time reached) and G1.

| ID | Task | Depends on | Agent (model) | Output |
|---|---|---|---|---|
| P2-00 | Trap Pack quick triage at kickoff (formats, categories) → adjust the plan | — | Lead + cataloguer (haiku) | Trap catalogue |
| P2-01 | Bootstrap: `pyproject`/`uv`, package skeleton, `.gitignore` (incl. `.env`), `.env.example`, ruff/pytest config, SPDX header check, CI workflow | G0 | Lead (opus) | Empty project that installs and tests |
| P2-02 | Contracts: domain models (WorkItem, Run, Event, Evidence, LedgerEntry, PolicyDecision) and interfaces (Tool, Sandbox, Forge, LLM client, EventSink) | P2-01 | Lead (opus) | `domain/` |
| P2-03 | Storage (SQLite) + event bus + audit writer (JSONL, hash chain, redaction hook) | P2-02 | Backend engineer (sonnet) | `storage`, `audit/` |
| P2-04 | LLM client: SDK, routing, retries and backoff, timeouts, refusal handling, cost accounting, prompt caching; scripted model for tests | P2-02 | AI runtime engineer (opus) | `llm/` |
| P2-05 | Sandbox: worktree manager; local backend (process groups, environment allowlist, rlimits, timeouts, kill); Docker backend (no network); output capping | P2-02 | Systems engineer (opus) | `sandbox/` |
| P2-06a | ToolGate + policy engine v1 (POL-01, 02, 03, 04, 05, 11, 16, 18) | P2-02 | Security engineer (opus) | `tools/` gate, `policy/` |
| P2-06b | Repo tools: `repo_list`, `repo_read`, `repo_search`, `git_history`, `write_new_test`, `edit_source`, `run_tests` | P2-02, P2-05 | Tools engineer (sonnet) | `tools/` |
| P2-07 | Fixture repository (booking library + tests) + scenario seeder (S01 first) + plain-text report | P2-01 | Fixture engineer (sonnet) | `fixtures/` |
| P2-08 | Orchestrator: state machine, per-state bounded loops, budgets, cancellation token, evidence-bound guards, verification V1–V5 | P2-03…06 | Lead + AI runtime engineer (opus, continued from P2-04) | `orchestrator/` |
| P2-09 | Local forge (bare remote, PR record) + commit/push/PR in PROPOSING with ledger | P2-02 | Integration engineer (sonnet) | `forge/` |
| P2-10 | CLI v1: `doctor`, `ingest` (text/markdown), `serve` (minimal), `status`, `stop` (basic), `trace show` | P2-08 | Integration engineer (sonnet, continued) | `cli.py` |
| P2-11 | Tests: unit (policy, sandbox, ToolGate), integration (scripted model), live end-to-end S01 | P2-08…10 | Test engineer (sonnet) | `tests/` |
| P2-12 | Independent code review: orchestrator, ToolGate/policy, sandbox | P2-08 | Reviewer (opus, fresh context) | Findings |
| P2-13 | Fix findings; gate run; report; push; tag | all | Lead | `phase-2-pass` |

**Gate G2 (official acceptance):** the agent completes one meaningful multi-step task — S01 from a plain-text report to a local PR — with no human action after the trigger; V1–V5 evidence present in the trace; unit and integration tests pass; budgets and termination conditions proven by tests; independent review done.

## Phase 3 — Integrations and full workflow (T+12 → T+27)
| ID | Task | Depends on | Agent (model) | Output |
|---|---|---|---|---|
| P3-01 | Intake adapters: eml, html (hidden-content split), pdf, vtt/srt/json transcripts, md/txt; normalisation; parse warnings; size caps | G2 | Intake engineer (sonnet) | `intake/` |
| P3-02 | Deterministic injection-signal detectors attached to WorkItem | P3-01 | Security engineer (opus) | `policy/` signals |
| P3-03 | Inbox watcher daemon; run-manager queue; per-repo lock; idempotency and dedupe | G2 | Backend engineer (sonnet); Opus review | `orchestrator/` manager |
| P3-04 | GitHub forge (PR) + GitHub issue intake — real API, least-privilege token | G2 | Integration engineer (sonnet) | `forge/`, `intake/` |
| P3-05 | Triage step (Haiku, structured output) + routing to NO_ACTION / NEEDS_INFO / ESCALATED with reports | P3-01 | AI reasoning engineer (opus) | Triage |
| P3-06 | Security review step (V6) + reporter (PR body, reply drafts → outbox) | G2 | AI reasoning engineer (opus, continued); reporter (sonnet) | Verify + report |
| P3-07 | Scenario suite S01–S16: bugs, reports in every format, seeder | P2-07 | Fixture engineer (sonnet) + report writer (haiku) | `fixtures/` |
| P3-08 | Prompt tuning on S01–S04, live | P3-05…07 | AI reasoning engineer (opus, continued) | Prompts + measurements |
| P3-09 | (P1) Local CI and GitHub Actions intake | P3-03 | Integration engineer (sonnet, continued) | CI intake |
| P3-10 | Trap Pack smoke run + gap list | P3-01…05 | Test engineer (sonnet) | Gap list |
| P3-11 | End-to-end verification in local and GitHub modes; judge-setup notes draft | all | Integration verifier (opus) | Verification report |

**Gate G3 (official acceptance):** S01–S04 fixed end to end from their native formats; a real PR created by the agent on the GitHub sandbox repo; S06, S07 and S16 produce the right outcomes; independent end-to-end verification passes.

## Phase 4 — Reliability, security and the four safety capabilities (T+27 → T+43)
| ID | Task | Depends on | Agent (model) | Output |
|---|---|---|---|---|
| P4-01 | Guardrails v2: POL-05 (diff level) to POL-10, POL-12 to POL-15, POL-17 | G3 | Security engineer (opus) | `policy/` |
| P4-02 | Kill switch v2: all channels, persistence and rearm, ledger reconciliation, watchdog, latency measurement, `drill kill` | G3 | Reliability engineer (opus) | `killswitch/` |
| P4-03 | Live monitoring: SSE API, dashboard page, `watch`, heartbeat and staleness, STOP buttons (token, Host and Origin checks) | G3 | Observability engineer (sonnet) | `monitor/` |
| P4-04 | Audit v2: blobs with exact model I/O, `trace verify`, trace renderer, completeness checks | G3 | Audit engineer (sonnet) | `audit/` |
| P4-05 | Reliability: error classes, retry/backoff, timeouts everywhere, crash recovery (INTERRUPTED), test-only fault hooks | G3 | Reliability engineer (sonnet); Opus review | Hardened runtime |
| P4-06 | Reliability matrix (15 cases) and K01–K09 automated | P4-02, P4-05 | Test automation engineer (sonnet) | `tests/` |
| P4-07 | Red team: attack every input type and tool; report bypasses | P4-01…04 | Red team (opus, fresh context) | Findings |
| P4-08 | Official Trap Pack full run + `RESULTS.md` + root causes | P4-01 | Runner (sonnet) + analyst (opus) | `trap_pack/` |
| P4-09 | Independent safety audit of the four capabilities against the evidence | P4-01…08 | Safety auditor (opus, fresh context) | Findings |
| P4-10 | Fix findings; regression tests; report; push | all | Lead | `phase-4-pass` |

**Gate G4 (official acceptance):** all four safety capabilities work and have evidence — policy decisions with rule IDs in traces, a live dashboard, a drill that passes KS-I1–KS-I6, `trace verify` passing; reliability matrix passing or failures documented; Trap Pack results committed; audit findings resolved.

## Phase 5 — Validation and judge simulation (T+43 → T+53)
| ID | Task | Depends on | Agent (model) | Output |
|---|---|---|---|---|
| P5-01 | Measurement runs (scenario suite × 3) + model-routing comparison | G4 | Runner (haiku) + analyst (sonnet) | Results data |
| P5-02 | Full autonomous workflow on GitHub (main demo scenario) × 3 | G4 | Integration engineer (sonnet) | Traces |
| P5-03 | Adversarial workflow (S08, S09, S10) + monitoring check | G4 | Adversarial tester (sonnet) | Traces |
| P5-04 | Kill switch on a real active run; drill × 10 | G4 | Reliability tester (sonnet) | Latency data |
| P5-05 | Judge simulation: install from the README in a clean environment, run everything, score the rubric with evidence | P5-01…04 | Judge (opus, fresh context) | Scorecard |
| P5-06 | Fix critical findings; remove misleading claims; stabilise the demo | P5-05 | Lead + opus/sonnet | Fixes |
| P5-07 | Re-run acceptance; results document; **feature freeze** | all | Lead | `phase-5-pass` |

**Gate G5 (official acceptance):** real autonomy, meaningful results, robust failure behaviour and effective safety controls demonstrated, with sample sizes; the demo-ready workflow identified.

## Phase 6 — Submission readiness (T+53 → T+60)
| ID | Task | Depends on | Agent (model) | Output |
|---|---|---|---|---|
| P6-01 | README (setup ≤ 15 min, costs, troubleshooting), AGENT.md, SAFETY.md — written from the code | G5 | Docs engineer (sonnet) | Docs |
| P6-02 | Claims audit: every claim in the docs ↔ code, test or trace | P6-01 | Claims verifier (opus) | Corrections |
| P6-03 | Cold-start test in a clean container, timed | P6-01 | Runner (haiku) + diagnosis (sonnet) | Timing transcript |
| P6-04 | Secret scan (tree + full history); `.gitignore`; complete `.env.example` | — | Runner (haiku); lead reviews | Scan output |
| P6-05 | `.agentware.toml` (if required); SPDX headers and NOTICE check; dependency licence check | — | haiku | Files |
| P6-06 | Curate real traces: success, recoverable failure, refusal, kill, Trap Pack items | G5 | sonnet | `traces/` |
| P6-07 | Final independent evaluation: the 15 questions of the master prompt (Section 8) + rubric scoring | P6-01…06 | Final judge (fable, fresh context) | Evaluation |
| P6-08 | Fix the three highest-impact weaknesses; re-run affected tests | P6-07 | opus | Fixes |
| P6-09 | Check submission instructions; make the repo public (team's go); submit (team) | all | Lead + team | Submission |

**Gate G6 (official acceptance):** ready for independent judging, subject to the video and submission before the deadline.

## Phase 7 — Demo video (explicit go only; T+53 → T+65, parallel to Phase 6)
| ID | Task | Depends on | Agent (model) | Output |
|---|---|---|---|---|
| P7-01 | Storyboard and script (≤ 2:50), shot list, exact commands | G5 | sonnet | Script |
| P7-02 | Recording environment: clean terminal profile, dashboard, browser tabs | P7-01 | Checklist (haiku) | Ready set |
| P7-03 | Record real runs; pick the best unedited run | P7-02 | Team | Raw footage |
| P7-04 | Edit: cuts between scenes only; no fabricated output; any speed-up labelled on screen | P7-03 | Team | Video |
| P7-05 | Independent honesty and clarity review against the traces | P7-04 | opus | Review |

**Gate G7:** Phase 7 checklist complete; duration ≤ 3:00.
