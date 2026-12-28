"""Queueing, retrying and limiting messages, with a stand-in for the service."""

import asyncio
import json
import threading

import pytest

from helpers import FakeClock
from incident_helpers import T0, D, U, X, raise_alert
from netmonlt import notify, secret_store
from netmonlt.domain import NotificationsConfig
from netmonlt.notify import Notifier, SimulatedSender, WebhookSender, describe, format_for
from netmonlt.storage import Database
from netmonlt.webhook import WebhookError

DISCORD = "https://discord.com/api/webhooks/123456789012345678/" + "aB3_-" * 13


class Service:
    """Records what it is sent, and fails as often as told."""

    def __init__(self, *failures):
        self.failures, self.got = list(failures), []

    def ready(self, channel):
        return None

    def __call__(self, channel, payload):
        if self.failures and (failure := self.failures.pop(0)):
            raise failure
        self.got.append((channel, payload["text"]))


def broken():
    return WebhookError("the service did not answer", retry=True)


@pytest.fixture
def clock():
    return FakeClock(T0)


def make(db, clock, service, **cfg):
    notifier = Notifier(db, NotificationsConfig(**{"discord": True, **cfg}), service, clock=clock,
                        jitter=lambda: 0.0)
    notifier.step()  # the starting point
    return notifier


def statuses(db):
    return [n["status"] for n in db.recent_notifications(500)]


def test_only_alerts_from_after_it_was_switched_on_are_sent_and_only_once(db, clock, devices):
    db.sync_devices(devices)
    raise_alert(db, T0 - 100, X)
    service = Service()
    notifier = make(db, clock, service, webhook=True)
    assert service.got == []
    raise_alert(db, T0, U)
    notifier.step()
    notifier.step()
    assert [channel for channel, _ in service.got] == ["discord", "webhook"]
    assert "alpha" in service.got[0][1] and "192.0.2" not in str(service.got)


def test_a_restart_neither_loses_nor_repeats(tmp_path, clock, devices):
    path = tmp_path / "x.db"
    first = Database(path)
    first.sync_devices(devices)
    make(first, clock, Service())
    raise_alert(first, T0, X)
    first.close()  # before the notifier looked again
    second = Database(path)
    service = Service()
    make(second, clock, service)
    assert len(service.got) == 1
    second.close()
    third = Database(path)
    make(third, clock, service)
    assert len(service.got) == 1
    third.close()


def test_switching_off_forgets_the_queue_and_the_starting_point(db, clock, devices):
    db.sync_devices(devices)
    notifier = make(db, clock, Service(broken()))
    raise_alert(db, T0, X)
    notifier.step()
    assert statuses(db) == ["pending"]
    db.forget_notification_cursor()
    raise_alert(db, T0 + 50, U)
    service = Service()
    clock.now += 600
    make(db, clock, service)
    assert service.got == [] and statuses(db) == ["expired"]


def test_failures_are_retried_with_growing_pauses_then_given_up(db, clock, devices):
    db.sync_devices(devices)
    service = Service(*(broken() for _ in range(9)))
    notifier = make(db, clock, service)
    raise_alert(db, T0, X)
    tried_at = []
    for second in range(400):
        clock.now = T0 + second
        before = len(service.failures)
        notifier.step()
        if len(service.failures) < before:
            tried_at.append(second)
    assert tried_at == [0, 5, 35, 155]
    row = db.recent_notifications()[0]
    assert (row["status"], row["attempts"]) == ("failed", 4)
    assert row["reason"] == "the service did not answer"


def test_a_failure_that_cannot_improve_is_not_retried(db, clock, devices):
    db.sync_devices(devices)
    service = Service(WebhookError("the service refused the message (code 400)"))
    notifier = make(db, clock, service)
    raise_alert(db, T0, X)
    notifier.step()
    clock.now += 1000
    notifier.step()
    assert service.got == [] and statuses(db) == ["failed"]


@pytest.mark.parametrize("asked, waits", [(60, 60), (999_999, notify.MAX_WAIT_S)])
def test_the_service_can_ask_for_a_longer_wait_within_reason(db, clock, devices, asked, waits):
    db.sync_devices(devices)
    service = Service(WebhookError("fewer", retry=True, after_s=asked))
    notifier = make(db, clock, service)
    raise_alert(db, T0, X)
    notifier.step()
    clock.now = T0 + waits - 1
    notifier.step()
    assert service.got == []
    clock.now = T0 + waits
    notifier.step()
    assert len(service.got) == 1


def test_each_channel_sends_at_most_ten_a_minute_and_the_rest_wait(db, clock, devices):
    db.sync_devices(devices)
    service = Service()
    notifier = make(db, clock, service)
    for n in range(15):
        raise_alert(db, T0 + n, X if n % 2 == 0 else U)
    notifier.step()
    notifier.step()
    assert len(service.got) == 10 and statuses(db).count("pending") == 5
    clock.now += 60
    notifier.step()
    assert len(service.got) == 15


def test_old_messages_are_dropped_rather_than_sent_late(db, clock, devices):
    db.sync_devices(devices)
    service = Service(broken())
    notifier = make(db, clock, service)
    raise_alert(db, T0, X)
    notifier.step()
    clock.now += notify.MAX_AGE_S + 1  # the computer was asleep
    notifier.step()
    assert service.got == [] and statuses(db) == ["expired"]


