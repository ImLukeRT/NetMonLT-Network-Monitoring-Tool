# Decisions

Choices made while building v2, and why. Newest phase last.

## Phase 1: README

- **The detail was moved, not deleted.** Each README section became a file in `docs/`, so nothing
  documented before was lost.
- **The test count is checked by a test.** The README claimed 1,459 tests when there were 1,518. A
  number typed by hand goes stale, so `tests/test_docs.py` compares it with the real count on
  every full run.
- **The AI-assisted section states plainly that most of the code was written by an AI assistant.**
  It is a portfolio project, and an interviewer will ask.

## Phase 2: setup and settings

- **An outer app wraps the existing one.** `create_app` still builds one unchanging monitor from one
  inventory. `runtime.py` replaces the whole thing when settings change, which is far simpler to
  reason about than editing a running monitor, and leaves the existing code and tests alone.
- **The settings page is off for the command line** unless `--settings` is given, because new
  features are off by default. `--app` turns it on, because that is what it is for.
- **The form edits the raw YAML mapping,** not the parsed objects, so blocks it does not show (SNMP,
  QoS, simulation) survive. The parser is asked about each field, so there is one set of rules.
- **Hand edits are detected by a checksum in the file's own header.** No extra state file to lose. The
  cost is that comments are lost when a hand-written file is replaced, so it asks and keeps a
  backup. Keeping comments would have needed another YAML library.
- **"3 checks in a row" stays fixed.** Incident reports state that number about past alerts, and
  making it adjustable would make old reports untrue.
- **The demo's settings cannot be edited** in app mode: there is no file of the user's to change.
- **History is keyed by device name** (as before), so renaming loses it. The page says so and asks,
  rather than hiding it. A device may not take a name whose history belongs to another one.

## Phase 3: Windows app

- **One file, not an installer.** Nothing to install or uninstall, and no administrator rights. The
  cost is a slightly slower start, and it cannot add itself to the Start menu.
- **The browser is the window.** The dashboard already exists there. A tray icon supplies what a
  browser tab cannot: pause and quit.
- **It listens on this computer only,** with no option to change that. The command line still has one.
- **The port is claimed before the server starts** and handed over, so nothing can slip in between.
- **One copy per data folder,** held by a file lock, because two monitors writing one database would
  record everything twice.
- **Only the system's own password stores are trusted.** `keyring` can also pick plain-text backends,
  which would break the promise that secrets are not in files.
- **Releases are created as drafts.** Pushing a tag builds and checks the program, but a person
  publishes it.
- **Not code-signed.** A certificate costs money. The documentation explains the warning and the
  checksum, and says what a checksum does not prove.
- **Validation errors never repeat what was typed.** FastAPI's default answer echoes the rejected
  value, which a test showed would have included an SNMP password.

## Phase 4: public demo

- **A separate mode, not a setting.** `--public-demo` cannot be combined with an inventory, settings
  or app mode, so no combination of options makes it unsafe.
- **Three independent refusals.** The outer layer refuses every method but GET and HEAD; the
  inventory itself switches incident changes off; and the change token is never put in a page. Behind
  a reverse proxy every visitor can look local, so "only this computer may change things" is not
  enough on its own.
- **Its start-up function names nothing that can use a network,** and a test reads the source to
  keep it that way. The container is also run with no network in CI.
- **It starts again every 30 minutes** instead of pruning. That bounds memory, and visitors see the
  outage.
- **The content security policy uses hashes** of the dashboard's own inline script and style, so the
  single-file dashboard did not have to be split up, and injected scripts still cannot run.
- **`X-Forwarded-For` is believed only from proxies that are named.** uvicorn trusts localhost by
  default, which is wrong for a public server.
- **Swagger UI (`/docs`) is off in the demo** because it loads scripts from a public CDN.

## Phase 5: messages and new devices

