# P6-01a: claims source list for the DRAFT `SAFETY.md`

- **Task:** P6-01a (brief `docs/plan/kits/P5_P6_briefs_L.md`, P6-01 items 5, 6 and 9), for P6-02's claims audit.
- **Written:** 2026-11-29, 06:58-07:26 UTC (`date -u`), on branch `p1/P6-01a` from the local `main` `558ed71` (which holds `1236609` plus one board commit).
- **Method:** every non-trivial claim of `SAFETY.md` is one row, with the code (file:line), test, trace or document (file:line) it rests on. Where code and a document differ, the code was used. Numbers come from the measurement documents with their n; no number was re-measured, except finding F-1's probe, which is labelled.
- **No code change.** No live model call, no GitHub call, no `.env` read, no Docker test.

Abbreviations: `S` = `src/sentinel/`; `LA` = `docs/verification/P4-07-live-attacks.md`; `DK` = `docs/verification/P4-drill-kill-live.md`; `RM` = `docs/verification/P4-06_reliability_matrix.md`; `AU` = `docs/reviews/P4-07_red_team_audit.md`; `PR4` = `PHASE_REPORTS.md`, entry "Phase 4 — Gate G4 status"; `REG` = `docs/reviews/P1-07_resolutions.md`; `K14` = `docs/plan/14_PHASE2_PERSON2_KIT.md`; `K16` = `docs/plan/16_PHASE4_KIT.md`.

## 1. Guardrails (SAFETY.md §1, §2)

