"""Accounts, passwords and sessions, below the web layer."""

import sys

import pytest
from argon2 import PasswordHasher

from helpers import FakeClock
from netmonlt import accounts as acc
from netmonlt.accounts import OPERATOR, VIEWER, AccountError, Accounts

GOOD = "four-unrelated-words-here"
FAST = PasswordHasher(time_cost=1, memory_cost=64, parallelism=1)  # for tests only


@pytest.fixture
def clock():
    return FakeClock(1_000_000.0)


@pytest.fixture
def store(clock):
    accounts = Accounts(":memory:", clock=clock, hasher=FAST)
    yield accounts
    accounts.close()


def test_real_passwords_use_argon2id_with_enough_memory():
    hasher = Accounts(":memory:")._hasher
    assert hasher.type.name == "ID"
    assert hasher.memory_cost >= 19 * 1024 and hasher.time_cost >= 2  # OWASP's minimum


def test_the_password_is_never_stored(tmp_path):
    accounts = Accounts(tmp_path / "a.db", hasher=FAST)
    ident = accounts.create("luke", GOOD, OPERATOR)
    token = accounts.start_session(ident)
    accounts.close()
    stored = b"".join(p.read_bytes() for p in tmp_path.iterdir())
    assert GOOD.encode() not in stored and b"$argon2id$" in stored
    assert token.encode() not in stored  # nor anything that could be used to sign in


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file permissions")
def test_the_file_is_private_to_its_owner(tmp_path):
    Accounts(tmp_path / "a.db", hasher=FAST).close()
    assert (tmp_path / "a.db").stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("password, why", [
    ("short", "at least 12"), ("x" * 129, "at most 128"), ("abababababab", "repeats"),
    ("my-LUKE-password", "must not contain the name"),
])
def test_weak_passwords_are_refused_with_a_reason(store, password, why):
    with pytest.raises(AccountError, match=why) as caught:
        store.create("luke", password, OPERATOR)
    assert caught.value.field == "password" and not store.any()


@pytest.mark.parametrize("name", ["", " ", "a b", "<b>", "x" * 33, "-x", "x\n", "é"])
def test_bad_names_are_refused(store, name):
    if name == "x\n":
        name = "x\ny"
    with pytest.raises(AccountError) as caught:
        store.create(name, GOOD, OPERATOR)
    assert caught.value.field == "name"


def test_the_simulations_own_name_cannot_be_taken(store):
    from netmonlt.incidents import AUTO_ACTOR

    with pytest.raises(AccountError, match="reserved"):
        store.create(AUTO_ACTOR.upper(), GOOD, OPERATOR)


def test_names_are_unique_whatever_the_capitals(store):
    store.create("Luke", GOOD, OPERATOR)
    with pytest.raises(AccountError, match="already"):
        store.create("lUKE", GOOD, VIEWER)
    assert store.verify("LUKE", GOOD) is not None


def test_there_is_always_an_operator_while_there_are_accounts(store):
    with pytest.raises(AccountError, match="must be an operator"):
        store.create("first", GOOD, VIEWER)
    first = store.create("first", GOOD, OPERATOR)
    with pytest.raises(AccountError, match="must be an operator"):
        store.change(first, role=VIEWER)
    second = store.create("second", GOOD, VIEWER)
    for attempt in (lambda: store.remove(first), lambda: store.change(first, role=VIEWER)):
        with pytest.raises(AccountError, match="only operator"):
            attempt()
    store.change(second, role=OPERATOR)
    store.remove(first)
    store.remove(second)  # the very last one may go: that switches login off
    assert not store.any()


def test_signing_in(store):
    ident = store.create("luke", GOOD, OPERATOR)
    assert store.verify("luke", GOOD) == ident
    for name, password in (("luke", GOOD + "x"), ("nobody", GOOD), ("luke", ""), ("", GOOD),
                           ("luke", "x" * 100_000), ("luke", "\ud800")):
        assert store.verify(name, password) is None


def test_an_unknown_name_costs_as_much_work_as_a_wrong_password(store, monkeypatch):
    store.create("luke", GOOD, OPERATOR)
    checked = []

    class Counting:
        def verify(self, stored, password):
            checked.append(stored.split("$")[1:4])
            return FAST.verify(stored, password)

    monkeypatch.setattr(store, "_hasher", Counting())
    assert store.verify("luke", "wrong") is None and store.verify("nobody", "wrong") is None
    assert len(checked) == 2 and checked[0] == checked[1]


def test_a_hash_with_old_settings_is_renewed_on_sign_in(store, monkeypatch):
    ident = store.create("luke", GOOD, OPERATOR)
    stronger = PasswordHasher(time_cost=2, memory_cost=128, parallelism=1)
    monkeypatch.setattr(store, "_hasher", stronger)
    assert store.verify("luke", GOOD) == ident
    now = store._conn.execute("SELECT password_hash FROM accounts").fetchone()[0]
    assert not stronger.check_needs_rehash(now) and store.verify("luke", GOOD) == ident


def test_sessions_end_when_idle_or_old(store, clock):
    ident = store.create("luke", GOOD, OPERATOR)
    token = store.start_session(ident)
    assert store.user(token).name == "luke"
    clock.now += acc.SESSION_IDLE_S + 1
    assert store.user(token) is None
    token, started = store.start_session(ident), clock.now
    while clock.now + 3600 < started + acc.SESSION_MAX_S:
        clock.now += 3600
        assert store.user(token) is not None  # in use, so never idle
    clock.now = started + acc.SESSION_MAX_S + 1
    assert store.user(token) is None


def test_every_session_is_different_and_nonsense_is_nobody(store):
    ident = store.create("luke", GOOD, OPERATOR)
    one, two = store.start_session(ident), store.start_session(ident)
    assert one != two and len(one) >= 43
    assert store.user(one).csrf != store.user(two).csrf
    digest = store._conn.execute("SELECT token_hash FROM sessions").fetchone()[0]
    for token in (None, "", "x", one + "x", digest, "\ud800", "x" * 10_000):
        assert store.user(token) is None
    store.end_session(one)
    assert store.user(one) is None and store.user(two) is not None


def test_changes_take_effect_on_open_sessions_at_once(store):
    first = store.create("first", GOOD, OPERATOR)
    second = store.create("second", GOOD, OPERATOR)
    token = store.start_session(second)
    store.change(second, role=VIEWER)
    assert store.user(token).role == VIEWER
    store.set_password(second, "another-good-phrase")
    assert store.user(token) is None and store.verify("second", GOOD) is None
    token = store.start_session(second)
    store.remove(second)
    assert store.user(token) is None and store.list()[0]["id"] == first


def test_a_new_account_never_inherits_an_old_ones_number(store):
    store.create("first", GOOD, OPERATOR)
    old = store.create("old", GOOD, VIEWER)
    store.remove(old)
    assert store.create("new", GOOD, VIEWER) != old


def test_the_user_does_not_print_its_token(store):
    user = store.user(store.start_session(store.create("luke", GOOD, OPERATOR)))
    assert user.csrf not in repr(user)
