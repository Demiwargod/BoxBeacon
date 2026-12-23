"""
Home Assistant collector.

Needs a long-lived access token from an *admin* user
(your profile -> Security -> Long-lived access tokens). Admin is needed to
read the error log.

Checks:
  * API reachable + version
  * errors in the HA log in the last N minutes
  * entities that are 'unavailable' (dead devices / integrations)
  * pending updates (Core, OS, add-ons, HACS... anything exposed as update.*)

Where the log is depends on the kind of install. Home Assistant in a container
writes a file, given at /api/error_log. Since version 2025.11, Home Assistant OS
and Supervised no longer do: their Supervisor has the log instead.

What uses it: app/collectors/__init__.py and app/main.py.
What it needs: httpx.
"""

from __future__ import annotations

import fnmatch
import re
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from ..models import Check, Device, Status
from ..thresholds import level
from .base import Collector

# 2026-12-11 20:01:02.123 ERROR (MainThread) [homeassistant.components.x] Message
LOG_LINE = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})(?:\.\d+)? (ERROR|CRITICAL|WARNING) \(([^)]*)\) \[([^\]]+)\] (.*)$"
)
LOGS = ("/api/error_log", "/api/hassio/core/logs?lines=2000&no_colors")
COLOURS = re.compile(r"\x1b\[[0-9;]*m")  # what makes errors red in a terminal


def unavailable_summary(entities: list[dict]) -> str:
    """Say how many entities are unavailable and of which types, biggest first.

    For example "420 unavailable: 180 sensor, 120 switch, 60 light and 3 more types".
    The type is the part of the entity id before the dot (sensor.office -> sensor),
    which shows at a glance where most of them come from.
    """
    if not entities:
        return "0 unavailable"
    types = Counter(e["entity_id"].split(".", 1)[0] for e in entities)
    top = ", ".join(f"{count} {kind}" for kind, count in types.most_common(3))
    more = len(types) - 3
    return f"{len(entities)} unavailable: {top}" + (f" and {more} more type{'s' if more > 1 else ''}" if more > 0 else "")


class HomeAssistantCollector(Collector):
    kind = "homeassistant"
    category = "homeassistant"

    def __init__(self, conf: dict, cfg: dict):
        super().__init__(conf, cfg)
        self.url = conf["url"].rstrip("/")
        self.client = httpx.AsyncClient(
            verify=bool(conf.get("verify_ssl", True)),
            timeout=20,
            headers={"Authorization": f"Bearer {conf.get('token', '')}"},
        )
        self.window = int(conf.get("error_window_minutes", 60))
        self.error_limits = conf.get("errors", [1, 10])
        self.unavailable_limits = conf.get("unavailable", [5, 20])
        self.ignore = conf.get("ignore_entities", [])
        self.warn_on_updates = conf.get("warn_on_updates", True)

    async def close(self) -> None:
        """Close the connection to Home Assistant."""
        await self.client.aclose()

    async def _get(self, path: str):
        """Ask Home Assistant for something it always has."""
        resp = await self.client.get(f"{self.url}{path}")
        if resp.status_code == 401:
            raise RuntimeError("token rejected (401) - make a new long-lived token and save it in Settings")
        resp.raise_for_status()
        return resp

    async def _read_log(self) -> tuple[str | None, str]:
        """Home Assistant's log, from whichever place this install keeps it. Or None, and why not."""
        for path in LOGS:
            resp = await self.client.get(f"{self.url}{path}")
            if resp.status_code == 200:
                return COLOURS.sub("", resp.text), ""
            if resp.status_code in (401, 403):  # the token was good enough for everything else
                return None, "Only an administrator's token can read the log"
        return None, ""

    def _ignored(self, entity_id: str) -> bool:
        """True for an entity that Settings says to leave out."""
        return any(fnmatch.fnmatch(entity_id, pattern) for pattern in self.ignore)

    async def collect(self) -> list[Device]:
        config = (await self._get("/api/config")).json()
        states = (await self._get("/api/states")).json()

        dev = Device(
            id=self.dev_id("core"),
            name=self.name,
            category="homeassistant",
            source=self.source,
        )
        dev.checks.append(Check("API", Status.OK, f"Running {config.get('version', '?')}"))

        # ---- unavailable entities
        unavailable = [
            s for s in states if s.get("state") == "unavailable" and not self._ignored(s["entity_id"])
        ]
        status = level(len(unavailable), self.unavailable_limits)
        dev.checks.append(Check("Unavailable entities", status, unavailable_summary(unavailable)))

        # ---- updates
        updates = [s for s in states if s["entity_id"].startswith("update.") and s.get("state") == "on"]
        if updates:
            names = ", ".join(
                f"{(u.get('attributes') or {}).get('friendly_name', u['entity_id'])} → {(u.get('attributes') or {}).get('latest_version', '?')}"
                for u in updates[:5]
            )
            dev.checks.append(
                Check("Updates", Status.WARN if self.warn_on_updates else Status.OK, f"{len(updates)} pending: {names}")
            )
        else:
            dev.checks.append(Check("Updates", Status.OK, "Up to date"))
        about = [{"entity": u["entity_id"], **(u.get("attributes") or {})} for u in updates]
        dev.updates = [{"name": str(a.get("friendly_name") or a["entity"]).removesuffix(" Update").removesuffix(" update"),
                        "new": str(a.get("latest_version") or ""), "now": str(a.get("installed_version") or "")} for a in about]

        # ---- error log
        notes: list[str] = []
        log_text, why_not = await self._read_log()
        if log_text is not None:
            errors = self._recent_errors(log_text, config.get("time_zone") or "UTC")
            total = sum(errors.values())
            dev.checks.append(
                Check("Log errors", level(total, self.error_limits), f"{total} in the last {self.window} min")
            )
            for (logger, message), count in errors.most_common(10):
                notes.append(f"{count}× [{logger}] {message}")
        elif why_not:
            dev.checks.append(Check("Log errors", Status.UNKNOWN, why_not))

        for s in unavailable[:15]:
            notes.append(f"Unavailable: {(s.get('attributes') or {}).get('friendly_name', s['entity_id'])} ({s['entity_id']})")

        dev.notes = notes
        dev.info = {
            "Version": str(config.get("version", "?")),
            "Location": str(config.get("location_name", "")),
            "Entities": str(len(states)),
            "URL": self.url,
            **({} if log_text is not None or why_not else {"Log": "This Home Assistant doesn't share its log"}),
        }
        return [dev]

    def _recent_errors(self, text: str, tz_name: str) -> Counter:
        """Count ERROR/CRITICAL lines newer than the window, grouped by logger + message."""
        try:
            tz = ZoneInfo(tz_name)
        except Exception:
            tz = ZoneInfo("UTC")
        cutoff = datetime.now(tz).replace(tzinfo=None) - timedelta(minutes=self.window)
        found: Counter = Counter()
        for line in text.splitlines():
            match = LOG_LINE.match(line)
            if not match or match.group(2) == "WARNING":
                continue
            when = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S")
            if when >= cutoff:
                found[(match.group(4), match.group(5)[:200])] += 1
        return found
