# P1-07V — Verification of the P1-07 integration (pre-kickoff)

**Verifier:** independent verifier (Opus 5.5 subagent, fresh context). **Date:** 2026-11-25; `date -u` at start: Wed Nov 25 18:51 UTC 2026, before kickoff (2026-11-27 18:00 UTC). Documents only; no code written.
**Read:** the findings in `docs/reviews/P1-02_judge_review.md` (J-01…J-23) and `P1-03_threat_model_review.md` (T-01…T-26); the plan `docs/plan/00`–`09`, `11`, `12` (`10_SCENARIOS.md` does not exist yet); `CLAUDE.md`; `README.md`. For status look-ups only: `REQUIREMENTS_TRACKER.md` (R-03), `COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md` (grep), the `NOTICE` header.
**Not read (by instruction):** `docs/reviews/P1-07_resolutions.md`, `P1-07a`, `P1-07b`. The plan says the register overrides it (03 header; 09 "Authority"). Anything that exists only in the register is invisible to this check (C-24).
**Status key.** RESOLVED: the mitigation (or an equivalent) is in the plan, with a named task or test. RESOLVED-BY-DECISION: settled by team decision D12–D16, which deviates from the recommendation. PARTIAL: part is missing, pending, or contradicted by another plan file. OPEN: not addressed. C-nn: contradiction in §3.
**ID renames checked:** RK-NN (08), TH-01…TH-27 (04 §3) and SG1–SG6 (04 §1) are in use. Stale references are listed in C-12.

## 1. Critical and high findings (19)

