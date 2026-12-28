"""
Tests for the internet record (app/internet.py), its speed tests (app/speed_test.py) and its page.

Run with: pytest tests/test_internet.py
"""

import asyncio
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from app import speed_test
from app.collectors.internet import CONNECTION, InternetCollector
from app.config import DEFAULTS
from app.internet import FINE, GONE, InternetRecord
from app.models import Status
from app.speed_test import NoSpeed, run_test

NOW, DAY = 1_800_000_000.0, 86400


class World:
    """A pretend outside world, which can be there or not, and a pretend router."""

    def __init__(self, db=None, **chosen):
        """`chosen` is what the Internet page has been set to."""
        self.there, self.router, self.asked = True, FINE, []
        self.settings = {"on": True, "tests_a_day": 0, "provider": "", "promised_down": None, "promised_up": None, **chosen}
        self.record = InternetRecord(db or sqlite3.connect(":memory:"), lambda: self.settings, lambda: self.router, self.knock, lambda told: (480.0, 62.0))

    async def knock(self, place):
        """Answers in 12 ms, or not at all. `there` can be a set of the places that answer."""
        self.asked.append(place)
        return 12.0 if self.there is True or (self.there and place in self.there) else None

    def look(self, now):
        """One look at a time."""
        return asyncio.run(self.record.look(now))


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """The second look is five seconds after the first. Not here."""
    monkeypatch.setattr("app.internet.LOOK_AGAIN", 0.001)


# ------------------------------------------------------------------ dropouts
def test_a_dropout_is_written_down_with_how_the_router_was():
    world = World()
    assert world.look(NOW) is True and world.record.dropouts(0, NOW) == []
    world.there = False
    assert world.look(NOW + 30) is False and world.look(NOW + 60) is False
    (going_on,) = world.record.dropouts(0, NOW + 90)
    assert going_on["end"] is None and going_on["seconds"] == 60 and going_on["router"] == FINE
    world.router = GONE
    world.look(NOW + 90)
    world.there, world.router = True, FINE
    assert world.look(NOW + 150) is True
    (over,) = world.record.dropouts(0, NOW + 900)
    assert (over["start"], over["end"], over["seconds"], over["router"]) == (NOW + 30, NOW + 150, 120, GONE), "it was off at some point, so that's what it was"


def test_one_place_being_down_is_not_a_dropout():
    world = World()
    world.look(NOW)
    world.there = {("9.9.9.9", 443)}
    for n in range(1, 7):
        assert world.look(NOW + n * 30) is True
    assert world.record.dropouts(0, NOW + 999) == [] and world.record.response == 12.0


def test_a_network_with_no_way_out_is_left_alone():
    world = World()
    world.there = False
    assert world.look(NOW) is None and world.record.dropouts(0, NOW + 9) == [] and world.record.view(NOW)["up"] is None


def test_a_dropout_carries_on_over_a_restart():
    db = sqlite3.connect(":memory:")
    world = World(db)
    world.look(NOW)
    world.there = False
    world.look(NOW + 30)
    again = World(db)
    assert again.record.open and again.look(NOW + 630) is True
    assert [d["seconds"] for d in again.record.dropouts(0, NOW + 999)] == [600]


def test_the_numbers_for_a_month():
    world = World()
    world.record.db.execute("INSERT INTO internet_watched VALUES (?)", (NOW - 10 * DAY,))
    world.record.since = NOW - 10 * DAY
    world.record.db.executemany("INSERT INTO dropouts (started, ended, router) VALUES (?,?,'fine')", [(NOW - 3 * DAY, NOW - 3 * DAY + 600), (NOW - 40 * DAY, NOW - 40 * DAY + 99)])
    view = world.record.view(NOW)
    assert view["totals"]["count"] == 1 and view["totals"]["seconds"] == 600 and view["totals"]["up_percent"] == round(100 * (1 - 600 / (10 * DAY)), 3)
    assert len(view["days"]) == 30 and sum(d["seconds"] for d in view["days"]) == 600 and sum(d["watched"] for d in view["days"]) in (11, 12)
    assert view["since"] == NOW - 3 * DAY + 600
    world.record.prune(30, NOW)
    assert world.record.db.execute("SELECT COUNT(*) FROM dropouts").fetchone()[0] == 1


