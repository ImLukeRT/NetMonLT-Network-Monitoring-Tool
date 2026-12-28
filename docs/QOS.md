# QoS telemetry (opt-in, read-only SNMP)

[Back to the README](../README.md) · [All documentation](README.md)

This shows what a **device itself counts** for its own QoS policy: packets, bytes and drops per
traffic class, count action or queue dropper. It is opt-in per device, read-only, reuses the
SNMPv3 settings that interface polling already uses, and only ever reads counters from a
**documented adapter** you name. A device that does not expose such counters is shown as "no QoS
telemetry", never with made-up numbers.

## Four different things (and which one this is)

| What | Where it comes from | What it can tell you | In NetMonLT |
|---|---|---|---|
| **QoS queue / class / drop counters** | The device, through a QoS MIB | How much traffic a class or queue handled, and what a queue dropped | **This section** (needs device support) |
| **Generic interface discards and errors** | IF-MIB, every SNMP device | Something was dropped on a port, but not which class or queue | Interface panel (SNMP) |
| **DSCP markings observed in traffic** | Packet capture or flow export (NetFlow/IPFIX) | Which DSCP values are actually on the wire | **Not available.** NetMonLT never captures or inspects packets and never infers DSCP from anything |
| **ICMP latency, jitter, loss** | NetMonLT's own pings | How ping behaved end to end | Network quality grades |

## What QoS telemetry proves, and what it does not

Counters show what **one device counted** for one policy element. They do **not** prove that QoS
is enforced, correctly configured or effective, that traffic is marked or treated as intended
elsewhere on the path, or that an application's experience improved. A class with traffic and no
drops does not mean a policy is working; a class with drops does not mean it is misconfigured.
Nothing here is shown as "verified QoS".

## Feasibility: which MIBs can expose real QoS counters

| Source | Kind | What it can expose | NetMonLT |
|---|---|---|---|
| **DIFFSERV-MIB** (RFC 3289, IETF standards track) | Standard | Count-action packet/octet counters and algorithmic-dropper drop counters (all Counter64) | **Supported** (`diffserv-mib`). Rarely implemented, so many devices will not offer it. **Not verified on any real device.** |
| **IF-MIB** | Standard | Interface errors and discards only | Used by the interface panel, not QoS |
| Vendor MIBs, for example Cisco's CISCO-CLASS-BASED-QOS-MIB, Juniper's COS MIB and MikroTik's queue tables | Vendor-specific | Per-class and per-queue counters, usually the practical source on real equipment | **Not supported yet.** Their OIDs could not be verified from a trustworthy copy of each MIB here, and NetMonLT does not guess OIDs. Adding one means adding one adapter (below) |
| Consumer routers (typical ISP or home models) | n/a | Most expose no QoS counters over SNMP, and many have no SNMP at all | **Do not assume yours does.** Check with the read-only command below first |

The DIFFSERV-MIB OIDs used were read from the compiled MIB module, not typed from memory, and a
test pins them. The vendor names above are from general knowledge and are listed only to explain
what is deferred.

## Supported adapters

| Adapter | Source | Reads (all read-only) | Needs |
|---|---|---|---|
| `diffserv-mib` | DIFFSERV-MIB, RFC 3289 | `diffServCountActTable` (octets, packets), `diffServAlgDropTable` (deterministic and random drop octets/packets, type, monitored queue), `diffServActionTable` (interface of a count action), IF-MIB `ifName` and `ifCounterDiscontinuityTime` | A device that implements DIFFSERV-MIB (1.3.6.1.2.1.97) with count actions or droppers configured, and lets your SNMPv3 user read it |

An adapter is a small, explicit description in `qos_adapters.py`: which columns to read (with
their OIDs) and a pure function that turns them into rows. There is no discovery and no
guessing; a device uses an adapter only if the inventory names it, and an unsupported adapter
name is rejected when the inventory loads.

The MIB gives elements no names, so rows are labelled by index: **Count action 3** (with its
interface when exactly one action points at it) and **Dropper 2** (with its type and the queue
it monitors). Count actions count traffic; droppers count only drops, so **drop % is not shown
for them** (it appears only where one element counts both its traffic and its drops, as in the
simulation).

## Rates, rollover and discontinuities

A rate needs two consecutive valid samples. The shown figures are packets/s, throughput
(bits/s, from octets) and drops/s over the interval between two polls. The rules, all unit-tested:

