# Phase Reports

One entry per phase, newest last, in the required format. Every claim links to evidence.

## Template
```
PHASE:
STATUS: PASS / FAIL / BLOCKED
TASKS — Completed: · Failed: · Remaining:
AGENTS USED — Models: · Responsibilities: · Token use:
TEST RESULTS — Passed: · Failed: · Skipped:
SAFETY FINDINGS:
EVIDENCE — Files: · Commands: · Traces:
COMPETITION IMPACT:
NEXT ACTION:
```

---

## Phase 0 — Pre-kickoff planning · 2026-11-23

**PHASE:** 0 — pre-kickoff planning (comes before the six development phases; produces the drafts that Phase 1 verifies)

**STATUS:** PASS — planning deliverables drafted and committed; Phase 1 verification pending

**TASKS**
- Completed:
  - Official rules verified from https://agentwarehack.com/llms.txt and the homepage → REQUIREMENTS_TRACKER.md (33 rows; 4 open: R-21, R-26, R-27, R-28)
  - Five concepts compared with a weighted matrix; **SENTINEL: reports + CI** selected (expected score 3.66 vs 3.54 for CI-only) and approved by the team
  - Licence decided with the team: AGPL-3.0-only + Section 7 terms; `LICENSE` (verified official text) and `NOTICE` added
  - Planning set: docs/plan/00–08, COMPETITION_CHECKLIST.md, REQUIREMENTS_TRACKER.md, PHASE_REPORTS.md, INCIDENT_JOURNAL.md, CLAUDE.md, README.md
- Failed: none
- Remaining: Phase 1 tasks P1-01…P1-09 (independent reviews, problem-validation sources, prompt sketches, scenario specs, brief reconciliation on 2026-11-26)

**AGENTS USED**
- Models: Opus 5.5 (lead, main session); one web-fetch subagent
- Responsibilities: lead — research, strategy, architecture, all documents; subagent — homepage requirements extraction
- Token use: web-fetch subagent ≈ 21.7K tokens (as reported by the Agent tool)

**TEST RESULTS**
- Passed: n/a · Failed: n/a · Skipped: n/a — no code exists, by rule

**SAFETY FINDINGS**
- A requested personal-use-only licence would have broken the OSI-licence rule → replaced with AGPL-3.0-only + permitted §7 terms (INC-000).
- The homepage's client-rendered sections looked "unpublished" in a text fetch → llms.txt adopted as the primary source (INC-001).
- Relayed "we can work on it from now" vs the FAQ's "no project code" before Nov 27 → planning only; gate G0 added (INC-002).