# ------------------------------------------------------------------ speed
def at(hour, minute=30, day=0):
    """A time of day, by the clock here."""
    return time.mktime((2026, 12, 10 + day, hour, minute, 0, 0, 0, -1))


def test_when_a_speed_test_is_due():
    world = World(tests_a_day=4)
    world.record.minute = 17
    world.record.since = at(0)
    assert [hour for hour in range(24) if world.record.test_due(at(hour))] == [2, 8, 14, 20] and not world.record.test_due(at(20, 5))
    asyncio.run(world.record.test(at(20, 17)))
    assert not world.record.test_due(at(20, 40)) and world.record.test_due(at(2, 30, day=1))
    world.settings["tests_a_day"] = 1
    assert [hour for hour in range(24) if world.record.test_due(at(hour, day=1))] == [20]
    world.settings["tests_a_day"] = 0
    assert not world.record.test_due(at(20, day=2))


def test_slow_evenings_are_noticed():
    world = World()
    world.record.since = at(0)
    world.record.db.executemany("INSERT INTO speed_tests VALUES (?,?,?,'')", [(at(hour, day=day), 60.0 if hour == 20 else 400.0, 50.0) for day in range(4) for hour in (8, 20)])
    totals = world.record.totals(at(0), at(23, day=5))
    assert (totals["evening"], totals["rest"], totals["up"], totals["tests"]) == (60.0, 400.0, 50.0, 8)


def test_a_test_that_fails_is_written_down_and_the_next_one_runs():
    world = World()

    def broken(told):
        raise ValueError("odd")

    world.record.tester = broken
    assert "ValueError" in asyncio.run(world.record.test(NOW))["problem"] and world.record.testing == "" and world.record.last_test() is None
    world.record.tester = lambda told: (100.0, 20.0)
    assert asyncio.run(world.record.test(NOW + 60))["down"] == 100.0 and world.record.last_test()["up"] == 20.0


class SpeedServer(BaseHTTPRequestHandler):
    """A pretend speed test service, which hands out and takes in data as fast as it can."""

    protocol_version, refuse = "HTTP/1.1", 0

    def do_GET(self):
        """Some data."""
        if self.refuse:
            return self.send_error(self.refuse)
        size = int(self.path.partition("bytes=")[2])
        self.send_response(200)
        self.send_header("Content-Length", str(size))
        self.end_headers()
        try:
            for _ in range(size // 100_000):
                self.wfile.write(bytes(100_000))
        except OSError:
            pass  # enough: the test hangs up when its time's up

    def do_POST(self):
        """Take what's sent."""
        left = int(self.headers["Content-Length"])
        while left > 0:
            left -= len(self.rfile.read(min(left, 262_144)))
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_):
        """Say nothing."""


