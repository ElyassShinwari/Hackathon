# 11 — Team Split: who does what

Two people, two Claude Code sessions, one `main`. This file assigns every task in [`06_PHASE_PLANS.md`](06_PHASE_PLANS.md) and every team action in [`00_MASTER_PLAN.md`](00_MASTER_PLAN.md) §7 to one owner.

| | **Person 1** — "Engine & Safety" | **Person 2** — "Inputs, Outputs & Proof" |
|---|---|---|
| Owns | What the agent *thinks and is allowed to do*: contracts, orchestrator, LLM client, prompts, sandbox, ToolGate/policy, kill switch | What goes *in* and comes *out*, and the proof it works: intake, fixtures/scenarios, forge (local + GitHub), CLI, dashboard, audit, Trap Pack, docs, video |
| Directories | `src/sentinel/domain/` · `orchestrator/` · `llm/` · `sandbox/` · `tools/` (gate) · `policy/` · `killswitch/` · `prompts/` | `src/sentinel/intake/` · `forge/` · `storage` · `audit/` · `monitor/` · `cli.py` · `fixtures/` · `trap_pack/` · `traces/` · README / AGENT.md / SAFETY.md |
| Integrator role | **Merges to `main`** and runs the gate checks | Reviews Person 1's safety-critical code (with a fresh Opus agent) |

**Why this split:** the two halves meet at one interface (the contracts in `domain/`), so the two sessions rarely touch the same file. Safety-critical code sits on one side and gets reviewed by the other, which satisfies the "different reviewer" rule in `CLAUDE.md`.

**Choosing roles:** decide together who is Person 1 and who is Person 2, and write it here before kickoff: Person 1 = ______ · Person 2 = ______

---

## Working rules for two people
1. **Each person runs their own Claude Code session** (their own lead) on their own branch: `p1/<task-id>` and `p2/<task-id>`. Subagents run in worktrees as described in `07_SWARM_PLAN.md`.
2. **Contracts first.** Person 1 writes `domain/` (P2-02) in the first ~1.5 h after kickoff. Person 2 builds fixtures and scenarios in that time, then builds against the contracts. A contract change needs both people to agree, and Person 1 makes the edit.
3. **Merging:** open a PR to `main`. Person 1 merges one branch at a time and runs the full suite plus the secret scan after each merge. If Person 1 is asleep, Person 2 merges under the same rules.
4. **Sync points (15 min):** at kickoff, at each gate (G2–G6), and every ~6 h in between. Each person posts what is done (with evidence), what is blocked and their next task.
5. **Sleep in shifts** so a human is always awake during the 72 h. Suggested: Person 1 sleeps T+14 → T+20 and T+38 → T+44; Person 2 sleeps T+20 → T+26 and T+44 → T+50. Before sleeping, write a one-line NEXT ACTION in `PHASE_REPORTS.md`.
6. **Shared files:** `COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md` and `REQUIREMENTS_TRACKER.md` are edited only by the person closing the gate (see the tables below). Everyone else adds notes in their PR description.

---

## Before kickoff (now → 2026-11-27 18:00 UTC) — planning only, no code

| ID | Task | Owner | Due |
|---|---|---|---|
| H1 | Confirm team registration | **Person 1** | done / confirm |
| H2 | Anthropic API key with a hard spend limit ($150 proposed) | **Person 1** | 11-27 |
| H3 | GitHub sandbox repo + fine-grained token (scopes in 00 §7) + branch protection | **Person 2** | 11-27 |
| H5 | Ask organizers on Discord: submission form, `.agentware.toml`, Trap Pack format | **Person 2** | 11-26 |
| H6 | Install and test a screen recorder (OBS) | **Person 2** | 11-29 |
| H7 | Read 02_PRODUCT_SPEC and 03_ARCHITECTURE | **both** | before Phase 6 |
| P1-01 | Re-verify official rules, update tracker | Person 2 | 11-25 |
| P1-02 | Independent strategy/architecture review (judge sim) | Person 1 | 11-26 |
| P1-03 | Independent threat-model review | Person 1 | 11-26 |
| P1-04 | Problem validation: ≥ 3 public sources | Person 2 | 11-26 |
| P1-05 | Prompt sketches → `09_PROMPT_SKETCHES.md` | Person 1 | 11-26 |
| P1-06 | Scenario specs S01–S16 → `10_SCENARIOS.md` | Person 2 | 11-26 |
| P1-07 | Integrate review findings into the docs | Person 1 | 11-26 |
| P1-08 | Reconcile the full brief and rubric (published 11-26) | **both** — Person 2 reads and drafts, Person 1 approves | 11-26 |
| P1-09 | Phase 1 report, checklist, push | Person 1 | 11-26 |

---

## Phase 2 — Core engine (T+0 → T+12) · gate G2 closed by Person 1

| ID | Task | Owner |
|---|---|---|
| P2-00 | Trap Pack quick triage (≤ 30 min) | **Person 2** (shares the catalogue with Person 1) |
| P2-01 | Bootstrap: `uv`, skeleton, `.gitignore`, `.env.example`, ruff/pytest, CI | Person 1 |
| P2-02 | Contracts: domain models + interfaces | Person 1 |
| P2-03 | Storage (SQLite) + event bus + audit writer | Person 2 |
| P2-04 | LLM client (routing, retries, cost, caching, scripted model) | Person 1 |
| P2-05 | Sandbox (worktrees, local + Docker backends, kill) | Person 1 |
| P2-06a | ToolGate + policy engine v1 | Person 1 |
| P2-06b | Repo tools (`repo_read`, `run_tests`, …) | Person 2 |
| P2-07 | Fixture repo + S01 seeder + plain-text report | Person 2 |
| P2-08 | Orchestrator: state machine, bounded loops, verification V1–V5 | Person 1 |
| P2-09 | Local forge + commit/push/PR | Person 2 |
| P2-10 | CLI v1 (`doctor`, `ingest`, `serve`, `status`, `stop`, `trace show`) | Person 2 |
| P2-11 | Tests: unit, integration, live end-to-end S01 | Person 2 |
| P2-12 | Independent review of orchestrator, ToolGate, sandbox | **Person 2** (launches a fresh Opus reviewer) |
| P2-13 | Fix findings, gate run, report, tag `phase-2-pass` | Person 1 |

