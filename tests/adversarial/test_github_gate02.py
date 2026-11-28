# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""GATE-02 for the GitHub class (P3-04a acceptance b; 05 §5a; 13 §2 L18).

The shared walk in `tests/contract/test_gate_permits.py` already finds every class under
`sentinel.forge`; this file pins the GitHub class and proves each public method refuses with no
permit, a reused permit, and a permit for other arguments, with no HTTP request and no ledger
event. A new public method without the check fails the build here.
"""

from __future__ import annotations

import inspect

import pytest

from forge_support import GIT, Harness
from github_forge_support import GithubParts, build_github_harness
from sentinel.domain.actions import CodeAction
from sentinel.domain.forge import FORGE_PERMIT_EXEMPT_METHODS
from sentinel.domain.policy import PermitRefused
from sentinel.forge import GithubForge

pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed on the fixed PATH")

METHODS = {
    "commit": CodeAction.COMMIT,
    "push_branch": CodeAction.PUSH_BRANCH,
    "open_pr": CodeAction.OPEN_PR,
    "find_pr": CodeAction.FIND_PR,
    "delete_branch": CodeAction.DELETE_BRANCH,
    "close_pr": CodeAction.CLOSE_PR,
}


def test_the_walk_covers_the_github_class_and_no_method_is_exempt() -> None:
    public = {n for n in dir(GithubForge) if not n.startswith("_")}
    assert public == set(METHODS)
    assert FORGE_PERMIT_EXEMPT_METHODS == frozenset()
    for name in METHODS:
        params = inspect.signature(getattr(GithubForge, name)).parameters
        assert "permit" in params and "cancel" in params, name


def _request(h: Harness, name: str, other: bool = False):  # type: ignore[no-untyped-def]
    if name == "commit":
        return h.commit_request()
    if name == "push_branch":
        return h.push_request("b" * 40 if not other else "c" * 40)
    if name == "open_pr":
        return h.open_request("b" * 40, h.edited_tree)
    if name == "find_pr":
        return h.find_request()
    return h.comp_request()


@pytest.mark.parametrize("name", sorted(METHODS))
def test_no_permit_a_reused_permit_and_a_permit_for_other_arguments_are_refused(
    tmp_path, name: str
) -> None:  # type: ignore[no-untyped-def]
    h = build_github_harness(tmp_path)
    fake = h.extra["parts"]
    assert isinstance(fake, GithubParts)
    fn = getattr(h.forge, name)
    request = _request(h, name)
    with pytest.raises(PermitRefused):
        fn(request, permit=None, cancel=h.cancel)
    # A permit issued for the same action but other arguments.
    if name == "push_branch":
        wrong = h.permit(METHODS[name], _request(h, name, other=True))
    elif name == "commit":
        wrong = h.permit(METHODS[name], h.commit_request(paths=("app.py",)))
    elif name == "find_pr":
        wrong = h.permit(
            METHODS[name], h.find_request().model_copy(update={"work_item_id": "0" * 26})
        )
    else:
        wrong = h.permit(METHODS[name], _request(h, name).model_copy(update={"run_id": "0" * 26}))
    with pytest.raises(PermitRefused):
        fn(request, permit=wrong, cancel=h.cancel)
    # A permit for another action.
    other_name = next(n for n in sorted(METHODS) if n != name)
    with pytest.raises(PermitRefused):
        fn(request, permit=h.permit(METHODS[other_name], _request(h, other_name)), cancel=h.cancel)
    assert h.permits.consumed == []
    assert h.events.drafts == []
    assert fake.fake.requests == []
    assert h.remote_branches() == []
