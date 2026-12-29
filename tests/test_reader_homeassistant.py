"""
Tests for reading names, rooms and what's on from Home Assistant (app/readers/homeassistant.py).

There's a pretend Home Assistant here, which talks over the same kind of live
connection as the real one. It has a bit of everything a real one has: lights,
plugs with a dozen entities each, groups, settings, and things that are hidden
or switched off.
"""

import asyncio
import json

import pytest
from websockets.asyncio.server import serve

from app.readers import HomeAssistantReader, Nearby
from app.readers.homeassistant import is_on, tidy_maker

FLOORS = [{"floor_id": "ground", "name": "Ground floor", "level": 0}, {"floor_id": "first", "name": "First floor", "level": 1}]
AREAS = [{"area_id": "open", "name": "Open office", "floor_id": "ground"}, {"area_id": "kitchen", "name": "Kitchen", "floor_id": "ground"}, {"area_id": "studio", "name": "Studio", "floor_id": "first"}, {"area_id": "yard", "name": "Yard", "floor_id": None}]


def device(ident: str, name: str, maker: str = "", model: str = "", area: str | None = None, mac: str = "", **more) -> dict:
    """One line of its list of devices."""
    return {"id": ident, "name": name, "name_by_user": None, "manufacturer": maker, "model": model, "area_id": area, "connections": [["mac", mac]] if mac else [], "disabled_by": None, **more}


DEVICES = [
    device("d-kettle", "Smart plug 1", "Meross", "mss310", "kitchen", "48:e1:e9:00:00:01", name_by_user="Kettle"),
    device("d-strip", "Bench strip", "TP-Link", "KP303", "studio", "50:c7:bf:00:00:02"),
    device("d-lamp", "Reception lamp", "Signify Netherlands B.V.", "LCA001", "open"),
    device("d-relay", "Extractor", "Shelly", "Shelly Plus 1", "kitchen", "a8:03:2a:b1:c2:03"),
    device("d-tv", "Meeting screen", "LG", "OLED55", "studio", "a8:23:fe:00:00:04"),
    device("d-heat", "Radiator", "Tado", "VA02", None),
    device("d-camera", "Door camera", "Hikvision", "DS-2CD", "yard", "bc:ad:28:00:00:05"),
    device("d-gone", "Old plug", "Meross", "mss110", "kitchen", disabled_by="user"),
]


def entity(ident: str, device_id: str | None = None, name: str | None = None, **more) -> dict:
    """One line of its list of entities, in the short names it uses there."""
    line = {"ei": ident, "pl": "demo", "lb": [], **more}
    return {**line, **({"di": device_id} if device_id else {}), **({"en": name} if name else {})}


