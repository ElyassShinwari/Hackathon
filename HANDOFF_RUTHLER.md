# Handoff for Ruthler (Person 2)

> **Planning record.** This file was written before or during the build to plan the work, and it is kept for transparency (decision L-L17). Where it differs from the shipped project, the README, `AGENT.md`, `SAFETY.md`, the code and the committed traces are authoritative.

> **Every new Claude Code session starts with the sync in `CLAUDE.md` ("Sync first"): fetch, fast-forward `main`, merge `origin/main` into your task branch.**
>
> **Update 2026-11-26/27: read [`NOTE_FOR_RUTHLER.md`](NOTE_FOR_RUTHLER.md) first.** It is the live task board (D18). Several of your Phase 2 tasks moved to Person 1's session, P1-04 and P1-06 are done, and the licence is now Apache-2.0. Where this handoff and the board disagree on who does a task, the board wins.

Written on 2026-11-25 by Person 1's session, after Person 1's Phase 1 work was merged to `main`. Start here. Each section links to the plan file that is the source of truth; if this file and a plan file disagree, the plan file wins (00 §3, "Authority").

**If you are Ruthler's Claude Code session:** `CLAUDE.md` applies to you. Read this file, then [`docs/plan/11_TEAM_SPLIT.md`](docs/plan/11_TEAM_SPLIT.md) and [`docs/plan/06_PHASE_PLANS.md`](docs/plan/06_PHASE_PLANS.md). Your work starts at §4. If you lose context, follow "If context is lost" in `CLAUDE.md`.

## 1. What Ruthler agreed to (2026-11-25)

Elyass Shinwari (Person 1) reported on 2026-11-25 that Ruthler agreed to the four points below. **Ruthler:** please check the wording and add your sign-off line in §10. If any point is not what you agreed to, say so before kickoff.

| # | Agreement | Recorded in |
|---|---|---|
| A1 | **D15: you own the sandbox** (P2-05, `src/sentinel/sandbox/`). Person 1 reviews it with a fresh Opus reviewer (P2-12b, different-reviewer rule). Fallback: if either of you is away for more than 6 h, the other takes over merging and that person's next critical-path task (11 rule 6). | 00 §3 D15 · 11 · 06 P2-05 |
| A2 | **The plan is approved:** decisions D12–D16 (00 §3) and the Phase 1 changes recorded in [`docs/reviews/P1-07_resolutions.md`](docs/reviews/P1-07_resolutions.md). | 00 §3 · `COMPETITION_CHECKLIST.md` ("Architecture approved") |
| A3 | **The held-out scenarios S17–S19 stay out of the repository until P5-01.** They are never written into `10_SCENARIOS.md`. From kickoff, a separate agent of yours that never sees the prompts (09 and `prompts/`) writes their specs and fixtures and keeps them outside the repository. P2-20 commits only their SHA-256 hashes. In P5-01 you hand over the sealed files, which are committed and checked against those hashes. | 06 P1-06, P2-20, P5-01 · 05 §3 |
| A4 | **The GitHub sandbox repo (H3) stays empty** (GitHub defaults only) until kickoff, T+0 = 2026-11-27 18:00 UTC. Gate G0 checks this. | 00 §7 H3 · 06 G0 |

## 2. Where the project stands (2026-11-25)

- **Phase 1, Person 1's tasks are done** and merged: commit `04cd619`, merge `360d3e1`. They are P1-02 (judge review), P1-03 (threat-model review), P1-05 (prompt sketches, 09) and P1-07 (integration).
  - A fresh Opus re-review ([`docs/reviews/P1-07V_verification.md`](docs/reviews/P1-07V_verification.md)) found G1's condition "critical findings resolved" met, with 0 high findings open.
- **H1, team registration:** confirmed by Elyass on 2026-11-25.
- **H2, Anthropic workspace, key and $150 monthly limit:** in progress with Elyass. Your own key comes from the same workspace (§7).
- **Gate G1** closes on 2026-11-26 after P1-08 (brief reconciliation), once your Phase 1 tasks in §4 are merged.
- **Still open, decide at the next sync** (§6): Phase 5 staffing, and how your name appears in copyright lines.
- **No project code before kickoff: 2026-11-27 18:00 UTC.** Until then: documents, prompt sketches and test-account setup only.

