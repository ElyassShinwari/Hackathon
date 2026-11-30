# L286 and L287: `sentinel setup`, checked for real

> By the lead, 2026-11-30. Two checks on the final code of the three changes of that afternoon (commit `1ab1936`, branch `p1/L287-setup-link`): one real end-to-end run from a single `setup` line, and one real fetch of a public GitHub repository. Both were made on the development host. Times are from `date -u`.

## 1. One line, from nothing to a fixed bug

**What was there before the command:** a fresh clone of the branch with `uv sync` done (no data directory, no registered repository of its own), a small git repository the lead wrote for this check, and a bug report as a text file.

- **The repository, `tinycart`:** one package with a `Cart` class (`add`, `count`, `total_cents`) and three passing tests. Its bug, put there on purpose: `total_cents` adds each item's unit price once and ignores the quantity.
- **The report, `bug.txt`:** a customer's e-mail in plain words: 3 pens at 1.50 and one book at 12.00 show a total of 13.50 where 16.50 is right, with a four-line example.
- **The key:** read from the lead's `.env` through `SENTINEL_ENV_FILE`, under its older name `ANTHROPIC_API_KEY`. So this run also shows that the older name still works on the code with decision L285.

**The command** (15:00:44 UTC, input closed, so no question could be answered):

```
uv run sentinel setup --repository /var/tmp/sentinel-setup-live/tinycart-repo \
    --description "A very small shopping cart library" \
    --report /var/tmp/sentinel-setup-live/bug.txt --run < /dev/null
```

**What it printed** (shortened only where marked):

```
1. API key: already in .env

2. Checks (the same as `sentinel doctor`):
git: 2.53.0
AI_API_KEY: present
[...]
sandbox level: docker
lifetime spend $11.80 of $120.00
doctor: ok

3. A repository to fix bugs in: [...]
   registered as tinycart-repo (branch main); its table is at the end of sentinel.toml.
   SENTINEL works on its own copy under .sentinel/sources/ and never on your folder.

4. A first bug report (.txt, .md, .eml, .html, .pdf, .vtt, .srt or .json).
   starting the run on tinycart-repo (profile judge, at most $1.50).
run: 01M8PFJ2XQGXJPZQEV9E2VEA1X
outcome: FIXED
[...]
cost: $0.0737, 71136 in / 1838 out tokens
```

| Measured | Value |
|---|---|
| Wall time of the whole command | 45.2 s (`time`), ended 15:01:29 UTC, exit code 0 |
| Outcome | FIXED; V1 to V5 passed and V6 passed (the run report) |
| Model calls, tool calls asked by the model | 14, 11 |
| Cost | $0.0737 (computed from usage and the price table, not a bill) |
| `sentinel trace verify` on the run | chain intact, 284 events checked |
| The table `setup` wrote | `[repos.tinycart-repo]`, `default_branch = "main"`, `packages = ["tinycart"]` (suggested from the copy), the description as given |

**Not published:** the run's trace. The export gate refused it (`trace:repo-not-allowlisted`): it publishes only traces of the repositories on its own list, and a repository registered by `setup` is not on it. That is the gate working as built, so the trace stays on the development host and this file gives the run's own numbers. n = 1.

## 2. A repository named by its GitHub link

In a throwaway project (the test kit's, with `doctor`'s Docker steps faked), `setup --repository https://github.com/jpvanhal/inflection --description "..."` fetched the repository through `HostGit.clone_bare_github` and registered it in 0.7 s: `registered as inflection (branch master)`, `packages = ["inflection"]`, the copy's origin file holds `https://github.com/jpvanhal/inflection.git`. The independent reviewer made the same fetch once more with a hostile operator configuration (an `insteadOf` rule, a credential helper, a proxy and `sslVerify=false` in the git configuration and the environment): the fetch still came from github.com, with one branch and no tags, and none of those settings took effect.

## What these two checks do not show

- A run on a repository fetched from GitHub (only the fetch and the registration were made; `inflection` was run eight times earlier from a local copy, `docs/results/PHASE5_RESULTS.md` section 10).
- The hidden prompt for the key on a real terminal (the tests type it through the test runner).
- A repository whose tests need a package, a private repository, or a large one.

## 3. A run started from the page (decision L288)

Made at 16:03 UTC on the code of branch `p1/L288-page-run` (commit `3267b4c`), in the same throwaway checkout as check 1, with the same registered library.

1. `uv run sentinel serve --inbox inbox --repo tinycart-repo --profile judge` was started (the event page on another port than the default).
2. A real browser (Chromium, driven by a script; the login token was read from `.env` inside the script and typed into the login form, never printed) opened the page. The "New run" box and the Refresh button were shown.
3. The script pasted a second bug report, written in other words by another "customer" about the same wrong total (4 notebooks at 2.00 show 2.00), and clicked **Run**. The page answered "handed to the inbox; the run appears in the list in a few seconds".
4. The watcher took the file (it is in `inbox/processed/` afterwards) and the run started by itself.

| Measured | Value |
|---|---|
| The run | `01M8PK5RTE67T0Y4B879Y0ESG3`, created 16:03:59 UTC, ended 16:04:40 UTC (`sentinel status`) |
| Outcome | FIXED |
| Cost | $0.08 (the page: $0.07618485 settled; computed from usage, not a bill) |
| The page afterwards | `docs/verification/L288_page_run.png`: both runs in the list, the new one selected, ENDED / FIXED |

n = 1. Not shown: the box with a report that is refused, a second browser, or a session that is not logged in (the unit tests cover the refusals; this is the one real pass).
