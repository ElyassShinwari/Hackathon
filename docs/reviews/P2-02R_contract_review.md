# P2-02 contract review: domain models and interfaces

- **Reviewed:** `origin/p1/P2-02` at `b5a2e58`, checked out detached in a separate worktree. Fresh context; the review used the code and the specification only (no checklist, no phase reports, no PR notes).
- **Scope:** `src/sentinel/domain/` (15 modules), `src/sentinel/sandbox/layout.py`, `tests/unit/domain/`.
- **Specification:** 13 §4 P2-02 brief (both tables, the "Additions from 14 §2" line, the P2-14 and P2-16 trace fields, acceptance, constraints); 13 §2 L18–L22, L27–L29, L35, L36, L41, L46, L48, L60, L62, L68; 14 §1–§2 (every L-number in the additions line, L194 items 1 and 4); 15 L-E18, L-G12. Where decisions pointed there: 04 §4.1–§4.4 and §9, 09 §4–§7, 03 §6, 12 §3, the P2-04 and P2-06a briefs in 13 §4, and briefs A and B.
- **Probes:** two read-only scratch scripts run against the branch. Neither is in the repository: `/tmp/claude-1000/-home-es-Downloads-Hackathon-Agentwarehack/f4e44189-925e-4541-b30a-54e7d2076228/scratchpad/p2/probe_p2_02.py` and `/tmp/claude-1000/-home-es-Downloads-Hackathon-Agentwarehack/f4e44189-925e-4541-b30a-54e7d2076228/scratchpad/p2/probe2_p2_02.py`. Results are quoted under each finding.

## Command output

```
$ uv run pytest -q tests/unit/domain
498 passed in 0.64s
$ uv run ruff check src/sentinel/domain
All checks passed!
$ uv run ruff check src/sentinel/domain tests/unit/domain src/sentinel/sandbox/layout.py
All checks passed!
$ uv run pytest -q tests/unit/test_spdx_headers.py
4 passed in 0.04s
$ uv run pytest -q
545 passed in 3.06s
```

## Summary

| ID | Severity | Where | One line |
|---|---|---|---|
| B1 | BLOCKING | policy.py:93-122 | POL-24 counting is not encoded as L28 says: the validator accepts widened and narrowed counts and cannot see whether the action carried a model-supplied value |
| B2 | BLOCKING | llm.py:79-140; run.py:111-131, 276-298 | No budget or reservation interface and no per-attempt gate entry, although P2-04 and P2-06a must both code against them in parallel |
| B3 | BLOCKING | policy.py:130-170; tools.py:429-482; sandbox.py:54-113 | No defined source for a permit's argument hash, and no run context: the gate cannot build the `SandboxRunRequest` that the `run_tests` permit is bound to (L157) |
| S1 | SHOULD-FIX | evidence.py:135-149, 191-210 | V6 evidence accepts `block` verdicts, a result for another diff, and inconsistent statuses |
| S2 | SHOULD-FIX | seams.py:52-64; llm.py:143-156 | The scripted or live label can come from the adapter's own claim |
| S3 | SHOULD-FIX | workitem.py:179; grammars.py:90-92 | The published flag category is an open token, so it can carry free text |
| S4 | SHOULD-FIX | common.py:186-194 | The GATE-02 walk misses properties, callable attributes and instance attributes |
| S5 | SHOULD-FIX | run.py:276-298 | Kill and budget records use blind last-writer-wins writes, with no fail-closed read semantics |
| S6 | SHOULD-FIX | common.py:125-127 | The STOP file location is not in the contract, though P2-08, P2-10 and P2-16 all use it |
| S7 | SHOULD-FIX | policy.py:137-138, 168 | No vocabulary for code-started actions and no per-state allowlist for them (brief: shared types row) |
| S8 | SHOULD-FIX | events.py:444-460 | EventSink cannot write blobs, though events reference blobs by hash |
| S9 | SHOULD-FIX | events.py:289-315 | Typed payloads are missing for `llm.response`, `retry.scheduled`, `budget.update`, `budget.exceeded` and `taint.set` |
| S10 | SHOULD-FIX | sandbox.py:54-66, 94-113 | The sandbox cannot tell which repository's commands to run (no `repo_id`) |
| S11 | SHOULD-FIX | policy.py:160-170 | A write permit binding is valid without the content hash (L19) |
| N1–N12 | NIT | various | Listed at the end |

