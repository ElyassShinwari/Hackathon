# 12 — Anthropic API fact sheet (input to P2-04, the LLM client)

> **Planning record.** This file was written before or during the build to plan the work, and it is kept for transparency (decision L-L17). Where it differs from the shipped project, the README, `AGENT.md`, `SAFETY.md`, the code and the committed traces are authoritative.

> **Status: planning document, no code.** Written 2026-11-25 (before kickoff 2026-11-27 18:00 UTC).
> **Retrieval date for every fact below: 2026-11-25**, from the official Anthropic documentation at `platform.claude.com/docs` (the successor host of docs.claude.com / docs.anthropic.com). Facts that could not be confirmed on a fetched official page are marked **UNVERIFIED**. Section 8 is an **ESTIMATE**, not a measurement. Nothing in this file is a measured result.
> Re-verify §1 prices and §7 spend-limit behaviour at Phase 2 start (rule: `03_ARCHITECTURE.md` §7 already asks for this).

Source key used in the tables (all prefixed `https://platform.claude.com/docs/en/`):

| Key | Page |
|---|---|
| S-MODELS | `models/overview` |
| S-HAIKU | `models/haiku-5-5/overview` |
| S-PRICE | `about-claude/pricing` |
| S-CACHE | `build-with-claude/prompt-caching` |
| S-ERR | `api/errors` |
| S-HANDLE | `api/handle-errors` |
| S-RATE | `api/rate-limits` |
| S-STOP | `build-with-claude/handling-stop-reasons` |
| S-REFUSE | `build-with-claude/refusals-and-fallback` |
| S-TOOLS | `agents-and-tools/tool-use/define-tools` |
| S-PAR | `agents-and-tools/tool-use/parallel-tool-use` |
| S-STRUCT | `build-with-claude/structured-outputs` |
| S-TOKEN | `build-with-claude/token-counting` |
| S-EFFORT | `build-with-claude/effort` |
| S-PY | `cli-sdks-libraries/sdks/python` |
| S-AUTH | `manage-claude/authentication` |
| S-WS | `manage-claude/workspaces` |
| S-MIG | `api/migration-2026-10-21` |

---

## 1. Models

| Item | Haiku 5.5 | Sonnet 5.5 | Opus 5.5 | Fable 5.2 (reference only) | Source |
|---|---|---|---|---|---|
| API model ID (Claude API) | `claude-haiku-5-5` | `claude-sonnet-5-5` | `claude-opus-5-5` | `claude-fable-5-2` | S-MODELS |
| Date suffix needed | No. Every Claude ID is a pinned snapshot, "including the dateless IDs used from the 4.6 generation on" | same | same | same | S-MODELS |
| Context window | 1M tokens | 1M | 1M | 1M | S-MODELS |
| Max output (sync Messages API) | 128K | 128K | 128K | 128K | S-MODELS |
| Batch API max output (beta header `output-300k-2026-03-24`) | 300K | 300K | 300K | not listed for Fable | S-MODELS |
| Base input $/MTok | $0.10 (prompt ≤ 100K tokens); **$0.50 above 100K** | $2 | $4 | $8 | S-PRICE |
| Base output $/MTok | $0.50 (≤ 100K); **$2.50 above 100K** | $10 | $20 | $40 | S-PRICE |
| Cache read $/MTok | $0.01 (≤ 100K); $0.05 (> 100K) | $0.10 | $0.20 | $0.20 | S-PRICE |
| 5-minute cache write $/MTok | $0.125; $0.625 above 100K | $2.50 | $5 | $10 | S-PRICE |
| 1-hour cache write $/MTok | $0.20; $1 above 100K | $4 | $8 | $16 | S-PRICE |
| Batch API price | 50 % off (e.g. $0.05 / $0.25 up to 100K) | $1 / $5 | $2 / $10 | $4 / $20 | S-PRICE |
| Default `effort` (API) | `medium` | `high` | `medium` | `high` | S-MODELS, S-EFFORT |
| Effort levels | `low` `medium` `high` `xhigh` `max` (all five) | all five | all five | all five | S-EFFORT |
| Thinking | Adaptive, **on by default**. `thinking: disabled` accepted only at effort `high` or below (400 at `xhigh`/`max`) | Adaptive. `disabled` is a **400**; use `{type: between_tools}` (≤ `high` effort) to avoid up-front thinking | Adaptive, always on; `disabled` is a **400 at every effort level** | Adaptive, always on | S-EFFORT, S-MODELS |
| Sampling params (`temperature`, `top_p`, `top_k`) | Omit (non-default values rejected) | Omit | Omit | Omit | S-HAIKU, S-MIG (see §9) |
| Minimum cacheable prompt | 512 tokens | 512 | 512 | 512 | S-CACHE |
| Tokenizer | New tokenizer (since Opus 4.7), ≈ 30 % more tokens than pre-4.7 models for the same text | same | same | same | S-PRICE |
| Retirement commitment | not sooner than 2027-10-07 | not sooner than 2027-09-28 | not sooner than 2027-09-22 | not sooner than 2027-11-09 | S-MODELS |
| Released | 2026-10-07 | n/a here | n/a here | n/a here | S-HAIKU |

