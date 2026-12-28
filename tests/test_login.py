"""Who gets in, what each role may do, and the attacks login has to withstand."""

import re

import pytest
from fastapi.testclient import TestClient

from helpers import REPO_ROOT
from incident_helpers import T0, X, process, raise_alert
from netmonlt import __main__ as cli
from netmonlt import login
from netmonlt.accounts import ACCOUNTS_FILE, OPERATOR, VIEWER, Accounts
from netmonlt.webapp import create_webapp
from test_accounts import FAST, GOOD
from test_public_demo import WRITES
from webapp_helpers import SEND, TOKEN, AppSource, make_runtime

LAN = {"client": ("192.168.1.9", 50123), "base_url": "https://monitor.example"}
HERE = {"client": ("127.0.0.1", 50123), "base_url": "http://localhost"}


@pytest.fixture
def accounts():
    store = Accounts(":memory:", hasher=FAST)
    yield store
    store.close()


@pytest.fixture
def web(tmp_path, accounts):
    source = AppSource(tmp_path)
    source.choose("demo")
    app = create_webapp(make_runtime(source), settings=True, accounts=accounts)
    with TestClient(app, **HERE):  # runs the monitor
        yield app


@pytest.fixture
def people(accounts):
    return {"op": accounts.create("op", GOOD, OPERATOR),
            "looker": accounts.create("looker", GOOD, VIEWER)}


def browser(web, where=LAN):
    return TestClient(web, **where, follow_redirects=False)


def sign_in(client, name, password=GOOD):
    return client.post("/api/login", json={"name": name, "password": password})


def signed_in(web, name, where=LAN):
    client = browser(web, where)
    assert sign_in(client, name).status_code == 200
    return client


def token_of(client, page="/login"):
    return re.search(r'name="netmonlt-token" content="([^"]*)"', client.get(page).text)[1]


def headers(client, **extra):
    return {"X-NetMonLT-Token": token_of(client), "Content-Type": "application/json", **extra}


# ------------------------------------------------------------------ no accounts: only here
@pytest.mark.parametrize("path", ["/", "/api/devices", "/api/incidents", "/docs", "/openapi.json",
                                  "/login", "/api/app", "/nowhere"])
def test_without_accounts_other_computers_are_refused(web, path):
    answer = browser(web).get(path)
    assert answer.status_code == 403 and "add an account" in answer.text
    assert browser(web, HERE).get("/api/devices").status_code == 200


def test_without_accounts_a_page_that_renames_this_computer_is_refused(web):
    """DNS rebinding: the visitor's own browser, but addressed by the attacker's name."""
    rebound = browser(web, {"client": ("127.0.0.1", 1), "base_url": "http://evil.example"})
    assert rebound.get("/api/devices").status_code == 403


def test_the_default_is_closed(tmp_path):
    source = AppSource(tmp_path)
    source.choose("demo")
    app = create_webapp(make_runtime(source))  # accounts not mentioned at all
    with TestClient(app, **HERE):
        assert browser(app).get("/api/devices").status_code == 403


# ------------------------------------------------------------------ with accounts: everybody
@pytest.mark.parametrize("where", [LAN, HERE])
def test_everybody_has_to_sign_in_this_computer_included(web, people, where):
    client = browser(web, where)
    for page in ("/", "/settings", "/setup", "/docs", "/nowhere"):
        answer = client.get(page)
        assert (answer.status_code, answer.headers["location"]) == (303, "/login"), page
    for path in ("/api/devices", "/api/settings", "/api/accounts", "/api/incidents/1/report"):
        assert client.get(path).status_code == 401, path
    assert client.post("/api/incidents/1/acknowledge", json={}, headers=SEND).status_code == 401


def test_only_these_answer_without_signing_in(web, people):
    client = browser(web)
    assert client.get("/login").status_code == 200
    assert client.get("/healthz").json() == {"ok": True}
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/api/session").json() == {"login_required": True, "user": None}
    assert client.get("/api/app").status_code == 401
    assert TOKEN not in client.get("/login").text