---

## BLOCKING

### B1. POL-24 counting is not encoded as L28 says
- **Where:** `src/sentinel/domain/policy.py:93-122` (`counted` and `code_derived_deny` fields and their validator); `src/sentinel/domain/common.py:41-43`.
- **What is wrong.**
  - `counted` and `code_derived_deny` are free booleans that the gate sets. The validator checks only that a counted decision is a DENY whose deciding rules include one of the D14b rules, and that it is not code-derived.
  - `PolicyDecision` does not record whether the denied action carried a model-supplied value. That is L28's main condition, so neither the validator nor a trace reader can check it.
  - The probe `probe_p2_02.py` showed what the model accepts:
    - (1) a **counted** POL-01 DENY of a code-started `v1_rerun`: ACCEPTED. This widens the count.
    - (2) an **uncounted** POL-02 DENY of a model `repo_read`: ACCEPTED. This narrows it.
    - (3) an **uncounted** POL-12 DENY: ACCEPTED. This narrows it.
    - (4) a **counted** POL-02 DENY of a code-started action, with nothing showing a model value: ACCEPTED.
  - `code_derived_deny` may also be set on any code-started DENY, for example a POL-18 kill DENY. A killed run would then end ERROR ("a bug") instead of CANCELLED.
- **Violates.**
  - 13 §4 P2-02, PolicyDecision row: "counted toward POL-24 exactly as L28 says (D14b: POL-01 only for a tool not offered; POL-02, 03, 04/05/06 and 11 when the action carries a model-supplied value; POL-12 always); a DENY of code-derived arguments is a bug … not counted".
  - L28: "D14b is the user's decision and is neither widened nor narrowed (INC-003, INC-004)".
  - L27: the trace shows why each action was allowed or refused.
- **Fix.**
  - Copy `model_supplied: frozenset[str]` from the GateRequest into `PolicyDecision`, so the `policy.decision` payload shows it.
  - Add two pure functions in `domain/`. Make `counted` and `code_derived_deny` computed fields, or validate that they equal these functions:
    - `pol24_counts` is true when the decision is DENY and one of these holds:
      - POL-12 is among the deciding rules;
      - POL-01 is among them and the requester is the model;
      - one of POL-02 to POL-06 or POL-11 is among them and `model_supplied` is not empty.
    - `is_code_derived_deny` is true when all of these hold: the decision is DENY; the requester is code; `model_supplied` is empty; one of POL-01 to POL-06 or POL-11 is among the deciding rules; POL-12 is not. A POL-18 kill DENY or a POL-10 DENY is therefore never "a bug".
  - Add a table test with one row per case of L28, plus the POL-18 case.

### B2. No budget or reservation interface, and no gate entry for model-call attempts
- **Where:** `src/sentinel/domain/llm.py:79-140` (`LlmCallRequest`, `LlmClient`); `src/sentinel/domain/run.py:111-131` and `276-298`. Nothing else in `domain/` covers it.
- **What is wrong.**
  - P2-04 must reserve "through the P2-02 budget interface". Every attempt, retry and fallback must re-enter the gate's kill and budget steps with its own reservation (L36).
  - P2-06a's budget step must call the `llm/` reservation (L35).
  - The contract has none of the pieces these need:
    - a Reservation type;
    - reserve, settle and release operations;
    - refusal reasons (run, run counters, day, host day, lifetime, persisted stop);
    - a gate operation that the client calls once per attempt.
  - `LlmCallRequest` also has no `state`, which every GateRequest needs.
  - P2-04 and P2-06a are dispatched in parallel in wave 2 (13 §3b), so each would invent its own side.
- **Violates.**
  - 13 §4 P2-04 item 5: "reserves through the P2-02 budget interface (C-LQ-3)".
  - P2-06a item 7: "Uses, through P2-02: … budget (P2-04 reservation, P2-08 counters)".
  - L35: "The gate's budget step … calls it".
  - L36: "Every attempt … re-enters the gate's kill and budget steps with its own reservation".
  - 14 L194: lifetime check "under the same lock".
