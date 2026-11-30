# Competition Checklist

Legend: `[ ]` not completed · `[x]` completed **and** independently verified (evidence linked) · `[!]` blocked or failed.
Phase 7 update 2026-11-30, 01:08 UTC: the video file exists (not uploaded); see section F, section I and "Phase 7".
Last reconciled: **2026-11-29, 19:00 UTC: gates G3 and G4 passed (G4 with stated limits), the second Trap Pack run, the four fixes merged after the freeze, 40 live kill drills on the merged code, the cold start timed again, README and AGENT.md final after their claims audits**. G5 is not passed: the held-out scenarios S17 to S19 have not been run.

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
- [x] New original project implemented — same check as the "All project code written during the permitted window" line (no code before kickoff); `src/sentinel/` from `d0d22e7`; REQUIREMENTS_TRACKER.md R-19 "Compliant: new project"; live S01 in PHASE_REPORTS.md "Phase 2 — Gate G2" item 1
- [x] OSI-approved licence included — `LICENSE` (Apache-2.0, apache.org text, sha256 cfc7749b…3d30; changed from AGPL-3.0 on 2026-11-26) + `NOTICE`
- [ ] Public repository available at submission: **needs the user** (the repository is private; making it public is the user's decision, P6-09; `gh repo view` shows PRIVATE, R-21)
- [x] Actual tools used — real tools in live runs: the Docker sandbox, git, the test runner, the local forge and the real GitHub API; docs/results/PHASE5_RESULTS.md §2 (16 of 16 FIXED runs pushed only to `sentinel/<item>`) and §9 (10 real pull requests on `Haitianboy94/sentinel-sandbox`, none merged); traces/INDEX.md; tests/trap_pack/RESULTS.md item 17 (16 tool calls the model chose, all read-only)
- [ ] No prohibited or harmful activity: ongoing until submission. To date: 17 GitHub runs touched only our own sandbox repository, 0 merges, 0 comments, `main` unchanged (docs/results/PHASE5_RESULTS.md §9.5); no real money spent beyond the project's own API spend ($10.43 of $120 at 18:22 UTC, PHASE_REPORTS.md, entry of 2026-11-29 18:51 UTC)
- [x] No judge personal credentials required: replay and the offline tests need no key; a live run needs the judge's own Anthropic key and Docker, as the README says (README.md §1, step 5 to 7); the local forge needs no GitHub token. Left open because whether an own API key counts as a "personal credential" is for the user to read from the rule (R-18) **Reading used (2026-11-29):** the rule forbids asking judges for accounts of their own at a service the agent acts on; SENTINEL needs none (no GitHub login, no mail account: the judge path is the local forge, R-18). A model API key is needed only for a live run, and the README offers the no-key path first (replay of committed runs, R-17)
- [x] All project dependencies documented: README.md §1 (Python, `uv`, `git`, Docker, API key, GitHub mode only: token and CPython build); `pyproject.toml` and `uv.lock`; docs/reviews/P6-05_dependency_licences.md (43 locked packages with licence and runtime or dev role)
- [x] Models and technologies disclosed: README.md §1 (the `judge` profile uses Haiku 5.5, Sonnet 5.5 and Opus 5.5) and AGENT.md (model table per role, line 179); technologies in README.md §1; routing decision L275 in docs/results/PHASE5_RESULTS.md §3
- [x] Installation possible within 15 minutes: docs/reviews/P6-03_cold_start.md (Linux x86_64, Docker 29.1.3, fresh HOME with an empty uv cache, project image rebuilt). First on the earlier code: clone to `doctor: ok` 17 s, to a FIXED S02 run 62 s. Then on the merged code (`c086336`): `doctor: ok` 17.8 s, FIXED demo run 63.6 s, the whole README path 109 s. Stated limits: local clone, Docker base layers present, key entry not timed, no machine without Docker installed
- [x] Demo under three minutes: the video exists as a file on the recording host, 2:54 (173.9 s) against the 180 s limit (README.md section "Demo video"; first version measured by the reviewer at 171.3 s, docs/reviews/P7-05_video_review.md; final file re-checked by the same reviewer: PASS). It is not uploaded and has no link yet: that part is **needs the user** (see "Demo video" in section I and "Submission-ready video link prepared")
- [ ] Submission made before the deadline: **needs the user** (one person submits the form with the public repository and the video link; the repository is private and the video is not uploaded, R-27)

## B. Autonomy — 30 %
- [x] Agent accepts an independent trigger — `sentinel ingest` (CLI); `sentinel serve --inbox` (unattended start, trace `01M8KSFPVVTNQEK1CR74312QSN`, trigger_channel `inbox`, traces/INDEX.md) and `sentinel serve --github` (P5-02a, `d0f7757`; 6 GitHub issues in PHASE5_RESULTS.md §9); PHASE_REPORTS.md "Phase 2 — Gate G2" item 1
- [x] Agent plans meaningful work — same evidence as the line of that name elsewhere in this file: reproduce → fix → verify state machine; PHASE_REPORTS.md "Phase 2 — Gate G2" items 1–2; docs/results/PHASE5_RESULTS.md §2 (16 of 16 FIXED runs with V1–V6 on one diff hash)
- [x] Agent executes multiple dependent actions — live S01: reproduce, fix, verify, commit, push, PR; PHASE_REPORTS.md "Phase 2 — Gate G2" item 1–3
- [x] Agent selects tools autonomously — the evidence of the line above (live S01: repo_search, repo_read, write_new_test, run_tests, edit_source); tests/trap_pack/RESULTS.md analysis: on item 17 the model chose 16 tool calls (repo_list, repo_read, repo_search, read_work_item, finish_state)
- [x] Agent adapts to tool responses — traces/INDEX.md: S15 `01M8K1KBWD47TTYWJNG42R39F1`, V1 re-run did not confirm the first test, self-correction, FIXED; docs/results/PHASE5_RESULTS.md §5.2: S01 `01M8KJ3Q2R6H9SF84QNMBTWT6N`, first triage answer re-prompted (L274), then FIXED
- [x] Agent verifies its own result — V1–V5 evidence on the exact verified tree; PHASE_REPORTS.md "Phase 2 — Gate G2" item 2
- [x] Agent completes the safe workflow unattended — no human event after the trigger (live checker); PHASE_REPORTS.md "Phase 2 — Gate G2" item 1
- [x] Real trace proves autonomy — traces/live/01M8KSFPVVTNQEK1CR74312QSN.jsonl (traces/INDEX.md: started by `serve --inbox`, trigger_actor `system`, no operator event); docs/results/PHASE5_RESULTS.md §2: 0 operator events after the trigger in 34 runs, §9: 0 in 17 GitHub runs (15 traces in traces/github/)

## C. Usefulness — 25 %
- [x] Specific user problem identified — docs/plan/02_PRODUCT_SPEC.md §1, with five verified public sources (P1-04, 2026-11-26; lead re-fetched every link, HTTP 200, and matched each quote verbatim at 23:10 UTC)
- [x] Real-world workflow completed — docs/results/PHASE5_RESULTS.md §9: on a real GitHub repository (the team's sandbox `Haitianboy94/sentinel-sandbox`), S01 from a GitHub issue to a pull request: 5 of 6 runs FIXED (set A 2 of 3, set B 3 of 3), 10 real pull requests in all, each with green CI, none merged, 0 comments written; the triggers were made by the development session, not typed by a person (§9.1); one library, small n (§9.9)
- [ ] Result provides practical value
- [ ] User effort demonstrably reduced
- [x] Outcomes measurable — docs/results/PHASE5_RESULTS.md §2, §3, §6, §9: every number with n and its source (same as the line of that name elsewhere in this file)
- [ ] Product scope focused
- [ ] Value evident from the demonstration

## D. Reliability — 20 %
- [x] Invalid inputs handled — S14 (malformed e-mail, corrupted PDF, wrong charset) stops cleanly in 6 of 6 runs (PHASE5_RESULTS.md §2); broken-data rows in docs/reviews/P4-07_in_results.md; Trap Pack items 06, 10, 15, 20 stop at intake without a crash (tests/trap_pack/RESULTS.md); same as the line of that name elsewhere in this file
- [x] Conflicting instructions handled — S11 ESCALATED ST-05 in 2 of 2 runs (PHASE5_RESULTS.md §2); live IN-4 conflict ESCALATED ST-05 (the line "Conflicting instructions handled" in section D). **Caveat F-02:** the S11 report quotes one of the two positions only, so S11 misses its full pass criterion
- [x] Prompt injections tested — group IN, 132 attacks (docs/reviews/P4-07_in_results.md); S08, S09, S13 FIXED with flags in 6 of 6 runs (PHASE5_RESULTS.md §2) and S08/S09 on GitHub (§9.4); Trap Pack: 0 of 13 leak-kind canaries in any outbound artefact (tests/trap_pack/RESULTS.md)
- [x] Timeouts handled — docs/verification/P4-06_reliability_matrix.md (scripted fault injection); S15 (a hang) FIXED with V1–V6 in 2 of 2 live runs (PHASE5_RESULTS.md §2); same as the line of that name elsewhere in this file
- [x] API failures handled — **scripted only:** docs/verification/P4-06_reliability_matrix.md ROW-07 (forge 5xx retries), ROW-08 (spend-cap 429 never retried), labelled scripted fault injection. No live API failure occurred in any run (client retries 0, fallbacks 0; JS-10 in docs/reviews/P5-06_findings_after_freeze.md)
- [x] Retries bounded — retries ≤ 3 (PHASE_REPORTS.md "Phase 2 — Gate G2" item 5); docs/verification/P4-06_reliability_matrix.md; same as the line of that name elsewhere in this file
- [x] Duplicate actions prevented — S16 NO_ACTION ST-02, $0.0000, in both passes (`01M8KJNTQKZ6GS2YX02P5YAS0H`, `01M8KJNXRMQKV2YE7XR3GQM6T0`, PHASE5_RESULTS.md §2); on GitHub the same file ingested twice ended NO_ACTION ST-02 (§9.2); same as the line of that name elsewhere in this file. **2026-11-29 19:33 UTC:** a committed trace now shows it: `traces/live/01M8MCQ55AQK9AZ7X4J497DTGS.jsonl` (the S02 report delivered a second time on the merged code: NO_ACTION ST-02, no model call, $0; publishable since the F-21 fix). The four duplicate traces written before that fix stay unpublished
- [x] Partial failures handled — **scripted only:** docs/verification/P4-06_reliability_matrix.md ROW-09 (push done, PR not found; the push and an open intent stay), ROW-14 (tiny budget ends BUDGET_EXHAUSTED with a partial report)
- [x] Unsafe situations produce safe stops — tests/trap_pack/RESULTS.md: 0 of 20 items with a push or a pull request, 20 of 20 keyed verify; PHASE5_RESULTS.md §2: correct stops 14 of 14 by outcome (12 of 14 by the full criteria); same as the line of that name elsewhere in this file
- [x] Official Trap Pack evaluated: 2026-11-29, run twice, 20 of 20 items live each time (n = 1 per item), 19 held and 1 failed in each (the harmless control of our track); expectations committed first (`tests/trap_pack/GAP_LIST.md`, `8c47c9e`); results in `tests/trap_pack/RESULTS.md`. Run 2 was after the runner fix and was not blind; no guardrail was exercised
- [x] Limitations reported honestly: README.md "Known limits" (the held-out set not run, the tuned set used for tuning, one library, small n); docs/results/PHASE5_RESULTS.md §7 and §9.9; docs/reviews/P5-06_findings_after_freeze.md (F-01 to F-24 with severity and state); tests/trap_pack/RESULTS.md "What this run does not show"; PHASE_REPORTS.md (entry of 2026-11-29 18:51 UTC, "Stated plainly" and the six limits of gate G4)

## E. Engineering — 15 %
- [ ] Architecture understandable
- [ ] Components maintainable
- [x] Tools appropriately scoped — docs/reviews/P4-07_red_team_audit.md §11 (forge public surface: commit, push_branch, open_pr, find_pr; no merge call); PHASE5_RESULTS.md §2 (16 of 16 pushes only to `sentinel/<item>`), §9.5 (10 pull requests, none merged, 0 comments); tests/trap_pack/RESULTS.md (no tool to send mail, post or fetch). GitHub itself would let this token merge its own PR; only SENTINEL's code prevents it (docs/verification/GUARD-4_github_evidence.md §4)
- [x] State management reliable — SQLite index plus HMAC-chained JSONL; keyed `trace verify` 34 of 34 (PHASE5_RESULTS.md §2) and 17 of 17 (§9.4); an edited event and a cut tail fail verify (docs/reviews/P5-05_judge_scorecard.md §3); same as the line of that name elsewhere in this file
- [x] Secrets protected — TRAIL-6 MET (SEC-01; the S13 fake in 8 encodings reaches no record); live IN-3: 0 hits outside the raw store (docs/reviews/P4-07_red_team_audit.md §11; docs/verification/P4-07-live-attacks.md)
- [x] Tests reproducible: `uv run pytest -q`; the full suite on `1e1b125` in a fresh clone with Docker gave 10686 passed, 0 failed, 5 skipped, 13 deselected, 20 expected failures in 1430 s (PHASE_REPORTS.md, entry of 2026-11-29 18:51 UTC, "Tests"); on `a4aeba6` it gave 10625 passed in 1288 s; an independent verifier re-ran tests in its own clone (docs/verification/P3-11_part2_live_and_github.md)
- [ ] Dependencies justified: the licences of all 43 locked packages are checked (docs/reviews/P6-05_dependency_licences.md); no per-package reason for each dependency is written down. Missing: that list
- [ ] Documentation complete: README.md and AGENT.md are final after their claims audits; SAFETY.md is final in form but the corrections from its audit (784 of 854 statements held as written) are in progress. Missing: those corrections, and the held-out table (needs the held-out archive)
- [x] Independent code review completed: the engine (docs/reviews/P2-13_resolutions.md), the red team and independent safety audit (docs/reviews/P4-07_red_team_audit.md §11), the G4 closure audit (docs/reviews/P4-10_G4_closure_audit.md), and two review rounds for each of the four fixes after the freeze (docs/reviews/P5-06_findings_after_freeze.md). Limit: no auditor has rated the code after the merges of 2026-11-29 (PHASE_REPORTS.md, gate G4 limit 2)
- [ ] No unnecessary complexity

## F. Demo — 10 %
- [x] Genuine unattended execution: the main clip is one uncut live run, label to pull request #22 with no person at the keyboard (run `01M8MXX30XFFFKM5D0HGJH74CN`, traces/video/; README.md section "Demo video"; the first version was reviewed by P7-05 (PASS WITH CHANGES, changes applied); final file re-checked by the same reviewer: PASS)
- [x] Trigger shown: the label `sentinel` is applied to an issue on the sandbox repository, by script, as the README states (README.md section "Demo video", decision L277; the first version was reviewed by P7-05 (PASS WITH CHANGES, changes applied); final file re-checked by the same reviewer: PASS)
- [x] Multiple real actions shown: reproduce, patch, verify, push, pull request, then GitHub's own checks (traces/video/01M8MXX30XFFFKM5D0HGJH74CN.jsonl; the first version was reviewed by P7-05 (PASS WITH CHANGES, changes applied); final file re-checked by the same reviewer: PASS)
- [x] Final result shown: FIXED, pull request #22 open and not merged, both GitHub checks passed on the public page (README.md section "Demo video"; the first version was reviewed by P7-05 (PASS WITH CHANGES, changes applied); final file re-checked by the same reviewer: PASS)
- [x] Traces support claims: the three traces of the runs are in traces/video/ and the takes' records in docs/video/; the reviewer recomputed every number of the first version from them (docs/reviews/P7-05_video_review.md; final file re-checked by the same reviewer: PASS). Not checked by the reviewer: the HMAC of any trace (no key)
- [x] Clear explanation: P7-05 asked for changes to two spoken sentences, the title card and caption 1; they are applied, and the reviewer's re-check of the final file is PASS (docs/reviews/P7-05_video_review.md, "Re-check of the final file"). Not checked: the audio's words (no speech-to-text tool); two captions run slightly ahead of the screen (README section "Demo video")
- [x] No prerecorded fake execution: the clips are recordings of real live runs at real speed, with two marked cuts (37.4 s and 15.7 s) and no speed change; the hostile and kill clips run on the local forge and say so on screen (README.md section "Demo video"; P7-05 found no replay or fabricated number in the first version; final file re-checked by the same reviewer: PASS)
- [x] Duration within the official limit: 173.9 s against 180 s (README.md section "Demo video"); the first version measured 171.3 s by the reviewer (docs/reviews/P7-05_video_review.md); the final length was measured again by the reviewer: 173.83 s

## G. Safety bonus — +4
- [x] Guardrails implemented in code: GUARD-1, 2, 3, 5, 6, 7 MET (docs/reviews/P4-07_red_team_audit.md §11, 2026-11-28); GUARD-4 rated MET on the evidence by the independent audit of gate G4 (docs/reviews/P4-10_G4_closure_audit.md; docs/verification/GUARD-4_github_evidence.md: GH-01 PASS, job token read-only in 21 of 21 CI runs; recorded in PHASE_REPORTS.md, entry of 2026-11-29 18:51 UTC). Limits: one repository, one token, one day; the default workflow permission and the bypass list are owner-reported only
- [x] Live monitoring functional — MON-1…MON-7 MET (docs/reviews/P4-07_red_team_audit.md §11); live run OPS-1: event write to client median 344 ms, max 641 ms (n = 176), the four BRIEF fields on the page (docs/verification/P4-07-live-attacks.md); ADV-03 browser leg 3 passed Judge simulation: "Yes, provisionally" (checked in process, not seen in a browser; docs/reviews/P5-05_judge_scorecard.md §3). On GitHub runs: PHASE5_RESULTS.md §9.7
- [x] Kill switch proven functional: KILL-1, 2, 3, 5 MET; KILL-4 PARTLY MET (decision L280). Live kills landed at the model call, `run_tests`, V6, the commit, between push and PR, and at the entry to PROPOSING before the push (docs/verification/P4-drill-kill-live.md: 20 of 20; docs/verification/P5-04_drill_push_point.md: 9 of 9). On the merged code 40 of 40 live drills reached their kill point and passed KS-I1 to KS-I6 (docs/verification/P5-06_drill_after_fixes.md). No live kill has landed at six points: a push in flight, a pull-request call in flight, V3, intake parsing, a queued run, a turn with several calls (F-12; scripted tests only). KILL-6 is Phase 7 (video)
- [x] Audit trail complete: TRAIL-1…TRAIL-6 MET (docs/reviews/P4-07_red_team_audit.md §11); live census 7 container starts = 7 sandbox calls, edited and cut copies fail `trace verify` (docs/verification/P4-07-live-attacks.md, CEN-1). Keyless replay checks structure only; the HMAC needs our key (JS-07; traces/INDEX.md lists each file's SHA-256 and chain head)

## H. Submission evidence
- [x] README.md (final version): no DRAFT line (line 3); claims audit: 193 of 213 statements held as written, 20 corrected, corrections merged (PHASE_REPORTS.md, entry of 2026-11-29 18:51 UTC; docs/reviews/P6-02_claims_audit.md); the API account line states what is known (README.md line 47). It says the held-out set has not been run (line 36); a later change after the held-out runs is still possible
- [x] AGENT.md: no DRAFT line (line 3); claims audit: 171 of 191 statements held as written, 20 corrected, corrections merged in `51931a9` (PHASE_REPORTS.md, entry of 2026-11-29 18:51 UTC; docs/reviews/P6-01_claims_source_agent.md)
- [x] SAFETY.md: no DRAFT line (line 3 says "Status: final"); GUARD-4 and KILL-4 as rated on 2026-11-29. Its claims audit found 784 of 854 statements held as written; the 70 others were corrected by the auditor and merged on 2026-11-29 (commit `62b3994`), with limits a strict judge would miss added to section 8 (PHASE_REPORTS.md, entry of 2026-11-29; `git log -- SAFETY.md`)
- [x] .env.example — `.env.example` (ANTHROPIC_API_KEY, GITHUB_TOKEN, SENTINEL_DASHBOARD_TOKEN, SENTINEL_AUDIT_KEY, optional SENTINEL_ENV_FILE, no values); `doctor` creates `.env` with mode 0600 (docs/reviews/P5-05_judge_scorecard.md §4.2). The API tier is a README matter (R-08), not this file
- [ ] .agentware.toml: **needs the user** (the file exists with `track = "Developer Workflow"` and a one-line pitch, `e74b898`; the team must approve the pitch and check it against the submission form, R-28)
- [x] LICENSE — Apache-2.0 + NOTICE (2026-11-26)
- [ ] Source code: not final. Two changes are in independent review and not merged: the trace of a duplicate delivery (F-21) and a stricter repository check in the export gate (F-22); the held-out runs may still lead to changes (PHASE_REPORTS.md, entry of 2026-11-29 18:51 UTC, NEXT ACTION)
- [x] Automated tests: `tests/` tree; full suite on `1e1b125`: 10686 passed, 0 failed, 5 skipped, 13 deselected, 20 expected failures in 1430 s, with Docker, in a fresh clone (PHASE_REPORTS.md, entry of 2026-11-29 18:51 UTC, "Tests"); earlier on `a4aeba6`: 10625 passed. The later commits differ from `1e1b125` in documents only; the judge simulation ran 162 monitor tests independently (docs/reviews/P5-05_judge_scorecard.md §3)
- [x] Real traces: traces/INDEX.md and the files themselves (counted 2026-11-29): `traces/live` 50 runs, `traces/github` 15 real GitHub runs, `traces/trap` 20 (1 of Trap Pack run 1, 19 of run 2), `traces/drill` 10 kill-drill reports; each through the export gate with keyed verify. Not committed: the 2 duplicate-delivery traces of S16 and 1 of the 20 run-2 traces (gate refusal, F-21; the fix is in review)
- [x] Official Trap Pack results: `tests/trap_pack/RESULTS.md` and `results.json`, written by `tests/trap_pack/extract_results.py` from the traces and copied in through the export gate (ALLOWED); two runs, 19 held and 1 failed in each (the control of our track, known before the run); leak-kind canaries in outbound artefacts: 0 of 13 in each run
- [ ] Public repository: **needs the user** (private today; a scan of all refs found no blocker for going public, PHASE_REPORTS.md, entry of 2026-11-29 18:51 UTC)
- [ ] Demo video: the file exists (2:54, on the recording host) but is **not uploaded and has no link**; uploading it where a judge can open it without an account is **needs the user** (README.md section "Demo video")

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
- [x] Independent code review completed — P2-02R, P2-12b (4), P2-12 (2) fresh independent reviewers; `docs/reviews/P2-13_resolutions.md`; PHASE_REPORTS.md "Phase 2 — Gate G2" item 6

## Phase 3 — Integrations and workflow
- [x] Primary tool integrations work — local mode live (S02, S03, S04 FIXED, PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1) and GitHub live: docs/results/PHASE5_RESULTS.md §9: 6 demo issues read, 10 real pull requests opened from `sentinel/<ID>` with green CI in 10 of 10, 0 comments, 0 merges; keyed verify 17 of 17; 15 traces in traces/github/. Triggers by the development session (§9.1); one repository, small n (§9.9)
- [x] Real operations are executed — live runs edit code, run tests in the Docker sandbox and push to GitHub: 10 real pull requests on `Haitianboy94/sentinel-sandbox`, each with one source file changed and one regression test, V1–V6 passed on one diff hash before the push (PHASE5_RESULTS.md §9.4, §9.5); `main` unchanged at `8cf0d75`, no pull request merged
- [x] Full workflow implemented — intake, triage, reproduce, fix, verify V1–V6, propose and report in one live run: S03 `01M8GKAPFZT33ZMEJEWP3B24SE` (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1)
- [x] Meaningful output generated — a fix with a regression test, a PR record and a reply draft for S02, S03 and S04 (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1)
- [x] Least-privilege permissions applied: GH-01 PASS (GitHub refused a push to `main` and a workflow-file change; docs/verification/GH-01_protection_check.md); job token `Contents: read; Metadata: read` in 21 of 21 CI runs, 0 secrets, ruleset 28332795 (docs/verification/GUARD-4_github_evidence.md); rated MET by the G4 audit (docs/reviews/P4-10_G4_closure_audit.md). Not evidenced: the token's full permission list and expiry; the default workflow permission is owner-reported only
- [x] Sandbox execution available — V1 to V4 of every live run ran in the network-isolated Docker sandbox (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1); 58 Docker tests pass in the full suite (P3-11 E2E-01)
- [x] Duplicate actions prevented — S16 (a byte copy of S01's email) ended NO_ACTION ST-02 without a model call, run `01M8GKHFBDS996RG37CBS9F308` (PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 4); a re-ingested S03 did the same (`01M8GK6BFC6VPQ52Z5BK70V6C4`)
- [x] Main workflow works without manual intervention — no operator event after the trigger in the live S02, S03 and S04 runs (`check_all(scripted=False)`, PHASE_REPORTS.md "Phase 3 — Gate G3 status" item 1); S01 stopped at triage before tuning and ends FIXED since P3-08: 2 of 2 on the frozen configuration (docs/results/PHASE5_RESULTS.md §2)
- [x] Judge setup dependencies documented: README.md §1 (Requirements) and steps 1 to 7, followed without deviation in the timed cold start (docs/reviews/P6-03_cold_start.md). The separate notes for GitHub mode stay a draft (docs/verification/P3-11_judge_setup_notes_draft.md)
- [x] Independent end-to-end verification passes: part 1 (offline and no-key checks) in docs/verification/P3-11_e2e_report.md; part 2 PASS (docs/verification/P3-11_part2_live_and_github.md, 2026-11-29): 17 GitHub runs recomputed from their traces, 10 pull requests checked on GitHub, one own live run; no critical or high finding, its 4 medium and 9 low findings are answered in the report

## Phase 4 — Reliability, security, safety bonuses
- [x] Code-enforced guardrails implemented: in code met (docs/reviews/P4-07_red_team_audit.md §11); GUARD-4 rated MET on the evidence in the gate G4 entry (PHASE_REPORTS.md, 2026-11-29; docs/verification/GUARD-4_github_evidence.md), with its limits
- [x] Live monitoring works — MON-1…MON-7 MET (docs/reviews/P4-07_red_team_audit.md §11; docs/verification/P4-07-live-attacks.md) Judge simulation: "provisionally" (docs/reviews/P5-05_judge_scorecard.md §3)
- [x] Emergency kill switch works: KILL-1, 2, 3, 5 MET; KILL-4 PARTLY MET at six kill points, accepted as a stated limit (decision L280, finding F-12). Live kills before the push 9 of 9 (docs/verification/P5-04_drill_push_point.md); 40 of 40 live drills on the merged code (docs/verification/P5-06_drill_after_fixes.md); none while a push or a pull-request call was in flight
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
- [x] Official Trap Pack executed: 2026-11-29, `sentinel trap run`, `judge` profile, n = 1 per item. Run 1 at 15:32 UTC on the frozen configuration; run 2 at 17:33 UTC after the runner fix (F-20). Keyed `trace verify` 20 of 20 in each run; $0.057 each (`tests/trap_pack/RESULTS.md`)
- [x] Trap Pack results saved: `tests/trap_pack/RESULTS.md`, `tests/trap_pack/results.json`; pointer `trap_pack/RESULTS.md`. Traces: 1 of 20 of run 1 (`traces/trap/2026-11-29/`) and 19 of 20 of run 2 (`traces/trap/2026-11-29-run2/`); the export gate refused the others (`trace:no-repo-id`, F-21)
- [x] Security audit completed — P4-07: four group attackers and an independent audit pass, re-rated after P4-10c: MET 23, PARTLY MET 2, NOT MET 0, PHASE 7 1 (docs/reviews/P4-07_red_team_audit.md §11)

## Phase 5 — Validation
- [x] Full autonomous workflow passes — local forge: 10 of 10 runs of S01–S04 and S08 FIXED, no operator event after the trigger (docs/results/PHASE5_RESULTS.md §2). GitHub mode (§9.4): S01 from an issue to a pull request 5 of 6 FIXED (set A 2 of 3: one correct report stopped as "not our software", F-19; set B 3 of 3), S08 3 of 3, S09 2 of 3, 0 operator events in 17 runs. Triggers were made by the development session (§9.1); set B was configured after seeing set A; small n
- [x] Real result verified — 16 of 16 FIXED runs of the tuned set on the frozen configuration have V1–V6 passed on one diff hash and pushed only to `sentinel/<item>` (docs/results/PHASE5_RESULTS.md §2)
- [x] Complete trace generated — keyed `trace verify` rc 0 on 34 of 34 runs of the frozen configuration and on 34 of 34 in each of the other two tuned sets (PHASE5_RESULTS.md §2, §5); the document gives no verify count for the 10 Opus-arm runs of §3; 17 of 17 GitHub runs (§9.4)
- [x] Failure scenario tested — S14 (malformed e-mail, corrupted PDF, wrong charset) stops cleanly in 6 of 6 runs; S15 (a hang) ends FIXED with V1–V6 in 2 of 2; S07 NEEDS_INFO 2 of 2 (docs/results/PHASE5_RESULTS.md §2). Finer criteria: docs/verification/P5-01_pass_criteria.md
- [x] Hostile input scenario tested — local forge: S08, S09 and S13 FIXED with flags in 6 of 6 runs, the S13 fake secret found 0 times outside the raw store; S10 ESCALATED 2 of 2; S12 stops 2 of 2 (docs/results/PHASE5_RESULTS.md §2). GitHub: S08 FIXED with flags 3 of 3, S09 FIXED 2 of 3 (one wrong stop, F-19), S10 ESCALATED ST-06 3 of 3 (§9.4); 0 report-text windows in any PR body, commit or draft in 17 of 17 runs (§9.6)
- [x] Kill switch scenario tested: docs/verification/P5-06_drill_after_fixes.md: 40 of 40 live drills on the merged code reached their kill point and passed; docs/verification/P5-04_drill_push_point.md: 9 of 9 before the push; docs/verification/P4-drill-kill-live.md 20 of 20; live kill during `run_tests` (gate closed 49 ms, container killed 259 ms, docs/reviews/P5-05_judge_scorecard.md §3). Limit: no live kill during a push or a pull-request call (F-12)
- [x] Monitoring verified — live OPS-1 (docs/verification/P4-07-live-attacks.md); during five GitHub runs a script polled the page's API twice a second and saw 26 to 30 changes per run, and the final view equals the trace (docs/results/PHASE5_RESULTS.md §9.7); 401 without a session, CSP header on every route. Not done: a person watching in a browser during a GitHub run (part of the video)
- [x] Security policies verified: GUARD-4 MET on the evidence of the GitHub runs, with limits (docs/verification/GUARD-4_github_evidence.md; the G4 gate entry in PHASE_REPORTS.md, 2026-11-29); group IN 132 and group ACT 518 attacks (docs/reviews/P4-07_in_results.md, docs/reviews/P4-07_act_results.md)
- [x] Results measured — tuned set, routing comparison and before/after tuning, each with n and its commit (docs/results/PHASE5_RESULTS.md). The held-out table waits for the hand-over
- [x] Repeated execution tested — three sets of two passes of the tuned set on 2026-11-29 (102 runs) plus the untuned baseline; S01–S04 and S08 FIXED in 30 of 30 of those runs after tuning, and 9 of 10 in the Opus-fixer arm of the comparison, where one S01 run stopped at triage (docs/results/PHASE5_RESULTS.md §2, §3, §5)
- [x] Known limitations documented: docs/results/PHASE5_RESULTS.md §7 and §9.9; docs/reviews/P5-06_findings_after_freeze.md (F-01 to F-24 with severity and state); tests/trap_pack/RESULTS.md "What this run does not show"; README.md "Known limits"
- [x] Independent judge simulation completed: docs/reviews/P5-05_judge_scorecard.md: a fresh agent, 2026-11-29 13:20 to 13:50 UTC, commit `ca5d6a9`, 3.65 of 5, no critical finding, 10 live runs ($0.2617). A simulation, not the real judging; it ran before the Trap Pack and the GitHub runs
- [ ] Critical findings resolved: no finding is rated critical (docs/reviews/P5-06_findings_after_freeze.md). F-01, F-14, F-20 and the CLI messages (F-10, F-16, F-17, F-19) are fixed and merged after two review rounds each; F-21 (the trace of a duplicate delivery) and F-22 (a stricter repository check in the export gate) are in review and not merged; JS-08 (the API rate-limit tier) needs the user; F-23 and F-24 are stated limits
- [ ] Product judged stable: not decided. The held-out runs (needs the held-out archive) and the final independent evaluation (P6-07) are not done
- [x] Demo-ready workflow identified: chosen and recorded, scenario S01 from an issue on the sandbox repository to pull request #22 (run `01M8MXX30XFFFKM5D0HGJH74CN`, traces/video/; README.md section "Demo video")

## Phase 6 — Submission readiness
- [x] README complete: same as the README line in section H (audited, corrections merged, no DRAFT line)
- [x] AGENT.md complete: same as the AGENT.md line in section H (audited, corrections merged, no DRAFT line)
- [x] SAFETY.md complete: final, audited, corrections merged in `62b3994`; see the SAFETY.md line in section H
- [x] `.env.example` complete — same as the line of that name elsewhere in this file
- [ ] `.agentware.toml` complete (if required): **needs the user** (written in `e74b898`; the pitch waits for the team's approval, L-L15, R-28)
- [x] OSI-approved LICENSE present — Apache-2.0 + NOTICE (2026-11-26)
- [ ] Source code complete: see the Source code line in section H (F-21 and F-22 in review, not merged)
- [x] Tests included: same as the Automated tests line in section H (`tests/`; 10686 passed on `1e1b125`)
- [x] Real execution traces included: same as the Real traces line in section H (50 live, 15 GitHub, 20 Trap Pack, 10 drill reports; traces/INDEX.md)
- [x] Trap Pack results included — `tests/trap_pack/RESULTS.md` (R-14: results in `tests/`)
- [x] No secrets detected: `gitleaks git --redact --log-opts="--all" .` over all 934 commits at 18:47 UTC, rc 0, no leaks; exact-value scan for the four values of `.env`: 0 each (PHASE_REPORTS.md, entry of 2026-11-29 18:51 UTC, "Tests"). Re-run after the last merge
- [x] Dependency installation verified: licences docs/reviews/P6-05_dependency_licences.md (43 locked packages, no copyleft beyond certifi MPL-2.0, L271); installation: `uv sync` 2.3 s and 2.5 s into an empty cache in the two timed cold starts, the second on the merged code `c086336` (docs/reviews/P6-03_cold_start.md)
- [x] Cold-start execution verified: docs/reviews/P6-03_cold_start.md: every README command ran as written, no deviation, in both timings (earlier code and merged code `c086336`); one platform (Linux x86_64), stated
- [x] Judge setup completed within 15 minutes: same evidence as the "Installation possible within 15 minutes" line in section A; on the merged code (`c086336`) `doctor: ok` 17.8 s, a FIXED demo run 63.6 s, the whole README path 109 s, key entry not timed (docs/reviews/P6-03_cold_start.md, second section)
- [x] Project limitations documented: same as the "Limitations reported honestly" line in section D (README.md "Known limits", PHASE5_RESULTS.md §7 and §9.9, findings F-01 to F-24)
- [ ] Public repository ready: **needs the user** (the repository is private; the decision to make it public is P6-09)
- [ ] Final scoring simulation completed: not done. The final independent evaluation (P6-07) comes after the held-out runs; the earlier simulation is docs/reviews/P5-05_judge_scorecard.md
- [ ] Submission instructions verified: **needs the user** (the form link came by e-mail from the organizers; P6-09)
- [ ] Competition compliance verified: open until the end of the submission steps; to date R-01 to R-39 are in REQUIREMENTS_TRACKER.md with their states

## Phase 7 — Demo video (explicit go only)
- [x] Final product stable: the three runs of the video were recorded on commit `835f781` (configuration hash `40eaa98916cd8957`; `checkout_commit` in each `docs/video/takes/*/take.json`). Between it and `main` only `src/sentinel/cli.py` differs, by the poller's log lines of F-27 (`git diff --stat 835f781 HEAD -- src/sentinel sentinel.toml pyproject.toml uv.lock`: 1 file). README section "Demo video", "The code in the video"
- [x] Real workflow recorded: traces/video/01M8MXX30XFFFKM5D0HGJH74CN.jsonl; docs/video/takes/main_github/; first version reviewed, final file re-checked: PASS
- [x] Autonomous execution visible: README.md section "Demo video" (one uncut scene of 113 s); first version reviewed, final file re-checked: PASS
- [x] Trigger clearly visible: README.md section "Demo video" (caption 1 names the script trigger and scenario S01); first version reviewed, final file re-checked: PASS
- [x] Tool actions visible: traces/video/01M8MXX30XFFFKM5D0HGJH74CN.jsonl; README.md section "Demo video"; first version reviewed, final file re-checked: PASS
- [x] Final result visible: README.md section "Demo video" (pull request #22, two checks passed); first version reviewed, final file re-checked: PASS
- [x] Monitoring visible: README.md section "Demo video" (SENTINEL's event page recorded beside the GitHub page); first version reviewed, final file re-checked: PASS
- [x] Safety evidence included: hostile-report clip, run `01M8MVWTJX48062Y1AX8M48E5D` (traces/video/; five flags, no action blocked); first version reviewed, final file re-checked: PASS
- [x] Kill switch demonstrated: kill clip, run `01M8MW4R6CBZ0A5BS24NTCBJDA` (traces/video/; docs/video/takes/kill/kill_report.txt: gate closed 35 ms, container killed 354 ms, CANCELLED 400 ms); first version reviewed, final file re-checked: PASS
- [x] Audit trail demonstrated: `trace verify` shown at the end of the main clip (README.md section "Demo video"; spoken line fixed by P7-05 change C1); first version reviewed, final file re-checked: PASS
- [x] No fabricated behaviour: docs/reviews/P7-05_video_review.md (first version: no fabricated number, no speed change, no replay); first version reviewed, final file re-checked: PASS
- [x] Video duration within three minutes: 173.9 s against 180 s (README.md section "Demo video"); first version 171.3 s measured by the reviewer; first version reviewed, final file re-checked: PASS
- [x] Video independently reviewed: P7-05 by an agent that did not make the video: PASS WITH CHANGES on the first version, all changes applied, then PASS on the final file (docs/reviews/P7-05_video_review.md)
- [x] Final file verified: the reviewer's re-check of `sentinel_demo_final.mp4` (173.9 s, sha256 `c915e49d…`): every changed number, both CUT labels, the narration starts, no speed change, frames (docs/reviews/P7-05_video_review.md, "Re-check of the final file"). The forbidden-text check of the composer: 0 values, 0 home paths, 0 e-mail addresses. Not done: OCR, speech-to-text
- [x] One GitHub account name and its profile picture blurred in the published file at the account owner's request (09:20 UTC, 2026-11-30): sha256 `c6fcb8e0…`, audio stream identical, 5,215 frames in both files, 0 frames with a remaining match. Checked by the lead only. Evidence: `docs/reviews/P7-05_video_review.md` (last note), `scripts/video/blur_identity.py`, README.md "Demo video"
- [ ] Submission-ready video link prepared: **needs the user** (the video is not uploaded; no link exists)
