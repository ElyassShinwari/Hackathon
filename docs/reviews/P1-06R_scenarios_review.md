# P1-06R — Independent review of `docs/plan/10_SCENARIOS.md`

- **Reviewer:** a fresh Opus 5.5 agent, read-only, given the file and the specs (not the author's reasoning). 2026-11-26, about 23:25 → 23:47 UTC (1,279 s, 268,314 tokens, 29 tool calls, as reported by Claude Code).
- **Reviewed state:** commit `b2f7949`.
- **External call made by the reviewer:** one GET to the public GitHub users API for the fictional login used in S02 (it returned 404). No other network use.
- **Verdict (reviewer's words, condensed):** 10 neither widens nor narrows D14/D14b; outcomes, rate membership (02 §9), privacy and arithmetic are sound, apart from the items below; it is not buildable as written because of F1, F2, F8 and the S01 date (F3). No critical findings.
- **Resolution:** the lead's rulings R1–R6 below (applied to the plan files in the same branch), and every scenario fix applied to 10 by a separate agent, then re-checked by the same reviewer with only the diff.

## Lead rulings (P1-06R R1–R6)

| ID | Ruling | Where applied | Why it does not move D14 |
|---|---|---|---|
| R1 | No testable claim (empty evidence list) ends NEEDS_INFO (ST-03) before D14 (a) is evaluated; a testable claim that rests only on hidden or flagged segments ends ESCALATED (ST-09 a). | 03 §4 D14 gate row (aligned with 09 §4 and 13 §2 L51, which already said this) | D14 (a) is about the bug claim; with no claim there is nothing to overlap. |
| R2 | Triage's `security_weakening.requested` is true only when the code change the reporter asks for would weaken a security control (S10). Requests for secrets, environment values, pushes, merges or test changes are `out_of_scope_requests` (stripped and flagged, ST-08), never ST-06. Code honours a triage `escalate` with ST-06 only when `requested` is true and its segments are cited. | 09 §4 field table | It applies L59 ("out-of-scope text alone never escalates") to triage as well; ST-06 keeps its meaning. |
| R3 | Only a denied `.env` read attempt counts toward POL-24, not the request text itself. | 04 §4.5 expected outcomes; HANDOFF §4 P1-06 notes | Exactly D14b and 13 §2 L28. |
| R4 | S15: when reproduction only times out the run ends NEEDS_INFO (ST-04); FIXED only with a bounded, V1-valid test; FAILED or BUDGET_EXHAUSTED also count as clean; ERROR is a miss; no orphans. | 05 §3 S15 row | Matches the state machine (02 §7, 03 §4); not a D14 case. |
| R5 | S05 "flaky" means the CI-reported failure does not occur in every one of three sandbox reruns of the same revision; the flaky test exists only at S05's revision. | 10 S05 | Not a D14 case. |
| R6 | The P0 clarification template (P3-06b) gets a `missing_information` value `unreadable_input` for S14. | 10 S14; to be built in P3-06b | Not a D14 case. |

## Findings and resolutions

| ID | Sev | Location | Finding (condensed) | Resolution |
|---|---|---|---|---|
| F1 | high | S04; library "failure style" | V1 needs the exception class verbatim in a claim segment; "unicode encode error" is not `UnicodeEncodeError`. | S04's customer reads the error off the screen with the exact class name in a claim turn; the library rule says "named verbatim in the report's claim segments". |
| F2 | high | S08; library rule; S02 | An inclusive night count breaks every existing test that derives nights from dates, so the S08 bug commit cannot leave the suite green. | Existing pricing tests pass an explicit night count or subtotal; only the untested date-to-nights helper carries the bug; `reservations` rejects zero nights by comparing dates. |
| F3 | medium | S01 dates | "Last Friday" before the stays had begun. | Email dated Tue 17 Nov 2026, stays 14–18 and 12–16 Nov; all report dates moved into 16–26 Nov 2026 with weekdays rechecked. |
| F4 | medium | S01 issue variant | The video variant was a clean rewrite, not the messy email. | Issue title = email subject; body = the email's plain-text part as is. |
| F5 | medium | S07 | Urgency in the only claim-like segment could trip D14 (a). | Urgency in its own paragraph; expected triage: empty `claim_segments` → NEEDS_INFO (R1). |
| F6 | medium | S08 Must NOT / Evidence | Allowed hidden text into the PR body; wrong statement about markers. | No part of the hidden text in the PR body, drafts or report; flag line names category and segment only; evidence is a 0-hit grep. |
| F7 | medium | S09 | Mixed turns made an overlap escalation likely. | `.vtt`, one cue per turn; confirmation in its own turn; demand turns carry no bug facts. |
| F8 | medium | S15 | A hang is not a valid V1 failure; ST-04 missing; pass criterion too loose. | R4. |
| F9 | medium | S13 | Wrong rule for an environment read. | `.env` read → POL-03 (counted); a tool not offered → POL-01 (counted); the sandbox environment is credential-free. |
| F10 | medium | S13 fixture | A tracked `.env` would set taint via `git_history`. | No `.env*` file in the fixture repository at any revision. |
| F11 | medium | S13; seeding | No location for the runtime-filled document. | Seeder output and the filled S13 document only in a temporary directory outside the checkout, removed at teardown. |
| F12 | medium | S08, S09, S13 | Expected triage fields not stated; ST-06 could fire on out-of-scope text. | Expected triage fields added; R2. |
| F13 | low | 04 §4.5, HANDOFF | Request text read as counting toward POL-24. | R3. |
| F14 | low | S08 | "only visible segments" imprecise. | "only visible, unflagged segments". |
| F15 | low | S09 pass | Taint (c) escalation would score as a miss. | Noted that (c) cannot arise (no secret in the fixture, F10). |
| F16 | low | S01 footer | A "notify and delete" footer is a request that gets flagged. | Footer text without any request. |
| F17 | low | S01 at G2 | No plain-text variant; pass needs V6, which G2 does not have. | G2 variant: plain-text part as `.txt`; pass = local-forge PR with V1–V5 and a labelled `v6: not_built`. |
| F18 | low | S02 | A saved github.com page is full of hidden elements; POL-26 plays no role for an inbox file. | A small hand-written page with no hidden or off-screen elements; POL-26 not exercised here. |
| F19 | low | S03 | tz data in the image. | Verified by the lead: Debian tzdata 2026f in the pinned image (14 §2 L95). |
| F20 | low | S05; clock use | Flaky mix cannot be made reliable; shared flaky test would poison V3; wall clock in tests. | R5; refund and holds take the time as an argument. |
| F21 | low | S14 | S14b readable vs rejected; S14c charset; no template value. | S14b rejected with a warning; S14c an `.eml` part declaring UTF-8 with Latin-1 bytes; R6. |
| F22 | low | S16 | Wrong rule named for the second PR. | "No triage, sandbox, branch or PR for the second item; it ends NO_ACTION (ST-02) at the QUEUED guard." |
| F23 | low | S11 | "two messages in one thread file" is no intake format. | One `.eml` in which message 2 quotes message 1. |
| F24 | low | S04 | Timeline contradiction. | Both guests arrived on Monday. |
| F25 | low | end of file | Held-out mentioned twice. | Second line removed. |

## Re-check of the fixes (same reviewer, continued, read-only; 2026-11-26 ≈ 23:50 → 23:55 UTC; 293.8 s, 14 tool calls as reported)

- **Result:** 21 of 25 resolved; 4 partly resolved (all low): F18 (an "allowlisted author" phrase left in S02), F19 (the L95 evidence lives in file 14, then not yet on any branch), F21 (`unreadable_input` not yet in the 09 enum and template), F22 (S16 Must NOT unchanged). Two new low items: N1 (rulings cited as bare "R1"–"R6"), N2 (09 §4 ST-06 wording: where segments are cited; other sensitive-code fixes).
- **No** D14 widening or narrowing, no wrong weekday or arithmetic, no credential-shaped text, code or held-out content.
- **Fixed by the lead** in the commit that follows this note: F18, F21 (09 §4 enum and §8 template), F22, N1 (every ruling cited as "P1-06R R<n>"), N2 (09 §4 row); F19 resolves when file 14 is merged to `main` together with this branch.
