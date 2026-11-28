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
    PRIVATE_KEY_STANDIN,
    Redactor,
    close_private_key_blocks,
    marker,
    private_key_spans,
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


# --- R2-09: private keys cut before redaction (pages, heads, tails, hunks) ---------------------

B64 = string.ascii_letters + string.digits + "+/"


def key_lines(width: int = 64, count: int = 25) -> tuple[str, str, list[str]]:
    """Runtime fake key armour and body; every full line has both letter cases (as random
    base64 does), and the last line is short, as in real PEM output."""
    begin = "-----BEGIN " + "RSA PRIVATE" + " KEY-----"
    end = "-----END " + "RSA PRIVATE" + " KEY-----"
    body = []
    while len(body) < count:
        line = rand(width, B64)
        if line.lower() != line and line.upper() != line:
            body.append(line)
    body[-1] = body[-1][:24] + "=="
    return begin, end, body


def leaked(text: str, body: list[str]) -> list[str]:
    return [line for line in body if line in text]


def windows(lines: list[str]):
    for i in range(len(lines)):
        for j in range(i + 1, len(lines) + 1):
            yield i, j


def shows_key_text(text: str, body: list[str]) -> bool:
    """Any 12-character piece of any body line."""
    return any(line[k : k + 12] in text for line in body for k in range(0, len(line) - 11, 6))


def layouts(width: int = 64, count: int = 12) -> dict[str, tuple[list[str], list[str]]]:
    """A runtime fake key in the layouts of the review: plain, indented (YAML), diff `+` lines,
    and string literals in Python and Go source."""
    begin, end, body = key_lines(width=width, count=count)
    block = [begin, *body, end]
    return {
        "plain": (["# fixture", *block, "x = 1"], body),
        "yaml indented": (["key: |", *("    " + line for line in block), "port: 1"], body),
        "diff +": (["@@ -0,0 +1,9 @@", *("+" + line for line in block), " x = 1"], body),
        "py str concat": (
            ["KEY = (", *(f'    "{line}\\n"' for line in block), ")", "x = 1"],
            body,
        ),
        "go str concat": (
            ["var key = \"\" +", *(f'\t"{line}\\n" +' for line in block), '\t""', "x := 1"],
            body,
        ),
    }


@pytest.mark.parametrize("width", [64, 70, 76])
def test_r2_09_every_window_of_closed_text_shows_no_key_text(width: int) -> None:
    """Redact before cutting (R2-09): after `close_private_key_blocks`, every line window of
    every layout shows no key text, before and after the redactor; the taint fact is reported
    exactly for the windows that overlap a key line."""
    red = Redactor([])
    for name, (lines, body) in layouts(width=width).items():
        closed = close_private_key_blocks("\n".join(lines)).split("\n")
        assert len(closed) == len(lines), name
        key_rows = {i for i, line in enumerate(lines) if any(b in line for b in body[:-1])}
        for i, j in windows(closed):
            page = "\n".join(closed[i:j])
            assert not shows_key_text(page, body), (name, i, j)
            result = red.redact(page)
            assert not shows_key_text(result.text, body), (name, i, j)
            assert "PRIVATE KEY" not in result.text, (name, i, j)
            if key_rows & set(range(i, j)):
                assert "private_key" in result.facts.provider_kinds, (name, i, j)
                assert FactKind.PROVIDER_TOKEN in result.facts.facts
        # The lines around the block are kept as they are.
        assert closed[0] == lines[0] and closed[-1] == lines[-1], name


def test_r2_09_closing_keeps_text_around_the_block_and_is_idempotent() -> None:
    begin, end, body = key_lines(count=4)
    text = f'before\nKEY = "{begin}\n' + "\n".join(body) + f'\n{end}"  # after\nlast\n'
    closed = close_private_key_blocks(text)
    lines = closed.split("\n")
    assert lines[0] == "before" and lines[1] == f'KEY = "{PRIVATE_KEY_STANDIN}'
    assert lines[-3] == '"  # after' and lines[-2] == "last"
    assert closed.count("\n") == text.count("\n")
    assert close_private_key_blocks(closed) == closed
    assert close_private_key_blocks("no key here\n") == "no key here\n"
    result = Redactor([]).redact(PRIVATE_KEY_STANDIN)
    assert result.text == marker("private_key")
    assert result.facts.facts == {FactKind.PROVIDER_TOKEN}


