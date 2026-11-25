# P1-07a — Cross-reference consistency audit

Read-only audit of docs/plan/00–08 and 11, COMPETITION_CHECKLIST.md, REQUIREMENTS_TRACKER.md, PHASE_REPORTS.md, CLAUDE.md, README.md. INCIDENT_JOURNAL.md read only for ID definitions. docs/plan/09 and docs/reviews/ ignored as instructed.

**Summary: Check 1 FAIL 3 · Check 2 FAIL 2 · Check 3 FAIL 2 · Check 4 FAIL 2 · Check 5 FAIL 2 · Total FAIL 11**

## Check 1 — Task IDs (06 ↔ 11)

| item | result | evidence | suggested fix |
|---|---|---|---|
| Task IDs in 06 (P1-01…P7-05, incl. P2-06a/b) vs IDs in 11: missing / extra / duplicated | PASS | 66 IDs in each file; set-equal; no duplicates (06:10–113, 11:31–134) | none |
| H-IDs in 00 §7 (H1–H7) vs 11 | FAIL | 00:92 defines H4 ("Keep this repo private until Phase 6"); 11:31–36 has H1, H2, H3, H5, H6, H7 only. 06:20 gate G1 references "H1–H5" | Add an H4 row to 11 with an owner (likely Person 1 as the one who merges the repo public, or both) |
| P3-06 has exactly one owner or "both" | FAIL | 11:78 `Person 1 (V6) · Person 2 (reporter)` | Split into P3-06a (V6, Person 1) and P3-06b (reporter, Person 2), or mark it "both" |
| Workload line "26 | 26" in 11 | FAIL | 11:142 states 26 / 26 for Phases 2–6. Rows P2–P6 in 11 are 52 (incl. joint P6-09 and shared P3-06). Strict owner count is 25 / 25 plus one shared and one joint row | Recount and restate, e.g. "25 / 25 + 1 shared (P3-06) + 1 joint (P6-09)" |

## Check 2 — Policy rules (POL-NN)

Defined: POL-01…POL-20 in docs/plan/04_SAFETY_DESIGN.md:56–75. Referenced: 06:33, 06:65, 03:135–148, 03:180, REQUIREMENTS_TRACKER.md:26 (R-10), plus 04 body. No undefined POL reference found (PASS).

| item | result | evidence | suggested fix |
|---|---|---|---|
| Every referenced POL-NN is defined in 04 | PASS | All refs resolve to 04:56–75 | none |
| POL-19 and POL-20 referenced outside 04 and assigned to a phase task | FAIL | 04:74 (POL-19, one active run per repo), 04:75 (POL-20, approval-required actions). No other file cites them. 06:33 covers 01, 02, 03, 04, 05, 11, 16, 18; 06:65 covers 05–10, 12–15, 17 | Assign POL-19 and POL-20 to a phase task (e.g. P2-06a for POL-19, P4-01 or P6 for POL-20) |
| P4-01 wording of POL-05 | FAIL | 06:65 says "POL-05 (diff level) to POL-10". POL-05 is "existing tests are immutable" (04:60). Diff limits are POL-08 (04:63) | Change to "POL-08 to POL-10" (or "POL-05 (tests) and POL-08 to POL-10") |
| POL-06 and POL-14 cited outside 04 | PASS | Only via range notation in 06:65; POL-14 also at 04:82 | Optional: cite them by number in 04/06 |

## Check 3 — Other IDs

