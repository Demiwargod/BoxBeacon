"""
Watches the internet connection, and shows it as a device like any other.

What it does:
    Takes a look every half minute through app/internet.py, which keeps the
    record, and makes a card from it: is it there, how quickly does it answer,
    and how fast was it when it was last tested. So a dropout gets an issue, an
    alert, a graph and a place on the wall screen without any code of its own.

What uses it: app/main.py, unless it's switched off on the Internet page.
What it needs: app/internet.py.
"""

from __future__ import annotations

from ..internet import InternetRecord
from ..models import Check, Device, Status
from ..thresholds import metric
from .base import Collector

CONNECTION = "connection:internet"  # its id. The Map finds the internet by the end of it


class InternetCollector(Collector):
    """The internet connection."""

    kind = "connection"

    def __init__(self, record: InternetRecord, cfg: dict):
        """`record` is the one the page shows."""
        super().__init__({"name": "connection", "interval": 30}, cfg)
        self.record = record

    async def collect(self) -> list[Device]:
        """One look. Nothing is shown on a network that has never reached the internet: it may not be meant to."""
        up = await self.record.look()
        if up is None:
            return []
        unifi = self.record.told_by_unifi
        device = Device(id=CONNECTION, name="Internet", category="network", source=self.source)
        if up:
            device.checks.append(Check("Connection", Status.OK, "Answering"))
            gauge, check = metric("Response", self.record.response, self.cfg["thresholds"]["latency_ms"], " ms", 500)
            device.gauges.append(gauge)
            device.checks.append(check)
        else:
            device.checks.append(Check("Connection", Status.CRIT, "Nothing outside answers"))
        if test := self.record.last_test():
            device.info["Speed"] = f"{test['down']:.0f} Mb/s down, {test['up']:.0f} up"
        settings = self.record.get_settings()
        for name, value in (("Provider", settings["provider"] or unifi.get("ISP")), ("Address outside", unifi.get("WAN IP"))):
            if value:
                device.info[name] = value
        return [device]
