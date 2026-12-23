"""
Simple reachability checks for anything else on your network - printers,
cameras, the DVR, an ISP router, a web UI...

Each target can be:
  host only          -> ICMP ping
  host + port        -> TCP connect (e.g. port 53 for DNS, 22 for SSH)
  url                -> HTTP(S) GET, must answer with a status below 400
"""

from __future__ import annotations

import asyncio
import re
import shutil
import time

import httpx

from ..models import CATEGORIES, Check, Device, Status
from ..thresholds import metric
from .base import Collector

PING_TIME = re.compile(r"time[=<]([\d.]+)\s*ms")


class PingCollector(Collector):
    kind = "ping"
    category = "service"

    def __init__(self, conf: dict, cfg: dict):
        conf = {"name": "checks", **conf}
        super().__init__(conf, cfg)
        self.targets = conf.get("targets") or []
        self.http = httpx.AsyncClient(verify=False, timeout=10, follow_redirects=True)

    async def close(self) -> None:
        await self.http.aclose()

    async def collect(self) -> list[Device]:
        return list(await asyncio.gather(*(self._check(t) for t in self.targets)))

    async def _check(self, target: dict) -> Device:
        name = target.get("name") or target.get("host") or target.get("url")
        category = target.get("category", "service")
        if category not in CATEGORIES:
            category = "service"
        dev = Device(id=self.dev_id(target.get("id") or name), name=name, category=category, source=self.source)

        ok, latency, detail = False, None, ""
        try:
            if target.get("url"):
                ok, latency, detail = await self._http(target["url"], target.get("any_answer", False))
                dev.info["URL"] = target["url"]
            elif target.get("port"):
                ok, latency, detail = await self._tcp(target["host"], int(target["port"]))
                dev.info["Address"] = f"{target['host']}:{target['port']}"
            else:
                ok, latency, detail = await self._icmp(target["host"])
                dev.info["Address"] = target["host"]
        except Exception as exc:  # one bad target shouldn't break the rest
            detail = str(exc) or exc.__class__.__name__

        dev.checks.append(Check("Reachable", Status.OK if ok else Status.CRIT, detail))
        if ok and latency is not None:
            gauge, check = metric("Latency", latency, self.cfg["thresholds"]["latency_ms"], " ms", 500)
            dev.gauges.append(gauge)
            dev.checks.append(check)
        return dev

    async def _icmp(self, host: str):
        if not shutil.which("ping"):
            raise RuntimeError("ping command not installed - add a port or url to this target")
        proc = await asyncio.create_subprocess_exec(
            "ping", "-c", "1", "-W", "2", host,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
        match = PING_TIME.search(out.decode(errors="ignore"))
        if proc.returncode == 0:
            ms = float(match.group(1)) if match else None
            return True, ms, f"{ms:.0f} ms" if ms is not None else "replied"
        return False, None, "No reply"

    async def _tcp(self, host: str, port: int):
        start = time.perf_counter()
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=4)
        except (OSError, asyncio.TimeoutError):
            return False, None, f"Port {port} closed or not answering"
        writer.close()
        ms = (time.perf_counter() - start) * 1000
        return True, ms, f"Port {port} open ({ms:.0f} ms)"

    async def _http(self, url: str, any_answer: bool = False):
        """Load a web page. `any_answer` accepts "sign in first" pages too, which still show the site is up."""
        start = time.perf_counter()
        resp = await self.http.get(url)
        ms = (time.perf_counter() - start) * 1000
        return resp.status_code < (500 if any_answer else 400), ms, f"HTTP {resp.status_code} ({ms:.0f} ms)"
