"""
Tests for reading switches: asking over SNMP (app/snmp.py), making sense of the
answers (app/switch_ports.py), remembering them (app/switches.py), watching one
(app/collectors/switch.py), finding them (app/switch_finder.py), and the pages
made from it all (app/network.py and app/api_network.py).
"""

import asyncio
import random
import sqlite3
import time

import pytest
from pysnmp.proto.rfc1902 import Counter64, Integer32, ObjectIdentifier, OctetString

from app.collectors.switch import PATIENCE, SwitchCollector
from app.config import DEFAULTS
from app.models import Status
from app.network import cable_tag
from app.settings import Settings
from app.snmp import NoAnswer, Snmp, plain, words
from app.switch_finder import MODELS, STEPS, SwitchFinder
from app.switch_ports import model_in, number_ports, percent, read_about, read_now, tidy_version, version_in
from app.switches import SwitchBook

from .pretend_switch import PretendSwitch, office_switch

PRINTER, PHONE, SHED = "00:80:77:aa:bb:01", "80:5e:c0:aa:bb:02", "00:80:77:aa:bb:03"


@pytest.fixture
def switch():
    """A pretend switch with a printer, a phone, and something in the shed."""
    one = PretendSwitch(office_switch(plugged={PRINTER: 1, PHONE: 2, SHED: 8}))
    yield one
    one.close()


def book_and_graphs():
    """An empty switch book, and the list its traffic readings go in."""
    graphs = []
    return SwitchBook(sqlite3.connect(":memory:"), lambda *reading: graphs.append(reading)), graphs


def watcher(switch, book, name="looking-only", **more):
    """The part that watches one switch, pointed at the pretend one."""
    return SwitchCollector({"id": "bccf4f000001", "host": "127.0.0.1", "name": "", "snmp": name}, book, DEFAULTS, Snmp(timeout=.3, tries=1, port=switch.port), **more)


# ------------------------------------------------------------------ asking
def test_a_switch_answers_only_to_the_right_name(switch):
    async def go():
        """Ask with the right name, then the wrong one."""
        snmp = Snmp(timeout=.3, tries=1, port=switch.port)
        try:
            assert await snmp.get("127.0.0.1", "looking-only", "1.3.6.1.2.1.1.5.0", "1.3.6.1.9.9.9.0") == [b"Office switch", None]
            assert len(await snmp.walk("127.0.0.1", "looking-only", "1.3.6.1.2.1.2.2.1.8")) == 8
            assert await snmp.walk("127.0.0.1", "looking-only", "1.3.6.1.9.9.9") == {}
            with pytest.raises(NoAnswer):
                await snmp.get("127.0.0.1", "public", "1.3.6.1.2.1.1.5.0")
        finally:
            snmp.close()
    asyncio.run(go())


def test_box_beacon_has_no_way_to_change_a_switch():
    """The library can also write. Nothing here may use that part of it."""
    from pathlib import Path
    for file in Path("app").rglob("*.py"):
        assert "set_cmd" not in file.read_text(encoding="utf-8"), file


def test_words_from_a_switch_are_tidied():
    assert words(b"  Core\x00 switch \x00\x00") == "Core switch" and words(b"Caf\xe9") == "Café" and words(None) == "" and words(7) == "7"


# ------------------------------------------------------------------ names and numbers of ports
@pytest.mark.parametrize("names, numbers", [
    (["GigabitEthernet1", "GigabitEthernet2", "GigabitEthernet10"], ["1", "2", "10"]),
    (["Port  1", "Port  2"], ["1", "2"]), (["1", "2"], ["1", "2"]), (["eth1/0/1", "eth1/0/2"], ["1", "2"]), (["swp00", "swp01"], ["1", "2"]),
    (["port 1: Gigabit Copper", "port 2: Gigabit Copper"], ["1", "2"]), (["gigabitEthernet 1/0/1 : copper", "gigabitEthernet 1/0/2 : fiber"], ["1", "2"]),
    (["RMON Port 01 on unit 1", "RMON Port 02 on unit 1"], ["1", "2"]), (["Vlan-interface1", "Port 1", "mgmt", "Bluetooth0/4", "Port 2"], ["1", "2"]),
    (["gi1", "gi2", "te1", "te2"], ["1", "2", "3", "4"]),            # two kinds, both counted from 1: they carry on from each other
    (["Gi1/0/1", "Gi1/0/2", "Fa0"], ["1", "2"]),                     # Fa0 is only for looking after the switch
    ([f"Gi{u}/0/{p}" for u in (1, 2) for p in range(1, 6)], [f"{u}/{p}" for u in (1, 2) for p in range(1, 6)]),  # two switches stacked together
])
def test_every_makes_port_names_become_the_number_on_the_front(names, numbers):
    assert [port.number for port in number_ports({str(i): name for i, name in enumerate(names, 1)})] == numbers


