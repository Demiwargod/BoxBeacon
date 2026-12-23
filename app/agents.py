"""
Turns a report sent by an agent (Pi, Linux, Windows, QNAP container...) into a
Device. The agent only sends raw numbers; all the green/amber/red decisions are
made here, so you change thresholds in one place (config.yaml).
"""

from __future__ import annotations

import re
import time

from .models import CATEGORIES, Check, Device, Status
from .thresholds import human_bytes, human_uptime, metric

ID_PATTERN = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
LEVELS = {"ok": Status.OK, "warn": Status.WARN, "crit": Status.CRIT, "unknown": Status.UNKNOWN}


def _num(value):
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def build_device(agent_id: str, payload: dict, received: float, cfg: dict) -> Device:
    th = cfg["thresholds"]
    stale_after = float(cfg["agents"].get("stale_minutes", 5)) * 60

    category = payload.get("type", "linux")
    if category not in CATEGORIES:
        category = "linux"

    m = payload.get("metrics") or {}
    dev = Device(
        id=f"agent:{agent_id}",
        name=str(payload.get("name") or agent_id)[:80],
        category=category,
        source="agent",
        last_seen=received,
        removable=True,
    )

    # Heartbeat: if the agent goes quiet, a server turns red; a PC or laptop goes grey (app/timing.py).
    age = time.time() - received
    if age > stale_after:
        dev.checks.append(Check("Agent", Status.CRIT, f"No report for {human_uptime(age)}"))
    else:
        dev.checks.append(Check("Agent", Status.OK, f"Reported {int(age)}s ago"))

    for label, key, limits, unit in (
        ("CPU", "cpu_percent", th["cpu_percent"], "%"),
        ("Memory", "mem_percent", th["mem_percent"], "%"),
        ("Temperature", "temp_c", th["temp_c"], "°C"),
    ):
        value = _num(m.get(key))
        if value is None and key == "temp_c":
            continue  # lots of machines (Windows, VMs) have no temperature sensor
        gauge, check = metric(label, value, limits, unit, 100.0)
        if gauge:
            dev.gauges.append(gauge)
        dev.checks.append(check)

    for disk in (payload.get("disks") or [])[:20]:
        mount = str(disk.get("mount", "?"))[:40]
        gauge, check = metric(f"Disk {mount}", _num(disk.get("percent")), th["disk_percent"])
        if gauge:
            dev.gauges.append(gauge)
        if disk.get("total_bytes"):
            check.detail += f" of {human_bytes(_num(disk['total_bytes']))}"
        dev.checks.append(check)

    # Things the agent itself flagged (stopped services, under-voltage, ...)
    for issue in (payload.get("issues") or [])[:50]:
        lvl = LEVELS.get(str(issue.get("level", "warn")).lower(), Status.WARN)
        dev.checks.append(Check(str(issue.get("name", "Issue"))[:60], lvl, str(issue.get("detail", ""))[:300]))

    info = {
        "Hostname": payload.get("hostname"),
        "OS": payload.get("os"),
        "Model": payload.get("model"),
        "IP": payload.get("ip"),
        "Uptime": human_uptime(_num(payload.get("uptime_s"))),
        "Load (1m)": m.get("load1"),
        "Agent": payload.get("agent_version"),
    }
    info.update({str(k)[:40]: v for k, v in (payload.get("info") or {}).items()})
    dev.info = {k: str(v)[:120] for k, v in info.items() if v not in (None, "", "-")}
    dev.notes = [str(n)[:300] for n in (payload.get("notes") or [])[:20]]
    return dev
