"""First-run setup, the settings API, and swapping the running monitor."""

import re

import pytest
from fastapi.testclient import TestClient

from helpers import REPO_ROOT
from netmonlt import __main__ as cli
from netmonlt.inventory import load_inventory
from netmonlt.runtime import DEMO, REAL, StartupError, demo_inventory
from netmonlt.webapp import create_webapp
from webapp_helpers import (
    LOCAL,
    SEND,
    TOKEN,
    AppSource,
    FixedSource,
    Prepare,
    form,
    make_runtime,
    new_device,
    running,
    save,
)

HAND = """\
# notes I want to keep
mode: real
poll_interval_s: 10
devices:
  - {name: nas, address: 192.0.2.9, type: nas, authorized: true}
  - {name: printer, address: 192.0.2.8, type: printer, authorized: true}
"""


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "home"


def choose(client, choice):
    return client.post("/api/setup", json={"choice": choice}, headers=SEND)


# ------------------------------------------------------------------ first run
def test_the_demo_file_in_the_package_is_the_shipped_one():
    packaged = REPO_ROOT / "src" / "netmonlt" / "demo_devices.yaml"
    assert packaged.read_bytes() == (REPO_ROOT / "config" / "devices.sim.yaml").read_bytes()
    assert demo_inventory().mode == "simulated"


def test_the_first_run_asks_and_creates_nothing_until_answered(folder):
    with running(AppSource(folder)) as (client, _):
        assert client.get("/").headers["location"] == "/setup"
        page = client.get("/setup").text
        assert "Try the demo" in page and "Add my devices" in page
        assert client.get("/healthz").json() == {"ok": True, "monitoring": False}
        assert client.get("/api/devices").status_code == 503
    assert not folder.exists()


def test_choosing_the_demo_starts_it_and_it_is_remembered(folder):
    prepare = Prepare()
    with running(AppSource(folder), prepare) as (client, _):
        assert choose(client, DEMO).json() == {"ok": True, "next": "/"}
        assert client.get("/api/devices").json()["mode"] == "simulated"
        assert "SIMULATED DATA" in client.get("/").text
        shown = client.get("/api/settings").json()
        assert shown["editable"] is False and "demo" in shown["reason"]
        assert save(client, {"revision": "x", "devices": []}).status_code == 409
    with running(AppSource(folder), prepare) as (client, _):  # the next start
        assert len(client.get("/api/devices").json()["devices"]) == 7
    assert (folder / "netmonlt-demo.db").exists() and not (folder / "netmonlt.db").exists()


def test_adding_my_own_devices_from_nothing(folder):
    with running(AppSource(folder)) as (client, runtime):
        assert choose(client, REAL).json()["next"] == "/settings"
        assert client.get("/").headers["location"] == "/settings"
        shown = client.get("/api/settings").json()
        assert shown["mode"] == "real" and shown["devices"] == [] and shown["revision"] == "none"
        assert save(client, form(client, devices=[new_device()])).json() == {"ok": True}
        assert [d["name"] for d in client.get("/api/devices").json()["devices"]] == ["router"]
        assert runtime.inventory.mode == "real" and runtime.inventory.devices[0].authorized
    written = load_inventory(folder / "devices.yaml")  # the ordinary YAML format
    assert written.devices[0].address == "192.0.2.1"


def test_the_two_histories_are_kept_apart_when_switching(folder):
    with running(AppSource(folder)) as (client, _):
        choose(client, REAL)
        save(client, form(client, devices=[new_device()]))
        choose(client, DEMO)
        assert client.get("/api/devices").json()["mode"] == "simulated"
        assert choose(client, REAL).json()["next"] == "/"
        assert [d["name"] for d in client.get("/api/devices").json()["devices"]] == ["router"]
    assert {p.name for p in folder.glob("*.db")} == {"netmonlt.db", "netmonlt-demo.db"}


def test_a_broken_file_is_explained_and_the_demo_still_works(folder):
    folder.mkdir()
    (folder / "app.json").write_text('{"active": "real"}', encoding="utf-8")
    (folder / "devices.yaml").write_text("mode: real\ndevices: [oops\n", encoding="utf-8")
    with running(AppSource(folder)) as (client, _):
        assert client.get("/").headers["location"] == "/setup"
        assert "Monitoring could not start" in client.get("/setup").text
        shown = client.get("/api/settings").json()
        assert shown["editable"] is False and "mistake" in shown["reason"]
        assert choose(client, DEMO).status_code == 200
        assert client.get("/api/devices").status_code == 200
        broken = choose(client, REAL)
        assert broken.status_code == 422 and "invalid YAML" in broken.json()["detail"]


@pytest.mark.parametrize("content", ["", "not json", "[]", '{"active": "other"}', '{"active": 1}'])
def test_an_unusable_state_file_just_asks_again(folder, content):
    folder.mkdir()
    (folder / "app.json").write_text(content, encoding="utf-8")
    with running(AppSource(folder)) as (client, _):
        assert client.get("/").headers["location"] == "/setup"


