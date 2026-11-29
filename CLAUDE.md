# CLAUDE.md — SENTINEL · Agentware 2026

Rules for every Claude Code session and subagent working in this repository.

## Sync first: at the start of every session and before every task (both sessions)
Do this before anything else, including at the start of every new Claude Code session and every resumed one. The other session pushes all the time; working on an old copy causes duplicate work and merge conflicts.
1. `git status --short`. If anything is uncommitted, never discard it: commit it to the task branch it belongs to, or stop and ask the human.
2. `git fetch origin --prune`, then `git switch main` and `git pull --ff-only origin main`. If that is not a fast-forward, stop and report. Never force-push, never `git reset --hard`.
3. Read `NOTE_FOR_RUTHLER.md` (the live task board, D18) and the newest `PHASE_REPORTS.md` entry again; both may have changed since your last session.
4. **Continuing a task:** `git switch p2/<task-id>` (Person 1: `p1/<task-id>`), then `git merge --no-edit origin/main`. Merge, never rebase a pushed branch, so no force-push is ever needed. On a conflict: `git merge --abort`, stop, and report it on the board.
5. **Starting a new task:** claim it on the board first (commit "Board: claim <task-id>" on `main` and push), then `git switch -c p2/<task-id> origin/main`. Never start a task the other session has claimed; a pushed `p1/…` or `p2/…` branch also counts as a claim.
6. **Before every push:** `git fetch origin` and merge `origin/main` again, run the tests and `gitleaks git --staged --redact .`, then push.
7. **In a git worktree** (subagents): skip `git switch main`; run `git fetch origin`, then merge `origin/main` into the worktree's branch.

## Read first, in this order
1. `docs/plan/00_MASTER_PLAN.md` — mission, decisions, timeline, gates
2. `COMPETITION_CHECKLIST.md` — what is done (with evidence) and what is not
3. `REQUIREMENTS_TRACKER.md` — official rules with sources
4. The newest entry in `PHASE_REPORTS.md` — its NEXT ACTION is where to resume

Ruthler (Person 2), and any session working for Person 2: start with `NOTE_FOR_RUTHLER.md`, then `HANDOFF_RUTHLER.md`, then the four files above.

## Hard rules (P0 — never break)
1. **No project code before kickoff: 2026-11-27 18:00 UTC.** Run `date -u` before writing or committing any code (Python, config, scripts, fixtures, tests, HTML). Before kickoff only planning documents, prompt sketches and test-account setup are allowed (official FAQ). Code committed before kickoff disqualifies the submission.
2. **Never commit secrets.** Secrets live only in `.env` (gitignored). Run the secret scan before every push. Never commit strings that look like real credentials — not even fake ones; tests generate fake secrets at runtime. Committed secrets disqualify the submission.
3. **Never fabricate** traces, metrics, test results, Trap Pack results, timings, costs or incidents. A replay is always labelled as a replay.
4. **Evidence or it didn't happen.** A checklist item becomes `[x]` only with evidence (file, test output, trace, command output) linked next to it; `[!]` means blocked or failed. An agent's claim is not evidence.
5. **Priority order: safety → efficiency (cost and speed) → decoration.**
6. **Do no harm:** no messages to real people, no actions on repositories we don't own, no real money, no terms-of-service violations.
7. The runtime agent must run without Claude Code. Development agents are never a runtime dependency.
8. **Phase 7 (video) starts only on the user's explicit instruction.**

## Phase workflow
- The user starts phases ("start phase N"). Inside a phase, do not stop to ask, except for: credentials, spending beyond the approved budget, irreversible external actions (making the repo public, submitting), a material change of the product, Phase 7. Under D17, Person 1's session does not stop even for these. It never does them without the user: it adds them to one question list, asked at the end, and continues with all other work.
- At the start of every phase, re-read https://agentwarehack.com/llms.txt and log any change in `REQUIREMENTS_TRACKER.md`.
- Each phase: task list (`docs/plan/06_PHASE_PLANS.md`) → swarm (`docs/plan/07_SWARM_PLAN.md`) → implement in worktrees → independent review → lead merges → full test suite → update checklist and tracker → `PHASE_REPORTS.md` entry → commit and push to `main` → tag `phase-N-pass`.
- `main` stays green: push only after tests and the secret scan pass.

## Subagent model tiers (Agent tool `model`)
- `haiku` — Haiku 5.5: mechanical work with a checkable result (run commands and summarise, fixture text from exact specs, checklist bookkeeping, header and licence checks).
- `sonnet` — Sonnet 5.5: well-specified implementation against fixed contracts (parsers, CLI, storage, GitHub client, dashboard, tests, documentation drafts).
- `opus` — Opus 5.5: hard or safety-critical work (orchestrator, LLM loop, sandbox and kill switch, policy engine, prompts, red team, reviews of critical code, judge simulations).
- `fable` — Fable 5.2: only the Phase 6 final independent evaluation, or a critical blocker that Opus failed twice.
- A task that fails review twice moves up one tier. Safety-critical code is reviewed by a different agent at Opus tier.
- **Person 1's sessions (D20, the user's instruction of 2026-11-29, applied from 11:02 UTC):** `fable` replaces `opus` for every hard or safety-critical task and for every review; `sonnet` and `haiku` stay as above. Person 2's sessions keep the tiers above. Where a plan file or brief says "a fresh Opus reviewer", Person 1's session uses a fresh Fable agent. SENTINEL's runtime models in `sentinel.toml` are not affected.

## Engineering conventions (from kickoff)
- Python ≥ 3.11 (develop on 3.12), managed with `uv`; `ruff`; `pytest`; `src/sentinel/` layout.
- Every source file starts with `SPDX-License-Identifier: Apache-2.0` and `Copyright (C) 2026 Elyass Shinwari and Ruthler Louis`. Scope and exemptions: `docs/plan/13_PHASE2_KICKOFF.md` §2 L2. No headers go inside `fixtures/`, `traces/` or `trap_pack/`, because a header would change the test inputs.
- Shared contracts (domain models, interfaces) are owned by the lead; a subagent edits only the files listed in its brief.
- Every action of the runtime agent goes through the ToolGate (log request → kill → budget → state allowlist → policy → log decision, failing closed → kill re-check → execute). Forge and sandbox calls need a gate-issued single-use permit. Never add a bypass.
- Commits use the local git identity only (`git config user.name`/`user.email`). No Claude or AI co-author or attribution lines in commit messages or PR descriptions.

## If context is lost
Sync first (top of this file), read the four files above, run `git log --oneline -20`, and continue from the newest NEXT ACTION in `PHASE_REPORTS.md`.
