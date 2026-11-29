# 11 — Team Split: who does what

> **Planning record.** This file was written before or during the build to plan the work, and it is kept for transparency (decision L-L17). Where it differs from the shipped project, the README, `AGENT.md`, `SAFETY.md`, the code and the committed traces are authoritative.

> **Live ownership (D18, from 2026-11-27):** the task board in [`NOTE_FOR_RUTHLER.md`](../../NOTE_FOR_RUTHLER.md) overrides the owner columns below. Both sessions `git pull` and claim a task there before starting it.

Two people, two Claude Code sessions, one `main`. This file assigns every task in [`06_PHASE_PLANS.md`](06_PHASE_PLANS.md) and every team action in [`00_MASTER_PLAN.md`](00_MASTER_PLAN.md) §7 to one owner.

| | **Person 1** — "Engine & Safety" | **Person 2** — "Inputs, Outputs & Proof" |
|---|---|---|
| Owns | What the agent *thinks and is allowed to do*: contracts, orchestrator, LLM client, prompts, ToolGate/policy, kill switch | What goes *in* and comes *out*, and the proof it works: intake, sandbox (D15), fixtures/scenarios, forge (local + GitHub), CLI, dashboard, audit, Trap Pack, docs, video |
| Directories | `src/sentinel/domain/` · `orchestrator/` · `llm/` · `tools/` (gate) · `policy/` · `killswitch/` · `prompts/` | `src/sentinel/intake/` · `forge/` · `sandbox/` (D15, agreed 2026-11-25) · `tools/` (repo tools) · `storage` · `audit/` · `monitor/` · `report/` (P0 report templates, P3-06b) · `cli.py` · `fixtures/` · `trap_pack/` · `traces/` · README / AGENT.md / SAFETY.md |
| Integrator role | **Merges to `main`** and runs the gate checks | Reviews Person 1's safety-critical code (with a fresh Opus agent); Person 1 reviews the sandbox |

**Why this split:** the two halves meet at one interface (the contracts in `domain/`), so the two sessions rarely touch the same file. Safety-critical code sits on one side and gets reviewed by the other, which satisfies the "different reviewer" rule in `CLAUDE.md`.

**Choosing roles:** decide together who is Person 1 and who is Person 2, and write it here before kickoff: Person 1 = Elyass Shinwari · Person 2 = Ruthler

---

