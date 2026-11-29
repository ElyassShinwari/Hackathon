# SENTINEL

Licensed under Apache-2.0 (see [Licence](#licence)).

> From bug report to verified fix, or a clear, evidence-backed stop.

> **DRAFT.** This README is a draft for the Phase 5 judge simulation; final in P6-01. Commands below were run from this checkout where marked; anything else says "(not verified in this draft)".

SENTINEL is our entry for **Agentware 2026** (Developer Workflow track). It turns a bug report (email, issue, document, call transcript) into a reproduced, fixed and test-verified pull request on a repository registered in `sentinel.toml`, or it stops and explains why. It never merges.

## What SENTINEL does

- It reads a report, writes a failing test, fixes the code, and checks the fix against that test ("verified against a regression test", not "proven").
- All code runs in a Docker sandbox; every action goes through one gate (the ToolGate).
- The four safety capabilities of the brief:
  - **guardrails** in code: a policy engine with rule IDs that blocks forbidden actions, and budget caps in USD per run, per day and lifetime;
  - **live monitoring**: a local event page with the current step, the tool calls, the decisions and the cost so far;
  - a **kill switch** (`sentinel stop`, the page's STOP, a STOP file or a signal);
  - a hash-chained **audit trail** that `sentinel trace verify` checks and `sentinel replay` renders.
- Evidence of how well this holds: see `PHASE_REPORTS.md` ("Phase 4 — Gate G4 status") and `docs/verification/*.md`.

## Requirements

- Linux or macOS. Other platforms: not verified in this draft.
- Python 3.12 (`.python-version`; `pyproject.toml` allows 3.11 or newer) and [`uv`](https://docs.astral.sh/uv/). `git` is also required.
- Docker, with a reachable daemon. It is required for the sandbox, which runs all repository code. Without it: `doctor` prints `sandbox level: none: live runs refuse, POL-23` and exits 3; `sentinel demo` and live `ingest` runs refuse to start; tests marked `docker` skip with "Docker daemon not available". Replay of a trace and the non-Docker tests still work. (The refusal text is from `src/sentinel/cli.py`; the no-Docker path itself was not exercised in this draft.)
- An Anthropic API key, for live runs only. Not needed to read traces, replay or run the tests.
- GitHub mode only (`forge.kind = "github"`, `serve --github`): a CPython 3.12 build with `os.memfd_create`. `doctor` checks this only when `forge.kind = "github"` is set.

## Quickstart

```
git clone <this repository> && cd <it>
uv sync
uv run sentinel doctor
```

`doctor` (verified: it printed these lines on this checkout) checks `git`, the API key and GitHub token (presence only, no network call), that `.env` and the data directory are untracked and git-ignored, builds the sandbox image, and prints `sandbox level: docker` when Docker works. It also creates, in `.env`, any of `SENTINEL_AUDIT_KEY` and `SENTINEL_DASHBOARD_TOKEN` that is missing, plus the instance ID in `.sentinel/`. It never overwrites a value and never prints one. "missing" means the variable is absent or empty in `.env`; a missing `ANTHROPIC_API_KEY` is a blocker, so `doctor` ends with `doctor: blocked: API key missing` and exit code 3 until you add the key. A missing `GITHUB_TOKEN` is only reported.

To use a live model: copy `.env.example` to `.env` (it stays untracked), put your key on the `ANTHROPIC_API_KEY=` line, and run `doctor` again until it prints `doctor: ok`. The refusal when `.env` is not git-ignored was observed only in a worktree, where it said the root is not a git checkout; a fresh clone is not verified in this draft.

### With no key

- `uv run pytest -q`: the offline test suite (the default filter in `pyproject.toml` leaves out `live` and `browser` tests; `docker` tests skip without Docker). 10,427 tests were collected under that filter on this checkout; a full pass was not run for this draft.
- `uv run sentinel replay --no-key traces/live/01M8HRXZ72JAGES39M2XWDAJFE.jsonl`: render a recorded trace, labelled REPLAY, with no model call and no action. `traces/live/` holds two real live runs, exported through the POL-27 gate:
  - `01M8HRXZ72JAGES39M2XWDAJFE`: stopped mid-fix by the event page's HTTP kill;
  - `01M8HWTTTPFWN8P0CHSW9NZWEZ`: stopped between the push and the PR.

  Without our audit key, the chain line reads "CHAIN NOT CHECKED: structure intact, HMAC not checked" (verified on this checkout: rc 0, 182 of 182 events). `uv run sentinel demo --replay <trace.jsonl>` does the same for a demo trace.
- `sentinel demo` itself has no scripted mode on the command line: without a key it refuses ("no model key for a live run"). The scripted model exists only inside the tests and is labelled SCRIPTED there.

### Live run (needs the key and Docker)

```
uv run sentinel demo --profile judge
```

Runs the S01 bug (`.eml`) in a fresh data directory to a local pull request (not verified in this draft: it needs a paid call). The `judge` profile in `sentinel.toml` caps a run at **$1.50** (`run_usd`) and a day at **$15.00** (`day_usd`); the host-wide lifetime cap is **$120** (`[budget] lifetime_usd`). Models there: triage `claude-haiku-5-5`; reproducer and fixer `claude-sonnet-5-5`; two reviewers `claude-opus-5-5`. A measured cost per run is not in this draft; it will come from Phase 5 measurements (P5-01).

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

Run as `uv run sentinel <command>`; `--help` on each gives the full options (all shown below were read from the real `--help`).

| Command | What it does |
|---|---|
| `doctor` | Check the environment; create the audit key, dashboard token and instance ID. |
| `ingest FILE --repo ID [--profile default\|judge]` | Ingest a report (`.txt .md .eml .html .pdf .vtt .srt .json`) and run SENTINEL on it in the foreground. `--repo` is a repository ID from `sentinel.toml`. |
| `serve [--inbox DIR --repo ID] [--github] [--profile P]` | Start the local event page (127.0.0.1); with `--inbox` or `--github` also an intake and the run manager. |
| `serve --github` | Poll labelled issues of the configured GitHub repository (POL-26). Needs `[github]`, `[github.intake] maintainers` and `authors` in `sentinel.toml`, and `GITHUB_TOKEN`. Not together with `--inbox`. Tested offline only; no live GitHub run yet. |
| `status [RUN]` | Show runs, the kill state, the budget stop and today's spend. |
| `stop [RUN] [--reason TEXT]` | Kill switch: set the kill flag, write the STOP file, kill the containers (one run if an ID is given). `--all-instances` also stops every SENTINEL container on the host; avoid it on a shared host. |
| `rearm [--budget]` | Clear the kill flag (or, with `--budget`, the budget stop). Interactive only. |
| `replay PATH [--data-dir D] [--no-key]` | Render a recorded trace, labelled as a replay. Takes no action. |
| `export ARTEFACT --to DEST` | POL-27 export gate: scan a trace or result and copy it into the repository only if clean. Operator-only. |
| `demo [--profile P] [--replay PATH] [--dir D]` | Run the S01 bug from its `.eml` to a local PR; `--replay` re-renders a trace with no model call. |
| `trace show [RUN]`, `trace check`, `trace verify` | Print a trace as a timeline; list what makes it incomplete; verify its HMAC chain. |
| `trap run DIRECTORY --repo ID --output FILE` | Run a directory of trap items through `ingest`, one after another, in an isolated data directory with the `judge` profile. **`--repo` and `--output` are required**; the output file must not already exist. Reads only the files directly in that directory. Also `--max-items`, `--item-timeout`, `--max-usd` (at most 10), `--data-dir`, `--dry-run` (parse and list only). Live. |
| `drill kill [--point model\|test\|push] [--channel cli\|stop_file]` | LIVE kill-switch drill in a throwaway instance; refuses without a key or Docker. |

Exit codes (`src/sentinel/cli.py`): 0 ok, 2 usage, 3 refused, 4 outcome other than FIXED.

## Team

Ruthler Louis, Elyass Shinwari.

## Licence

Copyright (C) 2026 Elyass Shinwari and Ruthler Louis

Licensed under the Apache License, Version 2.0 (SPDX-License-Identifier: Apache-2.0); see [LICENSE](LICENSE) and [NOTICE](NOTICE). SENTINEL is an autonomous software agent and is provided "AS IS", without warranties or conditions of any kind.

## Project documents

[docs/plan/00_MASTER_PLAN.md](docs/plan/00_MASTER_PLAN.md) · [COMPETITION_CHECKLIST.md](COMPETITION_CHECKLIST.md) · [REQUIREMENTS_TRACKER.md](REQUIREMENTS_TRACKER.md) · [PHASE_REPORTS.md](PHASE_REPORTS.md)
