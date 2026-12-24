"""
A collector *pulls* data from something on your network (the UniFi controller,
Home Assistant, a QNAP...) every `interval` seconds and returns Devices.

To add a new kind of collector:
  1. make a new file in this folder with a class that inherits Collector
  2. implement `async def collect(self) -> list[Device]`
  3. register it in collectors/__init__.py

friendly_error() turns what a library says went wrong into words for a card.

What uses it: the collectors in this folder, and app/main.py, which runs them.
What it needs: app/models.py.
"""

from __future__ import annotations

import asyncio
import re
import ssl

from ..models import Device


def slug(text: str) -> str:
    """Text made safe for an id: "Main NAS" -> "main-nas"."""
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "x"


def friendly_error(exc: Exception) -> str:
    """What went wrong, in words that fit on a card."""
    text, name = str(exc) or exc.__class__.__name__, exc.__class__.__name__
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or "Timeout" in name:
        return "No answer in time"
    if isinstance(exc, ssl.SSLError) or "SSLError" in name or "CERTIFICATE_VERIFY_FAILED" in text or "[SSL" in text:
        return "TLS certificate problem - try verify_ssl: false"
    if "Name or service not known" in text or "getaddrinfo" in text or "nodename nor servname" in text or "name resolution" in text:
        return "Host name not found"
    if "refused" in text:
        return "Connection refused - is the host/port right?"
    if "ConnectError" in name or "ConnectionError" in name or isinstance(exc, OSError):
        return "Can't connect - host down or wrong address"
    if "RemoteProtocolError" in name or "ReadError" in name:
        return "It answered, then hung up"
    if "HTTPStatusError" in name and getattr(exc, "response", None) is not None:
        return f"HTTP {exc.response.status_code} from {exc.request.url.path}"
    return text[:200]


class Collector:
    kind = "base"          # short name, e.g. "unifi"
    category = "network"   # which list a failure is shown in
    default_interval = 60

    def __init__(self, conf: dict, cfg: dict):
        self.conf = conf
        self.cfg = cfg  # whole config, for thresholds
        self.name = conf.get("name") or self.kind
        self.interval = max(10, int(conf.get("interval", self.default_interval)))
        self.source = f"{self.kind}:{slug(self.name)}"
        # Everything it knows is on the network, even things that aren't watched: [{"ip", "mac", "name", "behind", "port"}],
        # where "behind" is the id of the switch or access point it's connected to. Only UniFi knows this so far.
        self.neighbours: list[dict] = []
        # The networks it looks after: [{"network": "192.168.2.1/24", "name": "Cameras"}]. Again, only UniFi knows this so far.
        self.networks: list[dict] = []
        # The ports of any switches it looks after: {device id: [{"number", "up", "speed", "power", "fibre", "note"}]}.
        self.fronts: dict[str, list[dict]] = {}

    def dev_id(self, *parts: str) -> str:
        return ":".join([self.source, *[slug(p) for p in parts]])

    async def collect(self) -> list[Device]:  # pragma: no cover - interface
        raise NotImplementedError

    async def close(self) -> None:
        pass
