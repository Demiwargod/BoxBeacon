"""
Helpers for readings: is this really a number, and is it green, amber or red?

What uses it: app/agents.py, app/hardware.py and the collectors.
What it needs: app/models.py.
"""

from __future__ import annotations

import math

from .models import Check, Gauge, Status


def number(value) -> float | None:
    """A reading as a number, or None if it's missing or isn't one.

    Computers have two numbers that aren't: "infinity" and "not a number", from
    sums such as dividing by nothing. One of those on a page would stop the whole
    page loading, so they count as no reading.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        found = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return found if math.isfinite(found) else None


def objects(value, most: int) -> list[dict]:
    """Up to `most` items of a list from a report, leaving out anything that isn't an object."""
    return [item for item in (value if isinstance(value, list) else [])[:most] if isinstance(item, dict)]


def level(value: float | None, limits: list[float] | tuple[float, float]) -> Status:
    """limits = [warn, crit]. Higher numbers are worse."""
    if value is None:
        return Status.UNKNOWN
    warn, crit = limits
    if value >= crit:
        return Status.CRIT
    if value >= warn:
        return Status.WARN
    return Status.OK


def metric(
    name: str,
    value: float | None,
    limits,
    unit: str = "%",
    max_value: float = 100.0,
) -> tuple[Gauge | None, Check]:
    """Build a gauge (for the bar) and a check (for the colour) in one go."""
    status = level(value, limits)
    if value is None:
        return None, Check(name, Status.UNKNOWN, "no reading")
    gauge = Gauge(name, float(value), unit, max_value, status, tuple(limits))
    detail = f"{value:z.0f}{unit}"  # the z writes -0.1 as 0 rather than -0
    if status == Status.CRIT:
        detail += f" (red at {limits[1]}{unit})"
    elif status == Status.WARN:
        detail += f" (amber at {limits[0]}{unit})"
    return gauge, Check(name, status, detail)


def started_at(when: float, uptime) -> float | None:
    """When something last started, from how long it had been on at a certain time. None if it didn't say."""
    seconds = number(uptime)
    return when - seconds if seconds and seconds > 0 else None


def human_uptime(seconds: float | None) -> str:
    if not seconds:
        return "-"
    seconds = int(seconds)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def human_bytes(num: float | None) -> str:
    if num is None:
        return "-"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024:
            return f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} PB"
