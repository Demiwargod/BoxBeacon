"""
Tests for adding things from the New devices screen (app/api_new_devices.py and
app/settings.py): one at a time or many, following them to a new address, and
what an upgrade does with things that weren't recognised before.
"""

import json
import time

import pytest

from app.collectors.watched import device_id_of
from app.device_types import AREAS
from app.settings import MAX_CHECKS, Settings

PLUGS = {f"192.168.88.{n}": f"48:e1:e9:00:0b:{n:02x}" for n in range(20, 24)}


@pytest.fixture
def found(client, auth):
    """New devices with four Meross plugs, a printer, a Pi and something nobody knows. Everything is put back afterwards."""
    from app import main
    now = time.time()
    rows = [(address, mac, "Meross Smart Plug", "unknown") for address, mac in PLUGS.items()]
    rows += [("192.168.88.30", "00:80:77:00:0b:30", "", "printer"), ("192.168.88.40", "b8:27:eb:00:0b:40", "", "pi"), ("192.168.88.50", "", "", "unknown")]
    for address, mac, name, kind in rows:
        main.store.db.execute("INSERT OR REPLACE INTO found VALUES (?,?,?,'',?,?,?,0)", (address, mac, name, kind, now, now))
        if mac:
            main.scan.macs[address] = mac
    before = json.loads(json.dumps(main.settings.values["watch"])), json.loads(json.dumps(main.settings.values["device_types"]))
    yield main
    client.post("/api/checks/stop", headers=auth, json={"devices": [device_id_of(c["id"]) for c in main.settings.values["watch"]["checks"]]})
    main.settings.values["watch"], main.settings.values["device_types"] = before
    main.store.db.execute("DELETE FROM found")
    for address, *_ in rows:
        main.scan.macs.pop(address, None)
    main.scan.unifi_at.clear()


# ------------------------------------------------------------------ what the page is told
def test_everything_found_has_a_heading_and_a_group(client, auth, found):
    view = client.get("/api/scan", headers=auth).json()
    shown = {i["address"]: i for i in view["new"]}
    assert {(i["area"], i["group"], i["suggested"]) for a, i in shown.items() if a in PLUGS} == {("iot", "Meross smart plugs", "plug")}
    assert (shown["192.168.88.30"]["area"], shown["192.168.88.30"]["name"]) == ("hardware", "Brother printer 0b:30")
    assert shown["192.168.88.50"]["group"] == "Not recognised" and shown["192.168.88.50"]["area"] == "other"
    assert set(view["headings"]) == set(AREAS) and all(i["area"] in view["headings"] for i in view["new"])


def test_smart_devices_have_a_place_in_the_menu_before_theyre_watched(client, auth, found):
    """IoT, then smart plugs, then Meross: nobody has to add anything to see it."""
    menu = lambda: client.get("/api/state", headers=auth).json()["menu"]["found"]  # noqa: E731
    assert menu() == [{"area": "iot", "type": "plug", "maker": "Meross", "count": 4, "name": "Meross Smart Plug"}], "a printer has its own place, a Pi needs a line pasted on it, and the last isn't recognised"
    client.post("/api/checks/many", headers=auth, json={"addresses": list(PLUGS)[:3]})
    assert [(f["maker"], f["count"]) for f in menu()] == [("Meross", 1)]
    state = client.get("/api/state", headers=auth).json()
    assert [h["key"] for h in state["headings"]] == list(AREAS) and all(h["label"] and h["icon"] for h in state["headings"])


# ------------------------------------------------------------------ several at once
def test_add_a_whole_group(client, auth, found):
    told = client.post("/api/checks/many", headers=auth, json={"addresses": [*PLUGS, "192.168.88.99"]})  # one of them isn't there
    assert told.status_code == 200 and told.json()["added"] == 4
    checks = found.settings.values["watch"]["checks"]
    assert [c["name"] for c in checks] == ["Meross Smart Plug", "Meross Smart Plug 2", "Meross Smart Plug 3", "Meross Smart Plug 4"]
    assert {c["host"]: c["mac"] for c in checks} == PLUGS
    ids = [device_id_of(c["id"]) for c in checks]
    assert {found.settings.values["device_types"]["assign"][i] for i in ids} == {"plug"}
    assert not {i["address"] for i in told.json()["new"]} & set(PLUGS)  # they've left the list at once, so pressing twice can't add them twice
    assert client.post("/api/checks/many", headers=auth, json={"addresses": list(PLUGS)}).status_code == 404
    # Then stop them all again, and they come back as new.
    stopped = client.post("/api/checks/stop", headers=auth, json={"devices": [*ids, "agent:somebody"]})
    assert stopped.json() == {"stopped": 4} and found.settings.values["watch"]["checks"] == [] and not set(ids) & set(found.settings.values["device_types"]["assign"])
    assert set(PLUGS) <= {i["address"] for i in client.get("/api/scan", headers=auth).json()["new"]}
    assert client.post("/api/checks/stop", headers=auth, json={"devices": ids}).status_code == 404


