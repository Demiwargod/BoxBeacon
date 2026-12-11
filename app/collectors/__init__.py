"""Builds the list of collectors from config.yaml."""

from __future__ import annotations

from .base import Collector
from .homeassistant import HomeAssistantCollector
from .ping import PingCollector
from .qnap import QNAPCollector
from .unifi import UniFiCollector

# config.yaml section name -> collector class
REGISTRY: dict[str, type[Collector]] = {
    "unifi": UniFiCollector,
    "homeassistant": HomeAssistantCollector,
    "qnap": QNAPCollector,
}


def build_collectors(cfg: dict) -> list[Collector]:
    collectors: list[Collector] = []
    for section, cls in REGISTRY.items():
        for entry in cfg.get(section) or []:
            if entry.get("enabled", True) is False:
                continue
            try:
                collectors.append(cls(entry, cfg))
            except Exception as exc:
                print(f"[collectors] skipping {section} '{entry.get('name')}': {exc}")
    ping = cfg.get("ping") or {}
    if ping.get("targets"):
        collectors.append(PingCollector(ping, cfg))
    return collectors
