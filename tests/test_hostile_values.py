"""Values nobody would type: every route answers with a refusal, never with a server error."""

import json
import re

import pytest

from incident_helpers import T0, X, process, raise_alert
from netmonlt.accounts import Accounts
from test_accounts import FAST
from test_public_demo import WRITES
from webapp_helpers import SEND, AppSource, running

HUGE = str(10**30)
VALUES = (HUGE, "-" + HUGE, "9223372036854775808", "nan", "inf", "-1", "%00", "%ED%A0%80", "'--",
          "%F0%9F%92%A9", "a" * 3000, "..%2f..%2fetc%2fpasswd", "")


@pytest.fixture
def client(tmp_path):
    source = AppSource(tmp_path)
    source.choose("demo")
    with running(source, accounts=Accounts(":memory:", hasher=FAST)) as (client, runtime):
        db = runtime._db
        raise_alert(db, T0, X, device="access-switch")
        process(db)
        yield client


def test_every_value_a_reader_can_send(client):
    tried = 0
    for path, methods in client.get("/openapi.json").json()["paths"].items():
        if "get" not in methods:
            continue
        named = re.sub(r"\{(incident_id|account_id|device_id)\}", "1",
                       path.replace("{name}", "access-switch"))
        for value in VALUES:
            for part in re.findall(r"\{\w+\}", path):
                client.get(path.replace(part, value))  # the client raises on a server error
                tried += 1
            for parameter in methods["get"].get("parameters", []):
                if parameter["in"] == "query":
                    client.get(f"{named}?device=access-switch&{parameter['name']}={value}")
                    tried += 1
    assert tried > 200


BODIES = {"notes": {"text": "x"}, "reopen": {"reason": "x" * 20}, "accounts": {"role": "viewer"},
          "resolve": {"resolution_summary": "x" * 20}, "report": {"impact_assessment": "x"},
          "decision": {"decision": "ignore"}}


def test_an_enormous_number_in_a_change(client):
    tried = 0
    for method, path in [*WRITES, ("PUT", "/api/accounts/1"), ("DELETE", "/api/accounts/1")]:
        numbered = re.sub(r"/1\b", "/" + HUGE, path)
        if numbered != path:
            body = next((b for word, b in BODIES.items() if word in path), {})
            answer = client.request(method, numbered, headers=SEND, json=body)
            assert answer.status_code == 422, (method, path)
            assert [e["loc"][0] for e in answer.json()["detail"]] == ["path"], (method, path)
            tried += 1
    assert tried >= 8


def test_broken_text_is_refused_and_not_repeated(client):
    path = "/api/incidents/1/notes"
    for body in (b'{"text": "\\ud800"}', b'{"text": "fine", "\\ud800": 1}'):
        assert client.post(path, content=body, headers=SEND).status_code == 422
    answer = client.post(path, content=json.dumps({"text": 5, "actor": "PRIVATE" * 9}),
                         headers=SEND)
    assert answer.status_code == 422 and "PRIVATE" not in answer.text
    assert {tuple(e) for e in answer.json()["detail"]} == {("loc", "msg", "type")}
