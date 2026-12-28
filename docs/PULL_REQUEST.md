# Pull request summary: NetMonLT 2.0 (`v2` into `main`)

[Back to the README](../README.md) · [All documentation](README.md)

Text for the pull request. It has not been opened, nothing has been released, and nothing has been deployed.

## What this does

NetMonLT can now be used without a terminal, and still works from the command line and YAML files as before.

| Area | What is new |
|---|---|
| Documentation | README cut from 1,244 lines to about 140. The detail is in `docs/` |
| Easy setup | First-run page (demo or my devices), and a settings page with errors beside each field |
| Windows app | `NetMonLT.exe` with a tray icon, built and checked by GitHub Actions |
| Public demo | Read-only, simulated, rate limited, with a small Docker image and a deployment guide |
| Alerts | Discord and webhook messages, and new-device alerts from this computer's ARP table |
| Accounts | Optional, with viewer and operator roles |
| Security checks | Threat model, security policy, and CodeQL, package, workflow and secret scans |
| Learning | `docs/LEARN.md`: every module, 25 interview questions, two features to build |

Everything new is off by default, and simulated in the demo. There is still no scanning.

## What existing users may notice

- **Other computers can no longer read the dashboard without an account.** Before, `--host 0.0.0.0` was enough.
  Now NetMonLT refuses to start that way until an account exists.
- With incident changes, the recorded name is the account's when signed in.
- New packages: argon2-cffi always, and keyring, pystray and Pillow for the Windows app only.

## How it was tested

- 2026 automated tests and ruff, on Ubuntu and Windows in GitHub Actions. They use no network.
- A clean clone: `uv sync` and `uv run netmonlt`, plain `pip install -e .`, ruff and the whole test suite (Linux).
- The built `.exe` was started on a GitHub Windows machine: it served the demo, handed over to the first copy
  when started twice, and signed in with an account.
- The Docker image was run with no network and a read-only disk, and refused a write.
- The setup, settings, alert and sign-in pages were driven in Chromium.

## Audit

The whole branch was reviewed again afterwards, as if somebody else had written it. It was done by the same AI assistant,
so it is not independent. [AUDIT.md](AUDIT.md) lists 14 confirmed findings with how to reproduce each.

- **Fixed:** 13. One was high: on Windows, a file called `ping.exe` in the program's folder would have been run. Eight were
  medium, for example messages that stopped after a pause, a refused account change that still changed the password, and
  real measurements that could join the simulated history. Four were low. Each high and medium fix has a test that
  fails without it.
- **Still open:** 1, low. If a web server is put in front without passing on `Host` and the visitor's address,
  NetMonLT cannot tell its visitors from somebody at the computer. The right setup is documented.

## Not tested on real hardware

- **The `ping.exe` fix:** tested on GitHub's Windows machine with planted files, but not with a real download folder.
- **Windows app:** double-clicking it, the tray icon and its menu, the SmartScreen warning, and saving a secret in
  Credential Manager on a real Windows desktop.
- **Messages:** no message was sent to a real Discord channel or webhook.
- **New devices:** no real network's ARP table was used, only examples of the output.
- **HTTPS:** the Caddy and nginx instructions were not tried with a real domain.
- **Public demo:** not deployed anywhere.
- **Monitoring:** real switches, routers, QoS devices, Wi-Fi adapters and a real outage, as before.
- **Browsers:** Firefox, Safari and Edge.

## Not finished, or needs you

1. **A release.** Merge first, then push a tag such as `v2.0.0`. The workflow makes a *draft* release with the `.exe`
   and its SHA-256, for you to check and publish. That job has never run, because no tag was pushed.
2. **Private vulnerability reporting** is off on GitHub. `SECURITY.md` sends people there: turn it on in Settings,
   under Security.
3. **The README's section on AI-assisted development** is written as if by you. Check that every word is true.
4. **The two features in `docs/LEARN.md`** are left for you on purpose.
5. The Windows app is not code-signed, so Windows will warn about it.
6. One package has a known weakness with no fix yet (Pillow, CVE-2026-137940). It is not reachable from NetMonLT.
   See [the threat model](THREAT_MODEL.md).
