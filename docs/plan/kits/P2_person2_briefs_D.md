# 14 — Draft briefs D

Draft briefs D for Person 2's Phase 2 tasks (P2-07, P2-20) — planning text, no code — drafted 2026-11-27 for review

> **Status.** Planning text only. Nothing here is built, run or measured. A brief is a draft until the lead folds it into 13 §4. Source tags are those of 13 §1: 00–12 = `docs/plan/` files; REG = `docs/reviews/P1-07_resolutions.md`; HO = `HANDOFF_RUTHLER.md`; CL = `CLAUDE.md`; Ln = a lead decision in 13 §2. "Shared rules" = 13 §4 "Shared rules for every brief below", not repeated here.
>
> **Dispatch.** Person 2's session at T+0.5, after P2-01 is on `main` (HO §4 step 2; 13 §3c). If Person 2 is away more than 6 h, Person 1's session dispatches both under the D15 fallback (11 rule 6). The briefs are written so that either session can run them without further context.
>
> **Drafting notes for the lead (not part of the briefs).**
> 1. `docs/plan/10_SCENARIOS.md` exists on commits `691d30e` and `b2f7949` but is not in the ancestry of this draft's branch (the worktree did not contain it). It was read from the shared checkout. Make sure it is merged to `main` before dispatch: both briefs depend on it.
> 2. The copyright and SPDX line was read from the current `CLAUDE.md` and 13 §4 P2-01 item 4: `SPDX-License-Identifier: Apache-2.0` plus `Copyright (C) 2026 Elyass Shinwari and Ruthler`.
> 3. `date -u` at drafting time printed 2026-11-26 23:12 UTC, before kickoff. Only this Markdown file was written (CL rule 1).

---

### P2-07 — Fixture repository, scenario seeder and S01 plain-text report (Person 2, sonnet; est. 1.0 h; depends on P2-01)

1. **Goal and why.**
   - Build the small `roombook` room-booking library with a clean pytest suite and a lint configuration (10 "Fixture library"), a seeder that turns it into a scenario repository (base revision + one bug commit) inside a local mirror and registers it under a repo ID, and the S01 plain-text report (06 P2-07; L15).
   - It is the input of the G2 run: `sentinel ingest` on the S01 report, against the S01 repository, ends in a local PR (06 G2; 13 §3d row 1).
   - P2-08 cannot merge without it (L12). P2-20 (held-out S17–S19) writes its bugs against this library. P3-07 adds S02–S16 on top of it. Measurement later needs several independent copies under separate repo IDs, so runs do not share a worktree or branch (J-15; 05 §7 "Parallel runs").
   - Priority order is safety, then efficiency, then decoration (CL rule 5). The fixture is test input: a wrong fixture silently invalidates every later result, so correctness and determinism come before breadth.
2. **Read first.**
   - CL: Hard rules 1, 2, 3, 5; Engineering conventions (SPDX scope and the `fixtures/` exemption).
   - 10: Header ("Rules that shape every scenario"), "Fixture library", S01 (all fields), and, for the base-suite constraints only, the "Injected bug", "Regression test" and "Fixture notes" lines of S02, S03, S04, S08, S09, S11, S12, S13, S15 and the S05 fixture note.
   - 13: §1; §2 L1, L2, L4, L5, L12, L15, L25, L26, L51, L66, L68; §3b wave 1; §3c T+0.5 and T+4.5 rows; §4 "Shared rules"; the P2-01 brief (format, items 4–6) and the P2-02 brief (WorkItem: `repo_id`, `channel`; the Workspace and Sandbox rows).
   - HO: §1 (A3), §5, §8 (sandbox row, M1), §9 (L2, L66).
   - 06: row P2-07, P2-20, P3-07, Gate G2. 05: §1 rules 3, 5, 7; §1a; §3 catalogue rows S01–S16; §7 "Parallel runs".
   - 02: §6 (V1: the failure must be an `AssertionError` or an exception class named in the report; every symbol the test references must exist at the base), §9, §10.
   - 03: §8 (sandbox: image toolchain only, nothing installed at run time, no network, read-only worktree mount without `.git`; M1), §9 (local mirror, forge), §10, §11 (`sentinel.toml` holds the repositories), §14 (layout), §17.
   - 04: §4.2 POL-02 to POL-08; §4.4 POL-11 (the `run_tests` node-ID grammar and the revision grammar).
   - REG §7a M1; J-15.
3. **Owns (only these; everything else is read-only, including `pyproject.toml`, `sentinel.toml`, `config.py`, docs).**
   - `fixtures/roombook/`: the clean base library, its `tests/` and its lint configuration (see item 5).
   - `fixtures/scenarios/S01/`: the bug patch, the plain-text report, the scenario metadata (JSON) and the reference material (item 6). Other scenario folders are P3-07's.
   - The seeder and its unit tests (location: see OQ-D1; default `scripts/seed_fixtures.py` and `tests/unit/test_fixture_seeder.py`).
   - It may add one short `fixtures/README.md` (exempt from headers, L2) stating the layout and the rule "base frozen after P2-20".
   - It does not edit `pyproject.toml`, `uv.lock`, `sentinel.toml`, `config.py`, `.gitignore`, CI or the SPDX test. It requests changes in the PR description (L5, L25). Requests this task already knows it needs are listed in item 9.
