"""Command line entry point: `netmonlt` or `python -m netmonlt`."""

import argparse
import getpass
import logging
import secrets
import sqlite3
import sys
import webbrowser
from pathlib import Path

import uvicorn

from netmonlt.access import is_loopback
from netmonlt.accounts import ACCOUNTS_FILE, OPERATOR, ROLES, AccountError, Accounts
from netmonlt.api import create_app
from netmonlt.inventory import Inventory, InventoryError, load_inventory
from netmonlt.neighbours import SimulatedNeighbours, SystemNeighbours
from netmonlt.notify import SimulatedSender, WebhookSender
from netmonlt.only_copy import OnlyCopy
from netmonlt.paths import user_data_dir
from netmonlt.probes import IcmpProber, ProbeError, SimulatedProber
from netmonlt.qos import QosClient
from netmonlt.qos_sim import SimulatedQosClient
from netmonlt.runtime import (
    AppSource,
    Builder,
    FixedSource,
    PublicDemoSource,
    Runtime,
    StartupError,
)
from netmonlt.snmp import SimulatedSnmpClient, SnmpClient, SnmpConfigError
from netmonlt.storage import Database
from netmonlt.webapp import create_webapp
from netmonlt.wifi import SimulatedWifiSource
from netmonlt.wifi_poller import WifiSource

DEFAULT_INVENTORY = Path("config") / "devices.sim.yaml"
DEFAULT_DB = Path("data") / "netmonlt.db"
# Real and simulated history are kept in separate files so they can never be mixed up.
DEFAULT_REAL_DB = Path("data") / "netmonlt-real.db"
PUBLIC_DEMO_MINUTES = 30  # how often the public demo starts again from the beginning


def _real_snmp_client(devices):
    """Build the real SNMPv3 client, or explain what is missing. Imported lazily because it needs
    the optional `snmp` dependencies, which a simulated or ICMP-only setup doesn't."""
    try:
        from netmonlt.snmp_pysnmp import PySnmpClient
    except ImportError:
        raise ImportError(
            "SNMP polling needs the optional SNMP dependencies: install them with "
            "'uv sync --extra snmp' or \"pip install 'netmonlt[snmp]'\""
        ) from None
    return PySnmpClient.from_devices(devices)


def _real_qos_client(devices):
    """Build the real SNMPv3 QoS client, or explain what is missing (same optional dependencies
    and the same credentials as interface polling)."""
    try:
        from netmonlt.snmp_pysnmp import PySnmpQosClient
    except ImportError:
        raise ImportError(
            "QoS polling needs the optional SNMP dependencies: install them with "
            "'uv sync --extra snmp' or \"pip install 'netmonlt[snmp]'\""
        ) from None
    return PySnmpQosClient.from_devices(devices)


def prepare(inventory: Inventory) -> dict:
    """Everything a monitor needs except its database: the prober and any clients. Raises
    StartupError if this computer cannot do what the inventory asks for."""
    parts: dict = {}
    if inventory.mode == "real":
        prober = IcmpProber()
        try:
            prober.preflight()
        except ProbeError as exc:
            raise StartupError(str(exc)) from None
    else:
        prober = SimulatedProber()
    parts["prober"] = prober

    if inventory.snmp_devices:
        if inventory.mode == "real":
            try:
                snmp_client: SnmpClient = _real_snmp_client(inventory.snmp_devices)
            except (ImportError, SnmpConfigError) as exc:
                raise StartupError(str(exc)) from None
        else:
            snmp_client = SimulatedSnmpClient()
        parts["snmp_client"] = snmp_client

    if inventory.qos_devices:
        if inventory.mode == "real":
            try:
                qos_client: QosClient = _real_qos_client(inventory.qos_devices)
            except (ImportError, SnmpConfigError) as exc:
                raise StartupError(str(exc)) from None
        else:
            qos_client = SimulatedQosClient()
        parts["qos_client"] = qos_client

    if inventory.wifi.enabled:
        if inventory.mode == "real":
            from netmonlt.wifi_windows import WindowsWifiSource

            wifi_source: WifiSource = WindowsWifiSource(inventory.wifi)
        else:
            wifi_source = SimulatedWifiSource(inventory.wifi.sim)
        parts["wifi_source"] = wifi_source

    if inventory.notifications.channels:
        parts["notify_sender"] = (
            WebhookSender() if inventory.mode == "real" else SimulatedSender())
    if inventory.new_devices.enabled:
        parts["neighbour_source"] = (
            SystemNeighbours() if inventory.mode == "real" else SimulatedNeighbours())
    return parts


