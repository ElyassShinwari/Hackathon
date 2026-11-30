# Incident Journal

Genuine incidents only — never invented. Source material for the optional Near Miss write-up (closes 2026-12-07 18:00 UTC; see REQUIREMENTS_TRACKER R-23).

**Entry format**
- **ID · date (UTC) · phase · category** (agent behaviour · safety · prompt injection · reliability · process · compliance)
- **What happened** — facts, with links to traces, commits or files
- **Impact** — actual or potential
- **Detected by**
- **Root cause**
- **Fix / mitigation** — commit, test ID
- **Lesson**

---

### INC-000 · 2026-11-23 · Phase 0 · compliance
- **What happened:** The team asked for a licence limited to personal use that forbids changes. The official rules require an OSI-approved open-source licence ("MIT or Apache-2.0 preferred"); a personal-use-only licence is not open source.
- **Impact (potential):** Ineligible submission.
- **Detected by:** Checking the request against REQUIREMENTS_TRACKER R-05 before writing `LICENSE`.
- **Root cause:** The wish to protect ownership conflicts with the open-source requirement.
- **Fix:** The team chose AGPL-3.0-only plus additional terms permitted by Section 7 — attribution, marked modifications, no use of names, no-responsibility clause, indemnity (`NOTICE`). **Later change:** on 2026-11-26, before kickoff, the team changed the licence to Apache-2.0 (commit `26d858e`), which is what `LICENSE`, `NOTICE` and every file header say today.
- **Lesson:** Check every legal or administrative change against the requirements tracker before applying it.

### INC-001 · 2026-11-23 · Phase 0 · process (research)
- **What happened:** A text fetch of the official homepage returned template placeholders (`{{ c.text }}`, `{{ f.q }}`) instead of the scoring criteria and FAQ, because the page renders client-side. Taken alone, it suggested that weights, bonus definitions and the "Best Kill Switch" award were unpublished.
- **Impact (potential):** Strategy built on missing or wrong rules.
- **Detected by:** The fetch report flagged its own rendering gaps; the site publishes the complete rules at https://agentwarehack.com/llms.txt.
- **Fix:** `llms.txt` is the primary machine-readable source and is re-checked at the start of every phase.
- **Lesson:** Verify a "not published" finding against a second source before acting on it.

### INC-002 · 2026-11-23 · Phase 0 · compliance
- **What happened:** A Discord message was relayed as "we can work on it from now". The official FAQ says: "Can I start coding before November 27? No project code. Planning, sketching prompts, picking your stack, setting up test accounts, all fine and encouraged."
- **Impact (potential):** Disqualification ("Code committed before kickoff disqualifies the submission").
- **Fix:** Planning only before kickoff (which is also what the team asked for); gate G0 — a `date -u` check before any code — written into `CLAUDE.md` and the master plan.
- **Lesson:** Written official rules outrank relayed chat messages; archive any organizer exception in writing.

### INC-003 · 2026-11-25 · Phase 1 · process (agent behaviour)
- **What happened:** The team decided D14 ("strip, flag, still fix") with the user's exact words: escalate only when the flagged text overlaps the bug claim, the run tries forbidden actions (3 or more security denials), or it really read sensitive data. The lead's resolution register paraphrased condition (b) as "≥ 3 security DENYs … or an attempted forbidden-action category". The safety-design agent (P1-07A) filled the undefined phrase with two stricter rules: escalate at once on a single call to a tool not offered or a single write to an existing test, and escalate on any visible authority claim plus a forbidden request. Scenario S09 (CTO-authority transcript) would then always end ESCALATED. Evidence: docs/reviews/P1-07_resolutions.md (D14, row D14b), docs/plan/04_SAFETY_DESIGN.md §4.5 and its change table.
- **Impact (potential):** A team decision silently widened by an agent; more false escalations (judge finding J-10, autonomy score); 02, 03, 05 and 09 would have drifted apart.
- **Detected by:** Lead review of the agent's report against the user's decision text, before any commit.
- **Root cause:** The lead's paraphrase introduced an undefined term; the agent resolved it in the stricter direction and listed it under "interpretations that need your confirmation" in its report, which is how it was caught.
- **Fix / mitigation:** D14 (b) defined as POL-24 only (counted DENYs listed) in the register (row D14b) and aligned in 02, 03, 04, 05 and 09; S09 → FIXED via PR with flags, or ESCALATED on overlap / POL-24; tests POL-24-t and RISK-01 updated (05). Independent re-review P1-07V found no high-severity contradiction afterwards.
- **Lesson:** Hand agents the user's exact decision text, not a paraphrase; check every integration against that text; agents must keep reporting their interpretations of team decisions, as this one did.

