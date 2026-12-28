"""Noticing new devices: reading the system's list, masking, learning and forgetting."""

import re

import pytest

from helpers import REPO_ROOT, FakeClock
from netmonlt import neighbours as nb
from netmonlt.neighbours import Neighbour, NeighbourError, NeighbourWatch, SystemNeighbours
from netmonlt.storage import Database

T0 = 1_700_000_000.0
A = Neighbour("192.168.1.10", "3c:22:fb:12:34:56")
B = Neighbour("192.168.1.20", "a4:83:e7:ab:cd:ef")
PHONE = Neighbour("192.168.1.30", "da:a1:19:01:02:03")

WINDOWS = """
Interface: 192.168.1.5 --- 0x9
  Internet Address      Physical Address      Type
  192.168.1.1           3c-22-fb-12-34-56     dynamic
  192.168.1.255         ff-ff-ff-ff-ff-ff     static
  224.0.0.22            01-00-5e-00-00-16     static
  239.255.255.250       01-00-5e-7f-ff-fa     static
"""
GERMAN = """
Schnittstelle: 192.168.1.5 --- 0x9
  Internetadresse       Physische Adresse     Typ
  192.168.1.1           3c-22-fb-12-34-56     dynamisch
"""
LINUX = """IP address       HW type     Flags       HW address            Mask     Device
192.168.1.1      0x1         0x2         3c:22:fb:12:34:56     *        wlan0
192.168.1.9      0x1         0x0         00:00:00:00:00:00     *        wlan0
"""
MAC = """? (192.168.1.1) at 3c:22:fb:12:34:56 on en0 ifscope [ethernet]
? (192.168.1.9) at (incomplete) on en0 ifscope [ethernet]
? (192.168.1.77) at 0:1c:b3:9:85:15 on en0 ifscope [ethernet]
? (224.0.0.251) at 1:0:5e:0:0:fb on en0 ifscope permanent [ethernet]
"""


@pytest.mark.parametrize("text", [WINDOWS, GERMAN, LINUX])
def test_the_list_is_read_in_every_format_and_language(text):
    assert nb.parse_table(text) == [Neighbour("192.168.1.1", "3c:22:fb:12:34:56")]


def test_macs_write_short_hardware_addresses():
    assert [n.mac for n in nb.parse_table(MAC)] == ["3c:22:fb:12:34:56", "00:1c:b3:09:85:15"]


def test_nonsense_is_ignored():
    junk = "999.1.1.1 3c-22-fb-12-34-56\n1.2.3.4.5 3c-22-fb-12-34-56\n<b>\n192.168.1.1 zz\n\0"
    assert nb.parse_table(junk) == [] and nb.parse_table("") == []
    line = "192.168.1.1 3c-22-fb-12-34-{:02x}\n"
    assert len(nb.parse_table("".join(line.format(n % 256) for n in range(9999)))) == 256


