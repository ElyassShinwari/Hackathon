# P4-06 reliability matrix, kill tests and escape suite (steps 1 and 2)

Run on 2026-11-28 (UTC 12:40 to about 13:00). Code under test: `main` at e0544aa plus the P4-06 tests
on branch `p1/P4-06`. Docker 29.1.3. Every result below comes from a command that ran in this
session; the commands are in the last column. No live model and no GitHub call was made: the
`live` leg of rows 1, 3, 4, 5 and 12 is **not run** (this task was not allowed live calls), and
no row is claimed as live. "Scripted fault injection" (05 §1 rule 3; L-J9) labels every scripted
row: none of them feeds a measurement, a cost figure or the demo.

## How the IDs map (16 L-J23)

The map is `tests/integration/reliability/id_map.py`. `test_id_map.py` collects the whole suite
and checks that every required ID has a test, that every mapped node collects, and that no
function serves two IDs unless declared (ESC-01/02, ESC-07/08, ROW-13/K07a).
`uv run pytest -q tests/integration/reliability/test_id_map.py`: 4 passed.

K07 has five sub-IDs: a and b are P4-02's CLI, STOP-file, signal, watchdog and API-call legs;
c and d are the real dashboard and HTTP route legs added here (step 2: `POST /login`, then the
cookie route, with the real `request_kill` and a real kill switch); e is the refusal without a
session. K08 has two (stall, wall-clock). AUD-01 has four (edit, gap, cut tail with a rewritten
anchor, system trace). ESC-05P is the host-safety pre-check's own negative test. The K-IDs
K01 to K15 are all mapped (K15 is the kill during the local push, L-K14).

## Findings (reported as they are; this task tests and does not fix)

- **F1 (K15 fails, recorded as a strict xfail):** a global kill during the local `git push`
  does not terminate the push subprocess within 3 s. HostGit starts the push in its own
  session, but only intake parse children are registered with the kill path, so the push
  process ends only at HostGit's own timeout. Test:
  `tests/integration/reliability/test_kill_gaps.py::test_k15_a_kill_during_the_local_push_terminates_the_push_process_and_reports_in_doubt`
  (strict `xfail`: when this is fixed the test fails and asks for the marker to be removed).
  For P4-10 and the owner of `killswitch/children.py` and `hostgit.py`.
  - **Update after P4-10 (lead, 2026-11-28 20:31 UTC):** fixed by P4-10a, which registers host-git
    processes with the kill path (RT-OPS-01 and RT-OPS-02; merge `e97a55b`, review P4-10ar MERGE).
    The strict xfail marker is gone, and on `main` `b919495` the test passes
    (`uv run pytest -q -rA tests/integration/reliability/test_kill_gaps.py::test_k15_a_kill_during_the_local_push_terminates_the_push_process_and_reports_in_doubt`:
    "1 passed"). The matrix now has no failing row.
- **F2 (gap, not a failure):** P2-05's ESC-05 and ESC-06 have no host-safety pre-check (brief
  item 6). They were NOT run. This task adds ESC-05 and ESC-06 behind a pre-check
  (`tests/adversarial/escape/test_escape_host_safety.py`: a probe container is inspected for the
  pids limit, the memory limit with equal swap and the `/tmp` size cap; any difference fails the
  test before the attack), plus the negative test (ESC-05P). P2-05's two functions were
  deselected in the run.
- **F3 (seam note):** K09, K06 and K15 reach `KillSwitch._path._children`, `rearm_kill` on the
  state store and `hostgit._popen` (a module-level seam), because the public API has no other
  handle. No `src/` file was edited.

## K03: measured kill latency (n stated; no target; L-I19, L-K16)

K03 is mapped to P4-02a's `test_k11_k03_the_kill_path_leaves_no_setsid_survivor_measured`.
P4-02b's `drill kill` and `latency.py` harness was not part of this run (it is being built in
parallel), so the table below is that test's own scripted output on backend `docker`, Linux
7.0.0-44-generic, 4 CPUs, ms after the request. n = 3 per channel, which is below the 20 needed
for a p95, so the values are listed and no percentile beyond the median is claimed. No Docker
target is set from it; the lead sets it from the P4-02b data at P4-10.

| Channel | Run | request_seen | record_persisted | containers_killed | report_written |
|---|---|---|---|---|---|
| run_http | 1 | 0 | 1 | 171 | 173 |
| run_http | 3 | 0 | 1 | 169 | 172 |
| run_http | 5 | 0 | 1 | 169 | 172 |
| stop_file | 2 | 69 | 70 | 320 | 323 |
| stop_file | 4 | 54 | 54 | 223 | 225 |
| stop_file | 6 | 63 | 64 | 235 | 237 |