Notes
- Haiku 5.5 is billed per **request prompt length**: the 100,000-token threshold counts all input tokens including cache reads and writes, and a request over the threshold pays the higher rates even if most of it is a cache hit (S-PRICE, "Long context pricing"). Sonnet 5.5, Opus 5.5 and Fable 5.2 have no long-context surcharge.
- Cache-read multipliers: 0.05x base for Opus 5.5 and Sonnet 5.5; 0.025x for Fable 5.2; 0.1x for Haiku 5.5 (S-PRICE).
- Each request that carries `tools` adds a tool-use system prompt: **286 tokens** (Opus 5.5, Sonnet 5.5, Haiku 5.5 with `auto`/`none`); Haiku 5.5 with `any`/`tool` adds 406; Opus 5.5 and Sonnet 5.5 have no figure for `any`/`tool` because those modes are rejected (S-PRICE).
- US-only inference (`inference_geo: "us"`) costs 1.1x on all token categories; default global routing is standard price (S-PRICE). We do not need it.
- Priority Tier is not available for these models. **UNVERIFIED on an official page** (taken from the `claude-api` reference bundled with Claude Code, cache date 2026-11-03). Irrelevant to the plan.

## 2. Prompt caching

| Topic | Fact | Source |
|---|---|---|
| Marking a breakpoint (explicit) | Add `cache_control` with type `ephemeral` to a content block in `tools`, `system` or `messages`; caching covers everything up to and including that block | S-CACHE |
| Marking a breakpoint (automatic) | One top-level `cache_control` on the request; the breakpoint moves to the last cacheable block as the conversation grows. It uses one of the breakpoint slots | S-CACHE |
| Max breakpoints | **4 explicit**. Automatic caching uses one slot, so 4 explicit plus automatic returns a 400. An explicit breakpoint on the last block with the same TTL makes automatic caching a no-op; a different TTL returns a 400 | S-CACHE |
| Cost of a breakpoint | Nothing; you pay only for writes, reads and uncached input | S-CACHE |
| Minimum cacheable length | 512 tokens for Haiku 5.5, Sonnet 5.5, Opus 5.5, Fable 5.2 (Opus 4.6 / 4.5 / Haiku 4.5 need 4,096). Shorter prompts are processed uncached **without an error**; check that both cache usage fields are 0 | S-CACHE |
| TTL options | Default 5 minutes (refreshed free on every cache use; lifetime starts when the request begins, so streaming time counts). Optional 1 hour via `ttl` set to `1h`. Mixed TTLs: 1-hour entries must come before 5-minute entries in the prompt | S-CACHE |
| Write multiplier | 5 minutes: 1.25x base input. 1 hour: 2x base input | S-PRICE, S-CACHE |
| Read multiplier | 0.1x default; 0.05x Opus 5.5 / Sonnet 5.5; 0.025x Fable 5.2 | S-PRICE |
| Break-even | 5-minute write pays off after 1 read; 1-hour write after 2 reads | S-PRICE |
| Lookback | Writes happen only at explicit breakpoints. On a miss the system checks up to 20 positions back from the breakpoint (breakpoint = position 1); consecutive `tool_use` blocks count as one position, so do consecutive `tool_result` blocks. If a conversation grows 20+ blocks past the last write, add a breakpoint closer | S-CACHE |
| Invalidates tools + system + messages | Any change to tool definitions (names, descriptions, parameters) | S-CACHE |
| Invalidates system + messages | System prompt change, web-search toggle, citations toggle, `speed` (fast vs standard) | S-CACHE |
| Invalidates messages only | `tool_choice` change, images added or removed, thinking configuration, `output_config.effort` (may also affect tools/system on some models) | S-CACHE, S-EFFORT |
| Other invalidators | Prefix must match exactly. Unstable JSON key ordering in `tool_use` blocks (common in Go and Swift; **UNVERIFIED for Python** but cheap to avoid by serialising deterministically). Changing `output_config.format` invalidates the cache for that thread | S-CACHE, S-STRUCT |
| Mid-conversation changes without invalidation | On some models a `system`-role message appended to `messages` avoids invalidating system and message caches; a per-message `output_config` changes effort without a cache reset on Opus 5.5, Sonnet 5.5, Haiku 5.5, Fable 5.2 (supported platforms vary) | S-CACHE, S-EFFORT |
| Thinking blocks | Preserved by default on Haiku 5.5 and all Fable/Mythos models and Opus 4.5+/Sonnet 4.6+ | S-CACHE |
| Usage fields | `input_tokens` = tokens after the last breakpoint (uncached); `cache_creation_input_tokens`; `cache_read_input_tokens`; `cache_creation` object with `ephemeral_5m_input_tokens` and `ephemeral_1h_input_tokens` (sum equals the creation total). **Total input = read + creation + input_tokens** | S-CACHE |
| Rate-limit interaction | Cache reads do **not** count toward ITPM; uncached input and cache writes do | S-RATE |
| Caches are scoped per model | A cache written on one model is not read by another (the Sonnet-then-Opus retry in D5 starts with a cold cache). **UNVERIFIED on an official page this session**; stated in the bundled `claude-api` reference. Plan on a full re-write at switch | claude-api skill |

Practical reading for P2-04: stable tools and system first; one explicit breakpoint at the end of the system block plus top-level automatic caching for the growing history (2 of 4 slots); keep `tool_choice`, `effort` and thinking constant within a conversation; log `cache_read_input_tokens` per call and flag any run whose second turn reads 0.

## 3. Tool use and structured outputs

