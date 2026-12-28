"""Who is asking, and may they change something?

Every request that changes anything passes `refuse_unsafe_change`: the body must be JSON (a
cross-site HTML form cannot send that), any Origin must be this site, and the request must carry a
random token found only in a page served to that person: the session's own when signed in, else the
one given only to this computer. Whether the caller is allowed at
all (this computer, or a signed-in operator) is decided by the feature being changed.
"""

import hmac
import ipaddress
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import HTTPException, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

LOOPBACK_NAMES = {"localhost"}
TOKEN_HEADER = "x-netmonlt-token"  # noqa: S105 - the name of a header
# The number of a stored thing, in an address. SQLite cannot even look for a larger one.
RecordId = Annotated[int, Path(ge=-(2**63), le=2**63 - 1)]
USER_KEY = "netmonlt_user"  # where login.py leaves the signed-in user in the request's scope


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


def signed_in(request: Request):
    """The signed-in accounts.User, or None. Only the login gate can set it."""
    return request.scope.get(USER_KEY)


def expected_token(request: Request, fallback: str) -> str:
    """The token this request must carry to change anything."""
    user = signed_in(request)
    return user.csrf if user is not None else fallback


def _same_origin(origin: str, request: Request) -> bool:
    try:
        return urlsplit(origin).netloc.lower() == request.headers.get("host", "").lower() != ""
    except ValueError:
        return False


def _origin_name(origin: str) -> str | None:
    try:
        return urlsplit(origin).hostname
    except ValueError:
        return None


def refuse_unsafe_change(request: Request, token: str) -> None:
    """Raise unless this is a same-site JSON request carrying `token`."""
    origin = request.headers.get("origin")
    ours = (_same_origin(origin or "", request) if signed_in(request) is not None
            else local_name(_origin_name(origin or "")))
    if origin is not None and not ours:
        raise HTTPException(status_code=403, detail="cross-site request refused")
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(status_code=415, detail="send Content-Type: application/json")
    given = request.headers.get(TOKEN_HEADER, "")
    if not token or not hmac.compare_digest(given.encode(), token.encode()):
        raise HTTPException(status_code=403, detail="missing or invalid change token")


async def say_what_is_invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Say what is wrong, but never repeat the value: it may be a password, or unprintable."""
    return JSONResponse({"detail": [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]}
                                    for e in exc.errors()]}, 422)
