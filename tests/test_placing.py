"""
Tests for app/placing.py: which port each thing is drawn in, and for the addresses that put things there.

Run with: pytest tests/test_placing.py
"""

import pytest

from app.models import Status
from app.placing import fill_in, free_ports, nothing_known, ports_of_told, put_names_on

from .pretend_switch import PRINTER, SHED


def thing(name, **more):
    """Something on a switch, as app/network.py describes it."""
    return {**nothing_known(), "id": f"mac:{name}", "name": name, **more}


# ------------------------------------------------------------------ the rules, on their own
def test_ports_of_a_switch_added_by_hand():
    ports = ports_of_told(8, 2)
    assert [p["number"] for p in ports] == [str(n) for n in range(1, 11)]
    assert [p["number"] for p in ports if p["uplink"]] == ["9", "10"] and not any(p["up"] for p in ports)


def test_known_ports_win_and_the_rest_fill_the_gaps():
    ports, on = ports_of_told(4, 0), {"2": thing("Camera")}
    spare = fill_in(on, [thing("Plug 10"), thing("Plug 2")], free_ports(ports, on, told=True), thing("Main switch"))
    assert [(port, on[port]["name"], on[port].get("filled", False)) for port in sorted(on)] == \
        [("1", "Plug 2", True), ("2", "Camera", False), ("3", "Plug 10", True), ("4", "Main switch", True)], "the way out goes last, and Plug 2 comes before Plug 10"
    assert spare == []


def test_what_does_not_fit_is_given_back():
    on = {}
    assert fill_in(on, [thing("A"), thing("B"), thing("C")], ["1"]) == ["B", "C"] and list(on) == ["1"]
    assert fill_in({}, [], []) == [] and fill_in({}, [thing("A")], [], thing("Up")) == ["A"]


def test_only_ports_in_use_are_filled_on_a_switch_that_says_which_those_are():
    ports = ports_of_told(4, 0)
    ports[2]["up"] = ports[3]["up"] = True
    assert free_ports(ports, {"3": thing("Known")}, told=False) == ["4"] and free_ports(ports, {}, told=True) == ["1", "2", "3", "4"]


def test_a_name_someone_typed_wins_over_the_one_worked_out():
    on = {"1": thing("Espressif 1a:2b", address="192.168.1.9")}
    named = [{"id": "n-1", "name": "Shed heater", "port": "1"}, {"id": "n-2", "name": "Pond pump", "port": "2"}, {"id": "n-3", "name": "Lamp", "port": ""}, {"id": "n-4", "name": "Gone", "port": "40"}]
    loose = put_names_on(on, named, {"1", "2", "3"}, str.upper)
    assert on["1"]["name"] == "Shed heater" and on["1"]["address"] == "192.168.1.9" and on["1"]["tag"] == "SHED HEATER"
    assert on["2"]["name"] == "Pond pump" and on["2"]["named"] == "n-2" and [one["name"] for one in loose] == ["Lamp", "Gone"]


# ------------------------------------------------------------------ through the web server
@pytest.fixture
def shed(client, auth, office):
    """A 4-port switch added by hand on port 8 of the pretend one, where the switch sees a device."""
    told = client.post("/api/switches", headers=auth, json={"make": "Generic", "model": "4-port", "name": "Shed switch", "ports": 4, "speed": 100, "to": "switch:bccf4f000001", "port": "8"}).json()["id"]
    office.store.replace_source("told:switches", office.network.told_devices({}))
    office.network.changed()
    return told


def page(client, auth, switch_id):
    """One switch, as its page has it."""
    return next(s for s in client.get("/api/network/switches", headers=auth).json()["switches"] if s["id"] == switch_id)


def test_a_switch_added_by_hand_has_a_page_with_ports(client, auth, office, shed):
    row = page(client, auth, shed)
    assert row["kind"] == "told" and len(row["ports"]) == 4 and row["gauges"] == {} and row["version"] == ""
    assert row["on"]["4"]["name"] == "Office switch" and row["on"]["4"]["filled"] and row["on"]["4"]["way_out"], "its own cable is drawn in the last port"
    assert row["on"]["1"]["mac"] == SHED and row["on"]["1"]["filled"], "what the switch above sees on that port is on it"
    assert [p["number"] for p in row["ports"] if p["up"]] == ["1", "4"]