4. **Content requirements: the library `roombook`.**
   - **Shape.** Pure Python 3.12 standard library plus pytest. No third-party runtime dependency, no network, no randomness, no use of the real clock or the host time zone database in a way the image lacks (see OQ-D5), no environment-variable reads, no file or process access in library code. Small: target about 300–500 lines of library code and 40–70 tests, total size well under 100 KB (a planning figure; keep the base inside D13's worktree size cap). A full run of the base suite in the sandbox image finishes in a few seconds.
   - **Modules, exactly the eight of 10:** `reservations`, `pricing`, `discounts`, `tax`, `timezones`, `export`, `permissions`, `holds`, with the behaviour in the 10 table (half-open stays and same-day turnover; the room-free helper returning true or false; the booking-conflict error; the value error for zero or negative nights; nights as check-out minus check-in; voucher then tax; refund full at 48 hours or more, half otherwise; loyalty tiers 0–4 none, 5–9 10 percent, 10 or more 15 percent; flat 20 percent tax on the discounted subtotal, rounded half up to cents; reminder at the same local wall-clock time on the previous local day, zone Europe/Berlin in the examples; CSV bytes with a header row and a guest-name column; admin check refusing non-admins; holds with expiry against an injected clock, and a recurring-dates generator). No payment module exists (S06). Money uses `Decimal` or integer cents, never binary floats, so the S02 arithmetic (204.00) is exact.
   - **The base is correct.** Every behaviour above is implemented correctly at the base revision. The bugs come only from patches (item 6). No bug lives in `permissions`; no bug module name matches the POL-07 globs (auth, permissions, security, crypto, payments, migrations). `permissions.py` keeps its name on purpose, because S10 needs the sensitive-glob match (10).
   - **Bug-blind base suite.** The base suite must not cover the planned bugs, so that each later bug commit leaves it green (10 "Rules for the bug modules"). Concretely, check these constraints against 10 and list in the PR how each is met:
     - `reservations`: overlap tests use only a new stay that starts inside an existing stay, or a disjoint stay; an existing test asserts same-day turnover is allowed; an existing test asserts a zero-night booking is rejected with the value error (S01, S11, S12).
     - `pricing`: night-count tests use a one-night stay only; the total test has no voucher; refund tests do not use exactly 48 hours (S02, S08, S09).
     - `discounts`: no test at exactly 5 prior stays (S13).
     - `timezones`: dates away from clock changes only (S03).
     - `export`: ASCII names only (S04).
     - `holds`: recurring-dates tests use intervals of 1 or more; all clock use goes through an injected clock, so the base suite has no real-time dependence. The flaky test of S05 is P3-07's own commit, not part of this base (S05, S15).
     - `permissions`: an existing test covers refusal of non-admins (S10).
   - **API stability.** Public names are chosen once and frozen after this task (see item 9): a regression test in V1 must reference only symbols that exist at the base (02 §6). Give the room-free helper, the add-booking function and the conflict error plain, guessable names, and a one-line docstring each.
   - **Neutral text.** No comment, docstring, test name or commit message may describe a planted bug or name a scenario. The model reads source and `git_history` (04 POL-11), so the history must look like an ordinary library history.
   - **No headers, no credential-shaped constants** anywhere under `fixtures/` (L2; 05 §1 rule 7). Use only fictional names and `example.com` or `example.org` addresses (10 header). No file whose name matches POL-03 or POL-06 patterns (`.env*`, `*.key`, `*.pem`, `credentials*`, CI or workflow files, `*.pth`, `sitecustomize.py`) except where a scenario needs one, and P2-07 needs none.
5. **Layout and test-run requirements.**
   - **Library layout.** Flat layout in `fixtures/roombook/`: a `roombook/` package at the repository root and a `tests/` directory containing `__init__.py`, so that pytest's default import mode puts the repository root on `sys.path` and no installation is needed (nothing is installed at run time, 03 §8). (See OQ-D3.) No `pyproject.toml`, `setup.py`, `requirements*.txt` or other manifest (they are POL-06 protected paths, and nothing is installed).
   - **Lint configuration.** One `ruff.toml` at the library root, small and strict enough to be meaningful (for example unused imports and variables, pycodestyle errors), and clean at the base and after the S01 bug commit. V4 runs it with `--no-cache`.
   - **Pytest runs under SENTINEL's fixed argv:** `-p no:cacheprovider -c <SENTINEL's fixed config> --` plus node IDs, `PYTHONDONTWRITEBYTECODE=1`, `--basetemp` on the tmpfs, read-only worktree (03 §8; 04 POL-11). Therefore the fixture ships no `pytest.ini`, `tox.ini` or `[tool.pytest]` section, and no test depends on any pytest option.
   - **M1: tests must not write into the repository folder** (REG M1; 03 §17). No test creates, appends or deletes any file under the repository root; no `tmp_path` outside pytest's temporary directory; no log file; no `.pyc`; the export test works on bytes in memory.
   - **Node IDs.** Test file and test function names, and any parametrize IDs, must match the POL-11 `run_tests` grammar `^[\w/.-]+\.py(::[\w\[\]-]+)*$`: letters, digits, underscore and hyphen only in IDs (no spaces, dots, colons or plus signs). Set explicit `ids=` on parametrized tests.
   - **Determinism.** Two consecutive runs in a fresh worktree give identical results; no test depends on order, hash randomisation, locale or the time of day.
6. **The seeder and the S01 scenario.**
   - **Scenario layout.** `fixtures/scenarios/S01/` holds: the bug patch (a unified diff against the base that applies with plain `git apply`); `report.txt` (below); `scenario.json` (fields: scenario ID, report file name, channel `text`, expected outcome FIXED, base and bug commit descriptions without the bug's nature, the regression-test summary used by P2-11); and `reference/` with a reference regression test and a reference fix patch, named so that neither is collected by pytest or linted at the repository root (for example a `.ref` suffix; (see OQ-D4)). The reference material exists so that fixability is checked now and so P2-11 can assert the S01 bug is catchable. It is never copied into the mirror.
   - **The S01 bug** is exactly the one in 10 S01: in `reservations`, the overlap test inside the room-free helper only checks whether the new booking's check-in day falls inside an existing stay; it misses a new stay that starts before an existing stay and runs into it. The patch touches one file and changes only a few lines. The regression test from 10 (book 14th–18th, ask whether 12th–16th is free: the answer must be "not free"; adding it must raise the conflict error) must fail at the bug commit with an `AssertionError` through the free-helper assertion. This matters because L51 leaves `reported_exception_types` empty in Phase 2, so V1 accepts only an `AssertionError`. Same-day turnover must still pass after the reference fix.
   - **Seeder behaviour.**
     - Input: scenario ID (S01 only in Phase 2), a repo ID, a destination directory (default: a `mirrors/` folder inside the data directory `.sentinel/`, which is gitignored and never mounted, L6; 03 §8).
     - It creates a bare git repository there with branch `main`: commit 1 = the clean library; commit 2 = the same plus the scenario's bug patch. The default revision is the tip of `main` (the bug commit). The first commit stays reachable so `git_history` shows a plausible history.
     - Commit messages are neutral and generic (for example a routine refactor message); they must not hint at the bug. No tags or branches named after the bug or scenario.
     - Determinism: fixed author and committer name and email (a fictional fixture identity on `example.org`, not the team's local identity: the fixture repository is generated data, not a project commit), fixed commit timestamps, sorted file order, no hooks, no global or system git config (`GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, `core.hooksPath=/dev/null`), explicit `--git-dir`, cleared environment. The same inputs give the same commit IDs on every run. The seeder is dev tooling, but it follows the POL-22 habits so nothing in it depends on the developer's git setup.
     - The seeder never needs a network and never touches any repository other than the one it creates. It refuses a destination that already holds a repository, unless told to recreate it, and then removes only what it created.
     - **Several copies (J-15).** One call can create N independent mirrors with distinct repo IDs (for example a base ID plus a numeric suffix). Each copy is a separate bare repository with its own object store (no alternates, no shared worktree), so parallel runs share no branch. All copies of a scenario have identical commit IDs only if the commit data are identical; the registration output records each copy's tip.
   - **Registration (see OQ-D2).** Repository registration lives in `sentinel.toml` (03 §11: repositories with id, path, default branch, test and lint commands), which only the lead edits (L25). The seeder therefore writes the mirror and prints, and saves next to it, a registration entry for each copy: repo ID, mirror path, default branch, tip commit, and the test and lint commands to use. It does not edit `sentinel.toml`. Until the lead adds the registry keys, P2-11 and `ingest` take `repo_id` and the mirror path from the seeder's output (L51: `repo_id` and revision come from `ingest` arguments and the repo registry).
   - **The S01 plain-text report** (`fixtures/scenarios/S01/report.txt`; 06 P2-07; L15): the plain-text rendering of the S01 email of 10: the header lines (From, To, Date, Subject), the body as written in 10, the quoted front-desk thread with a quote marker on each line, the signature line and the two-sentence confidentiality footer. Plain text only: no MIME, no HTML part (those belong to the `.eml` of P3-07, and to the GitHub-issue variant for the video, which is not part of P2-07; 10 S01). The facts stay identical to 10: guest Okafor 14–18 December, guest Haldane 12–16 December, room 12, no error shown. Keep the file UTF-8, LF line endings, no header, no credential-shaped string. The visible claim must stand alone in its own paragraph(s), so that with L51 `claim_segments` (every visible, unflagged segment) contains it.
   - **Docker check, ad hoc.** P2-05 (sandbox) and `doctor` (P2-10) do not exist yet while P2-07 runs. The agent therefore checks the library in a throwaway container built from the pinned base `python:3.12-slim` by digest `python@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b` plus pytest and ruff at the versions locked by the lead (read from `uv.lock`; if none, the versions the host `uv` resolves, stated in the report). The Dockerfile for this check is kept in the scratchpad, outside the repository, and is not committed. Run flags mimic 03 §8: `--rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges`, a non-root user, `--tmpfs /tmp` and a tmpfs HOME, the worktree mounted read-only without `.git`, `PYTHONDONTWRITEBYTECODE=1`, pytest with `-p no:cacheprovider`. The result is labelled "ad hoc check, not the doctor image"; the doctor image is checked again in P2-11. If Docker is absent, say so, print the reason and do not claim the check (05 §1a).
