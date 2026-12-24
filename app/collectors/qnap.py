"""
QNAP collector - talks to the QTS / QuTS web API (the same one the QNAP
Home Assistant integration uses), so nothing needs installing on the NAS.

Create a dedicated user on the NAS for this (2-step verification off for that
user). System info on QTS needs an administrator account.
"""

from __future__ import annotations

import asyncio
import re
import time

import urllib3
from qnapstats import QNAPStats

from ..models import Check, Device, Status
from ..thresholds import human_bytes, metric, number, started_at
from .base import Collector


# A NAS signs its own certificate, so it isn't checked unless "verify_ssl" says so. The library that asks the questions
# would write a line about that for every one of them, all day, and hide the lines in the log that matter.
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class QNAPCollector(Collector):
    kind = "qnap"
    category = "qnap"
    default_interval = 120

    def __init__(self, conf: dict, cfg: dict):
        super().__init__(conf, cfg)
        self.host = str(conf["host"])
        use_ssl = conf.get("ssl", True)
        port = int(conf.get("port", 443 if use_ssl else 8080))
        host = f"{'https' if use_ssl else 'http'}://{conf['host']}"
        self.api = QNAPStats(
            host, port, conf.get("username", ""), conf.get("password", ""),
            verify_ssl=bool(conf.get("verify_ssl", False)), timeout=15,
        )

    def _fetch(self) -> dict:
        # qnapstats is not async, so this runs in a background thread.
        try:
            return self._fetch_all()
        except (TypeError, KeyError, AttributeError, ValueError):
            # qnapstats fails with programming errors (e.g. "can only concatenate str")
            # when the NAS gives no usable answer; say what that usually means instead.
            raise RuntimeError("No usable answer from the NAS - check the address and port (QNAP web page port, often 443 or 8080)") from None

    def _fetch_all(self) -> dict:
        return {
            "system": self.api.get_system_stats(),
            "health": self.api.get_system_health(),
            "volumes": self.api.get_volumes(),
            "disks": self.api.get_smart_disk_health(),
            "firmware_update": self._safe(self.api.get_firmware_update),
        }

    @staticmethod
    def _safe(fn):
        try:
            return fn()
        except Exception:
            return None

    async def collect(self) -> list[Device]:
        data = await asyncio.to_thread(self._fetch)
        system = data["system"]
        if not system:
            raise RuntimeError("login failed or no data - check username/password (admin needed)")
        th = self.cfg["thresholds"]

        dev = Device(id=self.dev_id("nas"), name=self.name, category="qnap", source=self.source)

        health = (data["health"] or "unknown").lower()
        dev.checks.append(
            Check("System health", Status.OK if health == "good" else Status.WARN, health)
        )

        cpu = system.get("cpu", {})
        gauge, check = metric("CPU", cpu.get("usage_percent"), th["cpu_percent"])
        if gauge:
            dev.gauges.append(gauge)
        dev.checks.append(check)

        mem = system.get("memory", {})
        if mem.get("total"):
            used = 100 * (1 - mem["free"] / mem["total"])
            gauge, check = metric("Memory", used, th["mem_percent"])
            dev.gauges.append(gauge)
            dev.checks.append(check)

        temp = system.get("system", {}).get("temp_c") or cpu.get("temp_c")
        if temp is not None:
            gauge, check = metric("Temperature", temp, th["temp_c"], "°C")
            dev.gauges.append(gauge)
            dev.checks.append(check)

        for vol in (data["volumes"] or {}).values():
            total = vol.get("total_size") or 0
            if total:
                pct = 100 * (1 - vol.get("free_size", 0) / total)
                gauge, check = metric(f"Volume {vol.get('label', '?')}", pct, th["disk_percent"])
                check.detail += f" of {human_bytes(total)}"
                dev.gauges.append(gauge)
                dev.checks.append(check)

        for disk in (data["disks"] or {}).values():
            name = f"Disk {disk.get('drive_number')}"
            ok = str(disk.get("health", "")).upper() == "OK"
            detail = f"{disk.get('health')} - {disk.get('model', '')}".strip(" -")
            dev.checks.append(Check(f"{name} SMART", Status.OK if ok else Status.CRIT, detail))
            if disk.get("temp_c") is not None:
                _, check = metric(f"{name} temp", disk["temp_c"], th["disk_temp_c"], "°C")
                dev.checks.append(check)

        for fan, info in (system.get("sysfans") or {}).items():
            if info.get("status") == "alert":
                dev.checks.append(Check(f"Fan {fan}", Status.CRIT, f"Alert ({info.get('speed')} rpm)"))

        if data["firmware_update"]:
            dev.checks.append(Check("Firmware", Status.WARN, f"Update available: {data['firmware_update']}"))

        up = system.get("uptime", {})
        dev.booted = started_at(time.time(), sum((number(up.get(part)) or 0) * size for part, size in (("days", 86400), ("hours", 3600), ("minutes", 60), ("seconds", 1))))
        fw = system.get("firmware", {})
        dev.updates = [{"name": "Firmware", "new": str(data["firmware_update"]), "now": str(fw.get("version") or "")}] if data["firmware_update"] else []
        sysinfo = system.get("system", {})
        # A NAS often has two or more network sockets. Knowing all their addresses is how the Map can tell they're one machine.
        dev.macs = [str(socket.get("mac")) for socket in (system.get("nics") or {}).values() if socket.get("mac")]
        dev.info = {
            k: str(v) for k, v in {
                "Model": sysinfo.get("model"),
                "IP" if re.fullmatch(r"[\d.]+", self.host) else "Address": self.host,
                "Name": sysinfo.get("name"),
                "Firmware": f"{fw.get('version', '')} build {fw.get('build', '')}".strip(),
                "Uptime": f"{up.get('days', 0)}d {up.get('hours', 0)}h" if up else None,
                "CPU": cpu.get("model"),
                "Memory": human_bytes(mem.get("total", 0) * 1024 * 1024) if mem.get("total") else None,
                "Serial": sysinfo.get("serial_number"),
            }.items() if v
        }
        return [dev]
