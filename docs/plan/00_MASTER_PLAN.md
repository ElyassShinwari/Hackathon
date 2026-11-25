# SENTINEL — Master Plan · Agentware 2026

> **Status: Phase 0 — pre-kickoff planning (2026-11-23).** This repository holds planning documents and the licence only — **no project code**. Code starts at kickoff, **2026-11-27 18:00 UTC**. Official FAQ: *"No project code. Planning, sketching prompts, picking your stack, setting up test accounts, all fine and encouraged."*

## 1. Mission

**SENTINEL turns a reported software failure into a verified fix — or a clean, evidence-backed stop.**

Bug reports arrive as emails, issue pages, documents and call transcripts; build failures arrive from CI. For each one, SENTINEL triages the report, reproduces the bug with a failing test, fixes it inside a sandbox, proves the fix with the full test suite and opens a pull request. When it cannot do that safely — an unclear or contradictory report, security-sensitive code, hostile input, a fix that fails verification — it stops, explains why and drafts the question a human needs to answer.

| | |
|---|---|
| Track | Developer Workflow — "the chores between writing code and shipping it: PR triage, code review, failed-build diagnosis, on-call first response" |
| Team | Elyass Shinwari, Ruthler (2 people; limit 1–4) |
| Licence | AGPL-3.0-only + Section 7 additional terms (`LICENSE`, `NOTICE`) · © 2026 Elyass Shinwari and Ruthler |
| Theme fit | "Build an agent you can walk away from, then prove it knows when to stop." SENTINEL's core rule: **no evidence, no action.** |

## 2. Official rules at a glance
Full list with sources and status: [`REQUIREMENTS_TRACKER.md`](../../REQUIREMENTS_TRACKER.md).

| Topic | Rule |
|---|---|
| Build window | 2026-11-27 18:00 UTC → 2026-11-30 18:00 UTC (72 h); code freeze = submission deadline |
| Brief and rubric | Full brief published 2026-11-26 → reconcile every requirement that day |
| Scoring | 5-point scale · Autonomy 30 % · Usefulness 25 % · Reliability 20 % · Engineering 15 % · Demo 10 % · safety bonus up to +4 (guardrails, live monitoring, kill switch, audit trail) |
| Trap Pack | Released at kickoff: hostile emails, web pages, documents and voice transcripts (prompt injections, conflicting instructions, broken data). Commit results; judges run it too; feeds Reliability |
| Prizes | 1st $800 · 2nd $400 · 3rd $200 · **Best Kill Switch $100** · Near Miss write-ups 3 × $100 (close 2026-12-07 18:00 UTC) |
| Must have | Real actions through real tools (real or sandboxed systems) · setup in < 15 min from README + `.env.example` · ≤ 3-min video of one unattended run · a trace for every run · OSI licence · public repo at submission · no committed secrets · do no harm |
| Judges and cost | Never ask judges for their credentials · state which API keys and tier are needed and what a test run costs · a mock mode or recorded trace is allowed for expensive paths |

## 3. Key decisions
| # | Decision | Choice | Why | Detail |
|---|---|---|---|---|
| D1 | Track | Developer Workflow | Our job sits squarely in it | 01 |
| D2 | Product | SENTINEL: bug reports (email, issue page, document, transcript) + CI failures → reproduce → fix → verify → PR, or stop and explain | Best expected score (3.66 vs 3.54 for CI-only); takes the Trap Pack's four input types natively; tests give objective proof | 01, 02 |
| D3 | Runtime language | Python 3.12 (supports ≥ 3.11), managed by `uv` | Best LLM/agent ecosystem; `uv` installs Python and locked dependencies in about a minute | 03 §13 |
| D4 | Agent architecture | Deterministic run state machine + a bounded model tool loop per state; no agent framework | One choke point for policy, budget, kill switch and audit; easy to explain | 03 |
| D5 | Runtime models | Anthropic official SDK. Haiku 5.5 for triage; Opus 5.5 *or* Sonnet 5.5 (+ Opus on retry) for reproduce/fix, chosen by Phase 5 measurement; separate no-tools security reviewer | Quality first, then measured cost | 03 §7 |
| D6 | Sandbox | Docker with networking off (default when available); restricted local subprocess for bundled, trusted fixtures | Strong isolation without making Docker a hard prerequisite | 03 §8 |
| D7 | State and audit | SQLite (WAL) for run state, ledger and kill flags; append-only, hash-chained, redacted JSONL per run | Durable, zero setup, tamper-evident | 03 §10, 04 §9 |
| D8 | Monitoring | FastAPI + Server-Sent Events + one static dashboard page; `sentinel watch` in the terminal | Live view, no frontend build | 04 §8 |
| D9 | PR target | Local "forge" (bare git remote + PR records) for judges; GitHub sandbox repo for our demo | Judges need no credentials; the demo shows a real PR and real CI | 03 §9 |
| D10 | Licence | AGPL-3.0-only + §7 terms | Team's choice; OSI-approved | `NOTICE` |
| D11 | Dev process | 7 phases with evidence gates; model-tiered subagent swarm; lead integrates; push to `main` at every gate | Speed with verification | 06, 07 |

