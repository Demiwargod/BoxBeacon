"""
The licence: the free trial, the key, and what this Box Beacon may do now.

What it does:
    Every Box Beacon starts with a free trial of everything, TRIAL_DAYS long.
    Nobody signs up for it: it begins the first time this version starts.
    After that it's the free edition (app/editions.py), unless there's a key.

    A key is typed in once, in Settings → Licence. Box Beacon asks the licence
    service whether it's good, and is told what it covers: a name, and how many
    devices, or no limit. It asks again once a day. Only the key goes there,
    with a number that means "this Box Beacon": nothing about your network.

    What happens when things go wrong is on the customer's side:

      * The service can't be reached, or answers with nonsense: everything
        carries on for AWAY_DAYS days, and it's tried again every hour.
      * The service says the key has ended: it's the free edition from then.
        It keeps asking, so if the licence is put right it comes back by itself.
      * This machine's clock is plainly wrong, as a Raspberry Pi's can be until
        it has been online: the trial doesn't start, and nothing is taken away.

    Nothing is ever deleted. What the free edition doesn't have is only
    switched off, and is just as it was when a key is added.

What uses it: app/main.py, app/allowance.py and app/api_licence.py.
What it needs: httpx, app/editions.py and app/settings.py.
"""

from __future__ import annotations

import re
import secrets
import time
from dataclasses import dataclass

import httpx

from .editions import FEATURES, FREE_DEVICES

SERVICE = "https://boxbeacon.co.uk/key"
DAY = 86400
TRIAL_DAYS = 30
AWAY_DAYS = 25           # how long everything carries on when the service can't be reached
WARN_DAYS = 7            # people are told this long before something stops
CLOCK_IS_WRONG = 1798156800  # 25 December 2026. Box Beacon didn't have licences before then, so a clock that says it's earlier is wrong
KEY = re.compile(r"^[A-Za-z0-9_-]{8,120}$")
WHY_NOT = {
    "unknown": "That isn't a key we know. Copy the whole of it from the email it came in.",
    "ended": "That licence has ended. If you've just paid for it again, use the new key in the latest email.",
    "in-use": "Another Box Beacon is using that key. Open Settings → Licence there and press Stop using this key. If that machine has gone, the email your key came in has a link to free it.",
}


class LicenceProblem(Exception):
    """A key can't be used, in words for the person who typed it."""


class OutOfReach(Exception):
    """The licence service couldn't be asked, or didn't make sense. That says nothing about the key."""


@dataclass(frozen=True)
class Plan:
    """What this Box Beacon may do now."""

    kind: str                 # "trial", "paid" or "free"
    name: str                 # what it's called
    devices: int | None       # how many devices it covers. None means as many as you like
    until: float | None = None  # when it stops, if that's known now

    def has(self, feature: str) -> bool:
        """True if it includes this part. A trial and every licence have them all: only the number of devices differs."""
        return self.kind != "free"


FREE = Plan("free", "Free", FREE_DEVICES)


async def ask_service(what: str, body: dict) -> dict:
    """Ask the licence service something: "start", "check" or "stop". Raises OutOfReach unless it's a real answer.

    Only an answer that says "yes" or "no" counts. A web page saying "not found", or a hotel's sign-in page, isn't one.
    """
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            reply = (await client.post(f"{SERVICE}/{what}", json=body)).json()
    except (httpx.HTTPError, ValueError) as problem:
        raise OutOfReach(type(problem).__name__) from None
    if not isinstance(reply, dict) or reply.get("answer") not in ("yes", "no"):
        raise OutOfReach("it couldn't say just now")
    return reply


