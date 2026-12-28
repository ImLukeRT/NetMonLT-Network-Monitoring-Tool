"""NetMonLT as a desktop app: no terminal, an icon in the taskbar, and the browser as its window.

This is what `NetMonLT.exe` runs. It keeps everything in the user's data folder, uses a free port,
opens the browser, and shows a tray icon with Open, Pause and Quit. Starting it a second time
just opens the browser at the copy that is already running.
"""

import argparse
import asyncio
import logging
import logging.handlers
import secrets
import socket
import sqlite3
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path

import uvicorn

from netmonlt.__main__ import open_monitor, prepare
from netmonlt.accounts import ACCOUNTS_FILE, Accounts
from netmonlt.only_copy import OnlyCopy
from netmonlt.paths import user_data_dir
from netmonlt.runtime import AppSource, Builder, Runtime
from netmonlt.webapp import create_webapp
from netmonlt.wifi_windows import WIFI_HELPER_FLAG

log = logging.getLogger(__name__)

FIRST_PORT = 8000
PORTS_TO_TRY = 20
START_TIMEOUT_S = 30.0


def claim_port(preferred: int = FIRST_PORT) -> socket.socket:
    """A socket already bound to a free port on this computer only.

    Tries the usual port first, then the next few, then whatever the system offers. Binding here
    and handing the socket over means nothing else can take the port in between.
    """
    for port in [*range(preferred, min(preferred + PORTS_TO_TRY, 65536)), 0]:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive is not None:  # Windows: otherwise another program could share the port
            sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        try:
            sock.bind(("127.0.0.1", port))
            return sock
        except OSError:
            sock.close()
    raise OSError("no free port was found on this computer")


class Service:
    """The web server and the monitor, running in a background thread."""

    def __init__(self, runtime: Runtime, sock: socket.socket,
                 on_ready: Callable[[], None] | None = None, accounts: Accounts | None = None):
        self.runtime = runtime
        self.port: int = sock.getsockname()[1]
        self._sock = sock
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server = uvicorn.Server(uvicorn.Config(
            create_webapp(runtime, settings=True, on_ready=on_ready, accounts=accounts),
            log_config=None,  # a windowed app has no console for uvicorn's own log setup
            log_level="warning", timeout_graceful_shutdown=3))
        self._thread = threading.Thread(target=self._run, name="netmonlt-server", daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _run(self) -> None:
        async def serve() -> None:
            self._loop = asyncio.get_running_loop()
            await self._server.serve(sockets=[self._sock])

        try:
            asyncio.run(serve())
        except Exception:
            log.exception("the web server stopped unexpectedly")

    def start(self) -> bool:
        """Start serving. False if it did not come up."""
        self._thread.start()
        deadline = time.monotonic() + START_TIMEOUT_S
        while time.monotonic() < deadline and self._thread.is_alive():
            if self._server.started:
                return True
            time.sleep(0.05)
        return False

    def set_paused(self, paused: bool) -> None:
        future = asyncio.run_coroutine_threadsafe(self.runtime.set_paused(paused), self._loop)
        future.result(timeout=30)

    def wait(self) -> None:
        while self._thread.is_alive():
            self._thread.join(0.5)  # short waits, so that Ctrl+C still works

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(15)


def run_tray(service: Service) -> bool:
    """Show the tray icon until Quit is chosen. False if this computer has no tray to use."""
    try:
        import pystray

        from netmonlt.desktop_icon import draw
    except Exception as exc:  # noqa: BLE001 - pystray raises its own errors without a desktop
        log.warning("no tray icon: %s", type(exc).__name__)
        return False

    def toggle(icon, _item) -> None:
        paused = not service.runtime.paused
        try:
            service.set_paused(paused)
        except Exception:
            log.exception("could not %s monitoring", "pause" if paused else "resume")
            return
        icon.icon = draw(paused=paused)
        icon.title = "NetMonLT (paused)" if paused else "NetMonLT"
        icon.update_menu()

    icon = pystray.Icon("NetMonLT", draw(), "NetMonLT", menu=pystray.Menu(
        pystray.MenuItem("Open NetMonLT", lambda *_: webbrowser.open(service.url), default=True),
        pystray.MenuItem(
            lambda _: "Resume monitoring" if service.runtime.paused else "Pause monitoring",
            toggle),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", lambda icon, _: icon.stop()),
    ))
    try:
        icon.run()
    except Exception as exc:  # noqa: BLE001
        log.warning("the tray icon could not be shown: %s", type(exc).__name__)
        return False
    return True


def tell(message: str) -> None:
    """Show a problem to someone who has no terminal to read."""
    log.error(message)
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "NetMonLT", 0x10)  # an error icon and OK
    elif sys.stderr is not None:
        print(message, file=sys.stderr)


def _log_to(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        folder / "netmonlt.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])


def _open_other_copy(lock: OnlyCopy, browser: bool) -> int:
    """Another copy holds the lock: it may still be starting, so give it a moment."""
    deadline = time.monotonic() + START_TIMEOUT_S
    while time.monotonic() < deadline:
        if (port := lock.other_copy()) is not None:
            if browser:
                webbrowser.open(f"http://127.0.0.1:{port}")
            return 0
        time.sleep(0.25)
    tell("NetMonLT is already running but is not answering. Quit it from the taskbar icon (or end "
         "it in Task Manager), then start it again.")
    return 1


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv == [WIFI_HELPER_FLAG]:  # the app starting itself to read this computer's Wi-Fi
        from netmonlt import wifi_wlanapi

        return wifi_wlanapi.main()

    parser = argparse.ArgumentParser(prog="NetMonLT", description="NetMonLT desktop app")
    parser.add_argument("--port", type=int, default=FIRST_PORT, help="the port to try first")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    parser.add_argument("--no-tray", action="store_true", help="do not show the tray icon")
    args = parser.parse_args(argv)

    folder = user_data_dir()
    try:
        _log_to(folder / "logs")
        lock = OnlyCopy(folder)
        mine = lock.acquire()
    except OSError as exc:
        tell(f"NetMonLT cannot use its folder {folder} ({exc.strerror or exc}). Check that you may "
             "write there and that the disk is not full.")
        return 1
    if not mine:
        return _open_other_copy(lock, browser=not args.no_browser)

    try:
        sock = claim_port(args.port)
        runtime = Runtime(AppSource(folder), Builder(prepare, open_monitor),
                          secrets.token_urlsafe(32))
        accounts = Accounts(folder / ACCOUNTS_FILE)
        service = Service(runtime, sock, accounts=accounts)
        if not service.start():
            tell(f"NetMonLT could not start. Details are in {folder / 'logs' / 'netmonlt.log'}.")
            return 1
        lock.announce(service.port)
        log.info("NetMonLT is running at %s", service.url)
        if not args.no_browser:
            webbrowser.open(service.url)
        try:
            if args.no_tray or not run_tray(service):
                service.wait()
        except KeyboardInterrupt:
            pass
        finally:
            service.stop()
        return 0
    except (OSError, sqlite3.Error) as exc:
        tell(f"NetMonLT could not start: {exc}")
        return 1
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
