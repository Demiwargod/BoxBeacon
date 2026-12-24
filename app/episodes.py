"""
Episodes: one problem from start to finish, for the box that opens when an event is pressed.

What it does:
    "Recent changes" has a line each time a device changes: a warning, critical,
    OK again. This takes any one of those lines and tells the whole story it's
    part of:

      * which device it was, what it is, and what it's plugged into;
      * what it means in plain words, and what to do;
      * when it started, when it ended and how long it lasted;
      * how often it has happened lately;
      * what else went wrong within a few minutes of it. That's what tells one
        bad access point from a switch or a power cut, so it ends with what
        that suggests.

What uses it: app/main.py, for GET /api/events/{id}.
What it needs: the events kept by app/store.py, app/meanings.py, app/device_types.py, and
app/network.py for what's plugged into what.
"""

from __future__ import annotations

from .device_types import comes_and_goes
from .meanings import WHAT, explain, split

FINE = ("ok", "new")
AROUND = 180           # seconds either side of the start that count as "the same time"
MOST_OTHERS = 12
PASSED_ON = {"Connection", "Reachable", "Agent", "Reports", "Network", "CPU", "Memory", "Power"}  # troubles of a switch or a machine that reach whatever depends on it
STEPS = 8              # the most changes to list within one episode


def runs(events: list[dict]) -> list[list[dict]]:
    """A device's events in runs, oldest first: each one starts with something going wrong and ends with OK, if it has ended."""
    found, now = [], []
    for event in sorted(events, key=lambda e: (e["ts"], e["id"])):
        if event["new_status"] in FINE:
            if now:
                found.append([*now, event])
            now = []
        else:
            now.append(event)
    return [*found, now] if now else found


def same_sort(one: dict, other: dict) -> bool:
    """True if two problems are the same sort of thing: the same check, so CPU at 91% and at 96% count as one."""
    return split(one["summary"])[0] == split(other["summary"])[0]


def spell_out(seconds: float) -> str:
    """How long something lasted, e.g. "40 seconds", "2 minutes" or "3 h 12 m"."""
    if seconds < 90:
        return f"{max(1, round(seconds))} second{'' if round(seconds) <= 1 else 's'}"
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"{minutes} minutes"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} m" if hours < 48 else f"{hours // 24} days"


def what_it_suggests(others: list[dict], where: dict, type_key: str) -> str:
    """What the other events at the same time say about where the fault was. `where` is what the device is plugged into."""
    through = where.get("to_name", "")
    if any(o["through"] and (o["stage"] == "crit" or split(o["summary"])[0] in PASSED_ON) for o in others):
        return f"{through}, which it{' runs on' if where.get('link') == 'inside' else "'s connected through"}, had a problem at the same time. Start there."
    if len(others) >= 3:
        return "Several things had a problem at once, so look for something they share: a switch, the power, or whatever tells Box Beacon about them."
    if others:
        return "They may have the same cause."
    alone = "Nothing else had a problem within three minutes of it"
    if comes_and_goes(type_key) or not through:  # a phone or a laptop going away is no fault
        return f"{alone}."
    if where.get("link") == "inside":
        return f"{alone}, not even {through}, which it runs on. So look at the program itself."
    link = f"its link to {through}" if where.get("link") == "wifi" else f"its cable or its port on {through}"
    return f"{alone}, so the cause was most likely the {WHAT.get(type_key, 'device')} itself, its power, {link}."


def episode(event: dict, events: list[dict], around, type_of, where: dict, now: float) -> dict:
    """The story an event is part of.

    `events` is everything that has happened to the same device, and
    `around(from, to)` is what happened to everything between two times.
    `type_of(device id)` is a device's type, and `where` is what this one is
    plugged into, from app/network.py.
    """
    kind = type_of(event["device_id"])
    mine = next((run for run in runs(events) if any(e["id"] == event["id"] for e in run)), [event])
    problems = [e for e in mine if e["new_status"] not in FINE] or [event]
    worst = max(problems, key=lambda e: ("offline", "unknown", "warn", "crit").index(e["new_status"]) if e["new_status"] in ("offline", "unknown", "warn", "crit") else 0)
    started, ended = problems[0]["ts"], mine[-1]["ts"] if mine[-1]["new_status"] in FINE and mine[-1] not in problems else None
    check, detail = split(worst["summary"])
    before = [run[0] for run in runs(events) if run[0]["new_status"] not in FINE and same_sort(run[0], problems[0]) and run[0]["ts"] <= started]
    others = {}
    for e in around(started - AROUND, started + AROUND):
        if e["device_id"] != event["device_id"] and e["new_status"] not in FINE:
            others.setdefault(e["device_id"], {"id": e["device_id"], "name": e["device_name"], "stage": e["new_status"], "summary": e["summary"], "ts": e["ts"],
                                               "through": bool(where.get("to")) and e["device_id"] == where["to"]})
    listed = sorted(others.values(), key=lambda o: (not o["through"], o["ts"]))
    return {
        "device_id": event["device_id"], "name": event["device_name"], "type": kind, "stage": worst["new_status"], "check": check, "detail": detail,
        **explain(check, detail, kind),
        "started": started, "ended": ended, "lasted": spell_out((ended or now) - started),
        "steps": [{"ts": e["ts"], "stage": e["new_status"], "summary": e["summary"]} for e in mine][:STEPS] if len(problems) > 1 else [],
        "week": sum(e["ts"] > started - 7 * 86400 for e in before), "month": sum(e["ts"] > started - 30 * 86400 for e in before),
        "others": listed[:MOST_OTHERS], "more": max(0, len(listed) - MOST_OTHERS), "suggests": what_it_suggests(listed, where, kind),
        "where": where,
    }
