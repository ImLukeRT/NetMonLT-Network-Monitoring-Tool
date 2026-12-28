"""Messages and new devices over HTTP, and their settings."""

import json

import pytest
from fastapi.testclient import TestClient

from helpers import REPO_ROOT, FakeClock
from incident_helpers import T0, X, raise_alert
from netmonlt import neighbours as nb
from netmonlt import secret_store, webhook
from netmonlt.__main__ import prepare
from netmonlt.api import create_app
from netmonlt.config_file import ConfigFile
from netmonlt.domain import NewDevicesConfig, NotificationsConfig
from netmonlt.inventory import Inventory, InventoryError, load_inventory, parse_inventory
from netmonlt.neighbours import Neighbour, NeighbourWatch
from netmonlt.notify import Notifier, WebhookSender
from netmonlt.probes import SimulatedProber
from netmonlt.webhook import WebhookError
from webapp_helpers import LOCAL, SEND, TOKEN, AppSource, form, new_device, running, save

DISCORD = "https://discord.com/api/webhooks/123456789012345678/" + "aB3_-" * 13
REAL = {"mode": "real", "devices": [{"name": "a", "address": "127.0.0.1", "authorized": True}]}


class Sender:
    simulated = False

    def __init__(self):
        self.sent, self.error = [], None

    def ready(self, channel):
        return None

    def __call__(self, channel, payload):
        if self.error:
            raise WebhookError(self.error)
        self.sent.append((channel, payload["text"]))


class Table:
    simulated = False

    def __init__(self, *seen):
        self.seen = list(seen)

    def read(self):
        return self.seen


@pytest.fixture
def clock():
    return FakeClock(T0)


def build(db, devices, clock, *, mode="real", notifications=None, new_devices=None, **parts):
    inventory = Inventory(mode, 10, tuple(devices),
                          notifications=notifications or NotificationsConfig(),
                          new_devices=new_devices or NewDevicesConfig())
    db.sync_devices(devices)
    return create_app(inventory, db, SimulatedProber(), start_collector=False, clock=clock,
                      change_token=TOKEN, **parts)


@pytest.fixture
def found(db, devices, clock):
    """An app that has just noticed one new device, and that device's id."""
    table = Table(Neighbour("192.168.1.10", "3c:22:fb:12:34:56"))
    app = build(db, devices, clock, new_devices=NewDevicesConfig(True), neighbour_source=table)
    watch = NeighbourWatch(db, table, clock=clock)
    watch.step()
    clock.now += nb.LEARNING_S
    table.seen.append(Neighbour("192.168.1.77", "a4:83:e7:ab:cd:ef"))
    watch.step()
    new = next(d for d in db.list_neighbours() if d["state"] == "new")
    return app, new["id"]


# ------------------------------------------------------------------ off by default
class NoPing:
    """`prepare` tests ping once in real mode; here it must not."""

    def preflight(self):
        pass


@pytest.fixture
def no_ping(monkeypatch):
    monkeypatch.setattr("netmonlt.__main__.IcmpProber", NoPing)


def test_everything_is_off_by_default(db, devices, clock, no_ping):
    inventory = parse_inventory(REAL)
    assert inventory.notifications.channels == () and not inventory.new_devices.enabled
    parts = prepare(inventory)
    assert "notify_sender" not in parts and "neighbour_source" not in parts
    client = TestClient(build(db, devices, clock), **LOCAL)
    assert client.get("/api/new-devices").json() == {"enabled": False}
    assert client.get("/api/notifications").json()["enabled"] is False


def test_real_mode_uses_the_real_parts_and_the_demo_only_made_up_ones(no_ping):
    on = {"notifications": {"webhook": True}, "new_devices": {"enabled": True}}
    real = prepare(parse_inventory({**REAL, **on}))
    assert type(real["notify_sender"]).__name__ == "WebhookSender"
    assert type(real["neighbour_source"]).__name__ == "SystemNeighbours"
    demo = prepare(load_inventory(REPO_ROOT / "config" / "devices.sim.yaml"))
    assert demo["notify_sender"].simulated and demo["neighbour_source"].simulated


