"""
Tests for device types and areas (app/device_types.py) and the Device types
settings: which tab each device goes in, and how people can change it.
"""

import pytest

from app.device_types import AREAS, TYPES, area_of, check_short, short_name, sort_device
from app.models import Check, Device, Status

NONE = {"assign": {}, "rules": []}


def device(name, category="service", source="checks", ident=None, **info):
    return Device(id=ident or f"{source}:{name}", name=name, category=category, source=source,
                  checks=[Check("Reachable", Status.OK)], info=info)


def test_where_a_device_came_from_decides_its_type():
    assert sort_device(device("NAS2", "qnap", "qnap:NAS2"), NONE).type == "storage"
    assert sort_device(device("Home Assistant", "homeassistant", "homeassistant:HA"), NONE).type == "automation"
    assert sort_device(device("Pi Beacon", "pi", "agent"), NONE).type == "server"
    assert sort_device(device("Docker host", "linux", "agent"), NONE).type == "server"
    assert sort_device(device("Office PC", "windows", "agent", OS="Windows 11 Pro"), NONE).type == "computer"
    assert sort_device(device("DC1", "windows", "agent", OS="Windows Server 2022"), NONE).type == "server"
    assert sort_device(device("Website", URL="https://example.com"), NONE).type == "website"
    assert sort_device(device("Internet", "network", "unifi:Office", ident="unifi:Office:internet"), NONE).type == "connection"


def test_unifi_models_are_certain():
    for model, wanted in [("UDM-Pro", "firewall"), ("USW-24-PoE", "switch"), ("U6-Lite", "wifi"), ("U7 Pro", "wifi"),
                          ("Cloud Gateway Ultra", "firewall"), ("USW Flex Mini", "switch")]:
        sorted_as = sort_device(device("Hall", "network", "unifi:Office", Model=model), NONE)
        assert (sorted_as.type, sorted_as.sure) == (wanted, True), model


def test_names_are_only_a_best_guess():
    for name, wanted in [("Office printer", "printer"), ("Doorbell", "doorbell"), ("Annke NVR", "recorder"),
                         ("APC UPS", "ups"), ("Yealink phone", "phone"), ("Pi-hole DNS", "app"),
                         ("Mark's iPhone", "mobile"), ("Reception iPad", "tablet"), ("HP laptop", "computer"),
                         ("Office PC", "computer"), ("File server", "server"), ("Pi 4 garage", "server"),
                         ("Internet (Cloudflare DNS)", "connection")]:
        sorted_as = sort_device(device(name), NONE)
        assert (sorted_as.type, sorted_as.sure) == (wanted, False), name
    # "cam" must be a whole word or the end of one: a webcam is a camera, Cambridge is not.
    assert sort_device(device("Webcam"), NONE).type == "camera"
    assert sort_device(device("Cambridge office"), NONE).type == "other"
    unknown = sort_device(device("Box-7F3A"), NONE)
    assert (unknown.type, unknown.sure) == ("other", False)


def test_your_choice_beats_your_rules_which_beat_the_built_in_list():
    printer = device("Office printer", IP="192.168.2.5")
    rules = {"assign": {}, "rules": [{"field": "address_starts", "value": "192.168.2.", "type": "automation"}]}
    assert sort_device(printer, rules).type == "automation"
    rules["assign"][printer.id] = "camera"
    chosen = sort_device(printer, rules)
    assert (chosen.type, chosen.sure, chosen.how) == ("camera", True, "You chose this")


def test_every_type_belongs_to_an_area():
    assert {area_of(key) for key in TYPES} == set(AREAS) == {"network", "hardware", "phones", "cctv", "iot", "internet", "software", "other"}


# ------------------------------------------------------------------ the API
def test_device_types_need_the_login(client):
    assert client.get("/api/device-types").status_code == 401


