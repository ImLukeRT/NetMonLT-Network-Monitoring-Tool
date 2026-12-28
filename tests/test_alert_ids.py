"""Alert numbers are never used twice, even after a device and its alerts are removed.

Incidents and notifications remember how far through the alerts they have got. SQLite reuses the
highest number once its row is deleted, so without care the next real alert would look like one that
was already handled, and would silently raise no incident."""

from incident_helpers import CFG, T0, U, X, process, raise_alert
from netmonlt.domain import NotificationsConfig


def test_an_alert_after_removing_a_device_still_raises_an_incident(db, devices):
    db.sync_devices(devices)
    raise_alert(db, T0, X, device="alpha")
    raise_alert(db, T0 + 60, X, device="beta")
    raise_alert(db, T0 + 90, U, device="beta")
    process(db)
    db.sync_devices(devices[:1])  # beta is removed on the settings page, and its alerts with it
    raise_alert(db, T0 + 5000, U, device="alpha")
    raise_alert(db, T0 + 9000, X, device="alpha")
    assert process(db, CFG, now=T0 + 9001) == 2
    alpha = [i for i in db.list_incidents(view="all") if i.device == "alpha"]
    assert [i.opened_ts for i in alpha] == [T0 + 9000, T0]
    ids = [r["id"] for r in db.recent_alerts()]
    assert ids == [5, 4, 1]


def test_it_holds_for_notifications_when_incidents_are_off(db, devices):
    db.sync_devices(devices)
    cfg, seen = NotificationsConfig(discord=True), []

    def look():
        db.queue_notifications(cfg, lambda e: seen.append(e["id"]) or {"text": "x"},
                               status="pending", now=T0)

    look()
    raise_alert(db, T0, X, device="beta")
    look()
    db.sync_devices(devices[:1])
    raise_alert(db, T0 + 10, X, device="alpha")
    look()
    assert seen == [1, 2]
