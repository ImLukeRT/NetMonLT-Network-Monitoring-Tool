"""First run in a real browser: set up, make mistakes, fix them, change and remove devices."""

import os

from browser_support import drive, needs_browser, serving
from netmonlt.inventory import load_inventory
from netmonlt.webapp import create_webapp
from webapp_helpers import AppSource, make_runtime

pytestmark = needs_browser


def test_a_person_can_set_it_up_without_a_terminal(tmp_path):
    web = create_webapp(make_runtime(AppSource(tmp_path)), settings=True)
    shots = os.environ.get("NETMONLT_SHOTS")
    with serving(web) as base:
        seen = drive("setup_flow.js", base, *([shots] if shots else []))
    assert seen["errors"] == [] and seen["failed"] == []
    assert seen["blocked"] == []  # the content security policy stops nothing the pages need
    assert seen["firstPage"] == "/setup"
    assert "at least one device" in seen["emptyError"]
    assert set(seen["fieldErrors"]) == {
        "err-devices.0.name", "err-devices.0.address", "err-devices.0.authorized",
        "err-quality.latency_ms.good"}
    assert seen["focused"] == "devices.0.name"  # straight to the first problem
    assert seen["status"] == "4 things need fixing before this can be saved."
    assert seen["devices"] == ["router", "this-computer"] and seen["settingsLink"] == 1
    assert "deletes its stored checks" in seen["confirmText"]
    assert "this-computer" in seen["confirmText"]
    assert seen["afterNo"] == "Nothing was saved."
    assert seen["devicesAfter"] == ["router"]
    assert seen["sideways"] is False and seen["demoBadge"] == 1
    assert [d.name for d in load_inventory(tmp_path / "devices.yaml").devices] == ["router"]
