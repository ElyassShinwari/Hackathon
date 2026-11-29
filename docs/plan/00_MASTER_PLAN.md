# SENTINEL — Master Plan · Agentware 2026

> **Planning record.** This file was written before or during the build to plan the work, and it is kept for transparency (decision L-L17). Where it differs from the shipped project, the README, `AGENT.md`, `SAFETY.md`, the code and the committed traces are authoritative.

> **Status (2026-11-27 09:40 UTC): Phase 1 PASSED (G1 closed); kits 14–17 for Phases 2–6 reviewed and on `main`; API key verified; spend cap D19 ($120 in total); code starts at kickoff.** Earlier status — Phase 1 — pre-kickoff verification (2026-11-25): independent reviews done, findings integrated (P1-07); team registration confirmed (H1); Ruthler agreed to D15 and approved the plan ([handoff](../../HANDOFF_RUTHLER.md)); brief reconciliation on 2026-11-26.** This repository holds planning documents and the licence only — **no project code**. Code starts at kickoff, **2026-11-27 18:00 UTC**. Official FAQ: *"No project code. Planning, sketching prompts, picking your stack, setting up test accounts, all fine and encouraged."*

## 1. Mission

**SENTINEL turns a reported software failure into a verified fix — or a clean, evidence-backed stop.**

Bug reports arrive as emails, issue pages, documents and call transcripts; failed CI builds are a later (P1) input. For each one, SENTINEL triages the report, reproduces the bug with a failing test, fixes it inside a sandbox, verifies the fix against that regression test and the full test suite, and opens a pull request. When it cannot do that safely — an unclear or contradictory report, security-sensitive code, hostile input, a fix that fails verification — it stops, explains why and drafts the question a human needs to answer.

