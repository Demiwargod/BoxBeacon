"""
Tests for what's connected to what, as the pages show it (app/network.py): the
"Connected devices" and "Running on it" tabs, names on the Map, a NAS with
several sockets, and programs shown on the machine they run on.
"""

import pytest

from app.joins import INTERNET, Thing, hidden_id, work_out
from app.models import Check, Device, Status
from app.scan import same_box, without_tail
from tests.test_joins import CORE, SECOND, mac, sees, things

GATE, SWITCH, AP, NAS = "unifi:unifi:gate", "unifi:unifi:sw", "unifi:unifi:ap", "qnap:nas"
SOCKETS = ["24:5e:be:00:0d:01", "24:5e:be:00:0d:02"]


def card(ident, name, category="network", detail="Online", **info):
    """A device that's fine."""
    return Device(id=ident, name=name, category=category, source=ident.rpartition(":")[0], info={k: v for k, v in info.items() if v}, checks=[Check("Connection", Status.OK, detail)])


@pytest.fixture
def office(client, monkeypatch):
    """A gateway, a switch and an access point from UniFi, a NAS, a program on the NAS, and things UniFi knows about that nobody watches."""
    from app import main
    before = dict(main.store.devices)
    main.store.devices.clear()
    nas = card(NAS, "Studio-NAS1", "storage", IP="192.168.99.20")
    nas.macs = [SOCKETS[0]]
    guard = card("watched:added:dns", "AdGuard page", "service", URL="http://192.168.99.20:3000")
    cloud = card("watched:added:shop", "Shop website", "service", URL="https://shop.example")
    for one in (card(GATE, "Gateway", Model="UCG Ultra", IP="192.168.99.1"), card(SWITCH, "Office switch", Model="USW 24", IP="192.168.99.2"), card(AP, "Lounge", Model="U6 Pro", IP="192.168.99.3"), nas, guard, cloud):
        main.store.devices[one.id] = one
    seen = [("192.168.99.50", "ec:71:db:00:0d:50", "ec:71:db:00:0d:50", SWITCH), ("192.168.99.51", "a2:00:00:00:0d:51", "Sams-iPhone", AP), ("192.168.99.52", "48:e1:e9:00:0d:52", "Meross Smart Plug", AP),
            ("192.168.99.20", SOCKETS[0], "Studio-NAS1", SWITCH), ("192.168.99.21", SOCKETS[1], "Studio-NAS1 0d:02", SWITCH)]
    neighbours = [{"ip": ip, "mac": address, "name": name, "behind": behind} for ip, address, name, behind in seen]
    kept = dict(main.scan.macs), dict(main.scan.names), dict(main.wired_to)
    monkeypatch.setattr(main.network, "neighbours", lambda: neighbours)
    monkeypatch.setitem(main.wired_to, AP, (SWITCH, "8"))
    main.store.devices[AP].behind, main.store.devices[AP].behind_port = SWITCH, "8"
    main.store.devices[SWITCH].behind = GATE
    main.learn_from(neighbours, [{"network": "192.168.99.1/24", "name": "Office"}])
    main.network.changed()
    yield main
    main.store.devices.clear()
    main.store.devices.update(before)
    for held, was in zip((main.scan.macs, main.scan.names, main.wired_to), kept):
        held.clear()
        held.update(was)
    main.scan.unifi_at.clear()
    main.scan.unifi_networks.clear()
    main.network.changed()


# ------------------------------------------------------------------ the tabs
def test_the_connected_devices_tab(client, auth, office):
    shown = client.get(f"/api/network/connected/{AP}", headers=auth).json()
    assert [(r["name"], r["type"], r["address"], r["mac"], r["device"]) for r in shown["rows"]] == [
        ("Meross Smart Plug", "plug", "192.168.99.52", "48:e1:e9:00:0d:52", ""), ("Sams-iPhone", "mobile", "192.168.99.51", "a2:00:00:00:0d:51", "")]
    assert shown["kind"] == "wifi" and shown["where"]["to_name"] == "Office switch" and shown["running"] == []
    switch = client.get(f"/api/network/connected/{SWITCH}", headers=auth).json()
    assert [r["name"] for r in switch["rows"]] == ["Reolink camera 0d:50", "Studio-NAS1", "Lounge"], "things without a port first, then by port"
    lounge = switch["rows"][-1]
    assert (lounge["port"], lounge["behind"], lounge["device"], lounge["stage"]) == ("8", 2, AP, "ok")


def test_every_switch_and_access_point_has_the_tab(client, auth, office):
    shown = {d["id"]: (d["connected"], d["running"]) for d in client.get("/api/state", headers=auth).json()["devices"]}
    assert shown[SWITCH] == (3, None) and shown[AP] == (2, None) and shown[GATE] == (1, None)
    assert shown[NAS] == (None, 1), "a NAS has nothing plugged into it, but a program runs on it"
    assert shown["watched:added:shop"] == (None, None)
    office.network.neighbours = lambda: []
    office.wired_to.clear()
    office.store.devices[AP].behind = GATE
    office.network.changed()
    assert next(d for d in client.get("/api/state", headers=auth).json()["devices"] if d["id"] == SWITCH)["connected"] == 0, "still there when nothing's connected"


