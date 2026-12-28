# Putting the demo on the internet

[Back to the README](../README.md) · [All documentation](README.md)

`--public-demo` runs the simulated demo so that strangers can look at it safely. This guide covers
only that mode. **Do not put your own monitoring on the internet.**

No public copy is running yet: this describes how to start one.

## What the mode guarantees

- **Read-only.** Every request that is not a plain read is refused before any other code sees it. The
  monitoring code refuses changes by itself as well, and no page contains the token a change needs.
- **Real monitoring is impossible.** It always runs the built-in demo. It cannot be combined with an
  inventory, the settings page or app mode, and its start-up code contains nothing that could ping
  or poll a device. The container below runs with no network access of its own.
- **Nothing is stored.** The database is in memory. The demo starts again every 30 minutes, so memory
  use stays small and each visitor soon sees the scripted outage.
- **Visitors are limited** to about 15 requests a second each (a dashboard makes about 3), in bursts of
  up to 90, and at most 300 connections are served at once.
- **Browsers are told** to run only the demo's own scripts and never to show it inside another site.

## Try it on your own computer

```bash
docker build -t netmonlt-demo .
docker run --rm -p 127.0.0.1:8000:8000 --read-only --cap-drop ALL \
  --security-opt no-new-privileges --memory 256m netmonlt-demo
```

Open <http://127.0.0.1:8000>. The image is about 100 MB, runs as a user with no rights, and needs
about 45 MB of memory. Without Docker, `uv run netmonlt --public-demo` does the same.

## On a server, with HTTPS

You need a Linux server with Docker, and a domain name that points at it. Caddy sits in front: it gets
and renews the HTTPS certificate by itself. Put these two files in a folder on the server, next to a
copy of this repository called `netmonlt`.

`compose.yaml`:

```yaml
services:
  demo:
    build: ./netmonlt
    command: ["--trusted-proxies", "172.30.0.0/24"]   # so visitors are told apart, see below
    read_only: true
    cap_drop: [ALL]
    security_opt: ["no-new-privileges:true"]
    mem_limit: 256m
    pids_limit: 100
    restart: unless-stopped
    networks: [inside]                                # reachable only by Caddy
  caddy:
    image: caddy:2-alpine
    restart: unless-stopped
    ports: ["80:80", "443:443"]
    volumes: ["./Caddyfile:/etc/caddy/Caddyfile:ro", "caddy_data:/data"]
    networks: [inside, outside]
networks:
  inside:
    internal: true                                    # the demo cannot reach the internet
    ipam: {config: [{subnet: 172.30.0.0/24}]}
  outside:
volumes:
  caddy_data:
```

`Caddyfile` (use your own domain):

```
demo.example.com {
    reverse_proxy demo:8000
}
```

Start it with `docker compose up -d --build`. To update, pull the new code and run that again.

**Why `--trusted-proxies` matters.** Behind Caddy, every visitor appears to come from Caddy's address,
so they would share one allowance. This option says which address may report the real one. Name only
your own proxy's network: anyone allowed here could pretend to be anyone.

On a hosting service that builds a `Dockerfile` for you, point it at this repository and port 8000. Add
`--trusted-proxies` only if the service documents its proxy's addresses. Without it the demo is still
safe, but visitors share one allowance.

## Before you share the link

- `curl -i -X POST https://demo.example.com/api/incidents/1/acknowledge` answers **403**.
- `curl -sI https://demo.example.com/` shows `content-security-policy` and
  `strict-transport-security`.
- The page says it is a public, read-only demo.
- The server gets security updates, and only ports 80, 443 and your SSH port are open.

## What this does not do

It does not stop a large attack on the server itself: the limits protect the program, not the network
connection. If that matters, use a host or a service in front that offers such protection.

**Tested:** the image was built and run with the options above and with no network at all, and
its writes were tried, on Linux. **Not tested:** the Caddy setup on a real server with a real domain.
