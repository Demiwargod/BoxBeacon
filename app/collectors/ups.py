"""
Watches battery backups (UPS), and knows for certain when the mains goes off.

What it does:
    Asks each UPS how full its battery is, how long that would last, how much
    is plugged into it, and whether it's running on its battery. There are two
    ways to ask:

      * NUT, "Network UPS Tools". A UPS plugged into a NAS, a Pi or a Linux
        machine by USB is usually shared this way. QNAP and Synology have it
        built in: it's a tick box called something like "network UPS".
      * SNMP, for a UPS with a network card of its own.

    look_for_one() tries both at an address, so nobody has to know which.

What uses it: app/main.py, for the ones in Settings, and to find new ones.
What it needs: app/snmp.py. NUT is a few lines of plain text over the network.
"""

from __future__ import annotations

import asyncio
import re

from ..models import Check, Device, Gauge, Status
from ..snmp import NoAnswer, Snmp, words
from ..thresholds import metric, number
from .base import Collector, friendly_error

NUT_PORT = 3493
PATIENCE = 4
MOST_LINES = 400
# The same questions for every make that follows the standard (RFC 1628). Each ends in .0
MIB = "1.3.6.1.2.1.33.1"
ASKED = {"make": f"{MIB}.1.1.0", "model": f"{MIB}.1.2.0", "health": f"{MIB}.2.1.0", "minutes": f"{MIB}.2.3.0", "charge": f"{MIB}.2.4.0", "source": f"{MIB}.4.1.0",
         "load": f"{MIB}.4.4.1.5.1"}
ON_BATTERY, BATTERY_LOW = 5, 3  # what "source" and "health" say then
LOAD_LIMITS, LOW_CHARGE = (80, 95), 50


class NutRefused(Exception):
    """The machine sharing the UPS answered, but said no."""


async def ask_nut(host: str, command: str, port: int = NUT_PORT) -> list[str]:
    """Ask a NUT server something, and give back its lines without the BEGIN and END."""
    async def ask() -> list[str]:
        """The whole conversation, so one time limit covers it."""
        reader, writer = await asyncio.open_connection(host, port)
        try:
            writer.write(f"{command}\n".encode())
            await writer.drain()
            lines: list[str] = []
            while len(lines) < MOST_LINES:
                line = (await reader.readline()).decode(errors="replace").strip()
                if line.startswith("ERR"):
                    raise NutRefused(line)
                if not line or line.startswith("END "):
                    break
                if not line.startswith("BEGIN "):
                    lines.append(line)
            return lines
        finally:
            writer.close()
    return await asyncio.wait_for(ask(), PATIENCE)


async def read_nut(host: str, name: str, port: int = NUT_PORT) -> dict:
    """Everything a NUT server says about one UPS, tidied up."""
    said = dict(re.findall(r'^VAR \S+ (\S+) "(.*)"$', "\n".join(await ask_nut(host, f"LIST VAR {name}", port)), re.M))
    status, runtime = said.get("ups.status", "").split(), number(said.get("battery.runtime"))
    return {"make": said.get("ups.mfr") or said.get("device.mfr") or "", "model": said.get("ups.model") or said.get("device.model") or "",
            "charge": number(said.get("battery.charge")), "minutes": None if runtime is None else runtime / 60, "load": number(said.get("ups.load")),
            "on_battery": "OB" in status, "low": "LB" in status, "replace": "RB" in status, "charging": "CHRG" in status, "known": bool(status)}


async def read_snmp(snmp: Snmp, host: str, name: str) -> dict | None:
    """The same from a UPS with its own network card, or None if it isn't one."""
    said = dict(zip(ASKED, await snmp.get(host, name, *ASKED.values())))
    if said["source"] is None and said["charge"] is None:
        return None
    return {"make": words(said["make"]), "model": words(said["model"]), "charge": number(said["charge"]), "minutes": number(said["minutes"]), "load": number(said["load"]),
            "on_battery": said["source"] == ON_BATTERY, "low": isinstance(said["health"], int) and said["health"] >= BATTERY_LOW, "replace": False, "charging": False, "known": True}


