"""
Tests for the pages an office keeps, prints or hands to someone: what's too old (app/too_old.py), Cyber
Essentials (app/cyber.py), what people have written down (app/written_down.py), and app/api_office.py.

Run with: pytest tests/test_office.py
"""

import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.cyber import readiness
from app.models import Device
from app.settings import Settings
from app.too_old import DEBIAN, SERVERS, UBUNTU, WINDOWS_11, TooOld, in_words, last_moment
from app.written_down import WrittenDown

NOW = datetime(2026, 12, 24, 12, 0).timestamp()
MADE = {"cam": ("Hikvision", ""), "sw1": ("Zyxel", "Zyxel GS1900-48HP"), "sw2": ("Zyxel", "Zyxel GS1900-48HP"), "odd": ("", "")}


def machine(ident, system="", kind="computer"):
    """A row the way app/main.py makes them, for something that says it runs `system`."""
    device = Device(ident, ident.upper(), "computers", "test")
    device.info = {"OS": system} if system else {}
    return device, SimpleNamespace(type=kind), "hardware", "ok", None, None


def made_by(device, _kind):
    """Make and model, as app/main.py gives them."""
    maker, model = MADE.get(device.id, ("", ""))
    return {"maker": maker, "model": model}


@pytest.fixture
def old(tmp_path):
    return TooOld(Settings(tmp_path))


# ------------------------------------------------------------------ what's too old
@pytest.mark.parametrize("system, name, state", [
    ("Microsoft Windows 11 Pro (10.0.26100)", "Windows 11 Pro, version 24H2", "ended"), ("Microsoft Windows 11 Enterprise (10.0.26100)", "Windows 11 Enterprise, version 24H2", "ok"),
    ("Microsoft Windows 11 Home (10.0.26200)", "Windows 11 Home, version 25H2", "ok"), ("Microsoft Windows 11 Pro Education (10.0.26100)", "Windows 11 Pro Education, version 24H2", "ended"),
    ("Microsoft Windows 11 Pro (10.0.31000)", "Windows 11 Pro", "ok"), ("Microsoft Windows 10 Pro (10.0.19045)", "Windows 10 Pro", "ended"),
    ("Microsoft Windows 10 Enterprise LTSC (10.0.17763)", "Windows 10 Enterprise LTSC", "ok"), ("Microsoft Windows 10 Enterprise LTSC (10.0.19044)", "Windows 10 Enterprise LTSC", "soon"),
    ("Microsoft Windows 10 IoT Enterprise LTSC (10.0.19044)", "Windows 10 IoT Enterprise LTSC", "ok"), ("Microsoft Windows Server 2012 R2 Standard (6.3.9600)", "Windows Server 2012 R2 Standard", "ended"),
    ("Microsoft Windows Server 2016 Standard (10.0.14393)", "Windows Server 2016 Standard", "soon"), ("Microsoft Windows Server 2025 Datacenter (10.0.26100)", "Windows Server 2025 Datacenter", "ok"),
    ("macOS 27.3.1", "macOS 27", "ok"), ("macOS 14.8.10", "macOS 14", "soon"), ("macOS 12.7", "macOS 12", "ended"), ("macOS 29.0", "macOS 29", "ok"),
    ("Debian GNU/Linux 12 (bookworm)", "Debian 12", "ok"), ("Raspbian GNU/Linux 11 (bullseye)", "Raspberry Pi OS 11", "ended"), ("Debian GNU/Linux 7 (wheezy)", "Debian 7", "ended"),
    ("Ubuntu 22.04.5 LTS", "Ubuntu 22.04", "soon"), ("Ubuntu 24.04.3 LTS", "Ubuntu 24.04", "ok"), ("Ubuntu 23.10", "Ubuntu 23.10", "ended"), ("Ubuntu 28.04 LTS", "Ubuntu 28.04", "ok")])
def test_what_each_system_is_and_when_it_ends(old, system, name, state):
    row, = old.rows([machine("pc", system)], made_by, NOW)
    assert (row["what"], row["state"]) == (name, state), row["why"]
    assert row["why"].endswith(".") and "  " not in row["why"]


def test_one_it_doesnt_know_is_never_called_fine(old):
    for system in ("Alpine Linux v3.21", "Fedora Linux 43", "Microsoft Windows 11 Pro", "Microsoft Windows 11 Pro (10.0.27000)", "Microsoft Windows Server vNext", "Linux 6.12"):
        assert old.rows([machine("pc", system)], made_by, NOW)[0]["state"] == "unknown", system
    assert old.rows([machine("pc")], made_by, NOW) == [], "a computer that says nothing has nothing to say here"


