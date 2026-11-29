# P5-01 held-out hand-over (Person 2 → Person 1)

> **By Person 2's session, 2026-11-29.** Sources: `docs/plan/kits/P5_P6_briefs_L.md` P5-01 item 5 (reveal procedure) and order L-L21; `docs/plan/kits/P2_person2_briefs_D.md` P2-20 "P5-01 hand-over". This file holds names, hashes and steps only, never sealed content.

## What exists (P2-20, done; independently evaluated: **no**, that is P5-01)

| Item | Value |
|---|---|
| Commitment | `fixtures/heldout/SHA256SUMS`, 34 lines, file sha256 `51a1b320735383e750191405440ebd313d4bd916cc5b56c85a4017504cfdfc8c`, committed in `e855a6f` (branch `p2/P2-20`) |
| Hand-over object | `sentinel-heldout-20261129T075537Z.tar.gz`, 17,727 bytes, sha256 `40b4ef491bc7457105946cf4e65449f621f48ca5656e2369a62cd148de4df22e`. It holds `SHA256SUMS`, `base/`, `S17/`, `S18/`, `S19/` and the writer's generator tools (outside the hashed folders) |
| Where | On Ruthler's machine, outside every repository, mode 0400. The sealed original stays where it was written, read-only |

## When (L-L21)

Only after Person 1 has (1) run the tuned suite and the routing comparison and (2) frozen the shipped configuration with its hash. **Signal:** Person 1 writes on the board's P2-20 or P5-01 row: "P5-01 step 2 done, configuration `<hash>` frozen: hand over the held-out set". Before that signal, nothing is handed over, so tuning cannot see it.

## Steps

**Ruthler (a person; the archive never goes through a chat, an issue, a PR or any repository):**
1. Send the archive file to Elyass by a private file transfer the two of you already use.
2. Tell Elyass its sha256 (above) separately, for example on the board.

**Person 1's session (reveal procedure, item 5):**
1. `sha256sum <archive>`: must equal `40b4ef49…df22e`. A mismatch: stop, record `[!]`, ask Ruthler for a fresh copy.
2. Extract into a new folder outside the repository. Nobody reads a file before step 4.
3. In that folder, `sha256sum -c SHA256SUMS`; then `cmp SHA256SUMS <repository>/fixtures/heldout/SHA256SUMS`, and check with `git log` that the committed list predates the reveal. Any mismatch, missing or extra file: stop; nothing is copied or run (OQ-L6).
4. Copy `S17/`, `S18/`, `S19/` into `fixtures/heldout/` (no SPDX headers, L2). `base/` is recreated from `fixtures/roombook/` (it must hash to the 19 `base/` lines). Secret scan (POL-27), then the "held-out reveal" commit with those files **alone**. `sha256sum -c` from the repository root against the committed list must pass on the committed copy.
5. Each scenario is first checked in the real sandbox (L264: the writer used host Python 3.12). A scenario that fails there is an "invalid fixture" (L-L6), never edited.
6. Run with the frozen configuration, n = 2 each, reported only in their own table with n (05 §7).

## What Ruthler's session does at the signal

Re-checks the archive hash and `sha256sum -c` on the sealed original (counts only), records the hand-over time on the board, and opens nothing.
