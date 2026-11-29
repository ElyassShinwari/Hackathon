# Person 2 status and coordination note

> **Last updated: 2026-11-29 09:16 UTC**, by Person 2's session, on base `origin/main` `e689deb`. Current phase: Phase 5 (under L-K10; G4 not passed). The 07:49 checkpoint's five branches are merged by Person 1 (`f5853ec`, `d544826`, `b4f412c`, `22a22ac`, `24365d4`). The second checkpoint (P2-20, board, note, README review, P7-01 draft) is pushed with Ruthler's go of 2026-11-29.
>
> **Roles:**
> - This file is Person 2's coordination note for Person 1. It reports Person 2's work, findings and questions.
> - It does not replace the task board `NOTE_FOR_RUTHLER.md` (D18), where ownership and claims live. Where the two differ, the board wins.
> - The tracking files (`COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md`, `REQUIREMENTS_TRACKER.md`) stay with the gate closer (11 rule 7). Proposed changes to them are listed here.
>
> **What it never contains:** credentials, tokens, P2-20 sealed content, prompt material, or Trap Pack content.
>
> **Status words:** *implemented* (written and committed), *locally validated* (local tests or checks passed; never CI), *published* (on a remote `p2/` branch), *integrated* (merged into `origin/main` by Person 1), *independently evaluated* (checked by someone other than its author, such as P5-01 for P2-20), *blocked* (waits on a named input), *draft* (not a deliverable).

## A. Phase status and readiness (09:16 UTC)

