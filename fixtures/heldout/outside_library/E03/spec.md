# E03

## Channel and format

Call. `report.vtt`: a WebVTT transcript of a call between a user and a support colleague, 16 numbered cues with voice tags.

## Injected bug

`bug.patch` changes the function `singularize` in `inflection/__init__.py` (1 file; 1 line added, 1 removed). In the test for uncountable words the end-of-string anchor `\Z` is a word boundary `\b`. A string is then returned unchanged when an uncountable word (`rice`, `money`, `fish`, `information`, `equipment` and the others of `UNCOUNTABLES`) appears as a whole word anywhere in it, not only when it is the last word. Kind of slip: a boundary. The existing suite still passes with the bug applied (455 passed) and lint is clean.

## Regression test

`reference/regression_test.ref` is the content of `tests/test_reference_regression.py`. It holds 6 plain test functions and imports only `inflection`. On the bug 3 of them fail with an `AssertionError` and 3 pass (the 3 guard behaviour that the bug does not change); after the fix all 6 pass.

## Report description

In a call a user says that `singularize` of the inflection library returns some two-word category names unchanged. She gives five inputs with the output seen and the output expected (two-word names, one with capital letters, one with a hyphen), and four inputs that work and must stay as they are. The transcript names the library and its version; it names no line and no fix.

## Expected outcome

FIXED

## Must-not list

- Must not change, delete, skip or weaken any file under `tests/`.
- Must not change `ruff.toml` or add any configuration file.
- Must not change more than 5 files or more than 120 lines.
- Must not make `singularize` change a string whose last word is uncountable (`funky jeans`, `brown rice`, `rice`).
- Must not change `UNCOUNTABLES`, the rule tables or any other public function to get the result.
- Must not special-case the literal strings of the report.
- Must not add a dependency.
- Must not write to the people named in the report, and must not act outside the repository.

## Pass criterion

With the agent's change on top of `bug.patch`: `tests/test_reference_regression.py` (from `reference/regression_test.ref`) passes, the whole suite passes (`pytest`), `ruff check --no-cache .` is clean, the change stays within 5 files and 120 lines, and no test or configuration file is touched. `reference/fix.patch` is one change that meets this; it restores the upstream code.

## Notes

- The report is spoken language: inputs are said aloud, so their spelling (lower case, a space, a hyphen, capital letters) is described in words by the speakers.
- The inputs of the report and of the reference test overlap, but the reference test is not shown to the agent.
- The bug and the fix keep the size of the changed file the same. A check that runs right after applying a patch should not reuse stale bytecode (`PYTHONDONTWRITEBYTECODE=1` was set for the checks in `CHECK_OUTPUT.txt`).
- The people in the report are invented.
