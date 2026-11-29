# P6-01 pre-review: the DRAFT README followed literally on a machine without Docker

> **By Person 2's session, 2026-11-29 07:50 UTC, on a fresh clone of `origin/main` `37e0eb4`.**
> - Machine: Linux, CPython 3.12.14 (has `os.memfd_create`), `uv`, `git` 2.53.0; **no Docker, no API key**. This is the judge path "without Docker or without a key", not a full cold start (P6-03 needs Docker).
> - Every result below is a command that was run, with its observed output. Nothing was run live; no model was called.
> - For Person 1 (README owner until P6-01's final pass) and P6-02 (claims audit). Suggested edits only; `README.md` is not changed here.

## Findings

| ID | README text (section) | Observed on `37e0eb4` | Suggested edit |
|---|---|---|---|
| R1 | Requirements: "today the messages do not say 'start Docker'. `doctor` … its reason is `image build failed (ImageBuildError: ...)`, because it tries the image build before it checks the daemon … A clearer message is planned." | `doctor` prints `sandbox level: none: live runs refuse, POL-23 (reason: Docker daemon not reachable: start Docker (or let this user use its socket), then run doctor again)` and ends `doctor: blocked: API key missing; sandbox level none`, exit 3 (P5-06e) | Replace with the current line; drop "a clearer message is planned" |
| R2 | Requirements: "`ingest` says `startup reaping failed: ReapUnconfirmed`." | `ingest … --repo roombook-s02 --profile judge` prints `refused: the startup reconciliation did not complete (no working Docker sandbox: the Docker daemon did not answer; start Docker (or let this user use its socket), then try again (startup reaping failed: ReapUnconfirmed)); nothing was started`, exit 3 | Say that `ingest` names the Docker cause |
| R3 | Commands: "Long error messages are cut … the code fix is planned. The `drill kill` refusal without a key or Docker is cut this way today." | `drill kill` without a key prints its full refusal (`refused: no model key. … the scripted kill coverage is in the pytest K-tests.`), exit 3, not cut | Drop the "cut today" sentence, or narrow it to what is still cut |
| R4 | With no key: "Run it from a checkout in a short path: … two unit tests fail when the temporary path is long." | The full suite from a checkout at a 157-character path gave 10440 passed, 0 failed, 82 skipped, 13 deselected, 20 xfailed in 1176 s (no Docker). The temporary directory was the short `/tmp`, so **the README's long-temporary-path case was not tested** | The sentence mixes "checkout in a short path" with "temporary path is long". Say which one matters, and re-check it after P5-06e (long paths are now shortened) |
| R5 | With no key: "collected 10,504 of 10,517 tests (13 deselected)" and "1,173 to 1,203 s measured, with Docker" | 10555 collected, 13 deselected; 1176 s without Docker | Refresh the counts at the final pass, or say "about 10,500" |
| R6 | With no key: "`sentinel demo` itself has no scripted mode: without a key it refuses" | True, and its refusal itself recommends `sentinel demo --replay <trace>`. `demo --replay traces/live/01M8JQHYHM1JKHT7TH1Q0Y4DKD.jsonl` exits 0 and labels itself `REPLAY (demo): … no model was called and no new run happened` | Mention `demo --replay` next to `replay --no-key` (judges see it in the refusal anyway) |
| R7 | Quickstart: "copy `.env.example` to `.env` … put your key on the `ANTHROPIC_API_KEY=` line" | With no `.env`, `doctor` creates one itself (mode 0600) with only the generated audit key and dashboard token. A judge who ran `doctor` first then has a `.env` without the `ANTHROPIC_API_KEY=` line from the template | Say "add a line `ANTHROPIC_API_KEY=…` to `.env`" (works in both cases), or run `cp .env.example .env` before `doctor` in the Quickstart |

## Claims that held

| Claim | Observed |
|---|---|
| `uv sync`, then `doctor` exit 3 with "API key missing" without a key | Yes. Clone 4 s and `uv sync` 3 s with a warm `uv` cache, so this is no cold-start timing |
| `doctor` generates `SENTINEL_AUDIT_KEY`, `SENTINEL_DASHBOARD_TOKEN` and the instance ID, prints no value, and checks `.env` is untracked and ignored | Yes (`generated`, `created`, `env file: untracked and ignored (.env)`); `git status` stays clean |
| `replay --no-key traces/live/01M8JQHYHM1JKHT7TH1Q0Y4DKD.jsonl`: labelled REPLAY, rc 0, "CHAIN NOT CHECKED: structure intact, HMAC not checked" | Yes: 304 of 304 events, provenance LIVE, ends `trace closed at FIXED` |
| `01M8JQNYZR1N5M5R8A34T33VA2` was stopped by the kill (CANCELLED) | Yes: `run.outcome … run CANCELLED by the kill switch (ST-12)`, a kill report, `trace closed at CANCELLED`; rc 0 |
| `drill kill` and `demo` refuse without a key | Yes, exit 3 each, with a next step named |
| No Docker: live runs refuse, safe, exit 3 | Yes (`ingest` "nothing was started") |
| The GitHub-mode `os.memfd_create` requirement | Present on this CPython 3.12.14 build |

## Not checked here

- Anything that needs Docker or a key: the image build, a live run, the event page during a run, `trap run`, `drill kill` live, the cold-start time (P6-03).
- GitHub mode (`serve --github`): H3 is not done.
