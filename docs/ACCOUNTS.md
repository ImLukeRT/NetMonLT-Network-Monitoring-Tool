# Accounts and use from other computers

[Back to the README](../README.md) · [All documentation](README.md)

**Out of the box there is no login, and NetMonLT answers only the computer it runs on.** Other
computers are refused, and it will not start on an address they could reach.

Add an account when somebody else uses the same computer, or when you want to open the dashboard from
another one. From then on **everybody signs in, on this computer too**.

## Roles

| | Viewer | Operator |
|---|---|---|
| See the dashboard, incidents and history | Yes | Yes |
| Work on incidents, approve or ignore new devices | No | Yes, from any computer |
| Change devices, settings, passwords for services, and accounts | No | Yes, only on the computer running NetMonLT |

In real mode, incident changes also have to be switched on in the settings, as before.

## Adding accounts

On the [settings page](SETUP.md), under **People who can sign in**. The first account has to be an
operator. Passwords need 12 to 128 characters: a few unrelated words are both strong and memorable.

Or from the command line, with the same `--app` or `--db` options you start NetMonLT with. The password is
asked for, and is never an option on the command line, where other programs could see it:

```bash
uv run netmonlt --app --add-user luke                  # an operator
uv run netmonlt --app --add-user guest --role viewer
uv run netmonlt --app --list-users
uv run netmonlt --app --remove-user guest
```

**Forgotten a password?** An operator can set a new one: run `--add-user` again with the same name. In the
Windows app, quit it and delete `netmonlt-accounts.db` from `%LOCALAPPDATA%\NetMonLT`. That removes every
account, so NetMonLT is then open to this computer only, and you can add accounts again. Anyone who can
use your Windows account could do the same: login protects the web page, not the files.

## Using it from another computer

**NetMonLT does not encrypt connections itself.** Over plain `http://`, others on the network could read your
password and take over your session. The sign-in page warns about this. Put a web server that does HTTPS in
front, on the same computer. With [Caddy](https://caddyserver.com), the whole `Caddyfile` is:

```
monitor.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

1. **Add an account first.** Without one, NetMonLT cannot always tell that requests come through a web server
   on the same computer, and might treat strangers as you.
2. Leave NetMonLT on its default address, `127.0.0.1`, so the only way in is through HTTPS.
3. Start it as usual, then open `https://monitor.example.com`.

Other web servers must pass on the original `Host` header (`proxy_set_header Host $host;` in nginx) and set
`X-Forwarded-For` and `X-Forwarded-Proto`. If yours runs on a different computer, start NetMonLT with
`--host` and name it: `--trusted-proxies 192.168.1.2`. Only a named proxy, or one on this computer, is
believed about who a visitor is.

If a web server on this computer passes on neither of these (nginx does not unless told to), NetMonLT cannot tell its
visitors from you. Without an account that lets anybody in. With one, an operator elsewhere can also change settings.

A VPN to your home network is a good alternative to opening anything to the internet.

## How it is protected

- **Passwords** are stored as Argon2id hashes (64 MB of memory and 3 passes each), which makes guessing from a
  stolen file slow. An unknown name takes as long as a wrong password and gets the same answer.
- **Sessions** are 256-bit random tokens. Only their SHA-256 is stored. They end after 12 idle hours (an open
  dashboard counts as use) or 7 days, and at once when the password changes or the account is removed. Every
  sign-in starts a new one.
- **The cookie** is `HttpOnly` (scripts cannot read it) and `SameSite=Lax`. Over HTTPS it is also `Secure` and
  uses the `__Host-` prefix.
- **Changes** also need a token from the page itself, tied to that session, and must come from this site
  (CSRF protection). A role is checked before any page or API code runs, and anything new needs a login unless
  it is explicitly listed as public.
- **Incident records name the signed-in person,** whatever the request claims. Settings changes are not recorded.
- **Guessing is slowed:** 6 attempts, then one every 30 seconds for each visitor, and a looser limit for each
  name across all visitors. The second limit means somebody could make you wait by failing on purpose.

## What it does not do

There is no two-factor login and no "forgotten password" email. The limits on guessing are kept in memory, so restarting NetMonLT resets them.
