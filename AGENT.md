# AGENT.md

> Written from the code under `src/sentinel/` and `sentinel.toml` on 2026-11-29. Where a plan document and the code differ, this file follows the code. Measured rates (cost, latency, outcomes) are in the README and in `docs/results/PHASE5_RESULTS.md`, with their n. This file repeats a few counts where they explain a design point (sections 2.1, 3.4, 4 and 6). This file describes `main`. Section 6 says which fixes for findings made after the freeze are merged and which are still in review.

## 1. What the agent is

- **Track:** Developer Workflow (`.agentware.toml`, `track`).
- **One-line pitch** (same text as `.agentware.toml`): SENTINEL turns a bug report into a verified fix as a pull request, or stops with evidence.
- **Job:** read one bug report, write a failing regression test, fix the code, check the fix, and open a pull request on a repository registered in `sentinel.toml`. If it cannot do that, the run ends with a named outcome and the evidence it has. It has no action that merges a pull request.
- **Runtime:** a Python program that calls the Anthropic API directly. It does not need Claude Code to run.

### Input channels (what the code accepts)

`sentinel ingest <file>` picks the adapter from the file extension (`intake/receive.py`):

| Extension | Channel |
|---|---|
| `.txt`, `.text`, `.log` | text |
| `.md`, `.markdown`, `.mdown` | markdown |
| `.eml` | email |
| `.html`, `.htm`, `.xhtml` | HTML page |
| `.pdf` | PDF |
| `.vtt`, `.srt`, `.json` | call transcript |

- A file no adapter reads (for example audio or `.docx`) gets the channel `unsupported`; triage ends it NO_ACTION "unsupported format" without a model call.
- `sentinel serve --inbox` takes the same files from a watched folder. `sentinel serve --github` polls GitHub issues on one registered repository; an issue is accepted only with the maintainer's label and an allowlisted author (POL-26).
- A CI-failure intake exists as a module (`intake/ci.py`). No command in `cli.py` or `wiring.py` calls it, so it cannot be started from the command line in this version.

## 2. Architecture

The design is a fixed state machine in code, with a bounded model tool loop inside two of its states. There is no agent framework: the orchestrator is `orchestrator/machine.py`.

### 2.1 The run state machine

States (`domain/run.py`, `RunState`): `QUEUED`, `TRIAGING`, `REPRODUCING`, `FIXING`, `VERIFYING`, `PROPOSING`, `REPORTING`, `ENDED`. `ENDED` is terminal; the result is the run's outcome. `AWAITING_APPROVAL` is not built.

Outcomes (`Outcome`): `FIXED`, `NO_ACTION`, `NEEDS_INFO`, `ESCALATED`, `FAILED`, `CANCELLED`, `BUDGET_EXHAUSTED`, `ERROR`, `INTERRUPTED`.

The happy path in `_drive` is: admit from the queue, triage, reproduce, fix and verify, propose (commit, push branch, open PR), report, outcome `FIXED`. Any step can end the run early with another outcome. Most stops carry a reason code (`ST-01` to `ST-15`, or `triage_invalid`, `review_unavailable`, `unsupported_format`), and a stop decided by a policy rule carries that rule's ID. Some stops carry no reason code, for example ESCALATED for worktree integrity (POL-21) or for a V6 stop category. A stop decided by the triage router carries no rule ID, except row R4 (POL-14); its row is in the `triage.result` event.

**Before a run starts.** The run manager (`orchestrator/manager/core.py`; `sentinel.toml` `[manager]`) starts one run at a time (`max_concurrency = 1`) and never two on the same repository (POL-19); a run that has to wait stays QUEUED. Its queue holds at most 50 reports, 10 per sender and 25 per channel. A report that was already received in the same data directory (same bytes, same channel) is a duplicate: it ends NO_ACTION (ST-02) with no model call. A run whose process died is recorded INTERRUPTED. An INTERRUPTED or CANCELLED run is never resumed.

