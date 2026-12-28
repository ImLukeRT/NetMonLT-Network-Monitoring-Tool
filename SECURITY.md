# Security

## Reporting a problem

Please report it privately: on GitHub, open the **Security** tab and choose **Report a vulnerability**. If that
button is missing, open an issue that only asks for a private way to talk, with no details in it.

Say what you did, what happened, and which version you used. This is a student project maintained by one
person, so there is no promised response time and no reward, but every report will be read.

Please test only against your own copy. The simulated demo (`uv run netmonlt`) needs no network.

## Which versions are supported

Only the latest release. The Windows app does not update itself, so check the
[Releases page](https://github.com/ImLukeRT/NetMonLT-Network-Monitoring-Tool/releases).

## What NetMonLT promises

- It contacts only devices you list, one address each, and in real mode only those you mark as yours to monitor.
- Without accounts it answers only the computer it runs on. With accounts, everybody signs in.
- Secrets are not written to files, the database, the log or any answer.
- The public demo mode cannot be changed by visitors and cannot monitor anything real.

A way around any of these is a vulnerability. The reasoning, and the risks that remain, are in
[docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).