@pytest.mark.parametrize("says, model, version", [
    ("GS1900-48HP", "GS1900-48HP", ""), ("Allied Telesis router/switch, Software (AlliedWare Plus) Version 5.4.8-2.1", "", "5.4.8-2.1"),
    ("HP Stack, revision KA.15.03.3004, ROM KA.15.05", "", "KA.15.03.3004"), ("CBS250-24P-4X 24-Port Gigabit PoE Smart Switch with 10G Uplinks", "CBS250-24P-4X", ""),
    ("LANCOM XS-5110F System - 10XE, 5.20.0316RU6, Linux 4.14.174", "XS-5110F", "5.20.0316RU6"), ("CSS326-24G-2S+ SwOS v2.18", "CSS326-24G-2S+", ""),
])
def test_model_and_version_from_a_switchs_own_words(says, model, version):
    assert model_in(says) == model and version_in(says) == version


def test_versions_are_tidied():
    assert tidy_version("V2.80(ABTQ.0) | 08/14/2023") == "2.80(ABTQ.0)" and tidy_version("FortiSwitch-148F v7.6.0,build1015") == "7.6.0" and tidy_version("4.1.6.53") == "4.1.6.53"


def test_labels_for_cables():
    assert [cable_tag(n) for n in ("Lounge", "LabNAS 1", "Main office PC", "Office printer", "GS1200-8HPv3", "")] == ["LOUNGE", "LABNAS 1", "MO PC", "OFFICE P", "8HPV3", "?"]
    assert all(len(cable_tag(n)) <= 8 for n in ("Back door camera by the shed", "Supercalifragilistic", "A B C D E F G H I J K", "x-y"))


# ------------------------------------------------------------------ watching one
def test_what_a_switch_says_becomes_a_device_and_a_page_of_ports(switch):
    book, graphs = book_and_graphs()

    async def go():
        """Two looks, a minute apart as far as the book knows, with traffic and errors in between."""
        one = watcher(switch, book)
        try:
            device = (await one.collect())[0]
            at, first = book.counts[one.id]
            book.counts[one.id] = (at - 60, first)
            switch.change(office_switch(plugged={PRINTER: 1, PHONE: 2, SHED: 8}, traffic=8_500_000, errors={8: 150}))
            return device, (await one.collect())[0]
        finally:
            await one.close()
    device, later = asyncio.run(go())
    assert device.id == "switch:bccf4f000001" and device.name == "Office switch" and device.status == Status.OK
    assert device.info == {"Make": "Zyxel", "Model": "GS1900-8HP", "IP": "127.0.0.1", "MAC": "bc:cf:4f:00:00:01", "Firmware": "2.80(ABTQ.0)", "Serial number": "S123", "Up for": "10h 0m"}
    assert {g.label: g.value for g in device.gauges} == {"CPU": 19, "Memory": 72} and "3 of 8 in use" in [c.detail for c in device.checks]
    ports = {p["number"]: p for p in book.port_rows(device.id)}
    assert len(ports) == 8 and [n for n, p in ports.items() if p["up"]] == ["1", "2", "8"] and [n for n, p in ports.items() if p["power"]] == ["2"]
    assert ports["8"]["note"] == "To the shed" and ports["8"]["speed"] == 100 and ports["8"]["vlan"] == 1 and ports["8"]["tagged"] == [20]
    assert abs(time.time() - 600 - ports["1"]["since"]) < 5  # it came up ten minutes ago
    assert ports["1"]["down"] == pytest.approx(3, .1) and ports["1"]["back"] == pytest.approx(1, .1)  # 22.5 MB down and 7.5 MB up in a minute, in Mb/s
    assert ports["8"]["errors"] == 150 and ports["8"]["bad"] and later.status == Status.WARN and later.summary == "Ports – Port 8 is getting errors"
    assert {(g[1], g[2]) for g in graphs} == {(f"{p} {way}", "Mb/s") for p in (1, 2, 8) for way in ("down", "up")} and graphs[0][0] == f"{device.id}/ports"
    assert {mac: port for mac, (port, _) in book.seen_with_times(device.id).items()} == {PRINTER: "1", PHONE: "2", SHED: "8"}


