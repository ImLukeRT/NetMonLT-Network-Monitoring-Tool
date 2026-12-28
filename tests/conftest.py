import pytest

from netmonlt.domain import Device, SimProfile
from netmonlt.storage import Database


@pytest.fixture(autouse=True)
def _no_system_password_store(monkeypatch, tmp_path_factory):
    """No test reads or writes this computer's real password store or data folder."""
    monkeypatch.setattr("netmonlt.secret_store._backend", lambda: None)
    monkeypatch.setenv("NETMONLT_HOME", str(tmp_path_factory.mktemp("home")))


@pytest.fixture
def db():
    database = Database(":memory:")
    yield database
    database.close()


@pytest.fixture
def devices():
    return [
        Device("alpha", "192.0.2.1", "router", SimProfile(rtt_ms=5, jitter_ms=0)),
        Device("beta", "192.0.2.2", "switch", SimProfile(rtt_ms=7, jitter_ms=0)),
    ]