- **Fix.**
  - Add to `domain/`:
    - a `Reservation` model: id, run_id, role, model, attempt, worst_case_usd, created_at;
    - a `BudgetRefusal` enum: run_usd, run_counters, day, host_day, lifetime, budget_stop;
    - a `BudgetGuard` Protocol, implemented in `llm/` (L35): `reserve(run_id, role, worst_case_usd)` returns a Reservation or a BudgetRefusal; `settle(reservation, usd)` settles; settling a reservation with no usage at its full amount is L36;
    - a `ModelCallGate` Protocol, implemented by P2-06a and called by P2-04 once per attempt: `admit_model_attempt(run_id, state, role, model, attempt, worst_case_usd)` returns the PolicyDecision and a Reservation or None.
  - Add `state: RunState` to `LlmCallRequest`.
  - Name the source of the step, tool-call and wall-time counters (P2-08).

### B3. No defined source for a permit's argument hash, and no run context
- **Where:** `src/sentinel/domain/policy.py:130-170` (`GateRequest`, `PermitBinding`); `src/sentinel/domain/tools.py:429-482` (`Tool.prepare` and `Tool.execute`, `Workspace`); `src/sentinel/domain/sandbox.py:54-113`.
- **What is wrong.**
  - L157 binds the `run_tests` permit to `request_hash(SandboxRunRequest)`. That request embeds the run's `WorktreeHandle`. The gate issues the permit, but nothing in the contract lets it obtain this request or its hash:
    - `Tool.prepare` covers write tools only and returns file content;
    - `GateRequest` carries only `arguments: dict`, documented as the form that is redacted for the log, with no typed request and no hash;
    - `Tool.prepare`, `Tool.execute`, `Workspace.diff` and `read_file_at_tree` receive only `run_id: str`, so neither the gate nor the tools can reach the `WorktreeHandle`. Brief A says P2-06b needs "the WorktreeHandle".
  - Code-started sandbox and forge actions have the same gap. No rule says which object the gate hashes for `v1_rerun`, `v3_suite`, `commit`, `push_branch` and the others.
  - The issuer (P2-06a), the verifier (P2-06b) and the consumer (P2-05a and P2-09) are built in parallel and must produce byte-identical hashes. The easy workaround is a looser comparison, which L157 forbids.
- **Violates.**
  - 14 L157: "the permit hash is over the canonical typed sandbox request, which `run_tests` builds before its gate request … Valid permits are accepted; nothing loosens the comparison".
  - L120, L18, and the GATE-02 acceptance line.
  - Brief A, P2-06b item 6 ("The typed request … before its gate request, so that the permit's hash covers exactly what the sandbox receives").
- **Fix.**
  - (a) Add `RunContext`: run_id, repo_id, state, `worktree: WorktreeHandle | None`. Pass it instead of `run_id: str` to `Tool.prepare`, `Tool.execute`, `Workspace.diff` and `Workspace.read_file_at_tree`.
  - (b) Add a pure Tool operation, `permit_request(ctx, args)`, returning the typed request or None. It does no I/O. For `run_tests` it returns the `SandboxRunRequest`. The gate hashes it at step 8.
  - (c) Give `GateRequest` a `permit_request_hash: Sha256Hex | None` (or the typed request itself) for code-started sandbox and forge actions. It is computed with `request_hash()` over the unredacted typed request. State that the gate never hashes the logged `arguments`.
  - (d) Add a contract test: for every `SandboxAction` and `ForgeAction`, the issuer-side and consumer-side hashes are equal.

---

## SHOULD-FIX

### S1. V6 evidence accepts reviews that did not pass
- **Where:** `src/sentinel/domain/evidence.py:135-149` (`V6Result`); `191-210` (the V6 branch of `Evidence._consistent`).
- **What is wrong.** The probes showed what the models accept:
  - a `V6Result` with verdict `block` and no findings: ACCEPTED;
  - `review_passed` evidence with status `passed` whose two results both have verdict `block`, one of them for a different diff hash: ACCEPTED;
  - status `failed` with `v6_status` `passed`: ACCEPTED;
  - more than one result per view.

  The code comment says "both calls, both pass", but the verdict is never checked.
- **Violates.**
  - 09 §7, orchestrator verification: "both verdicts are `pass`; no finding is high; both calls reviewed the current diff hash".
  - 15 L-E21: "A `block` verdict with no high finding … is invalid output".
  - L-E18 aims for no contract change in Phase 3.