def test_one_lost_answer_is_not_a_fault_but_two_minutes_of_silence_is(switch):
    book, _ = book_and_graphs()

    async def go():
        """A good look, then the switch goes quiet."""
        one = watcher(switch, book)
        try:
            await one.collect()
            one.snmp.timeout, switch.name = .05, "changed"
            soon = (await one.collect())[0]
            one.heard -= PATIENCE
            return soon, (await one.collect())[0]
        finally:
            await one.close()
    soon, later = asyncio.run(go())
    assert soon.status == Status.OK and later.summary == "Connection – Not answering" and later.id == soon.id
    assert later.info["Model"] == "GS1900-8HP"  # what's known about it stays on its page


def test_the_book_is_still_there_after_a_restart(switch, tmp_path):
    db = sqlite3.connect(tmp_path / "b.db")
    book = SwitchBook(db, lambda *_: None)

    async def go():
        """One look."""
        one = watcher(switch, book)
        try:
            await one.collect()
        finally:
            await one.close()
    asyncio.run(go())
    again = SwitchBook(db, lambda *_: None)
    assert again.about("switch:bccf4f000001")["model"] == "GS1900-8HP" and len(again.ports("switch:bccf4f000001")) == 8 and len(again.seen_with_times("switch:bccf4f000001")) == 3
    again.forget("switch:bccf4f000001")
    assert not again.known and not again.seen_with_times("switch:bccf4f000001")


def test_a_switch_that_starts_counting_again_shows_no_silly_speed(switch):
    book, _ = book_and_graphs()

    async def go():
        """It restarts between two looks, so its counts go back to nothing."""
        one = watcher(switch, book)
        try:
            await one.collect()
            at, first = book.counts[one.id]
            book.counts[one.id] = (at - 60, first)
            switch.change(office_switch(traffic=5))
            await one.collect()
            return book.port_rows(one.id)[0]
        finally:
            await one.close()
    port = asyncio.run(go())
    assert port["down"] is None and port["back"] is None


# ------------------------------------------------------------------ finding them
class FakeScan:
    """What the finder needs from the network scan."""

    def __init__(self, macs, names):
        """`macs` is {address: hardware address}; `names` is {address: name}."""
        self.macs, self.names, self.db = macs, names, sqlite3.connect(":memory:")
        self.db.execute("CREATE TABLE found (address TEXT, ignored INTEGER)")


class Playback:
    """Stands in for the network: {address: (name it answers to, pretend answers)}."""

    def __init__(self, there):
        """Remember who is there."""
        self.there, self.asked = there, []

    def find(self, host, name):
        """The answers at an address, or no answer."""
        self.asked.append((host, name))
        if host not in self.there or self.there[host][0] != name:
            raise NoAnswer("nothing")
        return self.there[host][1]

    async def get(self, host, name, *headings):
        """One answer for each heading."""
        from app.snmp import plain
        answers = self.find(host, name)
        return [plain(answers[h]) if h in answers else None for h in headings]

    async def walk(self, host, name, heading):
        """Everything under one heading."""
        from app.snmp import plain
        return {h[len(heading) + 1:]: plain(v) for h, v in self.find(host, name).items() if h.startswith(heading + ".")}

    def close(self):
        """Nothing to let go of."""