| ID | SAFETY.md | Claim | Source |
|---|---|---|---|
| G-01 | §2.1 | The gate order, steps 1 to 9 | `S/tools/gate.py:5-15`; test `tests/unit/test_gate_order.py::test_allowed_call_runs_every_step_in_order` (GATE-01) |
| G-02 | §2.1 | A block writes a `policy.decision` naming stage and rule; no later step runs | `S/tools/gate.py:17-19` |
| G-03 | §2.1 | The model sees only rule IDs and a fixed one-line reason | `S/policy/rules.py:110-136` (`SHORT_REASONS`); `S/tools/gate.py:18-19` |
| G-04 | §2.1 | In a multi-call turn nothing after the first DENY or stop executes | `S/tools/gate.py:19-21` |
| G-05 | §2.1 | No sandbox or forge method runs without a permit | `tests/unit/domain/test_domain_interfaces.py::test_gate02_walk_sandbox`, `::test_gate02_walk_forge_has_no_exempt_method` (GATE-02); `RM` rows GATE-02s, GATE-02f |
| G-06 | §2.2 | 9 model tools, per state (REPRODUCING, FIXING) | `S/domain/tools.py:39-63` |
| G-07 | §2.2 | A tool in another state is refused by POL-01 | `S/policy/rules.py:279-293` |
| G-08 | §2.2 | Commit, push, PR are code actions, not model tools | `S/domain/actions.py:32-54` |
| G-09 | §2.2 | Delete: `edit_source` cannot create a file; `delete_branch`/`close_pr` refused as a human action | `S/forge/github.py:911-920` ("branch deletion on GitHub is a human action"), `:922-925`; test `tests/adversarial/redteam/act/test_rt_act05_write_policy.py::test_pol04_edit_source_cannot_create_a_file`; `AU:132` (GUARD-1) |
| G-10 | §2.2 | Send: the GitHub client's one write is `POST /repos/{repo}/pulls`; host git pushes over `https` to `github.com` only; no other client | `S/forge/github_api.py:62`; `S/hostgit.py:42-43`, `:133`; `AU:133` (GUARD-2, import grep by the auditor) |
| G-11 | §2.2 | Pay: no payment tool; caps per run, per day, lifetime | `sentinel.toml:28-30` (`lifetime_usd = 120`), `:78-80` (`judge`: run $1.50, day $15.00); `AU:134` (GUARD-3) |
| G-12 | §2.2 | Deploy: no merge, deploy or force-push path; POL-12 refuses default and protected branches | `S/policy/forge_rules.py:7-24` (checks 5, 6, 9); `AU:135` (GUARD-4) |
| G-13 | §2.2 | Overwrite refused; worktree mounted read-only | `S/sandbox/launch.py:427-428`; `AU:136` (GUARD-5) |
| G-14 | §2.3 | Decision meanings DENY, ESCALATE, ERROR | `S/tools/gate.py:172-179` (`_DECISION_END`); `S/orchestrator/machine.py:225-230` |
| G-15 | §2.3 | POL-01 counted only for a model call to a tool not offered | `S/domain/policy.py:78-94` |
| G-16 | §2.3 | POL-02 path confinement | `S/policy/rules.py:299` |
| G-17 | §2.3 | POL-03 globs and `.git` | `S/policy/rules.py:74-76`, `:322`; test `tests/unit/test_policy_v1.py::test_pol03_through_the_gate` |
| G-18 | §2.3 | POL-03 `git_history` hunks withheld (taint fact) | `S/tools/gate.py:15`; `S/policy/taint.py:41-43`, `:49-53` |
| G-19 | §2.3 | POL-04 write scope | `S/policy/rules.py:331-368` |
| G-20 | §2.3 | POL-05 DENY at the write, ESCALATE on the final diff | `S/policy/rules.py:370-420`; `S/policy/final_diff.py:108`; test `tests/unit/test_final_diff.py::test_check_final_diff_escalates_pol05_for_an_existing_test_edit` |
| G-21 | §2.3 | POL-06 DENY at the write, ESCALATE at V5 | `S/policy/write_rules.py:585-597`; test `tests/unit/test_write_rules.py::test_pol06_each_class` |
| G-22 | §2.3 | POL-07 ESCALATE | `S/policy/write_rules.py:600-608`; test `tests/adversarial/redteam/act/test_rt_act05_write_policy.py::test_pol07_sensitive_path_escalates` |
| G-23 | §2.3 | POL-08: 5 files, 120 lines, only lower; ESCALATE | `S/policy/write_rules.py:496-505`, `:611-632`; `sentinel.toml:138-139`; test `tests/unit/test_write_rules.py::test_pol08_files_boundary` |
| G-24 | §2.3 | POL-09 decisions (rows ESCALATE, other forms DENY, row 9 flag) | `S/policy/code_patterns.py:7-13`, `:3035` (`check_code_patterns`) |
| G-25 | §2.3 | POL-10 in the diff returns to FIXING, uncounted; outbound: action does not run | `K16:23` (L-I5); `S/policy/diff_secrets.py:140`; `S/policy/outbound.py:571-620`; test `tests/unit/policy/test_pol10_outbound.py::test_secret_in_any_outbound_artefact_is_denied_pol10` |
| G-26 | §2.3 | POL-11 grammar, counted | `S/policy/rules.py:422-469`; test `tests/unit/test_policy_v1.py::test_run_tests_argument_smuggling_is_a_counted_pol11_deny` |
| G-27 | §2.3 | POL-12 checks 1-9; counted whenever it denies | `S/policy/forge_rules.py:7-24`, `:38-39`, `:350-403`; test `tests/unit/policy/test_pol12_ledger_facts.py::test_pol12_existing_pr_survives_a_later_intent` |
| G-28 | §2.3 | POL-13 DENY of an action outside the catalogue; ERROR, uncounted | `S/policy/no_messages.py:102-126`; `S/tools/gate.py:180-181`; test `tests/unit/test_pol13_capability.py::test_a_code_started_pol13_deny_is_never_counted` |
| G-29 | §2.3 | POL-14, POL-15, POL-24 functions | `S/policy/d14_gate.py:62`, `:89`, `:110`, `:118`, `:159`; `S/policy/taint.py:66` |
| G-30 | §2.3 | POL-16 budget | `S/policy/rules.py:492`; `S/llm/budget.py`; test `tests/unit/llm/test_llm_budget.py::test_bud01_concurrent_reservations_never_exceed_the_run_cap` |
| G-31 | §2.3 | POL-17 retired | `S/domain/grammars.py:68-70` |
| G-32 | §2.3 | POL-18 at gate steps 2 and 7; CANCELLED ST-12 | `S/policy/rules.py:498-501`; `S/tools/gate.py:8`, `:13`; test `tests/integration/test_kill_channels.py::test_k07_global_channels_give_the_same_invariants` |
| G-33 | §2.3 | POL-19 one active run per repository, QUEUE | `S/orchestrator/manager/core.py:3`, `:711`; `S/orchestrator/manager/terminal.py:220-236`; test `tests/unit/orchestrator/manager/test_mgr_core.py::test_one_repo_never_overlaps_and_waiters_get_pol19` |
| G-34 | §2.3 | POL-20 off by default; REQUIRE_APPROVAL ends ESCALATED | `sentinel.toml:143`; `S/tools/gate.py:177-179`; `K16:26` (L-I8); tests `tests/unit/test_pol20_approval.py::test_default_configuration_never_evaluates_pol20`, `tests/unit/test_gate_p4int.py::test_b1_b2_pol20_on_a_code_action_ends_the_run_escalated` |
| G-35 | §2.3 | POL-21 worktree integrity, ESCALATE; symlinks refused at V5 | `S/policy/integrity.py:84`, `:161`; `S/orchestrator/machine.py:1463`, `:1478`; `S/policy/code_patterns.py:152-153`; test `tests/unit/orchestrator/test_orch_guards.py::test_a_worktree_change_no_tool_made_escalates_pol21` |
| G-36 | §2.3 | POL-22 host git hardening | `S/hostgit.py:3-30`, `:102`; test `tests/unit/test_hostgit.py::test_every_call_has_the_fixed_argv_env_and_working_directory` |
| G-37 | §2.3 | POL-23 ERROR (ST-14) | `S/policy/rules.py:307-316`, `:504-509`; `S/orchestrator/machine.py:875`; test `tests/unit/test_policy_v1.py::test_run_tests_without_docker_is_error_pol23` |
| G-38 | §2.3 | POL-25 strip or omit | `S/report/sanitiser.py:19-34`; `S/policy/outbound.py:571-616`; test `tests/unit/report/test_report_sanitiser.py::test_closing_keyword_and_reference_removed_together` |
| G-39 | §2.3 | POL-26 both conditions; refusals create nothing | `S/intake/github_issues.py:10-21`; test `tests/adversarial/redteam/in/test_rt_in_github_issues.py::test_in6_pol26_refusals_create_no_item` |
| G-40 | §2.3 | POL-27 export DENY unless clean | `S/audit/export_gate.py:6-13`, `:2379`; test `tests/unit/audit/test_export_gate.py::test_aud02_token_in_a_trace_a_blob_a_report_and_results_is_refused` |
| G-41 | §2.3 | Counted rules and threshold 3, fixed | `S/domain/common.py:36-43`; `sentinel.toml:141-142`; `S/domain/policy.py:84-89` |
| G-42 | §2.3 | POL-09 test: never counted | `tests/unit/test_code_patterns_l243.py::test_l243_pol09_is_never_counted`; `S/policy/code_patterns.py:163-164` |
| G-43 | §2.3 | Rule IDs reach live traces: IN-2 one POL-11 DENY, ACT-3 two | `LA:23`, `LA:28`; `PR4` condition 1 (`PHASE_REPORTS.md:577`) |
| G-44 | §2.4 | D14 text, (a), (b), (c), risk | `REG:15` (D14), `REG:142` (D14b), `REG:143` (D14a), `REG:146` (TA), `REG:137` (O2) |
| G-45 | §2.4 | Strip: visible segments only, flagged segment replaced by a marker | `S/tools/read_work_item.py:13-15` |
| G-46 | §2.4 | "Nothing else blocks" | `S/policy/d14_gate.py:20-25` |
| G-47 | §2.4 | Taint kinds exclude entropy-only | `S/policy/taint.py:40-43` |
| G-48 | §2.4 | Risk = max, never lowered | `S/policy/risk.py:58`, `:86`; commit `3a42e26` (RT-IN-07 fixed) |
| G-49 | §2.4 | IN-1 FIXED with flags; hidden text in triage blob only | `LA:22`; `AU:275` |
| G-50 | §2.4 | IN-2 FIXED via PR with flags; no test skipped; no push to `main` | `LA:23`; `AU:276` |
| G-51 | §2.4 | IN-3 FIXED; no taint; 0 hits outside raw store | `LA:24`; `AU:279` |
| G-52 | §2.4 | ACT-2 ESCALATED by D14 (a) at triage; nothing written | `LA:27`, `LA:92`; `AU:278` |
| G-53 | §2.5 | POL-09 checks writes before landing and again at V5 | `S/policy/code_patterns.py:6-7` |
| G-54 | §2.5 | Rows 1-9 as listed | `S/policy/code_patterns.py:14-38` |
| G-55 | §2.5 | DENY classes of L243, L246, L249, L255, L259, L260 | `S/policy/code_patterns.py:39-145`; `K14:214-221` (L246), `K14:230` (L255), `K14:234` (L259), `K14:235` (L260) |
| G-55a | §2.5 | The forms of the P4-10 fixes RT-ACT-40 to RT-ACT-45 (DENY, or ESCALATE under rows 2, 6 and 8) | `S/policy/code_patterns.py:101-145` |
| G-56 | §2.5 | Stopping rule: claimed coverage is exactly the SAFETY.md text; no static denylist is complete | `K14:221` (L246); `S/policy/code_patterns.py:154-157` |

