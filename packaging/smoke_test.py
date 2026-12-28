"""Check that the built program really runs: `python packaging/smoke_test.py dist/NetMonLT.exe`.

Uses only the standard library and only this computer. It starts the program with an empty data
folder, goes through first-run setup, waits for the demo to measure something, starts a second copy,
adds an
account and signs in, and tries the Wi-Fi helper.
"""

import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def ask(port, method, path, body=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.request(method, path, None if body is None else json.dumps(body), headers or {})
    response = connection.getresponse()
    return response.status, response.read().decode("utf-8")


def wait_for(what, check, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if (found := check()):
                print(f"ok: {what}")
                return found
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(0.5)
    raise SystemExit(f"FAILED: {what} (waited {seconds} s)")


def main():
    program = str(Path(sys.argv[1]).resolve())
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
        env = {**os.environ, "NETMONLT_HOME": home}
        note = Path(home) / "running.json"
        app = subprocess.Popen([program, "--no-browser", "--no-tray"], env=env)
        try:
            port = wait_for("the program starts and names its port",
                            lambda: json.loads(note.read_text())["port"])
            assert ask(port, "GET", "/")[0] == 303, "a first run should lead to setup"
            page = ask(port, "GET", "/setup")[1]
            token = re.search(r'name="netmonlt-token" content="([^"]+)"', page)[1]
            assert ask(port, "GET", "/static/app.css")[0] == 200, "static files are missing"
            status, answer = ask(port, "POST", "/api/setup", {"choice": "demo"}, {
                "Content-Type": "application/json", "X-NetMonLT-Token": token})
            assert status == 200, answer
            assert "SIMULATED DATA" in ask(port, "GET", "/")[1]
            wait_for("the demo measures its devices", lambda: all(
                d["status"] for d in json.loads(ask(port, "GET", "/api/devices")[1])["devices"]))

            second = subprocess.run([program, "--no-browser", "--no-tray"], env=env, timeout=60)
            assert second.returncode == 0, "a second copy should hand over to the first"
            print("ok: a second copy hands over to the first")

            password = "four-unrelated-words-here"
            send = {"Content-Type": "application/json", "X-NetMonLT-Token": token}
            status, answer = ask(port, "POST", "/api/accounts", {
                "name": "check", "password": password, "role": "operator"}, send)
            assert status == 200, answer
            assert ask(port, "GET", "/api/devices")[0] == 401, "login should now be required"
            for given, expected in (("wrong", 401), (password, 200)):
                status, answer = ask(port, "POST", "/api/login", {
                    "name": "check", "password": given}, {"Content-Type": "application/json"})
                assert status == expected, answer
            print("ok: accounts and login work")

            helper = subprocess.run([program, "--wifi-helper"], env=env, timeout=60,
                                    capture_output=True)
            answer = json.loads(helper.stdout)  # any honest answer will do: CI has no Wi-Fi adapter
            assert "ok" in answer, helper.stdout
            print(f"ok: the Wi-Fi helper answers {answer}")
        finally:
            if sys.platform == "win32":  # the one-file program runs as two processes
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(app.pid)], capture_output=True)
            else:
                app.terminate()
            app.wait(20)
        log = (Path(home) / "logs" / "netmonlt.log").read_text(encoding="utf-8")
        assert "Traceback" not in log, log
    print("The built program works.")


if __name__ == "__main__":
    main()
