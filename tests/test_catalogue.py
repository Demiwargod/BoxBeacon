"""
Tests for the catalogue: which list a thing goes in from its name (app/catalogue.py),
the 3D printers that can be chosen (app/printers_3d.py), and the makers of
hardware addresses (app/makers.txt and app/all_makers.txt).
"""

import re

import pytest

from app import printers_3d
from app.catalogue import CATALOGUE, look_up, maker_in
from app.device_types import TYPES, area_of, maker_and_model, on_your_network, sort_device
from app.models import Check, Device, Status
from app.scan import KIND_OF_TYPE, KINDS, MAKER_KINDS, MAKERS, everyone_else, maker_of

RULES = {"assign": {}, "rules": [], "short": {}, "model": {}}


@pytest.mark.parametrize("name, kind, maker", [
    ("Meross Smart Plug 0a:11", "plug", "Meross"), ("Meross_Smart_Switch", "smartswitch", "Meross"), ("Lightwave dimmer", "smartswitch", "Lightwave"), ("Shelly 3EM", "energy", "Shelly"),
    ("Ring-Doorbell-Pro", "doorbell", "Ring"), ("Front door bell", "doorbell", ""), ("Texecom Alarm", "alarm", "Texecom"), ("Hive thermostat", "heating", "Hive"),
    ("SonosZP", "speaker", "Sonos"), ("Lounge TV", "tv", ""), ("Hue bridge", "hub", "Philips Hue"), ("roborock-vacuum-a15", "appliance", "Roborock"),
    ("Annke 0a:12", "recorder", "Annke"), ("Yard camera", "camera", ""), ("Reception iPad", "tablet", "Apple"), ("Sams-iPhone", "mobile", "Apple"), ("Galaxy-S24", "mobile", "Samsung"),
    ("Creality K1c", "printer3d", "Creality"), ("Bambu X1C", "printer3d", "Bambu Lab"), ("Upstairs 3D printer", "printer3d", ""),
    ("Office switch", "switch", ""), ("Core-Switch-1", "switch", ""), ("Brother HL-L2350DW", "printer", "Brother"), ("HP LaserJet M110we", "printer", "HP"), ("Office printer", "printer", ""), ("Reolink NVR", "recorder", "Reolink"),
    ("Zyxel switch", "switch", "Zyxel"), ("synology-ds920", "storage", "Synology"), ("BRW0080770A0B0C", "printer", ""), ("Kitchen light PC", "computer", ""),
    ("AdGuard", "app", ""), ("NAS1", "storage", "")])
def test_a_name_gives_it_away(name, kind, maker):
    assert look_up(name.lower())["type"] == kind and maker_in(name) == maker


@pytest.mark.parametrize("name", ["", "Bring your own", "Sharing", "Warehouse", "Platform", "Lamination", "Alarming", "10.0.0.7", "x9f2"])
def test_a_word_inside_another_word_doesnt_count(name):
    assert look_up(name.lower()) is None and maker_in(name) == ""


def test_only_unifi_can_say_a_unifi_model():
    assert look_up("u6 pro") is None and look_up("u6 pro", unifi=True)["type"] == "wifi"


def test_the_catalogue_only_uses_lists_that_exist():
    assert {entry["type"] for entry in CATALOGUE} <= set(TYPES)
    assert {suggested for _, suggested, _, _ in KINDS.values()} <= set(TYPES)
    assert set(MAKER_KINDS) | set(KIND_OF_TYPE.values()) <= set(KINDS)
    assert {steps for _, _, steps, _ in KINDS.values()} == {"mac", "windows", "linux", "watch"}


# ------------------------------------------------------------------ 3D printers
def test_all_the_models_of_ten_makes_and_more():
    choices = printers_3d.by_make()
    assert {"Anycubic", "Bambu Lab", "Creality", "Elegoo", "Flashforge", "Formlabs", "Prusa", "QIDI", "Snapmaker", "UltiMaker"} <= set(choices)
    assert sum(map(len, choices.values())) > 300
    for make, models in choices.items():
        assert len(models) >= 5 and len(set(models)) == len(models), f"{make} is short of models, or has one twice"


def test_every_3d_printer_is_known_by_its_own_full_name():
    for full in printers_3d.FULL_NAMES:
        assert printers_3d.is_one(full), full
        assert look_up(full.lower())["type"] == "printer3d", full


@pytest.mark.parametrize("name, model", [("Ender 3 V3 SE", "Creality Ender-3 V3 SE"), ("k1c upstairs", "Creality K1C"), ("creality-K1-max", "Creality K1 Max"), ("Prusa MK4S", "Prusa MK4S"),
                                         ("Creality", "Creality"), ("Office A1", ""), ("Form 3", ""), ("Room 2", "")])
def test_which_3d_printer_it_is(name, model):
    """The longest name that fits wins, and a name that could be anything needs its make beside it."""
    assert printers_3d.which(name) == model


def test_a_3d_printers_model_comes_from_its_name_or_from_a_person():
    printer = Device(id="watched:added:k1", name="Creality K1c", category="service", source="watched", checks=[Check("Reachable", Status.OK)])
    assert sort_device(printer, RULES).type == "printer3d" and area_of("printer3d") == "hardware"
    assert maker_and_model(printer, "printer3d", "", "") == ("Creality", "Creality K1C")
    assert maker_and_model(printer, "printer3d", "Bambu Lab A1 mini", "") == ("Bambu Lab", "Bambu Lab A1 mini")
    nameless = Device(id="watched:added:x", name="Workshop", category="service", source="watched", checks=[])
    assert maker_and_model(nameless, "printer3d", "", "Prusa")[0] == "Prusa"


# ------------------------------------------------------------------ makers
def test_the_whole_list_of_makers_is_there_and_read_right():
    everyone = everyone_else()
    assert len(everyone) > 40000 and len(set(everyone.values())) > 25000
    assert all(re.fullmatch(r"[0-9a-f]{6}|[0-9a-f]{7}|[0-9a-f]{9}", start) for start in list(everyone) + list(MAKERS))
    assert maker_of("00:80:77:0a:0b:0c") == "Brother"                   # the short list has the names people know
    assert maker_of("00:00:0c:0a:0b:0c") == "Cisco"
    assert maker_of("a2:11:22:33:44:55") == ""                          # a random address, as phones use
    small = next(start for start in everyone if len(start) == 9 and start[1] not in "26ae")  # a small maker shares its first six with others
    mac = ":".join((small + "000")[i:i + 2] for i in range(0, 12, 2))
    assert maker_of(mac) == everyone[small]


# ------------------------------------------------------------------ on your own network, or out on the internet
@pytest.mark.parametrize("url, host, own", [("http://192.168.1.40:3000", "192.168.1.40", True), ("http://10.0.0.7", "10.0.0.7", True), ("http://nas.local/admin", "nas.local", True),
                                            ("http://intranet", "intranet", True), ("http://files.lan", "files.lan", True), ("http://[fd00::7]", "[fd00::7]", True),
                                            ("https://example.com", "example.com", False), ("https://8.8.8.8", "8.8.8.8", False)])
def test_a_web_page_on_your_own_network_is_a_program_not_a_website(url, host, own):
    page = Device(id="watched:added:page", name="Status page", category="service", source="watched", info={"URL": url}, checks=[])
    assert on_your_network(host) is own and sort_device(page, RULES).type == ("app" if own else "website")
