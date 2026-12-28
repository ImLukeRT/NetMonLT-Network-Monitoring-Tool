"""Signing in, and the gate every request passes.

The gate decides before any page or API sees a request:

  * no accounts: only this computer, addressed as localhost, is answered;
  * accounts: everybody signs in. A viewer may only look; an operator may also change things;
  * anything not listed here needs a login, so a route added later is protected without anyone
    having to remember it.

The user is handed on in the request's scope, which a client has no way to write to.
"""

import asyncio
import logging
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, Field
from starlette.types import ASGIApp, Receive, Scope, Send

from netmonlt.access import (
    USER_KEY,
    expected_token,
    is_local_request,
    refuse_unsafe_change,
    signed_in,
)
from netmonlt.accounts import SESSION_MAX_S, AccountError, Accounts
from netmonlt.security import Allowance, visitor

log = logging.getLogger(__name__)

COOKIE = "netmonlt_session"
SECURE_COOKIE = "__Host-netmonlt_session"  # browsers accept this name only over https
# Reachable without signing in. None of them says anything about the network.
_OPEN = {"/login", "/api/login", "/api/session", "/healthz"}
# A viewer may use these although they are not plain reads: they only concern the viewer.
_OWN_ACCOUNT = {"/api/logout", "/api/account/password"}
_OPERATOR_ONLY = ("/settings", "/setup", "/api/settings", "/api/setup", "/api/accounts")
WRONG = "That name and password do not match."


def _under(path: str, prefixes: tuple[str, ...]) -> bool:
    return any(path == p or path.startswith(p + "/") for p in prefixes)


def session_token(request: Request) -> str | None:
    """Over https only the cookie that must have been set over https counts."""
    return request.cookies.get(SECURE_COOKIE if request.url.scheme == "https" else COOKIE)


class LoginGate:
    def __init__(self, app: ASGIApp, accounts: Accounts | None):
        self.app, self._accounts = app, accounts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":  # there are no web sockets
            await receive()
            await send({"type": "websocket.close", "code": 1008})
            return
        request = Request(scope)
        path, reading = scope["path"], scope["method"] in ("GET", "HEAD")
        response = None
        if self._accounts is None or not self._accounts.any():
            public = path == "/healthz" or path.startswith("/static/")
            if not public and not is_local_request(request):
                response = self._refuse(request, 403, (
                    "This copy of NetMonLT has no accounts, so it only answers the computer it "
                    "runs on, opened as http://localhost. To use it from here, add an account on "
                    "that computer first."))
        else:
            user = scope[USER_KEY] = self._accounts.user(session_token(request))
            if path in _OPEN or path.startswith("/static/"):
                pass
            elif path == "/api/app" and is_local_request(request):
                pass  # how a second copy on this computer recognises the first
            elif user is None:
                wants_page = reading and not path.startswith("/api/")
                response = (RedirectResponse("/login", 303) if wants_page else
                            JSONResponse({"detail": "Sign in first."}, 401))
            elif not user.is_operator and (
                    _under(path, _OPERATOR_ONLY) or not (reading or path in _OWN_ACCOUNT)):
                response = self._refuse(request, 403, (
                    "You are signed in as a viewer, so you can look but not change anything."))
        await (response or self.app)(scope, receive, send)

    @staticmethod
    def _refuse(request: Request, status: int, message: str):
        if request.url.path.startswith("/api/") or request.method not in ("GET", "HEAD"):
            return JSONResponse({"detail": message}, status)
        return HTMLResponse(
            '<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width"><title>NetMonLT</title>'
            f'<link rel="stylesheet" href="/static/app.css"><main><h1>NetMonLT</h1><p>{message}'
            "</p></main></html>", status)


class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=64)
    password: str = Field(max_length=1024)


class PasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current: str = Field(max_length=1024)
    new: str = Field(max_length=1024)


class NewAccountBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=200)
    password: str = Field(max_length=1024)
    role: str = Field(max_length=20)


class ChangeAccountBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str | None = Field(None, max_length=20)
    password: str | None = Field(None, max_length=1024)


def _same_site_json(request: Request) -> None:
    """For signing in, when there is no session token to ask for yet."""
    origin = request.headers.get("origin")
    if origin is not None:
        try:
            netloc = urlsplit(origin).netloc.lower()
        except ValueError:
            netloc = ""
        if netloc != request.headers.get("host", "").lower():
            raise HTTPException(403, "cross-site request refused")
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "send Content-Type: application/json")


def _problem(exc: AccountError) -> JSONResponse:
    return JSONResponse({"detail": str(exc), "field": exc.field}, 422)


