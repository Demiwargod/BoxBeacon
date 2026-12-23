"""
A collector *pulls* data from something on your network (the UniFi controller,
Home Assistant, a QNAP...) every `interval` seconds and returns Devices.

To add a new kind of collector:
  1. make a new file in this folder with a class that inherits Collector
  2. implement `async def collect(self) -> list[Device]`
  3. register it in collectors/__init__.py
"""

from __future__ import annotations

import re

from ..models import Device


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "x"


class Collector:
    kind = "base"          # short name, e.g. "unifi"
    category = "network"   # which tab a failure tile lands on
    default_interval = 60

    def __init__(self, conf: dict, cfg: dict):
        self.conf = conf
        self.cfg = cfg  # whole config, for thresholds
        self.name = conf.get("name") or self.kind
        self.interval = max(10, int(conf.get("interval", self.default_interval)))
        self.source = f"{self.kind}:{slug(self.name)}"
        # Everything it knows is on the network, even things that aren't watched: [{"ip", "mac", "name", "behind"}],
        # where "behind" is the id of the switch or access point it's connected to. Only UniFi knows this so far.
        self.neighbours: list[dict] = []

    def dev_id(self, *parts: str) -> str:
        return ":".join([self.source, *[slug(p) for p in parts]])

    async def collect(self) -> list[Device]:  # pragma: no cover - interface
        raise NotImplementedError

    async def close(self) -> None:
        pass
