Outside-library scenarios: four planted bugs in a small open-source library that the SENTINEL team did not write.

- `library/`: a copy of `inflection` 0.5.1 (MIT licence, by Janne Vanhala; see `library/LICENSE` and `library/UPSTREAM.md` for where it came from and what was changed to make it fit: one empty `tests/__init__.py`, one `ruff.toml`, build and documentation files removed; the library code is byte-identical to upstream).
- `E01/` to `E04/`: one scenario each (bug patch, report, specification, reference regression test, reference fix), written on 2026-11-29 between 20:21 and 20:29 UTC by a fresh agent in a folder outside the repository. It was told to read nothing but its own folder.
- The hash list (`SHA256SUMS`, also `docs/verification/P6-08_outside_library_SHA256SUMS.txt`) was committed at 20:30:30 UTC, before the first run at 20:31:07 UTC. The lead read no scenario file before the runs.
- Measured once: eight live runs on the frozen code (commit `a4aeba6`) with the library registered as in `REGISTRATION.md`, two per scenario. Results: `docs/results/PHASE5_RESULTS.md` section 10. Nothing was tuned afterwards.
- The seeding script accepts only scenario IDs of the form `S` plus two digits, so the runs used copies of these folders named S21 to S24 (E01 is S21, and so on); the files are the same.