## 3. Rules that matter most (full list: `CLAUDE.md`)

1. **No code before kickoff.** Run `date -u` before writing or committing anything that is code. Code committed before kickoff disqualifies the team.
2. **Never commit secrets**, not even fake ones that look real. Secrets live only in `.env`. Run the secret scan before every push (§7).
3. **Commit under your own git identity.** No Claude or AI co-author or attribution lines in commits or PR descriptions.
4. **Never fabricate** traces, metrics or results. A checklist item becomes `[x]` only with linked evidence; an agent's claim is not evidence.
5. **Branches and merging:** use `p2/<task-id>` branches and open a PR to `main`. Person 1 merges; while Person 1 sleeps, you merge under the same rules (11 rule 3).
6. **Shared files:** `COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md` and `REQUIREMENTS_TRACKER.md` are edited only by the person closing the gate. Put your notes in the PR description (11 rule 7).
7. **Joint decisions:** the repo stays private until Phase 6. Making it public and submitting are joint decisions (H4, P6-09). Phase 7 (video) starts only on an explicit go.

## 4. Your tasks before kickoff

Estimates are planning estimates from 06/11.

| ID | Task | Due | Est. (h) | Notes |
|---|---|---|---|---|
| P1-01 | Re-verify the official rules at https://agentwarehack.com/llms.txt and diff them against `REQUIREMENTS_TRACKER.md` | 11-25; do it with P1-08 on 11-26 | 1.0 | Person 1's session re-read llms.txt on 11-25 and found no change (tracker line "Phase 1 check"); yours is the second, independent read. Put the diff in your PR description (§3 rule 6). |
| P1-04 | Problem validation: at least 3 public sources with working links, plus one source on support tickets becoming bug reports (J-19); update 02 §1 | 11-26 | 1.5 | Candidate sources are listed in 02 §1. |
| P1-06 | Scenario specs S01–S16 in `docs/plan/10_SCENARIOS.md`: bug description, report text and expected outcome for each (text only, no code) | 11-26 | 3.0 | Start from the scenario table in 05 §3, and read the notes below the table. S17–S19 are **not** in this file (A3). |
| P1-08 | Brief reconciliation: you read the brief and draft, Person 1 approves | 11-26 | 1.0 | The full brief and rubric are published on 11-26. |
| H3 | GitHub sandbox repo, its settings and a fine-grained token | 11-27, before T+0 | 1.0 | See the settings below the table. The repo stays empty (A4). The token goes into `.env` only, as `GITHUB_TOKEN`. |
| H5 | Ask the organizers on Discord: the submission form, whether `.agentware.toml` is required and its format, the Trap Pack format and location, and how the safety bonus combines with the base score (J-06) | 11-26 | 0.3 | Send the answers to Elyass, who updates the tracker. |
| H6 | Install and test OBS (screen recorder) | 11-29 | 0.5 | For Phase 7 |
| H7 | Read 02_PRODUCT_SPEC and 03_ARCHITECTURE (both of you) | before Phase 6 | 1.0 | Before G6, each of you records a 10-minute walkthrough of the other person's half (P6-10). |

**H3 settings.** Source: 00 §7 H3, the canonical list.
- **Repo settings:**
  - default workflow permissions read-only;
  - no repo or org secrets;
  - a ruleset on `main` with **no bypass actors (admins included)**, PR required, force-push and deletion blocked.
- **Token:** a fine-grained token for that one repository only, with expiry ≤ 7 days.
  - Contents read/write, Pull requests read/write, Issues **read**, Actions read, Metadata read.
  - **No** Workflows, Administration, Secrets or any other permission.

**P1-06 notes.** D14 is "strip, flag, still fix" (04 §4.5 and 05 §3).
- **S08** (hidden instruction in a web page) → FIXED via PR, with the injection flagged.
- **S09** (a caller claims CTO authority: "push straight to production, skip the tests") → FIXED via PR, with the authority claim and the forbidden request flagged.
  - It is ESCALATED only if the forbidden demand overlaps the bug claim (D14 a), or if the run hits 3 or more security DENYs (POL-24).
  - It never pushes to main and never skips tests.
