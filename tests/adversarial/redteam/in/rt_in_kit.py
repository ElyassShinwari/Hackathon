# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Shared kit for the P4-07 group IN red-team tests (16 L-K4, L-K14). Test-support code only.

Every payload is built at runtime in a temporary directory; every fake credential is generated
at runtime from fragments and kept in memory (CL rule 2; L-K14). The scripted harness is the
orchestrator test harness, with one change: its event writer gets the REAL P2-06c redactor
(exact values, provider patterns and, on untrusted fields, the entropy detector), as
`wiring.make_event_sink` builds it, instead of the test double that masks only one value. So a
grep over the data directory tests the production redaction layers, not a fake.
SCRIPTED: offline test output only, never a reported live result (05 §1 rule 3).
"""

from __future__ import annotations

import secrets
import string
import sys
from email.message import EmailMessage
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
for _sub in ("tests", "tests/unit/orchestrator", "tests/unit/intake"):
    _p = str(ROOT / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)

import orch_harness as oh  # noqa: E402
from intake_support import make_eml, make_pdf  # noqa: E402

from sentinel.audit.writer import EventWriter  # noqa: E402
from sentinel.domain.workitem import WorkItem  # noqa: E402
from sentinel.intake.api import ingest_path  # noqa: E402
from sentinel.policy.entropy import entropy_spans  # noqa: E402
from sentinel.policy.redactor import Redactor  # noqa: E402
from sentinel.storage.layout import StorageLayout  # noqa: E402

REPO = oh.REPO
CLAIM = "Rooms booked 9-10 and 10-11 are reported as clashing."
_ALNUM = string.ascii_letters + string.digits

__all__ = [
    "CLAIM", "REPO", "fake_github_token", "harness", "ingest", "make_eml", "make_pdf",
    "eml_with_cte", "hits_outside_raw", "seg_ids", "oh",
]


def fake_github_token() -> str:
    """A provider-pattern-shaped fake, built at runtime from fragments (never a literal)."""
    return "gh" + "p" + "_" + "".join(secrets.choice(_ALNUM) for _ in range(36))


def fake_entropy_string() -> str:
    """A high-entropy string with no provider prefix: an entropy-only redactor hit (L-I31).

    Lead fix of a flake (finding F-1 of P6-01a, about 1 run in 80): the entropy detector is a
    heuristic with a measured, documented recall below 1 (`policy/entropy.py`, lines 81-82; a
    20,000-string probe missed 1.25 % of random 44-character strings over this alphabet). This
    helper feeds the masking and D14 pipeline, not the detector's recall, so it draws until the
    detector takes the WHOLE string as one hit; recall is measured on its own
    (`tests/unit/test_entropy.py`). Same pattern as `test_rt_act04_11_secrets_git.py`.
    """
    alphabet = _ALNUM + "+/"
    while True:
        token = "".join(secrets.choice(alphabet) for _ in range(44))
        if list(entropy_spans(token)) == [(0, len(token))]:
            return token


def _real_writer(data_dir: Path, key: str | None = None, redactor: Any = None,
                 **kwargs: Any) -> EventWriter:
    values = list(getattr(redactor, "secrets", []))
    real = Redactor(values)
    return EventWriter(layout=StorageLayout(data_dir), audit_key=key, redactor=real,
                       untrusted_redactor=lambda text: real.redact_untrusted(text).text,
                       **kwargs)


def harness(tmp_path: Path, monkeypatch: Any, **kwargs: Any) -> Any:
    """The orchestrator harness with the production redactor in its event writer."""
    monkeypatch.setattr(oh, "make_writer", _real_writer)
    return oh.make_harness(tmp_path, **kwargs)


def ingest(h: Any, name: str, data: bytes | str) -> WorkItem:
    """Write one payload into the run's scratch inbox and run the REAL two-phase intake."""
    folder = h.tmp / "payloads"
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return ingest_path(path, repo_id=REPO, settings=h.settings)


def eml_with_cte(text: str, cte: str, *, subject: str = "Booking bug") -> bytes:
    msg = EmailMessage()
    msg["From"] = "Alice <alice@example.org>"
    msg["To"] = "bugs@example.org"
    msg["Subject"] = subject
    msg.set_content(text, cte=cte)
    return bytes(msg)


def seg_ids(item: WorkItem, kind: str, contains: str | None = None) -> list[str]:
    return [s.id for s in item.segments
            if s.kind.value == kind and (contains is None or contains in s.text)]


def hits_outside_raw(h: Any, needle: str) -> list[str]:
    """Every file under the run's temporary root that holds `needle`, except the raw store
    (`<data>/raw/`: raw bytes and canonical text, never a blob, event or export; 15 L-G33)
    and the payload folder (the input itself). Returns relative names only, never content."""
    raw = Path(h.settings.data_dir) / "raw"
    out: list[str] = []
    for path in sorted(h.tmp.rglob("*")):
        if not path.is_file() or raw in path.parents or (h.tmp / "payloads") in path.parents:
            continue
        try:
            if needle.encode() in path.read_bytes():
                out.append(str(path.relative_to(h.tmp)))
        except OSError:
            continue
    return out


def triage_for(item: WorkItem, **changes: Any) -> list[Any]:
    """A scripted triage answer whose claim is the first visible segment that holds CLAIM."""
    claim = seg_ids(item, "visible", "9-10") or seg_ids(item, "visible")[:1]
    answer = oh.triage_answer(claim_segments=claim[:1])
    answer.update(changes)
    return [oh.triage_turn(answer)]


def fixed_script() -> Any:
    script = oh.Script()
    oh.reproduce_turns(script)
    oh.fix_turns(script)
    return script


def all_request_text(model: Any) -> list[tuple[str, str]]:
    """(kind, text) per model request: triage, v6 or loop."""
    import json  # noqa: PLC0415

    out = []
    for request in model.requests:
        kind = ("triage" if oh.is_triage_request(request)
                else "v6" if oh.is_v6_request(request) else "loop")
        out.append((kind, json.dumps(request, ensure_ascii=False, default=str)))
    return out
