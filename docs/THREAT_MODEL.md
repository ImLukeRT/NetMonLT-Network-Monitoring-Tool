# Threat model

[Back to the README](../README.md) · [All documentation](README.md)

What could go wrong, what stops it, and what is left. It uses STRIDE, a checklist of six kinds of threat:
**S**poofing, **T**ampering, **R**epudiation, **I**nformation disclosure, **D**enial of service and
**E**levation of privilege.

It was written by the same assistant that wrote most of the code, so it is a self-assessment. Nobody
independent has tested or reviewed NetMonLT.

## What is worth protecting

1. **The network being monitored.** NetMonLT must not become a way to probe or attack it.
2. **Secrets:** SNMPv3 passwords, webhook addresses, account passwords.
3. **What it knows about the network:** device names and addresses, when things are down, which devices appear.
4. **Honest records:** checks, alerts and incident write-ups.

## Who might attack, and where they stand

```mermaid
flowchart LR
    subgraph outside["Not trusted"]
        web["Other websites<br/>in your browser"]
        lan["Others on<br/>your network"]
        dev["A monitored device<br/>that is hostile"]
        demo["Visitors to the<br/>public demo"]
    end
    subgraph pc["Your computer"]
        gate["Login gate and<br/>change checks"] --> app["Pages and API"]
        app --> db[("Database files")]
        app --> file["Device file"]
        app --> store["System password store"]
        poll["Checks: ping, SNMP"] --> db
    end
    web --> gate
    lan --> gate
    demo --> gate
    dev -->|"replies"| poll
    poll -->|"only listed devices"| dev
    app -->|"HTTPS only"| hook["Discord or webhook"]
```

Trusted: you, your account on the computer, the operating system, and the packages NetMonLT is built from.
**Somebody who can use your account on the computer can do anything NetMonLT can.** Login protects the web page,
not the files.

## Spoofing: pretending to be somebody else

| Threat | What stops it | What is left |
|---|---|---|
| Another computer opens the dashboard | Without accounts, only this computer is answered, and starting on an open address is refused | A web server you put in front makes strangers look local. The guide says to add an account first |
| A website points its own name at your computer (DNS rebinding) | Without accounts, the address must be `localhost`. With them, the cookie belongs to another name | |
| Guessing a password | Argon2id, 12 characters or more, limits per visitor and per name | The limits reset on restart. No two-factor login |
| Stealing or planting a session | Random 256-bit tokens stored as hashes, `HttpOnly`, a new session at every sign-in | Plain HTTP can be read on the network. HTTPS has to be added |
| A fake device answers a ping | | Ping proves that something answered, not what. SNMPv3 checks the device's key, but proves nothing about a device that only answers pings |
| A device copies a known hardware address | | It will not be shown as new. This is documented |

## Tampering: changing what should not be changed

| Threat | What stops it | What is left |
|---|---|---|
| A website makes your browser send a change (CSRF) | Changes must be JSON, come from this site, and carry a token only the page holds | |
| Script hidden in a device name or note (XSS) | Text is inserted as text, never as HTML. The content security policy runs only this program's own scripts | |
| SQL injection | Values are always parameters. A test lists every piece of text that goes into a query | |
| A crafted device file | Read with a safe YAML loader, unknown keys refused, sizes and ranges checked | |
| Damaging the device file while saving | Checked in full first, backed up, then replaced in one step. Hand-edited files are not replaced without asking | |
| Changing the public demo | Every write is refused before other code runs, and again by the monitor itself | |
| Swapping the Windows program for another | A published SHA-256 | It is not code-signed. Somebody who controls the GitHub account could replace both |
| A malicious package or build step | Exact versions with hashes, build actions pinned to a commit, no build cache for releases | A bad version accepted into the lock file would be trusted |

## Repudiation: denying having done something

| Threat | What stops it | What is left |
|---|---|---|
| "I did not close that incident" | Every action is kept in the incident's timeline with its time and, with accounts, the signed-in person's name. Nothing is deleted | Without accounts the name is only what was typed. Anyone with the database file can edit it |
| Somebody tried to break in | Sign-ins and failures are logged with the address they came from | No alert is raised for them |

## Information disclosure: learning what is private

