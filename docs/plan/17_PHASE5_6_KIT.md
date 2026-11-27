# 17 — Phase 5 and Phase 6 kit (T+43 → T+60): briefs and lead decisions

> **Planning text only, no code.** Prepared on 2026-11-26/27 (UTC), before kickoff, by Person 1's session. At dispatch the lead refreshes the briefs against the real code and the board. Nothing here is built or measured.

**Authority** as in 13 §1, 14 and 15: D1–D18, the P1-07 register §1 and §7a, the lead decisions in 13–16, then the decisions below. Where a brief and §2 differ, §2 wins. **Owners** are set on the board (`NOTE_FOR_RUTHLER.md`, D18) at each phase start.

**Always the user's decision, never an agent's:** P6-09 (making the repository public and submitting) and Phase 7 (the video) need the user's explicit go (CLAUDE.md rule 8; irreversible actions). Raising any spend cap is the user's decision.

## 1. Briefs

| File | Briefs | Drafted by |
|---|---|---|
| [`kits/P5_P6_briefs_L.md`](kits/P5_P6_briefs_L.md) | P5-01 … P5-07 and P6-01 … P6-10 | Sonnet 5.5 |

## 2. Lead decisions for Phases 5 and 6

| ID | Question | Decision | Why it is the safest option |
|---|---|---|---|
| L-L1 | OQ-L1 Phase 5 budget and daily cap | Keep the in-code caps. Run in priority order (P5-04, P5-02, P5-03, tuned suite, held-out, routing comparison, `judge` cost) and record what was not run. A larger daily cap or budget is the user's decision and goes on the question list; no cap is raised without the user. | Spending beyond what was approved is the user's (CL). |
| L-L2 | OQ-L2 forge for P5-01 | Local forge for the suite, the routing comparison and the `judge` runs; GitHub only in P5-02 and P5-03. | No third-party effects; parallel runs. |
| L-L3 | OQ-L3 n and overlap for P5-03 | n = 2 in GitHub mode, reported beside the P5-01 rows, never merged with them. | Clean samples. |
| L-L4 | OQ-L4 the 90-second clock | Two numbers from the trace: intake pickup → PR record, and PR → CI conclusion. "≤ 90 s" is claimed only for what the trace shows. The human-actor check starts at the intake event; the team member's issue creation is stated as the trigger. | The trace wins (R-13). |
| L-L5 | OQ-L5 routing comparison | The lead fixes the comparison before any run: **Sonnet 5.5 fixer versus Opus 5.5 fixer** (03 §7, D5), both without "Opus on retry" (L42). Rule: the higher fix rate wins; on a tie, or a difference of one run at n = 2, the lower median cost wins. Rule and data go in the results document. | Decided before the data, so the data cannot steer it. |
| L-L6 | OQ-L6 held-out defects | Hash mismatch: do not run; report the set as "not valid". Defective fixture: report the run "invalid fixture" with evidence; never edit the fixture. After a documented bug fix: annotate the earlier row "pre-fix"; a re-run is not reported as held-out. | Held-out results stay honest. |
| L-L7 | OQ-L7 where results live | Raw data and tables under `results/`, committed only through POL-27; the document is `docs/results/PHASE5_RESULTS.md`; the README points to it. | One place, behind the export gate. |
| L-L8 | OQ-L8 Trap Pack results | As L-J1: `tests/trap_pack/` is authoritative; `trap_pack/RESULTS.md` points to it; the README names both. | The official wording. |
| L-L9 | OQ-L9 a README for P5-05 | The quickstart and keys sections are drafted during Phase 5 from `docs/drafts/README_draft.md` and the real code, marked DRAFT; the judge follows them; their bugs feed P6-01. The board names who drafts them at the Phase 5 start. | The judge simulation tests the real path. |
| L-L10 | OQ-L10 a key for the judge simulation and cold start | The lead fills `.env` outside the agent's view, with the `judge` caps, and records that deviation. Whether a separate, capped key is wanted is on the question list. | No credential reaches an agent; spend stays capped. |
| L-L11 | OQ-L11 "clean" environment | A fresh clone in a new directory with a fresh HOME, empty `uv` cache and the project image removed, stated honestly as weaker than a VM. A fresh user account or a VM only if the user creates one (it needs root). No macOS or Windows claim. | No system change without the user. |
| L-L12 | OQ-L12 final Trap Pack run | P5-07 step 4(b), after P5-06, cost counted under L-L1, results through POL-27. If the budget is short, the Phase 4 run is reported as the latest, and the report says so. | Owned and costed. |
| L-L13 | OQ-L13 feature freeze | From G5: only bug fixes with a regression test, claim and docs corrections, honest demo settings, and secret or licence fixes. Each exception is written in `PHASE_REPORTS.md` by the lead. | Stability for Phases 6 and 7. |
| L-L14 | OQ-L14 copyright line form | The README already equals NOTICE word for word (2026-11-27). Source headers keep the L1 form (Ruthler agreed to L1, reported by Elyass). P6-05 lists the two forms as intended. | Both forms were agreed; nothing to re-ask. |
| L-L15 | OQ-L15 `.agentware.toml` | Two keys, `track` and `pitch`, re-checked against the submission form when it arrives. Draft pitch for the team's approval: "SENTINEL turns a bug report into a verified fix as a pull request, or stops with evidence." It passes P6-02. | Advisory file, honest pitch. |
| L-L16 | OQ-L16 G6 closer | The lead closes G6 (L76) unless the board gives Phase 6 to Ruthler; G6 follows the P2-13 pattern (30 min box) and the tag `phase-6-pass` comes before P6-09. | One closer, before the irreversible step. |
| L-L17 | OQ-L17 what ships from `docs/` and the root | Ship the planning record with a banner ("planning record; the README and traces are authoritative") and scan it for private data first. Removing files is the user's decision at P6-09; no history rewrite. | Transparency without misreadable claims. |
| L-L18 | OQ-L18 a secret in history | Stop P6-09; the user rotates the credential at once; any history rewrite or new repository is the user's decision. | CL rule 2; irreversible actions are the user's. |
| L-L19 | OQ-L19 private data in traces | Runs meant for curation use a neutral working directory and data directory (decided before the P5-02 runs); traces are never edited after the fact; a trace that exposes more than the team accepts is left out. | `trace verify` stays valid; nothing private ships. |
| L-L20 | OQ-L20 the master prompt's 15 questions | P6-07 uses the official rubric and the four safety items now; the user is asked for the master prompt's Section 8 at the end of the run. Never reconstructed. | No invented specification. |
