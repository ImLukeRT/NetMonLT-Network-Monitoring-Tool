"""The operating system's own programs are used, never a file of the same name lying nearby.

Windows looks in the current folder first, and for a program that is double-clicked that is
wherever it was downloaded to."""

import ctypes
import sys

import pytest

from netmonlt import neighbours, wifi_wlanapi
from netmonlt.domain import WifiConfig
from netmonlt.paths import system_tool
from netmonlt.probes import IcmpProber
from netmonlt.wifi import WifiError
from netmonlt.wifi_windows import WindowsWifiSource


@pytest.fixture
def windows(tmp_path, monkeypatch):
    """A Windows folder with the real tools, and a downloads folder with impostors."""
    system, downloads = tmp_path / "Windows" / "System32", tmp_path / "Downloads"
    for folder in (system, downloads):
        folder.mkdir(parents=True)
        for name in ("ping", "arp", "netsh"):
            for spelling in (name, f"{name}.exe"):
                (folder / spelling).write_bytes(b"")
                (folder / spelling).chmod(0o755)
    monkeypatch.setenv("SystemRoot", str(system.parent))
    monkeypatch.setenv("PATH", str(downloads))
    monkeypatch.chdir(downloads)
    return system


def test_ping_comes_from_the_windows_folder(windows):
    assert IcmpProber(platform="win32")._resolve_ping() == str(windows / "ping.exe")


def test_arp_comes_from_the_windows_folder(windows):
    ran = []
    neighbours.SystemNeighbours("win32", run=lambda argv: ran.append(argv) or "").read()
    assert ran == [[str(windows / "arp.exe"), "-a"]]


def test_netsh_comes_from_the_windows_folder(windows):
    ran = []

    def runner(argv, timeout_s):
        ran.append(argv[0])
        raise OSError

    source = WindowsWifiSource(
        WifiConfig(enabled=True, backend="netsh"), runner=runner, platform="win32")
    with pytest.raises(WifiError):
        source._via_netsh()
    assert ran == [str(windows / "netsh.exe")]


def test_a_missing_tool_is_not_looked_for_anywhere_else(windows, monkeypatch):
    (windows / "ping.exe").unlink()
    assert system_tool("ping", "win32") is None
    monkeypatch.delenv("SystemRoot")
    assert system_tool("arp", "win32") is None


def test_the_wifi_library_is_loaded_only_from_the_windows_folder(monkeypatch):
    asked = []

    def load(name, **options):
        asked.append((name, options))
        raise OSError

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", load, raising=False)
    with pytest.raises(WifiError):
        wifi_wlanapi.CtypesWlanApi()
    assert asked == [("wlanapi.dll", {"winmode": 0x800})]  # LOAD_LIBRARY_SEARCH_SYSTEM32
