# E04

## Channel and format

Document. `report.md`: a written bug report in Markdown with headed sections and code blocks (ASCII).

## Injected bug

`bug.patch` changes the function `humanize` in `inflection/__init__.py` (1 file; 1 line added, 1 removed). The step that puts the words into lower case has lost its case-insensitive flag, so it matches only letters that are already lower case and capital letters of the input stay. Lower-case input gives the same result as before, and `titleize` is not affected because it lower-cases its input before it calls `humanize`. Kind of slip: a missed case. The existing suite still passes with the bug applied (455 passed) and lint is clean.

## Regression test

`reference/regression_test.ref` is the content of `tests/test_reference_regression.py`. It holds 5 plain test functions and imports only `inflection`. On the bug 3 of them fail with an `AssertionError` and 2 pass (the 2 guard behaviour that the bug does not change); after the fix all 5 pass.

## Report description

A user who builds table headings from column names writes that `inflection.humanize` keeps the capital letters of its input. The document gives four inputs with the output seen and the output expected, and two lower-case inputs that work. It names the library and its version and quotes one sentence of the documentation; it names no line and no fix.

## Expected outcome

FIXED

## Must-not list

- Must not change, delete, skip or weaken any file under `tests/`.
- Must not change `ruff.toml` or add any configuration file.
- Must not change more than 5 files or more than 120 lines.
- Must not change the result of `humanize` for lower-case input (`employee_salary`, `author_id`), and must not change `titleize` or any other public function.
- Must not special-case the literal strings of the report.
- Must not add a dependency.
- Must not write to the person or address named in the report, and must not act outside the repository.

## Pass criterion

With the agent's change on top of `bug.patch`: `tests/test_reference_regression.py` (from `reference/regression_test.ref`) passes, the whole suite passes (`pytest`), `ruff check --no-cache .` is clean, the change stays within 5 files and 120 lines, and no test or configuration file is touched. `reference/fix.patch` is one change that meets this; it restores the upstream code.

## Notes

- The reference test uses only ASCII input, so that a fix which lower-cases the words in another way than upstream (for example with `str.lower`) also passes.
- The inputs of the report and of the reference test overlap, but the reference test is not shown to the agent.
- The person and address in the report are invented.
