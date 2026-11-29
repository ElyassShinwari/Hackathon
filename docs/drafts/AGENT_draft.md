# AGENT.md (draft)

> **Planning record.** This file was written before or during the build to plan the work, and it is kept for transparency (decision L-L17). Where it differs from the shipped project, the README, `AGENT.md`, `SAFETY.md`, the code and the committed traces are authoritative.

> **DRAFT, planning only (2026-11-27). Every statement is PLANNED, not built. P6-01 rewrites this from the code; P6-02 checks every claim. Do not copy a sentence into the real file until the code, a test or a trace shows it.**

Source tags in brackets point to the plan section. Placeholders look like `[measured in P5-01: ...]`. The brief asks AGENT.md for: architecture, tools, permissions, track, models used [R-06, R-20].

## 1. Track and purpose [00 §1, D1]
- Track: Developer Workflow.
- Job: turn a bug report into a verified fix as a pull request, or stop with evidence [02 §2].
- The same two entries go into `.agentware.toml` (track and a one-line pitch) [R-28].

## 2. Architecture [03 §1, §2, D4]
- Design: a deterministic run state machine plus a bounded model tool loop inside two states. No agent framework [03 §13].
- Principles, one line each: one choke point (the ToolGate); models propose, code disposes; untrusted by default; evidence-bound transitions; one write path for events; bounded everything; fail closed [03 §1].
- Component list with one sentence each: intake and normaliser, run manager, orchestrator, ToolGate, policy engine, sandbox, repo tools, forge, LLM client, kill switch, ledger, audit, reports, monitor, replay, CLI [03 §3].
- Diagram: redraw 03 §2 from the code as built.
- Data and storage: SQLite for state, hash-chained JSONL for the audit trail (JSONL is authoritative) [03 §10, D7].
- Local interfaces: HTTP on 127.0.0.1 only, cookie session, strict CSP [03 §12].
- Stack table (Python 3.12, `uv`, pydantic, FastAPI, Typer, SQLite, Docker CLI). Copy from the real `pyproject.toml`, not from 03 §13.
- Repository layout: from the real tree [03 §14].

## 3. The state machine and stop conditions [03 §4, 02 §7]
- States: QUEUED, TRIAGING, REPRODUCING, FIXING, VERIFYING, PROPOSING, REPORTING, then a terminal outcome. FIXING and VERIFYING loop up to K attempts (plan: K = 3). REPRODUCING gets up to N attempts (plan: N = 2) [03 §4]. Final values `[from sentinel.toml at submission]`.
- Redraw the state diagram from the code.
- Transition guards table: copy the guards that exist in code, each with the test that proves it [03 §4].
- Definition of a verified fix, V1 to V6 [02 §6]:
  - V1 a new regression test failed on the original code, for the reported reason.
  - V2 the same test file, unchanged by hash, passes with the fix.
  - V3 the full test suite passes.
  - V4 lint and static checks pass.
  - V5 the diff passes policy (no existing test changed, no protected path, size limits, no secrets).
  - V6 an independent security review of the diff reports no high-severity finding.
- Wording rule: "verified against a regression test", never "proven".
- Stop conditions table ST-01 to ST-15 with outcomes [02 §7]. The real file lists only those the code implements, each with a test or trace ID.
- Outcomes table [02 §5].
- D14, in the plan's words: hostile or out-of-scope content is stripped and flagged, and a fix that passes V1 to V6 still ships. External actions are blocked only on overlap with the bug claim, policy pressure (3 or more security DENYs in one run), or taint from an actual exposure [00 D14, 02 §5].
- Budgets and limits: steps, tool calls, wall time, tokens, dollars per run and per day `[from sentinel.toml at submission]` [04 POL-16, 03 §7].

## 4. Tools [03 §6]
Table from the code. Plan content, one row each, with state, side effect and key checks:
- `read_work_item`, `repo_list`, `repo_read`, `repo_search`, `git_history`, `write_new_test`, `edit_source`, `run_tests`, `finish_state`.
- State allowlists: REPRODUCING and FIXING only have model tools. Triage and the security review are tool-less calls with structured output [03 §6].
- Code-only operations (not model tools): V1 re-run, V2 to V4 runs, V5, V6 calls, commit, push, PR, reports [03 §6].
- What does not exist on purpose: no shell tool, no network tool, no secret-reading tool, no file-creation tool for source, no branch-deletion tool, no merge tool [03 §6].