def test_computers_cant_be_added_all_at_once(client, auth, found):
    """Each one needs a line pasted on it, so nothing in the group is added."""
    told = client.post("/api/checks/many", headers=auth, json={"addresses": [*PLUGS, "192.168.88.40"]})
    assert told.status_code == 400 and "one at a time" in told.json()["detail"] and found.settings.values["watch"]["checks"] == []


def test_there_is_a_limit_and_it_says_how_much_room_is_left(client, auth, found):
    full = [{"id": f"x{n}", "name": f"Thing {n}", "how": "ping", "host": "127.0.0.1"} for n in range(MAX_CHECKS - 2)]
    found.settings.values["watch"]["checks"] = full
    told = client.post("/api/checks/many", headers=auth, json={"addresses": list(PLUGS)})
    found.settings.values["watch"]["checks"] = []
    assert told.status_code == 400 and "room for 2 more" in told.json()["detail"]


def test_something_nobody_recognises_is_sorted_later(client, auth, found):
    """Its type isn't fixed as Other, so it moves by itself once Box Beacon knows more."""
    client.post("/api/checks/many", headers=auth, json={"addresses": ["192.168.88.50"]})
    assert len(found.settings.values["watch"]["checks"]) == 1 and found.settings.values["device_types"]["assign"] == {}


def test_ignore_a_whole_group_and_bring_it_back(client, auth, found):
    view = client.post("/api/scan/ignore", headers=auth, json={"addresses": list(PLUGS), "ignored": True}).json()
    assert {i["address"] for i in view["ignored"]} == set(PLUGS) and not {i["address"] for i in view["new"]} & set(PLUGS)
    view = client.post("/api/scan/ignore", headers=auth, json={"addresses": list(PLUGS), "ignored": False}).json()
    assert view["ignored"] == []
    assert client.post("/api/scan/ignore", headers=auth, json={"addresses": ["192.168.88.99"], "ignored": True}).status_code == 404


@pytest.mark.parametrize("where, body", [("many", {"addresses": "192.168.88.20"}), ("many", {}), ("stop", {"devices": 7}), ("stop", {})])
def test_nonsense_is_turned_away(client, auth, found, where, body):
    assert client.post(f"/api/checks/{where}", headers=auth, json=body).status_code == 404


# ------------------------------------------------------------------ following something to its new address
def test_a_new_address_is_followed(client, auth, found):
    """Networks hand out addresses, and a plug that gets another one is still the same plug."""
    client.post("/api/checks/many", headers=auth, json={"addresses": ["192.168.88.20"]})
    check = found.settings.values["watch"]["checks"][0]
    found.scan.learn([{"ip": "192.168.88.77", "mac": PLUGS["192.168.88.20"]}], unifi=True)
    found.follow_addresses()
    assert check["host"] == "192.168.88.77" and check["name"] == "Meross Smart Plug"
    found.follow_addresses()
    assert check["host"] == "192.168.88.77"


