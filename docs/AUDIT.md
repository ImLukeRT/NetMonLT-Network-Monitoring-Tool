# Audit of version 2

[Back to the README](../README.md) · [All documentation](README.md)

A review of everything on the `v2` branch, done as if somebody else had written it. **It was done by the same AI
assistant that wrote most of the code, so it is not independent.** Only faults that were made to happen are listed.
Line numbers are from commit `910fa6b`, the version that was audited. Each fix is its own commit, except 6 and 13,
which share one.

| # | Severity | Finding | Status |
|---|---|---|---|
| 1 | High | On Windows, a file called `ping.exe` next to the program would be run | Fixed |
| 2 | Medium | Pausing while a message is being sent stops all later messages | Fixed |
| 3 | Medium | A refused account change still changes the password | Fixed |
| 4 | Medium | An old kind of private address passes the webhook check | Fixed |
| 5 | Medium | Very large numbers and broken text cause a server error | Fixed |
| 6 | Medium | Accounts cannot be managed while the demo is in use | Fixed |
| 7 | Medium | No test noticed when three protections were removed | Fixed |
| 8 | Low | Several pages still said that there are no accounts | Fixed |
| 9 | Low | A webhook could take longer than the documented 10 seconds | Fixed |
| 10 | Low | A crash while saving could leave a private file that git would add | Fixed |
| 11 | Low | Two unused constants | Fixed |
| 12 | Low | A badly set up web server in front makes an operator elsewhere look local | Accepted, documented |
| 13 | Medium | A typed password could be lost without a word | Fixed |
| 14 | Medium | Real measurements could be added to the simulated history | Fixed |

**High** means that somebody else could run code or get in. **Medium** means that a feature or a protection
fails in a situation that can really happen. **Low** means that little harm is possible.

## Findings

### 1. A file next to the program would be run (High)

- **Where:** `probes/icmp.py:217`, `neighbours.py:119`, `wifi_windows.py:141`
- **What:** the tools were found with `shutil.which`. On Windows that looks in the *current folder* first. For a
  program that is double-clicked, that is its own folder, usually Downloads.
- **Reproduce:** put any program named `ping.exe` in the folder with `NetMonLT.exe`, start it there and add a device.
  It was reproduced with Python's own lookup code given Windows' answers, not on a real desktop.
- **Fix:** on Windows only `System32` is used, for these tools and for the Wi-Fi library, which had the same problem. The
  Wi-Fi helper no longer imports from the current folder either. Tests: `test_system_tools.py`.
- **Left over:** Windows itself loads some of its libraries from a program's own folder before the program starts. That is
  true of every Windows program, so run `NetMonLT.exe` from a folder of its own.

### 2. Messages stop after a pause (Medium)

- **Where:** `notify.py:122` and `notify.py:178`
- **What:** pausing sets a "stop" mark so that a queue does not hold it up. Nothing cleared the mark on resuming.
- **Reproduce:** use a webhook that takes a few seconds to answer. Choose **Pause monitoring** while a message is being sent,
  then **Resume monitoring**. Later alerts stay queued until NetMonLT is restarted.
- **Fix:** the mark is cleared on resuming, and a message that was on its way is waited for, so it is not sent twice.
  Test: `test_notify.py`.

### 3. A refused account change still changes the password (Medium)

- **Where:** `login.py:262`, and `--add-user` with `--role` in `__main__.py:204`
- **What:** the password was changed first and the role second, separately.
- **Reproduce:** with one operator and one viewer, run `--add-user <the operator> --role viewer`. It says that the only
  operator cannot be made a viewer, but the password has been changed.
- **Fix:** both are checked first and changed in one step, or not at all. Tests: `test_login.py`.

### 4. An old kind of private address passes the webhook check (Medium)

- **Where:** `webhook.py:92`
- **What:** `fec0::/10` is a retired range for private IPv6 networks, but Python calls it global. `192.88.99.0/24`, a retired
  relay range, also passed. Some old networks still use the first one.
- **Reproduce:** `is_public("fec0::1")` returned `True`.
- **Fix:** for IPv6, only the range that public addresses come from is accepted, instead of refusing known bad ranges.
  Tests: `test_webhook.py`.

### 5. Very large numbers and broken text cause a server error (Medium)

- **Where:** the routes with a number in the address (`api.py:744` and others, `login.py:258`), and `api.py:252`, where
  no handler for badly formed requests was set
- **What:** SQLite cannot hold a number above 2^63. Separately, the answer to a badly formed request repeated what was
  sent, which fails for broken Unicode. Nothing was damaged or shown, but each request wrote an error report to the
  log. In the public demo, anybody can send the first kind.