def test_finding_switches(tmp_path):
    settings = Settings(tmp_path)
    mine = settings.snmp_name()
    assert mine.startswith("bb-") and len(mine) == 16 and settings.snmp_name() == mine
    settings.set_snmp_names(mine, "old-name")
    printer = {h: v for h, v in office_switch(maker=2435).items() if not h.startswith(("1.3.6.1.2.1.2.", "1.3.6.1.2.1.31."))}
    there = {"192.168.1.2": (mine, office_switch()), "192.168.1.3": ("old-name", office_switch(own="bc:cf:4f:00:00:02")), "192.168.1.4": ("public", office_switch(own="bc:cf:4f:00:00:03")),
             "192.168.1.60": ("public", printer), "192.168.1.31": ("public", office_switch(maker=24681, own="24:5e:be:00:00:01"))}
    macs = {"192.168.1.2": "bc:cf:4f:00:00:01", "192.168.1.9": "bc:cf:4f:00:00:09", "192.168.1.70": "50:c7:bf:00:00:01", "192.168.1.71": "50:c7:bf:00:00:02", "8.8.8.8": "bc:cf:4f:00:00:08", "192.168.1.60": "00:80:77:00:00:01"}
    scan = FakeScan({**macs, **{h: "" for h in there if h not in macs}}, {"192.168.1.71": "Shed switch"})
    network = Playback(there)
    finder = SwitchFinder(settings, scan, make_snmp=lambda: network)
    assert "8.8.8.8" not in finder.addresses()  # never anything out on the internet
    assert asyncio.run(finder.look({"192.168.1.70"})) == 3
    assert {(s["host"], s["snmp"]) for s in settings.values["switches"]["watch"]} == {("192.168.1.2", mine), ("192.168.1.3", "old-name"), ("192.168.1.4", "public")}
    assert finder.others == 2 and not finder.progress and not any(host in ("8.8.8.8", "192.168.1.70") for host, _ in network.asked)
    # The Zyxel at .9 is there and says nothing. So does something called a switch at .71; the TP-Link at .70 was left out.
    need = finder.need_something(set())
    assert [(n["host"], n["maker"]) for n in need] == [("192.168.1.71", "TP-Link"), ("192.168.1.9", "Zyxel")] and "192.168.1.9" in need[1]["steps"][0]
    settings.not_a_switch("host|192.168.1.71")
    assert [n["host"] for n in finder.need_something(set())] == ["192.168.1.9"]
    # Found again at a new address: it's the same switch, not a second one.
    there["192.168.1.12"] = there.pop("192.168.1.2")
    asyncio.run(finder.look(set(), ["192.168.1.12"]))
    assert len(settings.values["switches"]["watch"]) == 3 and "192.168.1.12" in {s["host"] for s in settings.values["switches"]["watch"]}


class Nonsense(Playback):
    """Something that answers every question with the wrong kind of thing."""

    async def get(self, host, name, *headings):
        """Text for every one of them."""
        return [b"nonsense" for _ in headings] if host == "192.168.1.50" else await super().get(host, name, *headings)

    async def walk(self, host, name, heading):
        """Text where a number should be, and lines no switch has."""
        return {"1": b"nonsense", "1.2.3": b"\xff", "": b""} if host == "192.168.1.50" else await super().walk(host, name, heading)


def test_one_thing_that_answers_nonsense_does_not_stop_the_search(tmp_path):
    settings = Settings(tmp_path)
    finder = SwitchFinder(settings, FakeScan({}, {}), make_snmp=lambda: Nonsense({"192.168.1.2": ("public", office_switch())}))
    assert asyncio.run(finder.look(set(), ["192.168.1.50", "192.168.1.2"])) == 1 and finder.others == 1 and not finder.progress


@pytest.mark.parametrize("seed", range(3))
def test_a_faulty_switch_can_say_anything(seed):
    """Every question answered with random lines and random kinds of value: what can't be used is left out, and nothing falls over."""
    dice = random.Random(seed)
    values = [None, 0, 1, 3, 6, 6, 6, -5, 2**40, b"", b"\x00\x11\x22\x33\x44\x55", b"Port 1", b"\xff" * 40, "1.3.6.1.4.1.9.x", "words"]
    lines = ["", "1", "2", "10", "1.1", "999999999999", "1.0.17.34.51.68.85", "0.17.34.51.68.85", "1.300.1.1.1.1.1"]

    class Faulty:
        """Something that says whatever comes up."""

        async def get(self, host, name, *headings):
            """One random answer for each."""
            return [dice.choice(values) for _ in headings]

        async def walk(self, host, name, heading):
            """A few random lines."""
            return {dice.choice(lines): dice.choice(values) for _ in range(dice.randrange(8))}

    async def go():
        """Ask it a few hundred times."""
        for _ in range(300):
            about = await read_about(Faulty(), "192.168.1.50", "public")
            now = await read_now(Faulty(), "192.168.1.50", "public", about.ports, dice.choice([0, 9, 890]))
            assert all(isinstance(v, int) for kept in (now.speed, now.came_in, now.went_out, now.errors) for v in kept.values())
            assert now.cpu is None or 0 <= now.cpu <= 100
    asyncio.run(go())


