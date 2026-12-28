"""Noticing a device this computer has not met before, without sending anything.

Every computer keeps a short list (the ARP table) of the local addresses it has recently talked to,
or heard asking for it. This reads that list and nothing else: no ping, no probe, no scan. So it is
silent, and it is also incomplete. A device this computer never exchanges traffic with does not
appear, and one that has been there for years appears as "new" the first time the two do talk.

Hardware (MAC) addresses identify people's belongings, so they are not kept. The database stores a
keyed hash to recognise one again, and a masked form to show. Phones and laptops often use a random
address that changes, which is recognisable from one bit of it, so those are labelled: the same
phone can turn up as "new" more than once, and that is not something this can know.
"""

import asyncio
import hashlib
import hmac
import ipaddress
import logging
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from netmonlt.domain import NewDevicesConfig
from netmonlt.paths import system_tool
from netmonlt.storage import Database

log = logging.getLogger(__name__)

LEARNING_S = 900.0  # everything met in the first 15 minutes is taken as already belonging
FORGET_AFTER_S = 90 * 86400
MAX_STORED = 2000
MAX_ROWS = 4096
COMMAND_TIMEOUT_S = 10.0
_IP = r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])"
_MAC = r"(?<![0-9A-Fa-f:-])((?:[0-9A-Fa-f]{1,2}[:-]){5}[0-9A-Fa-f]{1,2})(?![0-9A-Fa-f:-])"


class NeighbourError(Exception):
    """The list could not be read. The message is plain English."""


@dataclass(frozen=True)
class Neighbour:
    ip: str
    mac: str  # lower case, colon separated

    def __repr__(self) -> str:  # never let a full address reach a log by accident
        return f"Neighbour({mask_ip(self.ip)}, {mask_mac(self.mac)})"


class NeighbourSource(Protocol):
    simulated: bool

    def read(self) -> list[Neighbour]: ...


def mask_mac(mac: str) -> str:
    """Enough to tell two devices apart by eye, not enough to identify one elsewhere."""
    parts = mac.split(":")
    return ":".join(parts[:3] + ["••", "••"] + parts[5:])


def mask_ip(ip: str) -> str:
    first, _, _, last = ip.split(".")
    return f"{first}.•.•.{last}"


def is_private_mac(mac: str) -> bool:
    """Set by software rather than by the maker: usually a randomised, changing address."""
    return bool(int(mac[:2], 16) & 0x02)


def fingerprint(mac: str, salt: str) -> str:
    return hmac.new(bytes.fromhex(salt), mac.encode(), hashlib.sha256).hexdigest()


def parse_table(text: str) -> list[Neighbour]:
    """Address pairs from `arp -a`, `arp -an` or /proc/net/arp, in any language: only the shapes of
    the addresses are looked at. Broadcast, multicast and unfinished entries are left out."""
    found: dict[str, Neighbour] = {}
    for line in text.splitlines()[:MAX_ROWS]:
        ip_match, mac_match = re.search(_IP, line), re.search(_MAC, line)
        if not ip_match or not mac_match:
            continue
        try:
            ip = ipaddress.IPv4Address(ip_match[1])
        except ValueError:
            continue
        octets = [int(part, 16) for part in re.split("[:-]", mac_match[1])]
        if ip.is_multicast or ip.is_loopback or ip.is_unspecified or not any(octets) \
                or octets[0] & 0x01:  # that bit marks group addresses, broadcast included
            continue
        mac = ":".join(f"{octet:02x}" for octet in octets)
        found.setdefault(mac, Neighbour(str(ip), mac))
    return list(found.values())


class SystemNeighbours:
    """The operating system's own list."""

    simulated = False

    def __init__(self, platform: str = sys.platform, proc: Path = Path("/proc/net/arp"),
                 run: Callable[[list[str]], str] | None = None):
        self._platform, self._proc, self._run = platform, proc, run or _run

    def read(self) -> list[Neighbour]:
        if self._platform.startswith("linux"):
            try:
                return parse_table(self._proc.read_text(encoding="ascii", errors="replace"))
            except OSError:
                raise NeighbourError("the system's list of nearby devices could not be "
                                     "read") from None
        arp = system_tool("arp", self._platform)
        if arp is None:
            raise NeighbourError("the system's 'arp' command was not found")
        return parse_table(self._run([arp, "-a" if self._platform == "win32" else "-an"]))


def _run(argv: list[str]) -> str:
    try:
        done = subprocess.run(  # noqa: S603 - a fixed, read-only command, with no shell
            argv, capture_output=True, stdin=subprocess.DEVNULL, timeout=COMMAND_TIMEOUT_S,
            check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        raise NeighbourError("the system's 'arp' command did not answer") from None
    return done.stdout[:1_000_000].decode("ascii", errors="replace")


class SimulatedNeighbours:
    """A made-up home network: five devices from the start, a stranger after 45 seconds, and a phone
    with a private address after 90. The addresses are from ranges reserved for documentation."""

    simulated = True
    _SCRIPT = ((0, 1, "00:00:5e:00:53:01"), (0, 10, "00:00:5e:00:53:0a"),
               (0, 20, "00:00:5e:00:53:14"), (0, 30, "00:00:5e:00:53:1e"),
               (0, 40, "00:00:5e:00:53:28"), (45, 77, "00:00:5e:00:53:4d"),
               (90, 88, "02:00:5e:00:53:58"))

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock, self._started = clock, clock()

    def read(self) -> list[Neighbour]:
        age = self._clock() - self._started
        return [Neighbour(f"192.0.2.{last}", mac) for at, last, mac in self._SCRIPT if age >= at]


class NeighbourWatch:
    def __init__(self, db: Database, source: NeighbourSource, *,
                 clock: Callable[[], float] = time.time):
        self._db, self._source, self._clock = db, source, clock
        self._salt = db.neighbour_salt()
        self.problem: str | None = None
        self.last_read: float | None = None

    @property
    def simulated(self) -> bool:
        return self._source.simulated

    def step(self) -> int:
        """Read the list once and store what is in it. Returns how many were new."""
        now = self._clock()
        try:
            seen = self._source.read()
        except NeighbourError as exc:
            self.problem = str(exc)
            log.warning("new-device check: %s", exc)
            return 0
        self.problem, self.last_read = None, now
        new = self._db.record_neighbours(
            [{"fingerprint": fingerprint(n.mac, self._salt), "shown_mac": mask_mac(n.mac),
              "shown_ip": mask_ip(n.ip), "private_mac": is_private_mac(n.mac)} for n in seen],
            now=now, baseline_s=10.0 if self.simulated else LEARNING_S, cap=MAX_STORED,
            simulated=self.simulated)
        self._db.prune_neighbours(now - FORGET_AFTER_S)
        if new:
            log.info("%d device(s) not seen before on this network", new)
        return new


async def run_neighbours_forever(watch: NeighbourWatch, cfg: NewDevicesConfig) -> None:
    while True:
        try:
            await asyncio.to_thread(watch.step)
        except Exception as exc:  # noqa: BLE001 - never end, and never log an address
            log.error("the new-device check failed (%s)", type(exc).__name__)
        await asyncio.sleep(cfg.poll_interval_s)
