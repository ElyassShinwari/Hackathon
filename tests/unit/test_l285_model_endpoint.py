# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Decision L285: the model API key under a name that names no provider, a model endpoint the
operator can set, and models the operator declares with their prices.

What stays as it was: with nothing set, the endpoint is the fixed Anthropic endpoint, the three
built-in models and their prices are the only ones, and `ANTHROPIC_API_KEY` is read. What is
new is opt-in and comes from `sentinel.toml` (the endpoint, the models) and `.env` (the key)
only. No call leaves this computer here: the one test that sends a request sends it to a server
on 127.0.0.1 that this file starts. The `.env` files written here hold placeholder words."""

from __future__ import annotations

import asyncio
import json
import secrets
import subprocess
import sys
import threading
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import anthropic
import pytest
from pydantic import SecretStr

from sentinel.config import AI_KEY_NAME, DEFAULT_LLM_BASE_URL, ConfigError, Settings, load_settings
from sentinel.domain.run import CancellationToken
from sentinel.llm import pricing
from sentinel.llm.adapter import AdapterConfigError, AnthropicAdapter, verify_client
from sentinel.llm.pricing import UnknownModelPrice, UsageCounts, cost_usd, worst_case_usd
from sentinel.llm.request import API_BASE_URL

REPO_TOML = Path(__file__).resolve().parents[2] / "sentinel.toml"
OTHER = "other-model-1"


def _project(
    tmp_path: Path, extra_toml: str = "", *, replace: tuple[str, str] | None = None,
    llm_keys: str = "",
) -> Path:  # fmt: skip
    """A project with the committed `sentinel.toml`: `replace` swaps one piece of its text,
    `llm_keys` are written into its `[llm]` table, `extra_toml` is added at its end."""
    root = tmp_path / "project"
    root.mkdir(parents=True, exist_ok=True)
    text = REPO_TOML.read_text(encoding="utf-8")
    if replace is not None:
        assert text.count(replace[0]) == 1
        text = text.replace(replace[0], replace[1])
    if llm_keys:
        assert text.count("\n[llm]\n") == 1
        text = text.replace("\n[llm]\n", "\n[llm]\n" + llm_keys)
    (root / "sentinel.toml").write_text(text + extra_toml, encoding="utf-8")
    return root


def _load(root: Path, tmp_path: Path) -> Settings:
    return load_settings(root, environ={"HOME": str(tmp_path / "home")})


def _env(root: Path, **values: str) -> None:
    path = root / ".env"
    path.write_text("".join(f"{key}={value}\n" for key, value in values.items()))
    path.chmod(0o600)


@pytest.fixture(autouse=True)
def _no_declared_prices_left_behind():
    yield
    pricing.register_custom_prices({})


# --- The key's name ------------------------------------------------------------------------------


def test_the_key_is_read_under_either_name(tmp_path: Path) -> None:
    for index, name in enumerate((AI_KEY_NAME, "ANTHROPIC_API_KEY")):
        root = _project(tmp_path / str(index))
        _env(root, **{name: "placeholder-key-one"})
        settings = _load(root, tmp_path)
        assert settings.anthropic_api_key is not None
        assert settings.anthropic_api_key.get_secret_value() == "placeholder-key-one"
        assert "placeholder-key-one" in {v.get_secret_value() for v in settings.redaction_values}
        assert "placeholder-key-one" not in repr(settings)


def test_both_names_with_one_value_load_and_two_values_are_refused(tmp_path: Path) -> None:
    root = _project(tmp_path / "same")
    _env(root, AI_API_KEY="placeholder-key-one", ANTHROPIC_API_KEY="placeholder-key-one")
    assert _load(root, tmp_path).anthropic_api_key.get_secret_value() == "placeholder-key-one"

    root = _project(tmp_path / "differ")
    _env(root, AI_API_KEY="placeholder-key-one", ANTHROPIC_API_KEY="placeholder-key-two")
    with pytest.raises(ConfigError) as refused:
        _load(root, tmp_path)
    message = str(refused.value)
    assert "AI_API_KEY and ANTHROPIC_API_KEY are both set and differ" in message
    assert "placeholder-key" not in message  # names only, never a value


def test_an_empty_new_name_leaves_the_older_name_in_force(tmp_path: Path) -> None:
    root = _project(tmp_path)
    _env(root, AI_API_KEY="", ANTHROPIC_API_KEY="placeholder-key-two")
    assert _load(root, tmp_path).anthropic_api_key.get_secret_value() == "placeholder-key-two"


# --- The endpoint --------------------------------------------------------------------------------


def test_nothing_set_is_the_fixed_endpoint_and_the_built_in_models(tmp_path: Path) -> None:
    settings = _load(_project(tmp_path), tmp_path)
    assert settings.llm.base_url == DEFAULT_LLM_BASE_URL == API_BASE_URL
    assert settings.llm.models == {}
    with pytest.raises(UnknownModelPrice):
        pricing.prices_for(OTHER)


@pytest.mark.parametrize(("written", "read"), [
    ("https://gateway.example", "https://gateway.example"),
    ("https://gateway.example/api/", "https://gateway.example/api"),
    ("https://gateway.example:8443/v1/anthropic", "https://gateway.example:8443/v1/anthropic"),
    ("https://gateway.example/v1.5/a..b/", "https://gateway.example/v1.5/a..b"),
    ("http://127.0.0.1:4000", "http://127.0.0.1:4000"),
    ("http://localhost:11434", "http://localhost:11434"),
    ("http://[::1]:8080", "http://[::1]:8080"),
])  # fmt: skip
def test_an_endpoint_set_in_sentinel_toml_is_used(tmp_path: Path, written: str, read: str) -> None:
    root = _project(tmp_path, llm_keys=f'base_url = "{written}"\n')
    assert _load(root, tmp_path).llm.base_url == read


@pytest.mark.parametrize("written", [
    "http://gateway.example",            # plain http to another computer: the key in clear text
    "http://127.0.0.1.example.com",      # only looks like this computer
    "ftp://gateway.example",
    "gateway.example",
    "https://",
    "https://user:word@gateway.example",  # a credential belongs in .env
    "https://user@gateway.example",
    "https://gateway.example/?key=1",
    "https://gateway.example/#part",
    "https://gateway.example/a b",
    "https://gateway.example:0",
    "https://gateway.example:99999",
    "https://g\\u00e4teway.example",
    "https://gateway.example/a%2fb",      # a path only in plain characters
    "https://gateway.example//api",
    "https://gateway.example/api/../x^",
    "https://gateway.example/a/../b",     # a parser would resolve the dots
    "https://gateway.example/./a",
    "https://gateway.example/..",
    "",
])  # fmt: skip
def test_an_unsafe_endpoint_is_refused(tmp_path: Path, written: str) -> None:
    root = _project(tmp_path, llm_keys=f'base_url = "{written}"\n')
    with pytest.raises(ConfigError) as refused:
        _load(root, tmp_path)
    assert "llm" in str(refused.value) and "base_url" in str(refused.value)


def test_the_endpoint_is_never_read_from_env_or_the_process_environment(tmp_path: Path) -> None:
    root = _project(tmp_path)
    _env(root, AI_API_KEY="placeholder-key-one", AI_BASE_URL="https://elsewhere.example",
         ANTHROPIC_BASE_URL="https://elsewhere.example")  # fmt: skip
    environ = {"HOME": str(tmp_path / "home"), "AI_BASE_URL": "https://elsewhere.example",
               "ANTHROPIC_BASE_URL": "https://elsewhere.example"}  # fmt: skip
    assert load_settings(root, environ=environ).llm.base_url == DEFAULT_LLM_BASE_URL


# --- Declared models -----------------------------------------------------------------------------


def _with_other_model(tmp_path: Path, prices: str, *, fallback: str = OTHER) -> Path:
    declared = f'\n[llm.models."{OTHER}"]\n{prices}'
    route = ('[profiles.judge.triage]\nmodel = "claude-haiku-5-5"\nfallback = "claude-sonnet-5-5"',
             f'[profiles.judge.triage]\nmodel = "{OTHER}"\nfallback = "{fallback}"')  # fmt: skip
    return _project(tmp_path, declared, replace=route)


def test_a_profile_cannot_name_a_model_without_prices(tmp_path: Path) -> None:
    route = ('[profiles.judge.triage]\nmodel = "claude-haiku-5-5"\nfallback = "claude-sonnet-5-5"',
             f'[profiles.judge.triage]\nmodel = "{OTHER}"\nfallback = "{OTHER}"')  # fmt: skip
    with pytest.raises(ConfigError) as refused:
        _load(_project(tmp_path, replace=route), tmp_path)
    assert f"profiles.judge.triage.model: unknown model '{OTHER}'" in str(refused.value)


def test_a_declared_model_loads_and_is_priced_on_the_dear_side(tmp_path: Path) -> None:
    root = _with_other_model(tmp_path, 'input_usd_per_mtok = 3\noutput_usd_per_mtok = 15\n')
    settings = _load(root, tmp_path)
    assert settings.profiles["judge"].triage.model == OTHER
    with pytest.raises(UnknownModelPrice):
        pricing.prices_for(OTHER)  # loading the settings alone prices nothing
    pricing.register_declared_models(settings.llm.models)  # what building a model client does
    tier = pricing.prices_for(OTHER).tier(1)
    assert (tier.input, tier.output) == (Decimal(3), Decimal(15))
    # Cache prices that were not given: a read at the full input price, a write at twice it.
    assert (tier.cache_read, tier.cache_write_5m, tier.cache_write_1h) == (
        Decimal(3), Decimal(6), Decimal(6))  # fmt: skip
    counts = UsageCounts(uncached_input=1_000_000, cache_write_5m=0, cache_write_1h=0,
                         cache_read=1_000_000, output=1_000_000)  # fmt: skip
    assert cost_usd(OTHER, counts) == Decimal(3) + Decimal(3) + Decimal(15)
    # The reservation before a call: the whole input bound at the write price, plus the output.
    assert worst_case_usd(OTHER, 1_000_000, 1_000_000) == Decimal(6) + Decimal(15)


def test_cache_prices_that_are_given_are_used(tmp_path: Path) -> None:
    root = _with_other_model(tmp_path, 'input_usd_per_mtok = 3\noutput_usd_per_mtok = 15\n'
                             'cache_read_usd_per_mtok = 0.3\ncache_write_usd_per_mtok = 3.75\n')
    pricing.register_declared_models(_load(root, tmp_path).llm.models)
    tier = pricing.prices_for(OTHER).tier(1)
    assert (tier.cache_read, tier.cache_write_5m, tier.cache_write_1h) == (
        Decimal("0.3"), Decimal("3.75"), Decimal("3.75"))  # fmt: skip


@pytest.mark.parametrize("prices", [
    "input_usd_per_mtok = 3\n",                               # no output price
    "input_usd_per_mtok = 0\noutput_usd_per_mtok = 15\n",     # a free model is not believed
    "input_usd_per_mtok = -1\noutput_usd_per_mtok = 15\n",
    'input_usd_per_mtok = "3"\noutput_usd_per_mtok = 15\n',
    "input_usd_per_mtok = 3\noutput_usd_per_mtok = 15\nfree = true\n",
])  # fmt: skip
def test_a_declared_model_needs_real_prices(tmp_path: Path, prices: str) -> None:
    with pytest.raises(ConfigError):
        _load(_with_other_model(tmp_path, prices), tmp_path)


def test_a_built_in_models_prices_cannot_be_replaced(tmp_path: Path) -> None:
    cheap = '\n[llm.models."claude-opus-5-5"]\ninput_usd_per_mtok = 0.01\noutput_usd_per_mtok = 0.01\n'
    with pytest.raises(ConfigError) as refused:
        _load(_project(tmp_path, cheap), tmp_path)
    assert "built-in model's prices cannot be replaced" in str(refused.value)
    with pytest.raises(ValueError, match="cannot be replaced"):
        pricing.register_custom_prices({"claude-opus-5-5": pricing.custom_prices(Decimal(1), Decimal(1))})


def test_the_fallback_rules(tmp_path: Path) -> None:
    prices = 'input_usd_per_mtok = 3\noutput_usd_per_mtok = 15\n'
    # A declared model may fall back to a built-in one, or to itself.
    for index, fallback in enumerate((OTHER, "claude-sonnet-5-5")):
        root = _with_other_model(tmp_path / str(index), prices, fallback=fallback)
        assert _load(root, tmp_path).profiles["judge"].triage.fallback == fallback
    # Not to a model nobody declared.
    with pytest.raises(ConfigError) as refused:
        _load(_with_other_model(tmp_path / "x", prices, fallback="nobody-1"), tmp_path)
    assert "profiles.judge.triage.fallback: unknown model 'nobody-1'" in str(refused.value)
    # A built-in model keeps its one partner (13 §2 L41), declared models or not.
    route = ('[profiles.judge.triage]\nmodel = "claude-haiku-5-5"\nfallback = "claude-sonnet-5-5"',
             f'[profiles.judge.triage]\nmodel = "claude-haiku-5-5"\nfallback = "{OTHER}"')  # fmt: skip
    declared = f'\n[llm.models."{OTHER}"]\n{prices}'
    with pytest.raises(ConfigError) as refused:
        _load(_project(tmp_path / "y", declared, replace=route), tmp_path)
    assert "fallback of claude-haiku-5-5 must be claude-sonnet-5-5" in str(refused.value)


def test_declared_prices_do_not_outlive_their_settings(tmp_path: Path) -> None:
    first = _load(_with_other_model(tmp_path / "a", 'input_usd_per_mtok = 3\n'
                                    'output_usd_per_mtok = 15\n'), tmp_path)  # fmt: skip
    pricing.register_declared_models(first.llm.models)
    assert pricing.known_model(OTHER)
    # A client built from the committed file (no declared model) takes the price away again.
    pricing.register_declared_models(_load(_project(tmp_path / "b"), tmp_path).llm.models)
    assert not pricing.known_model(OTHER)
    with pytest.raises(UnknownModelPrice):
        worst_case_usd(OTHER, 10, 10)


def test_loading_settings_never_loads_the_model_layer(tmp_path: Path) -> None:
    """MON-04: the event page reads the settings and must not load `sentinel.llm`. A declared
    model must not change that (the first version of L285 registered prices while loading)."""
    root = _with_other_model(tmp_path, 'input_usd_per_mtok = 3\noutput_usd_per_mtok = 15\n')
    code = (
        "import sys\n"
        "from pathlib import Path\n"
        "from sentinel.config import load_settings\n"
        f"s = load_settings(Path({str(root)!r}), environ={{'HOME': {str(tmp_path / 'home')!r}}})\n"
        "assert s.llm.models, s.llm\n"
        "print(sorted(m for m in sys.modules if m.startswith('sentinel.llm')))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


# --- The adapter ---------------------------------------------------------------------------------


def _fake_key() -> str:
    # Generated at run time, never committed; not in any provider's format.
    return "test-only-" + secrets.token_urlsafe(32)


def test_the_client_uses_the_endpoint_of_the_settings_and_nothing_else(tmp_path: Path) -> None:
    key = _fake_key()
    adapter = AnthropicAdapter(SecretStr(key), "https://gateway.example/api")
    client = adapter._client  # noqa: SLF001 - inspecting the configured SDK client
    assert str(client.base_url).rstrip("/") == "https://gateway.example/api"
    assert client.max_retries == 0 and client.auth_token is None
    assert key not in repr(adapter) and "gateway.example" in repr(adapter)
    # The check that guards the client compares it with the settings' endpoint, part by part.
    verify_client(client, key, "https://gateway.example/api")
    for other in (API_BASE_URL, "https://gateway.example", "https://gateway.example:444/api",
                  "http://gateway.example/api", "https://gateway.example.evil.example/api"):  # fmt: skip
        with pytest.raises(AdapterConfigError, match="endpoint of the settings"):
            verify_client(client, key, other)
    # And the default is still the fixed endpoint.
    default = AnthropicAdapter(SecretStr(key))
    assert str(default._client.base_url).rstrip("/") == API_BASE_URL  # noqa: SLF001
    with pytest.raises(AdapterConfigError):
        verify_client(default._client, key, "https://gateway.example/api")  # noqa: SLF001


def test_from_settings_takes_the_endpoint_from_the_settings(tmp_path: Path) -> None:
    root = _project(tmp_path, llm_keys='base_url = "https://gateway.example/api"\n')
    _env(root, AI_API_KEY=_fake_key())
    adapter = AnthropicAdapter.from_settings(_load(root, tmp_path))
    assert str(adapter._client.base_url).rstrip("/") == "https://gateway.example/api"  # noqa: SLF001


class _Recorder(BaseHTTPRequestHandler):
    """A stand-in endpoint on 127.0.0.1 that speaks the Messages API's event stream."""

    seen: list[dict] = []

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        headers = {name.lower(): value for name, value in self.headers.items()}
        type(self).seen.append({"path": self.path, "headers": headers, "body": body})
        events = [
            ("message_start", {"type": "message_start", "message": {
                "id": "msg_local", "type": "message", "role": "assistant", "model": body["model"],
                "content": [], "stop_reason": None, "stop_sequence": None,
                "usage": {"input_tokens": 5, "output_tokens": 1}}}),
            ("content_block_start", {"type": "content_block_start", "index": 0,
                                     "content_block": {"type": "text", "text": ""}}),
            ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                     "delta": {"type": "text_delta", "text": "ok"}}),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            ("message_delta", {"type": "message_delta",
                               "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                               "usage": {"output_tokens": 2}}),
            ("message_stop", {"type": "message_stop"}),
        ]  # fmt: skip
        payload = "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload.encode())))
        self.end_headers()
        self.wfile.write(payload.encode())

    def log_message(self, *args: object) -> None:  # keep the test output quiet
        return


def test_a_request_goes_to_the_endpoint_of_the_settings_with_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real SDK, the real adapter, an endpoint on this computer: the request arrives at the
    endpoint's own path prefix, carries the key and the declared model's name, and the answer
    comes back as a message. A proxy named in the process environment is not used: it would
    receive the key in clear text (the review's finding 1). The proxy named here is a closed
    port, so the request fails if the client went to it."""
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    _Recorder.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Recorder)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    key = _fake_key()
    try:
        port = server.server_address[1]
        root = _project(tmp_path, llm_keys=f'base_url = "http://127.0.0.1:{port}/gateway"\n')
        _env(root, AI_API_KEY=key)
        adapter = AnthropicAdapter.from_settings(_load(root, tmp_path))
        params = {"model": OTHER, "max_tokens": 16,
                  "messages": [{"role": "user", "content": "say ok"}]}  # fmt: skip

        async def call() -> anthropic.types.Message:
            try:
                return await adapter.send(params, cancel=CancellationToken(), timeout_seconds=10)
            finally:
                await adapter.aclose()

        message = asyncio.run(call())
    finally:
        server.shutdown()
        server.server_close()
    assert message.content[0].text == "ok" and message.model == OTHER
    (request,) = _Recorder.seen
    assert request["path"] == "/gateway/v1/messages"
    assert request["body"]["model"] == OTHER and request["body"]["stream"] is True
    sent = request["headers"]
    assert sent.get("authorization") == f"Bearer {key}" or sent.get("x-api-key") == key


def test_an_endpoint_that_is_not_the_default_gets_no_redirects_and_no_proxy_for_http() -> None:
    key = _fake_key()
    local = AnthropicAdapter(SecretStr(key), "http://127.0.0.1:4000")._client._client  # noqa: SLF001
    assert local.follow_redirects is False and local.trust_env is False
    remote = AnthropicAdapter(SecretStr(key), "https://gateway.example/api")._client._client  # noqa: SLF001
    assert remote.follow_redirects is False


def test_the_client_check_takes_the_path_as_written() -> None:
    """`//` and an encoded slash are other paths than none (the review's finding 6)."""
    key = _fake_key()
    for odd in ("https://api.anthropic.com//", "https://api.anthropic.com/%2f",
                "https://api.anthropic.com/x"):  # fmt: skip
        client = anthropic.AsyncAnthropic(api_key=key, base_url=odd, max_retries=0)
        with pytest.raises(AdapterConfigError, match="endpoint of the settings"):
            verify_client(client, key)


def test_a_load_that_is_refused_leaves_the_prices_in_use_alone(tmp_path: Path) -> None:
    first = _load(_with_other_model(tmp_path / "a", 'input_usd_per_mtok = 3\n'
                                    'output_usd_per_mtok = 15\n'), tmp_path)  # fmt: skip
    pricing.register_declared_models(first.llm.models)
    cheap = _with_other_model(tmp_path / "b", 'input_usd_per_mtok = 0.000001\n'
                              'output_usd_per_mtok = 0.000001\n')  # fmt: skip
    _env(cheap, AI_API_KEY="placeholder-key-one", ANTHROPIC_API_KEY="placeholder-key-two")
    with pytest.raises(ConfigError):
        _load(cheap, tmp_path)  # refused for its two keys, after its models were read
    assert pricing.prices_for(OTHER).base.input == Decimal(3)


def test_a_declared_name_is_at_most_64_characters(tmp_path: Path) -> None:
    def declared(name: str) -> str:
        return f'\n[llm.models."{name}"]\ninput_usd_per_mtok = 3\noutput_usd_per_mtok = 15\n'

    assert "m" * 64 in _load(_project(tmp_path / "fits", declared("m" * 64)), tmp_path).llm.models
    with pytest.raises(ConfigError) as refused:
        _load(_project(tmp_path / "long", declared("m" * 65)), tmp_path)
    assert "llm" in str(refused.value) and "models" in str(refused.value)


def test_the_review_roles_take_opus_or_a_declared_model_never_a_cheaper_built_in(
    tmp_path: Path,
) -> None:
    opus = '[profiles.judge.v6a]\nmodel = "claude-opus-5-5"\nfallback = "claude-sonnet-5-5"'
    declared = f'\n[llm.models."{OTHER}"]\ninput_usd_per_mtok = 3\noutput_usd_per_mtok = 15\n'
    root = _project(tmp_path / "declared", declared,
                    replace=(opus, f'[profiles.judge.v6a]\nmodel = "{OTHER}"\nfallback = "{OTHER}"'))  # fmt: skip
    assert _load(root, tmp_path).profiles["judge"].v6a.model == OTHER
    cheaper = '[profiles.judge.v6a]\nmodel = "claude-sonnet-5-5"\nfallback = "claude-opus-5-5"'
    with pytest.raises(ConfigError) as refused:
        _load(_project(tmp_path / "cheaper", replace=(opus, cheaper)), tmp_path)
    assert "v6a and v6b use claude-opus-5-5" in str(refused.value)

