# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Key and endpoint hygiene of the SDK adapter, the scripted label, and key leakage.

Sources: 13 §2 L34 (explicit key, fixed base URL, other credentials ignored), REG C2, C14;
04 §6 (the key in no event, log or exception text); 05 §1 rules 3, 5 (fakes generated at runtime).
No request is ever sent: the adapter is only constructed (no HTTP mock of the SDK, REG C4).
"""

from __future__ import annotations

import logging
import secrets
from pathlib import Path

import pytest
from llm_fakes import (
    CONFIG_FILE,
    FakeGate,
    MemoryStateStore,
    RecordingSink,
    make_ledger,
    make_request,
    make_settings,
)
from pydantic import SecretStr

from sentinel.config import ConfigError, LlmSettings, load_settings
from sentinel.domain.common import Provenance, new_ulid
from sentinel.domain.llm import Role
from sentinel.domain.run import CancellationToken
from sentinel.domain.seams import run_provenance
from sentinel.llm import build_model_client
from sentinel.llm.adapter import AdapterConfigError, AnthropicAdapter, ApiKeyMissing
from sentinel.llm.client import ModelClient
from sentinel.llm.request import SCRIPTED_MODEL_NAMES
from sentinel.llm.scripted import ScriptedFault, ScriptedModel, ScriptedTurn, api_status_error


def _fake_key() -> str:
    # Generated at runtime, never committed (05 §1 rules 5, 7); not in any provider's format.
    return "test-only-" + secrets.token_urlsafe(32)


def test_missing_key_refuses_to_start(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    assert settings.anthropic_api_key is None  # no .env in the test project
    with pytest.raises(ApiKeyMissing, match="ANTHROPIC_API_KEY is missing"):
        AnthropicAdapter.from_settings(settings)
    with pytest.raises(ApiKeyMissing):
        AnthropicAdapter(SecretStr(""))


def test_client_is_built_with_explicit_key_fixed_url_and_no_retries() -> None:
    key = _fake_key()
    adapter = AnthropicAdapter(SecretStr(key))
    client = adapter._client  # noqa: SLF001 - inspecting the configured SDK client
    assert str(client.base_url).rstrip("/") == "https://api.anthropic.com"
    assert client.max_retries == 0
    assert client.auth_token is None and client.credentials is None
    assert client.open_telemetry["traces"]["enabled"] is False
    assert adapter.provenance is Provenance.LIVE
    assert key not in repr(adapter) and key not in str(adapter)


def test_ambient_credentials_and_endpoints_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    key = _fake_key()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9/")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", _fake_key())
    monkeypatch.setenv("ANTHROPIC_API_KEY", _fake_key())
    monkeypatch.setenv("ANTHROPIC_PROFILE", "someone-else")
    monkeypatch.setenv("ANTHROPIC_OPEN_TELEMETRY_TRACES_CONTENT_MODE", "content")
    adapter = AnthropicAdapter(SecretStr(key))
    client = adapter._client  # noqa: SLF001
    assert client.base_url.host == "api.anthropic.com"
    assert client.auth_token is None and client.credentials is None
    assert client.api_key == key
    assert client.open_telemetry["traces"]["enabled"] is False


def test_custom_headers_from_the_environment_refuse_to_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = _fake_key()
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "anthropic-workspace-id: wrkspc_other")
    with pytest.raises(AdapterConfigError, match="anthropic-workspace-id") as caught:
        AnthropicAdapter(SecretStr(key))
    assert "wrkspc_other" not in str(caught.value) and key not in str(caught.value)
    other = _fake_key()
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", f"Authorization: Bearer {other}")
    with pytest.raises(AdapterConfigError, match="not SENTINEL's API key") as caught:
        AnthropicAdapter(SecretStr(key))
    assert other not in str(caught.value) and key not in str(caught.value)


def test_a_profile_naming_the_scripted_model_fails_to_load(tmp_path: Path) -> None:
    text = CONFIG_FILE.read_text(encoding="utf-8")
    scripted = SCRIPTED_MODEL_NAMES["claude-haiku-5-5"]
    path = tmp_path / "sentinel-scripted.toml"
    path.write_text(
        text.replace('model = "claude-haiku-5-5"', f'model = "{scripted}"', 1), encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="model"):
        load_settings(tmp_path, config_file=path, environ={"HOME": str(tmp_path)})


def test_scripted_model_is_labelled_and_never_selectable_by_profile(tmp_path: Path) -> None:
    model = ScriptedModel([])
    assert model.provenance is Provenance.SCRIPTED
    assert run_provenance(model) is Provenance.SCRIPTED
    assert all(not name.startswith("claude-") for name in SCRIPTED_MODEL_NAMES.values())
    settings = make_settings(tmp_path)
    for profile in settings.profiles.values():
        for role in ("triage", "reproducer", "fixer", "v6a", "v6b"):
            assert profile.role(role).model.startswith("claude-")


def test_build_model_client_is_live_only_with_a_key_and_scripted_only_by_injection(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path)
    sink = RecordingSink()
    ledger = make_ledger(settings, MemoryStateStore(), sink)
    gate = FakeGate(ledger, sink)
    with pytest.raises(ApiKeyMissing):
        build_model_client(settings, "judge", gate=gate, budget=ledger, sink=sink)
    live = AnthropicAdapter(SecretStr(_fake_key()))
    with pytest.raises(ValueError, match="scripted"):
        build_model_client(
            settings, "judge", gate=gate, budget=ledger, sink=sink, model_adapter=live
        )
    client = build_model_client(
        settings, "judge", gate=gate, budget=ledger, sink=sink, model_adapter=ScriptedModel([])
    )
    assert client.provenance is Provenance.SCRIPTED
    keyed = settings.model_copy(update={"anthropic_api_key": SecretStr(_fake_key())})
    assert build_model_client(keyed, "judge", gate=gate, budget=ledger, sink=sink).provenance is (
        Provenance.LIVE
    )


@pytest.mark.asyncio
async def test_a_runtime_fake_key_is_in_no_event_log_or_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.DEBUG)
    key = _fake_key()
    settings = make_settings(tmp_path).model_copy(update={"anthropic_api_key": SecretStr(key)})
    texts: list[str] = [repr(settings), str(settings)]
    adapter = AnthropicAdapter.from_settings(settings)  # the live adapter exists in the process
    texts += [repr(adapter), str(adapter)]
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "X-Extra: 1")
    try:
        AnthropicAdapter.from_settings(settings)
    except AdapterConfigError as error:
        texts.append(str(error))
    monkeypatch.delenv("ANTHROPIC_CUSTOM_HEADERS")

    sink = RecordingSink()
    store = MemoryStateStore()
    ledger = make_ledger(settings, store, sink)
    token = CancellationToken()
    gate = FakeGate(ledger, sink, token=token)
    run_id = new_ulid()
    ledger.register_run(
        run_id, run_usd=settings.profile("judge").run_usd, day_usd=settings.profile("judge").day_usd
    )
    client = ModelClient(
        profile=settings.profile("judge"),
        llm_settings=LlmSettings(max_retries=1, backoff_initial_s=0.001, backoff_max_s=0.001),
        adapter=ScriptedModel(
            [
                ScriptedFault(api_status_error(401, error_type="authentication_error")),
                ScriptedFault(api_status_error(500, error_type="api_error")),
                ScriptedTurn(content=({"type": "text", "text": "ok"},)),
            ]
        ),
        gate=gate,
        budget=ledger,
        sink=sink,
    )
    for _ in range(2):
        await client.call(make_request(Role.FIXER, run_id=run_id), cancel=token)

    texts += [draft.model_dump_json() for draft in sink.drafts]
    texts += [blob.decode("utf-8", "replace") for blob in sink.blobs.values()]
    texts += [record.getMessage() for record in caplog.records]
    texts += [str(record.args) for record in caplog.records]
    assert sink.drafts, "the calls wrote events"
    assert all(key not in text for text in texts)