def login_routes(accounts: Accounts, templates: Jinja2Templates) -> APIRouter:
    router = APIRouter()
    # Guessing is slowed twice: per visitor, and per name for guesses spread over many visitors.
    # The second is generous, because it also lets a stranger make the owner wait.
    per_visitor, per_name = Allowance(1 / 30, 6), Allowance(1 / 20, 30)

    def slowed(request: Request, name: str) -> JSONResponse | None:
        wait = per_visitor.take(visitor(request.scope))
        wait = wait or per_name.take(name.strip().lower())
        if not wait:
            return None
        seconds = max(1, round(wait))
        return JSONResponse(
            {"detail": f"Too many attempts. Wait {seconds} seconds, then try again."}, 429,
            {"Retry-After": str(seconds)})

    def give_cookie(request: Request, response: JSONResponse, token: str) -> JSONResponse:
        secure = request.url.scheme == "https"
        response.set_cookie(SECURE_COOKIE if secure else COOKIE, token, max_age=SESSION_MAX_S,
                            path="/", secure=secure, httponly=True, samesite="lax")
        return response

    @router.get("/login", response_class=HTMLResponse)
    def login_page(request: Request):
        if not accounts.any():
            return RedirectResponse("/", 303)
        user = signed_in(request)
        response = templates.TemplateResponse(request, "login.html", {
            "user": user, "token": user.csrf if user else "",
            "unencrypted": request.url.scheme != "https" and not is_local_request(request)})
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.get("/api/session")
    def session(request: Request):
        user = signed_in(request)
        return {"login_required": accounts.any(),
                "user": {"name": user.name, "role": user.role} if user else None}

    @router.post("/api/login")
    async def sign_in(request: Request, body: LoginBody):
        _same_site_json(request)
        if refusal := slowed(request, body.name):
            return refusal
        account = await asyncio.to_thread(accounts.verify, body.name, body.password)
        if account is None:  # the name is not logged: people type passwords into the wrong box
            log.warning("a sign-in from %s failed", visitor(request.scope))
            return JSONResponse({"detail": WRONG}, 401)
        accounts.end_session(session_token(request))
        try:
            token = accounts.start_session(account)
        except AccountError:
            return JSONResponse({"detail": WRONG}, 401)  # removed a moment ago
        log.info("account %d signed in from %s", account, visitor(request.scope))
        return give_cookie(request, JSONResponse({"ok": True}), token)

    @router.post("/api/logout")
    def sign_out(request: Request):
        refuse_unsafe_change(request, expected_token(request, ""))
        accounts.end_session(session_token(request))
        response = JSONResponse({"ok": True})
        for name in (COOKIE, SECURE_COOKIE):
            response.delete_cookie(name, path="/", secure=name == SECURE_COOKIE, httponly=True,
                                   samesite="lax")
        return response

    @router.post("/api/account/password")
    async def change_own_password(request: Request, body: PasswordBody):
        """Needs the current password too, so an unlocked screen is not enough."""
        refuse_unsafe_change(request, expected_token(request, ""))
        user = signed_in(request)
        if refusal := slowed(request, user.name):
            return refusal
        if await asyncio.to_thread(accounts.verify, user.name, body.current) != user.id:
            return _problem(AccountError("That is not your current password.", "current"))
        try:
            await asyncio.to_thread(accounts.set_password, user.id, body.new)
            token = accounts.start_session(user.id)
        except AccountError as exc:
            return _problem(exc)
        return give_cookie(request, JSONResponse({"ok": True}), token)

    return router


def account_routes(accounts: Accounts, fallback_token: str) -> APIRouter:
    """Managing accounts: only on this computer, and only by an operator once there are any."""
    router = APIRouter(prefix="/api/accounts")

    def guard(request: Request, *, changing: bool = True) -> None:
        if not is_local_request(request):
            raise HTTPException(403, "Accounts can only be changed on the computer running "
                                     "NetMonLT, opened as http://localhost.")
        if changing:
            refuse_unsafe_change(request, expected_token(request, fallback_token))

    @router.get("")
    def everyone(request: Request):
        guard(request, changing=False)
        user = signed_in(request)
        return {"accounts": accounts.list(), "you": user.id if user else None}

    @router.post("")
    async def add(request: Request, body: NewAccountBody):
        guard(request)
        try:
            ident = await asyncio.to_thread(accounts.create, body.name, body.password, body.role)
        except AccountError as exc:
            return _problem(exc)
        return {"ok": True, "id": ident, "sign_in": signed_in(request) is None}

    @router.put("/{account_id}")
    async def change(request: Request, account_id: int, body: ChangeAccountBody):
        guard(request)
        try:
            if body.password is not None:
                await asyncio.to_thread(accounts.set_password, account_id, body.password)
            if body.role is not None:
                accounts.set_role(account_id, body.role)
        except AccountError as exc:
            return _problem(exc)
        return {"ok": True}

    @router.delete("/{account_id}")
    def remove(request: Request, account_id: int):
        guard(request)
        try:
            accounts.remove(account_id)
        except AccountError as exc:
            return _problem(exc)
        return {"ok": True}

    return router
