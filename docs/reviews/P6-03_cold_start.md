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

## Timed again on the merged code (lead, 2026-11-29, 18:51 to 18:53 UTC)

- **Commit:** `c086336` (`main` with the four fixes merged after the freeze; configuration hash `885fd172…`). Same host, Docker 29.1.3, `uv` 0.13.10. The clone again came from the local repository path.
- **Fresh state:** a new empty `HOME` with its own cache, state and data folders, so the `uv` cache started empty; the project's sandbox image tag removed first (`docker rmi sentinel-sandbox:86090e42833dec66`). Python 3.12 was already installed on the host. This time Docker rebuilt the image layers (new image ID `sha256:ceaab38d…`); the base image `python:3.12-slim` was already on the host.
- **Key:** supplied through `SENTINEL_ENV_FILE` by the lead, never shown. Key entry by hand was not timed.

| Step (README) | Command | Time (s) | Result |
|---|---|---|---|
| clone | `git clone <repo>` | 0.2 | ok |
| install | `uv sync` | 2.5 | ok, packages downloaded into the empty cache |
| doctor | `uv run sentinel doctor` | 15.1 | `doctor: ok`, `sandbox level: docker`, image rebuilt |
| demo | `uv run sentinel demo --profile judge` | 45.8 | **FIXED**, run `01M8MAD1V9R5R279NVEY0JY447`, $0.0989, chain check verified |
| seed S02 | `uv run python scripts/seed_fixtures.py --scenario S02` | 0.1 | ok |
| live run | `uv run sentinel ingest fixtures/scenarios/S02/report.html --repo roombook-s02 --profile judge` | 45.1 | **FIXED**, run `01M8MAEECEBAP1HCB3JZMJWXHK`, $0.0503 |

- **Clone to `doctor: ok`:** 17.8 s. **Clone to a finished FIXED demo run:** 63.6 s. **The whole path, clone to the FIXED S02 run with the demo in between:** 109 s (18:51:51 to 18:53:40 UTC), excluding key entry. Target 10 minutes, limit 15: met, with the same caveats as above (local clone, base image present, one host).
- **Cost of this path:** $0.149 for the two live runs.
- **Deviations from the README:** none.
- **Afterwards** the sandbox image of the frozen configuration was loaded back from its saved file (image ID `sha256:31d4adce…`), so that the held-out set can still be measured in that image (decision L279).
- These two traces are not committed.
