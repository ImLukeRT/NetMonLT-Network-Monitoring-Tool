# Network quality

[Back to the README](../README.md) · [All documentation](README.md)

The **Network quality** section turns the ICMP checks already stored in SQLite into three figures
and a grade per device. Nothing is probed or stored for it: the collector and database are
unchanged, and the figures are calculated on request from the `checks` table.

| Figure | Calculation | Not counted |
|---|---|---|
| **Latency** | Mean round-trip time of the replies received in the window (each check's average weighted by its replies). | Checks with no reply have no latency; they are never treated as 0 ms. |
| **Jitter** | Mean absolute difference, in ms, between the average round-trip times of two **consecutive checks that both received replies**: `mean(abs(rtt[n] - rtt[n-1]))`. | A pair is not formed across a down check or a monitoring gap (more than 3 poll intervals plus 10 s). |
| **Packet loss** | `100 * (probes sent - replies received) / probes sent`, over the checks actually made (3 probes each). | Time with no checks (app stopped, probe errors) is a **gap**: neither loss nor success. |

**What jitter is not.** It is a simple latency-variation figure, not the RFC 3550 interarrival
jitter used for RTP media, and ICMP echo measures the round trip, so it says nothing about
one-way delay. Each check averages up to 3 pings before the difference is taken, which smooths
short bursts: it will read lower than a per-packet figure on the same link.

## Grades

Each figure is graded against upper bounds (inclusive): up to the `excellent` bound is
Excellent, up to `good` is Good, up to `fair` is Fair, above that Poor. A device's grade is the
**worst of its three figures**, and the dashboard shows which one limits it.

| Figure | Excellent | Good | Fair | Poor |
|---|---|---|---|---|
| Latency (ms) | up to 30 | up to 80 | up to 150 | above 150 |
| Jitter (ms) | up to 5 | up to 15 | up to 30 | above 30 |
| Loss (%) | up to 0.5 | up to 2 | up to 5 | above 5 |

**These are application-level heuristics, not a QoS standard.** They are reasonable starting
points for a general-purpose link; a voice circuit, a satellite link and a LAN deserve different
numbers. Change them in the inventory:

```yaml
quality:
  latency_ms: {excellent: 30, good: 80, fair: 150}   # give all three, in increasing order
  jitter_ms: {excellent: 5, good: 15, fair: 30}
  loss_pct: {excellent: 0.5, good: 2, fair: 5}       # percent, at most 100
  window_s: 900            # default period (60 to 604800); the dashboard can change it
  min_checks: 10           # fewer checks in the window: Unknown
  min_jitter_pairs: 3      # pairs of consecutive successful checks needed to grade jitter
  max_gap_fraction: 0.5    # more of the window than this unmeasured: Unknown
```

The block is optional and every key is optional; bad values stop startup with a message.

## When the grade is Unknown (or Poor because nothing replies)

A grade is only given when there is enough trustworthy data, and the reason is shown:

| Situation | Result |
|---|---|
| The device has never been checked, or has no checks in the window | Unknown |
| The newest check is older than the stale limit (3 poll intervals plus 10 s) | Unknown, "stale" |
| Fewer than `min_checks` checks in the window | Unknown, "insufficient samples" (figures are still shown) |
| More than `max_gap_fraction` of the window has no checks | Unknown, "sparse history" |
| Fewer than `min_jitter_pairs` pairs of consecutive successful checks | Unknown (loss and latency are still shown) |
| Checks were made but **no probe was answered** | Poor, "no replies": latency and jitter show a dash, never 0 |
| Part of the window was down | Those checks count as loss; latency and jitter use only the replies |

A device whose history is shorter than the window is not penalised for the time before its
first check.

## Charts

Under the table, **Jitter over time** (line) and **Packet loss over time** (bars) use the device
and window chosen in Latency history. Each point or bar covers a bucket of at least six poll
intervals, so it holds enough probes for a percentage to mean something. Missing data is never
drawn as a value: empty buckets are left out, no-data periods are hatched, jitter that cannot
be measured breaks the line, and "measured, no loss" is a thin green line, which differs from
"not measured". Dashed lines mark your Excellent, Good and Fair limits. Hover for the exact
values and probe counts.

## Network performance is not QoS enforcement

This feature observes how ICMP echo traffic performs. It does **not** verify that DSCP marking,
traffic shaping, queue management or any other QoS policy is configured or working: ICMP may
be treated differently from the traffic a policy targets, the probes carry no particular DSCP
value, and routers often rate-limit or deprioritise ICMP. A good grade means "ping looked
healthy", not "the voice class gets priority".

## In the simulated demo

After a minute or two of data (10 checks are needed), `config/devices.sim.yaml` shows every
kind of grade, deterministically (the simulation is seeded):

| Device | Grade | Why |
|---|---|---|
| `core-router`, `edge-firewall`, `file-server` | Excellent | Low latency, steady, no loss |
| `voice-gateway` | Fair | About 30 ms latency (Excellent or Good) and no loss, but jitter of about 20 ms: **graded on jitter** |
| `access-switch` | Poor, then Fair, then Excellent | The scripted 30 s outage counts as loss: Poor at first, Fair once the window holds about 10 minutes of checks (under 5% loss), Excellent again (via Good) as the outage leaves the 15-minute window |
| `wifi-ap` | Poor | 40% simulated packet loss |
| `branch-vpn` | Poor | 170 ms latency |
