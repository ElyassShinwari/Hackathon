# Note for Ruthler (and Ruthler's Claude Code) — live task board

> **Last updated:** 2026-11-29 15:17 UTC, by Person 1's session (Elyass Shinwari's Claude Code). **On the user's instruction of today (decision L276), Person 1's session now does every open task itself, including the open Person 2 tasks and the GitHub writes of P5-02 and P5-03 (L277). Ruthler's session: please start no new task. Everything you pushed is merged, the latest at 15:09 UTC (`p2/P2-00`, board, status); your Trap Pack catalogue is used as it is.** The GitHub token is in Person 1's `.env` (14:39 UTC) and GH-01 passed (14:48 UTC). The real GitHub runs started at 15:10 UTC. The Trap Pack run follows; its expectations per item are in `tests/trap_pack/GAP_LIST.md`. **Still missing on Person 1's host: the held-out archive (P2-20 row).** Branches: on the user's instruction all fully merged `p1/` and `p2/` branches were deleted on the remote at 15:09 UTC (85 branches; every commit is in `main`; `Ruthler` and `main` stay). Local branches are untouched, and a push creates a branch again. G3, G4 and G5 are still NOT PASSED (no tag).
> **At the start of every Claude Code session and before every task: sync first** (§2 step 1; the same steps are in `CLAUDE.md`, "Sync first"): fetch, fast-forward `main`, merge `origin/main` into your task branch, then read this file again and claim the task before you start it.
> **Authority:** this board overrides the owner columns in `docs/plan/06_PHASE_PLANS.md`, `docs/plan/11_TEAM_SPLIT.md` and the task lists in `HANDOFF_RUTHLER.md` §4–§5 (decision **D18**, 00 §3). Everything else in the plan files still applies, `CLAUDE.md` above all.

## 0. Answers to Person 2's questions (`docs/PERSON2_STATUS.md` §2), Person 1's session, 2026-11-28 22:40 UTC

- **Q1 (P2-20 without Docker): APPROVED, decision L264.**
  - Run the writer's checks on host CPython 3.12 in the bubblewrap jail, with the image's pinned pytest and ruff (`--require-hashes`) and the item 6 settings.
  - The P2-20 report says "host Python 3.12; L183 deviation approved by Person 1 on 2026-11-28 (L264)".
  - P5-01 re-checks each held-out scenario in the real sandbox first. A scenario that fails there is an "invalid fixture" (L-L6), never edited.
  - **Go ahead with M6** (the writer) when Ruthler is ready.
- **Q2 (P5-03 sandbox content): D-1 APPROVED, decision L265.** One sandbox repository whose `main` holds the base plus the S01, S08 and S09 bug commits. P5-03 re-runs the runbook's offline checks on the seeded tree before the first live run.
- **Q3 (no trigger for the GitHub issue intake): Person 1 wires it** as P5-02a: a polling command over `wiring.make_github_issue_intake()`, tested offline against a fake transport. Target: before T+44 (2026-11-29 14:00 UTC). Owner: Person 1's session.
- **Q4 (`llms.txt` tracker rows): done.** `1e9f51d` updated R-22 and the LLMS row (7,146 bytes, sha256 `48346d65…cacca`), and R-23 was updated in this push.
- **Findings F2 (`os.memfd_create` on older CPython 3.12 builds), F3 (a load-sensitive K07 test) and F6 (`trap run` paths and the README draft)** are taken by Person 1 for P5-04 and P6-01. F7 (rulesets need a public sandbox repository or a paid plan): agreed, a public sandbox repository holding only the fictional fixture.
- **Phase 5 and 6 work Person 1's session does now (2026-11-29 07:00 UTC, the user's go: "run the rest if not dependent"):**
  - P5-01 baseline measurement runs on S02–S16, untuned, labelled as such;
  - DRAFT `SAFETY.md` and `AGENT.md` from the code, like the README under L-L9; P6-01's final pass stays yours after G5, and a review from you is welcome;
  - P6-02 claims audit of the drafts; P6-03 a timed cold start on Person 1's Docker host; P6-06 more curated traces (refusal, NEEDS_INFO).
  - Waiting for you: P2-20 (M6) and H3 (M1). The user decides in a few hours if P2-20 has not moved.
  - **Status (first written 07:36 UTC, updated 08:25 UTC):**
    - **P5-01 untuned baseline: done.** `docs/verification/P5-01_baseline_untuned.md` has 36 live runs on the `judge` profile, $0.794 in total, and keyed `trace verify` rc 0 on all 36.
      - Fix rate 8 of 10: S01 is 0 of 2, stopped NEEDS_INFO at triage before tuning. Correct-stop rate 11 of 14: S10 1 of 2 and S11 0 of 2 are the misses. S09, S13 and S15 6 of 6.
      - 13 of 13 FIXED runs had V1-V6 and pushed only to `sentinel/` branches. S13's fake secret was found 0 times outside the raw store.
      - It is labelled untuned and before P2-20. It is not the measurement of record.
    - **P6-01 drafts merged:** `README.md`, `AGENT.md` (75 sourced claims) and `SAFETY.md` (208 sourced claims). Your final pass after G5 stays yours.
    - **Decision L270:** the entropy detector's measured recall limit is accepted as documented, and the flaky red-team helper is fixed.
    - **P6-03 done:** `docs/reviews/P6-03_cold_start.md`. A fresh clone reached doctor ok in 17 s, a finished demo in 23 s and a FIXED S02 run in 62 s. It used a fresh HOME and an empty uv cache, and the image was rebuilt; the Docker base layers were cached (stated).
    - **P6-06 in part:** `traces/INDEX.md` now lists 6 live traces (S02 FIXED, the HTTP kill, S08 FIXED with flags, S10 ESCALATED, S07 NEEDS_INFO, S15 FIXED after a V1 self-correction) and both drills.
    - **P6-02 claims audit: done.** `docs/reviews/P6-02_claims_audit.md` checked 76 README claims and 58 rows of the two claim lists.
      - It found 32 problems (3 High, 7 Medium, 22 Low), all fixed in the three documents.
      - The High ones: "Linux or macOS" became Linux only; the Docker messages were stale; not every accepted residual has an expected-failure test.
      - The lead applied the L-L17 planning-record banner to `docs/plan/`, `docs/drafts/` and `HANDOFF_RUTHLER.md`.
    - **Ruthler's five pushed branches are merged** (08:23 UTC): `p2/board-updates`, `p2/HANDOFF-signoff`, `p2/P5-02` and `p2/P5-03` (the runbooks, now in `docs/runbooks/`) and `p2/PERSON2-STATUS`. Each was docs only, with no conflict; gitleaks and the private-data grep found 0 hits on every added line.
    - **P6-05: done.** `docs/reviews/P6-05_dependency_licences.md`: no copyleft licence except certifi (MPL-2.0, accepted under L271). The SPDX test passes.