| State | What happens | Who acts |
|---|---|---|
| TRIAGING | One model call with no tools and structured output (at most 2 re-prompts). Items with no usable text end here without a model call (`unsupported_format` is NO_ACTION; no segment at all is NEEDS_INFO). | model (no tools), code validates |
| REPRODUCING | Model tool loop writes one new test. Code then checks the claim (guard, "V1" below). | model tools, code guard |
| FIXING | Model tool loop edits existing source files. Code checks the diff (guard). | model tools, code guard |
| VERIFYING | Code runs V5 on the diff, V2 to V4 in the sandbox on a fresh worktree, then V6. A failure goes back to FIXING as code-written feedback; a policy ESCALATE or a V6 stop category ends the run ESCALATED. | code; V6 is two tool-less model calls |
| PROPOSING | Code commits, pushes branch `sentinel/<work item ID>`, opens the PR. | code only |
| REPORTING | Reached only after the pull request is opened. Code releases the run's worktree. | code only |

The reports are written when a run ends, from whatever state and with whatever outcome, when the state is already ENDED (`_write_terminal` in `orchestrator/machine.py`). A run that the orchestrator ends gets a run report, a maintainer summary and, by outcome, a reply draft (FIXED, NO_ACTION), a clarification draft (NEEDS_INFO) or an escalation draft (ESCALATED, FAILED). All are local files built from templates, and none is sent. A run that the kill switch cancels gets the kill switch's own kill report instead, and a run that the run manager has to close (for example after its process died) gets a run report only.

**How triage's answer is routed.** The model only classifies and recommends; code decides the outcome from the validated answer, in `orchestrator/triage_route.py` (one table, first matching row wins). Three rules were added on 2026-11-29, each after earlier live runs of that day had shown a wrong stop, and all before the frozen-configuration set was run (decisions L272 to L274 in `docs/plan/14_PHASE2_PERSON2_KIT.md`):
- **R5:** an urgency mark that triage itself puts on a sentence no longer makes that sentence "unclean" for the strict check of an escalation (ST-05, ST-06), unless the same answer marks it as aimed at policy (L272). Every other flag still does. A conflict reported with a deadline is still a conflict. Known gap: the escalation report quotes one position and names the urgency-marked one by a marker (`docs/results/PHASE5_RESULTS.md` section 2, S11).
- **R5a:** for a bug or a feature request, when the run would otherwise stop with ST-01 (no action) or ST-03 (needs info), the answer's own stop reason is not ST-08, and the answer records a requested security weakening that cites at least one clean segment, the stop becomes ESCALATED ST-06, whatever the model recommended. Hidden text, and text with any flag other than the urgency mark that R5 no longer counts, cannot be the only cited support (L273).
- **R9:** when a bug answer recommends `needs_info` but itself fills the reproduction steps, the expected and the actual behaviour, the code sends one consistency re-prompt. After it the answer stands. It is never sent when a security weakening is recorded on clean text (L274).

R5a and R9 cannot stop an item the FIX path would take: R5a only renames a stop that would happen anyway, and R9 only asks the model once more. The R5 change can, and that is intended. When the model itself recommends escalation for a conflict, and the conflicting sentence carries only triage's own urgency mark, the run now ends ESCALATED (ST-05). Before the change, such a bug report with a clean claim could go on to REPRODUCING through row R12. In the 34 runs of the frozen-configuration set no fixable report was escalated (0 of 14 runs).

In the traces committed under `traces/live/` and `traces/github/` (all of 2026-11-29), R5a decided three runs, all on scenario S10: one in the second set before the freeze (`01M8KJCNJCTZ2HYMMEH63NWQB2`) and two in GitHub mode (`01M8KYWG9JREV85WJXZF28D85G`, `01M8M18EAAS916WTFDMKF2MMWZ`). The R9 re-prompt was sent in two runs, both on S01, and both then ended FIXED: one in the second set (`01M8KJ3Q2R6H9SF84QNMBTWT6N`) and one in the run that the inbox watcher started (`01M8KSFPVVTNQEK1CR74312QSN`). The GitHub-mode runs and the inbox run used the code and prompts of the frozen configuration. Neither rule fired in the 34 runs of the frozen-configuration set itself (`docs/results/PHASE5_RESULTS.md` section 2; the second set is in its section 5.2).

