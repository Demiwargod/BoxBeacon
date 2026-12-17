"""
Tests for app/store.py - what the dashboard shows when something can't be reached.

What it needs: nothing; a fresh store is made for each test.
"""

from app.models import Check, Device, Status
from app.store import Store


def test_one_thing_that_fails_stays_one_red_card(tmp_path):
    store = Store(str(tmp_path))
    store.replace_source("homeassistant:home", [Device(id="ha", name="Home Assistant", category="homeassistant",
                                                       source="homeassistant:home", checks=[Check("API", Status.OK)])])
    store.source_failed("homeassistant:home", "Home Assistant", "homeassistant", "token rejected (401)")
    cards = [d for d in store.devices.values() if d.source == "homeassistant:home"]
    assert len(cards) == 1
    assert cards[0].status == Status.CRIT and "401" in cards[0].checks[0].detail


def test_many_things_that_fail_go_grey_with_one_red_card_saying_why(tmp_path):
    store = Store(str(tmp_path))
    store.replace_source("unifi:office", [
        Device(id=f"ap{i}", name=f"AP {i}", category="network", source="unifi:office", checks=[Check("Link", Status.OK)])
        for i in (1, 2)
    ])
    store.source_failed("unifi:office", "UniFi", "network", "can't connect")
    cards = {d.id: d for d in store.devices.values() if d.source == "unifi:office"}
    assert cards["ap1"].status == Status.UNKNOWN and cards["ap2"].status == Status.UNKNOWN
    assert cards["unifi:office:collector"].status == Status.CRIT