**EVIDENCE**
- Files: docs/plan/*.md, REQUIREMENTS_TRACKER.md, COMPETITION_CHECKLIST.md, INCIDENT_JOURNAL.md, CLAUDE.md, LICENSE, NOTICE
- Commands: `curl https://agentwarehack.com/llms.txt` (2026-11-23 ~02:15 UTC); `curl https://www.gnu.org/licenses/agpl-3.0.txt` → sha256 0d96a4ff…abcb0, identical (ignoring whitespace) to `gh api /licenses/agpl-3.0`; `gh repo view` → PRIVATE
- Traces: n/a

**COMPETITION IMPACT**
Concept chosen for the highest expected score, with native Trap Pack fit; all four safety capabilities designed in from the first line of code; compliance risks (pre-kickoff code, licence, secrets) closed or gated.

**NEXT ACTION**
- Team: H1 confirm registration today; H2–H5 before kickoff (docs/plan/00_MASTER_PLAN.md §7).
- Lead: on "start phase 1", run P1-01…P1-09; reconcile with the brief on 2026-11-26; gate G1.

## Phase 1 — Person 1 (Elyass Shinwari) · 2026-11-25

**PHASE:** 1 — strategy, research, architecture (pre-kickoff). This entry covers Person 1's tasks; Person 2 (Ruthler) reports P1-01, P1-04 and P1-06 from their own session.

**STATUS:** IN PROGRESS — Person 1's review and integration work is done and independently verified; gate G1 is **not** closed yet (the brief arrives 2026-11-26; team actions and Person 2's tasks are open).

**TASKS**
- Completed (Person 1):
  - P1-02 independent judge review → `docs/reviews/P1-02_judge_review.md` (1 critical, 7 high, 10 medium, 5 low)
  - P1-03 independent threat-model review → `docs/reviews/P1-03_threat_model_review.md` (3 critical, 8 high, 12 medium, 3 low)
  - P1-05 runtime prompt sketches → `docs/plan/09_PROMPT_SKETCHES.md`
  - P1-07 integration: resolution register `docs/reviews/P1-07_resolutions.md`; docs 00–09, 11, 12 updated; consistency audit (P1-07a), API fact check 12/12 MATCH (P1-07b), ID renames RK-/TH-/SG (P1-07X), independent re-review (P1-07V: G1 condition "critical findings resolved" **MET**, 0 high findings open), 25 contradictions fixed (P1-07W)
  - Extra: LLM API facts sheet `docs/plan/12_LLM_API_FACTS.md`; developer machine ready (H8, evidence below); phase tracker page (private artifact)
  - P1-09 bookkeeping: `COMPETITION_CHECKLIST.md` Phase 1 items with evidence, `REQUIREMENTS_TRACKER.md` phase check, `INCIDENT_JOURNAL.md` INC-003
- Team decisions taken by Person 1 (00 §3): D12 thin P0 · D13 Docker required for any code execution · D14 strip, flag, still fix · D15 sandbox to Person 2 (pending Ruthler) · D16 swarm size
- Failed: none
- Remaining for G1: P1-08 brief reconciliation (2026-11-26); H1 registration confirmation; H2 Anthropic workspace, key and $150 monthly limit; Ruthler's agreement to D15 and approval of the plan; Person 2's P1-01, P1-04, P1-06 (10_SCENARIOS.md without S17–S19); open sync item in 11 rule 5 (Person 2's Phase 5 tasks during their sleep window)

**AGENTS USED** (numbers as reported by Claude Code when each run finished; a resumed agent reports its own run, which can include re-read context)
- Opus 5.5: 12 finished runs, 137.3 min, 3,736,035 tokens, 485 tool calls — reviews (judge, threat model, re-review), prompt sketches, safety and architecture integration, consistency fixes
- Sonnet 5.5: 10 finished runs, 13.8 min, 958,951 tokens, 77 tool calls — API facts, product/strategy, tests, plans/team/risks, ID renames
- Haiku 5.5: 4 finished runs, 5.1 min, 378,125 tokens, 53 tool calls — machine readiness, consistency audit, API fact check, checklist bookkeeping
- Total: 26 finished runs (156.2 agent-minutes, 5,073,111 tokens); 3 early runs stopped by the user before any output; 19 distinct agents. Fable not used.
- Machine load while the swarm ran (313 samples, 18:20–19:38 UTC, `/proc`): system CPU busy average 7.3 %, peak 39.2 % (4 cores); RAM peak 10.9 of 30.8 GB; this Claude session peak 567 MB.

**TEST RESULTS**
- Passed: n/a · Failed: n/a · Skipped: n/a — no code exists, by rule (G0)

**SAFETY FINDINGS**
- Critical findings resolved: T-01 and J-08 (model-written code on the host) → D13, Docker required, POL-23; T-02 (sandbox writes and host git) → read-only worktree mount without `.git`, POL-21/22; T-03 (dashboard XSS) → textContent-only rendering, CSP, CLI-only rearm; J-01 (scope) → D12.
- Safety guards moved before the actions they guard: minimal POL-10/12/25 and the D14 gate before the first GitHub PR (P3-12); POL-09 import denylist from Phase 2.
- GitHub token reduced to least privilege: Issues read only; no Workflows permission.
- INC-003: an agent widened the D14 decision; caught in lead review and corrected before commit.
- Unexplained observation: one agent reported that its file was reworded after its write; no hooks or plugins are enabled on this machine and the re-review found the content consistent. No impact found.

**EVIDENCE**
- Files: `docs/reviews/` (P1-02, P1-03, P1-07a, P1-07b, P1-07V, P1-07 register), `docs/plan/00`–`09`, `11`, `12`, `INCIDENT_JOURNAL.md` (INC-003)
- H8 developer machine (2026-11-25, checksum-verified user-level installs): `uv 0.13.10`; `cpython-3.12.16`; `gh version 2.105.0`; Docker 29.1.3 `docker run --rm --network none alpine:3 …` → `NO_NETWORK_OK`; bubblewrap `--unshare-net` → `NO_NETWORK_OK`; `gitleaks 8.30.1`. `.env` and `.env.*` are excluded locally via `.git/info/exclude` until P2-01 adds `.gitignore`.
- Secret scan before push (2026-11-25 19:48 UTC, gitleaks 8.30.1): history "5 commits scanned … no leaks found"; working tree incl. untracked "scanned ~532151 bytes … no leaks found"; staged scan run again at commit time.
- Traces: n/a (no runtime yet)

**COMPETITION IMPACT**
The plan now fits 72 h (thin P0; Phase 2 critical path ≈ 11.5 h of 12 h), all four safety capabilities have a walking skeleton by G2, the three critical security gaps in the old design are closed on paper before any code exists, and every fix claim is worded as "verified against a regression test", which the judge review asked for.

**NEXT ACTION**
- Elyass: confirm H1 registration; create H2 (own workspace, workspace-scoped key in `.env` only, $150 monthly limit); run `gh auth login`; ask Ruthler to agree to D15 and approve the plan, to keep S17–S19 out of 10_SCENARIOS.md, and to leave the sandbox repo empty until T+0.
- Lead (2026-11-26): P1-08 — re-read llms.txt and the published brief; reconcile the tracker and checklist; then close G1 if H1, H2, D15 and Person 2's tasks are done.

### Phase 1 update — 2026-11-25, evening (Person 1)

- **H1 done:** team registration confirmed (reported by Elyass Shinwari, 2026-11-25).
- **Ruthler agreed** (reported by Elyass Shinwari, 2026-11-25):
  - D15: the sandbox (P2-05) is Person 2's; Person 1 reviews it (P2-12b).
  - The plan: D12–D16 and the P1-07 changes.
  - S17–S19 stay outside the repository until P5-01 (hashes only, P2-20).
  - The GitHub sandbox repo stays empty until T+0.
- **Where it is recorded:** the agreements, Person 2's tasks, setup and specs are in `HANDOFF_RUTHLER.md`. Ruthler's own sign-off line (now §10) is pending. J-07's open facts are closed (register §2).
- **H2 in progress:** Person 1 reports having an Anthropic API key. It goes into `.env` only, never into chat or a commit (`git check-ignore -v .env` → `.git/info/exclude:9:.env`). The dedicated workspace, workspace-scoped key and $150 monthly limit are still to be confirmed in the Console.
- **Still open for the next sync:**
  - 11 rule 5: Phase 5 staffing during Person 2's sleep window, and Person 1's 34 h awake stretch.
  - How Ruthler's name appears in copyright lines (C-23; source headers need it from the first commit after kickoff).

**NEXT ACTION** (replaces the one above)
- **Ruthler:** start at `HANDOFF_RUTHLER.md`.
  - Add the sign-off line (now §10).
  - P1-04 and P1-06 by 2026-11-26; P1-01 together with P1-08 on 2026-11-26.
  - H3 and H5 before kickoff.
- **Elyass:**
  - Finish H2: a workspace-scoped key in SENTINEL's own workspace, stored in `.env` only, with the $150 monthly limit.
  - Run `gh auth login`.
  - Make sure Ruthler has access to this repo and, once H2 exists, to the Console organization.
- **Lead (2026-11-26):** run P1-08 with Person 2's draft. Close G1 and tag `phase-1-pass` once Person 2's P1-01, P1-04 and P1-06 are merged (H2 counts as scheduled until it is due on 2026-11-27).

### Phase 1 update — 2026-11-25, 23:40 UTC (Person 1)

- **D17, the user's standing instruction (2026-11-25):** Person 1's session runs the phases one after another without check-ins. Questions are collected for the end (13 §7); otherwise the session takes the safest option and records it. Phase 7 and P6-09 still need the user's go.
- **H2 corrected:**
  - The value in `.env` is not an Anthropic API key: the API returned 401 on 2026-11-25. The check never printed the value.
  - H2 is open, and the user set it aside for now.
  - Deadline: target T+7.5, latest T+8.5. Without a key, G2 stays BLOCKED (13 §3e, L8).
- **Kickoff kit:** `docs/plan/13_PHASE2_KICKOFF.md`.
  - **Contents:** 68 lead decisions, the T+0 runbook, and briefs for P2-01, 02, 04, 06a, 06c (new), 08, 13, 14, 16 and 19.
  - **Drafting:** 4 agent runs, 3 on Opus and 1 on Sonnet: 85.6 agent-minutes, 1,514,528 tokens and 151 tool calls, as reported by Claude Code.
  - **Plan files:** corrected in the same commit (see "Changes" in 13). P2-06c raises the Phase 2 sum to 27.0 h; the critical path is unchanged.
- **Scheduled in this session:**
  - the P1-08 brief watch, every 3 h;
  - pre-kickoff preparation, 2026-11-27 17:12 UTC;
  - the Phase 2 start, 2026-11-27 18:04 UTC.

  These jobs live only in this session: they stop if Claude Code is closed or the computer sleeps.
- **Independent review of the kit** (fresh Opus; 16.5 min, 353,891 tokens, 40 tool calls):
  - 14 findings, 2 of them high, all fixed before dispatch (13 §8).
  - Three of the lead's decisions had moved the D14 line and were corrected (INC-004).
  - The review widened P2-12 and P2-12b, which raises the Phase 2 sum to 28.5 h. The critical path stays ≈ 11.5 h as long as P2-12's two reviewers run in parallel.

**NEXT ACTION** (replaces the one above)
- **Lead (automatic):**
  - P1-08 when the brief is published, then G1;
  - the pre-kickoff checks at 17:12 UTC on 27 Nov;
  - at kickoff, Phase 2 from 13 §3.
- **User:** the 13 §7 questions, asked at the end. The H2 key has a deadline of T+7.5.
- **Ruthler:** `HANDOFF_RUTHLER.md`; §9 lists the new decisions that affect Person 2.

### Phase 1 update — 2026-11-26, 22:40 UTC (Person 1) — P1-08 brief reconciliation

- **The brief is published.** Sources read: https://agentwarehack.com/llms.txt (re-read, 7,103 bytes, sha256 `7c658a05…fb948`) and the brief's text copy https://agentwarehack.com/brief/agentware-brief.md (54,340 bytes, sha256 `3e9d2557…569b4`). The brief is not copied into the repository. Fetch the URL again and compare the hash to see whether it changed.
- **Who did it:** Person 1's lead session, with one web-fetch subagent that summarised the pages. The lead read the brief's core sections itself (how it works, timeline, tracks, what to submit, rules, rubric, Trap Pack, prizes, the 59-answer FAQ, and the event page). There was no draft from Person 2: `origin/Ruthler-Louis` holds only a merge of `main`. Under D17 the lead went ahead alone, and Person 2 can still review it.
- **Results** (`REQUIREMENTS_TRACKER.md`): all 33 rows checked against the brief, and 6 new rows (R-34…R-39).
  - Closed: R-26 (brief published), R-27 (submission form arrives at kickoff; one person submits; resubmitting is allowed until freeze), R-28 (`.agentware.toml` holds the track and a one-line pitch; advisory).
  - Corrected: R-03. There is no team-formation deadline, but **every member must register individually**. This is now question 8 in 13 §7.
  - New things that matter: prerecorded demos and hardcoded outputs score poorly (R-34; our replay mode stays labelled and is only the cheap path for judges). A trace full of approvals is scored as it stands (R-35). Commit often (R-36). The video must open without an account (R-12). The README must name the keys and the tier (R-08). "The trace wins" over the README (R-13).
- **One plan change:** the kill switch has to be shown **inside the 3-minute video**. The brief says "Show it working in your demo", so a README GIF alone no longer counts (`docs/plan/02_PRODUCT_SPEC.md` §10). Nothing else in the plan conflicts with the brief.
- **H5 narrowed:** the only question left is how "+4 on top of 100%" combines with the weighted average (J-06). The Trap Pack format arrives at kickoff.
- **G1 status:** P1-08 is done. G1 is still open, waiting on Person 2's P1-01, P1-04 and P1-06 and Ruthler's sign-off line (`HANDOFF_RUTHLER.md` §10).
- **Agents:** 1 web-fetch run (3 tool calls, 34,258 tokens, 25.7 s, as reported by Claude Code).
- **Test results:** n/a. No code, by rule. `date -u` at the start of the work: 2026-11-26 22:36 UTC, before kickoff.

**NEXT ACTION** (replaces the one above)
- **Lead:** at 2026-11-27 17:12 UTC, the pre-kickoff checks. At 18:04 UTC, Phase 2 from 13 §3. Close G1 when Person 2's tasks are merged.
- **User:** the 13 §7 questions; item 1 (H2 key) has a deadline of T+7.5. New item 8: has Ruthler registered personally?
- **Ruthler:** `HANDOFF_RUTHLER.md`; P1-01, P1-04 and P1-06 are due today.

### Phase 1 update — 2026-11-26, 22:45 UTC (Person 1) — licence changed to Apache-2.0

- **User's instruction (2026-11-26):** use the Apache licence. D10 now reads Apache-2.0 instead of AGPL-3.0-only with Section 7 terms.
- `LICENSE` is the official text from https://www.apache.org/licenses/LICENSE-2.0.txt (11,358 bytes, sha256 `cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30`, the well-known canonical hash). The SPDX list copy differs only in layout.
- `NOTICE` is rewritten in the Apache Section 4(d) style. It holds the copyright line, a pointer to the licence, and a reminder of the as-is clauses (Sections 7 and 8). The AGPL Section 7 extra terms are gone; Apache-2.0 has no mechanism for them.
- **Source headers from kickoff:** `SPDX-License-Identifier: Apache-2.0` (CLAUDE.md; 13 P2-01 brief). The copyright line is unchanged (L1).
- **Also updated:** README licence line, 00 §1 and D10, 03 §13, 06 P6-01, 08 RK-16 (closed), tracker R-05, and the checklist. Dated records (Phase 0 report, INC-000, J-23 in the reviews) stay as they were written.
- **Ruthler is a co-holder of the copyright line.** Their agreement to the change is question 9 in 13 §7. No code exists yet, so nothing was relicensed.

## Phase 1 — closing entry · 2026-11-27, 01:10 UTC (Person 1's session)

**PHASE:** 1 — strategy, research, architecture (pre-kickoff). **STATUS: PASSED (G1 closed).**

**TASKS**
- Completed in this session:
  - P1-08 brief reconciliation (`REQUIREMENTS_TRACKER.md`; BRIEF sha256 `3e9d2557…569b4`).
  - P1-01 (covered by P1-08).
  - P1-04 problem validation (02 §1; five sources, every quote re-checked by the lead).
  - P1-06 scenario specs S01–S16 (`docs/plan/10_SCENARIOS.md`): independent review and re-check, 25 findings fixed, no change to D14 (`docs/reviews/P1-06R_scenarios_review.md`).
- Licence changed to Apache-2.0 (user's instruction; D10).
- Task board for both sessions (`NOTE_FOR_RUTHLER.md`, D18); the user reported Ruthler's agreement to the licence change, L1, Phase 5 option (a) and D18.
- **Phase kits for every later phase, each independently reviewed by fresh Opus or Sonnet agents, then patched:**
  - 14: Person 2's Phase 2 tasks; lead decisions L69–L188.
  - 15: Phase 3.
  - 16: Phase 4.
  - 17: Phases 5–6.
  - Rule L149: every decision is written into the brief items, so dispatched agents read current text.
- Review records: `docs/reviews/P2K14_review_B_D.md`, plus review sections in 15, 16 and 17.
- **Corrections found by the reviews and fixed before any dispatch:**
  - the 13 refusal wording that widened ST-15 (L180);
  - the 09 §4 fail-open wording (L-F23);
  - the POL-24 threshold made a code constant (L-E8);
  - a host-wide daily spend total (L181);
  - instance-scoped kills (L139, L-I28);
  - a keyed closing event against cut tails (L184).
- `docs/drafts/` holds README, AGENT.md and SAFETY.md outlines (planning only).
- Failed: none. Blocked: none in Phase 1.

**AGENTS USED** (this session; numbers as reported by Claude Code when each run finished; resumed reviewers report their own run)
- Opus 5.5: 22 finished runs, 598.0 min, 9,739,399 tokens, 1,260 tool calls (briefs, reviews, patches of safety-critical briefs).
- Sonnet 5.5: 17 finished runs, 85.9 min, 2,449,042 tokens, 353 tool calls (research, scenarios, briefs, patches, the Phase 5–6 review).
- Default (web-fetch): 1 run, 0.4 min, 34,258 tokens, 3 tool calls.
- One re-check (briefs A and C) was still running at the time of this entry; its result is recorded with the Phase 2 start.

**TEST RESULTS:** n/a; no code exists, by rule (G0). `date -u` was checked before every commit, and all of them were before 2026-11-27 18:00 UTC.

**SAFETY FINDINGS**
- No D14 or D14b change. Several drafts and one lead decision would have moved it; each was caught by an independent review and restored to the written rule (L-F23, L-F24, L-F29, L-I29–L-I31, L180).
- Two agents saw an outdated `CLAUDE.md` snapshot (AGPL) in their start-up context. The file on disk says Apache-2.0, and every brief now states it explicitly.

**EVIDENCE**
- Files: `docs/plan/10_SCENARIOS.md`, `docs/plan/14`–`17`, `docs/plan/kits/`, `docs/reviews/P1-06R_scenarios_review.md`, `docs/reviews/P2K14_review_B_D.md`, `NOTE_FOR_RUTHLER.md`, `REQUIREMENTS_TRACKER.md`.
- Secret scans: `gitleaks git --redact .` over the full history before every push, "no leaks found". One push at 2026-11-26 23:27 UTC preceded its scan by about a minute; that scan found no leaks.
- The pinned sandbox base image `python:3.12-slim@sha256:191083cd…4b4b` contains Debian `tzdata` 2026f, checked with `--network none` (14 L95).

**COMPETITION IMPACT:** Every phase can be dispatched without delay. Briefs carry the decisions that keep D14 exact, the four safety capabilities testable, the spend bounded and the held-out set sealed. The sandbox split and the host-git runner task give the G2 critical path slack.

**NEXT ACTION**
- **Lead (automatic):** at 17:12 UTC the pre-kickoff checks (cron); at 18:04 UTC Phase 2 per 13 §3 with 14 (D18 board claims first), then Phases 3–6 in order (D17).
- **User, before kickoff (question list, 13 §7 and below):**
  - H2 Anthropic key in `.env` (deadline T+7.5 = 28 Nov 01:30 UTC);
  - `gh auth login`;
  - a fine-grained GitHub token for the sandbox repo in Elyass's own `.env` (L75);
  - the Trap Pack files from the kickoff email or Discord, or Ruthler passes them on;
  - Ruthler's personal registration.
- **Ruthler:** start at `NOTE_FOR_RUTHLER.md`: H3 (the sandbox repo, empty until T+0), P2-00, P2-12 and P2-20 briefs in kit 14.

### Pre-kickoff status — 2026-11-27, 07:55 UTC (Person 1's session)

**STATUS:** Phase 1 PASSED (G1). Phase 2 waits for the kickoff at 2026-11-27 18:00 UTC (CL rule 1). No code exists.

**Since the closing entry**
- **Re-check of briefs A and C finished** (the resumed reviewer from the closing entry). It found that the 13 note on P2-06a narrowed D14b (N1), plus smaller items.
  - L189 fixed N1 and the other items; L190 covers the Trap Pack cataloguer.
  - A patch agent applied L189–L190 to briefs A–D and 13 (commit 299a16c, merge 4590183).
- **New lead decisions** (commit 661885a and this commit):
  - **L191:** the refuse-all permit registry is a `domain/` contract owned by P2-02, so no merge waits on P2-06a. The L147 merge order is unchanged.
  - **L192:** L190 is read together with L167. A model may also read the pack's index-file categories, sanitised to plain text by the script.
  - **L193:** a shared rule in 13 §4 for other workloads on the host (see below).
- **Early readiness check, 07:49 UTC** (command output in this session):
  - Ready: Python 3.12.16; uv 0.13.10; Docker 29.1.3 with the daemon up; the base image `python:3.12-slim` (191083cd) present; gitleaks 8.30.1; local git identity set; 360 GB disk free; 22 GiB RAM available.
  - Not ready: `gh` is not logged in (question list).
  - `ruff` is not installed system-wide; it comes from the dev dependency group (P2-01).
- **Two running containers on the host are not SENTINEL's** (`codedevcrm-pg`, `n8n`). L193 adds a shared rule to every brief:
  - an agent touches only Docker objects with a `sentinel.*` label, or objects its own test created;
  - no prune, no blanket `docker rm`, no `pkill` by name, no dockerd restart.
- **`.env`** contains the name `ANTHROPIC_API_KEY` but no `sk-ant-` value (count 0 at 07:49 UTC). H2 is still open; the deadline is T+7.5 = 2026-11-28 01:30 UTC.
- **Cross-reference sweep** of the plans, kits, reviews and board (script output in this session):
  - 475 decision IDs defined (L1–L192 and L-E1…L-L47 at the time of the sweep; L193 came later), with 0 undefined references, 0 duplicates and no numbering gaps.
  - All 33 task IDs on the board occur in the plans.
  - The only document paths that do not exist yet are outputs of later tasks (results, runbooks, reviews).

**AGENTS USED** (finished after the closing entry; numbers as reported by Claude Code)
- Opus 5.5: 2 runs, 1,794.6 s, 1,036,618 tokens, 158 tool calls in total:
  - the resumed re-check of briefs A and C (511.9 s, 662,115 tokens, 20 tool calls; a resumed run reports its own part);
  - the L189–L190 patch (1,282.8 s, 374,503 tokens, 138 tool calls).

**TEST RESULTS:** n/a; no code exists, by rule.

**SAFETY FINDINGS:** No change to D14 or D14b. N1 would have narrowed D14b; L189 restored the written rule.

**EVIDENCE**
- Commits 299a16c, 4590183, 661885a and this one.
- Secret scans: `gitleaks git --redact .` found no leaks before each push.
- The tracker artifact was refreshed at 07:51 UTC (tasks, agents, phases and machine datasets).

**NEXT ACTION**
- **Lead (automatic):**
  - 17:12 UTC: pre-kickoff checks (session cron 44ff1895).
  - 18:04 UTC: Phase 2 (session cron 4f1b4f19). First `date -u` must show 18:00 or later; then board claims; then the 13 §3 waves with kit 14; then Phases 3–6 in order (D17).
  - Both crons live only in this Claude Code session: they fire only while it stays open and the computer is awake. If the session was closed, start from this NEXT ACTION by hand.
- **User, before kickoff:**
  - the H2 key in `.env`;
  - `gh auth login`;
  - Elyass's own fine-grained token for the sandbox repo (L75);
  - the Trap Pack files;
  - Ruthler's registration;
  - then the rest of the question list (13 §7).
- **Ruthler:** as in the closing entry: H3, P2-00, P2-12 and P2-20.

### Pre-kickoff update — 2026-11-27, 09:40 UTC (Person 1's session)

- **H2 done: the API key is verified.** The user put the key in `.env` (mode 600, not exported; the value was never displayed). Checks at 09:33 UTC (command output in this session):
  - `GET /v1/models` returned HTTP 200 with 15 models, including `claude-opus-5-5`, `claude-sonnet-5-5` and `claude-haiku-5-5`.
  - The response names a workspace, so the key is workspace-scoped.
  - One `claude-haiku-5-5` call returned HTTP 200 (`end_turn`; 18 input and 4 output tokens, about $0.000004 at list price).
- **D19, the user's decision: API spend at most €150 in total, tax included.** The Console counts US dollars before tax, so the binding figure is $120. L194 builds it:
  - a lifetime cap in code: a $120 constant in `domain/` that configuration can lower but never raise;
  - the Console's documented spend-limit errors set the persisted budget stop;
  - phase envelopes: Phase 2 $8, Phase 3 $35, Phase 4 $15, Phase 5 $50, reserve $12;
  - `doctor` prints the lifetime total.

  The briefs of P2-04, P2-06a, P2-10 and P2-19 carry it. 03 §7, 04, 12 §8 and 16 L-J26 are updated, and the authority ranges now read D1–D19.
- **Still the user's step:** a $120 monthly spend limit on SENTINEL's workspace in the Console (Spend limits page, "Workspace limits"). The monthly limit resets on 2026-12-01; the in-code lifetime cap carries the total past that.
- **Ruthler's registration:** reported by Elyass Shinwari on 2026-11-27 (13 §7 item 8; R-03).
- **`gh auth login`:** the user started the device login at 09:27 UTC; it had not completed at 09:38 UTC.

**NEXT ACTION:** as in the 07:55 UTC entry, plus two user steps: the Console spend limit, and finishing `gh auth login`.

### Pre-kickoff check — 2026-11-27, 17:12 UTC (Person 1's session)

Command output in this session, 17:12–17:14 UTC. No code was written.
- **Rules unchanged.** `llms.txt` (7,103 bytes) and `brief/agentware-brief.md` (54,340 bytes) were fetched again. Their sha256 values match the LLMS and BRIEF rows of `REQUIREMENTS_TRACKER.md` and the 10:34 UTC copy, so there is nothing to reconcile.
- **G0 checks that need no code (13 §3a):**
  - #1: `date -u` printed 2026-11-27T17:12:53Z, before kickoff as expected. It runs again at 18:04 before any code.
  - #2: tag `phase-1-pass` exists; the tree is clean.
  - #3, sandbox repo empty: **not run**, because no repo name is on the board yet (H3, Ruthler).
  - #4: `.env` is ignored by `.git/info/exclude:9`, is not tracked, and does not appear in any commit (`git log --all -- .env` prints nothing). Mode 600.
  - #5: the key count is 1. `GET /v1/models` returned HTTP 200; this call is not billed, and the value was never displayed.
  - #6: uv 0.13.10; CPython 3.12.16; Docker 29.1.3 with the daemon up; `--network none` printed `NO_NETWORK_OK`; gh 2.105.0, logged in as ElyassShinwari; gitleaks 8.30.1.
    - The check container carried the label `sentinel.check=g0-precheck` and was removed; none is left.
    - Docker reports 2 other running containers. They were not touched (L193).
  - #7: the Trap Pack arrives at kickoff (P2-00, Ruthler; fallback T+2.0, 14 L74).
- **`main`** was fast-forwarded to 678227c, the user's change to the team line in the README.
- **Ruthler: no GitHub activity since 2026-11-25 14:10 UTC.** Sources:
  - the repository events API;
  - his branch `Ruthler-Louis`, whose last commit is still e07c988;
  - no `p2/*` branch and no claim on the board.

  He has to `git pull` once to receive the sync-first rule (fad9e12). The board's fallbacks stand: P2-00 at T+2.0, P2-12 at T+7.0, P2-20 at T+12.
- **Still the user's:**
  - the $120 Console workspace limit (PK-5; it cannot be checked from here without an Admin key);
  - Elyass's own fine-grained token for GitHub mode (L75);
  - the go for Phase 7 and P6-09.

**NEXT ACTION:** 18:04 UTC Phase 2 (session cron 4f1b4f19). Run `date -u` first, then the G0 checks again, then the board claims, then wave 0 (13 §3b).
