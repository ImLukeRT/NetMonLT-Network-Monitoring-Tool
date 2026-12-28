"""The settings page in a real browser: nothing typed is lost, and accounts work in the demo."""


from browser_support import drive, needs_browser, serving
from netmonlt import secret_store
from netmonlt.accounts import Accounts
from netmonlt.config_file import ConfigFile
from netmonlt.runtime import REAL, AppSource
from netmonlt.webapp import create_webapp
from test_accounts import FAST
from test_api_alerting import Vault
from webapp_helpers import make_runtime, new_device

ADDRESS = "https://hooks.example.com/a-secret-part"


@needs_browser
def test_what_was_typed_is_kept_and_accounts_work_in_the_demo(tmp_path, monkeypatch):
    vault = Vault()
    monkeypatch.setattr(secret_store, "_backend", lambda: (vault, "Test Vault"))
    device = {k: v for k, v in new_device().items() if k != "original_name"}
    ConfigFile(tmp_path / "devices.yaml").save(
        {"mode": "real", "devices": [device]}, revision="none")
    source = AppSource(tmp_path)
    source.choose(REAL)
    web = create_webapp(make_runtime(source), settings=True,
                        accounts=Accounts(":memory:", hasher=FAST))
    with serving(web) as base:
        seen = drive("settings_care_flow.js", base, ADDRESS)
    assert seen["errors"] == [] and seen["blocked"] == []
    assert "Save this one" in seen["warning"] and seen["kept"] is True
    assert seen["savesAfterWarning"] == seen["savesAfterEnter"] == 0
    assert seen["stayed"] == "/settings"
    assert vault.kept == {"NETMONLT_WEBHOOK_URL": ADDRESS}
    assert seen["formDuringDemo"] is False and seen["accountsDuringDemo"] is True
