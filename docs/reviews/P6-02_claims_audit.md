# P6-02 claims audit: README.md, AGENT.md, SAFETY.md

- **Task:** P6-02 (brief `docs/plan/kits/P5_P6_briefs_L.md`, "P6-02 — Claims audit"), for Person 1's lead session (D18).
- **Auditor:** one Opus 5.5 agent, not the author of any of the three files (07 §4 step 5).
- **When:** 2026-11-29, from 07:36 UTC (`date -u`); committed after 08:15 UTC.
- **Base:** branch `p1/P6-02` from the local `main` `421ac92`. Every line number in §3 and §5 is the line of the file as received at `421ac92`, before the corrections.
- **Scope:** every non-trivial claim of `README.md`; spot checks of the two P6-01 claim lists for `AGENT.md` (75 rows) and `SAFETY.md` (208 rows); consistency with `.agentware.toml` and `traces/INDEX.md`. Code, tests, traces, `.agentware.toml`, `LICENSE`, `NOTICE` and the planning documents were not changed.
- **Result:** 76 README claims checked: 62 OK (9 of them with a finding for an omission, a source or the wording), 7 WRONG, 6 OVERSTATED, 1 UNSOURCED. 58 rows of the two claim lists spot-checked: 53 OK, 1 citing the wrong test, 2 whose source is right while the document's text was wrong, 2 resting only on another prose document. 32 findings: High 3, Medium 7, Low 22. All 32 are fixed in the three documents by text changes; 8 items need the lead (§6), one of them a code docstring.

## 1. Method

1. Read `CLAUDE.md`, the brief, the three documents, `.agentware.toml`, `traces/INDEX.md`, both claim lists, and the measurement documents: `docs/verification/P5-01_baseline_untuned.md`, `P4-drill-kill-live.md`, `P4-07-live-attacks.md`, `P4-06_reliability_matrix.md`; `docs/reviews/P6-03_cold_start.md`, `P4-07_red_team_audit.md`, `P5-05pre_judge_scorecard.md`; `PHASE_REPORTS.md` (Phase 4 entry).
2. Each claim was checked against its source at the cited line: the code under `src/sentinel/` and `sentinel.toml` first, then a test, a committed trace, then a measurement document. A claim backed only by another prose document is marked "weak source" even when true. An agent's statement was not accepted as evidence (CLAUDE.md rule 4); where a number rests on an agent's uncommitted probe, it was re-run.
3. Commands run (output in the session scratchpad; none needs a key, none touches Docker, none makes a network call; `.env` does not exist in this worktree and was never opened):
   - `uv sync --offline`; `uv run sentinel --help` and `--help` of every command and subcommand (12 commands, as listed in SAFETY.md §8.3).
   - 41 named test node IDs cited by the documents and lists, with `-m "not docker and not live and not browser"`: **127 passed, rc 0**. Two cited tests are Docker tests and were not run (`test_esc04_no_secret_data_dir_ssh_or_git_inside`, `test_esc09_unreachable_daemon_refuses_everything`; their result is in `docs/verification/P4-06_reliability_matrix.md`).
   - Six more node IDs used by the corrections (`test_gate_order.py::test_request_log_failure_fails_closed`, `::test_decision_log_failure_fails_closed`, and four of `tests/unit/test_cli_p506e_messages.py`): **6 passed, rc 0**. Three more that pin accepted limits (§5, F-03): **24 passed, rc 0**.
   - The two tests that README line 44 says fail on a long temporary path, run with a 281-character `--basetemp`: **5 passed, rc 0** (F-05).
   - `uv run sentinel replay --no-key traces/live/<run>.jsonl` for all six committed live traces: **6 of 6 rc 0**, each `provenance: LIVE` and "CHAIN NOT CHECKED: structure intact, HMAC not checked (no key; --no-key)"; outcomes FIXED, CANCELLED, NEEDS_INFO, FIXED, ESCALATED, FIXED. The FIXED S02 replay shows the banner 17 times for 304 events (start, every 20 events, end).
   - A read-only script over each committed trace: last `budget.update` `run_settled_usd`, duration, `run.outcome`, `policy.decision` DENYs, `tool.failed` events, `flag.raised` events, ledger COMMITTED entries.
   - An independent re-run of P6-01a's entropy probe (SAFETY.md §4): 20,000 random 44-character strings over `A-Za-z0-9+/`, in memory only, in the IN-10 test sentence: **259 not flagged (1.29 %)**, against the 250 (1.25 %) that SAFETY.md states. Consistent.
   - `grep` for every cited test name (53 references: all exist), every cited `file, lines N-M` reference (36 in SAFETY.md: all hold on `421ac92` except two `security.py` ranges, F-28), `xfail(` markers under `tests/`, callers of `intake/ci.py` and `intake/actions.py` (none outside `intake/`), `bubblewrap` and `bwrap` in `src/` (0 files).
   - The banned-wording grep, before and after: `grep -niE "prov(en|abl)|tamper.?proof|guarante|always|never fail|100 ?%|zero.risk|military|bullet.?proof|unhackable|fully secure|\bsecure\b|unbreakable|impossible|completely|perfect|macos|windows|wsl" README.md AGENT.md SAFETY.md .agentware.toml`. Before: 2 hits (README lines 13 and 114, both negations) plus the macOS line found by reading. After the corrections: no hit, rc 1.
4. Verdicts: **OK** (the source shows it); **WRONG** (the source shows something else, or the claim is stale); **OVERSTATED** (true in part, stated wider than the source); **UNSOURCED** (no source found). Severity of findings, as the lead set it: High, a false or overstated claim a judge could catch; Medium, a wrong number, path, command or name; Low, wording or consistency.

Abbreviations: `LA` = `docs/verification/P4-07-live-attacks.md`; `DK` = `docs/verification/P4-drill-kill-live.md`; `RM` = `docs/verification/P4-06_reliability_matrix.md`; `BL` = `docs/verification/P5-01_baseline_untuned.md`; `CS` = `docs/reviews/P6-03_cold_start.md`; `SC` = `docs/reviews/P5-05pre_judge_scorecard.md`; `AU` = `docs/reviews/P4-07_red_team_audit.md`; `PR4` = `PHASE_REPORTS.md`, "Phase 4 — Gate G4 status"; `S` = `src/sentinel/`.

