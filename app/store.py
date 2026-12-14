"""
Keeps the current state of every device in memory, and writes two things to
a small SQLite database so they survive a restart:

  * events  - every time a device changes colour (shown on the Overview page)
  * reports - the last report from each agent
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
            """
        )
        self.retention_days = retention_days
        self.devices: dict[str, Device] = {}

    # ---------------------------------------------------------------- devices
    def upsert(self, device: Device) -> None:
        old = self.devices.get(device.id)
        self.devices[device.id] = device
        new_status = device.status
        old_status = old.status if old else None
        # Log a change, but don't log "nothing -> OK" on first sight (too noisy).
        if old_status != new_status and not (old_status is None and new_status == Status.OK):
            self._log_event(device, old_status, new_status)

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
            self.db.commit()
        return dev is not None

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