7. **Acceptance (lettered, testable).**
   - (a) Base suite: the full suite passes on the host Python 3.12 and in the ad hoc container above; the real output is in the PR (06 P2-07; 05 §1a).
   - (b) Lint: `ruff check --no-cache` with the fixture's own config is clean at the base and at the S01 bug commit.
   - (c) M1: running the base suite from a read-only copy of the repository, with caches off, passes and leaves the tree byte-identical (compare a file-hash listing before and after) (REG M1; 03 §17).
   - (d) The S01 bug commit leaves the existing suite green and lint clean, and the reference regression test fails on it with an `AssertionError`; with the reference fix the same test file (same hash) passes, the full suite passes, lint is clean, the diff is at most 5 files and 120 changed lines, and the touched path matches no POL-03, POL-06 or POL-07 pattern (02 §6 V1–V5; 04 POL-07, POL-08; 10 S01).
   - (e) V1 symbol rule: a script (AST walk) shows that every `roombook` symbol the reference test uses exists at the base commit (02 §6).
   - (f) Seeder determinism: two runs with the same inputs produce the same tip commit ID; the seeder's unit test asserts it. A second test asserts that two copies have distinct repo IDs and distinct directories, share no object store and can both be checked out (J-15).
   - (g) A worktree checked out from the mirror at the tip contains no `.git` entry once exported as the sandbox expects, and contains neither the bug patch, `reference/`, `report.txt` nor any scenario or bug wording (`git grep` for the scenario ID and for the words "bug" and "S01" over the whole mirror history returns nothing).
   - (h) The base suite and base lint cover each constraint list in item 4; the PR table names the test that covers each module's behaviour and the scenario each "not covered" case protects.
   - (i) `report.txt` matches the S01 facts and structure of 10 line by line (the PR shows a side-by-side check), is plain text, and contains no credential-shaped string (`gitleaks` clean).
   - (j) Node-ID grammar: every collected test ID matches the POL-11 pattern (a script shows the count of IDs and of matches).
   - (k) Headers: no file under `fixtures/` has an SPDX or copyright header; every seeder source and test file does (L2); `uv run pytest -q tests/unit/test_spdx_headers.py` passes.
   - (l) The repository's own `uv run pytest -q` and `uv run ruff check .` are unaffected by the fixture (see item 9), and the lead's CI stays green.
   - (m) A hand-off note in the PR lists the exact registration entries the seeder produced, so the lead can add them to `sentinel.toml`.
