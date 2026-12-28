"""Who is asking, and may they change something?

Every request that changes anything passes `refuse_unsafe_change`: the body must be JSON (a
cross-site HTML form cannot send that), any Origin must be local, and the request must carry the
random token that only a page served to this computer contains. Whether the caller is allowed at
all (this computer, or a signed-in operator) is decided by the feature being changed.
"""

import hmac
import ipaddress
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

LOOPBACK_NAMES = {"localhost"}
TOKEN_HEADER = "x-netmonlt-token"


def is_loopback(host: str | None) -> bool:
    """True only for a literal loopback address (never a hostname such as "testclient")."""
    if not host:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_loopback


def local_name(name: str | None) -> bool:
    return bool(name) and (name in LOOPBACK_NAMES or is_loopback(name))


def host_name(request: Request) -> str | None:
    """The name in the Host header, or None if it is missing or malformed."""
    try:
        return urlsplit("//" + request.headers.get("host", "")).hostname
    except ValueError:
        return None


def is_local_request(request: Request) -> bool:
    """From this computer AND addressed as localhost (the second part defeats DNS rebinding)."""
    client = request.client.host if request.client else None
    return is_loopback(client) and local_name(host_name(request))


def _origin_name(origin: str) -> str | None:
    try:
        return urlsplit(origin).hostname
    except ValueError:
        return None


def refuse_unsafe_change(request: Request, token: str) -> None:
    """Raise unless this is a same-site JSON request carrying `token`."""
    origin = request.headers.get("origin")
    if origin is not None and not local_name(_origin_name(origin)):
        raise HTTPException(status_code=403, detail="cross-site request refused")
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(status_code=415, detail="send Content-Type: application/json")
    given = request.headers.get(TOKEN_HEADER, "")
    if not hmac.compare_digest(given.encode(), token.encode()):
        raise HTTPException(status_code=403, detail="missing or invalid change token")
