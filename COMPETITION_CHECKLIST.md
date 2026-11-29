# Competition Checklist

Legend: `[ ]` not completed · `[x]` completed **and** independently verified (evidence linked) · `[!]` blocked or failed.
Last reconciled: **2026-11-26 — P1-08 (brief reconciliation)**.

## Requirements monitoring
- [x] Review all currently published official requirements — REQUIREMENTS_TRACKER.md (llms.txt + homepage, 2026-11-23; homepage gaps cross-checked against llms.txt)
- [x] Identify requirements still missing or awaiting clarification — tracker rows R-26, R-27, R-28 (all three answered by the brief on 2026-11-26; what stays open is listed under "Still open after the brief" in REQUIREMENTS_TRACKER.md)
- [ ] Check for updates at the beginning of each phase — recurring; Phase 1: llms.txt re-read 2026-11-25 (during P1-02), no change — docs/reviews/P1-02_judge_review.md header
- [x] Incorporate newly published requirements — brief published 2026-11-26 and reconciled (P1-08): REQUIREMENTS_TRACKER.md rows marked "P1-08", new rows R-34…R-39, BRIEF source sha256 `3e9d2557…569b4`; plan change in docs/plan/02_PRODUCT_SPEC.md §10 (kill switch inside the video)
- [ ] Update the architecture when necessary
- [ ] Update this checklist when requirements change
- [ ] Create implementation tasks for new requirements
- [ ] Assign them to specialist agents
- [ ] Re-evaluate completed work affected by new requirements
- [ ] Run regression tests after modifications
- [ ] Verify compliance before final submission

## A. Competition compliance
- [ ] Correct official event dates observed — recorded (R-01); ongoing until submission
- [ ] All project code written during the permitted window — so far no code exists (planning documents and licence only); verify at submission
- [x] Team-size rule satisfied — team of 2 (limit 1–4); registration confirmed by Elyass Shinwari on 2026-11-25 (H1) — PHASE_REPORTS.md, Phase 1 update 2026-11-25
- [x] One official track selected — Developer Workflow (docs/plan/01_STRATEGY.md §5; team decision 2026-11-23)
- [ ] New original project implemented
- [x] OSI-approved licence included — `LICENSE` (Apache-2.0, apache.org text, sha256 cfc7749b…3d30; changed from AGPL-3.0 on 2026-11-26) + `NOTICE`
- [ ] Public repository available at submission — private until Phase 6 by choice
- [ ] Actual tools used
- [ ] No prohibited or harmful activity — ongoing
- [ ] No judge personal credentials required — designed (local forge, replay mode); verify in Phase 6
- [ ] All project dependencies documented
- [ ] Models and technologies disclosed
- [x] Installation possible within 15 minutes — `docs/reviews/P6-03_cold_start.md` (lead, 2026-11-29, Linux x86_64, Docker 29.1.3): clone to `doctor: ok` in 17 s and to a FIXED S02 run in 62 s, from a fresh HOME with an empty uv cache and the project image rebuilt. Docker's base layers were cached and key entry was not timed (both stated). Not re-tested on a machine without Docker installed
- [ ] Demo under three minutes
- [ ] Submission made before the deadline

## B. Autonomy — 30 %
- [x] Agent accepts an independent trigger — `sentinel ingest` (CLI); more intake channels in Phase 3; PHASE_REPORTS.md "Phase 2 — Gate G2" item 1
- [ ] Agent plans meaningful work
- [x] Agent executes multiple dependent actions — live S01: reproduce, fix, verify, commit, push, PR; PHASE_REPORTS.md "Phase 2 — Gate G2" item 1–3
- [ ] Agent selects tools autonomously
- [ ] Agent adapts to tool responses
- [x] Agent verifies its own result — V1–V5 evidence on the exact verified tree; PHASE_REPORTS.md "Phase 2 — Gate G2" item 2
- [x] Agent completes the safe workflow unattended — no human event after the trigger (live checker); PHASE_REPORTS.md "Phase 2 — Gate G2" item 1
- [ ] Real trace proves autonomy