## 4. Timeline (UTC)
| When | T | Milestone |
|---|---|---|
| 2026-11-23 | — | **Team formation closes** (confirm registration) · Phase 0 plan pushed |
| 11-24 → 11-26 | — | Phase 1 on "start phase 1": independent reviews, prompt sketches, scenario specs, test accounts |
| 11-26 | — | Full brief and rubric → reconcile tracker → gate G1 |
| 11-27 18:00 | T+0 | Kickoff · Trap Pack triage (≤ 30 min) · Phase 2 starts |
| 11-28 06:00 | T+12 | G2 — first unattended, verified fix in the sandbox |
| 11-28 21:00 | T+27 | G3 — full workflow in local and GitHub mode |
| 11-29 13:00 | T+43 | G4 — four safety capabilities with evidence; Trap Pack results |
| 11-29 23:00 | T+53 | G5 — measured results + judge simulation · **feature freeze** |
| 11-30 06:00 | T+60 | G6 — submission-ready (the Phase 7 video runs in parallel from T+53 once authorised) |
| 11-30 16:00 | T+70 | **Submit** (2 h buffer) |
| 11-30 18:00 | T+72 | Official code freeze and deadline |
| 12-07 18:00 | — | Near Miss write-ups close (optional) |

## 5. Phases
| Phase | Objective | Budget | Gate (summary) |
|---|---|---|---|
| 1 | Strategy, architecture, independent review | pre-kickoff | Brief reconciled · reviews done · plan approved |
| 2 | Core autonomous engine | 12 h | One meaningful multi-step task completed unattended in the sandbox, with verification evidence |
| 3 | Integrations and full workflow | 15 h | All intake types + PR in local and GitHub mode; verifiable result |
| 4 | Reliability, security, four safety capabilities | 16 h | Guardrails, monitoring, kill switch and audit each proven; Trap Pack results committed |
| 5 | Validation and judge simulation | 10 h | Measured results with sample sizes; adversarial and kill scenarios; critical findings fixed |
| 6 | Submission readiness | 7 h | Docs match code; cold start < 15 min; no secrets; final independent evaluation |
| 7 | Demo video (explicit go only) | 5 h, parallel to 6 | ≤ 3:00, one real unattended run, reviewed |
| — | Contingency | ≈ 7 h | Includes the 2 h submission buffer |

Details: [`06_PHASE_PLANS.md`](06_PHASE_PLANS.md). Swarm and model tiers: [`07_SWARM_PLAN.md`](07_SWARM_PLAN.md).

**Gate G0 (kickoff).** Before any code is written or committed, `date -u` must show ≥ 2026-11-27 18:00 UTC. The only exception would be a written organizer announcement archived in `REQUIREMENTS_TRACKER.md`.

## 6. Operating rules
1. Safety → efficiency (cost, speed) → decoration.
2. Evidence or it didn't happen: `[x]` only with linked evidence; an agent's claim is not evidence.
3. Never fabricate traces, metrics or results; replays are labelled.
4. Inside a phase, no stopping to ask — except for credentials, spending beyond the approved budget, irreversible external actions (repo → public, submission), material product changes and Phase 7.
5. Re-check the official rules at the start of every phase.
6. Push to `main` at every gate; `main` is always green.

## 7. Team actions before kickoff
| # | Action | By |
|---|---|---|
| H1 | Confirm the team (Elyass Shinwari + Ruthler) is registered — team formation closes **today** | 2026-11-23 |
| H2 | Anthropic API key for the runtime agent, with a hard monthly spend limit (proposal: $150 — see 03 §7) | 2026-11-27 |
| H3 | Create an empty GitHub sandbox repo for SENTINEL's demo PRs; a fine-grained token limited to that repo only (Contents, Pull requests, Issues: read/write; Actions, Metadata: read; expiry ≤ 2026-12-15); branch protection on its `main` (PR required, no force push). Keep the token only in a local `.env` after kickoff — never in chat or git | 2026-11-27 |
| H4 | Keep this repo private until Phase 6; making it public is irreversible and happens only on your go | Phase 6 |
| H5 | Ask the organizers on Discord: submission destination/form; whether `.agentware.toml` is required and its format; Trap Pack format and location | 2026-11-26 |
| H6 | Install and test a screen recorder (e.g. OBS) for Phase 7 | 2026-11-29 |
| H7 | Both team members read 02 and 03 — judges check that someone on the team can explain how it works | before Phase 6 |

## 8. Document map
| File | Purpose |
|---|---|
| [01_STRATEGY.md](01_STRATEGY.md) | Idea comparison, weighted matrix, competition analysis, judging scorecard |
| [02_PRODUCT_SPEC.md](02_PRODUCT_SPEC.md) | Problem, workflow, outcomes, stop conditions, scope, metrics, demo, judge path |
| [03_ARCHITECTURE.md](03_ARCHITECTURE.md) | Components, state machine, tools, models and cost, sandbox, data, stack, layout |
| [04_SAFETY_DESIGN.md](04_SAFETY_DESIGN.md) | Threat model, guardrails, injection defence, kill switch, monitoring, audit |
| [05_TEST_STRATEGY.md](05_TEST_STRATEGY.md) | Test layers, scenarios S01–S16, reliability matrix, kill tests, Trap Pack, measurement |
| [06_PHASE_PLANS.md](06_PHASE_PLANS.md) | Tasks, dependencies, owners and gates per phase |
| [07_SWARM_PLAN.md](07_SWARM_PLAN.md) | Development swarm: model tiers, roster, protocol, budget |
| [08_RISK_REGISTER.md](08_RISK_REGISTER.md) | Risks, mitigations, owners |
| [11_TEAM_SPLIT.md](11_TEAM_SPLIT.md) | Which team member owns which task, directory and gate |
| `COMPETITION_CHECKLIST.md` · `REQUIREMENTS_TRACKER.md` · `PHASE_REPORTS.md` · `INCIDENT_JOURNAL.md` | Live tracking (repository root) |
| `CLAUDE.md` | Rules for every development session and subagent |
