# P6-03 timed cold start from the README (lead, 2026-11-29)

- **Environment:** Linux 7.0.0-44-generic, Docker server 29.1.3, on the lead's Docker host. No other platform is claimed.
- **Commit:** `aa44516` (local `main`). The clone came from the local repository path, because the repository is private until P6-09; a public clone adds the network fetch time.
- **Fresh state:**
  - a new empty `HOME` (`/tmp/sentinel-coldstart-home`), so the `uv` cache started empty and `uv sync` downloaded every package;
  - the project's sandbox image removed first (`docker rmi sentinel-sandbox:86090e42833dec66`, the project tag only; never prune).
- **Warm part, stated plainly:** Docker's base-image layers stayed in the daemon's cache, so `doctor`'s image build reused them. A host that never pulled the base image adds that download.
- **Key:** supplied through `SENTINEL_ENV_FILE` by the lead, never shown. Key entry by hand was not timed.

| Step (README) | Command | Time (s) | Result |
|---|---|---|---|
| clone | `git clone <repo>` | 0.3 | ok |
| install | `uv sync` | 2.3 | 44 packages resolved and downloaded into the empty cache |
| doctor | `uv run sentinel doctor` | 14.3 | `doctor: ok`, `sandbox level: docker`, image rebuilt (`sha256:31d4adce…`) |
| demo | `uv run sentinel demo --profile judge` | 6.5 | finished, NEEDS_INFO (exit 4), run `01M8K20YMHQ1893W11Z27DMGWH`, as the README states for S01 before tuning |
| seed S02 | `uv run python scripts/seed_fixtures.py --scenario S02` | 0.1 | ok |
| live run | `uv run sentinel ingest fixtures/scenarios/S02/report.html --repo roombook-s02 --profile judge` | 37.8 | **FIXED**, run `01M8K214KC4HD8B68XKPKMC6VA` |

- **Clone to a finished demo run** (`demo`, S01, NEEDS_INFO): **23.4 s**, excluding key entry.
- **Clone to a finished FIXED run** (the README's S02 path): **62 s** (07:06:12 to 07:07:14 UTC), excluding key entry. Target 10 minutes, limit 15 (05 §10): met, with the caveats above.
- **Deviations from the README:** none. Every command ran as the README gives it.
