"""
Things watched with nothing installed on them, added from the dashboard.

What it does:
    Runs the simple checks added on the New devices screen (does it answer, is
    a port open, does its page load) and, for each website on the Certificates
    screen, checks it loads and says how long its certificate has left. So a
    website that goes down is noticed within a couple of minutes, even though
    its certificate is only read four times a day.

What uses it: app/main.py, with what's saved in Settings.
What it needs: collectors/ping.py, which does the checking.
"""

from __future__ import annotations

from ..models import Check, Device, Status
from .base import slug
from .ping import PingCollector

LEVELS = {"ok": Status.OK, "warn": Status.WARN, "crit": Status.CRIT, "unknown": Status.UNKNOWN}


def device_id_of(ident: str) -> str:
    """The device id of something added from the dashboard, from the id it's saved under."""
    return f"watched:added:{slug(ident)}"


class WatchedCollector(PingCollector):
    """The simple checks and websites from Settings, as one collector."""

    kind = "watched"

    def __init__(self, checks: list[dict], sites: list[dict], certificate, cfg: dict):
        """`certificate(where)` gives (level, words) for a website, from app/certs.py."""
        pages = [{"id": s["id"], "name": s["name"], "url": f"https://{s['host']}" + (f":{s['port']}" if s["port"] != 443 else ""),
                  "any_answer": True, "where": f"{s['host']}:{s['port']}"} for s in sites]
        super().__init__({"name": "added", "targets": [*checks, *pages]}, cfg)
        self.certificate = certificate

    async def _check(self, target: dict) -> Device:
        """One check, with the certificate's verdict added for a website."""
        device = await super()._check(target)
        if target.get("where"):
            level, words = self.certificate(target["where"])
            device.checks.append(Check("Certificate", LEVELS[level], words))
        # Anything added from New devices can be stopped from its own page; websites are removed on the Certificates screen.
        device.removable = not target.get("where")
        return device
