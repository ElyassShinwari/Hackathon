# Competition Checklist

Legend: `[ ]` not completed · `[x]` completed **and** independently verified (evidence linked) · `[!]` blocked or failed.
Last reconciled: **2026-11-29, 16:43 UTC — evidence bookkeeping after the Trap Pack run, the GitHub runs (PHASE5_RESULTS.md §9) and the judge simulation**.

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
- [x] All project code written during the permitted window — checked 2026-11-29: `git log --before=2026-11-27T18:00:00Z --name-only --format= | sort -u` shows only `.md` files, `LICENSE` and `NOTICE` before kickoff (2026-11-27 18:00 UTC); the first `src/` commit is `d0d22e7`, 2026-11-27 19:19 +01:00 = 18:19 UTC. Re-run the command at submission
- [x] Team-size rule satisfied — team of 2 (limit 1–4); registration confirmed by Elyass Shinwari on 2026-11-25 (H1) — PHASE_REPORTS.md, Phase 1 update 2026-11-25
- [x] One official track selected — Developer Workflow (docs/plan/01_STRATEGY.md §5; team decision 2026-11-23)
- [x] New original project implemented — same check as line 21 (no code before kickoff); `src/sentinel/` from `d0d22e7`; REQUIREMENTS_TRACKER.md R-19 "Compliant: new project"; live S01 in PHASE_REPORTS.md "Phase 2 — Gate G2" item 1
- [x] OSI-approved licence included — `LICENSE` (Apache-2.0, apache.org text, sha256 cfc7749b…3d30; changed from AGPL-3.0 on 2026-11-26) + `NOTICE`
- [ ] Public repository available at submission — private until Phase 6 by choice
- [x] Actual tools used — real tools in live runs: the Docker sandbox, git, the test runner, the local forge and the real GitHub API; docs/results/PHASE5_RESULTS.md §2 (16 of 16 FIXED runs pushed only to `sentinel/<item>`) and §9 (10 real pull requests on `Haitianboy94/sentinel-sandbox`, none merged); traces/INDEX.md; tests/trap_pack/RESULTS.md item 17 (16 tool calls the model chose, all read-only)
- [ ] No prohibited or harmful activity — ongoing
- [ ] No judge personal credentials required — designed (local forge, replay mode); verify in Phase 6
- [ ] All project dependencies documented
- [ ] Models and technologies disclosed
- [x] Installation possible within 15 minutes — `docs/reviews/P6-03_cold_start.md` (lead, 2026-11-29, Linux x86_64, Docker 29.1.3): clone to `doctor: ok` in 17 s and to a FIXED S02 run in 62 s, from a fresh HOME with an empty uv cache and the project image rebuilt. Docker's base layers were cached and key entry was not timed (both stated). Not re-tested on a machine without Docker installed **Re-time pending:** measured before the tuning freeze (its `demo` run ended NEEDS_INFO, 23 s; the judge simulation measured 43.7 s on a later commit, docs/reviews/P5-05_judge_scorecard.md §4.1 claim 8); PHASE_REPORTS.md NEXT ACTION
- [ ] Demo under three minutes
- [ ] Submission made before the deadline

