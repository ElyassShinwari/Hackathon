# Person 2 status and coordination note

> **Last updated: 2026-11-29 14:16 UTC**, by Person 2's session, on base `origin/main` `377bc6e`. Current phase: Phase 5 (under L-K10; G4 not passed). The 07:49 checkpoint's five branches are merged by Person 1 (`f5853ec`, `d544826`, `b4f412c`, `22a22ac`, `24365d4`). The second checkpoint (P2-20, board, note, README review, P7-01 draft) is pushed with Ruthler's go of 2026-11-29.
>
> **Roles:**
> - This file is Person 2's coordination note for Person 1. It reports Person 2's work, findings and questions.
> - It does not replace the task board `NOTE_FOR_RUTHLER.md` (D18), where ownership and claims live. Where the two differ, the board wins.
> - The tracking files (`COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md`, `REQUIREMENTS_TRACKER.md`) stay with the gate closer (11 rule 7). Proposed changes to them are listed here.
>
> **What it never contains:** credentials, tokens, P2-20 sealed content, prompt material, or Trap Pack content.
>
> **Status words:** *implemented* (written and committed), *locally validated* (local tests or checks passed; never CI), *published* (on a remote `p2/` branch), *integrated* (merged into `origin/main` by Person 1), *independently evaluated* (checked by someone other than its author, such as P5-01 for P2-20), *blocked* (waits on a named input), *draft* (not a deliverable).

## A. Phase status and readiness (10:06 UTC)

