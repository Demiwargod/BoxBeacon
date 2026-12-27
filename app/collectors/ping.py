"""
Simple reachability checks for anything else on your network - printers,
cameras, the DVR, an ISP router, a web UI...

Each target can be:
  host only          -> ICMP ping
  host + port        -> TCP connect (e.g. 22 for SSH)
  host + port 53     -> a real DNS question, see dns.py
  url                -> HTTP(S) GET, must answer with a status below 400

One slow or odd target never holds up the rest: each gets 15 seconds at most.
With hundreds of them, 40 are checked at a time, so a small machine isn't
swamped every minute.

What uses it: app/collectors/__init__.py for the ones in config.yaml, and
app/collectors/watched.py for the ones added on the dashboard.
What it needs: the ping program for pings, and httpx for web pages.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import time

import httpx

from ..models import CATEGORIES, Check, Device, Status
from ..thresholds import metric
from . import dns
from .base import Collector, friendly_error

LONGEST = 15  # seconds that any one check may take
AT_ONCE = 40  # how many are checked at the same time
PING_TIME = re.compile(r"time[=<]([\d.]+)\s*ms")


class PingCollector(Collector):
    kind = "ping"
    category = "service"

    def __init__(self, conf: dict, cfg: dict):
        conf = {"name": "checks", **conf}
        super().__init__(conf, cfg)
        self.targets = conf.get("targets") or []
        self.http = httpx.AsyncClient(verify=False, timeout=10, follow_redirects=True)
        self.lost: dict[str, dns.LostQuestions] = {}  # by address, for the DNS servers

    async def close(self) -> None:
        await self.http.aclose()

    async def collect(self) -> list[Device]:
        """Check every target, a few dozen at a time."""
        turns = asyncio.Semaphore(AT_ONCE)

        async def in_turn(target: dict) -> Device:
            """Wait for a turn, then check it."""
            async with turns:
                return await self._check(target)

        return list(await asyncio.gather(*map(in_turn, self.targets)))

    async def _check(self, target: dict) -> Device:
        """One target's card: whether it answered, and how quickly."""
        name = target.get("name") or target.get("host") or target.get("url")
        category = target.get("category", "service")
        if category not in CATEGORIES:
            category = "service"
        dev = Device(id=self.dev_id(target.get("id") or name), name=name, category=category, source=self.source)

        if not target.get("url") and str(target.get("port")) == str(dns.PORT):
            return await self._dns(dev, target)

        ok, latency, detail = False, None, ""
        try:
            if target.get("url"):
                dev.info["URL"] = target["url"]
                look = self._http(target["url"], target.get("any_answer", False))
            elif target.get("port"):
                dev.info["Address"] = f"{target['host']}:{target['port']}"
                look = self._tcp(target["host"], int(target["port"]))
            else:
                dev.info["Address"] = target["host"]
                look = self._icmp(target["host"])
            ok, latency, detail = await asyncio.wait_for(look, timeout=LONGEST)
        except Exception as exc:  # one bad target shouldn't break the rest
            detail = friendly_error(exc)

        dev.checks.append(Check("Reachable", Status.OK if ok else Status.CRIT, detail))
        if ok and latency is not None:
            gauge, check = metric("Latency", latency, self.cfg["thresholds"]["latency_ms"], " ms", 500)
            dev.gauges.append(gauge)
            dev.checks.append(check)
        return dev

    async def _dns(self, dev: Device, target: dict) -> Device:
        """A DNS server's card: whether it really looks names up, how quickly, and how often it has to be asked twice."""
        host = target["host"]
        dev.info["Address"] = f"{host}:{dns.PORT}"
        limits = self.cfg["thresholds"]["latency_ms"]
        try:
            answer = await asyncio.wait_for(dns.look_up(host, name=target.get("ask") or dns.ASK_FOR, slow=limits[0]), timeout=LONGEST)
        except (ConnectionRefusedError, asyncio.TimeoutError):
            dev.checks.append(Check("Reachable", Status.CRIT, f"Port {dns.PORT} closed or not answering"))
            return dev
        except Exception as exc:  # one bad target shouldn't break the rest
            dev.checks.append(Check("Reachable", Status.CRIT, friendly_error(exc)))
            return dev

        count = self.lost.setdefault(host, dns.LostQuestions())
        if answer.over_tcp and count.has_answered:
            answer = answer._replace(lost=True, over_tcp=False)  # it does answer the usual way: both questions got lost
        if answer.said == dns.COULD_NOT:
            dev.checks.append(Check("Reachable", Status.CRIT, "It's on, but it can't look names up"))
        elif answer.said == dns.WILL_NOT:
            dev.checks.append(Check("Reachable", Status.WARN, "It won't look names up for Box Beacon"))
        elif answer.over_tcp:
            dev.checks.append(Check("Reachable", Status.WARN, "It only answers over TCP, and most things ask over UDP"))
        else:
            count.has_answered = True
            dev.checks.append(Check("Reachable", Status.OK, f"Looks names up ({answer.ms:.0f} ms)"))
        if answer.ms is None:
            return dev
        gauge, check = metric("Latency", answer.ms, limits, " ms", 500)
        dev.gauges.append(gauge)
        dev.checks.append(check)
        too_many, words = count.add(answer.lost)
        dev.checks.append(Check("Lost questions", Status.WARN if too_many else Status.OK, words))
        return dev

    async def _icmp(self, host: str):
        if not shutil.which("ping"):
            raise RuntimeError("ping command not installed - add a port or url to this target")
        proc = await asyncio.create_subprocess_exec(
            "ping", "-c", "1", "-W", "2", host,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
        except asyncio.TimeoutError:
            proc.kill()  # still looking up the name, usually
            return False, None, "No reply"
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
        """Ask for a web page. `any_answer` accepts "sign in first" pages too, which still show the site is up.

        Only the start of the answer is read: that says whether it's up, and a
        camera's live picture would never come to an end.
        """
        start = time.perf_counter()
        async with self.http.stream("GET", url) as answer:
            ms = (time.perf_counter() - start) * 1000
            return answer.status_code < (500 if any_answer else 400), ms, f"HTTP {answer.status_code} ({ms:.0f} ms)"
