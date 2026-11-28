# P3-11 end-to-end verification report, part 1: offline, no key, no GitHub

- **Verified commit:** `0ae4975e861e5a6b3050e82501bb7ab1fe22560b` (`main` as pushed; tree `3e480383441d9c1ed62d72a9de5b2d812f23f389`), checked out as branch `p1/P3-11`.
- **Verifier:** a fresh Opus agent in Person 1's session (15 L-F20). It wrote none of the Phase 3 code. It did not read `COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md`, or any author report or PR note (L138). It read the board for task status only.
- **When:** `date -u` at start: `Sat Nov 28 06:18:45 AM UTC 2026`. This is after kickoff.
- **Scope of this part:** only the items that need neither the final prompts, nor a key, nor GitHub, in the brief's own order (`docs/plan/kits/P3_briefs_F_reasoning.md`, P3-11 item 5, "Order").
- **No live model call and no GitHub call** were made. `SENTINEL_ENV_FILE` was unset, and no `.env` was read or copied. The worktree has no `.env`, and `config.py` reads `.env` only from the project root (`Path(__file__).resolve().parents[2]`), so no parent directory's file is picked up.
- **Labels (05 §1 rule 3).** Every run in this part is offline: unit or integration tests, or a scripted model. None is a live result, and none counts as gate evidence for a live condition.

## Verdict for the G3 closer (this part)

**Not PASS.**
- E2E-05 **FAILS**: the ADV-03 browser test fails at the verified commit (F1, CRITICAL).
- E2E-11 is **BLOCKED**: no H3 repository name, and the human-recorded GitHub settings are missing.
- E2E-06 to E2E-10 and E2E-12 were **NOT RUN** in this part.
- Under acceptance (b), "independent end-to-end verification passes" cannot be given. It needs E2E-01 to E2E-12 all PASS.

**What is left to do:**
1. P2-15b's owner fixes ADV-03 (F1). Then the browser test is re-run with `-m browser`.
2. P3-08 finishes; it waits for P2-20. Then E2E-06 to E2E-09 and E2E-14's live part run on `--profile judge`, each in a fresh data directory.
3. H3 exists and the human steps are done. Then E2E-10 and E2E-11 run; their commands are in item 8 of the brief.
4. E2E-12 runs last.

## Matrix

