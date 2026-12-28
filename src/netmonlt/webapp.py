"""The outer web app: first-run setup, settings, and everything around the monitoring app.

Requests it does not handle itself go to the current monitoring app (see runtime.py). The setup
and settings pages exist only when they are switched on, and answer only this computer.
"""

import asyncio
import contextlib
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, Field
from starlette.types import ASGIApp, Receive, Scope, Send

from netmonlt import __version__, secret_store
from netmonlt.access import (
    expected_token,
    is_local_request,
    refuse_unsafe_change,
    signed_in,
)
from netmonlt.accounts import Accounts
from netmonlt.config_file import (
    ChangedError,
    ConfigFileError,
    HandEditedError,
    empty_real_inventory,
)
from netmonlt.inventory import InventoryError
from netmonlt.login import LoginGate, account_routes, login_routes
from netmonlt.notify import LABELS, SECRET_NAMES
from netmonlt.runtime import DEMO, REAL, Runtime, StartupError
from netmonlt.secret_store import MAX_SECRET_LENGTH, SecretStoreError
from netmonlt.security import (
    NO_TELEMETRY,
    BodyLimit,
    HeadAsGet,
    RateLimit,
    ReadOnly,
    SecurityHeaders,
)
from netmonlt.settings import (
    SettingsForm,
    SettingsInvalid,
    apply_form,
    needed_secrets,
    removed_devices,
    to_form,
)
from netmonlt.webhook import AddressError, parse_address

log = logging.getLogger(__name__)

_HERE = Path(__file__).parent
TEMPLATES = Jinja2Templates(directory=str(_HERE / "templates"))
LOCAL_ONLY = ("Settings can only be opened on the computer running NetMonLT, at "
              "http://127.0.0.1 or http://localhost.")


class SetupBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choice: Literal["demo", "real"]


class SecretBody(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    name: str = Field(max_length=80)
    value: str = Field(max_length=MAX_SECRET_LENGTH)  # empty: remove it


class _Monitor:
    """Passes a request to the monitoring app, or explains that there isn't one yet."""

    def __init__(self, runtime: Runtime, settings: bool, demo_minutes: int | None):
        self._runtime, self._settings, self._demo_minutes = runtime, settings, demo_minutes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        app: ASGIApp | None = self._runtime.app
        if app is not None:
            request = Request(scope)
            user = signed_in(request)
            scope["netmonlt_settings"] = (self._settings and is_local_request(request)
                                          and (user is None or user.is_operator))
            scope["netmonlt_paused"] = self._runtime.paused
            scope["netmonlt_demo_minutes"] = self._demo_minutes
            await app(scope, receive, send)
            return
        path = scope["path"]
        if path == "/healthz":
            response = JSONResponse({"ok": True, "monitoring": False})
        elif path == "/" and self._settings:
            ready = self._runtime.source.choice == REAL and self._runtime.problem is None
            response = RedirectResponse("/settings" if ready else "/setup", status_code=303)
        else:
            response = JSONResponse(
                {"detail": self._runtime.problem or "nothing is being monitored yet"}, 503)
        await response(scope, receive, send)


def create_webapp(
    runtime: Runtime, *, settings: bool = False, on_ready: Callable[[], None] | None = None,
    public_demo_minutes: int | None = None, accounts: Accounts | None = None,
) -> FastAPI:
    """Wrap a runtime. `settings` adds the setup and settings pages; `on_ready` is called once,
    just after the server starts listening (the app uses it to open the browser).

    `accounts` is who may sign in. Without any, only this computer is answered (see login.py).

    `public_demo_minutes` makes it safe to show to strangers: nothing can be changed, visitors are
    rate limited, and the demo starts afresh that often (which also bounds its memory).
    """
    public = public_demo_minutes is not None
    if public and settings:
        raise ValueError("a public demo cannot have settings")

    async def renew_regularly() -> None:
        while True:
            await asyncio.sleep(public_demo_minutes * 60)
            try:
                await runtime.renew()
            except Exception:
                log.exception("the demo could not be restarted; the old one carries on")

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        await runtime.start()
        if on_ready is not None:  # the socket opens right after this function yields
            loop = asyncio.get_running_loop()
            loop.call_later(0.5, lambda: loop.run_in_executor(None, on_ready))
        renewing = asyncio.create_task(renew_regularly()) if public else None
        try:
            yield
        finally:
            if renewing is not None:
                renewing.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await renewing
            await runtime.stop()

    web = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None,
                  telemetry=NO_TELEMETRY)
    web.mount("/static", StaticFiles(directory=str(_HERE / "static")), name="static")

    @web.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError):
        """Say what is wrong, but never repeat the value: it may be a password."""
        return JSONResponse({"detail": [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]}
                                        for e in exc.errors()]}, 422)

    @web.get("/api/app", include_in_schema=False)
    def identity():
        """How a second copy recognises that this port already belongs to NetMonLT."""
        return {"app": "NetMonLT", "version": __version__}

    if accounts is not None:
        web.include_router(login_routes(accounts, TEMPLATES))
    if settings:
        _add_settings(web, runtime, accounts is not None)
        if accounts is not None:
            web.include_router(account_routes(accounts, runtime.token))
    web.mount("/", _Monitor(runtime, settings, public_demo_minutes))
    # The last one added is the outermost, so every answer, refusals included, gets the headers.
    if not public:
        web.add_middleware(LoginGate, accounts=accounts)
    web.add_middleware(HeadAsGet)
    web.add_middleware(BodyLimit)
    if public:
        web.add_middleware(ReadOnly)
        web.add_middleware(RateLimit)
    web.add_middleware(SecurityHeaders, docs=not public)
    return web


