"""
The switch book: everything known about each switch and its ports.

What it does:
    Keeps what every switch says (app/collectors/switch.py asks them) in one
    place, so the pages can be drawn without waiting for a switch to answer:

      * what it is, and its ports;
      * which hardware address was last seen on which port, and when. A switch
        forgets a quiet device after five minutes. The book remembers for two
        weeks, because a printer that's asleep is still plugged in;
      * how fast each port is running now, worked out from two readings;
      * errors, counted by the hour. A steady trickle usually means a bad cable.

    It's all kept in Box Beacon's database, so it's still there after a restart
    and while a switch is down, which is exactly when it's needed.

What uses it: app/collectors/switch.py fills it in. app/joins.py and app/api_network.py read it.
What it needs: the database from app/store.py, and app/history.py for the traffic graphs.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import asdict

from .switch_ports import About, Now, Port, by_number

REMEMBER_DAYS = 14        # how long a device that has gone quiet is still thought to be on its port
ERRORS_A_DAY = 100        # fewer than this in a day is nothing to worry about
STILL_HAPPENING = 2       # hours: errors that stopped longer ago than this were probably a cable being moved
HOUR = 3600


def ports_id(switch_id: str) -> str:
    """The name the port graphs are kept under in the history, apart from the switch's own CPU and memory."""
    return f"{switch_id}/ports"


