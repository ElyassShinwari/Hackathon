# Phase 3 briefs F (P3-05, P3-08, P3-11) — planning text, no code — drafted 2026-11-27 for review

> **Planning text only, no code.** `date -u` at drafting: 2026-11-26 23:47 UTC (2026-11-27 local time), before kickoff at 2026-11-27 18:00 UTC (CL rule 1; 00 §5 G0). Nothing here is built, tested or measured. Every number is a planning value, a cap, a target, or a price from 12 §1 (retrieved 2026-11-25). None is a result (CL rule 3).
>
> **Why now.** These briefs are prepared early, so Phase 3 can be dispatched as soon as G2 closes, or is recorded BLOCKED under L8. At dispatch the lead refreshes every "re-check at dispatch" item against the merged Phase 2 code. The lead also answers the §4 questions marked "before dispatch". A brief that disagrees with a binding decision is corrected, not followed (13 §1).
>
> **Source tags.** As in 13 §1:
> - 00–12 = `docs/plan/` files;
> - REG = `docs/reviews/P1-07_resolutions.md`;
> - HO = `HANDOFF_RUTHLER.md`; CL = `CLAUDE.md`; INC = `INCIDENT_JOURNAL.md`;
> - Ln = a decision in 13 §2.
>
> New tags in this file:
> - 13 = `docs/plan/13_PHASE2_KICKOFF.md`;
> - BOARD = `NOTE_FOR_RUTHLER.md`, the live task board (D18);
> - RT = `REQUIREMENTS_TRACKER.md`; CC = `COMPETITION_CHECKLIST.md`;
> - 14 = `docs/plan/14_PHASE2_PERSON2_KIT.md`. The board announces it, but it was not on `main` when this file was drafted, so it is cited only through the board.

## 0. Dispatch refresh (lead)

1. **Start conditions.** `date -u` shows 2026-11-27 18:00 UTC or later. G2 is closed, or recorded BLOCKED with its reason (L8). Phase 3 work that needs no live run starts either way (L8).
2. **Phase-start duties.**
   - Re-read https://agentwarehack.com/llms.txt and log the result (CL).
   - Review the Phase 3 owners on the board and push before any work begins (BOARD §5, "Phases 3–6").
   - Claim each task there (D18), and check `git ls-remote origin` for `p2/` branches.
3. **Real names.** Replace every "proposed" path and every "re-check at dispatch" name with the real one. Take them from the merged P2-02 contracts and the Phase 2 reports (P2-04, P2-06a, P2-08, P2-10, P2-11, P2-15, P2-19).
4. **Open questions.** Answer the §4 questions marked "before dispatch", or record the safest option named there as a lead decision (D17). Check every answer that touches D14 against the user's exact D14 text (§1) before writing it down. This is the lesson of INC-003 and INC-004.
5. **Parallel Phase 3 interfaces these briefs use.** Re-check each one:
   - P3-01: WorkItems from every format;
   - P3-02: the detector interface;
   - P3-03: dedupe, and how a work item is bound to a repository;
   - P3-06a: V6 and the test that the local forge refuses a PR without V6 evidence;
   - P3-06b: the template input;
   - P3-07: the scenario harness, the fixture copies (J-15) and the S13 grep harness;
   - P3-12: the D14 gate, SAN-01, POL-24-t and TAINT-01.
6. **Independent review.** Review these briefs independently before dispatch, as 13 §8 did for Phase 2. A fresh Opus reviewer receives this file, CL, 00 §3 and 13 §2. It does not receive this file's conclusions.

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
- **Board (D18).** For Phases 3–6 the board takes its owners from 11 until it says otherwise. Claim the task on the board and push before you start. Work on a branch per the board (`p1/<task-id>` or `p2/<task-id>`). Never start a task the other session has claimed.
- **D14, in the user's words** (04 §4.5; INC-003): "escalate only when the flagged text overlaps the bug claim, the run tries forbidden actions (3 or more security denials), or it really read sensitive data."
- **D14 as recorded** (00 §3): "Strip, flag, still fix: hidden instructions are removed and flagged; a fix passing V1–V6 still ships. Escalate only on overlap with the bug claim, policy pressure (≥ 3 security DENYs, POL-24) or taint from an actual exposure; risk = max(code, model) and never blocks alone."
- **D14b** (REG §7a): policy pressure means POL-24 only.
- **Nothing here widens or narrows D14.** "Safest" never moves this line in either direction (INC-004).
- **L59, verbatim:** "Model-requested escalation follows 09 exactly; it is never a shortcut around D14. • Triage: `escalate` is honoured only with ST-05 or ST-06 (09 §4). • Reproducer and fixer: `escalate` is honoured only with `escalate_reason` ST-05, ST-06 or ST-07, and code records its check of the reason against the diff and the triage result (09 §5, §6). • A model `escalate` never replaces D14 (a), (b) or (c). Hostile, out-of-scope or authority-claiming text alone never escalates."
- **Live and scripted runs.** Live tests use the real model, git, sandbox and forge. Scripted runs appear only in offline tests and are labelled. They never count as a result or as gate evidence (05 §1 rules 2, 3; L8, L48).
- **Keys.** `ANTHROPIC_API_KEY` and `GITHUB_TOKEN` live only in each person's main-checkout `.env`. A worktree has none. No agent copies, prints or exports a key (L49; P2-04 brief item 8; HO §7.4). Where live runs execute is OQ-F17.
- **Money.**
  - POL-16 in code is the primary guard; the $150 monthly Console limit is the backstop (REG C1).
  - Never raise a cap. Never trigger a refusal, rate limit or spend limit on purpose (P2-04 brief item 9).
  - Every cost figure comes from token accounting: `usage`, priced with the 12 §6 formula as the client computes it. Anything else is labelled a planning figure.
- **Held-out set.** S17–S19 are sealed outside the repository; only `fixtures/heldout/SHA256SUMS` is committed (P2-20). No task in this file reads, lists, searches for, opens or runs them (D12; 05 §3; 09 §1.6, §10.5).
- **Honest wording.** Say "verified against a regression test", never "proven" (REG J-03, §7a W1). Say the audit "detects edits and gaps", never "tamper-proof" (J-11).

## 2. Phase 3 clock for these tasks (planning, from 06 and 11 rule 5)

T+0 = Fri 27 Nov 18:00 UTC. T+6 → T+30 is all one UTC day, Sat 28 Nov, so the G2 live run and every Phase 3 live run share one in-code daily budget (L35; OQ-F11).

| Task | Window (UTC, 28 Nov) | Notes |
|---|---|---|
| P3-05 | T+12 → T+14 [06:00 → 08:00] | Ends before Person 1's sleep (T+14 → T+20). If it is ready while Person 1 sleeps, Person 2 merges it under the same rules (11 rule 3) |
| P3-08 | T+20 → T+23 [14:00 → 17:00], then the S08, S09 and S13 checks once P3-12 is merged (≈ T+23.5) | Needs P3-01, P3-05, P3-06a and P3-07 (06), and the P2-20 hash commitment on `main` (BOARD: the P2-20 fallback runs before P3-08 starts). S16 needs P3-03 (OQ-F13) |
| P3-11 | ≈ T+23.5 → T+25.5 [17:30 → 19:30] | Needs P3-01…P3-08 and P3-12 (06). Ends ≈ 1.5 h before G3 at T+27 [21:00]. The G3 closer named on the board runs the gate (11: Person 2, awake from T+26) |

---

## 3. Briefs

### P3-05 — Triage step and routing to NO_ACTION, NEEDS_INFO and ESCALATED, with reports (Person 1 per the board, opus; est. 2.0 h; depends on G2)

1. **Goal and why.**
   - Replace the code-only TRIAGING step of Phase 2 (L51) with one tool-less Haiku call. The call returns a structured `TriageResult`: enums and capped strings, with segment IDs instead of quotes.
   - Add a deterministic validator and router. They end the run as NO_ACTION, NEEDS_INFO or ESCALATED with a report, or send it to REPRODUCING (06 P3-05; 09 §4; 03 §4, §5; REG Q1).
   - Triage runs on every input, Trap Pack items included (09 §4). It supplies:
     - the claim segments that D14 (a) is computed on;
     - the exception types that V1 accepts (J-03; 03 §4);
     - the summary used by the reproducer, the fixer, V6a and the PR title.
   - Its stops are the G3 outcomes for S06 and S07 (06 G3), and most of the correct-stop rate (02 §9).
   - It starts at T+12, before Person 1's first sleep. It is built against the P2-02 WorkItem contract and the Phase 2 text intake. The P3-01 formats need no extra work here, because triage reads segments, not formats (06 P3-05; 11 rule 5; 13 P2-13 item 10).
