"""Sending one message to one webhook, without being tricked into sending it somewhere else.

A webhook address is typed in by a person, so this treats it as something that could be wrong or
hostile. Server-side request forgery (SSRF) is making a server fetch an address its attacker chose,
usually one only the server can reach, such as a router's admin page. To prevent it:

  * only https on the standard port, with a normal host name, and no user name or password;
  * the name is looked up once, every address it has must be a public one, and the connection goes
    to an address that was checked (a second look-up could give a different, private answer);
  * the certificate must match the name;
  * redirects are not followed, no proxy settings are used, and little of the answer is read.

Errors say what went wrong but never contain the address, because the address is a secret.
"""

import contextlib
import http.client
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

CONNECT_TIMEOUT_S = 5.0
TOTAL_TIMEOUT_S = 10.0
MAX_URL_LENGTH = 1024
_HOST_RE = re.compile(
    r"(?=.{4,253}\Z)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]")
_DISCORD_HOSTS = {"discord.com", "discordapp.com", "ptb.discord.com", "canary.discord.com"}
_DISCORD_PATH = re.compile(r"/api(/v\d{1,2})?/webhooks/\d{5,25}/[A-Za-z0-9_-]{20,200}")
# Addresses that carry another address inside them and could smuggle in a private one.
_WRAPPERS = [ipaddress.ip_network(n) for n in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16",
                                               "2001::/32", "::/96")]
_PUBLIC_IPV6 = ipaddress.ip_network("2000::/3")  # every public IPv6 address so far is in here
_OLD_RELAYS = ipaddress.ip_network("192.88.99.0/24")  # led to whichever 6to4 relay was nearest


class WebhookError(Exception):
    """Not delivered. `retry` says whether trying again later could help; `after_s` is how long
    the service asked us to wait."""

    def __init__(self, message: str, *, retry: bool = False, after_s: float | None = None):
        super().__init__(message)
        self.retry, self.after_s = retry, after_s


class AddressError(ValueError):
    """The webhook address itself is not acceptable. The message never repeats it."""


@dataclass(frozen=True)
class Target:
    host: str
    path: str

    def __repr__(self) -> str:
        return "Target(<hidden>)"


def parse_address(url: str, channel: str) -> Target:
    """Check an address without contacting anything."""
    if not isinstance(url, str) or len(url) > MAX_URL_LENGTH or not url.isascii() \
            or re.search(r"[\x00-\x20\x7f\\]", url):
        raise AddressError("That is not a web address. Copy the whole address from the service.")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise AddressError("That is not a web address. Copy the whole address from the "
                           "service.") from None
    if parts.scheme != "https":
        raise AddressError("The address must start with https:// so that messages are encrypted.")
    if parts.username is not None or parts.password is not None:
        raise AddressError("The address must not contain a user name or password.")
    if port not in (None, 443):
        raise AddressError("The address must use the normal https port (443).")
    host = (parts.hostname or "").rstrip(".")
    if not _HOST_RE.fullmatch(host):
        raise AddressError("The address must contain a full name such as hooks.example.com, not an "
                           "IP address or a name on your own network.")
    if channel == "discord" and not (
            host in _DISCORD_HOSTS and _DISCORD_PATH.fullmatch(parts.path)):
        raise AddressError(
            "That is not a Discord webhook address. In Discord, open the channel's settings, then "
            "Integrations, then Webhooks, and choose Copy Webhook URL.")
    return Target(host, (parts.path or "/") + (f"?{parts.query}" if parts.query else ""))


def is_public(address: str) -> bool:
    """Whether an address is on the public internet, looking inside wrapped ones."""
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip not in _PUBLIC_IPV6 or any(ip in network for network in _WRAPPERS):
            return False
    if ip in _OLD_RELAYS:
        return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def _resolve(host: str) -> list[str]:
    """The checked addresses of a host. Raises WebhookError unless every one is public."""
    try:
        found = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise WebhookError("the service's name could not be found. Check the internet connection "
                           "and the address", retry=True) from None
    addresses = list(dict.fromkeys(info[4][0] for info in found))
    if not addresses or not all(is_public(a) for a in addresses):
        raise WebhookError("the address leads to a private network, so nothing was sent")
    return addresses


