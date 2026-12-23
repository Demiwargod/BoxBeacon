"""
Watches the switches that can't be asked anything: the ones added by hand.

What it does:
    A simple switch has no way to say how it is, but there are signs. If it has
    a web page, does its address answer? If it's plugged into a switch that can
    be asked, is that port alive? If not, are the things behind it all right?
    app/network.py knows where each one is; this asks the questions.

What uses it: app/main.py, when there's at least one such switch in Settings.
What it needs: app/network.py, and app/scan.py for knocking on an address.
"""

from __future__ import annotations

import asyncio

from ..models import Device
from ..network import Network, told_id
from ..scan import knock
from .base import Collector


class ToldCollector(Collector):
    """All the switches added by hand, as one collector."""

    kind = "told"
    category = "network"

    def __init__(self, entries: list[dict], network: Network, cfg: dict, knocker=knock):
        """`entries` are the switches as they're kept in Settings."""
        super().__init__({"name": "switches", "interval": 30}, cfg)
        self.entries, self.network, self.knocker = entries, network, knocker

    async def collect(self) -> list[Device]:
        """See which of those with an address answer, then describe them all."""
        with_address = [e for e in self.entries if e["host"]]
        answers = await asyncio.gather(*(self.knocker(e["host"]) for e in with_address))
        return self.network.told_devices({told_id(e): answer is not None for e, answer in zip(with_address, answers)})
