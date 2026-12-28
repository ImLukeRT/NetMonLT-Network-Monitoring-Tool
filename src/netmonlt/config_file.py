"""Safely reading and rewriting the YAML inventory from the settings page.

The file stays the source of truth and stays editable by hand, so saving is careful:
  * the new content is validated by the same parser that loads it, before anything is written;
  * the old file is copied to a `backups` folder first;
  * the new file is written beside the old one and then swapped in, so a crash or a full disk
    leaves either the old file or the new one, never half of one;
  * a file this page did not write (or that was edited since) is only replaced if the person
    agrees, because rewriting it loses its comments and layout;
  * a file that changed after the page was opened is never overwritten.
"""

import contextlib
import hashlib
import os
import re
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from netmonlt.inventory import Inventory, InventoryError, load_yaml, parse_inventory

_HEADER = (
    "# Saved by the NetMonLT settings page. You can still edit this file by hand: the settings\n"
    "# page will notice, and ask before replacing it.\n"
)
_CHECK = "# netmonlt-check: "
_CHECK_RE = re.compile(rb"\A(?:#[^\n]*\n)*?# netmonlt-check: ([0-9a-f]{64})\n")
MAX_BACKUPS = 20
MAX_FILE_BYTES = 1024 * 1024
NO_FILE = "none"  # the revision of a file that does not exist yet


class ConfigFileError(Exception):
    """The file cannot be read or written. The message says what to do about it."""


class HandEditedError(ConfigFileError):
    """The file was not written by the settings page, or was edited since."""


class ChangedError(ConfigFileError):
    """The file changed after the settings page was opened."""


@dataclass(frozen=True)
class Snapshot:
    raw: dict | None  # None: there is no file yet
    revision: str
    managed: bool  # written by the settings page and untouched since


def _is_managed(data: bytes) -> bool:
    match = _CHECK_RE.match(data)
    return bool(match) and hashlib.sha256(data[match.end():]).hexdigest() == match[1].decode()


def render(raw: dict) -> bytes:
    """The file's bytes: a short explanation, a checksum of what follows, and the YAML."""
    body = yaml.safe_dump(raw, sort_keys=False, allow_unicode=True, width=100).encode("utf-8")
    return (_HEADER + _CHECK + hashlib.sha256(body).hexdigest() + "\n").encode("utf-8") + body


class ConfigFile:
    def __init__(self, path: str | Path):
        # Resolved, so that a symbolic link is followed rather than replaced by a plain file.
        self.path = Path(path).resolve()
        self._lock = threading.Lock()

    @property
    def backup_dir(self) -> Path:
        return self.path.parent / "backups"

    def _bytes(self) -> bytes | None:
        try:
            if self.path.stat().st_size > MAX_FILE_BYTES:
                raise ConfigFileError(f"{self.path.name} is too large to be a device list")
            return self.path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise ConfigFileError(
                f"{self.path.name} could not be read ({exc.strerror or type(exc).__name__}). "
                "Check that you have permission to open it.") from None

    def read(self) -> Snapshot:
        data = self._bytes()
        if data is None:
            return Snapshot(None, NO_FILE, managed=True)
        raw = load_yaml(data, self.path)
        if not isinstance(raw, dict):
            raise InventoryError("inventory must be a YAML mapping with a 'devices' list")
        return Snapshot(raw, hashlib.sha256(data).hexdigest(), _is_managed(data))

    def save(self, raw: dict, *, revision: str, replace_hand_edited: bool = False
             ) -> tuple[Inventory, bytes | None]:
        """Validate and write `raw`. Returns the inventory and the previous bytes (for undo)."""
        inventory = parse_inventory(raw)
        data = render(raw)
        if load_yaml(data, self.path) != raw:  # it must read back as exactly what was meant
            raise ConfigFileError("these settings could not be written as YAML without changing")
        with self._lock:
            old = self._bytes()
            current = NO_FILE if old is None else hashlib.sha256(old).hexdigest()
            if current != revision:
                raise ChangedError(
                    f"{self.path.name} changed after you opened this page. Reload the page to see "
                    "the current settings, then make your change again.")
            if old is not None and not _is_managed(old) and not replace_hand_edited:
                raise HandEditedError(
                    f"{self.path.name} was written or edited by hand. Saving will rewrite it: your "
                    "settings are kept, but comments and layout are lost. A backup is made first.")
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                if old is not None:
                    self._back_up()
                self._swap_in(data)
            except OSError as exc:
                raise ConfigFileError(
                    f"{self.path.name} could not be saved ({exc.strerror or type(exc).__name__}). "
                    "Check that the disk is not full, that you may write to its folder, and that "
                    "no other program has the file open. Nothing was changed.") from None
        return inventory, old

    def undo(self, old: bytes | None) -> None:
        """Put the previous content back after a save that turned out not to work."""
        with self._lock:
            if old is None:
                self.path.unlink(missing_ok=True)
            else:
                self._swap_in(old)

    def _back_up(self) -> None:
        self.backup_dir.mkdir(exist_ok=True)
        pattern = re.compile(re.escape(self.path.stem) + r"\.(\d{8}-\d{6})(?:-(\d+))?"
                             + re.escape(self.path.suffix))
        ours = [(m[1], int(m[2] or 0), p) for p in self.backup_dir.iterdir()
                if (m := pattern.fullmatch(p.name))]
        stamp = time.strftime("%Y%m%d-%H%M%S")
        same_second = [n for made, n, _ in ours if made == stamp]
        n = max(same_second) + 1 if same_second else 0
        suffix = f"-{n}" if n else ""
        target = self.backup_dir / f"{self.path.stem}.{stamp}{suffix}{self.path.suffix}"
        shutil.copy2(self.path, target)
        for *_, stale in sorted([*ours, (stamp, n, target)])[:-MAX_BACKUPS]:  # oldest first
            stale.unlink(missing_ok=True)

    def _swap_in(self, data: bytes) -> None:
        fd, name = tempfile.mkstemp(prefix=f".{self.path.name}.", dir=self.path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:  # mkstemp makes it readable by the owner only
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            with contextlib.suppress(OSError):  # keep the permissions the user chose
                shutil.copymode(self.path, name)
            os.replace(name, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(name)
            raise


def empty_real_inventory() -> dict[str, Any]:
    """The starting point for "add my own devices": real mode, nothing listed yet."""
    return {"mode": "real", "poll_interval_s": 10, "devices": []}
