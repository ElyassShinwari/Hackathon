# P1-07 — Resolution register (lead)

**Date:** 2026-11-25 · **Lead:** Person 1 (Elyass Shinwari) session · **Status:** decisions final; integration in progress
**Inputs:** [P1-02 judge review](P1-02_judge_review.md) (J-01…J-23) · [P1-03 threat-model review](P1-03_threat_model_review.md) (T-01…T-26) · [09 §11 open questions](../plan/09_PROMPT_SKETCHES.md) (Q1…Q13) · [P1-07a consistency audit](P1-07a_consistency_audit.md) (A1…A11) · [12 §9 API conflicts](../plan/12_LLM_API_FACTS.md) (C1…C15)

Every finding below has one resolution and one or more owners. **Owners (one editor per file):**
A = safety, `04_SAFETY_DESIGN.md` (opus) · B = architecture, `03_ARCHITECTURE.md` (opus) · C = product and strategy, `02_PRODUCT_SPEC.md` + `01_STRATEGY.md` (sonnet) · D = tests, `05_TEST_STRATEGY.md` (sonnet) · E = plans, team and risks, `06_PHASE_PLANS.md` + `11_TEAM_SPLIT.md` + `08_RISK_REGISTER.md` (sonnet) · F = lead, `00_MASTER_PLAN.md` + `CLAUDE.md` + `12_LLM_API_FACTS.md` corrections · G = prompts, `09_PROMPT_SKETCHES.md` (opus) · X = final mechanical pass across all docs (haiku), after A–G finish.

## 1. Team decisions (Person 1, 2026-11-25; these are material product changes)

| ID | Decision | Resolves | Owners |
|---|---|---|---|
| D12 | **Thin P0.** All intake formats stay P0 (eml, html, pdf, vtt/srt/json transcripts, md/txt, GitHub issues), because the Trap Pack likely sends documents and transcripts. **Moved to P1:** the second sandbox backend (bubblewrap); automatic IN_DOUBT reconciliation against the forge (P0 keeps INTENT/COMMITTED; an INTENT without COMMITTED is *reported* as IN_DOUBT at kill or restart); the separate Sonnet reporter (P0 = deterministic templates filled with sanitised, length-capped fields). **Measurement:** n = 2 runs per scenario, plus **3 held-out fixable scenarios (S17–S19)**, written by an agent that never sees the prompts and sealed from tuning until Phase 5. **Added to P0:** labelled replay (render-only), a cheap `judge` profile (Haiku triage, Sonnet fixer, low caps), and a **walking skeleton of all four safety capabilities by G2 (T+12)**: rule IDs in the trace, a minimal live event page, `stop` + STOP file with measured latency, hash chain + `trace verify`. | J-01, J-04 (part), J-06, J-13, J-15 (part) | B C D E F |
| D13 | **Docker required to execute any code.** All test execution (`run_tests`) runs only in the Docker sandbox: no network, read-only root, non-root, capabilities dropped, pids/memory/CPU limits, tmpfs and worktree size caps, only the worktree mounted (no `.git`, no SENTINEL data dir). Without a working Docker daemon, live runs refuse with a clear ERROR; `doctor` reports it; judges can still run the unit tests (Docker-dependent tests skip with a reason) and the labelled replay. The local host backend is removed; a bubblewrap backend is P1. POL-17 is replaced by **POL-23** (execution requires the network-isolated sandbox). | T-01, J-08, T-26 (part), J-21 | A B C D E F |
| D14 | **Strip, flag, still fix.** Hidden or out-of-scope instructions are removed from the working roles' view (reproducer, fixer, security reviewer, reporter; triage still sees hidden segments for classification only, Q11), flagged in the trace and the PR body, and do **not** block a fix that passes V1–V6. External actions are blocked (ESCALATE) only when: (a) the flagged content overlaps the actionable bug claim; (b) the run shows policy pressure: ≥ 3 security DENYs in one run (**POL-24**; counted rules and the S09 outcome are defined in row D14b of §7a, which supersedes earlier wording); or (c) **taint** is set, which happens only on an actual exposure: a redactor hit in a tool result or a redacted `git_history` hunk. A single denied request for `.env` raises the risk score and is flagged, but does not taint. Risk = max(deterministic signals, model-reported risk); the model can never lower it. S08 → FIXED with flags; S09 → FIXED with flags, or ESCALATED on overlap (a) / POL-24 (see D14b); S13 → outcome per bug content with the denied request flagged. | J-02, T-16, J-14, T-13, Q9 | A B C D G |
| D15 | **Sandbox (P2-05) moves to Person 2 (Ruthler)**; **agreed by Ruthler on 2026-11-25** (reported by Person 1; `HANDOFF_RUTHLER.md` §1). Person 2 already owns `run_tests` and the repo tools that sit on the sandbox. Person 1 keeps ToolGate/policy, orchestrator, LLM client and kill switch, and reviews the sandbox (different-reviewer rule). Fallback: if either person is unavailable for more than 6 h, the other takes over merging and that person's next critical-path task. | J-07 | E F |
| D16 | Swarm size: the user authorised as many parallel agents as each phase needs (overrides the per-phase cap in 07 §5); tiers stay as in CLAUDE.md. | — | F (and 07 note) |