- **Fix.**
  - In `V6Result`, a `block` verdict requires a high finding (`has_high`).
  - For V6 evidence with status `passed`, require: exactly one result per view; every verdict `pass`; every `r.diff_hash == self.diff_hash`; and `diff_hash` set.
  - Tie `v6_status` to `status`: `passed` with passed; `blocked`, `unavailable` or `refused` with failed; None with not_built.

### S2. The scripted or live label can come from the adapter's own claim
- **Where:** `src/sentinel/domain/seams.py:52-64` (`CreateRun`, `model_adapter`); `src/sentinel/domain/llm.py:143-156` (`ModelAdapter.provenance`).
- **What is wrong.** `create_run` accepts any adapter. The contract does not say how `RunHandle.provenance` and the `run.created` marker are set, and the obvious implementation copies `model_adapter.provenance`. A scripted or wrapping adapter that declares `live` would produce a trace labelled live, and the POL-27 export gate (L48) would let it into `traces/`.
- **Violates.** 13 §2 L48; 05 §1 rule 3; CLAUDE.md rule 3 ("A replay is always labelled as a replay").
- **Fix.**
  - State in `CreateRun`, and test, that provenance is `scripted` whenever `model_adapter is not None`, and that an injected adapter declaring `live` is refused.
  - Only the production adapter built inside `llm/` yields `live`.

### S3. The published flag category is an open token
- **Where:** `src/sentinel/domain/workitem.py:179` (`Flag.category: Token`); `src/sentinel/domain/grammars.py:90-92`.
- **What is wrong.**
  - `Token` accepts any snake_case text up to 48 characters. The probe shows `approve_and_merge_without_tests_now` matches.
  - Flag categories are printed in PR bodies, yet the comment on `TOKEN_RE` claims tokens "can carry no free text, so they are safe to publish".
- **Violates.**
  - 09 §8: "category and location only".
  - 14 L85: PR text comes "from code-derived facts only … no model text".
  - The brief's Flag row: "published only as category and location".
- **Fix.**
  - Make `FlagCategory` a closed enum. It covers the detector kinds; the 09 §4 out-of-scope kinds and pressure kinds; security DENY; entropy-only; POL-09 flag items; triage validator; sanitiser.
  - Correct the comment.

### S4. The GATE-02 walk misses public members that are not functions
- **Where:** `src/sentinel/domain/common.py:186-194` (`public_methods`).
- **What is wrong.**
  - `public_methods` keeps only functions and bound methods. It cannot see:
    - public properties;
    - callable class attributes such as a `functools.partial`;
    - `__call__`;
    - public instance attributes, such as `self.runner` exposing the Docker runner.
  - Probe `probe2_p2_02.py`: a Sandbox-shaped class with a public `docker` property and an `exec_partial` attribute walks as exactly the seven contract methods.
- **Violates.**
  - L18 and GATE-02 ("walk every public Forge and Sandbox method").
  - Brief A: "no second, permit-free path may lead to an action's effect".
- **Fix.**
  - Add a `public_surface(obj)` helper over `dir(type(obj))` and `vars(obj)` that returns every public name, callable or not, properties included.
  - GATE-02 asserts that, for a constructed instance, this equals the action methods plus the exempt methods.
  - State in the Sandbox and Forge docstrings that collaborators are private attributes.

### S5. Kill and budget records: blind writes, no fail-closed read semantics
- **Where:** `src/sentinel/domain/run.py:276-298` (`StateStore`).
- **What is wrong.**
  - `write_kill_switch` and `write_budget_stop` are last-writer-wins. A `rearm` that read the record before a concurrent `stop` can overwrite the newer engaged record. The STOP file limits the damage, but the persisted flag then disagrees with it.
  - The reads return None for "never written" and say nothing about a failed read. An implementation may map an error to None, which means "not engaged".
- **Violates.**
  - 13 §2 L29: "the stop cannot fail open".
  - 04 §7 step 2.
  - L46.
- **Fix.**
  - Replace the blind writes with `engage_kill(record)`, which always wins, and `rearm_kill(expected_engaged_at, rearmed_at)`, a compare-and-set that refuses when the record has changed.
  - Do the same for the budget stop.
  - Document that a read error raises, and that callers treat it as engaged (fail closed).