@pytest.mark.parametrize("block, why", [
    ({"notifications": []}, "must be a mapping"),
    ({"notifications": {"discord": "yes"}}, "true or false"),
    ({"notifications": {"discord": DISCORD}}, "is a secret"),
    ({"notifications": {"url": "x"}}, "is a secret"),
    ({"notifications": {"email": True}}, "email"),
    ({"notifications": {"min_severity": "info"}}, "min_severity"),
    ({"new_devices": {"enabled": 1}}, "true or false"),
    ({"new_devices": {"poll_interval_s": 1}}, "poll_interval_s"),
    ({"new_devices": {"scan": True}}, "scan"),
])
def test_mistakes_in_the_file_are_explained_without_repeating_a_secret(block, why):
    with pytest.raises(InventoryError, match=why) as caught:
        parse_inventory({**REAL, **block})
    assert DISCORD not in str(caught.value)


# ------------------------------------------------------------------ new devices
def test_new_devices_are_listed_masked(found):
    app, _ = found
    answer = TestClient(app, **LOCAL).get("/api/new-devices")
    body = answer.json()
    assert body["counts"] == {"new": 1, "known": 1, "approved": 0, "ignored": 0}
    assert body["devices"][0]["shown_ip"] == "192.•.•.77" and body["can_modify"] is True
    assert "168" not in answer.text and "ab:cd" not in answer.text
    assert "fingerprint" not in answer.text and "salt" not in answer.text


@pytest.mark.parametrize("decision, state", [("approve", "approved"), ("ignore", "ignored"),
                                             ("undo", "new")])
def test_a_decision_is_recorded(found, decision, state):
    app, ident = found
    client = TestClient(app, **LOCAL)
    answer = client.post(f"/api/new-devices/{ident}/decision", json={"decision": decision},
                         headers=SEND)
    assert answer.json() == {"ok": True, "state": state}
    assert client.get("/api/new-devices").json()["counts"][state] == 1


def test_decisions_need_the_same_protections_as_every_other_change(found):
    app, ident = found
    path, body = f"/api/new-devices/{ident}/decision", {"decision": "approve"}
    local = TestClient(app, **LOCAL)
    assert local.post(path, json=body).status_code == 403  # no token
    assert local.post(path, json=body, headers={**SEND, "Origin": "https://evil.example"}
                      ).status_code == 403
    assert local.post(path, content=json.dumps(body), headers={**SEND, "Content-Type": "text/plain"}
                      ).status_code in (403, 415)
    away = TestClient(app, client=("192.168.1.9", 1), base_url="http://localhost")
    assert away.post(path, json=body, headers=SEND).status_code == 403
    assert away.get("/api/new-devices").json()["can_modify"] is False
    assert TOKEN not in away.get("/").text and TOKEN in local.get("/").text
    assert local.get("/api/new-devices").json()["counts"]["new"] == 1
    assert local.post("/api/new-devices/999/decision", json=body, headers=SEND).status_code == 404
    assert local.post(path, json={"decision": "block"}, headers=SEND).status_code == 422


# ------------------------------------------------------------------ messages
def test_what_was_sent_is_listed(db, devices, clock):
    sender = Sender()
    cfg = NotificationsConfig(discord=True)
    app = build(db, devices, clock, notifications=cfg, notify_sender=sender)
    notifier = Notifier(db, cfg, sender, clock=clock)
    notifier.step()
    raise_alert(db, T0, X)
    notifier.step()
    body = TestClient(app, **LOCAL).get("/api/notifications").json()
    assert body["enabled"] and body["channels"] == [
        {"channel": "discord", "label": "Discord", "problem": None}]
    assert [(m["channel"], m["status"]) for m in body["recent"]] == [("Discord", "sent")]


def test_a_missing_or_bad_address_is_explained_without_showing_it(db, devices, clock, monkeypatch):
    app = build(db, devices, clock, notifications=NotificationsConfig(discord=True),
                notify_sender=WebhookSender())
    client = TestClient(app, **LOCAL)
    assert "no address" in client.get("/api/notifications").json()["channels"][0]["problem"]
    monkeypatch.setenv("NETMONLT_WEBHOOK_DISCORD", "https://10.0.0.1/hunter2")
    answer = client.get("/api/notifications")
    assert "not a Discord" in answer.text or "full name" in answer.text
    assert "hunter2" not in answer.text


