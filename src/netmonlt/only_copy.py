"""One running copy per data folder, and finding the one that is already running."""

import contextlib
import http.client
import json
import sys
from pathlib import Path
from typing import Any


class OnlyCopy:
    """Holds a lock file for as long as the app runs, so there is one copy per data folder."""

    def __init__(self, folder: Path):
        self._folder = folder
        self._file: Any = None
        self._note = folder / "running.json"

    def acquire(self) -> bool:
        self._folder.mkdir(parents=True, exist_ok=True)
        file = open(self._folder / "running.lock", "a+b")  # noqa: SIM115 - held until release
        try:
            if sys.platform == "win32":
                import msvcrt

                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            file.close()
            return False
        self._file = file
        self._note.unlink(missing_ok=True)  # left over from a copy that was ended abruptly
        return True

    def announce(self, port: int) -> None:
        self._note.write_text(json.dumps({"port": port}), encoding="utf-8")

    def release(self) -> None:
        if self._file is not None:
            with contextlib.suppress(OSError):
                self._note.unlink(missing_ok=True)
            self._file.close()  # closing also releases the lock
            self._file = None

    def other_copy(self) -> int | None:
        """The port of the copy that holds the lock, if it is answering."""
        try:
            port = json.loads(self._note.read_text(encoding="utf-8"))["port"]
            if not isinstance(port, int) or not 1 <= port <= 65535:
                return None
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return port if is_netmonlt(port) else None


def is_netmonlt(port: int, timeout_s: float = 2.0) -> bool:
    """Whether NetMonLT is what answers on this port of this computer."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout_s)
    try:
        connection.request("GET", "/api/app")
        body = json.loads(connection.getresponse().read(4096))
        return isinstance(body, dict) and body.get("app") == "NetMonLT"
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        connection.close()