@pytest.mark.parametrize("path", ["/static/../api/devices", "/static/%2e%2e/api/devices",
                                  "//api/devices", "/login/../api/devices", "/API/devices",
                                  "/api/devices/", "/healthz/../api/devices"])
def test_odd_paths_do_not_get_past_the_gate(web, people, path):
    answer = browser(web).get(path)
    assert "192.0.2" not in answer.text and answer.status_code in (303, 307, 401, 404)


def test_a_second_copy_still_recognises_the_first(web, people):
    assert browser(web, HERE).get("/api/app").json()["app"] == "NetMonLT"


def test_signing_in_and_out(web, people):
    client = signed_in(web, "op")
    assert client.get("/api/devices").status_code == 200
    assert client.get("/api/session").json()["user"] == {"name": "op", "role": "operator"}
    assert "op (operator)" in client.get("/").text
    old = dict(client.cookies)
    assert client.post("/api/logout", json={}).status_code in (403, 415)  # needs the token
    assert client.post("/api/logout", json={}, headers=headers(client)).status_code == 200
    assert client.get("/api/devices").status_code == 401
    copied = browser(web)
    copied.cookies.update(old)  # the session itself has ended, not just the cookie
    assert copied.get("/api/devices").status_code == 401


@pytest.mark.parametrize("name, password", [("op", "wrong"), ("nobody", GOOD), ("", "")])
def test_a_failed_sign_in_never_says_which_part_was_wrong(web, people, name, password, caplog):
    answer = sign_in(browser(web), name, password)
    assert answer.status_code == 401 and answer.json() == {"detail": login.WRONG}
    assert "set-cookie" not in answer.headers
    assert password == "" or password not in caplog.text


# ------------------------------------------------------------------ the cookie
def test_the_cookie_is_locked_down(web, people):
    over_https = sign_in(browser(web), "op").headers["set-cookie"]
    assert over_https.startswith("__Host-netmonlt_session=")
    for part in ("HttpOnly", "Secure", "SameSite=lax", "Path=/"):
        assert part in over_https
    assert "Domain" not in over_https
    plain = sign_in(browser(web, HERE), "op").headers["set-cookie"]
    assert plain.startswith("netmonlt_session=") and "HttpOnly" in plain and "Secure" not in plain


def test_a_cookie_planted_over_http_is_not_accepted_over_https(web, accounts, people):
    client = browser(web)
    client.cookies.set("netmonlt_session", accounts.start_session(people["op"]))
    assert client.get("/api/devices").status_code == 401


def test_signing_in_always_starts_a_new_session(web, accounts, people):
    """Session fixation: a token somebody planted beforehand must be worthless afterwards."""
    planted = accounts.start_session(people["looker"])
    answer = browser(web, HERE).post("/api/login", json={"name": "op", "password": GOOD},
                                     headers={"Cookie": f"netmonlt_session={planted}"})
    assert answer.status_code == 200 and planted not in answer.headers["set-cookie"]
    assert accounts.user(planted) is None


# ------------------------------------------------------------------ roles
def test_a_viewer_can_look_but_every_change_is_refused(web, people):
    client = signed_in(web, "looker", HERE)
    assert client.get("/api/devices").status_code == 200
    right_token = headers(client)
    extra = [("POST", "/api/accounts"), ("PUT", "/api/accounts/1"), ("DELETE", "/api/accounts/1"),
             ("POST", "/anything/added/later"), ("DELETE", "/")]
    for method, path in [*WRITES, *extra]:
        answer = client.request(method, path, json={}, headers=right_token)
        assert answer.status_code == 403 and "viewer" in answer.json()["detail"], (method, path)
    for path in ("/settings", "/setup", "/api/settings", "/api/accounts"):
        assert client.get(path).status_code == 403, path
    state = client.get("/api/incidents").json()
    assert state["can_modify"] is False and "viewer" in state["read_only_reason"]
    page = client.get("/").text
    assert 'href="/settings"' not in page and 'name="netmonlt-token" content=""' in page


