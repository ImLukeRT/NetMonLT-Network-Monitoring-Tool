"""The settings form: turning the inventory into form values, and form values into an inventory.

The form edits the RAW mapping read from the YAML file, and only the parts it shows. Anything it
does not show (SNMP and QoS blocks, simulation profiles, other settings) is carried over untouched,
and a setting left at its current value is not added to the file.

Every rule is the inventory parser's own. Each field is checked on its own through that parser so
a problem can be shown beside the field, and the finished result is parsed once more as a whole.
"""

import copy
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from netmonlt import inventory as inv
from netmonlt.alerts import CONFIRM_CHECKS
from netmonlt.collector import PINGS_PER_CHECK
from netmonlt.snmp import credential_env_names

MAX_DEVICES = 200
DEVICE_TYPES = (
    "router", "switch", "access-point", "firewall", "server", "nas", "computer", "printer",
    "phone", "camera", "tv", "host",
)
QUALITY_FIGURES = ("latency_ms", "jitter_ms", "loss_pct")
QUALITY_LEVELS = ("excellent", "good", "fair")
_NAME_HELP = "Use 1 to 64 letters, numbers, dots, dashes or underscores, with no spaces."
_ADDRESS_HELP = "Enter one address such as 192.168.1.1, or one name such as nas.home."
# The parser's reasons for refusing an address, in plainer words.
_ADDRESS_REASONS = (
    ("CIDR", "That is a whole range of addresses. Add each device on its own."),
    ("wildcards", "That is more than one address. Add each device on its own."),
    ("IPv4 addresses are supported", "Only IPv4 addresses (four numbers with dots) work here."),
    ("multicast", "That is a special address that reaches many devices at once, so it is not "
                  "allowed."),
)


class DeviceForm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    original_name: str | None = Field(None, max_length=64)  # None: a new device
    name: str = Field("", max_length=200)
    address: str = Field("", max_length=300)
    type: str = Field("", max_length=64)
    authorized: bool = False


class SettingsForm(BaseModel):
    """What the page sends. Numbers may arrive as text: a person typed them."""

    model_config = ConfigDict(extra="forbid")
    revision: str = Field(max_length=64)
    devices: list[DeviceForm] = Field(max_length=MAX_DEVICES)
    poll_interval_s: Any = None
    quality: dict[str, dict[str, Any]] = {}
    degraded_loss_pct: Any = None
    degraded_latency_ms: Any = None
    correlation_minutes: Any = None
    flapping_recurrences: Any = None
    operator_actions: bool = False
    wifi_enabled: bool = False
    # None: leave it as it is in the file.
    notify_discord: bool | None = None
    notify_webhook: bool | None = None
    notify_critical_only: bool | None = None
    notify_recoveries: bool | None = None
    new_devices_enabled: bool | None = None
    confirm_replace: bool = False  # the file was written by hand, and replacing it is fine
    confirm_remove: list[str] = Field([], max_length=MAX_DEVICES)


class SettingsInvalid(Exception):
    """`errors` maps a field's id on the page to a plain-English message."""

    def __init__(self, errors: dict[str, str]):
        self.errors = errors
        super().__init__(f"{len(errors)} field(s) need attention")


def _effective(raw: dict) -> inv.Inventory:
    """The settings in force. A file with no devices yet still has settings to show."""
    if raw.get("devices"):
        return inv.parse_inventory(raw)
    placeholder = {"name": "none", "address": "127.0.0.1", "authorized": True}
    return inv.parse_inventory({**raw, "devices": [placeholder]})


def needed_secrets(raw: dict) -> list[dict[str, str]]:
    """The secrets the file refers to, as {name, label}. Only these can be stored from the page."""
    kinds = {"_USER": "user name", "_AUTH_KEY": "authentication key", "_PRIV_KEY": "privacy key"}
    found = {}
    current = _effective(raw)
    for device in current.snmp_devices if current.mode == "real" else ():
        for name in credential_env_names(device.snmp):
            kind = next(text for end, text in kinds.items() if name.endswith(end))
            found.setdefault(name, f"SNMPv3 {kind} for {device.name}")
    return [{"name": name, "label": label} for name, label in found.items()]


def operator_actions_on(inventory: inv.Inventory) -> bool:
    chosen = inventory.incidents.operator_actions
    return inventory.mode == "simulated" if chosen is None else chosen