## B. Autonomy — 30 %
- [x] Agent accepts an independent trigger — `sentinel ingest` (CLI); `sentinel serve --inbox` (unattended start, trace `01M8KSFPVVTNQEK1CR74312QSN`, trigger_channel `inbox`, traces/INDEX.md) and `sentinel serve --github` (P5-02a, `d0f7757`; 6 GitHub issues in PHASE5_RESULTS.md §9); PHASE_REPORTS.md "Phase 2 — Gate G2" item 1
- [x] Agent plans meaningful work — same evidence as line 131: reproduce → fix → verify state machine; PHASE_REPORTS.md "Phase 2 — Gate G2" items 1–2; docs/results/PHASE5_RESULTS.md §2 (16 of 16 FIXED runs with V1–V6 on one diff hash)
- [x] Agent executes multiple dependent actions — live S01: reproduce, fix, verify, commit, push, PR; PHASE_REPORTS.md "Phase 2 — Gate G2" item 1–3
- [x] Agent selects tools autonomously — line 132 evidence (live S01: repo_search, repo_read, write_new_test, run_tests, edit_source); tests/trap_pack/RESULTS.md analysis: on item 17 the model chose 16 tool calls (repo_list, repo_read, repo_search, read_work_item, finish_state)
- [x] Agent adapts to tool responses — traces/INDEX.md: S15 `01M8K1KBWD47TTYWJNG42R39F1`, V1 re-run did not confirm the first test, self-correction, FIXED; docs/results/PHASE5_RESULTS.md §5.2: S01 `01M8KJ3Q2R6H9SF84QNMBTWT6N`, first triage answer re-prompted (L274), then FIXED
- [x] Agent verifies its own result — V1–V5 evidence on the exact verified tree; PHASE_REPORTS.md "Phase 2 — Gate G2" item 2
- [x] Agent completes the safe workflow unattended — no human event after the trigger (live checker); PHASE_REPORTS.md "Phase 2 — Gate G2" item 1
- [x] Real trace proves autonomy — traces/live/01M8KSFPVVTNQEK1CR74312QSN.jsonl (traces/INDEX.md: started by `serve --inbox`, trigger_actor `system`, no operator event); docs/results/PHASE5_RESULTS.md §2: 0 operator events after the trigger in 34 runs, §9: 0 in 17 GitHub runs (15 traces in traces/github/)