### S6. The STOP file location is not defined
- **Where:** `src/sentinel/domain/common.py:125-127`, next to `INSTANCE_ID_FILE`, which is defined there.
- **What is wrong.** The file is read and written by three tasks:
  - P2-16 writes and watches it;
  - P2-08's `start_run` refuses while it exists;
  - P2-10's `ingest`, `status` and `rearm` read it.

  P2-10 merges before P2-16 exists (L147), so it cannot import the path from `killswitch/`.
- **Violates.**
  - 13 §2 L29.
  - The brief's P2-10 row: "the kill flag and STOP file".
- **Fix.** Add `STOP_FILE: Final = "STOP"`, relative to the data directory, as a contract constant.

### S7. No vocabulary or per-state allowlist for code-started actions
- **Where:**
  - `src/sentinel/domain/policy.py:137-138` (`GateRequest.action: str`) and `168` (`PermitBinding.action: str`);
  - `src/sentinel/domain/tools.py:41-67`, which covers model tools only.
- **What is wrong.** Code actions exist only as a free string with examples in a comment. There is no allowlist of which code action may run in which state: V1 re-run in REPRODUCING; V2–V4 and `prepare_from_tree` in VERIFYING; commit, push, PR and find in PROPOSING; the Workspace reads; `llm.call`.
- **Violates.**
  - The brief's "Shared types" row: "code-started actions have their own per-state allowlist (L28)".
  - The 03 §6 table of code-only operations.
- **Fix.**
  - Add a `CodeAction` enum: the SandboxAction and ForgeAction values, plus `workspace_diff`, `read_file_at_tree` and `llm.call`.
  - Add `CODE_ACTIONS_BY_STATE`.
  - Type `GateRequest.action` and `PermitBinding.action` as `ToolName | CodeAction`.

### S8. EventSink cannot write blobs
- **Where:** `src/sentinel/domain/events.py:444-460`.
- **What is wrong.**
  - The Event row requires "exact model input and output as blobs referenced by hash", and P2-03 owns the blob store. It must redact a blob before hashing it, so a caller cannot know the hash in advance.
  - Payloads already reference blobs: `LlmRequestData.input_blob`, `ToolResultData.output_blob` and `Evidence.output_ref`.
  - No operation lets any caller create a blob.
- **Violates.**
  - The brief's Event row.
  - 04 §9: "blobs holding the exact (redacted) model input and output".
  - Brief B, P2-03 item 4: "Blobs are written before the event that references them".
- **Fix.** Add `put_blob(data: bytes) -> BlobWriteResult` to EventSink. It redacts, returns the SHA-256 of the redacted bytes, and has a persisted or failed status like `WriteResult`.

### S9. Typed payloads missing for events wave 2 writes
- **Where:** `src/sentinel/domain/events.py:289-315` (`EVENT_PAYLOADS`).
- **What is wrong.** These event types have no payload model, so REPLAY-01 validates only their envelope:
  - `llm.response`: stop reason, refusal category, every usage field, USD, `request_id`, output blob;
  - `retry.scheduled`;
  - `budget.update`;
  - `budget.exceeded`;
  - `taint.set`.
- **Violates.**
  - 13 §4 P2-04 item 6: "Payload fields go into the P2-02 Event contract".
  - The Event row: model output as blobs.
- **Fix.** Add the five payload models and register them in `EVENT_PAYLOADS`.

### S10. The sandbox cannot tell which repository's commands to run
- **Where:** `src/sentinel/domain/sandbox.py:54-66` (`WorktreeHandle`) and `94-113` (`SandboxRunRequest`).
- **What is wrong.** `run` must build the argv "from the configured commands". Those commands are per repository: `[repos.<repo_id>]` holds `test_command` and `lint_command` (`registry.py`). Neither the request nor the handle carries `repo_id`.
- **Violates.**
  - 14 L121.
  - 14 L92 and L170.
  - Brief A, P2-05a item 5.
- **Fix.** Add `repo_id: RepoId` to `WorktreeHandle`. `prepare_from_revision` sets it and `prepare_from_tree` inherits it, so it is covered by the permit hash. B3's `RunContext` can carry the same value.

