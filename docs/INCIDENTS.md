# Incident management

[Back to the README](../README.md) · [All documentation](README.md)

Alerts say *what monitoring saw*. Incidents are a separate, lightweight workflow on top of them
for *what a person did about it*. Nothing about alert generation changed: the 3-check
confirmation, the UP/DOWN/DEGRADED detection and the **"device recovered"** alert work exactly as
before. A background task only **reads** the alert log and groups the alerts into incidents; it
cannot change a check, an alert or a device's state, and if it fails monitoring carries on.

## Two states that are kept apart

| State | Values | Set by |
|---|---|---|
| **Monitoring** | `active`, `recovered`, `unknown` | NetMonLT only, from its own alerts (`unknown`: see Importing earlier alerts) |
| **Review** | `open`, `acknowledged`, `resolved` | A person only, through the dashboard or API |

Shown together as one lifecycle label:

| Label | Meaning |
|---|---|
| **Open** | Monitoring reports the fault and nobody has looked yet. |
| **Acknowledged** | A person has seen it. This does not change what monitoring reports. |
| **Auto-recovered — awaiting review** | Monitoring confirmed the device is back (3 good checks). **No person has investigated or fixed anything**; the incident stays in the Active view until someone reviews it. |
| **Monitoring recovered — acknowledged** | Recovered, and a person has acknowledged it. |
| **Recovery unknown — awaiting review** | An imported historical fault whose stored alerts end without a recovery alert. NetMonLT does not know whether or when it ended, and does not assume either way. |
| **Resolved** | A person closed it with a written resolution summary. It leaves the Active view and stays in History. |
| **Auto-resolved (simulation)** | **Simulation only, and only if enabled:** the simulation closed an acknowledged, documented, recovered simulated incident. **No person investigated or resolved it** (see below). |
| **Reopened** | A person reopened a resolved incident (with a reason). |

A user action can never falsify telemetry: acknowledging, noting, resolving and reopening change
only the review state. **Resolve** is refused while monitoring still reports the fault (you can
acknowledge it meanwhile), so a live outage cannot be hidden by closing it. (A historical
*recovery unknown* incident can be resolved; see below.)

## Correlation and flapping

Alerts for the same device (and alert type) belong to one incident while the fault is active. If
the device recovers and the fault returns within the **correlation window** (default 15 minutes,
boundary inclusive), that is a *recurrence* of the same incident, not a new one: the incident
counts the recurrences and is marked **flapping** once there are `flapping_recurrences` (default
2). Every original alert, with its own timestamp, stays in the timeline. A fault that returns after
the window, or after the incident was resolved, opens a **new** incident that links to the
previous one. Incidents of different devices are never merged.

## The write-up

Each incident has a structured write-up (incident ID, device, severity, detection time, summary,
investigation timeline, monitoring evidence, automated monitoring actions, recovery verification,
impact, root cause with a status of `unconfirmed`, `suspected` or `confirmed`, actions taken,
resolution and timestamp, lessons learned), viewable on the dashboard and as copyable Markdown
(`/api/incidents/{id}/report`). Every part is labelled by where it came from:

- **Observed by NetMonLT** — counted from the stored checks and alerts (failed and successful
  checks, probes sent and answered, detection and recovery times, the checks that confirmed
  recovery). Never estimated. NetMonLT states that it performed **no repair**: it only observes.
- **Operator-entered** — blank until a person writes it. It is never pre-filled, and a root cause
  cannot be marked *confirmed* without stating one. Edits are appended to the audit trail, so
  earlier wording is never lost.
- **Simulated example, headed `SIMULATED EXAMPLE — AUTO-GENERATED`** (simulated mode only) — a
  deterministic, fictional illustration generated from the simulator's known events: a cause
  **only if the simulator defines one** (a scripted outage covering the detection time, or a
  configured loss or latency profile), otherwise it says none is defined; example investigation
  notes, illustrative steps, a resolution summary, recommendations and lessons, every line
  labelled as an example that was not observed or performed by anyone. It is stored once when
  the incident is acknowledged (next section).

Real incidents get only the first two. Nothing is invented for them.

## Simulation-only auto-documentation and auto-resolution

These two features exist **only in simulated mode**, so the whole incident workflow can be
demonstrated without writing every report by hand. They are separate settings, and neither can
ever apply to real monitoring: the inventory loader **rejects** enabling either in real mode, the
API only offers them in simulated mode, the data layer only acts on incidents flagged as simulated,
and the engine only runs auto-resolution in simulation.

**Auto-documentation** (on by default in simulation; `simulation_auto_documentation: false`
turns it off). When you **Acknowledge** a simulated incident, NetMonLT stores example
documentation once: example investigation notes, a scenario cause only if the simulator defines
one, and recommendations, all marked `SIMULATED EXAMPLE — AUTO-GENERATED`. Acknowledging does
**not** resolve anything.

