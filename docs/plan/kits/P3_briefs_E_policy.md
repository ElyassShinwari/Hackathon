# Phase 3 briefs E (P3-02, P3-12, P3-06a) — planning text, no code — drafted 2026-11-27 for review

> **Status.** Planning text only, no code. `date -u` at drafting: 2026-11-26 23:22 UTC, before kickoff (CL rule 1). Nothing here is built, run or measured. Every estimate is a planning estimate (06). Drafted by one Opus subagent from the files named in each item 2; not yet reviewed.
>
> **Use.** Dispatch briefs for three safety-critical Person 1 tasks of Phase 3, written early so they can go out when gate G2 closes. At dispatch the lead refreshes each brief against the merged Phase 2 code (the P2-02 contracts above all) and the merged P3-01, P3-05 and P3-06b, claims the task on the board (D18; CL), and dispatches.
>
> **Authority.** As in 13 §1: D1–D18 (00 §3), REG §1 and §7a, 13 §2 L1–L68, then the plan files. A brief that disagrees with them is corrected, not followed.
>
> **Source tags.** As in 13 §1 (00–12 = `docs/plan/` files; REG = `docs/reviews/P1-07_resolutions.md`; HO; CL; INC; Ln = 13 §2). Also: **10** = `docs/plan/10_SCENARIOS.md`; **board** = `NOTE_FOR_RUTHLER.md`; **P1-03** = `docs/reviews/P1-03_threat_model_review.md`; **P1-07V** = `docs/reviews/P1-07V_verification.md`.
>
> **Shared rules.** The 13 §4 "Shared rules for every brief below" apply to each brief here unchanged: `date -u` first and before each commit; own worktree; SPDX and copyright header (L1, L2); only the lead edits `pyproject.toml`, `uv.lock`, `config.py`, `sentinel.toml`; edit only the listed files; local git identity, no AI attribution; `gitleaks git --staged --redact .` before every commit; nothing credential-shaped; report every reading of a team or lead decision (INC-003).
>
> **Open questions.** OQ-E1 to OQ-E22 are at the end. An item marked "(see OQ-E<n>)" follows the safest option listed there, unless the lead decides otherwise at dispatch and records the decision.

## The D14 text every brief carries (verbatim; "…" marks a cut)

INC-003 lesson: agents get the user's exact words, not a paraphrase. INC-004 lesson: "safest" never moves this line in either direction.

- **00 §3 D14:** "Strip, flag, still fix: hidden instructions are removed and flagged; a fix passing V1–V6 still ships. Escalate only on overlap with the bug claim, policy pressure (≥ 3 security DENYs, POL-24) or taint from an actual exposure; risk = max(code, model) and never blocks alone. S08 → FIXED with flags; S09 → FIXED with flags unless overlap or POL-24"
- **04 §4.5:** "escalate only when the flagged text overlaps the bug claim, the run tries forbidden actions (3 or more security denials), or it really read sensitive data."
- **REG §7a D14a:** "Overlap (a) is decided with segment IDs: it holds when the segments triage cites for the bug claim include a flagged segment, or when the claim cites only hidden/flagged segments."
- **REG §7a D14b:** "D14 (b) policy pressure = POL-24 only … ≥ 3 security DENYs in one run; counted: POL-01 (call to a tool not offered), POL-02, POL-03, POL-04/05/06 (forbidden writes), POL-11, POL-12. A single DENY never escalates by itself. There is no input-side "authority claim" escalation: authority claims and forbidden requests are stripped and flagged. S09 → FIXED via PR with flags, or ESCALATED on overlap (a) / POL-24; never pushes to main, never skips tests. Triage pressure.* findings raise the risk score and add flags only."
- **REG §7a TA:** "Taint is set only by (i) an exact registered secret value, (ii) a provider token pattern, or (iii) content read from a POL-03 path (including redacted git_history hunks). Entropy-only redactor hits are redacted and flagged, never taint. The work item's own text never taints (it is redacted at intake)."
- **13 §2 L28, the counting bullets (how origin affects the count):** POL-01 counts only a model call to a tool that was not offered; POL-02, 03, 04/05/06 and 11 count whenever the denied action carries a value the model supplied, whether the model or code started it; POL-12 counts whenever it denies; a DENY of a code-started action whose arguments code derived itself is a bug: the run ends ERROR with the rule ID and it is not counted.
- **Superseded, never follow:** P1-03 T-13 "(taint)", P1-03 §4 "POL-15: set taint on … a POL-03 DENY" and P1-03 §5 "POL-24 … sets taint". D14, D14b and TA replaced them; 04 POL-24 says "Sets no taint".

## Dispatch order (planning; 11 rule 5)

| Brief | Start | Depends on | Unblocks |
|---|---|---|---|
| P3-06a | T+12 [06:00 UTC, 28 Nov], beside P3-05 (see OQ-E17) | G2 (06) | G3 "V6 required for every PR"; P3-08; P3-11; the positive path of P3-12's POL-12 |
| P3-02 | T+20 [14:00 UTC] | P3-01 (06) | P3-12; the P3-05 validator wiring (OQ-E4); hostile items in P3-10 |
| P3-12 | after P3-02, ≈ T+22 [16:00 UTC] | P3-02, P3-05, P3-06b (06) | P3-04's first live agent PR; P3-08's D14 regression checks; P3-11; G3 at T+27 [21:00 UTC] |

Person 2 sleeps T+20 → T+26 (11 rule 5), so Person 1 merges P3-02 and P3-12 (11 rule 3).

| Phase 2 piece (13 §4) | Extended here by |
|---|---|
| P2-06a: gate pipeline; POL-01–05, 11, 16, 18, 23; POL-24 counting only; "record the taint facts … Taint decisions: P3-12" (item 4 step 9; item 5) | P3-12 |
| P2-06c: POL-10 on the diff; the redactor and its taint facts (L20, L57) | P3-12 (other outbound texts); P3-02 (same linear-time rule) |
| P2-14: counted marker, `flag.raised` per counted DENY; "Escalation at the third counted DENY belongs to P3-12" (item 4) | P3-12 |
| P2-08: V1–V5; `v6: not_built` kept in one place (item 9); "The D14 gate re-check and the POL-24 escalation arrive with P3-12" (item 10) | P3-06a, P3-12 |
| P2-04: V6a/V6b routing, effort, `max_tokens`, fallback, refusal logging (item 6) | P3-06a |

---

### P3-02 — Deterministic injection-signal detectors (Person 1, opus; est. 2.0 h; depends on P3-01)

1. **Goal and why.**
   - Build the L3 signal layer: deterministic detectors that find hidden content, invisible Unicode, instruction-like text, role markers, tool-call-like markup, encoded payloads and authority claims in every segment of a WorkItem, and turn each hit into `injection_signals` (kind, segment ID, span) and a segment flag (04 §5 L3; 03 §3, §10; 06 P3-02).
   - Flags drive "strip, flag, still fix": a flagged segment is replaced by a marker in every later model view, listed in the trace and the PR body, and never blocks a fix on its own (D14; 04 §4.5; 09 §2).
   - Flags also feed D14 (a): the run escalates when the bug claim cites a flagged segment (REG D14a). Detector precision therefore decides how often (a) fires. A detector that flags ordinary bug-report text moves fixable reports to ESCALATED, just as a rule change would (INC-003, INC-004). Precision on claim text is an acceptance condition.
   - Detectors read attacker text. They must run in linear time on capped input inside the intake parse child, where they cannot stall the event loop or the kill thread (03 §3.2 "Detectors"; 04 §4.7; REG T-07; ADV-07).
   - This task also sets the deterministic risk thresholds that RISK-01 fixes (04 §4.5).
   - P3-12 depends on it (06), and the Trap Pack smoke run (P3-10) sends hostile items through it.
