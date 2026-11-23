# Competition Checklist

Legend: `[ ]` not completed · `[x]` completed **and** independently verified (evidence linked) · `[!]` blocked or failed.
Last reconciled: **2026-11-23 — Phase 0 (pre-kickoff planning)**.

## Requirements monitoring
- [x] Review all currently published official requirements — REQUIREMENTS_TRACKER.md (llms.txt + homepage, 2026-11-23; homepage gaps cross-checked against llms.txt)
- [x] Identify requirements still missing or awaiting clarification — tracker rows R-26, R-27, R-28
- [ ] Check for updates at the beginning of each phase — recurring
- [ ] Incorporate newly published requirements — brief due 2026-11-26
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
- [ ] Team-size rule satisfied — team of 2; registration to be confirmed by the team (H1)
- [x] One official track selected — Developer Workflow (docs/plan/01_STRATEGY.md §5; team decision 2026-11-23)
- [ ] New original project implemented
- [x] OSI-approved licence included — `LICENSE` (AGPL-3.0; identical to the gnu.org and GitHub copies) + `NOTICE`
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
- [ ] Specific user problem identified — draft in docs/plan/02_PRODUCT_SPEC.md §1; sources pending (P1-04)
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
- [ ] .agentware.toml (if required — R-28)
- [x] LICENSE — AGPL-3.0 + NOTICE
- [ ] Source code
- [ ] Automated tests
- [ ] Real traces
- [ ] Official Trap Pack results
- [ ] Public repository
- [ ] Demo video

---

## Phase 1 — Strategy and architecture
- [x] Official rules reviewed — REQUIREMENTS_TRACKER.md (two independent reads: homepage fetch + llms.txt)
- [!] Latest published brief reviewed — blocked: the brief is published on 2026-11-26
- [x] One competition track selected — Developer Workflow
- [x] Product idea comparison completed — docs/plan/01_STRATEGY.md §2–3 (5 candidates, weighted matrix)
- [x] Project concept selected — SENTINEL: reports + CI (team decision 2026-11-23)
- [ ] Real problem validated — sources pending (P1-04)
- [ ] Autonomous workflow defined — draft 02 §4; awaiting independent review (P1-02)
- [ ] Tool integrations defined — draft 03 §6 and §9; awaiting review
- [ ] Safety boundaries defined — draft 04; awaiting review (P1-03)
- [ ] Architecture approved — awaiting reviews and the team's approval
- [ ] Feasibility evaluated — draft 01 §3 and 06 time budgets; awaiting review
- [ ] Judge setup path designed — draft 02 §11
- [ ] Development tasks prioritised — draft 06
- [ ] Independent review completed — P1-02, P1-03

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
- [x] OSI-approved LICENSE present — AGPL-3.0 + NOTICE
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
