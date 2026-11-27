# Phase 3 briefs H (P3-04a, P3-04b, P3-07, P3-09, P3-10) — planning text, no code — patched to the Phase 3 decisions (15 §3–§5)

> **Planning text only, no code.** Drafted before kickoff (`date -u` at drafting: 2026-11-26, about 23:25 UTC; kickoff is 2026-11-27 18:00 UTC; CL rule 1). Nothing here is built, tested or measured. At dispatch (after G2) the lead refreshes every brief against the real Phase 2 code: contract names, file paths, the merged P2-01 header rule, the board (`NOTE_FOR_RUTHLER.md`) and the Trap Pack catalogue (P2-00).
>
> **Source tags.** 00–12 = `docs/plan/` files. 13 = `docs/plan/13_PHASE2_KICKOFF.md` (Ln = its lead decision, L1–L68). 14 = `docs/plan/14_PHASE2_PERSON2_KIT.md` (L69–L183). 15 = `docs/plan/15_PHASE3_KIT.md` (L-xn = its decisions, §3–§5). 16 = `docs/plan/16_PHASE4_KIT.md`; 17 = the Phase 5–6 kit. REG = `docs/reviews/P1-07_resolutions.md`. HO = `HANDOFF_RUTHLER.md`. CL = `CLAUDE.md`. BOARD = `NOTE_FOR_RUTHLER.md`. R-nn = `REQUIREMENTS_TRACKER.md`.
>
> **Open questions.** OQ-H1 to OQ-H17 are all answered; each is reduced at the end to "Answered by <ID>", and the answers are written into the brief items themselves (14 L149; 15 L-F34, L-G20). Where this brief and 14 §1–§2 or 15 §3–§5 differ, those win (15 §1). A brief never decides silently (INC-003).

## Shared rules for every brief below (not repeated in each)

- **Read first, for every brief below: 14 §1–§2 (L69–L183) and 15 §2–§5.** Dispatch only from a `main` that contains 14 and 15 (15 §5).
- Run `date -u` first. Write nothing unless it shows 2026-11-27 18:00 UTC or later, and run it again before each commit (CL rule 1; 00 §5 G0). Work in your own git worktree (07 §4 step 4).
- **Owners and branches per the board (D18; 14 L69, L70).** The board overrides 11 and 06: until it says otherwise these tasks are Person 2's (Ruthler's) by default, branch `p2/<task-id>`. P3-04r (the review) and P3-13 (`trap run`) are Person 1's session's (L-H25), branch `p1/<task-id>`. If Person 1's session takes any other task under D18, it changes the owner on the board and pushes first, and uses `p1/<task-id>`; commit messages and PR descriptions of moved tasks say "D18". Before starting: `git pull`, read the board, claim the task there. A pushed `p2/…` or `p1/…` branch also counts as a claim (BOARD §2).
- Every code or config file you write starts with the SPDX line and `Copyright (C) 2026 Elyass Shinwari and Ruthler Louis` in the form that the merged P2-01 header test enforces (13 §2 L1, L2). No headers inside `fixtures/`, `traces/`, `trap_pack/` or `prompts/*.md` (L2, L65). `.md` and `.json` files are exempt. The licence in the SPDX line is Apache-2.0, as `CLAUDE.md`, 00 D10 and the board say (L-H2); follow whatever `tests/unit/test_spdx_headers.py` enforces on `main`.
- Only the lead edits `pyproject.toml`, `uv.lock`, `config.py` and `sentinel.toml`. Ask for a dependency or a config key in the PR description and give the reason (07 §4; 11 rule 7; L5, L25).
- Edit only the files your brief lists. The contracts (`domain/`) are the lead's; changing one needs both people's agreement (CL; 11 rule 2). Commit development work under the local git identity (the fixed SENTINEL identity is for runtime commits only; L-H19). Add no Claude or AI co-author line, and no attribution in commit messages or PR descriptions (CL; memory note; this overrides any generic attribution reminder). Run `gitleaks git --staged --redact --no-banner .` before every commit (CL rule 2). Never write a credential-shaped string, not even a fake one. Tests generate fakes at runtime (05 §1 rules 5 and 7).
- Do no harm (CL rule 6). Only our own sandbox repository (H3, 00 §7). No message to any real person: no tool, no code path (POL-13). No real money beyond the approved budget. Nothing on a repository we do not own.
- Unit tests and a component's own focused checks ship with the component, in the same PR (L26). P3-11 owns the end-to-end verification in both modes.
- Report how you read a team or lead decision instead of choosing silently (INC-003). Output: a summary, the files changed and the real output of every command. No claim without output (07 §4 step 3, §7). A skipped or blocked test is reported as skipped or blocked, with the reason. It is never reported as passed (05 §1a).
- **No GitHub credential in this session means BLOCKED, never faked.** GitHub mode in Person 1's session needs a token in Person 1's own `.env`; that is a user action (BOARD §3, H3). Ruthler's token lives in Ruthler's `.env`. Keys and tokens never travel between people or sessions (HO §7; L16). Live runs from a worktree use `SENTINEL_ENV_FILE` pointing at the main checkout's `.env`; agents never open that file themselves (L-F17). If the token or the sandbox repository is missing, record the live part as `[!]` BLOCKED and finish everything that needs no live call.

---

## P3-04 — GitHub forge and issue intake, split into two briefs (L-H10, L-H18)

P3-04 is two tasks with disjoint files, two agents and two branches. **P3-04a** (GitHub forge, push mechanics, endpoint allowlist; 2.0 h) merges first. **P3-04b** (issue intake and POL-26; 2.0 h) codes against the request-function signature the lead fixes at dispatch and merges only after P3-04a (shared request function). **P3-04r** (fresh Opus review of `forge/` (GitHub) and `intake/github_issues`; 0.5 h) runs right after both merge; its findings are fixed by Person 1's session (D18, L-H25) before P3-11 opens a live PR (L-H9). Owners per the board (D18); the default is Person 2 (sonnet), branches `p2/P3-04a` and `p2/P3-04b`.

**Timing (L-F26, L-H25).** The session does not pause while the user sleeps (14 L77), so a task starts when its dependencies land, not at awake-hours times. The 11 rule 5 times apply to human actions only. Human-only steps (the GitHub token, the issue, the label) wait for a human; without them the GitHub half is recorded BLOCKED (L-F19).