def test_choose_a_type_and_add_a_rule(client, auth):
    from app.main import store

    store.upsert(device("Box-7F3A", ident="checks:box"))
    view = client.get("/api/device-types", headers=auth).json()
    box = next(d for d in view["devices"] if d["id"] == "checks:box")
    assert box["type"] == "other" and box["sure"] is False

    answer = client.put("/api/device-types/devices/checks:box", headers=auth, json={"type": "printer"})
    assert answer.status_code == 200
    box = next(d for d in answer.json()["devices"] if d["id"] == "checks:box")
    assert (box["type"], box["chosen"]) == ("printer", True)
    state = client.get("/api/state", headers=auth).json()
    assert next(d for d in state["devices"] if d["id"] == "checks:box")["area"] == "hardware"
    assert any(t["key"] == "printer" for a in state["areas"] for t in a["types"])

    assert client.put("/api/device-types/devices/checks:box", headers=auth, json={"type": "toaster"}).status_code == 400
    client.put("/api/device-types/devices/checks:box", headers=auth, json={"type": "auto"})

    added = client.post("/api/device-types/rules", headers=auth, json={"field": "name_contains", "value": "box", "type": "ups"})
    assert added.status_code == 200
    assert next(d for d in added.json()["devices"] if d["id"] == "checks:box")["type"] == "ups"
    again = client.post("/api/device-types/rules", headers=auth, json={"field": "name_contains", "value": "BOX", "type": "ups"})
    assert again.status_code == 400 and "already" in again.json()["detail"]
    assert client.delete("/api/device-types/rules/0", headers=auth).status_code == 200
    assert client.delete("/api/device-types/rules/0", headers=auth).status_code == 404
    backup = client.get("/api/settings/backup", headers=auth).text
    assert "## Device types" in backup


# ------------------------------------------------------------------ short names in the bubbles
@pytest.mark.parametrize("name, short", [
    ("NAS1", "NAS1"),                 # short enough already
    ("Main office PC", "MO PC"),      # initials, with well-known words kept whole
    ("LabNAS 1", "LNAS1"),
    ("LabNAS1", "LNAS1"),             # split where small letters meet capitals and digits
    ("File server", "FS"),
    ("Warehouse AP", "W AP"),
    ("NAS10 Backup", "NAS10"),
    ("Home Assistant", "HA"),
    ("", "?"),
])
def test_short_names_are_made_from_the_name(name, short):
    assert short_name(name) == short
    assert len(short_name(name)) <= 5


def test_short_names_typed_in_settings_are_checked():
    assert check_short(" mo  pc ") == "MO PC"
    for bad in ("TOOLONG", "a/b", "", "   "):
        with pytest.raises(ValueError, match="1 to 5"):
            check_short(bad)


def test_choose_a_short_name_for_a_bubble(client, auth):
    from app.main import store

    store.upsert(device("Main office PC", ident="checks:mopc"))
    state = client.get("/api/state", headers=auth).json()
    assert next(d for d in state["devices"] if d["id"] == "checks:mopc")["short"] == "MO PC"

    answer = client.put("/api/device-types/devices/checks:mopc", headers=auth, json={"short": "boss"})
    row = next(d for d in answer.json()["devices"] if d["id"] == "checks:mopc")
    assert (row["short"], row["short_auto"], row["short_chosen"]) == ("BOSS", "MO PC", True)
    state = client.get("/api/state", headers=auth).json()
    assert next(d for d in state["devices"] if d["id"] == "checks:mopc")["short"] == "BOSS"
    assert "| Main office PC | BOSS |" in client.get("/api/settings/backup", headers=auth).text

    bad = client.put("/api/device-types/devices/checks:mopc", headers=auth, json={"short": "much too long"})
    assert bad.status_code == 400 and "1 to 5" in bad.json()["detail"]
    assert client.put("/api/device-types/devices/checks:mopc", headers=auth, json={}).status_code == 400
    client.put("/api/device-types/devices/checks:mopc", headers=auth, json={"short": ""})
    state = client.get("/api/state", headers=auth).json()
    assert next(d for d in state["devices"] if d["id"] == "checks:mopc")["short"] == "MO PC"

