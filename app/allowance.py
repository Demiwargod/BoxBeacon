"""
Which devices are watched, when there are more than the licence covers.

What it does:
    A licence covers a number of devices. When there are more, some have to
    rest: they stay in every list, in grey, but nothing about them is looked
    at. This decides which.

    By default the ones added first stay watched, so adding something never
    pushes out what was there. When Box Beacon finds a whole network at once
    there is no first, so for those the ones an office can't do without come
    first: servers and storage, then the network, then computers, then the
    rest. Someone can choose for themselves in Settings → Licence, and what
    they choose always comes before that.

    When a device is removed, its place goes to the next in line at once. When
    one is only missing, because its connection was taken away or was slow to
    start, the next in line has its place after a while, and it has that place
    back when it returns.

What uses it: app/main.py, which tells app/store.py what rests.
What it needs: the database from app/store.py.
"""

from __future__ import annotations

import sqlite3
import time

DAY = 86400
MISSING = 900       # seconds a device can be missing before the next in line is watched instead
FORGOTTEN = 30 * DAY  # one that's been missing this long is new again if it comes back
TOGETHER = 600  # devices first seen this many seconds after the very first one all count as added at once
# The order for those, by type. Anything that isn't here comes after.
FIRST = ("server", "storage", "router", "firewall", "switch", "wifi", "ups", "automation", "computer", "printer", "recorder", "camera")


class Allowance:
    """Every device there is, in the order they'd be watched."""

    def __init__(self, db: sqlite3.Connection, limit, now: float | None = None):
        """`limit()` is how many devices are covered now, or None for as many as there are."""
        self.db, self.limit, self.awake = db, limit, now or time.time()
        db.execute("CREATE TABLE IF NOT EXISTS watched_first (device TEXT PRIMARY KEY, first_seen REAL, last_seen REAL, rank INTEGER, chosen INTEGER)")
        db.commit()
        # Every device in the line -> when it was last there. After a start they all count as there, until they've had time to answer.
        self.seen: dict[str, float] = {row[0]: self.awake for row in db.execute("SELECT device FROM watched_first")}
        self.written_down = 0.0
        self._worked_out: tuple[int, set[str]] | None = None  # the limit it was worked out for, and who is watched

    def covers(self, device: str, kind: str, now: float | None = None) -> bool:
        """True if this device is watched. One that's never been seen joins the end of the line."""
        now = now or time.time()
        if device not in self.seen:
            self.db.execute("INSERT OR IGNORE INTO watched_first VALUES (?,?,?,?,0)", (device, now, now, FIRST.index(kind) if kind in FIRST else len(FIRST)))
            self.db.commit()
            self._worked_out = None
        self.seen[device] = max(now, self.seen.get(device, now))
        limit = self.limit()
        return limit is None or device in self.watched(limit)

    def watched(self, limit: int) -> set[str]:
        """The devices that are watched when only this many can be."""
        if not self._worked_out or self._worked_out[0] != limit:
            latest = max(self.seen.values(), default=0.0)
            here = [device for device in self.in_order() if latest - self.seen.get(device, 0.0) < MISSING]
            self._worked_out = (limit, set(here[:limit]))
        return self._worked_out[1]

    def in_order(self) -> list[str]:
        """Every device, the first to be watched first: the ones someone chose, then the ones added first."""
        rows = self.db.execute("SELECT device, first_seen, rank, chosen FROM watched_first").fetchall()
        start = min((row[1] for row in rows), default=0.0)
        order = lambda row: (-row[3], (0, row[2], row[1]) if row[1] - start <= TOGETHER else (1, row[1], 0), row[0])  # noqa: E731
        return [row[0] for row in sorted(rows, key=order)]

    def choose(self, devices: list[str], limit: int) -> None:
        """Watch these ones. If there's room for more, the next in line fill it, and the ones just left out come last."""
        wanted = [device for device in dict.fromkeys(devices) if device in self.seen]
        if len(wanted) > limit:
            raise ValueError(f"That's for {limit} devices, and you chose {len(wanted)}. Untick {len(wanted) - limit}.")
        left_out = self.watched(limit) - set(wanted)
        self.db.execute("UPDATE watched_first SET chosen = 0 WHERE chosen = 1")
        self.db.executemany("UPDATE watched_first SET chosen = 1 WHERE device = ?", [(device,) for device in wanted])
        self.db.executemany("UPDATE watched_first SET chosen = -1 WHERE device = ?", [(device,) for device in left_out])
        self.db.commit()
        self._worked_out = None

    def still_here(self, devices: list[str], now: float | None = None) -> None:
        """Note which devices there are now, so the places of any that are missing can be used."""
        now = now or time.time()
        self.seen.update((device, now) for device in devices if device in self.seen)
        self._worked_out = None
        if now - self.written_down < DAY:  # once a day is enough for the disk, which may be a memory card
            return
        self.written_down = now
        self.db.executemany("UPDATE watched_first SET last_seen = ? WHERE device = ?", [(now, device) for device in devices])
        for (gone,) in self.db.execute("SELECT device FROM watched_first WHERE last_seen < ?", (now - FORGOTTEN,)).fetchall():
            self._forget(gone)
        self.db.commit()

    def forget(self, device: str) -> None:
        """A device has been removed: its place goes to the next in line."""
        self._forget(device)
        self.db.commit()

    def _forget(self, device: str) -> None:
        """Take one out of the line."""
        self.db.execute("DELETE FROM watched_first WHERE device = ?", (device,))
        self.seen.pop(device, None)
        self._worked_out = None