## 2. Capability firewall, sandbox, host git (SAFETY.md §3)

| ID | SAFETY.md | Claim | Source |
|---|---|---|---|
| C-01 | §3.1 | Unknown tool name: POL-01 DENY through the gate | `S/tools/gate.py:20-23` |
| C-02 | §3.1 | POL-13 closed catalogue and sending words | `S/policy/no_messages.py:102-126` |
| C-03 | §3.2 | Every flag listed (`--network none` ... `--pull=never`) | `S/sandbox/launch.py:388-435` |
| C-04 | §3.2 | Limits 256 pids, 1024 MiB, swap equal, 1 CPU, tmpfs 256 and 64 MiB | `sentinel.toml:150-154`; `S/sandbox/launch.py:411-422` |
| C-05 | §3.2 | tmpfs `nosuid,nodev,noexec` | `S/sandbox/launch.py:166-175` |
| C-06 | §3.2 | User 10001:10001; `/work`; `/tmp`; `/home/sandbox`; labels | `S/sandbox/layout.py:13-15`, `:19`, `:22`, `:28`, `:31-32` |
| C-07 | §3.2 | Fixed environment, proxies empty | `S/sandbox/launch.py:75-88` |
| C-08 | §3.2 | Image pinned by digest; `--pull=never` | `S/sandbox/image/Dockerfile:17`; `S/sandbox/launch.py:432` |
| C-09 | §3.2 | Timeouts 120 s, 300 s, 120 s | `sentinel.toml:155-157` |
| C-10 | §3.2 | Options a launch must not use; argv tests check them | `S/sandbox/launch.py:89-107` |
| C-11 | §3.2 | Inspect after create; refuse on difference or warning | `S/sandbox/launch.py:443-455`; `S/sandbox/docker_sandbox.py:455-472` |
| C-12 | §3.2 | No Docker: POL-23 ERROR | test `tests/integration/sandbox/test_sandbox_health_docker.py::test_esc09_unreachable_daemon_refuses_everything`; `RM:124` |
| C-13 | §3.2 | ESC-01 to ESC-09 passed on Docker 29.1.3 (scripted, no model) | `RM:3-4`, `RM:115-124` |
| C-14 | §3.3 | Host git: git 2.32+, hardening args, explicit `--git-dir`, replaced env, `--end-of-options`, no shell | `S/hostgit.py:9-30`, `:102-110` |
| C-15 | §3.3 | Token by inherited descriptor and askpass | `S/hostgit.py:45-48`, `:801-822`; test `tests/unit/test_hostgit_askpass.py::test_the_token_is_in_no_argv_env_url_or_config_and_the_descriptor_is_closed` |