def test_the_words(old):
    row, = old.rows([machine("pc", "Microsoft Windows 11 Pro (10.0.26100)")], made_by, NOW)
    assert row["why"] == "Microsoft stopped fixing security holes in it on 13 October 2026." and row["link"].endswith("windows-11-home-and-pro")
    row, = old.rows([machine("pc", "Ubuntu 22.04.5 LTS")], made_by, NOW)
    assert row["why"] == "Canonical stops fixing security holes in it in May 2027." and row["days"] == 158


def test_it_changes_on_the_day(old):
    ends = last_moment("2027-01-12")
    pc = [machine("pc", "Microsoft Windows Server 2016 Standard (10.0.14393)")]
    assert old.rows(pc, made_by, ends - 60)[0]["state"] == "soon" and old.rows(pc, made_by, ends + 60)[0]["state"] == "ended"
    assert in_words("2028-02") == "February 2028" and last_moment("2028-02") == last_moment("2028-02-29")


def test_the_dates_are_real_dates():
    """A slip while bringing the list up to date shows here, not on somebody's page."""
    for dates in ([d for _, *both in WINDOWS_11.values() for d in both], SERVERS.values(), DEBIAN.values(), UBUNTU.values()):
        assert all(last_moment(d) > 0 for d in dates)
    for ends in (list(SERVERS.values()), list(DEBIAN.values())):
        assert ends == sorted(ends)
    assert all(usual <= longer for _, usual, longer in WINDOWS_11.values())


def test_equipment_is_one_line_for_each_model_and_a_person_answers(old):
    devices = [machine("sw1", kind="switch"), machine("sw2", kind="switch"), machine("cam", kind="camera"), machine("odd", kind="router"), machine("lamp", kind="light")]
    rows = {r["name"]: r for r in old.rows(devices, made_by, NOW)}
    assert set(rows) == {"Zyxel GS1900-48HP", "Hikvision camera", "ODD"} and len(rows["Zyxel GS1900-48HP"]["devices"]) == 2 and {r["state"] for r in rows.values()} == {"unknown"}
    old.answer("Zyxel GS1900-48HP", "ok", "2027-06", "Sam")
    old.answer("Hikvision camera", "old", "", "Sam")
    rows = {r["name"]: r for r in old.rows(devices, made_by, NOW)}
    assert rows["Zyxel GS1900-48HP"]["state"] == "soon" and rows["Zyxel GS1900-48HP"]["why"] == "Sam said it's looked after until June 2027." and rows["Hikvision camera"]["state"] == "ended"
    assert TooOld.count(list(rows.values())) == 1
    old.answer("odd", "ok", "", "Sam")
    assert [r["state"] for r in old.rows(devices, made_by, time.time()) if r["key"] == "odd"] == ["ok"] and [r["state"] for r in old.rows(devices, made_by, time.time() + 400 * 86400) if r["key"] == "odd"] == ["unknown"], "it wears off"
    old.answer("Hikvision camera", "", "", "Sam")
    assert "Hikvision camera" not in old.said
    for says, until in (("maybe", ""), ("ok", "June"), ("ok", "2027-13"), ("old", "2027-06")):
        with pytest.raises(ValueError):
            old.answer("odd", says, until, "Sam")


# ------------------------------------------------------------------ Cyber Essentials
def facts(**more):
    """An office where everything is as it should be, with whatever a test changes."""
    return {"devices": [machine("gw", kind="firewall"), machine("pc", "Microsoft Windows 11 Pro (10.0.26300)")], "too_old": [], "sign_in": [], "strangers": [], "waiting": [], "made_by": made_by,
            "updates": [{"device": "gw", "name": "GW", "why": "ok", "since": None, "skipped": False}], **more}


def states(page):
    """The state of each of the five."""
    return {c["key"]: c["state"] for c in page["controls"]}


def test_a_tidy_office_still_has_things_to_check_by_hand():
    page = readiness(facts(), NOW)
    assert page["to_fix"] == 0 and states(page) == {"firewalls": "ok", "setup": "ok", "updates": "ok", "accounts": "ok", "malware": "look"}
    assert all(c["yourself"] for c in page["controls"]), "Box Beacon can't see passwords or programs, and the page always says so"