| Topic | Fact | Source |
|---|---|---|
| Tool definition | Top-level `tools` array; each user tool has `name` (regex `^[a-zA-Z0-9_-]{1,128}$`), `description`, `input_schema` (JSON Schema object); optional `input_examples`, `cache_control`, `strict`, `defer_loading`, `allowed_callers` | S-TOOLS |
| Descriptions | The page calls detailed descriptions "by far the most important factor"; 3 to 4 sentences minimum; each `input_examples` entry adds roughly 100 to 200 input tokens | S-TOOLS |
| Avoid a "reasoning" parameter | A tool parameter that asks for the model's thinking or step-by-step reasoning can trigger a `reasoning_extraction` refusal; ask for a short explanation or evidence instead | S-TOOLS, S-REFUSE |
| `tool_choice` options | `auto` (default when tools are given), `any`, `tool` (named), `none` (default with no tools) | S-TOOLS |
| Forced tool use | `any` and `tool` return **400 on Opus 5.5, Sonnet 5.5, Fable 5.2** (and Fable 5.1 / Mythos). Haiku 5.5 accepts them, but a forced call skips thinking. Manual extended thinking (`enabled`) also forbids `any`/`tool`. Use `auto` + strict tools, or structured outputs | S-TOOLS |
| Strict tool use | `strict: true` on the tool definition gives schema-validated tool names and inputs; same grammar pipeline as JSON outputs (so the same schema restrictions apply, see below) | S-STRUCT |
| Structured outputs | `output_config.format` with type `json_schema` and a schema; response is valid JSON in the text block. Supported on Haiku 5.5, Sonnet 5.5, Opus 5.5, Fable 5.2 and others. SDK helper `messages.parse` exists for Python | S-STRUCT |
| Schema limits | Supported: basic types, `enum`/`const`, `anyOf`/`allOf` (restricted), `$ref`/`$defs`, `required`, `additionalProperties` (must be `false` for objects), listed string formats, array `minItems` 0 or 1. **Not supported**: recursive schemas, `oneOf`, `not`, external `$ref`, `minimum`/`maximum`/`multipleOf`, `minLength`/`maxLength`, `maxItems` and other `minItems`, lookaround and `\b` in regex. Unsupported features return 400; SDK helpers can move constraints into descriptions and validate locally | S-STRUCT |
| Grammar latency and cache | First use of a schema adds compile latency; compiled grammars cached 24 h from last use; changing schema structure or (with tools) the tool set invalidates it; changing only a tool name or description does not | S-STRUCT |
| Structured outputs plus tools | Both can be combined in one request; Claude may return a `tool_use` block or a JSON text block, so check `stop_reason` and block types | S-STRUCT |
| Parallel tool calls | **On by default**; one assistant turn may contain several `tool_use` blocks (`stop_reason` = `tool_use`). Execution order is the caller's choice | S-PAR |
| Returning results | All `tool_result` blocks go back in **one** user message with no text before them, otherwise parallelism degrades | S-PAR |
| Disabling parallel calls | `disable_parallel_tool_use: true` **inside the `tool_choice` object** (not a top-level parameter). With `auto`: at most one tool call per response (plain text still possible). With `any`/`tool`: exactly one; unusable on Opus 5.5 / Sonnet 5.5 / Fable 5.2 because those modes are rejected. Changing `tool_choice` invalidates the message cache | S-PAR, S-TOOLS |
| `is_error` on `tool_result` | Used to report a failed tool. **UNVERIFIED on an official page this session** (handle-tool-calls page not fetched; taken from the bundled `claude-api` reference) | claude-api skill |
| Structured outputs and citations / prefill | Citations incompatible with `output_config.format`; assistant prefill returns 400 on current models. **UNVERIFIED on an official page** (the relevant part of S-STRUCT was truncated in the fetch); stated in the bundled reference | claude-api skill |
| Tool-input parsing | Always parse tool `input` as JSON; do not match serialised strings. **UNVERIFIED on an official page** | claude-api skill |

## 4. Stop reasons and handling

Values documented on S-STOP: `end_turn`, `max_tokens`, `stop_sequence`, `tool_use`, `pause_turn`, `refusal`, `model_context_window_exceeded`. Always read `stop_reason` before touching `content`.

| `stop_reason` | Meaning (official) | Recommended SENTINEL handling (our design, to be implemented in P2-04) |
|---|---|---|
| `end_turn` | Finished naturally | Normal. If a turn right after `tool_result` blocks returns an empty `end_turn` (2 to 3 tokens, no content), do not resend unchanged and do not add text after `tool_result` blocks; use one bounded re-prompt (counts toward the "≤ 2 re-prompts" in 03 §5) |
| `tool_use` | Model is calling a tool | Run each call through ToolGate; return all results in one user message |
| `max_tokens` | Hit the `max_tokens` limit | Treat output as truncated and untrusted; if the last block is an incomplete `tool_use`, never execute it. Retry once with a higher limit only if budget allows, else count as a failed turn. Thinking counts toward `max_tokens` even when not returned |
| `stop_sequence` | One of our `stop_sequences` fired | We do not plan to use them |
| `pause_turn` | A server-tool loop hit its iteration limit | Only occurs with server tools, which SENTINEL does not use; treat as an unexpected state, log, ESCALATE |
| `refusal` | Classifier declined; HTTP **200**, not an error | Read `stop_details.category`; discard any partial output (also mid-stream); see refusal rules below |
| `model_context_window_exceeded` | Response filled the context window | Treat as truncated and never execute it; the attempt ends; the next attempt starts fresh if one remains, otherwise BUDGET_EXHAUSTED (03 §5) |

