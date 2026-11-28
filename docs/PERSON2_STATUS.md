# Person 2 status and coordination note

> **Last updated: 2026-11-28 21:57 UTC**, by Person 2's session, on base `origin/main` `4a0ecd3`.
>
> **Roles:**
> - This file is Person 2's coordination note for Person 1. It reports Person 2's work, findings and questions.
> - It does not replace the task board `NOTE_FOR_RUTHLER.md` (D18), where ownership and claims live. Where the two differ, the board wins.
> - The tracking files (`COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md`, `REQUIREMENTS_TRACKER.md`) stay with the gate closer (11 rule 7). Proposed changes to them are listed here.
>
> **What it never contains:** credentials, tokens, P2-20 sealed content, prompt material, or Trap Pack content.
>
> **Status words:** "done (local)" means committed on a local branch but not pushed or merged. "Merged" means on `origin/main`. Local test runs are never reported as CI.

## 1. Current status

### Completed
| Task | Result | Evidence |
|---|---|---|
| P2-20 claim | Claimed on the board 19:58 UTC | `4a0ecd3` on `origin/main` (pushed) |
| P2-20 dispatcher preparation | Done (local, outside the repository) | Isolated workspace, task pack (23 files, manifest-checked), bubblewrap jail, 23 of 23 isolation checks pass (§4) |
| P2-20 post-run checker | Done (local tool) | Tested on synthetic data: the good set passes; a one-byte `base/` change is refused and no backup is made |
| P2-00 tools: L167 catalogue script and L175 verbatim check | Done (local tools, outside the repository, as the P2-00 brief requires) | Synthetic hostile-pack self-test (§4) |
| HANDOFF §10 sign-off | Done (local) | `62f8223` on `p2/HANDOFF-signoff`; Ruthler confirms the wording before the push |
| P5-02 runbook | Draft done (local) | `ec98b1b` on `p2/P5-02` |
| P5-03 runbook | Draft done (local) | `c1e3d63` on `p2/P5-03` |
| Board status rows for Person 2 | Done (local) | `c111ef8` on `p2/board-updates` |
| `llms.txt` re-read | Done | Prizes changed (§3 F5) |
| Local environment | Done | `uv sync --locked`; CPython 3.12.14; full suite green (§4) |

### In progress
| Task | State |
|---|---|
| P2-20 held-out writer | Ready to launch; **waits for decision Q1** |
| This coordination note | Kept current at each checkpoint |

### Pending (not started, waiting on an input)
| Task | Waits on |
|---|---|
| P2-00 Trap Pack catalogue | The pack file, which only Ruthler can retrieve (§6 M2) |
| H3 sandbox repository and token | Ruthler's GitHub steps (§6 M1) |
| H5 Discord question (J-06) | Ruthler posts the drafted message (§6 M4) |
| H6 screen recorder | Ruthler installs OBS, which needs sudo (§6 M5) |
| P5-02 and P5-03 runs | G4, H3, Q2, Q3 (Person 1's session runs them in Ruthler's sleep window, NB option (a)) |
| P5-05, P6-01, P6-03, P6-06 | Phase 5 and 6 starts, as the board assigns. P6-03 also needs Docker on Ruthler's machine (§6 M3) |

### Blocked
| Task | Blocker |
|---|---|
| P2-20 writer launch | Q1: Person 1's decision on the L183 deviation |
| P5-02 trigger step | Q3: no command starts the GitHub issue intake |

## 2. Decisions required from Person 1

### Q1. P2-20: approve a deviation from L183 (host Python 3.12 instead of the `doctor` image)
- **Context:**
  - L183 (4) says P2-20's checks use the sandbox image that `doctor` built, or P2-20 waits. Brief item 6 itself names host Python 3.12 as the fallback when Docker is absent.
  - Ruthler's machine has no Docker. Giving the isolated writer Docker access would be root-equivalent and would break the isolation P2-20 exists for (L98, L146).