def test_what_would_fail(old):
    pcs = [machine("gw", kind="firewall"), machine("a", "Microsoft Windows 10 Pro (10.0.19045)"), machine("b", "Alpine Linux v3.21")]
    updates = [{"device": "a", "name": "A", "why": "security", "since": NOW - 20 * 86400, "skipped": False}, {"device": "b", "name": "B", "why": "security", "since": NOW - 86400, "skipped": False},
               {"device": "gw", "name": "GW", "why": "update", "since": NOW - 30 * 86400, "skipped": False}]
    page = readiness(facts(devices=pcs, too_old=old.rows(pcs, made_by, NOW), updates=updates, sign_in=["admin", "Pat"], strangers=["ESP_1"]), NOW)
    assert states(page) == {"firewalls": "fix", "setup": "fix", "updates": "fix", "accounts": "look", "malware": "look"}
    said = " ".join(f["text"] for c in page["controls"] for f in c["found"])
    for words in ("GW has waited 30 days for new firmware", "nobody recognises: ESP_1", "A: Microsoft stopped fixing security holes in it on 14 October 2025.", "more than 14 days on A", "are waiting on B", "whether B and GW still get security fixes", "admin and Pat sign in with only a password"):
        assert words in said, words
    assert "Add it" in readiness(facts(devices=[]), NOW)["controls"][0]["found"][0]["text"]


def test_the_lists_the_form_asks_for():
    devices = [machine("a", "Microsoft Windows 11 Pro (10.0.26300)"), machine("b", "Microsoft Windows 11 Pro (10.0.26300)"), machine("c", "macOS 27.1"), machine("sw1", kind="switch"), machine("sw2", kind="switch"), machine("tab", kind="tablet")]
    lists = {entry["name"]: entry["rows"] for entry in readiness(facts(devices=devices), NOW)["lists"]}
    assert lists["Computers and laptops"] == [["Windows 11 Pro, version 26H2", 2, ["A", "B"]], ["macOS 27", 1, ["C"]]]
    assert lists["Network equipment"] == [["Zyxel GS1900-48HP, switch", 2, ["SW1", "SW2"]]] and lists["Phones and tablets"] == [["Make not known, tablet", 1, ["TAB"]]] and lists["Servers"] == []


# ------------------------------------------------------------------ written down
def test_the_steps_have_the_real_names_and_places(tmp_path):
    written = WrittenDown(Settings(tmp_path))
    written.set_about("gw", " Comms  cabinet ", "Grey box")
    devices = [("gw", "Gateway", "firewall"), ("core", "Main switch", "switch"), ("ap", "Office AP", "wifi"), ("nas", "Main NAS", "storage"), ("pc", "PC", "computer")]
    written.set_away({"people": [{"name": "Sam", "phone": "+44 20 7946 0000", "about": "IT"}, {"name": "", "phone": ""}], "provider_phone": "0800 000 0000", "first": "Don't  panic.\nReally.", "wall": True})
    steps = written.steps(devices, "core", "Example Broadband")
    assert [s["do"] for s in steps] == ["Is it one thing, or everything?", "Look for lights", "Restart the router", "Restart the main switch", "Only the Wi-Fi is down?", "Still no internet?"]
    assert steps[2]["things"] == [{"name": "Gateway", "place": "Comms cabinet"}] and "Example Broadband on 0800 000 0000" in steps[-1]["how"]
    assert [c["name"] for c in written.careful(devices)] == ["Main NAS"] and written.all["first"] == "Don't panic.\nReally." and len(written.all["people"]) == 1
    assert written.steps([], "", "")[2]["things"] == [{"name": "The box from your internet provider", "place": ""}]


def test_what_cant_be_written_down(tmp_path):
    written = WrittenDown(Settings(tmp_path))
    for people in ([{"name": "Sam", "phone": "call me"}], [{"name": "Sam", "phone": ""}], [{"name": "", "phone": "020 7946 0000"}], [{"name": f"P{i}", "phone": "020 7946 0000"} for i in range(9)], [{"name": "S" * 41, "phone": "020 7946 0000"}]):
        with pytest.raises(ValueError):
            written.set_away({"people": people})
    with pytest.raises(ValueError, match="up to 500 characters"):
        written.set_about("a", "", "x" * 501)
    written.set_about("a", "Here", "")
    written.set_about("a", "", "")
    assert written.all["devices"] == {}


