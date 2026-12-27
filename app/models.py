"""
The data model used everywhere in Box Beacon.

Every thing we watch (a Pi, a NAS, a switch, Home Assistant...) becomes a
`Device`. A device has a list of `Check`s, and each check has a `Status`.
The device's overall colour on the heat map is simply its *worst* check.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from enum import IntEnum


class Status(IntEnum):
    # The numbers matter: higher = worse. max() of a list gives the worst one.
    OK = 0
    UNKNOWN = 1
    WARN = 2
    CRIT = 3

    @property
    def label(self) -> str:
        return {0: "ok", 1: "unknown", 2: "warn", 3: "crit"}[int(self)]


# The older way of sorting devices, still a hint in config.yaml and part of /api/state. The menu uses app/device_types.py.
CATEGORIES: dict[str, str] = {
    "network": "Network",
    "pi": "Raspberry Pi",
    "qnap": "QNAP",
    "homeassistant": "Home Assistant",
    "windows": "Windows",
    "mac": "Mac",
    "linux": "Linux",
    "service": "Services",
}


def natural_key(text: str) -> tuple:
    """Sort key that puts names in the order people expect: NAS2 before NAS10.

    Plain text sorting compares one character at a time, so "NAS10" comes before
    "NAS2" ("1" is before "2"). Here each run of digits is compared as a whole
    number instead, and capitals don't matter. Numbers and words are tagged
    (0 for a number, 1 for words) so the two are never compared with each other.
    A little raised 2, as in "m²", counts as a letter: Python calls it a digit but can't count with it.
    """
    parts = re.split(r"(\d+)", str(text).casefold())
    return tuple((0, int(p)) if p.isdecimal() else (1, p) for p in parts if p)


def in_natural_order(items: list, name_of) -> list:
    """Put a device's gauges or checks in order, keeping families together.

    Items whose names start with the same word ("Volume Adobe", "Volume Plex2")
    are a family: each family stays where its first member was, and its members
    are sorted by natural_key. So CPU, Memory and Temperature keep their places,
    and the volumes after them are listed A to Z, 1 to 10.
    """
    def family(item) -> str:
        return str(name_of(item)).split(" ")[0].casefold()

    first_seen: dict[str, int] = {}
    for position, item in enumerate(items):
        first_seen.setdefault(family(item), position)
    return sorted(items, key=lambda item: (first_seen[family(item)], natural_key(name_of(item))))


@dataclass
class Check:
    """One thing we tested, e.g. 'CPU' or 'Disk /'."""

    name: str
    status: Status
    detail: str = ""

    def to_dict(self) -> dict:
        return {"name": self.name, "status": self.status.label, "detail": self.detail}


@dataclass
class Gauge:
    """A number we draw as a bar, e.g. CPU 42 %."""

    label: str
    value: float
    unit: str = "%"
    max: float = 100.0
    status: Status = Status.OK
    limits: tuple | None = None  # (amber from, red from), drawn as a line on its graph

    def to_dict(self) -> dict:
        return {
            "limits": self.limits,
            "label": self.label,
            "value": round(self.value, 1),
            "unit": self.unit,
            "max": self.max,
            "status": self.status.label,
        }


@dataclass
class Device:
    id: str                       # unique, stable id, e.g. "agent:pi5" or "unifi:aa:bb:cc..."
    name: str                     # what people see
    category: str                 # one of CATEGORIES
    source: str                   # which collector made it, e.g. "unifi:Office"
    checks: list[Check] = field(default_factory=list)
    gauges: list[Gauge] = field(default_factory=list)
    info: dict[str, str] = field(default_factory=dict)   # model, IP, version...
    notes: list[str] = field(default_factory=list)       # free text, e.g. recent errors
    last_seen: float = field(default_factory=time.time)
    removable: bool = False       # agents can be "forgotten" from the UI
    behind: str = ""              # the id of the device it's connected through, when a collector knows
    behind_port: str = ""         # and the port there
    booted: float | None = None   # when it last started, for things that say how long they've been on
    extra: dict = field(default_factory=dict)  # facts for other parts of Box Beacon, such as a UPS running on its battery
    updates: list | None = None   # newer versions waiting, [{"name", "new", "now"}]. None when it can't say
    macs: list[str] = field(default_factory=list)  # hardware addresses, when it has more than one network socket and says so
    resting: bool = False         # there are more devices than the licence covers, and this is one that isn't watched

    @property
    def status(self) -> Status:
        if not self.checks:
            return Status.UNKNOWN
        return max(c.status for c in self.checks)

    @property
    def summary(self) -> str:
        """A short sentence for the heat map tile."""
        bad = [c for c in self.checks if c.status >= Status.WARN]
        if bad:
            worst = max(bad, key=lambda c: c.status)
            text = f"{worst.name} – {worst.detail}" if worst.detail else worst.name
            if len(bad) > 1:
                text += f" (+{len(bad) - 1} more)"
            return text
        if self.status == Status.UNKNOWN:
            unknown = [c for c in self.checks if c.status == Status.UNKNOWN]
            return unknown[0].detail if unknown else "No data yet"
        return "All checks OK"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "source": self.source,
            "status": self.status.label,
            "summary": self.summary,
            # Problems first, then in name order; Python's sort keeps the name order within each status.
            "checks": [c.to_dict() for c in sorted(in_natural_order(self.checks, lambda c: c.name), key=lambda c: -c.status)],
            "gauges": [g.to_dict() for g in in_natural_order(self.gauges, lambda g: g.label)],
            "info": self.info,
            "notes": self.notes,
            "last_seen": self.last_seen,
            "removable": self.removable,
        }