async def look_for_one(host: str, snmp: Snmp | None = None, names: list[str] = (), port: int = NUT_PORT) -> list[dict]:
    """Every UPS that can be asked at an address: [{"how": "nut", "host", "ups", "name"}]. `names` are the SNMP names to try."""
    try:
        shared = re.findall(r'^UPS (\S+) "(.*)"$', "\n".join(await ask_nut(host, "LIST UPS", port)), re.M)
    except (OSError, asyncio.TimeoutError, NutRefused, ValueError):
        shared = []
    if shared:
        return [{"how": "nut", "host": host, "ups": ups, "name": "" if about in ("", "Description unavailable") else about[:60]} for ups, about in shared[:5]]
    for name in names if snmp else ():
        try:
            if await read_snmp(snmp, host, name):
                return [{"how": "snmp", "host": host, "ups": name, "name": ""}]
        except (NoAnswer, OSError, asyncio.TimeoutError):
            continue
    return []


def card(device: Device, said: dict) -> Device:
    """Fill in a UPS's card from what it said."""
    minutes, charge = said["minutes"], said["charge"]
    left = "" if minutes is None else f", about {round(minutes)} min left"
    if said["on_battery"]:
        device.checks.append(Check("Mains", Status.CRIT if said["low"] or (minutes is not None and minutes < 5) else Status.WARN, f"Off. Running on its battery{left}"))
    elif said["known"]:
        device.checks.append(Check("Mains", Status.OK, "On"))
    if charge is not None:
        low = charge < LOW_CHARGE and not said["on_battery"] and not said["charging"]
        device.gauges.append(Gauge("Battery", charge, status=Status.WARN if low else Status.OK))
        device.checks.append(Check("Battery", Status.WARN if low else Status.OK, f"{charge:.0f}%" + (", and not charging" if low else ", charging" if said["charging"] else "")))
    if said["replace"]:
        device.checks.append(Check("Battery health", Status.WARN, "It's worn out. Fit a new one, or it won't last through a power cut"))
    gauge, check = metric("Load", said["load"], LOAD_LIMITS)
    if gauge:
        device.gauges.append(gauge)
        device.checks.append(check)
    if minutes is not None:
        device.gauges.append(Gauge("Would last", round(minutes, 1), " min", max(60.0, minutes)))
    device.info.update({name: value for name, value in (("Make", said["make"]), ("Model", said["model"])) if value})
    device.extra["on_battery"] = said["on_battery"]
    return device


class UpsCollector(Collector):
    """Every UPS in Settings, as one collector."""

    kind = "ups"
    category = "service"

    def __init__(self, entries: list[dict], cfg: dict, snmp: Snmp | None = None, port: int = NUT_PORT):
        """`entries` are the ones kept in Settings. Tests point it at pretend ones."""
        super().__init__({"name": "power", "interval": 30}, cfg)
        self.entries, self.snmp, self.port = entries, snmp or Snmp(), port

    async def close(self) -> None:
        """Let go of the network."""
        self.snmp.close()

    async def collect(self) -> list[Device]:
        """Ask them all at once."""
        return list(await asyncio.gather(*map(self._one, self.entries)))

    async def _one(self, entry: dict) -> Device:
        """One UPS's card, or why it couldn't be asked."""
        device = Device(id=f"ups:{entry['id']}", name=entry["name"], category=self.category, source=self.source, info={"IP": entry["host"]}, removable=True)
        try:
            said = await (read_nut(entry["host"], entry["ups"], self.port) if entry["how"] == "nut" else read_snmp(self.snmp, entry["host"], entry["ups"]))
        except NutRefused as why:
            reason = "The machine it's plugged into won't share it. Allow Box Beacon's address there" if "ACCESS" in str(why) else f"It said {str(why)[:80]}"
            device.checks.append(Check("Connection", Status.WARN, reason))
            return device
        except Exception as problem:  # NoAnswer, a machine that's off, or something odd in the middle: one mustn't stop the others
            device.checks.append(Check("Connection", Status.CRIT, "No answer" if isinstance(problem, NoAnswer) else friendly_error(problem)))
            return device
        device.checks.append(Check("Connection", Status.OK, "Answering"))
        return card(device, said) if said else device