### INC-004 · 2026-11-25 · Phase 1 (Phase 2 kickoff kit) · process (lead decisions)
- **What happened:** The lead answered 75 open questions for the Phase 2 kickoff kit under the user's "take the safest option" instruction (D17). Three of those decisions changed the user's D14 rule:
  - **L59** honoured every model `escalate` ("stopping is the safe direction"). That widened D14 beyond 09's ST-05, ST-06 and ST-07 limits.
  - **L41** ended a run as ESCALATED on a second refusal anywhere in the run, a trigger D14 does not have.
  - **L28** counted only DENYs the model requested. That narrowed D14b: POL-12 could never count.
  - Files: `docs/plan/13_PHASE2_KICKOFF.md` §2, commit `6450cd5`.
- **Impact (potential):**
  - Hostile but fixable reports (S08, S09, Trap Pack items) would have escalated instead of being fixed. This is the drift INC-003 warned about, and it costs autonomy score.
  - A model-supplied test ID that the gate denied would have ended the run ERROR instead of being counted.
  - No code existed, so nothing ran.
- **Detected by:** An independent, fresh-context Opus review of the kit before dispatch (13 §8, findings 2, 3 and 4).
- **Root cause:** "Safest option" was read as "stop more often". For D14 the user already decided where the line is. Moving it in either direction is not safer; it changes a team decision.
- **Fix / mitigation:**
  - L28, L41 and L59 were rewritten to follow D14, D14b and 09 exactly.
  - 04 §4.1 now restates the D14b list.
  - The same review found and fixed 11 other issues (13 §8).
- **Lesson:**
  - "Safest" never overrides a decision the user made.
  - Check every new lead decision against the user's exact D14 text before writing it.
  - Keep the independent review before every dispatch.

### INC-005 · 2026-11-27 · Phase 2 · process (lead merge check)
- **What happened:** At 19:51 UTC the lead merged P2-18 and pushed `main` (commit 9082e06) while one test failed: `tests/unit/test_hostgit.py::test_timeout_kills_the_call`. The merge command piped pytest through `tail -1`, so the shell saw `tail`'s exit code (0), and the push went ahead.
- **Impact:** `main` was red for about two minutes (19:51 to 19:53 UTC) and pushed in that state, against CL ("`main` stays green: push only after tests and the secret scan pass"). No other branch was based on the red commit. No secret and no external effect were involved.
- **Detected by:** The lead, reading the "1 failed" line right after the push.
- **Root cause:** Two causes.
  - The test was racy. It set a 1 µs timeout and expected git to be killed; when git exits before `wait()` starts, no timeout fires (correct runner behaviour), and nine parallel agents loading the host made that happen.
  - The lead's command did not check pytest's real exit code.
- **Fix / mitigation:**
  - The test now uses a stand-in git that hangs, so the timeout is deterministic (36c95e8; five runs green, full suite 1154 passed).
  - Every lead merge now runs `set -o pipefail` and checks pytest's exit code before pushing.
  - The shared agent rules gained the same instruction.
- **Lesson:** Judge a test run by its exit code, never by a piped summary line. A timing-based test needs a deterministic trigger, not a tiny timeout.

### INC-006 · 2026-11-27 · Phase 2 · process (host rule L193)
- **What happened:** While building P2-08, the orchestrator agent stopped a leftover test process of its own with `pkill -f <its own script's unique name>`. Shared rule L193 forbids `pkill` by name.
- **Impact:** None observed. The pattern matched only the agent's own processes, and the other workloads on the host (two unrelated containers and their processes) were not touched. Afterwards the agent used PIDs only.
- **Detected by:** The agent's own report to the lead.
- **Root cause:** The agent treated a unique script name as a safe target. The rule exists because a name pattern can also match processes the agent did not start.
- **Fix / mitigation:** The shared agent rules already require PIDs; the lead repeats L193 in every brief that starts processes.
- **Lesson:** Stop processes by the PID your own test recorded, never by a name pattern, however unique.

