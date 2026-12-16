"""
Keeps the current state of every device in memory, and writes these to a
small SQLite database so they survive a restart:

  * events       - every time a device changes colour (shown on the Overview page)
  * reports      - the last report from each agent
  * problems     - when each current problem started, so it can turn red,
                   then purple, the longer it lasts (see app/timing.py)
  * area_history - the worst colour in each area for every half hour, for the
                   24-hour bars on the Overview page
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from .models import Check, Device, Status


class Store:
    def __init__(self, data_dir: str, retention_days: int = 30):
        Path(data_dir).mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(Path(data_dir) / "boxbeacon.db", check_same_thread=False)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                ts REAL, device_id TEXT, device_name TEXT, category TEXT,
                old_status TEXT, new_status TEXT, summary TEXT
            );
            CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
            CREATE TABLE IF NOT EXISTS reports (
                id TEXT PRIMARY KEY, payload TEXT, received REAL
            );
            CREATE TABLE IF NOT EXISTS problems (
                device_id TEXT PRIMARY KEY, since REAL, crit_since REAL
            );
            CREATE TABLE IF NOT EXISTS area_history (
                area TEXT, slot INTEGER, worst INTEGER, PRIMARY KEY (area, slot)
            );
            """
        )
        self.retention_days = retention_days
        self.devices: dict[str, Device] = {}
        # device id -> [when the problem started, when it turned critical (or None)]
        self.problems: dict[str, list] = {
            row[0]: [row[1], row[2]] for row in self.db.execute("SELECT device_id, since, crit_since FROM problems")
        }

    # ---------------------------------------------------------------- devices
    def upsert(self, device: Device) -> None:
        old = self.devices.get(device.id)
        self.devices[device.id] = device
        new_status = device.status
        old_status = old.status if old else None
        # Log a change, but don't log "nothing -> OK" on first sight (too noisy).
        if old_status != new_status and not (old_status is None and new_status == Status.OK):
            self._log_event(device, old_status, new_status)
        self._track_problem(device.id, new_status)

    def _track_problem(self, dev_id: str, status: Status, now: float | None = None) -> None:
        """Remember when a problem started and when it turned critical; forget both once it's fixed."""
        now = now or time.time()
        known = self.problems.get(dev_id)
        if status < Status.WARN:
            if known:
                del self.problems[dev_id]
                self.db.execute("DELETE FROM problems WHERE device_id = ?", (dev_id,))
                self.db.commit()
            return
        since, crit_since = known if known else (now, None)
        if status == Status.CRIT and crit_since is None:
            crit_since = now
        elif status != Status.CRIT:
            crit_since = None  # back to a warning: the red clock starts again next time
        if known != [since, crit_since]:
            self.problems[dev_id] = [since, crit_since]
            self.db.execute("INSERT OR REPLACE INTO problems VALUES (?,?,?)", (dev_id, since, crit_since))
            self.db.commit()

    def problem_times(self, dev_id: str) -> tuple[float | None, float | None]:
        """(when the problem started, when it turned critical), or Nones if there's no problem."""
        since, crit_since = self.problems.get(dev_id, (None, None))
        return since, crit_since

    def replace_source(self, source: str, devices: list[Device]) -> None:
        """A collector finished: store its devices and drop ones that vanished."""
        new_ids = {d.id for d in devices}
        for dev_id in [i for i, d in self.devices.items() if d.source == source and i not in new_ids]:
            del self.devices[dev_id]
        for dev in devices:
            self.upsert(dev)

    def source_failed(self, source: str, name: str, category: str, error: str) -> None:
        """A collector could not reach its target at all.

        When the collector only watches one thing with the same name (one Home
        Assistant, one NAS), that one card turns red with the reason, so the
        same thing never shows as two cards. Otherwise its devices go grey and
        one extra red card explains why.
        """
        own = [d for d in self.devices.values() if d.source == source and d.id != f"{source}:collector"]
        if len(own) == 1 and own[0].name == name:
            dev = own[0]
            dev.checks = [Check("Connection", Status.CRIT, error)]
            self.devices.pop(f"{source}:collector", None)
            self.upsert(dev)
            return
        for dev in list(self.devices.values()):
            if dev.source == source and dev.id != f"{source}:collector":
                dev.checks = [Check("Data", Status.UNKNOWN, f"Collector failed: {error}")]
                self.devices[dev.id] = dev
        self.upsert(
            Device(
                id=f"{source}:collector",
                name=name,
                category=category,
                source=source,
                checks=[Check("Connection", Status.CRIT, error)],
            )
        )

    def remove(self, dev_id: str) -> bool:
        dev = self.devices.pop(dev_id, None)
        if dev:
            self.db.execute("DELETE FROM reports WHERE id = ?", (dev_id,))
            self.problems.pop(dev_id, None)
            self.db.execute("DELETE FROM problems WHERE device_id = ?", (dev_id,))
            self.db.commit()
        return dev is not None

    # ---------------------------------------------------------------- 24-hour area bars
    SLOT = 1800  # half an hour

    def record_areas(self, worst: dict[str, int], now: float | None = None) -> None:
        """Note the worst colour in each area now. Each half hour keeps the worst it saw."""
        slot = int((now or time.time()) // self.SLOT)
        for area, rank in worst.items():
            self.db.execute(
                "INSERT INTO area_history VALUES (?,?,?) ON CONFLICT(area, slot) "
                "DO UPDATE SET worst = MAX(worst, excluded.worst)", (area, slot, rank))
        self.db.execute("DELETE FROM area_history WHERE slot < ?", (slot - 96,))
        self.db.commit()

    def area_history(self, areas: list[str], now: float | None = None, slots: int = 48) -> dict[str, list]:
        """For each area, the worst rank in each of the last `slots` half hours, oldest first (None = no data)."""
        last = int((now or time.time()) // self.SLOT)
        rows = self.db.execute("SELECT area, slot, worst FROM area_history WHERE slot > ?", (last - slots,)).fetchall()
        seen = {(area, slot): worst for area, slot, worst in rows}
        return {area: [seen.get((area, slot)) for slot in range(last - slots + 1, last + 1)] for area in areas}

    # ---------------------------------------------------------------- events
    def _log_event(self, device: Device, old: Status | None, new: Status) -> None:
        if old is None:
            # First sighting since start-up: skip if the last logged state is the same,
            # so a restart doesn't flood "Recent changes" with repeats.
            row = self.db.execute(
                "SELECT new_status FROM events WHERE device_id = ? ORDER BY ts DESC LIMIT 1", (device.id,)
            ).fetchone()
            if row and row[0] == new.label:
                return
        self.db.execute(
            "INSERT INTO events VALUES (?,?,?,?,?,?,?)",
            (
                time.time(),
                device.id,
                device.name,
                device.category,
                old.label if old is not None else "new",
                new.label,
                device.summary,
            ),
        )
        self.db.commit()

    def events(self, limit: int = 50) -> list[dict]:
        rows = self.db.execute(
            "SELECT ts, device_id, device_name, category, old_status, new_status, summary "
            "FROM events ORDER BY ts DESC LIMIT ?",
            (limit,),
        ).fetchall()
        keys = ["ts", "device_id", "device_name", "category", "old_status", "new_status", "summary"]
        return [dict(zip(keys, r)) for r in rows]

    def prune(self) -> None:
        cutoff = time.time() - self.retention_days * 86400
        self.db.execute("DELETE FROM events WHERE ts < ?", (cutoff,))
        self.db.commit()

    # ---------------------------------------------------------------- agent reports
    def save_report(self, dev_id: str, payload: dict, received: float) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO reports VALUES (?,?,?)",
            (dev_id, json.dumps(payload), received),
        )
        self.db.commit()

    def load_reports(self) -> list[tuple[str, dict, float]]:
        rows = self.db.execute("SELECT id, payload, received FROM reports").fetchall()
        return [(r[0], json.loads(r[1]), r[2]) for r in rows]
