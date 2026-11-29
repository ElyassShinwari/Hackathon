# 07 — Development Swarm Plan

> **Planning record.** This file was written before or during the build to plan the work, and it is kept for transparency (decision L-L17). Where it differs from the shipped project, the README, `AGENT.md`, `SAFETY.md`, the code and the committed traces are authoritative.

## 1. Two different kinds of agent
| | Development swarm | Runtime agent (the product) |
|---|---|---|
| What | Claude Code subagents that build SENTINEL | SENTINEL itself |
| Models | Haiku 5.5 · Sonnet 5.5 · Opus 5.5 · Fable 5.2 (Agent tool) | Anthropic API: Haiku 5.5, Sonnet 5.5, Opus 5.5 (03 §7) |
| When | Phases 1–7 | Whenever a judge or user runs it |
| Dependency | Never a runtime dependency | Runs without Claude Code |

Both are disclosed separately in AGENT.md.

## 2. Model tiers
| Tier | Agent `model` | Use for | Never use for |
|---|---|---|---|
| Very simple | `haiku` → Haiku 5.5 | Mechanical work with a checkable result: run commands and summarise output, fixture text from exact specs, checklist bookkeeping, licence and header checks, cold-start step execution | Security-critical code, design decisions |
| Simple | `sonnet` → Sonnet 5.5 | Well-specified implementation against fixed contracts (≤ ~5 files): parsers, CLI, storage, GitHub client, dashboard, tests, fixture code, documentation drafts | Kill-switch and concurrency internals, policy engine, final reviews |
| Hard | `opus` → Opus 5.5 | Orchestrator and model loop, LLM client, sandbox and process supervision, kill switch, policy engine, prompts, red team, reviews of critical code, integration debugging, judge simulations in Phases 1–5 | Routine mechanical tasks |
| Very hard / final | `fable` → Fable 5.2 | The Phase 6 final independent evaluation; a critical blocker that Opus failed twice | Anything routine (twice the Opus price) |

- **Escalation:** a task that fails review twice moves up one tier.
- **De-escalation:** when a tier proves more than enough for a task type, similar tasks go one tier lower.
- **Lead:** the main session (Opus 5.5) — contracts, orchestration, integration, merges, gate verification.

## 3. Roster
| Role | Default model | Phases |
|---|---|---|
| Requirements analyst | sonnet | 1 and every phase start |
| Judge simulator | opus (fable for the Phase 6 final evaluation) | 1, 5, 6 |
| Security architect / engineer | opus | 1, 2, 3, 4 |
| AI reasoning architect / engineer | opus | 1, 3 |
| AI runtime engineer | opus | 2 |
| Systems engineer (sandbox, processes) | opus | 2 |
| Reliability engineer | opus (kill switch) · sonnet (retries, recovery) | 4 |
| Backend, tools, CLI and integration engineers | sonnet | 2, 3 |
| Intake engineer | sonnet | 3 |
| Fixture engineer / test designer | sonnet | 1, 2, 3 |
| Report writer, cataloguer, runner | haiku | 1, 2, 3, 5, 6 |
| Observability and audit engineers | sonnet | 4 |
| Test automation engineer | sonnet | 2, 4 |
| Red team, safety auditor, code reviewer | opus (fresh context) | 2, 4 |
| Docs engineer | sonnet | 6 |
| Claims verifier | opus | 6 |

## 4. Orchestration protocol
1. **Plan** — the lead turns the phase table (06) into briefs, grouped in dependency waves.
2. **Contracts first** — shared models and interfaces are written by the lead before any parallel work starts.
3. **Brief** — each agent receives: the goal and why it matters · files to read · the exact files it owns (everything else read-only) · interfaces and acceptance tests · commands to run · constraints (P0 rules; no new dependency without justification) · the required output (summary + real command output; no claim without output).
4. **Isolate** — implementers run with `isolation: "worktree"`; read-only reviewers don't need one.
5. **Review** — a different agent reviews. Safety-critical code is reviewed at Opus tier by a fresh agent that receives the code, not the author's conclusions.
6. **Integrate** — the lead merges one branch at a time into `main` and runs the full suite after each merge.
7. **Verify** — the lead re-runs the acceptance commands; checklist items flip to `[x]` only with evidence.
8. **Report** — `PHASE_REPORTS.md` entry, commit, push, tag.

Tools: the Agent tool (`model`, `isolation: "worktree"`); SendMessage to continue an existing agent rather than starting a new one; the Workflow tool for deterministic fan-outs (e.g. Phase 5 measurement runs with per-result verification); Bash for tests and git.

## 5. Concurrency and budget
- ~~At most 4 implementers in parallel plus 2 reviewers; at most 10 agent instances per phase.~~ **Superseded by D16 (2026-11-25):** as many parallel agents as each phase needs, as long as each agent owns distinct files and the model tiers in §2 are kept. Actual counts still go into every phase report.
- Follow-ups go to the existing agent (SendMessage) instead of a new one.
- Opus reviews only safety-critical code; other reviews run at Sonnet.
- Fable: at most 2 uses in the whole event.
- Token use per task is taken from the Agent tool results and recorded in each phase report.
- Runtime API spend (the product's own model calls) needs the team's approval: a $150 monthly Console spend limit as the backstop, with the in-code POL-16 budget as the primary guard (03 §7, 12 §7, C1).

## 6. Planned agent instances per phase
| Phase | Haiku 5.5 | Sonnet 5.5 | Opus 5.5 | Fable 5.2 | Notes |
|---|---|---|---|---|---|
| 1 | 1 | 3 | 3 | 0 | Reviews run with fresh context |
| 2 | 1 | 5 | 4 | 0 | The lead writes the contracts; the AI runtime engineer continues into the orchestrator |
| 3 | 1 | 6 | 3 | 0 | The AI reasoning engineer handles triage, review step and prompt tuning |
| 4 | 0 | 5 | 5 | 0 | Red team and audit with fresh context |
| 5 | 1 | 4 | 2 | 0 | Judge simulation at Opus |
| 6 | 3 | 3 | 2 | 1 | Final evaluation at Fable |
| 7 | 1 | 1 | 1 | 0 | The team records the video |

Planned counts, not limits; actual counts go into the phase reports.

## 7. When an agent's work fails
1. The same agent gets one fix brief containing the failing output.
2. Still failing → reassigned one tier up with the full failure history.
3. Still failing → the lead takes it over or rescopes (P2 items are cut first).

An agent's claim is never accepted as completion — only passing commands and evidence are.

## Changes in P1-07 (2026-11-25)
P1-07W consistency fixes: C-25 (§4: the superseded "≤ 10-agent guideline" phrase removed; D16 applies, §5).
