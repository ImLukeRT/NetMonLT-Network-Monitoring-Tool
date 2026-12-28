"""Running the monitor, and swapping it for a new one when the settings change.

`Runtime` owns the current monitoring app (the one `create_app` builds), its database and its
background tasks. Saving settings builds a new one from the new inventory and swaps it in, so a
change takes effect at once and nobody has to restart anything. If the new one cannot start, the
old file is put back and the old monitor carries on.

A `source` says where the inventory and the databases live:
  * FixedSource: the one YAML file named on the command line;
  * AppSource: the user's own data folder, with a choice between the demo and their own devices.
"""

import asyncio
import contextlib
import json
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from importlib.resources import files
from pathlib import Path
from typing import Any

from netmonlt.config_file import ConfigFile, ConfigFileError
from netmonlt.inventory import Inventory, InventoryError, load_inventory, load_yaml, parse_inventory

log = logging.getLogger(__name__)

DEMO, REAL = "demo", "real"
_DEMO_FILE = "demo_devices.yaml"  # a copy of config/devices.sim.yaml inside the package


class StartupError(Exception):
    """The monitor cannot start. The message says why and what to do."""


@dataclass(frozen=True)
class Builder:
    """How to build a monitor: `prepare` checks everything that can fail without touching the
    database, and `open` opens the database and creates the app."""

    prepare: Callable[[Inventory], Any]
    open: Callable[[Inventory, Any, Path, str], tuple[Any, Any]]


def demo_inventory() -> Inventory:
    """The simulated demo that ships with the program. It touches no network."""
    data = files("netmonlt").joinpath(_DEMO_FILE).read_bytes()
    return parse_inventory(load_yaml(data, _DEMO_FILE))


class FixedSource:
    """One YAML file, chosen on the command line, and its database.

    `real_db_path` is the database for when the file says `mode: real`. The file can be changed
    by hand at any time, so this is looked at on every start: simulated and real never mix.
    """

    can_choose = False
    choice = None

    def __init__(self, path: Path, db_path: Path, real_db_path: Path | None = None):
        self.config: ConfigFile | None = ConfigFile(path)
        self._path = path
        self._db_path, self._real_db_path = db_path, real_db_path or db_path

    def load(self) -> Inventory | None:
        return load_inventory(self._path)

    def db_path(self, inventory: Inventory) -> Path:
        return self._real_db_path if inventory.mode == "real" else self._db_path


class PublicDemoSource:
    """The built-in demo and nothing else, for strangers on the internet.

    It has no file, no choice and no database on disk, and changing incidents is switched off in
    the inventory itself, so this holds even if the web layer's own refusal were to fail.
    """

    can_choose = False
    choice = DEMO
    config = None

    def load(self) -> Inventory:
        demo = demo_inventory()
        return replace(demo, read_only=True, incidents=replace(
            demo.incidents, operator_actions=False, simulation_auto_documentation=False,
            simulation_auto_resolve=False))

    def db_path(self, inventory: Inventory) -> Path:
        return Path(":memory:")