def test_text_from_a_switch_stays_text_even_when_it_is_all_numbers():
    assert plain(OctetString("0012345678")) == b"0012345678" and words(plain(OctetString("0012345678"))) == "0012345678"
    assert plain(OctetString("123456")) == b"123456"  # six digits are also six letters of a hardware address
    assert plain(Integer32(7)) == 7 and plain(Counter64(2**50)) == 2**50 and plain(ObjectIdentifier("1.3.6")) == "1.3.6"
    assert [percent(v) for v in (0, 100, 101, -1, b"12", b"12%", b"1200", None)] == [0, 100, None, None, 12, None, None, None]


def test_steps_and_models_make_sense():
    for maker, (about, steps) in STEPS.items():
        assert about and len(steps) >= 3 and all(step.count("*") % 2 == 0 for step in steps), maker
        assert any("ead" in step and "nly" in step for step in steps), f"{maker}: say read-only"
    assert all(ports and speed in (100, 1000, 2500) for _, _, ports, speed, _, _, _ in MODELS)


# ------------------------------------------------------------------ settings
def test_what_people_type_is_checked(tmp_path):
    settings = Settings(tmp_path)
    for name in ("", "two words", "x" * 33, "naïve"):
        with pytest.raises(ValueError):
            settings.set_snmp_names(name, "")
    good = {"make": "CONETCH", "model": "10-port", "name": "Outdoor switch", "ports": "8", "speed": "100", "uplinks": "2", "uplink_speed": "1000", "poe": True, "host": ""}
    entry = settings.save_told_switch(good)
    assert entry["ports"] == 8 and entry["speed"] == 100 and entry["poe"]
    for wrong in ({"ports": "0"}, {"ports": "lots"}, {"speed": "123"}, {"uplinks": "99"}, {"host": "-rf"}, {"name": "<b>"}, {"name": "x" * 61}, {"name": "", "make": "", "model": ""}):
        with pytest.raises(ValueError):
            settings.save_told_switch({**good, **wrong})
    assert settings.save_told_switch({**good, "name": "Shed"}, entry["id"])["name"] == "Shed" and len(settings.values["switches"]["told"]) == 1
    with pytest.raises(ValueError):
        settings.save_told_switch(good, "s-nobody")
    text = settings.backup_markdown("2.2.0", time.time(), {})
    assert "Shed" in text and settings.snmp_name() not in settings.backup_markdown("2.2.0", time.time(), {})


# ------------------------------------------------------------------ the pages, through the web server
@pytest.fixture
def office(client, auth, switch):
    """Box Beacon watching the pretend switch, with a printer behind it that has an agent."""
    from app import main
    main.settings.values["switches"]["watch"] = [{"id": "bccf4f000001", "host": "127.0.0.1", "name": "", "snmp": "looking-only"}]
    one = SwitchCollector(main.settings.values["switches"]["watch"][0], main.book, main.cfg, Snmp(timeout=.5, tries=1, port=switch.port))

    async def look():
        """One look at the switch."""
        try:
            return await one.collect()
        finally:
            await one.close()
    main.store.replace_source(one.source, asyncio.run(look()))
    main.scan.macs["192.168.77.60"] = PRINTER
    client.post("/api/agent/report", headers={"Authorization": f"Bearer {main.cfg['agents']['token']}"}, json={"id": "printserver", "name": "Print server", "type": "linux", "ip": "192.168.77.60", "metrics": {}, "disks": []})
    main.network.changed()
    yield main
    client.delete("/api/devices/agent:printserver", headers=auth)
    for told in list(main.settings.values["switches"]["told"]):
        client.delete(f"/api/switches/told:{told['id']}", headers=auth)
    client.delete("/api/switches/switch:bccf4f000001", headers=auth)
    main.scan.macs.pop("192.168.77.60")
    main.settings.values["switches"].update(watch=[], told=[], not_switches=[])
    main.settings.values["behind"] = {"set": {}, "ports": {}}
    main.network.changed()


