# Judge-setup notes, draft (input for P6-01, not README text)

> **Phase 3 dry run on a developer machine, n = 1.** This is not the P6-03 cold-start measurement (05 §10).
> - The machine already had a warm uv cache and the sandbox image in its Docker cache.
> - Other sessions were active on the host.
> - Verified commit: `0ae4975e861e5a6b3050e82501bb7ab1fe22560b`. Source: P3-11 part 1, E2E-13 (`docs/verification/P3-11_e2e_report.md`).
> - Only the **no-key branch** was run. The live commands of E2E-06 and E2E-07 have not run yet, so the live path below is marked NOT RUN.
> - These notes contain no cost figure, no credential and no timing that was not measured.

## 1. What this draft is built from

| Source | Status |
|---|---|
| E2E-13 dry run: a fresh clone outside the repository, no `.env` copied, `SENTINEL_ENV_FILE` unset | **Run** (2026-11-28, 06:22–06:33 UTC) |
| E2E-06 (live `ingest --profile judge` of S01–S04) and E2E-07 (S06) | **NOT RUN** in this part. They need the final prompts (P3-08) and a key |
| `uv run sentinel --help` and `uv run sentinel trace --help` at the verified commit | **Run** |

## 2. Prerequisites

- **uv, git and Docker.** Docker is required to execute any code (D13). Without Docker, live runs refuse (03 §17).
- Versions seen on the dry-run machine: CPython 3.12.16 (chosen by uv), git 2.53.0 (as `doctor` printed it) and Docker 29.1.3. These are what was present, not minimum versions.
- No GitHub account and no GitHub token. Judges use the local forge and are never asked for credentials (D9; RT R-18). `doctor` prints `GITHUB_TOKEN: missing` and does not block on it (observed).

## 3. Keys and tier

- **`ANTHROPIC_API_KEY`, on a standard pay-as-you-go tier, for live runs only** (RT R-08, R-18; 02 §11).
  - `config.py` reads secrets from `.env` at the project root (03 §11).
  - Live runs were **not exercised** in this dry run.
- **`SENTINEL_AUDIT_KEY` and `SENTINEL_DASHBOARD_TOKEN` are written by `doctor`.** Observed:
  - `doctor` printed `SENTINEL_AUDIT_KEY: generated`, `SENTINEL_DASHBOARD_TOKEN: generated` and `instance ID: created`;
  - the clone had no `.env` before `doctor` and had one after it.
  - The judge copies no `.env` and makes up no value.

## 4. Steps that were run (no-key branch)

Timing method: `date -u` before and after each step. Elapsed time is the difference of `date +%s.%N`, which is wall clock, so sub-second values are approximate. n = 1.

