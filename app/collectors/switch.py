"""
Switch collector: asks one switch about its ports, once a minute.

What it does:
    Asks the switch which ports are up, how fast they are, how much has gone
    through them, errors, and which are giving power. Every few minutes it also
    asks what's plugged in to each port. What it hears goes in the switch book
    (app/switches.py), which the Switches page and the Map are drawn from, and
    the switch itself becomes a device like any other.

    SNMP questions can get lost on a busy network, so one missed answer isn't a
    fault. After about two minutes of silence it is.

What uses it: app/main.py makes one for each switch in Settings.
What it needs: app/snmp.py, app/switch_ports.py and app/switches.py.
"""

from __future__ import annotations

import asyncio
import time

from ..models import Check, Device, Status
from ..snmp import NoAnswer, Snmp
from ..switch_ports import KIND, maker_number, read_about, read_now
from ..switches import SwitchBook
from ..thresholds import human_uptime, metric, started_at
from .base import Collector

ABOUT_EVERY = 300   # seconds between asking what's plugged in where: cables rarely move
PATIENCE = 130      # seconds of silence before it counts as down


class SwitchCollector(Collector):
    """Watches one switch."""

    kind = "switch"
    category = "network"

    def __init__(self, entry: dict, book: SwitchBook, cfg: dict, snmp: Snmp | None = None):
        """`entry` is the switch as it's kept in Settings: {"id", "host", "name", "snmp"}."""
        super().__init__({"name": entry["id"], "interval": 60}, cfg)
        self.entry, self.book = entry, book
        self.id = self.source                       # one collector, one device: they share an id
        self.name = entry.get("name") or entry["host"]
        self.snmp = snmp or Snmp()
        self.about_at, self.maker, self.last, self.heard = 0.0, 0, None, 0.0

    async def collect(self) -> list[Device]:
        """Ask, and return the switch as a device."""
        host, name = self.entry["host"], self.entry["snmp"]
        try:
            if time.time() - self.about_at >= ABOUT_EVERY:
                self.maker = maker_number((await self.snmp.get(host, name, KIND))[0])
                self.book.learn(self.id, await read_about(self.snmp, host, name))
                self.about_at = time.time()
            now = await read_now(self.snmp, host, name, self.book.ports(self.id), self.maker)
        except (NoAnswer, OSError, asyncio.TimeoutError):
            if self.last and time.time() - self.heard < PATIENCE:
                return [self.last]
            return [self._device([Check("Connection", Status.CRIT, "Not answering")], [])]
        self.heard = time.time()
        self.book.note(self.id, now, self.heard)
        self.last = self._device(*self._readings(now))
        self.last.info["Up for"] = human_uptime(now.up_for)
        self.last.booted = started_at(time.time(), now.up_for)
        self.last.info = {k: v for k, v in self.last.info.items() if v not in (None, "", "-")}
        return [self.last]

    def _readings(self, now) -> tuple[list[Check], list]:
        """The checks and gauges for this moment."""
        limits = self.cfg["thresholds"]
        checks, gauges = [Check("Connection", Status.OK, "Answering")], []
        for label, value, limit in (("CPU", now.cpu, limits["cpu_percent"]), ("Memory", now.memory, limits["mem_percent"])):
            if value is not None:
                gauge, check = metric(label, value, limit)
                gauges.append(gauge)
                checks.append(check)
        bad = self.book.ports_with_errors(self.id)
        in_use = f"{len(now.up)} of {len(self.book.ports(self.id))} in use"
        words = (f"Port {bad[0]} is" if len(bad) == 1 else "Ports " + ", ".join(bad[:-1][:5]) + f" and {bad[-1]} are") + " getting errors" if bad else in_use
        checks.append(Check("Ports", Status.WARN if bad else Status.OK, words))
        return checks, gauges

    def _device(self, checks: list[Check], gauges: list) -> Device:
        """The switch as a device, with what's known about it even when it isn't answering."""
        about = self.book.about(self.id)
        info = {"Make": about.get("make"), "Model": about.get("model"), "IP": self.entry["host"], "MAC": about.get("mac"),
                "Firmware": about.get("version"), "Serial number": about.get("serial")}
        return Device(id=self.id, name=self.entry.get("name") or about.get("name") or about.get("model") or self.entry["host"], category="network",
                      source=self.source, checks=checks, gauges=gauges, info={k: str(v) for k, v in info.items() if v}, last_seen=self.heard or time.time())

    async def close(self) -> None:
        """Let go of the network connection."""
        self.snmp.close()
