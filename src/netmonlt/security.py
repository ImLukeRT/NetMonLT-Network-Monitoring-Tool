"""Protection that applies to every request, whatever page or API it is for.

  * SecurityHeaders: tells the browser to run only this program's own scripts, never to show the
    pages inside another site, and never to guess file types;
  * BodyLimit: refuses oversized request bodies;
  * RateLimit: a per-visitor allowance, for when strangers can reach it;
  * HeadAsGet: answers HEAD wherever GET works;
  * ReadOnly: refuses every request that is not a plain read, for the public demo.

They are plain ASGI wrappers so they also cover the monitoring app and the static files, and cannot
be skipped by a route that forgets something.
"""

import base64
import hashlib
import ipaddress
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_DASHBOARD = Path(__file__).parent / "templates" / "dashboard.html"
# FastAPI can report requests and errors to a tracing service if the computer is set up for one.
# NetMonLT only ever contacts what it was told to, so that is switched off here.
NO_TELEMETRY = {"tracing": False, "metrics": False, "logs": False, "auto_configure": False}
MAX_BODY_BYTES = 256 * 1024
# The interactive API pages load Swagger UI from this public CDN, as FastAPI provides them.
_DOCS_CSP = (
    "default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: "
    "https://fastapi.tiangolo.com; connect-src 'self'; worker-src blob:; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'")
DOCS_PATHS = ("/docs", "/redoc")


def _hashes(tag: str, html: str) -> str:
    """CSP hashes of a page's own inline blocks: the browser runs those and nothing else."""
    return " ".join(
        "'sha256-" + base64.b64encode(hashlib.sha256(block.encode()).digest()).decode() + "'"
        for block in re.findall(rf"<{tag}>(.*?)</{tag}>", html, flags=re.S))


def content_security_policy() -> str:
    # read_text turns Windows line endings into \n, which is also what the template engine sends
    html = _DASHBOARD.read_text(encoding="utf-8")
    return (
        f"default-src 'none'; script-src 'self' {_hashes('script', html)}; "
        f"style-src 'self' {_hashes('style', html)}; img-src 'self' data:; connect-src 'self'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


class SecurityHeaders:
    def __init__(self, app: ASGIApp, docs: bool = True):
        """`docs`: whether the interactive API pages (which need a public CDN) are available."""
        self.app = app
        self._docs = docs
        self._csp = content_security_policy()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        is_docs = path.rstrip("/") in DOCS_PATHS or path.startswith("/docs/")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = _DOCS_CSP if is_docs else self._csp
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"  # for browsers older than frame-ancestors
                headers["Referrer-Policy"] = "no-referrer"
                headers["Cross-Origin-Opener-Policy"] = "same-origin"
                headers["Cross-Origin-Resource-Policy"] = "same-origin"
                headers["Permissions-Policy"] = "camera=(), geolocation=(), microphone=(), usb=()"
                if path.startswith("/api/"):
                    headers.setdefault("Cache-Control", "no-store")
                if scope.get("scheme") == "https":
                    headers["Strict-Transport-Security"] = "max-age=31536000"
            await send(message)

        if is_docs and not self._docs:
            await JSONResponse({"detail": "Not Found"}, 404)(scope, receive, send_with_headers)
            return
        await self.app(scope, receive, send_with_headers)


class _TooLarge(Exception):
    pass


class BodyLimit:
    def __init__(self, app: ASGIApp, limit: int = MAX_BODY_BYTES):
        self.app, self._limit = app, limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        refusal = JSONResponse({"detail": "that request is too large"}, 413)
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > self._limit:
            await refusal(scope, receive, send)
            return
        seen, started = 0, False

        async def counted() -> Message:  # a body sent in pieces declares no length
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > self._limit:
                raise _TooLarge
            return message

        async def watched(message: Message) -> None:
            nonlocal started
            started = True
            await send(message)

        try:
            await self.app(scope, counted, watched)
        except _TooLarge:
            if not started:
                await refusal(scope, receive, send)


class HeadAsGet:
    """Answers HEAD (used by uptime checks and link previews) as GET without the body.

    FastAPI adds only GET for a GET route, so HEAD would be refused with 405. Doing it here covers
    every route, including ones added later.
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "HEAD":
            await self.app(scope, receive, send)
            return

        async def without_body(message: Message) -> None:
            # the headers, Content-Length included, stay as GET would send them
            if message["type"] == "http.response.body":
                if message.get("more_body", False):
                    return
                message = {"type": "http.response.body", "body": b""}
            await send(message)

        await self.app({**scope, "method": "GET"}, receive, without_body)


class ReadOnly:
    """Refuses anything but GET and HEAD, before any other code sees the request."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await receive()
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD"):
            response = JSONResponse(
                {"detail": "This is a read-only demo, so nothing can be changed."}, 403)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def visitor(scope: Scope) -> str:
    """Who to count a request against: an IPv4 address, or an IPv6 network (one home or server
    normally has a whole /64, so counting single addresses would limit nobody)."""
    host = (scope.get("client") or ("unknown",))[0]
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


class Allowance:
    """A token bucket per key: `burst` at once, refilled at `per_second`. Memory is bounded: the
    least recently seen keys are forgotten first."""

    def __init__(self, per_second: float, burst: float, *, keys: int = 10_000,
                 clock: Callable[[], float] = time.monotonic):
        self._rate, self._burst, self._keys, self._clock = per_second, burst, keys, clock
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()

    def take(self, key: str) -> float:
        """Use one unit. Returns 0 if it was allowed, else how many seconds to wait."""
        now = self._clock()
        left, at = self._buckets.pop(key, (self._burst, now))
        left = min(self._burst, left + max(0.0, now - at) * self._rate)
        allowed = left >= 1
        self._buckets[key] = (left - 1 if allowed else left, now)
        while len(self._buckets) > self._keys:
            self._buckets.popitem(last=False)
        return 0.0 if allowed else (1 - left) / self._rate


class RateLimit:
    """An open dashboard makes about 3 requests a second, so this allows a few tabs per visitor."""

    def __init__(self, app: ASGIApp, per_second: float = 15, burst: float = 90,
                 clock: Callable[[], float] = time.monotonic):
        self.app = app
        self._allowance = Allowance(per_second, burst, clock=clock)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and (wait := self._allowance.take(visitor(scope))):
            response = JSONResponse({"detail": "Too many requests. Wait a moment, then try again."},
                                    429, {"Retry-After": str(max(1, round(wait)))})
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