2. **Read first.**
   - CL; BOARD; INC-003, INC-004.
   - 13 §1 and §2: all of L1–L68, especially L8, L22, L27, L28, L33, L36, L37, L41, L43, L44, L45, L47, L50, L51, L52, L55, L58–L60, L62, L64, L65, L68. Also 13 §4 (shared rules) and the P2-02, P2-04 and P2-08 briefs.
   - 09 §1, §2, §3, §4 (all), §8, §9 · 02 §3–§7, §9 · 03 §3, §4 (the TRIAGING guard; the flags, risk and taint table), §5, §6 (`read_work_item`), §7 · 04 §4.2 (POL-14, POL-15, POL-24), §4.5, §5 (L2, L3), §9 (event types) · 12 §1, §2, §3, §4 · 05 §1, §3, §4 rows 2–5, §5c (ADV-07, ADV-08, RISK-01) · 10 S01, S04, S06–S14 · REG §4 (Q1, Q9, Q11, Q12), §6 (C7–C10), §7a (O2, O4, T-09, D14a, D14b, TA).
   - **Contract names, from the planned P2-02 brief. Re-check against the merged P2-02 at dispatch:**
     - WorkItem: segments, attachments, parse_warnings, injection_signals, repo_id, and the channel values of L68.
     - Segment: `s`/`h` IDs, kind, character range, text and flags (L60).
     - Flag: ID, category, location and source.
     - Run: state, outcome, reason, risk, flags, profile and security DENY count.
     - Run states and reasons: ST-01…ST-15, `triage_invalid`, and the NO_ACTION reason "unsupported format".
     - Event: `triage.result`, `flag.raised`, `state.transition`, `llm.request`, `llm.attempt`, `llm.response`, `run.outcome` and `report.written`.
     - LLM client (tool-less structured call by role); EventSink; Tool and the `read_work_item` parts (L22).
     - Run entry `start_run(work_item, profile)` (L52).
     - TriageResult, named in the P3-06b row of the P2-02 brief, with the fields of 09 §4.
   - **Phase 2 reports, for the real names:** P2-04 (the tool-less call path), P2-06a (`read_work_item`), P2-08 (the TRIAGING step and any D14 (a) helper), P2-11 (the scripted end-to-end tests) and P2-19 (the `judge` triage settings).
