# P6-04 secret and private-data scan (early run)

Scanned commit: `060e4afa9444466b6942f9006930c26207315515` (main, and the base of branch `p1/P6-04`).
Run at 2026-11-29 01:49 to 01:52 UTC. Only counts, file paths and masked context are recorded here. No matched value was printed or saved. `.env` was never opened.

## 1. Commands and results

| Check | Command | Result |
|---|---|---|
| Git history, local refs | `gitleaks git --redact --no-banner --log-opts="--all" .` | 441 commits scanned, no leaks, exit 0 |
| Working tree | `gitleaks dir --redact --no-banner .` | about 10.4 MB scanned, no leaks, exit 0 |
| `.env` in history | `git log --all --oneline -- .env` | no output (0 commits) |
| `.env` tracked | `git ls-files --error-unmatch .env` | `pathspec '.env' did not match`, exit 1 (expected) |
| Tracked files | `git ls-files` | 750 files |

Scope note: `--all` covers every local ref, including any remote-tracking refs already present. This agent did not fetch `origin`. The lead should run the same `gitleaks git` after `git fetch origin --prune` to cover every ref on `origin` (L-L40).

## 2. Private-data scan (over `git ls-files`, counts and paths only)

Each hit was classified from its masked context. Every matched value was replaced by a placeholder before reading.

| Category | Files with hits | Lines | Classification |
|---|---|---|---|
| `/home/` | 13 | 23 | Mostly expected: the container HOME constant `/home/<user>` in `sandbox/layout.py`, the Dockerfile, its tests and the planning docs that quote it. Needs review: see 3.1. |
| `/Users/` | 0 | 0 | none |
| `/tmp/claude-` | 5 | 6 | Needs review: see 3.2. |
| e-mail regex | 59 | 146 | Expected: all real-looking domains are `example.org`, `example.com`, `example.invalid` or the `.example` TLD (reserved, RFC 2606), in fixtures, tests and docs. False positives: Python decorator syntax (`\n\n\@pytest.mark`), `prompts/...@1.md`, and `https://<user>@github.com` in askpass code and tests. Needs review: see 3.3. |
| `discord` | 17 | 30 | Expected: the platform name in planning and status docs ("on Discord", "Discord channel"), and the deny-list entry `"discord"` in `policy/no_messages.py` and two tests. No user handle found. The server name in `docs/PERSON2_STATUS.md` (line 156) is an organiser community name, not a personal handle. |
| Provider-token prefixes (`sk-ant-`, `ghp_`, `github_pat_`, `xox[baprs]-`, `AKIA`) | 11 | 14 | Expected: regex definitions in `policy/redactor.py`, `report/sanitiser.py`, and tests that build fakes at runtime; grep commands and prose in docs (`.env` mentioned by name only). None is a token. |
| Entropy (40+ base64-like run, shape directories) | 45 files in `traces/`, `trap_pack/`, `docs/`, `fixtures/`, `PHASE_REPORTS.md` | | Expected: SHA-256 digests (`fixtures/MANIFEST.sha256`, hex only), commit hashes, file names. Three runs with mixed case and digits were checked by hand and are identifiers: a scenario reference file name, a branch name, and a session path. None is a credential. |
| GitHub login `ElyassShinwari` | 3 | 3 | Needs review: see 3.4. |
| GitHub login `marta-lindqvist` | 1 | 1 | Needs review: see 3.5. |
| `octocat` | 5 | 17 | Expected: GitHub's documentation account, used in test payloads. |

Scope limits: the e-mail and discord checks used a line-level exclusion, so a line that mixes a reserved domain with a real one would be hidden by it. The `traces/` directory has no private-data hits.

## 3. Needs review (for the lead; not fixed here because they are outside this brief's Owns list)

