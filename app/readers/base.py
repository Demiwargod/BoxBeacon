"""
What every reader of smart things shares.

What it does:
    A reader is given everything that's on the network (a Nearby for each) and
    hands back the smart things it could read (a SmartThing for each). This
    file has those two, and the parts of the work that are the same for every
    make: picking out its own from the crowd, asking a couple of dozen at a
    time, and carrying on when some of them don't answer.

    `NeedsPerson` is for when a reader can't go on without somebody: a button
    to press, a password to type. Everything else that goes wrong is only a
    thing that didn't answer, which smart things do now and then.

What uses it: the readers in this folder, and app/smart_things.py.
What it needs: httpx.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import asdict, dataclass

import httpx

from ..catalogue import look_up
from ..device_types import TYPES

AT_ONCE = 24        # how many things one reader asks at the same time
PATIENCE = 6        # seconds to wait for one answer: a plug far from the Wi-Fi can take a few
MOST_NAME = 60


@dataclass(frozen=True)
class Nearby:
    """Something on the network, as much as is known about it."""

    address: str
    mac: str = ""
    name: str = ""
    maker: str = ""
    type: str = ""     # a key of app/device_types.py's TYPES
    device: str = ""   # its id, if Box Beacon watches it


@dataclass
class SmartThing:
    """One smart thing that can be on or off: a plug, one socket of an extension lead, a light..."""

    id: str                       # the same every time it's read, e.g. "shelly:a8032ab1c2d3:0"
    name: str                     # what its owner calls it
    type: str                     # a key of app/device_types.py's TYPES
    maker: str = ""
    model: str = ""
    on: bool | None = None        # None when it can't be told
    answering: bool = True
    mac: str = ""                 # its hardware address, when it's on the network itself
    address: str = ""
    room: str = ""                # where its maker's app, or Home Assistant, says it is
    floor: str = ""
    watts: float | None = None    # what it's using now
    today_wh: float | None = None    # what it has used today, if it keeps count by the day
    total_wh: float | None = None    # or ever, if that's all it keeps count of
    since: float | None = None    # when it was last switched, if it says
    signal: str = ""              # "Good", "Fair" or "Weak"
    one_of: int = 1               # how many are in the same box, such as the sockets of an extension lead
    source: str = ""              # which reader it came from. The registry fills this in

    def to_dict(self) -> dict:
        """Everything about it, for keeping between restarts."""
        return asdict(self)


class NeedsPerson(Exception):
    """A reader can't go on until somebody does something. The message says what."""


def tidy_name(text, otherwise: str = "") -> str:
    """A name as its owner wrote it, without anything that isn't writing, and not too long for the pages."""
    name = " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())
    return name[:MOST_NAME] or otherwise


def number(value) -> float | None:
    """A reading as a number, or None for one that isn't."""
    try:
        found = float(value)
    except (TypeError, ValueError):
        return None
    return found if found == found and abs(found) < 1e12 else None  # NaN is the one number that isn't itself


def strength(dbm=None, percent=None) -> str:
    """How good the Wi-Fi is where something is, in a word, from either way of measuring it."""
    if (value := number(dbm)) is not None and value < 0:
        return "Good" if value >= -67 else "Fair" if value >= -75 else "Weak"
    if (value := number(percent)) is not None and value > 0:
        return "Good" if value >= 60 else "Fair" if value >= 40 else "Weak"
    return ""


def light_by_name(name: str, usually: str) -> str:
    """The type of something that only switches something else: a light when that's what it's called, or what it usually is."""
    known = look_up(name)
    return "light" if known and known["type"] == "light" else usually


def in_iot(type_key: str) -> bool:
    """True for the types under the IoT heading."""
    return type_key in TYPES and TYPES[type_key][1] == "iot"


class Reader:
    """What app/smart_things.py expects of a reader. Each make fills in its own."""

    key = ""                          # e.g. "shelly"
    name = ""                         # what a person calls it
    makers: tuple[str, ...] = ()      # who makes them, as app/scan.py and app/catalogue.py say it
    looks_like: re.Pattern | None = None  # or what their names look like

    def __init__(self, saved=dict, transport: httpx.AsyncBaseTransport | None = None):
        """`saved()` gives what's kept in Settings for this make. Tests bring their own `transport` instead of a network."""
        self.saved, self.to_makers = saved, None  # the second is only for tests: what stands in for a maker's own website
        self.client = httpx.AsyncClient(verify=False, timeout=PATIENCE, transport=transport, follow_redirects=False, trust_env=False,  # they're on this network, whatever goes through a proxy
                                        limits=httpx.Limits(max_connections=AT_ONCE * 2, max_keepalive_connections=AT_ONCE))
        self.found: list[Nearby] = []     # its own things that are on the network, whether or not they can be read
        self.problem = ""                 # why it can't read any of them, in words
        self.locked: dict[str, str] = {}  # address -> why that one can't be read, though it's there
        self.rooms: list[tuple[str, str, int | None]] = []  # rooms it was told about: (room, floor, how high up the floor is). For the first plan
        self.where: dict[str, tuple[str, str]] = {}         # hardware address -> (room, floor), for things on the network it only knows the place of
        self.called: dict[str, str] = {}                    # and hardware address -> the name somebody gave one of those

    async def close(self) -> None:
        """Hang up."""
        await self.client.aclose()

    def wants(self, one: Nearby) -> bool:
        """True for something this reader knows how to ask."""
        return one.maker in self.makers or bool(self.looks_like and self.looks_like.search(one.name))

    async def read(self, nearby: list[Nearby]) -> list[SmartThing]:
        """Everything of this make that answered just now."""
        self.found, self.problem = [one for one in nearby if self.wants(one)], ""
        here = {one.address for one in self.found}
        self.locked = {address: why for address, why in self.locked.items() if address in here}
        return await self.ask_all(self.found)

    async def ask_all(self, ones: list[Nearby]) -> list[SmartThing]:
        """Ask each of them, a couple of dozen at a time. One that doesn't answer, or says something odd, is left out this time."""
        turns = asyncio.Semaphore(AT_ONCE)

        async def in_turn(one: Nearby) -> list[SmartThing]:
            """Wait for a turn, then ask."""
            async with turns:
                try:
                    things = await self.ask(one)
                    self.locked.pop(one.address, None)
                    return things
                except NeedsPerson as why:
                    self.locked[one.address] = str(why)
                except Exception:  # whatever a plug from anywhere in the world might send: the others still count
                    pass
                return []
        return [thing for things in await asyncio.gather(*map(in_turn, ones)) for thing in things]

    async def ask(self, one: Nearby) -> list[SmartThing]:
        """What one box on the network says about itself: one thing, or one for each of its sockets."""
        raise NotImplementedError

    def view(self) -> dict:
        """How this make is getting on, for the Makes page."""
        return {"key": self.key, "name": self.name, "found": len(self.found), "locked": len(self.locked), "problem": self.problem}