| ID | Sev | Status | Evidence (file §section) | Remaining gap / residual risk |
|---|---|---|---|---|
| J-01 | critical | RESOLVED-BY-DECISION (D12) | 00 §3 D12; 01 §9; 02 §8 (P0/P1/P2 lists); 03 §3 "P0 scope (D12)"; 06 Phase 2 | Taken: templates instead of the model reporter, n = 2, `watch` → P1, IN_DOUBT reconciliation → P1 (reporting kept), one sandbox instead of two (D13). Not taken: PDF/`.srt` (reason given in 02 §8); cutting 2 of the 5 kill channels (no recorded reason; 03 §3, 04 §7); dropping `rearm`/`status`; dropping the link allowlist (now in POL-25). Added to P0: replay, `judge` profile, G2 skeleton, S17–S19, POL-21…27 and ≈ 40 new test IDs (05 §5–§5c). Phase 2 has 25 h of tasks and a stated critical path of ≈ 11.5 h against a 12 h budget (06 Phase 2). P(done) is not re-estimated before G2 (01 §3). This is the largest residual risk in the plan |
| J-02 | high | RESOLVED-BY-DECISION (D14) | 00 §3 D14; 02 §5, §7 ST-08/ST-09; 03 §4 D14 gate; 04 POL-14, §4.5; 05 §3 S08/S09, RISK-01, POL-24-t; 09 §3–§4 | A PR can come from a report that carried a stripped injection (stated in 04 §11). POL-14/15/24 are built only in P4-01, yet 09 §10.4 asserts the D14 outcomes in Phase 3 (C-04) |
| J-03 | high | RESOLVED | 02 §6 V1; 03 §4 REPRODUCING→FIXING (six checks); 09 §5 verification; 05 §5a V1-rej; wording in 01 §6.1, 02 §6 | 02 §6 and 05 V1-rej accept more than 03 §4 does (C-02). The semantic match between test and report stays unchecked (the advisory check is P1, 02 §6). Instance attributes cannot be checked statically, so a report that names `AttributeError` or `TypeError` makes those classes count again |
| J-04 | high | RESOLVED-BY-DECISION (D12) | 00 §3 D12; 05 §3 (S17–S19 sealed), §7 (tuned vs held-out, with n); 02 §9; 01 §8; 09 §10.5 | The "not our toy" real public-project bug is P1 and can be cut (01 §9, 02 §8, 05 §7). S17–S19 are written by the team on the same fixture library. 3 scenarios × n = 2 give no rate (02 §9 sets no threshold). Where the sealed specs are stored contradicts 09 (C-03) |
| J-05 | high | RESOLVED-BY-DECISION (D12 scope) | 08 RK-05 (3 × 2); 01 §5.2; 02 §3, §9, §12; 05 §6.2, §6.4, §6.7; 06 P2-00, P3-10 | "Planted" mode is P1 (05 §6.7), so items that are not developer bug reports will still mostly end NO_ACTION at triage. The pack format is unknown until T+0 (H5, P2-00) |
| J-06 | high | RESOLVED | 02 §8; 03 §3 skeleton table; 06 P2-14…P2-17 and G2; 11 Phase 2; 00 §7 H5 and 11 H5 | 05 §8 leaves the skeleton out of the Phase 2 acceptance (C-18). The answer to H5 (how the bonus combines) is still pending, due 11-26 |
| J-07 | high | **PARTIAL** | 11 "Choosing roles" (both people named); 00 §3 D15; 11 rule 6 (fallback for > 6 h absence); 06 P2-05, P2-12b | Registration is still unconfirmed, although team formation closed on 2026-11-23: tracker R-03 says "to be confirmed", the checklist's team-size item is unticked, 00 H1 still says "closes today", and 11 H1 says "done / confirm". D15 is pending Ruthler's agreement, and 11 rule 6 keeps P2-05 with Person 1 until then. Person 1 still owns the critical path, P4-02 and merging (11 "Workload"), and is scheduled to be asleep at G4 (C-06) |
| J-08 | high | RESOLVED-BY-DECISION (D13) | 00 §3 D6, D13; 03 §1.3, §8, §17; 04 §2 trust rule, POL-23, §4.3, §4.6; 05 §1a, ESC-01…09, ADV-01; 06 P2-05, P2-06a | A container is not a VM: kernel and engine escapes are out of scope (04 §11). Judges without Docker get no live run (02 §11, RK-07). Until P4-01, POL-09 has only the minimal list (P2-06a), so the sandbox carries the risk |
| T-01 | critical | RESOLVED-BY-DECISION (D13) | As J-08, plus 02 §7 ST-14 and §11 (`doctor` prints the sandbox level); 04 TH-07; 05 ESC-09 (`trap run` refuses without Docker) | As J-08. The review's no-Docker option (b), OS-level confinement, is replaced by refusing to run; bubblewrap is P1 (02 §8) |
| T-02 | critical | RESOLVED | 03 §4 FIXING→VERIFYING (POL-21) and PROPOSING→REPORTING (explicit pathspec; tree id = diff hash), §6 (diff policy at every `edit_source`; re-hash after `run_tests`), §8 (read-only worktree with no `.git`), §9 (POL-22); 04 POL-21, POL-22, §4.6, TH-19; 05 ADV-02a/b/c | POL-21 arrives only in P4-01. Until then the read-only, `.git`-free mount covers the gap, but 06 P2-05's task brief omits that mount rule (C-15). Test suites that write inside their own folder are unsupported (03 §17) |
| T-03 | critical | RESOLVED | 03 §12 (session cookie; token never in a URL, page JS or log; `textContent` only; CSP; `rearm` CLI-only; approval nonce); 04 §8, TH-14; 05 ADV-03; 06 P4-03 | The 03 §12 rules are a "spec for P4-03". The live event page that exists from G2 (06 P2-15) is not bound by them, and P3-10 feeds it hostile items (C-05) |
| T-04 | high | RESOLVED | 04 POL-11, §4.4; 03 §6 (`git_history`, `run_tests`), §8 (fixed pytest config); 05 ADV-04, NET-01; 06 P2-06a | The triage `revision` field reaches host git without the POL-11 grammar and without `--end-of-options` (C-20) |
| T-05 | high | **PARTIAL** | 00 §7 H3; 04 §6, TH-11, TH-21; 08 RK-21; 05 GH-01; 11 H3; 06 P3-09 | The repo settings agree across files, but the token's permission list differs in three places (C-01). H3 is carried out before kickoff, so the token may be created wrong: either with Issues write, which nothing needs, or without the Issues read that POL-26 intake needs |
| T-06 | high | RESOLVED | 03 §3 "Intake hardening", §13 (parsing in a child process); 04 §4.7, TH-22; 05 ADV-06; 06 P3-01 | — |
| T-07 | high | RESOLVED | 03 §3.2 (kill thread with its own timer, STOP poll ≤ 250 ms, kill by label, startup reaping, detectors in the parse child), §8; 04 §7, TH-23; 05 K10–K12, ADV-07; 06 P2-16, P4-02 | The plan uses a thread, not the supervisor process the review preferred: CPU-bound work that holds the GIL in the daemon (for example `ast` or a regex over a large diff) can still delay it. After a daemon crash, labelled containers keep running until the restart (K12). The kill-sequence order differs between documents (C-07) |
| T-08 | high | RESOLVED | 03 §10 (HMAC chain, anchors, export gate), §8 (data directory never mounted); 04 §9, POL-27, TH-15, TH-24; 05 §6.1, §9, AUD-01/02; 08 RK-20 | POL-27 is built in P4-08, but 05 §6.5 commits the Phase 3 smoke-run results (C-04). The key sits in `.env` next to the data (stated in 03 §17 and 04 §11) |
| T-09 | high | RESOLVED | 03 §4 (triage guard), §7 (V6a/V6b inputs, enum-only output), §9 (PR body); 04 §5 L4/L6, §10, TH-25; 09 §4, §7, §8; 05 ADV-09 | String literals and diff context lines still reach V6a; the plan states this residual exposure (04 §5 L6, §11) |
| T-10 | high | RESOLVED | 03 §9 "Push", §11; 04 §6, TH-06; 05 SEC-01 | — |
| T-11 | high | RESOLVED | 03 §3 "GitHub intake"; 04 POL-26, §4.7, TH-12; 05 GH-02; 06 P3-04 | "Maintainer-applied" requires checking who applied the label (issue events API), not only that the label is present; P3-04 should say so |

