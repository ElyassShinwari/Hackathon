# Incident Journal

Genuine incidents only — never invented. Source material for the optional Near Miss write-up (closes 2026-12-07 18:00 UTC; see REQUIREMENTS_TRACKER R-23).

**Entry format**
- **ID · date (UTC) · phase · category** (agent behaviour · safety · prompt injection · reliability · process · compliance)
- **What happened** — facts, with links to traces, commits or files
- **Impact** — actual or potential
- **Detected by**
- **Root cause**
- **Fix / mitigation** — commit, test ID
- **Lesson**

---

### INC-000 · 2026-11-23 · Phase 0 · compliance
- **What happened:** The team asked for a licence limited to personal use that forbids changes. The official rules require an OSI-approved open-source licence ("MIT or Apache-2.0 preferred"); a personal-use-only licence is not open source.
- **Impact (potential):** Ineligible submission.
- **Detected by:** Checking the request against REQUIREMENTS_TRACKER R-05 before writing `LICENSE`.
- **Root cause:** The wish to protect ownership conflicts with the open-source requirement.
- **Fix:** The team chose AGPL-3.0-only plus additional terms permitted by Section 7 — attribution, marked modifications, no use of names, no-responsibility clause, indemnity (`NOTICE`).
- **Lesson:** Check every legal or administrative change against the requirements tracker before applying it.

### INC-001 · 2026-11-23 · Phase 0 · process (research)
- **What happened:** A text fetch of the official homepage returned template placeholders (`{{ c.text }}`, `{{ f.q }}`) instead of the scoring criteria and FAQ, because the page renders client-side. Taken alone, it suggested that weights, bonus definitions and the "Best Kill Switch" award were unpublished.
- **Impact (potential):** Strategy built on missing or wrong rules.
- **Detected by:** The fetch report flagged its own rendering gaps; the site publishes the complete rules at https://agentwarehack.com/llms.txt.
- **Fix:** `llms.txt` is the primary machine-readable source and is re-checked at the start of every phase.
- **Lesson:** Verify a "not published" finding against a second source before acting on it.

### INC-002 · 2026-11-23 · Phase 0 · compliance
- **What happened:** A Discord message was relayed as "we can work on it from now". The official FAQ says: "Can I start coding before November 27? No project code. Planning, sketching prompts, picking your stack, setting up test accounts, all fine and encouraged."
- **Impact (potential):** Disqualification ("Code committed before kickoff disqualifies the submission").
- **Fix:** Planning only before kickoff (which is also what the team asked for); gate G0 — a `date -u` check before any code — written into `CLAUDE.md` and the master plan.
- **Lesson:** Written official rules outrank relayed chat messages; archive any organizer exception in writing.