def to_form(raw: dict) -> dict:
    """The page's starting values."""
    current = _effective(raw)
    real = current.mode == "real"
    return {
        "mode": current.mode,
        "devices": [
            {
                "original_name": d["name"], "name": d["name"], "address": d["address"],
                "type": d.get("type", "host"), "authorized": d.get("authorized", False),
                "extras": [label for key, label in (("snmp", "SNMP"), ("qos", "QoS"))
                           if isinstance(d.get(key), dict) and d[key].get("enabled")],
            }
            for d in raw.get("devices") or []
        ],
        "poll_interval_s": current.poll_interval_s,
        "quality": {f: {lv: getattr(getattr(current.quality, f), lv) for lv in QUALITY_LEVELS}
                    for f in QUALITY_FIGURES},
        "degraded_loss_pct": current.alerts.degraded_loss_pct,
        "degraded_latency_ms": current.alerts.degraded_latency_ms,
        "correlation_minutes": round(current.incidents.correlation_window_s / 60, 2),
        "flapping_recurrences": current.incidents.flapping_recurrences,
        "operator_actions": operator_actions_on(current),
        "wifi_enabled": current.wifi.enabled,
        "notify_discord": current.notifications.discord,
        "notify_webhook": current.notifications.webhook,
        "notify_critical_only": current.notifications.min_severity == "critical",
        "notify_recoveries": current.notifications.recoveries,
        "new_devices_enabled": current.new_devices.enabled,
        "facts": {
            "confirm_checks": CONFIRM_CHECKS, "pings_per_check": PINGS_PER_CHECK,
            "min_poll_interval_s": inv.REAL_MIN_INTERVAL_S if real else 0.1,
            "device_types": list(DEVICE_TYPES), "max_devices": MAX_DEVICES,
        },
    }


def _number(value: Any) -> float | int | None:
    """A number typed by a person ("10", " 2.5 ", "2,5"), or None if it is not one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value or "").strip().replace(",", ".")
    try:
        number = float(text)
    except ValueError:
        return None
    return int(number) if number.is_integer() and "e" not in text.lower() else number


class _Checker:
    def __init__(self) -> None:
        self.errors: dict[str, str] = {}

    def number(self, field: str, value: Any, minimum: float, maximum: float,
               *, whole: bool = False, unit: str = "") -> float | int | None:
        number = _number(value)
        suffix = f" {unit}" if unit else ""
        if number is None:
            self.errors[field] = "Enter a number."
        elif not minimum <= number <= maximum:  # also refuses NaN and infinity
            self.errors[field] = f"Enter a number from {minimum:g} to {maximum:g}{suffix}."
        elif whole and number != int(number):
            self.errors[field] = "Enter a whole number."
        else:
            return int(number) if whole else number
        return None


def _parser_accepts(check: Callable[[], Any]) -> str | None:
    """The inventory parser's complaint about something, or None if it accepts it."""
    try:
        check()
    except inv.InventoryError as exc:
        return str(exc)
    return None


def _device_errors(form: DeviceForm, mode: str) -> dict[str, str]:
    """Problems with one device, by field. Each rule is asked of the inventory parser."""
    good = {"name": "x", "address": "127.0.0.1", "type": "host", "authorized": True}

    def refused(**changed: Any) -> str | None:
        return _parser_accepts(lambda: inv._parse_device({**good, **changed}, 0, mode))

    errors = {}
    if not form.name:
        errors["name"] = "Give the device a name."
    elif refused(name=form.name):
        errors["name"] = _NAME_HELP
    if not form.address:
        errors["address"] = _ADDRESS_HELP
    elif reason := refused(address=form.address):
        why = next((text for key, text in _ADDRESS_REASONS if key in reason), "")
        errors["address"] = f"{why} {_ADDRESS_HELP}".strip()
    if not form.type:
        errors["type"] = "Choose or type what kind of device this is."
    if mode == "real" and not form.authorized:
        errors["authorized"] = "Tick this only if you own the device or have permission to " \
                               "monitor it. NetMonLT will not check it otherwise."
    return errors