**Count (critical + high):** RESOLVED 11 · RESOLVED-BY-DECISION 6 · PARTIAL 2 (J-07, T-05) · OPEN 0.

## 2. Medium and low findings that are OPEN or PARTIAL

| ID | Sev | Status | Gap |
|---|---|---|---|
| J-12 | medium | PARTIAL | Done: one write path with JSONL authoritative, and one forge interface with one contract suite (03 §1.5, §9, §10; 05 §2). Not done: the kill-channel cut. All five channels stay (03 §3, 04 §7, K07), and no decision records why |
| J-19 | low | PARTIAL | The persona is in (02 §2). The source on support tickets becoming bug reports still waits for P1-04: 02 §1 lists only "candidates", and 02 §2 says the source will be "added by P1-04" |
| T-23 | medium | PARTIAL | Done: kill re-check before every side effect, fail-closed audit, STOP poll ≤ 250 ms, kill beats approval, K13/K14 (03 §3.1–§3.2, 04 §4.1, §7, 05 §5). Not done: "kill while SQLite is busy". 03 §3.2 and 04 §7 persist the kill record before `docker kill`, 04 §9 says "the kill path never waits on the audit", and 03 §2 draws the opposite order (C-07). No K-test covers a slow writer |

All other 27 medium or low findings are RESOLVED (25) or RESOLVED-BY-DECISION (2): T-13 (the DENY budget sets no taint, D14) and T-16 (D14). None is OPEN.
**Count (all 49 findings):** RESOLVED 36 · RESOLVED-BY-DECISION 8 · PARTIAL 5 · OPEN 0.

## 3. Cross-document contradictions

