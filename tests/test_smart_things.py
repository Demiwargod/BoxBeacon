"""
Tests for the list of smart things (app/smart_things.py): what's on, what it did in the last day, and what seems to have been left on.

The readers here are pretend ones, which say whatever a test tells them to. The real ones have tests of their own.
"""

import asyncio
import json
import sqlite3

import pytest

from app.readers.base import Nearby, NeedsPerson, Reader, SmartThing
from app.smart_things import DAY, KEEP, SmartThings, picture_for

NOW = 1_800_000_000.0
HOUR = 3600


class Says(Reader):
    """A reader that says what it's told to say."""

    def __init__(self, key: str, name: str, makers: tuple = ()):
        """Nothing yet."""
        super().__init__()
        self.key, self.name, self.makers, self.says = key, name, makers, []

    async def read(self, nearby):
        """Say it, or go wrong the way a test wants."""
        self.found = [one for one in nearby if self.wants(one)]
        self.asked = nearby
        if isinstance(self.says, Exception):
            raise self.says
        return [SmartThing(**thing) for thing in self.says]


def plug(name: str, on: bool | None = True, mac: str = "", **more) -> dict:
    """A smart plug, as a reader would hand it over."""
    return {"id": f"meross:{name}", "name": name, "type": "plug", "maker": "Meross", "on": on, "mac": mac, **more}


@pytest.fixture
def house():
    """An office with Home Assistant, Meross and Hue, and a way to look at it as time goes by."""
    class House:
        """Box Beacon's list, and its readers."""
        def __init__(self, db=None, now=0):
            """A new one, or one that's started again with the same database."""
            self.db = db or sqlite3.connect(":memory:")
            self.home, self.meross, self.hue = Says("homeassistant", "Home Assistant"), Says("meross", "Meross", ("Meross",)), Says("hue", "Philips Hue", ("Philips Hue",))
            self.wanted = True
            self.smart = SmartThings(self.db, [self.home, self.meross, self.hue], lambda: self.wanted, now)

        def look(self, now, *things, nearby=()):
            """Read them all once, at this time."""
            if things or not isinstance(self.meross.says, Exception):
                self.meross.says = list(things) if things else self.meross.says
            asyncio.run(self.smart.read(list(nearby), now))
            return {row["name"]: row for row in self.smart.view(now)}
    return House()


def test_on_off_and_since_when(house):
    """The first time, its maker says since when. After that, Box Beacon saw it happen."""
    rows = house.look(NOW, plug("Kettle", False, since=NOW - 900), plug("Fan heater", True, watts=1920.4))
    assert (rows["Kettle"]["on"], rows["Kettle"]["since"], rows["Kettle"]["stage"]) == (False, NOW - 900, "ok") and rows["Fan heater"]["since"] == NOW
    rows = house.look(NOW + 60, plug("Kettle", True, since=NOW - 900), plug("Fan heater", True, watts=1900))
    assert (rows["Kettle"]["on"], rows["Kettle"]["since"]) == (True, NOW + 60) and rows["Fan heater"]["since"] == NOW and rows["Fan heater"]["watts"] == 1900
    assert list(rows) == ["Fan heater", "Kettle"] and rows["Kettle"]["through"] == "Meross"


def test_one_that_misses_a_turn_is_given_another(house):
    """Plugs miss a question now and then. Two in a row, and it isn't answering. When it's back, so is everything about it."""
    house.look(NOW, plug("Fridge", True, watts=64), plug("Kettle", False))
    assert house.look(NOW + 30, plug("Kettle", False))["Fridge"]["stage"] == "ok"
    gone = house.look(NOW + 60, plug("Kettle", False))["Fridge"]
    assert (gone["stage"], gone["on"], gone["watts"], gone["since"]) == ("down", None, None, NOW + 60)
    assert house.look(NOW + 60 + 8 * DAY, plug("Kettle", False))["Fridge"]["stage"] == "offline"  # after a week it isn't news any more
    assert house.look(NOW + 60 + 8 * DAY + 30, plug("Fridge", True, watts=60), plug("Kettle", False))["Fridge"]["stage"] == "ok"


def test_a_light_that_is_switched_off_at_the_wall_is_not_a_fault(house):
    """Nor is something that has never answered at all."""
    lamp = {"id": "hue:1", "name": "Desk lamp", "type": "light", "maker": "Philips Hue"}
    house.hue.says = [{**lamp, "on": True}]
    house.look(NOW, plug("Never seen on", None, answering=False))
    house.hue.says = [{**lamp, "on": None, "answering": False}]
    rows = house.look(NOW + 60)
    assert rows["Desk lamp"]["stage"] == "offline" and rows["Never seen on"]["stage"] == "offline"