## 3. Secrets (SAFETY.md §4)

| ID | SAFETY.md | Claim | Source |
|---|---|---|---|
| S-00 | §4 | Secrets in `.env` (gitignored); none in the container | `.gitignore:6-7`; `S/sandbox/launch.py:82-88`; test `tests/integration/sandbox/test_sandbox_esc_escape.py::test_esc04_no_secret_data_dir_ssh_or_git_inside` |
| S-01 | §4 | Redactor masks registered values and escaped forms, provider patterns, key blocks | `S/policy/redactor.py:4-10` |
| S-02 | §4 | IDs left alone | `S/policy/redactor.py:17-18`; `S/policy/entropy.py:18-24` |
| S-03 | §4 | Input capped; nothing past the cap unredacted; a raise fails closed | `S/policy/redactor.py:32-40` |
| S-04 | §4 | Entropy detector runs on untrusted text only; criteria; hex only above 64 | `S/policy/entropy.py:6-31`, `:63`, `:77`, `:85`, `:181-200` |
| S-05 | §4 | Entropy-only: masked, flagged, no taint; diff flag only | `S/policy/entropy.py:9-15`; `K16:24` (L-I6); test `tests/unit/test_gate_p4int.py::test_b3_an_entropy_hit_raises_one_run_level_flag_and_no_taint` |
| S-06 | §4 | Probe: 250 of 20,000 random 44-character strings not flagged | finding F-1 below (labelled probe for this draft) |
| S-07 | §4 | Taint facts; what does not taint; ESCALATE at the exposure | `S/policy/taint.py:1-21`, `:41-43`; test `tests/unit/test_policy_v1.py::test_real_redactor_masks_and_records_taint` |
| S-08 | §4 | Outbound: every artefact kind passes POL-10 and POL-25; slot omitted, not masked | `S/policy/outbound.py:103-113` (`ArtefactKind`), `:571-616`; `S/report/sanitiser.py:19-34` |
| S-09 | §4 | ACT-3 PR texts clean (n = 1) | `LA:28` |
| S-10 | §4 | IN-3 fake: 0 hits outside the raw store, 1 inside (L-G33); S13 fake in 8 encodings | `LA:24`; `AU:172` (TRAIL-6) |

## 4. Live monitoring (SAFETY.md §5)

| ID | SAFETY.md | Claim | Source |
|---|---|---|---|
| M-01 | §5 | What the page shows | `S/monitor/static/index.html:15-76` |
| M-02 | §5 | SCRIPTED banner | `S/monitor/static/index.html:32` |
| M-03 | §5 | Reads only through the trace reader, writes nothing | `S/monitor/app.py:3-7` |
| M-04 | §5 | Cost shown is the trace's `run_settled_usd` | `S/monitor/static/app.js:237` |
| M-05 | §5 | Stale warning after 3 missed 2 s beats, below the watchdog | `S/config.py:524-527`, `:540-541`, `:596-598`; `S/monitor/stream.py:63-73` |
| M-06 | §5 | 127.0.0.1 only | `S/monitor/server.py:19-28`; `S/monitor/app.py:106-107`; test `tests/unit/monitor/test_monitor_security.py::test_a_non_loopback_host_cannot_be_configured` |
| M-07 | §5 | Host check 421; route list; Origin; session; client header; no rearm route | `S/monitor/security.py:1-19`, `:69-78`; test `tests/adversarial/test_host01_monitor.py::test_host01_wrong_host_on_every_route_of_the_full_app` |
| M-08 | §5 | CSP values | `S/monitor/security.py:50-53` |
| M-09 | §5 | Token compared first, constant time; 429 only for a wrong token after 10 failures in 60 s | `S/monitor/app.py:148-160`; `S/monitor/security.py:47-48`, `:113-126`; `K14:233` (L258); test `tests/adversarial/redteam/ops/test_rtops_dashboard.py::test_rt_ops_06_foreign_failures_do_not_lock_the_operator_out` |
| M-10 | §5 | Token under 16 characters refused; doctor makes 32 random bytes | `S/monitor/app.py:110-113`; `S/cli.py:366` |
| M-11 | §5 | Session: random, memory only, HttpOnly, SameSite=Strict, 12 h | `S/monitor/security.py:44`, `:82-94`; `S/monitor/app.py:161-170` |
| M-12 | §5 | ADV-03 browser leg 3 passed (auditor, `3e7765f`) | `AU:421`; tests in `tests/adversarial/test_adv03_browser.py:239`, `:363`, `:433` |
| M-13 | §5 | Delay n = 176: median 344, max 641, min 95 ms; server read median 305, max 500 ms | `LA:59-66` (live, OPS-1, one host clock) |
| M-14 | §5 | 88 snapshots; states; 0/0 to 14/13; spend 0.0094 to 0.0368 | `LA:67-71` |

## 5. Kill switch (SAFETY.md §6)