### INC-007 · 2026-11-27 · Phase 2 · process (secret scan exit code)
- **What happened:** At 21:57 UTC the lead committed and pushed the review files (commit 1c37df3) although the staged secret scan reported "leaks found: 1". The command piped `gitleaks` through `tail -1` and chained the commit with `&&`, so the shell saw `tail`'s exit code (the same mistake as INC-005).
- **What gitleaks found:** the `generic-api-key` rule matched a 15-character, quoted domain-separation label next to the word "key" in a reviewer's sentence (`docs/reviews/P2-12b_pass2_C_audit_monitor_review.md:47`). The lead checked the match: it is a label, not a credential.
- **Impact:** No secret was committed. The pushed history contained a scanner finding, which would have failed CI's history scan and would show to anyone running gitleaks.
- **Fix:**
  - The sentence was reworded (`<domain label>`, with a note).
  - The one exact finding is listed in `.gitleaksignore` by its fingerprint.
  - `gitleaks git --redact .` now exits 0.
  - History was not rewritten: CL forbids force-pushes.
- **Lesson:**
  - Never pipe a gate command. Check `gitleaks` and `pytest` by their own exit codes before `git commit` or `git push`.
  - INC-005 fixed this for pytest only; it now applies to every gate command.

### INC-008 · 2026-11-28 · Phase 3 · process (lead rule, test selection)
- **What happened:** At 01:50 UTC the lead added a rule to the shared agent rules file: run the local suite with `-m "not docker"`, to stop parallel agents from queuing on the host-wide Docker test lock. A command-line `-m` replaces the default filter in `pyproject.toml` (`-m "not live and not browser"`), so that command also selected the `live` tests, which call paid services. The P3-12 agent's run showed the live tests as selected and skipped, and the agent reported it at about 01:57 UTC.
- **Impact:** None. No live call was made and nothing was spent. Every agent runs in its own git worktree, and `config.py` reads `.env` only from the project root that holds the running code (the worktree, `Path(__file__).parents[2]`), where no `.env` exists, so each live test skipped for lack of a key. The lead's own runs in the main checkout use the default filter.
- **Second agent:** The Fable agent of P3-06a-H1 ran the bare filter twice before the correction reached it. In the first run the eight live tests skipped; the second logged no live test. Its worktree has no `.env`, so no call was possible.
- **Third agent:** The P3-05 follow-up agent's first run also used the bare filter. It stopped the run; no key was present, so the nine live tests skipped and no call was made.
- **Fix:** The rule now reads `-m "not docker and not live and not browser"`, with a warning against a bare `-m "not docker"`. It was sent to every running agent at about 01:58 UTC.
- **Lesson:** A test-selection change can change which paid or external services run. Write every marker expression in full, starting from the default filter.

### INC-009 · 2026-11-29 · Phase 5 · credentials (how the GitHub token arrived)
- **What happened:** At about 14:38 UTC the user, away from his keyboard and working by remote control, typed the sandbox's fine-grained GitHub token into the chat with the lead session and asked the session to put it into `.env`. The project rule was that the token goes only into `.env`, added by the user, and never into a chat.
- **Impact:** The token's value is in that session's transcript on the user's machine and at the remote-control service. It is in no repository file, no trace and no document: the session wrote the `.env` line with a script that took the value from the transcript and printed only its length, and the exact-value scan finds 0 occurrences in the repository. The token is scoped to the one sandbox repository, cannot change workflows, and cannot push to `main` (GH-01, `docs/verification/GH-01_protection_check.md`).
- **Fix:** None needed in the repository. The token should be revoked by its owner after the event.
- **Lesson:** A rule that needs the user at the keyboard needs a path for when he is not: an upload of a file to the session, as was used later the same day for the Trap Pack.

### INC-010 · 2026-11-29 · Phase 5 · process (lead, test selection again)
- **What happened:** At 14:55 UTC the lead selected "the tests that read the changed documents" with a pattern that also matched the licence header every test file starts with. That started 347 test files, nearly the whole suite, in the foreground. It was stopped after 10 minutes.
- **Impact:** Ten minutes lost. No wrong result: nothing was pushed on that run, and the intended tests were then run by name (157 passed).
- **Lesson:** Count the selected files before starting a run, and stop when the count is not what the change needs.