3.1 Host paths under `/home/<user>` (the user's real home directory, not the container path):
- `docs/reviews/P2-12b_pass1_A_sandbox_review.md` lines 112, 135 and 178 (lock path, and a probe line that lists `WRITABLE /home/...`)
- `docs/reviews/P2-12b_pass1_B_sandbox_hostgit_review.md` line 120
- `docs/reviews/P2-12b_pass2_D_tools_forge_cli_review.md` line 190

Suggested fix: replace with `~` or `<host-home>`.

3.2 Session scratch paths `/tmp/claude-<session>` (session ID in a path):
- `docs/reviews/P2-02R_contract_review.md` lines 6 and 344 (two hits)
- `docs/reviews/P2-12_reviewer2_llm_policy_kill_review.md` line 9
- `docs/reviews/P2-12b_pass2_C_audit_monitor_review.md` line 8
- `docs/reviews/P4-07_rec_results.md` line 148
- `docs/verification/P3-11_e2e_report.md` line 476

Suggested fix: write `<scratch>` in place of the path.

3.3 E-mail-shaped strings that are not example addresses: only `HANDOFF_RUTHLER.md` line 126 (`git@github.com:` SSH remote). It is covered by 3.4.

3.4 Owner's GitHub login `ElyassShinwari` in `HANDOFF_RUTHLER.md` line 126, `PHASE_REPORTS.md` (1 hit) and `docs/plan/13_PHASE2_KICKOFF.md` (1 hit). This is the repository owner's public login, which the repository URL already reveals. The user decides whether it stays in documents before the repository goes public.

3.5 Login-shaped name `marta-lindqvist` in `docs/reviews/P4-07_act_results.md`. It is quoted inside a hostile-input test payload. Check that it is not a real person's account. If it is not, it can stay. If it is, the user decides.

## 4. `.gitignore` changes

Before, the file covered `.env`, `.env.*` (with `!.env.example`), `.sentinel/`, virtual environments, caches, coverage, build output, local Claude state and `.DS_Store`. It had no SQLite, log, recording or screenshot rules.

Added (one block, after `.DS_Store`):
- SQLite: `*.db`, `*.db-wal`, `*.db-shm`, `*.db-journal`, `*.sqlite`, `*.sqlite3`, `*.sqlite3-wal`, `*.sqlite3-shm`, `*.sqlite3-journal`
- logs, recordings, screenshots: `*.log`, `logs/`, `recordings/`, `screenshots/`, `*.mp4`, `*.webm`, `*.mov`

Checks:
- `git check-ignore -v` matches each new pattern, and `.env`, `.env.local`, `.sentinel/x` are ignored.
- `.env.example`, `traces/x.jsonl` and `docs/reviews/x.md` are not ignored.
- `git ls-files -ci --exclude-standard` prints nothing, so no tracked file matches an ignore rule.
- Before the change, `git ls-files` also had no tracked file matching the new patterns (checked with a grep of the tracked list).

## 5. `.env.example` changes

The code reads these names from `.env`: `ANTHROPIC_API_KEY`, `GITHUB_TOKEN`, `SENTINEL_DASHBOARD_TOKEN`, `SENTINEL_AUDIT_KEY` (`src/sentinel/config.py`, `_SECRET_KEYS`). Before, the file had the four lines with empty values and no comments.

Added: a one-line comment for each key, and a commented `# SENTINEL_ENV_FILE=` line.

Interpretation (INC-003): `SENTINEL_ENV_FILE` is read from the process environment (`config.py` `ENV_FILE_VARIABLE`), not from `.env`. It is commented out because an empty value raises a `ConfigError`. The system variables the code also reads (`HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME`, `DOCKER_HOST`, `PATH`, `GIT_CONFIG_NOSYSTEM`) are not listed, since they are OS settings and not SENTINEL configuration. Internal values (`SENTINEL_ASKPASS_FD`, set by SENTINEL for the askpass helper) are not user variables. Variables that the Anthropic SDK reads by itself (`ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_PROFILE`, `ANTHROPIC_CUSTOM_HEADERS`) are ignored by design (L34) and are not listed.

No value in `.env.example` looks like a credential. All four values are empty.

## 6. Not done here

- The exact-value scan (L-L27) is the lead's script and was not run.
- `sentinel doctor` was not run, because it reads `.env`.
- The test suite was not run. The changes are `.gitignore`, `.env.example` and this report; no code changed, and no test reads the repository's `.gitignore` or `.env.example`.
- No push. The lead re-runs the scans after the last merge (P6-04 repeat rule).

## 4. Lead's follow-up (2026-11-29, 01:40–02:10 UTC)

- **Exact-value scan (L-L27)**, by the lead's reviewed script `scripts/exact_value_scan.py`, at `088145a`. The script was reviewed by a read-only agent first (SAFE TO RUN), and its five coverage fixes were applied before the run: multi-line values, `-m --no-textconv --no-ext-diff`, `interpolate=False`, and no unusual name printed.
  - `ANTHROPIC_API_KEY`: 0, `SENTINEL_AUDIT_KEY`: 0, `SENTINEL_DASHBOARD_TOKEN`: 0. Exit 0.
  - Searched: the history of every ref, plus the tracked tree.
- **3.1, host paths:** replaced with `~/.cache/…` or `<repo>`, in the three P2-12b reviews.
- **3.2, session scratch paths:** replaced with `<session scratchpad>`, `<session folder>` or `<session root>`, in the five documents.
- **3.4, `ElyassShinwari`:** expected. It is the repository owner's public GitHub login, already in the remote URL.
- **3.5, `marta-lindqvist`:** replaced with `example-maintainer` in the red team's L-ACT-3 text. It was a fictional name, but it could be a real login.
- **Two live traces added** through POL-27, at `traces/live/` (L-L34).
  - Their `manager.queued` `idempotency_key`, a SHA-256 of the public S02 report that the gate masks itself (L247), is gitleaks' generic-api-key false positive. It is recorded in `.gitleaksignore` with the exact fingerprints, in both the git and the dir form.
  - Results: `gitleaks git --redact --log-opts="--all" .` rc 0.
  - A plain `gitleaks dir .` on the lead's machine still lists the untracked, ignored `.env` and the `.sentinel/` data directories of local worktrees. None of them is tracked (`git ls-files`).
- **Still open, P6-04's repeat rule:** re-run every scan after the last merge, before P6-09.
- **Correction (2026-11-29, 03:10 UTC): the two traces were withdrawn before any push.**
  - The `.gitleaksignore` entries above broke red-team test REC-4.26, which by design allows no ignore entry under `traces/`. They also show a real gap: the POL-27 gate masks `idempotency_key` before its gitleaks pass, while CI scans the raw file.
  - The two local commits were dropped from the unpushed history with a non-interactive rebase. No force-push was needed, a backup branch was kept until the result was checked, and no ref holds them now.
  - Root-cause fix: P5-06c. A FIXED live trace follows after it.
  - `gitleaks git --redact --log-opts="--all" .` rc 0 and REC-4.26 passes, on main `8c2c0d7`.
