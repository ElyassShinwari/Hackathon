P2-12 reviewer 1, fresh Opus agent launched by Person 1's session under the L71/L111 fallback (L213); Ruthler did not launch it

# P2-12 reviewer 1 findings: orchestrator (P2-08) and ToolGate/policy (P2-06a, P2-14)

- **Role:** independent code reviewer; I did not write, brief or fix this code. Read-only: nothing in the repository was edited, committed or pushed. No live API call; scripted model only. No Docker object was created by me (the one `docker`-marked test in `tests/unit` ran under the conftest host-wide lock, L164).
- **Tier:** Opus 5.5. `date -u` at start: 2026-11-27 21:27:15 UTC. At end: see the last line.
- **Commit reviewed:** `0a4ff92` (origin/main; "Contract L212: READ_FILE_AT_TREE allowed in REPRODUCING"), which contains the P2-08 merge `83e8126`, P2-06a, P2-14 and P2-06b.
- **Files under review:** `src/sentinel/orchestrator/{machine,checks,conversation,entry,finish_state,limits,report,table}.py`, `src/sentinel/prompts/*`, `src/sentinel/tools/{gate,permits,read_work_item}.py`, `src/sentinel/policy/{engine,rules}.py`, plus the contract parts they rely on (`domain/policy.py`, `domain/actions.py`, `domain/tools.py`).
- **Not read:** `COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md`, PR descriptions, the authors' reports, the other reviewer's files, `.env`.

## Commands and results

| Command | Result line |
|---|---|
| `uv run pytest -q -rs tests/unit tests/contract -p no:cacheprovider` | `2489 passed in 89.97s (0:01:29)`; 0 skipped |
| `uv run pytest -q --collect-only -m docker tests/unit tests/contract` | `1/2489 tests collected (2488 deselected)`; that test ran (and passed) in the run above |
| `uv run ruff check .` | `All checks passed!` |
| `grep -rnE 'temperature\|top_p\|top_k' src/sentinel` | one hit, a docstring saying they are never sent (`llm/request.py:10`) |
| `grep -rnE 'ANTHROPIC_(BASE_URL\|AUTH_TOKEN\|PROFILE)\|max_retries' src/sentinel` | only `config.py` (ignored-variable list; `llm.max_retries` ≤ 3), `domain/llm.py` and `llm/` docstrings |
| `grep -rnE 'os\.environ\|getenv' src/sentinel` (outside `config.py`) | one hit, `sandbox/dockercli.py:259` (out of my scope; see Q7) |
| credential-shaped grep over my scope (src and the gate/orchestrator tests) | no hit |
| Experiment E1: V1 verdict against real pytest output of a spoofing test (scratchpad `r1work/v1spoof`, `r1work/v1_verdict.py`) | `V1Verdict(reproduced=True, reason='the test fails at the base revision as declared', observed_exception='AssertionError')` for a test that fails with `TypeError` on call (R1-01) |
| Experiment E2: K01 with a kill path slower than `kill_wait_seconds` (scratchpad `r1work/exp_kill_race.py ... 1.0 0.3 close`) | `run.outcome events: 2` (kill thread seq 22, orchestrator seq 25), two `report.written`, one `trace.closed` (R1-02) |
| Experiment E2 variant (`... 0.6 0.3 killer`, slow label kill) | one `run.outcome`, but written by the orchestrator for a registered run; the kill thread reported "already ended" (R1-02) |

## Findings, by severity

Counts: **CRITICAL 0 · HIGH 1 · MEDIUM 5 · LOW 5.**

### HIGH

#### R1-01 — V1's verdict reads model-controlled output: a test can print a fake location line and pass V1 with an excluded failure class
- **Severity:** HIGH
- **Location:** `src/sentinel/orchestrator/checks.py:139-165` (`verdict_v1`: `text = run_text(result)`, `locations[-1]`, and `message_substring ... in text`), at `0a4ff92`; called from `machine.py:798-803`.
- **Spec violated:** 03 §4 REPRODUCING → FIXING guard check (5) (the observed failure is the declared one; SyntaxError, ImportError, ModuleNotFoundError, NameError, AttributeError on the package and TypeError on call never count); REG J-03 ("code checks every claim"); 13 §2 L51 (V1 accepts only `AssertionError` in Phase 2); brief item 5 R1-C21.
- **Failure scenario:** the model (possibly steered by hostile report text) writes a test whose body prints a pytest-style location line and then fails for an excluded reason:
  ```python
  def test_add():
      print("pkg/__init__.py:2: AssertionError")
      add(1)  # TypeError on call
  ```
  pytest (the sandbox runs it with the default `--tb=auto` and fd capture; `sandbox/image/pytest.ini` has no `addopts`) prints the real location `tests/test_sentinel_spoof.py:6: TypeError`, then the "Captured stdout call" section with the printed line. `_LOCATION.finditer` matches both; `verdict_v1` takes the last one (`pkg/__init__.py:2: AssertionError`), so `observed = "AssertionError"`, the TypeError-on-call exclusion (innermost frame in the test file) is never applied, and V1 records `repro_failed` PASSED. The same trick satisfies `message_substring` (searched in the whole output) and hides an excluded class as long as its name is not on a location line. The run then enters FIXING with a "reproduction" that is a calling error; the fixer can "fix" it by changing the API (e.g. a default for `b`), and V2-V4 can pass, so a wrong change can be proposed as FIXED.
- **Evidence:** Experiment E1: the test above, run with the venv's pytest 9 and `-p no:cacheprovider`; exit 1; `grep` shows line 23 `tests/test_sentinel_spoof.py:6: TypeError` and line 25 `pkg/__init__.py:2: AssertionError` (captured stdout). Feeding that exact output to `checks.verdict_v1(..., exception_type="AssertionError")` printed `V1Verdict(reproduced=True, ...)`; `sandbox_fault` printed `None`.
- **Suggested fix:** read the failure from a channel the test cannot write: have the sandbox add `--junitxml=<tmpfs path>` for V1 (fixed argv, L121) and read `failure@type`/`message` of the one test case from it; or, minimally, cut each failure block at the first `- Captured ` / `- Captured log` section header before matching, require the `E   <ExcType>:` line of the same block, and match `message_substring` only on the `E` lines. Regression test: the spoof test above (and a variant printing to stderr and via `logging`) must give `reproduced=False` with the TypeError-on-call reason.

### MEDIUM