@pytest.fixture
def with_incident(tmp_path, accounts, people):
    """A running demo with one incident, and its app."""
    source = AppSource(tmp_path)
    source.choose("demo")
    runtime = make_runtime(source)
    app = create_webapp(runtime, settings=True, accounts=accounts)
    with TestClient(app, **HERE):
        raise_alert(runtime._db, T0, X, device="access-switch")
        process(runtime._db, now=T0 + 1)
        ident = runtime._db.list_incidents(view="all")[0].id
        yield app, f"/api/incidents/{ident}/notes"


def test_an_operator_can_work_on_incidents_from_another_computer(with_incident):
    app, notes = with_incident
    client = signed_in(app, "op")
    send = headers(client, Origin="https://monitor.example")
    assert client.post(notes, json={"text": "on it"}, headers=send).status_code == 200
    assert client.get("/api/incidents").json()["can_modify"] is True


def test_the_record_shows_who_really_did_it(with_incident):
    app, notes = with_incident
    client = signed_in(app, "op")
    client.post(notes, json={"text": "mine", "actor": "somebody-else"}, headers=headers(client))
    timeline = client.get(notes.removesuffix("/notes")).json()["report"]["observed"]
    assert "somebody-else" not in str(timeline)
    note = next(e for e in timeline["timeline"] if e.get("text") == "mine")
    assert note["actor"] == "op"


def test_forged_requests_are_refused(with_incident):
    """CSRF: the browser sends the cookie along, so more than the cookie is needed."""
    app, notes = with_incident
    client, other = signed_in(app, "op"), signed_in(app, "op")
    good, body = headers(client), {"text": "x"}
    for bad in (
        {**good, "Origin": "https://evil.example"}, {**good, "Origin": "null"},
        {**good, "Origin": "https://monitor.example.evil.example"},
        {**good, "Origin": "http://localhost"},  # local to the attacker is not this site
        {**good, "Content-Type": "text/plain"},
        {**good, "X-NetMonLT-Token": ""}, {**good, "X-NetMonLT-Token": TOKEN},
        headers(other),  # another session's token, even of the same person
    ):
        assert client.post(notes, json=body, headers=bad).status_code in (403, 415), bad
    assert client.post(notes, json=body, headers=good).status_code == 200


def test_signing_in_cannot_be_forged_either(web, people):
    client = browser(web)
    body = {"name": "op", "password": GOOD}
    assert client.post("/api/login", json=body, headers={"Origin": "https://evil.example"}
                       ).status_code == 403
    assert client.post("/api/login", data=body).status_code in (415, 422)
    assert not client.cookies


def test_a_removed_or_demoted_person_loses_access_at_once(web, accounts, people):
    client = signed_in(web, "op")
    accounts.change(people["looker"], role=OPERATOR)
    accounts.change(people["op"], role=VIEWER)
    assert client.get("/api/settings").status_code == 403
    accounts.remove(people["op"])
    assert client.get("/api/devices").status_code == 401


# ------------------------------------------------------------------ guessing
def test_guessing_is_slowed_per_visitor_and_per_name(web, people, monkeypatch):
    codes = [sign_in(browser(web), "op", f"guess-number-{n}").status_code for n in range(9)]
    assert codes == [401] * 6 + [429] * 3
    late = sign_in(browser(web), "op")
    assert late.status_code == 429 and int(late.headers["retry-after"]) >= 1  # even if right
    elsewhere = {**LAN, "client": ("192.168.1.10", 1)}
    assert sign_in(browser(web, elsewhere), "op").status_code == 200
    many = [sign_in(browser(web, {**LAN, "client": (f"10.0.{n}.1", 1)}), "OP ", "x").status_code
            for n in range(40)]
    assert 429 in many  # spread over many addresses it is still slowed


