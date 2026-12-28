# Architecture

[Back to the README](../README.md) · [All documentation](README.md)

## How it works

```mermaid
flowchart LR
    inv[("Device inventory<br/>YAML")] --> col
    subgraph probes["Probes (same interface)"]
        sim["SimulatedProber<br/>default, offline"]
        icmp["IcmpProber<br/>opt-in, system ping"]
    end
    inv --> snmp
    subgraph snmpc["SNMP clients (same interface)"]
        ssim["SimulatedSnmpClient<br/>default, offline"]
        spy["PySnmpClient<br/>opt-in, SNMPv3"]
    end
    col["Collector<br/>asyncio, 3 pings per check"] -->|"ping(device)"| probes
    probes -->|"PingResult"| col
    snmp["SNMP poller<br/>own loop and timeouts"] -->|"poll(device)"| snmpc
    snmpc -->|"interface counters"| snmp
    col -->|"status, latency"| db[("SQLite<br/>checks, alerts,<br/>interface state")]
    col -->|"each check"| alert["Alert state machine<br/>3 consecutive checks"]
    alert -->|"alerts, state"| db
    snmp -->|"rates, SNMP status"| db
    inv --> qosp
    qosp["QoS poller<br/>own loop and timeouts"] -->|"poll(device)"| qosc
    subgraph qosc["QoS clients (same interface)"]
        qsim["SimulatedQosClient<br/>default, offline"]
        qpy["PySnmpQosClient<br/>opt-in, SNMPv3, explicit adapter"]
    end
    qosc -->|"QosSnapshot"| qosp
    qosp -->|"rates, QoS status"| db
    wifi["Wi-Fi poller<br/>own loop, this computer only"] -->|"read()"| wsrc
    subgraph wsrc["Wi-Fi sources (same interface)"]
        wsim["SimulatedWifiSource<br/>default, offline"]
        wwin["WindowsWifiSource<br/>opt-in: WLAN API helper or netsh"]
    end
    wsrc -->|"WifiReading"| wifi
    wifi -->|"observations, status"| db
    db -->|"stored checks"| qual["Quality figures<br/>latency, jitter, loss, grade"]
    qual --> api
    db --> api["FastAPI<br/>JSON API: reads, and guarded changes"]
    api --> ui["Dashboard<br/>HTML, JS, SVG charts"]
```

| Component | File | Responsibility |
|---|---|---|
| Inventory | `inventory.py` | Loads and strictly validates the YAML (rejects unknown and duplicate keys, bad numbers, unsafe real-mode targets). |
| Probes | `probes/` | `Prober` interface; `SimulatedProber` and `IcmpProber` implement it. A probe that *cannot* measure raises `ProbeError`. |
| Collector | `collector.py` | Polls every device concurrently on a schedule, with a per-probe timeout. Stores each check, then feeds it to the alert state machine. |
| Alerts | `alerts.py` | Pure state machine: confirms state changes, raises alerts, handles restarts and gaps. |
| Interface maths | `ifstats.py` | Pure functions: IF-MIB table parsing and counter-to-rate maths (first sample, rollover, reset, gap, absent interfaces). |
| Network quality | `quality.py` | Pure functions over stored checks: mean latency, jitter, packet loss, grading and the bucketed series for the charts. Reads existing rows; stores nothing. |
| Wi-Fi | `wifi.py`, `wifi_windows.py`, `wifi_wlanapi.py`, `wifi_poller.py` | Data model and validation, SSID privacy, `netsh` parsing, the simulated source, low-signal warning and history maths; the Windows source, which runs the WLAN API helper or `netsh` as a separate, time-limited process; the native `ctypes` helper itself; and a polling loop that is separate from the ICMP collector. |
| QoS | `qos.py`, `qos_adapters.py`, `qos_sim.py`, `qos_poller.py` | Pure rate maths for device-reported QoS counters (rollover, reset, restart, discontinuity, gaps); the explicit adapter registry with the DIFFSERV-MIB adapter; the deterministic simulated client; and a polling loop that is separate from every other collector. The real SNMPv3 client lives in `snmp_pysnmp.py`. |
| SNMP | `snmp.py`, `snmp_pysnmp.py`, `snmp_poller.py` | `SnmpClient` interface, the deterministic simulated client, the real SNMPv3 client (optional dependency) and a polling loop that is separate from the ICMP collector. |
| Storage | `storage.py` | SQLite with plain SQL: one shared connection, a lock, WAL mode. Windowed and downsampled history queries. |
| API and dashboard | `api.py`, `templates/dashboard.html` | Read-only JSON endpoints and a single-page dashboard that polls them. |

Design decisions worth knowing:

- **Probe interface.** One protocol separates *measuring* from everything else. That is what
  makes the simulator, the real prober and deterministic tests possible.
- **System `ping`, not raw sockets.** Raw ICMP needs administrator/root. The OS `ping` is already
  privileged on Windows, macOS and Linux, so it works for a normal user with no extra
  dependency. The cost is parsing its text output, which is why only Linux output is verified.
- **A probe error is not an outage.** If `ping` is missing, a hostname doesn't resolve or a probe
  times out, nothing is recorded as DOWN. The device becomes `unknown` or `stale` instead.
- **Confirmation before alerting.** One check is noisy (one lost packet in three marks it
  `degraded`). In the simulated demo, naive change-detection gives about 110 state changes per
  20 minutes against about 7 confirmed alerts (measured over 8 simulator seeds).
- **No invented history.** After a restart or a long gap the alert state is re-baselined
  silently, so a change that happened while the app was off never produces a fake alert.
- **Gaps are computed on the server,** so "no data" is testable in Python and the browser never
  has to guess.

The monitoring app never changes while it runs. When settings are saved, `runtime.py` checks the
new inventory, stops the old app and starts a new one in its place. If the new one cannot start, the
old file and the old app come back.

Status rules: three pings per check; `down` if none reply, `degraded` at 20% loss or more or an
average of 150 ms or more, otherwise `up`. A device is `stale` when its newest check is older
than 3 poll intervals plus the 10 s probe timeout.

## Project layout

```
config/            devices.sim.yaml, devices.real.example.yaml
docs/              DEMO.md walkthrough and screenshots
src/netmonlt/
  __main__.py      CLI entry point
  webapp.py        outer web app: first-run setup and settings, passes the rest to the monitor
  runtime.py       runs the monitor and swaps in a new one when settings change
  settings.py      the settings form: field-by-field checks, form to inventory and back
  config_file.py   safe rewriting of the YAML file (backup, atomic swap, hand-edit detection)
  security.py      for every request: headers, body limit, rate limit, read-only mode
  accounts.py      optional accounts: Argon2id passwords, roles, sessions
  login.py         the gate every request passes, signing in, managing accounts
  access.py        who may change something: this computer, same site, with the page's token
  paths.py         the per-user data folder, and the system's own tools
  desktop.py       the desktop app: free port, browser, tray icon, pause
  desktop_icon.py  the icon, drawn in code
  only_copy.py     one running copy per data folder
  notify.py        opt-in messages: queue, retries, limits, wording
  webhook.py       one HTTPS post, with protection against being sent elsewhere (SSRF)
  neighbours.py    opt-in new-device alerts from this computer's own ARP table
  secret_store.py  secrets from the environment or the system's protected store
  inventory.py     YAML loading and validation
  collector.py     polling loop
  alerts.py        alert state machine
  incidents.py     incident lifecycle, correlation, input cleaning and write-up (pure functions)
  incident_engine.py  background task that builds incidents from the alert log
  quality.py       latency, jitter, packet-loss maths and grading (pure functions)
  qos.py           QoS counter maths: rates, rollover, reset, discontinuity (pure functions)
  qos_adapters.py  the explicit QoS adapter registry and the DIFFSERV-MIB adapter
  qos_sim.py       deterministic simulated QoS telemetry
  qos_poller.py    QoS polling loop, separate from every other collector
  wifi.py          Wi-Fi data model, SSID privacy, netsh parsing, simulated source, warnings
  wifi_windows.py  Windows source: runs the helper or netsh as a time-limited process
  wifi_wlanapi.py  native WLAN API helper (ctypes), run as a child process
  wifi_poller.py   Wi-Fi polling loop, separate from the ICMP collector
  ifstats.py       interface counter maths and IF-MIB table parsing
  snmp.py          SNMP client interface, credentials, simulated client
  snmp_pysnmp.py   real SNMPv3 client (optional dependency)
  snmp_poller.py   SNMP polling loop, separate from the ICMP collector
  storage.py       SQLite queries
  api.py           FastAPI app
  domain.py        shared types and status rules
  probes/          base.py, simulated.py, icmp.py
  templates/       dashboard.html (inline JS and SVG), setup.html, settings.html
  static/          CSS and JavaScript of the setup and settings pages
  demo_devices.yaml  the demo inventory (a copy of config/devices.sim.yaml)
packaging/         PyInstaller recipe for the Windows app, and a check of the built program
tests/             pytest suite
```

Built with Python 3.11+, FastAPI and uvicorn, the standard-library `sqlite3`, PyYAML and Jinja2;
real SNMPv3 uses the optional `pysnmp` and `cryptography`; tests with pytest; lint with ruff. No
JavaScript framework or build step.
