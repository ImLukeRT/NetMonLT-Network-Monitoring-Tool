"""The settings form: field-by-field errors, the parser's own rules, and nothing lost."""

import copy

import pytest

from netmonlt.inventory import parse_inventory
from netmonlt.settings import (
    SettingsForm,
    SettingsInvalid,
    apply_form,
    removed_devices,
    to_form,
)

SNMP = {"enabled": True, "credentials_env": "NETMONLT_SNMP_SW", "priv_protocol": "AES256"}
RAW = {
    "mode": "real", "poll_interval_s": 10, "snmp_poll_interval_s": 60,
    "quality": {"min_checks": 12},
    "devices": [
        {"name": "router", "address": "192.0.2.1", "type": "router", "authorized": True},
        {"name": "switch", "address": "192.0.2.2", "authorized": True, "snmp": SNMP},
    ],
}


def form(raw=RAW, **changes) -> SettingsForm:
    shown = to_form(raw)
    keys = ("poll_interval_s", "quality", "degraded_loss_pct", "degraded_latency_ms",
            "correlation_minutes", "flapping_recurrences", "operator_actions", "wifi_enabled")
    data = {k: copy.deepcopy(shown[k]) for k in keys}
    data["devices"] = [{k: v for k, v in d.items() if k != "extras"} for d in shown["devices"]]
    return SettingsForm(revision="r", **{**data, **changes})


def device(**changes):
    return {"original_name": None, "name": "nas", "address": "192.0.2.5", "type": "nas",
            "authorized": True, **changes}


def errors(raw=RAW, **changes):
    with pytest.raises(SettingsInvalid) as caught:
        apply_form(raw, form(raw, **changes))
    return caught.value.errors


def test_an_unchanged_form_changes_nothing_at_all():
    before = copy.deepcopy(RAW)
    assert apply_form(RAW, form()) == before and RAW == before


def test_parts_the_form_does_not_show_are_carried_over():
    devices = [d.model_dump() for d in form().devices]
    devices[1].update(name="core-switch", address="192.0.2.3")
    new = apply_form(RAW, form(devices=devices))
    assert new["devices"][1] == {"name": "core-switch", "address": "192.0.2.3", "authorized": True,
                                 "snmp": SNMP}
    assert new["snmp_poll_interval_s"] == 60 and new["quality"] == {"min_checks": 12}
    assert RAW["devices"][1]["name"] == "switch"  # the original is not edited


def test_changed_values_are_written_in_the_files_own_format():
    new = apply_form(RAW, form(
        poll_interval_s="15", degraded_latency_ms="200", correlation_minutes="30",
        flapping_recurrences="4", operator_actions=True, wifi_enabled=True, degraded_loss_pct="50",
        quality={**to_form(RAW)["quality"],
                 "jitter_ms": {"excellent": "2,5", "good": 9, "fair": "20"}},
    ))
    assert new["poll_interval_s"] == 15
    assert new["alerts"] == {"degraded_loss_pct": 50, "degraded_latency_ms": 200}
    assert new["incidents"] == {"correlation_window_s": 1800, "flapping_recurrences": 4,
                                "operator_actions": True}
    assert new["wifi"] == {"enabled": True}
    assert new["quality"] == {"min_checks": 12,
                              "jitter_ms": {"excellent": 2.5, "good": 9, "fair": 20}}
    parsed = parse_inventory(new)
    assert parsed.alerts.degraded_latency_ms == 200 and parsed.incidents.operator_actions is True


def test_each_problem_is_reported_beside_its_own_field():
    found = errors(
        poll_interval_s="2", degraded_loss_pct="lots", correlation_minutes="",
        flapping_recurrences="1.5",
        devices=[device(name="my nas"), device(name="", address=""),
                 device(name="cam", authorized=False, type=" ")],
        quality={**to_form(RAW)["quality"],
                 "latency_ms": {"excellent": 30, "good": 20, "fair": "x"},
                 "loss_pct": {"excellent": 1, "good": 1, "fair": 101}},
    )
    assert set(found) == {
        "poll_interval_s", "degraded_loss_pct", "correlation_minutes", "flapping_recurrences",
        "devices.0.name", "devices.1.name", "devices.1.address", "devices.2.type",
        "devices.2.authorized", "quality.latency_ms.fair", "quality.loss_pct.fair"}
    assert found["poll_interval_s"] == "Enter a number from 5 to 86400 seconds."
    assert "no spaces" in found["devices.0.name"] and "permission" in found["devices.2.authorized"]


def test_grades_must_go_up():
    found = errors(quality={**to_form(RAW)["quality"],
                            "latency_ms": {"excellent": 30, "good": 20, "fair": 40}})
    assert found == {"quality.latency_ms.good": "Must be more than Excellent (30)."}


@pytest.mark.parametrize("address", [
    "192.0.2.0/24", "192.0.2.1-20", "192.0.2.*", "224.0.0.1", "255.255.255.255", "0.0.0.0",
    "0x7f.1", "-f", "a;id", "2001:db8::1", "192.0.2.1 192.0.2.2",
])
def test_every_unsafe_target_the_file_refuses_is_refused_here_too(address):
    found = errors(devices=[device(address=address)])
    assert set(found) == {"devices.0.address"}
    message = found["devices.0.address"]
    assert message.endswith("or one name such as nas.home.")
    assert "devices[" not in message and "CIDR" not in message  # plain words, not parser terms


def test_real_devices_need_permission_and_simulated_ones_do_not():
    assert set(errors(devices=[device(authorized=False)])) == {"devices.0.authorized"}
    simulated = {"mode": "simulated", "devices": [{"name": "a", "address": "x"}]}
    new = apply_form(simulated, form(simulated, devices=[device(authorized=False)]))
    assert new["devices"] == [{"name": "nas", "address": "192.0.2.5", "type": "nas"}]


def test_duplicate_names_an_empty_list_and_stale_devices_are_refused():
    assert "already called" in errors(devices=[device(), device()])["devices.1.name"]
    assert "at least one" in errors(devices=[])["devices"]
    assert "out of date" in errors(devices=[device(original_name="gone")])["form"]
    twice = [device(name="a", original_name="router"), device(name="b", original_name="router")]
    assert "out of date" in errors(devices=twice)["form"]


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "1e999", True, None, [], {}])
def test_things_that_are_not_ordinary_numbers_are_refused(value):
    assert set(errors(degraded_latency_ms=value)) == {"degraded_latency_ms"}


def test_a_file_with_no_devices_yet_still_has_settings_to_show():
    shown = to_form({"mode": "real", "poll_interval_s": 10, "devices": []})
    assert shown["devices"] == [] and shown["mode"] == "real"
    assert shown["operator_actions"] is False  # off by default for real monitoring


def test_removed_and_renamed_devices_are_the_ones_that_lose_history():
    devices = [d.model_dump() for d in form().devices]
    assert removed_devices(RAW, form()) == []
    assert removed_devices(RAW, form(devices=devices[:1])) == ["switch"]
    devices[0]["name"] = "gateway"
    assert removed_devices(RAW, form(devices=devices)) == ["router"]
    # history is stored by name, so removing and re-adding one under the same name keeps it
    assert removed_devices(RAW, form(devices=[device(name="router"), devices[1]])) == []


def test_a_device_cannot_take_over_the_name_another_ones_history_is_stored_under():
    devices = [d.model_dump() for d in form().devices]
    devices[0]["name"], devices[1]["name"] = "switch", "router"  # swapped
    found = errors(devices=devices)
    assert set(found) == {"devices.0.name", "devices.1.name"}
    assert "another device" in found["devices.0.name"]