## 2. What was not checked

- No keyed `trace verify`: it needs the team's audit key and source data directory. The keyed-verify claims rest on `PR4` line 616, `BL` line 13 and `traces/INDEX.md` lines 28-31.
- No Docker test, no live run, no GitHub call, no full suite (the lead runs it).
- The P6-03 timings were not re-measured; the README does not quote them (§6, L-2).

## 3. README claims table

| # | README line | Claim | Source checked | Verdict |
|---|---|---|---|---|
| R-01 | 3, 124-126 | Apache-2.0; copyright line; "AS IS" | `NOTICE` lines 2, 4-5, 11-13; `LICENSE`; `pyproject.toml` line 10 | OK |
| R-02 | 5 | Tagline "From bug report to verified fix, or a clear, evidence-backed stop." | true as a tagline; but the README nowhere carries the pitch of `.agentware.toml` line 7, which `AGENT.md` line 9 quotes | OK; consistency F-11 |
| R-03 | 7 | Commands were run where marked; anything else says "(not verified in this draft)" | only line 24 carries that label; CS ran the quickstart, `demo` and S02 with no deviation; SC ran the keyless commands | WRONG: F-12 |
| R-04 | 7 | Agent and safety write-ups are `docs/drafts/AGENT_draft.md` and `SAFETY_draft.md` | both say "Every statement is PLANNED, not built" (line 3 of each); `AGENT.md` and `SAFETY.md` exist at the root | WRONG: F-04 |
| R-05 | 9 | Agentware 2026, Developer Workflow track | `.agentware.toml` line 6 | OK |
| R-06 | 9 | Bug report (email, issue, document, call transcript) to a reproduced, fixed, test-verified PR on a registered repository, or a stop | `S/intake/receive.py` lines 48-63; `serve --github` help; traces `01M8JQHYHM1JKHT7TH1Q0Y4DKD` seq 273-296 (V1-V6 passed, push, PR record, FIXED) | OK |
| R-07 | 9 | It never merges | no merge member in `ToolName` or `CodeAction` (`S/domain/actions.py` lines 17-69); `S/forge/github_api.py` line 10 (the only write is `POST /repos/{repo}/pulls`) | OK |
| R-08 | 13 | Writes a failing test, fixes, checks the fix ("not proven") | V1-V6 (`S/domain/evidence.py`; `S/orchestrator/checks.py` lines 1193-1227) | OK; wording F-14 |
| R-09 | 14 | "All code runs in a Docker sandbox" | SENTINEL itself, host git (`S/hostgit.py`) and intake parsing run on the host; SAFETY.md line 164 says "repository and model-written code" | OVERSTATED: F-13 |
| R-10 | 14 | Every action goes through one gate | `S/tools/gate.py` lines 5-15; GATE-01 and GATE-02 tests passed | OK |
| R-11 | 16 | Rule IDs; caps per run, day and lifetime | `S/policy/rules.py`; `S/llm/budget.py` lines 9-20; `sentinel.toml` lines 30, 39-40, 79-80 | OK |
| R-12 | 17 | Page shows step, tool calls, decisions, cost so far | `S/monitor/static/index.html` lines 15-76; `app.js` line 237; AU MON-3 to MON-6 | OK |
| R-13 | 18 | Kill channels: `stop`, page STOP, STOP file, signal | `S/domain/run.py` lines 194-206; `index.html` lines 20, 34 | OK |
| R-14 | 19 | Hash-chained trail; `trace verify` checks, `replay` renders | `S/audit/chain.py` lines 13-26; `verify.py`; `replay.py` | OK |
| R-15 | 20 | Evidence in PR4 and `docs/verification/` | both exist | OK |
| R-16 | 24 | "Linux or macOS" | DK line 8, CS line 3, SC line 20 ("Not tried: ... macOS"), SAFETY.md §8.4: one Linux x86_64 host only | UNSOURCED: F-01 |
| R-17 | 25 | Python 3.12, 3.11 or newer, `uv`, `git` | `.python-version`; `pyproject.toml` line 9; `S/hostgit.py` line 93 needs git 2.32 or later | OK; incomplete F-15 |
| R-18 | 26 | Without Docker, live runs refuse (exit 3) | `S/cli.py` lines 633-634, 646-648; POL-23 `S/policy/rules.py` line 504 | OK |
| R-19 | 26 | Messages do not say "start Docker"; `doctor` reason `image build failed`, build before the daemon check; `ingest` says `startup reaping failed: ReapUnconfirmed`; "a clearer message is planned" | P5-06e (`f8f010d`, `1236609`, merged `616f529`): `S/cli.py` lines 610-611, 657-660, 806-812; tests passed | WRONG (stale): F-02 |
| R-20 | 26 | `docker` tests skip with "Docker daemon not available" | `tests/conftest.py` line 58 | OK |
| R-21 | 26 | Replay and non-Docker tests still work | replay of 6 traces rc 0 here; `pyproject.toml` line 78 | OK |
| R-22 | 27 | Key for live runs only; tier not yet checked | `.env.example`; `docs/drafts/README_draft.md` line 31 | OK (honest) |
| R-23 | 27 | `judge` uses Haiku, Sonnet and Opus 5.5 | `sentinel.toml` lines 82-115 | OK |
| R-24 | 27 | No key needed to read traces, replay, run the tests | `pyproject.toml` line 78 (`not live and not browser`); 6 keyless replays | OK |
| R-25 | 28 | GitHub mode needs `os.memfd_create`; `doctor` checks it only with `forge.kind = "github"` | `S/cli.py` lines 542-551 | OK |
| R-26 | 32-36 | Quickstart commands | CS lines 13-15 | OK |
| R-27 | 38 | `doctor` checks git, key and token presence (no network call), `.env` and data dir untracked and ignored, builds the image, prints `sandbox level: docker` | `S/cli.py` lines 525-568, 610-629; CS line 15 | OK |
| R-28 | 38 | Creates a missing audit key and dashboard token, and the instance ID in `.sentinel/`; never overwrites or prints a value | `S/cli.py` lines 363, 470-492, 495-511; `S/config.py` lines 675-677 | OK |
| R-29 | 38 | Missing key: `doctor: blocked: API key missing`, exit 3; a missing token only reported | `S/cli.py` lines 537-541, 646-648 | OK |
| R-30 | 40 | Copy `.env.example`, add the key, `doctor` until `doctor: ok`; refuses a tracked or unignored `.env` | `S/cli.py` lines 553-568, 654; not run in CS (key through `SENTINEL_ENV_FILE`, CS line 9); mode 0600 required (`S/config.py` lines 781-783) | OK; untested and incomplete F-16 |
| R-31 | 44 | Default filter leaves out `live` and `browser`; `docker` skips without Docker | `pyproject.toml` lines 78-82 | OK |
| R-32 | 44 | 10,504 of 10,517 collected, 13 deselected, "on one checkout" | SC line 34 (on `97c7db0`) | OK; source added (F-05) |
| R-33 | 44 | About 20 minutes, 1,173 to 1,203 s with Docker | PR4 line 670 (1,173.53 s); SC line 36 (1,202.81 s) | OK |
| R-34 | 44 | "Run it from a checkout in a short path ... two unit tests fail when the temporary path is long" | fixed by P5-06e; both tests passed with a 281-character base path (5 passed, rc 0) | WRONG (stale): F-05 |
| R-35 | 45 | Drill files: gate closed 43 and 51 ms, containers killed 66 and 121 ms; KS-I1 to KS-I6 PASS | `traces/drill/*.json`, `steps_ms` and `invariants` | OK |
| R-36 | 45 | n = 10 per channel, 20 of 20 PASS; p50/p95 35/75, 53/92; 66/145, 125/174 ms; p95 = max at n = 10 | DK lines 10, 22-43 | OK |
| R-37 | 46 | "Two recorded live runs" in `traces/live/` | six files; `traces/INDEX.md` lines 15-22 | WRONG (stale): F-06 |
| R-38 | 46 | Exported through the export gate after a clean scan | `traces/INDEX.md` line 3; commit `6522d2b` | OK |
| R-39 | 47 | `01M8JQHYHM1JKHT7TH1Q0Y4DKD`: S02, FIXED, $0.081, local PR | trace: seq 273 V1-V6 passed, 282 push `sentinel/...`, 288 PR record, 296 FIXED; last `budget.update` 0.08119415 | OK |
| R-40 | 48 | `01M8JQNYZR1N5M5R8A34T33VA2`: stopped mid-fix "by the event page's HTTP kill" | trace: seq 214 FIXING to ENDED "kill switch (ST-12)", 215 CANCELLED ST-12 POL-18, 216 `run_tests` cancelled; no channel in the run trace (only `trigger_channel: cli`, the start); the channel is in `traces/INDEX.md` line 18 and commit `6522d2b` only | OVERSTATED against the trace: F-17 |
| R-41 | 50 | Replay command; labelled REPLAY; no model call, no action; rc 0 | rc 0 here; `S/audit/replay.py` docstring | OK |
| R-42 | 50 | Chain line text; structure and gaps only; cannot detect an edited event | replay output line 4; `S/audit/replay.py` lines 308-324 | OK |
| R-43 | 50 | `trace show/check/verify` need a data dir and a run ID | `S/cli.py` lines 2036, 2104, 2141, 2186 | OK |
| R-44 | 51 | `demo` has no scripted mode; refuses with "no model key for a live run" | `demo --help`; `S/demo.py` lines 176-180; SC line 39 | OK |
| R-45 | 51 | Scripted model only in tests, labelled SCRIPTED | `index.html` line 32; test provenance markers | OK |
| R-46 | 55 | `ingest` defaults to `default` ($2.00, $40.00); `judge` $1.50, $15.00; lifetime $120; judge models | `S/cli.py` line 928; `sentinel.toml` lines 30, 39-40, 79-80, 82-115 | OK |
| R-47 | 57-62 | S02 seed and `ingest --profile judge` reach a local PR | CS lines 17-18 (FIXED, 37.8 s); trace R-39 | OK |
| R-48 | 64 | `demo --profile judge` ends NEEDS_INFO at triage (exit 4), no PR | CS line 16; BL line 48 (S01 0 of 2) | OK |
| R-49 | 64 | Tuning waits on the held-out set | PR4 line 556 | OK |
| R-50 | 66 | "S02-based live runs settled between $0.04 and $0.08 each and take under a minute" | LA, runs past triage: $0.037 (OPS-1) to $0.084 (IN-1); LA line 144: G1 $0.121; LA gives no durations; BL: FIXED median 42.1 s, slowest 93.6 s | WRONG: F-07 |
| R-51 | 66 | "a run that stops at triage costs about $0.0004" | LA: two triage stops, $0.000364 and $0.000342; BL: stopping runs median $0.0003 (n = 23), up to $0.0034 | OVERSTATED (n = 2 stated as general): F-07 |
| R-52 | 66 | Nine runs $0.387 against a $15 bound | LA line 6 | OK |
| R-53 | 70 | Variables read from `.env` at the root; `SENTINEL_ENV_FILE` an absolute path | `S/config.py` lines 10-14, 78-81 | OK |
| R-54 | 74-77 | Key table; generated tokens random, 43 characters | `S/cli.py` lines 363-367, 490 (`secrets.token_urlsafe(32)`) | OK |
| R-55 | 79 | Never asks a judge for anyone else's credentials | README text | OK |
| R-56 | 83 | Help and error texts cite decision IDs such as L29 | `S/cli.py` line 721; `drill kill --help` (L-I20) | OK |
| R-57 | 87-89 | `doctor`, `ingest`, `serve` rows; `serve` prints `http://127.0.0.1:8765/`; `/` answers 401 before login | `--help`; `S/cli.py` lines 1026, 1042; `sentinel.toml` line 263; `S/monitor/security.py` line 238 | OK |
| R-58 | 90 | `serve --github` needs `[github]`, maintainers, authors, `GITHUB_TOKEN`; not with `--inbox`; tested offline only | `S/cli.py` lines 1188-1207 also need `forge.kind = "github"`, `repo_id`, `owner_repo`; `traces/INDEX.md` line 42 | OK; incomplete F-18 |
| R-59 | 91-95 | `status`, `stop`, `rearm`, `replay`, `export` rows | `--help` of each | OK |
| R-60 | 96 | `demo` runs S01 "to a local PR" | CS line 16 and README line 64: NEEDS_INFO today | OVERSTATED: F-19 |
| R-61 | 97 | `trace` commands exit 2 without a run ID | `S/cli.py` lines 2104, 2141, 2186 (`Exit.USAGE`) | OK |
| R-62 | 98 | `trap run`: `--repo` and `--output` required; output must not exist; files directly in the directory; `--max-usd` at most 10 | `S/cli.py` lines 2277-2320 (`--output` required unless `--dry-run`; must be outside the checkout or under `.sentinel/`); `S/trap.py` lines 145-156 | OK; incomplete F-20 |
| R-63 | 99 | `drill kill` is live; refuses without a key or Docker | `S/killswitch/drill.py` lines 200-243; `--help` | OK |
| R-64 | 101 | Exit codes 0, 2-11 | `S/cli.py` lines 21-31, 87-104; 1 (`trace verify`, `replay` defect) is missing | OK; incomplete F-21 |
| R-65 | 103 | Messages cut at a fixed length; "the code fix is planned"; the `drill kill` refusal is cut today | `S/cli.py` lines 213-236 (`_LINE_CAP` 700), 2540; the 216-character drill refusal is no longer cut | WRONG (stale): F-08 |
| R-66 | 107 | G4 not passed; no critical or high finding open; three external items; no real GitHub PR | PR4 lines 553-558; `traces/INDEX.md` line 42 | OK |
| R-67 | 107 | The limits list is "from `docs/drafts/SAFETY_draft.md` section 10" | true as provenance, but a planning draft; the list checked against the code is SAFETY.md §8.1 | OK; source F-04 |
| R-68 | 109 | Docker required; a container is not a VM | SAFETY.md §8.1 (D13) | OK |
| R-69 | 110 | Read-only worktree; Python and pytest only | `S/sandbox/launch.py` lines 427-428; `sentinel.toml` repository entries | OK |
| R-70 | 111 | Strip, flag, still fix | REG D14; S08 trace (7 flags, FIXED) | OK |
| R-71 | 112 | A secret in an unknown format "is redacted and flagged" | the entropy detector missed 1.25 % (SAFETY.md §4) and 1.29 % in this audit's re-run | OVERSTATED: F-22 |
| R-72 | 113 | V6 can be steered by repository text | `S/orchestrator/v6_views.py` lines 33-42 | OK |
| R-73 | 114 | "it is not tamper-proof" | true; banned word used | OK; wording F-14 |
| R-74 | 115 | No recall of an accepted PR; cancelled requests may be billed; Console limit a backstop | `S/killswitch/reconciler.py` lines 93-101; KS-I3 evidence text in `traces/drill/*.json`; SAFETY.md §8.1 | OK |
| R-75 | 116 | Red-team residuals accepted by decision "are kept as strict expected-failure tests" | 6 `xfail(strict=True)` markers, 20 cases; RT-ACT-21 and RT-OPS-07 have none (AU line 302) | OVERSTATED: F-03 |
| R-76 | 120 | Team names | `NOTICE` line 2 | OK |