ENTITIES = [
    entity("switch.kettle", "d-kettle"), entity("switch.kettle_child_lock", "d-kettle", "Child lock", ec=0), entity("switch.kettle_led", "d-kettle", "Status light"),
    entity("sensor.kettle_power", "d-kettle", "Power"), entity("sensor.kettle_power_peak", "d-kettle", "Highest power"), entity("sensor.kettle_signal", "d-kettle", "Signal", ec=1),
    entity("switch.strip_1", "d-strip", "Drill"), entity("switch.strip_2", "d-strip", "Lamp"), entity("sensor.strip_1_power", "d-strip", "Drill power"),
    entity("light.reception", "d-lamp"), entity("light.all_open_office", None, "Open office"), entity("light.hue_group", None, "Hue group"), entity("light.copy_of_extractor", None, "Copy", pl="switch_as_x"),
    entity("switch.extractor", "d-relay"), entity("media_player.screen", "d-tv"), entity("climate.radiator", "d-heat", ai="open"), entity("switch.camera_motion", "d-camera", "Motion detection"),
    entity("light.hidden", None, "Hidden", hb=True), entity("switch.old", "d-gone"), entity("fan.desk", None, "Desk fan", ai="studio"), entity("input_boolean.holiday", None, "Holiday"), entity("switch.not_there_at_all", None, "No state"),
]
SAYS = {
    "switch.kettle": ("on", {"friendly_name": "Kettle", "device_class": "outlet"}), "switch.kettle_child_lock": ("off", {"friendly_name": "Kettle Child lock"}), "switch.kettle_led": ("on", {"friendly_name": "Kettle Status light"}),
    "sensor.kettle_power": ("2.21", {"friendly_name": "Kettle Power", "device_class": "power", "unit_of_measurement": "kW"}), "sensor.kettle_power_peak": ("3", {"friendly_name": "Kettle Highest power", "device_class": "power", "unit_of_measurement": "kW"}),
    "switch.strip_1": ("off", {"friendly_name": "Bench strip Drill", "device_class": "outlet"}), "switch.strip_2": ("on", {"friendly_name": "Bench strip Lamp", "device_class": "outlet"}),
    "sensor.strip_1_power": ("0.0", {"friendly_name": "Bench strip Drill power", "device_class": "power", "unit_of_measurement": "W"}),
    "light.reception": ("on", {"friendly_name": "Reception lamp"}), "light.all_open_office": ("on", {"friendly_name": "Open office", "entity_id": ["light.reception"]}), "light.hue_group": ("on", {"friendly_name": "Hue group", "is_hue_group": True}),
    "light.copy_of_extractor": ("on", {"friendly_name": "Copy"}), "switch.extractor": ("unavailable", {"friendly_name": "Extractor"}), "media_player.screen": ("standby", {"friendly_name": "Meeting screen", "device_class": "tv"}),
    "climate.radiator": ("heat", {"friendly_name": "Radiator", "hvac_action": "idle"}), "switch.camera_motion": ("on", {"friendly_name": "Door camera Motion detection"}), "light.hidden": ("on", {"friendly_name": "Hidden"}),
    "fan.desk": ("on", {"friendly_name": "Desk fan"}),
}


class PretendHome:
    """Home Assistant's live connection. It only takes the right token, and only answers questions."""

    def __init__(self, floors: bool = True):
        """`floors` is False for one from before 2024, which had none."""
        self.floors, self.asked = floors, []

    async def talk(self, line):
        """One visit."""
        await line.send(json.dumps({"type": "auth_required", "ha_version": "2026.12.1"}))
        if json.loads(await line.recv()) != {"type": "auth", "access_token": "a-token"}:
            await line.send(json.dumps({"type": "auth_invalid", "message": "Invalid access token"}))
            return
        await line.send(json.dumps({"type": "auth_ok"}))
        lists = {"config/entity_registry/list_for_display": {"entity_categories": {"0": "config", "1": "diagnostic"}, "entities": ENTITIES}, "config/device_registry/list": DEVICES, "config/area_registry/list": AREAS}
        if self.floors:
            lists["config/floor_registry/list"] = FLOORS
        async for text in line:
            asked = json.loads(text)
            self.asked.append(asked["type"])
            if asked["type"] == "subscribe_entities":
                await line.send(json.dumps({"id": asked["id"], "type": "result", "success": True, "result": None}))
                await line.send(json.dumps({"id": asked["id"], "type": "event", "event": {"a": {e: {"s": SAYS[e][0], "a": SAYS[e][1], "c": "x", "lc": 1798500000.5} for e in asked["entity_ids"] if e in SAYS}}}))
            elif asked["type"] in lists:
                await line.send(json.dumps({"id": asked["id"], "type": "result", "success": True, "result": lists[asked["type"]]}))
            else:
                await line.send(json.dumps({"id": asked["id"], "type": "result", "success": False, "error": {"code": "unknown_command", "message": "Unknown command."}}))


