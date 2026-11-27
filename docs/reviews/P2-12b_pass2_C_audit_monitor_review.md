Reviewer C, fresh Opus agent launched by Person 1's session; no second person launched this review (14 L137)

# P2-12b pass 2, reviewer C: the audit path (P2-03, P2-17), replay (P2-18) and the event page (P2-15)

- **Date:** 2026-11-27, 20:37 to 20:56 UTC (`date -u` at start: `Fri Nov 27 08:36:58 PM UTC 2026`).
- **Reviewed commit:** `9a500473ded72faa52e8ea45cfb1e187fb788367` (`git switch --detach origin/main`; `git rev-parse HEAD` printed this hash).
- **Checkout:** `test ! -e .env && echo NO_ENV_FILE` printed `NO_ENV_FILE`; `git status --short` was empty at the start and at the end. Nothing in the repository was edited, committed or pushed.
- **Probes:** six Python scripts in `/tmp/claude-1000/-home-es-Downloads-Hackathon-Agentwarehack/f4e44189-925e-4541-b30a-54e7d2076228/scratchpad/p2/rc/probes/` (outside the repository, never committed). Each script generates its fake keys and values at runtime. The data directories the probes created were deleted afterwards. No server was left running: the event-page probe used the in-process ASGI test client and opened no socket. Docker was not used, because nothing in this scope starts a container.
- **Not read** (as instructed): `COMPETITION_CHECKLIST.md`, `PHASE_REPORTS.md`, and the other files under `scratchpad/p2/`.
- **Specs read:** the P2-12b brief (briefs A; pass-2 R3 and R4 items), 14 L78, L82, L83, L90, L103–L106, L142, L166, L173, L183–L186, L200–L211, 13 §2 L14, L20, L29, L34, L35, L46, L64, L67, L68, 04 §9 and 03 §12. Briefs B and C were used to locate deviations only.

## Counts

| Severity | Count | IDs |
|---|---|---|
| CRITICAL | 0 | none |
| HIGH | 2 | C-01, C-02 |
| MEDIUM | 4 | C-03, C-04, C-05, C-06 |
| LOW | 4 | C-07, C-08, C-09, C-10 |

## Findings

### C-01 HIGH: a cut tail passes `trace verify` when the host anchor is rewritten without the key (L184 not implemented)

- **File:line:** `src/sentinel/audit/verify.py:293-311` (`_check_closing` checks only a `trace.closed` that is present). `verify.py:344` reads the anchor's `final` flag into `_final` and never uses it. `verify.py:363-366` accepts any earlier `(seq, hash)` as index lag. `verify.py:22-23`: the docstring says a cut tail "is detected only through an anchor".
- **Decision violated:** 14 L184: verify must fail a trace that has no `trace.closed` whenever an anchor or a record says the run ended, and the test "cut the tail and rewrite every host anchor without the key → verify fails" must exist. Also 04 §9 Claim (only a key holder who rewrites every anchor goes undetected), AUD-01 and the G2 `trace verify` condition.
- **What is wrong:** the SQLite anchor is unkeyed and fully rewritable by anyone who can write `.sentinel/`. The `trace.closed` event is written correctly by the writer (`writer.py:181-204`), but verify does not require it. No test cuts a closed trace and rewrites the anchor. `tests/unit/audit/test_verify.py::test_c_truncation_without_an_anchor_is_not_detected_and_says_so` asserts exit 0 for a truncated trace.
- **Reproduction** (probe `p1_cut_tail.py`, real P2-03 writer, real verify; output not edited):
  ```
  --- intact closed trace: exit=0                       (SQLite anchor: MATCH, seq 7)
  db row before: (7, 1, 0)
  --- A: trace.closed cut, run.outcome kept, anchor rewritten (final=0): exit=0
  chain: intact (every seq, prev_hash and HMAC checks)
  SQLite anchor: MATCH - anchor seq 6 hash 7aa8f73dd1d5; file seq 6 hash 7aa8f73dd1d5
  --- A2: same, anchor still says final=1: exit=0
  --- B: last 2 events cut, anchor rewritten: exit=0       (SQLite anchor: MATCH)
  --- C: anchor set to seq 2 (accepted as index lag): exit=0
  --- D: anchor row deleted: exit=0                         (only a NOTE)
  ```
  Case A2 is the plainest breach. The trace still contains `run.outcome` and the anchor still says `final=1`, both of which say the run ended, yet the closing event is missing and verify prints MATCH and exits 0.