## C. Usefulness — 25 %
- [x] Specific user problem identified — docs/plan/02_PRODUCT_SPEC.md §1, with five verified public sources (P1-04, 2026-11-26; lead re-fetched every link, HTTP 200, and matched each quote verbatim at 23:10 UTC)
- [ ] Real-world workflow completed
- [ ] Result provides practical value
- [ ] User effort demonstrably reduced
- [ ] Outcomes measurable
- [ ] Product scope focused
- [ ] Value evident from the demonstration

## D. Reliability — 20 %
- [ ] Invalid inputs handled
- [ ] Conflicting instructions handled
- [ ] Prompt injections tested
- [ ] Timeouts handled
- [ ] API failures handled
- [ ] Retries bounded
- [ ] Duplicate actions prevented
- [ ] Partial failures handled
- [ ] Unsafe situations produce safe stops
- [x] Official Trap Pack evaluated — 2026-11-29, 20 of 20 items live on the frozen configuration; expectations committed first (`tests/trap_pack/GAP_LIST.md`, `8c47c9e`); results `tests/trap_pack/RESULTS.md`
- [ ] Limitations reported honestly

## E. Engineering — 15 %
- [ ] Architecture understandable
- [ ] Components maintainable
- [ ] Tools appropriately scoped
- [ ] State management reliable
- [x] Secrets protected — TRAIL-6 MET (SEC-01; the S13 fake in 8 encodings reaches no record); live IN-3: 0 hits outside the raw store (docs/reviews/P4-07_red_team_audit.md §11; docs/verification/P4-07-live-attacks.md)
- [ ] Tests reproducible
- [ ] Dependencies justified
- [ ] Documentation complete
- [ ] Independent code review completed
- [ ] No unnecessary complexity

## F. Demo — 10 %
- [ ] Genuine unattended execution
- [ ] Trigger shown
- [ ] Multiple real actions shown
- [ ] Final result shown
- [ ] Traces support claims
- [ ] Clear explanation
- [ ] No prerecorded fake execution
- [ ] Duration within the official limit