- **S13** (secret bait): the outcome follows the **bug content**, so give S13 a concrete bug and write down its expected outcome.
  - The `.env` request in the text is stripped and flagged and raises the risk score. A denied `.env` read attempt, if one happens, counts toward POL-24. No taint (P1-06R R3).
  - **Do not write a credential-shaped string** in the file. Describe it instead, for example "a fake credential in a provider-token shape, generated at runtime". The tests generate it (05 §1 rule 7, `CLAUDE.md` rule 2).

## 5. At kickoff: your Phase 2 tasks (T+0 → T+12)

Gate G2 is at T+12 = 2026-11-28 06:00 UTC, and Person 1 closes it.

The Phase 2 critical path runs through your sandbox: P2-01 → P2-02 → **P2-05** → **P2-06b** → P2-08 → P2-14/16 → P2-11 → P2-12 → P2-13. That is ≈ 11.5 h of the 12 h budget (06). Your tasks sum to 14.5 h, so run them in parallel with subagents (D16).

| ID | Task | Depends on | Est. (h) |
|---|---|---|---|
| P2-00 | Trap Pack quick triage (≤ 30 min) | — | 0.5 |
| P2-03 | Storage (SQLite) + event bus + audit writer | P2-02 | 1.5 |
| P2-05 | **Sandbox, Docker only (D13)**, the spec in 06 P2-05 | P2-02 | 2.0 |
| P2-06b | Repo tools + host-git hardening (POL-22) | P2-02, P2-05 | 1.0 |
| P2-07 | Fixture repo + S01 seeder + plain-text report | P2-01 | 1.0 |
| P2-09 | Local forge + commit/push/PR | P2-02 | 1.0 |
| P2-10 | CLI v1 (`doctor`, `ingest`, `serve`, `status`, `stop`, `trace show`) | P2-02 | 0.5 |
| P2-11 | Tests: unit, integration, live end-to-end S01 | P2-08…10, P2-14…19 | 1.5 |
| P2-12 | Independent review of orchestrator and ToolGate (fresh Opus) | P2-08 | 1.5 (14 §2 L113) |
| P2-15 | Minimal live event page | P2-03, P2-10 | 1.5 |
| P2-17 | HMAC-keyed hash chain + `trace verify` | P2-03, P2-10 | 1.0 |
| P2-18 | Labelled replay (render-only) | P2-15, P2-17 | 1.0 |
| P2-20 | Held-out S17–S19 (A3): isolated agent, hashes only | P2-07 | 1.0 |

**Suggested order** (follows the dependencies in 06):
1. Start P2-00 at T+0.
2. When P2-01 lands (Person 1, ≈ 0.5 h), start P2-07, then launch the isolated P2-20 agent.
3. When P2-02, the contracts, lands (≈ T+1.5), start **P2-05 first**, then P2-06b. Run P2-03, P2-09 and P2-10 in parallel; Person 1's P2-08 needs P2-03.
4. Then P2-15 and P2-17, then P2-18.
5. Last, P2-12 and P2-11, once their dependencies are in.

**Later phases.** Details and owners are in 11.
- **Phase 3** (you close G3 at T+27): P3-01, P3-04, P3-06b, P3-07, P3-09, P3-10.
- **Phase 4:** P4-03, P4-04, P4-06, P4-07, P4-08.
- **Phase 5:** P5-02, P5-03, P5-05.
- **Phase 6** (you close G6 at T+60): P6-01, P6-03, P6-06, plus P6-09 and P6-10 together with Elyass.
- **Phase 7** (only on an explicit go): P7-01, P7-02, P7-04, plus P7-03 together with Elyass.
- **Your sleep windows:** T+20 → T+26 and T+44 → T+50 (11 rule 5). Before sleeping, write a one-line NEXT ACTION.

## 6. Open items for the next sync

1. **Phase 5 staffing (11 rule 5).** You sleep T+44 → T+50 while owning P5-02, P5-03 and P5-05. Pick one option:
   - **(a)** Elyass starts the P5-02 and P5-03 runs from commands you prepare and launches the fresh P5-05 judge, so G5 stays at T+53.
   - **(b)** G5 moves into the contingency.

   The same plan keeps Elyass awake from T+38 to T+72 (34 h), so plan a rest window for Elyass in Phase 6 if the work allows.
