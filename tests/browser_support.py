"""Driving the real page in Chromium, for the tests that need a browser.

They are skipped where Node.js, the `playwright` package or a Chromium build is missing. Set
NODE_PATH to a node_modules folder with playwright in it, and NETMONLT_CHROMIUM to a Chromium
executable, to run them elsewhere.
"""

import contextlib
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest
import uvicorn

NODE = shutil.which("node")
CHROMIUM = next((p for p in (os.environ.get("NETMONLT_CHROMIUM"), "/opt/pw-browsers/chromium")
                 if p and os.path.exists(p)), None)
SCRIPTS = Path(__file__).parent / "browser"


def node_env() -> dict | None:
    for path in (os.environ.get("NODE_PATH"), "/opt/node-tools/node_modules"):
        if path and os.path.isdir(os.path.join(path, "playwright")):
            return {**os.environ, "NODE_PATH": path}
    return None


needs_browser = pytest.mark.skipif(
    NODE is None or node_env() is None or CHROMIUM is None,
    reason="needs Node.js, playwright and a Chromium executable")


@contextlib.contextmanager
def serving(app):
    """Serve an app on a free loopback port. Yields its base URL."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(5)


def drive(script: str, base: str, *args: str) -> dict:
    """Run tests/browser/<script> and return the JSON it prints. Anything but "the browser would
    not start" (exit code 3) is a failure, not a skip."""
    proc = subprocess.run([NODE, str(SCRIPTS / script), base, CHROMIUM, *args], env=node_env(),
                          text=True, capture_output=True, timeout=120, encoding="utf-8")
    if proc.returncode == 3:
        pytest.skip(proc.stdout.strip()[:200])
    assert proc.returncode == 0, (proc.stderr + proc.stdout)[-1500:]
    return json.loads(proc.stdout)
