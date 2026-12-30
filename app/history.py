"""
History: every reading your devices send, so the dashboard can draw graphs.

What it does:
    * keeps every reading (CPU, memory, disks, temperature...) for a number of
      days, 30 unless changed in Settings → History;
    * then keeps one record a day for each reading: that day's average. A year
      of those shows roughly how a machine runs, in very little space;
    * never uses more than the space chosen in Settings (30 GB unless
      changed). If that fills first, the oldest days are averaged early.

    Readings are held in memory and written together once a minute. That is
    much kinder to an SD card than writing each one as it arrives.

    Graphs and tidying up can take a while, so app/main.py runs them in a helper
    thread and the dashboard carries on meanwhile. Two locks keep the threads out
    of each other's way: `lock` for the readings waiting in memory, held for a
    moment, and `writing` for changes to the file.

    Everything is in its own file, history.db in the data folder, so its size
    is easy to see, and deleting it loses the graphs and nothing else. Errors,
    events and issues are kept separately, in full (app/store.py, app/issues.py).

What uses it: app/main.py (every report and every collector's results go in;
the device page's graphs come out).
What it needs: a data folder it can write to. SQLite comes with Python.
"""

from __future__ import annotations

import shutil
import sqlite3
import threading
import time
from pathlib import Path

from .models import Device

DAY = 86400
GB = 1024 ** 3
# How far back each button on the device page goes, in seconds.
RANGES = {"day": DAY, "week": 7 * DAY, "month": 30 * DAY, "year": 365 * DAY}
MAX_POINTS = 300  # as many as a graph can show; more would only make the page slower
MAX_GRAPHS = 200  # for one device. A machine has a couple of dozen, but one that's misbehaving could name a new disk every minute
MAX_WAITING = 200_000  # readings held in memory if the disk is full; after that the oldest are let go
# The day a reading belongs to, by the clock where Box Beacon runs, e.g. 20261223.
LOCAL_DAY = "CAST(strftime('%Y%m%d', ts, 'unixepoch', 'localtime') AS INTEGER)"


def day_number(ts: float) -> int:
    """A time as a whole number for its day, e.g. 20261223, matching LOCAL_DAY above."""
    return int(time.strftime("%Y%m%d", time.localtime(ts)))


def day_start(day: int) -> float:
    """The moment a day number begins, by the local clock."""
    return time.mktime(time.strptime(str(day), "%Y%m%d"))


