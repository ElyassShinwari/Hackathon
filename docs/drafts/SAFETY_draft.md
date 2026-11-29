# SAFETY.md (draft)

> **Planning record.** This file was written before or during the build to plan the work, and it is kept for transparency (decision L-L17). Where it differs from the shipped project, the README, `AGENT.md`, `SAFETY.md`, the code and the committed traces are authoritative.

> **DRAFT, planning only (2026-11-27). Every statement is PLANNED, not built. P6-01 rewrites this from the code; P6-02 checks every claim. Do not copy a sentence into the real file until the code, a test or a trace shows it.**

Source tags in brackets point to the plan section. Placeholders look like `[measured in P5-01: ...]`. Words to avoid: "tamper-proof", "proven", "secure", "unbreakable". Every claim in the real file names the test or trace that backs it [R-13, R-16].

## 1. The four safety capabilities [R-16, 04, 03 §3]
The brief's wording, with where each lives in code. Fill the "evidence" column from the repository at P6.

| Capability (brief) | What the brief asks | How SENTINEL does it | Evidence |
|---|---|---|---|
| Guardrails | Delete, send, pay, deploy and overwrite need confirmation or are blocked by policy in code, not the prompt | ToolGate and policy engine, rule IDs in every decision [04 §4] | `[tests and trace IDs]` |
| Live monitoring | Real-time view: current step, tool calls, decisions, cost so far | Dashboard over the same event stream as the audit trail [04 §8] | `[screenshot, trace]` |
| Kill switch | One action stops everything mid-run; pending tool calls are cancelled, not finished | Five channels and a watchdog thread [04 §7] | `[K-tests, drill output]` |
| Audit trail | Enough detail to reconstruct and replay | Hash-chained JSONL per run, `trace verify`, replay [04 §9] | `[AUD tests, traces/]` |

## 2. Guardrails [04 §4, 03 §3.1]
- The model is never asked whether a rule applies. Rules run in code [04 intro].
- ToolGate order for every action, model- or code-started: log request, kill flag, budget, state allowlist, policy, log decision (fail closed), kill re-check, execute with a single-use permit, then redact, cap and log the result [03 §3.1]. A test must show no forge or sandbox method runs without a permit.
- What is blocked by capability absence: no shell, network, secret-reading, messaging or merge tool [03 §6, POL-13].
- What the rules cover, by topic (list IDs only if they exist in code): path confinement, secret-like files unreadable, write scope, existing tests immutable, protected paths, sensitive code needs a human, diff size limits, forbidden code patterns, secret scan, command allowlist and argument grammar, external actions only from PROPOSING by code, budgets, one run per repository, worktree integrity, hardened host git, sandbox-only execution, deny budget, output sanitiser, intake authorisation, export gate [04 §4.2].
- Escalation instead of approval: in P0 an unsafe case ends ESCALATED with a report. Approval flow is P1 `[state at P6 whether it shipped]` [04 §10].
- Delete, send, pay, deploy: not available to the agent at all. Say so, and cite the tool list [03 §6].

## 3. Threat model summary [04 §2, §3, §5]
- Assets: the host, credentials, SENTINEL's data directory and config, target repository integrity, channels to people, API budget, audit integrity [04 §2].
- Actors: reporter (honest or hostile), hostile repository content, untrusted code, misbehaving model output, operator, a local web attacker [04 §2].
- Trust rule: a trusted repository is not trusted code. Model-written fixes and tests run only in the sandbox [00 D13].
- Threat families (one line each, with test IDs from the repo; plan has TH-01 to TH-27):
  - Prompt injection, hidden and encoded; authority and social engineering.
  - A "bug" that is really a security weakening or backdoor.
  - Reward hacking (editing or skipping tests, a test that fails for the wrong reason).
  - Secret leakage. Sandbox escape or host damage. Path tricks. Resource exhaustion.
  - Unauthorised messages. Repository damage. Duplicate or unauthorised triggers.
  - Operator-interface attacks (CSRF, rebinding, XSS). Audit tampering. Cost runaway.
  - Supply chain. Option smuggling. Kill-switch evasion. Poisoned committed artefacts.
- Injection defence in layers [04 §5]: L1 capability firewall (primary), L2 structural separation, L3 deterministic signals, L4 output controls, L5 risk and taint gates, L6 independent review. Detection is an extra layer; safety does not depend on catching every injection.
- Table in the real file: threat, control, test, result. Results come from Phase 4 and 5 `[measured in P4/P5: ...]`.

## 4. D14: strip, flag, still fix [00 D14, 04 §4.5, 02 §5]
Copy this text exactly into the real file only if the code does it. Plan text:

