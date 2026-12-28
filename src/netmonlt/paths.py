"""Where things are: a user's files when NetMonLT runs as an app, and the system's own tools."""

import os
import shutil
import sys
from pathlib import Path


def user_data_dir() -> Path:
    """The per-user data folder, following each system's convention. Not created here.

    NETMONLT_HOME overrides it (used by the tests, and to keep two copies apart).
    """
    override = os.environ.get("NETMONLT_HOME")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Local") / "NetMonLT"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "NetMonLT"
    base = os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base else Path.home() / ".local" / "share") / "netmonlt"


def system_tool(name: str, platform: str = sys.platform) -> str | None:
    """The full path of one of the operating system's own programs, or None.

    Windows looks in the current folder before anywhere else, which for a double-clicked program
    is the folder it was downloaded to. So there, only the Windows folder itself is used.
    """
    if platform != "win32":
        return shutil.which(name)
    root = os.environ.get("SystemRoot")
    path = Path(root, "System32", f"{name}.exe") if root else None
    return str(path) if path is not None and path.is_file() else None