class History:
    """Every reading for a while, then one average a day."""

    def __init__(self, data_dir: str | Path, limits):
        """`limits()` gives Settings' history choices each time they're needed, so changes apply straight away."""
        self.path = Path(data_dir) / "history.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.limits = limits
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        # Must be set before the first table is made: lets the file shrink again when old readings go.
        self.db.execute("PRAGMA auto_vacuum = INCREMENTAL")
        # Write-ahead logging with normal syncing writes far less to an SD card. If the power goes,
        # the last minute of readings can be lost, but the file itself is never damaged.
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = NORMAL")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS series (
                id INTEGER PRIMARY KEY, device_id TEXT, label TEXT, unit TEXT, top REAL,
                UNIQUE (device_id, label)
            );
            CREATE TABLE IF NOT EXISTS readings (
                series INTEGER, ts INTEGER, value REAL, PRIMARY KEY (series, ts)
            ) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS daily (
                series INTEGER, day INTEGER, average REAL, PRIMARY KEY (series, day)
            ) WITHOUT ROWID;
            """
        )
        self.db.commit()
        self.series: dict[tuple[str, str], int] = {
            (device, label): number for number, device, label in self.db.execute("SELECT id, device_id, label FROM series")
        }
        self.waiting: dict[tuple[int, int], float] = {}  # (series, time) -> value, not written yet
        self.last_seen: dict[str, float] = {}            # device id -> the reading time already recorded
        self.lock, self.writing = threading.Lock(), threading.RLock()
        self.complained = 0.0                            # when the log last said that writing failed

    # ------------------------------------------------------------------ readings going in
    def _series_for(self, device_id: str, label: str, unit: str, top: float) -> int:
        """The number a reading is kept under, made the first time it's seen."""
        key = (device_id, label)
        if key not in self.series:
            with self.writing:
                self.db.execute("INSERT OR IGNORE INTO series (device_id, label, unit, top) VALUES (?,?,?,?)",
                                (device_id, label, unit, top))
                self.db.commit()  # straight away: waiting for flush() would keep the file locked for up to a minute
                self.series[key] = self.db.execute("SELECT id FROM series WHERE device_id = ? AND label = ?", key).fetchone()[0]
        return self.series[key]

    def record(self, device: Device, now: float | None = None) -> None:
        """Remember a device's readings, once for each time it was actually heard from.

        The watchdog looks at every device again every half minute, even ones that
        have gone quiet. Without the check on last_seen, a dead machine's last
        reading would be written again and again and its graph would look healthy.
        Anything over a day old is left out too: after a restart, a machine that
        has been off for weeks must not change an average already worked out.

        A graph is never worth losing an alert for, so if the file can't be
        written (a full disk, say) the log says so and everything else carries on.
        """
        if self.last_seen.get(device.id) == device.last_seen or (now or time.time()) - device.last_seen > DAY:
            return
        self.last_seen[device.id] = device.last_seen
        try:
            for gauge in device.gauges:
                if (device.id, gauge.label) not in self.series and sum(one == device.id for one, _ in self.series) >= MAX_GRAPHS:
                    continue
                number = self._series_for(device.id, gauge.label, gauge.unit.strip(), gauge.max)
                with self.lock:
                    self.waiting[(number, int(device.last_seen))] = round(float(gauge.value), 2)
                    if len(self.waiting) > MAX_WAITING:
                        self.waiting.pop(next(iter(self.waiting)))
        except sqlite3.Error as problem:
            self._complain(problem)

    def note(self, device_id: str, label: str, unit: str, value: float, when: float) -> None:
        """Remember one number that isn't on a device's card, such as the traffic on a switch's port."""
        try:
            number = self._series_for(device_id, label, unit, 0)
            with self.lock:
                self.waiting[(number, int(when))] = round(float(value), 2)
        except sqlite3.Error as problem:
            self._complain(problem)

    def _complain(self, problem: Exception) -> None:
        """Say in the log that the history can't be written, at most once an hour."""
        if time.time() - self.complained > 3600:
            self.complained = time.time()
            print(f"[history] couldn't write: {problem}. Is the disk full? Watching and alerts carry on.")

    def flush(self) -> int:
        """Write the waiting readings in one go. Returns how many there were. If it fails, they wait for the next go."""
        with self.writing:
            # Taken away in one move, so a reading that arrives while these are being written isn't lost.
            with self.lock:
                taken, self.waiting = self.waiting, {}
            try:
                if taken:
                    self.db.executemany("INSERT OR REPLACE INTO readings VALUES (?,?,?)",
                                        [(number, ts, value) for (number, ts), value in taken.items()])
                self.db.commit()
            except sqlite3.Error:
                with self.lock:
                    self.waiting = {**taken, **self.waiting}
                raise
        return len(taken)

    def _flush_if_possible(self) -> None:
        """Before reading: bring the file up to date, but show what there is if it can't be written."""
        try:
            self.flush()
        except sqlite3.Error as problem:
            self._complain(problem)

    def forget(self, device_id: str) -> None:
        """Delete everything kept about a device that has been removed."""
        with self.writing:
            numbers = [number for (device, _), number in self.series.items() if device == device_id]
            with self.lock:
                self.waiting = {key: value for key, value in self.waiting.items() if key[0] not in numbers}
            self.series = {key: number for key, number in self.series.items() if key[0] != device_id}
            self.last_seen.pop(device_id, None)
            for number in numbers:
                self.db.execute("DELETE FROM readings WHERE series = ?", (number,))
                self.db.execute("DELETE FROM daily WHERE series = ?", (number,))
                self.db.execute("DELETE FROM series WHERE id = ?", (number,))
            self.db.commit()

    # ------------------------------------------------------------------ keeping to the limits
    def _average_before(self, cutoff_day: int) -> None:
        """Turn every day before `cutoff_day` into one average for each reading, then clear its readings.

        One reading at a time, so others can use the file in between.
        """
        until, daily = int(day_start(cutoff_day)), self.limits()["daily"]
        for number in list(self.series.values()):
            with self.writing:
                if daily:
                    self.db.execute(
                        f"INSERT OR REPLACE INTO daily SELECT series, {LOCAL_DAY}, ROUND(AVG(value), 2) FROM readings "
                        f"WHERE series = ? AND ts < ? GROUP BY series, {LOCAL_DAY}", (number, until))
                cleared = self.db.execute("DELETE FROM readings WHERE series = ? AND ts < ?", (number, until)).rowcount
                self.db.commit()
            if cleared:
                time.sleep(0.01)  # a gap for anything else waiting to use the file

    def _oldest_day(self) -> int | None:
        """The first day that still has every reading, or None when there are none."""
        oldest = [self.db.execute("SELECT MIN(ts) FROM readings WHERE series = ?", (number,)).fetchone()[0]
                  for number in list(self.series.values())]
        oldest = [ts for ts in oldest if ts is not None]
        return day_number(min(oldest)) if oldest else None

    def size(self) -> int:
        """How many bytes the history takes up."""
        pages, free = (self.db.execute(f"PRAGMA {name}").fetchone()[0] for name in ("page_count", "freelist_count"))
        return (pages - free) * self.db.execute("PRAGMA page_size").fetchone()[0]

    def tidy(self, now: float | None = None) -> None:
        """Keep to the limits in Settings: average and clear old days, then make sure it all fits."""
        now = now or time.time()
        self.flush()
        limits = self.limits()
        self._average_before(day_number(now - limits["days"] * DAY))
        # Too big: average the oldest day early, one at a time, but always leave today alone.
        most = limits["max_gb"] * GB
        while self.size() > most:
            oldest = self._oldest_day()
            if oldest is None or oldest >= day_number(now):
                break
            self._average_before(day_number(day_start(oldest) + 1.5 * DAY))  # 1.5 days on is always the next day
        keep_daily = limits["daily_days"] if limits["daily"] else 0
        with self.writing:
            self.db.execute("DELETE FROM daily WHERE day < ?", (day_number(now - keep_daily * DAY),))
            self.db.commit()
        # Give the cleared space back to the disk, 8 MB or so at a time. SQLite frees a page for each
        # row it's asked for, so every row has to be fetched, or only the first page is ever freed.
        while self.db.execute("PRAGMA freelist_count").fetchone()[0]:
            with self.writing:
                freed = self.db.execute("PRAGMA incremental_vacuum(2000)").fetchall()
                self.db.commit()
            if not freed:
                break

    # ------------------------------------------------------------------ graphs coming out
    def labels(self, device_id: str) -> list[dict]:
        """The readings kept for a device, e.g. CPU, Memory and Disk /."""
        rows = self.db.execute("SELECT label, unit, top FROM series WHERE device_id = ? ORDER BY id", (device_id,))
        return [{"label": label, "unit": unit, "max": top} for label, unit, top in rows]

    def graph(self, device_id: str, label: str, span: str, now: float | None = None) -> list[list[float]]:
        """The points for one graph, oldest first, as [time, value] pairs.

        Up to a month the readings are gathered into at most MAX_POINTS equal
        steps, each the average of what's inside it. A year is one point a day:
        the saved averages, and averages worked out now for days still kept in full.
        """
        number = self.series.get((device_id, label))
        if number is None or span not in RANGES:
            return []
        self._flush_if_possible()
        now = now or time.time()
        since = int(now - RANGES[span])
        if span == "year":
            since = int(day_start(day_number(since)))  # whole days only, so the first average is a fair one
            days = dict(self.db.execute("SELECT day, average FROM daily WHERE series = ? AND day >= ?",
                                        (number, day_number(since))))
            days.update(self.db.execute(
                f"SELECT {LOCAL_DAY}, ROUND(AVG(value), 2) FROM readings WHERE series = ? AND ts >= ? GROUP BY 1",
                (number, since)))
            return [[day_start(day) + DAY / 2, value] for day, value in sorted(days.items())]
        step = max(60, RANGES[span] // MAX_POINTS)
        rows = self.db.execute(
            "SELECT ts / ? * ?, ROUND(AVG(value), 2) FROM readings WHERE series = ? AND ts >= ? GROUP BY ts / ? ORDER BY 1",
            (step, step, number, since, step))
        points = [[ts + step / 2, value] for ts, value in rows]
        # Longer than the days kept in full (someone chose 7 days, and asks for a month): fill in with the averages.
        first = points[0][0] if points else now
        older = self.db.execute("SELECT day, average FROM daily WHERE series = ? AND day >= ? ORDER BY day",
                                (number, day_number(since)))
        return [[day_start(day) + DAY / 2, value] for day, value in older if day_start(day) + DAY <= first] + points

    def by_day(self, device_id: str, label: str, days: int, now: float | None = None) -> list[tuple[float, float]]:
        """One average for each of the last few days, oldest first, as (day, value). The day is a plain number, one more each day."""
        number = self.series.get((device_id, label))
        if number is None:
            return []
        self._flush_if_possible()
        since = day_start(day_number((now or time.time()) - days * DAY))
        found = dict(self.db.execute("SELECT day, average FROM daily WHERE series = ? AND day >= ?", (number, day_number(since))))
        found.update(self.db.execute(f"SELECT {LOCAL_DAY}, AVG(value) FROM readings WHERE series = ? AND ts >= ? GROUP BY 1", (number, int(since))))
        return [(round(day_start(day) / DAY), value) for day, value in sorted(found.items())]

    def stretch(self, device_id: str, label: str, start: float, end: float, step: int) -> dict[int, tuple[float, float, float]]:
        """Any stretch of time in equal steps: {step number: (average, lowest, highest)}. Steps with nothing in them are left out.

        Days that are only kept as an average fill the one step their midday falls in.
        """
        number = self.series.get((device_id, label))
        if number is None:
            return {}
        self._flush_if_possible()
        start, end = int(start), int(end)
        found = {}
        for day, value in self.db.execute("SELECT day, average FROM daily WHERE series = ? AND day BETWEEN ? AND ?", (number, day_number(start), day_number(end))):
            noon = day_start(day) + DAY / 2
            if start <= noon < end:
                found[int((noon - start) // step)] = (value, value, value)
        for slot, *values in self.db.execute("SELECT (ts - ?) / ?, AVG(value), MIN(value), MAX(value) FROM readings WHERE series = ? AND ts >= ? AND ts < ? GROUP BY 1",
                                             (start, step, number, start, end)):
            found[slot] = tuple(values)
        return found

    def same_hours(self, device_id: str, label: str, start: float, end: float, days: int = 7) -> tuple[float | None, list[float]]:
        """The average between two times, and between the same two times on each of the days before, where there was anything."""
        number = self.series.get((device_id, label))
        if number is None:
            return None, []
        ask = "SELECT AVG(value) FROM readings WHERE series = ? AND ts >= ? AND ts < ?"
        now, *before = (self.db.execute(ask, (number, int(start - back * DAY), int(end - back * DAY))).fetchone()[0] for back in range(days + 1))
        return now, [value for value in before if value is not None]

    def usage(self) -> dict:
        """What Settings → History shows: space used, the limit, free disk space, and how much is kept."""
        self._flush_if_possible()
        first = self._oldest_day()
        return {
            "bytes": self.size(),
            "limit_bytes": int(self.limits()["max_gb"] * GB),
            "free_bytes": shutil.disk_usage(self.path.parent).free,
            "readings": len(self.series),
            "since": day_start(first) if first else None,
        }

    def close(self) -> None:
        """Write anything waiting and close the file (Box Beacon is stopping)."""
        self.flush()
        self.db.close()
