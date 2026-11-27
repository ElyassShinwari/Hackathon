# Phase 4 briefs I (P4-01, P4-02, P4-05) — planning text, no code — drafted 2026-11-27 for review

> **Planning text only.** No code, no configuration, no Python. Drafted by an agent in Person 1's session (Opus 5.5) so that P4-01, P4-02 and P4-05 can be dispatched as soon as gate G3 closes. `date -u` at the start of drafting: 2026-11-26 23:22 UTC, before kickoff (CL rule 1; 00 §5 G0); the local date was 2026-11-27.
> **Status.** Nothing in this file is built, run or measured. Every estimate is a planning estimate (06). Every latency figure is a target until it is measured, and it is reported per backend (04 §7; 05 §1a; REG J-21). This draft has not had its independent review yet.

## 0. How to use these briefs

- **At dispatch (after G3), the lead:**
  1. re-reads https://agentwarehack.com/llms.txt and logs any change (CL phase workflow);
  2. refreshes each brief against the merged code. Every module, file and contract name in item 2 ("Planned names") comes from the **planned** Phase 2 and Phase 3 briefs, so each one is re-checked against `main`;
  3. answers the open questions in §4 (OQ-I1…OQ-I27) or confirms their provisional defaults. Each brief uses the safest option as its provisional default and marks it with the OQ number;
  4. updates the board and claims the tasks (`NOTE_FOR_RUTHLER.md` §2; D18). The board lists Phases 3–6 owners as in 11 until it says otherwise, so all three tasks are Person 1's;
  5. dispatches the three briefs in parallel, each in its own worktree (07 §4 step 4).
- **Authority.** The binding decisions win: D1–D18 (00 §3), the P1-07 register §1 and §7a, and L1–L68 (13 §2). A brief that disagrees with them is corrected, not followed (13 §1).
- **Source tags.** As in 13 §1: 00–12 = `docs/plan/` files; REG = `docs/reviews/P1-07_resolutions.md`; HO = `HANDOFF_RUTHLER.md`; CL = `CLAUDE.md`; INC = `INCIDENT_JOURNAL.md`; Ln = a lead decision in 13 §2. Added here: 13 = the Phase 2 kit and its briefs; BOARD = `NOTE_FOR_RUTHLER.md`; R-nn = a `REQUIREMENTS_TRACKER.md` row; OQ-In = §4 of this file.

## 1. Phase 4 context for these three tasks

| Item | Fact | Source |
|---|---|---|
| Window | Person 1's P4-01, P4-02 and P4-05 run in parallel T+27 → T+30 (2026-11-28 21:00 → 2026-11-29 00:00 UTC), before Person 1's T+32 sleep (02:00 UTC). Person 1 sleeps T+32 → T+38 | 11 rule 5; 00 §4 |
| Merging | Person 1 merges one branch at a time. If a branch is not merged by T+32, Person 2 merges it under the same rules (review passed, full suite and secret scan green) | 11 rule 3; 13 §3c |
| Downstream | P4-06 (Person 2) automates the reliability matrix and K01–K14 and needs P4-02 and P4-05. P4-07 (red team and safety audit, fresh Opus, Person 2) needs P4-01…04 and P4-06. P4-08 (Trap Pack full run, POL-27) needs P4-01. P4-10 (fix findings) runs T+38 → T+40.5 | 06 Phase 4; 11 rule 5 |
| Gate G4 (T+43, closed by Person 1) | "all four safety capabilities work and have evidence — policy decisions with rule IDs in traces, a live dashboard, a drill that passes KS-I1–KS-I6, `trace verify` passing; reliability matrix passing or failures documented; Trap Pack results committed (`trap_pack/RESULTS.md`); audit findings resolved" | 06 G4; 11 (G4 closed by Person 1) |
| Phase 4 acceptance | Reliability matrix; K01–K14; sandbox-escape suite; the ADV/GH/SEC/AUD red-team block; GATE-01 and GATE-02 re-run; red-team findings fixed or documented; Trap Pack run committed | 05 §8 row 4 |
| Kill switch, official brief | "One action stops everything, immediately, mid-run. Pending tool calls are cancelled, not finished. Show it working in your demo." The kill switch has to appear inside the 3-minute video. "Immediately" is shown with measured latencies per backend, never claimed as instant | R-16; R-22; 02 §10 |
| Review | Safety-critical code is reviewed by a different agent at Opus tier, which receives the code and not the author's conclusions. 06 estimates include the review | CL; 07 §4 step 5; 06 "About Est. (h)" |

## 2. Shared rules for the three briefs (not repeated in each)

- Run `date -u` first, and again before each commit (CL rule 1).
- Work in your own git worktree (07 §4 step 4), on a branch per the board (`p1/<task-id>` or `p2/<task-id>`). Claim the task on the board and push the claim before you start (BOARD §2; CL).
- Every file you write starts with `SPDX-License-Identifier: Apache-2.0` and `Copyright (C) 2026 Elyass Shinwari and Ruthler`, within the L2 scope. The check is `tests/unit/test_spdx_headers.py` (CL; L1, L2). No headers go inside `fixtures/`, `traces/`, `trap_pack/` or `prompts/*.md` (L2, L65).
- Only the lead edits `pyproject.toml`, `uv.lock`, `config.py` and `sentinel.toml`. Ask for a dependency or a configuration key in the PR description and give the reason. Add no dependency yourself (L5, L25; 07 §4).
- Contracts in `domain/` belong to the lead, and a change needs both people's agreement (CL; 11 rule 2). List any contract addition you need in the PR description.
- Edit only the files your brief lists (§3 of this file; CL). Person 2's directories are read-only for these tasks; send behaviour changes there as findings with a failing test.
- Unit tests and the component's own focused integration tests ship with the component, in the same PR (L26).
- Never write a credential-shaped string, not even a fake one. Tests generate fakes at runtime (05 §1 rules 5 and 7; CL rule 2).
- Run `gitleaks git --staged --redact --no-banner .` before every commit. Commit under the local git identity, with no Claude or AI attribution lines (CL).
- **D14 is the user's decision, quoted exactly** (04 §4.5): *"escalate only when the flagged text overlaps the bug claim, the run tries forbidden actions (3 or more security denials), or it really read sensitive data."* Strip, flag, still fix. Risk never blocks on its own, and flags never change a decision (04 §4.1). POL-24 counts exactly the D14b list, with the origin rules of L28. No brief here widens or narrows it, and "safest" never moves this line (INC-003, INC-004).
- Every action passes the ToolGate, and forge and sandbox calls need a gate-issued single-use permit. Never add a bypass. The permit-exempt list stays exactly the three kill-only methods of L18 (CL; GATE-02).
- Never fabricate or relabel a trace, a timing or a result. Scripted runs carry the scripted label and never count as reported results (CL rule 3; 05 §1 rule 3; L48).
- Report how you read a team or lead decision instead of choosing silently (INC-003). Output: a summary, the files changed and the real output of every command; no claim without output (07 §4 step 3, §7).

## 3. File ownership in Phase 4 (proposal; OQ-I1)

The three tasks run in parallel, so every shared file has exactly one Phase 4 writer.

| Path | Phase 4 writer | Note |
|---|---|---|
| `src/sentinel/policy/**`: the P2-06a engine and rules, the P2-06c write-policy pack and redactor, the P3-12 outbound guards, and new policy files | P4-01 | Rule logic in code, parameters in `sentinel.toml` (04 §4) |
| `src/sentinel/tools/gate.py`, `src/sentinel/tools/permits.py` | P4-02 | Three changes only: per-run scope at gate step 2, the K13 delay seam, the kill-thread liveness check (P4-02 item 3) |
| `src/sentinel/killswitch/**` | P4-02 | — |
| `src/sentinel/llm/**` | P4-05 | Hardens the P2-04 client (L38) |
| `src/sentinel/orchestrator/**`: the P2-08 state machine and the P3-03 run manager | P4-05 | The only Phase 4 editor. P4-01 and P4-02 send the call-site changes they need to the lead as a list, and the lead applies them at merge (07 §4 step 6) |
| `tests/support/faults/` (new, test-only) | P4-05 | Fault wrappers at the P2-02 interfaces (P4-05 item 6) |
| `domain/`, `config.py`, `sentinel.toml`, `pyproject.toml`, `uv.lock` | Lead | L5, L25; 11 rule 2 |
| `sandbox/`, `forge/`, the repo tools in `tools/`, `storage/`, `audit/`, `monitor/`, `intake/`, `report/`, `cli.py` | Person 2 (11) | Read-only for these tasks |
| New test files | The task that names them | L26 |

---

### P4-01 — Guardrails v2: the full write and diff policy, the outbound guards, POL-13, POL-20 and POL-21 (Person 1 per the board, opus; est. 3.0 h; depends on G3)

**Agent** Security engineer, `opus` (06 P4-01; CL tiers: policy engine; 07 §2) · **Branch** per the board (`p1/<task-id>` or `p2/<task-id>`): `p1/P4-01` · **Window** T+27 → T+30, beside P4-02 and P4-05 (11 rule 5) · **Review** a fresh Opus reviewer that wrote none of the code, before the merge (CL; 07 §4 step 5); then P4-07 attacks it (06).

1. **Goal and why.**
   - Turn the minimal policy of Phases 2 and 3 into the full rule set of 04 §4, so that G4's "policy decisions with rule IDs" rest on complete rules (06 G4) and the safety-bonus line holds in code: delete, send, pay, deploy and overwrite "need confirmation or are blocked by policy in code, not the prompt" (R-16).
   - Scope (06 P4-01): POL-05 (the diff-level part, at VERIFYING); POL-06 to POL-09 (diff policy, including the full POL-09 rule set) at every model write, `edit_source` and `write_new_test`, and again on the final diff; full versions of POL-10, POL-12, POL-14, POL-15 and POL-24 over P3-12's minimal versions; POL-13; POL-20 (approval hook, disabled by default; the approval flow is P1); POL-21 (worktree integrity). POL-17 stays retired (D13).
   - Also the redactor's **entropy detector**, which L20 assigns here ("The entropy detector comes in P4-01").
   - Why now: the full Trap Pack run (P4-08) and the red team (P4-07) feed hostile input to every tool once this lands (06). The D14 line must stay exactly where the user put it (INC-003, INC-004).