def _add_settings(web: FastAPI, runtime: Runtime, has_accounts: bool) -> None:
    def require_local(request: Request) -> None:
        if not is_local_request(request):
            raise HTTPException(403, LOCAL_ONLY)

    def require_change(request: Request) -> None:
        require_local(request)
        refuse_unsafe_change(request, expected_token(request, runtime.token))

    def page(request: Request, name: str, **context) -> HTMLResponse:
        if not is_local_request(request):
            return HTMLResponse(f"<!doctype html><title>NetMonLT</title><p>{LOCAL_ONLY}</p>", 403)
        response = TEMPLATES.TemplateResponse(request, name, {
            "token": expected_token(request, runtime.token), **context})
        response.headers["Cache-Control"] = "no-store"
        return response

    def problem(status: int, message: str, code: str = "form", **extra) -> JSONResponse:
        return JSONResponse({"code": code, "detail": message, **extra}, status)

    def snapshot():
        """(raw mapping, snapshot) of the editable file; an empty start if there is none yet."""
        found = runtime.source.config.read()
        return found.raw if found.raw is not None else empty_real_inventory(), found

    def webhooks() -> list[dict]:
        """Where each kind of webhook gets its address from. Never the address itself."""
        return [{"channel": channel, "name": name, "label": LABELS[channel],
                 "source": secret_store.source(name)} for channel, name in SECRET_NAMES.items()]

    def missing_addresses(old: dict, new: dict) -> dict[str, str]:
        """Channels being switched on that have nowhere to send to yet."""
        before, after = (to_form(raw) for raw in (old, new))
        return {
            f"notify_{w['channel']}": "Enter its address below and save that first."
            for w in webhooks()
            if w["source"] is None and after[f"notify_{w['channel']}"]
            and not before[f"notify_{w['channel']}"] and after["mode"] == "real"
        }

    def explain(secrets: list[dict]) -> str | None:
        if runtime.problem and any(s["source"] is None for s in secrets):
            return 'Some SNMP passwords are missing. Enter them under "SNMP passwords" below.'
        return runtime.problem

    @web.get("/setup", response_class=HTMLResponse)
    def setup_page(request: Request):
        if not runtime.source.can_choose:
            return RedirectResponse("/settings", 303)
        return page(request, "setup.html", choice=runtime.source.choice, problem=runtime.problem,
                    running=runtime.app is not None, folder=str(runtime.source.folder))

    @web.post("/api/setup", dependencies=[Depends(require_change)])
    async def choose(body: SetupBody):
        """Use the demo, or the user's own devices."""
        if not runtime.source.can_choose:
            return problem(409, "This copy was started with one device file, so there is nothing "
                                "to choose. Start it with --app to switch.")
        try:
            await runtime.choose(body.choice)
        except ConfigFileError as exc:
            return problem(500, str(exc))
        if runtime.problem:
            return problem(422, runtime.problem)
        return {"ok": True, "next": "/" if runtime.app is not None else "/settings"}

    @web.get("/settings", response_class=HTMLResponse)
    def settings_page(request: Request):
        return page(request, "settings.html", can_choose=runtime.source.can_choose)

    @web.get("/api/settings", dependencies=[Depends(require_local)])
    def read_settings():
        """The current settings, as the form shows them."""
        base = {"can_choose": runtime.source.can_choose, "choice": runtime.source.choice,
                "monitoring": runtime.app is not None, "accounts": has_accounts}
        if runtime.source.config is None:
            return {**base, "editable": False, "reason": (
                "You are looking at the demo, whose settings are fixed."
                if runtime.source.choice == DEMO else "Nothing is set up yet.")}
        try:
            raw, found = snapshot()
            form = to_form(raw)
            secrets = [{**s, "source": secret_store.source(s["name"])} for s in needed_secrets(raw)]
        except (InventoryError, ConfigFileError) as exc:
            return {**base, "editable": False, "file": str(runtime.source.config.path),
                    "reason": f"The device file has a mistake in it. {exc}. Correct it in a text "
                              "editor, or copy one back from the backups folder beside it."}
        return {**base, "editable": True, "revision": found.revision, "managed": found.managed,
                "file": str(runtime.source.config.path), "problem": explain(secrets),
                "webhooks": webhooks(), "secrets": secrets,
                "secret_store": secret_store.store_label(), **form}

    @web.put("/api/settings", dependencies=[Depends(require_change)])
    async def save_settings(form: SettingsForm):
        """Validate everything, then save and start using it. Problems are reported per field."""
        if runtime.source.config is None:
            return problem(409, "The demo's settings cannot be changed. Choose \"Add my own "
                                "devices\" first.")
        try:
            raw, found = await asyncio.to_thread(snapshot)
            if found.revision != form.revision:
                raise ChangedError("The device file changed after you opened this page. Reload "
                                   "the page to see it, then make your change again.")
            new = apply_form(raw, form)
            if missing := missing_addresses(raw, new):
                raise SettingsInvalid(missing)
            lost = removed_devices(raw, form)
            if sorted(lost) != sorted(form.confirm_remove):
                return problem(409, "Removing or renaming a device deletes its stored checks and "
                                    "alerts. Its incident records are kept.",
                               "confirm_remove", devices=lost)
            await runtime.save(new, revision=form.revision,
                               replace_hand_edited=form.confirm_replace)
        except SettingsInvalid as exc:
            return problem(422, "Some fields need attention.", "fields", errors=exc.errors)
        except HandEditedError as exc:
            return problem(409, str(exc), "confirm_replace")
        except ChangedError as exc:
            return problem(409, str(exc), "changed")
        except (StartupError, InventoryError) as exc:
            return problem(422, f"Not saved: {exc}")
        except ConfigFileError as exc:
            return problem(500, str(exc))
        return {"ok": True}

    @web.put("/api/settings/secret", dependencies=[Depends(require_change)])
    async def save_secret(body: SecretBody):
        """Keep one secret in the system's protected store. It is never sent back or logged."""
        if runtime.source.config is None:
            return problem(409, "The demo uses no secrets.")
        try:
            raw, _ = await asyncio.to_thread(snapshot)
            known = {s["name"] for s in needed_secrets(raw)}
        except (InventoryError, ConfigFileError) as exc:
            return problem(422, str(exc))
        channel = next((c for c, name in SECRET_NAMES.items() if name == body.name), None)
        if channel is None and body.name not in known:
            return problem(422, "Your device file does not use a secret with that name.")
        if channel is not None and body.value:
            try:
                parse_address(body.value.strip(), channel)
            except AddressError as exc:
                return problem(422, str(exc))
        if secret_store.source(body.name) == secret_store.FROM_ENVIRONMENT:
            return problem(409, "This one is set by an environment variable, which takes priority. "
                                "Change it there.")
        try:
            await asyncio.to_thread(secret_store.put, body.name,
                                    body.value.strip() if channel else body.value)
        except SecretStoreError as exc:
            return problem(409, f"Not saved: {exc}")
        if channel is None:  # a webhook's address is read each time one is sent
            await runtime.restart()
        now = [{**s, "source": secret_store.source(s["name"])} for s in needed_secrets(raw)]
        return {"ok": True, "source": secret_store.source(body.name), "problem": explain(now)}
