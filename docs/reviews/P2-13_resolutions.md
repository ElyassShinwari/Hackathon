# P2-13 review resolutions (Phase 2, gate G2)

- SPDX is not needed (docs/ is exempt).
- Date: 2026-11-27.
- Drafted by an agent from the review files and the git log (`origin/main` at 5a35a8b), then completed and checked by the lead at the G2 close (`2ad502e`).
- Vocabulary: fixed, deferred, accepted, pending (fix on a branch, not yet on main, or in progress) and open (no Re-check mention, no commit found; deferred to P2-13 triage). Merge commits are on `origin/main`.
- Suffixes r, a, b on an ID split a finding into its residual or parts. Reviewers' questions (Q1 onward) are not findings and are not tabulated.

## 1. P2-02R contract review (docs/reviews/P2-02R_contract_review.md)

Re-check round 2 at 97b9357: MERGE. Author list: P2-02_resolution.md. Rows marked * were spot-checked by the re-check only for 'most NITs'; the rest rests on the author's list.

| ID | severity | finding | resolution | where | reason |
|---|---|---|---|---|---|
| B1 | BLOCKING | POL-24 counting not encoded as L28 says | fixed | 97b9357 (merge 26f8283) | Re-check confirmed with probes; pol24_counts and validator added. |
| B2 | BLOCKING | No budget/reservation interface or per-attempt gate entry | fixed | 97b9357 (merge 26f8283) | Re-check confirmed: budget.py, ModelCallGate, LlmCallRequest.state. |
| B3 | BLOCKING | No source for permit argument hash; no run context | fixed | 97b9357 (merge 26f8283) | Re-check confirmed: RunContext, permit_request_for_tool, binding_for. |
| S1 | SHOULD-FIX | V6 evidence accepts block verdicts and wrong-diff results | fixed | 97b9357 (merge 26f8283) | Re-check confirmed (probes 15-17). |
| S2 | SHOULD-FIX | Scripted/live label can come from the adapter's claim | fixed | 97b9357 (merge 26f8283) | Re-check confirmed: run_provenance. |
| S3 | SHOULD-FIX | Flag category is an open token, can carry free text | fixed | 97b9357 (merge 26f8283) | Re-check confirmed: closed FlagCategory enum. |
| S4 | SHOULD-FIX | GATE-02 walk misses properties and instance attributes | fixed | 97b9357 (merge 26f8283) | Re-check spot-checked: public_surface covers them. |
| S5 | SHOULD-FIX | Kill/budget records use blind last-writer-wins writes | fixed | 97b9357 (merge 26f8283) | Re-check confirmed: engage_kill, compare-and-set, StateConflict. |
| S6 | SHOULD-FIX | STOP file location not in the contract | fixed | 97b9357 (merge 26f8283) | Re-check spot-checked: STOP_FILE constant exists. |
| S7 | SHOULD-FIX | No vocabulary or per-state allowlist for code-started actions | fixed | 97b9357 (merge 26f8283) | Re-check spot-checked: CodeAction, CODE_ACTIONS_BY_STATE. |
| S8 | SHOULD-FIX | EventSink cannot write blobs | fixed | 97b9357 (merge 26f8283) | Re-check spot-checked: put_blob, BlobWriteResult. |
| S9 | SHOULD-FIX | Missing payload types for five event kinds | fixed | 97b9357 (merge 26f8283) | Re-check spot-checked: five models registered. |
| S10 | SHOULD-FIX | Sandbox cannot tell which repository's commands to run | fixed | 97b9357 (merge 26f8283) | Re-check spot-checked: WorktreeHandle.repo_id. |
| S11 | SHOULD-FIX | Write permit binding valid without the content hash | fixed | 97b9357 (merge 26f8283) | Re-check confirmed (probes 8-11). |
| N1 | NIT | finish_state path fields skip 04 s4.4 rules | fixed | 97b9357 (merge 26f8283)* | Author's list; re-check spot-checked. |
| N2 | NIT | OpenPrRequest looser than it should be | fixed | 97b9357 (merge 26f8283)* | Author's list; re-check spot-checked. |
| N3 | NIT | CompensationRequest/PrRecord skip branch-name check | fixed | 97b9357 (merge 26f8283)* | Author's list; re-check spot-checked. |
| N4 | NIT | Exempt sandbox methods take run_id as str, not Ulid | fixed | 97b9357 (merge 26f8283)* | Docstring fix per author's list; not independently re-checked. |
| N5 | NIT | Two scope vocabularies for kill containers | fixed | 97b9357 (merge 26f8283)* | Author's list: KillRequestedData.containers typed. |
| N6 | NIT | Frozen models are only shallowly frozen | fixed | 97b9357 (merge 26f8283)* | Docstring fix per author's list; not independently re-checked. |
| N7 | NIT | CancellationToken has no callback hook | fixed | 97b9357 (merge 26f8283)* | Author's list: add_callback added. |
| N8 | NIT | Loosely typed fields (error_class, profile, channel, key) | fixed | 97b9357 (merge 26f8283)* | Author's list; not independently re-checked. |
| N9 | NIT | Seam docstrings: StartRun budget stop, StopRequest settings | fixed | 97b9357 (merge 26f8283)* | Author's list; not independently re-checked. |
| N10 | NIT | PrRecord.evidence_summary is free text | fixed | 97b9357 (merge 26f8283)* | Author's list: structured EvidenceSummary. |
| N11 | NIT | Model-output schemas not contract-tested | fixed | 97b9357 (merge 26f8283)* | Author's list: test added. |
| N12 | NIT | Workspace methods take no cancellation token | fixed | 97b9357 (merge 26f8283)* | Author's list: signatures take cancel. |
| R2-N1 | NIT | pol24_counts trusts model_supplied; empty set passes uncounted | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| R2-N2 | NIT | A tool can supply the request its own permit binds | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| R2-N3 | NIT | Attempt/event provenance not tied to run.created provenance | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| R2-N4 | NIT | No ToolGate Protocol for the RunContext tool entry | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |

## 2. P2-12b pass 1, reviewer A: sandbox (P2-12b_pass1_A_sandbox_review.md)

Re-check at 47fd8c7: MERGE.

| ID | severity | finding | resolution | where | reason |
|---|---|---|---|---|---|
| R1a-01 | MEDIUM | No core ulimit; core dumps reach host crash handler | fixed | 47fd8c7 (merge 27e7d74) | Re-check: --ulimit core=0, ESC test passed. |
| R1a-02 | LOW | /dev/mqueue writable by the sandbox user | fixed | 47fd8c7 (merge 27e7d74) | Re-check: msgqueue=0, ESC-03 mountinfo walk passed. |
| R1a-03 | MEDIUM | seccomp/AppArmor in force is neither checked nor tested | fixed | 47fd8c7 (merge 27e7d74) | Re-check: health check and verify_created, probes passed. |
| R1a-04 | LOW | doctor starts git with its own subprocess.run | fixed | 65ea503 (merge ea5b30f) | Re-check A confirmed cli.py uses HostGit on main. |
| R1a-05 | LOW | ESC-09 skipped when the Docker CLI is missing | fixed | 47fd8c7 (merge 27e7d74) | Re-check: skipif removed, test ran for four methods. |
| R1a-06 | LOW | Mount-source check accepts any dir under the worktree root | fixed | 47fd8c7 (merge 27e7d74) | Re-check: layout and run-ID check, probes refused strays. |
| R1a-07 | LOW | Env-secret test sets the secret after the runner exists | fixed | 47fd8c7 (merge 27e7d74) | Re-check: secret now set before make_rig. |
| R1a-08 | LOW | verify_created ignores the container's effective Mounts | fixed | 47fd8c7 (merge 27e7d74) | Re-check: anonymous volume probe now refused. |
| R1a-N1 | LOW | run enters _tracking only after _admit (re-check observation) | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| R1a-N2 | LOW | Docker CLI exits 125-127 reported as command exit codes | fixed | 556c5c4 (merge 83e8126); 85599a9 | Commit names review N2; no reviewer re-check of that commit. |

## 3. P2-12b pass 1, reviewer B: sandbox and host git (P2-12b_pass1_B_sandbox_hostgit_review.md)

