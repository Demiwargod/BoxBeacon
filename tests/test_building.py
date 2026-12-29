"""
Tests for the building: its rooms, which room everything is in, and what the pages and the wall screen are told (app/building.py, app/floor_plans.py, app/api_building.py).
"""

import json
import time

import httpx
import pytest

from app.building import room_word
from app.floor_plans import HIGH, MOST_ROOMS, SHAPES, SMALLEST, USUAL_ROOMS, WIDE, lay_out, spread, tidy_room
from app.readers import SmartThing, meross, tplink
from app.readers.base import Nearby
from app.users import may
from tests.conftest import TOKEN_HEADER


# ------------------------------------------------------------------ the arithmetic
def on_top_of_each_other(rooms: list[dict]) -> list[tuple]:
    """Every two rooms that share any space."""
    return [(a["name"], b["name"]) for i, a in enumerate(rooms) for b in rooms[i + 1:] if a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]]


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("hall", [False, True])
def test_any_number_of_rooms_fits_any_shape(shape, hall):
    """Each is there once, big enough to be a room, on the sheet, and not on top of another."""
    for count in range(1, MOST_ROOMS + 1):
        names = [f"Room {n}" for n in range(count)]
        if hall:
            names[count // 2] = "Hall"
        for needs in (None, {name: 1 + n % 3 for n, name in enumerate(names)}):
            rooms = lay_out(names, shape, needs)
            assert sorted(r["name"] for r in rooms) == sorted(names) and not on_top_of_each_other(rooms), (shape, count)
            assert all(r["w"] >= SMALLEST and r["h"] >= SMALLEST and r["x"] >= 0 and r["y"] >= 0 and r["x"] + r["w"] <= WIDE and r["y"] + r["h"] <= HIGH for r in rooms), (shape, count)


def test_a_room_with_a_lot_in_it_gets_more_space():
    """And the hall goes down the middle."""
    rooms = {r["name"]: r for r in lay_out(USUAL_ROOMS, "oblong", {"Open office": 3})}
    assert rooms["Open office"]["w"] > 2 * rooms["Reception"]["w"] and (rooms["Hall"]["w"], rooms["Hall"]["y"]) == (24, 7)
    assert sum(r["w"] * r["h"] for r in lay_out(["Kitchen", "Studio", "Den"], "oblong")) == WIDE * HIGH and lay_out([], "l") == [] and len(lay_out(["Hall"])) == 1


def test_no_room_is_a_tall_sliver():
    """A name goes across, so a room has to be wide enough for one. It's the first plan anybody sees, and nobody drew it."""
    for count in range(2, 25):
        for names in ([f"Room {n}" for n in range(count)], [f"Room {n}" for n in range(count)] + ["Hall"]):
            rooms = lay_out(names)
            assert all(room["h"] <= 2 * room["w"] and room["w"] >= 3 for room in rooms), (count, [(r["name"], r["w"], r["h"]) for r in rooms])


def test_a_name_on_two_lines_has_nothing_on_top_of_it():
    """In a narrow room "Meeting room" goes on two lines, so the first picture is further down than under "Kitchen"."""
    first = {name: spread({"name": name, "x": 0, "y": 0, "w": 2.5, "h": 7}, things(3))[1][0]["y"] for name in ("Kitchen", "Meeting room")}
    assert first["Kitchen"] == 1.6 and first["Meeting room"] == 2.12


def test_a_room_stays_on_the_sheet():
    """However it was dragged. And what isn't a room at all is refused."""
    assert tidy_room({"x": -3, "y": 15.8, "w": 5.2, "h": 0.1}) == {"x": 0, "y": 14.5, "w": 5, "h": 1.5} and tidy_room({"x": 20, "y": 0, "w": 90, "h": 90}) == {"x": 0, "y": 0, "w": 24, "h": 16}
    for odd in ({}, {"x": "left", "y": 0, "w": 1, "h": 1}, {"x": float("nan"), "y": 0, "w": 4, "h": 4}, {"x": 1e9, "y": 0, "w": 4, "h": 4}):
        with pytest.raises(ValueError):
            tidy_room(odd)


def things(count: int, **more) -> list[dict]:
    """This many things, wherever they fit."""
    return [{"id": f"t{n}", "x": None, "y": None, "matters": False, **more} for n in range(count)]


@pytest.mark.parametrize("size", [(7, 7), (10, 7), (24, 2), (4, 3), (1.5, 1.5), (3, 7), (24, 16)])
def test_everything_in_a_room_is_inside_it(size):
    """Whatever the size and however many there are. If they don't all fit, it says how many more there are."""
    room = {"name": "Meeting room", "x": 3, "y": 2, "w": size[0], "h": size[1]}
    for count in (0, 1, 2, 3, 5, 8, 13, 30, 200):
        how, places, more = spread(room, things(count))
        named = [p for p in places if p["id"]]
        assert len(named) + more == count and (more > 0) == any(not p["id"] for p in places), (size, count)
        assert all(3 <= p["x"] <= 3 + size[0] and 2 <= p["y"] <= 2 + size[1] for p in places), (size, count, how)
        assert len({(p["x"], p["y"]) for p in places}) == len(places)
    assert spread(room, things(200, matters=False)[:-1] + [{"id": "bad", "x": None, "y": None, "matters": True}])[1][0]["id"] in ("bad", "", "t0")


def test_names_are_shown_when_there_is_room_for_them():
    """A name under each, a name beside each when it's low or there are more, and only pictures in a crowded one. What's wrong is never the one left out."""
    office, hall = {"name": "Office", "x": 0, "y": 0, "w": 10, "h": 7}, {"name": "Hall", "x": 0, "y": 7, "w": 24, "h": 2}
    assert [spread(office, things(n))[0] for n in (1, 4, 8, 9)] == ["named", "named", "beside", "small"] and [spread(hall, things(n))[0] for n in (1, 4, 9)] == ["beside", "beside", "small"]
    kitchen = {"name": "Kitchen", "x": 0, "y": 0, "w": 6, "h": 3.5}  # in a plan with sixteen rooms on a floor
    how, places, _ = spread(kitchen, things(2))
    assert (how, [(p["x"], p["y"], p["w"]) for p in places]) == ("beside", [(3.1, 1.52, 5.6), (3.1, 2.77, 5.6)]) and spread(kitchen, things(3))[0] == "small"  # one under the other, in line with the room's name
    crowd = things(60) + [{"id": "broken", "x": None, "y": None, "matters": True}]
    how, places, more = spread(office, crowd)
    assert how == "small" and more > 0 and "broken" in {p["id"] for p in places}
    how, places, _ = spread(office, [*things(2), {"id": "put", "x": 9.9, "y": 6.9, "matters": False}])
    assert {p["id"]: (p["x"], p["y"]) for p in places}["put"] == (9.5, 6.5)  # where somebody put it, but not in the wall


@pytest.mark.parametrize("name, room", [
    ("Kitchen radio", "Kitchen"), ("Stock room light", "Stock room"), ("Main office printer", "Main office"), ("meeting room 2 screen", "Meeting room 2"), ("Workshop Wi-Fi", "Workshop"), ("Yard camera", "Yard"),
    ("Fan heater", ""), ("File server", ""), ("Main switch", ""), ("Kettle", ""), ("", ""), ("Room", ""), ("Upstairs landing lamp", "Upstairs landing"), ("Bike store light", "Bike store"), ("Office 365", "Office"),
    ("Play Store", ""), ("Bar chart PC", "Bar"), ("Mushroom lamp", ""), ("Barcode scanner", "")])
def test_rooms_are_found_in_names(name, room):
    """The way somebody would write them on a plan."""
    assert room_word(name) == room


# ------------------------------------------------------------------ the whole of it
HOME = [("Reception lamp", "light", True, "Reception"), ("Front sign", "plug", True, "Reception"), ("Desk lamps", "light", False, "Open office"), ("Fan heater", "plug", True, "Open office"), ("Kettle", "plug", False, "Kitchen"), ("Fridge", "plug", True, "Kitchen"),
        ("Studio lights", "light", True, "Studio"), ("Yard light", "light", False, "")]


def smart_things(now: float) -> dict:
    """What an office with Home Assistant has, and two Meross plugs it doesn't know about."""
    floor = {"Studio": "First floor"}
    home = [SmartThing(f"ha:{n}", name, kind, "Meross" if kind == "plug" else "Philips Hue", on=on, room=room, floor=floor.get(room, "Ground floor") if room else "", mac=f"48:e1:e9:00:01:{n:02x}", address=f"192.168.90.{10 + n}", source="homeassistant", since=now - 600)
            for n, (name, kind, on, room) in enumerate(HOME)]
    return {"homeassistant": home, "shelly": [], "hue": [], "tplink": [],
            "meross": [SmartThing("meross:a:0", "Kitchen radio", "plug", "Meross", on=True, watts=9, mac="48:e1:e9:00:02:01", address="192.168.90.31", source="meross"), SmartThing("meross:b:0", "Compressor", "plug", "Meross", on=False, mac="48:e1:e9:00:02:02", address="192.168.90.32", source="meross")]}


@pytest.fixture
def plan(client, auth):
    """Box Beacon with those things on its network. Everything is as it was before when the test is over."""
    from app import main
    smart, kept = main.smart, {key: json.loads(json.dumps(main.settings.values[key])) for key in ("building", "smart", "watch", "device_types", "wall")}

    class Plan:
        """The pages, and the things behind them."""
        app = main

        def look(self, found=None, now=None):
            """Read everything once more."""
            now = now or time.time()
            for reader in smart.readers:
                smart.answered[reader.key] = now
            smart.readers[0].rooms = [("Reception", "Ground floor", 0), ("Open office", "Ground floor", 0), ("Kitchen", "Ground floor", 0), ("Studio", "First floor", 1), ("Toilets", "Ground floor", 0)]
            smart._take_in(found or smart_things(now), now)
            main.building.changed()
            main.network.changed()

        def get(self) -> dict:
            """The Building page, with everything by its name."""
            main.building.changed()
            view = client.get("/api/building", headers=auth).json()
            return {**view, "by_name": {thing["name"]: thing for thing in view["things"]}}

        def rooms(self, view=None) -> dict:
            """Which room each thing is in, by name."""
            view = view or self.get()
            names = {room["id"]: room["name"] for floor in view["floors"] for room in floor["rooms"]}
            return {name: names.get(thing["at"], "") for name, thing in view["by_name"].items()}

        def send(self, method, path, body=None, code=200, headers=None):
            """Press a button. Returns the answer."""
            reply = client.request(method, path, headers=headers or auth, json=body)
            assert reply.status_code == code, reply.text
            return reply.json()

    others = dict(main.store.devices)  # other tests leave things behind, whose names have rooms in them
    main.store.devices.clear()
    for reader in smart.readers:
        reader.found, reader.locked = [], {}
    one = Plan()
    one.look()
    yield one
    for ident in list(smart.things):
        smart.forget(ident)
    smart.readers[0].rooms, smart.readers[0].where, smart.answered = [], {}, {}
    main.settings.values.update(kept)
    main.store.devices.clear()
    main.store.devices.update(others)
    main.building.changed()
    main.network.changed()


def test_a_plan_makes_itself_from_the_names_there_are(plan):
    """Nobody has drawn anything, and everything that says where it is has a room already."""
    view = plan.get()
    assert view["draft"] and [floor["name"] for floor in view["floors"]] == ["Ground floor", "First floor", "Outside"]
    assert {room["name"] for room in view["floors"][0]["rooms"]} == {"Reception", "Open office", "Kitchen"}  # the toilets have nothing in them
    rooms = plan.rooms(view)
    assert rooms["Reception lamp"] == "Reception" and rooms["Kitchen radio"] == "Kitchen" and rooms["Yard light"] == "Yard" and rooms["Studio lights"] == "Studio" and rooms["Compressor"] == ""
    by_name = view["by_name"]
    assert by_name["Kettle"]["why"] == "Home Assistant has it in Kitchen" and by_name["Kitchen radio"]["why"] == "Its name says Kitchen" and view["loose"] == [by_name["Compressor"]["key"]]
    assert view["rooms_named"] == ["Toilets"]
    ground = view["floors"][0]
    assert (ground["count"], ground["on"]) == (7, 5) and {room["name"] for room in ground["rooms"] if room["lit"]} == {"Reception"}  # a plug that's on lights nothing
    assert {spot["id"] for spot in ground["spots"]} == {by_name[n]["key"] for n in ("Reception lamp", "Front sign", "Desk lamps", "Fan heater", "Kettle", "Fridge", "Kitchen radio")}


def test_one_room_by_itself_is_not_a_plan(plan):
    """It'd be a box with everything in it. The page asks for the shape instead."""
    for ident in list(plan.app.smart.things):
        plan.app.smart.forget(ident)
    plan.look({"homeassistant": [], "meross": [SmartThing("meross:a:0", "Kitchen radio", "plug", source="meross", on=True)], "shelly": [], "hue": [], "tplink": []})
    view = plan.get()
    assert view["floors"] == [] and not view["draft"] and view["rooms_named"] == ["Kitchen", "Open office", "Reception", "Studio", "Toilets"]
    menu = plan.app.building.menu()
    assert menu["loose"] == 0 and menu["smart"] == [{"type": "plug", "maker": "", "count": 1, "bad": 0, "down": False, "name": "Kitchen radio", "device": ""}]


def test_what_a_person_says_wins(plan):
    """And from then on the plan is theirs: its rooms don't move, whatever turns up."""
    view = plan.get()
    kitchen = next(room for room in view["floors"][0]["rooms"] if room["name"] == "Kitchen")
    key = view["by_name"]["Compressor"]["key"]
    after = plan.send("PUT", "/api/building/places", {"places": [{"id": key, "room": kitchen["id"]}, {"id": view["by_name"]["Fridge"]["key"], "room": view["floors"][1]["rooms"][0]["id"], "x": 1.234, "y": 900}, {"id": view["by_name"]["Front sign"]["key"], "room": ""}]})
    assert not after["draft"] and after["floors"][0]["rooms"][0]["x"] == view["floors"][0]["rooms"][0]["x"]
    rooms, by_name = plan.rooms(), plan.get()["by_name"]
    assert (rooms["Compressor"], rooms["Fridge"], rooms["Front sign"]) == ("Kitchen", "Studio", "") and by_name["Fridge"]["by_hand"] and by_name["Fridge"]["why"] == "Put here by hand"
    assert plan.get()["off"] == [by_name["Front sign"]["key"]] and plan.get()["loose"] == []
    spot = next(spot for spot in after["floors"][1]["spots"] if spot["id"] == by_name["Fridge"]["key"])
    assert (spot["x"], spot["y"]) == (1.23, after["floors"][1]["rooms"][0]["h"] - .5)
    plan.send("PUT", "/api/building/places", {"places": [{"id": by_name["Fridge"]["key"], "auto": True}, {"id": by_name["Front sign"]["key"], "auto": True}]})
    assert plan.rooms()["Fridge"] == "Kitchen" and plan.rooms()["Front sign"] == "Reception"


def test_nonsense_is_refused_and_changes_nothing(plan):
    """A room that's gone, a thing that's gone, and places that aren't places."""
    view = plan.get()
    key, room = view["by_name"]["Kettle"]["key"], view["floors"][0]["rooms"][0]["id"]
    for odd in ([], ["x"], [{"id": "nobody", "room": room}], [{"id": key, "room": "nowhere"}], [{"id": key, "room": room, "x": "left", "y": 1}], [{"id": key, "room": room, "x": 1}], [{"id": key, "room": room, "x": 1e9, "y": 0}], [{"id": key, "room": room}, {"id": "nobody", "room": room}]):
        plan.send("PUT", "/api/building/places", {"places": odd}, 400)
    plan.send("PUT", "/api/building/places", {"places": "all"}, 400)
    assert plan.app.settings.values["building"]["places"] == {}
    good = {"name": "Kitchen", "x": 0, "y": 0, "w": 5, "h": 5}
    for odd in (None, [], "x", [{"name": "Ground floor"}], [{"name": "", "rooms": []}], [{"name": "Ground floor", "rooms": [{**good, "name": ""}]}], [{"name": "Ground floor", "rooms": [{"name": "Kitchen"}]}], [{"name": "G", "rooms": []}, {"name": "g", "rooms": []}],
                [{"name": "G", "rooms": [good] * (MOST_ROOMS + 1)}], [{"name": f"F{n}", "rooms": []} for n in range(13)]):
        plan.send("PUT", "/api/building/floors", {"floors": odd}, 400)
    assert plan.app.settings.values["building"]["floors"] == [] and plan.get()["draft"]


def test_drawing_it(plan):
    """What was drawn is what's kept, tidied. A room keeps its id when it's renamed, so what was put in it stays there."""
    view = plan.get()
    floors = [{"id": f["id"], "name": f["name"], "scale": 2, "rooms": [{k: r[k] for k in ("id", "name", "x", "y", "w", "h")} for r in f["rooms"]]} for f in view["floors"]]
    kitchen = next(room for room in floors[0]["rooms"] if room["name"] == "Kitchen")
    plan.send("PUT", "/api/building/places", {"places": [{"id": view["by_name"]["Compressor"]["key"], "room": kitchen["id"]}]})
    kitchen.update(name="  Tea \n point ", x=1.26, w=400)
    floors[0]["rooms"].append({"id": "<script>", "name": "Toilets", "x": 0, "y": 0, "w": 3, "h": 3})
    floors[0]["scale"] = 3
    after = plan.send("PUT", "/api/building/floors", {"floors": floors})
    assert [f["scale"] for f in after["floors"]] == [1, 2, 2]
    tea = next(room for room in after["floors"][0]["rooms"] if room["id"] == kitchen["id"])
    assert (tea["name"], tea["x"], tea["w"]) == ("Tea point", 0, 24) and after["floors"][0]["rooms"][-1]["id"] == "toilets"
    rooms = plan.rooms()
    assert rooms["Compressor"] == "Tea point" and rooms["Kettle"] == "" and plan.get()["by_name"]["Kettle"]["why"] == "Home Assistant has it in Kitchen, which isn't on the plan" and plan.get()["by_name"]["Kettle"]["wants"] == "Kitchen"
    after = plan.send("POST", "/api/building/rooms", {"name": "Kitchen", "floor": after["floors"][1]["id"]})  # one press puts it on the plan, in some free space
    assert plan.rooms()["Kettle"] == "Kitchen" and not on_top_of_each_other(after["floors"][1]["rooms"])
    plan.send("POST", "/api/building/rooms", {"name": "kitchen"}, 400)
    plan.send("DELETE", "/api/building/floors")
    assert plan.get()["draft"] and plan.app.settings.values["building"] == {"floors": [], "places": {}}


def test_starting_with_a_shape(plan):
    """The rooms come back laid out, and nothing is saved until somebody says so."""
    rooms = plan.send("POST", "/api/building/shape", {"shape": "l", "names": ["Kitchen", "Hall", "Kitchen", "Reception"]})["rooms"]
    assert sorted(r["name"] for r in rooms) == ["Hall", "Kitchen", "Reception"] and plan.get()["draft"]
    plan.send("POST", "/api/building/shape", {"shape": "star", "names": ["Kitchen"]}, 400)
    plan.send("POST", "/api/building/shape", {"shape": "l", "names": [""]}, 400)


def test_a_full_floor_still_takes_another_room(plan):
    """In the middle, to be moved."""
    plan.send("PUT", "/api/building/floors", {"floors": [{"name": "Ground floor", "rooms": [{"name": "Barn", "x": 0, "y": 0, "w": 24, "h": 16}]}]})
    after = plan.send("POST", "/api/building/rooms", {"name": "Tack room"})
    assert (after["floors"][0]["rooms"][1]["x"], after["floors"][0]["rooms"][1]["w"]) == (10, 4)


def test_weak_signs_are_only_suggested(plan, office):
    """The label on its port, a word it shares with one room, or the access point it's on: it asks before it believes those."""
    main, view = plan.app, plan.get()
    plan.send("PUT", "/api/building/floors", {"floors": [{"id": f["id"], "name": f["name"], "rooms": [*f["rooms"], *([{"name": "Meeting room", "x": 0, "y": 0, "w": 5, "h": 5}] if n == 0 else [])]} for n, f in enumerate(view["floors"])]})
    main.network.port_label, before = (lambda switch, port: "Kitchen 3"), main.network.port_label
    try:
        found = plan.get()["by_name"]
        assert found["Print server"]["at"] == "" and "labelled Kitchen 3" in found["Print server"]["why"] and found["Print server"]["guess"].endswith("kitchen")
    finally:
        main.network.port_label = before
    now = time.time()
    plan.look({**smart_things(now), "meross": [SmartThing("meross:m:0", "Meeting lights", "light", on=True, source="meross"), SmartThing("meross:o:0", "Some gadget", "plug", on=True, source="meross")]}, now)
    found = plan.get()["by_name"]
    assert (found["Meeting lights"]["at"], found["Meeting lights"]["why"]) == ("", "Its name sounds like Meeting room") and found["Some gadget"]["why"] == "" and found["Some gadget"]["guess"] == ""


def test_guesses_in_one_room_each_have_a_space(plan):
    """The page that asks shows them in that room by themselves. None is on top of another, and they aren't on the floor until somebody says yes."""
    view, now = plan.get(), time.time()
    plan.send("PUT", "/api/building/floors", {"floors": [{"id": f["id"], "name": f["name"], "rooms": [*f["rooms"], *([{"name": "Meeting room", "x": 0, "y": 0, "w": 7, "h": 7}] if n == 0 else [])]} for n, f in enumerate(view["floors"])]})
    plan.look({**smart_things(now), "meross": [SmartThing(f"meross:{name}:0", f"Meeting {name}", "plug", on=True, source="meross") for name in ("screen", "camera", "urn")]}, now)
    ground, other, _ = plan.get()["floors"]
    (guess,), room = ground["guesses"], next(r for r in ground["rooms"] if r["name"] == "Meeting room")
    assert guess["room"] == room["id"] and (guess["how"], guess["more"], len(guess["spots"])) == ("named", 0, 3) and other["guesses"] == [] and room["count"] == 0
    spots = guess["spots"]
    assert all(abs(a["x"] - b["x"]) >= (a["w"] + b["w"]) / 2 or abs(a["y"] - b["y"]) > 2 for n, a in enumerate(spots) for b in spots[n + 1:])
    assert not {spot["id"] for spot in spots} & {spot["id"] for spot in ground["spots"]}


def test_the_same_room_on_two_floors(plan):
    """"Toilets fan" could be in either, so it asks. "First floor toilets fan" couldn't."""
    room = {"x": 0, "y": 0, "w": 5, "h": 5}
    plan.send("PUT", "/api/building/floors", {"floors": [{"name": "Ground floor", "rooms": [{"name": "Toilets", **room}]}, {"name": "First floor", "rooms": [{"name": "Toilets", **room}]}]})
    now = time.time()
    plan.look({**smart_things(now), "meross": [SmartThing("meross:1:0", "Toilets fan", "plug", on=True, source="meross"), SmartThing("meross:2:0", "First floor toilets heater", "plug", on=True, source="meross")],
               "homeassistant": [SmartThing("ha:x", "Extractor", "plug", on=True, room="Toilets", floor="First floor", source="homeassistant"), SmartThing("ha:y", "Hand dryer", "plug", on=True, room="Toilets", source="homeassistant")]}, now)
    view = plan.get()
    first = view["floors"][1]["rooms"][0]["id"]
    assert view["by_name"]["Toilets fan"]["at"] == "" and view["by_name"]["Toilets fan"]["guess"] and view["by_name"]["First floor toilets heater"]["at"] == first and view["by_name"]["Extractor"]["at"] == first and view["by_name"]["Hand dryer"]["at"]


def test_something_that_is_watched_and_smart_is_there_once(plan, client, auth):
    """Its name is the one a person gave it, and what's on comes from its maker. One that only had a made-up name gets its real one."""
    main = plan.app
    main.settings.values["watch"]["checks"] = [{"id": "w-1", "name": "Meross smart plug 01:03", "host": "192.168.90.13", "mac": "48:e1:e9:00:01:03"}, {"id": "w-2", "name": "Tea fridge", "host": "192.168.90.15", "mac": "48:e1:e9:00:01:05"}]
    assert main.settings.rename_checks(main.smart.names(), {}) == ["Fan heater"] and [c["name"] for c in main.settings.values["watch"]["checks"]] == ["Fan heater", "Tea fridge"]
    from app.models import Check, Device, Status
    for ident, name, mac, status in (("w-1", "Fan heater", "48:e1:e9:00:01:03", Status.OK), ("w-2", "Tea fridge", "48:e1:e9:00:01:05", Status.OK)):
        main.store.upsert(Device(id=f"watched:added:{ident}", name=name, category="ping", source="watched:added", checks=[Check("Connection", status, "Answering")], info={"IP": "192.168.90.13", "MAC": mac}))
        main.settings.values["device_types"]["assign"][f"watched:added:{ident}"] = "plug"
    main.network.changed()
    found = plan.get()["by_name"]
    assert "Fridge" not in found and (found["Tea fridge"]["on"], found["Tea fridge"]["device"], found["Tea fridge"]["through"], found["Tea fridge"]["icon"]) == (True, "watched:added:w-2", "Home Assistant", "appliance")
    assert found["Fan heater"]["device"] == "watched:added:w-1" and plan.rooms()["Tea fridge"] == "Kitchen" and len(found) == len(plan.get()["things"])
    plan.send("PUT", "/api/building/names", {"id": found["Tea fridge"]["key"], "name": "Milk fridge"})
    assert "Milk fridge" in plan.get()["by_name"] and main.settings.rename_checks(main.smart.names(), {"48:e1:e9:00:01:05": "Milk fridge"}) == ["Milk fridge"]
    plan.send("PUT", "/api/building/names", {"id": found["Tea fridge"]["key"], "name": ""})
    assert "Tea fridge" in plan.get()["by_name"]
    plan.send("PUT", "/api/building/names", {"id": "nobody", "name": "X"}, 400)
    plan.send("PUT", "/api/building/names", {"id": found["Tea fridge"]["key"], "name": "x" * 41}, 400)


def test_where_a_thing_is_outlives_its_maker(plan):
    """It's kept by hardware address, so it's still in the right room when Home Assistant takes over from the maker's own reader."""
    view = plan.get()
    studio = view["floors"][1]["rooms"][0]["id"]
    plan.send("PUT", "/api/building/places", {"places": [{"id": view["by_name"]["Compressor"]["key"], "room": studio}]})
    now, found = time.time(), smart_things(time.time())
    taken = found["meross"].pop()
    found["homeassistant"].append(SmartThing("ha:switch.compressor", taken.name, "plug", "Meross", on=True, mac=taken.mac, source="homeassistant"))
    plan.look(found, now)
    assert plan.rooms()["Compressor"] == "Studio" and "meross:b:0" not in plan.app.smart.things


def test_the_menu_and_new_devices(plan, client, auth):
    """The menu has the floors, how many haven't a room, and each make. What can be read isn't listed as something new as well."""
    main = plan.app
    plan.get()
    menu = client.get("/api/state", headers=auth).json()["menu"]["building"]
    assert [(f["name"], f["count"], f["attention"]) for f in menu["floors"]] == [("Ground floor", 7, 0), ("First floor", 1, 0), ("Outside", 1, 0)] and menu["loose"] >= 1
    assert {(m["type"], m["maker"], m["count"], m["bad"]) for m in menu["smart"]} == {("plug", "Meross", 6, 0), ("light", "Philips Hue", 4, 0)}
    main.scan._found("192.168.90.31", "Meross_Smart_Plug", {80}, time.time())
    main.scan._found("192.168.90.77", "Epson printer", {9100}, time.time())
    try:
        new = {item["address"] for item in client.get("/api/scan", headers=auth).json()["new"]}
        assert "192.168.90.77" in new and "192.168.90.31" not in new
        main.settings.values["smart"]["on"] = False
        assert "192.168.90.31" in {item["address"] for item in client.get("/api/scan", headers=auth).json()["new"]}
    finally:
        main.scan.db.execute("DELETE FROM found WHERE address LIKE '192.168.90.%'")
        main.scan.db.commit()


def test_what_is_asked_who_it_is(plan, client):
    """Everything with an address on this network, whether it's watched, found by the scan, or was read before and is off just now."""
    main = plan.app
    main.scan._found("192.168.90.88", "shellyplugsg3", {80}, time.time())
    try:
        near = {one.address: one for one in main.things_nearby()}
        assert near["192.168.90.88"].name == "shellyplugsg3" and (near["192.168.90.32"].mac, near["192.168.90.32"].maker) == ("48:e1:e9:00:02:02", "Meross")
        assert all(isinstance(one, Nearby) for one in near.values()) and [main.is_private(a) for a in ("10.1.2.3", "8.8.8.8", "nas.local", "")] == [True, False, False, False]
    finally:
        main.scan.db.execute("DELETE FROM found WHERE address = '192.168.90.88'")
        main.scan.db.commit()


# ------------------------------------------------------------------ the makes
def test_signing_in_to_meross(plan, monkeypatch):
    """The names and the key are kept, the password isn't anywhere, and taking the sign-in away takes its things with it."""
    async def account(email, password, code="", transport=None):
        """A pretend account."""
        if password != "correct horse":
            raise meross.NeedsPerson("That's not the right email or password.")
        return {"key": "a-very-secret-key", "things": {"48:e1:e9:00:02:01": {"uuid": "u", "name": "Kitchen radio", "model": "mss310", "parts": [""]}}}

    async def nothing():
        """Nothing is asked on this network."""
    monkeypatch.setattr("app.api_building.meross.sign_in", account)
    monkeypatch.setattr(plan.app.smart, "read", lambda *_: nothing())
    assert plan.send("POST", "/api/makes/meross", {"email": "sam@example.com"}, 400)["detail"] == "Type the password first."
    assert "right email" in plan.send("POST", "/api/makes/meross", {"email": "sam@example.com", "password": "wrong"}, 400)["detail"]
    view = plan.send("POST", "/api/makes/meross", {"email": "sam@example.com", "password": "correct horse"})
    make = next(m for m in view["makes"] if m["key"] == "meross")
    assert make["connected"] and make["read"] == 2 and make["through_home"] == 4 and {n["name"] for n in make["names"]} == {"Kitchen radio", "Compressor"}
    everything = json.dumps(view) + plan.app.settings.path.read_text(encoding="utf-8")
    assert "correct horse" not in everything and "sam@example.com" not in everything and "a-very-secret-key" not in json.dumps(view)
    backup = plan.app.settings.backup_markdown("1", 0, {})
    assert "a-very-secret-key" not in backup and "Meross key: saved" in backup
    line = plan.app.changes.listing()[0]
    assert line["what"] == "Fetched the names of Meross things" and "horse" not in json.dumps(line)
    plan.send("DELETE", "/api/makes/meross")
    assert plan.app.settings.values["smart"]["meross"] == {} and "Kitchen radio" not in plan.get()["by_name"]
    plan.send("DELETE", "/api/makes/homeassistant", code=404)


def test_a_tapo_sign_in_that_none_of_them_takes_is_not_kept(plan, monkeypatch):
    """Or people would think it had worked."""
    reader, older = plan.app.smart.reader("tplink"), [1, 0]

    async def refused(*_):
        """The only newer one says it's the wrong one. The second time, there are two of them and the other takes it."""
        reader.found, reader.locked, reader.older = [Nearby("192.168.90.40", name="P110"), Nearby("192.168.90.41", name="HS100")], {"192.168.90.40": tplink.WRONG}, older.pop(0)
    monkeypatch.setattr(plan.app.smart, "read", refused)
    try:
        assert "None of them took" in plan.send("POST", "/api/makes/tplink", {"email": "Sam@example.com", "password": "wrong"}, 400)["detail"] and plan.app.settings.values["smart"]["tplink"] == {}
        view = plan.send("POST", "/api/makes/tplink", {"email": "Sam@example.com", "password": "correct horse"})
        make = next(m for m in view["makes"] if m["key"] == "tplink")
        assert make["connected"] and make["locked"] == [{"name": "P110", "address": "192.168.90.40", "why": tplink.WRONG}]
        assert plan.app.settings.values["smart"]["tplink"] == tplink.mix("Sam@example.com", "correct horse") and "horse" not in plan.app.settings.path.read_text(encoding="utf-8")
    finally:
        reader.found, reader.locked, reader.older = [], {}, 0


def test_the_button_on_a_hue_bridge(plan, monkeypatch):
    """Nothing is kept until it has been pressed. The key is kept by the bridge's hardware address, as its other one can change."""
    reader, pressed = plan.app.smart.reader("hue"), []

    async def nothing(*_):
        """Nothing is asked on this network."""

    async def pair(client, address):
        """A pretend bridge."""
        if not pressed:
            raise meross.NeedsPerson("Press the round button on the Hue Bridge.")
        return "a-key"
    monkeypatch.setattr(plan.app.smart, "read", nothing)
    monkeypatch.setattr("app.api_building.hue.pair", pair)
    assert "no Hue Bridge" in plan.send("POST", "/api/makes/hue", {}, 400)["detail"]
    reader.found = [Nearby("192.168.90.50", "ec:b5:fa:00:00:01", "Philips-hue", "Philips Hue", "hub")]
    try:
        assert "round button" in plan.send("POST", "/api/makes/hue", {}, 400)["detail"] and plan.app.settings.values["smart"]["hue"] == {}
        pressed.append(True)
        view = plan.send("POST", "/api/makes/hue", {})
        assert plan.app.settings.values["smart"]["hue"] == {"bridges": {"ec:b5:fa:00:00:01": "a-key"}} and "a-key" not in json.dumps(view)
        assert next(m for m in view["makes"] if m["key"] == "hue")["bridges"] == [{"name": "Philips-hue", "address": "192.168.90.50", "connected": True}]
    finally:
        reader.found = []


def test_leaving_smart_things_alone(plan, monkeypatch):
    """One switch, and they're off every page."""
    async def nothing(*_):
        """Nothing is asked on this network."""
    monkeypatch.setattr(plan.app.smart, "read", nothing)
    assert plan.send("PUT", "/api/makes", {"on": False})["on"] is False and "Kettle" not in plan.get()["by_name"]
    plan.send("PUT", "/api/makes", {"on": "maybe"}, 400)
    assert plan.send("PUT", "/api/makes", {"on": True})["on"] is True and "Kettle" in plan.get()["by_name"]


def test_who_may_do_what():
    """Everyone can look. Writing down where things are is for power users too. The plan, and everything about the makes, is for admins."""
    assert may("reader", "GET", "/api/building") and not may("reader", "PUT", "/api/building/places") and may("power", "PUT", "/api/building/places") and may("power", "PUT", "/api/building/names")
    for method, path in (("PUT", "/api/building/floors"), ("DELETE", "/api/building/floors"), ("POST", "/api/building/rooms"), ("GET", "/api/makes"), ("POST", "/api/makes/meross"), ("DELETE", "/api/makes/hue")):
        assert not may("power", method, path) and not may("reader", method, path) and may("admin", method, path)


# ------------------------------------------------------------------ the wall screen
def test_the_wall_is_only_told_names_what_is_on_and_colours(plan):
    """Anybody can see a wall screen, so nothing else about anything is in what it's sent."""
    from app.wall import short_key
    floors = plan.app.building.for_the_wall(short_key)
    assert [floor["name"] for floor in floors] == ["Ground floor", "First floor", "Outside"]
    lamp = next(spot for spot in floors[0]["spots"] if spot["name"] == "Reception lamp")
    assert set(lamp) == {"x", "y", "w", "room", "key", "name", "icon", "group", "stage", "on", "long"} and next(r["name"] for r in floors[0]["rooms"] if r["id"] == lamp["room"]) == "Reception"
    assert set(floors[0]["rooms"][0]) == {"id", "name", "x", "y", "w", "h", "how", "more", "lit"}
    text = json.dumps(floors)
    for private in ("48:e1", "192.168", "ha:", "meross:", "Meross", "watts", "since", "Home Assistant"):
        assert private not in text, private


def test_a_report_from_an_agent_puts_a_machine_on_the_plan(plan, client, auth):
    """Computers and servers are in the building as well. A phone or a website isn't."""
    client.post("/api/agent/report", headers=TOKEN_HEADER, json={"id": "studio-server", "name": "Studio server", "type": "linux", "metrics": {"cpu_percent": 4, "mem_percent": 40}, "disks": []})
    try:
        found = plan.get()
        thing = found["by_name"]["Studio server"]
        assert plan.rooms(found)["Studio server"] == "Studio" and (thing["group"], thing["on"], thing["stage"], thing["kind"]) == ("kit", None, "ok", "Servers")
        plan.send("PUT", "/api/notes/agent:studio-server", {"place": "Kitchen, on top of the fridge", "note": ""})
        assert plan.rooms()["Studio server"] == "Studio"  # its own name says more
    finally:
        client.delete("/api/devices/agent:studio-server", headers=auth)


def test_makers_are_asked_with_a_real_client_but_never_from_a_test(plan):
    """The transport a test puts in its place is the only way out."""
    asked = []

    def away(request):
        """Meross isn't there today."""
        asked.append(str(request.url))
        return httpx.Response(503)
    plan.app.smart.reader("meross").to_makers = httpx.MockTransport(away)
    try:
        assert "Couldn't reach Meross" in plan.send("POST", "/api/makes/meross", {"email": "sam@example.com", "password": "x"}, 400)["detail"] and asked == ["https://iotx-eu.meross.com/v1/Auth/signIn"]
    finally:
        plan.app.smart.reader("meross").to_makers = None


def test_a_new_name_does_not_take_something_out_of_its_room(plan):
    """The name it came with still says where it is, unless the new one says somewhere else."""
    key = {name: thing["key"] for name, thing in plan.get()["by_name"].items()}

    def call(what, name):
        """Rename it, and say which room it's in now."""
        plan.send("PUT", "/api/building/names", {"id": key[what], "name": name})
        return plan.rooms()[name]
    assert call("Kitchen radio", "Roberts") == "Kitchen" and plan.get()["by_name"]["Roberts"]["why"] == "The name it came with says Kitchen"
    assert call("Kitchen radio", "Studio radio") == "Studio"
    assert call("Compressor", "Noisy thing") == "" and plan.get()["draft"]
    assert call("Compressor", "Workshop compressor") == "Workshop"  # nobody has drawn the plan, so a workshop has appeared on it


def test_a_floor_never_has_the_address_of_another_page(plan):
    """#building/shape and #building/place are pages. A floor somebody calls Shape has to be somewhere else."""
    room = {"name": "Den", "x": 0, "y": 0, "w": 5, "h": 5}
    floors = plan.send("PUT", "/api/building/floors", {"floors": [{"id": "shape", "name": "Shape", "rooms": [room]}, {"name": "Place", "rooms": [room]}]})["floors"]
    assert [floor["id"] for floor in floors] == ["shape-2", "place-2"]


def test_the_wall_screen_takes_turns_only_when_it_is_asked_to(plan):
    """It's off to start with, and what's on isn't in what the wall screen is sent until somebody switches it on."""
    from app.main import wall_payload
    assert plan.app.settings.values["wall"]["building"] is False and wall_payload()["building"] == []
    answer = plan.send("PUT", "/api/wall/building", {"on": True})
    assert (answer["building"], answer["floors"]) == (True, 3) and [floor["name"] for floor in wall_payload()["building"]] == ["Ground floor", "First floor", "Outside"]
    for odd in ({}, {"on": "yes"}, {"on": 1}):
        plan.send("PUT", "/api/wall/building", odd, 400)
    assert plan.send("PUT", "/api/wall/building", {"on": False})["building"] is False and wall_payload()["building"] == []


def test_a_thing_put_somewhere_by_hand_has_its_picture_right_there():
    """With its name after it, and all of it inside the room."""
    office = {"name": "Office", "x": 2, "y": 1, "w": 6, "h": 3.5}
    for x in (0, 1, 3, 5.9):
        how, places, _ = spread(office, [*things(1), {"id": "put", "x": x, "y": 2, "matters": False}])
        spot = next(p for p in places if p["id"] == "put")
        left, right = spot["x"] - spot["w"] / 2, spot["x"] + spot["w"] / 2
        assert how == "beside" and abs(left + 0.5 - (2 + min(max(x, 0.5), 5.5))) < 0.02 and right <= 2 + 6, x


def test_the_smart_things_can_be_a_spreadsheet(plan, client, auth):
    """The same names, rooms and states as the page."""
    rows = [line.split(",") for line in client.get("/api/export/smart", headers=auth).content.decode("utf-8-sig").replace('"', "").splitlines()]
    radio = next(row for row in rows if row[0] == "Kitchen radio")
    assert radio[1:3] == ["Smart plugs", "Meross"] and radio[4:7] == ["Ground floor", "Kitchen", "On"] and len([row for row in rows if row[1] in ("Smart plugs", "Lights")]) == 10