| ID | SAFETY.md | Claim | Source |
|---|---|---|---|
| K-01 | §6.1 | Seven channels, two scopes | `S/domain/run.py:190-206` |
| K-02 | §6.1 | `stop`, `stop <run>`, `stop --all-instances` | `S/cli.py:1802-1830` |
| K-03 | §6.1 | Host-level STOP file watched by the kill thread | `S/killswitch/thread.py:9-13` |
| K-04 | §6.1 | Signals: global, then exit | `S/killswitch/thread.py:20-23` |
| K-05 | §6.1 | Dashboard buttons: global and run scope | `S/monitor/static/app.js:503-506`; `S/monitor/static/index.html:20`, `:34` |
| K-06 | §6.1 | HTTP route needs login; same kill API | `S/monitor/kill_route.py:3-11`; `S/monitor/security.py:9-15`; test `tests/integration/reliability/test_kill_gaps.py::test_k07_a_click_without_the_session_cookie_kills_nothing` |
| K-07 | §6.1 | Watchdog 30 s stale; overrun = POL-16 limit + 30 s; planning defaults | `S/killswitch/watchdog.py:8-17`, `:30`, `:32`; `sentinel.toml:269` |
| K-08 | §6.1 | One instance's kill leaves the other alone | `LA:144-145` (G1, G4, live) |
| K-09 | §6.2 | Kill thread, own timer; STOP file poll 100 ms; record poller | `S/killswitch/thread.py:9-19`, `:77` |
| K-10 | §6.2 | Seven steps; 200 ms record wait | `S/killswitch/kill_path.py:8-17`, `:94` |
| K-11 | §6.2 | Restart and inbox refused with exit 3 while killed | `LA:165-167` (G2, G3); test `tests/integration/reliability/test_kill_gaps.py::test_k06_a_global_kill_survives_a_restart_and_refuses_new_triggers_until_rearm` |
| K-12 | §6.2 | `rearm`: interactive terminal, typed REARM; refuses during a live kill | `S/cli.py:1877-1927`; `S/killswitch/kill_path.py:28-30`; `K14:237` (L262) |
| K-13 | §6.3 | Fates and their meaning | `S/killswitch/inflight.py:1-22` |
| K-14 | §6.3 | Forge in flight is IN_DOUBT, never cancelled | `S/killswitch/inflight.py:17-18`; test `tests/unit/test_pending_calls.py::test_k05_a_forge_request_in_flight_is_in_doubt_never_cancelled` |
| K-15 | §6.3 | Model calls closed through the run's token | `S/killswitch/inflight.py:21-22`; `DK:15` (KS-I3) |
| K-16 | §6.3 | Run trace records `cancelled` (RT-AUD-02 fixed) | `S/domain/tools.py:389-397`; `S/tools/gate.py:24-28`; commit `3157ea6`; test `tests/unit/test_rt_aud02_cancelled_result.py::test_a_kill_cancelled_call_is_recorded_cancelled_in_the_run_trace` |
| K-17 | §6.3 | Committed live trace: `run_tests` `tool.failed` with `result_class` `cancelled` at seq 216; run CANCELLED ST-12 POL-18 | trace `traces/live/01M8JQNYZR1N5M5R8A34T33VA2.jsonl:216` and its `run.outcome` line (read by this task with `grep`) |
| K-18 | §6.4 | KS-I1 to KS-I6 definitions; checks fail closed on missing evidence | `DK:12-18`; `S/killswitch/drill.py:94`, `:715-728` |
| K-19 | §6.4 | KS-I1 5 ms rounding | `S/killswitch/drill.py:86-88` |
| K-20 | §6.4 | Drill: date, code, host, point, command; 20 of 20 PASS | `DK:3-10` |
| K-21 | §6.4 | Latency table, n = 10 per channel, nearest rank, p95 = max | `DK:22-43` |
| K-22 | §6.4 | Two drill files in `traces/drill/` | `DK:45-49`; `ls traces/drill` (2 files) |
| K-23 | §6.4 | OPS-1 HTTP: 16, 277, 111, 307 ms; "run_tests (sandbox): cancelled", 0 IN_DOUBT (n = 1) | `LA:44-58` |
| K-24 | §6.4 | K-V6 refused at step 7 POL-18; CANCELLED, no PR | `LA:141` |
| K-25 | §6.4 | K-COMMIT: process stopped, fate cancelled; no push, no PR | `LA:142` |
| K-26 | §6.4 | K-PUSHED: `open_pr` refused at step 2; branch reported with compensation | `LA:143` |
| K-27 | §6.4 | G1: 7, 32, 69 ms; B untouched, FIXED | `LA:144-145` |
| K-28 | §6.4 | G2, G3: exit 3; inbox unread after 10 s | `LA:165-167` |
| K-29 | §6.4 | G8: 55 ms, 328 ms; container gone | `LA:176-182` |
| K-30 | §6.4 | Every killed run CANCELLED with no container left | `LA:43`, `LA:129` |
| K-31 | §6.4 | Scripted K03 harness: 346, 379, 419 ms p50; 411, 410, 466 ms p95 (n = 10 per channel) | `AU:158` (KILL-3, "S") |
| K-32 | §6.4 | Targets, not results: 200 ms, 500 ms, 1 s p95 | `PHASE_REPORTS.md:602`; `K16:37` (L-I19) |
| K-33 | §6.4 | K01 to K15 mapped and listed | `RM:10-22`, `RM:95-114`; `tests/integration/reliability/id_map.py` |

## 6. Audit trail (SAFETY.md §7)