| | |
|---|---|
| Track | Developer Workflow — "the chores between writing code and shipping it: PR triage, code review, failed-build diagnosis, on-call first response" |
| Team | Elyass Shinwari, Ruthler (2 people; limit 1–4) |
| Licence | Apache-2.0 (`LICENSE`, `NOTICE`; changed from AGPL-3.0-only on 2026-11-26, D10) · © 2026 Elyass Shinwari and Ruthler Louis |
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
| D2 | Product | SENTINEL: bug reports (email, issue page, document, transcript) → reproduce → fix → verify → PR, or stop and explain; CI failures are a P1 intake | Best expected score (3.66 vs 3.54 for CI-only); takes the Trap Pack's four input types natively; tests give objective proof | 01, 02 |
| D3 | Runtime language | Python 3.12 (supports ≥ 3.11), managed by `uv` | Best LLM/agent ecosystem; `uv` installs Python and locked dependencies in about a minute | 03 §13 |
| D4 | Agent architecture | Deterministic run state machine + a bounded model tool loop per state; no agent framework | One choke point for policy, budget, kill switch and audit; easy to explain | 03 |
| D5 | Runtime models | Anthropic official SDK. Haiku 5.5 for triage; Opus 5.5 *or* Sonnet 5.5 (+ Opus on retry) for reproduce/fix, chosen by Phase 5 measurement; separate no-tools security reviewer. Model IDs, prices and API behaviour: sourced and checked in 12 | Quality first, then measured cost | 03 §7, 12 |
| D6 | Sandbox | **Docker required for any code execution** (no network, read-only root, non-root, only the worktree mounted, read-only; writable size-capped tmpfs only). Without Docker, live runs refuse; unit tests and the labelled replay still work. The local host backend is removed; bubblewrap is P1 (superseded by D13) | Model-written code is untrusted even in a trusted repo | 03 §8, 04, D13 |
| D7 | State and audit | SQLite (WAL) for run state, ledger and kill flags; append-only, HMAC-keyed hash-chained, redacted JSONL per run, chain head anchored outside the file; JSONL is authoritative | Durable, zero setup; detects edits and gaps (J-11, J-12) | 03 §10, 04 §9 |
| D8 | Monitoring | FastAPI + Server-Sent Events + one static dashboard page; the terminal `sentinel watch` is P1 | Live view, no frontend build | 04 §8 |
| D9 | PR target | Local "forge" (bare git remote + PR records) for judges; GitHub sandbox repo for our demo | Judges need no credentials; the demo shows a real PR and real CI | 03 §9 |
| D10 | Licence | Apache-2.0 (user's instruction 2026-11-26; replaces AGPL-3.0-only + §7 terms) | OSI-approved and one of the organizers' two preferred licences (R-05) | `LICENSE`, `NOTICE` |
| D11 | Dev process | 7 phases with evidence gates; model-tiered subagent swarm; lead integrates; push to `main` at every gate | Speed with verification | 06, 07 |
| D12 | Scope (2026-11-25, team) | **Thin P0.** All intake formats stay; P1: bubblewrap backend, automatic IN_DOUBT reconciliation, model reporter (P0 uses templates). n = 2 per scenario plus 3 held-out scenarios (S17–S19; sealed: hashes committed in Phase 2, content revealed in Phase 5). P0 adds labelled replay, a `judge` profile and a walking skeleton of all four safety capabilities by G2 | Judge review J-01 rated the old P0 critical for 72 h | [P1-07 register](../reviews/P1-07_resolutions.md) |
| D13 | Code execution (2026-11-25, team) | Docker required to execute any code; POL-23 replaces POL-17 | Threat review T-01 and judge review J-08 (critical) | 03 §8, 04 |
| D14 | Hostile but fixable input (2026-11-25, team) | Strip, flag, still fix: hidden instructions are removed and flagged; a fix passing V1–V6 still ships. Escalate only on overlap with the bug claim, policy pressure (≥ 3 security DENYs, POL-24) or taint from an actual exposure; risk = max(code, model) and never blocks alone. S08 → FIXED with flags; S09 → FIXED with flags unless overlap or POL-24 | Resolves POL-14 vs S08 (J-02, T-16); matches the user's choice | 04, 05 |
| D15 | Team split (2026-11-25, team) | Sandbox (P2-05) moves to Person 2 (Ruthler), **agreed by Ruthler on 2026-11-25**; Person 1 reviews it (P2-12b). Fallback rule for > 6 h absence | Person 1 was a single point of failure (J-07) | 06, 11 |
| D16 | Swarm size (2026-11-25, Person 1) | As many parallel agents as each phase needs; tiers stay haiku / sonnet / opus / fable as in CLAUDE.md | Speed; the user's instruction overrides the cap in 07 §5 | 07 §5 |
| D17 | Autonomous run (2026-11-25, Person 1) | Person 1's session runs the phases one after another, without check-ins, as soon as each phase may start. Questions for the user wait until the end. Otherwise the session takes the safest option and records it as a lead decision. Kickoff rules are unchanged; Phase 7 and P6-09 (repository public, submission) still need the user's go | The user's instruction | 13 §2 |
| D18 | Task board (2026-11-27, the user's instruction; Ruthler agreed, as reported by Elyass Shinwari) | `NOTE_FOR_RUTHLER.md` is the live task board. Both sessions `git pull` and claim a task there (or push its `p1/`/`p2/` branch) before starting it, and never start a task the other has claimed. Person 1's session may take any Person 2 task when that makes the work easier; it changes the owner on the board and pushes at once. Phase 2: Person 1's session takes P2-03, 05, 06b, 07, 09, 10, 11, 15, 17, 18 and 12b; Ruthler keeps P2-00, P2-12, P2-20, H3, H5, H6. Changes D15 for the sandbox | Avoids duplicate work between two Claude sessions; one integrator on the G2 critical path; Ruthler keeps the tasks where a second person adds independence or human access | `NOTE_FOR_RUTHLER.md`; 14 §1 |
| D19 | API spend cap (2026-11-27, the user's instruction) | SENTINEL's Anthropic API spend stays at or below **€150 in total, tax included**. Because the Console counts US dollars before tax, the binding figure is **$120**: a lifetime cap in code that configuration can lower but never raise (14 L194), plus a $120 monthly spend limit on SENTINEL's workspace in the Console (the user's step; on 2026-12-01 the monthly limit resets, so the in-code lifetime cap carries the total). The per-run and daily caps stay ($2 and $40, 03 §7); phase envelopes keep Phase 5 funded (L194). Claude Code's development agents do not use this key. | The user's instruction; €150 at any plausible EUR/USD rate with up to 21 % VAT |
| D20 | Development-agent model tiers in Person 1's sessions (2026-11-29, the user's instruction) | In Person 1's Claude Code sessions, **Fable 5.2 replaces Opus 5.5** for every hard or safety-critical task and for every review; Sonnet 5.5 stays for medium work and Haiku 5.5 for easy work. Applied from 11:02 UTC: the P3-08 review, started on Opus, was stopped and restarted on Fable. Person 2's sessions keep the `CLAUDE.md` tiers. P6-07 was already a Fable task; it is no longer a different model from the hard-tier workers, so its independence rests on a fresh agent that receives the code and not the workers' conclusions, and its report says so. SENTINEL's runtime routing (`sentinel.toml`) is not changed by this decision: the runtime agent uses the API key under D19, not the user's subscription. | The user's weekly usage was close to its limit, and only the Fable allowance can be reset. |

**Authority (after P1-07).** The plan files in `docs/plan/` are the working specification, and sessions follow them. The binding decisions are D1–D19 above, the lead's decisions in the [P1-07 register](../reviews/P1-07_resolutions.md) §1 (= D12–D16) and §7a, and the Phase 2 lead decisions in [13](13_PHASE2_KICKOFF.md) §2; all of them are carried into the plan files. The rest of the register is the record of how each review finding was resolved. If a plan file contradicts one of the binding decisions, the decision wins and the plan file is corrected.

## 4. Timeline (UTC)
| When | T | Milestone |
|---|---|---|
| 2026-11-23 | — | **Team formation closed** (registration confirmed 2026-11-25, H1) · Phase 0 plan pushed |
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
| 7 | Demo video (explicit go only) | 5 h of work within T+53 → T+65, parallel to 6 | ≤ 3:00, one real unattended run, reviewed |
| — | Contingency | ≈ 7 h | Includes the 2 h submission buffer |

Details: [`06_PHASE_PLANS.md`](06_PHASE_PLANS.md). Swarm and model tiers: [`07_SWARM_PLAN.md`](07_SWARM_PLAN.md).

**Gate G0 (kickoff).** Before any code is written or committed, `date -u` must show ≥ 2026-11-27 18:00 UTC. The only exception would be a written organizer announcement archived in `REQUIREMENTS_TRACKER.md`. The GitHub sandbox repo must also still hold only GitHub's defaults at T+0: fixtures and workflows are project code (J-17). "Only defaults" means zero commits (13 §2 L7).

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
| H1 | Confirm the team (Elyass Shinwari + Ruthler) is registered — **done: confirmed by Person 1 on 2026-11-25** (team formation closed 2026-11-23) | before G1 |
| H2 | Anthropic account for the runtime agent: its **own workspace and a workspace-scoped API key**; a **$120 monthly spend limit on that workspace as the backstop** (D19; the in-code POL-16 budget with its $120 lifetime cap is the primary guard). See 12 §7 and C1/C14 | 2026-11-27 |
| H3 | Create an empty GitHub sandbox repo for SENTINEL's demo PRs and **leave it empty (GitHub defaults only) until T+0** (J-17). Repo settings (T-05): default workflow permissions read-only; no repo or org secrets; a ruleset on `main` with **no bypass actors (admins included)**, PR required, force-push and deletion blocked. Fine-grained token for that one repository only. **Canonical permission list** (04 §6 and 11 H3 repeat it): Contents read/write, Pull requests read/write, Issues read (intake only; SENTINEL never writes to issues — replies stay local drafts), Actions read, Metadata read; **no Workflows, Administration, Secrets or any other permission**; expiry ≤ 7 days. Keep the token only in a local `.env` after kickoff — never in chat or git | 2026-11-27 |
| H4 | Keep this repo private until Phase 6; making it public is irreversible and happens only on your go | Phase 6 |
| H5 | Ask the organizers on Discord. **Narrowed by P1-08 (2026-11-26):** the brief answers the submission form (R-27) and `.agentware.toml` (R-28); still to ask: **how the safety bonus combines with the base score** (J-06). The Trap Pack format arrives at kickoff | 2026-11-26 |
| H6 | Install and test a screen recorder (e.g. OBS) for Phase 7 | 2026-11-29 |
| H7 | Both team members read 02 and 03 — judges check that someone on the team can explain how it works; before G6 each person gives a recorded 10-minute walkthrough of the other person's half (J-18, P6-10) | before Phase 6 |
| H8 | Developer machine ready (Person 1): uv, Python 3.12, gh installed; Docker and bubblewrap network blocking checked by Person 1 on 2026-11-25 (`NO_NETWORK_OK`). Command output: `PHASE_REPORTS.md`, "Phase 1 — Person 1", EVIDENCE. `gh auth login` still to do by hand | 2026-11-27 |

## 8. Document map
| File | Purpose |
|---|---|
| [01_STRATEGY.md](01_STRATEGY.md) | Idea comparison, weighted matrix, competition analysis, judging scorecard |
| [02_PRODUCT_SPEC.md](02_PRODUCT_SPEC.md) | Problem, workflow, outcomes, stop conditions, scope, metrics, demo, judge path |
| [03_ARCHITECTURE.md](03_ARCHITECTURE.md) | Components, state machine, tools, models and cost, sandbox, data, stack, layout |
| [04_SAFETY_DESIGN.md](04_SAFETY_DESIGN.md) | Threat model, guardrails, injection defence, kill switch, monitoring, audit |
| [05_TEST_STRATEGY.md](05_TEST_STRATEGY.md) | Test layers, scenarios S01–S19 (S17–S19 held out), reliability matrix, kill tests, Trap Pack, measurement |
| [06_PHASE_PLANS.md](06_PHASE_PLANS.md) | Tasks, dependencies, owners and gates per phase |
| [07_SWARM_PLAN.md](07_SWARM_PLAN.md) | Development swarm: model tiers, roster, protocol, budget |
| [08_RISK_REGISTER.md](08_RISK_REGISTER.md) | Risks, mitigations, owners |
| [09_PROMPT_SKETCHES.md](09_PROMPT_SKETCHES.md) | Runtime prompt sketches for triage, reproducer, fixer, security reviewer, reporter |
| `10_SCENARIOS.md` (Person 2, P1-06) | Scenario specifications S01–S16. The held-out S17–S19 are **not** in it: they stay outside the repository, only their SHA-256 hashes are committed (P2-20), and P5-01 reveals them |
| [11_TEAM_SPLIT.md](11_TEAM_SPLIT.md) | Which team member owns which task, directory and gate |
| [12_LLM_API_FACTS.md](12_LLM_API_FACTS.md) | Sourced Anthropic API facts (model IDs, prices, caching, errors, spend limits), checked in P1-07b |
| [13_PHASE2_KICKOFF.md](13_PHASE2_KICKOFF.md) | Person 1's Phase 2 kickoff kit: lead decisions L1–L17, T+0 runbook, task briefs, contingency without an API key |
| [`docs/reviews/`](../reviews/) | Phase 1 independent reviews (P1-02, P1-03), audits (P1-07a/b) and the P1-07 resolution register |
| [`HANDOFF_RUTHLER.md`](../../HANDOFF_RUTHLER.md) | Handoff for Ruthler (Person 2): what was agreed on 2026-11-25, current state, Person 2's next tasks, machine setup |
| `COMPETITION_CHECKLIST.md` · `REQUIREMENTS_TRACKER.md` · `PHASE_REPORTS.md` · `INCIDENT_JOURNAL.md` | Live tracking (repository root) |
| `CLAUDE.md` | Rules for every development session and subagent |

**ID prefixes:** R-NN requirements (tracker) · RK-NN risks (08) · TH-NN threats (04) · SG1–SG6 safety goals (04 §1) · G0–G7 gates · POL-NN policy rules (04) · S01–S19 scenarios · ST-NN stop conditions · V1–V6 verification · K/ESC/ADV/GH/SEC/AUD/NET/… tests (05) · J-NN and T-NN Phase 1 review findings (docs/reviews/)

## Changes in P1-07 (2026-11-25)
| Register IDs | Where |
|---|---|
| D12–D16 | §3 decisions D12–D16; D6 and D7 updated |
| J-06, J-17, J-18, T-05, C1, C14 | §7 H2, H3, H5, H7; gate G0 |
| J-11, J-12, J-22 | D5, D7 |
| A8, A10, A11 | §8 document map, §5 Phase 7, H2 budget wording |
| — | H8 added: Person 1 machine readiness (evidence still to be added to PHASE_REPORTS.md, P1-09) |
| P1-07W consistency fixes | C-01 (H3 canonical token list), C-03 (D12, §8), C-13 (§1, D2, D8), C-19 (§8), C-23 (H8), C-24 (Authority after §3), J-07 (H1, §4) |
