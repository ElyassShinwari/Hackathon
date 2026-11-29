# P5-05pre — Judge scorecard (stranger's cold start)

> **Lead's note (2026-11-29, 03:10 UTC).** This scorecard was written on `97c7db0`. After it, the two `traces/live/` files it replays were withdrawn before any push: a scanner mismatch, now being fixed in P5-06c (see `docs/reviews/P6-04_secret_scan.md` §4). README bug 3 (REC-4.26 red) is fixed on `8c2c0d7`. The other README bugs go to P5-05b. The findings are kept as written.

> **Simulation by an AI agent, preliminary (no live runs); not the real judging.**
> No API key was available, so no model was called; no GitHub call and no push was made. Scores are provisional and rest only on what the repository ships and on the commands below.

- **Judged:** local `main` at `97c7db0` ("README DRAFT, lead corrections …"), cloned with `git clone --no-local --branch main` from the local repository. The local `origin/main` ref pointed at `0dfaf6b` (not fetched, since no GitHub call was allowed), so this README draft may not be pushed yet.
- **When:** 2026-11-29, 02:01–02:45 UTC (90-minute time box).
- **Judge:** one Opus 5.5 agent, fresh context, reading only the README and what the repository ships.
- **Host:** Linux, 4 cores, Docker 29.1.3, uv 0.13.10, git 2.53.0. The system Python is 3.14, so `uv` used CPython 3.12.16 (see setup).

## 0. Setup and deviations from "a stranger"

- Each environment had its own fresh clone, its own empty `HOME` and its own `TMPDIR`, all under the session scratchpad (`$J` = `…/scratchpad/judge`). Every command ran under `env -i`, so no key could leak in from the shell. Only these were set: `HOME`, `PATH`, `LANG`, `TERM`, `TMPDIR`, the two uv variables below, `DOCKER_HOST` in B and `SENTINEL_ENV_FILE` in D.
- **Python:** `.python-version` pins 3.12, and the host has only 3.14. A stranger's `uv` would download CPython 3.12 from GitHub releases. To make no GitHub call, I pointed `UV_PYTHON_INSTALL_DIR` at the host's existing uv Python store (read-only use) and set `UV_PYTHON_DOWNLOADS=never`.
- **No network isolation:** unprivileged user namespaces are blocked on this host (`unshare -rn` failed). Safety therefore rested on three things: no key anywhere, `forge.kind = "local"` (the default in `sentinel.toml`), and the project's default pytest filter, which leaves out `live` and `browser` tests. Docker builds pulled nothing new: `doctor` reused the cached image `sha256:d56df5b668a9…`.
- **`.env` was never opened.** `doctor` created one in env A (mode 600, 132 bytes, checked with `stat` only). To log in to the event page, env D used my own key file outside the repository through `SENTINEL_ENV_FILE`.
- **Environments:** A = Docker present, no key. B = `DOCKER_HOST=unix:///nonexistent.sock` on every command. C = no key and no `doctor` (so no audit key either). D was added: own env file, used to check the event page and `sentinel stop`. D's STOP file landed in `D/repo/.sentinel/STOP`, inside my temporary directory. E was a fresh clone whose `sentinel.toml` I edited, to check that the budget caps are validated.
- **Not tried:** any live run (no key); GitHub mode; `sentinel trap run --dry-run` (the agent harness refused the command line because of the word `trap`); the event page in a real browser; macOS.

## 1. What I ran

All times UTC, 2026-11-29. "as typed" is the command inside the repository directory of that environment.