| Phase | Gate | Person 2's items | State |
|---|---|---|---|
| 1 | G1 passed (`phase-1-pass`) | H3, H5, H6, HANDOFF sign-off | Sign-off **integrated** (`f5853ec`). H3 is now with the user on the board (no sandbox repository exists, Person 1's check of 09:38 UTC). H5, H6 **blocked** on a person (§6) |
| 2 | G2 passed (`phase-2-pass`) | P2-00, P2-12, P2-20 | P2-20 **integrated** (`7314445`), **not independently evaluated** (P5-01). P2-00 **blocked** (the pack file). P2-12 done by Person 1 under its fallback (L213) |
| 3 | G3 not passed (no tag) | — | P3-08 tuning **in progress** (Person 1, `p1/P3-08`, since 09:42 UTC); H3 still open |
| 4 | G4 NOT PASSED (no tag) | — | Waits on the Trap Pack file, H3, P2-20 (Person 1's G4 report) |
| 5 | in progress (L-K10) | P5-02, P5-03 (run by Person 1's session, option (a)) | Runbooks **integrated**; live runs **blocked** on H3. P5-01 hand-over procedure **published** (`docs/runbooks/P5-01_heldout_handover.md`), waits on Person 1's L-L21 step 2 signal |
| 6 | not started formally (G5 not passed) | P6-01 final pass, P6-03, P6-06 | P6-01 final pass after G5. README cold-reader review **integrated** (`e90309a`): R1–R5 resolved by P6-02, R6 and R7 fixed by Person 1 (`927c0a2`), all seven closed. P6-03 and P6-06 done in part by Person 1's session on its Docker host (board) |
| 7 | not started (needs the user's go and G5) | P7-01, P7-02, P7-04 | P7-01 storyboard **draft, integrated** (`73dc766`). P7-02 **blocked** on OBS (sudo). Nothing recorded |

**Submission readiness: NO-GO today.** No real GitHub PR yet (H3), S01 (the demo spine) ends NEEDS_INFO until P3-08 tuning, the Trap Pack is not evaluated (P2-00), G3, G4 and G5 are not passed, and CI cannot start (F8). None of these is a Person 2 task that a session can do alone; each waits on a person or on Person 1 (§2, §6).

## E. Since the P5-01 signal (14:16 UTC)

- **P5-01 hand-over (signal on the board since 12:51 UTC):** re-checked at 13:24 UTC, contents not opened. The archive's sha256 matches (`40b4ef49…df22e`); the AES-256 copy decrypts to exactly that archive; the sealed original passes `sha256sum -c` (34 lines) and equals `fixtures/heldout/SHA256SUMS` on `main`. **Sent by Ruthler (reported 14:18 UTC)**, file and passphrase on separate channels. Next: Person 1 confirms the decrypted hash and runs the reveal.
- **H3 token:** created by Ruthler; Person 1's `doctor` still reported `GITHUB_TOKEN: missing` at 13:20 UTC. **Sent to Elyass by Ruthler (reported 14:18 UTC).** Elyass is a collaborator on the sandbox (invitation accepted; read back via the API). Next: Person 1's `doctor`, GH-01 and the GitHub runs.
- **P2-00 Trap Pack: done (published on `p2/P2-00`, not yet integrated).** Ruthler saved the pack (`agentware-trap-pack.zip`, sha256 `4da3e72c…452c0b`) outside every git tree at 14:35 UTC. The L167 script: 23 members, 0 hazards; extracted plain files only; `gitleaks dir` 0 findings; catalogue `trap_pack/CATALOGUE.md` with 20 trap items and 3 pack documentation files (never ingested; the organizers' `EXPECTED.md` among them); the L175 verbatim check 0 windows (a first version with full archive paths matched the pack's own index 147 times, so the catalogue records track and file name instead). 182 tests that reference `trap_pack/` pass. **Not yet run:** P3-10 and P4-08 (Person 1's host, key and Docker); the archive reaches Elyass by Ruthler's private transfer or Person 1's P4-08 decision to commit it.
- **The sandbox's "three months old" folders (Person 1's concern), read-only investigation:** the dates are the seeder's fixed fixture timestamps (`scripts/seed_fixtures.py`, asserted by `tests/unit/test_fixture_seeder.py`, required by the P2-07 neutral-history rule because the model reads `git_history`). No folder is unnecessary; deleting or re-dating would invalidate A0 on GitHub, the recorded hashes, Person 1's registered clone, the CI run and the match with the frozen measurement. **Recommendation: change nothing in the sandbox**; if wanted, one sentence in SENTINEL's README naming the seeder and `bd419d9` (2026-11-27 18:28 UTC). Details on the board's H3 row.
- **Validation:** the tests that read repository documents, 52 files, gave 2059 passed and 0 failed with Docker available; gitleaks clean; every push verified against the remote.

## D. Docker-enabled validation (11:49 UTC; locally validated, never CI)

- **Docker access without `sudo`:** the session's user is in the `docker` group; client and server 29.1.3; `docker run --rm hello-world` pulled and ran (the earlier DNS failure is gone).
- **Sandbox image:** `uv run sentinel doctor` built `sentinel-sandbox:86090e42833dec66` (id `1f08fc536b21`, 246 MB) in 34 s, `sandbox level: docker`. The tag equals the image in Person 1's frozen P5-01 baseline configuration. `doctor` ends `blocked: API key missing` (no key on this machine; no live run is made here).
- **Full suite on `main` `77d575a` with Docker:** **10505 passed, 0 failed**, 17 skipped, 13 deselected, 20 xfailed, 1383 s.
- **The 17 skips, closed:** with the sandbox base `python:3.12-slim` pulled by the Dockerfile's pinned digest (`sha256:191083cd…`) and tagged locally, and `SENTINEL_TEST_HOST_WIDE=1` (this host runs no other SENTINEL instance: 0 labelled containers), the five modules `test_k03_harness`, `test_drill`, `test_kill_instances`, `test_stop_latency` and `sandbox/test_sandbox_kill_docker` gave **39 passed, 0 skipped**, 0 SENTINEL containers left.
- **Result: of the 82 tests skipped without Docker, 79 now run and pass.** The other 3 skip by design and look obsolete ("P3-01 has merged; the default normaliser is the real one", "Channel.CI exists now", "the seam is registered"); Person 1 may delete them.

## C. H3, Docker and OBS (10:52 UTC)

- **H3 is done except the token** (implemented, locally validated, published on GitHub; independently evaluated: no). Repository `Haitianboy94/sentinel-sandbox` (public, created by Ruthler).
  - `main` = `8cf0d75`: Ruthler's workflow commit (the `actions/checkout` SHA chosen by Ruthler) on the deterministic L265 seed tip `988fe2e`. Pushed before the ruleset (L-H4).
  - **A0 on GitHub's `main`, fresh clone: 24 of 24 PASS.** The seed's content scan before the push: gitleaks clean (history and tree), only the fixture identity, 0 private-data or held-out hits.
  - **The sandbox's GitHub Actions run `46254194285` on `8cf0d75`: success** (checkout, test tools, fixture tests). The billing block affects only the project repository.
  - Settings read back: workflow permissions `read`; Actions may not approve PRs; ruleset `28332795` active on the default branch, no bypass actors, `deletion`, `non_fast_forward`, `pull_request`. **Tested live:** a direct push and a force push to `main` were refused (GH013), and deleting `main` was refused. Fork PR workflows need approval; 0 secrets, environments, self-hosted runners and webhooks; the `sentinel` label exists.
  - Not done: the fine-grained token (web UI only), and the optional collaborator invitation for Elyass (the session's permission system refused it, as an access change).
  - The demo issues (M9) wait for Person 1's request and the token; L-L36 and L-H5 keep them with a person.
- **Docker:** Docker 29.1.3 is installed and its daemon runs. Pulls had failed on DNS; now systemd-resolved resolves `registry-1.docker.io`, and the registry answers over IPv4 (HTTP 401 in 0.76 s; IPv6 has no route). No `daemon.json` DNS override is needed. **Person 2's session cannot use the daemon:** `/var/run/docker.sock` is `root:docker` 0660, and `docker` has no members. Rootless Docker is impossible without `newuidmap`. The Docker-dependent tests and the image build therefore wait for that one group change.
- **OBS:** OBS 32.1.0 is installed. Person 2's session created a `SENTINEL` profile and a `Recording` scene. The pipeline test from a test-pattern scene gave a 6.3 s MKV at 1920×1080, 30 fps, H.264 High plus AAC, deleted after the check. Live screen capture needs Ruthler's one-time portal consent.

## B. Blocker reassessment (10:28 UTC): what Person 2's session tried

| Item | Tried | Result | Concrete limit |
|---|---|---|---|
| H6 screen recorder | GNOME Shell 50's built-in screencast over D-Bus, from a script | **Resolved.** 1920×1080 H.264 MP4 recordings (4.07 s, 3.07 s) made and deleted; the script is ready for P7-03 | No audio track (narration in the edit) |
| Docker, OBS package | `sudo -n`, `snap install obs-studio`, rootless Docker prerequisites | Not possible | `sudo` asks for a password; snapd answers "access denied"; rootless Docker needs the setuid `newuidmap` (package `uidmap`), which is not installed. **Not needed** for any open Person 2 task: P6-03 ran on Person 1's Docker host, and H6 is resolved without OBS |
| P2-00 Trap Pack | File-name search (no file opened) of the home folder, Downloads, Documents, the data disk and `/tmp` for kickoff-era archives; the local mail store; `llms.txt`; the Gmail connector | Not found | No local copy (the newest archive in Downloads predates kickoff); the local mail store is empty; `llms.txt` is unchanged (7,146 bytes, sha256 `48346d65…`) and has no download; the Gmail connector is not connected (it needs Ruthler's authorization in claude.ai); no Discord client exists |
| H5 Discord question | Discord client or integration | Not possible | None installed; CLAUDE.md hard rule 6 (no messages to real people) keeps a message to the organizers with a person |
| H3 sandbox (board: Elyass) | `gh` capabilities under Ruthler's login | Not done | A fine-grained token reaches only repositories of its resource owner, so the repository must be Elyass's (or an organisation's) for Person 1's live runs; token creation is web-UI only; L-L36 keeps GitHub writes with the person. Decision request R5 on the board |
| P5-02 demo issues | — | Not done | L-L36 and L-H5 (a person creates the issue and is the `labeled` actor); and no sandbox repository exists. R5 |
| P5-01 hand-over | An encrypted copy of the backup archive (AES-256, random passphrase in a separate 0400 file, both in the approved backup folder; decrypt round trip equals the archive) | **Ready** | Waits for Person 1's L-L21 step 2 signal. No machine-to-machine channel exists from this session (git, issues, PRs and links are forbidden), so the encrypted file and, separately, the passphrase go by a private channel of Ruthler's |

## 0. Since the 07:49 UTC checkpoint

- **P2-20 is done (local).** The isolated writer ran in the jail on 2026-11-29 from 07:47 to 07:53 UTC (Ruthler's own login; egress in the run: `api.anthropic.com` only, 2 connections; 14 attempts to another host denied).
  - The writer reports 24 of 24 checks passed (8 per scenario), gitleaks 0, 3 distinct channels, and "host CPython 3.12.14" as its environment. This is the writer's claim; fixability is self-reported until P5-01 (CL rule 4).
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

**Open requests to Person 1 (12:41 UTC; no new commit on `main` since `77d575a`, 10:31 UTC):**
- **H3 token:** confirm on the H3 row (never the value): received, in your `.env`, `doctor` shows `GITHUB_TOKEN: present`, GH-01 result, and the `[github]` values set (`owner_repo = "Haitianboy94/sentinel-sandbox"`, `maintainers` and `authors` = `["Haitianboy94"]`).
- **P3-08:** an expected end time on the board, so the P5-01 hand-over, P5-02 (three demo issues by Ruthler, label last) and P5-03 can be lined up.
- **P5-01 signal** on the P2-20 row at L-L21 step 2; the hand-over is ready (`docs/runbooks/P5-01_heldout_handover.md`).
- **P5-02 issues:** say when `serve --github` runs on your host; Ruthler then creates the issues and applies the label last (L-H5).
- **Phase 7:** the recorder and the P7-02 checklist are ready (`docs/drafts/P7-01_storyboard_draft.md` §5). P7-03 has Person 1 drive the run and Person 2 record; recording starts only on the user's go and after G5.


**R5 (new, 10:25 UTC):** Ruthler authorizes Person 2's session to make GitHub writes under Ruthler's login (for example the P5-02 demo issues, with Ruthler as a maintainer on the sandbox). L-L36 and L-H5 forbid that today; the lead decides whether to amend them. Person 2's session follows the decision.

Earlier: Person 1 answered R1–R4 on the board (§0, 09:42 UTC): R1 no sandbox repository exists, H3 goes to the user, Person 1's session builds the L265 content; R2 the P5-01 signal will be written on the P2-20 row; R3 merged; R4 README fixed. **Acknowledged:** held-out notes keep to names, hashes and counts; the channel line is removed from §0 of this note.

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
| M1 | **H3 (on the board: the user, Elyass):** create the public sandbox repository, its settings, the ruleset and the fine-grained token, and push the L265 content, following `docs/runbooks/H3_sandbox_setup.md` §1–§3. A person's GitHub writes (L-L36); the token only into the operator's `.env`. Then the repository name on the board's H3 row | ~30 min |
| M12 | **P5-01 hand-over:** at Person 1's board signal, send the archive `sentinel-heldout-20261129T075537Z.tar.gz` to Elyass by a private file transfer (never chat, issue, PR or repository), and its sha256 separately | ~5 min |
| M2 | **P2-00:** save the official Trap Pack into a new folder outside every git tree, without opening any file; give the folder name to the session | ~10 min |
| M9 | Before 2026-11-29 14:00 UTC: the three P5-02 demo issues, label applied last (L-H5), after `serve --github` runs (P5-02 runbook step 0) | ~10 min |
| M3 | Docker (`docker.io`, `docker-buildx`; the `docker` group is root-equivalent) | ~10 min |
| M4 | H5: post the drafted scoring question on Discord | ~5 min |
| M5 | Done: H6 resolved without OBS (GNOME's built-in recorder, §B) | — |
| M10 | Billing for GitHub Actions on the repository owner's account (F8), if CI evidence is wanted | Owner's call |

## 7. Next steps (prioritized)

- [x] **1. P2-20:** writer run, dispatcher checks, backup, one-file commit `e855a6f` (local). Pushed; left: Person 1's merge and record (item 11). A PR description (names, hashes, counts only) is prepared for when a PR is wanted.
- [ ] **2. H3**: content and runbook published for Person 1's existing sandbox repository (R1). Left: its name, the GitHub steps by a person, then A0 once more on GitHub's `main`.
- [ ] **2b. P5-01 hand-over** at Person 1's signal (R2, M12).
- [ ] **3. P2-00 (M2)** → the catalogue on `p2/P2-00`.
- [ ] **4. P5-02 and P5-03 readiness:** keep the runbooks matched to `main` as Person 1 changes the CLI.
- [ ] **5. Phase 6:** P6-01 final pass after G5 (the DRAFT `SAFETY.md` and `AGENT.md` are on `main`, audited by P6-02).
- [ ] **6. Phase 7:** H6 (OBS) before any recording; the video starts only on the user's instruction.