# ------------------------------------------------------------------ changing one's own password
def test_changing_your_own_password(web, accounts, people):
    client, elsewhere = signed_in(web, "looker"), signed_in(web, "looker")

    def change(current, new):
        return client.post("/api/account/password", json={"current": current, "new": new},
                           headers=headers(client))

    assert change("wrong", "a-new-good-phrase").json()["field"] == "current"
    assert change(GOOD, "short").json()["field"] == "password"
    assert change(GOOD, "a-new-good-phrase").status_code == 200
    assert client.get("/api/devices").status_code == 200  # still signed in here
    assert elsewhere.get("/api/devices").status_code == 401  # and nowhere else


# ------------------------------------------------------------------ managing accounts
def test_the_first_account_is_added_here_and_then_login_is_required(web, accounts):
    here = browser(web, HERE)
    assert here.get("/api/accounts").json() == {"accounts": [], "you": None}
    body = {"name": "op", "password": GOOD, "role": "operator"}
    assert here.post("/api/accounts", json=body).status_code == 403  # no token
    assert here.post("/api/accounts", json={**body, "password": "short"}, headers=SEND
                     ).json()["field"] == "password"
    answer = here.post("/api/accounts", json=body, headers=SEND)
    assert answer.json()["sign_in"] is True and GOOD not in answer.text
    assert here.get("/api/devices").status_code == 401
    assert here.post("/api/accounts", json={**body, "name": "x"}, headers=SEND).status_code == 401


def test_accounts_are_managed_only_here_and_only_by_an_operator(web, accounts, people):
    away, here = signed_in(web, "op"), signed_in(web, "op", HERE)
    ident = people["looker"]
    assert away.get("/api/accounts").status_code == 403
    assert away.delete(f"/api/accounts/{ident}", headers=headers(away)).status_code == 403
    listed = here.get("/api/accounts")
    assert [a["name"] for a in listed.json()["accounts"]] == ["looker", "op"]
    assert "hash" not in listed.text and "argon2" not in listed.text
    send = headers(here)
    assert here.put(f"/api/accounts/{ident}", json={"role": "operator"}, headers=send
                    ).status_code == 200
    assert here.put(f"/api/accounts/{ident}", json={"role": "admin"}, headers=send
                    ).status_code == 422
    assert here.delete(f"/api/accounts/{ident}", headers=send).status_code == 200
    assert here.delete(f"/api/accounts/{ident}", headers=send).status_code == 422
    assert len(accounts.list()) == 1


@pytest.mark.parametrize("where", [
    LAN, {"client": ("127.0.0.1", 50123), "base_url": "http://monitor.example"}])  # DNS rebinding
def test_an_operator_elsewhere_cannot_change_settings(web, people, where, tmp_path):
    """Settings decide what this computer contacts, so even an operator must be sitting at it."""
    client = signed_in(web, "op", where)
    before = (tmp_path / "app.json").read_bytes()
    for method, path, body in (
            ("PUT", "/api/settings", {}), ("POST", "/api/setup", {"choice": "real"}),
            ("PUT", "/api/settings/secret", {"name": "NETMONLT_WEBHOOK_URL", "value": "x"})):
        answer = client.request(method, path, json=body, headers=headers(client))
        assert answer.status_code == 403 and "computer running" in answer.json()["detail"], path
    for path in ("/settings", "/setup", "/api/settings"):
        assert client.get(path).status_code == 403
    assert (tmp_path / "app.json").read_bytes() == before  # still the demo
    assert not (tmp_path / "devices.yaml").exists()


def test_a_refused_change_changes_nothing(web, accounts, people):
    """A password and a role sent together: if one is refused, so is the other."""
    here = signed_in(web, "op", HERE)
    for change in ({"password": "another-long-pass-phrase", "role": "viewer"},  # the only operator
                   {"password": "short", "role": "operator"}):
        answer = here.put(f"/api/accounts/{people['op']}", json=change, headers=headers(here))
        assert answer.status_code == 422
    assert here.put(f"/api/accounts/{people['looker']}", headers=headers(here),
                    json={"password": "short", "role": "operator"}).status_code == 422
    assert accounts.verify("op", GOOD) == people["op"]
    assert here.get("/api/devices").status_code == 200  # and still signed in
    assert [a["role"] for a in accounts.list()] == [VIEWER, OPERATOR]