| item | result | evidence | suggested fix |
|---|---|---|---|
| Scenario IDs S01–S16: all references defined | PASS | Defined in 05:27–42 (table §3). Referenced in 00:104, 02:82–90, 04:32–43, 05, 06:15–60, 08:12, 11:42–106. 10_SCENARIOS.md is planned (not an ID source) | none |
| Verification steps V1–V6 | PASS | Defined 02:55–60; used in 03, 04, 05, 06, 11 | none |
| Gate IDs G0–G6 (and G7) | PASS | G0 at 00:76; G1–G6 at 00:51–57; G7 only at 06:115 | Optional: add G7 to 00 §4/§5 |
| Gate IDs vs safety-goal IDs | FAIL | Gates G1–G6 (00:51–57, 06:20/43/60/76/89/104) and safety goals G1–G6 (04:6–11, "G1 Never act outside the job's scope") share the same namespace | Rename safety goals to SG1–SG6 (and update 04:6–11 and any references) |
| Kill tests K01–K09 | PASS | Defined 05:66–74; referenced 04:107, 05:19/59/94, 06:70, 08:13, 11:94 | none |
| Invariants KS-I1…KS-I6 | PASS | Defined 04:108–113; referenced 04:117, 05:59, 06:76 | none |
| Requirement rows R-NN | PASS | All referenced R-01…R-33 defined in REQUIREMENTS_TRACKER.md:17–49; no duplicates. Referenced at COMPETITION_CHECKLIST.md:8/20/101, PHASE_REPORTS.md:28, INCIDENT_JOURNAL.md:3/19 | none |
| Risk IDs R01–R19 (08) vs requirement IDs R-NN | FAIL | 08:5–28 uses R01…R19 (e.g. 08:10). REQUIREMENTS_TRACKER.md:17 uses R-01. Near-identical namespaces for different things | Rename risks to RK-01…RK-19 in 08 |
| Decisions D1–D11 | PASS | Defined 00:34–44; no undefined references. Not cited elsewhere (informational) | none |
| Incidents INC-000…INC-002 | PASS | Defined INCIDENT_JOURNAL.md:16, 24, 31; referenced PHASE_REPORTS.md:44–46 | none |

## Check 4 — File references

| item | result | evidence | suggested fix |
|---|---|---|---|
| Links in README and 00 (01–08, 11, LICENSE, NOTICE, COMPETITION_CHECKLIST, REQUIREMENTS_TRACKER, PHASE_REPORTS, `../../REQUIREMENTS_TRACKER.md`) | PASS | README.md:13–16, 25; docs/plan/00_MASTER_PLAN.md:19, 100–108 — all exist | none |
| 09_PROMPT_SKETCHES.md | PASS (note) | Exists, untracked in git. Referenced at 06:14, 11:41 | Commit it when it is final |
| 10_SCENARIOS.md | planned | Referenced at 06:15, 11:42; not yet written (P1-06) | none (planned) |
| Other planned files (AGENT.md, SAFETY.md, .env.example, .agentware.toml, sentinel.toml, pyproject.toml, uv.lock, cli.py, config.py, src/sentinel/, tests/, fixtures/, traces/, trap_pack/, .sentinel/STOP, results.json) | planned | Referenced in 03:236–255, 04:150, 05:80, 06:28/97, 11:8 | none (planned) |
| 00 §8 document map lists every planning file | FAIL | 00:100–108 lists 01–08 and 11 only. 09_PROMPT_SKETCHES.md and 10_SCENARIOS.md are absent | Add rows for 09 and 10 |
| RESULTS.md path | FAIL | Canonical `trap_pack/RESULTS.md` at 01:75, 05:80, 03:255. But 06:72 and 11:96 say "`RESULTS.md`" without the folder | Use `trap_pack/RESULTS.md` in 06:72 and 11:96 |

## Check 5 — Constants

| item | result | evidence | suggested fix |
|---|---|---|---|
| Kickoff 2026-11-27 18:00 UTC | PASS | 00:3, 00:23, 00:52, 00:76; CLAUDE.md:12; REQUIREMENTS_TRACKER.md:17; 11:27, 11:33 | none |
| Timeline conversions (T+12, T+27, T+43, T+53, T+60, T+70, T+72) | PASS | 00:52–59 match the T offsets from 2026-11-27 18:00 | none |
| Phase hour windows P2–P6 | PASS | 06:22/45/62/78/91 and 11:49/69/85/100/112 match 00:66–70 budgets (12, 15, 16, 10, 7 h) | none |
| Phase 7 window | FAIL | 06:106 says "T+53 → T+65". 00:71 budgets Phase 7 at 5 h, parallel to Phase 6 (T+53 → T+60) | Change 06:106 to "T+53 → T+60 (parallel)" or state 5 h budget consistently |
| Budget $150 | PASS (value) | 00:90, 03:174, 07:63, 11:32 all $150 | none |
| Budget period | FAIL | 00:90 (H2) says "hard monthly spend limit". 03:174 says "hard limit in the Anthropic console" (no period). 11:32 says "hard spend limit" | Pick one wording (console limit for the whole build window) and use it in 00, 03, 07, 11 |
| Daily cap $40 and per-run cap $2 | PASS | 03:174, 08:19 | none |
| Model names (Haiku 5.5, Sonnet 5.5, Opus 5.5, Fable 5.2) | PASS | CLAUDE.md:28–31; 00:38; 07:16–19; 03:155–172 (API IDs claude-haiku-5-5, claude-sonnet-5-5, claude-opus-5-5) | none |
