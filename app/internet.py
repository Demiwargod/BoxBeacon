"""
The internet record: every dropout, how quickly it answers, and how fast it is.

What it does:
    Every half minute it opens and closes a connection to one of three well
    known addresses. If none of them answers twice running, the internet is
    down, and the record says from when until when, and whether your own router
    was still there, which is what a provider asks first. Nothing is sent.

    Speed tests are off until someone chooses how often, because each one uses
    data. They run at a random minute, so every Box Beacon in the country
    doesn't test at once.

    All of it is kept as long as events are, so there's proof for a provider.

What uses it: app/collectors/internet.py (the look every half minute, and the
card on the Overview), app/main.py and app/api_internet.py (the page).
What it needs: the database from app/store.py, and app/speed_test.py.
"""

from __future__ import annotations

import asyncio
import random
import sqlite3
import time

from .speed_test import NoSpeed, run_test

DAY = 86400
# Three companies, so one of them having a bad day is never taken for the internet being down.
PLACES = (("1.1.1.1", 443), ("8.8.8.8", 443), ("9.9.9.9", 443))
PATIENCE = 4            # seconds to wait for an answer
LOOK_AGAIN = 5          # seconds before the second look that makes sure
ON_THIS_PAGE = 30       # days
EVENING = range(18, 23)
TESTS_A_DAY = (0, 1, 2, 4, 8)
FINE, GONE, NOT_KNOWN = "fine", "gone", ""  # how your own router was during a dropout


async def knock(place: tuple[str, int]) -> float | None:
    """How long a place took to answer, in milliseconds, or None if it didn't."""
    began = time.monotonic()
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(*place), PATIENCE)
    except (OSError, asyncio.TimeoutError):
        return None
    took = (time.monotonic() - began) * 1000
    writer.close()
    return took


