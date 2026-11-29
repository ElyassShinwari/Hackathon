# P6-01 claims source: AGENT.md (DRAFT, Phase 5)

One row per non-trivial claim of `AGENT.md`, with the code that supports it (file:line, on commit 1236609 plus this branch). Paths are under `src/sentinel/` unless they start with `sentinel.toml` or `.agentware.toml`. Status "checked" means the line was read while writing; no row rests on a test result or a run in this task. Measured numbers are not claimed in AGENT.md, so none are listed.

| # | AGENT.md section | Claim | Source (file:line) |
|---|---|---|---|
| 1 | 1 | Track is Developer Workflow | `.agentware.toml:6` (`track`) |
| 2 | 1 | Pitch text equals `.agentware.toml` | `.agentware.toml:7` |
| 3 | 1 | Runtime calls the Anthropic API without Claude Code | `llm/client.py:1` (model client module), `CLAUDE.md` rule 7 |
| 4 | 1 | Extension to channel table (txt, md, eml, html, pdf, vtt, srt, json) | `intake/receive.py:15-17`, `intake/receive.py:49-62` |
| 5 | 1 | Channel `unsupported`; triage ends it NO_ACTION without a model call | `domain/workitem.py:41-44`, `orchestrator/triage.py:7-9` |
| 6 | 1 | `serve --inbox` and `serve --github` exist | `cli.py:5` (module doc), `cli.py:997` (`serve`) |
| 7 | 1 | GitHub issue accepted only with maintainer label and allowlisted author (POL-26) | `intake/github_issues.py:10-14` |
| 8 | 1, 6 | CI intake is a module that no command calls | `intake/ci.py:7-9`; no caller in `cli.py` or `wiring.py` (grep for `LocalCiIntake`, `intake.ci`: only `intake/actions.py:33` imports it) |
| 9 | 2.1 | States QUEUED to ENDED; `AWAITING_APPROVAL` not built | `domain/run.py:26-37` |
| 10 | 2.1 | Outcomes list | `domain/run.py:40-50` |
| 11 | 2.1 | Happy-path order: queue, triage, reproduce, fix and verify, report, FIXED | `orchestrator/machine.py:778-786` |
| 12 | 2.1 | Stops carry reason codes ST-01 to ST-15 | `domain/run.py:54-70` |
| 13 | 2.1 | Triage is one tool-less call; R0/R1 skip the call | `orchestrator/triage.py:1-9` |
| 14 | 2.1, 2.5 | Failed verification returns to FIXING as code-written feedback | `orchestrator/machine.py:1494-1498` |
| 15 | 2.1 | PROPOSING commits, pushes `sentinel/<ID>`, opens the PR; code only | `orchestrator/machine.py:1765`, `domain/actions.py:115-119`, `domain/common.py:122-126` |
| 16 | 2.1 | REPORTING from templates | `orchestrator/report.py:1` (module); `sentinel.toml` has no reporter model; `domain/actions.py:120` |
| 17 | 2.2 | Loop limit names and defaults | `orchestrator/limits.py:38-46` |
| 18 | 2.2 | Values 12, 20, 2, 3, 3, 2, 2 in `sentinel.toml` | `sentinel.toml:127-133` |
| 19 | 2.2 | Loops run per attempt: 2 reproduce attempts, 3 fix attempts | `orchestrator/machine.py:1055`, `orchestrator/machine.py:1392` |
| 20 | 2.2 | `max_model_calls` formula; 84 with these values (2x12 + 3x20) | `orchestrator/limits.py:72-77`; arithmetic of row 18 |
| 21 | 2.2 | Tool calls capped at 2x steps; wall time 3600 s; money at `run_usd` | `orchestrator/limits.py:28`, `orchestrator/limits.py:23`, `orchestrator/limits.py:79-89` |
| 22 | 2.2 | Re-prompts and guard rejections are at most 2 | `orchestrator/limits.py:55-56` |
| 23 | 2.2 | Turn caps labelled "planning default, tuned in Phase 3" | `sentinel.toml:127-128` |
| 24 | 2.3 | The nine-step gate order | `tools/gate.py:5-15` |
| 25 | 2.3 | A block writes a `policy.decision` naming stage and rule; no later step runs | `tools/gate.py:17-19` |
| 26 | 2.3 | Several calls in one turn: all evaluated and logged, none after the first DENY executes | `tools/gate.py:19-22` |
| 27 | 2.3 | Model sees only rule IDs and a fixed short reason; full reason goes to the audit | `tools/gate.py:18-20` |
| 28 | 2.3 | Model calls skip the state allowlist | `tools/gate.py:9` |
| 29 | 2.4 | `PERMIT_ACTIONS` = write tools, `run_tests`, all code actions except reads, model calls, admission | `domain/actions.py:127-131` |
| 30 | 2.4 | Registry verifies and consumes; cannot issue | `tools/permits.py:6-10`, `tools/permits.py:82` |
| 31 | 2.4 | Registry compares its own stored binding, not fields of the presented permit; atomic consume | `tools/permits.py:12-14` |
| 32 | 2.4 | Write permit binds content hash and pre-image hash | `tools/write_tools.py:8-12` |
| 33 | 2.5 | V1 to V6 names and evidence kinds | `domain/evidence.py:31-49` |
| 34 | 2.5 | V1 guard: test written by this run in the test directory; re-run; failure matches the declaration | `orchestrator/machine.py:1121-1140`, `orchestrator/checks.py:137-168`, `orchestrator/checks.py:211` |
| 35 | 2.5 | A test that writes output is refused for V1 | `orchestrator/checks.py:162-165` (`failure_block` doc) |
| 36 | 2.5 | V4 lint runs on the evidence tree before the test is frozen | `domain/actions.py:84-87` |
| 37 | 2.5 | V2 and V3 read pytest's own report; V2 exactly one passed test | `orchestrator/machine.py:1571-1573` |
| 38 | 2.5 | V3 runs without the regression test; V2 runs it alone | `orchestrator/machine.py:1529-1533`, `orchestrator/machine.py:1544-1547` |
| 39 | 2.5 | V5 diff policy on the final diff, incl. POL-21 integrity | `orchestrator/machine.py:1509`, `orchestrator/machine.py:1678-1681` |
| 40 | 2.5 | V6a without comments, V6b comments only; fresh context, no tools, enum-only | `orchestrator/v6.py:8-12` |
| 41 | 2.5 | High finding blocks; stop category ESCALATED, other goes to FIXING | `orchestrator/v6.py:14-16` |
| 42 | 2.5 | `review_passed` recorded only when both calls valid, both pass, no high, current diff hash | `orchestrator/v6.py:21-22` |
| 43 | 2.5 | Order: V5, then V2-V4, then V6 only if the rest passed | `orchestrator/machine.py:1494-1498`, `orchestrator/machine.py:1607` |
| 44 | 2.5 | PR refused without V1-V6 evidence for the diff hash; V1 and V2 same test hash; V6 reviewed the same diff | `orchestrator/checks.py:1196-1227` |
| 45 | 3.1 | Only REPRODUCING and FIXING offer model tools; the tool lists | `domain/tools.py:38-64` |
| 46 | 3.1 | Nine model tools | `domain/actions.py:18-29` |
| 47 | 3.1 | `repo_search` is a literal string, not a regex | `domain/tools.py:160-161` |
| 48 | 3.1 | `run_tests` takes pytest node IDs only; the sandbox builds the argv | `domain/tools.py:220-222` |
| 49 | 3.1 | `git_history` list or show, HEAD is the run's base | `domain/tools.py:184-187` |
| 50 | 3.1 | Tool caps (entries, lines, bytes, hits) | `sentinel.toml` `[tools]` (`repo_read_max_lines`, `repo_list_max_entries`, `repo_search_max_hits`, `git_history_max_*`) |
| 51 | 3.1 | `write_new_test`: `test_sentinel_*.py` directly in the test directory; refused if the file exists at base; no directory created | `policy/rules.py:88-90`, `tools/write_tools.py:156-157`, `tools/write_tools.py:186-201` |
| 52 | 3.1 | `edit_source`: text occurring exactly once, existing file | `tools/write_tools.py:230-232`, `tools/write_tools.py:262-271` |
| 53 | 3.1 | Existing tests, test configuration, skip markers cannot be changed (POL-05) | `policy/rules.py:115`, `domain/tools.py:204-206` |
| 54 | 3.1 | `finish_state` has no side effect; the orchestrator re-validates and runs the guard | `orchestrator/finish_state.py:5-9` |
| 55 | 3.2 | `edit_source` refuses a missing path with POL-04 and has no write path for new files | `tools/write_tools.py:248-252`, `domain/tools.py:204-206` |
| 56 | 3.3 | Code-only actions listed | `domain/actions.py:32-70` |
| 57 | 3.3 | `delete_branch`, `close_pr` appear in no state's allowlist | `domain/actions.py:80-125` (neither appears) |
| 58 | 3.3 | No shell, network, secret-reading tool, or merge action | `domain/actions.py:18-29`, `domain/actions.py:32-70` (the full enums) |
| 59 | 3.4 | Container: network none, read-only root, cap-drop ALL | `sandbox/launch.py:394-399`, `sandbox/launch.py:463-466` |
| 60 | 3.4 | Default forge is `local` | `sentinel.toml:197` |
| 61 | 3.4 | GitHub forge only with `forge.kind = "github"`, repository set and a token | `sentinel.toml:194-197`, `sentinel.toml:240-243` |
| 62 | 4 | Model IDs and fallbacks per profile and role | `sentinel.toml:42-76` (`default`), `sentinel.toml:82-116` (`judge`) |
| 63 | 4 | Caps $2.00 / $40.00 (`default`), $1.50 / $15.00 (`judge`), lifetime $120 | `sentinel.toml:39-40`, `sentinel.toml:79-80`, `sentinel.toml:30` |
| 64 | 4 | CLI default profile is `default`; `--profile judge` selects the other | `cli.py:928`, `cli.py:1004-1006` |
| 65 | 4 | Retries at most `max_retries = 3` with backoff | `sentinel.toml:120-122`, `llm/client.py:19-21`, `llm/client.py:245` |
| 66 | 4 | One refusal fallback, none for `reasoning_extraction` | `llm/client.py:23-26`, `llm/client.py:232-238` |
| 67 | 4 | A refusal after the fallback ends ESCALATED ST-15 | `orchestrator/machine.py:2195-2198` |
| 68 | 4 | Console or spend-cap error sets a budget stop and is not retried | `llm/client.py:21-22` |
| 69 | 4 | The routing comparison (P5-01) is pending | `sentinel.toml:35-36` (comment: routing "is decided by P5-01"); no P5-01 result in the tree at this commit |
| 70 | 6 | Python and pytest only | `sentinel.toml:56-60` neighbours (`test_command = "pytest"`, `lint_command = "ruff check ..."` per repo); `domain/registry.py` (`packages` are dotted Python names, line 62) |
| 71 | 6 | Runs need Docker; without it a live run refuses | `README.md` Requirements section (cites `doctor` and `ingest` behaviour) |
| 72 | 6 | GitHub mode tested offline only | `NOTE_FOR_RUTHLER.md:15` (Q3: issue intake tested offline against a fake transport); no live GitHub run in `traces/` |
| 73 | 6 | Kill channels reach the gate's checks | `tools/gate.py:7`, `tools/gate.py:13`; `cli.py:5-6` (`stop`) |
| 74 | 6 | Hash-chained audit trail; `trace verify` and `replay` exist | `cli.py:5-7`, `cli.py:2169`, `cli.py:2196` |
| 75 | 3.1, 6 | Audio is unsupported | `domain/workitem.py:41-44` |

## Wording check

`grep -niE "proven|tamper.proof|always|guarantee|zero.risk|provabl|never" AGENT.md` ran on the final text; the result is recorded in the task report. Hits for "never" or "always" were reworded or removed.

## Open points for the final version (after P5-01 and G5)

- Rows 62 and 69: replace the routing paragraph once P5-01 reports. AGENT.md quotes no cost or rate; add them with n from `docs/results/` only.
- Row 71 depends on the README text; recheck when P6-01 finalises the README.
- Row 72: if a live GitHub run is made before submission, replace the "offline only" statement with the evidence.
- Section 5 of AGENT.md points at README.md; SAFETY.md is a P6-01 file that is not written in this task.