def test_r2_09_partial_block_rule_on_raw_cuts() -> None:
    """The partial-block rule, kept: END without BEGIN masks from the start of the input, BEGIN
    without END masks to its end. Both report the taint fact, as a whole block does."""
    begin, end, body = key_lines()
    lines = ["# fixture", begin, *body, end, "x = 1"]
    red = Redactor([])
    whole = red.redact("\n".join(lines))
    assert whole.text == "# fixture\n" + marker("private_key") + "\nx = 1"
    for k in range(2, len(lines) - 1):  # every tail that starts inside the key
        tail = red.redact("\n".join(lines[k:]))
        assert not shows_key_text(tail.text, body), k
        assert tail.text == marker("private_key") + "\nx = 1", k
        assert tail.facts.facts == {FactKind.PROVIDER_TOKEN}, k
    for k in range(2, len(lines) - 1):  # every head that ends inside the key
        head = red.redact("\n".join(lines[:k]))
        assert not shows_key_text(head.text, body), k
        assert head.facts.facts == {FactKind.PROVIDER_TOKEN}, k


def test_r2_09_paged_reads_never_show_a_body_line() -> None:
    begin, end, body = key_lines()
    lines = [f"line {i}" for i in range(40)] + [begin, *body, end] + [f"tail {i}" for i in range(40)]
    closed = close_private_key_blocks("\n".join(lines)).split("\n")
    red = Redactor([])
    for size in (1, 3, 7, 400):
        for page in range(0, len(closed), size):
            out = red.redact("\n".join(closed[page : page + size]) + "\n").text
            assert not shows_key_text(out, body), (size, page)


def test_r2_09_head_and_tail_split() -> None:
    begin, end, body = key_lines()
    lines = ["noise"] * 5 + [begin, *body, end] + ["noise"] * 5
    red = Redactor([])
    for cut in range(6, 3 + len(body)):
        head = red.redact("\n".join(lines[:cut]))
        tail = red.redact("\n".join(lines[cut + 3 :]))
        assert leaked(head.text + tail.text, body) == [], cut
        assert "private_key" in head.facts.provider_kinds
        assert "private_key" in tail.facts.provider_kinds


def test_r2_09_sandbox_capture_tail_starting_inside_a_key_is_masked() -> None:
    """The real head and tail capture: a stream too large for both, with a key that crosses
    the head cut and another that crosses the tail cut. Neither part shows key text."""
    from sentinel.sandbox.capture import StreamCapture

    begin, end, body = key_lines(count=40)
    key = "\n".join([begin, *body, end]) + "\n"
    filler = "".join(f"test line {i} passed\n" for i in range(400))
    stream = "start\n" + key + filler + key + "1 failed, 3 passed\n"
    red = Redactor([])
    seen_inside = 0
    for head_bytes, tail_bytes in ((700, 900), (1500, 1500), (2000, 2400), (300, 2000)):
        capture = StreamCapture(head_bytes, tail_bytes)
        capture.feed(stream.encode())
        got = capture.result()
        assert got.truncated
        for part in (got.head, got.tail):
            inside = shows_key_text(part, body) and begin not in part
            seen_inside += inside
            result = red.redact(part)
            assert not shows_key_text(result.text, body), (head_bytes, tail_bytes)
            if shows_key_text(part, body):
                assert result.facts.facts == {FactKind.PROVIDER_TOKEN}
        assert red.redact(got.tail).text.endswith("1 failed, 3 passed\n")
    assert seen_inside >= 2  # the cases really start a tail inside a key


def test_r2_09_armour_lines_sharing_dashes() -> None:
    end = "-----END " + "RSA PRIVATE" + " KEY-----"
    begin_rest = "BEGIN " + "RSA PRIVATE" + " KEY-----"
    body = [rand(50, B64) for _ in range(4)]
    text = "pre\n" + end + begin_rest + "\n" + "\n".join(body) + "\n"
    out = Redactor([]).redact(text).text
    assert leaked(out, body) == []


# --- N-01: only private-key armour is a private key (D14 (c): taint from an actual exposure) ---


def armoured(label: str, lines: int, width: int = 64) -> str:
    body = [rand(width, B64) for _ in range(lines)]
    body.append(rand(20, B64) + "==")
    return f"-----BEGIN {label}-----\n" + "\n".join(body) + f"\n-----END {label}-----\n"