class _PinnedConnection(http.client.HTTPSConnection):
    """Connects to an address that was already checked, while verifying the host's certificate."""

    def __init__(self, host: str, addresses: list[str], context: ssl.SSLContext):
        super().__init__(host, 443, timeout=CONNECT_TIMEOUT_S, context=context)
        self._addresses, self._tls = addresses, context
        self._limit: threading.Timer | None = None
        self._guard: socket.socket | None = None

    def connect(self) -> None:
        end = time.monotonic() + TOTAL_TIMEOUT_S
        failure: OSError = TimeoutError()
        for address in self._addresses[:3]:  # the first may be IPv6 on a network without it
            left = end - time.monotonic()
            if left <= 0:
                raise failure
            try:
                plain = socket.create_connection((address, 443), min(CONNECT_TIMEOUT_S, left))
                break
            except OSError as exc:
                failure = exc
        else:
            raise failure
        # A socket timeout starts again with every byte received, so a service that answers one
        # byte at a time could hold us for ever. This ends the whole exchange after a fixed time.
        self._guard = plain.dup()  # still valid after TLS takes the original over
        left = max(0.0, end - time.monotonic())
        self._limit = threading.Timer(left, _hang_up, [self._guard])
        self._limit.daemon = True
        self._limit.start()
        try:
            self.sock = self._tls.wrap_socket(plain, server_hostname=self.host)
        except BaseException:
            plain.close()
            raise

    def close(self) -> None:
        if self._limit is not None:
            self._limit.cancel()
            self._limit = None
        if self._guard is not None:
            self._guard.close()
            self._guard = None
        super().close()


def _post(host: str, addresses: list[str], path: str, body: bytes) -> tuple[int, str | None]:
    """One POST. Returns (status code, Retry-After header)."""
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    connection = _PinnedConnection(host, addresses, context)
    try:
        connection.connect()
        connection.request("POST", path, body, {
            "Content-Type": "application/json", "User-Agent": "NetMonLT", "Connection": "close"})
        response = connection.getresponse()
        return response.status, response.getheader("Retry-After")
    finally:
        connection.close()


def _hang_up(sock: socket.socket) -> None:
    with contextlib.suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)


Poster = Callable[[str, list[str], str, bytes], tuple[int, str | None]]


def send(target: Target, payload: dict[str, Any], *,
         resolve: Callable[[str], list[str]] = _resolve, post: Poster = _post) -> None:
    """Deliver `payload` as JSON, or raise WebhookError."""
    body = json.dumps(payload).encode("utf-8")
    addresses = resolve(target.host)
    try:
        status, retry_after = post(target.host, addresses, target.path, body)
    except ssl.SSLCertVerificationError:
        raise WebhookError("the service's security certificate is not valid") from None
    except (TimeoutError, OSError, http.client.HTTPException):
        raise WebhookError("the service did not answer", retry=True) from None
    if 200 <= status < 300:
        return
    if status == 429:
        wait = float(retry_after) if retry_after and re.fullmatch(r"\d{1,6}(\.\d+)?",
                                                                  retry_after) else None
        raise WebhookError("the service asked for fewer messages", retry=True, after_s=wait)
    if status >= 500:
        raise WebhookError(f"the service has a problem (code {status})", retry=True)
    if 300 <= status < 400:
        raise WebhookError("the service sent a redirect, which is not followed. Check the address")
    if status in (401, 403, 404, 410):
        raise WebhookError(f"the service does not accept this address any more (code {status}). "
                           "Create a new webhook there")
    raise WebhookError(f"the service refused the message (code {status})")