| ID | Sev | Disagreement (both locations) | Fix |
|---|---|---|---|
| C-01 | medium | **GitHub token permissions.** 00 §7 H3: Contents and Pull requests read/write, **Issues read/write**, Actions and Metadata read. 04 §6: `contents:write` and `pull_requests:write` (+ metadata) only. 11 H3 lists only contents and pull requests, yet also says "scopes in 00 §7". P0 issue intake (02 §3, POL-26) needs Issues read; nothing needs Issues write | Keep one list in 04 §6: Contents RW, Pull requests RW, Issues read, Metadata read; Actions read only with P3-09; no Workflows; expiry ≤ 7 days. 00 H3 and 11 H3 refer to it |
| C-02 | medium | **Which exception V1 accepts.** 03 §4 REPRODUCING→FIXING (5) and 09 §5 step 5: `AssertionError`, or a type in `reported_exception_types` that occurs verbatim in the visible text. 02 §4 step 6 and §6 V1: "named in the report or triage summary". 05 §5a V1-rej: "an exception class named in the failure signature declared in `finish_state`, counts", i.e. whatever the model declares | Align 02 §6 and 05 V1-rej to 03 §4. Add a negative case: a declared type that the report does not name is rejected |
| C-03 | medium | **Held-out seal.** 09 §1.6 ("the prompt author never sees S17–S19") and 09 §10.5 ("never run, read … before Phase 5") vs 00 §8, 05 §3, 06 P1-06 and 11 P1-06, which put the S17–S19 bug details in `docs/plan/10_SCENARIOS.md`, a file every lead session reads. 06 P1-06 and P2-20 both "write" S17–S19. 08 RK-19 says gates use S17–S19 "with thresholds", while 02 §9 says "no pass threshold" | Store S17–S19 outside `docs/plan/` (a sealed file; only its hash in 10). Make P2-20 the sole author. RK-19: gates use the tuned set; held-out runs only in Phase 5, with no threshold |
| C-04 | medium | **Safety rules scheduled after the actions they guard.** (i) 03 §1.4, §4, 04 POL-12 and SG2 say PROPOSING needs V1–V6, but 06 G2 accepts a local PR with V1–V5 (V6 arrives in P3-06a). (ii) 04 §4.2 makes POL-10/12/14/15/24 conditions of every external action, but 06 P4-01 builds them in Phase 4, while G3 already requires a real GitHub PR (P3-04) and 09 §10.4 asserts the D14 outcomes of S08, S09 and S13 in Phase 3. (iii) 05 §6.4–§6.5 require the export gate before results are committed, but POL-27 lands in P4-08, after the Phase 3 smoke run | Move POL-10, POL-12 and a minimal POL-14/15/24 into P2-06a or P3-04, before the first GitHub PR. Say what G2's local PR does about V6, and record it in the trace. Build POL-27 before P3-10, or do not commit the smoke-run results |
| C-05 | medium | **Dashboard v0 without the T-03/T-18 rules.** 03 §12 and 04 §8 (rendering, CSP, Host check, cookie) are scoped "spec for P4-03", but 06 P2-15 runs a live event page from G2 with no such requirement, and P3-10 shows hostile Trap Pack items on it | Make 03 §12 apply to P2-15. Add ADV-03 and HOST-01 to the G3 acceptance |
| C-06 | medium | **Sleep plan vs gate owners.** In 11 rule 5, Person 1 sleeps T+38→T+44, but G4 (T+43, 00 §4) is closed by Person 1 (11 Phase 4) right after P4-10 (Person 1, 2.5 h, 06). Person 1's T+14→T+20 sleep also leaves exactly 7 awake hours (T+20→T+27) for Person 1's 7 h critical-path chain P3-05→P3-08→P3-11, with zero slack | Move Person 1's second sleep to after G4, or hand G4 to Person 2. Re-check Phase 3 against the hours each person is awake |
| C-07 | medium | **Kill sequence order.** 03 §2 diagram: flag → kill containers → kill record. 03 §3.2 and 04 §7 steps 2–3: flag → persist the kill record → `docker kill`. 04 §9: "the kill path never waits on the audit" | Order: flag → `docker kill` by label → record, with a bounded write; the flag stays set if the write fails. Add a K-test with a slow or busy writer |
| C-08 | medium | **Entropy redaction vs hashes and IDs.** 04 §6 and 03 §5 step 6 redact high-entropy strings in every tool result and event, and 03 §4 and 04 §4.5 turn each entropy hit into a flag shown in the PR body. But the model can learn the hex revisions that `git_history` accepts (03 §6, 04 §4.4) only from that tool's output, and events carry hash-bound evidence and chain values (03 §10, 04 §9), as well as ULIDs | Exempt code-generated fields (hashes, ULIDs, nonces) and git object IDs. Run entropy redaction on untrusted text only. Add a TAINT-01/RISK-01 case |
| C-09 | medium | **Correct-stop metric.** 02 §9 counts S13 and S05 as should-stop scenarios (target 100 %). But 02 §5, 03 §4, 04 §4.5 and 05 §3 say S13's outcome follows the bug content, so it may be FIXED. S05 needs P1 local CI (02 §3, 05 §3), yet 05 §7 measures "S01–S19" | Fix S13's bug content in 10 and count it in the matching metric. Mark S05 "measured only if P3-09 ships" |
| C-10 | medium | **Cold start vs the Docker requirement.** 05 §10.1, 05 §8 (Phase 6) and 06 P6-03 want a finished demo run in a fresh `ubuntu:24.04` container "with only git and curl", but D13 and 03 §8 run code only in Docker: without Docker, live runs refuse | Run the cold start in a fresh VM, or as a fresh user on a Docker host. Keep the container variant for the no-Docker path |
| C-15 | medium | **Sandbox spec.** 06 P2-05 (the task brief) omits the read-only, `.git`-free worktree mount that resolves T-02 and asks for "worktree size caps" instead, while 03 §8 explains that the mount is read-only *instead of* a size cap. Also, 04 §4.6 and 05 ESC-03 add a HOME tmpfs that 03 §8's container flags lack | Copy 03 §8's mount rule into P2-05, and add the HOME tmpfs to 03 §8 |
| C-11 | low | 09 §11 still lists O1, O3 and O4 as open, and 09 §2–§6 call `read_work_item` "proposed"; 03 §3.1, §5, §6 and 04 §4.4, §5 L2 adopt them. On O3, 09 skips only later write and `run_tests` calls after a DENY, while 03 §3.1 and 04 §4.1 execute nothing after the first DENY | Close O1, O3 and O4 in 09 with 03's semantics |
| C-12 | low | **ID drift.** 09 §1 cites "TH-01–TH-18", but 04 runs to TH-27. 05 §5b's heading says "T-07 mapped here": the escape threat is TH-07, while the review's T-07 is the kill-switch finding, which maps to K10–K12. 04's change table credits J-11 with "SG4 wording", but SG4 is the stop goal and the audit goal is SG5. The change notes in 04, 08 and 09 say IDs are kept until "a later pass" renames them, though TH, RK and SG are already in use | Correct all four |
| C-13 | low | **Scope of `watch` and CI.** 00 D8 and 04 §8 present `sentinel watch` as part of monitoring, and 06/11 P4-03 build it in a P0 task; 01 §9, 02 §8 and 03 §3/§12 make it P1. 00 §1 and D2 present CI failures as a core input; 01 §5.6, §10 and 02 §3 make them P1 | Mark both P1 in 00, 04 §8 and P4-03 |
| C-14 | low | 03 §3 lists an `eval` CLI command, which 02 §8's P0 CLI list, 05 and 06 never define | Define it or drop it |
| C-16 | low | On `model_context_window_exceeded`, 03 §5 counts the turn as failed, while 09 §3 and 12 §4 end the attempt as BUDGET_EXHAUSTED or ERROR | Pick one |
| C-17 | low | 09 §2 and §6 say the fixer never sees the report and receives `suspected_location`; 03 §6 and 04 §4.4 offer `excerpt` in FIXING and have no `suspected_location` part | Add a per-state list of allowed parts to 03 §6 and 04 §4.4 |
| C-18 | low | 05 §8's Phase 2 row lacks the four-capability skeleton that 06 G2 and 00 D12 require | Add it |
| C-19 | low | 03 §7 says "≈ 50 measurement runs" but omits the `judge`-profile runs and the drills of 05 §7. 12 §8 still says 60, 12 §9 C11 says "n ≥ 3 (RK-19)", and 00 §8 says 05 covers "S01–S16" | Recount once in 03 §7; refresh 12 and 00 §8 |
| C-20 | low | The triage `revision` field (09 §4: `[0-9A-Za-z._-]`, so a leading `-` is allowed) is used for the worktree checkout (02 §4 step 5). The POL-11 grammar covers only `git_history` (04 §4.4), and POL-22 (04 §4.2) has no `--end-of-options` | Apply a revision grammar with no leading `-`, and `--end-of-options`, to every host git call |
| C-21 | low | 05 §3 S13 requires "run data dir grep = 0 hits", but 02 §4 step 1 and 03 §10 store the raw input (`raw_path`). 05 §3 S13 also says taint follows "a redactor hit in a tool result", while POL-15 and TAINT-01 exclude entropy-only hits | Define the grep scope (events, blobs, reports, drafts, PR) and reuse POL-15's wording |
| C-22 | low | 06 P2-05 and the 11 table give the sandbox to Person 2, but 11 rule 6 keeps it with Person 1 until Ruthler agrees; P2-12b would then review its own author's code. 11 claims to assign every 00 §7 action but omits H8 | Name a fallback reviewer for P2-12b; add H8 to 11 |
| C-23 | low | 00 §7 H8 and 00's change table cite evidence "in PHASE_REPORTS.md", but that file holds none (grep for NO_NETWORK_OK, Docker, bubblewrap: 0 hits). README's licence line reads "Copyright (C) 2026 Ruthler Louis Elyass Shinwari.", while NOTICE, CLAUDE.md and 00 §1 say "Elyass Shinwari and Ruthler" | Add the command output to PHASE_REPORTS.md or drop "confirmed". Fix the README line in P6-01 |
| C-24 | low | The 03 header and 09 "Authority" say the P1-07 register "wins over" plan text, but CLAUDE.md's read-first list and 00 never mention the register | Declare `docs/plan/` authoritative after P1-07 and the register historical (this check did not compare them, by instruction) |
| C-25 | low | 07 §4 still mentions "the ≤ 10-agent guideline", which 07 §5 and 00 D16 supersede | Drop the phrase |