def prepare_public_demo(inventory: Inventory) -> dict:
    """Like `prepare`, but it has no code that could contact anything."""
    if inventory.mode != "simulated":
        raise StartupError("the public demo only ever runs simulated devices")
    return {"prober": SimulatedProber(), "snmp_client": SimulatedSnmpClient(),
            "qos_client": SimulatedQosClient(),
            "wifi_source": SimulatedWifiSource(inventory.wifi.sim),
            "notify_sender": SimulatedSender(), "neighbour_source": SimulatedNeighbours()}


def open_monitor(inventory: Inventory, parts: dict, db_path: Path, token: str):
    """Open the database and build the monitoring app. Returns (app, database)."""
    try:
        db = Database(db_path)
        db.sync_devices(inventory.devices)
    except (sqlite3.Error, OSError) as exc:
        raise StartupError(f"cannot open database {db_path}: {exc}") from None
    clients = {key: value for key, value in parts.items() if key != "prober"}
    return create_app(inventory, db, parts["prober"], change_token=token, **clients), db


def _announce(inventory: Inventory) -> None:
    """Say on the console exactly what will be contacted."""
    real = inventory.mode == "real"
    if real:
        print("REAL ICMP monitoring is ON. Probing only these configured targets:")
        for device in inventory.devices:
            print(f"  - {device.name} ({device.address})")
    if inventory.snmp_devices:
        if real:
            print("REAL SNMPv3 interface polling is ON for these configured devices only:")
            for device in inventory.snmp_devices:
                cfg = device.snmp
                print(f"  - {device.name} ({device.address}:{cfg.port}, {cfg.security_level}, "
                      f"{cfg.auth_protocol}/{cfg.priv_protocol})")
        else:
            names = ", ".join(d.name for d in inventory.snmp_devices)
            print(f"Simulated SNMP interface statistics for: {names}")
    if inventory.qos_devices:
        if real:
            print("REAL read-only QoS telemetry (SNMPv3) is ON for these configured devices only:")
            for device in inventory.qos_devices:
                print(f"  - {device.name} ({device.address}, adapter {device.qos.adapter})")
        else:
            names = ", ".join(d.name for d in inventory.qos_devices)
            print(f"Simulated QoS telemetry for: {names}")
    if inventory.wifi.enabled:
        if real:
            print(f"REAL Wi-Fi monitoring is ON for this computer's own adapter only "
                  f"(backend {inventory.wifi.backend}, SSID {inventory.wifi.ssid_privacy}). "
                  "No scanning, no other networks.")
            if sys.platform != "win32":
                print("note: Wi-Fi monitoring is only implemented for Windows; the dashboard "
                      "will report it as unsupported on this operating system.")
        else:
            print("Simulated Wi-Fi telemetry is ON (no adapter is read).")
    if inventory.notifications.channels:
        names = ", ".join(inventory.notifications.channels)
        print(f"Notifications are ON ({names})." if real
              else f"Simulated notifications for: {names} (nothing is sent).")
    if inventory.new_devices.enabled:
        print("New-device alerts are ON: this computer's own ARP table is read, and nothing is "
              "sent." if real else "Simulated new-device alerts are ON.")