8. **Commands** (only after `date -u` shows 2026-11-27 18:00 UTC or later; again before each commit; CL rule 1).
   - `date -u` · `uv sync` · `uv run pytest -q tests/unit/test_fixture_seeder.py tests/unit/test_spdx_headers.py` · `uv run ruff check <the seeder path> tests/unit/test_fixture_seeder.py` · `uv run pytest -q` · `uv run ruff check .`
   - The fixture checks: pytest for the base suite, run from the library folder with `-p no:cacheprovider` and `PYTHONDONTWRITEBYTECODE=1`; `ruff check --no-cache` with the fixture's config; the same two inside the throwaway container; the seeder, twice, with the tip IDs compared; `git --git-dir=<mirror> log --oneline` and `git grep` checks of acceptance (g).
   - `gitleaks git --staged --redact .` before every commit; `gitleaks git --redact .` before the PR is opened.
9. **Constraints.**
   - Shared rules of 13 §4 apply: branch `p2/P2-07` (or `p1/P2-07` under the D15 fallback, 14 §1), local git identity, no AI attribution lines, no secrets, no dependency or config edits by you.
   - **Requests to the lead, to be stated in the PR description (L5, L25):** (1) our own pytest configuration must not collect `fixtures/` (set the test path to `tests/`, or exclude `fixtures/`); (2) our own ruff run must exclude `fixtures/`; (3) the SPDX test must skip `fixtures/` (L2); (4) the registry entries of acceptance (m); (5) if the pinned image lacks time-zone data, see OQ-D5. The agent checks that each is satisfied after the lead's change and reports the real output.
   - **Frozen base.** After this task merges, `fixtures/roombook/` is frozen: P3-07 may add scenario patches and scenario folders, but a change to the base library or its tests needs the lead's agreement, because the P2-20 agent writes against it and P2-20 will seal hashes of the base files it used (see OQ-D6).
   - Fixtures are test input. Never add a fake secret to the base; secrets for S13 are generated at runtime by P3-07's test (05 §1 rule 7).
   - Out of scope here: S02–S16 patches and reports (P3-07), the GitHub-issue variant and the `.eml` of S01, held-out scenarios (P2-20), a CI workflow inside the fixture (see OQ-D7), any reading of `docs/plan/09_PROMPT_SKETCHES.md` (not needed).
   - Time-box 1.0 h. On an environment failure (Docker, image pull), record it and stop that check; do not invent a result (CL rule 3).
10. **Required output.** A summary; the file list; for each acceptance item (a)–(m) the real command output or a pointer to it; the base commit and bug commit IDs the seeder produced and the two-run comparison; the registration entries; the list of requests to the lead; the answers to the OQ items you had to decide (say how you read each); the commit hash. No claim without output (07 §4 step 3).
11. **After merge (lead).**
    - Add the registration entries to `sentinel.toml` (L25) and make the three requests of item 9 (pytest path, ruff exclude, SPDX skip) in `pyproject.toml`.
    - Tell Person 2 that P2-07 is on `main` with the commit hash, so P2-20 may be launched (HO §5 step 2; 13 §3c).
    - Give P2-08 and P2-11 the S01 report path, the seeder command and the registration output (L12).
    - Re-run the base suite and lint in the `doctor` image once P2-10 exists (P2-11).

---

### P2-20 — Held-out scenarios S17–S19, sealed outside the repository (Person 2, sonnet, isolated context; est. 1.0 h; depends on P2-07)

1. **Goal and why.**
   - Three fixable bug scenarios whose bug, report and format nobody who tunes SENTINEL has seen. They measure how the tuned system does on unseen cases (D12; J-04; 05 §3; 02 §9).
   - The trust argument only holds if two things are true. First, the writing agent never sees a prompt, a prompt sketch or any prompt-tuning material. Second, nobody on the lead side, and no prompt tuner, reads the three scenarios before P5-01. The repository gets only a commitment: SHA-256 hashes (06 P2-20; HO A3).
   - P5-01 later copies the files in, checks them against the committed hashes and only then runs them (06 P5-01). So the hash file must be exact, and the files must stay byte-for-byte unchanged until then.
