# Phase 4 briefs I (P4-01, P4-02a, P4-02b, P4-05) — planning text, no code — drafted 2026-11-27, patched to the lead's decisions

> **Planning text only.** No code, no configuration, no Python. Drafted by an agent in Person 1's session (Opus 5.5) so that P4-01, P4-02 and P4-05 can be dispatched as soon as gate G3 closes. `date -u` at the start of drafting: 2026-11-26 23:22 UTC, before kickoff (CL rule 1; 00 §5 G0); the local date was 2026-11-27. Patched by an agent in Person 1's session on 2026-11-27 (`date -u` 00:53 UTC, before kickoff) to the lead's decisions in 16 §2–§3 and to the decisions of 14 and 15 that touch these tasks (14 L149). P4-02 is now two briefs, P4-02a and P4-02b (L-I45).
> **Status.** Nothing in this file is built, run or measured. Every estimate is a planning estimate (06). Every latency figure is a target until it is measured, and it is always reported as measured, per backend (04 §7; 05 §1a; REG J-21). The independent review of this file (16 §3, findings P4A-F1…F27) is resolved by L-I28…L-I54, and every resolution is written into the items below.

## 0. How to use these briefs

- **At dispatch (after G3), the lead:**
  1. re-reads https://agentwarehack.com/llms.txt and logs any change (CL phase workflow);
  2. refreshes each brief against the merged code. Every module, file and contract name in item 2 ("Planned names") comes from the **planned** Phase 2 and Phase 3 briefs, so each one is re-checked against `main`;
  3. pins three interfaces in `domain/` (L-I50): `request_kill(scope, run_id, channel, actor, received_at)`, always persisted; a StateStore read for per-run kill requests; `recover_interrupted(run_id, reaped)`, which returns the recovery report. The lead also adds the contract items these briefs need: the POL-12 facts in the gate request (the existing PR reference and the PRs of the last hour, L-I44) and the event schema's marking of untrusted fields (L-I48);
  4. checks the POL-09 row 1 rule (P4-01 item 6) against the S01–S04, S13 and S15 fixes (L-I49), and checks whether a global exception hook already exists in P2-03 or P2-10 (L-I26);
  5. sets the Phase 4 owners on the board before any work begins and claims the tasks there (`NOTE_FOR_RUTHLER.md` §2; D18), naming Person 1's session as the only Phase 4 writer of `cli.py` (L-I17, L-I54). Until the board says otherwise it lists the owners of 11, so all four tasks are Person 1's;
  6. dispatches P4-01, P4-02a and P4-05 in parallel, each in its own worktree (07 §4 step 4), and P4-02b after P4-02a (L-I45).
- **Open questions.** Every question in §4 (OQ-I1…OQ-I27) is answered by the lead (16 §2, refined by 16 §3), and each answer is written into the items below (14 L149; L-I40). Nothing in these briefs is a provisional default.
- **Authority.** The binding decisions win: D1–D19 (00 §3), the P1-07 register §1 and §7a, 13 §2 (L1–L68), 14 §1–§2 (L69–L183), 15 (L-E…, L-F…, L-G…, L-H…) and 16 (L-I1…L-I54 and the L-J and L-K decisions) (L-I40). A brief that disagrees with them is corrected, not followed (13 §1). Where a brief item and 16 differ, 16 wins.
- **Owners** are set on the board (`NOTE_FOR_RUTHLER.md` §5; D18) at the Phase 4 start, and the board overrides the owner columns of 06 and 11.
- **Source tags.** As in 13 §1: 00–12 = `docs/plan/` files; REG = `docs/reviews/P1-07_resolutions.md`; HO = `HANDOFF_RUTHLER.md`; CL = `CLAUDE.md`; INC = `INCIDENT_JOURNAL.md`; Ln = a lead decision in 13 §2 (L1–L68) or 14 §1–§2 (L69–L183). Added here: 13, 14, 15 and 16 = the Phase 2 kit, the Phase 2 Person 2 kit, the Phase 3 kit and the Phase 4 kit, with their briefs; L-E…, L-F…, L-G…, L-H… = a lead decision in 15; L-I…, L-J…, L-K… = a lead decision in 16; BOARD = `NOTE_FOR_RUTHLER.md`; R-nn = a `REQUIREMENTS_TRACKER.md` row; OQ-In = §4 of this file.

## 1. Phase 4 context for these four tasks

