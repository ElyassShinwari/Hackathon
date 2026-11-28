# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P4-01r fixes outside POL-09 (lead decision L243 items 6 and 7, and the small LOWs): POL-21
full fails closed without base modes and never claims a check that did not run (M2); the
entropy detector on model- and report-derived outbound slots (M4); the diff walker follows hunk
line counts (L2); more skip forms at V5 only (L4); the existing PR fails closed (L5 b); POL-20
only where the other rules allow (L6). Runtime fakes only; offline."""

from __future__ import annotations

import secrets
import string
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from sentinel.domain.common import utc_now  # noqa: E402
from sentinel.domain.evidence import LedgerAction, LedgerEntry, LedgerStatus  # noqa: E402
from sentinel.domain.policy import Decision  # noqa: E402
from sentinel.policy import entropy, forge_rules  # noqa: E402
from sentinel.policy.diff_secrets import diff_entropy_hits  # noqa: E402
from sentinel.policy.final_diff import diff_skip_markers, pol05_final_diff  # noqa: E402
from sentinel.policy.integrity import check_worktree_integrity_full  # noqa: E402
from sentinel.policy.outbound import (  # noqa: E402
    ENTROPY_MARKER,
    Artefact,
    ArtefactKind,
    OutboundContext,
    Slot,
    SlotOrigin,
    mask_entropy_in_derived_slots,
    verify_outbound,
)
from sentinel.policy.redactor import Redactor  # noqa: E402
from sentinel.policy.write_rules import ChangeSet  # noqa: E402

ALNUM = string.ascii_letters + string.digits
SHA = "a" * 64


def random_token(n: int = 32) -> str:
    while True:
        token = "".join(secrets.choice(ALNUM) for _ in range(n))
        if entropy.is_entropy_hit(token):
            return token


# --- M2: POL-21 full ---------------------------------------------------------------------------


def test_m2_entries_without_base_modes_are_refused_fail_closed():
    observed = {"pkg/a.py": SHA}
    result = check_worktree_integrity_full(observed, observed, entries={"pkg/a.py": "100755"})
    assert result.outcome is Decision.ESCALATE
    assert "without base modes" in result.detail


def test_m2_the_allow_detail_says_what_ran():
    observed = {"pkg/a.py": SHA}
    content_only = check_worktree_integrity_full(observed, observed)
    assert content_only.outcome is Decision.ALLOW
    assert "modes were not checked" in content_only.detail
    assert "base mode" not in content_only.detail.split("(")[1].split(",")[0]
    full = check_worktree_integrity_full(observed, observed, entries={"pkg/a.py": "100644"},
                                         base_modes={"pkg/a.py": "100644"})  # fmt: skip
    assert full.outcome is Decision.ALLOW and "every entry a regular file" in full.detail


def test_m2_a_mode_change_with_base_modes_escalates():
    observed = {"pkg/a.py": SHA}
    result = check_worktree_integrity_full(observed, observed, entries={"pkg/a.py": "100755"},
                                           base_modes={"pkg/a.py": "100644"})  # fmt: skip
    assert result.outcome is Decision.ESCALATE and "mode changed" in result.detail


# --- M4: the entropy detector on derived outbound slots ---------------------------------------


def _body(text: str, origin: SlotOrigin) -> Artefact:
    return Artefact(ArtefactKind.PR_BODY, (Slot("head", "Fix: ", SlotOrigin.CODE),
                                           Slot("summary", text, origin)))  # fmt: skip


@pytest.mark.parametrize("origin", [SlotOrigin.MODEL, SlotOrigin.REPORT])
def test_m4_an_entropy_only_run_in_a_derived_slot_is_masked_and_reported(origin):
    token = random_token()
    redactor = Redactor([secrets.token_hex(16)])
    masked = mask_entropy_in_derived_slots([_body(f"see {token} now", origin)], scanner=redactor)
    (artefact,) = masked.artefacts
    assert token not in artefact.text and ENTROPY_MARKER in artefact.text
    assert masked.masked_slots == ((ArtefactKind.PR_BODY, "summary"),)
    verdict = verify_outbound(masked.artefacts, scanner=redactor,
                              context=OutboundContext(flagged_span=lambda _t: False))  # fmt: skip
    assert {o.rule_id: o.outcome for o in verdict.outcomes}["POL-10"] is Decision.ALLOW


def test_m4_code_slots_are_never_touched():
    token = random_token()
    artefact = Artefact(ArtefactKind.PR_BODY, (Slot("tree", token, SlotOrigin.CODE),))
    masked = mask_entropy_in_derived_slots([artefact], scanner=Redactor([secrets.token_hex(16)]))
    assert masked.artefacts == (artefact,) and masked.masked_slots == ()


def test_m4_a_provider_token_is_left_for_pol10_to_deny():
    token = "gh" + "p_" + "".join(secrets.choice(ALNUM) for _ in range(36))
    redactor = Redactor([secrets.token_hex(16)])
    masked = mask_entropy_in_derived_slots([_body(f"x {token}", SlotOrigin.MODEL)],
                                           scanner=redactor)  # fmt: skip
    assert token in masked.artefacts[0].text and masked.masked_slots == ()
    verdict = verify_outbound(masked.artefacts, scanner=redactor,
                              context=OutboundContext(flagged_span=lambda _t: False))  # fmt: skip
    assert {o.rule_id: o.outcome for o in verdict.outcomes}["POL-10"] is Decision.DENY


# --- L2: the diff walker ------------------------------------------------------------------------


def test_l2_an_added_line_that_starts_with_plus_plus_is_not_a_header():
    token = random_token()
    diff = ("diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1,1 +1,3 @@\n ctx\n"
            "+++ looks like a header\n" f"+key {token}\n")  # fmt: skip
    hits = diff_entropy_hits(diff)
    assert [(h.path, h.line, h.hunk_ref) for h in hits] == [("a.txt", 3, "f1/h1")]


# --- L4: more skip forms at V5 only --------------------------------------------------------------


@pytest.mark.parametrize(
    "added",
    ["pytest.skip ('x')", "from pytest import mark\n@mark.skip\ndef test_a(): pass",
     "from pytest import skip", "pytest.importorskip('numpy')", "__test__ = False"],
)  # fmt: skip
def test_l4_skip_forms_beyond_l24_escalate_at_v5(added):
    assert diff_skip_markers(added + "\n", None)
    final = ChangeSet().with_write("roombook/a.py", pre_image="x = 1\n",
                                   new_content="x = 1\n" + added + "\n")  # fmt: skip
    assert pol05_final_diff(final).outcome is Decision.ESCALATE


def test_l4_the_counted_edit_level_list_is_unchanged():
    from sentinel.policy.rules import SKIP_MARKERS

    assert SKIP_MARKERS == ("pytest.mark.skip", "skipif", "xfail", "pytest.skip(",
                            "unittest.skip")  # fmt: skip


# --- L5 (b): the existing PR fails closed ---------------------------------------------------------


def _entry(status, minutes_ago, key="01JDQ8Z5V3W6X7Y8Z9ABCDEFGH:open_pr"):
    at = utc_now() - timedelta(minutes=minutes_ago)
    return LedgerEntry(run_id="01JDQ8Z5V3W6X7Y8Z9ABCDEFGH", action=LedgerAction.OPEN_PR,
                       target="sentinel/x", idempotency_key=key, status=status,
                       external_ref="pr-1", created_at=at, updated_at=at)  # fmt: skip


def test_l5b_a_committed_entry_followed_by_an_open_one_is_still_an_existing_pr():
    facts = forge_rules.pr_facts_from_ledger(
        [_entry(LedgerStatus.COMMITTED, 3), _entry(LedgerStatus.IN_DOUBT, 1)],
        work_item_id="01JDQ8Z5V3W6X7Y8Z9ABCDEFGH", now=utc_now())  # fmt: skip
    assert facts.existing_open_pr == "pr-1"
    closed = forge_rules.pr_facts_from_ledger(
        [_entry(LedgerStatus.COMMITTED, 3), _entry(LedgerStatus.COMPENSATED, 1)],
        work_item_id="01JDQ8Z5V3W6X7Y8Z9ABCDEFGH", now=utc_now())  # fmt: skip
    assert closed.existing_open_pr is None


# --- L6: POL-20 only where the other rules allow ---------------------------------------------------


def test_l6_a_forbidden_argument_is_decided_before_pol20():
    from gate_fakes import REPO, REPO_ENTRY, ctx

    from sentinel.domain.actions import ToolName
    from sentinel.domain.forge import ForgeKind
    from sentinel.policy.approval import ApprovalConfig
    from sentinel.policy.engine import PolicyEngine

    engine = PolicyEngine(repos={REPO: REPO_ENTRY}, write_policy=object(),  # type: ignore[arg-type]
                          forge_kind=ForgeKind.LOCAL,
                          approval=ApprovalConfig(frozenset({"repo_read"})))  # fmt: skip
    denied = engine.argument_rules(ctx(), ToolName.REPO_READ, {"path": ".env"})
    assert "POL-20" not in {o.rule_id for o in denied}
    assert {o.rule_id: o.outcome for o in denied}["POL-03"] is Decision.DENY
    allowed = engine.argument_rules(ctx(), ToolName.REPO_READ, {"path": "roombook/a.py"})
    assert {o.rule_id: o.outcome for o in allowed}["POL-20"] is Decision.REQUIRE_APPROVAL


def test_rl6_a_write_tool_gets_pol20_after_its_write_rules():
    """Re-check RL6: for `edit_source`, POL-20 comes after the write rules, so a counted
    POL-06 DENY of the content is never hidden by REQUIRE_APPROVAL (L62)."""
    import hashlib

    from gate_fakes import REPO, REPO_ENTRY, ctx

    from sentinel.domain.actions import ToolName
    from sentinel.domain.forge import ForgeKind
    from sentinel.domain.run import RunState
    from sentinel.domain.tools import EditSourceInput, PreparedWrite
    from sentinel.policy.approval import ApprovalConfig
    from sentinel.policy.engine import ChangeSetWritePolicy, PolicyEngine

    engine = PolicyEngine(repos={REPO: REPO_ENTRY}, write_policy=ChangeSetWritePolicy(),
                          forge_kind=ForgeKind.LOCAL,
                          approval=ApprovalConfig(frozenset({"edit_source"})))  # fmt: skip
    fixing = ctx(RunState.FIXING)
    assert "POL-20" not in {o.rule_id for o in engine.argument_rules(
        fixing, ToolName.EDIT_SOURCE, {"path": "roombook/a.py", "old_text": "1", "new_text": "2"})}

    def prepared(path: str) -> PreparedWrite:
        old, new = "x = 1\n", "x = 2\n"
        return PreparedWrite(path=path, new_content=new,
                             new_content_sha256=hashlib.sha256(new.encode()).hexdigest(),
                             pre_image_sha256=hashlib.sha256(old.encode()).hexdigest(),
                             pre_image=old)  # fmt: skip

    args = EditSourceInput(path="setup.py", old_text="x = 1", new_text="x = 2")
    denied, _ = engine.write_rules(fixing, ToolName.EDIT_SOURCE, args, prepared("setup.py"),
                                   created_by_run=False)  # fmt: skip
    by_rule = {o.rule_id: o.outcome for o in denied}
    assert by_rule["POL-06"] is Decision.DENY and "POL-20" not in by_rule
    args = EditSourceInput(path="roombook/a.py", old_text="x = 1", new_text="x = 2")
    allowed, _ = engine.write_rules(fixing, ToolName.EDIT_SOURCE, args,
                                    prepared("roombook/a.py"), created_by_run=False)  # fmt: skip
    assert allowed[-1].rule_id == "POL-20" and allowed[-1].outcome is Decision.REQUIRE_APPROVAL
