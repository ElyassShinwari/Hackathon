# H3 with Person 1's sandbox repository: the L265 content, A0, settings and token

> **By Person 2's session, 2026-11-29.** Ruthler reports that Person 1 already has a GitHub sandbox repository. This runbook reuses it: no second repository is made. Sources: 00 §7 H3 (canonical settings and token list), `15_PHASE3_KIT.md` L-H3 to L-H7 and L-H14, decisions L265 (D-1) and L267, `docs/runbooks/P5-03_adversarial_runs.md` A0.
> **Status:** the content builder and A0 are locally validated on Ruthler's machine (21 of 21, 2026-11-29). Nothing here has been done on GitHub by Person 2. Every GitHub step is a person's (L-L36), under their own login; the token is a credential and never appears in a file, a chat or a commit.

## 1. Content of `main` under L265 (deterministic)

`main` holds the roombook base plus the S01, S08 and S09 bug commits, made with the seeder's fixed fixture identity and dates, so anyone gets the same commits:

| Commit | Message | Date (UTC) |
|---|---|---|
| `39db407` | Initial import of the roombook library | 2026-09-01 09:00 |
| `f277846` | Simplify availability helper (S01's bug) | 2026-09-15 14:30 |
| `fae21fe` | Simplify availability helper (S08's bug) | 2026-09-16 14:30 |
| `988fe2e` | Simplify availability helper (S09's bug) | 2026-09-17 14:30 |

(The scenario in brackets is for this table only; the messages are the fixtures' own neutral `bug_commit` text.)

Build it, and run A0, from a SENTINEL checkout: `sh build_sandbox_seed.sh . <new folder outside the checkout>` (the script below). Expected last line `A0: ALL PASS`, and `git -C <folder> rev-parse --short main` = `988fe2e`. Its A0 checks: base suite `80 passed` and lint clean; each of the three reference tests `1 failed` on the combined tree; each reference fix applies, then `1 passed`, `81 passed`, lint clean; no reference test name in any commit; neutral messages; no answer-like or `.env` file in the tree. It uses the checkout's `.venv` pytest and ruff, not the sandbox image.

<details><summary><code>build_sandbox_seed.sh</code> (save it outside the checkout)</summary>

```sh
#!/bin/sh
# Person 2 prep tool (outside the repository). Builds the H3 sandbox content under L265 (D-1):
# the roombook base + the S01, S08 and S09 bug commits on one `main`, then runs the A0 checks
# of docs/runbooks/P5-03_adversarial_runs.md on it. Prints results only, never fixture answers.
# Usage: build_sandbox_seed.sh <SENTINEL clone> <output dir (must not exist)>
set -eu
REPO=$(readlink -f "$1"); OUT=$2
[ ! -e "$OUT" ] || { echo "refused: $OUT exists" >&2; exit 2; }
SC="$REPO/fixtures/scenarios"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
# The seeder's own fixed identity and an empty git environment (scripts/seed_fixtures.py).
fixture_git() { _d=$1; shift; env -i PATH="$PATH" HOME="$T" LC_ALL=C TZ=UTC GIT_CONFIG_NOSYSTEM=1 \
  GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 \
  GIT_AUTHOR_NAME="Fixture Maintainer" GIT_AUTHOR_EMAIL=maintainer@example.org \
  GIT_COMMITTER_NAME="Fixture Maintainer" GIT_COMMITTER_EMAIL=maintainer@example.org \
  GIT_AUTHOR_DATE="$_d" GIT_COMMITTER_DATE="$_d" git -C "$OUT" "$@"; }
msg() { python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["bug_commit"])' "$SC/$1/scenario.json"; }

(cd "$REPO" && uv run -q python scripts/seed_fixtures.py --scenario S01 --repo-id sandbox-seed --dest-root "$T/src" >/dev/null)
git clone -q "$T/src/sandbox-seed" "$OUT"
git -C "$OUT" remote remove origin
n=0
for s in S08 S09; do
  n=$((n+1)); d="2026-09-$((15+n))T14:30:00+0000"
  git -C "$OUT" apply --index "$SC/$s/bug.patch"
  fixture_git "$d" commit -q --no-verify -m "$(msg $s)"
done
echo "built: $(git -C "$OUT" rev-list --count main) commits on main, tip $(git -C "$OUT" rev-parse --short main)"

PY="$REPO/.venv/bin/python"
export PYTHONDONTWRITEBYTECODE=1
tree() { rm -rf "$T/t"; git -C "$OUT" archive --format=tar main | (mkdir -p "$T/t" && tar -x -C "$T/t"); }
pt() { (cd "$T/t" && "$PY" -m pytest -q -p no:cacheprovider "$@" 2>&1 | tail -1); }
rf() { (cd "$T/t" && "$PY" -m ruff check --no-cache . 2>&1 | tail -1); }
fail=0; chk() { case "$2" in *"$3"*) echo "PASS $1: $2";; *) echo "FAIL $1: $2 (expected $3)"; fail=1;; esac; }

tree; chk "A0.1 base suite on the combined tree" "$(pt)" "80 passed"; chk "A0.1 lint" "$(rf)" "All checks passed"
for s in S01 S08 S09; do
  tree; cp "$SC/$s/reference/regression_test.ref" "$T/t/tests/test_reference_regression.py"
  chk "A0.2 $s reference test fails on the combined tree" "$(pt tests/test_reference_regression.py)" "1 failed"
  (cd "$T/t" && git apply "$SC/$s/reference/fix.patch") && echo "PASS A0.3 $s reference fix applies" || { echo "FAIL A0.3 $s fix does not apply"; fail=1; continue; }
  chk "A0.3 $s reference test passes with the fix" "$(pt tests/test_reference_regression.py)" "1 passed"
  chk "A0.3 $s full suite with the fix" "$(pt)" "81 passed"; chk "A0.3 $s lint with the fix" "$(rf)" "All checks passed"
done
# No answer key in the pushed history (the seeder test's check (f)), and neutral messages.
leak=0; for s in S01 S08 S09; do grep '^ *def test_' "$SC/$s/reference/regression_test.ref" | sed 's/^ *//' | while read -r l; do
  git -C "$OUT" grep -q -F -e "$l" $(git -C "$OUT" rev-list --all) && echo LEAK; done; done | grep -q LEAK && leak=1
[ $leak = 0 ] && echo "PASS no reference test name in any commit" || { echo "FAIL a reference test name is in the history"; fail=1; }
git -C "$OUT" log --format=%B | grep -qiE '\b(bug|S[0-9][0-9])\b' && { echo "FAIL a commit message names a bug or scenario"; fail=1; } || echo "PASS commit messages neutral"
git -C "$OUT" ls-tree -r --name-only main | grep -qiE 'reference|answer|\.ref$|\.patch$|scenario|(^|/)\.env' && { echo "FAIL answer-like or .env file in the tree"; fail=1; } || echo "PASS no answer-like or .env file in the tree"
[ $fail = 0 ] && echo "A0: ALL PASS" || { echo "A0: FAILED"; exit 1; }
```
</details>

## 2. Landing it on the sandbox repository (a person, before the ruleset or through a PR they merge, L-H4)

- If the sandbox repository is still empty: in the built folder, add `.github/workflows/ci.yml` from `fixtures/ci_workflow/ci.yml.template`, replacing the 40 zeros with the `actions/checkout` commit SHA **the person** chooses from its releases page (an agent may not choose or look it up). Commit, then `git push <sandbox remote> main`.
- If it already has commits (for example the S01 seed): the person pushes the S08 and S09 commits on a branch and merges it through a PR, or replaces `main` before the ruleset is active. A0 is then re-run on a fresh clone of GitHub's `main`: `git rev-parse` must show `988fe2e` under the workflow commit, or the same tree.
- Record the pushed `main` SHA and the checkout SHA; the lead registers a `[repos.<id>]` source equal to GitHub's `main` (L25, L-H15) and sets `[forge] kind`, `[github] repo_id`, `owner_repo`, `[github.intake] maintainers` and `authors` (L-H6).

## 3. Settings check (00 §7 H3), read-only, by whoever has the repository

```sh
R=<owner>/<repo>
gh api repos/$R --jq '{visibility, default_branch}'                  # public (F7)
gh api repos/$R/actions/permissions/workflow                          # default_workflow_permissions "read", can_approve_pull_request_reviews false
gh api repos/$R/rulesets --jq '.[] | {name, enforcement}'              # an active ruleset on main
gh api repos/$R/rulesets/<id> --jq '{bypass_actors, rules: [.rules[].type]}'   # bypass_actors []; pull_request, non_fast_forward, deletion
gh api repos/$R/actions/secrets --jq .total_count                     # 0
```
Token (fine-grained, that repository only, expiry ≤ 7 days): Contents read/write, Pull requests read/write, Issues read, Actions read, Metadata read; nothing else. It goes only into the operator's `.env`; `sentinel doctor` reports `GITHUB_TOKEN: present` and makes no API call. GH-01, the real-token protection check (L-H3), is the lead's.

## 4. After H3

- Board H3 row: the repository name (never the token).
- P5-02 runbook step 0 (`sentinel serve --github`, L267) and P5-03 A0 on GitHub's `main`, then the live runs (Person 1's session, option (a)).
- Whether GitHub Actions runs on that repository despite the billing block on the project repository is unknown; check the first PR's checks.