| Threat | What stops it | What is left |
|---|---|---|
| Reading secrets from files, the log or answers | They come from the environment or the system's password store. Errors never repeat what was typed | Other programs running as you can read both places |
| Reading passwords from a stolen copy | Argon2id hashes in a file only its owner can read (not enforced on Windows) | |
| Tracking people through hardware addresses | Stored only as keyed hashes, shown masked | The key is in the same file, so a determined holder of the file can test guesses |
| Learning about the network from messages | Messages have the device's name but not its address | The service you choose can read them |
| Eavesdropping on SNMP | SNMPv3 with SHA-2 and AES only | `authNoPriv` can be chosen, which does not encrypt |
| The dashboard shown inside another site (clickjacking) | Framing is refused | |

## Denial of service: making it stop

| Threat | What stops it | What is left |
|---|---|---|
| A slow or silent device holds everything up | Time limits on every check, and separate loops for each kind of monitoring | |
| A hostile device sends huge or endless answers | Limits on rows, sizes and time | Parsing is done by pysnmp and pyasn1, so their weaknesses count (one was found, see below) |
| Large or many requests | Bodies are limited to 256 KB. The demo has a rate limit and a memory limit | The normal mode has no general rate limit for signed-in people |
| Using up memory with sign-ins | Two password checks at a time, after the attempt limits | |
| Locking the owner out by failing on purpose | The limit for each name is generous and refills | Somebody determined could still make you wait |
| The disk fills up | | History is never pruned |
| NetMonLT overloads your network | At least 5 seconds between checks, 3 pings each, only listed devices | |

## Elevation of privilege: gaining more than was given

| Threat | What stops it | What is left |
|---|---|---|
| A viewer makes changes | The role is checked before any route runs, again by the monitor, and read from the database each time | |
| A new route is added without a check | The gate refuses anything it does not know | |
| Making NetMonLT fetch private addresses through a webhook (SSRF) | Public addresses only, checked once and then connected to directly, no redirects | |
| Running commands through a device's address | Addresses are checked, passed as one argument with no shell, and cannot start with a dash | |
| A fake `ping.exe` or `wlanapi.dll` placed beside the program | On Windows these come only from `System32` | Windows loads some libraries from a program's own folder before it starts, so keep `NetMonLT.exe` in a folder of its own |
| Breaking out of the demo container | An unprivileged user, a read-only disk, no capabilities, no network | |
| A pull request misuses the build's permissions | Read-only by default. Only the release job, and only for a tag, can write | |

## What the scans found

Run on 28 December 2026 on the `v2` branch. The same scans run in GitHub Actions on every push and every
week ([security.yml](../.github/workflows/security.yml)), except Bandit, whose rules ruff now applies.

| Found by | Finding | What was done |
|---|---|---|
| pip-audit | pyasn1 0.6.4: four ways a crafted message uses excessive CPU (CVE-2026-119194 to 119197). It decodes SNMP replies, so a hostile monitored device could have used them | **Fixed:** 0.6.5, now also the minimum |
| pip-audit | opentelemetry-api 1.45.1: slow handling of a crafted header (CVE-2026-126360). It comes with FastAPI, which only reads that header when tracing is set up, so it could not be reached by default | **Fixed:** 1.46.2, and FastAPI's tracing is now switched off |
| pip-audit | Pillow 13.0.0: a crash in ImageMath with a crafted image (CVE-2026-137940) | **Open:** there is no fixed version yet. NetMonLT never opens images from elsewhere or uses ImageMath; it only draws its own icon. Ignored by number in the scan, so remove that once a fix exists |
| zizmor | The release build could have used a cache left by an earlier run | **Fixed:** no cache for that build |
| gitleaks | Two possible keys in the history | **Not secrets:** they are the names of environment variables, in tests. Allowed by a narrow rule |
| Bandit and ruff | 18 queries that are put together from pieces | **Reviewed:** the pieces are constants. A test now keeps it that way |
| Bandit and ruff | Programs started by NetMonLT | **Reviewed:** fixed commands without a shell, with checked addresses |
| CodeQL | Four places where an error's text is shown to the person | **Harmless:** each text is a sentence written in the code. Unexpected errors show only "Internal Server Error", which is tested |
| CodeQL | A pattern in the webhook address check that could be slow with repeated text | **Harmless:** the length is limited first. The longest address takes well under a millisecond, and speed is tested |

## Biggest risks left

1. No built-in HTTPS, so using it from other computers is only as safe as the web server in front.
2. The Windows program is not signed.
3. Nobody independent has reviewed it.