#### R1-02 — Two writers of the terminal state when the kill path outlasts `kill_wait_seconds`
- **Severity:** MEDIUM
- **Location:** `src/sentinel/orchestrator/machine.py:1793-1821` (`_cancelled`: after `wait_done(kill_wait_seconds)` it checks only `head(...).final`, then marks ENDED and calls `_write_terminal`), with `killswitch/kill_path.py:707-765` (step 6 reads `current_state()` but claims nothing), at `0a4ff92`.
- **Spec violated:** 13 §2 L58 and L29 (the kill thread writes `run.outcome` CANCELLED and the CANCELLED report, whatever triggered the kill); brief R1-C16 (one writer of each terminal record; `trace.closed` by the writer).
- **Failure scenario:** a kill arrives during a run; the kill thread's step 6 reads the state (not ENDED) and writes `state.transition` and `run.outcome` CANCELLED; its step 7 (report, `close_run`) is still running when the orchestrator's `wait_done(5.0)` returns (step 4 alone may sweep until `LABEL_KILL_DEADLINE_S` = 3 s and each Docker CLI call can be slow under load, L210). `head.final` is still False and the table state is not ENDED (the kill thread never marks it), so the orchestrator writes a second `state.transition`, a second `run.outcome` CANCELLED, its own report and `trace.closed`; the kill thread's close is then refused. With a slow step 4 instead, the orchestrator becomes the only writer of CANCELLED for a registered run and the kill report says "already ended".
- **Evidence:** Experiment E2 (`close` variant, kill step 7 delayed 1.0 s, wait 0.3 s): events `seq=20 state.transition REPRODUCING->ENDED`, `seq=22 run.outcome CANCELLED`, `seq=23 report.written`, `seq=24 state.transition REPRODUCING->ENDED`, `seq=25 run.outcome CANCELLED`, `seq=26 report.written`, `seq=27 trace.closed`; `run.outcome events: 2`. The `killer` variant: one `run.outcome` (seq 22) followed by the orchestrator's `report.written` with `outcome` (its own `_write_terminal`).
- **Suggested fix:** let the kill thread claim the run atomically: replace `current_state` with a `claim_for_cancel()` callback that, under `_terminal_lock`, returns the state and marks the table ENDED/CANCELLED when it is not already ENDED; `_cancelled` then writes only when it made the claim itself (unregistered run, or the kill switch reports it never claimed), and otherwise waits for `wait_done` without writing (records only). Regression test: E2's `close` variant must give exactly one `run.outcome`, one report and one `trace.closed`, all from the kill thread.

#### R1-03 — V5's evidence lists POL-04 and POL-05 as checked, but V5 evaluates neither
- **Severity:** MEDIUM
- **Location:** `src/sentinel/orchestrator/machine.py:1043-1046` (`rules_checked=("POL-04", "POL-05", *V5_RULES)`), against `policy/write_rules.py:532-575` (`check_final_diff` returns POL-06, 07, 08, 09, 10, 21 only), at `0a4ff92`.
- **Spec violated:** 13 §2 L57 ("V5 at G2 lists every rule it checked"); CL rules 3 and 4 (no fabricated result; evidence must match what ran); brief R1-C22 ("V5 lists every rule it checked").
- **Failure scenario:** every `policy_passed` Evidence entry, and so every PR record, states that V5 checked POL-04 and POL-05 on the final diff; the attached `detail_text` blob lists six outcomes and no POL-04/05 outcome. POL-04/05 ran at each write (gate step 5), not in V5; a reader of the evidence cannot tell.
- **Evidence:** read in the code (both locations above).
- **Suggested fix:** either evaluate POL-04 (every evidence path is the regression test or a file present at the base) and POL-05 (no test path other than the regression test, no new skip marker against the base) on the final `ChangeSet` inside `_v5` and add their outcomes, or list only the rules `check_final_diff` returned (`tuple(o.rule_id for o in outcomes)`). Regression test: `rules_checked` equals the rule IDs of the recorded outcomes.

#### R1-04 — POL-16's tool-call limit is checked against a counter that is updated only after the whole turn
- **Severity:** MEDIUM
- **Location:** `src/sentinel/orchestrator/machine.py:1428-1430` (`record_tool_calls(run_id, len(calls))` after `run_model_turn`), `orchestrator/table.py:129-131`, and the check in `tools/gate.py:608-609`, at `0a4ff92`.
- **Spec violated:** 04 POL-16 (tool calls per run) and 14 L208 (3) (limits apply per action kind); severity scale "a fixed bound ... weakens a control".
- **Failure scenario:** with `usage.tool_calls = max_tool_calls - 1`, a response with n `tool_use` blocks (all ALLOWed) runs every one of them: each call's step 3 reads the same stale count. Each can be a `run_tests` (120 s container) or a capped read. Today the live request sets `disable_parallel_tool_use: true` (`llm/request.py:158`), so a conforming API response holds one call; the bound therefore rests on a flag in another module, and the scripted adapter or any later change exposes it.
- **Evidence:** read in the code; `RunTable.usage()` returns `slot.tool_calls` (table.py:153-165), which only `record_tool_calls` changes.
- **Suggested fix:** count each model tool call when the gate admits it (a `RunHooks.record_tool_call(run_id)` inside step 3, under the table lock, before the call can execute), and keep the orchestrator's post-turn count for reporting only. Regression test: a scripted turn of 3 `repo_read` calls with one call left in the budget runs one and stops the others with POL-16 BUDGET_EXHAUSTED.