class SwitchBook:
    """What's known about every switch that can be asked."""

    def __init__(self, db: sqlite3.Connection, note_reading):
        """`note_reading(device id, label, unit, value, when)` puts one number in the history, for the graphs."""
        self.db, self.note_reading = db, note_reading
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS switch_about (switch TEXT PRIMARY KEY, about TEXT);
            CREATE TABLE IF NOT EXISTS switch_seen (switch TEXT, mac TEXT, port TEXT, at REAL, PRIMARY KEY (switch, mac));
            CREATE TABLE IF NOT EXISTS switch_errors (switch TEXT, port TEXT, hour INTEGER, count INTEGER, PRIMARY KEY (switch, port, hour));
            """
        )
        db.commit()
        self.known: dict[str, dict] = {}                    # switch id -> what it is, with its Ports
        for switch_id, saved in db.execute("SELECT switch, about FROM switch_about"):
            about = json.loads(saved)
            self.known[switch_id] = {**about, "ports": [Port(**port) for port in about["ports"]]}
        self.live: dict[str, dict] = {}                     # switch id -> {"at", "up_for", "ports": {number: what's happening}}
        self.counts: dict[str, tuple[float, Now]] = {}      # switch id -> the last reading, to compare the next one with

    # ------------------------------------------------------------------ going in
    def learn(self, switch_id: str, about: About, now: float | None = None) -> None:
        """Take in what a switch is and what it sees on each port."""
        now = now or time.time()
        entry = asdict(about)
        seen = entry.pop("seen")
        entry["own_macs"] = sorted(about.own_macs)
        entry["mac"] = min(about.own_macs, default="")
        self.db.execute("INSERT OR REPLACE INTO switch_about VALUES (?,?)", (switch_id, json.dumps(entry)))
        self.db.executemany("INSERT OR REPLACE INTO switch_seen VALUES (?,?,?,?)", [(switch_id, mac, port, now) for mac, port in seen.items()])
        self.db.execute("DELETE FROM switch_seen WHERE at < ?", (now - REMEMBER_DAYS * 86400,))
        self.db.execute("DELETE FROM switch_errors WHERE hour < ?", (int(now // HOUR) - 24 * 8,))
        self.db.commit()
        self.known[switch_id] = {**entry, "ports": about.ports}

    def note(self, switch_id: str, now: Now, at: float) -> None:
        """Take in one reading of the ports: work out speeds and new errors from the one before."""
        before_at, before = self.counts.get(switch_id, (0.0, None))
        gap = at - before_at
        ports = {}
        for port in self.ports(switch_id):
            index, is_up = port.index, port.index in now.up
            live = {"up": is_up, "speed": now.speed.get(index, 0) if is_up else 0, "power": index in now.power,
                    "since": at - now.since[index] if index in now.since else None, "down": None, "back": None}
            if before and 10 <= gap <= 600:
                # From the switch's side: what went out of the port came down to the device, and what came in went up from it.
                live["down"] = self._rate(before.went_out.get(index), now.went_out.get(index), gap)
                live["back"] = self._rate(before.came_in.get(index), now.came_in.get(index), gap)
                fresh = now.errors.get(index, 0) - before.errors.get(index, now.errors.get(index, 0))
                if fresh > 0:
                    self.db.execute("INSERT INTO switch_errors VALUES (?,?,?,?) ON CONFLICT DO UPDATE SET count = count + excluded.count",
                                    (switch_id, port.number, int(at // HOUR), fresh))
                if is_up:
                    for label, value in (("down", live["down"]), ("up", live["back"])):
                        if value is not None:
                            self.note_reading(ports_id(switch_id), f"{port.number} {label}", "Mb/s", value, at)
            ports[port.number] = live
        self.db.commit()
        self.counts[switch_id] = (at, now)
        self.live[switch_id] = {"at": at, "up_for": now.up_for, "ports": ports}

    @staticmethod
    def _rate(before: int | None, after: int | None, gap: float) -> float | None:
        """Megabits a second between two counts of bytes. None if the count started again in between."""
        if before is None or after is None or after < before:
            return None
        return round((after - before) * 8 / gap / 1e6, 2)

    def forget(self, switch_id: str) -> None:
        """A switch has been removed."""
        for table in ("switch_about", "switch_seen", "switch_errors"):
            self.db.execute(f"DELETE FROM {table} WHERE switch = ?", (switch_id,))
        self.db.commit()
        for kept in (self.known, self.live, self.counts):
            kept.pop(switch_id, None)

    # ------------------------------------------------------------------ coming out
    def about(self, switch_id: str) -> dict:
        """What it is: make, model, version and so on. Empty before it has first answered."""
        return self.known.get(switch_id, {})

    def ports(self, switch_id: str) -> list[Port]:
        """Its ports, in the order they are on the front."""
        return self.about(switch_id).get("ports", [])

    def seen_with_times(self, switch_id: str) -> dict[str, tuple[str, float]]:
        """A hardware address -> the port it was last seen on, and when."""
        return {mac: (port, at) for mac, port, at in self.db.execute("SELECT mac, port, at FROM switch_seen WHERE switch = ?", (switch_id,))}

    def errors(self, switch_id: str, now: float | None = None, hours: int = 24) -> dict[str, int]:
        """Errors on each port in the last day (or as many hours as asked)."""
        first = int((now or time.time()) // HOUR) - hours + 1
        return dict(self.db.execute("SELECT port, SUM(count) FROM switch_errors WHERE switch = ? AND hour >= ? GROUP BY port", (switch_id, first)))

    def ports_with_errors(self, switch_id: str, now: float | None = None) -> list[str]:
        """The ports getting enough errors, recently enough, to need a look."""
        lately = self.errors(switch_id, now, STILL_HAPPENING)
        return sorted((port for port, count in self.errors(switch_id, now).items() if count >= ERRORS_A_DAY and lately.get(port)), key=by_number)

    def port_rows(self, switch_id: str, now: float | None = None) -> list[dict]:
        """Every port as the page needs it: what it is, and what's happening on it."""
        live, errors = self.live.get(switch_id, {}).get("ports", {}), self.errors(switch_id, now)
        bad = set(self.ports_with_errors(switch_id, now))
        nothing = {"up": False, "speed": 0, "power": False, "since": None, "down": None, "back": None}
        return [{"number": p.number, "unit": p.unit, "note": p.note, "fibre": p.fibre, "vlan": p.vlan, "tagged": p.tagged, "called": p.name,
                 "errors": errors.get(p.number, 0), "bad": p.number in bad, **live.get(p.number, nothing)} for p in self.ports(switch_id)]