def test_when_a_whole_reader_fails_nothing_is_said_to_be_off(house):
    """Home Assistant is restarted now and then. For a few minutes everything stays as it was, and then nobody knows."""
    house.home.says = [{"id": "ha:light.hall", "name": "Hall lights", "type": "light", "on": True}]
    house.look(NOW)
    house.home.says = ConnectionRefusedError()
    rows = house.look(NOW + 120)
    assert (rows["Hall lights"]["stage"], rows["Hall lights"]["on"]) == ("ok", True) and house.home.problem
    rows = house.look(NOW + 400)
    assert (rows["Hall lights"]["stage"], rows["Hall lights"]["on"]) == ("unknown", None)
    assert house.smart.changes["ha:light.hall"] == [(NOW, 1)]  # and nothing was written down that nobody saw


def test_what_home_assistant_knows_is_not_asked_again(house):
    """Once it's connected, it's asked for the plugs it has, and the makers only for the rest. Nothing is there twice."""
    here = [Nearby("10.0.0.1", "48:e1:e9:00:00:01", "Plug", "Meross", "plug"), Nearby("10.0.0.2", "48:e1:e9:00:00:02", "Plug", "Meross", "plug")]
    house.hue.says = [{"id": "hue:1", "name": "Desk lamp", "type": "light", "maker": "Philips Hue"}]
    rows = house.look(NOW, plug("Kettle", mac="48:e1:e9:00:00:01"), plug("Fridge", mac="48:e1:e9:00:00:02"), nearby=here)
    assert set(rows) == {"Kettle", "Fridge", "Desk lamp"}
    house.home.says = [{**plug("Kettle", mac="48:e1:e9:00:00:01"), "id": "ha:switch.kettle"}, {"id": "ha:light.desk", "name": "Desk lamp", "type": "light", "maker": "Philips Hue", "on": True}]
    rows = house.look(NOW + 30, plug("Fridge", mac="48:e1:e9:00:00:02"), nearby=here)
    assert [one.mac for one in house.meross.asked] == ["48:e1:e9:00:00:02"]
    assert {row["name"]: row["through"] for row in rows.values()} == {"Kettle": "Home Assistant", "Fridge": "Meross", "Desk lamp": "Home Assistant"} and len(house.smart.things) == 3


# ------------------------------------------------------------------ what it did
def test_the_bar_shows_when_it_was_on(house):
    """In hundredths of the last day. Off is what's left over."""
    house.look(NOW - 30 * HOUR, plug("Heater", True))
    house.look(NOW - 18 * HOUR, plug("Heater", False))
    house.look(NOW - 6 * HOUR, plug("Heater", True))
    row = house.look(NOW, plug("Heater", True))["Heater"]
    assert row["bars"] == [[0, 25, 1], [75, 25, 1]] and row["since"] == NOW - 6 * HOUR


def use_it_normally(house, days: int = 10, hours: float = 3) -> None:
    """A heater that's on for three hours every morning."""
    for day in range(days, 0, -1):
        house.look(NOW - day * DAY, plug("Heater", True))
        house.look(NOW - day * DAY + hours * HOUR, plug("Heater", False))


def test_left_on_for_longer_than_it_ever_is(house):
    """Three hours is what it's on for. At four it's still fine, and at sixteen somebody has gone and left it on."""
    use_it_normally(house)
    house.look(NOW, plug("Heater", True))
    assert house.look(NOW + 4 * HOUR, plug("Heater", True))["Heater"]["stage"] == "ok"
    row = house.look(NOW + 16 * HOUR, plug("Heater", True))["Heater"]
    assert row["stage"] == "warn" and row["left_on"] == {"for": 16 * HOUR, "most": 3 * HOUR}
    assert house.look(NOW + 17 * HOUR, plug("Heater", False))["Heater"]["left_on"] is None


def test_what_is_always_on_or_new_was_not_left_on(house):
    """A fridge is meant to be on. And nobody can say what's usual for something that only came yesterday."""
    house.look(NOW - 20 * DAY, plug("Fridge", True))
    assert house.look(NOW, plug("Fridge", True))["Fridge"]["stage"] == "ok"
    house.look(NOW - 2 * DAY, plug("Heater", True), plug("Fridge", True))
    for hours in (1, 2, 3, 4, 5, 6):
        house.look(NOW - 2 * DAY + hours * HOUR, plug("Heater", bool(hours % 2)), plug("Fridge", True))
    house.look(NOW - 1 * DAY, plug("Heater", True), plug("Fridge", True))
    assert house.look(NOW, plug("Heater", True), plug("Fridge", True))["Heater"]["left_on"] is None