- the **first sample** has no rate;
- a counter that goes down is a **rollover** if it was near the top of its width (32 or 64 bit,
  per row) and the rate is calculated across the wrap, otherwise a **reset**: no rate;
- if `sysUpTime` goes backwards the **device restarted**: no rate for any element;
- if the device reports a counter **discontinuity** (`ifCounterDiscontinuityTime` of a count
  action's interface changed) the sample has no rate;
- a long gap or a clock step gives no rate; an element that stops being reported is marked absent;
- one bad counter voids that whole sample for that element. A missing value is a dash with the
  reason on hover, **never zero**.

## Simulated demo (deterministic, labelled SIMULATED)

`config/devices.sim.yaml` gives `edge-firewall` a simulated QoS policy: five classes share a
100 Mbit/s link, Voice has strict priority, and the rest share what is left by weight. It is
scripted, not read from any device, and everything is labelled simulated.

| Time | What happens |
|---|---|
| 0 to 60 s | Normal: every class is carried, no drops |
| 60 to 115 s | **Congestion.** Business and Best effort surge. Voice, Video and Scavenger stay clean; Best effort drops about half its traffic and Business a little: **queue-specific drops** |
| 75 s | Best effort's 32-bit counters **roll over**; its rate stays continuous |
| 115 s | Congestion ends, drops stop |
| 130 s | The device "restarts": every counter and the uptime reset, one sample has no rate, then rates resume |

## Real devices: set up in your private inventory

Your private inventory (for example `config/devices.real.yaml`, which is git-ignored) is
separate from the tracked example. To add QoS to a device that **already** has SNMPv3 working,
add a `qos` block under it. Nothing else changes, and no new credentials are needed:

```yaml
  - name: edge-router
    address: 192.168.1.1
    type: router
    authorized: true
    snmp:                      # your existing SNMPv3 settings stay exactly as they are
      enabled: true
      credentials_env: NETMONLT_SNMP_EDGE_ROUTER
    qos:                       # NEW, optional, off unless enabled
      enabled: true
      adapter: diffserv-mib
```

and optionally, at the top level of the file:

```yaml
qos_poll_interval_s: 30        # minimum 10 in real mode
qos_retention_hours: 24        # history kept, 1 to 168
```

Then `uv sync --extra snmp` if you have not already, set the same environment variables as for
SNMP, and run as usual. **Check support first, read-only, before enabling:**

```
snmpwalk -v3 -u USER -l authPriv -a SHA-256 -A "..." -x AES -X "..." DEVICE 1.3.6.1.2.1.97
```

If that returns nothing ("No Such Object"), the device does not implement DIFFSERV-MIB and
NetMonLT will report "no QoS telemetry". The tracked `config/devices.real.example.yaml` shows the
same settings as comments, disabled by default.

## Security and privacy

- **Read-only:** only GET and GETBULK walks of the adapter's own columns; the code has no SNMP
  write, no packet capture, no traffic injection, no scanning or discovery.
- **Credentials** are the existing SNMPv3 environment variables: never in YAML, the API, the
  log or the database (tests search for them). Errors show a fixed category, never library text.
- **Opt-in per device**, only for `authorized: true` single-host targets, and only an adapter that
  NetMonLT supports. The API never returns raw counters, addresses or credentials.
- **Isolation:** QoS polling is its own task with its own 30 s timeout, so a slow or failing
  device cannot delay ICMP, interface polling, Wi-Fi monitoring or alerts (tested with a hung
  client). History is bounded: derived rates only, `qos_retention_hours` (default 24) and a hard
  cap of 500,000 rows; raw counters are kept only for the latest poll of each element.

## Troubleshooting

| You see | Meaning and what to try |
|---|---|
| **no QoS telemetry** (`unsupported`) | The device answered but returned no DIFFSERV-MIB counters: it does not implement the MIB, or no policy with counters exists. Check with the `snmpwalk` above. This is normal for most home routers |
| **auth failure** | Wrong user, authentication key or protocol. Compare with the interface panel: if that works, QoS does too |
| **timeout** | Unreachable, a firewall blocks SNMP, or a wrong **privacy** key (devices answer a bad privacy key with silence) |
| **config** | The optional SNMP dependencies are missing, or settings are unusable |
| **stale** | No successful poll for 3 intervals plus 30 s; the last good values are dimmed, not zeroed |
| A dash with a tooltip | No valid rate yet: first poll, reset, restart or gap. It resolves on the next two good polls |
| Rows missing | An element that stops being reported is greyed as "last seen"; at most 64 elements per device are shown |