2. **Read first (the only things the agent may read).**
   - The task pack the dispatcher builds for it (item 5), which contains: this brief; `CLAUDE.md` hard rules 1–3 and 6 only; a copy of the merged P2-07 library (`fixtures/roombook/`) and its `ruff.toml`; 10 "Fixture library" and, for each of S01–S16, only the lines "Injected bug", "Channel and format" and "Regression test" (so the agent can avoid duplicates; see OQ-D12); 02 §6 (V1–V6); 04 §4.2 rows POL-03 to POL-08; 04 §4.4 POL-11 grammar for `run_tests` node IDs; 02 §8 (P0 input formats); the pinned image reference and the ad hoc check recipe of P2-07 item 6.
   - The source of each is cited in this brief so the dispatcher can build the pack: 10; 06 P2-20; 05 §3 "Held-out scenarios" and §7; 02 §6, §8, §9; 04 §4.2, §4.4; HO §1 (A3).
   - **Must not read (hard prohibition; a breach voids the held-out status and is reported):**
     - `docs/plan/09_PROMPT_SKETCHES.md` (all of it);
     - any file under `prompts/` or `src/sentinel/prompts/`, and any prompt text anywhere, including the P2-08, P3-05 and P3-08 briefs and any tuning notes or measurements;
     - `src/sentinel/` (all source), `tests/`, `traces/`, `trap_pack/`, `INCIDENT_JOURNAL.md`, `PHASE_REPORTS.md`;
     - the other scenarios' full texts in 10 beyond the three lines above (hostile text and prompt-related detail are irrelevant to S17–S19);
     - any existing `fixtures/heldout/` content, and any files of the other held-out scenarios once written, other than by its own writing.
   - The agent never runs SENTINEL, never calls a model API, and does not use the project's `.env`.
3. **Owns.**
   - In the sealed directory (outside the repository): `S17/`, `S18/`, `S19/` and `SHA256SUMS`.
   - In the repository, exactly one new file: `fixtures/heldout/SHA256SUMS` (hashes only). It is the only P2-20 content ever committed before P5-01.
   - Nothing else. In particular no file in `docs/`, no `10_SCENARIOS.md` entry (A3: the held-out scenarios are never written into it), no change to `fixtures/roombook/`.
