"""
When each machine may be updated: weeks of the month, repeats, working hours and waits.

What it does:
    Works out dates, and nothing else. It never looks at the time by itself
    (it's always told what time it is), so every rule can be tested.

    * A machine is in one of four groups, Bronze to Platinum, which go one
      after the other. A group has a week of the month, a day, and from when
      until when. That repeats every month.
    * Weeks run Monday to Sunday, and the first one is the one with the month's
      first Tuesday in it. Microsoft's updates come out on the second Tuesday,
      so that's always in the second week, and the groups always go in the
      right order. "The third Wednesday" wouldn't do: in some months it's the
      day after the updates come out, and the third Thursday comes before it.
    * A machine can repeat 2 weeks later. In a month with five weeks it goes
      once more, so it never waits longer than 2 weeks for a turn.
    * A machine is also in a place, which has working hours and a time zone.
      Nothing starts in working hours.
    * An update waits some days before it goes in. On machines that repeat,
      security updates needn't.

What uses it: app/update_controller.py, and app/api_update_controller.py for the screens.
What it needs: nothing outside Python itself, and a list of the world's time zones (tzdata).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from itertools import islice
from typing import Iterator
from zoneinfo import ZoneInfo, available_timezones

GROUPS = ("bronze", "silver", "gold", "platinum")
NAMES = {"bronze": "Bronze", "silver": "Silver", "gold": "Gold", "platinum": "Platinum"}
WEEKS = ("First", "Second", "Third", "Fourth")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
AT_MOST = 14                             # days: what Cyber Essentials allows for a security update
LAST_START = timedelta(minutes=30)       # nothing new starts this close to the end, so there's always time for a restart
FORTNIGHT = timedelta(days=14)

START_GROUPS = {"bronze": {"week": 3, "day": 2, "from": "19:00", "until": "23:00"}, "silver": {"week": 3, "day": 3, "from": "19:00", "until": "23:00"},
                "gold": {"week": 3, "day": 5, "from": "20:00", "until": "23:00"}, "platinum": {"week": 3, "day": 6, "from": "06:00", "until": "10:00"}}
START_PLACE = {"name": "Office", "days": [0, 1, 2, 3, 4], "open": "08:00", "shut": "18:00", "zone": "Europe/London"}


@dataclass(frozen=True)
class Window:
    """One turn: when it starts and ends, and whether it's the repeat."""
    start: datetime
    end: datetime
    again: bool = False


def clock(text: str) -> time:
    """"19:00" as a time of day. ValueError if it isn't one."""
    return datetime.strptime(str(text), "%H:%M").time()


@lru_cache(1)
def every_zone() -> frozenset[str]:
    """The names of all of them. Looking takes a moment, because it goes through the disk, so it's done once."""
    return frozenset(available_timezones())


def zone(name: str) -> ZoneInfo:
    """A time zone by its name, such as "Europe/London". ValueError if there isn't one called that."""
    if name not in every_zone():
        raise ValueError(f"There's no time zone called {str(name)[:40]}.")
    return ZoneInfo(name)


# ------------------------------------------------------------------ weeks and days
def week_one(year: int, month: int) -> date:
    """The Monday that starts a month's first week. It can be the last day of the month before."""
    first = date(year, month, 1)
    return first + timedelta((1 - first.weekday()) % 7 - 1)


def patch_tuesday(year: int, month: int) -> date:
    """The second Tuesday, when Microsoft's updates come out."""
    return week_one(year, month) + timedelta(8)


def turn_day(year: int, month: int, group: dict) -> date:
    """The day a group's turn is on, in one month."""
    return week_one(year, month) + timedelta(7 * (group["week"] - 1) + group["day"])


def month_after(year: int, month: int) -> tuple[int, int]:
    """The next month."""
    return (year + 1, 1) if month == 12 else (year, month + 1)


def days_after_patch_tuesday(group: dict) -> int:
    """How many days after Patch Tuesday a group goes. The same in every month. Below 0 is before it."""
    return (group["week"] - 2) * 7 + group["day"] - 1


def turn_days(group: dict, again: bool, first: date) -> Iterator[tuple[date, bool]]:
    """Every day a group has its turn, from `first` on, for ever: (the day, whether it's the repeat)."""
    year, month = (first.year, first.month - 2) if first.month > 2 else (first.year - 1, first.month + 10)
    while True:
        this, (year, month) = turn_day(year, month, group), month_after(year, month)
        following = turn_day(year, month, group)
        for day in (this, *((this + FORTNIGHT, this + 2 * FORTNIGHT) if again else ())):
            if first <= day and (day == this or day < following):
                yield day, day != this


# ------------------------------------------------------------------ windows and working hours
def between(day: date, start: str, end: str, where: ZoneInfo) -> tuple[datetime, datetime]:
    """From one time to another, starting on a day. "22:00" until "02:00" ends the next morning."""
    first, last = clock(start), clock(end)
    return datetime.combine(day, first, where), datetime.combine(day + timedelta(1) if last <= first else day, last, where)


