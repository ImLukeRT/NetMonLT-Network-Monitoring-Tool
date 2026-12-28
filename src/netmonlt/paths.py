"""Where NetMonLT keeps a user's files when it runs as an app (not from a project folder)."""

import os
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
