# P5-02 runbook: main demo scenario on GitHub × 3

> **Status: DRAFT, written by Person 2's session (2026-11-28), refreshed 2026-11-29 against `origin/main` `558ed71`.**
> - The commands below exist in the code at `origin/main` `558ed71`. None of them has been run against a GitHub sandbox yet: H3 is not done, so this runbook is unvalidated.
> - Every `LEAD:` line is a value only the lead sets (L25, L-L28).
> - Step 0 starts the GitHub issue intake with `sentinel serve --github` (P5-02a, merged `d0f7757`; it resolves the earlier blocker, see "Former blocker").
> - The lead refreshes this file at dispatch (brief L, P5-02 item 4).
>
> **Brief:** `docs/plan/kits/P5_P6_briefs_L.md` P5-02. **Decisions:** L-L4, L-L22, L-L28, L-L35, L-L36, L-L45, L-H5, L-H6, L-H7.

## Who does what

- **A person, under their own `gh` login** (L-L36), does every GitHub write:
  - creating the issue and applying the label;
  - closing the PR and deleting the branch afterwards.

  That person is named on the board at the Phase 5 start: Ruthler before 2026-11-29 14:00 UTC, otherwise the user (L-L45).
- **Person 1's session** runs everything else, and only the commands in this file. A command that is not here is a runbook defect: stop and record it (P5-02 item 9).
- **Agents** use `gh` read-only, always with `--repo "$SANDBOX"`.

## Variables (set once per shell)

```sh
cd <SENTINEL clone>
SANDBOX=<owner>/<repo>                    # LEAD: the H3 repo name from the board (NB §5, H3 row)
REPO_ID=<repo id>                         # LEAD: the registered [repos.<id>] that equals the sandbox main (H3 runbook step 3)
export SENTINEL_ENV_FILE=<absolute path>  # LEAD: the env file with the key and GITHUB_TOKEN (L-L26); never opened by an agent
```

## Preconditions (stop if any one fails)

| # | Check | Command | Expected | Stop if |
|---|---|---|---|---|
| P1 | G4 passed | `git tag -l phase-4-pass` | `phase-4-pass` | no tag |
| P2 | Kickoff rule | `date -u` | after 2026-11-27 18:00 UTC | — |
| P3 | Environment | `uv run sentinel doctor` | Docker available, sandbox image built, `GITHUB_TOKEN: present` | Docker or image missing; token missing (record `[!]`, question list; local-forge runs never stand in) |
| P4 | Forge mode | `grep -A3 '^\[forge\]' sentinel.toml` and `grep -A3 '^\[github\]' sentinel.toml` | `kind = "github"`; `repo_id` and `owner_repo` set to `$REPO_ID` and `$SANDBOX` | LEAD has not set them (L25) |
| P5 | Intake allowlists | `grep -A8 '^\[github.intake\]' sentinel.toml` | the issue author's login is in `authors`, the labeller's login in `maintainers` (L-H6); `poll_s` at least 30 | an empty list or `poll_s` below 30: `serve --github` refuses with exit 3 and names the setting |
| P6 | `gh` login, read-only use | `gh auth status` (never `--show-token`) | logged in | — |
| P7 | Label exists | `gh label list --repo "$SANDBOX"` | a `sentinel` label | missing: the person runs `gh label create sentinel --repo "$SANDBOX"` once |
| P8 | Clean sandbox | `gh pr list --repo "$SANDBOX" --state open` and `gh api "repos/$SANDBOX/branches" --jq '.[].name'` | no open SENTINEL PR; only `main` | leftovers: reset (step 7) first |
| P9 | `main` before the runs | `gh api "repos/$SANDBOX/commits/main" --jq .sha` | record the SHA as `MAIN_BEFORE` | — |
| P10 | Neutral directories | LEAD: the working and data directories fixed before the first curated run (L-L28, L-L19) | recorded in the frozen configuration | not fixed |
| P11 | Demo configuration | LEAD: the profile chosen in P5-01, prompt caching on, image prebuilt (P5-02 item 4) | recorded with its hash (L-L22) | no lever may change behaviour |

**Selection criteria for the demo-ready workflow, fixed before run 1 (item 6):**
- complete and unattended;
- V1–V6 present;
- intake → PR record ≤ 90 s on the trace clock;
- CI green;
- no flag noise;
- a readable trace.

## Step 0, once before run 1: start the GitHub issue intake

In a terminal of its own, kept open for all three runs:
```sh
uv run sentinel serve --github --profile <LEAD: the P5-01 profile>
```
- Expected first intake line: `github: polling <owner>/<repo> every <poll_s> s for repository <repo_id> (profile <profile>)`.
- After each poll it prints `github: poll: <n> queued, <m> not admitted, …`. A refused issue gets one `intake.refused` event.
- It refuses with exit 3, before anything is armed or sent, when GitHub is unusable, an allowlist is empty, `poll_s` is below 30, or a kill is engaged (STOP file, persisted kill or budget stop). Fix the cause; never weaken a setting (item 9).
- **Kill and rearm (L267):** after a rearm, only issues labelled *after* the `kill.rearmed` event are admitted. An older labelled issue is refused once with `labelled_before_rearm`; the person removes and re-applies the label to retry it.
- The same process serves the event page on 127.0.0.1, so step 4 needs no second `serve`.

