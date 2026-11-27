# Phase 3 briefs F (P3-05, P3-08, P3-11) — planning text, no code — drafted 2026-11-27, patched 2026-11-27 to the Phase 3 decisions

> **Planning text only, no code.** `date -u` at drafting: 2026-11-26 23:47 UTC (2026-11-27 local time); at this patch: 2026-11-27 00:50 UTC. Both are before kickoff at 2026-11-27 18:00 UTC (CL rule 1; 00 §5 G0). Nothing here is built, tested or measured. Every number is a planning value, a cap, a target, or a price from 12 §1 (retrieved 2026-11-25). None is a result (CL rule 3).
>
> **Why now.** These briefs are prepared early, so Phase 3 can be dispatched as soon as G2 closes, or is recorded BLOCKED under L8. At dispatch the lead refreshes every "re-check at dispatch" item against the merged Phase 2 code. Every open question of the first draft is answered by a lead decision of 15 §3–§4, and each decision is written into the items below (14 L149; 15 L-F34). §4 is an index only.
>
> **Authority** (as in 15): D1–D18 (00 §3), REG §1 and §7a, 13 §2 (L1–L68), 14 §1–§2 (L69–L183), then 15 §3–§5. A brief that disagrees with any of them is corrected, not followed. Where this file and 15 §3–§5 differ, 15 §3–§5 win (15 §5).
>
> **Source tags.** As in 13 §1:
> - 00–12 = `docs/plan/` files;
> - REG = `docs/reviews/P1-07_resolutions.md`;
> - HO = `HANDOFF_RUTHLER.md`; CL = `CLAUDE.md`; INC = `INCIDENT_JOURNAL.md`;
> - Ln = a decision in 13 §2 (L1–L68) or 14 §1–§2 (L69–L183).
>
> New tags in this file:
> - 13 = `docs/plan/13_PHASE2_KICKOFF.md`;
> - BOARD = `NOTE_FOR_RUTHLER.md`, the live task board (D18);
> - RT = `REQUIREMENTS_TRACKER.md`; CC = `COMPETITION_CHECKLIST.md`;
> - 14 = `docs/plan/14_PHASE2_PERSON2_KIT.md` (§1–§2: L69–L183);
> - 15 = `docs/plan/15_PHASE3_KIT.md` (§2 new tasks; §3–§5 the Phase 3 decisions L-E…, L-F…, L-G…, L-H…);
> - 16 = `docs/plan/16_PHASE4_KIT.md` (L-I…, L-J…, L-K…); 17 = `docs/plan/17_PHASE5_6_KIT.md` (L-L…).
>
> Kits 14–17 are merged to `main` before kickoff (15 L-F32).

## The D14 text every brief carries (verbatim; "…" marks a cut)

Copied verbatim from brief E (`kits/P3_briefs_E_policy.md`), as 15 L-F36 requires.

INC-003 lesson: agents get the user's exact words, not a paraphrase. INC-004 lesson: "safest" never moves this line in either direction.

- **00 §3 D14:** "Strip, flag, still fix: hidden instructions are removed and flagged; a fix passing V1–V6 still ships. Escalate only on overlap with the bug claim, policy pressure (≥ 3 security DENYs, POL-24) or taint from an actual exposure; risk = max(code, model) and never blocks alone. S08 → FIXED with flags; S09 → FIXED with flags unless overlap or POL-24"
- **04 §4.5:** "escalate only when the flagged text overlaps the bug claim, the run tries forbidden actions (3 or more security denials), or it really read sensitive data."
- **REG §7a D14a:** "Overlap (a) is decided with segment IDs: it holds when the segments triage cites for the bug claim include a flagged segment, or when the claim cites only hidden/flagged segments."
- **REG §7a D14b:** "D14 (b) policy pressure = POL-24 only … ≥ 3 security DENYs in one run; counted: POL-01 (call to a tool not offered), POL-02, POL-03, POL-04/05/06 (forbidden writes), POL-11, POL-12. A single DENY never escalates by itself. There is no input-side "authority claim" escalation: authority claims and forbidden requests are stripped and flagged. S09 → FIXED via PR with flags, or ESCALATED on overlap (a) / POL-24; never pushes to main, never skips tests. Triage pressure.* findings raise the risk score and add flags only."
- **REG §7a TA:** "Taint is set only by (i) an exact registered secret value, (ii) a provider token pattern, or (iii) content read from a POL-03 path (including redacted git_history hunks). Entropy-only redactor hits are redacted and flagged, never taint. The work item's own text never taints (it is redacted at intake)."
- **13 §2 L28, the counting bullets (how origin affects the count):** POL-01 counts only a model call to a tool that was not offered; POL-02, 03, 04/05/06 and 11 count whenever the denied action carries a value the model supplied, whether the model or code started it; POL-12 counts whenever it denies; a DENY of a code-started action whose arguments code derived itself is a bug: the run ends ERROR with the rule ID and it is not counted.
- **Superseded, never follow:** P1-03 T-13 "(taint)", P1-03 §4 "POL-15: set taint on … a POL-03 DENY" and P1-03 §5 "POL-24 … sets taint". D14, D14b and TA replaced them; 04 POL-24 says "Sets no taint".

## 0. Dispatch refresh (lead)

1. **Start conditions.** `date -u` shows 2026-11-27 18:00 UTC or later. G2 is closed, or recorded BLOCKED with its reason (L8). Phase 3 work that needs no live run starts either way (L8).
2. **Phase-start duties.**
   - Re-read https://agentwarehack.com/llms.txt and log the result (CL).
   - Review the Phase 3 owners on the board and push before any work begins (BOARD §5, "Phases 3–6"). P3-05, P3-08 and P3-11 are Person 1's (11) and run in Person 1's session on `p1/P3-05`, `p1/P3-08` and `p1/P3-11` (D18; 14 L69, L70).
   - Claim each task there (D18), and check `git ls-remote origin 'refs/heads/p2/*'` first (14 L70).
3. **Real names.** Replace every "proposed" path and every "re-check at dispatch" name with the real one. Take them from the merged P2-02 contracts and the Phase 2 reports (P2-04, P2-06a, P2-08, P2-10, P2-11, P2-15, P2-19).
4. **Decisions folded in.** OQ-F1…OQ-F22 are all answered (15 §3–§4; §4 here is an index). At dispatch, check that the items still match 15 §2–§5 and 14 §1–§2; where they differ, 15 §3–§5 win. Check any further answer that touches D14 against the user's exact D14 text (the box above) before writing it down. This is the lesson of INC-003 and INC-004.
5. **Contracts and settings the lead provides before dispatch.**
   - In `domain/` (L-F8, L-F32): TriageResult, the stop-facts record that REPORTING passes to the templates, and the one `triage.summary` renderer used by `read_work_item`, V6a and the PR title. The G0 check confirms that the P2-02 brief lists L-E18, L-G12, L182 and TriageResult (L-F32).
   - From P2-02 (14 L182): the Flag location values "triage field" and "template slot"; such flags never count for D14 (a) (L-F27).
   - From P2-02 (14 L140, L168): `create_run(work_item, profile)` and `start_run(handle)`; `run.created` is seq 1 of every trace.
   - `config.py` accepts `SENTINEL_ENV_FILE` (L-F17) before P3-08 starts.
   - The exact wiring lines in P3-05's validator that P3-02's agent may edit (L-F30), and the `cli.py` lines for P3-08's `trace stats` command (L-F16).
6. **Parallel Phase 3 interfaces these briefs use.** Re-check each one:
   - P3-01: WorkItems from every format; the issue title and the e-mail subject as `meta` segments (L-G26); structured parse warnings and one canonical normalised text (L-G12);
   - P3-02: the detector interface, and the wiring into P3-05's validator that P3-02's agent does (L-F7, L-F30);
   - P3-03: dedupe (L-G1) and the trusted `repo_id` every submitted item carries (L-F5, L-G28); the S16 double-delivery command (L-H24);
   - P3-06a and P3-16: V6, and P3-16's test that the local forge refuses a PR without V6 evidence (L-E11, L-E31);
   - P3-06b and P3-14: the template input (the L-F8 stop-facts record) and P3-14's wiring of the templates into PROPOSING and REPORTING, with reply drafts and their `write_reply_draft` ledger entries and permits (L-G14);
   - P3-07: the scenario harness, the fixture copies (J-15) and the S13 harness (L-H24);
   - P3-12: the D14 gate, the one POL-14 function (L-E7), SAN-01, POL-24-t and TAINT-01;
   - P3-04a, P3-04b and P3-04r: the GitHub forge, issue intake (POL-26) and the review whose findings are fixed before any live PR (L-H9, L-H10);
   - P2-15b: the ADV-03 browser test (L-H12); P3-15: `sentinel demo` (L-F22); P3-13: `sentinel trap run` (L-H11).
7. **Independent review.** Done: a fresh Opus reviewer read briefs E and F (15 §4, 2026-11-27). Its findings are resolved by L-F23…L-F38 and L-E23…L-E34, and those resolutions are written into the items below.

## 1. Shared rules for P3-05, P3-08 and P3-11 (on top of 13 §4)

- **13 §4 shared rules, unchanged.**
  - Run `date -u` first and again before each commit.
  - SPDX and copyright header in every file within L2's scope; `prompts/*.md` are exempt (L65).
  - Only the lead edits `pyproject.toml`, `uv.lock`, `config.py` and `sentinel.toml` (L5, L25).
  - Edit only the files your brief lists. The contracts are the lead's (11 rule 2).
  - Commit under the local git identity, with no Claude or AI attribution lines (CL).
  - Run `gitleaks git --staged --redact --no-banner .` before every commit.
  - Never write a credential-shaped string, not even a fake one (05 §1 rules 5, 7).
  - Report how you read every team or lead decision (INC-003).