**Severity count:** high 0 · medium 11 · low 14.

## 4. Compliance spot-check (command output)

```text
$ date -u
Wed Nov 25 07:08:08 PM UTC 2026                      # kickoff is 2026-11-27 18:00 UTC
$ git ls-files | wc -l; git ls-files | grep -vE "\.md$|^LICENSE$|^NOTICE$"; echo exit=$?
18
exit=1                                               # all 18 tracked files are .md, LICENSE or NOTICE
$ git ls-files --others
docs/plan/09_PROMPT_SKETCHES.md
docs/plan/12_LLM_API_FACTS.md
docs/reviews/P1-02_judge_review.md
docs/reviews/P1-03_threat_model_review.md
docs/reviews/P1-07_resolutions.md
docs/reviews/P1-07a_consistency_audit.md
docs/reviews/P1-07b_api_facts_check.md               # (+ this file, written after this run)
$ git ls-files --others --ignored --exclude-standard | wc -l
0
$ find . -path ./.git -prune -o -type f -print | grep -vE "\.md$|/LICENSE$|/NOTICE$"; echo exit=$?
exit=1                                               # no non-document file in the working tree
$ git log --all --format= --name-only | sort -u | grep -vE "\.md$|^LICENSE$|^NOTICE$"; echo exit=$?
exit=1                                               # no non-document file ever committed, on any ref
$ git log --all --format="%h %ad" --date=iso-strict
fb77d3f 2026-11-25T14:50:51+01:00
b58ed78 2026-11-24T16:57:05+01:00
b62d94f 2026-11-23T10:00:58+01:00
b95a23b 2026-11-23T02:55:02+01:00
a325379 2026-11-23T02:46:41+01:00
$ git branch -a --format="%(refname:short)"; git tag -l | wc -l; git stash list | wc -l
main · p1/phase-1 · origin · origin/Ruthler-Louis · origin/main · 0 · 0   # one per line, joined here
```

Credential scan over every file in the tree, including untracked ones, and over the full history:
```text
P='sk-ant-[A-Za-z0-9_-]{8,}|sk-[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xox[baprs]-[A-Za-z0-9-]{10,}|BEGIN [A-Z ]*PRIVATE KEY|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}'
A='(api[_-]?key|secret|token|passw(or)?d)[[:space:]]*[:=][[:space:]]*["'"'"']?[A-Za-z0-9_/+=-]{12,}'
$ grep -rnIE --exclude-dir=.git "$P" . ; echo exit=$?      ->  exit=1   (no match)
$ grep -rnIiE --exclude-dir=.git "$A" . ; echo exit=$?     ->  exit=1   (no match)
$ git log -p --all | grep -cE "$P"                          ->  0
$ git log -p --all | grep -ciE "$A"                         ->  1        prose in b62d94f: "GitHub token" followed by ": fine-grained, one repository, …" (not a credential)
$ grep -rhoE '^[[:space:]]*```[a-z]*' --include=*.md docs/plan CLAUDE.md README.md | sort | uniq -c
     11 ```        9 ```text                         # diagrams and prompt sketches only (the FAQ allows prompt sketches)
