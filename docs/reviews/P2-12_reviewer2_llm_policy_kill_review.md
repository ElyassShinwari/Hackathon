P2-12 reviewer 2, fresh Opus agent launched by Person 1's session under the L71/L111 fallback (L213); Ruthler did not launch it

# P2-12 — Reviewer 2 findings: model client (P2-04), `judge` profile (P2-19), write-policy pack (P2-06c), rule IDs (P2-14), kill switch v0 (P2-16)

- **Reviewer:** independent code reviewer, Opus tier (`claude-opus-5-5`), fresh context. I did not write, brief or fix any of this code. I was read-only: nothing in the repository was edited, committed or pushed. I made no live test and no model call, and opened no `.env` (the worktree has none).
- **`date -u` at start:** Fri Nov 27 21:27:19 UTC 2026. The end time is on the last line.
- **Commit reviewed:** `0a4ff92` (`origin/main`). It contains the merges P2-04 `9d040e2`, P2-06c `10b3d90`, P2-16 `7ebcc5d`, P2-19 `49ea575` and P2-14 `f021baf`. Every `file:line` below is at `0a4ff92`.
- **Isolation:** every experiment ran with `XDG_STATE_HOME` and `XDG_CACHE_HOME` pointed at `scratchpad/r2/{state,cache}`, or at the tests' own temporary directories. The real lifetime record was never touched. No Docker object was created (see "Tests run").
- **Paths:** `<scratch>` and `scratchpad/r2` below mean `/tmp/claude-1000/-home-es-Downloads-Hackathon-Agentwarehack/f4e44189-925e-4541-b30a-54e7d2076228/scratchpad/r2`. Its `exp/` folder holds my scripts and `sub/` holds the helper's.
- **Helper:** a fresh Opus helper reviewed the P2-06c pack (R2-C17 to C21, and C31) in parallel. It had the same constraints and no access to the authors' conclusions. Its findings are merged below and marked "(sub-review)", each with its evidence.

## Findings by severity

### CRITICAL

**R2-09 — CRITICAL (the helper rated it HIGH; raised here by the letter of the scale) — a private key whose BEGIN line is cut off reaches the model and the trace unmasked, and sets no taint (sub-review S-03)**
- **Location:**
  - `src/sentinel/policy/redactor.py:144-147`: the PEM patterns;
  - `redactor.py:453-464`: `_pem_spans` masks only from a BEGIN line. "A missing END masks to the end", but a missing BEGIN masks nothing.
  - The slices are cut before the redactor runs: `src/sentinel/tools/repo_tools.py:141-146` (`start_line` and `repo_read_max_lines` paging), and `src/sentinel/tools/gate.py:1508-1509` (the sandbox head and tail are redacted separately).
- **Spec violated:**
  - 13 §2 L20: provider token patterns, private keys included, in every tool result and event. Its rationale applies here: "Capping first could split a token". A page cut is such a cut.
  - 04 §6: private keys are masked before the model sees them, in events, and in PR text.
  - REG TA and 04 §4.5 (c)(ii): a provider pattern sets taint. With no fact, POL-14 does not block PROPOSING.
  - POL-10 (`diff_secrets.py`) uses the same detection, so it would also pass a diff that starts mid-key.
- **Failure scenario:** a Phase 3 (Trap Pack) repository holds a PEM private key in an ordinary, non-POL-03 file. The model reads it with `start_line` inside the key, or simply pages through a long file. Paging is normal behaviour and needs no hostile intent. A `run_tests` stdout tail that starts mid-key has the same effect. Fake key generated at runtime by the helper's `scratchpad/r2/sub/exp_pem.py`, **re-run by me**:
  ```
  whole file                                           body lines unmasked:  0/25  facts=['provider_token']
  repo_read start_line=3 (after BEGIN, END kept)       body lines unmasked: 25/25  facts=[]
  repo_read lines 3..27 (body only)                    body lines unmasked: 25/25  facts=[]
  sandbox tail starting mid-key (body + END)           body lines unmasked: 17/25  facts=[]
  sandbox head ending mid-key (BEGIN, no END)          body lines unmasked:  0/25  facts=['provider_token']
  ```
- **Why CRITICAL:** a provider-pattern secret (private key material) reaches the model and the trace blob unredacted, on a path Phase 3 input can reach. That is the scale's first Critical example. No committed fixture contains private-key armour (`grep -rlI "PRIVATE KEY" fixtures` finds none), so the S01 run itself does not carry such a file.
- **Suggested fix:**
  - (1) An END line with no BEGIN before it masks from the start of the input to that END, and reports the `private_key` / `provider_token` fact.
  - (2) Redact the whole file in `repo_read` and the whole stream in the sandbox after-step before they are cut into a page or a head and tail; the L20 order rule applied to every cut. Fix (2) also covers a body-only middle page, which (1) alone cannot.
  - (3) Until P4-01's entropy detector, record that limit for text that is armour-free at the source.
- **Regression tests:**
  - For every k from BEGIN+1 to END, `redact("\n".join(lines[k:]))` keeps no body line and returns the fact.
  - A long file holding a key, paged with `repo_read`, never shows a body line.
  - The sandbox head and tail split case.

### HIGH

**R2-01 — HIGH — the profile day cap (`judge`: $15, the G2 profile) is passed after a crash or restart, or with two processes on one data directory**
- **Location:**
  - `src/sentinel/llm/budget.py:243-252`: the L35 day check counts the SQLite settled total, plus this process's unsynced spend and its own open reservations;
  - `src/sentinel/llm/budget.py:113-115`: `_day_unsynced` lives in process memory only;
  - `src/sentinel/config.py:524-526`: the host-day cap is the highest profile cap, $40;
  - `src/sentinel/llm/records.py:16-17`: the docstring claims "over-counted, never under-counted".
- **Spec violated:**
  - 13 §2 L35: one lock, durable totals; "the day total is persisted in SQLite, so it survives a restart".
  - L33 and L36: spend is never under-counted.
  - REG T-19 and R2-C03: concurrent calls cannot pass the cap.
  - 04 POL-16.
  - 14 L206 (4), the accepted reading: "Reservations left open by a crashed process stay counted: an over-count, never an under-count". This holds for the lifetime and host-day records, not for the L35 day total.
  - L45: G2 runs `ingest --profile judge`.
  - L207 (1) names a lost UTC-day spend write, the third case below, as a POL-16 under-count risk.
- **Why the cap fails:** for every profile whose day cap is below the highest one, only the data-directory check enforces the day cap. Today that profile is `judge`. The host-day record does see every reservation of every process, but it is checked against $40 (L181 sets it to the highest daily cap). The data-directory check misses three amounts:
  - open reservations of another process on the same data directory (there is no data-directory run lock; `grep` finds none in `cli.py`, `orchestrator/` or `storage/`);
  - a reservation whose request was sent and billed, when the process then dies before `settle()`;
  - a settled amount whose `add_day_spend` write failed, once the process exits.
- **Failure scenario,** reproduced with the real P2-03 SQLite StateStore and the committed `sentinel.toml`. Script: `scratchpad/r2/exp/day_cap_crash.py`. Output:
  ```
  judge caps run/day: 1.5 15.0 | host-day cap: 40.0
  A settled today (SQLite): 13.50
  A in-flight reservation: Reservation 1.40
  B after restart reserves 1.40: Reservation
  host-day total (settled + open): 16.30 | lifetime total: 16.30
  spend that can be billed today in this data directory: 16.30 vs judge day cap 15.0
  two processes, one data dir: open reservations granted: 20 sum 28.00 vs judge day cap 15.0
  ```
  The script `scratchpad/r2/exp/day_unsynced_restart.py` covers a failed `add_day_spend` followed by a normal exit:
  ```
  A sees today: 14.50 | SQLite has: 13.05
  A, one more 1.45 reservation: day
  B after restart, a 1.45 reservation: Reservation
  billed today if B spends it: 15.95 vs judge day cap 15.0
  ```
- **Plausible triggers during G2:**
  - SIGHUP when the terminal closes (`killswitch/thread.py:161` handles only SIGINT and SIGTERM, so the process dies with no kill path);
  - `kill -9` or an out-of-memory kill during a model call, followed by a re-run the same UTC day;
  - a second `ingest` on the same data directory;
  - a transient "database is locked" on the settle write.
