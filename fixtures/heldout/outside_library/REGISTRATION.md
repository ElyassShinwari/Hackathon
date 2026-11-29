# Registration of the library

- Repository ID: `inflection`
- Description: `Small pure-Python string library, a port of the Ruby on Rails inflector: plural and singular English words, CamelCase and underscore forms, URL slugs, ordinals.`
- Python package names: `inflection`
- Test command: `pytest`
- Lint command: `ruff check --no-cache .`
- Test folder: `tests`

The base copy is `library/` (inflection 0.5.1, MIT licence; see `library/UPSTREAM.md`). It has no runtime dependency; the tests need only pytest (checked with Python 3.12, pytest 9.2.0 and ruff 0.17.6).
