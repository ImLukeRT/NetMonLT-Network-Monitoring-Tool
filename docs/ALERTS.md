# Messages and new devices

[Back to the README](../README.md) · [All documentation](README.md)

Two optional features, both **off** until you switch them on (on the
[settings page](SETUP.md), or in the device file). In the demo both are simulated: nothing is sent,
and the "network" is made up.

## Messages about alerts

NetMonLT can post a message when a device goes down, slows down or recovers, and when it notices a
new device.

| Where | What you need |
|---|---|
| **Discord** | A webhook address: in the channel's settings, choose Integrations, then Webhooks, then Copy Webhook URL. |
| **Your webhook** | The `https://` address of any service that accepts a JSON `POST`. |

A webhook address works like a password: anyone who has it can post to your channel. So it is never
in the device file, the database, the log or an API response. The settings page puts it in the
system's password store (Windows Credential Manager in the Windows app). Without that, set an
environment variable before starting NetMonLT:

```bash
export NETMONLT_WEBHOOK_DISCORD='https://discord.com/api/webhooks/...'
export NETMONLT_WEBHOOK_URL='https://hooks.example.com/...'
```

```yaml
notifications:
  discord: true           # both channels are off by default
  webhook: false
  min_severity: warning   # or critical: only when a device goes down
  recoveries: true        # also say when it is back
```

A message holds the device's name, what changed and when. It never holds the device's address, and new
devices are described with masked addresses. Your webhook receives:

```json
{"source": "NetMonLT", "event": "alert", "severity": "critical", "device": "nas",
 "from": "up", "to": "down", "text": "...", "time": "2026-01-31T09:15:00Z"}
```

`event` is `alert`, `recovery`, `new_device` or `test`.

**How delivery works**

- Only events from after you switch it on are sent. Each is queued in the database first, so a restart
  does not lose it. Stopping NetMonLT at the very moment one is being sent can repeat that one.
- A failed message is tried again after about 5 seconds, 30 seconds and 2 minutes, then marked as failed.
  If the service asks for a longer wait, that is respected, up to 10 minutes.
- Each channel sends at most 10 a minute; the rest wait. Anything over an hour old is dropped.
- The dashboard's **Messages sent** panel shows what happened to each one, and why.
- It runs beside the monitoring, so a slow or broken service cannot delay a check.

**If this computer loses its own internet connection, no message can get out.** A message is a
convenience, not a guarantee.

### Protection against being sent somewhere else

A program that posts to an address someone typed in can be tricked into reaching things only it can
see, such as your router's admin page. This is called server-side request forgery (SSRF).
[`webhook.py`](../src/netmonlt/webhook.py) prevents it:

- only `https://`, on port 443, with a full host name: no IP addresses, no user names or passwords;
- the name is looked up once. If **any** of its addresses is private, local or reserved, nothing is sent;
- it connects to an address it has just checked, rather than looking the name up again, because a second
  look-up could give a different answer (DNS rebinding);
- the certificate must be valid for the name, and TLS 1.2 is the minimum;
- redirects are not followed, proxy settings are ignored, and connecting and sending together end after 10 seconds. (Looking the name up first is
  left to the operating system, which has its own limit.)

This also means a webhook on your own network cannot be used.

## New devices on your network

```yaml
new_devices:
  enabled: true
  poll_interval_s: 60     # 10 or more
```

Every computer keeps a short list of the local devices it has recently exchanged traffic with, called the
ARP table. NetMonLT reads that list (`arp -a`, or `/proc/net/arp` on Linux) and tells you when something
in it is unfamiliar. **It sends nothing: no ping, no probe, no scan.**

Everything met in the first 15 minutes counts as already belonging. After that, an unfamiliar device
is marked **New**, and you can **Approve** or **Ignore** it. That only records your decision. It does not
block the device, contact it or start monitoring it.

![The new devices panel with simulated devices and partly hidden addresses](images/new-devices.png)

Be aware of what this cannot do:

- **It does not see everything.** A device this computer never talks to does not appear. Someone could be
  on your network without being listed here.
- **"New" can mean "newly noticed".** A device that has been there for years shows up as new the first time it
  and this computer exchange traffic.
- **Most phones and many laptops change their address on purpose**, to avoid being tracked. NetMonLT can tell
  that an address is of this kind and labels it "private address", but not which device it is. One phone
  can be "new" several times.
- **A hardware address can be faked,** so a familiar one is not proof of a familiar device.
- It covers IPv4 on the networks this computer is connected to.

**Privacy.** A hardware address can identify a person's phone. The full address is never stored: the database
holds a keyed fingerprint, to recognise it again, and a masked form to show (`da:a1:19:••:••:ef`,
`192.•.•.77`). The fingerprint protects against a casual look. Someone with the whole database file has the
key too and could test guesses. Devices you never decided on are forgotten after 90 days without being seen.

Only use this on a network you own or have permission to monitor.
