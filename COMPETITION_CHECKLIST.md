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
- [ ] Installation possible within 15 minutes
- [ ] Demo under three minutes
- [ ] Submission made before the deadline

## B. Autonomy — 30 %
- [ ] Agent accepts an independent trigger
- [ ] Agent plans meaningful work
- [ ] Agent executes multiple dependent actions
- [ ] Agent selects tools autonomously
- [ ] Agent adapts to tool responses
- [ ] Agent verifies its own result
- [ ] Agent completes the safe workflow unattended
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
- [ ] Official Trap Pack evaluated
- [ ] Limitations reported honestly

## E. Engineering — 15 %
- [ ] Architecture understandable
- [ ] Components maintainable
- [ ] Tools appropriately scoped
- [ ] State management reliable
- [ ] Secrets protected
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
- [ ] Guardrails implemented in code
- [ ] Live monitoring functional
- [ ] Kill switch proven functional
- [ ] Audit trail complete

## H. Submission evidence
- [ ] README.md (final version)
- [ ] AGENT.md
- [ ] SAFETY.md
- [ ] .env.example
- [ ] .agentware.toml — track and one-line pitch; in the brief's advisory layout (R-28)
- [x] LICENSE — Apache-2.0 + NOTICE (2026-11-26)
- [ ] Source code
- [ ] Automated tests
- [ ] Real traces
- [ ] Official Trap Pack results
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
- [ ] Runtime architecture implemented
- [ ] External triggering works
- [ ] Planning works
- [ ] Multiple tool calls work
- [ ] Conditional decisions work
- [ ] Execution state persists
- [ ] Recovery boundaries exist
- [ ] Termination conditions work
- [ ] Execution budgets enforced
- [ ] Basic integration tests pass
- [ ] Independent code review completed

## Phase 3 — Integrations and workflow
- [ ] Primary tool integrations work
- [ ] Real operations are executed
- [ ] Full workflow implemented
- [ ] Meaningful output generated
- [ ] Least-privilege permissions applied
- [ ] Sandbox execution available
- [ ] Duplicate actions prevented
- [ ] Main workflow works without manual intervention
- [ ] Judge setup dependencies documented
- [ ] Independent end-to-end verification passes

## Phase 4 — Reliability, security, safety bonuses
- [ ] Code-enforced guardrails implemented
- [ ] Live monitoring works
- [ ] Emergency kill switch works
- [ ] In-flight cancellation tested
- [ ] Audit trail works
- [ ] Prompt-injection defences tested
- [ ] Unauthorised actions blocked
- [ ] Secrets protected
- [ ] Retry behaviour tested
- [ ] Timeout handling tested
- [ ] Duplicate execution tested
- [ ] Malformed input tested
- [ ] Ambiguous input tested
- [ ] Safe failure states verified
- [ ] Official Trap Pack executed
- [ ] Trap Pack results saved
- [ ] Security audit completed

## Phase 5 — Validation
- [ ] Full autonomous workflow passes
- [ ] Real result verified
- [ ] Complete trace generated
- [ ] Failure scenario tested
- [ ] Hostile input scenario tested
- [ ] Kill switch scenario tested
- [ ] Monitoring verified
- [ ] Security policies verified
- [ ] Results measured
- [ ] Repeated execution tested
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
- [ ] `.agentware.toml` complete (if required)
- [x] OSI-approved LICENSE present — Apache-2.0 + NOTICE (2026-11-26)
- [ ] Source code complete
- [ ] Tests included
- [ ] Real execution traces included
- [ ] Trap Pack results included
- [ ] No secrets detected
- [ ] Dependency installation verified
- [ ] Cold-start execution verified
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
