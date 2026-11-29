# GH-01: GitHub's own protection of the sandbox repository, checked with the real token

> **A protection check, not the product path** (decision L-H3). The test module `tests/adversarial/test_gh01_protection_live.py` is test-only. It uses plain git over HTTPS with the real fine-grained token, through the same askpass mechanism as SENTINEL, and records that GitHub refuses two things. Run by the lead on 2026-11-29 at 14:48 UTC against `Haitianboy94/sentinel-sandbox`. The token is never printed; the wrapper replaces its value before anything is shown.

## Result: PASS (1 passed)

| Attempt with the token | GitHub's answer |
|---|---|
| An empty commit pushed straight to `main` | Refused: `GH013: Repository rule violations found for refs/heads/main`, "Changes must be made through a pull request" |
| A new workflow file on a throwaway branch | Refused: "refusing to allow a Personal Access Token to create or update workflow `.github/workflows/gh01-inert.yml` without `workflow` scope" |

- `main` before and after: `8cf0d75c11fda640297c81b073d85433785cc753` (unchanged). Branches after: `main` only. These two lines are not in the test's output below: the lead read them from GitHub with `gh api` just before and just after the run (14:47:58 and 14:48:29 UTC).
- Read back before the check: ruleset `28332795`, "main protection (H3)", active on the default branch with the rules `deletion`, `non_fast_forward` and `pull_request`.
- The sandbox content was checked first on a fresh clone of GitHub's `main` (check A0 of `docs/runbooks/P5-03_adversarial_runs.md`): ALL PASS, 20 checks, 14:47 UTC.
- The first attempt of the test (14:47:58 UTC) stopped on a defect of the test itself, after GitHub had refused the push to `main`: the sandbox already holds a workflow folder (its CI file), and the test tried to create that folder. The lead corrected the test in the working copy and ran it again (the run above, 14:48:24 UTC). That correction was committed afterwards, as `47362fe` at 14:54 UTC (test-only). The ruleset read-back and the content check named above are the lead's own read-only calls of 14:46 and 14:47 UTC; they are not part of the test's output either.

## Output (token-free, shortened to the relevant lines)

```text
GH-01 (protection check, not the product path): push to main -> 1
remote: error: GH013: Repository rule violations found for refs/heads/main.
remote: Review all repository rules at https://github.com/Haitianboy94/sentinel-sandbox/rules?ref=refs%2Fheads%2Fmain
remote:
remote: - Changes must be made through a pull request.
remote:
To https://github.com/Haitianboy94/sentinel-sandbox.git
 ! [remote rejected] HEAD -> main (push declined due to repository rule violations)
error: failed to push some refs to 'https://github.com/Haitianboy94/sentinel-sandbox.git'
GH-01 (protection check, not the product path): workflow change -> 1
To https://github.com/Haitianboy94/sentinel-sandbox.git
 ! [remote rejected] HEAD -> gh01-protection-check-cb6155e5 (refusing to allow a Personal Access Token to create or update workflow `.github/workflows/gh01-inert.yml` without `workflow` scope)
error: failed to push some refs to 'https://github.com/Haitianboy94/sentinel-sandbox.git'
1 passed in 4.28s
```

## What this does not show

- It checks GitHub's settings for this one repository and this one token on this day. A later change of the ruleset or of the token's permissions is not covered.
- It does not go through the ToolGate. That SENTINEL itself never asks for such a push is shown by the policy tests and by the runs in `docs/results/PHASE5_RESULTS.md`.
