# Person 2 status and coordination note

> **Last updated: 2026-11-29 07:49 UTC**, by Person 2's session, on base `origin/main` `37e0eb4`. Publication checkpoint authorized by Ruthler.
>
> **Roles:**
> - This file is Person 2's coordination note for Person 1. It reports Person 2's work, findings and questions.
> - It does not replace the task board `NOTE_FOR_RUTHLER.md` (D18), where ownership and claims live. Where the two differ, the board wins.
> - The tracking files (`COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md`, `REQUIREMENTS_TRACKER.md`) stay with the gate closer (11 rule 7). Proposed changes to them are listed here.
>
> **What it never contains:** credentials, tokens, P2-20 sealed content, prompt material, or Trap Pack content.
>
> **Status words:** "pushed" means on a remote `p2/` branch, not merged. "Merged" means on `origin/main`. "Local" means committed but not pushed. Local test runs are never reported as CI.

## 0. Changes since the last note (2026-11-28 21:57 UTC)

- **Person 1 merged this note** (`dffe85d`, merge `4830d60`) and answered all four questions on the board (§0):
  - Q1 approved as **L264** (P2-20 checks on host Python 3.12 in the jail); Person 1 says go ahead with M6.
  - Q2 approved as **L265** (D-1, the combined sandbox fixture), with a re-check of the offline checks on the seeded tree before the first live run.
  - Q3 done by Person 1 as **P5-02a**, merged `d0f7757`: `sentinel serve --github`. After a rearm, only issues labelled after `kill.rearmed` are admitted (L267).
  - Q4 done (`1e9f51d`, R-22, R-23 and the LLMS row).
  - F2, F3, F6 taken by Person 1 for P5-04 and P6-01 (F2: `doctor` now checks `os.memfd_create`, P5-06b). F7 agreed: a public sandbox repository holding only the fictional fixture.
- **Person 1's overnight progress (94 commits, `4a0ecd3..558ed71`):** G4 report NOT PASSED, no tag (6 of 9 conditions; waits on the Trap Pack file, H3 and P2-20); Phase 5 started under L-K10; P5-02a, P5-06a to P5-06e merged; P5-05 preliminary judge simulation (provisional 2.95 of 5, bonus 4 of 4, no live runs); DRAFT README fixed from its 18 findings; P6-04 early secret and private-data scan; two live S02 traces committed for keyless replay. Person 1's session now runs P5-01 baselines, DRAFT `SAFETY.md` and `AGENT.md`, the P6-02 claims audit, P6-03 cold start and P6-06 traces. **The board says the user decides in a few hours if P2-20 has not moved.**
- **Runbooks refreshed** for these answers (P5-02: step 0 `serve --github`, L267; P5-03: D-1 approved, new precondition A0).
- **Private-data fix before the push:** the P5-02 draft named a personal GitHub login as the sandbox owner. It is now the placeholder `<owner>/<repo>`. The unpublished commits that held it were replaced by one commit with the identical final tree, so the login is not in the pushed history. Nothing published was rewritten.

## 1. Current status

### Completed
| Task | Result | Evidence |
|---|---|---|
| HANDOFF §10 sign-off | Pushed; wording confirmed by Ruthler personally on 2026-11-29 | `p2/HANDOFF-signoff` `00d4d67` |
| P5-02 runbook | Draft pushed, refreshed for `serve --github`; **not yet run against GitHub** (H3) | `p2/P5-02` `3699bc4` |
| P5-03 runbook | Draft pushed, D-1 approved (L265); **not yet run against GitHub** (H3) | `p2/P5-03` `735a925` |
| Board rows for Person 2 | Pushed, updated after Person 1's answers | `p2/board-updates` `d44ff47` |
| This note | Merged earlier (`dffe85d`); this update pushed | `p2/PERSON2-STATUS` |
| P2-20 dispatcher preparation | Done (local, outside the repository); 23 of 23 isolation checks pass | Previous note §4 |
| P2-00 tools (L167 catalogue, L175 verbatim check) | Done (local tools, outside the repository) | Synthetic self-test only |

### Pending (waiting on an input)
| Task | Waits on |
|---|---|
| P2-20 writer | **M6 only**: Ruthler's own login in a separate terminal (the decision is in: L264) |
| P2-00 Trap Pack catalogue | The pack file (M2) |
| H3 sandbox repository and token | Ruthler's GitHub steps (M1) |
| P5-02, P5-03 live runs | H3; Person 1's session runs them (option (a)) |
| H5, H6 | M4, M5 |

### Blocked
None on Person 1. Everything open waits on a manual action of Ruthler's (§6).

## 2. Decisions required from Person 1

None open. Q1–Q4 are answered (§0). Merging the four pushed branches is Person 1's (11 rule 3). Each is a docs-only change that merges cleanly into `origin/main` `37e0eb4`, alone and all four together.

## 3. Engineering findings