def test_the_test_button(db, devices, clock):
    sender = Sender()
    app = build(db, devices, clock, notifications=NotificationsConfig(discord=True),
                notify_sender=sender)
    client = TestClient(app, **LOCAL)

    def press(channel="discord", headers=SEND):
        return client.post("/api/notifications/test", json={"channel": channel}, headers=headers)

    assert press(headers={}).status_code == 403 and sender.sent == []
    assert press("webhook").status_code == 409  # not switched on
    assert press().json()["ok"] is True and len(sender.sent) == 1
    sender.error = "the service did not answer"
    assert press().json() == {"ok": False, "detail": "Not sent: the service did not answer."}
    assert press().status_code == 429  # it cannot be used to flood anyone


def test_the_demo_never_sends_even_a_test(db, devices, clock):
    sender = Sender()
    app = build(db, devices, clock, mode="simulated", notify_sender=sender,
                notifications=NotificationsConfig(discord=True))
    answer = TestClient(app, **LOCAL).post("/api/notifications/test", json={"channel": "discord"},
                                           headers=SEND)
    assert answer.json()["ok"] is False and sender.sent == []


# ------------------------------------------------------------------ settings
class Vault:
    """A stand-in for the system's password store."""

    def __init__(self):
        self.kept = {}

    def get_password(self, service, name):
        return self.kept.get(name)

    def set_password(self, service, name, value):
        self.kept[name] = value

    def delete_password(self, service, name):
        del self.kept[name]


@pytest.fixture
def vault(monkeypatch):
    store = Vault()
    monkeypatch.setattr(secret_store, "_backend", lambda: (store, "Test Vault"))
    return store


@pytest.fixture
def real(tmp_path):
    source = AppSource(tmp_path / "home")
    with running(source) as (client, _):
        client.post("/api/setup", json={"choice": "real"}, headers=SEND)
        assert save(client, form(client, devices=[new_device()])).status_code == 200
        yield client, tmp_path / "home"


def store_address(client, value, name="NETMONLT_WEBHOOK_DISCORD"):
    return client.put("/api/settings/secret", json={"name": name, "value": value}, headers=SEND)


def test_switching_on_needs_an_address_first_and_the_file_never_holds_it(real, vault):
    client, home = real
    answer = save(client, form(client, notify_discord=True))
    assert answer.status_code == 422 and "address" in answer.json()["errors"]["notify_discord"]
    assert store_address(client, "https://192.168.1.1/x").status_code == 422
    assert vault.kept == {}
    assert store_address(client, f" {DISCORD}\n").status_code in (200, 409)
    assert store_address(client, DISCORD).json()["source"] == "store"
    assert vault.kept == {"NETMONLT_WEBHOOK_DISCORD": DISCORD}
    assert save(client, form(client, notify_discord=True)).status_code == 200
    answer = client.get("/api/settings")
    assert answer.json()["notify_discord"] is True and DISCORD not in answer.text
    for path in home.rglob("*"):
        assert not path.is_file() or DISCORD.encode() not in path.read_bytes(), path


def test_every_new_setting_is_saved_and_leaving_them_out_changes_nothing(real, vault):
    client, home = real
    store_address(client, "https://hooks.example.com/x", "NETMONLT_WEBHOOK_URL")
    wanted = {"notify_webhook": True, "notify_critical_only": True, "notify_recoveries": False,
              "new_devices_enabled": True}
    assert save(client, form(client, **wanted)).status_code == 200
    raw = ConfigFile(home / "devices.yaml").read().raw
    assert raw["notifications"] == {"webhook": True, "recoveries": False,
                                    "min_severity": "critical"}
    assert raw["new_devices"] == {"enabled": True}
    assert save(client, form(client)).status_code == 200  # an older page that does not send them
    now = client.get("/api/settings").json()
    assert {k: now[k] for k in wanted} == wanted


def test_an_address_lost_later_does_not_block_other_settings(real, vault):
    client, _ = real
    store_address(client, DISCORD)
    save(client, form(client, notify_discord=True))
    vault.kept.clear()
    assert save(client, form(client, notify_discord=True, poll_interval_s=20)).status_code == 200


def test_no_test_can_reach_the_internet(monkeypatch):
    """The rest of this file relies on the sender being replaced; make sure of it here."""
    monkeypatch.setattr(webhook.socket, "getaddrinfo", lambda *a, **k: pytest.fail("looked up"))
    with pytest.raises(WebhookError):
        WebhookSender()("discord", {})