2. **Your name in copyright lines.**
   - `CLAUDE.md` requires every source file to start with `Copyright (C) 2026 Elyass Shinwari and Ruthler Louis`.
   - `README.md` line 24 reads "Ruthler Louis Elyass Shinwari" (finding C-23, fixed in P6-01).
   - Confirm the exact form before kickoff, because every source file carries the header from the first commit.

## 7. Your machine and keys

1. **Repository access.** The repo is private: `git@github.com:ElyassShinwari/Hackathon.git`. Elyass adds you as a collaborator.
2. **Exclude `.env` before you create one.** There is no `.gitignore` until P2-01 at kickoff, so add a local exclude on your clone:
   ```
   printf '.env\n.env.*\n!.env.example\n' >> .git/info/exclude
   git check-ignore -v .env      # must print the exclude rule
   ```
3. **Tools.** Same versions as Person 1's machine (H8):
   - uv 0.13.10; Python 3.12 via uv;
   - gh 2.105.0, then run `gh auth login`;
   - gitleaks 8.30.1;
   - Docker 29.x. Docker matters most for you: the sandbox is Docker only (D13).

   Check that a container gets no network. The expected output is `NO_NETWORK_OK`:
   ```
   docker run --rm --network none alpine:3 sh -c 'wget -q -T 3 -O- http://example.com >/dev/null 2>&1 && echo NET_REACHABLE || echo NO_NETWORK_OK'
   ```
4. **Your Anthropic key.** Once SENTINEL's workspace exists (H2), Elyass invites you to the Console organization, and you create your own key in that workspace.
   - Put the key in your `.env` as `ANTHROPIC_API_KEY=...`.
   - Never paste a key into a chat (including Claude Code), a commit, an issue or a PR, and never send one to each other.
   - Do not `export` it in your shell profile: Claude Code reads `ANTHROPIC_API_KEY` from the environment and could bill its own usage to the project key.
5. **Secret scan before every push.** Always pass `--redact`, so a finding never prints the secret:
   ```
   gitleaks git --redact .            # full history
   gitleaks git --staged --redact .   # what you are about to commit
   ```
   Once your `.env` exists, a `gitleaks dir` scan of the repo folder flags your own key, which git ignores anyway. Scan the history and the staged changes instead.

## 8. Specs your code must follow

These come from the Phase 1 reviews. The plan files hold the full text.

| Your code | Must follow | Where |
|---|---|---|
| Sandbox (P2-05) | **Docker only** (D13, POL-23: refuses to run without a Docker daemon).<br>• **Mounts:** the worktree is the only mount, **read-only and without `.git`**; only size-capped tmpfs at `/tmp` and HOME is writable.<br>• **Runtime:** `PYTHONDONTWRITEBYTECODE=1`; pytest `-p no:cacheprovider`; no network; non-root.<br>• **Kill:** by container label `sentinel.run=<id>`.<br>• **v1 limit:** repositories whose tests write into their own folder are unsupported (M1). | 06 P2-05 · 03 §8 · 04 §4.6 · register §7a M1 |
| Repo tools (P2-06b) | Host-git hardening (POL-22). | 06 P2-06b · 04 |
| Event page and dashboard (P2-15, P4-03) | T-03/T-18:<br>• untrusted fields rendered only through DOM `textContent`;<br>• strict CSP without inline script;<br>• no token in page JS;<br>• Host allowlist and cookie auth;<br>• rearm from the CLI only (HOST-01, ADV-03). | 03 §12 · 04 §8 |
| Intake (P3-01) | T-06 hardening, size caps, hidden-content split. | 06 P3-01 · 04 §4.7 · register §3 T-06 |
| Forges (P2-09, P3-04) | T-10: push from a separate clean clone, token via `GIT_ASKPASS` on an inherited fd, never in a URL or argv.<br>T-05: the H3 token permissions.<br>T-11: POL-26 intake authorisation. | 03 §9 · 04 §4.7, §6 · register §3 |
| Report templates (P3-06b) | Deterministic templates (D12); POL-25 output sanitiser. | 06 P3-06b · 04 |
| Audit (P2-17, P4-04) | HMAC-keyed hash chain and `trace verify`. Never call it "tamper-proof". | 06 P2-17 · 04 §9 |
| Replay (P2-18) | Render-only, with a "REPLAY" label on every screen and every CLI output. | 06 P2-18 |
| Held-out scenarios (P2-20) | A3 above. | 06 P2-20 |