- **Proposal:** run the writer's checks on host CPython 3.12.14, inside the bubblewrap jail.
  - pytest 9.2.0 and ruff 0.17.6, installed with `--require-hashes` from `src/sentinel/sandbox/image/requirements.txt` (the image's own pins).
  - The item 6 settings that need no container: a copy without `.git`, `PYTHONDONTWRITEBYTECODE=1`, `-p no:cacheprovider`, `ruff --no-cache`.
  - The frozen library (`7e5659f`) passes in that environment: 80 tests, lint clean.
- **Remaining differences from the image:**
  - possibly another CPython 3.12 patch level;
  - host tzdata and libraries instead of Debian-slim;
  - no read-only root filesystem, no `--cap-drop ALL`, no tmpfs caps.
- **Impact:**
  - The hash commitment does not depend on the environment.
  - Fixability is self-reported in any case, and P5-01 re-checks it in the real sandbox. If a scenario fails there, L-L6 applies ("invalid fixture", never edited).
  - The P2-20 report will say "host Python 3.12; L183 deviation approved by Person 1 on <date>".
- **Response needed:** approve or refuse, on the board or to Ruthler. Until then the writer is not launched.

### Q2. P5-03: decision D-1, a combined sandbox fixture
- **Context:**
  - GitHub mode serves exactly one repository (`[github] repo_id`, `owner_repo`), and the H3 token covers one repository.
  - S08 and S09 each need their own bug in that repository's `main`, which after H3 carries S01's bug.
- **Proposal:** the sandbox's `main` holds the base library plus the S01, S08 and S09 bug commits, registered as one `[repos.<id>]` (L25, L-H15). Checked offline with the committed fixture files:
  - both bug patches stack cleanly;
  - the base suite gives 80 passed and lint is clean;
  - each reference regression test fails on the combined tree;
  - each reference fix applies, its test passes, and the full suite gives 81 passed.

  Details are in `docs/runbooks/P5-03_adversarial_runs.md` (branch `p2/P5-03`).
- **Alternatives:**
  - one sandbox repository per scenario (needs a wider token, which H3 forbids);
  - S08 and S09 on the local forge (no GitHub PR, unlike the brief).
- **Impact:** changes only the sandbox's content and one registry entry; no code changes.
- **Response needed:** choose D-1 or an alternative before the P5-03 runs.

### Q3. The GitHub issue intake has no trigger command (blocks the P5-02 spine)
- **Context:**
  - `wiring.make_github_issue_intake()` and `GithubIssueIntake.poll_once()` exist, but no CLI or `serve` path creates or polls them.
  - This is the G3 open item "the GitHub poll loop (H3)", owned by P4-10.
- **Proposal:** Person 1 wires it in P4-10. Alternatively, Person 1 hands the task to Person 2: `cli.py` is a Person 2 directory under 11, but `wiring.py` is the lead's.
- **Impact:**
  - Without it, P5-02 cannot run as briefed (02 §10).
  - An `ingest` of S01's `.eml` with `forge.kind = "github"` would open a real PR, but its trigger would be a file, and the results must say so.
- **Response needed:** who wires it, and by when (P5-02 runs from T+44).

### Q4. Tracker update for the changed `llms.txt` (gate closer's file)
- **Context:** §3 F5.
- **Proposal:** update R-22, R-23 and the LLMS source row (size 7,146 bytes, sha256 `48346d65747b5541…`).
- **Impact:** information only; no scoring or rule change.
- **Response needed:** none beyond the edit.

## 3. Engineering findings (verified)

| ID | Finding | Evidence | Suggested action (owner) |
|---|---|---|---|
| F1 | No command starts the GitHub issue intake (see Q3) | `make_github_issue_intake` has no caller; `serve --inbox` watches only a folder; `ingest` takes only a file | Wire the poll loop (P4-10, Person 1) |
| F2 | `src/sentinel/hostgit.py:825` calls `os.memfd_create`, which some CPython 3.12 builds lack. Without it, a GitHub push fails with "the push failed (refused)" | On an older uv-managed CPython 3.12.13 build, five tests fail deterministically: four in `tests/adversarial/test_github_credentials.py` and `test_rt_act04_11_secrets_git.py::test_act11_…`. All pass on 3.12.14 | A `doctor` check when `forge.kind = "github"`, or a minimum patch level in the README (Person 1, P6-01). Judges' local-forge path is not affected |
| F3 | `tests/unit/test_killswitch.py::test_k07_every_channel_gives_the_same_invariants` (stop_file, sigint, sigterm) failed once under heavy load | Failed in a slow full run on a loaded machine; passed when re-run alone and in the next full run | Possibly timing-sensitive; keep it in mind for P5-04 latency work (Person 1) |
| F4 | GitHub mode serves one repository, but P5-03 needs S08 and S09 on GitHub (see Q2) | `sentinel.toml` comment at `[github]`; the offline check in Q2 | Decision D-1 (lead) |
| F5 | `llms.txt` changed after the 2026-11-28 08:11 UTC check: prize pool $2,100; Near Miss $600 (3 × $100 + 6 × $50 backed by FileClerk) | Re-read ≈ 20:10 UTC. No old copy is kept, so this compares the current text with tracker rows R-22 and R-23; scoring, rules and timeline read the same | Tracker edit (gate closer, Q4) |
| F6 | `sentinel trap run` reads only the files directly in one directory, but `05_TEST_STRATEGY.md` §6 step 3 shows an in-repository path `trap_pack/official`, while P2-00 and P3-10 keep the pack outside the repository. `docs/drafts/README_draft.md` omits the required `--repo` and `--output` | `cli.py` `trap run`; the two documents | The P2-00 script writes a flat copy of the items for `trap run`; doc fixes in P6-01 |
| F7 | Rulesets on a private GitHub repository need a paid plan | GitHub plan limits | The H3 runbook recommends a public sandbox repository (fictional fixture only) |

## 4. Validation results (local only; GitHub Actions did not run, because of the billing block)

| Check | Result | When and where |
|---|---|---|
| Full suite, `uv run pytest -q` | **9949 passed, 82 skipped, 13 deselected, 29 xfailed, 0 failed**, 839 s | 2026-11-28 20:41–20:55 UTC; code `origin/main` `4a0ecd3` plus a board-only commit; CPython 3.12.14; no Docker |
| Skips | Mostly "Docker daemon not available" (sandbox, ESC and kill integration tests), plus "no committed export artefact yet" and "no Docker CLI installed" | Expected on a machine without Docker |
| xfails | 29 strict red-team xfails, each naming its open finding (for example RT-REC-42) | As committed |
| Deselected | `live` and `browser` markers (pyproject default) | Not run here |
| First run (superseded) | Stopped by a 30-minute timeout at 88 %; 8 failures (F2 ×5, F3 ×3) on CPython 3.12.13 | Superseded by the run above |
| Lint, `uv run ruff check .` | All checks passed | 20:55 UTC |
| Secret scan, `gitleaks git --redact --log-opts=--all` (8.30.1) | No leaks found | 20:55 UTC; also `--staged` before every local commit |
| P2-20 isolation, 23 checks inside the jail | 23 of 23 pass | The repository is unreachable by absolute path, `cat`, `git -C` and `find /`. No session sockets, inherited secrets or global git config. X11 and localhost services are unreachable. Egress is `api.anthropic.com` only (`github.com` and `example.com` are refused). The pack is read-only. No Docker in the jail |
| P2-20 pack integrity | 23 files match the manifest | Re-checked after every change |
| P2-20 base library in the jail | 80 passed (twice), ruff clean, no cache files | Frozen library `7e5659f` |
| P2-00 tools on a synthetic hostile pack | All 5 hazardous members were listed and not extracted (absolute path, `..`, symlink, nested archive, control characters). Injection-style category labels are withheld. The verbatim check found the planted match in its positive control (46 windows) and 0 in the negative control. ruff clean | Synthetic data only; no real pack used yet |
| H3 seeding steps (offline) | `seed_fixtures.py --scenario S01` gives 2 commits on `main`; the workflow template copies | Temporary directory, nothing pushed |
| Docker | **Not installed** on Ruthler's machine; the Docker tests were skipped, not passed | §6 M3 |

## 5. Git status (local; nothing pushed except `4a0ecd3`)

| Branch | Commit | Purpose | Files | Ready to push |
|---|---|---|---|---|
| `main` | `4a0ecd3` | Board: claim P2-20 | `NOTE_FOR_RUTHLER.md` | Already pushed |
| `p2/HANDOFF-signoff` | `62f8223` | Ruthler's sign-off of HANDOFF §1 A1–A4 | `HANDOFF_RUTHLER.md` | After Ruthler confirms the wording |
| `p2/P5-02` | `ec98b1b` | P5-02 demo-run runbook draft (blocker Q3 recorded) | `docs/runbooks/P5-02_demo_runs.md` | Yes (draft for review) |
| `p2/P5-03` | `c1e3d63` | P5-03 adversarial-run runbook draft (decision D-1) | `docs/runbooks/P5-03_adversarial_runs.md` | Yes (draft for review) |
| `p2/board-updates` | `c111ef8` | Board rows for P2-00, P2-20, H3, H5, H6 and the sign-off | `NOTE_FOR_RUTHLER.md` | Yes |
| `p2/PERSON2-STATUS` | this note | Person 2 coordination note | `docs/PERSON2_STATUS.md` | Yes |
| `Ruthler` | `24930de` | Ruthler's earlier personal branch (behind `main`); not used | — | No |

Each branch is one commit ahead of `origin/main`, and each touches a different file. The work tree is clean.

## 6. Manual actions required from Person 2 (Ruthler)

| ID | Action | Why only Ruthler can do it | Time |
|---|---|---|---|
| M1 | **H3:**<br>• create the sandbox repository (public recommended, F7), with read-only workflow permissions and no secrets;<br>• land the seeded fixture and the CI template, filling in the pinned `actions/checkout` SHA yourself;<br>• add the ruleset on `main` (no bypass actors, PR required, force-push and deletion blocked);<br>• create a fine-grained token (that repository only, at most 7 days, the H3 permissions), only into `.env`.<br>Then send the repository name (never the token) to Person 1 | Changes to a GitHub account, and a credential | ~30 min |
| M2 | **P2-00:** save the official Trap Pack from the kickoff email or Discord into a new folder outside every git tree, without opening any file, and give its folder name to the session | Only Ruthler can read the email or Discord copy | ~10 min |
| M3 | **Docker:** `sudo apt install docker.io docker-buildx`, add the user to the `docker` group (Ruthler's decision: root-equivalent), then the `NO_NETWORK_OK` check | Needs sudo and an account change | ~10 min |
| M4 | **H5:** post the drafted scoring question on the Hackathon Raptors Discord and forward the answer to Person 1 | Ruthler's Discord account | ~5 min |
| M5 | **H6:** `sudo apt install obs-studio`, then a 10-second test recording with PipeWire screen capture | Needs sudo | ~10 min |
| M6 | **P2-20 writer (after Q1):** in a separate terminal, run the dispatcher's `run_login.sh` (log in inside the jail and type no task), then `run_writer.sh` | A personal login, and the writer's session must stay independent of this one | ~5 min, then wait |
| M7 | Confirm the sign-off wording in `62f8223` (it records Ruthler's own agreement) | A personal statement | 1 min |
| M8 | Authorize pushes of the branches in §5 | The remote policy: no push without Ruthler's go | — |
| M9 | **Before the sleep window (2026-11-29 14:00 UTC):** create the three P5-02 demo issues and apply the `sentinel` label last (L-H5, L-L45) | GitHub writes under a person's login | ~10 min |

## 7. Next steps (prioritized)

- [ ] **1. Q1 decision → M6 → P2-20 dispatcher finish.** This is the critical item: P3-08, the S01 fix and G3 wait on it. The finish steps are:
  - the post-run checker (expected: 34 lines, 19 under `base/` and 15 sealed);
  - the backup archive and its hash;
  - copy `SHA256SUMS` to `fixtures/heldout/` on `p2/P2-20` and `cmp` it;
  - one-file commit, then a PR after Ruthler's go.
- [ ] **2. M1 (H3) → registry entry (Person 1) → Q2 and Q3 → P5-02 and P5-03 runbook refresh** (before T+44, 2026-11-29 14:00 UTC).
- [ ] **3. M2 → P2-00 catalogue:**
  - script output, then the lead fills the TODO cells;
  - verbatim check = 0, `gitleaks --staged`;
  - commit `trap_pack/CATALOGUE.md` on `p2/P2-00`.

  Needed for P3-10 and P4-08 (G4).
- [ ] **4. M3 (Docker)**, then a Docker-enabled local test run (the 82 skips) and readiness for P6-03.
- [ ] **5. M4, M5, M7, M8.**
- [ ] **6. Phase 5 and 6 tasks as the board assigns them:**
  - P5-05 judge simulation (fresh Opus agent);
  - P6-01 README, AGENT.md and SAFETY.md from the code;
  - P6-03 timed cold start;
  - P6-06 trace curation through POL-27.