def test_reading_the_list_uses_only_a_fixed_command_or_file(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(nb.shutil, "which", lambda name: "/usr/sbin/" + name)
    for platform, flag in (("win32", "-a"), ("darwin", "-an")):
        SystemNeighbours(platform, run=lambda argv: ran.append(argv) or WINDOWS).read()
        assert ran[-1] == ["/usr/sbin/arp", flag]
    table = tmp_path / "arp"
    table.write_text(LINUX)
    assert len(SystemNeighbours("linux", table, run=lambda a: pytest.fail("ran it")).read()) == 1


def test_it_says_when_the_list_cannot_be_read(monkeypatch, tmp_path):
    with pytest.raises(NeighbourError, match="could not be read"):
        SystemNeighbours("linux", tmp_path / "none").read()
    monkeypatch.setattr(nb.shutil, "which", lambda name: None)
    with pytest.raises(NeighbourError, match="not found"):
        SystemNeighbours("win32").read()


def test_the_module_contains_no_way_to_probe():
    """The promise is that nothing is ever sent. The code has no means to."""
    source = (REPO_ROOT / "src/netmonlt/neighbours.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(import|from)\s+(socket|http|urllib|scapy|asyncio\.sub)", source,
                         re.M)
    assert "netmonlt.probes" not in source and source.count("subprocess.run(") == 1


def test_addresses_are_masked_and_private_ones_recognised():
    assert nb.mask_mac(A.mac) == "3c:22:fb:••:••:56" and nb.mask_ip(A.ip) == "192.•.•.10"
    assert nb.is_private_mac(PHONE.mac) and not nb.is_private_mac(A.mac)
    assert "12:34" not in repr(A) and "168" not in repr(A)


class Source:
    simulated = False

    def __init__(self, *seen):
        self.seen, self.fail = list(seen), None

    def read(self):
        if self.fail:
            raise NeighbourError(self.fail)
        return self.seen


@pytest.fixture
def clock():
    return FakeClock(T0)


def states(db):
    return {d["shown_ip"]: d["state"] for d in db.list_neighbours()}


def test_what_is_there_at_first_belongs_and_what_comes_later_is_new(db, clock):
    source = Source(A)
    watch = NeighbourWatch(db, source, clock=clock)
    assert watch.step() == 0
    clock.now = T0 + nb.LEARNING_S - 1
    source.seen.append(B)
    assert watch.step() == 0
    clock.now = T0 + nb.LEARNING_S
    source.seen.append(PHONE)
    assert watch.step() == 1 and watch.step() == 0
    assert states(db) == {"192.•.•.10": "known", "192.•.•.20": "known", "192.•.•.30": "new"}
    phone = next(d for d in db.list_neighbours() if d["state"] == "new")
    assert phone["private_mac"] == 1


def test_a_device_is_recognised_by_its_hardware_address_after_a_restart(tmp_path, clock):
    path = tmp_path / "x.db"
    first = Database(path)
    NeighbourWatch(first, Source(A), clock=clock).step()
    first.close()
    clock.now += nb.LEARNING_S * 2
    second = Database(path)
    moved = Neighbour("192.168.1.99", A.mac)
    assert NeighbourWatch(second, Source(moved), clock=clock).step() == 0
    assert states(second) == {"192.•.•.99": "known"}
    second.close()


def test_no_full_address_is_ever_stored(tmp_path, clock):
    db = Database(tmp_path / "x.db")
    NeighbourWatch(db, Source(A, B, PHONE), clock=clock).step()
    db.close()
    stored = b"".join(p.read_bytes() for p in tmp_path.iterdir())
    for n in (A, B, PHONE):
        assert n.mac.encode() not in stored and n.ip.encode() not in stored
        assert n.mac.replace(":", "").encode() not in stored


def test_two_databases_store_unrelated_fingerprints():
    one, two = Database(":memory:"), Database(":memory:")
    assert nb.fingerprint(A.mac, one.neighbour_salt()) != nb.fingerprint(A.mac,
                                                                         two.neighbour_salt())
    assert one.neighbour_salt() == one.neighbour_salt()
    one.close()
    two.close()


def test_a_decision_sticks_and_undecided_devices_are_forgotten_in_time(db, clock):
    source = Source()
    watch = NeighbourWatch(db, source, clock=clock)
    watch.step()
    clock.now += nb.LEARNING_S
    source.seen = [A, B]
    watch.step()
    ids = {d["shown_ip"]: d["id"] for d in db.list_neighbours()}
    assert db.decide_neighbour(ids["192.•.•.10"], "approved", clock.now)
    assert not db.decide_neighbour(999, "approved", clock.now)
    watch.step()
    assert states(db) == {"192.•.•.10": "approved", "192.•.•.20": "new"}
    source.seen = []
    clock.now += nb.FORGET_AFTER_S + 1
    watch.step()
    assert states(db) == {"192.•.•.10": "approved"}


def test_storage_is_bounded(db, clock, monkeypatch):
    monkeypatch.setattr(nb, "MAX_STORED", 3)
    many = [Neighbour(f"192.168.1.{n}", f"3c:22:fb:00:00:{n:02x}") for n in range(1, 9)]
    NeighbourWatch(db, Source(*many), clock=clock).step()
    assert len(db.list_neighbours()) == 3


def test_a_problem_is_reported_and_clears(db, clock):
    source = Source(A)
    source.fail = "the system's 'arp' command was not found"
    watch = NeighbourWatch(db, source, clock=clock)
    assert watch.step() == 0 and watch.problem == source.fail
    source.fail = None
    watch.step()
    assert watch.problem is None and watch.last_read == T0


def test_the_demo_network_is_made_up_and_marked(db):
    monotonic, wall = FakeClock(), FakeClock(T0)
    watch = NeighbourWatch(db, nb.SimulatedNeighbours(monotonic), clock=wall)
    found = []
    for second in (0, 30, 45, 90):
        monotonic.now, wall.now = second, T0 + second
        found.append(watch.step())
    assert found == [0, 0, 1, 1]
    assert all(d["simulated"] and d["shown_ip"].startswith("192.") for d in db.list_neighbours())
    assert [d["private_mac"] for d in db.list_neighbours()][:2] == [1, 0]
