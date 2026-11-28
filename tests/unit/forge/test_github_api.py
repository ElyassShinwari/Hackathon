# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The GitHub request function (P3-04a acceptance c): allowlist, capability absence, redirects,
error classes, no internal retry. All HTTP is an `httpx.MockTransport`; no network."""

from __future__ import annotations

import re
import secrets

import httpx
import pytest
from pydantic import SecretStr

from sentinel.forge.github_api import (
    ALLOWED_ENDPOINTS,
    DEFAULT_LOG_HOSTS,
    GithubApi,
    GithubAuthError,
    GithubPermanentError,
    GithubRequestRefused,
    GithubTransientError,
    PullRequestWriter,
)

REPO = "example-org/roombook-sandbox"
LOG_HOST = "pipelines.actions.githubusercontent.com"
FORBIDDEN_WORDS = re.compile(
    r"merge|delete|force|comment|label|dispatch|settings|hooks|secrets|branches|refs|git/|"
    r"reviews|assignees|collaborators|keys|rulesets|protection|contents",
    re.IGNORECASE,
)


class Recorder:
    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.responses.pop(0) if self.responses else httpx.Response(200, json={})
        if isinstance(item, Exception):
            raise item
        return item


def make(rec: Recorder, token: str | None = None, **kwargs: object) -> tuple[GithubApi, str]:
    value = token or "tk" + secrets.token_hex(10)
    api = GithubApi(
        owner_repo=REPO,
        token=SecretStr(value),
        transport=httpx.MockTransport(rec),
        **kwargs,  # type: ignore[arg-type]
    )
    return api, value


# --- the allowlist --------------------------------------------------------------------------


def test_the_list_has_exactly_one_write_and_no_forbidden_capability() -> None:
    writes = [(m, t) for m, t in ALLOWED_ENDPOINTS if m != "GET"]
    assert writes == [("POST", "/repos/{repo}/pulls")]
    assert {m for m, _ in ALLOWED_ENDPOINTS} == {"GET", "POST"}
    for _method, template in ALLOWED_ENDPOINTS:
        assert FORBIDDEN_WORDS.search(template) is None, template
        assert template.startswith("/repos/{repo}")


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("PUT", f"/repos/{REPO}/pulls/1/merge"),
        ("DELETE", f"/repos/{REPO}/git/refs/heads/x"),
        ("POST", f"/repos/{REPO}/issues/1/comments"),
        ("POST", f"/repos/{REPO}/issues/1/labels"),
        ("PATCH", f"/repos/{REPO}/pulls/1"),
        ("POST", f"/repos/{REPO}/actions/workflows/ci.yml/dispatches"),
        ("POST", f"/repos/{REPO}/actions/runs/5/rerun"),
        ("PATCH", f"/repos/{REPO}"),
        ("PUT", f"/repos/{REPO}/branches/main/protection"),
        ("POST", f"/repos/{REPO}/issues"),
        ("POST", f"/repos/{REPO}/pulls/1/reviews"),
        ("GET", f"/repos/{REPO}/contents/.github/workflows/ci.yml"),
        ("GET", f"/repos/other-org/{REPO.split('/')[1]}"),
        ("GET", f"/repos/{REPO}-two/issues"),
        ("GET", f"/repos/{REPO}/../other/issues"),
        ("GET", f"/repos/{REPO}/issues/abc"),
        ("GET", f"/repos/{REPO}/issues/0"),
        ("GET", "/user"),
        ("GET", "https://evil.example/repos/x"),
        ("GET", "//evil.example/repos/x"),
        ("GET", f"/repos/{REPO}/pulls?x=1"),
        ("get", f"/repos/{REPO}"),
    ],
)
def test_anything_else_is_refused_locally_with_no_request(method: str, path: str) -> None:
    rec = Recorder()
    api, _ = make(rec)
    with pytest.raises(GithubRequestRefused):
        api.request(method, path)
    assert rec.requests == []


def test_every_listed_endpoint_is_accepted_for_the_one_repository() -> None:
    samples = {
        "/repos/{repo}": f"/repos/{REPO}",
        "/repos/{repo}/issues": f"/repos/{REPO}/issues",
        "/repos/{repo}/issues/{n}": f"/repos/{REPO}/issues/12",
        "/repos/{repo}/issues/{n}/events": f"/repos/{REPO}/issues/12/events",
        "/repos/{repo}/pulls": f"/repos/{REPO}/pulls",
        "/repos/{repo}/pulls/{n}": f"/repos/{REPO}/pulls/3",
        "/repos/{repo}/actions/runs": f"/repos/{REPO}/actions/runs",
        "/repos/{repo}/actions/runs/{id}": f"/repos/{REPO}/actions/runs/99",
        "/repos/{repo}/actions/runs/{id}/jobs": f"/repos/{REPO}/actions/runs/99/jobs",
        "/repos/{repo}/actions/jobs/{id}": f"/repos/{REPO}/actions/jobs/7",
    }
    for method, template in ALLOWED_ENDPOINTS:
        if template.endswith("/logs"):
            continue
        rec = Recorder(httpx.Response(200, json={}))
        api, _ = make(rec)
        body = {"title": "t", "body": "b", "head": "sentinel/x", "base": "main"}
        if method == "POST":
            PullRequestWriter(api).create(**body)
        else:
            api.request(method, samples[template])
        assert len(rec.requests) == 1


def test_the_request_object_is_read_only_and_only_the_writer_posts() -> None:
    rec = Recorder(httpx.Response(201, json={}))
    api, _ = make(rec)
    body = {"title": "t", "body": "b", "head": "sentinel/x", "base": "main"}
    with pytest.raises(GithubRequestRefused):
        api.request("POST", f"/repos/{REPO}/pulls", json_body=body)
    assert rec.requests == []
    PullRequestWriter(api).create(**body)
    assert [r.method for r in rec.requests] == ["POST"]


def test_an_unparseable_next_link_is_not_read_as_the_last_page() -> None:
    link = '<https://api.github.com/repositories/1/issues?after=Y3Vyc29y>; rel="next"'
    rec = Recorder(httpx.Response(200, json=[], headers={"link": link}))
    api, _ = make(rec)
    with pytest.raises(GithubTransientError):
        api.request("GET", f"/repos/{REPO}/issues")


def test_a_query_parameter_or_body_outside_the_list_is_refused() -> None:
    rec = Recorder()
    api, _ = make(rec)
    with pytest.raises(GithubRequestRefused):
        api.request("GET", f"/repos/{REPO}/pulls", query={"access_token": "x"})
    with pytest.raises(GithubRequestRefused):
        api.request("GET", f"/repos/{REPO}/pulls", query={"state": "all&x=1"})
    with pytest.raises(GithubRequestRefused):
        api.request("GET", f"/repos/{REPO}/pulls", json_body={"a": "b"})
    with pytest.raises(GithubRequestRefused):
        api.request("POST", f"/repos/{REPO}/pulls", json_body={"title": "t"})
    with pytest.raises(GithubRequestRefused):
        api.request(
            "POST",
            f"/repos/{REPO}/pulls",
            json_body={"title": "t", "body": "b", "head": "h", "base": "m", "draft": "true"},
        )
    assert rec.requests == []


def test_requests_go_to_api_github_com_over_https_with_the_token_only_there() -> None:
    rec = Recorder(httpx.Response(200, json=[]))
    api, token = make(rec)
    api.request("GET", f"/repos/{REPO}/pulls", query={"state": "all"})
    (request,) = rec.requests
    assert request.url.scheme == "https"
    assert request.url.host == "api.github.com"
    assert request.headers["authorization"] == f"Bearer {token}"
    assert token not in str(request.url)


def test_a_missing_token_is_an_auth_error_before_any_request() -> None:
    rec = Recorder()
    api = GithubApi(owner_repo=REPO, token=None, transport=httpx.MockTransport(rec))
    with pytest.raises(GithubAuthError):
        api.request("GET", f"/repos/{REPO}")
    assert rec.requests == []


def test_proxy_environment_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    rec = Recorder(httpx.Response(200, json={}))
    api, _ = make(rec)
    assert api.request("GET", f"/repos/{REPO}").status == 200


# --- errors: classes, no retry, nothing echoed ----------------------------------------------


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_5xx_is_transient_and_makes_exactly_one_request(status: int) -> None:
    rec = Recorder(httpx.Response(status), httpx.Response(200, json={}))
    api, _ = make(rec)
    with pytest.raises(GithubTransientError):
        api.request("GET", f"/repos/{REPO}")
    assert len(rec.requests) == 1


@pytest.mark.parametrize(
    "exc",
    [
        httpx.ReadTimeout("t"),
        httpx.ConnectError("c"),
        httpx.RemoteProtocolError("p"),
    ],
)
def test_connection_errors_are_transient_and_make_exactly_one_request(exc: Exception) -> None:
    rec = Recorder(exc, httpx.Response(200, json={}))
    api, _ = make(rec)
    with pytest.raises(GithubTransientError) as info:
        api.request("GET", f"/repos/{REPO}")
    assert len(rec.requests) == 1
    assert info.value.not_sent is isinstance(exc, httpx.ConnectError)


def test_a_secondary_rate_limit_is_transient_with_its_retry_after() -> None:
    rec = Recorder(httpx.Response(403, headers={"retry-after": "30"}, json={"message": "x"}))
    api, _ = make(rec)
    with pytest.raises(GithubTransientError) as info:
        api.request("GET", f"/repos/{REPO}")
    assert info.value.retry_after == 30.0
    assert len(rec.requests) == 1


def test_a_429_is_transient() -> None:
    api, _ = make(Recorder(httpx.Response(429)))
    with pytest.raises(GithubTransientError):
        api.request("GET", f"/repos/{REPO}")


@pytest.mark.parametrize("status", [401, 403])
def test_401_and_a_plain_403_are_auth_failures_without_echo(status: int) -> None:
    secret = "tk" + secrets.token_hex(10)
    rec = Recorder(httpx.Response(status, headers={"x-leak": secret}, json={"message": secret}))
    api, _ = make(rec, token=secret)
    with pytest.raises(GithubAuthError) as info:
        api.request("GET", f"/repos/{REPO}")
    assert secret not in str(info.value)
    assert secret not in repr(info.value)


@pytest.mark.parametrize("status", [400, 404, 409, 410, 422])
def test_4xx_is_permanent(status: int) -> None:
    rec = Recorder(httpx.Response(status, json={"message": "x"}), httpx.Response(200, json={}))
    api, _ = make(rec)
    with pytest.raises(GithubPermanentError) as info:
        api.request("GET", f"/repos/{REPO}")
    assert info.value.status == status
    assert len(rec.requests) == 1


def test_a_redirect_on_an_ordinary_endpoint_is_never_followed() -> None:
    rec = Recorder(httpx.Response(302, headers={"location": "https://evil.example/x"}))
    api, _ = make(rec)
    with pytest.raises(GithubPermanentError):
        api.request("GET", f"/repos/{REPO}")
    assert len(rec.requests) == 1


def test_pagination_is_reported_through_next_page() -> None:
    link = f'<https://api.github.com/repos/{REPO}/issues?page=3>; rel="next"'
    rec = Recorder(
        httpx.Response(200, json=[], headers={"link": link}), httpx.Response(200, json=[])
    )
    api, _ = make(rec)
    assert api.request("GET", f"/repos/{REPO}/issues", query={"page": 2}).next_page == 3
    assert api.request("GET", f"/repos/{REPO}/issues").next_page is None


def test_an_oversized_response_is_refused() -> None:
    rec = Recorder(httpx.Response(200, content=b"x" * (9 * 1024 * 1024)))
    api, _ = make(rec)
    with pytest.raises(GithubPermanentError):
        api.request("GET", f"/repos/{REPO}")


# --- the job-log redirect: one credential-free hop to an allowlisted host --------------------


def _log_path(job: int = 7) -> str:
    return f"/repos/{REPO}/actions/jobs/{job}/logs"


def test_the_log_redirect_follows_one_hop_without_credentials() -> None:
    target = f"https://{LOG_HOST}/logs/abc?sig=1"
    rec = Recorder(
        httpx.Response(302, headers={"location": target}),
        httpx.Response(200, content=b"line one\nline two\n"),
    )
    api, token = make(rec)
    response = api.request("GET", _log_path())
    assert response.body == b"line one\nline two\n"
    assert len(rec.requests) == 2
    first, second = rec.requests
    assert first.headers["authorization"] == f"Bearer {token}"
    assert second.url.host == LOG_HOST
    assert "authorization" not in second.headers
    assert "cookie" not in second.headers


@pytest.mark.parametrize(
    "target",
    [
        "https://evil.example/logs",
        f"http://{LOG_HOST}/logs",
        f"https://{LOG_HOST}.evil.example/logs",
        f"https://user:pw@{LOG_HOST}/logs",
        f"https://{LOG_HOST}:8443/logs",
        "https://api.github.com/repos/other/other",
        "/relative/path",
    ],
)
def test_a_log_redirect_to_another_host_or_scheme_is_refused_before_the_second_request(
    target: str,
) -> None:
    rec = Recorder(httpx.Response(302, headers={"location": target}))
    api, _ = make(rec)
    with pytest.raises(GithubRequestRefused):
        api.request("GET", _log_path())
    assert len(rec.requests) == 1


def test_a_second_redirect_hop_is_refused() -> None:
    rec = Recorder(
        httpx.Response(302, headers={"location": f"https://{LOG_HOST}/a"}),
        httpx.Response(302, headers={"location": f"https://{LOG_HOST}/b"}),
        httpx.Response(200, content=b"never read"),
    )
    api, _ = make(rec)
    with pytest.raises(GithubRequestRefused):
        api.request("GET", _log_path())
    assert len(rec.requests) == 2
    assert all("authorization" not in r.headers for r in rec.requests[1:])


def test_the_log_host_list_is_fixed_and_bare() -> None:
    assert LOG_HOST in DEFAULT_LOG_HOSTS
    assert all("/" not in h and ":" not in h for h in DEFAULT_LOG_HOSTS)
    with pytest.raises(ValueError):
        GithubApi(owner_repo=REPO, token=None, log_hosts=frozenset({"https://x.example"}))


def test_owner_repo_must_be_plain() -> None:
    for bad in ("", "owner", "a/b/c", "../x", "owner/repo?x", "o/r r"):
        with pytest.raises(ValueError):
            GithubApi(owner_repo=bad, token=None)