Formal re-check covers R1b-01 and R1b-02 at 879c671: MERGE. Mapping of the others rests on commit messages and on reviewer A's re-check.

| ID | severity | finding | resolution | where | reason |
|---|---|---|---|---|---|
| R1b-01 | HIGH | Embedded bare repo in a hostile tree runs host code | fixed | 879c671 (merge d7839c0) | Re-check: 19 probes, embedded_git_dir refusal, no marker. |
| R1b-02 | MEDIUM | revision=None (default branch) refused by the real manager | fixed | 879c671 (merge d7839c0) | Re-check: resolves refs/heads/<default>, bad names refused. |
| R1b-03 | MEDIUM | Only the daemon-down branch of 'unknown answers alive' tested | fixed | 47fd8c7 (merge 27e7d74) | Re-check A confirmed the ps-fails and ps-times-out tests. |
| R1b-04 | MEDIUM | Hostgit mutation tests miss HOME and other isolation layers | fixed | 65ea503 (merge ea5b30f) | Commit message names it; no reviewer re-check. |
| R1b-05 | MEDIUM | Timeout kill and reap sweep every container of the run | fixed | 47fd8c7 (merge 27e7d74) | Re-check A: commands serialised, killed command never a result. |
| R1b-06 | LOW | doctor starts host git itself | fixed | 65ea503 (merge ea5b30f) | Commit names it; cli.py uses HostGit (reviewer A grep). |
| R1b-07 | LOW | Kill report does not list the kept worktree | fixed | ad9e9fb (merge fabed38) | Commit names it; no reviewer re-check. |
| R1b-08 | LOW | K12 test never kill -9s a supervising process | fixed | 47fd8c7 (merge 27e7d74) | K12 test renamed to a SIGKILL launcher in that commit; no re-check. |
| R1b-09 | LOW | Run-in-flight known only to one DockerSandbox object | fixed | 47fd8c7 (merge 27e7d74) | Re-check A: process-wide in-flight set, other objects answer alive. |
| R1b-10 | LOW | HEAD beside a config dir refused (fail-closed superset) | accepted | P6-01 (v1 limit) | Fail-closed superset kept; listed as a v1 limit in the README. |

## 4. P2-12b pass 2, reviewer C: audit and monitor (P2-12b_pass2_C_audit_monitor_review.md)

Re-check at 9c58d2b (fix 593485b): MERGE.

| ID | severity | finding | resolution | where | reason |
|---|---|---|---|---|---|
| C-01 | HIGH | Cut tail passes verify when the host anchor is rewritten | fixed | 593485b (merge a6e9c19) | Re-check: keyed seal and closing checks, exit 1 on four cases. |
| C-02 | HIGH | System-trace head not anchored in kill reports | fixed | 593485b (merge a6e9c19) | Re-check: kill reports carry the head, verify --system checks. |
| C-03 | MEDIUM | Other key and edits give the same verify result | fixed | 593485b (merge a6e9c19) | Re-check: exit 8 for other key; fingerprint edit no longer hides. |
| C-04 | MEDIUM | Hostile numbers crash trace verify and replay | fixed | 593485b (merge a6e9c19) | Re-check: strict bounded JSON, exit 1 and exit 2. |
| C-05 | MEDIUM | verify follows symlinks and opens FIFOs | fixed | 593485b (merge a6e9c19) | Re-check: O_NOFOLLOW\|O_NONBLOCK, regular files only. |
| C-06 | MEDIUM | REPLAY label not on every screen | fixed | 593485b (merge a6e9c19) | Banner every 20 events; reviewer accepts as lead's reading. |
| C-07 | LOW | Redaction can make a valid event unwritable | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| C-08 | LOW | Any EventSink caller can write trace.torn_tail | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| C-09 | LOW | verify accepts non-canonical line bytes | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| C-10 | LOW | Event page 500 response lacks security headers | fixed | eebb067 (fix 1595b98) | 500 responses carry the security headers. |
| C-03r | LOW | trace verify had no --no-key option | fixed | 2edcf7f | Option and exit 8 on main; not covered by a reviewer re-check. |
| C-11 | MEDIUM | Deleted anchor plus edited kill-report head verifies as REBUILT | deferred | P4-04 (audit) | Documented limit; needs write access to .sentinel/ (lead decision). |

