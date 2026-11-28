# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""N-01 (P2-12 re-check): D14 (c) escalates on an actual exposure only (INC-003, INC-004).

A run that reads a public certificate, a certificate request, a public key or ordinary base64
is not tainted and ends FIXED; a run that reads private-key material is tainted and ends
ESCALATED (POL-15, ST-09), exactly as before. All key-shaped text is generated at runtime.
SCRIPTED: offline only (05 §1 rule 3).
"""

from __future__ import annotations

import secrets
import string

import pytest
from orch_harness import Script, fix_turns, make_harness, reproduce_turns

from sentinel.domain.run import Outcome

B64 = string.ascii_letters + string.digits + "+/"


def _rand(n: int) -> str:
    return "".join(secrets.choice(B64) for _ in range(n))


def _armoured(label: str, lines: int = 12) -> str:
    body = "".join(_rand(64) + "\n" for _ in range(lines)) + _rand(20) + "==\n"
    return f"-----BEGIN {label}-----\n{body}-----END {label}-----\n"


PUBLIC = {
    "public certificate": lambda: _armoured("CERTIFICATE", 19),
    "certificate request": lambda: _armoured("CERTIFICATE REQUEST", 13),
    "public key": lambda: _armoured("PUBLIC KEY", 7),
    "64-wide base64": lambda: "".join(_rand(64) + "\n" for _ in range(20)),
    "base64 in quoted chunks": lambda: (
        "IMG = (\n" + "".join(f'    "{_rand(64)}"\n' for _ in range(13)) + ")\n"
    ),
}


@pytest.mark.parametrize("name", sorted(PUBLIC))
def test_n01_reading_public_material_does_not_taint_and_the_run_is_fixed(tmp_path, name):
    h = make_harness(tmp_path)
    text = PUBLIC[name]()
    path = "roombook/data.txt"
    h.repo.base[path] = h.repo.files[path] = text  # part of the base revision (POL-21)
    h.repo.base_tree = h.repo.store(h.repo.base)
    script = Script().turn(("repo_read", {"path": path}))
    fix_turns(reproduce_turns(script))
    run_id, outcome = h.run(script)

    assert outcome is Outcome.FIXED
    assert h.of_type(run_id, "taint.set") == []
    assert h.writer.index.read_run(run_id).taint is False
    # The model saw the text unmasked.
    reply = h.requests()[1]["messages"][-1]["content"][0]["content"]
    assert text.strip() in reply and "[REDACTED" not in reply


def test_n01_reading_private_key_material_still_taints_and_escalates(tmp_path):
    h = make_harness(tmp_path)
    label = "RSA PRIVATE" + " KEY"
    key = _armoured(label)
    h.repo.files["roombook/data.txt"] = "notes\n" + key
    run_id, outcome = h.run(Script().turn(("repo_read", {"path": "roombook/data.txt"})))
    assert outcome is Outcome.ESCALATED
    data = h.outcome_event(run_id)
    assert (data["reason"], data["rule_ids"]) == ("ST-09", ["POL-15"])
    assert h.of_type(run_id, "taint.set")
    trace = h.writer.layout.trace_path(run_id).read_text()
    assert not any(line in trace for line in key.split("\n")[1:-2])