- **A webhook address is treated as a secret** and lives in the environment or the system's password store.
  Putting one in the device file is refused, with an explanation.
- **Written with the standard library, not an HTTP package.** Connecting to exactly the address that was
  checked is the point, and most HTTP packages look the name up again.
- **Webhooks on private networks are refused** with no override. That rules out some home automation, but
  an override would be the first thing an attacker asks for.
- **Messages come from the stored alerts, in a separate task,** so sending can never slow monitoring down.
- **At least once, not exactly once.** Stopping during a send can repeat a message. Losing one is worse.
- **New devices come only from the ARP table.** A scan would find more, but the project does not scan.
- **Hardware addresses are stored as keyed fingerprints.** The documentation says what this does not
  protect against.
- **The first 15 minutes are a learning period,** so switching it on does not raise an alert for everything.
- **The dashboard test that lists every refresh timer gained two entries,** for the two new panels. The
  timers it already listed are still checked as before.

## Requested between phases 5 and 6

- **HEAD is handled in one place** (`HeadAsGet`), not route by route, so routes added later get it too.
- **The icon is a pulse between two nodes:** the dashboard's accent blue, and its green for "up". Each size
  is drawn separately so that 16x16 stays sharp. The paused icon is still grey with two bars.

## Phase 6: accounts

- **Off until the first account exists,** so nothing changes for somebody using it on their own computer.
- **Then this computer has to sign in too.** HTTPS needs a web server in front, usually on the same computer,
  and through one every stranger looks local. An exception for localhost would let them all in.
- **One gate in front of everything,** which refuses what it does not recognise. Checking in each route would
  depend on nobody ever forgetting.
- **Reading from other computers now needs an account.** Before, `--host 0.0.0.0` let anyone on the network read
  the dashboard. This is the one behaviour that existing users may notice.
- **Settings and accounts stay limited to this computer,** even for operators. They decide what gets contacted
  and who gets in.
- **Accounts have their own database file,** so switching between the demo and real devices keeps them.
- **`SameSite=Lax`, not `Strict`.** With `Strict`, following a link to the dashboard would look signed out.
  Reads change nothing, and every change needs the session's token as well.
- **Length rules, no symbol rules,** following current NIST guidance.
- **Password hashing settings are the library's defaults,** which follow RFC 9106.

## Phase 7: security checks

- **The secret scan and the package scan run as pinned command-line tools,** not as third-party actions, so less
  outside code runs in the build. CodeQL is GitHub's own action.
- **Any CodeQL finding fails the build,** and is printed in the log. A finding is either fixed or explained in
  `docs/THREAT_MODEL.md`.
- **Pillow's open weakness is ignored by its number.** There is no fixed version, and NetMonLT never uses the part
  it is in. Ignoring that one number still lets the scan fail for anything new.
- **FastAPI's built-in tracing is switched off.** It does nothing unless a computer is set up for it, but NetMonLT
  promises to contact only what it was told to.
- **With accounts, incident records carry the signed-in name.** This came out of writing the threat model.

## Phase 8: learning guide

- **The two features left to build are availability and a CSV download.** Each touches the data, the API and the
  page, and each has one trap worth meeting: missing data that must not be counted, and spreadsheet formulas.
- **A test checks that the guide names every module,** so it cannot quietly fall behind the code.

## Audit

- **Low findings were fixed too,** because each was a few lines. One is accepted: a badly set up web server in front
  cannot be told apart from a person at the computer, so the guide explains it instead.
- **On Windows, system tools come only from `System32`,** not from `PATH`. Nobody should need a different `ping`, and
  looking along `PATH` starts in the current folder.
- **IPv6 webhooks are allowed by range, not refused by range.** Public addresses all come from `2000::/3`, so a new or
  forgotten private range is refused without anybody having to list it.
- **The answer to a badly formed request no longer contains the value that was sent.** Programs that read that part of
  a 422 answer from the monitoring API will not find it any more.
