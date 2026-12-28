# Testing

[Back to the README](../README.md) · [All documentation](README.md)

```powershell
uv run pytest -q
uv run ruff check .
```

The suite never touches a network, runs a real `ping` or needs an SNMP device. What it covers:

- **Alerts:** transitions, repeated polling, recovery, restarts, persistence, schema upgrade.
- **ICMP:** the prober and its safety rules, with a fake command runner and recorded or constructed
  `ping` output.
- **Core:** inventory validation, the collector's error handling, storage, history and
  downsampling queries, the API and the command line.
- **SNMP:** counter and rate maths (rollover, reset, restart, gaps, unsupported counters, absent
  interfaces), table parsing, the simulated client, configuration and credential rules, counters
  above signed 64-bit, failure handling, isolation from ICMP, and the real client's logic with its
  pysnmp calls replaced by fakes.
- **Network quality:** latency, jitter and loss maths (consecutive pairs, down checks, gaps,
  weighting, a reference implementation on random data), grading, the Unknown cases, the series
  buckets and the demo's deterministic grades.
- **Wi-Fi:** reading validation (out-of-range values become unavailable, signal is never turned
  into dBm), SSID privacy, the `netsh` parser, the native structure layouts with synthetic buffers,
  the helper process and its timeout, fallback rules, retention, warnings and isolation.
- **QoS:** counter maths, the adapter registry with every OID pinned to the verified MIB,
  DIFFSERV-MIB parsing (nothing fabricated for unsupported devices), the simulated policy,
  retention, the poller and the real client with its pysnmp calls faked.
- **Incidents:** lifecycle labels, correlation boundaries, restarts without duplicates, database
  upgrades, append-only triggers, every valid and invalid transition, SQL metacharacters, the
  write-protection model, hostile notes, and that monitoring data is untouched.
- **Historical import:** the planner, repeated, interrupted, restarted and concurrent imports,
  untouched existing records, skip records and the "recovery unknown" confirmation.
- **Alert views:** filtering, limits, offsets and totals in SQL, and no alert ever changing.
- **Simulation auto-documentation and auto-resolution:** deterministic text with no claims of
  repairs, idempotence, every blocker, and strict real-mode isolation at every layer.
- **Dashboard:** static checks of the page and its script, plus Chromium tests of the view tabs and
  the documentation workflow (skipped where Node.js, Playwright or Chromium is missing, as in CI).
- **Settings:** field-by-field errors, every unsafe address, hand-edited and changed files, backups,
  a failed write, a new monitor that will not start, and who may change what. A Chromium test sets
  the program up from nothing, makes mistakes and fixes them.
- **Desktop app:** busy ports, one copy at a time, pausing, the tray menu (with a stand-in for the
  tray library), start-up problems, and secrets never appearing in files, logs or answers.
- **Public demo:** every write the program has is tried with the real token and refused, at each layer
  separately; it cannot be combined with real monitoring; headers, body limits and rate limits.
- **Messages:** refused addresses, private and disguised IPs, name look-ups that change, redirects, slow
  services, retries, limits, restarts, and the address never being stored or shown. No test contacts a
  service.
- **New devices:** `arp` output from Windows (two languages), Linux and macOS, masking, learning, and a
  check that the code has no means to send anything.
- **Accounts:** who is let in with and without accounts, every write tried as a viewer, forged requests, planted
  and copied sessions, guessing, roles changing mid-session, odd paths, and the refusal to start open.
- **Documentation:** links resolve, and the test count in the README matches the suite.

**What has and hasn't been verified**