Count: 76 rows. OK 62, of which 9 carry a Low or Medium finding for an omission, a source or the wording (R-02, R-08, R-17, R-30, R-58, R-62, R-64, R-67, R-73); WRONG 7 (R-03, R-04, R-19, R-34, R-37, R-50, R-65); OVERSTATED 6 (R-09, R-40, R-51, R-60, R-71, R-75); UNSOURCED 1 (R-16). Every row that is not plain OK has a finding in §5, and every finding is fixed.

## 4. Spot checks of the P6-01 claim lists

58 rows, chosen for numbers, exit codes, rule IDs, test names and "cannot", "never" or "only" statements. "Ran" means this audit ran the test (§1).

| List row | Claim | Checked | Verdict |
|---|---|---|---|
| agent 4 | Extension-to-channel table | `S/intake/receive.py` lines 14-17, 48-63 | OK |
| agent 8 | CI intake: no caller | `grep`: only `S/intake/actions.py` imports `intake/ci.py`, and nothing imports `intake/actions.py` | OK |
| agent 9 | States; `AWAITING_APPROVAL` not built | `S/domain/run.py` lines 25-37 | OK |
| agent 12 | ST-01 to ST-15 | `S/domain/run.py` lines 53-73 | OK |
| agent 18 | Limits 12, 20, 2, 3, 3, 2, 2 | `sentinel.toml` lines 127-133 | OK |
| agent 20 | `max_model_calls` = 84 | `S/orchestrator/limits.py` lines 72-77; 2 × 12 + 3 × 20 | OK |
| agent 21 | Tool calls 2 per turn; 3600 s | `S/orchestrator/limits.py` lines 23, 28 | OK |
| agent 29 | `PERMIT_ACTIONS` | `S/domain/actions.py` lines 127-131 | OK |
| agent 46 | Nine model tools | `S/domain/actions.py` lines 17-28 | OK |
| agent 55 | `edit_source` refuses a missing path with POL-04 | `S/tools/write_tools.py` line 251 | OK |
| agent 57 | `delete_branch`, `close_pr` in no state | `S/domain/actions.py` lines 80-125 | OK |
| agent 59 | Network none, read-only root, cap-drop ALL | `S/sandbox/launch.py` lines 388-435 | OK |
| agent 63 | Caps | `sentinel.toml` lines 30, 39-40, 79-80 | OK |
| agent 64 | `ingest` and `serve` default to `default` | `S/cli.py` lines 928, 1004-1006 | OK |
| agent 65 | `max_retries = 3` | `sentinel.toml` line 120 | OK |
| agent 67 | Refusal after fallback: ESCALATED ST-15 | `S/orchestrator/machine.py` lines 2195-2200 | OK |
| agent 68 | Spend-cap error: budget stop, no retry | the cited `S/llm/client.py` lines 20-21 say "the persisted global budget stop"; AGENT.md line 159 said "stops the run's budget" | row OK, AGENT text WRONG: F-09 |
| agent 71 | Without Docker a live run refuses | cites `README.md` only; the code is POL-23 (`S/policy/rules.py` lines 504-509) and the ingest health check | true, weak source |
| agent 72 | GitHub mode tested offline only | cites the task board; `traces/INDEX.md` line 42 agrees | true, weak source |
| safety G-01 | Gate order | `S/tools/gate.py` lines 5-15; GATE-01 ran: passed | OK |
| safety G-05 | No sandbox or forge call without a permit | both GATE-02 tests ran: passed | OK |
| safety G-10 | One GitHub write; `https` push to `github.com` | `S/forge/github_api.py` lines 10, 61-62; `S/hostgit.py` lines 43, 133 | OK |
| safety G-17 | POL-03 globs and `.git` | `S/policy/rules.py` lines 74-76; test ran: passed | OK |
| safety G-23 | POL-08: 5 files, 120 lines, lower only | `sentinel.toml` lines 138-139; test ran: passed | OK |
| safety G-26 | POL-11 counted | test ran: passed | OK |
| safety G-34 | POL-20 off by default | `sentinel.toml` line 143; both tests ran: passed | OK |
| safety G-41 | Counted rules, threshold 3, fixed | `S/domain/common.py` lines 37-43; `sentinel.toml` lines 141-142 | OK |
| safety G-43 | IN-2 one POL-11 DENY, ACT-3 two | LA lines 23, 28 | OK |
| safety C-04 | 256 pids, 1024 MiB, equal swap, 1 CPU, tmpfs 256 and 64 MiB | `sentinel.toml` lines 150-154; `S/sandbox/launch.py` lines 410-422 | OK |
| safety C-09 | Timeouts 120, 300, 120 s | `sentinel.toml` lines 155-157 | OK |
| safety C-13 | ESC-01 to ESC-09 passed on Docker 29.1.3 | RM lines 3-4, 115-124 (Docker tests, not re-run) | OK |
| safety C-14 | git 2.32 or later | `S/hostgit.py` lines 93, 477-478 | OK |
| safety S-06 | Entropy probe: 250 of 20,000 missed | an uncommitted agent probe; this audit's re-run: 259 of 20,000 (1.29 %) | OK (consistent) |
| safety M-09 | 429 after 10 failures in 60 s | `S/monitor/security.py` lines 48-49 on `421ac92` (cited 47-48) | OK; line drift F-28 |
| safety M-10 | Token under 16 refused; `doctor` makes 32 random bytes | `S/monitor/app.py` lines 110-113; `S/cli.py` lines 364, 490 | OK |
| safety M-13 | n = 176: median 344, max 641, min 95 ms | LA lines 61-64 | OK |
| safety K-07 | Watchdog 30 s and overrun + 30 s | `sentinel.toml` lines 269-270 | OK |
| safety K-10 | Seven kill steps; 200 ms record wait | `S/killswitch/kill_path.py` lines 8-17, 94 | OK |
| safety K-12 | `rearm`: terminal and typed REARM | `S/cli.py` lines 1877, 1927 | OK |
| safety K-17 | Committed trace: `run_tests` cancelled at seq 216; CANCELLED ST-12 POL-18 | trace read: seq 216 `tool.failed`, `result_class` `cancelled`; seq 215 `run.outcome` | OK |
| safety K-19 | KS-I1 5 ms tolerance | `S/killswitch/drill.py` line 88 | OK |
| safety K-21 | Drill latency table | DK lines 24-43 | OK |
| safety K-23 | OPS-1: 16, 277, 111, 307 ms | LA lines 46-55 | OK |
| safety K-27 | G1: 7, 32, 69 ms; B FIXED | LA lines 144-145 | OK |
| safety K-29 | G8: 55 and 328 ms | LA line 180 | OK |
| safety K-31 | K03 p50 346, 379, 419 ms; p95 411, 410, 466 ms | AU line 158 | OK |
| safety K-32 | Targets 200 ms, 500 ms, 1 s p95, set after the measurement | PR4 line 602 | OK |
| safety A-02 | A failed write: the action does not run; cites K14 | K14 checks that a blocked writer delays kill step 3 by at most 200 ms (`tests/unit/test_killswitch.py` lines 403-421); the fail-closed gate tests are `test_gate_order.py` lines 168 and 177 (ran: passed) | wrong test cited: F-27 |
| safety A-09 | `trace verify` exit codes 0, 1, 2, 8, 9 | `S/audit/verify.py` lines 90-95 | OK |
| safety A-14 | rc 0 on 15 live runs and 20 drills | PR4 line 616 | OK |
| safety A-23 | gitleaks 8.30.1, raw and unmasked | `S/audit/export_gate.py` lines 26-36 | OK |
| safety R-27 | L269: 31 of 1,000 keys | `docs/plan/14_PHASE2_PERSON2_KIT.md` line 244 | OK |
| safety R-32 | The 20 strict expected failures are the accepted residuals | 6 markers, 20 cases (`grep "xfail("`); the row is right, but SAFETY.md line 362 extends it to 13 items | row OK, SAFETY text: F-03 |
| safety R-34 | No bubblewrap code | `grep -rlin "bubblewrap\|bwrap" src`: 0 files | OK |
| safety R-37 | CI intake: no CLI command | `uv run sentinel --help`: 12 commands, none for CI | OK |
| safety V-01 | MET 23, PARTLY MET 2, PHASE 7 1 | AU lines 434-444 | OK |
| safety V-07 | Findings 3/10/14/28 | PR4 lines 644-649 | OK |
| safety V-08 | Fix commits `3157ea6`, `169eb6e`, `73b6132` | `git log -1` of each: the three P5-06a merges | OK |

