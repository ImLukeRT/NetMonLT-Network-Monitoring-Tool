"""Opt-in messages about alerts and new devices, sent to Discord or another webhook.

A separate task reads the alerts the monitor already stored, so a slow or broken webhook can never
delay or change monitoring. Each message is queued in the database first, so a restart does not lose
one (stopping at the very moment one is sent can repeat it), and only events from after a channel
was switched on are ever sent.

Failed deliveries are retried a few times with growing pauses, each channel sends at most a set
number per minute, and anything older than an hour is dropped rather than sent late and confusing.
In the simulated demo nothing is sent: the message is only recorded as "simulated".
"""

import asyncio
import json
import logging
import random
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from netmonlt import secret_store
from netmonlt.domain import NotificationsConfig
from netmonlt.security import Allowance
from netmonlt.storage import Database
from netmonlt.webhook import AddressError, WebhookError, parse_address, send

log = logging.getLogger(__name__)

SECRET_NAMES = {"discord": "NETMONLT_WEBHOOK_DISCORD", "webhook": "NETMONLT_WEBHOOK_URL"}
LABELS = {"discord": "Discord", "webhook": "your webhook"}
INTERVAL_S = 2.0
RETRY_AFTER_S = (5.0, 30.0, 120.0)  # so four attempts in all
MAX_WAIT_S = 600.0  # however long a service asks for
MAX_AGE_S = 3600.0
KEEP_S = 30 * 86400
PER_MINUTE = 10
PENDING, SENT, FAILED, EXPIRED, SIMULATED = "pending", "sent", "failed", "expired", "simulated"


def describe(event: dict[str, Any], cfg: NotificationsConfig) -> dict[str, Any] | None:
    """The message for an event, or None if this configuration does not want it. It contains the
    device's name but never its address."""
    when = datetime.fromtimestamp(event["ts"], UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if event["kind"] == "new_device":
        if event["state"] != "new":
            return None  # met while learning what already belongs on the network
        text = (f"New device on your network: {event['shown_ip']} ({event['shown_mac']}). Open "
                "NetMonLT to approve or ignore it.")
        if event["private_mac"]:
            text += (" It uses a private, changing address, so it may be a phone or laptop you "
                     "already know.")
        return {"event": "new_device", "severity": "info", "text": text, "time": when}
    if event["severity"] == "info":
        if not cfg.recoveries:
            return None
        if cfg.min_severity == "critical" and event["from_status"] != "down":
            return None  # the problem was not announced, so neither is its end
    elif cfg.min_severity == "critical" and event["severity"] != "critical":
        return None
    return {"event": "recovery" if event["severity"] == "info" else "alert",
            "severity": event["severity"], "device": event["device"],
            "from": event["from_status"], "to": event["to_status"], "text": event["message"],
            "time": when}


def format_for(channel: str, payload: dict[str, Any]) -> dict[str, Any]:
    """What is actually posted."""
    if channel == "discord":
        marks = {"critical": "🔴", "warning": "🟠"}
        mark = "🟢" if payload["event"] == "recovery" else marks.get(payload["severity"], "🔵")
        return {"username": "NetMonLT", "content": f"{mark} {payload['text']}"[:2000],
                "allowed_mentions": {"parse": []}}  # no text can ever ping @everyone
    return {"source": "NetMonLT", **payload}


class WebhookSender:
    """Sends for real. The address is read each time, so a changed one is used at once."""

    simulated = False

    def ready(self, channel: str) -> str | None:
        """None if the channel can be used, else what is wrong with its address."""
        url = secret_store.get(SECRET_NAMES[channel])
        if not url:
            return "no address has been entered yet."
        try:
            parse_address(url, channel)
        except AddressError as exc:
            return str(exc)
        return None

    def __call__(self, channel: str, payload: dict[str, Any]) -> None:
        url = secret_store.get(SECRET_NAMES[channel])
        if not url:
            raise WebhookError("no address has been entered yet")
        try:
            target = parse_address(url, channel)
        except AddressError as exc:
            raise WebhookError(str(exc)) from None
        send(target, format_for(channel, payload))


class SimulatedSender:
    """The demo: nothing leaves this computer. (Its messages are never even queued for sending.)"""

    simulated = True

    def ready(self, channel: str) -> str | None:
        return None

    def __call__(self, channel: str, payload: dict[str, Any]) -> None:
        raise WebhookError("the demo never sends anything")


class Notifier:
    def __init__(self, db: Database, cfg: NotificationsConfig, sender: Callable[[str, dict], None],
                 *, clock: Callable[[], float] = time.time,
                 jitter: Callable[[], float] = random.random):
        self._db, self._cfg, self._sender, self._clock = db, cfg, sender, clock
        self._jitter = jitter
        self.stopping = False  # set when the monitor stops, so a queue does not hold it up
        self._one_at_a_time = threading.Lock()
        self._simulated = getattr(sender, "simulated", False)
        self._allowance = Allowance(PER_MINUTE / 60, PER_MINUTE, clock=clock)

    def step(self) -> None:
        """Queue what is new, then try everything that is due. Blocking: run it in a thread.

        After a pause, a message from before it may still be on its way: wait for that one, or it
        would be sent twice."""
        with self._one_at_a_time:
            self._step()

    def _step(self) -> None:
        now = self._clock()
        self._db.queue_notifications(
            self._cfg, lambda event: describe(event, self._cfg),
            status=SIMULATED if self._simulated else PENDING, now=now)
        self._db.prune_notifications(now - KEEP_S)
        if self._simulated:
            return
        for item in self._db.due_notifications(now):
            if self.stopping:
                return
            self._deliver(item)

    def _deliver(self, item: dict) -> None:
        now, attempts = self._clock(), item["attempts"]

        def finish(status: str, reason: str | None, tried: int) -> None:
            self._db.update_notification(item["id"], status=status, attempts=tried, next_try=now,
                                         finished=now, reason=reason)

        if item["channel"] not in self._cfg.channels:
            finish(EXPIRED, "this channel was switched off", attempts)
            return
        if now - item["created"] > MAX_AGE_S:
            finish(EXPIRED, "it could not be sent within an hour", attempts)
            return
        if self._allowance.take(item["channel"]):
            return  # over this minute's limit: it stays queued
        try:
            self._sender(item["channel"], json.loads(item["payload"]))
        except WebhookError as exc:
            attempts += 1
            label = LABELS[item["channel"]]
            if not exc.retry or attempts > len(RETRY_AFTER_S):
                finish(FAILED, str(exc), attempts)
                log.warning("a message could not be sent to %s: %s", label, exc)
                return
            wait = RETRY_AFTER_S[attempts - 1] * (1 + 0.2 * self._jitter())
            wait = min(MAX_WAIT_S, max(wait, exc.after_s or 0))
            self._db.update_notification(item["id"], status=PENDING, attempts=attempts,
                                         next_try=now + wait, finished=None, reason=str(exc))
            log.info("a message to %s will be tried again in %.0f s: %s", label, wait, exc)
            return
        finish(SENT, None, attempts + 1)


async def run_notifications_forever(notifier: Notifier, interval_s: float = INTERVAL_S) -> None:
    notifier.stopping = False  # it may be left over from a pause
    while True:
        try:
            await asyncio.to_thread(notifier.step)
        except asyncio.CancelledError:
            notifier.stopping = True
            raise
        except Exception as exc:  # noqa: BLE001 - never let this end; the text might hold a secret
            log.error("sending notifications failed (%s)", type(exc).__name__)
        await asyncio.sleep(interval_s)
