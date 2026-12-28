# Wi-Fi signal monitoring (opt-in, local only, Windows first)

[Back to the README](../README.md) · [All documentation](README.md)

This watches the Wi-Fi link of **the computer running NetMonLT**, which is useful for explaining
"the network felt slow" (a weak signal, a roam, a drop) next to the ICMP and SNMP data. It is a
home or lab feature, not a wireless survey tool, and it needs no enterprise equipment.

**What it will never do:** scan for nearby networks, record anyone else's SSID, connect to or
leave a network, or collect the access point's MAC address (BSSID), the saved profile name or any
key. The dashboard panel and the config say so, and the tests check it. It is **off unless the
inventory says `wifi: {enabled: true}`.**

## What is real, estimated, unavailable or simulated

Every figure in the panel and API is exactly one of: **reported** (read from the operating
system), **simulated** (from the built-in simulator, shown with a SIMULATED badge) or
**unavailable** (shown as a dash, never as zero). **Nothing is estimated.**

| Figure | From the Windows WLAN API (preferred) | From `netsh wlan` (fallback) | Simulated |
|---|---|---|---|
| Connection state | Reported: the adapter's state | Reported (English labels only) | Simulated |
| SSID | Reported, then masked or hidden per `ssid_privacy` before it is stored | Same | Simulated name |
| Signal quality % | Reported: Windows' 0 to 100 "signal quality" | Reported | Simulated |
| **RSSI (dBm)** | Reported **only if the driver answers the RSSI query**; otherwise unavailable | Reported only if the output has an `Rssi` line; otherwise unavailable | Simulated, labelled as such |
| Link rates | Reported: negotiated receive and transmit rate (not throughput) | Reported | Simulated |
| Radio type | Reported: the PHY type, shown as 802.11n, ac, ax and so on | Reported | Simulated |
| Channel | Reported if the adapter provides it, else unavailable | Reported | Simulated |
| Anything while not connected | Unavailable (there is no link to measure) | Unavailable | Unavailable |
| Ethernet-only PC, no adapter, stopped service, other OS | No reading: the panel says why (`no_adapter`, `unavailable`, `unsupported_os`) | Same | Not applicable |

**Signal quality is not dBm.** Windows reports a 0 to 100 "signal quality" whose scale is
vendor-defined. Microsoft documents an approximate relationship to RSSI, but it varies between
drivers, so **NetMonLT never converts the percentage into dBm**. If a real RSSI is available it is
shown in its own row with its source (for example "Windows WLAN API (driver-reported)"); if not,
the row shows a dash and says it is not available.

## Why the native API, and what `netsh` is for

`netsh wlan show interfaces` prints text whose labels are translated into the Windows display
language, so it can only be parsed reliably on English Windows; on another language it reports
`parse_error` rather than guess. The WLAN API (`wlanapi.dll`, read through `ctypes`) returns
structured values with no dependence on the language, so it is the default. `backend: auto` uses
the native API and falls back to `netsh` only if the native helper itself fails. `wlanapi` or
`netsh` can be forced.

## How it stays safe

- **Separate processes.** Each query runs as a short-lived child process with a hard timeout
  (`python -m netmonlt.wifi_wlanapi`, or `netsh wlan show interfaces`): no shell, no console
  window, output size capped, JSON validated. A hang or crash in native Windows code can only
  end that child.
- **Separate task.** A Wi-Fi poller has its own loop, timeout and error handling, like the SNMP
  poller. A slow, hung or missing adapter cannot delay ICMP checks, SNMP polling, alerts or the
  latency charts (the tests run an app with a hung Wi-Fi source to prove it).
- **Only read-only queries** on interfaces that already exist: no scanning functions are called.
- **Privacy.** `ssid_privacy: masked` (default) keeps the first character and hides the rest
  (`H*******`), `full` shows it, `hidden` removes it. The reduction happens **before** the value
  reaches the database, and the API applies the current setting again. The SSID is never written
  to the log.
- **Bounded storage.** One status row and one row per successful look, deleted after
  `retention_days` (default 7) with a hard cap of 200,000 rows. New tables are created only if
  missing, so existing databases upgrade in place.

## Turning it on

Simulated demo: already on in `config/devices.sim.yaml`. It shows a steady link, a dip to a weak
signal (the low-signal warning appears after 3 readings), a short disconnection, and a recovery.

Real Windows machine: copy `config/devices.real.example.yaml`, set `mode: real` as usual and add
the commented `wifi:` block from the file:

```yaml
wifi:
  enabled: true
  poll_interval_s: 10      # minimum 5
  backend: auto            # auto, wlanapi or netsh
  ssid_privacy: masked     # masked, full or hidden
  low_signal_pct: 40       # warn at or below this signal quality ...
  warn_after_polls: 3      # ... for this many readings in a row
  retention_days: 7
```

On an Ethernet-only PC, or anything that is not Windows, the panel appears and says exactly why
there is no data; nothing else is affected. With several adapters, a connected one is reported
(otherwise the first).

## The low-signal warning

A banner appears when the signal quality has been at or below `low_signal_pct` for
`warn_after_polls` consecutive readings. A disconnection, a gap in the data or stale data ends it:
it speaks only about a link that is connected and being observed. It is a dashboard warning, not
an alert in the alert log (alerts are for devices), and it is not sent anywhere.

## History chart

Signal quality over time with the minimum to maximum band, your low-signal limit as a dashed
line, a red zone where the adapter was observed but **not connected** (never drawn as 0 %), and a
hatched zone where nothing was observed. Windows from 15 minutes to 7 days, with its own buttons.