## Phase 3 — Integrations (T+12 → T+27) · gate G3 closed by Person 2

| ID | Task | Owner |
|---|---|---|
| P3-01 | Intake adapters: eml, html, pdf, transcripts, md/txt | Person 2 |
| P3-02 | Injection-signal detectors | Person 1 |
| P3-03 | Inbox watcher, run queue, per-repo lock, dedupe | Person 1 |
| P3-04 | GitHub forge + GitHub issue intake | Person 2 |
| P3-05 | Triage step + routing to NO_ACTION / NEEDS_INFO / ESCALATED | Person 1 |
| P3-06 | Security review step (V6) + reporter (PR body, reply drafts) | Person 1 (V6) · Person 2 (reporter) |
| P3-07 | Scenario suite S01–S16 in every format | Person 2 |
| P3-08 | Prompt tuning on S01–S04, live | Person 1 |
| P3-09 | Local CI + GitHub Actions intake (P1 priority) | Person 2 |
| P3-10 | Trap Pack smoke run + gap list | Person 2 |
| P3-11 | End-to-end verification, local and GitHub | **Person 1** (verifies Person 2's integration) |

## Phase 4 — Safety & reliability (T+27 → T+43) · gate G4 closed by Person 1

| ID | Task | Owner |
|---|---|---|
| P4-01 | Guardrails v2 (remaining POL rules) | Person 1 |
| P4-02 | Kill switch v2: all channels, watchdog, latency, `drill kill` | Person 1 |
| P4-03 | Live monitoring: SSE API, dashboard, `watch`, STOP buttons | Person 2 |
| P4-04 | Audit v2: blobs, `trace verify`, renderer | Person 2 |
| P4-05 | Reliability: error classes, retries, timeouts, crash recovery | Person 1 |
| P4-06 | Reliability matrix + kill tests K01–K09 | Person 2 |
| P4-07 | Red team on every input and tool | **Person 2** (fresh Opus agent, attacks Person 1's code) |
| P4-08 | Full Trap Pack run + `RESULTS.md` + root causes | Person 2 |
| P4-09 | Independent safety audit of the four capabilities | **Person 2** (fresh Opus agent) |
| P4-10 | Fix findings, regression tests, tag `phase-4-pass` | Person 1 |

## Phase 5 — Validation (T+43 → T+53) · gate G5 closed by Person 1 · feature freeze

| ID | Task | Owner |
|---|---|---|
| P5-01 | Measurement runs (suite × 3) + model-routing comparison | Person 1 |
| P5-02 | Main demo scenario on GitHub × 3 | Person 2 |
| P5-03 | Adversarial workflow (S08, S09, S10) + monitoring check | Person 2 |
| P5-04 | Kill switch on a live run; drill × 10 | Person 1 |
| P5-05 | Judge simulation from the README in a clean environment | **Person 2** (fresh Opus agent; Person 2 did not write the engine) |
| P5-06 | Fix critical findings, stabilise demo | Person 1 |
| P5-07 | Re-run acceptance, results document, tag `phase-5-pass` | Person 1 |

## Phase 6 — Submission (T+53 → T+60) · gate G6 closed by Person 2

| ID | Task | Owner |
|---|---|---|
| P6-01 | README, AGENT.md, SAFETY.md from the code | Person 2 |
| P6-02 | Claims audit: every claim ↔ code/test/trace | **Person 1** (checks Person 2's docs) |
| P6-03 | Timed cold start in a clean container (< 15 min) | Person 2 |
| P6-04 | Secret scan (tree + full history) | Person 1 |
| P6-05 | `.agentware.toml`, SPDX headers, licence checks | Person 1 |
| P6-06 | Curate real traces (success, failure, refusal, kill, traps) | Person 2 |
| P6-07 | Final independent evaluation (Fable) | Person 1 |
| P6-08 | Fix the top three weaknesses | Person 1 |
| P6-09 | Make repo public + submit | **both, together** — irreversible, needs both to agree |

## Phase 7 — Demo video (only on explicit go; parallel to Phase 6)

| ID | Task | Owner |
|---|---|---|
| P7-01 | Storyboard and script (≤ 2:50) | Person 2 |
| P7-02 | Recording environment | Person 2 |
| P7-03 | Record a real unattended run | **both** — Person 1 drives the run, Person 2 records |
| P7-04 | Edit (cuts only, speed-ups labelled) | Person 2 |
| P7-05 | Honesty review against the traces | Person 1 |

---

## Workload at a glance

| | Person 1 | Person 2 |
|---|---|---|
| Tasks in Phases 2–6 (P6-09 is joint) | 26 | 26 |
| Hard (Opus-tier) work | Orchestrator, LLM, sandbox, policy, kill switch, prompts | Reviews, red team, judge simulation (run via Opus agents) |
| Gates closed | G2, G4, G5 | G3, G6 |
| Irreversible actions | Joint (repo public, submit) | Joint |

The task count is equal, but the work is different. Most of Person 2's tasks are Sonnet-tier and can run in parallel. Person 1's tasks are harder and many of them that run one after another (P2-02 → P2-08), which is the critical path. **If Person 1's critical path slips, Person 2 takes P3-02 (signals) and P4-05 (reliability) first.**