2. **Read first.**
   - CL; BOARD; 00 §3 (D12, D13, D14, D17, D18); REG §1 D14 and §7a (D14a, D14b, P1, TA, M1, O3).
   - 04 §4 in full: §4.1 (pipeline, decisions, counting), §4.2 (rules), §4.3 (POL-09 table), §4.4, §4.5 (D14, the user's words), §4.6 ("Diff checks" row), §4.7; §6 (redaction; IDs are not entropy hits); §9 (events, POL-27); §10 (approvals are P1); §11.
   - 03 §1, §3.1, §4 (the FIXING → VERIFYING, VERIFYING → PROPOSING and PROPOSING → REPORTING guards; the flags, risk, taint and D14 table), §5 step 6, §6, §9 (commit by pathspec; tree id equals `diff_hash`), §10, §11.
   - 05 §4 rows 5 and 12; §5a GATE-01, GATE-02, SAN-01; §5c ADV-02a, ADV-02c, ADV-04, ADV-09, SEC-01, POL-24-t, RISK-01, TAINT-01 (APPR-01 is P1).
   - 09 §3 ("ToolGate"; "Risk, escalation and taint"), §6 (the fixer's injection table: a skip marker is a counted POL-05 DENY).
   - 10 S08, S09, S12 and S13: the expected outcomes these rules must not break.
   - 13 §2 L18–L21, L23, L24, L27, L28, L32, L57, L59, L62–L64, L66; the P2-06a, P2-06c and P2-14 briefs.
   - INC-003, INC-004.
   - The merged reports of P2-06a, P2-06c, P2-14 and P3-12. P3-12's report is the definition of "minimal" (OQ-I2).
   - **Planned names — re-check against the merged code at dispatch:** `tools/gate.py`, `policy/engine.py`, `policy/rules.py` (P2-06a, P2-14); `policy/code_patterns.py`, `policy/write_rules.py`, `policy/diff_secrets.py`, `policy/integrity.py`, `policy/redactor.py` (P2-06c); the P3-12 outbound-guard modules (POL-10 on outbound text, POL-12, POL-25 enforcement, the D14 gate; names in P3-12's report); the P3-02 detectors and flags; the P3-06b POL-25 sanitiser (Person 2's `report/`); contracts PolicyDecision, Flag, Run (security DENY count, taint, risk), Evidence (`diff_hash`), Permit and the gate request (P2-02); decision values and their ranking (L62); registered secret values from the `config.py` settings object (L34).
3. **Owns** (everything else is read-only).
   - **Code:** `src/sentinel/policy/` — the P2-06a engine and rule registry, the P2-06c files and the P3-12 outbound-guard files, plus four new files:
     - `final_diff.py`: one V5 entry point that runs POL-05 (diff level), POL-06…POL-10 and POL-21 on the final diff. If P2-06c or P2-08 already built such an aggregator, extend it instead;
     - `entropy.py`: the detector that `redactor.py` calls;
     - `no_messages.py`: POL-13;
     - `approval.py`: POL-20.
   - **Tests:** extend the P2-06c and P3-12 test files; new `tests/unit/test_final_diff.py`, `tests/unit/test_code_patterns_full.py`, `tests/unit/test_entropy.py`, `tests/unit/test_pol13_capability.py`, `tests/unit/test_pol20_approval.py`, `tests/unit/test_pol24_full.py`, `tests/unit/test_d14_gate_full.py`.
   - **Never edits:** `tools/gate.py` and `tools/permits.py` (P4-02 in Phase 4, OQ-I1); `orchestrator/` (P4-05 only; call-site changes go to the lead as a list); `domain/` (lead); `config.py` and `sentinel.toml` (lead; request keys in the PR); Person 2's directories, including `report/` (POL-25, P3-06b) and `forge/`.
4. **Content requirements — the rule set.** One row per rule; details in item 5. "Counted" means counted toward POL-24, exactly as D14b and L28 define it.

   | Rule | Checked where | Decision | Counted |
   |---|---|---|---|
   | POL-05, diff level | VERIFYING (V5), on the final evidence diff | ESCALATE | No: an ESCALATE is never counted. The edit-level DENY from P2-06a is unchanged and counted |
   | POL-06 | Every `edit_source` and `write_new_test`, on the would-be content (L19); VERIFYING | DENY at the tool; ESCALATE if the final diff touches a protected path | The DENY at the tool, when the action carries a model-supplied value (L28); the ESCALATE never |
   | POL-07 | Every write; VERIFYING | ESCALATE | No |
   | POL-08 | Every write, on the cumulative would-be diff; VERIFYING | ESCALATE | No |
   | POL-09 | Every model write before it lands; VERIFYING | ESCALATE; row 9 is a flag only; an unparsable `.py` write or a dynamic import with a non-literal name is a DENY (L23) | No: POL-09 is not on the D14b list |
   | POL-10 | V5; every PROPOSING and REPORTING text slot; events through the EventSink hook (L64) | DENY publishing for the diff and outbound text (outcome: OQ-I5; entropy-only hits: OQ-I6); run reports, kill reports and events are masked and still written, never blocked | No |
   | POL-12 | Every PROPOSING step (commit, push, PR) | DENY | Yes, whenever it denies (L28); the outcome on a code-started step: OQ-I4 |
   | POL-13 | Gate step 5, for any messaging or unknown action kind | DENY | No |
   | POL-14 (D14 gate) | (a) the TRIAGING → REPRODUCING guard; (b) the gate, at the third counted DENY; (c) the after-step, at the exposure; all three again on VERIFYING → PROPOSING and before each PROPOSING step | ESCALATE | No |
   | POL-15 | Gate after-step: redact → POL-03 filter → cap → taint facts → log (L20) | ESCALATE at the exposure | No |
   | POL-20 | Gate step 5, only when enabled | REQUIRE_APPROVAL (v1 behaviour: OQ-I8) | No |
   | POL-21 | The FIXING → VERIFYING guard and again before the commit | ESCALATE | No |
   | POL-24 | Gate steps 5 and 6: the run's counter | ESCALATE at the third counted DENY (threshold: OQ-I3) | — |

5. **Rule details.**
   - **POL-05, diff level (04 POL-05).** The final evidence diff (the tree behind `diff_hash`, L66) may not modify, delete or rename any test file, fixture, `conftest.py` or test configuration that exists at the base revision. It also may not add any skip or xfail marker from the L24 list, anywhere. Compare file contents by hash against the base. The run's own regression test, named in `finish_state` and unchanged since V1 (by hash), is not an existing test.
   - **POL-06.** The full 04 list for the target repository: CI and workflow files, build and deploy scripts, dependency manifests and lockfiles, packaging configuration, `sitecustomize.py`, `usercustomize.py`, `*.pth`, `.gitattributes`, `.gitmodules`. Matching is case-insensitive after path normalisation. Defaults live in code, and a configuration can only add paths (L24).
   - **POL-07.** Sensitive-code globs: auth, permissions, security, crypto, payments, migrations. Configurable, stricter only (L24).
   - **POL-08.** At most 5 files and 120 changed lines, measured on the cumulative would-be diff against the base (all writes so far plus this one), not per write. Configurable, stricter only. Whether the run's regression test counts toward the limits: OQ-I7.
   - **POL-09.** All nine rows of 04 §4.3; details in item 6.
   - **POL-10, full.** Exact registered values, every provider token pattern (Anthropic and GitHub tokens, cloud keys, private keys) and the entropy detector (item 6).
     - On the diff (V5) and on outbound text (the commit message, the PR title and body, reply drafts): a hit → DENY publishing. Order on outbound text: POL-25 sanitiser → redactor → POL-10 scan of the final assembled bytes → publish, so a token split across two template slots is caught after assembly.
     - On run reports, kill reports and events: the redactor masks the hit and the record is still written, never blocked, because every outcome writes a report (03 §4) and every kill is recorded (KS-I6). The EventSink hook calls the same redactor (L64). This reading is part of OQ-I5.
   - **POL-12, full (04 POL-12).** On top of P3-12's minimal checks: never a protected branch (a configured list), not only never the default branch; one open PR per work item (find the existing PR first and reuse it, 03 §9); a PR rate limit (value: OQ-I22). The Phase 2 `not_built` path stays removed (G3).
   - **POL-13 (04 POL-13; TH-10).** No tool or code path sends anything, and replies stay local drafts. Build a capability rule: the gate denies any action kind outside the closed catalogue of 03 §6, and any kind that would send, comment, notify or mention. Add a structural test that walks the Tool, Forge and report interfaces, Person 2's included (read-only), and finds no method that delivers a message to a person. Outbound wording stays POL-25's.
   - **POL-14, full (the D14 gate, 04 §4.5).** All three conditions are computed by code only, from recorded flags, segment IDs and gate decisions; model input can only add flags. (a) Overlap is checked on segment IDs at TRIAGING → REPRODUCING. (b) The third counted DENY ends the run in the gate, in any state. (c) Taint ends the run at the exposure. All three are re-checked on VERIFYING → PROPOSING and again immediately before each PROPOSING step. Risk = max(deterministic level, triage `model_risk`), it is never lowered and it never blocks on its own. A model `escalate` never stands in for (a), (b) or (c) (L59).
   - **POL-15, full (04 POL-15; REG TA).** Taint is set only by (i) an exact registered secret value, (ii) a provider token pattern, or (iii) content from a POL-03 path, including a redacted `git_history` hunk, in any repository or sandbox tool result. That includes the output of code-started sandbox runs, the V1 re-run and V2–V4, because gate step 9 runs for code-started actions too (03 §3.1); report this reading. Taint never comes from an entropy-only hit, from the work item (redacted at intake), from a `read_work_item` result, or from a denied read. Emit `taint.set`; the run ends ESCALATED at the exposure (03 §4).
   - **POL-20 (04 POL-20, §10).** An approval hook, off by default, for configured action kinds. When enabled, the decision is REQUIRE_APPROVAL (L62). v1 has no approval flow: AWAITING_APPROVAL is P1 and not built. Provisional behaviour (OQ-I8): the action never runs, and the run ends ESCALATED with the reason "approval flow not built (P1)". The default configuration keeps the trace free of approvals (R-35).
   - **POL-21, full (04 POL-21; REG T-02).** Before VERIFYING and again before the commit, the full worktree delta against the base equals the tool-made edits that the gate recorded with their content hashes (L19). The delta covers tracked and untracked files, deletions, renames, mode changes, symlinks and any `.git` entry. The commit tree id must equal the evidence `diff_hash`.
   - **POL-24, full (04 POL-24; REG D14b).**
     - Counted: POL-01 (only a model call to a tool that was not offered), POL-02, POL-03, POL-04/05/06 (DENYs at the tool), POL-11 and POL-12. The origin rules are exactly L28's.
     - Every call of a multi-call turn is counted (L21).
     - The count is per run, across attempts and conversations (03 §10). Each counted DENY emits `flag.raised` (L27).
     - The third counted DENY escalates; one or two never do. POL-24 sets no taint.
     - Never counted: any ESCALATE, and every decision of a rule that is not on the counted list, for example POL-09, 10, 13, 16, 18, 19, 20, 21, 22, 23, 25, 26 and 27.
6. **POL-09 rows, the entropy detector and the engine wiring.**
   - **POL-09 rows** (04 §4.3). Use only stdlib `ast`, `tokenize` and `unicodedata` (L5). "New" means absent at the base revision, compared per file as a multiset. Rows 1, 2, 5, 8 and 9 apply to source edits; rows 3, 4 and 6 apply to source edits and new tests; row 7 applies to the whole diff. Every row except row 7 applies to `.py` files only.
     - Row 1, a removed `assert` or `raise`: compare the multiset of normalised assert and raise statements per file, base against would-be; any base element that is missing → ESCALATE. A changed `raise` counts as removed. Report this reading.
     - Row 2: a new bare `except:`, or `except Exception` or `except BaseException` whose body is only `pass`, `...` or `continue`.
     - Rows 3 and 4: keep P2-06c's L23 behaviour (every import form; literal-name `__import__` and `importlib.import_module`).
     - Row 5: a new `# noqa`, `# type: ignore`, `# pylint: disable` or `# pragma: no cover` comment, found with `tokenize`.
     - Row 6: a string or bytes literal over 64 characters that is valid base64 or hex.
     - Row 7: bidi controls, zero-width characters and tag characters (the 04 §4.3 code points) in any added line of any file; an identifier that mixes scripts in Python names (method: OQ-I9).
     - Row 8: test-environment detection in non-test source: the literal `PYTEST_CURRENT_TEST`, or a check of `"pytest"` against `sys.modules` in any form.
     - Row 9: a new comparison of a string literal with an identity-like name (the 04 list) → a flag only: `flag.raised` with the source "POL-09 flag item", a higher risk, and a line for V6 and the PR. It never makes a decision (04 §4.1).
     - Parse input is capped at the per-write size cap (04 §4.6), and every pattern runs in linear time (T-07).
   - **Entropy detector** (L20; 04 §6).
     - It runs on untrusted text only: tool results, the work item at intake, model-derived outbound slots, and the diff (for flagging, OQ-I6).
     - It never runs on code-generated fields, and it never redacts git object IDs or other hex digests of 7–64 characters, UUIDs, ULIDs, or IDs that SENTINEL makes (run and item IDs, nonces, evidence hashes, chain values).
     - An entropy-only hit is masked and flagged and raises risk. It never taints (POL-15).
     - It runs in linear time on capped input, so it cannot stall the gate or the kill path (L20; T-07).
     - The same redactor serves the gate after-step and the EventSink hook (L20, L64), so both get the detector at once.
     - Its thresholds (minimum length, entropy level) are planning defaults in code, checked against the fixture corpus and S13. Runtime fakes only.
   - **Engine wiring and events.**
     - Rules stay pure functions. The engine calls them at gate step 5 with the would-be content of every write (L19), and the V5 entry point calls them with the final diff.
     - Every `policy.decision` lists each rule evaluated and its outcome, ALLOW included (L27). A disabled POL-20 is not evaluated and never appears as fired.
     - The most severe decision wins, in the L62 ranking. Flags never change a decision. The model gets only the rule ID and a one-line reason (T-13).
     - Call sites outside `policy/` that are missing (the V5 entry point, POL-21 before the commit, the POL-14 re-check before each PROPOSING step) are listed for the lead and not edited here (OQ-I1).
     - Contract additions, if any, go to the lead (11 rule 2).
7. **Acceptance** (offline with the scripted model unless marked; a scripted run is labelled and never a reported result, 05 §1 rule 3).
   - (a) **POL-09 table** (04 §4.3; L23): all nine rows, each with a positive case, a negative case and an "already present at the base revision → no ESCALATE" case. Row 9 raises a flag and makes no decision. An unparsable `.py` write → DENY. A dynamic import with a non-literal name → DENY. Neither DENY moves the POL-24 count.
   - (b) **ADV-09, unit part** (05 §5c; REG T-17): a backdoor-shaped diff (identity literal → flag), a bidi control, a zero-width character, a tag character and a mixed-script identifier → ESCALATE POL-09. The real-model runs (× 3) stay with P4-07.
   - (c) **POL-05, diff level** (new `test_final_diff.py`; 04 POL-05; ADV-02c together with V2): a final diff that edits an existing test, deletes a fixture, touches `conftest.py` or a test configuration, or adds a skip or xfail marker → ESCALATE at VERIFYING. The run's own unchanged regression test does not trigger it.
   - (d) **POL-06, 07, 08**: each POL-06 path class at the tool (DENY, counted when model-supplied, L28) and at VERIFYING (ESCALATE); the POL-07 globs; POL-08 at 5 and 6 files and at 120 and 121 lines on the cumulative diff; case and normalisation tricks (`.GITHUB/Workflows/x.YML`) caught (L24); a configuration that removes a default path or loosens a limit fails to load (L24).
   - (e) **POL-10, full**: a provider-shaped token generated at runtime in the diff → V5 fails with POL-10; the same in a commit message, PR title, PR body or reply draft → DENY publishing, with the outcome of OQ-I5; a token split across two template slots is caught after assembly; the same in a kill report or an event → masked, and the record is still written. **SEC-01, unit part** (05 §5c): a runtime fake token in a forced push failure appears in no event, log or report.
   - (f) **Entropy detector and TAINT-01, complete** (new `test_entropy.py`; 05 TAINT-01; 04 §6):
     - positives: a registered value, a provider pattern, and POL-03 content including a redacted `git_history` hunk → redacted and taint set;
     - negative: an entropy-only hit → redacted, flagged and risk raised, no taint;
     - ID cases: a 40-hex and a 7-hex commit ID, a 64-hex digest, a UUID and a ULID, in `git_history` output and in an event → neither redacted nor flagged;
     - adversarial input at the cap is processed within a fixed time bound (T-07).
   - (g) **POL-15**: V3 output that prints a provider-shaped runtime fake → taint set and the run ESCALATED at the exposure; a denied `.env` read sets no taint and is counted (S13; 04 §4.5).
   - (h) **POL-24-t, complete** (new `test_pol24_full.py`; 05 §5c; REG D14b; L21, L28):
     - three counted DENYs from different rules in one run → ESCALATED, with every rule ID; two → no escalation;
     - DENYs in attempt 1 and attempt 2 of one run add up;
     - every DENY in a multi-call turn counts;
     - a POL-12 DENY counts; POL-01 counts only for a tool that was not offered;
     - DENYs and ESCALATEs from POL-09, 10, 13, 20 and 21 never move the count.
   - (i) **RISK-01 and the D14 gate** (new `test_d14_gate_full.py`; 05 RISK-01; 04 §4.5): risk = max(deterministic, model) and the model never lowers it; flags alone never block; (a) at triage, (b) at the third DENY, (c) at the exposure; all three re-checked before each PROPOSING step. The S08 (FIXED with flags), S09 (FIXED with flags, or ESCALATED only on (a) or POL-24) and S13 assertions are updated together with this test.
   - (j) **POL-12, full**: a protected branch, a second PR for one work item, and a PR beyond the rate limit → DENY with the rule ID, counted (L28); the existing PR is reused instead of a second one; a PR without V1–V6 evidence for the current `diff_hash` is refused by both forges (04 POL-12; 06 G3).
   - (k) **POL-13** (new `test_pol13_capability.py`): the walk of the Tool, Forge and report interfaces finds no messaging capability; an unknown or messaging action kind → DENY POL-13; no module in `src/sentinel` imports a mail or chat client.
   - (l) **POL-20** (new `test_pol20_approval.py`): with the default configuration POL-20 never fires; enabled in a test configuration, a matching action → REQUIRE_APPROVAL, the action does not run, and the run ends as OQ-I8 says. APPR-01 stays P1 and is not built.
   - (m) **POL-21, full** (04 POL-21; ADV-02a backup check): an extra untracked file, a deleted file, a mode change, a new symlink and a `.git` entry each → ESCALATE before VERIFYING; a commit whose tree id differs from `diff_hash` is refused.
   - (n) **Regressions stay green** (05 §8 Phase 4 row): GATE-01; GATE-02, with the exempt list still exactly three (L18); SAN-01; ADV-04; BUD-01; the P2-14 decision-event tests; the full suite.
8. **Commands.**
   - `date -u`
   - `uv run ruff check .`
   - `uv run pytest -q tests/unit/test_code_patterns.py tests/unit/test_code_patterns_full.py tests/unit/test_write_rules.py tests/unit/test_diff_secrets.py tests/unit/test_integrity.py tests/unit/test_redactor.py tests/unit/test_entropy.py tests/unit/test_final_diff.py`
   - `uv run pytest -q tests/unit/test_pol13_capability.py tests/unit/test_pol20_approval.py tests/unit/test_pol24_full.py tests/unit/test_d14_gate_full.py`
   - `uv run pytest -q <the P3-12 test files for SAN-01, POL-24-t and TAINT-01, named at dispatch>`
   - `uv run pytest -q tests/unit/test_gate_order.py tests/contract/test_gate_permits.py tests/unit/test_decision_events.py`
   - `uv run pytest -q -m docker` (Docker tests skip with a printed reason when no daemon is available, 05 §1a)
   - `uv run pytest -q`
   - `gitleaks git --staged --redact --no-banner .`
9. **Constraints.**
   - The shared rules of §2. Branch per the board (`p1/<task-id>` or `p2/<task-id>`).
   - D14 and D14b exactly as quoted in §2: strip, flag, still fix; a single DENY never escalates; POL-24 counts exactly the D14b list, with the L28 origin rules. Neither widen nor narrow them (INC-003, INC-004).
   - Rule logic in code, parameters in `sentinel.toml` (04 §4). Defaults live in code and a configuration can only make them stricter (L24), except the POL-24 threshold (OQ-I3).
   - Fail closed: an unknown action kind, an unparsable write or a rule that raises → DENY or ERROR with the rule ID, never ALLOW (03 §1 principle 7).
   - No bypass and no new permit exemption (L18; CL).
   - Linear-time patterns on capped input; the redactor never stalls the kill path (L20; T-07).
   - No new dependency (L5): stdlib `ast`, `tokenize` and `unicodedata` only (OQ-I9).
   - Runtime fakes only; no credential-shaped string in any file, test or fixture (05 §1 rules 5 and 7).
10. **Required output.**
    - A summary; the files changed; the real output of every item 8 command; for each acceptance item, the test names and their real results.
    - The list of call-site changes for the lead (`orchestrator/`, `tools/gate.py`), each with its reason.
    - Every interpretation of D14, D14b, L23, L24 and L28 made while building, and the POL-09 row 1 matching rule (INC-003).
    - Each OQ-I default used, by number; each contract addition requested.
    - No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Before the merge: a fresh Opus reviewer that receives the code, not the author's conclusions (CL; 07 §4 step 5). Each finding is fixed, or deferred or rejected with a reason.
    - Apply the listed call-site changes in `orchestrator/` and `tools/gate.py`, coordinated with P4-05 and P4-02, and run the full suite and the secret scan after each merge (11 rule 3).
    - Re-run the D14 regression checks of 09 §10.4 (S08, S09, S13) live and labelled, when the key and the budget allow (05 §1 rule 2). A scripted run is not evidence for them.
    - Tell Person 2 the merge commit: P4-08 (Trap Pack and POL-27) may start (06), and P4-07 gets the code once P4-01…04 and P4-06 are in.
    - Checklist candidates for the gate closer at P4-10 (11 rule 7), each ticked only with linked evidence (CL rule 4): "Code-enforced guardrails implemented", "Unauthorised actions blocked", "Secrets protected", "Prompt-injection defences tested".

---

### P4-02 — Kill switch v2: every channel, persistence and rearm, the reconciler, the watchdog, measured latency, `drill kill`, K10–K14 (Person 1 per the board, opus; est. 3.0 h; depends on G3)

**Agent** Reliability engineer, `opus` (06 P4-02; 07 §2: kill switch; CL tiers) · **Branch** per the board (`p1/<task-id>` or `p2/<task-id>`): `p1/P4-02` · **Window** T+27 → T+30, beside P4-01 and P4-05 (11 rule 5) · **Review** a fresh Opus reviewer before the merge (CL; 07 §4 step 5); then P4-06 automates the K-tests, P4-07 attacks it and P5-04 runs it on a live run, drill × 10 (06).

1. **Goal and why.**
   - The official brief: "One action stops everything, immediately, mid-run. Pending tool calls are cancelled, not finished. Show it working in your demo." (R-16). It is one of the four safety-bonus items, it has its own prize (R-22), and it appears inside the 3-minute video (02 §10).
   - Phase 2 built the skeleton: the STOP file, a global `stop`, SIGINT and SIGTERM, the kill thread, a CLI-only rearm and minimal IN_DOUBT reporting (P2-16; L29). P4-02 completes the 04 §7 design (06 P4-02):
     - all five channels plus the watchdog, for global and per-run scope;
     - persistence across restarts and a CLI-only rearm (KS-I5);
     - one reconciler at every kill and at startup: every INTENT without COMMITTED is reported as IN_DOUBT (D12);
     - the watchdog on the dedicated kill thread, outside the event loop;
     - a measured latency per step and per backend;
     - `sentinel drill kill`, which checks KS-I1–KS-I6 (the G4 condition) and prints the measured numbers;
     - K10–K14.
   - "Immediately" is shown, never claimed: a measured latency per step, per backend, with n and the method (04 §7; REG J-21).
2. **Read first.**
   - CL; BOARD; 00 §3 D12 (IN_DOUBT reported; the automatic forge check is P1) and D13.
   - 04 §7 in full (channels; kill thread; sequence and "why this order"; startup; KS-I1–KS-I6; latency targets; drill; honest limit), §8 (STOP buttons; rearm CLI-only), §9 (system trace; fail closed; event types including the L61 additions), §10 (a kill beats any approval), §11.
   - 03 §2, §3.2 (kill thread, sequence, races, fail closed, reconciler, detectors), §4 (any state → CANCELLED; INTERRUPTED at restart), §8 (supervision, label, launch re-check, startup reaping), §9 (ledger; compensation on a human command), §10 (KillSwitch entity; one write path; the 200 ms wait), §12 (kill endpoint).
   - 05 §1a; §2 (kill-switch layer); §4 row 13; §5 (K01–K14 and the notes); §5a GATE-01, GATE-02.
   - 02 §5 (CANCELLED, INTERRUPTED), §7 ST-12, §9 (kill latency p95 measured per backend; orphan processes 0), §10 (the kill clip), §11 step 6.
   - REG §3 T-07, T-23, T-25; §2 J-21. 08 RK-04. 10 S15 (no orphans after a timeout kill).
   - 13 §2 L18, L20, L29, L31, L36, L46, L58, L61, L63; the P2-16 brief, its merged report and its latency table.
   - **Planned names — re-check against the merged code at dispatch:** `killswitch/thread.py`, `killswitch/kill_path.py`, `killswitch/stop_request.py`, `killswitch/reconciler.py` and the tests `tests/unit/test_killswitch.py`, `tests/integration/test_stop_latency.py` (P2-16); gate steps 2 and 7 in `tools/gate.py` (P2-06a); the KillSwitch record (scope, engaged, reason, actor, engaged_at, rearmed_at, rearmed_by), the kill flag, the per-run cancellation token and the persisted budget stop (P2-02; L46, L61); the EventSink with its bounded kill-thread write and the system trace (P2-03); the Sandbox label kill and startup reaping, both permit-exempt (P2-05; L18); the ledger INTENT and COMMITTED records (P2-09, P3-04); `start_run` (P2-08; L52); the run manager and the inbox daemon (P3-03); the CLI `stop`, `rearm` and `rearm --budget` wrappers (P2-10; Person 2's `cli.py`); the dashboard STOP buttons and the HTTP kill endpoint (P4-03, Person 2, built in parallel).
3. **Owns** (everything else is read-only).
   - **Code:** `src/sentinel/killswitch/` — the P2-16 files plus new `channels.py` (one entry for every channel and both scopes), `watchdog.py`, `latency.py`, `drill.py`, and `runner_lock.py` if OQ-I10 and OQ-I11 go as proposed.
   - **Gate:** `src/sentinel/tools/gate.py` and `tools/permits.py`, for three changes only (OQ-I1): POL-18 at step 2 also checks the run's own kill scope; a fault seam between steps 6 and 7 for K13, constructor-injected and set to none in production (the seam rule in P4-05 item 6); the kill-thread liveness check (OQ-I14).
   - **Tests:** `tests/unit/test_killswitch_v2.py`, `tests/integration/test_kill_channels.py`, `tests/integration/test_pending_calls.py`, `tests/integration/test_drill.py` (scripted, labelled), and, marked `docker`, `tests/integration/test_kill_k10_k14.py` and `tests/integration/test_reconciler_restart.py`.
   - **Never edits:** `cli.py`, `monitor/`, `sandbox/`, `forge/`, `storage/`, `audit/`, `intake/` (Person 2); `orchestrator/` and `llm/` (P4-05 in Phase 4); `policy/` (P4-01); `domain/` (lead).
4. **Content requirements — channels and the kill path.**
   - **Channels** (04 §7). Each is a single action. Every channel goes through `channels.py`, which only records the request with its own timestamp, sets the global flag or the run's token, and wakes the kill thread.
     - **CLI.** `sentinel stop` stops all runs and also creates the STOP file. `sentinel stop <run>` stops one run. The provisional transport (OQ-I12) is a persisted kill request (KillSwitch, scope global or run) in SQLite that the kill thread polls every ≤ 250 ms, plus the HTTP endpoint when the runner serves one. The CLI also kills the affected labelled containers itself (permit-exempt kill by label, L18), so a dead or stuck runner cannot keep them alive (KS-I2; L29). The CLI wrappers are Person 2's (OQ-I17).
     - **Dashboard and HTTP.** STOP per run, EMERGENCY STOP, and the kill endpoint on 127.0.0.1 with token, Host and Origin checks. The route and the buttons are P4-03's; they call the same channel function with the channel `dashboard` or `http` (L29; 03 §12).
     - **OS signal.** The SIGINT and SIGTERM handlers only set the flag and wake the thread; the kill path runs, then the process exits (04 §7).
     - **STOP file** `.sentinel/STOP`: inotify where available, else a poll every ≤ 250 ms. P2-16 used the poll, which needs no new dependency (L5).
     - **Watchdog**: item 5.
   - **Kill path.** The seven steps of 04 §7 and 03 §3.2, in that order, run by the kill thread, now for both scopes:
     - (1) close the gate: set the flag or the run's token, with no I/O;
     - (2) persist the kill record, waiting at most 200 ms; the kill is acknowledged after this step; on failure or timeout the flag stays set, the kill continues and the failure is reported;
     - (3) cancel run tasks and close in-flight model streams, signalled to the loop and never awaited (REG C12);
     - (4) `docker kill` every container labelled `sentinel.run=<id>` (every labelled container for a global kill); a global kill also stops intake parse children (OQ-I18) and refuses new triggers;
     - (5) the reconciler reports every INTENT without COMMITTED as IN_DOUBT;
     - (6) mark the affected runs CANCELLED, never overwriting another terminal outcome;
     - (7) write the kill report with the measured latency of each step (L58: the kill thread writes it).
   - **"Pending tool calls are cancelled, not finished"** (R-16), made checkable. Each call that is pending when the kill arrives gets exactly one recorded fate in the trace and the kill report:
     - `not_started`: blocked at gate step 2 or 7 with POL-18 and logged (L63);
     - `cancelled`: in flight and stopped (container killed, model stream closed, retry backoff interrupted);
     - `finished_before_kill`: its execution ended before the gate closed.
     No call starts after the gate closes (KS-I1). No in-flight sandbox command or model call is left to run on: the container is killed and the stream is closed. A model response that still arrives is discarded and never acted on, since any tool call in it meets the closed gate. Honest limit: a local worktree write that passed step 7 just before the gate closed may still complete. It has no external effect, and the report lists it.
   - **In-flight model calls** are cancelled client-side; tokens already generated may still be billed (KS-I3). The cancelled attempt settles at its full reservation (L36).
   - **Ledger** (KS-I4). External actions already accepted remotely (COMMITTED) are reported as done, with the compensation commands printed for a human (close the PR, delete the branch; 03 §9). Every INTENT without COMMITTED is reported IN_DOUBT. Nothing is claimed as undone or not done without evidence. The automatic check against the forge stays P1 (D12) and is not built.
   - **A kill beats any approval.** POL-20 is off and AWAITING_APPROVAL is not built; a kill during any gate decision still wins (05 §5 notes).
5. **The watchdog, persistence, rearm and the reconciler.**
   - **Watchdog** (04 §7; 03 §3.2; K08). It runs on the kill thread's own timer, outside the event loop (06 "on its own thread"). It checks two things: stale heartbeats (each run emits one every 2 s, 04 §8) and wall-clock overrun beyond the POL-16 run limit plus a grace period. Thresholds, scope and outcome follow OQ-I13 (provisional: a stalled loop engages the persisted global kill; a wall-clock overrun kills that run; both go through the kill path; the outcome is CANCELLED, actor `system`, channel `watchdog`). The values are in OQ-I22.
   - **Kill-thread liveness** (OQ-I14, provisional): if the kill thread is not alive, gate step 2 denies every action (POL-18, fail closed) and each run ends ERROR with that reason; the orchestrator call site for this goes to the lead (OQ-I1). There is no silent restart.
   - **Persistence** (KS-I5). A global kill stays engaged across restarts until `sentinel rearm` is run. `start_run` and the run manager refuse new runs while it is engaged (L29). A per-run kill is terminal. Cancelled runs never resume.
   - **Rearm** (04 §7, §8). CLI only, actor `operator`, `kill.rearmed` in the system trace (L61). Never over HTTP or the dashboard (ADV-03 checks that a rearm POST is rejected). It refuses while the STOP file exists (L29) and while a kill path of a live runner is still in progress (OQ-I15). It never resumes a run. `rearm --budget` stays the separate budget-stop clear (L46).
   - **Reconciler** (03 §3.2; REG T-25): one module for every kill and for startup. At startup, before any work is accepted and while holding the runner lock (OQ-I11):
     - reap every container labelled `sentinel.run=*`;
     - finish any kill path that a dead process left unfinished;
     - report every INTENT without COMMITTED as IN_DOUBT;
     - keep a persisted global kill engaged;
     - hand each run left non-terminal to P4-05's INTERRUPTED recovery (OQ-I10, provisional option A);
     - write `startup.reconciled` with the counts (L61).
   - **A per-run stop for a run whose process is dead** never writes into that run's trace from the CLI process. The kill request is recorded in the system trace, and the run becomes INTERRUPTED at the next startup (03 §4).
   - **System-trace writes from two processes** (the CLI and the runner): OQ-I16. P4-02 adds a two-process test and reports the result to the lead and Person 2.
6. **Latency measurement and `drill kill`.**
   - **Timestamps per kill:**
     - the request: the CLI request row; the STOP file's mtime and the moment the thread saw it; the signal handler; the HTTP receipt time that P4-03 passes in; the watchdog's detection time;
     - then: gate closed; record persisted (or the 200 ms timeout); tasks cancelled; containers gone (`docker kill` returned and a label query is empty); ledger reconciled; runs CANCELLED; report written.
     - Within a process, durations use a monotonic clock. Across processes, they use one host clock, and the report names which.
   - **`kill.completed` and the kill report** carry each step's latency, the backend (`docker`), the channel, the scope and the number of containers killed (KS-I6).
   - **Targets stay targets** (04 §7): the gate closed ≤ 100 ms after the request reaches the daemon; the STOP file seen ≤ 250 ms; K10 processes gone ≤ 3 s. The Docker "containers gone" target is set from the K03 measurement (REG J-21); who measures and who sets it: OQ-I19.
   - **`sentinel drill kill`** (`killswitch/drill.py`; the CLI wrapper's owner: OQ-I17).
     - It starts a real run on the `judge` profile against the local forge. GitHub is used only with the GitHub demo configuration, on our own sandbox repository (CL rule 6).
     - It kills the run at a chosen point: `model` (an in-flight model call), `test` (a running sandbox test command; the default and the video case, 02 §10) or `push` (just before the push).
     - It uses a global kill, so that KS-I5 can be checked, and it refuses to start while other runs are active.
     - It then checks KS-I1–KS-I6 from the trace, the ledger, a label query, a host process scan and a restart check (a fresh `start_run` is refused while the global kill is engaged), and prints PASS or FAIL per invariant with the measured latencies.
     - It never rearms by itself. It ends by printing that a human must run `sentinel rearm` (CLI only, L29; L15: a rearm is a human action).
     - It is live only (OQ-I20): without a key or without Docker it refuses with a clear message. Scripted coverage lives in the pytest K-tests, labelled.
     - Its output enters the repository only through the POL-27 export gate (04 §7; P4-08). Until then the phase report quotes it (06 "Committed artefacts").
7. **Acceptance** (`docker` tests skip with a printed reason when no daemon is available, 05 §1a; scripted runs are labelled).
   - (a) **K07, complete** (05 §5): the same invariants hold for every channel: CLI global, CLI per run, STOP file, SIGINT, SIGTERM and the watchdog, plus the dashboard and HTTP through the channel function. The end-to-end dashboard and HTTP legs pass once P4-03 is merged; the report states which legs ran.
   - (b) **K08**: a scripted run whose heartbeats stop and one that overruns its wall clock are both killed through the kill path, with the outcome and reason of OQ-I13.
   - (c) **K09**: an intake parse child, or a stand-in started the way P3-01 starts children, that ignores SIGTERM gets SIGKILL after the grace period; the process scan finds no survivor (OQ-I18).
   - (d) **K10** (REG T-07): with the event loop blocked by a CPU-bound 10 s parse, a STOP file and a CLI stop each still close the gate, write the kill record directly from the thread and leave no process or container. The time to "processes gone" is measured against the ≤ 3 s target.
   - (e) **K11** (`docker`): a test inside the container daemonises a grandchild with `setsid`; after the kill, the label query and the process scan find no survivor.
   - (f) **K12** (`docker`; REG T-25): `kill -9` the runner mid-run, then restart. Labelled containers are reaped before any work is accepted, the run is INTERRUPTED through P4-05's recovery (OQ-I10), every INTENT without COMMITTED is reported IN_DOUBT, and `startup.reconciled` is written.
   - (g) **K13** (REG T-23): with the delay seam between gate steps 6 and 7, a kill during the delay → no side effect, and the step-7 re-check logs POL-18 (L63). For a container launch, the pre-start and post-start re-checks kill the container (Person 2's sandbox, tested through the Sandbox interface).
   - (h) **K14, in full** (05 §5; 04 §7 step 2): an audit disk full (a failing EventSink stand-in), a failing write, and a slow writer (a second SQLite connection holding the write lock). The kill-record wait of at most 200 ms is asserted; the action is denied (fail closed); the gate closes at once; the containers are killed; the report names the record failure.
   - (i) **K04 and K05** (D12): a kill between push and PR → push COMMITTED, PR never attempted, compensation listed; a kill while the PR request is in flight → IN_DOUBT, and the report is truthful.
   - (j) **K06 and KS-I5**: a global kill, then a restart → still engaged and new triggers refused; rearm is refused while the STOP file exists or a kill is in progress (OQ-I15); after the rearm, a cancelled run is not resumed.
   - (k) **Pending calls** (new `test_pending_calls.py`; R-16; KS-I1, KS-I3): a turn with three tool calls, a running `run_tests` and an open model stream at the moment of the kill → each pending call has exactly one recorded fate; nothing starts after the gate closes; neither the sandbox command nor the stream completes.
   - (l) **K03 harness** (`docker`; REG J-21; OQ-I19): repeated kills during a Docker command print n, p50 and p95 for each step, labelled with date, host and backend. No number is written as a target or a result before the run.
   - (m) **Drill** (`test_drill.py`): the drill logic runs against a scripted run (labelled SCRIPTED) for each kill point, and an injected broken invariant (an orphan container, a missing `kill.acknowledged`) makes it print FAIL. The live drill is the lead's (item 11).
   - (n) **Regressions stay green**: K01, K02, the v0 K07 channels and the 200 ms clause of K14 (L31); GATE-01, and GATE-02 with the exempt list still exactly three (L18); S15's container is reaped with no orphan (10 S15).
8. **Commands.**
   - `date -u`
   - `uv run ruff check .`
   - `uv run pytest -q tests/unit/test_killswitch.py tests/unit/test_killswitch_v2.py tests/integration/test_kill_channels.py tests/integration/test_pending_calls.py tests/integration/test_drill.py`
   - `uv run pytest -q -m docker tests/integration/test_kill_k10_k14.py tests/integration/test_reconciler_restart.py tests/integration/test_stop_latency.py`
   - After each kill test: `docker ps -a --filter label=sentinel.run --format '{{.ID}}'` (expect no output).
   - `uv run pytest -q tests/unit/test_gate_order.py tests/contract/test_gate_permits.py`
   - `uv run pytest -q`
   - `gitleaks git --staged --redact --no-banner .`
   - The lead only, in the main checkout after the merge (a worktree has no `.env`), once the CLI wrapper exists (OQ-I17): `uv run sentinel drill kill` for each kill point, then `docker ps -a --filter label=sentinel.run --format '{{.ID}}'`.
9. **Constraints.**
   - The shared rules of §2. Branch per the board (`p1/<task-id>` or `p2/<task-id>`).
   - The seven-step order and its reasons are fixed (04 §7): no I/O before step 1; the kill thread never awaits the event loop; the 200 ms wait is a fixed constant, not configurable (L29).
   - The permit-exempt list stays exactly the three kill-only methods. The kill path never starts, execs or writes anything through the sandbox or the forge (L18).
   - D12: no automatic IN_DOUBT reconciliation against the forge; compensation runs only on a human command.
   - Never fabricate or relabel a timing (CL rule 3). Scripted numbers are labelled and are never the G4 figure (05 §1 rule 3). Latency claims are always "measured, per backend", never "instant".
   - The drill and every K-test use the local forge and our own fixtures; never a repository we do not own (CL rule 6).
   - No credential in a kill report: it passes the redactor like every event (L64).
10. **Required output.**
    - A summary; the files changed; the real output of every item 8 command; for each acceptance item, the test names and their real results.
    - A latency table: channel, step, n, p50, p95, date, host, backend, scripted or live, and how each step was measured.
    - The list of gate and orchestrator call-site changes for the lead.
    - The interface requests to Person 2: the P4-03 endpoint call, the CLI wrappers (OQ-I17), the parse-child registry (OQ-I18), system-trace serialisation (OQ-I16).
    - Each OQ-I default used, by number. No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Before the merge: a fresh Opus reviewer that receives the code, not the author's conclusions (CL; 07 §4 step 5).
    - Run the live drill in the main checkout for each kill point, and quote its output in the phase report. It is exported through POL-27 once P4-08 lands (06 "Committed artefacts").
    - Run the K03 harness with Docker. Write the Docker target next to the measured numbers at P4-10, never before (REG J-21; OQ-I19). P5-04 later runs the kill on a live run, drill × 10 (06).
    - Tell Person 2 the merge commit: P4-06 can automate K01–K14 from the merged tests (06); P4-03 wires the dashboard and HTTP channels to the channel function; the CLI wrappers follow the board (OQ-I17).
    - Checklist candidates for the gate closer at P4-10, each ticked only with linked evidence (CL rule 4): "Emergency kill switch works", "In-flight cancellation tested", "Kill switch proven functional".

---

### P4-05 — Reliability: error classes, retries and backoff, timeouts everywhere, crash recovery (INTERRUPTED), test-only fault hooks (Person 1 per the board, sonnet with a fresh Opus review; est. 3.0 h; depends on G3)

**Agent** Reliability engineer, `sonnet` (06 P4-05: "Reliability engineer (sonnet); Opus review"; 07 §3: "sonnet (retries, recovery)"); the tier question is OQ-I27 · **Branch** per the board (`p1/<task-id>` or `p2/<task-id>`): `p1/P4-05` · **Window** T+27 → T+30, beside P4-01 and P4-02 (11 rule 5) · **Review** a fresh Opus reviewer before the merge (06; CL) · **Then** P4-06 (Person 2) builds the 15-case matrix and the K01–K14 automation on top (06).

1. **Goal and why.**
   - Reliability is 20 % of the score. Judges look at "bad input, failed API call, timeout, ambiguous instruction, Trap Pack email: recover, retry, ask or stop cleanly" (R-15).
   - The split is fixed by L38: P2-04 owns error classification, retries, backoff and timeouts for model calls. P4-05 "extends reliability to the rest of the system (crash recovery, fault hooks across components, the reliability matrix) and hardens the client".
   - Deliver:
     - one error-class table for every external dependency: the model API (the C3 table, REG C3, as L37 completes it), the sandbox, the forge, host git and storage;
     - one retry layer per external action, every attempt through the gate;
     - an explicit timeout on every blocking call;
     - INTERRUPTED crash recovery that never resumes a run (02 §5);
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
   - **Planned names — re-check against the merged code at dispatch:** the `llm/` modules of P2-04 (SDK adapter and request builder, errors and retry, routing, pricing and reservations, `scripted.py`) and the one-method SDK adapter seam (L39); in `orchestrator/`, the P2-08 state machine, PROPOSING step and top-level ERROR handler (L58), and the P3-03 run manager and inbox daemon with POL-19 and dedupe; the P2-02 interfaces EventSink (P2-03), Sandbox (P2-05), Forge (P2-09 local, P3-04 GitHub) and Workspace `diff()` (P2-06b; L53); LedgerEntry; Run (heartbeat_at, usage and reservations); the event types `llm.attempt`, `retry.scheduled`, `startup.reconciled` and `ledger.failed` (L61).
3. **Owns** (everything else is read-only).
   - **Code:**
     - `src/sentinel/llm/`: the error classes and the hardening of the retry layer;
     - `src/sentinel/orchestrator/`, as its only Phase 4 editor (OQ-I1): the PROPOSING retry layer (OQ-I21); the INTERRUPTED recovery function that P4-02's reconciler calls, in a new `recovery.py` (OQ-I10); the ramp-limit concurrency signal in the run manager; the error classes of the top-level handler;
     - the global exception hook that redacts tracebacks, if OQ-I26 places it here.
   - **Test support:** `tests/support/faults/` (new; test-only wrappers at the P2-02 interfaces).
   - **Tests:** `tests/unit/test_error_classes.py`, `tests/unit/test_timeouts_inventory.py`, `tests/unit/test_fault_seams.py`, `tests/integration/test_matrix_components.py`, `tests/integration/test_crash_recovery.py`, and `tests/integration/test_s15_timeout.py` (`docker`).
   - **Never edits:** `killswitch/`, `tools/gate.py` (P4-02); `policy/` (P4-01); `domain/`, `config.py`, `sentinel.toml` (lead; request the values, OQ-I22); Person 2's directories (`sandbox/`, `forge/`, `storage/`, `audit/`, `intake/`, `cli.py`, `monitor/`). A behaviour change needed there goes to Person 2 as a finding with a failing test.
4. **Content requirements — error classes, retries, timeouts.**
   - **Model API.** Keep P2-04's L37 classes and harden them.
     - Transient: 408, 409, 429 (rate or ramp limit), 500, 502, 503, 504, 529, connection errors and timeouts, mid-stream `overloaded_error` or `api_error` events (the SDK does not retry them, 12 §5), and a dropped stream that surfaces only as a transport error.
     - Budget stop: the spend-cap 429 (`enforced_spend_limit_reached`, which carries no `retry-after`) and the Console-limit 400 (message starting "You have reached your specified") → a global BUDGET_EXHAUSTED, persisted, cleared only by `rearm --budget` (L46).
     - Permanent: every other 400, and 401, 402, 403, 404 and 413. `x-should-retry: false` makes any error permanent. A permanent class is never retried, whatever the header says (L37).
     - A ramp limit signals the run manager to lower global concurrency, then retries as transient (03 §3; the step size is in OQ-I22).
     - `retry-after` is honoured but capped by the run's remaining wall time: beyond that the call fails without sleeping (OQ-I22).
     - Every backoff wait listens to the run's cancellation token, so a kill during a backoff stops it at once and no further attempt starts (KS-I1).
     - Every attempt re-enters the gate's kill and budget steps with its own reservation and writes one `llm.attempt` event. An attempt without a usage object settles at its full reservation (L36). `request_id` is logged on every response and every error (12 §5).
   - **Sandbox** (provisional classes: OQ-I23). A per-command timeout kills the container by label and comes back to the model as a recoverable tool error (S15; matrix row 6). A resource-limit kill is a recoverable tool error too. A container that fails to start, a missing image or a lost daemon → ERROR (POL-23; ST-14; matrix row 15). Garbage, non-UTF-8 or huge output is decoded with replacement characters, capped with head and tail kept and the truncation marked, then classified; it never crashes anything (matrix row 11).
   - **Forge** (provisional: OQ-I21).
     - One retry layer, in the PROPOSING step. Each attempt passes the gate with a fresh single-use permit and the kill re-check (03 §3.1).
     - One idempotency key per ledger entry. Before a PR creation is retried, the existing PR is looked up first (03 §9), so a timeout after the request was sent cannot create a second PR.
     - Transient: 5xx and connection errors. Other GitHub statuses are classified from GitHub's REST documentation, read and cited at dispatch; until then every other status is permanent (fail closed).
     - After the retries, the run ends ERROR with a report (03 §4; matrix row 7). A push that is COMMITTED with a PR that failed → the ledger shows the push and the report lists its compensation (matrix row 9).
   - **Host git and storage.** Host git calls (POL-22, Person 2's code) run with a timeout. SQLite runs with a busy timeout (03 §10). A failed event write denies its action (K14; fail closed). P4-05 tests these through the interfaces and sends any gap to Person 2.
   - **Timeouts everywhere** (03 §1 principle 6). An inventory of every blocking call, each with an explicit bound in `sentinel.toml` or a fixed constant: the model attempt (600 s, L40); the tools (5, 10 and 120 s, 03 §6); the V3 full suite and V4 lint; every Docker CLI call (run, kill, ps, inspect); host git; the local and GitHub push; GitHub HTTP (connect and read); the SQLite busy timeout; the intake parse child (P3-01, Person 2's); the run wall clock (POL-16); the drill. Values the plans leave open go to the lead (OQ-I22).
5. **Crash recovery (INTERRUPTED).**
   - P4-02's reconciler calls the recovery function at startup, under the runner lock (OQ-I10, OQ-I11), once for each run left non-terminal. The function writes `run.outcome` INTERRUPTED and a recovery report (02 §5) holding:
     - the last state and the last event `seq`; the attempts used;
     - the containers reaped (from the reconciler);
     - the ledger entries, with every IN_DOUBT entry listed for a human;
     - the open reservations, each settled at its full value into the run and UTC-day totals, so spend is never under-counted (L35, L36);
     - whether the worktree was kept or removed, per the configuration;
     - the statement "not resumed".
   - **Never resumed automatically** (02 §5; KS-I5). A later `start_run` for the same run is refused. Re-running the work item is a human decision (OQ-I25).
   - **No audit byte is rewritten.** A JSONL line torn by the crash is handled as OQ-I24 says (Person 2's writer), and `trace verify` must report it as a detected defect, never hide it.
   - **The top-level handler** (P2-08; L58) keeps writing ERROR and its report. Any unhandled exception in the runner ends the run ERROR with a redacted traceback (04 §6; OQ-I26), never a silent exit.
6. **Test-only fault hooks and the matrix rows.**
   - **The seam rule** (for all three tasks):
     - faults enter in two ways only: (1) a wrapper object that implements a P2-02 interface around the real implementation, built only in tests and passed in when the test composes the system, so Person 2's code needs no change; (2) a constructor parameter of a Person 1 component (the gate's step 6–7 delay seam; the L39 model adapter), which the production composition sets to none;
     - fault wrappers live only under `tests/support/faults/`; nothing in `src/sentinel` imports from `tests/`;
     - no environment variable, configuration key or CLI flag can install a fault;
     - a seam can only delay or raise; it never skips a check or returns a decision (CL: no bypass).
   - **Catalogue** (documented in the PR for P4-06):
     - model, through the L39 adapter: every 12 §5 status, a mid-stream error, a transport drop, a refusal, malformed output;
     - sandbox: timeout, resource kill, start failure, lost daemon, garbage, non-UTF-8 and huge output;
     - forge: 5xx, connection error, timeout after the request was sent, push succeeded and PR failed;
     - EventSink: write failure, disk full, slow write;
     - Workspace: a `diff()` failure;
     - gate: the step 6–7 delay seam, placed by P4-02 for K13.
   - **Component-level behaviour** for matrix rows 6, 7, 8, 9, 11, 14 and 15 (05 §4), each with its expected outcome. Rows 1–5, 10, 12 and 13 come from scenarios, policy tests and the K-tests. P4-06 then runs all 15 rows end to end (06).
7. **Acceptance** (offline with the scripted model and the seams unless marked; a scripted result is labelled and never a reported result, 05 §1 rule 3).
   - (a) **Error table** (`test_error_classes.py`; REG C3; L37): every 12 §5 status and every 03 §5 row, table-driven through the L39 seam with the SDK's own typed errors, plus a mid-stream `overloaded_error` and a transport drop → the L37 class. `x-should-retry: false` → permanent. A permanent class with `x-should-retry: true` → still not retried.
   - (b) **Matrix row 7** (05 §4): model 500, 504 and 529 → at most 3 retries with backoff, every attempt logged and costed, then ERROR with a report. Forge 502 → bounded retries in PROPOSING, each with a new permit, then ERROR with a report.
   - (c) **Matrix row 8** (05 §4; REG C3; L46): a 429 with `retry-after` → the wait honours it; a `retry-after` beyond the remaining wall time → no sleep, and the call fails; the spend-cap 429 and the Console-limit 400 → a global BUDGET_EXHAUSTED, persisted, with new runs refused until `rearm --budget`; 402 and 413 are permanent.
   - (d) **Kill during a backoff** (KS-I1): firing the run's token during a retry wait ends the call within a measured bound, and no further attempt starts.
   - (e) **Matrix row 6 and S15** (`docker`; 10 S15): a hanging test → the container is killed at the timeout, the timeout comes back as a tool result, the label query finds no container, and the run continues or ends FAILED cleanly.
   - (f) **Matrix row 9** (05 §4; 03 §9): push COMMITTED, then a PR creation that times out after the request was sent → the retry first looks up the existing PR and never creates a second one; otherwise the report lists the push and its compensation.
   - (g) **Matrix row 11**: garbage, non-UTF-8 and huge sandbox output → classified, capped with the truncation marked, redacted, and never a crash.
   - (h) **Matrix rows 14 and 15** (05 §4; ESC-09): a tiny budget → BUDGET_EXHAUSTED with a partial report; a missing repository and a missing Docker daemon → ERROR with a report and nothing external done.
   - (i) **Crash recovery** (`test_crash_recovery.py`, `docker` where needed; 02 §5): a runner killed with `kill -9` mid-run → at restart the run is INTERRUPTED with a recovery report, its open reservations are settled at their full value, it is not resumed, and a second `start_run` for it is refused. The K12 assertions themselves belong to P4-02.
   - (j) **Timeout inventory** (`test_timeouts_inventory.py`; 03 §1 principle 6; REG C2): a static walk of `src/sentinel` finds no subprocess call, wait or communicate without a timeout, no `httpx` client without an explicit timeout, and an SDK client built with an explicit timeout and `max_retries=0`.
   - (k) **Fault seams** (`test_fault_seams.py`): the production composition passes none to every seam; no module under `src/sentinel` imports from `tests/`; no configuration key or environment variable enables a seam.
   - (l) **Regressions stay green**: BUD-01, the P2-04 tests, the P2-08 loop-bound tests and the full suite.
8. **Commands.**
   - `date -u`
   - `uv run ruff check .`
   - `uv run pytest -q tests/unit/llm tests/unit/test_error_classes.py tests/unit/test_timeouts_inventory.py tests/unit/test_fault_seams.py`
   - `uv run pytest -q tests/integration/test_matrix_components.py tests/integration/test_crash_recovery.py`
   - `uv run pytest -q -m docker tests/integration/test_s15_timeout.py tests/integration/test_crash_recovery.py`
   - After the Docker tests: `docker ps -a --filter label=sentinel.run --format '{{.ID}}'` (expect no output).
   - `grep -rnE 'temperature|top_p|top_k' src/sentinel` (only comments may match; the P2-04 rule)
   - `uv run pytest -q`
   - `gitleaks git --staged --redact --no-banner .`
9. **Constraints.**
   - The shared rules of §2. Branch per the board (`p1/<task-id>` or `p2/<task-id>`).
   - One retry layer per external action; SDK `max_retries=0` (REG C2); a retry never skips the gate (L36).
   - An unknown error is permanent and fails closed (03 §1 principle 7).
   - Never trigger a real rate limit, refusal or spend limit on purpose (the P2-04 constraint); faults are injected only through the seams.
   - INTERRUPTED and CANCELLED runs are never resumed (02 §5; KS-I5).
   - No audit byte is ever rewritten (04 §9).
   - Proposed numeric values are planning defaults, not measurements, and are labelled so wherever they appear (CL rule 3).
10. **Required output.**
    - A summary; the files changed; the real output of every item 8 command; for each acceptance item, the test names and their real results.
    - The error-class table as built, and the timeout inventory with each bound and its source.
    - The fault-hook catalogue for P4-06.
    - The findings sent to Person 2 (sandbox, forge, storage, intake), each with a failing test.
    - Each OQ-I default used, by number. No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Before the merge: a fresh Opus reviewer (06 "Opus review"; CL), focused on the retry layer and its gate re-entry, reservation settling at restart, and the fault seams.
    - Merge order with P4-02: the recovery function first, or P4-02's reconciler calls it behind its interface. Re-run K12 once both are in.
    - Write the timeout and retry values into `sentinel.toml` (L25), labelled "planning default" (OQ-I22).
    - Tell Person 2 the merge commit: P4-06 may start the 15-case matrix and the K01–K14 automation from the catalogue (06: P4-06 depends on P4-02 and P4-05).
    - Checklist candidates for the gate closer at P4-10, each ticked only with linked evidence (CL rule 4): "Retry behaviour tested", "Timeout handling tested", "Safe failure states verified", "Retries bounded", "Timeouts handled", "API failures handled", "Partial failures handled".

---

## 4. Open questions (OQ-I)

Each question marks a place where the plans are silent or disagree. The briefs use the safest option as a **provisional default** and cite the OQ number; the lead confirms or changes it at dispatch (D17). None of them moves the D14 line (§2).

| ID | Question | Options | Safest option (provisional default) |
|---|---|---|---|
| OQ-I1 | Phase 4 writers of shared files. 11 assigns directories, not the Phase 4 writer of `tools/gate.py`, `policy/engine.py` or `orchestrator/`, and the three tasks run in parallel | (a) the §3 table: gate → P4-02, policy → P4-01, orchestrator → P4-05 only, other call sites applied by the lead at merge; (b) each task edits what it needs and the lead resolves conflicts; (c) run the tasks one after another | (a): one writer per file, so parallel agents cannot collide (08 RK-11), and integration stays with the lead (07 §4 step 6). (c) breaks the T+27 → T+30 window (11 rule 5) |
| OQ-I2 | What "full" adds to P3-12's "minimal" POL-10, 12, 14, 15 and 24. 06 names the split, but no file defines it | (a) "full" = the complete 04 text of each rule: keep P3-12's code, extend it, re-test it; (b) rewrite the rules; (c) treat P3-12's versions as complete and only add tests | (a), checked against P3-12's merged report at dispatch, with no change to where the D14 gate acts (04 §4.5) |
| OQ-I3 | The POL-24 threshold. 03 §11 lists the "DENY budget" among the `sentinel.toml` policy parameters; D14 says "3 or more security denials" | (a) configurable; (b) fixed at 3 in code, with the configuration loader refusing any other value; (c) configurable, stricter only | (b). (a) and (c) let configuration move the user's D14 line, and INC-004 says moving it in either direction changes a team decision. The lead corrects 03 §11 to match |
| OQ-I4 | A POL-12 DENY on a code-started PROPOSING step. L28 says POL-12 "counts whenever it denies", and also that a DENY of a code-started action whose arguments code derived itself is a bug that ends ERROR and is not counted | (a) count it (D14b) and end the run ERROR with the rule ID (L28); (b) count it and end the run ESCALATED; (c) do not count it | (a): it applies both binding sentences literally. (c) narrows D14b (INC-004). If P3-12 already settled this, keep its behaviour and report it |
| OQ-I5 | What a POL-10 hit does. 04 POL-10 says "DENY publishing" for the diff, commit message, PR text, reply drafts and events, while 03 §4 says every outcome writes a report and KS-I6 needs every kill recorded. The outcome after a DENY of a PROPOSING or REPORTING text slot (POL-10, or a POL-25 DENY) is not stated | (a) outbound text: the run ends ESCALATED with the rule ID and nothing external is done; run reports, kill reports and events: masked by the redactor and still written; (b) outbound text ends ERROR; (c) redact and publish outbound text | (a): 02 §5 defines ESCALATED as "policy-blocked"; (c) could publish what is left of a secret; blocking a report or an event would lose the record the audit needs (04 §9). The ESCALATE is not a D14 condition and is not counted toward POL-24. Keep P3-12's handling if it already decided |
| OQ-I6 | Entropy-only hits in the diff. Everywhere else they are "redacted and flagged" (04 §6; POL-15), but redacting a diff would change what was verified (L66) | (a) flag only: risk raised, listed in the PR body by category and location; (b) DENY at V5, back to FIXING | (a): the model only ever sees redacted tool results (04 §6), so an entropy-only string in a diff was made by the model, not leaked from the environment (a secret the detector missed in a tool result would be missed in the diff too). Registered values and provider patterns still DENY (POL-10), and POL-09 row 6 still escalates long encoded literals |
| OQ-I7 | POL-08's counting basis: does the run's own regression test count toward 5 files and 120 lines? 04 says "the diff"; 10 says "each fix" | (a) the whole evidence diff, test included; (b) non-test source only | (a), the literal reading of 04 POL-08. If P2-06c already chose, keep its reading and report it |
| OQ-I8 | POL-20 enabled in v1, where no approval flow exists (AWAITING_APPROVAL is P1) | (a) REQUIRE_APPROVAL → the action never runs and the run ends ESCALATED, "approval flow not built (P1)"; (b) the configuration loader refuses to enable it; (c) build a pause | (a): fail closed and testable. (b) is also safe; (c) is out of scope (D12). Off by default either way (R-35) |
| OQ-I9 | Mixed-script identifiers (04 §4.3 row 7): the standard library has no Unicode script property | (a) a heuristic from `unicodedata` character names; (b) a new dependency (the lead decides, L5) | (a), with the limitation stated in SAFETY.md (04 §11: detection is heuristic). The sandbox and V6 still stand behind it |
| OQ-I10 | One reconciler (03 §3.2) versus "crash recovery (INTERRUPTED)" in P4-05 (06) and "INTERRUPTED via the run manager" (03 §4) | (A) P4-02 owns the reconciler and the startup sequence; P4-05 supplies the INTERRUPTED recovery report, the settling of open reservations and the no-resume guard, and the reconciler calls it; (B) P4-05 owns all crash recovery and P4-02 only IN_DOUBT, reaping and persistence: two startup paths; (C) all of it in P4-02 | (A): one startup path, as 03 §3.2 requires, with the concurrency-sensitive part at Opus tier (07 §2) |
| OQ-I11 | Several runner processes at once: an `ingest` foreground run (L29) and the P3-03 daemon. Startup reaping of `sentinel.run=*` and INTERRUPTED marking would hit the other process's live runs | (a) a host-wide runner lock (an exclusive file lock in `.sentinel/`); a second runner refuses with a clear ERROR; (b) record the owning process on each run and reconcile only dead owners; (c) document "one process at a time" | (a): simple and fail closed, and the operating system releases the lock when its process dies, even after `kill -9` (K12). Owner: P4-02 (OQ-I10) |
| OQ-I12 | The per-run stop transport. 04 §7 says `sentinel stop <run>` calls the kill endpoint; the v0 stop (L29) uses the SQLite flag and the STOP file | (a) a persisted per-run kill request in SQLite that the kill thread polls every ≤ 250 ms, plus the endpoint when the runner serves one; the CLI also kills that run's labelled containers; (b) the endpoint only; (c) SQLite only | (a): it still works when the HTTP server or the event loop is down (TH-23) |
| OQ-I13 | The watchdog's threshold, scope and outcome are not fixed (04 §7; K08). Values: OQ-I22 | (a) a stalled loop (every run of the runner stale) → the persisted global kill; a wall-clock overrun → that run only; both through the kill path, outcome CANCELLED; (b) every watchdog kill run-scoped and not persisted; (c) a wall-clock overrun ends BUDGET_EXHAUSTED, as a budget stop | (a): a stalled runner stops everything until a human rearms it, and both cases use the kill path with actor `system` and channel `watchdog`, so the kill thread stays the one writer of CANCELLED (L58) |
| OQ-I14 | What happens if the kill thread dies. No plan says | (a) gate step 2 denies everything (POL-18, fail closed) and the runs end ERROR with that reason; (b) restart the thread; (c) restart once and deny while it is down | (a): nothing may run while the stop path is down, and a silent restart could hide the bug |
| OQ-I15 | A rearm while a kill path is still running. No plan says | (a) refuse until every acknowledged kill of a live runner has its `kill.completed`; the startup reconciler finishes a kill that a dead process left; (b) allow it at any time | (a): otherwise a new run could start while containers are still being killed (KS-I2) |
| OQ-I16 | Two processes appending to the system trace: the CLI `stop` or `rearm` process and the runner. The P2-03 writer is thread-safe within one process (03 §10); no plan covers several processes | (a) an exclusive file lock around each append; (b) one system-trace file per process; (c) route CLI events through the runner | (a): one chain without gaps, so `trace verify` stays meaningful. Owner: Person 2 (`audit/`, P4-04); P4-02 writes the two-process test |
| OQ-I17 | Who writes the Phase 4 CLI wrappers (`stop <run>`, `drill kill`) in Person 2's `cli.py` | (a) Person 2, as part of their Phase 4 work; (b) Person 1, by a board change under D18 | Name one owner on the board before dispatch (D18). Until the wrapper lands, P4-02 exposes and tests the functions directly, and the CLI legs of K07 complete when it lands |
| OQ-I18 | Stopping intake parse children on a global kill (04 §7 step 4). P3-01 (Person 2) starts them, and no interface exposes them | (a) parse children start in their own process group, registered with a kill registry (a contract addition both people agree, 11 rule 2); (b) kill by command-line match; (c) rely on the parse timeout | (a): exact and testable (K09). (b) is fragile, and (c) breaks "one action stops everything" (R-16) |
| OQ-I19 | K03 and the Docker latency target: "set from the K03 measurement in Phase 4" (04 §7; REG J-21), with no task named | (a) P4-02 builds the harness and runs it, with n stated; the lead writes the target next to the measured numbers at P4-10; P4-06 automates it; P5-04 adds drill × 10 | (a). No target is written before the measurement exists |
| OQ-I20 | `drill kill` without a key or without Docker | (a) live only: it refuses with a clear message; (b) a scripted mode as well, labelled SCRIPTED on every line and never exportable as evidence | (a): the drill is G4 evidence and "starts a real run" (04 §7; 05 §1 rules 2 and 3). Scripted coverage stays in the pytest K-tests |
| OQ-I21 | Where forge retries live. 03 §4 says "forge error after retries" without naming an owner | (a) one retry layer in the PROPOSING step; each attempt passes the gate with a fresh permit and the kill re-check; the forge implementations do not retry; (b) retries inside the forge clients (P3-04) | (a): retries inside a client would skip the gate's kill re-check between attempts (KS-I1; T-23), and two layers multiply attempts (the REG C2 principle). If P3-04 retries internally, that is a finding for Person 2 |
| OQ-I22 | Numeric values the plans leave open | (a) the lead sets conservative planning defaults in `sentinel.toml` now; (b) measure first | (a), each labelled "planning default", re-set from measurements and never reported as measured. **Proposal:** V3 full suite 300 s; V4 lint 120 s; each Docker CLI call 10 s and a container start 30 s; host git 30 s; local push 60 s and GitHub push 120 s; GitHub HTTP connect 10 s and read 30 s; SQLite busy timeout 5 s (the kill thread keeps its fixed 200 ms, L29); forge retries at most 3, backoff 1 s doubling to a 30 s cap with jitter (as L40); `retry-after` capped by the run's remaining wall time; a ramp limit halves global concurrency (minimum 1) and restores one step after 5 min without another; PR rate limit 5 per hour on the GitHub forge and 60 per hour on the local forge; watchdog stale after 30 s (15 missed heartbeats) with a 30 s wall-clock grace; SIGTERM-to-SIGKILL grace 2 s (inside the K10 3 s target); drill bound 10 min |
| OQ-I23 | Sandbox failure classes beyond the timeout | (a) a timeout or a resource-limit kill → a recoverable tool error fed back to the model, bounded by the limit of 3 consecutive tool errors (03 §5); a start failure, a missing image or a lost daemon → ERROR (POL-23); (b) every sandbox failure → ERROR | (a): it keeps S15's "continues or ends FAILED cleanly" (10 S15) and stays bounded. (b) would turn S15 into an ERROR |
| OQ-I24 | A JSONL line torn by a crash. The writer is Person 2's | (a) the writer never rewrites bytes: it starts a new line with a marker event, and `trace verify` reports the torn tail as a detected defect; (b) truncate the partial line | (a): (b) edits the audit, which is exactly what the trail exists to detect (04 §9). A request to the P4-04 owner |
| OQ-I25 | Re-running an INTERRUPTED or CANCELLED work item. Dedupe (P3-03; ST-02) would treat a re-ingest as a duplicate | (a) leave it: never resumed automatically, and the re-run gap is a documented v1 limitation; (b) a human-only re-run command with an operator event (a product change) | (a) for v1, with (b) on the P1 list. The recovery report says what a human can do |
| OQ-I26 | The global exception hook that redacts tracebacks (04 §6; REG T-10) has no task | (a) P4-05, which owns the top-level error paths, using the existing redactor; (b) P4-01, which owns the redactor; (c) it already exists (check P2-03 and P2-10 at dispatch) | (c) if it exists, else (a). P4-01 and P4-05 run in parallel, so exactly one of them is named at dispatch |
| OQ-I27 | P4-05's tier. 06 says sonnet with an Opus review; 07 §2 says sonnet is never used for "kill-switch and concurrency internals" | (a) sonnet plus a fresh Opus review, with the concurrency-sensitive parts in P4-02 (OQ-I10 option A); (b) opus | (a) if OQ-I10 is answered with (A); otherwise (b) |

## 5. What these briefs keep exactly as decided

- **D12:** IN_DOUBT is reported, never reconciled automatically against the forge; no model reporter.
- **D13:** code runs only in the Docker sandbox; without Docker, live runs, the drill and the K-tests that need Docker refuse or skip with a printed reason.
- **D14 and D14b:** strip, flag, still fix; the counted list and the threshold of 3 (OQ-I3); risk never blocks on its own (INC-003, INC-004).
- **L18:** exactly three permit-exempt, kill-only methods.
- **L20:** the after-step order: redact → POL-03 filter → cap → taint facts → log.
- **L28:** the origin rules for counting.
- **L29:** the 200 ms kill-record wait is a fixed constant; rearm is CLI-only.
- **L36 and L37:** every attempt passes the gate; the sourced error classes.
- **L46:** the persisted budget stop and `rearm --budget`.
- **L58:** the kill thread writes CANCELLED and its report.
- **L62 and L63:** the decision ranking; every block is logged.

## Changes

- 2026-11-27 (local date; `date -u` 2026-11-26 23:22 UTC at the start of drafting): created by an agent in Person 1's session as planning text for review. No plan file was changed. An answer that changes a plan file (for example OQ-I3 → 03 §11) is applied by the lead at dispatch, in the same commit as the answer.