def manage_accounts(args: argparse.Namespace, path: Path) -> int:
    """--add-user, --remove-user and --list-users: for a server, or a forgotten password."""
    try:
        accounts = Accounts(path)
    except (OSError, sqlite3.Error) as exc:
        print(f"error: cannot open {path}: {exc}", file=sys.stderr)
        return 2
    try:
        if args.add_user:
            found = accounts.find(args.add_user)
            password = _ask_password()
            if found is None:
                accounts.create(args.add_user, password, args.role or OPERATOR)
                print(f"Added {args.add_user}. Everybody now has to sign in.")
            else:
                accounts.set_password(found["id"], password)
                if args.role:
                    accounts.set_role(found["id"], args.role)
                print(f"Changed the password of {found['name']}, who is signed out everywhere.")
        elif args.remove_user:
            found = accounts.find(args.remove_user)
            if found is None:
                raise AccountError(f"there is no account called {args.remove_user}")
            accounts.remove(found["id"])
            print(f"Removed {found['name']}." + (
                "" if accounts.any() else " There are no accounts left, so NetMonLT will only "
                                          "answer this computer."))
        else:
            for account in accounts.list():
                print(f"{account['name']}  ({account['role']})")
            if not accounts.any():
                print("There are no accounts, so NetMonLT only answers this computer.")
        return 0
    except AccountError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        accounts.close()


def _ask_password() -> str:
    """Typed twice without being shown, or one line of input when there is no keyboard. Never an
    option on the command line, where other programs and the shell's history could see it."""
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("New password: ")
    if first != getpass.getpass("The same again: "):
        raise AccountError("the two passwords were not the same")
    return first


def _open_accounts(folder: Path) -> Accounts:
    try:
        return Accounts(folder / ACCOUNTS_FILE)
    except (OSError, sqlite3.Error) as exc:
        raise StartupError(f"cannot open database {folder / ACCOUNTS_FILE}: {exc}") from None


def _refuse_open_door(host: str, accounts: Accounts) -> bool:
    """Whether starting would offer NetMonLT to other computers with nothing to stop them."""
    if host == "localhost" or is_loopback(host) or accounts.any():
        return False
    print(f"error: --host {host} would let other computers reach NetMonLT, and it has no accounts "
          "yet. Add one first, with the same options and --add-user NAME.", file=sys.stderr)
    return True


