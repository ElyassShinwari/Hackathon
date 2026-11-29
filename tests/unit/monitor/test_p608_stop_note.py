# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P6-08 follow-up: what the page's script says after a STOP click. Static checks of the served
script; the behaviour in a browser is in `tests/adversarial/test_p608_browser_login.py`.

The script waits 3 s for the answer to `POST /api/kill`. The kill behind the route writes the
STOP file first and may then need as long as that wait, so "no answer in time" and "an error
answer" do not mean that nothing happened. The script used to say "kill request not delivered"
on any timeout or network error. It must never claim that: it cannot tell a request that did
not leave the browser from one whose answer is late or lost.
"""

from __future__ import annotations

import re
from pathlib import Path

from sentinel.monitor import security

SCRIPT = (Path(security.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
ADVICE = "check the STOP file line above, or run `sentinel stop`"


def _post_function() -> str:
    start = SCRIPT.index("async function post(body) {")
    return SCRIPT[start : SCRIPT.index("\nasync function pollRuns()", start)]


def test_the_script_never_claims_that_a_stop_was_not_delivered() -> None:
    assert not re.search(r"not\s+delivered|undelivered|not\s+sent", SCRIPT, re.I)


def test_the_wait_for_the_answer_is_still_3_seconds() -> None:
    assert re.findall(r"const KILL_WAIT_MS = (\d+);", SCRIPT) == ["3000"]
    assert "setTimeout(() => controller.abort(), KILL_WAIT_MS)" in _post_function()


def test_a_late_missing_or_error_answer_points_at_the_stop_file_line() -> None:
    post = _post_function()
    assert f'const KILL_ADVICE = "{ADVICE}";' in SCRIPT
    # the three outcomes after which the stop may be in force: timeout, lost connection, 5xx
    assert post.count("KILL_ADVICE") == 3
    assert '"kill request sent, no answer within " + KILL_WAIT_MS / 1000 + " s: "' in post
    assert '"no answer to the kill request (connection failed): "' in post
    assert "the stop may still be in force: " in post


def test_the_system_state_is_read_while_waiting_and_after_the_answer() -> None:
    """Not only at the next 3 s poll: the STOP file line and the last kill event are what the
    note points at."""
    post = _post_function()
    assert len(re.findall(r"setTimeout\(pollSystem, \d+\)", post)) >= 1
    after = post[post.index("} finally {") :]
    assert re.search(r"^  pollSystem\(\);$", after, re.M)


def test_the_other_notes_are_unchanged() -> None:
    post = _post_function()
    for text in (
        '"sending kill request..."',
        '"kill requested; waiting for kill.completed"',
        '"dashboard kill unavailable: use `sentinel stop`"',
        '"kill request refused (HTTP " + response.status + "): use `sentinel stop`"',
    ):
        assert text in post, text
    # seven notes in all: sending, accepted, 501, 5xx, refused, no answer in time, no answer
    assert post.count("note.textContent =") == 7