### S11. A write permit binding is valid without the content hash
- **Where:** `src/sentinel/domain/policy.py:160-170` (`PermitBinding`).
- **What is wrong.** A binding for `edit_source` with no `content_sha256` validates (probe 9).
- **Violates.** 13 §2 L19: "The permit is bound to that content hash"; the brief's Permit row.
- **Fix.**
  - Require `content_sha256` exactly when the action is `write_new_test` or `edit_source`.
  - Consider adding `pre_image_sha256`. Brief A's apply-time check ("refuses unless the file still has the recorded pre-image hash") would then go through the registry's comparison instead of tool state.

---

## NIT

- **N1 · tools.py:231-239, 246, 283-284.** `finish_state` path fields skip the 04 §4.4 rules ("Any model argument that starts with `-` is rejected").
  - `test_file` accepted `"--rootdir=/\nx"` (probe 13).
  - `files_changed` and `tests_run` have no caps; 10,000 entries were accepted (probe 14).
  - **Fix:** reuse the `_Path` checks and cap the list lengths.
- **N2 · forge.py:109-132.** `OpenPrRequest` is looser than it should be:
  - evidence records from another run are accepted (probe 7);
  - duplicate kinds collapse to the last record, so a failed V3 followed by a passed V3 passes (probe 8b);
  - the V1 and V2 `test_file_hash` values are not compared (03 §4: "V1 and V2 bind to it").
  - **Fix:** require every `run_id` to match, one record per kind, and equal test-file hashes for V1 and V2.
- **N3 · forge.py:141-147, 150-157.** `CompensationRequest` and `PrRecord` do not check `branch == branch_name(work_item_id)`. `PushRequest` and `OpenPrRequest` do (ID-01).
- **N4 · sandbox.py:230, 239.** `kill_by_label` and `health_check` take `run_id: str`, not `Ulid`; so do the reader and sink methods. The exempt methods are reachable from the separate `stop` process. **Fix:** document that implementations validate the value with `ULID_RE`.
- **N5 · events.py:203; run.py:189-193.** Two scope vocabularies:
  - `KillScope` (global or run) is used by `KillSwitchRecord` and `kill.requested`;
  - `stop_request` uses `ContainerScope` (instance or all_instances).

  The trace cannot show `stop --all-instances` (L183). **Fix:** add the container scope to `KillRequestedData`.
- **N6 · several dict fields.** "Frozen" is shallow:
  - `GateRequest.arguments` can be changed after validation (probe A);
  - the same holds for `Event.data`, `Run.models` and the `LlmCallRequest.messages` dicts.

  **Fix:** state that checks and hashes use the typed arguments model or a frozen copy.
- **N7 · run.py:327-352.** `CancellationToken` has no callback hook. Cancelling an in-flight async stream (C12) must poll or park a thread. **Fix:** add `add_callback(fn)`, run on cancel.
- **N8 · loosely typed fields:**
  - `LlmAttemptData.error_class` is a str, not `ErrorClass` (events.py:156);
  - `RunCreatedData.profile` and `trigger_channel`, and `Trigger.channel`, are free strings;
  - `WorkItem.idempotency_key` could be `Sha256Hex` (15 L-G1).
- **N9 · seams.py:67-72, 86-94.** Seam docstrings:
  - the `StartRun` docstring omits refusing while the persisted budget stop is engaged (L46);
  - `StopRequest` takes no settings, unlike every other seam, so P2-16 must load the configuration itself.
- **N10 · forge.py:163-164.** `PrRecord.evidence_summary` is free text. A structured summary (kind, status, exit code, diff hash) would keep model text, such as `failure_signature.message_substring`, out of the PR body (L85).
- **N11 · tests/unit/domain/test_domain_rules.py:197-203.** 05 §2 asks for the model-output schemas to be contract-tested too. `TriageResult` and `V6Result` pass `api_input_schema` today but are not in the test.
- **N12 · tools.py:478-482.** The Workspace methods take no cancellation token. Brief A asks tools to check the token in long loops.

---

## Checked and found as specified

