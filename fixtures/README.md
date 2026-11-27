Fixtures (test inputs; no licence headers inside this folder).

- `roombook/`: the clean base library with its tests and `ruff.toml`. Frozen after P2-20 is sealed: a change needs the lead's agreement, because the held-out scenarios and their hash list are written against it.
- `scenarios/<ID>/`: one folder per scenario (bug patch, report, `scenario.json`, `reference/`). The reference files use non-`.py` suffixes so they are never collected or linted.
- Seed a scenario source repository with `python scripts/seed_fixtures.py` (see its `--help`).
