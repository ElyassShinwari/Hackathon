# 17 — Phase 5 and Phase 6 kit (T+43 → T+60): briefs and lead decisions

> **Planning record.** This file was written before or during the build to plan the work, and it is kept for transparency (decision L-L17). Where it differs from the shipped project, the README, `AGENT.md`, `SAFETY.md`, the code and the committed traces are authoritative.

> **Planning text only, no code.** Prepared on 2026-11-26/27 (UTC), before kickoff, by Person 1's session. At dispatch the lead refreshes the briefs against the real code and the board. Nothing here is built or measured.

**Authority** as in 13 §1, 14 and 15: D1–D19, the P1-07 register §1 and §7a, the lead decisions in 13–16, then the decisions below. Where a brief and §2 differ, §2 wins. **Owners** are set on the board (`NOTE_FOR_RUTHLER.md`, D18) at each phase start.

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

## 3. Independent review of this kit (2026-11-27 ≈ 00:03 → 00:06 UTC; fresh Sonnet 5.5, read-only, 179 s, 12 tool calls as reported) and the lead's resolutions

The review found 3 high, 11 medium and 9 low items (P56-F1…F23) and confirmed that nothing irreversible is delegated to an agent and that the held-out protocol is correct. Each finding is resolved below and patched into the brief file.

| ID | Finding (condensed) | Decision |
|---|---|---|
| L-L21 | F1 (high): the routing choice could follow the held-out reveal | P5-01 runs in this order: (1) the tuned suite S01–S16 and the routing comparison on the tuned set only; (2) the lead records the shipped routing and freezes the configuration (hash); (3) only then the held-out set is revealed, hash-checked and run with that frozen, shipped configuration. If a later fix changes the configuration, L-L22 applies. |
| L-L22 | F2 (high): shipped code may differ from the measured code | Every rate states the commit and configuration hash it was measured on. If the shipped commit differs, the README says so and lists the fix commits; post-fix runs are a separate, labelled row with n. Held-out rows are never re-run after a fix (L-L6). |
| L-L23 | F3 (high): aggregate rates on traces a judge cannot open | One rule for P6-02 and P6-06: the per-run results data (`results/`: run ID, scenario, outcome, cost, trace hash, commit) is committed through POL-27; aggregate numbers are labelled "from the results data; N curated traces are in `traces/`". Full traces of further runs are committed only if size permits, through POL-27. |
| L-L24 | F4: inconsistent counts | Main configuration S01–S16, n = 2 = 32 runs (30 without S05); held-out S17–S19, n = 2 = 6 runs, reported only in their own table. |
| L-L25 | F5: "clean" environment | Exactly L-L11. No account, VM or group change by an agent; only the project image tag is removed (`docker rmi <tag>`), never `prune` or other workloads. Reports say "fresh-HOME clone, weaker than a VM". |
| L-L26 | F6: the judge and the key | The key reaches live runs only through `SENTINEL_ENV_FILE` (15 L-F17), set by the lead; the judge's brief forbids opening `.env` or printing the environment; the lead runs the L-L27 exact-value scan over the judge's transcript and reports the count (expected 0). P6-07 states whether it ran with a key or replay and static checks only. |
| L-L27 | F7: exact-value scan without exposing secrets | The lead runs a fixed script, committed and reviewed first, that reads `.env` and prints only `name: count`. No agent opens `.env`. |
| L-L28 | F8: neutral directories before the first run | A shared rule in P5-01…P5-04: all runs meant for curation use the neutral working and data directories fixed by the lead before the first run, recorded in the frozen configuration (L-L19). |
| L-L29 | F9: private-data scan | P6-04 adds a private-data scan of everything in `git ls-files` (machine paths, `/home/`, email addresses, Discord text, logins), reported as counts and paths; the banner (L-L17) is applied in P6-02; acceptance: no unreviewed hit. |
| L-L30 | F10: the final evaluator's inputs | P6-07 receives an export of HEAD without `docs/reviews/P5-05*`, `PHASE_REPORTS.md` and `COMPETITION_CHECKLIST.md` (`git archive HEAD` into a temporary directory, then those paths removed), and the brief names the command. |
| L-L31 | F11: re-running live numbers | The claims audit recomputes numbers from the raw results and ledger files; safety claims are re-run with the named test. No new paid run just to audit. |
| L-L32 | F12: the 15-minute figure | Two figures: clone to demo including key entry, and excluding key entry; the "under 15 minutes" claim uses the first. The project image is not cached. |
| L-L33 | F13: G6 closer and results location | G6: the lead, unless the board says otherwise (L-L16). The Trap Pack results location is decided: `tests/trap_pack/` (L-L8, 16 L-J1). |
| L-L34 | F14: P5-05's inputs | P5-05 depends on the DRAFT README (L-L9) and on at least one committed, scanned trace for the replay path; if none exists yet, the lead exports one earlier through POL-27. |
| L-L35 | F15: `trace verify` sample | `trace verify` runs on every row's trace; results listed pass or fail. |
| L-L36 | F16: `gh` writes under a person's login | Any write on GitHub under a person's login (creating the demo issue, applying the label, closing a PR, deleting a branch) is done by that person (15 L-H5), never by an agent. Agents use `gh` read-only, always with a fixed `--repo <sandbox>`. |
| L-L37 | F17: drill-cancelled runs | Listed as "cancelled by drill" with the reason, excluded from rates, never dropped. |
| L-L38 | F18: wording grep | The wording check also greps `zero.risk`, `tamper.proof`, `provabl`, `always` and `never` (case-insensitive), and every hit is reviewed by hand. |
| L-L39 | F19: pre-flight list for P6-09 | Adds AGENT.md, SAFETY.md, `tests/trap_pack/` results, README keys, tier and cost (R-08), and the partner-challenge opt-in (on the user's question list); the scanned commit equals the HEAD to be published. |
| L-L40 | F20: which refs are scanned | All local refs and all refs on `origin`: `gitleaks git --redact --log-opts="--all" .` |
| L-L41 | F21: the video check | The user pastes the logged-out URL; an agent checks only the HTTP status; duration and content are a human check, recorded. |
| L-L42 | F22: hostile text in the PR body | Flags in the PR body name category and segment only (15 L-G16; P1-06R F6); acceptance is a 0-hit grep of the flagged spans over the PR body, drafts and report. |
| L-L43 | F23: when the freeze starts | From G5 closing, whether tagged or recorded BLOCKED. |

**Re-check of the fixes** (same reviewer, continued; ≈ 00:11 UTC; 37.9 s, 3 tool calls as reported): 21 of 23 resolved, F6 and F10 partly; four new items N1–N4 (one medium). Resolved by the lead:

| ID | Finding | Decision |
|---|---|---|
| L-L44 | N1 (medium): an export has no history, so the evaluator's history scan would pass empty | The lead runs the full-history scan on the real clone and gives the evaluator the count; the evaluator scans the tree only. |
| L-L45 | N2: P5-02 needs a person for each GitHub write in the sleep window | Ruthler prepares the three labelled demo issues before his sleep window, or the user does them; the board names who at the Phase 5 start. |
| L-L46 | N3: "never open `.env`" is a prompt rule | Stated as "enforced by the prompt only; the exact-value scan is the check" in P5-05, P6-07 and their reports. |
| L-L47 | N4: tuned rows may have run under another configuration | Each results table states the configuration it ran under; the results document says when the tuned suite and the shipped configuration differ. |
