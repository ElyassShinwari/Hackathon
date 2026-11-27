# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P2-06c redactor (13 §2 L20, L34, L64; 04 §6; REG TA; T-07).

Every secret-shaped string here is generated at runtime from fragments (05 §1 rules 5 and 7;
CL rule 2): no credential-shaped literal is ever written into this file.
"""

from __future__ import annotations

import json
import secrets
import string
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from pydantic import SecretStr

from sentinel.domain.common import new_ulid
from sentinel.domain.tools import FactKind
from sentinel.policy import redactor as redactor_module
from sentinel.policy.redactor import (
    MARKER_OVER_CAP,
    MAX_INPUT_CHARS,
    MAX_VALUE_CHARS,
    MAX_VALUES,
    MIN_VALUE_CHARS,
    Redactor,
    marker,
)

ALNUM = string.ascii_letters + string.digits
UPPER_DIGITS = string.ascii_uppercase + string.digits


def rand(n: int, alphabet: str = ALNUM) -> str:
    return "".join(secrets.choice(alphabet) for _ in range(n))


# Provider-shaped fakes, built at runtime from fragments.
def fake_anthropic() -> str:
    return "sk" + "-ant-" + "api03-" + rand(90, ALNUM + "_-")


def fake_github_classic() -> str:
    return "gh" + "p_" + rand(36)


def fake_github_fine_grained() -> str:
    return "github" + "_pat_" + rand(22) + "_" + rand(59)


def fake_aws_key_id() -> str:
    return "AK" + "IA" + rand(16, UPPER_DIGITS)


def fake_aws_secret_line() -> str:
    return "aws_secret" + "_access_key = " + rand(40, ALNUM + "/+")


def fake_google_key() -> str:
    return "AI" + "za" + rand(35, ALNUM + "_-")


def fake_azure_connection() -> str:
    return "DefaultEndpointsProtocol=https;Account" + "Key=" + rand(86, ALNUM + "+/") + "=="


def fake_private_key(with_end: bool = True) -> str:
    begin = "-----BEGIN " + "RSA PRIVATE" + " KEY-----"
    end = "-----END " + "RSA PRIVATE" + " KEY-----"
    body = "\n".join(rand(64, ALNUM + "+/") for _ in range(5))
    return f"{begin}\n{body}\n{end}" if with_end else f"{begin}\n{body}\n"


@pytest.fixture
def registered() -> str:
    return rand(48)


@pytest.fixture
def red(registered: str) -> Redactor:
    return Redactor([SecretStr(registered)])


def test_masks_registered_value(red: Redactor, registered: str) -> None:
    result = red.redact(f"before {registered} after")
    assert registered not in result.text
    assert result.text == f"before {marker('secret')} after"
    assert result.facts.facts == {FactKind.REGISTERED_SECRET}
    assert result.facts.registered_hits == 1


@pytest.mark.parametrize(
    ("make", "kind"),
    [
        (fake_anthropic, "anthropic_key"),
        (fake_github_classic, "github_token"),
        (fake_github_fine_grained, "github_token"),
        (fake_aws_key_id, "aws_key"),
        (fake_aws_secret_line, "aws_key"),
        (fake_google_key, "gcp_key"),
        (fake_azure_connection, "azure_key"),
        (fake_private_key, "private_key"),
        (lambda: fake_private_key(with_end=False), "private_key"),
    ],
)
def test_masks_provider_patterns(red: Redactor, make, kind: str) -> None:
    token = make()
    result = red.redact(f"log line: {token} end")
    assert token not in result.text
    assert marker(kind) in result.text
    assert kind in result.facts.provider_kinds
    assert result.facts.facts == {FactKind.PROVIDER_TOKEN}


def test_private_key_without_end_masks_to_the_end(red: Redactor) -> None:
    key = fake_private_key(with_end=False)
    result = red.redact("head\n" + key + "tail that may still be key material")
    assert result.text == "head\n" + marker("private_key")


def test_ids_stay_readable(red: Redactor) -> None:
    ids = [
        secrets.token_hex(20),  # 40-hex commit ID
        secrets.token_hex(20)[:7],  # short commit ID
        secrets.token_hex(32),  # 64-hex digest
        str(uuid.uuid4()),
        new_ulid(),
    ]
    text = "commit " + " ".join(ids) + " done"
    result = red.redact(text)
    assert result.text == text
    assert result.facts.facts == frozenset()


def test_short_values_are_not_registered() -> None:
    values = ["true", "1", "8765", rand(MIN_VALUE_CHARS - 1), rand(MIN_VALUE_CHARS)]
    red = Redactor(values)
    assert red.skipped_short_values == 4
    text = "flag=true port=8765 count=1 " + values[4]
    result = red.redact(text)
    assert "flag=true port=8765 count=1 " in result.text
    assert values[4] not in result.text


def test_from_settings_uses_only_the_settings_object(registered: str) -> None:
    settings = SimpleNamespace(redaction_values=(SecretStr(registered),))
    red = Redactor.from_settings(settings)
    assert registered not in red.redact(registered).text


def test_from_real_settings_registers_every_env_value(tmp_path: Path) -> None:
    """With the lead's `load_settings()` on a temporary project (never the checkout's `.env`):
    named keys, an ignored key's value (L34) and unknown keys are registered; short values are
    not (MIN_VALUE_CHARS)."""
    from sentinel.config import load_settings

    root = tmp_path / "project"
    root.mkdir()
    repo_toml = Path(__file__).resolve().parents[2] / "sentinel.toml"
    (root / "sentinel.toml").write_text(repo_toml.read_text(encoding="utf-8"), encoding="utf-8")
    values = {
        "ANTHROPIC_API_KEY": rand(60),
        "ANTHROPIC_AUTH_TOKEN": rand(40),
        "SENTINEL_AUDIT_KEY": secrets.token_hex(32),
        "SOME_OTHER_KEY": rand(24),
        "DEBUG": "true",
    }
    env = root / ".env"
    env.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    env.chmod(0o600)
    settings = load_settings(root, environ={"HOME": str(tmp_path / "home")})
    red = Redactor.from_settings(settings)
    assert red.skipped_short_values == 1
    text = " ".join(values.values())
    out = red.redact(text).text
    for key, value in values.items():
        if key == "DEBUG":
            assert value in out
        else:
            assert value not in out


def test_callable_form_for_the_writer(registered: str, red: Redactor) -> None:
    assert red(f"value={registered}") == f"value={marker('secret')}"


def test_with_the_p2_03_event_writer(tmp_path: Path, registered: str, red: Redactor) -> None:
    """SEC-01, event and blob part (L64): through P2-03's real writer, neither a registered
    value nor a provider token reaches the JSONL trace or the blob store."""
    from sink_support import heartbeat, make_writer, run_created

    token = fake_github_classic()
    writer = make_writer(tmp_path / "data", redactor=red)
    run_id = new_ulid()
    assert writer.write(run_created(run_id)).persisted
    draft = heartbeat(
        run_id, summary=f"saw {registered}", data={"out": f"t={token}", registered: [registered]}
    )
    assert writer.write(draft).persisted
    blob = writer.put_blob(f"request with {registered} and {token}".encode())
    assert blob.sha256 is not None
    stored = b"".join(p.read_bytes() for p in (tmp_path / "data").rglob("*") if p.is_file())
    assert registered.encode() not in stored
    assert token.encode() not in stored
    assert marker("secret").encode() in stored


def test_module_reads_no_files_and_logs_nothing() -> None:
    source = Path(redactor_module.__file__).read_text(encoding="utf-8")
    for forbidden in ("import logging", "dotenv", "open(", "os.environ", "print("):
        assert forbidden not in source


def test_repr_never_shows_a_value(red: Redactor, registered: str) -> None:
    assert registered not in repr(red)
    assert registered not in str(red)


def test_json_and_url_forms_are_masked() -> None:
    value = 'p"a\\ss/' + rand(12) + " é"
    red = Redactor([value])
    for ensure_ascii in (True, False):
        serialised = json.dumps({"k": value}, ensure_ascii=ensure_ascii)
        out = red.redact(serialised).text
        assert json.dumps(value, ensure_ascii=ensure_ascii)[1:-1] not in out
    assert quote(value, safe="") not in red.redact("u=" + quote(value, safe="")).text


def test_overlapping_and_nested_values_are_merged() -> None:
    inner = rand(10)
    outer = rand(5) + inner + rand(5)
    red = Redactor([inner, outer])
    result = red.redact(f"[{outer}] [{inner}]")
    assert result.text == f"[{marker('secret')}] [{marker('secret')}]"


def test_self_overlapping_value_is_masked_whole() -> None:
    red = Redactor(["ab" * 4])
    result = red.redact("x " + "ab" * 7 + "a y")
    assert result.text == f"x {marker('secret')}a y"


def test_over_cap_never_leaks_a_partial_value() -> None:
    cap = 64 * 1024
    value = rand(200)
    red = Redactor([value], max_input_chars=cap)
    guard = 1024
    # The value straddles the cut point (cap - guard) and the cap itself.
    for start in (cap - guard - 100, cap - 100):
        text = "x" * start + value + "y" * (cap * 2)
        result = red.redact(text)
        assert result.facts.truncated
        assert result.text.endswith(MARKER_OVER_CAP)
        for k in range(MIN_VALUE_CHARS, len(value) + 1, 8):
            assert value[:k] not in result.text
        assert len(result.text) <= cap
    assert FactKind.TRUNCATED in red.redact("z" * (cap + 1)).facts.facts


def test_redact_json(registered: str, red: Redactor) -> None:
    token = fake_github_classic()
    data = {
        "summary": f"ran with {registered}",
        registered: [1, 2.5, True, None, {"nested": token}],
        "ok": "plain",
    }
    out, facts = red.redact_json(data)
    dumped = json.dumps(out)
    assert registered not in dumped and token not in dumped
    assert out["ok"] == "plain"
    assert out[marker("secret")][:4] == [1, 2.5, True, None]
    assert facts.facts == {FactKind.REGISTERED_SECRET, FactKind.PROVIDER_TOKEN}
    with pytest.raises(TypeError):
        red.redact_json({"x": object()})
    deep: list = []
    node = deep
    for _ in range(100):
        child: list = []
        node.append(child)
        node = child
    node.append(registered)
    out, facts = red.redact_json(deep)
    assert registered not in json.dumps(out)
    assert facts.truncated


def test_redact_json_long_value_with_a_spent_budget() -> None:
    value = rand(3000)
    red = Redactor([value], max_input_chars=16 * 1024)
    # About 1,300 characters of budget remain when the first copy arrives: it is still
    # processed whole (each string gets at least twice the guard), then the budget is spent and
    # the second copy becomes the over-cap marker.
    data = ["f" * 4000, "g" * 4000, "h" * 4000, "i" * 3000, "pre " + value + " post", value]
    out, facts = red.redact_json(data)
    assert out[4] == "pre " + marker("secret") + " post"
    assert out[5] == MARKER_OVER_CAP
    dumped = json.dumps(out)
    for k in range(MIN_VALUE_CHARS, len(value) + 1, 50):
        assert value[:k] not in dumped
    assert facts.truncated


def test_redact_bytes_keeps_invalid_utf8(registered: str, red: Redactor) -> None:
    data = b"\xff\xfe raw " + registered.encode() + b" \x80 end"
    out, facts = red.redact_bytes(data)
    assert registered.encode() not in out
    assert out.startswith(b"\xff\xfe raw ") and out.endswith(b" \x80 end")
    assert facts.registered_hits == 1


def test_idempotent(red: Redactor, registered: str) -> None:
    once = red.redact(f"{registered} {fake_anthropic()} {fake_private_key()}").text
    assert red.redact(once).text == once


def test_construction_limits() -> None:
    with pytest.raises(ValueError):
        Redactor([rand(20) for _ in range(MAX_VALUES + 1)])
    with pytest.raises(ValueError):
        Redactor([rand(MAX_VALUE_CHARS + 1)])
    with pytest.raises(ValueError):
        Redactor([], max_input_chars=MAX_INPUT_CHARS + 1)
    with pytest.raises(TypeError):
        Redactor([]).redact(b"bytes")  # type: ignore[arg-type]


# --- ReDoS (T-07): adversarial input at the capped size, within a fixed time limit -----------

#: The fixed limit per input. Measured on the development host at about 0.08 s per input; a
#: backtracking pattern would take many seconds or never finish at this size.
REDOS_LIMIT_S = 1.0


def _adversarial(size: int) -> dict[str, str]:
    """Inputs aimed at each pattern's structure: prefix floods with near-misses, an unclosed
    private-key flood, context-pattern floods, and a run of the registered value's period."""

    def fill(unit: str) -> str:
        return (unit * (size // len(unit) + 1))[:size]

    return {
        "anthropic_prefix_flood": fill("sk" + "-ant-"),
        "github_near_miss": fill("gh" + "p_" + rand(29) + " "),
        "github_pat_flood": fill("github" + "_pat_"),
        "aws_flood": fill("AK" + "IA" + "A" * 15),
        "aws_secret_context": fill("aws_secret" + "_access_key = " + "a" * 39 + "!"),
        "google_flood": fill("AI" + "za" + "b" * 34 + "."),
        "azure_flood": fill("Account" + "Key=" + "c" * 19 + ";"),
        "sas_flood": fill("&sig=" + "%" * 19 + "!"),
        "pem_begin_flood": fill("-----BEGIN " + "RSA PRIVATE" + " KEY-----"),
        "pem_header_near_miss": fill("-----BEGIN " + "A " * 20 + "PRIVATE KE-----"),
        "periodic_value_run": fill("ab"),
        "random_alnum": rand(size),
    }


def _redactor_for_redos() -> Redactor:
    return Redactor([rand(64), "ab" * 6, "x" * 40])


def test_redos_adversarial_input_at_the_cap_is_bounded() -> None:
    red = _redactor_for_redos()
    for name, text in _adversarial(MAX_INPUT_CHARS + 1000).items():
        start = time.perf_counter()
        result = red.redact(text)
        elapsed = time.perf_counter() - start
        assert elapsed < REDOS_LIMIT_S, f"{name}: {elapsed:.3f} s"
        assert len(result.text) <= MAX_INPUT_CHARS + len(MARKER_OVER_CAP)


def _best_of(red: Redactor, text: str, runs: int = 3) -> float:
    best = float("inf")
    for _ in range(runs):
        start = time.perf_counter()
        red.redact(text)
        best = min(best, time.perf_counter() - start)
    return best


def test_redos_time_grows_linearly() -> None:
    """Four times the input must cost far less than sixteen times the time (quadratic)."""
    red = _redactor_for_redos()
    small = _adversarial(MAX_INPUT_CHARS // 4)
    large = _adversarial(MAX_INPUT_CHARS)
    for name in small:
        t_small = max(_best_of(red, small[name]), 1e-4)
        t_large = _best_of(red, large[name])
        assert t_large / t_small < 10, f"{name}: {t_small:.4f} s -> {t_large:.4f} s"