Refusal facts (S-REFUSE, S-STOP)
- Applies to Fable 5.2, Opus 5.5, Sonnet 5.5 and Haiku 5.5 among others. `stop_details` is `null` for every other stop reason. Categories: `cyber`, `bio`, `frontier_llm`, `reasoning_extraction`, `general_harms`; `category` and `explanation` can be `null`.
- Billing: a refusal before any output is **billed** for `bio`, `frontier_llm` and `reasoning_extraction`, **not billed** for `cyber`, `general_harms` or a null category (always counts against rate limits, `usage` is still reported). A mid-stream refusal bills the input plus output already streamed. When fallback is used, the refusal that triggered it is also billed if mid-stream or in a billed category.
- Server-side fallback: beta header `server-side-fallback-2026-07-01` plus `fallbacks` set to `"default"` (or up to three named models). Not supported on the Batch API. **Haiku 5.5 has no server-side fallback** (with `"default"` the refusal stands; a model list returns 400) and no fallback credit; use client-side fallback (SDK middleware or a manual retry). Whether the `fallbacks` parameter is accepted when the primary is Sonnet 5.5 or Opus 5.5 is documented ("supported"), but the exact list of allowed fallback models per primary is **UNVERIFIED** (not fetched).
- A `reasoning_extraction` refusal must not be retried on another model; change the prompt.
- Benign security work can trigger `cyber`. SENTINEL fixes bugs in code and runs a security reviewer, so this is a live risk (see §9).

## 5. Errors and retries

HTTP errors (S-ERR). Error bodies are JSON with top-level `type: error`, an `error` object (`type`, `message`, optional `details.error_code`) and a `request_id`.

| HTTP | `error.type` | Meaning | Retry? (documented basis) |
|---|---|---|---|
| 400 | `invalid_request_error` | Bad request. Also used for other unlisted 4xx. **Also returned when usage reaches a spend limit you set in the Console** (message starts "You have reached your specified API usage limits", or "...workspace API usage limits") | No. Never retry; budget-limit case must map to a budget stop, see §9 |
| 401 | `authentication_error` | Bad, revoked or expired key (expired keys return 401) | No |
| 402 | `billing_error` | Billing or payment problem | No (not in the SDK table; catch the generic status error and compare the status) |
| 403 | `permission_error` | Key lacks permission | No |
| 404 | `not_found_error` | Unknown resource (also a wrong workspace id) | No |
| 409 | `conflict_error` | Conflicting state; "resolve the conflict, then retry" | SDK retries it by default |
| 413 | `request_too_large` | Over 128 MB (Messages and Token Counting), 256 MB (Batch), 500 MB (Files); the first-party API returns it from Cloudflare | No (shrink the request) |
| 429 | `rate_limit_error` | Rate limit, **ramp limit** (`error_code` `ramp_limit_exceeded`) or **tier monthly spend cap** (`error_code` `enforced_spend_limit_reached`) | Rate and ramp limits: yes, honour `retry-after`. The spend-cap 429 has **no** `retry-after` and fails until the month rolls over: do not retry |
| 500 | `api_error` | Internal error | Yes if `x-should-retry` is not `false` |
| 504 | `timeout_error` | Timed out in processing (the type can also arrive with other statuses such as 500) | Yes, bounded; for long requests use streaming |
| 529 | `overloaded_error` | API temporarily overloaded across all users | Yes, bounded backoff |

Headers and identifiers
| Item | Fact | Source |
|---|---|---|
| `retry-after` | Seconds to wait; "Not every 429 carries it" and the spend-cap 429 never does | S-RATE |
| `x-should-retry` | `true`/`false`; if present the SDK follows it instead of the status | S-ERR, S-PY |
| Rate-limit headers | `anthropic-ratelimit-{requests,tokens,input-tokens,output-tokens}-{limit,remaining,reset}` (reset is RFC 3339; token counts rounded to nearest thousand). `anthropic-ratelimit-tokens-*` shows the most restrictive limit in force. `anthropic-priority-*` only for Priority Tier | S-RATE |
| Workspace of a request | Response header `anthropic-workspace-id` | S-RATE, S-WS |
| Request ID | Field `request_id` in every error body; response header `request-id`; the Python SDK exposes `_request_id` on every response object (public despite the underscore) and `request_id` on API errors. Log it on every call and every error | S-ERR, S-PY, S-HANDLE |
| Mid-stream errors | After a stream starts the status is already 200; errors arrive as SSE error events and the SDK **does not retry** them. They surface as `APIStatusError` with the `error.type` to inspect; a dropped connection mid-stream may surface only as a transport error (`httpx2.TransportError`) | S-ERR, S-HANDLE |