def n01_texts() -> dict[str, str]:
    """The reviewer's N-01 cases, made at runtime: none of them is private-key material."""
    return {
        "public certificate": armoured("CERTIFICATE", 19),
        "trusted certificate": armoured("TRUSTED CERTIFICATE", 12),
        "certificate request": armoured("CERTIFICATE REQUEST", 13),
        "new certificate request": armoured("NEW CERTIFICATE REQUEST", 13),
        "public key": armoured("PUBLIC KEY", 7),
        "rsa public key": armoured("RSA PUBLIC KEY", 5),
        "pgp public key block": armoured("PGP PUBLIC KEY BLOCK", 9),
        "ssh public key line": "ssh-ed25519 " + rand(68, B64) + " dev@host\n",
        "dh parameters": armoured("DH PARAMETERS", 6),
        "mime base64 at 76": "\n".join(rand(76, B64) for _ in range(16)) + "\n",
        "base64 in quoted 64-char chunks": "IMG = (\n"
        + "".join(f'    "{rand(64, B64)}"\n' for _ in range(13))
        + ")\n",
        "plain 64-wide base64": "\n".join(rand(64, B64) for _ in range(20)) + "\n",
        "plain 70-wide base64": "\n".join(rand(70, B64) for _ in range(20)) + "\n",
        "one 64-char line then code": "    " + rand(64, B64) + "\n    return 1\n",
        "diff of base64 lines": "@@ -1,3 +1,3 @@\n"
        + "".join(f"+{rand(64, B64)}\n" for _ in range(3))
        + f"-{rand(64, B64)}\n",
        "certificate chain": armoured("CERTIFICATE", 8) + armoured("CERTIFICATE", 8),
    }


@pytest.mark.parametrize("name", sorted(n01_texts()))
def test_n01_public_material_and_base64_pass_unmasked_and_untainted(name: str) -> None:
    text = n01_texts()[name]
    for red in (Redactor([]), Redactor([rand(48)])):
        result = red.redact(text)
        assert result.text == text, name
        assert result.facts.facts == frozenset(), name
        assert not result.facts.secret_found
    assert close_private_key_blocks(text) == text
    assert list(private_key_spans(text)) == []
    # Every page and every tail of it too: no cut makes it look like a key.
    lines = text.split("\n")
    for k in range(len(lines)):
        assert Redactor([]).redact("\n".join(lines[k:])).facts.facts == frozenset(), (name, k)
        assert Redactor([]).redact("\n".join(lines[:k])).facts.facts == frozenset(), (name, k)


def test_n01_certificate_next_to_a_private_key_only_the_key_is_masked() -> None:
    cert = armoured("CERTIFICATE", 6)
    begin, end, body = key_lines(count=5)
    text = cert + "\n".join([begin, *body, end]) + "\n" + cert
    result = Redactor([]).redact(text)
    assert result.text == cert + marker("private_key") + "\n" + cert
    assert result.facts.provider_kinds == {"private_key"}


def test_r2_09_multi_line_registered_value_lines() -> None:
    lines = [rand(40) for _ in range(5)]
    value = "\n".join(lines)
    red = Redactor([value])
    for k in range(len(lines)):
        out = red.redact("prefix\n" + "\n".join(lines[k:k + 2]) + "\nsuffix")
        assert not any(line in out.text for line in lines), k
        assert out.facts.registered_hits >= 1


def test_r2_09_ids_and_ordinary_lines_stay_readable() -> None:
    lines = [
        secrets.token_hex(32),  # 64 hex
        secrets.token_hex(32).upper(),  # 64 upper hex
        secrets.token_hex(35),  # 70 hex
        "x" * 64,
        "a" * 70,
        "=" * 64,
        "-" * 70,
        str(uuid.uuid4()),
        new_ulid(),
    ]
    text = "\n".join(lines)
    result = Redactor([]).redact(text)
    assert result.text == text
    assert result.facts.facts == frozenset()


def test_r2_13_overlapping_copy_on_a_longer_period() -> None:
    c = "q"
    value = c + c + rand(20) + c + c
    red = Redactor([value])
    for text in (value + value[1:], value + value[2:], "x" + value + value[1:] + value[1:]):
        out = red.redact(text).text
        for k in range(MIN_VALUE_CHARS, len(value)):
            assert value[-k:] not in out and value[:k] not in out


def test_r2_17_no_repr_shows_a_value(red: Redactor, registered: str) -> None:
    assert registered not in repr(red._needles)  # noqa: SLF001
    assert registered not in repr(red)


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