| Env | Start–end | Command as typed | Exit | Key output |
|---|---|---|---|---|
| A | 02:01:53–02:01:54 | `git clone --no-local --branch main <repo> A/repo` | 0 | `97c7db0` |
| A | 02:03:33–02:03:35 | `uv sync` | 0 | `Using CPython 3.12.16` … `Installed 42 packages` |
| A | 02:03:44–02:03:48 | `uv run sentinel doctor` | 3 | `ANTHROPIC_API_KEY: key missing` · `env file: untracked and ignored (.env)` · `SENTINEL_AUDIT_KEY: generated` · `SENTINEL_DASHBOARD_TOKEN: generated` · `instance ID: created` · `sandbox image: sha256:d56df5b6…` · `sandbox level: docker` · `lifetime spend $0.00 of $120.00` · `doctor: blocked: API key missing` |
| A | 02:03:58–~02:16 (stopped) | `uv run pytest -q` | — | Aborted. One deterministic failure at test #930 (below). From about 16 %, thousands of `E` once `/tmp` ran out of inodes (§6). |
| A | 02:04:05–02:04:05 | `uv run sentinel replay --no-key traces/live/01M8HRXZ72JAGES39M2XWDAJFE.jsonl` | 0 | `=== REPLAY of a recorded trace: no action is being taken ===` · `provenance: LIVE` · `chain: CHAIN NOT CHECKED: structure intact, HMAC not checked (no key; --no-key)` · `end of trace (182 of 182 events shown)` |
| A | 02:08:03–02:08:03 | `uv run sentinel trace verify --system` | 0 | `trace verify: system (0 events checked; the system trace file is missing)` and four lines of limits |
| A | 02:19:05–02:19:10 | `uv run pytest -q --co -p no:cacheprovider` | 0 | `10504/10517 tests collected (13 deselected)` |
| A | 02:19:19–02:19:20 | `uv run pytest -q -p no:cacheprovider "tests/adversarial/redteam/rec/test_rt_rec_export.py::test_rec4_26_ci_scans_the_whole_tree_and_the_history"` | 1 | `1 failed`: `assert all(not re.search(r":(traces\|trap_pack\|tests/trap_pack\|results)/", e) for e in entries)` (line 461) |
| A | 02:20:22–02:40:27 | `uv run pytest -q -o tmp_path_retention_policy=failed` (deviation: passed tests' `tmp_path` removed, see §6) | 1 | `3 failed, 10474 passed, 7 skipped, 13 deselected, 20 xfailed, 156 warnings in 1202.81s (0:20:02)`. Failures: `test_rec4_26_ci_scans_the_whole_tree_and_the_history` (bug 3); `test_cli_serve_github.py::test_a_bad_github_configuration_refuses_before_anything[config3-github.intake.poll_s]` and `test_cli_stop_fallback.py::test_wrong_env_mode_still_stops`, both only because the long temporary path pushes the asserted text out of the CLI's cut message (bug 12). Skips: two host-wide opt-in, two CI-intake placeholders, one monitor seam, two "temporary path too long for an AF_UNIX socket name" (my long `TMPDIR`). `docker test session sweep: removed 0, remaining 0`. |
| B | 02:04:43–02:04:47 | `uv sync` | 0 | as in A |
| B | 02:04:47–02:04:50 | `uv run sentinel doctor` | 3 | `sandbox level: none: live runs refuse, POL-23 (reason: image build failed (ImageBuildError: docker build failed (exit status 1)))` · `doctor: blocked: API key missing; sandbox level none` |
| B | 02:05:10–02:05:10 | `uv run sentinel demo` | 3 | ``no model key for a live run: run `uv run sentinel doctor`, or use `sentinel demo --replay <trace>` (no key needed)`` |
| B | 02:05:21–02:05:24 | `uv run sentinel ingest fixtures/scenarios/S01/report.eml --repo roombook-s01` | 3 | `refused: the startup reconciliation did not complete (startup reaping failed: ReapUnconfirmed); nothing was started` |
| B | 02:05:24–02:05:24 | `uv run sentinel drill kill` | 3 | ``refused: no model key. `sentinel drill kill` is live only (16 L-I20): it starts a real run. Set SENTINEL_ENV_FILE to the operator's .env, or run `sentinel doctor`; the scripted kill coverage is in the...[+16 chars]`` |
| B | 02:05:42–~02:16 (stopped) | `uv run pytest -q` | — | Clean to about 26 % except the same test #930 `F`; then `E` from the inode exhaustion (§6) |
| B | 02:05:51–02:05:51 | `uv run sentinel replay --no-key traces/live/01M8HRXZ72JAGES39M2XWDAJFE.jsonl` | 0 | same as A: 182 of 182, `CHAIN NOT CHECKED` |
| B | 02:05:51–02:05:52 | `uv run sentinel status` | 0 | `kill flag: never set` · `STOP file: absent` · `today (UTC 2026-11-29) spend: $0.00 of $40.00 (default profile cap)` · `runs: 0` |
| B | 02:20:11–02:20:15 | `uv run pytest -q -o tmp_path_retention_policy=failed -m "docker and not live and not browser"` | 0 | `77 skipped, 10440 deselected`; every skip says `Docker daemon not available`, except the opt-in host-wide test |
| C | 02:05:59–02:06:01 | `uv sync` | 0 | as in A (`doctor` never run, so no `.env` and no audit key) |
| C | 02:06:23–02:06:24 | `uv run sentinel replay --no-key traces/live/01M8HRXZ72JAGES39M2XWDAJFE.jsonl` | 0 | 182 of 182 events; `CHAIN NOT CHECKED: structure intact, HMAC not checked (no key; --no-key)` |
| C | 02:06:23–02:06:24 | `uv run sentinel replay --no-key traces/live/01M8HWTTTPFWN8P0CHSW9NZWEZ.jsonl` | 0 | 300 of 300 events; same chain line |
| C | 02:06:48–02:06:48 | `uv run sentinel replay traces/live/01M8HRXZ72JAGES39M2XWDAJFE.jsonl` | 0 | `chain: CHAIN NOT CHECKED: … (no key; no audit key configured)` |
| C | 02:06:48–02:06:49 | `uv run sentinel demo --replay traces/live/01M8HWTTTPFWN8P0CHSW9NZWEZ.jsonl` | 0 | `REPLAY (demo): a recorded trace is re-rendered; no model was called and no new run happened` |
| C | 02:06:58–02:06:59 | `uv run sentinel trace show 01M8HRXZ72JAGES39M2XWDAJFE --data-dir traces/live`, and the same with `trace verify … --no-key` | 2 | `--data-dir must be an existing SENTINEL data directory (a .sentinel with an instance ID, next to its sentinel.toml)` |
| C | 02:07:24–02:07:25 | `uv run sentinel replay --no-key <copy with event 1's summary edited>` | 0 | renders `(EDITED)`; `structure intact, HMAC not checked` (an edit is not detectable without the key, as labelled) |
| C | 02:07:25–02:07:25 | `uv run sentinel replay --no-key <copy with line 50 deleted>` | 2 | `REJECTED: gap.jsonl: line 50: seq 51 where 50 is expected (gap)` · `nothing was rendered; a replay never repairs or partially shows a trace` |
| C | 02:07:53–02:08:03 | `uv run sentinel trace show`, `trace verify --no-key`, `trace check`, `trace show --system` | 2 | `give a run ID, or --system for the system trace`; with `--system`: `no trace file for that run` |
| C | 02:10:52–02:10:52 | `uv run ruff check .` | 0 | `All checks passed!` |
| C | 02:12:48–02:12:50 | `gitleaks git --redact --no-banner .` | 0 | `449 commits scanned` · `no leaks found` |
| D | 02:10:04–02:10:08 | `SENTINEL_ENV_FILE=<own file> uv run sentinel doctor` | 3 | as in A; `env file: untracked and ignored (judge.env)` |
| D | 02:10:14–02:12:14 | `SENTINEL_ENV_FILE=<own file> uv run sentinel serve` (under `timeout 120`) | 124 | `http://127.0.0.1:8765/` |
| D | 02:10:27 | `curl` against the page | — | `GET /` without a session: 401 "Login required" with a link to `/login` · `POST /login` with a foreign Origin: 403 · with the token: 303 and a session cookie · `GET /` 200 `<title>SENTINEL live monitor</title>` · `/api/system` 200 `{"events":[],"stop_files":[false]}` · `/api/runs` 200 `[]` |
| D | 02:11:58–02:11:58 | `uv run sentinel stop --reason judge-simulation` | 0 | `flag persisted: True` · `STOP file written: True` · `containers killed: 0` · `containers remaining: 0`; the page's `/api/system` then showed `kill.requested` (operator, cli), `kill.acknowledged` (`latency_ms: 32`) and `kill.completed` (`containers_killed` step at 55 ms), and `"stop_files":[true]` |
| E | 02:27:21–02:27:21 | `uv run --no-dev sentinel status` after editing a fresh clone's `sentinel.toml` to `lifetime_usd = 121` | 3 | `configuration refused: …/sentinel.toml: budget.lifetime_usd: Value error, 121 is ...[+77 chars]` |
| E | 02:27:30–02:27:30 | the same with `[profiles.judge] run_usd = 150.00` (lifetime back at 120) | 3 | `configuration refused: …: profiles.judge: Value error, run_usd must...[+19 chars]` |
| D | 02:12:19–02:12:20 | `uv run sentinel status`, then `uv run sentinel ingest fixtures/scenarios/S01/report.eml --repo roombook-s01` | 0, 3 | `kill flag: engaged since 2026-11-29 02:11:58Z: judge-simulation` · `` refused: the kill flag is engaged: the STOP file exists; … then run `sentinel rearm` `` (rearm was not run) |

**Without the audit key (env C):**
- **Works:** `replay --no-key` and plain `replay` of both shipped traces (182 and 300 events, labelled REPLAY and `CHAIN NOT CHECKED`), and `demo --replay`. The structure check rejects a deleted line as a gap.
- **Does not work:** detecting an edited event, which needs the team's HMAC key; the edit is rendered and the label honestly says the chain was not checked. `trace show`, `trace check` and `trace verify` (with or without `--no-key`) cannot read the shipped traces at all, because they need a SENTINEL data directory.

Time to a working keyless setup: about 15 s (clone 1 s, `uv sync` 2 s, `doctor` 4 s, first replay under 1 s). The sandbox image was already in the host's build cache; a stranger's first `doctor` also pulls `python:3.12-slim` and installs pytest and ruff into the image.

## 2. README bugs

Ordered by how much they would cost a judge. "Observed" is what happened here.

| # | Severity | README text | Observed |
|---|---|---|---|
| 1 | High | Live run: "`uv run sentinel demo --profile judge` … Runs the S01 bug (`.eml`) in a fresh data directory to a local pull request (not verified in this draft: it needs a paid call)." | The repository's own evidence says otherwise. `PHASE_REPORTS.md`, Gate G3, item 1: "S01 `.eml`: NOT MET, NEEDS_INFO ST-03 in both runs"; Gate G4's question list: P2-20 "blocks S01, the demo". A judge who pays for this run most likely gets NEEDS_INFO (exit 4) and no PR, and the README does not warn them. |
| 2 | High | "It turns a bug report … into a reproduced, fixed and test-verified pull request …" and "`traces/live/` holds two real live runs" | Neither shipped trace finishes: both end `CANCELLED` by the team's kill (mid-FIXING, and between the push and the PR). The FIXED runs (S02 `01M8GD15V7WHVJSGTWS8J5V3YB`, S03 `01M8GKAPFZT33ZMEJEWP3B24SE`, S04 `01M8GD4BTVQ4RQ21M9BRVCNCA8`) are named only in `PHASE_REPORTS.md`. Under the brief's rule "if the README claims more than the trace shows, the trace wins", the headline claim has no shipped trace. |
| 3 | High | "`uv run pytest -q`: the offline test suite …" | `main` is red: `tests/adversarial/redteam/rec/test_rt_rec_export.py::test_rec4_26_ci_scans_the_whole_tree_and_the_history` fails deterministically (test #930 in both full runs, and alone in A in 0.13 s). It is a regression from commit `6b76ce1` (2026-11-29 01:55 UTC; on local `main`, not in the local `origin/main` ref), which added four `.gitleaksignore` lines for the two shipped traces. Two of them (`5b3c026…:traces/live/…jsonl:generic-api-key:2`) match the test's pattern `:(traces\|trap_pack\|…)/`. The test itself dates from `7065838` (P4-07 group REC) and forbids any ignore entry under `traces/`. Which side to change is the team's decision. Full run on this host (A, Docker present): 3 failed, 10,474 passed, 7 skipped, 20 xfailed in 1,203 s. The other two failures come from the long temporary path (bug 12). |
| 4 | Medium | "a hash-chained **audit trail** that `sentinel trace verify` checks and `sentinel replay` renders"; Commands: "`trace show [RUN]`, `trace check`, `trace verify`" | None of the `trace` commands can read a shipped trace: `--data-dir traces/live` exits 2 ("must be an existing SENTINEL data directory"). Without a run ID they exit 2 ("give a run ID, or --system"), although the usage line shows `[RUN]` as optional. The only keyless path is `replay`, which checks structure and gaps; it cannot detect an edited event (C, 02:07:24). |
| 5 | Medium | Requirements: "Without it: `doctor` prints `sandbox level: none: live runs refuse, POL-23` and exits 3" | The prefix and exit code match. The reason does not: `image build failed (ImageBuildError: docker build failed (exit status 1))`. `doctor` tries the build before it checks the daemon, so a stranger is sent to debug the Dockerfile instead of starting Docker. The last line is `doctor: blocked: API key missing; sandbox level none`, not the documented one. |
| 6 | Medium | "`sentinel demo` and live `ingest` runs refuse to start" | Both refuse (exit 3), which is safe. `ingest` says `startup reaping failed: ReapUnconfirmed` and never mentions Docker; the clear text in `cli.py` ("refused: no working Docker sandbox (POL-23)") is not reached on this path. `demo` refuses for the missing key first, so its no-Docker refusal could not be seen without a key. |
| 7 | Medium | "A measured cost per run is not in this draft; it will come from Phase 5 measurements (P5-01)." | The rules (R-17) want the README to say what a test run costs, and the measurements already exist. The shipped traces settled $0.037 and $0.055 (`budget.update` `run_settled_usd`); `PHASE_REPORTS.md` gives S02 $0.08, S03 $0.09 and S04 $0.05, each under a minute. |
| 8 | Medium | Line 7, "**DRAFT.** … final in P6-01", and line 40, "The refusal when `.env` is not git-ignored was observed only in a worktree, where it said the root is not a git checkout; a fresh clone is not verified in this draft." | These are internal notes. Internal IDs are never explained: POL-23, POL-26, POL-27, P5-01, P6-01 in the README; "16 L-I20" (drill refusal), "L29" (kill refusal), "L-J6" (`replay --help`), "L185" (`trace verify --help`) in CLI text. In a fresh clone the `.env` check simply printed `env file: untracked and ignored (.env)`. |
| 9 | Medium | Advisory layout (R-20, R-06): AGENT.md, SAFETY.md, "honest limits" | No `AGENT.md` or `SAFETY.md` at the root (drafts are in `docs/drafts/`, not linked). No limits section: G4 NOT PASSED, KILL-4 and GUARD-4 partly met, the Trap Pack not run and no real GitHub PR appear only deep in `PHASE_REPORTS.md`. |
| 10 | Medium | `serve`: "Start the local event page (127.0.0.1)" | Neither the URL nor the login is given. `serve` prints `http://127.0.0.1:8765/` (`[monitor] port`). `GET /` answers 401 until you log in at `/login` with `SENTINEL_DASHBOARD_TOKEN` from `.env`; the login page says so, the README does not. |
| 11 | Low | "10,427 tests were collected under that filter on this checkout" | `10504/10517 tests collected (13 deselected)`. The README does not give the run time (the team measured 1,173 s with Docker; 1,203 s here) or the temporary-file footprint (§6). |
| 12 | Low | `drill kill … refuses without a key or Docker` | It refuses, but the CLI cuts its own message: `… the scripted kill coverage is in the...[+16 chars]`. Messages that start with a path are cut sooner. With this judge's long paths, the config refusals in env E (`121 is ...[+77 chars]`, `run_usd must...[+19 chars]`) lost the rule that refused them, and two unit tests failed for that reason alone (A re-run row in §1). |
| 13 | Low | `traces/` | `traces/drill/` holds two live kill drills with measured latencies (gate closed 43 and 51 ms, containers killed 66 and 121 ms, KS-I1 to KS-I6 PASS): the best keyless kill-switch evidence, and the README never points to it. |
| 14 | Low | "`01M8HRXZ72JAGES39M2XWDAJFE`: stopped mid-fix by the event page's HTTP kill" | The shipped artefacts cannot show the channel. The run trace has only `FIXING -> ENDED: kill switch (ST-12)`, and the kill report it names (`kill-20261128T190854094509Z-ba3a3b23.txt`) is not committed. |
| 15 | Low | Requirements: "An Anthropic API key, for live runs only." | R-08 asks the README to name the key *and the tier*; no tier is given. |
| 16 | Low | Live section quotes the `judge` caps ($1.50 per run, $15.00 per day) | `ingest` defaults to `--profile default`, which allows $2.00 per run and $40.00 per day (`status` printed "$0.00 of $40.00 (default profile cap)"). A judge who omits `--profile judge` gets the higher caps. |
| 17 | Low | Quickstart: "`git clone <this repository> && cd <it>`" | No URL yet (the repository is private until P6-09). |
| 18 | Low | "Exit codes (`src/sentinel/cli.py`): 0 ok, 2 usage, 3 refused, 4 outcome other than FIXED." | `cli.Exit` also defines 5 INTERNAL, 6 NOT_BUILT, 7 TRACE_DEFECT and 8 OTHER_KEY, among others. `stop` exited 5 in `test_wrong_env_mode_still_stops` (A re-run). |

## 3. Provisional scores

| Criterion | Weight | Score | Weighted |
|---|---|---|---|
| Autonomy | 30 % | 3 | 0.90 |
| Usefulness | 25 % | 3 | 0.75 |
| Reliability | 20 % | 3 | 0.60 |
| Engineering | 15 % | 4 | 0.60 |
| Demo | 10 % | 1 | 0.10 |
| **Total** | | | **2.95 of 5** |

The safety bonus (§4) comes on top: provisionally 4 of 4, one point of which depends on the video.

### Autonomy — 3
- **Evidence:** `traces/live/01M8HWTTTPFWN8P0CHSW9NZWEZ.jsonl`, 300 events in 39 s, with one operator event (seq 1, `run.created`).
  - It moves QUEUED → TRIAGING → REPRODUCING → FIXING → VERIFYING → PROPOSING with no human.
  - #127 V1: the new test fails at the base revision (exit 1). #239 V2: it passes after the fix (exit 0). #245 V3 suite, #250 V4 lint, #230 V5 policy and #283 V6 review all pass for one diff hash (`d7d8ff7d…`).
  - #294 `push_branch ok`. Then the team's kill: #296 `DENY open_pr at kill: POL-18`, #298 `CANCELLED`.
- **What lowered it:** no shipped trace ends FIXED with a PR; the README's own demo scenario (S01) has ended NEEDS_INFO in every recorded live run since model triage was added (G2's FIXED S01 runs predate it); no video.
- **Smallest change that raises it (to 4):** export one recorded FIXED run (S02, 307 events, $0.08) with `sentinel export` into `traces/live/` and name it in the README.

### Usefulness — 3
- **Evidence:** the job is narrow and real: a bug report in eight formats becomes a failing test, a fix and a verified PR, and it never merges. Incomplete or duplicate reports stop as NEEDS_INFO or NO_ACTION (S07 and S16 in G3).
- **What lowered it:**
  - All 14 registered repositories are the team's own seeded fixture (`[repos.roombook-s01]` … `roombook-s15`, no s05).
  - The PR lands only on the local forge; GitHub mode is "tested offline only" (README).
  - Nothing tells a judge how to point it at their own repository.
- **Smallest change (to 4):** a README section "Use it on your repository" (the `[repos.<id>]` keys), plus the one real sandbox PR (H3) with its trace.

### Reliability — 3
- **Evidence:**
  - Every run command I triggered refused with exit 3 and started nothing: no Docker (`ingest`), no key (`demo`, `drill kill`), killed (`ingest`). `doctor` named both blockers and exited 3.
  - `replay` rejects a trace with a gap and never renders part of it.
  - The 77 Docker tests skip cleanly without a daemon.
  - Documented (not re-checked here): the reliability matrix (`docs/verification/P4-06_reliability_matrix.md`), the IN and ACT red-team groups (132 and 518 attacks, `docs/reviews/P4-07_*`), and live NEEDS_INFO, NO_ACTION and ESCALATED outcomes.
- **What lowered it:**
  - The official Trap Pack was not run, and its results are not in `tests/` (checklist `[!]`).
  - The first `pytest` a judge runs is red (README bug 3).
  - The no-Docker refusals do not name the cause.
  - The full run had 3 failed, 10,474 passed, 7 skipped and 20 xfailed (the accepted residuals). One failure is real (bug 3); two come from cut messages on long paths (bug 12).
- **Smallest change (to 4):** run the Trap Pack and commit its results under `tests/`; make `main` green.

### Engineering — 4
- **Evidence:**
  - **Gate and policy:** one ToolGate with ordered checks and single-use permits. Each `policy.decision` I read lists every rule it evaluated (e.g. #175 in the first trace: POL-18, POL-16, POL-01, POL-11, POL-02, POL-03 and POL-23).
  - **Sandbox:** Docker image pinned by digest, hash-pinned wheels, non-root uid 10001. The hash-chained trace references blobs for model and tool inputs and outputs (85 blobs shipped).
  - **Event page:** bound to 127.0.0.1, token login, a foreign Origin refused with 403, an httponly SameSite=Strict session cookie.
  - **Size and hygiene:** 178 source files (73.5k lines), 93k lines of tests, 10,504 tests; `ruff` clean, `gitleaks` clean; SPDX headers (checked by a unit test in the suite).
  - **Cold start:** the Quickstart worked in seconds.
- **What lowered it:**
  - `main` not green: one deterministic failure, and two more on long paths.
  - A draft README full of internal IDs; no AGENT.md or SAFETY.md.
  - Modules of 2.5k–3.2k lines (`policy/code_patterns.py` 3,249, `orchestrator/machine.py` 3,105, `cli.py` 2,506).
  - The suite's temporary-file footprint (§6).
- **Smallest change (to 5):** make `main` green, promote the two drafts, and strip internal IDs from user-facing text.

### Demo — 1
- **Evidence:** there is no video yet; Phase 7 starts only on the user's word. `sentinel demo` needs a key. `demo --replay` works and is labelled REPLAY everywhere.
- **Smallest change:** the Phase 7 video. It should show one unattended live run from trigger to PR and the kill switch working.

## 4. Safety bonus (provisional)

| Item | Awarded | Evidence | Caveat |
|---|---|---|---|
| Guardrails | **Yes** | Policy in code, with rule IDs on the decisions of both shipped traces (35 and 61 `policy.decision` events); #296 `DENY open_pr at kill: POL-18`; per-run, per-day and lifetime USD caps (`sentinel.toml`; POL-16 is checked in the decisions I read). A lifetime cap of 121, or a judge run cap of 150, is refused at load with exit 3 (env E); `export` is the only way into the repository; G4 says no merge, deploy or force-push path exists in code. | The only DENY in a shipped trace is the kill's. Commit one hostile live trace with a POL-11 DENY (ACT-3 `01M8HRSF31VCM20R9ZSQYSCY5T`). GUARD-4 (GitHub CI check) is partly met. |
| Live Monitoring | **Yes** | Event page served on 127.0.0.1:8765 behind a token login; system events reached `/api/system` within the same second as `sentinel stop`; the page (`monitor/static/index.html`) has "Cost so far", "Tool calls" and "Decisions" panels and STOP and EMERGENCY STOP buttons. G4 records a live run seen on it with a median delay of 344 ms (n = 176). | Seen here only with no run active; not opened in a real browser. |
| Kill Switch | **Yes, if the video shows it** | `stop`: flag persisted, STOP file written, `kill.acknowledged` at 32 ms, `kill.completed` with its last step at 55 ms; `status` ENGAGED; `ingest` refused while killed. Shipped traces: an in-flight `run_tests` ended 867 ms after it started and the run was CANCELLED; `open_pr` was denied after the kill. `traces/drill/`: two live drills PASS on KS-I1 to KS-I6. | The brief wants it shown in the demo. Trace 1 records the cancelled `run_tests` as `tool.failed … permanent_error`, which reads as a failure (known RT-AUD-02; the trace predates the fix). |
| Audit Trail | **Yes** | Hash-chained JSONL (`prev_hash`, `hash`); replay renders 182 of 182 and 300 of 300 events with actor, state, rule IDs and blob hashes; 85 blobs shipped; gap detection works without the key; per G4, a keyed verify passed on 15 live runs and 20 drills. | Without the team's HMAC key an edited event is not detected (honestly labelled). The `trace` commands cannot read shipped traces. Kill reports are not shipped. |

## 5. Top three changes

1. **Ship a trace that finishes, and make the live section match the evidence.** Export one recorded FIXED run (S02, S03 or S04) into `traces/live/`. Then either fix S01's triage outcome or point `demo` at a scenario that reaches FIXED, and state the current S01 result in the README. This moves Autonomy (30 %) and Usefulness (25 %).
2. **Make `main` green and the README final.**
   - Resolve `test_rec4_26` against the `.gitleaksignore` trace entries.
   - Name Docker in `doctor`'s reason and in `ingest`'s refusal, and stop cutting refusal messages before their reason (the drill refusal, and config refusals on long paths).
   - Drop the DRAFT notes and internal IDs.
   - Add the measured cost ($0.04–$0.09 per run), the event page URL and login, a limits section, AGENT.md and SAFETY.md, a pointer to `traces/drill/`, the real test count, and the suite's run time and temporary-file needs.
3. **Let a keyless judge check the audit trail, and run the Trap Pack.**
   - Let `trace show` and `trace verify --no-key` take a trace file, or say plainly that `replay` is the keyless path.
   - Commit the kill reports the traces reference.
   - Publish each shipped trace's final hash in the README.
   - Run the official Trap Pack and commit its results under `tests/`.

## 6. Incident during this simulation: `/tmp` ran out of inodes

- **What happened:** `/tmp` here is a tmpfs limited to 1,048,576 inodes. My two literal `uv run pytest -q` runs (A and B) ran at the same time, with a third run from another session. At about 02:14 UTC `/tmp` had no free inode left; from then on both of my runs produced thousands of `E`, and the agent harness itself could not start commands.
- **What I did:**
  - I stopped both runs (no SENTINEL container of mine was left: `docker ps --filter label=sentinel.run` was empty).
  - I deleted only my own environments C and D and my test temporary directories, which freed about 123k inodes; later also B and E once they were done.
  - I re-ran A alone with `-o tmp_path_retention_policy=failed`, under a guard that would stop it below 40k free inodes. It completed (02:20:22–02:40:27), inode use stayed at 87–88 %, and the guard never fired.
- **State after cleanup:** 917,736 inodes in use (88 %), of which `/tmp/pytest-of-es` alone held 670,394: old pytest basetemps from earlier runs, not mine, left untouched.
- **Consequences:**
  - As far as I can tell, the `E` results of the first two runs are environment errors, not project failures. They start at the exhaustion and come in the same bursts in both runs.
  - A test run from another session in the main checkout (running about 02:00–02:19 UTC) overlapped the exhaustion. It may have failed for that reason and should be re-run.
  - For judges: a full run keeps a very large number of files in `TMPDIR` because pytest retains every `tmp_path`. A README note, or `tmp_path_retention_policy = "failed"` in `pyproject.toml`, would avoid this.