Official Python SDK behaviour (S-PY, S-ERR)
| Setting | Default | Override |
|---|---|---|
| Retries | 2 retries (3 attempts total). Retries connection errors, timeouts, 408, 409, 429 and every status ≥ 500, unless `x-should-retry` says otherwise | `max_retries` on the client (0 disables) or per request via `with_options` |
| Backoff | Honours `retry-after`; otherwise exponential, 0.5 s up to 8 s | not documented as configurable |
| Timeout | **10 minutes**; a float (seconds) or an `httpx2.Timeout` object; timeouts are retried, so wall clock can reach roughly timeout × (retries + 1) | `timeout` on the client or per request via `with_options` |
| Long requests | The SDK raises `ValueError` for a non-streaming request expected to exceed about 10 minutes; passing `stream=True` or an explicit `timeout` disables that check. TCP keep-alive is set to reduce idle-drop issues | n/a |
| Min Python | 3.10 or later | n/a |
| HTTP library | The SDK sends requests with **`httpx2`** (a fork of `httpx`). `http_client` must be an `httpx2` client; passing a plain `httpx` client raises `TypeError`. Tools that patch `httpx` (OpenTelemetry's httpx instrumentation, Sentry, `respx`, `pytest-httpx`) **do not see SDK traffic** unless `httpx2.alias_httpx()` is called once at startup before anything imports `httpx` | S-PY |
| Logging | Environment variable `ANTHROPIC_LOG` set to `debug` or `info` | S-PY |

Our own retry policy in 03 §5 (at most 3 retries with jitter, respecting `retry-after`) must be the **only** retry layer; see §9.

## 6. Token counting and usage accounting

| Topic | Fact | Source |
|---|---|---|
| Endpoint | `POST /v1/messages/count_tokens`; same input shape as Messages (system, tools, images, PDFs, thinking blocks); response `{"input_tokens": N}` | S-TOKEN |
| Cost | **Free**; separate rate limit from message creation: 5,000 RPM Start, 10,000 Build, 20,000 Scale | S-TOKEN |
| Accuracy | An **estimate**; may differ slightly from the billed count; may include system-added tokens that are not billed. It does not use caching logic (a `cache_control` block in the request has no effect on the count) | S-TOKEN |
| Limits | Rejects server tools, the MCP connector, and `url`/`file` sources for images and documents (send base64) | S-TOKEN |
| Tokenizer | Counts under the tokenizer of the `model` you pass; re-count against the target model, do not reuse counts from pre-4.7 models | S-TOKEN, S-PRICE |
| Exact cost per call | Use the `usage` object of the actual response. Fields: `input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`, `cache_creation.ephemeral_5m_input_tokens` and `ephemeral_1h_input_tokens` | S-CACHE |
| Cost formula (ours) | cost = uncached input × input price + 5m writes × 1.25 × input price + 1h writes × 2 × input price + cache reads × read price + output × output price. For Haiku 5.5 pick the price tier by total input (read + creation + uncached) > 100,000 | S-PRICE |
| Thinking tokens | Effort "affects all tokens in the response, including thinking", and thinking counts toward `max_tokens` even when not returned. That thinking is **billed as output tokens** is **UNVERIFIED** (the thinking page was not fetched); budget as if it is, and check that `output_tokens` in `usage` includes it during Phase 3 | S-EFFORT |
| Server-side fallback accounting | Responses carry the answering `model` and `usage.iterations` entries (a `fallback_message` entry marks the handoff); sum all iterations when costing | S-REFUSE |
| Reconciliation | Console Usage page plus the Usage and Cost Analytics API (needs an admin-level credential). Details of that API were **not fetched**; UNVERIFIED | S-WS (mention only) |

## 7. Spend controls and key handling (supports team action H2)

| Topic | Fact | Source |
|---|---|---|
| Where | Console, Spend limits page (`platform.claude.com/settings/spend-limits`): **Monthly spend limit** for the organization; per-workspace limits under "Workspace limits" on the same page | S-RATE, S-WS |
| Ceiling | A limit you set cannot exceed your tier's monthly cap: Start $500, Build $1,000, Scale $200,000; Custom tier has none | S-RATE |
| Behaviour when reached | Requests are refused with **HTTP 400 `invalid_request_error`**, message beginning "You have reached your specified API usage limits" (workspace variant: "...specified workspace API usage limits"), stating when access resumes. Raising or removing the limit restores access. So it is an enforced stop, not only an alert | S-RATE |
| Tier cap behaviour | At the tier cap, requests return 429 `rate_limit_error` with `error_code` `enforced_spend_limit_reached` and no `retry-after`, until 00:00 UTC on the first of the next month | S-RATE |
| Period | The limit is **monthly** (calendar month). The tier-cap reset moment is documented as 00:00 UTC on the 1st. That the self-set limit resets at the same moment is **UNVERIFIED** | S-RATE |
| Precision | Whether enforcement is exact or can overshoot by in-flight or lagging usage is **UNVERIFIED** (the docs do not say). Do not rely on the console limit as the only guard | — |
| Evaluation tier | New organizations may start in an Evaluation tier with limits below the standard ones; its monthly cap and token limits are **UNVERIFIED** (not given on the fetched page) | S-RATE |
| Workspace caveat | A spend limit on the **Default Workspace** might not count or stop some usage (Console playground, Managed Agents sessions, Claude Code or Desktop signed in with a Console account); the **organization** spend limit covers all of it. Workspace limits cannot raise org limits | S-WS |
| Email alerts | If Anthropic bills the org directly, email notifications can be set for a chosen spend amount (workspace spend page) | S-WS |
| Workspaces | Up to 1,000 per organization; ids start `wrkspc_`; keys can be scoped to one workspace, which then needs no workspace header; an unscoped key needs the `anthropic-workspace-id` request header (400 otherwise) | S-AUTH, S-WS |
| Key types | Personal key (acts as you), service-account key, workspace key (legacy, "prefer identity-backed keys"). Pick a workspace-scoped key for the runtime | S-AUTH |
| Expiration | Chosen at creation, cannot be changed: presets 3 hours, 1 day, 7 days, 30 days, custom, or Never (unavailable if org policy sets a maximum). Expired keys return 401 | S-AUTH |
| Best practice (official) | Store keys in a secrets manager; rotate periodically; disable (reversible) or delete (permanent) any key you suspect leaked; set an expiration; optionally turn on IP allowlisting; never put a key in browser code; use python-dotenv with an uncommitted `.env` | S-AUTH, S-PY |
| Header | SDK 2.0 line sends the key as `Authorization: Bearer`; `x-api-key` remains accepted as legacy | S-AUTH, S-MIG |
| Rate limits (Start tier, per model) | Haiku 5.5, Sonnet 5.5, Opus 5.5 each: 4,000 RPM, 2,000,000 ITPM, 400,000 OTPM. Build: 10,000 / 5M / 1M. Token bucket, so short bursts can trip limits; a **ramp limit** can 429 a sudden usage jump (`ramp_limit_exceeded`) even under the limits, so start concurrency low | S-RATE |

Suggested H2 setup (derived from the facts above, to be confirmed by the human): one organization-level monthly limit **and** a dedicated workspace for SENTINEL with its own limit; a workspace-scoped key with an expiration that covers the event; key stored only in the gitignored `.env`; reset the limit on 2026-12-01 because it is monthly (see §9).

## 8. ESTIMATE: cost of one scenario run and runs per $150

> **D19 (2026-11-27):** the total is now a hard cap of $120 (€150 including tax; 14 L194). The "Runs inside $120" column below is the one that applies; the last column no longer does.

**This section is an ESTIMATE built from planning assumptions, not a measurement. Phase 5 measurements replace it.** Prices from §1 (retrieved 2026-11-25). All token counts include thinking tokens (see the §6 caveat).

Assumptions (mostly inherited from 03 §7 so the numbers are comparable)

| Call | Assumption |
|---|---|
| Fixer/reproducer loop | 20 model turns per run; average 25,000 prompt tokens per turn (500,000 prompt tokens per run); 80 % of prompt tokens are cache reads, 20 % are new tokens; 16,000 output tokens per run in total; effort `medium`; 5-minute cache |
| New-token pricing, base case | the 20 % new tokens are billed as plain input (this reproduces the 03 §7 figures) |
| New-token pricing, write case | the 20 % new tokens are billed as 5-minute cache writes (1.25x), which is what automatic caching actually does on a growing history; this is the more realistic upper case |
| Triage (Haiku 5.5, low effort) | 1 call, 3,000 input, 1,000 output including thinking |
| Security review (Opus 5.5, no tools) | 1 call, 12,000 input, 2,000 output |
| Reporter (Sonnet 5.5, low effort) | 1 call, 8,000 input, 1,500 output |
| Retry on Opus (D5 option) | 30 % of Sonnet runs retry the fixer loop on Opus with a cold cache (full Opus fixer cost again) |
| Pessimistic case | 40 turns × 40,000 prompt tokens, 50 % cache hit, 30,000 output tokens, new tokens billed as plain input |

Computation for the fixer loop (tokens in millions; prices in dollars per million)

| Case | Cache reads | New input | Output | Loop total |
|---|---|---|---|---|
| Opus 5.5, base | 0.40M × 0.20 = $0.080 | 0.10M × 4 = $0.400 | 0.016M × 20 = $0.320 | **$0.80** |
| Opus 5.5, write case | $0.080 | 0.10M × 5 = $0.500 | $0.320 | **$0.90** |
| Sonnet 5.5, base | 0.40M × 0.10 = $0.040 | 0.10M × 2 = $0.200 | 0.016M × 10 = $0.160 | **$0.40** |
| Sonnet 5.5, write case | $0.040 | 0.10M × 2.5 = $0.250 | $0.160 | **$0.45** |
| Opus 5.5, pessimistic | 0.8M × 0.20 = $0.160 | 0.8M × 4 = $3.200 | 0.030M × 20 = $0.600 | **$3.96** |
| Sonnet 5.5, pessimistic | 0.8M × 0.10 = $0.080 | 0.8M × 2 = $1.600 | 0.030M × 10 = $0.300 | **$1.98** |

Other calls per run: triage = 3,000 × $0.10/M + 1,000 × $0.50/M ≈ **$0.0008** (03 uses $0.002; same order); security review = 12,000 × $4/M + 2,000 × $20/M = **$0.088**; reporter = 8,000 × $2/M + 1,500 × $10/M = **$0.031**. Fixed extras per run ≈ $0.12. **Note (P1-07):** after D12 and T-09 the P0 call mix changes: no model reporter call (templates) and two V6 calls (V6a, V6b). The figures above use the old mix; re-estimate from measured Phase 3 runs.

Per-run totals and runs that fit

Budget rule: **usable budget = $150 × 0.80 = $120** (20 % safety margin for retries, refused-but-billed calls, development of the client itself, price drift, estimate error).

| Scenario | Per-run cost | Runs inside $120 | Runs if the whole $150 were spent |
|---|---|---|---|
| Opus 5.5 everywhere, base | $0.80 + $0.12 = **$0.92** | 130 | 163 |
| Opus 5.5 everywhere, write case | $0.90 + $0.12 = **$1.02** | 117 | 147 |
| Sonnet 5.5 fixer, base | $0.40 + $0.12 = **$0.52** | 230 | 288 |
| Sonnet 5.5 fixer, write case | $0.45 + $0.12 = **$0.57** | 210 | 263 |
| Sonnet first, Opus on retry (30 %), base | $0.52 + 0.3 × $0.80 = **$0.76** | 157 | 197 |
| Sonnet first, Opus on retry (30 %), write case | $0.57 + 0.3 × $0.90 = **$0.84** | 142 | 178 |
| Opus 5.5 pessimistic | $3.96 + $0.12 = **$4.08** | 29 | 36 |
| Sonnet 5.5 pessimistic | $1.98 + $0.12 = **$2.10** | 57 | 71 |

Reading the table
- The plan in 03 §7 (recounted in P1-07W) needs roughly 60 development runs + ≈ 70 Phase 5 measurement runs + 6 other live runs (P5-02 × 3, ADV-09 × 3), plus the Trap Pack and demo takes: about 136 runs plus extras. Opus everywhere at the write-case cost ($1.02) is about $139 for 136 runs, so it **does not fit inside the $120 usable budget** even before the Trap Pack. Sonnet first with Opus on 30 % of runs (write case, $0.84) is about $114: inside the budget, with little margin. A Sonnet fixer alone (write case, $0.57) is about $78. The 10 kill drills are partial runs, so these totals are on the high side. This supports keeping D5's "decided by Phase 5 measurement" and measuring cost per run early (P2-04 must log exact `usage` per call).
- In the pessimistic case both models exceed or sit at the proposed **$2 per-run cap** in 03 §7: the cap would stop those runs (BUDGET_EXHAUSTED). That is the cap doing its job, but it means the cap must be tuned together with the turn limits (reproduce ≤ 12, fix ≤ 20 turns).
- The 80 % cache-hit assumption dominates the result. At 0 % cache hits the Opus base loop would cost 0.5M × $4 + $0.32 = $2.32; verifying cache hits in the first Phase 2 smoke test is the highest-value check.
- Using the 1-hour TTL (2x write) is only worth it for a long shared prefix reused across runs more than 2 times beyond a 5-minute gap; likely irrelevant for per-run histories.

## 9. Conflicts with our docs

| # | Our docs say | Verified fact | Impact and suggested change |
|---|---|---|---|
| C1 | 00 H2 and 11 H2: "hard monthly spend limit ($150)"; 03 §7: "a hard $150 limit in the Anthropic console"; 04 TH-17: "hard limit in the Anthropic console" | The Console limit is a **monthly** limit that returns **HTTP 400** when reached; enforcement precision is not documented; the limit resets monthly. The event spans 2026-11-27 to at least 2026-12-07 (Near Miss window), so a single $150 limit does **not** cap the whole event at $150: it can allow up to $150 in November and another $150 after the reset | Reword to "monthly limit; re-set the limit for December to the remaining event budget on 2026-12-01"; keep the in-code POL-16 budget as the primary guard (console limit is the backstop); also set an email alert threshold if billing is direct |
| C2 | 03 §5 retry policy: "exponential backoff with jitter, at most 3 retries, respecting `retry-after`" (our layer) | The Anthropic SDK already retries 408, 409, 429 and ≥ 500 twice by default; stacking both gives up to 3 × 4 = 12 attempts, hides retries from our ledger and budget, and each retry of a timeout can take up to 10 minutes | P2-04 must set the SDK's `max_retries` to 0 and own the single retry layer (every attempt logged as `retry.scheduled`, every attempt's usage costed) |
| C3 | 03 §5: "Transient: 429, 5xx, timeouts, connection resets"; "Permanent: 400, 401, 403, 404" | Two 429 variants are **not** transient: tier spend cap (`enforced_spend_limit_reached`, no `retry-after`). Conversely a **400** is also what a self-set Console spend limit returns. 402 `billing_error` and 413 are also permanent. 504 and 529 are transient. A 429 `ramp_limit_exceeded` needs reduced concurrency, not just waiting | Add to the table: spend-cap 429 and Console-limit 400 → stop the run as BUDGET_EXHAUSTED (global stop, not retry); distinguish by `error.details.error_code` where present; the message prefix is the only signal for the Console-limit 400 (no code documented) |
| C4 | 03 §13 tech stack: "HTTP client: httpx", tests with `respx` | The Anthropic Python SDK uses **`httpx2`**; a plain `httpx` client passed as `http_client` raises `TypeError`, and `respx` / `pytest-httpx` / OTel httpx instrumentation do not see SDK traffic unless `httpx2.alias_httpx()` runs first. 03 also says the SDK has typed errors, which is correct | For LLM tests use the scripted model (already planned in P2-04) or `httpx2`-compatible mocking; keep `httpx` for our own HTTP code (GitHub client) only; do not share a client object between the two |
| C5 | 03 §7 per-run: "security review ≈ $0.05"; triage ≈ $0.002 | With 12K input and 2K output on Opus 5.5 the review is about $0.09 (≈ $0.05 needs roughly 8K in and 1K out); triage is about $0.001 | Minor; refresh after Phase 3 measurement |
| C6 | 03 §7 "Prices" omit Haiku 5.5 cache and the long-prompt tier | Haiku 5.5: cache read $0.01, 5m write $0.125; prompts over 100K tokens cost $0.50 / $2.50 | Triage prompts are small, so no practical change; cost accounting code must select the tier by total input |
| C7 | 03 §7 / 04 TH-16: "refusal → fallback model → ESCALATED"; "server-side fallbacks" | **Haiku 5.5 has no server-side fallback and no fallback credit** (triage and the P1 injection classifier run on Haiku). Server-side fallback is beta (header `server-side-fallback-2026-07-01`) and unavailable on the Batch API. Some refusals are billed even before output (`bio`, `frontier_llm`, `reasoning_extraction`); `reasoning_extraction` must not be retried on another model | P2-04: client-side fallback path for Haiku (e.g. fall back to Sonnet 5.5, and design the triage schema so a refusal still ends in ESCALATED); count refused calls in the cost ledger |
| C8 | 09 triage schema field `rationale` (in `security_weakening_requested`) and the planned `finish_state` tool | A parameter that asks for "reasoning" can trigger a `reasoning_extraction` refusal; the docs advise asking for a short explanation or evidence | Name such fields `explanation` / `evidence`, keep them short, never ask the model to "explain your reasoning" in tool schemas |
| C9 | 03 §7: "Forced `tool_choice` returns 400 on Opus 5.5 and Sonnet 5.5" | Verified; and also on Fable 5.2. **Haiku 5.5 does accept forced tool choice** (a forced call skips thinking) | No conflict. Option: triage may use structured outputs (as planned) rather than a forced tool |
| C10 | 03 §7: "Opus 5.5 defaults to `medium`, so effort is always set explicitly" | Verified; also Haiku 5.5 defaults to `medium` and Sonnet 5.5 to `high`. **Thinking cannot be disabled on Opus 5.5 or Sonnet 5.5** (Sonnet: use `between_tools` instead; the effort page states the 400 only for Opus 5.5, the API errors page states it for Sonnet 5.5, per check P1-07b); on Haiku 5.5 it is on by default and billed through output tokens | Triage on Haiku at `low` effort is allowed; thinking tokens must be inside the per-call `max_tokens` and cost model |
| C11 | Not in our docs: determinism by temperature | API version `2026-10-21` (SDK 2.0.0 and later send it) returns **400 for any `temperature`, `top_p` or `top_k`**, even at default values; current 5.5 models already require defaults | Do not add sampling parameters to the LLM client; 05/08 rely on repeated runs for flakiness: n = 2 per scenario (D12, RK-19) |
| C12 | 03 §5 and 09: per-state turn limits and a 120 s `run_tests` timeout, but no wall-clock limit for a model call | SDK default timeout is 10 minutes; a non-streaming request expected to exceed about 10 minutes raises `ValueError`; mid-stream errors are not retried by the SDK; long outputs (high effort, large `max_tokens`) should stream | Make an explicit per-call timeout in `sentinel.toml`; stream when `max_tokens` is large; the kill switch should be able to cancel an in-flight streamed request |
| C13 | 03 §13 "Python ≥ 3.11" | SDK needs Python ≥ 3.10 | No conflict |
| C14 | 03 §7 safety posture: no mention of workspace and key scoping | Default Workspace spend limits may not count some usage; unscoped keys need `anthropic-workspace-id` | Put SENTINEL in its own workspace, use a workspace-scoped key (see §7) |
| C15 | 04 / README may quote the benign-security use case | The `cyber` classifier can fire on benign security work, including by Haiku 5.5, Sonnet 5.5, Opus 5.5 | Risk, not conflict: expect some false-positive refusals in the security reviewer and on security-themed bugs; log category; add to the risk register |