#: The fixed limit per input. Measured on the development host at about 0.08 s per input when
#: idle; with parallel test runs the same input took over 1 s, so the bound is 5 s. A
#: backtracking pattern would take far longer than that, or never finish, at this size.
REDOS_LIMIT_S = 5.0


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
        # R2-09 additions: orphan END lines, alternating armour, body-line near-misses, one huge
        # base64 line, a huge run of spaces before a body-like line.
        "pem_end_flood": fill("-----END " + "RSA PRIVATE" + " KEY-----\n"),
        "pem_alternating": fill(
            "-----END " + "RSA PRIVATE" + " KEY-----\n-----BEGIN " + "RSA PRIVATE" + " KEY-----\n"
        ),
        "body_near_miss_65": fill("Ab" * 32 + "c\n"),
        "body_near_miss_69": fill("Ab" * 34 + "c\n"),
        "body_lines_64": fill("Ab0+" * 16 + "\n"),
        "one_base64_line": fill("Ab0+"),
        "spaces_then_body": " " * (size - 80) + "Ab0+" * 16,
        "diff_markers": fill("+ \t+-" * 8 + "\n"),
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
        # The pre-cut step (R2-09) is linear too, and adds at most one stand-in per block.
        start = time.perf_counter()
        closed = close_private_key_blocks(text)
        elapsed = time.perf_counter() - start
        assert elapsed < REDOS_LIMIT_S, f"close {name}: {elapsed:.3f} s"
        assert len(closed) <= len(text) + len(PRIVATE_KEY_STANDIN) * (text.count("KEY-----") + 1)


#: The kill thread's record write (13 §2 L29, L64): the EventSink hook runs the redactor
#: inside it, so a kill-path event must be redacted well within this (R2-16).
KILL_WRITE_BOUND_S = 0.2


def test_r2_16_kill_path_events_fit_the_200_ms_write(registered: str) -> None:
    from sentinel.domain.common import Actor, utc_now
    from sentinel.domain.events import KillRequestedData
    from sentinel.domain.run import KillChannel, KillScope

    red = Redactor([registered, rand(64), rand(40)])
    payload = KillRequestedData(
        channel=KillChannel.CLI,
        scope=KillScope.GLOBAL,
        actor=Actor.OPERATOR,
        reason="operator stop " + rand(200),
        requested_at=utc_now(),
    ).model_dump(mode="json")
    report = {"steps": [{"step": i, "detail": rand(200), "ms": i} for i in range(7)]}
    start = time.perf_counter()
    for _ in range(10):
        red("kill requested")
        red.redact_json(payload)
        red.redact_json(report)
    per_event = (time.perf_counter() - start) / 10
    assert per_event < KILL_WRITE_BOUND_S / 10, f"{per_event * 1000:.2f} ms"


def _best_of(red: Redactor, text: str, runs: int = 3) -> float:
    best = float("inf")
    for _ in range(runs):
        start = time.perf_counter()
        red.redact(text)
        best = min(best, time.perf_counter() - start)
    return best


def _best_close(text: str, runs: int = 3) -> float:
    best = float("inf")
    for _ in range(runs):
        start = time.perf_counter()
        close_private_key_blocks(text)
        best = min(best, time.perf_counter() - start)
    return best


def _interleaved(fn, small: str, large: str, runs: int = 5) -> tuple[float, float]:
    """Best of `runs` for each size, measured alternately, so both sizes see the same load."""
    best_small = best_large = float("inf")
    for _ in range(runs):
        start = time.perf_counter()
        fn(small)
        best_small = min(best_small, time.perf_counter() - start)
        start = time.perf_counter()
        fn(large)
        best_large = min(best_large, time.perf_counter() - start)
    return max(best_small, 1e-4), best_large


def test_redos_time_grows_linearly() -> None:
    """Four times the input must cost far less than sixteen times the time (quadratic)."""
    red = _redactor_for_redos()
    small = _adversarial(MAX_INPUT_CHARS // 4)
    large = _adversarial(MAX_INPUT_CHARS)
    for name in small:
        t_small, t_large = _interleaved(red.redact, small[name], large[name])
        assert t_large / t_small < 10, f"{name}: {t_small:.4f} s -> {t_large:.4f} s"
        c_small, c_large = _interleaved(close_private_key_blocks, small[name], large[name])
        assert c_large / c_small < 10, f"close {name}: {c_small:.4f} s -> {c_large:.4f} s"