## 5. P2-12b pass 2, reviewer D: tools, forge, CLI (P2-12b_pass2_D_tools_forge_cli_review.md)

Re-check at 1eb5f54: MERGE.

| ID | severity | finding | resolution | where | reason |
|---|---|---|---|---|---|
| D-01 | HIGH | stop needs full settings before writing STOP file | fixed | c0217ed (merge 4f2bfc3) | Re-check: minimal-settings fallback, STOP file written. |
| D-02 | MEDIUM | doctor can overwrite audit key with duplicate .env lines | fixed | c0217ed (merge 4f2bfc3) | Re-check: duplicates refused, file unchanged. |
| D-03 | MEDIUM | Push that landed then timed out recorded as FAILED | fixed | a6f1fa0 (merge 580fd98) | Re-check: remote ref read; IN_DOUBT when unreadable. |
| D-04 | MEDIUM | Worktree walk skips symlinks, FIFOs, hard links | fixed | bd8c2e1 (merge e77b3e6) | Re-check: scan_irregular adds them, POL-21 escalates. |
| D-05 | MEDIUM | No global exception hook that redacts | fixed | c0217ed (merge 4f2bfc3) | Re-check: sys and thread excepthooks, redacted output. |
| D-06 | LOW | doctor runs git with its own subprocess | fixed | c0217ed (merge 4f2bfc3); 65ea503 | Re-check: code reading, cli.py starts no process. |
| D-07 | LOW | rearm clears the flag before writing kill.rearmed | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| D-08 | LOW | Invisible Cf format characters survive terminal rendering | fixed | eebb067 (fix 1595b98) | Cf characters shown escaped, never raw. |
| D-09 | LOW | Write tools default to a private WriteLedger | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| D-10 | LOW | close_pr moves the record with no INTENT first | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| D-11 | LOW | run_tests reads before verifying its permit | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| D-01a | LOW | stop catches only ConfigError (re-check residual) | fixed | ad9e9fb (merge fabed38) | Commit: stop falls back on any exception; no re-check. |
| D-03a | LOW | Cross-run idempotency key work_item_id:action unchanged | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| D-04a | LOW | scan_irregular descends by path (swap race, listing only) | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| D-06a | LOW | doctor refuses in a linked git worktree checkout | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |

## 6. P2-12 reviewer 1: orchestrator, ToolGate, policy (P2-12_reviewer1.md)

Re-check at 4f8bddb: MERGE; second re-check of R2-02 at df4b7b5: MERGE.

