"""
Watching a printer: whether it's ready, what's wrong, and how much toner or ink is left.

What it does:
    Anything watched whose type is Printer is asked about itself as well as
    being checked for an answer. There's nothing to set up: the type is enough.
    What it says (app/ipp.py does the asking) goes on its card:

      * Printer: ready, printing, or what's wrong, such as a paper jam. Red when
        nobody can print until someone goes to it, amber when it can wait;
      * how full each toner or ink is, as a reading with a graph;
      * its make and model.

    Asking can wake a printer up, so it's only asked every ten minutes, or every
    minute while something's stopping it, to notice as soon as that's put right.
    In between, the last answer stands. Whether it's there at all is checked
    every minute, which doesn't wake it.

What uses it: app/collectors/watched.py.
What it needs: app/ipp.py.
"""

from __future__ import annotations

import asyncio
import time

import httpx

from .. import ipp
from ..models import Check, Device, Gauge, Status

ASK_EVERY = 600       # seconds
LONGEST = 12          # seconds to wait for a printer to say something
JUST_LOW = {"Toner is low", "Toner or ink is low"}  # not worth saying twice when it also says which one


class Printers:
    """What each printer last said about itself."""

    def __init__(self):
        """Printers make their own certificates, so those aren't checked."""
        self.http = httpx.AsyncClient(verify=False, timeout=8)
        self.said: dict[str, tuple[float, ipp.Printer | None]] = {}  # address -> (when it was asked, what it said)

    async def close(self) -> None:
        """Hang up."""
        await self.http.aclose()

    async def last_word(self, host: str, now: float) -> ipp.Printer | None:
        """What a printer says about itself, asking it again when it's time. None if it never has."""
        asked, printer = self.said.get(host, (0.0, None))
        stuck = printer is not None and any(stops for _, stops in printer.problems)
        if stuck or now - asked >= ASK_EVERY:
            try:
                printer = await asyncio.wait_for(ipp.ask(self.http, host), timeout=LONGEST)
            except (ipp.NotAPrinter, asyncio.TimeoutError):
                pass  # asleep, perhaps: what it said last time still stands
            self.said[host] = (now, printer)
        return printer

    async def add_to(self, device: Device, host: str, now: float | None = None) -> None:
        """Put what a printer says about itself on its card."""
        printer = await self.last_word(host, now or time.time())
        if not printer:
            return
        low = [name for name, level, mark in printer.supplies if level <= mark]
        problems = [(words, stops) for words, stops in printer.problems if not (low and words in JUST_LOW)]
        if problems:
            stuck = any(stops for _, stops in problems)
            device.checks.append(Check("Printer", Status.CRIT if stuck else Status.WARN, ", ".join(words for words, _ in problems)))
        elif printer.state:
            device.checks.append(Check("Printer", Status.WARN if printer.state == "Stopped" else Status.OK, printer.state))
        for name, level, mark in printer.supplies:
            status = Status.WARN if level <= mark else Status.OK
            device.gauges.append(Gauge(name, level, status=status))
            device.checks.append(Check(name, status, f"{level}% left"))
        facts = {"Model": printer.model, "Firmware": printer.firmware, "Pages printed": f"{printer.pages:,}" if printer.pages else ""}
        device.info.update({name: value for name, value in facts.items() if value})
