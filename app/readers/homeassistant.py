"""
Smart things through Home Assistant: the names, the rooms and what's on, all in one go.

What it does:
    Whoever has Home Assistant has already told it what everything is called and
    which room it's in, so nothing has to be set up again. This asks it for its
    lists of entities, devices, areas and floors, and for the state of the ones
    that matter, over the same live connection its own pages use.

    Home Assistant has thousands of entities, and most aren't things: a plug has
    a dozen of its own, for its status light, its firmware and so on. The ones
    kept are those that switch something real:

      * lights, heating, fans, TVs and speakers that aren't marked as a setting;
      * switches that say they're a socket or a switch, or that carry the name
        of the device itself.

    The lists are fetched again every ten minutes. In between it only asks how
    the chosen ones are, which is one short message each way.

What uses it: app/smart_things.py.
What it needs: websockets, and the connection to Home Assistant in Settings.
"""

from __future__ import annotations

import asyncio
import json
import ssl
import time

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from ..catalogue import look_up, maker_in
from ..scan import tidy_mac
from .base import Nearby, Reader, SmartThing, in_iot, light_by_name, number, tidy_name

LISTS_EVERY = 600                 # seconds between fetching the lists of names and rooms
LONGEST = 25                      # seconds the whole thing may take
BIGGEST = 64 * 1024 * 1024        # Home Assistant sends a list as one message, and a big one has megabytes of them
MOST = 1000                       # things kept. A house with more than this has something odd in it
KINDS = {"light": "light", "switch": "plug", "fan": "appliance", "humidifier": "appliance", "vacuum": "appliance",
         "climate": "heating", "water_heater": "heating", "media_player": "speaker"}
REAL_SWITCHES = {"outlet": "plug", "switch": "smartswitch"}
COPIES = {"group", "switch_as_x", "universal"}  # integrations whose entities only stand for other ones
NOT_THERE, NOT_SAID = "unavailable", "unknown"
MAKERS = {"signify": "Philips Hue", "philips": "Philips Hue", "allterco": "Shelly", "tp-link": "TP-Link", "tplink": "TP-Link", "lightwaverf": "Lightwave", "ikea": "IKEA"}


def tidy_maker(text) -> str:
    """Who made something, as the rest of Box Beacon says it: "Signify Netherlands B.V." is Philips Hue."""
    said = tidy_name(text)[:40]
    small = said.casefold()
    return next((maker for start, maker in MAKERS.items() if small.startswith(start)), "") or maker_in(said) or said


def is_on(kind: str, state: str, facts: dict) -> bool | None:
    """Whether something is on, from its state, in the sense a person would mean it. None when Home Assistant doesn't know."""
    if state in (NOT_THERE, NOT_SAID, ""):
        return None
    if kind == "climate" and facts.get("hvac_action"):  # on is when it's heating or cooling, not when it's only waiting to
        return facts["hvac_action"] not in ("idle", "off")
    if kind == "media_player" and facts.get("device_class") != "tv":  # a speaker that isn't playing makes no difference to anyone
        return state in ("playing", "buffering", "on")
    if kind == "vacuum":
        return state in ("cleaning", "returning", "on")
    return state not in ("off", "standby")