@pytest.fixture
def service(monkeypatch):
    """That server, and short tests against it."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), SpeedServer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    where = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(speed_test, "DOWN_FROM", where + "/__down")
    monkeypatch.setattr(speed_test, "UP_TO", where + "/__up")
    monkeypatch.setattr(speed_test, "SECONDS", 0.5)
    yield SpeedServer
    SpeedServer.refuse = 0
    server.shutdown()


def test_a_real_test_against_a_pretend_service(service):
    said = []
    down, up = run_test(httpx.Client(timeout=5), told=said.append)
    assert down > 50 and up > 50 and len(said) == 2
    service.refuse = 429
    with pytest.raises(NoSpeed, match="enough tests"):
        run_test(httpx.Client(timeout=5))


def test_a_test_with_no_internet_says_so(monkeypatch):
    monkeypatch.setattr(speed_test, "DOWN_FROM", "http://127.0.0.1:9/x")
    with pytest.raises(NoSpeed, match="couldn't be reached"):
        run_test(httpx.Client(timeout=2))


def test_the_speed_leaves_out_the_slow_start():
    counted = speed_test.Counted()
    counted.marks, counted.total = [(0.5, 100_000), (1.0, 1_000_000), (5.0, 51_000_000)], 51_000_000
    assert round(counted.megabits()) == 100
    with pytest.raises(NoSpeed):
        speed_test.Counted().megabits()


# ------------------------------------------------------------------ as a device, and through the web server
def test_its_card():
    world = World(provider="Example Broadband")
    collector = InternetCollector(world.record, DEFAULTS)
    (card,) = asyncio.run(collector.collect())
    assert card.id == CONNECTION and card.status == Status.OK and card.gauges[0].label == "Response" and card.info["Provider"] == "Example Broadband"
    world.there = False
    (card,) = asyncio.run(collector.collect())
    assert card.status == Status.CRIT and card.checks[0].name == "Connection" and card.gauges == []
    empty = World()
    empty.there = False
    assert asyncio.run(InternetCollector(empty.record, DEFAULTS).collect()) == []


def test_unifis_own_card_for_the_internet_is_left_out(client):
    from app import main
    from app.models import Device
    theirs = Device(id="unifi:office:internet", name="Internet", category="network", source="unifi:office", info={"ISP": "Example Broadband"})
    switch = Device(id="unifi:office:aa", name="Switch", category="network", source="unifi:office")
    assert main.leave_out_internet(object(), [theirs, switch]) == [switch] and main.internet_record.told_by_unifi["ISP"] == "Example Broadband"
    main.settings.values["internet"]["on"] = False
    assert main.leave_out_internet(object(), [theirs, switch]) == [theirs, switch]
    main.settings.values["internet"]["on"] = True
    main.internet_record.told_by_unifi = {}


def test_the_page_and_its_settings(client, auth, monkeypatch):
    from app import main
    put = lambda **body: client.put("/api/internet", headers=auth, json=body)  # noqa: E731
    assert put(tests_a_day=4, provider=" Example  Broadband ", promised_down="500", promised_up="").json()["provider"] == "Example Broadband"
    saved = client.get("/api/internet?days=90", headers=auth).json()
    assert saved["promised_down"] == 500 and saved["promised_up"] is None and len(saved["days"]) == 90
    for wrong in ({"tests_a_day": 3}, {"promised_down": "fast"}, {"promised_down": "nan"}, {"promised_up": 0}, {"provider": "<b>"}):
        assert put(**wrong).status_code == 400, wrong
    assert client.get("/api/internet?days=5", headers=auth).status_code == 400
    monkeypatch.setattr(main.internet_record, "tester", lambda told: (300.0, 40.0))
    monkeypatch.setattr(main.internet_record, "open", None)
    assert client.post("/api/internet/test", headers=auth).status_code == 200
    for _ in range(50):
        view = client.get("/api/internet", headers=auth).json()
        if view["tests"]:
            break
        time.sleep(0.02)
    assert view["tests"][0]["down"] == 300.0 and view["testing"] == ""
    monkeypatch.setattr(main.internet_record, "open", [1, NOW, FINE])
    assert client.post("/api/internet/test", headers=auth).status_code == 400
    main.internet_record.db.execute("DELETE FROM speed_tests")
    put(tests_a_day=0, provider="", promised_down="", promised_up="")


def test_every_day_is_there_late_on_a_winters_evening(client):
    """At 23:30 in December, 89 times 24 hours ago is the next day already, because the clocks went back in between."""
    from app import main
    late = time.mktime((2026, 12, 27, 23, 30, 0, 0, 0, -1))
    for now in (late, late - 12 * 3600, late - 60 * 86400):
        assert [len(main.internet_record.view(now, days)["days"]) for days in (30, 90, 365)] == [30, 90, 365]


def test_how_your_own_router_was(client):
    from app import main
    from app.models import Check, Device
    assert main.own_router() in ("", FINE, GONE)
    gate = Device(id="unifi:x:gate", name="Gateway", category="network", source="unifi:x", info={"Model": "UXG Lite"}, checks=[Check("Connection", Status.OK, "")])
    main.store.devices[gate.id] = gate
    others = [d for d in main.store.devices.values() if d is not gate]
    kinds = {row[1].type for row in main.classified() if row[0] is gate}
    if kinds & {"router", "firewall"} and not others:
        assert main.own_router() == FINE
    main.store.devices.pop(gate.id)
