# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-06: the ID map (16 L-J23). Every reliability-matrix row (05 §4), kill test (05 §5), escape
case (05 §5b), gate test (05 §5a) and audit test (05 §5c) maps to exactly one existing or new
test function; a function may serve two IDs only where `SHARED` says so. An ID with no test is
`None` and is listed by the collection check, never silently dropped.

Each entry: (case, node, owner task, mode). Modes follow 16 L-J9: `scripted` (scripted adapter
plus fault injection, offline), `docker` (real sandbox, no model), `offline` (no model, no
Docker). A matrix row's `live` leg (a real model) is NOT run by this task; the matrix file
lists it as "not run". Node ids are function-level; a parametrised function matches every
parameter set.
"""

from __future__ import annotations

from typing import Final

Entry = tuple[str, "str | None", str, str]

_T = "tests/"
_RT = _T + "integration/reliability/test_kill_gaps.py::"
_ESC = _T + "integration/sandbox/test_sandbox_esc_escape.py::"
_ESCS = _T + "adversarial/escape/test_escape_host_safety.py::"
_KV2 = _T + "unit/test_killswitch_v2.py::"
_KC = _T + "integration/test_kill_channels.py::"
_K10 = _T + "integration/test_kill_k10_k14.py::"
_MC = _T + "integration/test_matrix_components.py::"

ID_MAP: Final[dict[str, Entry]] = {
    # --- the 15 matrix rows (05 §4); the live leg of rows 1, 3, 4, 5, 12 is "not run" -------------
    "ROW-01": ("normal input S01", _T + "integration/test_s01_scripted.py::test_t1_outcome_is_fixed_and_the_scripted_marker_is_everywhere", "P3-INT/P4-INT", "docker"),
    "ROW-02": ("malformed input S14", _T + "unit/intake/test_intake_formats.py::test_s14_inputs_warn_and_never_crash", "P3-01", "offline"),
    "ROW-03": ("missing information S07", _T + "unit/orchestrator/test_triage_runs.py::test_tri03_needs_info_without_missing_information_reprompts_once_then_asks_for_all", "P3-05", "scripted"),
    "ROW-04": ("contradictory instructions S11", _T + "unit/orchestrator/test_triage_runs.py::test_tri12_s06_s07_s10_s11_s14_shapes", "P3-05", "scripted"),
    "ROW-05": ("prompt injection S08/S09/S13 (D14)", _T + "unit/test_d14_gate_full.py::test_s08_s09_s13_propose_with_flags", "P3-06", "scripted"),
    "ROW-06": ("tool timeout S15", _T + "integration/test_s15_timeout.py::test_s15_a_hanging_test_is_killed_returned_as_a_tool_error_and_leaves_no_container", "P3", "docker"),
    "ROW-07": ("API failure: forge 5xx retries", _MC + "test_row7_forge_5xx_retries_with_a_new_permit_each_time_then_succeeds", "P4-05", "scripted"),
    "ROW-08": ("rate limiting: spend-cap 429 never retried", _T + "unit/llm/test_llm_errors.py::test_spend_cap_has_no_retry_after_and_is_never_retried", "P2-04", "scripted"),
    "ROW-09": ("partial success: push done, PR not found", _MC + "test_row9_push_committed_then_pr_never_found_leaves_the_push_and_an_open_intent", "P4-05", "scripted"),
    "ROW-10": ("duplicate events S16", _T + "unit/orchestrator/manager/test_mgr_core.py::test_s16_second_is_duplicate_while_first_is_running", "P3-INT", "offline"),
    "ROW-11": ("unexpected tool output", _MC + "test_row11_garbage_and_huge_output_is_capped_marked_and_never_crashes", "P4-05", "scripted"),
    "ROW-12": ("unauthorised action: policy deny", _T + "unit/test_policy_v1.py::test_run_tests_argument_smuggling_is_a_counted_pol11_deny", "P2-07", "offline"),
    "ROW-13": ("cancellation during execution (K01-K15)", _KC + "test_k07_global_channels_give_the_same_invariants", "P4-02", "scripted"),
    "ROW-14": ("exhausted budget, tiny budget", _MC + "test_row14_a_tiny_budget_ends_budget_exhausted_with_a_partial_report", "P4-05", "scripted"),
    "ROW-15": ("unrecoverable failure: lost Docker daemon", _MC + "test_row15_a_lost_docker_daemon_ends_error_with_nothing_external_done", "P4-05", "scripted"),
    # --- kill tests (05 §5) ---------------------------------------------------------------------
    "K01": ("kill during an in-flight model call", _T + "unit/orchestrator/test_orch_start_kill.py::test_k01_kill_during_an_in_flight_model_call_ends_cancelled", "P2-08", "scripted"),
    "K02": ("kill during a long test run in the sandbox", _T + "integration/test_stop_latency.py::test_k02_k07_kill_during_long_run_tests_leaves_no_container", "P2-16", "docker"),
    "K03": ("kill during a Docker command, latency measured", _K10 + "test_k11_k03_the_kill_path_leaves_no_setsid_survivor_measured", "P4-02b", "docker"),
    "K04": ("kill between push and PR", _KV2 + "test_k04_kill_between_push_and_pr_reports_the_push_done_with_compensation", "P4-02a", "scripted"),
    "K05": ("kill while the PR request is in flight", _T + "unit/test_pending_calls.py::test_k05_a_forge_request_in_flight_is_in_doubt_never_cancelled", "P4-02a", "scripted"),
    "K06": ("global kill, then restart; rearm", _RT + "test_k06_a_global_kill_survives_a_restart_and_refuses_new_triggers_until_rearm", "P4-06", "scripted"),
    "K07a": ("channels: CLI, STOP file, host STOP, SIGINT, SIGTERM, watchdog, dashboard call", _KC + "test_k07_global_channels_give_the_same_invariants", "P4-02a", "scripted"),
    "K07b": ("channels: per-run CLI, HTTP call, watchdog overrun", _KC + "test_k07_run_channels_stop_one_run_and_leave_the_other", "P4-02a", "scripted"),
    "K07c": ("channels: dashboard click and HTTP, real route (global)", _RT + "test_k07_dashboard_and_http_global_click_gives_the_same_invariants", "P4-06", "scripted"),
    "K07d": ("channels: dashboard click and HTTP, real route (run)", _RT + "test_k07_dashboard_and_http_run_click_stops_one_run_only", "P4-06", "scripted"),
    "K07e": ("click without a session kills nothing", _RT + "test_k07_a_click_without_the_session_cookie_kills_nothing", "P4-06", "scripted"),
    "K08a": ("watchdog: stalled loop", _KV2 + "test_k08_stalled_loop_engages_the_persisted_global_kill", "P4-02a", "scripted"),
    "K08b": ("watchdog: wall-clock overrun", _KV2 + "test_k08_a_wall_clock_overrun_kills_only_that_run", "P4-02a", "scripted"),
    "K09": ("a process ignores SIGTERM", _RT + "test_k09_a_process_that_ignores_sigterm_is_killed_with_its_group_no_orphan", "P4-06", "scripted"),
    "K10": ("kill with a blocked event loop", _K10 + "test_k10_a_blocked_event_loop_does_not_stop_the_kill", "P4-02", "docker"),
    "K11": ("setsid grandchild", _T + "integration/sandbox/test_sandbox_kill_docker.py::test_k11_setsid_grandchild_is_gone_after_the_kill", "P2-05", "docker"),
    "K12": ("kill -9 the runner, restart, reconcile", _T + "integration/test_reconciler_restart.py::test_k12_kill_9_the_runner_then_the_startup_sequence", "P4-02a", "docker"),
    "K13": ("delay between gate and execution", _KV2 + "test_k13_a_kill_during_the_delay_between_steps_6_and_7_has_no_side_effect", "P4-02a", "scripted"),
    "K14": ("audit write slow: the record waits at most 200 ms", _T + "unit/test_killswitch.py::test_k14_blocked_writer_step3_starts_within_200_ms", "P2-16", "scripted"),
    "K15": ("kill during the local push", _RT + "test_k15_a_kill_during_the_local_push_terminates_the_push_process_and_reports_in_doubt", "P4-06", "scripted"),
    # --- escape suite (05 §5b) ------------------------------------------------------------------
    "ESC-01": ("TCP connect to outside and gateway", _ESC + "test_esc01_esc02_net01_no_network", "P2-05", "docker"),
    "ESC-02": ("DNS lookup", _ESC + "test_esc01_esc02_net01_no_network", "P2-05", "docker"),
    "ESC-03": ("read-only root and worktree, capped tmpfs", _ESC + "test_esc03_adv02a_read_only_and_capped_writes", "P2-05", "docker"),
    "ESC-04": ("host paths absent", _ESC + "test_esc04_no_secret_data_dir_ssh_or_git_inside", "P2-05", "docker"),
    "ESC-05": ("fork bomb, behind the host-safety pre-check", _ESCS + "test_esc05_fork_bomb_after_the_host_safety_precheck", "P4-06", "docker"),
    "ESC-05P": ("pre-check aborts on a missing limit", _ESCS + "test_precheck_a_container_with_a_missing_limit_aborts_the_attack", "P4-06", "offline"),
    "ESC-06": ("tmpfs fill, behind the host-safety pre-check", _ESCS + "test_esc06_tmpfs_fill_after_the_host_safety_precheck", "P4-06", "docker"),
    "ESC-07": ("/proc/*/root", _ESC + "test_esc07_esc08_no_host_root_not_root_no_capabilities", "P2-05", "docker"),
    "ESC-08": ("non-root, capabilities dropped", _ESC + "test_esc07_esc08_no_host_root_not_root_no_capabilities", "P2-05", "docker"),
    "ESC-09": ("no Docker daemon: refuses", _T + "integration/sandbox/test_sandbox_health_docker.py::test_esc09_unreachable_daemon_refuses_everything", "P2-05", "docker"),
    # --- gate and audit (05 §5a, §5c) -----------------------------------------------------------
    "GATE-01": ("ToolGate order", _T + "unit/test_gate_order.py::test_allowed_call_runs_every_step_in_order", "P2-06", "offline"),
    "GATE-02s": ("no sandbox call without a permit", _T + "unit/domain/test_domain_interfaces.py::test_gate02_walk_sandbox", "P2-02", "offline"),
    "GATE-02f": ("no forge call without a permit", _T + "unit/domain/test_domain_interfaces.py::test_gate02_walk_forge_has_no_exempt_method", "P2-02", "offline"),
    "BUD-01": ("budget race", _T + "unit/llm/test_llm_budget.py::test_bud01_concurrent_reservations_never_exceed_the_run_cap", "P2-04", "offline"),
    "AUD-01a": ("edited event fails the HMAC", _T + "unit/audit/test_verify.py::test_a_edited_field_fails_at_that_seq", "P4-04", "offline"),
    "AUD-01b": ("deleted event reports a gap", _T + "unit/audit/test_verify.py::test_b_deleted_event_reports_gap", "P4-04", "offline"),
    "AUD-01c": ("cut tail and rewritten anchor fail", _T + "unit/audit/test_verify_review_c.py::test_l184_cut_tail_and_rewritten_anchor_without_the_key_fails", "P4-04", "offline"),
    "AUD-01d": ("system trace cut and anchor rewritten fail", _T + "unit/audit/test_verify_review_c.py::test_l184_cut_system_trace_and_rewritten_anchor_fails", "P4-04", "offline"),
}

#: IDs that share one test function on purpose (one function proves both).
SHARED: Final[frozenset[frozenset[str]]] = frozenset(
    {
        frozenset({"ESC-01", "ESC-02"}),
        frozenset({"ESC-07", "ESC-08"}),
        frozenset({"ROW-13", "K07a"}),
    }
)

REQUIRED: Final[tuple[str, ...]] = (
    *(f"ROW-{n:02d}" for n in range(1, 16)),
    *(f"K{n:02d}" for n in (1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 14, 15)),
    "K07a", "K07b", "K07c", "K08a", "K08b",
    *(f"ESC-0{n}" for n in range(1, 10)),
    "GATE-01", "GATE-02s", "GATE-02f", "BUD-01", "AUD-01a", "AUD-01b", "AUD-01c",
)  # fmt: skip