- The report's observed facts (incident id, device, severity, type, detection time, the original
  alert timeline, the real check counts, the recovery time and state) are always read live from
  the stored alerts and checks. The generated text copies none of them and invents no observation,
  troubleshooting action, confirmed root cause or repair; its notes are instructions and
  explicit examples ("Example check — ..."), never statements that something was done.
- It is **idempotent**: one document per incident (a primary key and a unique index), however many
  times you acknowledge, reopen, refresh or restart, and with concurrent requests.
- It is kept apart from everything a person writes: it never reads or writes your notes or
  write-up fields, and the timeline, evidence and audit events are only ever added to. It is
  stored in `incident_auto_docs` (append-only) plus one timeline event of source `simulation`.
- **Generate example documentation** (button, or `POST /api/incidents/{id}/auto-documentation`)
  does the same for a simulated incident that was acknowledged before this feature existed. It
  changes nothing if the documentation already exists.
- For an imported historical incident it says the incident was reconstructed from historical
  monitoring events and that nothing missing was filled in.

**Auto-resolution** (**off by default, including after upgrading**; `simulation_auto_resolve:
true` enables it, and it needs auto-documentation). An incident is resolved automatically **only
if all of these hold**: simulated mode, a simulated incident, acknowledged, example documentation
exists, **monitoring has confirmed recovery**, and it has **never been reopened**. It never applies
to an active fault or to an incident whose recovery is unknown, and a person's own resolution always
takes priority. It runs right after an acknowledge and on the incident engine's 2-second tick, so
it also covers a recovery that arrives after you acknowledged.

- It is recorded as the reserved actor `simulation-auto` with a `simulation` event source (people
  cannot use that name), and a statement that "this incident recovered in simulation without any
  verified repair ... No human investigation, root cause or repair was performed or verified".
- It writes **no** operator field, so it never overwrites a note, write-up or resolution summary.
- At most one automatic resolution per incident (a unique index), so it is safe across restarts and
  concurrent processing.

How the dashboard and Markdown report tell these five things apart:

| What | Where it shows | How it is marked |
|---|---|---|
| Monitoring observations | "Observed by NetMonLT", `Monitoring: recovered`, the evidence | tag **NetMonLT** |
| Auto-generated simulated example | dashed block, report section `SIMULATED EXAMPLE — AUTO-GENERATED` | dashed border and the marker, with when it was generated |
| Human-entered investigation notes and write-up | notes, "Operator write-up" | tag **Operator**, labelled *human-entered* |
| Human resolution | "Resolved by operator alice", `## 9. Resolution (operator)` | green box |
| Simulation auto-resolution | "Auto-resolved (simulation)", `## 9. Resolution (SIMULATION AUTO-RESOLUTION: not an operator)` | dashed badge and box, tag **Simulation (auto)** |

## Using it

1. Open the dashboard on the machine running NetMonLT (`http://127.0.0.1:8000`). In real mode,
   first add `incidents: {operator_actions: true}` to your private inventory (see below); until
   then incidents are read-only. The
   **Incidents** section has **Active** and **History** tabs and status and severity filters.
2. Select an incident to see its timeline, evidence and write-up.
3. **Acknowledge**, optionally with a note. Add **investigation notes** as you go.
4. Fill in root cause, actions taken, impact and lessons as you learn them (**Save write-up**).
5. Once monitoring shows recovery, **Resolve** with a resolution summary (at least 10
   characters). The incident moves to History with its evidence frozen.
6. **Reopen** from History with a reason if it was closed too early. **Copy write-up** copies the
   Markdown report.

![Incident list with a flapping incident](images/incidents-active.png)

![An incident write-up with observed evidence](images/incident-report.png)

*Simulated data. The first screenshot is the Active view (a flapping incident, an open warning and
a recurrence linked to its earlier, resolved incident); the second is the top of one write-up.*

## Importing earlier alerts

Incident management started with your newest existing alert, so alerts raised **before** you
upgraded appear in Recent alerts but in no incident. To investigate, document and resolve those
earlier outages, use **Import historical alerts** in the Incidents section. It is explicit and
opt-in: nothing is ever imported automatically, and it follows the same rules as every other
change (this computer only, or a signed-in [operator](ACCOUNTS.md); in real mode your inventory must set `incidents.operator_actions: true`).

1. When earlier alerts are not in any incident, the section says how many, with **Preview import…**.
2. The preview shows what would be created (how many incidents, how many auto-recovered, how many
   with recovery unknown, how many flapping) and lists them. It writes nothing.