def test_asking_about_something_that_isnt_there(client, auth, office):
    shown = client.get("/api/network/connected/agent:nobody", headers=auth)
    assert shown.status_code == 200 and shown.json()["rows"] == shown.json()["running"] == []
    assert client.get(f"/api/network/connected/{SWITCH}").status_code == 401


# ------------------------------------------------------------------ names, sockets and programs on the Map
def test_the_map_gives_everything_a_name(client, auth, office):
    about = client.get("/api/network/map", headers=auth).json()["about"]
    camera = about["mac:ec:71:db:00:0d:50"]
    assert (camera["name"], camera["type"], camera["maker"], camera["mac"]) == ("Reolink camera 0d:50", "camera", "Reolink", "ec:71:db:00:0d:50")
    assert not [one["name"] for one in about.values() if one["name"] in ("", "Not named")]


def test_a_nas_with_two_sockets_is_one_thing(client, auth, office):
    about = client.get("/api/network/map", headers=auth).json()["about"]
    assert [one for one in about if "24:5e:be" in one] == [] and [a["name"] for a in about.values()].count("Studio-NAS1") == 1
    # The same goes for one that nobody watches: its sockets are numbered one after another.
    office.store.devices.pop(NAS)
    office.network.changed()
    about = client.get("/api/network/map", headers=auth).json()["about"]
    assert len([one for one in about if "24:5e:be" in one]) == 1


def test_a_program_is_on_its_machine_not_out_on_the_internet(client, auth, office, monkeypatch):
    about = client.get("/api/network/map", headers=auth).json()["about"]
    assert (about["watched:added:dns"]["where"]["to"], about["watched:added:dns"]["where"]["link"]) == (NAS, "inside")
    assert about["watched:added:shop"]["where"]["to"] == INTERNET
    assert [r["name"] for r in client.get(f"/api/network/connected/{NAS}", headers=auth).json()["running"]] == ["AdGuard page"]
    # That goes by where it is, so it's the same when someone has put it under Websites.
    monkeypatch.setitem(office.settings.values["device_types"], "assign", {"watched:added:dns": "website"})
    office.network.changed()
    assert client.get("/api/network/map", headers=auth).json()["about"]["watched:added:dns"]["where"]["to"] == NAS


def test_where_an_events_device_is(office):
    place = office.network.place_of(AP)
    assert (place["to_name"], place["port"], place["behind"], place["hub"]) == ("Office switch", "8", 2, True)
    assert office.network.place_of(GATE)["to_name"] == "" and office.network.place_of("agent:nobody")["behind"] == 0


def test_the_end_of_a_hardware_address_comes_off_a_name():
    assert without_tail("Studio-NAS1 0d:02", SOCKETS[1]) == without_tail("Studio-NAS1", SOCKETS[0]) == without_tail("Studio-NAS1", "") == "Studio-NAS1"
    assert same_box(*SOCKETS) and not same_box(SOCKETS[0], "24:5e:be:00:0e:01") and not same_box(SOCKETS[0], "") and not same_box("", "")


def test_new_devices_is_told_which_networks_unifi_has(client, auth, office):
    assert {"network": "192.168.99.0/24", "name": "Office", "count": 5} in client.get("/api/scan", headers=auth).json()["not_scanned"]


# ------------------------------------------------------------------ the middle of the Map
def test_the_middle_is_the_main_switch_not_the_busiest_access_point():
    phones = [Thing(f"phone{n}", "", "device", {mac(n)}, behind="ap", watched=False) for n in range(20, 50)]
    out = work_out(things(*phones), {"core": sees(**CORE), "second": sees(**SECOND)})
    assert out.centre == "core"


def test_the_middle_without_a_switch_is_the_gateway():
    office = [Thing("gate", "Gateway", "gateway", {mac(1)}), Thing("ap", "Lounge", "wifi", {mac(4)}, behind="gate"), Thing("nas", "NAS", "device", {mac(5)}, behind="gate")]
    assert work_out(office, {}).centre == "gate"
    assert work_out([], {}).centre == ""


def test_a_hidden_switchs_things_are_listed_on_the_switch_it_hangs_off(office):
    """There's no page for a switch nobody can see, so its things are on the page of the one before it, saying so."""
    tvs = [Thing(f"tv{n}", f"TV {n}", "device", {mac(n)}) for n in (10, 11, 12)]
    out = work_out(things(*tvs), {"core": sees(**CORE, p30=[10, 11, 12])})
    assert hidden_id("core", "30") in out.hidden
    connected, running = office.network.joined_to("core", out, {}, out.inside())
    assert {(one, port, unseen) for one, port, unseen in connected if one.startswith("tv")} == {("tv10", "30", True), ("tv11", "30", True), ("tv12", "30", True)} and running == []
