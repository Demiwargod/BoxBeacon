"""
Tests for the order things are listed in (natural_key and in_natural_order in app/models.py).

Everything on the dashboard is listed by name, with numbers counted properly:
NAS1, NAS2 ... NAS10, never NAS1, NAS10, NAS2. A device's volumes and disks are
sorted the same way, while CPU, Memory and Temperature keep their places.

What it needs: the shared test setup in conftest.py.
"""

from app.models import Check, Device, Gauge, Status, in_natural_order, natural_key
from tests.conftest import TOKEN_HEADER


def test_numbers_are_counted_not_compared_letter_by_letter():
    names = ["StudioNas10", "StudioNas2", "StudioNas1", "StudioNas3"]
    assert sorted(names, key=natural_key) == ["StudioNas1", "StudioNas2", "StudioNas3", "StudioNas10"]


def test_capitals_do_not_matter():
    assert sorted(["beta", "Alpha", "gamma"], key=natural_key) == ["Alpha", "beta", "gamma"]


def test_mixed_words_and_numbers_never_crash():
    # A name starting with a number next to one starting with a letter.
    assert sorted(["NAS", "2NAS", "nas2", ""], key=natural_key) == ["", "2NAS", "NAS", "nas2"]


def test_families_stay_together_and_in_place():
    gauges = ["CPU", "Memory", "Volume Plex2", "Volume Adobe", "Temperature", "Volume Data10", "Volume Data9"]
    assert in_natural_order(gauges, lambda name: name) == [
        "CPU", "Memory", "Volume Adobe", "Volume Data9", "Volume Data10", "Volume Plex2", "Temperature",
    ]


def test_card_lists_volumes_in_order_with_problems_first():
    device = Device(id="nas", name="NAS", category="qnap", source="qnap:nas")
    device.gauges = [Gauge("CPU", 3), Gauge("Volume Plex2", 81), Gauge("Volume Adobe", 8)]
    device.checks = [Check("CPU", Status.OK), Check("Volume Plex2", Status.WARN), Check("Volume Adobe", Status.OK),
                     Check("Volume Main", Status.OK)]
    shown = device.to_dict()
    assert [g["label"] for g in shown["gauges"]] == ["CPU", "Volume Adobe", "Volume Plex2"]
    assert [c["name"] for c in shown["checks"]] == ["Volume Plex2", "CPU", "Volume Adobe", "Volume Main"]


def test_dashboard_lists_devices_by_name_not_by_status(client, auth):
    for name, cpu in (("StudioNas10", 5), ("StudioNas2", 99), ("StudioNas1", 5)):  # NAS2 is the one with a problem
        client.post("/api/agent/report", headers=TOKEN_HEADER,
                    json={"id": name.lower(), "name": name, "type": "linux", "metrics": {"cpu_percent": cpu}})
    names = [d["name"] for d in client.get("/api/state", headers=auth).json()["devices"] if d["name"].startswith("StudioNas")]
    assert names == ["StudioNas1", "StudioNas2", "StudioNas10"]