def test_following_only_goes_by_hardware_addresses(tmp_path):
    settings = Settings(tmp_path)
    for name, how, host, url in (("By name", "ping", "nas.local", ""), ("By address", "ping", "192.168.1.5", ""), ("Page", "web", "", "http://192.168.1.6:3000"), ("Unknown", "ping", "192.168.1.7", "")):
        settings.add_check(name, how, host, url=url)
    macs = {"192.168.1.5": "48:e1:e9:00:0c:05", "192.168.1.6": "48:e1:e9:00:0c:06"}
    asked = []

    def where_now(mac, address):
        """Everything has moved up by a hundred."""
        asked.append(mac)
        return address.replace("192.168.1.", "192.168.1.10")
    assert settings.follow(where_now, lambda address: macs.get(address, "")) == [] and asked == []  # the first time, it only notes them down
    assert settings.follow(where_now, lambda address: macs.get(address, "")) == ["By address", "Page"]
    checks = {c["name"]: c for c in Settings(tmp_path).values["watch"]["checks"]}  # as saved
    assert checks["By name"]["host"] == "nas.local" and checks["By address"]["host"] == "192.168.1.105" and checks["Page"]["url"] == "http://192.168.1.106:3000"
    assert checks["Unknown"] == {**checks["Unknown"], "host": "192.168.1.7"} and "mac" not in checks["Unknown"]


# ------------------------------------------------------------------ which 3D printer it is, and upgrading
def test_choose_which_3d_printer_it_is(client, auth, found):
    client.post("/api/checks", headers=auth, json={"name": "Workshop", "how": "ping", "host": "127.0.0.1", "type": "printer3d"})
    ident = device_id_of(found.settings.values["watch"]["checks"][0]["id"])
    view = client.get(f"/api/printers-3d?device={ident}", headers=auth).json()
    assert "Creality" in str(view) and "K1C" in str(view)
    assert client.put(f"/api/device-types/devices/{ident}", headers=auth, json={"model": "Creality K1C"}).status_code == 200
    shown, waited = None, 0
    while not shown and waited < 50:  # its first look happens in the background
        time.sleep(.1)
        waited += 1
        shown = next((d for d in client.get("/api/state", headers=auth).json()["devices"] if d["id"] == ident), None)
    assert (shown["type"], shown["maker"], shown["model"], shown["group"]) == ("printer3d", "Creality", "Creality K1C", "Creality 3D printers")
    assert client.put(f"/api/device-types/devices/{ident}", headers=auth, json={"model": "Toaster 9000"}).status_code == 400
    client.put(f"/api/device-types/devices/{ident}", headers=auth, json={"model": ""})
    assert found.settings.values["device_types"]["model"] == {}


def test_an_upgrade_looks_again_at_what_wasnt_recognised(tmp_path):
    """Up to 2.2, adding a 3D printer from New devices put it in Other for good."""
    types = {"assign": {"watched:added:k1c": "other", "watched:added:tv": "computer", "agent:box": "other"}, "rules": [], "short": {}}
    (tmp_path / "settings.json").write_text(json.dumps({"device_types": types}), encoding="utf-8")
    settings = Settings(tmp_path)
    assert settings.values["device_types"]["assign"] == {"watched:added:tv": "computer", "agent:box": "other"}
    # From now on, Other means Other.
    settings.values["device_types"]["assign"]["watched:added:odd"] = "other"
    settings.save()
    assert Settings(tmp_path).values["device_types"]["assign"]["watched:added:odd"] == "other"


def test_planned_downtime_still_covers_what_it_did(tmp_path):
    """CCTV, phones and tablets have moved out of Hardware. Nobody should be woken by a camera that used to be covered."""
    windows = [{"id": "m-1", "name": "Sunday", "targets": [{"kind": "area", "id": "hardware"}, {"kind": "device", "id": "agent:pc"}], "repeat": "weekly", "days": [6], "start": "02:00", "end": "03:00"},
               {"id": "m-2", "name": "Network", "targets": [{"kind": "area", "id": "network"}], "repeat": "daily", "start": "04:00", "end": "05:00"}, {"id": "m-3", "name": "All", "targets": [{"kind": "all", "id": ""}], "repeat": "daily", "start": "04:00", "end": "05:00"}]
    (tmp_path / "settings.json").write_text(json.dumps({"maintenance": {"windows": windows}}), encoding="utf-8")
    settings = Settings(tmp_path)
    covered = {w["id"]: [t["id"] for t in w["targets"]] for w in settings.values["maintenance"]["windows"]}
    assert covered == {"m-1": ["hardware", "agent:pc", "cctv", "phones"], "m-2": ["network"], "m-3": [""]}
    settings.values["maintenance"]["windows"][0]["targets"] = [{"kind": "area", "id": "hardware"}]  # someone decides otherwise
    settings.save()
    assert Settings(tmp_path).values["maintenance"]["windows"][0]["targets"] == [{"kind": "area", "id": "hardware"}]