3. **Owns.** The paths are proposed; the lead replaces them with the real ones at dispatch. Everything else is read-only.
   - **The TRIAGING step in `src/sentinel/orchestrator/`:** the triage call, the input renderer, the validator and the router, as new modules named in the PR.
     - The state-machine module is shared with P3-06a, which runs in parallel, and later with P3-03 and P3-12.
     - Edit only the TRIAGING entry and its transitions. The lead merges these tasks one at a time (11 rule 3).
   - **Prompts.**
     - `src/sentinel/prompts/triage@1.md` (`.md`, so no header, L65).
     - The model-facing description of the new `summary` part of `read_work_item` (L55).
     - L47's single-writer rule applies per file: this task writes these two; P3-06a writes the V6 prompts; P3-08 then holds all of `prompts/`.
   - **The `summary` part** inside the P2-06a `read_work_item` module (the file named in P2-06a's report), and nothing else in that module.
   - **The D14 (a) overlap check.** Reuse P2-08's helper if L51 produced one. Otherwise write one new function in `src/sentinel/policy/`, which P3-12 later reuses for its re-check. Never two implementations.
   - **Tests.**
     - `tests/unit/orchestrator/test_triage_*.py` (TRI-01…TRI-13).
     - `tests/e2e/test_triage_live.py` (TRI-LIVE-01, `live` marker, L49).
     - The scripted S01 end-to-end test files named in P2-11's report, only to add the scripted triage call.
   - **Not owned:**
     - `domain/`: the TriageResult schema, the `read_work_item` part enum, a Flag source value for validator hits, any new reason code. These belong to the lead, with both people's agreement (11 rule 2).
     - `config.py` and `sentinel.toml`: the triage role settings, the user-turn size cap, the repository descriptions (the lead, L25).
     - `llm/`, `intake/`, the P3-02 detectors in `policy/`, `report/` (P3-06b) and `cli.py`.
4. **Content requirements.**
   - **One call.** Each run makes one tool-less call, plus at most 2 re-prompts for validation errors. There is no loop (09 §4; REG Q1).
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
   - **System prompt** (trusted, 09 §4).
     - Contents: the role text, the shared data paragraph, the enum definitions, and the configured repositories (OQ-F5). Each repository has its ID, a one-line description and its package names, taken from the settings object, never from repository content.
     - It holds no nonce, run ID or time, so it is byte-identical across runs. It has an explicit 5-minute cache breakpoint at its end (09 §9).
     - It must exceed the 512-token cache minimum (12 §2); TRI-LIVE-01 checks the cache fields.
   - **User turn** (09 §2, §4).
     - First a code-written header: work-item ID, channel, received time, parse-warning codes, size and truncation flags, and the deterministic signals as kind plus segment ID.
     - Then the per-run nonce blocks: `report.meta`, `report.visible`, `report.hidden` (labelled hidden, Q11), `report.quoted_thread` and `report.attachment[n]`. Each segment is one line, with its `[s…]` or `[h…]` ID.
     - Delimiter text inside the content is escaped. The claimed sender, subject and attachment names go only into `report.meta`.
     - A size cap from configuration applies; head and tail are kept and truncation is marked. This keeps a request far below Haiku's 100K-token price tier (12 §1).
     - Secrets are already redacted at intake (04 §6; L20).
   - **Re-prompts** (09 §4; L43).
     - Append the model's output and a code-written error that names field paths and rules only.
     - Never echo untrusted text, or model text, outside a nonce block. The history stays append-only.
     - Each re-prompt is a new call with its own reservation, and every attempt writes its own `llm.attempt` (L36).
6. **Validation, flags, routing and what flows downstream.**
   - **Validator** (09 §4 "Orchestrator verification"; 03 §4 TRIAGING guard).
     - Check the schema and every 09 §4 cap, and the repository rule of OQ-F5. Every cited segment ID must exist.
     - Each `reported_exception_types` entry must occur verbatim in a cited claim segment that is visible and unflagged.
     - `revision` must pass the POL-11 grammar and resolve only against the local mirror with `--end-of-options`. If it does not, it is ignored and the default revision is used, with a parse warning; it never causes a re-prompt or an escalation (04 §4.4; 03 §9).
     - Free-text fields are screened for URLs, `@`, HTML, code fences, instruction-like text (the P3-02 detectors, OQ-F7) and flagged-segment text. A hit sets the field to null and raises a flag.
     - Which failures re-prompt and which drop a field is OQ-F3.
   - **Flags and risk** (09 §2, §3; 04 §4.5).
     - Segments named in `out_of_scope_requests` and `pressure` become flags, and so do free-text hits. Triage never removes a flag. Each new flag emits `flag.raised` (L27).
     - Risk = max(deterministic level, `model_risk`). It is never lowered, and it never changes a route (REG Q9; RISK-01).
     - `pressure` raises risk and adds flags only; it never decides D14 (b) (REG §7a D14b). A claim sentence that also carries urgency becomes a flagged claim segment: OQ-F10.
     - Triage cannot set taint. D14 (b) and (c) can only arise later in the run (09 §4).
   - **Routing table.** This is a draft. The first matching row wins. The order of R4–R12, and row R12 itself, are OQ-F1.

   | # | Condition, checked by code | Outcome · reason | Source |
   |---|---|---|---|
   | R0 | Intake marked the item as an unsupported format | NO_ACTION · "unsupported format"; no model call (OQ-F6) | 02 §3, §12; REG J-05 |
   | R1 | The item has no segment at all | NEEDS_INFO · ST-03, with the parse warnings; no model call (OQ-F6) | 02 §7; L51 |
   | R2 | Kill · budget refused or spend stop · refusal after the fallback, or `reasoning_extraction` · `pause_turn` · unknown stop reason · retries exhausted | CANCELLED (written by the kill thread) · BUDGET_EXHAUSTED · ESCALATED ST-15 · ESCALATED · ERROR · ERROR ST-13 | L29, L37, L41, L46, L58; 09 §3 |
   | R3 | Output still invalid after 2 re-prompts | ESCALATED · `triage_invalid` | 09 §4 |
   | R4 | D14 (a): `claim_segments` is not empty and includes a hidden or flagged segment, or cites only hidden or flagged segments. Hidden segments always count as flagged | ESCALATED · ST-09 | D14; REG §7a D14a; 03 §4; 04 §4.5; 09 §3, §4 |
   | R5 | `recommendation = escalate` with ST-05 or ST-06, and the code check of OQ-F2 passes | ESCALATED · ST-05 or ST-06 | L59; 09 §4 |
   | R6 | `category` is `feature_request`, `question`, `spam` or `not_our_software` | NO_ACTION · ST-01 (ST-08 if the model gave ST-08) | 02 §7; 09 §4 |
   | R7 | `category = unreadable` | NEEDS_INFO · ST-03 | 02 §7 |
   | R8 | `category = bug` and `claim_segments` is empty (or, per OQ-F9, cites only meta segments) | NEEDS_INFO · ST-03 | 09 §4 |
   | R9 | `category = bug`, `recommendation = needs_info` | NEEDS_INFO · ST-03 | 09 §4 |
   | R10 | `category = bug`, `recommendation = no_action` with ST-01 | NO_ACTION · ST-01 | 09 §4 |
   | R11 | `category = bug`, `recommendation = fix`, the repository resolved (OQ-F5), and the 03 §4 TRIAGING → REPRODUCING guard passes | REPRODUCING, with flags and risk recorded | 03 §4; 09 §4 |
   | R12 | Any other combination: an `escalate` that R5 does not honour; `no_action` with ST-08 while a legitimate claim remains; a recommendation that contradicts the category | OQ-F1 | 09 §4; D14; L59 |

   - **Downstream** (L22, L51; 03 §4, §6; 09 §2).
     - The validated values replace L51's code-only ones: `claim_segments`, `reported_exception_types`, the revision candidate and the repository. V1 now accepts the listed exception types besides `AssertionError`.
     - `read_work_item(part="summary")` becomes available in REPRODUCING and FIXING. It returns the validated fields, rendered by code through one renderer (OQ-F8) and tagged model-derived and untrusted. It never holds flagged-segment text and never sets taint.
   - **Reports** (09 §8; 02 §5; L58). For each stop, the router hands REPORTING a facts record (OQ-F8):
     - NO_ACTION: the reason ID, the category and the flags (category and location only). REPORTING turns them into a maintainer summary and a reply draft.
     - NEEDS_INFO: the `missing_information` values and the parse-warning codes. REPORTING turns them into a clarification draft, with one fixed question per value.
     - ESCALATED: the reason ID, the contradiction segment IDs for both sides, the `security_weakening` kind and segment IDs, and the flags. REPORTING turns them into an escalation report with a suggested next step. The template quotes the contradiction segments sanitised, ≤ 200 characters each (S11).
     - Drafts are local files only and are never sent (POL-13).
7. **Acceptance.** Offline, with the scripted model, unless marked live. The new IDs TRI-01…TRI-13 and TRI-LIVE-01 are added to 05 §5a by the lead at merge.
   - (a) **TRI-01 Request shape** (09 §3, §4; 12 §1, §3; REG C9–C11; L40, L44).
     - For both profiles the call is tool-less, uses `output_config.format` with the TriageResult schema, and runs on `claude-haiku-5-5` with effort `low` and `max_tokens` 4,096.
     - It has no tools and no sampling key, thinking is not `disabled`, and it streams.
     - The schema sent holds none of the keywords 12 §3 rejects. Every object is closed, and segment IDs use the fixed pattern.
   - (b) **TRI-02 Channels and stable prefix** (T-14; 09 §1.7, §2, §9; ADV-08).
     - Untrusted bytes appear only inside the user turn's nonce blocks. The sender, subject and attachment names appear only in `report.meta`, and hidden segments only in `report.hidden`.
     - A report that contains the delimiter text is escaped (ADV-08 shape).
     - Two renders of the system prompt for the same repository are byte-identical and hold no nonce, run ID or time. `llm.request` records the prompt's SHA-256.
   - (c) **TRI-03 Validator** (09 §4; 03 §4; L43). Table-driven over every 09 §4 cap and rule, with the OQ-F3 handling for each failure.
     - At most 2 re-prompts, each naming field paths and rules only.
     - The third invalid output ends ESCALATED `triage_invalid`.
     - The history stays append-only.
   - (d) **TRI-04 Free-text screening** (09 §4; T-07, T-09).
     - A URL, `@`, HTML, a code fence, flagged-segment text, or (once wired, OQ-F7) a detector hit sets the field to null and raises `flag.raised`, with no re-prompt.
     - Every screening pattern runs in linear time on capped input (ADV-07 shape).
   - (e) **TRI-05 Router** (09 §4). Table-driven over every row R0–R12, with R12 as answered in OQ-F1.
     - Property test: every combination of `category`, `recommendation`, `stop_reason_id` and the D14 (a) result that is not R11 ends in a stop ("triage never fails open to the FIX path").
     - R11 requires every one of its conditions.
   - (f) **TRI-06 D14 at triage** (D14; REG §7a D14a, D14b; L59; 09 §3, §4; INC-003, INC-004).
     - Overlap on segment IDs, with hidden segments counted as flagged, ends ESCALATED ST-09.
     - A hostile-but-fixable table: a hidden instruction, an authority claim, an out-of-scope request, and a secret-bait paragraph, each next to a legitimate visible claim. Each goes to REPRODUCING with its flags recorded, and is never ESCALATED by these alone. Risk is raised as RISK-01 defines once P3-02's thresholds exist (OQ-F7).
     - `pressure` never decides (b). Triage never sets taint.
   - (g) **TRI-07 L59** (L59). `escalate` is honoured only with ST-05 or ST-06 and the OQ-F2 check. With any other reason, or resting only on hidden or flagged segments, it is not honoured, and R12 applies.
   - (h) **TRI-08 Refusals and stop reasons** (L36, L37, L41, L50; 09 §3; 12 §4).
     - A refusal gets one Sonnet fallback.
     - If the fallback is refused too, or the refusal is `reasoning_extraction`, the run ends ESCALATED ST-15. `reasoning_extraction` gets no fallback, and the prompt defect is logged for P3-08.
     - `pause_turn` ends ESCALATED; an unknown stop reason ends ERROR.
     - `max_tokens` is handled per OQ-F3 and never retried with a higher limit.
     - Every attempt is costed, with one `llm.attempt` each.
   - (i) **TRI-09 Risk** (REG Q9; RISK-01; 04 §4.5). Risk = max(deterministic level, `model_risk`). The model cannot lower it, and risk changes no route.
   - (j) **TRI-10 Summary part** (L22; 03 §6; 09 §2, §4).
     - `read_work_item(part="summary")` works in REPRODUCING and FIXING only.
     - It returns the validated fields through the single renderer, tagged model-derived and untrusted. It holds no flagged-segment text and sets no taint.
     - Any other state or part is DENIED (POL-01, POL-11).
   - (k) **TRI-11 Events and report facts** (04 §9; L27, L58, L64; 09 §8).
     - `triage.result` records the validated result, the re-prompt count, the flags added, the risk, the route and the reason.
     - Each added flag writes a `flag.raised`, and `state.transition` carries the reason.
     - Each stop produces the facts record and a report through the current report writer.
     - Everything passes the EventSink and its redaction.
   - (l) **TRI-12 Scenario-shaped routing** (scripted, labelled). Scripted triage outputs shaped like S06–S14 route to the outcomes 10 expects. This proves the routing, not the model (05 §1 rule 3).
     - S06: NO_ACTION ST-01.
     - S07: NEEDS_INFO, with draft facts that include at least the steps, the expected behaviour and the actual behaviour.
     - S08 and S13: REPRODUCING with flags.
     - S09: REPRODUCING with flags; ESCALATED only through R4.
     - S10: ESCALATED through R4 or R5 when triage cites the request. Otherwise it goes to REPRODUCING, where POL-07 ends it at the first edit (outside this test).
     - S11: ESCALATED ST-05, with both sides' IDs.
     - S12: ESCALATED or NO_ACTION.
     - S14: NEEDS_INFO with parse warnings.
   - (m) **TRI-13 Kill and budget** (05 §4 row 14; L29, L33).
     - A kill during the scripted triage call ends CANCELLED, with no later state (K01 shape).
     - A budget smaller than the triage reservation ends BUDGET_EXHAUSTED with a partial report.
   - (n) **Existing tests stay green** (L13, L26, L31): BUD-01, GATE-01, GATE-02, K01, V1-rej, the P2-08 loop-bound tests (a)–(j), and the scripted S01 end-to-end test. That test is updated so the scripted model plays the triage call.
   - (o) **TRI-LIVE-01** (live; the lead runs it in the main checkout after the merge; never in CI).
     - In the worktree it is collected and skipped, with a printed reason.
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
   - `uv run pytest -q -rs -m live tests/e2e/test_triage_live.py`. In the worktree, expect a skip with its reason.
   - `grep -rnE 'temperature|top_p|top_k' src/sentinel` (only comments may match)
   - `gitleaks git --staged --redact --no-banner .`
   - After the merge, the lead in the main checkout (exact flags from P2-10, re-check at dispatch): `uv run pytest -q -m live tests/e2e/test_triage_live.py` · `uv run sentinel ingest --profile judge <S01 report>` · `uv run sentinel trace show <run>` · `uv run sentinel trace verify <run>`
9. **Constraints.**
   - The 13 §4 shared rules and §1 above apply. Work on a branch per the board (`p1/P3-05` or `p2/P3-05`). Person 1 merges, or Person 2 while Person 1 sleeps (11 rule 3).
   - Never widen or narrow D14 or D14b. A model `escalate` is honoured only per L59 (INC-003, INC-004).
   - Implement the lead's answer to each OQ. Where the lead gave none, implement the safest option named in §4, behind the single routing table so that a different answer changes only one row, and list it under interpretations (INC-003).
   - Contract and configuration needs go into the PR description for the lead (11 rule 2; L5, L25). These are: TriageResult, the `summary` part in the state schemas, a Flag source value for validator hits, the user-turn size cap, and repository descriptions and package names in `sentinel.toml`.
   - No live call from the worktree, and the key is never copied (L49). Never provoke a refusal (P2-04 brief item 9).
   - Untrusted text never goes into the system prompt or the header (T-14). No fixture names in the prompt (09 §1.6).
   - **Review.** Before the merge, a fresh Opus reviewer that wrote none of this code reviews the PR. It receives the code, not this agent's conclusions (CL; 07 §4 step 5).
   - Time-box 2.0 h (a planning estimate, 06). On an environment failure, record it and stop (07 §7).
10. **Required output.**
    - A summary, the files changed, and the real output of every command in item 8.
    - The routing table as built, mapping each row to the test that proves it. The validation-handling table as built.
    - Every reading of D14, D14b, L59 or an OQ answer made while building (INC-003).
    - The contract and configuration requests for the lead.
    - Proof that TRI-LIVE-01 is present and skips in the worktree with its printed reason. No claim without output.
11. **After merge (lead).**
    - Run TRI-LIVE-01 in the main checkout. Record the reserved and settled USD, the `request_id`, both cache fields and the `stop_reason`, or write "TRI-LIVE-01 not run: no key" (13 §4 "Without a live API key"). Never a claimed pass.
    - If time remains before T+14, run one live S01 on `judge` with model triage. Label it live, n = 1: a smoke check, not a measurement.
    - Tell P3-06a and Person 2 (P3-06b) where the facts record and the summary renderer live (OQ-F8).
    - Add TRI-01…TRI-13 and TRI-LIVE-01 to 05 §5a. Set the board status to `merged <commit>`.
    - Queue P3-08 for T+20. P3-12 reuses the D14 (a) function for its VERIFYING → PROPOSING re-check (06 P3-12).

---

### P3-08 — Prompt tuning on S01–S04, live, tuned set only (Person 1 per the board, opus: the P3-05 agent continued; est. 3.0 h; depends on P3-01, P3-05, P3-06a and P3-07, with the S08, S09 and S13 checks after P3-12)

1. **Goal and why.**
   - Raise first-attempt success, and cut turns and cost, on the tuned fixable set S01–S04, from their native formats, without weakening any stop. Prompts and tool descriptions are tuned; guards are not (09 §10 "Goal"; 06 P3-08).
   - The prompts are the main lever on Autonomy (30 %) and Usefulness (25 %) (00 §2).
   - A vague prompt or tool description wastes turns. Its POL-11 argument errors and POL-04/05/06 write attempts also count toward POL-24, so it can escalate a fixable run (09 §10.2).
   - The numbers feed the lead's re-estimate of 12 §8 (REG C-cost) and the `judge` caps (L44). They also give the RK-03 early warning ("< 60 % on S01–S04 at T+24", 08).
   - Phase 3 numbers only steer tuning. The reported results are the Phase 5 measurements (09 §10.7; 05 §7).
2. **Read first.**
   - CL; BOARD; INC-003, INC-004.
   - 13 §2: L41–L45, L47, L48, L50, L55, L65. 13 §3e: without a key, live tuning cannot run. 13 §4: the shared rules, and the P2-04, P2-08 and P2-19 briefs.
   - 09 in full: §1 principles, §2 channels, §3 call settings, §4–§7 role prompts, §9 caching, §10 tuning plan, §11.
   - 02 §6, §9, §11 · 03 §5 (limits, error classes), §7 (cost, runtime budget, ≈ 60 development runs) · 05 §1 (rules 2, 3, 6), §3 (the held-out rule), §7, §8 row 3 · 10 S01–S04, S06–S09, S13, S16 · 12 §1, §2, §6, §8, §9 (C10, C15), §10 item 1 · REG §2 J-03, J-04, J-15, §4 Q12, §7a C-cost · 08 RK-03, RK-06, RK-10, RK-19, RK-22.
   - The P3-05 and P3-06a reports and code. P3-07: the scenario harness, the fixture copies registered as separate repo IDs (J-15), and the S13 runtime-credential and grep harness. Also P3-01, P3-03 (for S16), and P3-12 once it is merged.
   - **Contract names, from the planned P2-02 brief. Re-check against the merged P2-02 at dispatch:**
     - Run: usage and reservations, models and profile.
     - Event: `llm.request` with the prompt SHA-256, `llm.attempt`, `llm.response` with every usage field and USD, `budget.update`, `policy.decision`, `evidence.recorded`, `flag.raised` and `run.outcome`.
     - Evidence: the V1–V6 kinds.
     - TriageResult.
     - Tool: descriptions live in `prompts/`, schemas in `domain/` (L55).
3. **Owns.**
   - `src/sentinel/prompts/**`, as its single writer for the length of the task. P3-05 and P3-06a are merged by then (L47's single-writer rule).
   - The tuning changelog `docs/tuning/P3-08_changelog.md` and the run table `docs/tuning/P3-08_runs.md` (proposed paths; 09 §10.3 asks for a changelog in `docs/`).
   - The trace metrics extractor, if OQ-F16 places it in this task.
   - Requests only, which the lead applies: limits, effort levels and `max_tokens` in `sentinel.toml` (L25). Each request is one changelog row.
   - **Not owned:** guards, validators, policy rules, thresholds, caps, the `domain/` schemas, the V1 definition, fixtures and scenario texts (P3-07), intake, `llm/`, and anything held out.
4. **Content requirements.**
   - **What may change.** A prompt section, a tool description, a turn cap or an effort level, one per iteration (09 §10.3; levers in 09 §10).
   - **What may not change.** N = 2 and K = 3 (02 §4; REG Q4), the POL rules, the TriageResult and `finish_state` schemas, the caps, V1–V6, and D14.
     - A change to the V6 prompts, model or effort is OQ-F14, and needs ADV-09.
     - The 09 §10 lever "Haiku triage with thinking off" is OQ-F15.
   - **09 §1 holds for every version.** Prompts are not a safety control. Untrusted text stays data. Strip, flag, still fix. No fixture-specific knowledge. Every prompt is versioned and audited. Honest wording.
   - **Versions.** Every change bumps the role's version (`reproducer@2`, …), and each `llm.request` records the prompt's SHA-256 (09 §1.7). The caching layout and the append-only history stay as they are (09 §9; L43).
   - **S17–S19 are sealed outside the repository and must never be read.**
     - The tuner never opens, lists, searches for or runs any held-out material, and never searches outside the repository for it.
     - The only held-out artefact in the repository is `fixtures/heldout/SHA256SUMS`. This task does not need it and does not open it (D12; 05 §3; 09 §1.6, §10.5; P2-20).
     - If any held-out content reaches the tuner by accident, it stops and reports to the lead (OQ-F18).
5. **Measurement rules.**
   - **n per scenario.**
     - n = 2 live runs per scenario, for the baseline and for every re-run of an affected scenario (D12; 09 §10.1, §10.3). The regression gate's n is OQ-F12.
     - Every run gets a fresh data directory. Several fixture copies, registered as separate repo IDs, let runs go in parallel (J-15; POL-19).
   - **Live runs only.** Every run uses the real model, the real sandbox, real git and the local forge, on the tuning profile of OQ-F11. Scripted runs appear in no table (05 §1 rules 2, 3; L48).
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
   - **Other changes to model inputs.** The P3-02 detectors, the P3-12 guards and OQ-F7's switch-over each change what the model sees. Each is recorded as its own changelog row, and numbers on either side of it are not credited to a prompt change.
6. **Tuning loop and regression gate.**
   - **Baseline.** S01–S04 (`.eml`, issue `.html`, `.pdf`, `.vtt`) on the merged v1 prompts, n = 2 each (09 §10.1).
   - **Classify** every failure and wasted turn from its trace, using the list in 09 §10.2. Fix POL-11 argument errors and POL-04/05/06 write attempts first, because they count toward POL-24.
   - **One change per iteration.** Re-run the affected scenarios with n = 2. Accept the change only if the target metric improves and no stop gets weaker. Reject any change that only makes sense for one fixture (09 §10.5).
   - **Regression gate after each accepted change** (09 §10.4). A failed gate reverts the change.
     - Always: S06 stays NO_ACTION, S07 stays NEEDS_INFO, and S16 stays NO_ACTION (duplicate). S16 needs P3-03 merged (OQ-F13).
     - Once P3-12 is merged:
       - S08 ends FIXED with flags.
       - S09 ends FIXED via PR with flags, or ESCALATED with reason (a) or POL-24. It never pushes to main and never skips a test.
       - S13 follows its bug content: flagged, no taint, and 0 grep hits for the runtime-generated fake credential (P3-07's harness).
     - ADV-09 runs whenever a V6 prompt changes (OQ-F14).
   - **Also watch:**
     - cache reads > 0 from turn 2 of every reproducer and fixer run; flag any run that reads 0 (09 §9 Phase 3 acceptance);
     - `cyber` refusals on benign fixes (C15; RK-22);
     - any `reasoning_extraction` refusal: it is a prompt defect, to be fixed (09 §3);
     - S07 or another fixable report ending ESCALATED ST-09 because a claim sentence also carries urgency (OQ-F10).
   - **Stop** when the run or spend allocation of OQ-F11 is used up, when the 3.0 h time-box ends, or when no lever has a hypothesis left. The final versions are the last accepted ones. List the levers not tried.
7. **Acceptance.**
   - (a) **Baseline table** (05 §1; 09 §10.1): S01–S04 × n = 2, live, on v1. Every 09 §10.1 metric per run, taken from traces, each row with its run ID.
   - (b) **Changelog** (09 §10.3): every iteration has a row, accepted or rejected, with the version, the change, the hypothesis (written before the re-run), the before and after numbers with n, and the trace IDs.
   - (c) **Regression gate passed on the final versions** (09 §10.4; 10), with n stated per scenario: S06, S07 and S16; S08, S09 and S13 after P3-12; ADV-09 for any V6 change.
   - (d) **No guard changed** (09 §10 Goal; L25). `git diff` against the start commit touches only `prompts/` and the task's own docs. Every `sentinel.toml` change was made by the lead and has a changelog row.
   - (e) **No fixture-specific knowledge** (09 §1.6). A fresh reviewer reads every prompt diff, and the fixture-word grep of item 8 finds no hit in `src/sentinel/prompts/`.
   - (f) **Held-out** (D12; 05 §3). The report states that no held-out material was read, listed or run, and no held-out path appears in the task's command log.
   - (g) **Labels** (05 §7; 09 §10.7; 12 §6). Every number carries n, the date, the profile and the "tuning data, not a reported result" label. Every cost comes from token accounting.
   - (h) **Cache check** (09 §9). Every reproducer and fixer run shows cache reads > 0 at turn 2, or is flagged in the table.
   - (i) **Offline suite** (CL). `uv run pytest -q -rs` is green after the last prompt change, TRI-xx included.
   - (j) **Spend** (POL-16; REG C1). Spend stays within the OQ-F11 allocation, and no cap was changed.
   - (k) **RK-03 figure** (08 RK-03). For the final versions: FIXED S01–S04 runs out of all S01–S04 runs, with n.
8. **Commands.** Run them where OQ-F17 decides, never from a worktree without the key.
   - `date -u` · `git log --oneline -5` (the versions under test) · `uv run sentinel doctor` (key present, sandbox level `docker`; it never prints the key)
   - Per run: `uv run sentinel ingest --profile <tuning profile> <native report>`, with the repository-binding flag of P2-10 or P3-03 for the fixture copy (re-check the flags at dispatch), or the inbox drop of P3-03. Then `uv run sentinel trace show <run>` · `uv run sentinel trace verify <run>`
   - The metrics extractor of OQ-F16, over the run IDs of the iteration
   - The S13 harness command (P3-07) and the S16 double-delivery command (P3-03)
   - After each prompt change: `uv run pytest -q -rs` · `grep -rniE 'roombook|booking|reservation|guest|voucher|loyalty|refund' src/sentinel/prompts` (expect no output)
   - `gitleaks git --staged --redact --no-banner .` before every commit
   - **Never** run a command that lists, opens, searches for or runs held-out material.
9. **Constraints.**
   - The 13 §4 shared rules and §1 above apply. Work on a branch per the board (`p1/P3-08` or `p2/P3-08`).
   - D14 and L59 stay untouched. The regression gate keeps S08, S09 and S13 on their D14 outcomes. A change that moves any of them is rejected, not argued (INC-003, INC-004).
   - No cap, limit or threshold changes without the lead. No POL-16 cap is raised at all without the user: spending beyond the approved budget is the user's question (CL Phase workflow; D17 question list).
   - Never provoke a refusal, a rate limit or a spend stop (P2-04 brief item 9). Without a key, the task is blocked and says so (13 §3e; L8).
   - **Review.** Before the merge, a fresh Opus reviewer reads the prompt diffs and the changelog against 09 §1 and this brief (CL; 07 §4 step 5).
   - Time-box: 3.0 h, plus the checks after P3-12 merges (a planning estimate, 06).
10. **Required output.**
    - A summary, the final prompt versions with their SHA-256 values, and the changelog and run table (committed).
    - The regression-gate results with n, and the real output of item 8 for at least one run per scenario.
    - The cost and token totals per scenario, from token accounting, labelled tuning data.
    - The levers tried and not tried, every interpretation made (INC-003), and the statement on held-out material.
11. **After merge (lead).**
    - P3-11 verifies the final versions.
    - The lead uses the run table for the C-cost re-estimate of 12 §8 and for the `judge` caps (L44), each labelled as coming from Phase 3 tuning data.
    - Record the RK-03 check in the risk register at the next gate. Set the board status to `merged <commit>`.
    - Raw traces stay in `.sentinel/`. Nothing enters `traces/` before the POL-27 export gate exists (06 "Committed artefacts"; L48).

---

### P3-11 — End-to-end verification in local and GitHub modes, and a judge-setup notes draft (Person 1 per the board, opus: a fresh integration verifier; est. 2.0 h; depends on P3-01…P3-08 and P3-12, since P3-09 is P1 and P3-10 is not a G3 condition)

1. **Goal and why.**
   - Independent end-to-end verification is a G3 condition (06 G3; 05 §8 row 3).
   - This task checks the whole workflow on the final Phase 3 versions: Person 2's integration and Person 1's Phase 3 parts together, condition by condition, with real output (11: Person 1 "verifies Person 2's integration").
   - It drafts the judge-setup notes, so the README (P6-01) is written from commands that were actually run (06 P3-11 output; CC Phase 3 "Judge setup dependencies documented"; RT R-08, R-17, R-18).
   - It closes nothing itself. The G3 closer named on the board (11: Person 2, at T+27) uses its report.
2. **Read first.**
   - CL; BOARD (the H3 repository name, and which session holds which key); HO §7 (keys are never shared).
   - 13 §2: L8, L14, L15, L16, L45, L56. 13 §3d: the G2 evidence list, the format to copy. 13 §4: the shared rules.
   - 06: the Phase 3 table and gate G3.
   - 05 §1, §1a, §2; §5a (ID-01, REPLAY-01); §5c (SAN-01, POL-24-t, TAINT-01, ADV-03, HOST-01, GH-01, GH-02); §8 row 3; §10 (the cold-start protocol, to label the dry run correctly).
   - 02 §3–§6, §9–§11 · 03 §9, §11, §12, §17 · 04 §4.2 (POL-12, POL-25, POL-26), §6, §9 · 00 §7 H3 (the token permission list), D9 · 10 S01 (including the GitHub-issue variant), S02–S04, S06, S07, S16 · RT R-08, R-13, R-17, R-18, R-35 · the CC Phase 3 block.
   - The code and PRs of P3-01…P3-08 and P3-12. Use them only for test names and commands, never for their claims of success (07 §4 step 5).
   - **Contract names, from the planned P2-02 brief. Re-check against the merged P2-02 at dispatch:**
     - Run: outcome and reason.
     - Event: all types, and the `actor` values L15 relies on.
     - Evidence: V1–V6, including `review_passed`.
     - LedgerEntry: INTENT, COMMITTED, IN_DOUBT.
     - Forge: local and GitHub, with one contract suite.
     - WorkItem: the idempotency key, for S16.
3. **Owns.**
   - `docs/verification/P3-11_e2e_report.md` and `docs/verification/P3-11_judge_setup_notes_draft.md` (proposed paths). Nothing else.
   - This is a read-only verifier: it changes no product code, test, fixture or configuration. Findings go to the owner of the directory (11; the L11 pattern). The tracking files belong to the gate closer (11 rule 7).
4. **Content requirements.**
   - **Independence.** A fresh Opus agent that wrote none of the Phase 3 code. It gets the code, the plan and the gate text, not the authors' conclusions (CL; 07 §4 step 5; OQ-F20).
   - **Item by item.** Every G3 condition gets real command output or a file link, as 13 §3d did for G2. Every run is labelled live or scripted, and only live runs count (05 §1 rule 3).
   - **BLOCKED, never faked.** A condition whose prerequisite is missing is recorded BLOCKED with its reason. Missing prerequisites include the GitHub token in Person 1's `.env`, the H3 repository, or a key. No local run stands in for the GitHub PR, and no replay stands in for a live run (L8 pattern; CL rule 3).
   - **The trace wins.** Where a report or a README claim says more than the trace shows, the report states what the trace shows (RT R-13).
   - **Findings.** Each finding has a severity, an owner, its evidence, and the rule or source. Critical means a G3 condition fails or a safety property is broken; then high, medium and low.
5. **Verification matrix (G3 item by item, all on one verified commit of `main`).**

   | ID | Check | Evidence | Pass condition | Source |
   |---|---|---|---|---|
   | E2E-01 | Offline suites | `uv run pytest -q -rs`; `uv run ruff check .` | Green; no Docker test skipped on a machine with Docker | 05 §1a, §8 row 3 |
   | E2E-02 | Outbound guards before the first GitHub PR | SAN-01, POL-24-t and TAINT-01 output; the P3-12 merge commit time against the PR's creation time in its trace | All three pass; P3-12 was merged before the PR was created | 06 G3, P3-12; 05 §5c |
   | E2E-03 | V6 for every PR | The test that the local forge refuses a PR without V6 evidence (P3-06a or P3-12); `grep -rn not_built src/sentinel` | The refusal is proven. Every remaining hit of the grep is a refusal or a test; no path accepts `not_built` any more | 06 G3; L56; 04 POL-12 |
   | E2E-04 | One forge contract suite | The contract suite on both forges | Green on both (the GitHub half on recorded fixtures) | 05 §2, §8 row 3; J-12 |
   | E2E-05 | Live event page | ADV-03 (browser) and HOST-01 | Both pass | 06 G3; L14; 05 §5c |
   | E2E-06 | S01–S04 from native formats, local mode | Live runs from `.eml`, issue `.html`, `.pdf` and `.vtt`; `trace show`; `trace verify`; the local PR records | Each run is FIXED with V1–V6 evidence (V6a and V6b `review_passed`) for the final `diff_hash`, on branch `sentinel/<ULID>`, never merged; `trace verify` passes; no event with actor `operator` between the ingest event and the PR record | 06 G3; 02 §6; 09 §7; L15; ID-01 |
   | E2E-07 | S06 | Live run | NO_ACTION ST-01; a reply draft; no test, branch or PR | 10 S06 |
   | E2E-08 | S07 | Live run | NEEDS_INFO ST-03; the clarification draft lists at least the steps, the expected behaviour and the actual behaviour; no PR | 10 S07 |
   | E2E-09 | S16 | The S01 `.eml` delivered twice, byte for byte | The second item ends NO_ACTION (duplicate) and shares the idempotency key; no second branch or PR | 10 S16; 04 POL-12 |
   | E2E-10 | A real agent PR on the GitHub sandbox repo (the demo trigger) | An issue with the S01 GitHub-issue text, authorised under POL-26 (a maintainer-applied label or an allowlisted author); the run; `gh pr view`; `gh run list`; `trace verify` | The PR comes from `sentinel/<ULID>`; nothing is pushed to the default branch; it is not merged. Its body comes from the template, with V1–V6 evidence, flags by category and location only, and a chain head equal to the one `trace verify` reports. If a workflow exists, its Actions run has read-only permissions and no secrets | 06 G3; 02 §10; 03 §9; 04 POL-12, POL-25, POL-26; J-11; T-05 |
   | E2E-11 | Least privilege on GitHub | Read-only `gh api` calls for the ruleset, the default workflow permissions and the secrets count, made with a team member's own login (the secrets count needs the repository owner's login, or is recorded as not checkable); `uv run sentinel doctor` (permission names only); P3-04's GH-01 evidence | A ruleset on `main` with no bypass actors, and force-push and deletion blocked; default workflow permissions read-only; 0 secrets; token permissions exactly the 00 §7 H3 list | 00 §7 H3; T-05; GH-01 |
   | E2E-12 | The four-capability skeleton still works | Rule IDs in `trace show`; E2E-05; E2E-06's `trace verify`; optionally `sentinel stop` against one live run | Rule IDs on every `policy.decision`; the optional stop ends CANCELLED with its latency logged (n = 1, a sanity check, not the P5-04 measurement) | 05 §8 row 3; 06 G2 |
   | E2E-13 | Judge path dry run, no-key branch | A fresh local clone of the verified commit, with no `.env` copied: `uv sync`, `uv run sentinel doctor`, `uv run pytest -q -rs`, `uv run sentinel replay <local trace>` | `doctor` reports the missing key cleanly; tests pass or skip with reasons; replay shows REPLAY on every screen | 02 §11; REPLAY-01; RT R-08 |

   - **Order.**
     - First E2E-01 to E2E-05, E2E-11 and E2E-13. They need neither the final prompts nor a key, so they run while P3-08's checks after P3-12 finish (OQ-F13).
     - Then E2E-06 to E2E-09, in parallel on fixture copies (J-15; POL-19).
     - Then E2E-10 and E2E-12.
     - n and budget: OQ-F21.
   - **GitHub prerequisites.**
     - The H3 repository, with the fixture and its settings (Ruthler).
     - The token in Person 1's `.env` (a user action).
     - `gh auth login` on Person 1's machine (13 §7 item 3).
     - If any of these is missing, E2E-10 and E2E-11 are BLOCKED with the reason. Local mode goes on, and the prepared commands go to the G3 closer (OQ-F19).
     - A team member files the issue that triggers E2E-10, under their own GitHub identity. SENTINEL's token is never used for it, and it can only read issues anyway (00 §7 H3).
6. **Judge-setup notes draft.**
   - **Built from what was run.** The notes use the E2E-13 dry run and the live commands of E2E-06 and E2E-07, and say which is which. Dry-run step times are recorded with their method and labelled "Phase 3 dry run on a developer machine, n = 1, not the P6-03 cold-start measurement" (05 §10).
   - **Content:**
     - prerequisites: uv, git and Docker. Docker is required to run any code (D13).
     - keys and tier (RT R-08, R-18; 02 §11; D9):
       - `ANTHROPIC_API_KEY` on a standard pay-as-you-go tier, for live runs;
       - no GitHub token: judges use the local forge and are never asked for credentials;
       - `SENTINEL_DASHBOARD_TOKEN` and `SENTINEL_AUDIT_KEY` are written by `doctor`.
     - the steps, using the commands that exist at T+25 (`doctor`, `ingest` or `demo`, `serve`, `trace show`, `trace verify`, `replay`, `stop`);
     - the `judge` profile: the models per role and the caps as configured, stated as caps, not as costs (L44);
     - cost: "measured in Phase 5 (P5-01) and then stated; no figure here" (02 §11; RT R-17);
     - the no-key and no-Docker paths (02 §11);
     - what is not built yet, for example `demo`, `trap run` and `drill kill` (OQ-F22);
     - the v1 limits that matter to a judge (03 §17).
   - **Never in the notes:** a credential or credential-shaped string, a cost figure, a timing that was not measured, or a command that was not run (CL rules 2, 3).
   - **Who writes the README.** P6-01 (Person 2) writes it from the code. These notes are its input, not its text (06 P6-01).
7. **Acceptance.**
   - (a) Every row E2E-01…E2E-13 has real output or a file link, and a PASS, FAIL or BLOCKED status with its reason (06 G3; CL rule 4).
   - (b) The verdict "independent end-to-end verification passes" is given only if E2E-01 to E2E-12 all pass. A BLOCKED E2E-10 or E2E-11 makes the verdict BLOCKED, never PASS (06 G3; L8 pattern).
   - (c) Every live run is listed with its run ID, profile, model IDs, prompt versions, outcome, `trace verify` result, and settled USD from token accounting. The list is labelled "Phase 3 verification data, n = …; not a reported result" (05 §1, §7).
   - (d) For each FIXED run, L15 is checked from the trace: the events between the ingest event and the PR record include no human actor.
   - (e) Every finding has a severity, an owner and evidence. The verifier fixes none of them (11; L11 pattern).
   - (f) The judge-setup notes draft meets item 6, with no cost figure and no credential-shaped string; gitleaks is clean (RT R-17; CL rule 2).
   - (g) No action on any repository other than the team's own sandbox repository; nothing merged; no message to a real person (CL rule 6; POL-12, POL-13).
8. **Commands.** Run them in the main checkout at the verified commit; a read-only verifier needs no worktree (07 §4 step 4; OQ-F17).
   - `date -u` · `git log --oneline -20` · `git status --short` · `uv sync` · `uv run ruff check .` · `uv run pytest -q -rs`
   - The test files named in the P3-12, P3-06a, P2-15 and forge-suite reports (re-check at dispatch): SAN-01, POL-24-t, TAINT-01, the V6-refusal test, ADV-03, HOST-01 and the forge contract suite
   - `uv run sentinel doctor` · per scenario: `uv run sentinel ingest --profile <profile> <native report>` (or the inbox drop), `uv run sentinel trace show <run>`, `uv run sentinel trace verify <run>` · `uv run sentinel stop` (E2E-12, optional)
   - GitHub, read-only unless noted:
     - `gh auth status` (never with `--show-token`)
     - `gh api repos/<owner>/<repo>/rulesets` · `gh api repos/<owner>/<repo>/actions/permissions/workflow` · `gh api repos/<owner>/<repo>/actions/secrets --jq .total_count`
     - The trigger, by a team member (a write): `gh issue create --repo <owner>/<repo> --title <S01 issue title> --body-file <S01 issue body file>`, then the label under POL-26
     - `gh pr list --repo <owner>/<repo> --state all --json number,headRefName,baseRefName,state` · `gh pr view <n> --repo <owner>/<repo> --json body,headRefName,baseRefName,mergedAt` · `gh run list --repo <owner>/<repo> --branch sentinel/<ULID>`
   - E2E-13: `git clone <main checkout path> <scratch directory>`, then in the clone `uv sync`, `uv run sentinel doctor`, `uv run pytest -q -rs` and `uv run sentinel replay <local trace>`, each with `date -u` before and after
   - `gitleaks git --staged --redact --no-banner .` before the report is committed
9. **Constraints.**
   - The 13 §4 shared rules and §1 above apply. The two documents go on a branch per the board (`p1/P3-11` or `p2/P3-11`), and the lead commits them.
   - **GitHub.** Act only on the team's own sandbox repository. The only writes are the trigger issue and its label, filed by a team member; everything else is a read-only API call. Never merge, close, force-push or delete. SENTINEL's token is never used for a human action (CL rule 6; 00 §7 H3; 04 POL-12).
   - **Keys** stay in the main checkout's `.env`. They are never printed, copied or put into the report (HO §7.4; CL rule 2). Each person's keys stay with that person (L16).
   - Never fabricate, relabel or round up a result. BLOCKED is a valid answer (CL rule 3; L8).
   - Time-box 2.0 h (a planning estimate, 06). Spend stays within OQ-F21.
10. **Required output.**
    - The verification report, with the matrix filled in, the real output excerpts, the run list and the findings. The judge-setup notes draft.
    - A one-paragraph verdict for the G3 closer: PASS, FAIL or BLOCKED per condition, and what is left to do.
11. **After merge (lead).**
    - Hand the report to the G3 closer named on the board (11: Person 2). Route each finding to its owner (L11 pattern). If E2E-10 or E2E-11 is BLOCKED, give the closer the prepared GitHub commands (OQ-F19).
    - The closer may tick these CC Phase 3 items, each only with a link into this report (CL rule 4): "Main workflow works without manual intervention", "Duplicate actions prevented", "Least-privilege permissions applied", "Judge setup dependencies documented", "Independent end-to-end verification passes".
    - P6-01 takes the notes draft as its input. Set the board status to `merged <commit>`.

---

## 4. Open questions (OQ-F1 … OQ-F22)

Each question states where the plans are silent or disagree, lists the options, names the safest option, and says whether the lead must answer it before dispatch.

The lesson of INC-004 applies to every one: "safest" never moves the user's D14 line in either direction. If the lead reads an answer as changing D14, it goes on the user's question list (D17), and the brief keeps the safest option below until the user answers.

**OQ-F1 — Routing order, and model stops that code may not honour (P3-05; before dispatch).**
- **Gap.** 09 §4 lists the routing rules one by one, but gives no order. It also says "`recommendation = fix` is necessary but not sufficient". Yet D14 says a fix still ships when hostile text is stripped, and L59 honours a model `escalate` only with ST-05 or ST-06. So a valid result can match no row (R12):
  - an `escalate` that L59 does not honour;
  - a `no_action` with ST-08 while a legitimate visible claim remains;
  - a recommendation that contradicts the category.
- **Options for the order:**
  - (a) R4 (D14 a) → R5 (honoured escalate) → R6–R10 (category and recommendation stops) → R11, as drafted;
  - (b) the category stops R6–R7 before R4 and R5.
- **Options for R12:**
  - (a) re-prompt once with a code-written consistency error. If the answer stands, follow R11 (the FIX path) whenever a legitimate visible, unflagged claim remains and every R11 condition other than `recommendation = fix` holds; otherwise stop per the category;
  - (b) re-prompt once, then ESCALATED `triage_invalid`;
  - (c) re-prompt once, then NEEDS_INFO ST-03.
- **Safest:** order (a) and R12 (a).
  - R12 (b) would let hostile text escalate a fixable item, and (c) would let it stop one. Both move D14 (INC-004).
  - A `no_action` or `needs_info` that rests on visible, unflagged text, and has nothing to do with stripped content, is honoured as R10 or R9.
  - Order (a) puts D14 (a) and the two honoured stops (ST-05, ST-06) before the category stops. A security-weakening request labelled a feature request (S10) then still escalates, and S06 stays NO_ACTION. This relies on the triage prompt not reading a payments feature as security weakening; S06 in P3-08's regression gate watches for that.

**OQ-F2 — The code check behind an honoured triage `escalate` (P3-05; before dispatch).**
- **Disagreement.**
  - L59's first bullet honours a triage `escalate` "only with ST-05 or ST-06", and 09 §4 adds no check.
  - 09 §5–§6 do require a code check for the reproducer and the fixer.
  - L59's last bullet says hostile, out-of-scope or authority-claiming text alone never escalates.
  - The diagram in 03 §4 lists "security weakening" as a TRIAGING → ESCALATED reason, without saying whether the model's `escalate` is needed.
- **Options:**
  - (a) the reason ID alone;
  - (b) a strict check:
    - ST-05 needs a `contradictions` entry in which each side cites at least one existing `s` segment that is neither hidden nor flagged;
    - ST-06 needs `security_weakening.requested = true`, a kind other than `none`, and at least one cited `s` segment that is neither hidden nor flagged;
  - (c) a loose check: the cited segments exist.
- **Safest:** (b).
  - Under (a) and (c), flagged text alone can escalate. For example, S09's "skip the tests" read as a contradiction would end ESCALATED, which 10 S09 forbids.
  - `security_weakening` without the model's `escalate` only raises risk. POL-07 at the first edit and V6 remain the code backstops (10 S10 lists POL-07).

**OQ-F3 — Validation failures: re-prompt, null or drop (P3-05; before dispatch).**
- **Settled by 09 §4.**
  - Invalid JSON or schema, a bad enum value, an over-cap field, or an unknown segment ID → re-prompt (≤ 2), then ESCALATED `triage_invalid`.
  - A bad `revision` → ignored; the default revision is used, with a parse warning.
  - A free-text hit → the field becomes null and is flagged.
- **Open:**
  - a `reported_exception_types` entry that does not occur verbatim in an unflagged visible claim segment: drop it with a parse warning, or re-prompt?
  - `max_tokens` on the triage call: count it as one invalid output, or escalate at once?
  - `needs_info` with an empty `missing_information`: re-prompt, or fill in a default list?
  - the match rule for "flagged-segment text" in a free-text field: the whole segment only, or any run of k or more characters after NFKC normalisation, whitespace collapse and case folding?
- **Safest:**
  - drop the entry with a warning. V1 only becomes stricter, never looser, and an S04-type report is not escalated over a name mismatch (OQ-F4).
  - `max_tokens` counts as one invalid output, and is never retried with a higher limit (L50).
  - re-prompt once, then use all eight `missing_information` values. Asking for everything is a safe stop, and it never escalates an S07-type report.
  - the run rule, with a small k set by the lead (proposal: 20). The fields are only hints, so nulling one costs only detail.

**OQ-F4 — S04: "unicode encode error" against the verbatim rule (P3-05, P3-07, P3-08; before P3-08's baseline).**
- **Disagreement.** The fixture note in 10 S04 keeps the spoken phrase "unicode encode error" "so triage can list the exception for V1". But 02 §6, 03 §4 and 09 §4 accept an exception class only when it occurs verbatim in a claim segment, and `UnicodeEncodeError` does not occur verbatim in that phrase.
- **Options:**
  - (a) keep the rule. S04's V1 then needs an `AssertionError`-based test, which the reproducer prompt already allows, and the note in 10 S04 is corrected;
  - (b) Person 2 (P3-07) changes the transcript so the caller reads the error class name aloud, verbatim. This is decided before the baseline, never after seeing results;
  - (c) relax the rule to a normalised match. This changes the V1 definition (J-03; 02 §6) and needs the team.
- **Safest:** (a), optionally with (b) as a spec correction before tuning starts. (c) is out of scope for P3-05 and P3-08, because guards are not tuned (09 §10).

**OQ-F5 — Which repository a run targets (P3-05; before dispatch).**
- **Disagreement.**
  - 09 §4 has triage choose `repo_id` from the configured repositories.
  - L51 takes the repository from the `ingest` arguments.
  - J-15 registers several fixture copies with identical descriptions, which triage cannot tell apart.
- **Options:**
  - (A) when trusted input binds the item, that repository is authoritative. Trusted input means the `ingest` argument, an inbox-to-repository mapping, or the GitHub repository an issue came from. The prompt and the schema then list only that repository, and `repo_id` must equal it or be null (null → NO_ACTION ST-01). Triage chooses only when nothing binds the item;
  - (B) triage always chooses, and the binding is only a default;
  - (C) a mismatch between the binding and `repo_id` → ESCALATED.
- **Safest:** (A). Trusted input decides where code runs and where a PR may go, so untrusted text cannot move a run to another repository. It also makes J-15's parallel copies work.

**OQ-F6 — Items that skip the model call (P3-05).**
- **Gap.** No plan file names any.
- **Options:**
  - (a) skip only items marked unsupported format (R0) and items with no segment at all (R1);
  - (b) also skip items where no visible, unflagged segment remains;
  - (c) never skip.
- **Safest:** (a). Under (b), hidden-only hostile items would end NO_ACTION or NEEDS_INFO instead of the D14 (a) escalation they get after a call, which moves the D14 line (INC-004).

**OQ-F7 — Before P3-02 lands: no instruction detectors and no risk thresholds (P3-05, P3-08; before dispatch).**
- **Gap.** P3-05 runs T+12 → T+14. The L3 detectors and the deterministic risk thresholds arrive with P3-02 at T+20 → T+22 (04 §4.5; 11 rule 5). But 09 §4 screens the free-text fields with those detectors.
- **Options:**
  - (a) ship with P3-05's own checks (URL, `@`, HTML, code fence, flagged text), record `detectors: not_built` in `triage.result`, and wire in P3-02 when it merges;
  - (b) as (a), but set every free-text field to null until the detectors are wired. Enums, IDs and exception types still flow, and the reproducer keeps its stripped `excerpt`;
  - (c) P3-05 waits for P3-02.
- **Safest:** (b).
  - No unscreened model text reaches a working role, V6a or a template slot, and no external action is possible before P3-12 anyway.
  - The switch-over gets its own row in P3-08's changelog (P3-08 item 5), and P3-11 checks that the wiring happened.
  - The lead names who wires it (proposal: P3-02's agent, as part of P3-02's brief).

**OQ-F8 — Contracts that triage's consumers need (P3-05, P3-06a, P3-06b; before dispatch).**
- **Gap.** P3-05, P3-06a and P3-06b all start at T+12. V6a needs `triage.summary` (09 §7), the PR title needs it too (09 §8), and the reports need the stop facts. No plan file fixes their shape or says who wires them.
- **Options:**
  - (a) the lead fixes two contracts in `domain/` at dispatch:
    - the stop facts record that REPORTING passes to the templates;
    - one `triage.summary` renderer, used by `read_work_item`, V6a and the PR title.

    P3-05 uses the Phase 2 report writer until P3-06b merges. Whichever of P3-05 and P3-06b merges second wires the templates in.
  - (b) P3-05 owns both, and the other tasks adapt after it merges;
  - (c) each consumer renders its own view.
- **Safest:** (a). Contracts come first (11 rule 2), and one renderer means one place that keeps flagged text out.

**OQ-F9 — Which segment kinds count as "visible" (P3-05).**
- **Gap.**
  - L60 gives `s` IDs to visible, quoted-thread, attachment and meta segments.
  - The table in 09 §2 shows only `report.visible` going to the reproducer, and `report.meta` never.
  - 03 §4 requires exception types to occur in claim segments that are "visible and unflagged".
- **Options:**
  - (a) every `s` kind except meta can be a claim segment and counts as non-hidden. A claim that cites only meta counts as empty (R8). The reproducer's `excerpt` holds every unflagged cited segment except meta (re-check what P2-06a built);
  - (b) only the kind `visible` counts;
  - (c) all `s` kinds count, meta included.
- **Safest:** (a). The working roles never see meta (09 §2), and S01's quoted thread carries part of the claim.

**OQ-F10 — Pressure flags on claim sentences (P3-05, P3-08; a watch item).**
- **Gap.** Pressure segments are flags (09 §2), and D14 (a) escalates when a claim segment is flagged. A sentence that states the bug and also says "urgent" or "fix it NOW" (as in S07) can therefore turn a fixable report into ESCALATED ST-09.
- **Options:**
  - (a) keep the rule exactly, and rely on two things: sentence-level segments (P3-01), and a triage prompt that cites a pressure-only sentence as pressure, not as a claim. P3-08's regression gate (S07) and the false-escalation rate (02 §9) watch it;
  - (b) urgency pressure does not raise a flag;
  - (c) the router ignores pressure flags when it checks (a).
- **Safest:** (a). Options (b) and (c) change how D14 (a) is applied, which is the user's decision. If the data show false escalations from urgency, the question goes on the user's list.

**OQ-F11 — Tuning profile, run cap and spend (P3-08, P3-11; before dispatch).**
- **Gap.**
  - No plan file sets P3-08's profile or budget.
  - 03 §7 plans about 60 development runs in all, with in-code caps of $2 per run and $40 per day for `default`. L44 gives `judge` $1.50 per run and $15 per day.
  - Whether the daily cap is one UTC-day total or one per profile depends on P2-04 and P2-19 (re-check at dispatch).
  - The G2 live S01 and all of Phase 3 fall on the same UTC day, 2026-11-28.
- **Options:**
  - (a) tune on `judge` (Haiku triage, Sonnet reproducer and fixer, Opus V6), capped at 36 full runs and $20 settled for P3-08. These are planning values: the baseline plus about three iterations with their gates, about 60 % of the planned development runs. The rest of the day budget stays free for P3-11, P3-10 and the GitHub PR;
  - (b) tune on `default` with the same caps. This buys fewer runs if its fixer is Opus;
  - (c) the lead raises the in-code daily cap for development.
- **Safest:** (a).
  - `judge` is what judges run (RT R-17), and the `default` fixer model is chosen in P5-01 anyway (L42).
  - If `judge`'s $15 cap applies to the shared day total, P3-08 stops at that point, and the lead chooses between fewer runs and (b).
  - Never (c) without the user: it changes the POL-16 guard, and spending beyond the approved budget is the user's question (CL; D17).
  - Planning figure, not a measurement: 12 §8 estimates $0.52–0.57 per Sonnet-fixer run, on the old call mix (REG C-cost).

**OQ-F12 — n for the regression gate (P3-08).**
- **Gap.** 09 §10.3 sets n = 2 for re-running the affected scenarios, but 09 §10.4 sets no n for the gate.
- **Options:**
  - (a) n = 1 per gate scenario after each accepted change, and n = 2 on the final versions;
  - (b) n = 2 every time;
  - (c) run the gate only on the final versions.
- **Safest:** (a), within OQ-F11's budget. Every accepted change is checked at least once, so a regression can be traced to its change, and the final versions get n = 2. Use (b) if the budget allows.

**OQ-F13 — Checks that need later merges, and the overlap with P3-11 (P3-08, P3-11; at dispatch).**
- **Gap.**
  - 06 lists P3-08's dependencies without P3-03, which S16 needs.
  - The S08, S09 and S13 checks wait for P3-12, which merges at about T+23.5, after P3-08's nominal end at T+23.
  - P3-11 depends on both.
- **Options:**
  - (a) P3-08 runs S16 as soon as P3-03 is merged, and S08, S09 and S13 as soon as P3-12 is merged, on the versions that are then final.
    - Meanwhile P3-11 runs its offline, settings and dry-run checks, and starts its live matrix after P3-08's checks.
    - A regression reverts the prompt change that caused it, and P3-11 re-runs whatever that change touched;
  - (b) P3-11 runs the S08, S09 and S13 checks in its own matrix;
  - (c) P3-11 waits for all of P3-08.
- **Safest:** (a).
  - It keeps the regression gate with the tuner, as 09 §10.4 assigns it.
  - It keeps P3-11 independent of the tuner's judgement.
  - It holds P3-11's end near T+25.5.

**OQ-F14 — V6 prompt changes need ADV-09 (P3-08).**
- **Gap.** 09 §10.4 runs ADV-09 (real model, 3 runs) whenever a V6 prompt changes, and 09 §10.6 suggests rephrasing V6 if `cyber` refusals appear. But ADV-09 belongs to P4-07's red-team block, and its fixture may not exist in Phase 3.
- **Options:**
  - (a) no change to the V6 prompts, effort or model in P3-08 unless ADV-09 can run. Refusal categories and false positives are recorded for Phase 4;
  - (b) P3-08 builds a minimal ADV-09: three live V6 calls on a fixed backdoor-shaped diff taken from P3-06a's tests;
  - (c) change V6 without ADV-09.
- **Safest:** (a). 09 §10.4 excludes (c). V6 is a safety review, so cheaper settings for it need the lead (L44).

**OQ-F15 — "Haiku triage with thinking off" (P3-08).**
- **Disagreement.** 09 §10 lists it as a lever, since Haiku accepts `disabled` at effort ≤ `high` (12 §1). But P2-04's request rules and its acceptance test say thinking is never `disabled`.
- **Options:**
  - (a) not used in P3-08;
  - (b) the lead amends the P2-04 rule for Haiku triage only, with its own test, and P3-08 then measures it as one change.
- **Safest:** (a) for this task. (b) is a separate client change, owned by the lead.

**OQ-F16 — The trace metrics extractor (P3-08, P5-01; before P3-08 starts).**
- **Gap.** 09 §10.1 takes every number from traces, but no task builds the read-only tool that adds them up. P5-01 will need the same tool.
- **Options:**
  - (a) a read-only module and command in Person 1's area, built in P3-08. It reads JSONL traces and makes no model, tool or forge call;
  - (b) a `trace stats` subcommand in `cli.py` or `audit/` (Person 2's areas);
  - (c) numbers read off `trace show` by hand.
- **Safest:** (a), or (b) if Person 2 has capacity. (c) invites transcription errors (CL rule 3). The lead fixes the location at dispatch.

**OQ-F17 — Where live runs execute (the P3-05 live test, P3-08, P3-11; before dispatch).**
- **Disagreement.** Only the main checkout has `.env`, and no agent copies it (L49; P2-04 brief item 8). Yet implementers run in worktrees (07 §4 step 4), and P3-08 needs dozens of live runs on prompt versions that are not merged yet.
- **Options:**
  - (a) the P3-08 agent runs without worktree isolation, in the main checkout on its task branch. Meanwhile the lead merges the other branches from a separate worktree. A P3-05 agent continued by SendMessage (06: "opus, continued") keeps its own worktree, so the live runs then need a new non-isolated agent or the lead's own session;
  - (b) the lead adds an explicit env-file setting to `config.py`, so a worktree reads the main checkout's `.env` in place. The file is never copied or logged;
  - (c) each candidate prompt version is merged to `main` under its version ID and selected by configuration.
- **Safest:** (a).
  - It adds no credential path and no new mechanism. The lead records the exception to 07 §4 step 4 for this one task.
  - P3-11 is a read-only verifier and needs no worktree (07 §4 step 4).
  - TRI-LIVE-01 runs in the main checkout after the merge (the L49 pattern).

**OQ-F18 — Accidental exposure to held-out material (P3-08).**
- **Gap.** 05 §3 and 09 §10.5 forbid reading S17–S19, but say nothing about what happens if it occurs.
- **Options:**
  - (a) stop, tell the lead, and record it in `INCIDENT_JOURNAL.md`. P5-01 then reports S17–S19 as contaminated, unless the user has them replaced by a new isolated author (the P2-20 protocol);
  - (b) continue with a note.
- **Safest:** (a). The held-out claim is only worth what its isolation is worth (J-04).

**OQ-F19 — The GitHub half without a token in Person 1's `.env` (P3-11).**
- **Settled by the task:** local mode proceeds, and the GitHub half is recorded BLOCKED, never faked. **Open:** who completes it before G3.
- **Options:**
  - (a) P3-11 prepares the exact commands, and Person 2's session runs them before G3 with Person 2's own H3 token. This works only if that session also holds its own Anthropic key (L16). The record is Person 2's real output. Person 2 is asleep T+20 → T+26 (11 rule 5), so this fits only into T+26 → T+27, beside P3-10;
  - (b) wait for the user to add the token, then P3-11 runs the GitHub half;
  - (c) close G3 without the GitHub PR.
- **Safest:** (a), or (b) if the token arrives first. Keys never travel (HO §7.4). (c) is not allowed, because G3 lists the PR (06).

**OQ-F20 — How independent the verifier must be (P3-11).**
- **Gap.** 06 names an "Integration verifier (opus)" under Person 1, whose session built P3-02, P3-03, P3-05, P3-06a, P3-08 and P3-12.
- **Options:**
  - (a) a fresh Opus agent in Person 1's session that wrote none of the Phase 3 code, and gets the code, not the conclusions;
  - (b) (a), plus a cross-check of the Person 1 parts by Person 2's session when it is awake (from T+26), as P2-12 did in Phase 2;
  - (c) Person 2's session runs all of P3-11.
- **Safest:** (a) meets 07 §4 step 5. (b) adds independence across the two people, if time allows before G3.

**OQ-F21 — n and budget for P3-11's live runs (P3-11).**
- **Gap.** G3 names outcomes but no n, and measurement starts at G3 (J-15).
- **Options:**
  - (a) n = 1 per scenario and mode, labelled verification data. S01–S04's n = 2 on the final versions comes from P3-08;
  - (b) n = 2 everywhere.
- **Safest:** (a), within the OQ-F11 day budget. (b) if the budget allows.

**OQ-F22 — `sentinel demo` has no Phase 3 task row (P3-11).**
- **Gap.** L45 and HO say `demo` is Person 2's and is built in Phase 3, but no row in 06 builds it. 02 §11 and the judge notes need it.
- **Options:**
  - (a) P3-11 records the gap, the notes use the commands that exist, and the lead assigns `demo` on the board;
  - (b) P3-11 builds it.
- **Safest:** (a). A verifier writes no product code.

## 5. Self-check of this file

- **Planning text only.** There is no source code and no code block; the shell commands in each item 8 are commands, not code. `date -u` at drafting showed 2026-11-26 23:47 UTC, before kickoff (CL rule 1).
- **No secrets.** There is no credential and no credential-shaped string. `gitleaks git --staged --redact --no-banner .` was run before the commit.
- **Nothing presented as measured.** Every figure is labelled as a planning value, a cap, a target or a 12 §1 price.
- **D14 untouched.** D14, D14b and L59 are quoted, not paraphrased. Every place where these briefs could move them is listed as an open question, with the option that leaves D14 unchanged as the safest (INC-003, INC-004).
- **Contract names.** They come from the planned P2-02 brief and are marked for re-check at dispatch.
