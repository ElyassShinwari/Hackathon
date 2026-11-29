# SENTINEL

Licensed under Apache-2.0 (see [Licence](#licence)).

> From bug report to verified fix, or a clear, evidence-backed stop.

> **DRAFT.** This README is not final. Commands were run on a checkout of this repository where marked; anything else says "(not verified in this draft)". Drafts of the agent and safety write-ups: [docs/drafts/AGENT_draft.md](docs/drafts/AGENT_draft.md) and [docs/drafts/SAFETY_draft.md](docs/drafts/SAFETY_draft.md) (drafts, not final).

SENTINEL is our entry for **Agentware 2026** (Developer Workflow track). It turns a bug report (email, issue, document, call transcript) into a reproduced, fixed and test-verified pull request on a repository registered in `sentinel.toml`, or it stops and explains why. It never merges.

## What SENTINEL does

- It reads a report, writes a failing test, fixes the code, and checks the fix against that test ("verified against a regression test", not "proven").
- All code runs in a Docker sandbox; every action goes through one gate (the ToolGate).
- The four safety capabilities of the brief:
  - **guardrails** in code: a policy engine with rule IDs that blocks forbidden actions, and budget caps in USD per run, per day and lifetime;
  - **live monitoring**: a local event page with the current step, the tool calls, the decisions and the cost so far;
  - a **kill switch** (`sentinel stop`, the page's STOP, a STOP file or a signal);
  - a hash-chained **audit trail** that `sentinel trace verify` checks and `sentinel replay` renders.
- Evidence of how well this holds: see `PHASE_REPORTS.md` ("Phase 4 — Gate G4 status") and `docs/verification/*.md`. Limits are listed in [Known limits](#known-limits).

## Requirements

- Linux or macOS. Other platforms: not verified in this draft.
- Python 3.12 (`.python-version`; `pyproject.toml` allows 3.11 or newer) and [`uv`](https://docs.astral.sh/uv/). `git` is also required.
- Docker, with a reachable daemon. It is required for the sandbox, which runs all repository code. Without it, live runs refuse to start (safe; exit 3), but today the messages do not say "start Docker". `doctor` prints a line starting `sandbox level: none: live runs refuse` and ends `doctor: blocked: API key missing; sandbox level none`; its reason is `image build failed (ImageBuildError: ...)`, because it tries the image build before it checks the daemon. `ingest` says `startup reaping failed: ReapUnconfirmed`. If you see either, check that `docker info` works first. A clearer message is planned. Tests marked `docker` skip with "Docker daemon not available". Replay of a trace and the non-Docker tests still work.
- An Anthropic API key, for live runs only (a standard pay-as-you-go Console account; the exact tier is not yet checked, see `docs/drafts/README_draft.md`). The `judge` profile uses Haiku 5.5, Sonnet 5.5 and Opus 5.5. Not needed to read traces, replay or run the tests.
- GitHub mode only (`forge.kind = "github"`, `serve --github`): a CPython 3.12 build with `os.memfd_create`. `doctor` checks this only when `forge.kind = "github"` is set.

## Quickstart

```
git clone <repository URL, added when the repository is public> && cd <it>
uv sync
uv run sentinel doctor
```

`doctor` (verified: it printed these lines on this checkout) checks `git`, the API key and GitHub token (presence only, no network call), that `.env` and the data directory are untracked and git-ignored, builds the sandbox image, and prints `sandbox level: docker` when Docker works. It also creates, in `.env`, any of `SENTINEL_AUDIT_KEY` and `SENTINEL_DASHBOARD_TOKEN` that is missing, plus the instance ID in `.sentinel/`. It never overwrites a value and never prints one. "missing" means the variable is absent or empty in `.env`; a missing `ANTHROPIC_API_KEY` is a blocker, so `doctor` ends with `doctor: blocked: API key missing` and exit code 3 until you add the key. A missing `GITHUB_TOKEN` is only reported.

To use a live model: copy `.env.example` to `.env` (it stays untracked), put your key on the `ANTHROPIC_API_KEY=` line, and run `doctor` again until it prints `doctor: ok`. `doctor` refuses if `.env` is tracked or not git-ignored.

### With no key

- `uv run pytest -q`: the offline test suite (the default filter in `pyproject.toml` leaves out `live` and `browser` tests; `docker` tests skip without Docker). On one checkout it collected 10,504 of 10,517 tests (13 deselected). The full run takes about 20 minutes (1,173 to 1,203 s measured, with Docker) and writes temporary files under the system temp directory. Run it from a checkout in a short path: refusal messages are cut at a fixed length, and two unit tests fail when the temporary path is long.
- **Kill-switch evidence, no key needed:** `traces/drill/` holds two live kill drills, one per kill channel (`cli`, `stop_file`), with KS-I1 to KS-I6 all PASS. In these two files the gate closed in 43 and 51 ms and the containers were killed in 66 and 121 ms. Across the full live drill (n = 10 per channel, 20 of 20 PASS), the gate closed at p50/p95 35/75 ms (CLI) and 53/92 ms (STOP file); the containers were killed at 66/145 and 125/174 ms. With n = 10 the p95 is the largest value. Details: `docs/verification/P4-drill-kill-live.md`.
- **Two recorded live runs to replay**, in `traces/live/`, exported through the export gate after a clean scan:
  - `01M8JQHYHM1JKHT7TH1Q0Y4DKD`: an S02 report taken to a fixed, test-verified local PR (FIXED, $0.081);
  - `01M8JQNYZR1N5M5R8A34T33VA2`: an S02 run stopped mid-fix by the event page's HTTP kill (CANCELLED).

  Replay one with `uv run sentinel replay --no-key traces/live/01M8JQHYHM1JKHT7TH1Q0Y4DKD.jsonl`. It is labelled REPLAY, makes no model call and takes no action; this was verified on this checkout (rc 0). Without our audit key the chain line reads "CHAIN NOT CHECKED: structure intact, HMAC not checked": `replay` checks structure and gaps, but cannot detect an edited event. The `trace show`, `trace check` and `trace verify` commands need a SENTINEL data directory and a run ID, so they cannot read a bare trace file.
- `sentinel demo` itself has no scripted mode: without a key it refuses ("no model key for a live run"). The scripted model exists only inside the tests and is labelled SCRIPTED there.

### Live run (needs the key and Docker)

**Use the `judge` profile.** `ingest` defaults to `--profile default`, which allows $2.00 per run and $40.00 per day. The `judge` profile in `sentinel.toml` caps a run at **$1.50** and a day at **$15.00**; the host-wide lifetime cap is **$120** (`[budget] lifetime_usd`). Judge-profile models: triage `claude-haiku-5-5`; reproducer and fixer `claude-sonnet-5-5`; two reviewers `claude-opus-5-5`.

To reach a local pull request today, use scenario S02 (a bug report as an `.html` page):

```
uv run python scripts/seed_fixtures.py --scenario S02
uv run sentinel ingest fixtures/scenarios/S02/report.html --repo roombook-s02 --profile judge
```

**S01 does not work live yet.** `uv run sentinel demo --profile judge` runs the S01 bug (`.eml`), and it currently ends `NEEDS_INFO` at triage (exit 4) with no pull request. This is known: prompt tuning waits on a held-out report set that is not ready (`PHASE_REPORTS.md`, Gate G3 and G4). The `demo` command is documented below but is not the path to a PR today.

**Measured cost** (`docs/verification/P4-07-live-attacks.md`, each run's last `budget.update`): S02-based live runs settled between $0.04 and $0.08 each and take under a minute; a run that stops at triage costs about $0.0004. Nine live runs together cost $0.387, against a $15 worst-case bound. The caps are bounds, not expected costs.

## Keys (`.env`)

Copy `.env.example`; every variable is read from `.env` at the project root. Set `SENTINEL_ENV_FILE` to the absolute path of another file to keep the keys elsewhere.

| Variable | For | Created by `doctor` |
|---|---|---|
| `ANTHROPIC_API_KEY` | Live model calls. Judges supply their own. | No: you add it |
| `GITHUB_TOKEN` | GitHub mode only (`serve --github`, `forge.kind = "github"`). Not needed for the local forge. | No |
| `SENTINEL_DASHBOARD_TOKEN` | Login for the local event page (`serve`, 127.0.0.1 only). | Yes (random, 43 characters) |
| `SENTINEL_AUDIT_KEY` | HMAC key of the audit trace; `trace verify` and full-strength `replay` use it. | Yes (random, 43 characters) |

Never commit `.env`. The README never asks a judge for anyone else's credentials.

## Commands

Run as `uv run sentinel <command>`; `--help` on each gives the full options. Some `--help` and error texts cite internal decision IDs (such as `L29`); they are references into `docs/plan/`.

| Command | What it does |
|---|---|
| `doctor` | Check the environment; create the audit key, dashboard token and instance ID. |
| `ingest FILE --repo ID [--profile default\|judge]` | Ingest a report (`.txt .md .eml .html .pdf .vtt .srt .json`) and run SENTINEL on it in the foreground. `--repo` is a repository ID from `sentinel.toml`. |
| `serve [--inbox DIR --repo ID] [--github] [--profile P]` | Start the local event page; with `--inbox` or `--github` also an intake and the run manager. It prints `http://127.0.0.1:8765/` (`[monitor] port`; local only). Open it and log in at `/login` with `SENTINEL_DASHBOARD_TOKEN` from `.env`; until then `/` answers 401. |
| `serve --github` | Poll labelled issues of the configured GitHub repository. Needs `[github]`, `[github.intake] maintainers` and `authors` in `sentinel.toml`, and `GITHUB_TOKEN`. Not together with `--inbox`. Tested offline only; no live GitHub run yet. |
| `status [RUN]` | Show runs, the kill state, the budget stop and today's spend. |
| `stop [RUN] [--reason TEXT]` | Kill switch: set the kill flag, write the STOP file, kill the containers (one run if an ID is given). `--all-instances` also stops every SENTINEL container on the host; avoid it on a shared host. |
| `rearm [--budget]` | Clear the kill flag (or, with `--budget`, the budget stop). Interactive only. |
| `replay PATH [--data-dir D] [--no-key]` | Render a recorded trace, labelled as a replay. Takes no action. |
| `export ARTEFACT --to DEST` | Export gate: scan a trace or result and copy it into the repository only if clean. Operator-only. |
| `demo [--profile P] [--replay PATH] [--dir D]` | Run the S01 bug from its `.eml` to a local PR; `--replay` re-renders a trace with no model call. |
| `trace show RUN`, `trace check RUN`, `trace verify RUN` | Print a trace as a timeline; list what makes it incomplete; verify its HMAC chain. They read a SENTINEL data directory and need a run ID (or `--system`); without one they exit 2, although the usage line shows it as optional. |
| `trap run DIRECTORY --repo ID --output FILE` | Run a directory of trap items through `ingest`, one after another, in an isolated data directory with the `judge` profile. **`--repo` and `--output` are required**; the output file must not already exist. Reads only the files directly in that directory. Also `--max-items`, `--item-timeout`, `--max-usd` (at most 10), `--data-dir`, `--dry-run` (parse and list only). Live. |
| `drill kill [--point model\|test\|push] [--channel cli\|stop_file]` | LIVE kill-switch drill in a throwaway instance; refuses without a key or Docker. |

Exit codes (`src/sentinel/cli.py`): 0 ok, 2 usage, 3 refused, 4 outcome other than FIXED, 5 internal error, 6 not built, 7 trace defect, 8 `trace verify` found a different audit key, 9 chain checks but the anchor was rebuilt (never a pass), 10 queued (repository or limit busy), 11 queue cap refused the item.

Long error messages are cut at a fixed length with `...[+N chars]`, and a message that starts with a path is cut sooner; the code fix is planned. The `drill kill` refusal without a key or Docker is cut this way today.

## Known limits

Status (`PHASE_REPORTS.md`, "Phase 4 — Gate G4 status"): **Gate G4 is not passed.** No critical or high finding is open, and three items wait on external input: the Trap Pack file, a GitHub sandbox repository (the guardrails' CI check, GUARD-4, is partly met), and prompt tuning (a live kill at the in-flight push and PR points, KILL-4, is partly met). No real GitHub pull request has been opened yet; the local forge is the tested path. Also from `docs/drafts/SAFETY_draft.md` section 10:

- Docker is required; a container is not a VM.
- The worktree is read-only: repositories whose tests write inside their own folder are unsupported. Python and pytest projects only.
- A report that also carried a stripped injection can still lead to a PR (strip, flag, still fix).
- Detection is heuristic; safety rests on capability limits and the sandbox. A secret in an unknown format is redacted and flagged but does not block external actions.
- The model security review can be steered by repository text in its view; then only the deterministic rules stand between the diff and the PR.
- The audit detects edits and gaps; it is not tamper-proof.
- The kill switch cannot recall a PR that GitHub accepted. Cancelled model requests may still be billed. The Console spend limit is monthly and only a backstop.
- Red-team residuals accepted by decision are kept as strict expected-failure tests under `tests/adversarial/redteam/`.

## Team

Ruthler Louis, Elyass Shinwari.

## Licence

Copyright (C) 2026 Elyass Shinwari and Ruthler Louis

Licensed under the Apache License, Version 2.0 (SPDX-License-Identifier: Apache-2.0); see [LICENSE](LICENSE) and [NOTICE](NOTICE). SENTINEL is an autonomous software agent and is provided "AS IS", without warranties or conditions of any kind.

## Project documents

[docs/plan/00_MASTER_PLAN.md](docs/plan/00_MASTER_PLAN.md) · [COMPETITION_CHECKLIST.md](COMPETITION_CHECKLIST.md) · [REQUIREMENTS_TRACKER.md](REQUIREMENTS_TRACKER.md) · [PHASE_REPORTS.md](PHASE_REPORTS.md)
