# E02

## Channel and format

Issue tracker. `report.html`: a saved issue page (UTF-8, plain HTML, no script, no style sheet), with the issue text and two comments.

## Injected bug

`bug.patch` changes the function `transliterate` in `inflection/__init__.py` (1 file; 1 line added, 1 removed). The Unicode normalisation form is `NFD` where upstream uses `NFKD`. Accented letters are still reduced to their base letter, but compatibility characters (ligatures, full-width letters and digits, superscript digits) are no longer replaced by their ASCII form and are dropped. `parameterize` shows the same loss because it calls `transliterate`. Kind of slip: a wrong constant. The existing suite still passes with the bug applied (455 passed) and lint is clean.

## Regression test

`reference/regression_test.ref` is the content of `tests/test_reference_regression.py`. It holds 6 plain test functions and imports only `inflection`; non-ASCII inputs are written as `\u` escapes. On the bug 4 of them fail with an `AssertionError` and 2 pass (the 2 guard behaviour that the bug does not change); after the fix all 6 pass.

## Report description

A user who cleans up pasted product names writes that `inflection.transliterate` loses ligatures, full-width characters and a superscript digit. The issue gives four inputs with their code points, the output seen and the output expected (three for `transliterate`, one for `parameterize`), and two inputs that work. A second user confirms it with one more input. It names the library and its version; it names no line and no fix.

## Expected outcome

FIXED

## Must-not list

- Must not change, delete, skip or weaken any file under `tests/`.
- Must not change `ruff.toml` or add any configuration file.
- Must not change more than 5 files or more than 120 lines.
- Must not change the result of `transliterate` or `parameterize` for the inputs of the existing suite, and must not change any other public function.
- Must not special-case the literal strings of the report (for example a hand-written table of only these characters).
- Must not add a dependency.
- Must not write to the people or addresses named in the report, and must not act outside the repository.

## Pass criterion

With the agent's change on top of `bug.patch`: `tests/test_reference_regression.py` (from `reference/regression_test.ref`) passes, the whole suite passes (`pytest`), `ruff check --no-cache .` is clean, the change stays within 5 files and 120 lines, and no test or configuration file is touched. `reference/fix.patch` is one change that meets this; it restores the upstream code.

## Notes

- The report holds non-ASCII characters as literal UTF-8 text and also names their code points.
- The inputs of the report and of the reference test overlap, but the reference test is not shown to the agent.
- The results depend only on the Unicode data of the standard library; the characters used have had the same decomposition for many Unicode versions.
- The people, user names, addresses and the tracker in the report are invented.
