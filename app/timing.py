"""
How long a problem has lasted decides its colour and size on the overview.

What it does:
    * A warning stays amber, slightly bigger than a healthy device (1.25x).
    * A critical problem is amber for its first hour, then red, growing from
      twice the size to three times by 8 hours, then purple at three times.
    * A device that is down (not answering at all) skips all that: red at
      twice the size, flashing, pulled to the middle of the circle. It goes
      back to its own place when it answers again.
    * A PC, laptop, phone or tablet that isn't answering is only offline: grey,
      normal size, in its own place, and not counted as a problem. People switch
      these off (app/device_types.py, COMES_AND_GOES, says which types).

    The hours (1 and 8) are in config.yaml under `timing`, ready for the
    problem timing settings planned for later.

What uses it: app/main.py, for each device in /api/state, and app/wall_web.py.
What it needs: app/models.py.
"""

from __future__ import annotations

from .models import Device, Status

# The checks that mean "not answering at all", rather than "answering, with a problem".
DOWN_CHECKS = {"connection", "reachable", "agent", "reports"}

# Higher is worse, so max() of these finds the worst stage. Offline is below OK
# because it isn't a problem. These numbers are kept in the database for the 24-hour
# bars, so they must never change.
STAGE_RANK = {"ok": 0, "unknown": 1, "warn": 2, "crit": 3, "purple": 4, "down": 5, "offline": -1}


def is_down(device: Device) -> bool:
    """True when the device isn't answering: its connection, ping or agent check is red."""
    return any(c.status == Status.CRIT and c.name.casefold() in DOWN_CHECKS for c in device.checks)


def stage(device: Device, crit_since: float | None, now: float, timing: dict, may_be_off: bool = False) -> str:
    """The device's colour on the overview: ok, unknown, warn (amber), crit (red), purple, down or offline.

    `may_be_off` is True for things people switch off, such as laptops: they go
    offline (grey) instead of down (flashing red).
    """
    if is_down(device):
        return "offline" if may_be_off else "down"
    status = device.status
    if status == Status.CRIT:
        hours = (now - crit_since) / 3600 if crit_since else 0.0
        if hours < timing["amber_hours"]:
            return "warn"
        return "crit" if hours < timing["purple_hours"] else "purple"
    return status.label


def scale(stage_name: str, crit_since: float | None, now: float, timing: dict) -> float:
    """How big the device's bubble is, compared with a healthy one."""
    if stage_name == "warn":
        return 1.25
    if stage_name == "down":
        return 2.0
    if stage_name == "purple":
        return 3.0
    if stage_name == "crit":
        hours = (now - crit_since) / 3600 if crit_since else 0.0
        start, end = timing["amber_hours"], timing["purple_hours"]
        # 2x when it turns red, growing evenly to 3x when it turns purple.
        grown = (hours - start) / max(end - start, 0.01)
        return round(2.0 + min(max(grown, 0.0), 1.0), 2)
    return 1.0


def good_share(slots: list) -> float | None:
    """How much of a 24-hour bar was fine, in percent: every half hour it was seen in, except the critical ones. None if it wasn't seen."""
    seen = [rank for rank in slots if rank is not None]
    return round(100 * sum(rank < STAGE_RANK["crit"] for rank in seen) / len(seen), 1) if seen else None