| Claim | Evidence |
|---|---|
| Setup commands | Run from a fresh clone on Linux with Python 3.13 and 3.11; the pip-only install in a fresh virtual environment. |
| Demo timeline | Observed on real runs of the app (outage at 30 s, alerts at about 40 s and 70 s, a one-minute stop shown as NO DATA). |
| Tests and lint | Pass on Ubuntu and Windows in CI, and locally on Python 3.13 and 3.11. |
| Real ICMP | Run against the real `ping` on Linux (iputils), loopback only. |
| Real SNMPv3 | Run end to end (authPriv, SHA-256 and AES-128) against a **net-snmp agent on loopback on Linux**, including wrong key, wrong user and wrong privacy key, and a search of the log, API and database for the passphrases. **Not tested against real network hardware, other SNMP agents, other protocol combinations, or on Windows or macOS.** |
| Windows and macOS `ping` parsing | Tested only against sample output built from each tool's documented format; **not run on real Windows or macOS.** |
| Network quality | Grades observed on real runs of the simulated demo (see [NETWORK_QUALITY.md](NETWORK_QUALITY.md)) and on real ICMP against loopback on Linux (sub-millisecond latency, 0 loss). The Unknown, stale, sparse-history, no-reply, no-jitter-pairs and API-error displays were checked in Chromium by serving the real API's responses for each scenario to the page. **Not measured on real WAN or wireless links, and the grading thresholds are untuned heuristics.** |
| QoS telemetry (real client) | **No real QoS-capable device was available.** The real client was run end to end over genuine SNMPv3 (authPriv, SHA-256 and AES-128) against a **net-snmp agent on loopback on Linux that serves synthetic DIFFSERV-MIB data from a script I wrote**: this verified the walks, Counter64 and OID values, `ifName` and `ifCounterDiscontinuityTime` lookups, rates from two real polls, `unsupported` for an agent without the MIB, wrong keys giving `auth_failure` or `timeout`, and no passphrase in the output or database. It does **not** show that any real device implements DIFFSERV-MIB or reports meaningful values. |
| QoS telemetry (simulated, dashboard) | Checked in headless Chromium: the live scripted timeline (congestion, rollover, restart), and the unsupported, stale, timeout, auth-failure, error, pending, absent-element, gap, API-error and mobile states using the real API's responses. |
| Wi-Fi (Windows backends) | **Not run on real Windows or Wi-Fi hardware by the author.** The `netsh` parser is tested against sample output built from the documented English format. The WLAN API structure sizes and offsets are checked against values worked out from the Windows headers, not against the DLL, and the decoding against synthetic buffers. The helper-process plumbing (JSON, timeouts, killing a hung child, validation) is exercised for real on Linux, where it correctly reports "unsupported". The Windows CI build runs the helper inside the packaged program, where the real `wlanapi.dll` answered that Wi-Fi was unavailable (the runner has no adapter). |
| Wi-Fi (simulated, dashboard) | Checked in headless Chromium: the scripted dip, warning and disconnection, and each unavailable state (Ethernet-only, unsupported OS, timeout, stale, API error) using the real API's responses. |
| Dashboard | Checked by hand in headless Chromium (desktop, 375 and 390 px wide, dark mode). **Not tested in Firefox, Safari or Edge;** the one-second "ago" labels have Node.js tests, the rest of the JavaScript has none. |
| Incident management | Checked in headless Chromium against the live simulated demo (outage, incident opened, auto-recovered, acknowledge, note, write-up, resolve, History, reopen, copy, restart persistence, a recurrence grouped after a restart) and against seeded states (flapping, filters, recurrence after closure), at desktop and 390 px width and in dark mode, plus a hostile note that executed nothing. The local-only rule was checked with a real non-loopback connection to the container's own address (read-only page, 403 on changes). The historical import and the alert views were checked in Chromium against a seeded pre-upgrade database (preview, import, a flapping group, a fault with no recovery, a stray recovery, resolving a "recovery unknown" incident, resolve and reopen moving alerts between the views, Show more, a restart, a real-mode database with the action not opted in, and a 390 px layout). **Not verified on real devices or a real outage, on Windows, or in Firefox, Safari or Edge.** |
| Public demo image | Built and run on Linux as an unprivileged user with a read-only disk, no capabilities and **no network**: the dashboard worked and writes were refused. **Not deployed anywhere.** |
| Windows app | Built by GitHub Actions on Windows Server, where the built program was started, set up, measured the demo devices, handed over from a second copy and ran its Wi-Fi helper (which called the real `wlanapi.dll` and reported that no Wi-Fi was available). **The tray icon, Credential Manager and the double-click experience have not been checked on a real Windows desktop.** |
| HTTPS in front | The Caddy and nginx advice in [ACCOUNTS.md](ACCOUNTS.md) has not been tried with a real server and certificate. HTTPS behaviour is tested by telling the app the request was HTTPS. |
| Discord and webhook messages | **Never sent to a real service.** Tested only against stand-ins. Use **Send a test message** on the settings page to check yours. |
| New-device alerts | Real ARP tables have not been read on a home network, on any system. The formats are from the documented output of each. |
| PowerShell commands | Not run on Windows by the author. |