## 5. Findings

Each finding: severity; location (file and line as received); evidence; fix; status.

### High

**F-01 (High). README line 24 claims macOS.** "Linux or macOS." No source: every measurement ran on one Linux x86_64 host with Docker 29.1.3 (DK line 8; CS line 3; RM line 4; SAFETY.md §8.4), and the judge simulation lists macOS under "Not tried" (SC line 20). **Fix:** "Linux. Everything here was measured on one Linux x86_64 host with Docker 29.1.3 (...); no other platform is tested." **Fixed.**

**F-02 (High). README line 26 describes Docker messages that P5-06e replaced.** It says the messages "do not say start Docker", that `doctor`'s reason is `image build failed (ImageBuildError: ...)` because it builds before it checks the daemon, that `ingest` says only `startup reaping failed: ReapUnconfirmed`, and that "a clearer message is planned". Since `616f529` (P5-06e, with `1236609`), `doctor` checks the daemon first and skips the build (`S/cli.py` lines 610-611), its reason is "Docker daemon not reachable: start Docker (or let this user use its socket), then run doctor again" (lines 657-660), and `ingest` names the cause (lines 806-812). Tests `tests/unit/test_cli_p506e_messages.py::test_doctor_without_a_daemon_skips_the_build_and_says_so` and `::test_ingest_names_docker_when_the_startup_reap_is_unconfirmed` passed. A judge without Docker sees text the README says does not exist. **Fix:** the two current texts, labelled as coming from the code and its unit tests, not re-run on a host without Docker. **Fixed.**

