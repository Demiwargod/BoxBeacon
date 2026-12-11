"""
The data model used everywhere in Box Beacon.

Every thing we watch (a Pi, a NAS, a switch, Home Assistant...) becomes a
`Device`. A device has a list of `Check`s, and each check has a `Status`.
The device's overall colour on the heat map is simply its *worst* check.
"""

from __future__ import annotations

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


# The tabs shown in the web UI, in order. key -> label.
CATEGORIES: dict[str, str] = {
    "network": "Network",
    "pi": "Raspberry Pi",
    "qnap": "QNAP",
    "homeassistant": "Home Assistant",
    "windows": "Windows",
    "linux": "Linux",
    "service": "Services",
}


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

    def to_dict(self) -> dict:
        return {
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
    source: str                   # which collector made it, e.g. "unifi:Home"
    checks: list[Check] = field(default_factory=list)
    gauges: list[Gauge] = field(default_factory=list)
    info: dict[str, str] = field(default_factory=dict)   # model, IP, version...
    notes: list[str] = field(default_factory=list)       # free text, e.g. recent errors
    last_seen: float = field(default_factory=time.time)
    removable: bool = False       # agents can be "forgotten" from the UI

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
            "checks": [c.to_dict() for c in sorted(self.checks, key=lambda c: -c.status)],
            "gauges": [g.to_dict() for g in self.gauges],
            "info": self.info,
            "notes": self.notes,
            "last_seen": self.last_seen,
            "removable": self.removable,
        }