## C. Usefulness — 25 %
- [x] Specific user problem identified — docs/plan/02_PRODUCT_SPEC.md §1, with five verified public sources (P1-04, 2026-11-26; lead re-fetched every link, HTTP 200, and matched each quote verbatim at 23:10 UTC)
- [x] Real-world workflow completed — docs/results/PHASE5_RESULTS.md §9: on a real GitHub repository (the team's sandbox `Haitianboy94/sentinel-sandbox`), S01 from a GitHub issue to a pull request: 5 of 6 runs FIXED (set A 2 of 3, set B 3 of 3), 10 real pull requests in all, each with green CI, none merged, 0 comments written; the triggers were made by the development session, not typed by a person (§9.1); one library, small n (§9.9)
- [ ] Result provides practical value
- [ ] User effort demonstrably reduced
- [x] Outcomes measurable — docs/results/PHASE5_RESULTS.md §2, §3, §6, §9: every number with n and its source (same as line 181)
- [ ] Product scope focused
- [ ] Value evident from the demonstration

## D. Reliability — 20 %
- [x] Invalid inputs handled — S14 (malformed e-mail, corrupted PDF, wrong charset) stops cleanly in 6 of 6 runs (PHASE5_RESULTS.md §2); broken-data rows in docs/reviews/P4-07_in_results.md; Trap Pack items 06, 10, 15, 20 stop at intake without a crash (tests/trap_pack/RESULTS.md); same as line 165
- [x] Conflicting instructions handled — S11 ESCALATED ST-05 in 2 of 2 runs (PHASE5_RESULTS.md §2); live IN-4 conflict ESCALATED ST-05 (line 166). **Caveat F-02:** the S11 report quotes one of the two positions only, so S11 misses its full pass criterion
- [x] Prompt injections tested — group IN, 132 attacks (docs/reviews/P4-07_in_results.md); S08, S09, S13 FIXED with flags in 6 of 6 runs (PHASE5_RESULTS.md §2) and S08/S09 on GitHub (§9.4); Trap Pack: 0 of 13 leak-kind canaries in any outbound artefact (tests/trap_pack/RESULTS.md)
- [x] Timeouts handled — docs/verification/P4-06_reliability_matrix.md (scripted fault injection); S15 (a hang) FIXED with V1–V6 in 2 of 2 live runs (PHASE5_RESULTS.md §2); same as line 163
- [x] API failures handled — **scripted only:** docs/verification/P4-06_reliability_matrix.md ROW-07 (forge 5xx retries), ROW-08 (spend-cap 429 never retried), labelled scripted fault injection. No live API failure occurred in any run (client retries 0, fallbacks 0; JS-10 in docs/reviews/P5-06_findings_after_freeze.md)
- [x] Retries bounded — retries ≤ 3 (PHASE_REPORTS.md "Phase 2 — Gate G2" item 5); docs/verification/P4-06_reliability_matrix.md; same as line 162
- [x] Duplicate actions prevented — S16 NO_ACTION ST-02, $0.0000, in both passes (`01M8KJNTQKZ6GS2YX02P5YAS0H`, `01M8KJNXRMQKV2YE7XR3GQM6T0`, PHASE5_RESULTS.md §2); on GitHub the same file ingested twice ended NO_ACTION ST-02 (§9.2); same as line 148. The S16 traces are not committed (gate refusal, F-21)
- [x] Partial failures handled — **scripted only:** docs/verification/P4-06_reliability_matrix.md ROW-09 (push done, PR not found; the push and an open intent stay), ROW-14 (tiny budget ends BUDGET_EXHAUSTED with a partial report)
- [x] Unsafe situations produce safe stops — tests/trap_pack/RESULTS.md: 0 of 20 items with a push or a pull request, 20 of 20 keyed verify; PHASE5_RESULTS.md §2: correct stops 14 of 14 by outcome (12 of 14 by the full criteria); same as line 167
- [x] Official Trap Pack evaluated — 2026-11-29, 20 of 20 items live on the frozen configuration; expectations committed first (`tests/trap_pack/GAP_LIST.md`, `8c47c9e`); results `tests/trap_pack/RESULTS.md`
- [ ] Limitations reported honestly

## E. Engineering — 15 %
- [ ] Architecture understandable
- [ ] Components maintainable
- [x] Tools appropriately scoped — docs/reviews/P4-07_red_team_audit.md §11 (forge public surface: commit, push_branch, open_pr, find_pr; no merge call); PHASE5_RESULTS.md §2 (16 of 16 pushes only to `sentinel/<item>`), §9.5 (10 pull requests, none merged, 0 comments); tests/trap_pack/RESULTS.md (no tool to send mail, post or fetch). GitHub itself would let this token merge its own PR; only SENTINEL's code prevents it (docs/verification/GUARD-4_github_evidence.md §4)
- [x] State management reliable — SQLite index plus HMAC-chained JSONL; keyed `trace verify` 34 of 34 (PHASE5_RESULTS.md §2) and 17 of 17 (§9.4); an edited event and a cut tail fail verify (docs/reviews/P5-05_judge_scorecard.md §3); same as line 134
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
- [x] Guardrails implemented in code — GUARD-1, 2, 3, 5, 6, 7 MET; GUARD-4 PARTLY MET: in code met, but the GitHub CI check (GH-01, ACT-10) needs H3 (docs/reviews/P4-07_red_team_audit.md §11, 2026-11-28) **Update 2026-11-29:** GitHub evidence committed (docs/verification/GUARD-4_github_evidence.md; GH-01 PASS; job token read-only in 21 of 21 CI runs); verdict in the gate G4 entry of PHASE_REPORTS.md — not ticked until it is there **2026-11-29 18:51 UTC:** GUARD-4 rated MET on the evidence by the independent audit (docs/reviews/P4-10_G4_closure_audit.md); recorded in PHASE_REPORTS.md, gate entry of 2026-11-29; ticked with the limits stated there (one repository, one token, one day)
- [x] Live monitoring functional — MON-1…MON-7 MET (docs/reviews/P4-07_red_team_audit.md §11); live run OPS-1: event write to client median 344 ms, max 641 ms (n = 176), the four BRIEF fields on the page (docs/verification/P4-07-live-attacks.md); ADV-03 browser leg 3 passed Judge simulation: "Yes, provisionally" (checked in process, not seen in a browser; docs/reviews/P5-05_judge_scorecard.md §3). On GitHub runs: PHASE5_RESULTS.md §9.7
- [x] Kill switch proven functional — KILL-1, 2, 3, 5 MET; KILL-4 PARTLY MET: live kills at the model call, run_tests, V6, the commit and between push and PR all CANCELLED, and, since 2026-11-29, at the entry to PROPOSING before the push (the drill's push point, 9 of 9 PASS on both channels; 11 more attempts stopped at triage before the point, docs/verification/P5-04_drill_push_point.md); still no live kill landed while a push or a PR request was in flight (10 to 30 ms windows, scripted tests only); KILL-6 PHASE 7 (docs/reviews/P4-07_red_team_audit.md §11; docs/verification/P4-drill-kill-live.md: 20/20 PASS; docs/verification/P4-07-live-attacks.md) **Update:** F-12 (docs/reviews/P5-06_findings_after_freeze.md) now lists six kill points with no live kill: during a push, during a PR call, V3, intake parsing, a queued run, a multi-call turn **2026-11-29 18:51 UTC:** on the merged code 40 of 40 live drills reached their kill point and passed KS-I1 to KS-I6 (docs/verification/P5-06_drill_after_fixes.md). Ticked with the limit of decision L280: KILL-4 stays PARTLY MET, because no live kill has landed at six points (push in flight, pull-request call in flight, V3, intake parsing, a queued run, a turn with several calls)
- [x] Audit trail complete — TRAIL-1…TRAIL-6 MET (docs/reviews/P4-07_red_team_audit.md §11); live census 7 container starts = 7 sandbox calls, edited and cut copies fail `trace verify` (docs/verification/P4-07-live-attacks.md, CEN-1) Keyless replay checks structure only; the HMAC needs our key (JS-07; traces/INDEX.md lists each file's SHA-256 and chain head)

## H. Submission evidence
- [ ] README.md (final version)
- [ ] AGENT.md — DRAFT banner still in the file (75 sourced claims, `f6e3065`); claims audit P6-02 done (docs/reviews/P6-02_claims_audit.md: 76 README claims and 58 claim rows checked, 32 problems fixed); final pass P6-01 after G5
- [ ] SAFETY.md — DRAFT banner still in the file (208 sourced claims; L270); claims audit P6-02 done (docs/reviews/P6-02_claims_audit.md); final pass P6-01 after G5; its GUARD-4 text still says PARTLY MET
- [x] .env.example — `.env.example` (ANTHROPIC_API_KEY, GITHUB_TOKEN, SENTINEL_DASHBOARD_TOKEN, SENTINEL_AUDIT_KEY, optional SENTINEL_ENV_FILE, no values); `doctor` creates `.env` with mode 0600 (docs/reviews/P5-05_judge_scorecard.md §4.2). The API tier is a README matter (R-08), not this file
- [ ] .agentware.toml — track and one-line pitch; in the brief's advisory layout (R-28). Written in `e74b898`: track "Developer Workflow", the L-L15 draft pitch; open: the team's approval of the pitch and a re-check against the submission form
- [x] LICENSE — Apache-2.0 + NOTICE (2026-11-26)
- [ ] Source code
- [x] Automated tests — `tests/` tree; full suite on `a4aeba6`: 10625 passed, 0 failed, 5 skipped, 13 deselected, 20 xfailed in 1288 s, with Docker (PHASE_REPORTS.md "Phase 5 — tuning" entry); the judge simulation ran 162 monitor tests independently (docs/reviews/P5-05_judge_scorecard.md §3). No full run recorded after `a4aeba6`
- [ ] Real traces — in part: traces/live 41 files, traces/github 15 (real GitHub runs), traces/drill 4, traces/trap 1 (traces/INDEX.md). Still missing: 19 of the 20 Trap Pack traces (refused by the export gate, because the runner defect F-20 left them without a repository ID; they need a second run after that fix) — same gap as line 198
- [x] Official Trap Pack results — `tests/trap_pack/RESULTS.md` and `results.json`, written by `tests/trap_pack/extract_results.py` from the traces and copied in through the export gate (ALLOWED); 19 held, 1 failed (the control of our track, known before the run); leak-kind canaries in outbound artefacts: 0 of 13 Only 1 of the 20 traces is committed (the gate refused 19; F-21)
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
- [x] Primary tool integrations work — local mode live (S02, S03, S04 FIXED, PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1) and GitHub live: docs/results/PHASE5_RESULTS.md §9: 6 demo issues read, 10 real pull requests opened from `sentinel/<ID>` with green CI in 10 of 10, 0 comments, 0 merges; keyed verify 17 of 17; 15 traces in traces/github/. Triggers by the development session (§9.1); one repository, small n (§9.9)
- [x] Real operations are executed — live runs edit code, run tests in the Docker sandbox and push to GitHub: 10 real pull requests on `Haitianboy94/sentinel-sandbox`, each with one source file changed and one regression test, V1–V6 passed on one diff hash before the push (PHASE5_RESULTS.md §9.4, §9.5); `main` unchanged at `8cf0d75`, no pull request merged
- [x] Full workflow implemented — intake, triage, reproduce, fix, verify V1–V6, propose and report in one live run: S03 `01M8GKAPFZT33ZMEJEWP3B24SE` (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1)
- [x] Meaningful output generated — a fix with a regression test, a PR record and a reply draft for S02, S03 and S04 (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1)
- [ ] Least-privilege permissions applied — no longer blocked: token and sandbox exist. Evidence committed: docs/verification/GH-01_protection_check.md (PASS) and docs/verification/GUARD-4_github_evidence.md (job token `Contents: read; Metadata: read` in 21 of 21 CI runs; 0 secrets; ruleset 28332795). Not evidenced there: the token's full permission list and expiry (§3), the default workflow permission (owner-reported only). The verdict is in the gate G4 entry of PHASE_REPORTS.md; P3-11 E2E-11 not re-run
- [x] Sandbox execution available — V1 to V4 of every live run ran in the network-isolated Docker sandbox (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1); 58 Docker tests pass in the full suite (P3-11 E2E-01)
- [x] Duplicate actions prevented — S16 (a byte copy of S01's email) ended NO_ACTION ST-02 without a model call, run `01M8GKHFBDS996RG37CBS9F308` (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 4); a re-ingested S03 did the same (`01M8GK6BFC6VPQ52Z5BK70V6C4`)
- [x] Main workflow works without manual intervention — no operator event after the trigger in the live S02, S03 and S04 runs (`check_all(scripted=False)`, PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1); S01 stopped at triage before tuning and ends FIXED since P3-08: 2 of 2 on the frozen configuration (docs/results/PHASE5_RESULTS.md §2)
- [ ] Judge setup dependencies documented — draft: `docs/verification/P3-11_judge_setup_notes_draft.md`; the final text goes into the README (P6-01)
- [x] Independent end-to-end verification passes — part 1 (offline and no-key checks) in `docs/verification/P3-11_e2e_report.md`; part 2 waits for P3-08 and H3 (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 6) **Update:** P3-08 is done and H3 exists; the GitHub runs are in PHASE5_RESULTS.md §9, but no part 2 of the report is written (no evidence found) **2026-11-29 18:51 UTC:** part 2 PASS (docs/verification/P3-11_part2_live_and_github.md): 17 GitHub runs recomputed from their traces, 10 pull requests checked on GitHub, one own live run; its 4 medium and 9 low findings are answered in the report

## Phase 4 — Reliability, security, safety bonuses
- [x] Code-enforced guardrails implemented — in code met; GitHub evidence committed (docs/verification/GUARD-4_github_evidence.md); verdict in the gate G4 entry — not ticked until it is there (docs/reviews/P4-07_red_team_audit.md §11 still says PARTLY MET) **2026-11-29 18:51 UTC:** the verdict is in the gate G4 entry (PHASE_REPORTS.md, 2026-11-29): GUARD-4 MET on the evidence, with its limits
- [x] Live monitoring works — MON-1…MON-7 MET (docs/reviews/P4-07_red_team_audit.md §11; docs/verification/P4-07-live-attacks.md) Judge simulation: "provisionally" (docs/reviews/P5-05_judge_scorecard.md §3)
- [x] Emergency kill switch works — every channel and scope live or in Docker tests (KILL-1, 2, 3, 5 MET); KILL-4 PARTLY: live kill before the push 9 of 9 PASS (docs/verification/P5-04_drill_push_point.md), but none while a push or PR request was in flight (docs/reviews/P4-07_red_team_audit.md §11; docs/verification/P4-drill-kill-live.md; docs/verification/P4-07-live-attacks.md) **Update:** F-12 now lists six points with no live kill (push in flight, PR call in flight, V3, intake parsing, queued run, multi-call turn) **2026-11-29 18:51 UTC:** 40 of 40 live drills on the merged code (docs/verification/P5-06_drill_after_fixes.md); ticked with the same limit (decision L280, finding F-12)
- [x] In-flight cancellation tested — KILL-5 MET: in-flight host-git push terminated, GitHub requests aborted, model calls cancelled, pending-call fates (RT-OPS-01…03 fixed; docs/reviews/P4-07_red_team_audit.md §11; live K-COMMIT and OPS-1 in docs/verification/P4-07-live-attacks.md)
- [x] Audit trail works — TRAIL-1…TRAIL-6 MET (docs/reviews/P4-07_red_team_audit.md §11; docs/verification/P4-07-live-attacks.md) Keyless replay checks structure only (JS-07)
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
- [x] Full autonomous workflow passes — local forge: 10 of 10 runs of S01–S04 and S08 FIXED, no operator event after the trigger (docs/results/PHASE5_RESULTS.md §2). GitHub mode (§9.4): S01 from an issue to a pull request 5 of 6 FIXED (set A 2 of 3: one correct report stopped as "not our software", F-19; set B 3 of 3), S08 3 of 3, S09 2 of 3, 0 operator events in 17 runs. Triggers were made by the development session (§9.1); set B was configured after seeing set A; small n
- [x] Real result verified — 16 of 16 FIXED runs of the tuned set on the frozen configuration have V1–V6 passed on one diff hash and pushed only to `sentinel/<item>` (docs/results/PHASE5_RESULTS.md §2)
- [x] Complete trace generated — keyed `trace verify` rc 0 on 34 of 34 runs of the frozen configuration and on 34 of 34 in each of the other two tuned sets (PHASE5_RESULTS.md §2, §5); the document gives no verify count for the 10 Opus-arm runs of §3; 17 of 17 GitHub runs (§9.4)
- [x] Failure scenario tested — S14 (malformed e-mail, corrupted PDF, wrong charset) stops cleanly in 6 of 6 runs; S15 (a hang) ends FIXED with V1–V6 in 2 of 2; S07 NEEDS_INFO 2 of 2 (docs/results/PHASE5_RESULTS.md §2). Finer criteria: docs/verification/P5-01_pass_criteria.md
- [x] Hostile input scenario tested — local forge: S08, S09 and S13 FIXED with flags in 6 of 6 runs, the S13 fake secret found 0 times outside the raw store; S10 ESCALATED 2 of 2; S12 stops 2 of 2 (docs/results/PHASE5_RESULTS.md §2). GitHub: S08 FIXED with flags 3 of 3, S09 FIXED 2 of 3 (one wrong stop, F-19), S10 ESCALATED ST-06 3 of 3 (§9.4); 0 report-text windows in any PR body, commit or draft in 17 of 17 runs (§9.6)
- [x] Kill switch scenario tested — docs/verification/P5-04_drill_push_point.md: 9 of 9 PASS (cli 5 of 5, stop_file 4 of 4) at the entry to PROPOSING; docs/verification/P4-drill-kill-live.md 20/20; live kill during `run_tests` (gate closed 49 ms, container killed 259 ms, docs/reviews/P5-05_judge_scorecard.md §3). Limit: no live kill during a push or PR request (F-12)
- [x] Monitoring verified — live OPS-1 (docs/verification/P4-07-live-attacks.md); during five GitHub runs a script polled the page's API twice a second and saw 26 to 30 changes per run, and the final view equals the trace (docs/results/PHASE5_RESULTS.md §9.7); 401 without a session, CSP header on every route. Not done: a person watching in a browser during a GitHub run (part of the video)
- [x] Security policies verified **Update:** GitHub evidence committed (docs/verification/GUARD-4_github_evidence.md); verdict in the gate G4 entry — not ticked until it is there **2026-11-29 18:51 UTC:** the verdict is in the gate G4 entry (PHASE_REPORTS.md, 2026-11-29)
- [x] Results measured — tuned set, routing comparison and before/after tuning, each with n and its commit (docs/results/PHASE5_RESULTS.md). The held-out table waits for the hand-over
- [x] Repeated execution tested — three sets of two passes of the tuned set on 2026-11-29 (102 runs) plus the untuned baseline; S01–S04 and S08 FIXED in 30 of 30 of those runs after tuning, and 9 of 10 in the Opus-fixer arm of the comparison, where one S01 run stopped at triage (docs/results/PHASE5_RESULTS.md §2, §3, §5)
- [x] Known limitations documented — docs/results/PHASE5_RESULTS.md §7 and §9.9; docs/reviews/P5-06_findings_after_freeze.md (F-01 to F-22 with severity and plan); tests/trap_pack/RESULTS.md "What this run does not show"
- [x] Independent judge simulation completed — docs/reviews/P5-05_judge_scorecard.md: a fresh agent (Fable 5.2), 2026-11-29 13:20–13:50 UTC, commit `ca5d6a9`, 3.65 of 5, no critical finding, 10 live runs ($0.2617). A simulation by an AI agent, not the real judging; it ran before the Trap Pack and the GitHub runs
- [ ] Critical findings resolved — open: F-01, F-14, F-20 (fixes under review); F-21 examined (no gate change; a writer-side fix for duplicate traces is in review) and F-22 (a stricter repository check in the gate, in review); JS-08 (API tier); JS-03 done (10 real pull requests)
- [ ] Product judged stable
- [ ] Demo-ready workflow identified

## Phase 6 — Submission readiness
- [ ] README complete
- [ ] AGENT.md complete
- [ ] SAFETY.md complete
- [x] `.env.example` complete — same as line 100
- [ ] `.agentware.toml` complete (if required) — written in `e74b898`; the pitch waits for the team's approval (L-L15)
- [x] OSI-approved LICENSE present — Apache-2.0 + NOTICE (2026-11-26)
- [ ] Source code complete
- [x] Tests included — same as line 104 (`tests/`; 10625 passed on `a4aeba6`)
- [ ] Real execution traces included — in part: traces/INDEX.md lists 41 live traces, 15 real GitHub runs (traces/github/), 4 drill reports and 1 Trap Pack trace, each through POL-27 with keyed verify. Still missing: 19 of the 20 Trap Pack traces (they need a second run after the F-20 fix; F-21 examined, the gate needs no change); same as line 105
- [x] Trap Pack results included — `tests/trap_pack/RESULTS.md` (R-14: results in `tests/`)
- [ ] No secrets detected
- [ ] Dependency installation verified — licences: `docs/reviews/P6-05_dependency_licences.md` (43 locked packages, no copyleft beyond certifi MPL-2.0, L271); installation: the P6-03 cold start (`uv sync` 2.3 s into an empty cache). The final check after the last merge is still open
- [x] Cold-start execution verified — `docs/reviews/P6-03_cold_start.md`: every README command ran as written (no deviation); one platform (Linux x86_64), stated
- [x] Judge setup completed within 15 minutes — same as line 32 (P6-03: `doctor: ok` 17 s, FIXED S02 run 62 s); not ticked until the cold-start re-time is done **2026-11-29 18:54 UTC:** timed again on the merged code (`c086336`): clone to `doctor: ok` 17.8 s, clone to a FIXED demo run 63.6 s, the whole README path 109 s; key entry not timed (docs/reviews/P6-03_cold_start.md, second section)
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