## Working rules for two people
1. **Each person runs their own Claude Code session** (their own lead) on their own branch: `p1/<task-id>` and `p2/<task-id>`. Subagents run in worktrees as described in `07_SWARM_PLAN.md`.
2. **Contracts first.** Person 1 writes `domain/` (P2-02) in the first ~1.5 h after kickoff (estimates are in [06](06_PHASE_PLANS.md); the "Est. (h)" column below repeats them). Person 2 builds fixtures and scenarios in that time, then builds against the contracts. A contract change needs both people to agree, and Person 1 makes the edit.
3. **Merging:** open a PR to `main`. Person 1 merges one branch at a time and runs the full suite plus the secret scan after each merge. If Person 1 is asleep, Person 2 merges under the same rules.
4. **Sync points (15 min):** at kickoff, at each gate (G2–G6), and every ~6 h in between. Each person posts what is done (with evidence), what is blocked and their next task.
5. **Sleep in shifts** so a human is always awake during the 72 h: Person 1 sleeps T+14 → T+20 and T+32 → T+38; Person 2 sleeps T+20 → T+26 and T+44 → T+50. The shifts never overlap, and every gate closer is awake at their gate (G2 Person 1 at T+12, G3 Person 2 at T+27, G4 Person 1 at T+43, G5 Person 1 at T+53, G6 Person 2 at T+60). Before sleeping, write a one-line NEXT ACTION in `PHASE_REPORTS.md`.
   **Awake-hours check** (assumes a person's tasks pause while they sleep):
   - Phase 3: Person 1 is awake T+12 → T+14 and T+20 → T+27. P3-05 and P3-06a therefore start at T+12 (P3-05 builds on the P2-02 contract, 06); P3-02 and P3-08 start at T+20, P3-12 follows P3-02, and P3-11 ends ≈ T+25.5, about 1.5 h before G3. Person 2 merges while Person 1 sleeps (rule 3) and closes G3 after waking at T+26; P3-10 runs T+26 → T+27.5 and is not a G3 condition.
   - Phase 4: Person 1's P4-01, P4-02 and P4-05 run in parallel T+27 → T+30, before the T+32 sleep; P4-10 runs T+38 → T+40.5, before G4 at T+43.
   - Phase 5 (**open, decide at the next sync; also note that this plan keeps Person 1 awake from T+38 to T+72 (34 h), so add a rest window for Person 1 in Phase 6 if the work allows (P1-07V G-c)**): Person 2 sleeps T+44 → T+50 while owning P5-02, P5-03 and P5-05, so G5 would slip to ≈ T+57. Either Person 1 starts the P5-02 and P5-03 runs from Person 2's prepared commands and launches the fresh P5-05 judge in that window (G5 stays at T+53), or G5 moves into the contingency.
6. **D15 fallback.** If either person is unavailable for more than 6 h, the other takes over merging and that person's next critical-path task. P2-05 (sandbox) is Person 2's: Ruthler agreed on 2026-11-25 ([handoff](../../HANDOFF_RUTHLER.md)). Person 1 launches the P2-12b sandbox review (different-reviewer rule); if Person 1 builds P2-05 under this fallback, Person 2 launches it instead.
7. **Shared files:** `COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md` and `REQUIREMENTS_TRACKER.md` are edited only by the person closing the gate (see the tables below). Everyone else adds notes in their PR description. `pyproject.toml` and `uv.lock` are edited only by the lead (Person 1); anyone else requests a dependency in the PR description and gives the reason (13 §2 L5).

---

## Before kickoff (now → 2026-11-27 18:00 UTC) — planning only, no code

Est. (h) for P1-xx tasks: planning estimate, same numbers as [06](06_PHASE_PLANS.md) Phase 1. H-tasks are small team actions.

| ID | Task | Owner | Due | Est. (h) — planning estimate |
|---|---|---|---|---|
| H1 | Confirm team registration (team formation closed 2026-11-23) — **done 2026-11-25** | **Person 1** | before G1 | 0.2 |
| H2 | Anthropic account for SENTINEL: **own workspace and a workspace-scoped API key** (C14); **$150 monthly Console spend limit as a backstop** (the monthly limit is not a per-run guard; the in-code POL-16 budget is the primary guard); re-set the Console limit on 2026-12-01 if live runs continue (C1) | **Person 1** | 11-27 | 0.5 |
| H3 | GitHub sandbox repo, **left empty (GitHub defaults only) until T+0** (J-17; part of gate G0), + fine-grained token + branch protection. Repo settings (T-05): default workflow permissions read-only; workflows declare `permissions: contents: read`; no repo or org secrets; ruleset on `main` with no bypass actors (admins included), force-push and deletion blocked. Token (T-05; canonical list in 00 §7 H3): that one repository only; Contents read/write, Pull requests read/write, Issues read (intake only; SENTINEL never writes to issues — replies stay local drafts), Actions read, Metadata read; **no Workflows, Administration, Secrets or any other permission**; expiry ≤ 7 days; `doctor` prints permission names only | **Person 2** | 11-27 | 1.0 |
| H4 | Keep this repo private until Phase 6; making it public is irreversible and happens only on a joint go (P6-09) | **both** (Person 1 holds the rule; both agree before any change) | standing rule until Phase 6 | 0 |
| H5 | Ask organizers on Discord: **how the safety bonus combines with the base score** (J-06). Submission form and `.agentware.toml` are answered by the brief (P1-08, R-27, R-28) | **Person 2** | 11-26 | 0.3 |
| H6 | Install and test a screen recorder (OBS) | **Person 2** | 11-29 | 0.5 |
| H7 | Read 02_PRODUCT_SPEC and 03_ARCHITECTURE | **both** | before Phase 6 | 1.0 |
| H8 | Developer machine ready: uv, Python 3.12, gh installed; Docker and bubblewrap network blocking checked (`NO_NETWORK_OK`, 2026-11-25; the command output goes into `PHASE_REPORTS.md` with P1-09); `gh auth login` by hand | **Person 1** | 11-27 | 0.3 |
| P1-01 | Re-verify official rules, update tracker | Person 2 | 11-25 | 1.0 |
| P1-02 | Independent strategy/architecture review (judge sim) | Person 1 | 11-26 | 2.0 |
| P1-03 | Independent threat-model review | Person 1 | 11-26 | 2.0 |
| P1-04 | Problem validation: ≥ 3 public sources + one on support tickets becoming bug reports (J-19) | Person 2 | 11-26 | 1.5 |
| P1-05 | Prompt sketches → `09_PROMPT_SKETCHES.md` | Person 1 | 11-26 | 2.0 |
| P1-06 | Scenario specs S01–S16 → `10_SCENARIOS.md` (the held-out S17–S19 are not in it: P2-20) | Person 2 | 11-26 | 3.0 |
| P1-07 | Integrate review findings into the docs | Person 1 | 11-26 | 2.0 |
| P1-08 | Reconcile the full brief and rubric (published 11-26) | **both** — Person 2 reads and drafts, Person 1 approves | 11-26 | 1.0 |
| P1-09 | Phase 1 report, checklist, push | Person 1 | 11-26 | 0.5 |
| — | **Agree D15:** Ruthler confirms taking the sandbox (P2-05) — **done 2026-11-25** | **both** | next sync, before 11-27 | 0.2 |

---

## Phase 2 — Core engine and safety skeleton (T+0 → T+12) · gate G2 closed by Person 1

Walking skeleton of all four safety capabilities by G2 (D12): P2-14, P2-15, P2-16, P2-17. Each piece sits in the owner's directories: policy and kill switch with Person 1; event page and audit with Person 2.

| ID | Task | Owner | Est. (h) — planning estimate |
|---|---|---|---|
| P2-00 | Trap Pack quick triage (≤ 30 min) | **Person 2** (shares the catalogue with Person 1) | 0.5 |
| P2-01 | Bootstrap: `uv`, skeleton, `.gitignore`, `.env.example`, ruff/pytest, CI | Person 1 | 0.5 |
| P2-02 | Contracts: domain models + interfaces | Person 1 | 1.0 |
| P2-03 | Storage (SQLite) + event bus + audit writer (incl. the HMAC chain, 14 L82) | Person 2 | 2.0 |
| P2-04 | LLM client (routing, retries, cost, caching, scripted model) | Person 1 | 2.0 |
| P2-05 | Sandbox: **Docker only** (D13); worktree mounted read-only without `.git`, only size-capped tmpfs (`/tmp`, HOME) writable, `PYTHONDONTWRITEBYTECODE=1`, `-p no:cacheprovider`, limits, kill by container label. **Agreed by Ruthler (D15, 2026-11-25)**; Person 1 reviews (P2-12b) | **Person 2** | 2.0 |
| P2-06a | ToolGate + policy engine v1 (incl. POL-23; the minimal POL-09 check moved to P2-06c, 13 §2 L57) | Person 1 | 2.0 |
| P2-06b | Repo tools (`repo_read`, `run_tests`, …) + host-git hardening (POL-22) | Person 2 | 1.0 |
| P2-06c | Write-policy pack: minimal POL-06…10, POL-21 and the redactor (13 §2 L57) | Person 1 | 1.5 |
| P2-07 | Fixture repo + S01 seeder + plain-text report | Person 2 | 1.0 |
| P2-08 | Orchestrator: state machine, bounded loops, verification V1–V5 | Person 1 | 2.0 |
| P2-09 | Local forge + commit/push/PR | Person 2 | 1.0 |
| P2-10 | CLI v1 (`doctor`, `ingest --profile`, `serve`, `status`, `stop`, `rearm`, `trace show`; 13 §2 L29, L45, L46) | Person 2 | 1.5 (14 L148) |
| P2-11 | Tests: unit, integration, live end-to-end S01 | Person 2 | 1.5 |
| P2-12 | Independent review of orchestrator and ToolGate, plus P2-04, P2-06c, P2-14, P2-16 and P2-19 (13 §2 L10) | **Person 2** (launches two fresh Opus reviewers in parallel) | 1.5 |
| P2-12b | Independent review of the sandbox, then of P2-03, P2-06b, P2-09, P2-10, P2-15 and P2-17 (different-reviewer rule; 13 §2 L10) | **Person 1** (launches fresh Opus reviewers); Person 2 instead if Person 1 built P2-05 (rule 6) | 1.5 |
| P2-13 | Fix findings, gate run, report, tag `phase-2-pass` | Person 1 | 1.0 |
| P2-14 | Skeleton: policy decisions with rule IDs in the trace | Person 1 | 0.5 |
| P2-15 | Skeleton: minimal live event page, with the T-03/T-18 protections from its first version (`textContent` only, strict CSP, no token in page JS, Host allowlist, cookie auth; HOST-01) | Person 2 | 1.5 |
| P2-16 | Skeleton: `stop` + STOP file, measured latency | Person 1 (CLI wrapper in P2-10 is Person 2's) | 1.0 |
| P2-17 | Skeleton: hash chain + `trace verify` | Person 2 | 1.0 |
| P2-18 | Labelled replay (render-only) | Person 2 | 1.0 |
| P2-19 | `judge` profile (Haiku triage, Sonnet fixer, low caps) | Person 1 | 0.5 |
| P2-20 | Held-out scenarios S17–S19: from kickoff a separate agent that never sees the prompts writes them and keeps them outside the repository; only their SHA-256 hashes are committed; P5-01 reveals them | Person 2 | 1.0 |

## Phase 3 — Integrations (T+12 → T+27) · gate G3 closed by Person 2

| ID | Task | Owner | Est. (h) — planning estimate |
|---|---|---|---|
| P3-01 | Intake adapters: eml, html, pdf, transcripts, md/txt | Person 2 | 3.0 |
| P3-02 | Injection-signal detectors | Person 1 | 2.0 |
| P3-03 | Inbox watcher, run queue, per-repo lock, dedupe (POL-19) | Person 1 | 3.0 |
| P3-04 | GitHub forge + GitHub issue intake (POL-26); the first live agent PR waits for P3-12 | Person 2 | 4.0 |
| P3-05 | Triage step + routing to NO_ACTION / NEEDS_INFO / ESCALATED | Person 1 | 2.0 |
| P3-06a | Security review step (V6) | Person 1 | 2.0 |
| P3-06b | Report templates: PR body, reply drafts (POL-25) | Person 2 | 1.5 |
| P3-07 | Scenario suite S01–S16 in every format | Person 2 | 4.0 |
| P3-08 | Prompt tuning on S01–S04, live | Person 1 | 3.0 |
| P3-09 | Local CI + GitHub Actions intake (P1 priority) | Person 2 | 2.0 |
| P3-10 | Trap Pack smoke run + gap list (only the written gap list is committed; raw artefacts wait for POL-27, P4-08) | Person 2 | 1.5 |
| P3-11 | End-to-end verification, local and GitHub | **Person 1** (verifies Person 2's integration) | 2.0 |
| P3-12 | Outbound guards before the first GitHub PR: minimal POL-10, POL-12, POL-25 enforcement and the D14 gate (a)(b)(c) | Person 1 | 1.5 |

Measurement starts at G3: n = 2, several fixture copies as separate repo IDs (J-15).

## Phase 4 — Safety & reliability (T+27 → T+43) · gate G4 closed by Person 1

| ID | Task | Owner | Est. (h) — planning estimate |
|---|---|---|---|
| P4-01 | Guardrails v2 (POL-05 diff-level, POL-06…09, POL-13, POL-20, POL-21; full POL-10, 12, 14, 15 and 24 after the P3-12 minimal versions) | Person 1 | 3.0 |
| P4-02 | Kill switch v2: all channels, watchdog, latency, `drill kill`, K10–K14 | Person 1 | 3.0 |
| P4-03 | Live monitoring: SSE API, dashboard, `watch` (P1), STOP buttons | Person 2 | 3.0 |
| P4-04 | Audit v2: blobs, anchored chain head, renderer | Person 2 | 2.0 |
| P4-05 | Reliability: error classes, retries, timeouts, crash recovery | Person 1 | 3.0 |
| P4-06 | Reliability matrix + kill tests K01–K14 | Person 2 | 2.5 |
| P4-07 | Red team + independent safety audit, **one fresh Opus task** (J-16; replaces P4-07 and P4-09) | **Person 2** (attacks Person 1's code) | 4.0 |
| P4-08 | Full Trap Pack run + `tests/trap_pack/RESULTS.md` (pointer at `trap_pack/RESULTS.md`) + root causes; POL-27 export gate | Person 2 | 2.5 |
| P4-10 | Fix findings, regression tests, tag `phase-4-pass` | Person 1 | 2.5 |

## Phase 5 — Validation (T+43 → T+53) · gate G5 closed by Person 1 · feature freeze

| ID | Task | Owner | Est. (h) — planning estimate |
|---|---|---|---|
| P5-01 | Measurement runs (suite, n = 2; held-out S17–S19 first committed from Person 2's sealed files and checked against the P2-20 hashes, then reported separately) + model-routing comparison | Person 1 | 2.5 |
| P5-02 | Main demo scenario on GitHub × 3 (spine ≤ 90 s) | Person 2 | 2.5 |
| P5-03 | Adversarial workflow (S08, S09, S10) + monitoring check; S09 expected: FIXED via PR with the authority claim flagged, or ESCALATED on overlap (D14 a) / POL-24 | Person 2 | 2.0 |
| P5-04 | Kill switch on a live run; drill × 10 | Person 1 | 2.0 |
| P5-05 | Judge simulation from the README in a clean environment | **Person 2** (fresh Opus agent; Person 2 did not write the engine) | 2.0 |
| P5-06 | Fix critical findings, stabilise demo | Person 1 | 2.0 |
| P5-07 | Re-run acceptance, results document, tag `phase-5-pass` | Person 1 | 1.5 |

## Phase 6 — Submission (T+53 → T+60) · gate G6 closed by Person 2

| ID | Task | Owner | Est. (h) — planning estimate |
|---|---|---|---|
| P6-01 | README, AGENT.md, SAFETY.md from the code | Person 2 | 1.5 |
| P6-02 | Claims audit: every claim ↔ code/test/trace | **Person 1** (checks Person 2's docs) | 1.0 |
| P6-03 | Timed cold start (< 15 min) in a clean VM or a fresh user account with Docker (or a container with access to a Docker daemon), never a plain container without Docker | Person 2 | 1.0 |
| P6-04 | Secret scan (tree + full history) | Person 1 | 0.5 |
| P6-05 | `.agentware.toml`, SPDX headers, licence checks | Person 1 | 0.5 |
| P6-06 | Curate real traces (success, failure, refusal, kill, traps); POL-27 scan | Person 2 | 1.5 |
| P6-07 | Final independent evaluation (Fable) | Person 1 | 1.5 |
| P6-08 | Fix the top three weaknesses | Person 1 | 1.5 |
| P6-09 | Make repo public + submit | **both, together** — irreversible, needs both to agree | 0.5 |
| P6-10 | Recorded 10-minute walkthrough of the other person's half (J-18), before G6 | **both** (each person gives one) | 0.5 |

## Phase 7 — Demo video (only on explicit go; 5 h of work within T+53 → T+65, parallel to Phase 6)

| ID | Task | Owner | Est. (h) — planning estimate |
|---|---|---|---|
| P7-01 | Storyboard and script (≤ 2:50) | Person 2 | 1.0 |
| P7-02 | Recording environment | Person 2 | 0.5 |
| P7-03 | Record a real unattended run | **both** — Person 1 drives the run, Person 2 records | 1.5 |
| P7-04 | Edit (cuts only, speed-ups labelled) | Person 2 | 1.5 |
| P7-05 | Honesty review against the traces | Person 1 | 0.5 |

---

## Workload at a glance

Counts are tasks in Phases 2–6 in the tables above; joint tasks (P6-09, P6-10) are counted once under "Joint". Est. (h) is the sum of the column for the same tasks (planning estimate; tasks run in parallel, see 06).

| | Person 1 | Person 2 | Joint |
|---|---|---|---|
| Tasks in Phases 2–6 (63 in all) | 31 | 30 | 2 (P6-09, P6-10) |
| Est. (h), sum — planning estimate | 53.5 | 55.5 | 1.0 |

| | Person 1 | Person 2 |
|---|---|---|
| Hard (Opus-tier) work | Orchestrator, LLM, policy, kill switch, prompts | Sandbox (D15), reviews, red team, judge simulation (run via Opus agents) |
| Gates closed | G2, G4, G5 | G3, G6 |
| Irreversible actions | Joint (repo public, submit) | Joint |

The task count is close, but the work is different. Most of Person 2's tasks are Sonnet-tier and can run in parallel. Person 1's tasks are harder and many of them run one after another (P2-02 → P2-08), which is the critical path. **If Person 1's critical path slips, Person 2 takes P3-02 (signals) and P4-05 (reliability) first.** If either person is unavailable for more than 6 h, the other takes over merging and that person's next critical-path task (D15).

---

## Changes in P1-07 (2026-11-25)
Register IDs applied to this file: D12, D13 (sandbox directory ownership), D15 (P2-05 to Person 2, fallback rule), J-01, J-04, J-05, J-06 (H5), J-07, J-13, J-15, J-16, J-17 (H3), J-18 (P6-10), J-19 (P1-04), A1 (H4), A2 (P3-06a/b), A3 (recount), A4, A5, A9, C1 and C14 (H2), T-05 (H3), Q8 (06 only).
P1-07W consistency fixes: C-01 (H3), C-03 (P1-06, P2-20, P5-01), C-04 (P3-04, P3-10, new P3-12, P4-01, workload recount), C-05 (P2-15, workload recount), C-06 (rule 5, awake-hours check), C-10 (P6-03), C-13 (P4-03), C-15 (P2-05), C-22 (rule 6, P2-12b, new H8 row); J-07 (H1).