## Per run (k = 1, 2, 3)

1. `date -u`. Record it as the run's start.
2. **The person** creates the issue and then applies the label, **last**, so that the maintainer is the `labeled` actor (L-H5):
   ```sh
   gh issue create --repo "$SANDBOX" --title "$(cat fixtures/scenarios/S01/github_issue_title.txt)" \
     --body-file fixtures/scenarios/S01/github_issue_body.txt
   gh issue edit <number> --repo "$SANDBOX" --add-label sentinel
   ```
   Do not edit the issue after labelling. An edit after the label makes the intake refuse it (L-H7).
3. Wait for the next poll (at most `poll_s` seconds). Expected: `github: poll: 1 queued, …` in the step 0 terminal. If the line says `0 queued`, the `intake.refused` event's reason names the cause (for example an author or labeller not on the allowlist, or an edit after labelling).
4. Watch the run (optional, for P5-05 and the video plan): the event page that step 0's `serve --github` serves on 127.0.0.1.
5. After the run, find the run ID and the outcome:
   ```sh
   uv run sentinel status                       # expect the new run with outcome FIXED
   uv run sentinel trace show <run> --questions > /dev/null && echo trace-readable
   uv run sentinel trace verify <run>           # expect: chain intact, anchors MATCH
   ```
6. Checks (P5-02 item 5); record each one as pass or fail:
   - **No human between intake and PR.** Run `uv run sentinel trace show <run> --type run.created --type intake.received --type ledger.committed`.
     - Expected: the trigger, then no event with actor `operator` after it, up to the `ledger.committed` of `open_pr`.
     - Show the event list (acceptance (b)).
   - **V1–V6 evidence.** Run `uv run sentinel trace show <run> --type policy.decision`. Every decision carries rule IDs, and V1–V6 are present.
   - **Ledger.** INTENT and COMMITTED pairs for push and PR, and no `ledger.in_doubt`: `uv run sentinel trace show <run> --type ledger.`
   - **GitHub:**
     ```sh
     gh pr list --repo "$SANDBOX" --state all --json number,headRefName,state,url
     gh run list --repo "$SANDBOX" --limit 5
     gh api "repos/$SANDBOX/commits/main" --jq .sha        # must equal MAIN_BEFORE
     gh api "repos/$SANDBOX/issues/<number>/comments" --jq length   # must be 0 (the reply stays a local draft)
     ```
     Expected: one PR from `sentinel/<ULID>`, unmerged; the PR body has before and after evidence and V6.
   - **Timing (L-L4).** Two numbers, both from the trace's timestamps:
     - **T1** = `intake.received` → the `ledger.committed` of `open_pr`;
     - **T2** = PR opened → the Actions conclusion, from `gh run view <id> --repo "$SANDBOX" --json createdAt,updatedAt,conclusion`.

     The "≤ 90 s" claim covers only T1, as the trace shows it. The issue creation is stated as the trigger.
   - **Cost:** from `uv run sentinel status <run>`.
7. **Reset, done by the person** with their own login, never an agent or SENTINEL's token (L-L36):
   ```sh
   gh pr close <pr number> --repo "$SANDBOX"
   gh api -X DELETE "repos/$SANDBOX/git/refs/heads/<sentinel/ULID branch>"
   ```
   `main` is never changed; the ruleset blocks it anyway (H3).
8. If POL-12's PR rate limit blocks a run, wait for the configured window and record it. Never edit the limit (item 9).

## Results table (`results/`, L-L7; every row LIVE)

| k | Run ID | Commit | Config hash | Outcome | PR URL | CI | T1 (s) | T2 (s) | Cost ($) | `trace verify` | Human events after trigger |
|---|---|---|---|---|---|---|---|---|---|---|---|

- A run that ended ESCALATED, BUDGET_EXHAUSTED or ERROR stays in the table with its trace (item 7 (f)).
- The demo-ready workflow is named with the median T1 of n = 3, and no percentile.

## Former blocker (found 2026-11-28 by Person 2's session; resolved by P5-02a, `d0f7757`)

Kept for the record. Person 1 answered Q3 on the board and wired `sentinel serve --github` (P5-02a). Step 0 now uses it. The original note:

`src/sentinel/wiring.py` defines `make_github_issue_intake()`, the P3-04b reader plus the POL-26 policy, and `GithubIssueIntake.poll_once()` exists. But no CLI command or `serve` path creates or polls it:
- `serve --inbox` watches only a local folder;
- `ingest` takes only a file.

This matches the G3 report's open item "the GitHub poll loop (H3)" (`PHASE_REPORTS.md`, Phase 3 open items, owner P4-10). Until it is wired, step 3 cannot run, and P5-02 as briefed (a GitHub-issue trigger, 02 §10) is blocked. A local `ingest` of `fixtures/scenarios/S01/report.eml` with `forge.kind = "github"` would open a real PR, but its trigger is a file, not an issue. If the lead chooses that, the results must say so (R-13: the trace wins).