| # | Command (in the clone) | Measured | Exit | What it showed |
|---|---|---|---|---|
| 1 | `git clone …` | not timed | 0 | The dry run cloned the local repository at the verified commit. The judge's clone from GitHub was **not run** |
| 2 | `uv sync` | 0.2 s (warm uv cache) | 0 | Created `.venv` and installed 42 packages |
| 3 | `uv run sentinel doctor` | 3.1 s (sandbox image already cached) | 3 | `ANTHROPIC_API_KEY: key missing`, `sandbox level: docker`, `doctor: blocked: API key missing` |
| 4 | `uv run pytest -q -rs` | 534.3 s (pytest's own figure: 532.16 s) | 0 | `7180 passed, 3 skipped, 11 deselected`. Every skip prints its reason. The 11 deselected are the `live` and `browser` tests, which are off by default |
| 5 | `uv run sentinel replay <trace.jsonl>` | 0.4 s | 1 | `=== REPLAY of a recorded trace: no action is being taken ===` at the start, every 20 events and the end, plus `provenance: SCRIPTED …`. Exit 1 because the trace was recorded under a different audit key: `chain: FAILED …` (report F2) |
| 6 | `uv run sentinel demo --replay <trace.jsonl>` | 0.3 s | 1 | The same render, framed by `REPLAY (demo): a recorded trace is re-rendered; no model was called and no new run happened` |
| 7 | `uv run sentinel demo` (no key) | 0.3 s | 3 | `no model key for a live run: run \`uv run sentinel doctor\`, or use \`sentinel demo --replay <trace>\` (no key needed)` |

Notes for P6-01:
- **No trace ships for the no-key path yet.** 02 §11 plans `replay traces/<run>.jsonl`, but there is no `traces/` directory at the verified commit (report F3). The dry run replayed a scripted trace it had made itself; that trace is labelled SCRIPTED on screen.
- **Replaying a trace from another machine prints `chain: FAILED`** after the judge's own `doctor` has generated a fresh audit key (report F2). The README should not promise a verified chain for a shipped trace until its owner settles this.
- **`doctor` prints a host-wide lifetime spend line** against the lifetime cap. The record lives outside the clone (`$XDG_STATE_HOME/sentinel`, 14 L194), so a fresh clone on a machine that has run SENTINEL before shows that machine's total. On a new machine the record does not exist and counts as zero (`read_lifetime_total`).
- **The no-key `demo` leaves an empty `sentinel-demo-*` directory** (holding a copy of `sentinel.toml`) in the system temporary directory (report F6).

## 5. Commands that exist at the verified commit

`uv run sentinel --help` lists: `doctor`, `ingest`, `serve`, `status`, `stop`, `rearm`, `replay`, `demo`, `trace` and `trap`.
- `uv run sentinel trace --help` lists `show` and `verify`.
- Not present:
  - `drill`: `Error: No such command 'drill'`. `drill kill` is P4-02's.
  - `trace stats`, the L-F16 extractor (P3-08).

## 6. Live path (key present): NOT RUN in this part

- `sentinel demo` (P3-15, merged in the verified commit) is the planned judges' path.
  - It runs the S01 bug from its `.eml` in a fresh data directory each time (L-G1).
  - It ends at a local-forge PR, and it has the labelled `--replay` mode shown above.
  - Its live mode, and `ingest --profile judge`, `serve`, `trace show`, `trace verify` and `stop` on a live run, were **not run** here.
  - Their exact command lines and timings go here from E2E-06 and E2E-07 when those run.
- **After a kill drill, use a fresh data directory** (L-G2). `demo` already defaults to a fresh temporary directory: its `--dir` option help reads "A new or empty demo directory (default: a fresh temporary one)".
- **The run-start guard was observed in the verifier's scripted harness** (not the judge path): a run with no recorded sandbox image ended at QUEUED with `POL-23`, "no Docker sandbox: sandbox image missing: no valid image ID recorded (run doctor)".

## 7. The `judge` profile, as configured

These are **caps, not costs** (L44), from `sentinel.toml` at the verified commit.

**Caps:**
- per run: 1.50 USD;
- per day: 15.00 USD;
- host-wide lifetime: 120 USD (`[budget] lifetime_usd`; a lower value is accepted, a higher one fails to load).

**Models per role:**

| Role | Model | Fallback | Effort | max_tokens |
|---|---|---|---|---|
| triage | `claude-haiku-5-5` | `claude-sonnet-5-5` | low | 4096 |
| reproducer | `claude-sonnet-5-5` | `claude-opus-5-5` | medium | 8192 |
| fixer | `claude-sonnet-5-5` | `claude-opus-5-5` | medium | 8192 |
| v6a | `claude-opus-5-5` | `claude-sonnet-5-5` | medium | 6144 |
| v6b | `claude-opus-5-5` | `claude-sonnet-5-5` | low | 2048 |

Every role has a per-attempt timeout of 600 s.

**Cost:** measured in Phase 5 (P5-01) and then stated. There is no figure here (02 §11; RT R-17).

## 8. The no-Docker path

Docker was present on the dry-run machine, so this path was **not exercised**. The plan for it (02 §11; 03 §17):
- live runs refuse with a clear ERROR, and `doctor` says why;
- the Docker-marked tests skip with the printed reason "Docker daemon not available" (the `docker` marker text in `pyproject.toml`);
- the labelled replay still works.

## 9. Not built yet, or not run here

- `drill kill` (P4-02): not built.
- `trap run` (P3-13): built and listed by `--help`, but not run here. The Trap Pack smoke run, P3-10, waits for the Trap Pack file.
- The ADV-03 browser test (`-m browser`) fails at the verified commit (report F1). The live event page's browser check is therefore not shown to judges as passing.

## 10. v1 limits that matter to a judge (03 §17)

- Python and pytest projects only. Nothing is installed at run time.
- Repositories whose tests write inside their own folder are unsupported: the worktree is mounted read-only.
- Docker is required to execute code. A container is not a VM; a kernel or Docker-engine escape is out of scope.
- `edit_source` cannot create files, so a fix that needs a new module cannot be proposed.
- An IN_DOUBT side effect is reported, not reconciled automatically.
- The audit detects edits and gaps. Someone with the HMAC key and write access to every local anchor could rewrite a run.