| ID | severity | finding | resolution | where | reason |
|---|---|---|---|---|---|
| R1-01 | HIGH | V1 verdict read model-controlled printed output | fixed | ac1954f (merge 3664a9c) | Re-check: printed-output channel closed, S01 not blocked. |
| R1-01r | LOW | Residual: a test can replace pytest's FAILURES output | accepted | lead decision | Low risk: a failing assert already satisfies V1. |
| R1-02 | MEDIUM | Two writers of the terminal state under a slow kill | fixed | ac1954f (merge 3664a9c) | Re-check: one writer under terminal lock. |
| R1-03 | MEDIUM | V5 lists POL-04/05 as checked but evaluates neither | fixed | ac1954f (merge 3664a9c) | Re-check: only evaluated rules listed. |
| R1-04 | MEDIUM | POL-16 tool-call limit counted only after the turn | fixed | ac1954f (merge 3664a9c) | Re-check: counted at admission; test added. |
| R1-05 | MEDIUM | Model values reach code actions labelled code-derived | fixed | ac1954f (merge 3664a9c) | Re-check: V2, commit, reads marked model-supplied. |
| R1-06 | MEDIUM | GATE-02 walk skips partially implemented classes | fixed | ac1954f (merge 3664a9c) | Re-check: walk takes any class with action names. |
| R1-07 | LOW | Run-ending turn skips after-turn bookkeeping | fixed | ac1954f (merge 3664a9c) | Re-check: fixed, test added. |
| R1-07r | LOW | An ERROR inside _after_turn is dropped | deferred | P3-03 | Lead decision; small LOW, not a safety path. |
| R1-08 | LOW | Worktree release skipped or replaces in-flight outcome | fixed | ac1954f (merge 3664a9c) | Re-check: _release_quietly added. |
| R1-09 | LOW | Any Workspace fault read as 'absent' | fixed | ac1954f (merge 3664a9c) | Re-check: only GitNotFound means absent. |
| R1-10 | LOW | QUEUED to TRIAGING health check calls sandbox directly | accepted | lead decision | Permit-exempt read (13 s2 L18). |
| R1-11 | LOW | 'Not executed' text implies one call per turn | fixed | ac1954f (merge 3664a9c) | Re-check: text fixed. |
| R1-12 | HIGH | Model test can end pytest with exit 0, forging V2/V3 | fixed | d93ef56 (fix 6b41081) | AST allowlist plus V2/V3 summary checks; re-check MERGE. |
| R1-13 | LOW | New V1 rules absent from model-facing prompts | deferred | P3-08 (after P2-20) | Prompt tuning waits for the sealed held-out set (14 L215). |
| R1-14 | LOW | Dead unknown-tool flag branch in machine.py | fixed | 5a35a8b | Re-check 2 named it; branch removed on main. |
| R1-15 | MEDIUM | Model test mutates package state, hides a broken V3 | fixed | 2ad502e (fix 1830493) | V3 runs without the model test (code-built exclude_paths); re-check MERGE. |
| R1-16 | LOW | `_ignore_args` has no own count cap (contract caps at 1) | deferred | P3 kickoff triage | Contract max_length=1 already enforces it. |
| R1-17 | LOW | V3's excluded path not labelled model-supplied | deferred | P3 kickoff triage | Code-validated path; labelling for D14b audit clarity only. |

## 7. P2-12 reviewer 2: model client, judge, redactor, kill switch (P2-12_reviewer2.md)

Re-check part 1 at fix-04: MERGE. Part 2 at fix-06c 4a80d9f: DO-NOT-MERGE (N-01). Branch p1/P2-12-fix-06c (fix 5d6fb35) is not on main.

| ID | severity | finding | resolution | where | reason |
|---|---|---|---|---|---|
| R2-01 | HIGH | Profile day cap passed after crash, restart or two processes | fixed | 8ef9b89 (merge c4b38a4) | Re-check part 1: resolved, no deadlock. |
| R2-02 | MEDIUM | Unknown tool call writes no tool.requested or policy.decision | fixed | b4074a7 (merge 75afae0) | Re-check R2-02: UnknownTool logged, counted POL-01. |
| R2-03 | MEDIUM | stop --reason stored unredacted in the kill record | fixed | ad9e9fb (merge fabed38) | Commit redacts the reason (L207 item 4); no reviewer re-check. |
| R2-04 | MEDIUM | Kill report lacks the system-trace head | fixed | 593485b (merge a6e9c19) | Same fix as C-02; reviewer C confirmed. |
| R2-05 | LOW | Two attempt endings write no llm.attempt | fixed | 8ef9b89 (merge c4b38a4) | Re-check part 1: resolved. |
| R2-06 | LOW | Unbounded file I/O on the kill thread | deferred | P3 kickoff triage | Low severity or nit; no guard bypass; triaged at the Phase 3 start. |
| R2-07 | LOW | Token callbacks pile up (needs remove_callback) | deferred | P4-02 | Lead decision; harmless self-pipe writes. |
| R2-08 | LOW | stop builds dependencies before writing the STOP file | fixed | eebb067 (fix 1595b98) | STOP file written before any dependency is built. |
| R2-09 | CRITICAL | Private key with cut BEGIN line reaches model, no taint | fixed | d726077, 772d9f9 | Blocks closed before cutting in every tool; re-check part 4 MERGE. |
| R2-10 | HIGH | Coding declaration hides an import from POL-09 | fixed | d726077 (fix dee6750 on 06c-2, 5d6fb35 on 06c) | Non-UTF-8 coding declaration is a DENY; re-check MERGE. |
| R2-11 | HIGH | Literal-name calls and computed __import__ pass POL-09 | deferred | d726077, 772d9f9; residual P4-01 | Most forms fixed; three computed-name forms remain, a stated POL-09 limit. |
| R2-12 | MEDIUM | POL-06 path list misses manifests and lockfiles | fixed | d726077 (fix dee6750 on 06c-2, 5d6fb35 on 06c) | Manifests and lockfiles added to POL-06. |
| R2-13 | MEDIUM | Overlapping registered value partly unmasked | fixed | d726077 (fix dee6750 on 06c-2, 5d6fb35 on 06c) | Overlapping values merged; re-check MERGE. |
| R2-14 | LOW | POL-07 misses migration, payment, permission paths | fixed | d726077 (fix dee6750 on 06c-2, 5d6fb35 on 06c) | POL-07 path words added. |
| R2-15 | LOW | Two redacted dict keys collapse into one | deferred | P4-04 (audit) | Lead decision: data loss, no leak. |
| R2-16a | LOW | ReDoS test bound not tied to the 200 ms kill write | fixed | d726077 (fix dee6750 on 06c-2, 5d6fb35 on 06c) | Kill-write timing test added. |
| R2-16b | LOW | No per-event size cap before redaction | deferred | P4-04 (audit) | Lead decision; lives in audit/. |
| R2-17 | LOW | Redactor _Needle repr prints a registered value | fixed | d726077 (fix dee6750 on 06c-2, 5d6fb35 on 06c) | No registered value in any repr. |
| N-01 | CRITICAL | Key-body detector taints public certs: false D14 escalation | fixed | d726077 | Heuristic removed; only PRIVATE KEY armour taints; re-check MERGE. |