## 10. UNVERIFIED items (collected)

1. Whether thinking tokens are billed as output tokens and included in `usage.output_tokens` (thinking page not fetched; effort page only says effort affects all output tokens and thinking counts toward `max_tokens`).
2. Whether a prompt cache is scoped per model (the bundled `claude-api` reference says so; no fetched official page confirmed it).
3. Whether the Console monthly spend limit resets at 00:00 UTC on the 1st like the tier cap does, and whether enforcement can overshoot.
4. Evaluation-tier limits and spend cap for a brand-new organization.
5. Which models may be named as fallbacks for each primary model in `fallbacks`.
6. `is_error` semantics on `tool_result`, tool-input JSON-parsing advice, structured-outputs incompatibility with citations, assistant-prefill removal (stated only by the bundled `claude-api` reference; the relevant official page sections were not read).
7. Priority Tier exclusion for the 5.5 models (bundled reference only; irrelevant to us).
8. Unstable JSON key ordering as a cache breaker in Python (the docs name Swift and Go).
9. Usage and Cost Analytics API details (needs admin credential); not fetched.
10. Backoff parameters are configurable in the SDK (docs state 0.5 to 8 s but give no override).
11. The exact set of statuses for which `x-should-retry` is sent by the server.

## Changes in P1-07 (2026-11-25)
| Item | Change |
|---|---|
| P1-07b | All 12 key facts re-checked against the cited official pages: 12 MATCH ([check](../reviews/P1-07b_api_facts_check.md)). C10 now notes where the Sonnet 5.5 thinking rule is stated. |
| P1-07W consistency fixes | C-16 (§4 `model_context_window_exceeded` → BUDGET_EXHAUSTED, as 03 §5), C-19 (§8 run count 136 and totals; §9 C11 n = 2) |
