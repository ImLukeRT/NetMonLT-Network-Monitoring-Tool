"""Headers, body limits and rate limiting, for every kind of request."""

import base64
import hashlib
import re

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from helpers import FakeClock
from netmonlt.access import refuse_unsafe_change
from netmonlt.accounts import Accounts
from netmonlt.security import (
    MAX_BODY_BYTES,
    Allowance,
    BodyLimit,
    RateLimit,
    content_security_policy,
    visitor,
)
from test_accounts import FAST
from webapp_helpers import SEND, AppSource, running


@pytest.fixture
def demo(tmp_path):
    with running(AppSource(tmp_path / "home")) as (client, _):
        client.post("/api/setup", json={"choice": "demo"}, headers=SEND)
        yield client


@pytest.mark.parametrize("path, status", [
    ("/", 200), ("/settings", 200), ("/setup", 200), ("/static/app.css", 200),
    ("/api/devices", 200), ("/api/devices/none/history", 404), ("/nowhere", 404),
    ("/api/qos/history", 422),
])
def test_every_answer_carries_the_protective_headers(demo, path, status):
    answer = demo.get(path)
    assert answer.status_code == status
    policy = answer.headers["content-security-policy"]
    assert "default-src 'none'" in policy and "frame-ancestors 'none'" in policy
    assert "unsafe" not in policy and "http" not in policy  # only its own scripts and styles
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers["x-frame-options"] == "DENY"
    assert answer.headers["referrer-policy"] == "no-referrer"
    if path.startswith("/api/"):
        assert answer.headers["cache-control"] == "no-store"
    assert "strict-transport-security" not in answer.headers  # only makes sense over https


def test_refusals_carry_them_too_and_https_adds_hsts(demo):
    refused = demo.put("/api/settings", json={})
    assert refused.status_code == 403 and "content-security-policy" in refused.headers
    secure = TestClient(demo.app, base_url="https://demo.example")
    assert "max-age" in secure.get("/healthz").headers["strict-transport-security"]


def test_the_policy_allows_exactly_the_scripts_and_styles_the_dashboard_has(demo):
    """An inline block or attribute the policy forbids would silently break the page."""
    page = demo.get("/").text
    for tag, directive in (("script", "script-src"), ("style", "style-src")):
        blocks = re.findall(rf"<{tag}>(.*?)</{tag}>", page, flags=re.S)
        assert len(blocks) == 1 == len(re.findall(rf"<{tag}\b", page))
        digest = base64.b64encode(hashlib.sha256(blocks[0].encode()).digest()).decode()
        allowed = re.search(rf"{directive} ([^;]+)", content_security_policy())[1]
        assert f"'sha256-{digest}'" in allowed
    for path in ("/", "/settings", "/setup"):
        html = re.sub(r"<(script|style)>.*?</\1>", "", demo.get(path).text, flags=re.S)
        assert not re.search(r"<[^>]+\s(style|on\w+)=", html), path  # inline attributes are blocked


def test_the_interactive_api_page_gets_its_own_policy_and_only_that_page(demo):
    policy = demo.get("/docs").headers["content-security-policy"]
    assert "cdn.jsdelivr.net" in policy
    assert "cdn.jsdelivr.net" not in demo.get("/docsx").headers["content-security-policy"]


def test_nothing_is_reported_to_a_tracing_service(tmp_path, monkeypatch):
    """Even on a computer set up to trace every program."""
    trace = pytest.importorskip("opentelemetry.trace")
    asked = []

    class Provider(trace.TracerProvider):
        def get_tracer(self, *args, **kwargs):
            asked.append(args)
            return trace.NoOpTracer()

    monkeypatch.setattr(trace, "get_tracer_provider", Provider)
    monkeypatch.setenv("FASTAPI_OTEL_AUTO_CONFIGURE", "true")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://192.0.2.1:4318")
    with running(AppSource(tmp_path / "home")) as (client, _):
        client.post("/api/setup", json={"choice": "demo"}, headers=SEND)
        assert client.get("/api/devices").status_code == 200
    assert asked == []