def visit(home: PretendHome, saved: dict | None = None, times: int = 1, nearby=()):
    """Read from it, over a real connection on this machine. Returns the reader and what it found, by name."""
    async def go():
        """Open it, read it, close it."""
        async with serve(home.talk, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            reader = HomeAssistantReader(lambda: {"url": f"http://127.0.0.1:{port}", "token": "a-token", "verify_ssl": True} if saved is None else {**saved, "url": f"http://127.0.0.1:{port}"})
            for _ in range(times):
                things = await reader.read(list(nearby))
            await reader.close()
            return reader, {thing.name: thing for thing in things}
    return asyncio.run(go())


def test_only_real_things_are_kept():
    """A plug has a dozen entities, and one of them is the plug. Groups, copies, settings and hidden ones aren't things."""
    reader, got = visit(PretendHome())
    assert set(got) == {"Kettle", "Bench strip Drill", "Bench strip Lamp", "Reception lamp", "Extractor", "Meeting screen", "Radiator", "Desk fan"}
    kettle = got["Kettle"]
    assert (kettle.type, kettle.on, kettle.maker, kettle.model, kettle.room, kettle.floor, kettle.mac, kettle.watts, kettle.since) == ("plug", True, "Meross", "mss310", "Kitchen", "Ground floor", "48:e1:e9:00:00:01", 2210, 1798500000.5)
    assert (got["Bench strip Drill"].watts, got["Bench strip Lamp"].watts, got["Bench strip Drill"].one_of) == (0, None, 2)  # the sensor is the drill's, not the lamp's
    assert (got["Reception lamp"].type, got["Reception lamp"].maker) == ("light", "Philips Hue")
    assert (got["Extractor"].type, got["Extractor"].on, got["Extractor"].answering) == ("smartswitch", None, False)
    assert (got["Meeting screen"].type, got["Meeting screen"].on, got["Meeting screen"].floor) == ("tv", False, "First floor")
    assert (got["Radiator"].type, got["Radiator"].on, got["Radiator"].room) == ("heating", False, "Open office") and got["Desk fan"].room == "Studio"
    assert reader.rooms == [("Open office", "Ground floor", 0), ("Kitchen", "Ground floor", 0), ("Studio", "First floor", 1), ("Yard", "", None)]
    assert reader.where["bc:ad:28:00:00:05"] == ("Yard", "")  # the camera isn't a smart thing, but this says where it is


def test_the_lists_are_only_fetched_now_and_then():
    """After the first time, it's one short question about the ones that matter."""
    home = PretendHome()
    _, got = visit(home, times=3, nearby=[Nearby("192.168.1.61", "48:e1:e9:00:00:01", "Meross plug", "Meross", "plug")])
    assert home.asked.count("config/entity_registry/list_for_display") == 1 and home.asked.count("subscribe_entities") == 3 and len(got) == 8 and got["Kettle"].address == "192.168.1.61"
    assert set(home.asked) == {"config/entity_registry/list_for_display", "config/device_registry/list", "config/area_registry/list", "config/floor_registry/list", "subscribe_entities"}  # it only looks


def test_an_older_one_without_floors():
    """Rooms still count."""
    _, got = visit(PretendHome(floors=False))
    assert (got["Kettle"].room, got["Kettle"].floor) == ("Kitchen", "")


def test_the_wrong_token_and_none_at_all():
    """One says what to do. The other isn't a fault: plenty of offices have no Home Assistant."""
    with pytest.raises(RuntimeError, match="refused the token"):
        visit(PretendHome(), {"token": "an-old-one"})
    reader, got = visit(PretendHome(), {"token": ""})
    assert got == {} and not reader.problem


def test_on_means_what_a_person_would_mean():
    """A heater that's only waiting isn't on, and a speaker that isn't playing makes no difference to anyone."""
    assert [is_on("switch", state, {}) for state in ("on", "off", "unavailable", "unknown")] == [True, False, None, None]
    assert [is_on("climate", "heat", {"hvac_action": action}) for action in ("heating", "idle", "off")] == [True, False, False] and is_on("climate", "heat", {}) is True and is_on("climate", "off", {}) is False
    assert [is_on("media_player", state, {}) for state in ("playing", "idle", "off")] == [True, False, False] and is_on("media_player", "idle", {"device_class": "tv"}) is True
    assert is_on("vacuum", "docked", {}) is False and is_on("vacuum", "cleaning", {}) is True


def test_makers_go_by_the_same_name_everywhere():
    """Home Assistant has the name of the company. Everybody else has the one on the box."""
    assert [tidy_maker(name) for name in ("Signify Netherlands B.V.", "Allterco Robotics", "TP-Link", "Meross", "Acme Lighting Ltd", None)] == ["Philips Hue", "Shelly", "TP-Link", "Meross", "Acme Lighting Ltd", ""]
