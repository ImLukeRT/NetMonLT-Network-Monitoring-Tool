"""Run the outer web app (setup, settings) with probes that never touch a network."""

import contextlib

from fastapi.testclient import TestClient

from netmonlt.__main__ import open_monitor
from netmonlt.probes import SimulatedProber
from netmonlt.runtime import AppSource, Builder, FixedSource, Runtime, StartupError
from netmonlt.webapp import create_webapp

TOKEN = "test-token-" + "x" * 32
LOCAL = {"client": ("127.0.0.1", 50123), "base_url": "http://localhost"}
SEND = {"X-NetMonLT-Token": TOKEN, "Content-Type": "application/json"}


class Prepare:
    """Stands in for `prepare`: every device is measured by the simulator, whatever the mode."""

    def __init__(self):
        self.seen, self.fail_with = [], None

    def __call__(self, inventory):
        self.seen.append(inventory)
        if self.fail_with:
            raise StartupError(self.fail_with)
        return {"prober": SimulatedProber()}


def make_runtime(source, prepare=None, open_=open_monitor):
    return Runtime(source, Builder(prepare or Prepare(), open_), TOKEN)


@contextlib.contextmanager
def running(source, prepare=None, settings=True, open_=open_monitor, **kw):
    """A started app and a client on this computer. Yields (client, runtime)."""
    runtime = make_runtime(source, prepare, open_)
    with TestClient(create_webapp(runtime, settings=settings, **kw), **LOCAL,
                    follow_redirects=False) as client:
        yield client, runtime


def form(client, **changes):
    """The current settings as the page would send them back, with changes."""
    data = client.get("/api/settings").json()
    keys = ("revision", "poll_interval_s", "quality", "degraded_loss_pct", "degraded_latency_ms",
            "correlation_minutes", "flapping_recurrences", "operator_actions", "wifi_enabled")
    sent = {k: data[k] for k in keys}
    sent["devices"] = [{k: d[k] for k in ("original_name", "name", "address", "type", "authorized")}
                       for d in data["devices"]]
    return {**sent, **changes}


def new_device(**changes):
    return {"original_name": None, "name": "router", "address": "192.0.2.1", "type": "router",
            "authorized": True, **changes}


def save(client, body):
    return client.put("/api/settings", json=body, headers=SEND)


__all__ = ["AppSource", "FixedSource", "LOCAL", "Prepare", "SEND", "TOKEN", "form", "make_runtime",
           "new_device", "running", "save"]