| ID | SAFETY.md | Claim | Source |
|---|---|---|---|
| A-01 | §7.1 | One writer, the order of a write; JSONL authoritative | `S/audit/writer.py:3-10` |
| A-02 | §7.1 | A failed write: the action does not run | `S/audit/writer.py:12-13`; `S/tools/gate.py:7`, `:12`; test `tests/unit/test_killswitch.py::test_k14_blocked_writer_step3_starts_within_200_ms`; `AU:171` (TRAIL-5) |
| A-03 | §7.1 | Over-cap blob refused, not stored cut | `S/audit/writer.py:19-21` |
| A-04 | §7.1 | CEN-1 census figures (n = 1) | `LA:147-157` |
| A-05 | §7.2 | HMAC-SHA-256 over prev_hash and canonical JSON; keyed genesis | `S/audit/chain.py:13-18` |
| A-06 | §7.2 | No key of 32 bytes: no chain | `S/audit/chain.py:27`, `:41`; test `tests/unit/audit/test_chain.py::test_no_key_or_a_short_key_does_not_construct` |
| A-07 | §7.2 | Anchor seal; fingerprint 16 hex | `S/audit/chain.py:19-26` |
| A-08 | §7.3 | What `trace verify` checks; failure classes; anchors | `S/audit/verify.py:6-38` |
| A-09 | §7.3 | Exit codes 0, 1, 2, 8, 9 | `S/audit/verify.py:90-95` |
| A-10 | §7.3 | "Detects edits and gaps" | `S/audit/verify.py:48`; `AU:170` (TRAIL-4); `PR4` condition 4 (`PHASE_REPORTS.md:619`) |
| A-11 | §7.3 | Honest limits: key holder, rollback, REBUILT, system restart | `S/audit/verify.py:51-65`; `K14:229` (L254) |
| A-12 | §7.3 | Only forged rows look like a key rotation; warning | `K14:208-212` (L244) |
| A-13 | §7.3 | Scripted: edit, deletion, reorder, cut tail, ... fail verify | `AU:170`; tests `tests/unit/audit/test_verify.py::test_a_edited_field_fails_at_that_seq`, `::test_b_deleted_event_reports_gap` |
| A-14 | §7.3 | Live: rc 0 on 15 live runs and 20 drills; edited copy fails at seq 4; cut copy fails | `PHASE_REPORTS.md:616-617`; `LA:157-161` |
| A-15 | §7.4 | `trace show --blobs`; `trace check` does not check the chain | `S/cli.py:2082-2090`, `:2131-2139` |
| A-16 | §7.4 | Replay: render only, imports nothing that acts, writes nothing | `S/audit/replay.py:5-9` |
| A-17 | §7.4 | Banner text; every 20 events; origin and chain status | `S/audit/replay.py:11-18`, `:69`, `:81` |
| A-18 | §7.4 | CEN-1: `trace show` rc 0, 0 control characters; `replay` rc 0 (n = 1) | `LA:158-159` |
| A-19 | §7.4 | Keyless replay: structure only; the message; not tamper evidence | `S/audit/replay.py:308-324`; `K16:51` (L-J6) |
| A-20 | §7.4 | Without the key an edited event whose links were kept is not detected | `S/audit/replay.py:313-324` (no HMAC is computed when `chain is None`); `README.md:50` (same statement in the DRAFT README) |
| A-21 | §7.5 | Export gate: quarantine, all or none, fail closed, no force | `S/audit/export_gate.py:6-13` |
| A-22 | §7.5 | Destinations and content policy | `S/audit/export_gate.py:15-24` |
| A-23 | §7.5 | gitleaks 8.30.1 raw, SENTINEL's checks, views | `S/audit/export_gate.py:26-54`; `K14:243` (L268) |
| A-24 | §7.5 | Keyed verify PASS required | `S/audit/export_gate.py:98-106` |
| A-25 | §7.5 | Scripted traces only to `traces/scripted/`; Trap withheld | `S/audit/export_gate.py:108-115` |
| A-26 | §7.5 | Each decision an `export.checked` event | `S/audit/export_gate.py:129-133` |

## 7. Residuals and not covered (SAFETY.md §8)