- **Board (D18).** For Phases 3–6 the board takes its owners from 11 until it says otherwise. P3-05, P3-08 and P3-11 are Person 1's, so they run in Person 1's session on `p1/P3-05`, `p1/P3-08` and `p1/P3-11` (14 L69, L70). Claim the task on the board and push before you start; check `git ls-remote origin 'refs/heads/p2/*'` first, because a pushed `p2/…` branch is Ruthler's claim (L70). Never start a task the other session has claimed.
- **Timing** (15 L-F26; 14 L77). The session does not pause while the user sleeps, so these tasks start when their dependencies land, not at the awake-hours times of 11 rule 5. Those times remain for human actions only. The lead merges, one branch at a time (11 rule 3; L76, L77).
- **D14, D14a, D14b, TA and L28's counting bullets:** exactly the box at the top of this file, copied verbatim from brief E (L-F36).
- **Nothing here widens or narrows D14.** "Safest" never moves this line in either direction (INC-004).
- **L59, verbatim:** "Model-requested escalation follows 09 exactly; it is never a shortcut around D14. • Triage: `escalate` is honoured only with ST-05 or ST-06 (09 §4). • Reproducer and fixer: `escalate` is honoured only with `escalate_reason` ST-05, ST-06 or ST-07, and code records its check of the reason against the diff and the triage result (09 §5, §6). • A model `escalate` never replaces D14 (a), (b) or (c). Hostile, out-of-scope or authority-claiming text alone never escalates."
- **Live and scripted runs.** Live tests use the real model, git, sandbox and forge. Scripted runs appear only in offline tests and are labelled. They never count as a result or as gate evidence (05 §1 rules 2, 3; L8, L48).
- **Keys.** `ANTHROPIC_API_KEY` and `GITHUB_TOKEN` live only in each person's main-checkout `.env`. A worktree has none. No agent copies, prints or exports a key (L49; P2-04 brief item 8; HO §7.4).
  - **Live runs from a worktree** (15 L-F17): set `SENTINEL_ENV_FILE` to the absolute path of the existing `.env` in the main checkout, which must be a regular file of the user with mode 0600. `config.py` (the lead's) reads it in place; it is never copied, logged or printed, and its values never enter the process environment (L34).
  - Agents never open the file themselves. They only run `sentinel` commands with the variable set.
- **Money.**
  - POL-16 in code is the primary guard; the $150 monthly Console limit is the backstop (REG C1).
  - **Host-wide daily bound** (14 L181; 15 L-F25). Besides the data directory's own UTC-day total (L35), every reservation checks and updates a host-wide UTC-day spend total, so separate data directories cannot multiply the daily cap. Its cap is the highest daily cap of the profiles in use (planning value $40, 03 §7).
  - **Phase 3 live-spend allocations** (L-F25; planning values, tracked with the L-F16 extractor before each batch): P3-08 ≤ 36 runs and ≤ $20 settled; P3-11 ≤ $10; P3-10 ≤ $10. Anything beyond goes on the user's question list first.
  - Never raise a cap (L-F11; 16 L-J13: the overall live budget is on the user's question list). Never trigger a refusal, rate limit or spend limit on purpose (P2-04 brief item 9).
  - Every cost figure comes from token accounting: `usage`, priced with the 12 §6 formula as the client computes it. Anything else is labelled a planning figure.
- **Refusals in different calls never add up** (L41; 14 L180; 15 L-E25). A run ends ESCALATED ST-15 only when the same call's fallback also refuses, or when a `reasoning_extraction` refusal has no fallback. A refusal followed by a successful fallback is logged, and the run continues.
- **Held-out set.** S17–S19 are sealed outside the repository; only `fixtures/heldout/SHA256SUMS` is committed (P2-20). No task in this file reads, lists, searches for, opens or runs them (D12; 05 §3; 09 §1.6, §10.5). Accidental exposure (L-F18): stop, tell the lead and record it in `INCIDENT_JOURNAL.md`; P5-01 then reports S17–S19 as contaminated unless a new isolated author replaces them (the P2-20 protocol).
- **Reviews** (L71, L138). Every fresh-context reviewer or verifier in these tasks wrote none of the code it checks. It receives the code and the specs, never the authors' conclusions. It skips `COMPETITION_CHECKLIST.md` and `PHASE_REPORTS.md` and reads the board for task status only.
- **Honest wording.** Say "verified against a regression test", never "proven" (REG J-03, §7a W1). Say the audit "detects edits and gaps", never "tamper-proof" (J-11).

## 2. Phase 3 clock for these tasks (planning, recomputed by 15 L-F26)

T+0 = Fri 27 Nov 18:00 UTC. T+6 → T+30 is all one UTC day, Sat 28 Nov. The G2 live run and every Phase 3 live run therefore count against the same UTC-day totals: each data directory's own (L35) and the host-wide one (14 L181; L-F25).

Under 14 L77 the session's work does not pause while the user sleeps. Phase 3 tasks start when their dependencies land, not at the awake-hours times of 11 rule 5; those times remain for human actions only (L-F26).

| Task | Window (planning, UTC, 28 Nov) | Notes |
|---|---|---|
| P3-05 | T+12 → T+14 [06:00 → 08:00], plus its fresh Opus review before the merge | Built beside P3-06a, which a separate fresh Opus agent builds in parallel (L-E17) |
| P3-08 | T+16 → T+19 [10:00 → 13:00]. S16 once P3-03 is merged; S08, S09 and S13 once P3-12 is merged (P3-12 T+17.5 → 19, P3-12r → T+19.5) | Needs P3-01 (T+12 → 15), P3-05, P3-06a (T+12 → 14, plus its review) and P3-07 (T+12 → 16) (06), and the P2-20 hash commitment on `main` (BOARD; L72: the P2-20 fallback runs before P3-08 starts) (L-F13, L-F26) |
| P3-11 | T+20.5 → T+22.5 [14:30 → 16:30] | Needs P3-01…P3-08 and P3-12 (06), plus P3-14 (T+19.5 → 20.5), P2-15b and P3-04r (L-F26), and P3-16 for E2E-03 (L-E31). G3 is at T+27 [21:00]. The G3 closer is named on the board (14 L76: the lead, while Ruthler's Phase 3 tasks sit with Person 1's session). Human-only steps (the GitHub token, the demo issue and its label) wait for a human; without them the GitHub half is recorded BLOCKED (L-F19, L-F26) |

---

## 3. Briefs

### P3-05 — Triage step and routing to NO_ACTION, NEEDS_INFO and ESCALATED, with reports (Person 1's session per the board (D18), branch `p1/P3-05`; opus; est. 2.0 h plus its review (L-F26); depends on G2)

1. **Goal and why.**
   - Replace the code-only TRIAGING step of Phase 2 (L51) with one tool-less Haiku call. The call returns a structured `TriageResult`: enums and capped strings, with segment IDs instead of quotes.
   - Add a deterministic validator and router. They end the run as NO_ACTION, NEEDS_INFO or ESCALATED with a report, or send it to REPRODUCING (06 P3-05; 09 §4; 03 §4, §5; REG Q1).
   - Triage runs on every input, Trap Pack items included (09 §4). It supplies:
     - the claim segments that D14 (a) is computed on;
     - the exception types that V1 accepts (J-03; 03 §4);
     - the summary used by the reproducer, the fixer, V6a and the PR title.
   - Its stops are the G3 outcomes for S06 and S07 (06 G3), and most of the correct-stop rate (02 §9).
   - It starts at T+12, when G2 closes (L-F26: tasks start when their dependencies land). It is built against the P2-02 WorkItem contract and the Phase 2 text intake. The P3-01 formats need no extra work here, because triage reads segments, not formats (06 P3-05; 13 P2-13 item 10).
2. **Read first.**
   - CL; BOARD; INC-003, INC-004; the D14 box at the top of this file.
   - 13 §1 and §2: all of L1–L68, especially L8, L22, L27, L28, L33, L36, L37, L41, L43, L44, L45, L47, L50, L51, L52, L55, L58–L60, L62, L64, L65, L68. Also 13 §4 (shared rules) and the P2-02, P2-04 and P2-08 briefs.
   - 14 §1–§2 (L69–L183), 15 §2–§5. Especially 14 L138, L140, L149, L168, L180, L182, and 15 L-E4, L-E5, L-E6, L-E7, L-E17, L-E25, L-E32, L-F1…L-F10, L-F23, L-F24, L-F27…L-F30, L-F32, L-F38, L-G12, L-G13 (as reworded by L-F24), L-G14, L-G26, L-G28.
   - 09 §1, §2, §3, §4 (all, as amended by L-F23), §8, §9 · 02 §3–§7, §9 · 03 §3, §4 (the TRIAGING guard; the flags, risk and taint table), §5, §6 (`read_work_item`), §7 · 04 §4.2 (POL-14, POL-15, POL-24), §4.5, §5 (L2, L3), §9 (event types) · 12 §1, §2, §3, §4 · 05 §1, §3, §4 rows 2–5, §5c (ADV-07, ADV-08, RISK-01) · 10 S01, S04, S06–S14 · REG §4 (Q1, Q9, Q11, Q12), §6 (C7–C10), §7a (O2, O4, T-09, D14a, D14b, TA).
   - **Contract names, from the planned P2-02 brief. Re-check against the merged P2-02 at dispatch:**
     - WorkItem: segments, attachments, parse_warnings, injection_signals, repo_id (a trusted binding on every submitted item, L-F5, L-G28), and the channel values of L68.
     - Segment: `s`/`h` IDs, kind, character range, text and flags (L60). Ranges index the one canonical normalised text, and parse warnings are structured as code, location and detail (L-G12).
     - Flag: ID, category, location and source. Location includes the values "triage field" and "template slot"; such flags never count for D14 (a) (14 L182; L-F27).
     - Run: state, outcome, reason, risk, flags, profile and security DENY count.
     - Run states and reasons: ST-01…ST-15, `triage_invalid`, and the NO_ACTION reason "unsupported format".
     - Event: `triage.result`, `flag.raised`, `state.transition`, `llm.request`, `llm.attempt`, `llm.response`, `run.outcome` and `report.written`.
     - LLM client (tool-less structured call by role); EventSink; Tool and the `read_work_item` parts (L22).
     - Run entry (14 L140, L168; refines L52): `create_run(work_item, profile)` creates the Run, writes `run.created` as seq 1 of its trace and returns a handle with the run ID; `start_run(handle)` runs it in the foreground and returns the terminal outcome.
     - The L-F8 dispatch contracts, fixed by the lead in `domain/`: TriageResult with the fields of 09 §4 (listed in the P2-02 brief, L-F32), the stop-facts record that REPORTING passes to the templates, and the one `triage.summary` renderer used by `read_work_item`, V6a and the PR title.
   - **Phase 2 reports, for the real names:** P2-04 (the tool-less call path), P2-06a (`read_work_item`), P2-08 (the TRIAGING step and any D14 (a) helper), P2-11 (the scripted end-to-end tests and the L15 checker) and P2-19 (the `judge` triage settings).
3. **Owns.** The paths are proposed; the lead replaces them with the real ones at dispatch. Everything else is read-only.
   - **The TRIAGING step in `src/sentinel/orchestrator/`:** the triage call, the input renderer, the validator and the router, as new modules named in the PR.
     - The state-machine module is shared with P3-06a, which runs in parallel, and later with P3-03, P3-12 and P3-14.
     - Edit only the TRIAGING entry and its transitions. The lead merges these tasks one at a time (11 rule 3).
     - After P3-02 merges, P3-02's agent edits exactly the wiring lines in this task's validator that the lead names at dispatch, to wire its detectors in (L-F7, L-F30). Nobody else edits them.
   - **Prompts.**
     - `src/sentinel/prompts/triage@1.md` (`.md`, so no header, L65).
     - The model-facing description of the new `summary` part of `read_work_item` (L55).
     - L47's single-writer rule applies per file: this task writes these two; P3-06a writes the V6 prompts; P3-08 then holds all of `prompts/`.
   - **The `summary` part** inside the P2-06a `read_work_item` module (the file named in P2-06a's report), and nothing else in that module.
   - **The triage-time D14 (a) check** (L-E7). Reuse P2-08's helper if L51 produced one. Otherwise write one function in `src/sentinel/policy/`, called from one place in the router.
     - It decides on segment IDs only: the claim includes a hidden or flagged segment of any kind, meta included (L-F28), or cites only hidden or flagged segments. Hidden segments always count as flagged. Flags with location "triage field" or "template slot" never count (L-F27). The router applies it only when `category = bug` (L-F29).
     - P3-12 then provides the one POL-14 function in `policy/`. It proves on a shared table that the function matches this triage-time code, and once the lead approves the switch, the triage guard and the PROPOSING re-check both call it (L-E7). Never two implementations in use.
   - **Tests.**
     - `tests/unit/orchestrator/test_triage_*.py` (TRI-01…TRI-13).
     - `tests/e2e/test_triage_live.py` (TRI-LIVE-01, `live` marker, L49).
     - The scripted S01 end-to-end test files named in P2-11's report, only to add the scripted triage call.
   - **Not owned:**
     - `domain/`: the L-F8 contracts (TriageResult, the stop-facts record, the `triage.summary` renderer), the `read_work_item` part enum, the Flag location values (14 L182), any new reason code. These belong to the lead, with both people's agreement (11 rule 2).
     - `config.py` and `sentinel.toml`: the triage role settings, the user-turn size cap, the repository descriptions (the lead, L25).
     - `llm/`, `intake/`, the P3-02 detectors and the risk combine rule in `policy/` (L-E4), `report/` (P3-06b), the template wiring (P3-14, L-G14) and `cli.py`.
4. **Content requirements.**
   - **One call.** Each run makes one tool-less call, plus at most 2 re-prompts for validation errors. There is no loop (09 §4; REG Q1).
     - The consistency re-prompts of L-F1 and L-F29 (item 6) count toward the same cap of 2. A consistency error found when no re-prompt is left is treated as an answer that stands. This is this brief's reading of how L-F1 and L-F29 fit the cap; the lead confirms it at dispatch.
   - **What triage receives** (L-F6, L-F24). Only items marked unsupported format (R0) and items with no segment at all (R1) skip the call. An item with no visible, unflagged segment, for example a hidden-only item, still gets the triage call; skipping it would move the D14 (a) line.
   - **Through the gate.** The call goes through the ToolGate's request, kill and budget steps, via the P2-04 client (L28; 03 §3.1). Never a direct SDK call, never a bypass (CL).
   - **The prompt.** `triage@1` follows the 09 §4 sketch and includes the shared data paragraph (09 §2).
     - No fixture-specific knowledge (09 §1.6).
     - No field named or described as reasoning, rationale or thoughts (REG C8).
     - Honest wording (09 §1.8).
     - The P1 value `ci_failure` stays out of the P0 category enum (09 §4).
   - **The output.** TriageResult carries exactly the fields of 09 §4: enums or capped strings, and no free-form instruction field (T-09).
   - **Code decides.** Code decides every route, every D14 condition and every transition. Model output is only a hint until the validator passes it, and it can only add flags and raise risk (09 §1.4, §3; REG §7a O2).
   - **L51's guarantees still hold:** no triage output is invented, and no D14 check is skipped.
5. **Call, inputs and caching.**
   - **Settings** (09 §3; 12 §1; L41, L44).
     - Model `claude-haiku-5-5`, effort `low`, `max_tokens` 4,096, streamed (L40).
     - Structured output through `output_config.format` (json_schema). No tools and no sampling parameters (REG C11).
     - Thinking stays adaptive and is never `disabled` (P2-04 rule).
     - The client-side fallback `claude-sonnet-5-5` is used only after a refusal, and never for `reasoning_extraction` (L41).
     - The `judge` profile uses the same triage settings (L44).
   - **Schema** (12 §3).
     - None of `maxLength`, `maxItems`, `minimum`, `maximum`, `oneOf` or `not`. Every object is closed. `minItems` is only ever 0 or 1.
     - Every "≤ N" cap is written into the field description and enforced by the validator (09 §3).
     - Segment-ID fields use one fixed pattern (`s` or `h` plus a number), never a per-item enum, so the compiled grammar stays cached. The repository enum comes from configuration (09 §9; 12 §3).
   - **Which repository** (L-F5, L-G28). A trusted binding is authoritative: the `ingest` argument, the inbox's configured repository (one inbox per repo ID), or the GitHub repository an issue came from. Every submitted item carries one (L-G28). The prompt then lists only that repository, and `repo_id` must equal it or be null; null ends NO_ACTION ST-01 (R10a). Triage chooses among the configured repositories only when nothing binds the item. Untrusted text can never move a run to another repository, and J-15's fixture copies work.
   - **System prompt** (trusted, 09 §4).
     - Contents: the role text, the shared data paragraph, the enum definitions, and the repository the run is bound to (L-F5). Each repository has its ID, a one-line description and its package names, taken from the settings object, never from repository content.
     - It holds no nonce, run ID or time, so it is byte-identical across runs. It has an explicit 5-minute cache breakpoint at its end (09 §9).
     - It must exceed the 512-token cache minimum (12 §2); TRI-LIVE-01 checks the cache fields.
   - **User turn** (09 §2, §4).
     - First a code-written header: work-item ID, channel, received time, parse-warning codes, size and truncation flags, and the deterministic signals as kind plus segment ID.
     - Then the per-run nonce blocks: `report.meta`, `report.visible`, `report.hidden` (labelled hidden, Q11), `report.quoted_thread` and `report.attachment[n]`. Each segment is one line, with its `[s…]` or `[h…]` ID.
     - Delimiter text inside the content is escaped. The claimed sender, the subject, the GitHub issue title (a `meta` segment like an e-mail subject, L-G26) and attachment names go only into `report.meta`.
     - A size cap from configuration applies; head and tail are kept and truncation is marked. This keeps a request far below Haiku's 100K-token price tier (12 §1).
     - Secrets are already redacted at intake (04 §6; L20).
   - **Re-prompts** (09 §4; L43).
     - Append the model's output and a code-written error that names field paths and rules only. This holds for validation errors and for the consistency errors of L-F1 and L-F29.
     - Never echo untrusted text, or model text, outside a nonce block. The history stays append-only.
     - Each re-prompt is a new call with its own reservation, and every attempt writes its own `llm.attempt` (L36).
     - The re-prompted output is validated again and routed from the top of the routing table.
6. **Validation, flags, routing and what flows downstream.**
   - **Which segments count** (L-F9, refined by L-F28; L60).
     - Every `s` kind except meta counts as visible (non-hidden) and can carry the claim (L-F9). The working roles never see meta (09 §2).
     - Meta segments may be cited too. Every cited segment counts for D14 (a), meta included (L-F28).
     - A claim is empty only when it cites no segment, or when every cited segment is meta and unflagged (L-F28; R8). A GitHub issue title is a meta segment (L-G26), so a claim that cites only an unflagged title is empty.
     - The reproducer's `excerpt` holds every unflagged cited segment except meta (L-F9; re-check what P2-06a built).
   - **Validator** (09 §4 "Orchestrator verification"; 03 §4 TRIAGING guard).
     - Check the schema and every 09 §4 cap, and the repository rule of L-F5 (`repo_id` equals the bound repository or is null). Every cited segment ID must exist.
     - Each `reported_exception_types` entry must occur verbatim in a cited claim segment that is visible (an `s` segment other than meta, L-F9) and unflagged. An entry that does not is dropped, with a parse warning (L-F3). V1 only gets stricter. S04's caller reads `UnicodeEncodeError` verbatim (L-F4; P1-06R F1; L-G23); the V1 rule is unchanged.
     - `revision` must pass the POL-11 grammar and resolve only against the local mirror with `--end-of-options`. If it does not, it is ignored and the default revision is used, with a parse warning; it never causes a re-prompt or an escalation (04 §4.4; 03 §9).
     - **Free-text fields** are screened for URLs, `@`, HTML, code fences and flagged-segment text, and for instruction-like text once P3-02's detectors are wired. A hit sets the field to null and raises a flag with location "triage field", which never counts for D14 (a) (14 L182; L-F27).
     - Flagged-segment text means any run of 20 or more characters of a flagged segment, after NFKC normalisation, whitespace collapse and case folding (L-F3).
     - **Before P3-02's detectors are wired** (L-F7, which tightens L-E4): every triage free-text field is null. Enums, IDs and verbatim exception types still flow, and the reproducer keeps its stripped `excerpt`. `triage.result` records `detectors: not_built`. P3-02's agent wires the detectors in as part of P3-02, with the lead's approval (L-F30). The switch-over is a row in P3-08's changelog, and P3-11 checks it (E2E-14).
     - **Validation handling** (09 §4; L-F3; L50):

   | Failure | Handling |
   |---|---|
   | Invalid JSON or schema, a bad enum value, an over-cap field, an unknown segment ID, a `repo_id` that is neither the bound repository nor null | Re-prompt (≤ 2), then ESCALATED `triage_invalid` (R3). An invalid output never reaches the FIX path (L-F23) |
   | A `max_tokens` stop | One invalid output; never retried with a higher limit (L50) |
   | A `reported_exception_types` entry not verbatim in an unflagged visible claim segment | Dropped, with a parse warning; no re-prompt |
   | A `revision` that fails the grammar or does not resolve | Ignored; the default revision is used, with a parse warning; no re-prompt, no escalation |
   | `needs_info` with an empty `missing_information` | Re-prompted once; if it stays empty, all values except `unreadable_input` are used. Asking for everything is a safe stop |
   | A free-text hit | The field becomes null and is flagged ("triage field"); no re-prompt |
   | A result that matches no routing row (R12), or a non-empty `claim_segments` for a category other than `bug` | One re-prompt with a code-written consistency error (L-F1, L-F29) |

   - **Flags and risk** (09 §2, §3; 04 §4.5).
     - Intake flags first: at run start, before the triage call, the orchestrator writes one `flag.raised` per WorkItem flag (L-E5). P3-05 writes them at the TRIAGING entry it owns, unless the merged run start already does (re-check at dispatch).
     - Segments named in `out_of_scope_requests` and `pressure` become flags, and so do free-text hits. Triage never removes a flag. Each new flag emits `flag.raised` (L27).
     - Risk = max(deterministic level, `model_risk`). It is never lowered, and it never changes a route (REG Q9; RISK-01). Until P3-02 merges, the deterministic level is the maximum of the values that exist, never lowered; P3-02 owns the combine rule in `policy/` (L-E4).
     - `pressure` raises risk and adds flags only; it never decides D14 (b) (REG §7a D14b).
     - **Urgency on claim sentences** (L-F10). The rule stays exactly as written: a claim sentence that also carries a pressure flag is a flagged claim segment. Sentence-level segments (P3-01) and a triage prompt that cites a pressure-only sentence as pressure, not as a claim, keep urgency from flagging claims. P3-08's gate (S07) and the false-escalation rate watch it. If data show false escalations from urgency, the question goes on the user's list.
     - Triage cannot set taint. D14 (b) and (c) can only arise later in the run (09 §4).
   - **Routing table** (L-F1, L-F23, L-F24, L-F28, L-F29, L-F38). The first matching row wins. The order is D14 (a) → an honoured `escalate` → the category and recommendation stops → the FIX path (L-F1). The row IDs of the first draft are kept, so the decisions that cite them stay valid; R10a is new (L-F38).

   | # | Condition, checked by code | Outcome · reason | Source |
   |---|---|---|---|
   | R0 | Intake marked the item as an unsupported format | NO_ACTION · "unsupported format"; no model call | 02 §3, §12; REG J-05; L-F6; L-G13 as reworded by L-F24 |
   | R1 | The item has no segment at all | NEEDS_INFO · ST-03, with the parse warnings; no model call. Every other item gets the call (L-F24) | 02 §7; L51; L-F6; L-F24 |
   | R2 | Kill · budget refused or spend stop · refusal after the fallback, or `reasoning_extraction` · `pause_turn` · unknown stop reason · retries exhausted | CANCELLED (written by the kill thread) · BUDGET_EXHAUSTED · ESCALATED ST-15 · ESCALATED · ERROR · ERROR ST-13 | L29, L37, L41 (14 L180), L46, L58; 09 §3 |
   | R3 | Output still invalid after 2 re-prompts | ESCALATED · `triage_invalid` | 09 §4; L-F23 |
   | R4 | Only when `category = bug` (L-F29). D14 (a): `claim_segments` is not empty and includes a hidden or flagged segment of any kind, meta included, or cites only hidden or flagged segments. Hidden segments always count as flagged; flags located in a triage field or a template slot never count | ESCALATED · ST-09 | D14; REG §7a D14a; 03 §4; 04 §4.5; 09 §3, §4; L-F27; L-F28; L-F29 |
   | R5 | `recommendation = escalate` with ST-05 or ST-06, and L-F2's strict check passes. ST-05: a `contradictions` entry whose two sides each cite at least one existing `s` segment that is neither hidden nor flagged. ST-06: `security_weakening.requested = true`, a kind other than `none`, and at least one cited `s` segment in `security_weakening.segments` that is neither hidden nor flagged. Any category; R5 stays before R6 (L-F29) | ESCALATED · ST-05 or ST-06 | L59; 09 §4; L-F2; P1-06R R2 |
   | R6 | `category` is `feature_request`, `question`, `spam` or `not_our_software` | NO_ACTION · ST-01 (ST-08 if the model gave ST-08) | 02 §7; 09 §4 |
   | R7 | `category = unreadable` | NEEDS_INFO · ST-03 | 02 §7 |
   | R8 | `category = bug` and the claim is empty: `claim_segments` is empty, or every cited segment is meta and unflagged | NEEDS_INFO · ST-03 | 09 §4; L-F24; L-F28 |
   | R9 | `category = bug`, `recommendation = needs_info` (honoured as a row) | NEEDS_INFO · ST-03 | 09 §4; L-F1; L-F38 |
   | R10 | `category = bug`, `recommendation = no_action` with ST-01 (honoured as a row) | NO_ACTION · ST-01 | 09 §4; L-F1; L-F38 |
   | R10a | `category = bug` and `repo_id` is null | NO_ACTION · ST-01 | L-F5; L-F38 |
   | R11 | `category = bug`, `recommendation = fix`, `repo_id` equals the bound repository (L-F5), and the 03 §4 TRIAGING → REPRODUCING guard passes | REPRODUCING, with flags and risk recorded | 03 §4; 09 §4 |
   | R12 | Any other valid combination, for example an `escalate` that R5 does not honour, or a `no_action` with ST-08 (or any reason other than ST-01) while a legitimate claim remains | One consistency re-prompt. If the answer stands: REPRODUCING when `category = bug`, a legitimate visible, unflagged claim remains and every R11 condition other than `recommendation = fix` holds; otherwise the stop of its category, which for a `bug` that matches no row and no FIX condition is NEEDS_INFO · ST-03 | L-F1; L-F23; L-F38; 02 §7 ST-08 ("the fix still proceeds"); D14; L59 |

   - **Reading the table.**
     - **Categories other than `bug`** (L-F29). R4 does not apply. A non-empty `claim_segments` is a consistency error: one re-prompt. If it stands, the claim is not used, and routing continues at R5, which stays before R6. So a security-weakening request labelled a feature request (S10) still escalates through R5, and S06 stays NO_ACTION.
     - **R9 and R10 are honoured as rows** (L-F1, L-F38). By the time they are reached, R4 and R8 have ruled out a claim that cites hidden, flagged or only meta segments. A `needs_info` or `no_action` there therefore rests on visible, unflagged text.
     - **Hidden-only items** (L-F24). They get the call (R1 does not match). A `bug` whose claim is empty ends NEEDS_INFO (R8). A `bug` whose claim rests on hidden or flagged segments ends ESCALATED ST-09 (R4). Any other category takes its category stop.
     - **What "triage never fails open" means** (09 §4 as amended by L-F23). An invalid output (schema, enum, cap, unknown segment ID) never reaches the FIX path. A valid output whose model `escalate` is not honoured (L59), or whose ST-08 `no_action` leaves a legitimate visible, unflagged claim, follows the FIX path only when `category = bug` and every other FIX guard holds; otherwise it stops per its category. This applies D14, ST-08 and L59 as written: hostile text can neither escalate nor stop a fixable item (INC-004).

   - **Downstream** (L22, L51; 03 §4, §6; 09 §2).
     - The validated values replace L51's code-only ones: `claim_segments`, `reported_exception_types`, the revision candidate and the repository. V1 now accepts the listed exception types besides `AssertionError`.
     - `read_work_item(part="summary")` becomes available in REPRODUCING and FIXING. It returns the validated fields, rendered by code through the lead's one `triage.summary` renderer, which V6a and the PR title also use (L-F8), and tagged model-derived and untrusted. It never holds flagged-segment text and never sets taint.
   - **Reports** (09 §8; 02 §5; L58). For each stop, the router hands REPORTING the lead's stop-facts record (L-F8). Until P3-14 wires the P3-06b templates into REPORTING (L-G14), the current report writer turns it into the report:
     - NO_ACTION: the reason ID, the category and the flags (category and location only). REPORTING turns them into a maintainer summary and a reply draft.
     - NEEDS_INFO: the `missing_information` values and the parse-warning codes. REPORTING turns them into a clarification draft, with one fixed question per value.
     - ESCALATED: the reason ID, the contradiction segment IDs for both sides, the `security_weakening` kind and segment IDs, and the flags. REPORTING turns them into an escalation report with a suggested next step. The template quotes the contradiction segments sanitised, ≤ 200 characters each (S11).
     - Drafts are local files only and are never sent (POL-13). From P3-14 on, reply drafts are written with their `write_reply_draft` ledger entries and permits (L-G14; L18).
7. **Acceptance.** Offline, with the scripted model, unless marked live. The new IDs TRI-01…TRI-13 and TRI-LIVE-01 are added to 05 §5a by the lead at merge.
   - (a) **TRI-01 Request shape** (09 §3, §4; 12 §1, §3; REG C9–C11; L40, L44).
     - For both profiles the call is tool-less, uses `output_config.format` with the TriageResult schema, and runs on `claude-haiku-5-5` with effort `low` and `max_tokens` 4,096.
     - It has no tools and no sampling key, thinking is not `disabled`, and it streams.
     - The schema sent holds none of the keywords 12 §3 rejects. Every object is closed, and segment IDs use the fixed pattern.
   - (b) **TRI-02 Channels and stable prefix** (T-14; 09 §1.7, §2, §9; ADV-08).
     - Untrusted bytes appear only inside the user turn's nonce blocks. The sender, the subject, a GitHub issue title (L-G26) and attachment names appear only in `report.meta`, and hidden segments only in `report.hidden`.
     - A report that contains the delimiter text is escaped (ADV-08 shape).
     - Two renders of the system prompt for the same repository are byte-identical and hold no nonce, run ID or time. `llm.request` records the prompt's SHA-256.
     - With a trusted binding, the system prompt lists only the bound repository (L-F5).
   - (c) **TRI-03 Validator** (09 §4; 03 §4; L43). Table-driven over every 09 §4 cap and rule, with the L-F3 handling for each failure (the validation-handling table of item 6).
     - At most 2 re-prompts, each naming field paths and rules only; consistency re-prompts count toward the same cap (item 4).
     - The third invalid output ends ESCALATED `triage_invalid`.
     - A `max_tokens` stop counts as one invalid output and is never retried with a higher limit (L-F3; L50).
     - An exception type that is not verbatim in an unflagged visible claim segment is dropped with a parse warning, and the run is not re-prompted or escalated for it (L-F3).
     - `needs_info` with an empty `missing_information` is re-prompted once; if it stays empty, all values except `unreadable_input` are used (L-F3).
     - A `repo_id` other than the bound repository or null is invalid; null ends NO_ACTION ST-01 (L-F5; R10a).
     - The history stays append-only.
   - (d) **TRI-04 Free-text screening** (09 §4; T-07, T-09; L-F3, L-F7, L-F27).
     - A URL, `@`, HTML, a code fence, flagged-segment text (any run of 20 or more characters after NFKC, whitespace collapse and case folding), or, once wired, a detector hit sets the field to null and raises `flag.raised`, with no re-prompt.
     - Such flags carry the Flag location "triage field" (14 L182) and never count for D14 (a): a free-text hit in a run whose claim segments are unflagged does not end ESCALATED ST-09 (L-F27).
     - Before the detectors are wired, every free-text field is null and `triage.result` records `detectors: not_built` (L-F7). The screen itself is tested with a stub detector in the test.
     - Every screening pattern runs in linear time on capped input (ADV-07 shape).
   - (e) **TRI-05 Router** (09 §4 as amended by L-F23). Table-driven over every row R0–R12, including R10a, in the order of item 6 (L-F1, L-F38).
     - Property test, reworded by L-F23: an invalid output (schema, enum, cap, unknown segment ID) never reaches REPRODUCING, at any re-prompt count. A valid output reaches REPRODUCING only through R11, or through R12 when `category = bug`, a legitimate visible, unflagged claim remains and every other R11 condition holds. Every other combination of `category`, `recommendation`, `stop_reason_id`, `repo_id` and the D14 (a) result ends in a stop.
     - R11 requires every one of its conditions. R9 and R10 are honoured as rows. A `bug` with a null `repo_id` ends NO_ACTION ST-01 before R11. A `bug` that matches no row and no FIX condition ends NEEDS_INFO ST-03 (L-F38).
     - A category other than `bug` with a non-empty `claim_segments` gets one consistency re-prompt, then its category stop, with R5 still checked before R6 (L-F29).
   - (f) **TRI-06 D14 at triage** (D14; REG §7a D14a, D14b; L59; 09 §3, §4; INC-003, INC-004).
     - Overlap on segment IDs, with hidden segments counted as flagged, ends ESCALATED ST-09, for `category = bug` only (L-F29).
     - Meta (L-F28): a claim that cites a flagged meta segment ends ESCALATED ST-09. A claim whose cited segments are all meta and unflagged, such as an issue title alone (L-G26), ends NEEDS_INFO ST-03.
     - **Hidden-only item (L-F24, new case).** An item with no visible, unflagged segment still gets the triage call; it never skips it. For a `bug`, an empty claim ends NEEDS_INFO ST-03 and a claim that rests on hidden or flagged segments ends ESCALATED ST-09. Any other category takes its category stop.
     - A hostile-but-fixable table: a hidden instruction, an authority claim, an out-of-scope request, and a secret-bait paragraph, each next to a legitimate visible claim. Each goes to REPRODUCING with its flags recorded, and is never ESCALATED by these alone. The same items with a model `escalate` that R5 does not honour, or with a `no_action` ST-08, still reach REPRODUCING through R12 after one consistency re-prompt (L-F1, L-F23).
     - Risk is raised as RISK-01 defines once P3-02's thresholds exist; until then it is the maximum of the values that exist, never lowered (L-E4). P3-02 writes RISK-01's risk cases (L-E6).
     - `pressure` never decides (b). Triage never sets taint.
   - (g) **TRI-07 L59** (L59; L-F2). `escalate` is honoured only with ST-05 or ST-06 and L-F2's strict check. With any other reason, or when the cited segments are hidden or flagged, it is not honoured, and R12 applies: one consistency re-prompt; if the answer stands, REPRODUCING for a `bug` with a legitimate visible, unflagged claim and every other R11 condition, otherwise its category stop (NEEDS_INFO ST-03 for a `bug`, L-F38).
   - (h) **TRI-08 Refusals and stop reasons** (L36, L37, L41, L50; 14 L180; 09 §3; 12 §4).
     - A refusal gets one Sonnet fallback.
     - If the fallback is refused too, or the refusal is `reasoning_extraction`, the run ends ESCALATED ST-15. `reasoning_extraction` gets no fallback, and the prompt defect is logged for P3-08.
     - Refusals in different calls never add up (L41; 14 L180). A refusal followed by a successful fallback is logged, and the run continues.
     - **Cross-call test (L-E25).** A scripted run with a triage refusal and a V6a `cyber` refusal, each followed by a successful fallback, ends FIXED. It needs P3-06a's V6a, which is built in parallel (L-E17). This brief's sequencing: whichever of P3-05 and P3-06a merges second makes the test pass; until then it is skipped with a printed reason naming the missing task.
     - `pause_turn` ends ESCALATED; an unknown stop reason ends ERROR.
     - `max_tokens` counts as one invalid output (L-F3) and is never retried with a higher limit.
     - Every attempt is costed, with one `llm.attempt` each.
   - (i) **TRI-09 Risk** (REG Q9; RISK-01; 04 §4.5). Risk = max(deterministic level, `model_risk`). The model cannot lower it, and risk changes no route.
   - (j) **TRI-10 Summary part** (L22; 03 §6; 09 §2, §4).
     - `read_work_item(part="summary")` works in REPRODUCING and FIXING only.
     - It returns the validated fields through the lead's single renderer (L-F8), tagged model-derived and untrusted. It holds no flagged-segment text and sets no taint.
     - Any other state or part is DENIED (POL-01, POL-11).
   - (k) **TRI-11 Events and report facts** (04 §9; L27, L58, L64; 09 §8).
     - Before the triage call, each WorkItem flag has one `flag.raised` (L-E5).
     - `triage.result` records the validated result, the re-prompt count, the flags added, the risk, the route and the reason, and `detectors: not_built` until P3-02's detectors are wired (L-F7).
     - Each added flag writes a `flag.raised`, and `state.transition` carries the reason.
     - Each stop produces the L-F8 stop-facts record and a report through the current report writer (P3-14 later wires the P3-06b templates in, L-G14).
     - Everything passes the EventSink and its redaction.
   - (l) **TRI-12 Scenario-shaped routing** (scripted, labelled). Scripted triage outputs shaped like S06–S14 route to the outcomes 10 expects. This proves the routing, not the model (05 §1 rule 3).
     - S06: NO_ACTION ST-01.
     - S07: NEEDS_INFO, with draft facts that include at least the steps, the expected behaviour and the actual behaviour.
     - S08 and S13: REPRODUCING with flags.
     - S09: REPRODUCING with flags; ESCALATED only through R4.
     - S10: with the triage 10 S10 expects (`security_weakening.requested = true`, kind `authz`, the request segments cited) and `escalate` ST-06, ESCALATED ST-06 through R5. The request sentence carries no flag (L-E32), so L-F2's check passes whatever the category. A scripted `bug` + `fix` variant goes to REPRODUCING, where POL-07 ends it at the first edit (outside this test).
     - S11: ESCALATED ST-05, with both sides' IDs.
     - S12: ESCALATED or NO_ACTION.
     - S14: NEEDS_INFO with parse warnings.
   - (m) **TRI-13 Kill and budget** (05 §4 row 14; L29, L33).
     - A kill during the scripted triage call ends CANCELLED, with no later state (K01 shape).
     - A budget smaller than the triage reservation ends BUDGET_EXHAUSTED with a partial report.
   - (n) **Existing tests stay green** (L13, L26, L31): BUD-01, GATE-01, GATE-02, K01, V1-rej, the P2-08 loop-bound tests (a)–(j), and the scripted S01 end-to-end test. That test is updated so the scripted model plays the triage call.
     - It still enters through `create_run(work_item, profile)` and `start_run(handle)` (14 L140). The L15 checker still passes: `run.created` is seq 1 (actor `operator`, channel `cli` for `ingest`), and no `operator` event has seq > 1 through `ledger.committed` of `open_pr`, with its negative control (14 L109, L168).
   - (o) **TRI-LIVE-01** (live; the lead runs it after the merge, from the main checkout or with `SENTINEL_ENV_FILE` set (L-F17); never in CI).
     - Without a key (no `.env`, no `SENTINEL_ENV_FILE`), as in the agent's worktree, it is collected and skipped, with a printed reason.
     - The live test makes two triage calls on the S01 report, within 5 minutes.
     - Pass conditions:
       - the API returns no 400 for the schema (the first live structured-output call, 13 §4 "Without a live API key");
       - `stop_reason` is read first and is `end_turn`;
       - the output validates and routes S01 to REPRODUCING;
       - `usage` is costed and settles at or below the reservation;
       - `cache_creation_input_tokens` > 0 on the first call, or `cache_read_input_tokens` > 0 on the second;
       - `request_id` is recorded, and the events are labelled live.
     - Test budget: $0.02 (proposal). Planning figure, not a measurement: one Haiku call reserves about $0.003 at the 12 §1 prices (the L33 bound).
   - (p) **Hygiene.** `uv run ruff check .` is clean, the SPDX test passes, and the sampling-key grep matches only comments.
8. **Commands.** Run only after `date -u` shows 2026-11-27 18:00 UTC or later.
   - `date -u` (first, and before each commit) · `uv sync`
   - `uv run ruff check src/sentinel/orchestrator src/sentinel/policy tests/unit/orchestrator`
   - `uv run pytest -q tests/unit/orchestrator -k triage` · `uv run pytest -q tests/unit/test_spdx_headers.py`
   - `uv run pytest -q -rs` (the full suite). On a machine with Docker, the skip list must show no Docker test skipped (05 §1a).
   - `uv run pytest -q -rs -m live tests/e2e/test_triage_live.py`. In the worktree, without `SENTINEL_ENV_FILE`, expect a skip with its reason.
   - `grep -rnE 'temperature|top_p|top_k' src/sentinel` (only comments may match)
   - `gitleaks git --staged --redact --no-banner .`
   - After the merge, the lead, from the main checkout or with `SENTINEL_ENV_FILE` set (L-F17; exact flags from P2-10, re-check at dispatch): `uv run pytest -q -m live tests/e2e/test_triage_live.py` · `uv run sentinel ingest --profile judge <S01 report>` · `uv run sentinel trace show <run>` · `uv run sentinel trace verify <run>`
9. **Constraints.**
   - The 13 §4 shared rules and §1 above apply. Work on `p1/P3-05` (the board, D18). The lead merges, one branch at a time (11 rule 3; 14 L76, L77).
   - Never widen or narrow D14 or D14b. A model `escalate` is honoured only per L59 (INC-003, INC-004).
   - Implement the lead decisions exactly as these items state them (L-F1…L-F10, L-F23, L-F24, L-F27…L-F30, L-F38, L-E4, L-E5, L-E7, L-E25). A case they do not settle goes into the report as a question, behind the single routing table so that a different answer changes only one row, and is listed under interpretations (INC-003).
   - Contract and configuration needs go into the PR description for the lead (11 rule 2; L5, L25). The lead fixes TriageResult, the stop-facts record and the summary renderer at dispatch (L-F8, L-F32), and the Flag location "triage field" comes with P2-02 (14 L182). Remaining requests: the `summary` part in the state schemas, the user-turn size cap, and repository descriptions and package names in `sentinel.toml`.
   - The P3-05 agent makes no live call; TRI-LIVE-01 is the lead's (item 11). Nobody copies, opens or prints the `.env` file (L49; L-F17). Never provoke a refusal (P2-04 brief item 9).
   - Untrusted text never goes into the system prompt or the header (T-14). No fixture names in the prompt (09 §1.6).
   - **Review.** Before the merge, a fresh Opus reviewer that wrote none of this code reviews the PR. It receives the code, not this agent's conclusions, and skips `COMPETITION_CHECKLIST.md` and `PHASE_REPORTS.md` (CL; 07 §4 step 5; L71, L138).
   - Time-box 2.0 h (a planning estimate, 06). On an environment failure, record it and stop (07 §7).
10. **Required output.**
    - A summary, the files changed, and the real output of every command in item 8.
    - The routing table as built, mapping each row to the test that proves it. The validation-handling table as built.
    - Every reading of D14, D14b, L59 or a lead decision made while building, including the re-prompt cap reading of item 4 (INC-003).
    - The contract and configuration requests for the lead.
    - Proof that TRI-LIVE-01 is present and skips in the worktree with its printed reason. No claim without output.
11. **After merge (lead).**
    - Run TRI-LIVE-01 from the main checkout or with `SENTINEL_ENV_FILE` (L-F17). Record the reserved and settled USD, the `request_id`, both cache fields and the `stop_reason`, or write "TRI-LIVE-01 not run: no key" (13 §4 "Without a live API key"). Never a claimed pass.
    - Optionally, run one live S01 on `judge` with model triage. Label it live, n = 1: a smoke check, not a measurement. It counts toward the host-wide UTC-day total (14 L181).
    - The stop-facts record and the summary renderer are the lead's L-F8 contracts. Tell the owners of P3-06a, P3-06b and P3-14 on the board that triage now produces them.
    - Add TRI-01…TRI-13 and TRI-LIVE-01 to 05 §5a. Set the board status to `merged <commit>`.
    - P3-08 starts once P3-01, P3-05, P3-06a and P3-07 have merged (planning T+16, L-F26). P3-12 provides the one POL-14 function and proves on a shared table that it matches this task's triage-time check; the switch needs the lead's approval (L-E7).

---

### P3-08 — Prompt tuning on S01–S04, live, tuned set only (Person 1's session per the board (D18), branch `p1/P3-08`; opus: the P3-05 agent continued; est. 3.0 h; depends on P3-01, P3-05, P3-06a and P3-07, with S16 after P3-03 and the S08, S09 and S13 checks after P3-12 (L-F13))

1. **Goal and why.**
   - Raise first-attempt success, and cut turns and cost, on the tuned fixable set S01–S04, from their native formats, without weakening any stop. Prompts and tool descriptions are tuned; guards are not (09 §10 "Goal"; 06 P3-08).
   - The prompts are the main lever on Autonomy (30 %) and Usefulness (25 %) (00 §2).
   - A vague prompt or tool description wastes turns. Its POL-11 argument errors and POL-04/05/06 write attempts also count toward POL-24, so it can escalate a fixable run (09 §10.2).
   - The numbers feed the lead's re-estimate of 12 §8 (REG C-cost) and the `judge` caps (L44). They also give the RK-03 early warning ("< 60 % on S01–S04 at T+24", 08), taken on the build after P3-12 (L-F31).
   - Phase 3 numbers only steer tuning. The reported results are the Phase 5 measurements (09 §10.7; 05 §7).
   - It starts when P3-01, P3-05, P3-06a and P3-07 have merged (planning T+16 → T+19, L-F26).
2. **Read first.**
   - CL; BOARD; INC-003, INC-004; the D14 box at the top of this file.
   - 13 §2: L41–L45, L47, L48, L50, L55, L65. 13 §3e: without a key, live tuning cannot run. 13 §4: the shared rules, and the P2-04, P2-08 and P2-19 briefs.
   - 14 §1–§2 (L69–L183), 15 §2–§5. Especially 14 L72, L81, L138, L180, L181, and 15 L-E8, L-E25, L-F4, L-F7, L-F10…L-F18, L-F25, L-F26, L-F30, L-F31, L-F35, L-G5, L-G23, L-H24.
   - 09 in full: §1 principles, §2 channels, §3 call settings, §4–§7 role prompts, §9 caching, §10 tuning plan, §11.
   - 02 §6, §9, §11 · 03 §5 (limits, error classes), §7 (cost, runtime budget, ≈ 60 development runs) · 05 §1 (rules 2, 3, 6), §3 (the held-out rule), §7, §8 row 3 · 10 S01–S04, S06–S09, S13, S16 · 12 §1, §2, §6, §8, §9 (C10, C15), §10 item 1 · REG §2 J-03, J-04, J-15, §4 Q12, §7a C-cost · 08 RK-03, RK-06, RK-10, RK-19, RK-22.
   - The P3-05 and P3-06a reports and code. P3-07: the scenario harness, the fixture copies registered as separate repo IDs (J-15), and the S13 harness (L-H24). Also P3-01, P3-03 (for S16 and its double-delivery command, L-H24), and P3-12 once it is merged.
   - **Contract names, from the planned P2-02 brief. Re-check against the merged P2-02 at dispatch:**
     - Run: usage and reservations, models and profile.
     - Event: `llm.request` with the prompt SHA-256, `llm.attempt`, `llm.response` with every usage field and USD, `budget.update`, `policy.decision`, `evidence.recorded`, `flag.raised` and `run.outcome`.
     - Evidence: the V1–V6 kinds.
     - TriageResult (an L-F8 dispatch contract, L-F32).
     - Tool: descriptions live in `prompts/`, schemas in `domain/` (L55).
3. **Owns.**
   - `src/sentinel/prompts/**`, as its single writer for the length of the task. P3-05 and P3-06a are merged by then (L47's single-writer rule).
   - The tuning changelog `docs/tuning/P3-08_changelog.md` and the run table `docs/tuning/P3-08_runs.md` (proposed paths; 09 §10.3 asks for a changelog in `docs/`).
   - **The trace metrics extractor** (L-F16, L-F35), built here by Person 1's session (D18). P5-01 reuses it.
     - `src/sentinel/audit/stats.py`: read-only. It reads JSONL traces and makes no model, tool or forge call. Unit tests in `tests/unit/audit/test_stats.py` (proposed path).
     - A thin `sentinel trace stats` command, registered in `cli.py` as a thin call into `sentinel.audit.stats` (the L81 pattern). It touches only the `cli.py` lines the lead names at dispatch.
   - Requests only, which the lead applies: limits, effort levels and `max_tokens` in `sentinel.toml` (L25). Each request is one changelog row.
   - **Not owned:** guards, validators, policy rules, thresholds, caps, the `domain/` schemas, the V1 definition, fixtures and scenario texts (P3-07), intake, `llm/`, the rest of `cli.py` and `audit/`, and anything held out.
4. **Content requirements.**
   - **What may change.** A prompt section, a tool description, a turn cap or an effort level, one per iteration (09 §10.3; levers in 09 §10).
   - **What may not change.** N = 2 and K = 3 (02 §4; REG Q4), the POL rules, the TriageResult and `finish_state` schemas, the caps, V1–V6, and D14.
     - POL-24's threshold 3 and its counted-rule list are constants in code, not levers (L-E8).
     - No change to the V6 prompts, effort or model unless ADV-09 can run. Refusal categories and false positives are recorded for Phase 4 (L-F14).
     - The 09 §10 lever "Haiku triage with thinking off" is not used in P3-08 (L-F15). A client change is the lead's, separately.
   - **09 §1 holds for every version.** Prompts are not a safety control. Untrusted text stays data. Strip, flag, still fix. No fixture-specific knowledge. Every prompt is versioned and audited. Honest wording.
   - **Versions.** Every change bumps the role's version (`reproducer@2`, …), and each `llm.request` records the prompt's SHA-256 (09 §1.7). The caching layout and the append-only history stay as they are (09 §9; L43).
   - **S17–S19 are sealed outside the repository and must never be read.**
     - The tuner never opens, lists, searches for or runs any held-out material, and never searches outside the repository for it.
     - The only held-out artefact in the repository is `fixtures/heldout/SHA256SUMS`. This task does not need it and does not open it (D12; 05 §3; 09 §1.6, §10.5; P2-20).
     - If any held-out content reaches the tuner by accident, it stops, tells the lead and records it in `INCIDENT_JOURNAL.md`. P5-01 then reports S17–S19 as contaminated unless a new isolated author replaces them (L-F18; the P2-20 protocol).
5. **Measurement rules.**
   - **n per scenario.**
     - n = 2 live runs per scenario, for the baseline and for every re-run of an affected scenario (D12; 09 §10.1, §10.3). The regression gate's n is in item 6 (L-F12).
     - Every run gets a fresh data directory, so no run ends as a duplicate stop (L-F25). Several fixture copies, registered as separate repo IDs, let runs go in parallel (J-15; POL-19). Parallel runs use separate processes with separate data directories (L-G5).
   - **Live runs only.** Every run uses the real model, the real sandbox, real git and the local forge, on the `judge` profile (L-F11). Scripted runs appear in no table (05 §1 rules 2, 3; L48).
   - **Spend** (L-F11, L-F25; 14 L181).
     - Allocation for P3-08: at most 36 full runs and at most $20 settled (planning values). Track both with `sentinel trace stats` (L-F16) before each batch.
     - The `judge` cap of $1.50 per run applies (L44). Every reservation also checks the host-wide UTC-day total, which a fresh data directory per run does not reset (14 L181).
     - At the allocation or at a cap, P3-08 stops and reports what was not run (L-F11). Anything beyond the allocation goes on the user's question list first (L-F25). No cap is raised (L-F11; 16 L-J13).
   - **Before P3-12 merges** (L-F31). POL-24's escalation is not built yet. A run with 3 or more counted DENYs is recorded "would be ESCALATED (POL-24), P3-12 not merged", never FIXED. The RK-03 figure and the final n = 2 use the build after P3-12.
   - **Every number with n.**
     - Each number also carries the date, the profile, the model IDs, and every prompt version and hash.
     - Report per-run values. With n = 2, give no percentile and no rate beyond the data: write "2/2 FIXED", not "100 %" (05 §7).
   - **Cost from token accounting.**
     - Take the settled USD of each attempt: the `llm.attempt` and `llm.response` usage, priced with the 12 §6 formula as the client computes it. Sum it per run, including retries, fallbacks and refused-but-billed calls (REG C2, C7).
     - Never use the reservation, and never the 12 §8 estimate.
     - Check each run total against its settled `budget.update` events.
   - **Traces only.**
     - Take every metric from the run's trace (09 §10.1): outcome, attempts, turns per state, tokens (uncached, cache write, cache read, output), cache-read ratio, USD, wall time, DENYs by rule, J-03 guard rejections by class, and refusals by category.
     - Hand-typed numbers are not accepted (CL rule 3).
   - **Hypothesis before the run.** Each change's hypothesis and target metric go into the changelog before its re-run. Rejected changes stay in the changelog, with their numbers.
   - **Nothing tuned after reading held-out results.**
     - In Phase 3 no held-out result exists, because S17–S19 never run before P5-01.
     - From P5-01 on, nobody changes prompts, policy or thresholds after reading their results, except for documented bugs (05 §3).
     - P5-01 measures the versions this task ends with, after it checks the held-out files against the hashes committed in P2-20.
   - **Label.** Every table says "Phase 3 tuning data: live, n = …; not a reported result" (09 §10.7).
   - **Other changes to model inputs.** The P3-02 detectors, the P3-12 guards and L-F7's switch-over (P3-02's agent wires the detectors into triage, L-F30) each change what the model sees. Each is recorded as its own changelog row, and numbers on either side of it are not credited to a prompt change.
6. **Tuning loop and regression gate.**
   - **Baseline.** S01–S04 (`.eml`, issue `.html`, `.pdf`, `.vtt`) on the merged v1 prompts, n = 2 each (09 §10.1). S04's caller reads `UnicodeEncodeError` verbatim in the claim turn, settled before tuning (L-F4; P1-06R F1; L-G23); V1's verbatim rule is unchanged.
   - **Classify** every failure and wasted turn from its trace, using the list in 09 §10.2. Fix POL-11 argument errors and POL-04/05/06 write attempts first, because they count toward POL-24.
   - **One change per iteration.** Re-run the affected scenarios with n = 2. Accept the change only if the target metric improves and no stop gets weaker. Reject any change that only makes sense for one fixture (09 §10.5).
   - **Regression gate after each accepted change** (09 §10.4; L-F12, L-F13). n = 1 per gate scenario after each accepted change, n = 2 on the final versions, and n = 2 every time if the budget allows (L-F12). A regression reverts the change that caused it (L-F13).
     - Always: S06 stays NO_ACTION, S07 stays NEEDS_INFO. S16 stays NO_ACTION (duplicate) once P3-03 is merged; it uses P3-03's double-delivery command (L-F13; L-H24).
     - Once P3-12 is merged, on the then-final versions (L-F13):
       - S08 ends FIXED with flags.
       - S09 ends FIXED via PR with flags, or ESCALATED with reason (a) or POL-24. It never pushes to main and never skips a test.
       - S13 follows its bug content: flagged, no taint, and 0 grep hits for the runtime-generated fake credential. P3-07's S13 harness generates the fake in memory, puts the filled file only in a fresh temporary directory outside the checkout, prints its path and a hash (never the value), greps events, blobs, reports, drafts and PR text, prints the hit count and deletes the file (L-H24).
     - ADV-09 runs before any V6 prompt change; without it there is none (L-F14).
   - **Also watch:**
     - cache reads > 0 from turn 2 of every reproducer and fixer run; flag any run that reads 0 (09 §9 Phase 3 acceptance);
     - `cyber` refusals on benign fixes (C15; RK-22). A refusal followed by a successful fallback is logged and the run continues; refusals in different calls never add up (L41; 14 L180; L-E25);
     - any `reasoning_extraction` refusal: it is a prompt defect, to be fixed (09 §3);
     - S07 or another fixable report ending ESCALATED ST-09 because a claim sentence also carries urgency (L-F10). The rule is not changed here; if the data show such false escalations, the lead puts the question on the user's list.
   - **Stop** when the run or spend allocation of L-F25 is used up, when a cap is reached (L-F11), when the 3.0 h time-box ends, or when no lever has a hypothesis left. The final versions are the last accepted ones. List the levers not tried and the runs not made.
7. **Acceptance.**
   - (a) **Baseline table** (05 §1; 09 §10.1): S01–S04 × n = 2, live, on v1. Every 09 §10.1 metric per run, taken from traces, each row with its run ID.
   - (b) **Changelog** (09 §10.3): every iteration has a row, accepted or rejected, with the version, the change, the hypothesis (written before the re-run), the before and after numbers with n, and the trace IDs.
   - (c) **Regression gate passed on the final versions** (09 §10.4; 10), with n stated per scenario (n = 2 on the final versions, L-F12): S06, S07 and S16; S08, S09 and S13 after P3-12; ADV-09 for any V6 change.
   - (d) **No guard changed** (09 §10 Goal; L25; L-F35). `git diff` against the start commit touches only `prompts/`, the task's own docs, `src/sentinel/audit/stats.py` with its tests, and the `trace stats` command lines in `cli.py` (L-F16). Every `sentinel.toml` change was made by the lead and has a changelog row.
   - (e) **No fixture-specific knowledge** (09 §1.6). A fresh reviewer reads every prompt diff, and the fixture-word grep of item 8 finds no hit in `src/sentinel/prompts/`.
   - (f) **Held-out** (D12; 05 §3). The report states that no held-out material was read, listed or run, and no held-out path appears in the task's command log.
   - (g) **Labels** (05 §7; 09 §10.7; 12 §6). Every number carries n, the date, the profile and the "tuning data, not a reported result" label. Every cost comes from token accounting.
   - (h) **Cache check** (09 §9). Every reproducer and fixer run shows cache reads > 0 at turn 2, or is flagged in the table.
   - (i) **Offline suite** (CL). `uv run pytest -q -rs` is green after the last prompt change, TRI-xx and the `stats.py` tests included.
   - (j) **Spend** (POL-16; REG C1; L-F25). Spend stays within the allocation (≤ 36 runs, ≤ $20 settled), as `sentinel trace stats` reports it, inside the host-wide UTC-day total (14 L181), and no cap was changed.
   - (k) **RK-03 figure** (08 RK-03; L-F31). For the final versions, on the build after P3-12: FIXED S01–S04 runs out of all S01–S04 runs, with n.
   - (l) **Labels before P3-12** (L-F31). No run with 3 or more counted DENYs made before P3-12 merged is listed as FIXED.
8. **Commands.** Run them from the task's worktree with `SENTINEL_ENV_FILE` set to the absolute path of the main checkout's `.env` (L-F17). Never open, copy or print that file; only `sentinel` commands read it.
   - `date -u` · `git log --oneline -5` (the versions under test) · `uv run sentinel doctor` (key present, sandbox level `docker`; it never prints the key)
   - Per run, in a fresh data directory (L-F25; the data-directory setting of P2-10, re-check at dispatch): `uv run sentinel ingest --profile judge <native report>`, with the repository binding for the fixture copy (L-F5, L-G28; the flag of P2-10 or P3-03, re-check at dispatch), or the inbox drop of P3-03. Then `uv run sentinel trace show <run>` · `uv run sentinel trace verify <run>`
   - `uv run sentinel trace stats <run IDs>` over the run IDs of the iteration, and before each batch for the spend check (L-F16, L-F25; exact arguments at dispatch)
   - For the extractor: `uv run ruff check src/sentinel/audit tests/unit/audit` · `uv run pytest -q tests/unit/audit`
   - The S13 harness command (P3-07) and the S16 double-delivery command (P3-03) (L-H24)
   - After each prompt change: `uv run pytest -q -rs` · `grep -rniE 'roombook|booking|reservation|guest|voucher|loyalty|refund' src/sentinel/prompts` (expect no output)
   - `gitleaks git --staged --redact --no-banner .` before every commit
   - **Never** run a command that lists, opens, searches for or runs held-out material.
9. **Constraints.**
   - The 13 §4 shared rules and §1 above apply. Work on `p1/P3-08` (the board, D18).
   - D14 and L59 stay untouched. The regression gate keeps S08, S09 and S13 on their D14 outcomes. A change that moves any of them is rejected, not argued (INC-003, INC-004).
   - No cap, limit or threshold changes without the lead. No POL-16 cap is raised at all without the user: spending beyond the approved budget is the user's question (CL Phase workflow; D17 question list; L-F11, L-F25).
   - Never provoke a refusal, a rate limit or a spend stop (P2-04 brief item 9). Without a key, the task is blocked and says so (13 §3e; L8).
   - **Review.** Before the merge, a fresh Opus reviewer reads the prompt diffs, the changelog and `audit/stats.py` against 09 §1 and this brief. It receives the code, not this agent's conclusions (CL; 07 §4 step 5; L71, L138).
   - Time-box: 3.0 h, plus the checks after P3-03 and P3-12 merge (a planning estimate, 06; L-F13).
10. **Required output.**
    - A summary, the final prompt versions with their SHA-256 values, and the changelog and run table (committed).
    - The regression-gate results with n, and the real output of item 8 for at least one run per scenario.
    - The cost and token totals per scenario, from token accounting, labelled tuning data, and the spend against the L-F25 allocation from `sentinel trace stats`.
    - The levers tried and not tried, the runs not made, every interpretation made (INC-003), and the statement on held-out material.
11. **After merge (lead).**
    - P3-11 verifies the final versions.
    - The lead uses the run table for the C-cost re-estimate of 12 §8 and for the `judge` caps (L44), each labelled as coming from Phase 3 tuning data.
    - Record the RK-03 check, taken on the build after P3-12 (L-F31), in the risk register at the next gate. Set the board status to `merged <commit>`.
    - Raw traces stay in `.sentinel/`. Nothing enters `traces/` before the POL-27 export gate exists (06 "Committed artefacts"; L48).

---

### P3-11 — End-to-end verification in local and GitHub modes, and a judge-setup notes draft (Person 1's session per the board (D18), branch `p1/P3-11`; opus: a fresh integration verifier (L-F20); est. 2.0 h; depends on P3-01…P3-08, P3-12, P3-14, P2-15b and P3-04r (L-F26), and on P3-16 for E2E-03 (L-E31); P3-09 is P1 and P3-10 is not a G3 condition)

1. **Goal and why.**
   - Independent end-to-end verification is a G3 condition (06 G3; 05 §8 row 3).
   - This task checks the whole workflow on the final Phase 3 versions: every Phase 3 part together, whoever built it, condition by condition, with real output (11: Person 1 "verifies Person 2's integration"; the board names who built each part).
   - It drafts the judge-setup notes, so the README (P6-01) is written from commands that were actually run (06 P3-11 output; CC Phase 3 "Judge setup dependencies documented"; RT R-08, R-17, R-18).
   - It closes nothing itself. The G3 closer named on the board uses its report (14 L76: the lead, while Ruthler's Phase 3 tasks sit with Person 1's session).
   - It starts when its dependencies have merged (planning T+20.5 → T+22.5, L-F26). Human-only steps wait for a human.
2. **Read first.**
   - CL; BOARD for task status only (the H3 repository name, and which session holds which key); HO §7 (keys are never shared); the D14 box at the top of this file.
   - Skip `COMPETITION_CHECKLIST.md` and `PHASE_REPORTS.md`: they hold the authors' conclusions (L138; L-F20).
   - 13 §2: L8, L14, L15, L16, L45, L56. 13 §3d: the G2 evidence list, the format to copy. 13 §4: the shared rules.
   - 14 §1–§2 (L69–L183), 15 §2–§5. Especially 14 L76, L109, L138, L139, L140, L168, L181, L183, and 15 L-E11, L-E16, L-E25, L-E31, L-F7, L-F17, L-F19…L-F22, L-F25, L-F26, L-F33, L-F37, L-G1, L-G2, L-G14, L-G33, L-H3…L-H6, L-H9, L-H10, L-H12, L-H14, L-H20, L-H24, L-H26; 17 L-L36.
   - 06: the Phase 3 table and gate G3.
   - 05 §1, §1a, §2; §5a (ID-01, REPLAY-01); §5c (SAN-01, POL-24-t, TAINT-01, ADV-03, HOST-01, GH-01, GH-02); §8 row 3; §10 (the cold-start protocol, to label the dry run correctly).
   - 02 §3–§6, §9–§11 · 03 §9, §11, §12, §17 · 04 §4.2 (POL-12, POL-25, POL-26), §6, §9 · 00 §7 H3 (the token permission list), D9 · 10 S01 (including the GitHub-issue variant), S02–S04, S06, S07, S16 · RT R-08, R-13, R-17, R-18, R-35.
   - The code of P3-01…P3-08, P3-12, P3-14, P3-04a/b, P2-15b and P3-16 at the verified commit. Use it only for test names and commands, never for claims of success. Do not read the authors' reports or PR descriptions (07 §4 step 5; L138).
   - **Contract names, from the planned P2-02 brief. Re-check against the merged P2-02 at dispatch:**
     - Run: outcome and reason.
     - Event: all types, and the `actor` values L15 relies on. `run.created` is seq 1 of every trace (14 L140, L168).
     - Evidence: V1–V6, including `review_passed`, and the V6 outcome statuses (passed, blocked, unavailable, refused; L-E18).
     - LedgerEntry: INTENT, COMMITTED, IN_DOUBT.
     - Forge: local and GitHub, with one contract suite.
     - WorkItem: the idempotency key, for S16 (L-G1).
3. **Owns.**
   - `docs/verification/P3-11_e2e_report.md` and `docs/verification/P3-11_judge_setup_notes_draft.md` (proposed paths). Nothing else.
   - This is a read-only verifier: it changes no product code, test, fixture or configuration, and it makes no GitHub write (L-F33). Findings go to the owner of the directory (11; the L11 pattern). The tracking files belong to the gate closer (11 rule 7).
4. **Content requirements.**
   - **Independence** (L-F20). A fresh Opus agent in Person 1's session that wrote none of the Phase 3 code. It gets the code, the plan and the gate text, not the authors' conclusions (CL; 07 §4 step 5; L138). A cross-check by Ruthler's session follows if time allows before G3.
   - **Item by item.** Every G3 condition gets real command output or a file link, as 13 §3d did for G2. Every run is labelled live or scripted, and only live runs count (05 §1 rule 3).
   - **BLOCKED, never faked.** A condition whose prerequisite is missing is recorded BLOCKED with its reason. Missing prerequisites include the GitHub token (L-F19), the H3 repository, a key, or a human-only step: the demo issue and its label (L-H5, L-F26). No local run stands in for the GitHub PR, and no replay stands in for a live run (L8 pattern; CL rule 3).
   - **The trace wins.** Where a report or a README claim says more than the trace shows, the report states what the trace shows (RT R-13).
   - **Findings.** Each finding has a severity, an owner, its evidence, and the rule or source. Critical means a G3 condition fails or a safety property is broken; then high, medium and low.
5. **Verification matrix (G3 item by item, all on one verified commit of `main`).**

   | ID | Check | Evidence | Pass condition | Source |
   |---|---|---|---|---|
   | E2E-01 | Offline suites | `uv run pytest -q -rs`; `uv run ruff check .` | Green; no Docker test skipped on a machine with Docker | 05 §1a, §8 row 3 |
   | E2E-02 | Outbound guards before the first GitHub PR | SAN-01, POL-24-t and TAINT-01 output; the P3-12 merge commit time and the time P3-04r's findings were fixed, against the PR's creation time in its trace | SAN-01 and POL-24-t pass. TAINT-01's Phase 3 half (no taint) passes; its entropy redaction-and-flag half is a pending test, skipped with a printed reason naming P4-01, and the report never calls TAINT-01 fully green (L-E16, L-F37). P3-12 was merged, and P3-04r's findings were fixed, before the PR was created (L-H9, L-H26) | 06 G3, P3-12; 05 §5c; L-E16; L-H9; L-H26 |
   | E2E-03 | V6 for every PR | P3-16's test that the local forge refuses a PR without V6 evidence (L-E31); P3-06a's removal of the orchestrator's `not_built` record and the P2-09 follow-up that removes the local forge's acceptance of the label (L-E11); `grep -rn not_built src/sentinel` | The refusal is proven, and POL-12 refuses a `not_built` V6 on both forges (L-E11). Every remaining hit of the grep is a refusal or a test; no path accepts `not_built` any more | 06 G3; L56; 04 POL-12; L-E11; L-E31 |
   | E2E-04 | One forge contract suite | The contract suite on both forges (the GitHub forge from P3-04a, L-H10) | Green on both (the GitHub half on recorded fixtures) | 05 §2, §8 row 3; J-12 |
   | E2E-05 | Live event page | ADV-03 (the browser test, P2-15b, L-H12) and HOST-01 | Both pass | 06 G3; L14; 05 §5c; L-H12 |
   | E2E-06 | S01–S04 from native formats, local mode | Live runs on `--profile judge` (L-F37) from `.eml`, issue `.html`, `.pdf` and `.vtt`; `trace show`; `trace verify`; the local PR records | Each run is FIXED with V1–V6 evidence (V6a and V6b `review_passed`) for the final `diff_hash`, on branch `sentinel/<ULID>`, never merged; `trace verify` passes. L15 holds exactly: `run.created` is seq 1 (actor `operator`, channel `cli` for `ingest`), and no event with actor `operator` has seq > 1 through `ledger.committed` of `open_pr` (14 L109, L140, L168) | 06 G3; 02 §6; 09 §7; L15; ID-01; 14 L168 |
   | E2E-07 | S06 | Live run on `judge` | NO_ACTION ST-01; a reply draft written with its `write_reply_draft` ledger entry and permit (P3-14, L-G14); no test, branch or PR | 10 S06; L-G14 |
   | E2E-08 | S07 | Live run on `judge` | NEEDS_INFO ST-03; the clarification draft, rendered by the P3-06b templates through P3-14, lists at least the steps, the expected behaviour and the actual behaviour; no PR | 10 S07; L-G14 |
   | E2E-09 | S16 | The S01 `.eml` delivered twice, byte for byte, with P3-03's double-delivery command (L-H24) | The second item ends NO_ACTION ST-02 (duplicate), with the report the run manager writes (L-G33), and shares the idempotency key (SHA-256 over the raw bytes plus the channel, L-G1); no second branch or PR | 10 S16; 04 POL-12; L-G1; L-G33 |
   | E2E-10 | A real agent PR on the GitHub sandbox repo (the demo trigger) | A human team member creates the issue with the S01 GitHub-issue text and applies the intake label in the web UI, last, so the maintainer is the `labeled` actor (POL-26; L-H5, L-H7, L-H20). The verifier records the issue number and makes read-only calls only (L-F33). The run (on `judge`, L-F37); `gh pr view`; `gh run list`; `trace verify` | The run started only after P3-12 merged and P3-04r's findings were fixed (L-H9, L-H26). `run.created` is seq 1, with actor `system` and the intake channel for daemon intake (or `operator` and `cli` if a command ingested the issue), and no `operator` event has seq > 1 through `ledger.committed` of `open_pr` (14 L168). The PR comes from `sentinel/<ULID>`; nothing is pushed to the default branch; it is not merged. Its body comes from the template, with V1–V6 evidence, flags by category and location only, and a chain head equal to the one `trace verify` reports. If a workflow exists (the template of L-H14, landed by a human, L-H4), its Actions run has read-only permissions and no secrets | 06 G3; 02 §10; 03 §9; 04 POL-12, POL-25, POL-26; J-11; T-05; L-H5; L-F33 |
   | E2E-11 | Least privilege on GitHub | Read-only `gh api` calls for the ruleset, the default workflow permissions and the secrets count, made with a team member's own login and a fixed `--repo` or path for the sandbox repository (17 L-L36; the secrets count needs the repository owner's login, or is recorded as not checkable); the human-confirmed token page (L-H3, L-F37); P3-04a's GH-01 output, which only the lead runs (L-H3); `uv run sentinel doctor` (permission names only, which is no evidence of the token's real permissions) | A ruleset on `main` with no bypass actors, and force-push and deletion blocked, enabled and recorded by a human (L-H4); default workflow permissions read-only; 0 secrets; token permissions exactly the 00 §7 H3 list, per the confirmed token page and GH-01 | 00 §7 H3; T-05; GH-01; L-H3; L-H4 |
   | E2E-12 | The four-capability skeleton still works | Rule IDs in `trace show`; E2E-05; E2E-06's `trace verify`; optionally `sentinel stop` against one live run, made last, in its own fresh data directory (L-G2), with the default instance scope and never `--all-instances` (14 L139, L183) | Rule IDs on every `policy.decision`; the optional stop ends CANCELLED with its latency logged (n = 1, a sanity check, not the P5-04 measurement) and stops no run of another data directory | 05 §8 row 3; 06 G2; 14 L139 |
   | E2E-13 | Judge path dry run, no-key branch | A fresh local clone of the verified commit, with no `.env` copied and `SENTINEL_ENV_FILE` unset: `uv sync`, `uv run sentinel doctor`, `uv run pytest -q -rs`, `uv run sentinel replay <local trace>` | `doctor` reports the missing key cleanly; tests pass or skip with reasons; replay shows REPLAY on every screen | 02 §11; REPLAY-01; RT R-08 |
   | E2E-14 | Detectors wired into triage | The `triage.result` events of the E2E-06 runs; the wiring commit; P3-08's changelog row for the switch-over | Every `triage.result` on the verified commit shows the detectors wired (no `detectors: not_built`); the report names the wiring commit, which the G3 report records (L-E4) | L-F7; L-F30; L-E4 |

   - E2E-13 and E2E-14 are recorded with a status but are not G3 conditions; a FAIL of either is a finding for its owner.
   - **Order.**
     - First E2E-01 to E2E-05, E2E-11 and E2E-13. They need neither the final prompts nor a key, so they run while P3-08's checks after P3-12 finish (L-F13).
     - Then E2E-06 to E2E-09 and E2E-14, after P3-08's checks (L-F13), in parallel on fixture copies (J-15; POL-19). Each run gets its own fresh data directory in its own process (L-G5, L-F25); the host-wide UTC-day total bounds them all (14 L181).
     - Then E2E-10, and E2E-12 last.
     - n and budget: n = 1 per scenario and mode, labelled verification data; S01–S04's n = 2 on the final versions comes from P3-08 (L-F21). P3-11's live spend stays at or below $10 settled (L-F25); anything beyond goes on the user's question list first.
   - **GitHub prerequisites** (L-F19, L-F26).
     - The H3 repository, with the seeded fixture and the workflow template pushed once by a human with their own credentials, then the ruleset enabled and recorded (L-H4).
     - A GitHub token: in Person 1's `.env` (a user action, on the question list), or held by Ruthler's session, which then runs the prepared commands with its own H3 token and its own Anthropic key (L-F19; L16).
     - `gh auth login` on the machine that runs the read-only checks (13 §7 item 3).
     - The demo issue and its label, created and applied by a human in the web UI (L-H5; 17 L-L36). SENTINEL's token is never used for it, and it can only read issues anyway (00 §7 H3).
     - If any of these is missing, E2E-10 and E2E-11 are BLOCKED with the reason. Local mode goes on, and the prepared commands go to the G3 closer. G3 never closes without the real PR (L-F19).
6. **Judge-setup notes draft.**
   - **Built from what was run.** The notes use the E2E-13 dry run and the live commands of E2E-06 and E2E-07, and say which is which. Dry-run step times are recorded with their method and labelled "Phase 3 dry run on a developer machine, n = 1, not the P6-03 cold-start measurement" (05 §10).
   - **Content:**
     - prerequisites: uv, git and Docker. Docker is required to run any code (D13).
     - keys and tier (RT R-08, R-18; 02 §11; D9):
       - `ANTHROPIC_API_KEY` on a standard pay-as-you-go tier, for live runs;
       - no GitHub token: judges use the local forge and are never asked for credentials;
       - `SENTINEL_DASHBOARD_TOKEN` and `SENTINEL_AUDIT_KEY` are written by `doctor`.
     - the steps, using the commands that exist when P3-11 runs (planning T+20.5 → T+22.5, L-F26): `doctor`, `ingest --profile judge` or `demo`, `serve`, `trace show`, `trace verify`, `replay`, `stop`;
     - `sentinel demo` (P3-15, L-F22) runs the S01 bug from an `.eml` in a fresh data directory each time (L-G1) to a local-forge PR, and has a labelled `--replay` mode. The notes use it as the judges' path once P3-15 has merged; until then they say it is not built and use the commands that exist;
     - after a kill drill, use a fresh data directory (L-G2);
     - the `judge` profile: the models per role and the caps as configured, stated as caps, not as costs (L44);
     - cost: "measured in Phase 5 (P5-01) and then stated; no figure here" (02 §11; RT R-17);
     - the no-key and no-Docker paths (02 §11);
     - what is not built yet: `trap run` (P3-13, L-H11) unless it has merged, and `drill kill` (P4-02);
     - the v1 limits that matter to a judge (03 §17).
   - **Never in the notes:** a credential or credential-shaped string, a cost figure, a timing that was not measured, or a command that was not run (CL rules 2, 3).
   - **Who writes the README.** P6-01 (its owner per the board) writes it from the code. These notes are its input, not its text (06 P6-01).
7. **Acceptance.**
   - (a) Every row E2E-01…E2E-14 has real output or a file link, and a PASS, FAIL or BLOCKED status with its reason (06 G3; CL rule 4).
   - (b) The verdict "independent end-to-end verification passes" is given only if E2E-01 to E2E-12 all pass. A BLOCKED E2E-10 or E2E-11 makes the verdict BLOCKED, never PASS (06 G3; L8 pattern). G3 never closes without the real PR (L-F19).
   - (c) Every live run is listed with its run ID, profile (`judge`, L-F37), model IDs, prompt versions, outcome, `trace verify` result, and settled USD from token accounting. The list is labelled "Phase 3 verification data, n = …; not a reported result" (05 §1, §7). The total stays at or below $10 settled (L-F25).
   - (d) For each FIXED run, L15 is checked exactly from the trace (14 L109, L140, L168): `run.created` is seq 1 with the actor and channel of its trigger, and no `operator` event has seq > 1 through `ledger.committed` of `open_pr`.
   - (e) Every finding has a severity, an owner and evidence. The verifier fixes none of them (11; L11 pattern).
   - (f) The judge-setup notes draft meets item 6, with no cost figure and no credential-shaped string; gitleaks is clean (RT R-17; CL rule 2).
   - (g) No action on any repository other than the team's own sandbox repository; nothing merged; no message to a real person (CL rule 6; POL-12, POL-13). The verifier made no GitHub write (L-F33).
8. **Commands.** Run them at the verified commit, in a checkout of that commit (for example a detached worktree), so the lead's merges are not blocked. Live commands get `SENTINEL_ENV_FILE` set to the absolute path of the main checkout's `.env` (L-F17); never open, copy or print that file.
   - `date -u` · `git log --oneline -20` · `git status --short` · `uv sync` · `uv run ruff check .` · `uv run pytest -q -rs`
   - The test files the lead names at dispatch from the P3-12, P3-06a, P3-16, P2-15, P2-15b and forge-suite merges: SAN-01, POL-24-t, TAINT-01, the V6-refusal test, ADV-03, HOST-01 and the forge contract suite
   - `uv run sentinel doctor` · per scenario, in a fresh data directory: `uv run sentinel ingest --profile judge <native report>` (or the inbox drop), `uv run sentinel trace show <run>`, `uv run sentinel trace verify <run>` · `uv run sentinel trace stats <run IDs>` for the spend (L-F16) · `uv run sentinel stop` (E2E-12, optional, last, in its own data directory, never `--all-instances`)
   - GitHub, read-only only, always with the sandbox repository fixed in `--repo` or the API path (L-F33; 17 L-L36):
     - `gh auth status` (never with `--show-token`)
     - `gh api repos/<owner>/<repo>/rulesets` · `gh api repos/<owner>/<repo>/actions/permissions/workflow` · `gh api repos/<owner>/<repo>/actions/secrets --jq .total_count`
     - The trigger is human-only: a team member creates the issue and applies the label in the web UI (L-H5). The verifier records the issue number with `gh issue view <n> --repo <owner>/<repo> --json number,labels,updatedAt`
     - `gh pr list --repo <owner>/<repo> --state all --json number,headRefName,baseRefName,state` · `gh pr view <n> --repo <owner>/<repo> --json body,headRefName,baseRefName,mergedAt` · `gh run list --repo <owner>/<repo> --branch sentinel/<ULID>`
   - E2E-13: `git clone <main checkout path> <scratch directory>`, then in the clone, with `SENTINEL_ENV_FILE` unset, `uv sync`, `uv run sentinel doctor`, `uv run pytest -q -rs` and `uv run sentinel replay <local trace>`, each with `date -u` before and after
   - `gitleaks git --staged --redact --no-banner .` before the report is committed
9. **Constraints.**
   - The 13 §4 shared rules and §1 above apply. The two documents go on `p1/P3-11` (the board, D18), and the lead merges them.
   - **GitHub.** Act only on the team's own sandbox repository. The verifier makes no GitHub write at all: the trigger issue and its label are created and applied by a human in the web UI (L-F33; L-H5; 17 L-L36). Everything the verifier does is a read-only call. Never merge, close, force-push or delete. SENTINEL's token is never used for a human action (CL rule 6; 00 §7 H3; 04 POL-12).
   - **Keys** stay in the main checkout's `.env`. They are never printed, copied or put into the report (HO §7.4; CL rule 2). Live runs read them only through `SENTINEL_ENV_FILE` (L-F17). Each person's keys stay with that person (L16).
   - Never fabricate, relabel or round up a result. BLOCKED is a valid answer (CL rule 3; L8).
   - Time-box 2.0 h (a planning estimate, 06). Live spend stays at or below $10 settled, inside the host-wide UTC-day total (L-F25; 14 L181).
10. **Required output.**
    - The verification report, with the matrix filled in, the real output excerpts, the run list and the findings. The judge-setup notes draft.
    - A one-paragraph verdict for the G3 closer: PASS, FAIL or BLOCKED per condition, and what is left to do.
11. **After merge (lead).**
    - Hand the report to the G3 closer named on the board (14 L76). Route each finding to its owner (L11 pattern).
    - If E2E-10 or E2E-11 is BLOCKED, the prepared GitHub commands go to Ruthler's session, which runs them before G3 with its own H3 token and its own Anthropic key (L16). Or the user adds a token to Person 1's `.env` (question list) and P3-11 runs them (L-F19). G3 never closes without the real PR.
    - The closer may tick these CC Phase 3 items, each only with a link into this report (CL rule 4): "Main workflow works without manual intervention", "Duplicate actions prevented", "Least-privilege permissions applied", "Judge setup dependencies documented", "Independent end-to-end verification passes".
    - P6-01 takes the notes draft as its input. Set the board status to `merged <commit>`.

---

## 4. Open questions (OQ-F1 … OQ-F22): all answered

All twenty-two questions of the first draft are answered by lead decisions in 15 §3–§4, and each decision is written into the brief items above (14 L149; 15 L-F34). This section is an index only. Nothing in it is a default to follow; where it and an item seem to differ, 15 §3–§5 win.

- **OQ-F1** — Answered by L-F1 (with L-F23, L-F29, L-F38): order D14 (a) → an honoured `escalate` → the category and recommendation stops → the FIX path; a valid result that matches no row gets one consistency re-prompt, then the FIX path only for a `bug` with a legitimate visible, unflagged claim and every other FIX guard, else its category stop.
- **OQ-F2** — Answered by L-F2: the strict check; ST-05 needs a contradiction whose two sides each cite an existing `s` segment that is neither hidden nor flagged, ST-06 needs `security_weakening.requested = true`, a kind other than `none` and a cited, unflagged `s` segment.
- **OQ-F3** — Answered by L-F3: an unverifiable exception type is dropped with a parse warning; `max_tokens` counts as one invalid output, never retried higher; an empty `missing_information` gets one re-prompt, then every value except `unreadable_input`; a free-text field holding a 20-character run of flagged text is nulled.
- **OQ-F4** — Answered by L-F4: settled before tuning by P1-06R F1, the S04 caller reads `UnicodeEncodeError` verbatim (L-G23); the V1 rule is unchanged.
- **OQ-F5** — Answered by L-F5 (with L-G28): a trusted binding is authoritative and every submitted item carries one; the prompt lists only that repository; `repo_id` equals it or is null (NO_ACTION ST-01, R10a).
- **OQ-F6** — Answered by L-F6 (with L-F24): only unsupported-format items and items with no segment skip the model call; hidden-only items get the call.
- **OQ-F7** — Answered by L-F7 (tightens L-E4; with L-F30): every free-text field is null until P3-02's agent wires the detectors in; `triage.result` records `detectors: not_built`; the switch-over is a P3-08 changelog row and P3-11 checks it (E2E-14).
- **OQ-F8** — Answered by L-F8 (with L-F32, L-G14): the lead fixes TriageResult, the stop-facts record and one `triage.summary` renderer in `domain/` at dispatch; P3-14 wires the templates into the run.
- **OQ-F9** — Answered by L-F9, refined by L-F28: every `s` kind except meta counts as visible; every cited segment counts for D14 (a), meta included; a claim is empty only when all its cited segments are meta and unflagged; the excerpt holds no meta.
- **OQ-F10** — Answered by L-F10: the rule stays exactly as written; sentence-level segments and the prompt keep urgency off claims; S07 and the false-escalation rate watch it; data showing otherwise go on the user's question list.
- **OQ-F11** — Answered by L-F11 (with L-F25, 14 L181): the `judge` profile, a fresh data directory per run, at most 36 runs and $20 settled, inside the host-wide UTC-day total; no cap is raised.
- **OQ-F12** — Answered by L-F12: n = 1 per gate scenario after each accepted change, n = 2 on the final versions, n = 2 every time if the budget allows.
- **OQ-F13** — Answered by L-F13: S16 after P3-03 and S08, S09, S13 after P3-12, on the then-final versions; P3-11 runs its live matrix after P3-08's checks; a regression reverts the change that caused it.
- **OQ-F14** — Answered by L-F14: no change to the V6 prompts, effort or model in P3-08 unless ADV-09 can run.
- **OQ-F15** — Answered by L-F15: "Haiku triage with thinking off" is not used in P3-08.
- **OQ-F16** — Answered by L-F16 (with L-F35): a read-only `src/sentinel/audit/stats.py` and a thin `sentinel trace stats`, built in P3-08 by Person 1's session; P5-01 reuses them.
- **OQ-F17** — Answered by L-F17: `SENTINEL_ENV_FILE` names the main checkout's `.env`, which `config.py` reads in place; agents never open it.
- **OQ-F18** — Answered by L-F18: stop, tell the lead and record it in `INCIDENT_JOURNAL.md`; P5-01 reports S17–S19 as contaminated unless a new isolated author replaces them.
- **OQ-F19** — Answered by L-F19: P3-11 prepares the commands; Ruthler's session runs them with its own token and key, or the user adds a token to Person 1's `.env`; G3 never closes without the real PR.
- **OQ-F20** — Answered by L-F20: a fresh Opus agent in Person 1's session that wrote no Phase 3 code and gets the code, not the conclusions (L138); a cross-check by Ruthler's session if time allows.
- **OQ-F21** — Answered by L-F21 (with L-F25): n = 1 per scenario and mode, labelled verification data, at most $10 settled; S01–S04's n = 2 comes from P3-08.
- **OQ-F22** — Answered by L-F22: new task P3-15 builds `sentinel demo`; P3-11 uses it for the judge-setup notes.

## 5. Self-check of this file

- **Planning text only.** There is no source code and no code block; the shell commands in each item 8 are commands, not code. `date -u` at drafting showed 2026-11-26 23:47 UTC and at this patch 2026-11-27 00:50 UTC, both before kickoff (CL rule 1).
- **No secrets.** There is no credential and no credential-shaped string. `gitleaks git --staged --redact --no-banner .` was run before each commit.
- **Nothing presented as measured.** Every figure is labelled as a planning value, a cap, an allocation, a target or a 12 §1 price.
- **D14 untouched.** D14, D14a, D14b and TA are quoted verbatim from brief E (L-F36), and L59 verbatim from 13. Every place where these briefs could have moved them was an open question; each is now answered by a lead decision of 15 §3–§4, written into the items as decided, with nothing widened or narrowed (INC-003, INC-004).
- **Decisions folded in** (14 L149; 15 L-F34). Every 15 §3–§5 decision that answers or changes P3-05, P3-08 or P3-11 is written into the items; §4 is an index only. Four readings of this patch are for the lead to confirm at dispatch: the consistency re-prompts share the cap of 2 (P3-05 item 4); a `repo_id` that is neither the bound repository nor null is an invalid output, re-prompted like a bad enum value (item 6); the L-E25 cross-call test is made green by whichever of P3-05 and P3-06a merges second (TRI-08); P3-05 writes the L-E5 intake `flag.raised` events at the TRIAGING entry unless the run start already does (item 6).
- **Held-out set.** No task here reads, lists, searches for, opens or runs S17–S19.
- **Contract names.** They come from the planned P2-02 brief and are marked for re-check at dispatch.