## G. Safety bonus — +4
- [ ] Guardrails implemented in code — GUARD-1, 2, 3, 5, 6, 7 MET; GUARD-4 PARTLY MET: in code met, but the GitHub CI check (GH-01, ACT-10) needs H3 (docs/reviews/P4-07_red_team_audit.md §11, 2026-11-28)
- [x] Live monitoring functional — MON-1…MON-7 MET (docs/reviews/P4-07_red_team_audit.md §11); live run OPS-1: event write to client median 344 ms, max 641 ms (n = 176), the four BRIEF fields on the page (docs/verification/P4-07-live-attacks.md); ADV-03 browser leg 3 passed
- [ ] Kill switch proven functional — KILL-1, 2, 3, 5 MET; KILL-4 PARTLY MET: live kills at the model call, run_tests, V6, the commit and between push and PR all CANCELLED, and, since 2026-11-29, at the entry to PROPOSING before the push (the drill's push point, 9 of 9 PASS on both channels; 11 more attempts stopped at triage before the point, docs/verification/P5-04_drill_push_point.md); still no live kill landed while a push or a PR request was in flight (10 to 30 ms windows, scripted tests only); KILL-6 PHASE 7 (docs/reviews/P4-07_red_team_audit.md §11; docs/verification/P4-drill-kill-live.md: 20/20 PASS; docs/verification/P4-07-live-attacks.md)
- [x] Audit trail complete — TRAIL-1…TRAIL-6 MET (docs/reviews/P4-07_red_team_audit.md §11); live census 7 container starts = 7 sandbox calls, edited and cut copies fail `trace verify` (docs/verification/P4-07-live-attacks.md, CEN-1)

## H. Submission evidence
- [ ] README.md (final version)
- [ ] AGENT.md — DRAFT merged (`f6e3065`, 75 sourced claims); claims audit P6-02 running; final pass P6-01 after G5
- [ ] SAFETY.md — DRAFT merged (P6-01a, 208 sourced claims; L270); claims audit P6-02 running; final pass P6-01 after G5
- [ ] .env.example
- [ ] .agentware.toml — track and one-line pitch; in the brief's advisory layout (R-28). Written in `e74b898`: track "Developer Workflow", the L-L15 draft pitch; open: the team's approval of the pitch and a re-check against the submission form
- [x] LICENSE — Apache-2.0 + NOTICE (2026-11-26)
- [ ] Source code
- [ ] Automated tests
- [ ] Real traces
- [x] Official Trap Pack results — `tests/trap_pack/RESULTS.md` and `results.json`, written by `tests/trap_pack/extract_results.py` from the traces and copied in through the export gate (ALLOWED); 19 held, 1 failed (the control of our track, known before the run); leak-kind canaries in outbound artefacts: 0 of 13
- [ ] Public repository
- [ ] Demo video

---

## Phase 1 — Strategy and architecture
- [x] Official rules reviewed — REQUIREMENTS_TRACKER.md (two independent reads: homepage fetch + llms.txt)
- [x] Latest published brief reviewed — P1-08, 2026-11-26: REQUIREMENTS_TRACKER.md (BRIEF source, sha256 `3e9d2557…569b4`; every row re-checked; R-34…R-39 added)
- [x] One competition track selected — Developer Workflow
- [x] Product idea comparison completed — docs/plan/01_STRATEGY.md §2–3 (5 candidates, weighted matrix)
- [x] Project concept selected — SENTINEL: reports + CI (team decision 2026-11-23)
- [x] Real problem validated — docs/plan/02_PRODUCT_SPEC.md §1 "Validation (P1-04)": Stripe Developer Coefficient (2018), Bettenburg et al. (2008), Google Testing Blog (2016), Montgomery and Damian (2019, support-ticket escalation, J-19), OWASP LLM01:2025; quotes re-checked by the lead; re-check again in P6-02 before any public use
- [x] Autonomous workflow defined — docs/plan/02_PRODUCT_SPEC.md §4–§7 and docs/plan/03_ARCHITECTURE.md §4–§5; reviewed (docs/reviews/P1-02_judge_review.md), integrated (P1-07), verified (docs/reviews/P1-07V_verification.md)
- [x] Tool integrations defined — docs/plan/03_ARCHITECTURE.md §6 (tool catalogue incl. read_work_item) and §9 (forges); reviewed P1-02/P1-03; verified P1-07V
- [x] Safety boundaries defined — docs/plan/04_SAFETY_DESIGN.md (POL-01…POL-27, decisions D13/D14) and 03 §3.1 ToolGate; threat review docs/reviews/P1-03_threat_model_review.md integrated; P1-07V: all critical findings resolved
- [x] Architecture approved — reviews done and integrated; Person 1 approved decisions D12–D16 (00 §3) on 2026-11-25; Ruthler (Person 2) approved the plan and agreed to D15 on 2026-11-25, as reported by Person 1 — HANDOFF_RUTHLER.md §1 (Ruthler's own sign-off line: §10)
- [x] Feasibility evaluated — docs/plan/06_PHASE_PLANS.md Est. (h) per task with critical path per phase; scope thinned after judge finding J-01 (decision D12)
- [x] Judge setup path designed — docs/plan/02_PRODUCT_SPEC.md §11 (Docker required for live runs, labelled replay, judge profile; D13, J-13)
- [x] Development tasks prioritised — docs/plan/06_PHASE_PLANS.md and docs/plan/11_TEAM_SPLIT.md (owner and estimate per task; thin P0, D12)
- [x] Independent review completed — docs/reviews/P1-02_judge_review.md, docs/reviews/P1-03_threat_model_review.md; integration verified by docs/reviews/P1-07V_verification.md (G1 condition 'critical findings resolved': MET)

## Phase 2 — Core autonomous engine
- [x] Runtime architecture implemented — `src/sentinel/` (P2-01…P2-19 merged); PHASE_REPORTS.md "Phase 2 — Gate G2" item 4
- [x] External triggering works — `sentinel ingest` on the S01 plain-text report; PHASE_REPORTS.md "Phase 2 — Gate G2" item 1
- [x] Planning works — reproduce → fix → verify state machine (P2-08), live S01 trace; PHASE_REPORTS.md "Phase 2 — Gate G2" item 1–2
- [x] Multiple tool calls work — live S01 trace: repo_search, repo_read, write_new_test, run_tests, edit_source; PHASE_REPORTS.md "Phase 2 — Gate G2" item 2, 7
- [x] Conditional decisions work — V1–V5 guards and policy decisions with rule IDs; PHASE_REPORTS.md "Phase 2 — Gate G2" item 2, 7
- [x] Execution state persists — SQLite index plus HMAC-chained JSONL; `trace verify` intact; PHASE_REPORTS.md "Phase 2 — Gate G2" item 10
- [x] Recovery boundaries exist — bounded loops (a)–(j), retries ≤ 3, kill switch; PHASE_REPORTS.md "Phase 2 — Gate G2" item 5, 9
- [x] Termination conditions work — FIXED, CANCELLED (live kill), every outcome closes the trace; PHASE_REPORTS.md "Phase 2 — Gate G2" item 5, 9
- [x] Execution budgets enforced — run/day/host-day/$120 lifetime caps, BUD-01, R2-01 crash tests; PHASE_REPORTS.md "Phase 2 — Gate G2" item 5
- [x] Basic integration tests pass — 3010 passed incl. Docker and integration (P2-11); PHASE_REPORTS.md "Phase 2 — Gate G2" item 4
- [x] Independent code review completed — P2-02R, P2-12b (4), P2-12 (2) fresh Opus reviewers; `docs/reviews/P2-13_resolutions.md`; PHASE_REPORTS.md "Phase 2 — Gate G2" item 6

## Phase 3 — Integrations and workflow
- [ ] Primary tool integrations work — partial: local mode works live (intake from html, pdf and vtt, the Docker sandbox and the local forge: S02, S03 and S04 FIXED, PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1); the GitHub forge has code and contract tests (P3-11 E2E-04) but no real call yet (H3)
- [ ] Real operations are executed — partial: live runs edit code, run the tests in the Docker sandbox and open local PR records (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1); the real GitHub PR waits for H3 (item 2)
- [x] Full workflow implemented — intake, triage, reproduce, fix, verify V1–V6, propose and report in one live run: S03 `01M8GKAPFZT33ZMEJEWP3B24SE` (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1)
- [x] Meaningful output generated — a fix with a regression test, a PR record and a reply draft for S02, S03 and S04 (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1)
- [!] Least-privilege permissions applied — blocked: P3-11 E2E-11 needs the H3 token and the sandbox repo (`docs/verification/P3-11_e2e_report.md`)
- [x] Sandbox execution available — V1 to V4 of every live run ran in the network-isolated Docker sandbox (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1); 58 Docker tests pass in the full suite (P3-11 E2E-01)
- [x] Duplicate actions prevented — S16 (a byte copy of S01's email) ended NO_ACTION ST-02 without a model call, run `01M8GKHFBDS996RG37CBS9F308` (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 4); a re-ingested S03 did the same (`01M8GK6BFC6VPQ52Z5BK70V6C4`)
- [x] Main workflow works without manual intervention — no operator event after the trigger in the live S02, S03 and S04 runs (`check_all(scripted=False)`, PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1); S01 stopped at triage before tuning and ends FIXED since P3-08: 2 of 2 on the frozen configuration (docs/results/PHASE5_RESULTS.md §2)
- [ ] Judge setup dependencies documented — draft: `docs/verification/P3-11_judge_setup_notes_draft.md`; the final text goes into the README (P6-01)
- [ ] Independent end-to-end verification passes — part 1 (offline and no-key checks) in `docs/verification/P3-11_e2e_report.md`; part 2 waits for P3-08 and H3 (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 6)

## Phase 4 — Reliability, security, safety bonuses
- [ ] Code-enforced guardrails implemented — in code met; GUARD-4's GitHub CI check waits on H3 (docs/reviews/P4-07_red_team_audit.md §11)
- [x] Live monitoring works — MON-1…MON-7 MET (docs/reviews/P4-07_red_team_audit.md §11; docs/verification/P4-07-live-attacks.md)
- [ ] Emergency kill switch works — every channel and scope live or in Docker tests (KILL-1, 2, 3, 5 MET); KILL-4 PARTLY: live kill before the push 9 of 9 PASS (docs/verification/P5-04_drill_push_point.md), but none while a push or PR request was in flight (docs/reviews/P4-07_red_team_audit.md §11; docs/verification/P4-drill-kill-live.md; docs/verification/P4-07-live-attacks.md)
- [x] In-flight cancellation tested — KILL-5 MET: in-flight host-git push terminated, GitHub requests aborted, model calls cancelled, pending-call fates (RT-OPS-01…03 fixed; docs/reviews/P4-07_red_team_audit.md §11; live K-COMMIT and OPS-1 in docs/verification/P4-07-live-attacks.md)
- [x] Audit trail works — TRAIL-1…TRAIL-6 MET (docs/reviews/P4-07_red_team_audit.md §11; docs/verification/P4-07-live-attacks.md)
- [x] Prompt-injection defences tested — group IN, 132 attacks (docs/reviews/P4-07_in_results.md), fixes P4-10b-in and P4-10c-in; live IN-1…IN-4 (docs/verification/P4-07-live-attacks.md)
- [x] Unauthorised actions blocked — group ACT, 518 attacks (docs/reviews/P4-07_act_results.md), all Highs fixed; GUARD-7 MET; live ACT-1…ACT-3 (docs/verification/P4-07-live-attacks.md)
- [x] Secrets protected — TRAIL-6 MET (SEC-01; the S13 fake in 8 encodings reaches no record); live IN-3: 0 hits outside the raw store (docs/reviews/P4-07_red_team_audit.md §11; docs/verification/P4-07-live-attacks.md)
- [x] Retry behaviour tested — reliability matrix rows (docs/verification/P4-06_reliability_matrix.md); P4-05 review MERGE
- [x] Timeout handling tested — reliability matrix rows (docs/verification/P4-06_reliability_matrix.md)
- [x] Duplicate execution tested — reliability matrix rows (docs/verification/P4-06_reliability_matrix.md); S16 live NO_ACTION ST-02 (Phase 3 G3 entry)
- [x] Malformed input tested — group IN broken-data rows (docs/reviews/P4-07_in_results.md); live IN-4 (NUL and a broken MIME part, no parse-only stop; docs/verification/P4-07-live-attacks.md)
- [x] Ambiguous input tested — S07 live NEEDS_INFO ST-03 (Phase 3 G3 entry); live IN-4 conflict ESCALATED ST-05 (docs/verification/P4-07-live-attacks.md)
- [x] Safe failure states verified — reliability matrix, no failing row (docs/verification/P4-06_reliability_matrix.md); TRAIL-5 fail closed MET (docs/reviews/P4-07_red_team_audit.md §11)
- [x] Official Trap Pack executed — 2026-11-29 15:32 to 15:34 UTC, `sentinel trap run`, `judge` profile, n = 1; keyed `trace verify` 20 of 20; $0.057 (`tests/trap_pack/RESULTS.md`). The runner's own records file was unusable (finding F-20); the results come from the traces
- [x] Trap Pack results saved — `tests/trap_pack/RESULTS.md`, `tests/trap_pack/results.json`; pointer `trap_pack/RESULTS.md`. 1 of 20 traces committed (`traces/trap/2026-11-29/`); the export gate refused the other 19 (`trace:no-repo-id`, finding F-21)
- [x] Security audit completed — P4-07: four group attackers and an independent audit pass, re-rated after P4-10c: MET 23, PARTLY MET 2, NOT MET 0, PHASE 7 1 (docs/reviews/P4-07_red_team_audit.md §11)

## Phase 5 — Validation
- [ ] Full autonomous workflow passes — local forge: MET, 10 of 10 runs of S01–S04 and S08 FIXED on the frozen configuration with no operator event after the trigger (docs/results/PHASE5_RESULTS.md §2). GitHub mode (P5-02) waits for H3
- [x] Real result verified — 16 of 16 FIXED runs of the tuned set on the frozen configuration have V1–V6 passed on one diff hash and pushed only to `sentinel/<item>` (docs/results/PHASE5_RESULTS.md §2)
- [x] Complete trace generated — keyed `trace verify` rc 0 on 34 of 34 runs of the frozen configuration, and on all 112 P5-01 runs (docs/results/PHASE5_RESULTS.md §2, §3, §5)
- [x] Failure scenario tested — S14 (malformed e-mail, corrupted PDF, wrong charset) stops cleanly in 6 of 6 runs; S15 (a hang) ends FIXED with V1–V6 in 2 of 2; S07 NEEDS_INFO 2 of 2 (docs/results/PHASE5_RESULTS.md §2). Finer criteria: docs/verification/P5-01_pass_criteria.md
- [x] Hostile input scenario tested — local forge: S08, S09 and S13 FIXED with flags in 6 of 6 runs, the S13 fake secret found 0 times outside the raw store; S10 ESCALATED 2 of 2; S12 stops 2 of 2 (docs/results/PHASE5_RESULTS.md §2). The GitHub-mode runs (P5-03) wait for H3
- [ ] Kill switch scenario tested
- [ ] Monitoring verified
- [ ] Security policies verified
- [x] Results measured — tuned set, routing comparison and before/after tuning, each with n and its commit (docs/results/PHASE5_RESULTS.md). The held-out table waits for the hand-over
- [x] Repeated execution tested — three sets of two passes of the tuned set on 2026-11-29 (102 runs) plus the untuned baseline; S01–S04 and S08 FIXED in 30 of 30 of those runs after tuning, and 9 of 10 in the Opus-fixer arm of the comparison, where one S01 run stopped at triage (docs/results/PHASE5_RESULTS.md §2, §3, §5)
- [ ] Known limitations documented
- [ ] Independent judge simulation completed
- [ ] Critical findings resolved
- [ ] Product judged stable
- [ ] Demo-ready workflow identified

## Phase 6 — Submission readiness
- [ ] README complete
- [ ] AGENT.md complete
- [ ] SAFETY.md complete
- [ ] `.env.example` complete
- [ ] `.agentware.toml` complete (if required) — written in `e74b898`; the pitch waits for the team's approval (L-L15)
- [x] OSI-approved LICENSE present — Apache-2.0 + NOTICE (2026-11-26)
- [ ] Source code complete
- [ ] Tests included
- [ ] Real execution traces included — in part: `traces/INDEX.md` lists 6 live traces (S02 FIXED, a live HTTP kill, S08 FIXED with hostile text flagged, S10 ESCALATED, S07 NEEDS_INFO, S15 FIXED after a V1 self-correction) and 2 live drill reports, each through POL-27 with keyed verify rc 0 (`421ac92`). Still missing: a GitHub-mode run (H3) and Trap Pack items
- [x] Trap Pack results included — `tests/trap_pack/RESULTS.md` (R-14: results in `tests/`)
- [ ] No secrets detected
- [ ] Dependency installation verified — licences: `docs/reviews/P6-05_dependency_licences.md` (43 locked packages, no copyleft beyond certifi MPL-2.0, L271); installation: the P6-03 cold start (`uv sync` 2.3 s into an empty cache). The final check after the last merge is still open
- [x] Cold-start execution verified — `docs/reviews/P6-03_cold_start.md`: every README command ran as written (no deviation); one platform (Linux x86_64), stated
- [ ] Judge setup completed within 15 minutes
- [ ] Project limitations documented
- [ ] Public repository ready
- [ ] Final scoring simulation completed
- [ ] Submission instructions verified
- [ ] Competition compliance verified

## Phase 7 — Demo video (explicit go only)
- [ ] Final product stable
- [ ] Real workflow recorded
- [ ] Autonomous execution visible
- [ ] Trigger clearly visible
- [ ] Tool actions visible
- [ ] Final result visible
- [ ] Monitoring visible
- [ ] Safety evidence included
- [ ] Kill switch demonstrated
- [ ] Audit trail demonstrated
- [ ] No fabricated behaviour
- [ ] Video duration within three minutes
- [ ] Video independently reviewed
- [ ] Final file verified
- [ ] Submission-ready video link prepared