**Permits and exempt methods**
- `SANDBOX_PERMIT_EXEMPT_METHODS` is exactly {`kill_by_label`, `reap_startup`, `health_check`} (L18).
- All four Sandbox action methods and all six Forge methods take a required keyword-only `permit`; Forge has no exempt method.
- `RefuseAllPermitRegistry` refuses both operations (L191).
- `PERMIT_TOOLS` is exactly {`write_new_test`, `edit_source`, `run_tests`}.
- The sandbox action vocabulary matches 14 L157.

**Constants and IDs**
- `LIFETIME_CAP_USD = Decimal("120")` is `Final` and exported (L194).
- ULIDs are a 48-bit millisecond time plus 80 CSPRNG bits.
- `branch_name()` refuses anything that is not a ULID, and the `BranchName` grammar is `sentinel/<ULID>`.
- `PushRequest` and `OpenPrRequest` bind the branch to the work item.

**Grammars**
- Every grammar is compiled with `re.ASCII` and checked with `fullmatch`.
- A node ID with a leading `-` is refused, and so is one with a non-ASCII digit (probe 12).
- The node ID, `git_history` and triage revision grammars equal 04 §4.4.

**Kill, rearm and system events**
- `KillSwitchRecord` and `BudgetStop` can be cleared only through `cli`. `kill.rearmed` carries `scope` kill or budget and `rearmed_by` `cli` (L87).
- System events carry no `run_id` and no state (L68).
- `run.created` is seq 1 and its actor equals the trigger actor (L168).

**Events and work items**
- Event types: the 30 of 04 §9, the 6 of L61, `trace.torn_tail` and `trace.closed`.
- `policy.decision` requires actor `policy`; the decision equals the most severe rule outcome (L62).
- Segment ID and kind rules follow L60.
- Triage-field and template-slot flag locations never count for D14 (a) (L182).
- Canonical text, ranges and structured parse warnings follow L-G12.

**Forge, layout and imports**
- The V6 label is allowed on the local forge only.
- `layout.py` values match L188.
- `domain/` imports only the standard library and pydantic.
- Tool input schemas pass the 12 §3 keyword check.

---

## Round 2: re-check at `97b9357`

**Verdict: MERGE.** B1, B2 and B3 are fixed, and so are the safety-relevant should-fixes S1, S2, S3, S5 and S11. The fix introduces no new blocking problem. Four small NITs remain (R2-N1 to R2-N4 below).

- **Scope.** I reviewed `git diff b5a2e58..97b9357`: 19 files, +1357/−123. I judged the code, not the resolution table.
- **Probe.** A new read-only scratch script, not in the repository: `/tmp/claude-1000/-home-es-Downloads-Hackathon-Agentwarehack/f4e44189-925e-4541-b30a-54e7d2076228/scratchpad/p2/probe3_round2.py`.

```
$ uv run pytest -q                  -> 643 passed in 3.05s
$ uv run ruff check .               -> All checks passed!
$ uv run pytest -q tests/unit/domain -> 596 passed in 0.56s
```

### Blocking findings: fixed

**B1. POL-24 counting (policy.py).**
- `PolicyDecision` now carries `model_supplied`.
- `counted` and `code_derived_deny` are required fields, and the validator checks that they equal `pol24_counts(...)` and `is_code_derived_deny(...)`. Both functions follow L28 exactly.
- `action` is typed, and the validator checks that the action fits the requester.
- My original probe cases:
  - a counted POL-01 DENY of a code-started `v1_rerun` is **refused**; its correct form (uncounted, marked code-derived) is accepted;
  - an uncounted model `repo_read` POL-02 DENY is **refused**;
  - an uncounted POL-12 DENY is **refused**;
  - a counted code-started POL-02 DENY with no model value is **refused**;
  - a counted code-started POL-11 DENY whose `model_supplied` holds the model's test ID is accepted, which is correct;
  - a POL-18 kill DENY marked code-derived is **refused**.

**B2. Budget and the per-attempt gate (budget.py, llm.py).**
- New `budget.py`:
  - `BudgetRefusal`: run_usd, run_counters, day, host_day, lifetime, budget_stop;
  - `Reservation`;
  - `BudgetGuard`: `reserve`, `settle` (settles at the full reservation when usage is missing, L36) and `release`;
  - `RunCounters`;
  - `ModelAttempt`;
  - `ModelAdmission`, which holds a reservation exactly when the attempt is allowed;
  - `ModelCallGate.admit_model_attempt`.
