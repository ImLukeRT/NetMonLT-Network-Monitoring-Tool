"""The desktop app: ports, one copy at a time, pausing, the tray menu, and start-up problems.

Only loopback sockets on this computer are used."""

import http.client
import json
import socket
import sys
import types

import pytest

from netmonlt import desktop, only_copy
from netmonlt.domain import WifiConfig
from netmonlt.only_copy import OnlyCopy, is_netmonlt
from netmonlt.wifi_windows import WindowsWifiSource
from webapp_helpers import SEND, AppSource, make_runtime


def get(port, path):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("GET", path)
    return json.loads(connection.getresponse().read())


@pytest.fixture
def busy():
    """A port some other program is listening on."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        yield s.getsockname()[1]


@pytest.fixture
def service(tmp_path):
    svc = desktop.Service(make_runtime(AppSource(tmp_path)), desktop.claim_port(0))
    assert svc.start()
    yield svc
    svc.stop()


# ------------------------------------------------------------------ ports
def test_a_busy_port_is_stepped_over(busy):
    with desktop.claim_port(busy) as sock:
        host, port = sock.getsockname()
        assert host == "127.0.0.1" and port != busy


def test_when_every_usual_port_is_busy_the_system_picks_one(monkeypatch, busy):
    monkeypatch.setattr(desktop, "PORTS_TO_TRY", 1)
    with desktop.claim_port(busy) as sock:
        assert sock.getsockname()[1] not in (0, busy)


def test_a_claimed_port_cannot_be_taken_by_someone_else():
    with desktop.claim_port(0) as sock, socket.socket() as other:
        with pytest.raises(OSError):
            other.bind(("127.0.0.1", sock.getsockname()[1]))


# ------------------------------------------------------------------ one copy
def test_only_one_copy_per_folder_and_the_second_finds_the_first(tmp_path, service):
    first, second = OnlyCopy(tmp_path / "home"), OnlyCopy(tmp_path / "home")
    assert first.acquire() and not second.acquire()
    assert second.other_copy() is None  # still starting: no port announced yet
    first.announce(service.port)
    assert second.other_copy() == service.port
    first.release()
    assert second.other_copy() is None and second.acquire()
    second.release()


@pytest.mark.parametrize("note", ["", "[]", "{}", '{"port": "80"}', '{"port": 0}', '{"port": 1e9}'])
def test_a_damaged_note_is_ignored(tmp_path, note):
    (tmp_path / "running.json").write_text(note, encoding="utf-8")
    assert OnlyCopy(tmp_path).other_copy() is None


def test_another_program_on_the_port_is_not_mistaken_for_netmonlt(busy, service):
    assert is_netmonlt(service.port)
    assert not is_netmonlt(busy, timeout_s=0.3)


def test_starting_a_second_time_opens_the_browser_at_the_first(tmp_path, service, monkeypatch):
    opened = []
    monkeypatch.setattr(desktop.webbrowser, "open", opened.append)
    lock = OnlyCopy(desktop.user_data_dir())
    assert lock.acquire()
    lock.announce(service.port)
    try:
        assert desktop.main([]) == 0
    finally:
        lock.release()
    assert opened == [service.url]


def test_a_copy_that_never_answers_is_explained(monkeypatch):
    told = []
    monkeypatch.setattr(desktop, "tell", told.append)
    monkeypatch.setattr(desktop, "START_TIMEOUT_S", 0.1)
    lock = OnlyCopy(desktop.user_data_dir())
    assert lock.acquire()
    try:
        assert desktop.main([]) == 1
    finally:
        lock.release()
    assert "already running" in told[0] and "Task Manager" in told[0]


# ------------------------------------------------------------------ running and pausing
def choose_demo(service):
    connection = http.client.HTTPConnection("127.0.0.1", service.port, timeout=10)
    connection.request("POST", "/api/setup", json.dumps({"choice": "demo"}), headers=SEND)
    assert connection.getresponse().status == 200


def test_pausing_stops_checking_but_keeps_the_dashboard(service):
    choose_demo(service)
    db = service.runtime._db
    service.set_paused(True)
    service.set_paused(True)  # twice is harmless
    assert get(service.port, "/api/devices")["paused"] is True
    count = db._conn.execute("SELECT COUNT(*) FROM checks").fetchone()[0]
    assert service.runtime._context is None  # no background task is left
    service.set_paused(False)
    assert service.runtime._context is not None
    assert get(service.port, "/api/devices")["paused"] is False
    assert db._conn.execute("SELECT COUNT(*) FROM checks").fetchone()[0] >= count


def test_choosing_devices_while_paused_does_not_start_checking(service):
    service.set_paused(True)
    choose_demo(service)
    assert service.runtime.app is not None and service.runtime._context is None


class FakeTray:
    """A stand-in for pystray that clicks through the menu instead of drawing it."""

    def __init__(self, clicks):
        self.log, tray = [], self

        class Menu:
            SEPARATOR = None

            def __init__(self, *items):
                self.items = [i for i in items if i is not None]

        class MenuItem:
            def __init__(self, text, action, default=False):
                self.text, self.action, self.default = text, action, default

            def label(self):
                return self.text(self) if callable(self.text) else self.text

        class Icon:
            def __init__(self, name, image, title, menu):
                self.icon, self.title, self.menu, self.running = image, title, menu, False

            def run(self):
                self.running = True
                for wanted in clicks:
                    item = next(i for i in self.menu.items if i.label() == wanted)
                    item.action(self, item)
                    tray.log.append(([i.label() for i in self.menu.items], self.title))
                    if not self.running:
                        return

            def stop(self):
                self.running = False

            def update_menu(self):
                pass

        self.module = types.SimpleNamespace(Menu=Menu, MenuItem=MenuItem, Icon=Icon)


def test_the_tray_menu_opens_pauses_resumes_and_quits(service, monkeypatch):
    opened = []
    monkeypatch.setattr(desktop.webbrowser, "open", opened.append)
    tray = FakeTray(["Open NetMonLT", "Pause monitoring", "Resume monitoring", "Quit"])
    monkeypatch.setitem(sys.modules, "pystray", tray.module)
    assert desktop.run_tray(service) is True
    assert opened == [service.url]
    assert [title for _, title in tray.log] == [
        "NetMonLT", "NetMonLT (paused)", "NetMonLT", "NetMonLT"]
    assert tray.log[1][0] == ["Open NetMonLT", "Resume monitoring", "Quit"]
    assert service.runtime.paused is False


def test_without_a_tray_the_app_still_runs(service, monkeypatch):
    monkeypatch.setitem(sys.modules, "pystray", None)
    assert desktop.run_tray(service) is False


def test_the_whole_app_starts_announces_itself_and_cleans_up(monkeypatch):
    opened, during = [], {}

    def tray(service):
        during["found"] = OnlyCopy(desktop.user_data_dir()).other_copy() == service.port
        during["home"] = get(service.port, "/healthz")
        return True  # as if Quit had been chosen

    monkeypatch.setattr(desktop.webbrowser, "open", opened.append)
    monkeypatch.setattr(desktop, "run_tray", tray)
    assert desktop.main(["--port", "0"]) == 0
    assert during == {"found": True, "home": {"ok": True, "monitoring": False}}
    assert len(opened) == 1 and opened[0].startswith("http://127.0.0.1:")
    folder = desktop.user_data_dir()
    assert not (folder / "running.json").exists() and (folder / "logs" / "netmonlt.log").exists()


def test_an_unusable_folder_is_explained(monkeypatch, tmp_path):
    told = []
    monkeypatch.setattr(desktop, "tell", told.append)
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("NETMONLT_HOME", str(blocker / "inside"))
    assert desktop.main([]) == 1
    assert "cannot use its folder" in told[0]


# ------------------------------------------------------------------ the packaged app
def test_the_packaged_app_starts_itself_as_the_wifi_helper(monkeypatch, capsys):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Apps\NetMonLT.exe")
    commands = []

    def runner(argv, _timeout):
        commands.append(argv)
        raise OSError

    source = WindowsWifiSource(WifiConfig(enabled=True, backend="wlanapi"), platform="win32",
                               runner=runner)
    with pytest.raises(Exception):  # noqa: B017 - only the command line matters here
        source._read_blocking()
    assert commands == [[r"C:\Apps\NetMonLT.exe", "--wifi-helper"]]
    assert desktop.main(["--wifi-helper"]) == 0  # and the app understands that flag
    assert "ok" in json.loads(capsys.readouterr().out)


def test_the_command_line_app_mode_shares_the_one_copy_rule(monkeypatch, capsys):
    from netmonlt.__main__ import main

    served = []
    monkeypatch.setattr("netmonlt.__main__.uvicorn.run", lambda app, **kw: served.append(kw))
    lock = OnlyCopy(desktop.user_data_dir())
    assert lock.acquire()
    assert main(["--app", "--no-browser"]) == 2 and not served
    assert "already running" in capsys.readouterr().err
    lock.release()
    assert main(["--app", "--no-browser"]) == 0 and len(served) == 1
    assert only_copy.OnlyCopy(desktop.user_data_dir()).other_copy() is None
    with pytest.raises(SystemExit):
        main(["--app", "--inventory", "x.yaml"])


def test_version_is_stated_once():
    import tomllib

    from helpers import REPO_ROOT
    from netmonlt import __version__

    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["version"] == __version__
