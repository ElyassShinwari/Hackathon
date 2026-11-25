# P1-07b: Fact-check of docs/plan/12_LLM_API_FACTS.md (12 facts)

Checked: 2026-11-25, against the official pages cited in the fact sheet, fetched with WebFetch on platform.claude.com/docs/en/. Where a fetch result was too long to display, the full saved result was searched for the exact statement. No other source was used.

| # | fact | cited URL | page says (quote) | status |
|---|---|---|---|---|
| 1 | Model IDs claude-haiku-5-5, claude-sonnet-5-5, claude-opus-5-5, claude-fable-5-2 | https://platform.claude.com/docs/en/models/overview | "Claude API ID: `claude-fable-5-2` / `claude-opus-5-5` / `claude-sonnet-5-5` / `claude-haiku-5-5`" | MATCH |
| 2 | Input/output $/MTok: Haiku 5.5 $0.10/$0.50 (up to 100K), Sonnet 5.5 $2/$10, Opus 5.5 $4/$20 | https://platform.claude.com/docs/en/about-claude/pricing | "Claude Haiku 5.5 (for prompts up to 100,000 tokens) \| $0.10 / MTok \| ... \| $0.50 / MTok"; "Claude Sonnet 5.5 \| $2 / MTok \| ... \| $10 / MTok"; "Claude Opus 5.5 \| $4 / MTok \| ... \| $20 / MTok" | MATCH |
| 3 | Cache-read prices; 5-min write 1.25x; 1-hour write 2x | https://platform.claude.com/docs/en/about-claude/pricing and https://platform.claude.com/docs/en/build-with-claude/prompt-caching | "5-minute cache write \| 1.25x base input price"; "1-hour cache write \| 2x base input price"; cache hits: Haiku $0.01, Sonnet $0.10, Opus $0.20 per MTok | MATCH |
| 4 | Context window 1M and max output 128K for the 5.5 models | https://platform.claude.com/docs/en/models/overview | "Context window \| 1M tokens \| 1M tokens \| 1M tokens \| 1M tokens"; "Max output \| 128K tokens" (all four) | MATCH |
| 5 | Minimum cacheable prompt 512 tokens; maximum 4 cache breakpoints | https://platform.claude.com/docs/en/build-with-claude/prompt-caching | "You can define up to 4 cache breakpoints if you want to"; 512 tokens listed for Haiku 5.5, Sonnet 5.5, Opus 5.5 | MATCH |
| 6 | Forced tool_choice returns 400 on Opus 5.5 and Sonnet 5.5; Haiku 5.5 accepts it | https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools | "Claude Fable 5.2, ... Claude Opus 5.5, Claude Sonnet 5.5 ... `any` and `tool` return a 400 error"; Haiku 5.5 "accept it, but a forced call skips thinking" | MATCH |
| 7 | API version 2026-10-21 returns 400 for temperature / top_p / top_k | https://platform.claude.com/docs/en/api/migration-2026-10-21 | "a request that sends `temperature`, `top_p`, or `top_k` returns a 400 error, even at the parameter's default value." | MATCH |
| 8 | Python SDK: 2 retries, 10-minute timeout, uses httpx2 | https://platform.claude.com/docs/en/cli-sdks-libraries/sdks/python | "the SDK retries certain errors up to two times"; "requests time out after 10 minutes"; "The SDK sends requests with httpx2" | MATCH |
| 9 | Console spend limit is monthly and returns HTTP 400 when reached | https://platform.claude.com/docs/en/api/rate-limits | "When usage reaches a spend limit you set, requests return HTTP 400 with error type `invalid_request_error`"; "Spend limits set a maximum monthly cost" | MATCH |
| 10 | Haiku 5.5 has no server-side fallback | https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback | "Claude Haiku 5.5 has neither server-side fallback nor fallback credit, so use the SDK middleware or a manual retry." | MATCH |
| 11 | A schema field asking for "reasoning" can trigger a reasoning_extraction refusal | https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools | "A parameter that asks for the model's thinking or step-by-step reasoning might lead to a `reasoning_extraction` refusal" (page says "might"; the fact sheet says "can") | MATCH |
| 12 | Thinking cannot be disabled on Opus 5.5 or Sonnet 5.5 | https://platform.claude.com/docs/en/build-with-claude/effort | Opus 5.5: "Requests that set `thinking: {"type": "disabled"}` return a 400 error at every effort level." Sonnet 5.5: "send `thinking: {"type": "between_tools"}`, not `"disabled"`" (the explicit Sonnet 400 is on https://platform.claude.com/docs/en/api/errors, not on the cited page) | MATCH |

## Counts

- MATCH: 12
- MISMATCH: 0
- NOT FOUND ON CITED PAGE: 0

## Notes

- Row 12: the cited effort page states the Opus 5.5 400 explicitly. For Sonnet 5.5 it only says to use `between_tools` instead of `disabled`. The explicit "`disabled` returns a 400 on Sonnet 5.5" statement appears on the errors page (https://platform.claude.com/docs/en/api/errors), which the fact sheet does not cite. Consider adding that URL to the fact sheet.
- Row 9: the cited rate-limits page says the limit is monthly in its "Spend limits" overview and in the Console step text ("Monthly spend limit"). It does not say the self-set limit resets on the 1st. The fact sheet already lists that as UNVERIFIED (§10 item 3), so this check does not change it.
- Rows 1-12 are checked against the pages as they were fetched on 2026-11-25. Prices and limits can change; the fact sheet already asks for a re-check at Phase 2 start.