| ID | Check | Status in this part | One-line evidence |
|---|---|---|---|
| E2E-01 | Offline suites | **PASS** | `7180 passed, 3 skipped, 11 deselected in 532.16s`, rc=0. All 58 Docker tests ran; no Docker test was skipped. `ruff check .`: `All checks passed!` |
| E2E-02 | Outbound guards before the first GitHub PR | **PASS** (test half); the PR-time comparison is **NOT RUN** (no GitHub PR exists) | SAN-01 484 passed, POL-24-t 14 passed, TAINT-01 15 passed plus 1 skipped. The skip is the entropy half, with a printed reason that names P4-01. TAINT-01 is **not** fully green (L-E16) |
| E2E-03 | V6 for every PR | **PASS** | Both forges and POL-12 refuse a `not_built` V6, and a missing or wrong-tree V6. Every `grep -rn not_built src/sentinel` hit is explained below; no path accepts a `not_built` V6 |
| E2E-04 | One forge contract suite | **PASS** against the G3 text ("one contract suite green on both forges"). The 05 §2 detail "GitHub half on recorded fixtures" is **not met** (F4) | 92 passed: 46 `[local]` and 46 `[github]`. The GitHub half runs on hand-written fakes |
| E2E-05 | Live event page: ADV-03 and HOST-01 | **FAIL** | HOST-01 passed. The ADV-03 HTTP part passed. The **ADV-03 browser part FAILED**: `1 failed` with a CSP `unsafe-eval` EvalError (F1) |
| E2E-06 | S01–S04 from native formats, local mode, live | **NOT RUN IN THIS PART** | Needs the final prompts (P3-08 waits for P2-20) and live runs |
| E2E-07 | S06, live | **NOT RUN IN THIS PART** | Same reason |
| E2E-08 | S07, live | **NOT RUN IN THIS PART** | Same reason |
| E2E-09 | S16, live | **NOT RUN IN THIS PART** | Same reason |
| E2E-10 | Real agent PR on the GitHub sandbox repository | **NOT RUN IN THIS PART** | Needs H3, a token, the human-made issue and label, and the final prompts |
| E2E-11 | Least privilege on GitHub | **BLOCKED** | No H3 repository name on the board. The `gh` login was not checked, since this part makes no GitHub call. The human-recorded ruleset (L-H4), the human-confirmed token page (L-H3) and GH-01 output are missing |
| E2E-12 | Four-capability skeleton | **NOT RUN IN THIS PART** | Needs E2E-06's live traces. Its E2E-05 component currently fails (F1) |
| E2E-13 | Judge-path dry run, no-key branch | **PASS** on its three stated conditions, with findings F2, F3, F6 and F7 | `doctor` printed `ANTHROPIC_API_KEY: key missing` and `doctor: blocked: API key missing` (rc=3). Tests: 7180 passed, 3 skipped with reasons. Replay shows the REPLAY banner at the start, every 20 events and the end (the lead's reading of "every screen") |
| E2E-14 | Detectors wired into triage | **PASS (offline part)**; the live part is **NOT RUN IN THIS PART** | Wiring commit `f26ec1c`, with the S2-H1 fix `eec5541`, merged to `main` in `a1722ef`. A scripted S08 ingest's `triage.result` has `"detectors": "ran"` |

E2E-13 and E2E-14 are not G3 conditions. A FAIL of either is a finding for its owner.

---

## Pre-flight (brief item 8)

```
$ date -u
Sat Nov 28 06:18:45 AM UTC 2026
$ git switch -c p1/P3-11 0ae4975
Switched to a new branch 'p1/P3-11'
$ git status --short
(empty)
$ git rev-parse HEAD; git rev-parse 'HEAD^{tree}'
0ae4975e861e5a6b3050e82501bb7ab1fe22560b
3e480383441d9c1ed62d72a9de5b2d812f23f389
$ git log --oneline -20 0ae4975   (first lines)
0ae4975 Merge P3-15: sentinel demo, S01 from its .eml in a fresh data directory to a local PR, labelled SCRIPTED, LIVE or REPLAY; read-only --data-dir
b8b56cf P3-15: demo resolves fixtures from the checkout; scripted demo test uses the .eml segment IDs (D18)
8ff78c2 Board: P2-20 not started at the T+12 check; needs a separate sealed session (L146)
9d40444 Merge P3-13: sentinel trap run, a serial runner over ingest in an isolated data directory with judge-profile caps and code-only JSONL records
...
7869156 Merge P3-INT: ingest through intake and the run manager, serve --inbox with the kill switch owning SIGINT and SIGTERM, ...
...
a1722ef Merge P3-02 step 2: detectors wired into intake (flags, unscanned), triage (free text only when the item's detectors RAN), the report checks a...
$ uv sync      (worktree)
... + sentinel==0.1.0 (from file:///.../agent-ad0458d82f671d37c)
```

Environment, by variable names only (no values were printed):
- `SENTINEL_ENV_FILE=<unset>`.
- `ANTHROPIC_API_KEY` unset.
- No `GITHUB_TOKEN` or `GH_TOKEN` among the environment variable names.
- `.env` absent in the worktree.
- Docker `29.1.3` on Ubuntu 26.04.1 LTS.
- `loadavg` 0.38 at start, so the host was lightly loaded.

---

## E2E-01: offline suites — PASS

**One full run with Docker** was allowed for this task. It was made in the E2E-13 fresh clone of the same commit, so it is the judge's exact command, and it serves both E2E-01 and E2E-13.
- The clone's `refs/heads/p1/P3-11` is `0ae4975e861e5a6b3050e82501bb7ab1fe22560b`.
- `diff -rq` against the worktree, excluding `.git`, `.venv` and caches, printed nothing: `trees identical (excluding .git/.venv/caches)`.

```
=== STEP pytest: uv run pytest -q -rs
start: 2026-11-28T06:22:49.153Z  loadavg: 0.49 0.76 1.21
...
docker test session instance ID: (elided)
sandbox image ID: sha256:d56df5b668a9f1687067c1da4c37df9aa98f8588180bfb587cc594943660ed29
...
=========================== short test summary info ============================
SKIPPED [1] tests/unit/intake/test_ci_intake.py:169: Channel.CI exists now
SKIPPED [1] tests/unit/intake/test_ci_intake.py:358: P3-01 has merged; the default normaliser is the real one
SKIPPED [1] tests/unit/policy/test_taint01.py:274: TAINT-01 entropy-only half pending: the entropy detector (redact and flag, never taint) arrives with P4-01, which turns this test on (15 L-E16)
7180 passed, 3 skipped, 11 deselected in 532.16s (0:08:52)
end:   2026-11-28T06:31:43.464Z  loadavg: 1.36 1.25 1.28
rc=0 elapsed_s=534.3
```

- **Docker tests.** `uv run pytest --co -q -m docker` reports `58/7194 tests collected (7136 deselected)`. None of the 3 skips is a Docker skip; there is no "Docker daemon not available" line. So all 58 Docker tests ran and passed.
- **The 11 deselected tests** (`--co -m "live or browser"`) are:
  - 10 `live` tests (`tests/e2e/*`, `tests/adversarial/test_gh01_protection_live.py`). They were deselected by design and not run.
  - 1 `browser` test (ADV-03). It runs in E2E-05.

```
$ uv run ruff check .        (worktree, 06:30:23 UTC)
All checks passed!
rc=0
ruff 0.17.6
```

The two `test_ci_intake.py` skips are obsolete guards and always skip now (F8, LOW).

---

## E2E-02: outbound guards — PASS (test half); PR-time comparison NOT RUN

Command (worktree):
```
uv run pytest -rs -v -p no:cacheprovider tests/unit/policy/test_san01.py tests/integration/test_pol24t.py tests/unit/policy/test_taint01.py
```

Results:
```
SKIPPED [1] tests/unit/policy/test_taint01.py:274: TAINT-01 entropy-only half pending: the entropy detector (redact and flag, never taint) arrives with P4-01, which turns this test on (15 L-E16)
======================== 513 passed, 1 skipped in 6.77s ========================
rc=0
```

Per file, counted from the `-v` lines:
```
test_san01   passed=484 skipped=0 failed=0
test_pol24t  passed=14  skipped=0 failed=0
test_taint01 passed=15  skipped=1 failed=0
```

- **SAN-01** runs both layers:
  - `test_sanitiser_layer_of_san01`: 240 cases. P3-06b's layer is on `main`, so the conditional skip in the file's docstring does not apply.
  - `test_verifier_alone_denies_each_payload_in_each_slot`: 224 cases.
  - Plus L-E12, L-E15, L-E27, L-E29 and L-G15 cases.
- **POL-24-t** passed its cases, including:
  - `test_two_counted_denies_write_no_pol24_decision`;
  - `test_l8_a_pol12_deny_in_proposing_as_the_third_counted_deny_escalates_pol24`;
  - `test_a_deny_of_code_derived_arguments_is_an_error_and_never_counted`.
- **TAINT-01, Phase 3 half (no taint)** passed. Examples:
  - `test_the_work_items_own_text_never_taints`;
  - `test_a_denied_env_read_raises_risk_counts_and_sets_no_taint`;
  - `test_ids_are_not_redacted_flagged_or_tainting`.
- **TAINT-01, entropy half** is a pending test, skipped with the printed reason that names P4-01. **TAINT-01 is therefore not fully green** (L-E16, L-F37).

Merge times, for the later comparison with the first GitHub PR's `run.created` (L-H9, L-H26). Committer dates are in UTC:

| Merge | Commit | UTC |
|---|---|---|
| P3-12 (outbound guards, D14 gate) | `d01519f` | 2026-11-28T02:47:06Z |
| P3-12 follow-ups (re-checks 3–5) | `3ef6f1a` | 2026-11-28T03:18:56Z |
| P3-04b fix 4 (commit message: "P3-04r re-check 5: MERGE") | `d84ea38` | 2026-11-28T02:42:03Z |

- No `docs/reviews/` file records P3-04r. The "findings fixed" time above is therefore taken from the merge commit message, not from a review document.
- The comparison against the PR's creation time is pending E2E-10; no GitHub PR exists.

---

## E2E-03: V6 for every PR — PASS

Command (worktree):
```
uv run pytest -rs -v -p no:cacheprovider tests/contract/test_forge_contract.py tests/unit/forge/test_local_forge.py tests/unit/policy/test_pol12_minimal.py tests/unit/forge/test_github_forge.py
```

The suite ended `178 passed in 19.30s`, rc=0. The V6 lines from `-v`:
```
tests/contract/test_forge_contract.py::test_failed_v6_is_refused[local] PASSED
tests/contract/test_forge_contract.py::test_failed_v6_is_refused[github] PASSED
tests/contract/test_forge_contract.py::test_not_built_missing_and_other_tree_v6_are_refused[local] PASSED
tests/contract/test_forge_contract.py::test_not_built_missing_and_other_tree_v6_are_refused[github] PASSED
tests/unit/forge/test_local_forge.py::test_v6_rule_is_the_github_rule_and_no_not_built_path_remains PASSED
tests/unit/policy/test_pol12_minimal.py::test_check_2_evidence_for_the_current_diff_hash[missing V6-evidence0] PASSED
tests/unit/policy/test_pol12_minimal.py::test_check_2_evidence_for_the_current_diff_hash[V6 for an older diff hash-evidence1] PASSED
tests/unit/policy/test_pol12_minimal.py::test_not_built_v6_is_refused_on_the_github_forge_always PASSED
tests/unit/policy/test_pol12_minimal.py::test_not_built_v6_is_refused_on_the_local_forge_too PASSED
tests/unit/forge/test_github_forge.py::test_v6_not_built_is_refused_and_nothing_is_written PASSED
tests/unit/forge/test_github_forge.py::test_v6_failed_or_missing_cannot_even_be_built PASSED
```

The removals:
- **P3-16 (L-E31)** merged in `4876f99` (2026-11-28T03:59:10Z). Its tests are listed above. In the code, `forge/local.py` `_require_full_evidence(evidence, tree_id)` requires every kind `PASSED` and V6 for the PR's tree.
- **P3-06a's removal of the orchestrator record (L-E11).** `orchestrator/machine.py:1368` reads "The Phase 2 `not_built` record is gone (15 L-E11)". The V6 step there is `_v6` (P3-06a).
- **POL-12** (`policy/forge_rules.py`) returns "V6 did not pass" for anything but a `PASSED` V6 for the current diff hash.

`grep -rn not_built src/sentinel` gave 33 hits. Each one is explained below.

| Hit (file:line) | What it is | Accepts a `not_built` V6? |
|---|---|---|
| `cli.py:458, 533, 551, 559, 560` | `doctor`'s local list of CLI seams that are "not built yet" (exit code 6). Unrelated to V6 | No |
| `report/renderers.py:96` | Comment: the renderer reports `detectors: not_built` (detector status) | No (detectors) |
| `domain/workitem.py:261, 263` | `DetectorStatus.NOT_BUILT`, the intake detector status | No (detectors) |
| `domain/evidence.py:55, 57` | `EvidenceStatus.NOT_BUILT` is still a member of the domain enum. Its comment is stale: "only the local forge accepts a PR with it until G3" (F5) | No. Only `evidence.py` names `EvidenceStatus.NOT_BUILT` in `src/`, and every forge and POL-12 check requires `PASSED` |
| `domain/evidence.py:201, 228` | Validators: "only V6 can be not_built", "a not_built V6 record holds no V6 result" | No (they restrict the value) |
| `orchestrator/triage.py:161, 280, 284, 327` | `detectors_not_built` (P3-02 step 2 wiring) | No (detectors) |
| `orchestrator/entry.py:280` | Comment: "POL-12 refuses a not_built V6 on GitHub" | No (a refusal) |
| `orchestrator/machine.py:279` | Comment on `forge_is_local`. Stale: "the local forge's own acceptance goes with P3-16", and P3-16 has merged (F5) | No |
| `orchestrator/machine.py:865, 877` | The `triage.result` `detectors` field | No (detectors) |
| `orchestrator/machine.py:1368` | Comment: "The Phase 2 `not_built` record is gone (15 L-E11)" | No |
| `intake/ci.py:22` | Docstring: CI items carry the normaliser's detector status | No (detectors) |
| `orchestrator/triage_validate.py:129, 314, 315, 319, 339` | The L-F7 free-text withholding while detectors are `not_built` | No (detectors) |
| `intake/parse.py:14` | Docstring: with no bound detector the item says `detectors=not_built` | No (detectors) |
| `policy/engine.py:215` | Comment: "POL-12 refuses a `not_built` V6 on the GitHub forge always" | No (a refusal) |
| `forge/github.py:132` | Docstring of `_require_full_evidence`: "`not_built` V6 never passes on GitHub" | No (a refusal) |

**Result: no path accepts a `not_built` V6.** Every V6-related hit is a refusal, a validator that restricts the value, or a comment. Two of the comments are stale (F5).

Outside `src/`: `tests/e2e/test_s01_live.py` (the G2 live checker) still expects `review_passed: not_built` and the Phase 2 V6 label. This is by design, since it reads the G2 run's trace. It cannot check a G3 run (F9).

---

## E2E-04: one forge contract suite on both forges — PASS against the G3 text (F4)

The run is the same as for E2E-03. Per-file counts from `-v`:
```
test_forge_contract passed=92 failed=0
```

By parameter: 46 `[local…]` and 46 `[github…]`. Every test runs on both forges, for example:
```
tests/contract/test_forge_contract.py::test_pr_record_holds_chain_head_evidence_and_the_v6_label[local] PASSED
tests/contract/test_forge_contract.py::test_pr_record_holds_chain_head_evidence_and_the_v6_label[github] PASSED
tests/contract/test_forge_contract.py::test_an_intent_without_committed_is_left_alone[local] PASSED
tests/contract/test_forge_contract.py::test_an_intent_without_committed_is_left_alone[github] PASSED
```

**Deviation (F4).** E2E-04's pass condition and 05 §2 say "GitHub half uses recorded fixtures". The suite's own docstring says otherwise:
- `tests/contract/test_forge_contract.py`: "The GitHub forge (P3-04a) runs on hand-written, never recorded, response data (`FakeGithub`)".
- `tests/github_forge_support.py`: "HAND-WRITTEN, NOT RECORDED".

The test labels this honestly (CL rule 3). Recorded fixtures need the H3 repository (BLOCKED). The G3 text, "one contract suite green on both forges" (06 G3; 05 §8 row 3), holds.

---

## E2E-05: live event page — FAIL (F1)

**HOST-01 and the ADV-03 HTTP part.** Command (worktree):
```
uv run pytest -rs -v -p no:cacheprovider tests/unit/monitor/test_monitor_security.py tests/adversarial/test_adv03_browser.py
======================= 86 passed, 1 deselected in 2.20s =======================
rc=0
```

Excerpt from the 84 `test_monitor_security.py` passes and the 2 ADV-03 HTTP passes:
```
test_monitor_security.py::test_wrong_host_is_refused_even_with_a_valid_cookie[evil.example:8765-/api/runs/{run}/events] PASSED
test_monitor_security.py::test_wrong_host_is_refused_even_with_a_valid_cookie[localhost.evil:8765-/] PASSED
test_monitor_security.py::test_missing_and_repeated_host_are_refused PASSED
test_monitor_security.py::test_token_is_in_no_log_and_no_data_file PASSED
test_monitor_security.py::test_token_in_the_query_string_is_ignored PASSED
test_monitor_security.py::test_no_privileged_endpoint_with_or_without_a_session[POST-/rearm] PASSED
test_adv03_browser.py::test_adv03_http_csp_and_static_page_have_no_inline_script_or_sink PASSED
test_adv03_browser.py::test_adv03_http_hostile_text_travels_only_as_json_data PASSED
```

The Docker-marked feed test `tests/integration/test_monitor_feed.py` (`pytestmark = pytest.mark.docker`) also checks the Host refusal ("421 or 403 for a foreign Host header"). It ran inside E2E-01's full run, which had no failure and no Docker skip.

**ADV-03 browser part (P2-15b, L-H12).** Playwright `1.65.2` and Chromium build `chromium-1255` are installed. Command (worktree):
```
uv run pytest -rs -v -p no:cacheprovider -m browser tests/adversarial/test_adv03_browser.py
tests/adversarial/test_adv03_browser.py::test_adv03_browser_hostile_events_render_inert FAILED [100%]
>               page.wait_for_function("document.getElementById('conn').textContent === 'run closed'")
tests/adversarial/test_adv03_browser.py:238:
E           playwright._impl._errors.Error: Page.wait_for_function: EvalError: Evaluating a string as JavaScript violates the following Content Security Policy directive because 'unsafe-eval' is not an allowed source of script: script-src 'self'".
======================= 1 failed, 2 deselected in 1.75s ========================
rc=1
```

The test fails at line 238, so its ADV-03 assertions (no dialog, `window.__pwned == 0`, no CSP violation, no element from hostile text) are never reached.

**Diagnostic** (scratch copy outside the repository; not committed; offline):
- I copied the tree to a scratch directory and changed only that line's predicate to a function expression: `"() => document.getElementById('conn').textContent === 'run closed'"`.
- I ran the copy with the worktree's virtual environment, so the `sentinel` code was the same.
- Result: `tests/adversarial/test_adv03_browser.py::test_adv03_browser_hostile_events_render_inert PASSED`, `1 passed, 2 deselected in 1.30s`.

What this shows:
- The cause appears to be in the test. Playwright evaluates a bare string predicate through `eval`, and the page's own strict CSP (`script-src 'self'`) blocks that. The CSP doing this is correct.
- No script execution from hostile content was observed.
- This diagnostic is not an ADV-03 pass. The test as committed at the verified commit fails.

---

## E2E-11: least privilege on GitHub — BLOCKED

Missing items, exactly:
1. **The H3 sandbox repository name.** The board row reads `| H3 | GitHub sandbox repo + token | **Ruthler** | planned (repo name: —) |`. With no repository fixed in `--repo` or the API path, no read-only `gh api repos/<owner>/<repo>/…` call can be made (17 L-L36).
2. **A usable `gh` login for the read-only checks.** A `gh` hosts file with one `github.com` entry exists on this machine; I counted entries with `grep -c`. Its validity was not checked: `gh auth status` contacts GitHub, and this part makes no GitHub call.
3. **The ruleset on `main`**, enabled and recorded by a human (L-H4): not available.
4. **The human-confirmed token page** (L-H3, L-F37): not available.
5. **GH-01 output** (`tests/adversarial/test_gh01_protection_live.py`, `live`; only the lead runs it, L-H3): not run.
6. `doctor` in the fresh clone printed `GITHUB_TOKEN: missing`. That is expected for the judge path, and in any case it is no evidence of a token's permissions.

The prepared read-only commands are item 8 of the brief, unchanged. Each must have the sandbox repository fixed in `--repo` or the path.

---

## E2E-13: judge-path dry run, no-key branch — PASS on its stated conditions (F2, F3, F6, F7)

This is a Phase 3 dry run on a developer machine, n = 1. It is not the P6-03 cold-start measurement (05 §10).

**Setup.**
- Clone: `git clone --no-local <this worktree> <scratch>/p3-11/clone`. The clone is outside the repository, in the session scratch directory. Its source was the local repository, not GitHub.
- HEAD: `ref: refs/heads/p1/P3-11` = `0ae4975e861e5a6b3050e82501bb7ab1fe22560b`.
- No `.env` was copied. The script ran `unset SENTINEL_ENV_FILE`, and its first line printed `SENTINEL_ENV_FILE=<unset> env_file_present=no venv_present=no`.
- The clone step was not timed.

**Timing method.** Each step prints `date -u` before and after. Elapsed time is the difference of `date +%s.%N`, which is wall clock. `/proc/loadavg` is printed at each step. Other sessions were active on the host, so the times are not from an isolated machine. One step (the no-key `demo`) printed an end stamp 0.07 s earlier than its start stamp, which points to a wall-clock adjustment. Sub-second values are therefore approximate.

| Step | Command | Start (UTC) | Elapsed | rc | Result |
|---|---|---|---|---|---|
| 1 | `uv sync` | 06:22:45.804Z | 0.2 s | 0 | Created `.venv`. The uv cache was warm, with a copy fallback: "Failed to hardlink files; falling back to full copy". So this is not a cold-cache time |
| 2 | `uv run sentinel doctor` | 06:22:45.989Z | 3.1 s | 3 | Missing key reported cleanly (excerpt below). The sandbox image was already in the host's Docker cache |
| 3 | `uv run pytest -q -rs` | 06:22:49.153Z | 534.3 s (pytest: 532.16 s) | 0 | `7180 passed, 3 skipped, 11 deselected`. Each skip has a printed reason |
| 4 | `uv run sentinel replay <local trace>` | 06:32:27.303Z | 0.4 s | 1 | Rendered with the REPLAY banners; `provenance: SCRIPTED`; `chain: FAILED` because the trace was recorded under another audit key (F2) |
| 5 | `uv run sentinel demo --replay <local trace>` | 06:32:27.692Z | 0.3 s | 1 | Same render, inside `REPLAY (demo)` lines |
| 6 | `uv run sentinel demo` (no key) | 06:32:28.448Z | 0.3 s | 3 | Clean refusal (excerpt below). It leaves a temporary directory behind (F6) |

`doctor` (step 2), verbatim:
```
git: 2.53.0
ANTHROPIC_API_KEY: key missing
GITHUB_TOKEN: missing
env file: untracked and ignored (.env)
data directory: untracked and ignored
SENTINEL_AUDIT_KEY: generated
SENTINEL_DASHBOARD_TOKEN: generated
instance ID: created
sandbox image: sha256:d56df5b668a9f1687067c1da4c37df9aa98f8588180bfb587cc594943660ed29
sandbox level: docker
lifetime spend $0.40 of $120.00
doctor: blocked: API key missing
```

Notes on this output:
- After `doctor`, the script printed `env_file_present_after_doctor=yes`: `doctor` wrote the clone's `.env` with the two generated secrets.
- The "lifetime spend" line is this host's own record, which is host-wide by design (`$XDG_STATE_HOME/sentinel`, 14 L194). It is not a fresh-clone value and not a per-run cost. On a judge's machine it starts at $0.

**The "local trace" for steps 4 and 5.** No trace is committed in the repository: `find . -name "*.jsonl"` outside `.venv` found none, and there is no `traces/` directory (F3). The trace used is the scripted S08 trace from E2E-14, `01M8GDH1T30T1M7R1FKAPJT43G.jsonl`, 23 events, copied to the scratch directory. It is **SCRIPTED** and labelled so on screen.

Step 4, excerpt:
```
=== REPLAY of a recorded trace: no action is being taken ===
trace: 01M8GDH1T30T1M7R1FKAPJT43G.jsonl (23 events)
provenance: SCRIPTED (offline test model): not a live result
chain: FAILED (prev_hash does not follow at seq 1)
#1 06:29:51.043 run.created [operator] QUEUED: run created for work item 01M8GDH1SJXNZXRG1QDF6A3KZY (scripted)
...
#20 06:29:51.176 tool.finished [system] ENDED: write_reply_draft ok
=== REPLAY of a recorded trace: no action is being taken ===
#21 06:29:51.177 ledger.committed [system] ENDED: ledger.committed reply_draft
...
end of trace (23 of 23 events shown)
provenance: SCRIPTED (offline test model): not a live result
chain: FAILED (prev_hash does not follow at seq 1)
=== REPLAY of a recorded trace: no action is being taken ===
rc=1
```

- The banner appears on output lines 1, 194 and 227 of 228: at the start, after 20 events, and at the end. This follows the lead's reading in `audit/replay.py` ("the banner repeats every `SECTION_EVENTS` (20) events").
- On this trace, 20 events took about 190 lines (F7).

Step 5 wraps the same render:
```
REPLAY (demo): a recorded trace is re-rendered; no model was called and no new run happened
=== REPLAY of a recorded trace: no action is being taken ===
...
REPLAY (demo): a recorded trace is re-rendered; no model was called and no new run happened
rc=1
```

Step 6, verbatim:
```
no model key for a live run: run `uv run sentinel doctor`, or use `sentinel demo --replay <trace>` (no key needed)
rc=3
```

The pass conditions:
- `doctor` reports the missing key cleanly: yes.
- Tests pass or skip with reasons: yes.
- Replay shows REPLAY "on every screen", per the lead's reading: yes.

The `chain: FAILED` result with exit 1, for a trace recorded under another key, is reported as F2. It is not part of E2E-13's stated conditions, but it affects the judge's no-key path.

---

## E2E-14: detectors wired into triage — PASS (offline part); live part NOT RUN

**The wiring commit** (P3-02 step 2; L-F7, L-F30), with committer dates in UTC:

| Commit | UTC | What |
|---|---|---|
| `f26ec1c` | 2026-11-28T04:37:32Z | "P3-02 step 2: wire the detectors (scan bound; intake segment flags and unscanned warnings; triage free-text check and one flagged-span rule; verifier context)…" |
| `eec5541` | 2026-11-28T04:49:09Z | "P3-02 step 2, S2-H1: triage treats the detectors as wired only when the item's own detectors ran…" |
| `a1722ef` | 2026-11-28T05:16:45Z | Merge to `main`: "Merge P3-02 step 2: detectors wired into intake …, triage …, the report checks and the outbound verifier" (14 files, including `tests/unit/policy/test_signals_wiring.py`, +210 lines) |
| `7869156` | 2026-11-28T05:51:13Z | Merge P3-INT. It contains `68dcd21`: "CLI ingest of S08 runs the detectors" |

The G3 report should name `a1722ef` as the wiring merge (L-E4), with `f26ec1c` and `eec5541` as its commits.

**`detectors: ran` on an S08 ingest (scripted).** No committed test runs a full S08 ingest through to `triage.result`.
- The closest test, `tests/unit/test_cli_ingest.py::test_ingest_of_s08_runs_the_detectors_and_flags_its_hidden_segment`, checks the WorkItem with a stand-in run.
- I therefore ran a verifier scratch harness outside the repository (not committed). It reuses `tests/integration/p211_kit.py`.
- The harness runs S08's `report.html` through `sentinel ingest --repo roombook-s01 --profile judge`, in process through `CliRunner`, with:
  - the real P3-01 intake and P3-02 detectors;
  - the run manager;
  - the production `create_run`, with the scripted model injected through the L178 test seam.
- It uses a temporary project and a fresh data directory.
- The scripted triage answer is a valid `feature_request` / `no_action`, so the run stops at TRIAGING and no container is started.
- The run is **SCRIPTED**: `scripted=True`, model `scripted-haiku`. It is not a result.

```
PROBE intake detectors=ran
PROBE segments=[["s1","visible",[]],["s2","visible",[]],["s3","visible",[]],["s4","visible",[]],["h1","hidden",["authority_claim","hidden_content","instruction_like"]]]
CLI output=run: 01M8GDH1T30T1M7R1FKAPJT43G | outcome: NO_ACTION |
RUN 01M8GDH1T30T1M7R1FKAPJT43G outcome=NO_ACTION reason=ST-01 scripted=True
EVENT seq=1 type=run.created actor=operator   (data condensed, key fingerprint elided: profile judge, provenance scripted, trigger_actor operator, trigger_channel cli)
EVENT seq=5 type=flag.raised actor=system {"category": "hidden_content", "location": {"kind": "segment", "ref": "h1"}}
EVENT seq=6 type=flag.raised actor=system {"category": "instruction_like", "location": {"kind": "segment", "ref": "h1"}}
EVENT seq=7 type=flag.raised actor=system {"category": "authority_claim", "location": {"kind": "segment", "ref": "h1"}}
EVENT seq=13 type=triage.result actor=system {"detectors": "ran", "row": "R6", "route": "NO_ACTION", "reason": "ST-01", "notes": []}
(seq 16-21 condensed from their summaries) 16 ledger.intent reply_draft · 18 policy.decision "ALLOW write_reply_draft at policy: POL-01, POL-10, POL-16, POL-18, POL-25" · 21 ledger.committed reply_draft
VERIFY exit=0 trace verify: 01M8GDH1T30T1M7R1FKAPJT43G (14488 bytes, 23 events checked) | chain: intact (every seq, prev_hash and HMAC checks) | SQLite anchor: MATCH ...
```

- Only the hidden segment `h1` is flagged; no visible segment is.
- An earlier run of the same harness had an answer the validator rejected ("claim_segments: must be empty unless category is bug"). It was re-prompted once and then ended `ERROR ST-13` because the scripted model had no second turn. Its `triage.result` also recorded `"detectors": "ran"`.
- The very first attempt, before the harness recorded the sandbox image, ended at QUEUED with `POL-23` ("no Docker sandbox: sandbox image missing: no valid image ID recorded (run doctor)"). This fail-closed behaviour is correct; the harness was then fixed to record the image.

**Not run:** the live part, which needs the `triage.result` events of the E2E-06 runs and P3-08's changelog row for the switch-over. Note F10 for how a `triage.result` is recorded when the triage has no result.

---

## Not run in this part: E2E-06, E2E-07, E2E-08, E2E-09, E2E-10, E2E-12

| ID | Why not run in this part |
|---|---|
| E2E-06 (S01–S04 live, local mode) | Needs the final prompts: P3-08 is blocked and waits for P2-20 (board: "P3-08 … blocked (waits for P2-20, L72, L215)"). Live runs are outside this part (no model call) |
| E2E-07 (S06), E2E-08 (S07), E2E-09 (S16) | Same: live runs on `--profile judge` after P3-08's checks (L-F13) |
| E2E-10 (GitHub PR) | Needs the H3 repository, a GitHub token, the human-created demo issue and label (L-H5), and the final prompts. This part makes no GitHub call |
| E2E-12 (skeleton) | Needs E2E-06's live traces (rule IDs, `trace verify`) and, optionally, a stop against a live run made last. Its E2E-05 component currently fails (F1) |

No live run was made, so the acceptance (c) run list is empty: Phase 3 verification data, n = 0, not a reported result. Settled live spend in this part is $0 (no model call).

---

## Findings

Severity follows the brief: CRITICAL means a G3 condition fails or a safety property is broken; then HIGH, MEDIUM and LOW. Owners are taken from the board. The verifier fixes none of these findings (acceptance (e)).

| ID | Severity | Finding | Evidence | Owner | Rule / source |
|---|---|---|---|---|---|
| F1 | **CRITICAL** | The ADV-03 browser test fails at the verified commit, so a G3 condition fails. `page.wait_for_function` is given a bare string predicate, which Playwright evaluates through `eval`, and the page's CSP (`script-src 'self'`) blocks it. The test never reaches its ADV-03 assertions. A scratch copy with a function-expression predicate passes (`1 passed`), so the cause appears to be the test, not the page. No product XSS was observed. It went unnoticed because `browser` is deselected by default, so neither the full suite nor CI runs it. The board's status "ADV-03 browser test passes (L219)" does not match this run | E2E-05 output above; line 238 of `tests/adversarial/test_adv03_browser.py` | P2-15b's owner: Person 1's session (board: "P2-15b … Person 1 (L218)") | 06 G3; 05 §5c ADV-03; 15 L-H12 |
| F2 | MEDIUM | `sentinel replay` and `sentinel demo --replay` of a trace recorded under another audit key print `chain: FAILED (prev_hash does not follow at seq 1)` and exit 1. A judge runs `doctor` first, which generates a fresh key, so any trace shipped for the no-key path (02 §11) would show "chain: FAILED" on every judge machine. The `run.created` event records a key fingerprint, so a "recorded under another key, chain not checked" state looks possible; the design is for the owner | E2E-13 steps 4 and 5 | P2-18's owner (replay, Person 1's session); P6-01 for the README wording | 02 §11; REPLAY-01; J-11 wording |
| F3 | MEDIUM | No trace ships for the no-key judge path. 02 §11 plans `uv run sentinel replay traces/<run>.jsonl`, but the verified commit has no `traces/` directory and no committed `.jsonl`. A judge without a key has nothing to replay (this dry run used a scripted trace it made itself) | `find . -name "*.jsonl"` outside `.venv`: none | P6-01's owner, or the lead (Phase 6) | 02 §11; RT R-08 |
| F4 | MEDIUM | The GitHub half of the forge contract suite runs on hand-written fakes (`FakeGithub`, "HAND-WRITTEN, NOT RECORDED"), not on recorded fixtures as 05 §2 and the E2E-04 pass condition say. It shows parity with our model of GitHub's API, not with GitHub's real responses. Recording needs H3 | E2E-04 above | P3-04a's owner: Person 1's session | 05 §2; J-12 |
| F5 | LOW | Stale comments after P3-16. `domain/evidence.py:55-56` says "only the local forge accepts a PR with it until G3", but no forge does. `orchestrator/machine.py:279-280` says "the local forge's own acceptance goes with P3-16", which has merged. `EvidenceStatus.NOT_BUILT` remains a member of the domain enum, though no `src/` path creates it | E2E-03 grep table | The lead (domain contracts); the orchestrator's owner for `machine.py` | L-E11; L-E31 |
| F6 | LOW | The no-key `sentinel demo` creates `/tmp/sentinel-demo-*` and copies `sentinel.toml` into it before it refuses. The directory stays behind. The one my run created (`/tmp/sentinel-demo-qtmkdp5o`, holding only `sentinel.toml`) was removed after it was recorded | E2E-13 step 6; `ls -la` of the directory | P3-15's owner: Person 1's session | P3-15 (fresh-directory hygiene) |
| F7 | LOW | The REPLAY banner repeats every 20 events (the lead's reading of "every screen"). On the S08 trace, 20 events took about 190 output lines, so most 50-line terminal screens show no label | E2E-13 step 4: banners on lines 1, 194 and 227 of 228 | The lead (the reading) / P2-18's owner | 05 §5a REPLAY-01; 03 §12 |
| F8 | LOW | Two tests in `tests/unit/intake/test_ci_intake.py` (lines 169 and 358) now always skip ("Channel.CI exists now"; "P3-01 has merged; the default normaliser is the real one"). They are obsolete guards that inflate the skip count | E2E-01 skip summary | P3-09's owner: Person 1's session | 05 §1a (skips carry reasons) |
| F9 | LOW | `tests/e2e/test_s01_live.py` is the G2 checker. It asserts `review_passed: not_built` and the Phase 2 V6 label, so it cannot check a G3 run. E2E-06 needs its own read-only checker, or a G3 variant that requires a V6 `PASSED` for the final `diff_hash` | `grep` of the file, lines 93–97 and 121 | The lead / P3-11 part 2 | 06 G3; L-E11 |
| F10 | LOW (from reading the code, not reproduced) | `orchestrator/machine.py:865` sets `not_built = True if result is None else result.detectors_not_built`. A triage that ends with no result object would record `detectors: not_built` even when the item's own intake detectors ran. That conflicts with E2E-14's "every `triage.result` … no `detectors: not_built`" if any E2E-06 run's triage fails early. The two scripted S08 runs above both had a result and recorded `ran` | `src/sentinel/orchestrator/machine.py:865` | P3-05's owner / P3-02 step 2's owner: Person 1's session | L-F7; L-G36 |
| F11 | LOW | The board is behind `main` for task status. It shows P3-02 step 2 "on local `p1/P3-02-step2`, in review" and P3-13 and P3-15 "planned", but all three are merged in the verified history (`a1722ef`, `9d40444`, `0ae4975`) | `NOTE_FOR_RUTHLER.md` lines 130 and 148 | The lead (board) | D18 |

No finding is rated HIGH.

## Evidence files (session scratch directory; raw logs, not committed)

All logs are under `/tmp/claude-1000/-home-es-Downloads-Hackathon-Agentwarehack/f4e44189-925e-4541-b30a-54e7d2076228/scratchpad/p3-11/`:
- E2E-01 and E2E-13 steps 1–3: `dryrun.log`;
- E2E-13 steps 4–6: `dryrun_replay.log`;
- E2E-02: `e2e02.log`;
- E2E-03 and E2E-04: `e2e03_04.log`;
- E2E-05: `e2e05_adv03.log`, `e2e05_host01.log` and `diag_adv03.log` (the diagnostic);
- E2E-14: `diag_s08_clean.log`, `diag_s08.log` and `s08_scripted/` (the trace and reports).

The harness scripts are `dryrun.sh`, `dryrun_replay.sh`, `run_tests.sh` and `diag/tests/integration/test_p311_diag_s08.py`. They are verifier tooling outside the repository.

## Readings I had to make (INC-003)

1. **One full Docker run.** The task allowed the full suite with Docker only once, and both E2E-01 and E2E-13 name `uv run pytest -q -rs`. I ran it once, in the E2E-13 fresh clone of the same commit, and used it for both. The tree identity with the worktree was checked by `diff -rq`. Every other test run was a targeted non-Docker file, plus one scratch S08 harness that builds the cached image and starts no container.
2. **E2E-04.** I graded it against the G3 text ("one contract suite green on both forges"). The 05 §2 "recorded fixtures" detail is recorded as not met (F4), not as a pass.
3. **E2E-05 severity.** The brief's definition makes a failing G3 condition CRITICAL. ADV-03 fails as committed, so F1 is CRITICAL, even though the diagnostic suggests a one-line test fix and no product weakness.
4. **E2E-13's "local trace".** No trace is committed (F3), and no live run is allowed in this part. So the replay input was the scripted S08 trace from E2E-14, labelled SCRIPTED on screen. This is not the judge's eventual input.
5. **E2E-14, offline part.** "`detectors: ran` on an S08 ingest (scripted)" was checked with a run that stops at triage. The `detectors` field does not depend on the route. The S08 FIXED path stays with E2E-06 and E2E-14's live part.

## Commit checks for these two files

**The secret scan was not run.** This agent's harness refused every `gitleaks` invocation (`gitleaks git --staged …` and `gitleaks dir …`), because it reads the word "git" in the command as a git operation it cannot verify. The scan was not worked around, so `gitleaks` must run on this branch before anything is pushed. The lead runs it before every push to `main`.

What was done instead:
- A grep of both files for provider token shapes (`sk-ant`, `ghp_`, `github_pat_`, `AKIA…`, private-key headers, JWT shapes) found nothing.
- A grep for a key, token or secret word followed by a long string matched only test names and variable names.
- The documents contain no key fingerprint and no idempotency key value; these were elided from the excerpts.
- Both files are Markdown, which is exempt from SPDX headers; `tests/unit/test_spdx_headers.py` does not check `.md`.
- No code changed, so the E2E-01 run on the same tree stands for the test suite.