# ------------------------------------------------------------------ settings on a file
@pytest.fixture
def hand_file(tmp_path):
    path = tmp_path / "mine.yaml"
    path.write_text(HAND, encoding="utf-8")
    return path


def test_a_hand_written_file_is_only_rewritten_after_asking(hand_file, tmp_path):
    with running(FixedSource(hand_file, tmp_path / "x.db")) as (client, runtime):
        assert client.get("/api/settings").json()["managed"] is False
        asked = save(client, form(client, poll_interval_s="20"))
        assert (asked.status_code, asked.json()["code"]) == (409, "confirm_replace")
        assert hand_file.read_text(encoding="utf-8") == HAND  # not touched
        assert runtime.inventory.poll_interval_s == 10
        agreed = save(client, form(client, poll_interval_s="20", confirm_replace=True))
        assert agreed.status_code == 200
        assert runtime.inventory.poll_interval_s == 20  # in use at once
    backups = list((tmp_path / "backups").iterdir())
    assert [p.read_text(encoding="utf-8") for p in backups] == [HAND]


def test_removing_a_device_names_what_is_lost_and_needs_a_yes(hand_file, tmp_path):
    with running(FixedSource(hand_file, tmp_path / "x.db")) as (client, _):
        keep = form(client)["devices"][:1]
        body = form(client, devices=keep, confirm_replace=True)
        asked = save(client, body)
        assert (asked.status_code, asked.json()["code"]) == (409, "confirm_remove")
        assert asked.json()["devices"] == ["printer"]
        assert save(client, {**body, "confirm_remove": ["nas"]}).status_code == 409  # a wrong yes
        assert save(client, {**body, "confirm_remove": ["printer"]}).status_code == 200
        assert [d["name"] for d in client.get("/api/devices").json()["devices"]] == ["nas"]


def test_field_errors_come_back_by_field_and_nothing_is_saved(hand_file, tmp_path):
    with running(FixedSource(hand_file, tmp_path / "x.db")) as (client, _):
        body = form(client, devices=[new_device(address="192.0.2.0/24", authorized=False)])
        bad = save(client, body)
        assert bad.status_code == 422 and bad.json()["code"] == "fields"
        assert set(bad.json()["errors"]) == {"devices.0.address", "devices.0.authorized"}
        assert hand_file.read_text(encoding="utf-8") == HAND


def test_a_page_opened_before_someone_elses_change_cannot_overwrite_it(hand_file, tmp_path):
    with running(FixedSource(hand_file, tmp_path / "x.db")) as (client, _):
        stale = form(client, poll_interval_s="20", confirm_replace=True)
        hand_file.write_text(HAND + "# edited meanwhile\n", encoding="utf-8")
        answer = save(client, stale)
        assert (answer.status_code, answer.json()["code"]) == (409, "changed")
        assert "edited meanwhile" in hand_file.read_text(encoding="utf-8")


def test_if_the_new_settings_cannot_start_nothing_changes(hand_file, tmp_path):
    prepare = Prepare()
    with running(FixedSource(hand_file, tmp_path / "x.db"), prepare) as (client, runtime):
        prepare.fail_with = "the 'ping' command was not found"
        bad = save(client, form(client, poll_interval_s="20", confirm_replace=True))
        assert bad.status_code == 422 and "ping" in bad.json()["detail"]
        assert hand_file.read_text(encoding="utf-8") == HAND
        assert runtime.inventory.poll_interval_s == 10
        assert client.get("/api/devices").status_code == 200  # still running


def test_if_the_new_monitor_fails_to_open_the_old_file_and_monitor_come_back(hand_file, tmp_path):
    from netmonlt.__main__ import open_monitor

    calls = []

    def flaky(inventory, *rest):
        calls.append(inventory.poll_interval_s)
        if inventory.poll_interval_s == 20:
            raise StartupError("cannot open database")
        return open_monitor(inventory, *rest)

    with running(FixedSource(hand_file, tmp_path / "x.db"), open_=flaky) as (client, runtime):
        bad = save(client, form(client, poll_interval_s="20", confirm_replace=True))
        assert bad.status_code == 422 and calls == [10, 20, 10]
        assert hand_file.read_text(encoding="utf-8") == HAND
        assert client.get("/api/devices").status_code == 200
        assert runtime.inventory.poll_interval_s == 10


def test_the_page_token_survives_a_save_so_open_dashboards_keep_working(hand_file, tmp_path):
    with running(FixedSource(hand_file, tmp_path / "x.db")) as (client, _):
        save(client, form(client, operator_actions=True, confirm_replace=True))
        assert f'content="{TOKEN}"' in client.get("/").text
        assert client.get("/api/incidents").json()["can_modify"] is True


def test_switched_off_incident_changes_point_to_the_settings_page(hand_file, tmp_path):
    with running(FixedSource(hand_file, tmp_path / "x.db")) as (client, _):
        assert "Settings" in client.get("/api/incidents").json()["read_only_reason"]
    with running(FixedSource(hand_file, tmp_path / "y.db"), settings=False) as (client, _):
        assert "operator_actions" in client.get("/api/incidents").json()["read_only_reason"]


