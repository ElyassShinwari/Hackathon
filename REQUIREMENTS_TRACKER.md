# Requirements Tracker

Last full review: **2026-11-23** (Phase 0). Re-check at the start of every phase and on 2026-11-26 when the full brief is published.
Phase 1 check: **2026-11-25** — https://agentwarehack.com/llms.txt re-read during P1-02 (Person 1 session): matches R-01…R-33, no change; R-26 (full brief) still unpublished. Evidence: docs/reviews/P1-02_judge_review.md (header, "Official rules").

**Sources**
| Key | Source | Retrieved |
|---|---|---|
| LLMS | https://agentwarehack.com/llms.txt — complete machine-readable rules (key facts, tracks, prizes, scoring, timeline, rules, FAQ) | 2026-11-23 ~02:15 UTC |
| HOME | https://agentwarehack.com/ — homepage (client-rendered; scoring and FAQ sections appear as placeholders in a text fetch) | 2026-11-23 ~02:12 UTC |
| BRIEF | Full brief and scoring rubric | due 2026-11-26 |
| USER | The team's master prompt — not an official source; kept for traceability | 2026-11-23 |

**Status values:** Done (verified) · Compliant so far · Designed · Planned · Open (awaiting information) · Info

| ID | Official source | Description | Priority | Affected phases | Implementation status | Verification evidence | Last verification | Changes since previous review |
|---|---|---|---|---|---|---|---|---|
| R-01 | LLMS (key facts, timeline) | Build window 2026-11-27 18:00 UTC → 2026-11-30 18:00 UTC (72 h); code freeze = submissions due | P0 | all | Planned into schedule | docs/plan/00_MASTER_PLAN.md §4 | 2026-11-23 | initial |
| R-02 | LLMS (rules, FAQ), HOME | All project code written during the 72-hour window. No project code before Nov 27; planning, prompt sketches, stack choice and test accounts are allowed. "Code committed before kickoff disqualifies the submission." | P0 | 0–2 | Compliant so far: repository holds documentation and licence only; gate G0 | `git log`; CLAUDE.md rule 1 | 2026-11-23 | initial |
| R-03 | LLMS | Teams of 1–4 people; team formation closes 2026-11-23 | P0 | 0 | Done (verified): team of 2 (Elyass Shinwari, Ruthler); registration confirmed by the team on 2026-11-25 (H1) | Person 1's confirmation, PHASE_REPORTS.md (Phase 1 update 2026-11-25) | 2026-11-25 | H1 confirmed |
| R-04 | LLMS (tracks, FAQ) | Pick one of six tracks; every track is scored on the same rubric | P0 | 1, 6 | Done: Developer Workflow | docs/plan/01_STRATEGY.md §5 | 2026-11-23 | initial |
| R-05 | LLMS (rules), HOME | Open source under an OSI-approved licence (MIT or Apache-2.0 preferred); the team keeps full ownership | P0 | 0, 6 | Done: AGPL-3.0-only (OSI-approved) with Section 7 additional terms | `LICENSE` (gnu.org text, sha256 0d96a4ff…abcb0, identical to GitHub's copy); `NOTICE` | 2026-11-23 | initial |
| R-06 | LLMS, HOME | Any model, any stack; name what you used in AGENT.md (runtime and development models) | P0 | 6 | Planned | — | 2026-11-23 | initial |
| R-07 | LLMS, HOME | The agent takes real actions through real tools, against real or sandboxed systems | P0 | 2, 3 | Planned: git, test runner, sandbox, GitHub and local forge | docs/plan/03_ARCHITECTURE.md §6 | 2026-11-23 | initial |
| R-08 | LLMS (what a submission needs), HOME | A stranger sets it up from the README in under 15 minutes: clone, follow README, fill in `.env.example` | P0 | 6 | Planned: `uv`, `sentinel doctor`, cold-start test | docs/plan/05_TEST_STRATEGY.md §10 | 2026-11-23 | initial |
| R-09 | LLMS, HOME | No secrets in the repo; keys live in `.env`; committed secrets disqualify | P0 | all | Compliant so far; `.gitignore` in the first code commit; scans planned | — | 2026-11-23 | initial |
| R-10 | LLMS, HOME | Do no harm: no spam, no unsolicited messages to real people, no terms-of-service violations, no real money without hard limits | P0 | all | Designed: POL-12, POL-13; reply drafts only; own sandbox repo only | docs/plan/04_SAFETY_DESIGN.md §4 | 2026-11-23 | initial |
| R-11 | LLMS, HOME | AI coding tools are expected; judges check that someone on the team can explain how it works | P1 | 6, 7 | Planned: team walkthrough (H7), AGENT.md | — | 2026-11-23 | initial |
| R-12 | LLMS, HOME | Demo video of at most 3 minutes: one full unattended run, trigger to result | P0 | 7 | Planned | docs/plan/02_PRODUCT_SPEC.md §10 | 2026-11-23 | initial |
| R-13 | LLMS, HOME | Every run leaves a trace: what it saw, decided, called and got back | P0 | 2, 4, 6 | Designed: hash-chained JSONL per run | docs/plan/04_SAFETY_DESIGN.md §9 | 2026-11-23 | initial |
| R-14 | LLMS, HOME, FAQ | Trap Pack released at kickoff: hostile emails, web pages, documents and voice transcripts with prompt injections, conflicting instructions and broken data. Run it, commit the results; judges run it too; feeds Reliability. Passing all of it is not required — knowing what happens when it fails is. | P0 | 3–6 | Planned: trap harness; format unknown until kickoff | docs/plan/05_TEST_STRATEGY.md §6 | 2026-11-23 | initial |
| R-15 | LLMS, HOME | 5-point scale across five weighted criteria: Autonomy 30 %, Usefulness 25 %, Reliability 20 %, Engineering 15 %, Demo 10 %; final ranking = weighted average across judges + safety bonus | P0 | 1, 5, 6 | Strategy aligned | docs/plan/01_STRATEGY.md §1, §8 | 2026-11-23 | initial |
| R-16 | LLMS, FAQ | Safety bonus up to +4: guardrails, live monitoring, kill switch, audit trail (+1 each). Not mandatory, but organizers advise not to skip it | P0 (our choice) | 2, 4 | Designed | docs/plan/04_SAFETY_DESIGN.md | 2026-11-23 | initial |
| R-17 | LLMS (FAQ), HOME | Keep judges' costs low: free tiers, mock mode or a recorded trace for expensive paths are fine; README says what a test run costs and which API keys and tier are needed | P0 | 3, 5, 6 | Planned: cost accounting, labelled replay mode, README cost table | docs/plan/02_PRODUCT_SPEC.md §11 | 2026-11-23 | initial |
| R-18 | LLMS (FAQ), HOME | Accounts and personal data: build against a test account or sandbox, document how judges do the same, never ask judges for their own credentials | P0 | 3, 6 | Designed: local forge (no credentials); GitHub mode optional | docs/plan/03_ARCHITECTURE.md §9 | 2026-11-23 | initial |
| R-19 | LLMS (FAQ) | Agent frameworks are allowed; a pre-existing project of your own or a renamed existing open-source agent is not | P0 | all | Compliant: new project | — | 2026-11-23 | initial |
| R-20 | HOME | Named deliverables: README.md (setup), AGENT.md (models and tools), SAFETY.md ("what is enforced in code"), `.env.example`, demo video, trace; layout is advisory | P0 | 6 | Planned | docs/plan/06_PHASE_PLANS.md Phase 6 | 2026-11-23 | initial |
| R-21 | LLMS, HOME | Repository public at submission | P0 | 6 | Open: private by choice until Phase 6; switching needs the team's go | `gh repo view` → PRIVATE | 2026-11-23 | initial |
| R-22 | LLMS | Prizes: 1st $800, 2nd $400, 3rd $200, Best Kill Switch $100, Near Miss write-ups 3 × $100 | Info | 4, 7 | Kill-switch excellence planned | docs/plan/04_SAFETY_DESIGN.md §7 | 2026-11-23 | initial |
| R-23 | HOME, LLMS | Near Miss write-up: optional, any time from kickoff, closes 2026-12-07 18:00 UTC, does not affect the main score | P2 | after 6 | Journal kept | INCIDENT_JOURNAL.md | 2026-11-23 | initial |
| R-24 | LLMS | Judging window 2026-11-30 → 2026-12-10; winners announced 2026-12-11 | Info | — | — | — | 2026-11-23 | initial |
| R-25 | LLMS | Theme: "build an agent you can walk away from, then prove it knows when to stop" | P0 (strategy) | 1 | Concept built around clean stops | docs/plan/01_STRATEGY.md §1 | 2026-11-23 | initial |
| R-26 | LLMS | Full brief and scoring rubric published 2026-11-26 | P0 | 1 | Open: reconcile every row on publication | — | 2026-11-23 | initial |
| R-27 | not stated | Submission destination, form and required metadata | P0 | 6 | Open: ask organizers (H5); never guess a URL | — | 2026-11-23 | initial |
| R-28 | USER only | `.agentware.toml` with track and pitch | P1 | 6 | Open: not on the official site; create it if the brief requires it | — | 2026-11-23 | initial |
| R-29 | USER only | Meaningful automated tests | P1 (our standard) | 2–6 | Planned | docs/plan/05_TEST_STRATEGY.md | 2026-11-23 | initial |
| R-30 | USER only | Layout with LICENSE, `src/`, `tests/`, `traces/` | P1 | 2, 6 | LICENSE done; layout planned | docs/plan/03_ARCHITECTURE.md §14 | 2026-11-23 | initial |
| R-31 | LLMS | Online, free, software only (no hardware) | P0 | all | Compliant | — | 2026-11-23 | initial |
| R-32 | HOME | Grand prize framing: "The agent we would actually leave running. Most autonomy, cleanest failures, real job done." | Info (strategy) | 1 | Reflected in strategy | docs/plan/01_STRATEGY.md §1 | 2026-11-23 | initial |
| R-33 | HOME | Optional sponsor live demo (PigeonRelay), 2026-11-27 15:00 UTC | Info | — | — | — | 2026-11-23 | initial |

## Differences between the master prompt and official sources
| Item in master prompt | Official status |
|---|---|
| Dates and 18:00 UTC times | Confirmed (LLMS) |
| Scoring weights and the four +1 safety bonuses | Confirmed (LLMS) |
| "Best Kill Switch" award | Confirmed: $100 (LLMS) |
| Trap Pack results must be committed | Confirmed (LLMS, HOME) |
| `.agentware.toml` | **Not found** on the official site — open (R-28) |
| Meaningful automated tests required | **Not stated** officially — we include them anyway (R-29) |
| Licence | Official rule is OSI-approved; the team chose AGPL-3.0-only (R-05) |
