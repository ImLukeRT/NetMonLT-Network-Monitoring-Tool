"""Accounts in a real browser: adding the first one, signing in, and what a viewer sees."""

import os

from browser_support import drive, needs_browser, serving
from netmonlt.accounts import Accounts
from netmonlt.config_file import ConfigFile
from netmonlt.runtime import REAL, AppSource
from netmonlt.webapp import create_webapp
from test_accounts import FAST, GOOD
from webapp_helpers import Prepare, make_runtime, new_device

pytestmark = needs_browser


def test_a_person_can_switch_login_on_and_use_it(tmp_path):
    device = {k: v for k, v in new_device().items() if k != "original_name"}
    ConfigFile(tmp_path / "devices.yaml").save(
        {"mode": "real", "devices": [device], "new_devices": {"enabled": True}}, revision="none")
    source = AppSource(tmp_path)
    source.choose(REAL)

    class Parts(Prepare):
        def __call__(self, inventory):
            from netmonlt.neighbours import SimulatedNeighbours

            return {**super().__call__(inventory), "neighbour_source": SimulatedNeighbours()}

    accounts = Accounts(":memory:", hasher=FAST)
    shots = os.environ.get("NETMONLT_SHOTS")
    web = create_webapp(make_runtime(source, Parts()), settings=True, accounts=accounts)
    with serving(web) as base:
        seen = drive("login_flow.js", base, GOOD, *([shots] if shots else []))
    assert seen["errors"] == [] and seen["blocked"] == []
    assert "at least 12" in seen["weak"] and "do not match" in seen["wrong"]
    assert seen["who"] == "luke (operator)"
    assert seen["viewerSettingsLinks"] == 0 and seen["viewerButtons"] == 0
    assert seen["endedAt"] == "/login"
    assert [(a["name"], a["role"]) for a in accounts.list()] == [
        ("guest", "viewer"), ("luke", "operator")]
