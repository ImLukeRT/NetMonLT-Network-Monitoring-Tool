# Progress on the v2 branch

Where the work is, so anyone (or a later session) can pick it up.

| Phase | Status |
|---|---|
| 1. README and docs | Done |
| 2. Easy setup (first run, settings) | Done |
| 3. Windows app | Done |
| 4. Live demo (read-only) | Done (not deployed) |
| 5. Alerts by webhook, new-device alerts | Done |
| 6. Login and roles | Done |
| 7. Security checks | Done |
| 8. Teach me | Done |
| FINISH: clean clone, screenshots, pull request summary | Done |
| Queued after FINISH: audit (docs/AUDIT.md) and fixes | Done |

## The queued audit (done: see docs/AUDIT.md)

1. Audit the branch as if someone else wrote it: bugs, half-finished features, confusing screens,
   dead code, weak tests, and untrue claims in the docs.
2. Security review: login and sessions, every write endpoint, input validation, XSS, CSRF, SSRF,
   path traversal, secret handling, the installer, Docker, CI permissions and dependencies. Try to
   break the read-only demo mode.
3. Record confirmed findings only in `docs/AUDIT.md`: severity, file and line, how to reproduce,
   status.
4. Fix critical and high first, then medium. Each fix gets a test that fails without it, and its
   own commit. Run ruff and all tests.
5. Update the pull request summary: fixed, still open, not tested on real hardware.

## How to work on it

- Stay on `v2`. Never weaken a test. No secrets, no invented results.
- `uv run ruff check .` and `uv run pytest -q` (or `uv run --with pytest-xdist pytest -q -n 4`,
  about twice as fast) must pass before each commit.
- Decisions and their reasons are in [DECISIONS.md](DECISIONS.md).

## Log

- **Phase 1.** README cut from 1,244 lines to about 120. Every section moved to its own file in
  `docs/` with its content kept. Old repository URLs replaced. The README said 1,459 tests; the
  suite had 1,518. A test now fails if the stated number is wrong.
- **Phase 2.** `netmonlt --app` sets everything up in the browser; `--settings` adds the same page to
  a normal run. New: `webapp.py` (outer app), `runtime.py` (swaps the monitor), `settings.py`,
  `config_file.py`, `access.py`, `paths.py`, and an `alerts:` block for the loss and latency limits.
- **Phase 3.** `desktop.py` is the app (`netmonlt-app`, or `NetMonLT.exe`). PyInstaller recipe and a
  check of the built program in `packaging/`. `.github/workflows/windows-app.yml` builds and checks it
  on Windows, and makes a draft release for a version tag. No tag has been pushed. Secrets can be
  kept in Windows Credential Manager through `secret_store.py`. Version is now 2.0.0.
- **Phase 4.** `--public-demo` (see `docs/DEPLOY.md`), `security.py` (headers for every mode; read-only
  and rate limits for the demo), `Dockerfile` and a CI job that runs the image with no network. The
  Windows workflow from phase 3 passed on GitHub, including running the built `.exe`.
- **Phase 5.** `webhook.py` (one safe HTTPS post), `notify.py` (queue and retries), `neighbours.py` (ARP
  table), `docs/ALERTS.md`. Found and fixed an older bug on the way: after a device was removed, SQLite
  reused its alert numbers, so the next real outage could raise no incident (`tests/test_alert_ids.py`).
- **Between phases, as asked.** HEAD works wherever GET does; new app icon.
- **Phase 6.** `accounts.py`, `login.py` (the gate), `docs/ACCOUNTS.md`. Without accounts only this computer is
  answered, and `--host` on an open address is refused. With accounts everybody signs in.
- **Phase 7.** `docs/THREAT_MODEL.md`, `SECURITY.md`, `.github/workflows/security.yml` (CodeQL, packages, workflows,
  secrets), Dependabot. Fixed: two packages with known weaknesses, a release build that could use an old cache,
  incident records that trusted the name in the request, and FastAPI's tracing left on. One package weakness
  (Pillow) has no fix yet and cannot be reached from NetMonLT.
- **Phase 8.** `docs/LEARN.md`. The two features left for Luke are an availability figure and a CSV download of the
  alerts. They are deliberately not built: do not add them.
- **FINISH.** A clean clone works with `uv` and with plain `pip`, screenshots retaken from the simulated demo, and
  `docs/PULL_REQUEST.md` written. The pull request itself has not been opened.
- **Audit.** 14 confirmed findings in `docs/AUDIT.md`: 13 fixed (one high, eight medium, four low), one low one accepted and
  documented. Nothing is half done. What is left needs a person: see "Not finished, or needs you" in
  `docs/PULL_REQUEST.md`.
