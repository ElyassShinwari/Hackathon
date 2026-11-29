The second held-out set (decision L281): three fixable bug scenarios that nobody who built or tuned SENTINEL had seen before they were measured.

- Written on 2026-11-29, 20:01 to 20:09 UTC, by a fresh agent in a folder outside the repository. It was given only the fixture library and one line per existing scenario, and was told not to read anything else. Its tool log names no path of the repository.
- The hash list (`SHA256SUMS`, also `docs/verification/P5-01_heldout2_SHA256SUMS.txt`) was committed and pushed at 20:09:45 UTC, before the first run at 20:10:12 UTC. The lead read no scenario file before the runs.
- Measured once: six live runs on the frozen configuration (commit `a4aeba6`), two per scenario. Results: `docs/results/PHASE5_RESULTS.md` section 4. These runs are never repeated, and nothing was tuned afterwards.
- The folder names S17 to S19 are those the frozen settings register. The first held-out set, sealed on 2026-11-28 with the hash list one folder up, never reached the lead's host and was not measured.
- Check a scenario in the sandbox: `uv run python scripts/heldout_sandbox_check.py S17 S18 S19 --scenarios-dir fixtures/heldout/second_set`.