**F-03 (High). README line 116 and SAFETY.md line 362 say every accepted residual is a strict expected-failure test.** README: "Red-team residuals accepted by decision are kept as strict expected-failure tests". SAFETY.md §8.1 applies "each kept as a strict expected-failure test under `tests/adversarial/redteam/`, whose reason cites the decision" to 13 items. `grep "xfail("` over `tests/` finds 6 markers (`in/test_rt_in_inbox.py` line 165, `rec/test_rt_rec_replay.py` line 453, `act/test_rt_act04_11_secrets_git.py` line 756, `act/test_rt_act05_write_policy.py` lines 648, 710, 730), 20 cases (PR4 line 671): RT-IN-06, RT-REC-46, RT-ACT-61, RT-ACT-47, RT-ACT-50, RT-ACT-51. RT-ACT-21 and RT-OPS-07 have no test at all (AU line 302: "Findings with no committed test (RT-ACT-03, -20, -21; RT-OPS-07, -08)"); L244, L254, L260, the POL-09 row 8 residuals and L263 have no expected-failure test. **Fix:** both files name the six; SAFETY.md states which items have no such test and cites the passing tests that pin L244, L254 and L260 (`tests/unit/audit/test_keyproof.py::test_the_rotation_warning_appears_only_for_a_whole_directory_rotation`, `tests/unit/audit/test_p410c_rec.py::test_every_system_verify_states_the_accepted_restart_limit`, `tests/unit/test_p410c_act_fixes.py::test_l260_a_dependencys_names_are_not_refused`; 24 passed). **Fixed.**

