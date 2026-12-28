"""The public demo: strangers can look, and there is nothing they can change or make it contact.

Each protection is tested on its own, because any one of them might fail."""

import ast
import re

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from helpers import REPO_ROOT
from netmonlt import __main__ as cli
from netmonlt.domain import Device
from netmonlt.inventory import Inventory
from netmonlt.runtime import Builder, PublicDemoSource, Runtime, StartupError
from netmonlt.webapp import create_webapp
from webapp_helpers import SEND, TOKEN, AppSource, make_runtime

# As it would look behind a badly set up proxy: every visitor seems to be on this computer.
WORST_CASE = {"client": ("127.0.0.1", 50123), "base_url": "http://localhost"}


@pytest.fixture
def runtime():
    return Runtime(PublicDemoSource(), Builder(cli.prepare_public_demo, cli.open_monitor), TOKEN)


@pytest.fixture
def client(runtime):
    with TestClient(create_webapp(runtime, public_demo_minutes=30), **WORST_CASE) as c:
        yield c


def every_route():
    """(method, path) of every route of the fullest version of the program, with ids filled in."""
    full = create_webapp(make_runtime(AppSource(REPO_ROOT / "unused")), settings=True)
    demo = Runtime(PublicDemoSource(), Builder(cli.prepare_public_demo, cli.open_monitor), TOKEN)
    inventory = demo.source.load()
    monitor, db = cli.open_monitor(inventory, cli.prepare_public_demo(inventory), ":memory:", TOKEN)
    db.close()
    found = set()
    for app in (full, monitor):
        for route in app.routes:
            if isinstance(route, APIRoute):
                path = re.sub(r"\{[^}]+\}", "1", route.path)
                found |= {(method, path) for method in route.methods}
    return sorted(found)


ROUTES = every_route()
WRITES = [r for r in ROUTES if r[0] not in ("GET", "HEAD")]


def tables(runtime):
    """Every row of every table a visitor's request could conceivably change."""
    conn = runtime._db._conn
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
             if r[0].startswith("incident") or r[0] in ("devices", "alerts")]
    return {n: [tuple(r) for r in conn.execute(f"SELECT * FROM {n}")] for n in names}


def test_the_list_of_writes_is_not_accidentally_empty():
    assert len(WRITES) >= 9 and ("POST", "/api/incidents/1/acknowledge") in WRITES
    assert ("PUT", "/api/settings") in WRITES and ("PUT", "/api/settings/secret") in WRITES


@pytest.mark.parametrize("method, path", WRITES)
def test_every_write_the_program_has_is_refused_even_with_the_real_token(client, runtime, method,
                                                                         path):
    before = tables(runtime)
    answer = client.request(method, path, json={"choice": "real", "text": "x", "reason": "because"},
                            headers=SEND)
    assert answer.status_code == 403 and "read-only demo" in answer.json()["detail"]
    assert tables(runtime) == before


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT",
                                    "PROPFIND", "MADEUP"])
@pytest.mark.parametrize("path", ["/", "/api/devices", "/static/app.css", "/nowhere"])
def test_any_other_method_is_refused_everywhere(client, method, path):
    assert client.request(method, path).status_code == 403


@pytest.mark.parametrize("header", ["X-HTTP-Method-Override", "X-Method-Override", "X-HTTP-Method"])
def test_method_override_tricks_do_nothing(client, runtime, header):
    before = tables(runtime)
    client.get("/api/incidents/1/acknowledge?_method=POST", headers={**SEND, header: "POST"})
    assert tables(runtime) == before


def test_web_sockets_are_closed(client):
    with pytest.raises(Exception):  # noqa: B017 - the test client raises its own disconnect type
        with client.websocket_connect("/"):
            pass


@pytest.mark.parametrize("method, path", [w for w in WRITES if "/incidents" in w[1]])
def test_the_monitor_refuses_changes_by_itself_too(client, runtime, method, path):
    """The second line of defence: bypass the outer refusal and ask the monitoring app directly."""
    direct = TestClient(runtime.app, **WORST_CASE)
    answer = direct.request(method, path, json={}, headers=SEND)
    assert answer.status_code == 403 and "disabled" in answer.json()["detail"]