class InternetRecord:
    """Whether the internet is there, and everything that has happened to it."""

    def __init__(self, db: sqlite3.Connection, get_settings, router=lambda: NOT_KNOWN, knocker=knock, tester=run_test):
        """`get_settings()` gives {"on", "tests_a_day"...}, and `router()` says how your own router is now: FINE, GONE or NOT_KNOWN."""
        self.db, self.get_settings, self.router, self.knocker, self.tester = db, get_settings, router, knocker, tester
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS dropouts (id INTEGER PRIMARY KEY, started REAL, ended REAL, router TEXT);
            CREATE TABLE IF NOT EXISTS speed_tests (ts REAL PRIMARY KEY, down REAL, up REAL, problem TEXT);
            CREATE TABLE IF NOT EXISTS internet_watched (since REAL);
            """
        )
        db.commit()
        # A dropout that was going on when Box Beacon stopped is picked up again.
        self.open: list | None = next((list(row) for row in db.execute("SELECT id, started, router FROM dropouts WHERE ended IS NULL ORDER BY id DESC LIMIT 1")), None)
        self.since: float | None = db.execute("SELECT MIN(since) FROM internet_watched").fetchone()[0]
        self.response: float | None = None
        self.checked = 0.0
        self.testing = ""          # what a speed test is doing now, or "" when none is running
        self.next_place = 0
        self.minute = random.randrange(60)  # the minute past the hour that this one tests at
        self.told_by_unifi: dict[str, str] = {}

    # ------------------------------------------------------------------ is it there?
    async def look(self, now: float | None = None) -> bool | None:
        """See whether the internet answers, and write down any change. None if it never has: this network may have no way out."""
        now = now or time.time()
        self.next_place = (self.next_place + 1) % len(PLACES)
        self.response = await self.knocker(PLACES[self.next_place])
        if self.response is None:
            await self._make_sure()
        self.checked = now
        if self.response is not None:
            if self.since is None:
                self.since = now
                self.db.execute("INSERT INTO internet_watched VALUES (?)", (now,))
                self.db.commit()
            if self.open:
                self._end(now)
            return True
        if self.since is None:
            return None
        router = self.router()
        if not self.open:
            number = self.db.execute("INSERT INTO dropouts (started, router) VALUES (?,?)", (now, router)).lastrowid
            self.open = [number, now, router]
            self.db.commit()
        elif router == GONE != self.open[2]:  # the router was seen to be off at some point, so that's what it was
            self.open[2] = GONE
            self.db.execute("UPDATE dropouts SET router = ? WHERE id = ?", (GONE, self.open[0]))
            self.db.commit()
        return False

    async def _make_sure(self) -> None:
        """One place didn't answer: ask the others, then all of them once more, before calling it down."""
        for wait in (0, LOOK_AGAIN):
            if wait:
                await asyncio.sleep(wait)
            answers = [took for took in await asyncio.gather(*map(self.knocker, PLACES)) if took is not None]
            if answers:
                self.response = min(answers)
                return

    def _end(self, now: float) -> None:
        """It's back."""
        self.db.execute("UPDATE dropouts SET ended = ? WHERE id = ?", (now, self.open[0]))
        self.db.commit()
        self.open = None

    # ------------------------------------------------------------------ how fast is it?
    def test_due(self, now: float | None = None) -> bool:
        """True when it's time for the next speed test."""
        now, often = now or time.time(), self.get_settings()["tests_a_day"]
        if not often or self.testing or self.open or self.since is None:
            return False
        apart, clock = 24 // often, time.localtime(now)
        last = self.db.execute("SELECT MAX(ts) FROM speed_tests").fetchone()[0] or 0
        # At 20:00 and every so many hours before and after it: evenings are when a line is busiest.
        return (clock.tm_hour - 20) % apart == 0 and clock.tm_min >= self.minute and now - last > (apart - 1) * 3600

    async def test(self, now: float | None = None) -> dict:
        """Test the speed now, and keep the answer. A second one asked for meanwhile is refused."""
        if self.testing:
            raise NoSpeed("A test is already running.")
        now, self.testing = now or time.time(), "Starting…"
        try:
            down, up = await asyncio.to_thread(self.tester, told=lambda words: setattr(self, "testing", words))
            result = {"ts": now, "down": down, "up": up, "problem": ""}
        except NoSpeed as why:
            result = {"ts": now, "down": None, "up": None, "problem": str(why)}
        except Exception as problem:  # whatever a broken connection does, the page has to say something and the next test has to run
            result = {"ts": now, "down": None, "up": None, "problem": f"The test stopped ({type(problem).__name__})."}
        finally:
            self.testing = ""
        self.db.execute("INSERT OR REPLACE INTO speed_tests VALUES (?,?,?,?)", (now, result["down"], result["up"], result["problem"]))
        self.db.commit()
        return result

    def last_test(self) -> dict | None:
        """The newest test that worked."""
        row = self.db.execute("SELECT ts, down, up FROM speed_tests WHERE down IS NOT NULL ORDER BY ts DESC LIMIT 1").fetchone()
        return dict(zip(("ts", "down", "up"), row)) if row else None

    # ------------------------------------------------------------------ what the pages show
    def dropouts(self, start: float, end: float) -> list[dict]:
        """Every dropout that was going on between two times, newest first. One that isn't over has no end."""
        rows = self.db.execute("SELECT id, started, ended, router FROM dropouts WHERE started < ? AND COALESCE(ended, ?) > ? ORDER BY started DESC LIMIT 1000", (end, end + 1, start))
        return [{"id": number, "start": started, "end": ended, "seconds": (ended or end) - started, "router": router} for number, started, ended, router in rows]

    def tests(self, start: float, end: float) -> list[dict]:
        """Every speed test between two times, newest first."""
        rows = self.db.execute("SELECT ts, down, up, problem FROM speed_tests WHERE ts BETWEEN ? AND ? ORDER BY ts DESC LIMIT 1000", (start, end))
        return [dict(zip(("ts", "down", "up", "problem"), row)) for row in rows]

    def totals(self, start: float, end: float) -> dict:
        """The whole of a stretch of time in a few numbers. Time before it was watched isn't counted."""
        since = max(start, self.since or end)
        gone = self.dropouts(since, end)
        seconds = sum(min(d["end"] or end, end) - max(d["start"], since) for d in gone)
        speeds = [t for t in self.tests(start, end) if t["down"] is not None]
        evening = [t["down"] for t in speeds if time.localtime(t["ts"]).tm_hour in EVENING]
        other = [t["down"] for t in speeds if time.localtime(t["ts"]).tm_hour not in EVENING]
        return {"count": len(gone), "seconds": seconds, "longest": max((d["seconds"] for d in gone), default=0), "watched": max(0, end - since),
                "up_percent": round(100 * (1 - seconds / (end - since)), 3) if end - since > 0 else None,
                "down": middle([t["down"] for t in speeds]), "up": middle([t["up"] for t in speeds]), "tests": len(speeds),
                "evening": middle(evening) if len(evening) >= 3 and len(other) >= 3 else None, "rest": middle(other) if len(evening) >= 3 and len(other) >= 3 else None}

    def view(self, now: float | None = None, days: int = ON_THIS_PAGE) -> dict:
        """The page: how it is now, the last month in numbers, day by day, and every dropout and test."""
        now = now or time.time()
        year, month, day = time.localtime(now)[:3]
        start = time.mktime((year, month, day - (days - 1), 0, 0, 0, 0, 0, -1))  # whole days, from midnight, counted as days because one is 23 or 25 hours when the clocks change
        gone, by_day = self.dropouts(start, now), []
        midnight = start
        while midnight < now:
            clock = time.localtime(midnight + 1.5 * DAY)  # a day and a half on is always the next day, whatever the clocks do
            tomorrow = time.mktime((*clock[:3], 0, 0, 0, 0, 0, -1))
            down = sum(max(0, min(d["end"] or now, tomorrow) - max(d["start"], midnight)) for d in gone)
            by_day.append({"day": midnight, "seconds": round(down), "watched": bool(self.since and self.since < tomorrow)})
            midnight = tomorrow
        # If this one is still down, the end of the last is before it started, so it's up since then that counts.
        last_end = self.db.execute("SELECT MAX(ended) FROM dropouts").fetchone()[0]
        return {"up": None if self.since is None else not self.open, "since": self.open[1] if self.open else max(filter(None, (last_end, self.since)), default=None),
                "watched_since": self.since, "response": self.response, "checked": self.checked, "testing": self.testing, "days": by_day, "dropouts": gone,
                "tests": self.tests(start, now), "totals": self.totals(start, now), "provider_found": self.told_by_unifi.get("ISP", ""), **self.get_settings()}

    def prune(self, keep_days: int, now: float | None = None) -> None:
        """Forget what's older than events are kept."""
        cutoff = (now or time.time()) - keep_days * DAY
        self.db.execute("DELETE FROM dropouts WHERE ended < ?", (cutoff,))
        self.db.execute("DELETE FROM speed_tests WHERE ts < ?", (cutoff,))
        self.db.commit()


def middle(numbers: list[float]) -> float | None:
    """The one in the middle, which one odd test can't spoil the way it spoils an average."""
    numbers = sorted(numbers)
    return numbers[len(numbers) // 2] if numbers else None
