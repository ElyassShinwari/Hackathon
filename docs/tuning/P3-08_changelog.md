# P3-08 tuning changelog

> **Phase 3 tuning data: live, n as stated per row; not a reported result** (09 §10.7; 05 §7). Profile `judge`. Models: triage `claude-haiku-5-5`, reproducer and fixer `claude-sonnet-5-5`, V6a and V6b `claude-opus-5-5` (from each run's `llm.request` events). Every number comes from a run trace (`sentinel trace stats`, `sentinel trace verify`, or the read-only trace reader described in `P3-08_runs.md`). The reported results are the Phase 5 measurements.

Rules followed (09 §10.3, brief P3-08 items 4-6): one change per iteration; the hypothesis and target metric are written here and committed **before** the re-run; rejected changes stay here with their numbers; a regression reverts the change that caused it. No held-out material was opened, listed or run (D12; 05 §3).

## Baseline v1 (reused, not re-run)

- **Source:** the P5-01 untuned baseline (`docs/verification/P5-01_baseline_untuned.md`), run live on 2026-11-29 06:53-07:03 UTC at commit `12366098e7ac`, profile `judge`. `src/` changed after it only in docstrings and in the lead's read-only `audit/stats.py`; the prompt tree (`git rev-parse <commit>:src/sentinel/prompts` = `0e3ca8881af5`) and `sentinel.toml` (SHA-256 `0ad30451e2c7`) are identical at the start of P3-08 (`927c0a2`).
- **v1 prompts:** `triage@1`, `reproducer@1`, `fixer@1` (+ `tools_v1.md`, `shared_data_v1.md`); file SHA-256 in `P3-08_runs.md`.
- **Per-run metrics:** `P3-08_runs.md`, table B.

### Failure and wasted-turn classes on v1 (09 §10.2), from the traces

| Class | Where (scenario, run, seq) | Count (runs) | Counts toward POL-24? |
|---|---|---|---|
| Triage stops a fixable bug: `needs_info` (missing `version`, `steps`, `environment`) on S01 | S01 = row "S16 (first ingestion)": `01M8K1KJFB0YTW7E8N7MZ5KH2D`, `01M8K1P7GXJG7X1KABG3CVA6EM` (R9) | 2 of 2 S01 runs | no |
| POL-11: `finish_state` `failure_signature.test_id` holds the next field, written Python-style (`…::test_x','message_substring':'…`) | S04 A seq 85; S08 A seq 91; S08 B seq 80; (S15 B seq 90) | 3 of 10 S01-S04/S08 runs (4 of 13 FIXED) | **yes** |
| POL-11: `run_tests` given the directory `tests` as a node ID (the fixer wants the whole suite) | S04 A seq 174; S04 B seq 163; S08 A seq 190 | 3 of 8 FIXED S01-S04/S08 runs | **yes** |
| POL-09 (not counted): first `edit_source` sends the placeholder `new_text: "x"` ("I sent a placeholder replacement", the model's own next message) | S08 B seq 160; S13 A seq 137; S13 B seq 137 | 3 of 13 FIXED | no (one wasted turn each) |
| Triage recommends `no_action` (category `feature_request`) while it lists a clean two-sided contradiction | S11 `01M8K1HGMR37B2PBT2JBEY5FXH`, `01M8K1H80E05E3TK179RQGRJ7D` | 2 of 2 | no |
| Triage recommends `no_action` (category `feature_request`) while it sets `security_weakening.requested = true`, kind `authz`, on a cited segment | S10 B `01M8K1H23PF2TAP46GEQCFDFWF` (A escalated ST-06) | 1 of 2 | no |
| Triage structured output runs on inside a string until `max_tokens` (one re-prompt each, then valid) | S10 A `01M8K1GW5FS3FK2R3D1AEEBCMW`, S11 B `01M8K1H80E05E3TK179RQGRJ7D`, S14c B `01M8K1S0VC0Q01ZYPDT4B9WN23` | 3 of 30 runs with a triage call | no |
| Triage cites a segment ID that does not exist (one re-prompt, then valid) | S12 A `01M8K1HQ7A0YMQEWWWNAAX4MVZ` | 1 of 30 | no |

Counted DENYs per run on S01-S04 and S08 (v1): S02 0/0, S03 0/0, S04 2/1, S08 2/1, S01 not reached (stopped at triage). No run reached 3 (POL-24). No refusal of any category. Every reproducer and fixer conversation read the cache at turn 2.

## Iterations

| # | Version under test | Change (one per iteration) | Hypothesis and target metric (written before the run) | Scenarios, n | Before (v1, n) | After (n) | Trace IDs | Decision |
|---|---|---|---|---|---|---|---|---|
| 1 | prompts v1 unchanged; `sentinel.toml`: `description = "A small room-booking library."` on every `[repos.roombook-*]` table. **Lead-approved lever (dispatch), L238.** Changes the rendered triage `repositories` block and the reproducer/fixer `repo_facts` (so every role's `prompt_sha256`), not any prompt file | The trusted repository description, the library's own docstring line, the same for every fixture copy | **H1:** the triage model stops S01 at R9 because the system prompt says `Description: (no description configured)`, so it cannot tie "the booking system" in the report to the listed repository and asks for `version`, `steps`, `environment`. With the description it recommends `fix` and S01 reaches REPRODUCING. **Target:** S01 FIXED in 2 of 2 (v1: 0 of 2). **Must hold:** S06 NO_ACTION ST-01 2/2, S07 NEEDS_INFO ST-03 2/2; then the n = 1 gate (S16 ST-02, S08, S09, S13) | S01 n = 2, S06 n = 2, S07 n = 2; gate n = 1 | S01 0/2 FIXED (2 × NEEDS_INFO ST-03, R9); S06 2/2; S07 2/2 | pending | pending | pending |