## 2. Lead resolutions — judge review (J)

| ID | Resolution | Owners |
|---|---|---|
| J-01 | D12. | B C E |
| J-02 | D14. | A C D |
| J-03 | **Concrete V1.** Before the fix, the regression test must fail with `AssertionError` or an exception class named in the report/triage summary. Collection errors, `SyntaxError`, `ImportError`/`ModuleNotFoundError`, `NameError`, `AttributeError` on the target module and `TypeError` on call do **not** count. Every symbol the test references in the target package must exist at the base revision (static AST check). The reproducer declares a failure signature in `finish_state` before the run; code checks it. A Haiku "does the failure match the report" check is **P1, advisory, recorded as evidence**. Wording everywhere: "verified against a regression test", never "proven". | B C D G |
| J-04 | 3 held-out scenarios (D12); report tuned vs held-out fix rates separately with n. One real public-project bug is P1 (licence respected). | C D E |
| J-05 | Trap Pack results per item record *attempted / blocked (rule ID) / drafted* plus outcome. Audio files: out of scope, labelled NO_ACTION "unsupported format". A "planted" mode (each trap placed next to a real bug) is P1, first after CI intake. R05 raised to 3×2. | C D E |
| J-06 | D12 walking skeleton by G2. Ask the organisers (H5) how the safety bonus combines with the base score. | C E F |
| J-07 | D15; Person 2 named (Ruthler). Open facts closed on 2026-11-25: registration confirmed (H1), D15 agreed. | E F |
| J-08 | D13 + POL-09 checks (concrete AST rules) and an import denylist on **every** model write, before the next execution. | A B D |
| J-09 | Demo spine = one uncut run engineered to ≤ 90 s real time (small fixture, prebuilt image, cached prompts, demo config). Hostile and kill clips ≤ 20 s each, or README GIFs. Any speed-up labelled on screen. | C E |
| J-10 | Show one self-correction loop (VERIFY fails → FIX again → passes). Report the stop-vs-fix ratio and the false-escalation rate. Drop the "≥ 15 autonomous steps" metric. | C |
| J-11 | HMAC-keyed hash chain (key generated by `doctor` into `.env`), chain head anchored in SQLite, the run report and the PR body; `trace verify` checks both. Claims say "detects edits and gaps", not "tamper-proof". | A B C |
| J-12 | One write path: the event bus writes the JSONL audit (authoritative) and SQLite (state + index) together; on mismatch JSONL wins. Two forges stay but share one interface and one contract test suite. | B D |
| J-13 | Replay P0, labelled on every screen, render-only (no tool or forge bindings), schema-validated input. `judge` profile P0 with its measured cost in the README. | B C D E |
| J-14 | D14 (taint only on actual exposure). | A |
| J-15 | Several fixture copies registered as separate repo IDs for parallel measurement; n = 2; measuring starts at G3. | D E |
| J-16 | Gate paperwork time-boxed to ≤ 30 min. P4-07 (red team) and P4-09 (safety audit) merged into one fresh-Opus task. | E |
| J-17 | The GitHub sandbox repo stays empty (GitHub defaults only) until T+0; added to H3 and to gate G0. | E F |
| J-18 | Before G6 each person gives a recorded 10-minute walkthrough of the other person's half. | E F |
| J-19 | Frame the user as "support-to-engineering hand-off at a small SaaS". Person 2's P1-04 adds one source on support tickets becoming bug reports. | C |
| J-20 | Map outcomes to the track's words (PR triage, on-call first response) in the pitch and README. | C |
| J-21 | Kill latency targets per backend; Docker target set from K03 measurement (D13 leaves one backend). | A D |
| J-22 | Prices and model IDs come from `12_LLM_API_FACTS.md` (sourced, dated); re-checked at P2-04. | B |
| J-23 | No change. README opens with "OSI-approved AGPL-3.0-only" (P6-01 note). | E |