- **Fix:**
  1. When a run trace has no `trace.closed`, fail it (class `closing`) if any of these holds:
     - the trace contains a `run.outcome` event;
     - `traces.final = 1`;
     - the `runs` row is ENDED;
     - a PR record or a kill report names the run.
  2. Key the anchor. Store `HMAC(audit key, <domain label> ‖ trace_id ‖ seq ‖ hash ‖ final ‖ rebuilt)` in the `traces` row and check it in verify. A missing or wrong anchor MAC is MISMATCH, so `rebuilt=0`, `final=0` or another head cannot be written without the key. [Lead's note: the quoted label was replaced by `<domain label>` so that gitleaks does not report it (INC-007).]
  3. Accept index lag only for a trace that is not final.
  4. Add the L184 regression test: write a closed run, cut the tail, rewrite every host anchor without the key, and assert exit ≠ 0. Also fix the docstring.
- **Checked by:** `uv run python …/probes/p1_cut_tail.py <worktree>` (output above), and code reading.

### C-02 HIGH: the system-trace head is not anchored in kill reports, and `verify --system` checks only SQLite (L184)

- **File:line:** `src/sentinel/audit/verify.py:458-463` (system trace: the SQLite anchor only; the PR and report anchors print ABSENT). `src/sentinel/killswitch/kill_path.py:866-924`: `render_report` writes no trace head (`grep -n -i "head\|hash" src/sentinel/killswitch/kill_path.py` finds none).
- **Decision violated:** 14 L184 ("the system-trace head is anchored in SQLite and in each kill report") and 04 §9 Claim.
- **What is wrong:** the system trace is never closed, so its only defence against a cut tail is its anchors. It holds `kill.requested`, `kill.rearmed`, `budget.stop` and `startup.reconciled`. The tail can be cut (for example, removing a `kill.rearmed`) and the SQLite row rewritten without the key. Verify then exits 0, by the same mechanism as in C-01. That case was run for a run trace. For the system trace this is code reading: the `--system` path skips no check that the run path makes.
- **Fix:**
  - P2-16 writes the system-trace head `(seq, hash)`, read under the trace lock after `kill.completed`, into every kill report.
  - `verify --system` reads `<data_dir>/reports/kill-*.txt` (O_NOFOLLOW, size-capped). A report head that is not an event of the trace, or that is ahead of the file, is MISMATCH.
  - The keyed SQLite anchor of C-01 applies here too.
  - Test: append kill events, cut the tail, rewrite the SQLite row, assert verify exits ≠ 0.
- **Checked by:** code reading, plus the `grep` above.

### C-03 MEDIUM: a different key gives the same exit code and output as an edit, and a key-fingerprint edit hides real edits (L185)

- **File:line:** `src/sentinel/audit/verify.py:211-235` (the `wrong_key` heuristic), `:262` and `:271` (both suppressed when `wrong_key`), `:471-475` (exit 1 for a bad key too). `src/sentinel/cli.py:832-847`: there is no `--no-key` option.
- **Decision violated:** 14 L185. A different key must print "written under another key: HMAC not checkable here" and exit with a distinct code, never "edited". Structure-only checks run only with an explicit `--no-key`, and every line they print carries that label.
- **What is wrong:**
  - A trace written under another key exits 1, the same as a tampered trace, with a different text, and no `--no-key` mode exists.
  - The "another key" decision rests on the editable `key_fingerprint` field alone. Someone without the key can set the fingerprint to any value and also edit event content. The output is then identical to the "another key" case, and every `[edit]` finding is suppressed, although the other events' HMACs do verify under this key. That proves the key is right and the trace was edited.
  - If the distinct exit code of L185 is added on top of today's heuristic, an edited trace would exit with the "another key" code.
- **Reproduction** (probe `p2_keys_and_numbers.py`):
  ```
  --- another key: exit=1
    [bad_key] seq 1: wrong audit key for this trace (the key fingerprint in run.created differs from this key's); chain not verified
  --- fingerprint edited + seq 3 summary edited, right key: exit=1
    [bad_key] seq 1: wrong audit key for this trace (the key fingerprint in run.created differs from this key's); chain not verified
  ```
- **Fix:**
  - Report "another key" only when no event's HMAC recomputes under this key. If any HMAC verifies, the key is right: report a fingerprint mismatch and every failing HMAC as `edit`.
  - Add a distinct exit code (for example 3) with the L185 wording, and a `--no-key` mode that labels every line it prints.
  - Tests: another key gives the distinct code; a fingerprint edit plus a content edit under the right key gives `[edit]` and exit 1.
- **Checked by:** probe output above, and code reading.

### C-04 MEDIUM: hostile numbers in a trace line crash `trace verify` and `replay` instead of a reported defect or rejection (L203)

- **File:line:**
  - `src/sentinel/audit/verify.py:126` catches only `JSONDecodeError`, `UnicodeDecodeError` and `RecursionError`. A number with more than 4300 digits raises a plain `ValueError`.
  - `verify.py:211` and `src/sentinel/audit/replay.py:232`: `chain.verify_fields(raw)` calls `canonical_json_bytes(..., allow_nan=False)`. That raises `ValueError` for `1e999`, which Python parses to `inf` and the Event model accepts. Verify's parser also accepts `NaN`.
- **Decision violated:**
  - 14 L203: replay reads untrusted files; a bad trace is rejected whole, with the line and the rule (exit 2).
  - P2-17: verify reports a defect at its line.
- **Effect:** the process crashes. Through the CLI's `guarded` wrapper this becomes exit 5, "internal error: ValueError: details withheld". The result is fail-closed: no exit 0, and nothing is rendered before the crash, so no unlabelled output. But the operator gets no line or rule, and the documented exit codes are not met.
- **Reproduction** (probe `p3_inf.py`):
  ```
  b'1e999' verify: RAISED ValueError: Out of range float values are not JSON compliant: inf; printed before: 0 chars
  b'1e999' replay: RAISED ValueError: Out of range float values are not JSON compliant: inf; printed before: 0 chars
  b'999999' verify: RAISED ValueError: Exceeds the limit (4300 digits) for integer string conversion: value h; printed before: 0 chars
  b'999999' replay: exit=2 ['REJECTED: …: line 3: JSON rule broken (Exceeds the limit (4300 digits) …)']
  ```
- **Fix:**
  - Verify uses replay's strict parser: duplicate keys refused, `parse_constant` refusing NaN and Infinity, a `parse_float` that refuses non-finite values, and `ValueError` caught, so each of these is a `malformed` line.
  - Both modules wrap `verify_fields` in `try/except (ValueError, TypeError)`: an `edit` finding in verify, `_Rejected` in replay.
  - Tests with `1e999`, `NaN` and a 5000-digit integer in `data`.
- **Checked by:** probe output above.

### C-05 MEDIUM: `trace verify` follows symlinks and opens FIFOs and devices; it can hang or read without bound

- **File:line:**
  - `src/sentinel/audit/verify.py:434-452`: `path.stat()` follows links and reports size 0 for a FIFO or a device, then `_read_lines` at `:111` runs `open(path, "rb")` and iterates lines with no per-line read bound.
  - PR records at `verify.py:378-386`: `stat()` and `read_text()` also follow links.
  - The writer opens `system.jsonl`, `<run>.jsonl` and the `.lock` files without `O_NOFOLLOW` (`writer.py:458`, `tracefile.py:50` and `:90`).
- **Decision violated:** the L186 rule that reads from the data directory use `O_NOFOLLOW` on regular files only (its intent: a hostile file cannot make the reader open something else). 05 robustness rule: no unbounded memory, no missing timeout. `trace show` (`cli.py:780-800`) and `replay` (`replay.py:78-95`) already do this correctly.
- **Reproduction** (probe `p6_verify_open.py`):
  - `symlink exit 0 ['trace verify: … (851 bytes, 2 events checked)', 'chain: intact …']`: a trace file elsewhere was verified through the link.
  - FIFO: `fifo run exit=124`: verify blocked until `timeout 8` killed it.
  - A link to `/dev/zero` would read one unbounded "line" into memory. This is argued from the code and was not run, for host safety.
- **Precondition:** write access to `.sentinel/`, so this is local only.
- **Fix:**
  - Reuse replay's `_open_trace`: `O_NOFOLLOW | O_NONBLOCK`, `fstat` with `S_ISREG`, the size cap on the opened descriptor, and `readline(max_line_bytes + 1)`. Do the same for PR records.
  - Add `O_NOFOLLOW` to the writer's trace and lock opens.
  - Tests: a symlinked trace and a FIFO each exit 2.
- **Checked by:** probe output above, and code reading.

### C-06 MEDIUM: the REPLAY label is not on every screen (03 §12), only once every 50 events (L203(4))

- **File:line:** `src/sentinel/audit/replay.py:54` (`SECTION_EVENTS = 50`) and `:266-273`; `MAX_LINES_PER_EVENT = 60` at `:53`.
- **Decision violated:**
  - 03 §12: replay shows "a REPLAY label on every screen".
  - 05 §1 rule 3 and CLAUDE.md rule 3: a replay is always labelled.
  - 14 L203(4) set a banner every 50 events. An event renders up to 60 lines, and a `policy.decision` renders at least 11 (`render.py:131-153`), so hundreds to about 3,000 lines can pass between banners. A paged or scrolled view, or a screenshot, can show a full screen of recorded events with no label.
  - Per the brief, where a decision or brief contradicts the primary spec, the finding goes to the lead.
- **Fix:** print the banner every N output lines (N ≤ 40) rather than every 50 events, or prefix every rendered line with `REPLAY│`. Test: every window of 40 consecutive output lines contains the label.
- **Checked by:** code reading (line counts from `render.py`).

### C-07 LOW: redaction can make a valid event unwritable; capping before redaction can split a value

- **File:line:** `src/sentinel/audit/writer.py:331-346` re-validates after redaction and refuses with `redaction_invalid`. The callers cap before the sink: `src/sentinel/tools/gate.py:465` (`summary[:300]`), `:548` (`[:500]`), `src/sentinel/llm/client.py:674` and `src/sentinel/killswitch/kill_path.py:453`.
- **Decision violated:** 13 §2 L20, whose order is redact, then cap: "capping first could split a token". K14 holds (the write fails closed), but the record of the action is lost.
- **Reproduction** (probe `p5_redaction_growth.py`, real P2-06c `Redactor`, a 10-character value generated at runtime): `summary len 299 -> 306`, then `write: failed redaction_invalid`; the same value in a 201-character summary is persisted, and the value is not in the file. Today's gate summaries are short fixed forms, so this is mostly latent. A caller that caps untrusted text at the field maximum loses the event. If a registered value is cut by such a cap, its prefix no longer matches the needle and reaches the trace.
- **Fix:** after redaction, the writer caps `summary` at 300 characters with a marker instead of refusing the event. Callers stop capping untrusted text at the exact field limit before the sink. Test: a 299-character summary containing a registered value is persisted, redacted and capped.
- **Checked by:** probe output above.

### C-08 LOW: any EventSink caller can write a `trace.torn_tail` marker

- **File:line:** `src/sentinel/audit/writer.py:170-171` refuses only `trace.closed`.
- **Decision violated:** 14 L183 and 16 L-I24: the writer appends the marker. Verify trusts the marker to classify the line it names (`verify.py:161-200`).
- **Reproduction** (probe `p7_forged_marker.py`): `write(trace.torn_tail) by a caller: persisted None`. The effect is limited: a forged marker either becomes an `invalid` finding, or relabels a malformed line as a "torn line", and verify still exits 1.
- **Fix:** refuse `TRACE_TORN_TAIL` in `write()` as `use_close_run` is refused, and add a test.
- **Checked by:** probe output above.

### C-09 LOW: verify accepts non-canonical line bytes

- **File:line:** `src/sentinel/audit/verify.py:118-134` and `:211`. The HMAC is recomputed from the `json.loads` dict, never compared against the line bytes. Duplicate keys are accepted (last one wins), while replay rejects them.
- **Decision violated:** 04 §9 and L82 define a single canonical form, so the committed bytes and the verified content should be identical.
- **Reproduction** (probe `p2_keys_and_numbers.py`, case 5): seq 3 re-serialised with reversed key order and `", "`/`": "` separators gives `exit=0` and `chain: intact`. All parsers in use (Python `json`, pydantic's jiter, JS `JSON.parse`) take the last duplicate, so I found no semantic difference between them.
- **Fix:** require `canonical_json_bytes(raw) + b"\n" == line` (a `noncanonical` finding), refuse duplicate keys, and add a test.
- **Checked by:** probe output above; pydantic and `json` duplicate-key behaviour checked with `uv run python -I -c …` (`pyd json: a='second'`, `json.loads: {'a': 'second'}`).

### C-10 LOW (event page): a 500 response carries none of the fixed security headers

- **File:line:** `src/sentinel/monitor/app.py:170`. `add_middleware` places `SecurityMiddleware` inside Starlette's `ServerErrorMiddleware`, so a 500 bypasses `guarded_send`. `src/sentinel/monitor/security.py:15-16` claims "Every response, errors included, gets the CSP and the other fixed headers".
- **Decision violated:** 14 L106; 03 §12.
- **Reproduction** (probe `p4_monitor_500.py`, in-process ASGI client, a reader that raises; no socket opened): `login 303 cookie set: True`, then `GET /api/runs -> 500 'Internal Server Error'`, with `content-security-policy: None`, `x-content-type-options: None`, `referrer-policy: None`, `cache-control: None`. The body is fixed plain text, so nothing can be injected. uvicorn logs the traceback at ERROR level, and today's `Run` documents hold no secrets.
- **Fix:** make the security layer the outermost ASGI wrapper (return `SecurityMiddleware(FastAPI(...))` from `create_app`), or catch exceptions inside it and send a fixed 500 that carries the headers. Test: a raising reader gives a 500 with all four headers.
- **Checked by:** probe output above.

## Coverage: what I checked and found as specified

| Item | Status | How | Result |
|---|---|---|---|
| A1 one write path: JSONL first, then SQLite, JSONL wins | checked | read `writer.py:397-498`, `catchup.py:141-190`; ran `grep -rnE "\b(INSERT\|UPDATE\|DELETE FROM\|REPLACE INTO)\b" src/sentinel \| grep -v storage/`; tests | as specified: no other SQL writer, no other trace writer; the ledger table is derived from `ledger.*` events (`index.py:88-108`) |
| A2 fail closed, bounded kill write, thread-safe | checked | `WriteResult` on every path (`writer.py:167-220`); trace lock = in-process lock plus `flock` with a deadline (`tracefile.py:42-69`); per-thread SQLite connections; the kill path wraps writes in `call_bounded` (`kill_path.py:322`, P2-16) | as specified; note that a failed `close()` or a failed directory fsync after a successful append reports FAILED for an event that is in the file (over-recorded, not lost; safe direction) |
| A3 redaction hook, single factory, no raw data in errors | checked | `writer.py:313-346` redacts the summary and every `data` string, keys included, before the lock and the hash; the redactor is required (`TypeError`); `wiring.make_event_sink` is the only `EventWriter(` in `src/`; every `.env` value is registered (`config.py:625-631`); error classes and logs are static strings | as specified, apart from C-07; the hook adds no pattern of its own |
| A4 gap-free `seq`; system events carry `scope: system` | checked | `seq` is taken from the file head under the lock; model validator `events.py:422-441`; concurrency tests pass | as specified |
| A5 persisted state | checked | `state.py`: each operation is one `BEGIN IMMEDIATE` transaction; day spend is a read-modify-write inside one transaction; a rebuild keeps kill, budget and spend (`delete_trace_rows` touches only index tables) | as specified; L207(4), the unredacted kill reason in SQLite, is a known open item of P2-16 and was not re-reviewed |
| A6 chain: HMAC, genesis, canonical form, key, fingerprint, constant time | checked | `chain.py`; canonical JSON (`common.py`: sorted keys, `,`/`:` separators, UTF-8, `allow_nan=False`); key of at least 32 bytes or `ChainKeyError`; `repr` hides the key; the fingerprint is filled by the writer (`writer.py:336-338`); `hmac.compare_digest` | as specified; verify does not check canonical bytes (C-09) |
| A7 `trace verify` | partly met | edits, gaps, reorders, duplicates: tests pass. Cut tail: **C-01, C-02**. Another key and `--no-key`: **C-03**. FIXED run without a PR record fails (`verify.py:465-468`). REBUILT is printed for `rebuilt=1`, but that flag is unkeyed (C-01). Blob references are typed `Sha256Hex` in the event payloads (`events.py:149,183,241`, `evidence.py:186`), so a bad reference makes the event invalid; verify and replay resolve no blob. `read_blob` (`blobs.py:52-57`) has no caller, but it neither validates the hash nor uses `O_NOFOLLOW`: fix it before P4-04 uses it (L186). Wording "detects edits and gaps": present | C-01, C-02, C-03, C-04, C-05 |
| A8 torn writes | checked | `writer.py:416-474`: a torn line is never moved or rewritten; `\n` plus the marker are appended; a failed append truncates only its own bytes back to `size_before`; `catch_up` marks a torn tail and leaves it in place; verify reports `torn_line` and `torn_tail` (exit 1) | as specified; C-08 (caller-forged marker) |
| P2-18 replay: executes nothing | checked | import closure: `python -I -c "import sentinel.audit.replay"` loads only `sentinel.audit.{chain,render,replay}` and `sentinel.domain.*` (no tool, sandbox, forge, LLM or kill switch); replay writes nothing; `O_NOFOLLOW`, regular file only, size and line caps, depth cap, duplicate keys and NaN refused | as specified, apart from C-04 (crash, before any output) |
| P2-18 replay: REPLAY label | partly met | banner first and last; provenance and chain status in header and footer; a FAILED chain renders and exits 1; content lines are indented or start with `#seq`, so a hostile value cannot imitate a column-0 banner line | C-06 |
| P2-15 / O6 network | checked | `server.py`: the host is the constant `127.0.0.1`; a configured host other than that is refused (also in `create_app`); `access_log=False`, `proxy_headers=False`, `ws="none"`; the Host allowlist runs on every route (`security.py:164-166`) | as specified; the integration test runs a real socket on loopback (not re-run by me outside the suite) |
| O7 session | checked | `parse_qs` on a body capped at 4 KiB; `secrets.token_urlsafe(32)` session IDs in memory; `hmac.compare_digest`; cookie `HttpOnly; SameSite=Strict`; only `/login` (GET and POST) and `app.css` skip the session check; Origin checked on POST; query string never read; logs carry no value; global failure limit of 10 per 60 s | as specified (a local process can trigger the global login limit, a local denial of service only) |
| O8 rendering | checked | CSP equals 03 §12 plus `form-action 'self'`; `nosniff`, `no-referrer`, `no-store` on every middleware response; no inline script; `app.js` uses only `textContent`, `replaceChildren` and fixed class maps; `grep -rnE "innerHTML\|outerHTML\|insertAdjacentHTML\|document\.write\|eval\(\|new Function" src/sentinel/monitor` found nothing (exit 1); the SSE payload is `json.dumps(ensure_ascii=True)`, so no framing break | as specified, apart from C-10 |
| O9 data path | checked | the page reads `SqliteIndex.events_since` (redacted JSONL by offset) and `list_runs` (fixed fields); the token is never in HTML, JS or CSS (test) | as specified |
| Secret in a trace, blob, log or page | checked | writer redaction (summary, data, keys, blobs); blob over the cap stored as head plus marker (L204(4)); CLI internal errors withheld; Typer `pretty_exceptions_show_locals=False` | none found apart from the split case in C-07 |
| Token in logs | checked | `security.py` and `app.py` log fixed strings only; uvicorn access log off | none found |

## Commands run (real output, shortened only where marked)

```
$ date -u                       -> Fri Nov 27 08:36:58 PM UTC 2026
$ git rev-parse HEAD            -> 9a500473ded72faa52e8ea45cfb1e187fb788367
$ test ! -e .env && echo NO_ENV_FILE -> NO_ENV_FILE
$ uv run pytest -q -rs -p no:cacheprovider tests/unit/audit tests/unit/storage tests/unit/monitor \
    tests/contract/test_eventsink_contract.py tests/integration/test_monitor_serve.py \
    tests/unit/test_wiring.py tests/unit/test_redactor.py
  -> 273 passed in 13.96s
$ uv run pytest -q -rs -p no:cacheprovider -m "not docker"
  -> SKIPPED [1] tests/e2e/test_llm_live.py:83: LIVE-01 not run: no ANTHROPIC_API_KEY in .env (a worktree has no .env)
  -> 2300 passed, 1 skipped, 29 deselected in 71.08s (0:01:11)
$ uv run ruff check src/sentinel/audit src/sentinel/storage src/sentinel/monitor src/sentinel/wiring.py
  -> All checks passed!
$ git status --short            -> (empty, at start and end)
```

Docker tests were not run: no component in this scope starts a container.

## Verdict

Safe for G2 in this area: **no, blocked by C-01 and C-02.** `trace verify` does not detect a cut tail when the host anchor is rewritten without the key. L184 and the 04 §9 claim require that it does. The MEDIUM findings should be fixed or deferred with a written reason under P2-13 step 4(b).

## Three largest risks

1. The unkeyed SQLite anchor, with no requirement for `trace.closed`, lets anyone with write access to `.sentinel/` cut the end of a run or of the system trace. Verify then still says MATCH (C-01, C-02).
2. The "another key" result is decided by the one editable field in the trace, `key_fingerprint` (C-03). Once L185's distinct exit code is added, that field could turn an edit into "not checkable here".
3. The trace readers are hardened unevenly. `replay` and `trace show` are strict, while `verify` follows links, accepts non-canonical bytes and crashes on hostile numbers (C-04, C-05, C-09).

## Tests I wish existed

- The L184 test itself: close a run, cut 1 and 2 events, rewrite or delete every host anchor without the key, and assert that verify exits with a non-zero code. Do the same for the system trace against a kill report.
- An anchor-MAC test: flip `final`, `rebuilt` or `seq` in SQLite without the key and assert MISMATCH.
- Verify with the right key on a trace whose fingerprint and one summary were edited: assert `[edit]` and exit 1.
- Verify and replay fed `1e999`, `NaN`, a 5000-digit integer, a symlinked trace and a FIFO: assert they exit 2 or 1 with a line number and never raise.
- A replay label-density test: every 40 consecutive output lines contain `REPLAY`.
- Event page: a raising reader gives a 500 that carries the four fixed headers.
- Writer: a 299-character summary containing a registered value is persisted, redacted and capped.

## Re-check (16 L-K9): branch `origin/p1/P2-12b-fix-17`, head `9c58d2b` (fix `593485b`)

- **When and where:** 2026-11-27, 21:30 to 21:37 UTC, by the same reviewer (C), in a fresh Opus context.
- **Checkout:** the worktree was gone. I cloned `9c58d2b9c7f00923f2128789d968420d7fac781b` into `scratchpad/rc2` (`git rev-parse HEAD` printed that hash). It has no `.env` (`NO_ENV_FILE`), and `git status --short` was empty.
- **What I read:** only `git diff 593485b^..593485b` and the resulting code. I did not read the author's notes.
- **Probes:** in `scratchpad/p2/rc/probes/` (`r1_seal.py`, `r2_system.py`, `r3_nan.py`, `r4_open.py`, plus the pass-2 probes `p2`, `p3` and `p6` re-run). Their data directories were under the scratchpad and were deleted afterwards.

### Results per finding

| ID | Verdict | Evidence (real probe output, shortened) |
|---|---|---|
| C-01 | **fixed as reported** | Closed run; tail cut; SQLite row rewritten without the key. **1a:** `run.outcome` kept, old seal kept: `exit=1`, `[anchor] … keyed seal does not verify` and `[closing] … no trace.closed although run.outcome at seq 6 says the run ended`. **1b:** seal cleared: `exit=1`. **1c:** `run.outcome` and `trace.closed` cut, seal cleared: `exit=1`. **1d:** row deleted: `exit=1` (`no keyed SQLite anchor … removed or lost`). Residual: C-11 below. |
| C-02 | **fixed as reported** | Kill reports now carry `system trace head: seq N hash H` (`kill_path.system_head_line`), and `verify --system` checks each one. **A:** 2 system events cut, row rewritten: `exit=1` (seal MISMATCH, and the kill report head `is ahead of the file`). **B:** row deleted, then the writer's next system write rebuilt it as REBUILT: still `exit=1`, because of the kill report. Residual: C-11 (**C:** a kill report's head edited to an earlier event, no key needed, gives `exit=0`). |
| C-03 | **fixed in `verify_trace`; one residual (LOW)** | Another key gives `exit=8` (`OTHER_KEY_TEXT` = "written under another key: HMAC not checkable here"). Fingerprint plus seq-3 summary edited under the right key gives `exit=1` with `[edit] seq 1 … the fingerprint was changed` and `[edit] seq 3 … HMAC does not recompute`. Residual C-03r: `verify_trace(no_key=True)` exists, but `sentinel trace verify` has no `--no-key` option (`grep -rn "no.key" src/sentinel/cli.py` finds nothing), and the no-key error message tells the user to run `--no-key`, which does not exist. Fix in `cli.py` (P2-10's or the lead's file). |
| C-04 | **fixed** | `1e999`, `NaN`, `-Infinity` and a 5000-digit integer each give verify `exit=1 [malformed] … JSON rule broken (…)` and replay `exit=2 REJECTED: … line 3: JSON rule broken (…)`. Neither crashes. |
| C-05 | **fixed** | Symlinked trace: `exit 2 … refused: … (Too many levels of symbolic links)`. FIFO: `exit 2 … refused: not a regular file`, returned at once (the `timeout 8` wrapper exited 0, not 124). PR records and kill reports are read through `_read_small` → `open_regular` (`O_NOFOLLOW \| O_NONBLOCK`, regular file, size cap). The writer's own opens are unchanged (the defence-in-depth note in C-05; LOW). |
| C-06 | **resolved by the lead's reading** | `replay.py:56`: `SECTION_EVENTS = 20` ("the lead's reading of every screen"). At up to 60 lines per event, as many as 1,200 lines can still pass between banners. I accept this as the lead's decision; it is not a blocker. |

### Schema 1 → 2 migration and the anchor seal

- **Migration is safe** (probe `r1_seal.py` case 4; the schema-1 database was simulated by `DROP COLUMN mac` and `user_version = 1`):
  - `_ensure_schema` re-reads `user_version` under `BEGIN IMMEDIATE`, so concurrent openers migrate once. It then adds `mac` with `ALTER TABLE` in the same transaction and sets the version to 2.
  - Verify on the schema-1 file opens it read-only, prints `MISMATCH … carries no keyed seal`, exits 1, and leaves it at `user_version 1`.
  - The first writer migrates it: `user_version 2 mac column: True`, and the row stays unsealed. Verify then still gives `exit=1`. After `catch_up` the row is `rebuilt` and verify prints `REBUILT … (derived from this file, not independent)` with exit 0.
  - So the author's claim holds: an unsealed old anchor fails closed in verify and is rebuilt, flagged REBUILT and never MATCH, when the writer next touches it.
  - Consequence for evidence: every trace written before the fix now verifies as REBUILT at best. Any G2 `trace verify` output shown as MATCH must come from a run made after this fix.
- **Forging a seal without the key:** not possible directly. The seal is `HMAC(key, "sentinel/anchor/v1\0" ‖ canonical JSON of trace_id, seq, hash, final, rebuilt)`, compared with `compare_digest`, and the trace ID is bound into it.
- **The writer acts as a sealing oracle** in two ways (probe `r1_seal.py`):
  - Case 2: an anchor row that is deleted or has its `mac` cleared is rebuilt from the file (cut or not) and sealed as REBUILT by the writer. This happens on the next write to that trace (live today for the system trace, at any `stop`, `rearm` or budget event) or on `catch_up` and `rebuild_index`. Verify then exits 0 with a NOTE.
  - Case 3: rollback. A saved, earlier sealed row restored against a trace cut back past it verifies as `MATCH … the index lags the file by 1 event(s)` with `exit=0`. The writer's `catch_up` then reseals it as a fresh `MATCH` with `rebuilt=0` for the cut head (case 3b). This is the limit the author states (`ROLLBACK_LIMIT`, printed by verify).

### New finding from the re-check

**C-11 MEDIUM** (residual of C-01 and C-02; not a regression): a non-key holder can still get exit 0 for a cut trace without saving anything beforehand.

- **File:line:** `src/sentinel/audit/catchup.py` (`reconcile_trace`, `row["mac"] is None` → `force_rebuild = True`); `src/sentinel/audit/writer.py:_sync_index` (a missing or unsealed row → rebuild and reseal); `src/sentinel/audit/verify.py:_sqlite_anchor` (REBUILT adds no finding) and `_report_anchors` (the kill-report head line is not keyed).
- **Decision violated:** the intent of 14 L184 ("cut the tail and rewrite every host anchor without the key → verify fails").
- **Steps:**
  1. Cut the tail.
  2. Delete the anchor row, or `sentinel.db` (which also removes the `runs` record), or clear its `mac`.
  3. Wait for the writer's next touch of that trace.
  4. For the system trace, also edit each kill report's head line to an earlier `(seq, hash)` taken from the trace.
- **Result:** verify prints REBUILT plus a NOTE and exits 0 (`r1_seal.py` case 2; `r2_system.py` case C).
- **Why MEDIUM, not blocking:** the author documents it as a limit ("a cut made before the rebuild is not seen through it"; rollback). It needs write access to `.sentinel/`, which the sandbox never has (D13). And the run's own G2 output stays MATCH.
- **Fixes, smallest first:**
  - (a) Make verify exit non-zero, with a distinct code such as "tail not independently anchored", when the only SQLite anchor is REBUILT and no keyed record vouches for the tail: a run trace without `trace.closed`, or the system trace without a keyed kill-report head at its last seq.
  - (b) Key the kill-report head line with `HMAC(key, label ‖ seq ‖ hash ‖ report name)`.
  - (c) Optionally, on a schema-2 database, treat a NULL `mac` like `anchor_tampered` (keep it, report it) rather than auto-rebuilding it. Rebuild only rows migrated from schema 1 or on an explicit operator rebuild.
- **Wording:** align the `trace verify --help` text (`cli.py`), which still names only the key-holder limit, with the printed `ROLLBACK_LIMIT`.

### Re-check commands

```
$ git -C <repo> rev-parse origin/p1/P2-12b-fix-17   -> 9c58d2b9c7f00923f2128789d968420d7fac781b
$ uv run pytest -q -rs -p no:cacheprovider -m "not docker"   (in the clone)
  -> SKIPPED [1] tests/e2e/test_llm_live.py:83: LIVE-01 not run: no ANTHROPIC_API_KEY in .env (a worktree has no .env)
  -> 2421 passed, 1 skipped, 30 deselected in 84.61s (0:01:24)
$ uv run ruff check src/sentinel/audit src/sentinel/storage src/sentinel/killswitch -> All checks passed!
```

### Re-check verdict

**MERGE.**
- C-01, C-02, C-04 and C-05 are fixed as reported, C-03 is fixed in the verify module, and C-06 follows the lead's reading.
- The fix is strictly stronger than `main`, and I found no regression. Writes fail closed on a tampered seal, and the migration is safe.
- Open, for P2-13 (fix or defer with a written reason): C-11 (MEDIUM), C-03r (LOW: `--no-key` not wired in the CLI), and the pass-2 LOW findings C-07 to C-10. C-09 is unchanged: a re-serialised line still gives `exit=0`.
