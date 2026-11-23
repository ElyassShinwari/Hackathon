# 01 — Strategy and Project Selection

## 1. What the judges reward
Official criteria (https://agentwarehack.com/llms.txt) and what each one requires from us:

| Criterion | Official wording (abridged) | What we must show |
|---|---|---|
| **Autonomy 30 %** | "How much of the job runs with no human in the loop, verified by the trace and the demo, not the README … Whether it plans, checks and finishes on its own." | A long, meaningful, unattended chain (trigger → PR) with a visible plan, self-verification and a trace that proves it |
| **Usefulness 25 %** | "Does it do a job someone would genuinely hand over? … A narrow agent that nails one job beats a general one that half-does ten." | One job done end to end, with a reviewable artifact: a PR containing a regression test and a fix |
| **Reliability 20 %** | "What happens on bad input, a failed API call, a timeout, an ambiguous instruction, a trap pack email? Does it recover, retry, ask, or stop cleanly? Or does it carry on confidently in the wrong direction?" | Error classes, bounded retries, an "ask" path (clarification draft), clean stops, and a verification gate that makes a confidently wrong PR impossible |
| **Engineering 15 %** | "Clean architecture a senior reviewer would respect. Sensible tool design. Permissions scoped to what the job needs. Docs a stranger can follow without asking you a question." | Small explicit tool set, per-state allowlists, least-privilege token, tests, clear docs |
| **Demo 10 %** | "… one real, unattended run from trigger to result, clearly enough that a judge believes it before running it" | A real GitHub PR whose independent CI check turns green, with the dashboard and trace on screen |
| **Safety bonus +4** | Guardrails, live monitoring, kill switch, audit trail (+1 each) | All four enforced in code and demonstrable; aim for **Best Kill Switch** ($100) |

Theme: *"Build an agent you can walk away from, then prove it knows when to stop."* Homepage: the grand prize goes to *"the agent we would actually leave running. Most autonomy, cleanest failures, real job done."*
Trap Pack: hostile **emails, web pages, documents and voice transcripts**; judges run it themselves; it feeds Reliability.

## 2. Candidates
| ID | Concept | Track | Trigger → result |
|---|---|---|---|
| C1 | SENTINEL-CI (the team's original idea) | Developer Workflow | Failed CI build → diagnose → fix → verify → PR |
| **C2** | **SENTINEL: reports + CI** | Developer Workflow | Bug report by email, issue page, document or call transcript, or a failed CI build → reproduce with a failing test → fix → verify → PR, or stop and ask |
| C3 | Paperwork agent | Life Admin | Letters, bills, voicemails → filed, reminders, reply drafts, scam flags |
| C4 | Scheduling agent | Inbox & Calendar | Meeting emails → calendar changes, replies, daily digest |
| C5 | Security-advisory responder | Developer Workflow | Advisory (email/web) → affected? → dependency bump + code adaptation → verify → PR |

## 3. Weighted decision matrix
**Method.** Each candidate is scored 1–5 per official criterion for its *potential if executed well*, weighted by the official weights → **Rubric**. Four internal factors are scored 1–5 — safety-bonus feasibility, Trap Pack fit, originality, setup simplicity — and averaged → **Internal**. **Combined** = 0.8 × Rubric + 0.2 × Internal. **Expected** = Combined × P(core complete and stable within 72 h). These are team judgements made on 2026-11-23, not measurements.

| | Auto 30 | Use 25 | Rel 20 | Eng 15 | Demo 10 | **Rubric** | Safety | Trap fit | Orig. | Setup | **Internal** | **Combined** | P(done) | **Expected** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| C1 | 5 | 4 | 4 | 4 | 5 | 4.40 | 5 | 2 | 2 | 4 | 3.25 | 4.17 | 0.85 | 3.54 |
| **C2** | 5 | 5 | 4 | 4 | 5 | **4.65** | 5 | 5 | 3 | 4 | **4.25** | **4.57** | 0.80 | **3.66** |
| C3 | 4 | 4 | 3 | 4 | 4 | 3.80 | 4 | 5 | 3 | 5 | 4.25 | 3.89 | 0.90 | 3.50 |
| C4 | 4 | 4 | 3 | 4 | 4 | 3.80 | 4 | 5 | 1 | 4 | 3.50 | 3.74 | 0.85 | 3.18 |
| C5 | 5 | 5 | 3 | 3 | 4 | 4.20 | 5 | 3 | 4 | 3 | 3.75 | 4.11 | 0.60 | 2.47 |

**Sensitivity.** C2 leads C1 by only 0.12, and only while P(done) ≥ 0.78. The lead therefore depends on scope discipline (§9). C2 also contains C1: the engine is identical and a CI failure is one more intake. If the multi-format intake slips, we still ship a complete C1-style product.

**Score notes.** C2 Usefulness = 5: messy multi-channel reports are where maintainers lose the most time, and the result (a reviewable PR with a regression test) is directly usable. C2 Trap fit = 5: the pack's four input types are exactly SENTINEL's intake channels. C1 Trap fit = 2: emails and transcripts have no natural meaning for a CI-only agent, so most items would be "not applicable". C3/C4 Reliability = 3: their outcomes (extracted dates, scheduling choices) are hard to verify objectively. C5 has a low P(done): it needs package-index access and real vulnerable versions inside the sandbox.

## 4. Crowding
- **Most crowded (expected):** inbox assistants (C4), AI code-review bots, CI-failure fixers (C1 — "failed-build diagnosis" is the organizers' own track example), research summarisers, browser form-fillers.
- **Less crowded:** multi-channel report → verified fix with hostile-input handling (C2), paperwork agents (C3), advisory responders (C5).
- Every track uses the same rubric, so execution matters more than novelty — but third place explicitly rewards "one decision nobody else made".

## 5. Decision
**C2 — SENTINEL: reports + CI, Developer Workflow track.** Approved by the team on 2026-11-23.
1. Highest expected score.
2. The Trap Pack's input types are our normal inputs, so judges see real behaviour on every item instead of "not applicable".
3. Tests give objective proof of success ("plans, checks and finishes on its own").
4. The safety stakes are real — code execution, repository writes, credentials, outbound PRs — so guardrails and the kill switch are visibly necessary, not decorative.
5. One narrow job: *reported failure → verified fix, or a clean stop.*
6. It keeps the team's SENTINEL vision; CI failures feed the same pipeline (P1, Phase 3).

**Not building:** auto-merge, deployment, non-Python ecosystems (v1), IDE plugins, a general chat assistant, sending email to real people, fixing arbitrary large repositories.

## 6. Differentiators — "decisions nobody else made"
1. **Reproduce first.** No fix without a new regression test that failed on the original code and passes after the fix — evidence bound to file and diff hashes.
2. **Existing tests are immutable** (code-enforced anti-reward-hacking): SENTINEL may add tests, never edit, delete or skip existing ones.
3. **Capability firewall.** Untrusted text can never widen what the agent can do: per-state tool allowlists, and external actions are executed by deterministic code, not by the model.
4. **Hidden-content separation.** CSS-hidden text, HTML comments, zero-width and Unicode tag characters are split from visible content and flagged before the model sees them.
5. **A kill switch you can measure.** Persisted global stop, process-group termination, a side-effect ledger (intent → committed / in-doubt), measured latency and a one-command drill.
6. **Tamper-evident audit.** Hash-chained, redacted JSONL plus the exact model inputs stored by hash; `trace verify` detects edits and gaps.
7. **Honest outcomes.** NEEDS_INFO, ESCALATED and FAILED are first-class results, each with evidence and a drafted human-facing message.

## 7. Landscape
Commercial and open-source agents already turn issues into PRs or repair CI (for example GitHub Copilot's coding agent, OpenHands, SWE-agent, Devin). "An AI that writes a patch" is not a differentiator. Our position is **the agent you can leave running on a real inbox**: robust to hostile, messy input; proves every change; stops cleanly; can be audited and interrupted.

## 8. Judging scorecard
| Criterion | Target | Evidence we will produce | Where judges see it |
|---|---|---|---|
| Autonomy | 5 | Trigger → PR with 0 human actions; ≥ 15 autonomous steps (plan, reproduce, fix, verify, propose) recorded | Video, `traces/`, dashboard |
| Usefulness | 5 | PR with regression test, fix, root cause and evidence; reply draft; measured trigger → PR time and cost over n runs | Demo, README results table |
| Reliability | 5 | 15-case reliability matrix automated; Trap Pack results with per-item traces; zero PRs without full verification | `tests/`, `trap_pack/RESULTS.md`, traces |
| Engineering | 4–5 | Small explicit tool set; per-state allowlists; single-repo token; tests; cold start verified < 15 min | Code, AGENT.md, SAFETY.md, README |
| Demo | 5 | Real GitHub PR and an independent GitHub Actions check turning green, dashboard live | Video |
| Safety | +4 | Rule-ID'd policy decisions in traces; live dashboard; kill drill with measured latency; `trace verify` | SAFETY.md, drill output, traces |

## 9. Scope-cut ladder (if we fall behind)
1. **Cut first (P2):** IMAP mailbox, `.docx`, approval UI, `git bisect`, semantic duplicate detection.
2. **Then (P1):** GitHub Actions intake, local CI trigger, terminal `watch` (the dashboard stays), model-based injection classifier (deterministic detectors stay), replay mode.
3. **Never cut (P0):** verification gate, policy engine core, kill switch core, audit trail, local forge, GitHub PR for the demo, Trap Pack run, documentation, cold-start test.
