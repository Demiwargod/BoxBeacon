"""Helpers that turn a number into green / amber / red."""

from __future__ import annotations

from .models import Check, Gauge, Status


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
    detail = f"{value:.0f}{unit}"
    if status == Status.CRIT:
        detail += f" (red at {limits[1]}{unit})"
    elif status == Status.WARN:
        detail += f" (amber at {limits[0]}{unit})"
    return gauge, Check(name, status, detail)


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