class Licence:
    """This Box Beacon's trial and key. What it knows is kept in Settings, under "licence"."""

    def __init__(self, settings, ask=ask_service):
        """`ask(what, body)` puts a question to the licence service. Tests have one of their own."""
        self.settings, self.ask = settings, ask
        self.next_look = 0.0
        self.problem = ""  # why the last question wasn't answered, if it wasn't

    @property
    def kept(self) -> dict:
        """What's kept between restarts."""
        return self.settings.values["licence"]

    def _keep(self, **new) -> None:
        """Change some of it, and save."""
        self.kept.update(new)
        self.settings.save()

    # ------------------------------------------------------------------ what it may do
    def plan(self, now: float | None = None) -> Plan:
        """What this Box Beacon may do now. This is asked for every request, so it only looks at what's already known."""
        now, kept = now or time.time(), self.kept
        if kept["key"] and not kept["ended"]:
            runs_out = kept["good_at"] + AWAY_DAYS * DAY
            if now < runs_out:
                return Plan("paid", kept["plan"], kept["devices"], runs_out if self.problem else None)
        if not kept["trial_from"] or now < kept["trial_from"] + TRIAL_DAYS * DAY:
            return Plan("trial", "Free trial", None, (kept["trial_from"] or now) + TRIAL_DAYS * DAY)
        return FREE

    def has(self, feature: str) -> bool:
        """True if this part is switched on now."""
        return self.plan().has(feature)

    def begin(self, now: float | None = None) -> None:
        """Start the trial, the first time the clock can be believed. Give this Box Beacon its number too."""
        now = now or time.time()
        if not self.kept["id"]:
            self._keep(id=secrets.token_hex(3).upper())
        if not self.kept["trial_from"] and now > CLOCK_IS_WRONG:
            self._keep(trial_from=now)

    # ------------------------------------------------------------------ the key
    async def use(self, key: str, now: float | None = None) -> None:
        """Start using a key someone has typed. Raises LicenceProblem, saying why, if it can't be used."""
        now, key, old = now or time.time(), "".join(str(key or "").split()), dict(self.kept)
        if not KEY.match(key):
            raise LicenceProblem("That doesn't look like a key. Copy the whole of it from the email it came in.")
        self.begin(now)
        if key == old["key"]:
            await self._look(now)
            if self.problem:
                raise LicenceProblem(self._cannot_reach())
            if not self.kept["ended"]:
                return
        try:
            reply = await self.ask("start", {"key": key, "name": f"Box Beacon {self.kept['id']}"})
        except OutOfReach as why:
            raise LicenceProblem(self._cannot_reach(why)) from None
        if reply["answer"] == "no":
            raise LicenceProblem(WHY_NOT.get(reply.get("why"), WHY_NOT["unknown"]))
        self.problem, self.next_look = "", now + DAY
        self._keep(key=key, seat=str(reply.get("seat") or ""), ended="", good_at=now, told="", **self._covers(reply))
        if old["key"] and old["key"] != key:  # let the old one go, so it can be used somewhere else
            try:
                await self.ask("stop", {"key": old["key"], "seat": old["seat"]})
            except OutOfReach:
                pass  # the new one works, which is what matters

    async def let_go(self) -> None:
        """Stop using the key here, so another Box Beacon can. Raises LicenceProblem if the service can't be told."""
        try:
            await self.ask("stop", {"key": self.kept["key"], "seat": self.kept["seat"]})
        except OutOfReach as why:
            if not self.kept["ended"]:  # forgetting it here only would leave it in use for ever
                raise LicenceProblem(self._cannot_reach(why)) from None
        self.problem = ""
        self._keep(key="", seat="", plan="", devices=None, good_at=0.0, ended="", told="")

    async def look(self, now: float | None = None) -> None:
        """Ask about the key again if a day has gone by, or an hour since it couldn't be asked."""
        now = now or time.time()
        if self.kept["key"] and now >= self.next_look:
            await self._look(now)

    async def _look(self, now: float) -> None:
        """Ask about the key now, and keep the answer."""
        try:
            reply = await self.ask("check", {"key": self.kept["key"], "seat": self.kept["seat"]})
        except OutOfReach as why:
            self.problem, self.next_look = str(why) or "no answer", now + 3600
            return
        self.problem, self.next_look = "", now + DAY
        if reply["answer"] == "yes":
            self._keep(good_at=now, ended="", **self._covers(reply))
        elif not self.kept["ended"]:
            self._keep(ended=reply.get("why") if reply.get("why") in WHY_NOT else "ended")

    @staticmethod
    def _covers(reply: dict) -> dict:
        """What a key covers: its name, and how many devices. Anything that isn't a number of devices means there's no limit."""
        devices = reply.get("devices")
        return {"plan": str(reply.get("plan") or "Licence")[:40], "devices": devices if isinstance(devices, int) and not isinstance(devices, bool) and devices > 0 else None}

    def _cannot_reach(self, why: object = "") -> str:
        """What to say when the service can't be asked."""
        return f"Couldn't reach the licence service ({why or self.problem}). Check this machine can reach boxbeacon.co.uk, and try again. Nothing has changed."

    # ------------------------------------------------------------------ what people are told
    def news(self, stops: list[str], now: float | None = None) -> tuple[str, str] | None:
        """(title, words) when something is about to stop, or just has, and hasn't been said yet. None the rest of the time.

        `stops` is what this Box Beacon would lose. When that's nothing, nobody needs to hear about it.
        """
        now, kept = now or time.time(), self.kept
        plan, had_key = self.plan(now), bool(kept["key"])
        days = round((plan.until - now) / DAY) if plan.until else None
        if plan.kind == "free":
            mark, title = "stopped", "Your licence has ended" if kept["ended"] else "The licence couldn't be checked" if had_key else "Your free trial has ended"
            words = f"This Box Beacon is on the free edition now. {'. '.join(stops)}. Nothing has been deleted."
        elif days is not None and days <= WARN_DAYS and kept["trial_from"]:
            # Said once for the trial and once for each time the service goes missing.
            mark = "trial" if plan.kind == "trial" else f"away {kept['good_at']:.0f}"
            when = "today" if days < 1 else "tomorrow" if days == 1 else f"in {days} days"
            title = f"Your free trial ends {when}" if plan.kind == "trial" else f"The licence can't be checked. It stops {when}"
            words = f"After that this Box Beacon is the free edition. {'. '.join(stops)}. Nothing will be deleted."
        else:
            return None
        if kept["told"] == mark or not stops:
            return None
        self._keep(told=mark)
        return title, f"{words} See Settings → Licence."

    def view(self, now: float | None = None) -> dict:
        """What Settings → Licence shows, and what every page needs to know. Never the key, only how it ends."""
        now, kept = now or time.time(), self.kept
        plan = self.plan(now)
        return {"kind": plan.kind, "name": plan.name, "devices": plan.devices, "until": plan.until, "days_left": max(0, -int(-(plan.until - now) // DAY)) if plan.until else None,
                "has": [feature for feature in FEATURES if plan.has(feature)], "key": kept["key"][-4:], "ended": kept["ended"], "problem": self.problem, "checked": kept["good_at"] or None, "id": kept["id"]}