def test_no_answer_repeats_a_password(web, people):
    client = browser(web)
    secret = "hunter2-hunter2"
    for body in ({"name": "op", "password": secret}, {"name": 1, "password": [secret]},
                 {"nam": "op", "password": secret}, {"name": "op", "password": secret * 200}):
        assert secret not in client.post("/api/login", json=body).text


def test_the_page_warns_when_the_connection_is_not_encrypted(web, people):
    plain = {"client": ("192.168.1.9", 1), "base_url": "http://192.168.1.5:8000"}
    assert "not encrypted" in browser(web, plain).get("/login").text
    assert "not encrypted" not in browser(web).get("/login").text
    assert "not encrypted" not in browser(web, HERE).get("/login").text


# ------------------------------------------------------------------ the command line
@pytest.fixture
def served(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(cli.uvicorn, "run", lambda app, **kw: calls.append(kw))
    monkeypatch.setattr(cli, "Accounts", lambda path: Accounts(path, hasher=FAST))
    monkeypatch.setattr(cli, "_ask_password", lambda: GOOD)
    monkeypatch.chdir(tmp_path)
    return calls


@pytest.mark.parametrize("mode", [["--app", "--no-browser"], None])
def test_it_refuses_to_open_the_door_without_accounts(served, capsys, mode, tmp_path):
    mode = mode or ["--inventory", str(REPO_ROOT / "config" / "devices.sim.yaml"),
                    "--db", str(tmp_path / "d" / "x.db")]
    for host in ("0.0.0.0", "::", "192.168.1.5", ""):
        assert cli.main([*mode, "--host", host]) == 2
        assert "--add-user" in capsys.readouterr().err
    assert served == []
    assert cli.main([*mode, "--add-user", "op"]) == 0
    assert cli.main([*mode, "--host", "0.0.0.0"]) == 0
    assert "HTTPS" in capsys.readouterr().err and served[0]["host"] == "0.0.0.0"


def test_accounts_from_the_command_line(served, capsys, tmp_path):
    db = ["--db", str(tmp_path / "x.db")]
    assert cli.main([*db, "--list-users"]) == 0 and "no accounts" in capsys.readouterr().out
    assert cli.main([*db, "--add-user", "v", "--role", "viewer"]) == 2
    assert cli.main([*db, "--add-user", "op"]) == 0
    assert cli.main([*db, "--add-user", "v", "--role", "viewer"]) == 0
    capsys.readouterr()
    cli.main([*db, "--list-users"])
    assert capsys.readouterr().out.split("\n")[:2] == ["op  (operator)", "v  (viewer)"]
    store = Accounts(tmp_path / ACCOUNTS_FILE, hasher=FAST)
    token = store.start_session(store.find("op")["id"])
    assert cli.main([*db, "--add-user", "OP"]) == 0  # a forgotten password
    assert "Changed the password" in capsys.readouterr().out and store.user(token) is None
    store.close()
    assert cli.main([*db, "--remove-user", "op"]) == 2  # the only operator
    before = (tmp_path / ACCOUNTS_FILE).read_bytes()
    assert cli.main([*db, "--add-user", "op", "--role", "viewer"]) == 2  # nor made a viewer
    assert (tmp_path / ACCOUNTS_FILE).read_bytes() == before  # so the password was kept too
    assert cli.main([*db, "--remove-user", "nobody"]) == 2
    assert cli.main([*db, "--remove-user", "v"]) == 0
    assert served == []


def test_a_proxy_has_to_be_named_to_be_believed(served, tmp_path):
    base = ["--app", "--no-browser"]
    cli.main(base)
    cli.main([*base, "--trusted-proxies", "10.0.0.2"])
    assert "forwarded_allow_ips" not in served[0]  # uvicorn's default: this computer only
    assert served[1]["forwarded_allow_ips"] == "10.0.0.2"