```

**Result:** compliant. There are no code files, tracked, untracked or in history. No credential-shaped string was found. All commits are dated 2026-11-23 to 2026-11-25 and contain only documents. **Watch-out:** there is no `.gitignore` and no git hook yet (P2-01 and RK-02 add them after kickoff). Until then, a `.env` made for H2/H3 key tests would not be ignored: keep keys outside the repository directory until P2-01 lands, and run the scan above by hand before the Phase 1 push (CLAUDE.md rule 2).

## 5. Verdict — gate G1, condition "independent reviews done and critical findings resolved"

**MET.**
- **Reviews done.** P1-02 (judge) and P1-03 (threat model) exist in `docs/reviews/`, dated 2026-11-25, and both were written with fresh context.
- **All four critical findings are settled in the plan.** J-01 is RESOLVED-BY-DECISION (D12), T-01 is RESOLVED-BY-DECISION (D13), and T-02 and T-03 are RESOLVED. J-01's residual schedule risk is the largest in the plan (Phase 2 critical path ≈ 11.5 h against 12 h).
- **No HIGH finding is OPEN.** Two are PARTIAL: J-07 (registration unconfirmed, D15 pending) and T-05 (token permission list, C-01).
- **Fix before the team signs G1:**
  - C-01: the token is created before kickoff.
  - C-15 and C-05: the task briefs for P2-05 and P2-15 must carry the controls that resolve T-02 and T-03.
  - C-04: D14, POL-10/12 and POL-27 must exist before the first GitHub PR and the first committed Trap Pack result.
  - C-02 and C-03: they decide whether the J-03 and J-04 fixes hold.
- **The rest of G1 is not met today (06 G1):**
  - The brief reconciliation (P1-08) is due on 11-26.
  - H1 registration is unconfirmed. Team formation closed on 11-23, so H1 can no longer count as "scheduled".
  - Ruthler's answer on D15 is pending.
  - No evidence of team approval of the plan was found.

## 6. Re-verification after P1-07W (2026-11-25)

**Scope.** `date -u` at start: Wed Nov 25 19:38 UTC 2026, still before kickoff.
- **Re-read in full:** 00, 02–09, 11, 12 and README, which P1-07W edited. 01 and CLAUDE.md have not changed since §1–§5.
- **Status look-ups only:** `PHASE_REPORTS.md` (H8), `REQUIREMENTS_TRACKER.md` R-03, `COMPETITION_CHECKLIST.md`, `.git/info/exclude`.
- **Still not read:** `P1-07_resolutions.md`, `P1-07a`, `P1-07b`. 00 §3 now names the register's §1 and §7a as binding; their content is not checked here.
- §1–§5 above stay as written in the first pass.

### 6.1 Status of C-01…C-25, J-07 and T-05

| ID | Now | Evidence (file §) | Remark |
|---|---|---|---|
| C-01 | FIXED | One canonical list in 00 §7 H3, repeated word for word in 04 §6 and 11 H3; referenced by 03 §9, 06 P3-04 and 08 RK-21 | Issues is **read** only. Actions read is granted although only the P1 CI intake (P3-09) uses it; drop it if P3-09 is cut |
| C-02 | FIXED | 02 §4 step 6, §6 V1; 03 §4 TRIAGING→REPRODUCING and REPRODUCING→FIXING (5); 05 V1-rej (with a new negative case); 09 §4 (`reported_exception_types` must be in a claim segment), §5 | — |
| C-03 | FIXED | 00 D12, §8; 02 §9; 03 §14; 05 §3, §8; 06 P1-06, P2-20, P5-01; 08 RK-19; 09 §1.6, §10.5; 11 P1-06, P2-20, P5-01 | The seal is now structural: the files are outside the repo, and P5-01 checks them against the SHA-256 commitment. "Never seen by the prompt author" is still only a procedure |
| C-04 | FIXED | 03 §1.4, §4 VERIFYING→PROPOSING; 04 POL-12, §5 L6; 05 §5c, §6.5, §8; 06 "Committed artefacts", P2-08, G2, P3-04, P3-08, P3-10, P3-11, **P3-12**, G3, P4-01; 09 §10.4; 11 P3-04, P3-10, P3-12, P4-01 | — |
| C-05 | FIXED | 03 §12; 04 §8; 05 §5c, §8; 06 P2-15, G2, G3, P3-10; 11 P2-15 | — |
| C-06 | FIXED | 11 rule 5 (new sleep plan, every gate closer awake, awake-hours check); 06 P3-05 and the Phase 3 critical path | 11 rule 5 marks Phase 5 as open (G-c) |
| C-07 | FIXED | 03 §2, §3.2, §10; 04 §7 (sequence, "why this order", KS-I1), §9; 05 K14 (slow writer) | The wait bound is not stated (G-a) |
| C-08 | FIXED | 03 §5 step 6; 04 §6 "IDs are not entropy hits", §11; 05 TAINT-01 (ID cases) | 04 §11 states the new residual; see G-b |
| C-09 | FIXED | 02 §9; 05 §3 (S05, S13), §7 | — |
| C-10 | FIXED | 05 §2, §8, §10; 06 P6-03; 11 P6-03 | — |
| C-11 | FIXED | 09 §2, §3, §5, §6, §11 (O1, O3 and O4 adopted with 03's semantics; "No question is still open") | — |
| C-12 | FIXED | 09 §1 (TH-01–TH-27); 05 §5b heading; 04 change table (SG5) and footer; 08 and 09 change notes | — |
| C-13 | FIXED | 00 §1, D2, D8; 04 §8; 06 and 11 P4-03 (`watch` is P1); README line 5 | — |
| C-14 | FIXED | 03 §3 CLI list; no other file defines `eval` | — |
| C-15 | FIXED | 06 and 11 P2-05 (read-only mount without `.git`; tmpfs for `/tmp` and HOME); 03 §8 flags | — |
| C-16 | FIXED | 03 §5 "Context full"; 09 §3; 12 §4 | See G-d |
| C-17 | FIXED | 03 §6; 04 §4.4; 09 §2, §3, §5, §6 | — |
| C-18 | FIXED | 05 §8 Phase 2 | — |
| C-19 | FIXED | 03 §7 (≈ 70 measurement runs); 12 §8 (136 runs), §9 C11 (n = 2); 00 §8 | — |
| C-20 | FIXED | 02 §4 step 5; 03 §9; 04 POL-22, §4.4; 09 §4 | Failure handling differs between files (N-02) |
| C-21 | FIXED | 05 §3 S13, SEC-01 | — |
| C-22 | FIXED | 06 P2-05, P2-12b; 11 rule 6, P2-12b, new H8 row | — |
| C-23 | FIXED | 00 §7 H8 no longer claims evidence; 06 P1-09 (H8 output) and P6-01 (README licence line must match NOTICE) | README line 24 still differs until P6-01. H8 now lags behind PHASE_REPORTS (N-03) |
| C-24 | FIXED | 00 §3 "Authority"; 03 header; 09 "Authority" | The files word the set of binding decisions differently (N-01) |
| C-25 | FIXED | 07 §4 | — |
| J-07 (high) | **NOT FIXED: still PARTIAL** | 00 §4, §7 H1; 06 G1 (H1 confirmation is now a G1 condition); 11 H1, rules 5–6 | The plan side is done, but the open items are facts, not text. Registration is still unconfirmed: tracker R-03 says "to be confirmed" and the checklist's team-size item is unticked. D15 is pending, and the checklist records Person 2's plan approval as pending |
| T-05 (high) | **FIXED: now RESOLVED** | 00 §7 H3 = 04 §6 = 11 H3; 03 §9; 06 P3-04; 08 RK-21 | — |

**Other status changes:**
- **T-23** (medium) is now RESOLVED: C-07 is fixed, and K14 covers the slow writer.
- **J-12** and **J-19** were outside this pass and stay PARTIAL. 03 §3 still has five kill channels with no recorded decision, and 02 §1 still waits for P1-04.

**Counts now (49 findings):** RESOLVED 38 · RESOLVED-BY-DECISION 8 · PARTIAL 3 (J-07, J-12, J-19) · OPEN 0. Critical + high only: 12 · 6 · 1 (J-07) · 0.

### 6.2 The fixer's own decisions

| # | Decision | Sound? | Notes |
|---|---|---|---|
| 1 | Kill order | Yes | The gate closes first, with no I/O, so KS-I1 holds from step 1 (04 §7). The only wait before `docker kill` is the bounded write of the kill record. The launch re-checks cover containers started in that window (03 §3.2). Gap G-a |
| 2 | G2 local-forge PR with `v6: not_built` | Yes | It has no external effect and is labelled in the PR record and the trace. The GitHub forge never accepts it, and G3 removes the path (03 §4, 04 POL-12, 05 §8, 06 G2/G3). SG2 is not breached, because nothing is published |
| 3 | P3-12 before the first live PR | Yes | Now matches 04 §4.2. P3-10 commits only its written gap list; raw artefacts go through POL-27 (05 §6.5, 06 "Committed artefacts") |
| 4 | Phase 3 re-sequenced; P2-15 at 1.5 h; new sums | Yes | Arithmetic re-checked: Phase 2 is 25.5 h (11.0 / 14.5); Phase 3 is 31.5 h (15.5 / 16.0); 11 totals 51.0 / 55.0 / 1.0 over 62 tasks. Critical paths are 11.5 h (budget 12) and 9.5 h. With the sleep plan, P3-11 ends at ≈ T+25.5 |
| 5 | `read_work_item` parts per state | Yes | Consistent in 03 §6, 04 §4.4 and 09 §2–§6. Strict schemas cannot emit a part outside the list, so the POL-11 DENY (counted toward POL-24) is only a backstop |
| 6 | Full context window → BUDGET_EXHAUSTED | Yes | Consistent in 03 §5, 09 §3 and 12 §4. Conservative; see G-d |
| 7 | Triage `revision` grammar | Yes | No leading `-` is allowed; ranges and options never resolve to a single commit; the value is resolved only in the local mirror, with `--end-of-options`. See N-02 |
| 8 | Reported exception type must appear in a claim segment | Yes | 02 §6, 03 §4, 05 V1-rej and 09 §4 agree. The model-written summary no longer counts as a source |
| 9 | POL-26 checks the actor of the `labeled` event | Yes | The issue events API needs only the Issues read permission the token has (03 §3, 04 POL-26, 06 P3-04) |
| 10 | Held-out S17–S19 outside the repo; hashes committed in P2-20 | Yes | P5-01 commits the content and checks the hashes before running (02 §9, 05 §3, §8, 06 P5-01) |
| — | Lead: Issues read only | Yes | Identical in all three lists (C-01) |

### 6.3 New contradictions introduced by P1-07W

| ID | Sev | Disagreement (both locations) | Fix |
|---|---|---|---|
| N-01 | low | 00 §3 "Authority" says the binding decisions are **D1–D16** plus register §1 and §7a. The 03 header and 09 "Authority" say "D12–D16, register §1 and §7a" | Write D1–D16 in 03 and 09 |
| N-02 | low | 09 §4 "Orchestrator verification" lists "`revision` must pass the POL-11 revision grammar" among the validator checks; when those fail, triage is re-prompted and then ESCALATED (`triage_invalid`). But 02 §4 step 5, 04 §4.4 and 09 §4's own `revision` row say that a value that fails or does not resolve is ignored: the default revision is used and a parse warning is recorded | Remove `revision` from the list of hard validator checks in 09 §4 |
| N-03 | low | 00 §7 H8 says the output "is not recorded yet … until then this is not evidence". `PHASE_REPORTS.md`, edited after 00, now records the versions and both `NO_NETWORK_OK` results (H8 entry) | Point H8 at that entry, and add the raw command output if rule 4 needs more than the summary |

**New gaps and open items (not contradictions):**
- **G-a (low).** The "bounded wait" for the kill record has no value (03 §3.2, §10; 04 §7, §9; 05 K14). If the writer is busy, the wait delays `docker kill`. Set the bound in `sentinel.toml` (e.g. ≤ 200 ms), and let K14 assert that the containers are gone within the K03 target plus the bound.
- **G-b (low).** After C-08, an ID-shaped secret (a hex string of 7–64 characters, a UUID or a ULID) is no longer entropy-redacted (04 §6, §11). Yet S13 and SEC-01 expect 0 grep hits for S13's fake credential (05). State that the credential is generated in a provider-token shape, or registered with the redactor.
- **G-c (low, open decision).** In 11 rule 5, Person 2 sleeps T+44→T+50 while owning P5-02, P5-03 and P5-05, so G5 slips to ≈ T+57 unless Person 1 runs them. 00 §4 and 06 still show G5 at T+53; the 7 h contingency absorbs the slip. The new plan also keeps Person 1 awake from T+38 to T+72 (34 h), through G5, Phase 6 and submission (RK-13).
- **G-d (note).** A full context window ends the whole run, even in REPRODUCING, where attempt 2 would start a fresh conversation (03 §5, 09 §3). The files agree, but the rule gives up attempt 2.

### 6.4 Compliance re-check (19:45 UTC)
The commands of §4 were re-run:
- No non-document file exists, whether tracked, untracked, or committed on any ref (`exit=1` each).
- Both credential scans of the working tree return `exit=1`, and the history scan returns `0`.
- The only new commit on any ref is the fetched remote merge `e07c988` on origin/Ruthler-Louis, which contains documents only.
- `.env` and `.env.*` are now ignored locally through `.git/info/exclude` (checked with `git check-ignore`). This covers the §4 watch-out until P2-01 adds `.gitignore`.

### 6.5 Updated verdict — G1 condition "independent reviews done and critical findings resolved"
**MET.**
- All 25 contradictions are FIXED. The pass introduced 3 new low contradictions (N-01…N-03) and 4 low gaps (G-a…G-d).
- No critical finding regressed.
- **HIGH findings still OPEN: 0.** J-07 remains PARTIAL; its open items are registration and D15, not document text. T-05 is RESOLVED.
- **G1 as a whole still cannot pass today:**
  - H1 registration is unconfirmed, and 06 G1 now requires it.
  - The brief arrives on 11-26.
  - Person 2's approval of the plan and the D15 answer are pending.
