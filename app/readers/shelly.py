"""
Shelly plugs, relays and lights: they tell anyone on the same network who asks.

What it does:
    Every Shelly has a little web page of its own, and behind it a few
    addresses that answer in JSON. /shelly says that it is one, and how old:
    the first ones (from before 2021) and the newer ones are asked in different
    ways, but both say what they're called, whether they're on and how much
    power they're using.

    One that has been given a password doesn't answer. It's counted, and left alone.

    Many are only known on the network by the maker of the chip inside, so
    anything with that chip is asked once a day whether it's a Shelly.

What uses it: app/smart_things.py.
What it needs: httpx.
"""

from __future__ import annotations

import re
import time

from .base import Nearby, NeedsPerson, Reader, SmartThing, light_by_name, number, strength, tidy_name

ASK_AGAIN = 24 * 3600     # seconds before something that wasn't a Shelly is asked once more
NAMES_EVERY = 600         # seconds between looking up what it's called: that hardly ever changes
CHIP = "Espressif"        # who makes the chip in most of them
LIGHTS = ("light", "cct", "rgb", "rgbw", "rgbcct")  # what the newer ones call the parts that are lights
LOCKED = "It has a password, so it won't say."


class ShellyReader(Reader):
    """Every Shelly on the network."""

    key, name, makers, looks_like = "shelly", "Shelly", ("Shelly",), re.compile(r"\bshelly", re.IGNORECASE)

    def __init__(self, saved=dict, transport=None):
        """Nothing is kept for these: they don't need it."""
        super().__init__(saved, transport)
        self.not_ours: dict[str, float] = {}          # address -> when it turned out not to be one
        self.names: dict[str, tuple[float, dict]] = {}  # address -> (when they were read, what it calls its parts)

    def wants(self, one: Nearby) -> bool:
        """A Shelly, or something that could be one."""
        maybe = one.maker == CHIP and one.type in ("smart", "smartswitch", "plug", "light", "other", "")
        return super().wants(one) or (maybe and time.time() - self.not_ours.get(one.address, 0) > ASK_AGAIN)

    async def read(self, nearby: list[Nearby]) -> list[SmartThing]:
        """Ask all of them. Whatever isn't one doesn't count as found."""
        things = await super().read(nearby)
        self.found = [one for one in self.found if one.address not in self.not_ours]
        return things

    async def _get(self, address: str, path: str) -> dict:
        """One of its answers."""
        answer = await self.client.get(f"http://{address}{path}")
        if answer.status_code == 401:
            raise NeedsPerson(LOCKED)
        answer.raise_for_status()
        said = answer.json()
        if not isinstance(said, dict):
            raise ValueError("not what a Shelly says")
        return said

    async def ask(self, one: Nearby) -> list[SmartThing]:
        """What one Shelly says about each of its sockets, relays or lights."""
        try:
            about = await self._get(one.address, "/shelly")
            if not about.get("mac") or not (about.get("gen") or about.get("type")):
                raise ValueError("not what a Shelly says")
        except Exception:
            if not super().wants(one):  # it only had the same chip: it's something else, or it's off
                self.not_ours[one.address] = time.time()
            raise
        self.not_ours.pop(one.address, None)
        if about.get("auth") or about.get("auth_en"):
            raise NeedsPerson(LOCKED)
        return await (self._newer(one, about) if about.get("gen") else self._first(one, about))

    async def _called(self, one: Nearby, path: str) -> dict:
        """Its settings, for the names in them. Kept for a while."""
        at, kept = self.names.get(one.address, (0.0, {}))
        if time.time() - at > NAMES_EVERY:
            kept = await self._get(one.address, path)
            self.names[one.address] = (time.time(), kept)
        return kept

    @staticmethod
    def _things(one: Nearby, about: dict, own_name, model: str, is_plug: bool, parts: list[dict], signal: str) -> list[SmartThing]:
        """One thing for each part of it. `parts` is [{"name", "on", "light", "watts", "total_wh"}]."""
        mac = one.mac or ":".join(re.findall("..", str(about["mac"]).lower()))
        called = tidy_name(own_name)
        things = []
        for number_, part in enumerate(parts):
            name = tidy_name(part["name"]) or (called if len(parts) == 1 or not called else f"{called} {number_ + 1}") or (one.name if len(parts) == 1 else f"{one.name} {number_ + 1}")
            usually = "light" if part["light"] else "plug" if is_plug else light_by_name(name, "smartswitch")
            things.append(SmartThing(id=f"shelly:{mac}:{number_}", name=name, type=usually, maker="Shelly", model=model, on=part["on"], mac=mac, address=one.address, watts=part["watts"],
                                     total_wh=part["total_wh"], signal=signal, one_of=len(parts)))
        return things

    async def _newer(self, one: Nearby, about: dict) -> list[SmartThing]:
        """The ones made since 2021, which Shelly calls Gen2, Gen3 and Gen4."""
        now, called = await self._get(one.address, "/rpc/Shelly.GetStatus"), await self._called(one, "/rpc/Shelly.GetConfig")
        parts = []
        for key, state in now.items():
            kind = key.partition(":")[0]
            if kind in ("switch", *LIGHTS) and isinstance(state, dict):
                parts.append({"name": (called.get(key) or {}).get("name"), "on": state.get("output") if isinstance(state.get("output"), bool) else None, "light": kind != "switch",
                              "watts": number(state.get("apower")), "total_wh": number((state.get("aenergy") or {}).get("total"))})
        own_name = ((called.get("sys") or {}).get("device") or {}).get("name") or about.get("name")
        model = tidy_name(about.get("app") or about.get("model"))
        return self._things(one, about, own_name, model, "plug" in model.casefold(), parts, strength((now.get("wifi") or {}).get("rssi")))

    async def _first(self, one: Nearby, about: dict) -> list[SmartThing]:
        """The first ones, which Shelly calls Gen1. They count the power they've used in watt-minutes."""
        now, called = await self._get(one.address, "/status"), await self._called(one, "/settings")
        model, meters, parts = tidy_name(about["type"]), now.get("meters") or [], []
        kind = "relays" if now.get("relays") and called.get("mode") != "roller" else "lights"  # one that moves a blind isn't on or off
        for number_, state in enumerate(now.get(kind) or []):
            meter = meters[number_] if number_ < len(meters) and meters[number_].get("is_valid", True) else {}
            names, total = called.get(kind) or [], number(meter.get("total"))
            parts.append({"name": names[number_].get("name") if number_ < len(names) else "", "on": state.get("ison") if isinstance(state.get("ison"), bool) else None, "light": kind == "lights",
                          "watts": number(meter.get("power")), "total_wh": total / 60 if total is not None else None})
        return self._things(one, about, called.get("name"), model, model.startswith("SHPLG"), parts, strength((now.get("wifi_sta") or {}).get("rssi")))
