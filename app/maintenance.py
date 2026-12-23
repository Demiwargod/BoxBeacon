"""
Maintenance windows: planned work, when alerts stay quiet.

What it does:
    Works out when each window you plan is on. A window can happen once, every
    day, on chosen days of the week, or on one weekday a month ("the first
    Monday"). It can cover single devices, a whole area, or everything, and
    can run past midnight.

    Checks carry on during a window and problems are still written down as
    issues; only the alerts wait. Anything still wrong when the window ends is
    alerted then.

What uses it: app/issues.py (is this device in a window now?) and app/main.py
(the Maintenance screen).
What it needs: nothing else. The windows themselves are kept by app/settings.py.
"""

from __future__ import annotations

import re
import secrets
import time
from datetime import date, datetime, timedelta

MAX_WINDOWS = 100
MAX_TARGETS = 200
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
ORDER = {1: "First", 2: "Second", 3: "Third", 4: "Fourth", 5: "Last"}
CLOCK = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def check_window(given: dict, areas: dict, now: float | None = None) -> dict:
    """Check a window from the Maintenance screen and return it tidied, or raise ValueError saying what to fix."""
    name = str(given.get("name") or "").strip()
    if not 1 <= len(name) <= 60:
        raise ValueError("Give it a name of 1 to 60 characters, e.g. Windows updates.")
    start, end = str(given.get("start") or ""), str(given.get("end") or "")
    if not CLOCK.match(start) or not CLOCK.match(end):
        raise ValueError("Choose a start and an end time, e.g. 01:00 to 03:00.")
    if start == end:
        raise ValueError("The start and end are the same time. Make the window at least a few minutes long.")

    targets, wanted = [], given.get("targets")
    for target in [t for t in wanted if isinstance(t, dict)] if isinstance(wanted, list) else []:
        kind, ident = str(target.get("kind") or ""), str(target.get("id") or "")[:200]
        if kind == "all":
            targets = [{"kind": "all", "id": ""}]
            break
        if (kind == "area" and ident in areas) or (kind == "device" and ident):
            if {"kind": kind, "id": ident} not in targets:
                targets.append({"kind": kind, "id": ident})
    if not targets:
        raise ValueError("Choose what it covers: a device, an area, or everything.")
    if len(targets) > MAX_TARGETS:
        raise ValueError(f"Choose up to {MAX_TARGETS} devices, or a whole area.")

    window = {"id": str(given.get("id") or "") or "m-" + secrets.token_hex(5), "name": name, "targets": targets,
              "repeat": str(given.get("repeat") or ""), "start": start, "end": end}
    if window["repeat"] == "once":
        try:
            window["date"] = date.fromisoformat(str(given.get("date") or "")).isoformat()
        except ValueError:
            raise ValueError("Choose the date it happens.") from None
        if not 2000 <= int(window["date"][:4]) <= 2100:
            raise ValueError("Check the year of the date it happens.")
        # Easy to do just after midnight: "tonight at 1" is tomorrow's date.
        if _span(window, date.fromisoformat(window["date"]))[1] <= (now or time.time()):
            raise ValueError("That has already gone by. Choose a later date. For the early hours of tonight, that's tomorrow's date.")
    elif window["repeat"] == "weekly":
        days = sorted({int(day) for day in given.get("days") or [] if str(day).isdigit() and 0 <= int(day) <= 6})
        if not days:
            raise ValueError("Choose at least one day of the week.")
        window["days"] = days
    elif window["repeat"] == "monthly":
        try:
            window["nth"], window["weekday"] = int(given.get("nth")), int(given.get("weekday"))
        except (TypeError, ValueError):
            raise ValueError("Choose which weekday of the month, e.g. the first Monday.") from None
        if window["nth"] not in ORDER or not 0 <= window["weekday"] <= 6:
            raise ValueError("Choose which weekday of the month, e.g. the first Monday.")
    elif window["repeat"] != "daily":
        raise ValueError("Choose how often it happens: once, every day, weekly or monthly.")
    return window


def _happens_on(window: dict, day: date) -> bool:
    """True if the window starts on this day."""
    repeat = window["repeat"]
    if repeat == "daily":
        return True
    if repeat == "once":
        return window["date"] == day.isoformat()
    if repeat == "weekly":
        return day.weekday() in window["days"]
    if day.weekday() != window["weekday"]:
        return False
    if window["nth"] == 5:  # the last one: a week later is already next month
        return (day + timedelta(days=7)).month != day.month
    return (day.day - 1) // 7 + 1 == window["nth"]


def _moment(day: date, clock: str) -> float:
    """A day and a time on the wall clock, as seconds since 1970. Clock changes are allowed for."""
    hours, minutes = clock.split(":")
    return time.mktime(datetime(day.year, day.month, day.day, int(hours), int(minutes)).timetuple())


def _span(window: dict, day: date) -> tuple[float, float]:
    """When the window that begins on this day starts and ends. An end before the start means the next morning, e.g. 22:00 to 02:00."""
    return (_moment(day, window["start"]),
            _moment(day if window["end"] > window["start"] else day + timedelta(days=1), window["end"]))


def times(window: dict, since: float, until: float) -> list[tuple[float, float]]:
    """Every (start, end) of the window that touches the time between `since` and `until`."""
    found = []
    day = datetime.fromtimestamp(since).date() - timedelta(days=1)  # one that began yesterday may still be on
    last = datetime.fromtimestamp(until).date()
    while day <= last:
        if _happens_on(window, day):
            start, end = _span(window, day)
            if end > since and start < until:
                found.append((start, end))
        day += timedelta(days=1)
    return found


def on_until(window: dict, now: float) -> float | None:
    """When the window ends, if it's on now; otherwise None."""
    ends = [end for start, end in times(window, now, now + 60) if start <= now < end]
    return max(ends) if ends else None


def next_start(window: dict, now: float) -> float | None:
    """When it next starts, looking up to 400 days ahead, or None if it won't happen again."""
    if window["repeat"] == "once":
        start = _moment(date.fromisoformat(window["date"]), window["start"])
        return start if start > now else None
    step = 40 * 86400  # long enough for any monthly window, so the first look nearly always finds it
    for ahead in range(10):
        starts = [start for start, _ in times(window, now + ahead * step, now + (ahead + 1) * step) if start > now]
        if starts:
            return min(starts)
    return None


def covers(target: dict, device_id: str, area: str) -> bool:
    """True if this target (a device, an area or everything) includes the device."""
    return target["kind"] == "all" or (target["kind"] == "area" and target["id"] == area) \
        or (target["kind"] == "device" and target["id"] == device_id)


def in_words(window: dict) -> str:
    """How a window reads on screen, e.g. "Every Tuesday, 04:00 to 07:00"."""
    repeat = window["repeat"]
    if repeat == "once":
        day = date.fromisoformat(window["date"])
        when = f"Once, {day.day} {day:%b %Y}"
    elif repeat == "daily":
        when = "Every day"
    elif repeat == "weekly":
        names = [WEEKDAYS[day] for day in window["days"]]
        when = "Weekdays" if window["days"] == [0, 1, 2, 3, 4] else "Every " + ", ".join(names[:-1]) \
            + (" and " if len(names) > 1 else "") + names[-1]
    else:
        when = f"{ORDER[window['nth']]} {WEEKDAYS[window['weekday']]} of the month"
    return f"{when}, {window['start']} to {window['end']}"