def test_no_page_hands_out_the_change_token(client):
    for method, path in ROUTES:
        if method == "GET":
            assert TOKEN not in client.get(path).text, path


def test_setup_settings_and_api_pages_are_not_there(client):
    for path in ("/setup", "/settings", "/api/settings", "/docs", "/redoc",
                 "/docs/oauth2-redirect"):
        assert client.get(path).status_code == 404, path
    assert "Settings" not in client.get("/").text


def test_visitors_are_told_what_they_are_looking_at(client):
    page = client.get("/").text
    assert "public, read-only demo" in page and "every 30 minutes" in page
    assert "SIMULATED DATA" in page
    state = client.get("/api/incidents").json()
    assert state["simulated"] is True and state["can_modify"] is False


def test_a_flood_of_requests_is_slowed_down(client):
    codes = [client.get("/healthz").status_code for _ in range(120)]
    assert codes[0] == 200 and 429 in codes


# ------------------------------------------------------------------ real monitoring is impossible
def test_it_refuses_an_inventory_that_is_not_simulated():
    real = Inventory("real", 10, (Device("a", "127.0.0.1", authorized=True),))
    with pytest.raises(StartupError, match="only ever runs simulated"):
        cli.prepare_public_demo(real)


def test_its_preparation_names_nothing_that_can_touch_a_network():
    source = (REPO_ROOT / "src" / "netmonlt" / "__main__.py").read_text(encoding="utf-8")
    function = next(n for n in ast.parse(source).body
                    if isinstance(n, ast.FunctionDef) and n.name == "prepare_public_demo")
    names = {n.id for n in ast.walk(function) if isinstance(n, ast.Name)}
    assert not names & {"IcmpProber", "_real_snmp_client", "_real_qos_client", "WindowsWifiSource",
                        "prepare"}


def test_running_it_never_pings_or_starts_a_program(client, runtime, monkeypatch):
    import asyncio
    import subprocess

    def forbidden(*args, **kwargs):
        raise AssertionError(f"the public demo tried to run {args}")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr("netmonlt.probes.icmp.IcmpProber.ping", forbidden)
    asyncio.run(asyncio.sleep(0.2))
    assert all(d["status"] for d in client.get("/api/devices").json()["devices"])
    assert type(runtime._builder.prepare(runtime.inventory)["prober"]).__name__ == "SimulatedProber"


@pytest.mark.parametrize("extra", [["--app"], ["--settings"], ["--inventory", "x.yaml"],
                                   ["--db", "x.db"]])
def test_it_cannot_be_combined_with_anything_that_would_weaken_it(extra, monkeypatch):
    monkeypatch.setattr(cli.uvicorn, "run", lambda *a, **k: pytest.fail("it started"))
    with pytest.raises(SystemExit):
        cli.main(["--public-demo", *extra])


def test_the_command_line_keeps_nothing_on_disk_and_trusts_no_proxy_by_default(monkeypatch,
                                                                                tmp_path):
    served = []
    monkeypatch.setattr(cli.uvicorn, "run", lambda app, **kw: served.append((app, kw)))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["--public-demo", "--host", "0.0.0.0"]) == 0
    app, options = served[0]
    assert options["proxy_headers"] is False and options["server_header"] is False
    with TestClient(app, **WORST_CASE) as client:
        assert client.get("/api/devices").status_code == 200
    assert list(tmp_path.iterdir()) == []
    cli.main(["--public-demo", "--trusted-proxies", "10.0.0.0/8"])
    assert served[1][1]["forwarded_allow_ips"] == "10.0.0.0/8" and served[1][1]["proxy_headers"]


def test_the_demo_starts_afresh_without_a_gap(client, runtime):
    before, old_db = runtime.app, runtime._db
    client.portal.call(runtime.renew, 0.0)
    assert runtime.app is not before and runtime._db is not old_db
    assert client.get("/api/devices").status_code == 200
    with pytest.raises(Exception, match="closed"):
        old_db.latest_status()


def test_a_public_demo_with_settings_cannot_be_built(runtime):
    with pytest.raises(ValueError):
        create_webapp(runtime, settings=True, public_demo_minutes=30)