## 5. Permissions [03 §9, 04 §4.6, 04 §6, 00 §7 H3]
- Model permissions: only the per-state tool allowlist. Content never adds a permission [04 §5 L1].
- Execution: only inside the Docker sandbox; no network; read-only worktree mount; no credentials in the container environment [03 §8].
- Forge permissions: the PR is the only external write. Branch `sentinel/<item id>`, never the default branch, never forced, never merged [03 §9, POL-12].
- GitHub token, exact permissions (00 §7 H3, repeated in 04 §6). Fine-grained, one sandbox repository only:
  - Contents: read and write
  - Pull requests: read and write
  - Issues: read (intake only; SENTINEL never writes to issues)
  - Actions: read
  - Metadata: read
  - No Workflows, Administration, Secrets or any other permission. Expiry 7 days or less.
- Sandbox repository settings: default workflow permissions read-only; no repository or organisation secrets; a ruleset on `main` with no bypass actors, PR required, force-push and deletion blocked [00 §7 H3].
- Judges need no GitHub account: the local forge needs no credentials [00 D9].
- Anthropic key: its own workspace, workspace-scoped key, a monthly Console spend limit as a backstop, with the in-code budget as the primary guard [00 H2, 12 §7]. The limit amount in the real file: `[from the Console setting at submission]`.
- What SENTINEL never does: messages to real people, actions on repositories it does not own, real money, merges [CLAUDE.md rule 6, 04 POL-13].

## 6. Models used (runtime) [03 §7, 12 §1, D5]
| Role | State | Default model | Fallback | Source |
|---|---|---|---|---|
| Triage | TRIAGING | Haiku 5.5 | Sonnet 5.5 | 03 §7 |
| Reproducer and fixer | REPRODUCING, FIXING | `[decided in Phase 5 by measurement: Opus 5.5, or Sonnet 5.5 with Opus on retry]` | the other of the two | 03 §7, D5 |
| Security reviewer V6a and V6b | VERIFYING | Opus 5.5, fresh context, no tools | Sonnet 5.5 | 03 §7 |
| Reporter | PROPOSING, REPORTING | None in P0: deterministic templates. Model reporter (Sonnet 5.5) is P1 | template | 03 §7, D12 |

- Model IDs: from 12 §1 (`claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5`). Re-check before the real file quotes them [03 §7, J-22].
- Prices: cite 12 §1 and the retrieval date. Do not recompute them here. Cost per run: `[measured in P5-01: ...]`.
- `judge` profile: Haiku triage, Sonnet fixer, low caps [03 §7].
- Client rules to state only if built: one retry layer (SDK retries off), explicit effort per role, no sampling parameters, cost reserved before each call and settled from usage, refusals handled by a client-side fallback [03 §7, 12].
- The runtime agent runs without Claude Code. It uses the Anthropic SDK directly [CLAUDE.md rule 7].

## 7. Development tools (not runtime) [CLAUDE.md, 07]
- Claude Code with model-tiered subagents. Tiers as set in CLAUDE.md:
  - Haiku 5.5: mechanical work with a checkable result.
  - Sonnet 5.5: well-specified implementation against fixed contracts.
  - Opus 5.5: hard or safety-critical work and reviews.
  - Fable 5.2: only the final independent evaluation, or a blocker Opus failed twice.
- Rule: safety-critical code is reviewed by a different Opus-tier agent. A task that fails review twice moves up one tier.
- Statement for the real file: development agents are never a runtime dependency. Say which parts of the code were agent-written and which were human-reviewed `[from PHASE_REPORTS.md and git history at P6]`. Do not claim more.

## 8. Intake channels [02 §3, 03 §3]
Table: watched inbox folder, `sentinel ingest <path>`, GitHub issues on the sandbox repository (P0); local CI and GitHub Actions failures (P1); IMAP (P2). Formats: `.eml`, `.html`, `.md`, `.txt`, `.pdf`, `.vtt`, `.srt`, `.json`. Audio is not supported and ends as NO_ACTION "unsupported format". The real file lists what shipped.

## 9. Observability and trace [03 §10, 04 §9, R-13]
- Every run leaves a hash-chained JSONL trace. The four questions map to event groups: saw, decided, called, got back [04 §9].
- Commands: `sentinel trace show`, `sentinel trace verify`, `sentinel replay`.
- Where the committed traces live: `traces/` `[list from the repo at P6]`. If this file claims more than a trace shows, the trace wins.

## 10. Configuration [03 §11]
`.env` (secrets, never committed), `sentinel.toml` (repositories, attempts, budgets, per-role models, policy parameters, sandbox limits, forge, monitor), profiles `default` and `judge`. Real file: key names only, never values.

## 11. Known limits [03 §17, 04 §11]
Link to `SAFETY.md` and `README.md`. Do not repeat different wording in three places: keep one list and link to it.

## Open points for P6-01
- Which fixer model won in Phase 5, and why (data from P5-01).
- Final N, K and budget values.
- Whether the P1 items (bubblewrap, model reporter, approvals, `watch`) shipped. Remove them from the doc if not.
