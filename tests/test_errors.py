"""What a person sees when something breaks inside the program: never its insides."""

import json
import runpy

import pytest
from fastapi.testclient import TestClient

from helpers import REPO_ROOT
from netmonlt import config_file, storage
from netmonlt.runtime import AppSource
from webapp_helpers import SEND, running

INSIDE = "sqlite3 failed at /home/somebody/secret-place"


@pytest.mark.parametrize("module", ["settings", "monitor"])
def test_an_unexpected_error_shows_nothing_of_itself(module, tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError(INSIDE)

    with running(AppSource(tmp_path / "home")) as (client, _):
        client.post("/api/setup", json={"choice": "real" if module == "settings" else "demo"},
                    headers=SEND)
        monkeypatch.setattr(config_file.ConfigFile, "read", broken)
        monkeypatch.setattr(storage.Database, "list_incidents", broken)
        quiet = TestClient(client.app, base_url="http://localhost:8080", client=("127.0.0.1", 1),
                           raise_server_exceptions=False)
        response = quiet.get("/api/settings" if module == "settings" else "/api/incidents")
    assert response.status_code == 500
    assert response.text == "Internal Server Error"


def findings(tmp_path, *results) -> int:
    main = runpy.run_path(str(REPO_ROOT / ".github/list_findings.py"))["main"]
    (tmp_path / "python.sarif").write_text(json.dumps({"runs": [{"results": [
        {"ruleId": rule, "message": {"text": "something"}, "locations": [{"physicalLocation": {
            "artifactLocation": {"uri": path}, "region": {"startLine": 1}}}]}
        for rule, path in results]}]}))
    return main(str(tmp_path))


def test_the_build_fails_for_anything_not_reviewed(tmp_path):
    reviewed = ("py/stack-trace-exposure", "src/netmonlt/api.py")
    assert findings(tmp_path) == 0
    assert findings(tmp_path, reviewed) == 0
    assert findings(tmp_path, reviewed, ("py/sql-injection", "src/netmonlt/api.py")) == 1
    assert findings(tmp_path, ("py/stack-trace-exposure", "src/netmonlt/storage.py")) == 1


def test_the_build_fails_if_nothing_was_checked(tmp_path):
    main = runpy.run_path(str(REPO_ROOT / ".github/list_findings.py"))["main"]
    assert main(str(tmp_path)) == 1
