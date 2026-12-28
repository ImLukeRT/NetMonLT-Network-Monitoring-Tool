# The Windows app

[Back to the README](../README.md) · [All documentation](README.md)

`NetMonLT.exe` is the whole program in one file. Nothing is installed, and it needs neither
Python nor administrator rights.

1. Download `NetMonLT.exe` from the project's
   [Releases page](https://github.com/ImLukeRT/NetMonLT-Network-Monitoring-Tool/releases).
2. Double-click it. Your browser opens with the [setup page](SETUP.md).
3. An icon appears near the clock (it may be behind the small arrow).

| Tray menu | What it does |
|---|---|
| **Open NetMonLT** | Opens the dashboard. Double-clicking the icon does the same. |
| **Pause monitoring** / **Resume monitoring** | Stops or restarts all checking. The dashboard still shows the history and says that it is paused. |
| **Quit** | Stops monitoring and closes the program. Closing the browser tab does not. |

## "Windows protected your PC"

Windows shows this because the program is not code-signed: a signing certificate costs money, and
this is a student project. Only continue (**More info**, then **Run anyway**) if you downloaded it
from the Releases page above and its checksum matches. In PowerShell, in the download folder:

```powershell
(Get-FileHash .\NetMonLT.exe).Hash
Get-Content .\NetMonLT.exe.sha256
```

The two long values must be the same (capital letters do not matter). The checksum shows the file
was not damaged or swapped after it was built. It does not prove who built it.

Move `NetMonLT.exe` out of Downloads into a folder of its own. Windows can load libraries it finds beside a
program, and Downloads is where unwanted files arrive.

## Where things are kept

- Your devices, history and log: `%LOCALAPPDATA%\NetMonLT`. To remove everything, quit the program
  and delete that folder and the `.exe`.
- SNMPv3 passwords: Windows Credential Manager, under **Windows Credentials**, in entries that name
  `NetMonLT`. You type them on the settings page. They are never written to a file or the log, and
  the page never shows them again. Delete those entries there too when removing the program.

## If something goes wrong

- **It uses another port.** If 8000 is busy, the next free port is used. The tray icon always opens
  the right page.
- **Nothing seems to happen.** It is probably already running: look for the icon near the clock.
  Starting it a second time just opens the browser at the running copy.
- **It says it could not start.** `%LOCALAPPDATA%\NetMonLT\logs\netmonlt.log` has the details.

## Building it yourself

On Windows, from the project folder:

```powershell
uv run --group build --extra desktop --extra snmp pyinstaller packaging/netmonlt.spec
uv run python packaging/smoke_test.py dist/NetMonLT.exe
```

GitHub Actions does the same on every push to `main`, and runs the built program before keeping
it. Pushing a tag that matches the version (for example `v2.0.0`) also creates a **draft** release
with the program and its checksum. A person then checks it and publishes it.

The program contains Python and the libraries listed in `pyproject.toml`, each under its own
licence. One of them, pystray, is LGPL; its source is at <https://github.com/moses-palmer/pystray>.
