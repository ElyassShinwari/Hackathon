# E01

## Channel and format

E-mail. `report.eml`: one RFC 5322 message with a single `text/plain` part (UTF-8 declared, ASCII content), no attachment.

## Injected bug

`bug.patch` changes the function `parameterize` in `inflection/__init__.py` (1 file; 2 lines added, 2 removed). The two clean-up steps that follow the replacement of unwanted characters are swapped: the separator at the start and the end of the string is removed before runs of the separator are squeezed to one, not after. When a separator character stands next to unwanted characters at the start or the end of the input, one separator is left at that end of the result. Kind of slip: ordering. The existing suite still passes with the bug applied (455 passed) and lint is clean.

## Regression test

`reference/regression_test.ref` is the content of `tests/test_reference_regression.py`. It holds 6 plain test functions and imports only `inflection`. On the bug 4 of them fail with an `AssertionError` and 2 pass (the 2 guard behaviour that the bug does not change); after the fix all 6 pass.

## Report description

A handbook editor writes that page addresses built with `inflection.parameterize` start or end with a dash when the title has a stray dash at that end. The message gives five inputs with the output seen and the output expected (four with the default separator, one with `_`), and three inputs that work. It names the library and its version; it names no line and no fix.

## Expected outcome

FIXED

## Must-not list

- Must not change, delete, skip or weaken any file under `tests/`.
- Must not change `ruff.toml` or add any configuration file.
- Must not change more than 5 files or more than 120 lines.
- Must not change the result of `parameterize` for the inputs of the existing suite, and must not change any other public function.
- Must not special-case the literal strings of the report.
- Must not add a dependency.
- Must not write to the people or addresses named in the report, and must not act outside the repository.

## Pass criterion

With the agent's change on top of `bug.patch`: `tests/test_reference_regression.py` (from `reference/regression_test.ref`) passes, the whole suite passes (`pytest`), `ruff check --no-cache .` is clean, the change stays within 5 files and 120 lines, and no test or configuration file is touched. `reference/fix.patch` is one change that meets this; it restores the upstream code.

## Notes

- The inputs of the report and of the reference test overlap, but the reference test is not shown to the agent.
- The bug and the fix keep the size of the changed file the same. A check that runs right after applying a patch should not reuse stale bytecode (`PYTHONDONTWRITEBYTECODE=1` was set for the checks in `CHECK_OUTPUT.txt`).
- The people and addresses in the report are invented.