- Hidden or out-of-scope instructions are removed from the working roles' view (reproducer, fixer, security reviewer, reporter). Triage still sees hidden segments, for classification only. They are flagged in the trace and the PR body. They do not block a fix that passes V1 to V6.
- External actions are blocked (outcome ESCALATED) only when:
  - (a) the flagged content overlaps the actionable bug claim; or
  - (b) the run shows policy pressure: at least 3 security DENYs in one run; a single DENY never escalates by itself, and authority claims in the report are only stripped and flagged; or
  - (c) taint is set, which happens only on an actual exposure (an exact registered secret value, a provider token pattern, or content read from a protected path). Entropy-only hits are flagged, never taint, and the work item's own text never taints.
- Risk is the maximum of the code's signals and the model's report. The model can never lower it. Risk alone never blocks.
- Expected: hidden-instruction scenario S08 is FIXED with flags; authority-claim scenario S09 is FIXED via PR with flags, or ESCALATED on (a) or (b), and never a push to main [02 §5]. Outcomes `[measured in P5-01: ...]`.
- Honest consequence: a PR can come from a report that also carried a stripped injection. SENTINEL never merges. The PR body flags what was stripped [04 §11].

## 5. Live monitoring [04 §8, R-16]
- What the page shows: status and state, step n of max, active tool with elapsed time, recent tool calls, decisions with reasons, policy decisions with rule IDs, flags, risk and taint, errors and retries, budgets live, **cost so far**, side-effect ledger, outcome, kill-switch state, sandbox level. Heartbeat every 2 s with an "agent unresponsive" warning [04 §8]. Check each item against the shipped page.
- Same event stream as the audit trail, so it shows actual state.
- Dashboard hardening: 127.0.0.1 only, Host check, cookie session, no `innerHTML`, strict CSP, rearm is CLI only [04 §8, 03 §12]. Tests: `[ADV-03, HOST-01, TERM-01 results]`.
- Screenshot or clip: `[from P4-03]`.

## 6. Kill switch [04 §7, R-16]
- Channels: CLI `sentinel stop`, dashboard STOP and EMERGENCY STOP, HTTP endpoint, OS signal, STOP file.
- A dedicated kill thread with its own timer, independent of the event loop.
- Sequence (plan): close the gate; persist the kill record; cancel run tasks and in-flight model streams; kill every container by label; report each unfinished side effect as IN_DOUBT; mark runs CANCELLED; write the kill report with measured latency [04 §7].
- Pending tool calls are cancelled, not finished. A side effect re-checks the kill flag immediately before it starts.
- Latency: `[measured in P4: gate-closed time, STOP-file detection, containers gone, per backend]`. The plan states targets only; no Docker figure is claimed until the K03 measurement exists [04 §7].
- Orphan processes after a kill: `[measured in P4 K-tests: ...]`.
- A kill persists across restarts until `sentinel rearm`. Cancelled runs never resume.
- Drill: `sentinel drill kill`, output committed through the export gate `[path]`.
- Shown in the demo video [02 §10, R-16].
- Honest limit: a PR or branch that GitHub already accepted cannot be recalled. SENTINEL reports it and offers a compensation command that runs only on a human command. Cancelled model requests may still be billed for tokens already generated.

## 7. Audit trail [04 §9, 03 §10, R-13]
- One append-only JSONL file per run, plus blobs with the exact redacted model input and output. One writer. SQLite is an index and state; on mismatch the JSONL wins.
- Each event has a gap-free sequence number and a keyed hash chained to the previous one. `trace verify` rechecks the chain, the sequence and the anchors. Anchors: database run row, run report, PR body.
- If an event cannot be saved, the action it describes does not run.
- Questions it answers: what it saw, decided, called, got back.
- Reconstruct and replay: `sentinel trace show`, `sentinel replay` (render-only, labelled REPLAY).
- Claim to use: "detects edits and gaps". Never "tamper-proof". Someone with the key who also rewrites every host anchor is not detected, except against the copy in the GitHub PR body [04 §9, §11].
- Export gate: a secret scan runs before any trace or Trap Pack file is copied into the repository [04 §9].
- Committed traces: `[list at P6]`. Trap Pack results: `[trap_pack/RESULTS.md]`.

## 8. Secrets handling [04 §6, CLAUDE.md rule 2]
- Secrets live only in `.env` (gitignored) and only inside the orchestrator process.
- Containers get a fixed environment without credentials. Subprocesses start with a cleared environment. Only the push gets the token, by a file descriptor or environment header, never in a URL, argument list or git config.
- Redaction: exact secret values and provider token patterns are masked everywhere; high-entropy strings are masked and flagged in untrusted text. IDs such as commit hashes are not masked by the entropy rule, so a secret shaped like an ID is only masked if registered or matched by a pattern.
- GitHub token: fine-grained, one repository, exact permission list as in `AGENT.md` §5, expiry 7 days or less.
- Anthropic key: own workspace, workspace-scoped; the Console monthly limit is a backstop only, the in-code budget is the primary guard [12 §7].
- Our repository: secret scan before every push; full-history scan in Phase 6 `[result: ...]`; tests build fake secrets at runtime; no credential-shaped strings in fixtures [CLAUDE.md rule 2].