def test_adding_and_moving_things_on_a_switch(client, auth, office, shed):
    put = lambda **body: client.post(f"/api/switches/{shed}/ports", headers=auth, json=body)  # noqa: E731
    # A name Box Beacon doesn't know is kept as a name, in the port that was given.
    assert put(name="  Shed   heater ", port="1").json() == {"known": False}
    row = page(client, auth, shed)
    assert row["on"]["1"]["name"] == "Shed heater" and not row["on"]["1"].get("filled") and row["on"]["2"]["mac"] == SHED, "what was only filled in moves along"
    # One it does know moves here. Without a port, it goes in the next free one.
    assert put(name="print server").json() == {"known": True} and office.network.connected_through("agent:printserver") == shed
    row = page(client, auth, shed)
    assert {row["on"]["2"]["mac"], row["on"]["3"]["mac"]} == {SHED, PRINTER} and row["spare"] == []
    # When it's full, the page says what's left over.
    put(name="Pond pump")
    row = page(client, auth, shed)
    assert len(row["on"]) == 4 and len(row["spare"]) == 1
    # Say which port each is in: a device, a name, and the switch's own cable.
    move = lambda thing_id, port: client.put(f"/api/switches/{shed}/ports", headers=auth, json={"thing": thing_id, "port": port}).status_code  # noqa: E731
    named = office.settings.values["switches"]["named"]
    pump = next(n["id"] for n in named if n["name"] == "Pond pump")
    assert move("agent:printserver", "3") == move(pump, "2") == move("switch:bccf4f000001", "1") == 200
    row = page(client, auth, shed)
    assert row["on"]["3"]["device"] == "agent:printserver" and row["on"]["2"]["named"] == pump and not row["on"]["3"].get("filled")
    assert row["on"]["1"]["name"] == "Shed heater", "a port someone has named isn't taken by the way out"
    assert client.delete(f"/api/switches/{shed}/ports/{pump}", headers=auth).status_code == 200 and client.delete(f"/api/switches/{shed}/ports/{pump}", headers=auth).status_code == 404
    assert move("agent:printserver", "") == 200 and page(client, auth, shed)["on"]


def test_odd_answers_are_refused(client, auth, office, shed):
    assert client.post("/api/switches/told:nobody/ports", headers=auth, json={"name": "x"}).status_code == 404
    for wrong in ({"name": ""}, {"name": "x" * 61}, {"name": "<b>"}, {"name": "Lamp", "port": "<b>"}, {"name": None, "port": ["1"]}):
        assert client.post(f"/api/switches/{shed}/ports", headers=auth, json=wrong).status_code == 400, wrong
    assert client.put(f"/api/switches/{shed}/ports", headers=auth, json={"thing": "nobody", "port": "1"}).status_code in (400, 404)
    assert client.put(f"/api/switches/{shed}/ports", headers=auth, json={"thing": "n-nobody", "port": "1"}).status_code == 404


def test_names_on_a_switch_that_answers(client, auth, office):
    """A port that's in use but silent can be named, and the name goes when the switch does."""
    core = "switch:bccf4f000001"
    assert client.post(f"/api/switches/{core}/ports", headers=auth, json={"name": "Till", "port": "1"}).status_code == 200
    row = page(client, auth, core)
    assert row["on"]["1"]["name"] == "Till" and row["on"]["1"]["device"] == "agent:printserver" and row["ports"][0]["up"]
    # A new name on the same port takes the place of the old one.
    client.post(f"/api/switches/{core}/ports", headers=auth, json={"name": "Card reader", "port": "1"})
    assert [n["name"] for n in office.settings.values["switches"]["named"]] == ["Card reader"]
    assert office.store.devices[core].status in (Status.OK, Status.WARN)
    office.settings.remove_switch("bccf4f000001")
    assert office.settings.values["switches"]["named"] == []


def test_only_admins_may_change_whats_on_a_switch():
    from app.users import may
    for role in ("reader", "power"):
        assert not may(role, "POST", "/api/switches/told:s-1/ports") and not may(role, "PUT", "/api/switches/told:s-1/ports") and not may(role, "DELETE", "/api/switches/told:s-1/ports/n-1")