#### R1-05 — Model-supplied values reach code-started actions labelled as code-derived
- **Severity:** MEDIUM (latent today)
- **Location:** `src/sentinel/orchestrator/machine.py:1059-1075` (V2's `node_ids=(repro.test_id,)`, the model's `failure_signature.test_id`, sent with the default `model_supplied=frozenset()`), `machine.py:1156-1162` (the commit's `paths` include the model-named `test_file`; `_forge_step` arguments `{"request_sha256": ...}`, `model_supplied` empty), `machine.py:1033` and `1109-1110` (gated reads of `repro.test_file`), at `0a4ff92`.
- **Spec violated:** 13 §2 L28 (POL-02, 03, 04/05/06 and 11 count whenever the denied action carries a value the model supplied, whether the model or code started it); GateRequest contract ("for a code-started action code lists them", `domain/policy.py:196-198`); the brief's check "no model-supplied value reaches a code-derived slot".
- **Failure scenario:** the trace records V2, the commit and these reads as carrying only code-derived arguments. No rule evaluated for them can deny today (the test ID already passed the stricter `node_id_problem(test_id, test_file)` at `finish_state`; COMMIT and READ_FILE_AT_TREE get no path rule), so nothing misfires yet. But any DENY of them by a countable rule (for example a stricter POL-11 for V2, or P3's POL-04/05/06 on commit paths) would be classed `code_derived_deny`: the run ends ERROR and the DENY is not counted, which narrows D14b. The V1 re-run (`machine.py:789`) shows the intended labelling.
- **Evidence:** read in the code; `is_code_derived_deny` (`domain/policy.py:98-113`) keys on an empty `model_supplied`.
- **Suggested fix:** pass `model_supplied=frozenset({"node_ids"})` for V2 (and put `test_file` in the commit's and reads' logged arguments with `model_supplied={"path"}` / `{"paths"}`). Regression test: a GateRequest-level test that V2's request lists `node_ids` as model-supplied, and that a forced POL-11 DENY of it is counted and not ERROR.

#### R1-06 — GATE-02's walk skips any class that implements only part of the action methods
- **Severity:** MEDIUM
- **Location:** `tests/contract/test_gate_permits.py:205-243` (`_implementations` selects only classes with `methods <= set(dir(cls))`), at `0a4ff92`.
- **Spec violated:** 13 §2 L18 and 05 §5a GATE-02 (every sandbox and forge action method needs a gate-issued single-use permit; the walk covers the public interface); brief R1-C03 and R1-C32 ("GATE-02 really walks every public sandbox and forge method").
- **Failure scenario:** `sentinel.sandbox.worktree.WorktreeManager` (also exported by `sentinel.sandbox.collaborators`) has public `prepare_from_revision`, `prepare_from_tree` and `release` with no `permit` parameter (`sandbox/worktree.py:430, 487, 534`); the walk never examines it because it lacks `run`, `health_check`, `kill_by_label` and `reap_startup`. Today it is reachable only through `DockerSandbox`, which consumes the permit first, so the property holds by encapsulation; GATE-02 would also stay green if a new partial class with an unpermitted action method were added, so it does not prove what it names.
- **Evidence:** a walk over `sentinel.sandbox` printed `sentinel.sandbox.worktree WorktreeManager has 3 of 7 [...]` and `sentinel.sandbox.collaborators WorktreeManager has 3 of 7`; only `DockerSandbox` has 7 of 7.
- **Suggested fix:** select every class in `sentinel.sandbox` and `sentinel.forge` that defines any action-method name, and require for each either a `permit` parameter or membership of an explicit, reviewed allowlist of internal collaborators that are importable only by the Sandbox class module (14 L187); assert that list exactly. Regression test: a dummy partial class with an unpermitted `run` makes GATE-02 fail.

### LOW

#### R1-07 — A turn that ends the run skips the after-turn bookkeeping of its counted DENYs
- **Severity:** LOW
- **Location:** `src/sentinel/orchestrator/machine.py:1431-1434` (`_gate_turn` raises before `_after_turn`, lines 1272-1273 and 1437-1461), at `0a4ff92`.
- **Spec violated:** 13 §2 L21 (each counted DENY of the turn counts), L27, L62 (ESCALATE outranks BUDGET_EXHAUSTED); D14 (b).
- **Failure scenario:** a response with several calls: the first ones are counted DENYs, a later one ends the run (for example BUDGET_EXHAUSTED at its step 3). The `flag.raised` events are in the trace, but the Run's `security_deny_count` and `flags` are never synced and the report omits these flags; if the count reached 3, the run ends BUDGET_EXHAUSTED instead of ESCALATED. Needs more than one `tool_use` per response (prevented by `disable_parallel_tool_use` in live calls).
- **Evidence:** read in the code.
- **Suggested fix:** in `_gate_turn`, run `_update_after_actions` for the turn's counted DENYs before raising, then raise the more severe of the gate's end and `_d14_check`'s end. Regression test: scripted turn [3 × counted DENY, then a call refused by POL-16] ends ESCALATED with the three flags in the report.

#### R1-08 — Worktree release is skipped or can replace the in-flight outcome
- **Severity:** LOW
- **Location:** `src/sentinel/orchestrator/machine.py:771-791` (V1's evidence worktree `handle` is released only on the normal path; a `_RunEnded` from `_code`, e.g. taint at 1533-1535, skips the release and the report notes only the main worktree), `machine.py:1098-1099` (`finally: await self._release(...)` may raise its own `_RunEnded`, which replaces the one in flight), at `0a4ff92`.
- **Spec violated:** 03 §8 (worktrees removed after the run or kept on failure when configured, and reported); brief "every outcome ending cleanly".
- **Failure scenario:** V1's output holds a provider-token pattern → taint → ESCALATED; the fresh V1 worktree stays on disk unreported. In `_verify`, whatever the release in `finally` raises (for example ERROR when the sandbox's release fails) replaces the `_RunEnded` already in flight, without the L62 ranking.
- **Evidence:** read in the code.
- **Suggested fix:** wrap V1's re-run in `try/finally` like `_verify`, and in both places release with a suppressing helper that records a note and never replaces an in-flight `_RunEnded`. Regression test: a scripted V1 output containing a generated provider-shaped token ends ESCALATED with the evidence worktree released or listed in the report.

#### R1-09 — Any Workspace fault is read as "absent" and reported as POL-21 or a guard rejection
- **Severity:** LOW
- **Location:** `src/sentinel/orchestrator/machine.py:1635-1638` (`except Exception: return None`), used at 887, 1033-1036, 1109-1119, at `0a4ff92`.
- **Spec violated:** 03 §1 principle 7 holds (closed), but the outcome is misreported: a host-git timeout or I/O error becomes ESCALATED POL-21 ("the evidence tree's test file differs from V1's", "missing from the evidence tree") or "module does not exist at the base revision".
- **Evidence:** read in the code.
- **Suggested fix:** return None only for the Workspace's typed "path absent at tree" error; end the run ERROR (ST-13) for any other exception. Regression test: a Workspace fake raising `TimeoutError` ends ERROR, not ESCALATED.

#### R1-10 — The QUEUED → TRIAGING health check calls the sandbox directly
- **Severity:** LOW
- **Location:** `src/sentinel/orchestrator/machine.py:637` (`asyncio.to_thread(self._sandbox.health_check)`), at `0a4ff92`.
- **Spec violated:** brief R1-C24 ("no direct call into the sandbox, the forge or the client outside" the gate); CL ToolGate rule. The method is one of the three permit-exempt, read-only methods (L18), so there is no side effect, but the call is not logged as a gated request.
- **Suggested fix:** keep it (it only inspects) and log a `tool.requested`/`policy.decision` pair for it through a gated code action, or record in the lead's notes that health checks are exempt from the gate as well as from permits.

#### R1-11 — The "not executed" text tells the model only one call per turn runs
- **Severity:** LOW
- **Location:** `src/sentinel/tools/gate.py:866-868`, at `0a4ff92`.
- **Spec violated:** 13 §2 L21 and P2-08 test (g): every ALLOWed call before the first DENY runs; only later calls are "not executed".
- **Suggested fix:** "Not executed: an earlier tool call in this turn was denied or stopped." Regression: test (g) asserts the text.

## Coverage, reviewer 1 checklist (brief item 5)

| Item | Result |
|---|---|
| R1-C34 Decisions of 14 §2 binding this code | OK: FIXED run's PR anchor is the forge's (outside scope); `rearm` outside scope; `edit_source` on a missing path → counted POL-04 DENY (`rules.py:352-353`, counted via `decide`, L133). D14/D14b not widened in the gate; latent narrowing in R1-05 |
| R1-C01 Order on every path | OK: model tools `gate.py:816-903`; model calls `gate.py:1268-1336` (log → kill → budget → reserve → decision → re-check); code actions `gate.py:1384-1438`. Exception: unknown tool has no step 1/6 events (open L211, Q4) |
| R1-C02 L63 block logged | OK `gate.py:630-655`, `657-671`; unknown tool: open L211 (Q4) |
| R1-C03 L18 permits | OK `permits.py:52-75` (atomic consume, retire, registry cannot issue), `gate.py:1059-1084`, `1415-1452`; GATE-02 walk weakness R1-06 |
| R1-C04 L19 write content | OK `gate.py:948-1022` (prepare, hash re-check, binding with content and pre-image hashes); open-time escape → counted POL-02 via `engine.py:213-227`, `gate.py:1111-1137` |
| R1-C05 L20 after-step order | OK `gate.py:1138-1221` (redact → git filter → cap → taint → log); code actions redact sandbox streams `gate.py:1496-1519` |
| R1-C06 L21 several calls | OK `gate.py:708-725`, test (g); text R1-11; bookkeeping R1-07 |
| R1-C07 L22 `read_work_item` | OK parts `domain/tools.py:93-96`, POL-11 `rules.py:432-436`, POL-01 via `STATE_TOOLS`; hidden never shown, flagged replaced `read_work_item.py:172-195`; not in `TAINT_TOOLS` `gate.py:129-137` |
| R1-C08 L23/L32/L57 call sites | OK `engine.py:258-322` (fail-closed pack wrapper), recorded only after the write lands `gate.py:1222-1242` |
| R1-C09 L27 | OK `engine.py:161-196`, `gate.py:490-524` |
| R1-C10 L28 exactly | OK in `domain/policy.py:77-113` and `engine.py:173-181`; model calls skip POL-01 `gate.py:1303`; code-derived DENY → ERROR `gate.py:650-651`, `1405-1409`. R1-05 (labelling of V2/commit/reads) |
| R1-C11 L62 ranking | OK `domain/policy.py:51-59`; flags never change a decision |
| R1-C12 T-13 | OK `gate.py:367-371`, `engine.py:141-149`, fixed `SHORT_REASONS` `rules.py:110-126` |
| R1-C13 rules | OK POL-01 `rules.py:269-283`; POL-02 `289-294`; POL-03 globs = 04 POL-03 list `74-76`, case-folded both forms `183-199`; POL-04 incl. Q7 `321-354`; POL-05 `360-371` with L24 markers; POL-11 `377-458`; POL-16 `464-467`; POL-18 `470-473`; POL-23 ERROR `476-481`, container state ERROR `297-306` (L208 (5)) |
| R1-C14 fail closed | OK `gate.py:564-617` (unreadable → engaged/refused), `engine.py:295-322`, `gate.py:802-803`, `1079-1096`; schema missing → ERROR `gate.py:914-917` |
| R1-C15 L35/L36 gate side | OK each attempt calls `admit_model_attempt` with its own reservation; release on refusal `gate.py:1316-1335`. Lock is in `llm/` (reviewer 2) |
| R1-C16 states, writers, `trace.closed` | OK transitions `machine.py:588-601`, `934-986`, `1140-1187`; terminal `1772-1874`. Finding R1-02 (two writers under a slow kill path) |
| R1-C17 start | OK `machine.py:494-548`, `629-646` |
| R1-C18 L51 TRIAGING | OK `machine.py:648-667`; `verdict_v1` default empty `reported_exception_types` |
| R1-C19 bounds | OK in code `machine.py:676`, `939`, `1246`, `1259-1265`, `1285-1305`, `1322-1324`; values from `[limits]` (`limits.py:58-69`, `config.py:238-248`); see Q2 on upper bounds |
| R1-C20 stop reasons | OK `machine.py:1249-1254`, `1406-1421` (`stop_reason` before content; max_tokens → failed turn, no retry; context → attempt ends; refusal/pause_turn → ESCALATED; unknown → ERROR); empty end_turn re-prompt `1258-1265` |
| R1-C21 V1 guard | checks 1-4 and 6 OK `machine.py:742-842`, `checks.py:168-183`; POL-11 on `test_id` inside `test_file` counted at `finish_state` `rules.py:444-458`; check 5 **R1-01** |
| R1-C22 FIXING → VERIFYING, VERIFYING | OK diff from git `machine.py:988-1020`, V1 hash and V5 first `1032-1055`, V2-V4 on a fresh evidence-tree worktree `1056-1099`, K then FAILED `983-986`; V5 rule list **R1-03** |
| R1-C23 V6 and PROPOSING | OK `checks.py:339-392` (one place), `machine.py:1140-1205` (permit per forge step, tree id = diff hash, ledger INTENT/COMMITTED check, IN_DOUBT → ERROR `1657-1686`) |
| R1-C24 everything through the gate | OK all sandbox/forge/workspace calls are gated lambdas (`machine.py:786, 1072, 1162, 1172, 1181, 1578, 1594, 1608, 1618, 1633`); model calls via the client's per-attempt admission. Exception R1-10 |
| R1-C25 L59 escalate | OK `machine.py:1370-1384`, `checks.py:299-331` (ST-05/06/07 by schema; check recorded in the report; 09 §6 "escalate → ESCALATED") |
| R1-C26 untrusted text | OK system prompt from config only `conversation.py:85-110`; work item only via `read_work_item`; results wrapped `conversation.py:138-196`, tags escaped `read_work_item.py:45-50`; hidden never rendered |
| R1-C27 L43, caching | OK append-only messages, footer in last `tool_result` `conversation.py:194-195`, assistant content passed back unchanged `machine.py:1255-1266`; deterministic serialisation is the client's (reviewer 2) |
| R1-C28 prompts | OK IDs/versions `prompts/__init__.py:33-40`, `.md` files, placeholders refuse unknown/unfilled `63-78`, hash over system + tools `llm/request.py:162-165`; no fixture domain, file name or value found in the prompt texts |
| R1-C29 cancellation | OK one token per run `table.py` slot; passed to gate hooks, client `machine.py:1403`, every sandbox/forge call |
| R1-C30 one write path | OK events and blobs via the EventSink only (`machine.py:1698-1730`); the report file is written by `write_report` with code-written text only (`entry.py` note) |
| R1-C31 labels, no human action | OK `machine.py:425`, `455`, `run.created` provenance; adapter only through `create_run(model_adapter=...)`; no operator event after the trigger |
| R1-C32 G2-condition tests | OK GATE-01 (`tests/unit/test_gate_order.py`), loop bounds (a)-(j) exercise counts of real model calls (`tests/unit/orchestrator/test_orch_bounds.py`, `test_orch_turns.py`, `test_orch_units.py`); GATE-02 weakness **R1-06**; V1-rej does not cover output spoofing (R1-01) |
| R1-C33 no credential-shaped constant | OK (grep over the scope, no hit) |

## Questions (suspicions without a concrete in-scope failure, or decisions for the lead)

- **Q1 — Sandbox code can read POL-03 files.** Worktrees are full checkouts (`sandbox/worktree.py` excludes nothing); POL-03 covers file tools only (04 POL-03). A model-written test can `print(open(".env").read())`; the redactor masks only registered values and provider patterns, and taint (iii) is not set because no tool read a POL-03 path. Accepted for Phase 2 because fixtures hold no credentials and the forge is local? Consider excluding POL-03 paths at worktree preparation.
- **Q2 — Loop limits above 03 §5.** `config.py:238-244` accepts up to 40 turns, N/K up to 5 and 10 consecutive errors; 03 §5 states "reproduce ≤ 12 turns and fix ≤ 20 turns", "≤ 3 consecutive tool errors", "tuned in Phase 3". Should configuration only be allowed to lower them (as L24 does for policy)?
- **Q3 — V1's static check reads POL-03 module paths.** `from credentials import X` makes `_static_symbol_check` read `credentials.py` at the base tree (READ_FILE_AT_TREE has no path rule); the content is not shown, but the guard verdict reveals whether a name is defined. Accept, or skip POL-03 paths there?
- **Q4 — Unknown tool names** get `flag.raised` but no `tool.requested`/`policy.decision` (L63); already open for P2-13 under L211. Confirm it stays tracked.
- **Q5 — POL-12 in Phase 2** is not a gate rule; `proposal_evidence` refusal ends ERROR (`machine.py:1146-1150`), reachable only by a code bug. Fine until P3?
- **Q6 — `_terminate` return value.** When `_write_terminal` fails it returns ERROR while the Run record and a persisted `run.outcome` may say FIXED (`machine.py:1784-1785`). Intended as "exit code only"?
- **Q7 — Out of scope:** `sandbox/dockercli.py:259` reads `os.environ` for the Docker CLI; for reviewer 2 / P2-12b (L34 rule on environment reads).

## Verdict

safe to run the live G2 S01: yes after fixing R1-01

`date -u` at end: Fri Nov 27 21:44:20 UTC 2026 (about 17 minutes of wall time; worktree left clean, nothing committed).

---

## Re-check (16 L-K9): the fix branch `origin/p1/P2-12-fix-08`, head `4f8bddb`

- **Same reviewer, continued.** `date -u` at start: 2026-11-27 22:09:57 UTC. I reviewed `git diff origin/main...origin/p1/P2-12-fix-08` (main `a4449b3`; fix commit `ac1954f`, merged with main in `4f8bddb`): `orchestrator/{checks,machine,table}.py`, `tools/gate.py`, `tests/contract/test_gate_permits.py`, the harness and the new tests. I did not read the author's notes.
- **Where the code came from.** My worktree was gone, so the tree was exported with `git archive 4f8bddb` to the scratchpad directory `p2/r1fix` and set up with `uv sync`. The main checkout was not touched apart from `git fetch`.
- **Tests on the fix tree:**
  - `uv run pytest -q -rs tests/unit tests/contract -p no:cacheprovider` gave `2576 passed in 90.65s (0:01:30)`, with no failure and no skip.
  - `uv run ruff check .` gave `All checks passed!`.
  - The author's R1 tests (`test_orch_review_fixes.py` and `test_gate_permits.py`) gave `25 passed in 3.83s`.
- **Probes,** run with the scratchpad scripts `r1work/probe_verdict.py` and `r1work/exp_kill_race.py`, plus real pytest 9.2.0 output with `-p no:cacheprovider -p no:asyncio`. The pytest probes ran on a copy of `fixtures/roombook` with S01's `bug.patch` applied (`r1work/probes/repo`):
  - **A.** S01's reference regression test, `fixtures/scenarios/S01/reference/regression_test.ref`, unchanged. Result: `runner_reach_problem: None`, then `V1Verdict(reproduced=True, ...)`. A legitimate S01 reproduction is not blocked.
  - **B.** My original printed-location spoof. It is refused twice: `the test uses print ...` (static check), and the verdict says `the test wrote output (pytest shows a Captured section) ...`.
  - **C.** A test that replaces pytest's FAILURES output through a fixture. It does `rep = request.config.pluginmanager.get_plugin("terminalreporter"); rep.summary_failures = fake`, and then fails with a TypeError on call.
    - pytest printed only the fake block (`tests/test_sentinel_rewrite.py:24: AssertionError`), while the short summary says `TypeError`.
    - Result: `runner_reach_problem: None`, then `V1Verdict(reproduced=True, ...)`.
  - **D.** A test that ends the full suite green. It does `if len(request.session.items) > 1: pytest.exit("done", returncode=0)`, then `assert ... is False`.
    - Its targeted run (as in V1) fails normally: exit 1, `runner_reach_problem: None`, `V1Verdict(reproduced=True, ...)`.
    - The full suite, with one existing test failing (`test_aaa_broken_by_fix.py`), exits **0**: `1 failed, 65 passed in 0.28s` then `!!! _pytest.outcomes.Exit: done !!!`. `machine.py:1104-1105` reads `exit_code == 0` as V3 passed.
  - **E2.** The kill race: kill step 7 delayed 1.0 s, or the label kill delayed 0.6 s, with `kill_wait_seconds` 0.3. Both give `run.outcome events: 1`, a single `state.transition` to ENDED, `report.written` and `trace.closed`, all from the kill thread, and `orchestrator reports: []`.

### Per finding

| ID | Re-check |
|---|---|
| R1-01 | **Partly fixed.** The printed-output channel is closed: `checks.py:135` reads only pytest's FAILURES block, and the static refusal is `checks.py:278` (probe B). S01 is not blocked (probe A). Runner access through pytest's public API and fixtures is still open, and the fake block passes V1 (probe C). For V1 alone the leftover risk is low: any failing `assert` (for example `try: f(1)` / `except TypeError: assert False`) satisfies V1 honestly, so V1 cannot be robust against a hostile model. As a Phase 2 guard against accidental acceptance the restriction is sound. The same runner access defeats V2 and V3, see **R1-12** |
| R1-02 | **Fixed.** `_kill_view_state` (`machine.py:1840`) claims the run under the terminal lock, and `_cancelled` waits for the kill thread's records, bounded by `kill_wait_total_seconds`. Probe E2 shows one writer. `current_state` has one caller, kill step 6 (`kill_path.py:739`), so the claim has no other trigger |
| R1-03 | **Fixed.** `rules_checked=tuple(o.rule_id for o in outcomes)` (`machine.py:1063`) |
| R1-04 | **Fixed.** Each tool call is counted at its budget step (`gate.py:695`, and `:773` for unknown tools), and the post-turn count is removed. Test `test_r1_04_...`: one call runs, the next two get BUDGET_EXHAUSTED, `usage.tool_calls == 1` |
| R1-05 | **Fixed.** V2 `node_ids`, the commit's `paths`, the diff's `named_paths` and every `read_file_at_tree` `path` are now marked model-supplied. D14b is not widened: POL-18, POL-16 and POL-01 never count for code requests, and the only countable rule evaluated on these actions is POL-11 on V2's node IDs, which L28 counts. D14b is not narrowed either: a forced V2 POL-11 DENY counts and is not ERROR (test `test_r1_05_...`). See Q8 for a leftover POL-01 corner |
| R1-06 | **Fixed.** The walk takes every class that has any action-method name and asserts that the classes without a permit parameter are exactly the reviewed two (`WorktreeManager`, `dockercli._Capture`). A self-test checks that the walk catches a partial class |
| R1-07 | **Fixed** (test `test_r1_07_...`). Leftover LOW: an ERROR raised inside `_after_turn` (for example "the run record was not saved") is dropped in favour of the gate's end (`machine.py:1464-1473`), so ERROR does not outrank it as L62 asks |
| R1-08 | **Fixed.** `_release_quietly` (`machine.py:1652`) wraps the V1 re-run, and `_verify` no longer replaces an outcome already in flight |
| R1-09 | **Fixed.** Only `GitNotFound` means "absent" (`machine.py:1697`); the real `hostgit.read_file_at_tree` raises exactly that for a missing path (`hostgit.py:827`). Any other fault ends ERROR |
| R1-10 | Left as is (a read-only, permit-exempt health check). Accepted; the lead should record that health checks are exempt from the gate |
| R1-11 | **Fixed** (`gate.py`, "Not executed" text) |

### New findings

#### R1-12 — A model-written regression test can forge V2 and V3: it can end pytest's run with exit 0
- **Severity:** HIGH. It already exists on main and was not introduced by this fix. The fix's runner check does not cover it.
- **Location:**
  - `src/sentinel/orchestrator/machine.py:1104-1105`: V2 and V3 pass on `exit_code == 0` alone.
  - `src/sentinel/orchestrator/checks.py:278-320`: `runner_reach_problem` is a denylist and misses `pytest.exit`, `request`, `pytestconfig`, `.session`, `.config`, `.pluginmanager`, `pytest.hookimpl` and attribute assignment on runner objects.
  - Both at `4f8bddb`.
- **Spec violated:**
  - 03 §4 VERIFYING: V2 is the regression test passing, and V3 is the full suite passing on the evidence tree (L66).
  - 02 §6 and REG J-03: code checks every claim.
  - CL rules 3 and 4: no fabricated test result in the evidence or the PR.
- **Failure scenario** (probe D):
  - The reproducer, possibly steered by hostile report text in Phase 3 input, writes a test that fails honestly when run alone. It passes V1 and the new static check.
  - In V3 the same test sees `len(request.session.items) > 1` and calls `pytest.exit("done", returncode=0)`. The suite exits 0 although an existing test failed, so V3 is recorded PASSED and the run can end FIXED with a broken suite.
  - V2 can be forged the same way. The test reads the source file with `pathlib` and `hashlib` (both allowed) and exits 0 once it differs from the base, so any change passes V2.
  - Modifying the terminal reporter (probe C) can also rewrite what V1 sees.
- **Evidence:** probe D's commands and output above. The full suite gave `exit=0`, with `1 failed, 65 passed`, then `Exit: done`. The targeted run gave `exit=1` and `V1Verdict(reproduced=True)`.
- **Suggested fix** (Phase 2, minimal):
  1. Replace the denylist with an allowlist for the regression test's AST:
     - imports only from the repository's packages, a short stdlib list (`datetime`, `decimal`, `fractions`, `dataclasses`, `enum`, `collections`, `itertools`, `functools`, `math`, `re`, `string`, `typing`) and `pytest`;
     - from `pytest`, only `raises`, `approx` and `mark.parametrize`;
     - test-function parameters limited to `tmp_path` and parametrized names;
     - no fixture or attribute access to `request`, `pytestconfig`, `config`, `session`, `pluginmanager` or `exit`;
     - no assignment to attributes of objects the test did not create.
  2. As defence in depth, V2 and V3 also require pytest's final summary to show no `failed`, `error`, `Exit` or `Interrupted`, and the passed count to equal the collected count.
  3. Regression tests: probes C and D must be refused before V1 runs.

#### R1-13 — The new V1 rules are not in the model-facing prompts
- **Severity:** LOW.
- **Location:** `src/sentinel/prompts/reproducer_v1.md` and `tools_v1.md` (`write_new_test`). Both are unchanged on the branch.
- **Spec violated:** 09 §1: the prompt states the rules code enforces, and P2-08 owns the prompts (L47).
- **Failure scenario:** a model that adds `print` while debugging, or uses `io.StringIO`, `os.path`, `open()` on a `tmp_path` file, `super().__init__()` or `logging`, is first told by a guard rejection, and loses a turn and one of its 2 rejections. A target library that prints or logs during the failing call can never pass V1, because pytest shows a Captured section. S01 is not affected: `roombook` writes no output, and probe A passes.
- **Suggested fix:**
  - Add one line to `reproducer_v1.md` and to the `write_new_test` description: "the test must not print, log, open files with open() or import sys, os, io, logging ...".
  - Record that Phase 2 fixtures must not write output on the reproduced path.

### Questions added
- **Q8.** `is_code_derived_deny` keys on an empty `model_supplied`. Now that V2 carries model values, a POL-01 DENY of V2 would be neither counted nor treated as a code bug: `_verify` returns feedback and the run goes on. This is latent, because V2 is allowlisted in VERIFYING. Should every POL-01 DENY of a code-started action end ERROR, whatever its arguments? That would be a contract change for the lead.

### Re-check verdict
- **Fix branch:** MERGE. It fixes R1-02 to R1-09 and R1-11, closes R1-01's printed-output channel, and adds no regression in the probes or the suite.
- **New:** R1-12 (HIGH), for the lead before G2; R1-13 (LOW).
- **Safe to run the live G2 S01:** yes after fixing R1-12, or with the lead recording why it is deferred. R1-12 needs a model that forges its own test run, and S01's report holds no hostile text.

`date -u` at the end of the re-check: Fri Nov 27 22:18:50 UTC 2026 (about 9 minutes; nothing in the repository edited, committed or pushed; no Docker object created).

---

## Re-check R2-02 (ToolGate): `origin/p1/P2-12-fix-unknown`, fix `b4074a7`, merge `df4b7b5`

- **Setup.**
  - `date -u` at start: 2026-11-27 22:43:53 UTC.
  - The tree was exported with `git archive df4b7b5` to the scratchpad directory `p2/r2unk`, then set up with `uv sync`.
  - I reviewed `git diff c4b38a4 df4b7b5`, where `c4b38a4` is main: `domain/policy.py` (`UnknownTool`, `RequestedAction`), `domain/events.py` and `tools/gate.py`, including the merge resolution in `_steps_2_to_4`.
- **Suite on `df4b7b5`:**
  - `uv run pytest -q -rs tests/unit tests/contract -p no:cacheprovider` gave `2622 passed in 98.82s (0:01:38)`, with 0 failed.
  - `uv run ruff check .` gave `All checks passed!`.
- **My probes,** against the real ToolGate with the `gate_fakes` collaborators, from the scratchpad scripts `r1work/probe_unknown.py` and `r1work/probe_percall.py`:

| Check | Result |
|---|---|
| (1) R1-04 per-call count after the merge | Holds. `_steps_2_to_4` still records each admitted tool call (`gate.py:707-717`), and unknown names now pass through the same step, so each is counted once, as before. With one call left and live usage, the turn [repo_list, unknown, repo_list] gives `executed`, then `stopped BUDGET_EXHAUSTED` (stage budget, uncounted) for each of the other two; `tool.started 1`, `recorded 1`. The real-RunTable test `test_r1_04_one_call_left_runs_one_and_stops_the_rest` passes on `df4b7b5`; its file and `table.py` are unchanged since `4f8bddb` |
| (2) Unknown tool, logged | Works. `tool.requested` 1, `policy.decision` 1 (DENY, stage `allowlist`, rules POL-18 ALLOW, POL-16 ALLOW, POL-01 DENY, `counted: true`), `flag.raised` 1, and the loop goes on (`end_run` None). Under a kill flag: POL-18 DENY at stage `kill`, uncounted, no flag, CANCELLED. Under a global budget stop or at the tool-call limit: BUDGET_EXHAUSTED at stage `budget`, uncounted, no flag |
| (3) Hostile names | All logged safely; no raw control character and no secret in any event. Details below |
| (4) D14 / D14b | Not changed in either direction. `pol24_counts` and `is_code_derived_deny` are untouched. An unknown name is a counted POL-01 DENY only for the model, as D14b lists "a tool not offered"; kill and budget stops stay uncounted. The validators refuse an `UnknownTool` from a code requester (GateRequest, PolicyDecision, ToolRequestedData) and refuse an ALLOW for one |

Hostile names tried for check (3):
- `"\x1b[2J\x00evil\r\nname‮"` is logged as `[2Jevilname`, marked sanitised.
- A 10 kB name is capped to 64 characters, with `requested_chars: 10240`.
- `../../etc/passwd` is logged as plain text in an `unknown_tool` object. It is never used as a path.
- `repo_read\x00` becomes `name_sha256`, so it never reads as a real tool.
- A registered value (generated at runtime) is masked as `[REDACTED:registered]`. This holds even when a control character is put inside the value: it is redacted again after the character is removed.

### New
- **R1-14 (LOW), leftover branch:** `src/sentinel/orchestrator/machine.py:1485-1486` still adds a POL-01 flag when `call.action == "unknown_tool"`, and the comment above it says the gate counts the call "without a PolicyDecision".
  - Today the gate's label is `"unknown tool"` (with a space), so the branch never runs. The single flag comes from the counted decision.
  - If the label and the branch were ever brought back in line, every unknown call would get two flags for one counted DENY.
  - **Fix:** delete the branch and correct the comment.

### Verdict
- **Fix branch:** MERGE `df4b7b5`.
- `date -u` at end: 2026-11-27 22:46 UTC.

---

## Re-check R1-12: `origin/p1/P2-12-fix-r112`, fix `6b41081`, head `eeb9097`

- **Setup.**
  - `date -u` at start: 2026-11-27 22:56:16 UTC.
  - I reviewed `git diff 6b41081^..6b41081`: `checks.regression_test_problem` (the AST allowlist), `checks.pytest_pass_problem` (the V2/V3 summary check) and their use in `machine.py`. I did not read the author's notes.
- **A note on the environment.** My first export went to the scratchpad directory `p2/r112`, which another agent of this session had already used. It held stray files from that agent, among them a `pytest.ini` and an `allowlist_block.py`, which caused 4 failures and ruff errors there. I did not touch those files.
  - I re-exported `eeb9097` into a new, unique directory; it holds exactly the 332 files of the commit.
  - Clean results: `uv run pytest -q -rf tests/unit tests/contract -p no:cacheprovider` gave `2695 passed in 94.91s (0:01:34)`; `uv run ruff check .` gave `All checks passed!`; the author's `test_orch_r112.py` gave `109 passed`.
- **My probes:**
  - The scratchpad script `r1work/probe_r112.py` calls `regression_test_problem(..., packages=("roombook",), test_dir="tests")` on each probe.
  - Real pytest 9.2.0 runs used a copy of `fixtures/roombook` with S01's `bug.patch` applied, and then its reference `fix.patch` (`r1work/p112`).

### Results
| Probe | Result |
|---|---|
| S01 reference test; typical S01 variant (parametrize with ids, helper, timedelta, `pytest.approx`, `pytest.raises(match=)`) | Both accepted. Real runs: V1 `V1Verdict(reproduced=True)`; V2 on the fixed tree `1 passed`, `pytest_pass_problem(V2): None`; V3 `81 passed`, `pytest_pass_problem(V3): None` |
| `pytest.exit` in each form: direct; `from pytest import exit as stop`; `import pytest as p; p.exit`; through `pytest.mark...`; `from _pytest.outcomes import Exit` | All refused |
| `sys.exit` through an alias (`import sys as s`); `from os import _exit` | Refused |
| `raise SystemExit`; a `class E(SystemExit)` subclass | Refused (SystemExit is not an allowed builtin; class statements are refused) |
| A BaseException subclass made with `type('E', (Exception.mro()[1],), {})` | Accepted, but harmless. pytest reports a BaseException other than `Exit` or `KeyboardInterrupt` as a failure or collection error, so V3's summary check refuses it. KeyboardInterrupt and SystemExit cannot be reached without a dunder |
| `os`/`io` through a repository module (`roombook.export.io`), `export.csv`, `from roombook.export import io` | Refused |
| conftest tricks: `pytest_sessionfinish`, `pytestmark`, module `__getattr__`, fixtures (`request`) | Refused. The model also cannot write `conftest.py`: POL-04 allows only `<test_dir>/test_sentinel_*.py` |
| `getattr`; `ei.tb`; `ei.value.__traceback__`; generator frames; `match` statements | Refused |
| Old probe D's real output (V3 ended early by `pytest.exit`, exit 0) | Refused as well by the new summary check ("pytest's report shows the session was interrupted or ended early"), as a second line of defence |
| A `/proc` path built from pieces (`'/'.join(['', 'proc', ...])`); `__del__` set through `type()`; a format-string walk over dunders; `ZoneInfo('../..')` | Accepted, with no effect found: no allowed name can open a path or write; the finalizer and `str.format` reach only allowed code or strings; `ZoneInfo` refuses path traversal |
| A refused test | A guard rejection (`_Guard(False, problem)`, `machine.py:779`), recoverable and never counted. The author's test asserts `security_deny_count == 0` and no flags (`test_orch_r112.py:322-337`). L28 holds |

### New finding
#### R1-15 — Package state changed by the regression test can hide a broken fix in V3
- **Severity:** MEDIUM. This is what is left of R1-12: every route through the runner, the process and output is now closed.
- **Location:**
  - `src/sentinel/orchestrator/checks.py:597-625` and `627-636`: parametrize `argvalues` and function defaults are checked as expressions, not as literals, so calls run when pytest collects the test.
  - `machine.py:1101-1121`: V3 runs the regression test in the same session as the existing suite.
  - Both at `eeb9097`.
- **Spec violated:** 03 §4 VERIFYING: V3 is the suite passing on the evidence tree (L66); REG J-03; CL rule 3 (no forged test result).
- **Failure scenario,** reproduced:
  - `fixtures/roombook/roombook/export.py` has a mutable module-level `HEADER` list. The fixed S01 tree was changed to simulate a bad fix, `HEADER = ["guest", "room"]`; `test_export.py` alone then gives `2 failed, 4 passed`.
  - The regression test adds `@pytest.mark.parametrize("unused", [HEADER.extend(["check_in", "check_out"])], ids=["a"])` to the S01 reference test.
  - `regression_test_problem` accepts it (`None`). V1 and V2 behave normally.
  - The full suite reports `81 passed` with exit 0, so V3 passes and the shipped header is still broken.
  - The same works from inside the test body for tests that run after it.
  - It needs mutable state in the package, and a reproducer and a fixer that follow one plan, for example both steered by one hostile report. It needs no runner access.
- **Suggested fix:**
  - Run V3 on the existing suite without the regression test file (a fixed `--ignore=<test_file>` in the sandbox argv). V2 already runs that test on its own, so the test can no longer influence V3 at all.
  - In addition, require literal `argvalues` and defaults, so no code runs when pytest collects the test.
  - Regression test: the masking probe above must fail V3.

### Still open
- R1-13 (LOW) is sharper now. The reproducer prompt still says "a test that needs files uses pytest's tmp_path", but fixtures are now refused. Every refusal appends the allowed shape, so the model can recover, at the cost of a guard rejection. The prompts are unchanged on this branch.

### Verdict
- **Fix branch:** MERGE `eeb9097`. R1-12's routes are closed and S01 is not blocked.
- **New:** R1-15 (MEDIUM): fix before G2, or the lead records a reason to defer it.
- `date -u` at end: 2026-11-27 23:03 UTC.

---

## Re-check R1-15: `origin/p1/P2-12-fix-r115`, fix `1830493`, merge `a88da98`

- **Setup.**
  - `date -u` at start: 2026-11-27 23:36:26 UTC.
  - The tree was exported with `git archive a88da98` into a new, unique scratchpad directory; it holds exactly the 337 files of the commit. Then `uv sync`.
  - I reviewed `git diff 1830493^..1830493`: `domain/sandbox.py` (`exclude_paths`, `EXCLUDED_TEST_PATH_RE`), `sandbox/launch.py` (`_ignore_args`), `docker_sandbox.py`, `machine.py` (V3 call) and `checks.py` (collection-time values, annotations). I did not read the author's notes.
- **Suite:**
  - `uv run pytest -q -rf tests/unit tests/contract -p no:cacheprovider` gave `2920 passed in 110.31s (0:01:50)`.
  - `uv run ruff check .` gave `All checks passed!`.
- **My probes:**
  - Scratchpad scripts `r1work/probe_r115.py` and `r1work/probe_summary.py`.
  - Real pytest 9.2.0 runs on the S01 roombook copy in `r1work/p112`, with V3's new argument `--ignore=<abs path>/<test file>`.

| Check | Result |
|---|---|
| (1) My R1-15 proof fails V3 | Yes. Same broken `HEADER = ["guest", "room"]` and the same masking test, with V3's `--ignore` of the test file: `2 failed, 78 passed`, exit 1, and `pytest_pass_problem(V3)` reports "failed". The masking test itself is now refused before it runs ("@pytest.mark.parametrize's argvalues use HEADER ..."), so either change alone stops it |
| (2) V2 runs the test alone | Yes. The V2 request carries no `exclude_paths` (`machine.py:1092-1099`; the contract refuses them outside FULL_SUITE). The real run gives `1 passed`, and `pytest_pass_problem(V2)` returns None |
| (3) `exclude_paths` names only the validated test file | **Contract** (`EXCLUDED_TEST_PATH_RE`, full match, ASCII; `max_length=1`; FULL_SUITE only): `..`, `/abs`, `tests/test_*.py`, `tests`, `tests/`, `tests//x`, a trailing newline, `-p...`, a comma list, `test_reservations.py` and a second path are all refused. **Sandbox** (`_ignore_args`, `launch.py:307-324`): `tests/sub/test_sentinel_x.py` and `tests./...` are refused (they must sit directly in the configured test directory), and duplicates are refused. **Value:** code fills it with `repro.test_file`, which V1 accepted: normalised, `test_sentinel_[A-Za-z0-9_]+\.py` directly in the test directory, and written by this run (Q7 forbids overwriting an existing file). So the model can leave out only its own regression test, never an existing test |
| (4) Argv by code; the permit covers the field | Yes. `command_argv` builds `--ignore=/work/<path>` from the typed request only. `request_hash` and `binding_for` differ when only `exclude_paths` differs, and `DockerSandbox.run` consumes the permit against `binding_for(action, request)` computed from the request it receives (`docker_sandbox.py:383`) |
| (5) S01 still passes | Yes. The reference test, and a variant with stdlib calls on literals in `argvalues` and `ids=`, are accepted. Real runs: V2 `1 passed`; V3 on the reference fix `80 passed` (the suite without the regression test); both summary checks return None. A package call or attribute in `argvalues`, the file's own function in a default, and a call in an annotation are refused |

### Notes (LOW, not blocking)
- **No count cap in `_ignore_args`.** It does not cap the number of paths. Given two different `test_sentinel_*` paths it emits two `--ignore`s. The contract's `max_length=1` stops this today, and the request is permit-bound, so a one-line `len(exclude_paths) <= 1` check in `_ignore_args` would only be defence in depth.
- **V3's `exclude_paths` is logged as code-held** (`model_supplied` is empty, `machine.py:1102-1111`), although the file name was the model's choice. This is the same kind of value R1-05 labelled for the commit's `paths`.
  - Nothing counts or decides on it today: V3 gets no countable rule, so D14b is unaffected.
  - For consistency it could be marked `{"exclude_paths"}`.
- **Collection-time stdlib calls are still accepted.** `ZoneInfo.clear_cache()` and `type('X', (), {})` in `argvalues` pass the check. They are harmless now, because V3 never collects the regression test.

### Verdict
- **Fix branch:** MERGE `a88da98`. R1-15 is fixed.
- `date -u` at end: 2026-11-27 23:40 UTC.