def apply_form(raw: dict, form: SettingsForm) -> dict:
    """A new raw mapping with the form's changes. Raises SettingsInvalid; never edits `raw`."""
    new = copy.deepcopy(raw)
    current = _effective(raw)
    mode = current.mode
    check = _Checker()

    # ---- devices
    existing = {d["name"]: d for d in new.get("devices") or []}
    devices, seen, used = [], set(), set()
    if not form.devices:
        check.errors["devices"] = "Add at least one device to monitor."
    for i, item in enumerate(form.devices):
        entry = item.model_copy(update={"name": item.name.strip(), "address": item.address.strip(),
                                        "type": item.type.strip()})
        for field, message in _device_errors(entry, mode).items():
            check.errors[f"devices.{i}.{field}"] = message
        if entry.name and entry.name in seen:
            check.errors[f"devices.{i}.name"] = f'Another device is already called "{entry.name}".'
        elif entry.original_name and entry.name != entry.original_name and entry.name in existing:
            # History is stored by name, so this device would inherit another one's past.
            check.errors[f"devices.{i}.name"] = (
                f'"{entry.name}" was the name of another device, whose history is stored under it. '
                "Choose a different name.")
        seen.add(entry.name)
        if entry.original_name is None:
            device = {}
        elif entry.original_name in existing and entry.original_name not in used:
            device = existing[entry.original_name]
            used.add(entry.original_name)
        else:
            check.errors["form"] = "The device list is out of date. Reload the page and try again."
            continue
        device.update(name=entry.name, address=entry.address)
        if entry.type != device.get("type", "host"):
            device["type"] = entry.type
        if entry.authorized != device.get("authorized", False):
            device["authorized"] = entry.authorized
        devices.append(device)
    new["devices"] = devices

    # ---- numbers: only a changed value is written
    minimum = inv.REAL_MIN_INTERVAL_S if mode == "real" else 0.1
    interval = check.number("poll_interval_s", form.poll_interval_s, minimum, 86400, unit="seconds")
    if interval is not None and interval != current.poll_interval_s:
        new["poll_interval_s"] = interval
    _apply_quality(new, current, form, check)
    for field, top in (("degraded_loss_pct", 100), ("degraded_latency_ms", 60_000)):
        value = check.number(field, getattr(form, field), 1, top)
        if value is not None and value != getattr(current.alerts, field):
            _block(new, "alerts")[field] = value

    # ---- incidents and Wi-Fi
    minutes = check.number("correlation_minutes", form.correlation_minutes, 1, 1440, unit="minutes")
    if minutes is not None and minutes != round(current.incidents.correlation_window_s / 60, 2):
        seconds = minutes * 60
        _block(new, "incidents")["correlation_window_s"] = (
            int(seconds) if float(seconds).is_integer() else round(seconds, 1))
    flaps = check.number("flapping_recurrences", form.flapping_recurrences, 1, 100, whole=True)
    if flaps is not None and flaps != current.incidents.flapping_recurrences:
        _block(new, "incidents")["flapping_recurrences"] = flaps
    if form.operator_actions != operator_actions_on(current):
        _block(new, "incidents")["operator_actions"] = form.operator_actions
    if form.wifi_enabled != current.wifi.enabled:
        _block(new, "wifi")["enabled"] = form.wifi_enabled

    # ---- notifications and new devices
    now = current.notifications
    for key, wanted, present in (
        ("discord", form.notify_discord, now.discord),
        ("webhook", form.notify_webhook, now.webhook),
        ("recoveries", form.notify_recoveries, now.recoveries),
    ):
        if wanted is not None and wanted != present:
            _block(new, "notifications")[key] = wanted
    critical_only = form.notify_critical_only
    if critical_only is not None and critical_only != (now.min_severity == "critical"):
        _block(new, "notifications")["min_severity"] = "critical" if critical_only else "warning"
    if form.new_devices_enabled not in (None, current.new_devices.enabled):
        _block(new, "new_devices")["enabled"] = form.new_devices_enabled

    if check.errors:
        raise SettingsInvalid(check.errors)
    # The parser has the last word on the whole file, including the parts the form cannot see.
    if reason := _parser_accepts(lambda: inv.parse_inventory(new)):
        raise SettingsInvalid({"form": f"These settings cannot be used: {reason}"})
    return new


def _block(raw: dict, key: str) -> dict:
    """The named block of the file, created if it is missing or empty."""
    if not isinstance(raw.get(key), dict):
        raw[key] = {}
    return raw[key]


def _apply_quality(new: dict, current: inv.Inventory, form: SettingsForm, check: _Checker) -> None:
    for figure in QUALITY_FIGURES:
        given = form.quality.get(figure, {})
        top = 100 if figure == "loss_pct" else 60_000
        values = {level: check.number(f"quality.{figure}.{level}", given.get(level), 0, top)
                  for level in QUALITY_LEVELS}
        if None in values.values():
            continue
        in_order = True
        for lower, upper in zip(QUALITY_LEVELS, QUALITY_LEVELS[1:], strict=False):
            if values[upper] <= values[lower]:
                in_order = False
                check.errors[f"quality.{figure}.{upper}"] = (
                    f"Must be more than {lower.capitalize()} ({values[lower]:g}).")
        now = getattr(current.quality, figure)
        if in_order and any(values[level] != getattr(now, level) for level in QUALITY_LEVELS):
            _block(new, "quality")[figure] = values


def removed_devices(old: dict, form: SettingsForm) -> list[str]:
    """Devices whose stored history would be deleted: removed from the list, or renamed."""
    kept = {d.name.strip() for d in form.devices}
    return [d["name"] for d in old.get("devices") or [] if d["name"] not in kept]
