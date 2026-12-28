# Learn how NetMonLT works

[Back to the README](../README.md) · [All documentation](README.md)

This is for you, the owner of the project, so that you can explain every part of it. It has four parts:

1. [One check, from start to finish](#1-one-check-from-start-to-finish)
2. [Every module in plain English](#2-every-module-in-plain-english)
3. [25 interview questions](#3-25-interview-questions)
4. [Two features for you to build](#4-two-features-for-you-to-build)

**How to use it:** read part 1 with the code open beside it. Then take one module a day, read it, and say out loud
what it does without looking. Most of this code was written by an AI assistant, and the README says so. If an
interviewer asks, say so too. What they want to know is whether you understand it, can change it, and can
judge it. Part 4 is how you get code in here that is yours.

## 1. One check, from start to finish

Your router stops answering. This is what happens, in order:

1. **`collector.py`** wakes up every 5 seconds and asks about every device at the same time.
2. **`probes/icmp.py`** runs your computer's own `ping` three times for the router and counts the replies: none.
3. **`domain.py`** has the rule that turns "0 of 3 replies" into a status: `down`.
4. **`storage.py`** writes the check into a SQLite database.
5. **`alerts.py`** does *not* raise an alarm yet. One bad check could be chance. Only when three checks in a row
   say `down` does it store an alert.
6. **`incident_engine.py`** sees the new alert and opens an incident, using the rules in **`incidents.py`**.
7. **`notify.py`** sees it too, and sends a message to Discord if you switched that on, through **`webhook.py`**.
8. Your browser asks **`api.py`** for news every few seconds and draws what it gets.

Each step only knows the one next to it. That is why the demo works: step 2 is swapped for
`probes/simulated.py`, which makes up replies, and nothing else can tell the difference.

## 2. Every module in plain English

### Measuring

| Module | What it does | Worth knowing |
|---|---|---|
| `domain.py` | The words the rest of the program uses: device, check, status. | A device is `degraded` if too many pings are lost or it is slow. |
| `probes/base.py` | Says what anything that measures must be able to do. | This is an *interface*. The collector depends on it, not on ping. |
| `probes/icmp.py` | Runs the system's `ping` and reads its text. | No shell is used, so an address can never become a command. |
| `probes/simulated.py` | Makes up believable replies. | Random numbers from a fixed seed, so every run is the same and can be tested. |
| `collector.py` | The main loop: check everything, store it, wait. | A check that *could not be made* is not stored as "down". |
| `alerts.py` | Decides when a change of status is real. | A *state machine*. Three checks must agree. |
| `quality.py` | Works out latency, jitter and loss, and a grade. | The grade is the worst of the three. With too little data it says Unknown. |

### Reading more from switches and routers

| Module | What it does | Worth knowing |
|---|---|---|
| `snmp.py` | What an SNMP reading looks like, the simulated one, and where passwords come from. | Only SNMPv3, because older versions send the password readable. |
| `snmp_pysnmp.py` | The real SNMPv3 reader. | An optional extra, so the basic program needs less. |
| `snmp_poller.py` | The loop that reads interfaces. | Separate from ping, so a slow switch cannot hold up the checks. |
| `ifstats.py` | Turns counters into speeds. | A counter only ever counts up, so a speed needs two readings. |
| `qos.py` | The same for traffic classes (voice, video and so on). | It shows what the device counted. It does not prove that a policy works. |
| `qos_adapters.py` | Which tables to read for which kind of device. | You name the adapter. It never guesses. |
| `qos_sim.py`, `qos_poller.py` | Made-up QoS data, and the loop that reads it. | |

### This computer

| Module | What it does | Worth knowing |
|---|---|---|
| `wifi.py` | What a Wi-Fi reading is, and when the signal is weak. | It only looks at the connection you have. It never searches for networks. |
| `wifi_windows.py`, `wifi_wlanapi.py` | Ask Windows for the reading. | Runs as a separate small process, so if it hangs only that process is stopped. |
| `wifi_poller.py` | The loop for it. | |
| `neighbours.py` | Notices devices your computer has not met before. | Reads the ARP table that Windows keeps anyway. Sends nothing. |

### Remembering and responding

| Module | What it does | Worth knowing |
|---|---|---|
| `storage.py` | Everything that touches the monitoring database. | Plain SQL. Values are always sent separately from the query. |
| `incidents.py` | The rules for incidents and their reports. | Keeps what was *measured* apart from what a *person* wrote. |
| `incident_engine.py` | Turns alerts into incidents in the background. | Only reads alerts, so a mistake here cannot stop monitoring. |
| `notify.py` | Decides what to send, queues it and tries again. | At most 4 tries for each message, and 10 messages a minute. |
| `webhook.py` | Sends one message safely. | The best file to read for security. See question 11. |

### Settings

| Module | What it does | Worth knowing |
|---|---|---|
| `inventory.py` | Reads and checks the YAML device file. | Refuses anything it does not know, so a typing mistake is an error, not a surprise. |
| `settings.py` | Turns the file into a form and back. | Uses the same checks as the file, so there is only one set of rules. |
| `config_file.py` | Saves the file safely. | Backup first, then swap in one step. |
| `secret_store.py` | Finds passwords and webhook addresses. | Environment first, then Windows Credential Manager. |
| `paths.py` | Where the app keeps your files, and where it finds system tools such as `ping`. | On Windows only `System32` is used. Otherwise a fake `ping.exe` in Downloads would be run. |

### Web pages and who may use them

| Module | What it does | Worth knowing |
|---|---|---|
| `api.py` | The dashboard and the JSON it asks for. | Most routes only read. |
| `webapp.py` | The setup and settings pages, wrapped around `api.py`. | |
| `runtime.py` | Swaps in a new monitor when settings change. | If the new one cannot start, the old one carries on. |
| `access.py` | Checks whether a request may change something. | CSRF protection lives here. |
| `login.py` | The gate that every request passes. | Refuses anything it does not recognise. |
| `accounts.py` | Names, password hashes, sessions and roles. | Its own database, apart from the monitoring data. |
| `security.py` | Browser protection headers, size and rate limits, and the read-only demo. | These are *middleware*: code that runs around every request. |

### Starting it

| Module | What it does | Worth knowing |
|---|---|---|
| `__main__.py` | The `netmonlt` command and its options. | |
| `desktop.py` | The Windows app: picks a free port, opens the browser, shows the tray icon. | |
| `desktop_icon.py` | Draws the icon. | |
| `only_copy.py` | Stops the app from running twice on the same data. | Uses a lock file. |

## 3. 25 interview questions

Do not learn the answers by heart. Read one, find the code it talks about, then answer in your own words.

### Networking

**1. What does a ping actually measure?**
The time for a small message (an ICMP echo request) to reach a device and come back. It shows that something at
that address answers. It does not show that its services work, and some devices ignore ping while working fine.

**2. What are latency, jitter and packet loss?**
Latency is how long the round trip takes. Jitter is how much that time changes from one check to the next.
Loss is the share of pings with no reply. Calls suffer more from jitter and loss than from steady latency.

**3. Why not mark a device as down after one missed ping?**
Single packets get lost all the time. Requiring three checks in a row to agree gives far fewer false alarms. The
price is time: with a check every 5 seconds, an outage takes about 10 to 15 seconds to be confirmed.

**4. How do you get a speed from an SNMP counter?**
Subtract the earlier reading from the later one, multiply by 8 to get bits, and divide by the seconds between.
The difficult part is when the counter goes down: it either reached its maximum and started again, or the device
restarted. `ifstats.py` tells these apart, and gives no speed when it cannot be sure.

**5. Why SNMPv3 only?**
Versions 1 and 2c send a "community string", which works as a password, readable by anyone on the path. Version 3
can prove who is asking and encrypt the answer. I also refuse MD5 and DES, which are out of date.

**6. What is ARP, and what can it tell you?**
ARP finds the hardware (MAC) address for a local IP address. Each computer keeps a table of recent answers.
Reading that table shows some of the devices nearby without sending anything. It is incomplete: a device this
computer never talks to is not in it.

**7. What is a randomised MAC address, and why does it matter here?**
Phones and laptops often use a made-up MAC address for privacy. So the same phone can appear as "new" more than
once. One bit in the address marks it as locally chosen, so NetMonLT can say so, but it cannot recognise the phone.

### Security

**8. How do you know you are allowed to monitor a device?**
The program cannot know. It asks me to state it for each device (`authorized: true`), accepts only single
addresses, and has no scanning at all. In the UK, access without permission can break the Computer Misuse Act 1990.

**9. How are passwords stored?**
As Argon2id hashes, each with its own salt. A hash cannot be turned back into the password. Argon2id is slow and
uses a lot of memory (64 MB) on purpose, which makes guessing from a stolen file expensive.

**10. What is CSRF, and how do you stop it?**
Another website makes your browser send a request to this one, and the browser adds your cookie by itself. Every
change here needs a secret token from the page, which another site cannot read. It must also be JSON and come from
the same site. The cookie is `SameSite=Lax` as well.

**11. What is SSRF, and where could it happen here?**
Tricking a server into fetching an address for you, often one only it can reach. The webhook feature could be used
like that. So the address must be HTTPS, every IP address behind the name must be public, and redirects are not
followed. The program then connects to *the address it checked*. Looking the name up a second time would let an
attacker change the answer in between (DNS rebinding).

**12. What is XSS, and how do you prevent it?**
Text that somebody entered gets run as code in another person's browser. The page puts text in with `textContent`,
never as HTML. The Content Security Policy is a second layer: the browser runs only scripts whose fingerprint (hash)
the server listed.

**13. How do you prevent SQL injection?**
Values are never put into the query's text. They are sent separately, with `?` marking their place. A few queries
do include column names, which are fixed in the code, and a test lists every one.

**14. What is the difference between authentication and authorisation?**
Authentication is who you are: signing in. Authorisation is what you may do: a viewer can look, and an operator can
change things. `login.py` does both before a request reaches any other code.

**15. Why must everybody sign in, even on the same computer, once there is an account?**
HTTPS needs a web server in front, usually on the same computer. Every request then *looks* local. If local requests
were trusted, everybody on the internet would be.

**16. Where do you keep secrets?**
In environment variables or Windows Credential Manager. Never in the settings file, database, log or API. The page
can only find out whether one is set. gitleaks checks every commit for secrets added by accident.

**17. Your public demo is read-only. How do you know?**
Three layers. Anything other than a read is refused before the rest of the code runs. The code behind it refuses
too. And it only ever starts with simulated devices. A test tries every route that can write.

**18. What is STRIDE? Give an example from this project.**
A list of six kinds of threat, so that you do not only think of the obvious ones. An example is Repudiation, denying
that you did something. Writing [the threat model](THREAT_MODEL.md) showed that incident records trusted a name sent
in the request. Now they use the name of the person signed in.

**19. How do you deal with a vulnerable package?**
pip-audit checks the exact versions on every push and every week. When it found four problems in pyasn1, I first asked
whether they could be reached: yes, because it decodes replies from monitored devices. So it was updated. Pillow had a
problem with no fix, in a part that is never used, so that one is written down and ignored by its number.

**20. What is the weakest part of the security?**
There is no built-in HTTPS, so on a network it depends on being set up correctly. The Windows app is not signed, so
people have to trust the checksum. And nobody independent has reviewed it.

### Software

**21. Why SQLite and not a bigger database?**
One program writes a few rows every few seconds. SQLite is one file with nothing to install or look after. I would
change if several programs had to write at once or there were thousands of devices.

**22. Why is the simulator important?**
Anyone can try the project without a network, and tests get the same result every time. It works because the rest of
the program only knows an interface, not whether ping or the simulator is behind it.

**23. How do you test something like this without a network?**
The parts that touch the outside are passed in, so a test can hand over a fake one: a fake ping, clock or web service.
The calculations are plain functions with no side effects. That does leave a gap: real devices behave in ways a fake
does not, and I say so in the limitations.

**24. Tell me about a bug you fixed.**
Use your own: the dashboard tab that failed with HTTP 422 on your PC, which you traced to `view=undefined` in the
browser's developer tools. Another good one is in `tests/test_alert_ids.py`: SQLite reused the numbers of deleted
alerts, so the next real outage could be skipped.

**25. AI wrote much of this. What did you do?**
Answer with what is true for you. The README says: you decided what to build, set the safety rules, approved each
stage, ran it on your own PC and found a bug there. Then point to the features from part 4, which you wrote, and be
ready to explain any line of them.

## 4. Two features for you to build

Neither exists yet. Both are small, useful, and touch several parts of the program. Make a branch, write the test
first, and see it fail before you write the code. Try without an AI assistant. If you do ask one, ask it to explain,
not to write.

### Feature 1: availability

**What:** show the share of checks that got a reply, such as "Availability: 99.2 %", with the network quality figures.

**You will learn:** plain functions, edge cases, and getting a number from the database to the page.

1. In `src/netmonlt/quality.py`, look at `packet_loss`. Write `availability(samples)` next to it. A check counts as
   available if at least one reply came back.
2. Before the code, write tests in `tests/test_quality.py`: all replies, no replies, a mix, one reply out of three, and
   **no checks at all**.
3. Add it to the result of `summarize`.
4. Show it in `src/netmonlt/templates/dashboard.html`. Search for `loss_pct` to see how loss gets there.
5. Describe it in `docs/NETWORK_QUALITY.md` and `docs/API.md`.

**Think about:**
- What should it say when there are no checks? (Not 0 %, and not 100 %.)
- NetMonLT was off for an hour. Was the device available? Look at how `find_gaps` is used.
- How is this different from packet loss? A device that always answers 1 of 3 pings is the case to think through.

**Done when:** the tests pass, and in the demo, a device that goes down shows less than 100 %.

### Feature 2: download alerts as a spreadsheet

**What:** a "Download as CSV" link above the alerts, for opening in Excel.

**You will learn:** adding a route, and a real security problem that many products have had.

1. In `src/netmonlt/api.py`, look at `list_alerts`. Add `GET /api/alerts.csv` that uses the same `db.list_alerts`.
2. Use Python's `csv` module. Do not join text with commas yourself, because messages contain commas.
3. Send it with the type `text/csv` and a `Content-Disposition: attachment` header, so that browsers download it.
4. Add the link to the dashboard.
5. Write tests in `tests/test_api.py`: the header row, one alert, a message with a comma in it, and the security case
   below.

**Think about:**
- **CSV injection.** Excel treats a cell that starts with `=`, `+`, `-` or `@` as a formula. What if a value started
  with `=`? Look up "OWASP CSV injection", decide how to handle it, and write a test with a hostile value.
- `list_alerts` has a limit. What should happen with 100,000 alerts?
- Who may download it: a viewer? A visitor to the public demo? You may find that you need no extra code. Work out why.

**Done when:** the tests pass and the file opens correctly in Excel, including the comma.

### Before you commit

```powershell
uv run ruff check .
uv run pytest -q
```

One test will fail because you added tests: `test_the_readme_states_the_real_number_of_tests`. Update the number in the
README. It is there so that the README can never claim something untrue.