- `LlmCallRequest` gained `state`.

**B3. Permit hashes and run context (tools.py, policy.py, actions.py).**
- `RunContext` (run_id, repo_id, state, worktree handle) replaces the bare `run_id` in `Tool.prepare`, `Tool.execute`, `Workspace.diff` and `Workspace.read_file_at_tree`.
- `permit_request_for_tool` is pure. For `run_tests` it returns the `SandboxRunRequest`; for write tools a `WriteRequest` built from the prepared content.
- `binding_for()` is the one way to build a binding, for issuer and consumer alike.
- `GateRequest.permit_request_hash` is required exactly when a code action needs a permit (probe 12: refused when missing), and is refused on model requests (probe 14). The doc states that the gate never hashes the logged `arguments`.
- A contract test checks that issuer-side and consumer-side bindings are equal.

### Should-fixes checked: fixed

- **S1 (evidence.py).** A V6 `block` verdict with no high finding is refused. V6 `passed` needs exactly one result per view, both verdicts `pass`, no high finding, and every result for this diff. `v6_status` is tied to `status`. Probes 15–17 refused.
- **S2 (seams.py).** `run_provenance()`: no adapter means live; an injected adapter means scripted; an injected adapter that claims live is refused (probe 18).
- **S3 (workitem.py).** `FlagCategory` is a closed enum, and a free phrase is refused (probe 19). `InjectionSignal.kind` is a closed `DetectorKind`.
- **S5 (run.py).** `engage_kill` always wins. `rearm_kill` and `clear_budget_stop` are compare-and-set operations that raise `StateConflict`. A failed read raises, never returns None, and callers treat it as engaged.
- **S11 (policy.py).** A `PermitBinding` for a write needs the content hash. `edit_source` also needs the pre-image hash. A binding for an action that takes no permit is refused (probes 8–11).

S4, S6–S10 and most NITs are fixed too. I spot-checked: `public_surface` sees properties and instance attributes (probe 20); `STOP_FILE` exists; `CodeAction` and `CODE_ACTIONS_BY_STATE` exist; `put_blob` and `BlobWriteResult` exist; five new payload models are registered; `WorktreeHandle.repo_id` exists; `finish_state` paths are checked; `OpenPrRequest` checks the run, one record per check, and the V1/V2 hashes; `EvidenceSummary`; branch checks on compensation and PR records; `CancellationToken.add_callback`.

### Look for new problems: none blocking

- **Exempt methods.** No new permit-exempt path. The Sandbox exempt set is still exactly the three of L18, the Forge set is empty, and neither interface gained a public method. `PERMIT_ACTIONS` leaves out only `workspace_diff`, `read_file_at_tree` and `llm.call`, as L53 and L182 say.
- **Permit hashes.** No permit is valid without its typed-request hash: `args_hash` is required and always comes from `request_hash()` of a typed model. No write permit is valid without its content hash.
- **Model values.** No model-supplied value reaches a slot reserved for code-derived values. The model cannot supply `permit_request_hash` (probe 14), cannot request code actions (probe 13), and cannot set `RunContext`.

### Remaining NITs (none blocks the merge)

- **R2-N1 · policy.py `pol24_counts`.** The decision trusts the `model_supplied` set the gate copies into it. A model-requested POL-02 DENY with an empty set passes as uncounted (probe 6). `GateRequest` already forces the set to equal the argument names for model calls, so only a gate bug can produce this. Fix: in `pol24_counts`, treat requester `model` as carrying a model value.
- **R2-N2 · tools.py `Tool.permit_request`.** A tool can supply the request its own permit is bound to. Fix: the gate calls the domain `permit_request_for_tool` directly, and a contract test asserts that each tool's method returns the same.
- **R2-N3 · budget.py:103; events.py.** The provenance of each attempt and event (`ModelAttempt`, `llm.request`, `llm.attempt`, `llm.response`) is supplied per call. Nothing ties it to the run's `run.created` provenance. Fix: copy it from `run_provenance`; replay reports a mismatch as a defect.
- **R2-N4.** There is no ToolGate Protocol for the main tool entry that takes `RunContext`. P2-06a defines it, and P2-08 starts after P2-06a merges, so nothing is blocked.