3. **Import N incidents** creates exactly what was previewed (the confirmation carries the
   preview's fingerprint, so a changed history is refused with "preview again").

How it groups: the stored alerts are replayed per device with the **same** correlation rules as
live processing (the same window, recurrence and flapping rules; never merged across devices or
alert types). Original alert times, severities, transitions and messages are kept on the
timeline; one extra event, stamped with the import time, says the incident was reconstructed
afterwards. The incident was not open at the time and no one is recorded as having looked at it.

What is honest about incomplete history:

- A fault **with a recovery alert** is marked monitoring *recovered* and its review state stays
  **open** until a person resolves it.
- A fault **with no recovery alert** (for example the app was stopped and re-baselined silently)
  is **Recovery unknown**: NetMonLT does not assume it is still down and does not invent a
  recovery. It can still be resolved, but only with a written summary *and* an explicit
  confirmation that recovery was never confirmed; the resolution is recorded as the operator's
  statement and the monitoring record stays "recovery unknown".
- A recovery alert with **no fault before it** is never turned into an outage. It is left
  unchanged, recorded (with the reason) in `incident_import_skips`, and not offered again; it stays
  visible in Recent alerts as "not in an incident".
- Evidence is counted from the checks that are actually stored for that period. Causes, actions,
  recovery verification and resolution text stay blank; nothing is invented, and the report omits
  claims it cannot support (such as the polling interval at the time).

Safety: the import only **adds** incidents and events. It never changes an alert, an existing
incident, note, report or audit event, and repeating it, interrupting it or restarting the
application cannot create duplicates (one transaction, a unique index on each alert's event, and
only alerts no incident references are considered). It runs under the same lock as live
processing, and an imported incident is never joined to a live one. Imported incidents get new
incident numbers, so they are not in time order; the lists sort by activity time. Every import is
recorded in `incident_imports` (who, when, counts). Alerts that live processing ignored because no
incident was open (a recovery after the upgrade for a fault from before it) are paired with their
fault by the import. Importing once, soon after upgrading, is the intended use.

## Storage, restarts and your existing data

Incidents live in new SQLite tables created automatically on start-up
(`CREATE TABLE IF NOT EXISTS`, plus two `ALTER TABLE ... ADD COLUMN` with defaults (`origin`,
`import_id`) for a database from an earlier build; every existing incident, note, report and audit
event is kept exactly as it was, and the alert history is never altered or deleted). A cursor, committed in the same transaction as the incident changes, records how far
through the alert log incidents have been built, so a restart carries on where it stopped and
repeated polls never create duplicate incidents or events. **Alerts that already existed when you
upgraded are not turned into incidents automatically** (the cursor starts at the newest alert);
they stay in the event log until you choose to import them (above). The event trail is append-only (database triggers refuse any update or delete),
there is no delete endpoint, and incidents are keyed by device name, so removing a device from the
inventory does not remove its incident records.

## Security model

- **Reading** incidents is like reading alerts. **Changing** them is accepted only from the
  machine running NetMonLT: the client must be a loopback address, the request's `Host` must be
  `localhost` or a loopback address (blocks DNS rebinding), any `Origin` must be local,
  the body must be `application/json` (so a cross-site HTML form cannot send it), and it must
  carry a random **per-process token** in `X-NetMonLT-Token`. The token is put in the page only
  when the page is requested by a local client, and is never logged. These checks run before any
  body validation, so an outsider learns nothing.
- If you bind to another interface, remote browsers can **view** incidents (as they can view
  everything else) but get 403 on every change. There are still no accounts or HTTPS.
- With [accounts](ACCOUNTS.md), the **actor** on an action is the signed-in person's name, whatever the
  request says. Without them it is a self-declared label (letters, digits and a few punctuation
  characters), not proof of identity: whoever can use the local machine's browser can act. Do not treat the audit trail as non-repudiation.
- Notes and write-ups are untrusted text: bounded in length, control and bidirectional
  characters removed, stored with parameterised SQL, returned as JSON or `text/markdown`, and drawn
  in the dashboard with `textContent` only (the script contains no `innerHTML`).
- **Changing incidents is opt-in for real monitoring.** In the simulated demo the actions work
  out of the box. In real mode, incidents are visible but **read-only** until your private
  inventory says `incidents: {operator_actions: true}`; the dashboard explains this where the
  buttons would be. (Nothing is configured by default, so an existing real inventory keeps
  working and simply shows read-only incidents.) Set `operator_actions: false` to make incidents
  read-only in the demo too.
- Optional `incidents:` block in the inventory (all keys optional; see the configuration
  reference): `enabled`, `correlation_window_s`, `flapping_recurrences`, `operator_actions`.