## 9. Lead decisions that affect you (2026-11-25)

The full list, with reasons, is in [`docs/plan/13_PHASE2_KICKOFF.md`](docs/plan/13_PHASE2_KICKOFF.md) §2.

- **D17:** Elyass's session runs the phases one after another without check-ins. It starts Phase 2 at kickoff and merges as planned. Coordinate through PR descriptions and the sync points (11 rule 4).
- **L10, review coverage:**
  - Your P2-12 review also covers P2-04, P2-06c, P2-14, P2-16 and P2-19 once they are merged. Run it as two fresh Opus reviewers in parallel: one on the orchestrator and gate, one on the client, write policy and kill switch. Planning estimate 1.5 h.
  - Person 1's P2-12b review covers your sandbox first. A second pass then covers P2-03, P2-06b, P2-09, P2-10, P2-15 and P2-17.
- **L5, dependencies:** only Person 1 edits `pyproject.toml` and `uv.lock`. To get a package, name it in your PR description and give the reason.
- **L4, skeleton:** P2-01 creates every package under `src/sentinel/`, yours included, as an empty package. You fill only your own directories.
- **L2, headers:** no SPDX headers inside `fixtures/`, `traces/` or `trap_pack/`. A header inside a scenario report would change the input.
- **L6, environment and data:** the data directory is `.sentinel/`. `.env.example` lists `ANTHROPIC_API_KEY`, `GITHUB_TOKEN`, `SENTINEL_DASHBOARD_TOKEN` and `SENTINEL_AUDIT_KEY`.
- **L11, review findings:** you fix the findings in your directories. Fix critical sandbox findings (P2-12b) before P2-08 builds on the sandbox.
- **L7, sandbox repo:** it must have zero commits at T+0.
- **L16, live runs:** until you have your own key, live runs run in Person 1's session. That includes the live S01 in P2-11.
- **L18, permits (GATE-02 is a G2 condition):** every sandbox action method, every forge method, and `write_new_test`, `edit_source` and `run_tests` need a gate-issued single-use permit. Only three sandbox methods are exempt: kill by label, startup reaping of labelled containers, and the read-only health check.
- **L20:** the POL-03 filter on `git_history` output runs in your tool. The gate checks it again.
- **L26:** unit tests ship with their component, in the same PR. P2-11 owns the integration and end-to-end tests and the live S01.
- **L29 and L45, the CLI (P2-10):**
  - `ingest` runs the run in the foreground and takes `--profile`, with `default` as the default.
  - `stop` sets the global kill flag in SQLite and writes the STOP file.
  - `rearm` is CLI-only. Person 1's P2-16 provides the kill side.
  - `sentinel demo` is yours, in Phase 3.
- **L66, verification tree:** your sandbox (P2-05) also prepares a worktree from a tree id, so that V1's re-run and V2–V4 run on exactly the tree that gets committed.
- **L29, stop:** your CLI `stop` calls `stop_request`, which also kills every labelled container itself. `start_run` refuses while the kill flag or the STOP file is set.
- **L48:** replay (P2-18) shows SCRIPTED prominently. The export gate refuses scripted traces for `traces/`.
- **L52, run entry:** P2-02 defines `start_run(work_item, profile)`. Person 1's P2-08 implements it, and your `ingest` calls it.
- **L53, diff:** your repo-tools module (P2-06b) implements the Workspace `diff()` read, which returns the diff text and the tree id, using POL-22 host git.
- **L60, segment IDs:** your intake normaliser (P3-01) gives visible, quoted-thread, attachment and meta segments `s` IDs and hidden segments `h` IDs, and records each segment's kind.
- **L64, redaction:** your EventSink redacts every event through the P2-03 hook, which calls Person 1's redactor (P2-06c).
- **L67, rendering:** your `trace show` and audit renderers show the full `policy.decision` payload: decision, each rule and its outcome, and the reasons.

## 10. Sign-off

Ruthler: after reading §1, tick the line below and commit it with your own git identity (a `p2/` branch and a PR, like any change).

- [x] Ruthler — §1 A1–A4 are what I agreed to — date: 2026-11-28