def working(place: dict, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """A place's working hours that touch a stretch of time."""
    where, out = zone(place["zone"]), []
    day, last = start.astimezone(where).date() - timedelta(1), end.astimezone(where).date()
    while day <= last:
        if day.weekday() in place["days"]:
            opens, shuts = between(day, place["open"], place["shut"], where)
            if opens < end and shuts > start:
                out.append((opens, shuts))
        day += timedelta(1)
    return out


def outside(place: dict, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """The parts of a stretch of time that aren't working hours."""
    parts = [(start, end)]
    for opens, shuts in working(place, start, end):
        parts = [piece for a, b in parts for piece in ((a, min(b, opens)), (max(a, shuts), b)) if piece[0] < piece[1]]
    return parts


def windows(group: dict, place: dict, again: bool, now: datetime, look: int = 60) -> Iterator[Window]:
    """The turns from now on, in the place's own time and with its working hours left out. One that's on now comes first.

    It gives up after `look` days with a turn, because working hours can leave no room for any.
    """
    where = zone(place["zone"])
    for day, repeat in islice(turn_days(group, again, now.astimezone(where).date() - timedelta(1)), look):
        for start, end in outside(place, *between(day, group["from"], group["until"], where)):
            if end > now and end - start > LAST_START:
                yield Window(start, end, repeat)


def first_window(group: dict, place: dict, again: bool, now: datetime) -> Window | None:
    """The next turn, or None if working hours leave no room for one."""
    return next(windows(group, place, again, now), None)


def next_night(group: dict, place: dict, now: datetime) -> Window | None:
    """For a machine that missed its turn: the next day there's room for one, at its group's usual times."""
    where = zone(place["zone"])
    for n in range(-1, 9):
        day = now.astimezone(where).date() + timedelta(n)
        for start, end in outside(place, *between(day, group["from"], group["until"], where)):
            if end - LAST_START > now:
                return Window(start, end, True)
    return None


# ------------------------------------------------------------------ which updates, and when
def ready_on(seen: datetime, security: bool, repeats: bool, wait_days: int, security_waits: bool) -> datetime:
    """When an update has waited long enough."""
    return seen if security and repeats and not security_waits else seen + timedelta(days=wait_days)


def oldest(group: dict, repeats: bool, wait_days: int, security_waits: bool) -> int:
    """How many days old a security update can be when it goes in, if it can come out on any day, as they do for a Pi or Linux machine."""
    longest = 13 if repeats else 34       # from one turn to the next, less a day
    return longest + (wait_days if security_waits or not repeats else 0)


def verdict(plan: dict, name: str) -> dict:
    """What to say about a group's window: {"level": "ok", "warn" or "bad", "text": ...}."""
    groups, wait = plan["groups"], plan["wait_days"]
    group, days, at = groups[name], days_after_patch_tuesday(groups[name]), GROUPS.index(name)
    if at:
        before = groups[GROUPS[at - 1]]
        first, last = between(date(2027, 3, 1) + timedelta(7 * before["week"] + before["day"]), before["from"], before["until"], ZoneInfo("UTC"))
        mine, _ = between(date(2027, 3, 1) + timedelta(7 * group["week"] + group["day"]), group["from"], group["until"], ZoneInfo("UTC"))
        if mine < last:
            return {"level": "bad", "text": f"{NAMES[GROUPS[at - 1]]} has to finish first. Pick a later day or time."}
    if days < wait:
        start = "This is before Patch Tuesday" if days < 0 else "This is on Patch Tuesday" if days == 0 else f"Only {days} day{'' if days == 1 else 's'} after Patch Tuesday, and you wait {wait}"
        return {"level": "warn", "text": f"{start}, so Windows gets last month's updates. They'd be {28 + days} to {35 + days} days old. Cyber Essentials allows {AT_MOST}."}
    if days > AT_MOST:
        return {"level": "warn", "text": f"{days} days after Patch Tuesday. Cyber Essentials allows {AT_MOST}."}
    return {"level": "ok", "text": f"{days} days after Patch Tuesday, every month"}


def overlaps(plan: dict, place: dict) -> list[str]:
    """The groups whose window is partly inside a place's working hours."""
    out, where = [], zone(place["zone"])
    for name in GROUPS:
        group = plan["groups"][name]
        start, end = between(date(2027, 3, 1) + timedelta(7 + group["day"]), group["from"], group["until"], where)
        if working(place, start, end):
            out.append(NAMES[name])
    return out


def calendar(year: int, month: int, plan: dict, repeating: set[str]) -> list[dict]:
    """A month as weeks of days, with what happens on each, and the first week of the month after. `repeating` are the groups with a machine that repeats."""
    after = month_after(year, month)
    start, end = week_one(year, month), week_one(*after)
    marks: dict[date, list[tuple[str, bool]]] = {}
    for name in GROUPS:
        for day, again in turn_days(plan["groups"][name], name in repeating, start):
            if day >= end + timedelta(7):
                break
            marks.setdefault(day, []).append((name, again))
    out, monday, patch = [], start, patch_tuesday(year, month)
    while monday < end + timedelta(7):
        number = (monday - start).days // 7
        title = f"{MONTHS[after[1] - 1]}, first week" if monday >= end else f"{(*WEEKS, 'Fifth')[number]} week"
        days = []
        for n in range(7):
            day = monday + timedelta(n)
            since = (day - patch).days
            note = "patch" if since == 0 else "limit" if since == AT_MOST else "wait" if 0 < since < plan["wait_days"] else ""
            days.append({"date": day.isoformat(), "day": day.day, "month": day.month, "turns": [{"group": g, "again": a} for g, a in marks.get(day, [])], "note": note})
        out.append({"name": title, "days": days})
        monday += timedelta(7)
    return out