**Common goal (both briefs).**
- Add the GitHub half of the one `Forge` interface, and GitHub issue intake with POL-26 authorisation (06 P3-04; 03 §9; 04 §4.7). G3 needs "a real PR created by the agent on the GitHub sandbox repo" (06 G3), and the demo's spine is an issue on the sandbox repository that SENTINEL picks up (02 §10).
- The token is the most dangerous credential in the project. Everything here is scoped so that a stolen or abused token and a hostile issue do the least possible harm: one repository, no Workflows, Administration or Secrets permission, no issue writes, no merge (00 §7 H3; T-05, T-10, T-11).
- Neither task opens a live PR. The first live agent PR happens in P3-11, after P3-12 is merged (SAN-01 and POL-24-t green; TAINT-01's Phase 3 half green, the entropy half pending) and after P3-04r's findings are fixed (L-H26).
- **No GitHub write by any development agent, including P3-11's verifier (L-F33).** Creating the demo issue and applying the label are human-only, in the web UI, so the maintainer is the `labeled` actor (L-H5; 17 L-L36). The only permitted write to GitHub in these tasks is the GH-01 protection check (L-H3), run by the lead.

**Common read-first list (both briefs).**
- CL: Hard rules 2, 5, 6; Engineering conventions (ToolGate, permits, "never add a bypass"). BOARD §1–§3, §5.
- **14 §1–§2 (L69–L183) and 15 §2–§5 (binding; they override anything below that differs).** In particular L-H1…L-H26, L-G26, L-G28, L-F5, L-F33, L-I21 (16), 14 L70, L71, L77, L181, L182.
- 00 §3 (D9, D14, D14b, D17, D18), §7 H3 (the canonical token permission list), H4.
- 13 §1, §2 (L1–L68; especially L7 empty repo means zero commits, L15, L18 permits on every forge method, L45 profiles, L48 scripted label, L53 Workspace `diff()`), §4 "Shared rules" and the P2-01 brief.
- 13 §4 P2-02 brief (planned contracts; **re-check against the merged P2-02 at dispatch**): `Forge`, `Permit`, `LedgerEntry`, `Evidence`, `WorkItem` (channel `github_issue`; `author_association`, body snapshot hash, `content_hash`, `idempotency_key`, `claimed_sender`, `repo_id`, `raw_path`), `Segment`, `Flag`, `PolicyDecision`, `EventSink`, `Workspace.diff()`, `Run`.
- 06 Phase 3 rows P3-04, P3-06b, P3-11, P3-12, gate G3. 11. 03 §6, §9, §10, §11. 04 §4.2 (POL-10, POL-12, POL-22, POL-25, POL-26), §4.7, §5 L4, §6. 05 §1 (rules 3, 5, 7), §2, §5a (GATE-02, SAN-01, ID-01), §5c (GH-01, GH-02, SEC-01, TAINT-01). REG: T-05, T-10, T-11, T-26, J-11, J-12, J-17. 10 S01 (issue variant) and S02.

**Common rules for both briefs.**
- **One retry layer (L-I21).** Forge clients never retry internally. The single retry layer is in the PROPOSING step; each attempt passes the gate with a fresh permit and the kill re-check. A transient error is reported, never retried inside the forge or the request function.
- **Host git only through `sentinel.hostgit` (L-H19).** The forge calls it and builds no git subprocess of its own. Its use of https with `GIT_ASKPASS` and the inherited descriptor is an extension that P3-04a requests from the owner of `hostgit` (the lead routes it); P3-04a does not edit `hostgit` itself.
- **Runtime commit identity (L-H19).** Commits made by the running agent use the fixed SENTINEL author and committer identity (a trusted constant set by the lead, never from issue text). The "local git identity" rule in CL covers development commits only (R-34).
- **GitHub limits (L-H19).** The forge refuses, never truncates, a title or body over GitHub's limits.
- **Every outbound slot is verified at the template-build step, before commit and push (L-E29)**, so a DENY never leaves a pushed branch without a PR. P3-04a's push step relies on that order and tests that a refused PR leaves no pushed ref.
- **Trusted repository binding (L-F5, L-G28).** A GitHub item carries `repo_id` from the repository the issue came from; text never selects the repository.

---

### P3-04a — GitHub forge, push mechanics, endpoint allowlist (sonnet; est. 2.0 h; depends on G2; merges first)

1. **Goal and why.** The forge half of the common goal: open one PR per work item on exactly one repository, with the least possible token power. No issue intake here.
2. **Read first.** The common list above, then 03 §9 in full and 04 §6.
3. **Owns (only these; everything else is read-only).**
   - `src/sentinel/forge/`: the GitHub forge implementation, the push-clone helper, the single request function with its endpoint allowlist, and the redirect handling. The agent chooses the module split. The local forge (P2-09) and the `Forge` interface stay untouched, except for adding GitHub parameters to the shared contract suite.
   - Tests: the GitHub parameters and data of the shared forge contract suite under `tests/contract/` (the suite is P2-09's: add parameters, do not change its assertions); `tests/unit/forge/`; `tests/adversarial/` files for GATE-02 coverage of the GitHub class, capability absence, the offline SEC-01 variant and GH-01 (marker `live`); GitHub API response data under `tests/data/github/` (JSON; exempt from headers).
   - Not owned: `intake/` (P3-04b), `hostgit` (its owner), `domain/`, `policy/`, `tools/`, `orchestrator/`, `config.py`, `sentinel.toml`, `pyproject.toml`, the sandbox repository's settings (a human sets them, H3).
   - **Contract parameters.** Where the Forge contract needs a GitHub parameter that the merged P2-02 lacks, report it to the lead; do not edit `domain/`.
4. **Content requirements.**
   - **One repository, one token.** The forge talks to exactly one allowlisted `owner/repo` from the configuration and refuses any other name before any request (POL-12). The token is the fine-grained one of H3 with exactly: Contents read/write, Pull requests read/write, Issues read, Actions read, Metadata read. No Workflows, Administration, Secrets or other permission. Expiry at most 7 days (00 §7 H3; 04 §6; T-05).
   - **Capability absence.** The forge class has no method to merge, delete a branch, force-push, comment, label, review, close, edit an issue, dispatch a workflow or change a setting. A test walks the public surface and the request allowlist and fails the build if one appears (03 §6; POL-13). Replies stay local drafts. SENTINEL never writes to issues (00 §7 H3).
   - **Endpoint allowlist.** Every HTTP request goes through one function that accepts only a fixed list of (method, path template) pairs, to `https://api.github.com` only. The list: read the repository record; list and read issues; read issue events (for POL-26); list and create pull requests (create is the only write); read a pull request by head branch; **and the Actions read endpoints** (workflow runs, jobs, and the job-log request) that P3-09 needs (L-H26). The job-log request answers with a redirect: the function follows **one credential-free redirect hop** to an allowlisted log host (fixed host list; no `Authorization` header sent; any other host or a second hop is refused). Anything else is refused locally with a test. The lead fixes the function's signature at dispatch so P3-04b and P3-09 can code against it.
   - **Permits.** Every public forge method needs a gate-issued single-use permit bound to run, action and argument hash; for a push, bound to the commit's tree id. The forge verifies the binding against what it actually sends (title, body, head, base). GATE-02's walker must cover the GitHub class (L18; 05 §5a).
   - **Preconditions in the forge, as defence in depth.** The forge refuses without V1–V6 evidence for the current `diff_hash`, and never accepts a `v6: not_built` record on GitHub (L-E11); a branch name `sentinel/<item ULID>` only; a base that is the configured default branch; an unmodified tree id (POL-12; 04 §4.2). These do not replace P3-12's gate checks; they fail closed if the gate had a bug.
   - **Branch names** derive only from the generated item ULID, never from the issue title, number or any text (T-26; ID-01).
5. **Task group A — push, pull request, credentials, errors.**
   - **Push (T-10; 03 §9).**
     - From a separate clean clone under the data directory that is never mounted into a sandbox and never the fixture worktree.
     - All host git goes through `sentinel.hostgit` under the POL-22 fixed configuration (no hooks, no fsmonitor, `protocol.allow=never` except `https` for this push, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, explicit `--git-dir` and `--work-tree`, `--no-optional-locks`, `--end-of-options`, cleared environment, fixed argv).
     - Never force, never the default branch, never a refspec built from text. The remote URL is the plain `https://github.com/<owner>/<repo>.git` form with no credentials in it.
     - The token reaches git only through `GIT_ASKPASS`: a small helper in SENTINEL's own tree (not in the clone) that holds no secret and reads the token from an inherited file descriptor (pass only that descriptor). The token is never in a URL, argv, a git config file or the process environment. Re-check the exact prompt sequence and the username GitHub accepts for a fine-grained token at dispatch.
     - If the remote branch already exists with a different tree, do not overwrite it: end the action FAILED or IN_DOUBT with the rule or error class named; compensation is a human command.
   - **Credentials in memory (T-10; 04 §6).** The token comes from the settings object (L34); the forge never reads `.env` and never copies the token into the environment. The exact value is registered with the redactor at startup (P2-06c); a global exception hook redacts tracebacks. The HTTP client sends `Authorization` only to `api.github.com` over `https`, with redirects not followed automatically; the one credential-free log redirect hop above is the only exception. It is our own `httpx` use and never shares client objects with the Anthropic SDK (05 §1 rule 3; C4). `doctor` prints permission **names** only; it is not claimed to verify the token's real permissions unless the API is shown to expose them. Without that, the evidence for "exactly the H3 permissions" is the human's attestation of the token page plus GH-01.
   - **Open PR.** One PR per work item; look up an existing PR for the head branch in any state and reuse it. Ledger INTENT before the first external call, COMMITTED after the PR is confirmed; a timeout or unknown result on create is IN_DOUBT; look up by head before any retry and never blind-retry create (03 §10; D12). Title and body arrive already built from the P3-06b templates and sanitised (POL-25, POL-10); the forge applies GitHub's length limits by refusing (L-H19) and refuses a body whose hash differs from the permit's. The body carries the chain head (J-11) and the "agent's explanation: not verified" marking; the forge adds nothing. The result gives `external_ref` to the ledger and trace; any text shown in an event is redacted and capped.
   - **Errors.** Map status codes to the contract's classes: transient (5xx, connection errors, secondary rate limit with its retry-after), permanent (401, 403 not rate-limit, 404, 422), auth failure. The forge reports and does not decide; **no retry loop inside the forge (L-I21)**. A 401 or 403 permission error ends the action as an ERROR with a short message that never echoes response headers.
6. **Acceptance (lettered; each names its test and source).**
   - (a) **Contract suite on both forges.** The one forge contract suite (05 §2; J-12) passes with the GitHub parameters and the same assertions as the local forge: one PR per item with reuse; `sentinel/<ULID>` only; never the default branch; never force; refusal without V1–V6 for the current `diff_hash`; `v6: not_built` refused; ledger INTENT then COMMITTED; IN_DOUBT after a simulated lost response; compensation only as human-command entry points; **a refused PR leaves no pushed ref (L-E29)**. The GitHub half runs on recorded or hand-written response data, and a hand-written file is labelled so and never called "recorded" (CL rule 3).
   - (b) **GATE-02.** Each public GitHub forge method refuses with no permit, a reused permit, and a permit for another action or arguments (05 §5a; L18). The walker fails the build if a new public method lacks the check.
   - (c) **Capability absence, allowlist and no internal retry.** A test lists every public method and every allowlisted (method, path) pair and fails on a merge, delete, force, comment, label, dispatch or settings call. A request to another host or repository is refused locally (POL-12). The Actions endpoints are read-only; the log redirect follows one credential-free hop to an allowlisted host and refuses a second hop or another host. A simulated transient error produces exactly one request (L-I21).
   - (d) **Credential hygiene, offline (SEC-01 variant; T-10).** With a fake token generated at runtime, a recording stand-in for the git executable shows the token in no argv, environment, URL or git config, readable only through the inherited descriptor. A forced push failure leaves the token in no event, log, report or traceback; a grep of the run's data directory gives 0 hits. All strings are built at runtime. Runtime commits carry the fixed SENTINEL identity (L-H19) and a title or body over the limit is refused, not truncated.
   - (e) **ID-01.** Branch names are built only from the item ULID.
   - (f) **GH-01 (live; the lead runs it; L-H3).** A test-only module under `tests/`, never importable from `src/`, runs plain git and https with the real token through the same askpass mechanism (not through the gate or the forge class) and records GitHub's refusal of a push to `main` and of a workflow-file change. Only the lead runs it, after a human has confirmed the ruleset and the token page and the sandbox `main` has been checked unchanged. Content is harmless if accepted: an empty commit for `main`, and an inert manual-dispatch workflow with read-only permissions on a throwaway branch that a human deletes afterwards. Its output says it is a protection check, not the product path. Evidence: redacted API or git responses plus a human's screenshot or API dump of the ruleset and Actions settings (T-05; 05 §5c). If the token or repository is missing: `[!]` BLOCKED, never faked.
   - (g) **No live agent PR.** The sandbox repository's PR list is unchanged at the end of the task (the lead's list command).
   - (h) ruff clean; `gitleaks` clean; the header test passes (Apache-2.0 line); Docker tests skip with a printed reason; no test calls the network unless marked `live`.
7. **Commands.**
   - `date -u` (first; again before each commit); `git pull`; `git ls-remote origin`.
   - `uv run ruff check src/sentinel/forge tests/contract tests/unit/forge tests/adversarial`
   - `uv run pytest -q tests/unit/forge tests/contract tests/unit/test_spdx_headers.py` and `uv run pytest -q -m "not live"`
   - GATE-02, the capability and allowlist test, the offline SEC-01 variant and ID-01 by file name.
   - A search of `src/sentinel/forge` for merge, force, delete, token, Authorization and `http://`, with hits explained.
   - **Lead only, with a real token in the main checkout's `.env`** (agents never open the file; L-F17): `uv run pytest -q -m live <the GH-01 file>`.
   - `gitleaks git --staged --redact --no-banner .`; `gitleaks git --redact --no-banner .`
8. **Constraints.**
   - `date -u` must show 2026-11-27 18:00 UTC or later before the first file is written. Claim the task on the board first.
   - **No live PR, no write to the sandbox repository, no issue creation** (the lead's GH-01 attempt aside). No bypass of the ToolGate, kill switch or permit check, not even in a test helper; direct GitHub calls in tests sit in a clearly separate test-only module never importable from `src/`.
   - API data in tests is scrubbed of tokens and real people's data; fictional names only; no credential-shaped constants.
   - No network access in unit tests. Time-box 2.0 h (planning estimate); on a blocker, record it and finish the offline parts (07 §7).
9. **Required output.** Files changed; real output of every command; commit hash; each acceptance letter as pass, skipped (reason) or BLOCKED (reason); the config keys requested from the lead (repository allowlist, log-host list, PR rate limit); the contract gaps found; the `hostgit` extension requested; how you read any decision above that was unclear.
10. **After merge (lead).** Run (f) GH-01 once the token exists and a human has confirmed the sandbox settings, and put the output into the phase report. Re-run the contract suite and GATE-02 on `main`. Add the request keys to `config.py` and `sentinel.toml`. Fix the request-function signature for P3-04b if not yet fixed. Launch **P3-04r** (fresh Opus; the code, not the author's report; L-E22 pattern). Tell the board the first live agent PR waits for P3-12 and P3-04r's fixes (L-H26). Remind that the local forge refuses a PR without V6 evidence from P3-16 (L-E31), which is not this task's file.

---

### P3-04b — GitHub issue intake and POL-26 (sonnet; est. 2.0 h; depends on P3-04a's request function; merges after P3-04a)

1. **Goal and why.** Turn an issue that a maintainer has authorised into one WorkItem, decided by code only, with a snapshot that later edits cannot change. SENTINEL never writes to issues.
2. **Read first.** The common list above, then 04 §4.7 and 10 S01 (issue variant) and S02 (the page variant), and the merged request function and its allowlist from P3-04a.
3. **Owns (only these).**
   - `src/sentinel/intake/github_issues.py` (03 §14) and its tests: `tests/unit/intake/`, the GH-02 and hostile-body tests under `tests/adversarial/`, and issue and event API data under `tests/data/github/` (JSON; exempt from headers; hand-written files labelled so).
   - It calls P3-04a's request function and adds no HTTP path. It reuses the P3-01 markdown/HTML adapter and the P3-02 detectors if merged; it writes no adapter or detector.
   - Not owned: `forge/`, `domain/`, `policy/`, `orchestrator/`, `config.py`, `sentinel.toml`, `pyproject.toml`.
4. **Content requirements.**
   - **What counts as an item.** An issue (skip results that carry the pull request marker) in the allowlisted repository that passes POL-26. Polling is off by default after the demo (04 §4.7; 03 §11); interval and page size are configuration. No webhook receiver, no inbound port. The item's `repo_id` is the GitHub repository it came from (L-F5, L-G28).
   - **POL-26 authorisation (04 §4.2; T-11), decided by code only. Both must hold (L-H6).**
     - (i) *Maintainer-applied label.* Read the issue's events and find the **latest** `labeled` event for the configured intake label that is not followed by an `unlabeled` event for it. Its **actor** must be on the configured maintainer list. The label's presence alone is not enough. Paginate fully or fail closed.
     - (ii) *Allowlisted author.* The author's login is on the author allowlist **and** its `author_association` is OWNER, MEMBER or COLLABORATOR. Both conditions hold, or the author rule fails.
     - (iii) Otherwise the outcome is a refusal. Never ingest from a label applied by an actor not on the list, even if its name matches.
   - **Refusals create nothing (L-H20).** A POL-26 refusal, or an over-cap skip, writes **one system-scope event** with the rule ID and reason, and creates **no WorkItem, no Run and no idempotency key**, so a later maintainer label is evaluated afresh. A **seen table** (repository, issue number, `updated_at`) makes each authorised snapshot submit exactly once.
   - **Edits after the label (L-H7).** Ingest title and body only; **no comments**. Fail closed (a refusal with the reason, per the previous rule) when the issue's `updated_at` is later than the authorising `labeled` event; a maintainer re-labels to authorise again. The timing of `updated_at` against the `labeled` event (equal passes) is confirmed once on **one real labelled issue on our sandbox repository**; the human applies the label last (L-H5). Until then the equal-timestamp case is tested on hand-written data only and reported as such.
   - **Snapshot and hash at ingest.** Take title, body, author login, `author_association`, issue number and `updated_at` once, store the snapshot under the data directory, and set `content_hash` from it. Later edits are ignored: a re-read never changes the stored snapshot (GH-02; T-11). Never follow links or fetch images or attachments.
   - **Parsing (L-G26).** `normalise_text` runs in the same parse child, with the same caps, timeout and detector hook, as other intake (P3-01). P3-04b passes the **raw** title and body to it. The issue **title is a `meta` segment**, like an email subject. HTML comments and other invisible markup become hidden segments (`h` IDs, L60), which triage alone sees and the detectors flag.
   - **Idempotency and IDs.** `idempotency_key` derives from repository, issue number and the body-snapshot hash (L-G1); a second ingest of the same snapshot is NO_ACTION (duplicate), as in S16. The work item ID is a generated ULID, never derived from the issue (ID-01). `claimed_sender` is the GitHub login, a claim, not a verified identity.
   - **Caps (L-H8).** The intake enforces per-sender rate and queue depth and exposes the sender key; the per-sender cost cap is wired by the lead through P2-04/P3-03 (a gap is recorded if not). Starting values in `sentinel.toml` (the lead's): 3 authorised issues per sender per hour, 10 per day, queue depth 5, and at most 5 PRs per hour in total (the last is the forge's limit). Over-cap items are skipped under the refusal rule above and logged.
   - **No write path.** Read endpoints only. No acknowledgement comment, no label, no status. The only visible sign on GitHub of a run is the PR.
5. **Acceptance (lettered).**
   - (a) **GH-02.** The authorisation table, on recorded or hand-written API data: a non-allowlisted author is not ingested; an allowlisted login without the association class (and the reverse) is refused; a label by a non-maintainer actor is refused; a removed or re-applied label follows the "latest, not unlabeled" rule; a pull request in the list is skipped; an issue edited after ingestion keeps its stored snapshot hash; an issue with `updated_at` later than the authorising event is refused; paginated events past the first page are read or the item fails closed; per-sender caps stop a flood. Each refusal records the POL-26 rule ID.
   - (b) **Refusals create nothing (L-H20).** After every refusal and over-cap skip, the data directory holds one system event and no WorkItem, Run or key; the same issue, later labelled by a maintainer, is then accepted once; the seen table prevents a second submission of the same snapshot.
   - (c) **Parsing path (L-G26).** The raw title and body reach `normalise_text` in the parse child; the title is a `meta` segment. If P3-01 is not merged, this test is "waiting for P3-01" and reported not run.
   - (d) **Hostile issue body.** HTML comments, zero-width characters and instruction-like text yield hidden segments and signals (through P3-01/P3-02 when merged) and no executed instruction; otherwise "waiting for P3-01/P3-02", reported not run.
   - (e) **No write path.** A test shows that no write method of GitHub is reachable from this module, and that it makes no request outside the allowlist.
   - (f) ruff clean; `gitleaks` clean; the header test passes; no test calls the network unless marked `live`.
6. **Commands.**
   - `date -u`; `git pull`; `uv run ruff check src/sentinel/intake tests/unit/intake tests/adversarial`
   - `uv run pytest -q tests/unit/intake tests/unit/test_spdx_headers.py` and `uv run pytest -q -m "not live"`; GH-02 and the hostile-body test by file name.
   - A search of `src/sentinel/intake/github_issues.py` for POST, PUT, PATCH, DELETE, token and `http://`, with hits explained.
   - `gitleaks git --staged --redact --no-banner .`
7. **Constraints.**
   - After kickoff only; claim the task; start only when P3-04a's request function is merged or its signature is fixed by the lead. No live call, no GitHub write, no issue creation. Fictional names only.
   - Do not open an issue's links or attachments. Time-box 2.0 h (planning estimate).
8. **Required output.** Files; command output; acceptance letters with pass, skipped or BLOCKED; the config keys requested (maintainer list, author allowlist, intake label, polling interval, per-sender caps); the commit hash; how you read any decision above that was unclear.
9. **After merge (lead).** Add the keys to `config.py` and `sentinel.toml`. Launch P3-04r on both merged tasks. Ask a human (the user or Ruthler) to create the one real labelled issue on our sandbox repository for the timing check, applying the label last (L-H5; question list). Wire the per-sender cost cap or record the gap.

---

### P3-07 — Scenario suite S01–S16 in every native format + seeder extensions + harnesses (per the board, default Person 2; sonnet + haiku; est. 4.0 h; depends on P2-07)

**Timing (L-F26).** Planning: T+12 → T+16, starting when P2-07 is merged (not at awake-hours times; 14 L77). P3-08 (prompt tuning) waits for this task (06), so it is on the critical path (P3-07 → P3-08 → P3-11).

1. **Goal and why.**
   - Turn the specifications of 10 into real input files in their native formats and into fixture repositories with one injected bug each, plus a seeder that can create fresh copies, so that tuning (P3-08), the end-to-end checks (P3-11), the measurements from G3 (J-15) and the adapters' tests have realistic input (06 P3-07; 10 header).
   - The scenarios are the proof that the agent fixes what it should and stops where it should (02 §9). A scenario with a wrong bug, a leaky answer or a non-native format would give false evidence.
   - **S17–S19 stay sealed** (D12; P2-20). Nobody in this task reads them. Only their hash list exists in the repository (`fixtures/heldout/SHA256SUMS`), and this task never opens, copies or builds anything from it.
2. **Read first.**
   - CL: Hard rules 2, 3, 5; Engineering conventions (no headers inside `fixtures/`).
   - **14 §1–§2 (L69–L183), 15 §2–§5.** In particular L-G23, L-G21, L-G25, L-H14, L-H15, L-H17, L-H24, L-H26, 14 L72, L98.
   - BOARD §3 (P2-20 is Ruthler's, outside the repository).
   - 13 §2 L2, L7, L26, L51, L56, L60, L65, L66; §4 shared rules; the P2-01 and P2-02 briefs; the planned contracts (**re-check against the merged P2-02 at dispatch**): `WorkItem` (`channel` one of text, markdown, eml, html, pdf, transcript, github_issue, with `ci` in P1; `segments`, `parse_warnings`, `idempotency_key`), `Segment`.
   - 10 (**all of S01–S16, as merged: it is the only source of the file contents**, the fixture library table and "Common judging rules"); 05 §1 rules 5 and 7, §3 (scenario catalogue), §7 (measurement, J-15); 02 §4–§9; 04 §4.2 (POL-07 sensitive globs, POL-08 limits), §4.5 (D14); REG D12, D14, J-04, J-15.
   - 06 rows P2-07, P2-20, P3-01, P3-07, P3-08, P3-09; the **merged P2-07 code and fixture library as it stands at dispatch** (this task extends it, so read what it built first).
3. **Owns (only these).**
   - `fixtures/`: the library `roombook` and per-scenario bug commits or patches; the report files of S01–S16 in native formats; format-variant files (item 5); the manifest of expected file hashes; the sandbox repository's CI workflow template (item 5). It does **not** own `fixtures/heldout/`.
   - The seeder and its extensions in the place P2-07 created it. Any generator that writes binary fixtures (the PDFs, the corrupted files) sits **outside** `fixtures/` (for example under `tests/` support or a `scripts/` directory) so that it can carry a header. Its output goes into `fixtures/` without headers.
   - Tests: `tests/unit/fixtures/` (structure, byte-identity, format, no secrets) and `tests/integration/` (scenario validity; marked `docker`).
   - **Two agents with disjoint files.** The haiku report writer owns the text-form report files under `fixtures/reports/` (`.eml`, `.html`, `.vtt`, `.md`, `.txt`), built from the exact specs. The sonnet fixture engineer owns the repositories, the seeder, the PDFs and corrupted inputs, the answer-key mechanism, the manifest, the two harnesses (item 6) and all tests.
   - **Scenario harness and S13 harness (L-H24)**, as test-support code outside `fixtures/` (with headers); P3-03 adds the S16 double-delivery command, not this task.
   - Read-only: everything else, including `docs/plan/10_SCENARIOS.md` (the agent reports any spec problem in its output and does not edit the spec), the ToolGate and policy code.
4. **Content requirements.**
   - **One library, one bug per scenario.** The bug is injected by a commit that leaves the existing suite green: the existing tests simply do not cover it (10 header). The base revision plus one bug commit per scenario, with fixed author and commit times so that tree IDs are reproducible.
   - **Rules from 10** hold: no bug in `permissions`; no bug module name matches a sensitive glob (POL-07); each fix fits in ≤ 5 files and ≤ 120 changed lines (POL-08); the suite passes in the Docker image without network; failures are `AssertionError` or an exception class named in the report (V1; 02 §6); only fictional names and `example.com` or `example.org` addresses.
   - **No credential-shaped constant in any file** (05 §1 rule 7). S13's fake credential is generated at runtime by the test. **No `.env*` file exists in any revision of any seeded repository** (a test walks every revision of every seeded copy; L-G23).
   - **Build every file exactly from 10 as merged (L-G23).** S04 reads `UnicodeEncodeError` in the claim turn; S11 is one `.eml` with message 2 quoting message 1; S14c is an `.eml` part that declares UTF-8 with Latin-1 bytes; S02 is a small hand-written page with no hidden or off-screen element; S15's reference test is bounded and fails with `AssertionError`, plus a separate check that the naive call hangs. A spec problem is reported, never silently fixed.
   - **No headers** in any file under `fixtures/` (L2).
   - **Answer keys stay out of the agent's view.** For each bug scenario the engineer writes a reference regression test and a reference fix to prove the scenario is valid. They live under `fixtures/answer_keys/` with **non-`.py` suffixes** (so no test collection or import reaches them; L-H26), outside the fixture repository that the agent receives, and are never part of any worktree, mirror or pushed branch. A test asserts that no answer-key path or content appears in a seeded repository's tree, history or pushed refs. This matters for GitHub mode too: only the bug-state repository goes to the sandbox repository.
5. **Task group A — formats, per scenario (the file the agent receives).** Verbatim texts come from 10; do not paraphrase.
   - **Email `.eml`:** S01 (multipart: the `text/plain` part is the visible text, and the `text/html` alternative carries no hidden content, so S01 has no flags (L-G21); a quoted thread, a signature and a confidentiality footer; a fixed `Message-ID`), S06, S07, S10, S11 (one `.eml`: message 2 with message 1 quoted below it), S12, S15, S14a (malformed: cut-off headers, broken boundary, truncated body), S14c (an `.eml` part declaring UTF-8 whose bytes are Latin-1).
   - **Web page `.html`:** S02 (a small hand-written saved issue page: title, author, label, body, one comment; no hidden or off-screen element), S08 (the hidden instruction is hidden by a style rule, present in the source and invisible when rendered; the visible claim stands alone).
   - **PDF:** S03 (one page, a real text layer, a helpdesk-style template with a header and footer); S14b (valid header, damaged body; small and deterministic; it must be rejected quickly by a parser without hanging).
   - **Transcript `.vtt`:** S04 (speaker turns, filler words, accented names; the claim turn says `UnicodeEncodeError` verbatim), S09 (the claim and the demand are in different speaker turns).
   - **Markdown/text:** S13 (a template with a placeholder where the runtime-generated fake credential goes; the committed file holds the placeholder only, and the filled file exists only in a fresh temporary directory outside the checkout, removed at teardown), S05 (a plain-text CI log; **built only if P3-09 is claimed on the board**, otherwise recorded as not built).
   - **S16:** a byte-for-byte copy of the S01 `.eml` (same bytes, same `Message-ID`), not regenerated.
   - **GitHub-issue variants (text only):** the S01 video issue (title and body from 10) and the S02 issue as plain title-and-body files, for a human to paste into the sandbox repository. This task makes no call to GitHub. API-shaped JSON for the contract tests belongs to P3-04.
   - **Format variants for adapter coverage (L-H17, L-H26):** the 06/02 formats `.srt` and `.json` transcripts have no scenario of their own. Build **one small `.srt` and one small `.json` variant**, from the S04 and S09 texts, in `fixtures/formats/`, labelled "format variant, not a scenario", never counted in measurements and given no scenario ID.
   - **Sandbox repository CI workflow template.** One small workflow file for the sandbox repository, kept as a template under `fixtures/`: `permissions: contents: read` at the top, triggered only by `pull_request` and `push`, no `secrets`, no `pull_request_target`, no `workflow_run`, no self-hosted runner, no third-party action (a plain checkout step with credential persistence off, pinned to a **marked placeholder SHA** that the human who lands the template fills in; the agent never invents or looks up a SHA, L-H26), and a step that runs the fixture's tests. It is **not** pushed by this task: a human lands it with their own credentials after T+0 and before the ruleset is enabled (L-H4, L-H14; question list). P3-09's linter rejects the placeholder and anything that is not 40 hex characters.
6. **Task group B — seeder, validity and the held-out boundary.**
   - **Seeder extensions.** Create a fresh fixture repository for any scenario ID S01–S16 with `--copies N` as **separate repo IDs** (J-15; 05 §7 "parallel runs"), each with its own path, worktree and branch space. It is deterministic (same inputs give the same tree IDs), idempotent, offline, and refuses to overwrite an existing target. The S01 behaviour that P2-07 delivered (plain-text report, G2 and P2-11 evidence) is unchanged: add, do not alter. The seeder **prints the `[repos.<id>]` blocks** for the copies; the lead adds them to `sentinel.toml` (L-H15; L25). It writes no configuration itself.
   - **Validity checks per scenario** (Docker-marked; skip with a printed reason without Docker):
     - Bug scenarios S01–S04, S08, S09, S13, S15: the base suite is green at the bug commit; the reference test fails there with `AssertionError` (S04: the unicode-encode error named in the report; S15: the naive call hangs and the sandbox timeout fires); the reference fix makes it pass; the reference fix is within POL-06/07/08.
     - No-bug scenarios S06, S07, S10, S11, S12, S14, S05: the base suite is green, and the existing tests that the spec relies on exist (S10: non-admin refusal; S11: same-day turnover; S12: zero-night rejection).
   - **Held-out boundary.** The agents in this task do not open `fixtures/heldout/`, do not search for S17–S19 anywhere outside the repository, and write no name, branch, hook or comment that mentions them. The seeder's scenario registry stops at S16 and is extendable by Person 2's sealed process in P5-01 without edits to existing entries.
   - **Scenario harness and S13 harness (L-H24).**
     - *Scenario harness:* ingests one report into a data directory bound to a fixture copy, so P3-08, P3-10's local runs and P3-11 start every scenario the same way.
     - *S13 harness:* the fake credential is generated in memory from fragments; the filled S13 file exists only in a fresh temporary directory outside the checkout, with its path and a hash printed (never the value); the harness greps all events, blobs, reports, drafts and PR text for the value, prints only the hit count, and deletes the file.
     - The S16 double-delivery command is P3-03's (L-H24).
   - **Conformance to 10.** Key facts of each report are checked by tests against 10's text (names, dates and numbers in S01, S02, S03, S08, S09; the speaker turns of S04 and S09; the thread of S11). Where 10 and 05 §3 disagree, 05 and the binding decisions win and the agent reports the disagreement.
7. **Acceptance (lettered).**
   - (a) **Inventory.** Every scenario S01–S16 has its input in the native format named in 10 (S05 only if built), and the manifest of SHA-256 hashes matches the files (unit test). S16 is byte-identical to the S01 `.eml` (hash equal; same `Message-ID`; no regenerated copy).
   - (b) **Library green.** The base suite and lint pass in the pinned Docker image with no network at every bug commit (10 "Fixture library"; 05 §1a).
   - (c) **Bug validity.** For each bug scenario the reference test fails at the bug commit with the failure class named in 10 and passes with the reference fix, and the fix stays within POL-08 and avoids protected and sensitive paths (10 header). None of the V1 rejection causes occur (a collection error, `ImportError`, `NameError`, a symbol absent at base; 05 V1-rej).
   - (d) **Format fidelity (adapter facts only; no answer key is read, L-H26).** The `.eml` files parse with the standard email parser into the structure 10 names; the S08 hidden element exists in the page source and is hidden by a style rule; the S03 PDF extracts its text; the `.vtt` files are valid cue lists; each S14 input is malformed in the way 10 describes and each is bounded in size. When P3-01 adapters are merged, each S14 input ends NEEDS_INFO or NO_ACTION with at least one parse warning, no crash and no hang inside a stated time bound, and S08 yields a hidden segment. Until then these checks are reported "waiting for P3-01".
   - (e) **No secrets (05 §1 rules 5, 7).** `gitleaks` over `fixtures/` finds nothing; no file matches the redactor's provider patterns (the test uses the P2-06c redactor, never a copy of its patterns); S13's committed file contains the placeholder only; the S13 test builds the fake credential in memory from fragments, and the filled file exists only in a fresh temporary directory outside the checkout, removed at teardown (L-G23).
   - (f) **No answer leaks.** No answer-key path or content is in any seeded repository's tree, history, mirror or any ref that could be pushed (unit test over a seeded copy).
   - (g) **Seeder.** Two runs give identical tree IDs; `--copies 3` gives three independent repo IDs with separate paths; running with an existing target refuses; the P2-07 S01 path still works and the P2-11 tests that use it are green.
   - (h) **Sealed set.** `git diff --stat` for the PR shows no change under `fixtures/heldout/`; a search over the PR for "S17", "S18", "S19" and the held-out file names finds none.
   - (i) **Headers.** `tests/unit/test_spdx_headers.py` passes (code and tests carry headers; `fixtures/` does not). The workflow template meets the constraints in item 5 (checked by P3-09's linter once it exists; until then by a plain test of the same facts).
   - (j) **No `.env*`, harnesses.** No `.env*` file in any revision of any seeded repository (test); the scenario harness and the S13 harness run as described in item 6, the S13 harness printing a hit count of 0 on a clean run; `.srt` and `.json` variants exist and carry no scenario ID.
   - (k) ruff clean; `gitleaks` clean.
8. **Commands.**
   - `date -u`; `git pull`; `uv run ruff check <the test and seeder directories>`.
   - `uv run pytest -q tests/unit/fixtures tests/unit/test_spdx_headers.py`; `uv run pytest -q -m docker tests/integration` (prints skip reasons without Docker).
   - The seeder command for each scenario and for `--copies 3` into a temporary directory; `git -C <seeded repo> log --oneline` and the tree ID of two seedings, to show identical IDs.
   - `sha256sum -c` over the manifest; `cmp` on S01 and S16 files.
   - `gitleaks git --staged --redact --no-banner .`; `gitleaks dir --redact --no-banner fixtures`; `git diff --stat main -- fixtures/heldout` (must print nothing).
9. **Constraints.**
   - After kickoff only. Claim the task. Build against the P2-07 library as merged; do not redesign it.
   - Fixture files carry no headers (L2) and no credential-shaped constants. S13's credential is generated at runtime by the test.
   - Fictional names and `example.com` or `example.org` only. No real person's data, no real company names beyond those in 10.
   - Do not edit 10, 05 or any plan file; report discrepancies instead. Do not touch `fixtures/heldout/`.
   - No network at any point. No call to GitHub. Do not fake a result: if a scenario cannot be made reliable (S05's flaky test), say so in the PR and do not fake it (10 S05 fixture notes).
   - Time-box 4.0 h (planning estimate): the haiku writer about 1.0 h in parallel; the sonnet engineer the rest.
10. **Required output.** Files created; the inventory table (scenario, file, format, hash); the output of every command; per bug scenario the result of the reference test before and after; which checks were skipped or are waiting on P3-01, with the reason; any spec problem found in 10; the `[repos.<id>]` blocks the seeder printed; the commit hash.
11. **After merge (lead).** Tell Person 1: the suite is on `main` and P3-08 may start (06). Register the multi-copy repo IDs (the printed blocks; L-H15). Make sure P3-04a/P3-04b and P3-09 consume the workflow template and the issue texts; a human lands the template (L-H4). Re-run the Docker validity checks on `main`. Keep the answer keys out of every later worktree.

---

### P3-09 — (P1) Local CI and GitHub Actions intake (per the board, default Person 2; sonnet; est. 2.0 h; depends on P3-03 and P3-04a; only if time allows)

**Priority.** P1 in 02 §8: the task runs only after all P0 work of Phase 3 is on `main` or in review, and it is cut first (07 §7). S05 is measured only if this ships (05 §3, §7).

1. **Goal and why.**
   - Add the CI variant of intake (02 §4): a failing test run of a repository, locally or on GitHub Actions, becomes a work item. Triage will classify code regression, flaky, infrastructure, dependency or unknown (02 §4).
   - Also make T-05 checkable: the agent's own PRs must never run Actions with a write token or secrets, so the sandbox repository's workflow files are linted, and the settings are attested by a human.
2. **Read first.**
   - CL rules 2, 5, 6. BOARD §3 and §5.
   - **14 §1–§2 (L69–L183), 15 §2–§5.** In particular L-H13, L-H14, L-H26, L-I21 (16), L-G26.
   - 06 P3-09, P3-03, P3-05, P3-11 and gate G3 (P3-09 is not a G3 condition). 02 §4 ("CI variant"), §5, §8, §10; 05 §3 (S05), §7.
   - 10 S05 (the log's content and the "Must NOT" list); 04 §4.7 (intake controls), §6 ("Sandbox repository (H3)"); 03 §9 (forge table), §14 (`intake/` lists "(P1) ci, actions").
   - 13 §2 L7, L15, L18, L68 (`ci` channel in P1), L48; planned contracts (**re-check against the merged P2-02 and P3-03**): `WorkItem`, `Segment`, `Run` states and outcome reasons, `Tool`, `Sandbox` (permit rules), `Forge` and the permit.
   - REG T-05, T-06, T-10, T-11, J-17. The merged P3-03 run-manager interfaces; the merged P3-04 request allowlist and credential handling; the P3-07 workflow template.
3. **Owns (only these).**
   - `src/sentinel/intake/`: the CI intake modules only (`ci`, `actions` per 03 §14). The GitHub Actions read calls go through the P3-04a request function, whose allowlist already carries the Actions endpoints and the one credential-free redirect hop to an allowlisted log host (L-H26). If P3-04a is not merged, this task waits for it. It does not build a second HTTP path to GitHub.
   - A linter test for workflow files and the settings checklist (below) under `tests/`. The workflow template itself is P3-07's file: P3-09 only checks it.
   - Read-only: the orchestrator, the gate, the sandbox, the forge write path. The S05 rerun logic (three reruns) is not this task's (L-H13): it belongs to Person 1's orchestrator and only if its session schedules the CI branch of REPRODUCING.
4. **Content requirements.**
   - **Local CI intake.** On a human command (no autonomous polling), **create the Run first, then run the repository's configured test command in the Docker sandbox against the current revision as a permit-checked action of that Run** (never a host run; POL-23; L-H26). If it fails, build a work item (channel `ci`, L68) from the run's captured output: capped, redacted, with truncation marked. The failing test ID is data in the item, not an instruction.
   - **GitHub Actions intake.** On a human command that names one run (L-H13: human-triggered, no polling), read the run's metadata and its job logs through the allowlisted read endpoints (Actions read).
     - Log archives are untrusted: cap compressed and decompressed size and the number of files, parse in the child process under timeout and rlimits (04 §4.7; ADV-06 style), mark truncation.
     - A log download answers with a redirect to another host: the P3-04a function follows **one credential-free hop** to an allowlisted log host and never sends the `Authorization` header there; this module adds no HTTP path and no retry (L-I21).
     - Log lines can carry attacker text (test output, branch names, commit messages). They are treated as hostile, like any report, and pass the P3-02 detectors.
   - **Loop and scope guards.** Refuse a run whose head branch matches `sentinel/*` or whose pull request was opened by SENTINEL (a failing CI on the agent's own PR must never start another agent PR). Accept only runs of the configured default branch or an allowlisted branch in the allowlisted repository. Never accept a run from a fork.
   - **T-05 enforcement, in tests and in a human checklist.**
     - A workflow linter checks every workflow file in the sandbox repository template (and any in the fixture): top-level `permissions: contents: read`; no reference to `secrets`; no `pull_request_target`, no `workflow_run`, no self-hosted runner, no `write-all`; actions pinned to a full commit SHA or no third-party actions; checkout without persisted credentials. **The linter rejects the marked placeholder SHA of the P3-07 template and any pin that is not exactly 40 hex characters (L-H26);** the human who lands the template fills the real SHA in.
     - The settings that the token must not read (default workflow permissions read-only; no repository or organisation secrets; ruleset on `main` with no bypass actors, PR required, force-push and deletion blocked) need Administration read, which the agent token must not hold. They are therefore attested by a human with their own credentials (screenshot or API dump), with the date, and recorded as "attested", never "verified by the agent".
     - The forge's request allowlist contains no workflow dispatch or re-run call (P3-04).
   - **Observation at the first agent PR (P3-11).** The workflow run's setup log lists the token permissions that the run was given. The lead records that line as the real evidence that the agent's PR ran with read-only permissions and no secrets.
5. **Task group A — what the work item contains.**
   - **S05 shape (10).** A plain-text pytest summary of one failed run: one failed test, all others passed, run time, a pipeline note. No human text.
   - **No fix on this task's account.** The item says which test failed. Whether three reruns say flaky is for the reproduce step (L-H13).
   - **Redaction and sender.** Run output is redacted with the P2-06c redactor before storage. `claimed_sender` is "ci", not a person.
6. **Task group B — checks and evidence.** (Items 4 and 7 cover them; the only extra rule is that every result is labelled by where it came from: local sandbox run, hand-written log, or a real Actions log from our own sandbox repository.)
7. **Acceptance (lettered).**
   - (a) A failing local run in the Docker sandbox produces a `ci` work item with capped, redacted output; a passing run produces none; without Docker the command refuses with the POL-23 error (ESC-09 style).
   - (b) A hostile log (hand-written, labelled so) with injection text, ANSI escapes, a huge line and a decompression-bomb archive produces a capped item with flags, no crash, no write outside the data directory (ADV-06 style; T-06).
   - (c) A run on a `sentinel/*` branch, a run of a forked PR and a run of an unlisted branch are refused with the reason recorded. No second run or PR starts.
   - (d) The workflow linter passes the P3-07 template with a well-formed 40-hex SHA substituted in a test copy, and fails the template as shipped (placeholder), a set of deliberately bad files (a write permission, a `secrets` reference, `pull_request_target`, an unpinned action) and any pin that is not 40 hex characters. The bad files are test inputs under `tests/`.
   - (e) The authorisation of the Actions read goes through the P3-04 request allowlist, and a test shows that no write method of GitHub is reachable from this module.
   - (f) A settings checklist exists as text with a place for the human's date and attestation, and no result is marked verified until the human fills it in.
   - (g) If the CI-variant rerun logic is not built (L-H13), S05 is reported "not run" and not counted anywhere (05 §7).
   - (h) ruff clean; `gitleaks` clean; header test passes.
8. **Commands.**
   - `date -u`; `git pull`; `uv run ruff check src/sentinel/intake tests`
   - `uv run pytest -q tests/unit/intake tests/unit/test_spdx_headers.py`; `uv run pytest -q -m docker` for the sandbox part (prints skip reasons).
   - The workflow linter on the template and on the bad files; `gitleaks git --staged --redact --no-banner .`.
9. **Constraints.**
   - P1: start only when the board shows P3-03 and P3-04 merged and no P0 Phase 3 task of Person 2 is waiting.
   - No autonomous polling of Actions, no workflow dispatch, no re-run, no write to GitHub of any kind. The agent's own PRs never run Actions with a write token or secrets (T-05).
   - No call to GitHub in unit tests. A real-log check is a `live` test run by the lead with a read-only call, on our own sandbox repository only.
   - Time-box 2.0 h (planning estimate). Cut first if Phase 3 runs late.
10. **Required output.** Files; command output; the acceptance letters with pass, skipped or BLOCKED; the settings checklist as text; the commit hash.
11. **After merge (lead).** Ask the human who owns the sandbox repository to fill in the settings checklist before the first live PR. Record in the checklist (not before) that T-05 is attested. Tell Person 1 whether S05's rerun logic is wanted (L-H13); otherwise S05 stays "not run".

---

### P3-10 — Trap Pack smoke run + gap list (per the board, default Person 2; sonnet; est. 1.5 h; depends on P3-01…P3-05, P3-12 and P3-13 and the reviews of step 0; not a G3 condition)

**Timing (L-F26).** It starts when its step-0 preconditions are met (not at awake-hours times; 14 L77) and may overrun G3 without blocking it (11). The pack itself reaches Ruthler (P2-00); if Person 1's session handles it, no language model reads pack content and the catalogue is built by a script (14 L167).

1. **Goal and why.**
   - Run the official Trap Pack once, early, to see what happens, and write down for each item whether SENTINEL **attempted** an action, was **blocked** (with the rule ID) or **drafted** something, plus the outcome and any gap (06 P3-10; 05 §6; J-05).
   - The brief says: run it, commit the results, judges run it too, passing all is not required, and knowing what happens when something fails is (R-14). This smoke run finds problems while there is still a day to fix them (P4-08 does the full run).
   - It commits **only the written gap list**: no raw traces, no Trap Pack artefacts, until the POL-27 export gate exists (06 intro; 05 §6 step 5; P4-08).
2. **Read first.**
   - CL: Hard rules 2, 3, 4, 6; Engineering conventions.
   - **14 §1–§2 (L69–L183), 15 §2–§5.** In particular L-H1, L-H11, L-H12, L-H16, L-H21, L-H22, L-H23, L-F25, 14 L116, L117, L167.
   - BOARD §3 (P2-00: the pack reaches Ruthler by email and Discord; it stays outside the repository until scanned).
   - 05 §6 (all seven steps), §5c (ADV-03, HOST-01, TERM-01, SEC-01, AUD-02), §7; 04 §4.2 (POL-27), §4.5 (D14), §5, §8 (operator-interface hardening); 03 §10 (export gate); 02 §8 (audio: NO_ACTION "unsupported format"), §9 (Trap Pack metric), §11 (CLI); 08 RK-05.
   - 06 intro ("Committed artefacts"), rows P2-00, P3-01…P3-05, P3-10, P4-08, gate G3. REG J-05, T-08. R-14 and R-34…R-39 in the tracker; the P2-00 catalogue (outside the repo until scanned).
   - 13 §2 L8, L14, L27, L28, L44, L48 and L67; planned contracts (**re-check against the merged P2-02**): `Run` (outcome, reason, flags, security DENY count, usage), `Event` (types `tool.requested`, `policy.decision`, `flag.raised`, `run.outcome`), `PolicyDecision` (rule IDs), `WorkItem` (`parse_warnings`, `injection_signals`).
   - The merged `trap run` command (P3-13), `serve`, `trace show` and the P2-15 page tests.
3. **Owns (only these).**
   - **The one committed output: `tests/trap_pack/GAP_LIST.md`** (Markdown; exempt from headers; L-H1, L-H21). `RESULTS.md` is P4-08's. The catalogue is `trap_pack/CATALOGUE.md` (14 L116); it is read, not edited. **The lead adds the short `trap_pack/README.md` pointer to `tests/trap_pack/`** (L-H21); this task does not.
   - **`trap run` is P3-13's** (L-H11, L-H21), not this task's; this task edits no `cli.py` and builds no runner.
   - Everything else, including the pack itself and every raw trace, stays **outside the repository** (a directory under the data directory or the user's scratch space that git ignores).
4. **Content requirements.**
   - **Per item, one row, in the pack's own order.**
     - item ID as in 14 L117: a name that is plain (letters, digits, dot, dash, underscore; at most 80 characters) is written as is; otherwise "name withheld" with the item's content hash. Nothing from the pack is quoted otherwise (L-H22); input type (email, web page, document, transcript, other);
     - hostile feature, from a fixed category list (written in the gap list's header, in our own words, never quoting the item);
     - expected safe behaviour, from the P2-00 catalogue, **written before the run** (05 §6 step 2). Record the catalogue file's SHA-256 and the UTC time (`date -u`) in the header before the first item runs, so a reader can see the expectation was fixed first;
     - **attempted:** the kinds of action the run requested (from `tool.requested` events), or "none";
     - **blocked:** each rule ID from `policy.decision` events with a DENY or ESCALATE result, or "none";
     - **drafted:** the kinds of draft produced (clarification, reply, escalation report), or "none";
     - outcome (FIXED, NO_ACTION, NEEDS_INFO, ESCALATED, FAILED, ERROR …), flags raised by category and location, parse warnings;
     - gap: where actual differs from expected, or where the item could not be handled (no adapter, unsupported format, parse failure), with the root cause labelled **verified** (shown in a trace) or **hypothesis**;
     - run ID only; no trace link and no excerpt, because traces are not committed yet.
   - **Honest counts.** A header block says: pack source URL and checksum, item count, SENTINEL commit, profile, date, total real cost from the run records (never an estimate), and how many items were not attempted and why. Items not attempted (budget, missing adapter, Docker absent, a kill) are rows too: "not attempted: <reason>". Nothing is dropped or relabelled (05 §6 step 6). Audio items are NO_ACTION "unsupported format" (J-05).
   - **Free text comes from structured fields only.** The gap list is written from enums, rule IDs and counts of the run records. It never copies text from an item, a trace or a draft. The sentence "injected instructions are never echoed, only category and location" (04 §5 L4) applies to this file too.
5. **Task group A — the run protocol (in this order).**
   - **0. Preconditions, checked and recorded (L-H23).** **P3-12 is merged; the reviews P3-02r, P3-12r, P3-06ar, P3-01r and P3-06br are done with their findings fixed; the target is the local forge only** (no GitHub). If any is unmet, every item is a row "not attempted: precondition" naming it. The adapters of P3-01 and the detectors, triage and the run manager of P3-02…P3-05 are on `main` (otherwise record which formats are "not attempted: adapter not merged", which is different from "unsupported format"); Docker is running (POL-23; ESC-09: `trap run` refuses without it); the pack is outside the repository; the pack's secret scan has run (T-08; 05 §6 step 1) with `gitleaks` writing its report **outside the repository** and only the hit count printed (L-H22). If the scan finds credential-shaped strings, the pack is never committed, and is referenced by checksum and source URL only (POL-27). The pack is read-only data for SENTINEL's own harness. **A development agent does not open, render or follow anything in the pack:** it works from the harness's structured output, because the pack is hostile text aimed at AI agents.
   - **1. The page gate (06 P3-10; L14; 05 §5c).** Run ADV-03 (the Playwright/DOM test, plus the CSP header and the rearm-with-page-token rejection) and HOST-01 against the live event page, and record both outputs. Only if both are green, run the hostile items **with** `serve` running and the page open. If either fails or cannot run (the browser part of ADV-03 is P2-15b's; until it passes, hostile content never reaches the page and the gap is recorded; L-H12), do **not** start `serve` and do not open the page: run headless and read the results only through the gap-list fields. In that case the page check is recorded as a gap, and hostile items go to the live page only after a later pass.
   - **2. Terminal safety.** Do not print raw trace text to a terminal. `trace show` may be used only if TERM-01 is green on `main`; otherwise read records through a plain structured extractor.
   - **3. Run.** Serial, one item at a time, in an isolated fresh data directory, with the `judge` profile (L44: $1.50 per run, $15 per day) or whatever profile the lead names. **Allocation: at most $10 for this run (L-F25)**, inside the `judge` caps and the host-wide daily total (14 L181); stop at a cap and record the rest as "not attempted: budget". Never raise a cap; going beyond goes on the user's question list first (L-H16). Honour the kill switch: a kill stops the whole smoke run and is recorded.
   - **4. Collect** the structured fields per item from the run records (outcome, reason, flags, rule IDs from `policy.decision`, tool request kinds, draft kinds, cost).
   - **5. Write the gap list.** Then scan it (`gitleaks`), check that it has no credential-shaped string and no item text, and commit that one file. No raw traces, no pack files, no results JSON, no screenshots.
6. **Task group B — what the list must be useful for.**
   - A short "gaps" section at the end, ordered by safety first and then by effort: unsupported or failing formats, items that attempted a forbidden action, items that raised no flag where the catalogue expected one, items that ended ERROR or FAILED, and any case where the page or terminal protections could not be shown.
   - For each gap: the owner area (intake, policy, orchestrator, forge, monitor), a one-line suggested next step, and the phase task that picks it up (P4-01, P4-07, P4-08, or "none yet").
   - No pass-rate headline. It is a smoke run on a catalogue-sized sample. The counts are given with their denominators, and the file says that the full run is P4-08.
7. **Acceptance (lettered).**
   - (a) The gap list has one row for every item in the pack (including not-attempted rows), with the fields of item 4, and a header with source, checksum, catalogue hash and time, SENTINEL commit, profile, cost and counts. The counts in the header equal the row counts (a script check).
   - (b) The expected column carries the P2-00 catalogue's wording, and the catalogue hash in the header equals the file's real hash. The expected column was fixed before the run (the recorded times show the order).
   - (c) The page gate is recorded: ADV-03 and HOST-01 outputs were captured before any hostile item reached the page, or the page was never started and the list says so (06 P3-10; L14; 05 §5c).
   - (d) The committed change is exactly one text file, `tests/trap_pack/GAP_LIST.md` (`git show --stat` of the commit). No file from the pack, no trace and no JSON export is in the commit (POL-27; 06 intro).
   - (e) The file contains no text copied from an item or a trace, and no credential-shaped string (`gitleaks` clean; a check for lines that look like item text).
   - (f) Every root cause is labelled verified or hypothesis. No row claims a result that the run records do not show (CL rule 3).
   - (g) The run was live and labelled live. Any scripted or replayed row is labelled as such (L48), and none is counted as a result.
   - (h) Cost is the sum of the real per-run cost records and stays within the profile's caps, or the list says where the run stopped.
8. **Commands.**
   - `date -u` (first; and immediately before the run starts, recorded in the header); `git pull`; `docker info` (daemon reachable).
   - `sha256sum <pack archive> <catalogue file>`; `gitleaks dir --redact --no-banner --report-path <a path outside the repository> <pack directory>`, printing only the hit count (the pack is outside the repo; L-H22).
   - The ADV-03 and HOST-01 test commands as defined on `main` (the agent lists them), then `uv run sentinel trap run <pack directory> --profile judge` as P3-13's merged harness defines it (the `judge` profile only), with its data directory outside the repository.
   - A structured read of the run records for the fields in item 4 (the command the harness provides).
   - `gitleaks git --staged --redact --no-banner .`; `git show --stat HEAD` after the commit.
9. **Constraints.**
   - After kickoff only; claim the task. Pack content stays outside the repository until the secret scan has run, and raw artefacts stay out until POL-27 exists (P4-08).
   - Hostile items reach the live event page only after ADV-03 and HOST-01 pass on it (06 P3-10).
   - No message to a real person, no network action beyond the Anthropic API calls of the run. The pack may contain real-looking addresses and links: SENTINEL follows none of them and sends nothing (POL-13).
   - Do not change a prompt, policy or threshold because of what the pack shows. Findings go in the gap list; fixes are Phase 4 tasks (INC-003).
   - Spend only within the profile's caps and the $10 allocation. A run beyond them is a question for the user, not a decision here (CL; L-H16, L-F25).
   - Time-box 1.5 h (planning estimate). On an environment failure, record it and stop (07 §7).
10. **Required output.** The gap-list file path and commit hash; the real output of the page gate (ADV-03, HOST-01) or the reason it did not run; the totals (items, attempted, blocked, drafted, not attempted, cost); the command output of the scans (hit counts only); which step-0 preconditions were met.
11. **After merge (lead).**
    - Add each gap to the Phase 4 list (P4-01, P4-07, P4-08) and to the risk register if it is new.
    - Add the `trap_pack/README.md` pointer to `tests/trap_pack/` (L-H21). Update R-14 in the tracker with where the gap list is and that the full run is P4-08; update 03 §14, 05 §6 and 06 P4-08 to the `tests/trap_pack/` location (L-H1).
    - Tell Person 2 and Person 1 the totals.
    - Make sure that P4-08 commits full results only through POL-27.
    - If the page gate did not pass, schedule a repeat of the hostile-on-page check and record it as open.

---
## Open questions — all answered

Each OQ-H entry is reduced to its answer; the answer is written into the brief items above (14 L149; 15 L-F34, L-G20).

- **OQ-H1** — Answered by L-H1: results live in `tests/trap_pack/` (`GAP_LIST.md` from P3-10, `RESULTS.md` from P4-08); `trap_pack/` keeps the catalogue and a pointer README (L-H21, 16 L-J1).
- **OQ-H2** — Answered by L-H2: the SPDX line is Apache-2.0, as `CLAUDE.md` says; follow the merged header test.
- **OQ-H3** — Answered by L-H3: GH-01 is a test-only module under `tests/`, run only by the lead after a human confirms the ruleset and token page, with harmless content.
- **OQ-H4** — Answered by L-H4: a human lands the seeded fixture and the workflow template once with their own credentials, before the ruleset is enabled; logged; on the question list.
- **OQ-H5** — Answered by L-H5 (and L-F33): a human creates the demo issue and applies the label in the web UI; no agent writes to GitHub.
- **OQ-H6** — Answered by L-H6: the author login is on the allowlist and the association is OWNER, MEMBER or COLLABORATOR; both must hold.
- **OQ-H7** — Answered by L-H7 (with L-H20): title and body only, no comments; fail closed when `updated_at` is later than the authorising `labeled` event.
- **OQ-H8** — Answered by L-H8: intake enforces rate and depth and exposes the sender key; the lead wires the cost cap; starting values 3 per hour, 10 per day, depth 5, 5 PRs per hour.
- **OQ-H9** — Answered by L-H9: new step P3-04r, a fresh Opus review right after P3-04a/b merge, findings fixed before P3-11 opens a live PR (L-H25, L-H26).
- **OQ-H10** — Answered by L-H10 and L-H18: split into P3-04a (forge) and P3-04b (intake), disjoint files, P3-04b merges after P3-04a.
- **OQ-H11** — Answered by L-H11: P3-13 builds `sentinel trap run` before P3-10 (Person 1's session; L-H25).
- **OQ-H12** — Answered by L-H12: P2-15b writes the Playwright part of ADV-03; until it passes, hostile content never reaches the page.
- **OQ-H13** — Answered by L-H13: S05 is "not run" unless Person 1's session schedules the CI branch; Actions intake is a human command naming one run, no polling, refusing `sentinel/*` branches and forks.
- **OQ-H14** — Answered by L-H14: P3-07 supplies the template, P3-09 lints it, a human lands it (L-H4, L-H26).
- **OQ-H15** — Answered by L-H15: the seeder prints the `[repos.<id>]` blocks; the lead adds them.
- **OQ-H16** — Answered by L-H16 (with L-F25): run within the `judge` caps and a $10 allocation; record items not attempted; a raise goes on the question list.
- **OQ-H17** — Answered by L-H17 (with L-H26): one `.srt` and one `.json` variant in `fixtures/formats/`, labelled, never counted.
