"""
Keeps the current state of every device in memory, and writes these to a
small SQLite database so they survive a restart:

  * events       - every time a device changes colour (shown on the Overview page)
  * reports      - the last report from each agent
  * problems     - when each current problem started, so it can turn red,
                   then purple, the longer it lasts (see app/timing.py)
  * offline      - when each PC, laptop, phone or tablet that is off went off
  * area_history - the worst colour in each area for every half hour, for the
                   24-hour bars on the Overview page
  * device_history - the same for each device, for the bars in the lists

Every reading for the graphs is kept separately, by app/history.py.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import replace
from pathlib import Path

from .models import Check, Device, Status
from .timing import is_down

JUST_WOKEN = "woken"  # the word for a device that has started being watched again, until its first reading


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
            CREATE TABLE IF NOT EXISTS offline (
                device_id TEXT PRIMARY KEY, since REAL
            );
            CREATE TABLE IF NOT EXISTS area_history (
                area TEXT, slot INTEGER, worst INTEGER, PRIMARY KEY (area, slot)
            );
            CREATE TABLE IF NOT EXISTS device_history (
                device TEXT, slot INTEGER, worst INTEGER, PRIMARY KEY (device, slot)
            ) WITHOUT ROWID;
            """
        )
        self.retention_days = retention_days
        self.devices: dict[str, Device] = {}
        # device id -> [when the problem started, when it turned critical (or None)]
        self.problems: dict[str, list] = {
            row[0]: [row[1], row[2]] for row in self.db.execute("SELECT device_id, since, crit_since FROM problems")
        }
        # device id -> when it went offline (only things people switch off; anything else is a problem)
        self.offline: dict[str, float] = dict(self.db.execute("SELECT device_id, since FROM offline"))
        # device id -> the word last used for it ("ok", "crit", "offline"...), to notice changes
        self.states: dict[str, str] = {}
        # Says whether a device is one people switch off. app/main.py sets this, because
        # it depends on the types chosen in Settings.
        self.may_be_off = lambda device: False
        # Says whether the licence covers a device (app/allowance.py). app/main.py sets this too.
        self.covers = lambda device: True
        # Called with every device as its readings arrive. app/main.py points this at the history.
        self.on_reading = lambda device: None
        # Checks that come from somewhere other than the device itself, such as a disk that's filling up (app/forecast.py).
        self.more_checks = lambda device: []
        self.unsaved: dict[str, tuple[dict, float]] = {}  # agent reports not written to the file yet

    # ---------------------------------------------------------------- devices
    def state_of(self, device: Device) -> str:
        """One word for how a device is: "offline" for a PC or phone that's off, else its worst check."""
        return "offline" if is_down(device) and self.may_be_off(device) else device.status.label

    def upsert(self, device: Device) -> None:
        """Store a device's latest reading, and note any change of state."""
        if not self.covers(device):
            self._rest(device)
            return
        device.resting = False
        old = self.devices.get(device.id)
        # Use the remembered word, not the old device: a collector may have changed that same device in place.
        old_state = self.states.get(device.id) or (self.state_of(old) if old and not old.resting else None)
        if old_state == JUST_WOKEN:  # like seeing it for the first time
            old_state = None
        more = self.more_checks(device)
        device.checks = [check for check in device.checks if check.name not in {one.name for one in more}] + more
        new_state = self.state_of(device)
        self.devices[device.id] = device
        self.states[device.id] = new_state
        # Log a change, but don't log "nothing -> OK" on first sight (too noisy).
        if old_state != new_state and not (old_state is None and new_state == "ok"):
            self._log_event(device, old_state, new_state)
        self._track_offline(device, new_state == "offline")
        if new_state != "offline":  # its last known problems wait, unchanged, until it's back
            self._track_problem(device.id, device.status)
        self.on_reading(device)

    def _rest(self, device: Device) -> None:
        """Keep a device the licence doesn't cover in the lists, by name and place, but nothing about how it is.

        What was known about it before, such as when a problem started, is out of date from now on.
        """
        self.devices[device.id] = replace(device, resting=True, checks=[], gauges=[], notes=[], extra={}, updates=None, booted=None)
        self.states.pop(device.id, None)
        self._track_offline(device, False)
        self._track_problem(device.id, Status.OK)

    def look_again(self) -> None:
        """What's covered has changed: rest what isn't any more, and wake what is now. A device that wakes waits for its next reading."""
        for device in list(self.devices.values()):
            if not self.covers(device):
                self._rest(device)
            elif device.resting:
                self.devices[device.id] = replace(device, resting=False, checks=[Check("Data", Status.UNKNOWN, "Waiting for its first reading")])
                self.states[device.id] = JUST_WOKEN

    def _track_offline(self, device: Device, is_off: bool, now: float | None = None) -> None:
        """Remember when a device went offline; forget it once it's back.

        The last time it was heard from is used, not when Box Beacon noticed, so
        "Offline for" is right for agents, which are only missed after a few minutes.
        """
        if is_off and device.id not in self.offline:
            self.offline[device.id] = min(now or time.time(), device.last_seen)
            self.db.execute("INSERT OR REPLACE INTO offline VALUES (?,?)", (device.id, self.offline[device.id]))
            self.db.commit()
        elif not is_off and self.offline.pop(device.id, None) is not None:
            self.db.execute("DELETE FROM offline WHERE device_id = ?", (device.id,))
            self.db.commit()

    def offline_since(self, dev_id: str) -> float | None:
        """When a PC, laptop, phone or tablet went offline, or None if it isn't."""
        return self.offline.get(dev_id)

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
            self.states.pop(dev_id, None)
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
            self.states.pop(f"{source}:collector", None)
            self.upsert(dev)
            return
        for dev in list(self.devices.values()):
            if dev.source == source and dev.id != f"{source}:collector" and not dev.resting:
                dev.checks = [Check("Data", Status.UNKNOWN, f"Collector failed: {error}")]
                self.devices[dev.id] = dev
                self.states[dev.id] = "unknown"  # so "Recent changes" shows it coming back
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
            self.states.pop(dev_id, None)
            self.offline.pop(dev_id, None)
            self.unsaved.pop(dev_id, None)
            self.db.execute("DELETE FROM offline WHERE device_id = ?", (dev_id,))
            self.db.execute("DELETE FROM reports WHERE id = ?", (dev_id,))
            self.problems.pop(dev_id, None)
            self.db.execute("DELETE FROM problems WHERE device_id = ?", (dev_id,))
            self.db.execute("DELETE FROM device_history WHERE device = ?", (dev_id,))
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

    def record_devices(self, stages: dict[str, int], now: float | None = None) -> None:
        """Note how each device is now, for its own 24-hour bar. Offline (-1) only counts if nothing else was seen."""
        slot = int((now or time.time()) // self.SLOT)
        self.db.executemany(
            "INSERT INTO device_history VALUES (?,?,?) ON CONFLICT(device, slot) "
            "DO UPDATE SET worst = MAX(worst, excluded.worst)", [(device, slot, rank) for device, rank in stages.items()])
        self.db.execute("DELETE FROM device_history WHERE slot < ?", (slot - 96,))
        self.db.commit()

    def device_history(self, now: float | None = None, slots: int = 48) -> dict[str, list]:
        """Each device's worst rank in each of the last `slots` half hours, oldest first (None = no data)."""
        last = int((now or time.time()) // self.SLOT)
        out: dict[str, list] = {}
        for device, slot, worst in self.db.execute("SELECT device, slot, worst FROM device_history WHERE slot > ?", (last - slots,)):
            if slot <= last:
                out.setdefault(device, [None] * slots)[slot - last + slots - 1] = worst
        return out

    # ---------------------------------------------------------------- events
    def _log_event(self, device: Device, old: str | None, new: str) -> None:
        """Add a line to "Recent changes": this device went from one state to another."""
        if old is None:
            # First sighting since start-up: skip if the last logged state is the same,
            # so a restart doesn't flood "Recent changes" with repeats.
            row = self.db.execute(
                "SELECT new_status FROM events WHERE device_id = ? ORDER BY ts DESC LIMIT 1", (device.id,)
            ).fetchone()
            if row and row[0] == new:
                return
        self.db.execute(
            "INSERT INTO events VALUES (?,?,?,?,?,?,?)",
            (
                time.time(),
                device.id,
                device.name,
                device.category,
                old or "new",
                new,
                device.summary,
            ),
        )
        self.db.commit()

    def events(self, limit: int = 50, device_id: str = "") -> list[dict]:
        """The latest changes, newest first: for everything, or for one device."""
        return self._read_events("? = '' OR device_id = ? ORDER BY ts DESC LIMIT ?", (device_id, device_id, limit))

    def events_between(self, start: float, end: float) -> list[dict]:
        """Everything that changed between two times, oldest first."""
        return self._read_events("ts BETWEEN ? AND ? ORDER BY ts LIMIT 500", (start, end))

    def event(self, event_id: int) -> dict | None:
        """One change, by its number. None if it's too old to have been kept."""
        return next(iter(self._read_events("rowid = ?", (event_id,))), None)

    def _read_events(self, which: str, values: tuple) -> list[dict]:
        """Lines from the list of changes. `which` is only ever text from this file."""
        keys = ("id", "ts", "device_id", "device_name", "category", "old_status", "new_status", "summary")
        return [dict(zip(keys, row)) for row in self.db.execute(f"SELECT rowid, {', '.join(keys[1:])} FROM events WHERE {which}", values)]

    def prune(self) -> None:
        cutoff = time.time() - self.retention_days * 86400
        self.db.execute("DELETE FROM events WHERE ts < ?", (cutoff,))
        self.db.commit()

    # ---------------------------------------------------------------- agent reports
    def save_report(self, dev_id: str, payload: dict, received: float) -> None:
        """Keep an agent's latest report. It's written with everyone else's by write_reports(), to spare the SD card."""
        self.unsaved[dev_id] = (payload, received)

    def write_reports(self) -> None:
        """Write the reports that have come in since last time, all in one go. If it fails, they wait for the next go."""
        if self.unsaved:
            self.db.executemany("INSERT OR REPLACE INTO reports VALUES (?,?,?)",
                                [(dev_id, json.dumps(payload), received) for dev_id, (payload, received) in self.unsaved.items()])
            self.db.commit()
            self.unsaved = {}

    def load_reports(self) -> list[tuple[str, dict, float]]:
        """Every agent's last report, for after a restart: (device id, report, when it came)."""
        rows = self.db.execute("SELECT id, payload, received FROM reports").fetchall()
        return [(r[0], json.loads(r[1]), r[2]) for r in rows]