### Medium

**F-04 (Medium). README lines 7 and 107 point to planning drafts.** Line 7 names `docs/drafts/AGENT_draft.md` and `docs/drafts/SAFETY_draft.md` as the write-ups; line 107 takes the limits "from `docs/drafts/SAFETY_draft.md` section 10". Both drafts open with "Every statement is PLANNED, not built" (line 3 of each). `AGENT.md` and `SAFETY.md` exist at the root, and SAFETY.md §8.1 holds the same limits checked against the code. **Fix:** link `AGENT.md` and `SAFETY.md`; line 107 cites SAFETY.md §8. **Fixed.**

**F-05 (Medium). README line 44: "two unit tests fail when the temporary path is long" is stale.** P5-06e raised the CLI's line cap to 700 and shortens absolute paths in configuration refusals (`S/cli.py` lines 213-223, 246, 1754). The two tests SC names (`tests/unit/test_cli_serve_github.py::test_a_bad_github_configuration_refuses_before_anything`, `tests/unit/test_cli_stop_fallback.py::test_wrong_env_mode_still_stops`) passed with a 281-character `--basetemp` inside this worktree: 5 passed, rc 0. **Fix:** the sentence is removed; the test count and run time now name their sources (SC on `97c7db0`; PR4 line 670). **Fixed.**

**F-06 (Medium). README line 46: "Two recorded live runs".** `traces/live/` holds six (`traces/INDEX.md` lines 15-22, `421ac92`). **Fix:** six runs listed, each fact re-read from its trace: S02 FIXED $0.0812; S02 CANCELLED $0.0486 (ST-12, POL-18); S08 FIXED $0.0584 with 7 flags (5 on `h1`, 2 `security_deny`); S10 ESCALATED ST-06 $0.0034 with no `tool.*` event; S07 NEEDS_INFO ST-03 $0.0008 with a `write_reply_draft` to a local `reports/...clarification_draft.md`; S15 FIXED $0.1144 after a refused V1 (seq 166 `repro_failed` failed, seq 296 passed). All six replay rc 0, LIVE. **Fixed.**

**F-07 (Medium). README line 66: cost range, time and triage cost.** "S02-based live runs settled between $0.04 and $0.08 each and take under a minute; a run that stops at triage costs about $0.0004." In the cited document the S02-based runs that passed triage settled from $0.037 (OPS-1, killed) to $0.084 (IN-1), and G1 settled $0.121 (LA line 144); LA gives no run durations. The larger untuned baseline (BL lines 54-57, n = 36) has FIXED runs at a median $0.055 and 42.1 s (from $0.046 to $0.114; the slowest 93.6 s, S15 B) and stopping runs at a median $0.0003 (n = 23), with triage stops up to $0.0034 (S10 A, S11 B). The "$0.0004" holds for the red team's two triage stops only. **Fix:** two labelled lines, the untuned baseline (with its commit) and the red team, each with n and range. **Fixed.**

**F-08 (Medium). README line 103: message cutting is described as unfixed.** "the code fix is planned. The `drill kill` refusal without a key or Docker is cut this way today." Since P5-06e every CLI line goes through `_LINE_CAP` = 700 (`S/cli.py` lines 213-236), and the drill refusal's paths are shortened (line 2540). The no-key drill refusal (`S/killswitch/drill.py` lines 217-221) is 216 characters, so it is no longer cut (SC line 41 shows the old cut at 200). `test_a_long_refusal_is_one_line_and_not_cut_before_its_advice` passed. **Fix:** the current rule (700 characters, outside text cut sooner, paths shortened in configuration and drill refusals). **Fixed.**

**F-09 (Medium). AGENT.md line 159: "A Console or spend-cap error stops the run's budget".** The client "sets the persisted global budget stop" (`S/llm/client.py` lines 20-21); `engage_budget_stop` says "Only the CLI `rearm --budget` clears it" (`S/llm/budget.py` lines 423-425); new runs are refused while it is set (`S/cli.py` lines 755-759). The claims list's own source (row 68) shows this. **Fix:** "sets the persisted budget stop, which refuses every later model call and every new run until `sentinel rearm --budget`". **Fixed.**

