# Limitations and next steps

[Back to the README](../README.md) · [All documentation](README.md)

## Limitations

- **Wi-Fi:** Windows only for now (Linux and macOS report "unsupported"), and only this
  computer's own adapter: one adapter is reported (a connected one if there is one). RSSI depends
  on the driver; many will not report it. `netsh` needs English Windows. Signal quality is a
  vendor-defined percentage, so values are not comparable between adapters, and link rate is
  negotiated, not throughput. No roaming, access-point or band analysis, no rate history chart,
  and the low-signal warning is not an alert. Observations are kept for 7 days by default.
- **QoS telemetry:** only the standard DIFFSERV-MIB adapter exists, and **it has not been
  verified on any real device** (few devices implement it). Vendor MIBs such as Cisco's
  CBQoS are the usual real-world source but are deliberately not supported until their OIDs can
  be verified. Elements are labelled by index, not by class name, and traffic and drops are
  separate rows, so there is no drop % for DIFFSERV-MIB. It shows what one device counted, not
  that QoS is enforced or effective, and it cannot show DSCP markings. At most 64 elements per
  device; polling at least every 10 s in real mode.
- **Network quality:** jitter is calculated from each check's average of 3 pings (stored data
  only), so it is smoother than per-packet jitter and is neither RFC 3550 jitter nor one-way
  delay. Loss resolution depends on the probes in the window (3 per check). ICMP can be
  rate-limited or treated differently from real traffic, so grades describe how ping behaves,
  not application experience or QoS policy. Default thresholds are generic heuristics. Quality is
  not used for alerts, and each request reads the window's checks (about 120,000 rows for 7 days
  at 5 s), which is fine for a lab but not for a large estate.
- **Scope:** ICMP reachability and latency, plus SNMPv3 interface counters. No CPU, memory,
  traps, SNMPv1/v2c or other MIBs, and interface figures are the latest values only (no history
  or charts, and no alerts on them yet).
- **Data:** history and alerts are never pruned (fine for a demo, not for long-running use).
- **Security:** no authentication or HTTPS; incident changes are restricted to the local machine
  (see [INCIDENTS.md](INCIDENTS.md)). In real mode the page lists your device addresses, so keep the
  default `127.0.0.1` binding.
- **Alerts:** shown and logged only; no notifications. The number of pings per check (3) and
  of agreeing checks before an alert (3) are fixed; the loss and latency limits can be changed.
- **Settings page:** SNMP, QoS and simulation profiles are kept but can only be edited in the
  file. Rewriting a hand-written file loses its comments (a backup is kept). History is stored by
  device name, so renaming a device starts a new history.
- **Simulation auto-documentation and auto-resolution** are fictional by design: they demonstrate
  the workflow and are never a substitute for a person's investigation. They cannot be enabled for
  real monitoring. An incident acknowledged before this feature has no documentation until you
  press **Generate example documentation**.
- **Incidents:** only ICMP up/down/degraded alerts create incidents (SNMP, Wi-Fi and QoS do not).
  Alerts from before you upgraded become incidents only if you import them, and an imported
  incident is reconstructed afterwards, so its timeline cannot show who looked at it at the time.
  Imported incidents are not joined to live ones, even within the window. There are no user accounts: the
  "actor" is a self-declared label and anyone using the local machine's browser can act. Changes
  are local-only by design, so a remote team cannot acknowledge from their own machines. Evidence
  is counted from stored checks, so it is only as complete as those (a check that could not run is
  not counted). Incidents are never deleted or pruned. This has been tested with automated
  tests and a browser against the simulator, **not** against real devices or a real outage.
- **Scale:** one `ping` process per device per check, at most 64 at once. It is meant for a home
  or lab network, not thousands of devices.
- **Charts:** no zoom, pan or export; alerts aren't marked on the chart; axis times use the
  browser's time zone; the vertical scale starts at 0, so one spike flattens the rest.
- **Platforms:** see the verification table in [TESTING.md](TESTING.md) for what is and isn't proven on Windows and
  macOS.

## What I would build next

1. Interface history charts and alerts on interface status or error rates.
2. Alert notifications (for example a webhook), and incidents from SNMP, Wi-Fi and QoS signals.
3. Data retention, and authentication before any non-localhost use.
