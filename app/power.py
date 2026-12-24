"""
Power cuts: notices one, and tells its story: what went off, what came back, and what didn't.

What it does:
    Nothing tells Box Beacon that the power went, but there are signs. Most
    things say how long they've been on. When the switch, the NAS and the
    router all started within a few minutes of each other, that wasn't a
    coincidence. If Box Beacon's own machine started then too, the gap in its
    notes says when the power went. A battery backup (UPS) knows exactly, and
    is believed at once.

    Computers that restart together at night are installing updates, so PCs
    don't count as signs, and neither does a camera or an access point that
    gets its power from a switch that restarted.

    Ten minutes after the power is back, the story is told: when it went, when
    it came back, what stayed on, and what hasn't come back.

What uses it: app/main.py, once a minute; the Power cuts page and the weekly report.
What it needs: the database from app/store.py.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass

from .mailer import Story

TOGETHER = 600          # things that start within this many seconds of each other started together
SETTLE = 600            # how long to wait after the power is back before saying what hasn't
JITTER = 150            # "how long I've been on" is never exact: only a bigger jump than this is a restart
QUIET = 180             # a gap in Box Beacon's notes longer than this means it was off
FOLLOW = 86400          # how long to go on noticing what comes back late
SURE_SIGNS = {"switch", "firewall", "router", "wifi", "storage", "ups"}  # things that don't restart for updates at the same hour as everything else
ALWAYS_ON = SURE_SIGNS | {"server", "recorder", "automation", "hub"}
POWERED_BY_CABLE = {"wifi", "camera", "phone", "doorbell"}


@dataclass
class Seen:
    """One device, as it is now."""

    id: str
    name: str
    type: str
    on: bool                     # answering now
    booted: float | None = None  # when it last started, if it says
    behind: str = ""             # the watched device it's connected through


class PowerCuts:
    """What was on a minute ago, and every power cut there has been."""

    def __init__(self, db: sqlite3.Connection):
        """Read what was on when Box Beacon last wrote it down."""
        self.db = db
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS power_cuts (id INTEGER PRIMARY KEY, went REAL, back REAL, how TEXT, story TEXT, told INTEGER);
            CREATE TABLE IF NOT EXISTS power_notes (one INTEGER PRIMARY KEY CHECK (one = 1), at REAL, stopped INTEGER, was_on TEXT);
            CREATE TABLE IF NOT EXISTS boots (device TEXT PRIMARY KEY, booted REAL) WITHOUT ROWID;
            """
        )
        db.commit()
        row = db.execute("SELECT at, stopped, was_on FROM power_notes").fetchone()
        self.last_note, self.stopped = (row[0], bool(row[1])) if row else (None, True)
        self.was_on: dict[str, float] = json.loads(row[2]) if row else {}   # device -> when it was last seen on
        self.boots: dict[str, float] = dict(db.execute("SELECT device, booted FROM boots"))
        self.restarts: dict[str, tuple[float, float, str, str]] = {}        # device -> (last seen before, started again, type, what it's behind)
        self.noted = 0.0
        self.on_battery: float | None = None                                # since when a UPS has been running on its battery

    # ------------------------------------------------------------------ taking notes
    def awake(self, machine_booted: float, now: float | None = None) -> None:
        """Box Beacon has just started. If its machine started too, since the last note, that's a sign."""
        now = now or time.time()
        if self.last_note and not self.stopped and now - self.last_note > QUIET and machine_booted > self.last_note - 60:
            self.restarts["box-beacon"] = (self.last_note, machine_booted, "server", "")

    def asleep(self, now: float | None = None) -> None:
        """Box Beacon is being stopped in the ordinary way, so the gap that follows isn't a power cut."""
        self._note(now or time.time(), stopped=1)

    def _note(self, now: float, stopped: int = 0) -> None:
        """Write down the time, and what's on."""
        self.db.execute("INSERT OR REPLACE INTO power_notes VALUES (1, ?, ?, ?)", (now, stopped, json.dumps({one: round(at) for one, at in self.was_on.items()})))
        self.db.commit()
        self.noted = self.last_note = now

    def look(self, devices: list[Seen], now: float | None = None, battery: bool | None = None) -> list[dict]:
        """One look, about once a minute. Returns the power cuts whose story is ready to be told.

        `battery` is True when a UPS says the mains is off, False when it says it's on, and None when there isn't one.
        """
        now, here = now or time.time(), {d.id: d for d in devices}
        for d in devices:
            before = self.boots.get(d.id)
            if d.booted and (before is None or abs(d.booted - before) > JITTER):
                if before is not None and d.booted > before:
                    self.restarts[d.id] = (self.was_on.get(d.id, d.booted), d.booted, d.type, d.behind)
                self.boots[d.id] = d.booted
                self.db.execute("INSERT OR REPLACE INTO boots VALUES (?,?)", (d.id, d.booted))
        self.restarts = {one: r for one, r in self.restarts.items() if now - r[1] < 2 * TOGETHER + SETTLE}
        self._battery(battery, now)
        self._find_one(here, now)
        ready = self._follow(here, now)
        for d in devices:
            if d.on:
                self.was_on[d.id] = now
        self.was_on = {one: at for one, at in self.was_on.items() if now - at < 7 * FOLLOW}
        if now - self.noted >= 60:
            self._note(now)
        return ready

    # ------------------------------------------------------------------ is this a power cut?
    def _battery(self, battery: bool | None, now: float) -> None:
        """A UPS knows for certain."""
        if battery and self.on_battery is None:
            self.on_battery = now
        elif battery is False and self.on_battery is not None:
            went, self.on_battery = self.on_battery, None
            if now - went >= 5:  # a flicker, or the UPS testing its own battery, isn't worth a page
                self._keep(went, now, "ups")

    def _find_one(self, here: dict[str, Seen], now: float) -> None:
        """Look for three always-on things that started together, at least one of them network equipment or a NAS."""
        signs = {one: r for one, r in self.restarts.items() if r[2] in ALWAYS_ON and not (r[2] in POWERED_BY_CABLE and r[3] in self.restarts)}
        for _, back, _, _ in sorted(signs.values(), key=lambda r: r[1]):
            together = {one: r for one, r in signs.items() if 0 <= r[1] - back <= TOGETHER}
            kinds = {r[2] for r in together.values()}
            if len(together) >= 3 and len(kinds) >= 2 and kinds & SURE_SIGNS:
                went = min(max(r[0] for r in together.values()), back)
                self._keep(went, back, "starts")
                for one in together:
                    self.restarts.pop(one)
                return

    def _keep(self, went: float, back: float, how: str) -> None:
        """Write down a power cut, unless it's one that's already known."""
        known = self.db.execute("SELECT id, how FROM power_cuts WHERE back > ? AND went < ?", (went - TOGETHER, back + TOGETHER)).fetchone()
        if known and how == "ups" != known[1]:  # the same one, and now the exact times are known
            self.db.execute("UPDATE power_cuts SET went = ?, back = ?, how = 'ups' WHERE id = ?", (went, back, known[0]))
        elif not known:
            before = [one for one, at in self.was_on.items() if went - at < 2 * QUIET + 60]
            self.db.execute("INSERT INTO power_cuts (went, back, how, story, told) VALUES (?,?,?,?,0)", (went, back, how, json.dumps({"before": before, "devices": {}})))
        self.db.commit()

    # ------------------------------------------------------------------ the story
    def _follow(self, here: dict[str, Seen], now: float) -> list[dict]:
        """For a day after each one, note what comes back and when. Returns those that have settled and haven't been told."""
        ready = []
        for number, went, back, told, story in self.db.execute("SELECT id, went, back, told, story FROM power_cuts WHERE back > ?", (now - FOLLOW,)).fetchall():
            story = json.loads(story)
            before = json.dumps(story["devices"])
            for one in story["before"]:
                d, known = here.get(one), story["devices"].get(one)
                if known and known["how"] != "gone":
                    continue
                name = d.name if d else (known or {}).get("name", one)
                if d and d.on:
                    stayed = d.booted is not None and d.booted < went - JITTER
                    story["devices"][one] = {"name": name, "how": "stayed" if stayed else "back", "at": d.booted if d.booted and d.booted >= went - JITTER else None if stayed else round(now)}
                elif now - back >= SETTLE or known:
                    story["devices"][one] = {"name": name, "how": "gone", "at": None}
            if json.dumps(story["devices"]) != before:
                self.db.execute("UPDATE power_cuts SET story = ? WHERE id = ?", (json.dumps(story), number))
            if not told and now - back >= SETTLE:
                self.db.execute("UPDATE power_cuts SET told = 1 WHERE id = ?", (number,))
                ready.append(self._one(number, went, back, story))
        self.db.commit()
        return ready

    @staticmethod
    def _one(number: int, went: float, back: float, story: dict, how: str = "") -> dict:
        """One power cut for the page: when, how long, and three lists."""
        lists = {name: sorted(({"id": one, "name": d["name"], "at": d["at"]} for one, d in story["devices"].items() if d["how"] == kind), key=lambda d: d["name"].casefold())
                 for name, kind in (("returned", "back"), ("stayed", "stayed"), ("gone", "gone"))}
        return {"id": number, "went": went, "back": back, "seconds": max(0, back - went), "how": how, **lists}

    def view(self, start: float = 0) -> list[dict]:
        """Every power cut since a certain time, newest first."""
        rows = self.db.execute("SELECT id, went, back, story, how FROM power_cuts WHERE back > ? ORDER BY went DESC LIMIT 100", (start,))
        return [self._one(number, went, back, json.loads(story), how) for number, went, back, story, how in rows]

    def prune(self, keep_days: int, now: float | None = None) -> None:
        """Forget what's older than events are kept."""
        self.db.execute("DELETE FROM power_cuts WHERE back < ?", ((now or time.time()) - keep_days * 86400,))
        self.db.commit()


def news(cut: dict, link: str) -> Story:
    """What to tell people once it has settled."""
    clock = lambda ts: time.strftime("%H:%M", time.localtime(ts))  # noqa: E731
    parts = [f"The power went at about {clock(cut['went'])} and was back at {clock(cut['back'])}."]
    if cut["gone"]:
        names = ", ".join(d["name"] for d in cut["gone"][:10]) + (f" and {len(cut['gone']) - 10} more" if len(cut["gone"]) > 10 else "")
        parts.append(f"{len(cut['gone'])} {'thing hasn' if len(cut['gone']) == 1 else 'things haven'}'t come back: {names}.")
    elif cut["returned"]:
        parts.append("Everything that went off has come back.")
    if cut["stayed"]:
        parts.append(f"{len(cut['stayed'])} stayed on.")
    return Story(f"Power cut, {clock(cut['went'])} to {clock(cut['back'])}", " ".join(parts), "warn" if cut["gone"] else "news", f"{link}/#reports/power" if link else "")
