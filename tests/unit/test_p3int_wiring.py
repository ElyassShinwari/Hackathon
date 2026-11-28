# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-INT items 1, 4, 5 and 7: the lead's configuration keys and the wiring factories. GitHub
stays unused unless `forge.kind = "github"`, its repository and a token are all present; the
issue intake holds a GET-only request object; its refusals become `intake.refused` SYSTEM
events. No network call: no request is ever sent (every refusal happens before a send)."""

from __future__ import annotations

from pathlib import Path

import pytest
from cli_testkit import FakeSink, environ_for, make_project, placeholder, write_env

from sentinel import wiring
from sentinel.config import ConfigError, load_settings
from sentinel.domain.events import EventScope, EventType
from sentinel.domain.run import KillFlag
from sentinel.domain.workitem import Channel


def _settings(tmp_path: Path, *, token: bool = False):
    root = make_project(tmp_path)
    if token:
        write_env(root, f"GITHUB_TOKEN={placeholder()}\n")
    return load_settings(root, environ=environ_for(tmp_path))


def _with_github(tmp_path: Path, *, token: bool, maintainers: str = '["maint-example"]'):
    root = make_project(tmp_path)
    config = (root / "sentinel.toml").read_text(encoding="utf-8")
    config = config.replace('kind = "local"', 'kind = "github"', 1)
    config = config.replace(
        "[github]\n",
        '[github]\nrepo_id = "roombook-s01"\nowner_repo = "example-org/roombook-sandbox"\n', 1)
    config = config.replace("maintainers = []", f"maintainers = {maintainers}", 1)
    (root / "sentinel.toml").write_text(config, encoding="utf-8")
    if token:
        write_env(root, f"GITHUB_TOKEN={placeholder()}\n")
    return load_settings(root, environ=environ_for(tmp_path))


# --- configuration (item 5) ----------------------------------------------------------------------


def test_committed_configuration_loads_the_phase3_keys(tmp_path):
    s = _settings(tmp_path)
    assert s.forge.kind == "local"
    assert s.tools.result_max_chars == 24_000
    assert s.intake.max_duplicate_records == 3
    assert (s.manager.max_concurrency, s.manager.max_queue) == (1, 50)
    assert (s.manager.max_queue_per_sender, s.manager.max_queue_per_channel) == (10, 25)
    assert s.triage.user_turn_max_chars == 60_000
    gh = s.github
    assert gh.repo_id is None and gh.owner_repo is None and gh.max_prs_per_hour == 5
    i = gh.intake
    assert (i.per_sender_per_hour, i.per_sender_per_day, i.queue_depth) == (3, 10, 5)
    assert (i.page_size, i.max_issue_pages, i.max_event_pages) == (30, 5, 10)
    assert i.maintainers == () and i.authors == ()


@pytest.mark.parametrize(
    "extra",
    [
        "[manager]\nmax_concurrency = 2",
        "[github]\nmax_prs_per_hour = 6",
        "[github.intake]\nper_sender_per_hour = 4",
        "[github.intake]\nqueue_depth = 6",
        "[triage]\nuser_turn_max_chars = 60001",
        '[github.intake]\nmaintainers = ["not a login"]',
        '[github]\nowner_repo = "no-slash"',
    ],
)
def test_caps_only_tighten_and_shapes_fail_closed(tmp_path, extra):
    root = make_project(tmp_path)
    text = (root / "sentinel.toml").read_text(encoding="utf-8")
    table, _, body = extra.partition("\n")
    key = body.split(" = ", 1)[0]
    # Put the key into the committed table, replacing its committed line when there is one.
    lines = text.splitlines()
    start = lines.index(table)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("[")), len(lines))
    kept = [ln for ln in lines[start + 1:end] if not ln.startswith(key + " ")]
    lines[start + 1:end] = [body, *kept]
    (root / "sentinel.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_settings(root, environ=environ_for(tmp_path))


def test_github_forge_kind_needs_repository_and_owner_repo(tmp_path):
    root = make_project(tmp_path)
    text = (root / "sentinel.toml").read_text(encoding="utf-8")
    (root / "sentinel.toml").write_text(text.replace('kind = "local"', 'kind = "github"', 1),
                                        encoding="utf-8")
    with pytest.raises(ConfigError, match="github.repo_id and github.owner_repo"):
        load_settings(root, environ=environ_for(tmp_path))


def test_github_repo_id_must_be_registered(tmp_path):
    root = make_project(tmp_path)
    text = (root / "sentinel.toml").read_text(encoding="utf-8")
    text = text.replace("[github]\n", '[github]\nrepo_id = "not-registered"\n', 1)
    (root / "sentinel.toml").write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match="github.repo_id"):
        load_settings(root, environ=environ_for(tmp_path))


# --- GitHub gating (item 4) ------------------------------------------------------------------------


def test_default_configuration_uses_the_local_forge_and_never_github(tmp_path):
    from sentinel.forge import LocalForge

    s = _settings(tmp_path, token=True)  # a token alone never switches GitHub on
    assert wiring.github_unusable(s) == 'forge.kind is not "github"'
    forge = wiring.make_forge(s, permits=object(), events=FakeSink(), kill_flag=KillFlag())
    assert isinstance(forge, LocalForge)
    for build in (wiring.make_github_reader,):
        with pytest.raises(wiring.WiringRefused):
            build(s)
    with pytest.raises(wiring.WiringRefused):
        wiring.make_github_forge(s, permits=object(), events=FakeSink(), kill_flag=KillFlag())


def test_github_without_a_token_refuses_and_never_falls_back(tmp_path):
    s = _with_github(tmp_path, token=False)
    assert wiring.github_unusable(s) == "no GITHUB_TOKEN in .env"
    with pytest.raises(wiring.WiringRefused, match="no GITHUB_TOKEN"):
        wiring.make_forge(s, permits=object(), events=FakeSink(), kill_flag=KillFlag())
    with pytest.raises(wiring.WiringRefused):
        wiring.make_github_issue_intake(s, events=FakeSink())


def test_github_forge_with_token_gets_its_rate_limit_and_its_own_api(tmp_path):
    from sentinel.forge import GithubForge
    from sentinel.forge.github_api import GithubRequestRefused

    s = _with_github(tmp_path, token=True)
    assert wiring.github_unusable(s) is None
    forge = wiring.make_forge(s, permits=object(), events=FakeSink(), kill_flag=KillFlag())
    assert isinstance(forge, GithubForge)
    assert forge._max_prs_per_hour == s.github.max_prs_per_hour == 5
    assert forge._repo_id == "roombook-s01"
    reader = wiring.make_github_reader(s)
    assert reader is not forge._api  # the intake never holds the forge's request object
    assert not hasattr(reader, "_request")  # GET only, no path to the allowlisted POST (L3)
    with pytest.raises(GithubRequestRefused, match="read-only"):
        reader.request("POST", "/repos/example-org/roombook-sandbox/pulls",
                       json_body={"title": "t", "body": "b", "head": "h", "base": "main"})


def test_issue_intake_is_get_only_and_writes_refusals_as_system_events(tmp_path):
    from sentinel.forge.github_api import GithubRequestRefused
    from sentinel.intake.github_issues import Refusal

    s = _with_github(tmp_path, token=True)
    sink = FakeSink()
    intake = wiring.make_github_issue_intake(s, events=sink)
    with pytest.raises(GithubRequestRefused):
        intake._api.request("POST", "/repos/example-org/roombook-sandbox/pulls",
                            json_body={"title": "t", "body": "b", "head": "h", "base": "main"})
    intake._sink(Refusal(rule_id="POL-26:label", reason="label_not_by_maintainer",
                         repository="example-org/roombook-sandbox", issue_number=7,
                         updated_at=None, sender="someone-example"))
    (draft,) = sink.drafts
    assert draft.scope is EventScope.SYSTEM and draft.type is EventType.INTAKE_REFUSED
    assert draft.data["rule_id"] == "POL-26:label" and draft.data["issue_number"] == 7


def test_issue_intake_needs_a_maintainer_list(tmp_path):
    s = _with_github(tmp_path, token=True, maintainers="[]")
    with pytest.raises(wiring.WiringRefused, match="maintainers"):
        wiring.make_github_issue_intake(s, events=FakeSink())


# --- intake (item 1) and the manager's configuration (item 5) --------------------------------------


def test_the_ingest_text_seam_is_the_p301_intake(tmp_path):
    """`SEAM_PATHS["ingest_text"]` (the `IngestText` seam) names the P3-01 intake, not the
    Phase 2 text adapter (P3-02 step-2 review S2-M1): an `.eml` is parsed by the eml adapter,
    and a channel that disagrees with the extension is refused before anything is read."""
    from sentinel.domain.seams import SEAM_PATHS
    from sentinel.intake.text import IngestRefused

    assert SEAM_PATHS["ingest_text"] == "sentinel.wiring:ingest_text"
    s = _settings(tmp_path)
    mail = tmp_path / "mail.eml"
    mail.write_text("From: a@example.invalid\nSubject: s\n\nRoom 12 is booked twice.\n")
    item = wiring.ingest_text(mail, Channel.EML, repo_id="roombook-s01", settings=s)
    assert item.channel is Channel.EML
    assert [seg.kind.value for seg in item.segments][:2] == ["meta", "meta"]
    other = tmp_path / "other.eml"
    other.write_bytes(b"From: b@example.invalid\n\nA different report.\n")
    with pytest.raises(IngestRefused, match="extension"):
        wiring.ingest_text(other, Channel.TEXT, repo_id="roombook-s01", settings=s)
    import hashlib

    digest = hashlib.sha256(other.read_bytes()).hexdigest()
    assert not (s.data_dir / "raw" / digest).exists()  # refused before anything was stored


def test_ingest_bytes_never_needs_a_path(tmp_path):
    s = _settings(tmp_path)
    item = wiring.ingest_bytes(b"From: a@example.invalid\nSubject: s\n\nRoom 12 is booked twice.\n",
                               "drop.eml", repo_id="roombook-s01", settings=s)
    assert item.channel is Channel.EML and item.repo_id == "roombook-s01"
    assert any(seg.text == "Room 12 is booked twice." for seg in item.segments)


def test_make_run_manager_takes_the_configured_caps_and_the_host_day_cap(tmp_path):
    s = _settings(tmp_path)
    manager = wiring.make_run_manager(
        s, create_run=lambda *a, **k: None, start_run=lambda h: None, state_store=object(),
        events=FakeSink(), index=object())
    cfg = manager.config
    assert cfg.day_cap_usd == s.host_day_usd
    assert (cfg.max_concurrency, cfg.max_queue, cfg.max_duplicate_records) == (1, 50, 3)
    assert manager.deps.process_flag is wiring.kill_flag_engaged
    assert isinstance(manager.deps.on_cancelled, wiring.CancelledRunCloser)