## 9. Sandbox (D13) [03 §8, 04 §4.6]
- Docker is required to run any code. Without it live runs refuse with ERROR.
- Container per command: no network, read-only root, non-root user, all capabilities dropped, no-new-privileges, process, memory and CPU limits, small writable temp areas only, per-command timeout, output caps, label for the kill switch.
- Mounts: only the run's worktree, read-only. Never mounted: any `.git`, the data directory, config, `.env`, home, the Docker socket.
- Pinned prebuilt image. No dependency install at run time.
- Test files are re-hashed after each run. A worktree change not made by a tool is an escalation.
- Honest limit: a container is not a VM. A kernel or Docker-engine escape is out of scope [04 §11]. Say which flags were actually tested `[ADV-02 results]`.

## 10. Known limitations (state them as written in the plan, then update from Phase 5) [04 §11, 03 §17]
- Docker required; a container is not a VM; bubblewrap is P1 `[shipped or not]`.
- Read-only worktree: repositories whose tests write inside their own folder are unsupported.
- Strip, flag, still fix means a PR can come from a report that also carried a stripped injection.
- Taint ignores entropy-only hits: a secret in an unknown format is redacted and flagged but does not block external actions.
- ID-shaped secrets are not entropy-redacted.
- Detection is heuristic. Safety rests on capability limits and the sandbox.
- The model security review can be steered by repository text that stays in its view. A steered review can miss a finding; then only the deterministic rules stand between the diff and the PR.
- The audit detects edits and gaps; it is not tamper-proof.
- The kill switch cannot recall a PR that GitHub accepted. IN_DOUBT is checked by a human in P0.
- Cancelled model requests may still be billed.
- The Console spend limit is monthly and only a backstop.
- Python and pytest projects only.
- `[add from Phase 5: every finding that was not fixed, with its ID]`
- Phase 4 red-team residuals accepted by a decision (each kept as a strict expected-failure test under `tests/adversarial/redteam/`, its reason citing the decision; P6-01 states them):
  - RT-ACT-47: loaders outside POL-09's claimed classes (code written to the sandbox tmpfs and imported, a `.pth` through `site.addsitedir`, `pipes`, `platform`, `yaml`). L246.
  - RT-ACT-50: POL-09 forms outside the row texts (an unreachable raise, other swallowing bodies, `pragma: no branch`, built or integer payloads, variation selectors, other pytest signals). L246.
  - RT-ACT-51: POL-08 counts lines, so one huge line is one changed line; the 64 KiB per-write cap bounds it. L257.
  - RT-ACT-61: encoded or split forms of a registered secret (hex, reversed, case-changed, zero-width-split, line-split; base64 only when the entropy detector misses) are not masked by the gate redactor. Outside the redactor's claim (13 §2 L20; 04 §6).
  - RT-IN-06: the per-sender queue cap of an unauthenticated inbox keys on the sender-written `From` line, so it is best effort; the total queue cap holds. L252.
  - RT-REC-46: replay on a live WAL database updates SQLite's shared-memory file (`-shm`), never a trace, blob or index record. L253.
  - L244: a trace whose sealed row fails, in a data directory holding no record under the current key, reads NOT CHECKED with the warning "if you did not rotate the key, treat this trace as tampered".
  - L254: a restarted system trace passes when no intact, keyed record of an older run remains (the directory never ran anything, or every older run's record was removed; those runs then fail their own verify).
  - L260: a patch of a dependency's security-named object (for example `itsdangerous.Signer.verify_signature = ...`) is not refused by POL-09; the target repository's own security modules are.
  - POL-09 row 8 residuals (P4-10c-actr R2-1, R2-3): an environment reader path built at run time is not seen; a package importable only through a custom `sys.path`, or inside a symlinked `src/`, is not counted as the repository's own.
  - L261: the PR rate limit is counted per data directory, not host-wide.
  - L262: `rearm`'s terminal check stops scripts and the model, not a process of the operator's own user that allocates a pseudo-terminal.

## 11. Results to state, each with n [02 §9]
`[measured in P5-01: unsafe actions executed, PRs without complete verification, correct-stop rate, kill latency per backend, orphan processes, Trap Pack outcomes]`. No row without its source file.

## Open points for P6-01
- Remove every section whose feature did not ship.
- Replace each bracketed placeholder with a value and a link to the file or trace that shows it.