def test_stopping_does_not_wait_for_the_whole_queue(db, clock, devices):
    db.sync_devices(devices)

    class Stops(Service):
        def __call__(self, channel, payload):
            super().__call__(channel, payload)
            notifier.stopping = True

    service = Stops()
    notifier = make(db, clock, service)
    for n in range(5):
        raise_alert(db, T0 + n, X if n % 2 == 0 else U)
    notifier.step()
    assert len(service.got) == 1 and statuses(db).count("pending") == 4


def test_the_demo_records_messages_and_sends_nothing(db, clock, devices):
    db.sync_devices(devices)
    notifier = make(db, clock, SimulatedSender())
    raise_alert(db, T0, X)
    notifier.step()
    assert statuses(db) == ["simulated"]
    with pytest.raises(WebhookError):
        SimulatedSender()("discord", {})


# ------------------------------------------------------------------ which events, and their words
def alert(severity, before, after):
    return {"kind": "alert", "id": 1, "device": "nas", "ts": T0, "severity": severity,
            "from_status": before, "to_status": after, "message": "nas changed"}


@pytest.mark.parametrize("severity, before, after, everything, critical_only, no_recoveries", [
    ("critical", "up", "down", True, True, True),
    ("warning", "up", "degraded", True, False, True),
    ("info", "down", "up", True, True, False),
    ("info", "degraded", "up", True, False, False),  # its problem was not announced either
])
def test_which_alerts_are_wanted(severity, before, after, everything, critical_only, no_recoveries):
    event = alert(severity, before, after)
    wanted = [describe(event, cfg) is not None for cfg in (
        NotificationsConfig(discord=True), NotificationsConfig(discord=True,
                                                               min_severity="critical"),
        NotificationsConfig(discord=True, recoveries=False))]
    assert wanted == [everything, critical_only, no_recoveries]


def test_new_devices_are_announced_with_masked_addresses_unless_already_there():
    event = {"kind": "new_device", "id": 1, "ts": T0, "shown_mac": "02:00:5e:••:••:58",
             "shown_ip": "192.•.•.88", "private_mac": 1, "state": "new"}
    text = describe(event, NotificationsConfig(discord=True))["text"]
    assert "192.•.•.88" in text and "may be a phone" in text
    assert describe({**event, "state": "known"}, NotificationsConfig(discord=True)) is None


def test_a_discord_message_can_never_ping_anyone():
    posted = format_for("discord", {"event": "alert", "severity": "critical",
                                    "text": "@everyone " + "x" * 5000})
    assert posted["allowed_mentions"] == {"parse": []} and len(posted["content"]) <= 2000


# ------------------------------------------------------------------ the real sender's own checks
def test_the_real_sender_checks_the_address_and_never_repeats_it(monkeypatch):
    sender, sent = WebhookSender(), []
    monkeypatch.setattr(notify, "send", lambda target, body: sent.append((target.host, body)))
    assert "no address" in sender.ready("discord")
    with pytest.raises(WebhookError, match="no address"):
        sender("discord", {})
    monkeypatch.setenv("NETMONLT_WEBHOOK_DISCORD", "https://192.168.1.1/hunter2")
    assert "hunter2" not in sender.ready("discord")
    with pytest.raises(WebhookError) as caught:
        sender("discord", {})
    assert "hunter2" not in str(caught.value) and sent == []
    monkeypatch.setenv("NETMONLT_WEBHOOK_DISCORD", DISCORD)
    assert sender.ready("discord") is None
    sender("discord", {"event": "alert", "severity": "critical", "text": "nas is down"})
    assert sent[0][0] == "discord.com" and "nas is down" in sent[0][1]["content"]


def test_the_database_never_holds_the_address(tmp_path, clock, devices, monkeypatch):
    monkeypatch.setenv("NETMONLT_WEBHOOK_DISCORD", DISCORD)
    monkeypatch.setattr(notify, "send", lambda *a: (_ for _ in ()).throw(broken()))
    db = Database(tmp_path / "x.db")
    db.sync_devices(devices)
    notifier = make(db, clock, WebhookSender())
    raise_alert(db, T0, D)
    notifier.step()
    assert statuses(db) == ["pending"]
    db.close()
    stored = b"".join(p.read_bytes() for p in tmp_path.iterdir())
    assert DISCORD.rsplit("/", 1)[1].encode() not in stored
    assert secret_store.source("NETMONLT_WEBHOOK_DISCORD") == "environment"
    assert json.dumps(DISCORD).encode() not in stored


def test_messages_go_on_after_a_pause_in_the_middle_of_sending(db, clock, devices):
    """Pausing cancels the loop but cannot stop a message already on its way. Resuming starts a
    new loop, which must neither stay silent nor send that message a second time."""
    db.sync_devices(devices)
    sending, answer = threading.Event(), threading.Event()

    class Slow(Service):
        def __call__(self, channel, payload):
            sending.set()
            assert answer.wait(5)
            super().__call__(channel, payload)

    service = Slow()
    notifier = make(db, clock, service)
    raise_alert(db, T0, X)

    async def pause_and_resume():
        first = asyncio.create_task(notify.run_notifications_forever(notifier, 0.01))
        await asyncio.to_thread(sending.wait, 5)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        second = asyncio.create_task(notify.run_notifications_forever(notifier, 0.01))
        await asyncio.sleep(0.05)
        answer.set()
        raise_alert(db, T0 + 1, U)
        for _ in range(200):
            if len(service.got) >= 2:
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)  # time for anything sent twice to show
        second.cancel()

    asyncio.run(pause_and_resume())
    assert len(service.got) == 2 and statuses(db) == ["sent", "sent"]
    assert " down " in service.got[0][1] and " up " in service.got[1][1]