def _warn_unencrypted(host: str) -> None:
    if host != "localhost" and not is_loopback(host):
        print("warning: other computers can now reach NetMonLT. It does not encrypt connections "
              "itself, so put it behind HTTPS (see docs/ACCOUNTS.md) before anyone signs in from "
              "elsewhere.", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="netmonlt", description="Lightweight network monitor")
    parser.add_argument("--app", action="store_true",
                        help="easy mode: set everything up in the browser and keep your data in "
                             "your user folder (no --inventory or --db needed)")
    parser.add_argument("--public-demo", action="store_true",
                        help="the simulated demo for a public website: read-only, rate limited, "
                             "nothing stored, real monitoring impossible")
    parser.add_argument("--trusted-proxies", metavar="ADDRESSES", default=None,
                        help="the addresses or networks of your own reverse proxy, so visitors "
                             "are told apart by the address it reports")
    parser.add_argument("--add-user", metavar="NAME",
                        help="add an account, or set a new password for one, then exit. Once there "
                             "is an account, everybody has to sign in")
    parser.add_argument("--role", choices=ROLES,
                        help="with --add-user: operator (default) may make changes, viewer may "
                             "only look")
    parser.add_argument("--remove-user", metavar="NAME", help="remove an account, then exit")
    parser.add_argument("--list-users", action="store_true", help="list the accounts, then exit")
    parser.add_argument("--no-browser", action="store_true",
                        help="with --app: do not open the browser")
    parser.add_argument("--settings", action="store_true",
                        help="add a settings page that can edit the --inventory file "
                             "(from this computer only)")
    parser.add_argument("--inventory", type=Path, default=None,
                        help=f"YAML device inventory (default: {DEFAULT_INVENTORY})")
    parser.add_argument("--db", type=Path, default=None,
                        help=f"SQLite database file (default: {DEFAULT_DB}, "
                             f"or {DEFAULT_REAL_DB} in real mode)")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    if args.app and (args.inventory or args.db):
        parser.error("--app keeps its own files, so it cannot be combined with --inventory or --db")

    if args.public_demo and (args.app or args.settings or args.inventory or args.db):
        parser.error("--public-demo always runs the built-in demo, so it cannot be combined with "
                     "--app, --settings, --inventory or --db")
    managing = [bool(args.add_user), bool(args.remove_user), args.list_users]
    if sum(managing) > 1 or (args.public_demo and any(managing)):
        parser.error("use one of --add-user, --remove-user and --list-users at a time, and not "
                     "with --public-demo")
    if args.role and not args.add_user:
        parser.error("--role only applies to --add-user")
    if any(managing):
        folder = user_data_dir() if args.app else (args.db or DEFAULT_DB).parent
        return manage_accounts(args, folder / ACCOUNTS_FILE)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    token = secrets.token_urlsafe(32)
    url = f"http://{args.host}:{args.port}"
    if args.public_demo:
        # A visitor must never be mistaken for someone on this computer, so uvicorn's default of
        # believing X-Forwarded-For from localhost is replaced by exactly what was asked for.
        runtime = Runtime(PublicDemoSource(), Builder(prepare_public_demo, open_monitor), token)
        print(f"NetMonLT public demo (simulated, read-only): {url}")
        uvicorn.run(create_webapp(runtime, public_demo_minutes=PUBLIC_DEMO_MINUTES),
                    host=args.host, port=args.port, log_level="warning", server_header=False,
                    proxy_headers=bool(args.trusted_proxies),
                    forwarded_allow_ips=args.trusted_proxies or "", limit_concurrency=300,
                    timeout_keep_alive=10)
        return 0
    builder = Builder(prepare, open_monitor)
    # Only a proxy on this computer (uvicorn's default), or one that is named, may say who a
    # visitor really is.
    serving = {"host": args.host, "port": args.port, "log_level": "warning"}
    if args.trusted_proxies:
        serving["forwarded_allow_ips"] = args.trusted_proxies
    if args.app:
        folder = user_data_dir()
        lock = OnlyCopy(folder)
        try:
            if not lock.acquire():
                port = lock.other_copy()
                where = f" at http://127.0.0.1:{port}" if port else ""
                print(f"error: NetMonLT is already running{where}, and two copies cannot share "
                      f"{folder}. Close the other one first.", file=sys.stderr)
                return 2
        except OSError as exc:
            print(f"error: cannot use {folder}: {exc}", file=sys.stderr)
            return 2
        try:
            accounts = _open_accounts(folder)
            if _refuse_open_door(args.host, accounts):
                return 2
            lock.announce(args.port)
            runtime = Runtime(AppSource(folder), builder, token)
            on_ready = None if args.no_browser else (lambda: webbrowser.open(url))
            web = create_webapp(runtime, settings=True, on_ready=on_ready,
                                accounts=accounts)
            print(f"NetMonLT is starting. Open {url} (your files: {folder})")
            _warn_unencrypted(args.host)
            uvicorn.run(web, **serving)
        except StartupError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        finally:
            lock.release()
        return 0

    path = args.inventory or DEFAULT_INVENTORY
    try:
        inventory = load_inventory(path)
    except InventoryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        if not path.exists():
            print(
                f"hint: looked for {path.resolve()}. Run netmonlt from the repository "
                "root (where the config/ folder is), pass --inventory PATH, or use --app to set "
                "it up in the browser.",
                file=sys.stderr,
            )
        return 2
    db_path = args.db or (DEFAULT_REAL_DB if inventory.mode == "real" else DEFAULT_DB)
    try:
        parts = prepare(inventory)
        accounts = _open_accounts(db_path.parent)
        if _refuse_open_door(args.host, accounts):
            return 2
        app, db = open_monitor(inventory, parts, db_path, token)
    except StartupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    runtime = Runtime(FixedSource(path, db_path), builder, token, running=(app, db, inventory))
    web = create_webapp(runtime, settings=args.settings, accounts=accounts)
    _announce(inventory)
    print(f"NetMonLT ({inventory.mode} mode, {len(inventory.devices)} devices): {url}")
    _warn_unencrypted(args.host)
    uvicorn.run(web, **serving)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
