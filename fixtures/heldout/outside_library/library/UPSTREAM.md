# Upstream source of this copy

- Project: `inflection` ("A port of Ruby on Rails' inflector to Python"), by Janne Vanhala.
- Version: 0.5.1.
- Downloaded from: the Python Package Index, source distribution
  `https://files.pythonhosted.org/packages/e1/7e/691d061b7329bc8d54edbf0ec22fbfb2afe61facb681f9aaa9bff7a27d04/inflection-0.5.1.tar.gz`
  (SHA-256 `1a29730d366e996aaacffb2f1f1cb9593dc38e2ddd30c91250c6dde09ea9b417`, 15,091 bytes; the address and the hash were read from `https://pypi.org/pypi/inflection/0.5.1/json`, and the hash of the downloaded file matched).
- Licence: MIT. The upstream licence file is kept unchanged as `LICENSE`. The index metadata says `License: MIT` and carries the classifier `License :: OSI Approved :: MIT License`.
- Date of download: 2026-11-29.
- Runtime dependencies: none (the index metadata lists none; the code imports only `re` and `unicodedata`).

## What this copy holds

| File | Origin |
| --- | --- |
| `inflection/__init__.py` | upstream, unchanged (426 lines, SHA-256 `3f2dfceedae1d0ff7399c238e70da02eb0c0a658e2f649ad1abe6cec36374c3f`) |
| `inflection/py.typed` | upstream, unchanged (empty) |
| `tests/test_inflection.py` | upstream `test_inflection.py`, moved, content unchanged (431 lines, SHA-256 `f92c5085ba83c07192ca12fd024d828a734b7996226893bf9d72e649fc10200b`) |
| `tests/__init__.py` | added, empty |
| `LICENSE` | upstream, unchanged |
| `ruff.toml` | added |
| `UPSTREAM.md` | added (this file) |

## Changes made to make it fit

1. **Package layout.** Upstream already ships a package folder (`inflection/__init__.py` with `py.typed`), so no module was turned into a package and no line of library code was changed.
2. **Tests moved.** Upstream keeps its one test file at the top of the source distribution (`test_inflection.py`). It was moved to `tests/test_inflection.py` without any change of content.
3. **`tests/__init__.py` added (empty).** `python -m pytest -q` from the top of this folder passes with or without it. With it, the bare `pytest` command passes too, because pytest then puts the top folder (which holds the package) on the import path. It holds no code.
4. **Tests dropped: 0.** All 22 upstream test functions are kept; they are collected as 455 tests (most are parametrised) and all 455 pass on Python 3.12 with pytest 9.2.0. They need nothing but pytest: no plugin, no network, no file access, no subprocess, no clock, no randomness.
5. **Lint settings added.** `ruff.toml` selects only `E9` (syntax and input/output errors), `F63` (invalid comparisons and assertions), `F7` (misplaced statements such as `return` outside a function) and `F82` (undefined names). `ruff check --no-cache .` with ruff 0.17.6 is clean on this copy without any change to upstream code.
6. **Files removed: 14.**
   - build files (3): `setup.py`, `setup.cfg`, `MANIFEST.in`;
   - packaging metadata (6): `PKG-INFO`, and `inflection.egg-info/` with `PKG-INFO`, `SOURCES.txt`, `dependency_links.txt`, `not-zip-safe`, `top_level.txt`;
   - documentation (5): `README.rst`, and `docs/` with `conf.py`, `index.rst`, `Makefile`, `__pycache__/conf.cpython-38.pyc`.
   The source distribution holds no `pyproject.toml`, no `tox.ini` and no CI file.

## How to run

From the top of this folder, with only pytest installed:

    python -m pytest -q
    ruff check --no-cache .