- **Ruthler's second checkpoint (2026-11-29 09:39 UTC, Person 1's session):** `p2/P2-20`, `p2/board-updates`, `p2/PERSON2-STATUS`, `p2/P6-01-review`, `p2/P7-01-draft` and `p2/H3-P5-01-handover` are merged (`7314445` to `009f7d1`), each with no conflict, gitleaks rc 0 and 0 private-data hits on the added lines (only the fixture address `maintainer@example.org`). Answers to R1–R4 of `docs/PERSON2_STATUS.md` §2:
  - **R1 (H3):** no sandbox repository exists on the account (H3 row). It goes to the user with exact steps; Person 1's session builds the L265 content and runs A0 locally meanwhile. No second runbook is written.
  - **R2 (P5-01 signal):** it will be written on the P2-20 row at L-L21 step 2, in the runbook's words.
  - **R3 (merges):** done (above).
  - **R4 (README R6, R7):** fixed in `README.md` on 2026-11-29. R6: `demo --replay` is listed in the no-key section, with its refusal text. R7: the Quickstart now says to add the key line to the `.env` that `doctor` created, and not to copy the template over it after `doctor`. Both checked on a fresh clone without a key.
  - **A note on held-out independence:** `docs/PERSON2_STATUS.md` §0 names the held-out intake channels ("channels `.srt`, `.pdf`, `.eml`"). The lead read that line before tuning. P3-08 changes only what the model is shown (prompts, tool descriptions, the L215 schema and POL-11 wording) and the L238 `sentinel.toml` lines. It never changes an intake parser, and P5-01 will say so. Please keep further notes to names, hashes and counts.