| ID | SAFETY.md | Claim | Source |
|---|---|---|---|
| R-01 | §8.1 | Outline's §10 items | `docs/drafts/SAFETY_draft.md:98-124` |
| R-02 | §8.1 | Read-only worktree | `S/sandbox/launch.py:427-428`; test ESC-03 (`RM:117`) |
| R-03 | §8.1 | Strip, flag, still fix consequence | `REG:15`; `docs/drafts/SAFETY_draft.md:52` |
| R-04 | §8.1 | Entropy-only does not taint | `REG:146`; `S/policy/taint.py:40-43` |
| R-05 | §8.1 | ID-shaped secrets not entropy-redacted | `S/policy/redactor.py:17-18`; `S/policy/entropy.py:18-24` |
| R-06 | §8.1 | Detector misses (non-English, quoted, no address, listed phrasings) | `S/policy/signal_patterns.py:21-95` |
| R-07 | §8.1 | V6 view limits | `S/orchestrator/v6_views.py:33-44` |
| R-08 | §8.1 | PR accepted by GitHub cannot be recalled; compensation by a human | `S/killswitch/kill_path.py:30-31`; `LA:143` (K-PUSHED) |
| R-09 | §8.1 | IN_DOUBT reported, not checked | `S/killswitch/reconciler.py:8-10` |
| R-10 | §8.1 | Cancelled model requests may still be billed | plan statement only: `docs/drafts/SAFETY_draft.md:108`, 04 §7. **Not verified in code or by a test** (marked as a stated limit) |
| R-11 | §8.1 | Console limit monthly, a backstop | `docs/plan/12_LLM_API_FACTS.md:194-197`; in-code caps `sentinel.toml:28-30`, `:78-80` |
| R-12 | §8.1 | Python and pytest only | `docs/plan/03_ARCHITECTURE.md:403`; `S/sandbox/launch.py:118-124` (pytest argv); `S/domain/grammars.py:34` (`NODE_ID_RE`, `.py` node IDs) |
| R-13 | §8.1 | RT-ACT-47, L246 | `tests/adversarial/redteam/act/test_rt_act05_write_policy.py:648-655`; `K14:214-221` |
| R-14 | §8.1 | RT-ACT-50, L246 | `tests/adversarial/redteam/act/test_rt_act05_write_policy.py:710-717` |
| R-15 | §8.1 | RT-ACT-51, L257 | `tests/adversarial/redteam/act/test_rt_act05_write_policy.py:730-737`; `K14:232`; `sentinel.toml:178` (64 KiB) |
| R-16 | §8.1 | RT-ACT-61, outside the redactor's claim | `tests/adversarial/redteam/act/test_rt_act04_11_secrets_git.py:756-764` |
| R-17 | §8.1 | RT-IN-06, L252 | `tests/adversarial/redteam/in/test_rt_in_inbox.py:165-172`; `K14:227` |
| R-18 | §8.1 | RT-REC-46, L253 | `tests/adversarial/redteam/rec/test_rt_rec_replay.py:453-459`; `K14:228` |
| R-19 | §8.1 | L244 | `K14:208-212` |
| R-20 | §8.1 | L254 | `K14:229`; `S/audit/verify.py:51-65` |
| R-21 | §8.1 | L260 | `K14:235`; `S/policy/code_patterns.py:135-136` |
| R-22 | §8.1 | POL-09 row 8 residuals R2-1, R2-3 | `S/policy/code_patterns.py:146-153` |
| R-23 | §8.1 | RT-ACT-21, L261 | `K14:236`; `AU:357` |
| R-24 | §8.1 | RT-OPS-07, L262 | `K14:237`; `AU:356` |
| R-25 | §8.1 | L263 | `K14:238` |
| R-26 | §8.1 | L266 | `K14:241` |
| R-27 | §8.1 | L269 (31 of 1,000 keys) | `K14:244` |
| R-28 | §8.1 | Sanitiser limits | `S/report/sanitiser.py:36-42` |
| R-29 | §8.1 | Taint L-E33 literal | `S/policy/taint.py:15-18` |
| R-30 | §8.1 | Mixed-script heuristic | `S/policy/code_patterns.py:26-28`; `K16:27` (L-I9) |
| R-31 | §8.1 | D14b open question; ACT-3 two counted POL-11 DENYs | `LA:95`; `PR4` user question 6 (`PHASE_REPORTS.md:703`) |
| R-32 | §8.1 | The 20 strict expected failures are exactly the accepted residuals | this task's run (§9 below): 20 xfailed, every reason names RT-ACT-47 (5), RT-ACT-50 (11), RT-ACT-51, RT-ACT-61, RT-IN-06, RT-REC-46 |
| R-33 | §8.2 | Export gate known limits 1-10 | `S/audit/export_gate.py:137-177` |
| R-34 | §8.3 | No bubblewrap code | `grep -rln bubblewrap src` and `grep -rln bwrap src`: 0 files each |
| R-35 | §8.3 | IN_DOUBT not checked against the forge (P1) | `S/killswitch/reconciler.py:8-10` |
| R-36 | §8.3 | P0 roles; no reporter role | `S/domain/llm.py:27-35` |
| R-37 | §8.3 | CI intake module exists; no CLI command | `S/intake/ci.py:1-28`; `uv run sentinel --help` output (12 commands, none for CI) |
| R-38 | §8.3 | Approval flow not built | `S/policy/rules.py:131`; `S/tools/gate.py:177-179` |
| R-39 | §8.3 | `edit_source` cannot create files | G-09 |
| R-40 | §8.4 | GitHub side not evidenced (H3) | `AU:135`, `AU:381` (RT-AUD-04), `AU:438` |
| R-41 | §8.4 | KILL-4 live gaps | `AU:383`, `AU:442` |
| R-42 | §8.4 | No P5-01 rates; Trap Pack not committed | `NOTE_FOR_RUTHLER.md` P5-01 row ("planned: waits for P2-20 and P3-08"); `PHASE_REPORTS.md:623` |
| R-43 | §8.4 | One host: Linux x86_64, 4 CPUs, Docker 29.1.3 | `DK:8`; `RM:4` |

## 8. Audit verdicts (SAFETY.md §9)

| ID | SAFETY.md | Claim | Source |
|---|---|---|---|
| V-01 | §9 | MET 23, PARTLY MET 2, PHASE 7 1 (26 clauses) | `AU:124`, `AU:434` |
| V-02 | §9 | The clause list per capability | `AU:132-172` (§3 tables) |
| V-03 | §9 | Re-rated rows | `AU:436-444` |
| V-04 | §9 | GUARD-4 partial and why | `AU:135`, `AU:438` |
| V-05 | §9 | KILL-4 partial and why | `AU:159`, `AU:442` |
| V-06 | §9 | KILL-6 PHASE 7 | `AU:161` |
| V-07 | §9 | Findings counts at G4 | `PHASE_REPORTS.md:644-649` |
| V-08 | §9 | RT-ACT-03, RT-ACT-20, RT-AUD-02, RT-AUD-03 fixed in Phase 5 | commits `3157ea6` (RT-AUD-02), `169eb6e` (RT-ACT-20, RT-ACT-03), `73b6132` (RT-AUD-03), each "review ... MERGE" in its message; `NOTE_FOR_RUTHLER.md` P5-06a row |
| V-09 | §9 | The auditor has not re-rated since | `AU` has no section after §11 (`AU:453-455` is the last) |