class AppSource:
    """A folder of the user's own: `devices.yaml`, the databases, and which one is in use.

    The demo's settings are not editable (there is no file to change), and the demo and the real
    history are separate databases, so they can never be mixed up.
    """

    can_choose = True

    def __init__(self, folder: Path):
        self.folder = folder
        self._state = folder / "app.json"
        self._config = ConfigFile(folder / "devices.yaml")

    @property
    def choice(self) -> str | None:
        """DEMO, REAL or None (nothing chosen yet, or an unreadable state file)."""
        try:
            state = json.loads(self._state.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        chosen = state.get("active") if isinstance(state, dict) else None
        return chosen if chosen in (DEMO, REAL) else None

    def choose(self, choice: str) -> None:
        if choice not in (DEMO, REAL):
            raise ValueError(choice)
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            temporary = self._state.with_suffix(".tmp")
            temporary.write_text(json.dumps({"active": choice}), encoding="utf-8")
            temporary.replace(self._state)
        except OSError as exc:
            raise ConfigFileError(
                f"Your choice could not be saved in {self.folder} "
                f"({exc.strerror or type(exc).__name__}).") from None

    @property
    def config(self) -> ConfigFile | None:
        return self._config if self.choice == REAL else None

    def load(self) -> Inventory | None:
        choice = self.choice
        if choice == DEMO:
            return demo_inventory()
        if choice == REAL and self._config.path.exists():
            return load_inventory(self._config.path)
        return None

    def db_path(self, inventory: Inventory) -> Path:
        return self.folder / ("netmonlt.db" if inventory.mode == "real" else "netmonlt-demo.db")


class Runtime:
    """The running monitor. `app` is None until there is an inventory to run, and `problem` says
    why if that is because something is wrong rather than because nothing is set up yet."""

    def __init__(self, source: FixedSource | AppSource, builder: Builder, token: str,
                 *, running: tuple[Any, Any, Inventory] | None = None):
        self.source = source
        self.token = token
        self.problem: str | None = None
        self.paused = False
        self.app, self._db, self.inventory = running or (None, None, None)
        self._builder = builder
        self._context: Any = None
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        async with self._lock:
            if self.app is not None:
                await self._enter()
                return
            try:
                await self._start_from_source()
            except (InventoryError, StartupError) as exc:
                self.problem = str(exc)
                log.error("monitoring did not start: %s", exc)

    async def stop(self) -> None:
        async with self._lock:
            await self._leave()

    async def choose(self, choice: str) -> None:
        """Switch between the demo and the user's own devices (AppSource only)."""
        async with self._lock:
            previous = self.source.choice
            self.source.choose(choice)
            await self._leave()
            try:
                await self._start_from_source()
            except (InventoryError, StartupError) as exc:
                # Their own file may be broken. Say so; the page offers a way back.
                self.problem = str(exc)
                log.error("could not switch from %s to %s: %s", previous, choice, exc)

    async def restart(self) -> None:
        """Start again from the same settings, for example after a missing secret was stored."""
        async with self._lock:
            await self._leave()
            try:
                await self._start_from_source()
            except (InventoryError, StartupError) as exc:
                self.problem = str(exc)
                log.error("monitoring did not start: %s", exc)

    async def renew(self, linger_s: float = 5.0) -> None:
        """Replace the monitor with a fresh one without a gap: the old one goes on answering
        requests it has already begun. Only for a database in memory (the public demo)."""
        async with self._lock:
            old_context, old_db = self._context, self._db
            self._context = None
            await self._start_from_source()
        await asyncio.sleep(linger_s)
        if old_context is not None:
            await old_context.__aexit__(None, None, None)
        if old_db is not None:
            old_db.close()

    async def set_paused(self, paused: bool) -> None:
        """Stop or resume measuring. While paused the dashboard still shows the history, and
        nothing is contacted. Resuming after a long pause raises no alerts about the gap."""
        async with self._lock:
            if paused == self.paused:
                return
            self.paused = paused
            if self.app is None:
                return
            if paused:
                await self._stop_tasks()
            else:
                await self._enter()

    async def save(self, raw: dict, *, revision: str, replace_hand_edited: bool) -> None:
        """Write new settings and run them. On any failure the old settings are still running."""
        config = self.source.config
        if config is None:
            raise ConfigFileError("The demo's settings cannot be changed.")
        async with self._lock:
            parts = await asyncio.to_thread(self._builder.prepare, parse_inventory(raw))
            inventory, old = await asyncio.to_thread(
                config.save, raw, revision=revision, replace_hand_edited=replace_hand_edited)
            await self._leave()
            try:
                await self._open(inventory, parts)
            except StartupError:
                await asyncio.to_thread(config.undo, old)
                with contextlib.suppress(InventoryError, StartupError):
                    await self._start_from_source()
                raise

    # ---- the lock is held by the caller of everything below
    async def _start_from_source(self) -> None:
        self.problem = None
        inventory = await asyncio.to_thread(self.source.load)
        if inventory is None:
            return
        parts = await asyncio.to_thread(self._builder.prepare, inventory)
        await self._open(inventory, parts)

    async def _open(self, inventory: Inventory, parts: Any) -> None:
        app, db = self._builder.open(inventory, parts, self.source.db_path(inventory), self.token)
        self.app, self._db, self.inventory = app, db, inventory
        self.problem = None
        await self._enter()

    async def _enter(self) -> None:
        if self.paused:
            return
        self._context = self.app.router.lifespan_context(self.app)
        await self._context.__aenter__()

    async def _stop_tasks(self) -> None:
        context, self._context = self._context, None
        if context is not None:
            await context.__aexit__(None, None, None)

    async def _leave(self) -> None:
        db = self._db
        self.app = self._db = self.inventory = None
        await self._stop_tasks()
        if db is not None:
            with contextlib.suppress(sqlite3.Error):
                db.close()