def test_a_meter_that_only_counts_up_still_says_today(house, monkeypatch):
    """The first day nobody knows where it began. From then on it's what it has counted since midnight."""
    monkeypatch.setattr("app.smart_things.time.strftime", lambda form, when: str(int((NOW + 9 * DAY - 0) // DAY)) if when is None else "day-1" if house.at < NOW + DAY else "day-2")
    house.at = NOW
    assert house.look(NOW, plug("Kettle", total_wh=5000))["Kettle"]["today_wh"] is None
    assert house.look(NOW + HOUR, plug("Kettle", total_wh=5150))["Kettle"]["today_wh"] == 150
    house.at = NOW + DAY
    assert house.look(NOW + DAY, plug("Kettle", total_wh=5200))["Kettle"]["today_wh"] == 0
    assert house.look(NOW + DAY + HOUR, plug("Kettle", total_wh=5260))["Kettle"]["today_wh"] == 60
    assert house.look(NOW + DAY + 2 * HOUR, plug("Kettle", total_wh=10))["Kettle"]["today_wh"] == 0  # it was reset


# ------------------------------------------------------------------ keeping it
def test_it_is_all_still_there_after_a_restart(house):
    """What each did, and what was on, even before anything has been asked again."""
    house.look(NOW - 2 * HOUR, plug("Kettle", False, mac="48:e1:e9:00:00:01"))
    house.look(NOW, plug("Kettle", True, mac="48:e1:e9:00:00:01"))
    again = type(house)(house.db, NOW + 5)
    row = {r["name"]: r for r in again.smart.view(NOW + 10)}["Kettle"]
    assert row["bars"] == [[99.99, 0.01, 1]] and (row["stage"], row["on"], row["since"]) == ("ok", True, NOW)
    assert again.smart.view(NOW + 400)[0]["stage"] == "unknown"  # nobody has managed to ask it since
    assert again.look(NOW + 20, plug("Kettle", True, mac="48:e1:e9:00:00:01"))["Kettle"]["since"] == NOW
    house.db.execute("UPDATE smart_things SET facts = 'not json'")
    assert type(house)(house.db).smart.things == {}  # one that can't be read is left out, and nothing stops


def test_what_has_gone_is_forgotten_after_a_month(house):
    """And so is what the others did more than two weeks ago, apart from the last thing, which is how they still are."""
    house.look(NOW, plug("Old plug", True), plug("Fridge", True))
    house.look(NOW + HOUR, plug("Fridge", False))
    house.look(NOW + 2 * HOUR, plug("Fridge", True))
    house.look(NOW + KEEP + DAY, plug("Fridge", True))
    house.smart.prune(NOW + KEEP + DAY)
    assert [thing.name for thing in house.smart.things.values()] == ["Fridge"] and house.smart.changes["meross:Fridge"] == [(NOW + 2 * HOUR, 1)]
    assert house.db.execute("SELECT COUNT(*) FROM smart_changes").fetchone() == (1,)


def test_switched_off_altogether(house):
    """Then nothing is asked and nothing is shown, but it's there when it's switched on again."""
    house.look(NOW, plug("Kettle"))
    house.wanted = False
    house.meross.says = AssertionError("nobody should have asked")
    asyncio.run(house.smart.read([], NOW + 30))
    assert house.smart.view(NOW + 30) == [] and house.smart.names() == {} and house.smart.rooms() == [] and not house.meross.problem
    house.wanted = True
    assert [row["name"] for row in house.smart.view(NOW + 30)] == ["Kettle"]


def test_what_a_reader_wants_and_forgetting_it(house):
    """A sign-in that's taken away takes its things with it, and nobody else's."""
    house.hue.says = [{"id": "hue:1", "name": "Desk lamp", "type": "light", "maker": "Philips Hue", "on": True}]
    house.look(NOW, plug("Kettle"), plug("Fridge"))
    house.smart.forget_all_of("meross")
    assert [thing.name for thing in house.smart.things.values()] == ["Desk lamp"] and house.db.execute("SELECT COUNT(*) FROM smart_things").fetchone() == (1,)
    house.meross.says = NeedsPerson("Sign in once.")
    house.look(NOW + 30)
    assert house.meross.problem == "Sign in once."


def test_names_for_the_rest_of_box_beacon(house):
    """By hardware address. An extension lead has a name for each socket, so none of them is its own."""
    house.look(NOW, plug("Kettle", mac="48:e1:e9:00:00:01"), plug("Drill", mac="48:e1:e9:00:00:02", one_of=2), plug("Lamp", mac="48:e1:e9:00:00:02", one_of=2))
    house.home.called = {"bc:ad:28:00:00:05": "Door camera", "48:e1:e9:00:00:01": "Plug 1"}
    assert house.smart.names() == {"48:e1:e9:00:00:01": "Kettle", "bc:ad:28:00:00:05": "Door camera"}


def test_a_picture_that_suits_it():
    """A plug that's called Fridge gets a fridge. A light is always a light."""
    assert picture_for("plug", "Fridge") == "appliance" and picture_for("plug", "Meeting screen TV") == "tv" and picture_for("plug", "Office printer") == "printer"
    assert (picture_for("plug", "Fan heater"), picture_for("plug", "Meeting screen"), picture_for("plug", "Front sign"), picture_for("light", "Screen light")) == ("heating", "tv", "plug", "light")
    assert picture_for("plug", "Compressor") == "plug" and picture_for("light", "Printer lamp") == "light" and picture_for("smartswitch", "Hall lights") == "light"


def test_everything_can_go_to_a_browser(house):
    """No odd numbers get into a page."""
    house.look(NOW, plug("Kettle", watts=0.04, today_wh=12.5, signal="Good"))
    json.dumps(house.smart.view(NOW), allow_nan=False)