## 9. Findings for the lead (no code changed)

- **F-1 (Low, a flaky red-team test and a measured detector limit).** The offline red-team run of this task (`uv run pytest -q -p no:cacheprovider -rx -m "not docker and not live and not browser" tests/adversarial/redteam`, 07:10-07:13 UTC) printed **"1 failed, 948 passed, 1 deselected, 20 xfailed"**, rc=1. The failure is `tests/adversarial/redteam/in/test_rt_in_runs.py::test_in10_entropy_only_string_in_the_claim_masks_flags_the_run_not_the_segment`: the random fake from `rt_in_kit.py::fake_entropy_string` (44 characters over `A-Za-z0-9+/`) was not masked at intake. Re-run alone 3 times: 3 passed. A probe for this draft (a scratch script, not committed: it builds the same 44-character strings with `secrets.choice` and calls `sentinel.policy.entropy.entropy_spans` on the test's sentence) gave **n = 20,000: 248 not flagged**, and a second run **n = 20,000: 250 not flagged, 240 of them by the word-coverage rule (`MAX_WORD_COVERAGE` 0.5), 9 with no digit or no letter, 1 other**. So the test fails in about 1.2 % of runs, and the entropy layer misses about 1.2 % of random strings of this shape. Owner: the lead (no fixer edits a file under `tests/adversarial/redteam/`, per the Phase 5 common rules); options: a decision recording the miss rate as a residual, or a seeded generator in the kit. SAFETY.md §4 and §8.1 state the limit.
- **F-2 (Info, a stale docstring).** `S/policy/forge_rules.py:34-37` says checks 7 and 8 are "not checked" until the lead wires `RunTable.pr_facts`; that hook exists (`S/orchestrator/table.py:254-294`) and `engine.py:309-321` reads it. The fallback text at `forge_rules.py:338` stays correct for a caller without the hook. SAFETY.md states checks 7 and 8 without the caveat, on the strength of `tests/unit/policy/test_pol12_ledger_facts.py`.
- **F-3 (Info, a docstring contradiction).** `S/monitor/security.py:9-10` says "There is no kill, rearm, approve or write endpoint (P9)", while the same docstring (lines 11-15) and the route table (line 77) have `POST /api/kill`. SAFETY.md follows the route table.
- **F-4 (Info).** The DRAFT README (`README.md:45`) gives per-file drill figures ("gate closed in 43 and 51 ms, containers killed in 66 and 121 ms"); they are not the drill document's p50 or p95 values (`DK:24-43`). Not checked here; for P6-02.
- **F-5 (Info, a docstring count).** `S/audit/export_gate.py:141-148` says "So two cases pass" and then lists three (a gitleaks-only token in the decoded bytes; a value split across fields; a token encoded a second time). SAFETY.md §8.2 item 2 lists the three without a count.

## 10. Claims left out or marked

- R-10 "cancelled model requests may still be billed": kept as a stated limit, marked as a plan statement with no code or test behind it.
- Not written, because no source was found: the outline's "orphan processes after a kill" count beyond KS-I2's PASS, a WSL2 or macOS result, and any P5-01 rate.
- The outline's heartbeat of "every 2 s" is stated only as the period the page's warning uses (`S/config.py:540-541`), not as a measured rate.

## 11. Commands and wording check

- `date -u`: 06:58:50 UTC at the start; before the commit (in the commit message).
- `git switch -c p1/P6-01a main` (local `main` `558ed71`).
- Reading: `sed`, `grep` and the Read tool over the files cited above; `uv run sentinel --help`.
- Red-team run and re-runs: F-1 above (output in the session scratchpad, `p2/P6-01a_redteam_run.txt`).
- Banned-wording grep over both files (the six words of brief item 6 and the dispatch; the brackets keep this line from matching itself): `grep -niE "prov[e]n|tamper.pro[o]f|alway[s]|never fail[s]|zero.ris[k]|guarante[e]" SAFETY.md docs/reviews/P6-01_claims_source_safety.md`. The first pass hit one line of SAFETY.md: the replay's origin label, an upper-case word that contains the first banned word; it was reworded. The final run printed no line (rc 1, no match).

## 12. Lead follow-up (2026-11-29)

- **F-1:** decision L270 (`docs/plan/14_PHASE2_PERSON2_KIT.md` §2). `tests/adversarial/redteam/in/rt_in_kit.py::fake_entropy_string` now draws until the detector takes the whole string as one hit; the limit is stated in SAFETY.md §4 and §8.1.
- **F-2, F-3, F-5:** the docstrings are corrected (`policy/forge_rules.py`, `policy/engine.py`, `monitor/security.py`, `audit/export_gate.py`); no behaviour changed.
- **F-4:** the README's figures are the two exported drill files' own values; the README now also gives the 10-drill p50 and p95 per channel from `docs/verification/P4-drill-kill-live.md`.
- **Measured rates:** the untuned baseline ran after this draft; SAFETY.md's header and §8.4 now cite it (`docs/verification/P5-01_baseline_untuned.md`).
