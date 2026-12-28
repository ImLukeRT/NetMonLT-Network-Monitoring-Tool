"""Messages and new devices in a real browser, with a stand-in service and a made-up network."""

import os

from browser_support import drive, needs_browser, serving
from netmonlt import neighbours as nb
from netmonlt import secret_store
from netmonlt.config_file import ConfigFile
from netmonlt.neighbours import Neighbour
from netmonlt.runtime import REAL
from netmonlt.webapp import create_webapp
from test_api_alerting import DISCORD, Sender, Table, Vault
from webapp_helpers import AppSource, Prepare, make_runtime, new_device

pytestmark = needs_browser


def test_a_person_can_switch_on_messages_and_new_device_alerts(tmp_path, monkeypatch):
    vault, sender = Vault(), Sender()
    monkeypatch.setattr(secret_store, "_backend", lambda: (vault, "Test Vault"))
    monkeypatch.setattr(nb, "LEARNING_S", 0.0)

    class Parts(Prepare):
        def __call__(self, inventory):
            parts = super().__call__(inventory)
            if inventory.notifications.channels:
                parts["notify_sender"] = sender
            if inventory.new_devices.enabled:
                parts["neighbour_source"] = Table(Neighbour("192.168.1.77", "da:a1:19:ab:cd:ef"))
            return parts

    device = {k: v for k, v in new_device().items() if k != "original_name"}
    ConfigFile(tmp_path / "devices.yaml").save(
        {"mode": "real", "devices": [device]}, revision="none")
    source = AppSource(tmp_path)
    source.choose(REAL)
    shots = os.environ.get("NETMONLT_SHOTS")
    web = create_webapp(make_runtime(source, Parts()), settings=True)
    with serving(web) as base:
        seen = drive("alerting_flow.js", base, DISCORD, *([shots] if shots else []))
    assert seen["errors"] == [] and seen["blocked"] == []
    assert seen["hiddenAtFirst"] is True
    assert "address" in seen["noAddress"] and seen["addressLeftInPage"] == ""
    assert "New" in seen["device"] and "192.•.•.77" in seen["device"]
    assert "private address" in seen["device"] and "ab:cd" not in seen["device"]
    assert "Approved" in seen["approved"]
    assert [channel for channel, _ in sender.sent] == ["discord"]
    assert vault.kept == {"NETMONLT_WEBHOOK_DISCORD": DISCORD}
