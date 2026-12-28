"""Secrets come from the environment or the system's protected store, and never leak."""

import logging
import sys
import types

import pytest

from netmonlt import secret_store
from netmonlt.runtime import StartupError
from netmonlt.snmp import SnmpConfigError, load_credentials
from webapp_helpers import SEND, FixedSource, Prepare, running

NAME = "NETMONLT_SNMP_SW_AUTH_KEY"
SECRET = "correct horse battery"
FILE = """\
mode: real
poll_interval_s: 10
devices:
  - name: switch
    address: 192.0.2.2
    authorized: true
    snmp: {enabled: true, credentials_env: NETMONLT_SNMP_SW}
"""


class Vault:
    """Looks like the Windows Credential Manager backend."""

    __module__ = "keyring.backends.Windows"

    def __init__(self):
        self.kept, self.broken = {}, False

    def get_password(self, service, name):
        if self.broken:
            raise RuntimeError(f"locked: {SECRET}")
        return self.kept.get((service, name))

    def set_password(self, service, name, value):
        if self.broken:
            raise RuntimeError(f"could not store {value}")
        self.kept[service, name] = value

    def delete_password(self, service, name):
        del self.kept[service, name]


@pytest.fixture
def vault(monkeypatch):
    v = Vault()
    monkeypatch.setattr(secret_store, "_backend", lambda: (v, "Windows Credential Manager"))
    return v


def test_an_environment_variable_wins_over_the_store(vault, monkeypatch):
    assert secret_store.get(NAME) is None and secret_store.source(NAME) is None
    secret_store.put(NAME, SECRET)
    assert vault.kept == {("NetMonLT", NAME): SECRET}
    assert (secret_store.get(NAME), secret_store.source(NAME)) == (SECRET, "store")
    monkeypatch.setenv(NAME, "from the environment")
    assert secret_store.get(NAME) == "from the environment"
    assert secret_store.source(NAME) == "environment"


def test_storing_nothing_removes_it(vault):
    secret_store.put(NAME, SECRET)
    secret_store.put(NAME, "")
    secret_store.put(NAME, "")  # removing what is not there is fine
    assert vault.kept == {}


def test_a_store_that_fails_is_reported_without_the_secret(vault):
    vault.broken = True
    assert secret_store.get(NAME) is None
    with pytest.raises(secret_store.SecretStoreError) as caught:
        secret_store.put(NAME, SECRET)
    assert SECRET not in str(caught.value) and caught.value.__cause__ is None


@pytest.mark.parametrize("name", ["", "lower", "A B", "A" * 81, "../X", "A\n"])
def test_odd_names_are_refused(vault, name):
    with pytest.raises(secret_store.SecretStoreError):
        secret_store.put(name, SECRET)


@pytest.mark.parametrize("value", ["x" * 1025, "a\nb", "a\x00b"])
def test_unusable_values_are_refused(vault, value):
    with pytest.raises(secret_store.SecretStoreError) as caught:
        secret_store.put(NAME, value)
    assert value not in str(caught.value) and vault.kept == {}


def test_snmp_credentials_can_come_from_the_store(vault):
    from netmonlt.domain import SnmpConfig

    config = SnmpConfig("NETMONLT_SNMP_SW")
    with pytest.raises(SnmpConfigError, match="missing"):
        load_credentials(config)
    for end in ("USER", "AUTH_KEY", "PRIV_KEY"):
        secret_store.put(f"NETMONLT_SNMP_SW_{end}", f"{end}-{SECRET}")
    assert load_credentials(config).priv_key == f"PRIV_KEY-{SECRET}"


def _fake_keyring(monkeypatch, *backends):
    """Install a stand-in `keyring` package whose active keyring chains `backends`."""
    monkeypatch.undo()  # the autouse stub of _backend: this test needs the real one
    chainer = types.ModuleType("keyring.backends.chainer")
    chainer.ChainerBackend = type("ChainerBackend", (), {"backends": list(backends)})
    keyring = types.ModuleType("keyring")
    keyring.get_keyring = lambda: chainer.ChainerBackend()
    package = types.ModuleType("keyring.backends")
    keyring.backends, package.chainer = package, chainer
    for name, module in (("keyring", keyring), ("keyring.backends", package),
                         ("keyring.backends.chainer", chainer)):
        monkeypatch.setitem(sys.modules, name, module)


def test_only_the_systems_own_protected_stores_are_trusted(monkeypatch):
    plain = type("PlaintextKeyring", (), {"__module__": "keyrings.alt.file"})()
    null = type("Keyring", (), {"__module__": "keyring.backends.null"})()
    _fake_keyring(monkeypatch, plain, null)
    assert secret_store.store_label() is None
    vault = Vault()
    _fake_keyring(monkeypatch, plain, vault)
    assert secret_store._backend() == (vault, "Windows Credential Manager")


def test_without_the_keyring_package_only_the_environment_is_used(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setitem(sys.modules, "keyring", None)  # makes `import keyring` fail
    assert secret_store.store_label() is None and secret_store.get(NAME) is None
    with pytest.raises(secret_store.SecretStoreError, match=NAME):
        secret_store.put(NAME, SECRET)


# ------------------------------------------------------------------ through the settings page
class NeedsSecrets(Prepare):
    def __call__(self, inventory):
        parts = super().__call__(inventory)
        try:
            for device in inventory.snmp_devices:
                load_credentials(device.snmp)
        except SnmpConfigError as exc:
            raise StartupError(str(exc)) from None
        return parts


def put_secret(client, name, value):
    return client.put("/api/settings/secret", json={"name": name, "value": value}, headers=SEND)


def test_entering_the_missing_passwords_starts_monitoring(vault, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    path = tmp_path / "devices.yaml"
    path.write_text(FILE, encoding="utf-8")
    with running(FixedSource(path, tmp_path / "x.db"), NeedsSecrets()) as (client, runtime):
        shown = client.get("/api/settings").json()
        assert "SNMP passwords are missing" in shown["problem"]
        assert [s["source"] for s in shown["secrets"]] == [None] * 3
        assert shown["secrets"][1]["label"] == "SNMPv3 authentication key for switch"
        for secret in shown["secrets"]:
            assert runtime.app is None
            answer = put_secret(client, secret["name"], SECRET)
            assert answer.status_code == 200 and SECRET not in answer.text
        assert answer.json()["problem"] is None
        assert client.get("/api/devices").status_code == 200  # running now
        after = client.get("/api/settings")
        assert SECRET not in after.text
        assert {s["source"] for s in after.json()["secrets"]} == {"store"}
    assert SECRET not in caplog.text and SECRET not in path.read_text(encoding="utf-8")
    assert SECRET.encode() not in (tmp_path / "x.db").read_bytes()


def test_the_page_can_only_store_secrets_the_file_uses(vault, tmp_path, monkeypatch):
    path = tmp_path / "devices.yaml"
    path.write_text(FILE, encoding="utf-8")
    monkeypatch.setenv(NAME, "already set outside")
    with running(FixedSource(path, tmp_path / "x.db")) as (client, _):
        assert put_secret(client, "PATH", "x").status_code == 422
        assert put_secret(client, NAME, "x").status_code == 409  # the environment has priority
        too_long = put_secret(client, "NETMONLT_SNMP_SW_USER", SECRET * 100)
        assert too_long.status_code == 422 and SECRET not in too_long.text
        body = {"name": "NETMONLT_SNMP_SW_USER", "value": SECRET}
        assert client.put("/api/settings/secret", json=body).status_code == 403  # no token
    assert vault.kept == {}