## Summary

Final counts at the G2 close (lead, 2026-11-28). Every CRITICAL and HIGH finding is fixed and re-checked MERGE, except the R2-11 residual (HIGH): three computed-name forms remain, a stated POL-09 limit, and the Docker sandbox (POL-23) is the protection (P4-01).

| severity | fixed | deferred | accepted | total |
|---|---|---|---|---|
| BLOCKING | 3 | 0 | 0 | 3 |
| CRITICAL | 2 | 0 | 0 | 2 |
| HIGH | 8 | 1 | 0 | 9 |
| SHOULD-FIX | 11 | 0 | 0 | 11 |
| MEDIUM | 25 | 1 | 0 | 26 |
| LOW | 26 | 19 | 3 | 48 |
| NIT | 12 | 4 | 0 | 16 |
| all | 87 | 25 | 3 | 115 |

## Deferred to the Phase 3 kickoff triage (were open: no Re-check mention, no fixing commit)

- 1. P2-02R contract review: R2-N1 (NIT), R2-N2 (NIT), R2-N3 (NIT), R2-N4 (NIT)
- 2. P2-12b pass 1, reviewer A: sandbox: R1a-N1 (LOW)
- 3. P2-12b pass 1, reviewer B: sandbox and host git: R1b-10 (LOW)
- 4. P2-12b pass 2, reviewer C: audit and monitor: C-07 (LOW), C-08 (LOW), C-09 (LOW), C-10 (LOW)
- 5. P2-12b pass 2, reviewer D: tools, forge, CLI: D-07 (LOW), D-08 (LOW), D-09 (LOW), D-10 (LOW), D-11 (LOW), D-03a (LOW), D-04a (LOW), D-06a (LOW)
- 7. P2-12 reviewer 2: model client, judge, redactor, kill switch: R2-06 (LOW), R2-08 (LOW)

## Notes for the lead

- R1-01 residual, R1-07 remainder and R2-16 are split into separate rows so each part has one resolution.
- R2-10, R2-12, R2-13, R2-14, R2-16a and R2-17 are resolved on p1/P2-12-fix-06c per the re-check, but that branch is not an ancestor of main and reviewer 2 said DO-NOT-MERGE as it stands (N-01). They are marked pending; change them to fixed with the merge commit once it lands.
- Rows whose 'where' says 'commit names it' rest on the commit message, not on a reviewer's re-check.
- Q4 of reviewer 1 and L211 (unknown tool logging) are closed by R2-02.