# ------------------------------------------------------------------ body size
async def _echo(scope, receive, send):
    size, more = 0, True
    while more:
        message = await receive()
        size += len(message.get("body", b""))
        more = message.get("more_body", False)
    await PlainTextResponse(str(size))(scope, receive, send)


def test_large_bodies_are_refused_whether_or_not_they_admit_their_size():
    client = TestClient(BodyLimit(_echo, limit=100))
    assert client.post("/", content=b"x" * 100).text == "100"
    assert client.post("/", content=b"x" * 101).status_code == 413
    pieces = client.post("/", content=(b"x" * 60 for _ in range(3)))  # no Content-Length
    assert pieces.status_code == 413
    assert client.get("/").status_code == 200


# ------------------------------------------------------------------ rate limiting
def test_an_allowance_empties_refills_and_is_per_visitor():
    clock = FakeClock(100.0)
    allowance = Allowance(2, 3, clock=clock)
    assert [allowance.take("a") for _ in range(3)] == [0, 0, 0]
    assert allowance.take("a") == pytest.approx(0.5)
    assert allowance.take("b") == 0  # someone else is unaffected
    clock.now += 0.5
    assert allowance.take("a") == 0 and allowance.take("a") > 0
    clock.now += 1000
    assert [allowance.take("a") for _ in range(3)] == [0, 0, 0] and allowance.take("a") > 0
    clock.now -= 5000  # a clock that jumps back must not lock anyone out or give extra
    assert allowance.take("a") > 0


def test_remembering_visitors_uses_bounded_memory():
    allowance = Allowance(1, 1, keys=50, clock=FakeClock())
    for n in range(1000):
        allowance.take(str(n))
    assert len(allowance._buckets) == 50


def test_too_many_requests_get_a_429_that_says_when_to_retry():
    clock = FakeClock()
    app = RateLimit(PlainTextResponse("ok"), per_second=1, burst=2, clock=clock)
    client = TestClient(app, client=("192.0.2.1", 1))
    assert [client.get("/").status_code for _ in range(3)] == [200, 200, 429]
    assert client.get("/").headers["retry-after"] == "1"
    assert TestClient(app, client=("192.0.2.2", 1)).get("/").status_code == 200
    clock.now += 1
    assert client.get("/").status_code == 200


@pytest.mark.parametrize("host, counted_as", [
    ("192.0.2.1", "192.0.2.1"), ("::ffff:192.0.2.1", "192.0.2.1"),
    ("2001:db8:1:2:3:4:5:6", "2001:db8:1:2::/64"), ("2001:db8:1:2::9", "2001:db8:1:2::/64"),
    ("testclient", "testclient"),
])
def test_who_a_request_is_counted_against(host, counted_as):
    assert visitor({"client": (host, 1)}) == counted_as
    assert visitor({"client": None}) == "unknown"


def test_the_size_limit_covers_the_whole_program(tmp_path):
    """Including the monitoring app inside it, and before anybody has signed in."""
    source = AppSource(tmp_path)
    source.choose("demo")
    with running(source, accounts=Accounts(":memory:", hasher=FAST)) as (client, _):
        for path in ("/api/login", "/api/settings", "/api/incidents/1/notes", "/nowhere"):
            assert client.post(path, content=b"x" * (MAX_BODY_BYTES + 1), headers=SEND
                               ).status_code == 413, path


@pytest.mark.parametrize("given", [{}, {"X-NetMonLT-Token": ""}, {"X-NetMonLT-Token": "None"}])
def test_no_token_is_never_the_right_token(given):
    """If the program ever has no token to compare with, everything is refused."""
    request = Request({"type": "http", "method": "POST", "path": "/", "query_string": b"",
                       "headers": [(k.lower().encode(), v.encode()) for k, v in
                                   {"Content-Type": "application/json", **given}.items()]})
    for expected in ("", None):
        with pytest.raises(HTTPException) as caught:
            refuse_unsafe_change(request, expected)
        assert caught.value.status_code == 403