# ------------------------------------------------------------------ through the web server
def test_the_pages_answer(client, auth, office):
    from app import main
    device = "switch:bccf4f000001"
    assert client.put(f"/api/notes/{device}", headers=auth, json={"place": "Comms cabinet", "note": "Behind the door"}).json() == {"place": "Comms cabinet", "note": "Behind the door"}
    assert client.put("/api/notes/nothing", headers=auth, json={"place": "x"}).status_code == 404
    client.put("/api/away", headers=auth, json={"people": [{"name": "Sam", "phone": "020 7946 0000"}], "provider_phone": "0800 000 0000"})
    away = client.get("/api/reports/away", headers=auth).json()
    assert away["people"][0]["code"].startswith("<svg") and any(t == {"name": "Office switch", "place": "Comms cabinet"} for s in away["steps"] for t in s["things"])
    client.put("/api/handover", headers=auth, json={"passwords": "In the safe", "handover": "Two lines\nof text"})
    pack = client.get("/api/reports/handover", headers=auth).json()
    row = next(d for d in pack["devices"] if d["id"] == device)
    assert row["place"] == "Comms cabinet" and row["make"].startswith("Zyxel") and pack["passwords"] == "In the safe" and any(s["name"] == "Office switch" and s["ports"] for s in pack["switches"])
    assert client.put("/api/handover", headers=auth, json={"handover": "x" * 3001}).status_code == 400 and client.put("/api/away", headers=auth, json={"people": [{"name": "Sam", "phone": "x"}]}).status_code == 400
    assert client.get("/api/reports/cyber", headers=auth).json()["controls"][3]["found"][0]["kind"] == "warn", "the main admin has only a password"
    key = next(r["key"] for r in client.get("/api/too-old", headers=auth).json()["rows"] if any(d["id"] == device for d in r["devices"]))
    answered = client.put(f"/api/too-old/{key}", headers=auth, json={"says": "old"}).json()
    assert answered["count"] >= 1 and client.get("/api/state", headers=auth).json()["menu"]["old"] == answered["count"]
    assert client.put(f"/api/too-old/{key}", headers=auth, json={"says": "ok", "until": "soon"}).status_code == 400 and client.put("/api/too-old/nothing", headers=auth, json={"says": "ok"}).status_code == 404
    client.put(f"/api/too-old/{key}", headers=auth, json={"says": ""})
    main.written.forget(device)


def test_no_secret_is_in_the_handover_pack(client, auth, office):
    from app import main
    main.settings.values["unifi"].update(api_key="very-secret-key")
    main.settings.values["switches"]["snmp"] = "very-secret-name"
    main.settings.set_wall(True)
    text = client.get("/api/reports/handover", headers=auth).text + client.get("/api/reports/cyber", headers=auth).text + client.get("/api/reports/away", headers=auth).text
    assert "very-secret" not in text and main.settings.wall_secret() not in text
    main.settings.values["unifi"].update(api_key="")
    main.settings.set_wall(False)


def test_a_name_cant_get_out_of_its_code():
    """A code goes into the page as it is, and its title has the device's name in it."""
    from app.qr import qr_code
    drawn = qr_code("http://192.168.1.50/#report/x", "Report </title><script>alert(1)</script>")
    assert "<script" not in drawn and "&lt;script&gt;" in drawn


def test_scanning_a_sticker_and_saying_whats_wrong(client, auth, office):
    from app import main
    device = "switch:bccf4f000001"
    main.settings.values["alerts"]["link"] = "http://192.168.1.50:8080"
    stickers = client.get("/api/reports/stickers?type=switch", headers=auth).json()
    assert any(s["id"] == device and s["code"].startswith("<svg") for s in stickers["stickers"]) and len(client.get(f"/api/reports/stickers?device={device}", headers=auth).json()["stickers"]) == 1
    client.post("/api/users", headers=auth, json={"name": "Reader", "role": "reader", "password": "three-random-words"})
    import base64
    reader = {"Authorization": "Basic " + base64.b64encode(b"Reader:three-random-words").decode()}
    assert client.get(f"/api/reported/{device}", headers=reader).json()["name"] == "Office switch" and client.get("/api/reported/nothing", headers=reader).status_code == 404
    number = client.post("/api/reported", headers=reader, json={"device": device, "what": "It's buzzing"}).json()["issue"]
    known = client.get(f"/api/reported/{device}", headers=reader).json()["known"]
    assert {"id": number, "what": "It's buzzing"}.items() <= next(k for k in known if k["id"] == number).items()
    assert client.post("/api/reported", headers=reader, json={"device": device, "what": "Still buzzing"}).json()["issue"] == number, "the same thing again is added to it"
    assert client.post("/api/reported", headers=reader, json={"device": device, "what": " "}).status_code == 400 and client.post("/api/reported", headers=reader, json={"device": "nothing", "what": "Broken"}).status_code == 404
    for _ in range(8):
        client.post("/api/reported", headers=reader, json={"device": device, "what": "Again"})
    assert client.post("/api/reported", headers=reader, json={"device": device, "what": "Again"}).status_code == 429
    assert client.post("/api/reported", json={"device": device, "what": "No sign-in"}).status_code == 401
    # A reader can say something's broken. They can't write anything down.
    assert client.put(f"/api/notes/{device}", headers=reader, json={"place": "x"}).status_code == 403 and client.put("/api/away", headers=reader, json={}).status_code == 403
    client.post(f"/api/issues/{number}/resolve", headers=auth)
    person = main.users.by_password("Reader", "three-random-words")["id"]
    client.request("DELETE", f"/api/users/{person}", headers=auth)
    main.settings.values["alerts"]["link"] = ""