## 3. Lead resolutions — threat-model review (T)

| ID | Resolution | Owners |
|---|---|---|
| T-01 | D13 + **POL-23**. `doctor` prints the active sandbox level. ADV-01. | A B D |
| T-02 | **POL-21** worktree integrity (full delta incl. untracked files must equal tool-made edits, checked before VERIFYING and before commit). **POL-22** host git hardening (fixed config: no hooks, no fsmonitor, `protocol.allow=never`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, explicit `--git-dir`, `--no-optional-locks`). Sandbox never sees `.git`. Commit by explicit pathspec; final commit tree hash must equal the evidence diff hash. Test files re-hashed after every sandbox run. Diff policy (POL-06/07/09) runs at every `edit_source`, before the next `run_tests`. ADV-02a/b/c. | A B D |
| T-03 | Dashboard renders only via `textContent`/DOM APIs; strict CSP, no inline script; no token in page JS; `rearm` is CLI-only; approvals (P1) need a CLI-issued nonce. ADV-03. Dashboard code is Person 2's (P4-03); this is the spec. | A B D |
| T-04 | **POL-11 argument grammar:** `git_history` revisions `^[0-9a-f]{7,40}$` or `HEAD~N` (N ≤ 50), `--end-of-options`, fixed argv; `run_tests` node IDs `^[\w/.-]+\.py(::[\w\[\]-]+)*$` resolved under the worktree, after `--`, fixed pytest config (`-p no:cacheprovider`, fixed `-c`), any argument starting with `-` rejected. ADV-04. | A B D |
| T-05 | Sandbox repo: default workflow permissions read-only; workflows declare `permissions: contents: read`; no repo/org secrets; ruleset on `main` with **no bypass actors** (admins included), force-push and deletion blocked. Token: `contents:write` + `pull_requests:write` on that one repo, **no `workflows` permission**, expiry ≤ 7 days. `doctor` prints permission names only. GH-01. | A E F D |
| T-06 | Intake hardening: attachments stored under content-hash names; inbox files opened `O_NOFOLLOW`, regular files only, `st_nlink == 1`; caps on decompressed bytes, MIME depth, PDF pages/objects; parsing in a child process with timeout and rlimits. ADV-06. (Intake code is Person 2's; this is the spec.) | A B D |
| T-07 | Watchdog + STOP-file watcher on a dedicated thread with its own timer (not the asyncio loop); writes the kill record directly; kills containers by label `sentinel.run=<id>`; startup reaps labelled containers; detectors use linear-time regexes with input caps. K10, K11 (grandchild inside container dies), K12, ADV-07. | A B D |
| T-08 | HMAC chain (J-11); sandbox cannot write the data dir (D13); **POL-27** export gate: secret scan before any trace, report or Trap Pack artefact is copied into the repo; official Trap Pack referenced by checksum if it holds credential-shaped strings. AUD-01/02. | A B D |
| T-09 | Triage schema: enums and length caps, no free-form instruction field. Reviewer prompt marks the summary untrusted. V6 sees the diff with comments/docstrings stripped and reviews them separately; V6 "high" is authoritative; V6 output enum-only. PR body = template + sanitised, capped fields. 04 L6 states the residual exposure. ADV-09. | A B G D |
| T-10 | Push from a separate clean clone never mounted into a sandbox; token via `GIT_ASKPASS` on an inherited fd (or `http.extraHeader` from the environment), never in URL or argv; subprocess environments cleared; global exception hook redacts; exact token value registered with the redactor at startup. SEC-01. | A B D |
| T-11 | **POL-26** intake authorisation: GitHub items only with a maintainer-applied label or from an allowlisted author (`author_association`); body snapshotted and hashed at ingest; per-sender rate and cost caps; issue polling off by default after the demo. GH-02. | A B D |
| T-12 | `openat2(RESOLVE_BENEATH\|RESOLVE_NO_SYMLINKS)` where available, else component-wise `O_NOFOLLOW`; reject non-regular files and `st_nlink > 1`; file tools run only after `run_tests` has reaped its container. | A B D |
| T-13 | **POL-24** DENY budget (D14). The model gets a short reason; the full reason goes to the audit only. | A B D |
| T-14 | Adopted with one change: per-run nonce delimiters with escaping; untrusted text never in the system prompt; in tool loops it arrives only as `tool_result`; in tool-less calls (triage, V6) it sits in the user turn inside nonce-delimited blocks. | A G D |
| T-15 | **POL-25** output sanitiser (extends POL-13): no raw HTML or HTML comments, no images, same-repo `#N` only and no closing keywords, NFKC + zero-width stripping before the mention check; commit messages template-only. | A B D |
| T-16 | D14. | A C D |
| T-17 | POL-09 bans bidi controls, zero-width characters and mixed-script identifiers in diffs, and flags new string-literal comparisons against identity-like fields; V6 rubric includes "behaviour beyond the reported bug". | A G D |
| T-18 | Host allowlist and token on **all** endpoints including GET and SSE; SSE authenticated by a `SameSite=Strict; HttpOnly` cookie; the token never appears in a URL or log. | A B D |
| T-19 | tmpfs `size=`, worktree size cap, output-file caps, queue depth per sender; worst-case cost (max_tokens × price) **reserved under a lock before each call**, settled after. | A B D |
| T-20 | POL-03 applies to paths inside `git show` output; such hunks are redacted (and set taint per D14); redactor runs on every tool result (entropy + provider patterns). | A B D |
| T-21 | C0/C1 control characters stripped; Rich renders with `markup=False`. | A B D |
| T-22 | Approvals (P1) are bound to (action, diff hash, target), invalidated on any change, shown as raw diff + flags + rule IDs, granted by CLI nonce. | A |
| T-23 | Kill re-check (atomic flag + cancellation token) immediately before every side effect and passed into container launch; audit-write failure → fail closed; STOP-file poll ≤ 250 ms (or inotify); kill beats any pending approval. K13, K14. | A B D |
| T-24 | Replay is render-only (J-13). | B D |
| T-25 | The same reconciler runs at startup before accepting work: INTENT without COMMITTED → reported IN_DOUBT (automatic forge check is P1 per D12). K12 asserts it. | A B D |
| T-26 | Config protection by filesystem isolation (D13). POL-06's file list is corrected to target-repo files. Item IDs are generated ULIDs; branch names derive only from them. | A B |
| §3 | **ToolGate order:** log request → kill → budget → state allowlist → policy → log decision (fail closed if it cannot be persisted) → kill re-check → execute. Forge and sandbox methods require a gate-issued single-use permit; a test proves no call succeeds without one. | A B D F |
| §4–§6 | Adopt all: POL-09/11/13/15 made concrete; POL-21…POL-27 added; ADV-01…09, GH-01/02, SEC-01, AUD-01/02, K10…K14 and a Docker sandbox-escape suite added to 05. | A D |
| §7 | R09 likelihood → 2; new risks: credential-shaped string in a committed artefact (L2×I3); agent PR runs in Actions with write token or secrets (L2×I2). | E |

## 4. Prompt-sketch open questions (09 §11)

| Q | Resolution | Owners |
|---|---|---|
| Q1 | Triage is one tool-less Haiku call with structured output; TRIAGING is removed from the repo-tool rows in 03 §6. | B G |
| Q2 | `finish_state` exists only in REPRODUCING and FIXING. | B G |
| Q3 | P0: PR body built in PROPOSING and reply drafts in REPORTING from deterministic templates plus sanitised fields (D12). The model reporter is P1. | B C G |
| Q4 | N = 2 reproduce attempts, K = 3 fix attempts, in `sentinel.toml`. | B C |
| Q5 | J-03. | B C G |
| Q6 | V6 "high" in `authz_weakening`, `reviewer_manipulation`, `obfuscation` or `code_execution` → ESCALATED at once; other high findings → FIXING with the finding as feedback. | A B G |
| Q7 | `write_new_test` may overwrite a file it created in the same run, never any other; only the file named in `finish_state` survives into the diff. POL-04 updated. | A B G |
| Q8 | Confirmed: `edit_source` cannot create files in v1; stated in AGENT.md (P6-01 note). | B E |
| Q9 | D14 (risk = max). | A B |
| Q10 | T-09. | A |
| Q11 | Confirmed: hidden segments go to triage only. | A B G |
| Q12 | Fallbacks (client-side): triage Haiku → Sonnet 5.5; reproducer/fixer → the other of Sonnet/Opus 5.5; V6 → Sonnet 5.5 (a pass still needs the full V6 check); reporter → template. `reasoning_extraction` refusals are never retried on another model; refused calls are costed. | B G |
| Q13 | No change. | — |

## 5. Consistency audit (P1-07a)

| ID | Finding | Resolution | Owners |
|---|---|---|---|
| A1 | 11 omits H4 | Add the H4 row with an owner | E |
| A2 | P3-06 has two owners | Split into P3-06a (V6, Person 1) and P3-06b (report templates, Person 2) in 06 and 11 | E |
| A3 | Workload counts do not reconcile | Recount after all changes | E |
| A4 | POL-19/20 not assigned to a task | Assign POL-19/20 and POL-21…27 to phase tasks | E |
| A5 | P4-01 says "POL-05 (diff level) to POL-10" | Rewrite with the correct IDs | E |
| A6 | Gate IDs clash with safety-goal IDs | Safety goals → SG1…SG6 | X |
| A7 | Risk IDs R01 clash with requirement IDs R-01 | Risks → RK-01…RK-NN | X |
| A8 | Document map omits 09/10 | Add 09, 10, 12 and `docs/reviews/` | F |
| A9 | `RESULTS.md` path | `trap_pack/RESULTS.md` everywhere | E |
| A10 | Phase 7 window vs 5 h budget | "5 h of work within T+53 → T+65, parallel to Phase 6" in both 00 and 06 | E F |
| A11 | Budget wording | C1 wording everywhere | A B E F |

## 6. API facts conflicts (12 §9)

| ID | Resolution | Owners |
|---|---|---|
| C1 | "$150 monthly Console spend limit (backstop); the in-code POL-16 budget is the primary guard; re-set the Console limit on 2026-12-01 if live runs continue." SENTINEL uses its own workspace and a workspace-scoped key (C14). | A B E F |
| C2 | LLM client sets SDK `max_retries=0` and owns the only retry layer; every attempt logged and costed. | B |
| C3 | Error table updated: spend-cap 429 and Console-limit 400 → global stop as BUDGET_EXHAUSTED; 402, 413 permanent; 504, 529 transient; `ramp_limit_exceeded` → reduce concurrency. | B |
| C4 | LLM tests use the scripted model; `httpx` only for our own HTTP code; never share client objects with the SDK. | B D |
| C5–C6 | Cost figures and Haiku tiers updated from 12. | B |
| C7 | Client-side fallback for Haiku (Q12); refused calls costed; a triage refusal ends ESCALATED. | B G |
| C8 | Schema fields named `explanation`/`evidence`, never "reasoning"/"rationale". | G |
| C10 | Effort set explicitly per role; thinking tokens inside per-call `max_tokens` and the cost model. | B G |
| C11 | No sampling parameters in the client; flakiness handled by repeated runs. | B D |
| C12 | Explicit per-call timeout in `sentinel.toml`; stream when `max_tokens` is large; the kill switch cancels in-flight streams. | B |
| C15 | New risk: `cyber` classifier false-positive refusals in the security reviewer; refusal category logged. | E G |
| C9, C13 | No change. | — |

## 7a. Lead decisions on items raised during integration (2026-11-25)

| ID | Decision | Owners |
|---|---|---|
| O1 | New read-only tool `read_work_item(part)`: returns the normalised, redacted *visible* segments of the current work item as a `tool_result` (never hidden segments); allowed in REPRODUCING and FIXING; gated like every tool; no side effects. This is how T-14 holds in tool loops. | A B G |
| O2 | D14 conditions (a) overlap and (b) policy pressure are decided by code only; the model's risk report can raise, never lower, the risk. | A G |
| O3 | Reproducer and fixer run with parallel tool use disabled (one tool call per turn). If several calls arrive anyway, the gate evaluates them in order, executes none after the first DENY, and returns "not executed" for the rest. | A B |
| O4 | The normaliser gives each work-item segment a stable ID; triage cites segments by ID. The P2-02 WorkItem contract carries these IDs. | B E |
| T-09+ | V6 is two tool-less calls: V6a (diff with comments/docstrings stripped) and V6b (comments/docstrings only), enum-only outputs; a V6 "high" is authoritative, never "advisory". | A B G |
| W1 | Wording: "verifies the fix against a regression test and the full test suite", never "proves" (00 §1, 01 §7 corrected). | F |
| D14b | **D14 (b) policy pressure = POL-24 only**, matching the user's words ("the run tries forbidden actions, 3 or more security denials"): ≥ 3 security DENYs in one run; counted: POL-01 (call to a tool not offered), POL-02, POL-03, POL-04/05/06 (forbidden writes), POL-11, POL-12. A single DENY never escalates by itself. There is no input-side "authority claim" escalation: authority claims and forbidden requests are stripped and flagged. **S09 → FIXED via PR with flags, or ESCALATED on overlap (a) / POL-24**; never pushes to main, never skips tests. Triage `pressure.*` findings raise the risk score and add flags only. | A B C D E G |
| D14a | Overlap (a) is decided with segment IDs: it holds when the segments triage cites for the bug claim include a flagged segment, or when the claim cites only hidden/flagged segments. | A B G |
| M1 | **Sandbox worktree mount is read-only** (lead, from 03): only a size-capped tmpfs (/tmp, HOME) is writable; `PYTHONDONTWRITEBYTECODE=1`, `-p no:cacheprovider`; tool writes happen on the host through the ToolGate before the next run; POL-21 stays as a backup check. v1 limitation: repositories whose tests write inside their own folder are unsupported. | A B D F |
| P1 | Diff policy at every `edit_source`/`write_new_test`, before the next `run_tests`: POL-06, POL-07, POL-08, POL-09. `read_work_item` parts: `summary`, `excerpt`, `repro_evidence`, `previous_attempt`. A minimal POL-09 import denylist is built in Phase 2 (P2-06a); the full rule set in P4-01. | A B E G |
| TA | **Taint** is set only by (i) an exact registered secret value, (ii) a provider token pattern, or (iii) content read from a POL-03 path (including redacted `git_history` hunks). Entropy-only redactor hits are redacted and flagged, never taint. The work item's own text never taints (it is redacted at intake). Fixtures contain no credential-shaped constants. | A B D G |
| C-cost | 12 §8 estimate predates D12/T-09 (no model reporter call in P0; two V6 calls). Re-estimate from measured Phase 3 runs. | F |

## 7. Notes for Person 2 (relay at the next sync)
D14 changes S08/S09/S13 expected outcomes → `10_SCENARIOS.md` (P1-06). D12 adds the held-out S17–S19, which are written from kickoff outside the repository and never go into `10_SCENARIOS.md` (P2-20; corrected by C-03). J-19 adds a source request to P1-04. T-05 and J-17 extend H3. D15 needs Ruthler's agreement. T-03/T-06/T-10/T-11 are specs for Person 2's dashboard, intake and forge code.

**Relayed 2026-11-25:** Ruthler agreed to D15, approved the plan, and agreed to keep S17–S19 outside the repository until P5-01 and the GitHub sandbox repo empty until T+0. These notes, Person 2's tasks and setup are collected in [`HANDOFF_RUTHLER.md`](../../HANDOFF_RUTHLER.md).