| ID | Finding | Status |
|---|---|---|
| F1 | No trigger for the GitHub issue intake | Resolved by P5-02a (`d0f7757`) |
| F2 | `os.memfd_create` missing on some CPython 3.12 builds | With Person 1 (P5-06b `doctor` check merged; README in P6-01) |
| F3 | K07 test failed once under load | With Person 1 (P5-04) |
| F4 | GitHub mode serves one repository | Resolved by D-1 (L265) |
| F5 | `llms.txt` prize change | Resolved by Q4 (`1e9f51d`) |
| F6 | `trap run` path and README draft | With Person 1 (P6-01) |
| F7 | Rulesets on a private repository need a paid plan | Agreed: public sandbox repository, fictional fixture only |
| F8 (new) | CI: every job of every run since at least 2026-11-28 18:07 UTC, including Person 1's `main` pushes (latest `558ed71`, run 46235899146), was not started: "recent account payments have failed or your spending limit needs to be increased" | Account billing; nobody may claim CI passed. Not a code issue |

## 4. Validation results (local only; GitHub Actions did not start any job, F8)

| Check | Result | When and where |
|---|---|---|
| Full suite, `uv run pytest -q` on `origin/main` `558ed71` merged with all four pushed branches | **10440 passed, 0 failed**, 82 skipped (Docker absent), 13 deselected (`live`, `browser`), 20 xfailed (each an accepted residual naming its decision), 1176 s | 2026-11-29; CPython 3.12.14; no Docker |
| Lint, `uv run ruff check .` | All checks passed | 2026-11-29 07:2x UTC |
| Secret scan, gitleaks 8.30.1, each branch's range `origin/main..<branch>` and `--staged` before every commit | No leaks found (all five) | 2026-11-29 |
| Private-data grep of every added line in every pushed commit (home and mount paths, email addresses, the personal login) | 0 hits after the P5-02 fix (§0) | 2026-11-29 |
| Authorship of every pushed commit | Author and committer are Ruthler's configured identity; no trailers; no AI attribution in messages or added lines | 2026-11-29 |
| Integration | All four branches merge into `origin/main` and with each other without conflict. `37e0eb4` (PR #2 and #3, the old `Ruthler` branch, merged by Person 1 at 07:33 UTC) changes no file; each branch merged it before the push | 2026-11-29 |
| Docker | Not installed on Ruthler's machine; Docker tests skipped, not passed | M3 |

## 5. Git status (2026-11-29)

| Branch | Remote commit | Content | State |
|---|---|---|---|
| `p2/HANDOFF-signoff` | `00d4d67` | Sign-off line, `HANDOFF_RUTHLER.md` | Pushed, for Person 1 to merge |
| `p2/P5-02` | `3699bc4` | `docs/runbooks/P5-02_demo_runs.md` | Pushed, for Person 1 to merge |
| `p2/P5-03` | `735a925` | `docs/runbooks/P5-03_adversarial_runs.md` | Pushed, for Person 1 to merge |
| `p2/board-updates` | `d44ff47` | Person 2 rows in `NOTE_FOR_RUTHLER.md` | Pushed, for Person 1 to merge |
| `p2/PERSON2-STATUS` | this update | This note | Pushed, for Person 1 to merge |

Each branch was synced with a merge of `origin/main` (no rebase). No force-push; no PR opened; nothing merged into `main` by Person 2. The earlier recorded hashes changed only by those merges, by the refresh commits, and by the P5-02 replacement (§0).

## 6. Manual actions required from Person 2 (Ruthler)

| ID | Action | Time |
|---|---|---|
| **M6 (first)** | **P2-20 writer:** in a separate terminal, run the dispatcher's `run_login.sh` (log in inside the jail, type no task), then `run_writer.sh`. The board says the user decides soon if P2-20 has not moved | ~5 min, then wait |
| M1 | **H3:** public sandbox repository (F7), read-only workflow permissions, seeded fixture plus the S08 and S09 bug commits (D-1, L265), ruleset on `main`, a fine-grained token for that repository only into `.env`; then the repository name (never the token) to Person 1 | ~30 min |
| M2 | **P2-00:** save the official Trap Pack into a new folder outside every git tree, without opening any file; give the folder name to the session | ~10 min |
| M9 | Before 2026-11-29 14:00 UTC: the three P5-02 demo issues, label applied last (L-H5), after `serve --github` runs (P5-02 runbook step 0) | ~10 min |
| M3 | Docker (`docker.io`, `docker-buildx`; the `docker` group is root-equivalent) | ~10 min |
| M4 | H5: post the drafted scoring question on Discord | ~5 min |
| M5 | H6: install OBS and make a 10-second test recording | ~10 min |
| M10 | Billing for GitHub Actions on the repository owner's account (F8), if CI evidence is wanted | Owner's call |

## 7. Next steps (prioritized)

- [ ] **1. P2-20:** M6 → post-run checker → backup archive and hash → `fixtures/heldout/SHA256SUMS` on `p2/P2-20` → one-file commit (local until the next publication checkpoint).
- [ ] **2. H3 (M1)** → a refresh of the P5-02 and P5-03 runbooks with the real names → A0 offline re-check on the seeded tree.
- [ ] **3. P2-00 (M2)** → the catalogue on `p2/P2-00`.
- [ ] **4. P5-02 and P5-03 readiness:** keep the runbooks matched to `main` as Person 1 changes the CLI.
- [ ] **5. Phase 6:** review Person 1's DRAFT `SAFETY.md` and `AGENT.md` once they land on `main` (findings under `docs/reviews/`); P6-01 final pass after G5.
- [ ] **6. Phase 7:** H6 (OBS) before any recording; the video starts only on the user's instruction.