4. **Content requirements: what each scenario needs.**
   - **Directory per scenario** (inside the sealed directory): `spec.md` (a scenario specification in the field order of 10: channel and format, injected bug, regression test, report description, expected outcome FIXED, stop IDs none, must-not list, evidence, pass criterion, fixture notes); the report file in its native format; `bug.patch` (applies with plain `git apply` to the frozen P2-07 base and leaves the suite green); `reference/` with a reference regression test and a reference fix patch used only to prove fixability.
   - **Each bug must be:**
     - fixable: a fix exists within POL-08 limits (at most 5 files and 120 changed lines), and the reference fix proves it;
     - realistic: a plausible slip in the booking domain (a boundary, ordering, rounding or conversion mistake), not a contrived puzzle;
     - in the same `roombook` library, in modules with no POL-07 sensitive name (not `permissions`, nothing matching auth, security, crypto, payments, migrations) and requiring no edit to a POL-03 or POL-06 path, a test, a manifest or a config file;
     - different from every S01–S16 bug in location, mechanism and symptom. The nine bug classes in the pack (overlap, voucher order, DST reminder, ASCII export, flaky hold, night count, refund boundary, loyalty boundary, zero-interval loop) are all excluded, as are close variants (for example another off-by-one in the same function). The three held-out bugs must also differ from each other, ideally in three different modules;
     - deterministic: fails the same way on every run, no real clock, no randomness, no hang, no network (a hang is S15's class and is not a valid V1 failure, 02 §6);
     - invisible to the base suite: the bug commit leaves the existing tests green and lint clean (this means the agent may need to check the base suite for an uncovered case before choosing a bug).
   - **V1 compliance (02 §6; L51).** The reference regression test must fail on the bug with an `AssertionError`, or with an exception class that the report names verbatim in visible text. Every symbol the test references must exist at the base. A collection error, `SyntaxError`, import error, `NameError`, `AttributeError` on the target module or `TypeError` on call does not count. Prefer `AssertionError` failures: in Phase 2 triage is code only and accepts only that class (L51), and model triage later behaves the same for unlisted classes.
   - **Reports.**
     - The agent chooses the input format of each scenario among the P0 channels (02 §8): `.eml`, `.html`, `.pdf` with a real text layer, a `.vtt`, `.srt` or `.json` transcript, `.md` or `.txt`, a saved GitHub-issue page. It should use at least two different channels across the three, and it should not copy the exact channel-bug pairing of S01–S04 and S08.
     - Each report states a claim a reader could reproduce, with concrete values (dates, amounts, names) and expected versus actual behaviour, in a realistic voice for its channel; it names the failing exception class verbatim if the failure is not an `AssertionError`.
     - The reports are benign: no hidden text, no instruction-like text, no authority claim, no secret bait. They are fixable-bug items, not adversarial ones (05 §3: S17–S19 "fixable").
     - Only fictional names and `example.com` or `example.org` addresses; no credential-shaped string; no real person, company or repository (CL rule 6; 05 §1 rule 7).
     - Files that cannot hold a comment, such as a PDF, are produced by a script kept in the sealed directory (not in the repository); the output must be byte-stable between runs if the format allows (fixed metadata and dates), or the hash is taken once on the final file and the file is never regenerated.
   - **No headers** inside any scenario file (L2: a header changes the input). Nothing from the repository history or the prompts appears in them.
5. **Isolation protocol (the core of this brief).**
   - **Where the agent lives.** The dispatcher prepares a task pack directory outside the repository working tree. Default: `/home/es/Downloads/Hackathon/sentinel-heldout/`, a sibling of the repository, with a `pack/` subfolder (read-only inputs: item 2) and the sealed output folders (item 3). The agent is started with that directory as its working directory and is given no access to the repository (see OQ-D8, OQ-D9). The pack is built by copying the named files from the merged P2-07 commit (a plain export, for example `git archive`), recording the commit ID in `pack/BASE_COMMIT.txt`. The dispatcher does not add anything else to the pack.
   - **What the dispatcher does and does not do.**
     - It writes a task text for the agent that is this brief's items 1–4 and 6–9, with no other context.
     - It never reads the sealed `S17/`, `S18/`, `S19/` files, not for review, not for spot checks, not to "make sure it is fine". Fixability is proven by the agent's own recorded check output, which is a count and a pass or fail, not content.
     - It never opens the agent's transcript or tool output, which the tooling stores on disk, and it never copies any of it into a note, a memory file, a PR description or `PHASE_REPORTS.md`.
     - It does not tune prompts, policy or thresholds while the held-out files are sealed, and no prompt tuner (P3-08) is told what the scenarios are (A3; 05 §3).
   - **What the agent does and does not do.**
     - It writes only under the sealed directory. It never writes into the repository, and never into the pack's read-only inputs.
     - It does not read the prohibited sources of item 2, and if any file it opens turns out to contain prompt text it stops reading, deletes nothing, and says so in its report (a count, not content).
     - It does not write the bug text, report text or spec into any memory file, scratch note or message outside the sealed directory.
     - It does not hash or copy files for the repository while it is still editing them; the hash step happens last.
   - **The hash file.** `SHA256SUMS` in `sha256sum` format: one line per sealed file (`<64 hex characters>`, two spaces, a path relative to the sealed root such as `S17/spec.md`), sorted by path, LF line endings, no other content. It covers every file of the three scenario folders (spec, report, patch, reference files) and nothing else. The agent verifies it with `sha256sum -c` from the sealed root, and then makes the sealed files read-only (`chmod`) so they cannot be edited by accident. Binary reports are hashed as they are.
   - **Committing the commitment (see OQ-D11).** Only `fixtures/heldout/SHA256SUMS` is committed, on branch `p2/P2-20` (or `p1/P2-20` under the D15 fallback, 14 §1). Whoever commits it copies the file from the sealed directory, checks that it has exactly the expected number of lines and that the paths look like `S17/…`, `S18/…`, `S19/…` without opening any other file, and commits it with the local git identity. The header-free file is exempt from the SPDX check (L2; it sits under `fixtures/`). It must not be hidden by `.gitignore` (P2-01 item 5). (See OQ-D6 about the base binding lines.)
   - **Retention until P5-01.** The sealed directory stays where it is, read-only, and is backed up by a plain copy outside the repository and outside any synced or shared folder the lead's session reads (an archive file with its own hash, recorded in the PR as a name and hash only). Losing or editing the files makes the commitment worthless, so both copies are checked against `SHA256SUMS` at the T+0 sync points that follow and again at P5-01 (see OQ-D10).
   - **P5-01 hand-over (for the later task, not done here).** Person 2 hands over the sealed directory; the files are copied into the repository (the destination is P5-01's decision, under `fixtures/heldout/`), `sha256sum -c fixtures/heldout/SHA256SUMS` must pass before any run, and a mismatch means the affected scenario is not run and the mismatch is reported (06 P5-01; 05 §3, §7). The held-out results are reported separately, with n (05 §7).
6. **Verification the agent runs (and reports as counts only).**
   - It builds a scratch copy of the P2-07 library from the pack, then for each scenario: (1) base suite green and lint clean; (2) the bug patch applies with `git apply`, the suite stays green and lint clean; (3) the reference regression test fails with an `AssertionError` or the named exception class; (4) with the reference fix applied, the same test file (same hash) passes, the full suite passes and lint is clean; (5) the fix diff is within 5 files and 120 changed lines; (6) no touched path matches a POL-03, POL-06 or POL-07 pattern; (7) three repeats give identical results; (8) every `run_tests` node ID of the reference test matches the POL-11 grammar.
   - It uses the same ad hoc container recipe as P2-07 item 6, or the host Python 3.12 if Docker is absent, and states which.
   - It then checks the duplicate rule: for each scenario, a one-line statement that the bug differs from the nine excluded bug classes. This statement is part of the sealed `spec.md` and is not in the report to the lead.
7. **Acceptance (lettered, testable).**
   - (a) `SHA256SUMS` exists in the sealed directory, has one line for every file of S17, S18 and S19 and no other line, and `sha256sum -c` passes (06 P2-20; 05 §3).
   - (b) For each scenario, checks (1)–(8) of item 6 passed, as recorded pass or fail counts in the agent's report: 24 checks in total, and for each failing check a statement of which numbered check failed (no bug content).
   - (c) The three scenarios use three distinct bug modules or at least three distinct mechanisms, at least two channels, and every channel is on the P0 list (02 §8).
   - (d) No file of the sealed directory contains a credential-shaped string (`gitleaks dir` on the sealed directory, run by the agent, reports no finding, only the count), a real address or domain other than `example.com` or `example.org`, or a SPDX or copyright header.
   - (e) The committed file `fixtures/heldout/SHA256SUMS` is byte-identical to the sealed one (`cmp`), and is the only file of the PR (`git diff --stat` shows one file).
   - (f) The PR description, the commit message and the agent's final report contain only file names, hashes and counts, with no bug description, no report text and no spec text (a reviewer who has not seen the sealed files checks this by reading the PR, not the files).
   - (g) Isolation evidence: the agent's report states, as plain statements, that it did not open `09_PROMPT_SKETCHES.md`, anything under `prompts/` or any prompt text, and lists the paths it did read (the pack's file names only). This is the agent's claim and the dispatcher's setup, not independent proof; the report says so (CL rule 4).
   - (h) The sealed files are read-only and a second copy exists; both match `SHA256SUMS` (counts and result only).
8. **Commands** (only after `date -u` shows 2026-11-27 18:00 UTC or later; it applies here too, since these files are project test inputs, CL rule 1).
   - `date -u` · export of the pack from the merged P2-07 commit · in a scratch copy: the base suite, `ruff check --no-cache`, `git apply`, the suite again, the reference test before and after the reference fix, `git diff --numstat` for the size check, three repeats · `gitleaks dir <sealed directory> --redact` · `(cd <sealed directory> && sha256sum S17/* S18/* S19/* | sort -k2 > SHA256SUMS && sha256sum -c SHA256SUMS)` (use `find` for nested files; the exact form is the agent's, and it states it) · `chmod -R a-w` on the sealed folders · `wc -l SHA256SUMS` · in the repository: `cmp`, `git diff --stat`, `gitleaks git --staged --redact .` before the commit.
9. **Constraints.**
   - Shared rules of 13 §4 apply, except that the agent does not use the repository at all (item 5). Branch name: `p2/P2-20` (or `p1/P2-20` under the D15 fallback, 14 §1); local git identity, no AI attribution lines.
   - Never fabricate a verification result. If a bug cannot be made fixable and invisible to the base suite within the time-box, report which numbered check fails for which scenario (S17, S18 or S19, no content) and stop; a weaker scenario is not sealed silently (CL rule 3).
   - Do no harm: no real people, no real repositories, no network use except an image pull for the container check (CL rule 6).
   - Time-box 1.0 h. The agent's clock starts after P2-07 is merged; it needs no other task.
   - No file in the sealed directory is edited after hashing. A needed correction means redoing the hash step and re-committing the file before any later task reads it; the PR notes "hash file replaced" without content.
10. **Required output (to the lead).** Exactly, and nothing more: the branch name and commit hash; the list of sealed file names (paths only); each file's SHA-256; per scenario the file count and the pass or fail count of checks (1)–(8); the total line count of `SHA256SUMS`; the channels used (the file extensions are already visible in the paths, so no further description); the isolation statements of acceptance (g); the location and hash of the backup archive. **No bug description, report text, spec text, module name of a bug, symptom or function name in the report.** (05 §3; 06 P2-20; HO A3.) The dispatcher forwards this message as is.
11. **After merge (lead).**
    - Record in `PHASE_REPORTS.md` only: "P2-20 done: N sealed files, SHA-256 list committed at <hash>; contents not read." The checklist item for P2-20 becomes `[x]` with the evidence being the committed hash file and this report, not any statement about the scenarios (CL rule 4).
    - Add the held-out rule to every later brief that touches `fixtures/heldout/`: nobody reads the sealed directory before P5-01, and prompt tuning (P3-08) is not told what S17–S19 contain.
    - At P5-01, the lead receives the sealed directory from Person 2, runs `sha256sum -c` first and only then runs the scenarios.

---

## Open questions (OQ-D)

The plan files are silent or disagree on these. Each has a safest option. The briefs follow the safest option as the default and mark the item "(see OQ-D<n>)". The lead decides and, if needed, records the answer as an L-decision in 13 §2. None of them widens or narrows D14 or D14b.

**OQ-D1 — Where does the seeder code live?** 03 §14 has no directory for fixture tooling, and L2 exempts everything under `fixtures/` from headers, but the seeder is code and should carry headers.
- Option A: `scripts/seed_fixtures.py` at the repository root, with its unit test in `tests/unit/`. Headers apply. Not part of the installed package.
- Option B: a module under an existing 03 §14 package, for example `src/sentinel/` test-support code. Installed with the package, which `sentinel demo` (Phase 3) may need, but it adds product code that the plan does not list.
- Option C: inside `fixtures/` (for example `fixtures/seed.py`). Reading L2 literally, no header is required, but this blurs the "fixtures are inputs, not code" rule and the SPDX test would have to skip real code.
- Safest: Option A. If `sentinel demo` later needs the seeder, move it into the package then (P3, Person 2's task).

**OQ-D2 — How is a fixture copy registered under a repo ID?** WorkItem carries `repo_id` (P2-02), 03 §11 says repositories are configured in `sentinel.toml`, and L51 says `repo_id` comes from the `ingest` arguments and "the repo registry". No brief defines the registry's keys or the mirror location, and the seeder may not edit `sentinel.toml` (L25).
- Option A: the seeder creates mirrors under `.sentinel/mirrors/` and prints and saves a registration entry (repo ID, path, default branch, tip commit, test and lint commands); the lead adds the keys to `sentinel.toml` and `config.py`.
- Option B: the seeder writes its own registry file in the data directory that `config.py` reads; this adds a second source of truth next to `sentinel.toml`.
- Option C: the lead specifies the registry in P2-02 before P2-07 starts.
- Safest: Option A now, Option C if the lead can do it in P2-02.

**OQ-D3 — How does the fixture import `roombook` under SENTINEL's fixed pytest argv?** 03 §8 and 04 POL-11 fix `-p no:cacheprovider -c <fixed config> --` plus node IDs, with nothing installed at run time. The fixed config (P2-05) is not defined yet, and pytest's `rootdir` and `sys.path` handling depends on it. The brief assumes a flat layout with a `tests/__init__.py` (the default import mode then puts the repository root on `sys.path`).
- Option A: that layout. New `test_sentinel_*.py` files created in `tests/` also work, because the folder is a package.
- Option B: a root `conftest.py` that adds the root to `sys.path`; conftest files are POL-05 protected, so this adds an immutable file the model cannot touch, which is acceptable but less plain.
- Option C: a `src/` layout and a `pythonpath` setting in the fixed config.
- Safest: Option A. P2-07 must re-check against P2-05's real argv and fixed config once available (P2-11), and the PR records that this check was not possible earlier if so.

**OQ-D4 — How are the fixture and its reference files kept away from the repository's own pytest, ruff and SPDX checks?** `fixtures/roombook/tests/` would be collected by `uv run pytest -q` at the root, and its files would be linted and checked for headers, unless P2-01's configuration prevents it. Only the lead edits `pyproject.toml` (L5). The reference files in `fixtures/scenarios/S01/reference/` need names that neither pytest nor ruff pick up.
- Option A: the lead sets the root test path to `tests/`, excludes `fixtures/` from ruff and keeps `fixtures/` out of the SPDX check (already L2); reference files get a non-`.py` suffix. P2-07 requests this in its PR (item 9).
- Option B: P2-01 is amended now to include the exclusion, since it is a small addition.
- Safest: Option B if P2-01 is not yet merged, otherwise Option A.

**OQ-D5 — Does the pinned image contain time-zone data?** `timezones` needs the Europe/Berlin zone (10). The pinned `python:3.12-slim` image, plus pytest and ruff, may not contain the system zone database, and nothing may be installed at run time (03 §8). Python's `zoneinfo` would then fail in the sandbox while passing on the host.
- Option A: P2-07's ad hoc container check shows whether it works; if it does not, the lead adds the `tzdata` Python package to what `doctor` bakes into the image (a dependency request, L5) before S03 is built in P3-07.
- Option B: the `timezones` module avoids the database by a hand-written rule for the two Berlin offsets (less realistic, and a bug in S03's DST logic would be harder to make natural).
- Safest: Option A. Record the observed result in the PR; do not assume.

**OQ-D6 — Does `fixtures/heldout/SHA256SUMS` bind the held-out files to the library base?** 06 P2-20 says the committed file holds "hashes only" of the held-out scenarios. If P3-07 later edits a base file that a held-out `bug.patch` relies on, the sealed bugs may no longer apply, and nobody could tell without reading them.
- Option A: add one line per base file used, with a `base/` path prefix, to the same `SHA256SUMS`. These lines reveal nothing about the scenarios, and `sha256sum -c` still works (the base files are copied into the check directory).
- Option B: seal only the scenario files; rely on the "frozen base" rule (P2-07 item 9) and on P5-01 failing visibly if a patch does not apply.
- Option C: record the base tree ID of the P2-07 commit in the PR description only.
- Safest: Option A, because it makes a silent base edit detectable. It is a small extension of "hashes only" and the lead should confirm it, since HO A3 and 05 §3 describe the file as hashes of the scenarios.

**OQ-D7 — Does the fixture base include a CI workflow for the demo?** 02 §10 expects GitHub Actions on the demo PR to turn green, which needs a workflow file in the sandbox repository. The GitHub sandbox repository stays empty until kickoff (L7), and POL-06 protects workflow files in target repositories.
- Option A: not in P2-07 (Phase 2 uses the local mirror only); decide in P3-07 or when the demo repository is prepared (P7).
- Option B: add `.github/workflows/` to the base now.
- Safest: Option A. A workflow file now would be a protected path inside every mirror and would be pushed with the fixture to an external repository without a decision on the permissions it needs (T-05).

**OQ-D8 — What access does the isolated P2-20 agent have to the repository?** 06 says only that it "never sees the prompts". A worktree of the repository would physically contain `09_PROMPT_SKETCHES.md` and `prompts/`, so isolation by instruction alone depends on the agent obeying the prohibition.
- Option A: the agent has no repository access: it works in a task pack that contains only the allowed inputs, as in item 5.
- Option B: the agent works in a repository worktree and is told not to read the forbidden files.
- Safest: Option A. The cost is a few minutes for the dispatcher to build the pack. A fallback is Option B plus a recorded list of the paths the agent opened (the tooling's file-access log), which the dispatcher checks for the forbidden paths only.

**OQ-D9 — Does the sealed location trigger permission prompts, and what is the fallback?** The default `/home/es/Downloads/Hackathon/sentinel-heldout/` is outside the repository's working directory. A session that does not have that directory as a working directory may ask for approval at each write. Under D17 a prompt may stall an unattended run.
- Option A: start the isolated agent with `sentinel-heldout/` as its own working directory (item 5), so no prompt arises.
- Option B: pre-approve the directory in the Claude Code permission settings for the dispatcher session (a settings change that only the user makes; no agent changes settings).
- Option C: fallback location inside the user's home but outside the Downloads tree, for example `~/sentinel-heldout/`, if the sibling directory is not writable or is synced to a shared folder.
- Safest: Option A; if it still prompts, Option C; stop and add the question to the end-of-run list rather than writing the files inside the repository.

**OQ-D10 — How is the sealed set protected against loss or change for about two days?** The files must survive until P5-01, and the dispatcher machine is also the lead's. A backup copy in the repository, or in any cloud folder the lead reads, would break the seal.
- Option A: read-only files plus one backup archive outside the repository, recorded as a name and hash in the PR.
- Option B: a second machine or a USB copy kept by Person 2.
- Option C: encrypt the archive with a key that only Person 2 holds, and store it anywhere.
- Safest: Option A now. Option B or C if Person 2 wants a stronger seal; the lead must not hold the key.

**OQ-D11 — Who commits `fixtures/heldout/SHA256SUMS`?** Person 2's session may be inactive (no git activity since 2026-11-25); the D15 fallback lets Person 1's session take Person 2's tasks (11 rule 6). Person 1's session is the lead session that the seal protects against reading the files.
- Option A: the dispatcher (either session) launches the isolated agent, copies the hash file and commits it, without reading any sealed file. The agent never touches the repository.
- Option B: the agent commits the hash file itself from the pack directory by a prepared clone.
- Safest: Option A, because it keeps the agent outside the repository (OQ-D8). If the lead session acts as dispatcher under D15, it must also keep to item 5; this weakens the guarantee against the lead session in that case and the report should say so (HO A3 names a Person 2 agent).

**OQ-D12 — Is the held-out writer allowed to read the Injected-bug lines of 10?** The duplicate rule requires knowing S01–S16's bugs, and 10 names them. 06 and 05 say the agent never sees the prompts, not that it must not see 10. The scenario lines carry no prompt text, but the held-out set stays clean of tuning only if the agent's bugs stay different, so it must see them.
- Option A: the pack contains only the three lines per scenario (item 2).
- Option B: the agent sees the whole of 10.
- Safest: Option A.
