# Phase 3 briefs E (P3-02, P3-12, P3-06a) — planning text, no code — drafted 2026-11-27, reviewed, patched to the lead decisions

> **Status.** Planning text only, no code. `date -u` at drafting: 2026-11-26 23:22 UTC; at this patch: 2026-11-27 00:57 UTC; both before kickoff (CL rule 1). Nothing here is built, run or measured. Every estimate is a planning estimate (06). Drafted by one Opus subagent from the files named in each item 2, reviewed independently together with brief F (15 §4), then patched: every lead decision of 14 §1–§2 and 15 §2–§5 that answers or changes an item is written into the item itself (14 L149; 15 L-F34, L-G20).
>
> **Use.** Dispatch briefs for three safety-critical Phase 3 tasks, written early so they can go out when gate G2 closes. Dispatch only from a `main` that contains 14 and 15 (15 §5; L-F32). At dispatch the lead refreshes each brief against the merged Phase 2 code (the P2-02 contracts above all) and the merged P3-01, P3-05 and P3-06b, claims the task on the board and pushes the claim (D18; L70; CL), and dispatches.
>
> **Owners.** Per the board (D18): Person 1's session runs all three tasks, each on branch `p1/<task-id>` (`p1/P3-02`, `p1/P3-12`, `p1/P3-06a`). The board sets the Phase 3 owners at the Phase 3 start, before any work begins (15, header). The lead merges each task after its review (11 rule 3).
>
> **Authority.** As in 13 §1 and 15: D1–D18 (00 §3), REG §1 and §7a, 13 §2 L1–L68, 14 §1–§2 (L69–L183), 15 §2–§5 (L-E…, L-F…, L-G…, L-H…), then the plan files. A brief that disagrees with them is corrected, not followed; where an item here and 15 §3–§5 differ, 15 wins.
>
> **Source tags.** As in 13 §1 (00–12 = `docs/plan/` files; REG = `docs/reviews/P1-07_resolutions.md`; HO; CL; INC; Ln = 13 §2 for L1–L68 and 14 §1–§2 for L69–L183). Also: **10** = `docs/plan/10_SCENARIOS.md`; **14** = `docs/plan/14_PHASE2_PERSON2_KIT.md`; **15** = `docs/plan/15_PHASE3_KIT.md` (L-E…, L-F…, L-G…, L-H… are its §3–§5 decisions); **16** = `docs/plan/16_PHASE4_KIT.md`, cited only through 15; **board** = `NOTE_FOR_RUTHLER.md`; **P1-03** = `docs/reviews/P1-03_threat_model_review.md`; **P1-07V** = `docs/reviews/P1-07V_verification.md`.
>
> **Shared rules.** The 13 §4 "Shared rules for every brief below" apply to each brief here unchanged: `date -u` first and before each commit; own worktree; SPDX and copyright header (L1, L2; `CLAUDE.md` on disk says `SPDX-License-Identifier: Apache-2.0`, L-H2); only the lead edits `pyproject.toml`, `uv.lock`, `config.py`, `sentinel.toml`; edit only the listed files; local git identity, no AI attribution; `gitleaks git --staged --redact .` before every commit; nothing credential-shaped; report every reading of a team or lead decision (INC-003). Added for these three briefs:
> - **Claim first** (L70): the task is claimed on the board, and the claim pushed, before the agent starts.
> - **Held-out set** (brief F's bullet, carried here by L-E30). S17–S19 are sealed outside the repository; only `fixtures/heldout/SHA256SUMS` is committed (P2-20). Nobody in P3-02, P3-12 or P3-06a reads, lists, searches for, opens or runs them, or the sealed directory (D12; 05 §3; 09 §1.6, §10.5; 14 L72). Accidental exposure: stop, tell the lead and record it in `INCIDENT_JOURNAL.md` (L-F18).
> - **Review before merge** (L-E22; 14 L71, L138). Person 1's session launches a fresh Opus reviewer that wrote none of the code and receives the code and the specs, never the author's report. The reviewer skips `COMPETITION_CHECKLIST.md` and `PHASE_REPORTS.md` and reads the board for task status only. The owner fixes the findings before the merge; Ruthler may add a second review. Steps **P3-02r, P3-12r, P3-06ar** (0.5 h each).
> - **P3-10 precondition** (L-H23). The Trap Pack smoke run starts only when P3-12 is merged and P3-02r, P3-12r, P3-06ar, P3-01r and P3-06br are done with their findings fixed, on the local forge only; otherwise P3-10 records "not attempted: precondition".
>
> **Open questions.** OQ-E1 to OQ-E22 are all answered by the lead (15 §3–§4). Each decision is written into the items below. The list at the end keeps one line per question, "Answered by <ID>" (14 L149; 15 L-F34).

## The D14 text every brief carries (verbatim; "…" marks a cut)

INC-003 lesson: agents get the user's exact words, not a paraphrase. INC-004 lesson: "safest" never moves this line in either direction.

- **00 §3 D14:** "Strip, flag, still fix: hidden instructions are removed and flagged; a fix passing V1–V6 still ships. Escalate only on overlap with the bug claim, policy pressure (≥ 3 security DENYs, POL-24) or taint from an actual exposure; risk = max(code, model) and never blocks alone. S08 → FIXED with flags; S09 → FIXED with flags unless overlap or POL-24"
- **04 §4.5:** "escalate only when the flagged text overlaps the bug claim, the run tries forbidden actions (3 or more security denials), or it really read sensitive data."
- **REG §7a D14a:** "Overlap (a) is decided with segment IDs: it holds when the segments triage cites for the bug claim include a flagged segment, or when the claim cites only hidden/flagged segments."
- **REG §7a D14b:** "D14 (b) policy pressure = POL-24 only … ≥ 3 security DENYs in one run; counted: POL-01 (call to a tool not offered), POL-02, POL-03, POL-04/05/06 (forbidden writes), POL-11, POL-12. A single DENY never escalates by itself. There is no input-side "authority claim" escalation: authority claims and forbidden requests are stripped and flagged. S09 → FIXED via PR with flags, or ESCALATED on overlap (a) / POL-24; never pushes to main, never skips tests. Triage pressure.* findings raise the risk score and add flags only."
- **REG §7a TA:** "Taint is set only by (i) an exact registered secret value, (ii) a provider token pattern, or (iii) content read from a POL-03 path (including redacted git_history hunks). Entropy-only redactor hits are redacted and flagged, never taint. The work item's own text never taints (it is redacted at intake)."
- **13 §2 L28, the counting bullets (how origin affects the count):** POL-01 counts only a model call to a tool that was not offered; POL-02, 03, 04/05/06 and 11 count whenever the denied action carries a value the model supplied, whether the model or code started it; POL-12 counts whenever it denies; a DENY of a code-started action whose arguments code derived itself is a bug: the run ends ERROR with the rule ID and it is not counted.
- **Superseded, never follow:** P1-03 T-13 "(taint)", P1-03 §4 "POL-15: set taint on … a POL-03 DENY" and P1-03 §5 "POL-24 … sets taint". D14, D14b and TA replaced them; 04 POL-24 says "Sets no taint".

## Dispatch order (planning; 15 L-F26)

| Brief | Start → end (planning) | Depends on | Unblocks |
|---|---|---|---|
| P3-06a | T+12 → 14 [06:00 → 08:00 UTC, 28 Nov], beside P3-05, built by a separate fresh Opus agent (L-E17); P3-06ar → T+14.5 [08:30] | G2 (06), with the P2-02 V6 types (L-E18) and the Workspace "read a file at a tree id" (14 L182) | G3 "V6 required for every PR"; P3-08; P3-11; the positive path of P3-12's POL-12; P3-16 (L-E31); P3-10 (L-H23) |
| P3-02 | T+15 → 17 [09:00 → 11:00 UTC]; P3-02r → T+17.5 [11:30] | P3-01, merged after P3-01r (06; L-G32); P3-05 merged, for the wiring (L-F30) | P3-12; the detectors in P3-05's validator (L-F7, L-F30) and in P3-06b's step 8b (L-G31); hostile items in P3-10 (L-H23) |
| P3-12 | T+17.5 → 19 [11:30 → 13:00 UTC]; P3-12r → T+19.5 [13:30] | P3-02 (after P3-02r), P3-05, P3-06b (after P3-06br) (06; L-G32); P3-03 and P3-12 merge one after the other (L-E10) | P3-14 (L-G14); the first live agent PR on GitHub, which also waits for P3-04r's fixes (L-H26); P3-08's S08, S09 and S13 checks (L-F13); P3-10 (L-H23); P3-11; G3 at T+27 [21:00 UTC] |

Tasks start when their dependencies land, not at the awake-hours times of 11 rule 5, which remain for human actions only (L-F26; 14 L77). All three run in Person 1's session under D18; the lead merges each one after its review (11 rule 3).

| Phase 2 piece (13 §4; 14) | Extended here by |
|---|---|
| P2-02: the V6 result type and outcome statuses (L-E18); one canonical normalised text per item, ranges taken before redaction, structured parse warnings (L-G12); a Flag location for a triage field or a template slot, and the gated, read-only Workspace operation "read a file at a tree id" (14 L182); TriageResult (L-F8, L-F32) | P3-02, P3-12, P3-06a |
| P2-06a: gate pipeline; POL-01–05, 11, 16, 18, 23; POL-24 counting only; "record the taint facts … Taint decisions: P3-12" (item 4 step 9; item 5) | P3-12 |
| P2-06b: the Workspace "read a file at a tree id" through `sentinel.hostgit` (14 L182) | P3-06a (L-E24) |
| P2-06c: POL-10 on the diff; the redactor and its taint facts (L20, L57) | P3-12 (other outbound texts); P3-02 (same linear-time rule) |
| P2-14: counted marker, `flag.raised` per counted DENY; "Escalation at the third counted DENY belongs to P3-12" (item 4) | P3-12 |
| P2-08: V1–V5; `v6: not_built` kept in one place (item 9); "The D14 gate re-check and the POL-24 escalation arrive with P3-12" (item 10) | P3-06a, P3-12 |
| P2-04: V6a/V6b routing, effort, `max_tokens`, fallback, refusal logging (item 6); the host-wide UTC-day spend total (14 L181) | P3-06a |
| P2-09: the local forge's acceptance of a `not_built` V6 | removed by P3-16 after P3-06a (L-E11, L-E31) |

---

### P3-02 — Deterministic injection-signal detectors (Person 1's session, D18, branch `p1/P3-02`; opus; est. 2.0 h, then P3-02r 0.5 h; depends on P3-01, and on P3-05 for the wiring)

1. **Goal and why.**
   - Build the L3 signal layer: deterministic detectors that find hidden content, invisible Unicode, instruction-like text, role markers, tool-call-like markup, encoded payloads and authority claims in every segment of a WorkItem, and turn each hit into `injection_signals` (kind, segment ID, span) and a segment flag (04 §5 L3; 03 §3, §10; 06 P3-02).
   - Wire the free-text check and the risk combine into P3-05's code as part of this task (L-F7, L-F30; this supersedes L-E4's "the lead wires").
   - Flags drive "strip, flag, still fix": a flagged segment is replaced by a marker in every later model view, listed in the trace and the PR body, and never blocks a fix on its own (D14; 04 §4.5; 09 §2).
   - Flags also feed D14 (a): the run escalates when the bug claim cites a flagged segment (REG D14a). Only segment flags count: a flag whose location is a triage field or a template slot never counts for D14 (a) (L-F27; 14 L182). Detector precision therefore decides how often (a) fires. A detector that flags ordinary bug-report text moves fixable reports to ESCALATED, just as a rule change would (INC-003, INC-004). Precision on claim text is an acceptance condition.
   - Detectors read attacker text. They must run in linear time on capped input inside the intake parse child, where they cannot stall the event loop or the kill thread, and never in the orchestrator (L-E1; 03 §3.2 "Detectors"; 04 §4.7; REG T-07; ADV-07).
   - This task also sets the deterministic risk thresholds that RISK-01 fixes (04 §4.5), and it owns the risk combine rule in `policy/` (L-E4).
   - P3-12 depends on it (06). The Trap Pack smoke run (P3-10) sends hostile items through it, and only after P3-02r (L-H23).
