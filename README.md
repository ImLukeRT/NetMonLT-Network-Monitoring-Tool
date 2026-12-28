# NetMonLT

[![CI](https://github.com/ImLukeRT/NetMonLT-Network-Monitoring-Tool/actions/workflows/ci.yml/badge.svg)](https://github.com/ImLukeRT/NetMonLT-Network-Monitoring-Tool/actions/workflows/ci.yml)

**A small network monitor that tells you when something on your network stops answering, and is
honest about what it does not know.** It checks the devices you list, keeps a history, raises an
alert when one goes down or comes back, and lets you record what you did about it. It starts with
simulated devices, so you can try all of it with no hardware and no network access.

![NetMonLT dashboard during a simulated outage: the access-switch is DOWN, with its latency history and alert log](docs/images/dashboard-overview.png)

*Simulated data. Red is an outage; hatched is a time when nothing was measured, which is not the
same thing.*

NetMonLT is a portfolio project for a cyber security placement. It is written in Python (FastAPI
and SQLite) with a plain HTML, JavaScript and SVG dashboard: no framework and no CDN.

## Quick start

**On Windows, without a terminal:** download `NetMonLT.exe` from
[Releases](https://github.com/ImLukeRT/NetMonLT-Network-Monitoring-Tool/releases) and double-click
it (from version 2.0.0). Your browser opens with a setup page. [WINDOWS_APP.md](docs/WINDOWS_APP.md) explains the
Windows warning you will see and how to check the file.

**From the source code:**

You need Python 3.11 or newer and [uv](https://docs.astral.sh/uv/) (on Windows:
`winget install astral-sh.uv`).

```powershell
git clone https://github.com/ImLukeRT/NetMonLT-Network-Monitoring-Tool.git
cd NetMonLT-Network-Monitoring-Tool
uv sync
uv run netmonlt
```

Open <http://127.0.0.1:8000>. The simulated `access-switch` fails after 30 seconds (its alert
appears at about 40 s) and recovers at 60 s. [docs/DEMO.md](docs/DEMO.md) is a guided tour.

**To monitor your own devices**, run `uv run netmonlt --app`. It opens a setup page in your browser
where you add devices you own or have permission to monitor. [SETUP.md](docs/SETUP.md) has the
details. If you prefer a file, copy `config/devices.real.example.yaml` to
`config/devices.real.yaml` (git ignores that one), edit it, and run
`uv run netmonlt --inventory config/devices.real.yaml`.

**Without uv:** create and activate a virtual environment, then `pip install -e .` and run
`netmonlt`. Options: `--app`, `--settings`, `--inventory PATH`, `--db PATH`, `--host ADDR`,
`--port N`.

**If something goes wrong**

- *Inventory file not found:* run it from the project folder, or pass `--inventory`.
- *Address already in use:* another copy is running. Close it or add `--port 8001`.
- *"No measurements yet":* wait one polling interval (5 seconds in the demo).

## Key features

- **Set up in the browser.** Add devices and change settings on a page that explains mistakes beside
  the field. The settings stay in a plain YAML file you can also edit by hand.
- **Alerts you can trust.** A change is only reported after three checks in a row agree, so one
  lost packet does not raise an alarm.
- **Honest history.** Down, "nothing was measured" and a real 0 ms reply are three different
  things on the charts, and missing data is never counted as zero.
- **Network quality.** Latency, jitter and packet loss, graded with thresholds you can change.
- **Incidents.** Related alerts become one incident you can acknowledge, investigate, resolve with
  a written summary and reopen. The evidence and audit trail are append-only.
- **SNMPv3 interface traffic and QoS counters,** and **this computer's own Wi-Fi signal** on
  Windows. All off by default and all read-only.
- **Simulated by default.** Every feature has a scripted, clearly labelled simulation.

| Topic | Document |
|---|---|
| Guided demo | [DEMO.md](docs/DEMO.md) |
| Setting it up in the browser | [SETUP.md](docs/SETUP.md) |
| Messages and new devices | [ALERTS.md](docs/ALERTS.md) |
| Accounts, and use from other computers | [ACCOUNTS.md](docs/ACCOUNTS.md) |
| The Windows app | [WINDOWS_APP.md](docs/WINDOWS_APP.md) |
| A public, read-only demo | [DEPLOY.md](docs/DEPLOY.md) |
| How it works and where the code is | [ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Reachability, alerts and the latency chart | [MONITORING.md](docs/MONITORING.md) |
| Incidents and write-ups | [INCIDENTS.md](docs/INCIDENTS.md) |
| Quality grades and their formulas | [NETWORK_QUALITY.md](docs/NETWORK_QUALITY.md) |
| SNMP, QoS and Wi-Fi | [SNMP.md](docs/SNMP.md), [QOS.md](docs/QOS.md), [WIFI.md](docs/WIFI.md) |
| Every setting, and the JSON API | [CONFIGURATION.md](docs/CONFIGURATION.md), [API.md](docs/API.md) |
| How it all works, in plain English | [LEARN.md](docs/LEARN.md) |
| What was tested, and how | [TESTING.md](docs/TESTING.md) |

## Security

- **It never scans or discovers.** Only single hosts you list are checked, and in real mode each
  one must be marked `authorized: true`. Ranges, wildcards, multicast and broadcast are refused.
- **Real monitoring is opt-in.** The default inventory is simulated and touches no network.
- **It answers this computer only** until you add an [account](docs/ACCOUNTS.md), and refuses to start
  on an open address without one. Accounts have viewer and operator roles, Argon2id passwords and
  CSRF protection. Changes always need a token that other websites cannot read.
- **Secrets stay out of files.** SNMPv3 credentials come from environment variables or Windows
  Credential Manager and are never written to a file, the database, the log or an API response.
  SNMPv1/v2c, MD5 and DES are not supported.
- **Untrusted text stays text.** Notes and device data are length-limited, stored with
  parameterised SQL and drawn without HTML.

[THREAT_MODEL.md](docs/THREAT_MODEL.md) says what could still go wrong, and
[SECURITY.md](SECURITY.md) how to report a problem.

Only monitor equipment you own or have permission to monitor. `authorized: true` is your
statement that you do; the program cannot check it.

## Limitations

- There is no built-in HTTPS, so use from other computers needs a web server in front.
- It has been tested against simulators, loopback `ping` and a software SNMP agent. It has **not**
  been tested against real switches, routers or a real outage.
- Wi-Fi monitoring is Windows only. History and alerts are never pruned.
- It is meant for a home or lab network, not thousands of devices.

The full list is in [LIMITATIONS.md](docs/LIMITATIONS.md).

## Tests

```powershell
uv run ruff check .
uv run pytest -q
```

2006 automated tests run with lint on Ubuntu and Windows in CI. They never touch a network. The
browser tests need Node.js, Playwright and Chromium, and are skipped where those are missing.

## AI-assisted development

I built this with Claude Code, Anthropic's AI coding assistant, and most of the code, tests and
documentation was written by it from my instructions. I decided what to build, set the safety
rules (no scanning, simulated by default, never invent results), approved each stage before it was
committed, and ran it on my own Windows PC. That is how a broken dashboard tab was found: I traced
the failing request in the browser's developer tools, and a regression test now covers it.

The project's rule is that a claim needs evidence. [TESTING.md](docs/TESTING.md) lists what was
checked and how, and says plainly what was not.