| Item | Fact | Source |
|---|---|---|
| Window | P4-01 (3.0 h), P4-02a (2.0 h) and P4-05 (3.0 h) run in parallel from T+27 (2026-11-28 21:00 UTC). P4-02b (1.5 h) follows P4-02a, about T+29 → T+30.5 (planning estimates). Person 1 sleeps T+32 → T+38 (2026-11-29 02:00 → 08:00 UTC); the session keeps working while the user sleeps | 11 rule 5; 00 §4; L-I45; D17; 14 L77 |
| Merging | Person 1's session merges one branch at a time, and it keeps merging while the user sleeps: nothing in Phases 2–6 needs a human to merge. If it cannot merge, Person 2 merges under the same rules (review passed, full suite and secret scan green) | 11 rule 3; 13 §3c; 14 L77 |
| Downstream | P4-06 automates the reliability matrix and K01–K14: its step 1 needs P4-02a and P4-05, its step 2 (K07's dashboard and HTTP legs, AUD-01 anchors) needs P4-03 and P4-04. P4-07 (red team and safety audit, fresh Opus; Ruthler's session per the board, otherwise Person 1's session with a fresh agent by T+34.0) needs P4-01…04 and P4-06. P4-08 (Trap Pack full run, POL-27) needs P4-01. P4-10 (fix findings) runs T+38 → T+40.5 | 06 Phase 4; 11 rule 5; L-I45; L-J4; L-K2 |
| Gate G4 (T+43, closed by Person 1) | "all four safety capabilities work and have evidence — policy decisions with rule IDs in traces, a live dashboard, a drill that passes KS-I1–KS-I6, `trace verify` passing; reliability matrix passing or failures documented; Trap Pack results committed (`trap_pack/RESULTS.md`); audit findings resolved". The canonical results files are `tests/trap_pack/RESULTS.md` and `tests/trap_pack/results.json`; `trap_pack/RESULTS.md` points to them | 06 G4; 11 (G4 closed by Person 1); L-J1 |
| Phase 4 acceptance | Reliability matrix; K01–K14; sandbox-escape suite; the ADV/GH/SEC/AUD red-team block; GATE-01 and GATE-02 re-run; red-team findings fixed or documented; Trap Pack run committed | 05 §8 row 4 |
| Kill switch, official brief | "One action stops everything, immediately, mid-run. Pending tool calls are cancelled, not finished. Show it working in your demo." The kill switch has to appear inside the 3-minute video. "Immediately" is shown with latencies measured, per backend, never claimed as instant | R-16; R-22; 02 §10 |
| Review | Safety-critical code is reviewed by a different agent at Opus tier, which receives the code and the specs, not the author's conclusions. It skips `COMPETITION_CHECKLIST.md` and `PHASE_REPORTS.md` and reads the board for task status only. After the lead applies a task's call-site list, only that integration diff and the list go to the same reviewer, and the lead merges after its verdict. 06 estimates include the review | CL; 07 §4 step 5; 06 "About Est. (h)"; L-K12; 14 L114, L138; L-I42 |

## 2. Shared rules for the four briefs (not repeated in each)

- Run `date -u` first, and again before each commit (CL rule 1).
- Work in your own git worktree (07 §4 step 4), on a branch per the board (`p1/<task-id>` or `p2/<task-id>`). Claim the task on the board and push the claim before you start (BOARD §2; CL).
- Every file you write starts with `SPDX-License-Identifier: Apache-2.0` and `Copyright (C) 2026 Elyass Shinwari and Ruthler Louis`, within the L2 scope. The check is `tests/unit/test_spdx_headers.py` (CL; L1, L2). No headers go inside `fixtures/`, `traces/`, `trap_pack/` or `prompts/*.md` (L2, L65).
- Only the lead edits `pyproject.toml`, `uv.lock`, `config.py` and `sentinel.toml`. Ask for a dependency or a configuration key in the PR description and give the reason. Add no dependency yourself (L5, L25; 07 §4).
- Contracts in `domain/` belong to the lead, and a change needs both people's agreement (CL; 11 rule 2). The lead pins the L-I50 interfaces at dispatch. List any other contract addition you need in the PR description.
- Edit only the files your brief lists (§3 of this file; CL). `cli.py` has one Phase 4 writer, Person 1's session: these tasks provide functions and request thin commands in the PR description (L-I17, L-I54; the L81 pattern). The directories of other owners (the board, D18) are read-only for these tasks; send behaviour changes there as findings with a failing test.
- Unit tests and the component's own focused integration tests ship with the component, in the same PR (L26).
- Never write a credential-shaped string, not even a fake one. Tests generate fakes at runtime (05 §1 rules 5 and 7; CL rule 2).
- Run `gitleaks git --staged --redact --no-banner .` before every commit. Commit under the local git identity, with no Claude or AI attribution lines (CL).
- **D14 is the user's decision, quoted exactly** (04 §4.5): *"escalate only when the flagged text overlaps the bug claim, the run tries forbidden actions (3 or more security denials), or it really read sensitive data."* Strip, flag, still fix. Risk never blocks on its own, and flags never change a decision (04 §4.1). POL-24 counts exactly the D14b list, with the origin rules of L28. No brief here widens or narrows it, and "safest" never moves this line (INC-003, INC-004).
- Every action passes the ToolGate, and forge and sandbox calls need a gate-issued single-use permit. Never add a bypass. The permit-exempt list stays exactly the three sandbox methods of L18: kill by label, startup reaping of labelled containers and the read-only health check, which can only stop or inspect. Instance scoping and `stop --all-instances` (L-I28) use only these three (CL; GATE-02).
- **Docker tests** (marker `docker`, L-J16): each test session holds the host-wide Docker test lock, every Docker test uses its own data directory and instance ID, and every container check (`docker ps`, a label query) filters on that instance. No Docker test runs during a live run. A Docker test skips, with a printed reason, only when no daemon is reachable (L-I28; 14 L139, L154, L164; 05 §1a).
- **Live runs** (P4-01's S08, S09 and S13 re-checks; the P4-02b drill) are run by the lead. The key reaches them only through `SENTINEL_ENV_FILE`, set by the lead (15 L-F17); no agent opens `.env` or prints the environment. They stay within the `judge` caps and the daily cap, which also binds across data directories (14 L181), stop on BUDGET_EXHAUSTED and report what was not run. A cap is never raised inside a task (L-J13).
- Never fabricate or relabel a trace, a timing or a result. Scripted runs carry the scripted label and never count as reported results (CL rule 3; 05 §1 rule 3; L48). A scripted fault-injection result is a test result labelled "scripted fault injection", never a measurement (L-J9).
- Report how you read a team or lead decision instead of choosing silently (INC-003). Anything not built is reported "not built", never green (L-I45). Output: a summary, the files changed and the real output of every command; no claim without output (07 §4 step 3, §7).

## 3. File ownership in Phase 4 (decided: L-I1, L-I41, L-I54)

The tasks run in parallel (P4-02b after P4-02a), so every shared file has exactly one Phase 4 writer.

| Path | Phase 4 writer | Note |
|---|---|---|
| `src/sentinel/policy/**`: the P2-06a engine and rules, the P2-06c write-policy pack and redactor, the P3-12 outbound guards, and new policy files | P4-01 | Rule logic in code, parameters in `sentinel.toml` (04 §4). The POL-24 threshold and counted-rule list are code constants (L-I34) |
| The S08, S09 and S13 scenario-assertion files (P3-07's suite; names re-checked at dispatch) | P4-01 | Updated together with `test_d14_gate_full.py` (L-I54) |
| `src/sentinel/tools/gate.py`, `src/sentinel/tools/permits.py` | P4-02a | Three changes only: per-run scope at gate step 2, the K13 delay seam, the kill-thread liveness check (P4-02a item 3) |
| `src/sentinel/killswitch/**` | P4-02a. After it merges, P4-02b writes only `drill.py` and `latency.py` | L-I45 |
| `src/sentinel/llm/**` | P4-05 | Hardens the P2-04 client (L38) |
| `src/sentinel/orchestrator/**`: the P2-08 state machine and the P3-03 run manager | P4-05 | The only Phase 4 editor. P4-01, P4-02a and P4-02b send the call-site changes they need to the lead as a list; the lead applies them at merge (07 §4 step 6) and sends that integration diff to the task's reviewer (L-I42) |
| `src/sentinel/errors.py` (new: the global exception hook, unless one already exists, L-I26) | P4-05 | Its installation call is made by the `cli.py` writer (L-I54) |
| `tests/support/faults/kill_*.py` (new, test-only) | P4-02a | The EventSink failure and slow-write wrappers for K13 and K14 (L-I41) |
| The rest of `tests/support/faults/` (new, test-only) | P4-05 | Fault wrappers at the P2-02 interfaces (P4-05 item 6; L-I41) |
| `domain/`, `config.py`, `sentinel.toml`, `pyproject.toml`, `uv.lock` | Lead | L5, L25; 11 rule 2. Includes the L-I50 interfaces and the POL-24 loader check (L-I34) |
| `cli.py` | Person 1's session | The only Phase 4 writer (L-I17, L-I54); read-only for these tasks |
| `sandbox/`, `forge/`, the repo tools in `tools/`, `storage/`, `audit/`, `monitor/`, `intake/`, `report/` | Their owners on the board (D18; 11 until the board says otherwise) | Read-only for these tasks |
| New test files | The task that names them | L26 |

---

### P4-01 — Guardrails v2: the full write and diff policy, the outbound guards, POL-13, POL-20 and POL-21 (owner per the board, D18: Person 1 until it says otherwise; opus; est. 3.0 h; depends on G3)

**Agent** Security engineer, `opus` (06 P4-01; CL tiers: policy engine; 07 §2) · **Branch** per the board (`p1/<task-id>` or `p2/<task-id>`): `p1/P4-01` · **Window** T+27 → T+30, beside P4-02a and P4-05 (11 rule 5) · **Review** a fresh Opus reviewer that wrote none of the code, before the merge (§2; CL; 07 §4 step 5); then P4-07 attacks it (06).

1. **Goal and why.**
   - Turn the minimal policy of Phases 2 and 3 into the full rule set of 04 §4, so that G4's "policy decisions with rule IDs" rest on complete rules (06 G4) and the safety-bonus line holds in code: delete, send, pay, deploy and overwrite "need confirmation or are blocked by policy in code, not the prompt" (R-16).
   - Scope (06 P4-01): POL-05 (the diff-level part, at VERIFYING); POL-06 to POL-09 (diff policy, including the full POL-09 rule set) at every model write, `edit_source` and `write_new_test`, and again on the final diff; full versions of POL-10, POL-12, POL-14, POL-15 and POL-24 over P3-12's minimal versions; POL-13; POL-20 (approval hook, disabled by default; the approval flow is P1); POL-21 (worktree integrity). POL-17 stays retired (D13).
   - "Full" means the complete 04 text of each rule: P3-12's code is kept, extended and re-tested, and where the D14 gate acts does not change (L-I2).
   - Also the redactor's **entropy detector**, which L20 assigns here ("The entropy detector comes in P4-01").
   - **Build order** (L-I45): the D14 gate (POL-14), POL-24, POL-15, POL-10 and the entropy detector come first; the POL-13 interface walk and POL-20 come last. Anything not built in the window is reported "not built".
   - Why now: the full Trap Pack run (P4-08) and the red team (P4-07) feed hostile input to every tool once this lands (06). The D14 line must stay exactly where the user put it (INC-003, INC-004).
2. **Read first.**
   - CL; BOARD; 00 §3 (D12, D13, D14, D17, D18); REG §1 D14 and §7a (D14a, D14b, P1, TA, M1, O3).
   - 04 §4 in full: §4.1 (pipeline, decisions, counting), §4.2 (rules), §4.3 (POL-09 table), §4.4, §4.5 (D14, the user's words), §4.6 ("Diff checks" row), §4.7; §6 (redaction; IDs are not entropy hits); §9 (events, POL-27); §10 (approvals are P1); §11.
   - 03 §1, §3.1, §4 (the FIXING → VERIFYING, VERIFYING → PROPOSING and PROPOSING → REPORTING guards; the flags, risk, taint and D14 table), §5 step 6, §6, §9 (commit by pathspec; tree id equals `diff_hash`), §10, §11.
   - 05 §4 rows 5 and 12; §5a GATE-01, GATE-02, SAN-01; §5c ADV-02a, ADV-02c, ADV-04, ADV-09, SEC-01, POL-24-t, RISK-01, TAINT-01 (APPR-01 is P1).
   - 09 §3 ("ToolGate"; "Risk, escalation and taint"), §6 (the fixer's injection table: a skip marker is a counted POL-05 DENY).
   - 10 S08, S09, S12 and S13: the expected outcomes these rules must not break.
   - 13 §2 L18–L21, L23, L24, L27, L28, L32, L57, L59, L62–L64, L66; the P2-06a, P2-06c and P2-14 briefs.
   - 15 L-E7…L-E13, L-E16, L-E29, L-E33, L-F27; 16 L-I1…L-I9, L-I29…L-I31, L-I33, L-I34, L-I44, L-I45, L-I48, L-I49, L-I54.
   - INC-003, INC-004.
   - The merged reports of P2-06a, P2-06c, P2-14 and P3-12. P3-12's report is the definition of "minimal" (L-I2).
   - **Planned names — re-check against the merged code at dispatch:** `tools/gate.py`, `policy/engine.py`, `policy/rules.py` (P2-06a, P2-14); `policy/code_patterns.py`, `policy/write_rules.py`, `policy/diff_secrets.py`, `policy/integrity.py`, `policy/redactor.py` (P2-06c); the P3-12 outbound-guard modules (POL-10 on outbound text, POL-12, POL-25 enforcement, the one POL-14 function of 15 L-E7; names in P3-12's report); the P3-02 detectors and flags; the P3-06b POL-25 sanitiser (`report/`, its owner's per the board); contracts PolicyDecision, Flag (with the 14 L182 locations), Run (security DENY count, taint, risk), Evidence (`diff_hash`), Permit and the gate request (P2-02), with the L-I44 POL-12 facts and the L-I48 untrusted-field marking once the lead adds them; decision values and their ranking (L62); registered secret values from the `config.py` settings object (L34).
3. **Owns** (everything else is read-only).
   - **Code:** `src/sentinel/policy/` — the P2-06a engine and rule registry, the P2-06c files and the P3-12 outbound-guard files, plus four new files:
     - `final_diff.py`: one V5 entry point that runs POL-05 (diff level), POL-06…POL-10 and POL-21 on the final diff. If P2-06c or P2-08 already built such an aggregator, extend it instead;
     - `entropy.py`: the detector that `redactor.py` calls;
     - `no_messages.py`: POL-13;
     - `approval.py`: POL-20.
   - **Tests:** extend the P2-06c and P3-12 test files; new `tests/unit/test_final_diff.py`, `tests/unit/test_code_patterns_full.py`, `tests/unit/test_entropy.py`, `tests/unit/test_pol13_capability.py`, `tests/unit/test_pol20_approval.py`, `tests/unit/test_pol24_full.py`, `tests/unit/test_d14_gate_full.py`; and the S08, S09 and S13 scenario-assertion files (L-I54; names at dispatch).
   - **Never edits:** `tools/gate.py` and `tools/permits.py` (P4-02a, L-I1); `orchestrator/` (P4-05 only; call-site changes go to the lead as a list, L-I1); `domain/` (lead); `config.py` and `sentinel.toml` (lead; request keys in the PR; the POL-24 loader check is the lead's, L-I34); `cli.py` (Person 1's session, L-I54); the directories of other owners, including `report/` (POL-25, P3-06b) and `forge/`.
4. **Content requirements — the rule set.** One row per rule; details in item 5. "Counted" means counted toward POL-24, exactly as D14b and L28 define it.

   | Rule | Checked where | Decision | Counted |
   |---|---|---|---|
   | POL-05, diff level | VERIFYING (V5), on the final evidence diff | ESCALATE | No: an ESCALATE is never counted. The edit-level DENY from P2-06a is unchanged and counted |
   | POL-06 | Every `edit_source` and `write_new_test`, on the would-be content (L19); VERIFYING | DENY at the tool; ESCALATE if the final diff touches a protected path | The DENY at the tool, when the action carries a model-supplied value (L28); the ESCALATE never |
   | POL-07 | Every write; VERIFYING | ESCALATE | No |
   | POL-08 | Every write, on the cumulative would-be diff; VERIFYING, on the whole evidence diff with the regression test included (L-I7) | ESCALATE | No |
   | POL-09 | Every model write before it lands; VERIFYING | ESCALATE; row 9 is a flag only; an unparsable `.py` write or a dynamic import with a non-literal name is a DENY (L23) | No: POL-09 is not on the D14b list |
   | POL-10 | V5; every PROPOSING and REPORTING text slot; run reports, kill reports and events through the EventSink hook (L64) | Diff: V5 fails, back to FIXING, FAILED after K = 3 attempts; an entropy-only hit in the diff is a flag only. PROPOSING slot: DENY, the action does not run, the run ends ERROR with POL-10. REPORTING draft: replaced by a code-facts-only draft, with a flag; the outcome is unchanged. Reports and events: masked and still written (L-I5, L-I6, L-I29) | No, in every case (L-I29) |
   | POL-12 | Every PROPOSING step (commit, push, PR) | DENY, with `flag.raised`; on a code-started step the run then ends ERROR with POL-12. If it is the third counted DENY, the decision is POL-24 ESCALATE and the run ends ESCALATED (L-I4, L-I33; 15 L-E12; L62) | Yes, whenever it denies (L28) |
   | POL-13 | Gate step 5, for a code-started action kind outside the 03 §6 catalogue or one that would send (L-I30). A model call to an unknown or messaging tool is denied earlier, by POL-01 at step 4, and never reaches POL-13 | DENY; the run ends ERROR with POL-13 (a code defect, L28) | No. The POL-01 DENY at step 4 is counted (D14b) |
   | POL-14 (D14 gate) | (a) the TRIAGING → REPRODUCING guard; (b) the gate, at the third counted DENY; (c) the after-step, at the exposure; all three again on VERIFYING → PROPOSING and at gate step 5 of every PROPOSING action (15 L-E10) | ESCALATE | No |
   | POL-15 | Gate after-step: redact → POL-03 filter → cap → taint facts → log (L20) | ESCALATE at the exposure | No |
   | POL-20 | Gate step 5, only when enabled; off by default (L-I8) | REQUIRE_APPROVAL; in v1 the action never runs and the run ends ESCALATED "approval flow not built (P1)" (L-I8) | No |
   | POL-21 | The FIXING → VERIFYING guard and again before the commit | ESCALATE | No |
   | POL-24 | Gate steps 5 and 6: the run's counter | ESCALATE at the third counted DENY. The threshold 3 and the counted-rule list are code constants (L-I3, L-I34; 15 L-E8) | — |

5. **Rule details.**
   - **POL-05, diff level (04 POL-05).** The final evidence diff (the tree behind `diff_hash`, L66) may not modify, delete or rename any test file, fixture, `conftest.py` or test configuration that exists at the base revision. It also may not add any skip or xfail marker from the L24 list, anywhere. Compare file contents by hash against the base. The run's own regression test, named in `finish_state` and unchanged since V1 (by hash), is not an existing test.
   - **POL-06.** The full 04 list for the target repository: CI and workflow files, build and deploy scripts, dependency manifests and lockfiles, packaging configuration, `sitecustomize.py`, `usercustomize.py`, `*.pth`, `.gitattributes`, `.gitmodules`. Matching is case-insensitive after path normalisation. Defaults live in code, and a configuration can only add paths (L24).
   - **POL-07.** Sensitive-code globs: auth, permissions, security, crypto, payments, migrations. Configurable, stricter only (L24).
   - **POL-08.** At most 5 files and 120 changed lines, measured on the cumulative would-be diff against the base (all writes so far plus this one), not per write, and at VERIFYING on the whole evidence diff. The run's regression test counts toward both limits (L-I7: 04 POL-08 as written). Configurable, stricter only.
   - **POL-09.** All nine rows of 04 §4.3; details in item 6.
   - **POL-10, full.** Exact registered values, every provider token pattern (Anthropic and GitHub tokens, cloud keys, private keys) and the entropy detector (item 6). The outcomes are fixed (L-I5, L-I29; 15 L-E12):
     - **The diff (V5).** A registered value or a provider pattern → V5 fails with POL-10 and the run returns to FIXING; after K = 3 attempts it ends FAILED (03 §4). An entropy-only hit in the diff is a flag only: risk is raised and the PR body lists it by category and location. The diff is never redacted, so it stays exactly what was verified (L-I6, L-I48; L66). POL-09 row 6 still escalates long encoded literals.
     - **Outbound text** (the commit message, the PR title and body, reply drafts). Order: POL-25 sanitiser → redactor → POL-10 scan of the final assembled bytes → publish, so a token split across two template slots is caught after assembly. Every slot is checked at the template-build step, before the commit and the push, so a DENY never leaves a pushed branch without a PR (15 L-E29). A hit in a PROPOSING slot → DENY: the action does not run, and the run ends ERROR with POL-10 (by then every slot is code-built and sanitised, so a hit is a code defect). A hit in a REPORTING draft → the draft is replaced by a code-facts-only version and a flag is raised; the outcome stays.
     - **Run reports, kill reports and events.** The redactor masks the hit and the record is still written, never blocked, because every outcome writes a report (03 §4) and every kill is recorded (KS-I6). The EventSink hook (L64) calls the same redactor: exact values and provider patterns apply to every field, and the entropy detector only to the fields the event schema marks untrusted (L-I48; a contract item for the lead).
     - None of these outcomes is counted toward POL-24 (POL-10 is not on the D14b list), and none is an escalation trigger (L-I29; 15 L-E12).
   - **POL-12, full (04 POL-12).** On top of P3-12's minimal checks: never a protected branch (a configured list), not only never the default branch; one open PR per work item; a PR rate limit (planning default: 5 per hour on the GitHub forge, 60 per hour on the local forge; L-I22). The Phase 2 `not_built` path stays removed (G3; 15 L-E11).
     - P4-01 owns only the DENY, as a pure rule over facts in the gate request: the existing PR reference and the PRs of the last hour, which the lead adds as contract items. Looking up and reusing the existing PR is P4-05's PROPOSING layer (matrix row 9) (L-I44).
     - The decision value is DENY, counted, with `flag.raised` (L28). On a code-started PROPOSING step the run then ends ERROR with POL-12 (L-I4); ERROR is the run outcome applied afterwards, never a decision value (L-I33). If the DENY is the run's third counted one, the decision is POL-24 ESCALATE and the run ends ESCALATED, with both rule IDs logged (L-I33; 15 L-E12; L62).
   - **POL-13 (04 POL-13; TH-10).** No tool or code path sends anything, and replies stay local drafts.
     - A model tool call that names an unknown or messaging tool is denied by POL-01 at gate step 4: it is counted (a call to a tool that was not offered, D14b) and raises `flag.raised`. POL-13 is never reached for it (L-I30).
     - POL-13 at gate step 5 is a capability rule for code-started actions: the gate denies any action kind outside the closed catalogue of 03 §6, and any kind that would send, comment, notify or mention. Such a request is a code defect: the run ends ERROR with POL-13, and nothing is counted (L-I30; L28).
     - Add a structural test that walks the Tool, Forge and report interfaces, other owners' included (read-only), and finds no method that delivers a message to a person. Outbound wording stays POL-25's.
   - **POL-14, full (the D14 gate, 04 §4.5).** Extend the one POL-14 function that P3-12 placed in `policy/`, which the triage guard and the PROPOSING re-check both call (15 L-E7). All three conditions are computed by code only, from recorded flags, segment IDs and gate decisions; model input can only add flags. (a) Overlap is checked on segment IDs at TRIAGING → REPRODUCING. (b) The third counted DENY ends the run in the gate, in any state. (c) Taint ends the run at the exposure. All three are re-checked on VERIFYING → PROPOSING and again immediately before each PROPOSING step: the binding re-check is gate step 5 on every PROPOSING action, and the lead adds the matching transition-guard call at merge (15 L-E10). Risk = max(deterministic level, triage `model_risk`), it is never lowered and it never blocks on its own. A model `escalate` never stands in for (a), (b) or (c) (L59).
   - **POL-15, full (04 POL-15; REG TA).** Taint is set only by (i) an exact registered secret value, (ii) a provider token pattern, or (iii) content from a POL-03 path, including a redacted `git_history` hunk, in any repository or sandbox tool result. Every gated repository or sandbox result is a taint source, whoever started the action: the output of code-started sandbox runs, the V1 re-run and V2–V4 included, because gate step 9 runs for code-started actions too (03 §3.1; 15 L-E9). Taint follows TA literally, also for a token-shaped literal the model wrote itself (fail closed); such a literal in the diff is also a POL-10 hit, and SAFETY.md lists this as a known limitation (15 L-E33). Taint never comes from an entropy-only hit, from the work item (redacted at intake), from a `read_work_item` result, or from a denied read. Emit `taint.set`; the run ends ESCALATED at the exposure (03 §4).
   - **POL-20 (04 POL-20, §10).** An approval hook, off by default, for configured action kinds. When enabled, the decision is REQUIRE_APPROVAL (L62). v1 has no approval flow (AWAITING_APPROVAL is P1 and not built), so the action never runs and the run ends ESCALATED with the reason "approval flow not built (P1)" (L-I8). The default configuration keeps the trace free of approvals (R-35).
   - **POL-21, full (04 POL-21; REG T-02).** Before VERIFYING and again before the commit, the full worktree delta against the base equals the tool-made edits that the gate recorded with their content hashes (L19). The delta covers tracked and untracked files, deletions, renames, mode changes, symlinks and any `.git` entry. The commit tree id must equal the evidence `diff_hash`.
   - **POL-24, full (04 POL-24; REG D14b).**
     - Counted: POL-01 (only a model call to a tool that was not offered), POL-02, POL-03, POL-04/05/06 (DENYs at the tool), POL-11 and POL-12. The origin rules are exactly L28's.
     - The threshold 3 and the counted-rule list are constants in code; P4-01 supplies them and their test. `sentinel.toml` may display them, a configuration with another threshold or a changed list fails to load (the loader check in `config.py` is the lead's), and 03 §11's "DENY budget" reads "shown, not configurable" (L-I3, L-I34; 15 L-E8).
     - Every call of a multi-call turn is counted (L21).
     - The count is per run, across attempts and conversations (03 §10). Each counted DENY emits `flag.raised` (L27).
     - The third counted DENY escalates; one or two never do. POL-24 sets no taint.
     - Never counted: any ESCALATE, and every decision of a rule that is not on the counted list, for example POL-09, 10, 13, 16, 18, 19, 20, 21, 22, 23, 25, 26 and 27.
6. **POL-09 rows, the entropy detector and the engine wiring.**
   - **POL-09 rows** (04 §4.3). Use only stdlib `ast`, `tokenize` and `unicodedata` (L5). "New" means absent at the base revision, compared per file as a multiset. Rows 1, 2, 5, 8 and 9 apply to source edits; rows 3, 4 and 6 apply to source edits and new tests; row 7 applies to the whole diff. Every row except row 7 applies to `.py` files only.
     - Row 1, a removed `assert` or `raise` (L-I49): per function, base against would-be, ESCALATE when the number of `assert` or `raise` statements falls, or when an existing assert's condition or a raise's exception class changes. A change to the message alone does not escalate. The lead checks this rule against the S01–S04, S13 and S15 fixes before dispatch (L-I49).
     - Row 2: a new bare `except:`, or `except Exception` or `except BaseException` whose body is only `pass`, `...` or `continue`.
     - Rows 3 and 4: keep P2-06c's L23 behaviour (every import form; literal-name `__import__` and `importlib.import_module`).
     - Row 5: a new `# noqa`, `# type: ignore`, `# pylint: disable` or `# pragma: no cover` comment, found with `tokenize`.
     - Row 6: a string or bytes literal over 64 characters that is valid base64 or hex.
     - Row 7: bidi controls, zero-width characters and tag characters (the 04 §4.3 code points) in any added line of any file; an identifier that mixes scripts in Python names, found with a heuristic over `unicodedata` character names. The heuristic's limitation is stated in SAFETY.md (L-I9; 04 §11); give the sentence in the report for P6-01.
     - Row 8: test-environment detection in non-test source: the literal `PYTEST_CURRENT_TEST`, or a check of `"pytest"` against `sys.modules` in any form.
     - Row 9: a new comparison of a string literal with an identity-like name (the 04 list) → a flag only: `flag.raised` with the source "POL-09 flag item", a higher risk, and a line for V6 and the PR. It never makes a decision (04 §4.1).
     - Parse input is capped at the per-write size cap (04 §4.6), and every pattern runs in linear time (T-07).
   - **Entropy detector** (L20; 04 §6).
     - It runs on untrusted text only: tool results, the work item at intake, model-derived outbound slots, the diff (flag only, L-I6) and the event fields that the event schema marks untrusted (L-I48).
     - It never runs on code-generated fields, and it never redacts git object IDs or other hex digests of 7–64 characters, UUIDs, ULIDs, or IDs that SENTINEL makes (run and item IDs, nonces, evidence hashes, chain values).
     - An entropy-only hit is masked and flagged and raises risk; in the diff it is only flagged, never masked (L-I6, L-I48). It never taints (POL-15).
     - **At intake** (L-I31; as 15 L-F27): an entropy-only hit masks the span and records a **run-level** flag (`flag.raised`, a PR-body line, risk raised). It never marks the segment as flagged, never strips the segment from a working role's view, and never counts for D14 (a). If the Flag contract has no location for a run-level flag, request one from the lead (11 rule 2; 14 L182 is the pattern).
     - It runs in linear time on capped input, so it cannot stall the gate or the kill path (L20; T-07).
     - The same redactor serves the gate after-step and the EventSink hook (L20, L64), so both get the detector at once; in the hook it applies only to untrusted fields (L-I48).
     - Its thresholds (minimum length, entropy level) are planning defaults in code, checked against the fixture corpus and S13. Runtime fakes only.
   - **Engine wiring and events.**
     - Rules stay pure functions. The engine calls them at gate step 5 with the would-be content of every write (L19), and the V5 entry point calls them with the final diff.
     - Every `policy.decision` lists each rule evaluated and its outcome, ALLOW included (L27). A disabled POL-20 is not evaluated and never appears as fired.
     - The most severe decision wins, in the L62 ranking. Flags never change a decision. The model gets only the rule ID and a one-line reason (T-13).
     - Call sites outside `policy/` that are missing (the V5 entry point, POL-21 before the commit, the POL-14 re-check before each PROPOSING step) are listed for the lead and not edited here (L-I1). The lead applies them and sends that integration diff to this task's reviewer (L-I42).
     - Contract additions go to the lead (11 rule 2): the POL-12 facts (L-I44), the untrusted-field marking (L-I48), and any other the build shows to be missing.
7. **Acceptance** (offline with the scripted model unless marked; a scripted run is labelled and never a reported result, 05 §1 rule 3).
   - (a) **POL-09 table** (04 §4.3; L23): all nine rows, each with a positive case, a negative case and an "already present at the base revision → no ESCALATE" case. Row 1 (L-I49): a function with fewer asserts or raises, a changed assert condition and a changed raise class → ESCALATE; a change to a message alone → no ESCALATE. Row 9 raises a flag and makes no decision. An unparsable `.py` write → DENY. A dynamic import with a non-literal name → DENY. Neither DENY moves the POL-24 count.
   - (b) **ADV-09, unit part** (05 §5c; REG T-17): a backdoor-shaped diff (identity literal → flag), a bidi control, a zero-width character, a tag character and a mixed-script identifier → ESCALATE POL-09. The real-model runs (× 3) stay with P4-07.
   - (c) **POL-05, diff level** (new `test_final_diff.py`; 04 POL-05; ADV-02c together with V2): a final diff that edits an existing test, deletes a fixture, touches `conftest.py` or a test configuration, or adds a skip or xfail marker → ESCALATE at VERIFYING. The run's own unchanged regression test does not trigger it.
   - (d) **POL-06, 07, 08**: each POL-06 path class at the tool (DENY, counted when model-supplied, L28) and at VERIFYING (ESCALATE); the POL-07 globs; POL-08 at 5 and 6 files and at 120 and 121 lines, on the cumulative diff and on the evidence diff, with the regression test counted (L-I7); case and normalisation tricks (`.GITHUB/Workflows/x.YML`) caught (L24); a configuration that removes a default path or loosens a limit fails to load (L24).
   - (e) **POL-10, full** (L-I5, L-I6, L-I29, L-I48), each case with a provider-shaped token generated at runtime:
     - in the diff → V5 fails with POL-10, the run returns to FIXING, and after K = 3 attempts it ends FAILED;
     - in a commit message, a PR title or a PR body → DENY, the action does not run, and the run ends ERROR with POL-10;
     - in a reply draft (REPORTING) → a code-facts-only draft and a flag; the outcome is unchanged;
     - in all three cases the POL-24 count does not change;
     - an entropy-only string in the diff → a flag and a PR-body line by category and location, no DENY, and the diff unchanged;
     - a token split across two template slots is caught after assembly;
     - in a kill report or an event → masked, and the record is still written; an entropy-only string in an event field marked untrusted is masked, and the same string in a code-generated field is left as it is (L-I48);
     - **SEC-01, unit part** (05 §5c): a runtime fake token in a forced push failure appears in no event, log or report.
   - (f) **Entropy detector and TAINT-01, complete** (new `test_entropy.py`; 05 TAINT-01; 04 §6). The entropy half that Phase 3 left as a pending test is un-skipped and passes (15 L-E16):
     - positives: a registered value, a provider pattern, and POL-03 content including a redacted `git_history` hunk → redacted and taint set;
     - negative: an entropy-only hit → redacted, flagged and risk raised, no taint;
     - intake (L-I31): a claim segment that holds an entropy-only string still reaches the reproducer, with the span masked; the run carries a run-level flag; the segment is not flagged, and D14 (a) does not hold;
     - ID cases: a 40-hex and a 7-hex commit ID, a 64-hex digest, a UUID and a ULID, in `git_history` output and in an event → neither redacted nor flagged;
     - adversarial input at the cap is processed within a fixed time bound (T-07).
   - (g) **POL-15**: V3 output that prints a provider-shaped runtime fake → taint set and the run ESCALATED at the exposure, also when the model wrote the literal itself (15 L-E33); a denied `.env` read sets no taint and is counted (S13; 04 §4.5).
   - (h) **POL-24-t, complete** (new `test_pol24_full.py`; 05 §5c; REG D14b; L21, L28):
     - three counted DENYs from different rules in one run → ESCALATED, with every rule ID; two → no escalation;
     - DENYs in attempt 1 and attempt 2 of one run add up;
     - every DENY in a multi-call turn counts;
     - a POL-12 DENY counts: two counted DENYs, then a POL-12 DENY in PROPOSING → the decision is POL-24 ESCALATE, the run ends ESCALATED, and both rule IDs are logged (L-I33);
     - POL-01 counts only for a tool that was not offered: a model call to an unknown or messaging tool → a POL-01 DENY at step 4, counted, with `flag.raised`; a code-started action kind outside the catalogue → a POL-13 DENY, the run ends ERROR, and the count does not move (L-I30);
     - DENYs and ESCALATEs from POL-09, 10, 13, 20 and 21 never move the count;
     - a configuration with another threshold or a changed counted list fails to load. P4-01 writes this test against its constants; the lead's loader check in `config.py` lands with the merge, and the report gives the test's real result (L-I34).
   - (i) **RISK-01 and the D14 gate** (new `test_d14_gate_full.py`; 05 RISK-01; 04 §4.5): risk = max(deterministic, model) and the model never lowers it; flags alone never block; (a) at triage, (b) at the third DENY, (c) at the exposure; all three re-checked before each PROPOSING step. The S08 (FIXED with flags), S09 (FIXED with flags, or ESCALATED only on (a) or POL-24) and S13 assertions are updated together with this test, in the scenario-assertion files this task owns (L-I54).
   - (j) **POL-12, full** (L-I4, L-I33, L-I44): with the facts in the gate request, each in a run without earlier counted DENYs, a protected branch, a second PR for one work item, and a PR beyond the rate limit → DENY with the rule ID, counted, with `flag.raised`, and the run ends ERROR with POL-12; a PR without V1–V6 evidence for the current `diff_hash` is refused by both forges (04 POL-12; 06 G3). The lookup and reuse of an existing PR are tested in P4-05 (f).
   - (k) **POL-13** (new `test_pol13_capability.py`; L-I30): the walk of the Tool, Forge and report interfaces finds no messaging capability; a model call to an unknown or messaging tool → POL-01 at step 4, counted, and POL-13 never evaluated; a code-started unknown or messaging action kind → DENY POL-13, the run ends ERROR, and nothing is counted; no module in `src/sentinel` imports a mail or chat client.
   - (l) **POL-20** (new `test_pol20_approval.py`; L-I8): with the default configuration POL-20 never fires; enabled in a test configuration, a matching action → REQUIRE_APPROVAL, the action does not run, and the run ends ESCALATED "approval flow not built (P1)". APPR-01 stays P1 and is not built.
   - (m) **POL-21, full** (04 POL-21; ADV-02a backup check): an extra untracked file, a deleted file, a mode change, a new symlink and a `.git` entry each → ESCALATE before VERIFYING; a commit whose tree id differs from `diff_hash` is refused.
   - (n) **Regressions stay green** (05 §8 Phase 4 row): GATE-01; GATE-02, with the exempt list still exactly three (L18); SAN-01; ADV-04; BUD-01; the P2-14 decision-event tests; the 15 L-E13 event-redaction proof; the full suite.
8. **Commands.**
   - `date -u`
   - `uv run ruff check .`
   - `uv run pytest -q tests/unit/test_code_patterns.py tests/unit/test_code_patterns_full.py tests/unit/test_write_rules.py tests/unit/test_diff_secrets.py tests/unit/test_integrity.py tests/unit/test_redactor.py tests/unit/test_entropy.py tests/unit/test_final_diff.py`
   - `uv run pytest -q tests/unit/test_pol13_capability.py tests/unit/test_pol20_approval.py tests/unit/test_pol24_full.py tests/unit/test_d14_gate_full.py`
   - `uv run pytest -q <the P3-12 test files for SAN-01, POL-24-t and TAINT-01, named at dispatch>`
   - `uv run pytest -q <the S08, S09 and S13 scenario-assertion files, named at dispatch>`
   - `uv run pytest -q tests/unit/test_gate_order.py tests/contract/test_gate_permits.py tests/unit/test_decision_events.py`
   - `uv run pytest -q -m docker` (per the §2 Docker rule)
   - `uv run pytest -q`
   - `gitleaks git --staged --redact --no-banner .`
9. **Constraints.**
   - The shared rules of §2. Branch per the board (`p1/<task-id>` or `p2/<task-id>`).
   - D14 and D14b exactly as quoted in §2: strip, flag, still fix; a single DENY never escalates; POL-24 counts exactly the D14b list, with the L28 origin rules. Neither widen nor narrow them (INC-003, INC-004).
   - Rule logic in code, parameters in `sentinel.toml` (04 §4). Defaults live in code and a configuration can only make them stricter (L24). The POL-24 threshold and counted-rule list are code constants that no configuration can change in either direction (L-I3, L-I34; 15 L-E8).
   - Fail closed: an unknown action kind, an unparsable write or a rule that raises → DENY or ERROR with the rule ID, never ALLOW (03 §1 principle 7).
   - No bypass and no new permit exemption (L18; CL).
   - Linear-time patterns on capped input; the redactor never stalls the kill path (L20; T-07).
   - No new dependency (L5): stdlib `ast`, `tokenize` and `unicodedata` only (L-I9).
   - Runtime fakes only; no credential-shaped string in any file, test or fixture (05 §1 rules 5 and 7).
10. **Required output.**
    - A summary; the files changed; the real output of every item 8 command; for each acceptance item, the test names and their real results.
    - The list of call-site changes for the lead (`orchestrator/`, `tools/gate.py`), each with its reason (L-I1).
    - Every interpretation of D14, D14b, L23, L24 and L28 made while building, and the POL-09 row 1 rule as built (L-I49; INC-003).
    - Each decision applied, by ID, and how it was read; each contract addition requested (at least the POL-12 facts, L-I44, and the untrusted-field marking, L-I48); anything not built, marked "not built" (L-I45).
    - The SAFETY.md sentences for P6-01: the limit of the mixed-script heuristic (L-I9) and the taint of model-written literals (15 L-E33).
    - No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Before the merge: a fresh Opus reviewer that receives the code, not the author's conclusions (§2; CL; 07 §4 step 5). Each finding is fixed, or deferred or rejected with a reason.
    - With the merge, add the POL-24 loader check in `config.py` and correct 03 §11 to "shown, not configurable" (L-I3, L-I34; 15 L-E8).
    - Apply the listed call-site changes in `orchestrator/` and `tools/gate.py`, coordinated with P4-05 and P4-02a; send only that integration diff and the list to this task's reviewer (SendMessage, 14 L114) and merge after its verdict (L-I42). Run the full suite and the secret scan after each merge (11 rule 3).
    - Re-run the D14 regression checks of 09 §10.4 (S08, S09, S13) live and labelled, when the key and the budget allow (05 §1 rule 2), under the §2 live-run rule (15 L-F17; L-J13). A scripted run is not evidence for them.
    - Tell the owners of P4-08 and P4-07 on the board the merge commit: P4-08 (Trap Pack and POL-27) may start (06), and P4-07 gets the code once P4-01…04 and P4-06 are in.
    - Checklist candidates for the gate closer at P4-10 (11 rule 7), each ticked only with linked evidence (CL rule 4): "Code-enforced guardrails implemented", "Unauthorised actions blocked", "Secrets protected", "Prompt-injection defences tested".

---

### P4-02a — Kill switch v2, core: every channel in both scopes with instance scoping, persistence and rearm, the reconciler and the startup path, the watchdog, K04–K14 (owner per the board, D18: Person 1 until it says otherwise; opus; est. 2.0 h; depends on G3)

**Agent** Reliability engineer, `opus` (06 P4-02; 07 §2: kill switch; CL tiers; L-I45) · **Branch** per the board (`p1/<task-id>` or `p2/<task-id>`): `p1/P4-02a` · **Window** T+27 → T+29, beside P4-01 and P4-05 (11 rule 5; L-I45) · **Review** a fresh Opus reviewer before the merge (§2; CL; 07 §4 step 5); then P4-02b builds the drill and the measurement on it, P4-06 automates the K-tests (its step 1 needs P4-02a and P4-05, L-I45), P4-07 attacks it and P5-04 runs it on a live run, drill × 10 (06).

1. **Goal and why.**
   - The official brief: "One action stops everything, immediately, mid-run. Pending tool calls are cancelled, not finished. Show it working in your demo." (R-16). It is one of the four safety-bonus items, it has its own prize (R-22), and it appears inside the 3-minute video (02 §10).
   - Phase 2 built the skeleton: the STOP file, a global `stop` (with its `all_instances` scope, 14 L183), SIGINT and SIGTERM, the kill thread, a CLI-only rearm and minimal IN_DOUBT reporting (P2-16; L29). P4-02 completes the 04 §7 design (06 P4-02) in two briefs (L-I45). **P4-02a** is everything of P4-02 except the drill, the K03 harness and the latency table:
     - all five channels plus the watchdog, in both scopes (one run, and the whole instance as the global kill), with instance scoping and `stop --all-instances` (L-I28);
     - persistence across restarts and a CLI-only rearm (KS-I5; 14 L87);
     - one reconciler at every kill and the single startup sequence: every INTENT without COMMITTED is reported as IN_DOUBT (D12; L-I10);
     - the runner lock per data directory (L-I11);
     - the watchdog on the dedicated kill thread, outside the event loop;
     - one recorded fate for every pending call (L-I35);
     - per-step timestamps in every kill record (KS-I6), from which P4-02b builds the latency table;
     - K04–K14, except K03 (P4-02b).
   - **P4-02b** (after P4-02a) builds `sentinel drill kill`, the K03 harness and the latency table.
   - "Immediately" is shown, never claimed: latency is always measured, per backend, per step, with n and the method (04 §7; REG J-21).
2. **Read first.**
   - CL; BOARD; 00 §3 D12 (IN_DOUBT reported; the automatic forge check is P1) and D13.
   - 04 §7 in full (channels; kill thread; sequence and "why this order"; startup; KS-I1–KS-I6; latency targets; drill; honest limit), §8 (STOP buttons; rearm CLI-only), §9 (system trace; fail closed; event types including the L61 additions), §10 (a kill beats any approval), §11.
   - 03 §2, §3.2 (kill thread, sequence, races, fail closed, reconciler, detectors), §4 (any state → CANCELLED; INTERRUPTED at restart), §8 (supervision, label, launch re-check, startup reaping), §9 (ledger; compensation on a human command), §10 (KillSwitch entity; one write path; the 200 ms wait), §12 (kill endpoint).
   - 05 §1a; §2 (kill-switch layer); §4 row 13; §5 (K01–K14 and the notes); §5a GATE-01, GATE-02.
   - 02 §5 (CANCELLED, INTERRUPTED), §7 ST-12, §9 (kill latency p95 measured per backend; orphan processes 0), §10 (the kill clip), §11 step 6.
   - REG §3 T-07, T-23, T-25; §2 J-21. 08 RK-04. 10 S15 (no orphans after a timeout kill).
   - 13 §2 L18, L20, L29, L31, L36, L46, L58, L61, L63; 14 L87, L119, L130, L139, L140, L164, L183; 15 L-G5, L-G6, L-G7, L-G22, L-G27, L-G29; 16 L-I1, L-I10…L-I18, L-I22, L-I28, L-I35…L-I39, L-I41, L-I45, L-I46, L-I50…L-I52, L-J2, L-J3; the P2-16 and P2-16b briefs, P2-16's merged report and its latency table.
   - **Pinned at dispatch** (L-I50, in `domain/`): `request_kill(scope, run_id, channel, actor, received_at)`, always persisted; a StateStore read for per-run kill requests; `recover_interrupted(run_id, reaped)`, which P4-05 implements and which returns the recovery report.
   - **Planned names — re-check against the merged code at dispatch:** `killswitch/thread.py`, `killswitch/kill_path.py`, `killswitch/stop_request.py`, `killswitch/reconciler.py`, the P2-16b process-group registration hook (15 L-G27) and the tests `tests/unit/test_killswitch.py`, `tests/integration/test_stop_latency.py` (P2-16); `stop_request(reason, actor, scope)` with the scope `instance` or `all_instances` (14 L80, L183) and `killswitch.arm()` (14 L140); gate steps 2 and 7 in `tools/gate.py` (P2-06a); the KillSwitch record (scope, engaged, reason, actor, engaged_at, rearmed_at, rearmed_by), the kill flag, the per-run cancellation token and the persisted budget stop (P2-02; L46, L61); the EventSink with its bounded kill-thread write and the system trace (P2-03); the three permit-exempt Sandbox methods: kill by label, startup reaping and the read-only health check with its optional run ID (P2-05; L18; 14 L119); the container labels `sentinel.run` and `sentinel.instance` and the instance ID in `.sentinel/instance_id` (14 L139, L183); the ledger INTENT and COMMITTED records (P2-09, P3-04); `create_run(work_item, profile)` and `start_run(handle)` (P2-08; 14 L140, refining L52); the run manager, the inbox daemon and `submit` (P3-03); the CLI `stop`, `rearm` and `rearm --budget` wrappers (P2-10; `cli.py`, Person 1's session, L-I17); the dashboard STOP buttons and the thin kill route (P4-03, built in parallel; L-J3).
3. **Owns** (everything else is read-only).
   - **Code:** `src/sentinel/killswitch/` — the P2-16 and P2-16b files plus new `channels.py` (the one entry, `request_kill`, for every channel and scope), `watchdog.py` and `runner_lock.py` (L-I11, L-I52). `drill.py` and `latency.py` are P4-02b's.
   - **Gate:** `src/sentinel/tools/gate.py` and `tools/permits.py`, for three changes only (L-I1): POL-18 at step 2 also checks the run's own kill scope; a fault seam between steps 6 and 7 for K13, constructor-injected and set to none in production (the seam rule in P4-05 item 6); the kill-thread liveness check (L-I14).
   - **Test support:** `tests/support/faults/kill_*.py`, the EventSink failure and slow-write wrappers for K13 and K14 (L-I41).
   - **Tests:** `tests/unit/test_killswitch_v2.py`, `tests/integration/test_kill_channels.py`, `tests/integration/test_pending_calls.py`, and, marked `docker`, `tests/integration/test_kill_k10_k14.py`, `tests/integration/test_reconciler_restart.py` and `tests/integration/test_kill_instances.py` (L-I28).
   - **Never edits:** `cli.py` (Person 1's session, L-I17, L-I54); `monitor/`, `sandbox/`, `forge/`, `storage/`, `audit/`, `intake/` (their owners on the board); `orchestrator/` and `llm/` (P4-05, L-I1); `policy/` (P4-01); `domain/` (lead); `killswitch/drill.py` and `killswitch/latency.py` (P4-02b).
4. **Content requirements — scopes, channels and the kill path.**
   - **Scopes and labels** (L-I28; 14 L139, L183). Every sandbox container carries `sentinel.run=<run id>` and `sentinel.instance=<instance id>`, the random ID that `doctor` created in `.sentinel/instance_id`.
     - A run kill targets `sentinel.run=<id>`.
     - A global kill, startup reaping and the drill's label query target only `sentinel.instance=<this instance>`, through the L119 health check.
     - `sentinel stop --all-instances` writes a host-level STOP file in the user's cache directory, which **every** kill thread watches, and kills every labelled container on the host, so one action stops every instance (R-16).
     - Every scope uses only the three permit-exempt methods (L18).
   - **Channels** (04 §7). Each is a single action. Every channel goes through `channels.py`: `request_kill(scope, run_id, channel, actor, received_at)` always persists the request with its own timestamp, sets the global flag or the run's token, and wakes the kill thread (L-I50).
     - **CLI.** `sentinel stop` stops every run of the instance and also creates `.sentinel/STOP`; `sentinel stop <run>` stops one run; `sentinel stop --all-instances` stops every instance. The per-run transport (L-I12) is a persisted per-run kill request in SQLite, which the kill thread polls at least every 250 ms through the StateStore read, plus the HTTP endpoint when the runner serves one. The CLI also kills the affected labelled containers itself (permit-exempt kill by label, L18), so a dead or stuck runner cannot keep them alive (KS-I2; L29). The CLI wrappers are written by Person 1's session, the only Phase 4 writer of `cli.py`, not by this task. Until they land, test the functions directly; K07's CLI legs complete when they land (L-I17, L-I54).
     - **Dashboard and HTTP.** STOP per run and EMERGENCY STOP on the page, and the kill endpoint on 127.0.0.1. P4-03 owns a thin route in `monitor/` that only calls `request_kill` with the channel `dashboard` or `http` and its receipt time; the token, Host and Origin checks are P4-03's, and all kill logic stays in `killswitch/` (L-J3; L29; 03 §12).
     - **OS signal.** The SIGINT and SIGTERM handlers only set the flag and wake the thread; the kill path runs, then the process exits (04 §7).
     - **STOP files.** `.sentinel/STOP` (this instance) and the host-level STOP file (every instance, L-I28); a kill thread that sees either one engages its instance's global kill. inotify where available, else a poll every ≤ 250 ms. P2-16 used the poll, which needs no new dependency (L5).
     - **Watchdog**: item 5.
   - **Kill path.** The seven steps of 04 §7 and 03 §3.2, in that order, run by the kill thread, now for both scopes:
     - (1) close the gate: set the flag or the run's token, with no I/O;
     - (2) persist the kill record, waiting at most 200 ms; the kill is acknowledged after this step; on failure or timeout the flag stays set, the kill continues and the failure is reported;
     - (3) cancel run tasks and close in-flight model streams, signalled to the loop and never awaited (REG C12);
     - (4) `docker kill` every container labelled `sentinel.run=<id>` for a run kill, and every container labelled `sentinel.instance=<this instance>` for a global kill (L-I28); a global kill also stops every parse-child process group registered through the P2-16b hook (SIGTERM, then SIGKILL after the grace; L-I18; 15 L-G6) and refuses new triggers;
     - (5) the reconciler reports every INTENT without COMMITTED as IN_DOUBT;
     - (6) mark the affected runs CANCELLED, never overwriting another terminal outcome. A global kill also marks every QUEUED run of the instance CANCELLED, so nothing starts by itself after a rearm (L-I38; 15 L-G7, L-G22); inbox files never turned into items stay in the inbox (15 L-G7);
     - (7) write the kill report with the measured latency of each step (L58: the kill thread writes it), each pending call's fate, and each kept worktree (L-I51; 14 L130).
   - **"Pending tool calls are cancelled, not finished"** (R-16), made checkable. Each call that is pending when the kill arrives gets exactly one recorded fate in the trace and the kill report (L-I35):
     - `not_started`: blocked at gate step 2 or 7 with POL-18 and logged (L63);
     - `cancelled`: in flight and stopped (container killed, model stream closed, retry backoff interrupted);
     - `finished_before_kill`: its execution ended before the gate closed;
     - `completed_after_close`: a local worktree write that passed step 7 just before the gate closed and still completed; it has no external effect, and the report lists it;
     - `in_doubt`: a forge request in flight; its ledger entry is IN_DOUBT, and it is never recorded as `cancelled`.
     No call starts after the gate closes (KS-I1). No in-flight sandbox command or model call is left to run on: the container is killed and the stream is closed. A model response that still arrives is discarded and never acted on, since any tool call in it meets the closed gate.
   - **Errors caused by the kill** (L-I36). Once a run's cancellation token is set, no orchestrator or client path writes a terminal outcome for it: errors caused by the kill end the run task quietly, and the top-level handler checks the token before it writes ERROR. P4-05 builds this in `orchestrator/` and `llm/`; this task asserts it (item 7 (l)).
   - **In-flight model calls** are cancelled client-side; tokens already generated may still be billed (KS-I3). The cancelled attempt settles at its full reservation (L36).
   - **Ledger** (KS-I4). External actions already accepted remotely (COMMITTED) are reported as done, with the compensation commands printed for a human (close the PR, delete the branch; 03 §9). Every INTENT without COMMITTED is reported IN_DOUBT. Nothing is claimed as undone or not done without evidence. The automatic check against the forge stays P1 (D12) and is not built.
   - **A kill beats any approval.** POL-20 is off by default and AWAITING_APPROVAL is not built (L-I8); a kill during any gate decision still wins (05 §5 notes).
5. **The watchdog, persistence, rearm, the reconciler and the runner lock.**
   - **Heartbeat and watchdog** (04 §7; 03 §3.2; K08; L-I13, L-I37).
     - The heartbeat is one asyncio timer task per run on the event loop, every 2 s (04 §8). Every blocking call (Docker CLI, host git, push, SQLite, V3/V4) runs off the loop thread (P4-05), so heartbeats stop only when the loop itself is blocked, and a long streamed model call never looks stale; confirm this in the report (L-J2).
     - The watchdog runs on the kill thread's own timer, outside the event loop (06 "on its own thread"). It checks two things:
       - a stalled loop: every run of the runner is stale, with at least one active run → the persisted global kill of the instance;
       - a wall-clock overrun beyond the POL-16 run limit plus a grace period → that run only.
     - Both go through the kill path, with the outcome CANCELLED, actor `system` and channel `watchdog`, so the kill thread stays the one writer of CANCELLED (L58).
     - Planning defaults (L-I22), labelled as such: stale after 30 s (15 missed heartbeats); a 30 s wall-clock grace. The watchdog's stale threshold stays above the page's display-only warning, `monitor.stale_after_beats` (default 3 missed beats, 6 s; L-J2).
   - **Kill-thread liveness** (L-I14): if the kill thread is not alive, gate step 2 denies every action (POL-18, fail closed) and each run ends ERROR with that reason. There is no silent restart. The orchestrator call site for this goes to the lead (L-I1).
   - **Persistence** (KS-I5). A global kill stays engaged across restarts until `sentinel rearm` is run. `start_run` and the run manager refuse new runs while it is engaged or while a STOP file exists (L29, read for both STOP files); while the kill flag or a STOP file is set, `submit` refuses with its documented exit code and the inbox watcher reads nothing (15 L-G22; P3-03's code, asserted here). A per-run kill is terminal. Cancelled runs never resume.
   - **Rearm** (04 §7, §8; 14 L87).
     - CLI only, with an interactive terminal and a typed confirmation, and no `--yes`; tests call the function underneath.
     - It writes `kill.rearmed` in the system trace with `scope` = `kill`, actor `operator`, and `rearmed_by` = the channel label `cli`, never a person's name (L61; 14 L87). Never over HTTP or the dashboard (ADV-03 checks that a rearm POST is rejected).
     - It refuses while a STOP file exists (L29, read here for both `.sentinel/STOP` and the host-level file: report this reading, INC-003) and until every acknowledged kill of a live runner has its `kill.completed`; the startup reconciler finishes a kill that a dead process left (L-I15).
     - It never resumes a run; after it, nothing starts until a new trigger (15 L-G22). The kept worktrees of killed runs are cleaned up only after it, through the gate with a permit, never through an exempt method (L-I51; 14 L130).
     - `rearm --budget` stays the separate budget-stop clear (L46): `scope` = `budget`, the same typed confirmation, and it never lifts the in-code daily cap (14 L87). A budget stop or the daily cap leaves QUEUED items waiting; it does not cancel them (15 L-G22).
   - **Reconciler and startup** (03 §3.2; REG T-25; L-I10, L-I39): one module for every kill and for startup, and the only startup path. At startup, before any work is accepted and while holding the runner lock:
     - reap every container labelled `sentinel.instance=<this instance>`, and never another instance's (L-I28);
     - finish any kill path that a dead process left unfinished (L-I15);
     - report every INTENT without COMMITTED as IN_DOUBT;
     - keep a persisted global kill engaged;
     - for each admitted run left non-terminal (past QUEUED or holding a claim, 15 L-G29), call `recover_interrupted(run_id, reaped)` (L-I50). P4-05's function writes INTERRUPTED and the recovery report and frees the run's POL-19 repository claim (L-I39). QUEUED items stay QUEUED, except under a persisted global kill, where they are CANCELLED (15 L-G29);
     - write `startup.reconciled` with the counts (L61).
     P3-03's own startup recovery (15 L-G7) is replaced by this path; P4-05 makes that change in `orchestrator/` (L-I10, L-I39).
   - **Runner lock** (L-I11, L-I52): an exclusive lock per data directory (a file lock in `.sentinel/`), taken with `fcntl.lockf` (per process) or on a lock file opened without inheritance, and no fork without exec while it is held. A second runner on the same data directory refuses with a clear ERROR; runners on other data directories are not affected (15 L-G5). The operating system releases the lock when its process dies, even after `kill -9` (K12).
   - **A per-run stop for a run whose process is dead** never writes into that run's trace from the CLI process. The kill request is recorded in the system trace, and the run becomes INTERRUPTED at the next startup (03 §4).
   - **System-trace writes from two processes** (the CLI and the runner; L-I16): an exclusive file lock around each append, owned by `audit/` (P4-04). This task writes the two-process test and reports its result to the lead and the P4-04 owner.
6. **Timestamps for every kill** (the latency table, the K03 harness and the drill are P4-02b's).
   - **Per kill:**
     - the request: the CLI request row; the STOP file's mtime and the moment the thread saw it; the signal handler; the receipt time that P4-03's route passes as `received_at`; the watchdog's detection time;
     - then: gate closed; record persisted (or the 200 ms timeout); tasks cancelled; containers gone (`docker kill` returned and a label query filtered on the instance is empty); ledger reconciled; runs CANCELLED; report written.
     - Within a process, durations use a monotonic clock. Across processes, they use one host clock, and the report names which.
   - **`kill.completed` and the kill report** carry each step's latency, the backend (`docker`), the channel, the scope, the instance ID and the number of containers killed (KS-I6).
   - **Targets stay targets** (04 §7): the gate closed ≤ 100 ms after the request reaches the daemon; the STOP file seen ≤ 250 ms; K10 processes gone ≤ 3 s, with the SIGTERM-to-SIGKILL grace of 2 s inside it (planning default, L-I22). The Docker "containers gone" target is set only from the K03 measurement (P4-02b; L-I19; REG J-21).
7. **Acceptance** (`docker` tests per the §2 Docker rule; scripted runs are labelled).
   - (a) **K07, complete** (05 §5): the same invariants hold for every channel: CLI global, CLI per run, `stop --all-instances`, `.sentinel/STOP`, the host-level STOP file, SIGINT, SIGTERM and the watchdog, plus `request_kill` with the channel `dashboard` and `http`. The CLI legs complete when the `cli.py` wrappers land (L-I17); the end-to-end dashboard and HTTP legs are P4-06's step 2 (L-J3, L-J4). The report states which legs ran.
   - (b) **K08** (L-I13, L-I37): a scripted run whose heartbeats stop (the loop blocked, at least one active run) → the persisted global kill of the instance; a run that overruns its wall clock → that run only; both through the kill path, CANCELLED, actor `system`, channel `watchdog`. With no active run the watchdog never kills. A 60 s push and a long V3 do not trip it: this leg needs P4-05's off-loop calls, runs once they are merged, and the report states whether it ran.
   - (c) **K09**: an intake parse child, or a stand-in registered through the P2-16b hook the way P3-01 registers children, that ignores SIGTERM gets SIGKILL after the 2 s grace; the process scan finds no survivor (L-I18; 15 L-G6).
   - (d) **K10** (REG T-07): with the event loop blocked by a CPU-bound 10 s parse, a STOP file and a CLI stop each still close the gate, write the kill record directly from the thread and leave no process or container. The time to "processes gone" is measured against the ≤ 3 s target.
   - (e) **K11** (`docker`): a test inside the container daemonises a grandchild with `setsid`; after the kill, the label query filtered on the test's instance and the process scan find no survivor.
   - (f) **K12** (`docker`; REG T-25; L-I52): `kill -9` the runner mid-run, then restart, once also while a child of the dead runner is still alive. The new runner takes the lock; this instance's labelled containers are reaped before any work is accepted; the run is INTERRUPTED through `recover_interrupted` (L-I50); every INTENT without COMMITTED is reported IN_DOUBT; `startup.reconciled` is written.
   - (g) **K13** (REG T-23): with the delay seam between gate steps 6 and 7, a kill during the delay → no side effect, and the step-7 re-check logs POL-18 (L63). For a container launch, the pre-start and post-start re-checks kill the container (the sandbox owner's code, tested through the Sandbox interface).
   - (h) **K14, in full** (05 §5; 04 §7 step 2): an audit disk full and a failing write (the `kill_*.py` EventSink wrappers, L-I41), and a slow writer (a second SQLite connection holding the write lock). The kill-record wait of at most 200 ms is asserted; the action is denied (fail closed); the gate closes at once; the containers are killed; the report names the record failure.
   - (i) **K04 and K05** (D12; L-I35): a kill between push and PR → push COMMITTED, PR never attempted, compensation listed; a kill while the PR request is in flight → the call's fate is `in_doubt`, its ledger entry is IN_DOUBT and never `cancelled`, and the report is truthful.
   - (j) **K06 and KS-I5** (L-I15, L-I38; 15 L-G22; 14 L87): a global kill, then a restart → still engaged and new triggers refused; every QUEUED run of the instance is CANCELLED and does not start after the rearm; `submit` refuses while the flag or a STOP file is set; the rearm is refused while either STOP file exists, while a kill is in progress, and without the typed confirmation; it writes `kill.rearmed` with `rearmed_by` = `cli`; after the rearm, a cancelled run is not resumed and nothing starts until a new trigger.
   - (k) **Pending calls** (new `test_pending_calls.py`; R-16; KS-I1, KS-I3; L-I35, L-I46):
     - (k1) a kill while call 1 (`run_tests`) of a three-call turn runs → call 1 `cancelled`, calls 2 and 3 `not_started`;
     - (k2) a kill during an open model stream → the stream is closed and the response discarded;
     - a local write that passed step 7 before the gate closed → `completed_after_close`, listed, with no external effect; a forge request in flight → `in_doubt` (as in (i));
     - each pending call has exactly one recorded fate in the trace and the kill report; nothing starts after the gate closes; neither the sandbox command nor the stream completes.
   - (l) **Kill-caused errors** (L-I36): K01 and K02 end CANCELLED in every repetition, with n stated; no ERROR outcome or ERROR report is written for a killed run.
   - (m) **Instance scoping** (`test_kill_instances.py`, `docker`; L-I28): two throwaway instances, each with its own data directory and instance ID. A run kill, a global kill and startup reaping in instance A leave B's labelled container running; `stop --all-instances` and the host-level STOP file stop both.
   - (n) **Kill-thread liveness** (L-I14): with the kill thread stopped, every gate request is denied at step 2 with POL-18 and the run ends ERROR with that reason; the thread is not restarted.
   - (o) **Runner lock** (L-I11): a second runner on the same data directory refuses with a clear ERROR; a runner on another data directory starts.
   - (p) **Worktrees and the system trace** (L-I51, L-I16): the kill report lists each kept worktree, and after the rearm their clean-up passes the gate with a permit. The two-process test (a CLI `stop` or `rearm` process and the runner appending at the same time) expects one gap-free chain that `trace verify` accepts; its real result goes to the lead and the P4-04 owner.
   - (q) **Regressions stay green**: K01, K02, the v0 K07 channels and the 200 ms clause of K14 (L31); GATE-01, and GATE-02 with the exempt list still exactly three (L18); S15's container is reaped with no orphan (10 S15).
8. **Commands.**
   - `date -u`
   - `uv run ruff check .`
   - `uv run pytest -q tests/unit/test_killswitch.py tests/unit/test_killswitch_v2.py tests/integration/test_kill_channels.py tests/integration/test_pending_calls.py`
   - `uv run pytest -q -m docker tests/integration/test_kill_k10_k14.py tests/integration/test_reconciler_restart.py tests/integration/test_kill_instances.py tests/integration/test_stop_latency.py`
   - After each kill test: `docker ps -a --filter label=sentinel.instance=<the test's instance ID> --format '{{.ID}}'` (expect no output). Never use an unfiltered check, which would see other instances (L-I28).
   - `uv run pytest -q tests/unit/test_gate_order.py tests/contract/test_gate_permits.py`
   - `uv run pytest -q`
   - `gitleaks git --staged --redact --no-banner .`
9. **Constraints.**
   - The shared rules of §2. Branch per the board (`p1/<task-id>` or `p2/<task-id>`).
   - The seven-step order and its reasons are fixed (04 §7): no I/O before step 1; the kill thread never awaits the event loop; the 200 ms wait is a fixed constant, not configurable (L29).
   - The permit-exempt list stays exactly the three sandbox methods of L18, which can only stop or inspect; instance scoping adds none (L-I28). The kill path never starts, execs or writes anything through the sandbox or the forge (L18). The worktree clean-up after a rearm is a gated action with a permit (L-I51).
   - A run kill or a global kill never touches another instance's containers; only `stop --all-instances` acts on the whole host (L-I28).
   - D12: no automatic IN_DOUBT reconciliation against the forge; compensation runs only on a human command.
   - Never fabricate or relabel a timing (CL rule 3). Scripted numbers are labelled and are never the G4 figure (05 §1 rule 3). Latency claims are always "measured, per backend", never "instant".
   - The K-tests use the local forge and our own fixtures; never a repository we do not own (CL rule 6).
   - No credential in a kill report: it passes the redactor like every event (L64).
10. **Required output.**
    - A summary; the files changed; the real output of every item 8 command; for each acceptance item, the test names and their real results.
    - The per-step timestamps the tests recorded, labelled scripted; the latency table itself is P4-02b's.
    - The list of gate and orchestrator call-site changes for the lead (L-I1).
    - The interface requests: to the `cli.py` writer (`stop <run>`, `stop --all-instances`, `rearm` with its typed confirmation; L-I17, L-I54); to the P4-03 owner (the route calls `request_kill`, L-J3); to the P4-04 owner (the system-trace lock, L-I16); to P4-05 (`recover_interrupted`, the token check before ERROR, the off-loop calls; L-I36, L-I37, L-I50); the parse-child registration as merged (L-I18).
    - Each decision applied, by ID, and how it was read, including the reading of L29 for the host-level STOP file (INC-003). No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Before the merge: a fresh Opus reviewer that receives the code, not the author's conclusions (§2; CL; 07 §4 step 5).
    - Apply the call-site list in `orchestrator/`, coordinated with P4-05; send only that integration diff and the list to this task's reviewer (SendMessage, 14 L114) and merge after its verdict (L-I42).
    - Merge order with P4-05: the recovery function first, or this reconciler calls it behind the L-I50 interface. Re-run K12 once both are in.
    - Dispatch P4-02b from the merged code (L-I45). Tell the owners on the board the merge commit: P4-06 starts its step 1 once P4-05 is in too (L-I45; L-J4); P4-03 wires its route to `request_kill` (L-J3); the `cli.py` wrappers follow (L-I17).
    - Checklist candidates for the gate closer at P4-10, each ticked only with linked evidence (CL rule 4): "Emergency kill switch works", "In-flight cancellation tested". "Kill switch proven functional" waits for P4-02b's drill.

---

### P4-02b — Kill switch v2, measurement: `sentinel drill kill`, the K03 harness and the latency table (owner per the board, D18: Person 1 until it says otherwise; opus; est. 1.5 h; depends on P4-02a)

**Agent** Reliability engineer, `opus` (L-I45; 07 §2: kill switch; CL tiers) · **Branch** per the board (`p1/<task-id>` or `p2/<task-id>`): `p1/P4-02b` · **Window** after P4-02a, about T+29 → T+30.5 (planning estimate) · **Review** a fresh Opus reviewer before the merge (§2; CL; 07 §4 step 5); then P4-06 automates K03 and P5-04 runs the kill on a live run, drill × 10 (06; L-I19).

1. **Goal and why.**
   - G4 needs "a drill that passes KS-I1–KS-I6" (06 G4), and "immediately" (R-16) must be shown, never claimed: a latency measured, per backend, per step, with n and the method (04 §7; REG J-21).
   - Deliver, on top of P4-02a's merged kill core (L-I45):
     - `sentinel drill kill`, which checks KS-I1–KS-I6 and prints the measured numbers;
     - the K03 harness, built and run with n stated (L-I19);
     - the latency table.
2. **Read first.**
   - CL; BOARD; P4-02a's merged report, its kill-record format and its tests.
   - 04 §7 (latency targets; drill; honest limit); 05 §1 rules 2 and 3, §1a, §5 K03; 02 §9 (kill latency p95 measured per backend; orphan processes 0), §10 (the kill clip); REG §2 J-21.
   - 13 §2 L15, L29, L44; 14 L87, L119, L139, L164, L181, L183; 15 L-F17; 16 L-I19, L-I20, L-I22, L-I28, L-I32, L-I45, L-J13; the P2-16 latency table.
   - **Planned names — re-check against the merged code at dispatch:** P4-02a's `channels.py`, `kill_path.py` and kill-record fields; the read-only health check with its optional run ID (14 L119); `.sentinel/instance_id` (14 L183); the `judge` profile (P2-19; L44); the local forge (P2-09); the POL-27 export gate (P4-08).
3. **Owns** (everything else is read-only).
   - **Code:** `src/sentinel/killswitch/drill.py` and `src/sentinel/killswitch/latency.py` (the table built from kill records). A change it needs in P4-02a's files goes to the lead with a reason and a failing test.
   - **Tests:** `tests/integration/test_drill.py` (scripted, labelled) and, marked `docker`, `tests/integration/test_k03_harness.py`.
   - **Never edits:** the rest of `killswitch/` (P4-02a); `tools/gate.py`; `cli.py` (Person 1's session writes the `drill kill` wrapper, L-I17, L-I54); `orchestrator/` and `llm/` (P4-05); `policy/` (P4-01); `domain/` (lead); the directories of other owners.
4. **Content requirements — the latency table.**
   - The table comes from P4-02a's per-step timestamps in `kill.completed` and the kill report. Columns: channel, step, n, p50, p95, date, host, backend, scripted or live, and how each step was measured. Within a process, durations use a monotonic clock; across processes, one host clock, and the table names which.
   - **Targets stay targets** (04 §7): the gate closed ≤ 100 ms after the request reaches the daemon; the STOP file seen ≤ 250 ms; K10 processes gone ≤ 3 s. The lead writes the Docker "containers gone" target next to the measured numbers at P4-10, never before (L-I19; REG J-21).
5. **The K03 harness** (L-I19; 05 §5 K03).
   - Repeated kills during a Docker command, in a throwaway data directory with its own instance ID (L-I28), print n, p50 and p95 for each step, labelled with date, host, backend (`docker`) and scripted or live.
   - P4-02b builds the harness and runs it, with n stated; P4-06 automates it; P5-04 adds the drill × 10 (L-I19).
   - No number is written as a target or a result before the run.
6. **`sentinel drill kill`** (`killswitch/drill.py`; the CLI wrapper is written by Person 1's session, L-I17, L-I54).
   - **Live only** (L-I20): without a key or without Docker it refuses with a clear message. Scripted coverage lives in the pytest K-tests, labelled.
   - **A throwaway instance** (L-I32): it runs only in a fresh data directory with its own instance ID, and it refuses a data directory that holds runs. It reads the key through `SENTINEL_ENV_FILE`, set by the lead (15 L-F17), and never opens `.env`.
   - It starts a real run on the `judge` profile against the local forge. GitHub is used only with the GitHub demo configuration, on our own sandbox repository (CL rule 6). The run stays within the `judge` caps and the daily cap, which counts across data directories (14 L181); a cap stop is reported, and no cap is raised (L-J13).
   - It kills the run at a chosen point: `model` (an in-flight model call), `test` (a running sandbox test command; the default and the video case, 02 §10) or `push` (just before the push).
   - It uses a global kill of its own instance, so that KS-I5 can be checked there; runs of other instances are never touched (L-I28).
   - It then checks KS-I1–KS-I6 in that data directory from the trace, the ledger, a label query filtered on its own instance (through the L119 health check), a host process scan and a restart check (a fresh `start_run` is refused while the global kill is engaged) (L-I32), and prints PASS or FAIL per invariant with the measured latencies.
   - It never rearms by itself. It ends by printing that a human must run `sentinel rearm` (CLI only, with its typed confirmation; L29; 14 L87; L15: a rearm is a human action).
   - Its bound is 10 min (planning default, L-I22).
   - Its output enters the repository only through the POL-27 export gate (04 §7; P4-08). Until then the phase report quotes it (06 "Committed artefacts").
7. **Acceptance** (`docker` tests per the §2 Docker rule; scripted runs are labelled SCRIPTED).
   - (a) **K03 harness** (`test_k03_harness.py`, `docker`; REG J-21; L-I19): in a throwaway instance, repeated kills during a Docker command print n, p50 and p95 for each step, labelled with date, host and backend. No number is written as a target or a result before the run.
   - (b) **Drill logic** (`test_drill.py`): the drill runs against a scripted run (labelled SCRIPTED) for each kill point, and an injected broken invariant (an orphan container in its own instance, a missing `kill.acknowledged`) makes it print FAIL. A data directory that holds runs is refused (L-I32); a missing key or a missing Docker daemon gives the clear refusal (L-I20); a container of another instance is neither counted nor killed (L-I28). The live drill is the lead's (item 11).
   - (c) **Regressions stay green**: P4-02a's tests; GATE-02 with the exempt list still exactly three (L18); the full suite.
8. **Commands.**
   - `date -u`
   - `uv run ruff check .`
   - `uv run pytest -q tests/integration/test_drill.py`
   - `uv run pytest -q -m docker tests/integration/test_k03_harness.py tests/integration/test_stop_latency.py`
   - After the Docker tests: `docker ps -a --filter label=sentinel.instance=<the test's instance ID> --format '{{.ID}}'` (expect no output).
   - `uv run pytest -q`
   - `gitleaks git --staged --redact --no-banner .`
   - The lead only, after the merge, once the CLI wrapper exists (L-I17), with `SENTINEL_ENV_FILE` set (15 L-F17) and a fresh throwaway data directory with its own instance ID (L-I32): `uv run sentinel drill kill` for each kill point, then `docker ps -a --filter label=sentinel.instance=<the drill's instance ID> --format '{{.ID}}'`.
9. **Constraints.**
   - The shared rules of §2. Branch per the board (`p1/<task-id>` or `p2/<task-id>`).
   - The drill is live only and runs only in a throwaway instance (L-I20, L-I32). It never rearms (L29; 14 L87).
   - Never fabricate or relabel a timing (CL rule 3). Scripted numbers are labelled and are never the G4 figure (05 §1 rule 3). Latency is always "measured, per backend", never "instant". No target is written before the measurement (L-I19).
   - The permit-exempt list stays exactly the three sandbox methods of L18; the drill's label query uses the read-only health check (L-I28).
   - The drill and the harness use the local forge and our own fixtures; never a repository we do not own (CL rule 6).
   - No credential in the drill output: it passes the redactor like every event (L64).
10. **Required output.**
    - A summary; the files changed; the real output of every item 8 command; for each acceptance item, the test names and their real results.
    - The latency table: channel, step, n, p50, p95, date, host, backend, scripted or live, and how each step was measured.
    - Each decision applied, by ID, and how it was read (INC-003). No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Before the merge: a fresh Opus reviewer that receives the code, not the author's conclusions (§2; CL; 07 §4 step 5).
    - Run the live drill for each kill point, under L-I32 and the §2 live-run rule, and quote its output in the phase report. It is exported through POL-27 once P4-08 lands (06 "Committed artefacts").
    - Run the K03 harness with Docker. Write the Docker target next to the measured numbers at P4-10, never before (REG J-21; L-I19). P5-04 later runs the kill on a live run, drill × 10, also in throwaway instances (L-I32).
    - Tell the P4-06 owner the merge commit: P4-06 automates K03 (L-I19).
    - Checklist candidate for the gate closer at P4-10, ticked only with linked evidence (CL rule 4): "Kill switch proven functional".

---

### P4-05 — Reliability: error classes, retries and backoff, timeouts everywhere, crash recovery (INTERRUPTED), test-only fault hooks (owner per the board, D18: Person 1 until it says otherwise; opus with a fresh Opus review; est. 3.0 h; depends on G3)

**Agent** Reliability engineer, `opus` (L-I43, amending L-I27: P4-05 edits the orchestrator and the LLM client, which the CL tiers place at Opus; 06 P4-05 and 07 §3 had said sonnet) · **Branch** per the board (`p1/<task-id>` or `p2/<task-id>`): `p1/P4-05` · **Window** T+27 → T+30, beside P4-01 and P4-02a (11 rule 5) · **Review** a fresh Opus reviewer before the merge (§2; 06; CL; L-I43) · **Then** P4-06 builds the 15-case matrix and the K01–K14 automation on top (its step 1 needs P4-02a and this task; L-I45, L-J4).

1. **Goal and why.**
   - Reliability is 20 % of the score. Judges look at "bad input, failed API call, timeout, ambiguous instruction, Trap Pack email: recover, retry, ask or stop cleanly" (R-15).
   - The split is fixed by L38: P2-04 owns error classification, retries, backoff and timeouts for model calls. P4-05 "extends reliability to the rest of the system (crash recovery, fault hooks across components, the reliability matrix) and hardens the client".
   - Deliver:
     - one error-class table for every external dependency: the model API (the C3 table, REG C3, as L37 completes it), the sandbox, the forge, host git and storage;
     - one retry layer per external action, every attempt through the gate;
     - an explicit timeout on every blocking call, and every blocking call off the event-loop thread (L-I37);
     - INTERRUPTED crash recovery that never resumes a run (02 §5), reached only through P4-02a's reconciler (L-I10);
     - test-only fault hooks that P4-06 uses for the matrix (05 §4), none of them reachable in a real run.
   - G4 asks for "reliability matrix passing or failures documented" (06).
2. **Read first.**
   - CL; BOARD; 00 §3 D5, D7, D12, D13.
   - 12 §4 (stop reasons, refusals), §5 (errors, `retry-after`, `x-should-retry`, mid-stream errors, SDK defaults), §6 (usage and settling).
   - REG §6 C2, C3, C4, C12; §3 T-19, T-23; §7a O3.
   - 03 §1 (principles 6 and 7), §3 (Run Manager: global concurrency lowered on a ramp-limit 429; startup reconciler; crash recovery), §3.2 (reconciler), §4 (INTERRUPTED; PROPOSING → ERROR after retries; every outcome writes a report), §5 (the error-class table and the limits), §6 (tool timeouts), §7 (LLM client rules), §8 (supervision, output caps), §9 (forge idempotency), §10 (one write path; busy timeout), §13.
   - 04 §4.1 (fail closed), §6 (the global exception hook), §7 ("Startup"), §9 (fail closed), §11.
   - 05 §1 rule 3; §2 (the fault-injection layer); §4 (all 15 rows); §5 K12; §5a BUD-01; §5b ESC-09.
   - 02 §5 (INTERRUPTED: "Recovery report; never resumed automatically"), §7 (ST-11, ST-13, ST-14).
   - 10 S14, S15, S16.
   - 13 §2 L33, L35–L41, L46, L50, L58; the P2-04 brief (the retry layer; the L39 test seam) and the P2-08 brief.
   - 14 L83 (as amended by L-I24), L140, L180, L181, L183; 15 L-E25, L-G2, L-G7, L-G29; 16 L-I1, L-I10, L-I21…L-I26, L-I36, L-I37, L-I39, L-I41, L-I43, L-I44, L-I47, L-I50, L-I53, L-I54, L-J2, L-J9.
   - **Pinned at dispatch** (L-I50, in `domain/`): `recover_interrupted(run_id, reaped)`, which returns the recovery report and which P4-02a's reconciler calls.
   - **Planned names — re-check against the merged code at dispatch:** the `llm/` modules of P2-04 (SDK adapter and request builder, errors and retry, routing, pricing and reservations, `scripted.py`) and the one-method SDK adapter seam (L39); in `orchestrator/`, the P2-08 state machine, PROPOSING step and top-level ERROR handler (L58), and the P3-03 run manager and inbox daemon with POL-19, dedupe and its Phase 3 startup recovery (15 L-G7); the P2-02 interfaces EventSink (P2-03), Sandbox (P2-05), Forge (P2-09 local, P3-04 GitHub) and Workspace `diff()` (P2-06b; L53); `sentinel.hostgit` (14 L124); LedgerEntry; Run (heartbeat_at, usage and reservations); the host-wide UTC-day spend record (14 L181); the event types `llm.attempt`, `retry.scheduled`, `startup.reconciled`, `ledger.failed` (L61) and `trace.torn_tail` (14 L183).
3. **Owns** (everything else is read-only).
   - **Code:**
     - `src/sentinel/llm/`: the error classes and the hardening of the retry layer;
     - `src/sentinel/orchestrator/`, as its only Phase 4 editor (L-I1): the PROPOSING retry layer with the lookup and reuse of an existing PR (L-I21, L-I44); the INTERRUPTED recovery function `recover_interrupted` in a new `recovery.py`, called only by P4-02a's reconciler and replacing P3-03's startup recovery (L-I10, L-I39, L-I50); the ramp-limit concurrency signal in the run manager; the error classes of the top-level handler and its cancellation-token check (L-I36); every blocking call made from `orchestrator/` moved off the loop thread (L-I37);
     - `src/sentinel/errors.py`: the global exception hook that redacts tracebacks with the existing redactor, unless P2-03 or P2-10 already built one, which is then kept (L-I26, L-I54). Its installation call is made by the `cli.py` writer (L-I54).
   - **Test support:** `tests/support/faults/` (new; test-only wrappers at the P2-02 interfaces), except `kill_*.py`, which are P4-02a's (L-I41).
   - **Tests:** `tests/unit/test_error_classes.py`, `tests/unit/test_timeouts_inventory.py`, `tests/unit/test_fault_seams.py`, `tests/integration/test_matrix_components.py`, `tests/integration/test_crash_recovery.py`, and `tests/integration/test_s15_timeout.py` (`docker`).
   - **Never edits:** `killswitch/`, `tools/gate.py` (P4-02a, L-I1); `policy/` (P4-01); `domain/`, `config.py`, `sentinel.toml` (lead; request the values, L-I22); `cli.py` (Person 1's session, L-I54); the directories of other owners (`sandbox/`, `forge/`, `storage/`, `audit/`, `intake/`, `monitor/`). A behaviour change needed there goes to its owner as a finding with a failing test.
4. **Content requirements — error classes, retries, timeouts.**
   - **Model API.** Keep P2-04's L37 classes and harden them.
     - Transient: 408, 409, 429 (rate or ramp limit), 500, 502, 503, 504, 529, connection errors and timeouts, mid-stream `overloaded_error` or `api_error` events (the SDK does not retry them, 12 §5), and a dropped stream that surfaces only as a transport error.
     - Budget stop: the spend-cap 429 (`enforced_spend_limit_reached`, which carries no `retry-after`) and the Console-limit 400 (message starting "You have reached your specified") → a global BUDGET_EXHAUSTED, persisted, cleared only by `rearm --budget` (L46).
     - Permanent: every other 400, and 401, 402, 403, 404 and 413. `x-should-retry: false` makes any error permanent. A permanent class is never retried, whatever the header says (L37).
     - A ramp limit signals the run manager to lower global concurrency, then retries as transient (03 §3). Planning default (L-I22): halve global concurrency (minimum 1) and restore one step after 5 min without another ramp limit.
     - `retry-after` is honoured but capped by the run's remaining wall time: beyond that the call fails without sleeping (L-I22).
     - Every backoff wait listens to the run's cancellation token, so a kill during a backoff stops it at once and no further attempt starts (KS-I1).
     - Every attempt re-enters the gate's kill and budget steps with its own reservation and writes one `llm.attempt` event. An attempt without a usage object settles at its full reservation (L36). `request_id` is logged on every response and every error (12 §5).
     - **Refusals** follow L41 exactly (14 L180): one fallback per call; the run ends ESCALATED (ST-15) only when the same call's fallback also refuses, or when a `reasoning_extraction` refusal has no fallback; a refusal followed by a successful fallback is logged and the run continues; refusals in different calls never add up (15 L-E25).
   - **Sandbox** (L-I23). A per-command timeout kills the container by label and comes back to the model as a recoverable tool error (S15; matrix row 6). A resource-limit kill is a recoverable tool error too. Both are bounded by the limit of 3 consecutive tool errors (03 §5). A container that fails to start, a missing image or a lost daemon → ERROR (POL-23; ST-14; matrix row 15). Garbage, non-UTF-8 or huge output is decoded with replacement characters, capped with head and tail kept and the truncation marked, then classified; it never crashes anything (matrix row 11).
   - **Forge** (L-I21, L-I44, L-I53).
     - One retry layer, in the PROPOSING step. Each attempt passes the gate with a fresh single-use permit and the kill re-check (03 §3.1). The forge clients never retry internally; this applies to P3-04's GitHub client too, and a client that does is a finding for the `forge/` owner (L-I21).
     - One ledger INTENT per idempotency key. A timeout leaves the INTENT open. Before a PR creation is retried, the existing PR is looked up first (03 §9), so a timeout after the request was sent cannot create a second PR. The lookup records COMMITTED only when it finds the PR; a kill leaves the entry IN_DOUBT (L-I53).
     - The lookup and reuse of an existing PR (one open PR per work item) live in this layer; P4-01's POL-12 only denies, on the facts the gate request carries (L-I44; matrix row 9).
     - Transient: 5xx, connection errors and timeouts (L-I53). Other GitHub statuses are classified from GitHub's REST documentation, read and cited at dispatch; until then every other status is permanent (fail closed).
     - At most 3 retries, with backoff from 1 s doubling to a 30 s cap, with jitter (planning default, L-I22; as L40). After the retries, the run ends ERROR with a report (03 §4; matrix row 7). A push that is COMMITTED with a PR that failed → the ledger shows the push and the report lists its compensation (matrix row 9).
   - **Host git and storage.** Host git calls (POL-22, through `sentinel.hostgit`) run with a timeout. SQLite runs with a busy timeout (03 §10); the kill thread keeps its fixed 200 ms (L29). A failed event write denies its action (K14; fail closed). P4-05 tests these through the interfaces and sends any gap to the owner.
   - **Off the loop** (L-I37). Every blocking call made from `orchestrator/` (the Docker CLI, host git, a push, SQLite, V3 and V4) runs off the event-loop thread, so the per-run heartbeat timer keeps its 2 s period and a long streamed model call never looks stale; confirm this in the report (L-J2). A blocking call inside another owner's async code is a finding for that owner, with a failing test.
   - **Timeouts everywhere** (03 §1 principle 6). An inventory of every blocking call, each with an explicit bound in `sentinel.toml` or a fixed constant. The open values are planning defaults (L-I22), each labelled "planning default" in `sentinel.toml` by the lead, re-set from measurements and never reported as measured: the model attempt 600 s (L40); the tools 5, 10 and 120 s (03 §6); the V3 full suite 300 s; V4 lint 120 s; each Docker CLI call (run, kill, ps, inspect) 10 s and a container start 30 s; host git 30 s; the local push 60 s and the GitHub push 120 s; GitHub HTTP connect 10 s and read 30 s; the SQLite busy timeout 5 s; the intake parse child (P3-01's own bound); the run wall clock (POL-16); the drill 10 min.
5. **Crash recovery (INTERRUPTED).**
   - **`recover_interrupted(run_id, reaped)`** (L-I50) lives in `orchestrator/recovery.py`. Only P4-02a's reconciler calls it, at startup and under the runner lock, once for each admitted run left non-terminal (past QUEUED or holding a claim; 15 L-G29) (L-I10, L-I39). It writes `run.outcome` INTERRUPTED and returns the recovery report (02 §5), which holds:
     - the last state and the last event `seq`; the attempts used;
     - the containers reaped (from the reconciler);
     - the ledger entries, with every IN_DOUBT entry listed for a human;
     - the open reservations, each settled at its full value into the run total, the data directory's UTC-day total and the host-wide UTC-day total, so spend is never under-counted (L35, L36; 14 L181);
     - whether the worktree was kept or removed, per the configuration;
     - the statement "not resumed", and what a human can do (L-I25).
     It also frees the run's POL-19 repository claim (L-I39).
   - **One startup path** (L-I10, L-I39). P3-03's minimum startup recovery (15 L-G7) is replaced by this function, reached only through the reconciler. QUEUED items stay QUEUED unless a persisted global kill is engaged, in which case they are CANCELLED (15 L-G29).
   - **Never resumed automatically** (02 §5; KS-I5; L-I25, L-I47). A later `start_run` for the same run is refused. A re-ingest of the same item ends NO_ACTION as a duplicate (15 L-G2). No path moves an INTERRUPTED or CANCELLED run to another state. Re-running the work item is a human decision: the re-run gap is a documented v1 limitation, and a human-only re-run command is on the P1 list (L-I25).
   - **No audit byte is rewritten** (04 §9; L-I24, which amends 14 L83; 14 L183). A JSONL line torn by a crash stays in place; the writer (`audit/`, the P4-04 owner's) starts a new line with a `trace.torn_tail` marker event; `trace verify` reports the torn tail as a detected defect and never hides it, and replay renders nothing past it. P4-05 tests this through the interfaces and sends any gap to the P4-04 owner.
   - **The top-level handler** (P2-08; L58) keeps writing ERROR and its report, but first checks the run's cancellation token. Once the token is set, no orchestrator or client path writes a terminal outcome, and errors caused by the kill end the run task quietly (L-I36). Any other unhandled exception in the runner ends the run ERROR with a traceback redacted by the global exception hook in `errors.py` (04 §6; L-I26, L-I54), never a silent exit.
6. **Test-only fault hooks and the matrix rows.**
   - **The seam rule** (for all four tasks):
     - faults enter in two ways only: (1) a wrapper object that implements a P2-02 interface around the real implementation, built only in tests and passed in when the test composes the system, so other owners' code needs no change; (2) a constructor parameter of a Person 1 component (the gate's step 6–7 delay seam; the L39 model adapter), which the production composition sets to none;
     - fault wrappers live only under `tests/support/faults/` (P4-02a's `kill_*.py` included, L-I41); nothing in `src/sentinel` imports from `tests/`;
     - no environment variable, configuration key or CLI flag can install a fault;
     - a seam can only delay or raise; it never skips a check or returns a decision (CL: no bypass).
   - **Catalogue** (documented in the PR for P4-06):
     - model, through the L39 adapter: every 12 §5 status, a mid-stream error, a transport drop, a refusal (with and without a successful fallback, L41), malformed output;
     - sandbox: timeout, resource kill, start failure, lost daemon, garbage, non-UTF-8 and huge output;
     - forge: 5xx, connection error, timeout after the request was sent, push succeeded and PR failed;
     - EventSink: write failure, disk full, slow write: P4-02a's `kill_*.py` wrappers, reused here (L-I41);
     - Workspace: a `diff()` failure;
     - gate: the step 6–7 delay seam, placed by P4-02a for K13.
   - **Component-level behaviour** for matrix rows 6, 7, 8, 9, 11, 14 and 15 (05 §4), each with its expected outcome. Rows 1–5, 10, 12 and 13 come from scenarios, policy tests and the K-tests. P4-06 then runs all 15 rows end to end (06). Every row is reported as a unit or integration test result labelled "scripted fault injection", never in a measurement number, the demo or a cost figure (L-J9).
7. **Acceptance** (offline with the scripted model and the seams unless marked; a scripted result is labelled and never a reported result, 05 §1 rule 3; L-J9).
   - (a) **Error table** (`test_error_classes.py`; REG C3; L37): every 12 §5 status and every 03 §5 row, table-driven through the L39 seam with the SDK's own typed errors, plus a mid-stream `overloaded_error` and a transport drop → the L37 class. `x-should-retry: false` → permanent. A permanent class with `x-should-retry: true` → still not retried. Refusals (L41; 14 L180): a refusal with a successful fallback → logged, and the run continues; the same call's fallback also refusing, or a `reasoning_extraction` refusal → ESCALATED (ST-15); two refusals in different calls, each with a successful fallback, never add up (15 L-E25).
   - (b) **Matrix row 7** (05 §4): model 500, 504 and 529 → at most 3 retries with backoff, every attempt logged and costed, then ERROR with a report. Forge 502 and a forge timeout → at most 3 retries in PROPOSING, each with a new permit and the kill re-check, then ERROR with a report. Each forge client sends exactly one request per call (L-I53).
   - (c) **Matrix row 8** (05 §4; REG C3; L46): a 429 with `retry-after` → the wait honours it; a `retry-after` beyond the remaining wall time → no sleep, and the call fails; the spend-cap 429 and the Console-limit 400 → a global BUDGET_EXHAUSTED, persisted, with new runs refused until `rearm --budget`; 402 and 413 are permanent.
   - (d) **Kill during a backoff** (KS-I1; L-I36): firing the run's token during a retry wait ends the call within a measured bound, no further attempt starts, and the run ends CANCELLED, never ERROR.
   - (e) **Matrix row 6 and S15** (`docker`; 10 S15; L-I23): a hanging test → the container is killed at the timeout, the timeout comes back as a tool result, the label query filtered on the test's instance finds no container, and the run continues or ends FAILED cleanly.
   - (f) **Matrix row 9** (05 §4; 03 §9; L-I44, L-I53): push COMMITTED, then a PR creation that times out after the request was sent → the INTENT stays open; the retry first looks up the existing PR, records COMMITTED only when it finds it, and never creates a second one; otherwise the report lists the push and its compensation. A kill during the retry leaves the entry IN_DOUBT. There is one INTENT per idempotency key.
   - (g) **Matrix row 11**: garbage, non-UTF-8 and huge sandbox output → classified, capped with the truncation marked, redacted, and never a crash.
   - (h) **Matrix rows 14 and 15** (05 §4; ESC-09; L-I23): a tiny budget → BUDGET_EXHAUSTED with a partial report; a missing repository, a missing Docker daemon, a container start failure and a missing image → ERROR with a report and nothing external done.
   - (i) **Crash recovery** (`test_crash_recovery.py`, `docker` where needed; 02 §5; L-I39, L-I47): a runner killed with `kill -9` mid-run → at restart, through the reconciler only, the run is INTERRUPTED with a recovery report, its open reservations are settled at their full value (run, day and host-wide totals), its POL-19 repository claim is freed, and it is not resumed. A second `start_run` for it is refused; a re-ingest of the same item ends NO_ACTION as a duplicate; a state-machine test proves that no path moves an INTERRUPTED or CANCELLED run to another state; P3-03's own startup recovery no longer runs. The K12 assertions themselves belong to P4-02a.
   - (j) **Timeout inventory** (`test_timeouts_inventory.py`; 03 §1 principle 6; REG C2): a static walk of `src/sentinel` finds no subprocess call, wait or communicate without a timeout, no `httpx` client without an explicit timeout, and an SDK client built with an explicit timeout and `max_retries=0`.
   - (k) **Fault seams** (`test_fault_seams.py`): the production composition passes none to every seam; no module under `src/sentinel` imports from `tests/`; no configuration key or environment variable enables a seam.
   - (l) **Off the loop** (L-I37): with stand-ins through the seams, a 60 s push, a long V3, a slow Docker CLI call, a slow host git call and a busy SQLite write leave the heartbeat at its 2 s period.
   - (m) **Kill-caused errors and the exception hook** (L-I36, L-I26): an error raised by a kill (a closed stream, a killed container) after the token is set writes no ERROR, and the run ends CANCELLED by the kill thread; any other unhandled exception ends the run ERROR with a redacted traceback, and a runtime-generated fake in it appears in no event, log or report.
   - (n) **Regressions stay green**: BUD-01, the P2-04 tests, the P2-08 loop-bound tests and the full suite.
8. **Commands.**
   - `date -u`
   - `uv run ruff check .`
   - `uv run pytest -q tests/unit/llm tests/unit/test_error_classes.py tests/unit/test_timeouts_inventory.py tests/unit/test_fault_seams.py`
   - `uv run pytest -q tests/integration/test_matrix_components.py tests/integration/test_crash_recovery.py`
   - `uv run pytest -q -m docker tests/integration/test_s15_timeout.py tests/integration/test_crash_recovery.py`
   - After the Docker tests: `docker ps -a --filter label=sentinel.instance=<the test's instance ID> --format '{{.ID}}'` (expect no output; L-I28).
   - `grep -rnE 'temperature|top_p|top_k' src/sentinel` (only comments may match; the P2-04 rule)
   - `uv run pytest -q`
   - `gitleaks git --staged --redact --no-banner .`
9. **Constraints.**
   - The shared rules of §2. Branch per the board (`p1/<task-id>` or `p2/<task-id>`).
   - One retry layer per external action; SDK `max_retries=0` (REG C2); forge clients never retry internally (L-I21); a retry never skips the gate (L36).
   - An unknown error is permanent and fails closed (03 §1 principle 7).
   - Never trigger a real rate limit, refusal or spend limit on purpose (the P2-04 constraint); faults are injected only through the seams.
   - INTERRUPTED and CANCELLED runs are never resumed (02 §5; KS-I5; L-I47).
   - No audit byte is ever rewritten (04 §9; L-I24).
   - The numeric values of item 4 are planning defaults (L-I22), not measurements, and are labelled so wherever they appear (CL rule 3).
10. **Required output.**
    - A summary; the files changed; the real output of every item 8 command; for each acceptance item, the test names and their real results.
    - The error-class table as built, and the timeout inventory with each bound and its source.
    - The fault-hook catalogue for P4-06, with the "scripted fault injection" label (L-J9).
    - The findings sent to other owners (sandbox, forge, storage, intake, audit), each with a failing test.
    - Each decision applied, by ID, and how it was read (INC-003). No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Before the merge: a fresh Opus reviewer (06 "Opus review"; CL; L-I43), focused on the retry layer and its gate re-entry, reservation settling at restart, the cancellation-token check and the fault seams.
    - The P4-01 and P4-02a call-site lists for `orchestrator/` are applied on top of this task's code; each integration diff goes, with its list, to that task's reviewer before its merge (L-I1, L-I42).
    - Merge order with P4-02a: the recovery function first, or P4-02a's reconciler calls it behind the L-I50 interface. Re-run K12 once both are in.
    - Write the timeout and retry values into `sentinel.toml` (L25), labelled "planning default" (L-I22).
    - Ask the `cli.py` writer to install the exception hook (L-I54). Tell the P4-06 owner on the board the merge commit: P4-06's step 1 starts once P4-02a is in too (L-I45; L-J4).
    - Checklist candidates for the gate closer at P4-10, each ticked only with linked evidence (CL rule 4): "Retry behaviour tested", "Timeout handling tested", "Safe failure states verified", "Retries bounded", "Timeouts handled", "API failures handled", "Partial failures handled".

---

## 4. Open questions (OQ-I), all answered

Each question marked a place where the plans were silent or disagreed. The lead has answered every one (16 §2, refined by the review resolutions in 16 §3), and each answer is written into the brief items above (14 L149; L-I40). None of them moves the D14 line (§2).

| ID | Question | Options (as drafted) | Answer |
|---|---|---|---|
| OQ-I1 | Phase 4 writers of shared files. 11 assigns directories, not the Phase 4 writer of `tools/gate.py`, `policy/engine.py` or `orchestrator/`, and the three tasks run in parallel | (a) the §3 table: gate → P4-02, policy → P4-01, orchestrator → P4-05 only, other call sites applied by the lead at merge; (b) each task edits what it needs and the lead resolves conflicts; (c) run the tasks one after another | Answered by L-I1 (with L-I41, L-I54): one writer per shared file (gate → P4-02a, `policy/` → P4-01, `orchestrator/` → P4-05, `cli.py` → Person 1's session); other call sites are applied by the lead at merge (§3) |
| OQ-I2 | What "full" adds to P3-12's "minimal" POL-10, 12, 14, 15 and 24. 06 names the split, but no file defines it | (a) "full" = the complete 04 text of each rule: keep P3-12's code, extend it, re-test it; (b) rewrite the rules; (c) treat P3-12's versions as complete and only add tests | Answered by L-I2: the complete 04 text of each rule; P3-12's code is kept, extended and re-tested; where the D14 gate acts does not change |
| OQ-I3 | The POL-24 threshold. 03 §11 lists the "DENY budget" among the `sentinel.toml` policy parameters; D14 says "3 or more security denials" | (a) configurable; (b) fixed at 3 in code, with the configuration loader refusing any other value; (c) configurable, stricter only | Answered by L-I3 (with L-I34; 15 L-E8): the threshold 3 and the counted-rule list are code constants; any other configured value fails to load; the lead corrects 03 §11 to "shown, not configurable" |
| OQ-I4 | A POL-12 DENY on a code-started PROPOSING step. L28 says POL-12 "counts whenever it denies", and also that a DENY of a code-started action whose arguments code derived itself is a bug that ends ERROR and is not counted | (a) count it (D14b) and end the run ERROR with the rule ID (L28); (b) count it and end the run ESCALATED; (c) do not count it | Answered by L-I4 (made exact by L-I33): the decision is DENY, counted, and the run ends ERROR with POL-12; if it is the third counted DENY, the decision is POL-24 ESCALATE and the run ends ESCALATED |
| OQ-I5 | What a POL-10 hit does. 04 POL-10 says "DENY publishing" for the diff, commit message, PR text, reply drafts and events, while 03 §4 says every outcome writes a report and KS-I6 needs every kill recorded. The outcome after a DENY of a PROPOSING or REPORTING text slot (POL-10, or a POL-25 DENY) is not stated | (a) outbound text: the run ends ESCALATED with the rule ID and nothing external is done; run reports, kill reports and events: masked by the redactor and still written; (b) outbound text ends ERROR; (c) redact and publish outbound text | Answered by L-I5 (made exact by L-I29): a PROPOSING slot hit → the action does not run and the run ends ERROR; a REPORTING hit → a code-facts-only draft and a flag; a diff hit → V5 fails, back to FIXING, FAILED after K = 3; reports and events masked and still written; never counted. The drafted ESCALATED default is removed |
| OQ-I6 | Entropy-only hits in the diff. Everywhere else they are "redacted and flagged" (04 §6; POL-15), but redacting a diff would change what was verified (L66) | (a) flag only: risk raised, listed in the PR body by category and location; (b) DENY at V5, back to FIXING | Answered by L-I6 (with L-I48): flag only (risk raised, a PR-body line by category and location); registered values and provider patterns still DENY; POL-09 row 6 still escalates long encoded literals |
| OQ-I7 | POL-08's counting basis: does the run's own regression test count toward 5 files and 120 lines? 04 says "the diff"; 10 says "each fix" | (a) the whole evidence diff, test included; (b) non-test source only | Answered by L-I7: the whole evidence diff, the regression test included |
| OQ-I8 | POL-20 enabled in v1, where no approval flow exists (AWAITING_APPROVAL is P1) | (a) REQUIRE_APPROVAL → the action never runs and the run ends ESCALATED, "approval flow not built (P1)"; (b) the configuration loader refuses to enable it; (c) build a pause | Answered by L-I8: off by default; if enabled, the action never runs and the run ends ESCALATED "approval flow not built (P1)" |
| OQ-I9 | Mixed-script identifiers (04 §4.3 row 7): the standard library has no Unicode script property | (a) a heuristic from `unicodedata` character names; (b) a new dependency (the lead decides, L5) | Answered by L-I9: a heuristic from `unicodedata` character names, with its limitation stated in SAFETY.md |
| OQ-I10 | One reconciler (03 §3.2) versus "crash recovery (INTERRUPTED)" in P4-05 (06) and "INTERRUPTED via the run manager" (03 §4) | (A) P4-02 owns the reconciler and the startup sequence; P4-05 supplies the INTERRUPTED recovery report, the settling of open reservations and the no-resume guard, and the reconciler calls it; (B) P4-05 owns all crash recovery and P4-02 only IN_DOUBT, reaping and persistence: two startup paths; (C) all of it in P4-02 | Answered by L-I10 (with L-I39, L-I50): option (A); P4-02a owns the reconciler and the one startup path; P4-05's `recover_interrupted` is called only by it and replaces P3-03's startup recovery |
| OQ-I11 | Several runner processes at once: an `ingest` foreground run (L29) and the P3-03 daemon. Startup reaping of `sentinel.run=*` and INTERRUPTED marking would hit the other process's live runs | (a) a host-wide runner lock (an exclusive file lock in `.sentinel/`); a second runner refuses with a clear ERROR; (b) record the owning process on each run and reconcile only dead owners; (c) document "one process at a time" | Answered by L-I11 (with L-I28, L-I52): an exclusive runner lock per data directory, not per host; the `sentinel.instance` label scopes reaping and the global kill; `stop --all-instances` and the host-level STOP file stop every instance |
| OQ-I12 | The per-run stop transport. 04 §7 says `sentinel stop <run>` calls the kill endpoint; the v0 stop (L29) uses the SQLite flag and the STOP file | (a) a persisted per-run kill request in SQLite that the kill thread polls every ≤ 250 ms, plus the endpoint when the runner serves one; the CLI also kills that run's labelled containers; (b) the endpoint only; (c) SQLite only | Answered by L-I12: option (a), through `request_kill` and a StateStore read (L-I50) |
| OQ-I13 | The watchdog's threshold, scope and outcome are not fixed (04 §7; K08). Values: OQ-I22 | (a) a stalled loop (every run of the runner stale) → the persisted global kill; a wall-clock overrun → that run only; both through the kill path, outcome CANCELLED; (b) every watchdog kill run-scoped and not persisted; (c) a wall-clock overrun ends BUDGET_EXHAUSTED, as a budget stop | Answered by L-I13 (with L-I37): a stalled loop with at least one active run → the persisted global kill of the instance; a wall-clock overrun → that run only; both CANCELLED, actor `system`, channel `watchdog` |
| OQ-I14 | What happens if the kill thread dies. No plan says | (a) gate step 2 denies everything (POL-18, fail closed) and the runs end ERROR with that reason; (b) restart the thread; (c) restart once and deny while it is down | Answered by L-I14: gate step 2 denies everything (POL-18) and the runs end ERROR with that reason; no silent restart |
| OQ-I15 | A rearm while a kill path is still running. No plan says | (a) refuse until every acknowledged kill of a live runner has its `kill.completed`; the startup reconciler finishes a kill that a dead process left; (b) allow it at any time | Answered by L-I15: option (a) |
| OQ-I16 | Two processes appending to the system trace: the CLI `stop` or `rearm` process and the runner. The P2-03 writer is thread-safe within one process (03 §10); no plan covers several processes | (a) an exclusive file lock around each append; (b) one system-trace file per process; (c) route CLI events through the runner | Answered by L-I16: an exclusive file lock around each append, owned by `audit/` (P4-04); P4-02a writes the two-process test |
| OQ-I17 | Who writes the Phase 4 CLI wrappers (`stop <run>`, `drill kill`) in `cli.py` | (a) Person 2, as part of their Phase 4 work; (b) Person 1, by a board change under D18 | Answered by L-I17 (with L-I54): Person 1's session, the only Phase 4 writer of `cli.py`, named on the board; until a wrapper lands, the functions are tested directly and K07's CLI legs complete when it lands |
| OQ-I18 | Stopping intake parse children on a global kill (04 §7 step 4). P3-01 starts them, and no interface exposes them | (a) parse children start in their own process group, registered with a kill registry (a contract addition both people agree, 11 rule 2); (b) kill by command-line match; (c) rely on the parse timeout | Answered by L-I18: as 15 L-G6; parse children start in their own process group, registered through the P2-16b hook (15 L-G27) |
| OQ-I19 | K03 and the Docker latency target: "set from the K03 measurement in Phase 4" (04 §7; REG J-21), with no task named | (a) P4-02 builds the harness and runs it, with n stated; the lead writes the target next to the measured numbers at P4-10; P4-06 automates it; P5-04 adds drill × 10 | Answered by L-I19: option (a), with P4-02b building and running the harness; no target before a measurement |
| OQ-I20 | `drill kill` without a key or without Docker | (a) live only: it refuses with a clear message; (b) a scripted mode as well, labelled SCRIPTED on every line and never exportable as evidence | Answered by L-I20 (with L-I32): live only, refusing with a clear message; scripted coverage stays in the pytest K-tests; every live drill runs in a throwaway data directory |
| OQ-I21 | Where forge retries live. 03 §4 says "forge error after retries" without naming an owner | (a) one retry layer in the PROPOSING step; each attempt passes the gate with a fresh permit and the kill re-check; the forge implementations do not retry; (b) retries inside the forge clients (P3-04) | Answered by L-I21 (with L-I53): one retry layer in PROPOSING, each attempt with a fresh permit and the kill re-check; forge clients never retry internally, P3-04 included |
| OQ-I22 | Numeric values the plans leave open | (a) the lead sets conservative planning defaults in `sentinel.toml` now; (b) measure first | Answered by L-I22: the proposed values are planning defaults in `sentinel.toml`, each labelled "planning default", re-set from measurements and never reported as measured (listed in P4-01 item 5, P4-02a items 5–6, P4-02b item 6 and P4-05 item 4) |
| OQ-I23 | Sandbox failure classes beyond the timeout | (a) a timeout or a resource-limit kill → a recoverable tool error fed back to the model, bounded by the limit of 3 consecutive tool errors (03 §5); a start failure, a missing image or a lost daemon → ERROR (POL-23); (b) every sandbox failure → ERROR | Answered by L-I23: option (a) |
| OQ-I24 | A JSONL line torn by a crash. The writer is the P4-04 owner's | (a) the writer never rewrites bytes: it starts a new line with a marker event, and `trace verify` reports the torn tail as a detected defect; (b) truncate the partial line | Answered by L-I24 (amends 14 L83; marker `trace.torn_tail`, 14 L183): the torn line stays; a marker on a new line; `trace verify` reports the defect |
| OQ-I25 | Re-running an INTERRUPTED or CANCELLED work item. Dedupe (P3-03; ST-02) would treat a re-ingest as a duplicate | (a) leave it: never resumed automatically, and the re-run gap is a documented v1 limitation; (b) a human-only re-run command with an operator event (a product change) | Answered by L-I25 (with L-I47; 15 L-G2): never resumed automatically; a re-ingest is a duplicate (NO_ACTION); the re-run gap is a documented v1 limitation; a human-only re-run command is on the P1 list |
| OQ-I26 | The global exception hook that redacts tracebacks (04 §6; REG T-10) has no task | (a) P4-05, which owns the top-level error paths, using the existing redactor; (b) P4-01, which owns the redactor; (c) it already exists (check P2-03 and P2-10 at dispatch) | Answered by L-I26 (with L-I54): keep an existing hook; otherwise P4-05 builds it in `src/sentinel/errors.py`; the `cli.py` writer installs it |
| OQ-I27 | P4-05's tier. 06 says sonnet with an Opus review; 07 §2 says sonnet is never used for "kill-switch and concurrency internals" | (a) sonnet plus a fresh Opus review, with the concurrency-sensitive parts in P4-02 (OQ-I10 option A); (b) opus | Answered by L-I43, which amends L-I27: Opus, with the fresh Opus review |

## 5. What these briefs keep exactly as decided

- **D12:** IN_DOUBT is reported, never reconciled automatically against the forge; no model reporter.
- **D13:** code runs only in the Docker sandbox; without Docker, live runs, the drill and the K-tests that need Docker refuse or skip with a printed reason.
- **D14 and D14b:** strip, flag, still fix; the counted list and the threshold of 3, both code constants (L-I3, L-I34); risk never blocks on its own (INC-003, INC-004).
- **L18:** exactly three permit-exempt sandbox methods (kill by label, startup reaping, the read-only health check); instance scoping adds none (L-I28).
- **L20:** the after-step order: redact → POL-03 filter → cap → taint facts → log.
- **L28:** the origin rules for counting.
- **L29:** the 200 ms kill-record wait is a fixed constant; rearm is CLI-only, with a typed confirmation (14 L87).
- **L36 and L37:** every attempt passes the gate; the sourced error classes.
- **L46:** the persisted budget stop and `rearm --budget`.
- **L58:** the kill thread writes CANCELLED and its report.
- **L62 and L63:** the decision ranking; every block is logged.
- **Latency:** always measured, per backend; no target before the K03 measurement (REG J-21; L-I19).

## Changes

- 2026-11-27 (local date; `date -u` 2026-11-26 23:22 UTC at the start of drafting): created by an agent in Person 1's session as planning text for review. No plan file was changed. An answer that changes a plan file (for example OQ-I3 → 03 §11) is applied by the lead at dispatch, in the same commit as the answer.
- 2026-11-27 (`date -u` 2026-11-27 00:53 UTC at the start, before kickoff): patched by an agent in Person 1's session to the lead's decisions: 16 §2–§3 (L-I1…L-I54, with L-J1…L-J4, L-J9, L-J13, L-J16, L-K2 and L-K12), 14 (L77, L80, L87, L114, L119, L124, L130, L138…L140, L149, L154, L164, L180…L183) and 15 (L-E7…L-E13, L-E16, L-E25, L-E29, L-E33, L-F17, L-F27, L-G2, L-G5…L-G7, L-G22, L-G27, L-G29). P4-02 is split into P4-02a and P4-02b (L-I45); P4-05 runs on Opus (L-I43); every §4 default is replaced by its answer (L-I40). Only this file was changed: the plan-file corrections that the decisions name (03 §11 for L-I3 and 15 L-E8; 03 §14, 05 §6 and 06 P4-08 for L-J1) stay with the lead.