**F-10 (Medium). SAFETY.md line 203: the page "writes no event, file or SQLite row".** The STOP buttons call `POST /api/kill`, whose route calls the kill switch's `request_kill` (`S/monitor/kill_route.py` lines 3-11); in OPS-1 the route's `request_kill` in the page process wrote its own `kill.completed` (LA line 94, observation 3). **Fix:** the page reads only through the trace reader, its one write path is a STOP click through `request_kill`, and otherwise it writes nothing. **Fixed in SAFETY.md.** The same stale sentence is in the docstring of `S/monitor/app.py` lines 5-6 (code: §6, L-1).

### Low

**F-11 (Low). README line 5: the tagline is not the pitch.** The brief (L-L15) asks for the `.agentware.toml` pitch word for word (`.agentware.toml` line 7; AGENT.md line 9 has it). **Fix:** the tagline is replaced by the pitch. **Fixed.**

**F-12 (Low). README line 7: the banner's marking rule does not hold.** Only line 24 says "(not verified in this draft)", while CS ran the quickstart, `demo` and the S02 run "as the README gives it" (CS line 22) and SC ran the keyless commands. **Fix:** the banner names the two runs that back the commands. **Fixed.**

**F-13 (Low). README line 14: "All code runs in a Docker sandbox".** SENTINEL's own process, its hardened host git (`S/hostgit.py`) and the intake parsers run on the host; SAFETY.md line 164 says "All repository and model-written code". **Fix:** the same wording as SAFETY.md. **Fixed.**

**F-14 (Low). README lines 13 and 114 use banned words in a negation** ("not 'proven'", "it is not tamper-proof"), so the banned-wording grep is not clean. **Fix:** "a fix it reports is 'verified against a regression test'"; "The audit trail is tamper-evident: it detects edits and gaps, and it does not prevent them". **Fixed.**

**F-15 (Low). README line 25 omits the git version.** `S/hostgit.py` line 93 sets `MIN_GIT_VERSION = (2, 32)` and lines 477-478 refuse an older git; `doctor` then blocks (`S/cli.py` lines 525-533). **Fix:** "`git` 2.32 or later". **Fixed.**

**F-16 (Low). README line 40: the key-entry step is untested and incomplete.** CS supplied the key through `SENTINEL_ENV_FILE` (CS line 9), so copying `.env.example` was never run as written. `S/config.py` lines 781-783 refuse an `.env` whose mode is not 0600. **Fix:** the mode rule and the "not part of the timed cold start" label. **Fixed.**

**F-17 (Low). README line 48: "the event page's HTTP kill" is not in the committed trace.** The run trace shows only "kill switch (ST-12)" (seq 214) and CANCELLED ST-12 POL-18 (seq 215); its `trigger_channel: cli` is how the run was started. The channel is recorded in the system trace and kill report, neither committed, and stated only in `traces/INDEX.md` line 18 and commit `6522d2b`. Under R-13 the trace wins. **Fix:** "stopped mid-fix by the kill switch (CANCELLED, ST-12, POL-18)", with the channel attributed to `traces/INDEX.md`. **Fixed.**

**F-18 (Low). README line 90: `serve --github` prerequisites are incomplete.** `_github_refusal` (`S/cli.py` lines 1188-1207) also needs `forge.kind = "github"`, `github.repo_id` and `github.owner_repo`. **Fixed.**

**F-19 (Low). README line 96: the `demo` row says "to a local PR".** Today it ends NEEDS_INFO at triage (README line 64; CS line 16). **Fix:** "meant to end in a local PR; today it ends NEEDS_INFO at triage". **Fixed.**

**F-20 (Low). README line 98: `trap run --output`.** `--output` is required unless `--dry-run` (`S/cli.py` lines 2315-2316) and must be outside the checkout or under `.sentinel/` (lines 2317-2320). **Fixed.**

**F-21 (Low). README line 101 omits exit code 1.** `trace verify` and `replay` return 1 for a defect (`S/cli.py` lines 27-28; `S/audit/verify.py` lines 90-95). **Fixed.**

**F-22 (Low). README line 112 and SAFETY.md line 352: an unknown-format secret "is redacted and flagged".** Only when the heuristic entropy detector finds it: SAFETY.md §4 states 250 of 20,000 missed (1.25 %, decision L270), and this audit's re-run missed 259 of 20,000 (1.29 %). **Fix:** "only when the entropy detector finds it", with the measured miss. **Fixed.**