def test_simulated_and_real_history_never_share_a_database(tmp_path, monkeypatch):
    """Even if the file is changed from one to the other by hand while NetMonLT is running."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "prepare", Prepare())
    path = tmp_path / "mine.yaml"
    path.write_text(HAND.replace("mode: real", "mode: simulated"), encoding="utf-8")
    used = []

    def use(app, **_):
        with TestClient(app, **LOCAL) as client:
            used.append(client.get("/api/devices").json()["mode"])
            path.write_text(HAND, encoding="utf-8")
            token = re.search(r'token" content="([^"]+)"', client.get("/settings").text)[1]
            answer = client.put("/api/settings", json=form(client, confirm_replace=True),
                                headers={**SEND, "X-NetMonLT-Token": token})
            assert answer.status_code == 200, answer.text
            used.append(client.get("/api/devices").json()["mode"])

    monkeypatch.setattr(cli.uvicorn, "run", use)
    assert cli.main(["--inventory", str(path), "--settings"]) == 0
    assert used == ["simulated", "real"]
    assert sorted(p.name for p in (tmp_path / "data").glob("netmonlt*.db")
                  if "accounts" not in p.name) == ["netmonlt-real.db", "netmonlt.db"]


# ------------------------------------------------------------------ who may use it
WRITES = [("post", "/api/setup", {"choice": "demo"}),
          ("put", "/api/settings", {"revision": "x", "devices": []})]


@pytest.mark.parametrize("method, url, body", WRITES)
@pytest.mark.parametrize("who, expected", [
    ({"client": ("192.0.2.50", 1), "base_url": "http://localhost"}, 403),  # another computer
    ({"client": ("127.0.0.1", 1), "base_url": "http://evil.example"}, 403),  # DNS rebinding
])
def test_only_this_computer_can_change_settings(folder, method, url, body, who, expected):
    web = create_webapp(make_runtime(AppSource(folder)), settings=True)
    with TestClient(web, **who) as client:
        assert getattr(client, method)(url, json=body, headers=SEND).status_code == expected
        assert client.get("/api/settings").status_code == 403
        for page in ("/setup", "/settings"):
            shown = client.get(page)
            assert shown.status_code == 403 and TOKEN not in shown.text
    assert not folder.exists()


@pytest.mark.parametrize("method, url, body", WRITES)
@pytest.mark.parametrize("headers, expected", [
    ({"Content-Type": "application/json"}, 403),
    ({**SEND, "X-NetMonLT-Token": "wrong"}, 403),
    ({**SEND, "Origin": "http://evil.example"}, 403),
    ({**SEND, "Origin": "null"}, 403),
    ({**SEND, "Content-Type": "text/plain"}, 415),
])
def test_forged_requests_are_refused(folder, method, url, body, headers, expected):
    import json

    with running(AppSource(folder)) as (client, _):
        answer = client.request(method, url, content=json.dumps(body), headers=headers)
        assert answer.status_code == expected
    assert not folder.exists()


def test_the_pages_do_not_exist_unless_switched_on(hand_file, tmp_path):
    runtime = make_runtime(FixedSource(hand_file, tmp_path / "x.db"))
    with TestClient(create_webapp(runtime), **LOCAL) as client:
        assert client.get("/settings").status_code == 404 == client.get("/api/settings").status_code
        assert save(client, {}).status_code in (404, 405)
        assert 'href="/settings"' not in client.get("/").text


def test_the_dashboard_links_to_settings_only_for_this_computer(hand_file, tmp_path):
    runtime = make_runtime(FixedSource(hand_file, tmp_path / "x.db"))
    web = create_webapp(runtime, settings=True)
    with TestClient(web, **LOCAL) as local:
        assert 'href="/settings"' in local.get("/").text
        remote = TestClient(web, client=("192.0.2.50", 1), base_url="http://localhost")
        assert 'href="/settings"' not in remote.get("/").text


def test_static_files_are_served_but_nothing_outside_the_folder(folder):
    with running(AppSource(folder)) as (client, _):
        assert client.get("/static/app.css").status_code == 200
        for path in ("/static/../inventory.py", "/static/%2e%2e/inventory.py",
                     "/static/..%2finventory.py"):
            assert client.get(path).status_code in (404, 503)


def test_the_new_pages_never_build_html_from_data():
    static = REPO_ROOT / "src" / "netmonlt" / "static"
    for script in static.glob("*.js"):
        text = script.read_text(encoding="utf-8")
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write",
                          "eval("):
            assert forbidden not in text, script.name


def test_on_ready_is_called_once_after_start(folder):
    import time

    calls = []
    with running(AppSource(folder), on_ready=lambda: calls.append(1)):
        deadline = time.monotonic() + 5
        while not calls and time.monotonic() < deadline:
            time.sleep(0.05)
    assert calls == [1]