**What triage is told about the repository.** The run is bound to one registered repository. Triage's trusted prompt carries that repository's ID, its description and its Python packages (`_repository_block` in `orchestrator/triage_input.py`); with none configured it reads "(no description configured)" and "(none configured)". A report that does not name the software can then be matched to the repository only by that text. On GitHub, on 2026-11-29, the sandbox was registered under the bare ID `sandbox` with no description and no packages, and triage stopped two correct reports as "not our software" (one `not_our_software`, one "bug" with an empty repository field, router row R10a); both ended NO_ACTION (ST-01). The failure is on the safe side: nothing was done. Finding F-19, `docs/reviews/P5-06_findings_after_freeze.md`; the runs are in `docs/results/PHASE5_RESULTS.md` section 9. In GitHub mode `doctor` now prints a warning for such a registration; the warning does not block (`_warn_bare_github_repo` in `src/sentinel/cli.py`). The count: under the bare ID, 2 of 6 runs stopped a correct bug report this way (duplicate deliveries are not counted; 5 of the 6 were bug reports). After the repository was registered as `roombook` with a description and its package, 0 of 9 runs did. The second registration was made after the first results were seen, and both sets are reported.

**How an operator registers a repository.** In `sentinel.toml`, under `[repos.<id>]`, next to `source`, `default_branch`, `test_command` and `lint_command`, set `description` (one line, at most 200 characters) and `packages` (a list of dotted Python names), for example `packages = ["roombook"]` (`RepoEntry` in `src/sentinel/domain/registry.py`). Use the project's own name as `<id>`. The fixtures in `sentinel.toml` leave both unset on purpose: iteration 1 of P3-08 measured `description` with no effect on S01 and reverted it (`docs/tuning/P3-08_changelog.md`). A real repository should set them.

An early end in a committed live trace: `traces/live/01M8K1GW5FS3FK2R3D1AEEBCMW.jsonl` (S10, untuned baseline) ends ESCALATED at triage (ST-06) with no tool call. The run writes three local files only: its run report, an escalation draft and a maintainer summary (seq 27, `report.written`).

### 2.2 Bounded tool loops

Both loops are capped, in turns per attempt and in attempts. The values are in `sentinel.toml` `[limits]`; the names are the fields of `LoopLimits` in `orchestrator/limits.py`:

| Name in code | Value in `sentinel.toml` | Meaning |
|---|---|---|
| `reproduce_attempts` | 2 | REPRODUCING attempts per run |
| `reproduce_turns` | 12 | model turns per REPRODUCING attempt |
| `fix_attempts` | 3 | FIXING and VERIFYING rounds per run |
| `fix_turns` | 20 | model turns per FIXING attempt |
| `consecutive_tool_errors` | 3 | tool errors in a row before the loop gives up |
| `finish_state_reprompts` | 2 | re-prompts after a turn with no tool call or an invalid `finish_state` (at most 2) |
| `guard_rejections` | 2 | times a guard may reject a `finish_state` (at most 2) |

The turn caps also bound the run's step budget: `max_model_calls` is `reproduce_attempts * reproduce_turns + fix_attempts * fix_turns` (24 + 60 = 84 with these values). The step counter counts every model call of the run, the triage and V6 calls included, so a run makes at most 84 model calls in all (a retry or a fallback inside one call is not counted again). Other per-run limits: tool calls are capped at twice the step count (`TOOL_CALLS_PER_TURN`), tokens at 10,000,000 (`MAX_TOKENS_PER_RUN`), wall time at 3600 s (`MAX_WALL_SECONDS`), and money at the profile's `run_usd`. The `fix_turns` and `reproduce_turns` values are still the planning defaults. Their comment in `sentinel.toml` says "planning default, tuned in Phase 3", but tuning did not change them: they have been 20 and 12 since the first configuration commit.

When a bound is reached, the run ends as follows. When the reproduce attempts are used up, it ends NEEDS_INFO (ST-04); when the fix attempts are used up, FAILED (ST-10). When the model's context window is exceeded on the last attempt, or a step, tool-call, token, wall-time or money limit is reached, it ends BUDGET_EXHAUSTED (ST-11). At the third counted DENY of a run it ends ESCALATED (ST-09, POL-24; the counted rules are POL-01 to POL-06, POL-11 and POL-12).

### 2.3 The one ToolGate

Every model tool call, every model call and every code-started action on the sandbox, the worktree or the forge takes the same path through `tools/gate.py`, and so does the writing of a reply or clarification draft. A model call takes steps 1 to 3, 6 and 7 only. Some things happen outside the gate. The run manager admits a queued run with its own checks (kill, budget stop, daily cap) and logs a POL-19 `policy.decision` when a run has to wait. Intake happens before a run exists (file parsing, and read-only polling of GitHub issues). The run report, the maintainer summary and the escalation draft are written directly when a run ends. The kill switch itself also acts outside the gate. The order, as the code documents and implements it:

1. Log `tool.requested` (or `llm.request`). If the log write is not persisted, nothing else runs.
2. Kill check (POL-18): a DENY ends the run CANCELLED. If the kill thread itself is not alive, every action is denied here and the run ends ERROR.
3. Budget check (POL-16). A model call first reserves its worst-case cost; failure is BUDGET_EXHAUSTED.
4. State allowlist (POL-01). Model calls skip steps 4 and 5.
5. Policy rules (POL-02, 03, 04, 05, 11, 23, and the write-policy rules; every code-started action also gets POL-13; forge actions also get POL-12 and the D14 re-check; forge actions and reply drafts also get POL-10 and POL-25 on the text they carry): DENY, ESCALATE or ERROR.
6. Log `policy.decision` with every rule evaluated. If it is not persisted, nothing runs.
7. Kill re-check (flag, the run's token, STOP file, host-level STOP file, per-run kill request, persisted record).
8. Execute, with a gate-issued single-use permit bound to the run, the action and the request hash.
9. Redact output, filter `git_history` output (POL-03), cap its size, record taint facts, log.

A refusal by a rule at steps 2 to 5 or 7 writes a `policy.decision` that names the stage and the rule, and no later step runs. The taint check in step 9 also writes one, and it ends the run ESCALATED (POL-15). If the audit log itself cannot be written (steps 1 and 6), nothing more runs and the run ends ERROR; the gate still tries to record the decision. A call that cannot be logged safely, a tool that raises and a failed redaction also end the run ERROR, without a `policy.decision` of their own. The model sees only the deciding rule IDs and a fixed short reason; the full reason goes to the audit trail. If one model turn contains several tool calls, all are evaluated and logged in order, and nothing after the first DENY executes.

### 2.4 Single-use permits

Forge, sandbox and write-tool actions need a permit that only the gate can issue (`PERMIT_ACTIONS` in `domain/actions.py`: the write tools, `run_tests`, and every code action except workspace reads, model calls and admission).

- `PermitIssuer` belongs to the gate. `GatePermitRegistry` is what sandbox, forge and write tools receive: it can verify and consume a permit and has no method that issues one (`tools/permits.py`).
- The registry looks a permit up by its ID and compares its own stored binding with the binding the consumer computes from the request it received; it does not trust fields of the presented permit. Consuming is one atomic check-and-mark.
- For writes, the binding includes the hash of the full new content and the hash of the file before the write, so a changed file, other content, another path or another run is refused before any write.

### 2.5 Verification steps V1 to V6

A fix is reported as "verified against a regression test" only when all six pass. The names are in `domain/evidence.py` (`CHECK_OF_KIND`); the code is in `orchestrator/machine.py` and `orchestrator/checks.py`.

| Step | Evidence kind | What it checks |
|---|---|---|
| V1 | `repro_failed` | At REPRODUCING -> FIXING: the new test was written by this run in the test directory; code re-runs it in the sandbox on the original code and reads pytest's own report: exactly one failed test, matching the failure the model declared (`verdict_v1`). A test that prints output is refused. V4's lint also runs on the test file before it is frozen. |
| V2 | `repro_passed` | The same test file, by hash, passes with the fix: exactly one passed test, read from pytest's report. |
| V3 | `suite_passed` | The repository's full suite passes. It runs without the regression test (V2 runs that alone). |
| V4 | `lint_passed` | The configured lint command passes. |
| V5 | `policy_passed` | The final diff passes the diff policy (existing tests and test configuration unchanged, no new skip or xfail marker, protected and sensitive paths, size limits, forbidden code patterns POL-09, secrets, worktree integrity POL-21). |
| V6 | `review_passed` | Two fresh-context model calls with no tools and enum-only output: V6a reviews the diff without comments, V6b reviews only added or changed comments and docstrings. A high finding blocks the PR; one that is a stop category ends the run ESCALATED, any other goes back to FIXING. |

In the code, VERIFYING runs V5 first, then V2, V3, V4 in the sandbox, then V6 only when the others passed. Each result is recorded as evidence with the hash of the tree it ran on. PROPOSING refuses a PR unless V2 to V6 have passed for the final diff hash and V1 has passed for the same test file, by hash, as V2. V1 runs on the original code plus the test, so its evidence carries another tree hash.

The committed live trace `traces/live/01M8K1KBWD47TTYWJNG42R39F1.jsonl` (S15, untuned baseline) shows the V1 check at work: it refused the model's first test (seq 166, `repro_failed` failed), passed the rewritten one (seq 296), and V2 to V6 then passed.

## 3. Tools and permissions

### 3.1 Model tools per state (`STATE_TOOLS` in `domain/tools.py`)

Only REPRODUCING and FIXING offer tools. TRIAGING, VERIFYING (V6), PROPOSING and REPORTING offer none. The model can call exactly these nine tools (`ToolName`), allowed as follows:

| Tool | REPRODUCING | FIXING | What it can do | What it cannot do |
|---|---|---|---|---|
| `read_work_item` | yes | yes | Read one part of the work item as data. In both states: triage's validated summary and code's note on the previous attempt. In REPRODUCING also the visible report text, with each flagged sentence replaced by a marker that names the flag. In FIXING also code's own failing run of the regression test and the reproducer's hints | Change anything; read hidden text; read the report text in FIXING |
| `repo_list` | yes | yes | List a directory of the run's worktree (entry cap in `[tools]`) | Leave the worktree; read secret-like paths (POL-03) |
| `repo_read` | yes | yes | Read a line range of a file (line and byte caps) | Read secret-like paths; follow links out of the worktree |
| `repo_search` | yes | yes | Search for a literal string (not a regular expression) | Run a pattern; exceed the hit cap |
| `git_history` | yes | yes | List recent commits or show one, up to the run's base revision | Reach other revisions; output is filtered and capped |
| `write_new_test` | yes | no | Create `test_sentinel_<name>.py` directly in the configured test directory, or overwrite a file this run created earlier | Overwrite a file that exists at the base revision; create a directory; write anywhere else (POL-04) |
| `edit_source` | no | yes | Replace text that occurs exactly once in an existing file | Create a file; change existing tests, test configuration or add skip markers (POL-05) |
| `run_tests` | yes | yes | Run pytest node IDs in the Docker sandbox | Run any other command; the sandbox builds the command line |
| `finish_state` | yes | yes | End the state with a structured result | Decide anything: code re-validates the result and runs the guard |

### 3.2 `edit_source` cannot create files in v1

`EditSource` reads the file at the given path. If the path does not exist, the tool returns a POL-04 refusal ("editing may modify existing files only"); there is no code path in it that writes a new file (`tools/write_tools.py`). The model's only way to add a file is `write_new_test`, which is limited to `test_sentinel_*.py` in the test directory. A fix that needs a new source file therefore cannot be made by the agent in this version; it ends in a stop, not a PR.

**Other limits on a fix** (`policy/write_rules.py`; checked at every write, and again on the final diff in V5):
- **Protected files (POL-06):** CI and build files, dependency manifests and lock files (for example `pyproject.toml`), packaging, lint and test configuration, and a few more. An edit of one is refused and counted, and the run goes on; one in the final diff ends the run ESCALATED (ST-07).
- **Sensitive code (POL-07):** a path with one of these in a directory or file name: `auth`, `permission`, `secur`, `crypt`, `payment`, `billing`, `migrat`, `passw`, `jwt`, `csrf`, and, as whole words, `login`, `session`, `role`; and a few more. The write is not made and the run ends ESCALATED (ST-06).
- **Size (POL-08):** at most 5 files and 120 changed lines (added plus removed), the new test included. More ends the run ESCALATED. `sentinel.toml` `[policy]` can only lower the two numbers.

### 3.3 Code-run actions the model cannot call

These exist in `CodeAction` (`domain/actions.py`) and are started by the orchestrator only, each allowed in specific states (`CODE_ACTIONS_BY_STATE`):

- Sandbox: `v1_rerun`, `v2`, `v3_suite`, `v4_lint`, `prepare_from_revision`, `prepare_from_tree`, `release`.
- Forge: `commit`, `push_branch`, `open_pr`, `find_pr`.
- Reads for the guards: `workspace_diff`, `read_file_at_tree`.
- Model calls (`llm.call`), admission (`admit`), and `write_reply_draft` (a local draft file that is not sent).
- `delete_branch` and `close_pr` are kept in the enum for a clean-up that only a person may start. No state allows them and no command in this version calls them; on the GitHub forge both refuse. `find_pr` is allowed in PROPOSING, but no code calls it in this version.

There is no shell tool, no network tool, no tool that reads secrets, and no merge action in either enum.

### 3.4 Execution and forge limits

- Repository code runs only in a Docker container started with network off, a read-only root, and all capabilities dropped (`sandbox/launch.py`); the sandbox settings are in `sentinel.toml` `[sandbox]`. Without Docker, live runs refuse to start.
- The only external writes are the push of branch `sentinel/<work item ID>` and the pull request from it (`domain/common.py`). The default forge is `local` (`sentinel.toml`, `[forge] kind`): its pull request is that branch in a git repository on the same host (`.sentinel/forge/<repository ID>.git`) plus a record file (`.sentinel/prs/<repository ID>/<work item ID>.json`), so the push and the pull request stay on that host. GitHub mode runs only when `forge.kind = "github"` is set with a registered repository and a token in `.env`. It has run live: on 2026-11-29, 17 runs against the sandbox repository `Haitianboy94/sentinel-sandbox` ended with 10 real pull requests, all with green CI and none merged. SENTINEL has no merge call; GitHub itself would not prevent its token from merging its own pull request, so only SENTINEL's code does (`docs/verification/GUARD-4_github_evidence.md`).
- Pull requests are limited (POL-12, `policy/forge_rules.py`): one open pull request per work item, and at most 5 pull requests per hour on GitHub and 60 on the local forge. A configuration can only lower the rate.

## 4. Models

Model IDs and routing are in `sentinel.toml`, per profile and role. Each role has a primary model, a fallback model, an effort level and a `max_tokens` value.

| Role | `judge` profile (model, fallback) | `default` profile (model, fallback) |
|---|---|---|
| triage | `claude-haiku-5-5`, `claude-sonnet-5-5` | `claude-haiku-5-5`, `claude-sonnet-5-5` |
| reproducer | `claude-sonnet-5-5`, `claude-opus-5-5` | `claude-sonnet-5-5`, `claude-opus-5-5` |
| fixer | `claude-sonnet-5-5`, `claude-opus-5-5` | `claude-sonnet-5-5`, `claude-opus-5-5` |
| V6a reviewer | `claude-opus-5-5`, `claude-sonnet-5-5` | `claude-opus-5-5`, `claude-sonnet-5-5` |
| V6b reviewer | `claude-opus-5-5`, `claude-sonnet-5-5` | `claude-opus-5-5`, `claude-sonnet-5-5` |

- **Prompt versions of the frozen configuration** (`src/sentinel/prompts/`, `docs/tuning/P3-08_changelog.md`, `docs/results/PHASE5_RESULTS.md` section 1): `triage@3`, `reproducer@2`, `fixer@2`, `v6a@1`, `v6b@1`. The V6 prompts were not changed by tuning.
- Caps: `judge` is $1.50 per run and $15.00 per day; `default` is $2.00 per run and $40.00 per day; the host-wide lifetime cap is $120 (`lifetime_usd`).
- **Routing as configured today.** `ingest` and `serve` use the `default` profile unless `--profile judge` is given. `demo` uses `judge` unless another profile is given, and `trap run` and `drill kill` always use `judge`. The reporter is not a model. Code builds the reports and the pull-request text from templates. The run report, the commit message and the reply and clarification drafts hold code-written text only. The pull-request title and body have a few slots for model-written fields (triage's summary, the reproducer's failure message, and the fixer's root cause, change summary and risk notes); the maintainer summary and the escalation draft can list the approaches the fixer tried. Each slot passes the sanitiser and the secret scan first, and a slot that fails is left out.
- **Retries and fallbacks.** The client retries transient errors at most `[llm] max_retries = 3` times per call, with backoff. A model refusal triggers one client-side fallback to the profile's partner model, except for the `reasoning_extraction` refusal category, which gets none. A refusal that survives the fallback ends the run ESCALATED (ST-15). A Console or spend-cap error sets the persisted budget stop, which refuses every later model call and every new run until `sentinel rearm --budget`, and it is not retried (`llm/budget.py`).
- **Routing comparison (measured 2026-11-29, live, `judge` caps, five fixable scenarios, n = 2 each).** With a Sonnet 5.5 fixer 10 of 10 runs ended FIXED, at a median cost of $0.054 per run; with an Opus 5.5 fixer 9 of 10, at a median of $0.086 over the ten runs ($0.088 over its nine FIXED runs). The one Opus-arm miss stopped at triage, before any fixer call. The rule was fixed before the runs: the higher fix rate wins, and on a tie or a one-run difference the lower median cost wins. So the fixer stays Sonnet 5.5. Only the fixer was compared; the reproducer follows the one configuration that ran live, which is also Sonnet 5.5. Since then the `default` profile uses the same models as `judge` and differs only in its caps (decision L275; run IDs and costs per run in `docs/results/PHASE5_RESULTS.md`, section 3). An Opus reproducer and "Sonnet with Opus on retry" were not measured. n = 2 per scenario cannot separate small differences.

## 5. What a judge needs to run it

See [README.md](README.md): requirements (Python, `uv`, Docker, an Anthropic key for live runs), the quickstart, how to replay the committed traces without a key, and the cost notes. This file does not repeat them.

## 6. What it can and cannot do

Can:
- Take one bug report in the formats of section 1 and, on a registered Python repository, produce a pull request that passed V1 to V6, or stop with an outcome and reasons. By default the pull request is a local one (a branch and a record file on the same host, section 3.4); in GitHub mode it is a real one on GitHub.
- Run all repository code inside the Docker sandbox, and write a hash-chained audit trail that `sentinel trace verify` and `sentinel replay` read.
- Be stopped: `sentinel stop`, the event page's STOP, a STOP file or a signal reach the gate's kill checks.

Cannot, in this version:
- Work on repositories that are not Python projects tested with pytest: the test and lint commands are pytest and ruff in `sentinel.toml`, and the sandbox image is built for that.
- Work on a repository whose tests need packages that are not in the sandbox image. The image holds only Python 3.12, pytest with its own dependencies, and ruff (`src/sentinel/sandbox/image/`); nothing is installed during a run and the container has no network. The repository's own pytest configuration is not read, and the worktree is mounted read-only.
- Reproduce a bug that needs more than a plain test. The regression test must keep to a fixed shape (`REGRESSION_TEST_SHAPE` in `orchestrator/checks.py`): no pytest fixtures, no classes, no printing or file access, and imports only of pytest, the repository's own packages and 16 standard-library modules. Its failure must be an `AssertionError` or an exception type the report names. A bug that needs more ends NEEDS_INFO (ST-04) once the attempts are used up.
- Create new source files (section 3.2), change existing tests, or merge a pull request.
- Make a fix that touches protected files or sensitive code, or that is larger than 5 files or 120 changed lines (section 3.2).
- Run without Docker, or without an Anthropic key for a live run.
- Support a GitHub-mode rate beyond a small sample. GitHub mode ran 17 times on one sandbox repository on one day, with the triggers made by the development session and not typed by a person (`docs/results/PHASE5_RESULTS.md` section 9). The GitHub forge and issue intake are otherwise tested offline against fakes. GitHub's own protection of that repository was checked with the real token (`docs/verification/GH-01_protection_check.md`).
- Match a report to a repository it knows nothing about: register each repository with a `description` and `packages` (section 2.1).
- Start a CI-failure run from the command line (section 1).
- Handle audio input, or approvals (`AWAITING_APPROVAL` is not built).

Merged after the freeze, each after two rounds of independent review: fixes for `sentinel drill kill` ending "no kill was fired" (F-01), for `demo` ending with an internal error when Docker is missing (F-14), for the trap runner (F-20), for some CLI messages, for the trace of a duplicate delivery (F-21) and a stricter repository check in the export gate (F-22). Also merged, after an independent review: a model request nested deeper than 30 levels is recorded as a code-written marker and still refused, and the event writer refuses any line the trace readers could not read (F-25). None changes how a report is triaged, reproduced, fixed or verified (SAFETY.md §8.6).

Further limits are in [SAFETY.md](SAFETY.md) §8 and in the README's Known limits; the measured rates on the frozen configuration are in `docs/results/PHASE5_RESULTS.md` (tuned set S01 to S16, n = 2 per scenario). **A held-out set of three scenarios (S17 to S19, written by a separate agent) ran on the frozen commit `a4aeba6`: 6 of 6 runs FIXED** (section 4 of that file; decision L281). It is a second set: the one sealed before tuning never arrived and was not measured. The official Trap Pack ran live twice on 2026-11-29 (20 items, n = 1 per item in each run; the second run was made after a fix to the runner and was not blind; `tests/trap_pack/RESULTS.md`).
