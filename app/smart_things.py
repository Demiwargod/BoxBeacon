"""
Smart things: what every plug, light and heater is called, and whether it's on.

What it does:
    Asks each of the readers in app/readers what it can see, every half a
    minute, and keeps one list of it all. What Home Assistant knows isn't asked
    of anything else as well.

    It remembers when each thing was switched, for two weeks. From that come:

      * the bar that shows when it was on in the last day;
      * how long it has been on or off;
      * whether it's been left on. A fan heater that has never been on for more
        than three hours, and now has been for sixteen, probably was. Something
        that's always on, like a fridge, never counts.

    Nothing here can switch anything. It only looks.

What uses it: app/main.py, app/building.py and app/api_building.py.
What it needs: app/readers, and the database from app/store.py.
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import fields

from .collectors.base import friendly_error
from .device_types import TYPES
from .models import natural_key
from .readers.base import Nearby, Reader, SmartThing
from .scan import type_by_name

DAY = 86400
EVERY = 30                  # seconds between asking
KEEP = 30 * DAY             # how long something that has gone is remembered
MOST = 2000                 # things
MISSES = 2                  # times something may not answer before it counts: a plug misses one now and then
STALE = 300                 # seconds a whole reader may be silent before nobody can say what its things are doing
LONG_GONE = 7 * DAY         # after this it's no longer news that something doesn't answer
KNOWS_ITS_WAYS = 7 * DAY    # how long something has to be known before anyone can say it's on for longer than usual
LOOKS_BACK = 14 * DAY       # how far back "usual" goes, and how long switching on and off is remembered
LONGER = 2 * 3600           # left on is at least this long
USUALLY = 3                 # times it has to have been on before anything is usual
ON, OFF, GONE = 1, 0, -1    # how the database says it
COLUMNS = {f.name for f in fields(SmartThing)}

# What's plugged into a smart plug, by a word in its name. It's only for choosing a picture: the plug is still a plug.
PLUGGED_IN = [(re.compile(rf"\b({words})s?\b", re.IGNORECASE), picture) for words, picture in (
    ("heater|radiator|heating|boiler|air ?con", "heating"), ("microwave|oven|cooker|toaster|coffee|kettle|dishwasher|washer|washing|dryer|fridge|freezer|water cooler", "appliance"),
    ("screen|monitor|projector|television|tv", "tv"), ("radio|speaker|sonos", "speaker"), ("light|lamp|lantern", "light"), ("router|modem", "router"), ("laptop|computer|pc", "computer"))]


def picture_for(type_key: str, name: str) -> str:
    """The line picture that suits something: a plug called Fridge gets a fridge. Its type's own when the name doesn't say."""
    usual = TYPES.get(type_key, TYPES["smart"])[2]
    if type_key not in ("plug", "smartswitch"):
        return usual
    by_name = type_by_name(name)
    if by_name in TYPES and TYPES[by_name][1] in ("iot", "hardware", "cctv") and by_name != type_key:
        return TYPES[by_name][2]
    return next((picture for words, picture in PLUGGED_IN if words.search(name)), usual)


class SmartThings:
    """Every smart thing that can be read, and what it has been doing."""

    def __init__(self, db: sqlite3.Connection, readers: list[Reader], wanted: Callable[[], bool] = lambda: True, now: float | None = None):
        """`wanted()` is whether to ask at all: it can be switched off on the Makes page."""
        self.db, self.readers, self.wanted = db, readers, wanted
        self.started = now or time.time()
        db.execute("CREATE TABLE IF NOT EXISTS smart_things (id TEXT PRIMARY KEY, facts TEXT, first REAL, seen REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS smart_changes (thing TEXT, ts REAL, state INTEGER)")
        db.execute("CREATE INDEX IF NOT EXISTS smart_changes_by_thing ON smart_changes (thing, ts)")
        db.execute("CREATE TABLE IF NOT EXISTS smart_meter (thing TEXT PRIMARY KEY, day TEXT, start REAL)")  # what a meter that only counts up said when the day began
        db.commit()
        self.things: dict[str, SmartThing] = {}
        self.first: dict[str, float] = {}      # when each was first seen
        self.seen: dict[str, float] = {}       # when each last answered
        self.missed: dict[str, int] = {}       # how many times running it hasn't
        self.changes: dict[str, list[tuple[float, int]]] = defaultdict(list)  # everything it did in the last two weeks, oldest first
        self.answered: dict[str, float] = {}   # reader -> when it last worked
        self.busy = asyncio.Lock()
        self._bring_back()

    def _bring_back(self) -> None:
        """After a restart: everything as it was."""
        for ident, facts, first, seen in self.db.execute("SELECT id, facts, first, seen FROM smart_things"):
            try:
                self.things[ident] = SmartThing(**{k: v for k, v in json.loads(facts).items() if k in COLUMNS})
            except (TypeError, ValueError):
                continue
            self.first[ident], self.seen[ident] = first, seen
        for ident, ts, state in self.db.execute("SELECT thing, ts, state FROM smart_changes ORDER BY ts"):
            self.changes[ident].append((ts, state))

    def reader(self, key: str) -> Reader:
        """One of the readers, by its key."""
        return next(one for one in self.readers if one.key == key)

    # ------------------------------------------------------------------ asking
    async def read(self, nearby: list[Nearby], now: float | None = None) -> None:
        """Ask every reader once, and take in what they say. Only one at a time, however many people press the button."""
        async with self.busy:
            if not self.wanted():
                return
            at_home = self.readers[0]  # Home Assistant: whatever it knows doesn't have to be asked again
            found = {at_home.key: await self._from(at_home, nearby, now)}
            known = {thing.mac for thing in found[at_home.key] or [] if thing.mac}
            makers = {thing.maker for thing in found[at_home.key] or []}
            others = [one for one in self.readers[1:] if not (one.key == "hue" and "Philips Hue" in makers)]  # its lights have no address of their own to tell them apart by
            rest = [one for one in nearby if one.mac not in known]
            for reader, things in zip(others, await asyncio.gather(*(self._from(one, rest, now) for one in others))):
                found[reader.key] = things
            for reader in self.readers[1:]:
                if reader not in others:
                    reader.found = []
                    self.forget_all_of(reader.key)
            self._take_in(found, now or time.time())

    async def _from(self, reader: Reader, nearby: list[Nearby], now: float | None) -> list[SmartThing] | None:
        """What one reader can see. None when the reader as a whole didn't get anywhere, which says nothing about its things."""
        try:
            things = await reader.read(nearby)
        except Exception as problem:
            reader.problem = friendly_error(problem)
            return None
        self.answered[reader.key] = now or time.time()
        for thing in things:
            thing.source = reader.key
        return things

    def _take_in(self, found: dict[str, list[SmartThing] | None], now: float) -> None:
        """Bring the list up to date, and write down whatever has changed."""
        told = {thing.id: thing for things in found.values() for thing in things or []}
        by_home = {thing.mac for thing in found.get(self.readers[0].key) or [] if thing.mac}
        today = time.strftime("%Y-%m-%d", time.localtime(now))
        for ident, thing in told.items():
            if ident not in self.things and len(self.things) >= MOST:
                continue
            old, new = self.things.get(ident), ident not in self.first
            self.missed.pop(ident, None)
            self._count_the_day(thing, today)
            self.things[ident] = thing
            self.first.setdefault(ident, now)
            if new or not old or self._worth_keeping(old) != self._worth_keeping(thing) or now - self.seen.get(ident, 0) > 3600:
                if thing.answering:
                    self.seen[ident] = now
                self._keep(ident)
            elif thing.answering:
                self.seen[ident] = now  # in memory: writing it down every half a minute would wear out a memory card
            self._note(ident, GONE if not thing.answering else ON if thing.on else OFF if thing.on is False else None, thing.since if new else None, now)
        for ident, thing in list(self.things.items()):
            if ident in told or found.get(thing.source) is None:
                continue
            if thing.mac in by_home and thing.source != self.readers[0].key:
                self.forget(ident)  # Home Assistant knows this one now
                continue
            self.missed[ident] = self.missed.get(ident, 0) + 1
            if self.missed[ident] >= MISSES and thing.answering:
                thing.answering, thing.on, thing.watts = False, None, None
                self._keep(ident)
                self._note(ident, GONE, None, now)
        self.db.commit()

    @staticmethod
    def _worth_keeping(thing: SmartThing) -> dict:
        """Everything about a thing apart from what changes all the time."""
        return {k: v for k, v in thing.to_dict().items() if k not in ("watts", "today_wh", "total_wh", "since", "signal")}

    def _keep(self, ident: str) -> None:
        """Write one thing down."""
        self.db.execute("INSERT OR REPLACE INTO smart_things VALUES (?, ?, ?, ?)", (ident, json.dumps(self.things[ident].to_dict()), self.first[ident], self.seen.get(ident, 0)))

    def _note(self, ident: str, state: int | None, since: float | None, now: float) -> None:
        """Write down that something was switched, or stopped answering. `since` is when, for one that has only just been met and says."""
        changes = self.changes[ident]
        if state is None or (changes and changes[-1][1] == state):
            return
        at = since if since and now - LOOKS_BACK < since <= now and not changes else now
        changes.append((at, state))
        self.db.execute("INSERT INTO smart_changes VALUES (?, ?, ?)", (ident, at, state))

    def _count_the_day(self, thing: SmartThing, today: str) -> None:
        """For a meter that only ever counts up: what it has counted since the day began."""
        if thing.today_wh is not None or thing.total_wh is None:
            return
        row = self.db.execute("SELECT day, start FROM smart_meter WHERE thing = ?", (thing.id,)).fetchone()
        if not row or row[0] != today or thing.total_wh < row[1]:  # a new day, or it was reset
            self.db.execute("INSERT OR REPLACE INTO smart_meter VALUES (?, ?, ?)", (thing.id, today, thing.total_wh))
            thing.today_wh = 0.0 if row else None  # the first time, nobody knows what it had counted before
            return
        thing.today_wh = thing.total_wh - row[1]

    # ------------------------------------------------------------------ forgetting
    def forget(self, ident: str) -> None:
        """Forget one thing and everything it did. It comes back if it's still there."""
        for kept in (self.things, self.first, self.seen, self.missed, self.changes):
            kept.pop(ident, None)
        for table, column in (("smart_things", "id"), ("smart_changes", "thing"), ("smart_meter", "thing")):
            self.db.execute(f"DELETE FROM {table} WHERE {column} = ?", (ident,))
        self.db.commit()

    def forget_all_of(self, key: str) -> None:
        """Forget everything one reader found: its sign-in has been taken away."""
        for ident in [i for i, thing in self.things.items() if thing.source == key]:
            self.forget(ident)

    def prune(self, now: float | None = None) -> None:
        """Leave out anything that hasn't answered for a month, and what was switched before that. The last thing it did is kept: it's how it still is."""
        now = now or time.time()
        for ident in [i for i in self.things if now - max(self.seen.get(i, 0), self.first.get(i, 0)) > KEEP]:
            self.forget(ident)
        for ident, changes in self.changes.items():
            old = [i for i, (ts, _) in enumerate(changes) if ts < now - LOOKS_BACK]
            if len(old) > 1:
                self.db.execute("DELETE FROM smart_changes WHERE thing = ? AND ts < ?", (ident, changes[old[-1]][0]))
                del changes[:old[-1]]
        self.db.commit()

    # ------------------------------------------------------------------ what it has been doing
    def bars(self, ident: str, now: float, back: float = DAY) -> list[list[float]]:
        """The last day as [where it starts, how wide, what it was], in hundredths of the bar. Only the parts where it was on, or didn't answer."""
        start, out = now - back, []
        changes = self.changes.get(ident) or []
        for i, (ts, state) in enumerate(changes):
            until = changes[i + 1][0] if i + 1 < len(changes) else now
            if state == OFF or until <= start:
                continue
            left = max(ts, start)
            out.append([round((left - start) / back * 100, 2), round((until - left) / back * 100, 2), state])
        return out

    def left_on(self, ident: str, now: float) -> dict | None:
        """{"for": seconds it's been on, "most": the longest it usually is}, for something that seems to have been left on. None for everything else."""
        changes = self.changes.get(ident) or []
        if not changes or changes[-1][1] != ON or now - self.first.get(ident, now) < KNOWS_ITS_WAYS:
            return None
        lasted = now - changes[-1][0]
        runs = [end - ts for (ts, state), (end, _) in zip(changes, changes[1:]) if state == ON and end > now - LOOKS_BACK]
        if lasted < LONGER or len(runs) < USUALLY:  # with nothing to compare it with, it may well always be on
            return None
        most = max(runs)
        return {"for": lasted, "most": most} if lasted > max(most * 1.5, most + 3600) and most < 20 * 3600 else None

    def view(self, now: float | None = None) -> list[dict]:
        """Every thing, for the pages, by name."""
        now, rows = now or time.time(), []
        for ident, thing in self.things.items() if self.wanted() else ():
            changes = self.changes.get(ident) or []
            quiet = now - self.answered.get(thing.source, self.started) > STALE  # nobody has been able to ask lately
            since = changes[-1][0] if changes else None
            left = None if quiet else self.left_on(ident, now)
            met = any(state != GONE for _, state in changes)
            stage = "unknown" if quiet else "warn" if left else "ok" if thing.answering else "down" if met and since and now - since < LONG_GONE and thing.type != "light" else "offline"
            rows.append({"id": ident, "name": thing.name, "type": thing.type, "icon": picture_for(thing.type, thing.name), "maker": thing.maker, "model": thing.model, "mac": thing.mac, "address": thing.address,
                         "on": None if quiet or not thing.answering else thing.on, "stage": stage, "since": since, "left_on": left, "watts": None if quiet else thing.watts, "today_wh": thing.today_wh,
                         "signal": thing.signal, "room": thing.room, "floor": thing.floor, "through": self.reader(thing.source).name if thing.source else "", "one_of": thing.one_of, "bars": self.bars(ident, now)})
        return sorted(rows, key=lambda row: natural_key(row["name"]))

    # ------------------------------------------------------------------ what the rest of Box Beacon can learn from it
    def rooms(self) -> list[tuple[str, str, int | None]]:
        """Every room Home Assistant has: (its name, its floor, how high up that is)."""
        return self.readers[0].rooms if self.wanted() else []

    def where(self) -> dict[str, tuple[str, str]]:
        """Where Home Assistant has things on the network that can't be switched, such as a camera: {hardware address: (room, floor)}."""
        return self.readers[0].where if self.wanted() else {}

    def names(self) -> dict[str, str]:
        """What their owner calls things on the network: {hardware address: name}. A lead with several sockets has several names, so it's left out."""
        if not self.wanted():
            return {}
        return {**self.readers[0].called, **{thing.mac: thing.name for thing in self.things.values() if thing.mac and thing.one_of == 1}}