**F-23 (Low). AGENT.md line 143: "The only external write is the pull request".** The push of the `sentinel/<item>` branch is a second external write (host git's `https` push, SAFETY.md §2.2; `push_branch` COMMITTED at seq 282 of `01M8JQHYHM1JKHT7TH1Q0Y4DKD`). **Fix:** "the push of branch `sentinel/<work item ID>` and the pull request from it". **Fixed.**

**F-24 (Low). AGENT.md lines 44 and 47: the state table.** Triage makes one call plus at most 2 re-prompts (`S/orchestrator/triage.py` lines 12-15). VERIFYING runs V5 first, then V2 to V4 on a fresh worktree, then V6, and a policy ESCALATE or a V6 stop category ends the run ESCALATED (`S/orchestrator/machine.py` lines 1494-1531; `S/orchestrator/v6.py` lines 12-14); the table said "V2 to V6 on a fresh worktree" and "a failure goes back to FIXING". **Fixed.**

**F-25 (Low). AGENT.md line 75: step 5's rule list omits forge actions.** The gate docstring adds "Forge actions get POL-12 and the binding D14 re-check at step 5" (`S/tools/gate.py` line 32). **Fixed.**

**F-26 (Low). AGENT.md line 181: "The full list of limits, with measured rates".** Neither file states a rate of record (SAFETY.md line 3). **Fix:** "neither states a success rate of record yet". **Fixed.**

**F-27 (Low). SAFETY.md line 304 cites K14 for "the gate does not run the action".** K14 checks that a blocked writer delays kill step 3 by at most 200 ms (`tests/unit/test_killswitch.py` lines 403-421). The direct tests are `tests/unit/test_gate_order.py::test_request_log_failure_fails_closed` and `::test_decision_log_failure_fails_closed` (lines 168, 177; passed). **Fix:** both cited for the gate; K14 kept for the kill path. **Fixed.**

**F-28 (Low). SAFETY.md line 208: `security.py` line numbers drifted.** On `421ac92` the login limit is at lines 48-49 and `token_matches` at 125-127; commit `4e2f078` added one docstring line. The other 34 line references hold. **Fix:** the two ranges; the header says the line references were re-checked on `421ac92`. **Fixed.**

**F-29 (Low). SAFETY.md lines 289 and 357: the compensation "runs only on a human command".** `compensation_for` (`S/killswitch/reconciler.py` lines 93-101) returns a text such as "delete the pushed branch ..."; "the kill path never runs it", and no CLI command runs it (12 commands). "A compensation command" reads as a SENTINEL command. **Fix:** "a text for a human to act on ..., which SENTINEL never runs". **Fixed.**

**F-30 (Low). SAFETY.md line 47: the network paths omit the image build.** The Dockerfile header says "The build is the one networked step" (`S/sandbox/image/Dockerfile` line 8; `S/sandbox/builder.py` line 15): Docker fetches the pinned base image and the hash-pinned packages when `doctor` builds. **Fix:** added to the list, with "a run never builds or pulls". **Fixed.**

**F-31 (Low). The four baseline traces back claims that did not cite them.** `traces/INDEX.md` lines 19-22 say the S08, S10, S07 and S15 traces back SAFETY.md §2.2-§2.4 and AGENT.md §2.1 and §2.5; neither file named them. **Fix:** one pointer each, every fact re-read from the trace: SAFETY.md §2.2 (S07, local clarification draft), §2.3 (S08, POL-11 DENYs at seq 91 and 190, then FIXED), §2.4 (S08 flags on `h1`, FIXED, pushed only to `sentinel/01M8K1E2E1S4WP4X26XNEV5C25`); AGENT.md §2.1 (S10, no tool call; the local escalation draft and maintainer summary are its only writes, seq 27) and §2.5 (S15, V1 at seq 166 and 296). **Fixed.**

**F-32 (Low). The SAFETY.md and AGENT.md headers send every claim to the P6-01 lists.** The corrections above are not in those lists. **Fix:** both headers also name this file. **Fixed.**

## 6. For the lead (not fixed here)

- **L-1 (code docstring).** `S/monitor/app.py` lines 5-6 say the page "writes no event, no file and no SQLite row (L15)"; the kill route writes through `request_kill` (F-10). The same kind of stale docstring as P6-01a F-3; a docstring-only change.
- **L-2 (README content, a new claim).** The brief (P6-01 item 4) wants the quickstart's measured times. CS has them: 23.4 s from clone to a finished `demo` and 62 s to a FIXED S02 run, both excluding key entry, which was not timed. Not added, because P6-02 adds no new claim.
- **L-3 (`traces/INDEX.md`, not this task's file).** Line 18 names the HTTP channel of `01M8JQNYZR1N5M5R8A34T33VA2`, which no committed file shows (F-17); exporting that run's kill report or system trace through POL-27 would make it checkable. Line 20 says the S10 run wrote "no file"; the trace shows its local escalation draft and maintainer summary (`report.written`, seq 27). "No repository file" would be exact.
- **L-4 (planning documents).** The planning-record banner of L-L17 ("planning record; the README and traces are authoritative") is not applied: planning documents are outside this task's edits.
- **L-5 (Trap Pack location, L-L8).** Neither `tests/trap_pack/` nor `trap_pack/RESULTS.md` exists, which matches "no results"; the README names neither yet.
- **L-6 (tier, R-08).** README line 27 still says the tier is not checked and points to `docs/drafts/README_draft.md` line 31, a planning placeholder.
- **L-7 (claim lists).** Agent rows 71 and 72 rest on other prose (the README, the task board); the code and `traces/INDEX.md` back them. Safety row A-02 cites K14 for the gate's fail-closed write (F-27).
- **L-8 (re-run).** After these edits, the P6-03 quickstart is unchanged; only explanatory text around it changed, so no cold-start re-run is needed for this commit.

## 7. Command results

| Command | Result |
|---|---|
| `date -u` | 2026-11-29 07:36:12 UTC at the start; 08:11 UTC before writing this file |
| `uv sync --offline` | rc 0 |
| `uv run sentinel --help` and every `--help` | rc 0; 12 commands |
| 41 named node IDs, `-m "not docker and not live and not browser"` | 127 passed, rc 0 |
| 6 node IDs for the corrections | 6 passed, rc 0 |
| 3 node IDs that pin L244, L254, L260 | 24 passed, rc 0 |
| the 2 long-path tests, 281-character `--basetemp` | 5 passed, rc 0 |
| `sentinel replay --no-key` on the 6 live traces | 6 of 6 rc 0, LIVE, structure intact |
| entropy probe re-run, n = 20,000 | 259 missed (1.29 %) |
| banned-wording grep after the corrections | no match, rc 1 |
| `gitleaks dir --redact --no-banner README.md AGENT.md SAFETY.md docs/reviews/P6-02_claims_audit.md` (gitleaks 8.30.1) | "no leaks found", rc 0 (it reported about 19.9 MB scanned, so it read more than the four files); the same scan of each file alone: rc 0 four times |
| `gitleaks git --staged --redact .` before the commit | in the commit message |

## 7. Lead follow-up (2026-11-29)

- **`src/sentinel/monitor/app.py` docstring:** corrected. It now says the page's one write path is a STOP click through the kill switch's `request_kill`. No behaviour changed.
- **`traces/INDEX.md` (L-3):**
  - The kill run's channel now cites its source, the lead's kill driver log (not committed): `POST /api/kill`, HTTP 202 "kill requested", request `01M8JQQ3F6FD7317CGF6MSJKPD`, 62 ms after `tool.started` at seq 213. The run trace records the kill, not the channel.
  - The S10 row now says SENTINEL wrote its local escalation draft and maintainer summary (`report.written`), and nothing to the repository.
- **P6-03 quickstart times:** added to the README quickstart, with the caveats of `docs/reviews/P6-03_cold_start.md` (a local clone, cached Docker base layers, key entry not timed).
- **L-L17 banner:** a "Planning record" banner was added after the title of the 18 files in `docs/plan/`, the 3 in `docs/drafts/` and `HANDOFF_RUTHLER.md`.
  - Each file gained two lines, so the five line citations in `docs/reviews/P6-01_claims_source_safety.md` that point into them were shifted by 2.
  - One of them, R-10, cited the wrong line from the start (a PR recall line). It now cites the billing line, `docs/drafts/SAFETY_draft.md:108`.
  - Older reviews keep their line numbers as of their own commit.
