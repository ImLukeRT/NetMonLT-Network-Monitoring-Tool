"""HEAD works wherever GET does: the same status and headers, and no body."""

import http.client
import re

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from browser_support import serving
from netmonlt.webapp import create_webapp
from webapp_helpers import LOCAL, SEND, AppSource, make_runtime, running


def test_every_get_route_answers_head_the_same_way(tmp_path):
    with running(AppSource(tmp_path / "home")) as (client, runtime):
        client.post("/api/setup", json={"choice": "demo"}, headers=SEND)
        paths = {re.sub(r"\{[^}]+\}", "1", route.path)
                 for app in (client.app, runtime.app) for route in app.routes
                 if isinstance(route, APIRoute) and "GET" in route.methods}
        assert {"/", "/healthz", "/settings", "/api/devices", "/api/incidents/1"} <= paths
        for path in sorted(paths):
            get, head = client.get(path), client.head(path)
            assert head.status_code == get.status_code != 405, path
            assert head.content == b"", path
            assert head.headers["content-type"] == get.headers["content-type"], path
            assert "content-security-policy" in head.headers, path
        for path in ("/", "/healthz", "/settings"):
            assert client.head(path).headers["content-length"] == str(len(client.get(path).content))


def test_the_monitoring_app_does_it_on_its_own_too(tmp_path):
    with running(AppSource(tmp_path / "home")) as (client, runtime):
        client.post("/api/setup", json={"choice": "demo"}, headers=SEND)
        assert TestClient(runtime.app, **LOCAL).head("/healthz").status_code == 200


@pytest.mark.parametrize("path", ["/api/setup", "/api/incidents/import"])
def test_head_does_not_reach_a_route_that_only_accepts_changes(tmp_path, path):
    with running(AppSource(tmp_path / "home")) as (client, _):
        client.post("/api/setup", json={"choice": "demo"}, headers=SEND)
        assert client.head(path).status_code == client.get(path).status_code != 200


def test_a_real_connection_can_be_used_again_after_head(tmp_path):
    """A stray body after HEAD would be read as the start of the next answer."""
    source = AppSource(tmp_path)
    source.choose("demo")
    with serving(create_webapp(make_runtime(source), settings=True)) as base:
        connection = http.client.HTTPConnection(base.removeprefix("http://"), timeout=5)
        for path in ("/", "/healthz"):
            connection.request("HEAD", path)
            answer = connection.getresponse()
            assert answer.status == 200 and answer.read() == b""
            connection.request("GET", path)
            again = connection.getresponse()
            assert again.status == 200
            assert len(again.read()) == int(answer.headers["Content-Length"])
        connection.close()