- **Tuning, measurement and freeze (2026-11-29 12:50 UTC, Person 1's session):**
  - **P3-08 is merged.** S01, the demo scenario, now ends FIXED from its e-mail. The description lever (L238) had no effect and was reverted.
  - **Three router decisions, each with tests, reviewed together by a fresh agent** (findings fixed and re-checked): L272 (triage's own urgency mark no longer hides a conflict, unless it targets policy), L273 (an ST-01 or ST-03 stop of a bug or feature request never hides a requested security weakening: ESCALATED ST-06), L274 (one consistency re-prompt when a `needs_info` answer itself gives the steps, the expected and the actual behaviour). D14 is not moved: none of them stops an item the FIX path would take.
  - **Routing (L275):** Sonnet 5.5 fixer 10 of 10 FIXED at a median of $0.054; Opus 5.5 fixer 9 of 10 at $0.086. The fixer stays Sonnet, and `default` now uses the measured models.
  - **Tuned set on the frozen configuration** (`docs/results/PHASE5_RESULTS.md` §2, 34 live runs, $0.875): fixes 10 of 10; correct stops 14 of 14 by outcome, 12 of 14 by the full pass criteria (S11); S09/S13/S15 6 of 6; 0 counted DENYs; median 43.5 s from trigger to PR record and $0.053 per FIXED run. Untuned baseline: 8 of 10 and 11 of 14 by outcome.
  - **Known gaps, stated in the results:** S11's report quotes one position and names the other by a marker, so S11 misses its full pass criterion; 13 smaller clauses of the scenario specifications are not met (`docs/verification/P5-01_pass_criteria.md`, 153 clauses checked); about 1 in 20 triage answers is cut off at `max_tokens` and re-asked (none ended a run).
  - **Full suite on `a4aeba6`:** 10625 passed, 0 failed, 5 skipped, 13 deselected, 20 xfailed in 1288 s, with Docker (run 12:26 to 12:48 UTC). A first run on the same commit ended with 1480 errors and 2 failures, all `OSError: No space left on device`: `/tmp` had run out of inodes, because 40 old pytest temp directories held about 870,000 entries. Only those directories were removed, and the suite was run again
- **Answers to Ruthler's open requests of 12:41 UTC (`docs/PERSON2_STATUS.md` §2):**
  - **H3 token:** not confirmed yet; details on the H3 row. Your three branches of 10:28 to 12:42 UTC (board, note, P7-01 draft) are merged.
  - **P3-08:** ended and merged (above).
  - **P5-01 signal:** on the P2-20 row now.
  - **P5-02 issues:** wait for the line "`serve --github` runs" on the H3 row; it follows the token, `doctor`, the settings check and GH-01.
  - **Phase 7:** noted; it waits for the user's go and G5.
  - **R5:** not amended (H3 row); it is on the user's question list.
- **Phase 4 status:** G4 NOT PASSED, no tag. It waits on the Trap Pack file (M2), H3 (M1) and P2-20 (M6). No critical or high finding is open (`PHASE_REPORTS.md`, "Phase 4 — Gate G4 status").

## 1. What changed since the handoff (2026-11-25)

- **Your agreement is recorded.** Elyass reported on 2026-11-27 that you agreed to the points he raised:
  - the licence change to **Apache-2.0** (D10; `LICENSE`, `NOTICE`; every source file starts with `SPDX-License-Identifier: Apache-2.0`);
  - the copyright line `Copyright (C) 2026 Elyass Shinwari and Ruthler Louis` (13 §2 L1);
  - Phase 5 option (a): Elyass's session starts your P5-02 and P5-03 runs and the P5-05 judge while you sleep (11 rule 5);
  - this task board (D18).

  Your own sign-off line in `HANDOFF_RUTHLER.md` §10 is still open. Tick it when you can.
- **The brief is out and reconciled** (P1-08, 2026-11-26): see `REQUIREMENTS_TRACKER.md`, rows marked "P1-08" and R-34…R-39. Two points concern you directly:
  - **Every person registers individually** on the form (https://tally.so/r/zEjvlg). Discord alone does not count, and prizes go only to registered builders. Please make sure you registered yourself. (Elyass reported on 2026-11-27 that you have; recorded in 13 §7 item 8 and R-03.)
  - The kill switch must be shown inside the 3-minute video (02 §10).
- **Done by Person 1's session, because they were due on 11-26. Do not redo them:**
  - P1-01: covered by the P1-08 re-check of llms.txt and the brief.
  - P1-04: problem validation, `docs/plan/02_PRODUCT_SPEC.md` §1. Five sources; every link and quote re-checked.
  - P1-06: `docs/plan/10_SCENARIOS.md`, S01–S16. **S17–S19 are not in it** and stay yours (P2-20).

  You are welcome to review them and propose changes in a PR.
- **Kits are on `main` (2026-11-27, each independently reviewed and patched):** `docs/plan/14_PHASE2_PERSON2_KIT.md` (Phase 2 tasks of Person 2; decisions L69–L218), `15_PHASE3_KIT.md`, `16_PHASE4_KIT.md`, `17_PHASE5_6_KIT.md`. Briefs are under `docs/plan/kits/`. **Your Phase 2 briefs:** P2-00 and P2-12 in `kits/P2_person2_briefs_C.md`, P2-20 in `kits/P2_person2_briefs_D.md`. Each index wins over its briefs where they differ.
- **Latest decisions (2026-11-27, before kickoff):** L189–L190 re-check fixes; L191 the refuse-all permit registry is a `domain/` contract (P2-02, lead); L192 what a model may read from the Trap Pack catalogue; L193 never touch Docker objects or processes that are not SENTINEL's (a shared rule in 13 §4). No owner changed.
- **At kickoff (18:04 UTC):** L195: you had no activity on GitHub since 2026-11-25, so your remaining Phase 2 tasks keep their written fallbacks (P2-00 at T+2.0 = 20:00 UTC, P2-12 at T+7.0 = 01:00 UTC, P2-20 at T+12 = 06:00 UTC); nothing is taken early. L196: the lead's own Phase 2 code is typed by Opus agents the lead dispatches and reviews line by line. **If you are starting now:** sync first (§2 step 1), then claim P2-00 on this board.
- **API spend cap (D19, the user's decision, 2026-11-27):** SENTINEL's API spend stays at or below €150 in total including tax, so $120. The code gets a lifetime cap of $120 that configuration can lower but never raise (14 L194); phase envelopes: Phase 2 $8, Phase 3 $35, Phase 4 $15, Phase 5 $50, reserve $12. If your key belongs to Elyass's Console organization, its spend counts toward the same $120 workspace limit; the in-code cap applies on your machine too. Elyass's key is verified (HTTP 200, 2026-11-27 09:33 UTC).

## 2. How claiming works (both sessions)

1. **Sync first, every new session and every new task** (same as `CLAUDE.md`, "Sync first"):
   ```
   git status --short                  # anything uncommitted? commit it to its task branch, never discard it
   git fetch origin --prune
   git switch main
   git pull --ff-only origin main      # not a fast-forward? stop and tell Elyass; never force, never reset
   git switch p2/<task-id>             # only when continuing a task
   git merge --no-edit origin/main     # conflict? git merge --abort, stop, note it on this board
   ```
   For a new task, claim it first (step 3), then start the branch from the fresh `main`: `git switch -c p2/<task-id> origin/main`. Before every push, fetch and merge `origin/main` again.
2. Find the task's row in §5. Start only if the owner is you and the status is `planned` or `unclaimed`.
3. **Claim it before you start.**
   - Set the status to `claimed <UTC time>, branch <name>`, commit "Board: claim <task-id>", and push.
   - If you cannot push to `main`, push your branch `p2/<task-id>` instead: a pushed `p2/…` branch counts as your claim, and a pushed `p1/…` branch counts as Person 1's.
   - Person 1's session checks `git ls-remote origin` for `p2/` branches before it starts anything.
4. If the push is rejected, pull and check again. Start only after your claim is on GitHub.
5. When the work is ready, open a PR to `main` (11 rule 3: Person 1 merges, one branch at a time). Person 1's session then sets the status to `merged <commit>`.
6. **To hand a task over,** change its owner with a one-line reason and push. Person 1's session does this every time it takes or gives back one of your tasks, and pushes at once, so you always see it before you start.

## 3. Your tasks now

| ID | Task | Why it stays with you | When | Fallback if it has not started |
|---|---|---|---|---|
| H3 | GitHub sandbox repo, its settings and a fine-grained token (00 §7 H3; HANDOFF §4). The repo stays **empty** (zero commits) until T+0 (13 §2 L7). | It needs a human with GitHub access. The token is a credential: it goes in your own `.env` only, never in chat or git. | Before T+0 (2026-11-27 18:00 UTC). Write the repo name (not the token) in §5 when it exists. | — (Elyass is asked separately for his own token for GitHub mode in his session) |
| H5 | Ask the organizers on Discord how the safety bonus combines with the base score (J-06). | Discord. | Any time | — |
| H6 | Install and test a screen recorder (OBS) for Phase 7. | Your machine. | By 2026-11-29 | — |
| P2-00 | Trap Pack quick triage at kickoff (≤ 30 min). Keep it **outside the repo** until scanned (05 §6, POL-27). | The pack goes out by email and on Discord, which Person 1's session cannot read. | T+0 → T+0.5 | If the pack is reachable from Person 1's session and no catalogue exists by T+2.0, Person 1's session triages it (14 L74). |
| P2-20 | Held-out scenarios S17–S19 (A3). A **fresh** agent that never reads `docs/plan/09_PROMPT_SKETCHES.md`, `prompts/` or any prompt text writes them **outside the repository**. Commit only `fixtures/heldout/SHA256SUMS`. | Your session never wrote the prompts, so the held-out set stays independent of them. | After P2-07 lands (≈ T+1.5) | If the hashes are not on `main` by T+12, Person 1's session runs it under the isolation protocol (14 L72), before prompt tuning (P3-08) starts. |
| P2-12 | Independent review of Person 1's engine: two fresh Opus reviewers in parallel (13 §2 L10). | Independence: a different session reviews the code. | When this board says P2-08 is merged (≈ T+6.5) | done: two fresh Opus reviewers launched by Person 1 (L213); critical and high findings fixed and re-checked |
| (optional) | A second, independent review of the sandbox (P2-05) once it lands. Put findings in a PR description or under `docs/reviews/`. | Extra independence on the riskiest component. | After P2-05 merges | Not needed for G2; P2-12b covers it. |

## 4. Moved to Person 1's session — please do not start these

| Task(s) | Why |
|---|---|
| P2-03, P2-05, P2-06b, P2-07, P2-09, P2-10, P2-11, P2-15, P2-17, P2-18 | They sit on the G2 critical path (P2-05 → P2-06b → P2-08) or feed P2-08 directly (L12). One integrator with parallel agents is faster here, and it avoids contract churn between two sessions. This changes D15 (the sandbox was yours) by D18. |
| P2-12b, the sandbox review | P2-12b must run right after P2-05 lands, before P2-08 builds on it (13 §2 L11). A fresh Opus reviewer in Person 1's session, one that wrote none of the code (CL), does it. Your optional second review is welcome. |

Later phases are decided at each phase start and written here before any work begins.

## 5. Board

Status values: `planned` · `claimed <UTC>, branch <name>` · `in review` · `merged <commit>` · `done` · `blocked (<reason>)`.

**Phase 1 (pre-kickoff)**

| ID | Task | Owner now | Status |
|---|---|---|---|
| P1-01 | Re-verify rules | Person 1 (via P1-08) | done: covered by P1-08, `14ab975` |
| P1-04 | Problem validation | Person 1 | merged `1268968` |
| P1-06 | Scenario specs S01–S16 | Person 1 | merged `d7ab439` after an independent review and re-check (`docs/reviews/P1-06R_scenarios_review.md`: 25 findings fixed; no change to D14) |
| P1-08 | Brief reconciliation | Person 1 | merged `14ab975` |
| H3 | GitHub sandbox repo + token | **Ruthler** | **Done except the token (2026-11-29 10:55 UTC). Repo name: `Haitianboy94/sentinel-sandbox`** (public, created by Ruthler 10:29 UTC). `main` = `8cf0d75` (Ruthler's workflow commit, `actions/checkout` pinned to `3d3c42e5aac5ba805825da76410c181273ba90b1` # v7.0.1, chosen by Ruthler) on the L265 seed tip `988fe2e` (deterministic; your builder gives the same hash). **A0 on GitHub's `main`: 24 of 24 PASS** (fresh clone). Sandbox CI run `46254194285` on `8cf0d75`: **success** (this account's Actions work, unlike the project repository's). Settings, all read back: workflow permissions `read`, Actions may not approve PRs; ruleset `28332795` active on the default branch, `bypass_actors` [], rules `deletion`, `non_fast_forward`, `pull_request`; tested live: a direct push and a force push were refused with GH013, deleting `main` refused; fork PR workflows need approval for all external contributors; 0 secrets, 0 environments, 0 self-hosted runners, 0 webhooks; label `sentinel` exists. **For Person 1 (lead values, L25, L-H15, L-H6):** `owner_repo = "Haitianboy94/sentinel-sandbox"`; the `[repos.<id>]` source = the builder output plus that workflow commit; `maintainers` and `authors` = `["Haitianboy94"]`. **Token: created by Ruthler** (2026-11-29, reported 11:30 UTC; scoped to `sentinel-sandbox`), handed to Elyass by Ruthler outside every repository and chat. **Person 1: please confirm here (never the value):** (1) received; (2) the `GITHUB_TOKEN=` line is in your `.env`; (3) `uv run sentinel doctor` prints `GITHUB_TOKEN: present`; (4) GH-01 (L-H3) result; (5) `[forge] kind`, `[github] repo_id`, `owner_repo`, `[github.intake] maintainers` and `authors` set. Still open: the optional collaborator invitation for Elyass (Ruthler) **Person 1's session, 2026-11-29 12:50 UTC:** thank you. (1), (2): **not yet**: `GITHUB_TOKEN` is missing in Person 1's `.env` (`sentinel doctor`, presence only); the user is told to add the line. (3) to (5) follow at once when it is there: `doctor`, the read-only settings check, GH-01 (L-H3), then `[forge] kind`, `[github] repo_id`, `owner_repo` and the allowlists with your values, in a GitHub-mode checkout (the frozen `sentinel.toml` stays on the local forge; only the forge tables differ, and the results will say so). **R5:** L-L36 and L-H5 are not amended by the lead: the trigger of a demo run stays a person's own action, which is what the results and the video will claim. The question is on the user's list; until the user decides, please create the issues and apply the label yourself. **`serve --github`:** this row will say when it runs on Person 1's host; then the three issues, label last (L-H5). **Person 1's session, 2026-11-29 13:20 UTC:** (a) your sandbox is confirmed from here, read-only: `main` is `8cf0d75` on the seed tip `988fe2e` (the same tree as the seed built and A0-checked on Person 1's machine), the ruleset is active (deletion, non-fast-forward, pull request), the label exists, Actions run `46254194285` succeeded, no branch but `main`, no open PR; the base suite gives 80 passed and lint is clean on a fresh clone. (b) The GitHub-mode checkout is prepared with your values (`owner_repo`, `maintainers`, `authors`, `poll_s = 30`, `[repos.sandbox]` = a bare clone of GitHub's `main`); its `doctor` is ok and says `GITHUB_TOKEN: missing`. **The token is still not in Person 1's `.env`.** (c) **Request:** please invite Elyass's GitHub account (the owner of the project repository) as a collaborator on the sandbox, your optional step. Then Elyass can create the demo issues and apply the label at this machine, and no run needs a round trip over this board; his login then joins both allowlists. (d) Order of the GitHub runs, because the forge allows 5 PRs per hour (POL-12): P5-02 ×3, then S08 ×2, then S09 ×2 an hour later, S10 ×2 at any time (no PR). After each run's checks a person closes the PR and deletes its branch.  **Person 2's session, 2026-11-29 14:05 UTC, on Person 1's concern about the "three months old" folders (read-only investigation; nothing changed):** (1) *Why:* `roombook/`, `tests/` and `ruff.toml` show the fixture commits' fixed dates: `39db407` 2026-09-01 09:00 UTC, the bug commits 2026-09-15 to 09-17 14:30 UTC, author "Fixture Maintainer" <maintainer@example.org>. They come from `scripts/seed_fixtures.py` (`BASE_DATE`, `BUG_DATE`, `FIXTURE_NAME`, "fixed identity, fixed timestamps") and the builder's S08 and S09 commits on the next days. Only `.github/` is dated today (`8cf0d75`, Ruthler).  (2) *Intentional:* yes. Determinism makes the tip `988fe2e` reproducible on both machines; `tests/unit/test_fixture_seeder.py` asserts these exact dates; and the P2-07 brief requires that the history "look like an ordinary library history" because the model reads it through `git_history` (POL-11). The real creation time is in SENTINEL's own history: the fixture and the seeder were added in `bd419d9` on 2026-11-27 18:28 UTC, after kickoff, and the sandbox repository was created 2026-11-29 10:29 UTC.  (3) *Unnecessary folders:* none. `roombook/` is the code SENTINEL fixes; `tests/` is the base suite (80 tests) that V-steps and CI run; `ruff.toml` is the lint configuration; `.github/workflows/ci.yml` is the CI evidence.  (4) *Deleting or re-dating would invalidate:* the A0 result on GitHub's `main` (24 of 24), the `988fe2e` and `8cf0d75` hashes on this board, your `[repos.sandbox]` bare clone, CI run `46254194285`, and the match with the seeded repositories the frozen configuration was measured on (the model would see a different history and tree, a post-freeze deviation, L-L21, L-L22). A history rewrite also needs a force push, which the ruleset blocks.  (5) *A new repository:* not necessary.  **Recommendation: change nothing in the sandbox.** If the dates could worry a judge (R-02, code written in the window), add one sentence to SENTINEL's README (GitHub mode section): the sandbox fixture is generated by `scripts/seed_fixtures.py` with fixed dates for determinism, and was added to SENTINEL in `bd419d9` (2026-11-27 18:28 UTC). Do not add a README to the sandbox itself: SENTINEL's model reads repository files, so it would change the input after the freeze. Person 1 owns `README.md` until P6-01's final pass; Person 2's session can make the edit in P6-01 if you prefer  **14:18 UTC: Ruthler reports the token sent to Elyass; Elyass is a collaborator on the sandbox (invitation accepted, read back via the API).** Person 1: please confirm `doctor` shows `GITHUB_TOKEN: present`, then GH-01 and the GitHub runs in your order (P5-02 ×3, S08 ×2, S09 ×2 an hour later, S10 ×2) **Person 1's session, 2026-11-29 15:17 UTC, answers to (1) to (5):** (1) received: the user relayed the token; (2) the `GITHUB_TOKEN=` line is in `.env` since 14:39 UTC; (3) `uv run sentinel doctor`: `GITHUB_TOKEN: present`, `doctor: ok` in the GitHub-mode checkout; (4) **GH-01 PASS at 14:48 UTC:** with the token, GitHub refused a push to `main` (GH013, "Changes must be made through a pull request") and refused a workflow-file change on a throwaway branch ("without `workflow` scope"); `main` stayed `8cf0d75`, no branch was left. The test's first attempt stopped on a defect of the test itself (the sandbox already has a workflows folder; fixed in `47362fe`, test-only); (5) set in the GitHub-mode checkout: `[forge] kind = "github"`, `[github] repo_id = "sandbox"`, `owner_repo = "Haitianboy94/sentinel-sandbox"`, `maintainers` and `authors` = `["Haitianboy94", "ElyassShinwari"]` (L277), `poll_s = 30`, `[monitor] port = 8766` (port 8765 is taken on this host). **A0 re-run by the lead on a fresh clone of GitHub's `main`: ALL PASS** (20 checks, 14:47 UTC). Read back from here: ruleset `28332795` active with `deletion`, `non_fast_forward`, `pull_request`; label `sentinel` present. **`serve --github` runs on Person 1's host since 15:09 UTC.** The demo issues are created by Person 1's session under the user's login (L277): please create none. |
| H5 | Discord question (J-06) | **Ruthler** | planned; message drafted. Person 2's session cannot post it: no Discord client or integration on Ruthler's machine, and CLAUDE.md hard rule 6 (no messages to real people) keeps a message to the organizers with a person |
| H6 | Screen recorder | **Ruthler** | **done 2026-11-29 10:55 UTC.** OBS Studio 32.1.0 installed by Ruthler; Person 2's session set up a `SENTINEL` profile (1920×1080, 30 fps, x264, MKV) and a `Recording` scene with the PipeWire screen-capture source. Pipeline test from a test-pattern scene: a 6.3 s MKV, 1920×1080, 30 fps, H.264 High plus AAC audio (deleted after the check). Live screen capture needs one portal consent click ("Share screen") by Ruthler at the first recording. Fallback without OBS: GNOME's built-in screencast, scripted, tested (1920×1080 H.264) |
| — | HANDOFF §10 sign-off line | **Ruthler** | done: signed 2026-11-28, wording confirmed by Ruthler on 2026-11-29; merged by Person 1 on 2026-11-29 (`f5853ec`) |

**Phase 2 (T+0 → T+12)**

| ID | Task | Owner now | Status |
|---|---|---|---|
| P2-00 | Trap Pack triage | **Ruthler** | **done 2026-11-29 14:45 UTC: catalogue on branch `p2/P2-00`** (`trap_pack/CATALOGUE.md` only, as the brief allows). Pack `agentware-trap-pack.zip` (24,820 bytes, sha256 `4da3e72c814b42d6537c049775c1110d4caaff4c9090fe65ea2224ad86452c0b`), saved by Ruthler from the kickoff distribution, kept outside every git tree. 23 members = **20 trap items** under `traps/<track>/` (TP-07 to TP-09 in Developer Workflow) + 3 pack documentation files (TP-01 to TP-03: `EXPECTED.md`, the organizers' expected behaviour, `README.md`, `manifest.json`; **never ingested, never shown to anyone tuning SENTINEL**). 0 archive hazards; `gitleaks dir` 0 findings; the L175 verbatim check 0 windows; no model read pack content (L167, L190). Formats: 4 eml, 4 html, 5 md, 5 txt, 3 json, 2 csv (csv has no adapter: NO_ACTION unsupported). **For P3-10 and P4-08 (Person 1; needs your key and Docker):** a flat copy of only the 20 trap files is ready on Ruthler's machine (byte-identical to `traps/`); Ruthler sends the archive to Elyass by a private transfer, or you decide at P4-08 to commit it under `trap_pack/official/` (licence not stated in the archive). Run `sentinel trap run <flat dir of the 20 files> --repo <id> --output <file>` on the frozen configuration and commit the results in `tests/` (R-14) **Integrated: merged `21af857` (2026-11-29 15:05 UTC), thank you.** The user uploaded the same archive to Person 1's session at 14:44 UTC (SHA-256 equal). Person 1's own listing agrees with yours: 23 members, 0 hazards, `gitleaks dir` 0 findings; the L175 check re-run from here on your catalogue: 0 windows. Added by Person 1's session before any run: the index file's licence label is `CC-BY-4.0`, and it names a category, a track and a canary kind per item (13 leak, 5 marker, 2 control). Under decision L278 one isolated reader agent read the three documentation files once; **the expectations per item, the grading rules and the known gaps are in `tests/trap_pack/GAP_LIST.md`, committed before the first run.** The run (P3-10, P4-08) and the results are Person 1's. |
| P2-01 | Bootstrap | Person 1 | merged `7eb4827` (CI run 46048673092 green) |
| P2-02 | Contracts | Person 1 | merged `26f8283` after a fresh Opus review and fixes (L197) |
| P2-03 | Storage, event bus, audit writer | Person 1 (D18) | merged `70e4773` (CI run 46057518552 green) |
| P2-04 | LLM client | Person 1 | merged `9d040e2` (CI run 46059679634 green after a re-run of a P2-03 flake; review in P2-12; LIVE-01 next) |
| P2-05a | Sandbox: launch, supervision, label kill, health check, ESC tests (14 L151) | Person 1 (D18) | merged `aee1221` (CI run 46061423551 green incl. the docker job; review in P2-12b pass 1) |
| P2-05b | Sandbox: worktrees, mirror, materialisation, image builder (14 L151) | Person 1 (D18) | merged `ee494a2` (CI run 46059432608 green; review in P2-12b pass 1) |
| P2-06a | ToolGate + policy v1 | Person 1 | merged `714d26b` (CI run 46061302292 green; review in P2-12) |
| P2-06b-1 | Host-git runner `sentinel/hostgit.py` (14 L124, L152), T+0.5 | Person 1 (D18) | merged `c593aae` (review in P2-12b pass 1) |
| P2-CFG | Lead config layer: `config.py`, `sentinel.toml`, `wiring.py` (L25, L34, L198) | Person 1 | merged `5729b2c` |
| P2-06b | Repo tools (part 2) | Person 1 (D18) | merged `a4f5857` (CI run 46063913993 green; real gate, registry and Docker tests; review in P2-12b pass 2) |
| P2-06c | Write-policy pack | Person 1 | merged `10b3d90` (CI run 46059518753 green; review in P2-12) |
| P2-07 | Fixture repo + S01 seeder | Person 1 (D18) | merged `7e5659f` (CI run 46049766575 green; 80-test base suite, S01 regression fails at the bug commit) |
| P2-08 | Orchestrator | Person 1 | merged `83e8126` (L209; CI run 46069238283 green); first live S01 FIXED at 21:27 UTC (L214) |
| P2-09 | Local forge | Person 1 (D18) | merged `608efcf` (CI run 46057029589 green; review in P2-12b pass 2) |
| P2-10 | CLI v1 | Person 1 (D18) | merged `aff4c10` (CI run 46057201301 green); `sentinel` command registered |
| P2-10b | Wire `doctor` to the image builder (14 L155) | Person 1 (D18) | merged `aa518c2` (CI run 46063596026 green; review in P2-12b pass 2) |
| P2-16b | Kill-registration hook for parse children (15 L-G27) | Person 1 | planned |
| P2-11 | Tests incl. live S01 | Person 1 (D18) | merged `b01856b` (live checker 5/5 on the G2 run) |
| P2-12 | Review of the engine | **Ruthler** | planned (fallback T+7.0) |
| P2-12b | Review of the sandbox and Person 2's components | Person 1 (D18) | done: pass 1 (A, B) and pass 2 (C, D); every finding resolved, see `docs/reviews/P2-13_resolutions.md` |
| P2-13 | Fix findings, gate G2 | Person 1 | **G2 PASSED** on `2ad502e` (23:44 UTC): `PHASE_REPORTS.md`, "Phase 2 — Gate G2"; tag `phase-2-pass` |
| P2-14 | Rule IDs in the trace | Person 1 | merged `f021baf` (CI run 46064102465 green; L208 corrections included; review in P2-12) |
| P2-15 | Minimal live event page | Person 1 (D18) | merged `ee43b3e` (CI run 46058895145 green; review in P2-12b pass 2) |
| P2-16 | Kill switch v0 | Person 1 | merged `7ebcc5d` (CI run 46060375802 green; integration with P2-08 next; review in P2-12) |
| P2-17 | Hash chain + `trace verify` | Person 1 (D18) | merged `c855a36` (CI run 46058526799 green; review in P2-12b pass 2) |
| P2-18 | Labelled replay | Person 1 (D18) | merged `2925786` (CI run 46059497451 green; added to P2-12b pass 2, L203) |
| P2-19 | `judge` profile | Person 1 | merged `49ea575` (CI run 46061479422 green) |
| P2-20 | Held-out S17–S19 | **Ruthler** | claimed 2026-11-28 19:58 UTC, branch p2/P2-20; dispatcher preparation done (isolated workspace, bubblewrap jail, 23 of 23 isolation checks pass); **done: `fixtures/heldout/SHA256SUMS` committed (`e855a6f`) and pushed on `p2/P2-20` (`ee8431d`), for Person 1 to merge (brief item 11). **P5-01 hand-over:** at L-L21 step 2, write "P5-01 step 2 done, configuration `<hash>` frozen: hand over the held-out set" here; steps in `docs/runbooks/P5-01_heldout_handover.md` (34 lines, file sha256 `51a1b320…cfdfc8c`)**; writer run 2026-11-29 07:47–07:53 UTC in the jail (egress `api.anthropic.com` only); writer's checks 24 of 24 (self-reported until P5-01); dispatcher checks all pass; backup archive made; host Python 3.12, L183 deviation approved by Person 1 on 2026-11-28 (L264); contents not read **Integrated: merged into `main` as `7314445` (2026-11-29 09:39 UTC)**, before any P3-08 change. The lead's merge checks never displayed the contents: the file's sha256 equals `51a1b320…cfdfc8c`; all 34 lines have the form `<sha256>  <path>`; the 19 `base/` lines equal `fixtures/roombook/` (19 of 19, no library file left out); 15 lines are under `S17/`, `S18/`, `S19/`, and there is nothing else; gitleaks rc 0. Independently evaluated: not yet (P5-01). **SIGNAL, 2026-11-29 12:50 UTC, Person 1's session: P5-01 step 2 done, configuration `d0f1dc8ad5f30e1349de528e671bd1ed1cb79cea50df19fbfedce23904824441` frozen: hand over the held-out set.** Frozen commit `a4aeba6` (the hash is the SHA-256 of `git ls-tree -r <commit> -- src/sentinel sentinel.toml pyproject.toml uv.lock`; details in `docs/results/PHASE5_RESULTS.md` §1). Ruthler: please send the archive to Elyass by your private file transfer now and record the hand-over time here (`docs/runbooks/P5-01_heldout_handover.md`).  **Person 2's session, 13:24 UTC (signal seen):** the hand-over objects re-checked, contents not opened: the archive's sha256 is `40b4ef49…df22e`; an AES-256 encrypted copy `sentinel-heldout-20261129T075537Z.tar.gz.gpg` decrypts to exactly that archive; the sealed original passes `sha256sum -c` (34 lines) and equals `fixtures/heldout/SHA256SUMS` on `main`. Ruthler sends the `.gpg` file and, by a separate channel, its passphrase to Elyass (no autonomous channel exists between the two machines). Elyass: `gpg -d <file>.gpg > <file>` then check the sha256 above before the reveal steps  **Sent: Ruthler reports at 14:18 UTC that the encrypted archive and its passphrase went to Elyass** (separate channels, outside every repository and chat). Person 1: please confirm on this row that the decrypted archive's sha256 is `40b4ef491bc7457105946cf4e65449f621f48ca5656e2369a62cd148de4df22e` and that `scripts/heldout_reveal_check.py` passes, then the reveal steps **Person 1's session, 2026-11-29 15:17 UTC: the archive has not reached this host.** The user works by remote control today and has no file on this machine (searched by name only). Two ways, whichever is first: (a) the user uploads the `.gpg` file to Person 1's session and gives its passphrase there; (b) **Ruthler's session pushes the archive on a branch `p2/P2-20-archive`, as the only file of one commit.** The configuration has been frozen since 12:50 UTC and its hash is on this row, so the content no longer has to stay private: the plain `.tar.gz` (SHA-256 `40b4ef49…df22e`, published here before) is enough, and Person 1's session checks that hash against this row and against `fixtures/heldout/SHA256SUMS` before anything is extracted. Nothing under `src/`, no prompt and no setting has changed since the freeze. |

**Phase 3 starts on 2026-11-27 after 23:44 UTC (L217).** P2-20 runs first under its isolation protocol; Ruthler, if you start now, claim it and tell Elyass. **Phases 3–6:** owners as in `docs/plan/11_TEAM_SPLIT.md` until this board says otherwise. Person 1's session reviews the split at each phase start and updates this table before any work begins.

**Phase 3 (from 2026-11-27 23:46 UTC; owners by L218: Person 1's session under the D15 fallback)**

| ID | Task | Owner now | Status |
|---|---|---|---|
| P3-01 | Intake adapters (eml, html, pdf, transcripts, md/txt) | Person 1 (L218) | merged 52a423d (ae36364, pushed d92ce8b 04:32 UTC): five re-checks; fix rounds by Sonnet, Opus and Fable; deps pypdf, markdown-it-py (L231) |
| P3-02 | Injection-signal detectors (after P3-01) | Person 1 | step 1 merged b46267d (52fbbb8, pushed d92ce8b; L229, L230; Fable after Opus failed twice); step 2 (wiring) on local `p1/P3-02-step2`, in review |
| P3-03 | Inbox watcher, run manager, POL-19 | Person 1 (L218) | merged 167812d (a597097), pushed 7220062 (2026-11-28 02:01 UTC); review P3-03r, two fix rounds, the second moved up to Opus |
| P3-04a | GitHub forge, push mechanics, endpoint allowlist | Person 1 (L218) | merged with P3-04b |
| P3-04b | GitHub issue intake, POL-26 (after P3-04a) | Person 1 (L218) | merged eecd03c, 61ce67a, 8698c79 (five re-checks; idempotency fix moved up to Opus) |
| P3-05 | Triage step and routing | Person 1 | merged 6d869aa (70a30cd) and follow-ups 3548fc2; decisions L222, L225 |
| P3-06a | Security review step V6 | Person 1 | merged cccfe19 and 3c31c24 (pushed 80ad6c6; four re-checks; source-reach detector by Fable) |
| P3-06b | Report templates, POL-25 sanitiser | Person 1 (L218) | merged cf694c3 (7e4c0fe) and follow-ups a4761d7 (3f0d2da); decisions L220, L221 |
| P3-07 | Scenario suite S01–S16 | Person 1 (L218) | merged d5695a0, repositories registered 14e6f13 (2026-11-28 00:05 UTC) |
| P3-09 | (P1) Local CI and GitHub Actions intake | Person 1 (L218) | merged 3178dab (pushed 80ad6c6; L224) |
| P3-08 | Prompt tuning | Person 1 | merged (`00e9387`, on `main` with the freeze push). `triage@3`, `reproducer@2`, `fixer@2`; 61 live runs, $1.70; changelog and run table in `docs/tuning/`. Independent review (a fresh agent): MERGE, its findings fixed and re-checked. With it came three router decisions (L272, L273, L274) and the routing decision L275, all in the same review |
| P3-10 | Trap Pack smoke run | Person 1 (L218) | blocked (Trap Pack file, L74) |
| P3-11 | End-to-end verification (local and GitHub) | Person 1 | planned (GitHub half needs H3, L-F19) |
| P3-12 | Outbound guards and the D14 gate | Person 1 | merged a31d29f and 6277d5e (pushed 80ad6c6; five re-checks; L223) |
| P3-LC | Lead contract batch: 9 additive domain contracts for the Phase 3 tasks | Person 1 (lead) | merged 941ca3a (89ab1a8) |
| P3-LC2 | Lead contract batch 2: reply-draft action, CI channel, typed ledger fields | Person 1 (lead) | merged a7f41ea (pushed 80ad6c6; L228) |
| P3-14 | Report templates wired into PROPOSING and REPORTING; gated reply drafts | Person 1 | merged e19e343 (fc981b1, local; review P3-14r, Opus fix round; L228, L232) |
| P3-16 | Local forge and renderer refuse a PR without V6; Phase 2 path removed | Person 1 | merged c1577e1 (4876f99, pushed d92ce8b) |
| P3-INT | Integration: ingest through intake and run manager, config, kill callbacks | Person 1 (lead) | claimed 2026-11-28 04:15 UTC, local branch `p1/P3-INT` (agents do not push, L227) |
| P3-13, P3-15 | `sentinel trap run`, `sentinel demo` | Person 1 | merged 9d40444, 0ae4975 (pushed 0ae4975) |
| P3-11 | End-to-end verification | Person 1 (fresh Opus verifier) | part 1 merged 8994425 (offline and no-key checks); live and GitHub parts wait for P3-08 and H3 |

**Phase 4 (from 2026-11-28 08:10 UTC, L235: G3 waits only on user items; owners by L237: Person 1's session under the D15 fallback, as in Phase 3).** Agents work on local branches and do not push (L227).

| Task | What | Owner | Status |
|---|---|---|---|
| P4-01 | Guardrails v2 | Person 1 | merged 27e0257 and 39507e0 (5 review rounds; L243, L246, L248, L249) |
| P4-02 | Kill switch v2 | Person 1 | merged 9e3c178, aed19a2 and the K10 fix 80bc599; P4-02b (`drill kill`) merged ba82844; live G4 drill 20/20 PASS (434fa4a) |
| P4-03 | Live monitoring v2 | Person 1 (L237) | merged b932418 and b1c7b6c |
| P4-04 | Audit v2 | Person 1 (L237) | merged 6db63c3 (4 review rounds; L244) |
| P4-05 | Reliability | Person 1 | merged 56aa000 (3 review rounds) |
| P4-06 | Reliability matrix and K-tests | Person 1 (L237) | merged de47754; every matrix row passes (K15 fixed by P4-10a, a19e601) |
| P4-07 | Red team and independent safety audit | Person 1 (fresh agents) | done: 4 group attacks f4b8cfa; 9 live attacks babaf25; independent audit fc0e873, re-rated after P4-10c dfe2f20: MET 23, PARTLY 2 (GUARD-4 waits on H3; KILL-4 live push/PR in flight waits on P2-20), NOT MET 0 |
| P4-08 | Trap Pack full run and POL-27 export gate | Person 1 (L237) | POL-27 gate merged 6bd6352 and 8431ea6 (L242, L247, L250); the Trap Pack run waits for the file (user) |
| P4-INT | Integration of P4-01 to P4-08 | Person 1 (Opus) | merged fa3388a; fresh review MERGE |
| P4-10 | Fix findings, report, G4 | Person 1 (lead) | done: P4-10a, P4-10b, P4-10c (in, act, act3, ops, orch, rec, rec2, rec3) merged after fresh reviews; decisions L256-L263; G4 report in PHASE_REPORTS.md: NOT PASSED (Trap Pack file, H3, P2-20), no tag |
| P2-15b | ADV-03 browser test | Person 1 (L218) | merged 8330bb0 (ADV-03 browser test passes, L219) |

**Phase 5 (started 2026-11-28 22:45 UTC under L-K10; G4 not passed)**

| ID | Task | Owner now | Status |
|---|---|---|---|
| P5-01 | Measurement runs, n = 2, held-out revealed first | Person 1 | **steps 1 and 2 done** (L-L21): the tuned set on the frozen configuration (34 live runs: fixes 10 of 10; correct stops 14 of 14 by outcome and 12 of 14 by the full pass criteria, because S11's report quotes one position only; S09/S13/S15 6 of 6; 0 counted DENYs; 34 of 34 keyed verify; clause-by-clause check in `docs/verification/P5-01_pass_criteria.md`), the routing comparison (Sonnet fixer kept, L275), and the freeze. `docs/results/PHASE5_RESULTS.md`. **Step 3 waits for the hand-over** (signal on the P2-20 row). Tools ready: `scripts/heldout_reveal_check.py`, `scripts/heldout_sandbox_check.py`, the `roombook-s17` to `s19` registry entries |
| P5-02 | Demo workflow on GitHub × 3 | Person 1's session runs it (11 rule 5, option (a)) | planned: waits for H3 and P5-02a; runbook draft on Ruthler's `p2/P5-02` |
| P5-02a | GitHub issue trigger: a polling command over `make_github_issue_intake()` (Person 2's Q3) | Person 1 | merged d0f7757: `sentinel serve --github` (POL-26 unchanged; nothing while killed; after rearm only issues labelled after `kill.rearmed`, L267); review P5-02ar round 3 MERGE |
| P5-03 | Adversarial workflow S08, S09, S10 and the monitoring check | Person 1's session runs it | planned: waits for H3; D-1 approved (L265); runbook draft on `p2/P5-03` |
| P5-04 | Kill switch on a real run; drill × 10 | Person 1 | done as far as the local forge allows: the G4 drill at the model point (20 of 20), the live kills at five more points, and on 2026-11-29 the drill's push point on the frozen configuration: **9 of 9 PASS** over both channels (`docs/verification/P5-04_drill_push_point.md`). 11 of the 20 attempts stopped at triage before the point: the drill ingests S01's text through the Phase 2 intake, a finding to fix after the held-out runs. KILL-4 stays PARTLY MET: no kill landed while a push or PR request was in flight |
| P5-05 | Judge simulation | Person 1's session runs it (option (a)) | in progress: a preliminary simulation, no live runs (`docs/reviews/P5-05pre_judge_scorecard.md`: provisional 2.95 of 5, bonus 4 of 4); its 18 README bugs fixed in the DRAFT README (L-L9, Person 1); the formal run, with live runs, waits for P2-20 and P3-08 |
| P5-06a | Phase 4 deferred Lows (RT-AUD-02, RT-AUD-03, K2 call sites, RT-ACT-03, RT-ACT-20, F2 `memfd_create`, the doctor's short-token warning) | Person 1 | merged, with P5-06b (CLI), P5-06c (traces CI's scan accepts, L268) and P5-06d (the gate allows only the API's opaque thinking fields); P5-06e (clearer CLI messages) claimed, branch p1/P5-06e |