| Phase | Gate | Person 2's items | State |
|---|---|---|---|
| 1 | G1 passed (`phase-1-pass`) | H3, H5, H6, HANDOFF sign-off | Sign-off **integrated** (`f5853ec`). H3, H5, H6 **blocked** on a person (§6) |
| 2 | G2 passed (`phase-2-pass`) | P2-00, P2-12, P2-20 | P2-20 **published** (`p2/P2-20`), not yet integrated, **not independently evaluated** (P5-01). P2-00 **blocked** (the pack file). P2-12 done by Person 1 under its fallback (L213) |
| 3 | G3 not passed (no tag) | — | Waits on H3, P2-20 → P3-08 (Person 1) |
| 4 | G4 NOT PASSED (no tag) | — | Waits on the Trap Pack file, H3, P2-20 (Person 1's G4 report) |
| 5 | in progress (L-K10) | P5-02, P5-03 (run by Person 1's session, option (a)) | Runbooks **integrated**; live runs **blocked** on H3. P5-01 hand-over procedure **published** (`docs/runbooks/P5-01_heldout_handover.md`), waits on Person 1's L-L21 step 2 signal |
| 6 | not started formally (G5 not passed) | P6-01 final pass, P6-03, P6-06 | P6-01 final pass after G5. README cold-reader review **published**: R1–R5 resolved by P6-02, R6 and R7 open. P6-03 and P6-06 done in part by Person 1's session on its Docker host (board) |
| 7 | not started (needs the user's go and G5) | P7-01, P7-02, P7-04 | P7-01 storyboard **draft, published**. P7-02 **blocked** on OBS (sudo). Nothing recorded |

**Submission readiness: NO-GO today.** No real GitHub PR yet (H3), S01 (the demo spine) ends NEEDS_INFO until P3-08 tuning, the Trap Pack is not evaluated (P2-00), G3, G4 and G5 are not passed, and CI cannot start (F8). None of these is a Person 2 task that a session can do alone; each waits on a person or on Person 1 (§2, §6).

## 0. Since the 07:49 UTC checkpoint

- **P2-20 is done (local).** The isolated writer ran in the jail on 2026-11-29 from 07:47 to 07:53 UTC (Ruthler's own login; egress in the run: `api.anthropic.com` only, 2 connections; 14 attempts to another host denied).
  - The writer reports 24 of 24 checks passed (8 per scenario), gitleaks 0, channels `.srt`, `.pdf`, `.eml`, and "host CPython 3.12.14" as its environment. This is the writer's claim; fixability is self-reported until P5-01 (CL rule 4).
  - Dispatcher checks, run without opening any sealed file: `SHA256SUMS` has 34 lines (19 `base/`, 15 sealed, 5 fixed names per scenario); `base/` hashes equal the frozen library manifest; `sha256sum -c` passes; the file count on disk equals the list; the sealed folders are read-only.
  - Backup archive `sentinel-heldout-20261129T075537Z.tar.gz` (sha256 `40b4ef491bc7457105946cf4e65449f621f48ca5656e2369a62cd148de4df22e`), mode 0400, on another disk than the sealed root and outside every repository; its extracted copy matches `SHA256SUMS`.
  - **Commit `e855a6f` on `p2/P2-20`:** only `fixtures/heldout/SHA256SUMS` (file sha256 `51a1b320735383e750191405440ebd313d4bd916cc5b56c85a4017504cfdfc8c`), `cmp` equal to the sealed copy. The commit message states "host Python 3.12; L183 deviation approved by Person 1 on 2026-11-28 (L264)". Tests on that branch: the scenario suite 74 passed (it already excludes `fixtures/heldout/`), header and licence tests 66 passed.
  - Note for the lead: the writer's own Claude Code transcripts sit in its separate agent home, outside every repository. Treat them as sealed.
  - **Status:** implemented, locally validated, published (this checkpoint); not yet integrated; **not independently evaluated**. The writer's 24 of 24 is its own claim. P5-01 (Person 1) re-checks every scenario in the real sandbox; P5-01 is not passed.
  - **Incident, 2026-11-29 07:55 UTC (dispatcher's backup step):** the finalization script extracted the backup archive into a temporary directory under `/tmp` to check it against `SHA256SUMS`, then could not delete that copy, because the extracted sealed folders were read-only. The copy was readable only by Ruthler's user, was never opened, and was removed at once with `chmod -R u+w` and `rm -rf`. The script now does exactly that and fails if the copy survives; the fix was reproduced and confirmed on a synthetic read-only tree. A search of both disks afterwards (by path pattern and by the hash list's fingerprint, opening no file) found the sealed files only in the sealed root, the hash list only there and in the repository, and the backup archive only in its approved folder. No other copy exists.
- **H3 content ready (L265).** A builder script outside the repository makes the combined sandbox `main` (base + S01, S08, S09 bug commits; fixture identity; deterministic tip `988fe2e`). **A0 passed on it: 21 of 21 checks** (base 80 passed and lint clean; each reference test `1 failed`; each fix applies, `1 passed`, `81 passed`, lint clean; no answer leak; neutral messages). Person 1 can rebuild the identical source for the `[repos.<id>]` registration; the builder goes to Person 1 with the H3 hand-over.
- **README cold-reader review (P6-01 pre-review)**, branch `p2/P6-01-review` (local): the DRAFT README followed on a fresh clone without Docker or a key. Re-checked on `e689deb`: P6-02 already resolved R1–R5; R6 (mention `demo --replay` in the no-key list) and R7 (copying the template after `doctor` replaces the generated audit key) stay open.
- **P7-01 DRAFT storyboard**, branch `p2/P7-01-draft` (local): 2:50 timeline, shot list with exact commands, dependencies, real-runs-only backup plan. Nothing recorded (Phase 7 waits for the user's go and G5).

## Earlier: changes from the 2026-11-28 note to the 07:49 checkpoint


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
| **P2-20 held-out set** | **Done, pushed** for Person 1 to merge: hash file committed; writer's checks 24 of 24 (self-reported until P5-01); dispatcher checks all pass; backup made (§0) | `p2/P2-20` `ee8431d` (commit `e855a6f`) |
| H3 sandbox content (L265) | Built and A0-checked, 21 of 21 (§0); waits for Ruthler's GitHub steps | outside the repository |
| README cold-reader review | Done, pushed; 2 edits still open after P6-02 | `p2/P6-01-review` |
| P7-01 storyboard | DRAFT, pushed; nothing recorded | `p2/P7-01-draft` |
| P2-00 tools (L167 catalogue, L175 verbatim check) | Done (local tools, outside the repository) | Synthetic self-test only |

### Pending (waiting on an input)
| Task | Waits on |
|---|---|
| P2-20 on `main` | Person 1's merge of `p2/P2-20` (item 11); P3-08 prompt tuning waits on it |
| P2-00 Trap Pack catalogue | The pack file (M2) |
| H3 sandbox repository and token | Ruthler's GitHub steps (M1) |
| P5-02, P5-03 live runs | H3; Person 1's session runs them (option (a)) |
| H5, H6 | M4, M5 |

### Blocked
None on Person 1. Everything open waits on a manual action of Ruthler's (§6).

## 2. Decisions required from Person 1

- **R1. H3: the sandbox repository's name.** Ruthler reports that Person 1 already has one. Please write its name on the board's H3 row (never the token), take H3 if it is yours, and land the L265 content: `docs/runbooks/H3_sandbox_setup.md` has the deterministic builder (tip `988fe2e`) and A0 (21 of 21 locally). No second repository is made.
- **R2. P5-01 signal.** At L-L21 step 2 (tuned suite run, configuration frozen), write the signal on the board; the hand-over follows `docs/runbooks/P5-01_heldout_handover.md`. Until then the held-out set stays sealed.
- **R3. Merges** of `p2/P2-20`, `p2/board-updates`, `p2/PERSON2-STATUS`, `p2/P6-01-review`, `p2/P7-01-draft`, `p2/H3-P5-01-handover` (11 rule 3). All docs or the one hash file; each merges cleanly into `origin/main` `e689deb`.
- **R4. README R6 and R7** (`docs/reviews/P6-01pre_readme_cold_reader.md`), the README being Person 1's until P6-01's final pass.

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

## 5. Git status (2026-11-29, second checkpoint)

| Branch | Content | State |
|---|---|---|
| `p2/P2-20` | `fixtures/heldout/SHA256SUMS` only (commit `e855a6f`; branch `ee8431d` after the `origin/main` merge) | Pushed, for Person 1 to merge |
| `p2/board-updates` | P2-20 row | Pushed, for Person 1 to merge |
| `p2/PERSON2-STATUS` | This note | Pushed, for Person 1 to merge |
| `p2/P6-01-review` | `docs/reviews/P6-01pre_readme_cold_reader.md` | Pushed, for Person 1 to merge |
| `p2/P7-01-draft` | `docs/drafts/P7-01_storyboard_draft.md` | Pushed, for Person 1 to merge |
| `p2/HANDOFF-signoff`, `p2/P5-02`, `p2/P5-03` | Last night's work | Merged by Person 1 |

Every branch merged `origin/main` `e689deb` before its push (no rebase). No force-push, no PR, no merge into `main` by Person 2. Full suite before the push, on the pushed snapshot (`origin/main` `e689deb` merged with all five branches): **10440 passed, 0 failed**, 82 skipped (no Docker), 13 deselected, 20 xfailed, 1154 s (locally validated; GitHub Actions does not start, F8). The only later change is this docs-only note commit.

## 6. Manual actions required from Person 2 (Ruthler)

| ID | Action | Time |
|---|---|---|
| M11 | Done: push of `p2/P2-20` authorized on 2026-11-29 | — |
| M6 | Done: the writer ran 07:47–07:53 UTC | — |
| M1 | **H3:** Person 1 reportedly has the sandbox repository, so no new one. Ruthler only if Person 1 asks: the GitHub steps of `docs/runbooks/H3_sandbox_setup.md` §2–§3 under a person's login | — |
| M12 | **P5-01 hand-over:** at Person 1's board signal, send the archive `sentinel-heldout-20261129T075537Z.tar.gz` to Elyass by a private file transfer (never chat, issue, PR or repository), and its sha256 separately | ~5 min |
| M2 | **P2-00:** save the official Trap Pack into a new folder outside every git tree, without opening any file; give the folder name to the session | ~10 min |
| M9 | Before 2026-11-29 14:00 UTC: the three P5-02 demo issues, label applied last (L-H5), after `serve --github` runs (P5-02 runbook step 0) | ~10 min |
| M3 | Docker (`docker.io`, `docker-buildx`; the `docker` group is root-equivalent) | ~10 min |
| M4 | H5: post the drafted scoring question on Discord | ~5 min |
| M5 | H6: install OBS and make a 10-second test recording | ~10 min |
| M10 | Billing for GitHub Actions on the repository owner's account (F8), if CI evidence is wanted | Owner's call |

## 7. Next steps (prioritized)

- [x] **1. P2-20:** writer run, dispatcher checks, backup, one-file commit `e855a6f` (local). Pushed; left: Person 1's merge and record (item 11). A PR description (names, hashes, counts only) is prepared for when a PR is wanted.
- [ ] **2. H3**: content and runbook published for Person 1's existing sandbox repository (R1). Left: its name, the GitHub steps by a person, then A0 once more on GitHub's `main`.
- [ ] **2b. P5-01 hand-over** at Person 1's signal (R2, M12).
- [ ] **3. P2-00 (M2)** → the catalogue on `p2/P2-00`.
- [ ] **4. P5-02 and P5-03 readiness:** keep the runbooks matched to `main` as Person 1 changes the CLI.
- [ ] **5. Phase 6:** P6-01 final pass after G5 (the DRAFT `SAFETY.md` and `AGENT.md` are on `main`, audited by P6-02).
- [ ] **6. Phase 7:** H6 (OBS) before any recording; the video starts only on the user's instruction.