- **Reproduce:** open `/api/incidents/99999999999999999999`, or add the note `"\ud800"` through the API.
- **Fix:** numbers are checked before they are used, and both halves of the program share one handler that never repeats
  what was sent. Tests: `test_hostile_values.py`, which also sends odd values to every parameter of every page that reads.

### 6. Accounts cannot be managed while the demo is in use (Medium)

- **Where:** `static/settings.js:275`
- **What:** in app mode with the demo chosen, the settings page stopped before showing the accounts. Accounts apply to the
  demo too, so somebody could be signed in and see no way to manage them.
- **Reproduce:** run `netmonlt --app`, choose the demo, and open `/settings`.
- **Fix:** accounts have their own part of the page, shown whatever is being monitored. Test:
  `test_settings_care_browser.py`.

### 7. No test noticed when three protections were removed (Medium)

- **Where:** `webapp.py:187`, `webapp.py:173`, `access.py:88`
- **What:** 40 protections were broken one at a time, and the tests failed for 35. Of the other five, two make no
  difference to behaviour. These three do: settings being limited to this computer when an operator is signed in
  elsewhere, the size limit being switched on in the web app, and an empty token never being accepted.
- **Reproduce:** remove one of them and run the tests.
- **Fix:** one test for each, in `test_login.py` and `test_security.py`. Each was seen to fail with its protection removed.

### 8. Pages that still said there are no accounts (Low)

- **Where:** `DEMO.md:127`, `DEMO.md:145`, `DEMO.md:246`, `INCIDENTS.md:208`, `ARCHITECTURE.md:44`, and the note under
  the incidents on the dashboard
- **What:** they said that only this computer can change incidents, and that other computers can read everything. Both
  changed when accounts were added.
- **Fix:** each one now says what happens with and without accounts.

### 9. A webhook could take longer than documented (Low)

- **Where:** `webhook.py:129`
- **What:** the 10 seconds began after connecting. Up to three addresses are tried first, at 5 seconds each.
- **Reproduce:** use a name with three addresses that do not answer. It takes 15 seconds.
- **Fix:** one limit covers connecting and sending. Looking up the name is the operating system's job and is not included,
  which `ALERTS.md` now says. Test: `test_webhook.py`.

### 10. A private file that git would add (Low)

- **Where:** `config_file.py:155`, `.gitignore`
- **What:** a new device file is first written under a temporary name. If the computer lost power at that moment, the
  file would remain, and git did not ignore that name.
- **Fix:** git ignores those names. Test: `test_config_file.py`.

### 11. Two unused constants (Low)

- **Where:** `incidents.py:71`, `qos.py:40`
- **Fix:** removed.

### 12. A badly set up web server makes an operator look local (Low)

- **Where:** `access.py:46`
- **What:** if a web server on the same computer passes on neither the visitor's address nor the original `Host`, a
  signed-in operator elsewhere is treated as being at this computer, so they can also change settings and accounts.
  Without accounts, everybody would be. NetMonLT cannot see the difference.
- **Why it stays:** nothing in such a request shows where it came from. `ACCOUNTS.md` gives the right setup for Caddy and
  nginx, says to add an account first, and now says what happens otherwise.

### 13. A typed password could be lost without a word (Medium)

- **Where:** `static/settings.js:75` and `static/settings.js:234`
- **What:** SNMP passwords and webhook addresses have their own **Save this one** button. Pressing Enter in the box, or the
  page's main **Save** button, saved the rest, left the page and dropped what was typed.
- **Reproduce:** type a webhook address and press Enter. The dashboard opens, and the address was not stored.
- **Fix:** Enter saves that one value, and the page will not save while something typed is still waiting. Test:
  `test_settings_care_browser.py`.

### 14. Real measurements could be added to the simulated history (Medium)

- **Where:** `__main__.py:377`, `runtime.py:59`
- **What:** without `--app`, the database was chosen when NetMonLT started. If the file's `mode` was then changed by hand
  and the settings page used, the new kind of data went into the old database.
- **Reproduce:** start with a simulated file and `--settings`, change it to `mode: real`, then press **Save**.
- **Fix:** the database is chosen by the mode each time monitoring starts. With `--db`, the one you name is used for both,
  as before. Test: `test_webapp.py`.

## What was tried and held

- **Public demo:** 11 methods on 8 addresses, three method-override headers, path traversal in seven forms, two requests
  smuggled as one, web sockets, and forged visitor addresses. Nothing was changed, and the rate limit held.
- **Sign-in:** every write as a stranger and as a viewer, other people's tokens, the program's own token, and
  addresses written in unusual ways.
- **Pages:** no `innerHTML`, `eval` or unescaped template output anywhere.
- **Workflows:** zizmor in its strictest mode reported only missing job names and concurrency limits.

## What was not audited

The Windows app on a real desktop, the packages NetMonLT uses (only checked for known weaknesses), and anything
that needs real network hardware.