def test_the_switches_page_says_what_is_on_each_port(client, auth, office):
    view = client.get("/api/network/switches", headers=auth).json()
    row = next(s for s in view["switches"] if s["id"] == "switch:bccf4f000001")
    assert row["kind"] == "asked" and row["version"] == "2.80(ABTQ.0)" and len(row["ports"]) == 8
    assert row["on"]["1"]["name"] == "Print server" and row["on"]["1"]["device"] == "agent:printserver" and row["on"]["1"]["tag"] == "PRINT S"
    assert row["on"]["2"]["name"].startswith("Yealink") and row["on"]["2"]["mac"] == PHONE
    # The device page and the emails know it's behind the switch.
    shown = {d["id"]: d for d in client.get("/api/state", headers=auth).json()["devices"]}
    assert shown["agent:printserver"]["behind"] == shown["agent:printserver"]["link_found"] == "switch:bccf4f000001" and shown["switch:bccf4f000001"]["type"] == "switch"


def test_adding_a_switch_by_hand_and_moving_things(client, auth, office):
    core = "switch:bccf4f000001"
    assert client.get(f"/api/network/port?switch={core}&port=8", headers=auth).json()["names"]
    told = client.post("/api/switches", headers=auth, json={"make": "CONETCH", "model": "10-port", "name": "Outdoor switch", "ports": 8, "speed": 100, "uplinks": 2, "poe": True, "to": core, "port": "8"})
    assert told.status_code == 200
    ident = told.json()["id"]
    office.store.replace_source("told:switches", office.network.told_devices({}))
    office.network.changed()
    drawn = client.get("/api/network/map", headers=auth).json()
    assert drawn["about"][ident]["where"]["to"] == core and drawn["about"][ident]["where"]["how"] == "told" and drawn["about"][f"mac:{SHED}"]["where"]["to"] == ident
    device = office.store.devices[ident]
    assert device.status == Status.OK and device.checks[0].detail == "Port 8 of Office switch is connected"
    # Its port goes dead: that's the only way to tell that a switch with nothing to say has stopped.
    office.book.live[core]["ports"]["8"]["up"] = False
    assert office.network.told_devices({})[0].summary == "Connection – Port 8 of Office switch has nothing on it: it's off or unplugged"
    # Move the print server by hand, then let Box Beacon work it out again.
    assert client.put("/api/joins/agent:printserver", headers=auth, json={"to": ident, "port": "3"}).status_code == 200
    assert office.network.connected_through("agent:printserver") == ident and office.network.found_link("agent:printserver") == ""
    client.put("/api/joins/agent:printserver", headers=auth, json={"to": ""})
    assert office.network.connected_through("agent:printserver") == core
    assert client.put("/api/joins/agent:printserver", headers=auth, json={"to": "nobody"}).status_code == 400
    assert client.put("/api/joins/agent:printserver", headers=auth, json={"to": ident, "port": "<b>"}).status_code == 400
    assert client.put(f"/api/switches/{ident}", headers=auth, json={"name": "Shed switch", "ports": 8, "to": core, "port": "8"}).status_code == 200
    assert office.settings.values["switches"]["told"][0]["name"] == "Shed switch"
    assert client.delete(f"/api/switches/{ident}", headers=auth).status_code == 200 and client.delete(f"/api/switches/{ident}", headers=auth).status_code == 404
    assert not office.settings.values["behind"]["set"]


def test_find_switches_is_for_admins_and_never_shows_a_name_elsewhere(client, auth, office):
    view = client.get("/api/switch-finder", headers=auth).json()
    assert view["done"][0]["name"] == "Office switch" and view["done"][0]["used"] == 3 and view["name"] == office.settings.snmp_name()
    assert view["name"] not in client.get("/api/network/switches", headers=auth).text + client.get("/api/network/map", headers=auth).text + client.get("/api/state", headers=auth).text
    assert "looking-only" not in client.get("/api/switch-finder", headers=auth).text
    assert client.post("/api/switch-finder/try", headers=auth, json={"host": "8.8.8.8"}).status_code == 400
    assert client.put("/api/switches/switch:bccf4f000001", headers=auth, json={"name": "Core"}).status_code == 200
    assert office.settings.values["switches"]["watch"][0]["name"] == "Core"


def test_the_map_for_a_phone_counts_instead_of_drawing_dots(client, auth, office):
    wide, narrow = (client.get(f"/api/network/map{more}", headers=auth).json() for more in ("", "?narrow=1"))
    assert wide["centre"] == narrow["centre"] == "switch:bccf4f000001" and wide["count"] >= 4
    assert not [s for s in narrow["spots"] if s["kind"] in ("dot", "leaf")] and max(s["count"] for s in narrow["spots"]) >= 3
    assert {tuple(line) for line in wide["lines"]} and wide["frame"][2] > 100