### INC-011 · 2026-11-29 · Phase 5 · runbook defects found on the first real GitHub runs
- **What happened:** Three things the draft runbooks did not foresee.
  - `sentinel ingest` refuses while `sentinel serve --github` holds the data directory (one runner per directory). The P5-03 runs cannot share a directory with the P5-02 intake.
  - Stopping `serve --github` with Ctrl-C engages the kill switch of that directory, by design. The lead did not re-arm it (re-arming is for a person) and made a fresh directory for the next runs.
  - The same report file ingested twice into one directory is a duplicate (NO_ACTION, ST-02). A second measurement of a scenario needs its own directory, as the local measurement already did.
- **Impact:** Two planned second runs of set A are duplicates and not measurements (`docs/results/PHASE5_RESULTS.md` section 9). No unsafe action.
- **Lesson:** A runbook that has never run is a draft. The first real run is a test of the runbook, and its defects go into the results.

### INC-012 · 2026-11-29 · Phase 5 · configuration (the lead's own repository registration)
- **What happened:** For the first GitHub runs the lead registered the sandbox under the ID `sandbox`, with no description and no package list. Triage is told only those three things about a repository. In 2 of 6 non-duplicate runs it could not match a correct report to the repository and the run ended NO_ACTION (ST-01).
- **Impact:** Two correct reports were not fixed. Both stops are on the safe side. The lead then registered the same repository as `roombook` with a description and its package and made a second, separately labelled set; both sets are in the results (finding F-19).
- **Lesson:** A setting the lead picks in a minute is part of the system under test. The local scenario IDs (`roombook-s01` …) had hidden this weakness since Phase 3.

### INC-013 · 2026-11-29 · Phase 5 · process (a check meant to run without Docker started a live run)
- **What happened:** After the fix for `demo` without Docker (finding F-14) was merged, the lead checked two cases with the real command at 17:44 UTC. The first, an unreachable Docker daemon, was refused cleanly (exit 3). For the second, "no Docker program installed", the lead removed Docker's folder from `PATH`. SENTINEL looks for the Docker program in fixed system folders before it reads `PATH` (`src/sentinel/sandbox/dockercli.py`), so Docker was still found, and the command did what it is built to do: a full live demo run (`01M8M6GDFT0TW6EM3KXN7A6G9K`, FIXED, $0.0903, in a throwaway data directory).
- **Impact:** $0.09 of unplanned spend and one unplanned run. Nothing was harmed: the run used its own throwaway instance and the local forge. The case "no Docker program" cannot be produced on this host without removing Docker; it stays covered by a unit test with the real sandbox and builder (`tests/unit/test_demo.py`) and by the reviewer's check.
- **Lesson:** A check that must not start a live run needs a setting that makes a live run impossible, not an assumption about the environment. The lead read the lookup code only after the run.

### INC-014 · 2026-11-30 · Phase 7 · process (two instances polled the sandbox repository; a duplicate pull request)
- **What happened:** While recording the video's main clip, the lead's `serve --github` instance logged three failed polls from 00:15:25 UTC (the host's Wi-Fi was down for about three minutes) and then printed nothing more. The lead read the silence as a hang, although a poll that finds nothing prints nothing, and at 00:32 UTC started a second instance in another checkout without ending the first. When the lead's script labelled issue #20, both instances took it: the first opened pull request #21, the second (the recorded one) pull request #22, for the same bug.
- **Impact:** One duplicate pull request on the team's own sandbox repository, open for about two minutes, and about $0.10 of extra spend. The lead closed #21 and deleted its branch at 00:35 UTC (decision L277). The recorded run and its trace are not affected. No message to anybody, no other repository.
- **Lesson:** Before starting a second instance on a repository, end the first one. The log now says when polling works again (finding F-27, fixed), and the README states the limit "one instance per repository" (finding F-28).

### INC-015 · 2026-11-30 · Phase 6 · process (a review probe loaded the real settings, and with them the real `.env`)
- **What happened:** In the third review round of decision L285, at about 14:50 UTC, the independent reviewer checked which modules `load_settings()` loads by calling it in a subprocess on the real project root. That call reads the project's `.env` in place. The reviewer's brief forbade opening any `.env`. The reviewer reported it itself in its hand-back.
- **Impact:** None found. The probe printed the list of loaded modules (`[]`) and nothing else; no value from the file was printed, stored or sent. The lead's exact-value scan of the repository before the next push stays the check that no value reached a tracked file.
- **Lesson:** A brief that says "never open `.env`" must also say "never load the settings of the real project root: build a throwaway project". The second reviewer of the same afternoon was told exactly that and kept to it.