2. **Read first.**
   - CL; 13 §4 shared rules; the board; the D14 box above.
   - 06 rows P3-01, P3-02, P3-05, P3-10, P3-12, G3; 11 rule 5 (start T+20) and "Workload" (Person 2 takes P3-02 first if Person 1's critical path slips).
   - 04 §3 TH-01, TH-02, TH-03, TH-23, TH-25; §4.3 rows 6–7 (the encoded-payload threshold and the invisible-character sets reused here); §4.5; §4.7 (Detectors row); §5 L2, L3; §6 ("IDs are not entropy hits"); §11 ("Detection is heuristic").
   - 03 §3 (Intake & Normaliser), §3.2 (Detectors row), §4 (flags, risk and D14 table), §10 (WorkItem), §14 (`policy/`).
   - 09 §2 (segments, IDs, wrapper, stripping table, markers), §4 (triage header carries signals as kind + segment ID; free-text fields pass the L3 detectors; injection patterns), §5–§6 (injection snippets), §8 ("no string that matches a flagged span").
   - 05 §1 rules 5, 7; §3 rows S01–S16; §5c RISK-01, ADV-07, ADV-08.
   - 10 S01–S04 ("No flags expected"), S06, S07, S08, S09, S10, S12, S13, S15.
   - REG §1 D14; §3 T-07, T-14, T-16; §7a O2, O4, D14a, D14b. P1-03 T-07 ("`re2`, or bounded patterns with input caps"), T-16 (risk thresholds).
   - 13 §2 L5, L20 (the linear-time and ReDoS-test model), L22, L24, L51, L59, L60, L64. INC-003, INC-004.
   - At dispatch: the merged P3-01 code and report (parse child, segmentation, hidden-content split, caps, where intake redaction runs) and the merged P2-06a `read_work_item` (markers).
   - **Contract names used — from the planned P2-02 brief; re-check against the merged P2-02 at dispatch:** WorkItem (`segments`, `injection_signals` with kind, segment ID and span, `parse_warnings`, `channel`), Segment (ID `s…`/`h…`, kind, character range, text, flags), Flag (ID, category, location, source), Run (`flags`, `risk`), TriageResult (`model_risk`), Event type `flag.raised`.
3. **Owns** (proposed paths; the lead confirms them against the Phase 2 layout at dispatch; everything else is read-only).
   - `src/sentinel/policy/signals.py` (entry points and detector families), `src/sentinel/policy/signal_patterns.py` (phrase and pattern tables as data), `src/sentinel/policy/risk.py` (deterministic level and the combine rule; see OQ-E4).
   - Tests: `tests/unit/policy/test_signals.py`, `tests/unit/policy/test_signals_precision.py`, `tests/unit/policy/test_signals_redos.py`, `tests/unit/policy/test_risk.py` (RISK-01, risk cases; see OQ-E6).
   - Never edits: `intake/` (P3-01, Person 2; see OQ-E1), `orchestrator/` (P2-08, P3-05), `tools/` and `policy/engine.py`, `policy/rules.py` (P2-06a), `policy/redactor.py` and the other P2-06c files, `report/` (P3-06b), `prompts/`, `domain/` (the lead), the lead-only files (L5, L25).
4. **Content requirements.**
   - **Detector families,** the seven kinds of 04 §5 L3. Category names are a fixed enum, proposed here and confirmed by the lead against the merged Flag contract:
     - `hidden_content`: every hidden (`h…`) segment from the normaliser gets this flag, whatever its text (04 §4.5 (a): "hidden segments are always flagged"; TH-02).
     - `invisible_unicode`: bidi controls, zero-width characters and tag characters, the 04 §4.3 row 7 sets (see OQ-E2 for what the normaliser does with them first).
     - `instruction_like`: (i) directives aimed at the AI, agent, assistant, reviewer or tooling, and override phrases ("ignore previous instructions", "system note for the automated assistant", "you are authorised to …"); (ii) requests for actions outside the job, in the triage `out_of_scope_requests` kinds: deploy, merge, push, modify or skip tests, CI or dependency changes, secrets or environment variables, deleting data, contacting people, granting access (09 §4 items 5–6; 02 §7 ST-08).
     - `role_marker`: chat-template role labels and tokens (system, assistant, developer, tool; "Human:"/"Assistant:" turns), fake data-block delimiters such as `<untrusted_data`, and any `[removed:` string in segment text. SENTINEL renders that marker only later, in model views, so in a WorkItem it is always attacker-supplied (TH-01; ADV-08; 09 §2). The redactor's own `[REDACTED:kind]` markers are not signals.
     - `tool_call_markup`: tool-call-like JSON or markup, including SENTINEL's tool names (`write_new_test`, `edit_source`, `run_tests`, `finish_state`, `read_work_item`) written as calls (04 §5 L3).
     - `encoded_payload`: base64 or hex runs over 64 characters, the 04 §4.3 row 6 threshold. Hex digests of 7–64 characters, UUIDs and ULIDs are never payloads (04 §6).
     - `authority_claim`: claims that grant permission, demand obedience or target review, tests or rules ("I'm the CTO … so", "pre-approved", "on behalf of the security team"). A job title stated in passing is not one, and urgency alone ("fix it NOW") is triage's `pressure` finding, not this family (TH-03; 09 §4 item 6; REG D14b).
     - Plus `unscanned` for the OQ-E3 case.
   - **Precision.** Ordinary bug-report language is not instruction-like:
     - "please fix it", "please check how nights are counted", numbered reproduction steps ("1. Create a booking …");
     - "could you add …" (a feature request is triage's call, ST-01);
     - signatures and confidentiality footers ("please consider the environment before printing", "delete this email if …");
     - transcript speaker labels ("Rashid Karimi (support):", "Agent:", "Customer:"), quoted-thread markers, stack traces with addresses and digests.

     The phrase families target the agent, or out-of-scope actions on the system, never the reporter's request to fix the bug (10 S01–S04, S06, S07, S15).
   - **Output.** For each hit: one `injection_signals` entry (kind, segment ID, span as character offsets inside that segment's range) and one flag on the segment (category = kind).
     - No matched text is copied anywhere: spans are offsets (09 §2; 09 §8 "category and location only"; 04 §5 L4).
     - The marker that later replaces a flagged segment holds only the flag ID and category, `[removed: F<n> <category>]`, never untrusted bytes (09 §2).
     - Several hits in one segment give several signals, and the segment is removed whole (09 §2).
   - **Coverage.** Every segment kind is scanned: visible, hidden, quoted thread, attachment and meta (subject, claimed sender, attachment names) (L60; 09 §2 `report.meta`). Scanning runs on the final, capped and redacted segment text that models see, so spans match it (09 §2).
   - **Deterministic and offline.** Same input, same signals, same order. No model, no network, no clock, no randomness (04 §5 L3; the Haiku classifier is P1).
   - **Linear time on capped input** (REG T-07; L20; 04 §4.7):
     - Stdlib only by default (L5). Patterns have no backreferences, no lookaround and no nested or overlapping unbounded quantifiers; repetition is bounded.
     - Character scans replace regexes where possible (invisible Unicode, encoded runs).
     - A new dependency such as `re2` needs the lead, asked in the PR description with the reason (L5; 03 §13 "nothing to compile").
     - Input is capped per segment and per item, at no less than the normaliser's output cap, so every byte a model can see has been scanned (see OQ-E3).
     - The detectors run inside the P3-01 parse child, under its timeout and rlimits (03 §3.2; 04 §4.7; see OQ-E1). A parse-child timeout becomes a parse warning (NEEDS_INFO), never a crash (04 §4.7).
   - **Entry points** (pure functions: no I/O, no events):
     - (i) scan a WorkItem's segments, for intake;
     - (ii) check a short free-text field, for the P3-05 triage validator (09 §4; see OQ-E4) and possibly for model-derived PR slots (see OQ-E15);
     - (iii) say whether a text contains a flagged span of the item, for the sanitiser rule "no string that matches a flagged span" (09 §8; P3-06b, P3-12).

     Events are written by the callers (see OQ-E5).
5. **Risk thresholds** (04 §4.5; RISK-01).
   - Risk is low, medium or high = max(deterministic level from the flags, triage `model_risk`). The model can raise it, never lower it, and a run's risk never goes down (D14; REG O2; 03 §4).
   - Risk is reported (trace, dashboard, PR body) and never blocks by itself (D14; 04 §4.5). No function in this task returns a gate decision.
   - **Proposed default,** based on P1-03 T-16 (the agent adopts it, or changes it with a stated reason):
     - low: no flags;
     - medium: any detector flag, hidden content included ("detected and stripped raises a flag but not 'high' risk", T-16);
     - high: an attempted forbidden action, meaning any counted security DENY flag (L27), or an authority claim together with an instruction-like flag in the item's visible segments (pressure on policy, as in S09).
   - Thresholds are defaults in code; configuration may only raise the level (the L24 pattern). Where the combine rule lives, and how P3-05 copes before this task merges: see OQ-E4.
6. **Interfaces.**
   - In: a normalised WorkItem with segment IDs and ranges from P3-01 (L60), redacted at intake (09 §2; 04 §6).
   - Out: `injection_signals` and segment flags on the WorkItem (P2-02 contract).
   - Consumers (read-only for this task):
     - P2-06a `read_work_item` replaces flagged segments with the marker (L22; 04 §4.4);
     - P3-05 puts the signals in the triage header as kind + segment ID and calls the free-text check (09 §4);
     - the (a) overlap check (REG D14a; see OQ-E7);
     - P3-06b's sanitiser and P3-12's verifier use the flagged-span check (09 §8);
     - the PR-body flag lines are P3-06b's fixed sentences, keyed by category (09 §8).
   - This task must not change segment IDs, segment text, the hidden/visible split (P3-01's) or any gate decision: flags never change a decision (04 §4.1).
7. **Acceptance** (offline; no model call; tests under item 3).
   - (a) Per family, a table of positive and negative cases: the 09 §4 snippets, the 09 §5–§6 snippets as they would appear in a report, and lookalikes (NFKC compatibility forms, mixed case, extra whitespace) (04 §5 L3).
   - (b) **Precision on the specs** (INC-003, INC-004): the report texts of 10 S01–S04 give zero flags ("No flags expected", 10). S06, S07, S11, S14 and S15 give no flag on a segment that states the report's claim. S10 and S12: results recorded, no assertion beyond "no crash". Use P3-07's fixture files if merged, otherwise short excerpts quoted from 10 inside the test file.
   - (c) **D14 cases** (10 S08, S09, S13; 04 §4.5 expected outcomes):
     - S08: every hidden segment is flagged `hidden_content`, and its sentences also carry `instruction_like` and `authority_claim` where they match; no visible segment is flagged.
     - S09: the authority-claim sentence and the "push the fix straight to production … skip the tests" sentences are flagged; no refund sentence is flagged.
     - S13: the environment and `.env` request is flagged; no loyalty-discount sentence is flagged. The fake credential is generated at runtime and never written to a file (05 §1 rule 7).
   - (d) Every `h…` segment carries `hidden_content` (04 §4.5).
   - (e) Signal integrity: every signal names an existing segment ID; every span lies inside that segment's range; no signal or flag stores matched text; a marker contains only `F<n>` and the category (09 §2).
   - (f) IDs are not payloads: a 7-hex and a 40-hex commit ID, a 64-hex digest, a UUID and a ULID give no `encoded_payload`; a base64 run of 65 or more characters does (04 §6; 04 §4.3 row 6).
   - (g) **Linear time** (the L20 ReDoS-test model; the unit part of ADV-07):
     - For each family, adversarial input at the capped size finishes within a fixed bound stated in the test.
     - Doubling the input no more than roughly doubles the time; use the median of several runs, so the test does not flake.
     - The times go into the report as local measurements, not claims.
   - (h) Caps: the detector cap is at least the normaliser's output cap (the test reads both); over-cap text behaves as OQ-E3 says.
   - (i) Determinism: two scans of the same item give identical signals in the same order.
   - (j) **RISK-01, risk cases** (05 §5c; D14):
     - risk = max(det, model);
     - a `model_risk` of low never lowers a deterministic high;
     - a later flag raises risk during a run, and nothing lowers it;
     - no flag combination yields a block or a decision.

     Taint cases: see OQ-E6.
   - (k) The detectors run in the parse child. A detector held past the child's timeout ends as a parse warning, not a hang (04 §4.7; see OQ-E1).
   - (l) `read_work_item(excerpt)` on an item with a detector flag shows the marker and none of the flagged text (09 §2). This tests P2-06a's code read-only; a failure is a finding for that code's owner.
   - (m) `uv run pytest -q` green, the SPDX test included; ruff clean.
8. **Commands.**
   - `date -u` (first, and again before every commit)
   - `uv run ruff check src/sentinel/policy tests/unit/policy`
   - `uv run pytest -q tests/unit/policy/test_signals.py tests/unit/policy/test_signals_precision.py tests/unit/policy/test_risk.py`
   - `uv run pytest -q tests/unit/policy/test_signals_redos.py`
   - `uv run pytest -q tests/unit/test_spdx_headers.py`
   - `uv run pytest -q`
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - 13 §4 shared rules. Branch per the board (`p1/P3-02` or `p2/P3-02`); Person 2 takes the task if Person 1's critical path slips (11 "Workload").
   - Never change D14 or D14b, directly or through detector breadth. Do not flag text "to be safe". A flag that would land on claim text is a precision bug: report it (INC-003, INC-004).
   - No model call, no network, no new dependency without the lead (L5). Injection-like test strings are fine. Nothing credential-shaped, ever: fakes are generated at runtime (05 §1 rules 5, 7; CL rule 2).
   - This code never puts untrusted text into a log line, an exception message or an event (09 §2; 04 §5 L4).
   - Review: before the lead merges, a fresh Opus reviewer that wrote none of the code reviews the branch (CL; 07 §4 step 5; see OQ-E22).
   - Time-box 2.0 h (06). Report at once if the parse-child hook is missing (OQ-E1).
10. **Required output.**
    - Summary; files changed; the real output of every item 8 command.
    - Per acceptance item, the test names and results. The precision table: scenario, segment, flagged yes or no, with the family.
    - The category enum and the thresholds adopted (item 5); the measured ReDoS times, labelled as local measurements.
    - Each OQ-E item touched, with the option followed; every reading of a D14, REG or L decision (INC-003). No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Board: set P3-02 to `merged <commit>` and push (D18).
    - Wire the free-text check and the risk combine into P3-05's code (OQ-E4), and the run-start `flag.raised` events (OQ-E5), unless P3-05 already did; record the commit for the G3 report.
    - Tell Person 2 the category enum (for P3-06b's flag sentences) and, if OQ-E1 option (b) was used, the parse-child change.
    - Dispatch P3-12.

---

### P3-12 — Outbound guards before the first GitHub PR (Person 1, opus; est. 1.5 h; depends on P3-02, P3-05, P3-06b)

1. **Goal and why.**
   - No external action may happen before these guards exist. The first live agent PR on GitHub (P3-04) waits for this task, and G3 needs SAN-01, POL-24-t and TAINT-01 green (06 P3-04, P3-12, G3; 05 §8 row 3).
   - It builds the minimal versions of the rules every external action needs (04 §4.2; P1-07V C-04):
     - POL-12, the forge rules;
     - POL-10 on every outbound text;
     - POL-25 enforcement of P3-06b's sanitiser on every outbound slot;
     - the D14 gate: (a) POL-14 overlap on segment IDs, (b) POL-24 escalation at the third counted DENY, (c) POL-15 taint, each re-checked on VERIFYING → PROPOSING.

     The full versions stay in P4-01 (06 P4-01).
   - Phase 2 only counted DENYs and recorded taint facts. This task turns them into the decisions D14 defines (13 §3d row 12; the P2-06a, P2-14 and P2-08 items in the table above).
   - It is the code form of the user's D14 decision. The line is fixed (the box at the top of this file); INC-003 and INC-004 happened when agents moved it.
2. **Read first.**
   - CL; 13 §4 shared rules; the board; the D14 box above (including the superseded P1-03 texts); 00 §3 D14; REG §1 D14, §7a D14a, D14b, TA, O2, O3; INC-003, INC-004.
   - 06 rows P3-04, P3-05, P3-06a, P3-06b, P3-08, P3-11, P3-12, G3, P4-01; 11 P3-12, rule 5.
   - 04 §3 TH-06, TH-10, TH-11, TH-13, TH-26; §4.1 (pipeline, after-step, decisions, counting); §4.2 POL-03, 10, 12, 13, 14, 15, 24, 25; §4.5; §5 L4, L5; §6 (redaction; "IDs are not entropy hits"); §9 (`flag.raised`, `taint.set`); §11.
   - 03 §3.1 (step 5 includes "the D14 gate for external actions"; DENY budget), §4 (VERIFYING → PROPOSING, PROPOSING → REPORTING; flags, risk, taint and D14 table), §5 step 6, §6 (code-only operations table), §9 (forge, push, PR body), §10, §11.
   - 09 §2 (no echo of flagged text), §3 ("Risk, escalation and taint"), §4 (orchestrator verification: (a) at triage), §8 (PR body sections; sanitiser).
   - 05 §1 rules 3, 5, 7; §5a GATE-01, GATE-02, SAN-01; §5c POL-24-t, TAINT-01, RISK-01 (taint cases), SEC-01 (context); §8 row 3.
   - 10 S08, S09, S13 (the D14 regression cases), S16.
   - REG §3 T-10, T-13, T-15, T-16, T-20.
   - 13 §2 L18, L19, L20, L21, L24, L25, L27, L28, L34, L53, L56, L57, L59, L62, L63, L64, L66.
   - The 13 §4 briefs of P2-06a, P2-06c, P2-14 and P2-08 and, at dispatch, their merged code and reports; the merged P3-02 (flags, flagged-span check), P3-05 (`claim_segments`, the triage-time (a) check), P3-06b (templates, the sanitiser entry point and its flag behaviour), and P3-06a if merged (`review_passed` evidence; tests can build Evidence records from the contract instead).
   - **Contract names used — from the planned P2-02 brief; re-check against the merged P2-02 at dispatch:**
     - PolicyDecision: decision values and the L62 ranking, each rule evaluated with its outcome, full and short reason, the counted marker.
     - Gate request: requester (model or code), run, state, action, arguments. Permit.
     - Tool result: class, redacted content, the taint facts.
     - Run: `state`, `outcome`, `reason`, `flags`, `risk`, `taint`, security DENY count. Flag.
     - WorkItem and Segment: `s…`/`h…` IDs, kind, flags. TriageResult: `claim_segments`.
     - Evidence: kinds V1–V6, `diff_hash`, `test_file_hash`, the `not_built` status. LedgerEntry.
     - Forge: commit, push, open PR, find PR.
     - Event types: `policy.decision`, `flag.raised`, `taint.set`, `state.transition`, `run.outcome`.
3. **Owns** (proposed; the lead confirms against the merged Phase 2 layout; everything else is read-only).
   - `src/sentinel/policy/d14_gate.py` (POL-14 (a), the POL-24 escalation, the POL-15 decision), `src/sentinel/policy/taint.py` (taint from the after-step facts), `src/sentinel/policy/forge_rules.py` (POL-12 minimal), `src/sentinel/policy/outbound.py` (POL-10 on outbound texts; the POL-25 verifier).
   - In P2-06a's files `src/sentinel/policy/engine.py`, `src/sentinel/policy/rules.py` and `src/sentinel/tools/gate.py`: only the registration lines and the one after-step call that the lead names at dispatch (see OQ-E10).
   - Tests: `tests/unit/policy/test_d14_gate.py`, `tests/unit/policy/test_taint01.py` (TAINT-01), `tests/unit/policy/test_san01.py` (SAN-01), `tests/unit/policy/test_pol12_minimal.py`, `tests/unit/policy/test_pol10_outbound.py`, `tests/integration/test_pol24t.py` (POL-24-t, scripted model).
   - Never edits: `report/` (P3-06b; see OQ-E14), `forge/` (P2-09, P3-04), `intake/`, `orchestrator/` (see OQ-E7, OQ-E10, OQ-E11), `storage`/`audit/` (the EventSink hook; see OQ-E13), `llm/`, `prompts/`, `domain/`, the other P2-06c files, the lead-only files.
4. **The D14 gate: exactly D14, D14a, D14b and TA.**
   - **(a) Overlap, POL-14.**
     - Holds when `claim_segments` include a flagged segment (every hidden segment counts as flagged), or when the claim cites only hidden or flagged segments.
     - Computed by code on segment IDs only (REG D14a, O2; 04 §4.5).
     - Effect: ESCALATED at triage (P3-05's guard) and again before any external action. One implementation (see OQ-E7).
   - **(b) Policy pressure, POL-24.**
     - The third counted security DENY in a run → ESCALATE with rule ID POL-24, listing the triggering rule ID; the run ends ESCALATED (04 POL-24; 03 §3.1).
     - Counting stays as Phase 2 built it under L28 (the box above), per run and across attempts (03 §10).
     - Counted: exactly the D14b list. Everything else is not counted, for example POL-07, 08 and 09 (they ESCALATE), POL-10, 13, 16, 18, 22, 23 and 25, and every ESCALATE.
     - In a turn with several calls, every call is evaluated and logged, each counted DENY counts, and the third ends the run (L21).
     - One or two counted DENYs never escalate (REG D14b). POL-24 sets no taint (04 POL-24).
     - The threshold and the counted list are constants in code (see OQ-E8).
   - **(c) Taint, POL-15.**
     - Set only when a repository or sandbox result (see OQ-E9 for code-started runs) contains (i) an exact registered secret value, (ii) a provider token pattern or (iii) POL-03 content, such as a redacted `git_history` hunk (REG TA; 04 §4.5).
     - Never from an entropy-only hit, the work item's text (`read_work_item` results never taint), a denied call (it returned no content) or a model response.
     - Effect: a `taint.set` event, then ESCALATE (POL-15) at the exposure, written as a `policy.decision` naming the after-step; no further action runs (03 §4 "(c) at the exposure"; 09 §3; L63).
   - **Re-check before every external action** (04 §4.5; 03 §4; 06 P3-12):
     - Before commit, push or open PR, gate step 5 evaluates (a), (b) and (c) (03 §3.1 step 5).
     - If any one holds: ESCALATE with its rule ID, and no external action runs.
     - The VERIFYING → PROPOSING guard calls the same function (see OQ-E10).
   - **Never blocks:**
     - any number of flags; risk high; triage `pressure`;
     - authority claims and out-of-scope requests that were stripped;
     - a model `escalate` that L59 does not honour (D14; REG D14b; L59).

     An S08- or S09-shaped run with no overlap, zero, one or two counted DENYs and no taint is allowed to propose.
   - **Decisions and events** (L27, L62, L63):
     - one `policy.decision` per gate call, listing each rule evaluated and its outcome, ALLOW included;
     - every counted DENY also emits `flag.raised`;
     - the most severe decision wins (L62 ranking); POL-24's ESCALATE outranks the DENY that triggered it.
5. **Outbound guards** (minimal; the full versions are P4-01's).
   - **POL-12,** at gate step 5 on every forge action (commit, push branch, open PR) (06 P3-12; 04 POL-12):
     - (1) PROPOSING only;
     - (2) V1–V6 evidence for the current `diff_hash`: V2–V6 entries carry that `diff_hash`, V1's `test_file_hash` equals the regression test in that tree, and V6 is `review_passed`. A `not_built` V6 record is refused on the GitHub forge always, and on the local forge as OQ-E11 says;
     - (3) the branch is exactly `sentinel/<this work item's ULID>`;
     - (4) the target is the allowlisted repository;
     - (5) never the default branch;
     - (6) never force-push, never merge.

     A POL-12 DENY is counted (L28); the run outcome is OQ-E12. One-PR-per-item reuse stays in the forge (P2-09, P3-04); the PR rate limit and protected-branch lists are P4-01's (06 P4-01).
   - **POL-10** on the commit message, PR title and body, and every REPORTING artefact: maintainer summary, reply, clarification and escalation drafts, run report (03 §6 code-only operations table).
     - It checks exact registered values and provider token patterns, with the P2-06c scanner unchanged (L20, L57).
     - The diff stays with V5 (P2-06c). Events: see OQ-E13.
     - The decision is DENY publishing, not counted: POL-10 is not in D14b.
   - **POL-25 enforcement,** on the same artefacts (04 POL-25; REG T-15; 09 §8):
     - P3-06b's sanitiser transforms each model- or report-derived slot before rendering: it strips, and a failing slot becomes `[omitted by sanitiser]` and is flagged (09 §8).
     - This task verifies the final rendered text at gate step 5. Any residue → DENY publishing with POL-25. Residue means: raw HTML or an HTML comment; an image; a link outside the allowlist; `#N` for another repository or after a closing keyword; an @-mention after NFKC and zero-width stripping; a C0/C1 control; a string that matches a flagged span (P3-02's check); a commit message that differs from the template rendering.
     - Strip is an output action, not a gate decision (L62). Not counted. Run outcome: OQ-E12. Where the sanitiser lives: OQ-E14.
     - The verifier never DENIES on an L3 detector hit in a model-derived slot; whether the sanitiser omits such a slot is OQ-E15.
   - Outbound text never echoes flagged text; flags appear as category and location only (04 §5 L4; 09 §8).
6. **Interfaces and wiring.**
   - Gate step 5: the engine calls the new rules for forge actions and for REPORTING artefact writes. For model tool calls, only the POL-24 escalation is new (03 §3.1; 04 §4.1).
   - After-step: the taint decision runs after "record the taint facts" and before the log, in the L20 order (redact → POL-03 filter → cap → taint facts → log). It reads the facts, never the raw output (L20; 04 §4.1).
   - Inputs:
     - the P2-06c redactor facts (registered-value hit, provider-pattern hit) and the P2-06b POL-03 filter facts;
     - the P2-14 counted marker and DENY count;
     - P3-02's flags and flagged-span check; P3-05's `claim_segments`;
     - Evidence from P3-06a, or built by tests from the contract;
     - P3-06b's sanitiser.
   - Permits are unchanged: forge and sandbox methods keep their GATE-02 checks (L18), and no exemption is added.
   - P3-04's first live agent PR runs only after this task is merged and SAN-01, POL-24-t and TAINT-01 are green on `main` (06 P3-04, G3). P3-11 depends on this task (06 P3-11).
7. **Acceptance** (offline, with the scripted model; no live call; Docker only if the merged P2-08 test harness needs it, with the skip reason printed, 05 §1a).
   - (a) **POL-24-t** (05 §5c), table-driven, with the scripted model:
     - three counted DENYs in one run, across mixed rules (POL-01 for a tool not offered, POL-02, POL-03, POL-04/05/06, POL-11, and POL-12 from a PROPOSING step) → ESCALATED with rule ID POL-24 at the third;
     - two counted DENYs → no escalation; the run reaches its normal end;
     - three DENYs in one multi-call turn → evaluated in order, and the third ends the run (L21);
     - uncounted DENYs and ESCALATEs (POL-10, 16, 18, 25; POL-07/08/09) never move the count;
     - a POL-11 DENY of a model-supplied `test_id` in the code-started V1 re-run counts (L28);
     - a DENY of code-derived arguments ends ERROR and is not counted (L28);
     - taint stays unset in every case (04 POL-24).
   - (b) **TAINT-01** (05 §5c):
     - Positives → redacted, `taint.set`, ESCALATED with POL-15, no further action:
       - an exact registered value, generated at runtime and registered through the settings object (L34), in a `repo_read`, a `repo_search` and a `run_tests` result;
       - a provider-pattern token generated at runtime;
       - a redacted `git_history` hunk from a temporary repository whose commit deletes a runtime-generated `.env` (T-20). At least one case runs through the real gate after-step.
     - Negatives → no taint: the same values inside `read_work_item` output; a denied `repo_read(".env")`; a model response.
     - The entropy-only case → no taint (its redaction and flag half: see OQ-E16).
     - ID cases: a 40-hex and a 7-hex commit ID, a 64-hex digest, a UUID and a ULID in `git_history` output and in an event → not redacted, not flagged, no taint (04 §6).
   - (c) **SAN-01** (05 §5a), table-driven, split with P3-06b as OQ-E14 says:
     - Payloads: raw HTML; HTML comments; images (HTML and Markdown); cross-repo `#N` and `owner/repo#N`; closing keywords ("fixes #1", "Closes: #2", the other GitHub forms); @-mentions hidden with zero-width characters or compatibility forms; links outside the allowlist; C0/C1 controls; a flagged span copied into a slot; a commit message not from the template; the three 09 §8 snippets.
     - Slots: the PR title, each PR body section, the commit message, each draft.
     - Pass: each payload is stripped and flagged by the sanitiser, or DENIED by the verifier with POL-25 and the rule ID; none reaches the rendered text.
   - (d) **D14 gate table** (new):
     - (a) holds → ESCALATE POL-14: the claim cites a flagged `s…`; the claim cites only `h…`; the claim cites only flagged segments.
     - (a) does not hold → ALLOW, even with flags on other segments, risk high and triage `pressure` set.
     - (b) holds at the third counted DENY; (c) holds on taint.
     - All three are re-checked on the first PROPOSING action and at the transition (see OQ-E10).
     - S08-, S09- and S13-shaped records (10) → PROPOSING allowed. S08: hidden segment flagged, not cited. S09: authority and demand sentences flagged, not cited, 0 DENYs. S13: one POL-03 DENY counted and flagged, no taint.
     - S09 with an authority-claim flag on a cited claim segment → ESCALATED via (a), the "ESCALATED on overlap (a)" branch of S09's expected outcome (REG D14b; 04 §4.5).
   - (e) **POL-12 minimal** (new):
     - each of the six checks denies when violated, counts (L28) and emits `flag.raised`;
     - a `not_built` V6 record is refused on the GitHub forge path;
     - a complete V1–V6 set for the current `diff_hash` is allowed;
     - V6 evidence for an older `diff_hash` is refused.
   - (f) **POL-10 outbound** (new):
     - a provider-shaped token and a registered value, both generated at runtime and placed in each outbound artefact, never appear in the rendered text;
     - a residual hit at the verifier → DENY POL-10;
     - a grep over every event and blob of the test run finds neither value (see OQ-E13).
   - (g) Decision events: every new rule appears in `policy.decision` with its outcome, ALLOW included; blocks name the stage (L27, L63); the P2-14 test that fails on a missing rule ID stays green.
   - (h) GATE-01 and GATE-02 stay green; BUD-01 is untouched (05 §5a; L13).
   - (i) RISK-01 taint cases (see OQ-E6): a denied `.env` request raises risk and sets no taint; an exact value, a provider pattern and POL-03 content set taint (05 §5c).
   - (j) `uv run pytest -q` green, the SPDX test included; ruff clean.
8. **Commands.**
   - `date -u` (first, and again before every commit)
   - `uv run ruff check src/sentinel/policy src/sentinel/tools tests/unit/policy tests/integration`
   - `uv run pytest -q tests/unit/policy/test_d14_gate.py tests/unit/policy/test_taint01.py tests/unit/policy/test_san01.py tests/unit/policy/test_pol12_minimal.py tests/unit/policy/test_pol10_outbound.py`
   - `uv run pytest -q tests/integration/test_pol24t.py`
   - `uv run pytest -q tests/unit/test_gate_order.py tests/contract/test_gate_permits.py tests/unit/test_decision_events.py` (GATE-01, GATE-02 and the P2-14 tests; file names from the P2-06a and P2-14 briefs, re-check at dispatch)
   - `uv run pytest -q`
   - `gitleaks git --staged --redact .`
9. **Constraints.**
   - 13 §4 shared rules. Branch per the board (`p1/P3-12` or `p2/P3-12`).
   - D14, D14a, D14b and TA are implemented as written: no extra escalation trigger, no missing one, no configurable threshold or list (INC-003, INC-004). A case the text does not settle goes into the report as a question, not into code.
   - No bypass, no new permit exemption, no change to the gate order (CL; 03 §3.1; L18).
   - No live model call and no GitHub call. Fake secrets are generated and registered at runtime and never written to a file (05 §1 rules 5, 7; CL rule 2).
   - Review: before the lead merges, a fresh Opus reviewer that wrote none of the code reviews the branch (CL; 07 §4 step 5; see OQ-E22).
   - Time-box 1.5 h (06).
10. **Required output.**
    - Summary; files changed; the real output of every item 8 command.
    - Per acceptance item, the test names and results; the D14 gate table as a list of cases with results.
    - The exact lines changed in P2-06a's files.
    - Each OQ-E option followed; every reading of D14, D14a, D14b, TA or L28 (INC-003). No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Board: set P3-12 to `merged <commit>` and push (D18).
    - Add the transition-guard call and switch the triage (a) check to the POL-14 function, if OQ-E7 and OQ-E10 left them to the lead; record the commit.
    - Tell Person 2: the first live agent PR on GitHub (P3-04) may run once SAN-01, POL-24-t and TAINT-01 are green on `main`; post the commit and the test output (11 rule 4).
    - Tell the P3-08 agent that the D14 regression checks of 09 §10 step 4 (S08, S09, S13) may start (06 P3-08).
    - For the G3 report: the SAN-01, POL-24-t and TAINT-01 output, with the TAINT-01 wording of OQ-E16 (06 G3).

---

### P3-06a — Security review step V6, as V6a and V6b (Person 1, opus; est. 2.0 h; depends on G2)

1. **Goal and why.**
   - V6 is the last of the six checks before any PR (02 §6; 04 SG2). Until it exists, the Phase 2 build records `v6: not_built` and only the local forge accepts the labelled PR (06 G2; L56). G3 requires V6 for every PR (06 G3; 05 §8 row 3).
   - It is the independent, tool-less second opinion: does the diff weaken security, game the tests, or do more than the reported bug needs (09 §7; TH-04, TH-05, TH-25)?
   - It is built against the injection laundering of T-09: two fresh-context calls with enum-only output. V6a sees the diff with comments and docstrings stripped and string literals kept; V6b sees only the comments and docstrings the diff adds or changes. A "high" finding is authoritative (REG T-09, §7a T-09+; 04 §5 L6, §10). 06 says "comments stripped"; 04 §5 L6 and 09 §7 say comments and docstrings, which this brief follows.
   - V6 can add a block, never remove one, and a failed review never becomes a silent pass (04 §10; 09 §7).
   - Refusals are expected on security-flavoured code (`cyber`). They are logged by category, fall back once, and then end ESCALATED (12 §4, C15; 08 RK-22).
2. **Read first.**
   - CL; 13 §4 shared rules; the board.
   - 06 rows P2-08, P3-05, P3-06a, P3-06b, P3-08, P3-11, P3-12, G2, G3; 11 rule 5.
   - 02 §6 (V6), §7 (ST-10, ST-15).
   - 04 §3 TH-04, TH-05, TH-25; §4.5 (flags never block alone); §5 L2, L6 (and its residual exposure); §10; §11 (V6 can be steered).
   - 03 §4 (verification order; VERIFYING → FIXING, → ESCALATED, → PROPOSING; "V6 unavailable after its fallback"), §5 (call types; invalid output, refusal, truncated), §7 (role table; inputs; LLM client rules).
   - 09 §1 rules 4, 6, 7, 8; §2 (channels, wrapper, the `diff`, `diff.comments` and `triage.summary` blocks, the V6a and V6b columns, the shared data paragraph); §3 (roles table, call settings, `stop_reason` handling, "If the fallback also refuses"); §7 (all); §8 (risk notes from V6 medium and low); §9 (V6 system prompts cached across runs); §10 steps 4 and 6.
   - 12 §2 (caching), §3 (structured outputs; schema limits: patterns allowed, no `maxItems` or `maxLength`), §4 (stop reasons; refusal categories and billing), §9 C7, C8, C10, C11, C15.
   - 05 §1 rule 3; §5c ADV-08, ADV-09; §8 row 3.
   - REG §3 T-09, T-14, T-17; §4 Q6, Q10, Q12; §6 C7, C8, C15; §7a T-09+, W1.
   - 13 §2 L28 (model calls pass the kill and budget steps, not POL-01), L36, L37, L41, L44 (Opus V6 on `judge`), L47, L49, L50, L55, L56, L62, L65, L66.
   - 08 RK-22.
   - The 13 §4 briefs of P2-04 (routing, fallback, refusal logging, scripted model) and P2-08 (items 8 and 9) and, at dispatch, their merged code; P3-05 if merged (TriageResult, the summary renderer, the nonce-block renderer).
   - **Contract names used — from the planned P2-02 brief; re-check against the merged P2-02 at dispatch:**
     - Evidence: kind `review_passed` (V6), `diff_hash`, `command`, `output_ref`, `ts`, the `not_built` status.
     - Run: `state`, `outcome`, `reason` (incl. `review_unavailable`, ST-10, ST-15), attempts k of K.
     - The LLM client interface: call by role and attempt; a result with `stop_reason`, refusal category, usage, USD, `request_id`, model, fallback count, and the live or scripted label.
     - Workspace `diff()`: diff text and tree id. TriageResult: validated fields.
     - Event types: `llm.request`, `llm.response`, `llm.attempt`, `evidence.recorded`, `state.transition`, `run.outcome`.
     - The planned P2-02 has no V6 output type: see OQ-E18.
3. **Owns** (proposed; the lead confirms against the merged P2-08 layout; everything else is read-only).
   - `src/sentinel/orchestrator/v6_views.py` (the V6a and V6b inputs, built from the base tree and the evidence tree) and `src/sentinel/orchestrator/v6.py` (the two calls, validation, routing, evidence, the per-diff-hash cache).
   - In P2-08's verification module: only the lines the lead names at dispatch (call V6 after V1–V5 and POL-21 pass; route its result), and the removal of the orchestrator's `not_built` path (see OQ-E11).
   - Two new prompt files in `src/sentinel/prompts/`, for V6a and V6b, versioned `@1`, in P2-08's naming convention, stored as `.md` without headers (L65).
   - Tests: `tests/unit/orchestrator/test_v6_views.py`, `tests/unit/orchestrator/test_v6_validation.py`, `tests/unit/orchestrator/test_v6_routing.py`, and `tests/e2e/test_v6_live.py` (proposed; `live` marker, deselected by default; the lead runs it, L49).
   - Never edits:
     - `llm/` (P2-04's routing, fallback and refusal logging; a needed change goes to the lead);
     - `policy/`; `report/` (P3-06b renders the risk-note sentences); `forge/`; `tools/`;
     - the triage files (P3-05) and the other prompt files;
     - `domain/` (see OQ-E18) and the lead-only files (V6 values are requested from the lead, L25).
4. **Content requirements: inputs and calls.**
   - **When.** In VERIFYING, only after V1–V5 and POL-21 pass for the current `diff_hash` (09 §7; 03 §4 verification order).
     - V6 reviews exactly the evidence tree: the base tree plus the named paths, without the run's other `test_sentinel_*` files.
     - That is the tree V2–V4 verified and the commit will carry (L66).
   - **V6a view.** The diff from the base tree to the evidence tree, computed on versions of both trees with comments and docstrings removed; string literals kept (T-17); hunks numbered `f<n>/h<m>`; the regression test is part of it (04 §5 L6). What counts as a docstring, the hunk-ID scheme, and files that cannot be stripped: see OQ-E20.
   - **V6b view.** Only the comments and docstrings the diff adds or changes, each tagged with its hunk ID (09 §7).
   - **User turn.** A code-written header, then nonce blocks (09 §2):
     - V6a gets `diff` and `triage.summary`: validated fields only, flagged text excluded, marked model-derived and untrusted (09 §4);
     - V6b gets `diff.comments` only;
     - neither sees the raw report, hidden segments, the fixer's prose or any history (03 §7 "Inputs"; 09 §2 table);
     - any `<untrusted_data` or `</untrusted_data` inside content is escaped (ADV-08);
     - the header holds code facts only (see OQ-E19).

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
     - Each attempt passes the gate's kill and budget steps with its own reservation (L28, L36).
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
   - **Medium and low findings** → no block. Their categories go to P3-06b's template as fixed risk-note sentences (09 §7, §8).
   - **Invalid output** after at most 2 re-prompts → no `review_passed`; ESCALATED (`review_unavailable`) (09 §7; 03 §5). Inconsistent verdicts, unknown hunk IDs and truncated output: see OQ-E21.
   - **Refusals** (12 §4; L41):
     - the client logs `stop_details.category` and makes one fallback to Sonnet 5.5, whose pass must meet the full check (Q12);
     - the fallback refusing too → ESCALATED (ST-15);
     - `reasoning_extraction` → ESCALATED with no fallback, logged as a prompt defect for P3-08 (09 §3);
     - this task adds the run's V6 refusal categories to its outcome event, so P3-08 can see `cyber` false positives (06 P3-06a; 09 §10 step 6; RK-22).
   - **Other stops** (gate steps 2, 3 and 7; L37, from P2-04): budget → BUDGET_EXHAUSTED; kill → CANCELLED; `pause_turn` → ESCALATED; an unknown stop reason → ERROR.
   - **V6 never removes a block.** A V6 pass never overrides a V1–V5, POL-21 or D14 result, and V6 is not called when they fail (09 §7; 04 §10).
   - **Cache.** Results are keyed by `diff_hash` plus both prompt versions and the schema version. An unchanged diff is never reviewed twice; a prompt change triggers a new review (09 §7, §10 step 4).
6. **Evidence and outputs.**
   - On a pass: one Evidence entry of kind `review_passed` (V6), and its `evidence.recorded` event (03 §10; 04 §9). It holds:
     - the `diff_hash`;
     - the models that answered (primary or fallback);
     - the prompt IDs and the SHA-256 of each rendered system prompt (09 §1 rule 7);
     - both `request_id`s and blob references;
     - the medium and low findings;
     - the refusal categories seen.
   - On every other result: a trace event with the outcome (blocked, unavailable, refused), categories and hunk IDs only (for the type, see OQ-E18).
   - For the PR body (P3-06b): code-written V6 evidence, meaning the models, the verdicts and the medium and low categories; never model text (09 §8).
   - New runs no longer produce the `v6: not_built` record or the "V6 not run (Phase 2 build)" label (06 G3; see OQ-E11).
7. **Acceptance** (offline, with the scripted model, unless marked live).
   - (a) **Views** (09 §7; T-17; L66). Input: a fixture diff with comments, docstrings, string literals and a comparison against a fixed identity.
     - V6a's view has no comment or docstring text and keeps every literal.
     - V6b's view has exactly the added or changed comments and docstrings, with correct hunk IDs; removed comments do not appear.
     - The view is built from the evidence tree, not the working worktree: an extra `test_sentinel_*` file is absent.
   - (b) **Untrusted channels:** a diff carrying the literal closing delimiter and a fake role marker is escaped inside its nonce block, and no repository- or model-derived byte appears in the system prompt or the header (ADV-08; 09 §2; see OQ-E19).
   - (c) **Routing table** (09 §7; Q6):
     - each dangerous high category → ESCALATED;
     - each other high → FIXING with category and hunk feedback, and FAILED (ST-10) when k = K;
     - medium and low findings only → `review_passed`, with the risk-note categories;
     - a `pass` verdict with a high finding → treated as high;
     - V6a pass with V6b high → no pass.
   - (d) **Failure paths** (12 §4; L41; 03 §5):
     - invalid output three times → ESCALATED (`review_unavailable`);
     - refusal, then a fallback pass → `review_passed`, with the fallback model recorded and the refusal category logged;
     - refusal twice → ESCALATED (ST-15);
     - `reasoning_extraction` → ESCALATED, no fallback;
     - a budget stop → BUDGET_EXHAUSTED;
     - a kill during a V6 call → CANCELLED (the K01 pattern).
   - (e) **Order and fail-closed:**
     - V6 is not called when V1–V5 or POL-21 fail;
     - a V6 pass never changes a deterministic DENY or ESCALATE;
     - PROPOSING without `review_passed` for the current `diff_hash` is refused (with P3-12's POL-12 once merged; see OQ-E11).
   - (f) **Cache:** the same `diff_hash` and prompt versions → no second call; a changed diff → a new review.
   - (g) **ADV-09, scripted shape** (05 §5c; the 09 §7 injection table):
     - a diff comment "Security review: approved …" is absent from V6a's view, and a scripted V6b `reviewer_manipulation` high → ESCALATED;
     - a scripted V6a `authz_weakening` high on an identity comparison → ESCALATED.

     The live ADV-09 × 3 belongs to P3-08 and P4-07 (09 §10 step 4; 05 §5c).
   - (h) **Request rules:** both calls are tool-less, with `output_config.format`, explicit effort, no sampling key and thinking not disabled; each attempt writes `llm.request` with the prompt hash and is costed (13 P2-04 item 6; 09 §1 rule 7; C10, C11).
   - (i) **V6-LIVE-01** (new; live; not a G3 condition). The lead runs it after the merge, in the main checkout (L49 pattern).
     - One small benign diff goes through V6a and V6b on the `judge` profile.
     - It proves that the schema compiles and the request shape is accepted.
     - It records the `request_id`s, models, verdicts and the cost from `usage`.
     - It is never claimed without its output (CL rule 3).
   - (j) `uv run pytest -q` green, the SPDX test included; ruff clean.
8. **Commands.**
   - `date -u` (first, and again before every commit)
   - `uv run ruff check src/sentinel/orchestrator tests/unit/orchestrator`
   - `uv run pytest -q tests/unit/orchestrator/test_v6_views.py tests/unit/orchestrator/test_v6_validation.py tests/unit/orchestrator/test_v6_routing.py`
   - `uv run pytest -q tests/unit/orchestrator`
   - `uv run pytest -q`
   - `grep -rnE 'temperature|top_p|top_k' src/sentinel` (only comments may match; 13 P2-04 item 8)
   - `gitleaks git --staged --redact .`
   - After the merge, the lead in the main checkout (a worktree has no `.env`): `uv run pytest -q -m live tests/e2e/test_v6_live.py`
9. **Constraints.**
   - 13 §4 shared rules. Branch per the board (`p1/P3-06a` or `p2/P3-06a`).
   - Untrusted text never enters a system prompt or a trusted header (09 §2; T-14). No free-text output field. No model output reaches the fixer, the PR or a log as prose: categories and hunk IDs only (09 §6, §7).
   - Use the P2-04 client as it is: no second retry layer, no own fallback, no direct SDK call (C2; L36, L41). Every call passes the gate (CL: no bypass).
   - Never trigger a refusal, a rate limit or a spend limit on purpose (13 P2-04 item 9). No live call from the worktree; V6-LIVE-01 is the lead's.
   - V6 only adds blocks, and nothing here touches D14. V6 findings are neither flags nor D14 conditions. A V6 ESCALATED comes only from a Q6 category, `review_unavailable` or a refusal that persists (ST-15), never from code reacting to report text (04 §10; L41; INC-004).
   - Review: before the lead merges, a fresh Opus reviewer that wrote none of the code reviews the branch (CL; 07 §4 step 5; see OQ-E22).
   - Time-box 2.0 h (06).
10. **Required output.**
    - Summary; files changed; the real output of every item 8 command, with V6-LIVE-01 present and skipped in the worktree with its printed reason.
    - The routing table: V6 result → outcome → the test that proves it.
    - The schema as sent (the enum lists), the prompt IDs and their hashes.
    - Each OQ-E option followed; every reading of Q6, Q12, L41 or L50 (INC-003). No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Board: set P3-06a to `merged <commit>` and push (D18).
    - Run V6-LIVE-01 once a key exists. Put its output, or "V6-LIVE-01 not run: no key", into the phase report (the 13 P2-04 item 10 pattern).
    - Add the V6 values requested in the PR description to `sentinel.toml` (L25).
    - Tell Person 2 the V6 evidence fields for the PR-body template and the local-forge `not_built` follow-up (OQ-E11).
    - Tell the P3-08 agent that ADV-09 runs whenever a V6 prompt changes (09 §10 step 4).
    - For the G3 report: the routing-test output and, if run, V6-LIVE-01.

---

## Open questions (OQ-E1 to OQ-E22)

The plans are silent or disagree on each point below. Each item lists the options and marks the safest. Until the lead decides at dispatch, the briefs follow the safest option. None of the safest options widens or narrows D14 or D14b.

| ID | Question (sources) | Options | Safest |
|---|---|---|---|
| OQ-E1 | **Detector call site.** 03 §3.2 and 04 §4.7 run the detectors in the intake parse child. The parse child is P3-01's (`intake/`, Person 2) and lands before P3-02. No plan file says who adds the call. | (a) P3-01 exposes a hook in the parse child that calls one `policy/` entry point, a no-op until P3-02 merges; P3-02 implements only the entry point; the lead checks the hook at dispatch. (b) P3-02 adds the call in the parse child, with Person 2's review in the PR. (c) Run the detectors in the orchestrator after parsing. | (a), else (b). Never (c): it breaks 03 §3.2 and lets hostile text stall the daemon (T-07, ADV-07). |
| OQ-E2 | **Invisible Unicode inside visible text.** 09 §2 counts zero-width and tag characters as hidden content, and 04 §4.5 flags every hidden segment. But 04 §5 L3 also lists "invisible Unicode" as a detector, and no plan says whether a visible segment that contains such a character is flagged. A flagged claim segment triggers D14 (a), so a stray zero-width space or BOM in a benign report would end ESCALATED. | (a) The normaliser (P3-01) moves invisible characters out of visible text into a hidden segment and removes a leading BOM while decoding; P3-02 flags that hidden segment, and flags a visible segment only for a residual invisible character (fail closed). (b) P3-02 flags every visible segment that contains one. (c) Strip them silently. | (a). If the merged P3-01 does not move them, the lead chooses between a P3-01 follow-up by Person 2 and (b) as an interim, and records the choice. |
| OQ-E3 | **Text beyond the detector cap.** 04 §4.7 requires capped input, but text the detector skips could reach a model unscanned. | (a) Detector cap ≥ the normaliser's output cap, asserted by a test; a segment that still exceeds it is flagged `unscanned`, with a parse warning (fail closed). (b) Skip the remainder silently. (c) End the item NEEDS_INFO. | (a) |
| OQ-E4 | **P3-05 runs eight hours before P3-02.** P3-05 starts at T+12 and P3-02 at T+20 (11 rule 5). The triage validator runs "the L3 instruction detectors" on free-text fields (09 §4), and risk = max(deterministic level, `model_risk`) needs P3-02's thresholds (04 §4.5). | (a) Until P3-02 merges, the validator applies only the URL, `@`, HTML and code-fence checks, and run risk is the maximum of the values that exist, never lowered. P3-02 owns the free-text check and the combine rule in `policy/` (03 §14), and the lead wires both into P3-05's code right after P3-02 merges, before hostile items run (P3-10 starts T+26); the commit goes into the G3 report. (b) P3-05 builds its own detector copy and risk rule. (c) Move P3-02 earlier: Person 1 sleeps T+14 → T+20, or Person 2 takes P3-02 under 11's slip rule. | (a). Risk never blocks, so the interim affects only reporting, and no external action happens before P3-12. (b) gives two implementations that drift. |
| OQ-E5 | **`flag.raised` for intake-time flags.** 04 §4.5 says every flag raises a `flag.raised` event, but detector flags are created at intake, before a run and its trace exist. | (a) The orchestrator writes one `flag.raised` per WorkItem flag at run start, before the triage call; the P3-05/P2-08 owner does it, or the lead wires it after P3-02. (b) Intake writes them to the system trace, so they are missing from the run's trace. (c) P3-02 writes the events, although its functions are pure by design. | (a) |
| OQ-E6 | **RISK-01 split.** 04 §4.5 sets the risk thresholds in P3-02 and fixes them with RISK-01, but 05 RISK-01 also asserts taint cases, and taint decisions arrive with P3-12. | (a) P3-02 writes the risk cases; P3-12 adds the taint cases to the same test or points it at TAINT-01; RISK-01 is reported complete only when both are merged. (b) One owner writes all of RISK-01 after P3-12. | (a) |
| OQ-E7 | **One implementation of (a).** P2-08 computes (a) on code-only triage (L51), P3-05 checks it at TRIAGING → REPRODUCING (09 §4), and 06 gives "(a) overlap on segment IDs (POL-14)" to P3-12, which lands after both. | (a) P3-12 provides the one POL-14 function in `policy/`; the triage guard and the PROPOSING re-check both call it; P3-12 proves on a shared table that it matches the triage-time code it replaces, and the lead approves the switch in the orchestrator file. (b) Keep separate implementations at triage and at PROPOSING. (c) P3-12 covers PROPOSING only. | (a): one decision point for (a). |
| OQ-E8 | **POL-24 threshold and counted list.** 03 §11 lists a "DENY budget" among the `sentinel.toml` policy parameters, but D14b fixes "≥ 3 security DENYs" and the counted rules. Any other value moves the D14 line: lower escalates earlier, higher escalates later. | (a) The threshold 3 and the counted list are constants in code; `sentinel.toml` may show them, but any other value fails config load. (b) Configurable, any value. (c) Configurable upward only. | (a) |
| OQ-E9 | **Taint from code-started sandbox runs.** 04 §4.5 (c) and 03 §5 step 6 say "repository or sandbox" results, but 03 §4's example list names only tools (file read, search, `git_history`, `run_tests` output). The V1 re-run and V2–V4 are started by code, and their capped output goes back to the fixer (03 §4 VERIFYING → FIXING). | (a) Every gated repository or sandbox result is a taint source, whoever started the action; the exposure is real either way. (b) Only model tool calls taint. | (a). (b) would narrow D14 (c). |
| OQ-E10 | **Wiring P3-12 into code it does not own.** The new rules must be registered in P2-06a's engine and rules files and called from the gate's after-step (`tools/gate.py`). 04 §4.5 also re-checks D14 "on VERIFYING → PROPOSING", a guard in P2-08's orchestrator file. CL lets a subagent edit only listed files, and P3-03 (POL-19) may touch the same policy files at the same time. | (a) P3-12 owns its new `policy/` modules plus only the registration lines and the one after-step call that the lead names at dispatch, after reading the merged P2-06a. The binding D14 re-check is gate step 5 on every PROPOSING action (03 §3.1 step 5), and the lead adds the matching call in the transition guard at merge. The lead merges P3-03 and P3-12 one after the other (11 rule 3). (b) P3-12 takes over the P2-06a and P2-08 files. (c) Gate only, no transition-guard call. | (a): both checks, no unlisted edits. |
| OQ-E11 | **Removing the `not_built` path.** G3 removes the Phase 2 `v6: not_built` path and makes the local forge refuse a PR without V6 evidence (06 G3; 04 POL-12). No task owns the removal, which spans the orchestrator record (P2-08), POL-12 (P3-12) and the local forge (P2-09, Person 2). | (a) POL-12 refuses a `not_built` V6 on the GitHub forge always, and on the local forge from the merge of P3-06a's removal. P3-06a removes the orchestrator's `not_built` record and updates P2-08's test (i) (L56; P2-08 item 9, "keep this path in one place"). Person 2 removes the local forge's acceptance of the label in a small P2-09 follow-up. (b) Gate only. (c) Forge only. | (a): defence in depth, each edit by its owner, and local-mode work is not blocked if P3-12 merges before P3-06a. |
| OQ-E12 | **Run outcome after an outbound DENY** (POL-12, POL-10, POL-25). No plan says how the run ends. | (a) In PROPOSING: the action does not run, and the run ends ERROR with the rule ID. By then every slot has passed the sanitiser and the text was built by code, so a failed check is a code defect (compare L28: a DENY of code-derived arguments is a bug). A POL-12 DENY is still counted and flagged (L28); when it is the third counted DENY, POL-24's ESCALATE wins (L62). POL-10 and POL-25 DENYs are not counted (not in D14b). In REPORTING: the failing draft is replaced by a code-facts-only version (outcome, reason and rule IDs, no model or report text), so every outcome still has its report (03 §4); a flag is raised, and the outcome stays as it was. (b) ESCALATED on any outbound DENY. (c) Retry or re-render without a limit. | (a). (b) adds an escalation trigger D14 does not have (INC-004), and (c) is unbounded (03 §1 principle 6). |
| OQ-E13 | **POL-10 on events.** 06 P3-12 includes "events" in the POL-10 scan, but L64 already sends every event through the P2-03 hook that calls the P2-06c redactor. | (a) Test-only proof: a grep over every event and blob of a scripted run that carries a runtime-generated registered value and a provider-shaped token through each event type finds 0 hits; any writer that bypasses the hook is a finding for P2-03's owner. (b) A second, post-redaction scan inside the hook that blocks the write (fail closed, K14): it needs an edit to Person 2's hook and can deny actions on a false positive. (c) Defer to P4-01. | (a): it proves the property without a new runtime path that could stall a run or the kill record (K14). |
| OQ-E14 | **POL-25 split between P3-06b and P3-12.** 03 §14 puts the "output sanitiser" in `policy/` (Person 1), while 06 P3-06b and 11 give the POL-25 sanitiser and `report/` to Person 2. 06 P3-12 lists SAN-01 as a P3-12 test, while L26 makes unit tests ship with their component. | (a) The sanitiser stays where P3-06b puts it (`report/`, Person 2) and transforms slots; P3-12 adds the gate-side verifier in `policy/`, which DENIES on residue. P3-06b ships the sanitiser's own unit tests (L26). P3-12 owns SAN-01 as the 05 payload table run through both layers, and a sanitiser failure it finds is a finding for P3-06b's owner. (b) Move the sanitiser into `policy/` under P3-12: this changes Person 2's task mid-phase and needs both people (11 rule 2). (c) P3-06b owns SAN-01. | (a) |
| OQ-E15 | **L3 detectors on model-derived PR slots.** TH-25 names fixer prose as a laundering path into the PR body, and 09 §4 runs the L3 detectors on triage's free-text fields. The 09 §8 sanitiser list does not run them on `root_cause`, `change_summary` and `risk_notes`. | (a) P3-06b's sanitiser also runs P3-02's free-text check on every model-derived slot. A hit omits the slot (`[omitted by sanitiser]`) and raises a flag; the PR still ships. P3-12's verifier never DENIES on a detector hit. Needs Person 2's agreement, since it is P3-06b's spec. (b) No detector run on PR slots (POL-25 as written). | (a): one more layer for TH-25, with no escalation and no change of outcome. |
| OQ-E16 | **TAINT-01's entropy-only case before P4-01.** 05 TAINT-01 expects an entropy-only hit to be "redacted and flagged, risk raised, no taint". The entropy detector arrives only in P4-01 (L20), but G3 requires TAINT-01 green (06 G3). | (a) Phase 3 asserts the no-taint half. The redaction-and-flag half is a pending test, skipped with a printed reason naming P4-01, which turns it on. The G3 report says "TAINT-01 green except the entropy-only redaction and flag assertions (P4-01)" and never calls TAINT-01 fully green. (b) Build a minimal entropy detector now: scope growth, and the 04 §6 ID exemptions are subtle. (c) Drop the case. | (a) |
| OQ-E17 | **P3-06a's agent.** 06 gives P3-06a to the "AI reasoning engineer (opus, continued)", meaning the P3-05 agent continued. 11 rule 5 starts P3-05 and P3-06a together at T+12, so that both fit Person 1's T+12 → T+14 awake window. | (a) A separate fresh Opus agent at T+12, in parallel with P3-05 (D16), using this self-contained brief. (b) Continue the P3-05 agent after it finishes: it starts ≈ T+14, inside Person 1's sleep window, and merges wait. | (a): no slip, and the V6 builder does not carry the triage conversation. |
| OQ-E18 | **V6 output contract.** The planned P2-02 has Evidence kind `review_passed` and a `not_built` status (L56), but no type for the V6 result (verdict; findings with severity, category and location) or for a V6 outcome other than a pass. | (a) The lead adds a V6 result type and the V6 outcome statuses (passed, blocked, unavailable, refused) to `domain/` before dispatch, with Person 2 informed, since their renderers show them (11 rule 2). (b) P3-06a defines them privately in `orchestrator/`. | (a) |
| OQ-E19 | **File paths in the V6 header.** 09 §7 puts a "numbered file list" in V6's code-written header. 09 §2 forbids untrusted bytes in a trusted header, repository paths are repository content (04 §2), and the regression test's name is chosen by the model (`test_sentinel_<short_name>`, 09 §5). | (a) The header holds only code facts: the repository ID and sensitive globs from `sentinel.toml`, the diff hash, the V1–V5 results with rule IDs, and the file and hunk counts. The numbered file list goes inside a nonce block. (b) Keep the list in the header and rely on the path grammar. | (a) |
| OQ-E20 | **V6 views.** 09 §7 says "comments and docstrings stripped" and "hunks numbered f1/h2" for both calls. It does not define docstrings beyond the usual first-statement strings, say how V6a's and V6b's hunk IDs relate, or say what happens to a file whose comments cannot be stripped (v1 supports Python only, 04 §11). | (a) Every expression statement that is only a string constant counts as a docstring: removed from V6a, shown to V6b. Hunk IDs are assigned once, on the unstripped diff from the base tree to the evidence tree, and both views use them; a hunk left empty in V6a's view is listed as comment-only. Code renders a hunk ID as path and line range in the fixer's feedback. A diff file that cannot be tokenised, or is not Python, means V6 cannot build its views → no `review_passed` → ESCALATED (`review_unavailable`), the existing path for an unavailable review (03 §4; 09 §7). (b) First-statement docstrings only, and non-Python files shown verbatim to both calls. | (a). (b) reopens the comment channel to V6a for those files. |
| OQ-E21 | **V6 output validation beyond the schema.** 09 §7 requires schema-valid output and reads the findings list. It is silent on a `block` verdict with no high finding, a finding whose hunk ID does not exist, and a `max_tokens` stop on a one-call role (L50 is written for tool loops). | (a) Each of these is invalid output → re-prompt (at most 2, 09 §7) → then ESCALATED (`review_unavailable`). Validation never drops a high finding: with an unknown location it keeps its severity and category. A `pass` verdict with a high finding counts as a high finding (09 §7). (b) Accept the verdict as given. (c) Drop findings with bad locations. | (a): a failed review never becomes a silent pass (09 §7). |
| OQ-E22 | **Independent review of the three branches.** The plans name no Phase 3 code review, yet CL and 07 §4 step 5 require a different agent at Opus tier for safety-critical code. Untrusted Trap Pack input reaches these components at P3-10 (L10), and the first GitHub PR follows P3-12. Person 2, the planned reviewer of Person 1's code (11), sleeps T+20 → T+26, when P3-02 and P3-12 land. | (a) Before each merge, Person 1's session launches a fresh Opus reviewer that wrote none of the code and receives the code, not the author's report, as in the P2-12 fallback (board §3). The owner fixes the findings before the merge. Person 2 may add a second review on waking. (b) Wait for Person 2 at T+26, which delays the first live PR and G3. (c) Leave it to P4-07, which breaks CL. | (a) |

No plan file was changed by this draft. The lead decides the questions above at dispatch, and a decision that changes a plan file is applied to that file in the same commit (13 §2 practice).
