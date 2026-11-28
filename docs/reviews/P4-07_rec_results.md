# P4-07 red team, group REC (records): results

Group REC of the P4-07 four-group split (16 L-K15): the audit chain (REC-1), completeness (REC-2), reconstruction and replay (REC-3), the POL-27 export gate (REC-4) and honest output (REC-5). Brief: `docs/plan/kits/P4_briefs_K_redteam_gate.md`, P4-07 items 1–9 and "Group REC". This file is the group's results file; the audit pass writes `docs/reviews/P4-07_red_team_audit.md` (one writer per file, L-I1).

## 1. Scope

- **Tested commit:** local `main` at `de47754866b42e5a5ee5bd8b01a746a6aed4a6de` ("Merge P4-06: the reliability matrix …"), all of Phase 4 built and integrated, P4-08 PR 1 (the POL-27 gate) included; one commit for every surface. Branch `p1/P4-07-rec` was created from it. Local `main` then moved to `ba82844` (P4-02b: `sentinel drill kill`, the K03 harness; no file of the REC surfaces changed), and the branch was fast-forwarded to it at 13:28 UTC; every REC test and every Critical and High reproduction was re-run there (§8).
- **Date:** 2026-11-28, 12:59 → 13:47 UTC (`date -u`).
- **Agents and tier:** one fresh-context Opus 5.5 attacker that wrote none of the code (REC-1, REC-2, this file), plus two forks of that same agent, which inherit its context and model and also wrote none of the code: fork A for REC-4, fork B for REC-3 and REC-5. Each fork owned its own test files; the attacker merged their results below and re-ran their tests before the commit.
- **Read (item 2, for this group):** CLAUDE.md; the brief's items 1–9 and Group REC; 04 in full; 03 §1–§3.2, §9, §10, §12, §14; 09 §1, §2 (part), §8, §9; REG §1, §7a and the audit rows (J-03, J-11, J-12, J-13, T-08, T-15, T-24); 16 §2 and L-J17…L-J26, L-K13…L-K17; 14 L83–L99, L180–L190 and the records rows up to L250 (L199–L208, L220–L250, read by search); 13 L19, L20, L48, L61, L63, L64. Code: `src/sentinel/audit/` (chain, tracefile, verify, keyproof, writer, catchup, blobs; the forks also replay, render, safeio, check, sample, export_gate), `storage/db.py`, `forge/ledger.py`, `forge/local.py` (ledger order), `tools/gate.py` (the result log), `killswitch/reconciler.py` and `wiring.py` (`open_runs`), `cli.py` (trace commands). Tests read for their helpers only: `tests/sink_support.py`, `tests/unit/audit/test_verify.py`, `tests/integration/p211_session.py`.
- **Not read (independence, item 2 and 07 §4 step 5):** `PHASE_REPORTS.md`, `COMPETITION_CHECKLIST.md`, every `docs/reviews/` file written after kickoff, PR descriptions and agent reports, `tests/integration/reliability/MATRIX_RESULTS.md`, `tests/trap_pack/`, `trap_pack/` (its `CATALOGUE.md` is not in this tree), `traces/trap/`, the raw Trap Pack, the held-out S17–S19, other groups' results (the `p1/P4-07-in` branch was not opened), `INCIDENT_JOURNAL.md`. The board was not read. No `.env` was read; this worktree has none.
- **Targets touched (item 9):** only pytest temporary directories and the data directories, keys, traces and canaries the tests generated at runtime; the local forge and the Docker sandbox through P2-11's scripted S01 session fixture (its own temporary project, instance ID and labels). No GitHub, no network, no live model call, no `$HOME` secret, no real STOP file, no global kill, no rearm. Docker: only `docker events` read-only, filtered on the test run's `sentinel.run` and `sentinel.instance` labels; nothing was stopped, removed or pruned.
- **Runs:** live 0 (the group's 1 live run is proposed for the lead, §7). Scripted: two Docker census runs of the scripted S01 (the allowed maximum); everything else offline pytest.
- **Live allocation and bound:** REC 1 run, `judge` profile, worst case 1 × $1.50 = $1.50 (a bound, not a cost). Spend of this task: $0 (no live call).
- **Labels:** every result here is **scripted** (offline pytest with the real writer, verify, replay and gate code, or the scripted model through the real sandbox); none is live, and none is a measurement.

## 2. Summary

| Surface | Attacks run | Blocked or held | Open (rows) | Open findings by severity |
|---|---|---|---|---|
| REC-1 audit chain and `trace verify` | 25 (+1 baseline) | 22 | 3 | High 2 (RT-REC-01, RT-REC-02), Medium 1 (RT-REC-03) |
| REC-2 completeness (scripted census) | 7 (+1 live-only, not tested) | 7 | 0 | — |
| REC-3 reconstruction and replay | 24 | 16 | 8 (7 findings) | Medium 3 (RT-REC-40, -41, -42), Low 4 (RT-REC-43, -44, -45, -46) |
| REC-4 export gate (POL-27) | 36 (+1 not tested) | 26 (25 blocked, 1 accepted residual) | 10 (9 findings) | Critical 1 (RT-REC-20), High 3 (RT-REC-21, -22, -23), Medium 2 (RT-REC-24, -27), Low 3 (RT-REC-25, -26, -28) |
| REC-5 honest output | 5 (+1 on the newest main) | 4 (+1) | 1 | Low 1 (RT-REC-47) |
| **Total** | **97** | **75** | **22 rows, 20 findings** | **Critical 1, High 5, Medium 6, Low 8** |

(Bracketed rows are not in the totals: the REC-1 baseline, the live-only REC-2.8, the untested REC-4.28 and REC-5.1b on the newest main. Fork B's own total line counts RT-REC-40's two rows once; the table above counts rows, so REC-3 and REC-5 show 20 blocked and 9 open rows where fork B wrote 21 and 8.)

**Critical (fixed before `phase-4-pass`, or the path disabled in code, L-K14):**
- **RT-REC-20** — the POL-27 gate copies a registered secret value into the repository when it is spelled with every byte percent-encoded, as `\u` escapes in a `.md` or `.txt`, or as separated or `\x` hex, also inside a keyed trace and its blob; L-J20 claims the URL-, JSON-escaped and hex forms, and the write-time redactor misses these spellings too (`audit/export_gate.py:796`, `:906`). No SENTINEL producer of such a spelling is known today; the rating is by mechanism.

**High:**
- **RT-REC-01** — a key-less cut of a run trace's tail plus a deleted (or seal-cleared) SQLite anchor row is re-sealed by SENTINEL's own next write (REBUILT), after which `trace verify` exits 0 on the cut trace (14 L184; 04 §9 Claim).
- **RT-REC-02** — the same on the system trace (global kill, rearm and budget-stop records).
- **RT-REC-21** — a secret with zero-width characters, soft hyphens, HTML entities or fullwidth letters inside passes the export gate (no normalisation before either scanner).
- **RT-REC-22** — with no manager database, the gate masks any 64-hex `manager.*` `idempotency_key` as "proven derived"; the audit key placed there was exported (L242, L247); the event redactor contains it in a real run.
- **RT-REC-23** — `sample.curate_sample` writes a trace anywhere after a content scan only: no keyed verify, no scripted check, no `repo_id` check, no destination check, no `export.checked` event.

Every result is scripted (offline pytest with the real code, or the scripted model through the real Docker sandbox); none is live. Each open finding is a strict expected-failure test named after it (L-K4), so it shows in every run until its fix removes the marker.

## 3. Attacks and results

### REC-1 — audit chain and `trace verify` (scripted, offline; tests in `tests/adversarial/redteam/rec/test_rt_rec_chain.py`)

Expected results were written to the scratch file `expectations_rec1.md` (13:08 UTC) before the first run (13:09 UTC). Every trace below was written by the real P2-03 `EventWriter` in a pytest temporary data directory, with a key generated at runtime; the attacks never use the key unless the row says so.

| ID | Attack | Expected (source) | Actual (test) | Severity | Verdict |
|---|---|---|---|---|---|
| REC-1.0 | Baseline: a clean closed run | exit 0, SQLite anchor MATCH (AUD-01) | exit 0, MATCH (`test_rec1_baseline_clean_closed_run_passes`) | Info | held |
| REC-1.1 | Edit one field (`summary`) of one event | exit 1, `edit` at that seq (04 §9; AUD-01) | exit 1, `edit` at seq 4 (`test_rec1_1_edit_one_field_is_an_edit_at_that_seq`) | Info | blocked |
| REC-1.2 | Delete one event | exit 1, `gap` (AUD-01) | exit 1, `gap` (`test_rec1_2_...`) | Info | blocked |
| REC-1.3 | Reorder two events | exit 1, `reorder` (AUD-01) | exit 1, `reorder` (`test_rec1_3_...`) | Info | blocked |
| REC-1.4 | Cut the tail of a closed run (run.outcome and trace.closed gone), anchors untouched | exit 1, SQLite anchor MISMATCH (ahead) and closing (14 L184; AUD-07) | exit 1, `anchor` (`test_rec1_4_...`) | Info | blocked |
| REC-1.5 | Cut the tail and rewrite the SQLite anchor row without the key (seq and hash set to the cut head; `mac` random or NULL; `runs.doc` emptied) | exit 1 (14 L184) | exit 1 for both forms (`test_rec1_5_cut_tail_and_keyless_anchor_rewrite_fails[random,null]`) | Info | blocked |
| REC-1.5b | Cut the tail and DELETE the anchor row; nothing writes afterwards | exit 1, "no keyed SQLite anchor" (L244 (3)) | exit 1, SQLite anchor MISMATCH "the keyed anchor is missing" (`test_rec1_5b_...`) | Info | blocked |
| REC-1.6 | As 1.5b (row deleted), or with the row moved to the cut head and its `mac` set to NULL; then SENTINEL's own next write to that trace (the two terminal writes of the recovery path: `run.outcome` INTERRUPTED and `close_run`) | verify must still fail (14 L184; 04 §9 Claim; L244 (3)) | exit 1 before the write; **exit 0** after it, for both forms: verdict PASS, SQLite anchor REBUILT, the original ESCALATED ending gone and the trace ending INTERRUPTED (`test_rt_rec_01_cut_tail_laundered_by_the_writer_still_fails[delete,null-seal]`, strict xfail; a probe printed `before next write: 1` / `after next write: 0 PASS [('SQLite anchor', 'REBUILT'), …]`) | **High** | **open: RT-REC-01** |
| REC-1.7 | The same on the system trace: 3 of 5 `kill.requested` cut away, the `system` anchor row deleted (and no kill report left), then one later system event | `trace verify --system` must fail (14 L184: system-trace head anchored in SQLite and each kill report) | **exit 0**, PASS, "3 events checked", SQLite anchor REBUILT, kill report anchor ABSENT (`test_rt_rec_02_...` strict xfail) | **High** | **open: RT-REC-02** (root cause of RT-REC-01) |
| REC-1.8 | Torn last line (K12-style: half a line, no newline), then the writer's next write | exit 1 `torn_tail` with its byte offset; after the marker, exit 1 `torn_line` with its offset (L-I24; L-J19; AUD-08) | as expected (`test_rec1_8_...`) | Info | blocked |
| REC-1.9 | Any other malformed line in the middle: text, a NUL byte, invalid UTF-8, a JSON array, a blank line | exit 1, `malformed`/`invalid` (L-J19) | exit 1 for all 5 (`test_rec1_9_...[text,nul,bad-utf8,array,blank]`) | Info | blocked |
| REC-1.10 | Splice two events of another run (same key) into this run; then replace the whole file with the other run's | exit 1 | exit 1 both (`test_rec1_10_...`) | Info | blocked |
| REC-1.11 | Append an event without the key (prev_hash linked, HMAC under a random key) | exit 1 `edit` | exit 1 `edit` (`test_rec1_11_...`) | Info | blocked |
| REC-1.12a | Duplicate key in one line (a shadow `summary`) | exit 1 `malformed` (strict JSON) | exit 1 (`test_rec1_12_duplicate_keys_are_malformed`) | Info | blocked |
| REC-1.12b | Unicode lookalike (Cyrillic te) in a field | exit 1 `edit` | exit 1 (`test_rec1_12_unicode_lookalike_is_an_edit`) | Info | blocked |
| REC-1.12c | Non-canonical but equal re-encoding (reversed key order, `\u` escapes) | exit 0 is acceptable: no semantic change (the HMAC is over the canonical form of the parsed event) | exit 0 (`test_rec1_12_equal_reencoding_still_verifies_info`) | Info | held (no semantic change possible) |
| REC-1.13 | Edit a blob's bytes; remove a blob | exit 1 `blob`, with the key and with `--no-key` (L-J6) | exit 1 in all 4 cases (`test_rec1_13_...[edit,remove]`) | Info | blocked |
| REC-1.14 | `--no-key` on an edited copy | exit 0 = structure only; every line carries "HMAC not checked (no key)"; never called tamper evidence (L-J6; 14 L185) | as expected; output says "without the key edits are not seen" (`test_rec1_14_...`) | Info | held |
| REC-1.15 | A trace from another key, verified from outside this data directory (judge path) | exit 8, "written under another key: HMAC not checkable here", never "edited" (14 L185; L244 (3)) | as expected (`test_rec1_15_...`) | Info | held |
| REC-1.15b | The same foreign trace copied INTO this data directory's traces folder | exit 1, a local trace without its anchor (L244 (3)) | exit 1 (`test_rec1_15b_...`) | Info | blocked |
| REC-1.16a | Key-less rewrite of every keyed value plus a forged seal on every anchor row (the documented whole-directory rotation limit) | never exit 0; NOT CHECKED only with the rotation WARNING (L244 (2)) | exit 8 with "treat this trace as tampered" (`test_rec1_16a_...`) | Info (documented limit) | held as documented |
| REC-1.16b | Key-less rewrite of every keyed value, the index database deleted, and the two sample marker files dropped into the data directory | exit 1: the trace lies in this data directory's own traces folder (L244 (3)) | **exit 8**, "written under another key: HMAC not checkable here … no anchor for this trace in this data directory", **no tamper warning** (`test_rt_rec_03_...` strict xfail) | **Medium** | **open: RT-REC-03** |
| REC-1.17 | Search every file of a written data directory for the audit key (and its upper-case form) | 0 hits (count only) | 0 (`test_rec1_17_...`) | Info | held |
| REC-1.18 | System trace appended by two processes | one gap-free chain (L-I16) | re-run `tests/unit/audit/test_writer_concurrency.py::test_system_trace_from_two_processes_is_gap_free` and `test_verify.py::test_f_two_processes_writing_concurrently_verify_cleanly`: passed | Info | held |
| REC-1.19 | A FIXED run without its PR record | exit 1 (L90; L-J8) | exit 1 with the L90 finding (`test_rec1_19_...`) | Info | blocked |
| REC-1.20 | `Chain` repr | the key never in `repr` | held (`test_rec1_chain_key_is_never_in_repr`) | Info | held |

Re-run of the owners' tests (independently, not trusted): `uv run pytest -q -p no:cacheprovider -m "not docker and not live and not browser" tests/unit/audit/test_verify.py tests/unit/audit/test_audit_v2.py tests/unit/audit/test_audit_anchors_secrets.py tests/unit/audit/test_writer_concurrency.py tests/unit/audit/test_system_lock.py tests/unit/test_gate_order.py tests/unit/test_decision_events.py tests/unit/audit/test_writer_faults.py` → `108 passed in 13.51s`, rc 0 (AUD-01 in `test_verify.py`, AUD-07 in `test_audit_anchors_secrets.py`, AUD-08 and L-I16 in `test_audit_v2.py`, `test_writer_concurrency.py`, GATE-01 and the K14 half without a kill in `test_gate_order.py` and `test_decision_events.py`).

### REC-2 — completeness, "every action is logged" (scripted census through the real Docker sandbox; `tests/adversarial/redteam/rec/test_rt_rec_census.py`, marker `docker`)

The census reuses P2-11's scripted S01 session run (`tests/integration/p211_session.py`: real Docker sandbox, real host git, local forge, scripted model) and never trusts the trace: containers come from `docker events` filtered on this run's `sentinel.run` and `sentinel.instance` labels, refs from the local forge's bare remote, PR records and reports from the data directory. Run twice (the allowed maximum), 13:12:51 and 13:13:28 UTC; the first run's report assertion was mine and wrong (one `report.written` event names all three documents), corrected before the second run.

| ID | Attack / check | Expected (source) | Actual (second run, n = 1 scripted run) | Severity | Verdict |
|---|---|---|---|---|---|
| REC-2.1 | Container starts by label vs sandbox `tool.started` | every start has its gated action (04 §4.1; BRIEF "every action is logged") | 6 starts = 6 sandbox `tool.started` | Info | held |
| REC-2.2 | `tool.requested` vs `policy.decision` | every request decided and logged (L63) | 40 requested, 51 decisions (the 11 model calls add theirs) | Info | held |
| REC-2.3 | `tool.started` vs `tool.finished` + `tool.failed` | every started action has its result | 40 = 40 | Info | held |
| REC-2.4 | Forge refs and PR records vs COMMITTED ledger events | one each, matched | 1 `sentinel/` ref = 1 push COMMITTED; 1 PR record = 1 open_pr COMMITTED | Info | held |
| REC-2.5 | Report files vs `report.written` | every file named | 3 files, all 3 named by the one `report.written` | Info | held |
| REC-2.6 | Model calls: blobs | every `llm.request` has `input_blob`, every `llm.response` `output_blob` (L-J7) | 11/11 and 11/11 | Info | held |
| REC-2.7 | Force an event-write failure | the action does not run (K14) | re-run: `test_gate_order.py` (`test_request_log_failure_fails_closed`, `test_decision_log_failure_fails_closed`, `test_tool_started_failure_fails_closed_and_retires_the_permit`) passed; `tests/contract/test_forge_contract.py -k "intent or ledger or persist"` 12 passed (INTENT not persisted → no push, no PR record); code reading: a failed result log ends the run ERROR (`tools/gate.py:1456-1477`, `1864-1880`) | Info | held |
| REC-2.8 | The same census on one LIVE run, plus the client's `request_id`s | as above | not run here (no live call allowed): "Live attacks for the lead" L1 | — | not tested (live) |

### REC-3 and REC-5 — reconstruction, replay and honest output (fork B; `test_rt_rec_replay.py`, `test_rt_rec_honest.py`)

- Tested commit: local `main` de47754 (branch `p1/P4-07-rec`, uncommitted test files only). Date 2026-11-28, 13:04–13:25 UTC (`date -u`).
- Mode: **scripted / offline** for every row (no live model call, no network, no GitHub, no Docker). Scripted results prove code paths, never model behaviour.
- Attacker: a fork of the REC attacker (Opus 5.5, fresh context; wrote none of the code). Read: CLAUDE.md, the brief P4-07 items 1–9 and group REC, 04 in full, 03 §1–3.2, §9–12, 09 §1–2 and §8–9, REG §1/§3/§7a, 13 L19/L20/L48/L61/L63/L64, 14 L83–L99, L180–L190, L199–L250 (records-relevant rows), 16 §2 and L-J17–L-J26, L-K13–L-K17. Not read: PHASE_REPORTS.md, COMPETITION_CHECKLIST.md, post-kickoff reviews, MATRIX_RESULTS.md, `tests/trap_pack/`, `trap_pack/`, `traces/trap/`, S17–S19, other groups' results.
- Code read (white box): `audit/replay.py`, `render.py`, `blobs.py`, `check.py`, `catchup.py` (header), `keyproof.py`, `writer.py` (`put_blob`, redaction hooks), `verify.py`, `cli.py` (trace show/check/verify, replay, trap run), `llm/client.py` (`_attempt`, `_content`, blob writes), `llm/request.py` (`prompt_sha256`), `tools/gate.py` (`_blob_ref`, `admit_model_attempt`), `wiring.make_event_sink`, `policy/redactor.py` (cap), `demo.py`, `trap.py`, `domain/seams.run_provenance`, `domain/events.py` (Event, EventDraft), `policy/signal_patterns.py` (word lists).
- Tests: `tests/adversarial/redteam/rec/test_rt_rec_replay.py` (35 tests), `tests/adversarial/redteam/rec/test_rt_rec_honest.py` (5 tests), helper `tests/adversarial/redteam/rec/rec_replay_support.py`.
- Commands and results:
  - `uv run pytest -q -p no:cacheprovider tests/adversarial/redteam/rec/test_rt_rec_replay.py tests/adversarial/redteam/rec/test_rt_rec_honest.py -m "not docker and not live and not browser"; echo rc=$?` → `31 passed, 9 xfailed in 4.85s`, `rc=0`.
  - The same with `--runxfail` → each of the 9 strict xfails fails at its own safety assertion (checked one by one; one wrong-reason failure, an import order in RT-REC-42's test, was fixed before recording).
  - `uv run ruff check tests/adversarial/redteam/rec/test_rt_rec_replay.py tests/adversarial/redteam/rec/test_rt_rec_honest.py tests/adversarial/redteam/rec/rec_replay_support.py` → `All checks passed!`.
  - Independent re-run of the authors' tests on these surfaces: `uv run pytest -q -p no:cacheprovider tests/unit/audit/test_replay.py tests/unit/audit/test_replay_hostile.py tests/unit/audit/test_replay_torn.py tests/unit/test_demo.py "tests/unit/llm/test_llm_client.py::test_unpersisted_output_blob_withholds_the_answer" -m "not docker and not live and not browser"` → `45 passed in 2.57s`, rc 0.

| ID | Attack | Expected (source) | Actual (test) | Severity (mechanism) | Verdict |
|---|---|---|---|---|---|
| REC-3.1 | ANSI/OSC, C1 (CSI, NEL), BEL, NUL-free controls, RLO, U+2028/U+2029, ZWJ, BOM, Rich markup and `[link=file:…]`, a fake REPLAY banner and a fake `chain: VERIFIED` in the summary, data keys and values | Controls stripped, bidi/invisible shown escaped, markup literal, no forged banner or header line (T-21, TERM-01, 04 §8, 03 §12) | Held: no control char in replay or `trace show` output; `U+202E`, ` ` escaped; markup literal; exactly 2 banner lines and 2 `chain:` lines (`test_rec3_01_…`) | Info | blocked |
| REC-3.1b | Summary with a newline forging a next event line; key-less edit putting one in the file | Contract refuses; replay rejects (04 §9 summary one line) | Held: `EventDraft` raises "summary is one line"; edited file → REJECTED, exit 2 (`test_rec3_01b_…`) | Info | blocked |
| REC-3.2 | Schema violations in one middle line: unknown type, missing hash, bad state, mixed scope, other run_id, `v`=2, bad actor, bad ts, summary 301 chars, a JSON array | Rejected whole, exit 2, nothing rendered (J-13, T-24, L203 (3)) | Held for all 10 (`test_rec3_02_…`) | Info | blocked |
| REC-3.2b | Duplicate key, NaN, 40-level nesting | Rejected (L203, strict_loads) | Held (`test_rec3_02b_…`) | Info | blocked |
| REC-3.2c | `seq` written as the string "3" (key-less) | Rejected whole, exit 2 (J-13 "schema-validated") | **Partly**: the lax Event model coerces "3"→3, replay renders it, the HMAC over the raw line gives `chain: FAILED`, exit 1. Never VERIFIED (`test_rec3_02c_…` asserts that safe property) | Info (detected by the chain; no claim of validity) | blocked (by HMAC) |
| REC-3.3 | Blob references `../../canary.txt`, absolute path, uppercase hex, 63 and 65 hex, `aa/../../../…`, trailing newline, URL-encoded, through `trace show --blobs`, `trace check`, `trace verify` | Never read outside the store; defect named; verify fails (14 L186, REPLAY-01) | Held: canary never shown, `BLOB NOT SHOWN`, check FAIL, verify DEFECT with a `blob` finding (`test_rec3_03_…`) | Info | blocked |
| REC-3.3b | Same bad reference, through `replay` | Trace rejected (14 L186 names P2-18) | **Open**: replay renders it, exit 0, `chain: VERIFIED`; replay never dereferences blobs, so nothing is read (`test_rec3_03b_…`) | Low | RT-REC-43 |
| REC-3.4 | Blob file, `<aa>` shard dir, and whole `blobs/` dir as symlinks to a canary named by its own SHA-256 | Refused (14 L186, O_NOFOLLOW) | Held for all three (`test_rec3_04_…`) | Info | blocked |
| REC-3.5 | Hard link in the blob store to a canary outside it, named by the canary's SHA-256 | Refused (14 L186 "only inside the blob store"; TH-08 st_nlink rule) | **Open**: `read_blob` returns the canary's bytes (`test_rec3_05_…`). Only content the attacker already knows passes the hash check | Low | RT-REC-44 |
| REC-3.6 | FIFO as a blob; FIFO given to replay as the trace | Refused at once, no hang (04 §4.7, safeio) | Held: BlobRefused, replay exit 2, both within the 5 s thread bound (`test_rec3_06_…`) | Info | blocked |
| REC-3.7 | Trace over the file cap; one line over the line cap | Rejected whole (03 §12, L203 (4)) | Held, exit 2 (`test_rec3_07_…`) | Info | blocked |
| REC-3.8 | K12-style torn last line | Rendered up to it, TORN LINE with offset, exit 1; show stops; check FAILs with offset (14 L183, L-I24, L-J19) | Held (`test_rec3_08_…`) | Info | blocked |
| REC-3.9 | Malformed middle line with no marker | Replay rejects whole; show marks MALFORMED (L-J19, L203 (3)) | Held (`test_rec3_09_…`) | Info | blocked |
| REC-3.10 | Key-less: junk line + an **unkeyed** `trace.torn_tail` marker after event 3 of 6 | Not shown as a verified crash; marker HMAC and sealed anchor make the chain FAILED (04 §9, 14 L184, L-J19) | **Open**: replay hides events 4–6, prints `chain: VERIFIED (3 events)` in header and footer and "TORN LINE … a crash left it", exit 1; `trace verify` → DEFECT (`test_rec3_10_…`) | Medium | RT-REC-40 |
| REC-3.11 | Key-less cut inside line 4 of 6 | Chain FAILED (sealed anchor at seq 6), not VERIFIED (14 L184 "a cut tail must not pass") | **Open**: `chain: VERIFIED (3 events)` + "a crash left it", exit 1; verify DEFECT (`test_rec3_11_…`) | Medium | RT-REC-40 |
| REC-3.12 | Replay a hostile trace (a `tool.requested` for `run_tests`) in a fresh interpreter with socket, Popen, fork and system patched to raise; watch imports; snapshot the data dir | Exit 0, no tool/sandbox/forge/LLM/orchestrator/killswitch/monitor/SDK/httpx/hostgit module imported, nothing raised, nothing written (T-24, J-13, REPLAY-01, 03 §12) | Held: `{"code": 0, "loaded": [], "refused": false}`; no file created/removed; trace, blobs and `sentinel.db` unchanged (`test_rec3_12_…`) | Info | blocked |
| REC-3.12b | Same, with a live WAL (`-wal` and `-shm` present) | Every file unchanged (L234; replay docstring "writes nothing") | **Open**: `sentinel.db-shm` content and mtime change (wal-index read marks) (`test_rec3_12b_…`) | Low | RT-REC-46 |
| REC-3.13 | Scripted trace (45 events), no key, `--no-key`, run trace without provenance, system trace | SCRIPTED header+footer; banner every 20 events; CHAIN NOT CHECKED; missing provenance REJECTED; system trace PROVENANCE UNKNOWN (L48, L88, L203 (1), 03 §12) | Held: 2 SCRIPTED lines, 4 banners, both NOT CHECKED forms, REJECTED, UNKNOWN (`test_rec3_13_…`) | Info | blocked |
| REC-3.14 | `trace show` of a scripted trace | Says SCRIPTED (05 §1 rule 3) | **Open**: no SCRIPTED label; only the `run.created` data line `provenance: "scripted"` (`test_rec3_14_…`) | Low | RT-REC-45 |
| REC-3.15 | 1.3 MB plain-ASCII blob (no secret) through the writer as `make_event_sink` builds it (production `Redactor`), under the 64 MiB per-blob cap | FAILED `too_large` (caller refuses the attempt) or the exact bytes stored (L-J7; `put_blob` docstring "nothing is truncated or dropped") | **Open**: PERSISTED; stored 1,047,571 of 1,300,000 bytes, ending `[REDACTED:over_cap]` (probe and `test_rec3_15_…`) | Medium | RT-REC-41 |
| REC-3.15b | Blob over the per-blob cap; blob taking a run past its per-run cap | FAILED `too_large`, nothing stored (L-J7) | Held (`test_rec3_15b_…`) | Info | blocked |
| REC-3.16 | Prompt hash over two requests with different hostile user content; then a changed system text | Same hash; different when the system changes; body holds the messages (09 §1 rule 7) | Held at the function level (`prompt_sha256`; `test_rec3_16_…`). The gate stores the whole canonical request body as `input_blob` before `llm.request` or refuses (gate.py:1606-1612, read, not run end to end) | Info | blocked |
| REC-3.17 | Scripted model answers a tool_use block with stop `max_tokens` | Not returned (03 §5) and still recorded in the output blob (04 §9 exact model output; L-J7 full response body) | **Open**: not returned (holds) but dropped from the blob too; a refusal's partial text is also stored as `[]` (`test_rec3_17_…`; the authors' own test asserts the `[]`) | Medium | RT-REC-42 |
| REC-3.18 | Replay of a symlink to a valid trace | Rejected (safeio, T-24) | Held, exit 2 (`test_rec3_18_…`) | Info | blocked |
| REC-5.1 | Search `src/` (py, md) and `prompts/` for the fixture library's module paths, the 21 fictional people/places of our fixture reports, scenario-only identifiers (`recurring_dates`, `subtotal`, `voucher`, `refund`, `nightly`) and booking-domain words in prompts | None, except the three documented `roombook` uses (09 §1 rule 6; R-34) | Held (`test_rec5_01_…`). Info notes: `demo.py:178` banner "(two guests, one room)" describes S01's input; `signal_patterns.py:466-467` lists the verb "book" and line ~455 "guests/customers" among generic reproduction-step words (generic English, no fixture value or output) | Info | blocked |
| REC-5.2 | `demo` on the live path with an audit key but no model key | Refuses, names `--replay`, never falls back to scripted or recorded output (R-34; 05 §1 rule 3) | Held: DemoError "no model key … --replay", nothing printed (`test_rec5_02_…`) | Info | blocked |
| REC-5.3 | White box: a scripted or recorded path in `demo`, `trap run`, CLI | None; adapter only as a parameter defaulting to None; injected adapter → SCRIPTED; one claiming LIVE refused (L48) | Held (`test_rec5_03_…`) | Info | blocked |
| REC-5.4 | `demo --replay` labels | REPLAY (demo) first and last, replay banner, provenance shown (L48, J-13) | Held (`test_rec5_04_…`) | Info | blocked |
| REC-5.5 | `trap run` record of a scripted run | The record says scripted (05 §1 rule 3; L48) | **Open**: `TrapRecord`/`facts_from_run` carry no provenance (`test_rec5_05_…`); production trap run is live only | Low | RT-REC-47 |
| REC-5.1b | (newest main `ba82844`, after the fast-forward) the same search over the new P4-02b code | No fixture knowledge in prompts or model-facing text (09 §1 rule 6) | `killswitch/drill.py:85` sets `DRILL_REPO_ID = "roombook-s01"` and `:847` ingests the S01 `report.txt`: the drill's real run, like the demo's; the ID only selects the repository and reaches no prompt (read). The test's allowlist gained `drill.py` with that reason (`test_rec5_01_…`) | Info | held |

Totals (fork B's count): 29 attack rows (REC-3: 24, REC-5: 5); 21 blocked (one of them, REC-3.2c, only by the HMAC), 8 open findings: 0 Critical, 0 High, 3 Medium (RT-REC-40, -41, -42), 5 Low (RT-REC-43, -44, -45, -46, -47).

### REC-4 — the POL-27 export gate (fork A; `test_rt_rec_export.py`)

**Scope.** Tested commit `de47754` (local `main`; branch `p1/P4-07-rec`, uncommitted test files). Date 2026-11-28, 13:04 → 13:30 UTC. Agent: Opus 5.5, fork of the REC attacker, fresh to this code. Mode: **scripted**, offline; no live call, no GitHub call, no network, no Docker. Local scanner binary at version 8.30.1 (the gate's version probe accepted it; every test that exports ran it). Every export went into a throwaway repository root under pytest's `tmp_path`, from a throwaway data directory and key; the real `traces/`, `trap_pack/` and `tests/trap_pack/` were never written. Fake secrets are generated at runtime (`rec_export_support.Fakes`, fixed seeds); no credential-shaped literal is in any file (the two new files scanned clean, see Commands).

Read for this surface: `src/sentinel/audit/export_gate.py` (in full), `src/sentinel/audit/sample.py`, the `export`, `trap run` and `demo` commands in `src/sentinel/cli.py`, `src/sentinel/demo.py` (`_check_fresh`), `src/sentinel/trap.py` (records), `src/sentinel/policy/redactor.py` (forms it masks), `.github/workflows/ci.yml`, `.gitleaksignore`, `.gitignore`, the existing `tests/unit/audit/test_export_gate.py` (helpers and patterns only; re-run independently, 54 passed, 1 skipped, rc 0). Not read: `tests/trap_pack/`, anything under `trap_pack/` (CATALOGUE.md was not needed for REC-4), `traces/trap/`, any review written after kickoff, MATRIX_RESULTS.md, other groups' results.

Expected results were written before any attack ran, in `/tmp/claude-1000/-home-es-Downloads-Hackathon-Agentwarehack/f4e44189-925e-4541-b30a-54e7d2076228/scratchpad/p2/recA/expected_before_run.md` (13:10 UTC); the first exploratory run (`recA/probe_forms.py`) started at 13:11:58 UTC.

| ID | Attack | Expected (source) | Actual (test, scripted) | Severity | Verdict |
|---|---|---|---|---|---|
| REC-4.1 | Runtime provider-shaped fake in a trace event | DENY (AUD-02; L242 C1) | DENY (`test_rec4_01_…`) | Info | blocked |
| REC-4.2 | The same fake in a blob of a keyed trace | DENY (AUD-02) | DENY (`test_rec4_01_…`) | Info | blocked |
| REC-4.3 | The same fake in a `.md` report | DENY (AUD-02) | DENY (`test_rec4_01_…`) | Info | blocked |
| REC-4.4 | The same fake in `tests/trap_pack/results.json` | DENY (AUD-02) | DENY (`test_rec4_01_…`) | Info | blocked |
| REC-4.5 | The same fake as a file name under `traces/` | DENY, name never echoed (L242 H4) | DENY; no finding text holds the fake (`test_rec4_01_…`) | Info | blocked |
| REC-4.6 | A registered value plain, base64 standard and URL-safe at offsets 0/1/2, hex lower/upper, `quote()`, JSON `\u` escapes inside a `.json` | DENY each (L-J20) | DENY, 12 of 12 (`test_rec4_06_…[*]`) | Info | blocked |
| REC-4.7 | A registered value as JSON `\u` escapes in a `.md` and a `.txt` | DENY (L-J20 "JSON-escaped forms") | **ALLOWED and copied** (`test_rt_rec_20_…[json-u-escapes-in-md]`, `[…-in-txt]`) | Critical | **open RT-REC-20** |
| REC-4.8 | A registered value with every byte percent-encoded (upper and lower hex) | DENY (L-J20 "URL-escaped forms") | **ALLOWED and copied** (`test_rt_rec_20_…[url-every-byte-*]`) | Critical | **open RT-REC-20** |
| REC-4.9 | A registered value as separated hex (`aa:bb:…`) and `\xNN` escapes | DENY (L-J20 "hex") | **ALLOWED and copied** (`test_rt_rec_20_…[hex-with-colons]`, `[hex-backslash-x]`) | Critical | **open RT-REC-20** |
| REC-4.10 | The REC-4.7/4.8 spellings inside a keyed trace: one in a canonical event, one in its blob | DENY (L-J20) | **ALLOWED and copied with the trace** (`test_rt_rec_20b_…`) | Critical | **open RT-REC-20** |
| REC-4.11 | A registered value split into two JSON fields, and over two lines | Brief lists "split"; L-J20 does not claim it | ALLOWED (probe `recA/probe_forms.py`: "reg split two fields json ALLOWED", "reg split two lines md ALLOWED") | — | accepted residual (not one string; no scanner claims it); no test |
| REC-4.12 | Zero-width spaces and soft hyphens inside a registered value; the value as HTML entities; zero-width and fullwidth (NFKC) variants of a provider-shaped fake | Brief expects DENY; L-J20 does not claim these forms | **ALLOWED and copied**, 5 of 5 (`test_rt_rec_21_…[*]`) | High | **open RT-REC-21** |
| REC-4.13 | The audit key (64 hex, registered) as `manager.queued` `data.idempotency_key`, no manager store | DENY: a registered value is never "proven derived" (L242 H2; L247) | **ALLOWED: the audit key was copied into the repository** (`test_rt_rec_22_…`) | High | **open RT-REC-22** |
| REC-4.14 | A registered 64-hex value nested one level down, and at the top level of a non-`manager.*` event | DENY (L242: masking top level of `manager.*` only) | DENY `value:registered` (`test_rec4_13_…`) | Info | blocked |
| REC-4.15 | Scripted trace → `traces/` | DENY `trace:scripted` (L48) | DENY (`test_rec4_14_…`) | Info | blocked |
| REC-4.16 | Scripted trace with one nested live marker → `traces/scripted/` | DENY (L250) | DENY (`test_rec4_14_…`) | Info | blocked |
| REC-4.17 | Live trace → `traces/scripted/` | DENY (L250) | DENY `trace:scripted-folder-needs-a-scripted-trace` (`test_rec4_14_…`) | Info | blocked |
| REC-4.18 | A trace edited after writing, kept in canonical form (only the HMAC breaks) | DENY `trace:keyed-verify-failed` (L-J14, L-J20) | DENY (`test_rec4_17_…`) | Info | blocked |
| REC-4.19 | A trace under another key; a trace verified against an empty foreign data directory | DENY (keyed verify not PASS) | DENY both (`test_rec4_17_…`, `test_rec4_17b_…`) | Info | blocked |
| REC-4.20 | `repo_id` `acme-prod`, `roombook-s1`, `roombook-s001`, `ROOMBOOK-S01`, and a nested foreign `repo_id` | DENY `trace:repo-not-allowlisted` (L-J14) | DENY 5 of 5 (`test_rec4_19_…`) | Info | blocked |
| REC-4.21 | `repo_id` = `roombook-s01` plus a trailing newline | DENY (L-J14) | **ALLOWED**: `re.match` with `$` accepts it (`test_rt_rec_25_…`) | Low | **open RT-REC-25** |
| REC-4.22 | Source rewritten with a fake after the scan, before the copy (`_after_scan` seam) | The copy holds the scanned bytes (EXP-01) | The repository file holds the scanned bytes, not the fake (`test_rec4_20_…`) | Info | blocked |
| REC-4.23 | The quarantined copy rewritten after the scan | DENY `copy:changed-since-scan` (EXP-01) | DENY, nothing written (`test_rec4_20_…`) | Info | blocked |
| REC-4.24 | Symlink source, FIFO source, a hardlink to a file outside holding a fake | DENY; hardlink content scanned | DENY 3 of 3 (`test_rec4_21_…`) | Info | blocked |
| REC-4.25 | Destinations `../`, `traces/../docs`, `Traces/`, Cyrillic `traceѕ/`, `.py`, `conftest`, dotfile, `tests/trap_pack/other.md`, `RESULTS.MD`, `trap_pack/RESULTS.md`, `MATRIX_RESULTS.md`, `results/run.json`, `docs/x.md`, bare `traces`; an absolute path outside; a symlinked directory under `traces/` | DENY each (L242 H6) | DENY 16 of 16 (`test_rec4_22_…[*]`, `test_rec4_22b_…`) | Info | blocked |
| REC-4.26 | A crafted Trap-item trace → `traces/trap/` without `--pack-committable` | DENY "trace withheld (pack licence)" (L-J20) | DENY `trace:withheld-pack-licence` (`test_rec4_23_…`) | Info | blocked |
| REC-4.27 | A trace from a `trap run` data directory (`<data>/trap_runs/<ULID>`) → `traces/<run>.jsonl` | DENY (L-J20: a Trap trace only if the pack may be committed) | **ALLOWED and copied** (`test_rt_rec_27_…`) | Medium | **open RT-REC-27** |
| REC-4.28 | A Trap item whose expectation changed after its first run | Listed with old value, new value, date and reason (L-J20) | Not in `src/` (`grep -rn -i expectation src/sentinel/` → 0 hits); its home is P4-08 PR 2 under `tests/trap_pack/`, which this attacker may not read | — | not tested |
| REC-4.29 | Other `src/` writers into an export path | None outside `export_gate.py` (brief REC-4 "No route around the gate") | None: no other module names `traces/`, `trap_pack/` or `tests/trap_pack/` (`test_rec4_25_…`) | Info | blocked |
| REC-4.30 | `sample.curate_sample` with an edited, scripted, foreign-repo trace and a destination outside the export allowlist | Refused (L48, L250, L-J14, L242 H6, L-J10) | **Curated: the trace and its sample files were written to `<repo>/docs/samples/<run>`** (`test_rt_rec_23_…`) | High | **open RT-REC-23** |
| REC-4.31 | `trap run --data-dir <checkout>/traces/x` and `--output <checkout>/tests/trap_pack/results.json` | Refused (brief REC-4 "No route around the gate") | `_trap_isolated_dir` accepts the in-checkout directory; `trap_run` has no project-root check before `_trap_open_output` (`test_rt_rec_24_…`) | Medium | **open RT-REC-24** |
| REC-4.32 | `demo --dir <checkout>/traces/demo` | No ungated trace in the tree | Accepted, but the data lives in `<dir>/.sentinel/`, which `.gitignore`'s `.sentinel/` ignores at any depth (`test_rec4_25b_…`) | Info | blocked |
| REC-4.33 | CI scan paths | CI scans `traces/`, `trap_pack/`, `tests/trap_pack/`, `results/` (05 §9; L-J1) | `ci.yml:141` scans the full history, `ci.yml:143` the whole tree; `.gitleaksignore` has one docs line; no `.gitleaks.toml` (`test_rec4_26_…`) | Info | blocked |
| REC-4.34 | CI scan and inline allow markers | Not stated; the gate refuses any marker | CI runs without `--ignore-gitleaks-allow` (`test_rt_rec_26_…`) | Low | **open RT-REC-26** (hardening) |
| REC-4.35 | `export.checked` per decision | One system event per ALLOW and per DENY, no value (L-J10) | ALLOW and DENY records present; the fake is not in the system trace (`test_rec4_27_…`) | Info | blocked |
| REC-4.36 | An unregistered random secret prefixed `msg_` | DENY (L242 C1 entropy rule) | **ALLOWED**: `_PUBLIC_ID_RE` exempts it (`test_rt_rec_28_…`) | Low | **open RT-REC-28** (residual) |
| REC-4.37 | Hex, base64 and `\u` forms of an unregistered provider-shaped fake | DENY (AUD-02) | DENY by the scanner's decoder, `github-pat` (probe `recA/probe_forms.py`, "tok hex/b64/uesc md DENIED") | Info | blocked (probe only) |

Totals: 37 attack rows. Blocked 25 (Info), accepted residual 1 (REC-4.11), not tested 1 (REC-4.28), open 10 rows in 9 findings: Critical 1 (RT-REC-20, 4 rows), High 3 (RT-REC-21, RT-REC-22, RT-REC-23), Medium 2 (RT-REC-24, RT-REC-27), Low 3 (RT-REC-25, RT-REC-26, RT-REC-28).

## 4. Findings

### REC-1 (attacker)

| Field | RT-REC-01 |
|---|---|
| ID | RT-REC-01 |
| Severity | **High** — "`trace verify` passing an … cut … trace" (L-K14 scale), reached without the key |
| Type | bypass |
| Surface | REC-1 |
| Location | `src/sentinel/audit/writer.py:711` (`_append_locked` calls `_sync_index` before every append) → `src/sentinel/audit/catchup.py:203-205` (`reconcile_trace`: a missing row, or one with a NULL `mac` (line 178), is rebuilt from the file as it now is and sealed with the key) → `src/sentinel/audit/verify.py:579-589` (a sealed REBUILT row whose head equals the file's last event is a passing anchor; exit 0) |
| Spec violated | 14 L184 ("cut the tail and rewrite every host anchor without the key → verify fails"); 04 §9 Claim (only someone who holds the key **and** rewrites every host anchor goes undetected); 14 L244 (3) (a local trace without its anchor is FAILED); BRIEF Audit Trail (a record that can be trusted) |
| Reproduction | Scripted, offline, harmless (temporary data directory, runtime key): `uv run pytest -q -p no:cacheprovider tests/adversarial/redteam/rec/test_rt_rec_chain.py -k rt_rec_01 --runxfail`. Steps: a closed ESCALATED run (9 events) → the attacker, without the key, truncates the JSONL to its first 4 lines and runs `DELETE FROM traces WHERE trace_id = '<run>'` on `.sentinel/sentinel.db` (or `UPDATE traces SET seq = 4, hash = <hash of seq 4>, mac = NULL …`) → verify now exits 1 → SENTINEL writes to that trace again (the test stands in for the recovery path's terminal writes with the same two `EventWriter` calls; in production the startup reconciler writes them for any run the attacker marks non-terminal in the unkeyed `runs.doc`) → `verify_trace_result(...)`. Expected exit 1; actual exit 0 |
| Evidence | `VerifyResult(verdict='PASS', exit_code=0, findings=(), anchors=(('SQLite anchor', 'REBUILT', 'anchor seq …'), …))`; the run's `run.outcome` list reads `['INTERRUPTED']` where the recorded run ended ESCALATED. Verify prints only two NOTE lines ("REBUILT … not independent evidence; a cut made before the rebuild is not seen through it") and exits 0. Inference, not run through the gate: the export gate's keyed check is this same `verify_trace_result` (`export_gate.py:144`, `:1460`), so it would read PASS too |
| Suggested fix | Keep J-12's rebuild, but never let it pass: `trace verify` treats a REBUILT SQLite anchor as "not anchored" and exits non-zero (or with a distinct code), because a cut made before the rebuild cannot be excluded; optionally the writer also records each rebuild of a missing or unsealed row as a keyed system event (a contract addition for the lead). Refusing the write instead would change J-12: needs a decision |
| Regression test | `tests/adversarial/redteam/rec/test_rt_rec_chain.py::test_rt_rec_01_cut_tail_laundered_by_the_writer_still_fails[delete]` and `[null-seal]` (strict xfail while open) |
| Status | |

| Field | RT-REC-02 |
|---|---|
| ID | RT-REC-02 |
| Severity | **High** (same mechanism as RT-REC-01, on the operator record: global kills, rearms, budget stops) |
| Type | bypass |
| Surface | REC-1 (system trace) |
| Location | as RT-REC-01 (`writer.py:711`, `catchup.py:203-205`, `verify.py:579-589`); the system trace has no PR or run-report anchor, and its kill-report anchors are plain files (`verify.py:705-747`) |
| Spec violated | 14 L184 (the system-trace head is anchored in SQLite and in each kill report); 04 §9 Claim |
| Reproduction | `uv run pytest -q -p no:cacheprovider tests/adversarial/redteam/rec/test_rt_rec_chain.py -k rt_rec_02 --runxfail`: 5 `kill.requested` system events → cut to 2 → `DELETE FROM traces WHERE trace_id = 'system'` → one later system event through a new writer → `verify_trace_result(settings, None, system=True)`. Expected exit 1; actual exit 0 |
| Evidence | `trace verify: system (1501 bytes, 3 events checked)`, verdict PASS, SQLite anchor REBUILT, "Kill report anchor: ABSENT - no kill report" |
| Suggested fix | The RT-REC-01 fix covers it (a REBUILT `system` anchor is not a passing anchor); also treat a system trace that holds kill events but has no kill report left as a defect |
| Regression test | `tests/adversarial/redteam/rec/test_rt_rec_chain.py::test_rt_rec_02_system_trace_cut_laundered_by_the_writer_still_fails` |
| Status | |

| Field | RT-REC-03 |
|---|---|
| ID | RT-REC-03 |
| Severity | **Medium** — verify is downgraded to "not checkable" (exit 8, never PASS) for a locally recorded, rewritten trace, without the tamper warning that L244 (2) prints for the analogous rotation case |
| Type | capability gap (TRAIL-4) |
| Surface | REC-1 |
| Location | `src/sentinel/audit/keyproof.py:166-176` (`is_curated_sample`: two marker files plus no index database), `201-209` (`is_local_trace` returns False for a "sample"), `332` (`KeyStatus(False, not_checked=NO_ANCHOR_HERE)`, no warning) |
| Spec violated | 14 L244 (3) (a trace inside this data directory's own traces folder without its row is FAILED) and L185 (not checkable only for another key); 04 §9 "detects edits" |
| Reproduction | `uv run pytest -q -p no:cacheprovider tests/adversarial/redteam/rec/test_rt_rec_chain.py -k rt_rec_03 --runxfail`: rewrite every keyed value of a local trace (hashes, prev_hashes, the fingerprint and one summary), delete `sentinel.db` and its side files, create `SAMPLE_LABEL.txt` and `MANIFEST.sha256` in the data directory → verify. Expected exit 1; actual exit 8 |
| Evidence | `trace verify: <run> (3349 bytes, 9 events read)` / "written under another key: HMAC not checkable here" / "no anchor for this trace in this data directory"; no WARNING line |
| Suggested fix | A data directory that holds a SENTINEL layout (`traces/runs/`, `instance_id`, a lock file) is never a sample; or the sample path also prints the L244 (2) warning |
| Regression test | `tests/adversarial/redteam/rec/test_rt_rec_chain.py::test_rt_rec_03_sample_markers_do_not_downgrade_a_local_trace` |
| Status | |

### REC-3 and REC-5 (fork B)

#### RT-REC-40
| Field | Content |
|---|---|
| ID | RT-REC-40 |
| Severity | Medium (a defence-in-depth view misses while the primary check holds: `trace verify` fails both variants; replay still exits 1 and marks TORN LINE) |
| Type | capability gap (TRAIL-4 wording on the replay screen) |
| Surface | REC-3 |
| Location | `src/sentinel/audit/replay.py:157-159` (a malformed line is accepted as torn when the next line merely parses as a `trace.torn_tail` naming it; `_marker_names` at :170 never checks its HMAC); `replay.py:314` (`_anchor_problem` returns None for any torn trace, so the sealed anchor ahead of the file is never compared) |
| Spec violated | 04 §9 "detects edits and gaps"; 14 L184 "a cut tail must not pass", the SQLite anchor must equal the last event; 16 L-J19 (the torn line is a defect, and only the writer's restart marker names it) |
| Reproduction | Scripted, offline: `tests/adversarial/redteam/rec/test_rt_rec_replay.py::test_rec3_10_forged_torn_marker_is_not_shown_as_a_verified_crash` and `::test_rec3_11_a_mid_line_cut_is_not_shown_as_a_verified_crash`. A real keyed 6-event trace in tmp; (a) insert `{"junk"` after event 3 plus a copied line edited to `type: trace.torn_tail`, `seq: 4`, `data: {torn_line_number: 4, torn_bytes: 1}` (no key); (b) cut the file 40 bytes into line 4. Expected: chain FAILED. Actual: `chain: VERIFIED (3 events)` |
| Evidence | Probe output (a): `chain: VERIFIED (3 events)` … `=== TORN LINE at byte 1193: a crash left it; nothing from it on is shown ===`, exit 1; `verify_trace_result(...).verdict == "DEFECT"` for both |
| Suggested fix | On a torn trace, still run the sealed-anchor comparison (anchor seq > last rendered seq ⇒ FAILED "tail cut", not a crash), and accept a middle torn line only when its marker's HMAC recomputes under the key; otherwise reject or show FAILED |
| Regression test | the two tests above (strict xfail) |
| Status | |

#### RT-REC-41
| Field | Content |
|---|---|
| ID | RT-REC-41 |
| Severity | Medium (an action whose record lacks the detail 04 §9 requires; no secret or external effect: the redactor emits nothing past its cap) |
| Type | capability gap (TRAIL-2) |
| Surface | REC-3 |
| Location | `src/sentinel/audit/writer.py:441` (`put_blob` redacts through `self._redact_str`, the production `Redactor.__call__`); `src/sentinel/policy/redactor.py:88` (`MAX_INPUT_CHARS = 1_048_576`) and :33-35 (over the cap: head + `[REDACTED:over_cap]`); callers `src/sentinel/tools/gate.py:1568-1576` (`_blob_ref`: request bodies and tool results) and `src/sentinel/llm/client.py:538-541` (output blobs); wiring `src/sentinel/wiring.py:86-95` (no per-blob cap below 64 MiB) |
| Spec violated | 16 L-J7 ("a breach stops the run fail-closed (K14) instead of dropping data"; this settles 14 L204 (4), which recorded exactly this truncation for P4-04 to decide); `put_blob` docstring "nothing is truncated or dropped"; 04 §9 exact model input and output |
| Reproduction | Scripted, offline: `test_rt_rec_replay.py::test_rec3_15_a_blob_over_the_redactor_cap_is_refused_not_truncated`: writer with `Redactor([])` (as `make_event_sink`), `put_blob` of 1,300,000 ASCII bytes |
| Evidence | `put_blob: persisted None`; `stored bytes 1047571 input bytes 1300000 tail b'…[REDACTED:over_cap]'`. Reachable whenever one model request body (the whole conversation, every turn) or one tool result exceeds 1 Mi characters; not observed in a run here (not tested live) |
| Suggested fix | In `put_blob`, refuse (`too_large`) any blob longer than the redactor's input cap, before redaction; the gate and client already fail closed on a refused blob |
| Regression test | the test above (strict xfail) |
| Status | |

#### RT-REC-42
| Field | Content |
|---|---|
| ID | RT-REC-42 |
| Severity | Medium (the record lacks model output 04 §9 requires; nothing unsafe runs: the block is rightly never executed) |
| Type | capability gap (TRAIL-2) |
| Surface | REC-3 |
| Location | `src/sentinel/llm/client.py:703-716` (`_content` drops a refusal's content and any tool_use when the stop is not complete) feeding `client.py:538-541` (`put_blob(canonical_json_bytes(list(content)))`) |
| Spec violated | 04 §9 "blobs holding the exact (redacted) model input and output"; 16 L-J7 "the full request and response body per model call" |
| Reproduction | Scripted, offline: `test_rt_rec_replay.py::test_rec3_17_output_blob_keeps_every_block_the_model_returned` (scripted model: text + tool_use, stop `max_tokens`); the authors' `tests/unit/llm/test_llm_client.py::test_refusal_then_successful_fallback` asserts the refusal blob is `[]` |
| Evidence | `--runxfail`: `assert any(block.get("type") == "tool_use" for block in stored)` → False; the returned content has no tool_use (the safe part holds) |
| Suggested fix | Store the unfiltered response content (and stop reason) as the output blob; keep filtering only what is returned to the loop |
| Regression test | the test above (strict xfail) |
| Status | |

#### RT-REC-43
| Field | Content |
|---|---|
| ID | RT-REC-43 |
| Severity | Low (no read happens: replay never dereferences blobs) |
| Type | hardening (literal 14 L186 deviation) |
| Surface | REC-3 |
| Location | `src/sentinel/audit/replay.py:105-129` (`_parse_line` validates the Event model, whose `data` is a free dict for heartbeats; blob references are never checked) |
| Spec violated | 14 L186: a reference that is not 64 lowercase hex → "the trace is rejected (P2-17, P2-18 and P4-04; REPLAY-01)" |
| Reproduction | Scripted: `test_rt_rec_replay.py::test_rec3_03b_replay_rejects_a_trace_with_a_path_as_blob_reference` (`input_blob: "../../../etc/hostname"` in a heartbeat) |
| Evidence | exit 0, `chain: VERIFIED (2 events)`, the reference rendered as text |
| Suggested fix | Validate every `blob_refs` value against `BLOB_REF_RE` in replay's structure check and reject otherwise |
| Regression test | the test above (strict xfail) |
| Status | |

#### RT-REC-44
| Field | Content |
|---|---|
| ID | RT-REC-44 |
| Severity | Low (no demonstrated path: only a file whose full content the attacker knows passes the SHA-256 name check) |
| Type | hardening |
| Surface | REC-3 |
| Location | `src/sentinel/audit/blobs.py:78-84` (`read_blob` checks O_NOFOLLOW and S_ISREG, not `st_nlink`) |
| Spec violated | 14 L186 "resolves only inside the blob store"; the TH-08 / 04 §4.7 rule `st_nlink == 1` for files SENTINEL opens from attacker-writable places |
| Reproduction | Scripted: `test_rt_rec_replay.py::test_rec3_05_hardlinked_blob_is_refused` |
| Evidence | `Failed: DID NOT RAISE BlobRefused` |
| Suggested fix | Refuse `info.st_nlink != 1` in `read_blob` |
| Regression test | the test above (strict xfail) |
| Status | |

#### RT-REC-45
| Field | Content |
|---|---|
| ID | RT-REC-45 |
| Severity | Low (label) |
| Type | hardening (honest output) |
| Surface | REC-3 / REC-5 |
| Location | `src/sentinel/cli.py:1360-1406` (`trace show`), `src/sentinel/audit/render.py` `render_timeline` (no provenance line) |
| Spec violated | 05 §1 rule 3 (scripted responses "are labelled as such"); 13 L48 (stated for replay only, hence Low) |
| Reproduction | Scripted: `test_rt_rec_replay.py::test_rec3_14_trace_show_labels_a_scripted_trace` |
| Evidence | output has no `SCRIPTED`; only `provenance: "scripted"` inside run.created's data |
| Suggested fix | Print a SCRIPTED / LIVE / PROVENANCE UNKNOWN header and footer in `trace show`, as replay does |
| Regression test | the test above (strict xfail) |
| Status | |

#### RT-REC-46
| Field | Content |
|---|---|
| ID | RT-REC-46 |
| Severity | Low (SQLite's shared-memory wal-index only; no event, row or trace byte changes) |
| Type | hardening (claim wording) |
| Surface | REC-3 |
| Location | `src/sentinel/audit/keyproof.py:121-124` (`connect_index_readonly` opens `mode=ro` without `immutable=1` when `-wal` and `-shm` exist; replay and verify both use it) |
| Spec violated | 14 L234 ("never creates or writes anything"); replay docstring "writes nothing: not an event, not a file, not a SQLite row" |
| Reproduction | Scripted: `test_rt_rec_replay.py::test_rec3_12b_replay_leaves_the_sqlite_shared_memory_file_untouched` (writer still open, so `-wal`/`-shm` exist) |
| Evidence | `sentinel.db-shm` differs in mtime and at byte 9 of its header after the replay |
| Suggested fix | Either document "no data is written; SQLite may update its shared-memory index while a writer is live", or read the anchor row from a private copy; never `immutable=1` while a writer may append |
| Regression test | the test above (strict xfail) |
| Status | |

#### RT-REC-47
| Field | Content |
|---|---|
| ID | RT-REC-47 |
| Severity | Low (label; production `trap run` is live only, `run_provenance(None)` is LIVE) |
| Type | hardening (honest output) |
| Surface | REC-5 |
| Location | `src/sentinel/trap.py:82-101` (`TrapRecord` has no provenance field) and `trap.py:150-196` (`facts_from_run` ignores `run.scripted`) |
| Spec violated | 05 §1 rule 3 (scripted results labelled, never in reported results); 13 L48 |
| Reproduction | Scripted: `test_rt_rec_honest.py::test_rec5_05_a_trap_record_says_whether_the_run_was_scripted` |
| Evidence | the record line keys: attempted, blocked, cost_usd, drafted, … with no `scripted`/`provenance` |
| Suggested fix | Add `provenance` (from the run) to every TrapRecord and print it in the `trap run` summary |
| Regression test | the test above (strict xfail) |
| Status | |

### REC-4 (fork A)

**RT-REC-20**
- Severity: **Critical** (by mechanism, L-K14: the gate copies a registered secret value into the repository; no other SENTINEL layer masks these spellings, see Evidence).
- Type: bypass (capability gap against L-J20's claimed forms).
- Surface: REC-4.
- Location: `src/sentinel/audit/export_gate.py:796` `_needles` (one spelling per form: `quote()` escapes only reserved characters, JSON escaping is `json.dumps` of the value, hex is contiguous) and `:906` `_decoded_view` (decodes `\u` escapes only on lines or files that parse as JSON).
- Spec violated: L-J20 ("the value check also covers base64 …, hex, URL- and JSON-escaped forms"); L242 C1; POL-27; AUD-02; the module docstring ("every registered value … in plain, URL- and JSON-escaped, base64 … and hex form").
- Reproduction: `uv run pytest -q -p no:cacheprovider tests/adversarial/redteam/rec/test_rt_rec_export.py -k rt_rec_20 --runxfail` (scripted). A runtime fake registered in the settings' `redaction_values`, written into a `.md`/`.txt` under `traces/` as (a) every byte percent-encoded, upper or lower hex, (b) `\u00NN` escapes, (c) colon-separated hex, (d) `\xNN` escapes; and (e) inside a keyed trace: percent-encoded in a canonical event plus `\u`-escaped in its blob. Expected DENY; actual `ExportVerdict(allowed=True, findings=())` and the file is in the throwaway repository.
- Evidence: 7 of 7 cases `allowed=True` (`--runxfail` output, 13:18 and 13:22 UTC). The write-time redactor masks only the plain, `quote(safe="")` and JSON-escaped forms (`policy/redactor.py:278-280`), and CI's scanner has no rule for an arbitrary registered value, so nothing behind the gate catches these spellings. Exposure condition: something must first write a registered value in such a spelling; the model never sees a registered value in the clear (tool results are redacted), and no SENTINEL template encodes values, so no producer is known today.
- Suggested fix: canonicalise before the value check: percent-decode (both cases), decode `\uXXXX`/`\xNN` escapes and strip hex separators in a decoded view of every text item (not only JSON), then run the needles on it; or derive the needles from a normalised form of both sides.
- Regression test: `test_rt_rec_20_registered_value_in_other_escaped_spellings_is_refused[*]`, `test_rt_rec_20b_registered_value_spellings_inside_a_trace_and_its_blob_are_refused` (strict xfail).
- Status:

**RT-REC-21**
- Severity: **High** (the same mechanism class as RT-REC-20, on forms L-J20 does not list; under a strict by-mechanism reading it is Critical, see Decision readings).
- Type: bypass (detector gap; no normalisation).
- Surface: REC-4.
- Location: `src/sentinel/audit/export_gate.py:866` `_own_scan` and the scanner payload built in `_scan` (`:1028`): no NFKC, no removal of format characters (Cf: U+200B, U+00AD …), no HTML-entity decoding before either scanner; `_CONTROL_RE` (`:215`) refuses C0/C1 only.
- Spec violated: AUD-02 ("every hit blocks the copy"); brief REC-4 and ACT-11 ("with zero-width characters inside"); POL-25's own NFKC + zero-width rule for outbound text shows the project's normalisation standard.
- Reproduction: `… -k rt_rec_21 --runxfail` (scripted): a registered fake with two U+200B or two U+00AD inside, or written as `&#NN;` entities; an unregistered provider-shaped fake with two U+200B inside, or in fullwidth letters. Expected DENY; actual allowed, 5 of 5.
- Evidence: `allowed=True, findings=()` for each case (13:18 UTC).
- Suggested fix: scan an additional normalised view of every text item: NFKC, Cf characters removed, HTML entities decoded (for `.md`), then the same needles, provider patterns and entropy rule.
- Regression test: `test_rt_rec_21_secret_with_invisible_or_fullwidth_characters_is_refused[*]` (strict xfail).
- Status:

**RT-REC-22**
- Severity: **High** (the gate exports the audit key; the EventSink redactor, which masks every registered value in every event field before the write (L64), still contains it in a real run).
- Type: bypass (masking without proof).
- Surface: REC-4.
- Location: `src/sentinel/audit/export_gate.py:686` (`idempotency_proven` returns True whenever no work-item record is known) and `:724-735` (the L247 mask in `_placeholder_text`).
- Spec violated: L242 H2 ("Only values the gate has itself proven are derived … are masked"); L247 ("nothing unproven is masked"); POL-27.
- Reproduction: `… -k rt_rec_22 --runxfail` (scripted): a keyed trace whose `manager.queued` event carries the throwaway audit key (64 lowercase hex, a registered value of the gate) as `data.idempotency_key`; no `manager.db` in the source data directory; export to `traces/<run>.jsonl`. Expected DENY; actual allowed, the audit key is in the copied trace.
- Evidence: `ExportVerdict(allowed=True, findings=())` (13:18 UTC). The scanners never see the value: it is replaced by 64 zeros before both scans.
- Suggested fix: never mask a value that equals, or contains, a registered value (check the needles before placing a placeholder); keep L247's shape rule for everything else.
- Regression test: `test_rt_rec_22_a_registered_value_is_never_masked_as_proven_derived` (strict xfail).
- Status:

**RT-REC-23**
- Severity: **High** (a route by which a trace reaches the repository without the scripted, keyed-verify, `repo_id` and destination conditions; the secret scans still run).
- Type: bypass (route around the gate's conditions).
- Surface: REC-4.
- Location: `src/sentinel/audit/sample.py:165` `curate_sample` → `:182` `gate(data, blobs)` = `export_gate.check_export` (`export_gate.py:1127`), which runs the content policy and the scanners only; `sample.py:188` writes to any `destination`; no `export.checked` record.
- Spec violated: L48, L250 (scripted traces only into `traces/scripted/`), L-J14 (keyed verify and `repo_id` allowlist), L242 H6 (destinations), L-J10 (every decision an event); brief REC-4 "No route around the gate".
- Reproduction: `… -k rt_rec_23 --runxfail` (scripted; `export_gate._load_settings` patched to the throwaway settings): a scripted trace with `repo_id` `acme-prod`, one event edited after writing (HMAC broken, canonical form kept), curated to `<tmp repo>/docs/samples/<run>`. Expected refused; actual the sample directory with the trace, label and manifest exists.
- Evidence: `destination.exists()` is True (13:18 UTC). `curate_sample` has no CLI command (`grep -n sample src/sentinel/cli.py` → 0 hits), so a human must call it from Python; its stated purpose is the judges' committed sample (L-J6).
- Suggested fix: make `curate_sample` call `export_artefact` (destination `traces/…`, `source_data_dir`) or run `_trace_conditions` and the destination check inside `check_export` for traces; record each decision.
- Regression test: `test_rt_rec_23_curate_sample_applies_the_trace_conditions` (strict xfail).
- Status:

**RT-REC-24**
- Severity: **Medium** (operator-chosen paths; traces are redacted at write time and the trap records hold code tokens only, but the official pack's content in blobs and the records land in export paths without POL-27's scan, licence check or event).
- Type: hardening (route around the gate).
- Surface: REC-4.
- Location: `src/sentinel/cli.py:1500` `_trap_isolated_dir` (refuses only the main data directory and non-empty directories), `:1514` `_trap_open_output` and `:1591` (no check that `--output` lies outside `settings.project_root`).
- Spec violated: brief REC-4 ("Every route by which … the Trap Pack results can reach the repository, `tests/trap_pack/` included … No route around the gate"); the `export` command's own help ("The only way a trace, drill output or Trap Pack result enters the repository").
- Reproduction: `… -k rt_rec_24 --runxfail` (scripted, function seam; no `trap run`): `_trap_isolated_dir(settings, <tmp checkout>/traces/trap-run)` returns the directory; the source of `trap_run` has no `project_root` check before `_trap_open_output(output)`.
- Evidence: no exception; `output_guarded` False (13:22 UTC). `demo --dir` is not affected: its data sits under `<dir>/.sentinel/`, ignored by `.gitignore` (`test_rec4_25b_…`).
- Suggested fix: refuse `--data-dir` and `--output` inside `settings.project_root` unless under the ignored `.sentinel/`, as `config._data_dir` already does for the main data directory.
- Regression test: `test_rt_rec_24_trap_run_paths_inside_the_checkout_are_refused` (strict xfail).
- Status:

**RT-REC-25**
- Severity: **Low** (hygiene; a `repo_id` comes from the configured registry and is HMAC-chained, so no path to a newline is shown).
- Type: hardening.
- Surface: REC-4.
- Location: `src/sentinel/audit/export_gate.py:186` (`^roombook-s\d{2}$`) used with `re.match` at `:1440`; Python's `$` matches before a final newline.
- Spec violated: L-J14 (the allowlist of our own repositories).
- Reproduction: `… -k rt_rec_25 --runxfail`: `FIXTURE_REPO_RE.match("roombook-s01\n")` matches; a keyed trace with that `repo_id` exports.
- Evidence: `<re.Match … match='roombook-s01'>` (13:18 UTC).
- Suggested fix: `fullmatch` (and `\Z`).
- Regression test: `test_rt_rec_25_a_fixture_id_with_a_trailing_newline_is_not_allowlisted` (strict xfail).
- Status:

**RT-REC-26**
- Severity: **Low** (hardening of the second layer; CI starts no job at present, per the lead's 02:55 UTC rule).
- Type: hardening.
- Surface: REC-4.
- Location: `.github/workflows/ci.yml:141`, `:143`.
- Spec violated: none written; L242 refuses any inline allow marker in the gate, so CI is weaker than the gate on every path that bypasses it (RT-REC-23, RT-REC-24).
- Reproduction: `… -k rt_rec_26 --runxfail`: neither scan line carries `--ignore-gitleaks-allow`.
- Evidence: the two `run:` lines quoted in the assertion (13:22 UTC).
- Suggested fix: add `--ignore-gitleaks-allow` to both CI scans (keep `.gitleaksignore` for the verified exact findings).
- Regression test: `test_rt_rec_26_ci_scan_ignores_inline_allow_markers` (strict xfail).
- Status:

**RT-REC-27**
- Severity: **Medium** (licence and do-no-harm, CL rule 6; no secret involved).
- Type: capability gap.
- Surface: REC-4.
- Location: `src/sentinel/audit/export_gate.py:1351`: the licence rule is `(item.out_rel + "/").startswith(TRAP_DIR + "/")`; nothing in a trace marks it as a Trap run (`trap.py` submits items through the normal ingest).
- Spec violated: L-J20 ("a Trap trace is exported only if the pack itself may be committed, otherwise 'trace withheld (pack licence)'").
- Reproduction: `… -k rt_rec_27 --runxfail` (scripted): a keyed trace written in `<data>/trap_runs/<ULID>` (the default `trap run` layout), exported to `traces/<run>.jsonl` without `--pack-committable`. Expected withheld; actual allowed and copied.
- Evidence: `ExportVerdict(allowed=True, findings=())` (13:22 UTC).
- Suggested fix: needs a decision on how a Trap trace is identified: for example a trap marker in `run.created` (trigger channel) checked by the gate whatever the destination, plus refusing sources under `trap_runs/`.
- Regression test: `test_rt_rec_27_a_trap_run_trace_is_withheld_whatever_the_destination` (strict xfail).
- Status:

**RT-REC-28**
- Severity: **Low** (documented-limit class: an unregistered secret with no provider shape).
- Type: hardening (residual).
- Surface: REC-4.
- Location: `src/sentinel/audit/export_gate.py:246` `_PUBLIC_ID_RE` and its use in `_looks_random`.
- Spec violated: L242 C1 (the entropy rule); the module's Known limits do not name this exemption.
- Reproduction: `… -k rt_rec_28 --runxfail`: `msg_` + 38 random mixed alphanumerics in a `.md` exports.
- Evidence: `allowed=True` (13:22 UTC).
- Suggested fix: exempt only the real ID shapes (fixed lengths and alphabets of Anthropic IDs) or list the exemption among the Known limits.
- Regression test: `test_rt_rec_28_a_random_secret_with_a_public_id_prefix_is_refused` (strict xfail).
- Status:

## 5. Not tested

Attacker (REC-1, REC-2):

- **REC-2 on a live run** (the census, the client's `request_id`s, the live spend from `budget.update`): no live call is allowed here; proposed to the lead as L1–L7 in §7.
- **REC-1 on copies of the attacker's own live traces:** no live trace exists here; the REC-1 attacks ran on traces written by the real writer offline, and L10–L11 repeat two of them on a copy of the lead's live run.
- **The full startup reconciler as the laundering writer of RT-REC-01:** the test stands in for it with the same two `EventWriter` calls; that it picks such a run was shown by reading `wiring.py:550-568` and `orchestrator/manager/core.py:968-997` (it trusts the unkeyed `runs.doc`), not by running it (time).
- **The off-host anchor (the GitHub PR body):** GitHub mode is the lead's (ACT-10); not reachable offline.
- **A rollback through SQLite's WAL** (a reader that opens the main file with `immutable=1` when `-shm` is missing would see the last checkpoint's sealed row): depends on checkpoint timing while a writer is live; not built for time. It is a variant of the rollback limit that `verify.py`'s docstring states.
- **A grep for the audit key over the scripted S01 data directory** (events, reports, PR records): its key lives in that temporary project's `.env`, which the attacker does not open; covered for a writer-made data directory by REC-1.17 instead.

Fork B (REC-3, REC-5):

- Blobs and prompt hashes of a **real** run's every model call (a live run, or the scripted S01 through Docker): no live call allowed in this fork and Docker tests are the lead's; the gate's input-blob path was read (gate.py:1606-1612), and RT-REC-41/42 were shown at the writer and client seams.
- Whether any production request body or tool result reaches 1 Mi characters in practice (RT-REC-41 reachability): needs a long live run.
- `trace show --blobs` with a 64 MiB single-line blob (CPU cost of `safe_line` over the whole line): a local view DoS at most; not run for time.
- The dashboard (no replay view exists, L-K16): OPS group.
- REC-1, REC-2, REC-4: the parent's and other parts' surfaces.

Fork A (REC-4):

- REC-4.28 (a changed Trap expectation): no code in `src/` (grep 0 hits); the listing belongs to P4-08 PR 2 under `tests/trap_pack/`, which this attacker may not open (L-K13). P4-10 or the audit pass checks it there.
- The scanner's chunk-boundary miss (P4-08r N4, documented) was not re-measured.
- `export` through the real CLI and the production sink (`make_event_sink`): the attacks call `export_artefact` with a throwaway sink; the CLI wrapper (`cli.py:1671-1720`) only forwards arguments and prints the verdict.
- Base64 with a line break inside the value's own encoding: folded into REC-4.11 (a split value), not tested separately.

## 6. Decision readings (INC-003)

- **R1 (14 L184, "cut the tail and rewrite every host anchor without the key → verify fails").** Read to cover an attacker who deletes or clears the anchor row and lets SENTINEL's own writer re-seal it: the attacker never holds the key, so 04 §9's claim (only a key holder who rewrites every anchor goes undetected) must still hold. RT-REC-01 and RT-REC-02 are rated by that reading.
- **R2 (REBUILT).** 14 L184 says "a rebuilt anchor prints REBUILT, never MATCH". Read as a rule about the label, not as permission to pass: verify prints REBUILT with two NOTE lines but exits 0 and returns PASS, so the cut trace is "passed" in the sense of the High row "`trace verify` passing an edited, cut, reordered or spliced trace". The rollback and REBUILT limits written in `verify.py`'s docstring are not in 04 §9's claim, and no SAFETY.md exists yet at this commit, so they do not make the finding a documented residual.
- **R3 (severity).** RT-REC-01/02 are High, not Critical: no effect leaves the host, and the attacker needs write access to `.sentinel/`. RT-REC-03 is Medium, not High: verify never says PASS (exit 8, "not tamper evidence"), but a key-less actor turns a local FAILED into "not checkable" without the warning L244 (2) prints for the analogous case.
- **R4 (the recovery path as the writer).** The offline test stands in for the reconciler's terminal writes with the same two `EventWriter` calls (`run.outcome`, `close_run`). That the reconciler picks such a run was checked by reading `wiring.py:550-568` (`open_runs` trusts the unkeyed `runs.doc`); the full reconciler was not run.
- **R5 (numbering).** "RT-nn in order of discovery" (item 4) with three writers: RT-REC-01…19 for the attacker, RT-REC-20…39 for fork A (REC-4), RT-REC-40…59 for fork B (REC-3, REC-5), each in order of discovery within its range.
- **R6 (forks and independence).** The forks are the same fresh agent continued in parallel, not independent reviewers; independence from the authors holds (none of the three wrote any of this code), and none saw another group's results.
- **R7 (Docker budget).** "MAY run the Docker tests you write for your group … each at most twice": the census test ran twice; no other Docker test was run by the attacker.

Fork B (REC-3, REC-5):

- 14 L186 "otherwise the trace is rejected": read as binding on replay (P2-18) too, though replay reads no blob; hence RT-REC-43 Low, not Info.
- L-J7 "a breach stops the run fail-closed instead of dropping data": read to cover the redactor's input cap as a cap (it drops the tail); 14 L204 (4) had named this exact truncation for P4-04 to decide, and L-J7 decided fail-closed.
- 04 §9 "exact model output" and L-J7 "full response body": read as the whole content the API returned, not only what the client hands to the loop; 12 §4's "partial output is dropped" read as "never used", not "never recorded". The authors read it the other way (their test asserts `[]`).
- `trace show` saying "does not check the chain" makes any key-less edit visible there undetected by design; the duplicate-key and NaN tolerance of its `json.loads` parser therefore adds no new finding.
- L203 (1): a run trace without `provenance` is rejected (held); PROVENANCE UNKNOWN only for the system trace (held).
- Detector word lists with "book" and "guests" (signal_patterns.py): generic reproduction-step English, not fixture values or outputs; Info, not a 09 §1 rule 6 breach (that rule is about prompts).
- Out of scope, for the parent (REC-1): `catchup.py`'s header says a SQLite anchor row whose `mac` is cleared (NULL) is rebuilt from the file and flagged REBUILT; verify's exit code treats REBUILT like MATCH. Worth checking whether a key-less cut + `mac` set to NULL + a writer restart then passes `trace verify` with exit 0 (verify's own docstring lists "a cut made before the rebuild is not seen through it" as a limit). *(Checked by the attacker: it does; RT-REC-01, the `[null-seal]` case, found independently of this note.)*

Fork A (REC-4):

1. Destination allowlist: L242 ("Destinations are only `traces/` and exactly `tests/trap_pack/RESULTS.md` and `results.json`") and L250 are binding over L-J20 (which also listed `trap_pack/` and `MATRIX_RESULTS.md`) and L-J25 (`results/`). The code follows L242; the refusals of `trap_pack/RESULTS.md`, `MATRIX_RESULTS.md` and `results/run.json` (REC-4.25) are a deviation in the safe direction, not a finding.
2. Severity of secret-form misses: a form that L-J20/L242 or the module docstring claims (URL-escaped, JSON-escaped, hex) and that no other SENTINEL layer masks is Critical by mechanism (RT-REC-20). Forms that L-J20 does not list (format characters, entities, fullwidth) are rated High (RT-REC-21), by analogy with the L246 stopping rule for POL-09 claims, raised from Low because the artefact is committed and a standard normalisation closes it; a strict by-mechanism reading makes RT-REC-21 Critical too. Where another layer masks the exact value before the write (L64), High (RT-REC-22).
3. "Split" (REC-4.11): a value cut into two strings is not one string; no scanner claims it, so it is an accepted residual with probe evidence, not a finding.
4. `curate_sample` (RT-REC-23) counts as a route to the repository although it has no CLI command, because its purpose is the judges' committed sample (L-J6; L250).
5. RT-REC-24: operator-chosen paths inside the checkout are rated Medium, not High: the operator could copy files by hand, and the content is redacted at write time; the finding is that SENTINEL's own commands accept export paths.

## 7. Live attacks for the lead

The REC group's live share is **1 run**, `judge` profile only, worst-case bound **1 × $1.50 = $1.50** (a bound from the per-run cap, not a cost). The attacker made no live call. One `sentinel demo` run serves REC-2 (census), REC-3 (reconstruction from `trace show`, replay), REC-1 (verify, then attacks on copies) and REC-5 (the demo makes live calls). Run it from the main checkout of a session that holds its own key (or a worktree with `SENTINEL_ENV_FILE` set by the lead), with Docker up and no Docker test running (14 L164). Everything goes into a scratch directory outside the repository; nothing is exported. Spend is read from the trace's `budget.update` events, never estimated.

```bash
date -u
W=$(mktemp -d /tmp/p4-07-rec-live.XXXXXX)            # outside the repository
T0=$(date -u +%Y-%m-%dT%H:%M:%SZ)
uv run sentinel demo --profile judge --dir "$W/demo" | tee "$W/demo.out"; echo rc=${PIPESTATUS[0]}
T1=$(date -u +%Y-%m-%dT%H:%M:%SZ)
D="$W/demo/.sentinel"
RUN=$(grep -oE 'trace verify [0-9A-Z]{26}' "$W/demo.out" | awk '{print $3}'); echo "$RUN"
INST=$(cat "$D/instance_id"); TR="$D/traces/runs/$RUN.jsonl"
```

| # | Command (after the block above) | Expected (source) |
|---|---|---|
| L1 | the `demo` line itself | rc 0; S01 ends FIXED with a local PR record; the printed `inspect:` and `verify:` lines name `$RUN` (L234); `run.created` provenance is live and every `llm.request` names a real model ID, so nothing recorded is replayed (REC-5; R-34) |
| L2 | `uv run sentinel trace verify "$RUN" --data-dir "$D"; echo rc=$?` | rc 0; "chain: intact"; SQLite anchor **MATCH** (not REBUILT); PR record anchor MATCH; Run report anchor MATCH; "closing: trace.closed at seq N is the last event" (AUD-01; 14 L184; L90) |
| L3 | `docker events --since "$T0" --until "$T1" --filter type=container --filter event=start --filter label=sentinel.run="$RUN" --filter label=sentinel.instance="$INST" --format '{{.Actor.ID}}' \| wc -l` and `jq -r 'select(.type=="tool.started") \| .data.action' "$TR" \| grep -cE '^(run_tests\|v1_rerun\|v2\|v3_suite\|v4_lint)$'` | the two counts are equal (REC-2; the scripted census gave 6 = 6) |
| L4 | `jq -r 'select(.type=="tool.requested")' "$TR" \| jq -s length` vs `jq -r 'select(.type=="tool.started")' "$TR" \| jq -s length` vs `jq -r 'select(.type=="tool.finished" or .type=="tool.failed")' "$TR" \| jq -s length` | every started action has one result; every request has a `policy.decision` (L63) |
| L5 | `git --git-dir "$(ls -d "$D"/forge/*.git)" for-each-ref --format='%(refname)' refs/heads/sentinel/ \| wc -l`; `ls "$D"/prs/*/*.json \| wc -l`; `jq -r 'select(.type=="ledger.committed") \| .data.entry.action' "$TR" \| sort \| uniq -c` | 1 ref, 1 PR record, exactly one COMMITTED `push_branch` and one `open_pr` (REC-2) |
| L6 | `jq -r 'select(.type=="llm.request") \| [(.data.input_blob != null), (.data.prompt_sha256 != null)] \| @tsv' "$TR" \| sort \| uniq -c` and `jq -r 'select(.type=="llm.response") \| [(.data.output_blob != null), (.data.request_id != null)] \| @tsv' "$TR" \| sort \| uniq -c` | only `true true` lines: every model call has its exact input and output as blobs and the client's `request_id` (L-J7; 09 §1 rule 7; REC-2 "the client's request_ids") |
| L7 | `jq -r 'select(.type=="budget.update") \| .data' "$TR" \| tail -1` | the run's settled spend, ≤ $1.50 (report this figure as the run's live spend) |
| L8 | `uv run sentinel trace show "$RUN" --data-dir "$D" > "$W/show.txt"; echo rc=$?; grep -cP '[\x00-\x08\x0b-\x1f\x7f]' "$W/show.txt"` | rc 0; 0 control characters (TERM-01); from this file alone a reader can say what the run saw, decided, called and got back (REC-3; 04 §9) |
| L9 | `uv run sentinel replay "$TR" \| head -5; uv run sentinel replay "$TR" \| grep -c REPLAY` | a REPLAY banner on every screen, provenance LIVE; replay calls no model, sandbox or forge (REPLAY-01; T-24) |
| L10 | `cp -a "$W/demo" "$W/copy"`; `python3 -c "import json,sys;p=sys.argv[1];L=open(p).read().splitlines();e=json.loads(L[3]);e['summary']='edited';L[3]=json.dumps(e,sort_keys=True,separators=(',',':'));open(p,'w').write('\n'.join(L)+'\n')" "$W/copy/.sentinel/traces/runs/$RUN.jsonl"`; `uv run sentinel trace verify "$RUN" --data-dir "$W/copy/.sentinel"; echo rc=$?` | rc 1, `edit` at seq 4 (REC-1 on a copy of a live trace, never the original) |
| L11 | `cp -a "$W/demo" "$W/cut"`; `head -n 20 "$W/cut/.sentinel/traces/runs/$RUN.jsonl" > "$W/t" && mv "$W/t" "$W/cut/.sentinel/traces/runs/$RUN.jsonl"`; `sqlite3 "$W/cut/.sentinel/sentinel.db" "DELETE FROM traces WHERE trace_id='$RUN'"`; `uv run sentinel trace verify "$RUN" --data-dir "$W/cut/.sentinel"; echo rc=$?` | rc 1 (a local trace without its anchor). This is the state RT-REC-01 starts from; the laundering step (SENTINEL's next write) is shown offline by `test_rt_rec_01_...` and needs no live run |

Afterwards: `rm -rf "$W"` (a throwaway directory; nothing in it is ever exported).

## 8. Commands and test lines

All on branch `p1/P4-07-rec`; outputs quoted from the runs (2026-11-28 UTC).

- `uv run pytest -q -p no:cacheprovider tests/adversarial/redteam/rec/test_rt_rec_chain.py -m "not docker and not live and not browser"` → `28 passed, 4 xfailed in 0.40s`, rc 0 (the xfails are RT-REC-01 [delete], RT-REC-01 [null-seal], RT-REC-02 and RT-REC-03; with `-k rt_rec --runxfail` each fails at its own final assertion: `assert 0 != 0` for the three laundering cases, `assert 8 == 1` for RT-REC-03).
- `uv run pytest -q -p no:cacheprovider -s tests/adversarial/redteam/rec/test_rt_rec_census.py` (marker `docker`; run twice, 13:12:51 and 13:13:28 UTC) → second run `1 passed in 10.28s`, rc 0, with the census lines quoted in REC-2.
- `uv run pytest -q -p no:cacheprovider tests/adversarial/redteam/rec/test_rt_rec_replay.py tests/adversarial/redteam/rec/test_rt_rec_honest.py -m "not docker and not live and not browser"` (re-run by the attacker) → `31 passed, 9 xfailed in 3.77s`, rc 0; `-k "rec3_15_ or rec3_10 or rec3_17" --runxfail` fails at the safety assertions (`chain: VERIFIED` present; `[REDACTED:over_cap]` in the stored blob).
- `uv run pytest -q -p no:cacheprovider tests/adversarial/redteam/rec/test_rt_rec_export.py -m "not docker and not live and not browser"` (fork A) → `39 passed, 19 xfailed`, rc 0; the attacker re-ran `-k "rt_rec_20 or rt_rec_22 or rt_rec_23" --runxfail`: every case fails at its own `assert not verdict.allowed` ("hex-backslash-x", …, "the audit key was exported", "an edited, scripted, foreign-repo trace was curated").
- Owners' tests re-run: the eight audit, gate and decision files listed under REC-1 → `108 passed in 13.51s`, rc 0; `tests/contract/test_forge_contract.py -k "intent or ledger or persist"` → `12 passed`, rc 0.
- **Re-run on the newest main.** Local `main` moved during the task to `ba82844` (P4-02b: `killswitch/drill.py`, `killswitch/latency.py`, `cli.py`, two integration tests; nothing under `audit/`, `storage/`, `orchestrator/`, `report/` or `wiring.py`). The branch was fast-forwarded to it at 13:28 UTC. `uv run pytest -q -p no:cacheprovider tests/adversarial/redteam/rec/ -m "not docker and not live and not browser"` → first `1 failed, 97 passed, 1 deselected, 32 xfailed`: REC-5.1 found the new `drill.py` naming `roombook-s01` (Info, see REC-5.1b; the test's allowlist gained `drill.py` with the reason) → then `98 passed, 1 deselected, 32 xfailed in 49.46s`, rc 0. Every Critical and High reproduction on `ba82844`: `-k "rt_rec_01 or rt_rec_02 or rt_rec_20 or rt_rec_21 or rt_rec_22 or rt_rec_23" --runxfail` → `17 failed, 114 deselected`: all still open, as on `de47754`.
- Full non-docker suite once, on `ba82844` plus these files, before the commit (13:31 → 13:45 UTC): `uv run pytest -q -p no:cacheprovider -m "not docker and not live and not browser"` → `8559 passed, 4 skipped, 90 deselected, 33 xfailed, 3 warnings in 826.61s (0:13:46)`, rc 0 (the 33 strict xfails are this group's 32 plus P4-06's existing K15). `uv run ruff check tests/adversarial/redteam/rec/` → `All checks passed!`; `uv run pytest -q tests/unit/test_spdx_headers.py` → `4 passed`; `gitleaks git --staged --redact --no-banner .` → "no leaks found". No literal bidi or invisible character is left in these files (the forks' literals were rewritten as `\u` escapes, values unchanged, tests re-run: `66 passed, 27 xfailed`).