class HomeAssistantReader(Reader):
    """Everything Home Assistant knows that can be on or off."""

    key, name = "homeassistant", "Home Assistant"

    def __init__(self, saved=dict, transport=None, connecting=connect):
        """`saved()` gives {"url", "token", "verify_ssl"}, or {} when there's no Home Assistant."""
        super().__init__(saved, transport)
        self.connecting = connecting
        self.chosen: dict[str, dict] = {}   # entity -> {"device", "room", "floor"...}
        self.power: dict[str, str] = {}     # entity -> the sensor that says how much it's using
        self.lists_at = 0.0
        self.asked = 0
        self.url = ""

    def wants(self, one: Nearby) -> bool:
        """Nothing on the network is Home Assistant's own: it's asked about everything at once."""
        return False

    async def read(self, nearby: list[Nearby]) -> list[SmartThing]:
        """Every real thing it knows, with its name, its room and whether it's on."""
        self.problem, conf = "", self.saved()
        if not conf.get("url") or not conf.get("token"):
            self.chosen, self.power, self.rooms, self.where, self.called, self.lists_at = {}, {}, [], {}, {}, 0.0
            return []
        if conf["url"] != self.url:
            self.url, self.lists_at = conf["url"], 0.0
        # http:// becomes ws://, and https:// becomes wss://. It's at home, so never through a proxy.
        address = "ws" + conf["url"].removeprefix("http").rstrip("/") + "/api/websocket"
        async with asyncio.timeout(LONGEST):
            async with self.connecting(address, ssl=self._tls(address, conf), max_size=BIGGEST, open_timeout=10, close_timeout=2, proxy=None) as line:
                await self._sign_in(line, conf["token"])
                if time.time() - self.lists_at >= LISTS_EVERY:
                    states = await self._take_stock(line)
                else:
                    states = await self._states(line, {*self.chosen, *self.power.values()})
        addresses = {one.mac: one.address for one in nearby if one.mac}
        return [thing for entity in self.chosen if entity in states for thing in [self._thing(entity, states, addresses)]][:MOST]

    @staticmethod
    def _tls(address: str, conf: dict) -> ssl.SSLContext | None:
        """How careful to be about its certificate: as careful as the rest of Box Beacon is with this connection."""
        if not address.startswith("wss"):
            return None
        tls = ssl.create_default_context()
        if not conf.get("verify_ssl", True):
            tls.check_hostname, tls.verify_mode = False, ssl.CERT_NONE
        return tls

    # ------------------------------------------------------------------ the conversation
    async def _sign_in(self, line, token: str) -> None:
        """Say hello, and show the token."""
        self.asked = 0
        hello = json.loads(await line.recv())
        if hello.get("type") == "auth_required":
            await line.send(json.dumps({"type": "auth", "access_token": token}))
            hello = json.loads(await line.recv())
        if hello.get("type") != "auth_ok":
            raise RuntimeError("Home Assistant refused the token. Make a new long-lived token and save it in Settings.")

    async def _ask(self, line, what: str, **more):
        """Ask for one thing, and wait for the answer to it. Anything else that arrives meanwhile isn't for us."""
        self.asked += 1
        await line.send(json.dumps({"id": self.asked, "type": what, **more}))
        while True:
            answer = json.loads(await line.recv())
            if answer.get("id") == self.asked and answer.get("type") == "result":
                if not answer.get("success"):
                    raise LookupError((answer.get("error") or {}).get("message") or "Home Assistant wouldn't say")
                return answer.get("result")

    async def _states(self, line, entities: set[str]) -> dict[str, dict]:
        """How these entities are now: {entity: {"s": state, "a": {what it says about itself}, "lc": when it last changed}}."""
        if not entities:
            return {}
        await self._ask(line, "subscribe_entities", entity_ids=sorted(entities))
        while True:
            news = json.loads(await line.recv())
            if news.get("id") == self.asked and news.get("type") == "event":  # everything there is comes in the first one
                return (news.get("event") or {}).get("a") or {}

    async def _list(self, line, which: str) -> list:
        """One of its lists. An older Home Assistant hasn't got them all, and does without."""
        try:
            return await self._ask(line, f"config/{which}_registry/list") or []
        except LookupError:
            return []

    # ------------------------------------------------------------------ what's worth keeping
    async def _take_stock(self, line) -> dict[str, dict]:
        """Fetch the lists, choose what's a real thing, and find where each of them is. Returns the states that were looked at on the way."""
        shown = await self._ask(line, "config/entity_registry/list_for_display") or {}
        devices = {d["id"]: d for d in await self._list(line, "device") if not d.get("disabled_by")}
        floors = {f["floor_id"]: f for f in await self._list(line, "floor")}
        areas = {a["area_id"]: a for a in await self._list(line, "area")}
        room = lambda area: (tidy_name(area.get("name")), tidy_name(floors.get(area.get("floor_id"), {}).get("name")))  # noqa: E731
        self.rooms = [(*room(a), floors.get(a.get("floor_id"), {}).get("level")) for a in areas.values()]
        self.where = {mac: room(areas[d["area_id"]]) for d in devices.values() if d.get("area_id") in areas for mac in self._macs(d)}
        self.called = {mac: tidy_name(d["name_by_user"]) for d in devices.values() if d.get("name_by_user") for mac in self._macs(d)}

        maybe, sensors = {}, {}
        for e in shown.get("entities") or []:
            domain, own = e["ei"].split(".", 1)[0], e.get("di")
            if e.get("hb") or "ec" in e or e.get("pl") in COPIES:  # hidden, a setting, or only standing in for something else
                continue
            if domain == "sensor" and own in devices:
                sensors.setdefault(own, []).append(e["ei"])
            elif domain in KINDS and (own is None or own in devices):
                area = areas.get(e.get("ai") or devices.get(own, {}).get("area_id") or "", {})
                maybe[e["ei"]] = {"device": devices.get(own, {}), "kind": domain, "own_name": e.get("en") or "", "place": room(area) if area else ("", "")}
        on_same = {f["device"].get("id") for f in maybe.values()} - {None}
        states = await self._states(line, {*maybe, *(sensor for own in on_same for sensor in sensors.get(own, []))})
        self.chosen = {entity: facts for entity, facts in maybe.items() if entity in states and self._is_real(facts, states[entity].get("a") or {})}
        self.power = self._power_sensors(states, sensors)
        self.lists_at = time.time()
        return states

    @staticmethod
    def _macs(device: dict) -> list[str]:
        """The hardware addresses of a device, if it's on the network itself."""
        return [mac for kind, value in device.get("connections") or [] if kind == "mac" and (mac := tidy_mac(value))]

    @staticmethod
    def _is_real(facts: dict, says: dict) -> bool:
        """True for an entity that is a thing: not a group of others, and for a switch, not one of the little extras that come with something else."""
        if says.get("entity_id") or says.get("is_hue_group"):  # it lists its members, so it's a group
            return False
        device = facts["device"]
        called = {tidy_name(device.get(key)).casefold() for key in ("name_by_user", "name")} - {""}
        is_the_device = bool(device) and (not facts["own_name"] or tidy_name(says.get("friendly_name")).casefold() in called)
        return facts["kind"] != "switch" or says.get("device_class") in REAL_SWITCHES or is_the_device

    def _power_sensors(self, states: dict, sensors: dict[str, list[str]]) -> dict[str, str]:
        """Which sensor says how much each thing is using: the one on the same device, and with the same start to its name when there are several things on it."""
        found, sharing = {}, self._sharing()
        for entity, facts in self.chosen.items():
            own = facts["device"].get("id")
            says = {s: tidy_name((states[s].get("a") or {}).get("friendly_name")).casefold() for s in sensors.get(own, []) if s in states and (states[s].get("a") or {}).get("device_class") == "power"}
            if sharing.get(own, 1) > 1:
                called = tidy_name((states[entity].get("a") or {}).get("friendly_name")).casefold()
                says = {s: name for s, name in says.items() if called and name.startswith(called)}
            if says:
                found[entity] = min(says, key=lambda s: (len(says[s]), s))  # the plainest name: "Kettle power", not "Kettle power at its highest"
        return found

    def _sharing(self) -> dict[str, int]:
        """How many of the chosen things are on each device."""
        count: dict[str, int] = {}
        for facts in self.chosen.values():
            if own := facts["device"].get("id"):
                count[own] = count.get(own, 0) + 1
        return count

    def _thing(self, entity: str, states: dict, addresses: dict[str, str]) -> SmartThing:
        """One entity, as Box Beacon shows it."""
        facts, state = self.chosen[entity], states[entity]
        says, device, kind = state.get("a") or {}, facts["device"], facts["kind"]
        maker, model = tidy_maker(device.get("manufacturer")), tidy_name(device.get("model"))
        name = tidy_name(says.get("friendly_name"), entity.split(".", 1)[1].replace("_", " "))
        mac = next(iter(self._macs(device)), "")
        sensor = states.get(self.power.get(entity, ""), {})
        watts = number(sensor.get("s"))
        if watts is not None and (sensor.get("a") or {}).get("unit_of_measurement") == "kW":
            watts *= 1000
        return SmartThing(id=f"ha:{entity}", name=name, type=self._type(kind, says, maker, model, name), maker=maker, model=model, on=is_on(kind, state.get("s", ""), says),
                          answering=state.get("s") != NOT_THERE, mac=mac, address=addresses.get(mac, ""), room=facts["place"][0], floor=facts["place"][1],
                          watts=watts, since=number(state.get("lc")), one_of=self._sharing().get(device.get("id"), 1))

    @staticmethod
    def _type(kind: str, says: dict, maker: str, model: str, name: str) -> str:
        """The type to list it under."""
        if kind == "media_player":
            return "tv" if says.get("device_class") == "tv" else "speaker"
        if kind != "switch":
            return KINDS[kind]
        if says.get("device_class") == "outlet":
            return "plug"
        known = look_up(f"{maker} {model}")  # a model says whether it's a plug or a switch on the wall
        exact = known["type"] if known and in_iot(known["type"]) else REAL_SWITCHES.get(says.get("device_class"), "smartswitch")
        return light_by_name(name, exact) if exact == "smartswitch" else exact


# What can go wrong on the way, for app/smart_things.py to put into words.
TROUBLE = (WebSocketException, OSError, TimeoutError, RuntimeError, LookupError, ValueError)
