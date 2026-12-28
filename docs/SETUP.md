# Setting it up in the browser

[Back to the README](../README.md) · [All documentation](README.md)

```powershell
uv run netmonlt --app
```

This opens NetMonLT in your browser and keeps everything in your own user folder, so there is no
file to edit and no `--inventory` to pass. The first page asks one question:

- **Try the demo:** seven simulated devices with a scripted outage. Nothing on your network is
  contacted.
- **Add my devices:** opens Settings, where you list each device. Nothing is contacted until you
  save, and only the devices you listed are ever contacted.

![The first page: try the demo, or add my devices](images/setup.png)

You can switch between the two later. They have separate databases, so simulated and real history
are never mixed.

## The settings page

It covers devices, how often to check, the quality grades, when an alert is raised, incidents and
this computer's own Wi-Fi. For each real device you must tick **I own or have permission to
monitor this**. A mistake is shown beside the field it is about, and nothing is saved until
everything is right. A saved change takes effect at once.

Removing or renaming a device deletes its stored checks and alerts, because history is stored by
name. The page says which devices are affected and asks first. Incident records are kept.

## Where your files are

| System | Folder |
|---|---|
| Windows | `%LOCALAPPDATA%\NetMonLT` |
| macOS | `~/Library/Application Support/NetMonLT` |
| Linux | `~/.local/share/netmonlt` (or `$XDG_DATA_HOME/netmonlt`) |

`devices.yaml` is an ordinary inventory in the [same format](CONFIGURATION.md) as always. You can
edit it by hand or pass it to `--inventory`. Set `NETMONLT_HOME` to use another folder.

## How your file is protected

- The new settings go through the same validation as a file read from disk, before anything is
  written.
- The old file is copied to a `backups` folder beside it. The newest 20 copies are kept.
- The new file is written separately and then swapped in, so a crash cannot leave half a file.
- A file you wrote or edited yourself is only replaced if you agree, because rewriting it loses
  your comments and layout. NetMonLT recognises its own files by a checksum in their first lines.
- If the file changed after you opened the page, saving is refused and nothing is lost.
- If the new settings cannot be started, the old file is put back and monitoring carries on.

SNMP and QoS blocks, simulation profiles and any setting the page does not show are kept as they
are. To set those up, edit the file.

## Editing a project file from the browser

`--settings` adds the same page to a normal run. It is off unless you ask for it:

```powershell
uv run netmonlt --inventory config/devices.real.yaml --settings
```

## Who can use it

Only this computer, and once there are [accounts](ACCOUNTS.md) only an operator: another computer gets "Settings can only be opened on the
computer running NetMonLT". Each change also needs a random token that only the page itself
contains, so another website cannot make the change for you.