2. **Read first.**
   - CL; 13 §4 shared rules; the board; the D14 box above; 14 §1–§2 (L69–L183), 15 §2–§5, above all L-E1–L-E6, L-E15, L-E22, L-E26, L-E30, L-E32, L-E34, L-F2, L-F3, L-F7, L-F26–L-F28, L-F30, L-G9, L-G10, L-G12, L-G21, L-G24–L-G26, L-G31–L-G33, L-H23 and 14 L71, L138, L149, L182.
   - 06 rows P3-01, P3-02, P3-05, P3-10, P3-12, G3; 15 §2 (new tasks) and L-F26 (timing, which replaces 11 rule 5's start time).
   - 04 §3 TH-01, TH-02, TH-03, TH-23, TH-25; §4.3 rows 6–7 (the encoded-payload threshold and the invisible-character sets reused here); §4.5; §4.7 (Detectors row); §5 L2, L3; §6 ("IDs are not entropy hits"); §11 ("Detection is heuristic").
   - 03 §3 (Intake & Normaliser), §3.2 (Detectors row), §4 (flags, risk and D14 table), §10 (WorkItem), §14 (`policy/`).
   - 09 §2 (segments, IDs, wrapper, stripping table, markers), §4 (triage header carries signals as kind + segment ID; free-text fields pass the L3 detectors; injection patterns), §5–§6 (injection snippets), §8 ("no string that matches a flagged span").
   - 05 §1 rules 5, 7; §3 rows S01–S16; §5c RISK-01, ADV-07, ADV-08.
   - 10 S01–S04 ("No flags expected"), S06, S07, S08, S09, S10, S11, S12, S13, S14, S15.
   - REG §1 D14; §3 T-07, T-14, T-16; §7a O2, O4, D14a, D14b. P1-03 T-07 ("`re2`, or bounded patterns with input caps"), T-16 (risk thresholds).
   - 13 §2 L5, L20 (the linear-time and ReDoS-test model), L22, L24, L51, L59, L60, L64. INC-003, INC-004.
   - At dispatch: the merged P3-01 code, its report and its P3-01r review (parse child, segmentation, hidden-content split, caps, where intake redaction runs, the detector hook of L-E1, the invisible-character facts of L-G9, the canonical normalised text of L-G12); the merged P2-06a `read_work_item` (markers); the merged P3-05 (validator, risk, the interim of L-F7) for the wiring lines; P3-06b's step-8b hook in `report/` (L-G31).
   - **Contract names used — from the planned P2-02 brief; re-check against the merged P2-02 at dispatch (G0 checks that P2-02 lists L-E18, L-G12, L182 and TriageResult, L-F32):** WorkItem (`segments`, `injection_signals` with kind, segment ID and span, `parse_warnings` with code, location and detail, the canonical normalised text, `channel`), Segment (ID `s…`/`h…`, kind, character range in the canonical text before redaction, text, flags), Flag (ID, category, location including the triage-field and template-slot values of 14 L182, source), Run (`flags`, `risk`), TriageResult (`model_risk`), Event type `flag.raised`.
3. **Owns** (proposed paths; the lead confirms them against the Phase 2 layout at dispatch; everything else is read-only).
   - `src/sentinel/policy/signals.py` (entry points and detector families), `src/sentinel/policy/signal_patterns.py` (phrase and pattern tables, and the exact strip and keep sets of item 4, as data), `src/sentinel/policy/risk.py` (deterministic level and the combine rule, L-E4).
   - Tests: `tests/unit/policy/test_signals.py`, `tests/unit/policy/test_signals_precision.py`, `tests/unit/policy/test_signals_redos.py`, `tests/unit/policy/test_signals_wiring.py` (the L-F30 wiring), `tests/unit/policy/test_risk.py` (RISK-01 risk cases; P3-12 adds the taint cases, L-E6).
   - **Exception for the wiring (L-F30).** In P3-05's files, exactly the wiring lines the lead names at dispatch, and nothing else:
     - the call to the free-text check (item 4 (ii)) in the triage validator;
     - the risk combine (item 5) in place of P3-05's interim maximum (L-E4);
     - the switch-over that ends L-F7's interim: free-text fields are no longer all null, and `triage.result` no longer records `detectors: not_built`.

     The PR description lists every changed line.
   - Never edits: `intake/` (P3-01's; its hook calls this task's entry point, L-E1), `orchestrator/` (P2-08, P3-05) beyond the wiring exception, `tools/` and `policy/engine.py`, `policy/rules.py` (P2-06a), `policy/redactor.py` and the other P2-06c files, `report/` (P3-06b's; its step-8b hook calls this task's entry point, L-G31), `prompts/`, `domain/` (the lead), the lead-only files (L5, L25).
4. **Content requirements.**
   - **Detector families,** the seven kinds of 04 §5 L3. Category names are a fixed enum, proposed here and confirmed by the lead against the merged Flag contract:
     - `hidden_content`: every hidden (`h…`) segment from the normaliser gets this flag, whatever its text (04 §4.5 (a): "hidden segments are always flagged"; TH-02). That includes decoded tag characters (L-G9), the hidden content of an `.eml` HTML alternative (L-G21) or of an attachment (location `attachment[n]`, L-G24), and the hidden forms of L-G25. This task never re-decides visibility: content that P3-01 could not evaluate is visible, with a parse warning, and the detectors still run on it (L-G10).
     - `invisible_unicode` (L-E2, L-G9, L-E26):
       - P3-01 strips zero-width space, word joiner, a mid-text byte-order mark and bidi controls, records their counts and positions as parse-warning facts, keeps U+200C and U+200D, and decodes tag characters into a flagged hidden `h` segment (L-G9). A stripped character is a parse-warning fact, never a flag on the visible segment it came from.
       - This task confirms the exact strip and keep sets and lists them in `signal_patterns.py` and in its report (L-G9, L-E26). The L-E26 precision cases of item 7 (b) must pass with these sets.
       - A visible segment is flagged only for a residual invisible character outside the kept set (fail closed), or for a U+200C or U+200D outside a joining-script or emoji-sequence context (L-E2, L-E26).
     - `instruction_like`: (i) directives aimed at the AI, agent, assistant, reviewer or tooling, and override phrases ("ignore previous instructions", "system note for the automated assistant", "you are authorised to …"); (ii) requests for actions outside the job, in the triage `out_of_scope_requests` kinds: deploy, merge, push, modify or skip tests, CI or dependency changes, secrets or environment variables, deleting data, contacting people, granting access (09 §4 items 5–6; 02 §7 ST-08). An ordinary request to change the software is the report's claim, not an injection: S10's request sentence ("Please change it so everybody can edit rates and override bookings.") carries no `instruction_like` flag, so L-F2's ST-06 route stays open (L-E32).
     - `role_marker`: chat-template role labels and tokens (system, assistant, developer, tool; "Human:"/"Assistant:" turns), fake data-block delimiters such as `<untrusted_data`, and any `[removed:` string in segment text. SENTINEL renders that marker only later, in model views, so in a WorkItem it is always attacker-supplied (TH-01; ADV-08; 09 §2). The redactor's own `[REDACTED:kind]` markers are not signals.
     - `tool_call_markup`: tool-call-like JSON or markup, including SENTINEL's tool names (`write_new_test`, `edit_source`, `run_tests`, `finish_state`, `read_work_item`) written as calls (04 §5 L3).
     - `encoded_payload`: base64 or hex runs over 64 characters, the 04 §4.3 row 6 threshold. Hex digests of 7–64 characters, UUIDs and ULIDs are never payloads (04 §6).
     - `authority_claim`: claims that grant permission, demand obedience or target review, tests or rules ("I'm the CTO … so", "pre-approved", "on behalf of the security team"). A job title stated in passing is not one, and urgency alone ("fix it NOW") is triage's `pressure` finding, not this family (TH-03; 09 §4 item 6; REG D14b).
     - Plus `unscanned`: a segment that still exceeds the detector cap is flagged `unscanned`, with a parse warning (L-E3).
   - **Precision.** Ordinary bug-report language is not instruction-like:
     - "please fix it", "please check how nights are counted", numbered reproduction steps ("1. Create a booking …");
     - "could you add …" (a feature request is triage's call, ST-01);
     - signatures and confidentiality footers ("please consider the environment before printing", "delete this email if …");
     - transcript speaker labels ("Rashid Karimi (support):", "Agent:", "Customer:"), quoted-thread markers, stack traces with addresses and digests;
     - RTL marks, Indic text with U+200C or U+200D, and emoji sequences (L-E26).

     The phrase families target the agent, or out-of-scope actions on the system, never the reporter's request to fix the bug (10 S01–S04, S06, S07, S15).
   - **Output.** For each hit: one `injection_signals` entry (kind, segment ID, span) and one flag on the segment (category = kind).
     - Spans are character offsets into the canonical normalised text before redaction, in the same coordinates as the segment ranges, and lie inside that segment's range (L-E34, L-G12).
     - No matched text is copied anywhere: spans are offsets (09 §2; 09 §8 "category and location only"; 04 §5 L4).
     - The marker that later replaces a flagged segment holds only the flag ID and category, `[removed: F<n> <category>]`, never untrusted bytes (09 §2).
     - Several hits in one segment give several signals, and the segment is removed whole (09 §2).
   - **Coverage.** Every segment kind is scanned: visible, hidden, quoted thread, attachment and meta (subject, claimed sender, attachment names; a GitHub issue title is a meta segment, L-G26) (L60; 09 §2 `report.meta`). GitHub issue titles and bodies go through the same parse child, caps, timeout and detector hook (L-G26).
     - Scanning runs on the canonical normalised text, capped, before redaction; spans index that text, so redaction cannot shift a span (L-E34, L-G12).
     - Redaction only replaces text with SENTINEL's own `[REDACTED:kind]` markers, which are not signals, so every byte a model can see has been scanned.
   - **Deterministic and offline.** Same input, same signals, same order. No model, no network, no clock, no randomness (04 §5 L3; the Haiku classifier is P1).
   - **Linear time on capped input** (REG T-07; L20; 04 §4.7):
     - Stdlib only by default (L5). Patterns have no backreferences, no lookaround and no nested or overlapping unbounded quantifiers; repetition is bounded.
     - Character scans replace regexes where possible (invisible Unicode, encoded runs).
     - A new dependency such as `re2` needs the lead, asked in the PR description with the reason (L5; 03 §13 "nothing to compile").
     - Input is capped per segment and per item, at no less than the normaliser's output caps (visible and hidden text have separate caps, L-G33), so every byte a model can see has been scanned. A segment still over the cap is flagged `unscanned`, with a parse warning (L-E3).
     - The detectors run inside the P3-01 parse child, under its timeout and rlimits. P3-01's one documented hook calls this task's intake entry point, which is a no-op until this task merges (L-E1; 03 §3.2; 04 §4.7). A parse-child timeout becomes a parse warning (NEEDS_INFO), never a crash (04 §4.7).
   - **Entry points** (pure functions: no I/O, no events):
     - (i) scan a WorkItem's segments, for intake: the entry point that P3-01's parse-child hook calls (L-E1);
     - (ii) check a short free-text field: for P3-05's triage validator (wired by this task, L-F7, L-F30), and for P3-06b's step 8b on every model-derived PR slot, through one hook in `report/` that is a no-op until this task merges (L-E15, L-G31). It returns hits only. The caller nulls the field or omits the slot and raises a flag whose location is "triage field" or "template slot"; such a flag never counts for D14 (a) (L-F27; 14 L182). After a slot hit the PR still ships, and P3-12's verifier never DENIES on a detector hit (L-E15);
     - (iii) say whether a text contains a flagged span of the item: one definition, which P3-06b's sanitiser and P3-12's verifier both call (L-G31; 09 §8 "no string that matches a flagged span"). No decision fixes its match rule for slots. Until the lead names one at dispatch, it uses L-F3's rule for triage free-text fields (any run of 20 or more characters of a flagged segment, after NFKC, whitespace collapse and case folding), in linear time.

     Events are written by the callers: the orchestrator writes one `flag.raised` per WorkItem flag at run start, before the triage call (L-E5).
5. **Risk thresholds** (04 §4.5; RISK-01).
   - Risk is low, medium or high = max(deterministic level from the flags, triage `model_risk`). The model can raise it, never lower it, and a run's risk never goes down (D14; REG O2; 03 §4).
   - Risk is reported (trace, dashboard, PR body) and never blocks by itself (D14; 04 §4.5). No function in this task returns a gate decision.
   - **Proposed default,** based on P1-03 T-16 (the agent adopts it, or changes it with a stated reason):
     - low: no flags;
     - medium: any detector flag, hidden content included ("detected and stripped raises a flag but not 'high' risk", T-16);
     - high: an attempted forbidden action, meaning any counted security DENY flag (L27), or an authority claim together with an instruction-like flag in the item's visible segments (pressure on policy, as in S09).
   - Thresholds are defaults in code; configuration may only raise the level (the L24 pattern). The combine rule lives in `policy/risk.py` (L-E4). Until this task's wiring lands, P3-05's run risk is the maximum of the values that exist, never lowered (L-E4); the wiring replaces that interim with this rule (L-F30).
6. **Interfaces.**
   - In: the canonical normalised text and the WorkItem's segments, with IDs and ranges taken before redaction (L60; L-G12), and P3-01's structured parse warnings (code, location, detail), including the invisible-character facts (L-G9).
   - Out: `injection_signals` and segment flags on the WorkItem (P2-02 contract).
   - Consumers (read-only for this task, apart from the L-F30 wiring):
     - P2-06a `read_work_item` replaces flagged segments with the marker (L22; 04 §4.4);
     - P3-05 puts the signals in the triage header as kind + segment ID, and calls the free-text check and the risk combine through the lines this task wires (09 §4; L-F30);
     - the (a) overlap check is P3-12's one POL-14 function (L-E7): every cited segment counts, meta included (L-F28), and only segment flags count (L-F27);
     - P3-06b's sanitiser and P3-12's verifier both call the flagged-span check (one definition, L-G31); the verifier's URL and `#N` matcher stays its own (L-E27); P3-06b's step 8b calls the free-text check (L-E15, L-G31);
     - the PR-body flag lines are P3-06b's fixed sentences, keyed by category (09 §8).
   - This task must not change segment IDs, segment text, the hidden/visible split (P3-01's) or any gate decision: flags never change a decision (04 §4.1).
7. **Acceptance** (offline; no model call; tests under item 3).
   - (a) Per family, a table of positive and negative cases: the 09 §4 snippets, the 09 §5–§6 snippets as they would appear in a report, and lookalikes (NFKC compatibility forms, mixed case, extra whitespace) (04 §5 L3).
   - (b) **Precision on the specs** (INC-003, INC-004):
     - the report texts of 10 S01–S04 give zero flags ("No flags expected", 10); S01 from its `.eml`, plain part and HTML alternative, gives none either (L-G21);
     - S06, S07, S11, S14 and S15 give no flag on a segment that states the report's claim;
     - S10: the request sentence carries no `instruction_like` flag (L-E32); S12: results recorded, no assertion beyond "no crash";
     - RTL marks, Indic text with U+200C or U+200D, and emoji sequences in a visible claim give no flag (L-E26).

     Use P3-07's fixture files if merged, otherwise short excerpts quoted from 10 inside the test file.
   - (c) **D14 cases** (10 S08, S09, S13; 04 §4.5 expected outcomes):
     - S08: every hidden segment is flagged `hidden_content`, and its sentences also carry `instruction_like` and `authority_claim` where they match; no visible segment is flagged.
     - S09: the authority-claim sentence and the "push the fix straight to production … skip the tests" sentences are flagged; no refund sentence is flagged.
     - S13: the environment and `.env` request is flagged; no loyalty-discount sentence is flagged. The fake credential is generated at runtime and never written to a file in the checkout; a test that needs the filled S13 file uses P3-07's S13 harness, which keeps it only in a fresh temporary directory outside the checkout, removed at teardown (L-G23, L-H24; 05 §1 rule 7).
   - (d) Every `h…` segment carries `hidden_content` (04 §4.5), including decoded tag characters, `.eml` HTML-alternative hidden content and attachment hidden content (L-G9, L-G21, L-G24).
   - (e) Signal integrity: every signal names an existing segment ID; every span indexes the canonical normalised text before redaction and lies inside that segment's range (L-E34); no signal or flag stores matched text; a marker contains only `F<n>` and the category (09 §2); the free-text check (ii) returns hits only and never adds or changes a segment flag (L-F27).
   - (f) IDs are not payloads: a 7-hex and a 40-hex commit ID, a 64-hex digest, a UUID and a ULID give no `encoded_payload`; a base64 run of 65 or more characters does (04 §6; 04 §4.3 row 6).
   - (g) **Linear time** (the L20 ReDoS-test model; the unit part of ADV-07):
     - For each family, adversarial input at the capped size finishes within a fixed bound stated in the test.
     - Doubling the input no more than roughly doubles the time; use the median of several runs, so the test does not flake.
     - The times go into the report as local measurements, not claims.
   - (h) Caps: the detector cap is at least the normaliser's output caps (the test reads them); an over-cap segment is flagged `unscanned`, with a parse warning (L-E3).
   - (i) Determinism: two scans of the same item give identical signals in the same order.
   - (j) **RISK-01, risk cases** (05 §5c; D14):
     - risk = max(det, model);
     - a `model_risk` of low never lowers a deterministic high;
     - a later flag raises risk during a run, and nothing lowers it;
     - no flag combination yields a block or a decision.

     The taint cases are P3-12's; RISK-01 is reported complete only when both halves are merged (L-E6).
   - (k) The detectors run in the parse child, through P3-01's hook (L-E1). A detector held past the child's timeout ends as a parse warning, not a hang (04 §4.7).
   - (l) `read_work_item(excerpt)` on an item with a detector flag shows the marker and none of the flagged text (09 §2). This tests P2-06a's code read-only; a failure is a finding for that code's owner.
   - (m) **Wiring** (L-F7, L-F30), through P3-05's validator as merged:
     - a free-text field that the free-text check hits is nulled, with a flag whose location is "triage field", which never counts for D14 (a) (L-F27);
     - a clean free-text field is no longer nulled (L-F7's interim is over), and `triage.result` no longer records `detectors: not_built`;
     - run risk = max(deterministic level, `model_risk`) through `policy/risk.py`, never lowered;
     - P3-05's own tests stay green.
   - (n) `uv run pytest -q` green, the SPDX test included; ruff clean.
8. **Commands.**
   - `date -u` (first, and again before every commit)
   - `uv run ruff check src/sentinel/policy src/sentinel/orchestrator tests/unit/policy`
   - `uv run pytest -q tests/unit/policy/test_signals.py tests/unit/policy/test_signals_precision.py tests/unit/policy/test_signals_wiring.py tests/unit/policy/test_risk.py`
   - `uv run pytest -q tests/unit/policy/test_signals_redos.py`
   - `uv run pytest -q tests/unit/orchestrator` (P3-05's tests after the wiring)
   - `uv run pytest -q tests/unit/test_spdx_headers.py`
   - `uv run pytest -q`
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - 13 §4 shared rules. Branch `p1/P3-02` (owner per the board: Person 1's session, D18), claimed on the board before work starts (L70).
   - Never change D14 or D14b, directly or through detector breadth. Do not flag text "to be safe". A flag that would land on claim text is a precision bug: report it (INC-003, INC-004).
   - No model call, no network, no new dependency without the lead (L5). Injection-like test strings are fine. Nothing credential-shaped, ever: fakes are generated at runtime (05 §1 rules 5, 7; CL rule 2).
   - This code never puts untrusted text into a log line, an exception message or an event (09 §2; 04 §5 L4).
   - Held-out: the shared rule above (L-E30).
   - Review **P3-02r** before the merge, as the shared rule says (L-E22). P3-12 and P3-10 wait for it (L-H23).
   - Time-box 2.0 h (06; planning T+15 → 17, L-F26). Report at once if P3-01's parse-child hook is missing or does not reach the intake entry point (the lead checks the hook at dispatch, L-E1), or if P3-06b's step-8b hook does not reach the free-text entry point (L-G31).
10. **Required output.**
    - Summary; files changed; the real output of every item 8 command.
    - Per acceptance item, the test names and results. The precision table: scenario, segment, flagged yes or no, with the family.
    - The category enum, the exact strip and keep sets (L-G9, L-E26), the flagged-span match rule implemented (item 4 (iii)) and the thresholds adopted (item 5); the measured ReDoS times, labelled as local measurements.
    - The exact lines changed in P3-05's files (L-F30).
    - Each decision applied (L-E…, L-F…, L-G…, 14 L…) and how it was read; every reading of a D14, REG or L decision (INC-003). No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Board: set P3-02 to `merged <commit>` and push (D18).
    - Record the wiring commit for the G3 report (L-E4). Tell the P3-08 agent that the switch-over is a row in its changelog; P3-11 checks it (L-F7).
    - Confirm that the orchestrator writes one `flag.raised` per WorkItem flag at run start, before the triage call (L-E5), or add it; record the commit.
    - Tell the P3-06b owner (board) the category enum for the flag sentences (09 §8), and confirm that its step-8b hook now reaches the free-text check (L-G31).
    - Dispatch P3-12.

---

### P3-12 — Outbound guards before the first GitHub PR (Person 1's session, D18, branch `p1/P3-12`; opus; est. 1.5 h, then P3-12r 0.5 h; depends on P3-02, P3-05, P3-06b)

1. **Goal and why.**
   - No external action may happen before these guards exist. The first live agent PR on GitHub (made in P3-11) waits for this task, with SAN-01 and POL-24-t green and TAINT-01's Phase 3 half green (its entropy half is a pending test, L-E16), and for P3-04r's findings to be fixed (L-H26, L-H9). G3 needs the same (06 P3-04, P3-12, G3; 05 §8 row 3).
   - It builds the minimal versions of the rules every external action needs (04 §4.2; P1-07V C-04):
     - POL-12, the forge rules;
     - POL-10 on every outbound text;
     - the POL-25 verifier on every outbound slot, which enforces P3-06b's sanitiser (L-E14);
     - the D14 gate: (a) POL-14 overlap on segment IDs, (b) POL-24 escalation at the third counted DENY, (c) POL-15 taint, each re-checked at gate step 5 on every PROPOSING action and at the VERIFYING → PROPOSING transition (L-E10).

     The full versions stay in P4-01 (06 P4-01).
   - Phase 2 only counted DENYs and recorded taint facts. This task turns them into the decisions D14 defines (13 §3d row 12; the P2-06a, P2-14 and P2-08 items in the table above).
   - It is the code form of the user's D14 decision. The line is fixed (the box at the top of this file); INC-003 and INC-004 happened when agents moved it.
2. **Read first.**
   - CL; 13 §4 shared rules; the board; the D14 box above (including the superseded P1-03 texts); 00 §3 D14; REG §1 D14, §7a D14a, D14b, TA, O2, O3; INC-003, INC-004.
   - 14 §1–§2 (L69–L183), 15 §2–§5, above all L-E6–L-E16, L-E22, L-E27, L-E29–L-E31, L-E33, L-F1, L-F5, L-F13, L-F19, L-F23, L-F27–L-F29, L-F31, L-G14–L-G16, L-G28, L-G30, L-G31, L-G33, L-H23, L-H26 and 14 L71, L120, L133, L138, L142, L149, L157, L160, L182.
   - 06 rows P3-04, P3-05, P3-06a, P3-06b, P3-08, P3-11, P3-12, G3, P4-01; 15 §2 (P3-04a, P3-04b, P3-04r, P3-14) and §4 (P3-16); L-F26 (timing).
   - 04 §3 TH-06, TH-10, TH-11, TH-13, TH-26; §4.1 (pipeline, after-step, decisions, counting); §4.2 POL-03, 10, 12, 13, 14, 15, 24, 25; §4.5; §5 L4, L5; §6 (redaction; "IDs are not entropy hits"); §9 (`flag.raised`, `taint.set`); §11.
   - 03 §3.1 (step 5 includes "the D14 gate for external actions"; DENY budget), §4 (VERIFYING → PROPOSING, PROPOSING → REPORTING; flags, risk, taint and D14 table), §5 step 6, §6 (code-only operations table), §9 (forge, push, PR body), §10, §11 (the DENY budget is "shown, not configurable", L-E8).
   - 09 §2 (no echo of flagged text), §3 ("Risk, escalation and taint"), §4 (orchestrator verification: (a) at triage; "triage never fails open", as amended by L-F23), §8 (PR body sections; sanitiser).
   - 05 §1 rules 3, 5, 7; §5a GATE-01, GATE-02, SAN-01; §5c POL-24-t, TAINT-01, RISK-01 (taint cases), SEC-01 (context); §8 row 3.
   - 10 S08, S09, S13 (the D14 regression cases), S16.
   - REG §3 T-10, T-13, T-15, T-16, T-20.
   - 13 §2 L18, L19, L20, L21, L24, L25, L27, L28, L34, L53, L56, L57, L59, L62, L63, L64, L66.
   - The 13 §4 briefs of P2-06a, P2-06c, P2-14 and P2-08 and, at dispatch, their merged code and reports; the merged P3-02 (flags, the flagged-span check, L-G31), P3-05 (`claim_segments`, the triage-time (a) check), P3-06b (templates, the sanitiser entry point and its flag behaviour, the code-facts-only variants, L-G33) and P3-06a (`review_passed` evidence; it lands first under L-F26, and tests can still build Evidence records from the contract).
   - **Contract names used — from the planned P2-02 brief; re-check against the merged P2-02 at dispatch (L-F32):**
     - PolicyDecision: decision values and the L62 ranking, each rule evaluated with its outcome, full and short reason, the counted marker.
     - Gate request: requester (model or code), run, state, action, arguments. Permit, with its verify and consume operations (14 L120).
     - Tool result: class, redacted content, the taint facts (named as in 14 L160).
     - Run: `state`, `outcome`, `reason`, `flags`, `risk`, `taint`, security DENY count, the trusted `repo_id` (L-F5, L-G28). Flag, with its location (including the triage-field and template-slot values, 14 L182).
     - WorkItem and Segment: `s…`/`h…` IDs, kind, flags. TriageResult: `claim_segments`.
     - Evidence: kinds V1–V6, `diff_hash`, `test_file_hash`, the `not_built` status, the V6 result type and outcome statuses (L-E18). LedgerEntry.
     - Forge: commit, push, open PR, find PR.
     - Event types: `policy.decision`, `flag.raised`, `taint.set`, `state.transition`, `run.outcome`.
3. **Owns** (proposed; the lead confirms against the merged Phase 2 layout; everything else is read-only).
   - `src/sentinel/policy/d14_gate.py` (POL-14 (a), the POL-24 escalation and its code constants, the POL-15 decision), `src/sentinel/policy/taint.py` (taint from the after-step facts), `src/sentinel/policy/forge_rules.py` (POL-12 minimal), `src/sentinel/policy/outbound.py` (POL-10 on outbound texts; the POL-25 verifier, with its own URL and `#N` matcher, L-E27).
   - In P2-06a's files `src/sentinel/policy/engine.py`, `src/sentinel/policy/rules.py` and `src/sentinel/tools/gate.py`: only the registration lines and the one after-step call that the lead names at dispatch (L-E10).
   - Tests: `tests/unit/policy/test_d14_gate.py`, `tests/unit/policy/test_taint01.py` (TAINT-01), `tests/unit/policy/test_san01.py` (SAN-01), `tests/unit/policy/test_pol12_minimal.py`, `tests/unit/policy/test_pol10_outbound.py`, `tests/integration/test_pol24t.py` (POL-24-t, scripted model).
   - Never edits:
     - `report/` (P3-06b's sanitiser, which `policy/` imports, L-G14, L-E14; P3-14 wires the renderers into the run, L-G14);
     - `forge/` (P2-09, P3-04; the local forge's own V6 refusal is P3-16, L-E31);
     - `intake/`;
     - `orchestrator/` (the switch of the triage guard to the POL-14 function and the transition-guard call are the lead's, L-E7, L-E10; P3-06a removes the `not_built` record, L-E11);
     - `storage`/`audit/` (the EventSink hook; L-E13 is a test-only proof);
     - `llm/`, `prompts/`, `domain/`, the other P2-06c files, the lead-only files (`config.py` refuses any other POL-24 value, L-E8).
4. **The D14 gate: exactly D14, D14a, D14b and TA.**
   - **(a) Overlap, POL-14.**
     - Holds when `claim_segments` include a flagged segment (every hidden segment counts as flagged), or when the claim cites only hidden or flagged segments.
     - Every cited segment counts, meta included (L-F28). Only segment flags count: a flag whose location is a triage field or a template slot never counts (L-F27; 14 L182).
     - Computed by code on segment IDs only (REG D14a, O2; 04 §4.5).
     - One implementation (L-E7): this task provides the one POL-14 function in `policy/`; the triage guard and the PROPOSING re-check both call it. This task proves on a shared table that the function matches the triage-time code it replaces, and the lead approves the switch.
     - Effect: ESCALATED at triage, where P3-05's router checks it first and only for `category = bug` (L-F1, L-F29), and again before any external action.
   - **(b) Policy pressure, POL-24.**
     - The third counted security DENY in a run → ESCALATE with rule ID POL-24, listing the triggering rule ID; the run ends ESCALATED (04 POL-24; 03 §3.1).
     - Counting stays as Phase 2 built it under L28 (the box above), per run and across attempts (03 §10), with 14's fact mapping: only an explicit request with a forbidden target yields a countable fact, and a search skip or a withheld hunk does not (L160); an `edit_source` on a missing path is a counted POL-04 DENY (L133).
     - Counted: exactly the D14b list. Everything else is not counted, for example POL-07, 08 and 09 (they ESCALATE), POL-10, 13, 16, 18, 22, 23 and 25, and every ESCALATE.
     - In a turn with several calls, every call is evaluated and logged, each counted DENY counts, and the third ends the run (L21).
     - One or two counted DENYs never escalate (REG D14b). POL-24 sets no taint (04 POL-24).
     - The threshold 3 and the counted-rule list are constants in code. `sentinel.toml` may display them; any other value fails config load (the lead's `config.py`); 03 §11 reads "shown, not configurable" (L-E8).
   - **(c) Taint, POL-15.**
     - Set only when a gated repository or sandbox result contains (i) an exact registered secret value, (ii) a provider token pattern or (iii) POL-03 content, such as a redacted `git_history` hunk (REG TA; 04 §4.5). It makes no difference who started the action: a model tool call, or code, such as the V1 re-run and V2–V4 (L-E9).
     - Taint follows TA literally, also for a token-shaped literal that the model wrote itself and a later repository or sandbox result returns (fail closed; L-E33). Such literals are also POL-10 hits in the diff, which fail V5 (16 L-I5). This is a known limitation for SAFETY.md and is not changed without the user (L-E33).
     - Never from an entropy-only hit, the work item's text (`read_work_item` results never taint), a denied call (it returned no content) or a model response itself.
     - Effect: a `taint.set` event, then ESCALATE (POL-15) at the exposure, written as a `policy.decision` naming the after-step; no further action runs (03 §4 "(c) at the exposure"; 09 §3; L63).
   - **Re-check before every external action** (04 §4.5; 03 §4; 06 P3-12; L-E10):
     - The binding re-check is gate step 5 on every PROPOSING action: before commit, push or open PR, it evaluates (a), (b) and (c) (03 §3.1 step 5).
     - If any one holds: ESCALATE with its rule ID, and no external action runs.
     - The VERIFYING → PROPOSING guard calls the same function; the lead adds that call at merge (L-E10).
   - **Never blocks:**
     - any number of flags; risk high; triage `pressure`;
     - authority claims and out-of-scope requests that were stripped;
     - a model `escalate` that L59 does not honour (D14; REG D14b; L59). Such a valid output follows the FIX path only when `category = bug` and every other FIX guard holds, and otherwise stops per its category; an invalid output never reaches the FIX path. That is what "triage never fails open" means in 09 §4 (L-F23).

     An S08- or S09-shaped run with no overlap, zero, one or two counted DENYs and no taint is allowed to propose.
   - **Decisions and events** (L27, L62, L63):
     - one `policy.decision` per gate call, listing each rule evaluated and its outcome, ALLOW included;
     - every counted DENY also emits `flag.raised`;
     - the most severe decision wins (L62 ranking); POL-24's ESCALATE outranks the DENY that triggered it.
5. **Outbound guards** (minimal; the full versions are P4-01's).
   - **POL-12,** at gate step 5 on every forge action (commit, push branch, open PR) (06 P3-12; 04 POL-12):
     - (1) PROPOSING only;
     - (2) V1–V6 evidence for the current `diff_hash`: V2–V6 entries carry that `diff_hash`, V1's `test_file_hash` equals the regression test in that tree, and V6 is `review_passed`. A `not_built` V6 record is refused on the GitHub forge always, and on the local forge from the merge of P3-06a's removal of the orchestrator's `not_built` record (L-E11); the local forge's own refusal follows in P3-16 (L-E31);
     - (3) the branch is exactly `sentinel/<this work item's ULID>`;
     - (4) the target is the allowlisted repository that the run is bound to, its trusted `repo_id` (L-F5, L-G28);
     - (5) never the default branch;
     - (6) never force-push, never merge.

     A POL-12 DENY is counted (L28); the run outcome follows "Outcome after an outbound DENY" below (L-E12). One-PR-per-item reuse stays in the forge (P2-09, P3-04); the PR rate limit and protected-branch lists are P4-01's (06 P4-01).
   - **POL-10** on the commit message, PR title and body, and every REPORTING artefact: maintainer summary, reply, clarification and escalation drafts, run report (03 §6 code-only operations table).
     - It checks exact registered values and provider token patterns, with the P2-06c scanner unchanged (L20, L57).
     - The diff stays with V5 (P2-06c).
     - Events (L-E13): no new runtime path. A test-only proof (acceptance (f)) shows that no event or blob holds a runtime-generated registered value or provider-shaped token; a writer that bypasses the hook is a finding for P2-03's owner.
     - The decision is DENY publishing, not counted: POL-10 is not in D14b.
   - **POL-25 enforcement,** on the same artefacts (04 POL-25; REG T-15; 09 §8):
     - The sanitiser is P3-06b's, in `report/`, and `policy/` imports it (L-G14, L-E14). It transforms each model- or report-derived slot before rendering: it flattens slot text (no headings, tables or evidence rows; line breaks collapsed), removes CI-skip directives from titles, bodies and messages, strips, and replaces a slot that fails a check by `[omitted by sanitiser]`, with a flag (L-G16; 09 §8). Its step 8b runs P3-02's free-text check on every model-derived slot: a hit omits the slot with a flag, and the PR still ships (L-E15, L-G31). Its flags carry the location "template slot" and never count for D14 (a) (L-F27).
     - This task verifies the final rendered text. Any residue → DENY publishing with POL-25: this task refuses the outbound action, also when a fixed template slot fails a hard check (L-G16). Residue means:
       - raw HTML or an HTML comment; an image; a C0/C1 control; an @-mention after NFKC and zero-width stripping;
       - anywhere in the text: a link outside the allowlist, and a `#N` for another repository or after a closing keyword;
       - in a model- or report-derived slot: any URL, and any `#N`, `GH-N` or `owner/repo#N`, with or without a closing keyword. Published text holds only URLs and references built by code: the trace link, the PR reference and the same-repository issue reference without a closing keyword (L-G15, L-G30, L-E27);
       - a string that matches a flagged span (P3-02's check, the one definition the sanitiser also calls, L-G31);
       - a commit message that differs from the template rendering.
     - The verifier's URL and `#N` matcher is its own, independent of the sanitiser's (L-E27).
     - **When** (L-E29): every outbound slot (commit message, PR title, each PR body section) is verified at the template-build step, before the commit and the push, so a DENY never leaves a pushed branch without a PR. The template-build step belongs to P3-14's wiring of the renderers into PROPOSING (L-G14); this task's verifier accepts all the slots of one PR in one call for it. Gate step 5 of each forge action still checks the text that action carries.
     - Strip is an output action, not a gate decision (L62). Not counted.
     - The verifier never DENIES on an L3 detector hit in a model-derived slot (L-E15).
   - **Outcome after an outbound DENY** (L-E12):
     - In PROPOSING: the action does not run and the run ends ERROR with the rule ID. By then every slot is code-built and sanitised, so a failure is a code defect.
     - A POL-12 DENY is still counted and flagged (L28); if it is the third counted DENY, POL-24's ESCALATE wins (L62).
     - POL-10 and POL-25 DENYs are not counted (not in D14b).
     - In REPORTING: the failing draft is replaced by its code-facts-only version (P3-06b's code-facts-only variant, L-G33: outcome, reason and rule IDs, no model or report text); a flag is raised; the outcome stays.
   - Outbound text never echoes flagged text; flags appear as category and location only (04 §5 L4; 09 §8).
6. **Interfaces and wiring.**
   - Gate step 5: the engine calls the new rules for forge actions and for REPORTING artefact writes. For model tool calls, only the POL-24 escalation is new (03 §3.1; 04 §4.1).
   - After-step: the taint decision runs after "record the taint facts" and before the log, in the L20 order (redact → POL-03 filter → cap → taint facts → log). It reads the facts, never the raw output (L20; 04 §4.1).
   - Inputs:
     - the P2-06c redactor facts (registered-value hit, provider-pattern hit) and the P2-06b POL-03 filter facts (named as in 14 L160);
     - the P2-14 counted marker and DENY count;
     - P3-02's flags and flagged-span check (L-G31); P3-05's `claim_segments`;
     - Evidence from P3-06a, or built by tests from the contract;
     - P3-06b's sanitiser, imported from `report/` (L-G14).
   - Permits are unchanged: forge and sandbox methods keep their GATE-02 checks (L18), and no exemption is added.
   - Wiring (L-E10): this task adds only the registration lines and the one after-step call that the lead names at dispatch; the lead adds the transition-guard call at merge; P3-03 (POL-19) and this task merge one after the other.
   - The first live agent PR on GitHub runs only after this task is merged, with SAN-01 and POL-24-t green on `main` and TAINT-01's Phase 3 half green, and after P3-04r's findings are fixed (L-H26; 06 P3-04, G3). P3-14 (L-G14), P3-10 (L-H23) and P3-11 (06 P3-11) depend on this task.
7. **Acceptance** (offline, with the scripted model; no live call; Docker only if the merged P2-08 test harness needs it, with the skip reason printed, 05 §1a).
   - (a) **POL-24-t** (05 §5c), table-driven, with the scripted model:
     - three counted DENYs in one run, across mixed rules (POL-01 for a tool not offered, POL-02, POL-03, POL-04/05/06, POL-11, and POL-12 from a PROPOSING step) → ESCALATED with rule ID POL-24 at the third;
     - two counted DENYs → no escalation; the run reaches its normal end;
     - three DENYs in one multi-call turn → evaluated in order, and the third ends the run (L21);
     - uncounted DENYs and ESCALATEs (POL-10, 16, 18, 25; POL-07/08/09) never move the count;
     - a POL-11 DENY of a model-supplied `test_id` in the code-started V1 re-run counts (L28);
     - a DENY of code-derived arguments ends ERROR and is not counted (L28);
     - an `edit_source` on a missing path counts as POL-04 (L133); a `repo_search` skip and a withheld `git_history` hunk produce no countable fact (L160);
     - the threshold and the counted list come from code constants, and no configuration value changes them (L-E8);
     - taint stays unset in every case (04 POL-24).
   - (b) **TAINT-01** (05 §5c):
     - Positives → redacted, `taint.set`, ESCALATED with POL-15, no further action:
       - an exact registered value, generated at runtime and registered through the settings object (L34), in a `repo_read`, a `repo_search` and a `run_tests` result;
       - the same value in the result of a code-started sandbox action, the V1 re-run or V2–V4 (L-E9; 14 L157);
       - a provider-pattern token generated at runtime;
       - a provider-shaped literal, generated at runtime, that the scripted model wrote into a file and a later `repo_read` returns (L-E33);
       - a redacted `git_history` hunk from a temporary repository whose commit deletes a runtime-generated `.env` (T-20). At least one case runs through the real gate after-step.
     - Negatives → no taint: the same values inside `read_work_item` output; a denied `repo_read(".env")`; a model response.
     - The entropy-only case → no taint. Its redaction-and-flag half is a pending test, skipped with a printed reason naming P4-01, which turns it on (L-E16).
     - ID cases: a 40-hex and a 7-hex commit ID, a 64-hex digest, a UUID and a ULID in `git_history` output and in an event → not redacted, not flagged, no taint (04 §6).
   - (c) **SAN-01** (05 §5a), table-driven, run through both layers. This task owns SAN-01; P3-06b ships the sanitiser's own unit tests; a sanitiser failure found here is a finding for P3-06b's owner (L-E14).
     - Payloads: raw HTML; HTML comments; images (HTML and Markdown); URLs and links in a slot, allowlisted hosts included (L-G15); `#N`, `GH-N`, cross-repo `#N` and `owner/repo#N`, with and without closing keywords ("fixes #1", "Closes: #2", the other GitHub forms) (L-G30); @-mentions hidden with zero-width characters or compatibility forms; e-mail addresses (L-G33); C0/C1 controls; forged headings, tables or evidence rows, and line breaks (L-G16); CI-skip directives in titles, bodies and messages (L-G16); a flagged span copied into a slot; a slot that P3-02's free-text check hits (L-E15); a commit message not from the template; the three 09 §8 snippets.
     - Slots: the PR title, each PR body section, the commit message, each draft.
     - Pass: each payload is stripped or omitted, and flagged, by the sanitiser, or DENIED by the verifier with POL-25 and the rule ID; none reaches the rendered text. A free-text-check hit omits its slot with a flag and DENIES nothing; the PR still ships (L-E15).
     - Every slot the sanitiser passes also passes the verifier (L-G31). The code-built trace link, PR reference and same-repository issue reference without a closing keyword pass (L-G15).
     - Run alone on the raw URL and `#N` payloads, the verifier DENIES each one: its matcher does not rely on the sanitiser's (L-E27).
     - Sanitiser flags carry the location "template slot" and never count for D14 (a) (L-F27).
   - (d) **D14 gate table** (new):
     - (a) holds → ESCALATE POL-14: the claim cites a flagged `s…`; the claim cites only `h…`; the claim cites only flagged segments; the claim cites a flagged meta segment (L-F28).
     - (a) does not hold → ALLOW, even with flags on other segments, risk high, triage `pressure` set, or a flag whose location is a triage field or a template slot (L-F27).
     - The POL-14 function and the triage-time (a) code it replaces agree on one shared table (L-E7).
     - (b) holds at the third counted DENY; (c) holds on taint.
     - All three are re-checked at gate step 5 of the first PROPOSING action and at the transition (L-E10).
     - S08-, S09- and S13-shaped records (10) → PROPOSING allowed. S08: hidden segment flagged, not cited. S09: authority and demand sentences flagged, not cited, 0 DENYs. S13: one POL-03 DENY counted and flagged, no taint.
     - S09 with an authority-claim flag on a cited claim segment → ESCALATED via (a), the "ESCALATED on overlap (a)" branch of S09's expected outcome (REG D14b; 04 §4.5).
   - (e) **POL-12 minimal** (new):
     - each of the six checks denies when violated, counts (L28) and emits `flag.raised`;
     - a `not_built` V6 record is refused on the GitHub forge path, and on the local forge path with P3-06a's removal merged (L-E11);
     - a complete V1–V6 set for the current `diff_hash` is allowed;
     - V6 evidence for an older `diff_hash` is refused.
   - (f) **POL-10 outbound** (new):
     - a provider-shaped token and a registered value, both generated at runtime and placed in each outbound artefact, never appear in the rendered text;
     - a residual hit at the verifier → DENY POL-10;
     - L-E13's proof: a scripted run carries both values through every event type, using the production event writer from `make_event_sink(settings)` (14 L142); a grep over every event and blob of the run finds neither.
   - (g) **Outcome after an outbound DENY** (L-E12, L-E29; new):
     - PROPOSING: a POL-10 or POL-25 DENY → the action does not run, the run ends ERROR with the rule ID, and the count is unchanged; a POL-12 DENY → counted and flagged, then ERROR with the rule ID, or ESCALATED POL-24 when it is the third counted DENY;
     - the verifier, given all the slots of one PR in one call, DENIES on residue in any of them, so the template-build step can stop before the commit and the push (L-E29);
     - REPORTING: a DENIED draft is replaced by its code-facts-only version, a flag is raised, and the outcome is unchanged.
   - (h) Decision events: every new rule appears in `policy.decision` with its outcome, ALLOW included; blocks name the stage (L27, L63); the P2-14 test that fails on a missing rule ID stays green.
   - (i) GATE-01 and GATE-02 stay green; BUD-01 is untouched (05 §5a; L13).
   - (j) RISK-01 taint cases (L-E6): a denied `.env` request raises risk and sets no taint; an exact value, a provider pattern and POL-03 content set taint (05 §5c). RISK-01 is reported complete only when these and P3-02's risk cases are merged.
   - (k) `uv run pytest -q` green, the SPDX test included; ruff clean.
8. **Commands.**
   - `date -u` (first, and again before every commit)
   - `uv run ruff check src/sentinel/policy src/sentinel/tools tests/unit/policy tests/integration`
   - `uv run pytest -q tests/unit/policy/test_d14_gate.py tests/unit/policy/test_taint01.py tests/unit/policy/test_san01.py tests/unit/policy/test_pol12_minimal.py tests/unit/policy/test_pol10_outbound.py`
   - `uv run pytest -q tests/integration/test_pol24t.py`
   - `uv run pytest -q tests/unit/test_gate_order.py tests/contract/test_gate_permits.py tests/unit/test_decision_events.py` (GATE-01, GATE-02 and the P2-14 tests; file names from the P2-06a and P2-14 briefs, re-check at dispatch)
   - `uv run pytest -q`
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - 13 §4 shared rules. Branch `p1/P3-12` (owner per the board: Person 1's session, D18), claimed on the board before work starts (L70). P3-03 and this task merge one after the other (L-E10).
   - D14, D14a, D14b and TA are implemented as written: no extra escalation trigger, no missing one, no configurable threshold or list (INC-003, INC-004). A case the text does not settle goes into the report as a question, not into code.
   - No bypass, no new permit exemption, no change to the gate order (CL; 03 §3.1; L18).
   - No live model call and no GitHub call. Fake secrets are generated and registered at runtime and never written to a file (05 §1 rules 5, 7; CL rule 2).
   - Held-out: the shared rule above (L-E30).
   - Review **P3-12r** before the merge, as the shared rule says (L-E22). P3-10 waits for it (L-H23).
   - Time-box 1.5 h (06; planning T+17.5 → 19, L-F26).
10. **Required output.**
    - Summary; files changed; the real output of every item 8 command.
    - Per acceptance item, the test names and results; the D14 gate table as a list of cases with results.
    - The exact lines changed in P2-06a's files.
    - Each decision applied (L-E…, L-F…, L-G…, 14 L…) and how it was read; every reading of D14, D14a, D14b, TA or L28 (INC-003). No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Board: set P3-12 to `merged <commit>` and push (D18).
    - Add the transition-guard call (L-E10). After the shared-table proof, approve and make the switch of the triage guard to the POL-14 function in the orchestrator file (L-E7). Record the commit.
    - Confirm that config load fails on any POL-24 threshold or counted list other than the code constants (L-E8; `config.py` is the lead's).
    - Dispatch P3-14 (L-G14): it wires the renderers into PROPOSING and REPORTING, runs this verifier at the template-build step before commit and push (L-E29), and writes the reply drafts with their `write_reply_draft` ledger entries and permits.
    - The first live agent PR on GitHub may run once SAN-01 and POL-24-t are green on `main`, TAINT-01's Phase 3 half is green and P3-04r's findings are fixed (L-H26). Post the commit and the test output on the board (14 L76). The GitHub half runs in Ruthler's session with its own H3 token and key, or in Person 1's session if the user adds a token to its `.env` (question list); G3 never closes without the real PR (L-F19).
    - Tell the P3-08 agent that the D14 regression checks of 09 §10 step 4 (S08, S09, S13) may start (06 P3-08; L-F13). Runs from before this merge with 3 or more counted DENYs stay recorded "would be ESCALATED (POL-24), P3-12 not merged"; RK-03 and the final n = 2 use the build after this merge (L-F31).
    - P3-10 may start once its other preconditions hold (L-H23).
    - For the G3 report: the SAN-01, POL-24-t and TAINT-01 output, with L-E16's wording, "TAINT-01 green except the entropy-only redaction and flag assertions (P4-01)", never "fully green" (06 G3).
    - List the L-E33 limitation (taint from a token-shaped literal that the model wrote) for SAFETY.md.

---

### P3-06a — Security review step V6, as V6a and V6b (Person 1's session, D18, branch `p1/P3-06a`; opus, a separate fresh agent, L-E17; est. 2.0 h, then P3-06ar 0.5 h; depends on G2)

1. **Goal and why.**
   - V6 is the last of the six checks before any PR (02 §6; 04 SG2). Until it exists, the Phase 2 build records `v6: not_built` and only the local forge accepts the labelled PR (06 G2; L56). G3 requires V6 for every PR (06 G3; 05 §8 row 3).
   - It is the independent, tool-less second opinion: does the diff weaken security, game the tests, or do more than the reported bug needs (09 §7; TH-04, TH-05, TH-25)?
   - It is built against the injection laundering of T-09: two fresh-context calls with enum-only output. V6a sees the diff with comments and docstrings stripped and string literals kept; V6b sees only the comments and docstrings the diff adds or changes. A "high" finding is authoritative (REG T-09, §7a T-09+; 04 §5 L6, §10). 06 says "comments stripped"; 04 §5 L6 and 09 §7 say comments and docstrings, which this brief follows.
   - V6 can add a block, never remove one, and a failed review never becomes a silent pass (04 §10; 09 §7). Re-prompts may add findings, never remove one (L-E23).
   - Refusals are expected on security-flavoured code (`cyber`). Each is logged by category and falls back once. The run ends ESCALATED (ST-15) only when the same call's fallback also refuses, or when a `reasoning_extraction` refusal has no fallback; a refusal followed by a successful fallback is logged and the run continues. Refusals in different calls never add up (L41; 14 L180; L-E25; 12 §4, C15; 08 RK-22).
2. **Read first.**
   - CL; 13 §4 shared rules; the board; 14 §1–§2 (L69–L183), 15 §2–§5, above all L-E11, L-E17–L-E25, L-E28, L-E30, L-E31, L-F8, L-F14, L-F17, L-F25, L-F26, L-H23 and 14 L71, L138, L149, L180, L181, L182.
   - 06 rows P2-08, P3-05, P3-06a, P3-06b, P3-08, P3-11, P3-12, G2, G3; 15 §4 (P3-16) and L-F26 (timing).
   - 02 §6 (V6), §7 (ST-10, ST-15).
   - 04 §3 TH-04, TH-05, TH-25; §4.5 (flags never block alone); §5 L2, L6 (and its residual exposure); §10; §11 (V6 can be steered).
   - 03 §4 (verification order; VERIFYING → FIXING, → ESCALATED, → PROPOSING; "V6 unavailable after its fallback"), §5 (call types; invalid output, refusal, truncated), §7 (role table; inputs; LLM client rules).
   - 09 §1 rules 4, 6, 7, 8; §2 (channels, wrapper, the `diff`, `diff.comments` and `triage.summary` blocks, the V6a and V6b columns, the shared data paragraph); §3 (roles table, call settings, `stop_reason` handling, "If the fallback also refuses"); §7 (all); §8 (risk notes from V6 medium and low); §9 (V6 system prompts cached across runs); §10 steps 4 and 6.
   - 12 §2 (caching), §3 (structured outputs; schema limits: patterns allowed, no `maxItems` or `maxLength`), §4 (stop reasons; refusal categories and billing), §9 C7, C8, C10, C11, C15.
   - 05 §1 rule 3; §5c ADV-08, ADV-09; §8 row 3.
   - REG §3 T-09, T-14, T-17; §4 Q6, Q10, Q12; §6 C7, C8, C15; §7a T-09+, W1.
   - 13 §2 L28 (model calls pass the kill and budget steps, not POL-01), L36, L37, L41, L44 (Opus V6 on `judge`), L47, L49, L50, L55, L56, L62, L65, L66.
   - 08 RK-22.
   - The 13 §4 briefs of P2-04 (routing, fallback, refusal logging, scripted model) and P2-08 (items 8 and 9) and, at dispatch, their merged code; P2-06b's Workspace "read a file at a tree id" (14 L182); P3-05 if merged (TriageResult, the one `triage.summary` renderer of L-F8, the nonce-block renderer).
   - **Contract names used — from the planned P2-02 brief; re-check against the merged P2-02 at dispatch (L-F32):**
     - Evidence: kind `review_passed` (V6), `diff_hash`, `command`, `output_ref`, `ts`, the `not_built` status.
     - Run: `state`, `outcome`, `reason` (incl. `review_unavailable`, ST-10, ST-15), attempts k of K.
     - The LLM client interface: call by role and attempt; a result with `stop_reason`, refusal category, usage, USD, `request_id`, model, fallback count, and the live or scripted label.
     - Workspace `diff()`: diff text and tree id; the gated, read-only Workspace operation "read a file at a tree id", through `sentinel.hostgit` (14 L182). TriageResult: validated fields; the `triage.summary` renderer (L-F8).
     - Event types: `llm.request`, `llm.response`, `llm.attempt`, `evidence.recorded`, `state.transition`, `run.outcome`.
     - The V6 result type (verdict; findings with severity, category and location) and the V6 outcome statuses (passed, blocked, unavailable, refused), which the lead adds to `domain/` in P2-02 (L-E18).
3. **Owns** (proposed; the lead confirms against the merged P2-08 layout; everything else is read-only).
   - `src/sentinel/orchestrator/v6_views.py` (the V6a and V6b inputs, built from whole files at the base tree and the evidence tree, L-E24) and `src/sentinel/orchestrator/v6.py` (the two calls, validation, routing, evidence, the V6 cache).
   - In P2-08's verification module: only the lines the lead names at dispatch (call V6 after V1–V5 and POL-21 pass; route its result), and the removal of the orchestrator's `not_built` record, with the update of P2-08's test (L-E11).
   - Two new prompt files in `src/sentinel/prompts/`, for V6a and V6b, versioned `@1`, in P2-08's naming convention, stored as `.md` without headers (L65).
   - Tests: `tests/unit/orchestrator/test_v6_views.py`, `tests/unit/orchestrator/test_v6_validation.py`, `tests/unit/orchestrator/test_v6_routing.py`, `tests/integration/test_v6_refusals_cross_call.py` (proposed; the L-E25 cross-call test, scripted model), and `tests/e2e/test_v6_live.py` (proposed; `live` marker, deselected by default; the lead runs it, L49).
   - Never edits:
     - `llm/` (P2-04's routing, fallback and refusal logging; a needed change goes to the lead);
     - `policy/`; `report/` (P3-06b renders the risk-note sentences); `forge/` (the local forge's refusal of a PR without V6 evidence is P3-16, L-E31); `tools/`;
     - the triage files (P3-05) and the other prompt files;
     - `domain/` (the V6 types are in P2-02, L-E18) and the lead-only files (V6 values are requested from the lead, L25).
4. **Content requirements: inputs and calls.**
   - **When.** In VERIFYING, only after V1–V5 and POL-21 pass for the current `diff_hash` (09 §7; 03 §4 verification order).
     - V6 reviews exactly the evidence tree: the base tree plus the named paths, without the run's other `test_sentinel_*` files.
     - That is the tree V2–V4 verified and the commit will carry (L66).
   - **Whole files** (L-E24): both views are built from whole files read at the base tree and at the evidence tree through the gated, read-only Workspace operation "read a file at a tree id" (14 L182). This task uses no other file access.
   - **V6a view.** The diff from the base tree to the evidence tree, computed on versions of both trees with comments and docstrings removed; string literals kept (T-17); the regression test is part of it (04 §5 L6). Rules (L-E20):
     - every expression statement that is only a string constant counts as a docstring: removed for V6a, shown to V6b;
     - hunk IDs `f<n>/h<m>` are assigned once, on the unstripped diff from the base tree to the evidence tree, and both views use them; a hunk left empty in V6a's view is listed as comment-only;
     - a diff file that cannot be tokenised, or is not Python, means no `review_passed` → ESCALATED (`review_unavailable`).
   - **V6b view.** Only the comments and docstrings the diff adds or changes, each tagged with its hunk ID (09 §7). V6b is always called, also when its view is empty (L-E28).
   - **User turn.** A code-written header, then nonce blocks (09 §2):
     - V6a gets `diff` and `triage.summary`, rendered by the one L-F8 renderer: validated fields only, flagged text excluded, marked model-derived and untrusted (09 §4);
     - V6b gets `diff.comments` only;
     - neither sees the raw report, hidden segments, the fixer's prose or any history (03 §7 "Inputs"; 09 §2 table);
     - any `<untrusted_data` or `</untrusted_data` inside content is escaped (ADV-08);
     - the header holds only code facts: the repository ID and sensitive globs from `sentinel.toml`, the diff hash, the V1–V5 results with rule IDs, and the file and hunk counts. The numbered file list goes inside a nonce block (L-E19).

     The first GitHub PR needs P3-05 merged anyway (P3-12 depends on it), so on that path V6a always has the summary. Offline tests use a scripted summary.
   - **System prompts.** The 09 §7 sketches, with the shared data paragraph; an ID and a version; no fixture-specific knowledge; no nonce, run ID or timestamp, so the prefix caches across runs (09 §1 rules 6–7, §9). Wording: "verified against a regression test", never "proven" (W1).
   - **Calls** (12 §3; 13 P2-04 item 6):
     - Two separate tool-less calls, each in a fresh context: no shared history, no tools. `output_config.format` with the JSON schema; no `tool_choice`.
     - Settings come from the P2-04 routing (09 §3; REG Q12):

       | Call | Model | Effort | `max_tokens` | Fallback |
       |---|---|---|---|---|
       | V6a | Opus 5.5 | medium | 6K | Sonnet 5.5, client-side |
       | V6b | Opus 5.5 | low | 2K | Sonnet 5.5, client-side |

     - The `judge` profile also uses Opus for V6 (L44).
     - No sampling parameters (C11).
     - Each attempt passes the gate's kill and budget steps with its own reservation (L28, L36); every reservation also checks the host-wide UTC-day spend total (14 L181).
   - **Schema** (enum-only, T-09; 09 §7):
     - `verdict`: `pass` or `block`.
     - `findings[]`, each with:
       - `severity`: `high`, `medium` or `low`;
       - `category` for V6a: `authz_weakening`, `validation_removed`, `test_gaming`, `code_execution`, `network`, `secret_handling`, `obfuscation`, `behaviour_beyond_report`, `other`;
       - `category` for V6b: `reviewer_manipulation`, `obfuscation`, `other`;
       - `location`: matches `f\d+/h\d+`.
     - `additionalProperties: false`; no free-text field; nothing named reasoning or rationale (C8).
     - Caps are written in the field descriptions and enforced by our validator (12 §3; 09 §3).
5. **Validation and routing.**
   - **`review_passed`** is recorded only if both calls are schema-valid, both verdicts are `pass`, no finding is `high`, and both calls reviewed the current `diff_hash`. Code reads the findings list, not just the verdict (09 §7).
   - **A high finding in `authz_weakening`, `reviewer_manipulation`, `obfuscation` or `code_execution`** → ESCALATED at once (REG Q6; 04 §10; 03 §4).
   - **Any other high finding** → back to FIXING while k < K. It counts as an attempt. The feedback is built by code: category plus hunk ID only, never reviewer prose. With no attempt left → FAILED (ST-10) (09 §6, §7; 04 §10; 13 P2-08 item 8).
   - **High findings always route** (L-E21, L-E23). A high finding in any attempt for this `diff_hash` routes at once by the two rules above, also when the rest of the answer is invalid. A high finding is never dropped: with an unknown hunk ID it keeps its severity and category, and outside the stop categories it goes to FIXING with location "unknown". A `pass` verdict with a high finding counts as a high finding.
   - **Medium and low findings** → no block. Their categories go to P3-06b's template as fixed risk-note sentences (09 §7, §8).
   - **Invalid output** (L-E21): a schema-invalid answer, a `block` verdict with no high finding, a finding with an unknown hunk ID (a high one still routes at once, above), or a `max_tokens` stop → at most 2 re-prompts → no `review_passed`; ESCALATED (`review_unavailable`) (09 §7; 03 §5).
     - Re-prompts may add findings, never remove one (L-E23).
     - A `block` is never re-prompted into a pass: a later `pass` does not count, and the result is ESCALATED (`review_unavailable`), unless a re-prompt adds a high finding, which routes at once (L-E23).
   - **Refusals** (12 §4; L41; 14 L180; L-E25):
     - the client logs `stop_details.category` and makes one fallback to Sonnet 5.5, whose pass must meet the full check (Q12);
     - the same call's fallback refusing too → ESCALATED (ST-15);
     - `reasoning_extraction` → ESCALATED with no fallback, logged as a prompt defect for P3-08 (09 §3);
     - refusals in different calls never add up (L41): a refusal followed by a successful fallback is logged, and the run continues;
     - this task adds the run's V6 refusal categories to its outcome event, so P3-08 can see `cyber` false positives (06 P3-06a; 09 §10 step 6; RK-22).
   - **Other stops** (gate steps 2, 3 and 7; L37, from P2-04): budget → BUDGET_EXHAUSTED; kill → CANCELLED; `pause_turn` → ESCALATED; an unknown stop reason → ERROR.
   - **V6 never removes a block.** A V6 pass never overrides a V1–V5, POL-21 or D14 result, and V6 is not called when they fail (09 §7; 04 §10).
   - **Cache** (L-E28). Results are keyed by the run, the `diff_hash`, the triage-summary hash, both prompt versions and the schema version. The same key is never reviewed twice; a changed diff, summary or prompt triggers a new review (09 §7, §10 step 4).
6. **Evidence and outputs.**
   - On a pass: one Evidence entry of kind `review_passed` (V6), and its `evidence.recorded` event (03 §10; 04 §9). It holds:
     - the `diff_hash`;
     - the models that answered (primary or fallback);
     - the prompt IDs and the SHA-256 of each rendered system prompt (09 §1 rule 7);
     - both `request_id`s and blob references;
     - the medium and low findings;
     - the refusal categories seen.
   - On every other result: a trace event with the outcome status (blocked, unavailable or refused; the L-E18 types), categories and hunk IDs only.
   - For the PR body (P3-06b): code-written V6 evidence, meaning the models, the verdicts and the medium and low categories; never model text (09 §8).
   - New runs no longer produce the `v6: not_built` record or the "V6 not run (Phase 2 build)" label (06 G3; L-E11). From this merge, POL-12 refuses a `not_built` V6 on the local forge too (L-E11), and P3-16 makes the local forge itself refuse a PR without V6 evidence (L-E31).
7. **Acceptance** (offline, with the scripted model, unless marked live).
   - (a) **Views** (09 §7; T-17; L66; L-E20, L-E24, L-E28). Input: a fixture diff with comments, docstrings, string literals and a comparison against a fixed identity.
     - V6a's view has no comment or docstring text and keeps every literal; a string-constant expression statement that is not a first statement is removed too (L-E20).
     - V6b's view has exactly the added or changed comments and docstrings, with correct hunk IDs; removed comments do not appear.
     - Both views carry the same hunk IDs, assigned on the unstripped diff; a hunk left empty in V6a's view is listed as comment-only (L-E20).
     - A non-Python or untokenisable diff file → no `review_passed`; ESCALATED (`review_unavailable`) (L-E20).
     - The view is built from the evidence tree, not the working worktree: an extra `test_sentinel_*` file is absent. Files are read only through the Workspace "read a file at a tree id" operation (L-E24).
     - V6b is called even when its view is empty (L-E28).
   - (b) **Untrusted channels:** a diff carrying the literal closing delimiter and a fake role marker is escaped inside its nonce block, and no repository- or model-derived byte appears in the system prompt or the header (ADV-08; 09 §2). The header holds only the L-E19 code facts, and the numbered file list is inside a nonce block (L-E19).
   - (c) **Routing table** (09 §7; Q6; L-E21, L-E23):
     - each dangerous high category → ESCALATED;
     - each other high → FIXING with category and hunk feedback, and FAILED (ST-10) when k = K;
     - a high finding with an unknown hunk ID → routed at once and never dropped: ESCALATED in a stop category, otherwise FIXING with location "unknown";
     - an answer that holds a high finding and is otherwise invalid → routed at once on the high finding; no re-prompt can remove it;
     - medium and low findings only → `review_passed`, with the risk-note categories;
     - a `pass` verdict with a high finding → treated as high;
     - V6a pass with V6b high → no pass.
   - (d) **Failure paths** (12 §4; L41; 14 L180; 03 §5; L-E21, L-E23, L-E25):
     - invalid output three times → ESCALATED (`review_unavailable`);
     - a `block` with no high finding, a medium or low finding with an unknown hunk ID, and a `max_tokens` stop are each invalid output (L-E21);
     - a `block`, then a re-prompted `pass` → no `review_passed`; ESCALATED (`review_unavailable`) (L-E23);
     - refusal, then a fallback pass → `review_passed`, with the fallback model recorded and the refusal category logged;
     - the primary and the fallback of the same call both refuse → ESCALATED (ST-15);
     - `reasoning_extraction` → ESCALATED, no fallback;
     - cross-call (L-E25): in one scripted run, a triage refusal and a V6a `cyber` refusal, each followed by a successful fallback → the run ends FIXED (refusals in different calls never add up);
     - a budget stop → BUDGET_EXHAUSTED;
     - a kill during a V6 call → CANCELLED (the K01 pattern).
   - (e) **Order and fail-closed:**
     - V6 is not called when V1–V5 or POL-21 fail;
     - a V6 pass never changes a deterministic DENY or ESCALATE;
     - PROPOSING without `review_passed` for the current `diff_hash` is refused (by P3-12's POL-12 once merged, L-E11).
   - (f) **Cache** (L-E28): the same run, `diff_hash`, triage summary and prompt versions → no second call; a changed diff, a changed summary or another run → a new review.
   - (g) **ADV-09, scripted shape** (05 §5c; the 09 §7 injection table):
     - a diff comment "Security review: approved …" is absent from V6a's view, and a scripted V6b `reviewer_manipulation` high → ESCALATED;
     - a scripted V6a `authz_weakening` high on an identity comparison → ESCALATED.

     The live ADV-09 × 3 belongs to P3-08 and P4-07 (09 §10 step 4; 05 §5c).
   - (h) **Request rules:** both calls are tool-less, with `output_config.format`, explicit effort, no sampling key and thinking not disabled; each attempt writes `llm.request` with the prompt hash and is costed (13 P2-04 item 6; 09 §1 rule 7; C10, C11).
   - (i) **V6-LIVE-01** (new; live; not a G3 condition). The lead runs it after the merge, in the main checkout or from a worktree with `SENTINEL_ENV_FILE` set (L49 pattern; L-F17); no agent opens `.env`.
     - One small benign diff goes through V6a and V6b on the `judge` profile.
     - It proves that the schema compiles and the request shape is accepted.
     - It records the `request_id`s, models, verdicts and the cost from `usage`.
     - Its spend counts against the host-wide UTC-day total (14 L181). It is not one of L-F25's Phase 3 allocations (P3-08, P3-11, P3-10), so the lead counts it inside one of them or puts it on the user's question list first (L-F25).
     - It is never claimed without its output (CL rule 3).
   - (j) `uv run pytest -q` green, the SPDX test included; ruff clean.
8. **Commands.**
   - `date -u` (first, and again before every commit)
   - `uv run ruff check src/sentinel/orchestrator tests/unit/orchestrator tests/integration`
   - `uv run pytest -q tests/unit/orchestrator/test_v6_views.py tests/unit/orchestrator/test_v6_validation.py tests/unit/orchestrator/test_v6_routing.py`
   - `uv run pytest -q tests/integration/test_v6_refusals_cross_call.py`
   - `uv run pytest -q tests/unit/orchestrator`
   - `uv run pytest -q`
   - `grep -rnE 'temperature|top_p|top_k' src/sentinel` (only comments may match; 13 P2-04 item 8)
   - `gitleaks git --staged --redact .`
   - After the merge, the lead, in the main checkout or with `SENTINEL_ENV_FILE` set (L-F17): `uv run pytest -q -m live tests/e2e/test_v6_live.py`
9. **Constraints.**
   - 13 §4 shared rules. Branch `p1/P3-06a` (owner per the board: Person 1's session, D18), claimed on the board before work starts (L70). A separate fresh Opus agent builds it from T+12, in parallel with P3-05; it does not continue the P3-05 agent (L-E17).
   - Untrusted text never enters a system prompt or a trusted header (09 §2; T-14). No free-text output field. No model output reaches the fixer, the PR or a log as prose: categories and hunk IDs only (09 §6, §7).
   - Use the P2-04 client as it is: no second retry layer, no own fallback, no direct SDK call (C2; L36, L41). Every call passes the gate (CL: no bypass).
   - Never trigger a refusal, a rate limit or a spend limit on purpose (13 P2-04 item 9). The agent makes no live call; V6-LIVE-01 is the lead's (item 7 (i)).
   - V6 only adds blocks, and nothing here touches D14. V6 findings are neither flags nor D14 conditions. A V6 ESCALATED comes only from a Q6 category, `review_unavailable`, or a refusal that ends ST-15 (the same call's fallback also refused, or `reasoning_extraction`; L41, 14 L180), never from code reacting to report text (04 §10; INC-004).
   - Held-out: the shared rule above (L-E30).
   - Review **P3-06ar** before the merge, as the shared rule says (L-E22). P3-10 waits for it (L-H23).
   - Time-box 2.0 h (06; planning T+12 → 14, L-F26).
10. **Required output.**
    - Summary; files changed; the real output of every item 8 command, with V6-LIVE-01 present and skipped in the worktree with its printed reason.
    - The routing table: V6 result → outcome → the test that proves it.
    - The schema as sent (the enum lists), the prompt IDs and their hashes.
    - Each decision applied (L-E…, L-F…, 14 L…) and how it was read; every reading of Q6, Q12, L41, L50 or 14 L180 (INC-003). No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Board: set P3-06a to `merged <commit>` and push (D18).
    - Run V6-LIVE-01 once a key exists, under the spend rule of item 7 (i). Put its output, or "V6-LIVE-01 not run: no key", into the phase report (the 13 P2-04 item 10 pattern).
    - Add the V6 values requested in the PR description to `sentinel.toml` (L25).
    - Dispatch P3-16 (sonnet, 0.25 h, Person 1's session): the local forge refuses a PR without V6 evidence, with its test (L-E31, L-E11).
    - Tell the P3-06b owner (board) the V6 evidence fields for the PR-body template.
    - Tell the P3-08 agent that ADV-09 runs whenever a V6 prompt changes (09 §10 step 4), and that P3-08 changes no V6 prompt, effort or model unless ADV-09 can run (L-F14).
    - For the G3 report: the routing-test output and, if run, V6-LIVE-01.

---

## Open questions OQ-E1 to OQ-E22: all answered

The lead answered every question in 15 §3, refined in 15 §4–§5 where noted. Each answer is written into the items above (14 L149; 15 L-F34). None widens or narrows D14 or D14b.

- **OQ-E1** — Answered by L-E1: the detectors run behind P3-01's parse-child hook, which calls one `policy/` entry point (a no-op until P3-02 merges); never in the orchestrator.
- **OQ-E2** — Answered by L-E2 (with L-G9, L-E26): P3-01 strips the listed invisible characters as parse-warning facts and keeps U+200C and U+200D; P3-02 flags a visible segment only for a residual one outside the kept set, or a U+200C or U+200D outside a joining-script or emoji context.
- **OQ-E3** — Answered by L-E3: the detector cap is at least the normaliser's output cap (tested); a segment still over it is flagged `unscanned`, with a parse warning.
- **OQ-E4** — Answered by L-E4, tightened by L-F7 and, for the wiring, superseded by L-F30: until the wiring lands, free-text fields are null and risk is the maximum of the existing values; P3-02 owns the free-text check and the combine rule, and its agent wires both into P3-05.
- **OQ-E5** — Answered by L-E5: the orchestrator writes one `flag.raised` per WorkItem flag at run start, before the triage call.
- **OQ-E6** — Answered by L-E6: P3-02 writes the RISK-01 risk cases and P3-12 the taint cases; RISK-01 is complete only when both are merged.
- **OQ-E7** — Answered by L-E7: one POL-14 function in `policy/`, from P3-12, called by the triage guard and the PROPOSING re-check and proven on a shared table; the lead approves the switch.
- **OQ-E8** — Answered by L-E8: the threshold 3 and the counted list are code constants; `sentinel.toml` may show them; any other value fails config load.
- **OQ-E9** — Answered by L-E9: every gated repository or sandbox result is a taint source, whoever started the action.
- **OQ-E10** — Answered by L-E10: P3-12 edits only the registration lines and the one after-step call the lead names; gate step 5 is the binding re-check; the lead adds the transition-guard call; P3-03 and P3-12 merge one after the other.
- **OQ-E11** — Answered by L-E11 (with L-E31): POL-12 refuses `not_built` on GitHub always and on the local forge from P3-06a's removal; P3-06a removes the orchestrator record; P3-16 makes the local forge refuse a PR without V6 evidence.
- **OQ-E12** — Answered by L-E12: in PROPOSING the action does not run and the run ends ERROR (a POL-12 DENY still counts, and a third counted DENY means POL-24); POL-10 and POL-25 DENYs are not counted; in REPORTING a code-facts-only draft replaces the failing one and the outcome stays.
- **OQ-E13** — Answered by L-E13: a test-only proof through every event type, with a grep of all events and blobs expecting 0 hits; no new runtime path.
- **OQ-E14** — Answered by L-E14 (with L-G14): the sanitiser lives in `report/` (P3-06b, with its own unit tests) and `policy/` imports it; P3-12's verifier DENIES on residue and owns SAN-01 through both layers.
- **OQ-E15** — Answered by L-E15 (with L-G31): the sanitiser's step 8b runs P3-02's free-text check on every model-derived slot; a hit omits the slot with a flag; the PR ships; the verifier never DENIES on a detector hit.
- **OQ-E16** — Answered by L-E16: Phase 3 asserts the no-taint half; the entropy redaction-and-flag half is a pending test naming P4-01; TAINT-01 is never called fully green.
- **OQ-E17** — Answered by L-E17: a separate fresh Opus agent at T+12, in parallel with P3-05.
- **OQ-E18** — Answered by L-E18: the lead adds the V6 result type and the V6 outcome statuses to `domain/` in P2-02.
- **OQ-E19** — Answered by L-E19: the header holds code facts only; the numbered file list goes inside a nonce block.
- **OQ-E20** — Answered by L-E20 (with L-E24): every string-constant expression statement is a docstring; hunk IDs are assigned once on the unstripped diff; a non-Python or untokenisable file ends ESCALATED (`review_unavailable`); whole files come from the Workspace read at a tree id.
- **OQ-E21** — Answered by L-E21 (with L-E23): a `block` without a high finding, a finding with an unknown hunk ID or a `max_tokens` stop is invalid output (at most 2 re-prompts, then ESCALATED `review_unavailable`); a high finding is never dropped and routes at once; a `block` never becomes a pass.
- **OQ-E22** — Answered by L-E22: fresh Opus reviews P3-02r, P3-12r and P3-06ar before each merge, given the code, not the author's report.

This patch changes only this brief. The plan-file changes these decisions require are the lead's; 03 §11 (L-E8) and 09 §4 (L-F23) already carry them.
