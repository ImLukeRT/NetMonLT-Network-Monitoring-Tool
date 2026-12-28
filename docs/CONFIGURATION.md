# Configuration reference

[Back to the README](../README.md) · [All documentation](README.md)

```yaml
mode: simulated            # simulated (default) or real
poll_interval_s: 5         # default 5; minimum 0.1 simulated, 5 real
snmp_poll_interval_s: 30   # interface polling; default 30; minimum 1 simulated, 10 real
quality:                   # optional; grading thresholds and minimum data (see Network quality)
  jitter_ms: {excellent: 5, good: 15, fair: 30}   # also latency_ms and loss_pct
  min_checks: 10           # also window_s, min_jitter_pairs, max_gap_fraction
wifi:                      # optional; OFF unless enabled (see Wi-Fi signal monitoring)
  enabled: false           # also poll_interval_s, backend, ssid_privacy, low_signal_pct,
                           # warn_after_polls, retention_days and (simulated) sim: {...}
alerts:                    # optional; when a device that still replies counts as "degraded"
  degraded_loss_pct: 20    # 1 to 100; each check sends 3 pings, so one lost reply is 33%
  degraded_latency_ms: 150 # 1 to 60000
notifications:             # optional; OFF unless a channel is on (see ALERTS.md). No addresses here.
  discord: false           # also webhook
  min_severity: warning    # or critical
  recoveries: true
new_devices:               # optional; OFF unless enabled (see ALERTS.md)
  enabled: false
  poll_interval_s: 60      # minimum 10 in real mode
incidents:                 # optional; ON by default, this block only tunes it (see Incident management)
  enabled: true            # false hides incident management
  correlation_window_s: 900   # recurrence window, 60 to 86400
  flapping_recurrences: 2     # recurrences that mark an incident "flapping" (1 to 100)
  operator_actions: true      # default: true when simulated, false (opt-in) in real mode
  simulation_auto_documentation: true  # simulation only; default on; REJECTED in real mode
  simulation_auto_resolve: false       # simulation only; default OFF; REJECTED in real mode
qos_poll_interval_s: 30    # QoS telemetry polling; default 30; minimum 1 simulated, 10 real
qos_retention_hours: 24    # QoS history kept; 1 to 168
devices:
  - name: access-switch    # 1-64 chars: letters, digits . _ -
    address: 192.0.2.10    # simulated: any label without spaces; real: one IPv4 address or hostname
    type: switch           # free text, default "host"
    authorized: true       # required in real mode, ignored in simulated mode
    sim:                   # simulated mode only (ignored in real mode)
      rtt_ms: 3            # defaults: rtt_ms 10, jitter_ms 1, loss 0 (0 to 1)
      jitter_ms: 0.5
      loss: 0.0
      outage_start_s: 30   # seconds after start; outage_duration_s must accompany it
      outage_duration_s: 30
      reboot_at_s: 130     # counters and sysUpTime restart at this time
      interfaces:          # simulated SNMP interfaces (up to 64)
        - {name: Gi0/1, in_mbps: 180, out_mbps: 60, status: up,
           in_errors_per_min: 0, out_errors_per_min: 0, in_discards_per_min: 0,
           out_discards_per_min: 0, wrap_at_s: 75, disappears_at_s: 100}
      qos:                 # simulated QoS policy: up to 16 classes sharing one link
        interface: wan0
        capacity_mbps: 100
        congestion: {start_s: 60, duration_s: 55, surge_factor: 2.0}
        classes:           # name, offered_mbps, priority, weight, surges, avg_packet_bytes,
          - {name: Voice, offered_mbps: 6, priority: true}   # counter_bits (32 or 64), wrap_at_s
    qos:                   # real mode only (off unless enabled); reuses this device's snmp block
      enabled: false
      adapter: diffserv-mib   # the only supported adapter; anything else is rejected
    snmp:                  # real mode only (off unless enabled); SNMPv3, see the SNMP section
      enabled: false
      credentials_env: NETMONLT_SNMP_ACCESS_SWITCH   # prefix of <PREFIX>_USER / _AUTH_KEY / _PRIV_KEY
      security_level: authPriv   # or authNoPriv; auth_protocol, priv_protocol, port, timeout_s, retries
```

Unknown or duplicate keys and invalid values are rejected at startup with a message naming the
device. Removing a device from the file also removes its history and alerts (its incident records are kept). The shipped
examples are `config/devices.sim.yaml` and `config/devices.real.example.yaml`; credentials never
belong in either (`config/snmp.env.example` shows the variable names).
