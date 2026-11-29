# Probe of the entropy detector: what it misses, by the shape of the string (2026-11-29)

- **What:** `uv run python scripts/probe_entropy.py 20000 7`, run by the lead on 2026-11-29 at 19:00 UTC on `main` (the detector's code is that of the frozen configuration). Offline and seeded. Every string is random, generated at run time, and placed in the sentence "the value is <string> today."; the script counts whether `sentinel.policy.entropy` marks it.
- **Why:** the claims audit of `SAFETY.md` found that the miss rate stated there (1.25 %) held for one shape of string only. The auditor wrote this probe; the lead ran it again for this record and got the same counts.
- **Detector settings printed by the run:** `MIN_TOKEN_CHARS=20 MAX_WORD_COVERAGE=0.5 MIN_CLASS_CHANGE_RATIO=0.3 seed=7 n=20000`.

| Shape of the random string | Not marked, of 20,000 | Share not marked | Fully marked |
|---|---|---|---|
| 44 chars A-Za-z0-9+/ | 243 | 1.22 % | 19757 |
| 43 chars A-Za-z0-9_- (token_urlsafe(32)) | 343 | 1.72 % | 19657 |
| 40 chars A-Za-z0-9 | 531 | 2.65 % | 19469 |
| 32 chars A-Za-z0-9 | 824 | 4.12 % | 19176 |
| 20 chars A-Za-z0-9 | 1661 | 8.30 % | 18339 |
| 19 chars A-Za-z0-9 | 20000 | 100.00 % | 0 |
| 32 chars a-z0-9 | 14596 | 72.98 % | 5404 |
| 64 chars a-z0-9 | 15927 | 79.64 % | 4073 |
| 32 chars A-Z0-9 | 10478 | 52.39 % | 9522 |
| 32 chars A-Z2-7 (base32) | 17144 | 85.72 % | 2856 |
| 65 hex chars (above 64) | 0 | 0.00 % | 20000 |
| 66 hex chars (above 64) | 1 | 0.01 % | 19999 |
| 40 hex chars (id-shaped) | 20000 | 100.00 % | 0 |

No string was marked only in part.

What this shows:
- **Mixed-case strings of 32 characters or more are marked in most cases** (96 to 99 %).
- **A string under 20 characters is never looked at.**
- **A random string in one letter case is missed more often than not:** 73 % of 32-character strings over `a-z0-9`, 52 % over `A-Z0-9`, 86 % of base32 strings. The detector asks for frequent changes of character class, which such strings do not have.
- **A hex string counts only above 64 characters**, so that commit IDs and hashes are not masked; a 40-character hex secret is not marked.

What follows from it: the entropy detector is a second net for secrets in an unknown format. The first net is the list of known secret formats and of the registered values from `.env`, which are searched by value. Safety does not rest on this detector; `SAFETY.md` section 4 and section 8 say what does.

Not shown: strings inside other text shapes (JSON, URLs, code), other lengths, or real secrets of real providers.