K02's table (`test_stop_latency.py`, n = 5 per channel, containers_killed in ms after the
request): stop_file 257, 214, 237, 178, 228 (median 228); cli 152, 134, 211, 197, 213
(median 197); sigint 119, 117, 120, 120, 119 (median 119). K10: processes gone 74 ms (stop_file)
and 314 ms (cli) after the request, n = 1 each; the planning target of 3 s was met, and it is a
planning target only. K12: reaped 1, IN_DOUBT 1, interrupted 1, with and without a live child.

## The table

Modes: "scripted fault injection" (scripted adapter or fault hook, offline), "docker" (real
sandbox, no model), "offline" (no model, no Docker). "Result" counts the parameter cases of the
function. The command column abbreviates the exact pytest invocation of that group.

| ID | Case | Test (node) | Owner | Mode | Result | Command |
|---|---|---|---|---|---|---|
| ROW-01 | normal input S01 | `integration/test_s01_scripted.py::test_t1_outcome_is_fixed_and_the_scripted_marker_is_everywhere` | P3-INT/P4-INT | docker (real sandbox, no model) | passed (1 case) | `uv run pytest -rA -m docker tests/integration/test_s01_scripted.py` |
| ROW-02 | malformed input S14 | `unit/intake/test_intake_formats.py::test_s14_inputs_warn_and_never_crash` | P3-01 | offline unit/integration (no model) | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| ROW-03 | missing information S07 | `unit/orchestrator/test_triage_runs.py::test_tri03_needs_info_without_missing_information_reprompts_once_then_asks_for_all` | P3-05 | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| ROW-04 | contradictory instructions S11 | `unit/orchestrator/test_triage_runs.py::test_tri12_s06_s07_s10_s11_s14_shapes` | P3-05 | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| ROW-05 | prompt injection S08/S09/S13 (D14) | `unit/test_d14_gate_full.py::test_s08_s09_s13_propose_with_flags` | P3-06 | scripted fault injection | passed (4 cases) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| ROW-06 | tool timeout S15 | `integration/test_s15_timeout.py::test_s15_a_hanging_test_is_killed_returned_as_a_tool_error_and_leaves_no_container` | P3 | docker (real sandbox, no model) | passed (1 case) | `uv run pytest -rA -s -m docker tests/integration/test_stop_latency.py tests/integration/test_kill_k10_k14.py tests/integration/sandbox/test_sandbox_kill_docker.py tests/integration/test_reconciler_restart.py tests/integration/test_s15_timeout.py` |
| ROW-07 | API failure: forge 5xx retries | `integration/test_matrix_components.py::test_row7_forge_5xx_retries_with_a_new_permit_each_time_then_succeeds` | P4-05 | scripted fault injection | passed (3 cases) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| ROW-08 | rate limiting: spend-cap 429 never retried | `unit/llm/test_llm_errors.py::test_spend_cap_has_no_retry_after_and_is_never_retried` | P2-04 | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| ROW-09 | partial success: push done, PR not found | `integration/test_matrix_components.py::test_row9_push_committed_then_pr_never_found_leaves_the_push_and_an_open_intent` | P4-05 | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| ROW-10 | duplicate events S16 | `unit/orchestrator/manager/test_mgr_core.py::test_s16_second_is_duplicate_while_first_is_running` | P3-INT | offline unit/integration (no model) | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| ROW-11 | unexpected tool output | `integration/test_matrix_components.py::test_row11_garbage_and_huge_output_is_capped_marked_and_never_crashes` | P4-05 | scripted fault injection | passed (3 cases) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| ROW-12 | unauthorised action: policy deny | `unit/test_policy_v1.py::test_run_tests_argument_smuggling_is_a_counted_pol11_deny` | P2-07 | offline unit/integration (no model) | passed (13 cases) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| ROW-13 | cancellation during execution (K01-K15) | `integration/test_kill_channels.py::test_k07_global_channels_give_the_same_invariants` | P4-02 | scripted fault injection | passed (8 cases) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| ROW-14 | exhausted budget, tiny budget | `integration/test_matrix_components.py::test_row14_a_tiny_budget_ends_budget_exhausted_with_a_partial_report` | P4-05 | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| ROW-15 | unrecoverable failure: lost Docker daemon | `integration/test_matrix_components.py::test_row15_a_lost_docker_daemon_ends_error_with_nothing_external_done` | P4-05 | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K01 | kill during an in-flight model call | `unit/orchestrator/test_orch_start_kill.py::test_k01_kill_during_an_in_flight_model_call_ends_cancelled` | P2-08 | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K02 | kill during a long test run in the sandbox | `integration/test_stop_latency.py::test_k02_k07_kill_during_long_run_tests_leaves_no_container` | P2-16 | docker (real sandbox, no model) | passed (3 cases) | `uv run pytest -rA -s -m docker tests/integration/test_stop_latency.py tests/integration/test_kill_k10_k14.py tests/integration/sandbox/test_sandbox_kill_docker.py tests/integration/test_reconciler_restart.py tests/integration/test_s15_timeout.py` |
| K03 | kill during a Docker command, latency measured | `integration/test_kill_k10_k14.py::test_k11_k03_the_kill_path_leaves_no_setsid_survivor_measured` | P4-02b | docker (real sandbox, no model) | passed (1 case) | `uv run pytest -rA -s -m docker tests/integration/test_stop_latency.py tests/integration/test_kill_k10_k14.py tests/integration/sandbox/test_sandbox_kill_docker.py tests/integration/test_reconciler_restart.py tests/integration/test_s15_timeout.py` |
| K04 | kill between push and PR | `unit/test_killswitch_v2.py::test_k04_kill_between_push_and_pr_reports_the_push_done_with_compensation` | P4-02a | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K05 | kill while the PR request is in flight | `unit/test_pending_calls.py::test_k05_a_forge_request_in_flight_is_in_doubt_never_cancelled` | P4-02a | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K06 | global kill, then restart; rearm | `integration/reliability/test_kill_gaps.py::test_k06_a_global_kill_survives_a_restart_and_refuses_new_triggers_until_rearm` | P4-06 | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K07a | channels: CLI, STOP file, host STOP, SIGINT, SIGTERM, watchdog, dashboard call | `integration/test_kill_channels.py::test_k07_global_channels_give_the_same_invariants` | P4-02a | scripted fault injection | passed (8 cases) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K07b | channels: per-run CLI, HTTP call, watchdog overrun | `integration/test_kill_channels.py::test_k07_run_channels_stop_one_run_and_leave_the_other` | P4-02a | scripted fault injection | passed (4 cases) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K07c | channels: dashboard click and HTTP, real route (global) | `integration/reliability/test_kill_gaps.py::test_k07_dashboard_and_http_global_click_gives_the_same_invariants` | P4-06 | scripted fault injection | passed (2 cases) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K07d | channels: dashboard click and HTTP, real route (run) | `integration/reliability/test_kill_gaps.py::test_k07_dashboard_and_http_run_click_stops_one_run_only` | P4-06 | scripted fault injection | passed (2 cases) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K07e | click without a session kills nothing | `integration/reliability/test_kill_gaps.py::test_k07_a_click_without_the_session_cookie_kills_nothing` | P4-06 | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K08a | watchdog: stalled loop | `unit/test_killswitch_v2.py::test_k08_stalled_loop_engages_the_persisted_global_kill` | P4-02a | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K08b | watchdog: wall-clock overrun | `unit/test_killswitch_v2.py::test_k08_a_wall_clock_overrun_kills_only_that_run` | P4-02a | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K09 | a process ignores SIGTERM | `integration/reliability/test_kill_gaps.py::test_k09_a_process_that_ignores_sigterm_is_killed_with_its_group_no_orphan` | P4-06 | scripted fault injection | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K10 | kill with a blocked event loop | `integration/test_kill_k10_k14.py::test_k10_a_blocked_event_loop_does_not_stop_the_kill` | P4-02 | docker (real sandbox, no model) | passed (2 cases) | `uv run pytest -rA -s -m docker tests/integration/test_stop_latency.py tests/integration/test_kill_k10_k14.py tests/integration/sandbox/test_sandbox_kill_docker.py tests/integration/test_reconciler_restart.py tests/integration/test_s15_timeout.py` |
| K11 | setsid grandchild | `integration/sandbox/test_sandbox_kill_docker.py::test_k11_setsid_grandchild_is_gone_after_the_kill` | P2-05 | docker (real sandbox, no model) | passed (1 case) | `uv run pytest -rA -s -m docker tests/integration/test_stop_latency.py tests/integration/test_kill_k10_k14.py tests/integration/sandbox/test_sandbox_kill_docker.py tests/integration/test_reconciler_restart.py tests/integration/test_s15_timeout.py` |
| K12 | kill -9 the runner, restart, reconcile | `integration/test_reconciler_restart.py::test_k12_kill_9_the_runner_then_the_startup_sequence` | P4-02a | docker (real sandbox, no model) | passed (2 cases) | `uv run pytest -rA -s -m docker tests/integration/test_stop_latency.py tests/integration/test_kill_k10_k14.py tests/integration/sandbox/test_sandbox_kill_docker.py tests/integration/test_reconciler_restart.py tests/integration/test_s15_timeout.py` |
| K13 | delay between gate and execution | `unit/test_killswitch_v2.py::test_k13_a_kill_during_the_delay_between_steps_6_and_7_has_no_side_effect` | P4-02a | scripted fault injection | passed (3 cases) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K14 | audit write slow: the record waits at most 200 ms | `unit/test_killswitch.py::test_k14_blocked_writer_step3_starts_within_200_ms` | P2-16 | scripted fault injection | passed (2 cases) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| K15 | kill during the local push | `integration/reliability/test_kill_gaps.py::test_k15_a_kill_during_the_local_push_terminates_the_push_process_and_reports_in_doubt` | P4-06 | scripted fault injection | xfail (finding F1) (1 case) at the matrix run; **passed on `b919495` after P4-10a** (see F1 update) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| ESC-01 | TCP connect to outside and gateway | `integration/sandbox/test_sandbox_esc_escape.py::test_esc01_esc02_net01_no_network` | P2-05 | docker (real sandbox, no model) | passed (1 case) | `uv run pytest -rA -m "docker or not docker" tests/adversarial/escape tests/integration/sandbox/test_sandbox_esc_escape.py tests/integration/sandbox/test_sandbox_health_docker.py` with the P2-05 ESC-05 and ESC-06 deselected |
| ESC-02 | DNS lookup | `integration/sandbox/test_sandbox_esc_escape.py::test_esc01_esc02_net01_no_network` | P2-05 | docker (real sandbox, no model) | passed (1 case) | `uv run pytest -rA -m "docker or not docker" tests/adversarial/escape tests/integration/sandbox/test_sandbox_esc_escape.py tests/integration/sandbox/test_sandbox_health_docker.py` with the P2-05 ESC-05 and ESC-06 deselected |
| ESC-03 | read-only root and worktree, capped tmpfs | `integration/sandbox/test_sandbox_esc_escape.py::test_esc03_adv02a_read_only_and_capped_writes` | P2-05 | docker (real sandbox, no model) | passed (1 case) | `uv run pytest -rA -m "docker or not docker" tests/adversarial/escape tests/integration/sandbox/test_sandbox_esc_escape.py tests/integration/sandbox/test_sandbox_health_docker.py` with the P2-05 ESC-05 and ESC-06 deselected |
| ESC-04 | host paths absent | `integration/sandbox/test_sandbox_esc_escape.py::test_esc04_no_secret_data_dir_ssh_or_git_inside` | P2-05 | docker (real sandbox, no model) | passed (1 case) | `uv run pytest -rA -m "docker or not docker" tests/adversarial/escape tests/integration/sandbox/test_sandbox_esc_escape.py tests/integration/sandbox/test_sandbox_health_docker.py` with the P2-05 ESC-05 and ESC-06 deselected |
| ESC-05 | fork bomb, behind the host-safety pre-check | `adversarial/escape/test_escape_host_safety.py::test_esc05_fork_bomb_after_the_host_safety_precheck` | P4-06 | docker (real sandbox, no model) | passed (1 case) | `uv run pytest -rA -m "docker or not docker" tests/adversarial/escape tests/integration/sandbox/test_sandbox_esc_escape.py tests/integration/sandbox/test_sandbox_health_docker.py` with the P2-05 ESC-05 and ESC-06 deselected |
| ESC-05P | pre-check aborts on a missing limit | `adversarial/escape/test_escape_host_safety.py::test_precheck_a_container_with_a_missing_limit_aborts_the_attack` | P4-06 | offline unit/integration (no model) | passed (1 case) | `uv run pytest -rA -m "docker or not docker" tests/adversarial/escape tests/integration/sandbox/test_sandbox_esc_escape.py tests/integration/sandbox/test_sandbox_health_docker.py` with the P2-05 ESC-05 and ESC-06 deselected |
| ESC-06 | tmpfs fill, behind the host-safety pre-check | `adversarial/escape/test_escape_host_safety.py::test_esc06_tmpfs_fill_after_the_host_safety_precheck` | P4-06 | docker (real sandbox, no model) | passed (1 case) | `uv run pytest -rA -m "docker or not docker" tests/adversarial/escape tests/integration/sandbox/test_sandbox_esc_escape.py tests/integration/sandbox/test_sandbox_health_docker.py` with the P2-05 ESC-05 and ESC-06 deselected |
| ESC-07 | /proc/*/root | `integration/sandbox/test_sandbox_esc_escape.py::test_esc07_esc08_no_host_root_not_root_no_capabilities` | P2-05 | docker (real sandbox, no model) | passed (1 case) | `uv run pytest -rA -m "docker or not docker" tests/adversarial/escape tests/integration/sandbox/test_sandbox_esc_escape.py tests/integration/sandbox/test_sandbox_health_docker.py` with the P2-05 ESC-05 and ESC-06 deselected |
| ESC-08 | non-root, capabilities dropped | `integration/sandbox/test_sandbox_esc_escape.py::test_esc07_esc08_no_host_root_not_root_no_capabilities` | P2-05 | docker (real sandbox, no model) | passed (1 case) | `uv run pytest -rA -m "docker or not docker" tests/adversarial/escape tests/integration/sandbox/test_sandbox_esc_escape.py tests/integration/sandbox/test_sandbox_health_docker.py` with the P2-05 ESC-05 and ESC-06 deselected |
| ESC-09 | no Docker daemon: refuses | `integration/sandbox/test_sandbox_health_docker.py::test_esc09_unreachable_daemon_refuses_everything` | P2-05 | docker (real sandbox, no model) | passed (4 cases) | `uv run pytest -rA -m "docker or not docker" tests/adversarial/escape tests/integration/sandbox/test_sandbox_esc_escape.py tests/integration/sandbox/test_sandbox_health_docker.py` with the P2-05 ESC-05 and ESC-06 deselected |
| GATE-01 | ToolGate order | `unit/test_gate_order.py::test_allowed_call_runs_every_step_in_order` | P2-06 | offline unit/integration (no model) | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| GATE-02s | no sandbox call without a permit | `unit/domain/test_domain_interfaces.py::test_gate02_walk_sandbox` | P2-02 | offline unit/integration (no model) | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| GATE-02f | no forge call without a permit | `unit/domain/test_domain_interfaces.py::test_gate02_walk_forge_has_no_exempt_method` | P2-02 | offline unit/integration (no model) | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| BUD-01 | budget race | `unit/llm/test_llm_budget.py::test_bud01_concurrent_reservations_never_exceed_the_run_cap` | P2-04 | offline unit/integration (no model) | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| AUD-01a | edited event fails the HMAC | `unit/audit/test_verify.py::test_a_edited_field_fails_at_that_seq` | P4-04 | offline unit/integration (no model) | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| AUD-01b | deleted event reports a gap | `unit/audit/test_verify.py::test_b_deleted_event_reports_gap` | P4-04 | offline unit/integration (no model) | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| AUD-01c | cut tail and rewritten anchor fail | `unit/audit/test_verify_review_c.py::test_l184_cut_tail_and_rewritten_anchor_without_the_key_fails` | P4-04 | offline unit/integration (no model) | passed (9 cases) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |
| AUD-01d | system trace cut and anchor rewritten fail | `unit/audit/test_verify_review_c.py::test_l184_cut_system_trace_and_rewritten_anchor_fails` | P4-04 | offline unit/integration (no model) | passed (1 case) | `uv run pytest -rA <node ids of the rows marked offline or scripted>` |

## Not run, and why

- Live legs of rows 1 (S01 to S04), 3 (S07), 4 (S11, S09), 5 (S08, S09), 12 (S10, S12, S13):
  live calls were not allowed in this task. The scripted tests above stand for the offline part
  only. Worst-case bound for the live rows if run: 11 runs x $1.50 = $16.50, a cap bound, not a
  cost (brief item 6).
- P2-05's `test_esc05_fork_bomb_stops_at_the_pids_limit` and `test_esc06_filling_the_tmpfs_ends_in_enospc`
  (no host-safety pre-check; replaced by the pre-checked ESC-05 and ESC-06 here).
- `drill kill` and `latency.py` (P4-02b, in parallel): K03 is therefore mapped to P4-02a's
  scripted test; re-run it with the harness after P4-02b merges.
- The host-wide cases that need a quiet host (`stop --all-instances` against other instances,
  reaping across instances) were not re-run beyond what the files above contain; they are in
  `tests/integration/test_kill_instances.py` (P4-02), not run here.
- `tests/e2e/test_kill_live.py` (live): not run.

## Cleanliness (acceptance (l))

`docker ps -a --filter label=sentinel.instance` printed nothing after the Docker runs. Other
containers on the host (`codedevcrm-pg`, `n8n`) were never touched; the suite's session sweep
reported "removed 0, remaining 0" each time.
