# 08 — Risk Register

Scale: likelihood (L) and impact (I) 1 = low · 2 = medium · 3 = high; Score = L × I. Reviewed at every phase gate.

- **Top technical risks:** R03 repair reliability · R04 kill-switch correctness · R05 Trap Pack mismatch.
- **Top compliance risks:** R01 code before kickoff · R02 committed secrets.

| ID | Risk | Category | L | I | Score | Mitigation | Early warning | Owner | Status |
|---|---|---|---|---|---|---|---|---|---|
| R01 | Code committed before kickoff → disqualification | Compliance | 1 | 3 | 3 | Gate G0 (`date -u`); CLAUDE.md rule 1; pre-kickoff commits contain only documentation and licence files | Any code file staged before T+0 | Lead | Open |
| R02 | A secret (or a fake that looks real) is committed → disqualification | Compliance | 2 | 3 | 6 | `.gitignore` in the first code commit; secrets only in `.env`; runtime-generated test secrets; pre-push scan; history scan; GitHub push protection | Any scan hit | Security + Lead | Open |
| R03 | Reproduce/fix success rate too low → weak demo and usefulness | Technical | 2 | 3 | 6 | Reproduce-first loop with feedback; strong model; realistic but tractable scenarios; early measurement (Phase 3); Opus escalation; honest outcomes count as correct behaviour | < 60 % on S01–S04 at T+24 | AI reasoning | Open |
| R04 | Kill-switch races: orphan processes, an action after the kill | Technical | 2 | 3 | 6 | Single ToolGate; process groups; ledger; K01–K09 with PID scans; drill | Any flaky K-test | Reliability | Open |
| R05 | Trap Pack format or content doesn't fit our intake (audio, images, unusual formats, non-developer content) | Technical | 2 | 2 | 4 | Generic adapters + raw-text fallback; triage at T+0; out-of-scope items end as a clean NO_ACTION with injection flags; 2 h reserved | Unsupported items at T+0 | Intake | Open |
| R06 | Model refusals on hostile content or security-flavoured code | Technical | 2 | 2 | 4 | Handle `refusal`; server-side fallbacks; clean ESCALATED; test with trap-like content in Phase 3 | Refusals in smoke runs | AI runtime | Open |
| R07 | Setup takes > 15 min or fails on a judge's platform (Windows, no Docker, Python version) | Operational | 2 | 3 | 6 | `uv`-managed Python; pure-Python dependencies; `doctor`; local sandbox fallback; replay mode; cold-start test; WSL2 note | Cold start > 10 min | DevOps | Open |
| R08 | Scope creep → unfinished core | Delivery | 2 | 3 | 6 | P0/P1/P2 ladder; feature freeze at T+53; the lead rejects unplanned features | Phase 3 gate slips > 3 h | Lead | Open |
| R09 | Sandbox escape or host damage during development or judge runs | Security | 1 | 3 | 3 | Docker by default; local backend only for trusted fixtures; no secrets in the sandbox | — | Security | Open |
| R10 | API cost overrun or rate limits | Operational | 1 | 2 | 2 | Per-run and daily caps; console hard limit; Haiku for triage; caching; small fixtures | Daily spend > $40 | Lead | Open |
| R11 | Parallel agents conflict or break `main` | Delivery | 2 | 2 | 4 | Contracts first; ownership lists; worktrees; sequential merges with full tests; `main` always green | Merge conflicts, red `main` | Lead | Open |
| R12 | A requirement appears late (brief: `.agentware.toml`, submission form) | Compliance | 2 | 2 | 4 | Tracker; re-check at each phase; ask the organizers (H5) | New text on the site | Lead | Open |
| R13 | Human bottleneck: sleep, approvals, video, submission | Delivery | 2 | 3 | 6 | Pre-authorise continuous phases 2–6; script the video early; submit at T+70 with buffer | Idle hours waiting for a go | Team | Open |
| R14 | Context loss in the long lead session | Delivery | 2 | 2 | 4 | CLAUDE.md; checklists; phase reports with NEXT ACTION; frequent commits | Summaries missing decisions | Lead | Open |
| R15 | GitHub outage during recording | Operational | 1 | 2 | 2 | Local-forge fallback recording; record early (T+53) | GitHub status page | Team | Open |
| R16 | AGPL or the §7 terms misread as non-OSI | Compliance | 1 | 1 | 1 | README states "OSI-approved AGPL-3.0"; §7 terms stay within the permitted categories | A judge's question | Lead | Open |
| R17 | Judges confuse a replay with a live run → credibility loss | Product | 1 | 2 | 2 | Replay banner and labels; live mode is the default | — | Product | Open |
| R18 | The judges' Trap Pack run finds an injection bypass | Security | 2 | 2 | 4 | Capability firewall keeps the impact low; red team; known gaps documented honestly | Red-team findings | Security | Open |
| R19 | Model nondeterminism makes gate runs flaky | Delivery | 2 | 2 | 4 | Gates use n ≥ 3 with thresholds; deterministic layers tested offline | Variance in Phase 3 runs | Test | Open |