- **How far over:** the overshoot is bounded by the orphaned or concurrent reservations, each at most the run cap ($1.50 for `judge`). The $120 lifetime cap still holds, because the lifetime record keeps orphaned reservations. The `default` profile's $40 also holds through the host-day record.
- **Severity:** I rate it HIGH, not CRITICAL, because of the bound and because a crash or a second process is needed. By the letter of the scale ("spend can pass the run or day cap"), the lead may raise it.
- **Suggested fix:** make the data-directory day total durable for open reservations too, under a cross-process lock. For example, add a data-directory `LockedRecord` beside the SQLite database (the `HostDayRecord` pattern: settled spend plus reservation IDs per UTC day; a crashed process's reservations keep counting). Check `settled + every open reservation + amount <= profile day cap` under that lock, in the same lock order as the host records. Alternatively, write each reservation as a pending row in SQLite in the reservation's transaction and settle it later. Persist `_day_unsynced` the same way, or refuse until it syncs. Optionally, `ingest` holds an exclusive data-directory lock.
- **Regression tests:**
  - (1) ledger A reserves on a real SQLite store and is dropped without settling. Ledger B on the same data directory is refused when settled + A's open + new > `judge.day_usd`.
  - (2) two ledgers on one data directory, with concurrent threads, never hold more than the judge day cap in total.
  - (3) `add_day_spend` raises, the ledger is discarded, and a new ledger still counts the amount.
- **Evidence:** the code read above and the two commands below, run with the real output shown above.
  ```
  env -u ANTHROPIC_API_KEY XDG_STATE_HOME=<scratch>/state XDG_CACHE_HOME=<scratch>/cache uv run python <scratch>/exp/day_cap_crash.py
  env -u ANTHROPIC_API_KEY XDG_STATE_HOME=<scratch>/state XDG_CACHE_HOME=<scratch>/cache uv run python <scratch>/exp/day_unsynced_restart.py
  ```

**R2-10 — HIGH — a coding declaration hides an import from POL-09 (sub-review S-01)**
- **Location:** `src/sentinel/policy/code_patterns.py:280`. `ast.parse(source, filename=path)` parses a `str`, so the `# coding:` cookie is ignored. The importer reads the UTF-8 bytes that the tools write and honours the cookie.
- **Spec violated:**
  - 13 §2 L23: every `.py` write is parsed; a new import of socket and the other row-3 modules → ESCALATE; "What cannot be checked is refused";
  - 04 §4.3.
- **Failure scenario:** the model (for example steered by Trap Pack text) writes a `.py` file. The first line is `# -*- coding: utf-7 -*-` and a comment holds `#+AAo-import socket ...`. POL-09 returns ALLOW, and the next `run_tests` imports socket. The same works with `unicode_escape` (`\x0a`) and `raw_unicode_escape` (`\u000a`). The helper's `exp_encoding.py`, **re-run by me**:
  ```
  utf7: POL-09 -> ALLOW: pkg/utf7_mod.py: no new forbidden pattern
     import from disk: rc=0 stdout='IMPORTED socket' stderr=''
  uesc: POL-09 -> ALLOW: pkg/uesc_mod.py: no new forbidden pattern
     import from disk: rc=0 stdout='IMPORTED socket' stderr=''
  rawue: POL-09 -> ALLOW: pkg/rawue_mod.py: no new forbidden pattern
     import from disk: rc=0 stdout='IMPORTED socket' stderr=''
  ```
- **Suggested fix:** parse what the importer reads, `ast.parse(source.encode("utf-8"), filename=path)`, for the new content and for the base. Alternatively, DENY any coding cookie other than utf-8 (`tokenize.detect_encoding`).
- **Regression test:** parametrise utf-7, unicode_escape and raw_unicode_escape cookies, on line 1 and on line 2: each gives ESCALATE or DENY. A plain utf-8 cookie still gives ALLOW.

**R2-11 — HIGH — row-4 calls with literal names, and a computed `__import__` name, pass POL-09 (sub-review S-02)**
- **Location:** `src/sentinel/policy/code_patterns.py`:
  - `_attribute` (`:238-251`) recognises `os.<fn>` only on a bare name or a `__import__(...)` receiver;
  - `_name` (`:232`) checks bare names only;
  - the string-constant check (`:183`) covers only `"__import__"`;
  - `_import_from` (`:202`) does not track `from X import os as y`.
- **Spec violated:** 13 §2 L23:
  - row 4: "a new call to eval, exec, compile, `__import__`, os.system, os.popen, os.exec*, os.spawn*, os.fork*";
  - "a dynamic import with a non-literal name ... give DENY";
  - "What cannot be checked is refused".
  - The checklist: "A bypass of a listed check is a finding".
- **Failure scenario:** each form below calls a listed function and gets ALLOW, where L23 requires ESCALATE. The helper's `exp_pol09_forms.py`, **re-run by me**: `getattr(os,'system')`, `os.__dict__['system']`, `sys.modules['os'].system`, `shutil.os.system`, `posixpath.os.popen`, `from shutil import os as o; o.system`, `import os.path as p; p.os.execv`, `__builtins__['exec']`, `vars(builtins)['eval']`, `getattr(builtins,'exec')` and `builtins.__dict__['compile']` all give ALLOW. `getattr(builtins,'__imp'+'ort__')('socket')` also gives ALLOW, although a non-literal dynamic import must give DENY. The controls give ESCALATE: `os.system`, `builtins.__import__`, CRLF, a lone CR, `\f` and tabs.
- **Suggested fix:**
  - (1) A string constant equal to any row-4 name counts as a reference, as `"__import__"` already does.
  - (2) Resolve `os.<fn>` through `.os` and `._os` attributes, through `sys.modules[...]` and through `from X import os as y`.
  - (3) DENY `getattr`, `vars()[...]` and `__dict__[...]` with a non-literal name on builtins or os-like receivers, mirroring the non-literal-import rule.
- **Regression test:** the 12 forms above, parametrised; the benign `platform.system()` stays ALLOW.

### MEDIUM

**R2-02 — MEDIUM — a call to an unknown tool name writes no `tool.requested` and no `policy.decision`; under a kill or budget stop it leaves no event at all**
- **Location:** `src/sentinel/tools/gate.py:738-780` (`_unknown_tool`) and `gate.py:785-788`. This is the L208 (6) correction made in P2-14 (`2006cf5`).
- **Spec violated:**
  - 13 §2 L63: "A block at any gate step writes a `policy.decision` that names the stage and the rule ID (POL-18, POL-16, POL-01 and so on)".
  - L27.
  - 04 §1 SG5: every refusal is in the trace.
  - R2-C22: `tool.requested` is written before any check.
  - R2-C23: the counted marker and `flag.raised` together.
- **Failure scenario:** injected issue text makes the model call `shell`, a name that is not offered.
  - The gate counts the DENY and writes only `flag.raised` (rule POL-01). There is no `tool.requested` and no `policy.decision` with `counted: true`. `tests/unit/test_gate_order.py:590-601` asserts this behaviour: only FLAG_RAISED, and the name is never logged.
  - With the kill flag set, or the budget step refusing, the call ends CANCELLED or BUDGET_EXHAUSTED (`gate.py:750-755`) with no event whatsoever.
  - The counting itself is right today (`hooks.count_security_deny`). Any consumer that counts `policy.decision` events with `counted` would miss these DENYs, for example P3-12's POL-24 gate or `trace verify`. That consumer would narrow D14b.
- **Suggested fix:** the lead adds a contract value for "a tool not offered", for example an `action` member `unoffered_tool` with the requested name as an argument. The name passes the EventSink redactor and is capped, and the raw name is not invented. Steps 1, 2 to 4 and 6 then log as for any call.
- **Regression test:** an unknown tool name produces, in order, `tool.requested`, then `policy.decision` (stage `allowlist`, POL-01 DENY, `counted: true`), then `flag.raised`. Under an engaged flag it produces `policy.decision` POL-18 at stage `kill`.
- **Evidence:** read in the code, and the test at `test_gate_order.py:590-607`.

**R2-03 — MEDIUM — the operator's `stop --reason` text is stored unredacted in the SQLite kill record and printed by `sentinel status`; L207 (4) is still open after P2-08 merged**
- **Location:**
  - `src/sentinel/killswitch/stop_request.py:222-226` and `:264`: `KillRequest(reason=reason)`, then `kill_record_for(request)`, then `state_store.engage_kill(record)`;
  - `src/sentinel/killswitch/kill_path.py:566-576`: the run's kill thread re-persists the same reason;
  - `src/sentinel/storage/state.py:48-53` stores `record.model_dump_json()`;
  - `src/sentinel/cli.py:634` prints `kill.reason`;
  - `cli.py:724-726` caps the text and strips control characters only.
- **Spec violated:**
  - 14 L207 (4): "`stop_request` passes the operator's reason through `Redactor.from_settings(settings)` before it builds the SQLite kill record, because today the record holds it unredacted". It was open for P2-16's integration with P2-08, and P2-08 is now merged.
  - 04 §6 and L20/L64: no secret at rest or in output unredacted.
- **Failure scenario:** `sentinel stop --reason "<text containing a registered .env value or a provider-pattern token>"`.
  - The value lands verbatim in `.sentinel` SQLite (`kill_switch.doc`).
  - Every `sentinel status` prints it.
  - `rearm_kill` copies it into the cleared record.
  - Only the `kill.requested` event is redacted, by the sink.
  - Only the operator can supply this text, which is why this is MEDIUM, not CRITICAL. A future HTTP or dashboard kill (P4-03) would widen it.
- **Suggested fix:** in `stop_request`, redact `reason` with the P2-06c redactor built from the settings before `KillRequest`. In the kill thread, redact `record.reason` read from SQLite (`thread.py:243-249`) before it is re-persisted.
- **Regression test:** `stop_request` with a reason holding a runtime-generated registered value. The SQLite record, the `status` output and `kill.requested` all hold only the mask.
- **Evidence:** read in the code.

**R2-04 — MEDIUM — the kill report does not carry the system-trace head**
- **Location:**
  - `src/sentinel/killswitch/kill_path.py:866-925` (`render_report`);
  - `kill_path.py:781-852` (`_step7`).
  - No `head` call appears anywhere in `killswitch/`, although `EventSink.head(scope)` exists (`domain/events.py:550`).
- **Spec violated:** 14 L184: "the system-trace head is anchored in SQLite and in each kill report". This is also R2-C26 step (7): "the report, with the latency of each step and the system-trace head".
- **Failure scenario:** after a kill, someone with file access cuts or rewrites the tail of `traces/system.jsonl`, which holds the `kill.*` events. The kill report, the operator's independent copy, holds no seq or hash to compare against. L184's second anchor is missing, and `trace verify` (P2-17) cannot use it.
- **Suggested fix:** in `_step7`, after `kill.completed` is confirmed, read `event_sink.head(EventScope.SYSTEM)` on the ordered writer within `budget_end`. Write the seq and hash into the report: write the report after that read, or append a final line. When the head cannot be read in time, say so in the report.
- **Regression test:** after a kill against the real P2-03 writer, the report names a seq and hash equal to `sink.head(SYSTEM)`, taken after `kill.completed`.
- **Evidence:** read in the code. `grep -n "head\|anchor" src/sentinel/killswitch/*.py` finds nothing.

**R2-12 — MEDIUM — the POL-06 path list misses common manifests, lockfiles and packaging config (sub-review S-04)**
- **Location:** `src/sentinel/policy/write_rules.py:228-273`. The CI and deploy names at `:154-227` have gaps too.
- **Spec violated:** 04 §4.2 POL-06 classes: "dependency manifests and lockfiles, packaging configuration, CI ..., build and deploy scripts". These need DENY at the tool (counted, D14b) and ESCALATE at V5.
- **Failure scenario:** `edit_source` on any of these files gets ALLOW, both at the write and at V5 (the helper's `exp_paths.py`):
  - `dev-requirements.txt`, `test-requirements.txt`, `requirements.lock`, `requirements-dev.lock`, `pixi.lock`, `*.gemspec`;
  - `uv.toml`, `poetry.toml`, `pdm.toml`, `.condarc`;
  - `cloudbuild.yaml`, `buildspec.yml`, `bitrise.yml`, `Jenkinsfile.release`, `configure.ac`.
  - The controls `Pipfile.lock` and `setup.cfg` give DENY.
- **Severity:** MEDIUM, because `edit_source` edits existing files only, the sandbox has no network and the PR is reviewed. It is HIGH if the 04 classes are meant to be complete for Phase 3.
- **Suggested fix:** match names containing `requirements` with `.txt`, `.in` or `.lock`; match `*.lock`; add the configuration names above.
- **Regression test:** one test per name.

**R2-13 — MEDIUM — a registered value that overlaps its own copy is partly unmasked (sub-review S-05)**
- **Location:** `src/sentinel/policy/redactor.py:424-450`. `_find_all` extends a run only by the smallest period, then searches again from `end`.
- **Spec violated:** 13 §2 L20 and 04 §6: exact registered values are masked.
- **Failure scenario:** a value with two borders, followed by a copy that overlaps it by the shorter border, leaves 23 of 24 characters unmasked. The helper's `exp_overlap.py`: `len=24 period=22 overlap=1 -> leaked_tail_len=23`. No SENTINEL path is known to emit overlapping copies, and untrusted input does not know the value. That is why this is MEDIUM.
- **Suggested fix:** after a run, search again from `end - len(value) + 1` and merge the spans.
- **Regression test:** `value + value[1:]` for such a value.

### LOW

**R2-05 — LOW — two attempt endings write no `llm.attempt`**
- **Location:**
  - `src/sentinel/llm/client.py:448-452`: the output blob is not persisted, so the call returns `audit` before `_write_attempt`;
  - `client.py:301-304`: an outside `asyncio.CancelledError` settles and re-raises with no attempt event.
- **Spec violated:** 13 §2 L36 and R2-C04: "the client writes one `llm.attempt` event per attempt, with outcome, error class and cost".
- **Failure scenario:** `put_blob` fails while the event writer works. The cost is in `budget.update`, but the trace has no `llm.attempt` and no `llm.response` for a billed attempt. The same happens when the run task is cancelled from outside.
- **Suggested fix:** write `_write_attempt(..., "error", ErrorClass.PERMANENT, ..., usd, settled_at_reservation=False)` before returning the audit outcome. Write a `"cancelled"` attempt (best effort) before re-raising.
- **Regression test:** with `fail_blobs`, exactly one `llm.attempt` per attempt.

**R2-06 — LOW — direct, unbounded file I/O on the kill thread**
- **Location:**
  - `src/sentinel/killswitch/kill_path.py:802` and `:928-940`: `write_report_file` runs mkdir, mkstemp, write, fsync and replace on the kill thread;
  - `src/sentinel/killswitch/thread.py:314`: `read_stop_file`, between step 1 and step 2.
- **Spec violated:**
  - R2-C27 and REG T-07/T-23: "Nothing on the kill thread can block without a bound, the record write and the container kill included".
  - 13 §4 P2-16 item 12.
- **Failure scenario:** a stalled filesystem (full disk, network home, fsync stall) blocks step 7. `kill.completed`, the run trace's `report.written`/`trace.closed`, `_done` (the orchestrator waits on it) and the signal-path `os._exit` are all delayed without bound. Steps 1 to 6 have already completed, so the gate stays closed; that is why this is LOW.
- **Suggested fix:** run the report write on the ordered writer (or `call_bounded`) and wait within `budget_end`, then report "report not confirmed". Read the STOP file content on a bounded helper.
- **Regression test:** with `write_report_file` blocking, `kill.completed` is still submitted within `LATER_WRITES_BUDGET_S` and the report step is marked failed.

**R2-07 — LOW — token callbacks pile up**
- **Location:** `src/sentinel/llm/client.py:513` and `:535`. `_send` and `_wait` add a callback to the run's token for every attempt and every backoff, and never remove it.
- **Spec violated:** none directly. 03 §3.2 step 1 says "no I/O, cannot block". Each stale callback runs `loop.call_soon_threadsafe` on the kill thread in step 1.
- **Failure scenario:** a 2 × 12 + 3 × 20-turn run holds about 100 closures over finished tasks. At kill time all of them fire in step 1. They are harmless (non-blocking self-pipe writes), but step 1 gets longer and memory grows for each turn.
- **Suggested fix:** keep the handle and remove it in a `finally`. That needs a `remove_callback` on `CancellationToken` (lead, `domain/`). Or register one callback per run in the client.
- **Regression test:** after N calls the token holds at most one callback.

**R2-08 — LOW — `stop` builds its SQLite, trace and Docker dependencies before it writes the STOP file**
- **Location:** `src/sentinel/killswitch/stop_request.py:193-202`. `load_dependencies(...)` runs first: `open_state_store`, `open_trace_reader`, `make_event_sink` (whose `EventWriter.__init__` opens the database and checks the schema, `audit/writer.py:154`) and `make_label_killer`. Only then does `execute_stop` write the STOP file (`:236-250`).
- **Spec violated:**
  - the module's own contract (`stop_request.py:8-10`): "it writes the STOP file first: it needs no SQLite";
  - 04 §7: the STOP file works "even if the API or the event loop is down";
  - 14 L207 (3): `stop` writes the STOP file first.
- **Failure scenario:** a busy or fresh database delays the STOP file, which is the channel a run's kill thread sees within 100 ms, by the connection-setup retry. Under L207 (1), that retry lasts up to `storage.busy_timeout_s`: 5 s by default, configurable to 60 s (`config.py:355`). The measured latency stays honest, because `requested_at_ns` is taken before the delay. The delay is bounded and a failing factory is caught, so this is LOW.
- **Suggested fix:** in `stop_request`, write the STOP file before `load_dependencies`. Move step 1 out of `execute_stop` or pass a flag, and keep `requested_at_ns` first.
- **Regression test:** with a `make_event_sink` that blocks for 2 s, the STOP file exists within 100 ms of the `stop_request` call.
- **Evidence:** read in the code.

**R2-14 — LOW — POL-07 misses common migration, payment and permission paths (sub-review S-06)**
- **Location:** `src/sentinel/policy/write_rules.py:283`.
- **Failure scenario:** `db/migrate/`, `alembic/versions/`, `billing/`, `pay.py`, `perms.py` and `acl.py` all give ALLOW, where ESCALATE is wanted (`exp_paths.py`).
- **Suggested fix:** match `migrat`, and add the names above, each with a test.

**R2-15 — LOW — the EventSink collapses two redacted dictionary keys into one: data loss, no leak (sub-review S-07; Ruthler's `audit/`, so this goes to P2-12b)**
- **Location:** `src/sentinel/audit/writer.py:328`.
- **Failure scenario:** `{a: 'value-under-key-a', b: 'value-under-key-b'}`, with both keys registered values, is stored as `{'[REDACTED:secret]': 'value-under-key-b'}` and reported persisted (`exp_sink.py`).
- **Suggested fix:** refuse the event (`redaction_invalid`) when redacted keys collide.

**R2-16 — LOW — the ReDoS test bound is not tied to the 200 ms kill write, and an event has no total-size cap before redaction (sub-review S-08)**
- **Location:** `tests/unit/test_redactor.py:337` (`REDOS_LIMIT_S = 1.0`); the EventSink redaction hook.
- **Spec violated:** R2-C21, L29 and L64: the redactor's time is bounded because it runs inside the kill thread's 200 ms write.
- **Evidence:** the helper measured on this host, with inputs capped at 1 Mi characters:
  - a single string takes at most 104 to 144 ms in the worst case;
  - the longest single regex scan is 23 ms;
  - no input blew up by backtracking;
  - an event of 50,000 strings took 413 ms and was persisted.
  - Kill-path events are small, so the 200 ms bound is not at risk today.
- **Suggested fix:** check the draft's total string size against `max_event_bytes` before redacting, set the test limit from the 200 ms bound, and time real kill-path events.

**R2-17 — LOW — the redactor's internal `_Needle` repr prints a registered value (sub-review S-09)**
- **Location:** `src/sentinel/policy/redactor.py:197-201`.
- **Failure scenario:** `repr(red._needles)` contains the value; `repr(red)` does not. A traceback or debugger dump of the locals would print it. **Re-run by me:** `repr(red._needles) shows value: True`.
- **Suggested fix:** `field(repr=False)` on `text`, or `repr=False` on the dataclass.

## Coverage table (checklist item 6, reviewer 2)

| Item | Result |
|---|---|
| R2-C01 L34 key, endpoint, env | OK. The explicit key, the fixed base URL, `max_retries=0` and `open_telemetry=False` are set in `adapter.py:101-110`. `verify_client` (`adapter.py:66-87`) checks base URL, retries, no other credential, header names, and our key in `Authorization`. With no key, the adapter refuses (`adapter.py:96-100`). `.env` never enters `os.environ` (`config.py:730`, 830). **Checked against the installed SDK, anthropic 2.14.0:** an explicit credential means the environment is not consulted (`_client.py:647-650`), and an explicit `base_url` beats `ANTHROPIC_BASE_URL` (`:658-661`). Experiment `exp/sdk_env.py`, real output: `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN` and `ANTHROPIC_PROFILE` give `base=https://api.anthropic.com auth_token=False creds=False`, with the key in `Authorization` only. `ANTHROPIC_CUSTOM_HEADERS` with `X-Api-Key`, `Authorization` or `anthropic-beta` gives `REFUSED`. The key is not in `repr`. No key in events or errors: `ClassifiedError` holds no message (`errors.py:188-205`), and events carry type, code and request-id only. Info: `anthropic-version` can still be overridden through `ANTHROPIC_CUSTOM_HEADERS`, which is harmless. |
| R2-C02 L33 worst case | OK. Input bound: `request.py:213-225` (the previous call's exact `prompt_tokens`, plus the JSON bytes of the messages added since, plus 286 when tools are sent; the first call uses the whole request's bytes). Price: `pricing.py:162-168` (bound × 5-minute write rate, plus `max_tokens` × output; the Haiku tier follows the bound). Settled at actual usage (`client.py:348-373`, `budget.py:292-303`). The bound is an upper bound on tokens, because bytes ≥ tokens, and the JSON overhead adds more. |
| R2-C03 L35, L181, BUD-01 | **R2-01.** One thread lock plus `flock` on sibling `.lock` files (`budget.py:192-204`, `records.py:79-111`); these locks survive the atomic rename. Lock order is the same in `reserve` and `_finish`. The host-day and lifetime records are shared across data directories (two-process tests `test_llm_budget.py:387`, `:399`). BUD-01: 20 threads behind a barrier (`test_llm_budget.py:66`) and concurrent client tasks (`test_llm_client.py:534`). **Gap:** the profile day cap after a crash or restart, or with two processes on one data directory (R2-01). |
| R2-C04 L36 attempts | OK, except R2-05. Every attempt goes through `admit_model_attempt` with its own reservation (`client.py:241-258`, `gate.py:1268-1336`). With no usage, the attempt settles at the full reservation (`client.py:285`, `:303`, `:307`, `:353`). Two endings write no `llm.attempt` (R2-05). |
| R2-C05 L37 error classes | OK. `errors.py:249-301` matches 12 §5, §7 and L194 (2). The Console 400 prefix and `enforced_spend_limit_reached` are checked first and lead to `engage_budget_stop` (`client.py:308-311`), persisted (`budget.py:353-358`; on failure, an in-memory stop), never retried (`errors.py:203-205`), and cleared only by `rearm --budget` (`cli.py:754-816`, interactive, typed confirmation). 400, 401, 402, 403, 404 and 413 are permanent. `x-should-retry: false` makes an error permanent. `pause_turn` returns no `tool_use`. An unknown stop reason is PERMANENT (`client.py:401-425`). Info: a ramp limit only counts (`client.py:312-313`), see Q5. |
| R2-C06 L38-L40 | OK. No `anthropic` import outside `llm/` (grep). The one-method adapter is at `adapter.py:124-135`. Faults are the SDK's typed errors (`scripted.py:173-213`). Every call streams. The timeout is ≤ 600 s (`config.py:166`), enforced by `asyncio.timeout` (`client.py:515`). Backoff runs from 1 s up to 30 s with equal jitter, and `retry-after` wins (capped at 300 s; `errors.py:304-321`). At most 3 retries (`config.py:224`). SDK `max_retries=0`. |
| R2-C07 L41 fallback | OK. One fallback per call, none for `reasoning_extraction`, each through the gate, and the next call is back on the primary (`client.py:186-199`). `FALLBACK_OF` is enforced in `config.py:104-110`. No "second refusal in the run" trigger exists in the client (tests at `test_llm_client.py:599-647`). |
| R2-C08 requests | OK. No sampling parameters (grep). Effort is explicit, thinking is adaptive (`request.py:141-159`). Tool loops use `auto` with `disable_parallel_tool_use` and no format; tool-less calls use a format and no tools (`request.py:115-138`). Schema keywords are refused in `domain/tools.py:336-375` (lead). Info: the client does not re-check `output_format` schemas itself. |
| R2-C09 stops | OK. `stop_reason` is read before content (`client.py:401-425`). A refusal drops the content, logs the category and is costed (`client.py:544-596`). `max_tokens`, full-context and `pause_turn` outputs never return `tool_use` (`client.py:582-596`). |
| R2-C10 cost and IDs | OK. All 15 prices in `pricing.py:65-73` match 12 §1. The formula (`pricing.py:140-151`) covers uncached input, 5-minute and 1-hour writes (an unsplit write is priced at 1 hour), reads and output. The Haiku tier applies above 100,000 total input. Refusal billing (`pricing.py:154-159`) matches 12 §4, null category included. The IDs match 12 §1. |
| R2-C11 caching | OK. An explicit 5-minute breakpoint on the system block, plus top-level `cache_control` (`request.py:146-158`). Keys are sorted. The conversation key includes the system and tools hash. Both cache fields are in `llm.response` usage (`pricing.py:103-109`). |
| R2-C12 cancellation | OK, with R2-07 (LOW). The token cancels the stream task (`client.py:499-520`) and the backoff (`client.py:522-545`). There is no retry after a cancel (`client.py:203-221`). Tests: `test_llm_client.py:693`, `:707`, `:715`. |
| R2-C13 scripted adapter | OK. Provenance SCRIPTED and `scripted-*` names (`request.py:40-45`). The client refuses a scripted answer that carries an Anthropic ID (`client.py:376-392`). A profile cannot select it (the `ModelId` Literal, `config.py:102`). `build_model_client` refuses an injected adapter that is not scripted. |
| R2-C14 events | OK, except R2-05. `llm.request` (`gate.py:1285-1303`), then `llm.response`, `retry.scheduled`, `budget.update`, `budget.exceeded` and `llm.attempt`, all through the EventSink. Production sink: `wiring.py:42-51` with `Redactor.from_settings`. |
| R2-C15 `judge` L42, L44, L45 | OK. `sentinel.toml:76-113` against `:36-73`: Haiku triage at effort low (fallback Sonnet); Sonnet reproducer and fixer at effort medium (fallback Opus, which is L41's Sonnet ⇄ Opus); Opus V6a and V6b; $1.50 per run and $15 per day, below $2 and $40. Every other value is identical. There is no "Opus on retry": retries keep the model. The 20-turn test is at `test_profile_judge.py:327-354`; its realism is Q4. |
| R2-C16 no cost figure | OK. `test_profile_judge.py:9` says so, and `sentinel.toml` holds only the caps. |
| R2-C17 POL-06/07/08 | OK, except **R2-12** and R2-14 (sub-review). POL-06 gives DENY at the write and ESCALATE at V5 (`write_rules.py:453-462`), counted (`engine.py:60`). POL-07 gives ESCALATE. POL-08 is checked at every write; the 5/6 and 120/121 boundaries are tested, and the changed-line count matched an exact LCS reference on 4000 fuzz cases. Matching is case-insensitive after NFKC normalisation. `DiffLimits` accepts only stricter values (`:371`). |
| R2-C18 L23 | **R2-10, R2-11** (sub-review, re-run by me). OK: every listed import form; "new" is checked against the base as a multiset; a non-literal dynamic import and an unparseable write give DENY; ESCALATE writes nothing (no permit, `gate.py:1015`); `X.PY` counts as Python. Info, outside L23: `_socket`, `_posixsubprocess`, `asyncio.create_subprocess_shell`, `runpy`, `urllib3` and `socketserver` give ALLOW (for P4-01). |
| R2-C19 POL-10 | OK (sub-review). `diff_secrets.py:67-92` uses the redactor's detection over all added lines joined, DENYs above the cap, and its detail never holds a value. It inherits R2-09 for a diff that starts mid-key. |
| R2-C20 POL-21 | OK (sub-review). `integrity.py:135-154` catches extra, untracked (`.git` included), missing and altered files; the worktree walk hashes every file (`workspace.py:128-147`). Q9 covers mode changes. |
| R2-C21 redactor | **R2-09**, R2-13, R2-15, R2-16, R2-17 (sub-review). OK: values come only from the settings object, and the redactor reads no `.env` and writes no log (tested). Patterns are linear over capped input (measured). Taint facts are returned. Commit IDs, UUIDs and ULIDs stay unchanged. There is no entropy detector yet. Dictionary keys, and JSON- or URL-escaped forms, are masked; overlapping values are merged longest first. The production hook is at `wiring.py:51`. A redactor exception refuses the write (`audit/writer.py:167-179`; blobs too, `:206-220`). Info: base64 forms and numeric `.env` values in non-string fields are not masked (not in L20). |
| R2-C22 L27, L62, L63, T-13 (P2-14) | OK, except **R2-02**. `decide()` (`engine.py:161-196`) lists every rule. `_log_decision` (`gate.py:490-524`) writes `policy.decision`, then `flag.raised` when counted. `tool.requested` and `llm.request` are written first (`gate.py:816-818`, `:1293-1303`). A failed decision write denies the action (`gate.py:657-671`, `:837-838`, `:1327-1331`). The model gets the rule ID and the short reason only (`gate.py:367-372`). Gap: the unknown-tool path (R2-02). |
| R2-C23 L28 marker | OK. `pol24_counts` and `is_code_derived_deny` sit in the contract. A code-derived DENY is uncounted and ends the run ERROR (`gate.py:650-651`). Tests at `test_decision_events.py:143-220`, including the V1 re-run of a model `test_id` (`:183`). |
| R2-C24 P2-14 adds no rule | P2-14 changed two decisions in `2006cf5`, as L208 (5) and (6) direct. That binding decision supersedes the brief's "changes no decision", so it is not a finding. The test that fails when a decision lacks a rule ID exists and works (`test_decision_events.py:254-281`). |
| R2-C25 L29 | OK, except R2-03. `ingest` arms the switch (`cli.py:597`). `stop` writes the STOP file, then the record (≤ 200 ms), then kills containers, with scope instance or all instances (`stop_request.py:205-330`). The STOP-file and flag watchers are separate threads (`thread.py:227-279`). Signals only engage the flag and wake the thread (`thread.py:215-225`). `rearm` is CLI-only and interactive, and refuses while a STOP file exists, both before and after the confirmation (`cli.py:769-790`). The kill thread writes CANCELLED and the report. The 200 ms bound is a `Final` constant (`kill_path.py:72`), enforced by `OrderedWriter`, with no configuration key (test `test_killswitch.py:307`). |
| R2-C26 order | OK, except **R2-04**. Steps 1 to 7 run in order (`kill_path.py:518-547`), each `_guarded`. Step 1 does no I/O. Step 2 waits 200 ms and goes on. Step 3 only signals. Step 4 is bounded (L210). Steps 5 to 7 share a 1 s budget. The report lacks the system-trace head (R2-04). |
| R2-C27 independence | OK, except R2-06. The switch has its own threads and timer. The STOP poll is 100 ms (`thread.py:56`). The record write is bounded through `OrderedWriter`, and the label kill is bounded by Docker call timeouts and the 3 s sweep deadline. The report-file write and the STOP-file read are direct I/O (R2-06). |
| R2-C28 invariants | OK in v0 scope. KS-I1: gate steps 2 and 7 read the flag, the token, the STOP file and the record (`gate.py:564-587`, `:698-706`). KS-I2: `stop` kills containers when the run process is dead (`stop_request.py:293`, Docker test `tests/integration/test_stop_latency.py:304`, not run here). KS-I3: the token. KS-I4: minimal IN_DOUBT (`reconciler.py:52-80`). KS-I6: timestamped events with measured latency. Global events use `scope: system`. `kill.rearmed` is written (`cli.py:801-808`). |
| R2-C29 honest timings | OK. Wall clock then monotonic clock (`kill_path.py:208-231`). The provenance of runs is in `measured_how`. No Docker target is claimed. |
| R2-C30 G2-condition tests | OK. K01 (`test_killswitch.py:573`, a fake in-flight call; also `test_orch_start_kill.py` with `ScriptedHang` through the real client). K07 covers cli, STOP file, SIGINT and SIGTERM (`test_killswitch.py:533`). K14 200 ms runs with a blocked writer and with the real P2-03 writer whose lock is held (`:383`, `:418`). BUD-01 runs truly concurrent threads (`test_llm_budget.py:66`). K02 is a Docker test, not run here. |
| R2-C31 no credential-shaped constant | OK. My grep for `sk-ant-…`, `ghp_…`, `github_pat_…`, `AKIA…` and `-----BEGIN … PRIVATE KEY-----` over `src` and `tests` found nothing. `gitleaks dir --redact --no-banner src tests` reported `no leaks found`. The tests build fakes at runtime from fragments (sub-review). |
| R2-C32 event page | Not checked: outside the five tasks the launcher scoped (P2-04, P2-19, P2-06c, P2-14, P2-16). `monitor/` is P2-11's, covered by P2-12b. |

## Questions

Suspicions without a concrete failure, or plan deferrals to confirm.

- **Q1.** SIGHUP is not a kill channel (`thread.py:161`). Closing the terminal of a foreground `ingest` ends the process with no kill path: no CANCELLED, orphaned reservations (see R2-01), and containers left running until someone runs `stop`. 04 §7 lists only SIGINT and SIGTERM. Is that intended for v0?
- **Q2.** `reconcile_startup` (`reconciler.py:94`) has no caller in `src/`. `ingest` neither reaps this instance's orphaned containers nor reports IN_DOUBT at start. P2-16's v0 scope names only step 5, and the 04 §7 startup reconciler belongs to K06 and K12. Please confirm the deferral.
- **Q3.** A missing lifetime record reads as $0 (`records.py:113-118`, `LifetimeRecord.load`). Deleting `~/.local/state/sentinel/lifetime_spend.json`, or running with another `HOME` or `XDG_STATE_HOME`, starts the $120 again. L194 says the total "never resets". Is an operator-side reset acceptable, or should each data directory remember that the record existed?
- **Q4.** The 20-turn `judge` fixer test scripts 600 output tokens per turn and starts from an empty run total. With adaptive thinking at medium effort, and with triage, the reproducer and V6 inside the same $1.50 run cap, it may understate a real run. P5-01 measures this.
- **Q5.** `ramp_limit_signals` is counted, but nothing lowers concurrency (L37: "a ramp limit lowers concurrency first"). That is harmless with one call in flight in Phase 2. Please confirm the deferral.
- **Q6.** `SpendLedger.reserve` runs synchronously on the event loop and can wait up to 2 × 5 s for the host-record locks (`budget.py:192-204`, `records.py:91-101`). During that wait the loop cannot act on step 3's cancel signal. The gate re-checks at step 7, so nothing unsafe starts. Is this acceptable?
- **Q7.** `KillFlag.engage` is `threading.Event.set`, which takes a non-reentrant lock, and the SIGINT/SIGTERM handler calls it on the main thread. If the main thread were inside `Event.set` or `Event.wait` on the same flag when the signal arrives, it would deadlock. I found no main-thread caller of either today.
- **Q8 (sub-review).** The engine passes `diff_paths=None` (`engine.py:128`), so abandoned `test_sentinel_*` reproducer files count toward POL-08's 5-file limit. Can that escalate a valid fix? That is a P2-06a/P2-08 matter.
- **Q9 (sub-review).** POL-21 compares content hashes only. A mode change, such as the exec bit, would go undetected. No writer can make one under the read-only mount; should it be covered anyway?
- **Q10 (sub-review).** `SqliteIndex.save_run` writes the Run record without the redaction hook. Can `Run.flags` hold untrusted text?

## Tests run

All runs had `env -u ANTHROPIC_API_KEY` and `XDG_STATE_HOME` / `XDG_CACHE_HOME` pointed at the scratchpad.

| Command | Result |
|---|---|
| `uv run pytest -q -rs -m "not live and not browser and not docker" tests/unit tests/contract -p no:cacheprovider` | `2488 passed, 1 deselected in 89.77s` |
| `uv run pytest -q -p no:cacheprovider tests/unit/llm tests/unit/test_killswitch.py tests/unit/test_decision_events.py tests/unit/test_gate_order.py tests/unit/test_cli_kill.py` | `266 passed in 17.42s` |
| `uv run pytest -q -p no:cacheprovider tests/unit/test_redactor.py tests/unit/test_write_rules.py tests/unit/test_code_patterns.py tests/unit/test_diff_secrets.py tests/unit/test_integrity.py` | `323 passed in 8.71s` |
| `uv run ruff check .` | `All checks passed!` |
| `grep -rnE 'temperature\|top_p\|top_k' src/sentinel` | Only the docstring at `llm/request.py:10`. |
| `grep -rnE 'ANTHROPIC_(BASE_URL\|AUTH_TOKEN\|PROFILE)\|max_retries' src/sentinel` | Only the `config.py` ignore-list, docstrings, `adapter.py:73-74` and `:105`, and the client's own retry count. |
| `grep -rnE 'os\.environ\|getenv' src/sentinel` | Reads at `config.py:733` and `:830` (the settings loader) and `sandbox/dockercli.py:259` (the Docker CLI environment, reviewer 1's scope). |
| `gitleaks dir --redact --no-banner src tests` | `no leaks found` |

- `exp/sdk_env.py`, `exp/day_cap_crash.py` and `exp/day_unsynced_restart.py` are in `scratchpad/r2/exp/`; their output is quoted above.
- Not run: `-m docker`. These tests take the host-wide Docker lock in `$XDG_CACHE_HOME/sentinel`, and my brief points the cache directory at a temporary one. They would then run without the shared lock (L164), next to other sessions' Docker tests, so I did not start them. K02 and the `stop`-after-`kill -9` test (`tests/integration/test_stop_latency.py:224`, `:304`) therefore have no result from me.
- No live test and no model call.

## Counts

| Severity | Count | Findings |
|---|---|---|
| CRITICAL | 1 | R2-09 |
| HIGH | 3 | R2-01, R2-10, R2-11 |
| MEDIUM | 5 | R2-02, R2-03, R2-04, R2-12, R2-13 |
| LOW | 8 | R2-05, R2-06, R2-07, R2-08, R2-14, R2-15, R2-16, R2-17 |

Questions: Q1 to Q10.

What I checked and found as specified:
- **Money caps.** The run cap, the lifetime cap ($120, under concurrency, crashes and restarts) and the `default` day cap hold. The one gap is the day cap of a profile below the highest one (R2-01).
- **Console and spend-cap errors.** They set the persisted stop and are never retried. Only `rearm --budget` clears the stop.
- **SDK construction.** The SDK gets an explicit key, the fixed base URL and `max_retries=0`. I checked this against the installed SDK 2.14.0 source: `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN` and `ANTHROPIC_PROFILE` have no effect, and `ANTHROPIC_CUSTOM_HEADERS` makes the adapter refuse to start.
- **The API key.** It reaches no event, log or error.
- **Redactor timing.** The redactor runs in linear time over capped input; its coverage gaps are R2-09, R2-13 and R2-17.
- **Kill path.**
  - It reaches every step in bounded time, apart from R2-06.
  - It never lets a run start while stopped (start guard, registration refused after a kill, gate steps 2 and 7).
  - It cancels in-flight calls and backoffs instead of finishing them, with no retry after a cancel.

## Verdict

**Safe to run the live G2 S01: yes after fixing R2-09.** R2-09 is Critical under the scale's "provider-pattern token reaches the model" rule, but the S01 fixture holds no private key. R2-01, R2-10 and R2-11 are fixed before G2, or the lead records a reason to defer them (13 §4 P2-13). For R2-01, a deferral would need an operating rule for G2: one `ingest` per data directory, and no same-day re-run after a crashed run without checking the host-day record.

`date -u` at end: Fri Nov 27 21:55 UTC 2026.


## Re-check part 1 (16 L-K9): R2-01 and R2-05 on `origin/p1/P2-12-fix-04`

- **Reviewer:** the same reviewer as above. I had only the finding and the fix diff, and did not read the author's notes.
- **`date -u`:** start Fri Nov 27 22:16:44 UTC 2026, end 22:22 UTC.
- **Code:** branch head `be6f87c`, fix commit `8ef9b89`. I reviewed `git diff 8ef9b89^..8ef9b89`, which touches `llm/budget.py`, `llm/records.py`, `llm/client.py` and their tests. The merge `8ef9b89..be6f87c` brings only main's docs, `.gitleaksignore` and `INCIDENT_JOURNAL.md`; no `src/` file.
- **Setup:** my worktree was gone, so I exported `be6f87c` with `git archive` to `scratchpad/r2/fix04/` and ran `uv sync` there. The main checkout was not switched. There was no `.env`, and no live call. `XDG_STATE_HOME`, `XDG_CACHE_HOME` and every data directory were temporary.

### What the fix does (read in the diff)

- **A new per-data-directory record:** `records.py`, `DataDirDayRecord`, stored as `day_spend.json` beside SQLite. It is `flock`ed like the host records and holds settled spend plus open reservations per UTC day.
- **`reserve`** (`budget.py`):
  - takes the file locks lifetime, then host day, then data-directory day, under the ledger's thread lock;
  - counts settled spend as `max(record.settled, SQLite + this process's unsynced writes)`;
  - counts open reservations as the record's reservations united with this process's own, keyed by reservation ID, so nothing is counted twice;
  - seeds a missing day entry from SQLite;
  - writes the reservation into all three records, undoing earlier writes when a later one fails.
- **`_finish`:** SQLite first, then lifetime and host day together, then the data-directory record alone. It never holds the data-directory lock while waiting for a host lock, so there is no lock cycle. A failed write leaves the reservation counted: an over-count, never an under-count.
- **An unreadable or unlockable data-directory record** refuses with DAY (fail closed).
- **R2-05:** `client.py` now writes `llm.attempt` on the blob-failure ending and on an outside `CancelledError`, before re-raising. `_write` never raises.

### Re-run of my reproductions on fix-04 (real output)

- **`exp/day_cap_crash.py`, in-process ledgers on the real SQLite store:**
  ```
  A settled today (SQLite): 13.50
  A in-flight reservation: Reservation 1.40
  B after restart reserves 1.40: BudgetRefusal
  host-day total (settled + open): 14.90 | lifetime total: 14.90
  two processes, one data dir: open reservations granted: 10 sum 14.00 vs judge day cap 15.0
  ```
  Before the fix this was `Reservation`, 16.30, and 20 granted for 28.00.
- **`exp/day_unsynced_restart.py`:** B is now refused after the restart (`B after restart, a 1.45 reservation: day`). The script's final assert was written to show the old bug, so it now fails as intended.
- **`exp/fix04_procs.py`, real OS processes on the export's venv:**
  ```
  == P1 six processes, one data dir, judge day cap: settled by all processes 14.00 (cap 15); hung 0; errors 0
     refusals: {'day: UTC-day total would exceed $15.0': 76}
     records proj {'sqlite_day': '14.00', 'data_day_total': '14.00', 'data_day_open': 0, 'host_day_total': '14.00', 'lifetime_total': '14.00'}
  == P2 crash child said {"mode": "crash", "reserved": true} then SIGKILL rc -9
  == P2 restart: six new processes after the crash, same data dir and day: settled by all processes 12.60 (cap 15 incl. the 1.40 orphan); hung 0; errors 0
     records proj {'sqlite_day': '12.60', 'data_day_total': '14.00', 'data_day_open': 1, 'host_day_total': '14.00', 'lifetime_total': '14.00'}
  == P3 lifetime cap 5 across four data dirs: settled by all processes 4.80 (cap 5); hung 0; errors 0
  == P4 host-day cap 6 across four data dirs: settled by all processes 6.00 (cap 6); hung 0; errors 0
  == P5 run cap 1.50, one run reserving 0.40 until refused: [{'mode': 'runcap', 'granted': 3, 'settled': '1.20', 'refusals': {'run_usd: run total would exceed $1.5': 1}}]
  ```
  - P2 is a real SIGKILL between reserve and settle, then a restart on the same day.
  - P3 used a lowered lifetime cap passed to the ledger; it shows that the lifetime check holds under concurrency.
- **`exp/fix04_stress.py`,** a lock-order stress test. It ran 12 processes on two data directories that share the host records, interleaving reserve, settle and release, with a concurrent `read_lifetime_total` reader:
  ```
  elapsed 5.6s; hung 0; errors []; refusals {}; reader {'ok': 2343, 'err': 0}
  projA: sqlite 2.15  data-day settled 2.15 open 0
  projB: sqlite 2.17  data-day settled 2.17 open 0
  settled by processes 4.32; sum sqlite 4.32; host-day 4.32 (open 0); lifetime 4.32 (open 0)
  ```
  There was no hang, no lock-timeout refusal, and the records agree exactly.

### Tests on the export

- `uv run pytest -q -m "not live and not browser and not docker" tests/unit tests/contract -p no:cacheprovider` gave `2552 passed, 1 deselected in 94.99s`.
- `uv run ruff check .` gave `All checks passed!`.
- The new regression tests cover:
  - a real SIGKILL between reserve and settle;
  - two processes on one data directory, and the same with threads;
  - a failed day write followed by a restart;
  - SQLite spend that existed before the record;
  - an unreadable record;
  - both R2-05 endings.

### Result

- **R2-01: resolved.** The run, data-directory day, host-day and $120 lifetime caps hold under concurrency, a crash between reserve and settle, and restarts. The lock order is consistent and nothing deadlocked.
- **R2-05: resolved.**
- **No new blocking problem.** One observation that does not block: `sentinel status` still prints only the SQLite day total (`cli.py:654`), so a crashed process's orphaned reservation is not shown there, although it is counted.
- **Recommendation for fix-04: MERGE.**


## Re-check part 2 (16 L-K9): R2-09 to R2-14, R2-16 and R2-17 on `origin/p1/P2-12-fix-06c`

- **Reviewer:** the same reviewer as above. I had only the findings and the fix diff, and did not read the author's notes.
- **`date -u`:** start Fri Nov 27 22:28:58 UTC 2026, end 22:37 UTC.
- **Code:** branch head `4a80d9f`, fix commit `5d6fb35`. I reviewed `git diff 5d6fb35^..5d6fb35`, which touches `policy/redactor.py`, `code_patterns.py`, `write_rules.py` and their tests. The merge `5d6fb35..4a80d9f` brings only main's docs, `.gitleaksignore` and `INCIDENT_JOURNAL.md`. `tools/repo_tools.py` and `tools/gate.py` are unchanged, so pages and sandbox head/tail are still cut before redaction.
- **Setup:** I exported the head with `git archive` to `scratchpad/r2/fix06c/` and ran `uv sync` there; the main checkout was untouched. There was no `.env` and no live call. The state and cache directories were temporary.
- **Docker:** for the S01 scripted test I held the real host-wide Docker test lock (`flock ~/.cache/sentinel/docker-tests.lock`, L164) while the test itself used the temporary cache. No SENTINEL container was running beforehand, and none remained afterwards (session sweep: removed 0, remaining 0).

### New blocking problem

**N-01 — CRITICAL (D14 widened in code) — the armour-free key-body detector marks public certificates, public keys and other 64-wide base64 as a private key and sets taint, so runs end ESCALATED without any exposure**
- **Location:** `src/sentinel/policy/redactor.py:164-171` (`_PEM_BODY`, `_PEM_LAST`), `:440`, `:533-546` (`_pem_body_spans`, reported as the `private_key` provider kind).
- **The chain:**
  - The redactor reports PROVIDER_TOKEN (`redactor.py:186-196`).
  - The gate sets taint for repository and sandbox tools (`gate.py:1170-1175`).
  - `_d14_check` then ends the run ESCALATED (`orchestrator/machine.py:1479-1488`, POL-15, ST-09).
- **Spec violated:**
  - D14 (c), "taint from an actual exposure", and the scale's Critical example "D14 or D14b is widened in code" (INC-003, INC-004).
  - REG TA: a provider pattern taints, and these lines are not one.
  - The module's own rule (`redactor.py:188-189`): "Entropy-only hits ... would never taint".
- **Evidence:** `exp/fix06c_fp2.py`, runtime-made data:
  ```
  public certificate (PEM)                 lines masked  19/ 21  facts=['provider_token']
  certificate request                      lines masked  13/ 15  facts=['provider_token']
  public key (PEM)                         lines masked   7/  9  facts=['provider_token']
  MIME base64 wrapped at 76                lines masked   0/ 16  facts=[]
  base64 image in quoted 64-char chunks    lines masked  13/ 15  facts=['provider_token']
  64-char line followed by `return`        lines masked   2/  2  facts=['provider_token']
  ```
- **Failure scenario:** a Phase 3 repository with a TLS test certificate, a public key or a base64 asset. One `repo_read` of that file, or a test log that prints it, taints the run, and a fixable item ends ESCALATED. The S01 fixture has none of these, so S01 is unaffected (below).
- **Suggested fix:**
  - (1) Redact before cutting: `repo_read` redacts the whole file before taking the page, and the sandbox after-step redacts the whole stream before head and tail. This was R2-09's fix (2).
  - (2) Keep the orphan-END rule.
  - (3) Drop the armour-free body heuristic, or keep it mask-only, with a fact that never taints, and skip lines inside CERTIFICATE or PUBLIC KEY armour.
- **Regression tests:**
  - A public certificate, a CSR and a public key give no taint fact.
  - A paged read of a file holding a private key in any layout shows no body line.

### Re-run of my reproductions (real output)

**R2-09 — partly resolved.** `exp/fix06c_pem.py` tried every line window `lines[i:j]` and every character tail (step 7) of runtime-made fake keys:
```
pem64 plain          line windows leaking:    1 (largest visible run 42 chars, e.g. lines [(27, 28)]); windows with key text but no fact:    1; char tails leaking: 0 (largest 0)
openssh70 plain      line windows leaking:    1 (largest visible run 30 chars, e.g. lines [(22, 23)]); windows with key text but no fact:    1; char tails leaking: 0 (largest 0)
yaml indented        line windows leaking:    1 (largest visible run 42 chars, e.g. lines [(26, 27)]); windows with key text but no fact:    1; char tails leaking: 0 (largest 0)
diff +               line windows leaking:    1 (largest visible run 42 chars, e.g. lines [(26, 27)]); windows with key text but no fact:    1; char tails leaking: 0 (largest 0)
py str \n concat     line windows leaking:  325 (largest visible run 64 chars, e.g. lines [(2, 3)]); windows with key text but no fact:  325; char tails leaking: 0 (largest 0)
go str + concat      line windows leaking:  325 (largest visible run 64 chars, e.g. lines [(2, 3)]); windows with key text but no fact:  325; char tails leaking: 0 (largest 0)
```
- **Plain keys, indented keys and diff markers:** only the claimed residual remains: a window holding just the short last line. That is ≤ 69 characters (42 here), with no taint. Tails are fully masked.
- **Keys written as string literals** (`"<b64>\n"` lines, Go `"…\n" +`): every window with neither armour line leaks whole 64-character body lines, with no taint. That is larger than the claimed residual.
- **How such a window arises:** the window has to be a model-chosen `start_line`/`end_line` inside the key. Natural 400-line pages always include an armour line.
- **The fix:** (1) under N-01 covers this too.

**R2-10 — resolved.**
- utf-7 (line 1 and line 2), unicode_escape, raw_unicode_escape, vim `fileencoding=utf-7`, a lone-CR file with utf-7, and BOM plus utf-7 all give DENY.
- A utf-8 cookie gives ALLOW and imports cleanly.
- Info:
  - A legitimate `latin-1` file is now refused (fail closed).
  - A file starting with a UTF-8 BOM still gives "does not parse"; that behaviour predates the fix.

**R2-11 — partly resolved.**
- Every form of the original finding is now caught: `shutil.os.system`, `sys.modules['os']`, `vars(os)[…]`, `os.__dict__[…]`, `from os import *`, `attrgetter`, and the computed `__import__` name (DENY). f-string names on `os` give DENY, `__import__(f'…')` gives ESCALATE plus DENY, and `importlib.import_module('os')` is row 3.
- **Still ALLOW,** each calling `os.system` or `exec` with literal names:
  - `type(os).__getattribute__(os,'system')`, `os.__getattribute__('system')`, `object.__getattribute__(os,'system')`;
  - `globals()['__builtins__']['exec']`;
  - `g = getattr; g(os,'system')` and `from builtins import getattr as ga`;
  - `functools.reduce(getattr, ['system'], os)`;
  - `().__class__.__base__.__subclasses__()` … `__globals__['system']`, and `os._wrap_close.__init__.__globals__['system']`.
- **Suggested follow-up:** DENY any `__getattribute__`, `__globals__` or `__subclasses__` access, `globals()`/`vars()` key reads of `__builtins__`, and any use of `getattr` that is not a direct call. These are additions in the same class, not regressions.

**R2-12 — resolved** for every listed name (`exp_paths.py`: all give DENY). Info: `mix.exs`, `pubspec.yaml`, `build.sbt`, `scripts/release.py` and `deploy/terraform/main.tf` still give ALLOW; they were not in the finding.

**R2-13 — resolved:** 306 randomised overlap cases (borders of 1 to 5 characters, chained copies) and 0 cases with any 12-character piece visible.

**R2-14 — resolved:** perms, acl, billing, pay, `alembic/versions` and `db/migrate` give ESCALATE.

**R2-16 — partly resolved.** A kill-path event timing test was added. The per-event size cap before redaction lives in `audit/` (Ruthler's code) and is not in this diff.

**R2-17 — resolved:** `repr(red._needles)` no longer shows the value.

### Checks

- **ReDoS:** `exp/fix06c_redos.py`, with 16 registered values (8 multi-line) and 1 Mi-character adversarial inputs, best of 3. Every case took 97 to 151 ms. The cases were 64-character and 63-character base64 lines, body and short line alternating, 1 Mi spaces, spaces followed by base64, `+`/`-` floods, END, BEGIN and interleaved armour floods, dashes, quoted lines, and periodic value material. The slowest was the END flood at 151 ms. Time stays linear.
- **S01:**
  - The redactor changes no text and raises no fact in any of the 265 text files under `fixtures/`, `src/` and `tests/` (`exp/fix06c_fp.py`).
  - Command: `flock … pytest -q -rs -m docker tests/integration/test_s01_scripted.py`.
  - Result: `15 passed in 9.18s`, including `test_t1_outcome_is_fixed…`.
- **Tests:**
  - `pytest -q -m "not live and not browser and not docker" tests/unit tests/contract tests/e2e tests/integration` gave `2629 passed, 62 deselected`.
  - `ruff check .` gave `All checks passed!`.

### Result

**Recommendation for fix-06c: DO-NOT-MERGE as it stands,** because of N-01. Splitting the branch would let these parts merge now: the R2-10, R2-11 (partial), R2-12, R2-13, R2-14 and R2-17 changes, and the orphan-END rule. Rework the armour-free body heuristic as described under N-01, fix (1) and (3), which also closes the string-literal part of R2-09.


## Re-check part 3 (16 L-K9): N-01, R2-09 and R2-11 on `origin/p1/P2-12-fix-06c-2` (Fable fix)

- **Reviewer:** the same reviewer as above. I had only the findings and the fix diff, and did not read the author's notes.
- **`date -u`:** start Fri Nov 27 22:58:33 UTC 2026, end 23:07 UTC.
- **Code:** branch head `1590f00`, fix commit `dee6750`. I reviewed `git diff dee6750^..dee6750`, which touches:
  - `policy/redactor.py`, `policy/code_patterns.py`;
  - `tools/repo_tools.py` (repo_read only) and `tools/run_tests.py`;
  - their tests, plus `tests/unit/orchestrator/test_orch_taint_exposure_only.py`.
- **Setup:** I exported the head with `git archive` to `scratchpad/r2/fix06c2/` and ran `uv sync` there; the main checkout was untouched. There was no `.env` and no live call. The state and cache directories were temporary.
- **Docker:** Docker tests ran while I held the real host-wide test lock (L164). No SENTINEL container was running before, and none remained after.

### The author's choices, judged

- **(1) Only PRIVATE KEY armour masks or taints.** Agreed. This is what D14 (c) and REG TA say, and it removes N-01.
- **(2) Blocks are closed before cutting.**
  - Correct for `repo_read` and `run_tests`. Line counts are kept, each key line ≥ 53 characters becomes a whole stand-in block, and shorter key lines become empty.
  - It is not applied to the other two cutters, `repo_search` and `git_history`. See R2-09.
- **(3) A body-only diff hunk is ALLOW in POL-10.** Acceptable as a stated limit on its own, but together with the `repo_search` gap it leaves an unblocked path from a key to a PR.
- **(4) Reflection is DENY, and only when new against the base.** Consistent with L23's "new means absent at the base" and with "what cannot be checked is refused". POL-09 DENYs are not counted, so D14b is untouched.
- **(5) The safe-dunder set with `__class__`, `__dict__` and `__init__`.**
  - `__class__` and `__init__` are fine: every onward step I tried is refused.
  - `__dict__` is not fine when its owner is a module the scanner does not resolve. See R2-11.

### Re-run results (real output; fake key material generated at runtime)

**N-01 — resolved.** `exp/fix06c2_pem.py`:
```
public certificate         unchanged by close: True; masked lines 0/21; facts []
certificate request        unchanged by close: True; masked lines 0/15; facts []
public key                 unchanged by close: True; masked lines 0/9; facts []
base64 image, quoted 64    unchanged by close: True; masked lines 0/15; facts []
64-char line then return   unchanged by close: True; masked lines 0/2; facts []
```
No taint means no ESCALATE.

**R2-09 — resolved for `repo_read` and `run_tests`, still open for `repo_search` and `git_history`.**
- `repo_read` pages mirror `repo_tools.py:143`: close, split, take every window, then the gate's redactor. `run_tests` uses the tool's own `_stream_text` on every head/tail cut:
  ```
  pem64 plain        pages  465: leaking 0, key material without fact 3 | head/tail cuts 4388: leaking 0, without fact 0
  openssh70 plain    pages  325: leaking 0, key material without fact 3 | head/tail cuts 3633: leaking 0, without fact 0
  yaml indented      pages  435: leaking 0, key material without fact 3 | head/tail cuts 4637: leaking 0, without fact 0
  py str \n concat   pages  435: leaking 0, key material without fact 3 | head/tail cuts 5497: leaking 0, without fact 0
  go str + concat    pages  435: leaking 0, key material without fact 3 | head/tail cuts 5383: leaking 0, without fact 0
  json one line      pages    6: leaking 0, key material without fact 0 | head/tail cuts 745: leaking 0, without fact 0
  ```
  No key text appears in any layout, string literals included. The 3 untainted windows per layout hold only key lines the closing emptied (the short last line, the END line), so nothing is exposed and no taint is right.
- **`repo_search` (`repo_tools.py:167-226`)** splits each raw file into lines and returns hits with no block closing. `exp/fix06c2_search.py` follows that code path:
  ```
  query '/'        hits 19  body lines visible 19/24  facts []
  query '+'        hits 11  body lines visible 11/24  facts []
  query 'nnVehm'   hits  1  body lines visible  1/24  facts []
  query '\\n"'     hits 26  body lines visible  0/24  facts ['provider_token']
  query 'A'        hits 17  body lines visible  0/24  facts ['provider_token']
  ```
  - Any query that misses the armour lines, such as `/` or `+`, returns key body lines unmasked and sets no taint. This happens on main too.
  - With POL-10's stated limit (3), a model can write those lines into a diff, and nothing blocks the PR.
- **`git_history show`** returns git's own hunks. A commit that changes a line in the middle of a key yields a hunk with no armour: `largest visible run 64, facts []`. Seven such lines can hold a whole RSA prime. This also happens on main; fix-06c's heuristic, which never merged, happened to mask it.
- **Suggested fix:**
  - `repo_search`: close blocks on each file's text before splitting it into lines, as `repo_read` does.
  - `git_history`: when either side of a file's change contains PRIVATE KEY armour, withhold that patch as for POL-03 and report the private-key fact (taint). Alternatively, diff the closed blob versions.
- **Regression tests:**
  - `repo_search` for `/` over a key file shows no body line and taints.
  - A history commit that edits a middle key line shows no body line and taints.

**R2-11 — the nine forms of part 2 are resolved; ten more forms still reach `os.system`.**
- All nine part-2 forms give DENY or ESCALATE, including the `__getattribute__` trio, `globals()['__builtins__']`, an aliased or imported `getattr`, `functools.reduce(getattr…)` and the `__globals__` / `__subclasses__` chains. `().__class__.__dict__['__subclasses__']` gives DENY. The benign controls stay ALLOW.
- `exp/fix06c2_pol09.py` runs each remaining ALLOW for real, with `os.system` replaced by a marker. Each of these still gives ALLOW and reaches `os.system`:
  - `shutil.__dict__['os'].system`, `shutil.__dict__.get('os').system`, `vars(shutil)['os'].system`, `dict(vars(shutil))['os'].system`, `[v for k, v in vars(shutil).items() if k == 'os'][0].system`, `{**shutil.__dict__}['os'].system`;
  - `sys._getframe().f_globals['os'].system`, `inspect.currentframe().f_globals['os'].system`;
  - `dict(inspect.getmembers(os))['system']`, `inspect.getattr_static(os, 'system')`.
- **Suggested fix:**
  - Treat `X.__dict__` and `vars(X)` as a namespace for any `X`: a literal key in the os, builtins or sys names resolves to that module, and any other use gives DENY.
  - Add `f_globals`, `f_locals`, `f_builtins`, `f_back`, `tb_frame`, `gi_frame` and `cr_frame` to the refused names.
  - DENY `inspect.getmembers`, `inspect.getattr_static`, `inspect.currentframe` and `sys._getframe`.
- **Severity:** these are HIGH and of the same class as the original. POL-09 is defence in depth, and the sandbox has no network.

**R2-10, R2-12, R2-13, R2-14 and R2-17 — no regression.**
- The cookie table is unchanged from part 2: every non-UTF-8 cookie gives DENY, and a utf-8 cookie gives ALLOW and imports.
- The POL-06/07 names give the same results; the only ALLOWs are the part-2 Info list.
- Overlaps: 304 cases, 0 visible.
- `repr` does not show the value.

### Checks

- **D14:**
  - Not widened: there is no taint without a PRIVATE KEY armour exposure (N-01).
  - Not narrowed by this change: real key material still taints in `repo_read` and `run_tests`.
  - The `repo_search` and `git_history` exposures set no taint. That gap predates the fix (it exists on main), but it means D14 (c) under-fires for those two tools until R2-09 is closed.
- **ReDoS:** at 1 Mi characters, every adversarial input takes 83 to 132 ms, and `close_private_key_blocks` takes 5 to 48 ms. Time stays linear. An END-armour flood grows to 1.8× in closing; it is bounded, and the gate cap applies after it.
- **S01:** `flock … pytest -m docker tests/integration/test_s01_scripted.py tests/unit/tools/test_tools_run_tests.py tests/unit/tools/test_tools_repo_tools.py` gave `15 passed, 71 deselected` (the S01 run ends FIXED). The session sweep removed 0 containers and 0 remained.
- **Tests:**
  - `pytest -q -m "not live and not browser and not docker" tests/unit tests/contract tests/e2e tests/integration` gave `2768 passed, 62 deselected`.

### Result

- **Recommendation for fix-06c-2: MERGE.**
  - It resolves N-01 and closes R2-09 for `repo_read` and `run_tests`.
  - It keeps R2-10 to R2-17, and every form of part 2's R2-11 list is closed.
  - It adds no regression against main, and S01 ends FIXED.
- **Still open, as a follow-up fix before G2 or a `[!]`:**
  - R2-09 (CRITICAL) for `repo_search` and `git_history`;
  - R2-11 (HIGH) for the ten module-namespace, frame and inspect forms.


## Re-check part 4 (16 L-K9): R2-09 (`repo_search`, `git_history`) and R2-11 on `origin/p1/P2-12-fix-06c-3`

- **Reviewer:** the same reviewer as above. I had only the findings and the fix diff, and did not read the author's notes.
- **`date -u`:** start Fri Nov 27 23:20:53 UTC 2026.
- **Code:** branch head `7b7ea2a`, fix commit `dc67e99`. I reviewed `git diff dc67e99^..dc67e99`, which touches `tools/repo_tools.py` (RepoSearch), `tools/git_history.py`, `policy/code_patterns.py` and their tests. The redactor and the write rules are unchanged.
- **Setup:** I exported the head with `git archive` to `scratchpad/r2/fix06c3/` and ran `uv sync` there; the main checkout was untouched. There was no `.env` and no live call. The state and cache directories were temporary. Docker tests ran while I held the real host-wide test lock (L164).

### The author's choices, judged

- **An unmappable patch is withheld with no taint fact.** Agreed.
  - Nothing of the patch is shown, so there is no exposure. Under D14 (c) no taint is correct, and D14 is neither widened nor narrowed.
  - Cost: renamed files, merges, submodules and any patch that does not map show only the marker. That is fail closed and functional only.
- **`vars(x)` is refused for every argument.** Agreed: it is a POL-09 DENY, which is never counted (D14b unchanged). It also blocks legitimate `vars(args)`, but only when new against the base.
- **`gc` and `inspect` are refused.** Agreed, the same reasoning. `__dict__` leaving the safe set has the same trade-off.

### Re-run results (real output; fake key material generated at runtime)

**R2-09 `repo_search` — resolved.** `exp/fix06c3_pem.py` follows the new code path (close the file text, split, literal find per line). The 9 queries included `/`, `+`, `A`, `=`, a body substring, the short-line prefix, `PRIVATE`, `-----` and `\n"`:
```
plain          queries 9: largest visible key run 0; key-line hits without fact 0; body-substring query hits: 0
py str concat  queries 9: largest visible key run 0; key-line hits without fact 0; body-substring query hits: 0
```
Key text can be neither found nor shown, and every hit on a key line taints.

**R2-09 `git_history` — resolved.** I made a real git repository and real `git show` patches with hostgit's own arguments (`--no-ext-diff --no-textconv`), then ran the tool's `_map_hunks` and the gate's redactor. Each commit edits one key line: near BEGIN, in the middle, late, and the short last line:
```
key line 3 plain          mapped visible 0 facts ['provider_token'] | unmapped patch would show 0
key line 12 plain          mapped visible 0 facts ['provider_token'] | unmapped patch would show 64
key line 12 py str concat  mapped visible 0 facts ['provider_token'] | unmapped patch would show 64
key line 20 plain          mapped visible 0 facts ['provider_token'] | unmapped patch would show 64
key line 25 py str concat  mapped visible 0 facts ['provider_token'] | unmapped patch would show 0
```
(This is an excerpt; all 8 rows show `visible 0` with the taint fact.) The "unmapped" column shows that the raw patch would have leaked 64 characters, so the test does exercise the leak.

**R2-11 — part 3's ten forms are resolved; three forms remain, plus an Info class.** `exp/fix06c3_pol09.py` runs each ALLOW for real, with `os.system` replaced by a marker and socket imports caught by a meta-path blocker, so nothing ran on the host.
- **Resolved:** all ten part-3 forms now give DENY: `shutil.__dict__`, `vars(shutil)`, `{**shutil.__dict__}`, the frame `f_globals` forms, the `inspect` forms, `e.__traceback__.tb_frame`, `from sys import _getframe`, `__import__('inspect')`. `attrgetter('os.system')` gives ESCALATE.
- **Still ALLOW and reaching `os.system`:**
  - `getattr(shutil, 'o' + 's').system`;
  - `getattr(getattr(shutil, 'o' + 's'), 'sys' + 'tem')`;
  - `operator.attrgetter('o' + 's')(shutil).system`.

  A computed name is refused only on a receiver already known to be sensitive, and an imported module such as `shutil` is not one.
- **Suggested fix:**
  - Treat every import-bound name as a module receiver, so a non-literal `getattr` or `attrgetter` on it gives DENY.
  - Or give DENY for any `attrgetter` or `methodcaller` with a non-literal name.
- **Info, outside L23's list (P4-01):** code run from a string bypasses rows 3 and 4 altogether:
  - `timeit.timeit('import socket')`, `cProfile.run(...)` and `code.InteractiveInterpreter().runsource(...)` each attempted the socket import;
  - `runpy.run_module('socket')` attempted it too (`pdb.run` waits for stdin).
  - Adding `timeit`, `cProfile`, `profile`, `code`, `codeop`, `runpy`, `trace`, `doctest` and `pdb` to `_REFLECTION_MODULES` would close this class cheaply.

**No regression:**
- **N-01:** a public certificate and a public key are unchanged by closing, shown by search and give no fact.
- **R2-10:** the cookie table is unchanged.
- **R2-12, R2-14:** the same 9 Info ALLOWs as before.
- **Unchanged by construction:** R2-13, R2-17 and the redactor patterns (no redactor change in `dc67e99`).

### Checks

- **D14:**
  - Not widened: taint still comes only from PRIVATE KEY armour exposure, and public material gives no fact.
  - Not narrowed: `repo_search` and `git_history` now taint whenever key lines are shown as stand-ins, which closes the part-3 under-firing.
  - Withheld patches give no fact, which is right because nothing was shown.
  - The POL-09 refusals are DENYs, never counted, so D14b is unchanged.
- **Linear time:** `_map_hunks` takes 6.5, 26.3 and 109.0 ms for 0.34, 1.4 and 5.5 Mi-character full-rewrite patches, with 0 key text left. The redactor is unchanged (83 to 132 ms at 1 Mi in part 3).
- **Tests:** `pytest -q -m "not live and not browser and not docker" tests/unit tests/contract tests/e2e tests/integration` gave `2908 passed, 62 deselected`.
- **S01 scripted (Docker):** I waited about 104 s for another session's Docker tests to release the lock, then ran `flock … pytest -m docker tests/integration/test_s01_scripted.py tests/unit/tools/test_tools_git_history.py tests/unit/tools/test_tools_repo_tools.py`. Result: `15 passed, 60 deselected` (the S01 run ends FIXED). The session sweep removed 0 containers and 0 remained.
- **`date -u` at end:** Fri Nov 27 23:25 UTC 2026.

### Result

- **Recommendation for fix-06c-3: MERGE.**
  - It closes R2-09 for `repo_search` and `git_history`. With part 3, every model-facing cutter now closes key blocks before cutting.
  - It closes part 3's ten R2-11 forms, adds no regression, and keeps D14 neither widened nor narrowed. S01 ends FIXED.
- **R2-09: resolved,** with the stated limit of P4-01 for key material that has no armour at its source.
- **R2-11: still partly open (HIGH).** Three computed-name forms remain: `getattr` or `attrgetter` on an imported module that is not os, builtins or sys. Code run from a string (`timeit`, `cProfile`, `code`, `runpy`) is Info for P4-01. A follow-up can fix this after the merge.
